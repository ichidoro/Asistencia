"""Organigrama (02-12-2026): ver pide «organigrama.ver»; cualquier cambio pide «organigrama.editar».
Los nombres de las personas se ven solo de las áreas de cada usuario (de las demás, solo cuántas son)."""
from typing import Any, Dict, List, Optional, Union

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel

from backend.core.database import Database, get_db
from backend.core.security import RequirePermission, SecurityContext
from backend.services.organigrama_service import OrganigramaError, OrganigramaService

router = APIRouter(prefix="/organigrama", tags=["Organigrama"])


class Ubicar(BaseModel):
    cargo_id: int
    area_id: Optional[int] = None
    titulo: str
    padre_id: Optional[int] = None
    empresa_id: Optional[int] = None
    compartido: bool = False
    dotacion_planificada: Optional[int] = None
    tono: Optional[str] = None
    mision: str = ""
    funciones: Union[str, List[str]] = ""
    requisitos: str = ""
    seguridad: str = ""
    indicadores: Union[str, List[str]] = ""


class Confirmar(BaseModel):
    que: str


class Lugar(BaseModel):
    id: int
    x: float
    y: float


def _quien(u: SecurityContext):
    return getattr(u, "user_id", None), (getattr(u, "username", None) or "Sistema")


@router.get("/")
async def ver_organigrama(db: Database = Depends(get_db),
                          current_user: SecurityContext = Depends(RequirePermission("organigrama.ver"))) -> Dict[str, Any]:
    return await OrganigramaService(db).vista(current_user.get_areas_filter())


@router.get("/aviso/")
async def aviso_de_la_campana(db: Database = Depends(get_db),
                              current_user: SecurityContext = Depends(RequirePermission("organigrama.ver"))) -> Dict[str, int]:
    """Cuántos cargos tienen personas fuera del organigrama (solo números). La campana lo muestra a quien puede ubicarlos."""
    return await OrganigramaService(db).aviso()


@router.get("/cuadros/{cuadro_id}/cambios/")
async def cambios_del_cuadro(cuadro_id: int, db: Database = Depends(get_db),
                             current_user: SecurityContext = Depends(RequirePermission("organigrama.ver"))):
    return await OrganigramaService(db).cambios(cuadro_id)


@router.post("/cuadros/", status_code=201)
async def ubicar_cuadro(datos: Ubicar, db: Database = Depends(get_db),
                        current_user: SecurityContext = Depends(RequirePermission("organigrama.editar"))):
    try:
        nuevo = await OrganigramaService(db).ubicar(datos.model_dump(), *_quien(current_user))
    except OrganigramaError as e:
        raise HTTPException(400, str(e))
    return {"id": nuevo}


@router.put("/cuadros/{cuadro_id}/")
async def actualizar_cuadro(cuadro_id: int, datos: Dict[str, Any] = Body(...), db: Database = Depends(get_db),
                            current_user: SecurityContext = Depends(RequirePermission("organigrama.editar"))):
    try:
        await OrganigramaService(db).actualizar(cuadro_id, datos, *_quien(current_user))
    except (OrganigramaError, ValueError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/cuadros/{cuadro_id}/confirmar/")
async def confirmar_cuadro(cuadro_id: int, datos: Confirmar, db: Database = Depends(get_db),
                           current_user: SecurityContext = Depends(RequirePermission("organigrama.editar"))):
    try:
        await OrganigramaService(db).confirmar(cuadro_id, datos.que, *_quien(current_user))
    except OrganigramaError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.put("/lugares/")
async def guardar_lugares(lugares: List[Lugar], db: Database = Depends(get_db),
                          current_user: SecurityContext = Depends(RequirePermission("organigrama.editar"))):
    """Dónde quedó cada cuadro al soltarlo en el lienzo."""
    try:
        await OrganigramaService(db).guardar_lugares([l.model_dump() for l in lugares])
    except OrganigramaError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}


@router.post("/auto-alinear/")
async def auto_alinear(db: Database = Depends(get_db),
                       current_user: SecurityContext = Depends(RequirePermission("organigrama.editar"))):
    await OrganigramaService(db).auto_alinear(*_quien(current_user))
    return {"ok": True}


@router.delete("/cuadros/{cuadro_id}/")
async def quitar_cuadro(cuadro_id: int, db: Database = Depends(get_db),
                        current_user: SecurityContext = Depends(RequirePermission("organigrama.editar"))):
    try:
        await OrganigramaService(db).quitar(cuadro_id, *_quien(current_user))
    except OrganigramaError as e:
        raise HTTPException(400, str(e))
    return {"ok": True}
