"""Ciclos de 4 Productos: qué días se evalúan para el beneficio de cada mes (decisión de la persona dueña, 04-12-2026).

Reglas puras, sin base de datos, para poder probarlas solas:
- Cada mes puede tener su ciclo (primer y último día), programado en la pestaña Calendario de 4 Productos.
- Los meses anteriores al primer ciclo programado se siguen midiendo con el período de cierre, como antes.
- Desde el primer ciclo, un mes sin ciclo no se puede pedir hasta que se programe (si no, contaría con el período de
  cierre, que se cruza con los ciclos de al lado).
- La elección se cierra sola al terminar el último día del ciclo; antes del primer día no se puede pedir.
- Un día no puede contar en dos meses: los ciclos no se cruzan y van en el orden de sus meses.
"""
import calendar
from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Tuple

MESES = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre",
         "Noviembre", "Diciembre"]


def nombre_mes(mes: int, anio: int) -> str:
    return f"{MESES[mes - 1]} {anio}"


def ddmmaaaa(iso: str) -> str:
    return f"{iso[8:10]}-{iso[5:7]}-{iso[:4]}"


def _clave(mes: int, anio: int) -> Tuple[int, int]:
    return (int(anio), int(mes))


def _iso(valor: Any) -> Optional[str]:
    """La fecha en AAAA-MM-DD, o None si no es una fecha válida."""
    if valor is None:
        return None
    texto = str(valor)[:10]
    try:
        return date.fromisoformat(texto).isoformat()
    except ValueError:
        return None


def mes_anterior(mes: int, anio: int) -> Tuple[int, int]:
    return (12, anio - 1) if mes == 1 else (mes - 1, anio)


def mes_siguiente(mes: int, anio: int) -> Tuple[int, int]:
    return (1, anio + 1) if mes == 12 else (mes + 1, anio)


def indexar(ciclos: Iterable[Dict[str, Any]]) -> Dict[Tuple[int, int], Dict[str, str]]:
    """{(año, mes): {"inicio", "fin"}} desde las filas de la tabla productos_4_ciclos."""
    out = {}
    for c in ciclos:
        ini, fin = _iso(c.get("fecha_inicio")), _iso(c.get("fecha_fin"))
        if ini and fin:
            out[_clave(c["periodo_mes"], c["periodo_anio"])] = {"inicio": ini, "fin": fin}
    return out


def ventana(mes: int, anio: int, ciclos: Dict[Tuple[int, int], Dict[str, str]],
            ventana_cierre: Optional[Tuple[str, str]]) -> Dict[str, Any]:
    """Los días que se evalúan para el beneficio de un mes.
    origen «ciclo»: el programado; «cierre»: el período de cierre (meses antes del primer ciclo);
    «sin_ciclo»: un mes después del primer ciclo que todavía no tiene el suyo."""
    propio = ciclos.get(_clave(mes, anio))
    if propio:
        return {"origen": "ciclo", "inicio": propio["inicio"], "fin": propio["fin"]}
    if not ciclos or _clave(mes, anio) < min(ciclos):
        ini, fin = ventana_cierre or (None, None)
        return {"origen": "cierre", "inicio": _iso(ini), "fin": _iso(fin)}
    return {"origen": "sin_ciclo", "inicio": None, "fin": None}


def estado(ciclo: Dict[str, str], hoy: str) -> str:
    """«por_empezar», «abierto» (se puede pedir) o «cerrado» (terminó el último día: se cerró solo)."""
    if hoy < ciclo["inicio"]:
        return "por_empezar"
    if hoy > ciclo["fin"]:
        return "cerrado"
    return "abierto"


def ciclo_de_hoy(ciclos: Dict[Tuple[int, int], Dict[str, str]], hoy: str) -> Optional[Tuple[int, int]]:
    """(mes, año) del ciclo que incluye hoy, o None."""
    for (anio, mes), c in sorted(ciclos.items()):
        if c["inicio"] <= hoy <= c["fin"]:
            return (mes, anio)
    return None


