"""4 Productos: el ciclo que se evalúa cada mes y el bloqueo después de pedir (decisiones de la persona dueña, 04-12-2026).
- Desde Diciembre 2026 el beneficio se mide del 1 al último día del mes; los meses anteriores siguen con el período de
  cierre y su cierre a mano. Cada mes se programa en la pestaña Calendario (permiso «productos_4.calendario»).
- La elección se cierra sola al terminar el último día del ciclo.
- Se puede pedir durante el mes; quien después falta queda bloqueado: su elección se guarda, pero no se cuenta para
  preparar ni se entrega mientras no califique (vuelve sola si su falta se justifica con algo que cuenta como asistido).
Datos inventados; sin nombres de personas.
"""
import ast
import asyncio
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from backend.services import productos_4_ciclos as C
from backend.services.productos_4_service import Productos4Service

RAIZ = Path(__file__).resolve().parents[2]
HOY = "2026-12-04"
CIERRE_NOV = ("2026-10-26", "2026-11-25")


def _ciclos(**meses):
    """_ciclos(dic26=("2026-12-01", "2026-12-31")) → {(2026, 12): {...}}"""
    claves = {"nov26": (2026, 11), "dic26": (2026, 12), "ene27": (2027, 1), "feb27": (2027, 2), "mar27": (2027, 3)}
    return {claves[k]: {"inicio": v[0], "fin": v[1]} for k, v in meses.items()}


# ---------- Reglas puras ----------
def test_antes_del_primer_ciclo_se_mide_con_el_periodo_de_cierre_y_despues_hace_falta_el_ciclo():
    ciclos = _ciclos(dic26=("2026-12-01", "2026-12-31"))
    assert C.ventana(11, 2026, ciclos, CIERRE_NOV) == {"origen": "cierre", "inicio": "2026-10-26", "fin": "2026-11-25"}
    assert C.ventana(12, 2026, ciclos, None) == {"origen": "ciclo", "inicio": "2026-12-01", "fin": "2026-12-31"}
    assert C.ventana(1, 2027, ciclos, ("2026-12-26", "2027-01-25"))["origen"] == "sin_ciclo"
    # Sin ningún ciclo, todo sigue como antes
    assert C.ventana(1, 2027, {}, ("2026-12-26", "2027-01-25"))["origen"] == "cierre"


def test_el_estado_sale_de_las_fechas_y_se_cierra_solo_al_terminar_el_ultimo_dia():
    c = {"inicio": "2026-12-01", "fin": "2026-12-31"}
    assert C.estado(c, "2026-11-30") == "por_empezar"
    assert C.estado(c, "2026-12-01") == C.estado(c, "2026-12-31") == "abierto"
    assert C.estado(c, "2027-01-01") == "cerrado"
    assert C.ciclo_de_hoy(_ciclos(dic26=("2026-12-01", "2026-12-31")), HOY) == (12, 2026)
    assert C.ciclo_de_hoy(_ciclos(ene27=("2027-01-01", "2027-01-31")), HOY) is None


def test_diciembre_del_1_al_31_se_puede_programar_aunque_ya_haya_empezado():
    # Noviembre sigue con su período de cierre (26-10 al 25-11): del 26 al 30 de noviembre no cuentan en ningún mes
    assert C.validar(12, 2026, "2026-12-01", "2026-12-31", {}, HOY, CIERRE_NOV) is None


def test_un_dia_no_puede_contar_en_dos_meses():
    ciclos = _ciclos(dic26=("2026-12-01", "2026-12-31"))
    assert "Se cruza con el ciclo de Diciembre 2026" in C.validar(1, 2027, "2026-12-26", "2027-01-25", ciclos, HOY)
    # El primer ciclo tampoco puede pisar el período de cierre del mes anterior, que se sigue usando
    assert "Se cruza con Noviembre 2026" in C.validar(12, 2026, "2026-11-20", "2026-12-31", {}, HOY, CIERRE_NOV)


