import os
import config as C
# -*- coding: utf-8 -*-
"""Constantes visuales de la isla.

Todos los tamanos van en PIXELES DE DISPOSITIVO, no en puntos. La
pantalla es 2880x1800 con Xft.dpi=168 y scale_factor de GTK = 1, asi que
si dejasemos que Pango interpretase puntos el resultado dependeria de un
ajuste global que puede cambiar. Con set_absolute_size() el render es
determinista: lo que se pide es lo que se dibuja.

Equivalencia con los cuerpos que usaba la polybar anterior:
    pt * 168/72 = px     (11pt -> 25.7px,  15pt -> 35px)
"""

# --------------------------------------------------------------- escala
# Las medidas de este fichero son las de la pantalla donde se diseno
# (2880x1800). En otra, el dock ENTERO --barra, paneles, avisos, letras y
# el recuadro del centro- se dibuja multiplicado por un factor que sale
# de su resolucion: a 1920x1080 es 0,6. Asi ocupa siempre la misma parte
# de la pantalla y no hay que tocar ninguna otra constante.
DISENO = (2880, 1800)
ESCALA = 0            # 0 = automatica; un numero (0.75) la fija a mano


def escala(ancho, alto):
    if ESCALA > 0:
        return float(ESCALA)
    return max(0.4, min(ancho / float(DISENO[0]), alto / float(DISENO[1])))


# ---------------------------------------------------------------- color
# Colores de sistema de Apple en modo oscuro (valores literales de
# UIColor). El unico acento es el azul; el verde y el rojo solo aparecen
# cuando significan algo (VPN levantada, bateria critica).
ISLAND   = (0.00, 0.00, 0.00)        # negro puro y OPACO
FG       = (1.00, 1.00, 1.00)
DIM      = (0.557, 0.557, 0.576)     # systemGray
DIM2     = (0.282, 0.282, 0.290)     # systemGray5
ACCENT   = (0.039, 0.518, 1.000)     # systemBlue  #0A84FF
GREEN    = (0.188, 0.820, 0.345)     # systemGreen #30D158
RED      = (1.000, 0.271, 0.227)     # systemRed   #FF453A
ORANGE   = (1.000, 0.624, 0.039)     # systemOrange

# Superficies secundarias (chips, pistas, campos). Van deliberadamente
# oscuras: en un panel AMOLED cada pixel encendido consume, y el negro
# del cuerpo es negro de verdad (pixel apagado). Subirlas "para que se
# vean" echaria a perder justo eso. Centralizadas aqui en vez de
# repartidas por el codigo para poder ajustar el conjunto de una vez.
SURF_1   = (0.085, 0.085, 0.090)     # chip en reposo       ~rgb(22,22,23)
SURF_2   = (0.180, 0.180, 0.190)     # pista del deslizador ~rgb(46,46,48)
HOVER_A  = 0.12                      # alfa del realce de hover
# En la barra: "raya", "crece", "luz", "borde", "foco" o "caja".
HOVER_BARRA = "raya"
FIELD_A  = 0.07                      # alfa del fondo de un campo

# --------------------------------------------------------------- metrica
H_COMPACT = 62        # alto en reposo (igual que el chip de polybar)
H_PILL    = 62        # expansion horizontal: misma altura, mas ancho
# Pildora alta: para controles de una sola fila (volumen, energia). No
# cabe en los 62 del reposo porque un chip con icono ya mide ~51 y se
# quedaria pegado a los bordes.
H_PILL_LG = 78
H_CARD    = 112
PANEL_PAD = 30        # aire vertical dentro de un panel

# Radio maximo de las esquinas. En la pildora compacta (62px) la mitad
# de la altura son 31, asi que no la toca y sigue siendo una capsula
# exacta. En un panel alto, en cambio, radio = altura/2 convertiria la
# forma en un ovalo y los extremos redondos se comerian casi 100px por
# lado: el deslizador de volumen se salia por los bordes.
RADIUS_MAX = 44

# Radio de las esquinas INFERIORES del notch. Mayor que el de un panel
# flotante porque aqui solo hay dos esquinas que redondear y la forma
# pide mas curva abajo para compensar el canto recto de arriba.
NOTCH_R   = 34       # expansion vertical: tarjeta de dos lineas
# Pegado al borde superior: el notch cuelga del borde, no flota.
TOP       = 0

