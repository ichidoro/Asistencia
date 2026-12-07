from fastapi import APIRouter, Depends, Query, HTTPException, Body
from typing import Any, Dict, List, Optional
from pydantic import BaseModel

from backend.core.security import SecurityContext, RequirePermission, RequireAnyPermission
from backend.core.database import get_db, Database
from backend.services.productos_4_service import Productos4Service
from backend.repositories.productos_4 import Productos4Repository
from backend.repositories.empleado import EmpleadoRepository
from backend.repositories.seguridad import SeguridadRepository

router = APIRouter(
    prefix="/productos-4",
    tags=["4 Productos"]
)

# --- Modelos Pydantic ---

class ProductoSchema(BaseModel):
    codigo: int
    descripcion: str
    tipo: str
    marca: str
    unidad: str
    max_cantidad: int
    activo: Optional[bool] = True

class AsignacionGuardarRequest(BaseModel):
    empleado_id: int
    mes: int
    anio: int
    codigos: List[Optional[int]]
    observaciones: Optional[str] = ""

class EntregaGuardarRequest(BaseModel):
    empleado_id: int
    mes: int
    anio: int
    entregado: bool

class CicloRequest(BaseModel):
    fecha_inicio: str
    fecha_fin: str

class CiclosLoteRequest(BaseModel):
    desde_mes: int
    desde_anio: int
    hasta_mes: int
    hasta_anio: int
    modo: str  # «mes»: del 1 al último día; «tramo»: del día dia_desde (del mes anterior si es mayor) al día dia_hasta
    dia_desde: Optional[int] = None
    dia_hasta: Optional[int] = None
    ensayo: bool = True

class ReglasEntregaRequest(BaseModel):
    horas: Optional[Any] = None  # horas que dura la entrega después del último día programado
    sin_retirar: Optional[str] = None  # «pierde» o «despues»
    desde: Optional[str] = None  # «fin_evaluacion» o «primer_dia»

class DiasEntregaRequest(BaseModel):
    dias: List[Dict[str, Any]] = []  # [{area_id, fecha}]

class EntregasLoteRequest(BaseModel):
    desde_mes: int
    desde_anio: int
    hasta_mes: int
    hasta_anio: int
    patron: List[Dict[str, Any]] = []  # [{area_id, dias_semana: [0 lunes … 6 domingo]}]
    ensayo: bool = True

# Quien entra a la pantalla de 4 Productos (cualquiera de sus pestañas)
PERMISOS_DE_LA_PANTALLA = ["productos_4.asignar", "productos_4.consolidar", "productos_4.entregar", "productos_4.entregas", "productos_4.calendario"]

# --- Endpoints de Catálogo de Productos ---

async def _auditar(db: Database, current_user: SecurityContext, accion: str, detalle: str) -> None:
    """Deja el cambio en el registro de auditoría (módulo «4 Productos»)."""
    await SeguridadRepository(db).log_auditoria(current_user.user_id, current_user.username, accion, "4 Productos", detalle)


@router.get(
    "/productos",
    response_model=List[ProductoSchema],
    summary="Obtener catálogo de productos de elaboración propia"
)
async def listar_productos(
    incluir_inactivos: bool = Query(False, description="Incluir productos descontinuados"),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequireAnyPermission(PERMISOS_DE_LA_PANTALLA + ["productos_4.catalogo"]))
):
    try:
        repo = Productos4Repository()
        productos = await repo.get_all_productos(incluir_inactivos=incluir_inactivos)
        return productos
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error obteniendo productos: {str(e)}")