def test_los_ciclos_van_en_el_orden_de_sus_meses_y_cada_uno_incluye_un_dia_de_su_mes():
    # Resguardo: aunque una fila guardada quedara fuera de orden, otro mes no se programa antes que ella
    ciclos = _ciclos(feb27=("2027-03-10", "2027-03-20"))
    assert "tiene que ir después del de Febrero 2027" in C.validar(3, 2027, "2027-03-01", "2027-03-05", ciclos, HOY)
    assert "tiene que incluir algún día de marzo" in C.validar(3, 2027, "2027-01-01", "2027-01-31", {}, HOY)
    assert "tiene que incluir algún día de enero" in C.validar(1, 2027, "2027-02-01", "2027-02-10", {}, HOY)
    assert "no puede ir después del último" in C.validar(1, 2027, "2027-01-31", "2027-01-01", {}, HOY)
    assert C.validar(1, 2027, "", "2027-01-31", {}, HOY) == "Elija el primer y el último día del ciclo."


def test_un_ciclo_que_termino_no_se_cambia_y_uno_que_empezo_solo_mueve_su_ultimo_dia():
    ciclos = _ciclos(dic26=("2026-12-01", "2026-12-31"))
    assert "ya se cerró" in C.validar(12, 2026, "2026-12-01", "2027-01-05", ciclos, "2027-01-02")
    assert "su primer día no se puede cambiar" in C.validar(12, 2026, "2026-12-02", "2026-12-31", ciclos, HOY)
    assert "no puede ser antes de hoy" in C.validar(12, 2026, "2026-12-01", "2026-12-03", ciclos, HOY)
    assert C.validar(12, 2026, "2026-12-01", "2026-12-04", ciclos, HOY) is None
    assert C.validar(12, 2026, "2026-12-01", "2027-01-03", ciclos, HOY) is None


def test_un_ciclo_nuevo_tiene_que_terminar_hoy_o_despues():
    assert "Ese tramo ya pasó" in C.validar(11, 2026, "2026-11-01", "2026-11-30", {}, HOY)


def test_solo_se_quita_un_ciclo_que_todavia_no_empieza():
    ciclos = _ciclos(dic26=("2026-12-01", "2026-12-31"), ene27=("2027-01-01", "2027-01-31"))
    assert "no se puede quitar" in C.validar_quitar(12, 2026, ciclos, HOY)
    assert C.validar_quitar(1, 2027, ciclos, HOY) is None
    assert "no tiene ciclo programado" in C.validar_quitar(2, 2027, ciclos, HOY)


def test_programar_varios_meses_del_1_al_ultimo_o_de_un_dia_a_otro():
    assert C.tramo_del_lote(2, 2027, "mes", None, None) == ("2027-02-01", "2027-02-28")
    assert C.tramo_del_lote(2, 2028, "mes", None, None) == ("2028-02-01", "2028-02-29")
    # Del 26 al 25: empieza en el mes anterior
    assert C.tramo_del_lote(1, 2027, "tramo", 26, 25) == ("2026-12-26", "2027-01-25")
    # Un día que el mes no tiene se corre a su último día
    assert C.tramo_del_lote(3, 2027, "tramo", 30, 29) == ("2027-02-28", "2027-03-29")
    assert C.tramo_del_lote(2, 2027, "tramo", 1, 30) == ("2027-02-01", "2027-02-28")
    with pytest.raises(ValueError):
        C.tramo_del_lote(2, 2027, "tramo", None, 25)
    assert C.meses_entre((11, 2026), (2, 2027)) == [(11, 2026), (12, 2026), (1, 2027), (2, 2027)]


