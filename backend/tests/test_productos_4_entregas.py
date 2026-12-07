"""Pruebas de las entregas por área de 4 Productos (parte 2, pedido de la persona dueña del 04-12-2026).

- Cada mes con ciclo tiene días de entrega por área (lo de Diciembre se entrega en Enero).
- Las reglas de entrega se configuran en la pantalla y valen para todos los meses: horas después del último día
  programado, qué pasa con quien no retiró y desde cuándo se entrega. Nada fijo en el código.
- Sin reglas o sin días de entrega, se entrega como antes: cualquier día y sin cierre.
"""
import ast
import asyncio
import re
from pathlib import Path

from backend.services import productos_4_entregas as E
from backend.tests.test_productos_4_ciclos import EVALUACION, _permisos_de_las_rutas, _Repo, _servicio

RAIZ = Path(__file__).resolve().parents[2]

# Diciembre 2026 se evalúa del 1 al 31 (jueves); el 1 de enero de 2027 es viernes
DIC = {"inicio": "2026-12-01", "fin": "2026-12-31"}
CICLOS = {(2026, 12): ("2026-12-01", "2026-12-31"), (2027, 1): ("2027-01-01", "2027-01-31")}
REGLAS_48 = E.leer_reglas("48", "pierde", "fin_evaluacion")
# Producción (1) el lunes 4 y Plásticos (2) el viernes 8 de enero
DIAS_DIC = [(12, 2026, 1, "2027-01-04"), (12, 2026, 2, "2027-01-08")]


def _reglas(horas="48", sin_retirar="pierde", desde="fin_evaluacion"):
    return {"horas": horas, "sin_retirar": sin_retirar, "desde": desde}


# ---------- Reglas puras ----------

def test_las_reglas_se_leen_de_lo_guardado_y_lo_que_falta_queda_sin_configurar():
    assert REGLAS_48 == {"horas": 48, "sin_retirar": "pierde", "desde": "fin_evaluacion", "completas": True}
    assert E.leer_reglas(48, "despues", "primer_dia")["completas"]
    assert not E.leer_reglas(None, "pierde", "fin_evaluacion")["completas"]
    assert not E.leer_reglas("48", None, "fin_evaluacion")["completas"]
    assert not E.leer_reglas("48", "pierde", "otra_cosa")["completas"]
    assert E.leer_reglas("-3", "pierde", "fin_evaluacion")["horas"] is None
    assert E.leer_reglas("0", "pierde", "fin_evaluacion")["horas"] == 0


def test_validar_reglas_pide_horas_enteras_y_las_dos_elecciones():
    assert E.validar_reglas("48", "pierde", "fin_evaluacion") is None
    assert E.validar_reglas(0, "despues", "primer_dia") is None
    assert "horas" in E.validar_reglas("", "pierde", "fin_evaluacion")
    assert "entero" in E.validar_reglas("48.5", "pierde", "fin_evaluacion")
    assert "negativas" in E.validar_reglas("-1", "pierde", "fin_evaluacion")
    assert "no retiró" in E.validar_reglas("48", "", "fin_evaluacion")
    assert "desde cuándo" in E.validar_reglas("48", "pierde", None)


def test_las_horas_se_cuentan_desde_que_termina_el_ultimo_dia_programado():
    # Último día: viernes 8; con 48 horas se cierra al terminar el domingo 10
    v = E.ventana(DIC, ["2027-01-04", "2027-01-08"], REGLAS_48)
    assert v["programada"] and v["cierra"] == "2027-01-11 00:00:00"
    assert E.texto_cierre(v["cierra"]) == "al terminar el domingo 10-01-2027"
    assert E.estado(v, "2027-01-10 23:59:59") == "abierta"
    assert E.estado(v, "2027-01-11 00:00:00") == "cerrada"
    # Horas que no son días completos: se dice la hora
    v36 = E.ventana(DIC, ["2027-01-08"], E.leer_reglas("36", "pierde", "fin_evaluacion"))
    assert E.texto_cierre(v36["cierra"]) == "el domingo 10-01-2027 a las 12:00"


