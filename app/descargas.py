"""Descargas en curso: navegadores (archivos a medias), Steam y qBittorrent. Solo lectura.

No se abre el historial de ningun navegador: solo se mira el tamano de los archivos a medias.
"""
import collections
import configparser
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

import psutil

from juegos import bibliotecas_steam, leer_manifiesto

MAC = sys.platform == "darwin"
if MAC:
    import mac
else:
    import winreg

PARCIALES = {".part": "Firefox", ".crdownload": "Chrome o Edge", ".opdownload": "Opera", ".partial": "Navegador",
             ".!qb": "qBittorrent", ".!ut": "BitTorrent", ".bc!": "BitComet"}
if MAC:
    PARCIALES[".download"] = "Safari"
RITMO = re.compile(r"^\[(.+?)\] Current download rate: ([\d.]+) Mbps", re.M)


def carpetas():
    if MAC:
        return mac.carpetas_descargas()
    r = []
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as k:
        for v in ("{374DE290-123F-4565-9164-39C4925E467B}", "Desktop"):
            try:
                r.append(os.path.expandvars(winreg.QueryValueEx(k, v)[0]))
            except OSError:
                pass
    return r or [os.path.join(os.path.expanduser("~"), "Downloads")]


class Descargas:
    def __init__(self, historial, al_terminar):
        self.h, self.al_terminar = historial, al_terminar
        self.carpetas = carpetas()
        self.vistas = {}       # clave -> datos de la descarga
        self.muestras = {}     # clave -> [(instante, bytes)]
        self.steam_raiz, self.steam_libs = bibliotecas_steam()
        self.manifiestos = {}  # ruta -> (mtime, datos)
        self.lista, self.avisos, self.errores = [], [], {}

    def _velocidad(self, clave, hecho):
        """MB/s medidos en los ultimos 8 s; None mientras no hay referencia."""
        ahora = time.monotonic()
        m = self.muestras.setdefault(clave, collections.deque())
        m.append((ahora, hecho))
        while len(m) > 2 and ahora - m[0][0] > 8:
            m.popleft()
        dt = ahora - m[0][0]
        return max(0, m[-1][1] - m[0][1]) / dt / 1e6 if dt >= 1.5 else None

    def actualizar(self, nombres_procesos):
        r, avisos = {}, []
        for nombre, f in (("carpetas", self._navegadores), ("steam", self._steam),
                          ("qbittorrent", lambda: self._qbittorrent(nombres_procesos, avisos))):
            try:
                r.update(f())
                self.errores.pop(nombre, None)
            except Exception as e:
                self.errores[nombre] = str(e)
                # Una lectura fallida no significa que la descarga haya terminado
                r.update({k: v for k, v in self.vistas.items() if v["fuente"] == nombre})
        if nombres_procesos & {"bittorrent.exe", "utorrent.exe", "bittorrent", "utorrent"}:
            avisos.append("BitTorrent no ofrece sus datos a otros programas; sus descargas no se pueden mostrar.")
        for k, v in self.vistas.items():
            if k not in r:
                self._cerrar(k, v)
        self.muestras = {k: v for k, v in self.muestras.items() if k in r}
        self.vistas, self.avisos = r, avisos
        self.lista = [self._completar(v) for v in r.values()]

    def _completar(self, v):
        vel, total, hecho = v.get("mbs"), v.get("total"), v["hecho"]
        try:
            libre = psutil.disk_usage(v["destino"] if MAC else os.path.splitdrive(v["destino"])[0] + "\\").free
        except OSError:
            libre = None
        falta = max(0, total - hecho) if total else None
        return {**{k: v.get(k) for k in ("nombre", "programa", "destino", "total", "motivo", "estado")}, "hecho": hecho,
                "mbs": None if vel is None else round(vel, 2), "libre": libre,
                "cabe": None if falta is None or libre is None else libre > falta,
                "segundos": round(falta / vel / 1e6) if falta and vel and vel > 0.01 else None}

    def _cerrar(self, clave, v):
        final, tam = v["nombre"], v["hecho"]
        if v["fuente"] == "carpetas":
            ruta = self._mismo_archivo(v["destino"], clave[1])
            if not ruta:
                self.h.guardar_descarga(final, v["programa"], tam, "cancelada o movida")
                return
            final, tam = os.path.basename(ruta), os.path.getsize(ruta)
        elif not v.get("acabada", False):
            return
        else:
            tam = v.get("total") or tam
        self.h.guardar_descarga(final, v["programa"], tam, "terminada")
        self.al_terminar(final, tam)

    @staticmethod
    def _mismo_archivo(carpeta, ino):
        """Al terminar, el navegador renombra el archivo: sigue siendo el mismo para Windows."""
        try:
            with os.scandir(carpeta) as it:
                for e in it:
                    if e.is_file() and os.path.splitext(e.name)[1].lower() not in PARCIALES and e.inode() == ino:
                        return e.path
        except OSError:
            pass
        return None

    def _navegadores(self):
        r = {}
        for c in self.carpetas:
            try:
                with os.scandir(c) as it:
                    parciales = [e for e in it if os.path.splitext(e.name)[1].lower() in PARCIALES]
            except PermissionError:
                if not MAC:
                    raise
                raise OSError("macOS no deja ver la carpeta Descargas. Permítelo en Ajustes del Sistema > "
                              "Privacidad y seguridad > Archivos y carpetas > PC Local Tracker.") from None
            for e in parciales:
                nombre, ext = os.path.splitext(e.name)
                programa, total = PARCIALES[ext.lower()], None
                try:
                    if programa == "Safari":
                        nombre, s, total = mac.descarga_safari(e.path)
                    else:
                        s = os.stat(e.path)  # stat directo: el listado da tamanos atrasados
                except (OSError, ValueError):
                    continue
                if programa == "Firefox":
                    # nombre.AbCd1234.ext.part; al lado hay un archivo vacio con el nombre definitivo
                    limpio = re.sub(r"\.[\w-]{8}(?=(\.\w+)?$)", "", nombre)
                    if os.path.exists(os.path.join(c, limpio)):
                        nombre = limpio
                elif re.match(r"^(Unconfirmed|Sin confirmar) \d+$", nombre):
                    nombre = "Archivo sin nombre todavía"
                clave = ("a", s.st_ino)
                parada = time.time() - s.st_mtime > 30
                r[clave] = {"fuente": "carpetas", "nombre": nombre, "programa": programa, "destino": c,
                            "hecho": s.st_size, "total": total, "mbs": self._velocidad(clave, s.st_size),
                            "estado": "parada" if parada else "bajando",
                            "motivo": None if total else "El navegador no comunica el tamaño total a otros programas."}
        return r

    def _steam(self):
        r = {}
        for lib in self.steam_libs:
            if not os.path.isdir(lib):
                continue
            with os.scandir(lib) as it:
                archivos = [(e.path, e.stat().st_mtime) for e in it if e.name.startswith("appmanifest_")]
            for ruta, mt in archivos:
                if self.manifiestos.get(ruta, (0,))[0] != mt:
                    self.manifiestos[ruta] = (mt, leer_manifiesto(ruta))
                d = self.manifiestos[ruta][1]
                clave, flags = ("s", ruta), int(d.get("stateflags") or 0)
                total, hecho = int(d.get("bytestodownload") or 0), int(d.get("bytesdownloaded") or 0)
                if flags == 4 or not flags & (2 | 256 | 512 | 1024) or not total:
                    if clave in self.vistas and flags & 4 and not flags & 2:
                        self.vistas[clave]["acabada"] = True
                    continue
                r[clave] = {"fuente": "steam", "nombre": d.get("name", "Juego de Steam"), "programa": "Steam",
                            "destino": lib, "hecho": hecho, "total": total, "mbs": None, "estado": "en cola"}
        if r:
            ritmo = self._ritmo_steam()
            activos = [v for v in r.values() if v["hecho"] < v["total"]]
            if ritmo and activos:
                # Steam descarga de uno en uno: el que ha cambiado mas recientemente
                k = max((k for k in r if r[k]["hecho"] < r[k]["total"]), key=lambda k: self.manifiestos[k[1]][0])
                r[k].update(mbs=ritmo / 8, estado="bajando",
                            motivo="Steam actualiza el progreso y la velocidad cada cierto tiempo, no cada segundo.")
        return r

    def _ritmo_steam(self):
        """Ultima velocidad (Mbps) que Steam anoto en su registro, si es de hace menos de 90 s."""
        ruta = os.path.join(self.steam_raiz, "logs", "content_log.txt")
        with open(ruta, "rb") as f:
            f.seek(max(0, os.path.getsize(ruta) - 65536))
            ultimos = RITMO.findall(f.read().decode("utf-8", "replace"))
        if ultimos:
            t = time.mktime(time.strptime(ultimos[-1][0], "%Y-%m-%d %H:%M:%S"))
            if time.time() - t < 90 and float(ultimos[-1][1]) > 0:
                return float(ultimos[-1][1])
        return None

    def _qbittorrent(self, procesos, avisos):
        if not procesos & {"qbittorrent.exe", "qbittorrent"}:
            return {}
        ini = configparser.RawConfigParser(strict=False)
        ini.read(os.path.join(os.path.join(mac.CASA, ".config") if MAC else os.environ["APPDATA"], "qBittorrent", "qBittorrent.ini"), encoding="utf-8")
        pref = ini["Preferences"] if "Preferences" in ini else {}
        if str(pref.get(r"WebUI\Enabled", "false")).lower() != "true":
            avisos.append("qBittorrent está abierto, pero su interfaz web está desactivada y no se pueden ver sus descargas. Cómo activarla: GUIA.md.")
            return {}
        url = f"http://127.0.0.1:{int(pref.get(r'WebUI\Port', 8080))}/api/v2/torrents/info?filter=all"
        try:
            with urllib.request.urlopen(url, timeout=1.5) as f:
                torrents = json.load(f)
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                avisos.append("qBittorrent pide contraseña. Activa en él «Omitir autenticación para clientes en el host local».")
                return {}
            raise
        r = {}
        for t in torrents:
            clave = ("q", t["hash"])
            if t["progress"] >= 1:
                if clave in self.vistas:
                    self.vistas[clave]["acabada"] = True
                continue
            r[clave] = {"fuente": "qbittorrent", "nombre": t["name"], "programa": "qBittorrent",
                        "destino": t["save_path"], "total": t["size"], "hecho": round(t["size"] * t["progress"]),
                        "mbs": t["dlspeed"] / 1e6, "estado": "bajando" if t["dlspeed"] else "parada"}
        return r