# ---------- Servicio (sin base de datos) ----------
class _Repo:
    def __init__(self, ciclos=(), asignaciones=(), asignacion=None, cerrado=False, previo_con_asignaciones=False,
                 dias_entrega=(), reglas=None, areas=((1, "Producción"), (2, "Plásticos"))):
        self.filas = [{"periodo_mes": m, "periodo_anio": a, "fecha_inicio": i, "fecha_fin": f} for (a, m), (i, f) in dict(ciclos).items()]
        self.asignaciones, self.asignacion = list(asignaciones), asignacion
        self.cerrado, self.previo = cerrado, previo_con_asignaciones
        self.guardados, self.quitados, self.entregas = [], [], []
        # Entregas por área (parte 2): días [(mes, anio, area_id, fecha)] y reglas guardadas
        self.areas = [{"id": i, "nombre": n} for i, n in areas]
        self.dias = [{"periodo_mes": m, "periodo_anio": a, "area_id": ar, "fecha": f} for m, a, ar, f in dias_entrega]
        self.reglas = dict(reglas or {"horas": None, "sin_retirar": None, "desde": None})
        self.reemplazos = []

    async def get_dias_entrega(self, mes=None, anio=None):
        nombres = {a["id"]: a["nombre"] for a in self.areas}
        return [dict(d, area=nombres.get(d["area_id"], "")) for d in self.dias
                if mes is None or (d["periodo_mes"], d["periodo_anio"]) == (mes, anio)]

    async def reemplazar_dias_entrega(self, mes, anio, dias, usuario_id):
        self.reemplazos.append((mes, anio, list(dias)))
        self.dias = [d for d in self.dias if (d["periodo_mes"], d["periodo_anio"]) != (mes, anio)]
        self.dias += [{"periodo_mes": mes, "periodo_anio": anio, "area_id": a, "fecha": f} for a, f in dias]

    async def get_reglas_entrega(self):
        return dict(self.reglas)

    async def guardar_reglas_entrega(self, horas, sin_retirar, desde):
        self.reglas = {"horas": str(horas), "sin_retirar": sin_retirar, "desde": desde}

    async def get_areas(self):
        return list(self.areas)

    async def get_areas_entrega(self):
        return [dict(a, personas=1) for a in self.areas]

    async def get_ciclos(self):
        return self.filas

    async def guardar_ciclo(self, mes, anio, ini, fin, usuario_id):
        self.guardados.append((mes, anio, ini, fin))

    async def quitar_ciclo(self, mes, anio):
        self.quitados.append((mes, anio))

    async def get_feriados_entre(self, desde, hasta):
        return [{"fecha": "2026-12-25", "nombre": "Navidad"}]

    async def is_period_closed(self, mes, anio):
        return self.cerrado

    async def has_assignments_in_period(self, mes, anio):
        return self.previo

    async def get_raw_asignaciones_periodo(self, mes, anio, areas=None):
        return self.asignaciones

    async def get_all_productos(self, incluir_inactivos=False):
        return [{"codigo": 10, "descripcion": "Producto A", "unidad": "UN", "tipo": "T", "marca": "M"}]

    async def get_asignacion_empleado(self, empleado_id, mes, anio):
        return self.asignacion

    async def update_delivery_status(self, **k):
        self.entregas.append(k)
        return True


def _servicio(repo, evaluacion=(), hoy=HOY):
    s = Productos4Service.__new__(Productos4Service)
    s.repo = repo
    s._hoy = lambda: hoy[:10]
    s._ahora = lambda: hoy if len(hoy) > 10 else hoy + " 12:00:00"
    s.evaluadas = []

    async def fechas(mes, anio):
        m_ant, a_ant = C.mes_anterior(mes, anio)
        return f"{a_ant}-{m_ant:02d}-26", f"{anio}-{mes:02d}-25"

    async def evaluar(mes, anio, areas=None, empleado_id=None):
        s.evaluadas.append(empleado_id)
        filas = [dict(e) for e in evaluacion]
        return [e for e in filas if e["empleado_id"] == empleado_id] if empleado_id else filas

    s.get_fechas_periodo_rrhh = fechas
    s.evaluar_beneficio_empleados = evaluar
    return s


DIC = {(2026, 12): ("2026-12-01", "2026-12-31")}


def test_el_mes_con_ciclo_se_abre_y_se_cierra_solo_por_sus_fechas():
    st = lambda hoy: asyncio.run(_servicio(_Repo(DIC), hoy=hoy).get_period_status(12, 2026))
    assert st("2026-11-30")["status"] == "not_started"
    abierto = st(HOY)
    assert abierto["status"] == "open" and abierto["cierre_automatico"] and abierto["fecha_fin"] == "2026-12-31"
    assert "31-12-2026" in abierto["mensaje"]
    assert st("2027-01-01")["status"] == "closed"
    # Un mes después del primer ciclo y sin el suyo no se puede pedir
    assert asyncio.run(_servicio(_Repo(DIC)).get_period_status(1, 2027))["status"] == "sin_ciclo"


