"""Lecturas directas de Windows (solo lectura, sin permisos de administrador)."""
import ctypes as C
import socket
import struct
import uuid
import winreg
from ctypes import wintypes as W

import psutil

# ---------- Frecuencia real de la CPU (contadores de rendimiento, PDH) ----------


class _Valor(C.Structure):
    _fields_ = [("estado", W.DWORD), ("valor", C.c_double)]


class FrecuenciaCPU:
    """psutil solo da la frecuencia base en Windows; PDH da la real, con turbo."""

    def __init__(self, nucleos):
        self.pdh = C.WinDLL("pdh")
        self.pdh.PdhAddEnglishCounterW.argtypes = [C.c_void_p, W.LPCWSTR, C.c_void_p, C.POINTER(C.c_void_p)]
        self.pdh.PdhCollectQueryData.argtypes = [C.c_void_p]
        self.pdh.PdhGetFormattedCounterValue.argtypes = [C.c_void_p, W.DWORD, C.c_void_p, C.POINTER(_Valor)]
        self.consulta = C.c_void_p()
        if self.pdh.PdhOpenQueryW(None, None, C.byref(self.consulta)):
            raise OSError("Windows no permite abrir los contadores de rendimiento")
        self.base = psutil.cpu_freq().max
        self.contadores = [self._agregar("_Total")] + [self._agregar(f"0,{i}") for i in range(nucleos)]
        self.pdh.PdhCollectQueryData(self.consulta)

    def _agregar(self, instancia):
        c = C.c_void_p()
        ruta = rf"\Processor Information({instancia})\% Processor Performance"
        if self.pdh.PdhAddEnglishCounterW(self.consulta, ruta, None, C.byref(c)):
            return None
        return c

    def leer(self):
        """Devuelve [total, nucleo0, nucleo1, ...] en MHz; None si no hay lectura."""
        self.pdh.PdhCollectQueryData(self.consulta)
        salida = []
        for c in self.contadores:
            v = _Valor()
            # 0x8200 = PDH_FMT_DOUBLE | PDH_FMT_NOCAP100
            if c is None or self.pdh.PdhGetFormattedCounterValue(c, 0x8200, None, C.byref(v)) or v.valor <= 0:
                salida.append(None)
            else:
                salida.append(round(v.valor * self.base / 100))
        return salida


# ---------- Ping (ICMP) y ruta a internet ----------

_ip = C.WinDLL("iphlpapi")
_ip.IcmpCreateFile.restype = W.HANDLE
_ip.IcmpSendEcho.argtypes = [W.HANDLE, W.DWORD, C.c_void_p, W.WORD, C.c_void_p, C.c_void_p, W.DWORD, W.DWORD]
_ip.IcmpCloseHandle.argtypes = [W.HANDLE]


def _ip_num(ip):
    return struct.unpack("<I", socket.inet_aton(ip))[0]


def ping(ip, espera_ms=1000):
    """Milisegundos de respuesta, o None si no hubo respuesta."""
    h = _ip.IcmpCreateFile()
    try:
        datos = b"panel-pc-ping"
        resp = C.create_string_buffer(256)
        n = _ip.IcmpSendEcho(h, _ip_num(ip), datos, len(datos), None, resp, 256, espera_ms)
        if not n:
            return None
        _, estado, ms = struct.unpack_from("<III", resp.raw)
        return ms if estado == 0 else None
    finally:
        _ip.IcmpCloseHandle(h)


def ruta_internet():
    """(nombre del adaptador que sale a internet, IP del router) o (None, None)."""
    fila = (W.DWORD * 14)()  # MIB_IPFORWARDROW
    router = None
    if _ip.GetBestRoute(W.DWORD(_ip_num("1.1.1.1")), W.DWORD(0), fila) == 0:
        router = socket.inet_ntoa(struct.pack("<I", fila[3]))
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("1.1.1.1", 53))  # UDP: no envia nada, solo consulta la ruta
        local = s.getsockname()[0]
    except OSError:
        return None, None
    finally:
        s.close()
    for nombre, dirs in psutil.net_if_addrs().items():
        if any(d.address == local for d in dirs):
            return nombre, router
    return None, router