def validar(mes: int, anio: int, inicio: Any, fin: Any, ciclos: Dict[Tuple[int, int], Dict[str, str]], hoy: str,
            cierre_mes_anterior: Optional[Tuple[str, str]] = None) -> Optional[str]:
    """Por qué no se puede guardar ese ciclo, o None si se puede.
    cierre_mes_anterior: el período de cierre del mes anterior, que se sigue usando si este ciclo queda como el primero."""
    nombre = nombre_mes(mes, anio)
    ini, fi = _iso(inicio), _iso(fin)
    if not ini or not fi:
        return "Elija el primer y el último día del ciclo."
    if ini > fi:
        return "El primer día del ciclo no puede ir después del último."
    primer_dia_mes = date(anio, mes, 1).isoformat()
    ultimo_dia_mes = date(anio, mes, calendar.monthrange(anio, mes)[1]).isoformat()
    if fi < primer_dia_mes or ini > ultimo_dia_mes:
        return f"El ciclo de {nombre} tiene que incluir algún día de {MESES[mes - 1].lower()}."
    actual = ciclos.get(_clave(mes, anio))
    if actual:
        if hoy > actual["fin"]:
            return (f"El ciclo de {nombre} terminó el {ddmmaaaa(actual['fin'])} y su elección ya se cerró: "
                    "no se puede cambiar.")
        if hoy >= actual["inicio"]:
            if ini != actual["inicio"]:
                return (f"El ciclo de {nombre} ya empezó el {ddmmaaaa(actual['inicio'])}: "
                        "su primer día no se puede cambiar.")
            if fi < hoy:
                return f"El ciclo de {nombre} ya empezó: su último día no puede ser antes de hoy."
    elif fi < hoy:
        return "Ese tramo ya pasó: un ciclo nuevo tiene que terminar hoy o después."
    for (a, m), c in sorted(ciclos.items()):
        if (a, m) == _clave(mes, anio):
            continue
        otro = nombre_mes(m, a)
        if ini <= c["fin"] and c["inicio"] <= fi:
            return (f"Se cruza con el ciclo de {otro} ({ddmmaaaa(c['inicio'])} al {ddmmaaaa(c['fin'])}): "
                    "un día no puede contar en dos meses.")
        if (a, m) < _clave(mes, anio) and c["fin"] >= ini:
            return f"El ciclo de {nombre} tiene que ir después del de {otro}."
        if (a, m) > _clave(mes, anio) and c["inicio"] <= fi:
            return f"El ciclo de {nombre} tiene que ir antes del de {otro}."
    sin_anteriores = not any(k < _clave(mes, anio) for k in ciclos)
    ant_ini, ant_fin = (_iso(x) for x in (cierre_mes_anterior or (None, None)))
    if sin_anteriores and ant_ini and ant_fin and ini <= ant_fin:
        m_ant, a_ant = mes_anterior(mes, anio)
        return (f"Se cruza con {nombre_mes(m_ant, a_ant)}, que se mide con el período de cierre "
                f"({ddmmaaaa(ant_ini)} al {ddmmaaaa(ant_fin)}): un día no puede contar en dos meses.")
    return None


def validar_quitar(mes: int, anio: int, ciclos: Dict[Tuple[int, int], Dict[str, str]], hoy: str) -> Optional[str]:
    actual = ciclos.get(_clave(mes, anio))
    if not actual:
        return f"{nombre_mes(mes, anio)} no tiene ciclo programado."
    if hoy >= actual["inicio"]:
        return (f"El ciclo de {nombre_mes(mes, anio)} ya empezó el {ddmmaaaa(actual['inicio'])}: "
                "no se puede quitar.")
    return None


def tramo_del_lote(mes: int, anio: int, modo: str, dia_desde: Optional[int], dia_hasta: Optional[int]) -> Tuple[str, str]:
    """Primer y último día de un mes según lo elegido para programar varios meses de una vez.
    modo «mes»: del 1 al último día del mes. Modo «tramo»: del día dia_desde del mes anterior al día dia_hasta del mes
    (si dia_desde es menor o igual que dia_hasta, los dos días son del mismo mes). Un día que el mes no tiene se corre a
    su último día (por ejemplo, el 30 en febrero)."""
    largo = lambda m, a: calendar.monthrange(a, m)[1]
    if modo == "mes":
        return date(anio, mes, 1).isoformat(), date(anio, mes, largo(mes, anio)).isoformat()
    if not dia_desde or not dia_hasta:
        raise ValueError("Elija el día de inicio y el día de término.")
    if dia_desde <= dia_hasta:
        m_i, a_i = mes, anio
    else:
        m_i, a_i = mes_anterior(mes, anio)
    ini = date(a_i, m_i, min(dia_desde, largo(m_i, a_i)))
    fin = date(anio, mes, min(dia_hasta, largo(mes, anio)))
    return ini.isoformat(), fin.isoformat()


def meses_entre(desde: Tuple[int, int], hasta: Tuple[int, int]) -> List[Tuple[int, int]]:
    """[(mes, año), …] desde (mes, año) hasta (mes, año), los dos incluidos."""
    out = []
    m, a = desde
    while _clave(m, a) <= _clave(*hasta):
        out.append((m, a))
        m, a = mes_siguiente(m, a)
    return out
