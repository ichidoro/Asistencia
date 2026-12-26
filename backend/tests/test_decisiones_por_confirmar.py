# -*- coding: utf-8 -*-
"""El cierre se detiene si a alguien le quedan más horas extra sin pagar que cuando se decidió su cuadre (dueño, 26-12-2026).

Caso real: Producción se cerró en Diciembre 2026 con 27:32:59 sin pagar de una persona, porque el quinto día del período se
decidió pagarle hasta 03:30:00 (entonces sobraban 23,83 min) y ese tope se siguió aplicando a todo lo que llegó después.
"""
import asyncio
import json
import os
import sqlite3
from pathlib import Path

os.environ.setdefault("SECRET_KEY", "x" * 40)

from backend.repositories.cuadre import CuadreRepository  # noqa: E402
from backend.services.dashboard_pendientes import clasificar_area  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
FI, FF = "2026-11-26", "2026-12-25"


class BaseSqlite:
    """Base en memoria con la misma forma de uso que la base de la aplicación."""

    def __init__(self):
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.executescript("""
            CREATE TABLE ajustes (clave TEXT PRIMARY KEY, valor TEXT, descripcion TEXT);
            CREATE TABLE areas (id INTEGER PRIMARY KEY, nombre TEXT);
            CREATE TABLE empleados (id INTEGER PRIMARY KEY, nombre TEXT, apellido_paterno TEXT, apellido_materno TEXT);
            CREATE TABLE historial_areas (id INTEGER PRIMARY KEY, empleado_id INTEGER, area_id INTEGER, fecha_desde TEXT,
                                          fecha_hasta TEXT, validado INTEGER);
            CREATE TABLE horas_extras (id INTEGER PRIMARY KEY, empleado_id INTEGER, fecha TEXT, minutos_bruto REAL,
                                       minutos_autorizados REAL, estado TEXT, origen TEXT, updated_at TEXT);
            CREATE TABLE logs_auditoria (id INTEGER PRIMARY KEY, accion TEXT, detalle TEXT);
            INSERT INTO areas VALUES (1, 'PRODUCCION'), (2, 'SEGURIDAD');
            INSERT INTO empleados VALUES (29, 'UNO', 'PERSONA', 'A'), (5, 'DOS', 'PERSONA', NULL), (7, 'TRES', 'PERSONA', 'C');
            INSERT INTO historial_areas VALUES (1, 29, 1, '2026-01-01', NULL, 1), (2, 5, 1, '2026-01-01', '', 1),
                                               (3, 7, 2, '2026-01-01', NULL, 1);
        """)

    async def execute(self, sql, params=()):
        return self.con.execute(sql, params)

    async def fetch_one(self, sql, params=()):
        f = self.con.execute(sql, params).fetchone()
        return dict(f) if f else None

    async def fetch_all(self, sql, params=()):
        return [dict(f) for f in self.con.execute(sql, params).fetchall()]

    async def table_exists(self, nombre):
        return bool(self.con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (nombre,)).fetchone())

    async def get_column_names(self, tabla):
        return [r[1] for r in self.con.execute(f"PRAGMA table_info({tabla})")]


def _he(db, emp, fecha, bruto, aut, estado, origen="POLITICA", excepcion=0):
    db.con.execute("INSERT INTO horas_extras (empleado_id, fecha, minutos_bruto, minutos_autorizados, estado, origen, excepcion)"
                   " VALUES (?, ?, ?, ?, ?, ?, ?)", (emp, fecha, bruto, aut, estado, origen, excepcion))


def _base():
    db = BaseSqlite()
    repo = CuadreRepository(db)
    asyncio.run(repo.init_tables())
    return db, repo


def _quienes(repo, area=None, **kw):
    return [x["empleado_id"] for x in asyncio.run(repo.decisiones_por_confirmar(FI, FF, area, **kw))]


def _decidir(repo, emp, politica, minutos, no_pagados):
    asyncio.run(repo.guardar_politica(emp, FI, FF, politica, minutos, 0.0, "admin", None, no_pagados))


