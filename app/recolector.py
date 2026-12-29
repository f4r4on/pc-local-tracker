"""Recoge los datos reales del PC. Cada bloque falla por separado sin tumbar al resto."""
import collections
import hashlib
import json
import os
import subprocess
import sys
import threading
import time

import psutil

MAC = sys.platform == "darwin"
if MAC:
    import mac as windows
else:
    import windows
from alarmas import Alarmas
from descargas import Descargas
from dispositivos import Dispositivos, RedLocal
from energia import Energia
from juegos import Juegos
from procesos import Procesos

AQUI = os.path.dirname(os.path.abspath(__file__))
SIN_VENTANA = 0x08000000
POWERSHELL = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), r"System32\WindowsPowerShell\v1.0\powershell.exe")

PS_DISCOS = r"""
$ErrorActionPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$part = Get-Partition | Where-Object DriveLetter | ForEach-Object {
  $v = Get-Volume -DriveLetter $_.DriveLetter
  [pscustomobject]@{ disco=[int]$_.DiskNumber; letra=[string]$_.DriveLetter; etiqueta=[string]$v.FileSystemLabel } }
$fis = Get-PhysicalDisk | ForEach-Object {
  $p = $_.CimInstanceProperties
  $x = $null; if ($env:PANEL_ADMIN -eq '1') { $x = $_ | Get-StorageReliabilityCounter }
  [pscustomobject]@{ numero=[int]$_.DeviceId; nombre=[string]$_.FriendlyName; id=[string]$_.UniqueId
    tam=[long]$_.Size; salud=[int]$p['HealthStatus'].Value; tipo=[int]$p['MediaType'].Value; bus=[int]$p['BusType'].Value
    temp=$x.Temperature; horas=$x.PowerOnHours; lectura_mal=$x.ReadErrorsUncorrected; escritura_mal=$x.WriteErrorsUncorrected } }
@{ particiones=@($part); discos=@($fis) } | ConvertTo-Json -Depth 4 -Compress
"""
PS_SISTEMA = r"""
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$c = Get-CimInstance Win32_Processor | Select-Object -First 1
$b = Get-CimInstance Win32_BaseBoard; $o = Get-CimInstance Win32_OperatingSystem
@{ cpu=$c.Name.Trim(); nucleos=$c.NumberOfCores; hilos=$c.NumberOfLogicalProcessors; placa=$b.Product; windows=$o.Caption } | ConvertTo-Json -Compress
"""
SALUD = {0: "Correcta", 1: "Advertencia", 2: "En mal estado"}
BUS = {7: "USB", 11: "SATA", 17: "NVMe"}


def powershell(guion):
    entorno = {**os.environ, "PANEL_ADMIN": "1" if windows.es_admin() else "0"}
    r = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", guion],
                       capture_output=True, timeout=60, creationflags=SIN_VENTANA, env=entorno)
    return json.loads(r.stdout.decode("utf-8", "replace"))

# LibreHardwareMonitor llama distinto a estos sensores en cada marca: Intel "CPU Package"; AMD, los demas.
CPU_TEMP = ("CPU Package", "Core (Tctl/Tdie)", "Core (Tdie)", "Core (Tctl)", "Core Max", "CPU Cores")
CPU_VATIOS = ("CPU Package", "Package")


def elegir_gpu(gpus):
    """La grafica principal: NVIDIA si la hay; si no, la que tenga mas memoria propia (no la integrada)."""
    def memoria(g):
        d = g["datos"]
        return d.get("SmallData/GPU Memory Total") or d.get("SmallData/D3D Dedicated Memory Total") or 0
    return max(gpus, key=lambda g: (g["marca"] == "GpuNvidia", memoria(g)), default=None)


