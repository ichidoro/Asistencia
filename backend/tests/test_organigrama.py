"""Organigrama (02-12-2026, pedido de la persona dueña a partir de su ejemplo): un módulo aparte, enganchado con los
cargos, las áreas y las personas del sistema. La Gerencia General está sobre dos empresas (Llenado y Plásticos) y hay
cargos que atienden a ambas; la empresa se asigna por cargo. Las dependencias se pueden corregir después."""
import ast
import json
from pathlib import Path

from backend.services.organigrama_arbol import armar_vista, etiqueta_horario, forma_circulo, resolver_semilla

RAIZ = Path(__file__).resolve().parents[2]
SEMILLA = json.loads((RAIZ / "backend" / "data" / "organigrama_inicial.json").read_text(encoding="utf-8"))


# ---------- Carga inicial ----------
def test_la_carga_inicial_trae_los_cuadros_del_ejemplo_y_la_gerencia_general():
    cs = SEMILLA["cuadros"]
    assert len(cs) == 28 and SEMILLA["empresas"] == ["Llenado", "Plásticos"]
    claves = {c["clave"] for c in cs}
    assert all(c["padre"] is None or c["padre"] in claves for c in cs)
    raices = [c for c in cs if c["padre"] is None]
    assert [r["cargo"] for r in raices] == ["GERENTE GENERAL"] and raices[0]["compartido"]
    assert sum(c["dotacion_planificada"] or 0 for c in cs) == 80
    # Lo que no se sabía queda «por confirmar»
    dudas = {c["clave"] for c in cs if c["dependencia_por_confirmar"]}
    assert dudas == {"subgerente-operaciones", "subgerente-planificacion-plasticos", "subgerente-operaciones-plasticos"}


def test_la_carga_inicial_no_forma_circulos():
    ids = {c["clave"]: i for i, c in enumerate(SEMILLA["cuadros"])}
    padres = {ids[c["clave"]]: ids.get(c["padre"]) for c in SEMILLA["cuadros"]}
    for c in SEMILLA["cuadros"]:
        assert not forma_circulo(padres, ids[c["clave"]], ids.get(c["padre"]))


def test_engancha_por_nombre_y_por_alias_y_avisa_lo_que_falta():
    semilla = {"cuadros": [
        {"clave": "a", "padre": None, "titulo": "Jefe", "cargo": "JEFE DE PRODUCCION", "area": "PRODUCCION"},
        {"clave": "b", "padre": "a", "titulo": "Supervisor", "cargo": "SUPERVISOR ELABORACI", "area": "PRODUCCION"},
        {"clave": "c", "padre": "x", "titulo": "Sin jefe", "cargo": "OPERARIO ASEO", "area": "PRODUCCION"},
        {"clave": "d", "padre": "a", "titulo": "Fantasma", "cargo": "NO EXISTE", "area": "PRODUCCION"}]}
    cargos = [{"id": 1, "nombre": "JEFE DE PRODUCCION"}, {"id": 2, "nombre": "SUPERVISOR ELABORACION"}, {"id": 3, "nombre": "OPERARIO ASEO"}]
    alias = [{"alias": "SUPERVISOR ELABORACI", "cargo_id": 2}]
    listos, faltan = resolver_semilla(semilla, cargos, alias, [{"id": 9, "nombre": "PRODUCCION"}], [])
    assert {c["clave"]: (c["cargo_id"], c["area_id"]) for c in listos} == {"a": (1, 9), "b": (2, 9), "c": (3, 9)}
    assert next(c for c in listos if c["clave"] == "c")["padre"] is None   # su jefe no existe: queda arriba
    assert any("NO EXISTE" in f for f in faltan) and any("Sin jefe" in f for f in faltan)


# ---------- Reglas ----------
def test_un_cargo_no_puede_terminar_dependiendo_de_si_mismo():
    padres = {1: None, 2: 1, 3: 2, 4: 1}
    assert forma_circulo(padres, 2, 3)       # el jefe bajo su propio subordinado
    assert forma_circulo(padres, 2, 2)
    assert not forma_circulo(padres, 3, 4)   # a otra rama: bien
    assert not forma_circulo(padres, 2, None)


def test_el_horario_se_muestra_como_en_la_aplicacion():
    assert etiqueta_horario("JJV Produccion", "CICLO_INTELIGENTE", 42, False) == "JJV Produccion · 42 h"
    assert etiqueta_horario("Tradicional Transporte", "BOLSA_FLEXIBLE", 180, False) == "Tradicional Transporte · 180 h al mes"
    assert etiqueta_horario(None, None, None, True) == "Art. 22 · sin horario"
    assert etiqueta_horario(None, None, None, False) == "Sin horario asignado"


