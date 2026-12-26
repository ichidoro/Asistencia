from fastapi import APIRouter, Depends, Query, HTTPException, Body
from backend.core.security import SecurityContext, RequirePermission
from backend.core.database import get_db, Database
from backend.services.cierre_corregido import guardar_antes_de_reabrir
from backend.services.cierre_service import CierreService
from backend.repositories.asistencia import AsistenciaRepository
from backend.repositories.configuracion import ConfiguracionRepository
from backend.repositories.seguridad import SeguridadRepository
from pydantic import BaseModel
from datetime import datetime
from loguru import logger

router = APIRouter(
    prefix="/cierre",
    tags=["Cierre"]
)

async def fechas_del_periodo(db: Database, fecha_inicio: str, fecha_fin: str) -> tuple:
    """Siempre las fechas del período configurado (dueño, 26-11-2026): si hay un período en Configuración que empieza ese
    día, el cierre, su revisión y sus informes usan su fecha de fin, aunque la pantalla envíe otra (un PDF de diciembre
    salió «al 26-12» con el período configurado hasta el domingo 27-12 y le faltó la quinta semana del Fill Rate). Sin
    período configurado con ese inicio, se usan las fechas recibidas."""
    p = await ConfiguracionRepository(db).periodo_rrhh_que_empieza(fecha_inicio)
    fin = str(p["fecha_fin"])[:10] if p and p.get("fecha_fin") else ""
    if fin and fin != fecha_fin:
        logger.info(f"Cierre: se usa el fin del período configurado {fin} en vez de {fecha_fin} (inicio {fecha_inicio})")
        return fecha_inicio, fin
    return fecha_inicio, fecha_fin


class EjecutarCierreRequest(BaseModel):
    fecha_inicio: str
    fecha_fin: str
    area: str
    aceptar_inasistencias: bool = False