def leer_gpu_lhm(g):
    """Datos de una grafica segun LibreHardwareMonitor. Lo que no ofrece queda en None."""
    d = g["datos"]

    def dato(tipo, *nombres, cero=False):
        return next((d[f"{tipo}/{n}"] for n in nombres if d.get(f"{tipo}/{n}") is not None
                     and (cero or d[f"{tipo}/{n}"] > 0)), None)
    total = dato("SmallData", "GPU Memory Total", "D3D Dedicated Memory Total")
    usada = dato("SmallData", "GPU Memory Used", "D3D Dedicated Memory Used", cero=True) if total else None
    pct = dato("Control", "GPU Fan", cero=True)
    return {
        "uso": dato("Load", "GPU Core", "D3D 3D", cero=True),
        "vram_usada": int(usada * 2**20) if usada is not None else None, "vram_total": int(total * 2**20) if total else None,
        "vram_pct": round(usada * 100 / total, 1) if usada is not None else None,
        "temp": dato("Temperature", "GPU Core"),
        "punto_caliente": dato("Temperature", "GPU Hot Spot"),
        "temp_mem": dato("Temperature", "GPU Memory Junction", "GPU Memory"),
        "vatios": dato("Power", "GPU Total", "GPU Package", "GPU PPT", "GPU Power"), "vatios_max": None,
        "mhz": dato("Clock", "GPU Core"), "mhz_mem": dato("Clock", "GPU Memory"),
        "ventilador_pct": round(pct) if pct is not None else None,
        "ventiladores": [{"nombre": k[4:], "rpm": v} for k, v in d.items() if k.startswith("Fan/")],
    }


