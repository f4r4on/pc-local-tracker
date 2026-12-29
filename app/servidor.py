"""PC Local Tracker: servidor local. Solo escucha en 127.0.0.1 y solo lee datos."""
import asyncio
import ctypes
import json
import os
import re
import sys
import threading
import urllib.request
import webbrowser
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response

from historial import RANGOS, Historial
from recolector import Recolector
from velocidad import TestVelocidad

MAC = sys.platform == "darwin"
AQUI = os.path.dirname(os.path.abspath(__file__))
PUERTO = int(os.environ.get("PANEL_PUERTO", "8765"))
DATOS = os.environ.get("PANEL_DATOS", os.path.join(os.path.dirname(AQUI), "datos"))
FONDO = "--fondo" in sys.argv   # lo abre PCLocalTracker.exe: sin ventana, y se cierra al cortarse la entrada estandar
URL = f"http://127.0.0.1:{PUERTO}"
HOSTS = {f"127.0.0.1:{PUERTO}", f"localhost:{PUERTO}"}
ORIGENES = {f"http://{h}" for h in HOSTS}
CLAVE = re.compile(r"^(cpu|cpu_temp|cpu_w|gpu|gpu_temp|gpu_w|ram|vram|bajada|subida|ping|perdida|disco_[rwt]:[0-9a-f]{10})$")
DIA = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")



def _version():
    """La escribe el instalador en version.txt; al abrirlo desde el codigo se lee de Comun.cs."""
    for ruta, patron in ((os.path.join(AQUI, "version.txt"), r"([0-9.]+)"),
                         (os.path.join(os.path.dirname(AQUI), "instalador", "Comun.cs"), r'Version = "([0-9.]+)"')):
        try:
            with open(ruta, encoding="utf-8-sig") as f:
                if m := re.search(patron, f.read()):
                    return m[1]
        except OSError:
            pass
    return None


historial = recolector = velocidad = None
nuevo = None      # avisa a los navegadores conectados
mensaje = "{}"


notificados = set()


def _notificar(e):
    """Pasa a PCLocalTracker.exe los avisos nuevos para que Windows los muestre aunque no haya navegador."""
    lista = [("aviso", a["id"], a["mensaje"]) for a in e["avisos"] if not a["quitado"]]
    lista += [("aviso", n["id"], n["mensaje"]) for n in e["noticias"]]
    lista += [("alarma", f"{a['id']}-{a['desde']}", a["nombre"]) for a in (e["alarmas"] or {}).get("sonando", [])]
    for tipo, id_, texto in lista:
        if (tipo, id_) not in notificados:
            notificados.add((tipo, id_))
            print(f"{tipo}\t{' '.join(str(texto).split())}", flush=True)


async def _difundir():
    global mensaje
    ultimo = None
    while True:
        await asyncio.sleep(0.25)
        e = recolector.estado
        if e and e["ts"] != ultimo:
            ultimo = e["ts"]
            mensaje = json.dumps(e, ensure_ascii=False)
            if FONDO:
                _notificar(e)
            async with nuevo:
                nuevo.notify_all()


@asynccontextmanager
async def vida(_):
    global historial, recolector, velocidad, nuevo
    os.makedirs(DATOS, exist_ok=True)
    historial = Historial(os.path.join(DATOS, "historial.db"))
    velocidad = TestVelocidad(historial)
    recolector = Recolector(historial)
    recolector.velocidad = velocidad
    recolector.sistema["fondo"] = FONDO
    recolector.sistema["version"] = _version()
    nuevo = asyncio.Condition()
    recolector.iniciar()
    tarea = asyncio.create_task(_difundir())
    if not FONDO and os.environ.get("PANEL_SIN_NAVEGADOR") != "1":
        threading.Timer(1, webbrowser.open, (URL,)).start()
    yield
    tarea.cancel()
    await asyncio.to_thread(recolector.detener)


