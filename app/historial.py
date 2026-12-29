"""Historial, consumo de red, avisos y ajustes en SQLite."""
import json
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta

FINO = 15          # segundos por punto; se guarda 25 h
GRUESO = 300       # segundos por punto; se guarda 31 dias
# rango -> (duracion, tabla, segundos por punto dibujado)
RANGOS = {
    "1h": (3600, "fino", 15),
    "24h": (86400, "fino", 300),
    "7d": (7 * 86400, "grueso", 1800),
    "30d": (30 * 86400, "grueso", 7200),
}
AJUSTES = {
    "cpu_temp": {"activo": True, "valor": 85},
    "gpu_temp": {"activo": True, "valor": 83},
    "hdd_temp": {"activo": True, "valor": 50},
    "ssd_temp": {"activo": True, "valor": 70},
    "disco_libre": {"activo": True, "valor": 10},
    "conexion": {"activo": True, "valor": 10},
    "descarga": {"activo": True, "valor": 50},
}
LIMITES = {"cpu_temp": (40, 110), "gpu_temp": (40, 110), "hdd_temp": (30, 80), "ssd_temp": (30, 100),
           "disco_libre": (1, 50), "conexion": (5, 600), "descarga": (0, 100000)}


class Historial:
    def __init__(self, ruta):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(ruta, check_same_thread=False)
        self.db.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=NORMAL;
            CREATE TABLE IF NOT EXISTS fino(clave TEXT, ts INTEGER, media REAL, maximo REAL,
                PRIMARY KEY(clave, ts)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS grueso(clave TEXT, ts INTEGER, media REAL, maximo REAL,
                PRIMARY KEY(clave, ts)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS consumo(hora INTEGER PRIMARY KEY, bajada INTEGER, subida INTEGER);
            CREATE TABLE IF NOT EXISTS avisos(id INTEGER PRIMARY KEY, clave TEXT, mensaje TEXT,
                inicio INTEGER, fin INTEGER, estado TEXT);
            CREATE TABLE IF NOT EXISTS ajustes(clave TEXT PRIMARY KEY, valor TEXT);
            CREATE TABLE IF NOT EXISTS velocidad(ts INTEGER PRIMARY KEY, bajada REAL, subida REAL);
            CREATE TABLE IF NOT EXISTS dispositivos(id TEXT PRIMARY KEY, tipo TEXT, nombre TEXT, conectado INTEGER, ts INTEGER);
            CREATE TABLE IF NOT EXISTS cambios(n INTEGER PRIMARY KEY, ts INTEGER, tipo TEXT, nombre TEXT,
                conectado INTEGER, cerrado INTEGER);
            CREATE TABLE IF NOT EXISTS descargas(n INTEGER PRIMARY KEY, ts INTEGER, nombre TEXT, programa TEXT,
                bytes INTEGER, estado TEXT);
            CREATE TABLE IF NOT EXISTS partidas(n INTEGER PRIMARY KEY, nombre TEXT, inicio INTEGER, fin INTEGER, datos TEXT);
            CREATE TABLE IF NOT EXISTS alarmas(id INTEGER PRIMARY KEY, datos TEXT);
            CREATE TABLE IF NOT EXISTS horas_juego(dia TEXT, nombre TEXT, jugado REAL, abierto REAL,
                PRIMARY KEY(dia, nombre)) WITHOUT ROWID;
            CREATE TABLE IF NOT EXISTS calculos(id INTEGER PRIMARY KEY, dia TEXT, ts INTEGER, operacion TEXT, resultado TEXT);
            UPDATE avisos SET estado='panel cerrado' WHERE estado='activo';
        """)
        if "quitado" not in [c[1] for c in self.db.execute("PRAGMA table_info(avisos)")]:
            self.db.execute("ALTER TABLE avisos ADD COLUMN quitado INTEGER DEFAULT 0")
        self.db.commit()
        self.acumulado, self.horas = {}, {}
        self.bajada = self.subida = 0
        self.tramo = int(time.time()) // FINO
        self.ultima_limpieza = 0
        self.ajustes = json.loads(json.dumps(AJUSTES))
        self.juegos_extra = set()
        for clave, valor in self.db.execute("SELECT clave, valor FROM ajustes"):
            if clave == "juegos_extra":
                self.juegos_extra = set(json.loads(valor))
            elif clave in self.ajustes:
                self.ajustes[clave] = json.loads(valor)

    # ----- muestras -----
    def anotar(self, clave, valor):
        if valor is None:
            return
        with self.lock:
            a = self.acumulado.setdefault(clave, [0.0, 0, valor])
            a[0] += valor
            a[1] += 1
            a[2] = max(a[2], valor)

    def sumar_red(self, bajada, subida):
        with self.lock:
            self.bajada += bajada
            self.subida += subida

    def guardar_si_toca(self, forzar=False):
        ahora = int(time.time())
        with self.lock:
            tramo = ahora // FINO
            if tramo == self.tramo and not forzar:
                return
            ts = self.tramo * FINO
            datos, self.acumulado = self.acumulado, {}
            bajada, subida, self.bajada, self.subida = self.bajada, self.subida, 0, 0
            self.tramo = tramo
            self._volcar_horas()
            with self.db:
                self.db.executemany("INSERT OR REPLACE INTO fino VALUES(?,?,?,?)",
                                    [(k, ts, s / n, m) for k, (s, n, m) in datos.items()])
                if bajada or subida:
                    self.db.execute("""INSERT INTO consumo VALUES(?,?,?) ON CONFLICT(hora) DO UPDATE SET
                        bajada=bajada+excluded.bajada, subida=subida+excluded.subida""",
                                    (ts // 3600 * 3600, bajada, subida))
                if ahora - self.ultima_limpieza >= GRUESO:
                    self._resumir(ahora)
                    self.ultima_limpieza = ahora

    def _resumir(self, ahora):
        limite = ahora // GRUESO * GRUESO
        desde = self.db.execute("SELECT MAX(ts) FROM grueso").fetchone()[0]
        desde = desde + GRUESO if desde else 0
        self.db.execute(f"""INSERT OR REPLACE INTO grueso
            SELECT clave, ts/{GRUESO}*{GRUESO}, AVG(media), MAX(maximo) FROM fino
            WHERE ts>=? AND ts<? GROUP BY 1, 2""", (desde, limite))
        self.db.execute("DELETE FROM fino WHERE ts<?", (ahora - 25 * 3600,))
        self.db.execute("DELETE FROM grueso WHERE ts<?", (ahora - 31 * 86400,))

    def serie(self, claves, rango):
        duracion, tabla, paso = RANGOS[rango]
        fin = int(time.time()) // paso * paso
        inicio = fin - duracion
        n = duracion // paso + 1
        series = {}
        with self.lock:
            for clave in claves:
                media, maximo = [None] * n, [None] * n
                for ts, a, m in self.db.execute(
                        f"SELECT ts/{paso}*{paso}, AVG(media), MAX(maximo) FROM {tabla} "
                        "WHERE clave=? AND ts>=? GROUP BY 1", (clave, inicio)):
                    i = (ts - inicio) // paso
                    if 0 <= i < n:
                        media[i], maximo[i] = round(a, 2), round(m, 2)
                series[clave] = {"media": media, "maximo": maximo}
        return {"inicio": inicio, "paso": paso, "series": series}

    # ----- consumo de red -----
    def consumo(self):
        ahora = datetime.now()
        hora = ahora.replace(minute=0, second=0, microsecond=0)
        dia = hora.replace(hour=0)
        mes = dia.replace(day=1)
        with self.lock:
            filas = self.db.execute("SELECT hora, bajada, subida FROM consumo WHERE hora>=? ORDER BY hora",
                                    (int(min(mes, dia - timedelta(days=30)).timestamp()),)).fetchall()
            primero = self.db.execute("SELECT MIN(hora) FROM consumo").fetchone()[0]
            pend = (self.bajada, self.subida)
        filas.append((int(hora.timestamp()), *pend))

        def total(desde):
            t = desde.timestamp()
            return [sum(f[1] for f in filas if f[0] >= t), sum(f[2] for f in filas if f[0] >= t)]

        por_hora, por_dia = {}, {}
        for h, b, s in filas:
            for grupo, k in ((por_hora, h), (por_dia, datetime.fromtimestamp(h).strftime("%Y-%m-%d"))):
                x = grupo.setdefault(k, [0, 0])
                x[0] += b
                x[1] += s
        horas = [int((hora - timedelta(hours=i)).timestamp()) for i in range(23, -1, -1)]
        dias = [(dia - timedelta(days=i)) for i in range(29, -1, -1)]
        return {
            "hora": total(hora), "dia": total(dia), "mes": total(mes), "desde": primero,
            "por_hora": [[h, *por_hora.get(h, (None, None))] for h in horas],
            "por_dia": [[int(d.timestamp()), *por_dia.get(d.strftime("%Y-%m-%d"), (None, None))] for d in dias],
        }

    # ----- test de velocidad -----
    def guardar_velocidad(self, bajada, subida):
        with self.lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO velocidad VALUES(?,?,?)", (int(time.time()), bajada, subida))

    def velocidades(self):
        with self.lock:
            return self.db.execute("SELECT ts, bajada, subida FROM velocidad ORDER BY ts DESC LIMIT 10").fetchall()

    # ----- dispositivos -----
    def dispositivos(self, ahora, antes):
        """Guarda los cambios. antes=None: primera lectura al abrir el panel."""
        ts = int(time.time())
        with self.lock, self.db:
            estreno = not self.db.execute("SELECT 1 FROM dispositivos LIMIT 1").fetchone()
            previos = dict(self.db.execute("SELECT id, conectado FROM dispositivos"))
            cambios = [(ts, *ahora[i], 1, antes is None) for i in ahora if not previos.get(i)]
            idos = [i for i, c in previos.items() if c and i not in ahora]
            for i in idos:
                tipo, nombre = self.db.execute("SELECT tipo, nombre FROM dispositivos WHERE id=?", (i,)).fetchone()
                cambios.append((ts, tipo, nombre, 0, antes is None))
                self.db.execute("UPDATE dispositivos SET conectado=0, ts=? WHERE id=?", (ts, i))
            for i, (tipo, nombre) in ahora.items():
                if not previos.get(i):
                    self.db.execute("INSERT OR REPLACE INTO dispositivos VALUES(?,?,?,1,?)", (i, tipo, nombre, ts))
            if not estreno:
                self.db.executemany("INSERT INTO cambios(ts, tipo, nombre, conectado, cerrado) VALUES(?,?,?,?,?)", cambios)

    def lista_dispositivos(self):
        with self.lock:
            filas = self.db.execute("SELECT tipo, nombre, conectado, ts FROM dispositivos ORDER BY conectado DESC, nombre").fetchall()
        # El mismo aparato en otro puerto USB cuenta como uno: manda la entrada conectada
        puestos = {(t, n) for t, n, c, _ in filas if c}
        vistos, r = set(), []
        for t, n, c, ts in filas:
            if c or ((t, n) not in puestos and (t, n) not in vistos):
                vistos.add((t, n))
                r.append({"tipo": t, "nombre": n, "conectado": bool(c), "ts": ts})
        return r

    def cambios(self):
        with self.lock:
            filas = self.db.execute("SELECT ts, tipo, nombre, conectado, cerrado FROM cambios ORDER BY n DESC LIMIT 100").fetchall()
        return [dict(zip(("ts", "tipo", "nombre", "conectado", "cerrado"), f)) for f in filas]

    # ----- descargas y partidas -----
    def guardar_descarga(self, nombre, programa, tam, estado):
        with self.lock, self.db:
            self.db.execute("INSERT INTO descargas(ts, nombre, programa, bytes, estado) VALUES(?,?,?,?,?)",
                            (int(time.time()), nombre, programa, tam, estado))

    def descargas(self):
        with self.lock:
            filas = self.db.execute("SELECT ts, nombre, programa, bytes, estado FROM descargas ORDER BY n DESC LIMIT 50").fetchall()
        return [dict(zip(("ts", "nombre", "programa", "bytes", "estado"), f)) for f in filas]

    def guardar_partida(self, nombre, inicio, datos):
        with self.lock, self.db:
            self.db.execute("INSERT INTO partidas(nombre, inicio, fin, datos) VALUES(?,?,?,?)",
                            (nombre, inicio, int(time.time()), json.dumps(datos)))

    def sumar_juego(self, nombre, jugado, abierto):
        with self.lock:
            x = self.horas.setdefault((time.strftime("%Y-%m-%d"), nombre), [0.0, 0.0])
            x[0] += jugado
            x[1] += abierto

    def _volcar_horas(self):
        if self.horas:
            with self.db:
                self.db.executemany(
                    "INSERT INTO horas_juego VALUES(?,?,?,?) ON CONFLICT(dia, nombre) DO UPDATE SET "
                    "jugado = jugado + excluded.jugado, abierto = abierto + excluded.abierto",
                    [(*k, *v) for k, v in self.horas.items()])
            self.horas = {}

    def horas_juego(self, desde=""):
        """Todo el registro, o solo a partir de un dia (AAAA-MM-DD). Esta tabla nunca se limpia."""
        with self.lock:
            self._volcar_horas()
            return self.db.execute("SELECT dia, nombre, round(jugado), round(abierto) FROM horas_juego "
                                   "WHERE dia>=? ORDER BY dia", (desde,)).fetchall()

    # ----- calculadora -----
    # Los numeros se guardan sin separador de miles y con punto decimal; el formato se aplica al mostrarlos.
    def anotar_calculo(self, operacion, resultado):
        with self.lock, self.db:
            self.db.execute("INSERT INTO calculos(dia, ts, operacion, resultado) VALUES(?,?,?,?)",
                            (time.strftime("%Y-%m-%d"), int(time.time()), operacion, resultado))

    def calculos(self):
        """El registro de hoy y los dias anteriores que esperan respuesta: nunca se borran sin preguntar."""
        hoy = time.strftime("%Y-%m-%d")
        with self.lock:
            lineas = self.db.execute("SELECT id, ts, operacion, resultado FROM calculos WHERE dia=? "
                                     "ORDER BY id DESC LIMIT 500", (hoy,)).fetchall()
            total = self.db.execute("SELECT count(*) FROM calculos WHERE dia=?", (hoy,)).fetchone()[0]
            dias = self.db.execute("SELECT dia, count(*) FROM calculos WHERE dia<>? GROUP BY dia ORDER BY dia", (hoy,)).fetchall()
        return {"hoy": hoy, "total": total, "lineas": lineas, "pendientes": dias}

    def calculos_txt(self, dia, decimal):
        with self.lock:
            filas = self.db.execute("SELECT ts, operacion, resultado FROM calculos WHERE dia=? ORDER BY id", (dia,)).fetchall()
        miles = "." if decimal == "," else ","

        def numeros(t):
            return re.sub(r"(\d+)(?:\.(\d+))?", lambda m: re.sub(r"\B(?=(\d{3})+$)", miles, m[1])
                          + (decimal + m[2] if m[2] else ""), t)
        a, m, d = dia.split("-")
        cabecera = [f"Calculadora de PC Local Tracker - {d}/{m}/{a}", f"Operaciones: {len(filas)}", ""]
        return filas and "\r\n".join(cabecera + [
            f"{time.strftime('%H:%M', time.localtime(ts))}  {numeros(o)} = {numeros(r)}" for ts, o, r in filas]) + "\r\n"

    def borrar_calculos(self, dia):
        with self.lock, self.db:
            self.db.execute("DELETE FROM calculos WHERE dia=?", (dia,))

    # ----- alarmas -----
    def alarmas(self):
        with self.lock:
            return [{**json.loads(d), "id": i} for i, d in self.db.execute("SELECT id, datos FROM alarmas ORDER BY id")]

    def guardar_alarma(self, a):
        with self.lock, self.db:
            a["id"] = self.db.execute("INSERT OR REPLACE INTO alarmas VALUES(?,?)", (a.get("id"), json.dumps(a))).lastrowid

    def borrar_alarma(self, id_):
        with self.lock, self.db:
            self.db.execute("DELETE FROM alarmas WHERE id=?", (id_,))

    def marcar_juego(self, exe, activo):
        with self.lock, self.db:
            self.juegos_extra = self.juegos_extra | {exe} if activo else self.juegos_extra - {exe}
            self.db.execute("INSERT OR REPLACE INTO ajustes VALUES('juegos_extra', ?)", (json.dumps(sorted(self.juegos_extra)),))

    def partidas(self):
        with self.lock:
            filas = self.db.execute("SELECT nombre, inicio, fin, datos FROM partidas ORDER BY n DESC LIMIT 30").fetchall()
        return [{"nombre": n, "inicio": i, "fin": f, **json.loads(d)} for n, i, f, d in filas]

    # ----- avisos y ajustes -----
    def abrir_aviso(self, clave, mensaje):
        """Devuelve (id, quitado). Un disco lleno que ya quitaste de arriba sigue quitado al reabrir el
        panel o reconectar el disco; los demas avisos (temperatura, conexion) siempre vuelven a salir."""
        with self.lock, self.db:
            u = self.db.execute("SELECT estado, quitado FROM avisos WHERE clave=? ORDER BY id DESC LIMIT 1", (clave,)).fetchone()
            quitado = bool(clave.startswith("libre:") and u and u[1] and u[0] in ("panel cerrado", "sin lectura"))
            return self.db.execute("INSERT INTO avisos(clave, mensaje, inicio, estado, quitado) VALUES(?,?,?,'activo',?)",
                                   (clave, mensaje, int(time.time()), quitado)).lastrowid, quitado

    def quitar_avisos(self, ids, quitado):
        with self.lock, self.db:
            self.db.executemany("UPDATE avisos SET quitado=? WHERE id=?", [(quitado, i) for i in ids])

    def anotar_suceso(self, clave, mensaje):
        """Aviso puntual, que no tiene principio y fin."""
        with self.lock, self.db:
            t = int(time.time())
            return self.db.execute("INSERT INTO avisos(clave, mensaje, inicio, fin, estado) VALUES(?,?,?,?,'informado')",
                                   (clave, mensaje, t, t)).lastrowid

    def cerrar_aviso(self, id_, estado):
        with self.lock, self.db:
            self.db.execute("UPDATE avisos SET fin=?, estado=? WHERE id=?", (int(time.time()), estado, id_))

    def avisos(self):
        with self.lock:
            filas = self.db.execute("SELECT id, clave, mensaje, inicio, fin, estado, quitado FROM avisos "
                                    "ORDER BY id DESC LIMIT 100").fetchall()
        return [dict(zip(("id", "clave", "mensaje", "inicio", "fin", "estado", "quitado"), f)) for f in filas]

    def cambiar_ajustes(self, nuevos):
        limpios = {}
        for clave, a in nuevos.items():
            if clave not in LIMITES or not isinstance(a, dict):
                raise ValueError(f"Ajuste desconocido: {clave}")
            minimo, maximo = LIMITES[clave]
            valor = a.get("valor")
            if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not minimo <= valor <= maximo:
                raise ValueError(f"El valor debe estar entre {minimo} y {maximo}")
            limpios[clave] = {"activo": bool(a.get("activo")), "valor": valor}
        with self.lock, self.db:
            self.ajustes.update(limpios)
            self.db.executemany("INSERT OR REPLACE INTO ajustes VALUES(?,?)",
                                [(k, json.dumps(v)) for k, v in limpios.items()])
        return self.ajustes
