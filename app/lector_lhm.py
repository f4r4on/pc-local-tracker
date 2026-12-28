"""Proceso aparte que lee LibreHardwareMonitor y escribe una linea JSON por lectura.

Va separado para que, si un sensor o controlador falla, el panel siga vivo.
Termina solo cuando el panel se cierra (se corta la entrada estandar).
"""
import json
import os
import sys
import threading
import time

CARPETA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lhm")
PAUSA = 2.0
TIPOS = {"Temperature", "Fan", "Power"}
TIPOS_GPU = TIPOS | {"Load", "Clock", "SmallData", "Control"}   # SmallData = memoria, en MB


def emitir(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def vigilar_padre():
    sys.stdin.read()
    os._exit(0)


def main():
    threading.Thread(target=vigilar_padre, daemon=True).start()
    dll = os.path.join(CARPETA, "LibreHardwareMonitorLib.dll")
    if not os.path.exists(dll):
        emitir({"error": "Falta LibreHardwareMonitor. Vuelve a instalar el panel."})
        return
    from pythonnet import load
    load("netfx")
    import clr
    sys.path.append(CARPETA)
    clr.AddReference(dll)
    from LibreHardwareMonitor import Hardware

    pc = Hardware.Computer()
    pc.IsCpuEnabled = pc.IsGpuEnabled = pc.IsMotherboardEnabled = True
    pc.Open()

    def recorrer(hw, salida):
        hw.Update()
        for s in hw.Sensors:
            tipo = str(s.SensorType)
            if tipo in TIPOS and s.Value is not None:
                salida.append([str(hw.HardwareType), tipo, str(s.Name), round(float(s.Value), 1)])
        for sub in hw.SubHardware:
            recorrer(sub, salida)

    def grafica(hw):
        """Todo lo que da una tarjeta grafica (ya actualizada), de cualquier marca."""
        datos = {}
        for s in hw.Sensors:
            tipo = str(s.SensorType)
            if tipo in TIPOS_GPU and s.Value is not None:
                datos.setdefault(f"{tipo}/{s.Name}", round(float(s.Value), 1))
        return {"marca": str(hw.HardwareType), "nombre": str(hw.Name), "datos": datos}

    while True:
        inicio = time.monotonic()
        salida, gpus = [], []
        for hw in pc.Hardware:
            try:
                recorrer(hw, salida)
                if str(hw.HardwareType).startswith("Gpu"):
                    gpus.append(grafica(hw))
            except Exception as e:  # un dispositivo que falla no detiene al resto
                print(f"{hw.Name}: {e}", file=sys.stderr)
        emitir({"sensores": salida, "gpus": gpus})
        time.sleep(max(0.2, PAUSA - (time.monotonic() - inicio)))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        emitir({"error": f"LibreHardwareMonitor no pudo iniciarse: {e}"})
        sys.exit(1)
