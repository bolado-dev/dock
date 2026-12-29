# -*- coding: utf-8 -*-
"""Aplicaciones instaladas y ventanas abiertas, y como casan entre si."""
import json
import os
import shlex

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk

import config as C

# Ejecutables que no identifican a nadie: con ellos, cualquier .desktop
# que arranque por un envoltorio se quedaria con ventanas ajenas.
_GENERICOS = {"sh", "bash", "env", "python3", "python", "pkexec", "sudo",
              "kitty", "flatpak", "java"}


class App(object):
    def __init__(self, clave, nombre, orden=None, icono=None):
        self.clave, self.nombre = clave, nombre
        self.orden, self.icono = orden, icono


class Catalogo(object):
    def __init__(self, on_change):
        self._mon = Gio.AppInfoMonitor.get()
        self._mon.connect("changed", lambda *a: (self.leer(), on_change()))
        self.leer()

    def leer(self):
        self.por_id, self._idx = {}, {}
        flojas = []
        for info in Gio.AppInfo.get_all():
            did = info.get_id()
            if not did or not info.should_show():
                continue
            orden = info.get_commandline() or ""
            try:
                partes = [p for p in shlex.split(orden)
                          if not (len(p) == 2 and p[0] == "%")]
            except ValueError:
                partes = orden.split()
            limpio = " ".join(shlex.quote(p) for p in partes)
            if info.get_boolean("Terminal"):
                limpio = "%s %s" % (C.CMD_TERMINAL, limpio)
            app = App(did, info.get_display_name(), limpio, info.get_icon())
            self.por_id[did] = app
            wm = info.get_startup_wm_class()
            if wm:
                self._idx[wm.lower()] = app
            exe = os.path.basename(partes[0]) if partes else ""
            flojas.append((did[:-len(".desktop")].lower(), app))
            if exe and (exe not in _GENERICOS or did == exe + ".desktop"):
                flojas.append((exe.lower(), app))
        # StartupWMClass manda; id y ejecutable solo rellenan huecos.
        for k, app in flojas:
            self._idx.setdefault(k, app)

    def de_ventana(self, instancia, clase):
        # La instancia primero: las webapps de Chrome comparten clase
        # con el navegador y solo se distinguen por ella (crx_...).
        for k in (instancia, clase):
            app = self._idx.get((k or "").lower())
            if app:
                return app
        k = clase or instancia or "?"
        return App("clase:" + k.lower(), k, None,
                   Gio.ThemedIcon.new(k.lower()))


def cargar_icono(gicon, lado):
    tema = Gtk.IconTheme.get_default()
    for g in (gicon, Gio.ThemedIcon.new("application-x-executable")):
        if g is None:
            continue
        try:
            info = tema.lookup_by_gicon(g, lado,
                                        Gtk.IconLookupFlags.FORCE_SIZE)
            if info:
                return Gdk.cairo_surface_create_from_pixbuf(
                    info.load_icon(), 1, None)
        except GLib.Error:
            pass
    return None


_pix = {}


def pixbuf(gicon, lado):
    """El icono como pixbuf, para el menu. Con memoria: el menu se
    reconstruye con cada cambio."""
    k = (gicon.to_string() if gicon else "", lado)
    if k not in _pix:
        s = cargar_icono(gicon, lado)
        _pix[k] = s and Gdk.pixbuf_get_from_surface(
            s, 0, 0, s.get_width(), s.get_height())
    return _pix[k]


def factor_margen(sup):
    """Los iconos del tema traen ~12% de margen y los de terceros llegan
    al borde: sin igualarlos, estos parecen mas grandes. Manda el lado
    menos ocupado, para que un adorno que sobresale (los bigotes de
    kitty) no encoja el icono entero."""
    w, h, paso = sup.get_width(), sup.get_height(), sup.get_stride()
    sup.flush()
    d = bytes(sup.get_data())
    filas = [y for y in range(h)
             if max(d[y * paso + 3:y * paso + w * 4:4]) > 128]
    cols = [x for x in range(w) if max(d[x * 4 + 3::paso]) > 128]
    if not filas or not cols:
        return 1.0
    ocupa = min(filas[-1] - filas[0] + 1, cols[-1] - cols[0] + 1) \
        / float(max(w, h))
    return 0.88 / ocupa if ocupa > 0.93 else 1.0


