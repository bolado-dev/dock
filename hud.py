# -*- coding: utf-8 -*-
"""El recuadro translucido del centro: volumen, brillo y cargador.

El desenfoque lo hace el dock y no picom. El picom instalado (el fork de
2021) sabe poner un desenfoque pero no fundirlo: mientras la ventana se
desvanecia el fondo seguia borroso del todo, y al ocultarla volvia nitido
de golpe. Aqui el fondo borroso es parte del dibujo, asi que la opacidad
de la ventana se lo lleva todo a la vez.

El precio: es una foto de lo que habia detras al aparecer, no un cristal
en vivo. Dura segundo y medio y va muy borroso; no se nota.
"""
import cairo
import gi
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gtk

import theme as T
import render as R
from spring import Spring


class Hud(object):
    TIPOS = ("volume", "brightness", "power", "teclado")

    def __init__(self, dock):
        self.d = dock
        self.act = None
        self.fondo = None
        self.sp_a = Spring(0.0, T.HUD_ENTRA, 1.0, 0.01)
        w = self.win = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        # Clase Dock: es la que picom.conf deja sin sombra, sin esquinas y
        # sin desenfoque suyos.
        w.set_wmclass("dockhud", "Dock")
        w.set_app_paintable(True)
        w.set_decorated(False)
        w.set_resizable(False)
        w.set_type_hint(Gdk.WindowTypeHint.DOCK)
        w.set_keep_above(True)
        w.set_accept_focus(False)
        w.stick()
        vis = w.get_screen().get_rgba_visual()
        if vis:
            w.set_visual(vis)
        w.connect("draw", self._dibuja)
        w.realize()
        # No es un mando: se ve y se atraviesa.
        w.get_window().input_shape_combine_region(cairo.Region(), 0, 0)

    def colocar(self, g):
        L = int(round(T.HUD_LADO * R.ESC))
        self.win.set_size_request(L, L)
        self.win.resize(L, L)
        self.x, self.y = g.x + (g.width - L) // 2, g.y + (g.height - L) // 2
        self.win.move(self.x, self.y)

    def _mira_detras(self):
        """Lo que hay ahora mismo en ese sitio de la pantalla, borroso.

        Encoger mucho y volver a crecer de dos en dos: cada paso
        suaviza el anterior y sale un degradado limpio, sin cuadros, en
        una fraccion de lo que cuesta un desenfoque de verdad.
        """
        L = int(round(T.HUD_LADO * R.ESC))
        M = int(round(T.HUD_MARGEN * R.ESC))
        lado = L + 2 * M
        raiz = self.win.get_screen().get_root_window()
        x, y = max(0, self.x - M), max(0, self.y - M)
        self.fondo = None
        pb = Gdk.pixbuf_get_from_window(
            raiz, x, y, min(lado, raiz.get_width() - x),
            min(lado, raiz.get_height() - y))
        if pb is None:
            return
        BI = GdkPixbuf.InterpType.BILINEAR
        n = T.HUD_GRANO
        pb = pb.scale_simple(n, n, BI)
        while n < lado:
            n = min(lado, n * 2)
            pb = pb.scale_simple(n, n, BI)
        self.fondo = Gdk.cairo_surface_create_from_pixbuf(pb, 1, None)
        self.fondo.set_device_scale(R.ESC, R.ESC)

    def pon(self, act):
        """El aviso que toca, o None para irse."""
        if act is None:
            # Se desvanece ensenando lo ultimo que tenia.
            self._ritmo(T.HUD_SALE)
            self.sp_a.set(0.0)
            return
        if self.act is None:
            # Solo al aparecer: con el recuadro puesto, la foto lo
            # sacaria a el.
            self._mira_detras()
            self.win.set_opacity(0.0)
            self.win.show_all()
            self.win.get_window().raise_()
        self.act = act
        self._ritmo(T.HUD_ENTRA)
        self.sp_a.set(1.0)
        self.win.queue_draw()

    def _ritmo(self, response):
        self.sp_a.configure(response, 1.0)

    def paso(self, dt, nivel):
        if self.act is None:
            return False
        v = self.sp_a.step(dt)
        self.win.set_opacity(max(0.0, min(1.0, self.sp_a.value)))
        if not v and self.sp_a.target == 0.0:
            self.act = self.fondo = None
            self.win.hide()
            return False
        if nivel:
            self.win.queue_draw()
        return v

    def _dibuja(self, _w, cr):
        L = T.HUD_LADO
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)
        cr.scale(R.ESC, R.ESC)
        R.capsule(cr, 0, 0, L, L, T.HUD_R)
        if self.fondo is not None:
            cr.set_source_surface(self.fondo, -T.HUD_MARGEN, -T.HUD_MARGEN)
            cr.fill_preserve()
        cr.set_source_rgba(*T.HUD_FONDO)
        cr.fill()
        R.capsule(cr, 1, 1, L - 2, L - 2, T.HUD_R - 1)
        cr.set_source_rgba(1, 1, 1, 0.10)
        cr.set_line_width(1.5)
        cr.stroke()
        if self.act is None:
            return True
        d, tipo, col = self.act.data, self.act.kind, T.FG
        if tipo == "teclado":
            # Sin barra: aqui no hay un nivel, hay un nombre.
            for txt, fuente, y, alfa in (
                    (d.get("siglas", ""), T.F_HUD_TEC, 0.43, 1.0),
                    (d.get("nombre", ""), T.F_SUB, 0.80, 0.85)):
                t = R.Text(txt, fuente, col)
                t.draw(cr, (L - t.size(cr)[0]) / 2.0, L * y, alfa)
            return True
        if tipo == "power":
            on, pct = d.get("charging"), int(d.get("pct") or 0)
            col = T.GREEN if on else T.FG
            icono = R.Pila(pct, on, h=84)
            frac, pie = pct / 100.0, "%d%%" % pct
        else:
            frac = max(0.0, min(1.0, self.d.sp_nivel.value))
            pct = int(round(self.d.sp_nivel.target * 100))
            pie = "%d%%" % pct
            if tipo == "brightness":
                icono = R.Text(T.G_SUN, T.F_HUD, col)
            elif d.get("muted"):
                pie, frac, col = "Silenciado", 0.0, T.DIM
                icono = R.Simbolo("vol", 124, col, 0.0, False)
            else:
                icono = R.Simbolo("vol", 124, col, frac)
        t = icono
        t.draw(cr, (L - t.size(cr)[0]) / 2.0, L * 0.38, 1.0)
        x, w, h = 40, L - 80, 12
        y = L * 0.70
        R.capsule(cr, x, y, w, h)
        cr.set_source_rgba(1, 1, 1, 0.18)
        cr.fill()
        if frac > 0.002:
            R.capsule(cr, x, y, max(h, w * frac), h)
            cr.set_source_rgba(*col, 0.95)
            cr.fill()
        t = R.Text(pie, T.F_SUB, T.FG)
        t.draw(cr, (L - t.size(cr)[0]) / 2.0, L * 0.85, 0.85)
        return True
