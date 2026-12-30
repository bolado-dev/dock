# -*- coding: utf-8 -*-
"""Las formas del dock y como se pintan deprisa.

La regla que lo hace fluido: el contenido se dibuja UNA vez en una
textura (Lamina) y animar es mover texturas. Componer texto con Pango en
cada fotograma se comia el presupuesto entero, que a 120 Hz son 8 ms.
La textura se tira solo cuando cambia algo de dentro.
"""
import math

import cairo

import theme as T
import render as R
from spring import Spring

MARGEN = 14        # algun chip pinta un pelo fuera de su medida


class Lamina(object):
    """Un contenido ya dibujado, con las zonas pulsables que grabo."""

    def __init__(self, item, cr):
        self.item = item
        R.begin_frame()
        self.w, self.h = item.size(cr)
        self.surf = None
        self.zonas = []

    def sucia(self):
        self.surf = None

    def asegura(self):
        if self.surf is None:
            self.surf = R.lienzo(int(math.ceil(self.w)) + 2 * MARGEN,
                                 int(math.ceil(self.h)) + 2 * MARGEN)
            R.begin_frame()
            R.begin_hits()
            m = R.px(MARGEN)
            self.item.draw(cairo.Context(self.surf), m,
                           m + int(math.ceil(self.h)) / 2.0, 1.0)
            self.surf.flush()
            self.zonas = [(t, x - m, y - m, w, h, r)
                          for t, x, y, w, h, r in R.get_hits()]
            R.begin_hits()
        return self.surf

    def pinta(self, cr, x, y, a, k=1.0):
        """x, y: esquina de arriba a la izquierda del contenido."""
        s = self.asegura()
        if k > 0.999:
            # A pixel entero: es lo que hace que la copia salga tan
            # nitida como el original.
            cr.set_source_surface(s, R.px(x) - R.px(MARGEN),
                                  R.px(y) - R.px(MARGEN))
            cr.get_source().set_filter(cairo.FILTER_NEAREST)
            cr.paint_with_alpha(a) if a < 0.999 else cr.paint()
            return
        cr.save()
        cr.translate(x + self.w / 2.0, y + self.h / 2.0)
        cr.scale(k, k)
        cr.set_source_surface(s, -self.w / 2.0 - R.px(MARGEN),
                              -self.h / 2.0 - R.px(MARGEN))
        cr.get_source().set_filter(cairo.FILTER_BILINEAR)
        cr.paint_with_alpha(a)
        cr.restore()

    def zonas_en(self, x, y):
        self.asegura()
        x, y = R.px(x), R.px(y)
        return [(t, hx + x, hy + y, w, h, r)
                for t, hx, hy, w, h, r in self.zonas]


class Realce(object):
    """El rectangulo que se desliza de una zona a otra bajo el raton."""

    def __init__(self):
        self.m = [Spring(0, 0.20, 0.95) for _ in range(4)]
        self.a = Spring(0, 0.16, 1.0, 0.01)
        self.r = R.HOVER_R

    def pon(self, rect):
        self.r = rect[4]
        for s, v in zip(self.m, rect):
            s.set(v) if self.a.value > 0.05 else s.snap(v)
        self.a.set(1.0)

    def quita(self, ya=False):
        self.a.snap(0.0) if ya else self.a.set(0.0)

    def paso(self, dt):
        v = False
        for s in self.m + [self.a]:
            v |= s.step(dt)
        return v

    def pinta(self, cr, dx, dy, a=1.0):
        al = max(0.0, min(1.0, self.a.value)) * a
        x, y, w, h = (s.value for s in self.m)
        if al < 0.01 or w <= 1:
            return
        R.capsule(cr, dx + x, dy + y, w, h, min(self.r, h / 2.0))
        cr.set_source_rgba(1, 1, 1, T.HOVER_A * al)
        cr.fill()


