"""Las fechas del bono semanal (Fill Rate) de cada tramo de cierre (persona dueña, 26-12-2026).

El Fill Rate va aparte de la asistencia: cada tramo puede tener su propia fecha inicial y final, que elige quien lo configura
(`periodos_rrhh.fill_rate_desde` y `fill_rate_hasta`; van las dos o ninguna). Como el bono se paga por semanas completas, la
inicial es un lunes y la final un domingo. Así, con la asistencia del 26-11 al 25-12, diciembre puede pagar el Fill Rate del
23-11 al 27-12. Las fechas de asistencia, las horas y los demás bonos no cambian.

- Sin fechas propias (NULL), van las automáticas: cada semana se paga en el tramo donde cae su domingo, y si el tramo anterior
  tiene fechas propias, este parte en la semana siguiente (aunque todavía no esté creado).
- Dos tramos no pueden pagar la misma semana; si una semana queda sin tramo, la pantalla lo avisa.
- Quien no tenía el horario del bono en el tramo anterior (por ejemplo, entró después de su término) cobra en el tramo
  siguiente la semana que aquel adelantó: el tramo anterior no lo incluye en su nómina.
"""
from datetime import date, timedelta
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

MAX_SEMANAS = 8


def _f(valor: Any) -> str:
    return str(valor or "")[:10]


def _d(valor: Any) -> date:
    return date.fromisoformat(_f(valor))


def _mas(fecha: Any, dias: int) -> str:
    return (_d(fecha) + timedelta(days=dias)).isoformat()


def _dma(fecha: str) -> str:
    return f"{fecha[8:10]}-{fecha[5:7]}-{fecha[:4]}"


def dia_siguiente(fecha: str) -> str:
    return _mas(fecha, 1)


def _lunes(fecha: Any) -> str:
    return _mas(fecha, -_d(fecha).weekday())


