"""El rincon de Hack The Box: el boton de la barra y su panel.

Aqui no hay logica: el estado lo lleva la orden `hack` (~/Dev/hack) en
~/HTB/.estado.json. Esto lo ensena y lanza ordenes.
"""
import json
import os
import re
import shlex
import time
import unicodedata

import gi
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, GLib

import theme as T
import render as R
import config as C

RAIZ = os.environ.get("HTB_DIR") or os.path.expanduser("~/HTB")
ORDEN = os.environ.get("HACK_ORDEN") or os.path.expanduser("~/Dev/hack/hack")
PID = os.path.join(os.environ.get("HACK_RUN") or "/run", "hack-vpn.pid")
# Sin esa orden no hay nada que ensenar: el boton ni sale.
HAY = os.access(ORDEN, os.X_OK)
ANCHO = 560
NOMBRE = "Hack The Box"              # con el que firma sus avisos
VERDE = (0.624, 0.937, 0.0)          # el de Hack The Box, #9FEF00
AVATARES = os.path.join(RAIZ, ".avatares")
_guardado = {}


def _json(nombre, vacio):
    """Relee solo si el fichero ha cambiado."""
    ruta = os.path.join(RAIZ, nombre)
    try:
        m = os.stat(ruta).st_mtime_ns
        if _guardado.get(nombre, (None,))[0] != m:
            with open(ruta) as f:
                _guardado[nombre] = (m, json.load(f))
        return _guardado[nombre][1]
    except (OSError, ValueError):
        return vacio


def firma():
    """Cambia cuando hay algo nuevo que ensenar, avatares incluidos."""
    f = []
    for x in (".estado.json", ".htb.json", ".clave", ".avatares"):
        try:
            f.append(os.stat(os.path.join(RAIZ, x)).st_mtime_ns)
        except OSError:
            f.append(0)
    return f + [vpn_viva()]


def vpn_viva():
    """Nuestro openvpn esta en marcha, conectado o no. Se mira el proceso
    y no el fichero, que se queda si muere de golpe."""
    try:
        with open(PID) as f, open("/proc/%d/comm" % int(f.read())) as c:
            return c.read().strip() == "openvpn"
    except (OSError, ValueError):
        return False


def con_clave():
    return os.path.exists(os.path.join(RAIZ, ".clave"))


# ------------------------------------------------------------ avatares

_fotos = {}


def _ruta_avatar(n):
    # El mismo nombre que les pone htb.py.
    return os.path.join(AVATARES, (re.sub(r"[^a-z0-9]", "", _llano(n)) or "x") + ".img")


def foto(n, px):
    """El avatar a su tamano, o None si aun no se ha bajado."""
    ruta = _ruta_avatar(n)
    try:
        m = os.stat(ruta).st_mtime_ns
    except OSError:
        return None
    k = (ruta, px)
    if _fotos.get(k, (None,))[0] != m:
        try:
            pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(ruta, px, px, False)
        except GLib.Error:
            pb = None
        if len(_fotos) > 400:
            _fotos.clear()
        _fotos[k] = (m, pb)
    return _fotos[k][1]


class Inicial(object):
    """Mientras llega el avatar, o si no lo hay: su letra en un circulo."""
    def __init__(self, n, px):
        self.t, self.px = R.Text(n[:1].upper(), T.F_TITLE, T.DIM), px

    def size(self, cr):
        return self.px, self.px

    def draw(self, cr, x, cy, a):
        R.capsule(cr, x, cy - self.px / 2.0, self.px, self.px)
        cr.set_source_rgba(*T.SURF_2, a)
        cr.fill()
        self.t.draw(cr, x + (self.px - self.t.size(cr)[0]) / 2.0, cy, a)


def cara(n, px):
    pb = foto(n, px)
    # Ya vienen redondos y con su aro: no se recortan.
    return R.Image(pb, px, radius=0) if pb is not None else Inicial(n, px)