@router.post(
    "/productos",
    summary="Agregar un nuevo producto al catálogo"
)
async def crear_producto(
    prod: ProductoSchema = Body(...),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("productos_4.catalogo"))
):
    try:
        repo = Productos4Repository()
        # Verificar si ya existe
        existente = await repo.get_producto_by_codigo(prod.codigo)
        if existente:
            raise HTTPException(status_code=400, detail=f"Ya existe un producto con el código {prod.codigo}.")
            
        success = await repo.create_producto(
            codigo=prod.codigo,
            descripcion=prod.descripcion,
            tipo=prod.tipo,
            marca=prod.marca,
            unidad=prod.unidad,
            max_cantidad=prod.max_cantidad
        )
        if not success:
            raise HTTPException(status_code=500, detail="Fallo al insertar el producto en la base de datos.")
            
        # Registrar en auditoría
        await _auditar(db, current_user, "CREATE_PRODUCTO_PROPIO", f"Creado producto '{prod.descripcion}' (Código: {prod.codigo}) con límite de {prod.max_cantidad} unidades.")
        return {"success": True, "message": "Producto creado exitosamente."}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.put(
    "/productos/{codigo}",
    summary="Modificar un producto del catálogo"
)
async def editar_producto(
    codigo: int,
    prod: ProductoSchema = Body(...),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("productos_4.catalogo"))
):
    try:
        if codigo != prod.codigo:
            raise HTTPException(status_code=400, detail="El código de producto en la ruta no coincide con el cuerpo.")
            
        repo = Productos4Repository()
        existente = await repo.get_producto_by_codigo(codigo)
        if not existente:
            raise HTTPException(status_code=404, detail="El producto no existe en el catálogo.")
            
        success = await repo.update_producto(
            codigo=codigo,
            descripcion=prod.descripcion,
            tipo=prod.tipo,
            marca=prod.marca,
            unidad=prod.unidad,
            max_cantidad=prod.max_cantidad,
            activo=prod.activo
        )
        if not success:
            raise HTTPException(status_code=500, detail="Fallo al actualizar el producto en la base de datos.")
            
        # Registrar en auditoría
        await _auditar(db, current_user, "UPDATE_PRODUCTO_PROPIO", f"Modificado producto '{prod.descripcion}' (Código: {codigo}). Activo: {prod.activo}. Máximo: {prod.max_cantidad}.")
        return {"success": True, "message": "Producto modificado exitosamente."}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# --- Endpoints de Asignación, Evaluación, Consolidado y Entregas ---

@router.get(
    "/evaluacion",
    summary="Evaluar y listar el estado de calificación de todos los empleados en un periodo con RLS"
)
async def evaluar_periodo(
    mes: int = Query(..., description="Mes a evaluar (1-12)"),
    anio: int = Query(..., description="Año a evaluar"),
    area: Optional[str] = Query(None, description="Filtrar por área específica"),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("productos_4.asignar"))
):
    try:
        if not (1 <= mes <= 12):
            raise HTTPException(status_code=400, detail="El mes debe estar entre 1 y 12.")
            
        # RLS: Filtrar por áreas permitidas para el usuario logueado
        requested_areas = [area] if area else None
        areas_permitidas = current_user.filtrar_areas(requested_areas)
        
        # Si el usuario no tiene acceso a ninguna de las áreas solicitadas
        if areas_permitidas is not None and not areas_permitidas:
            return []
            
        service = Productos4Service()
        resultados = await service.evaluar_beneficio_empleados(mes, anio, areas=areas_permitidas)
        return resultados
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al evaluar periodo: {str(e)}")

