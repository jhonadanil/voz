# Voz Off Recorder CLI

Graba voces en off desde la terminal, con el guion en pantalla.

- Onda de audio en vivo y medidor de nivel.
- Guion `.txt` o `.md`; el párrafo bajo el ratón se resalta.
- Guarda en WAV (48 kHz, 24 bits) y crea una copia `_limpio` con menos ruido y el volumen ajustado para YouTube (-14 LUFS).
- Colores Catppuccin Mocha.

## Instalar

Necesitas [uv](https://docs.astral.sh/uv/getting-started/installation/). El mismo comando sirve en PowerShell, CMD, bash y zsh:

```sh
uv tool install --python 3.13 git+https://github.com/jhonadanil/voz
```

Si después no se encuentra el comando `voz`, ejecuta `uv tool update-shell` y abre otra terminal.

Además:

| Sistema | Qué instalar |
|---|---|
| Windows | `winget install Gyan.FFmpeg` |
| macOS | `brew install ffmpeg` |
| Debian / Ubuntu | `sudo apt install ffmpeg libportaudio2` |

FFmpeg solo hace falta para la copia `_limpio`.

El comando para abrirla es `voz`.

Actualizar: `uv tool upgrade voz-off-recorder-cli`. Desinstalar: `uv tool uninstall voz-off-recorder-cli`.

Si la instalaste cuando el paquete se llamaba `voz`, ejecuta `uv tool uninstall voz` y vuelve a instalar.

## Usar

```sh
voz                              # abre el menú
voz intro video 3                # pone nombre a las tomas
voz -g guion.md -o ./voces       # elige guion y carpeta
voz mics                         # lista los micrófonos
voz --crudo                      # sin copia limpia
```

| Dónde | Tecla | Acción |
|---|---|---|
| Menú | `g` / `c` | Elegir guion / carpeta |
| Menú | `m` / `l` | Cambiar de micro / activar limpieza |
| Menú | `x` | Quitar el guion |
| Menú | `Enter` | Grabar |
| Menú | `q` | Salir |
| Grabando | `Enter` | Guardar |
| Grabando | `d` | Descartar |
| Grabando | `espacio` | Pausar o seguir grabando |
| Siempre | `↑` `↓`, `AvPág`, `RePág`, rueda | Mover el guion |

Por defecto las tomas van a `Videos/VozEnOff` en tu carpeta de usuario. Tus preferencias se guardan en `~/.voz.json`.

Se graba la primera entrada del dispositivo (la entrada 1 en una interfaz de audio).

## Terminales

La onda en píxeles usa Sixel y se ve en **Windows Terminal 1.22 o posterior**. En las demás terminales se muestra como una línea de barras.

El ratón depende de que la terminal lo admita. En una ventana antigua de Git Bash (mintty) usa `winpty voz`.

## Desarrollo

```sh
uv run voz.py
uv run --with . python tests/probar.py   # prueba sin micrófono
```

## Licencia

[MIT](LICENSE)
