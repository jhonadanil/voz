"""Teclado y ratón en Windows, macOS y Linux, sin dependencias.

`with Entrada() as entrada: entrada.leer()` devuelve None si no hay nada, o:
- una tecla: "d", " ", "\\r", "\\x1b", "arriba", "abajo", "repag", "avpag"
- la rueda: "rueda_arriba", "rueda_abajo"
- el puntero: ("raton", columna, fila), empezando en 0
"""

import os
import re
import sys
from collections import deque

SECUENCIAS = {"\x1b[A": "arriba", "\x1b[B": "abajo", "\x1bOA": "arriba", "\x1bOB": "abajo",
              "\x1b[5~": "repag", "\x1b[6~": "avpag"}
RATON = re.compile(r"\x1b\[<(\d+);(\d+);(\d+)[Mm]")
CSI = re.compile(r"\x1b(\[[0-9;<?]*[ -/]*[@-~]|O[A-Za-z])")


def interpretar(texto):
    """Convierte lo que manda una terminal en eventos. Devuelve (eventos, resto)."""
    eventos = []
    while texto:
        if raton := RATON.match(texto):
            boton, x, y = map(int, raton.groups())
            if boton & 64:
                eventos.append("rueda_abajo" if boton & 1 else "rueda_arriba")
            else:
                eventos.append(("raton", x - 1, y - 1))
            texto = texto[raton.end():]
        elif secuencia := CSI.match(texto):
            if secuencia[0] in SECUENCIAS:
                eventos.append(SECUENCIAS[secuencia[0]])
            texto = texto[secuencia.end():]
        elif texto.startswith(("\x1b[", "\x1bO")):
            break  # secuencia a medias: se completa en la siguiente lectura
        else:
            letra, texto = texto[0], texto[1:]
            eventos.append("\r" if letra == "\n" else letra.lower())
    return eventos, texto


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    class _Tecla(ctypes.Structure):
        _fields_ = [("pulsada", wintypes.BOOL), ("repeticiones", wintypes.WORD),
                    ("codigo", wintypes.WORD), ("scan", wintypes.WORD),
                    ("letra", wintypes.WCHAR), ("control", wintypes.DWORD)]

    class _Raton(ctypes.Structure):
        _fields_ = [("x", wintypes.SHORT), ("y", wintypes.SHORT), ("botones", wintypes.DWORD),
                    ("control", wintypes.DWORD), ("tipo", wintypes.DWORD)]

    class _Union(ctypes.Union):
        _fields_ = [("tecla", _Tecla), ("raton", _Raton)]

    class _Registro(ctypes.Structure):
        _fields_ = [("clase", wintypes.WORD), ("evento", _Union)]

    _CODIGOS = {0x26: "arriba", 0x28: "abajo", 0x21: "repag", 0x22: "avpag",
                0x0D: "\r", 0x1B: "\x1b"}

    class Entrada:
        def __enter__(self):
            self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            self.kernel.GetStdHandle.restype = wintypes.HANDLE
            self.consola = wintypes.HANDLE(self.kernel.GetStdHandle(-10))
            self.modo = wintypes.DWORD()
            if not self.kernel.GetConsoleMode(self.consola, ctypes.byref(self.modo)):
                sys.exit("voz necesita una terminal interactiva (en Git Bash antiguo usa: winpty voz).")
            # Activa el ratón y quita "edición rápida", eco, línea y entrada VT.
            nuevo = (self.modo.value | 0x10 | 0x80) & ~(0x02 | 0x04 | 0x40 | 0x200)
            self.kernel.SetConsoleMode(self.consola, nuevo)
            self.cola = deque()
            return self

        def __exit__(self, *error):
            self.kernel.SetConsoleMode(self.consola, self.modo.value | 0x80)
            return False

        def leer(self):
            pendientes = wintypes.DWORD()
            while not self.cola:
                self.kernel.GetNumberOfConsoleInputEvents(self.consola, ctypes.byref(pendientes))
                if not pendientes.value:
                    return None
                registro, leidos = _Registro(), wintypes.DWORD()
                self.kernel.ReadConsoleInputW(self.consola, ctypes.byref(registro), 1,
                                              ctypes.byref(leidos))
                if registro.clase == 1 and registro.evento.tecla.pulsada:
                    tecla = registro.evento.tecla
                    if tecla.codigo in _CODIGOS:
                        self.cola.append(_CODIGOS[tecla.codigo])
                    elif tecla.letra >= " ":
                        self.cola.append(tecla.letra.lower())
                elif registro.clase == 2:
                    raton = registro.evento.raton
                    if raton.tipo == 4:  # rueda: el signo va en la parte alta
                        self.cola.append("rueda_abajo" if raton.botones >> 31 else "rueda_arriba")
                    else:
                        self.cola.append(("raton", raton.x, raton.y))
            return self.cola.popleft()

else:
    import select
    import termios
    import tty

    class Entrada:
        def __enter__(self):
            if not sys.stdin.isatty():
                sys.exit("voz necesita una terminal interactiva.")
            self.fd = sys.stdin.fileno()
            self.modo = termios.tcgetattr(self.fd)
            tty.setcbreak(self.fd)
            sys.__stdout__.write("\x1b[?1003h\x1b[?1006h")  # informar del ratón
            sys.__stdout__.flush()
            self.cola, self.resto = deque(), ""
            return self

        def __exit__(self, *error):
            sys.__stdout__.write("\x1b[?1006l\x1b[?1003l")
            sys.__stdout__.flush()
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.modo)
            return False

        def leer(self):
            while select.select([self.fd], [], [], 0)[0]:
                datos = os.read(self.fd, 1024)
                if not datos:
                    break
                eventos, self.resto = interpretar(self.resto + datos.decode("utf-8", "ignore"))
                self.cola.extend(eventos)
            return self.cola.popleft() if self.cola else None
