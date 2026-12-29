"""Lecturas directas de macOS (solo lectura, sin permisos de administrador). Hace en Mac el papel de windows.py."""
import ctypes as C
import hashlib
import itertools
import json
import os
import platform
import plistlib
import re
import select
import signal
import socket
import struct
import subprocess
import time
import zlib

CASA = os.path.expanduser("~")
MACMON = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "macmon", "macmon")
ENTORNO = {**os.environ, "LC_ALL": "C"}


def ejecutar(*orden, espera=30):
    r = subprocess.run(orden, stdin=subprocess.DEVNULL, capture_output=True, timeout=espera, env=ENTORNO)
    if r.returncode and not r.stdout:
        raise OSError(f"{os.path.basename(orden[0])}: {r.stderr.decode('utf-8', 'replace').strip()[:200] or 'sin respuesta'}")
    return r.stdout


def _plist(*orden, defecto=None):
    b = ejecutar(*orden)
    return plistlib.loads(b) if b.strip() else defecto


def es_admin():
    return True   # en Mac, ser administrador no permite leer nada mas: no hay nada que pedir


def pawnio_instalado():
    return True   # solo existe en Windows


# ---------- Sensores (macmon) ----------

def leer_macmon(d):
    """Convierte una lectura de macmon en (sensores como los de LibreHardwareMonitor, datos del chip)."""
    soc = d.get("soc") or {}
    t, nucleos = d.get("temp") or {}, []
    for tipo in d.get("cpu_tiers") or []:
        nucleos += [(round(100 * n["active_ratio"], 1), n["freq_mhz"] or None) for n in tipo.get("cores") or []]
    s = [["Cpu", "Temperature", "Core (Tctl/Tdie)", t.get("cpu_temp_avg")], ["Cpu", "Power", "Package", d.get("cpu_power")]]
    s += [["SuperIO", "Fan", f"Ventilador {i}", v["rpm"]] for i, v in enumerate(d.get("fans") or [], 1)]
    virtual = bool(soc.get("vm"))   # un Mac virtual da ceros que no son lecturas
    gt = t.get("gpu_temp_avg")
    return [[a, b, c, round(v, 1)] for a, b, c, v in s if v is not None], {
        "virtual": virtual, "nucleos": nucleos, "ventiladores": len(d.get("fans") or []), "gpu": {
            "uso": None if virtual else round(100 * d.get("gpu_active_ratio", 0)),
            "vatios": None if virtual else round(d.get("gpu_power", 0), 1),
            "mhz": None if virtual else d.get("gpu_freq_mhz") or None,
            "temp": None if gt is None else round(gt), "vram_usada": d.get("gpu_mem_in_use")}}


def sistema():
    def sysctl(k):
        return ejecutar("/usr/sbin/sysctl", "-n", k).decode().strip()
    return {"cpu": sysctl("machdep.cpu.brand_string"), "nucleos": int(sysctl("hw.physicalcpu")),
            "hilos": int(sysctl("hw.logicalcpu")), "placa": sysctl("hw.model"),
            "windows": "macOS " + platform.mac_ver()[0]}


# ---------- Ping y ruta a internet ----------

_turno = itertools.count(1)


def ping(ip, espera_ms=1000):
    """Milisegundos de respuesta, o None si no hubo respuesta. macOS permite este ping sin permisos."""
    num = next(_turno) & 0xFFFFFFFF
    marca = struct.pack("!I", num) + b"panel-pc-ping"
    # Un identificador por destino: con el mismo para todos, algunos routers mezclan las respuestas
    id_ = zlib.crc32(f"{os.getpid()} {ip}".encode()) & 0xFFFF
    cuerpo = struct.pack("!BBHHH", 8, 0, 0, id_, num & 0xFFFF) + marca + b"\0"
    suma = sum(struct.unpack(f"!{len(cuerpo) // 2}H", cuerpo))
    suma = (suma >> 16) + (suma & 0xFFFF)
    suma = ~(suma + (suma >> 16)) & 0xFFFF
    paquete = cuerpo[:2] + struct.pack("!H", suma) + cuerpo[4:]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP) as s:
        s.setblocking(False)
        t0 = time.monotonic()
        try:
            s.sendto(paquete, (ip, 0))
            while (queda := t0 + espera_ms / 1000 - time.monotonic()) > 0:
                if not select.select([s], [], [], queda)[0]:
                    return None
                datos, origen = s.recvfrom(1024)
                ms = (time.monotonic() - t0) * 1000
                ini = (datos[0] & 15) * 4 if datos and datos[0] >> 4 == 4 else 0   # macOS antepone la cabecera IP
                if origen[0] == ip and len(datos) > ini + 8 and datos[ini] == 0 and datos[ini + 8:ini + 8 + len(marca)] == marca:
                    return round(ms)
        except OSError:
            pass   # sin red
    return None


