"""Fechas propias del Fill Rate en cada tramo, inicial y final, y feriados o libres (persona dueña, 26-12-2026).

La asistencia de diciembre va del 26-11 al 25-12; su Fill Rate se puede configurar aparte, del 23-11 al 27-12, y paga también
la semana del 21 al 27. Enero parte en la del 28-12. Un feriado o libre nunca queda por evaluar: solo cuenta si tiene libreta y alguien
ingresa el Fill Rate. Datos inventados; sin nombres.
"""
import asyncio
import json
import os
import sqlite3
from datetime import date, datetime, timedelta
from urllib.parse import urlencode

import pytest

os.environ.setdefault("SECRET_KEY", "x" * 40)

from backend.repositories.configuracion import ConfiguracionRepository  # noqa: E402
from backend.schemas.periodo_rrhh import PeriodoRRHHCreate  # noqa: E402
from backend.services import fill_rate_tramo as fr  # noqa: E402
from backend.services.bono_semanal import evaluar_bono_semanal, evaluar_persona  # noqa: E402

DIC, ENE = ("2026-11-26", "2026-12-25"), ("2026-12-26", "2027-01-25")
BONO = {"id": 8, "nombre": "Fill Rate", "periodicidad": "semanal", "turnos_ids": [9], "efecto_inasistencia": "pierde",
        "efectos": {5: "pierde", 8: "asistido"}, "reglas": [{"monto": 40000}]}
TURNO = {**{d: {"es_libre": 0} for d in range(5)}, 5: {"es_libre": 1}, 6: {"es_libre": 1}}


class _DB:
    def __init__(self):
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.executescript("""
            CREATE TABLE periodos_rrhh (id INTEGER PRIMARY KEY, mes_cierre TEXT, fecha_inicio TEXT, fecha_fin TEXT, activo INTEGER,
                estado TEXT, fill_rate_desde TEXT, fill_rate_hasta TEXT);
            CREATE TABLE asignacion_turnos (empleado_id INTEGER, turno_id INTEGER, fecha_inicio TEXT, fecha_fin TEXT);
            CREATE TABLE turno_dias (turno_id INTEGER, dia_semana INTEGER, es_libre INTEGER);
            CREATE TABLE asistencias (empleado_id INTEGER, fecha TEXT, estado TEXT, horas_teoricas REAL);
            CREATE TABLE justificaciones (empleado_id INTEGER, fecha_inicio TEXT, fecha_fin TEXT, tipo_id INTEGER);
            CREATE TABLE justificacion_tipos (id INTEGER, nombre TEXT, nomenclatura TEXT);
            CREATE TABLE feriados (fecha TEXT, descripcion TEXT);
            CREATE TABLE libreta_art25bis_dias (empleado_id INTEGER, fecha TEXT, observaciones TEXT);
            CREATE TABLE bono_dias_no_cumple (bono_id INTEGER, empleado_id INTEGER, fecha TEXT, comentario TEXT, usuario TEXT,
                marca TEXT, tiene_nc INTEGER, razon_nc_id INTEGER, razon_nc_nombre TEXT, razon_nc_culpa INTEGER);
            CREATE TABLE cierres_periodos (id INTEGER PRIMARY KEY, area TEXT, fecha_inicio TEXT, fecha_fin TEXT);
            CREATE TABLE bonos (id INTEGER, nombre TEXT, periodicidad TEXT, activo INTEGER);
            CREATE TABLE bonos_cierre (cierre_id INTEGER, empleado_id INTEGER, bono TEXT, aplica INTEGER);
            INSERT INTO feriados VALUES ('2026-12-08', 'Inmaculada'), ('2026-12-25', 'Navidad'), ('2027-01-01', 'Año Nuevo');
            INSERT INTO bonos VALUES (8, 'Fill Rate', 'semanal', 1), (1, 'Compromiso', 'mensual', 1);
            INSERT INTO periodos_rrhh VALUES (10, 'Diciembre 2026', '2026-11-26', '2026-12-25', 1, 'abierto', NULL, NULL);
        """)
        self.con.executemany("INSERT INTO turno_dias VALUES (9, ?, ?)", [(d, int(d > 4)) for d in range(7)])

    async def fetch_all(self, q, p=()):
        return [dict(r) for r in self.con.execute(q, p).fetchall()]

    async def fetch_one(self, q, p=()):
        r = self.con.execute(q, p).fetchone()
        return dict(r) if r else None

    async def table_exists(self, nombre):
        return bool(self.con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nombre,)).fetchone())

    def hasta(self, domingo, desde="2026-11-23"):
        self.con.execute("UPDATE periodos_rrhh SET fill_rate_desde = ?, fill_rate_hasta = ? WHERE id = 10", (desde, domingo))
        return self

    def tramo(self, id_, mes, fi, ff, fr=(None, None)):
        self.con.execute("INSERT INTO periodos_rrhh VALUES (?, ?, ?, ?, 0, 'abierto', ?, ?)", (id_, mes, fi, ff, *fr))
        return self

    def persona(self, eid, desde="2026-01-01", hasta="2027-01-31"):
        """Trabaja de lunes a viernes con libreta, todo evaluado «Cumple»; no trabaja feriados ni fines de semana."""
        self.con.execute("INSERT INTO asignacion_turnos VALUES (?, 9, ?, NULL)", (eid, desde))
        fer = {r[0] for r in self.con.execute("SELECT fecha FROM feriados")}
        d = max(date.fromisoformat(desde), date(2026, 11, 23))
        while d <= date.fromisoformat(hasta):
            f = d.isoformat()
            est = "FERIADO" if f in fer else "LIBRE" if d.weekday() > 4 else "OK"
            self.con.execute("INSERT INTO asistencias VALUES (?, ?, ?, 0)", (eid, f, est))
            if est == "OK":
                self.con.execute("INSERT INTO libreta_art25bis_dias VALUES (?, ?, '')", (eid, f))
                self.con.execute("INSERT INTO bono_dias_no_cumple (bono_id, empleado_id, fecha, marca) VALUES (8, ?, ?, 'cumple')", (eid, f))
            d += timedelta(days=1)
        return {"id": eid, "turno_id": 9, "tipo_programacion": "BOLSA_FLEXIBLE", "turno_dias": TURNO, "inicio_turno": desde, "activo": 1}