# ---------------------------------------------------------------------
# Auto-ocultado.
#
# bspwm reserva el padding superior en TODO el ancho, asi que con el
# notch fijo quedaban inservibles los ~1000px vacios a cada lado. Si se
# repliega, se puede poner top_padding = 0 y las ventanas usan la
# pantalla entera; el notch baja al acercar el raton al borde.
#
# A False vuelve a estar siempre visible y se reserva ALTO_RESERVADO.
# ---------------------------------------------------------------------
AUTOHIDE  = True
PEEK      = 3         # sliver que asoma al estar replegado
# Franja sensible del borde superior. Puede ser muy estrecha sin coste:
# para desplegarlo a proposito se lleva el raton al borde y el puntero
# se queda clavado en y=0, asi que con 2px se acierta siempre. Cuanto
# mas estrecha, menos se dispara al pasar por encima camino de otra
# cosa.
HOT       = 2
HIDE_MS   = 700       # espera antes de replegarse al salir el raton
# Al cambiar de escritorio el notch asoma solo y se queda este rato.
# Mas largo que HIDE_MS porque aqui hay algo QUE MIRAR: la pildora
# viajando tarda ~380 ms, y replegarse a los 700 no dejaria leer donde
# ha quedado.
REVEAL_MS = 1500
ALTO_RESERVADO = 62   # top_padding cuando AUTOHIDE esta a False

# Radio de los enlaces concavos con el borde de la pantalla. A 0 el
# encuentro es un angulo recto y el notch parece pegado encima en vez
# de tallado en el panel.
FILLET    = 16
# Paddings por tipo de forma, no uno solo para todo. Una pildora
# compacta y un panel con lista no piden el mismo aire: con un valor
# unico, o la pildora queda hinchada o el panel queda apretado.
PAD_PILL  = 20        # pildora compacta y expansiones horizontales
PAD_CARD  = 30        # tarjetas (notificacion, musica)
PAD_PANEL = 34        # paneles con controles
GAP_GROUP = 26        # separacion ENTRE grupos
GAP_ITEM  = 14        # separacion DENTRO de un grupo
GAP_ROW   = 20        # separacion vertical entre filas de un panel

# Ancho de la columna del indicador en las listas (el punto de "red
# conectada"). Fijarlo permite que el titulo del panel y los nombres
# queden alineados en la misma vertical.
COL_MARK  = 22

# Escritorios: casillas numeradas en dos filas. Dos casillas y su hueco
# miden casi lo que un icono (DK_ICONO), para que todo vaya a una altura.
WS_LADO   = 33
WS_HUECO  = 8
WS_R      = 10
WS_ESCALA = 0.55      # tamano con que nace la azul en el que se activa
# Casi critica: se abre y para, sin rebote.
SP_POP_RESP = 0.36
SP_POP_DAMP = 0.95

# Altura de ventana: tiene que caber el panel MAS ALTO, que ahora es el
# lanzador (campo de busqueda + cinco filas de 54px = ~426px), no la
# lista de wifi. Con 460 el lanzador salia cortado por abajo.
# La ventana sobrante es transparente y deja pasar
# los clics, asi que pasarse no tiene coste visual; el de dibujado se
# evita redibujando solo la zona de la isla (ver _damage en dockd).
# Con el historial del portapapeles y un fragmento de codigo de tres
# lineas seleccionado, el panel llega a 634, asi que 620 lo cortaba.
WIN_H     = 940

# --------------------------------------------------------------- ritmo
# Fotogramas por segundo. 0 = los que dé el monitor, que es lo que
# quieres casi siempre.
#
# No se usa el reloj de fotogramas de GTK (add_tick_callback) aunque
# seria lo natural: en GTK3 va clavado a 60 aunque el monitor sea de
# 120. Medido en esta maquina con una ventana de prueba: GDK dice
# "120.00 Hz" y el reloj entrega 60,2 fotogramas por segundo; un
# temporizador de 8 ms entrega 119,3. Asi que el ritmo lo lleva un
# temporizador y el periodo sale del monitor.
#
# Los muelles integran con el tiempo real transcurrido, asi que la
# animacion dura lo mismo a 60 que a 120: lo unico que cambia es
# cuantas veces se mira por el camino.
FPS = 0

# --------------------------------------------------------------- fuentes
# (familia, peso, px). El peso va aparte en vez de pegado al nombre
# ("Inter Display SemiBold") porque asi Pango escoge el corte dentro de
# la familia; con el peso en el nombre, si fontconfig no encuentra esa
# familia exacta cae a la de por defecto SIN avisar, y el fallo solo se
# nota comparando anchos de texto.
F_CLOCK   = ("Inter Display", "semibold", 35)
F_RELOJ   = ("Inter Display", "semibold", 46)
F_FECHA   = ("Inter",         "medium",   23)
F_WS      = ("Inter",         "semibold", 19)
F_BODY    = ("Inter Display", "medium",   26)
F_SMALL   = ("Inter",         "medium",   22)
F_TITLE   = ("Inter Display", "semibold", 27)
F_SUB     = ("Inter",         "medium",   24)
F_ICON    = ("Iosevka Nerd Font", "normal", 28)
F_ICON_L  = ("Iosevka Nerd Font", "normal", 34)

