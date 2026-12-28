"""Detecta los juegos en marcha, mide FPS con PresentMon y guarda los picos de cada partida."""
import collections
import csv
import ctypes as C
import os
import re
import subprocess
import sys
import threading
import time

import psutil

MAC = sys.platform == "darwin"
if MAC:
    import mac
else:
    import winreg

SIN_VENTANA = 0x08000000
PRESENTMON = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "presentmon", "PresentMon.exe")
MAXIMO = 4  # juegos seguidos a la vez
NO_JUEGOS = ("\\wallpaper_engine\\", "\\steamworks shared\\", "\\steamvr\\", "\\aseprite\\")
NO_EXE = re.compile(r"crash|launcher|helper|setup|redist|unins|report|service|webview|cef", re.I)
VDF = re.compile(r'"([^"]+)"\s+"([^"]*)"')


def bibliotecas_steam():
    try:
        if MAC:
            raiz = mac.STEAM
        else:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                raiz = os.path.normpath(winreg.QueryValueEx(k, "SteamPath")[0])
        with open(os.path.join(raiz, "steamapps", "libraryfolders.vdf"), encoding="utf-8") as f:
            rutas = [v.replace("\\\\", "\\") for c, v in VDF.findall(f.read()) if c == "path"]
        return raiz, [os.path.join(r, "steamapps") for r in rutas or [raiz]]
    except OSError:
        return None, []


def leer_manifiesto(ruta):
    with open(ruta, encoding="utf-8", errors="replace") as f:
        d = {}
        for c, v in VDF.findall(f.read()):
            d.setdefault(c.lower(), v)
        return d


def _juegos_windows():
    """Ejecutables que la barra de juegos de Windows reconoce como juego."""
    r = set()
    if MAC:
        return r   # en Mac lo dice cada programa: ver mac.es_app_de_juego
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"System\GameConfigStore\Children") as raiz:
            for i in range(winreg.QueryInfoKey(raiz)[0]):
                try:
                    with winreg.OpenKey(raiz, winreg.EnumKey(raiz, i)) as k:
                        r.add(winreg.QueryValueEx(k, "MatchedExeFullPath")[0].lower())
                except OSError:
                    pass
    except OSError:
        pass
    return r


def _descripcion(exe):
    if MAC:
        return mac.descripcion(exe)
    v = C.WinDLL("version")
    n = v.GetFileVersionInfoSizeW(exe, None)
    if n:
        buf, p, t = C.create_string_buffer(n), C.c_void_p(), C.c_uint()
        v.GetFileVersionInfoW(exe, 0, n, buf)
        if v.VerQueryValueW(buf, r"\VarFileInfo\Translation", C.byref(p), C.byref(t)) and t.value >= 4:
            idioma, pagina = (C.c_ushort * 2).from_address(p.value)
            for campo in ("ProductName", "FileDescription"):
                if v.VerQueryValueW(buf, f"\\StringFileInfo\\{idioma:04x}{pagina:04x}\\{campo}", C.byref(p), C.byref(t)) and t.value > 1:
                    s = C.wstring_at(p.value).strip()
                    if s:
                        return s
    return None