class _BonoService:
    fuera_de_alcance = staticmethod(lambda e, b: None)
    reglas_que_calzan = staticmethod(lambda e, b: [0])


def _evaluar(db, personas, tramo, hoy="2027-02-01"):
    return asyncio.run(evaluar_bono_semanal(db, _BonoService(), BONO, personas, tramo[0], tramo[1], hoy))


def _semanas(r):
    return [(s["desde"][5:], s["hasta"][5:]) for s in r["semanas"]]


# ── Qué semanas paga cada tramo ──

DIC_T = {"id": 10, "mes_cierre": "Diciembre 2026", "fecha_inicio": DIC[0], "fecha_fin": DIC[1]}
NOV_T = {"id": 9, "mes_cierre": "Noviembre 2026", "fecha_inicio": "2026-10-26", "fecha_fin": "2026-11-25"}
ENE_T = {"id": 11, "mes_cierre": "Enero 2027", "fecha_inicio": ENE[0], "fecha_fin": ENE[1]}


def _fr(t, desde, hasta):
    return {**t, "fill_rate_desde": desde, "fill_rate_hasta": hasta}


def test_fechas_automaticas():
    assert fr.automaticas(DIC_T, [NOV_T, ENE_T]) == ("2026-11-23", "2026-12-20")
    assert fr.automaticas(ENE_T, [NOV_T, DIC_T]) == ("2026-12-21", "2027-01-24")
    # Con fechas propias en diciembre, enero sigue desde ahí: después si llegó al 27-12, antes si paró el 13-12
    assert fr.automaticas(ENE_T, [_fr(DIC_T, "2026-11-23", "2026-12-27")])[0] == "2026-12-28"
    assert fr.automaticas(ENE_T, [_fr(DIC_T, "2026-11-23", "2026-12-13")])[0] == "2026-12-14"
    # Aunque enero parta el 27-12 y no el 26 (como quedó creado el 26-12-2026)
    ene27 = {**ENE_T, "fecha_inicio": "2026-12-27"}
    assert fr.automaticas(ene27, [DIC_T])[0] == "2026-12-21"
    assert fr.automaticas(ene27, [_fr(DIC_T, "2026-11-23", "2026-12-27")])[0] == "2026-12-28"


