"""Pruebas de las entregas por área de 4 Productos (parte 2, pedido de la persona dueña del 04-12-2026; rehecha el
07-12-2026 como el asistente «Programar mes»).

- Cada mes con ciclo tiene un rango de entrega por área (lo de Diciembre se entrega en Enero). El primer día del rango
  es el día oficial del área.
- La entrega empieza el primer día de cualquier área y se cierra al terminar el último día de cualquier área: ya no
  hay horas extra después del último día.
- Qué pasa con quien no retiró se elige en el asistente y vale para todos los meses. Nada fijo en el código.
- Sin esa regla o sin días de entrega, se entrega como antes: cualquier día y sin cierre.
"""
import ast
import asyncio
import re
from pathlib import Path

import pytest

from backend.services import productos_4_entregas as E
from backend.tests.test_productos_4_ciclos import EVALUACION, _permisos_de_las_rutas, _Repo, _servicio

RAIZ = Path(__file__).resolve().parents[2]

# Diciembre 2026 se evalúa del 1 al 31 (jueves); el 1 de enero de 2027 es viernes
DIC = {"inicio": "2026-12-01", "fin": "2026-12-31"}
CICLOS = {(2026, 12): ("2026-12-01", "2026-12-31"), (2027, 1): ("2027-01-01", "2027-01-31")}
PIERDE = E.leer_reglas("pierde")
DESPUES = E.leer_reglas("despues")
# Producción (1) del lunes 4 al martes 5 y Plásticos (2) del jueves 7 al viernes 8 de enero
DIAS_DIC = [(12, 2026, 1, "2027-01-04"), (12, 2026, 1, "2027-01-05"),
            (12, 2026, 2, "2027-01-07"), (12, 2026, 2, "2027-01-08")]
FECHAS_DIC = [f for *_, f in DIAS_DIC]


def _reglas(sin_retirar="pierde"):
    return {"sin_retirar": sin_retirar}


# ---------- Reglas puras ----------

def test_la_regla_se_lee_de_lo_guardado_y_si_falta_queda_sin_configurar():
    assert PIERDE == {"sin_retirar": "pierde", "completas": True}
    assert DESPUES["completas"]
    assert not E.leer_reglas(None)["completas"]
    assert not E.leer_reglas("otra_cosa")["completas"] and E.leer_reglas("otra_cosa")["sin_retirar"] is None


def test_validar_la_regla_pide_elegir_que_pasa_con_quien_no_retiro():
    assert E.validar_reglas("pierde") is None and E.validar_reglas("despues") is None
    for malo in (None, "", "48", "otra"):
        assert "no retiró" in E.validar_reglas(malo)
    # Ya no hay horas ni «desde cuándo»: el rango de cada área lo dice todo
    assert not hasattr(E, "DESDE") and not hasattr(E, "CLAVE_HORAS") and not hasattr(E, "CLAVE_DESDE")


def test_la_entrega_va_del_primer_dia_de_cualquier_area_al_fin_del_ultimo():
    v = E.ventana(["2027-01-08", "2027-01-04", "2027-01-07", "2027-01-05"], PIERDE)
    assert v["programada"] and v["primer_dia"] == "2027-01-04" and v["ultimo_dia"] == "2027-01-08"
    assert v["desde"] == "2027-01-04 00:00:00" and v["cierra"] == "2027-01-09 00:00:00"
    assert E.texto_cierre(v["cierra"]) == "al terminar el viernes 08-01-2027"
    assert E.estado(v, "2027-01-03 23:59:59") == "por_empezar"
    assert E.estado(v, "2027-01-04 00:00:00") == "abierta"
    assert E.estado(v, "2027-01-08 23:59:59") == "abierta"
    assert E.estado(v, "2027-01-09 00:00:00") == "cerrada"
    # Un solo día: se abre y se cierra ese mismo día
    uno = E.ventana(["2027-01-04"], PIERDE)
    assert (uno["desde"], uno["cierra"]) == ("2027-01-04 00:00:00", "2027-01-05 00:00:00")
    assert "empieza el lunes 04-01-2027 y se cierra al terminar el lunes 04-01-2027" in E.mensaje(
        "Diciembre 2026", uno, "por_empezar", PIERDE)


