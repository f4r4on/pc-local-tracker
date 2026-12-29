"""Prueba la app ya instalada en /Applications de un Mac de usar y tirar (la usa GitHub). Uso: prueba.py <carpeta de resultados>

No la ejecutes en tu Mac: crea descargas y un juego de mentira, y reinicia el panel a la fuerza.
"""
import json
import os
import plistlib
import subprocess
import sys
import threading
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "app"))
SALIDA = sys.argv[1]
URL = "http://127.0.0.1:8765"
APP = "/Applications/PC Local Tracker.app"
DATOS = os.path.expanduser("~/Library/Application Support/PC Local Tracker")
BAJAR = os.path.expanduser("~/Downloads")
fallos = []


def comprobar(que, bien, detalle=""):
    print(("BIEN  " if bien else "FALLO ") + que, detalle, flush=True)
    if not bien:
        fallos.append(que)


def sh(orden, espera=60):
    try:
        r = subprocess.run(orden, shell=True, capture_output=True, text=True, timeout=espera)
        return (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return "TIEMPO AGOTADO"


def api(ruta, cuerpo=None):
    p = urllib.request.Request(URL + ruta, json.dumps(cuerpo).encode() if cuerpo is not None else None,
                               {"Content-Type": "application/json", "Origin": URL})
    with urllib.request.urlopen(p, timeout=5) as r:
        return json.load(r)


def esperar(f, seg):
    fin = time.time() + seg
    while time.time() < fin:
        try:
            v = f()
            if v:
                return v
        except Exception:
            pass
        time.sleep(0.5)
    return None


def pulsar(boton):
    return sh(f'''osascript -e 'tell application "System Events" to tell process "PCLocalTracker" to click button "{boton}" of window 1' ''', 20)


def estado():
    import asyncio
    import websockets

    async def f():
        async with websockets.connect(URL.replace("http", "ws") + "/ws", origin=URL, max_size=None) as s:
            while True:
                d = json.loads(await s.recv())
                if d.get("ts"):
                    return d
    return asyncio.run(asyncio.wait_for(f(), 10))


print("== primer arranque")
t0 = time.time()
sh(f'open "{APP}"')
comprobar("el panel responde", esperar(lambda: api("/api/salud"), 60), f"{time.time() - t0:.0f} s")
sh(f"screencapture -x '{SALIDA}/pregunta.png'")
print("pulsar «Sí»:", pulsar("Sí, iniciar con el Mac"))
time.sleep(3)
print("ítems de inicio:", sh("launchctl print gui/$(id -u) | grep -i pc-local"), "|", sh("sudo -n sfltool dumpbtm | grep -i -A6 'Name: *PC Local' | head -12", 20))

print("== juego y descargas de mentira")
J = "/Applications/Juego Prueba.app/Contents"
os.makedirs(J + "/MacOS", exist_ok=True)
with open("/tmp/j.swift", "w") as f:
    f.write('import AppKit\nlet a=NSApplication.shared;a.setActivationPolicy(.regular)\nlet w=NSWindow(contentRect:NSRect(x:0,y:0,width:300,height:200),'
            'styleMask:[.titled],backing:.buffered,defer:false);w.makeKeyAndOrderFront(nil)\n'
            'DispatchQueue.main.async{a.activate(ignoringOtherApps:true)}\na.run()\n')
print(sh(f"swiftc -o '{J}/MacOS/juego' /tmp/j.swift", 120))
with open(J + "/Info.plist", "wb") as f:
    plistlib.dump({"CFBundleIdentifier": "prueba.juego", "CFBundleName": "Juego Prueba", "CFBundleExecutable": "juego",
                   "CFBundlePackageType": "APPL", "LSApplicationCategoryType": "public.app-category.puzzle-games"}, f)
t_juego = time.time()
print(sh("open '/Applications/Juego Prueba.app'"))
os.makedirs(BAJAR + "/peli.zip.download", exist_ok=True)
sigue = True


def bajar():
    n = 0
    while sigue:
        n += 2_000_000
        for r in ("/peli.zip.download/peli.zip", "/otra.zip.crdownload"):
            with open(BAJAR + r, "ab") as f:
                f.write(bytes(2_000_000))
        with open(BAJAR + "/peli.zip.download/Info.plist", "wb") as f:
            plistlib.dump({"DownloadEntryProgressBytesSoFar": n, "DownloadEntryProgressTotalToLoad": 400_000_000}, f)
        time.sleep(0.5)


h = threading.Thread(target=bajar)
h.start()
print("alarma:", api("/api/alarmas", {"accion": "crear", "tipo": "cuenta", "nombre": "Prueba", "seg": 5}))
print("red local:", api("/api/lan", {}))
time.sleep(25)

e = estado()
with open(SALIDA + "/estado.json", "w") as f:
    json.dump(e, f, indent=1, ensure_ascii=False)
print("errores:", e["errores"], "| motivos:", e["motivos"])
print("sistema:", e["sistema"])
comprobar("ningún lector falla", not e["errores"])
comprobar("procesador", e["cpu"]["uso"] is not None and len(e["cpu"]["nucleos"]) == os.cpu_count(), e["cpu"])
comprobar("temperatura no inventada en un Mac virtual", e["cpu"]["temp"] is None and e["gpu"].get("uso") is None, e["gpu"])
comprobar("memoria", 0 < e["ram"]["pct"] < 100, e["ram"])
comprobar("discos con unidades", any(u["libre"] for d in e["discos"] for u in d["unidades"]), e["discos"])
letras = [u["letra"] for d in e["discos"] for u in d["unidades"]]
comprobar("ninguna unidad repetida", len(letras) == len(set(letras)), letras)
comprobar("lectura y escritura", any((d["escritura"] or 0) > 0 for d in e["discos"]))
comprobar("red y ping", e["red"]["adaptador"] and e["red"]["bajada"] is not None and e["red"]["ping"] is not None, e["red"])
print("ping al router fuera del panel:", sh(f"ping -c1 -t2 {e['red']['router']} | tail -2"))
comprobar("dispositivos leídos", isinstance(e["dispositivos"], list), e["dispositivos"])
comprobar("procesos", e["procesos"] and len(e["procesos"]["ram"]) == 10 and e["procesos"]["cpu"], e["procesos"])
cpu_ps = e["procesos"]["total"]
comprobar("número de procesos creíble", abs(cpu_ps - int(sh("ps -Ax | wc -l"))) < 40, cpu_ps)
j = e["juegos"][0] if e["juegos"] else {}
comprobar("juego detectado", j.get("nombre") == "Juego Prueba", e["juegos"])
d = {x["programa"]: x for x in e["descargas"]["lista"]}
comprobar("descarga de Safari con porcentaje", d.get("Safari", {}).get("total") == 400_000_000 and d["Safari"]["segundos"], d.get("Safari"))
comprobar("descarga de Chrome", d.get("Chrome o Edge", {}).get("mbs"), d.get("Chrome o Edge"))
print("avisos de descargas:", e["descargas"]["errores"], e["descargas"]["avisos"])
comprobar("alarma sonando", e["alarmas"]["sonando"] and not e["alarmas"]["error"], sh("pgrep -lf afplay"))
print("equipos en la red:", {k: v for k, v in e["lan"].items() if k != "equipos"}, len(e["lan"]["equipos"]))
api("/api/alarmas", {"accion": "parar", "id": e["alarmas"]["lista"][0]["id"]})
time.sleep(1.5)
comprobar("la alarma calla", not sh("pgrep -x afplay"))

sigue = False
h.join()
os.rename(BAJAR + "/otra.zip.crdownload", BAJAR + "/otra.zip")
os.rename(BAJAR + "/peli.zip.download/peli.zip", BAJAR + "/peli.zip")
os.remove(BAJAR + "/peli.zip.download/Info.plist")
os.rmdir(BAJAR + "/peli.zip.download")
time.sleep(6)
fin = {x["nombre"]: x["estado"] for x in api("/api/descargas")}
comprobar("descargas terminadas", fin.get("otra.zip") == fin.get("peli.zip") == "terminada", fin)

print("== ping y sensores sin pasar por el panel")
import mac  # noqa: E402
print("ping 127.0.0.1:", mac.ping("127.0.0.1"), "| 1.1.1.1:", mac.ping("1.1.1.1"), "| sin destino:", mac.ping("10.255.255.1", 300))
comprobar("ping propio", mac.ping("127.0.0.1") is not None)
comprobar("ping sin destino no inventa", mac.ping("10.255.255.1", 300) is None)
sh("open '/Applications/Juego Prueba.app'")
time.sleep(3)
print("delante:", mac.pid_delante(), sh("lsappinfo front | xargs lsappinfo info | head -3"), "| juego:", sh("pgrep -x juego"))
comprobar("ventana de delante", str(mac.pid_delante()) == sh("pgrep -x juego"))

print("== versión, calculadora y consumo")
version = plistlib.load(open(APP + "/Contents/Info.plist", "rb"))["CFBundleShortVersionString"]
comprobar("versión en uso", e["sistema"].get("version") == version, version)
hoy = time.strftime("%Y-%m-%d")
api("/api/calculadora", {"operacion": "2 + 3", "resultado": "5"})
with urllib.request.urlopen(f"{URL}/api/calculadora/txt?dia={hoy}", timeout=5) as r:
    txt = r.read().decode("utf-8-sig")
comprobar("la calculadora anota y exporta", "2 + 3" in txt, repr(txt))
en = estado()["energia"]
comprobar("consumo eléctrico en marcha", en and en["w"]["total"] > 0 and en["sesion"]["kwh"] > 0, en)
comprobar("vatios no inventados en un Mac virtual", en["w"]["cpu"] is None and en["w"]["gpu"] is None)
comprobar("monitores encendidos", en["w"]["encendidos"] == sum(x["tipo"] == "Monitor" and x["conectado"] for x in e["dispositivos"]))
print("pantalla encendida:", mac.Pantalla().encendida)
z = api("/api/energia")
print(z, api(f"/api/energia/dia?dia={hoy}"))
comprobar("día con consumo y sesión", len(z["dias"]) == 1 and z["dias"][0][1] > 20 and z["dias"][0][10] == 1)
comprobar("se avisa de los vatios que faltan", z["dias"][0][7] > 0 and z["dias"][0][8] > 0)
z2 = api("/api/energia", {**z["ajustes"], "precio": z["ajustes"]["precio"] * 2, "todo": True})
comprobar("cambiar el precio cambia el coste", 1.9 < z2["dias"][0][6] / z["dias"][0][6] < 2.3)

z3 = api("/api/energia", {**z2["ajustes"], "extras": [{"nombre": "Refrigeración líquida", "w": 100}], "todo": True})
time.sleep(2.5)
en = estado()["energia"]
comprobar("componente añadido a mano", z3["dias"][0][6] > 5 * z2["dias"][0][6] and en["w"]["extras"][0][0] == "Refrigeración líquida"
          and abs(en["w"]["total"] - 108 / 0.87) < 0.1, en["w"])

print("== páginas")
from playwright.sync_api import sync_playwright  # noqa: E402
with sync_playwright() as p:
    n = p.chromium.launch(channel="chrome")
    for ancho, alto in ((1440, 900), (390, 844)):
        g = n.new_page(viewport={"width": ancho, "height": alto}, locale="es-ES")
        consola = []
        g.on("console", lambda m: consola.append(m.text) if m.type == "error" else None)
        g.on("pageerror", lambda x: consola.append(str(x)))
        for s in "resumen rendimiento discos internet dispositivos juegos horas descargas procesos historial alarmas calculadora avisos".split():
            g.goto(f"{URL}/#{s}")
            g.wait_for_timeout(1500)
            t = g.inner_text("body")
            for palabra in ("Windows", "administrador", "LibreHardware", "PawnIO", "undefined", "NaN", "menú Inicio"):
                if palabra in t:
                    comprobar(f"{s} sin «{palabra}»", False, t[max(0, t.index(palabra) - 80):t.index(palabra) + 60].replace("\n", " "))
            if g.evaluate("document.documentElement.scrollWidth>innerWidth"):
                comprobar(f"{s} cabe a {ancho} px", False)
            if g.evaluate("[...document.querySelectorAll('select')].some(e=>e.offsetWidth&&e.getBoundingClientRect().right>e.parentElement.getBoundingClientRect().right+1)"):
                comprobar(f"{s}: lista dentro de su tarjeta a {ancho} px", False)
            g.screenshot(path=f"{SALIDA}/{ancho}-{s}.png", full_page=True)
        comprobar(f"sin errores en la página ({ancho})", not [c for c in consola if "favicon" not in c], consola[:5])
    n.close()

print("== horas de juego")
queda = 66 - (time.time() - t_juego)
time.sleep(max(0, queda))
sh("pkill -x juego")
time.sleep(5)
print(api("/api/horas"), api("/api/juegos")["partidas"])
comprobar("partida guardada", api("/api/juegos")["partidas"])
comprobar("horas contadas", any(x[1] == "Juego Prueba" and x[3] > 40 and x[2] > 5 for x in api("/api/horas")))

print("== consumo")
def cpu_total():
    t = 0
    for l in sh("ps -Axo time=,command= | grep -E 'PC Local Tracker.app|macmon' | grep -v grep").splitlines():
        t += mac._segundos(l.split()[0])
    return t
a, ta = cpu_total(), time.time()
time.sleep(20)
print(f"{100 * (cpu_total() - a) / (time.time() - ta):.1f} % de un núcleo (de {os.cpu_count()})")
print(sh("ps -Axo rss=,command= | grep -E 'PC Local Tracker.app|macmon' | grep -v grep"))

print("== si el panel se cierra de golpe")
sh("pkill -9 -f servidor.py")
time.sleep(1)
comprobar("vuelve solo", esperar(lambda: api("/api/salud"), 30))
time.sleep(3)
print("== salir")
print(sh("osascript -e 'tell application \"PC Local Tracker\" to quit'", 30))
time.sleep(3)
comprobar("no queda nada abierto", not sh("pgrep -fl 'PC Local Tracker.app|macmon'"), sh("pgrep -fl 'PC Local Tracker.app|macmon'"))
lic = sh(f"ls '{APP}/Contents/Resources/licencias'")
comprobar("licencias incluidas", all(x in lic for x in ("LEEME.txt", "macmon.txt", "Python.txt", "openssl")), lic)
comprobar("la firma sigue intacta", not sh(f"codesign --verify --deep --strict '{APP}'"))
comprobar("consumo guardado al salir", int(sh(f"sqlite3 '{DATOS}/historial.db' 'SELECT COUNT(*) FROM sesiones WHERE seg>60'") or 0) >= 1)
comprobar("historial sano", sh(f"sqlite3 '{DATOS}/historial.db' 'PRAGMA integrity_check'") == "ok")
for r in ("panel.log", "programa.log"):
    print("--", r, "\n", sh(f"cat '{DATOS}/{r}'")[:3000])
print("\nRESULTADO:", "TODO BIEN" if not fallos else f"{len(fallos)} FALLOS: {fallos}")
sys.exit(bool(fallos))
