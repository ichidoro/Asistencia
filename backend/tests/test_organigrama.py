"""Organigrama (02-12-2026, pedido de la persona dueña a partir de su ejemplo): un módulo aparte, enganchado con los
cargos, las áreas y las personas del sistema. La Gerencia General está sobre dos empresas (Llenado y Plásticos) y hay
cargos que atienden a ambas; la empresa se asigna por cargo. Las dependencias se pueden corregir después."""
import ast
import json
from pathlib import Path

from backend.services.organigrama_arbol import (ALTO_CUADRO, ANCHO_CUADRO, MARGEN_X, PASO_X, PASO_Y, TONOS, armar_vista,
                                                 disponer, etiqueta_horario, forma_circulo, posiciones, resolver_semilla)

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


def test_la_carga_inicial_trae_los_colores_del_ejemplo():
    tonos = {c["clave"]: c.get("tono") for c in SEMILLA["cuadros"]}
    assert all(t is None or t in TONOS for t in tonos.values())
    assert sum(1 for t in tonos.values() if t) >= 25   # los 25 del ejemplo (y la Gerencia General)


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
    assert len(rutas) == 9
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


# ---------- Aviso de los cargos que quedan fuera (03-12-2026, opción C de la persona dueña) ----------
def test_la_campana_cuenta_lo_mismo_que_la_tarjeta_fuera_del_organigrama_y_sin_nombres():
    import asyncio
    from backend.services.organigrama_service import OrganigramaService
    cuadros = [{"id": 1, "cargo_id": 10, "area_id": 100}]
    personas = [
        {"nombre": "PEREZ SOTO ANA", "cargo_id": 10, "area_id": 100, "area": "PRODUCCION", "cargo": "OPERARIO", "art22": 0},
        {"nombre": "ROJAS DIAZ LUIS", "cargo_id": 10, "area_id": 200, "area": "PLASTICOS", "cargo": "OPERARIO", "art22": 0},
        {"nombre": "SOTO PAZ EVA", "cargo_id": 10, "area_id": 200, "area": "PLASTICOS", "cargo": "OPERARIO", "art22": 0},
        {"nombre": "MUÑOZ VERA EVA", "cargo_id": 12, "area_id": 300, "area": "GERENCIA", "cargo": "GERENTE", "art22": 1},
        {"nombre": "SIN CARGO", "cargo_id": None, "area_id": 300, "area": "GERENCIA", "cargo": None, "art22": 0}]

    class Repo:
        async def get_cuadros(self):
            return cuadros

        async def get_personas_activas(self):
            return personas

    servicio = OrganigramaService.__new__(OrganigramaService)
    servicio.repo = Repo()
    aviso = asyncio.run(servicio.aviso())
    fuera = armar_vista(cuadros, personas, None)["fuera"]
    # Un cargo fuera en un área cuenta una vez; quien no tiene cargo no cuenta (no hay cuadro que ponerle)
    assert aviso == {"cargos": len(fuera), "personas": sum(len(f["personas"]) for f in fuera)} == {"cargos": 2, "personas": 3}


def test_la_campana_y_la_lista_estan_enganchadas():
    html = (RAIZ / "frontend" / "index.html").read_text(encoding="utf-8")
    assert 'id="campana" role="button" data-bs-toggle="dropdown"' in html and 'id="campana-menu"' in html
    alertas = (RAIZ / "frontend" / "js" / "alerts_ui.js").read_text(encoding="utf-8")
    # Solo a quien puede ubicarlos; sin ese aviso, la campana sigue yendo directo a Contratos
    assert "hasPermission('organigrama.editar')" in alertas and "/api/organigrama/aviso/" in alertas
    assert "if (hayAvisoOrganigrama()) { pintarMenuCampana(); return; }" in alertas and "irAContratos();" in alertas
    js = (RAIZ / "frontend" / "js" / "organigrama.js").read_text(encoding="utf-8")
    assert "window.ponerAvisoOrganigrama({ cargos: D.fuera.length" in js and "verFuera: verFuera" in js
    # «Ubicar» trae el cargo y el área de esa fila, y no elige por la persona de quién depende ni la empresa
    assert "data-ubicar-cargo" in js and "data-ubicar-area" in js
    assert "Elija de quién depende…" in js and "Elija la empresa…" in js


def test_el_minificador_no_cambia_los_textos_de_la_campana():
    import re
    import pytest
    rjsmin = pytest.importorskip("rjsmin")
    js = (RAIZ / "frontend" / "js" / "alerts_ui.js").read_text(encoding="utf-8")
    plantillas = lambda s: re.findall(r"`[^`]*`", s)
    assert plantillas(rjsmin.jsmin(js)) == plantillas(js)