@pytest.mark.parametrize("desde, hasta, error", [
    ("2026-11-23", "2026-12-27", None),
    ("2026-12-14", "2026-12-20", None),                                   # independiente: puede ser más corto que la asistencia
    ("2026-11-24", "2026-12-27", "debe empezar un lunes"),
    ("2026-11-23", "2026-12-26", "debe terminar un domingo"),
    ("2026-12-21", "2026-12-20", "no puede ser antes de la inicial"),
    ("", "2026-12-27", "Indique la fecha inicial"),
    ("2026-11-23", "2027-02-28", "más de 8 semanas"),
    ("2027-11-22", "2027-12-26", "no coincide en ningún día"),            # año mal escrito
    ("2026-11-16", "2026-12-27", "La semana del 16-11-2026 al 22-11-2026 ya se paga en Noviembre 2026"),
])
def test_revision_de_las_fechas(desde, hasta, error):
    r = fr.revisar(desde, hasta, DIC_T, [NOV_T, DIC_T, ENE_T])
    assert (r["error"] is None) if error is None else (error in r["error"])


def test_dos_tramos_no_pagan_la_misma_semana_y_avisa_si_queda_una_sin_tramo():
    ene = _fr(ENE_T, "2026-12-21", "2027-01-24")
    assert "ya se paga en Enero 2027" in fr.revisar("2026-11-23", "2026-12-27", DIC_T, [NOV_T, DIC_T, ene])["error"]
    ene = _fr(ENE_T, "2026-12-28", "2027-01-24")
    ok = fr.revisar("2026-11-23", "2026-12-27", DIC_T, [NOV_T, DIC_T, ene])
    assert ok == {"error": None, "aviso": None}
    assert "La semana del 21-12-2026 al 27-12-2026 no queda en ningún tramo" in fr.revisar("2026-11-23", "2026-12-20", DIC_T, [NOV_T, DIC_T, ene])["aviso"]
    assert "La semana del 23-11-2026 al 29-11-2026 no queda" in fr.revisar("2026-11-30", "2026-12-27", DIC_T, [NOV_T, DIC_T, ENE_T])["aviso"]


def test_sin_fecha_propia_todo_sigue_igual():
    db = _DB()
    p = db.persona(1)
    dic, ene = _evaluar(db, [p], DIC)[1], _evaluar(db, [p], ENE)[1]
    assert _semanas(dic) == [("11-23", "11-29"), ("11-30", "12-06"), ("12-07", "12-13"), ("12-14", "12-20")]
    assert dic["semana_siguiente"] == {"desde": "2026-12-21", "hasta": "2026-12-27"} and dic["monto"] == 160000
    assert _semanas(ene)[0] == ("12-21", "12-27") and len(ene["semanas"]) == 5 and ene["monto"] == 200000
    assert dic["tramo_fr"] == {"desde": "2026-11-23", "hasta": "2026-12-20", "propia": False}


def test_las_fechas_son_independientes_de_la_asistencia():
    # Un Fill Rate más corto que la asistencia: diciembre paga del 30-11 al 13-12 y enero sigue el 14-12
    db = _DB().hasta("2026-12-13", desde="2026-11-30")
    p = db.persona(1)
    dic, ene = _evaluar(db, [p], DIC)[1], _evaluar(db, [p], ENE)[1]
    assert _semanas(dic) == [("11-30", "12-06"), ("12-07", "12-13")] and dic["monto"] == 80000
    assert _semanas(ene)[0] == ("12-14", "12-20") and len(ene["semanas"]) == 6
    # Y el tramo que sigue también puede tener las suyas
    db.tramo(11, "Enero 2027", *ENE, fr=("2026-12-28", "2027-01-31"))
    ene = _evaluar(db, [p], ENE)[1]
    assert _semanas(ene) == [("12-28", "01-03"), ("01-04", "01-10"), ("01-11", "01-17"), ("01-18", "01-24"), ("01-25", "01-31")]
    assert ene["tramo_fr"] == {"desde": "2026-12-28", "hasta": "2027-01-31", "propia": True}