def faltan(nombres):
    return [n for n in nombres if not os.path.exists(_ruta_avatar(n))
            and not os.path.exists(_ruta_avatar(n) + ".no")]


# ------------------------------------------------------------ selector

COLS, FILAS, CELDA_W, CELDA_H, FOTO = 6, 3, 158, 158, 92
SEL_ANCHO = COLS * CELDA_W
FILTROS = (("facil", "F\u00e1cil"), ("media", "Media"), ("dificil", "Dif\u00edcil"), ("insane", "Insane"),
           ("linux", "Linux"), ("windows", "Windows"), ("sinhacer", "Sin hacer"))
COLOR = {"facil": T.GREEN, "media": T.ORANGE, "dificil": T.RED, "insane": (0.75, 0.35, 0.95)}
_IP = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}$")


def todas():
    """Lo que dice HTB, si hay clave, y el planning, en una sola lista."""
    d = {}
    for m in _json(".catalogo.json", []):
        d[_llano(m["n"])] = dict(m)
    for m in _json(".htb.json", []):
        d.setdefault(_llano(m["n"]), {}).update(m)
    mias = {}
    for k, v in estado().get("maquinas", {}).items():
        x = d.setdefault(_llano(k), {"n": k, "os": v.get("os", ""), "dif": v.get("dif", "")})
        mias[_llano(k)] = v
        x["root"] = bool(x.get("root") or v.get("root"))
    nivel = {"facil": 0, "media": 1, "dificil": 2, "insane": 3}
    sal = []
    for k, m in d.items():
        m["mia"] = k in mias
        m["busca"] = _llano(" ".join((m["n"], m.get("os", ""), m.get("dif", ""), m.get("tec", ""))))
        # Lo empezado, lo que esta en juego y lo facil, por delante.
        m["orden"] = (not (m["mia"] and not m.get("root")), bool(m.get("root")),
                      not m.get("activa"), nivel.get(_llano(m.get("dif")), 4), k)
        sal.append(m)
    sal.sort(key=lambda m: m["orden"])
    return sal


