# -*- coding: utf-8 -*-
"""La fila de aplicaciones del dock: iconos, lupa, marcas y botes.

No sabe donde esta en la pantalla: trabaja con la x relativa a su borde
izquierdo EN REPOSO y le dice al dock cuanto sobresale por cada lado.
"""
import math
import time

import cairo

import theme as T
import render as R
import ventanas as V
from piezas import Lamina
from spring import Spring


def _mezcla(a, b, k):
    return a + (b - a) * k


def _acota(v, lo, hi):
    return max(lo, min(hi, v))


class Item(object):
    def __init__(self, app, vida=0.0):
        self.app = app                                  # None = separador
        self.clave = app.clave if app else None
        self.ventanas = []
        self.urgente = self.fija = False
        self.sp_vida = Spring(vida, 0.42, 0.80, 0.01)   # entra y sale
        self.sp_esc = Spring(1.0, 0.24, 0.90, 0.01)     # lupa
        self.sp_salto = Spring(0.0, 0.40, 0.55)         # bote al lanzar
        self.sp_foco = Spring(0.0, 0.34, 0.85, 0.01)    # punto > pildora
        self.lanzando = None            # (hasta cuando, ventanas que habia)
        self.img = V.cargar_icono(
            app.icono, int(math.ceil(T.DK_ICONO * T.DK_LUPA))) if app else None
        self.margen = V.factor_margen(self.img) if self.img else 1.0
        # El de reposo, ya a su tamano: reducir el grande con el filtro
        # bueno costaba 0,5 ms POR ICONO y por fotograma.
        self.fijo = self._reduce() if self.img else None

    def _reduce(self):
        L = T.DK_ICONO
        s = R.lienzo(L, L)
        cr = cairo.Context(s)
        iw, ih = self.img.get_width(), self.img.get_height()
        k = L * self.margen / float(max(iw, ih))
        cr.translate((L - iw * k) / 2.0, (L - ih * k) / 2.0)
        cr.scale(k, k)
        cr.set_source_surface(self.img, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_BEST)
        cr.paint()
        s.flush()
        return s

    def pinta(self, cr, cx, pie, lado, a):
        if self.img is None:
            return
        if abs(lado - T.DK_ICONO) < 0.3:
            cr.set_source_surface(self.fijo, R.px(cx - lado / 2.0),
                                  R.px(pie - lado))
            cr.get_source().set_filter(cairo.FILTER_NEAREST)
            cr.paint_with_alpha(a) if a < 0.999 else cr.paint()
            return
        iw, ih = self.img.get_width(), self.img.get_height()
        k = lado * self.margen / float(max(iw, ih))
        cr.save()
        cr.translate(cx - iw * k / 2.0, pie - lado + (lado - ih * k) / 2.0)
        cr.scale(k, k)
        cr.set_source_surface(self.img, 0, 0)
        cr.get_source().set_filter(cairo.FILTER_BILINEAR)
        cr.paint_with_alpha(a) if a < 0.999 else cr.paint()
        cr.restore()

    def reescala(self):
        self.fijo = self._reduce() if self.img else None

    def muelles(self):
        return self.sp_vida, self.sp_esc, self.sp_salto, self.sp_foco

    def ancho(self, lupa=False, final=False):
        v = self.sp_vida.target if final else max(0.0, self.sp_vida.value)
        if self.app is None:
            return T.DK_SEP * v
        e = self.sp_esc.value if lupa else 1.0
        return (T.DK_ICONO * e + T.DK_HUECO) * v

    def bota(self):
        # Un empujon de velocidad: del arco se encarga el propio muelle.
        self.sp_salto.vel = T.DK_SALTO * self.sp_salto.w * 1.7