def test_noviembre_sigue_como_antes_con_su_periodo_de_cierre_y_su_cierre_a_mano():
    s = _servicio(_Repo(DIC))
    nov = asyncio.run(s.get_period_status(11, 2026))
    assert nov["origen"] == "cierre" and not nov["cierre_automatico"] and nov["status"] == "open"
    assert (nov["fecha_inicio"], nov["fecha_fin"]) == ("2026-10-26", "2026-11-25")
    assert asyncio.run(_servicio(_Repo(DIC, cerrado=True)).get_period_status(11, 2026))["status"] == "closed"
    # A diciembre, con su ciclo, no se lo cierra ni se lo reabre a mano
    ok, msg = asyncio.run(s.cerrar_periodo(12, 2026, 1))
    assert not ok and "se cierra sola" in msg
    assert not asyncio.run(s.reabrir_periodo(12, 2026))[0]


def test_programar_y_quitar_un_ciclo_desde_el_servicio():
    repo = _Repo()
    ok, msg = asyncio.run(_servicio(repo).guardar_ciclo(12, 2026, "2026-12-01", "2026-12-31", 9))
    assert ok and repo.guardados == [(12, 2026, "2026-12-01", "2026-12-31")] and "01-12-2026" in msg
    repo = _Repo(DIC)
    assert not asyncio.run(_servicio(repo).quitar_ciclo(12, 2026))[0] and repo.quitados == []


def test_varios_meses_primero_se_ven_y_se_guardan_solo_al_confirmar():
    repo = _Repo(DIC)
    s = _servicio(repo)
    ensayo = asyncio.run(s.ciclos_en_lote((12, 2026), (3, 2027), "mes", None, None, 9, True))
    assert [n["nombre"] for n in ensayo["nuevos"]] == ["Enero 2027", "Febrero 2027", "Marzo 2027"]
    assert [o["nombre"] for o in ensayo["omitidos"]] == ["Diciembre 2026"] and repo.guardados == []
    asyncio.run(s.ciclos_en_lote((12, 2026), (3, 2027), "mes", None, None, 9, False))
    assert [g[:2] for g in repo.guardados] == [(1, 2027), (2, 2027), (3, 2027)]
    # Del 26 al 25 enero pisaría diciembre: no se programa y se dice por qué
    res = asyncio.run(_servicio(_Repo(DIC)).ciclos_en_lote((1, 2027), (2, 2027), "tramo", 26, 25, 9, True))
    assert [n["nombre"] for n in res["nuevos"]] == ["Febrero 2027"]
    assert "Se cruza con el ciclo de Diciembre 2026" in res["omitidos"][0]["motivo"]


def test_el_calendario_dice_que_se_puede_cambiar_de_cada_mes():
    d = asyncio.run(_servicio(_Repo(DIC)).calendario(2026))
    meses = {(m["anio"], m["mes"]): m for m in d["meses"]}
    assert len(d["meses"]) == 14 and d["hay_ciclos"] and d["feriados"]
    dic = meses[(2026, 12)]
    assert dic["estado"] == "abierto" and not dic["cambia_inicio"] and dic["cambia_fin"] and not dic["se_quita"]
    assert meses[(2026, 11)]["estado"] == "cierre" and meses[(2027, 1)]["estado"] == "sin_ciclo"


# ---------- Bloqueo después de pedir ----------
def _asig(empleado_id, entregado=0):
    return {"empleado_id": empleado_id, "empleado_nombre": f"PERSONA {empleado_id}", "area_nombre": "AREA X",
            "producto1_codigo": 10, "producto2_codigo": None, "producto3_codigo": None, "producto4_codigo": None,
            "entregado": entregado}


EVALUACION = [{"empleado_id": 1, "califica": True, "motivo": ""},
              {"empleado_id": 2, "califica": False, "motivo": "Falta el 2026-12-03"},
              {"empleado_id": 3, "califica": False, "motivo": "Falta el 2026-12-02"}]