def test_diciembre_hasta_el_27_paga_cinco_semanas_y_enero_parte_el_28():
    db = _DB().hasta("2026-12-27")
    p = db.persona(1)
    dic, ene = _evaluar(db, [p], DIC)[1], _evaluar(db, [p], ENE)[1]
    assert _semanas(dic)[-1] == ("12-21", "12-27") and len(dic["semanas"]) == 5 and dic["monto"] == 200000
    assert "semana_siguiente" not in dic
    assert dic["tramo_fr"] == {"desde": "2026-11-23", "hasta": "2026-12-27", "propia": True}
    assert dic["estados_fuera"]["2026-12-26"] == "LIBRE" and "2026-12-24" not in dic["estados_fuera"]
    assert dic["estados_fuera"]["2026-12-25"] == "FERIADO"   # se ve feriado aunque aún no tenga registro
    # enero no está creado como tramo y aun así no vuelve a pagar esa semana
    assert _semanas(ene)[0] == ("12-28", "01-03") and len(ene["semanas"]) == 4 and ene["monto"] == 160000
    assert ene["tramo_fr"]["desde"] == "2026-12-28"


def test_quien_entro_despues_del_tramo_cobra_esa_semana_en_el_siguiente():
    db = _DB().hasta("2026-12-27")
    antiguo, nuevo = db.persona(1), db.persona(2, desde="2026-12-26")
    ene = _evaluar(db, [antiguo, nuevo], ENE)
    assert _semanas(ene[1])[0] == ("12-28", "01-03")
    assert _semanas(ene[2])[0] == ("12-21", "12-27") and len(ene[2]["semanas"]) == 5
    assert ene[2]["tramo_fr"]["desde"] == "2026-12-21"


def test_un_rango_que_no_es_el_tramo_usa_las_automaticas():
    db = _DB().hasta("2026-12-27")
    ver = lambda a, b: {k: v for k, v in asyncio.run(fr.rango_fill_rate(db, a, b)).items() if k in ("desde", "hasta")}
    assert ver("2026-12-01", "2026-12-25") == {"desde": "2026-11-30", "hasta": "2026-12-20"}
    assert ver("2026-12-26", "2027-01-05") == {"desde": "2026-12-28", "hasta": "2027-01-03"}
    assert ver("2027-01-26", "2027-02-25") == {"desde": "2027-01-25", "hasta": "2027-02-21"}


# ── Feriados y libres ──

def _semana_navidad(estado25="FERIADO", estado26="LIBRE", libreta=(), cumple=(), no_cumple=(), justif=None):
    base = [f"2026-12-{d}" for d in (21, 22, 23, 24)]
    dias = {**{f: {"estado": "OK"} for f in base}, "2026-12-25": {"estado": estado25}, "2026-12-26": {"estado": estado26},
            "2026-12-27": {"estado": "LIBRE"}}
    return evaluar_persona(BONO, 40000, [(date(2026, 12, 21), date(2026, 12, 27))], dias, justif or {},
                           {f: None for f in no_cumple}, {"2026-12-25"}, TURNO, True, None, None, "2026-12-28",
                           {*base, *cumple}, {*base, *libreta})


def test_feriado_o_libre_trabajado_nunca_queda_por_evaluar():
    r = _semana_navidad("OK", "OK", libreta=("2026-12-25", "2026-12-26"))
    assert r["sin_evaluar"] == [] and r["monto"] == 40000
    assert r["dias"]["2026-12-25"] == r["dias"]["2026-12-26"] == "libre_libreta"
    assert r["descansos"] == {"2026-12-25": "FERIADO", "2026-12-26": "LIBRE"}


