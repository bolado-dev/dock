<h1 align="center">dock</h1>

<p align="center">
  Un dock para bspwm con todo lo que hacía <a href="https://github.com/bolado-dev/island">island</a>:
  tus aplicaciones, el estado del equipo y lo que está pasando, en una barra que se esconde sola.
</p>

<p align="center">
  <img alt="estado" src="https://img.shields.io/badge/estado-alpha-orange">
  <img alt="licencia" src="https://img.shields.io/badge/licencia-MIT-blue">
  <img alt="python" src="https://img.shields.io/badge/python-3.9%2B-3776ab">
  <img alt="x11" src="https://img.shields.io/badge/X11-bspwm-333">
</p>

<p align="center">
  <img src="docs/hero.jpg" alt="El dock abajo con el calendario abierto encima: el día en grande a la izquierda y el mes a la derecha" width="900">
</p>

## De dónde sale

Es la continuación de [island](https://github.com/bolado-dev/island), un notch que colgaba del borde
de arriba, y conserva su historial de commits. El motor es el mismo: una ventana transparente, cairo y
muelles en vez de curvas. Lo que cambia es la forma:

| | island | dock |
|---|---|---|
| Sitio | Arriba, un notch | Abajo, una barra |
| Aplicaciones | No | Fijas y abiertas, con lupa |
| Paneles | El notch crece | Flotan encima de la barra |
| Volumen y brillo | En el notch | En el centro de la pantalla |
| Avisos y reproductor | En el notch | Siguen saliendo arriba |

Los dos no van a la vez: usa uno u otro.

## Qué hace

<p align="center">
  <img src="docs/barra.png" alt="La barra: reloj de puntos, aplicaciones, escritorios, carga, volumen, wifi, batería y apagado" width="820">
</p>

- **Aplicaciones.** Las que fijas y las que tienes abiertas. Clic para abrir o ir a la ventana, clic
  central para abrir otra y clic derecho para el menú, donde también se fijan.
- **Se esconde.** Las ventanas usan la pantalla entera; la barra sale al llevar el ratón al borde de abajo.
- **Reloj.** La hora en una matriz de puntos. Al pulsarla: calendario, cronómetro, temporizador y pomodoro.
- **Escritorios** de bspwm, **volumen**, **wifi**, **batería** (si el equipo tiene), **carga** del equipo y **apagado**, cada uno con su panel.
- **Distribución de teclado.** `alt + shift` pasa a la siguiente y la enseña en el centro de la pantalla. Las siglas
  de la barra dicen cuál está puesta, y también se cambia pulsándolas.
- **Se adapta a la pantalla.** Barra, paneles, avisos y letras crecen o encogen con la resolución.
- **Notificaciones.** Es el servidor de notificaciones del escritorio: avatares, botones y respuesta sin salir del aviso.
- **Reproductor.** Sale solo cuando lo que suena no es la ventana que tienes delante.
- **Con el teclado:** lanzador con calculadora, emoji, portapapeles y fondos de pantalla.
- **Capturas** con selector propio y **dictado** por voz con whisper.cpp, sin salir de tu equipo.

<p align="center">
  <img src="docs/aviso.png" alt="Una notificación de Discord colgando del borde superior" width="560">
  <br><br>
  <img src="docs/crono.png" alt="El panel del reloj en la pestaña del cronómetro" width="640">
</p>

## Instalación

Hacen falta Python 3.9+, GTK 3, PyGObject y un compositor (picom, por ejemplo) para la transparencia:

```sh
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-rsvg-2.0 picom
git clone https://github.com/bolado-dev/dock ~/.config/dock
~/.config/dock/fetch-icons.sh
```

La carpeta tiene que ser `~/.config/dock`. Las letras son **Inter** e **Inter Display**, y los iconos de los
paneles, los de **Iosevka Nerd Font**.

En tu `bspwmrc`:

```sh
~/.config/dock/launch.sh &
```

`launch.sh` lo levanta si se cae y no deja que haya dos. Si usabas dunst u otro servidor de notificaciones,
quítalo del arranque.

Los atajos, en tu `sxhkdrc`:

```
super + d
	~/.config/dock/dock-send panel --target launcher

super + period
	~/.config/dock/dock-send panel --target emoji

super + v
	~/.config/dock/dock-send panel --target portapapeles

super + space
	~/.config/dock/dictado.py start

@super + space
	~/.config/dock/dictado.py stop

@Print
	~/.config/dock/captura.py select
```

Si cambias la tecla de un panel, cámbiala también en `PANEL_TECLA` (`config.py`), o no se cerrará al repetirla.

Opcionales, según lo que quieras que funcione: `playerctl`, `nmcli`, `wpctl`, `xclip`, `xdotool`, `scrot`,
`unicode-data` con `fonts-noto-color-emoji`, y whisper.cpp para el dictado. El
[README de island](https://github.com/bolado-dev/island#instalación) explica cada uno con detalle, y vale igual aquí.

Volumen y brillo se enseñan cuando se lo dices, desde el script que ya uses para esas teclas:

```sh
~/.config/dock/dock-send volume --value 45
~/.config/dock/dock-send brightness --value 80
```

## Configuración

- `config.py`: lo que cambia de un equipo a otro. Bloqueo, terminal, interfaces de red, tiempos del pomodoro.
  Las distribuciones de teclado van en `TECLADOS` (de serie, inglés de EE. UU. y español) y su atajo en
  `TECLADO_ATAJO`. Con una sola distribución, el dock no toca el teclado.
- `theme.py`: el aspecto. Colores, tamaños, letras y la respuesta de la barra al ratón (`HOVER_BARRA`).
  El tamaño sale de la resolución; para fijarlo a mano, `ESCALA` (1 es el de una pantalla de 2880x1800).

El rincón de Hack The Box (`hacking.py`) necesita una orden `hack` que no está en este repo. Sin ella no
aparece nada, y el resto funciona igual.

## Limitaciones

- Con varios monitores sale solo en el principal (`xrandr --output ... --primary`).
- Solo X11 y bspwm.
- La interfaz está en español.
- El selector de fondos espera un script propio en `~/.config/bin/wallpaper.sh` (`WALL_SCRIPT` en `config.py`).

## Licencia

MIT.
