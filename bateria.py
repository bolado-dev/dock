# -*- coding: utf-8 -*-
"""El panel de la bateria: cuanto queda, como ha ido el dia y el perfil.

El porcentaje y el enchufe son los de la barra (sysfs, cada segundo). El
consumo y el historial los lleva UPower, que ya los apunta por su cuenta:
se le piden por D-Bus al abrir el panel, sin bloquear, y mientras el panel
siga abierto. Con el panel cerrado aqui no se pregunta nada.
"""
import math
import os
import time
import cairo
from gi.repository import Gio, GLib
import controls
import render as R
import theme as T
from spring import Spring

UP = "org.freedesktop.UPower"
CARGANDO, LLENA = 1, 4          # estados de UPower; 0 es "no se sabe"


class Datos(object):
    """Lo que sabe UPower de la bateria. on_listo() al llegar algo."""

    def __init__(self, sysfs, on_listo):
        self.on_listo = on_listo
        self.ruta = ("/org/freedesktop/UPower/devices/battery_%s"
                     % os.path.basename(sysfs) if sysfs else None)
        self.bus = None
        self.carga = []         # [(hora, %, estado)], de vieja a nueva
        self.ritmo = []         # [(hora, vatios, estado)], media hora
        self.gasto = []         # lo mismo, de toda la grafica
        self.cursor = Cursor()
        self.prop = {}

    def pide(self):
        if not self.ruta:
            return
        if self.bus is not None:
            self._llama()
            return
        Gio.bus_get(Gio.BusType.SYSTEM, None, self._con_bus)

    def _con_bus(self, _o, res):
        try:
            self.bus = Gio.bus_get_finish(res)
        except GLib.Error:
            return
        self._llama()

    def _llama(self):
        todo = T.BAT_HORAS * 3600
        for cual, tipo, seg, n in (("carga", "charge", todo, 160),
                                   ("ritmo", "rate", 1800, 60),
                                   ("gasto", "rate", todo, 160)):
            self.bus.call(UP, self.ruta, UP + ".Device", "GetHistory",
                          GLib.Variant("(suu)", (tipo, seg, n)), None,
                          Gio.DBusCallFlags.NONE, 3000, None,
                          self._historia, cual)
        self.bus.call(UP, self.ruta, "org.freedesktop.DBus.Properties",
                      "GetAll", GLib.Variant("(s)", (UP + ".Device",)), None,
                      Gio.DBusCallFlags.NONE, 3000, None, self._props)

    def _historia(self, bus, res, cual):
        try:
            filas = bus.call_finish(res).unpack()[0]
        except GLib.Error:
            return
        # Las de estado 0 son las marcas de "UPower acaba de arrancar".
        setattr(self, cual, sorted(f for f in filas if f[2]))
        self.on_listo()

    def _props(self, bus, res):
        try:
            self.prop = bus.call_finish(res).unpack()[0]
        except GLib.Error:
            return
        self.on_listo()

    def vatios(self, cargando):
        """Media de la ultima media hora, no el dato del instante: ese
        salta de 9 a 38 W en medio minuto y el tiempo iria detras."""
        v = [w for _, w, e in self.ritmo
             if w > 0 and (e == CARGANDO) == cargando]
        return sum(v) / len(v) if v else self.prop.get("EnergyRate", 0.0)

    def horas(self, cargando):
        w, e = self.vatios(cargando), self.prop.get("Energy")
        if e is None or w < 0.5:
            return None
        return max(0.0, self.prop.get("EnergyFull", 0) - e
                   if cargando else e) / w


def dura(horas):
    """De cinco en cinco minutos: es una estimacion y se lee como tal."""
    m = max(5, int(round(horas * 12)) * 5)
    h, m = divmod(m, 60)
    return " ".join(t for t, si in (("%d h" % h, h), ("%d min" % m, m)) if si)


