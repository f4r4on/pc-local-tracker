"""Lista de procesos con una sola llamada a Windows (mucho mas ligero que ir uno a uno)."""
import collections
import ctypes as C
import os
import struct
import sys
import time

MAC = sys.platform == "darwin"
if MAC:
    import mac
else:
    _nt = C.WinDLL("ntdll")
CABECERA = 256


class Procesos:
    def __init__(self, admin):
        # Con administrador, Windows da ademas los bytes de disco reales de cada proceso.
        self.completo = admin
        self.buf = None if MAC else C.create_string_buffer(2 << 20)
        self.antes = None
        self.actuales = {}   # pid -> (nombre, creacion, ram)
        self.top = None

    def _pedir(self, clase):
        while True:
            falta = C.c_ulong()
            r = _nt.NtQuerySystemInformation(clase, self.buf, len(self.buf), C.byref(falta)) & 0xFFFFFFFF
            if r != 0xC0000004:  # bufer pequeno
                return r
            self.buf = C.create_string_buffer(max(falta.value, len(self.buf)) + (1 << 19))

    def _windows(self):
        if self.completo and self._pedir(148):
            self.completo = False
        if not self.completo and self._pedir(5):
            raise OSError("Windows no devuelve la lista de procesos")
        base, pos, r = C.addressof(self.buf), 0, {}
        mem = memoryview(self.buf)
        while True:
            sig, hilos, privada = struct.unpack_from("<IIq", mem, pos)
            creado, usuario, nucleo = struct.unpack_from("<qqq", mem, pos + 32)
            largo, ptr = struct.unpack_from("<HxxxxxxQ", mem, pos + 56)
            pid = struct.unpack_from("<Q", mem, pos + 80)[0]
            if self.completo:
                leido, escrito = struct.unpack_from("<QQ", mem, pos + CABECERA + 136 * hilos)
            else:
                leido, escrito = struct.unpack_from("<QQ", mem, pos + 232)
            if pid:
                nombre = C.wstring_at(ptr, largo // 2) if ptr and base <= ptr < base + len(self.buf) else "System"
                r[pid] = (os.path.basename(nombre), creado, privada, usuario + nucleo, leido, escrito)
            if not sig:
                break
            pos += sig
        return r

    def leer(self):
        r = mac.procesos() if MAC else self._windows()
        ahora = time.monotonic()
        self.actuales = r
        antes, self.antes = self.antes, (ahora, r)
        if not antes:
            return
        dt, cpus = ahora - antes[0], os.cpu_count()
        g = collections.defaultdict(lambda: [0, 0.0, 0, 0, 0])
        for pid, (nombre, creado, ram, cpu, leido, escrito) in r.items():
            x, a = g[nombre], antes[1].get(pid)
            x[0] += 1
            x[2] += ram
            if a and a[1] == creado:
                x[1] += (cpu - a[3]) / 1e7 / dt / cpus * 100
                x[3] += max(0, leido - a[4]) / dt / 1e6
                x[4] += max(0, escrito - a[5]) / dt / 1e6
        filas = [{"nombre": k, "n": v[0], "cpu": round(v[1], 1), "ram": v[2], "lee": round(v[3], 2),
                  "escribe": round(v[4], 2)} for k, v in g.items()]

        def diez(f):
            return sorted((x for x in filas if f(x) > 0), key=f, reverse=True)[:10]
        self.top = {"cpu": diez(lambda x: x["cpu"]), "ram": diez(lambda x: x["ram"]),
                    "disco": diez(lambda x: x["lee"] + x["escribe"]), "disco_real": self.completo, "total": len(r)}