def test_desde_cuando_se_entrega_sale_de_la_regla():
    v = E.ventana(DIC, ["2027-01-08", "2027-01-04"], REGLAS_48)
    assert v["desde"] == "2027-01-01 00:00:00"  # desde que termina la evaluación
    assert E.estado(v, "2026-12-31 23:59:59") == "por_empezar"
    assert E.estado(v, "2027-01-01 00:00:00") == "abierta"
    # Desde el primer día programado: el más temprano de todas las áreas
    v2 = E.ventana(DIC, ["2027-01-08", "2027-01-04"], E.leer_reglas("48", "pierde", "primer_dia"))
    assert v2["desde"] == "2027-01-04 00:00:00"
    assert E.estado(v2, "2027-01-03 10:00:00") == "por_empezar"


def test_sin_reglas_o_sin_dias_se_entrega_como_antes():
    sin_reglas = E.ventana(DIC, ["2027-01-04"], E.leer_reglas(None, None, None))
    assert not sin_reglas["programada"] and E.estado(sin_reglas, "2030-01-01 00:00:00") == "sin_reglas"
    sin_dias = E.ventana(DIC, [], REGLAS_48)
    assert not sin_dias["programada"] and E.estado(sin_dias, "2030-01-01 00:00:00") == "sin_dias"
    for v in (sin_reglas, sin_dias):
        for entregar in (True, False):
            assert E.motivo_no_marca("Diciembre 2026", v, REGLAS_48, "2030-01-01 00:00:00", entregar) is None
        assert not E.fuera_de_plazo(v, "2030-01-01 10:00:00")
    assert "como antes" in E.mensaje("Diciembre 2026", sin_reglas, "sin_reglas", REGLAS_48)


def test_lo_pierde_bloquea_registrar_y_deshacer_y_despues_deja_entregar_fuera_de_plazo():
    v = E.ventana(DIC, ["2027-01-08"], REGLAS_48)
    cerrado = "2027-01-11 09:00:00"
    for entregar in (True, False):
        m = E.motivo_no_marca("Diciembre 2026", v, REGLAS_48, cerrado, entregar)
        assert m and "lo perdió" in m and "10-01-2027" in m
    despues = E.leer_reglas("48", "despues", "fin_evaluacion")
    for entregar in (True, False):
        assert E.motivo_no_marca("Diciembre 2026", v, despues, cerrado, entregar) is None
    assert "fuera de plazo" in E.mensaje("Diciembre 2026", v, "cerrada", despues)
    assert E.fuera_de_plazo(v, "2027-01-11 09:00:00.123456")
    assert not E.fuera_de_plazo(v, "2027-01-10 18:00:00")
    # En el borde, con la fecha como la guarda la base (hora de Chile, «AAAA-MM-DD HH:MM:SS», a veces con «T»)
    assert not E.fuera_de_plazo(v, "2027-01-10 23:59:59")
    assert E.fuera_de_plazo(v, "2027-01-11 00:00:00")
    assert E.fuera_de_plazo(v, "2027-01-11T00:00:00")
    # Antes de empezar no se registra, pero sí se puede deshacer algo marcado por error
    assert "empieza" in E.motivo_no_marca("Diciembre 2026", v, REGLAS_48, "2026-12-31 10:00:00", True)
    assert E.motivo_no_marca("Diciembre 2026", v, REGLAS_48, "2026-12-31 10:00:00", False) is None


def test_los_dias_de_entrega_van_despues_de_la_evaluacion_y_lo_pasado_no_se_cambia():
    valida = lambda nuevos, actuales=(), ahora="2026-12-04 10:00:00", ciclo=DIC: E.validar_dias(
        12, 2026, ciclo, nuevos, actuales, REGLAS_48, ahora, {1, 2})
    assert valida([(1, "2027-01-04"), (2, "2027-01-08")]) is None
    assert "no tiene ciclo" in valida([(1, "2027-01-04")], ciclo=None)
    assert "31-12-2026" in valida([(1, "2026-12-31")])
    assert "ya no existe" in valida([(9, "2027-01-04")])
    assert "fecha válida" in valida([(1, "no-es-fecha")])
    # El 5 ya pasó: no se agrega ni se quita; lo que queda igual sí se puede guardar
    hoy = "2027-01-06 10:00:00"
    assert "05-01-2027" in valida([(1, "2027-01-05"), (2, "2027-01-08")], [(2, "2027-01-08")], hoy)
    assert "05-01-2027" in valida([(2, "2027-01-08")], [(1, "2027-01-05"), (2, "2027-01-08")], hoy)
    assert valida([(1, "2027-01-05"), (2, "2027-01-08"), (2, "2027-01-07")], [(1, "2027-01-05"), (2, "2027-01-08")], hoy) is None
    # Entrega cerrada: sus días ya no se cambian
    assert "se cerró" in valida([(1, "2027-01-04"), (2, "2027-01-20")], [(1, "2027-01-04")], "2027-01-08 10:00:00")