# ---------------------------------------------------------------- glifos
# Solo del rango Font Awesome: es estable tanto en Nerd Fonts v2 (que es
# lo que hay instalado) como en v3. Los glifos del rango Material de v2
# se movieron en v3 y dejarian cuadros.
G_WIFI    = ""
G_WIFI_NO = ""
G_POWER   = ""
G_VOL     = ["", "", ""]
G_MUTE    = ""
G_BAT     = ["", "", "", "", ""]
G_BOLT    = ""
G_BELL    = ""
G_LOCK    = ""
G_MUSIC   = ""
G_SUN     = ""
G_MIC_OFF = ""
G_MIC     = "\uf130"
G_CHECK   = "\uf00c"
# Reloj: las cuatro pestanas y los mandos. Comprobados uno a uno en la
# Iosevka instalada: el cronometro de Font Awesome 5 (f2f2) NO esta en
# v2, asi que el cronometro lleva la esfera de reloj (f017) y el
# temporizador el reloj de arena (f252).
G_CAL     = "\uf073"
G_CRONO   = "\uf017"
G_TEMP    = "\uf252"
G_POMO    = "\uf0f4"      # taza: el pomodoro se cuenta en cafes
G_PLAY    = "\uf04b"
G_PAUSE   = "\uf04c"
G_RESET   = "\uf0e2"
G_QUITA   = "\uf00d"      # cancelar: una cuenta atras se borra, no se rebobina
G_SKIP    = "\uf051"
G_MAS     = "\uf067"
G_MENOS   = "\uf068"


# Perfiles de energia. Iconos en vez de los nombres completos:
# cuatro chips de texto ocupaban 658px de ancho, mas que el propio
# notch en reposo. El chip activo (o el senalado) si muestra su
# nombre al lado, asi que no se pierde legibilidad.
# Nombre del SVG de Solar por perfil (ver ~/.config/dock/icons).
G_PROF = {
    "auto":                "prof-auto",   # sincronizacion: sigue al cargador
    "performance":         "prof-perf",   # cohete
    "balance_performance": "prof-bal",    # balanza
    "balance_power":       "prof-save",   # hoja
}


# Acciones del menu de apagado, con los mismos glifos que usaba
# powermenu.sh para que el cambio de rofi al notch no altere el
# aspecto de las opciones.
G_SEARCH = "\uf002"
G_POWER_ACTS = [
    # (etiqueta, icono, comando). Los comandos viven en config.py para
    # que cambiarlos no obligue a tocar el tema.
    ("Bloquear",      "lock",    C.CMD_LOCK),
    ("Suspender",     "moon",    C.CMD_SUSPEND),
    ("Cerrar sesion", "logout",  C.CMD_LOGOUT),
    ("Reiniciar",     "restart", C.CMD_REBOOT),
    ("Apagar",        "power",   C.CMD_POWEROFF),
]


# Tipos de resultado del lanzador: glifo y etiqueta.
G_RES = {
    "accion": ("\uf0eb", "Acci\u00f3n"),
    "app":  ("\uf009", "Aplicaci\u00f3n"),
    "win":  ("\uf2d2", "Ventana"),
    "calc": ("\uf1ec", "Resultado"),
    "cmd":  ("\uf120", "Ejecutar"),
    "clip": ("\uf0ea", "Portapapeles"),
}
F_HERO = ("Inter Display", "semibold", 32)


# ---------------------------------------------------------------------
# Conjunto de iconos en uso.
#
# A False se usan los glifos de Nerd Font (lo de siempre). A True, los
# SVG de Solar de ~/.config/dock/icons. La tabla de abajo traduce el
# nombre interno al glifo, asi que el interruptor cambia TODO el
# escritorio sin tocar ni una sola llamada.
# ---------------------------------------------------------------------
USAR_SOLAR = False

ICON_GLYPH = {
    "vol-mute": G_MUTE, "vol-low": G_VOL[0], "vol-mid": G_VOL[1],
    "vol-high": G_VOL[2],
    "wifi": G_WIFI, "wifi-off": G_WIFI_NO,
    "bat-0": G_BAT[0], "bat-1": G_BAT[1], "bat-2": G_BAT[2],
    "bat-3": G_BAT[3], "bat-4": G_BAT[4], "bolt": G_BOLT,
    "power": G_POWER, "lock": G_LOCK, "bell": G_BELL, "bell-off": "\uf1f6",
    "music": G_MUSIC, "search": G_SEARCH, "sun": G_SUN,
    "mic": G_MIC, "mic-off": G_MIC_OFF, "check": G_CHECK,
    "prev": "\uf053", "next": "\uf054",
    "prof-auto": "\uf021", "prof-perf": "\uf135",
    "prof-bal": "\uf24e", "prof-save": "\uf06c",
    "calc": "\uf1ec", "moon": "\uf186", "logout": "\uf08b",
    "restart": "\uf021", "app": "\uf009", "cmd": "\uf120",
    "window": "\uf2d2",
    "media-prev": "\uf048", "media-play": "\uf04b",
    "media-pause": "\uf04c", "media-next": "\uf051",
    "monocle": "\uf2d0", "balance": "\uf07e", "rotate": "\uf01e",
    "gap-plus": "\uf065", "gap-minus": "\uf066",
    "cal": G_CAL, "crono": G_CRONO, "temp": G_TEMP, "pomo": G_POMO,
    "emoji": "\uf118", "clip": "\uf0ea",   # el mismo de G_CLIP, que se define mas abajo
    "play": G_PLAY, "pause": G_PAUSE, "reset": G_RESET, "skip": G_SKIP,
    "quita": G_QUITA,
    "mas": G_MAS, "menos": G_MENOS, "send": "\uf1d8",
    "ajustes": "\uf013", "cpu": "\uf2db", "memoria": "\uf1c0",
    "disco": "\uf0a0", "vatios": "\uf0e7", "grafica": "\uf080",
    "red": "\uf0ac", "swap": "\uf0ec", "reloj-arriba": "\uf017",
}