def ruta_internet():
    """(nombre del adaptador que sale a internet, IP del router) o (None, None)."""
    try:
        t = ejecutar("/sbin/route", "-n", "get", "1.1.1.1", espera=5).decode()
    except OSError:
        return None, None
    d = dict(re.findall(r"^\s*(\w+): (\S+)", t, re.M))
    router = d.get("gateway")
    return d.get("interface"), router if router and re.fullmatch(r"[\d.]+", router) else None


def tabla_arp():
    r = {}
    for ip, mac in re.findall(r"\(([\d.]+)\) at ([0-9a-f:]+) on", ejecutar("/usr/sbin/arp", "-an").decode()):
        m = ":".join(x.zfill(2) for x in mac.split(":")).upper()
        if len(m) == 17 and m != "FF:FF:FF:FF:FF:FF" and int(m[:2], 16) & 1 == 0:
            r[ip] = m
    return r


# ---------- Discos ----------

SALUD = {"Verified": "Correcta", "Failing": "En mal estado"}
BUS = {"Apple Fabric": "Interno", "PCI-Express": "NVMe"}


def _numero(id_):
    return int(re.match(r"disk(\d+)", id_).group(1))


def inventario_discos():
    """(discos, particiones) con la misma forma que en Windows. La «letra» es aqui la carpeta de la unidad."""
    lista = _plist("/usr/sbin/diskutil", "list", "-plist")["AllDisksAndPartitions"]
    discos, partes = [], []
    for e in lista:
        fisicos = e.get("APFSPhysicalStores") or [e]
        n = _numero(fisicos[0]["DeviceIdentifier"])
        for v in [e, *e.get("Partitions", []), *e.get("APFSVolumes", [])]:
            puntos = [v.get("MountPoint")] + [x.get("SnapshotMountPoint") for x in v.get("MountedSnapshots") or []]
            for p in puntos:
                # Solo lo que se ve en el Finder; los volumenes internos de macOS comparten el mismo espacio
                if (p == "/" or p and p.startswith("/Volumes/")) and p not in [x["letra"] for x in partes]:
                    partes.append({"disco": n, "letra": p, "etiqueta": v.get("VolumeName") or os.path.basename(p)})
        if e.get("APFSPhysicalStores"):
            continue   # contenedor: no es un disco de verdad
        d = _plist("/usr/sbin/diskutil", "info", "-plist", e["DeviceIdentifier"])
        if d.get("BusProtocol") == "Disk Image":
            continue
        nombre, tam = (d.get("MediaName") or d.get("IORegistryEntryName") or "Disco").strip(), d.get("TotalSize") or d.get("Size") or 0
        discos.append({
            "numero": n, "nombre": nombre, "tam": tam,
            "id": hashlib.sha1(f"{nombre}|{tam}|{d.get('DeviceTreePath')}".encode()).hexdigest()[:10],
            "salud": SALUD.get(d.get("SMARTStatus")), "bus": BUS.get(d.get("BusProtocol"), d.get("BusProtocol") or "Otro"),
            "tipo": None if d.get("SolidState") is None else "SSD" if d["SolidState"] else "HDD",
            "temp_admin": None, "horas": None, "errores_sin_corregir": None})
    fisicos = {d["numero"] for d in discos}
    return sorted(discos, key=lambda d: d["numero"]), sorted((p for p in partes if p["disco"] in fisicos), key=lambda p: p["letra"])


def sensores_disco(_):
    return {}   # macOS no ofrece la temperatura ni el desgaste a otros programas


# ---------- Procesos ----------

_lib = C.CDLL(None) if os.name == "posix" else None
_uso = (C.c_uint64 * 32)()