class MedidorFPS:
    """Lee los fotogramas que PresentMon ve presentar al juego."""

    def __init__(self, pid, sesion):
        self.sesion = sesion
        self.lock = threading.Lock()
        self.ultimos = collections.deque()      # (llegada, cadena, ms)
        self.cuenta = collections.Counter()     # milisegundos en decimas -> fotogramas
        self.total = self.suma = 0
        self.error = None
        self.proc = subprocess.Popen(
            [PRESENTMON, "--process_id", str(pid), "--output_stdout", "--no_console_stats", "--v1_metrics",
             "--session_name", sesion, "--stop_existing_session", "--terminate_on_proc_exit",
             # Sin --no_track_display: ese seguimiento es el que ve los juegos OpenGL y Vulkan
             "--no_track_input", "--no_track_gpu"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            errors="replace", creationflags=SIN_VENTANA)
        threading.Thread(target=self._leer, daemon=True).start()

    def _leer(self):
        try:
            filas = csv.reader(self.proc.stdout)
            cab = [c.lower() for c in next(filas, [])]
            if "msbetweenpresents" not in cab:
                self.error = "PresentMon no pudo medir: " + (self.proc.stderr.read().strip()[:200] or "sin respuesta")
                return
            i, j = cab.index("msbetweenpresents"), cab.index("swapchainaddress")
            for f in filas:
                try:
                    ms = float(f[i])
                except (ValueError, IndexError):
                    continue
                if not 0 < ms < 5000:
                    continue
                with self.lock:
                    self.ultimos.append((time.monotonic(), f[j], ms))
        except Exception as e:
            self.error = f"PresentMon se detuvo: {e}"

    def segundo(self, contar):
        """(fps, frametime medio, peor frametime) de los fotogramas llegados desde la ultima llamada.
        contar: si entran en la media de la partida."""
        with self.lock:
            lote, self.ultimos = self.ultimos, collections.deque()
        if not lote:
            return None
        principal = collections.Counter(c for _, c, _ in lote).most_common(1)[0][0]
        ms = [m for _, c, m in lote if c == principal]
        if contar:
            for m in ms:
                self.cuenta[round(m * 10)] += 1
            self.total += len(ms)
            self.suma += sum(ms)
        return round(1000 * len(ms) / sum(ms), 1), round(sum(ms) / len(ms), 2), round(max(ms), 1)

    def resumen(self):
        if not self.total:
            return {}
        quedan, limite = max(1, self.total // 100), 0
        for decimas in sorted(self.cuenta, reverse=True):
            quedan -= self.cuenta[decimas]
            limite = decimas
            if quedan <= 0:
                break
        return {"media": round(1000 * self.total / self.suma, 1), "bajo1": round(10000 / limite, 1) if limite else None}

    def cerrar(self):
        if self.proc.poll() is None:
            # Cierre ordenado: PresentMon detiene su sesion de medida y termina
            subprocess.run([PRESENTMON, "--terminate_existing_session", "--session_name", self.sesion],
                           capture_output=True, timeout=4, creationflags=SIN_VENTANA)
            try:
                self.proc.wait(2)
            except subprocess.TimeoutExpired:
                self.proc.kill()


class Juegos:
    PICOS = ("cpu", "cpu_temp", "gpu", "gpu_temp", "gpu_w", "vram", "ram")

    def __init__(self, historial, admin):
        self.h, self.admin = historial, admin
        self.rutas, self.conocidos, self.t_conocidos = {}, set(), -1e9
        self.partidas = {}       # grupo -> partida; un grupo es un juego, aunque abra varios procesos
        self.principal = None    # grupo del ultimo juego que has tenido en primer plano
        self.cerrado = False
        self.t_horas = None
        self.lock = threading.RLock()

    def _es_juego(self, exe):
        e = exe.lower().replace("/", "\\")
        if e.rsplit("\\", 1)[-1] in self.h.juegos_extra:
            return True
        if any(x in e for x in NO_JUEGOS) or NO_EXE.search(e.rsplit("\\", 1)[-1]):
            return False
        return "\\steamapps\\common\\" in e or e in self.conocidos or MAC and mac.es_app_de_juego(exe)

    def _nombre(self, exe):
        m = re.search(r"^(.*[\\/]steamapps)[\\/]common[\\/]([^\\/]+)[\\/]", exe, re.I)
        if m:
            for f in os.listdir(m.group(1)):
                if f.startswith("appmanifest_"):
                    d = leer_manifiesto(os.path.join(m.group(1), f))
                    if d.get("installdir", "").lower() == m.group(2).lower():
                        return d.get("name") or m.group(2)
            return m.group(2)
        try:
            return _descripcion(exe) or os.path.splitext(os.path.basename(exe))[0]
        except OSError:
            return os.path.splitext(os.path.basename(exe))[0]

    def buscar(self, procesos):
        """procesos: pid -> (nombre, creacion, ram, ...). Solo consulta la ruta de los nuevos."""
        if time.monotonic() - self.t_conocidos > 60:
            nuevos = _juegos_windows() | self.h.juegos_extra
            if nuevos != self.conocidos:
                self.conocidos, self.rutas = nuevos, {}
            self.t_conocidos = time.monotonic()
        vivos = {}  # grupo -> {(pid, creacion): ram}
        for pid, p in procesos.items():
            k = (pid, p[1])
            if k not in self.rutas:
                try:
                    exe = psutil.Process(pid).exe()
                except (psutil.Error, OSError):
                    exe = p[0]  # proceso protegido: solo se conoce su nombre
                self.rutas[k] = exe if exe and self._es_juego(exe) else None
            if self.rutas[k]:
                vivos.setdefault(self._grupo(self.rutas[k]), {})[k] = p[2]
        self.rutas = {k: v for k, v in self.rutas.items() if k[0] in procesos}
        self._terminar([g for g, p in list(self.partidas.items()) if p["k"] not in vivos.get(g, ())])
        # Los abiertos mas recientemente primero, por si hubiera mas del maximo
        for g in sorted(vivos, key=lambda g: -max(k[1] for k in vivos[g])):
            if g not in self.partidas and len(self.partidas) < MAXIMO:
                self._empezar(g, max(vivos[g], key=vivos[g].get))

    @staticmethod
    def _grupo(exe):
        e = exe.lower()
        m = re.match(r".*[\\/]steamapps[\\/]common[\\/][^\\/]+", e)
        return m.group(0) if m else MAC and mac.app_de(e) or e

    def _empezar(self, g, k):
        exe = self.rutas[k]
        p = {"k": k, "nombre": self._nombre(exe), "exe": os.path.basename(exe), "inicio": int(time.time()),
             "picos": {}, "medidor": None, "reciente": collections.deque(maxlen=120)}
        with self.lock:
            if self.cerrado:
                return
            if self.admin and not MAC and os.path.exists(PRESENTMON):
                usadas = {x["medidor"].sesion for x in self.partidas.values() if x["medidor"]}
                sesion = next(s for s in (f"PanelPC{i}" for i in range(1, MAXIMO + 1)) if s not in usadas)
                try:
                    p["medidor"] = MedidorFPS(k[0], sesion)
                except OSError as e:
                    p["error"] = f"No se pudo abrir PresentMon: {e}"
            self.partidas[g] = p

    def terminar(self):
        with self.lock:
            self.cerrado = True
            grupos = list(self.partidas)
        self._terminar(grupos)

    def _terminar(self, grupos):
        with self.lock:
            fin = [self.partidas.pop(g) for g in grupos if g in self.partidas]
        for p in fin:
            if time.time() - p["inicio"] >= 60:
                m = p["medidor"]
                self.h.guardar_partida(p["nombre"], p["inicio"], {**p["picos"], **(m.resumen() if m else {})})
        # Sin el candado y a la vez, para no frenar la medida de los otros juegos
        hilos = [threading.Thread(target=self._cerrar, args=(p["medidor"],)) for p in fin if p["medidor"]]
        for h in hilos:
            h.start()
        for h in hilos:
            h.join()

    @staticmethod
    def _cerrar(m):
        try:
            m.cerrar()
        except (OSError, subprocess.SubprocessError):
            pass

    def _elegir_principal(self):
        """El juego que tienes delante o, si estas en otra ventana, el ultimo que tuviste.
        Devuelve el que esta delante ahora mismo, o None."""
        if MAC:
            pid = mac.pid_delante() if self.partidas else None
        else:
            p = C.c_ulong()
            C.windll.user32.GetWindowThreadProcessId(C.c_void_p(C.windll.user32.GetForegroundWindow()), C.byref(p))
            pid = p.value
        exe = next((v for k, v in list(self.rutas.items()) if k[0] == pid), None)
        if exe and self._grupo(exe) in self.partidas:
            self.principal = self._grupo(exe)
            return self.principal
        if self.principal not in self.partidas:
            self.principal = max(self.partidas, key=lambda g: self.partidas[g]["k"][1], default=None)

    def recientes(self):
        with self.lock:
            return {str(p["k"][0]): list(p["reciente"]) for p in self.partidas.values()}

    def segundo(self, valores):
        """Los picos son del PC entero: solo se apuntan al juego principal, no al que dejas de fondo."""
        with self.lock:
            delante, ahora = self._elegir_principal(), time.monotonic()
            # Tope de 5 s: tras suspender el PC, las horas dormido no cuentan como juego
            dt = min(5, ahora - self.t_horas) if self.t_horas else 0
            self.t_horas = ahora
            for g, p in self.partidas.items():
                self.h.sumar_juego(p["nombre"], dt if g == delante else 0, dt)
            return [self._leer(p, g == self.principal, valores) for g, p in self.partidas.items()]

    def _leer(self, p, principal, valores):
        m = p["medidor"]
        if principal:
            for k in self.PICOS:
                v = valores.get(k)
                if v is not None:
                    p["picos"][k] = max(v, p["picos"].get(k, v))
        f = m.segundo(principal) if m else None
        p["reciente"].append([round(time.time(), 1), *(f or (None, None, None))])
        motivo = None
        if not f:
            if MAC:
                motivo = "macOS no deja que otro programa mida los FPS de un juego."
            elif not self.admin:
                motivo = "Medir FPS necesita permisos de administrador. Abre el panel como administrador."
            elif not os.path.exists(PRESENTMON):
                motivo = "Falta PresentMon. Vuelve a instalar el panel."
            else:
                motivo = p.get("error") or (m and m.error) or "El juego no está dibujando fotogramas ahora mismo."
        return {"id": str(p["k"][0]), "nombre": p["nombre"], "exe": p["exe"], "inicio": p["inicio"], "picos": p["picos"],
                "principal": principal, "fps": f[0] if f else None, "ms": f[1] if f else None,
                "ms_peor": f[2] if f else None, "resumen": m.resumen() if m else {}, "motivo": motivo}
