# -*- coding: utf-8 -*-
"""Un día tiene libreta o justificación, nunca las dos (dueño, 29-12-2026).

En Noviembre 2026 un área se cerró con dos días que tenían las dos cosas: un borrador sin validar en un descanso operativo y una libreta
copiada a un peoneta que estaba de vacaciones. Las horas de esos días quedaron sumadas.
- Con justificación no se ingresa la libreta (ni a mano, ni por copia del chofer, ni «Reasignar turno»): primero se elimina la justificación.
- Con libreta no se justifica: primero se elimina la libreta. La inasistencia marcada no es una libreta: ese día sí se justifica.
- Al borrar la libreta del chofer se borra también la copia sin validar de sus acompañantes.
- El cierre frena con libretas sin validar y con días que tengan las dos cosas.
"""
import asyncio
import os
import sqlite3
from datetime import date

import pytest
from fastapi import HTTPException

os.environ.setdefault("SECRET_KEY", "x" * 40)

from backend.repositories.asistencia import AsistenciaRepository  # noqa: E402
from backend.repositories.configuracion import ConfiguracionRepository  # noqa: E402
from backend.routers import asistencia_libreta as asist  # noqa: E402
from backend.schemas.justificacion import JustificacionCreate  # noqa: E402
from backend.services import libreta_orden  # noqa: E402
from backend.services.cierre_service import CierreService  # noqa: E402
from backend.services.configuracion_service import ConfiguracionService  # noqa: E402
from backend.services.dashboard_pendientes import clasificar_area  # noqa: E402
from backend.tests.test_libreta_en_orden import ADMIN, TRAMOS_A, TRAMOS_B, _error, _fila, _guardar, entorno  # noqa: E402,F401

DIA = "2026-11-03"
R = os.path.join(os.path.dirname(__file__), '..', '..')


# ── Con justificación no se ingresa la libreta ──────────────────────────────────────────────────────────────────────────────
def test_un_dia_justificado_no_acepta_libreta(entorno):  # noqa: F811
    servicio, _, _ = entorno
    servicio.repository.db.justificados[(10, DIA)] = "Vacaciones"
    for cerrado in (True, False):
        e = _error(lambda: _guardar(servicio, cerrado=cerrado))
        assert e.status_code == 409
        assert e.detail == "Este día tiene «Vacaciones». Para ingresar la libreta, primero elimine esa justificación."
    assert servicio.repository.libretas == {}


def test_la_ventana_lo_dice_al_abrirse_y_tampoco_se_reasigna_ni_se_marca_inasistencia(entorno):  # noqa: F811
    servicio, _, _ = entorno
    repo = servicio.repository
    repo.db.justificados[(20, DIA)] = "Descanso Operativo"
    b = asyncio.run(asist._libreta_bloqueo(servicio, 20, DIA))
    assert b["motivo"] == "JUSTIFICADO" and "«Descanso Operativo»" in b["mensaje"]
    repo.libretas[(10, DIA)] = _fila(10)
    repo.enlaces[(20, DIA)] = 10
    e = _error(lambda: asyncio.run(asist.reasignar_turno_acompanante_180h(
        asist.Libreta180hReasignarRequest(empleado_id=20, fecha=DIA), service=servicio, current_user=ADMIN)))
    assert e.status_code == 409
    e = _error(lambda: asyncio.run(asist.marcar_inasistencia_libreta_180h(
        asist.Libreta180hInasistenciaRequest(empleado_id=20, fecha=DIA), service=servicio, current_user=ADMIN)))
    assert e.status_code == 409
    assert (20, DIA) not in repo.libretas


@pytest.mark.parametrize("fila, tiene", [
    (_fila(10, cerrado=1), True),                                  # validada y sin el permiso para editarla: igual se avisa
    (_fila(10, observaciones="[INASISTENCIA] no vino"), False),    # una inasistencia que después se justificó no es un choque
    (None, False),
])
def test_al_abrir_un_dia_justificado_se_dice_si_ademas_tiene_libreta(entorno, monkeypatch, fila, tiene):  # noqa: F811
    from backend.services import libreta_revision
    from backend.tests.test_libreta_en_orden import _Usuario

    async def nada(*a, **k):
        return None
    monkeypatch.setattr(libreta_revision, "contexto_revision", nada)
    monkeypatch.setattr(asist, "_enlazados_libreta", nada)
    servicio, _, _ = entorno
    servicio.repository.db.justificados[(10, DIA)] = "Vacaciones"
    if fila:
        servicio.repository.libretas[(10, DIA)] = fila
    r = asyncio.run(asist.get_libreta_180h(empleado_id=10, fecha=DIA, service=servicio, current_user=_Usuario()))
    assert r["bloqueo"]["motivo"] == "JUSTIFICADO" and r["bloqueo"]["tiene_libreta"] is tiene