def test_sin_regla_o_sin_dias_se_entrega_como_antes():
    sin_regla = E.ventana(["2027-01-04"], E.leer_reglas(None))
    assert not sin_regla["programada"] and E.estado(sin_regla, "2030-01-01 00:00:00") == "sin_reglas"
    sin_dias = E.ventana([], PIERDE)
    assert not sin_dias["programada"] and E.estado(sin_dias, "2030-01-01 00:00:00") == "sin_dias"
    for v in (sin_regla, sin_dias):
        for entregar in (True, False):
            assert E.motivo_no_marca("Diciembre 2026", v, PIERDE, "2030-01-01 00:00:00", entregar) is None
        assert not E.fuera_de_plazo(v, "2030-01-01 10:00:00")
    assert "como antes" in E.mensaje("Diciembre 2026", sin_regla, "sin_reglas", PIERDE)
    assert "Programar mes" in E.mensaje("Diciembre 2026", sin_dias, "sin_dias", PIERDE)


def test_lo_pierde_bloquea_registrar_y_deshacer_y_despues_deja_entregar_fuera_de_plazo():
    v = E.ventana(FECHAS_DIC, PIERDE)
    cerrado = "2027-01-09 09:00:00"
    for entregar in (True, False):
        m = E.motivo_no_marca("Diciembre 2026", v, PIERDE, cerrado, entregar)
        assert m and "lo perdió" in m and "08-01-2027" in m
    for entregar in (True, False):
        assert E.motivo_no_marca("Diciembre 2026", v, DESPUES, cerrado, entregar) is None
    assert "fuera de plazo" in E.mensaje("Diciembre 2026", v, "cerrada", DESPUES)
    assert E.fuera_de_plazo(v, "2027-01-09 09:00:00.123456")
    assert not E.fuera_de_plazo(v, "2027-01-08 18:00:00")
    # En el borde, con la fecha como la guarda la base (hora de Chile, «AAAA-MM-DD HH:MM:SS», a veces con «T»)
    assert not E.fuera_de_plazo(v, "2027-01-08 23:59:59")
    assert E.fuera_de_plazo(v, "2027-01-09 00:00:00")
    assert E.fuera_de_plazo(v, "2027-01-09T00:00:00")
    # Antes del primer día no se registra, pero sí se puede deshacer algo marcado por error
    assert "empieza" in E.motivo_no_marca("Diciembre 2026", v, PIERDE, "2027-01-03 10:00:00", True)
    assert E.motivo_no_marca("Diciembre 2026", v, PIERDE, "2027-01-03 10:00:00", False) is None


def test_el_rango_de_cada_area_se_guarda_dia_por_dia():
    rangos = [{"area_id": "1", "desde": "2027-01-04", "hasta": "2027-01-06"},
              {"area_id": 2, "desde": "2027-01-08", "hasta": "2027-01-08"}]
    assert E.dias_de_rangos(rangos) == [(1, "2027-01-04"), (1, "2027-01-05"), (1, "2027-01-06"), (2, "2027-01-08")]
    # Un rango puede pasar de un mes al otro
    assert len(E.dias_de_rangos([{"area_id": 1, "desde": "2027-01-30", "hasta": "2027-02-02"}])) == 4
    assert E.dias_de_rangos([]) == [] and E.dias_de_rangos(None) == []
    # Y se lee de vuelta como rango: del primero al último
    assert E.rangos_de_dias([(1, "2027-01-05"), (1, "2027-01-04"), (2, "2027-01-08")]) == {
        1: {"desde": "2027-01-04", "hasta": "2027-01-05"}, 2: {"desde": "2027-01-08", "hasta": "2027-01-08"}}


@pytest.mark.parametrize("rangos, texto", [
    ([{"desde": "2027-01-04", "hasta": "2027-01-05"}], "su área"),
    ([{"area_id": 1, "desde": "2027-01-04", "hasta": "2027-01-05"},
      {"area_id": 1, "desde": "2027-01-07", "hasta": "2027-01-08"}], "dos rangos"),
    ([{"area_id": 1, "desde": "2027-01-04"}], "primer y el último día"),
    ([{"area_id": 1, "desde": "2027-01-08", "hasta": "2027-01-04"}], "08-01-2027"),
])
def test_un_rango_mal_armado_dice_por_que(rangos, texto):
    with pytest.raises(ValueError, match=texto):
        E.dias_de_rangos(rangos)