@router.post(
    "/asignaciones",
    summary="Guardar selección de productos para un empleado calificado con RLS"
)
async def guardar_asignacion(
    req: AsignacionGuardarRequest = Body(...),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("productos_4.asignar"))
):
    try:
        # RLS: Verificar pertenencia del empleado a un área accesible por el usuario
        emp_row = await EmpleadoRepository(db).get_area_actual_para_permisos(req.empleado_id)
        
        if not emp_row:
            raise HTTPException(status_code=404, detail="Empleado no encontrado")
            
        area_nombre = emp_row["area_nombre"] or ""
        current_user.verificar_acceso_area(area_nombre, f"asignar productos al empleado ID: {req.empleado_id}")

        service = Productos4Service()
        success, message = await service.guardar_seleccion_productos(
            empleado_id=req.empleado_id,
            mes=req.mes,
            anio=req.anio,
            codigos=req.codigos,
            observaciones=req.observaciones,
            usuario_creador_id=current_user.user_id
        )
        if not success:
            raise HTTPException(status_code=400, detail=message)
            
        # Registrar en auditoría
        await _auditar(db, current_user, "ASSIGN_PRODUCTOS_PROPIOS", f"Asignados productos {req.codigos} al empleado ID: {req.empleado_id} para el periodo {req.anio}-{req.mes:02d}.")
        return {"success": True, "message": message}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get(
    "/consolidado",
    summary="Obtener reporte consolidado global de asignaciones del periodo (sin RLS)"
)
async def obtener_consolidado(
    mes: int = Query(..., description="Mes (1-12)"),
    anio: int = Query(..., description="Año"),
    area: Optional[str] = Query(None, description="Filtrar por área específica"),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("productos_4.consolidar"))
):
    try:
        if not (1 <= mes <= 12):
            raise HTTPException(status_code=400, detail="El mes debe estar entre 1 y 12.")
            
        # Sin RLS: Permitir filtrar por area si se pasa en query, pero sin limitar por RLS de usuario
        areas_filtro = [area] if area else None
            
        service = Productos4Service()
        consolidado = await service.get_consolidado_periodo(mes, anio, areas=areas_filtro)
        return consolidado
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al obtener consolidado: {str(e)}")

@router.get(
    "/entregas",
    summary="Obtener checklist global de entregas de productos propios para despacho (sin RLS)"
)
async def listar_entregas(
    mes: int = Query(..., description="Mes (1-12)"),
    anio: int = Query(..., description="Año"),
    area: Optional[str] = Query(None, description="Filtrar por área"),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("productos_4.entregar"))
):
    try:
        if not (1 <= mes <= 12):
            raise HTTPException(status_code=400, detail="El mes debe estar entre 1 y 12.")
            
        # Sin RLS: Listar todas las asignaciones a despachar para las áreas indicadas o todas
        areas_filtro = [area] if area else None
        
        service = Productos4Service()
        consolidado = await service.get_consolidado_periodo(mes, anio, areas=areas_filtro)
        # Devolver directamente la lista de detalles del consolidado ya que contiene el listado de empleados
        return consolidado.get("detalles", [])
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error al listar entregas: {str(e)}")

@router.post(
    "/entregar",
    summary="Registrar la entrega física del beneficio de productos propios (sin RLS)"
)
async def registrar_entrega(
    req: EntregaGuardarRequest = Body(...),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("productos_4.entregar"))
):
    try:
        service = Productos4Service()
        success, message = await service.marcar_entrega_producto(
            empleado_id=req.empleado_id,
            mes=req.mes,
            anio=req.anio,
            entregado=req.entregado,
            usuario_entrega_id=current_user.user_id
        )
        if not success:
            raise HTTPException(status_code=400, detail=message)
            
        # Registrar en auditoría
        accion = "DELIVER_PRODUCTOS_PROPIOS" if req.entregado else "REVERT_DELIVER_PRODUCTOS_PROPIOS"
        detalle = f"Marcada como entregada la asignación del empleado ID: {req.empleado_id} para {req.anio}-{req.mes:02d}." if req.entregado else f"Revertida a pendiente la entrega del empleado ID: {req.empleado_id} para {req.anio}-{req.mes:02d}."
        
        await _auditar(db, current_user, accion, detalle)
        return {"success": True, "message": message}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

class CierrePeriodoRequest(BaseModel):
    mes: int
    anio: int

@router.get(
    "/periodo/status",
    summary="Obtener el estado de asignación (abierto, cerrado, bloqueado) de un periodo"
)
async def get_periodo_status(
    mes: int = Query(..., description="Mes (1-12)"),
    anio: int = Query(..., description="Año"),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequireAnyPermission(PERMISOS_DE_LA_PANTALLA))
):
    try:
        if not (1 <= mes <= 12):
            raise HTTPException(status_code=400, detail="El mes debe estar entre 1 y 12.")

        service = Productos4Service()
        status_info = await service.get_period_status(mes, anio)
        return status_info
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# --- Calendario: el ciclo que se evalúa cada mes (04-12-2026) ---