def test_el_patron_usa_el_primer_dia_de_la_semana_despues_de_la_evaluacion():
    # Diciembre termina el jueves 31: lunes 4, martes 5, viernes 1 (feriado: se marca en el ensayo, no se mueve)
    assert E.fechas_del_patron("2026-12-31", [0, 1, 4]) == ["2027-01-01", "2027-01-04", "2027-01-05"]
    # El mismo día de la semana en que termina: el de la semana siguiente
    assert E.fechas_del_patron("2026-12-31", [3]) == ["2027-01-07"]


# ---------- Servicio (sin base de datos) ----------

def _repo(**k):
    k.setdefault("reglas", _reglas())
    return _Repo(CICLOS, **k)


def test_un_mes_sin_ciclo_se_entrega_como_antes():
    s = _servicio(_Repo({}), hoy="2027-01-05 10:00:00")
    assert asyncio.run(s.entrega_del_mes(11, 2026)) is None


def test_el_estado_del_mes_trae_su_entrega_y_el_mes_que_se_entrega_hoy():
    s = _servicio(_repo(dias_entrega=DIAS_DIC), hoy="2027-01-05 10:00:00")
    st = asyncio.run(s.get_period_status(1, 2027))
    assert st["entrega_de_hoy"] == {"mes": 12, "anio": 2026, "nombre": "Diciembre 2026", "estado": "abierta"}
    assert st["entrega"]["estado"] == "sin_dias"  # Enero todavía no tiene días de entrega
    dic = asyncio.run(s.get_period_status(12, 2026))["entrega"]
    assert dic["estado"] == "abierta" and dic["cierra"] == "2027-01-11 00:00:00" and dic["hoy"] == "2027-01-05"
    assert [d["area"] for d in dic["dias"]] == ["Producción", "Plásticos"]
    # Antes de que termine algún ciclo, no hay mes que se esté entregando
    assert asyncio.run(_servicio(_repo(), hoy="2026-12-04").get_period_status(12, 2026))["entrega_de_hoy"] is None


def test_si_la_entrega_se_cerro_y_lo_pierde_no_se_avisa_que_hoy_se_entrega_ese_mes():
    hoy = "2027-01-20 10:00:00"  # Diciembre se cerró el 11-01; Enero todavía se evalúa
    pierde = _servicio(_repo(dias_entrega=DIAS_DIC), hoy=hoy)
    assert asyncio.run(pierde.get_period_status(1, 2027))["entrega_de_hoy"] is None
    despues = _servicio(_repo(dias_entrega=DIAS_DIC, reglas=_reglas(sin_retirar="despues")), hoy=hoy)
    assert asyncio.run(despues.get_period_status(1, 2027))["entrega_de_hoy"]["estado"] == "cerrada"


def test_registrar_una_entrega_respeta_la_regla_de_cierre():
    def marcar(reglas, ahora, entregar=True, entregado=0):
        repo = _repo(dias_entrega=DIAS_DIC, reglas=reglas, asignacion={"entregado": entregado})
        r = asyncio.run(_servicio(repo, EVALUACION, hoy=ahora).marcar_entrega_producto(1, 12, 2026, entregar, 9))
        return r, repo.entregas
    # Antes de empezar
    (ok, msg), hechas = marcar(_reglas(desde="primer_dia"), "2027-01-02 10:00:00")
    assert not ok and "empieza" in msg and hechas == []
    # Abierta
    assert marcar(_reglas(), "2027-01-05 10:00:00")[0][0]
    # Cerrada y lo pierde: ni registrar ni deshacer
    (ok, msg), hechas = marcar(_reglas(), "2027-01-11 08:00:00")
    assert not ok and "lo perdió" in msg and hechas == []
    (ok, msg), hechas = marcar(_reglas(), "2027-01-11 08:00:00", entregar=False, entregado=1)
    assert not ok and "deshacer" in msg and hechas == []
    # Cerrada y se puede entregar después
    assert marcar(_reglas(sin_retirar="despues"), "2027-01-20 08:00:00")[0][0]
    # Sin reglas: como antes, cualquier día
    assert marcar({"horas": None, "sin_retirar": None, "desde": None}, "2027-03-01 08:00:00")[0][0]


