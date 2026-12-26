"""
Application Lifecycle Events
Manejo de eventos de startup y shutdown con Sync Scheduler
"""

from contextlib import asynccontextmanager
from datetime import datetime
from typing import TYPE_CHECKING
import asyncio
from fastapi import FastAPI
from loguru import logger
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from .database import db
from .config import settings
from backend.repositories.configuracion import ConfiguracionRepository
from backend.services.configuracion_service import ConfiguracionService
from .startup_manager import startup_manager
import backend.services.asistencia_service as asis_svc

if TYPE_CHECKING:
    from backend.services.empleado_service import EmpleadoService

# Scheduler global
scheduler = AsyncIOScheduler()

# Estados de un día que todavía no tiene su resultado definitivo: el arranque los vuelve a calcular (el día de hoy en
# curso y el que espera marcas o la libreta). Un día con cualquier otro estado ya está calculado y el arranque no lo toca.
ESTADOS_POR_DEFINIR = ('PENDIENTE', 'EN_CURSO')


async def _recalcular_hoy_si_cambio_el_calculo(asist_service):
    """Si cambió el código que calcula (huella distinta a la guardada), recalcula una vez el día de hoy de quienes tienen
    marcas hoy, sin forzar: respeta lo validado o rechazado a mano y lo cerrado (decisión del dueño, 23-11-2026). Si la
    huella es la misma, no hace nada."""
    try:
        from backend.services.huella_calculo import CLAVE_AJUSTE, huella
        from backend.services.quantum_matrix_engine import _get_now_local
        actual = huella()
        guardada = await db.fetch_one("SELECT valor FROM ajustes WHERE clave = ?", (CLAVE_AJUSTE,))
        if guardada and guardada["valor"] == actual:
            logger.info("🔄 [Startup] El cálculo no cambió: el día de hoy no se recalcula.")
            return
        hoy = _get_now_local().strftime("%Y-%m-%d")
        if guardada:
            filas = await db.fetch_all("SELECT DISTINCT empleado_id FROM logs_raw WHERE fecha_hora LIKE ?", (hoy + "%",))
            ids = {r["empleado_id"] for r in filas}
            n = await asist_service.procesar_dia(hoy, force=False, empleado_ids=ids) if ids else 0
            logger.success(f"✅ [Startup] Cambió el cálculo: se recalculó hoy ({hoy}) a {n} personas con marcas.")
        # La primera vez solo se guarda la huella: no hay con qué comparar
        await db.execute(
            "INSERT OR IGNORE INTO ajustes (clave, valor, descripcion) VALUES (?, ?, ?)",
            (CLAVE_AJUSTE, actual, "Huella del código que calcula la asistencia (la pone el sistema al arrancar; no se edita)"))
        await db.execute("UPDATE ajustes SET valor = ?, updated_at = CURRENT_TIMESTAMP WHERE clave = ?", (actual, CLAVE_AJUSTE))
    except Exception as e:
        logger.warning(f"⚠️ [Startup] No se pudo revisar la huella del cálculo: {e}")