class Bandeja(object):
    def __init__(self, on_change):
        self.on_change = on_change
        self.items = []
        self.foco = None
        self.px = 0.0               # ultima x del raton: ancla de la lupa
        self.sobre = None
        self.texto = ""
        self._et = None             # (texto, lamina) del nombre
        self.sp_et = Spring(0.0, 0.26, 1.0, 0.01)       # nombre
        self.sp_etx = Spring(0.0, 0.26, 0.90)
        self.catalogo = V.Catalogo(self.sincroniza)
        self.vent = None
        self._reparte([], None, inicial=True)
        self.vent = V.Ventanas(self.sincroniza)

    # ------------------------------------------------------------ datos

    def sincroniza(self):
        if self.vent is not None:
            self._reparte(self.vent.lista, self.vent.foco)
            self.on_change()

    def _reparte(self, ventanas, foco, inicial=False):
        grupos, extra = {}, []
        for wid, inst, clase, urg in ventanas:
            app = self.catalogo.de_ventana(inst, clase)
            if app.clave not in grupos:
                grupos[app.clave] = []
                extra.append(app)
            grupos[app.clave].append((wid, urg))
        fijas = [self.catalogo.por_id[i] for i in V.leer_fijas()
                 if i in self.catalogo.por_id]
        claves = {a.clave for a in fijas}
        # Las no fijadas conservan el orden en que ya estaban: si
        # siguieran el de bspwm bailarian al mover una ventana.
        viejos = [it.clave for it in self.items]
        extra = [a for a in extra if a.clave not in claves]
        extra.sort(key=lambda a: viejos.index(a.clave)
                   if a.clave in viejos else len(viejos))
        orden = fijas + ([None] if extra and fijas else []) + extra

        tengo = {it.clave: it for it in self.items}
        nuevos = []
        for app in orden:
            k = app.clave if app else None
            it = tengo.pop(k, None) or Item(app, 1.0 if inicial else 0.0)
            it.sp_vida.set(1.0)
            it.fija = k in claves
            vs = grupos.get(k, [])
            it.ventanas = [w for w, _u in vs]
            it.urgente = any(u for _w, u in vs)
            it.sp_foco.set(1.0 if foco in it.ventanas else 0.0)
            if it.lanzando and len(it.ventanas) > it.lanzando[1]:
                it.lanzando = None
            nuevos.append(it)
        # Las que se van encogen en su sitio y se borran al asentarse.
        for it in tengo.values():
            it.sp_vida.set(0.0)
            it.ventanas, it.lanzando = [], None
            it.sp_foco.set(0.0)
            nuevos.insert(min(self.items.index(it), len(nuevos)), it)
        self.items = nuevos
        self.foco = foco

    def busca(self, clave):
        return next((i for i in self.items
                     if i.app and i.clave == clave), None)

    @property
    def arrancando(self):
        return any(i.lanzando for i in self.items)

    # -------------------------------------------------------- geometria

    def ancho(self, final=False):
        return sum(i.ancho(final=final) for i in self.items)

    def fila(self):
        """(lo que sobresale por la izquierda, por la derecha, columnas).

        El punto que hay bajo el raton no se mueve al crecer los iconos:
        se busca a que parte de que icono corresponde EN REPOSO y se
        cuelga la fila de ahi. Asi el que crece es siempre el senalado.
        """
        u = _acota(self.px, 0.0, self.ancho())
        cols, x, r0, ancla = [], 0.0, 0.0, None
        for it in self.items:
            r, a = it.ancho(), it.ancho(True)
            if ancla is None and u < r0 + r:
                ancla = x + (u - r0) * a / r
            cols.append((it, x, a))
            x += a
            r0 += r
        izq = u - (x if ancla is None else ancla)
        return -izq, x + izq - r0, [(it, izq + cx, a) for it, cx, a in cols]

    @property
    def asoma(self):
        """Si algo sobresale por encima de la barra."""
        return (self.sobre is not None or self.sp_et.value > 0.004
                or any(not i.sp_salto.settled or i.sp_esc.value > 1.001
                       for i in self.items))

    # ------------------------------------------------------------ raton

    def senala(self, px):
        """El raton esta en esa x (None = fuera). True si cambia el
        senalado."""
        antes = self.sobre
        self.sobre = None
        if px is not None:
            self.px = px
            x = 0.0
            for it in self.items:
                a = it.ancho()
                if x <= px < x + a:
                    self.sobre = it if it.app and it.sp_vida.target else None
                x += a
        alc = T.DK_ALCANCE * (T.DK_ICONO + T.DK_HUECO)
        x = 0.0
        for it in self.items:
            a = it.ancho()
            d = abs(self.px - (x + a / 2.0))
            x += a
            k = (math.cos(math.pi / 2 * d / alc) ** 2
                 if self.sobre and d < alc else 0.0)
            it.sp_esc.set(1.0 + (T.DK_LUPA - 1.0) * k)
        if self.sobre:
            if self.sp_et.value < 0.05:
                self.sp_etx.snap(self.px)
            self.texto = self.sobre.app.nombre
        self.sp_et.set(1.0 if self.sobre else 0.0)
        return antes is not self.sobre

    def paso(self, dt):
        vivo = self.sp_et.step(dt)
        for it in self.items:
            for s in it.muelles():
                vivo |= s.step(dt)
            if it.lanzando and it.sp_salto.settled:
                if time.monotonic() > it.lanzando[0]:
                    it.lanzando = None
                else:
                    it.bota()
                    vivo = True
        if self.sobre:
            for it, x, a in self.fila()[2]:
                if it is self.sobre:
                    self.sp_etx.set(x + a / 2.0)
        vivo |= self.sp_etx.step(dt)
        if any(not i.sp_vida.target and i.sp_vida.value <= 0
               for i in self.items):
            self.items = [i for i in self.items
                          if i.sp_vida.target or i.sp_vida.value > 0]
        return vivo

    # --------------------------------------------------------- acciones

    def activar(self, it):
        """Sin abrir, la lanza; abierta, salta a ella; si ya tiene el
        foco, pasa a su siguiente ventana."""
        v = it.ventanas
        if not v:
            self.lanzar(it)
            return
        sig = v[(v.index(self.foco) + 1) % len(v)] if self.foco in v else v[0]
        V.bspc("node", str(sig), "-f")

    def lanzar(self, it):
        if not it.app.orden or it.lanzando:
            return
        it.lanzando = (time.monotonic() + T.DK_SALTO_S, len(it.ventanas))
        it.bota()
        V.lanzar(it.app.orden)

    def alterna_fija(self, it):
        fijas = V.leer_fijas()
        if it.fija:
            fijas = [i for i in fijas if i != it.clave]
        else:
            fijas.append(it.clave)
        V.guardar_fijas(fijas)
        self.sincroniza()

    # ---------------------------------------------------------- dibujo

    def reescala(self):
        self._et = None
        for it in self.items:
            it.reescala()

    def zonas(self, x0, base):
        """Llegan hasta el borde de la pantalla: tirando el raton abajo
        del todo se acierta siempre."""
        out = []
        for it, ix, an in self.fila()[2]:
            if it.app and it.sp_vida.target:
                alto = T.DK_ICONO * it.sp_esc.value + T.DK_INF
                out.append(("ap:" + it.clave, x0 + ix,
                            base + T.DK_INF - alto, an, alto, 0))
        return out

    def draw(self, cr, x0, base):
        """x0: borde izquierdo en reposo. base: pie de los iconos."""
        for it, ix, an in self.fila()[2]:
            v = _acota(it.sp_vida.value, 0.0, 1.2)
            if v < 0.02:
                continue
            cx = x0 + ix + an / 2.0
            al = min(1.0, v)
            if it.app is None:
                R.capsule(cr, cx - 1, base - T.DK_ICONO + 10,
                          2, T.DK_ICONO - 20, 1)
                cr.set_source_rgba(*T.DIM2, al)
                cr.fill()
                continue
            it.pinta(cr, cx, base - it.sp_salto.value,
                     T.DK_ICONO * it.sp_esc.value * v, al)
            if it.ventanas:
                # El lenguaje de los escritorios: gris si esta abierta,
                # pildora azul si tiene el foco.
                f = _acota(it.sp_foco.value, 0.0, 1.0)
                col = (T.RED if it.urgente else
                       tuple(_mezcla(p, q, f)
                             for p, q in zip(T.DIM, T.ACCENT)))
                n = 1 if f > 0.01 else min(3, len(it.ventanas))
                pw = _mezcla(6.0, 26.0, f)
                tot = n * pw + (n - 1) * 5
                for i in range(n):
                    R.capsule(cr, cx - tot / 2.0 + i * (pw + 5),
                              base + 9, pw, 6)
                    cr.set_source_rgba(*col, al)
                    cr.fill()

    def pinta_nombre(self, cr, x0, base):
        """El nombre, en una pildora que flota sobre el icono."""
        e = _acota(self.sp_et.value, 0.0, 1.0)
        if not self.texto or e < 0.01:
            return
        if self._et is None or self._et[0] != self.texto:
            self._et = (self.texto, Lamina(
                R.Text(self.texto, T.F_SUB, T.FG), cr))
        lam = self._et[1]
        w, h = lam.w + 36, T.DK_NOMBRE_H
        x = R.px(x0 + self.sp_etx.value - w / 2.0)
        y = R.px(base + T.DK_INF - T.H_DOCK - T.DK_NOMBRE_SEP - h
                  + 8 * (1.0 - e))
        R.capsule(cr, x, y, w, h)
        cr.set_source_rgba(*T.ISLAND, e)
        cr.fill()
        lam.pinta(cr, x + 18, y + (h - lam.h) / 2.0, e)