def test_lo_entregado_despues_del_cierre_queda_como_fuera_de_plazo():
    asig = [{"empleado_id": 1, "empleado_nombre": "A", "producto1_codigo": 10, "entregado": 1, "area_id_actual": 1,
             "fecha_entrega": "2027-01-12 09:30:00.5"},
            {"empleado_id": 3, "empleado_nombre": "B", "producto1_codigo": 10, "entregado": 1, "area_id_actual": 2,
             "fecha_entrega": "2027-01-08 09:30:00"}]
    repo = _repo(dias_entrega=DIAS_DIC, reglas=_reglas(sin_retirar="despues"), asignaciones=asig)
    det = asyncio.run(_servicio(repo, EVALUACION, hoy="2027-01-15 10:00:00").get_consolidado_periodo(12, 2026))["detalles"]
    assert [(d["empleado_id"], d["fuera_de_plazo"], d["area_id"]) for d in det] == [(1, True, 1), (3, False, 2)]


def test_guardar_los_dias_de_un_mes():
    repo = _repo()
    s = _servicio(repo, hoy="2026-12-04 10:00:00")
    ok, msg = asyncio.run(s.guardar_dias_entrega(12, 2026, [{"area_id": 1, "fecha": "2027-01-04"}, {"area_id": "2", "fecha": "2027-01-08"}], 9))
    assert ok and "2 días para 2 áreas" in msg
    assert repo.reemplazos == [(12, 2026, [(1, "2027-01-04"), (2, "2027-01-08")])]
    ok, msg = asyncio.run(s.guardar_dias_entrega(12, 2026, [{"area_id": 1, "fecha": "2026-12-31"}], 9))
    assert not ok and "después del último día de su evaluación" in msg
    ok, msg = asyncio.run(s.guardar_dias_entrega(12, 2026, [], 9))
    assert ok and "como antes" in msg and repo.dias == []


def test_el_ciclo_no_se_cruza_con_sus_dias_de_entrega_ni_se_quita_con_dias():
    repo = _Repo({(2027, 1): ("2027-01-01", "2027-01-31")}, dias_entrega=[(1, 2027, 1, "2027-02-03")], reglas=_reglas())
    s = _servicio(repo, hoy="2026-12-04 10:00:00")
    ok, msg = asyncio.run(s.guardar_ciclo(1, 2027, "2027-01-01", "2027-02-05", 9))
    assert not ok and "03-02-2027" in msg and repo.guardados == []
    ok, msg = asyncio.run(s.quitar_ciclo(1, 2027))
    assert not ok and "días de entrega" in msg and repo.quitados == []


def test_las_reglas_se_guardan_desde_la_pantalla():
    repo = _repo(reglas={"horas": None, "sin_retirar": None, "desde": None})
    s = _servicio(repo)
    ok, msg = asyncio.run(s.guardar_reglas_entrega("48.5", "pierde", "fin_evaluacion"))
    assert not ok and repo.reglas["horas"] is None
    ok, msg = asyncio.run(s.guardar_reglas_entrega("48", "despues", "primer_dia"))
    assert ok and "48 horas" in msg and repo.reglas == {"horas": "48", "sin_retirar": "despues", "desde": "primer_dia"}


def test_varios_meses_con_el_mismo_dia_de_la_semana_por_area():
    class ConFeriado(_Repo):
        async def get_feriados_entre(self, desde, hasta):
            return [{"fecha": "2027-01-01", "nombre": "Año Nuevo"}]
    repo = ConFeriado({**CICLOS, (2027, 2): ("2027-02-01", "2027-02-28")}, reglas=_reglas(),
                      dias_entrega=[(2, 2027, 1, "2027-03-02")])
    s = _servicio(repo, hoy="2026-12-04 10:00:00")
    patron = [{"area_id": 1, "dias_semana": [0]}, {"area_id": 2, "dias_semana": [4]}]
    r = asyncio.run(s.entregas_en_lote((11, 2026), (2, 2027), patron, 9, True))
    assert [(n["mes"], n["anio"]) for n in r["nuevos"]] == [(12, 2026), (1, 2027)]
    dic = {(d["area_id"], d["fecha"]): d["feriado"] for d in r["nuevos"][0]["dias"]}
    assert dic == {(2, "2027-01-01"): "Año Nuevo", (1, "2027-01-04"): None}
    ene = [(d["area_id"], d["fecha"]) for d in r["nuevos"][1]["dias"]]
    assert ene == [(1, "2027-02-01"), (2, "2027-02-05")]
    motivos = {(o["mes"], o["anio"]): o["motivo"] for o in r["omitidos"]}
    assert "ciclo" in motivos[(11, 2026)] and "Ya tiene" in motivos[(2, 2027)]
    assert repo.reemplazos == [] and not r["guardado"]
    r = asyncio.run(s.entregas_en_lote((11, 2026), (2, 2027), patron, 9, False))
    assert r["guardado"] and [(m, a) for m, a, _ in repo.reemplazos] == [(12, 2026), (1, 2027)]


