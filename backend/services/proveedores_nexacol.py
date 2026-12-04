"""
Lista de proveedores del ERP, leída de Nexacol (/api/reports/camiones-proveedores), para el ingreso de proveedores de Portería.
Se guarda en memoria una hora: si Nexacol no responde se usa la última copia buena, y si nunca respondió la pantalla deja
escribir el proveedor a mano (la portería no se detiene porque el ERP esté caído).
"""
import time
from typing import Any, Dict, List

from loguru import logger

from backend.services.gps_nexacol import GpsNexacolError, _get

VIGENCIA_SEG = 3600
_copia: Dict[str, Any] = {"hora": 0.0, "lista": []}


async def listar() -> Dict[str, Any]:
    """{proveedores: [{id, nombre, rut}], origen: 'nexacol' | 'copia' | 'sin_conexion', pendiente: bool}"""
    ahora = time.time()
    if _copia["lista"] and ahora - _copia["hora"] < VIGENCIA_SEG:
        return {"proveedores": _copia["lista"], "origen": "nexacol", "pendiente": False}
    try:
        data = await _get("/api/reports/camiones-proveedores", {}, permiso="Logística")
    except GpsNexacolError as e:
        logger.warning(f"[PROVEEDORES] Nexacol no entregó la lista: {e.mensaje}")
        if _copia["lista"]:
            return {"proveedores": _copia["lista"], "origen": "copia", "pendiente": False}
        return {"proveedores": [], "origen": "sin_conexion", "pendiente": False}
    lista: List[Dict[str, str]] = [
        {"id": str(p.get("id", "")), "nombre": str(p.get("nombre", "")).strip(), "rut": str(p.get("rut", "")).strip()}
        for p in (data.get("proveedores") or []) if str(p.get("nombre", "")).strip()
    ]
    if lista:
        _copia["hora"], _copia["lista"] = ahora, lista
    # pendiente: Nexacol aún no trae el maestro (el pipeline no ha corrido); no se guarda la lista vacía para volver a preguntar
    return {"proveedores": lista, "origen": "nexacol", "pendiente": bool(data.get("pendiente"))}
