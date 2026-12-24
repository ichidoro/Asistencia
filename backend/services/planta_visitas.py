"""
Camiones en la planta (casa matriz de Aguacol): a qué hora salen, a qué hora llegan del viaje y cuánto tiempo están adentro entre un viaje y otro.

Todo sale de la ruta GPS que entrega Nexacol (/api/reports/camiones-gps-ruta). Nexacol ya deja fuera lo que ocurre dentro de la planta y conserva solo dos puntos de borde, puestos en el
centro de la planta con la hora real: el último reporte antes de salir y el primero al volver. Acá se reconocen esos puntos y se arman las visitas. Funciones puras, con pruebas en
backend/tests/test_planta_visitas.py.
"""
from typing import Any, Dict, List, Optional

TOL_GRADOS = 2e-5          # Nexacol redondea a 5 decimales: un punto es "de borde" si cae en el centro de la planta con esta tolerancia
HUECO_DUDOSO = 10 * 60     # segundos sin reportar junto a un borde: la hora real pudo ser anterior o posterior


def _hm(s: Optional[float]) -> Optional[str]:
    if s is None:
        return None
    s = int(round(s))
    return f"{s // 3600:02d}:{(s % 3600) // 60:02d}"


def _es_borde(p: Dict[str, Any], planta: Dict[str, Any]) -> bool:
    return abs(float(p["la"]) - float(planta["la"])) < TOL_GRADOS and abs(float(p["lo"]) - float(planta["lo"])) < TOL_GRADOS


HUECO_SIN_SENAL = 25 * 60  # segundos sin ningún reporte del GPS fuera de la planta: se marca como «sin señal» (el 02-12-2026 toda la flota quedó sin reportes de 12:48 a 14:47)


def _seg(hms: Any) -> Optional[int]:
    try:
        h, m, *r = str(hms).split(":")
        return int(h) * 3600 + int(m) * 60 + (int(r[0]) if r else 0)
    except (ValueError, TypeError):
        return None


