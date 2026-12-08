# /// script
# requires-python = ">=3.11"
# dependencies = ["numpy", "rich", "sounddevice>=0.5", "soundfile"]
# ///
"""Voz Off Recorder CLI: graba voces en off desde la terminal, con el guion en pantalla."""

import argparse
import json
import os
import queue
import re
import subprocess
import sys
import textwrap
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import numpy as np
import sounddevice as sd
import soundfile as sf
from rich.console import Console, Group
from rich.live import Live
from rich.text import Text

from terminal import Entrada

NOMBRE = "voz off recorder cli"
# Logo de la pantalla de inicio, al estilo del panel de LazyVim.
LOGO = (
    "██╗   ██╗ ██████╗ ███████╗    ██████╗ ███████╗███████╗",
    "██║   ██║██╔═══██╗╚══███╔╝   ██╔═══██╗██╔════╝██╔════╝",
    "██║   ██║██║   ██║  ███╔╝    ██║   ██║█████╗  █████╗  ",
    "╚██╗ ██╔╝██║   ██║ ███╔╝     ██║   ██║██╔══╝  ██╔══╝  ",
    " ╚████╔╝ ╚██████╔╝███████╗   ╚██████╔╝██║     ██║     ",
    "  ╚═══╝   ╚═════╝ ╚══════╝    ╚═════╝ ╚═╝     ╚═╝     ",
)
CARPETA = Path.home() / "Videos" / "VozEnOff"
CONFIG = Path.home() / ".voz.json"
FRECUENCIA = 48000
COLUMNA = FRECUENCIA // 120  # muestras por barra: la pantalla enseña unos 6 s
FILAS_ONDA = 4
GANANCIA_ONDA = 1.8  # solo para dibujar; no cambia el audio
CELDA = (10, 20)  # píxeles por carácter en los gráficos Sixel de Windows Terminal
# Quita retumbe, reduce ruido de fondo y ajusta el volumen para YouTube (-14 LUFS).
FILTROS = "highpass=f=80,afftdn=nf=-25,loudnorm=I=-14:TP=-1.5:LRA=11"

# Catppuccin Mocha. Mauve como acento; rojo, amarillo y verde solo para estado.
TEXTO, SUBTEXTO, APAGADO, LINEA = "#cdd6f4", "#a6adc8", "#6c7086", "#45475a"
MAUVE, ROJO, AMARILLO, VERDE = "#cba6f7", "#f38ba8", "#f9e2af", "#a6e3a1"
COLOR_ONDA = MAUVE
LECTURA = "#7f849c"  # guion sin el ratón encima
FILA_GUION = 4  # primera fila del guion en pantalla
MOVIMIENTOS = ("arriba", "abajo", "repag", "avpag", "rueda_arriba", "rueda_abajo")


def api_de_audio():
    """WASAPI en Windows (si no, cada micro sale cuatro veces); la del sistema en el resto."""
    apis = sd.query_hostapis()
    for n, api in enumerate(apis):
        if "WASAPI" in api["name"]:
            return n, api
    n = max(0, sd.default.hostapi)
    return n, apis[n]


def microfonos():
    api = api_de_audio()[0]
    return [(i, d) for i, d in enumerate(sd.query_devices())
            if d["max_input_channels"] > 0 and d["hostapi"] == api]


def leer_config():
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def leer_guion(ruta):
    """Texto plano del guion, sin las marcas de Markdown."""
    datos = Path(ruta).read_bytes()
    try:
        texto = datos.decode("utf-8-sig")
    except UnicodeDecodeError:
        texto = datos.decode("cp1252", errors="replace")
    if Path(ruta).suffix.lower() == ".md":
        texto = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", texto)
        texto = re.sub(r"(?m)^\s{0,3}(#{1,6}|>)\s*", "", texto)
        texto = re.sub(r"\*\*|__|`|(?<!\w)[*_]|[*_](?!\w)", "", texto)
    return texto.strip()