def test_las_personas_salen_de_su_cargo_y_area_y_las_demas_quedan_fuera():
    cuadros = [{"id": 1, "cargo_id": 10, "area_id": 100}, {"id": 2, "cargo_id": 11, "area_id": 100}]
    personas = [
        {"nombre": "PEREZ SOTO ANA", "cargo_id": 10, "area_id": 100, "area": "PRODUCCION", "cargo": "OPERARIO", "horario": "H", "art22": 0},
        {"nombre": "ROJAS DIAZ LUIS", "cargo_id": 10, "area_id": 200, "area": "PLASTICOS", "cargo": "OPERARIO", "horario": "H", "art22": 0},
        {"nombre": "MUÑOZ VERA EVA", "cargo_id": 12, "area_id": 300, "area": "GERENCIA", "cargo": "GERENTE", "horario": "A", "art22": 1}]
    v = armar_vista(cuadros, personas, None)
    assert [p["nombre"] for p in v["cuadros"][0]["personas"]] == ["PEREZ SOTO ANA"]   # mismo cargo, otra área: no
    assert v["cuadros"][1]["personas"] == []
    assert [(f["cargo"], f["area"], len(f["personas"]), f["art22"]) for f in v["fuera"]] == [
        ("GERENTE", "GERENCIA", 1, True), ("OPERARIO", "PLASTICOS", 1, False)]


def test_de_otras_areas_solo_se_ve_cuantas_personas_son():
    cuadros = [{"id": 1, "cargo_id": 10, "area_id": 100}]
    personas = [{"nombre": "PEREZ SOTO ANA", "cargo_id": 10, "area_id": 100, "area": "PRODUCCION", "cargo": "X", "horario": "H", "art22": 0}]
    assert armar_vista(cuadros, personas, {"LOGISTICA TRADICIONAL"})["cuadros"][0]["personas"] == [{"nombre": None, "horario": "H", "art22": False}]
    assert armar_vista(cuadros, personas, {"PRODUCCION"})["cuadros"][0]["personas"][0]["nombre"] == "PEREZ SOTO ANA"


# ---------- Permisos y enganche con la aplicación ----------
def _permisos_de_las_rutas():
    arbol = ast.parse((RAIZ / "backend" / "routers" / "organigrama.py").read_text(encoding="utf-8"))
    out = {}
    for n in arbol.body:
        if isinstance(n, ast.AsyncFunctionDef) and n.decorator_list:
            metodo = n.decorator_list[0].func.attr
            fuente = ast.unparse(n.args)
            out[n.name] = (metodo, "organigrama.editar" if "organigrama.editar" in fuente else "organigrama.ver" if "organigrama.ver" in fuente else None)
    return out


def test_ver_pide_ver_y_todo_cambio_pide_editar():
    rutas = _permisos_de_las_rutas()
    assert len(rutas) == 7
    for nombre, (metodo, permiso) in rutas.items():
        assert permiso == ("organigrama.ver" if metodo == "get" else "organigrama.editar"), nombre


def test_el_modulo_esta_enganchado_en_la_aplicacion():
    seg = (RAIZ / "backend" / "repositories" / "seguridad.py").read_text(encoding="utf-8")
    assert "('organigrama.ver'," in seg and "('organigrama.editar'," in seg
    assert "app.include_router(organigrama.router" in (RAIZ / "backend" / "main.py").read_text(encoding="utf-8")
    assert "OrganigramaService(db).preparar()" in (RAIZ / "backend" / "core" / "events.py").read_text(encoding="utf-8")
    html = (RAIZ / "frontend" / "index.html").read_text(encoding="utf-8")
    assert 'data-page="organigrama" data-permiso="organigrama.ver"' in html and 'id="page-organigrama"' in html
    assert "/static/js/organigrama.js" in html
    assert "OrganigramaModule.init()" in (RAIZ / "frontend" / "js" / "main.js").read_text(encoding="utf-8")
    assert '"css/organigrama.css"' in (RAIZ / "backend" / "services" / "static_files.py").read_text(encoding="utf-8")
    ui = (RAIZ / "frontend" / "js" / "seguridad_ui.js").read_text(encoding="utf-8")
    assert ui.count("'organigrama.ver':") == 2 and ui.count("'organigrama.editar':") == 2


def test_el_minificador_del_servidor_no_cambia_los_textos_de_la_pantalla():
    # rjsmin (minificado en caliente) no entiende una plantilla `…` escrita dentro del ${…} de otra: le quitaba el espacio
    # después de cada ${…} («18de 19»). Por eso la pantalla arma cada pedazo aparte; esta prueba lo vigila.
    import re
    import pytest
    rjsmin = pytest.importorskip("rjsmin")
    js = (RAIZ / "frontend" / "js" / "organigrama.js").read_text(encoding="utf-8")
    plantillas = lambda s: re.findall(r"`[^`]*`", s)
    assert plantillas(rjsmin.jsmin(js)) == plantillas(js)


def test_la_pantalla_no_tiene_nombres_de_cargos_ni_empresas_escritos():
    # Las empresas vienen de la base; la pantalla no decide nada por el nombre de un cargo, área o empresa
    js = (RAIZ / "frontend" / "js" / "organigrama.js").read_text(encoding="utf-8")
    for fijo in ("Llenado", "Plásticos", "PRODUCCION", "LOGISTICA", "subgerente-", "jefe-produccion", "GERENTE"):
        assert fijo not in js, fijo
    assert "window.Ayuda.esc" in js