def _rusage(pid):
    """(memoria, leido, escrito) como el Monitor de Actividad; None si el proceso es de otro usuario."""
    # rusage_info_v2: 16 bytes de identificador y despues enteros de 64 bits
    if _lib.proc_pid_rusage(pid, 2, C.byref(_uso)):
        return None
    return _uso[2 + 7], _uso[2 + 16], _uso[2 + 17]


def _segundos(t):
    """'1-02:03:04.50' o '3:04.50' -> segundos"""
    dias, _, t = t.rpartition("-")
    s = 0.0
    for x in t.split(":"):
        s = s * 60 + float(x)
    return s + 86400 * int(dias or 0)


def _creado(t, _vistos={}):
    if t not in _vistos:
        if len(_vistos) > 5000:
            _vistos.clear()
        _vistos[t] = time.mktime(time.strptime(t, "%a %b %d %H:%M:%S %Y"))
    return _vistos[t]


def procesos():
    """pid -> (nombre, creacion, ram, cpu en unidades de 100 ns, leido, escrito)"""
    r = {}
    for linea in ejecutar("/bin/ps", "-Axo", "pid=,rss=,time=,lstart=,comm=").decode("utf-8", "replace").splitlines():
        p = linea.split(None, 8)
        if len(p) < 9:
            continue
        pid = int(p[0])
        u = _rusage(pid)
        ram, lee, escribe = u or (int(p[1]) * 1024, 0, 0)
        r[pid] = (os.path.basename(p[8].strip()), _creado(" ".join(p[3:8])), ram, round(_segundos(p[2]) * 1e7), lee, escribe)
    return r


# ---------- Juegos ----------

NO_APPS = {"com.valvesoftware.steam", "com.epicgames.epicgameslauncher", "net.battle.app", "com.gog.galaxy",
           "com.ea.mac.eaapp", "com.apple.games"}


def app_de(ruta):
    """Carpeta .app mas externa a la que pertenece un ejecutable, o None."""
    m = re.match(r"(.*?\.app)/", ruta, re.I)
    return m.group(1) if m else None


def info_app(app):
    try:
        with open(os.path.join(app, "Contents", "Info.plist"), "rb") as f:
            return plistlib.load(f)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return {}


def es_app_de_juego(ruta):
    """El propio juego declara su categoria al publicarse."""
    app = app_de(ruta)
    if not app or app.startswith("/System/"):
        return False
    i = info_app(app)
    categoria = str(i.get("LSApplicationCategoryType", ""))
    return str(i.get("CFBundleIdentifier", "")).lower() not in NO_APPS and (
        categoria.endswith("games") and categoria.startswith("public.app-category."))


def descripcion(ruta):
    app = app_de(ruta)
    if not app:
        return None
    i = info_app(app)
    return i.get("CFBundleDisplayName") or i.get("CFBundleName") or os.path.splitext(os.path.basename(app))[0]


def pid_delante():
    try:
        asn = ejecutar("/usr/bin/lsappinfo", "front", espera=3).decode().strip()
        m = re.search(r'"?pid"?\s*=\s*(\d+)', ejecutar("/usr/bin/lsappinfo", "info", "-only", "pid", asn, espera=3).decode())
        return int(m.group(1)) if m else None
    except (OSError, subprocess.SubprocessError):
        return None


STEAM = os.path.join(CASA, "Library", "Application Support", "Steam")


# ---------- Dispositivos ----------

def _recorrer(nodos):
    for n in nodos or []:
        yield n
        yield from _recorrer(n.get("IORegistryEntryChildren"))


def _usb():
    raiz = _plist("/usr/sbin/ioreg", "-a", "-l", "-p", "IOUSB", defecto={})
    r = {}
    for n in _recorrer(raiz if isinstance(raiz, list) else [raiz]):
        if "idVendor" not in n or n.get("bDeviceClass") == 9:   # 9 = concentrador
            continue
        nombre = str(n.get("USB Product Name") or n.get("kUSBProductString") or n.get("IORegistryEntryName") or "Dispositivo sin nombre").strip()
        serie = n.get("USB Serial Number") or n.get("kUSBSerialNumberString") or n.get("locationID")
        r[f"USB:{n['idVendor']}:{n.get('idProduct')}:{serie}"] = ("USB", nombre)
    return r