class Reposo(object):
    """Los dos lados de la barra, con los iconos en medio."""

    def __init__(self, izq, bandeja, der, cr):
        self.b = bandeja
        self.izq, self.der = Lamina(izq, cr), Lamina(der, cr)

    def sucia(self):
        self.izq.sucia()
        self.der.sucia()

    def ancho(self, final=False):
        return (self.izq.w + self.der.w + 2 * T.DK_GRUPO
                + self.b.ancho(final))

    def sitios(self, W, yb):
        """(x de cada lado, x de los iconos, pie de los iconos)."""
        si, sd, _c = self.b.fila()
        xi = (W - self.ancho()) / 2.0
        x0 = xi + self.izq.w + T.DK_GRUPO
        return (xi - si, x0 + self.b.ancho() + sd + T.DK_GRUPO, x0,
                yb + T.H_DOCK - T.DK_INF)

    def _y(self, lam, base):
        return base - T.DK_ICONO / 2.0 - lam.h / 2.0

    def pinta(self, cr, W, yb):
        xi, xd, x0, base = self.sitios(W, yb)
        self.izq.pinta(cr, xi, self._y(self.izq, base), 1.0)
        self.der.pinta(cr, xd, self._y(self.der, base), 1.0)
        self.b.draw(cr, R.px(x0), base)

    def pinta_viva(self, cr, W, yb):
        """Los dos lados, sin pasar por su textura."""
        xi, xd, _x0, base = self.sitios(W, yb)
        for lam, x in ((self.izq, xi), (self.der, xd)):
            lam.asegura()
            lam.item.draw(cr, R.px(x), R.px(self._y(lam, base)) + int(math.ceil(lam.h)) / 2.0, 1.0)
        R.begin_hits()          # las zonas buenas son las de la textura

    def zonas(self, W, yb):
        xi, xd, x0, base = self.sitios(W, yb)
        return (self.izq.zonas_en(xi, self._y(self.izq, base))
                + self.der.zonas_en(xd, self._y(self.der, base))
                + self.b.zonas(x0, base))