class Recolector:
    def __init__(self, historial):
        self.h = historial
        self.parar = threading.Event()
        self.errores = {}
        self.admin = windows.es_admin()
        self.pawnio = windows.pawnio_instalado()
        self.sistema = {"admin": self.admin, "pawnio": self.pawnio}
        self.mac = None   # ultima lectura propia de Mac (GPU y nucleos)
        self.lhm, self.lhm_ts, self.lhm_error, self.proc = [], 0, None, None
        self.inventario, self.particiones, self.numeros = [], [], None
        self.sens_disco, self.espacio = {}, {}
        self.pedir_inventario = threading.Event()
        self.red_nombre = self.router = None
        self.pings = collections.deque(maxlen=60)
        self.ping_ms = self.ping_router = None
        self.fallos_desde = None
        self.ping_iniciado = False
        self.reciente = collections.deque(maxlen=120)
        self.estado = {}
        self.avisos, self.alarmas = Avisos(historial), Alarmas(historial)
        self.procesos, self.juegos = Procesos(self.admin), Juegos(historial, self.admin)
        self.disp, self.lan = Dispositivos(historial), RedLocal()
        self.energia = self._intentar("energia", lambda: Energia(historial))
        self.pantalla = self._intentar("pantalla", windows.Pantalla)
        self.descargas = self._intentar("descargas", lambda: Descargas(historial, self._descarga_terminada))
        self.noticias = collections.deque(maxlen=20)
        self.velocidad = None  # lo asigna el servidor
        self._io = self._red = None
        self.frec = None
        self.gpus = []    # graficas que ve LibreHardwareMonitor
        self.nvml, self.nvml_reintento = None, 0
        if not MAC:
            self._intentar("frecuencia", self._abrir_frecuencia)

    def _intentar(self, nombre, f, defecto=None):
        try:
            r = f()
            self.errores.pop(nombre, None)
            return r
        except Exception as e:
            self.errores[nombre] = str(e) or type(e).__name__
            return defecto

    # ----- arranque y cierre -----
    def iniciar(self):
        for f in (self._bucle_principal, self._bucle_ping, self._bucle_discos, self._bucle_lhm,
                  self._bucle_procesos, self._bucle_equipo):
            threading.Thread(target=f, daemon=True, name=f.__name__).start()

    def detener(self):
        if self.parar.is_set():
            return
        self.parar.set()
        self._intentar("alarmas", self.alarmas.cerrar)
        self._intentar("juegos", self.juegos.terminar)
        if self.energia:
            self._intentar("energia", self.energia.volcar)
        p = self.proc
        if p and p.poll() is None:
            if MAC:
                p.terminate()
            else:
                p.stdin.close()  # el lector termina solo al cerrarse su entrada
            try:
                p.wait(3)
            except subprocess.TimeoutExpired:
                p.kill()
        self.h.guardar_si_toca(forzar=True)

    def quitar_avisos(self, ids, quitado):
        """Los quita de la parte de arriba; siguen en el registro."""
        self.h.quitar_avisos(ids, quitado)
        self.avisos.quitar(ids, quitado)
        for x in list(self.noticias):
            if x["id"] in ids:
                x["quitado"] = quitado

    def _abrir_frecuencia(self):
        self.frec = windows.FrecuenciaCPU(psutil.cpu_count())

    def _abrir_nvml(self):
        import pynvml
        pynvml.nvmlInit()
        self.nvml, self.gpu = pynvml, pynvml.nvmlDeviceGetHandleByIndex(0)
        self.sistema["gpu"] = pynvml.nvmlDeviceGetName(self.gpu)

    # ----- procesos, juegos, descargas y dispositivos -----
    def _bucle_procesos(self):
        while not self.parar.is_set():
            self._intentar("procesos", self.procesos.leer)
            self._intentar("juegos", lambda: self.juegos.buscar(self.procesos.actuales))
            self.parar.wait(3)

    def _bucle_equipo(self):
        while not self.parar.is_set():
            self._intentar("dispositivos", self.disp.actualizar)
            if self.descargas:
                nombres = {p[0].lower() for p in list(self.procesos.actuales.values())}
                self._intentar("descargas", lambda: self.descargas.actualizar(nombres))
            self.parar.wait(2)

    def _descarga_terminada(self, nombre, tam):
        a = self.h.ajustes["descarga"]
        if a["activo"] and tam >= a["valor"] * 1e6:
            mensaje = f"Descarga terminada: {nombre}"
            self.noticias.append({"id": self.h.anotar_suceso("descarga", mensaje), "mensaje": mensaje,
                                  "inicio": int(time.time())})

    # ----- LibreHardwareMonitor -----
    def _bucle_lhm(self):
        espera = 10
        while not self.parar.is_set():
            try:
                orden = ([windows.MACMON, "-i", "2000", "pipe", "--soc-info"] if MAC
                         else [sys.executable, "-E", "-s", os.path.join(AQUI, "lector_lhm.py")])
                self.proc = subprocess.Popen(orden, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                             stderr=subprocess.DEVNULL, creationflags=0 if MAC else SIN_VENTANA)
                for linea in self.proc.stdout:
                    try:
                        d = json.loads(linea)
                    except ValueError:
                        continue
                    if MAC:
                        d["sensores"], self.mac = windows.leer_macmon(d)
                        if d.get("soc"):
                            self.sistema["gpu"] = f"GPU de {d['soc']['gpu_cores']} núcleos" if d["soc"].get("gpu_cores") else None
                    if "error" in d:
                        self.lhm_error = d["error"]
                    else:
                        self.gpus = d.get("gpus", [])
                        self.lhm, self.lhm_ts, self.lhm_error = d["sensores"], time.monotonic(), None
                        espera = 10
                self.proc.wait()
            except Exception as e:
                self.lhm_error = str(e)
            if self.parar.is_set():
                return
            self.lhm_error = self.lhm_error or f"{'macmon' if MAC else 'LibreHardwareMonitor'} se cerró inesperadamente; se reintentará."
            self.parar.wait(espera)
            espera = min(espera * 2, 600)

    def _sensor(self, hw, tipo, nombre=None):
        """Lista de (nombre, valor) de una lectura reciente de LibreHardwareMonitor."""
        if time.monotonic() - self.lhm_ts > 15:
            return []
        return [(n, v) for h, t, n, v in self.lhm if h == hw and t == tipo and (nombre is None or n == nombre)]

    def _primero(self, hw, tipo, nombres):
        """Valor del primer sensor de la lista que tenga lectura real, por orden de preferencia."""
        valores = {n: v for n, v in reversed(self._sensor(hw, tipo)) if v > 0}
        return next((valores[n] for n in nombres if n in valores), None)

    def _motivo_placa(self):
        if self.lhm_error:
            return self.lhm_error
        if MAC:
            if self.mac and self.mac["virtual"]:
                return "Este Mac es virtual y no tiene sensores."
            if self.mac and not self.mac["ventiladores"]:
                return "Este Mac no tiene ventiladores o macOS no ofrece su lectura."
            return "Los ventiladores están parados." if self.mac else "Esperando la primera lectura de macmon."
        falta = []
        if not self.pawnio:
            falta.append("instalar el controlador PawnIO")
        if not self.admin:
            falta.append("abrir el panel como administrador")
        if falta:
            return "Necesita permisos de administrador. Falta " + " y ".join(falta) + " (ver GUIA.md)."
        return "LibreHardwareMonitor no encuentra este sensor en tu placa."

    def _motivo_cpu(self):
        if MAC and self.mac and not self.mac["virtual"] and not self.lhm_error:
            return "macmon no encuentra este sensor en tu Mac."
        return self._motivo_placa().replace("en tu placa", "en tu procesador")

    def _motivo_gpu(self):
        if self.nvml:
            return "El controlador de NVIDIA no da este dato en tu tarjeta."
        if self.lhm_error:
            return self.lhm_error
        if not self.lhm_ts:
            return "Esperando la primera lectura."
        return ("Tu tarjeta gráfica o su controlador no dan este dato." if self.gpus
                else "No se ha encontrado ninguna tarjeta gráfica compatible. Comprueba que su controlador está instalado.")

    def _motivo_vram(self):
        if self.nvml and not self.lhm_error and self.lhm_ts:
            return ("LibreHardwareMonitor no puede leerla en tu tarjeta. NVIDIA no publica cómo obtenerla y solo funciona "
                    "en algunos modelos, sobre todo con memoria GDDR6X o posterior. No significa que la tarjeta esté mal.")
        return self._motivo_gpu()

    # ----- cada segundo -----
    def _bucle_principal(self):
        # La primera lectura de CPU siempre es 0: se descarta. psutil la guarda por hilo, por eso va aqui.
        psutil.cpu_percent(percpu=True)
        self.parar.wait(1)
        siguiente = time.monotonic()
        while not self.parar.is_set():
            self._intentar("panel", self._muestra)
            siguiente = max(siguiente + 1, time.monotonic() + 0.2)
            self.parar.wait(siguiente - time.monotonic())

    def _muestra(self):
        cpu = self._intentar("cpu", self._cpu, {})
        ram = self._intentar("ram", self._ram, {})
        gpu = self._intentar("gpu", self._gpu, {})
        discos = self._intentar("discos", self._discos, [])
        red = self._intentar("red", self._leer_red, {})
        placa = {
            "ventiladores": [{"nombre": n, "rpm": v} for h, t, n, v in self.lhm
                             if h == "SuperIO" and t == "Fan" and v > 0],
            "temps": [{"nombre": n, "temp": v} for h, t, n, v in self.lhm
                      if h == "SuperIO" and t == "Temperature" and 0 < v < 120],
        } if time.monotonic() - self.lhm_ts < 15 else {"ventiladores": [], "temps": []}

        a = self.h.anotar
        a("cpu", cpu.get("uso")), a("cpu_temp", cpu.get("temp")), a("cpu_w", cpu.get("vatios"))
        a("gpu", gpu.get("uso")), a("gpu_temp", gpu.get("temp")), a("gpu_w", gpu.get("vatios"))
        a("ram", ram.get("pct")), a("vram", gpu.get("vram_pct"))
        a("bajada", red.get("bajada")), a("subida", red.get("subida"))
        for d in discos:
            a("disco_r:" + d["id"], d["lectura"]), a("disco_w:" + d["id"], d["escritura"])
            a("disco_t:" + d["id"], d["temp"])
        self._intentar("historial", self.h.guardar_si_toca)
        activos = self._intentar("avisos", lambda: self.avisos.evaluar(cpu, gpu, discos, red), [])

        juegos = self._intentar("fps", lambda: self.juegos.segundo({
            "cpu": cpu.get("uso"), "cpu_temp": cpu.get("temp"), "gpu": gpu.get("uso"), "gpu_temp": gpu.get("temp"),
            "gpu_w": gpu.get("vatios"), "vram": gpu.get("vram_pct"), "ram": ram.get("pct")}), [])
        if self.energia:
            self._intentar("energia", lambda: self.energia.segundo(
                cpu.get("vatios"), gpu.get("vatios"), self.disp.lista, self.pantalla.encendida if self.pantalla else None))
        ts = round(time.time(), 1)
        self.reciente.append([ts, cpu.get("uso"), gpu.get("uso"), ram.get("pct"), red.get("bajada"), red.get("subida"),
                              cpu.get("temp"), gpu.get("temp")])
        self.estado = {
            "ts": ts, "sistema": self.sistema, "cpu": cpu, "ram": ram, "gpu": gpu, "placa": placa,
            "discos": discos, "red": red, "avisos": activos, "errores": dict(self.errores),
            "motivos": {"placa": self._motivo_placa(), "cpu": self._motivo_cpu(),
                        "gpu": None if MAC else self._motivo_gpu(), "vram": None if MAC else self._motivo_vram(),
                        "lhm": self.lhm_error or ("macOS no ofrece este sensor." if MAC else "LibreHardwareMonitor no ofrece este sensor.")},
            "energia": self.energia.ahora() if self.energia else None,
            "velocidad": self.velocidad.estado if self.velocidad else None,
            "juegos": juegos, "alarmas": self._intentar("alarmas", self.alarmas.revisar), "procesos": self.procesos.top, "dispositivos": self.disp.lista, "lan": self.lan.estado,
            "descargas": {"lista": self.descargas.lista, "avisos": self.descargas.avisos,
                          "errores": list(self.descargas.errores.values()),
                          "carpetas": self.descargas.carpetas} if self.descargas else None,
            "noticias": [x for x in list(self.noticias) if time.time() - x["inicio"] < 60 and not x.get("quitado")],
        }

    def _cpu(self):
        nucleos = psutil.cpu_percent(percpu=True)
        uso = round(sum(nucleos) / len(nucleos), 1)
        mhz = self._intentar("frecuencia", self.frec.leer) if self.frec else None
        if MAC and self.mac and time.monotonic() - self.lhm_ts < 15:
            propios = self.mac["nucleos"]
            if propios and all(f for _, f in propios):   # uso y frecuencia del mismo nucleo, de la misma lectura
                nucleos, f = [u for u, _ in propios], [f for _, f in propios]
                mhz = [round(sum(f) / len(f)), *f]
        # Sin controlador, LibreHardwareMonitor devuelve 0 en estos sensores: no es una lectura real.
        temp = self._primero("Cpu", "Temperature", CPU_TEMP)
        vatios = self._primero("Cpu", "Power", CPU_VATIOS)
        return {"uso": uso, "nucleos": nucleos,
                "mhz": mhz[0] if mhz else None, "mhz_nucleos": mhz[1:] if mhz else None,
                "temp": temp, "vatios": vatios}

    def _ram(self):
        m = psutil.virtual_memory()
        return {"usada": m.total - m.available, "total": m.total, "pct": m.percent}

    def _gpu(self):
        if MAC:
            return dict(self.mac["gpu"]) if self.mac and time.monotonic() - self.lhm_ts < 15 else {}
        # NVIDIA se lee con su propia biblioteca; el resto de marcas, con LibreHardwareMonitor.
        if self.nvml is None and time.monotonic() >= self.nvml_reintento:
            try:
                self._abrir_nvml()
            except Exception:  # no hay grafica NVIDIA o su controlador se esta actualizando
                self.nvml_reintento = time.monotonic() + 30
        n = self.nvml
        if n is None:
            g = elegir_gpu(self.gpus) if time.monotonic() - self.lhm_ts < 15 else None
            if g is None:
                return {}
            self.sistema["gpu"] = g["nombre"]
            return leer_gpu_lhm(g)

        def leer(f):
            try:
                return f()
            except n.NVMLError as e:
                if isinstance(e, n.NVMLError_NotSupported):
                    return None
                self.nvml = None  # por ejemplo, tras actualizar el controlador: se reabre
                raise
        g = self.gpu
        uso = leer(lambda: n.nvmlDeviceGetUtilizationRates(g))
        mem = leer(lambda: n.nvmlDeviceGetMemoryInfo(g))
        vatios = leer(lambda: n.nvmlDeviceGetPowerUsage(g))
        maxw = leer(lambda: n.nvmlDeviceGetEnforcedPowerLimit(g))

        def lhm(nombre):
            return next((v for _, v in self._sensor("GpuNvidia", "Temperature", nombre) if v > 0), None)
        return {
            "uso": uso.gpu if uso else None,
            "vram_usada": mem.used if mem else None, "vram_total": mem.total if mem else None,
            "vram_pct": round(mem.used * 100 / mem.total, 1) if mem else None,
            "temp": leer(lambda: n.nvmlDeviceGetTemperature(g, n.NVML_TEMPERATURE_GPU)),
            "punto_caliente": lhm("GPU Hot Spot"), "temp_mem": lhm("GPU Memory Junction"),
            "vatios": round(vatios / 1000, 1) if vatios is not None else None,
            "vatios_max": round(maxw / 1000) if maxw else None,
            "mhz": leer(lambda: n.nvmlDeviceGetClockInfo(g, n.NVML_CLOCK_GRAPHICS)),
            "mhz_mem": leer(lambda: n.nvmlDeviceGetClockInfo(g, n.NVML_CLOCK_MEM)),
            "ventilador_pct": leer(lambda: n.nvmlDeviceGetFanSpeed(g)),
            "ventiladores": [{"nombre": x, "rpm": v} for x, v in self._sensor("GpuNvidia", "Fan")],
        }

    # ----- discos -----
    def _discos(self):
        ahora = time.monotonic()
        prefijo = "disk" if MAC else "PhysicalDrive"
        io = {int(k[len(prefijo):]): v for k, v in psutil.disk_io_counters(perdisk=True, nowrap=False).items()
              if k.startswith(prefijo) and k[len(prefijo):].isdigit()}
        if self.numeros is not None and set(io) != self.numeros:
            self.pedir_inventario.set()  # se ha conectado o quitado un disco
        self.numeros = set(io)
        antes, self._io = self._io, (ahora, io)
        lista = []
        for d in self.inventario:
            n = d["numero"]
            if n not in io:
                continue
            r = w = None
            if antes and n in antes[1]:
                dt, a, b = ahora - antes[0], antes[1][n], io[n]
                if b.read_bytes >= a.read_bytes and b.write_bytes >= a.write_bytes:
                    r = round((b.read_bytes - a.read_bytes) / dt / 1e6, 2)
                    w = round((b.write_bytes - a.write_bytes) / dt / 1e6, 2)
            s = self.sens_disco.get(d["id"], {})
            lista.append({**d, "lectura": r, "escritura": w, "temp": s.get("temp") or d["temp_admin"],
                          "nvme": s.get("nvme"), "unidades": [
                              {**p, **self.espacio.get(p["letra"], {"total": None, "libre": None})}
                              for p in self.particiones if p["disco"] == n]})
        return lista

    def _leer_inventario(self):
        if MAC:
            self.inventario, self.particiones = windows.inventario_discos()
            return
        j = powershell(PS_DISCOS)
        discos = []
        for d in j["discos"]:
            discos.append({
                "numero": d["numero"], "nombre": d["nombre"], "tam": d["tam"],
                "id": hashlib.sha1((d["id"] + d["nombre"]).encode()).hexdigest()[:10],
                "salud": SALUD.get(d["salud"]), "bus": BUS.get(d["bus"], "Otro"),
                "tipo": {3: "HDD", 4: "SSD"}.get(d["tipo"]), "temp_admin": d["temp"] or None,
                "horas": d["horas"], "errores_sin_corregir":
                    None if d["lectura_mal"] is None else d["lectura_mal"] + (d["escritura_mal"] or 0)})
        self.particiones = sorted(j["particiones"], key=lambda p: p["letra"])
        self.inventario = sorted(discos, key=lambda d: d["numero"])

    def _bucle_discos(self):
        def sistema():
            self.sistema.update(windows.sistema() if MAC else powershell(PS_SISTEMA))
        self._intentar("sistema", sistema)
        t_inv = t_temp = -1e9
        while not self.parar.is_set():
            ahora = time.monotonic()
            if self.pedir_inventario.is_set() or ahora - t_inv > 900:
                self.pedir_inventario.clear()
                self._intentar("inventario de discos", self._leer_inventario)
                t_inv, t_temp = ahora, -1e9
            if ahora - t_temp >= 30:
                t_temp = ahora
                for d in self.inventario:
                    self.sens_disco[d["id"]] = self._intentar(
                        "temperatura de discos", lambda: windows.sensores_disco(d["numero"]), {})
                espacio = {}
                for p in self.particiones:
                    try:
                        u = psutil.disk_usage(p["letra"] if MAC else p["letra"] + ":\\")
                        espacio[p["letra"]] = {"total": u.total, "libre": u.free}
                    except OSError:
                        pass  # unidad recien quitada o bloqueada: queda como no disponible
                self.espacio = espacio
            self.pedir_inventario.wait(5)

    # ----- red -----
    def _leer_red(self):
        ahora = time.monotonic()
        nombre = self.red_nombre
        c = psutil.net_io_counters(pernic=True, nowrap=False).get(nombre) if nombre else None
        antes, self._red = self._red, (ahora, nombre, c)
        bajada = subida = None
        if c and antes and antes[1] == nombre and antes[2]:
            db, ds = c.bytes_recv - antes[2].bytes_recv, c.bytes_sent - antes[2].bytes_sent
            if db >= 0 and ds >= 0:
                dt = ahora - antes[0]
                bajada, subida = round(db * 8 / dt / 1e6, 3), round(ds * 8 / dt / 1e6, 3)
                self.h.sumar_red(db, ds)
        pings = list(self.pings)
        return {
            "adaptador": nombre, "router": self.router, "bajada": bajada, "subida": subida,
            "ping": self.ping_ms, "ping_router": self.ping_router,
            "perdida": round(100 * pings.count(False) / len(pings), 1) if pings else None,
            "muestras": len(pings),
            "conectado": None if not self.ping_iniciado else self.fallos_desde is None,
            "caida_seg": round(ahora - self.fallos_desde) if self.fallos_desde else 0,
        }

    def _bucle_ping(self):
        vuelta = 0
        while not self.parar.is_set():
            def medir():
                if vuelta % 5 == 0:
                    self.red_nombre, self.router = windows.ruta_internet()
                ms = windows.ping("1.1.1.1")
                hay = ms is not None
                self.pings.append(hay)
                self.ping_ms = ms
                self.h.anotar("ping", ms)
                self.h.anotar("perdida", 0 if hay else 100)
                # Segunda opinion antes de dar la conexion por caida
                if hay or windows.ping("8.8.8.8") is not None:
                    self.fallos_desde = None
                elif self.fallos_desde is None:
                    self.fallos_desde = time.monotonic()
                self.ping_iniciado = True
                self.ping_router = windows.ping(self.router) if self.router else None
            self._intentar("ping", medir)
            vuelta += 1
            self.parar.wait(2)


