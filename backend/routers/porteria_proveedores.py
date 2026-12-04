"""
Router Ingreso de Proveedores — Portería
Lista de proveedores del ERP (vía Nexacol), registro de llegada y salida, vista del día e historial por día.
"""
import re
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from loguru import logger

from backend.core.config import settings
from backend.core.database import Database, get_db
from backend.core.security import RequirePermission, SecurityContext, get_current_user
from backend.repositories.porteria_proveedores import PorteriaProveedoresRepository
from backend.routers.visitas import _limpiar_rut, _validar_rut
from backend.services import proveedores_nexacol
from backend.services.deshacer_porteria import permiso_deshacer, segundos_para_deshacer

router = APIRouter(prefix="/porteria-proveedores", tags=["Ingreso de Proveedores"])

CHILE_TZ = ZoneInfo(settings.TIMEZONE)
DIAS_PLANTA_ABIERTA = 14     # una llegada sin salida se sigue mostrando como «en planta» hasta 14 días
MAX_DIAS_HISTORIAL = 93
FECHA_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MOTIVOS = ("Descarga", "Retiro", "Servicio o contratistas", "Servicio", "Reunión", "Otro")   # «Servicio» queda por las pantallas con la versión anterior


def _ahora() -> datetime:
    """Hora de Chile con el cambio de horario (nunca UTC fijo)."""
    return datetime.now(CHILE_TZ).replace(tzinfo=None)


async def _repo(db: Database) -> PorteriaProveedoresRepository:
    repo = PorteriaProveedoresRepository(db)
    await repo.init_tables()
    return repo


def _texto(valor: Any, largo: int) -> str:
    return re.sub(r"\s+", " ", str(valor or "")).strip()[:largo]


MAX_DOCUMENTOS = 20


def _documentos(valor: Any) -> str:
    """Guías o facturas de una llegada: una sola o varias (lista, o texto separado por coma, punto y coma o salto de línea). Sin repetidas, en el orden en que se anotaron."""
    crudo = valor if isinstance(valor, list) else re.split(r"[,;\n]+", str(valor or ""))
    vistos, salida = set(), []
    for d in crudo:
        t = _texto(d, 40)
        if t and t.upper() not in vistos:
            vistos.add(t.upper())
            salida.append(t)
    return ", ".join(salida[:MAX_DOCUMENTOS])


def _fecha_valida(x: Optional[str], nombre: str) -> Optional[str]:
    if x is None or x == "":
        return None
    if not FECHA_RE.match(x):
        raise HTTPException(status_code=400, detail=f"La fecha «{nombre}» no es válida.")
    try:
        datetime.strptime(x, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=400, detail=f"La fecha «{nombre}» no existe.")
    return x