# ---------------------------------------------------------------------
# Dictado
#
# La onda son barras de la senal REAL del micro, no una animacion
# decorativa: si no entra audio se queda plana, y eso es justo lo que
# hay que ver antes de hablar treinta segundos para nada.
# ---------------------------------------------------------------------
DICT_BARS    = 18     # barras visibles de la onda
DICT_BAR_W   = 5
DICT_BAR_GAP = 4
DICT_BAR_H   = 34     # alto maximo de una barra
DICT_BAR_MIN = 4      # alto en silencio: la onda no desaparece del todo
DICT_COLOR   = RED    # grabando. El rojo es la convencion universal
DICT_WORK    = ACCENT # transcribiendo
DICT_OK      = GREEN  # texto listo
# El texto transcrito se reparte en varias lineas. Tres es el tope por
# una razon de forma: a partir de ahi la tarjeta deja de ser un aviso y
# se convierte en un documento, y encima el texto YA esta pegado en su
# sitio, que es donde se lee de verdad. Lo que sobra se corta con
# puntos suspensivos.
DICT_LINEAS  = 3
DICT_COLS    = 58     # caracteres por linea antes de partir

# ---------------------------------------------------------------- emoji
# El selector (super + .). La rejilla es de ancho fijo: 10 x 52 = 520,
# casi el ancho del lanzador, asi que los dos paneles de teclado miden
# practicamente lo mismo y la isla no da un salto al pasar de uno a otro.
EMO_COLS  = 10
EMO_FILAS = 5         # 50 a la vista; con 6 el panel pasaba de WIN_H
EMO_CELDA = 52        # la celda; el emoji dentro mide 37
EMO_ANCHO = EMO_COLS * EMO_CELDA

# Noto Color Emoji es de mapas de bits, pero escala fino: a 30 px
# pedidos todos los emoji salen de 37x36 EXACTOS, banderas, teclas y
# familias de cuatro incluidas. De ahi que la rejilla pueda ser
# uniforme sin medir celda por celda.
F_EMOJI   = ("Noto Color Emoji", "normal", 30)

# Barra de categorias, abajo como en el teclado de iOS. El icono de
# cada grupo es un EMOJI del propio grupo y no un glifo de Nerd Font:
# la rejilla ya esta hecha de emoji en color, y meter ahi iconos
# monocromos de otra familia seria mezclar dos idiomas en un palmo.
EMO_CAT_CELDA = 44
EMO_CATS = {
    "Recientes":             "\U0001F553",
    "Caras y emociones":     "\U0001F600",
    "Gente y cuerpo":        "\U0001F44B",
    "Animales y naturaleza": "\U0001F435",
    "Comida y bebida":       "\U0001F347",
    "Viajes y lugares":      "\U0001F30D",
    "Actividades":           "\u26BD",
    "Objetos":               "\U0001F4A1",
    "Simbolos":              "\u2764\uFE0F",
    "Banderas":              "\U0001F3C1",
}
# Opacidad de una categoria que no es la actual. No se apaga del todo:
# tienen que seguir reconociendose para poder ir a una.
EMO_CAT_ALFA = 0.45

# ------------------------------------------------------------ capturas
# Alto de la miniatura en la tarjeta. H_CARD son 112, asi que 72 deja 20
# de aire arriba y abajo, el mismo que el icono de una notificacion.
CAP_THUMB_H = 72

G_CAMERA  = ""
# (etiqueta, glifo, accion). La etiqueta se ensena al senalar el boton,
# como en el menu de apagado: tres chips con texto harian una tarjeta
# mas ancha que el propio notch en reposo.
CAP_ACTS = [
    ("Abrir",   "", "abrir"),
    ("Carpeta", "", "carpeta"),
    ("Borrar",  "", "borrar"),
]

# ------------------------------------------------- historial de copiado
# Filas a la vista en el panel de super + v. Seis caben de sobra en
# WIN_H y son las que de verdad se recuerdan; para mas abajo esta
# escribir dos letras y filtrar.
PP_FILAS = 6
# Lineas del destacado: lo mismo que el dictado, y por el mismo motivo.
# A partir de tres deja de ser un vistazo y se vuelve un documento; y lo
# que no cabe se lee mejor pegandolo que ahi.
PP_LINEAS = 3
G_CLIP   = ""