# ---------- Temperatura y desgaste de discos ----------

_k = C.WinDLL("kernel32", use_last_error=True)
_k.CreateFileW.restype = W.HANDLE
_k.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, C.c_void_p, W.DWORD, W.DWORD, W.HANDLE]
_k.DeviceIoControl.argtypes = [W.HANDLE, W.DWORD, C.c_void_p, W.DWORD, C.c_void_p, W.DWORD,
                               C.POINTER(W.DWORD), C.c_void_p]
_k.CloseHandle.argtypes = [W.HANDLE]


def _consultar(h, entrada):
    salida = C.create_string_buffer(1024)
    n = W.DWORD()
    # 0x2D1400 = IOCTL_STORAGE_QUERY_PROPERTY (consulta, no modifica nada)
    if _k.DeviceIoControl(h, 0x2D1400, entrada, len(entrada), salida, len(salida), C.byref(n), None):
        return salida.raw[:n.value]
    return None


def sensores_disco(numero):
    """Temperatura (C) y, en NVMe, los datos SMART. Lo que falte vuelve como None."""
    r = {"temp": None, "nvme": None}
    # Acceso 0: solo permite consultar propiedades, ni leer ni escribir datos.
    h = _k.CreateFileW(rf"\\.\PhysicalDrive{numero}", 0, 3, None, 3, 0, None)
    if h == W.HANDLE(-1).value:
        return r
    try:
        d = _consultar(h, struct.pack("<III", 52, 0, 0))
        if d and len(d) >= 28 and struct.unpack_from("<H", d, 12)[0]:
            t = struct.unpack_from("<h", d, 26)[0]
            if 0 < t < 120:
                r["temp"] = t
        d = _consultar(h, struct.pack("<II10I", 50, 0, 3, 2, 2, 0, 40, 512, 0, 0, 0, 0) + bytes(512))
        if d and len(d) >= 560:
            s = d[48:560]

            def grande(pos):
                return int.from_bytes(s[pos:pos + 16], "little")

            kelvin = struct.unpack_from("<H", s, 1)[0]
            if kelvin:
                r["nvme"] = {
                    "aviso": s[0], "reserva": s[3], "reserva_min": s[4], "desgaste": s[5],
                    "escrito_tb": round(grande(48) * 512000 / 1e12, 1),
                    "encendidos": grande(112), "horas": grande(128),
                    "apagones": grande(144), "errores": grande(160),
                }
                if r["temp"] is None:
                    r["temp"] = kelvin - 273
    finally:
        _k.CloseHandle(h)
    return r


# ---------- Permisos ----------

def es_admin():
    return bool(C.windll.shell32.IsUserAnAdmin())


def pawnio_instalado():
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Services\PawnIO"))
        return True
    except OSError:
        return False


# ---------- Pantallas encendidas o apagadas por Windows ----------

_AVISO = C.WINFUNCTYPE(W.ULONG, C.c_void_p, W.ULONG, C.c_void_p)


class _Suscripcion(C.Structure):
    _fields_ = [("funcion", _AVISO), ("contexto", C.c_void_p)]


class Pantalla:
    """encendida: False cuando Windows apaga los monitores por inactividad; None si no se sabe."""

    def __init__(self):
        self.encendida = None
        # GUID_CONSOLE_DISPLAY_STATE; Windows avisa al momento con el estado actual y despues en cada cambio
        guid = (C.c_byte * 16).from_buffer_copy(uuid.UUID("6fe69556-704a-47a0-8f24-c28d936fda47").bytes_le)
        self._sus = _Suscripcion(_AVISO(self._cambio), None)   # se guarda: Windows la usa mientras viva el programa
        self._h = C.c_void_p()
        f = C.WinDLL("powrprof").PowerSettingRegisterNotification
        f.argtypes = [C.c_void_p, W.DWORD, C.c_void_p, C.c_void_p]
        f(C.byref(guid), 2, C.byref(self._sus), C.byref(self._h))

    def _cambio(self, _, tipo, datos):
        if tipo == 0x8013 and datos:   # PBT_POWERSETTINGCHANGE: guid (16), tamano (4), valor
            self.encendida = C.c_ubyte.from_address(datos + 20).value != 0
        return 0
