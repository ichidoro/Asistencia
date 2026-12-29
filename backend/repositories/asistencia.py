"""
Repository - Asistencia
Capa de acceso a datos para Marcaciones y Procesamiento de Asistencia
"""

import json
from typing import List, Dict, Any, Optional
from datetime import datetime, date
from loguru import logger

from backend.core.database import Database

# Marcas del reloj con el tipo (Entrada/Salida) ya corregido por una persona, si lo hubo (tabla logs_tipo_override). Se usa como
# `FROM {LOGS_CON_TIPO_CORREGIDO}`: el alias se llama logs_raw, así los WHERE existentes siguen igual. `tipo_original` = lo que dijo el reloj.
_LOGS_COLUMNAS = (
    "l.id, l.empleado_id, l.rut, l.fecha_hora, COALESCE(o.tipo, l.tipo) AS tipo, l.equipo, l.hash_original, l.created_at, "
    "l.manual, l.observaciones, l.usuario_id, l.tipo AS tipo_original "
    "FROM logs_raw l LEFT JOIN logs_tipo_override o ON o.log_id = l.id"
)
# Una marca que una persona dejó como «No se usa» (opción de revisión NO_SE_USA) no entra al cálculo: queda guardada y
# se ve en la ventana (LOGS_CON_TIPO_CORREGIDO_Y_SIN_USO), pero el motor no la lee.
LOGS_CON_TIPO_CORREGIDO = "(SELECT " + _LOGS_COLUMNAS + " WHERE COALESCE(o.tipo, '') <> 'No se usa') AS logs_raw"
LOGS_CON_TIPO_CORREGIDO_Y_SIN_USO = "(SELECT " + _LOGS_COLUMNAS + ") AS logs_raw"