# Monoespaciada para lo que ES codigo: una ruta, un comando, un color.
# No es decoracion: en proporcional, l y 1 o O y 0 se confunden justo
# en lo unico que hay que leer con precision.
F_MONO   = ("Iosevka Nerd Font", "normal", 21)

# Que clase de cosa es cada linea: glifo y etiqueta. Saberlo de un
# vistazo es la diferencia entre leer la lista entera y encontrar lo
# que buscas.
PP_TIPOS = {
    "url":    ("", "URL"),
    "correo": ("", "Correo"),
    "ruta":   ("", "Ruta"),
    "color":  ("", "Color"),
    "cmd":    ("", "Comando"),
    "numero": ("", "Número"),
    "codigo": ("", "C\u00f3digo"),
    "lineas": ("", "Varias lineas"),
    "texto":  ("", "Texto"),
}
PP_MONO = ("ruta", "cmd", "codigo", "color", "numero")
# Chincheta de lo fijado. Rellena y en azul: es lo unico de la
# lista que has decidido tu, el resto llega solo.
G_PIN   = ""

# Panel de wifi. El ancho es fijo y no "lo que midan las redes": con
# filas de ancho variable, el realce del raton cambiaba de tamano al
# moverse entre ellas y la lista quedaba desalineada por la derecha.
#
# Y el aire va DENTRO de la fila, no entre filas: separandolas tanto
# como el relleno que llevan dentro, cada una parecia una tarjeta
# suelta en vez de una lista.
WIFI_PADX  = 16
WIFI_PADY  = 12
WIFI_GAP   = 2

# Muelle del nivel de volumen y brillo. Con un punto de rebote: sin el
# la barra llegaba y se paraba en seco, y lo que se pedia era que se
# notase el movimiento. El rebote es pequeno a proposito --esto sigue
# siendo un mando y no una entrada en escena-, y al 100% ni se ve
# porque la barra esta topada.
# Elegidos midiendo, no a ojo: con esto la barra se pasa un 3,7% del
# valor y vuelve, y acaba en 0,37 s. Con 0,38/0,80 el rebote era del
# 0,4% --no se veia- y tardaba 0,53.
SP_NIVEL_RESP = 0.30
SP_NIVEL_DAMP = 0.62

# Cuanto puede encoger el contenido mientras la isla crece hacia su
# tamano. Por debajo de esto no baja: un texto al 40% no se lee, y lo
# que se quiere es que acompane a la forma, no que desaparezca.
ENCAJE_MIN = 0.62

# Ojo abierto y tachado, para ver u ocultar la contrasena del wifi.
G_OJO    = ""
G_OJO_NO = ""

# Muelle de las cifras que ruedan (reloj, volumen, brillo, bateria).
# Rapido y sin rebote: un digito que se pasa y vuelve no se lee como un
# reloj de aletas, se lee como un fallo.
SP_ROLL_RESP = 0.44
SP_ROLL_DAMP = 1.0

# ---------------------------------------------------------------------
# El panel del reloj: calendario, cronometro, temporizador y pomodoro.
#
# El tamano del panel lo pone el calendario (calendario.ANCHO y ALTO);
# este es el ancho de los mandos de las otras tres, que van centrados.
# ---------------------------------------------------------------------
REL_ANCHO = 520
REL_GAP   = 14
REL_CELDA = (REL_ANCHO - 3 * REL_GAP) // 4
REL_BTN_H = 68
REL_PRE   = (REL_ANCHO - 4 * REL_GAP) // 5   # cinco atajos de minutos
REL_PRE_H = 58
REL_BARRA = 10
REL_RADIO = 20        # esquinas de los mandos: capsula, no circulo

# (clave, nombre del icono, etiqueta). El orden es el de la barra.
REL_TABS = (
    ("cal",   "cal",   "Calendario"),
    ("crono", "crono", "Cron\u00f3metro"),
    ("temp",  "temp",  "Temporizador"),
    ("pomo",  "pomo",  "Pomodoro"),
)

# Las cifras grandes; las centesimas van a menos de la mitad, porque son
# el dato que NO se lee, solo se ve correr.
F_CRONO = ("Inter Display", "light", 120)
F_CENT  = ("Inter Display", "light", 52)

# El color dice en que fase va el pomodoro sin tener que leer: azul es
# trabajar, verde es parar. Es el mismo criterio que el resto de la
# isla, donde el verde solo aparece cuando significa algo.
POMO_COL = {"trabajo": ACCENT, "corto": GREEN, "largo": GREEN}