@router.get("/mes-actual", summary="Mes con el que abre la pantalla: el del ciclo que incluye hoy")
async def get_mes_actual(
    current_user: SecurityContext = Depends(RequireAnyPermission(PERMISOS_DE_LA_PANTALLA))
):
    return await Productos4Service().mes_actual()

@router.get("/calendario", summary="Ciclo de evaluación de cada mes del año, su estado y los feriados")
async def get_calendario(
    anio: int = Query(..., description="Año"),
    current_user: SecurityContext = Depends(RequireAnyPermission(PERMISOS_DE_LA_PANTALLA))
):
    if not (2000 <= anio <= 2100):
        raise HTTPException(status_code=400, detail="Año fuera de rango.")
    datos = await Productos4Service().calendario(anio)
    datos["puede_programar"] = current_user.check_permission("productos_4.calendario")
    datos["puede_programar_entregas"] = current_user.check_permission("productos_4.entregas")
    return datos

@router.put("/ciclos/{anio}/{mes}", summary="Programar o cambiar el ciclo de evaluación de un mes")
async def put_ciclo(
    anio: int,
    mes: int,
    req: CicloRequest = Body(...),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("productos_4.calendario"))
):
    if not (1 <= mes <= 12):
        raise HTTPException(status_code=400, detail="El mes debe estar entre 1 y 12.")
    ok, msg = await Productos4Service().guardar_ciclo(mes, anio, req.fecha_inicio, req.fecha_fin, current_user.user_id)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    await _auditar(db, current_user, "CICLO_PRODUCTOS_4", msg)
    return {"success": True, "message": msg}

@router.delete("/ciclos/{anio}/{mes}", summary="Quitar el ciclo de un mes que todavía no empieza")
async def delete_ciclo(
    anio: int,
    mes: int,
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("productos_4.calendario"))
):
    if not (1 <= mes <= 12):
        raise HTTPException(status_code=400, detail="El mes debe estar entre 1 y 12.")
    ok, msg = await Productos4Service().quitar_ciclo(mes, anio)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    await _auditar(db, current_user, "QUITAR_CICLO_PRODUCTOS_4", msg)
    return {"success": True, "message": msg}

@router.post("/ciclos/lote", summary="Programar varios meses con el mismo tramo (con ensayo, solo dice qué haría)")
async def post_ciclos_lote(
    req: CiclosLoteRequest = Body(...),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("productos_4.calendario"))
):
    if not (1 <= req.desde_mes <= 12 and 1 <= req.hasta_mes <= 12):
        raise HTTPException(status_code=400, detail="El mes debe estar entre 1 y 12.")
    if req.modo not in ("mes", "tramo"):
        raise HTTPException(status_code=400, detail="Elija cómo se programa cada mes.")
    if req.modo == "tramo" and not all(d and 1 <= d <= 31 for d in (req.dia_desde, req.dia_hasta)):
        raise HTTPException(status_code=400, detail="Elija el día de inicio y el día de término (del 1 al 31).")
    try:
        res = await Productos4Service().ciclos_en_lote((req.desde_mes, req.desde_anio), (req.hasta_mes, req.hasta_anio),
                                                       req.modo, req.dia_desde, req.dia_hasta, current_user.user_id, req.ensayo)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if res["guardado"] and res["nuevos"]:
        detalle = "; ".join(f"{n['nombre']}: {n['inicio']} a {n['fin']}" for n in res["nuevos"])
        await _auditar(db, current_user, "CICLOS_PRODUCTOS_4", f"Programados {len(res['nuevos'])} ciclos de 4 Productos: {detalle}.")
    return res

# --- Entregas por área (04-12-2026, parte 2): reglas de entrega y días de cada área ---

@router.put("/entregas/reglas", summary="Reglas de entrega: horas después del último día, quien no retiró y desde cuándo")
async def put_reglas_entrega(
    req: ReglasEntregaRequest = Body(...),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("productos_4.entregas"))
):
    ok, msg = await Productos4Service().guardar_reglas_entrega(req.horas, req.sin_retirar, req.desde)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    await _auditar(db, current_user, "REGLAS_ENTREGA_PRODUCTOS_4", msg)
    return {"success": True, "message": msg}