class RealceBarra(Realce):
    """Como responde la barra al raton: lo que diga T.HOVER_BARRA."""

    def _datos(self, dy):
        x, y, w, h = (s.value for s in self.m)
        return max(0.0, min(1.0, self.a.value)), x, y + dy, w, h

    def debajo(self, cr, dy, forma):
        al, x, y, w, h = self._datos(dy)
        if al < 0.01 or w <= 1:
            return
        fx, fy, fw, fh = forma
        MODO = T.HOVER_BARRA
        if MODO == "caja":
            self.pinta(cr, 0, dy)
        elif MODO == "raya":
            l = min(w * 0.5, 34) * (0.4 + 0.6 * al)
            R.capsule(cr, x + (w - l) / 2.0, fy + fh - 11, l, 4)
            cr.set_source_rgba(1, 1, 1, 0.9 * al)
            cr.fill()
        elif MODO == "luz":
            cx, r = x + w / 2.0, max(70.0, w * 0.75)
            cr.save()
            cr.rectangle(fx, fy, fw, fh)
            cr.clip()
            cr.translate(cx, fy + fh)
            cr.scale(1, 0.95 * fh / r)
            g = cairo.RadialGradient(0, 0, 0, 0, 0, r)
            for p, v in ((0, 0.42), (0.35, 0.22), (0.7, 0.06), (1, 0)):
                g.add_color_stop_rgba(p, 1, 1, 1, v * al)
            cr.set_source(g)
            cr.paint()
            cr.restore()
        elif MODO == "borde":
            R.capsule(cr, x + 1, y + 1, w - 2, h - 2, min(self.r, h / 2.0))
            cr.set_source_rgba(1, 1, 1, 0.38 * al)
            cr.set_line_width(2)
            cr.stroke()

    def encima(self, cr, dy, forma, pinta, vivo):
        """Pinta el contenido de la barra, con lo que toque hacerle.
        'vivo' lo dibuja de nuevo en vez de copiar su textura: es lo que
        deja nitido el texto agrandado."""
        al, x, y, w, h = self._datos(dy)
        modo = T.HOVER_BARRA
        if al < 0.01 or w <= 1 or modo not in ("crece", "foco"):
            return pinta(cr)
        fx, fy, fw, fh = forma
        cr.save()
        cr.set_fill_rule(cairo.FILL_RULE_EVEN_ODD)
        if modo == "foco":
            pinta(cr)
            cr.rectangle(fx, fy, fw, fh)
            R.capsule(cr, x, y, w, h, min(self.r, h / 2.0))
            cr.set_source_rgba(*T.ISLAND, 0.62 * al)
            cr.fill()
            cr.restore()
            return
        cr.rectangle(fx - 60, fy - 80, fw + 120, fh + 80)
        cr.rectangle(x, y, w, h)
        cr.clip()
        pinta(cr)
        cr.restore()
        k = 1 + min(0.16, 16.0 / w) * al
        cr.save()
        cr.translate(x + w / 2.0, y + h / 2.0)
        cr.scale(k, k)
        cr.translate(-x - w / 2.0, -y - h / 2.0)
        cr.rectangle(x, y, w, h)
        cr.clip()
        vivo(cr)
        cr.restore()


