# PC Local Tracker

Programa para Windows y Mac que vigila el equipo en tiempo real: procesador, gráfica, memoria, discos, internet, dispositivos, juegos (FPS y horas), descargas, procesos y consumo eléctrico estimado. Recopila los datos en segundo plano y se ve en el navegador, solo desde el propio equipo (`127.0.0.1`). Solo lee datos: no cierra programas ni cambia ajustes.

- **Cómo se usa:** [guía de Windows](GUIA.md) y [guía de Mac](GUIA-MAC.md)
- **Requisitos en Windows:** Windows 10 u 11 de 64 bits. Lee gráficas NVIDIA, AMD e Intel; cada modelo ofrece unos datos distintos.
- **Requisitos en Mac:** chip Apple (M1 o posterior) y macOS 13 o posterior. No mide los FPS, porque macOS no lo permite.

## Descargarlo
- **Windows:** el `.exe` de la [última versión](https://github.com/f4r4on/pc-local-tracker/releases/latest). Al abrirlo, Windows puede mostrar una ventana azul («Windows protegió su PC»), porque el programa no lleva firma digital: pulsa **Más información > Ejecutar de todas formas**. Descárgalo solo desde esta página.
- **Mac:** el `.dmg` de la [última versión](https://github.com/f4r4on/pc-local-tracker/releases/latest). La primera vez hay que permitirlo en Ajustes del Sistema; los pasos están en la [guía de Mac](GUIA-MAC.md).

## Crear el instalador de Windows
Hace falta Python 3.10 o posterior, de [python.org](https://www.python.org/downloads/), y no tener el programa ya instalado.

1. Abre `iniciar.bat` una vez. Descarga lo necesario y abre el panel. Después, cierra su ventana.
2. En PowerShell, dentro de esta carpeta:
   ```powershell
   powershell -ExecutionPolicy Bypass -File instalador\construir.ps1
   ```
3. Abre `Instalar PC Local Tracker.exe`, que aparecerá en esta carpeta.

## Crear el instalador de Mac
En un Mac con chip Apple y las herramientas de Xcode (`xcode-select --install`), dentro de esta carpeta:
```bash
bash instalador/mac/construir.sh
```
Crea `PC Local Tracker para Mac.dmg`. También lo hace GitHub al subir cambios a la rama `mac`: lo prueba y deja el resultado en la rama `mac-resultado`.

## Qué hay en cada carpeta
| Carpeta | Contenido |
|---|---|
| `app` | El panel: `servidor.py` (FastAPI), los lectores de datos (`windows.py` y `mac.py`) y `panel.html` |
| `licencias` | Los textos de licencia de los programas de otros autores que se incluyen |
| `instalador` | El icono junto al reloj, el instalador y el guion que los crea. En `mac`, lo mismo para Mac |

El historial, los programas descargados y el instalador no se guardan en el repositorio.

## Usa
[LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) (temperaturas y ventiladores en Windows), [macmon](https://github.com/vladkens/macmon) (lo mismo en Mac), [PresentMon](https://github.com/GameTechDev/PresentMon) (FPS), [FastAPI](https://fastapi.tiangolo.com/), [psutil](https://github.com/giampaolo/psutil) y, opcionalmente, [PawnIO](https://pawnio.eu). Las licencias están en la carpeta [licencias](licencias/LEEME.txt).