def test_si_se_ingresa_entra_en_la_evaluacion():
    r = _semana_navidad("OK", libreta=("2026-12-25",), cumple=("2026-12-25",))
    assert r["dias"]["2026-12-25"] == "ok" and r["semanas"][0]["dias_turno"] == 5 and r["monto"] == 40000
    r = _semana_navidad("OK", libreta=("2026-12-25",), no_cumple=("2026-12-25",))
    assert r["dias"]["2026-12-25"] == "nc" and r["semanas"][0]["estado"] == "pierde" and r["monto"] == 0


def test_sin_libreta_no_cuenta_aunque_haya_una_marca():
    for estado in ("FERIADO", "OK"):
        r = _semana_navidad(estado, no_cumple=("2026-12-25",))
        assert r["dias"]["2026-12-25"] == "libre" and r["monto"] == 40000 and r["descansos"] == {}


def test_una_licencia_en_feriado_o_libre_sigue_como_antes():
    j = {f"2026-12-{d}": {"tipo_id": 5, "tipo_nombre": "Licencia"} for d in (25, 26)}
    r = _semana_navidad("LICENCIA COMUN", "LICENCIA COMUN", justif=j)
    assert r["dias"]["2026-12-25"] == r["dias"]["2026-12-26"] == "pierde" and r["semanas"][0]["dias_turno"] == 6


def test_la_opcion_pide_libreta():
    db = _DB()
    db.con.execute("INSERT INTO asignacion_turnos VALUES (1, 9, '2026-01-01', NULL)")
    db.con.execute("INSERT INTO libreta_art25bis_dias VALUES (1, '2026-12-26', ''), (1, '2026-12-27', '[INASISTENCIA] no vino')")
    ver = lambda f: asyncio.run(ConfiguracionRepository(db).descanso_sin_libreta(1, f))
    assert ver("2026-12-25") == "feriado" and ver("2026-12-27") == "libre"
    assert ver("2026-12-26") is None          # sábado con libreta
    assert ver("2026-12-24") is None          # día de trabajo


# ── Bloqueos ──

def test_cerrado_el_tramo_bloquea_la_semana_que_adelanto():
    db = _DB()
    db.con.execute("INSERT INTO asignacion_turnos VALUES (1, 9, '2026-01-01', NULL), (2, 9, '2026-12-26', NULL)")
    ver = lambda e, f: asyncio.run(fr.fecha_que_bloquea(db, BONO, e, f))
    assert ver(1, "2026-12-22") == "2026-12-27"        # la regla de siempre: la bloquea enero
    db.hasta("2026-12-27")
    assert ver(1, "2026-12-22") == ver(1, "2026-12-26") == "2026-12-25"   # ahora la bloquea el cierre de diciembre
    assert ver(2, "2026-12-26") == "2026-12-27"        # quien entró el 26 la cobra en enero
    assert ver(1, "2026-12-28") == "2027-01-03" and ver(1, "2026-12-15") == "2026-12-20"
    # Si el Fill Rate paró antes, esos días los paga (y los bloquea) el tramo que sigue, esté creado o no
    db.hasta("2026-12-13")
    assert ver(1, "2026-12-15") == "2026-12-26"
    db.tramo(11, "Enero 2027", "2026-12-27", "2027-01-25")
    assert ver(1, "2026-12-15") == "2027-01-25" and ver(1, "2026-12-10") == "2026-12-13"


def _guardar(db, **campos):
    from backend.services.configuracion_service import ConfiguracionService
    p = PeriodoRRHHCreate(**{"mes_cierre": "Diciembre 2026", "fecha_inicio": DIC[0], "fecha_fin": DIC[1], **campos})
    actual = db.con.execute("SELECT * FROM periodos_rrhh WHERE id = 10").fetchone()
    r = asyncio.run(ConfiguracionService(ConfiguracionRepository(db), None)._fill_rate_a_guardar(p, dict(actual)))
    return r["fill_rate_desde"], r["fill_rate_hasta"]


PROPIAS = {"fill_rate_desde": "2026-11-23", "fill_rate_hasta": "2026-12-27"}


