"""Test de velocidad manual contra speed.cloudflare.com. Solo se ejecuta si pulsas el boton."""
import http.client
import threading
import time

SERVIDOR = "speed.cloudflare.com"
CONEXIONES = 6
DURACION = 8.0       # segundos por sentido
CALENTAMIENTO = 2.0  # los primeros segundos no cuentan


class _Cuerpo:
    """Datos de relleno que cuentan los bytes a medida que se envian."""

    def __init__(self, tam, prueba):
        self.queda, self.prueba, self.bloque = tam, prueba, bytes(65536)

    def read(self, n=65536):
        if time.monotonic() > self.prueba.limite:
            raise TimeoutError("fin de la prueba")
        n = min(n, self.queda, len(self.bloque))
        self.queda -= n
        self.prueba.sumar(n)
        return self.bloque[:n]


class _Prueba:
    def __init__(self, sentido, progreso):
        self.sentido, self.progreso = sentido, progreso
        self.total, self.lock, self.errores = 0, threading.Lock(), []

    def sumar(self, n):
        with self.lock:
            self.total += n

    def _hilo(self):
        fallos = 0
        while time.monotonic() < self.limite and fallos < 3:
            c = http.client.HTTPSConnection(SERVIDOR, timeout=6)
            cab = {"User-Agent": "panel-pc/1.0"}
            try:
                while time.monotonic() < self.limite:
                    if self.sentido == "bajada":
                        c.request("GET", "/__down?bytes=50000000", headers=cab)
                        r = c.getresponse()
                        if r.status != 200:
                            raise OSError(f"el servidor respondió {r.status}")
                        while time.monotonic() < self.limite:
                            d = r.read(65536)
                            if not d:
                                break
                            self.sumar(len(d))
                    else:
                        tam = 10_000_000
                        c.request("POST", "/__up", body=_Cuerpo(tam, self), headers={
                            **cab, "Content-Type": "application/octet-stream", "Content-Length": str(tam)})
                        r = c.getresponse()
                        r.read()
                        if r.status != 200:
                            raise OSError(f"el servidor respondió {r.status}")
            except Exception as e:
                if time.monotonic() < self.limite:
                    fallos += 1
                    self.errores.append(str(e))
                    time.sleep(0.3)
            finally:
                c.close()

    def medir(self):
        t0 = time.monotonic()
        self.limite = t0 + DURACION
        hilos = [threading.Thread(target=self._hilo, daemon=True) for _ in range(CONEXIONES)]
        for h in hilos:
            h.start()
        time.sleep(CALENTAMIENTO)
        b0, t1 = self.total, time.monotonic()
        while time.monotonic() < self.limite and any(h.is_alive() for h in hilos):
            time.sleep(0.25)
            self.progreso(self.sentido, (self.total - b0) * 8 / 1e6 / (time.monotonic() - t1))
        mbps = (self.total - b0) * 8 / 1e6 / (time.monotonic() - t1)
        fin = time.monotonic() + 1.5
        for h in hilos:
            h.join(timeout=max(0, fin - time.monotonic()))
        if mbps <= 0:
            raise OSError(self.errores[-1] if self.errores else "no se recibió ningún dato")
        return round(mbps, 1)


class TestVelocidad:
    def __init__(self, historial):
        self.historial = historial
        self.lock = threading.Lock()
        self.estado = {"fase": "parado", "mbps": None, "error": None}

    def iniciar(self):
        with self.lock:
            if self.estado["fase"] in ("bajada", "subida"):
                return False
            self.estado = {"fase": "bajada", "mbps": 0, "error": None}
        threading.Thread(target=self._ejecutar, daemon=True).start()
        return True

    def _progreso(self, fase, mbps):
        self.estado = {"fase": fase, "mbps": round(mbps, 1), "error": None}

    def _ejecutar(self):
        try:
            bajada = _Prueba("bajada", self._progreso).medir()
            subida = _Prueba("subida", self._progreso).medir()
            self.historial.guardar_velocidad(bajada, subida)
            self.estado = {"fase": "terminado", "mbps": None, "error": None}
        except Exception as e:
            self.estado = {"fase": "error", "mbps": None, "error": f"No se pudo completar el test: {e}"}