def test_horas_extra_que_llegan_despues_del_tope_piden_confirmar():
    db, repo = _base()
    _he(db, 29, "2026-11-26", 127.97, 127.97, "APROBADO")
    _he(db, 29, "2026-11-27", 105.86, 82.03, "APROBADO")
    _decidir(repo, 29, "PAGAR", 210.0, 23.83)
    assert _quienes(repo) == []                                   # recién decidido: nada que confirmar
    _he(db, 29, "2026-12-14", 126.5, 0, "RECHAZADO")              # llegó después y el tope la dejó sin pagar
    r = asyncio.run(repo.decisiones_por_confirmar(FI, FF, "PRODUCCION"))
    assert [x["empleado_id"] for x in r] == [29]
    assert abs(r[0]["al_decidir"] - 23.83) < 0.01 and abs(r[0]["hoy"] - 150.33) < 0.01
    assert r[0]["nombre_completo"] == "PERSONA A, UNO" and r[0]["politica"] == "PAGAR" and r[0]["minutos_a_pagar"] == 210.0
    assert _quienes(repo, "SEGURIDAD") == []                      # cada área ve a los suyos


def test_confirmar_la_misma_decision_la_deja_al_dia():
    db, repo = _base()
    _he(db, 5, "2026-12-11", 76.6, 0, "RECHAZADO")
    _decidir(repo, 5, "CERO", None, 0.0)
    assert _quienes(repo) == [5]
    _decidir(repo, 5, "CERO", None, 76.6)                         # la misma decisión, vista con lo que hay hoy
    assert _quienes(repo) == []


def test_tambien_si_se_perdona_un_atraso_que_las_horas_extra_cubrian():
    # Caso real (Mantención, 26-12-2026): se decidió «no pagar» y 14 segundos después se perdonó una salida de 02:55:05. Las
    # horas extra que la cubrían quedaron sin pagar, aunque ninguna es posterior a la decisión.
    db, repo = _base()
    _he(db, 7, "2026-12-11", 175.1, 175.1, "APROBADO")
    _he(db, 7, "2026-12-12", 99.95, 0, "RECHAZADO")
    _decidir(repo, 7, "CERO", None, 99.95)
    assert _quienes(repo, "SEGURIDAD") == []
    db.con.execute("UPDATE horas_extras SET estado = 'RECHAZADO', minutos_autorizados = 0 WHERE empleado_id = 7")
    assert _quienes(repo, "SEGURIDAD") == [7]


def test_no_cuentan_las_decididas_a_mano_ni_el_mas_dos_ni_las_que_estan_por_decidir():
    db, repo = _base()
    _decidir(repo, 29, "CERO", None, 0.0)
    _he(db, 29, "2026-12-01", 60, 0, "RECHAZADO", excepcion=1)
    _he(db, 29, "2026-12-02", 60, 0, "RECHAZADO", origen="COBERTURA_TURNO")
    _he(db, 29, "2026-12-03", 60, 0, "PENDIENTE", origen="SISTEMA")   # esa ya frena el cierre por su cuenta
    _he(db, 29, "2026-12-04", 0.5, 0, "RECHAZADO")                    # menos de un minuto es redondeo
    assert _quienes(repo) == []


def test_sin_politica_o_con_la_politica_quitada_no_pide_nada():
    db, repo = _base()
    _he(db, 29, "2026-12-01", 60, 0, "RECHAZADO")
    assert _quienes(repo) == []
    _decidir(repo, 29, "CERO", None, 0.0)
    asyncio.run(repo.quitar_politica(29, FI, FF))
    assert _quienes(repo) == []


def _todas(repo, area=None):
    return asyncio.run(repo.por_confirmar(FI, FF, area))


def test_quitar_la_decision_no_deja_las_horas_repartidas_sin_que_nadie_decida():
    db, repo = _base()
    _he(db, 29, "2026-12-01", 60, 45, "APROBADO")
    _he(db, 29, "2026-12-02", 30, 0, "RECHAZADO")
    _decidir(repo, 29, "CERO", None, 45.0)
    assert _todas(repo) == []
    asyncio.run(repo.quitar_politica(29, FI, FF))
    r = _todas(repo, "PRODUCCION")
    assert [(x["tipo"], x["empleado_id"], x["dias"], x["hoy"]) for x in r] == [("QUITADA", 29, 2, 45.0)]
    assert _todas(repo, "SEGURIDAD") == []
    _decidir(repo, 29, "CERO", None, 45.0)                        # se decide de nuevo
    assert _todas(repo) == []
    asyncio.run(repo.quitar_politica(29, FI, FF))
    db.con.execute("UPDATE horas_extras SET estado = 'APROBADO', minutos_autorizados = minutos_bruto")
    assert _todas(repo) == []                                     # nada sin pagar: no hay qué preguntar