def test_un_area_cerrada_sin_fill_rate_no_impide_cambiarla():
    db = _DB()
    db.con.executescript("INSERT INTO cierres_periodos VALUES (1, 'SEGURIDAD', '2026-11-26', '2026-12-25');"
                         "INSERT INTO bonos_cierre VALUES (1, 50, 'Fill Rate', 0), (1, 50, 'Compromiso', 1);")
    assert _guardar(db, **PROPIAS) == ("2026-11-23", "2026-12-27")


@pytest.mark.parametrize("inicio, fin", [DIC, ENE, ("2026-12-27", "2027-01-25")])
def test_un_area_cerrada_que_pago_el_fill_rate_la_fija(inicio, fin):
    db = _DB()
    db.con.execute("INSERT INTO cierres_periodos VALUES (1, 'LOGISTICA', ?, ?)", (inicio, fin))
    db.con.execute("INSERT INTO bonos_cierre VALUES (1, 50, 'Fill Rate', 1)")
    with pytest.raises(ValueError, match="ya cerró LOGISTICA"):
        _guardar(db, **PROPIAS)
    assert _guardar(db) == (None, None)                          # guardar lo demás del tramo sigue permitido


def test_una_pagina_antigua_no_borra_las_fechas_y_null_si():
    db = _DB().hasta("2026-12-27")
    assert _guardar(db) == ("2026-11-23", "2026-12-27")
    assert _guardar(db, fill_rate_desde=None, fill_rate_hasta=None) == (None, None)
    assert _guardar(db, fill_rate_desde="2026-11-23", fill_rate_hasta="2026-12-20") == (None, None)   # son las automáticas
    # Cambiar la asistencia no mueve las fechas del Fill Rate
    assert _guardar(db, fecha_fin="2026-12-24") == ("2026-11-23", "2026-12-27")
    with pytest.raises(ValueError, match="Indique la fecha inicial"):
        _guardar(db, fill_rate_hasta="2026-12-27")


@pytest.mark.parametrize("hoy, espera", [("2026-12-26", True), ("2026-12-27", True), ("2026-12-28", False)])
def test_se_cierra_desde_el_dia_siguiente_al_fin_del_fill_rate(monkeypatch, hoy, espera):
    from backend.services import asistencia_service, cierre_service, report_service

    async def datos(self, fi, ff, area):
        aplica = area == "LOGISTICA"
        return {"filas": [{"emp_id": 1, "nombre": "X", "bonos": {"Fill Rate": {
            "semanal": True, "aplica": aplica, "sin_evaluar": [], "tramo_fr": {"desde": "2026-11-23", "hasta": "2026-12-27", "propia": True}}}}]}
    monkeypatch.setattr(report_service.ReportService, "datos_periodo", datos)
    monkeypatch.setattr(asistencia_service, "_get_now_local", lambda: datetime.fromisoformat(hoy + "T10:00:00"))
    s = cierre_service.CierreService(_DB())
    r = asyncio.run(s.fill_rate_del_area(*DIC, "LOGISTICA"))
    assert r["espera"] == ({"bono": "Fill Rate", "hasta": "2026-12-27", "desde": "2026-12-28"} if espera else None)
    assert asyncio.run(s.fill_rate_del_area(*DIC, "SEGURIDAD"))["espera"] is None


class _Cliente:
    """Pide a la aplicación sin red ni paquetes extra (httpx no está instalado)."""
    def __init__(self, app):
        self.app = app

    def _pedir(self, metodo, ruta, params=None, cuerpo=None):
        async def correr():
            salida = {"cuerpo": b""}

            async def recibir():
                return {"type": "http.request", "body": json.dumps(cuerpo).encode() if cuerpo else b"", "more_body": False}

            async def enviar(m):
                if m["type"] == "http.response.start":
                    salida["codigo"] = m["status"]
                else:
                    salida["cuerpo"] += m.get("body", b"")
            await self.app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": metodo, "scheme": "http", "path": ruta,
                            "raw_path": ruta.encode(), "root_path": "", "query_string": urlencode(params or {}).encode(),
                            "headers": [(b"content-type", b"application/json")], "client": ("prueba", 1), "server": ("prueba", 80)}, recibir, enviar)
            return salida["codigo"], json.loads(salida["cuerpo"] or b"null")
        return asyncio.run(correr())

    def get(self, ruta, params=None):
        return self._pedir("GET", ruta, params)

    def put(self, ruta, cuerpo):
        return self._pedir("PUT", ruta, None, cuerpo)

    def post(self, ruta, cuerpo=None):
        return self._pedir("POST", ruta, None, cuerpo)