def test_quien_pidio_y_despues_falto_no_se_cuenta_para_preparar():
    # 1 califica; 2 faltó y no se le ha entregado (bloqueado); 3 faltó pero ya se le entregó (queda como está);
    # 4 no está en la planilla de activos (se dio de baja): su elección se mantiene, como antes
    repo = _Repo(DIC, asignaciones=[_asig(1), _asig(2), _asig(3, entregado=1), _asig(4)])
    r = asyncio.run(_servicio(repo, EVALUACION).get_consolidado_periodo(12, 2026))
    assert r["bloqueados"] == 1 and r["resumen"][0]["cantidad_total"] == 3
    det = {d["empleado_id"]: d for d in r["detalles"]}
    assert det[2]["bloqueado"] and det[2]["motivo_bloqueo"] == "Falta el 2026-12-03"
    assert not any(det[i]["bloqueado"] for i in (1, 3, 4))
    assert det[2]["productos"][0]["codigo"] == 10          # su elección se sigue viendo


def test_si_todo_esta_entregado_no_se_vuelve_a_evaluar():
    s = _servicio(_Repo(DIC, asignaciones=[_asig(1, entregado=1)]), EVALUACION)
    asyncio.run(s.get_consolidado_periodo(12, 2026))
    assert s.evaluadas == []


def test_a_quien_esta_bloqueado_no_se_le_entrega_y_revertir_no_pide_calificar():
    repo = _Repo(DIC, asignacion={"entregado": 0})
    ok, msg = asyncio.run(_servicio(repo, EVALUACION).marcar_entrega_producto(2, 12, 2026, True, 9))
    assert not ok and "no califica" in msg and repo.entregas == []
    assert asyncio.run(_servicio(repo, EVALUACION).marcar_entrega_producto(1, 12, 2026, True, 9))[0]
    repo = _Repo(DIC, asignacion={"entregado": 1})
    s = _servicio(repo, EVALUACION)
    assert asyncio.run(s.marcar_entrega_producto(2, 12, 2026, False, 9))[0] and s.evaluadas == []
    # Quien se dio de baja (no está en la planilla de activos) se entrega como antes
    assert asyncio.run(_servicio(_Repo(DIC, asignacion={"entregado": 0}), EVALUACION).marcar_entrega_producto(4, 12, 2026, True, 9))[0]


def test_no_se_guarda_la_eleccion_de_quien_hoy_no_califica():
    s = _servicio(_Repo(DIC), EVALUACION)
    ok, msg = asyncio.run(s.guardar_seleccion_productos(2, 12, 2026, [10], "", 9))
    assert not ok and msg.startswith("No califica para 4 Productos este mes.") and "2026-12-03" in msg
    ok, msg = asyncio.run(s.guardar_seleccion_productos(4, 12, 2026, [10], "", 9))
    assert not ok and msg == "La persona no está en la planilla de este mes."
    # Con el ciclo cerrado ni siquiera se evalúa
    s = _servicio(_Repo(DIC), EVALUACION, hoy="2027-01-01")
    ok, msg = asyncio.run(s.guardar_seleccion_productos(1, 12, 2026, [10], "", 9))
    assert not ok and "se cerró sola" in msg and s.evaluadas == []


# ---------- Permisos y enganche con la aplicación ----------
def _permisos_de_las_rutas():
    arbol = ast.parse((RAIZ / "backend" / "routers" / "productos_4.py").read_text(encoding="utf-8"))
    out = {}
    for n in arbol.body:
        if isinstance(n, ast.AsyncFunctionDef) and n.decorator_list and isinstance(n.decorator_list[0], ast.Call):
            out[n.name] = ast.unparse(n.args)
    return out


def test_programar_pide_el_permiso_calendario_y_mirar_basta_con_entrar_a_la_pantalla():
    rutas = _permisos_de_las_rutas()
    for nombre in ("put_ciclo", "delete_ciclo", "post_ciclos_lote"):
        assert "RequirePermission('productos_4.calendario')" in rutas[nombre], nombre
    for nombre in ("get_calendario", "get_mes_actual"):
        assert "RequireAnyPermission(PERMISOS_DE_LA_PANTALLA)" in rutas[nombre], nombre
    fuente = (RAIZ / "backend" / "routers" / "productos_4.py").read_text(encoding="utf-8")
    assert '"productos_4.calendario"]' in fuente.split("PERMISOS_DE_LA_PANTALLA =")[1].splitlines()[0]
    assert 'datos["puede_programar"] = current_user.check_permission("productos_4.calendario")' in fuente