def test_los_dias_de_entrega_van_despues_de_la_evaluacion_y_lo_pasado_no_se_cambia():
    valida = lambda nuevos, actuales=(), ahora="2026-12-04 10:00:00", ciclo=DIC: E.validar_dias(
        12, 2026, ciclo, nuevos, actuales, PIERDE, ahora, {1, 2})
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
    # Quitar los días que faltan dejaría la entrega cerrada en el pasado
    assert "quedaría cerrada" in valida([(1, "2027-01-05")], [(1, "2027-01-05"), (2, "2027-01-08")], hoy)
    # Entrega cerrada: sus días ya no se cambian
    assert "se cerró" in valida([(1, "2027-01-04"), (2, "2027-01-20")], [(1, "2027-01-04")], "2027-01-08 10:00:00")


# ---------- Servicio (sin base de datos) ----------

def _repo(**k):
    k.setdefault("reglas", _reglas())
    return _Repo(CICLOS, **k)


class _ConAnioNuevo(_Repo):
    async def get_feriados_entre(self, desde, hasta):
        return [{"fecha": "2027-01-01", "nombre": "Año Nuevo"}]


def test_un_mes_sin_ciclo_se_entrega_como_antes():
    s = _servicio(_Repo({}), hoy="2027-01-05 10:00:00")
    assert asyncio.run(s.entrega_del_mes(11, 2026)) is None


def test_el_estado_del_mes_trae_su_entrega_y_el_mes_que_se_entrega_hoy():
    s = _servicio(_repo(dias_entrega=DIAS_DIC), hoy="2027-01-05 10:00:00")
    st = asyncio.run(s.get_period_status(1, 2027))
    assert st["entrega_de_hoy"] == {"mes": 12, "anio": 2026, "nombre": "Diciembre 2026", "estado": "abierta"}
    assert st["entrega"]["estado"] == "sin_dias"  # Enero todavía no tiene días de entrega
    dic = asyncio.run(s.get_period_status(12, 2026))["entrega"]
    assert dic["estado"] == "abierta" and dic["cierra"] == "2027-01-09 00:00:00" and dic["hoy"] == "2027-01-05"
    assert [d["area"] for d in dic["dias"]] == ["Producción", "Producción", "Plásticos", "Plásticos"]
    # Antes de que termine algún ciclo, no hay mes que se esté entregando
    assert asyncio.run(_servicio(_repo(), hoy="2026-12-04").get_period_status(12, 2026))["entrega_de_hoy"] is None


def test_si_la_entrega_se_cerro_y_lo_pierde_no_se_avisa_que_hoy_se_entrega_ese_mes():
    hoy = "2027-01-20 10:00:00"  # Diciembre se cerró al terminar el 08-01; Enero todavía se evalúa
    pierde = _servicio(_repo(dias_entrega=DIAS_DIC), hoy=hoy)
    assert asyncio.run(pierde.get_period_status(1, 2027))["entrega_de_hoy"] is None
    despues = _servicio(_repo(dias_entrega=DIAS_DIC, reglas=_reglas("despues")), hoy=hoy)
    assert asyncio.run(despues.get_period_status(1, 2027))["entrega_de_hoy"]["estado"] == "cerrada"


def test_registrar_una_entrega_respeta_el_rango_y_la_regla():
    def marcar(reglas, ahora, entregar=True, entregado=0):
        repo = _repo(dias_entrega=DIAS_DIC, reglas=reglas, asignacion={"entregado": entregado})
        r = asyncio.run(_servicio(repo, EVALUACION, hoy=ahora).marcar_entrega_producto(1, 12, 2026, entregar, 9))
        return r, repo.entregas
    # Antes del primer día de cualquier área (el lunes 4)
    (ok, msg), hechas = marcar(_reglas(), "2027-01-02 10:00:00")
    assert not ok and "empieza" in msg and hechas == []
    # Abierta, también un día de otra área
    assert marcar(_reglas(), "2027-01-05 10:00:00")[0][0]
    assert marcar(_reglas(), "2027-01-08 18:00:00")[0][0]
    # Cerrada y lo pierde: ni registrar ni deshacer
    (ok, msg), hechas = marcar(_reglas(), "2027-01-09 08:00:00")
    assert not ok and "lo perdió" in msg and hechas == []
    (ok, msg), hechas = marcar(_reglas(), "2027-01-09 08:00:00", entregar=False, entregado=1)
    assert not ok and "deshacer" in msg and hechas == []
    # Cerrada y se puede entregar después
    assert marcar(_reglas("despues"), "2027-01-20 08:00:00")[0][0]
    # Sin la regla: como antes, cualquier día
    assert marcar(_reglas(None), "2027-03-01 08:00:00")[0][0]


