"""Dispositivos conectados (API de configuracion de Windows) y equipos de la red local. Solo lectura."""
import concurrent.futures
import ctypes as C
import ipaddress
import re
import socket
import struct
import sys
import threading
import time
import uuid
from ctypes import wintypes as W

import psutil

MAC = sys.platform == "darwin"
if MAC:
    import mac as windows
else:
    import windows
    _cm = C.WinDLL("cfgmgr32")


class _Clave(C.Structure):
    _fields_ = [("guid", C.c_byte * 16), ("pid", W.ULONG)]


def _clave(guid, pid):
    return _Clave((C.c_byte * 16).from_buffer_copy(uuid.UUID(guid).bytes_le), pid)


NOMBRE = _clave("a45c254e-df1c-4efd-8020-67d146a850e0", 14)
DESCRIPCION = _clave("a45c254e-df1c-4efd-8020-67d146a850e0", 2)
IDS_HW = _clave("a45c254e-df1c-4efd-8020-67d146a850e0", 3)
NOMBRE_BUS = _clave("540b947e-8b40-45bc-a8a2-6a0b894cbda2", 4)
BT_CONECTADO = _clave("83da6326-97a6-4088-9453-a1923f573b29", 15)

CLASES = {
    "monitor": "{4d36e96e-e325-11ce-bfc1-08002be10318}",
    "audio": "{c166523c-fe0c-4a94-a586-f1a80cfbbf3e}",
    "hid": "{745a17a0-74d3-11d0-b6fe-00a0c90f57da}",
}
PRESENTE = 0x100


def _lista(filtro, opciones):
    tam = W.ULONG()
    if _cm.CM_Get_Device_ID_List_SizeW(C.byref(tam), filtro, opciones):
        raise OSError("Windows no devuelve la lista de dispositivos")
    buf = C.create_unicode_buffer(tam.value + 64)
    if _cm.CM_Get_Device_ID_ListW(filtro, buf, tam.value + 64, opciones):
        raise OSError("Windows no devuelve la lista de dispositivos")
    return [x for x in buf[:].split("\0") if x]


def _propiedad(id_, clave):
    nodo = W.DWORD()
    if _cm.CM_Locate_DevNodeW(C.byref(nodo), id_, 1):  # 1 = tambien desconectados
        return None
    tipo, tam, buf = W.ULONG(), W.ULONG(4096), C.create_string_buffer(4096)
    if _cm.CM_Get_DevNode_PropertyW(nodo, C.byref(clave), C.byref(tipo), buf, C.byref(tam), 0):
        return None
    if tipo.value == 0x11:  # booleano
        return buf.raw[0] != 0
    texto = buf.raw[:tam.value].decode("utf-16-le", "replace").rstrip("\0")
    return texto.split("\0") if tipo.value == 0x2012 else texto


class Dispositivos:
    def __init__(self, historial):
        self.h = historial
        self.nombres, self.hid = {}, {}
        self.antes = None
        self.lista = []
        if MAC:
            self.leer = windows.Conectados().leer

    def _nombre(self, id_, *claves):
        if id_ not in self.nombres:
            self.nombres[id_] = next((v for c in claves if isinstance(v := _propiedad(id_, c), str) and v.strip()), None)
        return self.nombres[id_] or "Dispositivo sin nombre"

    def _es_mando(self, id_):
        if id_ not in self.hid:
            ids = " ".join(_propiedad(id_, IDS_HW) or []).upper()
            self.hid[id_] = "&IG_" in id_.upper() and id_.upper().startswith("USB") or "HID_DEVICE_SYSTEM_GAME" in ids
        return self.hid[id_]

    def leer(self):
        """{clave: (tipo, nombre)} de lo que esta conectado ahora mismo."""
        r = {}
        for i in _lista(CLASES["monitor"], 0x200 | PRESENTE):
            n = self._nombre(i, NOMBRE, DESCRIPCION)
            m = re.search(r"\((.+)\)$", n)
            r[i] = ("Monitor", m.group(1) if m else n)
        for i in _lista(CLASES["audio"], 0x200 | PRESENTE):
            r[i] = ("Micrófono" if "{0.0.1." in i else "Salida de audio", self._nombre(i, NOMBRE))
        mandos = set()
        for i in _lista(CLASES["hid"], 0x200 | PRESENTE):
            if self._es_mando(i):
                clave = re.sub(r"&(IG|MI|COL)_?\w+", "", i.upper())
                if clave not in mandos:
                    mandos.add(clave)
                    r[i] = ("Mando", "Mando Xbox" if "VID_045E" in i.upper() else self._nombre(i, NOMBRE_BUS, NOMBRE, DESCRIPCION))
        for i in _lista("USB", 0x1 | PRESENTE):
            u = i.upper()
            if not u.startswith("USB\\VID_") or "&MI_" in u or "&IG_" in u:
                continue
            desc = self._nombre(i, NOMBRE_BUS, NOMBRE, DESCRIPCION)
            if "HUB" in desc.upper() or "CONCENTRADOR" in desc.upper():
                continue
            r[i] = ("USB", desc.strip())
        for raiz in ("BTHENUM", "BTHLE"):
            try:
                ids = _lista(raiz, 0x1)
            except OSError:
                continue
            for i in ids:
                if i.upper().startswith(raiz + "\\DEV_") and _propiedad(i, BT_CONECTADO):
                    r[i] = ("Bluetooth", self._nombre(i, NOMBRE, DESCRIPCION))
        return r

    def actualizar(self):
        ahora = self.leer()
        if ahora != self.antes:
            self.h.dispositivos(ahora, self.antes)
            self.antes = ahora
            self.lista = self.h.lista_dispositivos()