# ---------------------------------------------------------------------
# El panel de la bateria: el tiempo que queda, la grafica y el perfil.
# ---------------------------------------------------------------------
BAT_ANCHO    = 700
BAT_HORAS    = 12       # lo que abarca la grafica
BAT_GRAF_H   = 170
BAT_PERFIL_H = 76
BAT_PERFIL_SEP = 12
F_BAT_HORA   = ("Inter", "medium", 18)
F_BAT_DATO   = ("Inter Display", "semibold", 28)
BAT_FICHA_W  = 178      # lo que sale al senalar la grafica
BAT_FICHA_H  = 76
F_BAT_PERFIL = ("Inter", "semibold", 22)
F_BAT_LEMA   = ("Inter", "medium", 17)
# modo: fondo, tinta y que hace
BAT_PERFIL = {
    "auto":                (ACCENT, FG, "Sigue al cargador"),
    "performance":         (ORANGE, ISLAND, "Al m\u00e1ximo, gaste lo que gaste"),
    "balance_performance": (FG, ISLAND, "Potencia cuando hace falta"),
    "balance_power":       (GREEN, ISLAND, "Estira la bater\u00eda"),
}

# El del wifi mide de ancho lo mismo que el de la bateria.
WIFI_SEG    = 120       # segundos que abarca la grafica
WIFI_GRAF_H = 160
WIFI_RED_H  = 58
WIFI_HUECO  = 12
F_WIFI_RED  = ("Inter", "medium", 21)

# ---------------------------------------------------------------------
# Resplandor.
#
# El notch es negro opaco sobre un fondo cualquiera, asi que la unica
# forma que tiene de decir DE QUIEN es lo que esta enseñando, antes de
# que leas nada, es la luz que echa por los bordes. El color sale del
# propio icono --el favicon del servicio, la caratula del disco, el
# logo de la IA-, no de una tabla: es el mismo gesto que hace un
# televisor con la luz de detras.
#
# Se genera a 1/GLOW_ESC y se estira al pintarlo: el estirado ES el
# desenfoque, y sale gratis porque lo hace el filtro bilineal al
# escalar. Hacerlo a tamano real pediria un desenfoque de verdad, que
# cairo no tiene.
# ---------------------------------------------------------------------
GLOW       = True
GLOW_A     = 0.62     # opacidad del resplandor ya desplegado
GLOW_M     = 84       # cuanto se derrama fuera de la isla
GLOW_CAPAS = 20       # capas concentricas que forman la caida
# Como se reparten esas capas. A 1 van a distancias iguales y el halo
# sale como una nube uniforme; por encima se amontonan junto al cuerpo,
# que es como cae la luz de verdad: un nucleo denso pegado al borde y
# una cola larga y tenue.
GLOW_CURVA = 1.8
GLOW_ESC   = 8        # 1/8 del tamano al generarlo
# En reposo se apaga del todo: la hora y la bateria no son de nadie, y
# un notch que brilla siempre deja de decir nada al brillar.
SP_GLOW_RESP = 0.55
SP_GLOW_DAMP = 1.0
# Lo que tarda el color en viajar de uno a otro cuando se encadenan dos
# avisos. Por segundo, no por fotograma: a 120 Hz un paso fijo iria al
# doble de velocidad que a 60.
GLOW_LERP  = 7.0

# Color de marca de cada IA, para el dictado. Aqui SI hace falta tabla:
# los logos de icons/ son siluetas de un solo color (simple-icons), asi
# que no hay color que sacarles.
IA_COLOR = {
    "claude": (0.851, 0.467, 0.341),   # #D97757
    "codex":  (0.063, 0.639, 0.498),   # #10A37F
    "gemini": (0.557, 0.459, 0.698),   # #8E75B2
}


# ---------------------------------------------------------------------
# Lo que el lanzador sabe hacer ademas de abrir programas.
#
# Un cronometro no es un .desktop: buscarlo por su nombre no encontraba
# nada, y el unico sitio donde estaba era un icono del propio notch que
# hay que saber que existe. Esto lo pone donde la gente busca las
# cosas, que es escribiendo su nombre.
#
# (clave, titulo, palabras por las que se encuentra, icono)
# ---------------------------------------------------------------------
ACCIONES = (
    ("sistema", "Sistema",
     "sistema carga cpu memoria temperatura sensores rendimiento", "cpu"),
    ("crono", "Cron\u00f3metro", "cronometro crono tiempo stopwatch medir",
     "crono"),
    ("temp", "Temporizador", "temporizador timer cuenta atras alarma minutos",
     "temp"),
    ("pomo", "Pomodoro", "pomodoro tomate concentracion tanda trabajo",
     "pomo"),
    ("cal", "Calendario", "calendario mes fecha dias agenda", "cal"),
    ("emoji", "Emoji", "emoji emojis iconos caritas simbolos", "emoji"),
    ("portapapeles", "Portapapeles",
     "portapapeles copiado historial clipboard pegar", "clip"),
)

# Lo que dice el subtitulo de cada una, que es lo que va a pasar al
# pulsar Intro y no una descripcion de lo que es.
ACCION_SUB = {
    "sistema": "Carga, temperatura y memoria",
    "crono": "Empieza a contar",
    "temp":  "Elige cu\u00e1nto",
    "pomo":  "Empieza la tanda",
    "cal":   "Abre el mes",
    "emoji": "Abre el selector",
    "portapapeles": "Lo \u00faltimo que has copiado",
}

