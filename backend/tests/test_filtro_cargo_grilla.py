"""Filtro «Cargo» de Control de Asistencia (pedido de la persona dueña, 01-12-2026): la grilla, la lista de empleados y el
Excel se acotan a quienes tuvieron ese cargo algún día del período. Quien cambió de labor a mitad de período aparece con
cualquiera de sus dos cargos; sin historial vale el cargo de la ficha; un cargo de Artículo 22 no se ofrece en la lista.
Datos inventados; sin nombres de personas."""
import asyncio
import inspect
import sqlite3
from pathlib import Path

from backend.services.cargos_periodo import cargos_en_periodo, con_cargo, lista_de_cargos

RAIZ = Path(__file__).resolve().parents[2]
PI, PF = "2026-10-26", "2026-11-25"


class BaseSqlite:
    def __init__(self):
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.execute("CREATE TABLE empleados (id INTEGER PRIMARY KEY, cargo_id INTEGER)")
        self.con.execute("CREATE TABLE cargos (id INTEGER PRIMARY KEY, nombre TEXT, excluido_asistencia INTEGER DEFAULT 0)")
        self.con.execute("CREATE TABLE historial_cargos (id INTEGER PRIMARY KEY, empleado_id INTEGER, cargo_id INTEGER, fecha_desde TEXT, fecha_hasta TEXT)")

    async def fetch_all(self, sql, params=()):
        return [dict(f) for f in self.con.execute(sql, params).fetchall()]

    async def table_exists(self, nombre):
        return bool(self.con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (nombre,)).fetchone())


def _base():
    db = BaseSqlite()
    for c in [(1, "OPERARIO", 0), (2, "CHOFER", 0), (3, "PEONETA", 0), (4, "GERENTE", 1)]:
        db.con.execute("INSERT INTO cargos VALUES (?, ?, ?)", c)
    for e in [(10, 1), (11, 2), (12, 2), (13, 3), (14, 4)]:
        db.con.execute("INSERT INTO empleados VALUES (?, ?)", e)
    db.con.executemany("INSERT INTO historial_cargos (empleado_id, cargo_id, fecha_desde, fecha_hasta) VALUES (?, ?, ?, ?)", [
        (10, 1, "2020-01-01", None),
        (11, 3, "2020-01-01", "2026-11-09"),      # peoneta hasta el 09-11 y chofer desde el 10-11
        (11, 2, "2026-11-10", None),
        (12, 3, "2020-01-01", "2026-10-25"),      # cambió antes del período: en el período solo fue chofer
        (12, 2, "2026-10-26", None),
        # 13 no tiene historial: vale el cargo de la ficha
        (14, 4, "2020-01-01", None),
    ])
    return db


def _cargos(db, ids=(10, 11, 12, 13, 14)):
    return asyncio.run(cargos_en_periodo(db, list(ids), PI, PF))


def test_quien_cambio_de_labor_en_el_periodo_tiene_los_dos_cargos():
    c = _cargos(_base())
    assert c[11] == {2, 3}
    assert c[12] == {2}                 # el tramo de peoneta terminó antes del período
    assert c[10] == {1}


def test_sin_historial_vale_el_cargo_de_la_ficha():
    assert _cargos(_base())[13] == {3}


def test_sin_fechas_vale_el_cargo_de_la_ficha():
    c = asyncio.run(cargos_en_periodo(_base(), [11, 12], None, None))
    assert c == {11: {2}, 12: {2}}


def test_el_filtro_deja_a_quienes_tuvieron_el_cargo_en_el_mismo_orden():
    c = _cargos(_base())
    personas = [{"id": i} for i in (13, 12, 11, 10)]
    assert [p["id"] for p in con_cargo(personas, c, 2)] == [12, 11]
    assert [p["id"] for p in con_cargo(personas, c, 3)] == [13, 11]
    assert con_cargo(personas, c, 99) == []


def test_la_lista_de_cargos_va_en_orden_y_sin_los_de_articulo_22():
    lista = asyncio.run(lista_de_cargos(_base(), _cargos(_base())))
    assert [x["nombre"] for x in lista] == ["CHOFER", "OPERARIO", "PEONETA"]
    assert asyncio.run(lista_de_cargos(_base(), {})) == []


def test_la_grilla_los_filtros_y_el_excel_reciben_el_cargo():
    from backend.routers.asistencia import get_filters_data, get_matriz_asistencia
    from backend.routers.reportes import export_asistencia_excel
    for f in (get_matriz_asistencia, get_filters_data, export_asistencia_excel):
        assert "cargo_id" in inspect.signature(f).parameters
    js = (RAIZ / "frontend/js/marcaciones_ui.js").read_text(encoding="utf-8")
    assert 'id="marcacion-cargo"' in js and "&cargo_id=" in js
    assert "cargo_id" in (RAIZ / "frontend/js/asistencia.js").read_text(encoding="utf-8")