class AsistenciaRepository:
    def __init__(self, db: Database):
        self.db = db

    async def get_raw_logs(self, empleado_id: int, fecha: str) -> List[Dict[str, Any]]:
        """
        Obtiene todas las marcaciones crudas de un empleado.
        Ventana segura: Ayer 00:00 â†’ MaÃ±ana 23:59:59.
        El filtrado fino se realiza en el Service Layer (Paradigma de Consumo).
        """
        from datetime import timedelta
        fecha_dt = datetime.strptime(fecha, "%Y-%m-%d")
        ayer = (fecha_dt - timedelta(days=1)).strftime("%Y-%m-%d")
        manana = (fecha_dt + timedelta(days=1)).strftime("%Y-%m-%d")

        query = """
            SELECT * FROM %s
            WHERE empleado_id = ?
              AND fecha_hora BETWEEN ? AND ?
            ORDER BY fecha_hora ASC
        """ % LOGS_CON_TIPO_CORREGIDO
        return await self.db.fetch_all(query, (empleado_id, f"{ayer} 00:00:00", f"{manana} 23:59:59"))

    async def get_asistencia(self, empleado_id: int, fecha: str) -> Optional[Dict[str, Any]]:
        """
        Obtiene el registro de asistencia procesada de un empleado para una fecha.
        """
        query = "SELECT * FROM asistencias WHERE empleado_id = ? AND fecha = ?"
        return await self.db.fetch_one(query, (empleado_id, fecha))

    async def get_asignacion_vigente(self, empleado_id: Any, fecha: str) -> Optional[Dict[str, Any]]:
        """
        Obtiene el turno asignado a un empleado en una fecha especÃ­fica.
        """
        # Robustez: Extraer ID si se pasa el objeto completo
        eid = empleado_id['id'] if isinstance(empleado_id, dict) else empleado_id
        
        query = """
            SELECT t.*, a.turno_id, a.id as asignacion_id, a.fecha_inicio as asignacion_desde, a.semana_inicio
            FROM turnos t
            JOIN asignacion_turnos a ON t.id = a.turno_id
            WHERE a.empleado_id = ? 
              AND a.fecha_inicio <= ? 
              AND (a.fecha_fin IS NULL OR a.fecha_fin >= ?)
            ORDER BY a.fecha_inicio DESC, a.id DESC
            LIMIT 1
        """
        return await self.db.fetch_one(query, (eid, fecha, fecha))

    async def delete_asistencia(self, empleado_id: int, fecha: str) -> None:
        """
        Elimina un registro de asistencia (ej. si se borra una justificaciÃ³n futura sin marcas reales).
        """
        query = "DELETE FROM asistencias WHERE empleado_id = ? AND fecha = ?"
        await self.db.execute(query, (empleado_id, fecha))


    async def get_turno_dias_map(self, turno_id: int) -> Dict[int, Dict[int, Dict[str, Any]]]:
        """
        Retorna la estructura anidada {num_semana: {dia_semana: config_dia}} para un turno,
        con los parámetros del turno padre inyectados.
        """
        td_rows = await self.db.fetch_all(
            "SELECT * FROM turno_dias WHERE turno_id = ? ORDER BY num_semana, dia_semana",
            (turno_id,)
        )
        padre_row = await self.db.fetch_one("SELECT * FROM turnos WHERE id = ?", (turno_id,))
        padre = dict(padre_row) if padre_row else {}
        CAMPOS_TURNO_PADRE = [
            'descuento_colacion_auto', 'minutos_colacion_auto',
            'anclaje_entrada_minutos', 'anclaje_salida_minutos',
            'tolerancia_retraso_alerta', 'tolerancia_retraso_descuento', 'tolerancia_salida_adelantada',
            'meta_horas_semanales',
            'tipo_programacion', 'nombre',
            'rotacion_secuencial', 'semana_fallback_sin_marcas',
            'hora_limite_ficticia',
        ]
        result: Dict[int, Dict[int, Dict[str, Any]]] = {}
        for td in td_rows:
            sem = td['num_semana']
            dsem = td['dia_semana']
            cfg = dict(td)
            for c in CAMPOS_TURNO_PADRE:
                if c in padre:
                    cfg[c] = padre[c]
            result.setdefault(sem, {})[dsem] = cfg
        return result

    # ── Whitelist de columnas legítimas para update_asistencia (SQL Injection Guard) ──
    ALLOWED_COLUMNS = frozenset({
        "estado", "hora_entrada_real", "hora_salida_real",
        "hora_entrada_teorica", "hora_salida_teorica",
        "horas_trabajadas", "horas_teoricas",
        "minutos_atraso", "minutos_salida_adelantada", "minutos_deuda",
        "minutos_extra_bruto", "minutos_extra_autorizados",
        "minutos_colacion", "minutos_colacion_real",
        "observaciones", "deuda_condonada", "estado_he",
        "minutos_permiso_personal_deuda", "minutos_permisos_detectados",
        "tiene_atraso", "tiene_salida_adelantada",
        "jornada_especial_id",
        "fuente_marcacion", "hash_marcacion",
        "minutos_colacion_auto", "tolerancia_aplicada_tipo",
        "minutos_espera", "minutos_deuda_bruta",
        "minutos_extra_mas2", "minutos_extra_llamado", "minutos_extra_esp",
    })

    async def update_asistencia(self, empleado_id: int, fecha: str, update_data: Dict[str, Any]) -> None:
        """
        Actualiza campos específicos de una asistencia existente.
        Valida columnas contra ALLOWED_COLUMNS para prevenir SQL injection.
        """
        if not update_data:
            return
        
        # Validar que todas las columnas están en el whitelist
        invalid_cols = set(update_data.keys()) - self.ALLOWED_COLUMNS
        if invalid_cols:
            raise ValueError(f"Columnas no permitidas en update_asistencia: {invalid_cols}")
        
        set_clauses = []
        params = []
        for k, v in update_data.items():
            set_clauses.append(f"{k} = ?")
            params.append(v)
            
        set_clauses.append("updated_at = datetime('now')")
        
        params.extend([empleado_id, fecha])
        query = f"UPDATE asistencias SET {', '.join(set_clauses)} WHERE empleado_id = ? AND fecha = ?"
        await self.db.execute(query, params)

    async def upsert_asistencia(self, data: Dict[str, Any]) -> None:
        """
        Guarda o actualiza un registro de asistencia procesada (Individual).
        """
        await self.batch_upsert_asistencia([data])


    async def batch_upsert_asistencia(self, data_list: List[Dict[str, Any]], bypass_cierre_check: bool = False) -> None:
        """
        Guarda o actualiza mÃºltiples registros de asistencia procesada.
        Incluye validaciÃ³n de periodos cerrados para integridad histÃ³rica.

        """
        if not data_list:
            return

        # ValidaciÃ³n de periodos cerrados movida al Servicio para evitar N+1 Queries.
        # Si bypass_cierre_check es False, el repositorio asume que la data ya fue filtrada o validada.
        pass

        # PERSISTENCIA PURA: el motor cuántico ya resolvió condonaciones, intercambios,
        # compensaciones y justificaciones. Este SQL NO decide nada.
        query = """
            INSERT INTO asistencias (
                empleado_id, fecha, turno_asignado_id, 
                hora_entrada_teorica, hora_salida_teorica, horas_teoricas,
                hora_entrada_real, hora_salida_real,
                minutos_atraso, minutos_colacion, minutos_colacion_real, horas_trabajadas,
                minutos_deuda, minutos_extra_bruto,
                minutos_salida_adelantada,
                estado, observaciones, origen, updated_at,
                minutos_exceso_colacion, minutos_colacion_auto, minutos_permiso_personal_deuda,
                hora_salida_colacion, hora_entrada_colacion, hora_inicio_permiso,
                hora_termino_permiso, minutos_permisos_detectados,
                tiene_atraso, tiene_salida_adelantada, tiene_permiso,
                num_semana_ganadora, marcas_consumidas_ids, deuda_condonada,
                minutos_espera, justificacion_id, nomenclatura, minutos_deuda_bruta,
                minutos_extra_mas2, minutos_extra_llamado, minutos_extra_esp
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'), ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(empleado_id, fecha) DO UPDATE SET
                turno_asignado_id=excluded.turno_asignado_id,
                hora_entrada_teorica=excluded.hora_entrada_teorica,
                hora_salida_teorica=excluded.hora_salida_teorica,
                horas_teoricas=excluded.horas_teoricas,
                hora_entrada_real=excluded.hora_entrada_real,
                hora_salida_real=excluded.hora_salida_real,
                minutos_atraso=excluded.minutos_atraso,
                minutos_colacion=excluded.minutos_colacion,
                minutos_colacion_real=excluded.minutos_colacion_real,
                horas_trabajadas=excluded.horas_trabajadas,
                minutos_deuda=excluded.minutos_deuda,
                minutos_extra_bruto=excluded.minutos_extra_bruto,
                minutos_salida_adelantada=excluded.minutos_salida_adelantada,
                estado=excluded.estado,
                observaciones=excluded.observaciones,
                origen=excluded.origen,
                minutos_exceso_colacion=excluded.minutos_exceso_colacion,
                minutos_colacion_auto=excluded.minutos_colacion_auto,
                minutos_permiso_personal_deuda=excluded.minutos_permiso_personal_deuda,
                hora_salida_colacion=excluded.hora_salida_colacion,
                hora_entrada_colacion=excluded.hora_entrada_colacion,
                hora_inicio_permiso=excluded.hora_inicio_permiso,
                hora_termino_permiso=excluded.hora_termino_permiso,
                minutos_permisos_detectados=excluded.minutos_permisos_detectados,
                tiene_atraso=excluded.tiene_atraso,
                tiene_salida_adelantada=excluded.tiene_salida_adelantada,
                tiene_permiso=excluded.tiene_permiso,
                num_semana_ganadora=excluded.num_semana_ganadora,
                marcas_consumidas_ids=excluded.marcas_consumidas_ids,
                deuda_condonada=excluded.deuda_condonada,
                minutos_espera=excluded.minutos_espera,
                justificacion_id=excluded.justificacion_id,
                nomenclatura=excluded.nomenclatura,
                minutos_deuda_bruta=excluded.minutos_deuda_bruta,
                minutos_extra_mas2=excluded.minutos_extra_mas2,
                minutos_extra_llamado=excluded.minutos_extra_llamado,
                minutos_extra_esp=excluded.minutos_extra_esp,
                updated_at=datetime('now')
        """

        params_list = []
        for d in data_list:
            params = (
                d['empleado_id'], d['fecha'], d.get('turno_asignado_id'),
                d.get('hora_entrada_teorica'), d.get('hora_salida_teorica'),
                d.get('horas_teoricas', 0),
                d.get('hora_entrada_real'), d.get('hora_salida_real'),
                d.get('minutos_atraso', 0), d.get('minutos_colacion', 0),
                d.get('minutos_colacion_real', 0),
                d.get('horas_trabajadas', 0), d.get('minutos_deuda', 0),
                d.get('minutos_extra_bruto', 0),
                d.get('minutos_salida_adelantada', 0),
                d.get('estado', 'PENDIENTE'), d.get('observaciones'),
                d.get('origen', 'SISTEMA'),
                d.get('minutos_exceso_colacion', 0), d.get('minutos_colacion_auto', 0),
                d.get('minutos_permiso_personal_deuda', 0),
                d.get('hora_salida_colacion'), d.get('hora_entrada_colacion'),
                d.get('hora_inicio_permiso'), d.get('hora_termino_permiso'),
                d.get('minutos_permisos_detectados', 0),
                d.get('tiene_atraso', 0),
                d.get('tiene_salida_adelantada', 0),
                d.get('tiene_permiso', 0),
                d.get('num_semana_ganadora', 1),
                json.dumps(list(d['marcas_consumidas_ids'])) if isinstance(d.get('marcas_consumidas_ids'), (list, set)) else str(d.get('marcas_consumidas_ids') or '[]'),
                d.get('deuda_condonada', 0) or 0,
                d.get('minutos_espera', 0),
                d.get('justificacion_id'),
                d.get('nomenclatura'),
                # Deuda antes del perdón (la fija el motor); si no viene, la deuda final (nada que informar como perdonado)
                d.get('minutos_deuda_bruta', d.get('minutos_deuda', 0)) or 0,
                d.get('minutos_extra_mas2', 0) or 0,
                d.get('minutos_extra_llamado', 0) or 0,
                d.get('minutos_extra_esp', 0) or 0,
            )
            params_list.append(params)

        chunk_size = 50
        for i in range(0, len(params_list), chunk_size):
            chunk = params_list[i:i + chunk_size]
            await self.db.executemany(query, chunk)



    async def upsert_jornada_especial(self, data: Dict[str, Any]) -> None:
        """
        Guarda o actualiza un registro en la tabla de jornadas_especiales.
        Incluye origen trazable y respeta decisiones humanas previas.
        """
        # El llamado de un día no laborable (llamado_*) va en la misma fila pero con su propia decisión: una decisión ya
        # tomada se respeta mientras el llamado siga en el día (05-11-2026).
        query = """
            INSERT INTO jornadas_especiales (
                empleado_id, fecha, hora_entrada, hora_salida,
                minutos_trabajados, estado, observaciones, origen,
                minutos_autorizados, llamado_tipo, llamado_hora_entrada, llamado_hora_salida,
                llamado_minutos, llamado_estado, llamado_minutos_autorizados, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, datetime('now'))
            ON CONFLICT(empleado_id, fecha) DO UPDATE SET
                llamado_tipo=excluded.llamado_tipo,
                llamado_hora_entrada=excluded.llamado_hora_entrada,
                llamado_hora_salida=excluded.llamado_hora_salida,
                llamado_minutos=excluded.llamado_minutos,
                llamado_estado=CASE
                    WHEN COALESCE(excluded.llamado_minutos, 0) > 0
                         AND jornadas_especiales.llamado_estado IN ('EXTRA', 'HORAS_EXTRAS', 'RECHAZADA') THEN jornadas_especiales.llamado_estado
                    ELSE excluded.llamado_estado
                END,
                llamado_minutos_autorizados=CASE
                    WHEN COALESCE(excluded.llamado_minutos, 0) > 0
                         AND jornadas_especiales.llamado_estado IN ('EXTRA', 'HORAS_EXTRAS', 'RECHAZADA') THEN jornadas_especiales.llamado_minutos_autorizados
                    ELSE excluded.llamado_minutos_autorizados
                END,
                llamado_validador_id=CASE
                    WHEN COALESCE(excluded.llamado_minutos, 0) > 0
                         AND jornadas_especiales.llamado_estado IN ('EXTRA', 'HORAS_EXTRAS', 'RECHAZADA') THEN jornadas_especiales.llamado_validador_id
                    ELSE NULL
                END,
                llamado_fecha_validacion=CASE
                    WHEN COALESCE(excluded.llamado_minutos, 0) > 0
                         AND jornadas_especiales.llamado_estado IN ('EXTRA', 'HORAS_EXTRAS', 'RECHAZADA') THEN jornadas_especiales.llamado_fecha_validacion
                    ELSE NULL
                END,
                hora_entrada=excluded.hora_entrada,
                hora_salida=excluded.hora_salida,
                minutos_trabajados=excluded.minutos_trabajados,
                estado=CASE 
                    WHEN jornadas_especiales.estado IN ('EXTRA', 'HORAS_EXTRAS', 'COMPENSATORIA') THEN jornadas_especiales.estado
                    ELSE excluded.estado
                END,
                observaciones=CASE
                    WHEN jornadas_especiales.estado IN ('EXTRA', 'HORAS_EXTRAS', 'COMPENSATORIA') THEN jornadas_especiales.observaciones
                    ELSE excluded.observaciones
                END,
                origen=excluded.origen,
                minutos_autorizados=CASE
                    WHEN jornadas_especiales.estado IN ('EXTRA', 'HORAS_EXTRAS', 'COMPENSATORIA') THEN jornadas_especiales.minutos_autorizados
                    ELSE excluded.minutos_autorizados
                END,
                updated_at=datetime('now')
        """
        params = (
            data['empleado_id'],
            data['fecha'],
            data.get('hora_entrada'),
            data.get('hora_salida'),
            data.get('minutos_trabajados', 0),
            data.get('estado', 'JORNADA_ESPECIAL'),
            data.get('observaciones', ''),
            data.get('origen', 'SISTEMA'),
            data.get('minutos_autorizados', 0),
            data.get('llamado_tipo'),
            data.get('llamado_hora_entrada'),
            data.get('llamado_hora_salida'),
            int(data.get('llamado_minutos') or 0),
            data.get('llamado_estado') if data.get('llamado_minutos') else None,
            float(data.get('llamado_minutos_autorizados') or 0) if data.get('llamado_minutos') else 0,
        )
        await self.db.execute(query, params)

    async def _ensure_libreta_table(self) -> None:
        """Crea la tabla libreta_art25bis_dias si no existe (Self-healing)."""
        ddl = """
            CREATE TABLE IF NOT EXISTS libreta_art25bis_dias (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                empleado_id INTEGER NOT NULL,
                fecha TEXT NOT NULL,
                slots_96 TEXT NOT NULL,
                minutos_conduccion INTEGER DEFAULT 0,
                minutos_espera INTEGER DEFAULT 0,
                minutos_auxiliares INTEGER DEFAULT 0,
                minutos_descanso INTEGER DEFAULT 0,
                minutos_efectivos INTEGER DEFAULT 0,
                cerrado INTEGER DEFAULT 0,
                validador_id INTEGER,
                observaciones TEXT,
                patente TEXT,
                vehiculo_id TEXT,
                patente_origen TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (empleado_id) REFERENCES empleados(id) ON DELETE CASCADE,
                UNIQUE(empleado_id, fecha)
            )
        """
        try:
            await self.db.execute(ddl)
            await self.db.execute("CREATE INDEX IF NOT EXISTS idx_libreta_emp_fecha ON libreta_art25bis_dias (empleado_id, fecha)")
            await self.db.execute("CREATE INDEX IF NOT EXISTS idx_libreta_fecha ON libreta_art25bis_dias (fecha)")
            await self.db.clear_schema_cache()
            logger.info("✨ Tabla 'libreta_art25bis_dias' e índices asegurados con éxito")
        except Exception as e:
            logger.error(f"❌ Error en _ensure_libreta_table: {e}")

    async def get_libreta_180h(self, empleado_id: int, fecha: str) -> Optional[Dict[str, Any]]:
        """
        Obtiene el registro de la libreta Art. 25 bis para un empleado en una fecha específica.
        Auto-crea la tabla si no existe (self-healing) para evitar 500.
        """
        query = "SELECT * FROM libreta_art25bis_dias WHERE empleado_id = ? AND fecha = ?"
        try:
            return await self.db.fetch_one(query, (empleado_id, fecha))
        except Exception as e:
            err_msg = str(e).lower()
            if "does not exist" in err_msg or "no such table" in err_msg:
                logger.warning(f"⚠️ Tabla 'libreta_art25bis_dias' no existe al consultar. Auto-creando: {e}")
                try:
                    await self._ensure_libreta_table()
                    return await self.db.fetch_one(query, (empleado_id, fecha))
                except Exception as cr_err:
                    logger.error(f"❌ Error auto-creando tabla libreta_art25bis_dias: {cr_err}")
                    return None
            logger.error(f"❌ Error al consultar libreta_art25bis_dias: {e}")
            return None

    async def get_libretas_por_patente(self, desde: str, hasta: str, patentes: List[str]) -> List[Dict[str, Any]]:
        """Días de libreta Art. 25 bis con alguna de esas patentes entre dos fechas, con el nombre y el cargo de quien los anotó (para cruzarlos con el GPS)."""
        if not patentes:
            return []
        ph = ",".join("?" for _ in patentes)
        return await self.db.fetch_all(
            f"""SELECT l.fecha, l.patente, l.slots_96, l.minutos_conduccion AS cond, l.minutos_espera AS espera,
                       TRIM(COALESCE(e.nombre, '') || ' ' || COALESCE(e.apellido_paterno, '')) AS chofer, UPPER(COALESCE(e.cargo, '')) AS cargo
                FROM libreta_art25bis_dias l JOIN empleados e ON e.id = l.empleado_id
                WHERE l.fecha BETWEEN ? AND ? AND l.patente IN ({ph})""", (desde, hasta) + tuple(patentes))

    async def get_libreta_borradores_180h(self, empleado_id: int, excepto_fecha: str) -> List[Dict[str, Any]]:
        """Días de libreta de la persona guardados pero aún sin validar (cerrado = 0), salvo el de `excepto_fecha`. Incluye las inasistencias marcadas: quien llama las descarta."""
        try:
            return await self.db.fetch_all(
                "SELECT fecha, observaciones FROM libreta_art25bis_dias WHERE empleado_id = ? AND fecha <> ? AND COALESCE(cerrado, 0) = 0 ORDER BY fecha",
                (empleado_id, excepto_fecha))
        except Exception as e:
            logger.error(f"❌ Error al buscar borradores de libreta: {e}")
            return []

    async def get_dias_con_libreta(self, empleado_id: int, desde: str, hasta: str) -> List[str]:
        """Días del rango en que la persona ya tiene libreta (validada o en borrador). La inasistencia marcada no es una libreta: ese
        día se puede justificar."""
        from backend.services.quantum_matrix_engine import libreta_es_inasistencia
        return [str(r['fecha'])[:10] for r in await self.get_libretas_periodo(empleado_id, desde, hasta) if not libreta_es_inasistencia(r)]

    async def get_libretas_por_resolver(self, desde: str, hasta: str, area: Optional[str] = None) -> List[Dict[str, Any]]:
        """Lo que frena el cierre (dueño, 29-12-2026): libretas sin validar y días con libreta y justificación a la vez. Las inasistencias
        marcadas no cuentan. `justificacion` trae el nombre de la que choca, o None si solo falta validar."""
        from backend.services.quantum_matrix_engine import libreta_es_inasistencia
        await self._ensure_libreta_table()
        choca = "FROM justificaciones j JOIN justificacion_tipos jt ON jt.id = j.tipo_id WHERE j.empleado_id = l.empleado_id AND j.fecha_inicio <= l.fecha AND j.fecha_fin >= l.fecha"
        con_area = bool(area) and area != 'Todas'
        filas = await self.db.fetch_all(
            f"""SELECT l.id, l.empleado_id, l.fecha, l.observaciones, l.minutos_efectivos, (SELECT MIN(jt.nombre) {choca}) AS justificacion,
                       COALESCE(e.apellido_paterno, '') || ' ' || COALESCE(e.apellido_materno, '') || ', ' || COALESCE(e.nombre, '') AS nombre_completo,
                       ar.nombre AS area
                FROM libreta_art25bis_dias l
                JOIN empleados e ON e.id = l.empleado_id
                LEFT JOIN historial_areas ha ON e.id = ha.empleado_id AND ha.validado = 1 AND l.fecha >= ha.fecha_desde
                    AND (ha.fecha_hasta IS NULL OR ha.fecha_hasta = '' OR l.fecha <= ha.fecha_hasta)
                LEFT JOIN areas ar ON ha.area_id = ar.id
                WHERE l.fecha BETWEEN ? AND ? AND (COALESCE(l.cerrado, 0) = 0 OR EXISTS (SELECT 1 {choca})){' AND ar.nombre = ?' if con_area else ''}
                ORDER BY e.apellido_paterno, l.fecha""", (desde, hasta) + ((area,) if con_area else ()))
        return list({r['id']: dict(r) for r in filas if not libreta_es_inasistencia(r)}.values())

    async def upsert_libreta_180h(self, data: Dict[str, Any]) -> None:
        """
        Guarda o actualiza los 96 slots y cómputos de la libreta Art. 25 bis.
        """
        slots_str = json.dumps(data['slots_96']) if isinstance(data['slots_96'], list) else str(data['slots_96'])
        # La patente del día se escribe solo si viene en los datos; si no, se conserva la guardada
        con_patente = 'patente_origen' in data or 'patente' in data
        query = """
            INSERT INTO libreta_art25bis_dias (
                empleado_id, fecha, slots_96,
                minutos_conduccion, minutos_espera, minutos_auxiliares, minutos_descanso,
                minutos_efectivos, cerrado, validador_id, observaciones""" + (", patente, vehiculo_id, patente_origen" if con_patente else "") + """, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?""" + (", ?, ?, ?" if con_patente else "") + """, datetime('now'))
            ON CONFLICT(empleado_id, fecha) DO UPDATE SET
                slots_96=excluded.slots_96,
                minutos_conduccion=excluded.minutos_conduccion,
                minutos_espera=excluded.minutos_espera,
                minutos_auxiliares=excluded.minutos_auxiliares,
                minutos_descanso=excluded.minutos_descanso,
                minutos_efectivos=excluded.minutos_efectivos,
                cerrado=excluded.cerrado,
                validador_id=excluded.validador_id,
                observaciones=excluded.observaciones,""" + ("""
                patente=excluded.patente,
                vehiculo_id=excluded.vehiculo_id,
                patente_origen=excluded.patente_origen,""" if con_patente else "") + """
                updated_at=datetime('now')
        """
        params = (
            data['empleado_id'],
            data['fecha'],
            slots_str,
            data.get('minutos_conduccion', 0),
            data.get('minutos_espera', 0),
            data.get('minutos_auxiliares', 0),
            data.get('minutos_descanso', 0),
            data.get('minutos_efectivos', 0),
            data.get('cerrado', 0),
            data.get('validador_id'),
            data.get('observaciones', '')
        ) + ((data.get('patente'), data.get('vehiculo_id'), data.get('patente_origen')) if con_patente else ())
        try:
            await self.db.execute(query, params)
        except Exception as e:
            err_msg = str(e).lower()
            if "does not exist" in err_msg or "no such table" in err_msg:
                logger.warning(f"⚠️ Tabla 'libreta_art25bis_dias' no existe al hacer upsert. Auto-creando: {e}")
                await self._ensure_libreta_table()
                await self.db.execute(query, params)
            else:
                logger.error(f"❌ Error en upsert_libreta_180h: {e}")
                raise

    async def delete_libreta_180h(self, empleado_id: int, fecha: str) -> bool:
        """
        Elimina el registro de la libreta Art. 25 bis para un empleado y fecha.
        """
        query = "DELETE FROM libreta_art25bis_dias WHERE empleado_id = ? AND fecha = ?"
        try:
            await self.db.execute(query, (empleado_id, fecha))
            return True
        except Exception as e:
            err_msg = str(e).lower()
            if "does not exist" in err_msg or "no such table" in err_msg:
                return True
            logger.error(f"❌ Error en delete_libreta_180h: {e}")
            return False

    async def _ensure_acompanantes_table(self) -> None:
        """Crea la tabla libreta_acompanantes (peonetas que copian la libreta del chofer)."""
        try:
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS libreta_acompanantes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chofer_id INTEGER NOT NULL,
                    fecha TEXT NOT NULL,
                    acompanante_id INTEGER NOT NULL,
                    UNIQUE(chofer_id, fecha, acompanante_id)
                )
            """)
            await self.db.clear_schema_cache()
        except Exception as e:
            logger.error(f"❌ Error en _ensure_acompanantes_table: {e}")

    async def get_acompanantes_180h(self, chofer_id: int, fecha: str) -> List[int]:
        """IDs de los acompañantes (peonetas) asignados al chofer en la fecha."""
        query = "SELECT acompanante_id FROM libreta_acompanantes WHERE chofer_id = ? AND fecha = ? ORDER BY id"
        try:
            rows = await self.db.fetch_all(query, (chofer_id, fecha))
        except Exception as e:
            err_msg = str(e).lower()
            if "does not exist" in err_msg or "no such table" in err_msg:
                await self._ensure_acompanantes_table()
                return []
            logger.error(f"❌ Error en get_acompanantes_180h: {e}")
            return []
        return [int(r['acompanante_id']) for r in rows]

    async def get_chofer_de_acompanante_180h(self, acompanante_id: int, fecha: str) -> Optional[int]:
        """ID del chofer al que el empleado está enlazado como acompañante (peoneta) en la fecha, o None."""
        try:
            row = await self.db.fetch_one(
                "SELECT chofer_id FROM libreta_acompanantes WHERE acompanante_id = ? AND fecha = ? ORDER BY id LIMIT 1",
                (acompanante_id, fecha))
        except Exception as e:
            err_msg = str(e).lower()
            if "does not exist" in err_msg or "no such table" in err_msg:
                await self._ensure_acompanantes_table()
                return None
            logger.error(f"❌ Error en get_chofer_de_acompanante_180h: {e}")
            return None
        return int(row['chofer_id']) if row else None

    async def get_acompanantes_ocupados_180h(self, fecha: str, excluir_chofer_id: int) -> Dict[int, int]:
        """{acompanante_id: chofer_id} de peonetas ya asignados a OTRO chofer en la fecha."""
        query = "SELECT acompanante_id, chofer_id FROM libreta_acompanantes WHERE fecha = ? AND chofer_id <> ?"
        try:
            rows = await self.db.fetch_all(query, (fecha, excluir_chofer_id))
        except Exception as e:
            err_msg = str(e).lower()
            if "does not exist" in err_msg or "no such table" in err_msg:
                await self._ensure_acompanantes_table()
                return {}
            logger.error(f"❌ Error en get_acompanantes_ocupados_180h: {e}")
            return {}
        return {int(r['acompanante_id']): int(r['chofer_id']) for r in rows}

    async def set_acompanantes_180h(self, chofer_id: int, fecha: str, ids: List[int]) -> None:
        """Reemplaza la lista de acompañantes del chofer en la fecha."""
        await self._ensure_acompanantes_table()
        await self.db.execute("DELETE FROM libreta_acompanantes WHERE chofer_id = ? AND fecha = ?", (chofer_id, fecha))
        for aid in ids:
            await self.db.execute(
                "INSERT INTO libreta_acompanantes (chofer_id, fecha, acompanante_id) VALUES (?, ?, ?)",
                (chofer_id, fecha, aid))

    async def get_libretas_periodo(self, empleado_id: int, fecha_inicio: str, fecha_fin: str) -> List[Dict[str, Any]]:
        """
        Obtiene todas las libretas de un empleado en un rango de fechas.
        """
        query = """
            SELECT * FROM libreta_art25bis_dias
            WHERE empleado_id = ? AND fecha BETWEEN ? AND ?
            ORDER BY fecha ASC
        """
        try:
            return await self.db.fetch_all(query, (empleado_id, fecha_inicio, fecha_fin))
        except Exception as e:
            err_msg = str(e).lower()
            if "does not exist" in err_msg or "no such table" in err_msg:
                await self._ensure_libreta_table()
                return await self.db.fetch_all(query, (empleado_id, fecha_inicio, fecha_fin))
            logger.error(f"❌ Error en get_libretas_periodo: {e}")
            return []

    async def get_asistencias_periodo(self, fecha_inicio: str, fecha_fin: str, area: str = None, empleado_id: int = None, turno_id: int = None, areas_permitidas: Optional[List[str]] = None, empleado_ids: Optional[List[int]] = None) -> List[Dict[str, Any]]:
        """
        Obtiene listado de asistencias procesadas para reportes, matriz o calendario.
        Visibilidad controlada por historial de áreas y vigencia legal del contrato.
        
        [REGLA INVIOLABLE]: Solo se muestran registros cuya fecha esté contenida
        dentro de la vigencia de la ficha maestra (fecha_ingreso → fecha_salida).
        Esto impide que la grilla muestre asistencias de empleados fuera de contrato.
        """
        query = """
            SELECT 
                a.id as asistencia_id, a.fecha, e.id as empleado_id, a.estado, a.observaciones,
                a.hora_entrada_real, a.hora_salida_real, a.minutos_atraso, a.minutos_colacion, a.minutos_colacion_real, a.horas_trabajadas, 
                a.minutos_deuda, a.minutos_extra_bruto, a.minutos_espera,
                a.minutos_extra_mas2, a.minutos_extra_llamado, a.minutos_extra_esp,
                he.minutos_autorizados as minutos_extra_autorizados,
                he.estado as estado_he,
                a.minutos_salida_adelantada, a.minutos_exceso_colacion, a.minutos_colacion_auto, a.minutos_permiso_personal_deuda, a.updated_at,
                a.horas_teoricas, a.hora_entrada_teorica, a.hora_salida_teorica, a.turno_asignado_id,
                a.hora_salida_colacion, a.hora_entrada_colacion, a.hora_inicio_permiso, a.hora_termino_permiso, a.minutos_permisos_detectados,
                a.tiene_atraso, a.tiene_salida_adelantada, a.tiene_permiso, a.deuda_condonada,
                e.nombre, e.apellido_paterno, e.apellido_materno, e.rut, a_table.nombre as area, e.activo,
                t.nombre as turno_nombre,
                td.etiqueta_bloque
            FROM asistencias a
            JOIN empleados e ON a.empleado_id = e.id
            LEFT JOIN horas_extras he ON he.empleado_id = a.empleado_id AND he.fecha = a.fecha
            LEFT JOIN historial_areas h ON e.id = h.empleado_id 
                AND a.fecha BETWEEN h.fecha_desde AND COALESCE(h.fecha_hasta, '2099-12-31')
            LEFT JOIN areas a_table ON h.area_id = a_table.id
            LEFT JOIN turnos t ON a.turno_asignado_id = t.id
            LEFT JOIN turno_dias td ON td.turno_id = a.turno_asignado_id 
                AND td.num_semana = a.num_semana_ganadora 
                AND td.dia_semana = (CASE strftime('%w', a.fecha) WHEN '0' THEN 6 ELSE CAST(strftime('%w', a.fecha) AS INTEGER) - 1 END)
            WHERE a.fecha BETWEEN ? AND ?
              AND a.fecha >= COALESCE(e.fecha_ingreso, '1900-01-01')
              AND a.fecha <= COALESCE(e.fecha_salida, '2099-12-31')
              AND (e.excluido_asistencia = 0 OR e.excluido_asistencia IS NULL)
        """
        params = [fecha_inicio, fecha_fin]
        
        # Security Data Scoping (RLS) - SegÃºn Historial
        if areas_permitidas is not None:
            if not areas_permitidas:
                return []
            if area and area not in areas_permitidas:
                return []
            
            placeholders = ",".join(["?"] * len(areas_permitidas))
            query += f" AND a_table.nombre IN ({placeholders})"
            params.extend(areas_permitidas)
        
        if area:
            query += " AND a_table.nombre = ?"
            params.append(area)
            
        if empleado_id:
            query += " AND e.id = ?"
            params.append(empleado_id)

        if empleado_ids:
            placeholders = ",".join(["?"] * len(empleado_ids))
            query += f" AND e.id IN ({placeholders})"
            params.extend(empleado_ids)

        if turno_id:
            query += " AND a.turno_asignado_id = ?"
            params.append(turno_id)

        query += " ORDER BY e.apellido_paterno ASC, e.apellido_materno ASC, e.nombre ASC, a.fecha ASC"
        return await self.db.fetch_all(query, tuple(params))

    async def get_period_stats(self, fecha_inicio: str, fecha_fin: str, areas_permitidas: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """
        Obtiene estadÃ­sticas diarias agrupadas por fecha para el periodo (Charts).
        Usa historial de Ã¡reas para el filtrado RLS.
        """
        query = """
            SELECT 
                a.fecha,
                COUNT(*) as total,
                SUM(CASE WHEN a.estado NOT IN ('INASISTENCIA','LIBRE','FERIADO','JORNADA_ESPECIAL','EXTRA') THEN 1 ELSE 0 END) as presentes,
                SUM(CASE WHEN a.tiene_atraso = 1 THEN 1 ELSE 0 END) as atrasos,
                SUM(CASE WHEN a.tiene_salida_adelantada = 1 THEN 1 ELSE 0 END) as salidas_adelantadas,
                SUM(CASE WHEN a.tiene_permiso = 1 THEN 1 ELSE 0 END) as permisos,
                SUM(CASE WHEN a.estado = 'INASISTENCIA' THEN 1 ELSE 0 END) as inasistencias,
                SUM(CASE WHEN a.estado = 'ANOMALIA' THEN 1 ELSE 0 END) as anomalias
            FROM asistencias a
            JOIN empleados e ON a.empleado_id = e.id
            JOIN historial_areas h ON e.id = h.empleado_id 
                AND a.fecha BETWEEN h.fecha_desde AND COALESCE(h.fecha_hasta, '2099-12-31')
            LEFT JOIN areas a_table ON h.area_id = a_table.id
            WHERE a.fecha BETWEEN ? AND ?
        """
        params = [fecha_inicio, fecha_fin]

        if areas_permitidas:
            placeholders = ",".join(["?"] * len(areas_permitidas))
            query += f" AND a_table.nombre IN ({placeholders})"
            params.extend(areas_permitidas)

        query += " GROUP BY a.fecha ORDER BY a.fecha ASC"
        rows = await self.db.fetch_all(query, tuple(params))
        return [dict(row) for row in rows]

    async def get_ultimo_cierre_periodo(self, tipo: str = 'RRHH') -> Optional[Dict[str, Any]]:
        """Obtiene el Ãºltimo periodo cerrado para sugerir el siguiente"""
        query = "SELECT * FROM cierres_periodos WHERE tipo_cierre = ? ORDER BY fecha_fin DESC LIMIT 1"
        return await self.db.fetch_one(query, (tipo,))

    # ── Consultas de solo lectura que vivían en routers/asistencia.py (etapa 4 de la auditoría, sin cambios) ──

    async def get_anomalias_de_bloqueo(self, fecha: str, fecha_inicio_mes: str,
                                       areas_permitidas: Optional[List[str]]) -> List[Dict[str, Any]]:
        """Personas activas con marcas y sin turno vigente en el mes (bloquean la grilla). `areas_permitidas` None = todas."""
        area_filter = ""
        if areas_permitidas:
            placeholders = ",".join("?" for _ in areas_permitidas)
            area_filter = f"AND a_table.nombre IN ({placeholders})"

        # Bloqueo solo por ausencia de turno asignado, no por marcaciones.
        # Regla: Si tienes turno asignado -> apareces en la grilla. Las marcaciones no determinan acceso.
        # Las marcaciones antes del turno no pueden existir (regla de negocio: se sincronizan desde la
        # fecha de asignacion de turno). Solo se bloquea si el empleado activo carece de turno vigente,
        # o si tiene marcas biometricas sin ningun turno registrado en el sistema (incorporacion anomala).
        query = f"""
            WITH anomalias AS (
                -- CRITICA (v6): Empleado con marcas fisicas Y sin ningun turno en el sistema
                -- (situacion imposible segun regla de negocio, pero auditable)
                SELECT 
                    e.id, 
                    e.rut, 
                    e.nombre, 
                    e.apellido_paterno, 
                    e.apellido_materno,
                    e.cargo,
                    a_table.nombre as area, 
                    MIN(DATE(l.fecha_hora)) as fecha,
                    'CRITICA' as tipo_anomalia
                FROM logs_raw l
                JOIN empleados e ON l.empleado_id = e.id
                JOIN historial_areas h ON e.id = h.empleado_id
                LEFT JOIN areas a_table ON h.area_id = a_table.id
                WHERE h.es_actual = 1 AND e.activo = 1
                  {area_filter}
                  AND l.fecha_hora >= ? AND l.fecha_hora <= ?
                  AND e.id NOT IN (
                      SELECT empleado_id FROM asignacion_turnos
                      WHERE fecha_fin IS NULL OR fecha_fin >= ?
                  )
                GROUP BY e.id, e.rut, e.nombre, e.apellido_paterno, e.apellido_materno, e.cargo, a_table.nombre

                UNION ALL

                -- PREVENTIVA: Empleado activo sin turno vigente Y con marcaciones reales en DB.
                -- FIX BATCH ONBOARDING: Se excluyen empleados sin marcaciones para evitar
                -- falsos positivos cuando emp2/emp3 están en proceso de onboarding batch
                -- y aún no han recibido su turno ni tienen marcaciones descargadas.
                SELECT 
                    e.id, 
                    e.rut, 
                    e.nombre, 
                    e.apellido_paterno, 
                    e.apellido_materno,
                    e.cargo,
                    a_table.nombre as area, 
                    '{fecha_inicio_mes}' as fecha,
                    'PREVENTIVA' as tipo_anomalia
                FROM empleados e
                JOIN historial_areas h ON e.id = h.empleado_id
                LEFT JOIN areas a_table ON h.area_id = a_table.id
                WHERE h.es_actual = 1 AND e.activo = 1
                  {area_filter}
                  AND e.id NOT IN (
                      SELECT empleado_id FROM asignacion_turnos 
                      WHERE (fecha_fin IS NULL OR fecha_fin >= ?)
                  )
                  AND EXISTS (
                      -- Solo bloquear si el empleado ya tiene marcaciones en el sistema
                      SELECT 1 FROM logs_raw lr
                      WHERE lr.empleado_id = e.id
                        AND lr.fecha_hora >= ? AND lr.fecha_hora <= ?
                  )
            )
            SELECT 
                id, rut, nombre, apellido_paterno, apellido_materno, cargo, area,
                MIN(fecha) as fecha,
                MIN(tipo_anomalia) as tipo_anomalia
            FROM anomalias
            GROUP BY id, rut, nombre, apellido_paterno, apellido_materno, cargo, area
            ORDER BY MIN(fecha) ASC, apellido_paterno ASC, apellido_materno ASC, nombre ASC
        """
    
        # Consolidación de parámetros para las 2 sub-queries (CRÍTICA y PREVENTIVA)
        # Query CRITICA: areas + fecha_inicio_mes + fecha + fecha (NOT IN vigente)
        # Query PREVENTIVA: areas + fecha (NOT IN vigente) + fecha_inicio_mes + fecha (EXISTS marcaciones)
        final_params = []
        # Parámetros Query CRITICA (Marcas sin turno en absoluto)
        if areas_permitidas:
            final_params.extend(areas_permitidas)
        final_params.extend([f"{fecha_inicio_mes} 00:00:00", f"{fecha} 23:59:59", fecha])
    
        # Parámetros Query PREVENTIVA (Activos sin turno vigente Y con marcaciones reales)
        if areas_permitidas:
            final_params.extend(areas_permitidas)
        final_params.extend([fecha, f"{fecha_inicio_mes} 00:00:00", f"{fecha} 23:59:59"])
        return await self.db.fetch_all(query, final_params)

    async def get_ultimo_cambio(self, fecha_inicio: str, fecha_fin: str, area: Optional[str],
                                areas_permitidas: Optional[List[str]]) -> Optional[Dict[str, Any]]:
        """Última actualización y cantidad de jornadas del rango (la grilla recarga si cambian)."""
        # Build query with optional area filter
        area_filter = ""
        params: list = [fecha_inicio, fecha_fin]
        if area:
            area_filter = """
                AND a.empleado_id IN (
                    SELECT ha.empleado_id FROM historial_areas ha
                    JOIN areas ar ON ar.id = ha.area_id
                    WHERE ha.es_actual = 1 AND ar.nombre = ?
                )
            """
            params.append(area)

        # RLS: filter by user's allowed areas
        rls_filter = ""
        if areas_permitidas:
            placeholders = ",".join("?" for _ in areas_permitidas)
            rls_filter = f"""
                AND a.empleado_id IN (
                    SELECT ha2.empleado_id FROM historial_areas ha2
                    JOIN areas ar2 ON ar2.id = ha2.area_id
                    WHERE ha2.es_actual = 1 AND ar2.nombre IN ({placeholders})
                )
            """
            params.extend(areas_permitidas)

        return await self.db.fetch_one(f"""
            SELECT
                MAX(a.updated_at) as last_update,
                COUNT(*) as total_records
            FROM asistencias a
            WHERE a.fecha BETWEEN ? AND ?
            {area_filter}
            {rls_filter}
        """, params)

    async def get_resumen_marcas_crudas(self) -> Optional[Dict[str, Any]]:
        return await self.db.fetch_one("SELECT MAX(id) as max_raw_id, COUNT(*) as count_raw FROM logs_raw")

    async def get_inasistencias_sin_consumir(self, empleado_id: int, fecha_origen: Optional[str]) -> List[Dict[str, Any]]:
        """Inasistencias (o faltas) de un empleado que no se han usado para compensar, salvo la del día de origen."""
        return await self.db.fetch_all("""
            SELECT a.fecha, a.estado, a.observaciones
            FROM asistencias a
            WHERE a.empleado_id = ?
              AND a.estado IN ('INASISTENCIA', 'FALTA')
              AND (a.marcas_consumidas_ids IS NULL OR a.marcas_consumidas_ids = '[]')
              AND a.fecha != ?
            ORDER BY a.fecha ASC
        """, (empleado_id, fecha_origen or ''))

    async def get_justificacion_del_dia(self, empleado_id: int, fecha: str) -> Optional[Dict[str, Any]]:
        """Una justificación (licencia, vacaciones…) del empleado que cubra ese día."""
        return await self.db.fetch_one("""
            SELECT id FROM justificaciones
            WHERE empleado_id = ? AND ? BETWEEN fecha_inicio AND fecha_fin
        """, (empleado_id, fecha))

    async def borrar_asistencias_y_horas_extras(self, empleado_id: int, fecha_inicio: str, fecha_fin: str) -> None:
        """Borra las jornadas y horas extra de un empleado entre dos fechas (al marcar su cargo como Artículo 22)."""
        await self.db.execute("DELETE FROM asistencias WHERE empleado_id = ? AND fecha BETWEEN ? AND ?", (empleado_id, fecha_inicio, fecha_fin))
        await self.db.execute("DELETE FROM horas_extras WHERE empleado_id = ? AND fecha BETWEEN ? AND ?", (empleado_id, fecha_inicio, fecha_fin))

    async def get_cierre_by_id(self, cierre_id: int) -> Optional[Dict[str, Any]]:
        """Un registro de cierre por su id (para reabrirlo)."""
        return await self.db.fetch_one("SELECT * FROM cierres_periodos WHERE id = ?", (cierre_id,))

    async def eliminar_cierre(self, cierre_id: int) -> None:
        """Borra un registro de cierre: así se reabre el período de esa área. Los bonos guardados al cerrar también se
        borran (al cerrar de nuevo se guardan otra vez)."""
        if await self.db.table_exists("bonos_cierre"):
            await self.db.execute("DELETE FROM bonos_cierre WHERE cierre_id = ?", (cierre_id,))
        await self.db.execute("DELETE FROM cierres_periodos WHERE id = ?", (cierre_id,))

    # ── Bonos guardados al cerrar (etapa B5 del plan de bonos) ──
    async def guardar_bonos_cierre(self, cierre_id: int, bonos_por_persona: Dict[Any, Dict[str, Any]]) -> int:
        import json
        ops = [("DELETE FROM bonos_cierre WHERE cierre_id = ?", (cierre_id,))]
        for emp_id, bonos in bonos_por_persona.items():
            for bono, r in (bonos or {}).items():
                ops.append(("INSERT INTO bonos_cierre (cierre_id, empleado_id, bono, aplica, califica, monto, resultado) VALUES (?, ?, ?, ?, ?, ?, ?)",
                            (cierre_id, int(emp_id), bono, 1 if r.get("aplica") else 0, 1 if r.get("califica") else 0,
                             float(r.get("monto") or 0), json.dumps(r, ensure_ascii=False, default=str))))
        await self.db.execute_batch(ops)
        return len(ops) - 1

    async def get_bonos_cierre(self, fecha_inicio: str, fecha_fin: str, area: str) -> Optional[Dict[int, Dict[str, Any]]]:
        """Los bonos guardados al cerrar ese tramo del área, por persona; None si el área no está cerrada en ese tramo o
        se cerró antes de guardar los bonos (Mayo a Octubre 2026)."""
        import json
        if not area or not await self.db.table_exists("bonos_cierre"):
            return None
        c = await self.db.fetch_one("SELECT id FROM cierres_periodos WHERE area = ? AND fecha_inicio = ? AND fecha_fin = ? ORDER BY id DESC LIMIT 1",
                                    (area, fecha_inicio, fecha_fin))
        if not c:
            return None
        filas = await self.db.fetch_all("SELECT empleado_id, bono, resultado FROM bonos_cierre WHERE cierre_id = ?", (c["id"],))
        if not filas:
            return None
        out: Dict[int, Dict[str, Any]] = {}
        for f in filas:
            out.setdefault(int(f["empleado_id"]), {})[f["bono"]] = json.loads(f["resultado"] or "{}")
        return out

    async def get_cierres_historial(self, limit: int = 12) -> List[Dict[str, Any]]:
        """El historial de cierres, del más nuevo al más antiguo, con el nombre de su período (mes_cierre, «Julio 2026»).
        limit <= 0 trae todos (la ventana Historial de cierres los muestra todos, para poder reabrir cualquiera)."""
        query = ("SELECT c.*, p.mes_cierre FROM cierres_periodos c LEFT JOIN periodos_rrhh p "
                 "ON p.fecha_inicio = c.fecha_inicio AND p.fecha_fin = c.fecha_fin ORDER BY c.fecha_fin DESC, c.area")
        if limit and limit > 0:
            return await self.db.fetch_all(query + " LIMIT ?", (limit,))
        return await self.db.fetch_all(query)


    async def check_fecha_cerrada(self, fecha: str, empleado_id: int = None) -> bool:
        """
        Verifica si una fecha pertenece a un periodo cerrado.
        Si se provee empleado_id, valida específicamente si SU área está cerrada.
        """
        if not empleado_id:
            query = "SELECT COUNT(*) as count FROM cierres_periodos WHERE ? BETWEEN fecha_inicio AND fecha_fin"
            res = await self.db.fetch_one(query, (fecha,))
            return res['count'] > 0 if res else False

        # Caso Específico por Empleado (Verifica Área en esa fecha)
        query = """
            SELECT COUNT(*) as count 
            FROM cierres_periodos cp
            WHERE ? BETWEEN cp.fecha_inicio AND cp.fecha_fin
            AND (
                cp.area IS NULL 
                OR cp.area = (
                    SELECT a_table.nombre FROM historial_areas h 
                    LEFT JOIN areas a_table ON h.area_id = a_table.id
                    WHERE h.empleado_id = ? 
                    AND ? BETWEEN h.fecha_desde AND COALESCE(h.fecha_hasta, '2099-12-31')
                    LIMIT 1
                )
            )
        """
        res = await self.db.fetch_one(query, (fecha, empleado_id, fecha))
        return res['count'] > 0 if res else False

    async def check_rango_cerrado(self, fecha_inicio: str, fecha_fin: str, empleado_id: int = None) -> bool:
        """
        Verifica si un rango de fechas se superpone con un periodo cerrado.
        Si se provee empleado_id, valida específicamente si SU área está cerrada.
        """
        if not empleado_id:
            query = "SELECT COUNT(*) as count FROM cierres_periodos WHERE fecha_inicio <= ? AND fecha_fin >= ?"
            res = await self.db.fetch_one(query, (fecha_fin, fecha_inicio))
            return res['count'] > 0 if res else False

        # Caso Específico por Empleado (Verifica Área)
        query = """
            SELECT COUNT(*) as count 
            FROM cierres_periodos cp
            WHERE cp.fecha_inicio <= ? AND cp.fecha_fin >= ?
            AND (
                cp.area IS NULL 
                OR cp.area = (
                    SELECT a_table.nombre FROM historial_areas h 
                    LEFT JOIN areas a_table ON h.area_id = a_table.id
                    WHERE h.empleado_id = ? 
                    AND cp.fecha_fin >= h.fecha_desde AND cp.fecha_inicio <= COALESCE(h.fecha_hasta, '2099-12-31')
                    LIMIT 1
                )
            )
        """
        res = await self.db.fetch_one(query, (fecha_fin, fecha_inicio, empleado_id))
        return res['count'] > 0 if res else False

    async def delete_before_date(self, empleado_id: int, start_date: date) -> int:
        """Elimina todos los registros de asistencia de un empleado anteriores a una fecha especÃ­fica"""
        query = "DELETE FROM asistencias WHERE empleado_id = ? AND fecha < ?"
        cursor = await self.db.execute(query, [empleado_id, start_date.isoformat()])
        return cursor.rowcount

    async def get_intercambio_por_fecha(self, empleado_id: int, fecha: str) -> Optional[Dict[str, Any]]:
        """Busca si una fecha pertenece a un intercambio aprobado para un empleado (como solicitante o receptor)."""
        query = """
            SELECT * FROM intercambios_dias 
            WHERE (empleado_solicitante_id = ? OR empleado_receptor_id = ?)
              AND (fecha_origen = ? OR fecha_destino = ?)
              AND estado = 'APROBADO'
        """
        return await self.db.fetch_one(query, (empleado_id, empleado_id, fecha, fecha))

    async def get_intercambios(self, fecha_inicio: str, fecha_fin: str) -> List[Dict[str, Any]]:
        """Obtiene la lista de intercambios en un rango de fechas (considerando fecha_origen o fecha_destino)."""
        query = """
            SELECT i.id, i.empleado_solicitante_id AS empleado_id, i.empleado_solicitante_id, i.empleado_receptor_id,
                   i.fecha_origen, i.fecha_destino, i.motivo AS observaciones, i.estado, i.created_at,
                   es.nombre AS nombre_solicitante, es.apellido_paterno AS apellido_solicitante, es.rut AS rut_solicitante,
                   er.nombre AS nombre_receptor, er.apellido_paterno AS apellido_receptor, er.rut AS rut_receptor,
                   a.nombre AS area_nombre
            FROM intercambios_dias i
            JOIN empleados es ON i.empleado_solicitante_id = es.id
            JOIN empleados er ON i.empleado_receptor_id = er.id
            LEFT JOIN historial_areas ha ON es.id = ha.empleado_id AND ha.es_actual = 1 AND ha.validado = 1
            LEFT JOIN areas a ON ha.area_id = a.id
            WHERE (i.fecha_origen BETWEEN ? AND ?) OR (i.fecha_destino BETWEEN ? AND ?)
            ORDER BY i.created_at DESC
        """
        return await self.db.fetch_all(query, (fecha_inicio, fecha_fin, fecha_inicio, fecha_fin))

    async def create_intercambio(self, data: Dict[str, Any]) -> int:
        """Crea un nuevo intercambio de dias."""
        query = """
            INSERT INTO intercambios_dias
                (empleado_solicitante_id, empleado_receptor_id, fecha_origen, fecha_destino, motivo, estado, aprobado_por)
            VALUES (?, ?, ?, ?, ?, 'APROBADO', ?)
        """
        params = (
            data['empleado_solicitante_id'],
            data['empleado_receptor_id'],
            data['fecha_origen'],
            data['fecha_destino'],
            data.get('motivo'),
            data.get('usuario_id')
        )
        cursor = await self.db.execute(query, params)
        return cursor.lastrowid

    # ── Marcas manuales (vivían en routers/asistencia.py; etapa 4 de la auditoría, mismo texto de cada consulta) ──

    async def get_ultima_marca_del_dia(self, empleado_id: int, fecha: str) -> Optional[Dict[str, Any]]:
        """La última marca de un día, con el tipo ya corregido por una persona (si lo hubo)."""
        return await self.db.fetch_one(
            f"SELECT fecha_hora, tipo FROM {LOGS_CON_TIPO_CORREGIDO} WHERE empleado_id = ? AND substr(fecha_hora,1,10) = ? "
            "ORDER BY fecha_hora DESC LIMIT 1", (empleado_id, fecha))

    async def get_patentes_de_libreta(self, ids: List[int], desde: str, hasta: str) -> List[Dict[str, Any]]:
        """Los días con camión anotado en la libreta del Art. 25 bis, de esos choferes y en ese tramo (para la velocidad
        del GPS de su camión en la grilla). Se movió del router de Asistencia sin cambios."""
        marcas = ",".join("?" for _ in ids)
        return await self.db.fetch_all(
            f"SELECT empleado_id, fecha, patente FROM libreta_art25bis_dias WHERE empleado_id IN ({marcas}) AND fecha >= ? AND fecha <= ? AND COALESCE(patente,'') <> ''",
            (*ids, desde, hasta))

    async def get_marcas_del_dia_en_orden(self, empleado_id: int, fecha: str) -> List[Dict[str, Any]]:
        """Las marcas de un día en orden, con el tipo ya corregido por una persona (sin las que «No se usa»)."""
        return await self.db.fetch_all(
            f"SELECT fecha_hora, tipo FROM {LOGS_CON_TIPO_CORREGIDO} WHERE empleado_id = ? AND substr(fecha_hora,1,10) = ? "
            "ORDER BY fecha_hora", (empleado_id, fecha))

    async def get_marcas_del_reloj_del_dia(self, empleado_id: int, fecha: str) -> List[Dict[str, Any]]:
        """Las marcas del reloj (no manuales) de un día."""
        return await self.db.fetch_all(
            "SELECT id, tipo FROM logs_raw WHERE empleado_id = ? AND substr(fecha_hora,1,10) = ? AND manual = 0",
            (empleado_id, fecha)
        )

    async def insertar_marca_manual(self, empleado_id: int, rut: str, fecha_hora: str, tipo: str, observaciones: str,
                                    hash_original: str, usuario_id: Optional[int]) -> None:
        """Guarda una marca manual (si ya existe la misma, no hace nada)."""
        query = """
            INSERT OR IGNORE INTO logs_raw (empleado_id, rut, fecha_hora, tipo, manual, observaciones, hash_original, usuario_id)
            VALUES (?, ?, ?, ?, 1, ?, ?, ?)
        """
        await self.db.execute(query, (empleado_id, rut, fecha_hora, tipo, observaciones, hash_original, usuario_id))

    async def get_marcas_entre(self, empleado_id: int, desde: str, hasta: str) -> List[Dict[str, Any]]:
        """Marcas entre dos momentos, con el tipo corregido y también las que una persona dejó como «No se usa»."""
        return await self.db.fetch_all(
            f"SELECT id, fecha_hora, tipo, tipo_original, manual, equipo FROM {LOGS_CON_TIPO_CORREGIDO_Y_SIN_USO} "
            "WHERE empleado_id = ? AND fecha_hora BETWEEN ? AND ? ORDER BY fecha_hora ASC",
            (empleado_id, desde, hasta))

    async def get_marcas_usadas_por_dia(self, empleado_id: int, fechas: tuple) -> List[Dict[str, Any]]:
        """Qué marcas usó el cálculo de cada uno de esos días."""
        lugares = ", ".join("?" for _ in fechas)
        return await self.db.fetch_all(
            f"SELECT fecha, marcas_consumidas_ids FROM asistencias WHERE empleado_id = ? AND fecha IN ({lugares})",
            (empleado_id,) + tuple(fechas))

    async def get_tipos_de_marcas(self, ids: List[int], empleado_id: int) -> List[Dict[str, Any]]:
        """El tipo original (del reloj o de quien la ingresó) de esas marcas, solo si son de ese empleado."""
        ph = ",".join("?" * len(ids))
        return await self.db.fetch_all(f"SELECT id, tipo FROM logs_raw WHERE id IN ({ph}) AND empleado_id = ?", tuple(ids) + (empleado_id,))

    async def quitar_correccion_de_tipo(self, log_id: int) -> None:
        await self.db.execute("DELETE FROM logs_tipo_override WHERE log_id = ?", (log_id,))

    async def corregir_tipo(self, log_id: int, tipo: str, usuario_id: Optional[int]) -> None:
        """Una persona fija si la marca es Entrada, Salida o «No se usa» (la marca del reloj no se toca)."""
        await self.db.execute("INSERT INTO logs_tipo_override (log_id, tipo, usuario_id) VALUES (?, ?, ?)",
                              (log_id, tipo, usuario_id))

    async def get_marca(self, log_id: int) -> Optional[Dict[str, Any]]:
        return await self.db.fetch_one(
            "SELECT id, empleado_id, fecha_hora, tipo, manual, observaciones, usuario_id, created_at FROM logs_raw WHERE id = ?", (log_id,))

    async def borrar_marca_manual(self, log_id: int) -> None:
        """Borra una marca solo si es manual (las del reloj nunca se borran)."""
        await self.db.execute("DELETE FROM logs_raw WHERE id = ? AND manual = 1", (log_id,))

    async def get_marcas_manuales_del_dia(self, empleado_id: int, fecha_like: str) -> List[Dict[str, Any]]:
        return await self.db.fetch_all(
            "SELECT id, fecha_hora, tipo, observaciones, usuario_id, created_at FROM logs_raw WHERE empleado_id = ? AND manual = 1 AND fecha_hora LIKE ?",
            (empleado_id, fecha_like))

    async def borrar_marcas_manuales_del_dia(self, empleado_id: int, fecha_like: str) -> None:
        query = """
            DELETE FROM logs_raw
            WHERE empleado_id = ? AND manual = 1 AND fecha_hora LIKE ?
        """
        await self.db.execute(query, (empleado_id, fecha_like))

    async def get_intercambio_by_id(self, intercambio_id: int) -> Optional[Dict[str, Any]]:
        return await self.db.fetch_one("SELECT * FROM intercambios_dias WHERE id = ?", (intercambio_id,))

    async def delete_intercambio(self, intercambio_id: int) -> None:
        """Elimina un intercambio de dÃ­as."""
        query = "DELETE FROM intercambios_dias WHERE id = ?"
        await self.db.execute(query, (intercambio_id,))

    # ═══════════════════════════════════════════════════════════════════
    # COMPENSACIONES DE INASISTENCIA CON HORAS EXTRAS (HE)
    # ═══════════════════════════════════════════════════════════════════

    async def get_periodo_por_fecha(self, fecha: str) -> Dict[str, Any]:
        """Encuentra el inicio y fin del periodo RRHH para la fecha dada."""
        query = "SELECT * FROM periodos_rrhh WHERE ? BETWEEN fecha_inicio AND fecha_fin LIMIT 1"
        row = await self.db.fetch_one(query, (fecha,))
        if row:
            return dict(row)
        
        # Fallback a mes calendario
        try:
            dt = datetime.strptime(fecha[:10], "%Y-%m-%d")
            import calendar
            last_day = calendar.monthrange(dt.year, dt.month)[1]
            return {
                "fecha_inicio": f"{dt.year:04d}-{dt.month:02d}-01",
                "fecha_fin": f"{dt.year:04d}-{dt.month:02d}-{last_day:02d}",
                "mes_cierre": f"{dt.year:04d}-{dt.month:02d}"
            }
        except Exception as e:
            logger.error(f"Error parseando fecha para fallback de periodo: {e}")
            # Fallback seguro
            return {
                "fecha_inicio": fecha[:8] + "01",
                "fecha_fin": fecha[:8] + "28",
                "mes_cierre": fecha[:7]
            }

    async def get_bolsa_he_disponible(self, empleado_id: int, fecha_inicio: str, fecha_fin: str) -> Dict[str, Any]:
        """Calcula el total de HE aprobadas, restando las deudas ordinarias (atrasos, salidas adelantadas) y minutos ya compensados en el periodo."""
        # 1. Total HE Aprobadas en el periodo
        query_he = """
            SELECT SUM(minutos_autorizados) as total_he
            FROM horas_extras
            WHERE empleado_id = ?
              AND estado = 'APROBADO'
              AND fecha BETWEEN ? AND ?
        """
        row_he = await self.db.fetch_one(query_he, (empleado_id, fecha_inicio, fecha_fin))
        total_he = row_he['total_he'] if row_he and row_he['total_he'] else 0.0

        # 2. Total de minutos ya compensados en el periodo (fecha_inasistencia en el periodo)
        query_comp = """
            SELECT SUM(minutos) as total_comp
            FROM compensaciones_he_inasistencia
            WHERE empleado_id = ?
              AND fecha_inasistencia BETWEEN ? AND ?
        """
        row_comp = await self.db.fetch_one(query_comp, (empleado_id, fecha_inicio, fecha_fin))
        total_comp = row_comp['total_comp'] if row_comp and row_comp['total_comp'] else 0.0

        # 3. Total de otras deudas ordinarias (atrasos, salidas adelantadas, exceso de colación, etc.)
        # Excluyendo días que son inasistencia normal, falta o inasistencia compensada
        query_deudas_otras = """
            SELECT SUM(minutos_deuda) as total_deudas_otras
            FROM asistencias
            WHERE empleado_id = ?
              AND fecha BETWEEN ? AND ?
              AND estado NOT IN ('INASISTENCIA', 'FALTA', 'INASISTENCIA_COMPENSADA')
        """
        row_do = await self.db.fetch_one(query_deudas_otras, (empleado_id, fecha_inicio, fecha_fin))
        deudas_otras = row_do['total_deudas_otras'] if row_do and row_do['total_deudas_otras'] else 0.0

        return {
            "total_he_aprobadas": total_he,
            "total_compensado": total_comp,
            "deudas_otras": deudas_otras,
            "minutos_disponibles": max(0.0, total_he - total_comp - deudas_otras)
        }

    async def get_compensacion_por_fecha(self, empleado_id: int, fecha: str) -> List[Dict[str, Any]]:
        """Retorna las compensaciones de inasistencia activas para un empleado en una fecha específica."""
        query = """
            SELECT * FROM compensaciones_he_inasistencia
            WHERE empleado_id = ? AND fecha_inasistencia = ?
        """
        return await self.db.fetch_all(query, (empleado_id, fecha))

    async def get_compensaciones(self, fecha_inicio: str, fecha_fin: str) -> List[Dict[str, Any]]:
        """Obtiene la lista de compensaciones en un rango de fechas de inasistencia."""
        query = """
            SELECT c.*, 
                   e.nombre || ' ' || e.apellido_paterno AS empleado_nombre,
                   u.nombre_completo AS registrado_por_nombre
           FROM compensaciones_he_inasistencia c
           JOIN empleados e ON c.empleado_id = e.id
           LEFT JOIN usuarios u ON c.aprobado_por = u.id
           WHERE c.fecha_inasistencia BETWEEN ? AND ?
           ORDER BY c.created_at DESC
        """
        return await self.db.fetch_all(query, (fecha_inicio, fecha_fin))

    async def create_compensacion(self, data: Dict[str, Any]) -> int:
        """Crea un registro de compensación."""
        query = """
            INSERT INTO compensaciones_he_inasistencia 
                (empleado_id, fecha_inasistencia, minutos, observaciones, aprobado_por)
            VALUES (?, ?, ?, ?, ?)
        """
        params = (
            data['empleado_id'],
            data['fecha_inasistencia'],
            data['minutos'],
            data.get('observaciones'),
            data.get('usuario_id')
        )
        cursor = await self.db.execute(query, params)
        return cursor.lastrowid

    async def get_compensacion_by_id(self, compensacion_id: int) -> Optional[Dict[str, Any]]:
        return await self.db.fetch_one("SELECT * FROM compensaciones_he_inasistencia WHERE id = ?", (compensacion_id,))

    async def delete_compensacion(self, compensacion_id: int) -> None:
        """Elimina una compensación por ID."""
        query = "DELETE FROM compensaciones_he_inasistencia WHERE id = ?"
        await self.db.execute(query, (compensacion_id,))

    async def get_cierre_que_se_cruza(self, areas: List[str], fecha_inicio: str, fecha_fin: str) -> Optional[Dict[str, Any]]:
        """Un cierre de alguna de esas áreas que se cruce con el rango (o nada)."""
        placeholders = ",".join(["?"] * len(areas))
        q_closure_check = f"""
            SELECT area, fecha_inicio, fecha_fin
            FROM cierres_periodos
            WHERE area IN ({placeholders})
              AND fecha_inicio <= ?
              AND fecha_fin >= ?
            LIMIT 1
        """
        params = tuple(areas) + (fecha_fin, fecha_inicio)
        return await self.db.fetch_one(q_closure_check, params)

    async def get_fechas_hora_marcas_entre(self, empleado_id: int, fecha_inicio: str, fecha_fin: str) -> List[Dict[str, Any]]:
        """Fecha y hora de las marcas del empleado entre dos días (ambos incluidos)."""
        return await self.db.fetch_all("""
                SELECT fecha_hora
                FROM logs_raw
                WHERE empleado_id = ?
                  AND fecha_hora >= ? AND fecha_hora <= ?
            """, (empleado_id, f"{fecha_inicio} 00:00:00", f"{fecha_fin} 23:59:59"))

    async def insertar_marcas_relleno(self, filas: list) -> None:
        """Inserta de una vez las marcas del relleno masivo (las repetidas se ignoran)."""
        q_insert = """
                INSERT OR IGNORE INTO logs_raw
                    (empleado_id, fecha_hora, tipo, manual, observaciones, hash_original, usuario_id)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """
        await self.db.executemany(q_insert, filas)

    async def set_deuda_condonada(self, filas: list) -> None:
        """Marca de una vez la condonación de deuda: cada fila es (tipo_condonacion, empleado_id, fecha)."""
        query = "UPDATE asistencias SET deuda_condonada = ?, updated_at = datetime('now') WHERE empleado_id = ? AND fecha = ?"
        await self.db.executemany(query, filas)

    async def get_cierre_que_cubre(self, area: str, fecha_inicio: str, fecha_fin: str) -> Optional[Dict[str, Any]]:
        """Un cierre del área que cubra todo el rango (o nada)."""
        q_closed = """
            SELECT id FROM cierres_periodos
            WHERE area = ? AND fecha_inicio <= ? AND fecha_fin >= ?
        """
        return await self.db.fetch_one(q_closed, (area, fecha_inicio, fecha_fin))

    async def get_marcas_del_reloj_de_un_horario(self, turno_id: int, hora_entrada: str, desde: str) -> List[Dict[str, Any]]:
        """Por cada día del horario (misma hora de entrada, desde esa fecha): la secuencia de marcas que usó (E/S), cuántas
        eran manuales y sus horas. Lo usa la colación típica del horario."""
        return await self.db.fetch_all("""
        WITH a AS (SELECT a.id AS aid, a.marcas_consumidas_ids AS ids FROM asistencias a
                    WHERE a.turno_asignado_id = ? AND a.hora_entrada_teorica = ? AND a.fecha >= ?
                      AND a.marcas_consumidas_ids ~ '^\\[ *[0-9]'),
        x AS (SELECT a.aid, l.fecha_hora, COALESCE(l.manual, 0) AS man,
                     CASE WHEN LOWER(COALESCE(o.tipo, l.tipo)) IN ('entrada','entry','e','in','1') THEN 'E' ELSE 'S' END AS t
                FROM a CROSS JOIN LATERAL jsonb_array_elements_text(a.ids::jsonb) j(v)
                JOIN logs_raw l ON l.id = j.v::bigint LEFT JOIN logs_tipo_override o ON o.log_id = l.id)
        SELECT STRING_AGG(t, '' ORDER BY fecha_hora) AS pat, SUM(man) AS man,
               STRING_AGG(SUBSTR(fecha_hora, 12, 5), ',' ORDER BY fecha_hora) AS horas
          FROM x GROUP BY aid""", (turno_id, hora_entrada, desde))

    async def get_resultado_dia(self, empleado_id: int, fecha: str) -> Optional[Dict[str, Any]]:
        """Lo que tiene guardado el día: horas, estado, deuda, atraso y salida adelantada."""
        return await self.db.fetch_one("SELECT horas_trabajadas, estado, minutos_deuda, minutos_atraso, minutos_salida_adelantada "
                                       "FROM asistencias WHERE empleado_id = ? AND fecha = ?",
                                       (empleado_id, fecha))

    async def get_horario_y_calculo_dia(self, empleado_id: int, fecha: str) -> Optional[Dict[str, Any]]:
        """El horario que el cálculo guardó para ese día y lo que dio (lo muestra la ventana de marcas)."""
        return await self.db.fetch_one(
            "SELECT hora_entrada_teorica, hora_salida_teorica, turno_asignado_id, observaciones, estado, horas_trabajadas, "
            "minutos_atraso, minutos_salida_adelantada, minutos_deuda FROM asistencias "
            "WHERE empleado_id = ? AND fecha = ?", (empleado_id, fecha))
