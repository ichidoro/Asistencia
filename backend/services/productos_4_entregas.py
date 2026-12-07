"""Entregas de 4 Productos por área (parte 2 del pedido de la persona dueña, 04-12-2026; rehecha el 07-12-2026).

Reglas puras, sin base de datos, para poder probarlas solas:
- Cada mes con ciclo programado tiene su entrega: un rango de días por área (lo de Diciembre se entrega en Enero). Se
  programa en la pestaña Calendario, con el asistente «Programar mes» (permiso «productos_4.entregas»), junto con los
  días que se evalúan. El primer día del rango es el día oficial del área. El rango del área es para organizarse:
  una persona de otra área igual puede recibir en cualquiera de los días de la entrega.
- La entrega del mes empieza el primer día de cualquier área y se cierra al terminar el último día de cualquier área
  (decisión del 07-12-2026: con el rango ya no hacen falta horas extra después del último día).
- Qué pasa con quien no retiró cuando se cierra («Lo pierde» o «Se le puede entregar después») se elige en el
  asistente y vale para todos los meses. No queda escrito en el código: mientras no se elija, o el mes no tenga días,
  se entrega como antes (cualquier día y sin cierre).
"""
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from backend.services.productos_4_ciclos import _iso, ddmmaaaa, nombre_mes

# Clave en la tabla de ajustes
CLAVE_SIN_RETIRAR = "productos_4_entrega_sin_retirar"

SIN_RETIRAR = {"pierde": "Lo pierde", "despues": "Se le puede entregar después"}
DIAS_SEMANA = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
FORMATO = "%Y-%m-%d %H:%M:%S"


def leer_reglas(sin_retirar: Any) -> Dict[str, Any]:
    """La regla guardada. Si falta o no se entiende queda en None: sin configurar."""
    s = sin_retirar if sin_retirar in SIN_RETIRAR else None
    return {"sin_retirar": s, "completas": s is not None}


def validar_reglas(sin_retirar: Any) -> Optional[str]:
    if sin_retirar not in SIN_RETIRAR:
        return "Elija qué pasa con quien no retiró cuando se cierra la entrega."
    return None


def describir_reglas(r: Dict[str, Any]) -> str:
    return f"quien no retiró cuando se cierra la entrega: {SIN_RETIRAR[r['sin_retirar']].lower()}."


def fecha_larga(iso: str) -> str:
    """«viernes 01-01-2027»."""
    d = date.fromisoformat(iso[:10])
    return f"{DIAS_SEMANA[d.weekday()]} {ddmmaaaa(d.isoformat())}"


def texto_cierre(cierra: str) -> str:
    """«al terminar el domingo 10-01-2027» (o «el sábado 09-01-2027 a las 12:00» si no cierra a medianoche)."""
    momento = datetime.strptime(cierra[:19], FORMATO)
    if momento.time() == time(0, 0):
        return f"al terminar el {fecha_larga((momento - timedelta(days=1)).date().isoformat())}"
    return f"el {fecha_larga(momento.date().isoformat())} a las {momento.strftime('%H:%M')}"


def ventana(fechas: Iterable[Any], reglas: Dict[str, Any]) -> Dict[str, Any]:
    """Cuándo se entrega lo de un mes con ciclo.
    Sin la regla («sin_reglas») o sin días de entrega («sin_dias») no hay ventana: se entrega como antes.
    Si no: «desde» (cuando empieza el primer día de cualquier área) y «cierra» (cuando termina el último día de
    cualquier área). Los dos en «AAAA-MM-DD HH:MM:SS»."""
    dias = sorted({f for f in (_iso(x) for x in fechas) if f})
    base = {"primer_dia": dias[0] if dias else None, "ultimo_dia": dias[-1] if dias else None}
    if not reglas.get("completas"):
        return dict(base, programada=False, motivo="sin_reglas")
    if not dias:
        return dict(base, programada=False, motivo="sin_dias")
    desde = datetime.combine(date.fromisoformat(dias[0]), time(0, 0))
    cierra = datetime.combine(date.fromisoformat(dias[-1]) + timedelta(days=1), time(0, 0))
    return dict(base, programada=True, desde=desde.strftime(FORMATO), cierra=cierra.strftime(FORMATO))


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
        return (f"Falta programar la entrega de {nombre} (Calendario → «Programar mes»): mientras tanto se entrega "
                "como antes, cualquier día y sin cierre.")
    if est == "sin_dias":
        return (f"{nombre} no tiene días de entrega (Calendario → «Programar mes»): mientras tanto se entrega como "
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


def dias_de_rangos(rangos: Any) -> List[Tuple[int, str]]:
    """Los pares (área, fecha) de los rangos de entrega [{area_id, desde, hasta}]: todos los días de cada rango."""
    pares: List[Tuple[int, str]] = []
    vistas: Set[int] = set()
    for r in rangos or []:
        try:
            area_id = int(r["area_id"])
        except (TypeError, ValueError, KeyError):
            raise ValueError("Cada rango de entrega lleva su área.")
        if area_id in vistas:
            raise ValueError("Un área tiene dos rangos de entrega: deje uno.")
        vistas.add(area_id)
        desde, hasta = _iso(r.get("desde")), _iso(r.get("hasta"))
        if not desde or not hasta:
            raise ValueError("Cada área lleva el primer y el último día de su entrega.")
        if desde > hasta:
            raise ValueError(f"El primer día de entrega ({ddmmaaaa(desde)}) no puede ir después del último ({ddmmaaaa(hasta)}).")
        d = date.fromisoformat(desde)
        while d.isoformat() <= hasta:
            pares.append((area_id, d.isoformat()))
            d += timedelta(days=1)
    return pares


def rangos_de_dias(dias: Iterable[Tuple[int, Any]]) -> Dict[int, Dict[str, str]]:
    """Los días guardados de cada área como rango (del primero al último)."""
    out: Dict[int, Dict[str, str]] = {}
    for area_id, f in dias:
        fi = _iso(f)
        if not fi:
            continue
        r = out.setdefault(area_id, {"desde": fi, "hasta": fi})
        r["desde"], r["hasta"] = min(r["desde"], fi), max(r["hasta"], fi)
    return out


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
            return (f"La entrega de {nombre} va después del último día de su evaluación "
                    f"({ddmmaaaa(ciclo['fin'])}): el {ddmmaaaa(fi)} no puede ser.")
        limpios.add((area_id, fi))
    actuales = {(a, _iso(f)) for a, f in actuales}
    v_actual = ventana([f for _, f in actuales], reglas)
    if estado(v_actual, ahora) == "cerrada":
        return f"La entrega de {nombre} se cerró {texto_cierre(v_actual['cierra'])}: sus días ya no se cambian."
    pasados = sorted(f for _, f in limpios ^ actuales if f < hoy)
    if pasados:
        return f"El {ddmmaaaa(pasados[0])} ya pasó: los días de entrega que ya pasaron no se cambian."
    v_nueva = ventana([f for _, f in limpios], reglas)
    if estado(v_nueva, ahora) == "cerrada":
        return (f"Con esos días la entrega de {nombre} quedaría cerrada {texto_cierre(v_nueva['cierra'])}, y eso ya "
                "pasó: deje algún día más adelante.")
    return None