def _semanas(desde: str, hasta: str) -> int:
    return max(0, ((_d(hasta) - _d(desde)).days + 1) // 7)


def propias(tramo: Dict[str, Any]) -> Optional[Tuple[str, str]]:
    """Las fechas propias del Fill Rate del tramo (lunes, domingo), o None si usa las automáticas."""
    d, h = _f(tramo.get("fill_rate_desde")), _f(tramo.get("fill_rate_hasta"))
    return (d, h) if d and h else None


def _anterior(tramo: Dict[str, Any], tramos: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """El tramo que terminó justo antes de este (hasta una semana antes), o None."""
    fi = _f(tramo["fecha_inicio"])
    previos = [t for t in tramos if _mas(fi, -8) <= _f(t["fecha_fin"]) < fi]
    return max(previos, key=lambda t: _f(t["fecha_fin"]), default=None)


def automaticas(tramo: Dict[str, Any], tramos: List[Dict[str, Any]]) -> Tuple[str, str]:
    """Las fechas del Fill Rate del tramo cuando nadie las configura (lunes, domingo)."""
    fi, ff = _f(tramo["fecha_inicio"]), _f(tramo["fecha_fin"])
    desde, hasta = _lunes(fi), _mas(ff, -((_d(ff).weekday() + 1) % 7))
    # Lo que ya pagó un tramo anterior con fechas propias no se paga de nuevo; y si el que terminó justo antes paró antes de
    # la semana de siempre, este sigue desde ahí
    pagado = [p[1] for t in tramos if _f(t["fecha_fin"]) < fi and (p := propias(t)) and p[1] >= desde]
    if pagado:
        desde = _mas(max(pagado), 1)
    else:
        ant = _anterior(tramo, tramos)
        p = propias(ant) if ant else None
        if p:
            desde = _mas(p[1], 1)
    return desde, hasta


def rango_efectivo(tramo: Dict[str, Any], tramos: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Qué semanas paga el tramo: {'desde' (lunes), 'hasta' (domingo), 'semanas', 'propia'}."""
    p = propias(tramo)
    desde, hasta = p or automaticas(tramo, tramos)
    return {"desde": desde, "hasta": hasta, "semanas": _semanas(desde, hasta), "propia": bool(p)}


def revisar(desde: Any, hasta: Any, tramo: Dict[str, Any], tramos: List[Dict[str, Any]]) -> Dict[str, Optional[str]]:
    """Revisa unas fechas del Fill Rate para el tramo: {'error': por qué no se pueden guardar, 'aviso': semanas que quedarían
    sin pagar}. `tramos`: todos los configurados."""
    try:
        d, h = _d(desde), _d(hasta)
    except ValueError:
        return {"error": "Indique la fecha inicial y la fecha final del Fill Rate.", "aviso": None}
    desde, hasta = d.isoformat(), h.isoformat()

    def error(texto: str) -> Dict[str, Optional[str]]:
        return {"error": texto, "aviso": None}

    def semanas(a: str, b: str) -> str:
        return (f"La semana del {_dma(a)} al {_dma(b)}" if _semanas(a, b) == 1 else f"Las semanas del {_dma(a)} al {_dma(b)}")
    if h < d:
        return error("La fecha final del Fill Rate no puede ser antes de la inicial.")
    if d.weekday() != 0:
        return error("El Fill Rate se paga por semanas completas: debe empezar un lunes.")
    if h.weekday() != 6:
        return error("El Fill Rate se paga por semanas completas: debe terminar un domingo.")
    if _semanas(desde, hasta) > MAX_SEMANAS:
        return error(f"El Fill Rate de un tramo no puede tener más de {MAX_SEMANAS} semanas. Revise las fechas.")
    fi, ff = _f(tramo["fecha_inicio"]), _f(tramo["fecha_fin"])
    if hasta < fi or desde > ff:
        return error("El Fill Rate no coincide en ningún día con este tramo. Revise las fechas.")
    otros = [t for t in tramos if t.get("id") != tramo.get("id") or t.get("id") is None]
    avisos = []
    for t in otros:
        antes, despues = _f(t["fecha_fin"]) < fi, _f(t["fecha_inicio"]) > ff
        # El que sigue, si usa las fechas automáticas, se acomoda solo a lo que se guarde aquí
        if not antes and not (despues and propias(t)):
            continue
        r = rango_efectivo(t, otros)
        a, b = max(r["desde"], desde), min(r["hasta"], hasta)
        if r["semanas"] and a <= b:
            n = _semanas(a, b)
            return error(f"{semanas(a, b)} ya se {'paga' if n == 1 else 'pagan'} en {t['mes_cierre']}.")
        if r["semanas"] and (t is _anterior(tramo, otros) or (despues and _f(t["fecha_inicio"]) <= _mas(ff, 8))):
            a, b = (_mas(r["hasta"], 1), _mas(desde, -1)) if antes else (_mas(hasta, 1), _mas(r["desde"], -1))
            if a <= b:
                avisos.append(f"{semanas(a, b)} no {'queda' if _semanas(a, b) == 1 else 'quedan'} en ningún tramo: nadie la{'' if _semanas(a, b) == 1 else 's'} cobraría.")
    return {"error": None, "aviso": " ".join(avisos) or None}


async def cargar_tramos(db) -> List[Dict[str, Any]]:
    return [dict(r) for r in await db.fetch_all(
        "SELECT id, mes_cierre, fecha_inicio, fecha_fin, fill_rate_desde, fill_rate_hasta FROM periodos_rrhh ORDER BY fecha_inicio")]


async def rango_fill_rate(db, fecha_inicio: str, fecha_fin: str) -> Dict[str, Any]:
    """Qué semanas paga este período: {'desde' (lunes), 'hasta' (domingo), 'propia', 'anterior', 'desde_siempre'}. Las fechas
    propias rigen para el tramo configurado exacto; cualquier otro rango usa las automáticas. «anterior»: el tramo que ya pagó
    alguna semana de las que siempre serían de este (desde «desde_siempre»)."""
    fi, ff = _f(fecha_inicio), _f(fecha_fin)
    tramos = await cargar_tramos(db)
    base = {"fecha_inicio": fi, "fecha_fin": ff}
    tramo = next((t for t in tramos if _f(t["fecha_inicio"]) == fi and _f(t["fecha_fin"]) == ff), base)
    r = rango_efectivo(tramo, tramos)
    lunes = _lunes(fi)
    adelanto = [t for t in tramos if _f(t["fecha_fin"]) < fi and (p := propias(t)) and p[1] >= lunes]
    return {"desde": r["desde"], "hasta": r["hasta"], "propia": r["propia"], "desde_siempre": lunes,
            "anterior": max(adelanto, key=lambda t: propias(t)[1], default=None)}


async def con_horario_en_tramo(db, bono: Dict[str, Any], tramo: Dict[str, Any], ids: Iterable[int]) -> Set[int]:
    """De esas personas, las que tenían un horario del bono en el tramo (a ellas ese tramo les paga sus semanas)."""
    ids = [int(i) for i in ids]
    if not ids:
        return set()
    turnos = [int(t) for t in (bono.get("turnos_ids") or [])]
    sql = (f"SELECT DISTINCT empleado_id FROM asignacion_turnos WHERE empleado_id IN ({','.join('?' * len(ids))}) "
           "AND fecha_inicio <= ? AND (fecha_fin IS NULL OR fecha_fin = '' OR fecha_fin >= ?)")
    params: List[Any] = [*ids, _f(tramo["fecha_fin"]), _f(tramo["fecha_inicio"])]
    if turnos:
        sql += f" AND turno_id IN ({','.join('?' * len(turnos))})"
        params += turnos
    return {int(r["empleado_id"]) for r in await db.fetch_all(sql, tuple(params))}


async def fecha_que_bloquea(db, bono: Dict[str, Any], empleado_id: int, fecha: str) -> str:
    """Una fecha del tramo que paga la semana de ese día: si el área lo cerró, el día ya no se puede evaluar."""
    from backend.services.bono_semanal import domingo_de
    domingo = domingo_de(fecha)
    tramos = await cargar_tramos(db)
    for t in tramos:
        r = rango_efectivo(t, tramos)
        if not r["desde"] <= domingo <= r["hasta"]:
            continue
        if _f(t["fecha_inicio"]) <= domingo <= _f(t["fecha_fin"]):
            return domingo
        # La adelantó un tramo que ya terminó: la paga a quien tenía el horario allá; a los demás, el que sigue
        if _f(t["fecha_fin"]) < domingo and not await con_horario_en_tramo(db, bono, t, [empleado_id]):
            return domingo
        return _f(t["fecha_fin"])
    # Su tramo paró antes y el que sigue, que la pagará, todavía no está creado
    corto = next((t for t in tramos if _f(t["fecha_inicio"]) <= domingo <= _f(t["fecha_fin"]) and (p := propias(t)) and p[1] < domingo), None)
    return dia_siguiente(corto["fecha_fin"]) if corto else domingo


async def areas_que_lo_fijan(db, fecha_inicio: str, fecha_fin: str) -> List[str]:
    """Las áreas ya cerradas, en este tramo o en el que sigue, que pagaron un bono semanal: con ellas cerradas las fechas del
    Fill Rate no se pueden cambiar (una semana quedaría pagada dos veces o ninguna). Un cierre sin bonos guardados también
    las fija, porque su informe se vuelve a calcular."""
    fi, ff = _f(fecha_inicio), _f(fecha_fin)
    # El que sigue es el que empieza hasta una semana después, aunque no parta justo al día siguiente
    filas = await db.fetch_all(
        "SELECT DISTINCT c.area FROM cierres_periodos c WHERE c.area IS NOT NULL AND (c.fecha_inicio = ? OR (c.fecha_inicio > ? AND c.fecha_inicio <= ?)) AND ("
        "EXISTS (SELECT 1 FROM bonos_cierre bc JOIN bonos b ON b.nombre = bc.bono WHERE bc.cierre_id = c.id AND bc.aplica = 1 "
        "AND b.periodicidad = 'semanal') OR NOT EXISTS (SELECT 1 FROM bonos_cierre bx WHERE bx.cierre_id = c.id))",
        (fi, ff, _mas(ff, 8)))
    return sorted(r["area"] for r in filas if r["area"])


async def dias_del_rango(db, bono: Dict[str, Any], desde: str, hasta: str, hoy: str) -> List[Dict[str, Any]]:
    """Cada día entre esas fechas (lunes a domingo), con lo que pasó, para verlo antes de guardar: cuántas personas del bono
    trabajaron, cuántas faltan por evaluar, quién tuvo descanso operativo u otra justificación, y si es feriado o libre."""
    from backend.repositories.asistencia import AsistenciaRepository
    from backend.services.asistencia_service import AsistenciaService
    from backend.services.bono_semanal import evaluar_bono_semanal
    from backend.services.bono_service import BonoService
    data = await AsistenciaService(AsistenciaRepository(db)).get_matriz_periodo(desde, hasta, None, None, None)
    bs = BonoService(db)
    empleados = await bs.con_tramos_de_cargo(data.get("empleados", []), desde, hasta)
    ev = await evaluar_bono_semanal(db, bs, bono, empleados, desde, hasta, hoy, solo_estas_fechas=True)
    matrix = data.get("matrix", {})
    tipos = {str(t["nomenclatura"]): t["nombre"] for t in await db.fetch_all("SELECT nombre, nomenclatura FROM justificacion_tipos")
             if t["nomenclatura"]}
    feriados = {_f(r["fecha"]): r["descripcion"] for r in await db.fetch_all(
        "SELECT fecha, descripcion FROM feriados WHERE fecha BETWEEN ? AND ?", (desde, hasta))}
    personas = [i for i, r in ev.items() if r.get("aplica") is not False]
    dias = []
    f = desde
    while f <= hasta:
        d: Dict[str, Any] = {"fecha": f, "feriado": feriados.get(f), "trabajaron": 0, "por_evaluar": 0, "libres": 0,
                             "por_llegar": 0, "otros": {}}
        for i in personas:
            r = ev[i]
            cod = (r.get("dias") or {}).get(f)
            if cod in ("ok", "cumple", "nc", "sin_evaluar", "libre_libreta"):
                d["trabajaron"] += 1
                d["por_evaluar"] += cod == "sin_evaluar"
            elif cod == "libre":
                d["libres"] += 1
            elif cod == "pendiente":
                d["por_llegar"] += 1
            elif cod in ("justificado", "proporcion", "pierde"):
                m = matrix.get(i) or matrix.get(str(i)) or {}
                j = (r.get("justif") or {}).get(f)
                nombre = str(tipos.get(str(j)) or j or (m.get(f) or {}).get("estado") or "Justificado").replace("_", " ").capitalize()
                d["otros"][nombre] = d["otros"].get(nombre, 0) + 1
        dias.append(d)
        f = _mas(f, 1)
    return dias
