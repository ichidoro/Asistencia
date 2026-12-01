"""
Cargo (labor) de cada persona en un período, para el filtro «Cargo» de Control de Asistencia (pedido de la persona dueña,
01-12-2026). La grilla, la lista de empleados y el Excel se acotan a quienes tuvieron ese cargo algún día del período.

- Con historial de cargos (cambio de labor con fecha), valen los tramos que tocan el período: quien cambió de labor a
  mitad de período aparece al filtrar por cualquiera de sus dos cargos, porque trabajó días en cada uno.
- Sin tramos en el período, vale el cargo de la ficha.
"""
from typing import Any, Dict, Iterable, List, Optional, Set

from backend.repositories.empleado import EmpleadoRepository


async def cargos_en_periodo(db, empleado_ids: Iterable[int], desde: Optional[str], hasta: Optional[str]) -> Dict[int, Set[int]]:
    """Los cargos que tuvo cada persona en [desde, hasta]."""
    ids = sorted({int(i) for i in empleado_ids if i is not None})
    if not ids:
        return {}
    ph = ",".join("?" * len(ids))
    fichas = await db.fetch_all(f"SELECT id, cargo_id FROM empleados WHERE id IN ({ph})", tuple(ids))
    tramos = await EmpleadoRepository(db).get_tramos_cargo(ids, desde, hasta) if desde and hasta else {}
    out: Dict[int, Set[int]] = {}
    for f in fichas:
        cargos = {int(t["cargo_id"]) for t in tramos.get(f["id"], []) if t.get("cargo_id")}
        if not cargos and f["cargo_id"]:
            cargos = {int(f["cargo_id"])}
        out[f["id"]] = cargos
    return out


def con_cargo(personas: List[Dict[str, Any]], cargos: Dict[int, Set[int]], cargo_id: int) -> List[Dict[str, Any]]:
    """Solo las personas que tuvieron ese cargo en el período (mismo orden)."""
    return [p for p in personas if int(cargo_id) in cargos.get(p["id"], set())]


async def lista_de_cargos(db, cargos: Dict[int, Set[int]]) -> List[Dict[str, Any]]:
    """Los cargos que aparecen, con su nombre y en orden alfabético, para el selector del filtro. Un cargo de
    Artículo 22 (excluido de asistencia) no va: sus personas no salen en la grilla."""
    ids = sorted({c for cs in cargos.values() for c in cs})
    if not ids:
        return []
    ph = ",".join("?" * len(ids))
    filas = await db.fetch_all(
        f"SELECT id, nombre FROM cargos WHERE id IN ({ph}) AND (excluido_asistencia = 0 OR excluido_asistencia IS NULL)", tuple(ids))
    return sorted(({"id": f["id"], "nombre": f["nombre"]} for f in filas if f["nombre"]), key=lambda c: str(c["nombre"]).upper())
