"""Organigrama (02-12-2026): las reglas que no necesitan la base, para poder probarlas solas.

Un cuadro es un cargo del sistema en un área, con de quién depende, a qué empresa atiende (o si es compartido entre
todas) y su ficha. Las personas, la dotación real y el horario no se escriben en el organigrama: salen de las fichas de
los trabajadores (cargo y área de cada uno, y su horario vigente).
"""
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

# Lienzo como el ejemplo de la persona dueña (03-12-2026): todos los cuadros miden lo mismo y cada nivel va en una fila,
# con la separación del ejemplo (245 px entre columnas, 235 px entre filas). Son medidas de dibujo, no reglas de negocio.
ANCHO_CUADRO, ALTO_CUADRO = 226, 196
PASO_X, PASO_Y = 245, 235
MARGEN_X, MARGEN_Y = 30, 15
# Colores de la franja superior de cada cuadro (los mismos del ejemplo); la pantalla tiene uno por cada nombre
TONOS = ("azul", "verde", "indigo", "ambar", "celeste", "naranjo", "violeta", "marino", "turquesa", "rosa", "lima", "gris")


def _norm(texto: Optional[str]) -> str:
    return " ".join(str(texto or "").upper().split())


def resolver_semilla(semilla: Dict[str, Any], cargos: Iterable[Dict[str, Any]], alias_cargos: Iterable[Dict[str, Any]],
                     areas: Iterable[Dict[str, Any]], alias_areas: Iterable[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Engancha cada cuadro de la carga inicial con el cargo y el área del sistema por su nombre (o por un alias: hay
    nombres cortados a 20 letras por BioAlba). Devuelve (cuadros con cargo_id y area_id, lo que no se encontró)."""
    id_cargo = {_norm(c["nombre"]): c["id"] for c in cargos}
    for a in alias_cargos:
        id_cargo.setdefault(_norm(a["alias"]), a["cargo_id"])
    id_area = {_norm(a["nombre"]): a["id"] for a in areas}
    for a in alias_areas:
        id_area.setdefault(_norm(a["alias"]), a["area_id"])
    listos, faltan = [], []
    for c in semilla.get("cuadros", []):
        cid, aid = id_cargo.get(_norm(c.get("cargo"))), id_area.get(_norm(c.get("area")))
        if cid is None or aid is None:
            faltan.append(f"{c.get('titulo')}: {'cargo «' + str(c.get('cargo')) + '»' if cid is None else ''}"
                          f"{' y ' if cid is None and aid is None else ''}{'área «' + str(c.get('area')) + '»' if aid is None else ''} no existe")
            continue
        listos.append(dict(c, cargo_id=cid, area_id=aid))
    claves = {c["clave"] for c in listos}
    for c in listos:
        if c.get("padre") and c["padre"] not in claves:
            faltan.append(f"{c['titulo']}: su jefe «{c['padre']}» no quedó en el organigrama")
            c["padre"] = None
    return listos, faltan


def forma_circulo(padres: Dict[int, Optional[int]], cuadro_id: int, nuevo_padre_id: Optional[int]) -> bool:
    """True si poner a `cuadro_id` bajo `nuevo_padre_id` haría que un cargo termine dependiendo de sí mismo.
    `padres` es {id del cuadro: id de su jefe}."""
    vistos: Set[int] = set()
    actual = nuevo_padre_id
    while actual is not None and actual not in vistos:
        if actual == cuadro_id:
            return True
        vistos.add(actual)
        actual = padres.get(actual)
    return False


def _hijos_ordenados(cuadros: List[Dict[str, Any]]) -> Dict[Optional[int], List[Dict[str, Any]]]:
    """{id del jefe (None = primer nivel): sus subordinados}. Entre hermanos manda dónde los dejó la persona en el lienzo
    (de izquierda a derecha); los que nunca se movieron van después, por su orden."""
    ids = {c["id"] for c in cuadros}
    hijos: Dict[Optional[int], List[Dict[str, Any]]] = {}
    for c in cuadros:
        p = c.get("padre_id")
        hijos.setdefault(p if p in ids and p != c["id"] else None, []).append(c)
    for lista in hijos.values():
        lista.sort(key=lambda c: (c.get("pos_x") is None, c.get("pos_x") or 0, c.get("orden") or 0, c["id"]))
    return hijos


Contorno = Dict[int, Tuple[float, float]]  # {fila (relativa): (x del primer cuadro, x del último)}


def _juntar(ramas: List[Tuple[Dict[int, float], Dict[int, int], Contorno]]) -> Tuple[Dict[int, float], Dict[int, int], Contorno, List[float]]:
    """Pone ramas una al lado de la otra, de izquierda a derecha. Cada rama se corre lo justo para que, en cada fila
    que comparte con las anteriores, quede a PASO_X del último cuadro de esa fila: así una fila de abajo puede usar el
    espacio que dejan arriba los cargos sin subordinados (como en el ejemplo). Devuelve también la x de cada cabeza."""
    xs: Dict[int, float] = {}
    filas: Dict[int, int] = {}
    contorno: Contorno = {}
    cabezas: List[float] = []
    for rx, rf, rc in ramas:
        comunes = [f for f in rc if f in contorno]
        corr = max(contorno[f][1] + PASO_X - rc[f][0] for f in comunes) if comunes else 0.0
        cabeza = next(i for i, f in rf.items() if f == 0)
        for i, x in rx.items():
            xs[i] = x + corr
        filas.update(rf)
        for f, (a, b) in rc.items():
            a, b = a + corr, b + corr
            contorno[f] = (min(contorno[f][0], a), max(contorno[f][1], b)) if f in contorno else (a, b)
        cabezas.append(xs[cabeza])
    return xs, filas, contorno, cabezas


def disponer(cuadros: List[Dict[str, Any]]) -> Dict[int, Tuple[float, float]]:
    """«Auto-alinear jerarquía»: cada nivel en una fila y cada jefe centrado sobre los que dependen de él, con la
    separación del ejemplo. Las ramas se juntan lo más posible sin taparse (ver _juntar). Devuelve {id: (x, y)}
    (esquina de arriba a la izquierda)."""
    hijos = _hijos_ordenados(cuadros)
    vistos: Set[int] = set()

    def armar(c: Dict[str, Any]) -> Tuple[Dict[int, float], Dict[int, int], Contorno]:
        vistos.add(c["id"])  # un dato con círculo no se queda dando vueltas
        ramas = [armar(h) for h in hijos.get(c["id"], []) if h["id"] not in vistos]
        if not ramas:
            return {c["id"]: 0.0}, {c["id"]: 0}, {0: (0.0, 0.0)}
        xs, filas, contorno, cabezas = _juntar(ramas)  # los subordinados, en la fila de abajo
        x = (cabezas[0] + cabezas[-1]) / 2
        xs[c["id"]] = x
        filas = {i: f + 1 for i, f in filas.items()}
        filas[c["id"]] = 0
        contorno = {f + 1: v for f, v in contorno.items()}
        contorno[0] = (x, x)
        return xs, filas, contorno

    ramas = [armar(r) for r in hijos.get(None, []) if r["id"] not in vistos]
    ramas += [armar(c) for c in cuadros if c["id"] not in vistos]  # lo que quedó fuera de todo árbol (datos rotos)
    if not ramas:
        return {}
    xs, filas, _, _ = _juntar(ramas)
    corr = MARGEN_X - min(xs.values())
    return {i: (x + corr, float(MARGEN_Y + filas[i] * PASO_Y)) for i, x in xs.items()}


def _choca(x: float, y: float, ocupados: Iterable[Tuple[float, float]]) -> bool:
    return any(abs(x - ox) < ANCHO_CUADRO and abs(y - oy) < ALTO_CUADRO for ox, oy in ocupados)


def posiciones(cuadros: List[Dict[str, Any]]) -> Dict[int, Tuple[float, float]]:
    """Dónde va cada cuadro en el lienzo. Los que la persona ya ubicó quedan donde los dejó. Si ninguno tiene lugar
    (la primera vez), se alinea todo. Uno nuevo va una fila más abajo que su jefe, corrido a la derecha hasta un
    lugar libre."""
    puestos = {c["id"]: (float(c["pos_x"]), float(c["pos_y"])) for c in cuadros
               if c.get("pos_x") is not None and c.get("pos_y") is not None}
    if not puestos:
        return disponer(cuadros)
    por_id = {c["id"]: c for c in cuadros}
    pendientes = [c for c in cuadros if c["id"] not in puestos]
    while pendientes:
        avance = False
        for c in list(pendientes):
            jefe = c.get("padre_id")
            if jefe in por_id and jefe not in puestos and any(p["id"] == jefe for p in pendientes):
                continue  # primero su jefe
            jx, jy = puestos.get(jefe, (float(MARGEN_X), float(MARGEN_Y - PASO_Y)))
            x, y = jx, jy + PASO_Y
            while _choca(x, y, puestos.values()):
                x += PASO_X
            puestos[c["id"]] = (x, y)
            pendientes.remove(c)
            avance = True
        if not avance:  # círculo en los datos: se ubica igual, sin esperar al jefe
            c = pendientes.pop(0)
            x, y = float(MARGEN_X), float(MARGEN_Y)
            while _choca(x, y, puestos.values()):
                x += PASO_X
            puestos[c["id"]] = (x, y)
    return puestos


def etiqueta_horario(nombre: Optional[str], tipo: Optional[str], horas: Any, art22: bool) -> str:
    """Cómo se muestra el horario vigente de una persona: «JJV Produccion · 42 h», «Tradicional Transporte · 180 h al mes»."""
    if art22:
        return "Art. 22 · sin horario"
    if not nombre:
        return "Sin horario asignado"
    t = _norm(tipo)
    try:
        h = int(float(horas)) if horas not in (None, "") else None
    except (TypeError, ValueError):
        h = None
    if h is None:
        return str(nombre).strip()
    return f"{str(nombre).strip()} · {h} h{' al mes' if 'BOLSA' in t or 'FLEXIBLE' in t else ''}"


def armar_vista(cuadros: List[Dict[str, Any]], personas: List[Dict[str, Any]],
                areas_visibles: Optional[Set[str]]) -> Dict[str, Any]:
    """Reparte a las personas activas en los cuadros (por cargo y área) y junta las que no están en ninguno («fuera»),
    por área y cargo. Si `areas_visibles` no es None, de las personas de otras áreas solo se da el número (como en el
    resto de la aplicación, cada usuario ve los nombres de sus áreas)."""
    por_cargo_area: Dict[Tuple[Any, Any], List[Dict[str, Any]]] = {}
    for p in personas:
        por_cargo_area.setdefault((p.get("cargo_id"), p.get("area_id")), []).append(p)

    def publica(p):
        ve = areas_visibles is None or p.get("area") in areas_visibles
        return {"nombre": p.get("nombre") if ve else None, "horario": p.get("horario"), "art22": bool(p.get("art22"))}

    usados = set()
    salida = []
    for c in cuadros:
        clave = (c.get("cargo_id"), c.get("area_id"))
        usados.add(clave)
        gente = sorted(por_cargo_area.get(clave, []), key=lambda x: _norm(x.get("nombre")))
        salida.append(dict(c, personas=[publica(p) for p in gente]))
    fuera = []
    for (cargo_id, area_id), gente in por_cargo_area.items():
        if (cargo_id, area_id) in usados or cargo_id is None:
            continue
        g0 = gente[0]
        fuera.append({"cargo_id": cargo_id, "area_id": area_id, "cargo": g0.get("cargo"), "area": g0.get("area"),
                      "art22": all(bool(p.get("art22")) for p in gente),
                      "personas": [publica(p) for p in sorted(gente, key=lambda x: _norm(x.get("nombre")))]})
    fuera.sort(key=lambda f: (_norm(f["area"]), _norm(f["cargo"])))
    return {"cuadros": salida, "fuera": fuera}