def test_la_copia_del_chofer_no_llega_al_acompanante_justificado_y_se_avisa(entorno):  # noqa: F811
    servicio, _, _ = entorno
    repo = servicio.repository
    repo.db.justificados[(20, DIA)] = "Vacaciones"
    r = _guardar(servicio, cerrado=False, acompanantes=[20, 30])["data"]
    assert (20, DIA) not in repo.libretas and (30, DIA) in repo.libretas
    aviso = next(n for n in r["no_copiados"] if n["empleado_id"] == 20)
    assert aviso["motivo"] == "JUSTIFICADO" and "ese día tiene «Vacaciones»" in aviso["mensaje"]


# ── Al borrar la del chofer se va la copia sin validar ──────────────────────────────────────────────────────────────────────
def _borrar(servicio, emp=10):
    return asyncio.run(asist.delete_libreta_180h(empleado_id=emp, fecha=DIA, service=servicio, current_user=ADMIN))


def test_borrar_la_libreta_del_chofer_borra_la_copia_sin_validar(entorno):  # noqa: F811
    servicio, _, _ = entorno
    repo = servicio.repository
    repo.libretas[(10, DIA)], repo.libretas[(20, DIA)] = _fila(10), _fila(20)
    repo.enlaces[(20, DIA)] = 10
    r = _borrar(servicio)
    assert repo.libretas == {} and repo.enlaces == {}
    assert (20, DIA) in servicio.recalculados and (10, DIA) in servicio.recalculados
    assert [(c["empleado_id"], c["borrada"]) for c in r["copias"]] == [(20, True)]
    assert "20" in str(repo.db.auditoria[-1])


@pytest.mark.parametrize("fila, cerrado, motivo", [
    (_fila(20, cerrado=1), False, "su día está validado"),
    (_fila(20, tramos=TRAMOS_B), False, "tiene horas propias"),
    (_fila(20), True, "su período está cerrado"),
])
def test_lo_que_no_es_una_copia_sin_validar_se_conserva_y_se_avisa(entorno, fila, cerrado, motivo):  # noqa: F811
    servicio, _, _ = entorno
    repo = servicio.repository
    repo.libretas[(10, DIA)], repo.libretas[(20, DIA)] = _fila(10), fila
    repo.enlaces[(20, DIA)] = 10
    if cerrado:
        repo.cerrados.add((20, DIA))
    r = _borrar(servicio)
    assert (20, DIA) in repo.libretas and (10, DIA) not in repo.libretas
    assert motivo in r["copias"][0]["mensaje"] and not r["copias"][0]["borrada"]


def test_la_inasistencia_marcada_del_acompanante_no_se_borra(entorno):  # noqa: F811
    servicio, _, _ = entorno
    repo = servicio.repository
    repo.libretas[(10, DIA)] = _fila(10, tramos=[0] * 96)
    repo.libretas[(20, DIA)] = _fila(20, tramos=[0] * 96, observaciones="[INASISTENCIA] no vino")
    repo.enlaces[(20, DIA)] = 10
    assert _borrar(servicio)["copias"] == [] and (20, DIA) in repo.libretas