def partir(texto, ancho):
    """Líneas ajustadas al ancho como (línea, número de párrafo)."""
    lineas, parrafo = [], 0
    for original in texto.splitlines():
        if original.strip():
            lineas += [(trozo, parrafo) for trozo in textwrap.wrap(original, ancho)]
        else:
            lineas.append(("", None))
            parrafo += 1
    return lineas


def dialogo(tipo, inicial):
    """Ventana del sistema para elegir archivo o carpeta. None si se cancela."""
    import tkinter
    from tkinter import filedialog

    raiz = tkinter.Tk()
    raiz.withdraw()
    raiz.attributes("-topmost", True)
    try:
        if tipo == "guion":
            elegido = filedialog.askopenfilename(
                parent=raiz, title="Elige tu guion", initialdir=inicial,
                filetypes=[("Guiones", "*.txt *.md"), ("Todos", "*.*")])
        else:
            elegido = filedialog.askdirectory(
                parent=raiz, title="Dónde guardar la voz", initialdir=inicial)
    finally:
        raiz.destroy()
    return Path(elegido) if elegido else None


def hay_ventanas():
    try:
        import tkinter

        tkinter.Tk().destroy()
    except Exception:  # sin tkinter o sin entorno gráfico
        return False
    return True


def ruta_nueva(carpeta, nombre):
    """Nombre con fecha; nunca pisa un archivo existente."""
    carpeta.mkdir(parents=True, exist_ok=True)
    base = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    limpio = re.sub(r'[<>:"/\\|?*]+', "", nombre).strip().replace(" ", "-")
    if limpio:
        base += f"_{limpio}"
    ruta, n = carpeta / f"{base}.wav", 2
    while ruta.exists():
        ruta, n = carpeta / f"{base}_{n}.wav", n + 1
    return ruta


def limpiar(ruta):
    salida = ruta.with_name(f"{ruta.stem}_limpio.wav")
    subprocess.run(
        ["ffmpeg", "-v", "error", "-n", "-i", str(ruta), "-af", FILTROS,
         "-ar", str(FRECUENCIA), "-c:a", "pcm_s24le", str(salida)],
        check=True, capture_output=True,
    )
    return salida


def imagen_onda(picos, ancho, alto):
    """Máscara de píxeles: una barra de 1 px por pico, como la onda de Riff."""
    valores = np.zeros(ancho)
    recientes = list(picos)[-ancho:]
    if recientes:
        valores[-len(recientes):] = recientes
    centro = alto / 2
    # Escala lineal, para que los picos destaquen sobre el resto.
    media = np.maximum(0.5, np.clip(valores * GANANCIA_ONDA, 0, 1) * (centro - 1))
    distancia = np.abs(np.arange(alto) + 0.5 - centro)
    return distancia[:, None] <= media[None, :]


def sixel(mascara, color):
    """Convierte la máscara en una imagen Sixel con el fondo transparente."""
    alto, ancho = mascara.shape
    r, g, b = (round(int(color[i:i + 2], 16) * 100 / 255) for i in (1, 3, 5))
    partes = [f'\x1bP0;1;0q"1;1;{ancho};{alto}#1;2;{r};{g};{b}#1']
    for y in range(0, alto, 6):
        banda = mascara[y:y + 6]
        pesos = 1 << np.arange(len(banda))[:, None]
        codigos = (banda * pesos).sum(axis=0) + 63
        for grupo in re.finditer(r"(.)\1*", "".join(map(chr, codigos)), re.S):
            largo = len(grupo[0])
            partes.append(f"!{largo}{grupo[1]}" if largo > 3 else grupo[0])
        if y + 6 < alto:
            partes.append("-")
    partes.append("\x1b\\")
    return "".join(partes)