def test_el_calendario_trae_reglas_areas_y_entrega_de_cada_mes_con_ciclo():
    s = _servicio(_repo(dias_entrega=DIAS_DIC), hoy="2026-12-04 10:00:00")
    d = asyncio.run(s.calendario(2026))
    assert d["reglas_entrega"]["completas"] and d["reglas_entrega"]["opciones_sin_retirar"] == E.SIN_RETIRAR
    assert [a["nombre"] for a in d["areas_entrega"]] == ["Producción", "Plásticos"]
    dic = [m for m in d["meses"] if (m["mes"], m["anio"]) == (12, 2026)][0]
    assert dic["entrega"]["estado"] == "por_empezar" and len(dic["entrega"]["dias"]) == 2
    assert not dic["se_quita"]  # tiene días de entrega
    assert all("entrega" not in m for m in d["meses"] if m["origen"] != "ciclo")


# ---------- Rutas, permisos y pantalla ----------

def test_programar_entregas_pide_su_propio_permiso():
    rutas = _permisos_de_las_rutas()
    for nombre in ("put_reglas_entrega", "put_dias_entrega", "post_dias_entrega_lote"):
        assert "RequirePermission('productos_4.entregas')" in rutas[nombre], nombre
    fuente = (RAIZ / "backend" / "routers" / "productos_4.py").read_text(encoding="utf-8")
    assert '"productos_4.entregas"' in fuente.split("PERMISOS_DE_LA_PANTALLA =")[1].splitlines()[0]
    assert 'datos["puede_programar_entregas"] = current_user.check_permission("productos_4.entregas")' in fuente
    seg = (RAIZ / "backend" / "repositories" / "seguridad.py").read_text(encoding="utf-8")
    assert re.search(r"\('productos_4\.entregas',\s*'4 Productos',", seg)
    ui = (RAIZ / "frontend" / "js" / "seguridad_ui.js").read_text(encoding="utf-8")
    assert ui.count("'productos_4.entregas':") == 2 and "REGLAS_ENTREGA_PRODUCTOS_4:" in ui
    html = (RAIZ / "frontend" / "index.html").read_text(encoding="utf-8")
    assert "|| productos_4.entregas ||" in html


def test_la_tabla_de_dias_se_crea_sola_y_un_area_no_repite_un_dia():
    repo = (RAIZ / "backend" / "repositories" / "productos_4.py").read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS productos_4_entregas_dias" in repo
    assert re.search(r"UNIQUE\s*\(\s*periodo_mes\s*,\s*periodo_anio\s*,\s*area_id\s*,\s*fecha\s*\)", repo)


def test_la_pantalla_usa_las_rutas_nuevas_y_no_trae_reglas_escritas():
    cal = (RAIZ / "frontend" / "js" / "productos_4_calendario.js").read_text(encoding="utf-8")
    assert "`" not in cal
    for ruta in ("/api/productos-4/entregas/reglas", "/api/productos-4/entregas/dias/", "/api/productos-4/entregas/dias/lote"):
        assert ruta in cal, ruta
    # Las opciones y los nombres de los días vienen del servidor
    for texto in (*E.SIN_RETIRAR.values(), *E.DESDE.values(), "miércoles"):
        assert texto not in cal, texto
    js = (RAIZ / "frontend" / "js" / "productos_4.js").read_text(encoding="utf-8")
    assert "htmlAvisoEntrega()" in js and "fuera_de_plazo" in js and "entrega_de_hoy" in js


def test_las_horas_no_quedan_escritas_en_el_codigo():
    for archivo in ("services/productos_4_entregas.py", "services/productos_4_service.py", "routers/productos_4.py"):
        arbol = ast.parse((RAIZ / "backend" / archivo).read_text(encoding="utf-8"))
        numeros = {n.value for n in ast.walk(arbol) if isinstance(n, ast.Constant) and isinstance(n.value, int)}
        assert 48 not in numeros, archivo