# El resplandor de DENTRO: medio radial estirado pegado al canto de
# abajo del notch. Es el que se ve siempre, porque esta sobre el
# cuerpo negro y no depende del fondo de escritorio que tengas.
#
# El tamano va en fracciones de la isla, no en pixeles: asi la elipse
# tiene la misma forma en una pildora de 300 y en una tarjeta de 900, y
# una sola textura por color vale para las dos.
GLOW_IN_A  = 0.21     # opacidad en el centro
GLOW_IN_RX = 0.90     # radio horizontal, en anchos de isla
GLOW_IN_RY = 1.10     # radio vertical, en altos de isla
# Tope del alto de la luz, este en pixeles. Un panel alto --el lanzador
# son 500 px- tiene la misma forma que una tarjeta, asi que sin tope la
# elipse se estiraria de canto a canto y teñiria el panel entero en vez
# de entrar por uno de ellos.
GLOW_IN_MAXH = 180
# De que canto sale la luz. Abajo: arriba el notch esta pegado al borde
# de la pantalla y la luz muere contra un canto recto, mientras que
# abajo monta sobre las dos esquinas redondeadas. A False vuelve arriba.
GLOW_IN_ABAJO = True

# El halo de FUERA (el que se derrama sobre el escritorio). Apagado por
# defecto: es otro efecto distinto, y los dos a la vez se pisan.
GLOW_HALO  = False

# Latido del resplandor. Lento y poco profundo: es una respiracion, no
# un intermitente. Solo late lo que AVISA --un aviso, el dictado, la
# musica-; el lanzador no, porque una luz parpadeando al lado del texto
# que estas escribiendo es justo lo contrario de ayudar.
GLOW_PULSO      = 0.38    # cuanto baja la luz en lo mas bajo del ciclo
GLOW_PULSO_S    = 2.6     # segundos por respiracion
GLOW_PULSO_CRECE = 0.07   # y crece un pelo al encenderse, como el aire
# Pasos por segundo del latido cuando no se mueve nada mas. Es una
# rampa de opacidad, no un movimiento: a 30 se ve igual que a 120 y
# cuesta la cuarta parte.
GLOW_PULSO_FPS  = 30.0

# Notificaciones con botones. Dos como mucho: son una tarjeta que se va
# sola en cinco segundos, no un dialogo, y con tres la isla se pone mas
# ancha que la pantalla util.
NOTI_BOTONES = 2
# Acciones que NO se pintan. Chrome mete una rueda de ajustes en toda
# notificacion web: no es una decision tuya sobre el aviso, es el cajon
# de sastre de siempre, y en una tarjeta que dura cinco segundos ocupa
# sitio para algo que nadie pulsa. Los ajustes del sitio estan en el
# navegador, que es donde se buscan.
NOTI_ACC_FUERA = ("settings", "preferences", "config", "configuracion",
                  "configuraci\u00f3n")

# El avatar de una notificacion. Grande: es la cara de quien escribe y
# es lo primero que se mira. La tarjeta mide H_CARD (112), asi que 72
# deja 20 de aire arriba y abajo.
NOTI_AVATAR = 72
NOTI_CAMPO   = 320    # ancho del campo de respuesta
NOTI_BARRA   = 300    # ancho de la barra de progreso de un aviso
G_SEND       = ""

# ---------------------------------------------------------------------
# Carga de la maquina.
#
# El indicador de reposo es una grafica diminuta, sin numeros: lo que
# se mira de reojo no es "47%", es si la cosa viene subiendo. El numero
# esta a un clic.
# ---------------------------------------------------------------------
# El anillo doble del notch: fuera el procesador, dentro la memoria.
# 24 y no 20 porque el notch mide 34 de alto y el anillo tiene que
# respirar; 3,2 de grosor es lo mas fino que sigue leyendose a un metro
# de la pantalla, que es desde donde se mira esto.
CARGA_D      = 36
CARGA_GROSOR = 4.2
CARGA_HUECO  = 3.0
# Memoria a partir de la cual la columna se pone en rojo. Por debajo es
# un dato; por encima es el aviso de que la maquina va a empezar a
# tirar de intercambio, que es de donde salen los tirones.
MEM_AVISO = 0.92
SIS_ANCHO = 520       # panel
SIS_CHISPA_W = 200
SIS_CHISPA_H = 40
SIS_BARRA = 10
SIS_COL_W = 7         # barra de cada nucleo
SIS_COL_GAP = 4
SIS_COL_H = 34

# Grados a partir de los cuales la temperatura deja de ser un dato y
# pasa a ser un aviso. Un portatil a 85 esta trabajando; a 95 esta
# estrangulandose.
TEMP_TIBIO = 85
TEMP_ARDE  = 95
G_CPU = ""

# Milisegundos entre fotogramas cuando lo unico que se mueve es una
# animacion lenta: un latido, una barra indeterminada, el rayo del
# cargador. A 30 pasos por segundo se ven exactamente igual que a 120 y
# el bucle hace la cuarta parte de vueltas. Los muelles no entran aqui:
# un tiron en un muelle se ve.
MS_LENTO = 33