@router.put("/entregas/dias/{anio}/{mes}", summary="Días de entrega de cada área para lo de un mes")
async def put_dias_entrega(
    anio: int,
    mes: int,
    req: DiasEntregaRequest = Body(...),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("productos_4.entregas"))
):
    if not (1 <= mes <= 12):
        raise HTTPException(status_code=400, detail="El mes debe estar entre 1 y 12.")
    try:
        ok, msg = await Productos4Service().guardar_dias_entrega(mes, anio, req.dias, current_user.user_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    nombres = {a["id"]: a["nombre"] for a in await Productos4Repository().get_areas()}
    dias = "; ".join(sorted(f"{nombres.get(int(d['area_id']), d['area_id'])} {str(d['fecha'])[:10]}" for d in req.dias))
    await _auditar(db, current_user, "DIAS_ENTREGA_PRODUCTOS_4", f"{msg} {dias}".strip())
    return {"success": True, "message": msg}

@router.post("/entregas/dias/lote", summary="Días de entrega de varios meses con el mismo patrón por área (con ensayo, solo dice qué haría)")
async def post_dias_entrega_lote(
    req: EntregasLoteRequest = Body(...),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("productos_4.entregas"))
):
    if not (1 <= req.desde_mes <= 12 and 1 <= req.hasta_mes <= 12):
        raise HTTPException(status_code=400, detail="El mes debe estar entre 1 y 12.")
    try:
        res = await Productos4Service().entregas_en_lote((req.desde_mes, req.desde_anio), (req.hasta_mes, req.hasta_anio),
                                                         req.patron, current_user.user_id, req.ensayo)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if res["guardado"] and res["nuevos"]:
        detalle = "; ".join(f"{n['nombre']}: " + ", ".join(f"{d['area']} {d['fecha']}" for d in n["dias"]) for n in res["nuevos"])
        await _auditar(db, current_user, "DIAS_ENTREGA_LOTE_PRODUCTOS_4",
                       f"Días de entrega de {len(res['nuevos'])} meses de 4 Productos: {detalle}.")
    return res

@router.post(
    "/periodo/cerrar",
    summary="Cerrar el período actual para impedir nuevas asignaciones"
)
async def api_cerrar_periodo(
    req: CierrePeriodoRequest = Body(...),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("productos_4.asignar"))
):
    try:
        if not (1 <= req.mes <= 12):
            raise HTTPException(status_code=400, detail="El mes debe estar entre 1 y 12.")
            
        service = Productos4Service()
        success, message = await service.cerrar_periodo(req.mes, req.anio, current_user.user_id)
        if not success:
            raise HTTPException(status_code=400, detail=message)
            
        # Registrar en auditoría
        await _auditar(db, current_user, "CLOSE_PERIOD_PRODUCTOS_4", f"Cerrado período de asignación de productos propios para {req.anio}-{req.mes:02d}.")
        return {"success": True, "message": message}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.post(
    "/periodo/reabrir",
    summary="Reabrir un período de asignación previamente cerrado (Súper Administrador / Bypass)"
)
async def api_reabrir_periodo(
    req: CierrePeriodoRequest = Body(...),
    db: Database = Depends(get_db),
    current_user: SecurityContext = Depends(RequirePermission("productos_4.catalogo"))  # Quien edita catálogo puede reabrir
):
    try:
        if not (1 <= req.mes <= 12):
            raise HTTPException(status_code=400, detail="El mes debe estar entre 1 y 12.")
            
        service = Productos4Service()
        success, message = await service.reabrir_periodo(req.mes, req.anio)
        if not success:
            raise HTTPException(status_code=400, detail=message)
            
        # Registrar en auditoría
        await _auditar(db, current_user, "REOPEN_PERIOD_PRODUCTOS_4", f"Reabierto período de asignación de productos propios para {req.anio}-{req.mes:02d}.")
        return {"success": True, "message": message}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