def huecos_sin_senal(puntos: List[Dict[str, Any]], planta: Dict[str, Any], minimo: int = HUECO_SIN_SENAL, paradas: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """
    Tramos del día sin ningún reporte del GPS por más de `minimo` segundos: [{desde_s, hasta_s, min}]. No cuenta el tiempo adentro de la planta (entre el punto de llegada y el de salida,
    donde Nexacol no entrega puntos a propósito). Una llegada que viene después de un hueco no es la hora real: el camión pudo entrar mucho antes.
    `paradas` ({desde, hasta} "HH:MM:SS"): un camión detenido no reporta puntos, así que el tiempo cubierto por una parada NO es falta de señal (TCKT42 16-12-2026: paradas de 3 h 39 min
    y 1 h 15 min salían como «sin señal»). Solo queda como hueco lo que sobra fuera de las paradas y supera `minimo`.
    """
    pts = sorted((p for p in puntos if isinstance(p.get("s"), (int, float))), key=lambda p: p["s"])
    tiene_planta = "la" in planta and "lo" in planta
    borde = [tiene_planta and _es_borde(p, planta) for p in pts]
    stops = sorted((a, b) for a, b in ((_seg(x.get("desde")), _seg(x.get("hasta"))) for x in (paradas or [])) if a is not None and b is not None and b > a)
    out: List[Dict[str, Any]] = []
    for i in range(1, len(pts)):
        d, h = pts[i - 1]["s"], pts[i]["s"]
        if h - d <= minimo or (borde[i - 1] and borde[i]):
            continue
        trozos, ini = [], d
        for a, b in stops:
            if b <= ini or a >= h:
                continue
            if a > ini:
                trozos.append((ini, a))
            ini = max(ini, b)
        if ini < h:
            trozos.append((ini, h))
        for a, b in trozos:
            if b - a > minimo:
                out.append({"desde_s": a, "hasta_s": b, "min": round((b - a) / 60)})
    return out


def visitas_planta(puntos: List[Dict[str, Any]], planta: Dict[str, Any], salidas_nexacol: Optional[int] = None) -> Dict[str, Any]:
    """
    Visitas a la planta de un camión en un día. `puntos`: los de Nexacol ({s, t, la, lo, v}), `planta`: {la, lo}, `salidas_nexacol`: cuántas salidas contó Nexacol (para detectar un día dudoso).
    Devuelve {visitas, viajes, incierto, motivo}. Cada visita: {llega, sale, llega_s, sale_s, adentro_min, hueco_llega, hueco_sale}; llega=None si el día empezó adentro y sale=None si terminó adentro.
    Cada viaje: {sale, llega, sale_s, llega_s, min}: de una salida a la llegada siguiente.
    """
    pts = sorted((p for p in puntos if isinstance(p.get("s"), (int, float))), key=lambda p: p["s"])
    n = len(pts)
    borde = [_es_borde(p, planta) for p in pts]
    # Rachas de puntos de borde consecutivos: cada una es una visita a la planta
    rachas: List[List[int]] = []
    i = 0
    while i < n:
        if not borde[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and borde[j + 1]:
            j += 1
        rachas.append([i, j])
        i = j + 1

    def hueco(a: int, b: int) -> int:
        return int(pts[b]["s"] - pts[a]["s"]) if 0 <= a < n and 0 <= b < n else 0

    visitas: List[Dict[str, Any]] = []
    for a, b in rachas:
        if b > a:
            llega, sale = pts[a], pts[b]              # dos o más bordes: el primero es la llegada y el último la salida
        elif a == 0:
            llega, sale = None, pts[a]                # el día empieza adentro: solo hay salida
        elif b == n - 1:
            llega, sale = pts[a], None                # el día termina adentro: solo hay llegada
        else:
            llega = sale = pts[a]                     # un solo reporte adentro: llegó y salió en el mismo reporte (estadía menor que el intervalo de reporte)
        hl = hueco(a - 1, a) if llega is not None and a > 0 else 0
        hs = hueco(b, b + 1) if sale is not None and b < n - 1 else 0
        visitas.append({
            "llega": _hm(llega["s"]) if llega else None, "sale": _hm(sale["s"]) if sale else None,
            "llega_s": llega["s"] if llega else None, "sale_s": sale["s"] if sale else None,
            "adentro_min": round((sale["s"] - llega["s"]) / 60) if llega and sale else None,
            "hueco_llega": hl, "hueco_sale": hs,
        })
    viajes: List[Dict[str, Any]] = []
    for k in range(len(visitas) - 1):
        s, l = visitas[k]["sale_s"], visitas[k + 1]["llega_s"]
        if s is not None and l is not None:
            viajes.append({"sale": _hm(s), "llega": _hm(l), "sale_s": s, "llega_s": l, "min": round((l - s) / 60)})
    # Contraste con Nexacol: cuenta una salida cada vez que el camión sale de la planta, salvo si su primer reporte del día ya era el de salida (ese caso no se puede distinguir
    # desde acá: si el día empezó adentro con un solo reporte Nexacol no lo cuenta, y si había reportes antes sí). Por eso se aceptan las dos cuentas.
    sales = sum(1 for v in visitas if v["sale_s"] is not None)
    empieza_con_salida = bool(visitas and visitas[0]["llega_s"] is None)
    incierto, motivo = False, ""
    if salidas_nexacol is not None and sales != salidas_nexacol and not (empieza_con_salida and sales - 1 == salidas_nexacol):
        incierto, motivo = True, f"El recorrido muestra {sales} salidas y Nexacol contó {salidas_nexacol}"
    elif any(v["hueco_llega"] > HUECO_DUDOSO or v["hueco_sale"] > HUECO_DUDOSO for v in visitas):
        motivo = "Hay un hueco de más de 10 minutos sin reporte junto a una llegada o salida: la hora puede variar"
    return {"visitas": visitas, "viajes": viajes, "incierto": incierto, "motivo": motivo}


def _pct(valores: List[float], q: float) -> Optional[float]:
    if not valores:
        return None
    v = sorted(valores)
    k = (len(v) - 1) * q
    f = int(k)
    c = min(f + 1, len(v) - 1)
    return v[f] + (v[c] - v[f]) * (k - f)


def estadisticas(valores: List[float]) -> Dict[str, Any]:
    """Cantidad, promedio, mediana, P90, mínimo y máximo (None si no hay valores)."""
    if not valores:
        return {"n": 0, "prom": None, "mediana": None, "p90": None, "min": None, "max": None}
    return {"n": len(valores), "prom": sum(valores) / len(valores), "mediana": _pct(valores, 0.5), "p90": _pct(valores, 0.9), "min": min(valores), "max": max(valores)}


def registro_dia(patente: str, fecha: str, ruta: Dict[str, Any]) -> Dict[str, Any]:
    """
    Resumen de un camión en un día a partir de lo que entrega Nexacol (/camiones-gps-ruta): primera salida, última llegada, viajes, estadías en planta y los indicadores del GPS
    (km, velocidad máxima, paradas, ralentí). `ruta` es la respuesta completa de Nexacol.
    """
    pts = ruta.get("puntos") or []
    cm = ruta.get("casaMatriz") or {}
    res = ruta.get("resumen") or {}
    paradas = res.get("paradas") or []
    base: Dict[str, Any] = {
        "fecha": fecha, "patente": patente, "hay_datos": bool(pts), "todo_el_dia": bool(cm.get("todoElDia")), "origen": ruta.get("origen"),
        "km": res.get("km"), "vel_max": res.get("velMax"), "min_mov": res.get("minMovimiento"), "min_total": res.get("minTotal"),
        "gps_primero": res.get("primero"), "gps_ultimo": res.get("ultimo"), "dentro_min": cm.get("dentroMin"),
        "paradas_n": len(paradas), "paradas_min": sum(int(x.get("min") or 0) for x in paradas), "ralenti_min": sum(int(x.get("ralentiMin") or 0) for x in paradas),
        "salida": None, "salida_s": None, "llegada": None, "llegada_s": None, "viajes": [], "estadias": [], "n_viajes": 0, "fuera_min": 0,
        "incierto": False, "motivo": "", "visitas": [],
    }
    if not pts or "la" not in cm or "lo" not in cm:
        return base
    r = visitas_planta(pts, cm, cm.get("salidas"))
    vs = r["visitas"]
    sale = next((v for v in vs if v["sale_s"] is not None), None)
    llega = next((v for v in reversed(vs) if v["llega_s"] is not None), None)
    base.update({
        "visitas": vs, "viajes": r["viajes"], "incierto": r["incierto"], "motivo": r["motivo"],
        "salida": sale["sale"] if sale else None, "salida_s": sale["sale_s"] if sale else None,
        "llegada": llega["llega"] if llega else None, "llegada_s": llega["llega_s"] if llega else None,
        "n_viajes": len(r["viajes"]), "fuera_min": sum(x["min"] for x in r["viajes"]),
        # Estadía entre un viaje y el siguiente: tiempo adentro de las visitas que tienen llegada y salida (no cuenta la noche ni el último regreso)
        "estadias": [v["adentro_min"] for v in vs if v["adentro_min"] is not None and v["llega_s"] is not None and v["sale_s"] is not None],
    })
    return base


def libreta_del_dia(fila: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """De una fila de libreta_art25bis_dias: quién y a qué hora empezó y terminó su jornada (primer y último tramo de 15 min con actividad) y sus minutos."""
    if not fila:
        return None
    import json
    slots = fila.get("slots_96")
    if isinstance(slots, str):
        try:
            slots = json.loads(slots)
        except Exception:
            slots = []
    act = [i for i, x in enumerate(slots or []) if int(x or 0) > 0]
    return {
        "chofer": fila.get("chofer"), "inicio": _hm(act[0] * 900) if act else None, "fin": _hm((act[-1] + 1) * 900) if act else None, "inicio_s": act[0] * 900 if act else None,
        "fin_s": (act[-1] + 1) * 900 if act else None, "cond_min": fila.get("cond"), "espera_min": fila.get("espera"),
    }


def _h(s: Optional[float]) -> Optional[str]:
    return _hm(s) if s is not None else None


def resumen_camiones(dias: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Estadísticas por camión y del total sobre los días con dato y sin duda (los dudosos se listan pero no entran al promedio)."""
    def agr(lista: List[Dict[str, Any]]) -> Dict[str, Any]:
        ok = [d for d in lista if d["hay_datos"] and not d["incierto"] and not d["todo_el_dia"]]
        sal = estadisticas([d["salida_s"] for d in ok if d["salida_s"] is not None])
        lleg = estadisticas([d["llegada_s"] for d in ok if d["llegada_s"] is not None])
        fuera = estadisticas([d["fuera_min"] for d in ok if d["n_viajes"] > 0])
        est = estadisticas([e for d in ok for e in d["estadias"]])
        return {
            "dias": len(ok), "dias_dudosos": sum(1 for d in lista if d["incierto"]), "dias_sin_dato": sum(1 for d in lista if not d["hay_datos"]),
            "salida": {**sal, **{k + "_hm": _h(sal[k]) for k in ("prom", "mediana", "p90", "min", "max")}},
            "llegada": {**lleg, **{k + "_hm": _h(lleg[k]) for k in ("prom", "mediana", "p90", "min", "max")}},
            "fuera_min": fuera, "estadia_min": est,
            "viajes_por_dia": (sum(d["n_viajes"] for d in ok) / len(ok)) if ok else None,
            "km": estadisticas([float(d["km"]) for d in ok if d["km"] is not None]), "vel_max": estadisticas([float(d["vel_max"]) for d in ok if d["vel_max"] is not None]),
            "paradas_n": estadisticas([float(d["paradas_n"]) for d in ok]), "ralenti_min": estadisticas([float(d["ralenti_min"]) for d in ok]),
        }
    por: Dict[str, List[Dict[str, Any]]] = {}
    for d in dias:
        por.setdefault(d["patente"], []).append(d)
    # Cuántas salidas y llegadas caen en cada hora del día (para ver cuándo se concentran)
    sal_h = [0] * 24
    lleg_h = [0] * 24
    for d in dias:
        if d["hay_datos"] and not d["incierto"] and not d["todo_el_dia"]:
            for v in d["visitas"]:
                if v["sale_s"] is not None:
                    sal_h[int(v["sale_s"] // 3600) % 24] += 1
                if v["llega_s"] is not None:
                    lleg_h[int(v["llega_s"] // 3600) % 24] += 1
    return {"total": agr(dias), "camiones": {p: agr(l) for p, l in sorted(por.items())}, "salidas_por_hora": sal_h, "llegadas_por_hora": lleg_h}
