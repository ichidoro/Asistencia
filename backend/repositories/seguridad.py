import json
import hashlib
import secrets
from typing import List, Optional, Dict, Any
from datetime import datetime, timedelta, timezone
from loguru import logger
import jwt
import bcrypt

from backend.core.database import Database
from backend.schemas.auth import (
    UsuarioCreate, UsuarioUpdate, UsuarioResponse,
    RolCreate, RolResponse, PermisoResponse
)

from backend.core.config import settings

# ELIMINADO: SECRET_KEY y ALGORITHM hardcoded. Ahora se usan desde settings.


def detalle_cambio_rol(nombre: str, rol_id: int, antes_global: bool, despues_global: bool,
                       permisos_antes: List[str], permisos_despues: List[str]) -> str:
    """Texto de auditoría que dice QUÉ cambió al guardar un rol.

    El registro genérico «Rol modificado: X» no dejó rastro de que el 13-10-2026
    el rol Jefe de Area quedó con alcance global; hubo que fecharlo comparando
    los respaldos diarios. Desde entonces la auditoría escribe el alcance
    anterior y el nuevo y los permisos agregados o quitados.
    """
    if antes_global == despues_global:
        alcance = "global (sin cambio)" if despues_global else "por áreas (sin cambio)"
    else:
        alcance = ("por áreas → GLOBAL" if despues_global else "global → por áreas")
    antes = set(permisos_antes or [])
    despues = set(permisos_despues or [])
    mas = sorted(despues - antes)
    menos = sorted(antes - despues)
    cambios = [f"+{p}" for p in mas] + [f"-{p}" for p in menos]
    if not cambios:
        permisos = f"sin cambios ({len(despues)})"
    elif len(cambios) > 10:
        permisos = f"+{len(mas)} y -{len(menos)} (quedan {len(despues)})"
    else:
        permisos = ", ".join(cambios)
    return f"Rol modificado: {nombre} ({rol_id}) — alcance: {alcance}; permisos: {permisos}"


TOKEN_MINUTOS = 1440  # vida de cada token (24 h); se renueva solo mientras la sesión se usa (ver core.security.get_current_user)