@router.get(
    "/pre-evaluacion",
    summary="Evaluar condiciones para cerrar un mes"
)
async def evaluar_cierre(
    fecha_inicio: str = Query(..., description="Fecha inicio (YYYY-MM-DD)"),
    fecha_fin: str = Query(..., description="Fecha fin (YYYY-MM-DD)"),
    area: str = Query(..., description="Área a evaluar"),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("marcaciones.cierre_periodo"))
):
    try:
        if not area or area == 'Todas' or area.strip() == '':
            raise HTTPException(status_code=400, detail="Debe seleccionar un área específica.")
            
        fecha_inicio, fecha_fin = await fechas_del_periodo(db, fecha_inicio, fecha_fin)
        d_ini = datetime.strptime(fecha_inicio, "%Y-%m-%d")
        d_fin = datetime.strptime(fecha_fin, "%Y-%m-%d")
        diff_days = (d_fin - d_ini).days + 1
        if diff_days > 35:
            raise HTTPException(status_code=400, detail="El rango seleccionado no puede superar los 35 días.")

        service = CierreService(db)
        if not current_user.check_area_access(area):
            raise HTTPException(status_code=403, detail="No tienes permisos sobre esta área.")
        resultado = await service.evaluar_cierre(fecha_inicio, fecha_fin, area)
        return resultado
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.post(
    "/ejecutar",
    summary="Sellar el periodo"
)
async def ejecutar_cierre(
    req: EjecutarCierreRequest = Body(...),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("marcaciones.cierre_periodo"))
):
    try:
        if not req.area or req.area == 'Todas' or req.area.strip() == '':
            raise HTTPException(status_code=400, detail="Debe seleccionar un área específica.")
            
        req.fecha_inicio, req.fecha_fin = await fechas_del_periodo(db, req.fecha_inicio, req.fecha_fin)
        d_ini = datetime.strptime(req.fecha_inicio, "%Y-%m-%d")
        d_fin = datetime.strptime(req.fecha_fin, "%Y-%m-%d")
        diff_days = (d_fin - d_ini).days + 1
        if diff_days > 35:
            raise HTTPException(status_code=400, detail="El rango seleccionado no puede superar los 35 días.")

        service = CierreService(db)
        if not current_user.check_area_access(req.area):
            raise HTTPException(status_code=403, detail="No tienes permisos sobre esta área.")
        user_dict = {
            "id": current_user.user_id,
            "username": current_user.username,
            "rol_global": 1 if current_user.alcance_global else 0
        }
        res = await service.ejecutar_cierre(
            fecha_inicio=req.fecha_inicio,
            fecha_fin=req.fecha_fin,
            area=req.area,
            aceptar_inasistencias=req.aceptar_inasistencias,
            user=user_dict
        )
        return res
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.delete(
    "/{cierre_id}",
    summary="Reabrir un periodo cerrado (Solo Super Admin)"
)
async def reabrir_cierre(
    cierre_id: int,
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("marcaciones.cierre_periodo"))
):
    try:
        if not current_user.alcance_global:
            raise HTTPException(status_code=403, detail="Operación exclusiva para Administradores Generales (Super Admin).")
            
        service = CierreService(db)
        # Verificar que el cierre exista
        cierre = await AsistenciaRepository(db).get_cierre_by_id(cierre_id)
        if not cierre:
            raise HTTPException(status_code=404, detail="Registro de cierre no encontrado.")

        # Se reabre un período a la vez (decisión de la persona dueña, 18-11-2026). Otra área del mismo período sí
        # se puede reabrir: la reapertura es por área.
        otro = await ConfiguracionRepository(db).get_otro_periodo_reabierto(
            cierre['fecha_inicio'], cierre['fecha_fin'], datetime.now().strftime("%Y-%m-%d"))
        if otro:
            raise HTTPException(
                status_code=409,
                detail=f"El período {otro['mes_cierre']} ya está abierto. Ciérralo antes de reabrir otro período.")

        # Antes de borrarlo se guarda cómo quedó: el próximo cierre sale como «Corregido», con el antes y el ahora de cada
        # persona (dueño, 26-12-2026). Sin eso no se reabre, porque después ya no se puede recuperar.
        if cierre.get('area'):
            try:
                await guardar_antes_de_reabrir(db, cierre, current_user.username)
            except Exception as e_foto:
                logger.error(f"❌ Reapertura del cierre {cierre_id} detenida: no se pudo guardar cómo estaba: {e_foto}")
                raise HTTPException(
                    status_code=500,
                    detail="No se pudo guardar cómo quedó el cierre anterior, así que no se reabrió. No cambió nada: inténtelo de nuevo.")

        # Registrar en auditoría
        await SeguridadRepository(db).log_auditoria(
            current_user.user_id,
            current_user.username,
            "REAPERTURA_PERIODO",
            "Cierre",
            f"Período reabierto (eliminado cierre id {cierre_id}): {cierre['fecha_inicio']} a {cierre['fecha_fin']} para área '{cierre['area']}'."
        )
        
        # Eliminar el registro de cierre
        await AsistenciaRepository(db).eliminar_cierre(cierre_id)
        
        # También actualizar el estado en periodos_rrhh de vuelta a 'abierto' y marcarlo como vigente
        try:
            await ConfiguracionRepository(db).reabrir_periodo_rrhh(cierre['fecha_inicio'], cierre['fecha_fin'])
            logger.info(f"✨ periodos_rrhh actualizado a 'abierto' y marcado como Vigente para el rango {cierre['fecha_inicio']} a {cierre['fecha_fin']} (Reapertura)")
        except Exception as e_open_rrhh:
            logger.warning(f"⚠️ No se pudo actualizar el estado/vigencia en periodos_rrhh tras reapertura: {e_open_rrhh}")

        return {"success": True, "message": "Periodo reabierto exitosamente."}
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def _validar_informe(fecha_inicio: str, fecha_fin: str, area: str, current_user: SecurityContext):
    if not area or area == 'Todas' or area.strip() == '':
        raise HTTPException(status_code=400, detail="Debe seleccionar un área específica.")
    d_ini = datetime.strptime(fecha_inicio, "%Y-%m-%d")
    d_fin = datetime.strptime(fecha_fin, "%Y-%m-%d")
    if (d_fin - d_ini).days + 1 > 35:
        raise HTTPException(status_code=400, detail="El rango seleccionado no puede superar los 35 días.")
    if not current_user.check_area_access(area):
        raise HTTPException(status_code=403, detail="No tienes permisos sobre esta área.")


