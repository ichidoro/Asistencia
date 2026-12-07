"""Entregas de 4 Productos por área (parte 2 del pedido de la persona dueña, 04-12-2026).

Reglas puras, sin base de datos, para poder probarlas solas:
- Cada mes con ciclo programado tiene sus días de entrega por área (lo de Diciembre se entrega en Enero). Los programa en
  la pestaña Calendario quien tiene el permiso «productos_4.entregas». El día del área es para organizarse: una persona
  de otra área igual puede recibir ese día.
- Las reglas de entrega se configuran en la misma pestaña y valen para todos los meses: cuántas horas dura la entrega
  después del último día programado, qué pasa con quien no retiró cuando se cierra y desde cuándo se puede entregar.
  Nada de eso queda escrito en el código: mientras falte una regla, o el mes no tenga días de entrega, se entrega como
  antes (cualquier día y sin cierre).
- Las horas se cuentan desde que termina el último día programado: si es el viernes 8 y son 48 horas, la entrega se
  cierra al terminar el domingo 10.
"""
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from backend.services.productos_4_ciclos import _iso, ddmmaaaa, nombre_mes

# Claves en la tabla de ajustes
CLAVE_HORAS = "productos_4_entrega_horas"
CLAVE_SIN_RETIRAR = "productos_4_entrega_sin_retirar"
CLAVE_DESDE = "productos_4_entrega_desde"

SIN_RETIRAR = {"pierde": "Lo pierde", "despues": "Se le puede entregar después"}
DESDE = {"fin_evaluacion": "Desde que termina la evaluación", "primer_dia": "Desde el primer día programado"}
DIAS_SEMANA = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
FORMATO = "%Y-%m-%d %H:%M:%S"


def _entero(valor: Any) -> Optional[int]:
    """Un número entero escrito como número o como texto («48»); None si no lo es."""
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, int):
        return valor
    if isinstance(valor, float):
        return int(valor) if valor.is_integer() else None
    texto = str(valor).strip()
    if not texto.lstrip("-").isdigit():
        return None
    return int(texto)


def leer_reglas(horas: Any, sin_retirar: Any, desde: Any) -> Dict[str, Any]:
    """Las reglas guardadas. Lo que falta o no se entiende queda en None: sin configurar."""
    h = _entero(horas)
    h = h if h is not None and h >= 0 else None
    s = sin_retirar if sin_retirar in SIN_RETIRAR else None
    d = desde if desde in DESDE else None
    return {"horas": h, "sin_retirar": s, "desde": d, "completas": None not in (h, s, d)}


def validar_reglas(horas: Any, sin_retirar: Any, desde: Any) -> Optional[str]:
    if horas is None or str(horas).strip() == "":
        return "Escriba cuántas horas dura la entrega después del último día programado."
    h = _entero(horas)
    if h is None:
        return "Las horas van en número entero, sin decimales."
    if h < 0:
        return "Las horas no pueden ser negativas."
    if sin_retirar not in SIN_RETIRAR:
        return "Elija qué pasa con quien no retiró cuando se cierra la entrega."
    if desde not in DESDE:
        return "Elija desde cuándo se puede entregar."
    return None


def describir_reglas(r: Dict[str, Any]) -> str:
    return (f"{r['horas']} {'hora' if r['horas'] == 1 else 'horas'} después del último día programado; "
            f"quien no retiró: {SIN_RETIRAR[r['sin_retirar']].lower()}; "
            f"se entrega {DESDE[r['desde']][0].lower() + DESDE[r['desde']][1:]}.")


def fecha_larga(iso: str) -> str:
    """«viernes 01-01-2027»."""
    d = date.fromisoformat(iso[:10])
    return f"{DIAS_SEMANA[d.weekday()]} {ddmmaaaa(d.isoformat())}"


def texto_cierre(cierra: str) -> str:
    """«al terminar el domingo 10-01-2027» (horas en días completos) o «el sábado 09-01-2027 a las 12:00»."""
    momento = datetime.strptime(cierra[:19], FORMATO)
    if momento.time() == time(0, 0):
        return f"al terminar el {fecha_larga((momento - timedelta(days=1)).date().isoformat())}"
    return f"el {fecha_larga(momento.date().isoformat())} a las {momento.strftime('%H:%M')}"


def ventana(ciclo: Dict[str, str], fechas: Iterable[Any], reglas: Dict[str, Any]) -> Dict[str, Any]:
    """Cuándo se entrega lo de un mes con ciclo.
    Sin las tres reglas («sin_reglas») o sin días de entrega («sin_dias») no hay ventana: se entrega como antes.
    Si no: «desde» (el día siguiente al último de la evaluación, o el primer día programado, según la regla) y «cierra»
    (cuando termina el último día programado, más las horas de la regla). Los dos en «AAAA-MM-DD HH:MM:SS»."""
    dias = sorted({f for f in (_iso(x) for x in fechas) if f})
    base = {"primer_dia": dias[0] if dias else None, "ultimo_dia": dias[-1] if dias else None}
    if not reglas.get("completas"):
        return dict(base, programada=False, motivo="sin_reglas")
    if not dias:
        return dict(base, programada=False, motivo="sin_dias")
    if reglas["desde"] == "fin_evaluacion":
        desde = date.fromisoformat(ciclo["fin"]) + timedelta(days=1)
    else:
        desde = date.fromisoformat(dias[0])
    cierra = datetime.combine(date.fromisoformat(dias[-1]) + timedelta(days=1), time(0, 0)) + timedelta(hours=reglas["horas"])
    return dict(base, programada=True, desde=datetime.combine(desde, time(0, 0)).strftime(FORMATO),
                cierra=cierra.strftime(FORMATO))