class SeguridadRepository:
    def __init__(self, db: Database):
        self.db = db

    def get_password_hash(self, password: str) -> str:
        # bcrypt solo mira los primeros 72 bytes; se recorta explícito (bcrypt 5 lanza error si se pasa de eso).
        return bcrypt.hashpw(password.encode('utf-8')[:72], bcrypt.gensalt()).decode('ascii')

    def verify_password(self, plain_password: str, hashed_password: str) -> bool:
        try:
            if not hashed_password:
                return False
            if hashed_password.startswith("$2"):
                return bcrypt.checkpw(plain_password.encode('utf-8')[:72], hashed_password.encode('ascii'))
            # Formato antiguo "salt$sha256": se sigue aceptando y el login lo migra a bcrypt (ver password_necesita_migrar).
            salt, stored_hash = hashed_password.split("$")
            hash_obj = hashlib.sha256(f"{salt}{plain_password}".encode('utf-8'))
            return secrets.compare_digest(hash_obj.hexdigest(), stored_hash)
        except Exception as e:
            logger.error(f"Error verificando password: {e}")
            return False

    @staticmethod
    def password_necesita_migrar(hashed_password: str) -> bool:
        return not (hashed_password or "").startswith("$2")

    def create_access_token(self, data: dict, expires_delta: Optional[timedelta] = None):
        to_encode = data.copy()
        if expires_delta:
            expire = datetime.now(timezone.utc) + expires_delta
        else:
            expire = datetime.now(timezone.utc) + timedelta(minutes=TOKEN_MINUTOS)
        to_encode.update({"exp": expire})
        encoded_jwt = jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)
        return encoded_jwt

    async def init_tables(self):
        """Inicializar tablas de seguridad e Inyectar la Semilla (God Mode)"""
        
        # 1. Tabla Permisos
        if not await self.db.table_exists("permisos"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS permisos (
                    id TEXT PRIMARY KEY, -- ej: empleados.ver
                    modulo TEXT NOT NULL, -- ej: Empleados
                    descripcion TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

        # 2. Tabla Roles
        if not await self.db.table_exists("roles"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS roles (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    nombre TEXT NOT NULL UNIQUE,
                    descripcion TEXT,
                    alcance_global INTEGER DEFAULT 0, -- 1=Ve todo, 0=Filtro por área
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

        # 3. Tabla Relacional Rol_Permisos
        if not await self.db.table_exists("rol_permisos"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS rol_permisos (
                    rol_id INTEGER NOT NULL,
                    permiso_id TEXT NOT NULL,
                    PRIMARY KEY (rol_id, permiso_id),
                    FOREIGN KEY (rol_id) REFERENCES roles (id) ON DELETE CASCADE,
                    FOREIGN KEY (permiso_id) REFERENCES permisos (id) ON DELETE CASCADE
                )
            """)

        # 4. Tabla Usuarios
        if not await self.db.table_exists("usuarios"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS usuarios (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    nombre_completo TEXT NOT NULL,
                    email TEXT,
                    activo INTEGER DEFAULT 1,
                    rol_id INTEGER NOT NULL,
                    areas_json TEXT, -- Lista JSON de áreas permitidas si no es alcance global
                    ultimo_acceso TIMESTAMP,
                    is_superuser INTEGER DEFAULT 0, -- BANDERA GOD MODE
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (rol_id) REFERENCES roles (id)
                )
            """)

        # 4b. Permisos extra por cuenta (se suman a los del rol)
        if not await self.db.table_exists("usuario_permisos"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS usuario_permisos (
                    usuario_id INTEGER NOT NULL,
                    permiso_id TEXT NOT NULL,
                    PRIMARY KEY (usuario_id, permiso_id),
                    FOREIGN KEY (usuario_id) REFERENCES usuarios (id) ON DELETE CASCADE,
                    FOREIGN KEY (permiso_id) REFERENCES permisos (id) ON DELETE CASCADE
                )
            """)

        # 5. Tabla Logs Auditoría
        if not await self.db.table_exists("logs_auditoria"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS logs_auditoria (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    usuario_id INTEGER,
                    username TEXT,
                    accion TEXT NOT NULL, -- CREATE, UPDATE, DELETE, LOGIN, EXPORT
                    modulo TEXT NOT NULL,
                    detalle TEXT, -- JSON del cambio
                    ip_address TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

        # 6. Tabla Sync Logs (Auditoría de Sincronización BioAlba)
        if not await self.db.table_exists("sync_logs"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS sync_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    fecha_inicio TEXT NOT NULL,
                    fecha_fin TEXT,
                    tipo_sync TEXT DEFAULT 'COMPLETA',
                    marcaciones_nuevas INTEGER DEFAULT 0,
                    dias_recalculados INTEGER DEFAULT 0,
                    errores INTEGER DEFAULT 0,
                    duracion_segundos REAL DEFAULT 0,
                    detalle_json TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)

        await self._inyectar_semilla_seguridad()

    async def _inyectar_semilla_seguridad(self):
        """
        Siembra permisos base, rol Super Administrador y usuario admin si no existen.

        OPTIMIZACIÓN: usa COUNT(*) primero para evitar ~60 queries individuales
        en cada arranque normal. Solo ejecuta los loops cuando el conteo no coincide
        (nuevo permiso agregado al código o primer arranque).

        Costo arranque normal  → 3-4 SELECT COUNT (más barato imposible)
        Costo primer arranque  → loop completo de inserts (solo ocurre 1 vez)
        """
        try:
            permisos_base = [
                # ── Dashboard (1 permiso) ──
                ('dashboard.ver',                'Dashboard',      'Ver el dashboard analítico de asistencia, métricas de paridad, edades y productividad'),

                # ── Empleados (7 permisos) ──
                ('empleados.ver',                'Empleados',      'Ver la lista general de empleados, cumpleaños y turnos asignados (Lectura)'),
                ('empleados.crear',              'Empleados',      'Crear nuevos empleados (Botón "+ Nuevo Empleado")'),
                ('empleados.editar',             'Empleados',      'Editar ficha personal, renovar/gestionar contratos y registrar bajas (desactivaciones)'),
                ('empleados.eliminar',           'Empleados',      'Eliminar de forma permanente empleados y su historial (Icono papelera roja)'),
                ('empleados.reincorporar',       'Empleados',      'Reincorporar y reactivar empleados inactivos (Asistente con BioAlba)'),
                ('empleados.bonos',              'Empleados',      'Ver matriz informativa de bonos asignados (Lectura)'),
                ('empleados.horarios',           'Empleados',      'Asignación masiva/individual de turnos y corrección de fecha inicial'),

                # ── Marcaciones (7 permisos) ──
                ('marcaciones.ver',              'Marcaciones',    'Ver la grilla de asistencia, calendarios y filtros'),
                ('marcaciones.editar',           'Marcaciones',    'Editar horas de entrada/salida, relleno masivo, tramos, perdonazo'),
                ('marcaciones.justificar',       'Marcaciones',    'Doble-clic en celda de estado -> crear/editar justificación'),
                ('marcaciones.horas_extras',     'Marcaciones',    'Modal de aprobación masiva -> aprobar/rechazar horas extras'),
                ('marcaciones.cierre_periodo',   'Marcaciones',    'Botón "Cerrar Período" -> sellar mes para liquidación'),
                ('marcaciones.bypass_cierre',    'Marcaciones',    'Desbloquear edición de meses ya cerrados (alto riesgo)'),
                ('marcaciones.sincronizar',      'Marcaciones',    'Botón "Sincronizar" en toolbar -> descargar marcaciones y reprocesar'),
                ('marcaciones.intercambio',      'Marcaciones',    'Registrar y revertir intercambios de días (Días Compensatorios)'),
                ('marcaciones.compensar',        'Marcaciones',    'Compensar una inasistencia con una jornada EXTRA o con horas extra, y quitar la compensación'),
                ('marcaciones.eliminar_manual',  'Marcaciones',    'Quitar una marcación manual (nunca las del reloj) desde "Marcaciones del día"; queda registro de quién, cuándo y por qué'),
                ('marcaciones.editar_libreta_validada', 'Marcaciones', 'Editar el día de una libreta Art. 25 bis ya validado (sigue validado); queda registro de quién, cuándo y qué horas cambiaron'),


                # ── Reportes (4 permisos) ──
                ('reportes.ver',                 'Reportes',       'Ver tablas de reporte, gráficos de línea y filtros de período'),
                ('reportes.exportar',            'Reportes',       'Botón "Descargar Excel" -> exportar reporte consolidado'),
                ('reportes.reprocesar',          'Reportes',       'Botón "Reprocesar" -> disparar motor de cálculo desde reportes'),
                ('reportes.sincronizar',         'Reportes',       'Botón "Sincronizar" -> descargar marcaciones desde reportes'),

                # ── Configuración (10 permisos) ──
                ('configuracion.ver',            'Configuración',  'Acceso de solo lectura a todas las pestañas de configuración'),
                ('configuracion.horarios',       'Configuración',  'Pestaña Horarios -> crear, editar y eliminar turnos'),
                ('configuracion.bonos',          'Configuración',  'Pestaña Bonos -> crear, editar y eliminar bonos y pagadores'),
                ('configuracion.justificaciones','Configuración',  'Pestaña Justificaciones -> crear, editar y eliminar tipos'),
                ('configuracion.calendario',     'Configuración',  'Pestaña Calendario -> gestionar feriados'),
                ('configuracion.correo',         'Configuración',  'Pestaña Correo -> configurar SMTP y notificaciones por área'),
                ('configuracion.estados',        'Configuración',  'Pestaña Estados -> editar estados de asistencia'),
                ('configuracion.seguridad',      'Configuración',  'Pestaña Seguridad -> gestionar usuarios, roles y ver auditoría'),
                ('configuracion.wizard',         'Configuración',  'Botón "Empleados" del header -> Wizard de inicialización BioAlba'),
                ('configuracion.sistema',        'Configuración',  'Pestaña Sistema -> diagnóstico de BD y modo de conexión'),
                ('configuracion.flota',          'Configuración',  'Pestaña Flota Aguacol → gestionar vehículos de la flota (CRUD)'),
                ('configuracion.editar',         'Configuración',  'Crear, editar y eliminar áreas, cargos y períodos; catálogo de Portería'),
                ('configuracion.whatsapp',       'Configuración',  'Pestaña WhatsApp → vincular el número, encender avisos, elegir destinatarios y enviar resúmenes'),
                ('configuracion.reglas_marcaciones', 'Configuración', 'Pestaña Reglas de marcaciones → editar cómo se lee cada secuencia de marcas por tipo de horario'),

                # ── 4 Productos (6 permisos granulares) ──
                ('productos_4.asignar',          '4 Productos',    'Ver y asignar 4 Productos a empleados (con RLS de área)'),
                ('productos_4.consolidar',       '4 Productos',    'Ver consolidado global de productos propios (sin RLS)'),
                ('productos_4.entregar',         '4 Productos',    'Ver y registrar entregas de productos propios (sin RLS)'),
                ('productos_4.catalogo',         '4 Productos',    'Ver y gestionar el catálogo de productos propios en Configuración'),
                ('productos_4.calendario',       '4 Productos',    'Programar el calendario de 4 Productos: el ciclo que se evalúa cada mes'),
                ('productos_4.entregas',         '4 Productos',    'Programar los días de entrega de cada área y las reglas de entrega de 4 Productos'),

                # ── Portería (8 permisos: 3 base + 5 pestañas) ──
                ('porteria.ver',                 'Portería',       'Ver el historial de rondas nocturnas y fotos de hallazgos'),
                ('porteria.registrar',           'Portería',       'Registrar pasos por puntos de control y reportar hallazgos (Guardia)'),
                ('porteria.editar',              'Portería',       'Gestionar el catálogo de anomalías/hallazgos y configurar puntos de control'),
                ('porteria.rondas',              'Portería',       'Pestaña Rondas Nocturnas → ver y consultar historial de rondas'),
                ('porteria.llaves',              'Portería',       'Pestaña Entrega de Llaves → gestionar entrega y devolución'),
                ('porteria.art22',               'Portería',       'Pestaña Artículo 22 → registrar ingreso/salida empleados excluidos'),
                ('porteria.proveedores',         'Portería',       'Pestaña Proveedores → registrar ingreso/salida de proveedores'),
                ('porteria.visitas',             'Portería',       'Pestaña Control de Visitas → registrar ingreso/salida de visitantes'),
                ('porteria.flota',               'Portería',       'Pestaña Flota Aguacol → registrar ingreso/salida de camiones y vehículos'),

                # ── Organigrama (2 permisos, 02-12-2026) ──
                ('organigrama.ver',              'Organigrama',    'Ver el organigrama, las fichas de cargo y quiénes ocupan cada cargo (nombres solo de sus áreas)'),
                ('organigrama.editar',           'Organigrama',    'Cambiar de quién depende cada cargo, su empresa, su orden y su ficha; ubicar y quitar cargos'),

                # ── Camiones en planta (1 permiso) ──
                ('camiones_planta.ver',          'Camiones en planta', 'Pantalla Camiones en planta (barra lateral) → horas de salida y llegada de los camiones Tradicional, tiempo en ruta y adentro entre viajes, con los indicadores del GPS'),
            ]

            # --- MIGRACIÓN DE PERMISOS: productos_4 antiguos -> nuevos granulares ---
            perm_p4_ver_exists = await self.db.fetch_one("SELECT 1 FROM permisos WHERE id = 'productos_4.ver'")
            if perm_p4_ver_exists:
                logger.info("🛠️ Ejecutando migración de permisos: productos_4 antiguos -> granulares...")
                # Insertar los nuevos permisos
                await self.db.execute("INSERT OR IGNORE INTO permisos (id, modulo, descripcion) VALUES ('productos_4.asignar', '4 Productos', 'Ver y asignar 4 Productos a empleados (con RLS de área)')")
                await self.db.execute("INSERT OR IGNORE INTO permisos (id, modulo, descripcion) VALUES ('productos_4.consolidar', '4 Productos', 'Ver consolidado global de productos propios (sin RLS)')")
                await self.db.execute("INSERT OR IGNORE INTO permisos (id, modulo, descripcion) VALUES ('productos_4.entregar', '4 Productos', 'Ver y registrar entregas de productos propios (sin RLS)')")
                await self.db.execute("INSERT OR IGNORE INTO permisos (id, modulo, descripcion) VALUES ('productos_4.catalogo', '4 Productos', 'Ver y gestionar el catálogo de productos propios en Configuración')")
                
                # Copiar relaciones de rol_permisos desde productos_4.ver
                await self.db.execute("INSERT OR IGNORE INTO rol_permisos (rol_id, permiso_id) SELECT rol_id, 'productos_4.asignar' FROM rol_permisos WHERE permiso_id = 'productos_4.ver'")
                await self.db.execute("INSERT OR IGNORE INTO rol_permisos (rol_id, permiso_id) SELECT rol_id, 'productos_4.consolidar' FROM rol_permisos WHERE permiso_id = 'productos_4.ver'")
                await self.db.execute("INSERT OR IGNORE INTO rol_permisos (rol_id, permiso_id) SELECT rol_id, 'productos_4.entregar' FROM rol_permisos WHERE permiso_id = 'productos_4.ver'")
                
                # Copiar relaciones de rol_permisos desde productos_4.editar
                await self.db.execute("INSERT OR IGNORE INTO rol_permisos (rol_id, permiso_id) SELECT rol_id, 'productos_4.asignar' FROM rol_permisos WHERE permiso_id = 'productos_4.editar'")
                await self.db.execute("INSERT OR IGNORE INTO rol_permisos (rol_id, permiso_id) SELECT rol_id, 'productos_4.consolidar' FROM rol_permisos WHERE permiso_id = 'productos_4.editar'")
                await self.db.execute("INSERT OR IGNORE INTO rol_permisos (rol_id, permiso_id) SELECT rol_id, 'productos_4.entregar' FROM rol_permisos WHERE permiso_id = 'productos_4.editar'")
                await self.db.execute("INSERT OR IGNORE INTO rol_permisos (rol_id, permiso_id) SELECT rol_id, 'productos_4.catalogo' FROM rol_permisos WHERE permiso_id = 'productos_4.editar'")
                
                # Limpiar permisos antiguos (las asociaciones en rol_permisos se borrarán por la restricción CASCADE en SQLite)
                await self.db.execute("DELETE FROM permisos WHERE id IN ('productos_4.ver', 'productos_4.editar')")
                logger.success("✅ Migración de permisos granulares completada.")

            total_esperado = len(permisos_base)

            # ── 1. PERMISOS: 1 COUNT en vez de 29 SELECT individuales ────────────
            cnt_permisos = await self.db.fetch_one("SELECT COUNT(*) as c FROM permisos")
            cnt_permisos_bd = cnt_permisos['c'] if cnt_permisos else 0

            ids_en_bd = {r['id'] for r in (await self.db.fetch_all("SELECT id FROM permisos") or [])}
            if any(p[0] not in ids_en_bd for p in permisos_base):
                # Faltan permisos → primer arranque o nuevo permiso agregado al código
                nuevos_permisos = 0
                for perm_id, modulo, descripcion in permisos_base:
                    exists = await self.db.fetch_one("SELECT id FROM permisos WHERE id = ?", (perm_id,))
                    if not exists:
                        await self.db.execute(
                            "INSERT INTO permisos (id, modulo, descripcion) VALUES (?, ?, ?)",
                            (perm_id, modulo, descripcion)
                        )
                        nuevos_permisos += 1
                        if perm_id == 'camiones_planta.ver':
                            # Primera vez: quienes ya veían la flota (Portería › Flota o Configuración › Flota) siguen viendo estos datos; desde Seguridad se quita o da a cada rol
                            await self.db.execute("INSERT OR IGNORE INTO rol_permisos (rol_id, permiso_id) SELECT rol_id, 'camiones_planta.ver' FROM rol_permisos WHERE permiso_id IN ('porteria.flota', 'configuracion.flota')")
                logger.info(f"✨ {nuevos_permisos} nuevo(s) permiso(s) base inyectado(s)")
            else:
                logger.debug(f"☑️  [Seguridad] Permisos OK ({cnt_permisos_bd}/{total_esperado}) — sin cambios")

            # 2. Sembrar el Rol base si la tabla está vacía
            count_r = await self.db.fetch_one("SELECT COUNT(*) as c FROM roles")
            if count_r and count_r['c'] == 0:
                await self.db.execute(
                    "INSERT INTO roles (id, nombre, descripcion, alcance_global) VALUES (?, ?, ?, ?)",
                    (1, 'Super Administrador', 'Control total del sistema. Ve y hace todo sin restricciones. Único acceso a la consola de seguridad para crear usuarios y modificar roles.', 1)
                )
                logger.info("✨ Rol 'Super Administrador' inyectado")

            # ── 3. ROL_PERMISOS: 1 COUNT en vez de 29 SELECT individuales ────────
            rol1_exists = await self.db.fetch_one("SELECT 1 FROM roles WHERE id = 1")
            if rol1_exists:
                cnt_rp = await self.db.fetch_one(
                    "SELECT COUNT(*) as c FROM rol_permisos WHERE rol_id = 1"
                )
                cnt_rp_bd = cnt_rp['c'] if cnt_rp else 0

                ids_rol1 = {r['permiso_id'] for r in (await self.db.fetch_all("SELECT permiso_id FROM rol_permisos WHERE rol_id = 1") or [])}
                if any(p[0] not in ids_rol1 for p in permisos_base):
                    # Faltan asignaciones → primer arranque o permiso nuevo
                    rol1_perms_agregados = 0
                    for perm_id, _, _ in permisos_base:
                        exists_rp = await self.db.fetch_one(
                            "SELECT 1 FROM rol_permisos WHERE rol_id = 1 AND permiso_id = ?",
                            (perm_id,)
                        )
                        if not exists_rp:
                            await self.db.execute(
                                "INSERT INTO rol_permisos (rol_id, permiso_id) VALUES (1, ?)",
                                (perm_id,)
                            )
                            rol1_perms_agregados += 1
                    logger.info(f"✨ {rol1_perms_agregados} permiso(s) asignado(s) al Rol 1 (Super Administrador)")
                else:
                    logger.debug(f"☑️  [Seguridad] Rol 1 permisos OK ({cnt_rp_bd}/{total_esperado}) — sin cambios")

            # ── 4. USUARIO ADMIN: 1 SELECT (ya era eficiente) ────────────────
            user_exists = await self.db.fetch_one("SELECT COUNT(*) as c FROM usuarios WHERE id = 9")
            if user_exists and user_exists['c'] == 0:
                hashed_pw = self.get_password_hash("aguacol2026")
                await self.db.execute("""
                    INSERT INTO usuarios (id, username, password_hash, nombre_completo, email, activo, rol_id, is_superuser, areas_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (9, "admin", hashed_pw, "Súper Admin Creador", "admin@aguacol.cl", 1, 1, 1, "[]"))
                logger.warning("🚨 GOD MODE Activado: Usuario 'admin' (ID: 9) creado exitosamente con privilegios máximos.")
        
        except Exception as e:
            logger.error(f"Error inyectando semilla de seguridad: {e}")

    # --- Operaciones CRUD Básicas (Base para Routers) ---
    async def get_user_by_username(self, username: str) -> Optional[Dict]:
        query = """
            SELECT u.*, r.nombre as rol_nombre, r.alcance_global 
            FROM usuarios u 
            JOIN roles r ON u.rol_id = r.id 
            WHERE u.username = ?
        """
        return await self.db.fetch_one(query, (username,))

    async def get_user_by_id(self, user_id: int) -> Optional[Dict]:
        """Obtiene un usuario por su ID primario"""
        return await self.db.fetch_one("SELECT * FROM usuarios WHERE id = ?", (user_id,))

    async def get_rol_by_id(self, rol_id: int) -> Optional[Dict]:
        """Obtiene detalles de un Rol por su ID"""
        return await self.db.fetch_one("SELECT * FROM roles WHERE id = ?", (rol_id,))

    async def actualizar_password_hash(self, user_id: int, password_hash: str) -> None:
        """Guarda la contraseña ya cifrada (al ingresar se re-guarda con bcrypt si venía en el formato antiguo)."""
        await self.db.execute("UPDATE usuarios SET password_hash = ? WHERE id = ?", (password_hash, user_id))

    async def registrar_ultimo_acceso(self, user_id: int) -> None:
        """Anota la hora del último ingreso del usuario."""
        await self.db.execute("UPDATE usuarios SET ultimo_acceso = CURRENT_TIMESTAMP WHERE id = ?", (user_id,))

    async def log_auditoria(self, usuario_id: int, username: str, accion: str, modulo: str, detalle: str = None, ip: str = None):
        """Guarda un registro inmutable en auditoría"""
        query = """
            INSERT INTO logs_auditoria (usuario_id, username, accion, modulo, detalle, ip_address)
            VALUES (?, ?, ?, ?, ?, ?)
        """
        await self.db.execute(query, (usuario_id, username, accion, modulo, detalle, ip))

    async def get_permissions_for_role(self, rol_id: int) -> List[str]:
        query = "SELECT permiso_id FROM rol_permisos WHERE rol_id = ?"
        rows = await self.db.fetch_all(query, (rol_id,))
        return [r['permiso_id'] for r in rows]

    async def get_permisos_extra(self, user_id: int) -> List[str]:
        rows = await self.db.fetch_all("SELECT permiso_id FROM usuario_permisos WHERE usuario_id = ?", (user_id,))
        return [r['permiso_id'] for r in rows]

    async def get_permissions_for_user(self, user_id: int, rol_id: int) -> List[str]:
        """Permisos del rol + los extra asignados a la cuenta."""
        base = await self.get_permissions_for_role(rol_id)
        extra = await self.get_permisos_extra(user_id)
        return sorted(set(base) | set(extra))

    async def get_permisos_extra_todos(self) -> Dict[int, List[str]]:
        rows = await self.db.fetch_all("SELECT usuario_id, permiso_id FROM usuario_permisos")
        out: Dict[int, List[str]] = {}
        for r in rows:
            out.setdefault(r['usuario_id'], []).append(r['permiso_id'])
        return out

    async def set_permisos_extra(self, user_id: int, permisos: List[str]):
        ops = [("DELETE FROM usuario_permisos WHERE usuario_id = ?", (user_id,))]
        for p in sorted(set(permisos or [])):
            ops.append(("INSERT INTO usuario_permisos (usuario_id, permiso_id) VALUES (?, ?)", (user_id, p)))
        await self.db.execute_batch(ops)

    # --- Gestión Avanzada (Dashboard y Consola) ---
    async def get_all_roles(self) -> List[Dict]:
        query = "SELECT * FROM roles ORDER BY id ASC"
        return await self.db.fetch_all(query)

    async def get_all_permisos(self) -> List[Dict]:
        query = "SELECT * FROM permisos ORDER BY modulo, id"
        return await self.db.fetch_all(query)

    async def create_rol(self, nombre: str, descripcion: str, alcance_global: int, permisos: List[str]) -> int:
        query_rol = "INSERT INTO roles (nombre, descripcion, alcance_global) VALUES (?, ?, ?)"
        cursor = await self.db.execute(query_rol, (nombre, descripcion, alcance_global))
        rol_id = cursor.lastrowid
        
        if permisos:
            permisos_data = [(rol_id, p) for p in permisos]
            await self.db.executemany("INSERT INTO rol_permisos (rol_id, permiso_id) VALUES (?, ?)", permisos_data)
            
        return rol_id

    async def update_rol(self, rol_id: int, nombre: str, descripcion: str, alcance_global: int, permisos: List[str]):
        try:
            # 1. Actualizar datos del rol
            query_rol = "UPDATE roles SET nombre = ?, descripcion = ?, alcance_global = ? WHERE id = ?"
            await self.db.execute(query_rol, (nombre, descripcion, alcance_global, rol_id))
            
            # 2. Recrear permisos atómicamente (DELETE + INSERTs en un solo batch)
            batch_ops = [
                ("DELETE FROM rol_permisos WHERE rol_id = ?", (rol_id,))
            ]
            for p in (permisos or []):
                batch_ops.append((
                    "INSERT INTO rol_permisos (rol_id, permiso_id) VALUES (?, ?)",
                    (rol_id, p)
                ))
            await self.db.execute_batch(batch_ops)
        except Exception as e:
            logger.error(f"Error actualizando rol {rol_id} ('{nombre}'): {e}")
            raise

    async def get_all_usuarios(self) -> List[Dict]:
        query = """
            SELECT u.id, u.username, u.nombre_completo, u.email, u.activo,
                   u.rol_id, r.nombre as rol_nombre, r.alcance_global, 
                   u.areas_json, u.ultimo_acceso, u.is_superuser
            FROM usuarios u
            JOIN roles r ON u.rol_id = r.id
            ORDER BY u.id DESC
        """
        return await self.db.fetch_all(query)

    async def create_user(self, user: UsuarioCreate) -> int:
        hashed_pw = self.get_password_hash(user.password)
        areas_str = json.dumps(user.areas) if user.areas else "[]"
        
        query = """
            INSERT INTO usuarios (username, password_hash, nombre_completo, email, activo, rol_id, areas_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """
        cursor = await self.db.execute(
            query, 
            (user.username, hashed_pw, user.nombre_completo, user.email, 
             int(user.activo), user.rol_id, areas_str)
        )
        return cursor.lastrowid

    async def update_user(self, user_id: int, user: UsuarioUpdate):
        updates = []
        params = []
        
        if user.nombre_completo is not None:
            updates.append("nombre_completo = ?")
            params.append(user.nombre_completo)
        if user.email is not None:
            updates.append("email = ?")
            params.append(user.email)
        if user.activo is not None:
            updates.append("activo = ?")
            params.append(int(user.activo))
        if user.rol_id is not None:
            updates.append("rol_id = ?")
            params.append(user.rol_id)
        if user.password:
            updates.append("password_hash = ?")
            params.append(self.get_password_hash(user.password))
        if user.areas is not None:
            updates.append("areas_json = ?")
            params.append(json.dumps(user.areas))
            
        if not updates:
            return
            
        query = f"UPDATE usuarios SET {', '.join(updates)} WHERE id = ?"
        params.append(user_id)
        
        await self.db.execute(query, tuple(params))

    async def get_sync_logs(self, limit: int) -> List[Dict]:
        """Las últimas sincronizaciones con BioAlba (la tabla sync_logs se crea en init_tables de este archivo)."""
        return await self.db.fetch_all("SELECT * FROM sync_logs ORDER BY id DESC LIMIT ?", (limit,))

    async def get_auditoria(self, limit: int = 100, skip: int = 0) -> List[Dict]:
        query = """
            SELECT * FROM logs_auditoria 
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
        """
        return await self.db.fetch_all(query, (limit, skip))

    async def count_auditoria(self) -> int:
        row = await self.db.fetch_one("SELECT COUNT(*) as c FROM logs_auditoria")
        return row['c'] if row else 0

    async def check_role_in_use(self, rol_id: int) -> bool:
        """Verifica si algún usuario tiene asignado este rol"""
        row = await self.db.fetch_one("SELECT COUNT(*) as c FROM usuarios WHERE rol_id = ?", (rol_id,))
        return row and row['c'] > 0

    async def delete_rol(self, rol_id: int):
        """Elimina un rol y sus asociaciones de permisos de forma definitiva"""
        await self.db.execute("DELETE FROM rol_permisos WHERE rol_id = ?", (rol_id,))
        await self.db.execute("DELETE FROM roles WHERE id = ?", (rol_id,))