def leer_fijas():
    try:
        with open(C.FIJAS) as f:
            return [x for x in json.load(f) if isinstance(x, str)]
    except (OSError, ValueError):
        return []


def guardar_fijas(lista):
    tmp = C.FIJAS + ".part"
    with open(tmp, "w") as f:
        json.dump(lista, f, indent=2, ensure_ascii=False)
    os.replace(tmp, C.FIJAS)


def lanzar(orden):
    # setsid: reiniciar el dock no puede llevarse lo que ha abierto.
    GLib.spawn_async(["/usr/bin/setsid", "-f", "/bin/sh", "-c",
                      "cd; %s >/dev/null 2>&1" % orden],
                     flags=GLib.SpawnFlags.DEFAULT)


def bspc(*args):
    try:
        Gio.Subprocess.new(["bspc", *args],
                           Gio.SubprocessFlags.STDERR_SILENCE)
    except GLib.Error:
        pass


class Ventanas(object):
    """Ventanas en vivo. Los eventos solo avisan de QUE algo cambio; el
    estado entero se lee de una vez con `bspc wm -d`, agrupando rafagas.
    """
    EVENTOS = ("node_add", "node_remove", "node_focus", "node_transfer",
               "node_flag", "node_state", "desktop_focus")

    def __init__(self, on_change):
        self.on_change = on_change
        self.lista = []          # [(id, instancia, clase, urgente)]
        self.foco = None
        self._pend = None
        self._suscribir()
        self.pedir()

    def _suscribir(self):
        try:
            p = Gio.Subprocess.new(["bspc", "subscribe", *self.EVENTOS],
                                   Gio.SubprocessFlags.STDOUT_PIPE)
        except GLib.Error:
            GLib.timeout_add_seconds(2, self._suscribir)
            return False
        self._proc = p
        self._st = Gio.DataInputStream.new(p.get_stdout_pipe())
        self._st.read_line_async(0, None, self._linea)
        return False

    def _linea(self, st, res):
        try:
            linea, _n = st.read_line_finish(res)
        except GLib.Error:
            linea = None
        if linea is None:        # bspwm reiniciado: se vuelve a enganchar
            GLib.timeout_add_seconds(2, self._suscribir)
            return
        self.pedir()
        st.read_line_async(0, None, self._linea)

    def pedir(self):
        if self._pend is None:
            self._pend = GLib.timeout_add(40, self._leer)

    def _leer(self):
        self._pend = None
        try:
            p = Gio.Subprocess.new(["bspc", "wm", "-d"],
                                   Gio.SubprocessFlags.STDOUT_PIPE)
            p.communicate_utf8_async(None, None, self._leido)
        except GLib.Error:
            pass
        return False

    def _leido(self, p, res):
        try:
            _ok, out, _e = p.communicate_utf8_finish(res)
            self.lista, self.foco = parsear(json.loads(out))
        except (GLib.Error, ValueError, KeyError, TypeError):
            return
        self.on_change()


def parsear(d):
    lista, foco = [], None

    def baja(n):
        if not n:
            return
        c = n.get("client")
        if c:
            lista.append((n["id"], c["instanceName"], c["className"],
                          c.get("urgent", False)))
        baja(n.get("firstChild"))
        baja(n.get("secondChild"))

    for m in d["monitors"]:
        for k in m["desktops"]:
            baja(k["root"])
            if (m["id"] == d["focusedMonitorId"]
                    and k["id"] == m["focusedDesktopId"]):
                foco = k["focusedNodeId"]
    return lista, foco