# Paneles cuyo contenido depende de por donde anda el raton. El resto
# no se reconstruye al moverlo: su realce lo pinta el rectangulo que se
# desliza, que lee sus muelles en vivo.
PANELES_HOVER = ("launcher", "emoji", "portapapeles",
                 "wallpaper", "hack-sel")

# Con que rapidez lo pintado alcanza a lo medido. Es una persecucion
# por segundo, no por fotograma: a 8 el valor nuevo esta puesto en algo
# menos de medio segundo, que es justo lo que tarda en llegar el
# siguiente con el panel abierto.
CARGA_SUAVE = 8.0

# Suelo de la escala de las graficas de red y disco. Sin el, el ruido
# de fondo --unos kilobytes de nada- llenaria la grafica entera y
# parecaria que esta pasando algo.
SIS_RED_MIN   = 64 * 1024        # 64 kB/s
SIS_DISCO_MIN = 512 * 1024       # 512 kB/s
SIS_CHISPA_W2 = 120              # las graficas pequeñas de red y disco
SIS_CHISPA_H2 = 22

# ---------------------------------------------------------------------
# Selector de fondos (alt+1).
#
# Cuatro por fila y dos filas: ocho a la vista. Con mas columnas la
# miniatura baja de 150 px de ancho y deja de verse QUE foto es, que es
# lo unico que se le pide a esta rejilla.
# ---------------------------------------------------------------------
WALL_COLS  = 4
WALL_FILAS = 2
# El señalado se ve GRANDE y los demas encogidos y atenuados: con todas
# las casillas iguales, la unica diferencia era el realce de debajo y
# sobre una foto clara no se encontraba. El tamaño si se ve de lejos.
WALL_TH_SEL  = 100                             # alto del señalado
WALL_TH_H    = 78                              # alto del resto
WALL_TH_SEL_W = int(WALL_TH_SEL * 16 / 9)      # 177
WALL_TH_W     = int(WALL_TH_H * 16 / 9)        # 138
WALL_TH_ALFA  = 0.55                           # los no señalados
WALL_CELDA_W = WALL_TH_SEL_W + 8
WALL_CELDA_H = WALL_TH_SEL + 20
WALL_ANCHO = WALL_COLS * WALL_CELDA_W


# ---------------------------------------------------------------------
# Dock: la fila de aplicaciones
#
# El dock en reposo lleva los iconos en el centro, el reloj a la
# izquierda y el estado a la derecha. Todo lo demas (tarjetas, paneles)
# es identico al notch, solo que cuelga del borde de abajo.
# ---------------------------------------------------------------------
DK_ICONO    = 76      # lado del icono en reposo
DK_LUPA     = 1.38    # cuanto crece el que esta bajo el raton (1 = nada)
DK_ALCANCE  = 2.3     # hasta cuantos iconos de distancia llega la lupa
DK_HUECO    = 16      # separacion entre iconos
DK_SUP      = 15
DK_INF      = 23      # aqui dentro va la marca de "abierta"
DK_NOMBRE_H   = 46    # la pildora con el nombre, sobre el icono
DK_NOMBRE_SEP = 26    # y su distancia a la barra (cabe la lupa)
DK_SEP      = 26      # hueco del separador fijas | abiertas
DK_GRUPO    = 34      # aire entre los iconos y los lados
DK_SALTO    = 26      # bote del icono al lanzar
DK_SALTO_S  = 8       # deja de botar aunque no haya salido ventana
DK_MENU_W   = 460
DK_MENU_MAX = 7       # ventanas listadas como mucho
H_DOCK      = DK_SUP + DK_ICONO + DK_INF
# Todo lo que se abre flota encima de la barra, que no se mueve.
FLOTA_SEP   = 7       # aire entre el panel y la barra
FLOTA_R     = 38      # esquinas del panel
FLOTA_BORDE = 0.10    # filo claro: negro sobre fondo oscuro no se ve
EST_PX      = 34      # iconos de estado, a la derecha
F_TECLADO   = ("Inter", "semibold", 25)   # "ES", entre ellos
EST_SEP     = 26      # y el aire entre ellos
FLOTA_SUBE  = 22      # lo que sube al aparecer
AVISO_W     = 1500    # ventana de los avisos, arriba y centrada
AVISO_H     = 460

# El recuadro del centro (volumen, brillo, cargador). El desenfoque de
# detras lo pone picom; aqui solo va el velo.
HUD_LADO  = 360
HUD_R     = 44        # esquinas
HUD_MARGEN = 40       # cuanto mira alrededor para desenfocar
HUD_GRANO  = 14       # menos = mas borroso
HUD_ENTRA  = 0.26     # periodo del fundido al aparecer
HUD_SALE   = 0.50     # y al irse, mas lento
HUD_FONDO = (0.10, 0.10, 0.11, 0.58)
F_HUD_TEC = ("Inter Display", "semibold", 104)   # siglas del teclado
F_HUD     = ("Iosevka Nerd Font", "normal", 128)