# ---------- Lienzo como el ejemplo (03-12-2026) ----------
def _arbol():
    # 1 jefe con 3 subordinados; el del medio tiene 2 propios; uno de esos, otro más abajo
    return [{"id": 1, "padre_id": None, "orden": 0}, {"id": 2, "padre_id": 1, "orden": 0}, {"id": 3, "padre_id": 1, "orden": 1},
            {"id": 4, "padre_id": 1, "orden": 2}, {"id": 5, "padre_id": 3, "orden": 0}, {"id": 6, "padre_id": 3, "orden": 1},
            {"id": 7, "padre_id": 6, "orden": 0}]


def _se_tapan(pos):
    ps = list(pos.values())
    return any(abs(a[0] - b[0]) < ANCHO_CUADRO and abs(a[1] - b[1]) < ALTO_CUADRO for i, a in enumerate(ps) for b in ps[i + 1:])


def test_auto_alinear_pone_cada_nivel_en_una_fila_y_centra_a_cada_jefe():
    cs = _arbol()
    pos = disponer(cs)
    nivel = {1: 0, 2: 1, 3: 1, 4: 1, 5: 2, 6: 2, 7: 3}
    for cid, n in nivel.items():
        assert pos[cid][1] == pos[1][1] + n * PASO_Y
    assert pos[1][0] == (pos[2][0] + pos[4][0]) / 2          # jefe al centro de los suyos
    assert pos[3][0] == (pos[5][0] + pos[6][0]) / 2
    assert pos[7][0] == pos[6][0]                            # uno solo: justo debajo
    assert pos[2][0] < pos[3][0] < pos[4][0]                 # respeta el orden entre hermanos
    assert not _se_tapan(pos)


def test_auto_alinear_usa_el_espacio_bajo_un_cargo_sin_subordinados():
    # Jefe 1 con tres subordinados: 2 sin nadie a cargo, 3 con cuatro personas a cargo y 4 sin nadie. Como en el ejemplo,
    # la fila de los subordinados de 3 puede pasar por debajo de 2: no se corre a la derecha por él.
    cs = [{"id": 1, "padre_id": None, "orden": 0}, {"id": 2, "padre_id": 1, "orden": 0},
          {"id": 3, "padre_id": 1, "orden": 1}, {"id": 4, "padre_id": 1, "orden": 2}]
    cs += [{"id": 10 + i, "padre_id": 3, "orden": i} for i in range(4)]
    pos = disponer(cs)
    assert not _se_tapan(pos)
    assert pos[10][0] <= pos[2][0]                           # el primero de abajo queda bajo el 2 (o más a la izquierda)
    assert pos[3][0] == (pos[10][0] + pos[13][0]) / 2        # cada jefe al centro de los suyos
    assert pos[1][0] == (pos[2][0] + pos[4][0]) / 2
    assert pos[3][0] - pos[2][0] >= PASO_X and pos[4][0] - pos[3][0] >= PASO_X  # en su fila, con la separación del ejemplo
    assert min(x for x, _ in pos.values()) == MARGEN_X
    ancho = max(x for x, _ in pos.values()) - min(x for x, _ in pos.values())
    assert ancho == 3 * PASO_X                               # sin columnas vacías: lo que ocupan los cuatro de abajo


def test_auto_alinear_respeta_el_orden_de_izquierda_a_derecha_en_que_los_dejo_la_persona():
    cs = _arbol()
    for c, x in zip(cs, (500, 900, 100, 400, 0, 0, 0)):   # en el lienzo, el 3 quedó a la izquierda del 4 y este del 2
        c["pos_x"], c["pos_y"] = x, 0
    pos = disponer(cs)
    assert pos[3][0] < pos[4][0] < pos[2][0]


def test_los_cuadros_quedan_donde_los_dejaron_y_uno_nuevo_busca_lugar_libre_bajo_su_jefe():
    cs = _arbol()
    puestos = disponer(cs)
    for c in cs:
        c["pos_x"], c["pos_y"] = puestos[c["id"]]
    cs[1]["pos_x"], cs[1]["pos_y"] = 1234.0, 987.0           # la persona movió uno
    nuevo = {"id": 8, "padre_id": 1, "orden": 3}
    pos = posiciones(cs + [nuevo])
    assert pos[2] == (1234.0, 987.0) and pos[5] == puestos[5]
    assert pos[8][1] == pos[1][1] + PASO_Y                   # una fila bajo su jefe
    assert not _se_tapan(pos)


def test_sin_lugares_guardados_se_alinea_todo_y_un_circulo_no_se_queda_dando_vueltas():
    cs = _arbol()
    assert posiciones(cs) == disponer(cs)
    roto = [{"id": 1, "padre_id": 2, "orden": 0}, {"id": 2, "padre_id": 1, "orden": 0}]
    assert set(disponer(roto)) == {1, 2}
    roto[0]["pos_x"], roto[0]["pos_y"] = 10, 10
    assert set(posiciones(roto)) == {1, 2}