# ── Con libreta no se justifica ─────────────────────────────────────────────────────────────────────────────────────────────
class _Lite:
    """SQLite en memoria con lo justo para las consultas reales."""
    def __init__(self):
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.executescript("""
            CREATE TABLE empleados (id INTEGER, nombre TEXT, apellido_paterno TEXT, apellido_materno TEXT);
            CREATE TABLE areas (id INTEGER, nombre TEXT);
            CREATE TABLE historial_areas (empleado_id INTEGER, area_id INTEGER, fecha_desde TEXT, fecha_hasta TEXT, validado INTEGER);
            CREATE TABLE justificacion_tipos (id INTEGER, nombre TEXT);
            CREATE TABLE justificaciones (id INTEGER PRIMARY KEY, empleado_id INTEGER, tipo_id INTEGER, fecha_inicio TEXT, fecha_fin TEXT);
            CREATE TABLE libreta_art25bis_dias (id INTEGER PRIMARY KEY, empleado_id INTEGER, fecha TEXT, cerrado INTEGER, minutos_efectivos INTEGER, observaciones TEXT);
            INSERT INTO empleados VALUES (1, 'ANA', 'ROJASIN', 'LEALIN'), (2, 'BETO', 'SOTOLIN', 'MUÑOLIN');
            INSERT INTO areas VALUES (7, 'TRANSPORTE'), (8, 'PLANTA');
            INSERT INTO historial_areas VALUES (1, 7, '2026-01-01', NULL, 1), (2, 8, '2026-01-01', NULL, 1);
            INSERT INTO justificacion_tipos VALUES (1, 'Vacaciones'), (2, 'Descanso Operativo');
        """)

    async def fetch_all(self, sql, params=()):
        return [dict(r) for r in self.con.execute(sql, params).fetchall()]

    async def fetch_one(self, sql, params=()):
        r = self.con.execute(sql, params).fetchone()
        return dict(r) if r else None

    async def execute(self, sql, params=()):
        return self.con.execute(sql, params)

    async def table_exists(self, nombre):
        return True

    def libreta(self, emp, fecha, cerrado=1, obs="", minutos=60):
        self.con.execute("INSERT INTO libreta_art25bis_dias (empleado_id, fecha, cerrado, minutos_efectivos, observaciones) VALUES (?,?,?,?,?)",
                         (emp, fecha, cerrado, minutos, obs))

    def justificar(self, emp, ini, fin, tipo=1):
        self.con.execute("INSERT INTO justificaciones (empleado_id, tipo_id, fecha_inicio, fecha_fin) VALUES (?,?,?,?)", (emp, tipo, ini, fin))


def _servicio_config(db):
    s = ConfiguracionService.__new__(ConfiguracionService)
    s.repository, s.notification_service = ConfiguracionRepository(db), None
    return s


def _validar(db, ini, fin, emp=1):
    return asyncio.run(_servicio_config(db)._validar_sin_libreta(emp, ini, fin))


def test_un_dia_con_libreta_no_se_justifica():
    db = _Lite()
    db.libreta(1, "2026-11-05")
    with pytest.raises(HTTPException) as e:
        _validar(db, "2026-11-05", "2026-11-05")
    assert e.value.status_code == 409
    assert e.value.detail == "El 05-11-2026 ya tiene libreta. Para justificarlo, primero elimine la libreta de ese día."
    _validar(db, "2026-11-06", "2026-11-06")           # otro día
    _validar(db, "2026-11-05", "2026-11-05", emp=2)    # otra persona


def test_un_rango_dice_que_dias_tienen_libreta_y_el_borrador_vacio_tambien_cuenta():
    db = _Lite()
    for d in ("2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05"):
        db.libreta(1, d, cerrado=0, minutos=0)
    with pytest.raises(HTTPException) as e:
        _validar(db, "2026-11-01", "2026-11-15")
    assert e.value.detail.startswith("Ya tienen libreta: 02-11-2026, 03-11-2026, 04-11-2026 y 1 más.")


def test_la_inasistencia_marcada_si_se_puede_justificar():
    db = _Lite()
    db.libreta(1, "2026-11-05", cerrado=0, obs="[INASISTENCIA] no vino", minutos=0)
    _validar(db, "2026-11-05", "2026-11-05")