class Caja(object):
    """Hueco de tamano fijo, con fondo o sin el, y el contenido centrado."""

    def __init__(self, w, h, dentro, bg=None, radio=16, tag=None):
        self.w, self.h, self.dentro = w, h, dentro
        self.bg, self.radio, self.tag = bg, radio, tag

    def size(self, cr):
        return self.w, self.h

    def draw(self, cr, x, cy, a):
        if self.tag:
            R._record(self.tag, x, cy, self.w, self.h, pad=0,
                      radius=self.radio)
        if self.bg is not None:
            R.capsule(cr, x, cy - self.h / 2.0, self.w, self.h, self.radio)
            if self.tag and self.bg == T.SURF_1:
                # El mismo gris, pero translucido: el realce del raton se
                # pinta debajo y con un fondo opaco no se veria.
                cr.set_source_rgba(1, 1, 1, T.SURF_1[1] * a)
            else:
                cr.set_source_rgba(*self.bg, a)
            cr.fill()
        self.dentro.draw(cr, x + (self.w - self.dentro.size(cr)[0]) / 2.0,
                         cy, a)


class Extremos(object):
    """Una cosa pegada a cada lado."""

    def __init__(self, w, izq, der):
        self.w, self.izq, self.der = w, izq, der

    def size(self, cr):
        return self.w, max(self.izq.size(cr)[1], self.der.size(cr)[1])

    def draw(self, cr, x, cy, a):
        self.izq.draw(cr, x, cy, a)
        self.der.draw(cr, x + self.w - self.der.size(cr)[0], cy, a)


class Grafica(object):
    """El nivel de las ultimas horas: verde mientras cargaba.

    Ocupa lo mismo sin datos que con ellos: llegan un instante despues de
    abrir y el panel no puede dar un brinco.
    """
    PIE = 34                    # la fila de las horas

    def __init__(self, w, h, carga, pct):
        self.w, self.h = w, h
        self.t1 = time.time()
        self.t0 = self.t1 - T.BAT_HORAS * 3600
        self.p = [(t, v) for t, v, _ in carga if t >= self.t0]
        if self.p:
            self.p.append((self.t1, pct))

    def size(self, cr):
        return self.w, self.h + self.PIE

    def _tramos(self):
        """Trozos seguidos que suben o que no: [(sube, puntos)]."""
        i, fin = 0, len(self.p) - 1
        while i < fin:
            sube, j = self.p[i + 1][1] > self.p[i][1], i + 1
            while j < fin and (self.p[j + 1][1] > self.p[j][1]) == sube:
                j += 1
            yield sube, self.p[i:j + 1]
            i = j

    def draw(self, cr, x, cy, a):
        y = cy - (self.h + self.PIE) / 2.0
        R._record("bat-graf", x, y + self.h / 2.0, self.w, self.h, pad=0)

        def px(t):
            return x + (t - self.t0) / (self.t1 - self.t0) * self.w

        def py(v):
            return y + self.h * (1 - v / 100.0)

        cr.save()
        cr.set_source_rgba(1, 1, 1, 0.10 * a)
        for v in (0, 50, 100):
            cr.rectangle(x, round(py(v)), self.w, 1)
        cr.fill()
        cr.set_line_width(3)
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        tramos = list(self._tramos())
        for sube, pts in tramos:
            col = T.GREEN if sube else T.FG
            g = cairo.LinearGradient(0, y, 0, y + self.h)
            g.add_color_stop_rgba(0, *col, 0.38 * a)
            g.add_color_stop_rgba(1, *col, 0.04 * a)
            cr.move_to(px(pts[0][0]), py(0))
            for t, v in pts:
                cr.line_to(px(t), py(v))
            cr.line_to(px(pts[-1][0]), py(0))
            cr.close_path()
            cr.set_source(g)
            cr.fill()
        # Las lineas despues de todos los rellenos, o el de al lado se
        # come media.
        for sube, pts in tramos:
            cr.new_path()
            for t, v in pts:
                cr.line_to(px(t), py(v))
            cr.set_source_rgba(*(T.GREEN if sube else T.FG), a)
            cr.stroke()
        if self.p:
            cr.new_path()
            cr.arc(px(self.t1) - 3, py(self.p[-1][1]), 6, 0, 2 * math.pi)
            cr.set_source_rgba(*T.FG, a)
            cr.fill()
        cr.restore()

        lt = time.localtime(self.t0)
        dia = self.t0 - lt.tm_hour * 3600 - lt.tm_min * 60 - lt.tm_sec
        for k in range(0, 24 + T.BAT_HORAS + 1, 3):
            t = dia + k * 3600
            if self.t0 + 1500 < t < self.t1 - 1500:
                h = R.Text(time.strftime("%H:%M", time.localtime(t)),
                           T.F_BAT_HORA, T.DIM)
                h.draw(cr, px(t) - h.size(cr)[0] / 2.0, y + self.h + 22, a)


