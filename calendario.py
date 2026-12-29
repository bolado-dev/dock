# -*- coding: utf-8 -*-
"""El calendario del panel del reloj, y su barra de pestanas."""
import calendar

import theme as T
import render as R

DIAS = "LMXJVSD"
SEMANA = ("Lunes", "Martes", "Mi\u00e9rcoles", "Jueves", "Viernes", "S\u00e1bado", "Domingo")
FLOJO = (0.42, 0.42, 0.44)
ANCHO, ALTO = 814, 420       # lo que ocupa, y lo que se da a las otras pestanas


def _num(px, peso="medium"):
    return ("Inter Display", peso, px)


class Dia(object):
    """Un dia centrado en su hueco; con fondo si es hoy."""
    def __init__(self, it, w, h, bg=None, radio=None, lado=None):
        self.it, self.w, self.h, self.bg = it, w, h, bg
        self.lado = lado or min(w, h)
        self.radio = self.lado / 2.0 if radio is None else radio

    def size(self, cr):
        return self.w, self.h

    def draw(self, cr, x, cy, a):
        if self.bg:
            R.capsule(cr, x + (self.w - self.lado) / 2.0, cy - self.lado / 2.0, self.lado, self.lado, self.radio)
            cr.set_source_rgba(*self.bg, a)
            cr.fill()
        if self.it is not None:
            self.it.draw(cr, x + (self.w - self.it.size(cr)[0]) / 2.0, cy, a)


def _entre(cr, izq, der, w):
    return R.Row([izq, R.Gap(max(10, w - izq.size(cr)[0] - der.size(cr)[0])), der])


def _flechas(ico):
    b = lambda i, t: R.Cell(ico(i, 24, T.FG), 48, 48, bg=T.SURF_1, radius=21, tag=t)
    return R.Row([b("prev", "cal:prev"), R.Gap(8), b("next", "cal:next")])


def _rejilla(y, m, hoy, w, h, celda, letra, gap=0):
    filas = [R.Row([Dia(R.Text(d, letra, FLOJO), w, 34) for d in DIAS])]
    sem = calendar.Calendar(0).monthdayscalendar(y, m)
    # Seis semanas siempre: que el panel no cambie de alto al pasar de mes.
    for s in sem + [[0] * 7] * (6 - len(sem)):
        filas.append(R.Row([celda(n, i, (y, m, n) == (hoy.year, hoy.month, hoy.day)) if n
                            else Dia(None, w, h) for i, n in enumerate(s)]))
    return R.Stack(filas, gap=gap)


def pinta(cr, ico, hoy, y, m):
    """A la izquierda, el dia en que estas; a la derecha, el mes."""
    def celda(n, i, es):
        return Dia(R.Text(str(n), _num(27, "semibold" if es else "medium"), T.FG if es or i < 5 else T.DIM),
                   64, 54, T.RED if es else None, lado=50)
    fin = calendar.monthrange(hoy.year, hoy.month)[1]
    lado = R.Stack([R.Text(SEMANA[hoy.weekday()].upper(), ("Inter", "bold", 25), T.RED),
                    R.Text(str(hoy.day), _num(190, "light"), T.FG),
                    R.Text("%s de %d" % (calendar.month_name[hoy.month].capitalize(), hoy.year), T.F_BODY, T.FG),
                    R.Text("Semana %d \u00b7 quedan %d d\u00edas" % (hoy.isocalendar()[1], fin - hoy.day)
                           if fin - hoy.day != 1 else "Semana %d \u00b7 queda 1 d\u00eda" % hoy.isocalendar()[1],
                           T.F_SMALL, T.DIM)], gap=2)
    mes = R.Row([R.Text("%s %d" % (calendar.month_name[m].capitalize(), y), T.F_TITLE, T.FG)], tag="cal:hoy")
    der = R.Stack([_entre(cr, R.Row([R.Gap(18), mes]), _flechas(ico), 448),
                   _rejilla(y, m, hoy, 64, 54, celda, T.F_SMALL)], gap=14)
    return R.Row([R.Cell(lado, 330, ALTO), R.Gap(36), der])


class Pestanas(object):
    """Una sola pieza de lado a lado, con la marca que se desliza."""
    H, M = 66, 6

    def __init__(self, tabs, muelle):
        self.tabs, self.muelle = tabs, muelle

    def size(self, cr):
        return ANCHO, self.H

    def draw(self, cr, x, cy, a):
        y, M = cy - self.H / 2.0, self.M
        w = (ANCHO - 2 * M) / float(len(self.tabs))
        R.capsule(cr, x, y, ANCHO, self.H, 24)
        cr.set_source_rgba(*T.SURF_1, a)
        cr.fill()
        px = x + M + w * max(0.0, min(len(self.tabs) - 1.0, self.muelle.value))
        R.capsule(cr, px, y + M, w, self.H - 2 * M, 19)
        cr.set_source_rgba(*T.SURF_2, a)
        cr.fill()
        for i, (clave, ico, nom, activa, corre) in enumerate(self.tabs):
            cx = x + M + w * i
            R._record("rel:" + clave, cx, cy, w, self.H - 2 * M, pad=0, radius=19)
            t = R.Text(nom, T.F_SMALL, T.FG if activa else T.DIM)
            iw, tw = ico.size(cr)[0], t.size(cr)[0]
            ix = cx + (w - iw - 11 - tw) / 2.0
            ico.draw(cr, ix, cy, a)
            t.draw(cr, ix + iw + 11, cy, a)
            if corre:
                # Lo que sigue en marcha se ve desde cualquier pestana.
                cr.arc(cx + w - 16, cy - 14, 4.5, 0, 6.2832)
                cr.set_source_rgba(*T.ACCENT, a)
                cr.fill()