class Selector(object):
    """Escribes un nombre, una tecnica, la id o la IP. Lo que no sea una
    maquina conocida se puede empezar igual."""
    def __init__(self):
        self.q, self.f, self.sel, self.top = "", set(), 0, 0
        self.todas = todas()
        self.filtra()

    def partes(self):
        """(lo que se busca, la IP si se ha escrito)."""
        p = self.q.split()
        ip = p.pop() if p and _IP.match(p[-1]) else ""
        return _llano(" ".join(p)), ip

    def filtra(self):
        q, ip = self.partes()
        n = maquina()[0]
        if ip and not q:
            # Una IP a secas es para la maquina en la que estas.
            self.res = [m for m in self.todas if m["n"] == n]
        else:
            nivel, so = self.f & {x[0] for x in FILTROS[:4]}, self.f & {"linux", "windows"}
            self.res = [m for m in self.todas
                        if (all(x in m["busca"] for x in q.split()) or q == str(m.get("id")))
                        and (not nivel or _llano(m.get("dif")) in nivel)
                        and (not so or _llano(m.get("os")) in so)
                        and not ("sinhacer" in self.f and m.get("root"))]
            # El que se llama asi, antes que el que solo lo menciona.
            if q:
                self.res.sort(key=lambda m: (str(m.get("id")) != q, not _llano(m["n"]).startswith(q),
                                             q not in _llano(m["n"])))
        self.sel = self.top = 0

    def suelta_nueva(self):
        """Lo escrito, si puede ser una maquina que no esta en la lista."""
        p = self.q.split()
        if self.res or not p or _IP.match(p[0]) or not re.match(r"[A-Za-z0-9][A-Za-z0-9_-]{0,40}$", p[0]):
            return None
        # Una id suelta solo la sabe traducir HTB.
        return p[0] if not p[0].isdigit() or con_clave() else None

    def mueve(self, d):
        self.sel = max(0, min(self.sel + d, len(self.res) - 1))
        f = self.sel // COLS
        self.top = min(max(self.top, f - FILAS + 1), f)

    def rueda(self, d):
        filas = (len(self.res) + COLS - 1) // COLS
        self.top = max(0, min(self.top + d, filas - FILAS))

    def visibles(self, paginas=1):
        i = self.top * COLS
        return [m["n"] for m in self.res[i:i + COLS * FILAS * paginas]]

    def elegida(self):
        """La orden que deja elegida la senalada, o None."""
        _, ip = self.partes()
        n = self.res[self.sel]["n"] if self.res else self.suelta_nueva()
        return orden("elige", n, *([ip] if ip else [])) if n else None

    def pinta(self, cr, lupa, cursor, vpn_ip):
        chips = R.Row()
        for k, t in FILTROS:
            si = k in self.f
            chips.add(R.Chip(t, T.F_SMALL, (0, 0, 0) if si else T.DIM, COLOR.get(k, T.FG) if si else T.SURF_1,
                             tag="hk:f:" + k, padx=17, pady=6), R.Gap(8))
        filas = [_vpn(cr, vpn_ip, SEL_ANCHO, True), Busca(SEL_ANCHO, self.q, lupa, cursor), chips]
        q, ip = self.partes()
        if not self.res:
            n = self.suelta_nueva()
            if n:
                t = ("Buscar la id %s en Hack The Box" if n.isdigit() else "Empezar \u00ab%s\u00bb") % n
                filas.append(R.Box(R.Row([R.Text(t, T.F_BODY, T.ACCENT), R.Gap(12),
                                          R.Text(ip, T.F_BODY, T.DIM)]),
                                   bg=T.SURF_1, w=SEL_ANCHO, padx=22, pady=14, radius=20, tag="hk:esta"))
            else:
                t = "Elige antes una m\u00e1quina para esa IP" if ip else (
                    "Para buscar por id, conecta tu cuenta" if q.isdigit() else "Ninguna encaja")
                filas.append(R.Row([R.Gap(T.GAP_ITEM), R.Text(t, T.F_SUB, T.DIM2)]))
            return R.Stack(filas, gap=T.GAP_ROW - 4)
        rejilla = []
        for f in range(self.top, self.top + FILAS):
            if f * COLS >= len(self.res):
                break
            fila = R.Row()
            for i in range(f * COLS, (f + 1) * COLS):
                if i >= len(self.res):
                    fila.add(R.Gap(CELDA_W))
                    continue
                m = self.res[i]
                col = COLOR.get(_llano(m.get("dif")), T.DIM2)
                pie = R.Row([R.Text("\uf00c", T.F_SMALL, T.GREEN) if m.get("root") else R.Dot(5, col), R.Gap(8),
                             R.Text(_corta(cr, m["n"], T.F_SMALL, CELDA_W - 30), T.F_SMALL,
                                    T.DIM if m.get("root") else T.FG)])
                fila.add(R.Cell(R.Stack([cara(m["n"], FOTO), pie], gap=8, center=True), CELDA_W, CELDA_H,
                                bg=T.SURF_2 if i == self.sel else None, radius=22, tag="hs:%d" % i))
            rejilla.append(fila)
        filas.append(R.Stack(rejilla, gap=0))
        m = self.res[self.sel]
        # Las tecnicas no: leerlas aqui seria destriparla.
        dato = [x for x in (m.get("os"), m.get("dif"), "id %d" % m["id"] if m.get("id") else "",
                            "en juego" if m.get("activa") else "", "a medias" if m["mia"] and not m.get("root") else "",
                            "hecha" if m.get("root") else "", ip) if x]
        izq = R.Row([R.Text(m["n"], T.F_BODY, T.FG), R.Gap(14), R.Text(" \u00b7 ".join(dato), T.F_SMALL, T.DIM)])
        filas += [R.Rule(SEL_ANCHO, T.SURF_2),
                  _lados(cr, izq, R.Text("%d de %d" % (self.sel + 1, len(self.res)), T.F_SMALL, T.DIM2), SEL_ANCHO)]
        return R.Stack(filas, gap=T.GAP_ROW - 6)


