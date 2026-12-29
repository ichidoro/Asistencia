from typing import List, Optional, Dict, Any
from loguru import logger
from backend.core.database import Database
from backend.schemas.bono import BonoCreate, BonoReglaCreate, BonoAsignacionCreate
from backend.schemas.justificacion import JustificacionTipoCreate, JustificacionCreate
import json
from datetime import date


class ConfiguracionRepository:
    _bonos_cache = None
    _last_auto_heal_time = 0.0

    def __init__(self, db: Database):
        self.db = db

    async def init_tables(self):
        """Inicializar tablas de Bonos y Justificaciones"""
        
        # 1. Tabla Bonos (Maestro)
        if not await self.db.table_exists("bonos"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS bonos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    nombre TEXT NOT NULL,
                    descripcion TEXT,
                    activo INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

        # 2. Tabla Reglas de Bonos (Versión/Logica)
        if not await self.db.table_exists("bono_reglas"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS bono_reglas (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bono_id INTEGER NOT NULL,
                    monto REAL NOT NULL,
                    asistencia_minima REAL DEFAULT 100.0,
                    tipo_contrato TEXT,
                    cargo_requerido TEXT,
                    cargos_excluidos TEXT, -- Lista separada por comas de cargos a excluir
                    es_proporcional INTEGER DEFAULT 0,
                    version INTEGER DEFAULT 1,
                    fecha_inicio TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (bono_id) REFERENCES bonos (id) ON DELETE CASCADE
                )
            """)

        # 3. Tabla Asignación de Bonos a Empleados
        if not await self.db.table_exists("bono_asignaciones"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS bono_asignaciones (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    empleado_id INTEGER NOT NULL,
                    bono_id INTEGER NOT NULL,
                    fecha_desde TEXT NOT NULL,
                    fecha_hasta TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (empleado_id) REFERENCES empleados (id),
                    FOREIGN KEY (bono_id) REFERENCES bonos (id)
                )
            """)

        # 3b. Tabla Relación Bonos ↔ Áreas (Wizard)
        if not await self.db.table_exists("area_bonos"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS area_bonos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    area_id INTEGER NOT NULL,
                    bono_id INTEGER NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (area_id) REFERENCES areas (id) ON DELETE CASCADE,
                    FOREIGN KEY (bono_id) REFERENCES bonos (id) ON DELETE CASCADE,
                    UNIQUE(area_id, bono_id)
                )
            """)
            logger.info("✨ Tabla 'area_bonos' creada exitosamente")

        # 4. Tabla Tipos de Justificación (Maestro)
        if not await self.db.table_exists("justificacion_tipos"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS justificacion_tipos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    nombre TEXT NOT NULL,
                    descripcion TEXT,
                    con_goce_sueldo INTEGER DEFAULT 1,
                    dias_habiles INTEGER DEFAULT 1, -- DEPRECATED: Usar dias_corridos (inverso) o mantener por compatibilidad
                    pagador TEXT DEFAULT 'Empleador',
                    dias_defecto INTEGER,
                    
                    -- Reglas Avanzadas
                    min_dias INTEGER DEFAULT 1,
                    max_dias INTEGER, -- NULL = Sin límite
                    frecuencia_anual INTEGER, -- NULL = Sin límite
                    dias_corridos INTEGER DEFAULT 0, -- 0: Hábiles (L-V), 1: Corridos (L-D + Festivos)
                    sobreescribe_feriados INTEGER DEFAULT 0, -- 1: Si cae feriado, es Justificación. 0: Es Feriado.
                    descuenta_remuneracion INTEGER DEFAULT 0, -- 1: Sin goce (ej: Permiso sin goce)
                    es_horas_sindicales INTEGER DEFAULT 0, -- 1: Manejo especial por horas
    
                    activo INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

        # 4.1 Tabla Maestro de Pagadores [NEW]
        if not await self.db.table_exists("cat_pagadores"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS cat_pagadores (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    nombre TEXT NOT NULL UNIQUE,
                    activo INTEGER DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
    
        # 5. Tabla Justificaciones (Registros)
        if not await self.db.table_exists("justificaciones"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS justificaciones (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    empleado_id INTEGER NOT NULL,
                    tipo_id INTEGER NOT NULL,
                    fecha_inicio TEXT NOT NULL,
                    fecha_fin TEXT NOT NULL,
                    observaciones TEXT,
                    documento_url TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (empleado_id) REFERENCES empleados (id),
                    FOREIGN KEY (tipo_id) REFERENCES justificacion_tipos (id)
                )
            """)
        
        # 5a. Cargos de las reglas por su identificador (etapa B3b del plan de bonos)
        await self._init_cargos_de_reglas()

        # 5b. Efecto de cada justificación en cada bono (etapa B3a del plan de bonos, 22-11-2026). Antes lo decidía el
        # «Goce de sueldo» para todos los bonos por igual; ahora se configura por bono en Configuración → Justificaciones.
        await self._init_efectos_bonos()

        # ⚡ Índice compuesto para justificaciones (acelera cruce fecha↔empleado en el motor)
        await self.db.execute("CREATE INDEX IF NOT EXISTS idx_justif_emp_fechas ON justificaciones(empleado_id, fecha_inicio, fecha_fin)")

        # --- MIGRACIONES INTELIGENTES ---
        try:
            get_cols = getattr(self.db, 'get_column_names', None)
            if get_cols:
                # 1. Verificar justificacion_tipos
                cols_tipos = await get_cols("justificacion_tipos")
                new_cols_tipos = {
                    "dias_defecto": "INTEGER",
                    "min_dias": "INTEGER DEFAULT 1",
                    "max_dias": "INTEGER",
                    "frecuencia_anual": "INTEGER",
                    "dias_corridos": "INTEGER DEFAULT 0",
                    "sobreescribe_feriados": "INTEGER DEFAULT 0",
                    "descuenta_remuneracion": "INTEGER DEFAULT 0",
                    "es_horas_sindicales": "INTEGER DEFAULT 0",
                    "es_por_horas": "INTEGER DEFAULT 0",
                    "genera_deuda_horaria": "INTEGER DEFAULT 0",
                    "nomenclatura": "TEXT"
                }
                for col_name, col_def in new_cols_tipos.items():
                    if col_name not in cols_tipos:
                        await self.db.execute(f"ALTER TABLE justificacion_tipos ADD COLUMN {col_name} {col_def}")
                        logger.info(f"✨ Migración: Columna '{col_name}' agregada a justificacion_tipos")

                # 2. Verificar justificaciones
                cols_just = await get_cols("justificaciones")
                if "hora_inicio" not in cols_just:
                    await self.db.execute("ALTER TABLE justificaciones ADD COLUMN hora_inicio TEXT")
                    logger.info("✨ Migración: Columna 'hora_inicio' agregada a justificaciones")
                if "hora_fin" not in cols_just:
                    await self.db.execute("ALTER TABLE justificaciones ADD COLUMN hora_fin TEXT")
                    logger.info("✨ Migración: Columna 'hora_fin' agregada a justificaciones")

                # 3. La tabla 'asistencias' se gestiona en TurnoRepository para evitar colisiones ⚡


                # 4. Verificar bono_reglas
                cols_bono = await get_cols("bono_reglas")
                if "cargos_excluidos" not in cols_bono:
                    await self.db.execute("ALTER TABLE bono_reglas ADD COLUMN cargos_excluidos TEXT")
                    logger.info("✨ Migración: Columna 'cargos_excluidos' agregada a bono_reglas")

                # 5. Verificar cierres_periodos
                cols_cierres = await self.db.get_column_names("cierres_periodos")
                if "area" not in cols_cierres:
                    await self.db.execute("ALTER TABLE cierres_periodos ADD COLUMN area TEXT")
                    logger.info("✨ Migración: Columna 'area' agregada a cierres_periodos")
                if "turno_id" not in cols_cierres:
                    await self.db.execute("ALTER TABLE cierres_periodos ADD COLUMN turno_id INTEGER")
                    logger.info("✨ Migración: Columna 'turno_id' agregada a cierres_periodos")

        except Exception as e:
            logger.warning(f"⚠️ Error en migraciones de configuración: {e}")
        # 6. Tabla Ajustes Globales [NEW]
        if not await self.db.table_exists("ajustes"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS ajustes (
                    clave TEXT PRIMARY KEY,
                    valor TEXT NOT NULL,
                    descripcion TEXT,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
    
            # Inicializar ajustes por defecto (Batch ⚡)
            ajustes_defecto = [
                ("vencimiento_dias_alerta", "45", "Días de anticipación para alertas de vencimiento"),
                ("dias_alerta_bloqueante", "5", "Días de anticipación para bloqueo de inicio"),
                ("limite_contratos_temporales", "2", "Máximo de contratos temporales antes de alertar paso a planta"),
                ("dia_cierre_rrhh", "25", "Día del mes por defecto para cierre de periodo RRHH"),
                ("bioalba_dias_volatilidad", "7", "Días de volatilidad para sincronización de marcaciones BioAlba")
            ]
            try:
                await self.db.executemany(
                    "INSERT OR IGNORE INTO ajustes (clave, valor, descripcion) VALUES (?, ?, ?)",
                    ajustes_defecto
                )
            except Exception as e_a:
                logger.debug(f"Semilla ajustes: {e_a}")

        # Asegurar semillas de emergencia dinámicas adicionales en actualizaciones
        try:
            semillas_emergencia = [
                ("asistencia_emergencia_gap_horas", "4.0", "Horas de gap para segmentación de marcas de emergencia"),
                ("asistencia_emergencia_jornada_limite_horas", "3.0", "Horas límite para calificar bloque como jornada especial en vez de horas extras directas"),
                ("asistencia_max_extras_ordinarias_dia_habil", "0", "Minutos límite de horas extra en un día hábil: lo que pase se llama +2 y va igual a horas extra por aprobar (0 = sin límite, todo es hora extra)"),
                ("asistencia_minimo_horas_extra_minutos", "0", "Minutos mínimos de tiempo trabajado de más para contarlo como hora extra (0 = cuenta todo, aunque sean segundos)"),
                ("relojes_minutos_sin_actividad", "0", "Minutos sin actividad de un reloj (según EasyTime) para mostrarlo «Sin conexión», aunque EasyTime siga diciendo «En línea» (0 = solo el estado que informa EasyTime)"),
                ("porteria_deshacer_segundos", "10", "Segundos en que el aviso «Listo» de Portería ofrece Deshacer el registro recién hecho (0 = sin Deshacer)"),
            ]
            from backend.services.libreta_revision import SEMILLAS_REVISION   # límites de la revisión de la libreta (05-11-2026)
            semillas_emergencia += SEMILLAS_REVISION
            from backend.services.alerta_velocidad import SEMILLA_CAIDA   # aviso de caída de Nexacol en la alerta de velocidad (29-11-2026)
            semillas_emergencia.append(SEMILLA_CAIDA)
            await self.db.executemany(
                "INSERT OR IGNORE INTO ajustes (clave, valor, descripcion) VALUES (?, ?, ?)",
                semillas_emergencia
            )
        except Exception as e_se:
            logger.warning(f"⚠️ Error al sembrar ajustes de emergencia: {e_se}")

        # 7. Tabla Historial de Cierres de Periodo (RRHH) [NEW]
        if not await self.db.table_exists("cierres_periodos"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS cierres_periodos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fecha_inicio DATE NOT NULL,
                    fecha_fin DATE NOT NULL,
                    usuario_id INTEGER,
                    username TEXT,
                    tipo_cierre TEXT DEFAULT 'RRHH',
                    comentarios TEXT,
                    area TEXT,
                    turno_id INTEGER,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            logger.info("✨ Tabla 'cierres_periodos' creada exitosamente")

        # 7b. Bonos guardados al cerrar (etapa B5 del plan de bonos, 22-11-2026): el resultado completo de cada bono por
        # persona, para que volver a sacar el informe de un período cerrado dé siempre lo que se cerró
        if not await self.db.table_exists("bonos_cierre"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS bonos_cierre (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cierre_id INTEGER NOT NULL,
                    empleado_id INTEGER NOT NULL,
                    bono TEXT NOT NULL,
                    aplica INTEGER,
                    califica INTEGER,
                    monto REAL,
                    resultado TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await self.db.execute("CREATE INDEX IF NOT EXISTS idx_bonos_cierre ON bonos_cierre(cierre_id)")
            logger.info("✨ Tabla 'bonos_cierre' creada")

        # ⚡ Índice para cierres_periodos (query de rango en cada reproceso de asistencia)
        await self.db.execute("CREATE INDEX IF NOT EXISTS idx_cierres_rango ON cierres_periodos(fecha_inicio, fecha_fin)")
        await self.db.execute("CREATE INDEX IF NOT EXISTS idx_cierres_area ON cierres_periodos(area)")

        # Asegurar semilla de dia_cierre_rrhh si la tabla ya existía pero el valor no
        await self.db.execute("""
            INSERT OR IGNORE INTO ajustes (clave, valor, descripcion)
            VALUES ('dia_cierre_rrhh', '25', 'Día del mes por defecto para cierre de periodo RRHH')
        """)

        # Asegurar semilla de bioalba_dias_volatilidad si la tabla ya existía pero el valor no
        await self.db.execute("""
            INSERT OR IGNORE INTO ajustes (clave, valor, descripcion)
            VALUES ('bioalba_dias_volatilidad', '7', 'Días de volatilidad para sincronización de marcaciones BioAlba')
        """)

        # Asegurar semilla de asistencia_max_extras_ordinarias_dia_habil si la tabla ya existía pero el valor no
        await self.db.execute("""
            INSERT OR IGNORE INTO ajustes (clave, valor, descripcion)
            VALUES ('asistencia_max_extras_ordinarias_dia_habil', '0', 'Minutos límite de horas extra en un día hábil: lo que pase se llama +2 y va igual a horas extra por aprobar (0 = sin límite, todo es hora extra)')
        """)

        # 7.1. Tabla Notificaciones Areas [NEW]
        if not await self.db.table_exists("notificaciones_areas"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS notificaciones_areas (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    area TEXT NOT NULL UNIQUE,
                    emails TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            logger.info("✨ Tabla 'notificaciones_areas' creada exitosamente")

        # 7.2. Tabla Estados Asistencia [NEW]
        if not await self.db.table_exists("estados_asistencia"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS estados_asistencia (
                    codigo TEXT PRIMARY KEY,
                    nombre_display TEXT NOT NULL,
                    short_label TEXT NOT NULL,
                    descripcion TEXT,
                    color_clase TEXT DEFAULT 'badge-state-neutral',
                    icono_bi TEXT DEFAULT 'bi-circle',
                    es_sistema INTEGER DEFAULT 1,
                    activo INTEGER DEFAULT 1,
                    orden INTEGER DEFAULT 99,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            logger.info("✨ Tabla 'estados_asistencia' creada exitosamente")
            # Semilla inicial
            seed_data = [
                ('OK',                'OK',                 'OK',  'El empleado asistió y cumplió su horario correctamente.',                    'badge-state-success',  'bi-check-circle-fill',          1, 1,  1),
                ('INASISTENCIA',      'INASISTENCIA',       'INA', 'El empleado no se presentó y no tiene marcas ni justificación.',             'badge-state-danger',   'bi-x-circle-fill',              1, 1,  2),
                ('ATRASO',            'ATRASO',             'ATR', 'El empleado llegó tarde respecto a su hora de entrada teórica.',             'badge-state-warning',  'bi-clock-fill',                 1, 1,  3),
                ('SALIDA_ADELANTADA', 'SALIDA ADELANTADA',  'SAL', 'El empleado se retiró antes de su hora de salida teórica.',                 'badge-state-info',     'bi-box-arrow-left',             1, 1,  4),
                ('EN_CURSO',          'EN TURNO',           'ENC', 'El empleado marcó entrada hoy y su turno aún no ha terminado.',              'badge-state-success',  'bi-play-circle-fill',           1, 1,  7),
                ('LIBRE',             'LIBRE',              'LIB', 'Día de descanso según el turno asignado. No es un día laboral.',             'badge-state-neutral',  'bi-cup-hot-fill',               1, 1,  8),
                ('FERIADO',           'FERIADO',            'FER', 'Día festivo legal en Chile. No es jornada laboral.',                         'badge-state-warning',  'bi-calendar-heart-fill',        1, 1,  9),
                ('EXTRA',             'JORNADA EXTRA',      'EXT', 'El empleado trabajó en un día que no le correspondía (libre o feriado).',    'badge-state-info',     'bi-plus-circle-fill',           1, 1, 10),
                ('JORNADA_ESPECIAL',  'JORNADA ESPECIAL',   'ESP', 'Excepción manual: vacaciones, licencia médica, permiso de día, etc.',        'badge-state-info',     'bi-star-fill',                  1, 1, 11),
                ('ANOMALIA',          'ANOMALÍA',           'ANO', 'Inconsistencia en marcas (ej: hay entrada pero nunca se registró salida).',  'bg-dark text-white',   'bi-exclamation-triangle-fill',  1, 1, 12),
                ('PERMISO',           'PERMISO',            'PER', 'El empleado cuenta con un permiso de horas aprobado para ese día.',          'badge-state-info',     'bi-calendar-check-fill',        1, 1, 13),
                ('INASISTENCIA_COMPENSADA', 'INASISTENCIA COMPENSADA', 'C.HE', 'Inasistencia compensada utilizando la bolsa de horas extras aprobadas.', 'badge-inasistencia-compensada-he', 'bi-clock-history', 1, 1, 14),
                ('JORNADA_COMPENSATORIA',   'JORNADA COMPENSATORIA',   'COMP', 'Día libre compensatorio por jornada trabajada en día de descanso.', 'badge-compensatorio', 'bi-arrow-left-right', 1, 1, 15),
                ('HORAS_EXTRAS',            'HORAS EXTRAS',            'HE',   'Jornada especial o cobertura validada como Horas Extras.',    'badge-state-warning',  'bi-clock-fill',         1, 1, 16),
            ]
            for row in seed_data:
                await self.db.execute(
                    """INSERT OR IGNORE INTO estados_asistencia
                       (codigo, nombre_display, short_label, descripcion, color_clase, icono_bi, es_sistema, activo, orden)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    row
                )

        # Migración: Garantizar estado HORAS_EXTRAS en bases de datos existentes
        try:
            await self.db.execute("""
                INSERT OR IGNORE INTO estados_asistencia
                (codigo, nombre_display, short_label, descripcion, color_clase, icono_bi, es_sistema, activo, orden)
                VALUES ('HORAS_EXTRAS', 'HORAS EXTRAS', 'HE', 'Jornada especial o cobertura validada como Horas Extras.', 'badge-state-warning', 'bi-clock-fill', 1, 1, 16)
            """)
        except Exception as mig_he_err:
            logger.warning(f"Migración estados_asistencia (HORAS_EXTRAS): {mig_he_err}")
        # Horas extra son horas extra, sin «al 50 %» (orden del dueño, 10-11-2026): solo si la descripción sigue siendo la de
        # la semilla; una que la persona editó en Configuración → Estados no se toca.
        try:
            await self.db.execute("""
                UPDATE estados_asistencia SET descripcion = 'Jornada especial o cobertura validada como Horas Extras.'
                WHERE codigo = 'HORAS_EXTRAS' AND descripcion = 'Jornada especial o cobertura validada como Horas Extras al 50%.'
            """)
        except Exception as mig_he50_err:
            logger.warning(f"Migración estados_asistencia (HORAS_EXTRAS sin 50 %): {mig_he50_err}")

        # Llamado de emergencia en un día que la persona no tenía que trabajar: estado propio en la grilla, debajo de la
        # jornada especial, y se valida aparte (orden del dueño, 05-11-2026). Nombre, etiqueta y color se editan en
        # Configuración → Estados; si ya existe no se toca.
        try:
            await self.db.execute("""
                INSERT OR IGNORE INTO estados_asistencia
                (codigo, nombre_display, short_label, descripcion, color_clase, icono_bi, es_sistema, activo, orden)
                VALUES ('LLAMADO_EMERGENCIA', 'LLAMADO DE EMERGENCIA', 'EME',
                        'Llamado de emergencia en un día que la persona no tenía que trabajar (día libre, feriado o sin turno). Se valida aparte de la jornada especial: EXTRA, horas extra o rechazo.',
                        'color-violeta', 'bi-telephone-inbound-fill', 1, 1, 17)
            """)
        except Exception as mig_eme_err:
            logger.warning(f"Migración estados_asistencia (LLAMADO_EMERGENCIA): {mig_eme_err}")

        # 8. Tabla de Periodos de Empleo (Multi-Contrato) [NEW V15]
        if not await self.db.table_exists("periodos_empleo"):
            logger.info("🛠️ Creando tabla 'periodos_empleo' para gestión de reincorporaciones...")
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS periodos_empleo (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    empleado_id INTEGER NOT NULL,
                    fecha_inicio DATE NOT NULL,
                    fecha_fin DATE,
                    tipo_contrato TEXT DEFAULT 'Indefinido',
                    es_activo BOOLEAN DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (empleado_id) REFERENCES empleados(id) ON DELETE CASCADE
                )
            """)
            
            # --- MIGRACIÓN INICIAL: "Promocionar" contratos actuales ---
            try:
                logger.info("🚚 Iniciando migración de contratos actuales a 'periodos_empleo'...")
                # Insertamos un periodo para cada empleado existente usando sus fechas actuales
                await self.db.execute("""
                    INSERT INTO periodos_empleo (empleado_id, fecha_inicio, fecha_fin, tipo_contrato, es_activo)
                    SELECT id, 
                           COALESCE(fecha_ingreso, '2020-01-01'), 
                           fecha_salida, 
                           COALESCE(tipo_contrato, 'Indefinido'), 
                           activo
                    FROM empleados
                """)
                count_res = await self.db.fetch_one("SELECT COUNT(*) as count FROM periodos_empleo")
                logger.success(f"✅ Migración exitosa: {count_res['count']} periodos inicializados.")
            except Exception as e_mig:
                logger.error(f"❌ Falló migración inicial de periodos: {e_mig}")

        # 9. Tabla de Periodos RRHH (Tramos de Cierre) [NEW]
        if not await self.db.table_exists("periodos_rrhh"):
            logger.info("🛠️ Creando tabla 'periodos_rrhh' para tramos de cierre...")
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS periodos_rrhh (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    mes_cierre TEXT NOT NULL,
                    fecha_inicio TEXT NOT NULL,
                    fecha_fin TEXT NOT NULL,
                    activo INTEGER DEFAULT 0,
                    estado TEXT DEFAULT 'abierto',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            logger.info("✨ Tabla 'periodos_rrhh' creada exitosamente")

            # ⚡ Índices para periodos_rrhh (búsqueda último cerrado — se usa en cada arranque)
            await self.db.execute("CREATE INDEX IF NOT EXISTS idx_periodos_estado_fecha ON periodos_rrhh(estado, fecha_fin)")
            await self.db.execute("CREATE INDEX IF NOT EXISTS idx_periodos_activo ON periodos_rrhh(activo)")

            # Migrar periodos antiguos para añadir el año si les falta
            try:
                await self.db.execute("""
                    UPDATE periodos_rrhh 
                    SET mes_cierre = mes_cierre || ' ' || SUBSTR(fecha_fin, 1, 4)
                    WHERE mes_cierre NOT LIKE '% 20%' 
                      AND mes_cierre NOT LIKE '% 19%'
                      AND INSTR(TRIM(mes_cierre), ' ') = 0
                """)
            except Exception as e_mig:
                logger.warning(f"⚠️ Error migrando periodos antiguos: {e_mig}")

            # Sembrar periodo por defecto usando dia_cierre_rrhh configurable
            try:
                from datetime import datetime, timedelta
                hoy = datetime.now().date()

                # Leer día de cierre desde ajuste configurable (por defecto 25)
                try:
                    row_dc = await self.db.fetch_one("SELECT valor FROM ajustes WHERE clave = 'dia_cierre_rrhh'")
                    dia_cierre = int(row_dc["valor"]) if row_dc else 25
                except Exception:
                    dia_cierre = 25
                dia_inicio = dia_cierre + 1  # El inicio es el día siguiente al cierre

                if hoy.day > dia_cierre:
                    inicio = hoy.replace(day=dia_inicio)
                    if hoy.month == 12:
                        fin = hoy.replace(year=hoy.year + 1, month=1, day=dia_cierre)
                    else:
                        fin = hoy.replace(month=hoy.month + 1, day=dia_cierre)
                else:
                    if hoy.month == 1:
                        inicio = hoy.replace(year=hoy.year - 1, month=12, day=dia_inicio)
                    else:
                        inicio = hoy.replace(month=hoy.month - 1, day=dia_inicio)
                    fin = hoy.replace(day=dia_cierre)

                meses_es = ["Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio", "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"]
                mes_cierre = f"{meses_es[fin.month - 1]} {fin.year}"

                await self.db.execute("""
                    INSERT INTO periodos_rrhh (mes_cierre, fecha_inicio, fecha_fin, activo, estado)
                    VALUES (?, ?, ?, 1, 'abierto')
                """, (mes_cierre, inicio.strftime("%Y-%m-%d"), fin.strftime("%Y-%m-%d")))
                logger.info(f"\u2728 Per\u00edodo sembrado: {mes_cierre} ({inicio} \u2192 {fin}) | dia_cierre={dia_cierre}")
            except Exception as e_seed:
                logger.warning(f"\u26a0\ufe0f Error sembrando periodo inicial: {e_seed}")

        # 7. El bono de 4 Productos (etapa B3d del plan de bonos): necesita la tabla de ajustes, creada más arriba
        await self._init_bono_productos_4()
        # 8. Bonos semanales (Fill Rate, 23-11-2026): periodicidad, horarios que lo tienen y los días marcados «no cumple»
        await self._init_bono_semanal()

        logger.info("✅ Tablas de configuración, ajustes y periodos inicializadas")

    async def _init_bono_semanal(self):
        """Columnas bonos.periodicidad ('mensual' por defecto, o 'semanal') y bonos.turnos_ids (los horarios que tienen el
        bono, separados por coma), y la tabla bono_dias_no_cumple: los días que se marcaron «no cumple» en un bono
        semanal (dueño, 23-11-2026: bono Fill Rate de choferes y peonetas, evaluado de lunes a domingo)."""
        get_cols = getattr(self.db, 'get_column_names', None)
        cols = await get_cols("bonos") if get_cols else []
        if get_cols and "periodicidad" not in cols:
            await self.db.execute("ALTER TABLE bonos ADD COLUMN periodicidad TEXT DEFAULT 'mensual'")
            await self.db.execute("UPDATE bonos SET periodicidad = 'mensual' WHERE periodicidad IS NULL")
            logger.info("✨ Migración: columna 'periodicidad' agregada a bonos")
        if get_cols and "turnos_ids" not in cols:
            await self.db.execute("ALTER TABLE bonos ADD COLUMN turnos_ids TEXT")
            logger.info("✨ Migración: columna 'turnos_ids' agregada a bonos")
        # ¿A quién se le paga? (dueño, 23-11-2026): «solo estas áreas» se activa bono por bono. Las áreas que ya tenían
        # marcadas los bonos quedan guardadas pero no filtran hasta que se elija «solo estas áreas»: así no cambia nada
        if get_cols and "filtra_areas" not in cols:
            await self.db.execute("ALTER TABLE bonos ADD COLUMN filtra_areas INTEGER DEFAULT 0")
            await self.db.execute("UPDATE bonos SET filtra_areas = 0 WHERE filtra_areas IS NULL")
            logger.info("✨ Migración: columna 'filtra_areas' agregada a bonos (todas en 0: sin cambios)")
        if not await self.db.table_exists("bono_dias_no_cumple"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS bono_dias_no_cumple (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bono_id INTEGER NOT NULL,
                    empleado_id INTEGER NOT NULL,
                    fecha TEXT NOT NULL,
                    comentario TEXT,
                    usuario TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                    UNIQUE (bono_id, empleado_id, fecha)
                )
            """)
            await self.db.execute("CREATE INDEX IF NOT EXISTS idx_bono_no_cumple_fecha ON bono_dias_no_cumple(fecha)")
            logger.info("✨ Tabla bono_dias_no_cumple creada (bonos semanales)")
        # La marca del día: «no_cumple» o «cumple» (dueño, 23-11-2026: al elegir «Cumple» la celda debe decirlo; un día sin
        # marca cuenta como cumplido)
        if get_cols and "marca" not in await get_cols("bono_dias_no_cumple"):
            await self.db.execute("ALTER TABLE bono_dias_no_cumple ADD COLUMN marca TEXT DEFAULT 'no_cumple'")
            await self.db.execute("UPDATE bono_dias_no_cumple SET marca = 'no_cumple' WHERE marca IS NULL")
            logger.info("✨ Migración: columna 'marca' agregada a bono_dias_no_cumple")
        # Nota de crédito del día (dueño, 23-11-2026): si la hubo y su razón, copiada tal como estaba ese día (nombre y si
        # era culpa del chofer) para que el historial no cambie si después se edita la razón
        cols_nc = await get_cols("bono_dias_no_cumple") if get_cols else []
        for col, tipo in (("tiene_nc", "INTEGER DEFAULT 0"), ("razon_nc_id", "INTEGER"), ("razon_nc_nombre", "TEXT"),
                          ("razon_nc_culpa", "INTEGER")):
            if get_cols and col not in cols_nc:
                await self.db.execute(f"ALTER TABLE bono_dias_no_cumple ADD COLUMN {col} {tipo}")
                logger.info(f"✨ Migración: columna '{col}' agregada a bono_dias_no_cumple")
        # Maestro de razones de nota de crédito (Configuración › Notas de crédito): cada una dice si es culpa del chofer
        if not await self.db.table_exists("razones_nota_credito"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS razones_nota_credito (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    nombre TEXT NOT NULL,
                    culpa_chofer INTEGER NOT NULL DEFAULT 0,
                    activa INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            logger.info("✨ Tabla razones_nota_credito creada")
        # Razones que además descuentan el valor de los productos de la nota (dueño, 23-11-2026: por ejemplo, extravío
        # de la carga): el monto de cada nota va como valor a descontar en la hoja Fill Rate del cierre
        if get_cols and "descuenta_productos" not in await get_cols("razones_nota_credito"):
            await self.db.execute("ALTER TABLE razones_nota_credito ADD COLUMN descuenta_productos INTEGER DEFAULT 0")
            await self.db.execute("UPDATE razones_nota_credito SET descuenta_productos = 0 WHERE descuenta_productos IS NULL")
            logger.info("✨ Migración: columna 'descuenta_productos' agregada a razones_nota_credito (todas en 0)")
        # Varias notas de crédito por día, cada una con su número y su razón (dueño, 23-11-2026). Se guardan en la fila
        # de quien las registra (el chofer) con los peonetas que iban con él; la razón se copia tal como estaba ese día
        if not await self.db.table_exists("bono_notas_credito"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS bono_notas_credito (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bono_id INTEGER NOT NULL,
                    empleado_id INTEGER NOT NULL,
                    fecha TEXT NOT NULL,
                    numero TEXT NOT NULL,
                    razon_id INTEGER,
                    razon_nombre TEXT,
                    culpa_chofer INTEGER DEFAULT 0,
                    descuenta INTEGER DEFAULT 0,
                    monto REAL DEFAULT 0,
                    peonetas_ids TEXT,
                    usuario TEXT,
                    created_at TEXT DEFAULT CURRENT_TIMESTAMP
                )
            """)
            await self.db.execute("CREATE INDEX IF NOT EXISTS idx_bono_notas_fecha ON bono_notas_credito(bono_id, fecha)")
            logger.info("✨ Tabla bono_notas_credito creada")
        # Fechas propias del Fill Rate en cada tramo de cierre, inicial y final (dueño, 26-12-2026); vacías: las automáticas
        if get_cols:
            cols = await get_cols("periodos_rrhh")
            for col in ("fill_rate_desde", "fill_rate_hasta"):
                if col not in cols:
                    await self.db.execute(f"ALTER TABLE periodos_rrhh ADD COLUMN {col} TEXT")
                    logger.info(f"✨ Migración: columna '{col}' agregada a periodos_rrhh (vacía: sin cambios)")
        # Detalle de la nota traído de Nexacol al registrarla (cliente, factura, productos), tal como estaba ese día
        if get_cols and "detalle" not in await get_cols("bono_notas_credito"):
            await self.db.execute("ALTER TABLE bono_notas_credito ADD COLUMN detalle TEXT")
            logger.info("✨ Migración: columna 'detalle' agregada a bono_notas_credito")

    async def get_dias_no_cumple(self, bono_ids: List[int], desde: str, hasta: str) -> List[Dict]:
        """Los días marcados («no_cumple» o «cumple») de esos bonos semanales entre dos fechas."""
        if not bono_ids or not await self.db.table_exists("bono_dias_no_cumple"):
            return []
        ph = ",".join("?" * len(bono_ids))
        return [dict(r) for r in await self.db.fetch_all(
            f"SELECT bono_id, empleado_id, fecha, comentario, usuario, COALESCE(marca, 'no_cumple') AS marca, "
            f"COALESCE(tiene_nc, 0) AS tiene_nc, razon_nc_id, razon_nc_nombre, razon_nc_culpa FROM bono_dias_no_cumple "
            f"WHERE bono_id IN ({ph}) AND fecha BETWEEN ? AND ?", (*bono_ids, desde, hasta))]

    async def marcar_dia_no_cumple(self, bono_id: int, empleado_id: int, fecha: str, comentario: Optional[str],
                                   usuario: Optional[str], marca: str = "no_cumple",
                                   razon_nc: Optional[Dict[str, Any]] = None) -> None:
        """Guarda la marca del día: «no_cumple» (pierde la semana) o «cumple»; con razon_nc, la nota de crédito del día
        (su razón copiada tal como está hoy)."""
        await self.db.execute("DELETE FROM bono_dias_no_cumple WHERE bono_id = ? AND empleado_id = ? AND fecha = ?",
                              (bono_id, empleado_id, fecha))
        await self.db.execute(
            "INSERT INTO bono_dias_no_cumple (bono_id, empleado_id, fecha, comentario, usuario, marca, tiene_nc, razon_nc_id, "
            "razon_nc_nombre, razon_nc_culpa) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (bono_id, empleado_id, fecha, comentario, usuario, marca, 1 if razon_nc else 0,
             razon_nc["id"] if razon_nc else None, razon_nc["nombre"] if razon_nc else None,
             (1 if razon_nc["culpa_chofer"] else 0) if razon_nc else None))

    async def quitar_marca_dia(self, bono_id: int, empleado_id: int, fecha: str) -> int:
        """Borra la marca del día (vuelve a «sin marcar», que cuenta como cumplido) y sus notas de crédito. Devuelve
        cuántas marcas se borraron."""
        await self.guardar_notas_credito(bono_id, empleado_id, fecha, [], None, [])
        res = await self.db.execute("DELETE FROM bono_dias_no_cumple WHERE bono_id = ? AND empleado_id = ? AND fecha = ?",
                                    (bono_id, empleado_id, fecha))
        return res.rowcount or 0

    async def guardar_notas_credito(self, bono_id: int, empleado_id: int, fecha: str, notas: List[Dict[str, Any]],
                                    usuario: Optional[str], peonetas_ids: List[int]) -> None:
        """Reemplaza las notas de crédito del día de esa persona. Cada nota: numero, razon (la fila de la razón) y monto
        (solo cuenta si la razón descuenta el valor de los productos)."""
        if not await self.db.table_exists("bono_notas_credito"):
            return
        await self.db.execute("DELETE FROM bono_notas_credito WHERE bono_id = ? AND empleado_id = ? AND fecha = ?",
                              (bono_id, empleado_id, fecha))
        peon = ",".join(str(int(p)) for p in peonetas_ids) or None
        for n in notas:
            r = n["razon"]
            descuenta = bool(r.get("descuenta_productos"))
            await self.db.execute(
                "INSERT INTO bono_notas_credito (bono_id, empleado_id, fecha, numero, razon_id, razon_nombre, culpa_chofer, "
                "descuenta, monto, peonetas_ids, usuario, detalle) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (bono_id, empleado_id, fecha, n["numero"], r["id"], r["nombre"], 1 if r.get("culpa_chofer") else 0,
                 1 if descuenta else 0, float(n.get("monto") or 0) if descuenta else 0, peon, usuario,
                 json.dumps(n["detalle"], ensure_ascii=False) if n.get("detalle") else None))

    async def bono_semanal_activo(self) -> Optional[Dict]:
        """El bono de evaluación semanal en uso (Fill Rate), o None."""
        return next((b for b in await self.get_all_bonos() if b.get("activo") and b.get("periodicidad") == "semanal"), None)

    async def descanso_sin_libreta(self, empleado_id: int, fecha: str) -> Optional[str]:
        """«feriado» o «libre» si ese día lo es para la persona y no tiene libreta: ahí no se ingresa el Fill Rate (dueño,
        26-12-2026: la libreta es la que dice que trabajó). None si el día se puede evaluar."""
        from backend.services.quantum_matrix_engine import libreta_es_inasistencia
        lib = await self.db.fetch_one("SELECT observaciones FROM libreta_art25bis_dias WHERE empleado_id = ? AND fecha = ? LIMIT 1",
                                      (empleado_id, fecha))
        if lib and not libreta_es_inasistencia(dict(lib)):
            return None
        if await self.db.fetch_one("SELECT 1 AS x FROM feriados WHERE fecha = ? LIMIT 1", (fecha,)):
            return "feriado"
        dia = date.fromisoformat(fecha).weekday()
        filas = await self.db.fetch_all(
            "SELECT td.es_libre FROM asignacion_turnos a JOIN turno_dias td ON td.turno_id = a.turno_id AND td.dia_semana = ? "
            "WHERE a.empleado_id = ? AND a.fecha_inicio <= ? AND (a.fecha_fin IS NULL OR a.fecha_fin = '' OR a.fecha_fin >= ?)",
            (dia, empleado_id, fecha, fecha))
        return "libre" if filas and all(f["es_libre"] for f in filas) else None

    async def justificacion_del_dia(self, empleado_id: int, fecha: str) -> Optional[Dict]:
        """La justificación que cubre ese día de la persona (su nombre y sus fechas), o None."""
        return await self.db.fetch_one(
            "SELECT jt.nombre, j.fecha_inicio, j.fecha_fin FROM justificaciones j JOIN justificacion_tipos jt ON jt.id = j.tipo_id "
            "WHERE j.empleado_id = ? AND j.fecha_inicio <= ? AND j.fecha_fin >= ? LIMIT 1", (empleado_id, fecha, fecha))

    async def get_notas_credito(self, bono_ids: List[int], desde: str, hasta: str) -> List[Dict]:
        """Las notas de crédito de esos bonos entre dos fechas, con los peonetas como lista de ids."""
        if not bono_ids or not await self.db.table_exists("bono_notas_credito"):
            return []
        ph = ",".join("?" * len(bono_ids))
        out = []
        for r in await self.db.fetch_all(
                f"SELECT id, bono_id, empleado_id, fecha, numero, razon_id, razon_nombre, culpa_chofer, descuenta, monto, "
                f"peonetas_ids, usuario, detalle FROM bono_notas_credito WHERE bono_id IN ({ph}) AND fecha BETWEEN ? AND ? "
                f"ORDER BY fecha, id", (*bono_ids, desde, hasta)):
            d = dict(r)
            d["peonetas_ids"] = [int(x) for x in str(d.get("peonetas_ids") or "").split(",") if x.strip().isdigit()]
            try:
                d["detalle"] = json.loads(d["detalle"]) if d.get("detalle") else None
            except ValueError:
                d["detalle"] = None
            out.append(d)
        return out

    async def get_razones_nota_credito(self) -> List[Dict]:
        """Las razones de nota de crédito, activas primero y por nombre."""
        if not await self.db.table_exists("razones_nota_credito"):
            return []
        return [dict(r) for r in await self.db.fetch_all(
            "SELECT r.id, r.nombre, r.culpa_chofer, COALESCE(r.descuenta_productos, 0) AS descuenta_productos, r.activa, "
            "(SELECT COUNT(*) FROM bono_dias_no_cumple d WHERE d.razon_nc_id = r.id) AS usos "
            "FROM razones_nota_credito r ORDER BY r.activa DESC, r.nombre")]

    async def crear_razon_nota_credito(self, nombre: str, culpa_chofer: bool, descuenta_productos: bool = False) -> int:
        res = await self.db.execute(
            "INSERT INTO razones_nota_credito (nombre, culpa_chofer, descuenta_productos, activa) VALUES (?, ?, ?, 1)",
            (nombre, 1 if culpa_chofer else 0, 1 if descuenta_productos else 0))
        return res.lastrowid

    async def actualizar_razon_nota_credito(self, razon_id: int, nombre: str, culpa_chofer: bool, activa: bool,
                                            descuenta_productos: bool = False) -> bool:
        res = await self.db.execute(
            "UPDATE razones_nota_credito SET nombre = ?, culpa_chofer = ?, descuenta_productos = ?, activa = ? WHERE id = ?",
            (nombre, 1 if culpa_chofer else 0, 1 if descuenta_productos else 0, 1 if activa else 0, razon_id))
        return (res.rowcount or 0) > 0

    EFECTOS = ("asistido", "proporcion", "pierde")

    async def _init_efectos_bonos(self):
        """Crea la tabla bono_efectos y la columna bonos.efecto_inasistencia. La primera vez las llena con lo que hacía el
        cálculo hasta hoy, para que nada cambie hasta que alguien lo configure:
        - justificación con goce de sueldo → cuenta como asistido;
        - sin goce → hace perder el bono, o descuenta en proporción si el bono tenía «Prop.» encendido;
        - inasistencia sin justificar → hace perder el bono, o en proporción si el bono tenía «Prop.» encendido."""
        get_cols = getattr(self.db, 'get_column_names', None)
        prop = {}
        for r in await self.db.fetch_all("SELECT bono_id, es_proporcional FROM bono_reglas"):
            prop.setdefault(r['bono_id'], set()).add(1 if r['es_proporcional'] else 0)
        for bono_id, vals in prop.items():
            if len(vals) > 1:
                logger.error(f"❗ Bono {bono_id}: sus reglas tienen «Prop.» distinto según el contrato; los efectos se llenan "
                             "como «hace perder el bono». Revise su configuración en Configuración → Bonos.")
        es_prop = lambda bono_id: prop.get(bono_id) == {1}

        if get_cols and "efecto_inasistencia" not in await get_cols("bonos"):
            await self.db.execute("ALTER TABLE bonos ADD COLUMN efecto_inasistencia TEXT")
            for b in await self.db.fetch_all("SELECT id FROM bonos"):
                await self.db.execute("UPDATE bonos SET efecto_inasistencia = ? WHERE id = ?",
                                      ("proporcion" if es_prop(b['id']) else "pierde", b['id']))
            logger.info("✨ Migración: columna 'efecto_inasistencia' agregada a bonos y llenada con lo de hoy")

        if not await self.db.table_exists("bono_efectos"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS bono_efectos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    bono_id INTEGER NOT NULL,
                    tipo_id INTEGER NOT NULL,
                    efecto TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (bono_id) REFERENCES bonos (id) ON DELETE CASCADE,
                    FOREIGN KEY (tipo_id) REFERENCES justificacion_tipos (id) ON DELETE CASCADE,
                    UNIQUE(bono_id, tipo_id)
                )
            """)
            tipos = await self.db.fetch_all("SELECT id, con_goce_sueldo FROM justificacion_tipos")
            ops = []
            for b in await self.db.fetch_all("SELECT id FROM bonos"):
                for t in tipos:
                    ef = "asistido" if t['con_goce_sueldo'] else ("proporcion" if es_prop(b['id']) else "pierde")
                    ops.append(("INSERT INTO bono_efectos (bono_id, tipo_id, efecto) VALUES (?, ?, ?)", (b['id'], t['id'], ef)))
            if ops:
                await self.db.execute_batch(ops)
            logger.info(f"✨ Tabla 'bono_efectos' creada y llenada con lo de hoy ({len(ops)} combinaciones)")

    @staticmethod
    def _ids(texto) -> Optional[List[int]]:
        """'6,7' → [6, 7]; vacío → None."""
        ids = [int(x) for x in str(texto or '').split(',') if x.strip()]
        return ids or None

    async def _init_cargos_de_reglas(self):
        """Agrega a bono_reglas los cargos por su identificador (cargos_req_ids, cargos_excl_ids). La primera vez los llena
        con los nombres escritos de hoy, buscándolos en la lista de cargos y en sus alias. Un nombre que no está en la lista
        se avisa en el registro; si una regla pedía cargos y ninguno está en la lista, queda con el cargo 0 (no lo recibe
        nadie, igual que hoy, en vez de pasar a «todos»)."""
        get_cols = getattr(self.db, 'get_column_names', None)
        if not get_cols:
            return
        cols = await get_cols("bono_reglas")
        if "cargos_req_ids" in cols:
            return
        await self.db.execute("ALTER TABLE bono_reglas ADD COLUMN cargos_req_ids TEXT")
        await self.db.execute("ALTER TABLE bono_reglas ADD COLUMN cargos_excl_ids TEXT")
        por_nombre = {}
        for c in await self.db.fetch_all("SELECT id, nombre FROM cargos"):
            por_nombre[str(c['nombre']).strip().upper()] = c['id']
        for a in await self.db.fetch_all("SELECT alias, cargo_id FROM cargos_alias"):
            por_nombre.setdefault(str(a['alias']).strip().upper(), a['cargo_id'])

        def a_ids(texto, regla_id, que):
            nombres = [n.strip().upper() for n in str(texto or '').split(',') if n.strip() and n.strip().upper() not in ('NONE', 'NULL')]
            ids = []
            for n in nombres:
                if n in por_nombre:
                    ids.append(por_nombre[n])
                else:
                    logger.error(f"❗ Regla de bono {regla_id}: el cargo {que} «{n}» no está en la lista de cargos. Revise la regla en Configuración → Bonos.")
            if nombres and not ids:
                return "0" if que == "requerido" else None
            return ",".join(str(i) for i in dict.fromkeys(ids)) or None

        for r in await self.db.fetch_all("SELECT id, cargo_requerido, cargos_excluidos FROM bono_reglas"):
            await self.db.execute("UPDATE bono_reglas SET cargos_req_ids = ?, cargos_excl_ids = ? WHERE id = ?",
                                  (a_ids(r['cargo_requerido'], r['id'], "requerido"), a_ids(r['cargos_excluidos'], r['id'], "excluido"), r['id']))
        logger.info("✨ Migración: cargos de las reglas de bono guardados por su identificador")

    CLAVE_BONO_PRODUCTOS_4 = "bono_productos_4"

    async def _init_bono_productos_4(self):
        """Columna bonos.tipo (pesos / beneficio) y el bono «4 Productos» (beneficio en especie). Hasta hoy, 4 Productos
        tomaba el bono que se llamara «compromiso» y le cambiaba las reglas en el código (cualquier cargo y contrato). La
        primera vez se crea un bono propio con eso mismo: una regla para todos, y los efectos de las faltas copiados de
        Compromiso; queda activo solo si Compromiso lo estaba (sin Compromiso activo, 4 Productos no miraba la asistencia).
        4 Productos lo lee por su identificador (ajuste «bono_productos_4»), no por su nombre."""
        get_cols = getattr(self.db, 'get_column_names', None)
        if get_cols and "tipo" not in await get_cols("bonos"):
            await self.db.execute("ALTER TABLE bonos ADD COLUMN tipo TEXT DEFAULT 'pesos'")
            await self.db.execute("UPDATE bonos SET tipo = 'pesos' WHERE tipo IS NULL")
            logger.info("✨ Migración: columna 'tipo' agregada a bonos")
        # Antigüedad mínima para recibir el beneficio (meses desde el mes de ingreso), configurable en el bono «4 Productos»
        # (decisión de la persona dueña, 22-11-2026). Antes estaba escrita en el código: «a partir del segundo mes» = 1.
        nueva_antig = bool(get_cols and "antiguedad_meses" not in await get_cols("bonos"))
        if nueva_antig:
            await self.db.execute("ALTER TABLE bonos ADD COLUMN antiguedad_meses INTEGER")
            logger.info("✨ Migración: columna 'antiguedad_meses' agregada a bonos")
        if not await self.db.table_exists("ajustes"):
            return
        ya = await self.db.fetch_one("SELECT valor FROM ajustes WHERE clave = ?", (self.CLAVE_BONO_PRODUCTOS_4,))
        if ya:
            if nueva_antig:
                await self.db.execute("UPDATE bonos SET antiguedad_meses = 1 WHERE id = ?", (int(ya['valor']),))
                ConfiguracionRepository._bonos_cache = None
                logger.info("✨ 4 Productos: antigüedad mínima de 1 mes (lo que estaba escrito en el código)")
            return
        # Solo para llenar la primera vez con lo de hoy: el código de antes buscaba este nombre
        comp = await self.db.fetch_one("SELECT id, activo, efecto_inasistencia FROM bonos WHERE LOWER(TRIM(nombre)) = 'compromiso'")
        res = await self.db.execute(
            "INSERT INTO bonos (nombre, descripcion, activo, efecto_inasistencia, tipo, antiguedad_meses) VALUES (?, ?, ?, ?, 'beneficio', 1)",
            ("4 Productos", "Beneficio en especie: decide por asistencia quién recibe los 4 productos. No tiene monto en pesos.",
             1 if comp and comp['activo'] else 0, "pierde"))
        bono_id = res.lastrowid
        await self.db.execute(
            "INSERT INTO bono_reglas (bono_id, monto, asistencia_minima, es_proporcional, version, fecha_inicio) VALUES (?, 0, 0, 0, 1, ?)",
            (bono_id, date.today().isoformat()))
        if comp:
            filas = await self.db.fetch_all("SELECT tipo_id, efecto FROM bono_efectos WHERE bono_id = ?", (comp['id'],))
            efectos = {r['tipo_id']: ("pierde" if r['efecto'] == "proporcion" else r['efecto']) for r in filas}
        else:
            efectos = {t['id']: ("asistido" if t['con_goce_sueldo'] else "pierde")
                       for t in await self.db.fetch_all("SELECT id, con_goce_sueldo FROM justificacion_tipos")}
        if efectos:
            await self.db.execute_batch([("INSERT INTO bono_efectos (bono_id, tipo_id, efecto) VALUES (?, ?, ?)", (bono_id, t, e))
                                         for t, e in efectos.items()])
        await self.db.execute("INSERT INTO ajustes (clave, valor, descripcion) VALUES (?, ?, ?)",
                              (self.CLAVE_BONO_PRODUCTOS_4, str(bono_id), "Bono (beneficio) que decide quién recibe 4 Productos"))
        ConfiguracionRepository._bonos_cache = None
        logger.info(f"✨ Bono «4 Productos» creado (id {bono_id}) con lo que hacía hoy 4 Productos")

    async def get_id_bono_productos_4(self) -> Optional[int]:
        r = await self.db.fetch_one("SELECT valor FROM ajustes WHERE clave = ?", (self.CLAVE_BONO_PRODUCTOS_4,))
        try:
            return int(r['valor']) if r else None
        except (TypeError, ValueError):
            return None

    async def get_tipos_de_bonos(self) -> Dict[int, str]:
        return {r['id']: (r.get('tipo') or 'pesos') for r in await self.db.fetch_all("SELECT id, tipo FROM bonos")}

    async def set_efectos_de_bono(self, bono_id: int, efectos: Dict[int, str]) -> None:
        """Reemplaza el efecto de cada justificación en un bono."""
        ConfiguracionRepository._bonos_cache = None
        ops = [("DELETE FROM bono_efectos WHERE bono_id = ?", (bono_id,))]
        ops += [("INSERT INTO bono_efectos (bono_id, tipo_id, efecto) VALUES (?, ?, ?)", (bono_id, int(t), e)) for t, e in efectos.items()]
        await self.db.execute_batch(ops)

    async def set_efectos_de_tipo(self, tipo_id: int, efectos: Dict[int, str]) -> None:
        """Reemplaza el efecto de una justificación en cada bono."""
        ConfiguracionRepository._bonos_cache = None
        ops = [("DELETE FROM bono_efectos WHERE tipo_id = ?", (tipo_id,))]
        ops += [("INSERT INTO bono_efectos (bono_id, tipo_id, efecto) VALUES (?, ?, ?)", (int(b), tipo_id, e)) for b, e in efectos.items()]
        await self.db.execute_batch(ops)

    async def set_efecto_inasistencia(self, bono_id: int, efecto: str) -> None:
        ConfiguracionRepository._bonos_cache = None
        await self.db.execute("UPDATE bonos SET efecto_inasistencia = ? WHERE id = ?", (efecto, bono_id))

    async def get_ids_bonos(self) -> List[int]:
        return [r['id'] for r in await self.db.fetch_all("SELECT id FROM bonos")]

    async def get_ids_tipos_justificacion(self) -> List[int]:
        return [r['id'] for r in await self.db.fetch_all("SELECT id FROM justificacion_tipos")]

    # --- BONOS ---
    async def create_bono(self, bono: BonoCreate) -> int:
        ConfiguracionRepository._bonos_cache = None
        try:
            logger.info("Iniciando creación de bono...")
            res = await self.db.execute(
                "INSERT INTO bonos (nombre, descripcion, activo, tipo) VALUES (?, ?, ?, ?)",
                (bono.nombre, bono.descripcion, 1 if bono.activo else 0, bono.tipo or 'pesos')
            )
            bono_id = res.lastrowid
            logger.info(f"Bono Header creado con ID: {bono_id}")
            if bono_id and int(bono_id) > 0:
                await self._guardar_periodicidad(bono_id, bono)

            if not bono_id or int(bono_id) <= 0:
                logger.error(f"FATAL: ID de bono inválido obtenido: {bono_id}")
                raise ValueError("No se pudo obtener un ID válido para el bono")
            
            try:
                for regla in bono.reglas:
                    logger.debug(f"Insertando regla para bono {bono_id}: {regla}")
                    await self.create_regla_bono(bono_id, regla)
                logger.info(f"Reglas insertadas correctamente para bono {bono_id}")

                # Nota: la inserción en area_bonos la maneja ConfiguracionService.create_bono
                # para evitar doble escritura que genere duplicados o condiciones de carrera.

                return bono_id
            except Exception as e_rules:
                # Rollback manual: Eliminar el bono huérfano si fallan las reglas
                logger.error(f"Error creando reglas para bono {bono_id}: {e_rules} - Realizando Rollback")
                await self.db.execute("DELETE FROM bonos WHERE id = ?", (bono_id,))
                raise e_rules

        except Exception as e:
            logger.error(f"Error creando bono: {e}")
            raise

    async def create_regla_bono(self, bono_id: int, regla: BonoReglaCreate) -> int:
        ConfiguracionRepository._bonos_cache = None
        # Los cargos se guardan por su identificador; el nombre escrito se rehace desde la lista (solo para leerlo)
        nombres = {c['id']: c['nombre'] for c in await self.db.fetch_all("SELECT id, nombre FROM cargos")}
        txt = lambda ids: ", ".join(nombres[i] for i in ids if i in nombres) if ids else None
        ids_txt = lambda ids: ",".join(str(i) for i in dict.fromkeys(ids)) if ids else None
        req_ids, excl_ids = regla.cargos_req_ids, regla.cargos_excl_ids
        if req_ids is None and excl_ids is None and (regla.cargo_requerido or regla.cargos_excluidos):
            # Llegó con los nombres escritos (forma antigua): se buscan en la lista, igual que en el llenado inicial
            por_nombre = {str(n).strip().upper(): i for i, n in nombres.items()}
            for a in await self.db.fetch_all("SELECT alias, cargo_id FROM cargos_alias"):
                por_nombre.setdefault(str(a['alias']).strip().upper(), a['cargo_id'])
            a_ids = lambda t: [por_nombre[n.strip().upper()] for n in str(t or '').split(',') if n.strip().upper() in por_nombre]
            req_ids = a_ids(regla.cargo_requerido) or ([0] if str(regla.cargo_requerido or '').strip() else None)
            excl_ids = a_ids(regla.cargos_excluidos) or None
        req_txt, excl_txt = txt(req_ids), txt(excl_ids)
        query = """
            INSERT INTO bono_reglas (
                bono_id, monto, asistencia_minima, tipo_contrato,
                cargo_requerido, cargos_excluidos, es_proporcional,
                version, fecha_inicio, cargos_req_ids, cargos_excl_ids
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            bono_id, regla.monto, regla.asistencia_minima, regla.tipo_contrato,
            req_txt, excl_txt, 1 if regla.es_proporcional else 0,
            regla.version, str(regla.fecha_inicio), ids_txt(req_ids), ids_txt(excl_ids)
        )
        try:
            res = await self.db.execute(query, params)
            return res.lastrowid
        except Exception as e:
            logger.error(f"Falló inserción de regla: ID={bono_id}, Regla={regla} - Error: {e}")
            raise

    async def delete_bono(self, bono_id: int) -> bool:
        ConfiguracionRepository._bonos_cache = None
        try:
            # Por ON DELETE CASCADE las reglas deberían borrarse solas si la DB lo soporta, 
            # pero lo hacemos explícito por seguridad en SQLite si PRAGMA foreign_keys no está activo
            await self.db.execute("DELETE FROM bono_reglas WHERE bono_id = ?", (bono_id,))
            await self.db.execute("DELETE FROM bono_efectos WHERE bono_id = ?", (bono_id,))
            res = await self.db.execute("DELETE FROM bonos WHERE id = ?", (bono_id,))
            return res.rowcount > 0
        except Exception as e:
            logger.error(f"Error eliminando bono: {e}")
            raise

    async def update_bono(self, bono_id: int, bono: BonoCreate) -> bool:
        ConfiguracionRepository._bonos_cache = None
        try:
            # 1. Actualizar datos maestros
            await self.db.execute(
                "UPDATE bonos SET nombre = ?, descripcion = ?, activo = ? WHERE id = ?",
                (bono.nombre, bono.descripcion, 1 if bono.activo else 0, bono_id)
            )
            if bono.tipo:
                await self.db.execute("UPDATE bonos SET tipo = ? WHERE id = ?", (bono.tipo, bono_id))
            if bono.antiguedad_meses is not None:
                await self.db.execute("UPDATE bonos SET antiguedad_meses = ? WHERE id = ?", (bono.antiguedad_meses, bono_id))
            await self._guardar_periodicidad(bono_id, bono)
            
            # 2. Reemplazar reglas (borrar anteriores e insertar nuevas)
            await self.db.execute("DELETE FROM bono_reglas WHERE bono_id = ?", (bono_id,))
            for regla in bono.reglas:
                await self.create_regla_bono(bono_id, regla)

            # 3. Reemplazar áreas asignadas — SOLO si area_ids fue enviado explícitamente
            # Si area_ids is None → no tocar area_bonos (preservar las existentes)
            # Si area_ids == [] → borrar todas (intención explícita de desmarcar todo)
            if bono.area_ids is not None:
                await self.db.execute("DELETE FROM area_bonos WHERE bono_id = ?", (bono_id,))
                for area_id in bono.area_ids:
                    await self.db.execute(
                        "INSERT OR IGNORE INTO area_bonos (area_id, bono_id) VALUES (?, ?)",
                        (area_id, bono_id)
                    )
                logger.info(f"Áreas {bono.area_ids} actualizadas para bono {bono_id}")

            return True
        except Exception as e:
            logger.error(f"Error actualizando bono: {e}")
            raise

    async def _guardar_periodicidad(self, bono_id: int, bono: BonoCreate) -> None:
        """Periodicidad (mensual / semanal) y horarios del bono, si vienen en el pedido."""
        if getattr(bono, 'periodicidad', None):
            await self.db.execute("UPDATE bonos SET periodicidad = ? WHERE id = ?", (bono.periodicidad, bono_id))
        if getattr(bono, 'filtra_areas', None) is not None:
            await self.db.execute("UPDATE bonos SET filtra_areas = ? WHERE id = ?", (1 if bono.filtra_areas else 0, bono_id))
        if getattr(bono, 'turnos_ids', None) is not None:
            ids = ",".join(str(int(i)) for i in dict.fromkeys(bono.turnos_ids)) or None
            await self.db.execute("UPDATE bonos SET turnos_ids = ? WHERE id = ?", (ids, bono_id))

    async def get_bonos_para_asistente(self) -> List[Dict]:
        """Id, nombre y descripción de todos los bonos, por nombre (asistente de alta)."""
        return await self.db.fetch_all("SELECT id, nombre, descripcion FROM bonos ORDER BY nombre ASC")

    async def get_bonos_de_area(self, area_id: int) -> List[Dict]:
        """Los bonos asignados a un área."""
        return await self.db.fetch_all("SELECT bono_id FROM area_bonos WHERE area_id = ?", (area_id,))

    async def get_all_bonos(self) -> List[Dict]:
        """Obtener todos los bonos con sus reglas (con caché en memoria)"""
        if ConfiguracionRepository._bonos_cache is not None:
            return ConfiguracionRepository._bonos_cache

        try:
            # 1. Obtener Bonos
            query = "SELECT * FROM bonos ORDER BY nombre"
            bonos = await self.db.fetch_all(query)
            
            # 2. Obtener Reglas para cada bono
            id_p4 = await self.get_id_bono_productos_4() if await self.db.table_exists("ajustes") else None
            result = []
            for b in bonos:
                bono_dict = dict(b)
                # Convertir activo a bool si es necesario, aunque SQLite devuelve 0/1
                bono_dict['activo'] = bool(b['activo'])
                bono_dict['tipo'] = b.get('tipo') or 'pesos'
                bono_dict['usa_productos_4'] = (b['id'] == id_p4)
                bono_dict['periodicidad'] = b.get('periodicidad') or 'mensual'
                bono_dict['turnos_ids'] = self._ids(b.get('turnos_ids')) or []
                
                query_reglas = "SELECT * FROM bono_reglas WHERE bono_id = ?"
                reglas = await self.db.fetch_all(query_reglas, (b['id'],))
                
                # Obtener áreas asignadas
                query_areas = "SELECT area_id FROM area_bonos WHERE bono_id = ?"
                areas = await self.db.fetch_all(query_areas, (b['id'],))
                bono_dict['area_ids'] = [a['area_id'] for a in areas]
                bono_dict['filtra_areas'] = bool(b.get('filtra_areas'))
                nombres_area = {r['id']: r['nombre'] for r in await self.db.fetch_all("SELECT id, nombre FROM areas")} if areas else {}
                bono_dict['area_nombres'] = [nombres_area[i] for i in bono_dict['area_ids'] if i in nombres_area]

                # Efecto de cada justificación en este bono (etapa B3a): {tipo_id: efecto}
                efectos = await self.db.fetch_all("SELECT tipo_id, efecto FROM bono_efectos WHERE bono_id = ?", (b['id'],))
                bono_dict['efectos'] = {int(e['tipo_id']): e['efecto'] for e in efectos}
                
                # Formatear reglas
                reglas_fmt = []
                for r in reglas:
                    r_dict = dict(r)
                    r_dict['es_proporcional'] = bool(r['es_proporcional'])
                    r_dict['cargos_req_ids'] = self._ids(r_dict.get('cargos_req_ids'))
                    r_dict['cargos_excl_ids'] = self._ids(r_dict.get('cargos_excl_ids'))
                    reglas_fmt.append(r_dict)
                    
                bono_dict['reglas'] = reglas_fmt
                result.append(bono_dict)
                
            ConfiguracionRepository._bonos_cache = result
            return result
        except Exception as e:
            logger.error(f"Error getting all bonos: {e}")
            return []

    # --- JUSTIFICACIONES ---
    async def get_all_tipos_justificacion(self) -> List[Dict]:
        """Obtener todos los tipos, incluyendo inactivos para gestión"""
        return await self.db.fetch_all("SELECT * FROM justificacion_tipos ORDER BY nombre")

    async def create_tipo_justificacion(self, tipo: JustificacionTipoCreate) -> int:
        query = """
            INSERT INTO justificacion_tipos (
                nombre, descripcion, con_goce_sueldo, dias_habiles, pagador, dias_defecto, activo,
                min_dias, max_dias, frecuencia_anual, dias_corridos, sobreescribe_feriados, 
                descuenta_remuneracion, es_horas_sindicales,
                es_por_horas, genera_deuda_horaria, nomenclatura
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            tipo.nombre, tipo.descripcion, 
            1 if tipo.con_goce_sueldo else 0,
            1 if tipo.dias_habiles else 0,
            tipo.pagador, 
            tipo.dias_defecto,
            1 if tipo.activo else 0,
            tipo.min_dias,
            tipo.max_dias,
            tipo.frecuencia_anual,
            1 if tipo.dias_corridos else 0,
            1 if tipo.sobreescribe_feriados else 0,
            1 if tipo.descuenta_remuneracion else 0,
            1 if tipo.es_horas_sindicales else 0,
            1 if tipo.es_por_horas else 0,
            1 if tipo.genera_deuda_horaria else 0,
            tipo.nomenclatura
        )
        res = await self.db.execute(query, params)
        return res.lastrowid

    async def update_tipo_justificacion(self, tipo_id: int, tipo: JustificacionTipoCreate) -> bool:
        query = """
            UPDATE justificacion_tipos SET
                nombre = ?, descripcion = ?, con_goce_sueldo = ?,
                dias_habiles = ?, pagador = ?, dias_defecto = ?, activo = ?,
                min_dias = ?, max_dias = ?, frecuencia_anual = ?,
                dias_corridos = ?, sobreescribe_feriados = ?,
                descuenta_remuneracion = ?, es_horas_sindicales = ?,
                es_por_horas = ?, genera_deuda_horaria = ?, nomenclatura = ?
            WHERE id = ?
        """
        params = (
            tipo.nombre, tipo.descripcion, 
            1 if tipo.con_goce_sueldo else 0,
            1 if tipo.dias_habiles else 0,
            tipo.pagador,
            tipo.dias_defecto,
            1 if tipo.activo else 0,
            tipo.min_dias,
            tipo.max_dias,
            tipo.frecuencia_anual,
            1 if tipo.dias_corridos else 0,
            1 if tipo.sobreescribe_feriados else 0,
            1 if tipo.descuenta_remuneracion else 0,
            1 if tipo.es_horas_sindicales else 0,
            1 if tipo.es_por_horas else 0,
            1 if tipo.genera_deuda_horaria else 0,
            tipo.nomenclatura,
            tipo_id
        )
        res = await self.db.execute(query, params)
        return res.rowcount > 0

    async def delete_tipo_justificacion(self, tipo_id: int) -> bool:
        try:
            ConfiguracionRepository._bonos_cache = None
            await self.db.execute("DELETE FROM bono_efectos WHERE tipo_id = ?", (tipo_id,))
            res = await self.db.execute("DELETE FROM justificacion_tipos WHERE id = ?", (tipo_id,))
            return res.rowcount > 0
        except Exception as e:
            logger.error(f"Error eliminando tipo justificación: {e}")
            raise

    async def get_tipos_justificacion(self) -> List[Dict]:
        return await self.db.fetch_all("SELECT * FROM justificacion_tipos WHERE activo = 1 ORDER BY nombre")

    # --- PAGADORES ---
    async def get_all_pagadores(self, solo_activos: bool = True) -> List[Dict]:
        query = "SELECT * FROM cat_pagadores"
        if solo_activos:
            query += " WHERE activo = 1"
        query += " ORDER BY nombre"
        return await self.db.fetch_all(query)

    async def create_pagador(self, nombre: str) -> int:
        res = await self.db.execute("INSERT INTO cat_pagadores (nombre, activo) VALUES (?, 1)", (nombre,))
        return res.lastrowid

    async def update_pagador(self, pagador_id: int, nombre: str, activo: bool) -> bool:
        res = await self.db.execute(
            "UPDATE cat_pagadores SET nombre = ?, activo = ? WHERE id = ?",
            (nombre, 1 if activo else 0, pagador_id)
        )
        return res.rowcount > 0

    async def create_justificacion(self, j: JustificacionCreate) -> int:
        query = """
            INSERT INTO justificaciones (
                empleado_id, tipo_id, fecha_inicio, fecha_fin, 
                hora_inicio, hora_fin, observaciones, documento_url
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
        params = (
            j.empleado_id, j.tipo_id, str(j.fecha_inicio), str(j.fecha_fin), 
            j.hora_inicio, j.hora_fin, j.observaciones, j.documento_url
        )
        res = await self.db.execute(query, params)
        return res.lastrowid

    async def get_justificaciones_empleado(self, empleado_id: int) -> List[Dict]:
        query = """
            SELECT j.*, t.nombre as tipo_nombre, t.con_goce_sueldo
            FROM justificaciones j
            JOIN justificacion_tipos t ON j.tipo_id = t.id
            WHERE j.empleado_id = ?
            ORDER BY j.fecha_inicio DESC
        """
        return await self.db.fetch_all(query, (empleado_id,))

    async def cerrar_permiso_activo(self, empleado_id: int, fecha: str, hora_fin: str) -> bool:
        """Cierra un permiso que fue abierto sin hora de fin"""
        query = """
            UPDATE justificaciones 
            SET hora_fin = ? 
            WHERE empleado_id = ? 
              AND fecha_inicio = ? 
              AND hora_fin IS NULL
        """
        res = await self.db.execute(query, (hora_fin, empleado_id, fecha))
        return res.rowcount > 0

    async def get_justificacion_by_id(self, justificacion_id: int) -> Optional[Dict]:
        """Obtiene una justificación por su ID"""
        return await self.db.fetch_one(
            "SELECT * FROM justificaciones WHERE id = ?", (justificacion_id,))

    async def update_justificacion(self, justificacion_id: int, datos: dict) -> bool:
        """Actualiza una justificación existente"""
        query = """
            UPDATE justificaciones SET
                tipo_id = ?, fecha_inicio = ?, fecha_fin = ?,
                hora_inicio = ?, hora_fin = ?, observaciones = ?,
                documento_url = ?
            WHERE id = ?
        """
        res = await self.db.execute(query, (
            datos['tipo_id'], str(datos['fecha_inicio']), str(datos['fecha_fin']),
            datos.get('hora_inicio'), datos.get('hora_fin'),
            datos.get('observaciones'), datos.get('documento_url'),
            justificacion_id
        ))
        return res.rowcount > 0

    async def delete_justificacion(self, justificacion_id: int) -> Optional[Dict]:
        """Elimina una justificación. Retorna los datos previos para recálculo."""
        existing = await self.db.fetch_one(
            "SELECT * FROM justificaciones WHERE id = ?", (justificacion_id,))
        if not existing:
            return None
        await self.db.execute(
            "DELETE FROM justificaciones WHERE id = ?", (justificacion_id,))
        logger.info(f"Justificación ID={justificacion_id} eliminada (emp={existing['empleado_id']}, "
                     f"{existing['fecha_inicio']} → {existing['fecha_fin']})")
        return existing

    async def get_justificaciones_dia_empleado(self, empleado_id: int, fecha: str) -> List[Dict]:
        """Obtiene todas las justificaciones (día completo o por horas) para un empleado en una fecha"""
        query = """
            SELECT j.*, t.nombre as tipo_nombre, t.nomenclatura as tipo_nomenclatura, t.con_goce_sueldo, t.pagador,
                   t.dias_corridos, t.sobreescribe_feriados, t.descuenta_remuneracion, t.es_horas_sindicales,
                   t.es_por_horas, t.genera_deuda_horaria
            FROM justificaciones j
            JOIN justificacion_tipos t ON j.tipo_id = t.id
            WHERE j.empleado_id = ? 
              AND (date(j.fecha_inicio) <= date(?) AND date(j.fecha_fin) >= date(?))
            ORDER BY j.hora_inicio ASC
        """
        return await self.db.fetch_all(query, (empleado_id, fecha, fecha))

    # --- ASIGNACIÓN DE BONOS (HISTÓRICOS) ---
    async def create_asignacion(self, empleado_id: int, bono_id: int, fecha_desde: str) -> int:
        """Crear una asignación explícita de bono"""
        query = """
            INSERT INTO bono_asignaciones (empleado_id, bono_id, fecha_desde, fecha_hasta)
            VALUES (?, ?, ?, NULL)
        """
        res = await self.db.execute(query, (empleado_id, bono_id, fecha_desde))
        return res.lastrowid

    async def count_justificaciones_anio(self, empleado_id: int, tipo_id: int, anio: int) -> int:
        """Contar cuántas justificaciones de este tipo tiene el empleado en el año"""
        query = """
            SELECT COUNT(*) as count
            FROM justificaciones
            WHERE empleado_id = ?
            AND tipo_id = ?
            AND strftime('%Y', fecha_inicio) = ?
        """
        res = await self.db.fetch_one(query, (empleado_id, tipo_id, str(anio)))
        return res['count'] if res else 0

    async def get_active_asignaciones_batch(self, empleado_ids: List[int], fecha: str) -> List[Dict]:
        """
        Obtener asignaciones activas para una lista de empleados en una sola query.
        Retorna lista plana de asignaciones.
        """
        if not empleado_ids:
            return []
            
        placeholders = ','.join(['?'] * len(empleado_ids))
        query = f"""
            SELECT a.*, b.nombre as bono_nombre, b.id as bono_id
            FROM bono_asignaciones a
            JOIN bonos b ON a.bono_id = b.id
            WHERE a.empleado_id IN ({placeholders})
            AND date(a.fecha_desde) <= date(?)
            AND (a.fecha_hasta IS NULL OR date(a.fecha_hasta) >= date(?))
            AND b.activo = 1
        """
        # Params: list of ids + fecha + fecha
        params = empleado_ids + [fecha, fecha]
        return await self.db.fetch_all(query, tuple(params))

    # --- AJUSTES GLOBALES ---
    async def get_all_ajustes(self) -> List[Dict]:
        return await self.db.fetch_all("SELECT * FROM ajustes ORDER BY clave")

    async def get_ajuste(self, clave: str, default: Any = None) -> Any:
        res = await self.db.fetch_one("SELECT valor FROM ajustes WHERE clave = ?", (clave,))
        return res['valor'] if res else default

    async def set_ajuste(self, clave: str, valor: str) -> bool:
        await self.db.execute(
            "INSERT OR REPLACE INTO ajustes (clave, valor) VALUES (?, ?)",
            (clave, str(valor))
        )
        return True

    async def get_notificaciones_areas(self) -> List[dict]:
        return await self.db.fetch_all("SELECT id, area, emails FROM notificaciones_areas ORDER BY area ASC")

    async def get_notificaciones_area(self, area: str) -> str:
        res = await self.db.fetch_one("SELECT emails FROM notificaciones_areas WHERE area = ?", (area,))
        return res['emails'] if res else ""

    async def set_notificaciones_area(self, area: str, emails: str) -> bool:
        # Since area is UNIQUE, we can do INSERT OR REPLACE
        await self.db.execute(
            "INSERT OR REPLACE INTO notificaciones_areas (area, emails) VALUES (?, ?)",
            (area, emails)
        )
        return True
    
    async def delete_notificaciones_area(self, area: str) -> bool:
        await self.db.execute("DELETE FROM notificaciones_areas WHERE area = ?", (area,))
        return True

    # --- PERIODOS RRHH ---
    async def _auto_heal_periodos(self):
        import time
        now = time.time()
        if now - ConfiguracionRepository._last_auto_heal_time < 300.0:
            return
        ConfiguracionRepository._last_auto_heal_time = now
        
        try:
            cerrados = await self.db.fetch_all("SELECT * FROM periodos_rrhh WHERE estado = 'cerrado'")
            for p in cerrados:
                f_ini = p["fecha_inicio"]
                f_fin = p["fecha_fin"]
                
                active_res = await self.db.fetch_all(
                    """
                    SELECT DISTINCT ar.nombre FROM empleados e
                    JOIN historial_areas ha ON e.id = ha.empleado_id AND ha.validado = 1
                        AND (? >= ha.fecha_desde AND (ha.fecha_hasta IS NULL OR ha.fecha_hasta = '' OR ? <= ha.fecha_hasta))
                    JOIN areas ar ON ha.area_id = ar.id
                    JOIN asignacion_turnos at ON e.id = at.empleado_id
                        AND (? >= at.fecha_inicio AND (at.fecha_fin IS NULL OR at.fecha_fin = '' OR ? <= at.fecha_fin))
                    WHERE e.activo = 1 AND (e.excluido_asistencia IS NULL OR e.excluido_asistencia = 0)
                    """,
                    (f_fin, f_ini, f_fin, f_ini)
                )
                active_areas = {r['nombre'] for r in active_res if r['nombre']}
                
                closed_res = await self.db.fetch_all(
                    "SELECT DISTINCT area FROM cierres_periodos WHERE fecha_inicio = ? AND fecha_fin = ? AND area IS NOT NULL",
                    (f_ini, f_fin)
                )
                closed_areas = {r['area'] for r in closed_res if r['area']}
                
                if active_areas and not active_areas.issubset(closed_areas):
                    logger.warning(
                        f"[Auto-Healing] Reabriendo periodo {p['mes_cierre']} porque hay areas activas no cerradas. "
                        f"Activas: {active_areas} | Cerradas: {closed_areas}"
                    )
                    await self.db.execute(
                        "UPDATE periodos_rrhh SET estado = 'abierto' WHERE id = ?",
                        (p["id"],)
                    )
                    await self.db.execute("UPDATE periodos_rrhh SET activo = 0")
                    await self.db.execute("UPDATE periodos_rrhh SET activo = 1 WHERE id = ?", (p["id"],))
        except Exception as e_heal:
            logger.warning(f"Error en auto-healing de periodos: {e_heal}")

    async def _informes_del_area(self, area: str, f_ini: str, f_fin: str) -> List[Dict[str, Any]]:
        """Los informes de cierre del área en el tramo, uno por tipo de horario, desde los horarios asignados (sin
        recalcular): [{'tipo': 'CICLO' | 'BOLSA', 'titulo': '42 horas'}], en el orden del informe PDF."""
        from backend.services.informe_cierre_pdf import TIPOS_BOLSA, horas_txt
        try:
            filas = await self.db.fetch_all(
                """
                SELECT DISTINCT t.tipo_programacion, t.meta_horas_semanales FROM asignacion_turnos at
                JOIN turnos t ON t.id = at.turno_id
                JOIN historial_areas ha ON ha.empleado_id = at.empleado_id AND ha.validado = 1
                    AND (? >= ha.fecha_desde AND (ha.fecha_hasta IS NULL OR ha.fecha_hasta = '' OR ? <= ha.fecha_hasta))
                JOIN areas ar ON ar.id = ha.area_id
                WHERE ar.nombre = ? AND at.fecha_inicio <= ? AND (at.fecha_fin IS NULL OR at.fecha_fin = '' OR at.fecha_fin >= ?)
                """,
                (f_fin, f_ini, area, f_fin, f_ini))
        except Exception as e:
            logger.warning(f"[Tramos] no se pudieron leer los tipos de horario de {area}: {e}")
            return []
        horas = {'CICLO': set(), 'BOLSA': set()}
        for r in filas:
            tipo = 'BOLSA' if (r['tipo_programacion'] or '') in TIPOS_BOLSA else 'CICLO'
            horas.setdefault(tipo, set())
            if r['meta_horas_semanales'] is not None:
                horas[tipo].add(float(r['meta_horas_semanales']))
        presentes = {'BOLSA' if (r['tipo_programacion'] or '') in TIPOS_BOLSA else 'CICLO' for r in filas}
        return [{'tipo': t, 'titulo': ' y '.join(horas_txt(x) for x in sorted(horas[t])) or ('Ciclo' if t == 'CICLO' else 'Bolsa')}
                for t in ('CICLO', 'BOLSA') if t in presentes]

    async def get_all_periodos_rrhh(self) -> List[Dict[str, Any]]:
        await self._auto_heal_periodos()
        periodos = await self.db.fetch_all("SELECT * FROM periodos_rrhh ORDER BY fecha_inicio DESC")
        
        results = []
        for p in periodos:
            p_dict = dict(p)
            f_ini = p_dict["fecha_inicio"]
            f_fin = p_dict["fecha_fin"]
            
            # Áreas activas (Regla V2)
            active_res = await self.db.fetch_all(
                """
                SELECT DISTINCT ar.nombre FROM empleados e
                JOIN historial_areas ha ON e.id = ha.empleado_id AND ha.validado = 1
                    AND (? >= ha.fecha_desde AND (ha.fecha_hasta IS NULL OR ha.fecha_hasta = '' OR ? <= ha.fecha_hasta))
                JOIN areas ar ON ha.area_id = ar.id
                JOIN asignacion_turnos at ON e.id = at.empleado_id
                    AND (? >= at.fecha_inicio AND (at.fecha_fin IS NULL OR at.fecha_fin = '' OR ? <= at.fecha_fin))
                WHERE e.activo = 1 AND (e.excluido_asistencia IS NULL OR e.excluido_asistencia = 0)
                """,
                (f_fin, f_ini, f_fin, f_ini)
            )
            active_areas = {r['nombre'] for r in active_res if r['nombre']}
            
            # Áreas cerradas, con cuándo y quién cerró cada una (la pantalla de Tramos de cierre lo muestra)
            closed_res = await self.db.fetch_all(
                "SELECT area, created_at, username FROM cierres_periodos WHERE fecha_inicio = ? AND fecha_fin = ? AND area IS NOT NULL ORDER BY created_at",
                (f_ini, f_fin)
            )
            closed_areas = {r['area'] for r in closed_res if r['area']}
            p_dict["cierres"] = {r['area']: {"fecha": str(r['created_at'] or '')[:10], "por": r['username'] or '',
                                             "informes": await self._informes_del_area(r['area'], f_ini, f_fin)}
                                 for r in closed_res if r['area']}

            p_dict["areas_cerradas"] = sorted(list(closed_areas))
            p_dict["areas_pendientes"] = sorted(list(active_areas - closed_areas))
            
            results.append(p_dict)
            
        return results

    async def periodo_rrhh_que_empieza(self, fecha_inicio: str) -> Optional[Dict[str, Any]]:
        """El período configurado que empieza ese día (para que el cierre y sus informes usen su fecha de fin)."""
        return await self.db.fetch_one("SELECT * FROM periodos_rrhh WHERE fecha_inicio = ? LIMIT 1", (fecha_inicio,))

    async def get_periodo_rrhh_activo(self) -> Optional[Dict[str, Any]]:
        await self._auto_heal_periodos()
        return await self.db.fetch_one("SELECT * FROM periodos_rrhh WHERE activo = 1 LIMIT 1")

    async def get_periodo_rrhh_activo_area(self, area: str) -> Optional[Dict[str, Any]]:
        await self._auto_heal_periodos()
        from datetime import datetime
        # Obtener el periodo que contiene la fecha actual
        hoy_str = datetime.now().strftime("%Y-%m-%d")
        
        base_periodo = await self.db.fetch_one(
            "SELECT * FROM periodos_rrhh WHERE ? BETWEEN fecha_inicio AND fecha_fin LIMIT 1",
            (hoy_str,)
        )
        
        if not base_periodo:
            # Fallback al periodo activo global (activo = 1)
            base_periodo = await self.db.fetch_one("SELECT * FROM periodos_rrhh WHERE activo = 1 LIMIT 1")
            if not base_periodo:
                base_periodo = await self.db.fetch_one("SELECT * FROM periodos_rrhh ORDER BY fecha_inicio DESC LIMIT 1")
                if not base_periodo:
                    return None
                    
        base_periodo_dict = dict(base_periodo)
        
        # Si area es "Todas" o vacío, retornamos el periodo base
        if not area or area.lower() in ("todas", "todos", ""):
            return base_periodo_dict
            
        area_upper = area.upper().strip()
        
        # Verificar si está cerrado para esa área
        cierre = await self.db.fetch_one(
            "SELECT id FROM cierres_periodos WHERE fecha_inicio = ? AND fecha_fin = ? AND UPPER(TRIM(area)) = ?",
            (base_periodo_dict["fecha_inicio"], base_periodo_dict["fecha_fin"], area_upper)
        )
        
        if not cierre:
            return base_periodo_dict
            
        # Si está cerrado, buscar el primer periodo posterior que esté abierto y no tenga cierre para esta área
        periodos_posteriores = await self.db.fetch_all(
            "SELECT * FROM periodos_rrhh WHERE fecha_inicio > ? AND estado = 'abierto' ORDER BY fecha_inicio ASC",
            (base_periodo_dict["fecha_fin"],)
        )
        
        for p in periodos_posteriores:
            p_dict = dict(p)
            cierre_p = await self.db.fetch_one(
                "SELECT id FROM cierres_periodos WHERE fecha_inicio = ? AND fecha_fin = ? AND UPPER(TRIM(area)) = ?",
                (p_dict["fecha_inicio"], p_dict["fecha_fin"], area_upper)
            )
            if not cierre_p:
                return p_dict
                
        return base_periodo_dict

    async def get_periodo_rrhh_by_id(self, id: int) -> Optional[Dict[str, Any]]:
        await self._auto_heal_periodos()
        return await self.db.fetch_one("SELECT * FROM periodos_rrhh WHERE id = ?", (id,))

    async def create_periodo_rrhh(self, mes_cierre: str, fecha_inicio: str, fecha_fin: str, activo: int, estado: str,
                                  fill_rate_desde: Optional[str] = None, fill_rate_hasta: Optional[str] = None) -> int:
        ConfiguracionRepository._last_auto_heal_time = 0.0
        if activo == 1:
            await self.db.execute("UPDATE periodos_rrhh SET activo = 0")
        res = await self.db.execute(
            "INSERT INTO periodos_rrhh (mes_cierre, fecha_inicio, fecha_fin, activo, estado, fill_rate_desde, fill_rate_hasta) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (mes_cierre, fecha_inicio, fecha_fin, activo, estado, fill_rate_desde, fill_rate_hasta)
        )
        return res.lastrowid

    async def update_periodo_rrhh(self, id: int, mes_cierre: str, fecha_inicio: str, fecha_fin: str, activo: int, estado: str,
                                  fill_rate_desde: Optional[str] = None, fill_rate_hasta: Optional[str] = None) -> bool:
        ConfiguracionRepository._last_auto_heal_time = 0.0
        if activo == 1:
            await self.db.execute("UPDATE periodos_rrhh SET activo = 0 WHERE id != ?", (id,))
        res = await self.db.execute(
            "UPDATE periodos_rrhh SET mes_cierre = ?, fecha_inicio = ?, fecha_fin = ?, activo = ?, estado = ?, fill_rate_desde = ?, fill_rate_hasta = ? WHERE id = ?",
            (mes_cierre, fecha_inicio, fecha_fin, activo, estado, fill_rate_desde, fill_rate_hasta, id)
        )
        return res.rowcount > 0

    async def delete_periodo_rrhh(self, id: int) -> bool:
        ConfiguracionRepository._last_auto_heal_time = 0.0
        res = await self.db.execute("DELETE FROM periodos_rrhh WHERE id = ?", (id,))
        return res.rowcount > 0

    # ── Estados de asistencia (tabla maestra; se movió del router de Configuración sin cambios) ──

    async def listar_estados(self, solo_activos: bool) -> List[Dict[str, Any]]:
        query = "SELECT * FROM estados_asistencia"
        if solo_activos:
            query += " WHERE activo = 1"
        query += " ORDER BY orden ASC"
        return await self.db.fetch_all(query)

    async def get_estado(self, codigo: str) -> Optional[Dict[str, Any]]:
        return await self.db.fetch_one("SELECT * FROM estados_asistencia WHERE codigo = ?", (codigo,))

    async def get_otros_estados_activos(self, codigo: str) -> List[Dict[str, Any]]:
        """Los demás estados activos (para no repetir sigla y avisar si el color se repite)."""
        return await self.db.fetch_all(
            "SELECT * FROM estados_asistencia WHERE activo = 1 AND codigo <> ?", (codigo,))

    async def actualizar_estado(self, codigo: str, cambios: Dict[str, Any]) -> None:
        """Cambia los campos dados de un estado. Los nombres de campo los filtra el router (lista permitida)."""
        set_clause = ", ".join(f"{k} = ?" for k in cambios)
        values = list(cambios.values()) + [codigo]
        await self.db.execute(f"UPDATE estados_asistencia SET {set_clause} WHERE codigo = ?", values)

    async def contar_estados(self) -> Optional[Dict[str, Any]]:
        return await self.db.fetch_one("SELECT COUNT(*) as cnt FROM estados_asistencia")

    async def sembrar_estados(self, filas: List[tuple]) -> None:
        for row in filas:
            await self.db.execute(
                """INSERT OR IGNORE INTO estados_asistencia
                   (codigo, nombre_display, short_label, descripcion, color_clase, icono_bi, es_sistema, activo, orden)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                row
            )

    async def get_fechas_periodo_vigente(self) -> Optional[Dict[str, Any]]:
        """Inicio y fin del período vigente, tal como están (a diferencia de get_periodo_rrhh_activo, no corre el
        auto-arreglo de períodos antes de leer)."""
        return await self.db.fetch_one("SELECT fecha_inicio, fecha_fin FROM periodos_rrhh WHERE activo = 1 LIMIT 1")

    async def get_otro_periodo_reabierto(self, fecha_inicio: str, fecha_fin: str, hoy: str) -> Optional[Dict[str, Any]]:
        """Otro período abierto que no es el del día de hoy ni el que se quiere reabrir: un período ya reabierto (o uno
        que terminó y todavía no se cierra). Decisión de la persona dueña (18-11-2026): se reabre un período a la vez.
        Un período que todavía no empieza no cuenta: el 26-12-2026, un día entre dos períodos, Enero 2027 impedía
        reabrir Diciembre."""
        return await self.db.fetch_one(
            """
            SELECT mes_cierre, fecha_inicio, fecha_fin FROM periodos_rrhh
            WHERE estado = 'abierto'
              AND NOT (fecha_inicio = ? AND fecha_fin = ?)
              AND NOT (? BETWEEN fecha_inicio AND fecha_fin)
              AND fecha_inicio <= ?
            ORDER BY fecha_inicio LIMIT 1
            """,
            (fecha_inicio, fecha_fin, hoy, hoy)
        )

    async def reabrir_periodo_rrhh(self, fecha_inicio: str, fecha_fin: str) -> None:
        """Al reabrir un cierre: vuelve el período de esas fechas a «abierto» y lo deja como el único vigente.
        Decisión de la persona dueña (18-11-2026): al reabrir, solo queda vigente el período que se reabre. Al volver
        a cerrarlo, el cierre pasa la vigencia al período abierto más antiguo (el mes en curso)."""
        await self.db.execute(
            "UPDATE periodos_rrhh SET estado = 'abierto' WHERE fecha_inicio = ? AND fecha_fin = ?",
            (fecha_inicio, fecha_fin)
        )

        periodo_row = await self.db.fetch_one(
            "SELECT id FROM periodos_rrhh WHERE fecha_inicio = ? AND fecha_fin = ?",
            (fecha_inicio, fecha_fin)
        )
        if periodo_row:
            ConfiguracionRepository._last_auto_heal_time = 0.0
            await self.db.execute("UPDATE periodos_rrhh SET activo = 0 WHERE id != ?", (periodo_row['id'],))
            await self.db.execute("UPDATE periodos_rrhh SET activo = 1 WHERE id = ?", (periodo_row['id'],))

    async def set_periodo_rrhh_activo(self, id: int) -> bool:
        ConfiguracionRepository._last_auto_heal_time = 0.0
        await self.db.execute("UPDATE periodos_rrhh SET activo = 0")
        res = await self.db.execute("UPDATE periodos_rrhh SET activo = 1 WHERE id = ?", (id,))
        return res.rowcount > 0

    async def get_ajustes_clave_valor(self, clave: str) -> List[Dict[str, Any]]:
        """Las filas (clave, valor) de ese ajuste."""
        return await self.db.fetch_all("SELECT clave, valor FROM ajustes WHERE clave = ?", (clave,))