class Cursor(object):
    """Lo que habia en el punto de la grafica que se senala.

    Va aparte de la textura del panel y se pinta encima en vivo: seguir
    al raton no puede costar volver a dibujar la grafica entera.
    """

    def __init__(self):
        self.graf = None
        self.gasto = []
        self.x = None                       # dentro de la grafica
        self.a = Spring(0.0, 0.18, 1.0, 0.01)
        # La ficha va un pelo detras del punto, y al cambiar de lado cruza.
        self.fx = Spring(0, 0.22, 0.9)
        self.fy = Spring(0, 0.22, 0.9)
        self.dato = self.ficha = None

    def sigue(self, x):
        """x dentro de la grafica, o None si el raton se ha ido."""
        g = self.graf
        if x is None or g is None or len(g.p) < 2:
            self.a.set(0.0)
            return
        x = max((g.p[0][0] - g.t0) / (g.t1 - g.t0) * g.w, min(g.w, x))
        if x == self.x and self.a.target == 1.0:
            return
        self.x = x
        self._mira()
        self.a.set(1.0)

    def suelta(self):
        self.a.snap(0.0)
        self.x = self.dato = None

    def _mira(self):
        g = self.graf
        t = g.t0 + self.x / g.w * (g.t1 - g.t0)
        i = 0
        while i < len(g.p) - 2 and g.p[i + 1][0] <= t:
            i += 1
        (ta, va), (tb, vb) = g.p[i], g.p[i + 1]
        v = va + (vb - va) * max(0.0, min(1.0, (t - ta) / max(1.0, tb - ta)))
        # El mismo criterio que el color de la linea, o se contradirian.
        sube = vb > va
        llena = not sube and v >= 99.5
        w = [q for u, q, e in self.gasto
             if abs(u - t) < 420 and q >= 0.5 and (e == CARGANDO) == sube]
        self.dato = (v, sube)
        que = "Cargando" if sube else "Cargada" if llena else "Gastando"
        if w and not llena:
            que += " %.0f W" % (sum(w) / len(w))
        self.ficha = (
            R.Text("%.0f %%" % v, T.F_BAT_DATO, T.FG),
            R.Text(time.strftime("%H:%M", time.localtime(t)),
                   T.F_BAT_HORA, T.DIM),
            R.Text(que, T.F_BAT_HORA, T.GREEN if sube else T.FG))
        fx = self.x + 20
        if fx + T.BAT_FICHA_W > g.w:
            fx = self.x - 20 - T.BAT_FICHA_W
        fy = max(0, min(g.h - T.BAT_FICHA_H,
                        g.h * (1 - v / 100.0) - T.BAT_FICHA_H / 2.0))
        for m, d in ((self.fx, fx), (self.fy, fy)):
            m.set(d) if self.a.value > 0.05 else m.snap(d)

    def paso(self, dt):
        v = False
        for m in (self.a, self.fx, self.fy):
            v |= m.step(dt)
        return v

    def pinta(self, cr, x, y, a):
        """x, y: esquina de la grafica en la ventana."""
        a *= max(0.0, min(1.0, self.a.value))
        if a < 0.01 or self.dato is None:
            return
        g, (v, sube) = self.graf, self.dato
        px, py = x + self.x, y + g.h * (1 - v / 100.0)
        col = T.GREEN if sube else T.FG
        cr.save()
        cr.new_path()
        # Lo que vino despues se apaga: se lee hasta donde se senala.
        cr.rectangle(px, y - 8, x + g.w + 8 - px, g.h + 10)
        cr.set_source_rgba(*T.ISLAND, 0.62 * a)
        cr.fill()
        cr.rectangle(round(px) - 1, y, 2, g.h)
        cr.set_source_rgba(1, 1, 1, 0.30 * a)
        cr.fill()
        for r, c in ((11, T.ISLAND), (7, col)):
            cr.arc(px, py, r, 0, 2 * math.pi)
            cr.set_source_rgba(*c, a)
            cr.fill()
        fw, fh = T.BAT_FICHA_W, T.BAT_FICHA_H
        fx, fy = x + self.fx.value, y + self.fy.value
        R.capsule(cr, fx, fy, fw, fh, 18)
        cr.set_source_rgba(*T.SURF_2, a)
        cr.fill()
        dato, hora, que = self.ficha
        dato.draw(cr, fx + 16, fy + 26, a)
        hora.draw(cr, fx + fw - 16 - hora.size(cr)[0], fy + 27, a)
        que.draw(cr, fx + 16, fy + fh - 22, a)
        cr.restore()