def test_la_pestana_esta_enganchada_en_la_aplicacion():
    seg = (RAIZ / "backend" / "repositories" / "seguridad.py").read_text(encoding="utf-8")
    assert re.search(r"\('productos_4\.calendario',\s*'4 Productos',", seg)
    ui = (RAIZ / "frontend" / "js" / "seguridad_ui.js").read_text(encoding="utf-8")
    assert ui.count("'productos_4.calendario':") == 2
    html = (RAIZ / "frontend" / "index.html").read_text(encoding="utf-8")
    assert "|| productos_4.calendario\"" in html and 'id="tab-p4-calendario"' in html
    assert 'id="view-p4-calendario"' in html and 'id="p4-calendario"' in html and 'id="p4-filtros"' in html
    assert "/static/js/productos_4_calendario.js" in html
    assert '"css/productos-4.css"' in (RAIZ / "backend" / "services" / "static_files.py").read_text(encoding="utf-8")
    js = (RAIZ / "frontend" / "js" / "productos_4.js").read_text(encoding="utf-8")
    assert "/api/productos-4/mes-actual" in js and "window.P4Calendario.cargar()" in js
    cal = (RAIZ / "frontend" / "js" / "productos_4_calendario.js").read_text(encoding="utf-8")
    assert "window.P4Calendario = { cargar: cargar }" in cal and "window.Ayuda.esc" in cal
    for ruta in ("/api/productos-4/calendario?anio=", "/api/productos-4/ciclos/", "/api/productos-4/ciclos/lote"):
        assert ruta in cal, ruta


def test_la_tabla_de_ciclos_se_crea_sola_y_un_mes_tiene_un_solo_ciclo():
    repo = (RAIZ / "backend" / "repositories" / "productos_4.py").read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS productos_4_ciclos" in repo
    assert re.search(r"UNIQUE\s*\(\s*periodo_mes\s*,\s*periodo_anio\s*\)", repo)


@pytest.mark.parametrize("archivo", ["productos_4_calendario.js", "productos_4.js"])
def test_el_minificador_del_servidor_no_cambia_los_textos(archivo):
    # rjsmin rompe una plantilla `…` escrita dentro del ${…} de otra; la pestaña nueva se arma con cadenas
    rjsmin = pytest.importorskip("rjsmin")
    js = (RAIZ / "frontend" / "js" / archivo).read_text(encoding="utf-8")
    plantillas = lambda s: re.findall(r"`[^`]*`", s)
    m = rjsmin.jsmin(js)
    assert plantillas(m) == plantillas(js)
    for frase in ("Ciclos de evaluación ", "Programar varios meses", "Pidió, pero hoy no califica",
                  "Abierto · se cierra solo el ", "Un día no puede contar en dos meses."):
        if frase in js:
            assert frase in m, frase


def test_la_pestana_nueva_no_usa_plantillas_y_queda_bien_escrita_despues_de_minificar(tmp_path):
    js = (RAIZ / "frontend" / "js" / "productos_4_calendario.js").read_text(encoding="utf-8")
    assert "`" not in js
    rjsmin = pytest.importorskip("rjsmin")
    node = shutil.which("node")
    if not node:
        pytest.skip("sin node para revisar la sintaxis")
    archivo = tmp_path / "min.js"
    archivo.write_text(rjsmin.jsmin(js), encoding="utf-8")
    r = subprocess.run([node, "--check", str(archivo)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_ni_la_pestana_ni_las_reglas_tienen_fechas_ni_dias_escritos():
    # El 1, el 31, el 26 o el 25 salen de lo que programa la persona; nada queda fijo en el código
    cal = (RAIZ / "frontend" / "js" / "productos_4_calendario.js").read_text(encoding="utf-8")
    assert not re.search(r"20\d\d-\d\d-\d\d", cal)
    reglas = (RAIZ / "backend" / "services" / "productos_4_ciclos.py").read_text(encoding="utf-8")
    assert not re.search(r"['\"]20\d\d-\d\d-\d\d['\"]", reglas)