@router.get(
    "/informe-pdf",
    summary="Qué informes de cierre tiene el área (preinforme si aún no se cierra)"
)
async def informe_pdf(
    fecha_inicio: str = Query(..., description="Fecha inicio (YYYY-MM-DD)"),
    fecha_fin: str = Query(..., description="Fecha fin (YYYY-MM-DD)"),
    area: str = Query(..., description="Área"),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("marcaciones.cierre_periodo"))
):
    """La lista de informes del área, uno por tipo de horario (sin dibujarlos): el navegador descarga cada uno desde
    /informe-pdf/archivo. Con el área cerrada en ese tramo es el informe definitivo; si no, el preinforme."""
    from backend.repositories.asistencia import AsistenciaRepository
    from backend.services.asistencia_service import AsistenciaService
    from backend.services.informe_cierre_pdf import informes_del_area
    try:
        fecha_inicio, fecha_fin = await fechas_del_periodo(db, fecha_inicio, fecha_fin)
        _validar_informe(fecha_inicio, fecha_fin, area, current_user)
        res = await informes_del_area(db, AsistenciaService(AsistenciaRepository(db)), fecha_inicio, fecha_fin, area,
                                      solo_lista=True)
        return {"preinforme": res["preinforme"],
                "archivos": [{"tipo": a["tipo"], "filename": a["filename"], "titulo": a["titulo"]} for a in res["archivos"]]}
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error al preparar el informe de cierre en PDF: {e}")
        raise HTTPException(status_code=500, detail="No se pudo generar el informe de cierre.")


@router.get(
    "/informe-pdf/archivo",
    summary="Descarga un informe de cierre en PDF (un tipo de horario del área)"
)
async def informe_pdf_archivo(
    fecha_inicio: str = Query(..., description="Fecha inicio (YYYY-MM-DD)"),
    fecha_fin: str = Query(..., description="Fecha fin (YYYY-MM-DD)"),
    area: str = Query(..., description="Área"),
    tipo: str = Query(..., description="CICLO o BOLSA"),
    ver: bool = Query(False, description="true: para mostrarlo dentro de la aplicación (visor) en vez de descargarlo"),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("marcaciones.cierre_periodo"))
):
    """El PDF como archivo adjunto (igual que el Excel): el navegador lo descarga directo. Con ver=true va «inline»,
    para el visor de la aplicación (botón Preinforme → Ver en la aplicación, 21-11-2026)."""
    from fastapi.responses import Response
    from backend.repositories.asistencia import AsistenciaRepository
    from backend.services.asistencia_service import AsistenciaService
    from backend.services.informe_cierre_pdf import informes_del_area
    try:
        fecha_inicio, fecha_fin = await fechas_del_periodo(db, fecha_inicio, fecha_fin)
        _validar_informe(fecha_inicio, fecha_fin, area, current_user)
        if tipo not in ('CICLO', 'BOLSA'):
            raise HTTPException(status_code=400, detail="Tipo de horario no válido.")
        res = await informes_del_area(db, AsistenciaService(AsistenciaRepository(db)), fecha_inicio, fecha_fin, area, tipo=tipo)
        if not res["archivos"]:
            raise HTTPException(status_code=404, detail="El área no tiene personas de ese tipo de horario en el tramo.")
        a = res["archivos"][0]
        return Response(content=a["content"], media_type="application/pdf",
                        headers={"Content-Disposition": f'{"inline" if ver else "attachment"}; filename="{a["filename"]}"'})
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error al generar el informe de cierre en PDF: {e}")
        raise HTTPException(status_code=500, detail="No se pudo generar el informe de cierre.")


@router.get(
    "/resumen",
    summary="Resumen ejecutivo del área antes de sellar (balance de horas por tipo de horario)"
)
async def resumen_cierre(
    fecha_inicio: str = Query(..., description="Fecha inicio (YYYY-MM-DD)"),
    fecha_fin: str = Query(..., description="Fecha fin (YYYY-MM-DD)"),
    area: str = Query(..., description="Área"),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("marcaciones.cierre_periodo"))
):
    """Las mismas cifras del informe PDF, en un balance que parte de las horas totales y termina en lo que se carga."""
    from backend.repositories.asistencia import AsistenciaRepository
    from backend.services.asistencia_service import AsistenciaService
    from backend.services.informe_cierre_pdf import resumen_y_correccion
    try:
        fecha_inicio, fecha_fin = await fechas_del_periodo(db, fecha_inicio, fecha_fin)
        _validar_informe(fecha_inicio, fecha_fin, area, current_user)
        return await resumen_y_correccion(db, AsistenciaService(AsistenciaRepository(db)), fecha_inicio, fecha_fin, area)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error al preparar el resumen de cierre: {e}")
        raise HTTPException(status_code=500, detail="No se pudo preparar el resumen del cierre.")