class Pieza(object):
    """Una forma negra con contenido: el panel flotante o el aviso.

    Cambia de tamano con muelles, cruza el contenido viejo con el nuevo
    y aparece y se va con 'vis'. Donde se coloca lo decide quien la usa.
    """

    def __init__(self, vis=(0.34, 0.86)):
        self.sp_w = Spring(300, 0.38, 0.82)
        self.sp_h = Spring(100, 0.40, 0.88)
        self.sp_x = Spring(0, 0.38, 0.88)               # centro
        self.sp_vis = Spring(0.0, vis[0], vis[1], 0.01)
        self.sp_fade = Spring(1.0, 0.24, 1.0, 0.01)
        self.sp_luz = Spring(0.0, T.SP_GLOW_RESP, T.SP_GLOW_DAMP, 0.01)
        self.realce = Realce()
        self.clave = None
        self.lam = self.previa = None
        self.abierta = False
        self.luz = self.luz_obj = None
        self.late = False
        self.fase = self.acum = 0.0

    @property
    def visible(self):
        return self.lam is not None

    @property
    def quieta(self):
        return self.abierta and self.sp_w.settled and self.sp_h.settled \
            and self.sp_x.settled

    def pon(self, clave, item, w, h, x, cr):
        """w, h: tamano final de la forma. x: su centro."""
        nueva = Lamina(item, cr)
        if self.lam is None:
            # Nace ya con su tamano: solo entra. Crecer ademas mientras
            # aparece son dos gestos a la vez para decir una cosa.
            self.sp_w.snap(w)
            self.sp_h.snap(h)
            self.sp_x.snap(x)
            self.sp_fade.snap(1.0)
            self.previa = None
            self.realce.quita(True)
        elif clave != self.clave:
            self.previa = self.lam
            self.sp_fade.snap(0.0)
            self.sp_fade.set(1.0)
            self.realce.quita(True)
        cambia = clave != self.clave or not self.abierta
        self.lam, self.clave = nueva, clave
        self.sp_w.set(w)
        self.sp_h.set(h)
        self.sp_x.set(x)
        self.abierta = True
        self.sp_vis.set(1.0)
        return cambia

    def cierra(self):
        if self.abierta:
            self.abierta = False
            self.sp_vis.set(0.0)
            self.sp_luz.set(0.0)
            self.realce.quita()

    def pon_luz(self, color, late):
        if late and not self.late:
            self.fase = 0.0
        self.late = late
        self.luz_obj = color
        if color is not None and self.luz is None:
            self.luz = color
        self.sp_luz.set(1.0 if color is not None else 0.0)

    def paso(self, dt):
        """(se mueve, solo late)"""
        if self.lam is None:
            return False, False
        v = self.realce.paso(dt)
        for s in (self.sp_w, self.sp_h, self.sp_x, self.sp_vis,
                  self.sp_fade, self.sp_luz):
            v |= s.step(dt)
        if self.previa is not None and self.sp_fade.settled:
            self.previa = None
        if self.luz_obj is not None and self.luz is not None:
            k = min(1.0, dt * T.GLOW_LERP)
            col = tuple(c + (o - c) * k
                        for c, o in zip(self.luz, self.luz_obj))
            v |= max(abs(c - o) for c, o in zip(col, self.luz_obj)) > 0.004
            self.luz = col
        if not self.abierta and self.sp_vis.settled:
            self.lam = self.previa = self.luz = None
            self.late = False
            return True, False
        late = self.late and self.sp_luz.value > 0.004
        if late:
            self.fase = (self.fase + dt / T.GLOW_PULSO_S) % 1.0
        return v, late

    def alfa(self):
        return max(0.0, min(1.0, self.sp_vis.value))

    def pinta_dentro(self, cr, x, y, w, h, a):
        """Luz, realce y contenido. La silueta ya esta recortada."""
        if self.luz is not None and self.sp_luz.value > 0.004:
            al, crece = self.sp_luz.value * T.GLOW_IN_A * a, 0.0
            if self.late:
                lat = 0.5 - 0.5 * math.cos(2 * math.pi * self.fase)
                al *= 1.0 - T.GLOW_PULSO * lat
                crece = T.GLOW_PULSO_CRECE * lat
            R.resplandor_dentro(cr, x, y, w, h, self.luz, al, crece)
        f = max(0.0, min(1.0, self.sp_fade.value))
        if self.previa is not None and f < 0.999:
            self._lamina(cr, self.previa, x, y - 10 * f, w, h, a * (1.0 - f))
        ox, oy = self.origen(x, y, w, h)
        self.realce.pinta(cr, ox, oy, a * f)
        self._lamina(cr, self.lam, x, y + 10 * (1.0 - f), w, h, a * f)

    @staticmethod
    def _lamina(cr, lam, x, y, w, h, a):
        util = max(0.0, w - 2 * T.PAD_PILL)
        k = max(T.ENCAJE_MIN, min(1.0, util / max(1.0, lam.w)))
        lam.pinta(cr, x + (w - lam.w) / 2.0, y + (h - lam.h) / 2.0, a, k)

    def origen(self, x, y, w, h):
        return (R.px(x + (w - self.lam.w) / 2.0),
                R.px(y + (h - self.lam.h) / 2.0))