def estado():
    return _json(".estado.json", {"actual": None, "maquinas": {}})


def maquina():
    e = estado()
    n = e.get("actual")
    return n, e.get("maquinas", {}).get(n or "")


def _llano(t):
    t = unicodedata.normalize("NFD", t or "")
    return "".join(c for c in t if unicodedata.category(c) != "Mn").lower()


def dura(s):
    h, m = divmod(int(s) // 60, 60)
    return "%d h %02d min" % (h, m) if h else "%d min" % m


def _corta(cr, t, font, ancho):
    if R.Text(t, font, T.FG).size(cr)[0] <= ancho:
        return t
    while t and R.Text(t + "\u2026", font, T.FG).size(cr)[0] > ancho:
        t = t[:-1]
    return t.rstrip() + "\u2026"


def _lados(cr, izq, der, w=ANCHO):
    return R.Row([izq, R.Gap(max(T.GAP_ITEM, w - izq.size(cr)[0] - der.size(cr)[0])), der])


def logo(px):
    """Su logo, en una pieza como la de los iconos: para los avisos."""
    return R.Cell(R.Icon("htb", int(px * 0.64), VERDE), px, px, bg=T.SURF_1, radius=px * 0.25)


def _viva(m):
    """Si su IP vale todavia: la que da HTB caduca con la maquina."""
    ahora = time.time()
    return bool(m.get("ip")) and m.get("hasta", ahora + 1) > ahora


def boton(vpn_ip):
    """En la barra: el logo de Hack The Box, blanco; con la VPN, en su
    verde, con el nombre de la maquina y su IP en cuanto la tiene."""
    n, m = maquina()
    f = R.Row([R.Icon("htb", 33, VERDE if vpn_ip else T.FG)])
    if vpn_ip and m:
        nombre = R.Text(n[:16], T.F_BODY, T.FG)
        if _viva(m):
            nombre = R.Stack([R.Text(n[:16], ("Inter", "semibold", 23), T.FG),
                              R.Text(m["ip"], ("Inter", "medium", 19), T.DIM, feats=R.TNUM)], gap=1)
        f.add(R.Gap(11), nombre)
    f.tag = "hack"
    return f


class Interruptor(object):
    """El de toda la vida: verde encendido, naranja mientras conecta."""
    W, H = 74, 44

    def __init__(self, modo, tag):
        self.modo, self.tag = modo, tag

    def size(self, cr):
        return self.W, self.H

    def draw(self, cr, x, cy, a):
        R._record(self.tag, x, cy, self.W, self.H, pad=6, radius=28)
        R.capsule(cr, x, cy - self.H / 2.0, self.W, self.H)
        cr.set_source_rgba(*{"si": T.GREEN, "va": T.ORANGE}.get(self.modo, T.SURF_2), a)
        cr.fill()
        r = self.H / 2.0 - 4
        cx = {"si": x + self.W - self.H / 2.0, "va": x + self.W / 2.0}.get(self.modo, x + self.H / 2.0)
        cr.arc(cx, cy, r, 0, 6.2832)
        cr.set_source_rgba(1, 1, 1, a)
        cr.fill()


class Busca(object):
    """El campo de buscar: a todo lo ancho, con su lupa y su aspa."""
    H = 68

    def __init__(self, w, q, lupa, cursor):
        self.w, self.q, self.lupa, self.cursor = w, q, lupa, cursor

    def size(self, cr):
        return self.w, self.H

    def draw(self, cr, x, cy, a):
        y = cy - self.H / 2.0
        R.capsule(cr, x, y, self.w, self.H, 22)
        cr.set_source_rgba(1, 1, 1, 0.09 * a)
        cr.fill_preserve()
        cr.set_source_rgba(*((*T.ACCENT, 0.9 * a) if self.q else (1, 1, 1, 0.10 * a)))
        cr.set_line_width(2.0)
        cr.stroke()
        self.lupa.draw(cr, x + 24, cy, a)
        tx, hueco = x + 70, self.w - 70 - 74
        if self.q:
            t = R.Text(self.q, T.F_TITLE, T.FG)
            tw = t.size(cr)[0]
            cr.save()
            cr.rectangle(tx, y, hueco, self.H)
            cr.clip()
            t.draw(cr, tx - max(0, tw + 6 - hueco), cy, a)
            cr.restore()
            tx += min(tw + 4, hueco - 3)
            aspa = R.Text("\uf00d", T.F_SMALL, T.FG)
            bx, r = x + self.w - 40, 19
            R._record("hk:limpia", bx - r, cy, 2 * r, 2 * r, pad=0)
            cr.arc(bx, cy, r, 0, 6.2832)
            cr.set_source_rgba(1, 1, 1, 0.16 * a)
            cr.fill()
            aspa.draw(cr, bx - aspa.size(cr)[0] / 2.0, cy, a)
        else:
            R.Text("Busca por nombre, t\u00e9cnica o id, o pega una IP", T.F_BODY, T.DIM).draw(cr, tx + 10, cy, a)
        if self.cursor:
            cr.set_source_rgba(*T.ACCENT, a)
            cr.rectangle(tx, cy - 16, 3, 32)
            cr.fill()


def _vpn(cr, vpn_ip, w, cuenta=False):
    """Tu IP, que es lo que copias en cada shell, y el interruptor."""
    va = not vpn_ip and vpn_viva()
    if vpn_ip:
        izq = R.Row([R.Dot(9, T.GREEN), R.Gap(14), R.Text("Tu IP", T.F_BODY, T.DIM), R.Gap(12),
                     R.Text(vpn_ip, T.F_HERO, T.FG)], tag="hk:miip")
    else:
        izq = R.Row([R.Dot(9, T.ORANGE if va else T.DIM2), R.Gap(14),
                     R.Text("Conectando\u2026" if va else "VPN desconectada", T.F_BODY,
                            T.ORANGE if va else T.DIM)])
    der = R.Row()
    if cuenta and not con_clave():
        der.add(R.Chip("Mi cuenta", T.F_SUB, T.FG, T.SURF_1, tag="hk:clave"), R.Gap(16))
    der.add(Interruptor("si" if vpn_ip else "va" if va else "no", "hk:vpnoff" if vpn_ip or va else "hk:vpn"))
    return _lados(cr, izq, der, w)


def _ip_de(cr, m):
    """La IP, o lo unico que hace falta para tenerla."""
    ahora = time.time()
    if _viva(m):
        return _lados(cr, R.Row([R.Text(m["ip"], T.F_HERO, T.ACCENT)], tag="hk:ip"),
                      R.Text("quedan " + dura(m["hasta"] - ahora) if m.get("hasta") else "", T.F_SMALL, T.DIM))
    if ahora - m.get("espera", 0) < 260:
        return R.Text("Encendiendo\u2026", T.F_BODY, T.ORANGE)
    si = con_clave()
    return _lados(cr, R.Text("Apagada" if si else "Sin IP", T.F_BODY, T.DIM),
                  R.Chip("Encender" if si else "Poner IP", T.F_SUB, T.FG, T.ACCENT if si else T.SURF_1,
                         tag="hk:enciende" if si else "hk:elegir", padx=18, pady=8))


def panel(cr, vpn_ip, ico):
    """Con maquina: quien es y su IP. Pulsarla la cambia por otra. Lo
    demas (escanear, flags, notas...) esta en la orden hack."""
    n, m = maquina()
    if not m:
        return R.Text("Sin m\u00e1quina", T.F_BODY, T.DIM)
    dato = " \u00b7 ".join(x for x in (m.get("os"), m.get("dif"),
                                      "id %d" % m["id"] if m.get("id") else "") if x)
    quien = R.Row([cara(n, 92), R.Gap(20), R.Stack([
        R.Text(_corta(cr, n, T.F_HERO, ANCHO - 270), T.F_HERO, T.FG),
        R.Text(dato or "Fuera del planning", T.F_SMALL, T.DIM)], gap=4)], tag="hk:elegir")
    filas = [_vpn(cr, vpn_ip, ANCHO), R.Rule(ANCHO, T.SURF_2),
             _lados(cr, quien, R.Text(dura(m.get("seg", 0)), T.F_TITLE, T.DIM)),
             _ip_de(cr, m)]
    # Solo si la encendio HTB: una IP escrita a mano no se puede parar.
    if con_clave() and m.get("hasta") and _viva(m):
        filas.append(_mandos(ico))
    return R.Stack(filas, gap=T.GAP_ROW - 2)


MANDOS = (("alarga", "M\u00e1s tiempo", "mas"), ("reinicia", "Reiniciar", "reset"), ("apaga", "Parar", "power"))
_pide = {"que": "", "firme": False, "t": 0.0, "firma": None}


def _pendiente():
    """El mando pulsado hace un momento, y si ya esta confirmado."""
    if not _pide["que"]:
        return "", False
    dt = time.time() - _pide["t"]
    if (_pide["firme"] and (dt > 25 or firma()[0] != _pide["firma"])) or (not _pide["firme"] and dt > 4):
        _pide["que"] = ""
    return _pide["que"], _pide["firme"]


def mando(que):
    """Pulsar un mando. Parar y reiniciar tiran lo que tengas a medias
    dentro de la maquina: piden un segundo clic."""
    antes, firme = _pendiente()
    if firme:
        return None
    seguro = que == "alarga" or antes == que
    _pide.update(que=que, firme=seguro, t=time.time(), firma=firma()[0])
    return orden(que, maquina()[0] or "") if seguro else None


def _mandos(ico):
    que, firme = _pendiente()
    fila, w = R.Row(), (ANCHO - 2 * 12) / 3.0
    for i, (clave, nombre, dibujo) in enumerate(MANDOS):
        if i:
            fila.add(R.Gap(12))
        este = clave == que
        if este:
            nombre = {"alarga": "Pidiendo\u2026", "reinicia": "Reiniciando\u2026",
                      "apaga": "Parando\u2026"}[clave] if firme else "\u00bfSeguro?"
        rojo = este and not firme
        col = T.FG if rojo or not firme else T.DIM if este else T.DIM2
        it = R.Text(nombre, T.F_SMALL, col)
        if not este:
            it = R.Row([ico(dibujo, 22, col), R.Gap(11), it])
        fila.add(R.Cell(it, w, 58, bg=T.RED if rojo else T.SURF_1, radius=20,
                        tag=None if firme else "hk:m:" + clave))
    return fila


def orden(*a):
    """Sin ventana: copiar, marcar... El resultado llega como aviso."""
    return "HACK_DOCK=1 %s %s" % (shlex.quote(ORDEN), " ".join(shlex.quote(x) for x in a))


def ventana(*a):
    """En su terminal, que se queda abierta en la carpeta de la maquina."""
    return "kitty --title hack %s _ventana %s" % (shlex.quote(ORDEN), " ".join(shlex.quote(x) for x in a))


def pulsa(que):
    """Que hacer con cada boton: (orden, si se cierra el panel)."""
    if que in ("miip", "ip", "enciende"):
        return orden(que), False
    if que == "vpnoff":
        return orden("vpn", "off"), False
    if que == "vpn":
        return orden("vpn"), True         # se quita: el modal necesita el teclado
    if que == "clave":
        return ventana(que), True
    return None, False