def test_guardar_y_leer_por_la_api(monkeypatch):
    """La ruta de las fechas del Fill Rate no la tapa la de un tramo por su número, y lo guardado vuelve en la lista."""
    from fastapi import FastAPI
    from backend.core.security import get_current_user
    from backend.routers import configuracion as rutas
    from backend.services.configuracion_service import ConfiguracionService
    db = _DB().tramo(9, "Noviembre 2026", "2026-10-26", "2026-11-25")

    class Repo(ConfiguracionRepository):
        async def _auto_heal_periodos(self): pass
        async def get_all_periodos_rrhh(self):
            return [{**t, "created_at": "2026-11-22"} for t in await db.fetch_all("SELECT * FROM periodos_rrhh ORDER BY fecha_inicio DESC")]
        async def bono_semanal_activo(self): return {**BONO, "created_at": "2026-11-23 10:00:00"}

    async def dias(*a, **k): return []

    async def execute(q, p=()):
        c = db.con.execute(q, p)
        return type("R", (), {"rowcount": c.rowcount, "lastrowid": c.lastrowid})()
    db.execute = execute
    monkeypatch.setattr(fr, "dias_del_rango", dias)

    class Usuario:
        user_id, username, is_superuser, alcance_global = 1, "prueba", True, True
        def tiene_permiso(self, *_): return True
        def __getattr__(self, n): return lambda *a, **k: True
    app = FastAPI()
    app.include_router(rutas.router, prefix="/api")
    app.dependency_overrides[rutas.get_config_service] = lambda: ConfiguracionService(Repo(db), None)
    app.dependency_overrides[get_current_user] = lambda: Usuario()
    c = _Cliente(app)
    base = "/api/configuracion/periodos/"
    pedido = {"fecha_inicio": DIC[0], "fecha_fin": DIC[1], "periodo_id": 10}
    codigo, r = c.get(base + "fill-rate/", pedido)
    assert codigo == 200, r
    assert r["auto"] == {"desde": "2026-11-23", "hasta": "2026-12-20"} and r["semanas"] == 4 and not r["propia"]
    r = c.get(base + "fill-rate/", {**pedido, "desde": "2026-11-23", "hasta": "2026-12-27"})[1]
    assert r["propia"] and r["semanas"] == 5 and r["cierra_desde"] == "2026-12-28" and r["error"] is None
    cuerpo = {"mes_cierre": "Diciembre 2026", "fecha_inicio": DIC[0], "fecha_fin": DIC[1], "activo": 1, "estado": "abierto"}
    codigo, r = c.put(base + "10/", {**cuerpo, "fill_rate_desde": "2026-11-16", "fill_rate_hasta": "2026-12-27"})
    assert codigo == 400 and "ya se paga en Noviembre 2026" in r["detail"]
    assert c.put(base + "10/", {**cuerpo, **PROPIAS})[0] == 200
    dic = next(t for t in c.get(base)[1] if t["id"] == 10)
    assert dic["fill_rate"] == {"bono": "Fill Rate", "desde": "2026-11-23", "hasta": "2026-12-27", "semanas": 5, "propia": True}
    assert (dic["fill_rate_desde"], dic["fill_rate_hasta"]) == ("2026-11-23", "2026-12-27")
    # Marcar otro tramo como vigente y volver no borra las fechas
    for otro in (9, 10):
        assert c.post(base + f"{otro}/activar/")[0] == 200
    dic = next(t for t in c.get(base)[1] if t["id"] == 10)
    assert dic["activo"] == 1 and (dic["fill_rate_desde"], dic["fill_rate_hasta"]) == ("2026-11-23", "2026-12-27")