def test_un_dia_decidido_a_mano_que_despues_suma_horas_pide_confirmar():
    db, repo = _base()
    for fecha, estado, aut in (("2026-12-01", "APROBADO", 60), ("2026-12-02", "RECHAZADO", 0), ("2026-12-03", "APROBADO", 60)):
        _he(db, 7, fecha, 60, aut, estado, origen="SISTEMA")
        asyncio.run(repo.marcar_excepcion(7, fecha, True))        # aprobado o rechazado a mano, mirando 01:00:00
    assert _todas(repo) == []
    db.con.execute("UPDATE horas_extras SET minutos_bruto = 180 WHERE fecha IN ('2026-12-01', '2026-12-02')")
    db.con.execute("UPDATE horas_extras SET minutos_bruto = 40 WHERE fecha = '2026-12-03'")          # bajó: no falta pagar nada
    r = _todas(repo, "SEGURIDAD")
    assert [(x["tipo"], x["fecha"], x["estado"], x["al_decidir"], x["hoy"]) for x in r] == [
        ("DIA", "2026-12-01", "APROBADO", 60.0, 180.0), ("DIA", "2026-12-02", "RECHAZADO", 60.0, 180.0)]
    assert [x["autorizado"] for x in r] == [60.0, 0.0]            # para poder dejarlo como estaba
    db.con.execute("UPDATE horas_extras SET minutos_autorizados = 180 WHERE fecha = '2026-12-01'")
    asyncio.run(repo.marcar_excepcion(7, "2026-12-01", True))     # se aprueba con lo de hoy
    asyncio.run(repo.marcar_excepcion(7, "2026-12-02", True))     # se confirma el rechazo
    assert _todas(repo) == []


def test_se_puede_ir_decidiendo_dia_a_dia_y_solo_pregunta_por_lo_que_falto_ver():
    # Quien usa la plataforma adelanta trabajo y sube el tope a medida que llegan las horas (dueño, 26-12-2026)
    db, repo = _base()
    tope = 0.0
    for n, bruto in enumerate((120, 90, 45), start=1):
        _he(db, 29, f"2026-12-0{n}", bruto, bruto, "APROBADO")
        tope += bruto
        _decidir(repo, 29, "PAGAR", tope, 0.0)
        assert _todas(repo) == []
    _he(db, 29, "2026-12-04", 50, 0, "RECHAZADO")                 # nadie volvió a mirarlo
    assert [(x["tipo"], x["al_decidir"], x["hoy"]) for x in _todas(repo)] == [("POLITICA", 0.0, 50.0)]


def test_las_decisiones_antiguas_toman_lo_que_quedaba_sin_pagar_de_la_auditoria():
    db = BaseSqlite()
    db.con.executescript("""
        CREATE TABLE cuadre_politicas (id INTEGER PRIMARY KEY AUTOINCREMENT, empleado_id INTEGER, fecha_inicio TEXT, fecha_fin TEXT,
            politica TEXT, minutos_a_pagar REAL, minutos_perdonados REAL DEFAULT 0, decidido_por TEXT, decidido_en TEXT,
            motivo TEXT, activa INTEGER DEFAULT 1, UNIQUE (empleado_id, fecha_inicio, fecha_fin));
        INSERT INTO cuadre_politicas (empleado_id, fecha_inicio, fecha_fin, politica, minutos_a_pagar) VALUES
            (29, '2026-11-26', '2026-12-25', 'PAGAR', 210), (5, '2026-11-26', '2026-12-25', 'CERO', NULL),
            (7, '2026-11-26', '2026-12-25', 'CERO', NULL);""")
    def anotar(emp, np, ini=FI):
        db.con.execute("INSERT INTO logs_auditoria (accion, detalle) VALUES ('DECIDIR_CUADRE', ?)",
                       (json.dumps({"empleado_id": emp, "tramo": [ini, FF], "no_pagadas": np}),))
    anotar(29, 999.0); anotar(29, 23.83); anotar(29, 1.0, "2026-10-26"); anotar(5, 144.4)
    db.con.execute("INSERT INTO logs_auditoria (accion, detalle) VALUES ('DECIDIR_CUADRE', 'texto cortado {')")
    repo = CuadreRepository(db)
    asyncio.run(repo.init_tables())
    asyncio.run(repo.init_tables())                               # al arrancar otra vez no cambia nada
    v = {r["empleado_id"]: r["minutos_no_pagados"] for r in db.con.execute("SELECT * FROM cuadre_politicas")}
    assert v == {29: 23.83, 5: 144.4, 7: None}                    # manda la última de su tramo; sin registro queda vacío
    _he(db, 7, "2026-12-01", 60, 0, "RECHAZADO")
    assert _quienes(repo) == []                                   # sin con qué comparar no se inventa un bloqueo


