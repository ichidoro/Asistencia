"""Organigrama (02-12-2026): las reglas que no necesitan la base, para poder probarlas solas.

Un cuadro es un cargo del sistema en un área, con de quién depende, a qué empresa atiende (o si es compartido entre
todas) y su ficha. Las personas, la dotación real y el horario no se escriben en el organigrama: salen de las fichas de
los trabajadores (cargo y área de cada uno, y su horario vigente).
"""
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple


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