app = FastAPI(lifespan=vida, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def solo_este_pc(request: Request, seguir):
    # Impide que una pagina web cualquiera lea el panel a traves de tu navegador.
    if request.headers.get("host") not in HOSTS:
        return JSONResponse({"detail": "Acceso no permitido"}, 403)
    if request.method != "GET" and request.headers.get("origin") not in ORIGENES:
        return JSONResponse({"detail": "Acceso no permitido"}, 403)
    r = await seguir(request)
    r.headers["Cache-Control"] = "no-store"
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; "
        f"connect-src 'self' ws://127.0.0.1:{PUERTO} ws://localhost:{PUERTO}; frame-ancestors 'none'")
    return r


@app.websocket("/ws")
async def ws(s: WebSocket):
    if s.headers.get("host") not in HOSTS or s.headers.get("origin") not in ORIGENES:
        await s.close(1008)
        return
    await s.accept()
    try:
        await s.send_text(mensaje)
        while True:
            async with nuevo:
                await nuevo.wait()
            await s.send_text(mensaje)
    except (WebSocketDisconnect, RuntimeError):
        pass


@app.get("/")
def inicio():
    return FileResponse(os.path.join(AQUI, "panel.html"))


@app.get("/api/salud")
def salud():
    return {"panel": "panel-pc"}


@app.get("/api/reciente")
def reciente():
    return list(recolector.reciente)


@app.get("/api/historial")
def ver_historial(claves: str, rango: str = "1h"):
    lista = claves.split(",")
    if rango not in RANGOS or len(lista) > 30 or not all(CLAVE.match(c) for c in lista):
        raise HTTPException(400, "Consulta no válida")
    return historial.serie(lista, rango)


@app.get("/api/consumo")
def consumo():
    return historial.consumo()


@app.get("/api/velocidad")
def ver_velocidad():
    return historial.velocidades()


@app.post("/api/velocidad")
def iniciar_velocidad():
    if not velocidad.iniciar():
        raise HTTPException(409, "Ya hay un test en marcha")
    return {"ok": True}


@app.get("/api/juegos")
def juegos():
    grandes = {p[0] for p in list(recolector.procesos.actuales.values()) if p[2] > 20e6}
    return {"reciente": recolector.juegos.recientes(), "partidas": historial.partidas(),
            "extra": sorted(historial.juegos_extra), "programas": sorted(grandes, key=str.lower)}


@app.post("/api/juegos")
def marcar_juego(d: dict):
    exe = d.get("exe")
    if not isinstance(exe, str) or not re.fullmatch(r'[^\\/:*?"<>|]{1,120}', exe):
        raise HTTPException(400, "Nombre de programa no válido")
    historial.marcar_juego(exe.lower(), bool(d.get("activo")))
    recolector.juegos.t_conocidos = -1e9  # se aplica en la proxima lectura
    return {"ok": True}


@app.get("/api/descargas")
def descargas():
    return historial.descargas()


@app.get("/api/cambios")
def cambios():
    return historial.cambios()


@app.post("/api/lan")
def buscar_lan():
    if not recolector.lan.buscar(recolector.red_nombre, recolector.router):
        raise HTTPException(409, "Ya se está buscando")
    return {"ok": True}


@app.get("/api/avisos")
def avisos():
    return historial.avisos()


@app.post("/api/avisos")
def quitar_avisos(d: dict):
    ids = d.get("ids")
    if not isinstance(ids, list) or len(ids) > 100 or not all(type(i) is int and 0 < i < 2**53 for i in ids):
        raise HTTPException(400, "Aviso no válido")
    recolector.quitar_avisos(ids, bool(d.get("quitado")))
    return {"ok": True}


@app.post("/api/alarmas")
def alarmas(d: dict):
    try:
        recolector.alarmas.accion(d)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@app.get("/api/horas")
def horas(desde: str = ""):
    return historial.horas_juego(desde)


@app.get("/api/calculadora")
def calculos():
    return historial.calculos()