class Voz:
    def __init__(self, args, consola):
        self.consola = consola
        self.graficos = "WT_SESSION" in os.environ  # Windows Terminal
        config = leer_config()
        self.nombre = " ".join(args.nombre)
        self.carpeta = Path(args.carpeta or config.get("carpeta") or CARPETA).expanduser().resolve()
        self.limpia = False if args.crudo else config.get("limpiar", True)
        self.aviso, self.color_aviso = "", APAGADO
        self.linea = 0
        self.ver_guion = False
        self.raton = None
        self.entrada = None
        self.guion, self.texto = None, ""
        guion = args.guion or config.get("guion")
        if guion:
            self.cargar(Path(guion).expanduser().resolve())

        self.micros = microfonos()
        if not self.micros:
            sys.exit("No encuentro ningún micrófono.")
        nombres = [d["name"] for _, d in self.micros]
        if args.mic is not None:
            if not 1 <= args.mic <= len(nombres):
                sys.exit(f"No existe el micro {args.mic}. Mira la lista con: voz mics")
            self.micro = args.mic - 1
        elif config.get("micro") in nombres:
            self.micro = nombres.index(config["micro"])
        else:
            predeterminado = api_de_audio()[1]["default_input_device"]
            self.micro = next(
                (n for n, (i, _) in enumerate(self.micros) if i == predeterminado), 0)

    # ---- estado ---------------------------------------------------------

    def avisar(self, texto, color=APAGADO):
        self.aviso, self.color_aviso = texto, color

    def cargar(self, ruta):
        try:
            self.texto = leer_guion(ruta)
        except OSError:
            self.avisar(f"No puedo abrir el guion: {ruta}", ROJO)
            return
        self.guion, self.linea = ruta, 0

    def recordar(self):
        datos = {
            "micro": self.micros[self.micro][1]["name"],
            "carpeta": str(self.carpeta),
            "guion": str(self.guion) if self.guion else None,
            "limpiar": self.limpia,
        }
        CONFIG.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- pantalla -------------------------------------------------------

    def medidas(self):
        ancho, alto = self.consola.size
        util = max(20, min(72, ancho - 6))
        return util, max(3, alto - 9), max(0, (ancho - util) // 2)

    def mover(self, tecla):
        util, alto, _ = self.medidas()
        total = len(partir(self.texto, util))
        paso = {"arriba": -1, "abajo": 1, "repag": -alto // 2, "avpag": alto // 2,
                "rueda_arriba": -2, "rueda_abajo": 2}.get(tecla, 0)
        self.linea = max(0, min(self.linea + paso, max(0, total - 1)))

    def pantalla(self, estado, derecha, cuerpo, pie, alto=None):
        util, completo, margen = self.medidas()
        alto = alto or completo

        def fila(contenido=""):
            t = contenido if isinstance(contenido, Text) else Text(contenido)
            t.truncate(util, overflow="ellipsis")
            return Text(" " * margen) + t

        # En ventanas estrechas se acorta el nombre para no tapar el cronómetro.
        cabe = len(NOMBRE) + len(estado[0]) + len(derecha) + 3 <= util
        cabecera = Text.assemble((NOMBRE if cabe else "voz", f"bold {MAUVE}"), "  ", estado)
        cabecera.append(" " * max(1, util - cabecera.cell_len - len(derecha)))
        cabecera.append(derecha, APAGADO)
        cuerpo = (cuerpo + [Text()] * alto)[:alto]
        regla = Text("─" * util, LINEA)
        return Group(*map(fila, [Text(), cabecera, regla, Text(), *cuerpo, Text(), regla, *pie]))

    def cuerpo_guion(self, alto=None):
        util, completo, margen = self.medidas()
        alto = alto or completo
        lineas = partir(self.texto, util)
        if not lineas:
            return [Text("Sin guion. Pulsa g antes de grabar para elegir uno.", APAGADO)]
        visibles = lineas[self.linea:self.linea + alto]
        encima = None
        if self.raton:
            x, y = self.raton
            fila = y - FILA_GUION
            if margen <= x < margen + util and 0 <= fila < len(visibles):
                encima = visibles[fila][1]
        return [Text(linea, f"bold {TEXTO}" if encima is not None and n == encima
                     else LECTURA) for linea, n in visibles]

    @staticmethod
    def atajos(*pares):
        t = Text()
        for tecla, accion in pares:
            t.append(tecla, MAUVE)
            t.append(f" {accion}   ", APAGADO)
        return t

    def logo(self, libres):
        """El nombre en grande y centrado; nada si la ventana es pequeña."""
        util = self.medidas()[0]
        ancho = len(LOGO[0])
        if util < ancho or libres < len(LOGO) + 2:
            return []
        filas = [Text(" " * ((util - ancho) // 2) + linea, MAUVE) for linea in LOGO]
        subtitulo = "R E C O R D E R   C L I".center(util).rstrip()
        hueco = [Text()] * (2 if libres >= len(LOGO) + 4 else 1)
        return [*filas, *hueco[1:], Text(subtitulo, SUBTEXTO), *hueco]

    def inicio(self):
        def opcion(tecla, etiqueta, valor, color=TEXTO):
            return Text.assemble((f"{tecla}  ", MAUVE), (f"{etiqueta:<12}", SUBTEXTO), (valor, color))

        util = self.medidas()[0]

        def corta(ruta):
            s, hueco = str(ruta), util - 15
            return s if len(s) <= hueco else "…" + s[-(hueco - 1):]

        cuerpo = [
            opcion("g", "guion", corta(self.guion) if self.guion else "ninguno",
                   TEXTO if self.guion else APAGADO),
            Text(),
            opcion("c", "guardar en", corta(self.carpeta)),
            Text(),
            opcion("m", "micro", self.micros[self.micro][1]["name"]),
            Text(),
            opcion("l", "limpieza", "sí" if self.limpia else "no"),
        ]
        pie = [Text(self.aviso, self.color_aviso),
               self.atajos(("enter", "grabar"), ("↑↓", "ver guion"), ("x", "quitar guion"), ("q", "salir"))]
        if self.ver_guion:
            cuerpo = self.cuerpo_guion()
            pie[1] = self.atajos(("enter", "grabar"), ("esc", "menú"), ("q", "salir"))
        else:
            cuerpo = self.logo(self.medidas()[1] - len(cuerpo)) + cuerpo
        return self.pantalla(("listo", SUBTEXTO), "", cuerpo, pie)

    def onda_texto(self, onda, pausado):
        """Respaldo para terminales sin gráficos: una sola línea de barras."""
        util = self.medidas()[0]
        picos = list(onda)
        grupos = [max(picos[max(0, i - 6):i], default=0) for i in range(len(picos), 0, -6)]
        grupos = grupos[:util][::-1]
        barras = "".join(" ▁▂▃▄▅▆▇█"[round(min(1, p) ** 0.7 * 8)] for p in grupos)
        return Text(barras.rjust(util), APAGADO if pausado else COLOR_ONDA)

    def mostrar(self, live, pausado, segundos, db, satura, onda):
        """Dibuja la pantalla de grabación y, encima, la onda en píxeles."""
        pantalla = self.grabando(pausado, segundos, db, satura, onda)
        if not self.graficos:
            live.update(pantalla, refresh=True)
            return
        util, _, margen = self.medidas()
        mascara = imagen_onda(onda, util * CELDA[0], FILAS_ONDA * CELDA[1])
        imagen = sixel(mascara, APAGADO if pausado else COLOR_ONDA)
        salida = self.consola.file
        salida.write("\x1b[?2026h")  # se pinta todo de golpe, sin parpadeo
        live.update(pantalla, refresh=True)
        salida.write(f"\x1b[{self.alto_guion() + 7};{margen + 1}H{imagen}\x1b[?2026l")
        salida.flush()

    def alto_guion(self):
        """Líneas de guion en la pantalla de grabación."""
        return max(3, self.medidas()[1] - FILAS_ONDA - 1)

    @staticmethod
    def botones(*pares):
        t = Text()
        for tecla, accion in pares:
            t.append(f" {tecla} ", f"bold #1e1e2e on {MAUVE}")
            t.append(f" {accion} ", f"{TEXTO} on #313244")
            t.append("   ")
        return t

    def grabando(self, pausado, segundos, db, satura, onda=()):
        minutos, resto = divmod(int(segundos), 60)
        estado = ("‖ pausa" if pausado else "● rec", AMARILLO if pausado else ROJO)
        nivel = Text(f"{db:5.1f} dB", SUBTEXTO)
        if satura:
            nivel.append("  satura", ROJO)
        # Con gráficos se dejan las filas libres para la imagen.
        hueco = [Text()] * FILAS_ONDA
        if not self.graficos:
            hueco[FILAS_ONDA // 2] = self.onda_texto(onda, pausado)
        pie = [
            *hueco,
            nivel,
            Text(),
            self.botones(("enter", "guardar"), ("d", "descartar"),
                         ("espacio", "seguir grabando" if pausado else "pausa")),
        ]
        derecha = f"↑↓ o rueda: guion    {minutos:02}:{resto:02}"
        alto = self.alto_guion()
        return self.pantalla(estado, derecha, self.cuerpo_guion(alto), pie, alto)

    # ---- grabación ------------------------------------------------------

    def toma(self, live, ruta):
        """Graba una toma. Devuelve 'guardar' o 'descartar'."""
        indice, info = self.micros[self.micro]
        cola = queue.Queue()
        onda = deque(maxlen=72 * CELDA[0])  # el ancho máximo de la pantalla
        pendiente = [np.zeros(0, dtype="float32")]
        pausado, muestras, satura, pico, dibujado = False, 0, False, 0.0, 0.0

        def recibir(datos, frames, tiempo, estado):
            cola.put(datos[:, 0].copy())

        with sf.SoundFile(ruta, "w", FRECUENCIA, 1, "PCM_24") as archivo, sd.InputStream(
            device=indice,
            samplerate=FRECUENCIA,
            channels=min(info["max_input_channels"], 2),  # se guarda la entrada 1
            dtype="float32",
            callback=recibir,
            extra_settings=sd.WasapiSettings(auto_convert=True) if os.name == "nt" else None,
        ) as flujo:
            def volcar():
                nonlocal muestras, satura, pico
                while not cola.empty():
                    bloque = cola.get()
                    nivel = float(np.max(np.abs(bloque)))
                    pico = max(pico, nivel)
                    if not pausado:
                        archivo.write(bloque)
                        muestras += len(bloque)
                        satura = satura or nivel >= 0.99
                        # Una columna de la onda por cada COLUMNA muestras.
                        resto = np.concatenate((pendiente[0], bloque))
                        while len(resto) >= COLUMNA:
                            onda.append(float(np.max(np.abs(resto[:COLUMNA]))))
                            resto = resto[COLUMNA:]
                        pendiente[0] = resto

            resultado = None
            try:
                while resultado is None:
                    while resultado is None and (tecla := self.entrada.leer()) is not None:
                        if isinstance(tecla, tuple):
                            self.raton = tecla[1:]
                        elif tecla == "\r":
                            resultado = "guardar"
                        elif tecla == "d":
                            resultado = "descartar"
                        elif tecla == " ":
                            volcar()
                            pausado = not pausado
                        else:
                            self.mover(tecla)
                    volcar()
                    if time.monotonic() - dibujado >= 0.05:
                        db = 20 * np.log10(max(pico, 1e-6))
                        self.mostrar(live, pausado, muestras / FRECUENCIA, db, satura, onda)
                        pico, dibujado = 0.0, time.monotonic()
                    time.sleep(0.01)
            except KeyboardInterrupt:
                resultado = "guardar"
            flujo.stop()
            volcar()  # que no se pierda la última sílaba
        return resultado

    def grabar(self, live):
        nombre = self.nombre or (self.guion.stem if self.guion else "")
        comienzo = self.linea
        try:
            ruta = ruta_nueva(self.carpeta, nombre)
            if self.toma(live, ruta) == "descartar":
                ruta.unlink()  # solo la toma que se acaba de crear
                self.linea = comienzo
                self.avisar("Toma descartada.")
                return
        except (OSError, sd.PortAudioError, sf.LibsndfileError) as error:
            self.avisar(f"Error al grabar: {error}", ROJO)
            return
        self.ver_guion = bool(self.guion and self.linea)
        self.avisar(f"Guardado: {ruta.name}", VERDE)
        if self.limpia:
            self.avisar(f"Guardado: {ruta.name}  ·  limpiando…", VERDE)
            live.update(self.inicio(), refresh=True)
            try:
                limpiar(ruta)
                self.avisar(f"Guardado: {ruta.name}  (+ _limpio)", VERDE)
            except (OSError, subprocess.CalledProcessError):
                self.avisar(f"Guardado {ruta.name}, pero falló la limpieza.", AMARILLO)

    # ---- bucle principal ------------------------------------------------

    def ejecutar(self):
        with Entrada() as self.entrada, Live(console=self.consola, screen=True,
                                             auto_refresh=False) as live:
            while True:
                live.update(self.inicio(), refresh=True)
                while (tecla := self.entrada.leer()) is None:
                    size = self.consola.size
                    time.sleep(0.03)
                    if self.consola.size != size:
                        live.update(self.inicio(), refresh=True)
                if isinstance(tecla, tuple):
                    self.raton = tecla[1:]
                    while isinstance(siguiente := self.entrada.leer(), tuple):
                        self.raton = siguiente[1:]
                    if siguiente is None:
                        continue
                    tecla = siguiente
                if tecla == "q":
                    return
                if tecla == "\r":
                    self.recordar()
                    self.grabar(live)
                    continue
                if tecla in ("g", "c") and not hay_ventanas():
                    self.avisar("No puedo abrir ventanas aquí. Usa: voz -g guion.md -o carpeta", AMARILLO)
                elif tecla == "g":
                    elegido = dialogo("guion", self.guion.parent if self.guion else Path.home())
                    if elegido:
                        self.avisar("")
                        self.cargar(elegido)
                elif tecla == "c":
                    elegida = dialogo("carpeta", self.carpeta if self.carpeta.exists() else Path.home())
                    if elegida:
                        self.carpeta = elegida
                elif tecla == "m":
                    self.micro = (self.micro + 1) % len(self.micros)
                elif tecla == "l":
                    self.limpia = not self.limpia
                elif tecla == "x":
                    self.guion, self.texto, self.linea = None, "", 0
                    self.ver_guion = False
                elif tecla == "\x1b":
                    self.ver_guion = False
                    continue
                else:
                    if tecla in MOVIMIENTOS:
                        self.ver_guion = bool(self.guion)
                        self.mover(tecla)
                    continue
                self.recordar()


def main():
    p = argparse.ArgumentParser(prog="voz", description="Voz Off Recorder CLI: graba voces en off.")
    p.add_argument("nombre", nargs="*", help="nombre de la toma; 'mics' lista los micrófonos")
    p.add_argument("-g", "--guion", help="archivo .txt o .md con el guion")
    p.add_argument("-o", "--carpeta", help="carpeta donde guardar la voz")
    p.add_argument("-m", "--mic", type=int, help="número de micro")
    p.add_argument("-c", "--crudo", action="store_true", help="no crear la versión limpia")
    args = p.parse_args()

    if args.nombre == ["mics"]:
        for n, (_, d) in enumerate(microfonos(), 1):
            print(f"{n}. {d['name']}")
        return

    try:
        Voz(args, Console()).ejecutar()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
