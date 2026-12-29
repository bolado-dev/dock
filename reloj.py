# -*- coding: utf-8 -*-
"""El reloj de la barra: la hora en una matriz de puntos, y nada mas.

La fecha esta en el calendario, que se abre al pulsarlo.
"""
import theme as T

PASO, PUNTO = 7.6, 6.4      # de centro a centro, y diametro

# Cinco columnas por siete filas; cada byte es una fila.
CIFRAS = {"0": "0e11111111110e", "1": "040c040404040e", "2": "0e11010204081f",
          "3": "1f02040201110e", "4": "02060a121f0202", "5": "1f101e0101110e",
          "6": "0608101e11110e", "7": "1f010204080808", "8": "0e11110e11110e",
          "9": "0e11110f01020c"}


class Puntos(object):
    def __init__(self, t, paso=PASO, punto=PUNTO, color=T.FG):
        self.paso, self.punto, self.color = paso, punto, color
        self.on, x = [], 0
        for c in t:
            if c == ":":
                self.on += [(x, 2), (x, 4)]
                x += 2
                continue
            for f, v in enumerate(bytes.fromhex(CIFRAS[c])):
                self.on += [(x + j, f) for j in range(5) if v >> (4 - j) & 1]
            x += 6
        self.cols = x - 1

    def size(self, cr):
        return self.paso * self.cols, self.paso * 7

    def draw(self, cr, x, cy, a):
        p, y = self.paso, cy - self.paso * 3
        for c, f in self.on:
            cr.new_sub_path()
            cr.arc(x + p * (c + .5), y + p * f, self.punto / 2.0, 0, 6.2832)
        cr.set_source_rgba(*self.color, a)
        cr.fill()