class Avisos:
    """Un aviso salta tras 10 s seguidos fuera del limite y se cierra tras 30 s normal."""

    def __init__(self, historial):
        self.h = historial
        self.desde, self.normal, self.activos = {}, {}, {}

    def evaluar(self, cpu, gpu, discos, red):
        aj, casos = self.h.ajustes, {}

        def temp(clave, ajuste, nombre, v):
            a = aj[ajuste]
            if a["activo"] and v is not None:
                # 3 grados de margen para no abrir y cerrar el aviso continuamente
                limite = a["valor"] - (3 if clave in self.activos else 0)
                casos[clave] = (v >= limite, 10, f"{nombre} a {v:.0f} °C (límite {a['valor']:g} °C)")
        temp("cpu_temp", "cpu_temp", "CPU", cpu.get("temp"))
        temp("gpu_temp", "gpu_temp", "GPU", gpu.get("temp"))
        for d in discos:
            ssd = d["tipo"] == "SSD" or d["bus"] == "NVMe"
            temp("temp:" + d["id"], "ssd_temp" if ssd else "hdd_temp", d["nombre"], d["temp"])
            for u in d["unidades"]:
                if aj["disco_libre"]["activo"] and u["total"]:
                    pct = 100 * u["libre"] / u["total"]
                    casos[f"libre:{d['id']}:{u['letra']}"] = (
                        pct <= aj["disco_libre"]["valor"], 10,
                        f"Disco {u['etiqueta'] if MAC else u['letra'] + ':'} casi lleno, queda un {pct:.1f} % ({u['libre'] / 1e9:.0f} GB)".replace(".", ","))
        if aj["conexion"]["activo"] and red.get("conectado") is not None:
            casos["conexion"] = (not red["conectado"] and red["caida_seg"] >= aj["conexion"]["valor"], 0,
                                 "Conexión a internet caída")

        ahora = time.monotonic()
        for clave, (mal, espera, mensaje) in casos.items():
            if mal:
                self.normal.pop(clave, None)
                if clave not in self.activos and ahora - self.desde.setdefault(clave, ahora) >= espera:
                    id_, quitado = self.h.abrir_aviso(clave, mensaje)
                    self.activos[clave] = {"id": id_, "mensaje": mensaje, "inicio": int(time.time()), "quitado": quitado}
            else:
                self.desde.pop(clave, None)
                self._quiza_cerrar(clave, ahora, 5 if clave == "conexion" else 30, "resuelto")
        for clave in list(self.activos):
            if clave not in casos:
                self._quiza_cerrar(clave, ahora, 30, "sin lectura")
        return [{"clave": k, **v} for k, v in self.activos.items()]

    def quitar(self, ids, quitado):
        for a in list(self.activos.values()):
            if a["id"] in ids:
                a["quitado"] = quitado

    def _quiza_cerrar(self, clave, ahora, espera, estado):
        if clave in self.activos and ahora - self.normal.setdefault(clave, ahora) >= espera:
            self.h.cerrar_aviso(self.activos.pop(clave)["id"], estado)
            self.normal.pop(clave)
