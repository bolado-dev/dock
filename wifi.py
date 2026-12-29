# -*- coding: utf-8 -*-
"""El panel del wifi: a que estas conectado, cuanto se mueve y que mas hay.

El trafico se apunta siempre, un par de lecturas de sysfs por segundo en
el tic que ya existe: asi la grafica sale con historia al abrir el panel,
que es justo cuando se mira.
"""
import time
from collections import deque
import cairo
import render as R
import theme as T
import config as C
from bateria import Caja, Extremos


class Trafico(object):
    """Bytes por segundo de los dos ultimos minutos: [(baja, sube)]."""

    def __init__(self):
        self.hist = deque(maxlen=T.WIFI_SEG)
        self._antes = None

    def lee(self):
        ahora = time.monotonic()
        try:
            rx, tx = (int(open("/sys/class/net/%s/statistics/%s_bytes"
                               % (C.IFACE_WIFI, d)).read())
                      for d in ("rx", "tx"))
        except (OSError, ValueError):
            self._antes = None
            return
        if self._antes:
            t, r, s = self._antes
            dt = ahora - t
            # Al volver de suspender, un hueco de horas no es una muestra.
            if 0 < dt < 5:
                self.hist.append((max(0.0, (rx - r) / dt),
                                  max(0.0, (tx - s) / dt)))
        self._antes = (ahora, rx, tx)

    def ahora(self):
        """Media de tres segundos: el dato de uno solo no se deja leer."""
        u = list(self.hist)[-3:]
        if not u:
            return 0.0, 0.0
        return tuple(sum(v[i] for v in u) / len(u) for i in (0, 1))


class Grafica(object):
    """Lo que baja, hacia arriba; lo que sube, hacia abajo. Misma escala."""
    CORTE = 0.72                # donde cae la linea de cero

    def __init__(self, w, h, hist):
        self.w, self.h = w, h
        self.p = list(hist)

    def size(self, cr):
        return self.w, self.h

    def draw(self, cr, x, cy, a):
        cero = cy - self.h / 2.0 + self.h * self.CORTE
        altos = (self.h * self.CORTE - 3, self.h * (1 - self.CORTE) - 3)
        cr.save()
        if len(self.p) > 1:
            k = max([T.SIS_RED_MIN / altos[0]]
                    + [max(v[i] for v in self.p) / altos[i] for i in (0, 1)])
            dx = self.w / float(T.WIFI_SEG - 1)
            x0 = x + self.w - (len(self.p) - 1) * dx
            cr.set_line_width(3)
            cr.set_line_join(cairo.LINE_JOIN_ROUND)
            for i, col, s in ((1, T.GREEN, 1), (0, T.ACCENT, -1)):
                pts = [(x0 + n * dx, cero + s * (1 + v[i] / k))
                       for n, v in enumerate(self.p)]
                cr.new_path()
                for p in pts:
                    cr.line_to(*p)
                cr.line_to(pts[-1][0], cero)
                cr.line_to(pts[0][0], cero)
                cr.close_path()
                g = cairo.LinearGradient(0, cero + s * altos[i], 0, cero)
                g.add_color_stop_rgba(0, *col, 0.45 * a)
                g.add_color_stop_rgba(1, *col, 0.06 * a)
                cr.set_source(g)
                cr.fill()
                for p in pts:
                    cr.line_to(*p)
                cr.set_source_rgba(*col, a)
                cr.stroke()
        else:
            cr.set_source_rgba(1, 1, 1, 0.14 * a)
            cr.rectangle(x, round(cero), self.w, 1)
            cr.fill()
        cr.restore()


def _cabe(cr, texto, fuente, color, w):
    """El texto, recortado con puntos suspensivos si pasa de w."""
    t = R.Text(texto, fuente, color)
    while t.size(cr)[0] > w and len(texto) > 1:
        texto = texto[:-1].rstrip()
        t = R.Text(texto + "\u2026", fuente, color)
    return t


def _cifra(v, mega):
    if not mega:
        return "%d" % round(v / 1e3)
    v /= 1e6
    return ("%.1f" % v if v < 100 else "%d" % v).replace(".", ",")


def _red(cr, red, ico):
    ssid, senal, _, segura = red
    w = (T.BAT_ANCHO - T.WIFI_HUECO) / 2.0
    izq = R.Row([R.Simbolo("wifi", 24, T.DIM, senal / 75.0), R.Gap(14),
                 _cabe(cr, ssid, T.F_WIFI_RED, T.FG, w - 116)])
    der = ico("lock", 18, T.DIM2, T.G_LOCK) if segura else R.Gap(18)
    return Caja(w, T.WIFI_RED_H, Extremos(w - 36, izq, der), T.SURF_1, 18,
                "wifi:" + ssid)


def _redes(cr, nets, conectado, ico):
    """Las otras cuatro mejores. El hueco es siempre el de dos filas: la
    busqueda tarda y el panel no puede dar un brinco al terminar."""
    alto = 2 * T.WIFI_RED_H + T.WIFI_HUECO
    otras = [n for n in nets or [] if not n[2] and n[0] != conectado][:4]
    if not otras:
        return Caja(T.BAT_ANCHO, alto, R.Text(
            "Buscando redes\u2026" if nets is None else
            "Sin m\u00e1s redes a la vista", T.F_SUB, T.DIM), T.SURF_1, 18)
    celdas = [_red(cr, n, ico) for n in otras]
    celdas += [R.Gap(celdas[0].w)] * (4 - len(celdas))
    filas = [R.Row([celdas[i], R.Gap(T.WIFI_HUECO), celdas[i + 1]])
             for i in (0, 2)]
    # La segunda fila, si queda vacia, sigue ocupando.
    return R.Stack([Caja(T.BAT_ANCHO, T.WIFI_RED_H, f) for f in filas],
                   gap=T.WIFI_HUECO)


def panel(cr, si, nets, trafico, ico):
    ssid = si.ssid() if si.wifi else ""
    if si.wifi and not ssid:
        ssid = next((n[0] for n in nets or [] if n[2]), "Conectado")
    izq = R.Row([R.Simbolo("wifi", 46, T.FG if si.wifi else T.DIM,
                           si.senal, si.wifi), R.Gap(20),
                 _cabe(cr, ssid or "Sin conexi\u00f3n", T.F_HERO,
                       T.FG if si.wifi else T.DIM, 200)])
    der = R.Gap(0)
    if si.wifi:
        if si.ip:
            izq.add(R.Gap(12), R.Text(si.ip, T.F_SMALL, T.DIM))
        baja, sube = trafico.ahora()
        mega = max(baja, sube) >= 1e6
        der = R.Row([R.Text("\u2193 " + _cifra(baja, mega), T.F_HERO,
                            T.ACCENT), R.Gap(16),
                     R.Text("\u2191 " + _cifra(sube, mega), T.F_HERO,
                            T.GREEN), R.Gap(10),
                     R.Text("MB/s" if mega else "kB/s", T.F_SMALL, T.DIM)])
    return R.Stack([Extremos(T.BAT_ANCHO, izq, der),
                    Grafica(T.BAT_ANCHO, T.WIFI_GRAF_H, trafico.hist),
                    _redes(cr, nets, ssid, ico)], gap=26)
