#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Dock para bspwm, con todo lo que hace la isla.

Una sola ventana transparente a todo el ancho, pegada abajo. Dentro se
dibuja la capsula con cairo a 60fps. No se redimensiona la ventana X11
al expandirse: la ventana es siempre igual de grande y lo que cambia es
el dibujo. Redimensionar una ventana X11 no lo anima el compositor y se
veria a saltos; dibujando por dentro el control es total.
"""
import os
import sys
import time
import math
import locale
import calendar
import textwrap
import threading
import shlex
from collections import deque
import datetime
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib
import cairo

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import theme as T
import render as R
from spring import Spring
import sources
import controls
import notificaciones
import tiempos
import config as C
import hacking
import reloj
import calendario
import ventanas
from bandeja import Bandeja, Reposo
from piezas import Pieza, Realce, RealceBarra
from hud import Hud


# Sin esto, strftime usa la locale C y la fecha saldria "Sun 15 Nov".
# Con LANG=es_ES.UTF-8 queda "dom 15 nov".
try:
    locale.setlocale(locale.LC_TIME, "")
except locale.Error:
    pass


class _Fase(object):
    """Lee self.anim en el momento de dibujar.

    La fase del latido cambia en cada fotograma pero el contenido solo
    se reconstruye cuando cambia de verdad; pasando este objeto en vez
    del numero, el dibujado mira el valor de ESTE fotograma.
    """
    def __init__(self, isla):
        self._isla = isla

    @property
    def value(self):
        return self._isla.anim


class Contador(object):
    """Lo que una cifra necesita recordar para rodar: de que valor
    venia, a cual va y por donde va el camino.

    Vive en la isla y no en el objeto de dibujo porque el contenido se
    reconstruye cada vez que cambia algo: un dibujo no puede acordarse
    de nada entre fotogramas.
    """
    def __init__(self, texto=""):
        self.actual = self.previo = texto
        self.dir = 1               # +1 sube, -1 baja
        self.sp = Spring(1.0, response=T.SP_ROLL_RESP,
                         damping=T.SP_ROLL_DAMP, escala=0.01)

    @staticmethod
    def _valor(texto):
        """Las cifras del texto como numero, para saber si sube o baja.
        "23:58" son 2358 y "7%" son 7; lo que no tenga cifras devuelve
        None y entonces se rueda hacia arriba por convenio."""
        digitos = "".join(c for c in texto if c.isdigit())
        return int(digitos) if digitos else None

    @property
    def p(self):
        return self.sp.value

    def set(self, texto):
        """Devuelve True si hay rodillo nuevo que animar."""
        if texto == self.actual:
            return False
        # Si llega otro cambio a mitad de camino, lo de antes se da por
        # visto: el usuario sube el volumen de tres en tres y lo que
        # importa es la cifra nueva, no encadenar animaciones.
        # Hacia donde rueda. Bajar el volumen tiene que verse al reves
        # que subirlo: si los dos gestos se dibujan igual, la animacion
        # deja de decir nada y es solo adorno.
        antes, ahora = self._valor(self.actual), self._valor(texto)
        if antes is not None and ahora is not None:
            self.dir = -1 if ahora < antes else 1
        self.previo = self.actual
        self.actual = texto
        self.sp.snap(0.0)
        self.sp.set(1.0)
        return True


class Activity(object):
    """Algo que la isla muestra. 'pill' crece a lo ancho; 'card' crece
    tambien a lo alto y admite dos lineas."""
    def __init__(self, kind, prio, ttl, data, mode="pill"):
        self.kind = kind
        self.prio = prio
        self.data = data
        self.mode = mode
        self.born = time.monotonic()
        self.expires = None if ttl is None else self.born + ttl

    def alive(self, now):
        return self.expires is None or now < self.expires


class Dock(Gtk.Window):

    def __init__(self):
        super().__init__(type=Gtk.WindowType.TOPLEVEL)

        geo = Gdk.Display.get_default().get_monitor(0).get_geometry()
        self.W, self.H = geo.width, T.WIN_H

        self.set_app_paintable(True)
        self.set_decorated(False)
        self.set_resizable(False)
        # DOCK: bspwm no lo gestiona como ventana normal y se queda
        # encima sin entrar en el mosaico.
        self.set_type_hint(Gdk.WindowTypeHint.DOCK)
        self.set_keep_above(True)
        self.set_accept_focus(False)
        self.stick()
        vis = self.get_screen().get_rgba_visual()
        if vis:
            self.set_visual(vis)
        self.top = self._ventana_avisos()
        self.hud = Hud(self)
        self._colocar()
        self.get_screen().connect("size-changed", self._colocar)
        self.get_screen().connect("monitors-changed", self._colocar)

        self.add_events(Gdk.EventMask.SCROLL_MASK
                     | Gdk.EventMask.BUTTON_PRESS_MASK
                        | Gdk.EventMask.BUTTON_RELEASE_MASK
                        | Gdk.EventMask.POINTER_MOTION_MASK
                        | Gdk.EventMask.LEAVE_NOTIFY_MASK
                        | Gdk.EventMask.KEY_PRESS_MASK)
        self.connect("draw", self.on_draw)
        self.connect("button-press-event", self.on_click)
        self.connect("scroll-event", self.on_rueda)
        self.connect("button-release-event", self.on_release)
        self.connect("motion-notify-event", self.on_motion)
        self.connect("leave-notify-event", self.on_leave)
        self.connect("enter-notify-event", self.on_enter)
        self.connect("key-press-event", self.on_key)
        self.connect("realize", lambda *a: self.update_input_region())

        # Tres formas independientes: la barra, el panel que flota sobre
        # ella y los avisos, que bajan del borde de arriba en su propia
        # ventana.
        self.sp_bw = Spring(1300, response=0.42, damping=0.82)
        self.realce = RealceBarra()
        self.pan = Pieza()
        self.avi = Pieza(vis=(0.40, 0.90))
        self.reposo = None
        self.ancla = None         # x sobre la que se abre el panel
        self._pide = set()        # piezas por repintar
        self._antes = {}          # su zona en el fotograma anterior
        self._last_input_rect = self._last_input_avi = None
        self._suena_delante = False
        self._hover_en = None
        self._win_grab = self
        self._tick_id = None
        self._exp_id = None
        self._last = time.monotonic()


        # --- datos -----------------------------------------------------
        self.sys = sources.SystemInfo()
        self.bspwm = sources.Bspwm(self._on_bspwm)
        self.player = sources.Player(self._on_player)
        # Que ventana tiene el foco, para avisar de que el dictado esta
        # disponible. Solo se consulta cuando el foco cambia (ver
        # sources.Foco), no en bucle.
        self.foco = sources.Foco(self._on_foco)
        # Quien captura audio, sea quien sea. Ahora que la isla sabe
        # escuchar, lo honesto es que sea tambien la que avisa de que
        # alguien escucha.
        self.micro = sources.Micro(self._on_micro)
        # Avisa cuando una IA termina en una ventana que no estas
        # mirando, que es la unica vez que el aviso sirve de algo.
        self.trabajo = sources.Trabajo(self._on_fin_ia, C.TRABAJO_MINIMO)
        self.portapapeles = sources.Portapapeles(C.CLIP_MAX, C.CLIP_CADA)
        self.activities = {}
        # Ultimos niveles del microfono, para la onda del dictado. Tope
        # fijo: es una ventana deslizante, no un historial.
        self.dict_levels = deque(maxlen=T.DICT_BARS)
        # Lo que se DIBUJA, que persigue a dict_levels. Los niveles
        # llegan doce veces por segundo y la pantalla va a sesenta: sin
        # esta segunda lista la onda avanzaria a saltos de cinco
        # fotogramas, que es justo el tiron que se ve en una barra de
        # sonido mal hecha.
        self.dict_shown = deque(maxlen=T.DICT_BARS)
        self.wifi_nets = None
        self.cal_off = 0          # meses de desplazamiento respecto a hoy
        # Lo que hay detras del reloj: calendario, cronometro,
        # temporizador y pomodoro. La pestana se RECUERDA entre
        # aperturas: si estas midiendo algo, volver a la hora y tener
        # que buscar la pestana otra vez seria el camino largo.
        self.tiempos = tiempos.Tiempos(C.POMO_TRABAJO, C.POMO_CORTO,
                                       C.POMO_LARGO, C.POMO_CADA)
        self.reloj_tab = "cal"
        self._fin = {}            # temporizadores exactos de fin de cuenta
        self._ult_t = {}          # ultimo texto visto de cada contador
        self.dnd = False          # no molestar
        self.oculto = False
        self._hide_id = None
        # None hasta el primer informe de bspwm: asi el notch no se
        # asoma en el arranque, que no es un cambio de escritorio.
        self._ws_prev = None
        # Muelle del desplazamiento vertical: 0 = visible, negativo =
        # replegado hacia arriba.
        self.sp_y = Spring(0, response=0.34, damping=0.92)
        # Un muelle de anchura por escritorio. El que deja de estar
        # activo se encoge mientras el nuevo crece, los dos con los
        # mismos parametros: como lo que uno pierde lo gana el otro en
        # el mismo instante, el ancho total no varia y el azul parece
        # DESLIZARSE hasta su sitio en vez de saltar.
        # Posicion de la pildora del indicador de escritorios.
        self._ws = self._ws_salida = None
        # Crecimiento de la pildora al aterrizar en un escritorio.
        self.sp_pop = Spring(1.0, T.SP_POP_RESP, T.SP_POP_DAMP, 0.01)
        self.app_menu = None      # clave de la app con el menu abierto
        self.launch = None        # estado del lanzador de aplicaciones
        self.emo = None           # estado del selector de emoji
        self.wall = None          # estado del selector de fondos
        self.hks = None           # y del de maquinas de Hack The Box
        self.port = None          # estado del historial del portapapeles
        self.emo_destino = {}     # ventana donde ira el emoji
        self.apps = []            # indice de .desktop (se llena en diferido)
        self.wins = []            # ventanas abiertas (se lee al abrir)
        self._drag = None
        self.anim = 0.0           # fase 0..1 de las animaciones ciclicas
        self._was_charging = None # para detectar el flanco de enchufado

        # Realce de hover: en vez de que cada elemento se dibuje distinto
        # al pasar por encima, hay UN solo rectangulo que se desliza
        # entre zonas. Asi el cambio de un elemento a otro es continuo
        # (como el menu de macOS) y no un parpadeo de dos estados.
        self.hover = None
        self._pulso_acum = 0.0
        self.pw = None            # estado del campo de contrasena
        self.resp = None          # respuesta en linea a una notificacion
        self.known = set()        # perfiles de red ya guardados
        self.caret_on = True
        self._blink_id = None
        self._seat = None          # captura activa (puntero/teclado)
        self._dentro = False       # el raton, encima de la isla
        # La fase del ciclo de 1,4 s, envuelta para que los dibujos la
        # lean EN VIVO: el contenido no se reconstruye en cada fotograma.
        self.sp_anim = _Fase(self)
        self._cont = {}            # cifras que ruedan, por nombre
        # Medidor. Sin numeros, "optimizar" es mover cosas de sitio: lo
        # que se mide es a cuantos fotogramas se va de verdad, cuanto
        # cuesta cada uno y cuantas veces se reconstruye el contenido,
        # que es lo caro. Solo con DOCK_DEBUG.
        self._prof = {"tick": 0, "draw": 0, "ms": 0.0, "max": 0.0,
                      "refresh": 0}
        self._per_ms = None        # periodo de fotograma, se calcula al usar
        self._tick_ms = 0          # el que tiene AHORA el bucle
        self._grab_guard = None
        # Mas rapidos que los de la isla (0.38-0.50): el hover tiene que
        # sentirse inmediato, no "animado". Amortiguacion alta para que
        # no rebote al llegar a la zona.
        # Entrada del indicador de dictado disponible. Con rebote (0.7):
        # es un aviso de que algo se ha encendido, y un pequeño remate
        # al llegar lo hace notar sin tener que parpadear para siempre.
        # Nivel de volumen y brillo. Sin muelle, la barra SALTA al valor
        # nuevo: el evento trae un numero y se pinta tal cual, asi que
        # subir el volumen de 30 a 70 era un corte, no un movimiento.
        # Rapido y sin rebote: esto no es una entrada en escena, es un
        # mando respondiendo, y un rebote ahi se lee como imprecision.
        self.sp_nivel = Spring(0.0, response=T.SP_NIVEL_RESP,
                               damping=T.SP_NIVEL_DAMP, escala=0.01)
        self._nivel_de = None      # de que es el nivel que lleva dentro
        # Por donde va la marca de la pestana activa del reloj.
        self.sp_tab = Spring(0.0, response=0.32, damping=0.86, escala=0.005)
        self.sp_rec = Spring(0.0, response=0.34, damping=0.70, escala=0.01)
        self._cursor_ptr = None
        self.fifo = sources.Fifo(sources.FIFO, self.on_event)
        # Carga de la maquina. Se muestrea sola cada dos segundos; la
        # isla solo se entera para repintar, y solo si hay algo a la
        # vista que lo enseñe.
        self.carga = sources.Carga(self._on_carga)
        # Lo que se PINTA de la carga no es la ultima muestra, es un
        # valor que se desliza hacia ella. Se muestrea cada 150 ms con
        # el panel abierto y cada dos segundos sin el, y saltar de un
        # valor al siguiente se ve como un tiron por mucho que el dato
        # sea correcto.
        self.sp_cpu = Spring(0.0, response=0.30, damping=1.0, escala=0.01)
        self.carga_cols = []       # por nucleo, suavizado
        # Las dos columnas del notch. Listas de un elemento y no
        # numeros sueltos porque el dibujo las lee EN VIVO: el
        # contenido no se reconstruye en cada muestra.
        self.barra_cpu = [0.0]
        self.barra_mem = [0.0]

        # Servidor de notificaciones. La isla toma el nombre de D-Bus y
        # recibe los avisos de primera mano: es la unica forma de tener
        # el avatar, porque un relevo pierde los pixeles que manda
        # Electron y llega tarde al temporal que escribe Chrome.
        self.notis = None
        if C.SERVIDOR_NOTIS:
            notificaciones.para_dunst()
            self.notis = notificaciones.Servidor(self.on_event,
                                                 lado=T.NOTI_AVATAR)

        if os.environ.get("DOCK_DEBUG"):
            GLib.timeout_add_seconds(1, self._prof_dump)

        self._hack_pedidos = set()
        self._hack_de, self._hack_desde, self._hack_vez = None, 0.0, 0.0
        self._hack_firma = hacking.firma()
        self._vpn_habia = bool(self.sys._addr(C.IFACE_VPN))
        self._vpn_min = time.monotonic()

        # Un unico temporizador de 1 s para reloj y enchufe: dos
        # separados despertaban el proceso el doble de veces para hacer
        # el mismo trabajo.
        GLib.timeout_add_seconds(1, self._tick_1s)
        # 15 s y no 5: este ciclo lanza wpctl e ip como subprocesos, y
        # ni la IP ni el volumen cambian solos. La bateria, que si
        # interesa al instante, va por _poll_power, que solo lee sysfs.
        GLib.timeout_add_seconds(15, self._tick_sys)

        self.bandeja = Bandeja(self._on_bandeja)
        self.reposo = self.build_idle(self._measure_ctx())
        self.show_all()
        self.top.show_all()
        self.refresh(initial=True)
        # Indexar 275 .desktop son ~20 ms: poco, pero no hay razon para
        # gastarlos antes de que la barra este en pantalla.
        GLib.idle_add(self._index_apps)
        # Lo fija la isla y no launch.sh: asi AUTOHIDE es la unica
        # fuente de verdad y no pueden quedar descuadrados.
        controls.bspwm("config", "bottom_padding",
                       "0" if T.AUTOHIDE else str(T.H_DOCK))
        if T.AUTOHIDE:
            GLib.timeout_add(1200, self._quiza_ocultar)

    def _ventana_avisos(self):
        w = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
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
        w.set_size_request(T.AVISO_W, T.AVISO_H)
        w.add_events(Gdk.EventMask.SCROLL_MASK
                     | Gdk.EventMask.BUTTON_PRESS_MASK
                     | Gdk.EventMask.POINTER_MOTION_MASK
                     | Gdk.EventMask.ENTER_NOTIFY_MASK
                     | Gdk.EventMask.LEAVE_NOTIFY_MASK
                     | Gdk.EventMask.KEY_PRESS_MASK)
        w.connect("draw", lambda _w, cr: self._dibuja_avi(cr))
        w.connect("button-press-event", self.on_click)
        w.connect("scroll-event", self.on_rueda)
        w.connect("motion-notify-event", self.on_motion)
        w.connect("leave-notify-event", self.on_leave)
        w.connect("key-press-event", self.on_key)
        return w

    def _colocar(self, *_a):
        """Abajo del todo. Se repite al cambiar de resolucion: el borde
        inferior, a diferencia del de arriba, se mueve con ella."""
        d = Gdk.Display.get_default()
        g = (d.get_primary_monitor() or d.get_monitor(0)).get_geometry()
        self.W = g.width
        self._last_input_rect = None
        self.set_size_request(self.W, self.H)
        self.resize(self.W, self.H)
        self.move(g.x, g.y + g.height - self.H)
        self.top.move(g.x + (g.width - T.AVISO_W) // 2, g.y)
        self.hud.colocar(g)
        self.queue_draw()

    # ------------------------------------------------------------ datos

    def _on_bandeja(self):
        self._al_frente()
        act = self.activities.get("panel")
        if act is not None and act.data.get("which") == "app":
            it = self.bandeja.busca(self.app_menu)
            if it is None or not it.sp_vida.target:
                self._close_panel()
        self._mira_musica()
        self.refresh()

    def _al_frente(self):
        """Vuelve a poner la ventana encima de todo.

        GTK marca _NET_WM_STATE_ABOVE, pero bspwm no gestiona las
        ventanas de tipo DOCK: no hay nadie que haga cumplir esa marca,
        asi que cualquier ventana que se mapee o reciba el foco queda
        por encima y el notch desaparece detras. Es lo mismo que
        resolvia 'wm-restack = bspwm' en polybar.

        Se llama en los eventos de bspwm porque son exactamente los
        momentos en que el apilado cambia: abrir, cerrar, enfocar o
        cambiar de escritorio.
        """
        for w in (self, self.top):
            if w.get_window() is not None:
                w.get_window().raise_()

    def _on_bspwm(self):
        """Evento de bspwm. Si ha cambiado el escritorio, el notch asoma.

        Con el auto-ocultado, cambiar de escritorio por teclado no mueve
        el raton, asi que el notch seguia replegado: ni se veia donde
        habias ido ni la pildora deslizandose. Aqui se distingue el
        cambio de ESCRITORIO de los demas informes de bspwm (que llegan
        tambien al cambiar de ventana) para no asomarlo sin motivo.
        """
        self._al_frente()
        foco = self.bspwm.focused
        if foco != getattr(self, "_ws_prev", None):
            # Al pasar a un escritorio VACIO, bspwm no emite node_focus
            # --no hay nodo que enfocar-, asi que el foco se quedaba
            # colgado de la ventana anterior y el notch seguia
            # ofreciendo dictado para una ventana que ya no esta
            # delante.
            self.foco.refrescar()
            if self._ws_prev is not None:
                self._mostrar()
                self._programar_ocultado(T.REVEAL_MS)
            self._ws_prev = foco
        self.refresh()

    def _index_apps(self):
        # Se guarda la firma de los directorios para reindexar solo si
        # algo cambio: antes se indexaba una vez al arrancar y una app
        # instalada despues no aparecia hasta reiniciar la isla.
        self._apps_mtime = sources.apps_mtime()
        self.apps = sources.scan_apps()
        return False

    def _mira_vpn(self):
        """La VPN y la maquina de hack, a ritmo de segundo.

        En reposo son una pregunta al kernel y un stat: ni procesos ni
        lecturas.
        """
        ip = self.sys._addr(C.IFACE_VPN)
        hay = bool(ip)
        if ip != self.sys.vpn_ip or hay != self._vpn_habia:
            self.sys.vpn_ip = ip
            if hay != self._vpn_habia:
                self._vpn_habia = hay
                self._vpn_min = time.monotonic()
                self.on_event({"kind": "notify", "app": hacking.NOMBRE if hacking.HAY else "VPN",
                               "title": "VPN conectada" if hay else "VPN desconectada",
                               "body": "Tu IP es " + ip if hay else ""})
            self.refresh()
        f = hacking.firma()
        if f != self._hack_firma:
            self._hack_firma = f
            self.refresh()
            GLib.timeout_add(350, self._hack_realce)
        # El tiempo de la maquina corre solo con la VPN en pie, minuto a
        # minuto: asi un portatil dormido no suma horas.
        if hay and time.monotonic() - self._vpn_min >= 60:
            self._vpn_min = time.monotonic()
            n, m = hacking.maquina()
            if m and not m.get("root"):
                self._spawn(hacking.orden("_minuto"))

        if hay:
            self._hack_pregunta()

    def _hack_pregunta(self):
        """La IP la da HTB un rato despues de encender la maquina, la
        enciendas desde aqui o desde la web: hay que volver a preguntar.
        Cada 10 s los tres primeros minutos sin ella; luego, cada minuto."""
        n, m = hacking.maquina()
        if not m or not hacking.con_clave():
            return
        ya = time.monotonic()
        if n != self._hack_de or m.get("ip"):
            self._hack_de, self._hack_desde = n, ya
        if ya - self._hack_vez >= (10 if not m.get("ip") and ya - self._hack_desde < 180 else 60):
            self._hack_vez = ya
            self._spawn(hacking.orden("_refresca"))

    def _hack_avatares(self, nombres):
        """Que se bajen los que falten; al llegar, _mira_vpn repinta."""
        f = [n for n in hacking.faltan(nombres) if n not in self._hack_pedidos]
        if f:
            self._hack_pedidos.update(f)
            self._spawn(hacking.orden("_avatares", *f))

    def _start_hks(self):
        self.hks = hacking.Selector()
        self.activities["panel"] = Activity(
            "panel", 50, None, {"which": "hack-sel"}, "panel")

        def fallo():
            self.hks = None
            self.activities.pop("panel", None)
            self.on_event({"kind": "notify", "app": "Hack The Box",
                           "body": "No se pudo capturar el teclado"})
            self.refresh()

        self._grab_retry(Gdk.SeatCapabilities.KEYBOARD
                         | Gdk.SeatCapabilities.ALL_POINTING, fallo)
        self._blink_on()
        self._hack_avatares(self.hks.visibles(2))
        self.refresh()

    def on_rueda(self, _w, ev):
        """La rueda, solo en el selector de maquinas."""
        d = {Gdk.ScrollDirection.DOWN: 1, Gdk.ScrollDirection.UP: -1}.get(ev.direction)
        if self.hks is None:
            return False
        if d:
            self.hks.rueda(d)
            self._hack_avatares(self.hks.visibles(2))
            self.refresh()
        return True

    def _hks_elige(self):
        cmd = self.hks.elegida()
        if not cmd:
            return
        antes, veces = hacking.firma()[0], [0]
        self._spawn(cmd)
        self._close_panel()
        self.refresh()

        def abre():
            # En cuanto este apuntada. Preguntar una id a HTB tarda algo.
            veces[0] += 1
            if hacking.firma()[0] != antes:
                if "panel" not in self.activities:
                    self.open_panel("hack")
                return False
            return veces[0] < 100
        GLib.timeout_add(80, abre)

    def _key_hks(self, ev):
        st, kv = self.hks, ev.keyval
        if kv == Gdk.KEY_Escape:
            self._close_panel()
            self.refresh()
            return True
        if kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._hks_elige()
            return True
        pasos = {Gdk.KEY_Right: 1, Gdk.KEY_Left: -1,
                 Gdk.KEY_Down: hacking.COLS, Gdk.KEY_Up: -hacking.COLS,
                 Gdk.KEY_Page_Down: hacking.COLS * hacking.FILAS,
                 Gdk.KEY_Page_Up: -hacking.COLS * hacking.FILAS}
        if kv in pasos:
            st.mueve(pasos[kv])
        elif kv == Gdk.KEY_BackSpace:
            st.q = st.q[:-1]
            st.filtra()
        elif (kv in (Gdk.KEY_v, Gdk.KEY_V)
              and ev.state & Gdk.ModifierType.CONTROL_MASK):
            # Pegar: la IP se copia de la web.
            t = Gtk.Clipboard.get(Gdk.SELECTION_CLIPBOARD).wait_for_text()
            st.q += " ".join((t or "").split())[:60]
            st.filtra()
        else:
            ch = Gdk.keyval_to_unicode(kv)
            if ch < 32 or ev.state & Gdk.ModifierType.CONTROL_MASK:
                return True
            st.q += chr(ch)
            st.filtra()
        self._hack_avatares(st.visibles(2))
        self.refresh()
        return True

    def _hack_accion(self, que):
        if que == "elegir":
            self._close_panel()
            self._start_hks()
            return
        if que == "esta":
            self._hks_elige()
            return
        if que == "limpia" and self.hks is not None:
            self.hks.q = ""
            self.hks.filtra()
            self.refresh()
            GLib.timeout_add(120, self._hack_realce)
            return
        if que.startswith("f:") and self.hks is not None:
            self.hks.f ^= {que[2:]}
            self.hks.filtra()
            self._hack_avatares(self.hks.visibles(2))
            self.refresh()
            return
        if que.startswith("m:"):
            cmd = hacking.mando(que[2:])
            if cmd:
                self._spawn(cmd)
            self._touch_panel(30.0)
            self.refresh()
            # Que el "seguro?" y el "parando" se quiten solos.
            for ms in (350, 4100, 25200):
                GLib.timeout_add(ms, self._hack_repinta)
            return
        cmd, cierra = hacking.pulsa(que)
        if cmd:
            self._spawn(cmd)
        if cierra:
            self._close_panel()
        else:
            # Encender tarda un par de minutos: que se vea llegar la IP.
            self._touch_panel(150.0 if que == "enciende" else 25.0)
        self.refresh()
        GLib.timeout_add(350, self._hack_realce)

    def _hack_repinta(self):
        if self.pan.abierta:
            self.refresh()
            GLib.timeout_add(350, self._hack_realce)
        return False

    def _hack_realce(self):
        """Si el boton senalado ya no esta, su realce tampoco."""
        if self.hover and self.hover.startswith("hk:") and self.pan.abierta:
            if self.hover not in [z[0] for z in self.pan.lam.zonas_en(
                    *self.pan.origen(*self.geom_pan()))]:
                self._set_hover(None, None)
                self.ensure_tick()
        return False

    def _tick_1s(self):
        self._poll_power()
        self._mira_vpn()
        self._tick_clock()
        # Cambiar de pestana no avisa a nadie: cambia el titulo y ya.
        self._mira_musica()
        # El indicador del notch va a ritmo de segundo, y con esto basta:
        # mantener vivo el bucle de 120 Hz para mover dos cifras una vez
        # por segundo seria despertar al proceso 120 veces para nada 119.
        self._tick_tiempos()
        return True

    def _prof_dump(self):
        p = self._prof
        if p["tick"] or p["draw"]:
            try:
                carpeta = os.path.join(
                    os.environ.get("XDG_RUNTIME_DIR", "/tmp"),
                    "dock-dictado")
                os.makedirs(carpeta, exist_ok=True)
                with open(os.path.join(carpeta, "traza.log"), "a") as f:
                    f.write("perf: %3d tick/s  %3d draw/s  %5.2f ms medio"
                            "  %5.2f ms peor  %3d refresh/s\n"
                            % (p["tick"], p["draw"],
                               p["ms"] / max(1, p["draw"]), p["max"],
                               p["refresh"]))
            except OSError:
                pass
        for k in p:
            p[k] = 0 if k != "ms" else 0.0
        p["max"] = 0.0
        return True

    def _tick_clock(self):
        # El reloj muestra HH:MM, asi que 59 de cada 60 refrescos no
        # cambiaban un solo pixel y aun asi reconstruian todo el
        # contenido. Solo se refresca cuando el minuto cambia de verdad.
        now = time.strftime("%H:%M")
        if now != getattr(self, "_last_clock", None):
            self._last_clock = now
            self.refresh()
        return True

    def _dnd_lee(self):
        """El "no molestar", de donde toque.

        Siendo nosotros el servidor es un booleano nuestro; con dunst
        delante habia que preguntarselo a el por dunstctl, que son dos
        procesos cada vez que se refresca el sistema.
        """
        if self.notis is not None:
            return self.notis.pausado
        return controls.dnd_paused()

    def _tick_sys(self):
        self.sys.refresh()
        self.dnd = self._dnd_lee()
        self._sync_persistent()
        self.refresh()
        return True

    def _poll_power(self):
        """Vigila el enchufe aparte del refresco general.

        Leer dos ficheros de sysfs es barato, asi que se hace cada
        segundo: con el ciclo de 5 s la isla tardaba hasta cinco
        segundos en enterarse de que habias enchufado, y la reaccion
        dejaba de leerse como respuesta a lo que acababas de hacer.
        """
        before = self.sys.charging
        self.sys.refresh_power()
        now = self.sys.charging

        if self._was_charging is None:
            self._was_charging = now
            return True

        if now != self._was_charging:
            self._was_charging = now
            self.activities["power"] = Activity(
                "power", 40, 4.0,
                {"charging": now, "pct": self.sys.battery}, "pillx")
            self.refresh()
        elif before != now:
            self.refresh()
        return True

    def _sync_persistent(self):
        """Actividades que no las dispara un evento sino un estado: la
        bateria critica."""
        # La VPN ya no es una pastilla fija arriba: se pasaba horas
        # puesta encima de lo que hacias. Vive en la barra (hacking.py)
        # y arriba solo se dice cuando cambia.
        if self.sys.battery <= 12 and not self.sys.charging:
            self.activities["battery"] = Activity(
                "battery", 8, None, {"pct": self.sys.battery}, "pill")
        else:
            self.activities.pop("battery", None)

    def _on_player(self):
        p = self.player
        if not p.playing:
            self.activities.pop("music", None)
            self.refresh()
            return
        data = {"title": p.title, "artist": p.artist, "art": None}
        self.activities["music"] = Activity("music", 10, None, data, "card")
        self._mira_musica()
        url = p.art_url

        def got(pb):
            # Puede haber cambiado de cancion mientras bajaba: solo se
            # acepta la imagen si sigue siendo la pista que la pidio.
            act = self.activities.get("music")
            if pb is not None and act is not None and act.data is data:
                data["art"] = pb
                self.refresh()
            return False

        sources.fetch_art(url, 56, got)
        self.refresh()

    def _mira_musica(self):
        """Si lo que suena es justo lo que tienes delante.

        Manda el titulo y no el programa: un navegador es un solo
        proceso con muchas ventanas y pestanas, y lo que importa es si
        estas viendo ESA. El programa solo decide en los reproductores
        de verdad, que no siempre ponen la cancion en el titulo.
        """
        act = self.activities.get("music")
        delante = False
        wid = self.bandeja.foco
        if act is not None and wid:
            tit = " ".join(sources.titulo(wid).lower().split())
            pista = " ".join((act.data.get("title") or "").lower().split())
            nom = (self.player.nombre or "").lower()
            delante = bool(pista) and pista in tit
            if not delante and nom and nom not in C.NAVEGADORES:
                it = next((i for i in self.bandeja.items
                           if wid in i.ventanas), None)
                delante = it is not None and nom in it.clave.lower()
        if delante != self._suena_delante:
            self._suena_delante = delante
            self.refresh()

    def _on_micro(self):
        """Alguien ha abierto o cerrado el microfono.

        Al abrirse se despliega el notch unos segundos, porque el punto
        rojo en reposo solo se ve si estas mirando y esto es justo lo
        que hay que enterarse SIN mirar. Al cerrarse basta con que el
        indicador desaparezca.
        """
        if self.micro.abierto:
            self.activities["micro"] = Activity(
                "micro", 35, 3.5, {"quien": self.micro.quien}, "pillx")
        else:
            self.activities.pop("micro", None)
        self.refresh()

    def _on_foco(self):
        # Solo llega cuando la respuesta CAMBIA (ver sources.Foco), asi
        # que no hace falta comparar nada aqui.
        self.refresh()

    def _on_fin_ia(self, ia, app, segundos):
        if os.environ.get("DOCK_DEBUG"):
            # 'segundos' puede ser None a proposito: si no se vio
            # empezar el trabajo, no se inventa un numero. La traza
            # tenia que saberlo y no lo sabia, asi que reventaba justo
            # en el caso que el aviso contempla.
            print("fin-ia: %s tras %s" % (
                app, "?" if segundos is None else "%.0fs" % segundos),
                flush=True)
        self.activities["fin-ia"] = Activity(
            "fin-ia", 55, 8.0,
            {"ia": ia, "app": app, "segundos": segundos}, "card")
        self.refresh()

    def on_event(self, ev):
        kind = ev.get("kind", "notify")
        if kind == "panel":
            # Permite abrir un panel sin raton: util para atarlo a una
            # tecla en sxhkd, y es lo que hace comprobable el panel de
            # forma automatica.
            self.ancla = None        # sin raton: centrado
            self.open_panel(ev.get("target", "volume"))
            return
        if kind == "tiempo":
            # Los mismos mandos del panel, desde la linea de ordenes:
            #   dock-send tiempo --target temp --value 1500
            #   dock-send tiempo --target pomo --state play
            # Sirve para atar un temporizador a una tecla, y es lo que
            # hace comprobable el panel sin tocar el raton.
            cual = ev.get("target") or "temp"
            quien = {"crono": "cro", "temp": "tmp", "pomo": "pom"}.get(cual)
            if quien is None:
                return
            if cual == "temp" and ev.get("value"):
                self._tiempo_accion("tmp:%d" % int(ev["value"]))
            else:
                self._tiempo_accion(quien + ":" + (ev.get("state") or "play"))
            self._reloj_abre(cual)
            return
        if kind == "dismiss":
            self.activities.pop(ev.get("target", ""), None)
            if not self.activities:
                # Quien manda un dismiss quiere el notch fuera YA, no
                # dentro de 700 ms: es lo que hace captura.py antes de
                # disparar para no fotografiarse a si misma.
                self._programar_ocultado(0)
            self.refresh()
            return
        if kind == "dictado":
            # El dictado manda sobre todo lo demas mientras dura: lo
            # acabas de pulsar tu y estas hablando a la maquina. Y es la
            # unica actividad que NO caduca sola mientras esta en
            # marcha, porque no se sabe cuanto vas a hablar.
            estado = ev.get("state") or "oyendo"
            if estado == "oyendo":
                self.dict_levels.append(float(ev.get("value") or 0.0))
                # La barra nueva nace a la altura de la anterior y sube
                # desde ahi: apareciendo a cero, cada muestra empezaria
                # con un parpadeo hacia abajo.
                self.dict_shown.append(
                    self.dict_shown[-1] if self.dict_shown else 0.0)
            elif estado == "transcribiendo":
                # La onda no se borra ni se congela: se le pone objetivo
                # cero y CAE sola hasta la linea base, porque el
                # suavizado de _on_tick ya la lleva a donde apunte. Al
                # soltar la tecla se ve lo que de verdad ha pasado, que
                # el microfono se ha cerrado, en vez de un corte seco
                # entre dos tarjetas distintas.
                for i in range(len(self.dict_levels)):
                    self.dict_levels[i] = 0.0
            else:
                self.dict_levels.clear()
                self.dict_shown.clear()
            ttl = None if estado in ("oyendo", "transcribiendo") else \
                (6.0 if estado == "listo" else 3.0)

            # Un nivel nuevo con el dictado ya en marcha no cambia ni un
            # texto ni el ancho: lo unico que se mueve es la onda, y la
            # onda lee la lista EN VIVO al dibujar. Reconstruir aqui el
            # contenido seria medir con Pango doce veces por segundo
            # unas cadenas que no han cambiado.
            act = self.activities.get("dictado")
            if (estado == "oyendo" and act is not None
                    and (act.data.get("state") or "oyendo") == "oyendo"):
                act.data = ev
                self.ensure_tick()
                return

            # "panel" no es un panel de verdad: es el unico modo cuyo
            # alto se ajusta al contenido, y el resultado puede ocupar
            # una linea o tres. Los demas estados son de alto fijo.
            modo = "panel" if estado == "listo" else "card"
            self.activities["dictado"] = Activity("dictado", 60, ttl, ev, modo)
            self.refresh()
            return

        if kind in ("volume", "brightness"):
            objetivo = max(0.0, min(1.0, float(ev.get("value") or 0) / 100.0))
            if self._nivel_de != kind:
                # Al cambiar de mando no se desliza desde el valor del
                # otro: el brillo al 20% no tiene que venir volando
                # desde el volumen al 80%.
                self.sp_nivel.snap(objetivo)
                self._nivel_de = kind
            else:
                self.sp_nivel.set(objetivo)
            if kind == "volume":
                # Con el panel abierto, su cifra y su altavoz salen de
                # aqui. "Silenciado" se pregunta: el aviso del microfono
                # llega con la misma forma.
                if ev.get("muted"):
                    self.sys.refresh(volumen=True)
                else:
                    self.sys.volume = int(round(objetivo * 100))
                    self.sys.muted = False
            self.ensure_tick()

        spec = {
            "volume":     (30, 1.8, "pillx"),
            "brightness": (30, 1.8, "pillx"),
            "notify":     (20, 5.0, "card"),
            "music":      (10, None, "card"),
            "power":      (40, 4.0, "pillx"),
            # Mas que una notificacion y mas duradera: la acabas de
            # pedir tu, y tiene botones que hay que llegar a pulsar.
            "captura":    (35, 6.0, "card"),
        }.get(kind, (20, 5.0, "card"))
        prio, ttl, mode = spec
        if ev.get("ttl") is not None:
            ttl = ev["ttl"] or None
        if kind == "power":
            # Normaliza el evento externo a la misma forma que produce
            # _poll_power, para que el renderizador sea uno solo.
            ev = {"kind": "power", "charging": bool(ev.get("charging")),
                  "pct": int(ev.get("value") or self.sys.battery)}
        if kind == "notify" and self.resp is not None \
                and ev.get("id") != self.resp.get("id"):
            # Llega otro aviso mientras escribias: el hueco es uno solo,
            # asi que la tarjeta de debajo cambia y lo escrito ya no
            # sabria a donde ir.
            self._resp_cierra(enviar=False)
        if kind == "notify":
            # Limpiar ANTES de aplicar reglas: si no, una etiqueta
            # partiria una palabra que una regla espera encontrar.
            ev["title"] = sources.sanitize(ev.get("title"))
            ev["body"] = sources.sanitize(ev.get("body"))
            ev["app"] = sources.sanitize(ev.get("app"))
            # El icono que manda la aplicacion se lee AHORA, no al
            # dibujar. Chrome escribe el de cada notificacion web en un
            # directorio temporal propio --en WhatsApp es la foto de
            # quien escribe- y lo borra al cerrarla, asi que esperar a
            # pintar es apostar contra el reloj.
            ruta = ev.get("icon") or ""
            if ruta.startswith("/") and os.path.exists(ruta):
                pb = sources.load_icon(ruta, T.NOTI_AVATAR,
                                       ev.get("app", ""))
                if pb is not None:
                    ev["pix"] = pb
                    ev["propio"] = True
            self._enrich(ev)
        if kind == "music" and not ev.get("title"):
            self.activities.pop("music", None)
        else:
            self.activities[kind] = Activity(kind, prio, ttl, ev, mode)
            if kind == "music":
                self._mira_musica()
        self.refresh()

    def _enrich(self, ev):
        """Identifica de que servicio web viene una notificacion.

        Chrome manda todas sus notificaciones como 'Google Chrome', asi
        que se cruza todo lo disponible (nombre, titulo, cuerpo, URL y
        etiqueta de agrupacion) contra las reglas de apps.json. Si casa,
        se sustituye el nombre por el del servicio y se baja su favicon.
        """
        rule = sources.match_app(ev.get("app"), ev.get("title"),
                                 ev.get("body"), ev.get("hint"))
        if rule is None:
            return
        ev["app"] = rule.get("name") or ev.get("app")
        dom = rule.get("domain")
        if not dom:
            return

        # Fuera el origen del cuerpo: ya lo dicen el nombre y el icono.
        ev["body"] = sources.sin_origen(ev.get("body"), dom)

        if ev.get("propio"):
            # La notificacion trae SU imagen: en WhatsApp, la foto de
            # quien escribe. Esa manda sobre el favicon del sitio --un
            # logo verde identico en todos los avisos dice mucho menos
            # que la cara de quien te habla-, asi que ni se baja.
            ev["redondo"] = True
            return

        def got(pb):
            act = self.activities.get("notify")
            if pb is not None and act is not None and act.data is ev:
                ev["pix"] = pb
                self.refresh()
            return False

        sources.fetch_favicon(dom, T.NOTI_AVATAR, got)

    # --------------------------------------------------------- contenido

    def _measure_ctx(self):
        if not hasattr(self, "_mcr"):
            s = cairo.ImageSurface(cairo.FORMAT_ARGB32, 1, 1)
            self._mcr = cairo.Context(s)
        return self._mcr

    def _glow_objetivo(self, act):
        """De que color brilla la isla con lo que esta enseñando.

        Sale del icono de verdad --el favicon del servicio, la caratula
        del disco-, no de una lista de colores por aplicacion: una lista
        hay que mantenerla y se queda corta con la primera app que no
        este. Lo unico que lleva tabla son los logos de las IA, porque
        sus SVG son siluetas de un color plano y no hay nada que
        sacarles.
        """
        if not T.GLOW or act is None:
            return None
        d = act.data
        if act.kind == "notify":
            # Con respaldo: la mitad de las notificaciones del sistema
            # llegan SIN icono --un notify-send pelado no manda
            # ninguno-, y sin respaldo esas eran justo las que no
            # brillaban. El respaldo es el color con el que se dibuja la
            # campana, asi que el halo sigue siendo el color de lo que
            # se esta viendo.
            pb = d.get("pix") or sources.load_icon(d.get("icon"), 52,
                                                   d.get("app", ""))
            fondo = (T.RED if d.get("urgency") == "critical" else
                     hacking.VERDE if d.get("app") == hacking.NOMBRE else T.ACCENT)
            return sources.color_dominante(pb, fondo)
        if act.kind == "music":
            return sources.color_dominante(d.get("art"), T.ACCENT)
        if act.kind == "captura":
            return T.ACCENT
        if act.kind == "panel" and d.get("which") == "launcher":
            # El lanzador toma el color de lo que tienes SEÑALADO, y
            # cambia al moverte por la lista: el notch se tiñe del
            # programa que vas a abrir antes de abrirlo. Es la misma
            # idea que el resto --el color de lo que estas viendo-,
            # solo que aqui lo que estas viendo cambia con las flechas.
            st = self.launch
            if not st or not st["res"]:
                return None
            fila = st["res"][min(st["sel"], len(st["res"]) - 1)]
            tipo, titulo, _sub, icono, _carga = fila
            if tipo in ("app", "win") and icono:
                return sources.color_dominante(
                    sources.load_icon(icono, 52, titulo), T.ACCENT)
            return T.ACCENT
        if act.kind == "panel" and d.get("which") == "wallpaper":
            # Lo mismo que el lanzador, con la foto en vez del icono: el
            # notch se tiñe del fondo que vas a poner mientras te
            # mueves por la rejilla. Sale de la miniatura que ya esta
            # leida, asi que no cuesta nada.
            st = self.wall
            if not st or not st["res"]:
                return None
            ruta = st["res"][min(st["sel"], len(st["res"]) - 1)]
            pb = sources.wallpaper_mini(ruta, T.WALL_TH_SEL)
            return sources.color_dominante(pb, T.ACCENT) if pb else None
        if act.kind == "power":
            # Solo al enchufar. Que el notch se ponga verde al conectar
            # el cargador es la clase de aviso que se ve sin mirar.
            return T.GREEN if d.get("charging") else None
        if act.kind == "tiempo":
            # La tarjeta de una cuenta terminada ya sabe de que color es
            # --azul el temporizador, el de la fase el pomodoro-, asi
            # que el halo se lo copia y el aviso llega antes de leerlo.
            return d.get("color")
        if act.kind == "dictado":
            # A donde va el dictado manda sobre el estado: el logo es lo
            # que identifica la tarjeta. Sin IA conocida, el color de la
            # fase, que es el mismo que ya tienen el microfono, los
            # puntos y el visto.
            col = T.IA_COLOR.get(d.get("ia") or self.foco.ia)
            if col is not None:
                return col
            return {"oyendo": T.DICT_COLOR, "transcribiendo": T.DICT_WORK,
                    "listo": T.DICT_OK}.get(d.get("state") or "oyendo")
        return None

    @staticmethod
    def _ico(nombre, px, color, respaldo="", tag=None):
        """Icono por nombre interno, en el juego que diga theme.USAR_SOLAR.

        Centralizarlo aqui es lo que permite cambiar de juego de iconos
        con una constante: las decenas de llamadas repartidas por los
        paneles no saben si detras hay un SVG o un glifo.
        """
        # Volumen y wifi, los mismos dibujos que en la barra.
        if nombre in ("vol-mute", "vol-low", "vol-mid", "vol-high",
                      "wifi", "wifi-off"):
            cual, _, modo = nombre.partition("-")
            s = R.Simbolo(cual, px, color,
                          {"low": 0.2, "mid": 0.5}.get(modo, 1.0),
                          modo not in ("mute", "off"))
            return R.Row([s], tag=tag) if tag else s
        font = (T.F_SMALL if px <= 23
                else T.F_ICON if px <= 30 else T.F_ICON_L)
        # 'nombre' puede ser un nombre interno ("wifi") o ya un glifo
        # suelto: algunos mapas de theme guardan el caracter directamente.
        # Aceptar ambos evita tener que mantenerlos sincronizados.
        glifo = T.ICON_GLYPH.get(nombre)
        if glifo is None:
            glifo = respaldo or (nombre if len(nombre) <= 2 else "")
        if T.USAR_SOLAR:
            return R.Icon(nombre, px, color, glifo, font, tag)
        return R.Text(glifo, font, color, tag=tag)

    def build_idle(self, cr):
        si = self.sys
        row = R.Row()
        # Reloj y fecha forman un grupo pulsable que abre el calendario.
        row.add(R.Row([
            reloj.Puntos(time.strftime("%H:%M")),
        ], tag="clock"))
        row.add(R.Gap(T.GAP_GROUP))

        # Cronometro, temporizador o pomodoro en marcha. Pegado al reloj
        # porque es lo mismo que el reloj --tiempo- y porque al pulsarlo
        # se abre justo la pestana desde la que lo pusiste en marcha.
        #
        # En pausa tambien sale, apagado: olvidarse de una cuenta parada
        # es justo lo que este indicador evita.
        for cual, texto, corre in self.tiempos.activos():
            col = self._color_tiempo(cual, corre)
            row.add(R.Row([
                self._ico(cual, 24, col),
                R.Gap(8),
                R.Rodillo(self._rodillo("t:" + cual, texto), T.F_TITLE, col),
            ], tag="tiempo:" + cual))
            row.add(R.Gap(T.GAP_GROUP))

        # Escritorios: la casilla azul se abre donde vas y se cierra
        # donde estabas.
        estados = [st for _n, st in self.bspwm.desktops]
        if self._ws != self.bspwm.focused:
            self._ws_salida, self._ws = self._ws, self.bspwm.focused
            self.sp_pop.snap(0.0)
            self.sp_pop.set(1.0)
            self.ensure_tick()
        # El reloj y las cuentas en marcha, a la izquierda de los
        # iconos; de aqui en adelante, a la derecha.
        izq, row = row, R.Row()
        izq.items.pop()                  # el ultimo hueco, que sobra
        ws = R.Row([R.WsBar(estados, self._ws, self.sp_pop.value,
                            self._ws_salida)], tag="ws")
        row.add(ws)

        row.add(R.Gap(T.GAP_GROUP))
        # Aqui vivia un aviso de "dictado disponible" --el logo de la IA
        # y la palabra- cuando la ventana de delante era una sesion de
        # Claude Code o de Gemini. Fuera: el dictado se lanza con su
        # atajo, lo sepa o no el notch, y lo unico que hacia ese chip
        # era que la fila cambiara de ancho al cambiar de ventana. El
        # foco se sigue mirando, pero para otra cosa: para no avisarte
        # de que una IA ha terminado cuando la estas mirando.
        #
        # Micro abierto por OTRO programa. Se queda mientras dure, no
        # unos segundos: lo que importa de esto no es el aviso, es poder
        # mirar el notch y saber si te estan escuchando.
        quiere_rec = 1.0 if self.micro.abierto else 0.0
        if self.sp_rec.target != quiere_rec:
            self.sp_rec.set(quiere_rec)
            self.ensure_tick()
        if self.sp_rec.value > 0.01 or self.micro.abierto:
            row.add(R.Row([R.Alfa(R.Row([
                R.Dot(7, T.RED),
                R.Gap(7),
                self._ico("mic", 22, T.RED, T.G_MIC),
            ]), self.sp_rec)], tag="micro"))
            row.add(R.Gap(T.GAP_GROUP))
            self._rec_en_fila = True

        # Solo aparece cuando esta activo: un icono permanente para un
        # estado que casi siempre esta apagado seria ruido fijo.
        if self.dnd:
            row.add(R.Row([self._ico("bell-off", T.EST_PX, T.ORANGE)], tag="dnd"))
            row.add(R.Gap(T.GAP_ITEM))
        # Carga de la maquina: un anillo doble y sin numeros. De reojo
        # no se lee "47%", se ve cuanto hay y si viene subiendo; el
        # numero esta a un clic. Fuera el procesador y dentro la
        # memoria, el mismo orden que dentro del panel: el arco de
        # fuera es el mas largo y el primero que se ve, y de los dos el
        # que de verdad se mira de reojo es la carga.
        #
        # El del procesador se pinta del color de la temperatura, que
        # es la unica parte de esto que a veces es mala noticia. El de
        # memoria va en azul --el mismo de su barra dentro del panel--
        # y no en gris: a este tamano dos arcos que solo se distinguen
        # por el brillo se leen como un borron, y el tono los separa de
        # un vistazo sin quitarle jerarquia al de fuera, que sigue
        # siendo el blanco. En rojo solo cuando queda poca, que es
        # cuando la maquina empieza a tirar de intercambio.
        if hacking.HAY:
            row.add(hacking.boton(self.sys.vpn_ip), R.Gap(T.EST_SEP))
        llena = self.barra_mem[0] > T.MEM_AVISO
        row.add(R.Row([
            R.Aros(self.barra_cpu, self.barra_mem,
                   T.CARGA_D, T.CARGA_GROSOR,
                   self._color_temp(self.carga.temp_cpu, T.FG),
                   T.RED if llena else T.ACCENT,
                   hueco=T.CARGA_HUECO),
        ], tag="carga"))
        row.add(R.Gap(T.EST_SEP))

        # Cada icono de estado va envuelto en una fila con etiqueta: es
        # lo que convierte el dibujo en una zona pulsable, porque las
        # etiquetas se registran al dibujar con su posicion real.
        for tag, pieza in (
                ("vol", R.Simbolo("vol", T.EST_PX,
                                  T.DIM if si.muted else T.FG,
                                  si.volume / 100.0, not si.muted)),
                ("net", R.Simbolo("wifi", T.EST_PX,
                                  T.FG if si.wifi else T.DIM,
                                  si.senal, si.wifi)),
                ("bat", R.Pila(si.battery, si.charging)),
                ("power", R.Simbolo("energia", T.EST_PX, T.DIM))):
            row.add(R.Row([pieza], tag=tag))
            row.add(R.Gap(T.EST_SEP))
        row.items.pop()
        return Reposo(izq, self.bandeja, row, cr)

    def build_activity(self, cr, act):
        d = act.data
        k = act.kind

        if k in ("volume", "brightness"):
            pct = int(d.get("value", 0))
            if k == "volume":
                nom = ("vol-mute" if d.get("muted")
                       else ["vol-mute", "vol-low", "vol-mid", "vol-high"][1 + min(2, pct // 40)])
                col = T.DIM2 if d.get("muted") else T.FG
            else:
                nom, col = "sun", T.ORANGE
            # La barra va por el muelle y el numero por el valor real:
            # el numero es un dato y tiene que ser exacto desde el
            # primer fotograma; la barra es un gesto y puede tardar.
            # El icono, en hueco fijo: el altavoz cambia de dibujo con
            # el nivel (17 px el silenciado, 32 el de tres ondas) y con
            # eso la isla se reajustaba al cruzar cada umbral.
            return R.Row().add(
                R.Cell(self._ico(nom, 34, col, T.G_SUN), 34, 34),
                R.Gap(18),
                R.Bar(260, 10, self.sp_nivel, col),
                R.Gap(16),
                self._pct(cr, self._rodillo("nivel", "%d%%" % pct),
                          T.F_TITLE, T.FG))

        if k == "power":
            on = d.get("charging")
            pct = d.get("pct", 0)
            col = T.GREEN if on else T.FG
            return R.Row().add(
                R.BatteryAnim(54, 26, pct / 100.0, self.anim, col, on),
                R.Gap(18),
                self._ico("bolt", 28, T.GREEN, T.G_BOLT) if on else R.Gap(0),
                R.Gap(8) if on else R.Gap(0),
                R.Text("Cargando" if on else "En bater\u00eda",
                       T.F_TITLE, col),
                R.Gap(T.GAP_ITEM),
                R.Text("\u00b7", T.F_SUB, T.DIM2),
                R.Gap(T.GAP_ITEM),
                R.Text("%d%%" % pct, T.F_TITLE, T.FG))

        if k == "vpn":
            r = R.Row().add(
                R.Dot(7, T.GREEN), R.Gap(14),
                R.Text(d.get("ip", ""), T.F_BODY, T.FG))
            if d.get("target"):
                r.add(R.Gap(12), R.Text("·", T.F_BODY, T.DIM2),
                      R.Gap(12), R.Text(d["target"], T.F_BODY, T.DIM))
            return r

        if k == "battery":
            return R.Row().add(
                self._ico("bat-0", 34, T.RED, T.G_BAT[0]), R.Gap(16),
                R.Text("Bateria %d%%" % d.get("pct", 0), T.F_TITLE, T.RED))

        if k == "fin-ia":
            fila = R.Row()
            ia = d.get("ia") or ""
            if ia:
                fila.add(R.Icon("ia-" + ia, 30, T.FG,
                                d.get("app") or "", T.F_TITLE), R.Gap(16))
            fila.add(R.Text("Ha terminado", T.F_TITLE, T.FG))
            # La duracion solo si se vio empezar. Inventarse un "0 s"
            # porque la ventana se descubrio a mitad es peor que no
            # decir nada: el numero se lee como un dato.
            segs = d.get("segundos")
            if segs is not None:
                segs = int(segs)
                cuanto = ("%d:%02d" % (segs // 60, segs % 60) if segs >= 60
                          else "%d s" % segs)
                fila.add(R.Gap(T.GAP_ITEM),
                         R.Text("\u00b7", T.F_SUB, T.DIM2), R.Gap(T.GAP_ITEM),
                         R.Text(cuanto, T.F_SUB, T.DIM))
            return fila

        if k == "micro":
            return R.Row().add(
                R.Dot(8, T.RED), R.Gap(14),
                self._ico("mic", 28, T.RED, T.G_MIC), R.Gap(14),
                R.Text("Micr\u00f3fono abierto", T.F_TITLE, T.FG),
                R.Gap(T.GAP_ITEM),
                R.Text("\u00b7", T.F_SUB, T.DIM2), R.Gap(T.GAP_ITEM),
                R.Text(self._clip(d.get("quien") or "", 28), T.F_SUB, T.DIM))

        if k == "dictado":
            estado = d.get("state") or "oyendo"
            destino = d.get("app") or ""
            ia = d.get("ia") or ""

            if estado == "oyendo":
                fila = R.Row().add(
                    self._ico("mic", 30, T.DICT_COLOR, T.G_MIC),
                    R.Gap(16),
                    R.Wave(self.dict_shown, T.DICT_COLOR, T.DICT_BARS,
                           T.DICT_BAR_W, T.DICT_BAR_GAP,
                           T.DICT_BAR_H, T.DICT_BAR_MIN),
                    R.Gap(18),
                    R.Text("Escuchando", T.F_TITLE, T.FG))
            elif estado == "transcribiendo":
                # Sin microfono y sin onda: aqui ya no hay señal que
                # enseñar, el micro esta cerrado. Lo unico que esta
                # pasando es una espera, y para eso basta el latido de
                # los puntos. La onda todavia se ve un momento, pero
                # cayendo en la tarjeta que se desvanece por debajo.
                fila = R.Row().add(
                    R.Text("Transcribiendo", T.F_TITLE, T.FG),
                    R.Gap(16),
                    R.Pulse(self.anim, T.DICT_WORK))
            elif estado == "listo":
                lineas = textwrap.wrap(d.get("text") or "", T.DICT_COLS) or [""]
                if len(lineas) > T.DICT_LINEAS:
                    lineas = lineas[:T.DICT_LINEAS]
                    lineas[-1] = lineas[-1].rstrip() + "\u2026"
                fila = R.Row().add(
                    self._ico("check", 26, T.DICT_OK, T.G_CHECK),
                    R.Gap(14),
                    R.Stack([R.Text(l, T.F_BODY, T.FG) for l in lineas], gap=7))
            else:
                # Un fallo tiene que distinguirse de "no dijiste nada":
                # el mensaje lo manda quien lo sabe, que es el ayudante.
                fila = R.Row().add(
                    self._ico("mic-off", 28, T.DIM, T.G_MIC_OFF),
                    R.Gap(14),
                    R.Text(d.get("text") or "Sin audio", T.F_TITLE, T.DIM))

            # A donde va el texto. Si es una IA conocida, su logo en
            # blanco: un logo se reconoce de un vistazo y no hay que
            # leerlo, que es justo lo que se necesita de algo que esta
            # en pantalla dos segundos. Si no la conocemos, su nombre.
            if destino and estado != "transcribiendo":
                fila.add(R.Gap(T.GAP_ITEM),
                         R.Text("\u00b7", T.F_SUB, T.DIM2),
                         R.Gap(T.GAP_ITEM))
                if ia:
                    # El respaldo del icono es el propio nombre: si
                    # algun dia falta el SVG, se lee en vez de dejar un
                    # hueco.
                    fila.add(R.Icon("ia-" + ia, 26, T.FG, destino, T.F_SUB))
                else:
                    fila.add(R.Text(destino, T.F_SUB, T.DIM))
            return fila

        if k == "captura":
            pb = sources.load_thumb(d.get("thumb"), T.CAP_THUMB_H)
            # Sin miniatura (un PNG que GdkPixbuf no supo abrir) se
            # ensena el glifo de camara: la tarjeta sigue sirviendo,
            # porque lo que de verdad hace falta son los botones.
            cabeza = (R.Thumb(pb, T.CAP_THUMB_H, tag="cap:abrir")
                      if pb is not None
                      else self._ico("camera", 34, T.ACCENT, T.G_CAMERA))

            # El subtitulo dice el tamano y si quedo copiada, pero al
            # senalar un boton dice lo que hace ese boton. Es el mismo
            # criterio que el menu de apagado: la etiqueta vive en un
            # solo sitio y no en tres chips que ensancharian la tarjeta.
            cur = self.hover or ""
            base = " \u00b7 ".join(x for x in (d.get("text"),
                                               d.get("hint")) if x)
            sub = next((etq for etq, _g, acc in T.CAP_ACTS
                        if cur == "cap:" + acc), base)

            # El hueco del subtitulo es FIJO, el del texto mas ancho de
            # los que pueden salir ahi. Si no, al senalar un boton la
            # tarjeta se encoge, y lo que se mueve es justo el boton que
            # estas a punto de pulsar.
            txt = R.Text(sub, T.F_SMALL, T.DIM)
            ancho_sub = max([R.Text(t, T.F_SMALL, T.DIM).size(cr)[0]
                             for t in [base] + [a[0] for a in T.CAP_ACTS]])
            linea_sub = R.Row([txt,
                               R.Gap(max(0, ancho_sub - txt.size(cr)[0]))])

            botones = R.Row()
            for i, (_etq, glifo, acc) in enumerate(T.CAP_ACTS):
                if i:
                    botones.add(R.Gap(8))
                tag = "cap:" + acc
                botones.add(R.Chip(
                    "", T.F_SMALL, T.FG,
                    T.ACCENT if cur == tag else T.SURF_1, tag=tag,
                    icon=self._ico(glifo, 26,
                                   T.FG if cur == tag else T.DIM),
                    padx=14, pady=10))

            return R.Row().add(
                cabeza, R.Gap(18),
                R.Stack([
                    # "Captura" y no el nombre del fichero: son 23
                    # digitos que se comen la tarjeta y no dicen nada
                    # que no diga ya la miniatura. Donde esta se
                    # averigua con el boton de la carpeta.
                    R.Row().add(R.Text("Captura", T.F_TITLE, T.FG)),
                    linea_sub,
                ], gap=5),
                R.Gap(24), botones)

        if k == "tiempo":
            # Cuenta atras terminada, o cambio de fase del pomodoro.
            # Misma forma que la tarjeta de una captura --icono, dos
            # lineas y botones- porque es el mismo tipo de aviso: algo
            # que acaba de pasar y sobre lo que todavia puedes hacer una
            # cosa mas.
            col = d.get("color") or T.ACCENT
            fila = R.Row().add(
                self._ico(d.get("icono") or "temp", 34, col),
                R.Gap(18),
                R.Stack([
                    R.Row().add(R.Text(d.get("titulo", ""), T.F_TITLE, T.FG)),
                    R.Row().add(R.Text(d.get("cuerpo", ""), T.F_SUB, T.DIM)),
                ], gap=5))
            if d.get("repite"):
                fila.add(
                    R.Gap(T.GAP_GROUP),
                    R.Chip("Repetir", T.F_SMALL, T.FG,
                           T.ACCENT if self.hover == "tc:rep" else T.SURF_1,
                           tag="tc:rep", padx=18, pady=11),
                    R.Gap(10),
                    R.Chip("Listo", T.F_SMALL, T.FG,
                           T.ACCENT if self.hover == "tc:ok" else T.SURF_1,
                           tag="tc:ok", padx=18, pady=11))
            return fila

        if k == "music":
            art = d.get("art")
            tocando = self.player.status == "Playing"
            # La caratula puede llegar tarde (descarga en hilo); hasta
            # entonces se dibuja el glifo de nota y se sustituye sola.
            head = (R.Image(art, 56) if art is not None
                    else self._ico("music", 34, T.ACCENT, T.G_MUSIC))
            mandos = R.Row()
            for nom, etq in (("media-prev", "media:previous"),
                             ("media-pause" if tocando else "media-play",
                              "media:play-pause"),
                             ("media-next", "media:next")):
                mandos.add(R.Row([self._ico(nom, 26, T.FG)], tag=etq),
                           R.Gap(T.GAP_ITEM))
            return R.Row().add(
                head, R.Gap(20),
                R.Stack([
                    R.Row().add(R.Text(self._clip(d.get("title", ""), 30),
                                       T.F_TITLE, T.FG)),
                    R.Row().add(R.Text(self._clip(d.get("artist", ""), 34),
                                       T.F_SUB, T.DIM)),
                ]),
                R.Gap(T.GAP_GROUP), mandos)

        if k == "panel":
            return self.build_panel(cr, d.get("which"))

        # notificacion
        urg = d.get("urgency", "normal")
        acc = T.RED if urg == "critical" else T.ACCENT
        # Prioridad del icono: favicon del servicio > icono de la app >
        # campana. El favicon ya dice de que servicio es, asi que el
        # texto queda libre para el CONTENIDO (quien escribe y que dice)
        # en vez de gastar la primera linea repitiendo el nombre.
        pb = d.get("pix") or sources.load_icon(d.get("icon"), T.NOTI_AVATAR,
                                               d.get("app", ""))
        # Redonda del todo si es la foto de un contacto, y con las
        # esquinas de un icono de app si es un icono de app: una foto
        # recortada en cuadrado parece un icono mal hecho, y un icono
        # metido en un circulo pierde su forma.
        head = (R.Image(pb, T.NOTI_AVATAR,
                        radius=T.NOTI_AVATAR / 2.0 if d.get("redondo")
                        else None)
                if pb is not None
                else hacking.logo(T.NOTI_AVATAR) if d.get("app") == hacking.NOMBRE
                else self._ico("bell", 34, acc, T.G_BELL))
        title = d.get("title") or d.get("app", "")
        body = d.get("body") or ""
        if body.strip() == title.strip():
            body = ""
        # Lo que se puede hacer con ella. "default" no es un boton: es
        # lo que pasa al pulsar la tarjeta entera, que es como se
        # contesta a una notificacion en cualquier telefono.
        # Las acciones se parten en dos: las que son una decision
        # ("Me gusta", "Silenciar") van con su texto, y las de siempre
        # --la rueda de ajustes que Chrome mete en TODA notificacion
        # web- van como icono suelto. Si no, el boton que nunca vas a
        # pulsar se come uno de los dos huecos y empuja el mensaje.
        grandes = []
        for i, (clave, etiqueta) in enumerate(d.get("acciones") or []):
            if (clave or "").strip().lower() in T.NOTI_ACC_FUERA:
                continue
            if len(grandes) < T.NOTI_BOTONES:
                grandes.append((i, etiqueta))
        acciones = grandes
        respondiendo = (self.resp is not None
                        and self.resp.get("id") == d.get("id"))

        ancho = 46 if not (acciones or d.get("responder")) else 34
        rows = [R.Row().add(R.Text(self._clip(title, 32), T.F_TITLE, T.FG))]
        if body:
            rows.append(R.Row().add(R.Text(self._clip(body, ancho),
                                           T.F_SUB, T.DIM)))
        # Progreso: la pista 'value' del spec. Una barra dice de un
        # vistazo lo que un "47%" perdido en el cuerpo obliga a leer.
        if d.get("valor") is not None:
            rows.append(R.Bar(T.NOTI_BARRA, 8, d["valor"] / 100.0, acc,
                              T.SURF_2))

        fila = R.Row().add(head, R.Gap(16),
                           R.Row([R.Stack(rows, gap=6)],
                                 tag="noti-def" if d.get("defecto") else None))

        if respondiendo:
            # El campo se come la fila: mientras escribes, los botones
            # sobran y lo unico que importa es ver lo que llevas puesto.
            fila.add(R.Gap(T.GAP_GROUP),
                     R.Field(T.NOTI_CAMPO, self.resp["texto"], T.F_SUB, T.FG,
                             caret=self.caret_on, secret=False),
                     R.Gap(10),
                     R.Chip("", T.F_SMALL, T.FG, T.ACCENT, tag="noti-env",
                            icon=self._ico("send", 24, T.FG, T.G_SEND),
                            padx=16, pady=12))
            return fila

        botones = R.Row()
        if d.get("responder"):
            botones.add(R.Chip(self._clip(d["responder"], 14), T.F_SMALL,
                               T.FG,
                               T.ACCENT if self.hover == "noti-resp"
                               else T.SURF_1,
                               tag="noti-resp", padx=18, pady=12))
        for i, etiqueta in grandes:
            tag = "noti:%d" % i
            if botones.items:
                botones.add(R.Gap(10))
            botones.add(R.Chip(self._clip(etiqueta, 14), T.F_SMALL, T.FG,
                               T.ACCENT if self.hover == tag else T.SURF_1,
                               tag=tag, padx=18, pady=12))
        if botones.items:
            fila.add(R.Gap(T.GAP_GROUP), botones)
        return fila

    # ------------------------------------------------------------ paneles

    def build_panel(self, cr, which):
        si = self.sys

        if which == "volume":
            pct = 0 if si.muted else si.volume
            col = T.DIM2 if si.muted else T.FG
            nom = "vol-mute" if si.muted else ["vol-mute", "vol-low", "vol-mid", "vol-high"][1 + min(2, pct // 40)]
            # Una fila, no tres. El altavoz silencia al pulsarlo (como el
            # HUD de iOS), asi que los botones "Silenciar"/"Mezclador"
            # sobraban: eran una tercera fila entera para una accion que
            # ya cabe en el propio icono.
            return R.Row().add(
                R.Row([R.Cell(self._ico(nom, 34, col, T.G_MUTE), 34, 34)],
                      tag="vol-mute"),
                R.Gap(22),
                R.Slider(420, 12, self.sp_nivel, col, tag="vol-slider"),
                R.Gap(20),
                self._pct(cr, self._rodillo("nivel", "%d%%" % pct),
                          T.F_TITLE, T.FG))

        if which == "battery":
            if not controls.epp_disponible():
                # Sin selector de perfiles no se ensenan botones que no
                # harian nada: solo el estado.
                lvl = min(4, max(0, si.battery * 5 // 100))
                return R.Row().add(
                    self._ico("bolt" if si.charging else "bat-%d" % lvl, 34,
                              T.GREEN if si.charging else T.FG),
                    R.Gap(16),
                    R.Text("%d%% \u00b7 %s" % (
                        si.battery,
                        "cargando" if si.charging else "en bater\u00eda"),
                        T.F_TITLE, T.FG))
            cur = controls.epp_current()

            # El nombre del perfil va en un hueco de ancho RESERVADO (el
            # del nombre mas largo), no dentro del chip.
            #
            # Antes el chip senalado se ensanchaba para mostrar su
            # nombre, y eso desplazaba toda la fila: el chip que estabas
            # apuntando se iba de debajo del cursor y el clic caia en
            # otro sitio. Reservando el hueco, el ancho total no cambia
            # y los chips no se mueven jamas.
            lbl_w = max(R.Text(l, T.F_SUB, T.FG).size(cr)[0]
                        for l, _ in controls.EPP_MODES)
            shown = next((l for l, m in controls.EPP_MODES
                          if self.hover == "prof:" + m), None)
            if shown is None:
                shown = next((l for l, m in controls.EPP_MODES if m == cur),
                             "Auto")
            txt = R.Text(shown, T.F_SUB, T.FG)
            txt_w = txt.size(cr)[0]

            chips = R.Row()
            for i, (label, mode) in enumerate(controls.EPP_MODES):
                if i:
                    chips.add(R.Gap(8))
                on = (mode == cur)
                # Siempre solo icono: tamano constante, zona de clic
                # constante.
                # Blanco sobre el azul activo, como en rofi: una sola
                # regla para todo el escritorio.
                chips.add(R.Chip("", T.F_SUB, T.FG,
                                 T.ACCENT if on else T.SURF_1,
                                 tag="prof:" + mode,
                                 icon=self._ico(T.G_PROF[mode], 26,
                                                T.FG if on else T.DIM),
                                 padx=15, pady=10))

            lvl = min(4, max(0, si.battery * 5 // 100))
            return R.Row().add(
                self._ico("bolt" if si.charging else "bat-%d" % lvl, 34,
                          T.GREEN if si.charging else T.FG, T.G_BOLT),
                R.Gap(12),
                R.Text("%d%%" % si.battery, T.F_TITLE, T.FG),
                R.Gap(T.GAP_ITEM),
                R.Text("\u00b7", T.F_SUB, T.DIM2),
                R.Gap(T.GAP_ITEM),
                txt,
                R.Gap(lbl_w - txt_w + T.GAP_GROUP),
                chips)

        if which == "calendar":
            return self.build_reloj(cr)

        if which == "sistema":
            return self.build_sistema(cr)

        if which == "hack":
            return hacking.panel(cr, self.sys.vpn_ip, self._ico)

        if which == "hack-sel":
            return (self.hks or hacking.Selector()).pinta(
                cr, self._ico("search", 28, T.DIM, T.G_SEARCH), self.caret_on,
                self.sys.vpn_ip)

        if which == "desktop":
            mono = controls.bspwm_layout() == "monocle"
            gap = controls.bspwm_gap()
            acciones = [
                ("monocle",   "Monocle",  "ds:monocle", mono),
                ("balance",   "Equilibrar", "ds:balance", False),
                ("rotate",    "Rotar",    "ds:rotate",  False),
                ("gap-minus", "Menos aire", "ds:gap-",  False),
                ("gap-plus",  "Mas aire", "ds:gap+",    False),
                ("bell-off",  "No molestar", "ds:dnd",  self.dnd),
            ]
            lbl_w = max(R.Text(a[1], T.F_SUB, T.FG).size(cr)[0]
                        for a in acciones)
            shown = next((a[1] for a in acciones if self.hover == a[2]), None)
            if shown is None:
                shown = "Escritorio %d \u00b7 %dpx" % (
                    self.bspwm.focused + 1, gap)
            txt = R.Text(shown, T.F_SUB, T.DIM)
            chips = R.Row()
            for i, (ico, _lab, tag, activo) in enumerate(acciones):
                if i:
                    chips.add(R.Gap(8))
                chips.add(R.Chip("", T.F_SUB, T.FG,
                                 T.ACCENT if activo else T.SURF_1,
                                 tag=tag,
                                 icon=self._ico(ico, 26,
                                                T.FG if activo else T.DIM),
                                 padx=15, pady=10))
            return R.Stack([R.Row().add(txt), chips], gap=16, center=True)

        if which == "app":
            return self.build_app(cr)

        if which == "launcher":
            return self.build_launcher(cr)

        if which == "emoji":
            return self.build_emoji(cr)

        if which == "wallpaper":
            return self.build_wall(cr)

        if which == "portapapeles":
            return self.build_port(cr)

        if which == "powermenu":
            cur = self.hover or ""
            lbl_w = max(R.Text(a[0], T.F_SUB, T.FG).size(cr)[0]
                        for a in T.G_POWER_ACTS)
            shown = next((a[0] for i, a in enumerate(T.G_POWER_ACTS)
                          if cur == "act:%d" % i), "Apagar o salir")
            txt = R.Text(shown, T.F_SUB, T.DIM)
            chips = R.Row()
            for i, (label, glifo, _cmd) in enumerate(T.G_POWER_ACTS):
                if i:
                    chips.add(R.Gap(8))
                sel = (cur == "act:%d" % i)
                chips.add(R.Chip("", T.F_SUB, T.FG,
                                 T.ACCENT if sel else T.SURF_1,
                                 tag="act:%d" % i,
                                 icon=self._ico(glifo, 26,
                                                T.FG if sel else T.DIM),
                                 padx=15, pady=10))
            # Mismo truco que en el panel de energia: el nombre vive en
            # un hueco de ancho reservado, no dentro del chip, para que
            # los botones no se muevan al pasar por encima.
            return R.Stack([
                R.Row().add(txt),
                chips,
            ], gap=16, center=True)

        if which == "wifi-pw":
            pw = self.pw or {}
            err = pw.get("error")
            cab = R.Row().add(
                self._ico("lock", 28, T.RED if err else T.ACCENT, T.G_LOCK),
                R.Gap(T.GAP_ITEM),
                R.Text(pw.get("ssid", ""), T.F_TITLE, T.FG))

            if pw.get("estado") == "conectando":
                # Mientras nmcli trabaja. La barra NO tiene progreso
                # porque nmcli no lo da: fingir un 60% seria inventarse
                # un dato. Lo que dice es "sigo", que es lo que se sabe.
                return R.Stack([
                    cab,
                    R.Row().add(R.BarIndef(420, 8, self.sp_anim, T.ACCENT)),
                    R.Row().add(R.Text("Conectando\u2026", T.F_SMALL, T.DIM)),
                ], gap=T.GAP_ROW, center=True)

            ver = bool(pw.get("ver"))
            campo = R.Row().add(
                R.Field(380, pw.get("text", ""), T.F_SUB, T.FG,
                        caret=self.caret_on, secret=not ver, tag="pw-field"),
                R.Gap(T.GAP_ITEM),
                # El ojo no es decoracion: una contrasena de wifi se
                # teclea de un papel y sin verla no hay forma de saber
                # si el fallo fue tuyo o del papel.
                R.Row([self._ico("ojo-no" if ver else "ojo", 24,
                                 T.ACCENT if ver else T.DIM,
                                 T.G_OJO_NO if ver else T.G_OJO)],
                      tag="pw-ver"))

            if err:
                pie = R.Text("Contrase\u00f1a incorrecta \u00b7 reint\u00e9ntalo",
                             T.F_SMALL, T.RED)
            elif self._mayusculas():
                # Avisar de esto es la diferencia entre una errata y diez
                # minutos de "pero si es la buena".
                pie = R.Text("Bloq May\u00fas activado", T.F_SMALL, T.ORANGE)
            else:
                pie = R.Text("\u23ce conectar \u00b7 ^H ver \u00b7 esc cancelar",
                             T.F_SMALL, T.DIM2)
            return R.Stack([cab, campo, R.Row().add(pie)],
                           gap=T.GAP_ROW, center=True)

        # ---- wifi
        nets = self.wifi_nets
        if nets is None:
            return R.Row().add(
                self._ico("wifi", 34, T.DIM, T.G_WIFI), R.Gap(18),
                R.Text("Buscando redes\u2026", T.F_TITLE, T.DIM))
        if not nets:
            return R.Row().add(
                self._ico("wifi-off", 34, T.DIM, T.G_WIFI_NO), R.Gap(18),
                R.Text("Sin redes a la vista", T.F_TITLE, T.DIM))

        # Se mide el SSID mas largo para alinear las barras de cobertura
        # en columna; si no, cada fila las pondria a una altura distinta
        # y la lista se ve descuadrada.
        ANCHO = T.WIFI_ANCHO

        # Cabecera: el nombre a la izquierda y la IP pegada a la derecha,
        # en la misma columna que la cobertura de las filas. La IP local
        # vive aqui y no en el notch porque es un dato de consulta, no de
        # vistazo, y su sitio es junto a la red a la que pertenece.
        titulo = R.Row().add(self._ico("wifi", 24, T.DIM, T.G_WIFI),
                             R.Gap(T.GAP_ITEM),
                             R.Text("Wi-Fi", T.F_TITLE, T.FG))
        head = R.Row([R.Gap(T.WIFI_PADX), titulo])
        if si.ip:
            ip = R.Text(si.ip, T.F_SMALL, T.DIM2)
            head.add(R.Gap(max(10, ANCHO - 2 * T.WIFI_PADX
                               - titulo.size(cr)[0] - ip.size(cr)[0])),
                     ip, R.Gap(T.WIFI_PADX))

        filas = []
        for ssid, sig, inuse, sec in nets:
            lvl = 1 + min(3, sig // 26)
            # A cual estas conectado lo dice el PESO del nombre, no un
            # adorno al lado: en una lista de cuatro cosas, lo que se
            # mira son los nombres.
            nombre = R.Text(self._clip(ssid, 26),
                            T.F_TITLE if inuse else T.F_SUB,
                            T.FG if inuse else T.DIM)
            # Candado y cobertura, en ese orden y pegados al borde. El
            # hueco del candado se reserva aunque la red sea abierta, o
            # la columna de la cobertura bailaria de fila en fila.
            der = R.Row([
                self._ico("lock", 18, T.DIM2, T.G_LOCK) if sec else R.Gap(18),
                R.Gap(T.GAP_ITEM),
                R.Bars(lvl, T.FG if inuse else T.DIM, T.DIM2),
            ])
            hueco = max(10, ANCHO - 2 * T.WIFI_PADX
                        - nombre.size(cr)[0] - der.size(cr)[0])
            filas.append(R.Box(R.Row([nombre, R.Gap(hueco), der]),
                               w=ANCHO, padx=T.WIFI_PADX, pady=T.WIFI_PADY,
                               radius=14, tag="wifi:" + ssid))

        # Las filas van casi pegadas y con aire DENTRO: asi se leen como
        # una lista. Separandolas tanto como el aire que llevan dentro
        # --que es como estaba- cada una parecia una tarjeta suelta.
        return R.Stack([head, R.Rule(ANCHO, T.DIM2),
                        R.Stack(filas, gap=T.WIFI_GAP)], gap=T.GAP_ITEM)

    def build_app(self, cr):
        """Menu de una aplicacion (clic derecho en su icono)."""
        it = self.bandeja.busca(self.app_menu)
        if it is None:
            return R.Text("", T.F_SUB, T.FG)
        W = T.DK_MENU_W
        util = W - 2 * T.WIFI_PADX

        def corta(txt, fuente, ancho):
            t = R.Text(txt, fuente, T.FG)
            while t.size(cr)[0] > ancho and len(txt) > 4:
                txt = txt[:min(len(txt) - 2, int(
                    len(txt) * ancho / t.size(cr)[0]) + 1)].rstrip()
                t = R.Text(txt + "\u2026", fuente, T.FG)
            return t

        def fila(tag, contenido):
            return R.Box(contenido, w=W, padx=T.WIFI_PADX, pady=T.WIFI_PADY,
                         radius=14, tag=tag)

        cab = R.Row([R.Gap(T.WIFI_PADX)])
        pb = ventanas.pixbuf(it.app.icono, 44)
        if pb is not None:
            cab.add(R.Image(pb, 44, radius=0), R.Gap(T.GAP_ITEM))
        cab.add(corta(it.app.nombre, T.F_TITLE, util - 60))
        filas = [cab]
        if it.ventanas:
            lista = []
            for wid in it.ventanas[:T.DK_MENU_MAX]:
                foco = wid == self.bandeja.foco
                lista.append(fila("am:w:%d" % wid, R.Row([
                    R.Dot(4, T.ACCENT if foco else T.DIM2),
                    R.Gap(T.GAP_ITEM),
                    corta(sources.titulo(wid) or it.app.nombre, T.F_SUB,
                          util - 30)])))
            filas += [R.Rule(W, T.DIM2), R.Stack(lista, gap=T.WIFI_GAP)]
        accs = []
        if it.app.orden:
            accs.append(("nueva", "Nueva ventana" if it.ventanas else "Abrir",
                         T.FG))
        if it.clave in self.bandeja.catalogo.por_id:
            accs.append(("fijar", "Quitar del dock" if it.fija
                         else "Fijar en el dock", T.FG))
        if it.ventanas:
            n = len(it.ventanas)
            accs.append(("cerrar", "Cerrar" if n == 1
                         else "Cerrar las %d ventanas" % n, T.RED))
        filas += [R.Rule(W, T.DIM2),
                  R.Stack([fila("am:" + k, R.Text(txt, T.F_SUB, col))
                           for k, txt, col in accs], gap=T.WIFI_GAP)]
        return R.Stack(filas, gap=T.GAP_ITEM)

    def _app_accion(self, que):
        it = self.bandeja.busca(self.app_menu)
        self._close_panel()
        if it is not None:
            if que.startswith("w:"):
                ventanas.bspc("node", que[2:], "-f")
            elif que == "nueva":
                self.bandeja.lanzar(it)
            elif que == "fijar":
                self.bandeja.alterna_fija(it)
            elif que == "cerrar":
                for wid in it.ventanas:      # -c se lo pide; -k la mata
                    ventanas.bspc("node", str(wid), "-c")
        self.refresh()

    def build_calendar(self, cr):
        hoy = datetime.date.today()
        # Mes mostrado = hoy + desplazamiento, normalizando el desborde
        # de diciembre a enero con aritmetica sobre meses absolutos.
        m = hoy.month - 1 + self.cal_off
        y, m = hoy.year + m // 12, m % 12 + 1

        return calendario.pinta(cr, self._ico, hoy, y, m)

    @staticmethod
    def _color_temp(t, normal=T.FG):
        """Una temperatura solo es noticia a partir de cierto punto.

        Un portatil a 85 grados esta trabajando; a 95 se esta
        estrangulando. Por debajo es un dato mas y va del color de los
        demas datos.
        """
        if t is None:
            return normal
        if t >= T.TEMP_ARDE:
            return T.RED
        if t >= T.TEMP_TIBIO:
            return T.ORANGE
        return normal

    @staticmethod
    def _gb(n):
        return ("%.1f" % (n / 1073741824.0)).replace(".", ",")

    def _suaviza_carga(self, dt):
        """Acerca lo pintado a lo medido, y dice si todavia se mueve.

        Replegado no se suaviza nada: se copia el valor y se acabo. No
        hay un solo pixel que mirar, y lo que se busca aqui es que la
        animacion no cueste cuando no se ve.
        """
        destino = [n / 100.0 for n in self.carga.nucleos]
        cpu = [max(0.0, min(1.0, self.carga.cpu / 100.0))]
        mem = [max(0.0, min(1.0, self.carga.mem_frac))]
        if self.oculto:
            self.carga_cols = list(destino)
            self.barra_cpu[:] = cpu
            self.barra_mem[:] = mem
            return False

        k = min(1.0, dt * T.CARGA_SUAVE)
        movio = False
        for lista, fin in ((self.carga_cols, destino),
                           (self.barra_cpu, cpu), (self.barra_mem, mem)):
            if len(lista) != len(fin):
                lista[:] = list(fin)
                movio = movio or bool(fin)
                continue
            for i, d in enumerate(fin):
                v = lista[i]
                if abs(d - v) > 0.004:
                    lista[i] = v + (d - v) * k
                    movio = True
        return movio

    def _on_carga(self, ligero=False):
        """Hay muestra nueva. Solo se mueve lo que haga falta.

        Con el panel abierto hay numeros que cambian, asi que se
        reconstruye; en reposo basta con repintar, porque la grafica
        lee su lista en vivo. Y replegado no se hace nada: no hay un
        solo pixel que mirar.
        """
        act = self.activities.get("panel")
        abierto = act is not None and act.data.get("which") == "sistema"
        self.carga.acelera(abierto)
        self.sp_cpu.set(self.carga.cpu / 100.0)
        if not self.oculto:
            self.ensure_tick()
        if ligero:
            # El muestreo ligero solo mueve barras y numero, y los dos
            # se leen en vivo al dibujar: reconstruir el panel seis
            # veces por segundo seria volver a medirlo todo con Pango
            # para cambiar dos digitos.
            return
        if abierto:
            if self._dentro:
                # Mirando el panel: no se cierra debajo de la nariz.
                self._touch_panel()
            self.refresh()
        elif not self.oculto:
            self._damage()

    @staticmethod
    def _tasa(bps):
        """Bytes por segundo en la unidad que toque, sin decimales de mas."""
        if bps >= 1e9:
            return ("%.1f GB/s" % (bps / 1e9)).replace(".", ",")
        if bps >= 1e6:
            return ("%.1f MB/s" % (bps / 1e6)).replace(".", ",")
        if bps >= 1e3:
            return "%d kB/s" % (bps / 1e3)
        return "%d B/s" % bps

    @staticmethod
    def _desde(seg):
        d, r = int(seg // 86400), int(seg % 86400)
        if d:
            return "%dd %dh" % (d, r // 3600)
        if r >= 3600:
            return "%dh %dm" % (r // 3600, (r % 3600) // 60)
        return "%dm" % (r // 60)

    @staticmethod
    def _normaliza(hist, suelo):
        """La grafica a su propia escala.

        Red y disco no tienen tope: pueden ser cuatro kilobytes o
        cuatrocientos megas. Cada grafica se mide contra su propio
        maximo reciente, con un suelo para que el ruido de fondo no
        llene la grafica entera y parezca que esta pasando algo.
        """
        vals = list(hist)
        if not vals:
            return []
        tope = max(max(vals), suelo)
        return [v / tope for v in vals]

    def _bloque(self, cr, W, icono, titulo, derecha, extra=None):
        """Una cabecera de bloque: icono y nombre a la izquierda, el
        dato a la derecha, y el hueco calculado para que los bloques
        queden alineados entre si."""
        izq = R.Row([self._ico(icono, 24, T.DIM), R.Gap(T.GAP_ITEM),
                     R.Text(titulo, T.F_SUB, T.DIM)])
        der = R.Row(derecha if isinstance(derecha, list) else [derecha])
        hueco = max(T.GAP_GROUP, W - izq.size(cr)[0] - der.size(cr)[0]
                    - (extra.size(cr)[0] + T.GAP_ITEM if extra else 0))
        fila = R.Row([izq, R.Gap(hueco), der])
        if extra is not None:
            fila.add(R.Gap(T.GAP_ITEM), extra)
        return fila

    def build_sistema(self, cr):
        """Carga de la maquina, con detalle.

        Arriba el resumen que se mira un segundo --cuanto, a cuantos
        grados y como viene-; debajo, por bloques, lo que se mira
        cuando algo va mal: que nucleo esta clavado, cuanta memoria
        queda, si la red o el disco estan moviendo algo, y cuanto lleva
        encendida.

        Lo que NO esta, y es a proposito: que proceso se lo esta
        comiendo. Para saberlo hay que leer los 483 ficheros de
        /proc/<pid>/stat, que son 27 ms -- mas que todo lo demas de la
        isla junto. Para eso esta htop.
        """
        c = self.carga
        W = T.SIS_ANCHO
        col = self._color_temp(c.temp_cpu, T.ACCENT)

        # --- cabecera: CPU, el porcentaje, y el historial a la derecha
        izq = R.Row([
            self._ico("cpu", 26, T.DIM),
            R.Gap(T.GAP_ITEM),
            R.Text("CPU", T.F_SUB, T.DIM),
            R.Gap(T.GAP_ITEM),
            # En vivo y en un hueco fijo, no rodando: a seis muestras
            # por segundo una cifra que rueda no se lee, y ademas
            # obligaria a reconstruir el panel en cada muestra.
            R.Cifras(lambda: "%d%%" % round(self.sp_cpu.value * 100),
                     "100%", T.F_TITLE, T.FG),
        ])
        chispa = R.Chispa(c.hist, T.SIS_CHISPA_W, T.SIS_CHISPA_H, col)
        hueco = max(T.GAP_GROUP, W - izq.size(cr)[0] - T.SIS_CHISPA_W)
        filas = [R.Row([izq, R.Gap(hueco), chispa]),
                 R.Bar(W, T.SIS_BARRA, self.sp_cpu, col, T.SURF_2)]

        # --- una barra por nucleo, y al lado lo que las explica
        nucleos = R.Columnas(self.carga_cols,
                             T.SIS_COL_W, T.SIS_COL_GAP, T.SIS_COL_H, col)
        detalle = R.Row([
            R.Text("%d n\u00facleos" % len(c.nucleos), T.F_SMALL, T.DIM),
            R.Gap(T.GAP_ITEM),
            R.Text("\u00b7", T.F_SMALL, T.DIM2),
            R.Gap(T.GAP_ITEM),
            R.Text(("%.1f GHz" % c.ghz).replace(".", ","), T.F_SMALL, T.DIM),
        ])
        if c.temp_cpu is not None:
            detalle.add(R.Gap(T.GAP_ITEM),
                        R.Text("\u00b7", T.F_SMALL, T.DIM2),
                        R.Gap(T.GAP_ITEM),
                        R.Text("%d\u00b0" % round(c.temp_cpu), T.F_SMALL,
                               self._color_temp(c.temp_cpu, T.DIM)))
        hueco = max(T.GAP_GROUP,
                    W - nucleos.size(cr)[0] - detalle.size(cr)[0])
        filas.append(R.Row([nucleos, R.Gap(hueco), detalle]))

        # --- memoria, y el intercambio solo si se esta usando
        filas.append(R.Rule(W, T.SURF_2))
        filas.append(self._bloque(
            cr, W, "memoria", "Memoria",
            R.Text("%s / %s GB" % (self._gb(c.mem_usada),
                                   self._gb(c.mem_total)), T.F_SUB, T.FG)))
        filas.append(R.Bar(W, T.SIS_BARRA, c.mem_frac, T.ACCENT, T.SURF_2))
        if c.swap[0] > 64 * 1024 * 1024:
            # Que el sistema tire de intercambio importa: significa que
            # la memoria de verdad no da, y de ahi salen los tirones.
            filas.append(self._bloque(
                cr, W, "swap", "Intercambio",
                R.Text("%s / %s GB" % (self._gb(c.swap[0]),
                                       self._gb(c.swap[1])),
                       T.F_SMALL, T.DIM)))

        # --- red y disco: tasa, grafica propia y lo que ocupa
        filas.append(R.Rule(W, T.SURF_2))
        filas.append(self._bloque(
            cr, W, "red", "Red",
            R.Text("\u2193 %s   \u2191 %s" % (self._tasa(c.red[0]),
                                             self._tasa(c.red[1])),
                   T.F_SMALL, T.FG),
            R.Chispa(self._normaliza(c.red_hist, T.SIS_RED_MIN),
                     T.SIS_CHISPA_W2, T.SIS_CHISPA_H2, T.ACCENT)))
        filas.append(self._bloque(
            cr, W, "disco", "Disco",
            R.Text("\u2193 %s   \u2191 %s" % (self._tasa(c.disco[0]),
                                             self._tasa(c.disco[1])),
                   T.F_SMALL, T.FG),
            R.Chispa(self._normaliza(c.disco_hist, T.SIS_DISCO_MIN),
                     T.SIS_CHISPA_W2, T.SIS_CHISPA_H2, T.ACCENT)))
        if c.disco_uso[1]:
            usado, total = c.disco_uso
            filas.append(R.Row([
                R.Bar(W - 150, T.SIS_BARRA, usado / float(total),
                      T.ACCENT, T.SURF_2),
                R.Gap(T.GAP_ITEM),
                R.Text("%s / %s GB" % (self._gb(usado), self._gb(total)),
                       T.F_SMALL, T.DIM),
            ]))

        # --- el pie: lo que no necesita barra
        pie = R.Row()

        def dato(icono, texto, color=T.DIM):
            if pie.items:
                pie.add(R.Gap(T.GAP_GROUP))
            pie.add(self._ico(icono, 22, T.DIM2), R.Gap(8),
                    R.Text(texto, T.F_SMALL, color))

        for titulo, icono in (("Disco", "disco"), ("Wifi", "red"),
                              ("GPU", "cpu")):
            t = c.temps.get(titulo)
            if t is not None:
                dato(icono, "%d\u00b0" % round(t), self._color_temp(t, T.DIM))
        if c.vatios:
            dato("vatios", ("%.1f W" % c.vatios).replace(".", ","))
        dato("grafica", ("media %.1f" % c.carga1).replace(".", ","),
             T.RED if c.carga1 > len(c.nucleos) * 1.5 else T.DIM)
        if c.arriba:
            dato("reloj-arriba", self._desde(c.arriba))
        if pie.items:
            filas.append(R.Rule(W, T.SURF_2))
            filas.append(pie)
        return R.Stack(filas, gap=T.GAP_ROW - 6)

    # ----------------------------------------- reloj: crono, temp, pomo

    def build_reloj(self, cr):
        """El panel de detras del reloj: cuatro pestanas, un solo tamano.

        Las cuatro miden lo mismo, de ancho y de alto. El panel crece
        desde el dock hacia arriba, asi que con altos distintos la barra
        de pestanas se iria de debajo del dedo a cada clic.
        """
        tab = self.reloj_tab
        cuerpo = {"cal": self.build_calendar, "crono": self.build_crono,
                  "temp": self.build_temp,    "pomo": self.build_pomo}[tab](cr)
        i = [t[0] for t in T.REL_TABS].index(tab)
        if "panel" not in self.activities or not self.pan.abierta:
            self.sp_tab.snap(i)
        elif self.sp_tab.target != i:
            self.sp_tab.set(i)
            self.ensure_tick()
        barra = calendario.Pestanas(
            [(c, self._ico(ico, 24, T.FG if c == tab else T.DIM), nom, c == tab,
              c != "cal" and self.tiempos.corriendo(c)) for c, ico, nom in T.REL_TABS],
            self.sp_tab)
        return R.Stack([barra, R.Cell(cuerpo, calendario.ANCHO, calendario.ALTO)], gap=T.GAP_ROW + 4)

    def _mando(self, icono, tag, col=T.FG, bg=None, ancho=None):
        """Un boton del reloj: casilla de tamano FIJO con un icono.

        Fijo porque el de arrancar se convierte en el de pausa al
        pulsarlo: si el boton midiera lo que mide su icono, cambiaria de
        tamano debajo del dedo y arrastraria a sus vecinos.
        """
        return R.Cell(self._ico(icono, 28, col), ancho or T.REL_CELDA,
                      T.REL_BTN_H, bg=T.SURF_1 if bg is None else bg,
                      radius=T.REL_RADIO, tag=tag)

    def _boton_play(self, corriendo, tag):
        """Arrancar o pausar. Azul cuando va a arrancar: es la accion
        principal del panel, y el azul es lo unico que la isla usa para
        decir 'esto es lo que vas a pulsar'."""
        return self._mando("pause" if corriendo else "play", tag,
                           bg=T.SURF_1 if corriendo else T.ACCENT)

    def _color_tiempo(self, cual, corriendo):
        """El color de una cuenta: blanco si corre, apagado en pausa. El
        pomodoro, en el color de su fase, que dice si toca trabajar o
        parar sin tener que leer nada."""
        if not corriendo:
            return T.DIM
        if cual == "pomo":
            return T.POMO_COL[self.tiempos.pomo.fase]
        return T.FG

    def build_crono(self, cr):
        """Cronometro: las centesimas aparte de los segundos.

        Los segundos son un Rodillo --ruedan, como el reloj- y las
        centesimas un hueco de ancho fijo que se lee en vivo al dibujar.
        No es un capricho: cambian cien veces por segundo, y animar eso
        no se veria, solo costaria. Lo que tiene ritmo de persona rueda;
        lo que corre, corre.
        """
        c = self.tiempos.crono
        col = T.FG if c.activo else T.DIM
        # Las centesimas se apoyan en la misma linea que las cifras
        # grandes. Una fila alinea por el centro, y a mitad de cuerpo
        # eso las dejaria flotando en el aire.
        dy = (R.Text("0", T.F_CRONO, col).size(cr)[1]
              - R.Text("0", T.F_CENT, col).size(cr)[1]) / 2.0
        cifras = R.Row([
            R.Rodillo(self._rodillo("crono", c.texto()), T.F_CRONO, col),
            R.Baja(R.Cifras(lambda: tiempos.centesimas(self.tiempos.crono.valor),
                            ",00", T.F_CENT, col if c.corriendo else T.DIM),
                   dy),
        ])
        mandos = R.Row([
            self._boton_play(c.corriendo, "cro:play"),
            R.Gap(T.REL_GAP),
            self._mando("reset", "cro:reset", T.FG if c.activo else T.DIM2),
        ])
        return R.Stack([cifras, mandos], gap=T.GAP_ROW, center=True)

    def build_temp(self, cr):
        """Temporizador. Los atajos de minutos estan SIEMPRE, corriendo
        o no: pulsar uno arranca de cero con esa duracion, que es el
        gesto con el que se usa esto el 90% de las veces."""
        t = self.tiempos.temp
        filas = []
        if t.activa:
            col = T.FG if t.corriendo else T.DIM
            filas.append(R.Row([R.Rodillo(self._rodillo("temp", t.texto()),
                                          T.F_CRONO, col)]))
            # La barra lee la fraccion EN VIVO: con el valor guardado al
            # construir, se quedaria clavada donde estaba al abrir.
            filas.append(R.Bar(T.REL_ANCHO, T.REL_BARRA,
                               lambda: self.tiempos.temp.frac,
                               T.ACCENT if t.corriendo else T.DIM2, T.SURF_2))
            filas.append(R.Row([
                self._mando("menos", "tmp:-60"),
                R.Gap(T.REL_GAP),
                self._boton_play(t.corriendo, "tmp:play"),
                R.Gap(T.REL_GAP),
                # Cancelar, no rebobinar: una cuenta atras que vuelve a
                # su marca inicial y se queda ahi parada no se puede
                # quitar de en medio nunca, y el notch seguiria
                # ensenandola. Volver a ponerla es un clic en su atajo,
                # que esta justo debajo y ademas sale marcado.
                self._mando("quita", "tmp:quita"),
                R.Gap(T.REL_GAP),
                self._mando("mas", "tmp:+60"),
            ]))
        atajos = R.Row()
        for i, seg in enumerate(C.TEMP_ATAJOS):
            if i:
                atajos.add(R.Gap(T.REL_GAP))
            mins = int(round(seg / 60.0))
            puesto = t.activa and abs(t.total - seg) < 1.0
            atajos.add(R.Cell(R.Text(str(mins), T.F_SUB, T.FG),
                              T.REL_PRE, T.REL_PRE_H,
                              bg=T.ACCENT if puesto else T.SURF_1,
                              radius=T.REL_RADIO, tag="tmp:%d" % seg))
        # La unidad, una sola vez y encima de los atajos. Dentro de cada
        # chip no cabe ("25 min" por cinco pasa del ancho del panel), y
        # sin ella un "25" no dice si son minutos o segundos.
        filas.append(R.Row([R.Text("minutos", T.F_SMALL, T.DIM)]))
        filas.append(atajos)
        return R.Stack(filas, gap=T.GAP_ROW - 4, center=True)

    def build_pomo(self, cr):
        """Pomodoro: la fase manda sobre el color, y los puntos dicen
        por donde va la tanda."""
        p = self.tiempos.pomo
        col = T.POMO_COL[p.fase]
        apagado = col if p.corriendo else T.DIM

        nombre = R.Text(p.nombre, T.F_SUB, T.FG if p.corriendo else T.DIM)
        puntos = R.Row()
        for i in range(p.cada):
            if i:
                puntos.add(R.Gap(10))
            puntos.add(R.Dot(7, col if i < p.hechos else T.SURF_2))
        # Nombre a la izquierda y puntos a la derecha, con el hueco
        # calculado: asi la cabecera mide REL_ANCHO exactos y no se
        # mueve al cambiar "Trabajo" por "Descanso largo".
        hueco = (T.REL_ANCHO - nombre.size(cr)[0] - puntos.size(cr)[0])
        cabecera = R.Row([nombre, R.Gap(max(T.GAP_ITEM, hueco)), puntos])

        filas = [
            cabecera,
            R.Row([R.Rodillo(self._rodillo("pomo", p.texto()),
                             T.F_CRONO, T.FG if p.corriendo else T.DIM)]),
            R.Bar(T.REL_ANCHO, T.REL_BARRA,
                  lambda: self.tiempos.pomo.cuenta.frac, apagado, T.SURF_2),
            R.Row([
                self._boton_play(p.corriendo, "pom:play"),
                R.Gap(T.REL_GAP),
                self._mando("skip", "pom:skip"),
                R.Gap(T.REL_GAP),
                self._mando("reset", "pom:reset"),
            ]),
        ]
        return R.Stack(filas, gap=T.GAP_ROW, center=True)

    def _reloj_abre(self, tab):
        """Abre el panel del reloj en una pestana concreta, sin alternar.

        Lo usa el evento externo, que pide VER algo: si alternase, un
        segundo 'dock-send tiempo' cerraria el panel justo cuando
        acabas de pedir que se vea.
        """
        act = self.activities.get("panel")
        if act is not None and act.data.get("which") == "calendar":
            self._reloj_ir(tab)
        else:
            self._close_panel()
            self.open_panel("calendar", tab)

    def _reloj_ir(self, tab):
        """Cambia de pestana sin cerrar el panel."""
        self.reloj_tab = tab
        act = self.activities.get("panel")
        if act is not None:
            act.data["tab"] = tab
        if tab == "cal":
            self.cal_off = 0
        self._touch_panel()
        self.refresh()

    def _tiempo_accion(self, tag):
        """Un mando del reloj. La etiqueta es "<quien>:<que>"."""
        quien, _, acc = tag.partition(":")
        t = self.tiempos
        if quien == "cro":
            if acc == "play":
                t.crono.alterna()
            elif acc == "reset":
                t.crono.reinicia()
        elif quien == "tmp":
            if acc == "play":
                t.temp.alterna()
            elif acc in ("quita", "reset"):
                t.temp.borra()
            elif acc[:1] in "+-":
                corria = t.temp.corriendo
                t.temp.suma(int(acc))
                # Sumar minutos sin nada en marcha arranca: si no, el
                # +1 dejaria una cuenta puesta y parada, y habria que
                # pulsar dos veces para lo mismo.
                if acc[:1] == "+" and not corria:
                    t.temp.arranca()
            else:
                t.temp.arranca(int(acc))       # un atajo de minutos
        elif quien == "pom":
            if acc == "play":
                t.pomo.alterna()
            elif acc == "skip":
                # Saltar no arranca lo que estaba parado: solo cambia de
                # fase. Si corria, sigue corriendo.
                t.pomo.avanza(seguir=t.pomo.corriendo)
            elif acc == "reset":
                t.pomo.reinicia()
        self._programa_fin()
        self._touch_panel()
        self.refresh()

    def _programa_fin(self):
        """Un temporizador EXACTO por cada cuenta atras en marcha.

        No vale con mirar el reloj en el bucle de animacion: ese bucle se
        para en cuanto nada se mueve --que es justo lo que pasa con el
        notch replegado y una cuenta corriendo- y la alarma llegaria
        cuando volvieses a mover el raton. Y mirar cada segundo seria
        despertar al proceso 1500 veces para no hacer nada en 1499.
        """
        for cual, cuenta in self.tiempos.cuentas():
            viejo = self._fin.pop(cual, None)
            if viejo is not None:
                GLib.source_remove(viejo)
            if not (cuenta.activa and cuenta.corriendo):
                continue
            # 30 ms de mas: despertar un pelo tarde sobra, y despertar
            # antes obliga a reprogramar.
            ms = max(1, int(cuenta.restante * 1000) + 30)
            self._fin[cual] = GLib.timeout_add(ms, self._acaba, cual)

    def _acaba(self, cual):
        """Se ha cumplido una cuenta atras."""
        self._fin.pop(cual, None)
        cuenta = dict(self.tiempos.cuentas()).get(cual)
        if cuenta is None or not cuenta.acabada:
            # GLib puede despertar antes de la cuenta: se reprograma en
            # vez de dar por terminado algo que no lo esta.
            self._programa_fin()
            return False

        if cual == "temp":
            total = cuenta.total
            cuenta.pausa()
            self._suena(C.SONIDO_FIN)
            self.activities["tiempo"] = Activity(
                "tiempo", 38, 30.0,
                {"cual": "temp", "icono": "temp", "color": T.ACCENT,
                 "titulo": "Se acab\u00f3 el tiempo",
                 "cuerpo": "Temporizador de %s" % tiempos.mmss(total, True),
                 "repite": True, "total": total}, "card")
        else:
            p = self.tiempos.pomo
            # La fase siguiente arranca sola. Pararse a esperar un clic
            # convertiria el descanso en algo que hay que administrar, y
            # el pomodoro existe para no tener que pensar en el reloj.
            p.avanza(seguir=True)
            self._suena(C.SONIDO_FASE)
            hechos = p.ronda
            self.activities["tiempo"] = Activity(
                "tiempo", 38, 8.0,
                {"cual": "pomo", "icono": "pomo", "color": T.POMO_COL[p.fase],
                 "titulo": p.nombre,
                 "cuerpo": "%s \u00b7 %d pomodoro%s" % (
                     tiempos.mmss(p.cuenta.total, True), hechos,
                     "" if hechos == 1 else "s")}, "card")
            self._programa_fin()
        self.refresh()
        return False

    def _suena(self, ruta):
        """El aviso sonoro. Un temporizador que solo avisa en pantalla no
        sirve: lo pones justo para irte a hacer otra cosa."""
        if C.SONIDO and ruta and os.path.exists(ruta):
            self._spawn("%s %s" % (C.SONIDO, shlex.quote(ruta)))

    def _tick_tiempos(self):
        """Refresca cuando CAMBIA el texto de algun contador.

        El contenido de la isla no se reconstruye por fotograma, asi que
        las cifras que ruedan necesitan que alguien las ponga al dia; y
        reconstruir a ciegas cada vez seria medirlo todo con Pango para
        nada 59 veces de cada 60, que es el mismo argumento por el que
        el reloj solo se refresca al cambiar el minuto.
        """
        cambio = False
        for cual, texto in self.tiempos.textos().items():
            if self._ult_t.get(cual) != texto:
                self._ult_t[cual] = texto
                cambio = True
        # Con el notch replegado no se refresca NADA aunque la cuenta
        # corra: ahi no hay un solo pixel que mirar, y cada refresco
        # arrastra medio segundo de muelle a 120 Hz. Un pomodoro de 25
        # minutos despertaria al proceso unas cien mil veces para
        # dibujar una cifra que nadie ve. Al volver a asomar se pone al
        # dia de golpe, que es lo que hace _mostrar.
        if cambio and not self.oculto:
            self.refresh()

    def _results(self, q):
        """Resultados de todos los origenes, ya ordenados.

        Cada uno es (tipo, titulo, subtitulo, icono, carga util). Tener
        un solo tipo de resultado es lo que permite que el teclado, el
        raton y el dibujado no tengan que saber de donde salio cada
        cosa.
        """
        q = q.strip()
        out = []

        # La calculadora va primero: si lo escrito es una cuenta, es
        # casi seguro lo que se busca y no un nombre de programa.
        val = sources.calc_eval(q) if q else None
        if val is not None:
            out.append(("calc", val, "%s \u00b7 \u23ce copia" % q, None, val))

        if not q:
            # Sin busqueda: primero las ventanas abiertas y luego lo mas
            # usado. En un gestor de mosaico, lo que suele querer quien
            # abre el lanzador es saltar a algo que ya tiene abierto; y
            # mientras no haya historial de uso, una rodaja alfabetica
            # de 275 aplicaciones no dice absolutamente nada.
            for wid, titulo, clase in self.wins[:3]:
                out.append(("win", titulo, "Ventana \u00b7 %s" % clase,
                            clase, wid))
            apps = sorted(self.apps,
                          key=lambda a: -sources.frec_score(a[1]))
            apps = [a for a in apps if sources.frec_score(a[1]) > 0][:5]
            out += [("app", a[0], "Aplicaci\u00f3n", a[2], a[1]) for a in apps]
            return out[:5]

        ql = sources.sin_tildes(q)

        # Una cuenta atras escrita a mano: "10 min", "temporizador 25".
        # Va con la calculadora, arriba del todo, por el mismo motivo:
        # si lo que has escrito es una duracion, no es el nombre de un
        # programa.
        seg = tiempos.duracion(q)
        if seg:
            out.append(("accion", "Temporizador de %s"
                        % tiempos.humano(seg),
                        "Empieza la cuenta atr\u00e1s", "temp",
                        "accion:temp:%d" % seg))

        for wid, titulo, clase in self.wins:
            if ql in titulo.lower() or ql in clase.lower():
                out.append(("win", titulo, "Ventana \u00b7 %s" % clase,
                            clase, wid))

        # Antes que las aplicaciones: con la misma puntuacion gana lo
        # que no se puede abrir de otra forma. "Pomodoro" no es un
        # programa que puedas lanzar desde otro sitio.
        for clave, titulo, palabras, icono in T.ACCIONES:
            tl = sources.sin_tildes(titulo)
            if not (tl.startswith(ql) or ql in palabras):
                continue
            out.append(("accion", titulo, T.ACCION_SUB.get(clave, ""),
                        icono, "accion:" + clave))

        for a in sources.match_apps(self.apps, q, 6):
            out.append(("app", a[0], "Aplicaci\u00f3n", a[2], a[1]))

        # Lo copiado que case con lo escrito. Solo CON busqueda: sin
        # ella, el lanzador tiene que enseñar ventanas y aplicaciones,
        # que es a lo que se abre el 95% de las veces.
        for txt in self.portapapeles.busca(q):
            una = " ".join(txt.split())
            out.append(("clip", self._clip(una, 52),
                        "Portapapeles \u00b7 \u23ce copia", None, txt))

        # Empate entre aplicaciones: gana la mas usada.
        out.sort(key=lambda r: (0 if r[0] == "calc" else
                                1 if r[0] == "win" else
                                3 if r[0] == "clip" else 2,
                                -sources.frec_score(r[4])))

        if not out and " " not in q and q.isascii():
            out.append(("cmd", q, "Ejecutar comando", None, q))
        return out[:5]

    def build_launcher(self, cr):
        st = self.launch or {"q": "", "sel": 0, "res": []}
        res = st["res"]
        ANCHO = 560

        cab = R.Row().add(
            self._ico("search", 28, T.DIM, T.G_SEARCH),
            R.Gap(T.GAP_ITEM),
            R.Field(ANCHO - 46, st["q"], T.F_SUB, T.FG,
                    caret=self.caret_on, secret=False))
        filas = [cab]

        if not res:
            filas.append(R.Row().add(
                R.Gap(T.GAP_ITEM),
                R.Text("Sin resultados" if st["q"] else "Escribe para buscar",
                       T.F_SUB, T.DIM2)))
            return R.Stack(filas, gap=T.GAP_ROW)

        sel = min(st["sel"], len(res) - 1)
        tipo, titulo, sub, icono, _carga = res[sel]

        # Destacado: lo que hara el Intro, en grande y con su tipo. Una
        # lista sola obliga a leer linea a linea para saber que esta
        # seleccionado; asi se ve de un vistazo.
        # Una accion trae el nombre de SU icono (el cronometro, el reloj
        # de arena), no un icono del tema: enseñar el mismo glifo
        # generico en las seis no distinguiria una de otra.
        pb = (None if tipo == "accion"
              else sources.load_icon(icono, 56, titulo) if icono else None)
        glifo = icono if tipo == "accion" else T.G_RES[tipo][0]
        hero = R.Row().add(
            R.Image(pb, 56) if pb is not None
            else self._ico(glifo, 44, T.ACCENT),
            R.Gap(18),
            R.Stack([
                R.Row().add(R.Text(self._clip(titulo, 28), T.F_HERO, T.FG)),
                R.Row().add(R.Text(self._clip(sub, 40), T.F_SMALL, T.DIM)),
            ], gap=4))
        filas.append(hero)
        filas.append(R.Rule(ANCHO, T.DIM2))

        for i, (t2, tit2, _s2, ic2, _p2) in enumerate(res):
            pb2 = (None if t2 == "accion"
                   else sources.load_icon(ic2, 26, tit2) if ic2 else None)
            g2, etq2 = T.G_RES[t2]
            if t2 == "accion":
                g2 = ic2
            nombre = R.Text(self._clip(tit2, 30), T.F_SMALL,
                            T.FG if i == sel else T.DIM)
            ancho_nom = nombre.size(cr)[0]
            etq = R.Text(etq2, T.F_SMALL, T.DIM2)
            # La etiqueta de tipo se alinea a la derecha con un hueco
            # calculado, para que forme columna en vez de ir pegada a
            # cada nombre.
            hueco = max(10, ANCHO - 2 * 12 - 26 - T.GAP_ITEM
                        - ancho_nom - etq.size(cr)[0])
            fila = R.Row([
                R.Image(pb2, 26) if pb2 is not None
                else self._ico(g2, 22, T.DIM2),
                R.Gap(T.GAP_ITEM), nombre, R.Gap(hueco), etq,
            ])
            filas.append(R.Box(fila, bg=T.SURF_1 if i == sel else None,
                               w=ANCHO, padx=12, pady=7, tag="app:%d" % i))

        filas.append(R.Row().add(
            R.Text("\u2191\u2193 navegar \u00b7 \u23ce abrir \u00b7 esc cerrar",
                   T.F_SMALL, T.DIM2)))
        return R.Stack(filas, gap=10)

    def _start_launcher(self):
        # Las ventanas se consultan AQUI y no en un ciclo: son ~10 ms y
        # solo importan mientras el lanzador esta abierto.
        self.wins = sources.list_windows()
        if sources.apps_mtime() != getattr(self, "_apps_mtime", None):
            self._index_apps()
        self.launch = {"q": "", "sel": 0, "res": []}
        self.launch["res"] = self._results("")
        self.activities["panel"] = Activity(
            "panel", 50, None, {"which": "launcher"}, "panel")
        def fallo():
            self.launch = None
            self.activities.pop("panel", None)
            self.on_event({"kind": "notify", "app": "Lanzador",
                           "body": "No se pudo capturar el teclado"})
            self.refresh()

        # El panel se abre YA y la captura llega detras: esperar a tenerla
        # para pintar dejaria medio segundo de pantalla muerta despues de
        # pulsar el atajo.
        self._grab_retry(Gdk.SeatCapabilities.KEYBOARD
                         | Gdk.SeatCapabilities.ALL_POINTING, fallo)
        self._blink_on()
        self.refresh()

    def _launch_sel(self):
        st = self.launch
        if not st or not st["res"]:
            return
        tipo, titulo, _sub, _ic, carga = st["res"][min(st["sel"],
                                                       len(st["res"]) - 1)]
        self._close_panel()
        self.refresh()

        if tipo == "clip":
            ok = sources.copy_clipboard(carga)
            self.on_event({"kind": "notify", "app": "Portapapeles",
                           "body": self._clip(" ".join(carga.split()), 60)
                                   if ok else "No se pudo copiar"})
            return

        if tipo == "calc":
            ok = sources.copy_clipboard(carga)
            self.on_event({"kind": "notify", "app": "Calculadora",
                           "body": ("%s copiado" % carga) if ok
                                   else "No se pudo copiar"})
            return

        if tipo == "accion":
            sources.frec_bump(carga)
            self._accion(carga[len("accion:"):])
            return

        if tipo == "win":
            # Saltar a una ventana ya abierta en vez de lanzar otra
            # instancia, que es lo que haria un lanzador a secas.
            self._spawn("bspc node %s -f" % carga)
            sources.frec_bump("win:" + titulo)
            return

        sources.frec_bump(carga)
        self._spawn(carga)

    def _accion(self, clave):
        """Una accion del lanzador: abre el panel que toca y, si lo que
        has escrito es "cronometro", lo pone EN MARCHA.

        Quien escribe el nombre de un cronometro y pulsa Intro quiere
        medir algo, no mirar un cero parado. Lo que no arranca solo es
        el temporizador sin minutos, porque ahi falta justo el dato.
        """
        if clave.startswith("temp:"):
            self.tiempos.temp.arranca(int(clave[5:]))
            self._programa_fin()
            self._reloj_abre("temp")
            return
        if clave in ("crono", "temp", "pomo", "cal"):
            if clave == "crono" and not self.tiempos.crono.corriendo:
                self.tiempos.crono.alterna()
            elif clave == "pomo" and not self.tiempos.pomo.corriendo:
                self.tiempos.pomo.alterna()
            self._programa_fin()
            self._reloj_abre(clave)
            return
        self.open_panel(clave)

    def _captura_accion(self, acc):
        """Abrir, ver la carpeta o borrar la captura que se ensena."""
        act = self.activities.get("captura")
        if act is None:
            return
        ruta = act.data.get("path") or ""
        self.activities.pop("captura", None)
        if acc == "abrir" and ruta:
            self._spawn("%s %s" % (C.CMD_VISOR, shlex.quote(ruta)))
        elif acc == "carpeta":
            self._spawn("%s %s" % (C.CMD_CARPETA,
                                   shlex.quote(C.CAPTURA_DIR)))
        elif acc == "borrar":
            try:
                os.unlink(ruta)
                aviso = "Borrada"
            except OSError:
                aviso = "No se pudo borrar"
            # Se dice que se borro. Un fichero que desaparece sin mas
            # deja la duda de si llego a borrarse, y encima la copia
            # del portapapeles sigue ahi.
            self.on_event({"kind": "notify", "app": "Captura",
                           "body": aviso})
            return
        self.refresh()

    def _spawn(self, cmd):
        # Con la salida al limbo: lo que se lanza desde aqui hereda la
        # nuestra, y el log de la isla acababa lleno de los errores de
        # Chrome --cientos de lineas- hasta dejar de servir para
        # diagnosticar nada, que es justo para lo que esta.
        try:
            GLib.spawn_async(["/bin/sh", "-c",
                              "%s >/dev/null 2>&1" % cmd],
                             flags=GLib.SpawnFlags.SEARCH_PATH)
        except Exception:
            self.on_event({"kind": "notify", "app": "Lanzador",
                           "body": "No se pudo ejecutar"})

    # ------------------------------------------------ selector de emoji

    def _start_emoji(self):
        if not sources.emoji_index():
            # Sin la lista de Unicode no hay nada que enseñar. Se dice en
            # vez de abrir una rejilla vacia, y se dice DONDE buscarla.
            self.on_event({"kind": "notify", "app": "Emoji",
                           "body": "Falta %s (paquete unicode-data)"
                                   % os.path.basename(C.EMOJI_DATA)})
            self.refresh()
            return

        # La ventana de destino se mira AHORA, antes de capturar el
        # teclado: es la que tenias delante al pulsar el atajo, y es
        # donde va a caer el emoji. Mirarla al insertar daria la ventana
        # equivocada si algo le robo el foco mientras elegias.
        self.emo_destino = sources.ventana_enfocada()
        self.emo = {"q": "", "sel": 0, "top": 0,
                    "res": sources.emoji_buscar("")}
        self.activities["panel"] = Activity(
            "panel", 50, None, {"which": "emoji"}, "panel")

        def fallo():
            self.emo = None
            self.activities.pop("panel", None)
            self.on_event({"kind": "notify", "app": "Emoji",
                           "body": "No se pudo capturar el teclado"})
            self.refresh()

        self._grab_retry(Gdk.SeatCapabilities.KEYBOARD
                         | Gdk.SeatCapabilities.ALL_POINTING, fallo)
        self._blink_on()
        self.refresh()

    def _emo_vista(self):
        """Deja visible la fila del seleccionado.

        La rejilla no se desplaza sola con la seleccion: solo cuando
        esta se sale por arriba o por abajo, y entonces lo justo para
        volver a entrar. Recentrarla en cada tecla haria que el
        contenido se moviese mientras la vista se queda quieta, que es
        lo contrario de lo que espera quien mira.
        """
        st = self.emo
        total = len(st["res"])
        filas = (total + T.EMO_COLS - 1) // T.EMO_COLS
        st["sel"] = max(0, min(st["sel"], total - 1))
        fila = st["sel"] // T.EMO_COLS
        if fila < st["top"]:
            st["top"] = fila
        elif fila >= st["top"] + T.EMO_FILAS:
            st["top"] = fila - T.EMO_FILAS + 1
        st["top"] = max(0, min(st["top"], max(0, filas - T.EMO_FILAS)))

    @staticmethod
    def _emo_cats(res):
        """[(etiqueta, indice donde empieza)] en el orden de la lista.

        Se calcula de la propia lista y no de una tabla fija: asi
        "Recientes" aparece solo cuando hay algo usado, y el orden es
        siempre el mismo que ve la rejilla.
        """
        cats = []
        for i, e in enumerate(res):
            if not cats or e[2] != cats[-1][0]:
                cats.append((e[2], i))
        return cats

    def _emo_ir(self, indice):
        """Lleva la seleccion ahi y pone ESA fila arriba del todo.

        _emo_vista solo desplaza lo justo para que se vea, que es lo que
        quieren las flechas; pero al saltar a una categoria dejaria su
        primera fila pegada abajo, con el grupo anterior ocupando la
        rejilla. Saltar a un sitio es empezar a mirar ahi.
        """
        st = self.emo
        st["sel"] = max(0, min(indice, len(st["res"]) - 1))
        filas = (len(st["res"]) + T.EMO_COLS - 1) // T.EMO_COLS
        st["top"] = max(0, min(st["sel"] // T.EMO_COLS,
                               max(0, filas - T.EMO_FILAS)))

    def _emo_grupo(self, paso):
        """Salta al primer emoji del grupo siguiente o anterior."""
        st = self.emo
        res = st["res"]
        # Los indices donde cambia la etiqueta: son los comienzos de
        # grupo. Se calculan aqui y no se guardan porque la lista cambia
        # con cada letra que se escribe.
        inicios = [0] + [i for i in range(1, len(res))
                         if res[i][2] != res[i - 1][2]]
        if paso > 0:
            self._emo_ir(next((i for i in inicios if i > st["sel"]),
                              inicios[-1]))
        else:
            previos = [i for i in inicios if i < st["sel"]]
            self._emo_ir(previos[-1] if previos else 0)

    def build_emoji(self, cr):
        st = self.emo or {"q": "", "sel": 0, "top": 0, "res": []}
        res = st["res"]
        ANCHO = T.EMO_ANCHO

        cab = R.Row().add(
            self._ico("search", 28, T.DIM, T.G_SEARCH),
            R.Gap(T.GAP_ITEM),
            R.Field(ANCHO - 28 - T.GAP_ITEM, st["q"], T.F_SUB, T.FG,
                    caret=self.caret_on, secret=False))
        if not res:
            return R.Stack([cab, R.Row().add(
                R.Gap(T.GAP_ITEM),
                R.Text("Ning\u00fan emoji se llama as\u00ed", T.F_SUB, T.DIM2))],
                gap=T.GAP_ROW)

        sel = min(st["sel"], len(res) - 1)
        # Solo las filas que tengan algo. Buscando "fuego" salen ocho
        # emoji, y cuatro filas vacias debajo serian un panel de 400 px
        # con una sola fila dentro: el panel se ajusta a su contenido,
        # como el del wifi con dos redes.
        filas = (len(res) + T.EMO_COLS - 1) // T.EMO_COLS
        rejilla = []
        for f in range(st["top"], min(st["top"] + T.EMO_FILAS, filas)):
            fila = R.Row()
            for c in range(T.EMO_COLS):
                i = f * T.EMO_COLS + c
                if i >= len(res):
                    # Lo que falta de la ULTIMA fila si va como hueco del
                    # ancho de una celda: sin el, la fila mediria menos y
                    # la isla se estrecharia al llegar al final de la
                    # lista.
                    fila.add(R.Gap(T.EMO_CELDA))
                    continue
                # SURF_2 y no el SURF_1 de las filas del lanzador: alli
                # el realce es una banda de 560 px y con muy poco
                # contraste ya se ve, aqui es un cuadrado de 52 y al
                # mismo tono no se encontraba de un vistazo.
                fila.add(R.Cell(R.Emoji(res[i][0]),
                                T.EMO_CELDA, T.EMO_CELDA,
                                bg=T.SURF_2 if i == sel else None,
                                tag="emo:%d" % i))
            rejilla.append(fila)

        nombre = R.Text(self._clip(res[sel][1], 32), T.F_SMALL, T.FG)
        grupo = R.Text(res[sel][2], T.F_SMALL, T.DIM2)
        hueco = max(10, ANCHO - nombre.size(cr)[0] - grupo.size(cr)[0])

        partes = [cab, R.Stack(rejilla, gap=0)]
        # Con busqueda NO hay barra de categorias: los resultados vienen
        # de toda la lista y mezclados, asi que una barra ahi senalaria
        # a grupos que ya no estructuran nada.
        partes.append(R.Rule(ANCHO, T.DIM2))
        if not st["q"]:
            # Debajo del filete y no encima: asi la barra pertenece al
            # pie --con el nombre y la ayuda- en vez de colgar de la
            # ultima fila de la rejilla, que es donde se veia pegada.
            partes.append(self._emo_barra(cr, res, sel, ANCHO))
        partes.append(R.Row([nombre, R.Gap(hueco), grupo]))
        partes.append(R.Row().add(R.Text(
            "\u2190\u2192\u2191\u2193 mover \u00b7 \u21e5 categor\u00eda "
            "\u00b7 \u23ce insertar \u00b7 esc cerrar",
            T.F_SMALL, T.DIM2)))
        return R.Stack(partes, gap=10)

    def _emo_barra(self, cr, res, sel, ancho):
        """Las categorias, abajo, como en el teclado de iOS."""
        cats = self._emo_cats(res)
        # La activa es la ULTIMA que empieza en o antes de la seleccion.
        activa = 0
        for n, (_etq, ini) in enumerate(cats):
            if ini <= sel:
                activa = n
        fila = R.Row()
        celda = min(T.EMO_CAT_CELDA, ancho / float(max(1, len(cats))))
        for n, (etq, _ini) in enumerate(cats):
            icono = T.EMO_CATS.get(etq)
            dibujo = (R.Emoji(icono, alpha=1.0 if n == activa
                              else T.EMO_CAT_ALFA)
                      if icono else R.Text(etq[:2], T.F_SMALL, T.DIM))
            fila.add(R.Cell(dibujo, celda, celda,
                            bg=T.SURF_2 if n == activa else None,
                            radius=12, tag="cat:%d" % n))
        # Centrada bajo la rejilla: las categorias son menos anchas que
        # las diez columnas y pegadas a la izquierda se verian sueltas.
        sobra = max(0.0, ancho - celda * len(cats))
        return R.Row([R.Gap(sobra / 2.0), fila])

    def _key_emoji(self, ev):
        if self._atajo_propio(ev, "emoji"):
            return True
        st = self.emo
        kv = ev.keyval
        pag = T.EMO_COLS * T.EMO_FILAS
        if kv == Gdk.KEY_Escape:
            self._close_panel()
            self.refresh()
            return True
        if kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._emoji_sel()
            return True
        if kv == Gdk.KEY_Right:
            st["sel"] += 1
        elif kv == Gdk.KEY_Left:
            st["sel"] -= 1
        elif kv == Gdk.KEY_Down:
            # En la ultima fila incompleta, bajar lleva al final de la
            # lista en vez de no hacer nada: es el gesto de "lo de mas
            # abajo", y quedarse quieto se lee como que la tecla no va.
            st["sel"] = (st["sel"] + T.EMO_COLS
                         if st["sel"] + T.EMO_COLS < len(st["res"])
                         else len(st["res"]) - 1)
        elif kv == Gdk.KEY_Up:
            if st["sel"] >= T.EMO_COLS:
                st["sel"] -= T.EMO_COLS
        elif kv in (Gdk.KEY_Page_Down, Gdk.KEY_Next):
            st["sel"] += pag
        elif kv in (Gdk.KEY_Page_Up, Gdk.KEY_Prior):
            st["sel"] -= pag
        elif kv == Gdk.KEY_Home:
            st["sel"] = 0
        elif kv == Gdk.KEY_End:
            st["sel"] = len(st["res"]) - 1
        elif kv == Gdk.KEY_Tab:
            self._emo_grupo(+1)
        elif kv == Gdk.KEY_ISO_Left_Tab:
            self._emo_grupo(-1)
        elif kv == Gdk.KEY_BackSpace:
            st["q"] = st["q"][:-1]
            st["res"] = sources.emoji_buscar(st["q"])
            st["sel"] = st["top"] = 0
        else:
            ch = Gdk.keyval_to_unicode(kv)
            if ch < 32:
                return True
            st["q"] += chr(ch)
            st["res"] = sources.emoji_buscar(st["q"])
            st["sel"] = st["top"] = 0
        self._emo_vista()
        self.refresh()
        return True

    def _emoji_sel(self):
        st = self.emo
        if not st or not st["res"]:
            return
        ch, nombre = st["res"][min(st["sel"], len(st["res"]) - 1)][:2]
        destino = self.emo_destino
        self._close_panel()
        self.refresh()
        sources.frec_bump("emoji:" + ch)

        # El pegado es una pulsacion sintetica de Ctrl+V, asi que la
        # captura del teclado tiene que estar DE VERDAD soltada antes de
        # mandarla: si no, se la come la propia isla. _close_panel se lo
        # pide a X, y sync espera a que X lo haya hecho. Es lo mismo que
        # un retardo de cortesia, pero medido por el servidor en vez de
        # adivinado.
        gd = self.get_display()
        if gd is not None:
            gd.sync()

        def trabajo():
            # En un hilo: son ~100 ms de xclip y xdotool, y pagarlos en
            # el hilo de GTK se veria como un tiron justo en la
            # animacion de cierre.
            como = sources.pegar(ch, destino)
            GLib.idle_add(self._tras_emoji, ch, nombre, como)
        threading.Thread(target=trabajo, daemon=True).start()

    def _tras_emoji(self, ch, nombre, como):
        if como == "escrito":
            # Ya esta donde querias: avisar de lo que acabas de ver
            # aparecer solo seria ruido.
            return False
        self.on_event({"kind": "notify", "app": "Emoji",
                       "body": ("%s %s copiado" % (ch, nombre))
                               if como == "portapapeles"
                               else "No se pudo copiar %s" % ch})
        return False

    # ------------------------------------------------ selector de fondos

    def _start_wall(self):
        fondos = sources.wallpapers()
        if not fondos:
            # Sin carpeta no hay nada que ensenar, y se dice DONDE se
            # busca en vez de abrir una rejilla vacia.
            self.on_event({"kind": "notify", "app": "Wallpaper",
                           "body": "No hay fondos en %s"
                                   % os.path.basename(C.WALL_DIRS[0])})
            self.refresh()
            return
        puesto = sources.wallpaper_actual()
        # Se abre SOBRE el que esta puesto y no en el primero: lo normal
        # al abrir esto es irse al de al lado, no empezar desde arriba.
        sel = fondos.index(puesto) if puesto in fondos else 0
        self.wall = {"q": "", "sel": sel, "top": 0,
                     "res": fondos, "todos": fondos, "puesto": puesto}
        self._wall_vista()
        self.activities["panel"] = Activity(
            "panel", 50, None, {"which": "wallpaper"}, "panel")

        def fallo():
            self.wall = None
            self.activities.pop("panel", None)
            self.on_event({"kind": "notify", "app": "Wallpaper",
                           "body": "No se pudo capturar el teclado"})
            self.refresh()

        self._grab_retry(Gdk.SeatCapabilities.KEYBOARD
                         | Gdk.SeatCapabilities.ALL_POINTING, fallo)
        self._blink_on()
        self._wall_pide()
        self.refresh()

    def _wall_pide(self):
        """Encarga las miniaturas de la pagina que se esta mirando."""
        st = self.wall
        if not st:
            return
        pag = T.WALL_COLS * T.WALL_FILAS
        ini = st["top"] * T.WALL_COLS
        # La pagina siguiente tambien: asi al bajar ya esta puesta en
        # vez de aparecer vacia y rellenarse delante de ti.
        sources.wallpaper_pide(st["res"][ini:ini + 2 * pag],
                               (T.WALL_TH_SEL, T.WALL_TH_H),
                               self._wall_lista)

    def _wall_lista(self, _ruta):
        if self.wall is not None:
            self.refresh()
        return False

    def _wall_vista(self):
        """Deja visible la fila del seleccionado."""
        st = self.wall
        fila = st["sel"] // T.WALL_COLS
        if fila < st["top"]:
            st["top"] = fila
        elif fila >= st["top"] + T.WALL_FILAS:
            st["top"] = fila - T.WALL_FILAS + 1

    def _wall_nombre(self, ruta):
        return os.path.splitext(os.path.basename(ruta))[0]

    def build_wall(self, cr):
        st = self.wall or {"q": "", "sel": 0, "top": 0, "res": [],
                           "puesto": None}
        res = st["res"]
        ANCHO = T.WALL_ANCHO

        cab = R.Row().add(
            self._ico("search", 28, T.DIM, T.G_SEARCH),
            R.Gap(T.GAP_ITEM),
            R.Field(ANCHO - 28 - T.GAP_ITEM, st["q"], T.F_SUB, T.FG,
                    caret=self.caret_on, secret=False))
        if not res:
            return R.Stack([cab, R.Row().add(
                R.Gap(T.GAP_ITEM),
                R.Text("Ning\u00fan fondo se llama as\u00ed",
                       T.F_SUB, T.DIM2))], gap=T.GAP_ROW)

        sel = min(st["sel"], len(res) - 1)
        filas = (len(res) + T.WALL_COLS - 1) // T.WALL_COLS
        rejilla = []
        for f in range(st["top"], min(st["top"] + T.WALL_FILAS, filas)):
            fila = R.Row()
            for c in range(T.WALL_COLS):
                i = f * T.WALL_COLS + c
                if i >= len(res):
                    # El hueco de la ultima fila mide una casilla: sin
                    # el, la fila seria mas estrecha y la isla se
                    # encogeria al llegar al final.
                    fila.add(R.Gap(T.WALL_CELDA_W))
                    continue
                ruta = res[i]
                # El señalado, grande y a plena luz; el resto encogidos
                # y atenuados. Con todas iguales, lo unico que decia
                # cual era el elegido era el realce de debajo, y sobre
                # una foto clara no se encontraba.
                esta = (i == sel)
                alto = T.WALL_TH_SEL if esta else T.WALL_TH_H
                puesto = (ruta == st["puesto"])
                fila.add(R.Cell(
                    R.Thumb(sources.wallpaper_mini(ruta, alto), alto,
                            radius=10,
                            ancho=T.WALL_TH_SEL_W if esta else T.WALL_TH_W,
                            borde=(T.ACCENT if puesto
                                   else T.FG if esta else None),
                            alpha=1.0 if esta else T.WALL_TH_ALFA),
                    T.WALL_CELDA_W, T.WALL_CELDA_H,
                    # Sin plato detras: la casilla gris asomaba por
                    # encima y por debajo de la foto como un borde
                    # suelto, y el tamaño ya dice cual es.
                    tag="wp:%d" % i))
            rejilla.append(fila)

        nombre = R.Text(self._clip(self._wall_nombre(res[sel]), 38),
                        T.F_SMALL, T.FG)
        cuenta = R.Text("%d de %d" % (sel + 1, len(res)), T.F_SMALL, T.DIM2)
        hueco = max(10, ANCHO - nombre.size(cr)[0] - cuenta.size(cr)[0])

        return R.Stack([
            cab,
            R.Stack(rejilla, gap=0),
            R.Rule(ANCHO, T.DIM2),
            R.Row([nombre, R.Gap(hueco), cuenta]),
            R.Row().add(R.Text(
                "\u2190\u2192\u2191\u2193 mover \u00b7 \u23ce poner "
                "\u00b7 esc cerrar", T.F_SMALL, T.DIM2)),
        ], gap=10)

    def _key_wall(self, ev):
        if self._atajo_propio(ev, "wallpaper"):
            return True
        st = self.wall
        kv = ev.keyval
        pag = T.WALL_COLS * T.WALL_FILAS
        if kv == Gdk.KEY_Escape:
            self._close_panel()
            self.refresh()
            return True
        if kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._wall_sel()
            return True
        if kv == Gdk.KEY_Right:
            st["sel"] += 1
        elif kv == Gdk.KEY_Left:
            st["sel"] -= 1
        elif kv == Gdk.KEY_Down:
            st["sel"] = (st["sel"] + T.WALL_COLS
                         if st["sel"] + T.WALL_COLS < len(st["res"])
                         else len(st["res"]) - 1)
        elif kv == Gdk.KEY_Up:
            if st["sel"] >= T.WALL_COLS:
                st["sel"] -= T.WALL_COLS
        elif kv in (Gdk.KEY_Page_Down, Gdk.KEY_Next):
            st["sel"] += pag
        elif kv in (Gdk.KEY_Page_Up, Gdk.KEY_Prior):
            st["sel"] -= pag
        elif kv == Gdk.KEY_Home:
            st["sel"] = 0
        elif kv == Gdk.KEY_End:
            st["sel"] = len(st["res"]) - 1
        elif kv == Gdk.KEY_BackSpace:
            st["q"] = st["q"][:-1]
            self._wall_filtra()
        else:
            ch = Gdk.keyval_to_unicode(kv)
            if ch < 32:
                return True
            st["q"] += chr(ch)
            self._wall_filtra()
        st["sel"] = max(0, min(st["sel"], len(st["res"]) - 1))
        self._wall_vista()
        self._wall_pide()
        self.refresh()
        return True

    def _wall_filtra(self):
        """Filtra por nombre, sin tildes ni mayusculas."""
        st = self.wall
        q = sources.sin_tildes(st["q"].lower())
        st["res"] = [r for r in st["todos"]
                     if q in sources.sin_tildes(self._wall_nombre(r).lower())]
        st["sel"] = st["top"] = 0

    def _wall_sel(self):
        st = self.wall
        if not st or not st["res"]:
            return
        ruta = st["res"][min(st["sel"], len(st["res"]) - 1)]
        self._close_panel()
        self.refresh()
        # El aviso de que ya esta puesto lo manda el propio script, y
        # llega aqui como cualquier otra notificacion.
        sources.wallpaper_aplica(ruta)

    # ------------------------------------------ historial del portapapeles

    def _start_port(self):
        # La ventana de destino, ANTES de capturar el teclado: es donde
        # va a caer lo que elijas, igual que en el selector de emoji.
        self.emo_destino = sources.ventana_enfocada()
        self.port = {"q": "", "sel": 0, "res": self.portapapeles.lista()}
        self.activities["panel"] = Activity(
            "panel", 50, None, {"which": "portapapeles"}, "panel")

        def fallo():
            self.port = None
            self.activities.pop("panel", None)
            self.on_event({"kind": "notify", "app": "Portapapeles",
                           "body": "No se pudo capturar el teclado"})
            self.refresh()

        self._grab_retry(Gdk.SeatCapabilities.KEYBOARD
                         | Gdk.SeatCapabilities.ALL_POINTING, fallo)
        self._blink_on()
        self.refresh()

    def build_port(self, cr):
        st = self.port or {"q": "", "sel": 0, "res": []}
        res = st["res"]
        ANCHO = 620

        cab = R.Row().add(
            self._ico("clip", 28, T.DIM, T.G_CLIP),
            R.Gap(T.GAP_ITEM),
            R.Field(ANCHO - 28 - T.GAP_ITEM, st["q"], T.F_SUB, T.FG,
                    caret=self.caret_on, secret=False))
        filas = [cab]

        if not res:
            # Dos vacios distintos, y la diferencia importa: uno se
            # arregla copiando algo y el otro borrando lo que buscas.
            filas.append(R.Row().add(
                R.Gap(T.GAP_ITEM),
                R.Text("Nada copiado todav\u00eda" if not st["q"]
                       else "Nada que case con eso", T.F_SUB, T.DIM2)))
            return R.Stack(filas, gap=T.GAP_ROW)

        sel = min(st["sel"], len(res) - 1)
        filas.append(self._port_hero(cr, res[sel], ANCHO))
        filas.append(R.Rule(ANCHO, T.DIM2))

        for i, txt in enumerate(res[:T.PP_FILAS]):
            filas.append(self._port_fila(cr, i, txt, i == sel, ANCHO))

        filas.append(R.Row().add(R.Text(
            "\u2191\u2193 mover \u00b7 1-9 pegar \u00b7 ^P fijar \u00b7 "
            "\u2326 olvidar \u00b7 \u23ce pegar", T.F_SMALL, T.DIM2)))
        return R.Stack(filas, gap=10)

    @staticmethod
    def _port_fuente(tipo, grande=False):
        """Monoespaciada para lo que es codigo, proporcional para prosa."""
        if tipo in T.PP_MONO:
            fam, peso, px = T.F_MONO
            return (fam, peso, px + 3) if grande else T.F_MONO
        return T.F_BODY if grande else T.F_SMALL

    def _port_hero(self, cr, txt, ancho):
        """Lo seleccionado, entero y sin aplastar en una linea.

        Es la diferencia entre ver 58 caracteres y ver lo que vas a
        pegar: con dos rutas largas que empiezan igual, la lista sola no
        te deja distinguirlas.
        """
        tipo = sources.clip_tipo(txt)
        fuente = self._port_fuente(tipo, grande=True)
        ancho_car = 46 if tipo in T.PP_MONO else 52
        lineas = []
        for cruda in txt.splitlines() or [""]:
            lineas.extend(textwrap.wrap(cruda, ancho_car) or [""])
            if len(lineas) > T.PP_LINEAS:
                break
        if len(lineas) > T.PP_LINEAS:
            lineas = lineas[:T.PP_LINEAS]
            lineas[-1] = lineas[-1].rstrip() + "\u2026"

        cuerpo = R.Stack([R.Row().add(R.Text(l, fuente, T.FG))
                          for l in lineas], gap=5)
        # Un color se ensena, no se lee: el #0A84FF de al lado no dice
        # nada y la muestra si.
        rgb = sources.clip_color(txt) if tipo == "color" else None
        if rgb is not None:
            cuerpo = R.Row([R.Swatch(34, rgb), R.Gap(16), cuerpo])

        _g, etiqueta = T.PP_TIPOS.get(tipo, T.PP_TIPOS["texto"])
        n_lineas = len(txt.splitlines())
        datos = [etiqueta]
        if n_lineas > 1:
            datos.append("%d l\u00edneas" % n_lineas)
        datos.append("%d caracteres" % len(txt))
        edad = sources.clip_edad(self.portapapeles.edad(txt))
        if edad:
            datos.append(edad)
        if txt in self.portapapeles.fijados:
            datos.append("fijado")
        return R.Stack([
            cuerpo,
            R.Row().add(R.Text(" \u00b7 ".join(datos), T.F_SMALL, T.DIM)),
        ], gap=10)

    def _port_fila(self, cr, i, txt, activa, ancho):
        tipo = sources.clip_tipo(txt)
        glifo, etiqueta = T.PP_TIPOS.get(tipo, T.PP_TIPOS["texto"])
        col = T.FG if activa else T.DIM

        # El numero no es adorno: es el atajo. Pulsar 3 pega el tercero
        # sin tener que bajar con las flechas.
        # La chincheta NO ocupa el sitio del numero: el numero es el
        # atajo para pegar, y quitandoselo a la primera fila la lista
        # empezaba en 2 y no habia forma de saber que tecla pegaba esa.
        # Va junto a la etiqueta, que es donde se leen las propiedades
        # de la fila.
        fijo = txt in self.portapapeles.fijados
        num = R.Text("%d" % (i + 1), T.F_SMALL,
                     T.ACCENT if activa else T.DIM2)
        rgb = sources.clip_color(txt) if tipo == "color" else None
        cabeza = (R.Swatch(18, rgb) if rgb is not None
                  else self._ico(glifo, 20, T.DIM2 if not activa else T.DIM))

        una = " ".join(txt.split())
        cuerpo = R.Text(self._clip(una, 44), self._port_fuente(tipo), col)
        etq = R.Row([self._ico(T.G_PIN, 16, T.ACCENT), R.Gap(8),
                     R.Text(etiqueta, T.F_SMALL, T.DIM)]) if fijo \
            else R.Text(etiqueta, T.F_SMALL, T.DIM2)
        hueco = max(10, ancho - 2 * 12 - 20 - 3 * T.GAP_ITEM
                    - num.size(cr)[0] - cabeza.size(cr)[0]
                    - cuerpo.size(cr)[0] - etq.size(cr)[0])
        fila = R.Row([num, R.Gap(T.GAP_ITEM), cabeza, R.Gap(T.GAP_ITEM),
                      cuerpo, R.Gap(hueco), etq])
        return R.Box(fila, bg=T.SURF_1 if activa else None,
                     w=ancho, padx=12, pady=7, tag="pp:%d" % i)

    def _key_port(self, ev):
        if self._atajo_propio(ev, "portapapeles"):
            return True
        st = self.port
        kv = ev.keyval
        if kv == Gdk.KEY_Escape:
            self._close_panel()
            self.refresh()
            return True
        if kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._port_sel()
            return True
        if kv in (Gdk.KEY_Delete, Gdk.KEY_KP_Delete):
            # Olvidar sin cerrar el panel: un historial del que no se
            # puede sacar nada acaba lleno de cosas que no quieres ver.
            if st["res"]:
                self.portapapeles.borrar(
                    st["res"][min(st["sel"], len(st["res"]) - 1)])
                st["res"] = self._port_res(st["q"])
                st["sel"] = min(st["sel"], max(0, len(st["res"]) - 1))
            self.refresh()
            return True
        if kv in (Gdk.KEY_p, Gdk.KEY_P) and (ev.state
                                             & Gdk.ModifierType.CONTROL_MASK):
            # Ctrl+P y no "p" a secas: las letras van al filtro. Fijar
            # no cierra el panel, que lo normal es fijar y seguir
            # mirando.
            if st["res"]:
                elegido = st["res"][min(st["sel"], len(st["res"]) - 1)]
                self.portapapeles.fijar(elegido)
                st["res"] = self._port_res(st["q"])
                if elegido in st["res"]:
                    st["sel"] = st["res"].index(elegido)
            self.refresh()
            return True
        if Gdk.KEY_1 <= kv <= Gdk.KEY_9 and not st["q"]:
            # Los numeros pegan directo, pero SOLO sin busqueda: si no,
            # escribir "3 cosas" en el filtro pegaria la tercera en vez
            # de escribirse.
            i = kv - Gdk.KEY_1
            if i < len(st["res"]):
                st["sel"] = i
                self._port_sel()
            return True
        if kv in (Gdk.KEY_Down, Gdk.KEY_Tab):
            st["sel"] = min(len(st["res"]) - 1, st["sel"] + 1)
        elif kv in (Gdk.KEY_Up, Gdk.KEY_ISO_Left_Tab):
            st["sel"] = max(0, st["sel"] - 1)
        elif kv == Gdk.KEY_BackSpace:
            st["q"] = st["q"][:-1]
            st["res"] = self._port_res(st["q"])
            st["sel"] = 0
        else:
            ch = Gdk.keyval_to_unicode(kv)
            if ch < 32:
                return True
            st["q"] += chr(ch)
            st["res"] = self._port_res(st["q"])
            st["sel"] = 0
        self.refresh()
        return True

    def _port_res(self, q):
        if not q.strip():
            return self.portapapeles.lista()
        return self.portapapeles.busca(q, T.PP_FILAS)

    def _port_sel(self):
        st = self.port
        if not st or not st["res"]:
            return
        txt = st["res"][min(st["sel"], len(st["res"]) - 1)]
        destino = self.emo_destino
        self._close_panel()
        self.refresh()

        # Igual que al insertar un emoji: la captura del teclado tiene
        # que estar soltada DE VERDAD antes de mandar el Ctrl+V, o se lo
        # come la propia isla. sync espera a que X lo haya hecho.
        gd = self.get_display()
        if gd is not None:
            gd.sync()

        def trabajo():
            como = sources.pegar(txt, destino)
            GLib.idle_add(self._tras_port, txt, como)
        threading.Thread(target=trabajo, daemon=True).start()

    def _tras_port(self, txt, como):
        if como == "escrito":
            return False
        self.on_event({"kind": "notify", "app": "Portapapeles",
                       "body": self._clip(" ".join(txt.split()), 60)
                               if como == "portapapeles"
                               else "No se pudo pegar"})
        return False

    def open_panel(self, which, tab=None):
        if which == "hack" and not hacking.maquina()[1]:
            which = "hack-sel"        # sin maquina, derecho al buscador
        if self.resp is not None:
            # Abrir un panel con una respuesta a medias: lo escrito se
            # cancela ANTES de que el panel pida el teclado, o el
            # soltado de esta captura se llevaria por delante la suya.
            self._resp_cierra(enviar=False)
        act = self.activities.get("panel")
        if act is not None and act.data.get("which") == which and (
                which != "app" or self.pan.clave == "panel:app:%s"
                % self.app_menu):
            if tab is not None and tab != act.data.get("tab"):
                # Ya esta abierto, pero en otra pestana: lo que se ha
                # pedido es verla, no cerrar el panel.
                self._reloj_ir(tab)
                return
            self._close_panel()                    # el mismo icono cierra
        elif which == "launcher":
            self._start_launcher()                 # necesita teclado
        elif which == "emoji":
            self._start_emoji()                    # tambien
        elif which == "wallpaper":
            self._start_wall()                     # y este
        elif which == "portapapeles":
            self._start_port()                     # y este
        elif which == "hack-sel":
            self._start_hks()
        else:
            # volumen y energia caben en una fila: pildora alta en vez
            # de panel, que reserva padding vertical de tarjeta.
            mode = "pillx" if which in ("volume", "battery") else "panel"
            datos = {"which": which}
            if which == "calendar":
                self.cal_off = 0        # se abre siempre en el mes actual
                # Sin pestana pedida, la ultima que se uso: si estabas
                # midiendo algo, volver a la hora y tener que buscar otra
                # vez el cronometro seria el camino largo.
                self.reloj_tab = tab or self.reloj_tab
                datos["tab"] = self.reloj_tab
            self.activities["panel"] = Activity(
                "panel", 50, 25.0 if which == "hack" else 8.0,
                datos, mode)
            self._grab(Gdk.SeatCapabilities.ALL_POINTING)
            if which == "volume":
                # Relectura puntual: el sondeo periodico es lento (15 s)
                # a proposito, pero al abrir el panel el dato tiene que
                # estar al dia.
                self.sys.refresh(volumen=True)
                # Y la barra sale de ahi, no del ultimo aviso que hubo.
                self.sp_nivel.snap(0.0 if self.sys.muted
                                   else self.sys.volume / 100.0)
                self._nivel_de = "volume"
            if which == "hack":
                n, m = hacking.maquina()
                self._hack_avatares([n] if m else [])
                if m and hacking.con_clave():
                    self._spawn(hacking.orden("_refresca"))
            if which == "wifi":
                self.wifi_nets = None
                controls.wifi_scan(self._on_wifi)
        self.refresh()

    def _on_wifi(self, nets):
        self.wifi_nets = nets
        self.known = controls.known_networks()
        self._touch_panel()
        self.refresh()
        return False

    # --------------------------------------------- captura de dispositivos

    def _grab(self, caps):
        """Captura puntero y/o teclado para el seat.

        Con el puntero capturado los clics de FUERA de la isla llegan
        aqui en vez de irse a la ventana de debajo: es lo que permite
        cerrar un panel pulsando en cualquier sitio, como un menu
        normal. La ventana es un DOCK sin foco, asi que sin captura no
        hay otra forma de enterarse.
        """
        self._ungrab()
        try:
            seat = self.get_display().get_default_seat()
            st = seat.grab(self._win_grab.get_window(), caps, False,
                           None, None, None, None)
            self._grab_status = st
            self._seat = seat if st == Gdk.GrabStatus.SUCCESS else None
        except Exception:
            self._grab_status = None
            self._seat = None
        if self._seat is not None:
            self._arm_guard()
        return self._seat is not None

    def _grab_retry(self, caps, on_fail, intentos=20):
        """Insiste con la captura hasta que X la conceda.

        Al disparar el atajo desde sxhkd, X mantiene una captura activa
        de teclado para esa combinacion HASTA QUE SE SUELTAN LAS TECLAS,
        asi que el primer intento se rechaza con AlreadyGrabbed. Por eso
        abrir el panel con dock-send funcionaba y con super+d no.
        Reintentar cada 25 ms durante medio segundo cubre de sobra lo que
        tarda cualquiera en levantar los dedos.
        """
        if self._grab(caps):
            return True
        if intentos <= 0:
            on_fail()
            return False

        def otra_vez():
            self._grab_retry(caps, on_fail, intentos - 1)
            return False

        GLib.timeout_add(25, otra_vez)
        return False

    def _arm_guard(self):
        """Perro guardian de la captura, por INACTIVIDAD.

        Si algo dejase el proceso colgado con el teclado o el puntero
        capturados, quedarian inservibles; a los 20 s se sueltan pase lo
        que pase. Pero el plazo se reinicia con cada tecla o clic: con un
        temporizador fijo desde el inicio, el lanzador se cerraria solo a
        mitad de una busqueda que durase mas de 20 s.
        """
        g = getattr(self, "_grab_guard", None)
        if g:
            GLib.source_remove(g)
        self._grab_guard = GLib.timeout_add_seconds(20, self._grab_timeout)

    def _ungrab(self):
        if getattr(self, "_seat", None) is not None:
            try:
                self._seat.ungrab()
            except Exception:
                pass
            self._seat = None
        g = getattr(self, "_grab_guard", None)
        if g:
            GLib.source_remove(g)
            self._grab_guard = None

    def _grab_timeout(self):
        self._grab_guard = None
        self._close_panel()
        self.refresh()
        return False

    def _close_panel(self):
        """Unica salida de un panel: suelta la captura, para el cursor
        del campo y descarta la actividad."""
        self.pw = None
        self.launch = None
        self.emo = None
        self.port = None
        self.wall = None
        self.hks = None
        self._blink_off()
        self._ungrab()
        self.activities.pop("panel", None)

    # ------------------------------------------------- campo de contrasena

    def _start_pw(self, ssid):
        self.pw = {"ssid": ssid, "text": "", "error": False,
                   "ver": False, "estado": ""}
        self.activities["panel"] = Activity(
            "panel", 50, None, {"which": "wifi-pw"}, "panel")

        # Teclado Y puntero a la vez, en UNA sola llamada: pedirlos por
        # separado haria que la segunda captura soltase la primera.
        def fallo():
            # Sin teclado no hay forma de escribir: mejor decirlo que
            # dejar un campo muerto en el que el usuario teclea en vano.
            self.pw = None
            self.activities.pop("panel", None)
            self.on_event({"kind": "notify", "app": "Wi-Fi",
                           "body": "No se pudo capturar el teclado"})
            self.refresh()

        self._grab_retry(Gdk.SeatCapabilities.KEYBOARD
                         | Gdk.SeatCapabilities.ALL_POINTING, fallo)
        self._blink_on()
        self.refresh()

    def _noti_accion(self, clave):
        """Un boton de la notificacion, o la tarjeta entera.

        Tras pulsar se cierra, que es lo que dice el spec y lo que
        espera la aplicacion: si no, Chrome se queda creyendo que el
        aviso sigue en pantalla. Salvo que la propia notificacion se
        declare "residente", que es como una aplicacion dice "este boton
        no termina la historia".
        """
        act = self.activities.get("notify")
        d = act.data if act is not None else {}
        nid = d.get("id")
        if self.notis is not None and nid:
            self.notis.invoca(nid, clave)
            if not d.get("residente"):
                self.notis.cierra(nid, 2)
        if not d.get("residente"):
            self.activities.pop("notify", None)
        self.refresh()

    def _resp_abre(self, d):
        """Responder sin salir del notch.

        Mientras escribes, la tarjeta deja de caducar: una notificacion
        que se va sola a los cinco segundos con media frase escrita
        seria la peor forma posible de perder un mensaje.
        """
        self.resp = {"id": d.get("id"), "texto": ""}
        act = self.activities.get("notify")
        if act is not None:
            act.expires = None
        self._win_grab = self.top
        self._grab(Gdk.SeatCapabilities.ALL)
        self._win_grab = self
        self._blink_on()
        self.refresh()

    def _resp_cierra(self, enviar=False):
        r, self.resp = self.resp, None
        self._blink_off()
        self._ungrab()
        texto = (r or {}).get("texto", "").strip()
        if enviar and texto and self.notis is not None and r.get("id"):
            # La respuesta ANTES del cierre: hay aplicaciones que al
            # recibir el cierre dan la notificacion por descartada y
            # tiran lo que venga despues.
            self.notis.responde(r["id"], texto)
            self.notis.cierra(r["id"], 2)
        if enviar:
            self.activities.pop("notify", None)
        else:
            # Al cancelar, la tarjeta se queda pero vuelve a caducar:
            # estaba congelada solo mientras escribias.
            act = self.activities.get("notify")
            if act is not None:
                act.expires = time.monotonic() + 4.0
        self.refresh()

    def _key_resp(self, ev):
        if self._seat is not None:
            self._arm_guard()
        kv = ev.keyval
        if kv == Gdk.KEY_Escape:
            self._resp_cierra(enviar=False)
        elif kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._resp_cierra(enviar=True)
        elif kv == Gdk.KEY_BackSpace:
            self.resp["texto"] = self.resp["texto"][:-1]
            self.refresh()
        else:
            ch = Gdk.keyval_to_unicode(kv)
            if ch >= 32:
                self.resp["texto"] += chr(ch)
                self.refresh()
        return True

    def _blink_on(self):
        """Arranca el parpadeo del cursor, cancelando el anterior.

        Cancelar primero no es limpieza: abrir un panel con otro ya
        abierto dejaba vivo el temporizador viejo, y con dos el cursor
        parpadeaba al doble. Ademas _blink_id es una sola casilla, asi
        que el segundo pisaba al primero y el primero, al quitarse solo
        mas tarde, borraba la casilla del segundo. De ahi los avisos de
        GLib al cerrar un panel.
        """
        self._blink_off()
        self.caret_on = True
        self._blink_id = GLib.timeout_add(530, self._blink)

    def _blink_off(self):
        if self._blink_id is not None:
            GLib.source_remove(self._blink_id)
            self._blink_id = None

    def _blink(self):
        """Parpadeo del cursor de los campos de texto.

        La lista de paneles con campo tiene que estar COMPLETA: se
        quedo en el lanzador y el wifi, asi que en el selector de emoji
        y en el portapapeles el cursor se congelaba al primer parpadeo,
        porque el temporizador se quitaba solo al devolver False.
        """
        self.caret_on = not self.caret_on
        # El campo se construye con el cursor puesto o no: hay que
        # rehacerlo, pero solo la pieza donde se escribe.
        if self.resp is not None:
            self._refresca_pieza(self.avi, self.current(),
                                 self._measure_ctx())
        elif "panel" in self.activities:
            self._refresca_pieza(self.pan, self.activities["panel"],
                                 self._measure_ctx())
        self.ensure_tick()
        vivo = any(x is not None for x in (self.pw, self.launch, self.emo,
                                           self.port, self.resp, self.wall,
                                           self.hks))
        if not vivo:
            self._blink_id = None      # se quita solo: la casilla tambien
        return vivo

    def on_key(self, widget, ev):
        if self._seat is not None:
            self._arm_guard()
        if self.resp is not None:
            return self._key_resp(ev)
        if self.launch is not None:
            return self._key_launcher(ev)
        if self.emo is not None:
            return self._key_emoji(ev)
        if self.wall is not None:
            return self._key_wall(ev)
        if self.hks is not None:
            return self._key_hks(ev)
        if self.port is not None:
            return self._key_port(ev)
        if self.pw is None:
            return False
        kv = ev.keyval
        if self.pw.get("estado") == "conectando":
            # Mientras conecta solo se admite rendirse: escribir ahi no
            # llevaria a ninguna parte y Intro lanzaria un segundo
            # nmcli contra la misma red.
            if kv == Gdk.KEY_Escape:
                self._close_panel()
                self.refresh()
            return True
        if kv in (Gdk.KEY_Caps_Lock, Gdk.KEY_Shift_Lock):
            # Se repinta para que el aviso aparezca o desaparezca en el
            # acto: es un estado del teclado, no del campo.
            self.refresh()
            return True
        if kv in (Gdk.KEY_h, Gdk.KEY_H) and (ev.state
                                             & Gdk.ModifierType.CONTROL_MASK):
            self.pw["ver"] = not self.pw.get("ver")
            self.refresh()
            return True
        if kv == Gdk.KEY_Escape:
            self._close_panel()
            self.refresh()
        elif kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            ssid, text = self.pw["ssid"], self.pw["text"]
            if text:
                # El panel NO se cierra: se queda enseñando que esta
                # conectando. Cerrarlo y avisar al final dejaba varios
                # segundos sin saber si se habia enterado.
                self.pw["estado"] = "conectando"
                self.pw["error"] = False
                self.refresh()
                self.ensure_tick()
                controls.wifi_connect_pw(ssid, text, self._after_wifi)
        elif kv == Gdk.KEY_BackSpace:
            self.pw["text"] = self.pw["text"][:-1]
            self.pw["error"] = False
            self.refresh()
        else:
            ch = Gdk.keyval_to_unicode(kv)
            if ch >= 32:
                self.pw["text"] += chr(ch)
                self.pw["error"] = False
                self.refresh()
        return True

    def _atajo_propio(self, ev, panel):
        """Gestiona una pulsacion con MODIFICADOR mientras hay panel.

        Devuelve True si ya esta tratada. Dos cosas, y las dos hacen
        falta: si es el mismo atajo que lo abrio, se cierra; y en
        cualquier caso no se escribe en el campo, porque con super --o
        con alt, que es el del selector de fondos-- lo que hay es un
        atajo, no texto.
        """
        atajo = C.PANEL_TECLA.get(panel)
        mod, nombre = atajo if isinstance(atajo, tuple) else ("super", atajo)
        mascara = (Gdk.ModifierType.MOD1_MASK if mod == "alt"
                   else Gdk.ModifierType.MOD4_MASK)
        if not (ev.state & mascara):
            return False
        if nombre and ev.keyval == Gdk.keyval_from_name(nombre):
            self._close_panel()
            self.refresh()
        return True

    def _key_launcher(self, ev):
        if self._atajo_propio(ev, "launcher"):
            return True
        st = self.launch
        kv = ev.keyval
        if kv == Gdk.KEY_Escape:
            self._close_panel()
            self.refresh()
            return True
        if kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self._launch_sel()
            return True
        if kv in (Gdk.KEY_Down, Gdk.KEY_Tab):
            st["sel"] = min(len(st["res"]) - 1, st["sel"] + 1)
        elif kv in (Gdk.KEY_Up, Gdk.KEY_ISO_Left_Tab):
            st["sel"] = max(0, st["sel"] - 1)
        elif kv == Gdk.KEY_BackSpace:
            st["q"] = st["q"][:-1]
            st["res"] = self._results(st["q"])
            st["sel"] = 0
        else:
            ch = Gdk.keyval_to_unicode(kv)
            if ch < 32:
                return True
            st["q"] += chr(ch)
            st["res"] = self._results(st["q"])
            # Al cambiar la busqueda la seleccion vuelve arriba: dejarla
            # donde estaba apuntaria a un resultado distinto del que el
            # usuario tenia delante.
            st["sel"] = 0
        self.refresh()
        return True

    def _touch_panel(self, extra=8.0):
        """Cada interaccion aplaza el cierre: si no, el panel se cerraria
        en mitad de un arrastre del volumen."""
        act = self.activities.get("panel")
        if act is not None:
            act.expires = time.monotonic() + extra

    @staticmethod
    def _clip(s, n):
        s = " ".join((s or "").split())
        return s if len(s) <= n else s[:n - 1] + "…"

    # ------------------------------------------------------------ estado

    def current(self):
        """El aviso que toca ensenar arriba. Los paneles no compiten:
        tienen su propio sitio, flotando sobre la barra."""
        now = time.monotonic()
        for k in [k for k, a in self.activities.items() if not a.alive(now)]:
            if k == "panel":
                self._close_panel()
            else:
                del self.activities[k]
        avisos = [a for k, a in self.activities.items()
                  if k != "panel" and k not in Hud.TIPOS
                  and not (k == "music" and self._suena_delante)]
        # Mayor prioridad; a igualdad, la mas reciente.
        return max(avisos, key=lambda a: (a.prio, a.born), default=None)

    def refresh(self, initial=False):
        self._prof["refresh"] += 1
        cr = self._measure_ctx()
        R.begin_frame()
        act = self.current()
        self._refresca_barra(initial)
        self._refresca_pieza(self.avi, act, cr)
        self._refresca_pieza(self.pan, self.activities.get("panel"), cr)
        # Entre volumen, brillo y cargador manda el ultimo que se toco.
        self.hud.pon(max((a for k, a in self.activities.items()
                          if k in Hud.TIPOS), key=lambda a: a.born,
                         default=None))
        if self.pan.abierta:
            self._mostrar()
        elif T.AUTOHIDE and not self.oculto and self._hide_id is None:
            self._programar_ocultado()
        self._schedule_expiry()
        self.update_input_region()
        self.ensure_tick()

    def _refresca_barra(self, initial=False):
        self.reposo = self.build_idle(self._measure_ctx())
        w = self.reposo.ancho(True) + 2 * T.PAD_PILL
        self.sp_bw.snap(w) if initial else self.sp_bw.set(w)
        self._pide.add("barra")

    def _refresca_pieza(self, p, act, cr):
        self._pide.add("pan" if p is self.pan else "avi")
        if act is None:
            if p.abierta and self._hover_en is p:
                self.hover = None
            p.cierra()
            return
        R.begin_frame()
        clave, mode, item = self._clave(act), act.mode, \
            self.build_activity(cr, act)
        w, h = item.size(cr)
        w += 2 * {"card": T.PAD_CARD, "panel": T.PAD_PANEL,
                  "pillx": T.PAD_CARD}.get(mode, T.PAD_PILL)
        h = {"pillx": T.H_PILL_LG, "card": T.H_CARD,
             "panel": max(T.H_COMPACT, h + 2 * T.PANEL_PAD)
             }.get(mode, T.H_COMPACT)
        x = T.AVISO_W / 2.0
        if p is self.pan:
            m = w / 2.0 + 24
            x = max(m, min(self.W - m, self.ancla or self.W / 2.0))
        if p.pon(clave, item, w, h, x, cr) and self._hover_en is p:
            self.hover = None
        luz = self._glow_objetivo(act)
        p.pon_luz(luz, luz is not None and act.kind not in ("panel", "music"))

    def _clave(self, act):
        """Que se esta viendo. Si cambia, el contenido se cruza."""
        d = act.data
        if act.kind == "dictado":
            # Cada nivel de la onda llega como un evento; lo que cruza
            # es el cambio de fase, no cada nivel.
            return "dictado:" + str(d.get("state") or "oyendo")
        if act.kind == "panel":
            k = "panel:%s" % d.get("which")
            if d.get("tab"):
                k += ":" + d["tab"]
            if d.get("which") == "app":
                k += ":" + str(self.app_menu)
            return k
        return act.kind

    def _damage(self):
        """Pide repintarlo todo en el proximo fotograma."""
        self._pide.update(("barra", "pan", "avi"))
        self.reposo.sucia()
        for p in (self.pan, self.avi):
            if p.lam:
                p.lam.sucia()
        self.ensure_tick()

    def _on_tick(self, widget, clock):
        self._prof["tick"] += 1
        now = time.monotonic()
        dt = now - self._last
        self._last = now
        self.anim = (self.anim + dt / 1.4) % 1.0
        pide, self._pide = self._pide, set()
        act, panel = self.current(), self.activities.get("panel")

        # --- lo que cambia el CONTENIDO: tira texturas
        dentro = False
        for c in self._cont.values():
            if c.sp.step(dt):
                dentro = True
            elif c.previo != c.actual:
                # Al terminar, el valor viejo se olvida: mientras se
                # recuerda, las casillas miden lo que el MAS ancho.
                c.previo = c.actual
                dentro = True
        nivel = self.sp_nivel.step(dt)
        rec = self.sp_rec.step(dt)
        pest = self.sp_tab.step(dt)
        if (not rec and self.sp_rec.target == 0.0
                and getattr(self, "_rec_en_fila", False)):
            self._rec_en_fila = False
            self._refresca_barra()
            pide.add("barra")
        if dentro or rec:
            self.reposo.sucia()
            pide.add("barra")
        if (dentro or nivel or pest) and self.pan.lam:
            self.pan.lam.sucia()
            pide.add("pan")
        rapido = dentro or nivel or rec or pest

        if self.hud.paso(dt, nivel):
            rapido = True

        # La onda persigue a los niveles del microfono: sube rapido, para
        # no ir por detras de la voz, y baja despacio, para que se VEA
        # cerrarse.
        dict_ = act is not None and act.kind == "dictado"
        estado = (act.data.get("state") or "oyendo") if dict_ else ""
        if len(self.dict_shown) == len(self.dict_levels):
            k = min(1.0, dt * (6.0 if estado == "transcribiendo" else 18.0))
            for i, (v, o) in enumerate(zip(self.dict_shown,
                                           self.dict_levels)):
                self.dict_shown[i] = v + (o - v) * k
        if estado == "oyendo":
            nivel = rapido = True
        elif estado == "transcribiendo":
            # Los puntos llevan la fase dentro: hay que rehacerlos.
            self._refresca_pieza(self.avi, act, self._measure_ctx())
            rapido = True
        if (dentro or nivel) and self.avi.lam:
            self.avi.lam.sucia()
            pide.add("avi")

        if self.sp_pop.step(dt):
            self._refresca_barra()
            pide.add("barra")
            rapido = True

        # --- lo que solo mueve FORMAS
        if self.bandeja.paso(dt) | self.sp_bw.step(dt) \
                | self.sp_y.step(dt) | self.realce.paso(dt):
            pide.add("barra")
            rapido = True
        if self.pan.paso(dt)[0]:
            pide.add("pan")
            rapido = True
        mueve, late = self.avi.paso(dt)
        if mueve:
            pide.add("avi")
            rapido = True

        # --- lo lento, que a 30 pasos por segundo se ve igual
        lento = False
        if self.sp_cpu.step(dt) | self._suaviza_carga(dt):
            lento = True
            if not self.oculto:
                self.reposo.sucia()
                pide.add("barra")
            if panel is not None and panel.data.get("which") == "sistema" \
                    and self.pan.lam:
                self.pan.lam.sucia()
                pide.add("pan")
        if self.pw is not None and self.pw.get("estado") == "conectando" \
                and self.pan.lam:
            lento = True
            self.pan.lam.sucia()
            pide.add("pan")
        if (panel is not None and panel.data.get("which") == "calendar"
                and panel.data.get("tab") in ("crono", "temp", "pomo")
                and self.tiempos.corriendo(panel.data["tab"])):
            self._tick_tiempos()
            lento = True
            if self.pan.lam:
                self.pan.lam.sucia()
                pide.add("pan")
        if late:
            lento = True
            self._pulso_acum += dt
            if self._pulso_acum >= 1.0 / T.GLOW_PULSO_FPS:
                self._pulso_acum = 0.0
                pide.add("avi")

        if "barra" in pide and self.hover and self._hover_en is None:
            # La barra se ensancha y encoge: el realce va con su zona.
            for z in self.reposo.zonas(self.W, self.geom()[1]):
                if z[0] == self.hover:
                    self.realce.pon((z[1], z[2] - self.sp_y.value) + z[3:])
                    break

        # Lo que hayan pedido los refrescos de este mismo paso.
        pide |= self._pide
        self._pide = set()
        self._pinta(pide)
        self.update_input_region()
        if not (rapido or lento):
            self._tick_id = None
            return False
        quiere = self._periodo_ms() if rapido else T.MS_LENTO
        if quiere != self._tick_ms:
            self._tick_ms = quiere
            self._tick_id = GLib.timeout_add(quiere, self._on_tick,
                                             None, None)
            return False
        return True

    # -------------------------------------------------------- geometria

    def geom(self):
        """x, y, ancho y alto de la barra."""
        izq, der, _c = self.bandeja.fila()
        w = self.sp_bw.value
        return ((self.W - w) / 2.0 - izq, self.H - T.H_DOCK + self.sp_y.value,
                w + izq + der, T.H_DOCK)

    def geom_pan(self):
        p = self.pan
        w, h = p.sp_w.value, p.sp_h.value
        return (p.sp_x.value - w / 2.0,
                self.H - T.H_DOCK - T.FLOTA_SEP - h
                + T.FLOTA_SUBE * (1.0 - p.sp_vis.value), w, h)

    def geom_avi(self):
        p = self.avi
        w, h = p.sp_w.value, p.sp_h.value
        return (T.AVISO_W - w) / 2.0, min(0.0, (h + 6) * (p.sp_vis.value - 1)
                                          ), w, h

    # ---------------------------------------------------------- pintado

    def _pinta(self, que):
        """Repinta ya cada pieza que lo pida, y solo su zona.

        begin_draw_frame y no queue_draw: encolado, GTK3 lo sirve a 60
        aunque el monitor vaya a 120.
        """
        t0 = time.monotonic()
        if "barra" in que:
            x, y, w, h = self.geom()
            # Por arriba asoman la lupa, el bote y el nombre.
            sube = 8 + (T.DK_NOMBRE_SEP + T.DK_NOMBRE_H
                        if self.bandeja.asoma else 0)
            self._zona(self, "barra", (x - T.FILLET - 4, y - sube,
                                       x + w + T.FILLET + 4, self.H),
                       self._dibuja)
        if "pan" in que:
            z = None
            if self.pan.visible:
                x, y, w, h = self.geom_pan()
                z = (x - 3, y - 3, x + w + 3, y + h + 3)
            self._zona(self, "pan", z, self._dibuja)
        if "avi" in que:
            z = None
            if self.avi.visible:
                x, y, w, h = self.geom_avi()
                z = (x - T.FILLET - 4, 0, x + w + T.FILLET + 4, y + h + 3)
            self._zona(self.top, "avi", z, self._dibuja_avi)
        if que:
            ms = (time.monotonic() - t0) * 1000.0
            self._prof["draw"] += 1
            self._prof["ms"] += ms
            self._prof["max"] = max(self._prof["max"], ms)

    def _zona(self, win, cual, z, dibuja):
        # Union con lo del fotograma ANTERIOR: al encoger, lo que se
        # pinto antes se quedaria ahi sin que nadie lo borrase.
        antes, self._antes[cual] = self._antes.get(cual), z
        zs = [q for q in (z, antes) if q]
        gw = win.get_window()
        if gw is None or not zs:
            return
        x0 = max(0, int(min(q[0] for q in zs)))
        y0 = max(0, int(min(q[1] for q in zs)))
        x1 = min(gw.get_width(), int(max(q[2] for q in zs)) + 1)
        y1 = min(gw.get_height(), int(max(q[3] for q in zs)) + 1)
        if x1 <= x0 or y1 <= y0:
            return
        r = cairo.RectangleInt(x0, y0, x1 - x0, y1 - y0)
        ctx = gw.begin_draw_frame(cairo.Region(r))
        try:
            cr = ctx.get_cairo_context()
            cr.rectangle(r.x, r.y, r.width, r.height)
            cr.clip()
            dibuja(cr)
        finally:
            gw.end_draw_frame(ctx)

    @staticmethod
    def _limpia(cr):
        cr.set_operator(cairo.OPERATOR_SOURCE)
        cr.set_source_rgba(0, 0, 0, 0)
        cr.paint()
        cr.set_operator(cairo.OPERATOR_OVER)

    def on_draw(self, widget, cr):
        self._dibuja(cr)
        return False

    def _dibuja(self, cr):
        """La ventana de abajo: barra y panel."""
        self._limpia(cr)
        x, y, w, h = self.geom()
        # El notch, volteado: recto contra el borde de abajo.
        cr.save()
        cr.translate(0, self.H)
        cr.scale(1, -1)
        R.notch(cr, x, self.H - (y + h), w, h, T.NOTCH_R, T.FILLET)
        cr.restore()
        cr.set_source_rgb(*T.ISLAND)
        cr.fill()
        self.realce.debajo(cr, self.sp_y.value, (x, y, w, h))
        self.realce.encima(cr, self.sp_y.value, (x, y, w, h),
                           lambda c: self.reposo.pinta(c, self.W, y),
                           lambda c: self.reposo.pinta_viva(c, self.W, y))
        _i, _d, x0, base = self.reposo.sitios(self.W, y)
        self.bandeja.pinta_nombre(cr, x0, base)

        p = self.pan
        if p.visible and p.alfa() > 0.004:
            a = p.alfa()
            x, y, w, h = self.geom_pan()
            cr.save()
            R.capsule(cr, x, y, w, h, T.FLOTA_R)
            cr.set_source_rgba(*T.ISLAND, a)
            cr.fill_preserve()
            cr.clip()
            p.pinta_dentro(cr, x, y, w, h, a)
            cr.restore()
            R.capsule(cr, x + 0.5, y + 0.5, w - 1, h - 1, T.FLOTA_R)
            cr.set_source_rgba(1, 1, 1, T.FLOTA_BORDE * a)
            cr.set_line_width(1.5)
            cr.stroke()

    def _dibuja_avi(self, cr):
        self._limpia(cr)
        p = self.avi
        if p.visible:
            x, y, w, h = self.geom_avi()
            R.notch(cr, x, y, w, h, min(h / 2.0, T.NOTCH_R), T.FILLET)
            cr.set_source_rgb(*T.ISLAND)
            cr.fill_preserve()
            cr.clip()
            p.pinta_dentro(cr, x, y, w, h, 1.0)
            cr.reset_clip()

    # --------------------------------------------------- auto-ocultado

    def _mostrar(self):
        if self._hide_id:
            GLib.source_remove(self._hide_id)
            self._hide_id = None
        if not self.oculto:
            return
        self._al_frente()
        self.oculto = False
        self.sp_y.set(0.0)
        self.reposo.sucia()
        self.ensure_tick()
        if self.tiempos.activos():
            # Mientras estuvo replegado las cuentas no se refrescaron:
            # al dia AHORA, o daria un salto a la vista.
            self._ult_t.clear()
            self._tick_tiempos()

    def _raton_encima(self):
        """Si el puntero esta de verdad sobre la barra, preguntado a X.

        Con un panel abierto el raton esta capturado: si sale durante la
        captura el aviso no llega, y la barra se quedaba fuera creyendo
        que la estabas mirando.
        """
        gw = self.get_window()
        if gw is None:
            return False
        pun = self.get_display().get_default_seat().get_pointer()
        _w, px, py, _m = gw.get_device_position(pun)
        x, y, w, _h = self.geom()
        return (x <= px <= x + w and y <= py <= self.H) \
            or self.H - T.HOT <= py <= self.H

    def _quiza_ocultar(self):
        self._hide_id = None
        if self._dentro and not self._raton_encima():
            self._dentro = False
            self._lupa(None)
            self._set_hover(None, None)
        if (not T.AUTOHIDE or self.oculto or self._dentro
                or "panel" in self.activities):
            return False
        if self.bandeja.arrancando:
            # Se queda a la vista mientras algo esta abriendose.
            self._programar_ocultado()
            return False
        self.oculto = True
        self.sp_y.set(T.H_DOCK - T.PEEK)
        self.ensure_tick()
        return False

    def _programar_ocultado(self, ms=None):
        if not T.AUTOHIDE:
            return
        if self._hide_id:
            GLib.source_remove(self._hide_id)
        self._hide_id = GLib.timeout_add(
            T.HIDE_MS if ms is None else ms, self._quiza_ocultar)

    # ------------------------------------------------------------ zonas

    def update_input_region(self):
        """Solo lo que se ve recibe clics; el resto deja pasar el raton.
        Con los DESTINOS de los muelles, no con sus valores: asi son dos
        viajes al servidor X por gesto y no uno por fotograma."""
        gw = self.get_window()
        if gw is None:
            return
        w = max(self.sp_bw.value, self.sp_bw.target) \
            if not self.sp_bw.settled else self.sp_bw.target
        # Con la lupa puesta, sitio para lo que ensancha.
        w = int(w) + (160 if self.bandeja.sobre else 0)
        alto = T.PEEK if self.oculto else T.H_DOCK
        rs = [(int((self.W - w) / 2), self.H - alto, w, alto),
              (0, self.H - T.HOT, self.W, T.HOT)]
        p = self.pan
        if p.abierta:
            pw, ph = p.sp_w.target, p.sp_h.target
            rs.append((int(p.sp_x.target - pw / 2),
                       int(self.H - T.H_DOCK - T.FLOTA_SEP - ph),
                       int(pw), int(ph)))
        if rs != self._last_input_rect:
            self._last_input_rect = rs
            reg = cairo.Region([cairo.RectangleInt(*r) for r in rs])
            gw.input_shape_combine_region(reg, 0, 0)

        gw = self.top.get_window()
        p, rs = self.avi, []
        if p.abierta:
            aw, ah = int(p.sp_w.target), int(p.sp_h.target)
            rs = [((T.AVISO_W - aw) // 2, 0, aw, ah)]
        if gw is not None and rs != self._last_input_avi:
            self._last_input_avi = rs
            reg = cairo.Region([cairo.RectangleInt(*r) for r in rs]) \
                if rs else cairo.Region()
            gw.input_shape_combine_region(reg, 0, 0)

    def _hit(self, widget, x, y):
        """(etiqueta, rectangulo, de quien): la zona mas ESPECIFICA bajo
        el puntero. Una fila y lo de dentro casan las dos; gana la
        pequena."""
        grupos = []
        if widget is self.top:
            if self.avi.abierta:
                g = self.geom_avi()
                grupos.append((self.avi,
                               self.avi.lam.zonas_en(*self.avi.origen(*g))))
        else:
            if self.pan.abierta:
                g = self.geom_pan()
                grupos.append((self.pan,
                               self.pan.lam.zonas_en(*self.pan.origen(*g))))
            yb = self.geom()[1]
            grupos.append((None, self.reposo.zonas(self.W, yb)))
        for quien, zonas in grupos:
            ys = [y]
            if quien is None and y >= yb:
                # Con el raton tirado contra el borde de la pantalla
                # tambien se acierta: primero lo que haya de verdad
                # debajo, luego el pie de la barra y luego su eje.
                pie = yb + T.DK_SUP + T.DK_ICONO
                ys += [min(y, pie - T.WS_LADO / 2.0),
                       pie - T.DK_ICONO / 2.0]
            mejor = None
            for y in ys:
                for tag, hx, hy, hw, hh, r in zonas:
                    if hx <= x <= hx + hw and hy <= y <= hy + hh and (
                            mejor is None or hw * hh < mejor[0]):
                        mejor = (hw * hh, tag, (hx, hy, hw, hh, r))
                if mejor:
                    break
            if mejor:
                return mejor[1], mejor[2], quien
        return None, None, None

    def _set_cursor(self, pointer):
        if pointer == self._cursor_ptr:
            return
        name = "pointer" if pointer else "default"
        for w in (self, self.top):
            if w.get_window() is not None:
                w.get_window().set_cursor(
                    Gdk.Cursor.new_from_name(self.get_display(), name))
        self._cursor_ptr = pointer

    def on_motion(self, widget, ev):
        tag, rect, quien = self._hit(widget, ev.x, ev.y)
        if self._drag == "vol-slider" and (
                ev.state & Gdk.ModifierType.BUTTON1_MASK):
            x, y, w, h = self.geom_pan()
            for t, hx, hy, hw, hh, _r in self.pan.lam.zonas_en(
                    *self.pan.origen(x, y, w, h)):
                if t == "vol-slider":
                    self._slide(ev.x, (hx, hy, hw, hh))
                    break
            self._touch_panel()
            return False
        if self._interactive(tag):
            self._set_hover(tag, rect, quien)
            self._set_cursor(True)
        else:
            self._set_hover(None, None)
            # Los iconos no llevan realce: su respuesta es la lupa.
            self._set_cursor(tag == "vol-slider"
                             or (tag or "").startswith("ap:"))
        if widget is self:
            x, y, w, _h = self.geom()
            self._lupa(ev.x if x <= ev.x <= x + w and ev.y >= y else None)
        return False

    def _lupa(self, x):
        """Mueve la lupa al raton. None, o un panel abierto, la apaga."""
        if x is not None and (self.oculto or not self._dentro
                              or self.pan.abierta):
            x = None
        if x is not None:
            x -= self.reposo.sitios(self.W, 0)[2]
        elif self.bandeja.sobre is None:
            return
        self.bandeja.senala(x)
        self.ensure_tick()

    def on_enter(self, widget, ev):
        if widget is self:
            self._dentro = True
            self._mostrar()
        return False

    def on_leave(self, widget, ev):
        if widget is self:
            if ev.mode != Gdk.CrossingMode.NORMAL and self._raton_encima():
                return False     # empezar o soltar una captura no es irse
            self._dentro = False
            self._lupa(None)
            self._programar_ocultado()
        self._set_hover(None, None)
        self._set_cursor(False)
        return False

    def _schedule_expiry(self):
        """Temporizador exacto para el repliegue.

        No basta con mirar la caducidad dentro del bucle de animacion:
        ese bucle se PARA en cuanto los muelles se asientan, asi que una
        actividad ya expandida y quieta no tendria quien la cerrase, y
        el repliegue quedaba colgando del tick de reloj -- hasta 1 s
        tarde. Aqui se programa al milisegundo de su vencimiento.
        """
        if self._exp_id is not None:
            GLib.source_remove(self._exp_id)
            self._exp_id = None
        times = [a.expires for a in self.activities.values()
                 if a.expires is not None]
        if not times:
            return
        delay = max(0.0, min(times) - time.monotonic())
        self._exp_id = GLib.timeout_add(int(delay * 1000) + 16, self._on_expiry)

    def _on_expiry(self):
        self._exp_id = None
        self.refresh()
        return False

    # --------------------------------------------------------- animacion

    def _periodo_ms(self):
        """Milisegundos entre fotogramas, segun el monitor.

        Se calcula una vez. GLib solo acepta milisegundos enteros, asi
        que 120 Hz son 8 y no 8,33: salen ~119 fotogramas por segundo,
        que es un 0,5% de mas y lo tira el compositor. Pedir 9 daria
        111, que si se nota.
        """
        if self._per_ms is None:
            hz = float(T.FPS)
            if hz <= 0:
                try:
                    pant = self.get_display().get_monitor_at_window(
                        self.get_window()) or self.get_display().get_monitor(0)
                    hz = (pant.get_refresh_rate() or 60000) / 1000.0
                except Exception:
                    hz = 60.0
            self._per_ms = max(1, int(round(1000.0 / max(1.0, hz))))
        return self._per_ms

    def ensure_tick(self):
        if self._tick_id is None:
            self._last = time.monotonic()
            self._tick_ms = self._periodo_ms()
            self._tick_id = GLib.timeout_add(self._tick_ms,
                                             self._on_tick, None, None)

    # --------------------------------------------------------- dibujado

    # ------------------------------------------------- auto-ocultado

    def _rodillo(self, nombre, texto):
        """El contador de esa cifra, ya puesto al dia."""
        c = self._cont.get(nombre)
        if c is None:
            c = self._cont[nombre] = Contador(texto)
        elif c.set(texto):
            self.ensure_tick()
        return c

    @staticmethod
    def _pct(cr, cont, fuente, color):
        """El porcentaje en un hueco de ancho FIJO y alineado a la
        derecha.

        "5%" mide 40 px y "100%" 68, asi que la isla se reajustaba en
        CADA paso de volumen: crecia y encogia mientras subes la rueda.
        Reservando siempre lo que mide "100%", el ancho no se mueve.

        Y pegado a la derecha, no centrado: asi el simbolo de porcentaje
        se queda clavado y lo que crece hacia la izquierda son las
        cifras. Se probo con una monoespaciada --que ademas iguala el
        ancho de cada digito- y no pegaba con el resto de la isla, que
        es toda Inter.
        """
        txt = R.Rodillo(cont, fuente, color)
        hueco = (R.Text("100%", fuente, color, feats=R.TNUM).size(cr)[0]
                 - txt.size(cr)[0])
        return R.Row([R.Gap(max(0, hueco)), txt])

    def _mayusculas(self):
        """Si Bloq Mayus esta puesto AHORA. Se pregunta a GDK en vez de
        recordarlo: la tecla puede pulsarse con el panel abierto o venir
        puesta de antes."""
        try:
            km = Gdk.Keymap.get_for_display(self.get_display())
            return bool(km.get_caps_lock_state())
        except Exception:
            return False

    def on_click(self, widget, ev):
        if ev.type != Gdk.EventType.BUTTON_PRESS:
            return True          # el doble clic llega ADEMAS de los dos
        tag, rect, quien = self._hit(widget, ev.x, ev.y)
        if quien is not None and not quien.quieta:
            return True          # lo de debajo del dedo se esta moviendo
        self._touch_panel()
        if self._seat is not None:
            self._arm_guard()

        if tag is None:
            if widget is self.top:
                act = self.current()
                if act is not None and act.kind == "notify":
                    self.activities.pop("notify", None)
            elif self.pan.abierta:
                # Con el raton capturado, aqui llegan tambien los clics
                # de FUERA. Dentro del panel, en un hueco, no se cierra.
                x, y, w, h = self.geom_pan()
                if not (x <= ev.x <= x + w and y <= ev.y <= y + h):
                    self._close_panel()
            if self.resp is not None:
                self._resp_cierra(enviar=False)
            self.refresh()
            return True

        if quien is None:
            self.ancla = rect[0] + rect[2] / 2.0
        if tag.startswith("ap:"):
            it = self.bandeja.busca(tag[3:])
            if it is None:
                return True
            if ev.button == 3:
                self.app_menu = it.clave
                self.open_panel("app")
            elif ev.button in (1, 2):
                if self.pan.abierta:
                    self._close_panel()
                    self.refresh()
                if ev.button == 2:
                    self.bandeja.lanzar(it)
                else:
                    self.bandeja.activar(it)
            self.ensure_tick()
        elif tag.startswith("am:"):
            self._app_accion(tag[3:])
        elif tag == "dnd" or tag == "ds:dnd":
            if self.notis is not None:
                self.notis.alterna_pausa()
            else:
                controls.dnd_toggle()
            self.dnd = self._dnd_lee()
            self.refresh()
        elif tag.startswith("ws"):
            # Clic izquierdo en un segmento: saltar a ese escritorio, que
            # es lo que cualquiera espera de un indicador pulsable.
            # Derecho: los ajustes del escritorio.
            if ev.button == 3:
                self.open_panel("desktop")
            elif ":" in tag:
                controls.bspwm("desktop", "-f", "^%d" % (int(tag[3:]) + 1))
        elif tag.startswith("ds:"):
            # Acciones de bspwm. Ninguna cierra el panel: se suelen
            # encadenar varias (equilibrar y luego ajustar el aire).
            acc = tag[3:]
            if acc == "monocle":
                controls.bspwm("desktop", "-l", "next")
            elif acc == "balance":
                controls.bspwm("node", "@/", "-B")
            elif acc == "rotate":
                controls.bspwm("node", "@/", "-R", "90")
            elif acc in ("gap+", "gap-"):
                g = controls.bspwm_gap() + (4 if acc == "gap+" else -4)
                controls.bspwm("config", "window_gap", str(max(0, min(60, g))))
            self._touch_panel()
            self.refresh()
        elif tag.startswith("media:"):
            controls.media(tag[6:])
            self._touch_panel()
            GLib.timeout_add(250, lambda: (self.refresh(), False)[1])
        elif tag in ("vol", "net", "bat", "clock"):
            self.open_panel({"vol": "volume", "net": "wifi",
                             "bat": "battery", "clock": "calendar"}[tag])
        elif tag == "carga":
            self.open_panel("sistema")
        elif tag == "hack":
            self.open_panel("hack")
        elif tag.startswith("hs:"):
            if self.hks is not None:
                self.hks.sel = int(tag[3:])
                self._hks_elige()
        elif tag.startswith("hk:"):
            self._hack_accion(tag[3:])
        elif tag.startswith("rel:"):
            self._reloj_ir(tag[4:])
        elif tag.startswith(("cro:", "tmp:", "pom:")):
            self._tiempo_accion(tag)
        elif tag.startswith("tiempo:"):
            # El indicador del notch lleva a SU pestana, no al
            # calendario: vienes de mirar una cuenta, no la fecha.
            self.open_panel("calendar", tag[7:])
        elif tag == "noti-def":
            # Pulsar la tarjeta entera: es como se contesta a una
            # notificacion en cualquier telefono, y lo que abre la
            # conversacion de la que viene.
            self._noti_accion("default")
        elif tag.startswith("noti:"):
            act = self.activities.get("notify")
            accs = (act.data.get("acciones") if act is not None else []) or []
            i = int(tag[5:])
            if i < len(accs):
                self._noti_accion(accs[i][0])
        elif tag == "noti-resp":
            act = self.activities.get("notify")
            if act is not None:
                self._resp_abre(act.data)
        elif tag == "noti-env":
            self._resp_cierra(enviar=True)
        elif tag in ("tc:rep", "tc:ok"):
            act = self.activities.pop("tiempo", None)
            if tag == "tc:rep" and act is not None:
                self.tiempos.temp.arranca(act.data.get("total") or 0)
                self._programa_fin()
            self.refresh()
        elif tag in ("cal:prev", "cal:next", "cal:hoy"):
            # Navegar NO cierra el panel, a diferencia de elegir perfil o
            # red: aqui el clic es para seguir mirando, no una accion
            # terminal.
            self.cal_off = (0 if tag == "cal:hoy" else
                            self.cal_off + (1 if tag == "cal:next" else -1))
            self._touch_panel()
            self.refresh()
        elif tag == "power":
            self.open_panel("powermenu")
        elif tag.startswith("act:"):
            cmd = T.G_POWER_ACTS[int(tag[4:])][2]
            self._close_panel()
            self.refresh()
            GLib.spawn_async(["/bin/sh", "-c", cmd],
                             flags=GLib.SpawnFlags.SEARCH_PATH)
        elif tag.startswith("app:"):
            self.launch["sel"] = int(tag[4:])
            self._launch_sel()
        elif tag.startswith("emo:"):
            self.emo["sel"] = int(tag[4:])
            self._emoji_sel()
        elif tag.startswith("wp:"):
            self.wall["sel"] = int(tag[3:])
            self._wall_sel()
        elif tag.startswith("cat:"):
            cats = self._emo_cats(self.emo["res"])
            n = int(tag[4:])
            if n < len(cats):
                self._emo_ir(cats[n][1])
            self.refresh()
        elif tag == "pw-ver" and self.pw is not None:
            self.pw["ver"] = not self.pw.get("ver")
            self.refresh()
        elif tag.startswith("cap:"):
            self._captura_accion(tag[4:])
        elif tag.startswith("pp:"):
            self.port["sel"] = int(tag[3:])
            self._port_sel()
        elif tag == "vol-slider":
            self._drag = "vol-slider"
            self._slide(ev.x, rect)
        elif tag == "vol-mute":
            controls.toggle_mute()
            GLib.timeout_add(120, self._after_vol)
        elif tag == "vol-mixer":
            self._spawn(C.CMD_MIXER)
            self._close_panel()
            self.refresh()
        elif tag.startswith("prof:"):
            # Elegir perfil es una accion terminal: el panel se cierra,
            # como al elegir una red.
            controls.epp_set(tag[5:], self._after_prof)
            self._close_panel()
            self.refresh()
        elif tag.startswith("wifi:"):
            ssid = tag[5:]
            secure = any(n[0] == ssid and n[3] for n in (self.wifi_nets or []))
            if secure and ssid not in self.known:
                # Red protegida y sin perfil guardado: es el unico caso
                # en que hace falta la contrasena. Si ya hay perfil,
                # 'nmcli con up' usa la guardada.
                self._start_pw(ssid)
            else:
                controls.wifi_connect(ssid, self._after_wifi)
                self._close_panel()
                self.refresh()
        return True

    # ------------------------------------------------------------- hover

    @staticmethod
    def _interactive(tag):
        if tag is None:
            return False
        # El deslizador se excluye a proposito: ya da su propia
        # respuesta visual al moverse el mando, y un realce detras
        # ademas le quedaria mas ancho que la propia barra.
        if tag == "vol-slider":
            return False
        return (tag in ("vol", "net", "bat", "power", "vol-mute",
                        "vol-mixer", "clock", "carga", "hack")
                or tag == "dnd" or tag.startswith("ws")
                or tag.startswith(("prof:", "wifi:", "cal:", "act:", "app:",
                                   "ds:", "media:", "emo:", "am:", "cap:", "pp:",
                                   "wp:",
                                   "cat:", "rel:", "cro:", "tmp:", "pom:",
                                   "tiempo:", "tc:", "noti:", "hk:", "hs:"))
                or tag in ("pw-ver", "noti-def", "noti-resp", "noti-env"))

    def _hover_rehace(self, antes, ahora):
        """Si el contenido depende de por donde anda el raton.

        Antes se reconstruia con CUALQUIER panel abierto, y recorrer
        una lista con el raton era una reconstruccion por fila: 23 por
        segundo, medidas con el perfilador, y cada una vuelve a medir
        con Pango todo lo que hay dentro.

        La mayoria no lo necesita: en el calendario, en el wifi o en el
        volumen el realce lo pinta el rectangulo que se desliza, que lee
        sus muelles en vivo y no depende de que haya en el arbol. Los de
        aqui si: el lanzador y el emoji mueven su seleccion, los perfiles
        de energia y la captura ensenan la etiqueta de lo senalado, y una
        notificacion tine el boton de debajo.
        """
        act = self.activities.get("panel")
        cual = act.data.get("which") if act is not None else None
        if cual in T.PANELES_HOVER:
            return True
        if "captura" in self.activities:
            return True
        for t in (antes, ahora):
            if t and t.startswith(("noti", "cap:")):
                return True
        return False

    def _set_hover(self, tag, rect, quien=None):
        if tag == self.hover:
            return
        antes = self.hover
        self.hover = tag
        for p in (self.pan, self.avi):
            if p is not quien or tag is None:
                p.realce.quita()
        if quien is not None or tag is None:
            self.realce.quita()
        if tag is not None:
            hx, hy, hw, hh, radio = rect
            if quien is None:
                self.realce.pon(rect)
            else:
                # Relativo a la pieza: si se mueve, el realce va con ella.
                g = self.geom_pan() if quien is self.pan else self.geom_avi()
                ox, oy = quien.origen(*g)
                quien.realce.pon((hx - ox, hy - oy, hw, hh, radio))
            self._hover_en = quien
        # Con un panel abierto el contenido depende del hover (el chip
        # senalado muestra su nombre), asi que hay que reconstruirlo.
        if tag is not None and tag.startswith("app:") and self.launch:
            # Apuntar una fila la selecciona, para que raton y teclado
            # compartan una unica nocion de "el que se va a lanzar".
            self.launch["sel"] = int(tag[4:])
        if tag is not None and tag.startswith("pp:") and self.port:
            self.port["sel"] = int(tag[3:])
        if tag is not None and tag.startswith("hs:") and self.hks:
            self.hks.sel = min(int(tag[3:]), max(0, len(self.hks.res) - 1))
        if tag is not None and tag.startswith("emo:") and self.emo:
            # Lo mismo en la rejilla: apuntar una casilla la selecciona,
            # asi que el pie dice siempre el nombre de lo que hay debajo
            # del puntero.
            self.emo["sel"] = int(tag[4:])
        if tag is not None and tag.startswith("cap:"):
            # Senalar un boton aplaza el cierre. Si no, mover el raton
            # hasta "Borrar" podia gastar los ultimos segundos de la
            # tarjeta y te la encontrabas desapareciendo bajo el dedo.
            act = self.activities.get("captura")
            if act is not None and act.expires is not None:
                act.expires = max(act.expires, time.monotonic() + 3.0)
                self._schedule_expiry()
        if self._hover_rehace(antes, tag):
            self.refresh()
        self.ensure_tick()

    def on_release(self, widget, ev):
        self._drag = None
        return False

    def _slide(self, x, rect):
        # La zona puede venir con el radio del realce detras: aqui solo
        # interesan la x y el ancho.
        hx, hw = rect[0], rect[2]
        # La zona lleva 12px de margen a cada lado para que sea comoda de
        # pulsar; hay que descontarlos o el 0% y el 100% caerian fuera
        # del recorrido real de la barra.
        pad = 12
        frac = (x - (hx + pad)) / max(1.0, hw - 2 * pad)
        frac = max(0.0, min(1.0, frac))
        controls.set_volume(frac)
        self.sys.volume = int(round(frac * 100))
        self.sys.muted = False
        # Pegada al dedo, sin muelle: es la barra la que se arrastra.
        self.sp_nivel.snap(frac)
        self._nivel_de = "volume"
        self.refresh()

    def _after_vol(self):
        self.sys.refresh(volumen=True)
        self.sp_nivel.set(0.0 if self.sys.muted else self.sys.volume / 100.0)
        self._nivel_de = "volume"
        self.refresh()
        return False

    def _after_prof(self, ok, mode):
        if not ok:
            self.on_event({"kind": "notify", "app": "Energia",
                           "body": "No se pudo aplicar el perfil"})
        self.refresh()
        return False

    def _after_wifi(self, ok, ssid, msg=""):
        self.sys.refresh()
        if self.pw is not None:
            self.pw["estado"] = ""
        if not ok and msg == "bad-password":
            # Se vuelve al campo con el aviso en vez de cerrar: reabrir
            # el panel y buscar otra vez la red seria un castigo por
            # una errata.
            self._start_pw(ssid)
            if self.pw is not None:
                self.pw["error"] = True
                self.refresh()
            return False
        # Ahora el panel sigue abierto mientras nmcli trabaja, asi que
        # hay que cerrarlo al terminar: antes se cerraba al pulsar Intro
        # y aqui no quedaba nada que cerrar.
        if self.pw is not None:
            self._close_panel()
        self.on_event({
            "kind": "notify", "app": "Wi-Fi",
            "body": ("Conectado a %s" % ssid) if ok
                    else ("No se pudo conectar a %s" % ssid)})
        return False


def main():
    # WM_CLASS sale de prgname (instancia) y program_class (clase), y hay
    # que fijarlos ANTES de crear la ventana. Es lo que usan las reglas de
    # picom para excluir la isla del blur y de la sombra. La alternativa,
    # Gtk.Window.set_wmclass(), esta deprecada y ademas no surte efecto si
    # se llama despues de realizar la ventana.
    GLib.set_prgname("dock")
    Gdk.set_program_class("Dock")
    win = Dock()
    # La lista de emoji (~240 ms: leer el fichero de Unicode y preguntar
    # a la fuente cual sabe dibujar) se construye en un hilo mientras
    # arranca el escritorio. Hacerlo al abrir el selector por primera
    # vez se notaria justo ahi, y hacerlo aqui en el hilo de GTK
    # retrasaria el primer dibujado de la isla.
    sources.emoji_precarga()
    Gtk.main()


if __name__ == "__main__":
    main()
