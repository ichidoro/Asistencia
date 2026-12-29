from datetime import date, timedelta
from typing import List, Dict, Any, Optional
from loguru import logger
from backend.repositories.configuracion import ConfiguracionRepository
from backend.repositories.empleado import EmpleadoRepository
from backend.schemas.bono import BonoCreate, BonoResponse, BonoAsignacionCreate
from backend.schemas.justificacion import JustificacionTipoCreate, JustificacionCreate
from backend.schemas.periodo_rrhh import PeriodoRRHHCreate
from backend.services.notification_service import NotificationService

class ConfiguracionService:
    def __init__(self, repository: ConfiguracionRepository, notification_service: Optional[NotificationService] = None):
        self.repository = repository
        self.notification_service = notification_service

    async def initialize(self):
        """Inicializar tablas si no existen"""
        await self.repository.init_tables()

    # --- EFECTO DE LAS JUSTIFICACIONES EN LOS BONOS (etapa B3a del plan de bonos) ---
    @staticmethod
    def _faltan(ids_esperados, dados, que: str):
        from fastapi import HTTPException
        faltan = sorted(set(ids_esperados) - set(int(k) for k in (dados or {})))
        if faltan:
            raise HTTPException(status_code=400, detail=f"Falta elegir el efecto en {len(faltan)} {que}.")

    async def _validar_efectos_bono(self, bono: BonoCreate, creando: bool, bono_id: Optional[int] = None):
        from fastapi import HTTPException
        if creando and not bono.efecto_inasistencia:
            raise HTTPException(status_code=400, detail="Falta elegir qué hace una inasistencia sin justificar con el bono.")
        if creando or bono.efectos is not None:
            self._faltan(await self.repository.get_ids_tipos_justificacion(), bono.efectos, "justificaciones")
        # Un beneficio en especie (4 Productos) se recibe o no: no se puede «descontar en proporción» (etapa B3d)
        tipo = bono.tipo or ((await self.repository.get_tipos_de_bonos()).get(bono_id) if bono_id else None) or 'pesos'
        if tipo == 'beneficio' and (bono.efecto_inasistencia == 'proporcion' or 'proporcion' in (bono.efectos or {}).values()):
            raise HTTPException(status_code=400, detail="Un beneficio en especie no se descuenta en proporción: se recibe o no.")

    async def _guardar_efectos_bono(self, bono_id: int, bono: BonoCreate):
        if bono.efecto_inasistencia:
            await self.repository.set_efecto_inasistencia(bono_id, bono.efecto_inasistencia)
        if bono.efectos is not None:
            await self.repository.set_efectos_de_bono(bono_id, bono.efectos)

    # --- BONOS ---
    async def create_bono(self, bono: BonoCreate) -> int:
        await self._validar_efectos_bono(bono, creando=True)
        bono_id = await self.repository.create_bono(bono)
        if bono_id:
            await self._guardar_efectos_bono(bono_id, bono)
            # Persistir relación area_bonos si se proporcionaron area_ids
            if bono.area_ids:
                try:
                    ops = [("INSERT OR IGNORE INTO area_bonos (area_id, bono_id) VALUES (?, ?)", (aid, bono_id)) for aid in bono.area_ids]
                    await self.repository.db.execute_batch(ops)
                    logger.info(f"Bono {bono_id} asignado a {len(bono.area_ids)} áreas")
                except Exception as e:
                    logger.error(f"Error asignando áreas al bono: {e}")

            if bono.activo:
                # Trigger: Recalcular para TODOS los empleados activos
                try:
                    emp_repo = EmpleadoRepository(self.repository.db)
                    empleados = await emp_repo.get_all(limit=1000, activo=True)
                    
                    logger.info(f"Trigger create_bono: Recalculando asignaciones para {len(empleados)} empleados...")
                    for emp in empleados:
                        await self.recalculate_assignments(emp)
                    logger.success("Trigger create_bono: Recálculo masivo completado.")
                    
                except Exception as e:
                    logger.error(f"Error en trigger create_bono: {e}")
        return bono_id

    async def update_bono(self, bono_id: int, bono: BonoCreate) -> bool:
        await self._validar_efectos_bono(bono, creando=False, bono_id=bono_id)
        updated = await self.repository.update_bono(bono_id, bono)
        if updated:
            await self._guardar_efectos_bono(bono_id, bono)
            # Sincronizar relación area_bonos si se proporcionaron area_ids
            if bono.area_ids is not None:
                try:
                    ops = [("DELETE FROM area_bonos WHERE bono_id = ?", (bono_id,))]
                    ops += [("INSERT OR IGNORE INTO area_bonos (area_id, bono_id) VALUES (?, ?)", (aid, bono_id)) for aid in bono.area_ids]
                    await self.repository.db.execute_batch(ops)
                    logger.info(f"Bono {bono_id} re-asignado a {len(bono.area_ids)} áreas")
                except Exception as e:
                    logger.error(f"Error actualizando áreas del bono: {e}")

            # Trigger: Recalcular para TODOS los empleados activos
            try:
                emp_repo = EmpleadoRepository(self.repository.db)
                empleados = await emp_repo.get_all(limit=1000, activo=True)
                
                logger.info(f"Trigger update_bono: Recalculando asignaciones para {len(empleados)} empleados...")
                for emp in empleados:
                    await self.recalculate_assignments(emp)
                logger.success("Trigger update_bono: Recálculo masivo completado.")
                
            except Exception as e:
                logger.error(f"Error en trigger update_bono: {e}")
                
        return updated

    async def delete_bono(self, bono_id: int) -> bool:
        from fastapi import HTTPException
        if bono_id == await self.repository.get_id_bono_productos_4():
            raise HTTPException(status_code=400, detail="Este bono lo usa 4 Productos para decidir quién recibe los productos: no se puede eliminar. Se puede dejar sin uso.")
        return await self.repository.delete_bono(bono_id)

    async def get_all_bonos(self) -> List[Dict]:
        return await self.repository.get_all_bonos()

    async def recalculate_assignments(self, empleado: Any) -> List[str]:
        """
        Recalcular asignaciones de bonos para un empleado.
        Se llama cuando el empleado cambia de Cargo, Contrato, etc.
        Retorna la lista de nombres de bonos asignados.

        OPTIMIZACIÓN BATCH: Toda la lógica de evaluación se hace primero en
        memoria, luego las escrituras a BD van en un único execute_batch()
        → 1 adquisición del _db_lock + 1 commit por empleado.
        Antes: (2 + N_bonos) llamadas execute() individuales con su propio lock.
        """
        bonos_asignados: List[str] = []
        try:
            empleado_id = empleado.id
            today = date.today()
            yesterday = today - timedelta(days=1)

            logger.info(f"Recalculando asignaciones para Empleado {empleado_id} ({empleado.nombre})...")

            # ── FASE 1: Evaluar qué bonos aplican (SIN tocar la BD) ─────────
            bonos = await self.repository.get_all_bonos()
            bonos_a_asignar: List[Dict] = []

            # Con las mismas reglas que el cálculo de bonos (cargo de la lista y contrato, etapa B6 del plan de bonos);
            # antes comparaba si el nombre del cargo «contenía» el de la regla y podía no coincidir con lo que se paga
            from backend.services.bono_service import BonoService
            emp_dict = {"cargo_id": getattr(empleado, "cargo_id", None), "tipo_contrato": getattr(empleado, "tipo_contrato", None),
                        "area": getattr(empleado, "area", None)}
            if any(b.get('turnos_ids') for b in bonos):
                # El horario de hoy, para los bonos que se pagan solo a algunos horarios (23-11-2026)
                from backend.repositories.turno import TurnoRepository
                hoy_iso = today.isoformat()
                asig = await TurnoRepository(self.repository.db).get_asignaciones_entre(empleado_id, hoy_iso, hoy_iso)
                emp_dict["turno_id"] = asig[0]["turno_id"] if asig else None
            for bono in bonos:
                if not bono['activo'] or bono.get('tipo') == 'beneficio':
                    continue

                # Las mismas reglas del cálculo: a quién se le paga (áreas y horarios) y cargo y contrato
                match = not BonoService.fuera_de_alcance(emp_dict, bono) and bool(BonoService.reglas_que_calzan(emp_dict, bono))

                if match:
                    bonos_a_asignar.append(bono)
                    bonos_asignados.append(bono['nombre'])
                    logger.info(f" -> Asignado Bono '{bono['nombre']}' a Empleado {empleado_id}")

            # ── FASE 2: Escribir toda la BD en una sola transacción ─────────
            ops = [
                # Limpiar asignaciones de hoy/futuras (idempotencia)
                (
                    "DELETE FROM bono_asignaciones WHERE empleado_id = ? AND date(fecha_desde) >= date(?)",
                    (empleado_id, str(today))
                ),
                # Cerrar asignaciones vigentes hasta ayer
                (
                    "UPDATE bono_asignaciones SET fecha_hasta = ? WHERE empleado_id = ? AND fecha_hasta IS NULL",
                    (str(yesterday), empleado_id)
                ),
            ]
            for bono in bonos_a_asignar:
                ops.append((
                    "INSERT INTO bono_asignaciones (empleado_id, bono_id, fecha_desde, fecha_hasta) VALUES (?, ?, ?, NULL)",
                    (empleado_id, bono['id'], str(today))
                ))

            await self.repository.db.execute_batch(ops)
            logger.success(f"Recálculo completado: {len(bonos_a_asignar)} bonos asignados.")

        except Exception as e:
            logger.error(f"Error recalculando asignaciones: {e}")
            # No lanzamos excepción para no romper el guardado del empleado

        return bonos_asignados


    # --- JUSTIFICACIONES ---
    async def get_tipos_justificacion(self) -> List[Dict]:
        return await self.repository.get_tipos_justificacion()

    async def get_all_tipos_justificacion(self) -> List[Dict]:
        return await self.repository.get_all_tipos_justificacion()

    async def _validar_efectos_tipo(self, efectos):
        from fastapi import HTTPException
        self._faltan(await self.repository.get_ids_bonos(), efectos, "bonos")
        tipos = await self.repository.get_tipos_de_bonos()
        if any(tipos.get(int(b)) == 'beneficio' and e == 'proporcion' for b, e in (efectos or {}).items()):
            raise HTTPException(status_code=400, detail="Un beneficio en especie no se descuenta en proporción: se recibe o no.")

    async def create_tipo_justificacion(self, tipo: JustificacionTipoCreate) -> int:
        # Una justificación nueva no se guarda sin elegir su efecto en cada bono (sin valor por defecto escondido)
        await self._validar_efectos_tipo(tipo.efectos_bonos)
        tipo_id = await self.repository.create_tipo_justificacion(tipo)
        await self.repository.set_efectos_de_tipo(tipo_id, tipo.efectos_bonos)
        return tipo_id

    async def update_tipo_justificacion(self, tipo_id: int, tipo: JustificacionTipoCreate) -> bool:
        if tipo.efectos_bonos is not None:
            await self._validar_efectos_tipo(tipo.efectos_bonos)
        ok = await self.repository.update_tipo_justificacion(tipo_id, tipo)
        if ok and tipo.efectos_bonos is not None:
            await self.repository.set_efectos_de_tipo(tipo_id, tipo.efectos_bonos)
        return ok

    async def delete_tipo_justificacion(self, tipo_id: int) -> bool:
        return await self.repository.delete_tipo_justificacion(tipo_id)

    async def create_justificacion(self, j: JustificacionCreate) -> int:
        from fastapi import HTTPException
        
        # 1. Obtener reglas del tipo de justificación
        tipos = await self.repository.get_all_tipos_justificacion()
        tipo = next((t for t in tipos if t['id'] == j.tipo_id), None)
        
        if not tipo:
            raise HTTPException(status_code=404, detail="Tipo de justificación no encontrado")

        # 2. Validar Duración
        dias_calendario = (j.fecha_fin - j.fecha_inicio).days + 1
        
        if dias_calendario < 1:
             raise HTTPException(status_code=400, detail="La fecha de fin debe ser igual o posterior a la de inicio")

        # Calcular días efectivos según turno del empleado y configuración del tipo
        dias_solicitados = await self._calcular_dias_habiles(j.empleado_id, j.fecha_inicio, j.fecha_fin, tipo)
        logger.info(f"Justificación: {dias_calendario} días calendario → {dias_solicitados} días efectivos (tipo={tipo['nombre']})")

        if tipo['min_dias'] and dias_solicitados < tipo['min_dias']:
            raise HTTPException(status_code=400, detail=f"Este permiso requiere un mínimo de {tipo['min_dias']} días (calculados {dias_solicitados} días hábiles)")

        if tipo['max_dias'] and dias_solicitados > tipo['max_dias']:
            raise HTTPException(status_code=400, detail=f"Este permiso permite un máximo de {tipo['max_dias']} días (calculados {dias_solicitados} días hábiles)")

        # 3. Validar Frecuencia Anual
        if tipo['frecuencia_anual']:
            year = j.fecha_inicio.year
            count = await self.repository.count_justificaciones_anio(j.empleado_id, j.tipo_id, year)
            if count >= tipo['frecuencia_anual']:
                raise HTTPException(status_code=400, detail=f"Se ha excedido la frecuencia anual permitida ({tipo['frecuencia_anual']}) para este permiso")
        
        # 4. Validar solapamiento con otras justificaciones del mismo empleado
        # (un permiso por horas solo choca con otro permiso cuyo horario se cruce,
        #  o con una justificación de día completo)
        await self._validar_solapamiento(j.empleado_id, 0,
                                          str(j.fecha_inicio), str(j.fecha_fin),
                                          hora_inicio=j.hora_inicio, hora_fin=j.hora_fin)
        await self._validar_sin_libreta(j.empleado_id, str(j.fecha_inicio), str(j.fecha_fin))

        justificacion_id = await self.repository.create_justificacion(j)

        # Notificar por Email
        if self.notification_service:
            try:
                # Obtener info del empleado
                emp_repo = EmpleadoRepository(self.repository.db)
                emp = await emp_repo.get_by_id(j.empleado_id)
                
                if emp:
                    recipients = await self.get_destinatarios_rrhh(emp.area)
                    if recipients:
                        employee_payload = {
                            "nombre": emp.nombre,
                            "nombre_completo": emp.nombre_completo,
                            "rut_formateado": emp.rut_formateado,
                            "cargo": emp.cargo,
                            "area": emp.area
                        }
                        await self.notification_service.send_justification_email(
                            employee_data=employee_payload,
                            type_name=tipo['nombre'],
                            start_date=str(j.fecha_inicio),
                            end_date=str(j.fecha_fin),
                            recipients=recipients,
                            observations=j.observaciones,
                            days_count=dias_solicitados
                        )
                    else:
                        logger.debug(f"Sin destinatarios RRHH para área '{emp.area}', notificación omitida.")
            except Exception as e:
                logger.error(f"Error al enviar notificación de justificación: {e}")
                
        return justificacion_id

    async def _validar_sin_libreta(self, empleado_id: int, desde: str, hasta: str) -> None:
        """Un día tiene libreta o justificación, nunca las dos (dueño, 29-12-2026): para justificar hay que borrar antes la libreta."""
        from fastapi import HTTPException
        from backend.repositories.asistencia import AsistenciaRepository
        from backend.services.libreta_orden import mensaje_con_libreta
        dias = await AsistenciaRepository(self.repository.db).get_dias_con_libreta(empleado_id, desde, hasta)
        if dias:
            raise HTTPException(status_code=409, detail=mensaje_con_libreta(dias))

    async def get_justificaciones_empleado(self, empleado_id: int) -> List[Dict]:
        return await self.repository.get_justificaciones_empleado(empleado_id)

    async def cerrar_permiso(self, empleado_id: int, fecha: str, hora_fin: str) -> bool:
        """Cierra un permiso abierto y dispara recalculo de asistencia"""
        success = await self.repository.cerrar_permiso_activo(empleado_id, fecha, hora_fin)
        if success:
            try:
                # Recalcular asistencia para el día cerrado
                from backend.repositories.asistencia import AsistenciaRepository
                from backend.services.asistencia_service import AsistenciaService
                asistencia_repo = AsistenciaRepository(self.repository.db)
                asistencia_service = AsistenciaService(asistencia_repo)
                await asistencia_service.procesar_empleado_dia(empleado_id, fecha)
                logger.info(f"Cierre de permiso: Asistencia recalculada para {empleado_id} el {fecha}")
            except Exception as e:
                logger.error(f"Error recalculando tras cierre de permiso: {e}")
        return success

    async def update_justificacion(self, justificacion_id: int, j: JustificacionCreate) -> bool:
        """Edita una justificación: valida períodos cerrados + solapamiento"""
        from fastapi import HTTPException

        # 1. Obtener datos ANTES de la edición
        old = await self.repository.get_justificacion_by_id(justificacion_id)
        if not old:
            return False

        # 2. Validar período cerrado (rango viejo Y nuevo)
        await self._validar_periodo_cerrado(old['fecha_inicio'], old['fecha_fin'], j.empleado_id)
        await self._validar_periodo_cerrado(str(j.fecha_inicio), str(j.fecha_fin), j.empleado_id)

        # 3. Validar solapamiento con otras justificaciones del mismo empleado
        await self._validar_solapamiento(j.empleado_id, justificacion_id,
                                          str(j.fecha_inicio), str(j.fecha_fin))
        await self._validar_sin_libreta(j.empleado_id, str(j.fecha_inicio), str(j.fecha_fin))

        # 4. Actualizar en DB
        datos = {
            'tipo_id': j.tipo_id, 'fecha_inicio': j.fecha_inicio,
            'fecha_fin': j.fecha_fin, 'hora_inicio': j.hora_inicio,
            'hora_fin': j.hora_fin, 'observaciones': j.observaciones,
            'documento_url': j.documento_url
        }
        updated = await self.repository.update_justificacion(justificacion_id, datos)
        # El recálculo de asistencia ahora se hace en segundo plano desde el router
        return updated

    async def delete_justificacion(self, justificacion_id: int) -> bool:
        """Elimina una justificación: valida período cerrado"""
        from fastapi import HTTPException

        # 1. Obtener datos antes de borrar
        existing = await self.repository.get_justificacion_by_id(justificacion_id)
        if not existing:
            return False

        # 2. Validar período cerrado
        await self._validar_periodo_cerrado(existing['fecha_inicio'], existing['fecha_fin'], existing['empleado_id'])

        # 3. Borrar
        deleted = await self.repository.delete_justificacion(justificacion_id)
        # El recálculo de asistencia ahora se hace en segundo plano desde el router
        return deleted is not None

    # --- HELPERS COMPARTIDOS PARA EDICIÓN/ELIMINACIÓN ---

    async def calcular_fecha_fin_justificacion(self, empleado_id: int, fecha_inicio_str: str, tipo_id: int) -> str:
        """
        Calcula automáticamente la fecha de fin requerida para cumplir con 'min_dias'
        según el turno del empleado (saltando días libres/feriados).
        """
        tipos = await self.repository.get_all_tipos_justificacion()
        tipo = next((t for t in tipos if t['id'] == tipo_id), None)
        if not tipo:
            from fastapi import HTTPException
            raise HTTPException(status_code=404, detail="Tipo no encontrado")
            
        target_dias = tipo.get('min_dias') or tipo.get('max_dias')
        if not target_dias:
            return fecha_inicio_str
            
        fecha_inicio = date.fromisoformat(fecha_inicio_str)
        
        if tipo.get('dias_corridos'):
            return str(fecha_inicio + timedelta(days=target_dias - 1))
            
        asignacion = await self.repository.db.fetch_one(
            "SELECT turno_id FROM asignacion_turnos WHERE empleado_id = ? "
            "AND fecha_fin IS NULL ORDER BY fecha_inicio DESC LIMIT 1",
            (empleado_id,)
        )
        if not asignacion:
            return str(fecha_inicio + timedelta(days=target_dias - 1))
            
        turno_id = asignacion['turno_id']
        turno_dias = await self.repository.db.fetch_all(
            "SELECT dia_semana, es_libre FROM turno_dias WHERE turno_id = ?",
            (turno_id,)
        )
        dias_libres_set = {td['dia_semana'] for td in turno_dias if td.get('es_libre')}
        
        feriados_set = set()
        if not tipo.get('sobreescribe_feriados'):
            fecha_max = fecha_inicio + timedelta(days=60)
            feriados = await self.repository.db.fetch_all(
                "SELECT fecha FROM feriados WHERE date(fecha) BETWEEN date(?) AND date(?)",
                (str(fecha_inicio), str(fecha_max))
            )
            feriados_set = {f['fecha'] for f in feriados}
            
        count = 0
        current = fecha_inicio
        while True:
            dia_semana = current.weekday()
            fecha_str = str(current)
            es_libre = dia_semana in dias_libres_set
            es_feriado = fecha_str in feriados_set
            
            if not es_libre and not es_feriado:
                count += 1
                
            if count >= target_dias:
                break
                
            current += timedelta(days=1)
            
        return str(current)

    async def _calcular_dias_habiles(self, empleado_id: int, fecha_inicio: date, fecha_fin: date, tipo: dict) -> int:
        """
        Calcula los días efectivos de una justificación según el turno del empleado.
        - Si dias_corridos=1: cuenta TODOS los días calendario (pisa libres y feriados)
        - Si dias_corridos=0: descuenta días libres del turno y feriados (si sobreescribe_feriados=0)
        Los días hábiles se determinan por la configuración del turno del empleado,
        NO por una regla genérica Lun-Vie.
        """
        # Días corridos → todos los días calendario
        if tipo.get('dias_corridos'):
            return (fecha_fin - fecha_inicio).days + 1

        # Obtener turno activo del empleado
        asignacion = await self.repository.db.fetch_one(
            "SELECT turno_id FROM asignacion_turnos WHERE empleado_id = ? "
            "AND fecha_fin IS NULL ORDER BY fecha_inicio DESC LIMIT 1",
            (empleado_id,)
        )
        if not asignacion:
            # Sin turno asignado → fallback: contar todos los días
            logger.warning(f"Empleado {empleado_id} sin turno activo, usando días calendario como fallback")
            return (fecha_fin - fecha_inicio).days + 1

        turno_id = asignacion['turno_id']

        # Obtener configuración de días del turno (qué días son libres)
        turno_dias = await self.repository.db.fetch_all(
            "SELECT dia_semana, es_libre FROM turno_dias WHERE turno_id = ?",
            (turno_id,)
        )
        dias_libres_set = {td['dia_semana'] for td in turno_dias if td.get('es_libre')}

        # Obtener feriados en el rango (si no sobreescribe feriados)
        feriados_set = set()
        if not tipo.get('sobreescribe_feriados'):
            feriados = await self.repository.db.fetch_all(
                "SELECT fecha FROM feriados WHERE date(fecha) BETWEEN date(?) AND date(?)",
                (str(fecha_inicio), str(fecha_fin))
            )
            feriados_set = {f['fecha'] for f in feriados}

        # Contar días hábiles efectivos
        count = 0
        current = fecha_inicio
        while current <= fecha_fin:
            dia_semana = current.weekday()  # 0=Lun, 6=Dom
            fecha_str = str(current)

            es_libre = dia_semana in dias_libres_set
            es_feriado = fecha_str in feriados_set

            if not es_libre and not es_feriado:
                count += 1

            current += timedelta(days=1)

        logger.debug(f"_calcular_dias_habiles: emp={empleado_id}, rango={fecha_inicio}→{fecha_fin}, "
                     f"libres_turno={dias_libres_set}, feriados={len(feriados_set)}, resultado={count}")
        return count

    async def _validar_periodo_cerrado(self, fecha_inicio: str, fecha_fin: str, empleado_id: Optional[int] = None):
        """Lanza HTTPException si las fechas caen en un período cerrado por RRHH para el área del empleado"""
        from fastapi import HTTPException
        from backend.repositories.asistencia import AsistenciaRepository
        try:
            asist_repo = AsistenciaRepository(self.repository.db)
            is_closed = await asist_repo.check_rango_cerrado(fecha_inicio, fecha_fin, empleado_id)
            if is_closed:
                raise HTTPException(400,
                    "No se puede modificar: la justificación cae en un período cerrado por RRHH")
        except HTTPException:
            raise
        except Exception as e:
            logger.warning(f"Error verificando período cerrado: {e}")

    async def _validar_solapamiento(self, empleado_id: int, excluir_id: int,
                                      fecha_inicio: str, fecha_fin: str,
                                      hora_inicio: Optional[str] = None,
                                      hora_fin: Optional[str] = None):
        """Lanza HTTPException si el rango se solapa con otra justificación del mismo empleado.

        Si se informa `hora_inicio` (permiso por horas), solo hay conflicto con:
          - una justificación de día completo (sin hora_inicio), o
          - otro permiso por horas cuyo horario se cruce. Un permiso abierto
            (sin hora_fin) se considera vigente hasta el fin del día.
        Sin `hora_inicio` (día completo) cualquier justificación que se cruce es conflicto.
        """
        from fastapi import HTTPException
        filtro_horas = ""
        params = [empleado_id, excluir_id, str(fecha_fin), str(fecha_inicio)]
        if hora_inicio:
            nuevo_fin = hora_fin or "23:59"
            filtro_horas = """
              AND (
                    hora_inicio IS NULL OR hora_inicio = ''
                 OR (hora_inicio < ? AND COALESCE(NULLIF(hora_fin, ''), '23:59') > ?)
              )"""
            params += [nuevo_fin, hora_inicio]
        overlap = await self.repository.db.fetch_one(f"""
            SELECT id, fecha_inicio, fecha_fin, hora_inicio, hora_fin FROM justificaciones
            WHERE empleado_id = ? AND id != ?
              AND date(fecha_inicio) <= date(?) AND date(fecha_fin) >= date(?)
              {filtro_horas}
        """, tuple(params))
        if overlap:
            horas = (f" {overlap['hora_inicio']}-{overlap['hora_fin'] or 'abierto'}"
                     if overlap['hora_inicio'] else "")
            raise HTTPException(400,
                f"Las fechas se solapan con otra justificación (ID={overlap['id']}, "
                f"{overlap['fecha_inicio']} → {overlap['fecha_fin']}{horas})")

    async def _recalcular_dias_justificacion(self, empleado_id, fecha_inicio, fecha_fin):
        """Recalcula asistencia para el rango afectado usando batch con delta/diffing"""
        try:
            from backend.repositories.asistencia import AsistenciaRepository
            from backend.services.asistencia_service import AsistenciaService

            repo = AsistenciaRepository(self.repository.db)
            service = AsistenciaService(repo)

            # ⚡ Usar reprocesar_periodo_empleado: incluye delta/diffing + batch commit
            await service.reprocesar_periodo_empleado(
                empleado_id=empleado_id,
                fecha_inicio=str(fecha_inicio),
                fecha_fin=str(fecha_fin),
                force=True,
            )
            logger.info(f"Recálculo completado para empleado {empleado_id} ({fecha_inicio} → {fecha_fin})")
        except Exception as e:
            logger.error(f"Error recalculando tras edición/eliminación de justificación: {e}")

    # --- AJUSTES GLOBALES ---
    async def get_all_ajustes(self) -> List[Dict]:
        return await self.repository.get_all_ajustes()

    async def get_ajuste(self, clave: str, default: Any = None) -> Any:
        return await self.repository.get_ajuste(clave, default)

    async def set_ajuste(self, clave: str, valor: str) -> bool:
        return await self.repository.set_ajuste(clave, valor)

    # --- NOTIFICACIONES POR AREA ---
    async def get_notificaciones_areas(self) -> List[dict]:
        return await self.repository.get_notificaciones_areas()
        
    async def get_notificaciones_area(self, area: str) -> str:
        return await self.repository.get_notificaciones_area(area)
        
    async def set_notificaciones_area(self, area: str, emails: str) -> bool:
        return await self.repository.set_notificaciones_area(area, emails)
        
    async def delete_notificaciones_area(self, area: str) -> bool:
        return await self.repository.delete_notificaciones_area(area)

    async def rehacer_asignaciones_una_vez(self) -> int:
        """Rehace una sola vez la lista de bonos por persona con las reglas del cálculo (etapa B6); se marca en ajustes
        para no repetirlo en cada arranque. Devuelve cuántas personas revisó."""
        db = self.repository.db
        if await db.fetch_one("SELECT valor FROM ajustes WHERE clave = 'bono_asignaciones_con_reglas'"):
            return 0
        emp_repo = EmpleadoRepository(db)
        empleados = await emp_repo.get_all(limit=2000, activo=True)
        for emp in empleados:
            await self.recalculate_assignments(emp)
        await db.execute("INSERT INTO ajustes (clave, valor, descripcion) VALUES (?, ?, ?)",
                         ('bono_asignaciones_con_reglas', '1', 'Lista de bonos por persona rehecha con las reglas del cálculo'))
        logger.info(f"✨ Lista de bonos por persona rehecha con las reglas del cálculo: {len(empleados)} personas")
        return len(empleados)

    async def get_destinatarios_rrhh(self, area: str = None) -> List[str]:
        """Combina los correos globales con los específicos del área (si se provee) para notificaciones generales (contratos, justificaciones)"""
        recipients = set()
        
        # 1. Globales (Ajustes)
        global_str = await self.get_ajuste("email_notificaciones_rrhh", "")
        if global_str:
            for r in global_str.split(","):
                if r.strip():
                    recipients.add(r.strip())
                    
        # 2. Por Área (Si aplica)
        if area:
            area_str = await self.get_notificaciones_area(area)
            if area_str:
                for r in area_str.split(","):
                    if r.strip():
                        recipients.add(r.strip())
                        
        return list(recipients)

    async def get_destinatarios_cierre(self, area: str = None) -> List[str]:
        """Combina los correos globales (a los que les llega todo), los exclusivos de cierre y los específicos del área para el Cierre de Mes"""
        recipients = set()
        
        # 1. Globales (Ajustes) - Reciben todo (contratos, justificaciones y cierres)
        global_str = await self.get_ajuste("email_notificaciones_rrhh", "")
        if global_str:
            for r in global_str.split(","):
                if r.strip():
                    recipients.add(r.strip())
                    
        # 2. Exclusivos de Cierre (Ajustes) - Reciben ÚNICAMENTE el cierre de mes
        cierre_str = await self.get_ajuste("email_notificaciones_cierre_rrhh", "")
        if cierre_str:
            for r in cierre_str.split(","):
                if r.strip():
                    recipients.add(r.strip())
                    
        # 3. Por Área (Si aplica)
        if area:
            area_str = await self.get_notificaciones_area(area)
            if area_str:
                for r in area_str.split(","):
                    if r.strip():
                        recipients.add(r.strip())
                        
        return list(recipients)

    # --- PAGADORES ---
    async def get_all_pagadores(self, solo_activos: bool = True) -> List[Dict]:
        return await self.repository.get_all_pagadores(solo_activos)

    async def create_pagador(self, nombre: str) -> int:
        return await self.repository.create_pagador(nombre)

    async def update_pagador(self, pagador_id: int, nombre: str, activo: bool) -> bool:
        return await self.repository.update_pagador(pagador_id, nombre, activo)

    # --- PERIODOS RRHH ---
    async def get_all_periodos_rrhh(self) -> List[Dict[str, Any]]:
        from backend.services.fill_rate_tramo import rango_efectivo
        tramos = await self.repository.get_all_periodos_rrhh()
        bono = await self.repository.bono_semanal_activo()
        if bono:
            # Solo los tramos que terminaron con el bono ya creado
            creado = str(bono.get("created_at") or "")[:10]
            for t in tramos:
                if str(t["fecha_fin"])[:10] >= creado:
                    t["fill_rate"] = {"bono": bono["nombre"], **rango_efectivo(t, tramos)}
        return tramos

    async def fill_rate_del_tramo(self, fecha_inicio: str, fecha_fin: str, periodo_id: Optional[int] = None,
                                  desde: Optional[str] = None, hasta: Optional[str] = None) -> Dict[str, Any]:
        """Lo que muestra la ventana del tramo para configurar las fechas del Fill Rate: las automáticas, las pedidas (sin
        pedir, las automáticas) con su revisión, cada día de esas semanas y, si ya no se pueden cambiar, qué áreas cerradas las fijan."""
        from datetime import datetime
        from backend.services import fill_rate_tramo as fr
        bono = await self.repository.bono_semanal_activo()
        if not bono or str(fecha_fin)[:10] < str(bono.get("created_at") or "")[:10]:
            return {"bono": None}
        db = self.repository.db
        tramos = await fr.cargar_tramos(db)
        guardado = next((t for t in tramos if periodo_id and t["id"] == periodo_id), None)
        tramo = {"id": periodo_id, "fecha_inicio": fecha_inicio, "fecha_fin": fecha_fin}
        otros = [t for t in tramos if t is not guardado]
        auto = fr.automaticas(tramo, otros)
        if not (desde and hasta):
            desde, hasta = auto
        rev = fr.revisar(desde, hasta, tramo, otros)
        ok = not rev["error"]
        return {"bono": bono["nombre"], "auto": {"desde": auto[0], "hasta": auto[1]}, "desde": desde, "hasta": hasta,
                "propia": (desde, hasta) != auto, "semanas": fr.rango_efectivo({**tramo, "fill_rate_desde": desde, "fill_rate_hasta": hasta}, otros)["semanas"] if ok else 0,
                "cierra_desde": fr.dia_siguiente(hasta) if ok else None, **rev,
                "dias": await fr.dias_del_rango(db, bono, desde, hasta, datetime.now().strftime("%Y-%m-%d")) if ok else [],
                "fijan": await fr.areas_que_lo_fijan(db, (guardado or tramo)["fecha_inicio"], (guardado or tramo)["fecha_fin"])}

    async def _fill_rate_a_guardar(self, p: PeriodoRRHHCreate, actual: Optional[Dict[str, Any]]) -> Dict[str, Optional[str]]:
        """Las fechas propias del Fill Rate que quedan en el tramo (las dos vacías: las automáticas). ValueError si no son
        válidas o si un área ya cerrada las fija."""
        from backend.services import fill_rate_tramo as fr
        antes = fr.propias(actual or {})
        nuevas = antes
        if {"fill_rate_desde", "fill_rate_hasta"} & p.model_fields_set:
            nuevas = None
            if p.fill_rate_desde or p.fill_rate_hasta:
                tramo = {"id": (actual or {}).get("id"), "fecha_inicio": p.fecha_inicio, "fecha_fin": p.fecha_fin}
                otros = [t for t in await fr.cargar_tramos(self.repository.db) if t["id"] != tramo["id"]]
                nuevas = (str(p.fill_rate_desde or "")[:10], str(p.fill_rate_hasta or "")[:10])
                error = fr.revisar(*nuevas, tramo, otros)["error"]
                if error:
                    raise ValueError(error)
                if nuevas == fr.automaticas(tramo, otros):
                    nuevas = None
        if nuevas != antes:
            de = actual or {"fecha_inicio": p.fecha_inicio, "fecha_fin": p.fecha_fin}
            areas = await fr.areas_que_lo_fijan(self.repository.db, de["fecha_inicio"], de["fecha_fin"])
            if areas:
                raise ValueError("No se pueden cambiar las fechas del Fill Rate: ya cerró " + ", ".join(areas)
                                 + ". Reabra ese cierre primero.")
        return {"fill_rate_desde": nuevas[0] if nuevas else None, "fill_rate_hasta": nuevas[1] if nuevas else None}

    async def get_periodo_rrhh_activo(self) -> Optional[Dict[str, Any]]:
        return await self.repository.get_periodo_rrhh_activo()

    async def get_periodo_rrhh_activo_area(self, area: str) -> Optional[Dict[str, Any]]:
        return await self.repository.get_periodo_rrhh_activo_area(area)

    async def get_periodo_rrhh_by_id(self, id: int) -> Optional[Dict[str, Any]]:
        return await self.repository.get_periodo_rrhh_by_id(id)

    async def create_periodo_rrhh(self, p: PeriodoRRHHCreate) -> int:
        return await self.repository.create_periodo_rrhh(
            mes_cierre=p.mes_cierre,
            fecha_inicio=p.fecha_inicio,
            fecha_fin=p.fecha_fin,
            activo=p.activo or 0,
            estado=p.estado or "abierto",
            **await self._fill_rate_a_guardar(p, None)
        )

    async def update_periodo_rrhh(self, id: int, p: PeriodoRRHHCreate) -> bool:
        actual = await self.repository.get_periodo_rrhh_by_id(id)
        if not actual:
            return False
        fill_rate = await self._fill_rate_a_guardar(p, dict(actual))
        return await self.repository.update_periodo_rrhh(
            id=id,
            mes_cierre=p.mes_cierre,
            fecha_inicio=p.fecha_inicio,
            fecha_fin=p.fecha_fin,
            activo=p.activo or 0,
            estado=p.estado or "abierto",
            **fill_rate
        )

    async def delete_periodo_rrhh(self, id: int) -> bool:
        return await self.repository.delete_periodo_rrhh(id)

    async def set_periodo_rrhh_activo(self, id: int) -> bool:
        return await self.repository.set_periodo_rrhh_activo(id)