def test_dejar_lo_decidido_es_una_opcion_y_no_pagar_dice_que_quita_lo_aprobado():
    cq = (RAIZ / "frontend" / "js" / "cuadre_ui.js").read_text(encoding="utf-8")
    assert "boton(ya, fmt(ya))" in cq and "' queda como hoy.'" in cq and "'No se paga nada, tampoco las ' + fmt(topePorConfirmar())" in cq


def test_volver_a_repartir_no_toca_lo_guardado_al_decidir():
    src = (RAIZ / "backend" / "services" / "cuadre_service.py").read_text(encoding="utf-8")
    assert src.count("guardar_politica(") == 1 and "round(resumen['no_pagadas'], 4)" in src
    assert "minutos_no_pagados" not in src[src.index("async def aplicar_politica"):src.index("async def decidir_politica")]


def test_el_cierre_y_el_dashboard_se_detienen():
    src = (RAIZ / "backend" / "services" / "cierre_service.py").read_text(encoding="utf-8")
    assert "and len(he_por_confirmar) == 0" in src and 'if evaluacion.get("he_por_confirmar", 0) > 0:' in src
    r = clasificar_area(None, {"he_por_confirmar": 2})
    assert r["estado"] == "pendiente" and r["he_por_confirmar"] == 2
    for rel in (("dashboard_build", "src", "DashboardApp.jsx"), ("frontend", "js", "dashboard_react.js")):
        t = RAIZ.joinpath(*rel).read_text(encoding="utf-8")
        assert "he_por_confirmar" in t and "Horas extra sin decidir" in t


def test_el_paso_de_horas_extra_las_lista_y_la_ventana_deja_confirmar():
    js = (RAIZ / "frontend" / "js" / "marcaciones_ui.js").read_text(encoding="utf-8")
    p = js[js.index("window.cierrePaso3 = async function"):js.index("async function recargarPreEvaluacionCierre")]
    assert "ev.detalle_he_por_confirmar" in p and "Falta decidir si se pagan (" in p
    assert "c.tipo === 'DIA'" in p
    assert "if (personas.length || porConfirmar.length) {" in p   # con alguna, no aparece «Siguiente»
    cq = (RAIZ / "frontend" / "js" / "cuadre_ui.js").read_text(encoding="utf-8")
    assert "const p = data && !data.por_confirmar && data.politica;" in cq      # hay que elegir a sabiendas
    assert "if (estado.data.por_confirmar) return false;" in cq[cq.index("function esLaVigente()"):cq.index("function textoPolitica")]


def test_la_cantidad_a_pagar_se_puede_escribir_con_segundos_y_si_no_se_entiende_no_elige_nada():
    """26-12-2026: «28:00:00», puesto de una vez por la sugerencia del navegador, no marcaba «Pagar» ni avisaba."""
    import re
    cq = (RAIZ / "frontend" / "js" / "cuadre_ui.js").read_text(encoding="utf-8")
    otra = cq[cq.index("window.cuadreOtra = function"):cq.index("window.cuadreConfirmar = ")]
    patron = re.compile(re.search(r"const m = /(.+)/\.exec\(t\)", otra).group(1))
    assert patron.match("28:00:00").groups() == ("28", "00", "00") and patron.match("28:00").group(2) == "00" and patron.match("28")
    assert not any(patron.match(x) for x in ("", "28:75", "28.5", "28:00:99", "hola"))
    assert "estado.eleccion = m ? 'PAGAR' : null;" in otra and "+ Number(m[3] || 0) / 60 : null;" in otra
    assert 'id="cq-otra" autocomplete="off"' in cq
