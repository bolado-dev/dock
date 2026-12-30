# -*- coding: utf-8 -*-
"""Distribuciones de teclado: cual esta puesta y pasar a la siguiente.

Se cargan todas a la vez, como GRUPOS de XKB, y cambiar es decirle al
servidor X cual manda. La alternativa, un `setxkbmap es` en cada cambio,
sustituye el mapa entero: todos los programas lo recargan y sxhkd vuelve
a agarrar sus atajos cada vez.
"""
import ctypes
import subprocess

from gi.repository import GLib

import config as C
import sources

_NUCLEO = 0x0100          # XkbUseCoreKbd


class _Estado(ctypes.Structure):
    _fields_ = [("group", ctypes.c_ubyte), ("locked_group", ctypes.c_ubyte),
                ("base_group", ctypes.c_ushort),
                ("latched_group", ctypes.c_ushort),
                ("resto", ctypes.c_ubyte * 32)]


def _parte(codigo):
    """'es(nodeadkeys)' -> ('es', 'nodeadkeys')"""
    dis, _, var = codigo.partition("(")
    return dis, var.rstrip(")")


def _puestas():
    """(distribuciones, variantes, opciones) que tiene el servidor X."""
    try:
        r = subprocess.run(["setxkbmap", "-query"], timeout=3, text=True,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    d = dict(l.split(":", 1) for l in r.stdout.splitlines() if ":" in l)
    dis = d.get("layout", "").strip().split(",")
    var = d.get("variant", "").strip().split(",")
    return (dis, (var + [""] * len(dis))[:len(dis)],
            d.get("options", "").strip().split(","))


class Teclado(object):
    def __init__(self, al_cambiar):
        self.al_cambiar = al_cambiar
        # XKB no admite mas de cuatro grupos.
        self.lista = list(C.TECLADOS)[:4]
        self.actual = 0
        self._pend = None
        if self.varios:
            self.carga()
            self.lee()
            self._escucha()

    def _escucha(self):
        """El servidor avisa al cambiar de grupo, sea por el atajo o por
        otro programa. En conexion propia, para no mezclar los eventos
        con las preguntas de sources."""
        lib, _d = sources._x11()
        if not _d:
            return
        self._dpy = dpy = ctypes.c_void_p(lib.XOpenDisplay(None))
        if not dpy.value or not lib.XkbQueryExtension(
                dpy, None, None, None, None, None):
            return
        grupo = ctypes.c_ulong(0x10)               # XkbGroupStateMask
        mapa = ctypes.c_ulong(0x3)                 # NewKeyboardNotify
        lib.XkbSelectEventDetails(dpy, _NUCLEO, 2, grupo, grupo)
        lib.XkbSelectEventDetails(dpy, _NUCLEO, 0, mapa, mapa)
        lib.XFlush(dpy)
        GLib.io_add_watch(lib.XConnectionNumber(dpy), GLib.PRIORITY_DEFAULT,
                          GLib.IO_IN | GLib.IO_HUP, self._evento)

    def _evento(self, _fd, cond):
        if cond & GLib.IO_HUP:
            return False
        lib, _d = sources._x11()
        ev = (ctypes.c_long * 24)()                # lo que mide un XEvent
        while lib.XPending(self._dpy):
            lib.XNextEvent(self._dpy, ctypes.byref(ev))
            # El sexto campo dice que evento de XKB es. El 0 es un mapa
            # nuevo: un teclado recien enchufado, o ibus al arrancar,
            # llegan con el suyo y se llevarian las distribuciones.
            if ev[5] & 0xffffffff == 0 and self._pend is None:
                self._pend = GLib.timeout_add(500, self._repone)
        if self.lee():
            self.al_cambiar()
        return True

    def _repone(self):
        self._pend = None
        self.carga()
        return False

    @property
    def varios(self):
        return len(self.lista) > 1

    @property
    def siglas(self):
        return _parte(self.lista[self.actual][0])[0].upper()

    @property
    def nombre(self):
        return self.lista[self.actual][1]

    def carga(self):
        """Las de config.py, si no estan ya. Conserva modelo y opciones."""
        pares = [_parte(c) for c, _n in self.lista]
        quiero = [p[0] for p in pares], [p[1] for p in pares]
        hay = _puestas()
        if hay is None:
            return
        falta = C.TECLADO_ATAJO and C.TECLADO_ATAJO not in hay[2]
        if hay[:2] == quiero and not falta:
            return
        try:
            subprocess.run(["setxkbmap", "-layout", ",".join(quiero[0]),
                            "-variant", ",".join(quiero[1])]
                           + (["-option", C.TECLADO_ATAJO] if falta else []),
                           timeout=3)
        except (OSError, subprocess.SubprocessError):
            pass

    def lee(self):
        """True si ha cambiado desde la ultima vez. Es una pregunta al
        servidor X, sin procesos."""
        lib, dpy = sources._x11()
        if not dpy or not self.varios:
            return False
        e = _Estado()
        if lib.XkbGetState(ctypes.c_void_p(dpy), _NUCLEO, ctypes.byref(e)):
            return False
        antes, self.actual = self.actual, min(e.group, len(self.lista) - 1)
        return self.actual != antes

    def siguiente(self):
        """Pone la siguiente."""
        lib, dpy = sources._x11()
        if not dpy or not self.varios:
            return
        # Por si algo (ibus, otro setxkbmap) se ha llevado los grupos.
        self.carga()
        self.lee()
        n = (self.actual + 1) % len(self.lista)
        # El aviso a la pantalla lo da _evento, como con el atajo.
        lib.XkbLockGroup(ctypes.c_void_p(dpy), _NUCLEO, n)
        lib.XSync(ctypes.c_void_p(dpy), 0)