def _mandos():
    r = {}
    for n in _plist("/usr/sbin/ioreg", "-a", "-r", "-d", "1", "-c", "IOHIDDevice", defecto=[]):
        if n.get("PrimaryUsagePage") == 1 and n.get("PrimaryUsage") in (4, 5):   # palanca o mando
            clave = f"MANDO:{n.get('VendorID')}:{n.get('ProductID')}:{n.get('SerialNumber') or n.get('LocationID')}"
            r[clave] = ("Mando", str(n.get("Product") or "Mando").strip())
    return r


def _perfil():
    """Monitores, audio y Bluetooth. Es lo mas lento de leer, por eso se pide pocas veces."""
    d = json.loads(ejecutar("/usr/sbin/system_profiler", "-json", "SPDisplaysDataType", "SPAudioDataType", "SPBluetoothDataType", espera=60))
    r = {}
    for g in d.get("SPDisplaysDataType") or []:
        for m in g.get("spdisplays_ndrvs") or []:
            interno = m.get("spdisplays_connection_type") == "spdisplays_internal"
            serie = m.get("_spdisplays_display-serial-number") or m.get("_spdisplays_displayID")
            r[f"MON:{m.get('_name')}:{serie}"] = ("Monitor", "Pantalla integrada" if interno else str(m.get("_name")))
    for g in d.get("SPAudioDataType") or []:
        for a in g.get("_items") or []:
            for campo, tipo in (("coreaudio_device_output", "Salida de audio"), ("coreaudio_device_input", "Micrófono")):
                if a.get(campo):
                    r[f"{tipo}:{a.get('_name')}"] = (tipo, str(a.get("_name")))
    for g in d.get("SPBluetoothDataType") or []:
        for x in g.get("device_connected") or []:
            for nombre, datos in x.items():
                r[f"BT:{datos.get('device_address') or nombre}"] = ("Bluetooth", nombre)
    return r


class Conectados:
    def __init__(self):
        self.t_usb = self.t_perfil = -1e9
        self.usb, self.perfil = {}, {}

    def leer(self):
        ahora = time.monotonic()
        if ahora - self.t_usb >= 6:
            usb = {**_usb(), **_mandos()}
            if usb != self.usb:
                self.t_perfil = -1e9   # al enchufar algo suele cambiar tambien el audio o el monitor
            self.usb, self.t_usb = usb, ahora
        if ahora - self.t_perfil >= 60:
            self.perfil, self.t_perfil = _perfil(), ahora
        return {**self.usb, **self.perfil}


# ---------- Descargas ----------

def carpetas_descargas():
    return [os.path.join(CASA, "Downloads")]   # vigilar mas carpetas haria que macOS pidiera mas permisos


def descarga_safari(carpeta):
    """Safari guarda cada descarga en una carpeta .download, con el progreso anotado dentro."""
    with open(os.path.join(carpeta, "Info.plist"), "rb") as f:
        d = plistlib.load(f)
    nombre = os.path.splitext(os.path.basename(carpeta))[0]
    s = os.stat(os.path.join(carpeta, nombre))
    total = d.get("DownloadEntryProgressTotalToLoad")
    return nombre, s, total if isinstance(total, int) and total > 0 else None


# ---------- Sonido ----------

class Sonido:
    ARCHIVO = "/System/Library/Sounds/Glass.aiff"

    def __init__(self):
        self.proc = None

    def __call__(self, modo):
        """Lanza OSError si no puede sonar."""
        if self.proc and self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGTERM)   # el guion y el sonido que tenga en marcha
        self.proc = None
        if modo == "parar":
            return
        if not os.path.exists(self.ARCHIVO):
            raise OSError("falta el sonido del sistema")
        # En bucle, termina solo si el panel desaparece
        guion = (f'while kill -0 {os.getpid()} 2>/dev/null; do /usr/bin/afplay "$0" || exit 1; sleep 0.4; done' if modo == "bucle"
                 else 'exec /usr/bin/afplay "$0"')
        self.proc = subprocess.Popen(["/bin/sh", "-c", guion, self.ARCHIVO], stdin=subprocess.DEVNULL,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


class Pantalla:
    """encendida: False cuando macOS ha apagado la pantalla principal; None si no se sabe."""

    def __init__(self):
        self._cg = C.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        self._cg.CGMainDisplayID.restype = C.c_uint32
        self._cg.CGDisplayIsAsleep.argtypes = [C.c_uint32]

    @property
    def encendida(self):
        return not self._cg.CGDisplayIsAsleep(self._cg.CGMainDisplayID())