def _perfiles(ico):
    """El modo puesto, desplegado y con su color; los demas, en circulos."""
    cur = controls.epp_current()
    alto, hueco = T.BAT_PERFIL_H, T.BAT_PERFIL_SEP
    fila = R.Row()
    for nombre, modo in controls.EPP_MODES:
        if fila.items:
            fila.add(R.Gap(hueco))
        tag = "prof:" + modo
        if modo != cur:
            fila.add(Caja(alto, alto, ico(T.G_PROF[modo], 28, T.DIM),
                          T.SURF_1, alto / 2.0, tag))
            continue
        fondo, tinta, lema = T.BAT_PERFIL[modo]
        w = T.BAT_ANCHO - (len(controls.EPP_MODES) - 1) * (alto + hueco)
        fila.add(Caja(w, alto, R.Row([
            ico(T.G_PROF[modo], 32, tinta), R.Gap(16),
            R.Stack([R.Text(nombre, T.F_BAT_PERFIL, tinta),
                     R.Text(lema, T.F_BAT_LEMA, tinta)], gap=2)]),
            fondo, alto / 2.0, tag))
    return Caja(T.BAT_ANCHO, alto, fila)


def panel(si, datos, ico):
    pct, enchufe = si.battery, si.charging
    llena = enchufe and (pct >= 100 or datos.prop.get("State") == LLENA)
    horas = None if llena else datos.horas(enchufe)
    izq = R.Row([R.Pila(pct, enchufe, 50), R.Gap(20)])
    if horas is None:
        izq.add(R.Text("Cargada" if llena else "Cargando" if enchufe
                       else "En bater\u00eda", T.F_HERO, T.FG))
    else:
        izq.add(R.Text(dura(horas), T.F_HERO, T.FG), R.Gap(10),
                R.Text("para llenarse" if enchufe else "de bater\u00eda",
                       T.F_SUB, T.DIM))
    w = 0 if llena else datos.vatios(enchufe)
    der = R.Text("%.0f W" % w if w >= 0.5 else "", T.F_HERO, T.DIM)
    graf = Grafica(T.BAT_ANCHO, T.BAT_GRAF_H, datos.carga, pct)
    datos.cursor.graf, datos.cursor.gasto = graf, datos.gasto
    filas = [Extremos(T.BAT_ANCHO, izq, der), graf]
    # Sin selector de perfiles no se ensenan botones que no harian nada.
    if controls.epp_disponible():
        filas.append(_perfiles(ico))
    return R.Stack(filas, gap=26)