async def _recalcular_periodo_activo():
    """
    Completa al arrancar los días del período activo que no tienen resultado o que siguen por definir.

    La tabla `asistencias` guarda el resultado calculado de cada día: si el servidor estuvo apagado varios días, los días
    nuevos no tienen registro y la grilla mostraría inasistencias incorrectas. Esta función corre en segundo plano (no
    bloquea la pantalla). Un día que ya tiene su resultado no se vuelve a calcular aquí (orden del dueño, 04-11-2026):
    desde el 30-09-2026 se recalculaban todos con force y cada subida reescribía días ya revisados y decididos con las
    reglas del momento. Un día ya calculado se recalcula cuando cambia algo suyo: marcas nuevas (el cron de ayer y hoy),
    guardar un horario o un ajuste, correr una regla, justificar o editar.
    """
    try:
        from datetime import timedelta
        from backend.services.asistencia_service import AsistenciaService
        from backend.repositories.asistencia import AsistenciaRepository

        logger.info("🔄 [Startup] Iniciando recálculo automático del período activo...")

        # Determinar rango activo: desde el día después del último cierre hasta hoy
        hoy = datetime.now().date()
        fecha_inicio = None
        fecha_fin = hoy

        try:
            # Leer día de cierre configurable (por defecto 25 si no hay ajuste)
            try:
                row_dc = await db.fetch_one("SELECT valor FROM ajustes WHERE clave = 'dia_cierre_rrhh'")
                dia_inicio_periodo = (int(row_dc["valor"]) if row_dc else 25) + 1
            except Exception:
                dia_inicio_periodo = 26

            ultimo_cierre = await db.fetch_one(
                "SELECT fecha_fin FROM periodos_rrhh WHERE estado='cerrado' ORDER BY fecha_fin DESC LIMIT 1"
            )
            if ultimo_cierre and ultimo_cierre["fecha_fin"]:
                from datetime import date
                last_fin = datetime.strptime(ultimo_cierre["fecha_fin"], "%Y-%m-%d").date()
                fecha_inicio = last_fin + timedelta(days=1)
            else:
                # Sin cierres previos: usar inicio del mes pasado basado en dia configurado
                fecha_inicio = hoy.replace(day=1) - timedelta(days=1)
                fecha_inicio = fecha_inicio.replace(day=dia_inicio_periodo)
        except Exception:
            # Fallback usando día de inicio estándar
            fecha_inicio = hoy.replace(day=1) - timedelta(days=1)
            try:
                row_dc2 = await db.fetch_one("SELECT valor FROM ajustes WHERE clave = 'dia_cierre_rrhh'")
                d = (int(row_dc2["valor"]) if row_dc2 else 25) + 1
            except Exception:
                d = 26
            fecha_inicio = fecha_inicio.replace(day=d)

        if fecha_inicio > fecha_fin:
            logger.info("🔄 [Startup] Período activo vacío — sin días a recalcular.")
            return

        asist_repo = AsistenciaRepository(db)
        asist_service = AsistenciaService(asist_repo)

        # Solo el período abierto: un día cerrado nunca se vuelve a calcular (orden del dueño, 27-10-2026; antes se
        # recalculaba y guardaba el último día cerrado en cada arranque y cambiaba días ya pagados). El turno de noche
        # que cruza al primer día abierto no lo necesita: ese día hereda las marcas que el día cerrado ya consumió.
        dias_a_recalc = []
        cur = fecha_inicio
        while cur <= fecha_fin:
            f_s = cur.strftime("%Y-%m-%d")
            if f_s not in dias_a_recalc:
                dias_a_recalc.append(f_s)
            cur += timedelta(days=1)

        logger.info(f"🔄 [Startup] Revisando {len(dias_a_recalc)} días ({fecha_inicio} → {fecha_fin}): se completan los que faltan o siguen por definir...")

        completados = 0
        for fecha_str in dias_a_recalc:
            try:
                # Quien ya tiene el día calculado (estado definitivo) no se vuelve a calcular; sin force: también se respeta
                # lo validado o rechazado a mano
                filas = await db.fetch_all(
                    "SELECT empleado_id FROM asistencias WHERE fecha = ? AND estado IS NOT NULL AND estado NOT IN (?, ?)",
                    (fecha_str, *ESTADOS_POR_DEFINIR),
                )
                ya_calculados = {r['empleado_id'] for r in filas}
                completados += await asist_service.procesar_dia(fecha_str, force=False, omitir_ids=ya_calculados) or 0
                # Pausa breve para no saturar el WAL durante el arranque
                await asyncio.sleep(0.05)
            except Exception as e:
                logger.warning(f"⚠️ [Startup] Error recalculando {fecha_str}: {e}")

        logger.success(f"✅ [Startup] Recálculo automático completado: {len(dias_a_recalc)} días revisados, "
                       f"{completados} resultados calculados (faltaban o seguían por definir).")
        await _recalcular_hoy_si_cambio_el_calculo(asist_service)

    except Exception as e:
        logger.error(f"❌ [Startup] Error en recálculo automático del período activo: {e}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Context manager para lifecycle events de FastAPI.
    """
    # ============================================
    # STARTUP
    # ============================================
    startup_manager.update(5, "Preparando la aplicación…")
    logger.info("=" * 60)
    logger.info(f"🚀 Iniciando {settings.APP_NAME}")
    logger.info("=" * 60)
    
    try:
        # Garantizar instancia única del servidor para evitar bloqueos de base de datos
        from backend.core.sys_utils import ensure_single_instance
        ensure_single_instance()

        # 1. Conectar a Database PostgreSQL
        startup_manager.update(10, "Conectando con la base de datos…")
        await db.connect()
        logger.success("Database PostgreSQL conectada")

        # DEFINICIÓN DE TAREAS DE FONDO
        async def finish_startup():
            _t_start = datetime.now()
            try:
                # 2. Warmup
                startup_manager.update(25, "Preparando los datos…")
                _t = datetime.now()
                try:
                    await db.fetch_all("SELECT COUNT(*) FROM empleados")
                    logger.info(f"⏱️ Warmup DB: {(datetime.now()-_t).total_seconds():.2f}s")
                except Exception as warmup_err:
                    logger.warning(f"⚠️ [Startup] Warmup DB falló (no crítico): {warmup_err}")

                # 3. Inicializar Esquemas
                startup_manager.update(40, "Revisando usuarios y permisos…")
                _t = datetime.now()
                from backend.repositories.turno import TurnoRepository
                from backend.repositories.empleado import EmpleadoRepository
                from backend.repositories.seguridad import SeguridadRepository

                seguridad_repo = SeguridadRepository(db)
                emp_repo = EmpleadoRepository(db)
                config_repo = ConfiguracionRepository(db)
                turno_repo = TurnoRepository(db)

                await seguridad_repo.init_tables()
                logger.info(f"⏱️ seguridad init_tables: {(datetime.now()-_t).total_seconds():.2f}s")

                startup_manager.update(60, "Cargando las personas…")
                _t = datetime.now()
                await emp_repo.create_table()
                logger.info(f"⏱️ empleado create_table: {(datetime.now()-_t).total_seconds():.2f}s")

                startup_manager.update(80, "Cargando turnos, ajustes y feriados…")
                _t = datetime.now()
                from backend.services.calendario_service import CalendarioService
                cal_service = CalendarioService()
                
                await config_repo.init_tables()
                await turno_repo.init_tables()
                # Lista de bonos por persona con las reglas del cálculo (una sola vez, etapa B6 del plan de bonos)
                try:
                    from backend.services.configuracion_service import ConfiguracionService as _CS
                    await _CS(config_repo).rehacer_asignaciones_una_vez()
                except Exception as e_asig:
                    logger.error(f"❌ No se pudo rehacer la lista de bonos por persona: {e_asig}")
                
                # Inicializar tablas de beneficios de productos propios
                from backend.repositories.productos_4 import Productos4Repository
                productos4_repo = Productos4Repository()
                await productos4_repo.init_tables()
                
                # Inicializar tablas de Portería
                from backend.repositories.porteria import PorteriaRepository
                porteria_repo = PorteriaRepository(db)
                await porteria_repo.init_tables()
                
                # Inicializar tablas de Flota Aguacol
                from backend.repositories.flota import FlotaRepository
                flota_repo = FlotaRepository(db)
                await flota_repo.init_tables()

                # Ubicaciones de clientes aprendidas de las paradas del camión (libreta art. 25)
                from backend.repositories.entrega_ubicaciones import EntregaUbicacionesRepository
                await EntregaUbicacionesRepository(db).init_tables()

                # Inicializar Reglas de marcaciones (la semilla nunca pisa lo editado)
                # y cargar en memoria las reglas ENCENDIDAS antes de cualquier recálculo:
                # con todas apagadas, el motor se comporta exactamente igual que antes.
                from backend.repositories.reglas_marcas import ReglasMarcasRepository
                from backend.services.reglas_marcas_runtime import cargar as cargar_reglas_marcas
                reglas_repo = ReglasMarcasRepository(db)
                await reglas_repo.init_tables()
                await cargar_reglas_marcas(db)

                # Cuadre del tramo: política por persona, excepciones por día y tolerancia (25-10-2026)
                from backend.repositories.cuadre import CuadreRepository
                await CuadreRepository(db).init_tables()
                from backend.repositories.cierres_reabiertos import CierresReabiertosRepository
                await CierresReabiertosRepository(db).init_tables()

                # Organigrama (02-12-2026): sus tablas y, solo si están vacías, la carga inicial del ejemplo
                try:
                    from backend.services.organigrama_service import OrganigramaService
                    await OrganigramaService(db).preparar()
                except Exception as e_org:
                    logger.error(f"❌ No se pudo preparar el organigrama: {e_org}")
                
                # (La «limpieza» de horas extra del arranque se quitó el 27-10-2026: recorría toda la historia, también días
                # cerrados, con un minuto fijo. Las horas extra las mantiene el cálculo de cada día.)

                # ── Rolling Window Sync de Feriados ──────────────────────────────
                # Garantiza año actual completo + 2 meses adelante.
                # Barato si ya están cargados (solo COUNT queries).
                # Solo hace upserts la primera vez que aparece un año nuevo.
                from datetime import date as _date
                rolling_result = await cal_service.sync_feriados_rolling()
                if rolling_result["synced_years"]:
                    logger.success(f"✅ [Startup] Feriados: años nuevos sincronizados {rolling_result['synced_years']}")
                else:
                    logger.info(f"☑️ [Startup] Feriados: ventana completa, sin sync necesario {rolling_result['already_ok']}")


                logger.info(f"⏱️ config+turno+calendario init_tables: {(datetime.now()-_t).total_seconds():.2f}s")

                await db.clear_schema_cache()

                logger.info("🐘 PostgreSQL listo.")

                startup_manager.update(100, "Abriendo el Inicio…", ready=True)
                total = (datetime.now() - _t_start).total_seconds()
                logger.success(f"✅ Servidor listo y optimizado (startup background: {total:.2f}s)")

                # Recalcular automáticamente el período activo para refrescar la tabla asistencias
                asyncio.create_task(_recalcular_periodo_activo())

                # 4. Iniciar Sincronización Automática
                if settings.SYNC_ENABLED:
                    logger.info(f"⏰ Iniciando Sync Scheduler (Intervalo: {settings.SYNC_INTERVAL_SECONDS}s)")
                    # Rolling Window de feriados — intervalo relativo al inicio del servidor.
                    # No usa hora fija: si el servidor arranca a las 2 PM, dispara cada 12h
                    # desde ese momento. Independiente de si hay usuarios conectados.
                    scheduler.add_job(
                        cal_service.sync_feriados_rolling,
                        'interval',
                        hours=12,
                        id='feriados_rolling',
                        replace_existing=True,
                        coalesce=True,
                        max_instances=1,
                        misfire_grace_time=300  # 5 min de tolerancia
                    )
                    # ── Purga semanal: logs_auditoria (retencion 12 meses) ────────────
                    async def _purgar_logs_auditoria():
                        try:
                            # La tabla guarda la fecha en created_at (auditoría del 15-11-2026: pedía una columna «fecha»
                            # que no existe y la purga fallaba todas las semanas)
                            result = await db.execute(
                                "DELETE FROM logs_auditoria WHERE created_at < date('now', '-12 months')"
                            )
                            logger.info("🗑️ [Purga] logs_auditoria: registros > 12 meses eliminados")
                        except Exception as purge_err:
                            logger.warning(f"⚠️ [Purga] logs_auditoria falló: {purge_err}")

                    scheduler.add_job(
                        _purgar_logs_auditoria,
                        'interval',
                        weeks=1,
                        id='purga_auditoria',
                        replace_existing=True,
                        coalesce=True,
                        max_instances=1,
                    )

                    # ── Limpieza semanal: _JOB_REGISTRY en memoria ───────────────────
                    async def _limpiar_job_registry():
                        try:
                            registry = asis_svc._JOB_REGISTRY
                            completados = [
                                k for k, v in registry.items()
                                if v.get('status') in ('completed', 'error')
                            ]
                            # Conservar solo los últimos 50 completados
                            a_borrar = completados[:-50] if len(completados) > 50 else []
                            for k in a_borrar:
                                del registry[k]
                            if a_borrar:
                                logger.info(f"🗑️ [Purga] _JOB_REGISTRY: {len(a_borrar)} jobs viejos eliminados, {len(registry)} quedan en memoria")
                        except Exception as jreg_err:
                            logger.warning(f"⚠️ [Purga] _JOB_REGISTRY falló: {jreg_err}")

                    scheduler.add_job(
                        _limpiar_job_registry,
                        'interval',
                        weeks=1,
                        id='purga_job_registry',
                        replace_existing=True,
                        coalesce=True,
                        max_instances=1,
                    )

                    # ── Purga mensual: logs_raw (retención 6 meses) ──────────────────
                    # logs_raw = marcaciones CRUDAS de BioAlba (datos intermedios).
                    # Las asistencias YA calculadas viven en la tabla 'asistencias'
                    # y NO se tocan. Solo se limpian los datos brutos del biométrico.
                    async def _purgar_logs_raw():
                        try:
                            cutoff = "date('now', '-6 months')"
                            result = await db.execute(
                                f"DELETE FROM logs_raw WHERE fecha_hora < {cutoff}"
                            )
                            logger.info("🗑️ [Purga] logs_raw: marcaciones crudas > 6 meses eliminadas (asistencias preservadas)")
                        except Exception as purge_err:
                            logger.warning(f"⚠️ [Purga] logs_raw falló: {purge_err}")

                    scheduler.add_job(
                        _purgar_logs_raw,
                        'interval',
                        days=30,          # Cada 30 días
                        id='purga_logs_raw',
                        replace_existing=True,
                        coalesce=True,
                        max_instances=1,
                    )

                    scheduler.start()
                    logger.success("✅ Sync Scheduler en ejecución (feriados_rolling + purgas)")



            except Exception as bg_err:
                logger.error(f"❌ Error en inicio background: {bg_err}")
                startup_manager.update(100, "Se abrió con un aviso", ready=True, error=str(bg_err))

        # FIX-CORRUPCION: finish_startup es BLOQUEANTE — el servidor NO acepta
        # requests hasta que TODAS las tablas estén creadas y sincronizadas.
        # Antes era background (create_task), lo que causaba race conditions:
        # - Requests llegaban antes de que las tablas existieran
        # - DDL (CREATE TABLE) corría en paralelo con queries de usuario
        # - El sync nativo competía con los CREATE TABLE
        await finish_startup()
        
        logger.info(f"🌐 API escuchando en {settings.API_HOST}:{settings.API_PORT}")
        logger.success("=" * 60)
        logger.success("✅ Servidor listo — todas las tablas creadas y sincronizadas")
        logger.success("=" * 60)
        
    except Exception as e:
        logger.error(f"❌ Error crítico en startup: {e}")
        startup_manager.update(0, "No se pudo arrancar", ready=False, error=str(e))
        raise
    
    # ============================================
    # YIELD - App está corriendo
    # ============================================
    yield
    
    # ============================================
    # SHUTDOWN
    # ============================================
    logger.info("=" * 60)
    logger.info("👋 Cerrando aplicación...")
    logger.info("=" * 60)
    
    try:
        # 1. Detener Sync Scheduler
        if scheduler.running:
            logger.info("⏰ Deteniendo Sync Scheduler (Immediate)...")
            scheduler.shutdown(wait=False)
            logger.success("✅ Sync Scheduler detenido")
        
        # 2. Cerrar conexión a DB
        logger.info("📊 Cerrando conexión a Database...")
        await db.disconnect()
        logger.success("✅ Conexión cerrada")
        
        # 3. Cerrar sesión HTTP BioAlba
        try:
            from backend.services.sync_service import _shared_scraper
            await _shared_scraper.close()
            logger.success("✅ Sesión BioAlba cerrada")
        except Exception as scraper_err:
            logger.warning(f"⚠️ [Shutdown] No se pudo cerrar sesión BioAlba (no crítico): {scraper_err}")
        
        # 4. Cleanup adicional
        logger.info("🧹 Cleanup completado")
        
        logger.success("=" * 60)
        logger.success("✅ Aplicación cerrada correctamente")
        logger.success("=" * 60)
        
    except Exception as e:
        logger.error(f"❌ Error durante shutdown: {e}")


