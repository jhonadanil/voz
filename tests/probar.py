"""Prueba sin micrófono: audio, teclas y ratón simulados."""

import argparse
import io
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf
from rich.console import Console

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import terminal
import voz


class Flujo:
    def __init__(self, callback, **opciones):
        self.callback = callback

    def __enter__(self):
        t = np.arange(48000) / 48000
        onda = (0.2 * np.sin(2 * np.pi * 220 * t)).astype("float32")
        self.callback(onda[:, None], len(t), None, None)
        return self

    def stop(self):
        pass

    def __exit__(self, *error):
        return False


class Teclas:
    def __init__(self, *eventos):
        self.eventos = list(eventos)

    def leer(self):
        return self.eventos.pop(0) if self.eventos else None


class Pantalla:
    def update(self, contenido, refresh):
        pass


assert terminal.interpretar("d \n\x1b[A\x1b[6~\x1b")[0] == ["d", " ", "\r", "arriba", "avpag", "\x1b"]
assert terminal.interpretar("\x1b[<35;10;5M\x1b[<65;1;1M")[0] == [("raton", 9, 4), "rueda_abajo"]
assert terminal.interpretar("\x1b[<35;1") == ([], "\x1b[<35;1")

carpeta = Path(tempfile.mkdtemp())
guion = carpeta / "guion.md"
guion.write_text("# Intro\n\nHola, **bienvenidos**.\n\nSegundo párrafo.\n", encoding="utf-8")
voz.CONFIG = carpeta / "config.json"
voz.sd.InputStream = Flujo
voz.microfonos = lambda: [(0, {"name": "Micro de prueba", "max_input_channels": 1})]
voz.api_de_audio = lambda: (0, {"default_input_device": 0})
args = argparse.Namespace(nombre=[], guion=str(guion), carpeta=str(carpeta / "tomas"),
                          mic=None, crudo=True)
app = voz.Voz(args, Console(file=io.StringIO(), width=84, height=24, force_terminal=True))


def estilos():
    return {t.plain: str(t.style) for t in app.cuerpo_guion()}


def inicio():
    with app.consola.capture() as captura:
        app.consola.print(app.inicio())
    return captura.get()


assert voz.LOGO[0] in inicio() and "micro" in inicio() and "salir" in inicio()
app.consola.width = 50
assert voz.LOGO[0] not in inicio(), "en ventanas estrechas no hay logo"
app.consola.width = 84

assert not any("bold" in e for e in estilos().values()), "sin ratón no se resalta nada"
margen = app.medidas()[2]
app.raton = (margen + 1, voz.FILA_GUION + 2)
assert [t for t, e in estilos().items() if "bold" in e] == ["Hola, bienvenidos."]

app.entrada = Teclas(("raton", margen, voz.FILA_GUION), " ", " ", "rueda_abajo", "\r")
app.grabar(Pantalla())
tomas = list((carpeta / "tomas").glob("*.wav"))
assert len(tomas) == 1 and sf.info(tomas[0]).subtype == "PCM_24", app.aviso
assert app.linea == 2

app.entrada = Teclas("d")
app.grabar(Pantalla())
assert list((carpeta / "tomas").glob("*.wav")) == tomas

for graficos in (True, False):
    app.graficos = graficos
    app.mostrar(Pantalla(), False, 1, -12.0, False, [0.1, 0.5])

imagen = voz.sixel(voz.imagen_onda([0.5] * 20, 40, 40), voz.COLOR_ONDA)
assert imagen.startswith("\x1bP0;1;0q") and "#0" not in imagen, "el fondo debe ser transparente"
print("Todo correcto en", sys.platform)