def test_lo_entregado_despues_del_cierre_queda_como_fuera_de_plazo():
    asig = [{"empleado_id": 1, "empleado_nombre": "A", "producto1_codigo": 10, "entregado": 1, "area_id_actual": 1,
             "fecha_entrega": "2027-01-09 09:30:00.5"},
            {"empleado_id": 3, "empleado_nombre": "B", "producto1_codigo": 10, "entregado": 1, "area_id_actual": 2,
             "fecha_entrega": "2027-01-08 09:30:00"}]
    repo = _repo(dias_entrega=DIAS_DIC, reglas=_reglas("despues"), asignaciones=asig)
    det = asyncio.run(_servicio(repo, EVALUACION, hoy="2027-01-15 10:00:00").get_consolidado_periodo(12, 2026))["detalles"]
    assert [(d["empleado_id"], d["fuera_de_plazo"], d["area_id"]) for d in det] == [(1, True, 1), (3, False, 2)]


RANGOS_DIC = [{"area_id": 1, "desde": "2027-01-04", "hasta": "2027-01-05"},
              {"area_id": 2, "desde": "2027-01-01", "hasta": "2027-01-02"}]


def test_programar_mes_primero_muestra_como_queda_y_despues_guarda_todo_junto():
    repo = _ConAnioNuevo(CICLOS, reglas=_reglas(None))
    s = _servicio(repo, hoy="2026-12-07 10:00:00")
    prog = lambda ensayo, sin_retirar="pierde", rangos=RANGOS_DIC: asyncio.run(s.programar_mes(
        12, 2026, "2026-12-01", "2026-12-31", rangos, sin_retirar, 9, False, ensayo))
    # Ensayo: dice cómo queda y no guarda nada. Diciembre ya empezó y su ciclo no cambia: no pide el permiso del calendario
    r = prog(True)
    assert not r["guardado"] and not r["cambia_ciclo"] and r["nombre"] == "Diciembre 2026"
    assert (r["inicio_texto"], r["fin_texto"]) == ("martes 01-12-2026", "jueves 31-12-2026")
    assert [(x["area"], x["desde"], x["hasta"], x["dias"]) for x in r["rangos"]] == [
        ("Plásticos", "2027-01-01", "2027-01-02", 2), ("Producción", "2027-01-04", "2027-01-05", 2)]
    assert r["rangos"][0]["desde_texto"] == "viernes 01-01-2027"
    assert r["rangos"][0]["feriados"] == [{"fecha": "2027-01-01", "nombre": "Año Nuevo"}] and r["rangos"][1]["feriados"] == []
    assert r["faltan"] == [] and r["sin_retirar_texto"] == E.SIN_RETIRAR["pierde"]
    assert r["empieza"] == "viernes 01-01-2027" and r["cierra"] == "al terminar el martes 05-01-2027"
    assert repo.guardados == [] and repo.reemplazos == [] and repo.reglas == _reglas(None)
    # Guardar: los días de cada rango y la regla; el ciclo queda como estaba
    assert prog(False)["guardado"]
    assert repo.guardados == []
    assert repo.reemplazos == [(12, 2026, [(1, "2027-01-04"), (1, "2027-01-05"), (2, "2027-01-01"), (2, "2027-01-02")])]
    assert repo.reglas == _reglas("pierde")
    # Volver a guardar los mismos días con otra regla: solo cambia la regla
    assert prog(False, "despues")["guardado"]
    assert len(repo.reemplazos) == 1 and repo.reglas == _reglas("despues")