@app.post("/api/calculadora")
def cambiar_calculos(d: dict):
    if d.get("accion") == "borrar":
        if not DIA.fullmatch(str(d.get("dia"))):
            raise HTTPException(400, "Día no válido")
        historial.borrar_calculos(d["dia"])
    else:
        o, r = d.get("operacion"), d.get("resultado")
        if not all(isinstance(x, str) and 0 < len(x) <= 20000 and x.isprintable() for x in (o, r)):
            raise HTTPException(400, "Operación no válida")
        historial.anotar_calculo(o, r)
    return historial.calculos()


@app.get("/api/calculadora/txt")
def exportar_calculos(dia: str, decimal: str = ","):
    texto = DIA.fullmatch(dia) and historial.calculos_txt(dia, "." if decimal == "." else ",")
    if not texto:
        raise HTTPException(404, "No hay operaciones de ese día")
    return Response(texto.encode("utf-8-sig"), media_type="text/plain; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="Calculadora {dia}.txt"'})


@app.get("/api/energia")
def energia(desde: str = ""):
    if not recolector.energia:
        raise HTTPException(503, recolector.errores.get("energia", "No disponible"))
    if desde and not DIA.fullmatch(desde):
        raise HTTPException(400, "Fecha no válida")
    return recolector.energia.dias(desde)


@app.get("/api/energia/dia")
def energia_dia(dia: str):
    if not recolector.energia or not DIA.fullmatch(dia):
        raise HTTPException(400, "Fecha no válida")
    try:
        return recolector.energia.dia(dia)
    except ValueError:
        raise HTTPException(400, "Fecha no válida")


@app.post("/api/energia")
def ajustar_energia(d: dict):
    if not recolector.energia:
        raise HTTPException(503, "No disponible")
    try:
        recolector.energia.cambiar(d, d.get("todo") is True)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return recolector.energia.dias()


@app.get("/api/ajustes")
def ajustes():
    return historial.ajustes


@app.post("/api/ajustes")
def guardar_ajustes(nuevos: dict):
    try:
        return historial.cambiar_ajustes(nuevos)
    except ValueError as e:
        raise HTTPException(400, str(e))


def _al_cerrar_ventana(evento):
    """Cerrar la ventana negra (o apagar el PC): guarda lo pendiente y detiene los lectores."""
    if evento in (2, 5, 6) and recolector:
        recolector.detener()
    return 0


def _ya_abierto():
    try:
        with urllib.request.urlopen(URL + "/api/salud", timeout=2) as r:
            return json.load(r).get("panel") == "panel-pc"
    except Exception:
        return False


def _en_fondo():
    os.makedirs(DATOS, exist_ok=True)
    registro = os.path.join(DATOS, "panel.log")
    grande = os.path.exists(registro) and os.path.getsize(registro) > 1_000_000
    sys.stderr = open(registro, "w" if grande else "a", encoding="utf-8", buffering=1)
    sys.stdout.reconfigure(encoding="utf-8")
    if _ya_abierto():
        sys.exit(3)
    servidor = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PUERTO, log_level="warning",
                                             access_log=False, timeout_graceful_shutdown=2))

    def vigilar():
        sys.stdin.read()
        servidor.should_exit = True
    threading.Thread(target=vigilar, daemon=True).start()
    servidor.run()
    sys.exit(0 if servidor.started else 1)


if __name__ == "__main__":
    if FONDO:
        _en_fondo()
    if _ya_abierto():
        print("El panel ya estaba abierto. Abriendo el navegador...")
        webbrowser.open(URL)
        sys.exit(0)
    print(f"Panel en marcha: {URL}\nDeja esta ventana abierta (puedes minimizarla). Para cerrar el panel, ciérrala.")
    if not MAC:
        al_cerrar = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)(_al_cerrar_ventana)   # debe seguir viva
        ctypes.windll.kernel32.SetConsoleCtrlHandler(al_cerrar, 1)
    uvicorn.run(app, host="127.0.0.1", port=PUERTO, log_level="warning", access_log=False,
                timeout_graceful_shutdown=2)