@pytest.mark.parametrize("editar", [False, True])
def test_crear_y_editar_una_justificacion_pasan_por_la_revision(monkeypatch, editar):
    """Se frena ANTES de guardar y de avisar por correo."""
    db = _Lite()
    db.libreta(1, "2026-11-05")
    s = _servicio_config(db)
    guardados = []

    async def nada(*a, **k):
        return None

    async def tipos():
        return [{"id": 1, "nombre": "Vacaciones", "min_dias": None, "max_dias": None, "frecuencia_anual": None}]

    async def habiles(*a, **k):
        return 1

    async def previa(i):
        return {"id": i, "empleado_id": 1, "fecha_inicio": "2026-11-09", "fecha_fin": "2026-11-09"}

    async def guardar(*a, **k):
        guardados.append(a)
        return 1

    monkeypatch.setattr(s, "_validar_solapamiento", nada)
    monkeypatch.setattr(s, "_validar_periodo_cerrado", nada)
    monkeypatch.setattr(s, "_calcular_dias_habiles", habiles)
    monkeypatch.setattr(s.repository, "get_all_tipos_justificacion", tipos)
    monkeypatch.setattr(s.repository, "get_justificacion_by_id", previa)
    monkeypatch.setattr(s.repository, "create_justificacion", guardar)
    monkeypatch.setattr(s.repository, "update_justificacion", guardar)

    def pedir(dia):
        j = JustificacionCreate(empleado_id=1, tipo_id=1, fecha_inicio=dia, fecha_fin=dia)
        return asyncio.run(s.update_justificacion(5, j) if editar else s.create_justificacion(j))

    with pytest.raises(HTTPException) as e:
        pedir(date(2026, 11, 5))
    assert e.value.status_code == 409 and guardados == []
    pedir(date(2026, 11, 6))
    assert len(guardados) == 1


# ── El cierre ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _por_resolver(db, area="TRANSPORTE"):
    return asyncio.run(AsistenciaRepository(db).get_libretas_por_resolver("2026-10-26", "2026-11-25", area))


def test_el_cierre_ve_las_sin_validar_y_las_que_chocan(monkeypatch):
    async def nada(self):
        return None
    monkeypatch.setattr(AsistenciaRepository, "_ensure_libreta_table", nada)
    db = _Lite()
    db.libreta(1, "2026-11-02", cerrado=0)                                        # sin validar y además justificado
    db.justificar(1, "2026-11-02", "2026-11-02", tipo=2)
    db.libreta(1, "2026-11-05")                                                   # validada, en medio de vacaciones
    db.justificar(1, "2026-11-04", "2026-11-06")
    db.libreta(1, "2026-11-09", cerrado=0)                                        # solo sin validar
    db.libreta(1, "2026-11-10")                                                   # correcta
    db.libreta(1, "2026-11-11", cerrado=0, obs="[INASISTENCIA] no vino", minutos=0)   # inasistencia: no frena
    db.libreta(1, "2026-11-26", cerrado=0)                                        # otro período
    db.libreta(2, "2026-11-03", cerrado=0)                                        # otra área
    assert [(x["fecha"], x["justificacion"]) for x in _por_resolver(db)] == [
        ("2026-11-02", "Descanso Operativo"), ("2026-11-05", "Vacaciones"), ("2026-11-09", None)]
    assert [x["empleado_id"] for x in _por_resolver(db, "PLANTA")] == [2]
    assert len(_por_resolver(db, "Todas")) == 4


def test_ejecutar_el_cierre_se_niega(monkeypatch):
    s = CierreService.__new__(CierreService)

    async def evaluacion(*a, **k):
        return {"he_pendientes": 0, "anomalias": 0, "en_curso": 0, "inasistencias_injustificadas": 0, "libretas_por_resolver": 1}
    monkeypatch.setattr(s, "evaluar_cierre", evaluacion, raising=False)
    with pytest.raises(ValueError, match="queda 1 libreta por resolver"):
        asyncio.run(s.ejecutar_cierre("2026-10-26", "2026-11-25", "TRANSPORTE", True, {}))


def test_el_dashboard_y_el_asistente_tambien_lo_muestran():
    assert clasificar_area(None, {"libretas_por_resolver": 1})["estado"] == "pendiente"
    assert clasificar_area(None, {"libretas_por_resolver": 1})["libretas_por_resolver"] == 1
    leer = lambda *p: open(os.path.join(R, *p), encoding='utf-8').read()
    ui = leer('frontend', 'js', 'marcaciones_ui.js')
    assert ui.count("${libHtml}") == 2 and "libN > 0 || frN > 0" in ui
    assert "and len(libretas) == 0" in leer('backend', 'services', 'cierre_service.py')
    for f in (('dashboard_build', 'src', 'DashboardApp.jsx'), ('frontend', 'js', 'dashboard_react.js')):
        assert leer(*f).count("libretas_por_resolver") >= 3


def test_mensaje_de_una_justificacion_de_varios_dias():
    assert "«Vacaciones» (del 02-11-2026 al 06-11-2026)" in libreta_orden.mensaje_justificado(
        {"nombre": "Vacaciones", "fecha_inicio": "2026-11-02", "fecha_fin": "2026-11-06"})