def test_programar_un_mes_nuevo_guarda_su_ciclo_y_dice_que_areas_faltan():
    repo = _Repo({(2026, 12): CICLOS[(2026, 12)]}, reglas=_reglas())
    s = _servicio(repo, hoy="2026-12-07 10:00:00")
    rangos = [{"area_id": 1, "desde": "2027-02-01", "hasta": "2027-02-03"}]
    prog = lambda puede_ciclo, ensayo: asyncio.run(s.programar_mes(
        1, 2027, "2027-01-01", "2027-01-31", rangos, "pierde", 9, puede_ciclo, ensayo))
    # Enero no tiene ciclo: programarlo pide el permiso del calendario
    with pytest.raises(ValueError, match="permiso"):
        prog(False, True)
    r = prog(True, False)
    assert r["guardado"] and r["cambia_ciclo"] and r["faltan"] == ["Plásticos"]
    assert repo.guardados == [(1, 2027, "2027-01-01", "2027-01-31")]
    assert repo.reemplazos == [(1, 2027, [(1, "2027-02-01"), (1, "2027-02-02"), (1, "2027-02-03")])]


@pytest.mark.parametrize("inicio, fin, rangos, sin_retirar, texto", [
    # La entrega va después de la evaluación
    ("2026-12-01", "2026-12-31", [{"area_id": 1, "desde": "2026-12-30", "hasta": "2027-01-04"}], "pierde",
     "después del último día de su evaluación"),
    # Falta elegir qué pasa con quien no retiró
    ("2026-12-01", "2026-12-31", RANGOS_DIC, None, "no retiró"),
    # Un rango al revés
    ("2026-12-01", "2026-12-31", [{"area_id": 1, "desde": "2027-01-05", "hasta": "2027-01-04"}], "pierde", "05-01-2027"),
    # Diciembre ya empezó: su primer día no se mueve
    ("2026-12-02", "2026-12-31", RANGOS_DIC, "pierde", "primer día no se puede cambiar"),
    # Alargar la evaluación de Enero hasta encima de su entrega
    ("2027-01-01", "2027-02-05", [{"area_id": 1, "desde": "2027-02-03", "hasta": "2027-02-03"}], "pierde", "03-02-2027"),
])
def test_programar_mes_no_guarda_nada_si_algo_no_se_puede(inicio, fin, rangos, sin_retirar, texto):
    repo = _repo()
    s = _servicio(repo, hoy="2026-12-07 10:00:00")
    mes, anio = (int(inicio[5:7]), int(inicio[:4]))
    with pytest.raises(ValueError, match=texto):
        asyncio.run(s.programar_mes(mes, anio, inicio, fin, rangos, sin_retirar, 9, True, False))
    assert repo.guardados == [] and repo.reemplazos == [] and repo.reglas == _reglas()


def test_el_ciclo_no_se_cruza_con_sus_dias_de_entrega_ni_se_quita_con_dias():
    repo = _Repo({(2027, 1): ("2027-01-01", "2027-01-31")}, dias_entrega=[(1, 2027, 1, "2027-02-03")], reglas=_reglas())
    s = _servicio(repo, hoy="2026-12-04 10:00:00")
    ok, msg = asyncio.run(s.guardar_ciclo(1, 2027, "2027-01-01", "2027-02-05", 9))
    assert not ok and "03-02-2027" in msg and repo.guardados == []
    ok, msg = asyncio.run(s.quitar_ciclo(1, 2027))
    assert not ok and "Programar mes" in msg and repo.quitados == []


def test_el_calendario_trae_la_regla_las_areas_y_la_entrega_de_cada_mes_con_ciclo():
    s = _servicio(_repo(dias_entrega=DIAS_DIC), hoy="2026-12-04 10:00:00")
    d = asyncio.run(s.calendario(2026))
    r = d["reglas_entrega"]
    assert r["completas"] and r["sin_retirar"] == "pierde" and r["opciones_sin_retirar"] == E.SIN_RETIRAR
    assert "lo pierde" in r["texto"]
    assert [a["nombre"] for a in d["areas_entrega"]] == ["Producción", "Plásticos"]
    dic = [m for m in d["meses"] if (m["mes"], m["anio"]) == (12, 2026)][0]
    assert dic["entrega"]["estado"] == "por_empezar" and len(dic["entrega"]["dias"]) == 4
    assert not dic["se_quita"]  # tiene días de entrega
    assert all("entrega" not in m for m in d["meses"] if m["origen"] != "ciclo")