def _juntar(movs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Une la llegada (E) y la salida (S) de cada visita en una sola tarjeta."""
    por_grupo: Dict[str, Dict[str, Any]] = {}
    for m in movs:
        g = por_grupo.get(m["grupo"])
        if m["tipo_marca"] == "E":
            if g is None:
                por_grupo[m["grupo"]] = g = {
                    "grupo": m["grupo"], "proveedor_id": m["proveedor_id"], "nombre": m["nombre"], "rut": m["rut"],
                    "chofer_nombre": m["chofer_nombre"], "chofer_rut": m["chofer_rut"], "patente": m["patente"],
                    "documento": m["documento"], "motivo": m["motivo"], "observaciones": m["observaciones"],
                    "fecha": m["fecha"], "hora_llegada": m["hora"], "fecha_salida": None, "hora_salida": None,
                    "registrado_por": m["registrado_por_nombre"],
                }
        elif g is not None:
            g["fecha_salida"], g["hora_salida"] = m["fecha"], m["hora"]
    for g in por_grupo.values():
        g["estado"] = "salio" if g["hora_salida"] else "en_planta"
        g["minutos"] = _minutos(g)
    return list(por_grupo.values())


def _minutos(g: Dict[str, Any]) -> Optional[int]:
    """Minutos entre la llegada y la salida (solo si ya salió)."""
    if not g.get("hora_salida"):
        return None
    ini = datetime.strptime(f"{g['fecha']} {g['hora_llegada'][:8]}", "%Y-%m-%d %H:%M:%S")
    fin = datetime.strptime(f"{g['fecha_salida']} {g['hora_salida'][:8]}", "%Y-%m-%d %H:%M:%S")
    return max(0, int((fin - ini).total_seconds() // 60))


@router.get("/lista/")
async def lista_proveedores(
    current_user: SecurityContext = Depends(get_current_user),
    _perm=Depends(RequirePermission("porteria.proveedores")),
):
    """Proveedores habilitados del ERP. Si Nexacol no responde, `origen` lo dice y la pantalla deja escribirlo a mano."""
    return await proveedores_nexacol.listar()


@router.post("/llegada/")
async def registrar_llegada(
    data: Dict[str, Any],
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(get_current_user),
    _perm=Depends(RequirePermission("porteria.proveedores")),
):
    nombre = _texto(data.get("nombre"), 120)
    chofer = _texto(data.get("chofer_nombre"), 80)
    if not nombre:
        raise HTTPException(status_code=400, detail="Indique el proveedor.")
    if not chofer:
        raise HTTPException(status_code=400, detail="Indique el nombre del conductor.")
    chofer_rut = ""
    if _texto(data.get("chofer_rut"), 20):
        chofer_rut = _limpiar_rut(_texto(data.get("chofer_rut"), 20))
        if not _validar_rut(chofer_rut):
            raise HTTPException(status_code=400, detail="El RUT del conductor no es válido.")
    elif not data.get("chofer_sin_rut"):
        raise HTTPException(status_code=400, detail="Indique el RUT del conductor, o marque «Conductor extranjero o sin RUT».")
    patente = re.sub(r"[^A-Z0-9]", "", _texto(data.get("patente"), 12).upper())
    motivo = _texto(data.get("motivo"), 30)
    if motivo and motivo not in MOTIVOS:
        raise HTTPException(status_code=400, detail="El motivo no es válido.")
    ahora = _ahora()
    grupo = uuid.uuid4().hex[:12]
    repo = await _repo(db)
    nuevo_id = await repo.registrar((
        grupo, "E", _texto(data.get("proveedor_id"), 40), nombre, _texto(data.get("rut"), 20), chofer, chofer_rut, patente,
        _documentos(data.get("documento")), motivo, _texto(data.get("observaciones"), 300),
        ahora.strftime("%Y-%m-%d"), ahora.strftime("%H:%M:%S"),
        getattr(current_user, "user_id", None), getattr(current_user, "nombre_completo", None) or getattr(current_user, "username", "Sistema"),
    ))
    logger.info(f"[PROVEEDOR] LLEGADA: {nombre} | {chofer} | {patente}")
    return {"ok": True, "grupo": grupo, "hora": ahora.strftime("%H:%M:%S"),
            "deshacer": permiso_deshacer("proveedor", nuevo_id, await segundos_para_deshacer(db))}


@router.post("/salida/")
async def registrar_salida(
    data: Dict[str, Any],
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(get_current_user),
    _perm=Depends(RequirePermission("porteria.proveedores")),
):
    grupo = _texto(data.get("grupo"), 20)
    repo = await _repo(db)
    ll = await repo.get_llegada(grupo) if grupo else None
    if not ll:
        raise HTTPException(status_code=404, detail="No se encontró esa llegada.")
    if await repo.tiene_salida(grupo):
        raise HTTPException(status_code=409, detail="Esa salida ya estaba registrada.")
    ahora = _ahora()
    nuevo_id = await repo.registrar((
        grupo, "S", ll["proveedor_id"], ll["nombre"], ll["rut"], ll["chofer_nombre"], ll["chofer_rut"], ll["patente"],
        ll["documento"], ll["motivo"], "", ahora.strftime("%Y-%m-%d"), ahora.strftime("%H:%M:%S"),
        getattr(current_user, "user_id", None), getattr(current_user, "nombre_completo", None) or getattr(current_user, "username", "Sistema"),
    ))
    logger.info(f"[PROVEEDOR] SALIDA: {ll['nombre']} | {ll['patente']}")
    return {"ok": True, "hora": ahora.strftime("%H:%M:%S"),
            "deshacer": permiso_deshacer("proveedor", nuevo_id, await segundos_para_deshacer(db))}


@router.get("/dia/")
async def dia(
    fecha: Optional[str] = Query(None),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(get_current_user),
    _perm=Depends(RequirePermission("porteria.proveedores")),
):
    """Llegadas del día (por defecto hoy). Hoy suma además los vehículos de días anteriores que siguen sin salida."""
    hoy = _ahora().strftime("%Y-%m-%d")
    fecha = _fecha_valida(fecha, "día") or hoy
    repo = await _repo(db)
    llegadas = _juntar(await repo.movimientos(fecha, fecha))
    # una salida de hoy de una llegada de ayer no abre tarjeta nueva: la llegada queda en su día
    llegadas = [g for g in llegadas if g["fecha"] == fecha]
    if fecha == hoy:
        desde = (_ahora() - timedelta(days=DIAS_PLANTA_ABIERTA)).strftime("%Y-%m-%d")
        previas = await repo.abiertas_antes_de(hoy, desde)
        for g in _juntar(await repo.movimientos_de_grupos(previas)):
            g["de_otro_dia"] = True
            llegadas.append(g)
    llegadas.sort(key=lambda g: g["fecha"] + g["hora_llegada"], reverse=True)
    llegadas.sort(key=lambda g: g["estado"] != "en_planta")   # los que siguen en planta primero (estable: conserva lo más reciente arriba)
    en_planta = sum(1 for g in llegadas if g["estado"] == "en_planta")
    return {"fecha": fecha, "hoy": hoy, "stats": {"total": len(llegadas), "en_planta": en_planta, "salieron": len(llegadas) - en_planta}, "llegadas": llegadas}


@router.get("/historial/")
async def historial(
    desde: Optional[str] = Query(None),
    hasta: Optional[str] = Query(None),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(get_current_user),
    _perm=Depends(RequirePermission("porteria.proveedores")),
):
    """Llegadas agrupadas por día, del más reciente al más antiguo. Por defecto los últimos 7 días."""
    hoy = _ahora()
    hasta = _fecha_valida(hasta, "hasta") or hoy.strftime("%Y-%m-%d")
    desde = _fecha_valida(desde, "desde") or (datetime.strptime(hasta, "%Y-%m-%d") - timedelta(days=6)).strftime("%Y-%m-%d")
    if desde > hasta:
        raise HTTPException(status_code=400, detail="La fecha «desde» es posterior a «hasta».")
    if (datetime.strptime(hasta, "%Y-%m-%d") - datetime.strptime(desde, "%Y-%m-%d")).days > MAX_DIAS_HISTORIAL:
        raise HTTPException(status_code=400, detail=f"Elija un rango de hasta {MAX_DIAS_HISTORIAL} días.")
    repo = await _repo(db)
    llegadas = [g for g in _juntar(await repo.movimientos(desde, hasta)) if desde <= g["fecha"] <= hasta]
    por_dia: Dict[str, List[Dict[str, Any]]] = {}
    for g in llegadas:
        por_dia.setdefault(g["fecha"], []).append(g)
    dias = [{"fecha": f, "total": len(v), "llegadas": sorted(v, key=lambda g: g["hora_llegada"], reverse=True)}
            for f, v in sorted(por_dia.items(), reverse=True)]
    return {"desde": desde, "hasta": hasta, "total": len(llegadas), "dias": dias}
