"""Alarmas y cuentas atras. El sonido lo pone este programa, asi suenan aunque el navegador este cerrado."""
import json
import os
import re
import sys
import threading
import time
from datetime import datetime, timedelta

MAC = sys.platform == "darwin"
if MAC:
    import mac
else:
    import winsound

SONIDO = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Media", "Alarm01.wav")
TARDE = 300        # si se paso hace mas de esto (panel cerrado, PC suspendido), se anota pero no suena
MAX_SONIDO = 180   # segundos sonando; el aviso sigue en pantalla hasta que lo pares
APLAZAR = 300


def proxima(hora, dias, desde):
    """Siguiente instante con esa hora. dias: 0 = lunes; vacio = el primer dia que toque."""
    h, m = map(int, hora.split(":"))
    base = datetime.fromtimestamp(desde).replace(hour=h, minute=m, second=0, microsecond=0)
    for i in range(9):
        d = base + timedelta(days=i)
        if d.timestamp() > desde and (not dias or d.weekday() in dias):
            return int(d.timestamp())


class Alarmas:
    def __init__(self, historial, sonar=None):
        self.h, self.lock = historial, threading.RLock()
        self.lista = {a["id"]: a for a in historial.alarmas()}
        self.sonando, self.callar, self.error = {}, None, None
        self.altavoz = mac.Sonido() if MAC else None
        self._sonar = sonar or (self._afplay if MAC else self._winsound)

    def _afplay(self, modo):
        try:
            self.altavoz(modo)
            self.error = None
        except OSError as e:
            self.error = f"El Mac no pudo reproducir el sonido: {e}"

    def _winsound(self, modo):
        try:
            if modo == "parar":
                winsound.PlaySound(None, 0)
            else:
                winsound.PlaySound(SONIDO, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT |
                                   (winsound.SND_LOOP if modo == "bucle" else 0))
                self.error = None
        except RuntimeError as e:
            self.error = f"Windows no pudo reproducir el sonido: {e}"

    def revisar(self):
        """Se llama cada segundo."""
        with self.lock:
            ahora = time.time()
            for a in list(self.lista.values()):
                for campo in ("aplazada", "proxima"):
                    t = a.get(campo)
                    if not t or ahora < t:
                        continue
                    a[campo] = None
                    if campo == "proxima" and a["tipo"] == "alarma":
                        if a["dias"]:
                            a["proxima"] = proxima(a["hora"], a["dias"], ahora)
                        else:
                            a["activa"] = False
                    que = "Alarma" if a["tipo"] == "alarma" else "Cuenta atrás"
                    if ahora - t > TARDE:
                        a["perdida"] = t
                        self.h.anotar_suceso("alarma", f"{que} «{a['nombre']}» no sonó: el panel estaba cerrado o el {'Mac' if MAC else 'PC'} suspendido")
                    else:
                        self.h.anotar_suceso("alarma", f"{que}: {a['nombre']}")
                        self.sonando[a["id"]] = {"id": a["id"], "nombre": a["nombre"], "tipo": a["tipo"], "desde": int(ahora)}
                        self.callar = ahora + MAX_SONIDO
                        self._sonar("bucle")
                    self.h.guardar_alarma(a)
            if self.callar and ahora >= self.callar:
                self.callar = None
                self._sonar("parar")
            return {"lista": [dict(a) for a in self.lista.values()], "sonando": list(self.sonando.values()), "error": self.error}

    def cerrar(self):
        self._sonar("parar")

    def _parar(self, id_):
        self.sonando.pop(id_, None)
        if not self.sonando and self.callar:
            self.callar = None
            self._sonar("parar")

    def accion(self, d):
        with self.lock:
            que, ahora = d.get("accion"), time.time()
            if que == "probar":
                if not self.sonando:
                    self._sonar("una")
                return
            if que == "crear":
                return self._crear(d, ahora)
            a = self.lista.get(d.get("id")) if type(d.get("id")) is int else None
            if not a:
                raise ValueError("Esa alarma ya no existe")
            cuenta = a["tipo"] == "cuenta"
            if que == "parar":
                self._parar(a["id"])
                return
            if que == "posponer":
                if a["id"] not in self.sonando:
                    raise ValueError("Ya no está sonando")
                self._parar(a["id"])
                a["aplazada"] = int(ahora) + APLAZAR
            elif que == "borrar":
                self._parar(a["id"])
                del self.lista[a["id"]]
                self.h.borrar_alarma(a["id"])
                return
            elif que == "activar" and not cuenta:
                a["activa"] = bool(d.get("activa"))
                a["proxima"] = proxima(a["hora"], a["dias"], ahora) if a["activa"] else None
                a["aplazada"] = a["perdida"] = None
            elif que == "pausar" and cuenta and a["proxima"]:
                a["resta"], a["proxima"] = max(1, round(a["proxima"] - ahora)), None
            elif que == "reanudar" and cuenta and a["resta"]:
                a["proxima"], a["resta"] = ahora + a["resta"], None
            elif que == "reiniciar" and cuenta:
                self._parar(a["id"])
                a.update(proxima=ahora + a["seg"], resta=None, aplazada=None, perdida=None)
            else:
                raise ValueError("Acción no válida")
            self.h.guardar_alarma(a)

    def _crear(self, d, ahora):
        if len(self.lista) >= 50:
            raise ValueError("Ya hay 50. Borra alguna antes")
        tipo, nombre = d.get("tipo"), d.get("nombre") or ""
        if not isinstance(nombre, str) or len(nombre) > 60:
            raise ValueError("El nombre es demasiado largo")
        a = {"tipo": tipo, "nombre": nombre.strip(), "aplazada": None, "perdida": None}
        if tipo == "cuenta":
            seg = d.get("seg")
            if type(seg) is not int or not 1 <= seg <= 359999:
                raise ValueError("Pon una duración de entre 1 segundo y 99 horas")
            a.update(nombre=a["nombre"] or "Cuenta atrás", seg=seg, proxima=ahora + seg, resta=None)
        elif tipo == "alarma":
            hora, dias = d.get("hora"), d.get("dias")
            if not isinstance(hora, str) or not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", hora):
                raise ValueError("Pon una hora")
            if not isinstance(dias, list) or not all(type(x) is int and 0 <= x <= 6 for x in dias):
                raise ValueError("Días no válidos")
            dias = sorted(set(dias))
            a.update(nombre=a["nombre"] or "Alarma", hora=hora, dias=dias, activa=True, proxima=proxima(hora, dias, ahora))
        else:
            raise ValueError("Tipo no válido")
        self.h.guardar_alarma(a)
        self.lista[a["id"]] = a
