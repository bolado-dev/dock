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
        self.ritmo = []         # [(hora, vatios, estado)]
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
        for tipo, seg, n in (("charge", T.BAT_HORAS * 3600, 160),
                             ("rate", 1800, 60)):
            self.bus.call(UP, self.ruta, UP + ".Device", "GetHistory",
                          GLib.Variant("(suu)", (tipo, seg, n)), None,
                          Gio.DBusCallFlags.NONE, 3000, None,
                          self._historia, tipo)
        self.bus.call(UP, self.ruta, "org.freedesktop.DBus.Properties",
                      "GetAll", GLib.Variant("(s)", (UP + ".Device",)), None,
                      Gio.DBusCallFlags.NONE, 3000, None, self._props)

    def _historia(self, bus, res, tipo):
        try:
            filas = bus.call_finish(res).unpack()[0]
        except GLib.Error:
            return
        # Las de estado 0 son las marcas de "UPower acaba de arrancar".
        filas = sorted(f for f in filas if f[2])
        if tipo == "charge":
            self.carga = filas
        else:
            self.ritmo = filas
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


def _perfiles(ico):
    """Los cuatro en una pieza y con nombre, como las pestanas del reloj."""
    cur = controls.epp_current()
    n = len(controls.EPP_MODES)
    fila = R.Row()
    for nombre, modo in controls.EPP_MODES:
        on = modo == cur
        col = T.FG if on else T.DIM
        fila.add(Caja((T.BAT_ANCHO - 12) / float(n), T.BAT_PERFIL_H - 12,
                      R.Row([ico(T.G_PROF[modo], 24, col), R.Gap(9),
                             R.Text(nombre, T.F_BAT_PERFIL, col)]),
                      T.SURF_2 if on else None, 16, "prof:" + modo))
    return Caja(T.BAT_ANCHO, T.BAT_PERFIL_H, fila, T.SURF_1, 22)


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
    filas = [Extremos(T.BAT_ANCHO, izq, der),
             Grafica(T.BAT_ANCHO, T.BAT_GRAF_H, datos.carga, pct)]
    # Sin selector de perfiles no se ensenan botones que no harian nada.
    if controls.epp_disponible():
        filas.append(_perfiles(ico))
    return R.Stack(filas, gap=26)
