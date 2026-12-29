"""Consumo electrico y coste. Los vatios de CPU y grafica son lecturas reales; monitores y resto del PC se
estiman con los valores que se pueden cambiar en el panel. Se guarda lo medido por hora y por sesion, y el
coste se calcula al mostrarlo con la configuracion que tenia cada hora. Estas tablas nunca se limpian."""
import json
import sys
import time

MAC = sys.platform == "darwin"
PAUSA = 600        # segundos sin datos que terminan una sesion
VOLCAR = 60
# Vatios encendidos segun la ficha del fabricante; los demas empiezan en 30 W
MONITORES = {"BenQ EL2870U": 55, "XG27WQ": 24}
MONITOR = 30
# 0,20 EUR/kWh: PVPC medio de 2026 (unos 0,16) con impuesto electrico e IVA
INICIAL = {"precio": 0.20, "resto": 8 if MAC else 35, "eficiencia": 87, "monitores": {}, "extras": []}
LIMITES = {"precio": (0, 5), "resto": (0, 1000), "eficiencia": (50, 100)}


def vatios_monitor(nombre, conf):
    return conf["monitores"].get(nombre, MONITORES.get(nombre, MONITOR))


def vatios_extras(conf):
    """Componentes que el usuario ha apuntado a mano; lo guardado antes de la 1.7.0 no los tiene."""
    return sum(x["w"] for x in conf.get("extras", ()))


def calcular(seg, cpu, gpu, mon, conf):
    """Vatios hora en el enchufe: [cpu, grafica, monitores, resto] y su coste en euros."""
    ef = conf["eficiencia"] / 100   # la fuente gasta algo mas de lo que entrega
    partes = [cpu / ef, gpu / ef, sum(s * vatios_monitor(n, conf) for n, s in mon.items()) / 3600,
              (conf["resto"] + vatios_extras(conf)) * seg / 3600 / ef]
    return partes, sum(partes) / 1000 * conf["precio"]


def _numero(v, limites, que):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not limites[0] <= v <= limites[1]:
        raise ValueError(f"{que}: el valor debe estar entre {limites[0]} y {limites[1]}")
    return v