def estado(v: Dict[str, Any], ahora: str) -> str:
    """«sin_reglas» o «sin_dias» (se entrega como antes), «por_empezar», «abierta» o «cerrada»."""
    if not v.get("programada"):
        return v["motivo"]
    if ahora < v["desde"]:
        return "por_empezar"
    if ahora >= v["cierra"]:
        return "cerrada"
    return "abierta"


def mensaje(nombre: str, v: Dict[str, Any], est: str, reglas: Dict[str, Any]) -> str:
    if est == "sin_reglas":
        return (f"Faltan las reglas de entrega (pestaña Calendario): mientras tanto, lo de {nombre} se entrega como "
                "antes, cualquier día y sin cierre.")
    if est == "sin_dias":
        return (f"{nombre} no tiene días de entrega programados (pestaña Calendario): mientras tanto se entrega como "
                "antes, cualquier día y sin cierre.")
    if est == "por_empezar":
        return f"La entrega de {nombre} empieza el {fecha_larga(v['desde'])} y se cierra {texto_cierre(v['cierra'])}."
    if est == "abierta":
        return f"Entrega de {nombre} abierta: se cierra {texto_cierre(v['cierra'])}."
    if reglas.get("sin_retirar") == "despues":
        return (f"La entrega de {nombre} se cerró {texto_cierre(v['cierra'])}: a quien no retiró se le puede entregar "
                "igual, y queda como fuera de plazo.")
    return f"La entrega de {nombre} se cerró {texto_cierre(v['cierra'])}: quien no retiró lo perdió."


def motivo_no_marca(nombre: str, v: Dict[str, Any], reglas: Dict[str, Any], ahora: str, entregar: bool) -> Optional[str]:
    """Por qué no se puede registrar (entregar=True) o deshacer (False) una entrega ahora, o None si se puede."""
    est = estado(v, ahora)
    if est == "por_empezar" and entregar:
        return f"La entrega de {nombre} empieza el {fecha_larga(v['desde'])}: antes no se registra."
    if est == "cerrada" and reglas.get("sin_retirar") == "pierde":
        hacer = "se pueden registrar entregas" if entregar else "se puede deshacer una entrega"
        return f"La entrega de {nombre} se cerró {texto_cierre(v['cierra'])}: quien no retiró lo perdió y ya no {hacer}."
    return None


def fuera_de_plazo(v: Optional[Dict[str, Any]], fecha_entrega: Any) -> bool:
    """La entrega se registró después del cierre (solo pasa si a quien no retiró se le puede entregar después)."""
    if not v or not v.get("programada") or not fecha_entrega:
        return False
    return str(fecha_entrega)[:19].replace("T", " ") >= v["cierra"]


def validar_dias(mes: int, anio: int, ciclo: Optional[Dict[str, str]], nuevos: Iterable[Tuple[int, Any]],
                 actuales: Iterable[Tuple[int, str]], reglas: Dict[str, Any], ahora: str,
                 areas_validas: Set[int]) -> Optional[str]:
    """Por qué no se pueden guardar esos días de entrega del mes (pares área-fecha), o None si se puede."""
    nombre = nombre_mes(mes, anio)
    if not ciclo:
        return f"{nombre} no tiene ciclo programado: primero se programan los días que se evalúan."
    hoy = ahora[:10]
    limpios = set()
    for area_id, f in nuevos:
        fi = _iso(f)
        if not fi:
            return "Hay un día que no es una fecha válida."
        if area_id not in areas_validas:
            return "Hay un área que ya no existe: vuelva a abrir el calendario."
        if fi <= ciclo["fin"]:
            return (f"Los días de entrega de {nombre} van después del último día de su evaluación "
                    f"({ddmmaaaa(ciclo['fin'])}): el {ddmmaaaa(fi)} no puede ser.")
        limpios.add((area_id, fi))
    actuales = {(a, _iso(f)) for a, f in actuales}
    v_actual = ventana(ciclo, [f for _, f in actuales], reglas)
    if estado(v_actual, ahora) == "cerrada":
        return f"La entrega de {nombre} se cerró {texto_cierre(v_actual['cierra'])}: sus días ya no se cambian."
    pasados = sorted(f for _, f in limpios ^ actuales if f < hoy)
    if pasados:
        return f"El {ddmmaaaa(pasados[0])} ya pasó: los días de entrega que ya pasaron no se cambian."
    v_nueva = ventana(ciclo, [f for _, f in limpios], reglas)
    if estado(v_nueva, ahora) == "cerrada":
        return (f"Con esos días la entrega de {nombre} quedaría cerrada {texto_cierre(v_nueva['cierra'])}, y eso ya "
                "pasó: deje algún día más adelante.")
    return None


def fechas_del_patron(fin_ciclo: str, dias_semana: Iterable[int]) -> List[str]:
    """Para cada día de la semana elegido (0 lunes … 6 domingo), el primero después del último día de la evaluación.
    Si diciembre termina el jueves 31, el lunes es el 4 de enero y el jueves, el 7."""
    fin = date.fromisoformat(fin_ciclo)
    return sorted((fin + timedelta(days=(d - fin.weekday()) % 7 or 7)).isoformat() for d in set(dias_semana))