# ---------- Red local ----------

_ip = None if MAC else C.WinDLL("iphlpapi")


def _tabla_arp():
    if MAC:
        return windows.tabla_arp()
    tam = W.ULONG(0)
    _ip.GetIpNetTable(None, C.byref(tam), 0)
    buf = C.create_string_buffer(tam.value + 512)
    tam = W.ULONG(len(buf))
    if _ip.GetIpNetTable(buf, C.byref(tam), 0):
        return {}
    n = struct.unpack_from("<I", buf.raw)[0]
    r = {}
    for k in range(n):
        _, largo, mac, dir_, tipo = struct.unpack_from("<II8s4sI", buf.raw, 4 + 24 * k)
        if largo == 6 and tipo in (3, 4) and mac[:6] not in (b"\xff" * 6, b"\0" * 6):
            r[socket.inet_ntoa(dir_)] = mac[:6].hex(":").upper()
    return r


class RedLocal:
    """Pregunta con un ping a cada direccion de tu red quien esta encendido."""

    def __init__(self):
        self.estado = {"buscando": False, "ts": None, "red": None, "equipos": [], "error": None}
        self.lock = threading.Lock()

    def buscar(self, adaptador, router):
        with self.lock:
            if self.estado["buscando"]:
                return False
            self.estado = {**self.estado, "buscando": True, "error": None}
        threading.Thread(target=self._buscar, args=(adaptador, router), daemon=True).start()
        return True

    def _buscar(self, adaptador, router):
        try:
            d = next((x for x in psutil.net_if_addrs().get(adaptador or "", []) if x.family == socket.AF_INET), None)
            if not d or not d.netmask:
                raise OSError("no hay ninguna red local conectada")
            if not ipaddress.ip_address(d.address).is_private:
                raise OSError("la conexión actual no es una red doméstica")
            red = ipaddress.ip_network(f"{d.address}/{d.netmask}", strict=False)
            if red.num_addresses > 256:  # redes enormes: solo el tramo de este PC
                red = ipaddress.ip_network(f"{d.address}/24", strict=False)
            with concurrent.futures.ThreadPoolExecutor(32) as grupo:
                ips = [str(x) for x in red.hosts()]
                responde = dict(zip(ips, grupo.map(lambda i: windows.ping(i, 500) is not None, ips)))
                arp = _tabla_arp()
                vivos = [i for i in ips if responde[i] or i in arp]

                def nombre(i):
                    try:
                        n = socket.gethostbyaddr(i)[0]
                        return n if n != i else None
                    except OSError:
                        return None
                nombres = dict(zip(vivos, grupo.map(nombre, vivos)))
            equipos = [{"ip": i, "mac": arp.get(i), "nombre": nombres[i], "responde": responde[i],
                        "papel": ("Este Mac" if MAC else "Este PC") if i == d.address else "Router" if i == router else None,
                        "mac_privada": bool(arp.get(i) and int(arp[i][:2], 16) & 2)} for i in vivos]
            self.estado = {"buscando": False, "ts": int(time.time()), "red": str(red), "equipos": equipos, "error": None}
        except Exception as e:
            self.estado = {**self.estado, "buscando": False, "error": str(e)}