class Energia:
    def __init__(self, historial):
        self.h, self.db, self.lock = historial, historial.db, historial.lock
        self.conf = json.loads(json.dumps(INICIAL))
        self.pend, self.sesion, self.ultimo, self.volcado = {}, None, None, 0
        self.vatios = None
        self.conectados = []
        with self.lock, self.db:
            nueva = not self.db.execute("SELECT 1 FROM sqlite_master WHERE name='energia'").fetchone()
            self.db.execute("""CREATE TABLE IF NOT EXISTS energia(hora TEXT PRIMARY KEY, seg REAL, cpu REAL, gpu REAL,
                sin_cpu REAL, sin_gpu REAL, mon TEXT, conf TEXT, recuperada INTEGER) WITHOUT ROWID""")
            self.db.execute("""CREATE TABLE IF NOT EXISTS sesiones(inicio INTEGER PRIMARY KEY, fin INTEGER, seg REAL,
                cpu REAL, gpu REAL, mon TEXT, conf TEXT)""")
            f = self.db.execute("SELECT valor FROM ajustes WHERE clave='energia'").fetchone()
            if f:
                self.conf.update(json.loads(f[0]))
            if nueva:
                self._recuperar()
            u = self.db.execute("SELECT * FROM sesiones ORDER BY inicio DESC LIMIT 1").fetchone()
        if u:
            self.sesion = {"inicio": u[0], "fin": u[1], "seg": u[2], "cpu": u[3], "gpu": u[4], "mon": json.loads(u[5])}

    # ----- anotar -----
    def segundo(self, cpu, gpu, dispositivos, pantalla):
        """Una vez por segundo. pantalla: False si el sistema ha apagado los monitores."""
        ahora, mono = time.time(), time.monotonic()
        antes, self.ultimo = self.ultimo, mono
        self.conectados = [d["nombre"] for d in dispositivos if d["tipo"] == "Monitor" and d["conectado"]]
        mon = [] if pantalla is False else self.conectados
        partes, _ = calcular(3600, cpu or 0, gpu or 0, self._por_nombre(mon, 3600), self.conf)
        self.vatios = {"cpu": None if cpu is None else partes[0], "gpu": None if gpu is None else partes[1],
                       "monitores": partes[2], "resto": partes[3], "total": sum(partes), "encendidos": len(mon),
                       "extras": [[x["nombre"], x["w"] / self.conf["eficiencia"] * 100] for x in self.conf["extras"]]}
        dt = mono - antes if antes is not None else 0
        with self.lock:
            if 0 < dt <= 5:      # un hueco mayor es que el PC ha estado suspendido
                self._sumar(ahora, dt, cpu, gpu, mon, 0)
            if ahora - self.volcado >= VOLCAR:
                self.volcar()

    @staticmethod
    def _por_nombre(mon, seg):
        r = {}
        for n in mon:
            r[n] = r.get(n, 0) + seg
        return r

    def _sumar(self, ts, dt, cpu, gpu, mon, recuperada):
        k = time.strftime("%Y-%m-%d %H", time.localtime(ts))
        e = self.pend.setdefault(k, {"seg": 0, "cpu": 0, "gpu": 0, "sin_cpu": 0, "sin_gpu": 0, "mon": {}, "rec": recuperada})
        s = self.sesion
        if not s or not -PAUSA <= ts - s["fin"] <= PAUSA:
            if s:
                self._volcar_sesion()
            s = self.sesion = {"inicio": int(ts - dt), "fin": ts, "seg": 0, "cpu": 0, "gpu": 0, "mon": {}}
        s["fin"] = ts
        for x in (e, s):
            x["seg"] += dt
            x["cpu"] += (cpu or 0) * dt / 3600
            x["gpu"] += (gpu or 0) * dt / 3600
            for n in mon:
                x["mon"][n] = x["mon"].get(n, 0) + dt
        e["sin_cpu"] += dt if cpu is None else 0
        e["sin_gpu"] += dt if gpu is None else 0

    def _volcar_sesion(self):
        s = self.sesion
        if s and s["seg"]:
            self.db.execute("INSERT OR REPLACE INTO sesiones VALUES(?,?,?,?,?,?,?)", (
                s["inicio"], int(s["fin"]), s["seg"], s["cpu"], s["gpu"], json.dumps(s["mon"]), json.dumps(self.conf)))

    def volcar(self):
        with self.lock, self.db:
            self._volcar()

    def _volcar(self):
        conf = json.dumps(self.conf)
        for k, e in self.pend.items():
            f = self.db.execute("SELECT mon FROM energia WHERE hora=?", (k,)).fetchone()
            mon = json.loads(f[0]) if f else {}
            for n, s in e["mon"].items():
                mon[n] = mon.get(n, 0) + s
            self.db.execute("""INSERT INTO energia VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(hora) DO UPDATE SET
                seg=seg+excluded.seg, cpu=cpu+excluded.cpu, gpu=gpu+excluded.gpu, sin_cpu=sin_cpu+excluded.sin_cpu,
                sin_gpu=sin_gpu+excluded.sin_gpu, mon=excluded.mon, conf=excluded.conf""",
                            (k, e["seg"], e["cpu"], e["gpu"], e["sin_cpu"], e["sin_gpu"], json.dumps(mon), conf, e["rec"]))
        self.pend = {}
        self._volcar_sesion()
        self.volcado = time.time()

    def _recuperar(self):
        """La primera vez aprovecha los vatios que ya estaban en el historial. No consta si las pantallas
        estaban encendidas, asi que supone que si: esas horas quedan marcadas."""
        mon = [n for n, in self.db.execute("SELECT nombre FROM dispositivos WHERE tipo='Monitor' AND conectado=1")]
        desde = self.db.execute("SELECT MIN(ts) FROM fino").fetchone()[0] or 1 << 62
        for tabla, paso, cond in (("grueso", 300, "ts+300<=?"), ("fino", 15, "ts>=?")):
            puntos = {}
            for clave, ts, v in self.db.execute(f"SELECT clave, ts, media FROM {tabla} "
                                                f"WHERE clave IN ('cpu','cpu_w','gpu_w') AND {cond}", (desde,)):
                puntos.setdefault(ts, {})[clave] = v
            for ts in sorted(puntos):
                p = puntos[ts]
                self._sumar(ts, paso, p.get("cpu_w"), p.get("gpu_w"), mon, 1)
        self._volcar()

    # ----- consultar -----
    def ahora(self):
        """Lo que va en cada mensaje al navegador."""
        with self.lock:
            s = self.sesion
            if not s or not self.vatios:
                return None
            partes, coste = calcular(s["seg"], s["cpu"], s["gpu"], s["mon"], self.conf)
            return {"w": self.vatios, "sesion": {"inicio": s["inicio"], "seg": round(s["seg"]),
                                                 "kwh": sum(partes) / 1000, "coste": coste}}

    def dias(self, desde=""):
        """[dia, segundos, kWh de cpu, grafica, monitores y resto, coste, segundos sin leer cpu y grafica, recuperado,
        sesiones empezadas ese dia, su coste y sus segundos]"""
        r = {}
        with self.lock:
            self.volcar()
            filas = self.db.execute("SELECT * FROM energia WHERE hora>=? ORDER BY hora", (desde,)).fetchall()
            sesiones = self._sesiones(desde)
            mons = {n for f in filas for n in json.loads(f[6])} | set(self.conectados)
        for hora, seg, cpu, gpu, sc, sg, mon, conf, rec in filas:
            x = r.setdefault(hora[:10], [0.0] * 8 + [0, 0, 0.0, 0.0])
            partes, coste = calcular(seg, cpu, gpu, json.loads(mon), json.loads(conf))
            for i, v in enumerate((seg, *(p / 1000 for p in partes), coste, sc, sg)):
                x[i] += v
            x[8] |= rec
        for s in sesiones:
            x = r.get(time.strftime("%Y-%m-%d", time.localtime(s[0])))
            if x:
                x[9] += 1
                x[10] += s[4]
                x[11] += s[2]
        return {"dias": [[d, *(round(v, 6) for v in x)] for d, x in r.items()], "ajustes": self.ajustes(mons)}

    def _sesiones(self, desde, hasta=None):
        """[inicio, fin, segundos, kWh, coste] de las que empezaron en esas fechas (AAAA-MM-DD)."""
        t = time.mktime(time.strptime(desde, "%Y-%m-%d")) if desde else 0
        r = []
        for i, f, seg, cpu, gpu, mon, conf in self.db.execute(
                "SELECT * FROM sesiones WHERE inicio>=? AND inicio<? ORDER BY inicio", (t, hasta or 1 << 62)):
            partes, coste = calcular(seg, cpu, gpu, json.loads(mon), json.loads(conf))
            r.append([i, f, round(seg), sum(partes) / 1000, coste])
        return r

    def dia(self, dia):
        d = time.strptime(dia, "%Y-%m-%d")
        with self.lock:
            self.volcar()
            filas = self.db.execute("SELECT * FROM energia WHERE substr(hora,1,10)=? ORDER BY hora", (dia,)).fetchall()
            ses = self._sesiones(dia, time.mktime((d.tm_year, d.tm_mon, d.tm_mday + 1, 0, 0, 0, 0, 0, -1)))
        horas = []
        for hora, seg, cpu, gpu, _, _, mon, conf, _ in filas:
            partes, coste = calcular(seg, cpu, gpu, json.loads(mon), json.loads(conf))
            horas.append([int(hora[11:]), seg, *(p / 1000 for p in partes), coste])
        return {"horas": horas, "sesiones": ses}

    # ----- ajustes -----
    def ajustes(self, nombres=()):
        return {**{k: self.conf[k] for k in LIMITES}, "extras": self.conf["extras"],
                "monitores": {n: vatios_monitor(n, self.conf) for n in sorted({*nombres, *self.conf["monitores"]})}}

    def cambiar(self, nuevos, todo):
        """Los cambios valen desde hoy; con todo=True se recalcula tambien lo anterior."""
        conf = {k: _numero(nuevos.get(k), LIMITES[k], {"precio": "Precio", "resto": "Resto del PC", "eficiencia": "Eficiencia"}[k])
                for k in LIMITES}
        mon = nuevos.get("monitores")
        if not isinstance(mon, dict) or len(mon) > 50:
            raise ValueError("Monitores no válidos")
        conf["monitores"] = {str(n)[:200]: _numero(v, (0, 1000), str(n)[:60]) for n, v in mon.items()}
        extras = nuevos.get("extras", self.conf["extras"])
        if not isinstance(extras, list) or len(extras) > 30 or not all(isinstance(x, dict) for x in extras):
            raise ValueError("Componentes no válidos")
        conf["extras"] = []
        for x in extras:
            nombre = str(x.get("nombre") or "").strip()[:60]
            if not nombre:
                raise ValueError("Escribe el nombre de cada componente")
            conf["extras"].append({"nombre": nombre, "w": _numero(x.get("w"), (0, 2000), nombre)})
        hoy = time.strftime("%Y-%m-%d")
        with self.lock, self.db:
            self._volcar()
            self.conf, t = conf, json.dumps(conf)
            self.db.execute("INSERT OR REPLACE INTO ajustes VALUES('energia',?)", (t,))
            self.db.execute("UPDATE energia SET conf=? WHERE hora>=?", (t, "" if todo else hoy))
            self.db.execute("UPDATE sesiones SET conf=? WHERE inicio>=?",
                            (t, 0 if todo else time.mktime(time.strptime(hoy, "%Y-%m-%d"))))
            self._volcar_sesion()