# ---------- Rutas, permisos y pantalla ----------

def test_programar_mes_pide_su_propio_permiso_y_las_rutas_viejas_ya_no_estan():
    rutas = _permisos_de_las_rutas()
    assert "RequirePermission('productos_4.entregas')" in rutas["put_programar_mes"]
    for vieja in ("put_reglas_entrega", "put_dias_entrega", "post_dias_entrega_lote"):
        assert vieja not in rutas, vieja
    fuente = (RAIZ / "backend" / "routers" / "productos_4.py").read_text(encoding="utf-8")
    assert '@router.put("/entregas/mes/{anio}/{mes}"' in fuente
    ruta = fuente.split("async def put_programar_mes")[1].split("@router.")[0]
    # Cambiar los días que se evalúan sigue pidiendo el permiso del calendario
    assert 'current_user.check_permission("productos_4.calendario")' in ruta
    assert '"PROGRAMAR_MES_PRODUCTOS_4"' in ruta
    assert '"productos_4.entregas"' in fuente.split("PERMISOS_DE_LA_PANTALLA =")[1].splitlines()[0]
    assert 'datos["puede_programar_entregas"] = current_user.check_permission("productos_4.entregas")' in fuente
    seg = (RAIZ / "backend" / "repositories" / "seguridad.py").read_text(encoding="utf-8")
    assert re.search(r"\('productos_4\.entregas',\s*'4 Productos',", seg)
    ui = (RAIZ / "frontend" / "js" / "seguridad_ui.js").read_text(encoding="utf-8")
    assert ui.count("'productos_4.entregas':") == 2 and "PROGRAMAR_MES_PRODUCTOS_4:" in ui
    html = (RAIZ / "frontend" / "index.html").read_text(encoding="utf-8")
    assert "|| productos_4.entregas ||" in html


def test_la_tabla_de_dias_se_crea_sola_y_un_area_no_repite_un_dia():
    repo = (RAIZ / "backend" / "repositories" / "productos_4.py").read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS productos_4_entregas_dias" in repo
    assert re.search(r"UNIQUE\s*\(\s*periodo_mes\s*,\s*periodo_anio\s*,\s*area_id\s*,\s*fecha\s*\)", repo)
    assert "E.CLAVE_SIN_RETIRAR" in repo


def test_la_pantalla_usa_el_asistente_y_no_trae_reglas_escritas():
    cal = (RAIZ / "frontend" / "js" / "productos_4_calendario.js").read_text(encoding="utf-8")
    assert "`" not in cal
    assert "/api/productos-4/entregas/mes/" in cal
    for vieja in ("/entregas/reglas", "/entregas/dias"):
        assert vieja not in cal, vieja
    # Las opciones y los nombres de los días vienen del servidor; ya no hay horas
    for texto in (*E.SIN_RETIRAR.values(), "miércoles", "horas"):
        assert texto not in cal, texto
    assert not re.search(r"\b48\b", cal)
    css = (RAIZ / "frontend" / "css" / "productos-4.css").read_text(encoding="utf-8")
    assert "p4c-campo-horas" not in css and ".p4w-pasos" in css
    js = (RAIZ / "frontend" / "js" / "productos_4.js").read_text(encoding="utf-8")
    for texto in ("htmlAvisoEntrega()", "fuera_de_plazo", "entrega_de_hoy", "textoRangoEntrega("):
        assert texto in js, texto


def test_las_horas_no_quedan_escritas_en_el_codigo():
    for archivo in ("services/productos_4_entregas.py", "services/productos_4_service.py", "routers/productos_4.py"):
        arbol = ast.parse((RAIZ / "backend" / archivo).read_text(encoding="utf-8"))
        numeros = {n.value for n in ast.walk(arbol) if isinstance(n, ast.Constant) and isinstance(n.value, int)}
        assert 48 not in numeros, archivo
