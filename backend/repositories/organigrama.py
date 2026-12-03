"""Organigrama (02-12-2026): tablas y consultas.

- organigrama_empresas: las empresas que atiende la Gerencia General (hoy Llenado y Plásticos). Se agregan en la base, no
  en el código.
- organigrama_cuadros: cada cuadro es un cargo del sistema en un área; de quién depende (padre_id), a qué empresa atiende
  (empresa_id) o si es compartido entre todas (compartido = 1), la dotación planificada (opcional), el orden entre sus
  hermanos, lo que falta confirmar y la ficha del cargo (misión, funciones, requisitos, seguridad e indicadores).
- organigrama_cambios: cada cambio, con quién lo hizo y cuándo (también va a la auditoría general).
"""
import json
from typing import Any, Dict, List, Optional

from backend.core.database import Database

# Columnas que se pueden cambiar desde la pantalla (el resto no se toca por esta vía)
CAMPOS_EDITABLES = ("titulo", "padre_id", "area_id", "empresa_id", "compartido", "dotacion_planificada", "orden",
                    "dependencia_por_confirmar", "empresa_por_confirmar", "mision", "funciones", "requisitos",
                    "seguridad", "indicadores", "tono", "pos_x", "pos_y")
# Columnas agregadas el 03-12-2026 (lienzo como el ejemplo): dónde dejó la persona el cuadro y el color de su franja
_COLUMNAS_NUEVAS = (("pos_x", "REAL"), ("pos_y", "REAL"), ("tono", "TEXT"))
_LISTAS = ("funciones", "indicadores")


def _a_fila(r: Dict[str, Any]) -> Dict[str, Any]:
    fila = dict(r)
    for campo in _LISTAS:
        try:
            fila[campo] = json.loads(fila.get(campo) or "[]")
        except (TypeError, ValueError):
            fila[campo] = []
    for campo in ("compartido", "dependencia_por_confirmar", "empresa_por_confirmar"):
        fila[campo] = bool(fila.get(campo))
    return fila


class OrganigramaRepository:
    def __init__(self, db: Database):
        self.db = db

    async def init_tables(self) -> List[str]:
        """Crea lo que falte. Devuelve las columnas que se agregaron recién (para completarlas una sola vez)."""
        await self.db.execute("""
            CREATE TABLE IF NOT EXISTS organigrama_empresas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre TEXT NOT NULL UNIQUE,
                orden INTEGER DEFAULT 0,
                activo INTEGER DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)
        await self.db.execute("""
            CREATE TABLE IF NOT EXISTS organigrama_cuadros (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cargo_id INTEGER NOT NULL,
                area_id INTEGER,
                titulo TEXT NOT NULL,
                padre_id INTEGER,
                empresa_id INTEGER,
                compartido INTEGER DEFAULT 0,
                dotacion_planificada INTEGER,
                orden INTEGER DEFAULT 0,
                dependencia_por_confirmar INTEGER DEFAULT 0,
                empresa_por_confirmar INTEGER DEFAULT 0,
                mision TEXT DEFAULT '',
                funciones TEXT DEFAULT '[]',
                requisitos TEXT DEFAULT '',
                seguridad TEXT DEFAULT '',
                indicadores TEXT DEFAULT '[]',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT
            )
        """)
        # Un cargo de un área va una sola vez (lo mismo que revisa «ubicar»; si dos arranques cargaran a la vez, el segundo falla)
        await self.db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS ux_organigrama_cargo_area ON organigrama_cuadros (cargo_id, area_id)")
        await self.db.execute("""
            CREATE TABLE IF NOT EXISTS organigrama_cambios (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cuadro_id INTEGER,
                cuadro_titulo TEXT,
                detalle TEXT NOT NULL,
                usuario_id INTEGER,
                usuario TEXT,
                fecha TEXT NOT NULL
            )
        """)
        agregadas = []
        get_cols = getattr(self.db, "get_column_names", None)
        cols = await get_cols("organigrama_cuadros") if get_cols else []
        for nombre, tipo in _COLUMNAS_NUEVAS:
            if get_cols and nombre not in cols:
                await self.db.execute(f"ALTER TABLE organigrama_cuadros ADD COLUMN {nombre} {tipo}")
                agregadas.append(nombre)
        return agregadas

    # ── Empresas ──
    async def ya_tiene_datos(self) -> bool:
        """True si hay cuadros o si ya hubo una carga inicial (aunque después se hayan quitado todos)."""
        r = await self.db.fetch_one("SELECT COUNT(*) AS n FROM organigrama_cuadros")
        c = await self.db.fetch_one("SELECT COUNT(*) AS n FROM organigrama_cambios WHERE cuadro_id IS NULL AND detalle LIKE 'Carga inicial%'")
        return bool((r and int(r["n"])) or (c and int(c["n"])))

    async def get_empresas(self) -> List[Dict[str, Any]]:
        return await self.db.fetch_all("SELECT id, nombre, orden FROM organigrama_empresas WHERE activo = 1 ORDER BY orden, id")

    async def insertar_empresa(self, nombre: str, orden: int) -> int:
        r = await self.db.execute("INSERT INTO organigrama_empresas (nombre, orden) VALUES (?, ?)", (nombre, orden))
        return r.lastrowid

    # ── Cuadros ──
    async def get_cuadros(self) -> List[Dict[str, Any]]:
        filas = await self.db.fetch_all("""
            SELECT oc.*, c.nombre AS cargo, a.nombre AS area
              FROM organigrama_cuadros oc
              LEFT JOIN cargos c ON c.id = oc.cargo_id
              LEFT JOIN areas a ON a.id = oc.area_id
             ORDER BY oc.orden, oc.id
        """)
        return [_a_fila(f) for f in filas]

    async def get_cuadro(self, cuadro_id: int) -> Optional[Dict[str, Any]]:
        f = await self.db.fetch_one("SELECT * FROM organigrama_cuadros WHERE id = ?", (cuadro_id,))
        return _a_fila(f) if f else None

    async def insertar_cuadro(self, c: Dict[str, Any]) -> int:
        r = await self.db.execute("""
            INSERT INTO organigrama_cuadros (cargo_id, area_id, titulo, padre_id, empresa_id, compartido,
                dotacion_planificada, orden, dependencia_por_confirmar, empresa_por_confirmar, mision, funciones,
                requisitos, seguridad, indicadores, tono, pos_x, pos_y)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (c["cargo_id"], c.get("area_id"), c["titulo"], c.get("padre_id"), c.get("empresa_id"),
              1 if c.get("compartido") else 0, c.get("dotacion_planificada"), int(c.get("orden") or 0),
              1 if c.get("dependencia_por_confirmar") else 0, 1 if c.get("empresa_por_confirmar") else 0,
              c.get("mision") or "", json.dumps(c.get("funciones") or [], ensure_ascii=False), c.get("requisitos") or "",
              c.get("seguridad") or "", json.dumps(c.get("indicadores") or [], ensure_ascii=False),
              c.get("tono"), c.get("pos_x"), c.get("pos_y")))
        return r.lastrowid

    async def poner_tono_si_falta(self, cargo_id: int, area_id: Optional[int], tono: str) -> None:
        await self.db.execute("UPDATE organigrama_cuadros SET tono = ? WHERE cargo_id = ? AND area_id = ? AND tono IS NULL",
                              (tono, cargo_id, area_id))

    async def guardar_posiciones(self, posiciones: Dict[int, Any]) -> None:
        """{id: (x, y)}: dónde quedó cada cuadro en el lienzo (no es un cambio de la ficha: no va al historial)."""
        for cid, (x, y) in posiciones.items():
            await self.db.execute("UPDATE organigrama_cuadros SET pos_x = ?, pos_y = ? WHERE id = ?", (x, y, cid))

    async def actualizar_cuadro(self, cuadro_id: int, campos: Dict[str, Any], ahora: str) -> None:
        sets, params = [], []
        for k, v in campos.items():
            if k not in CAMPOS_EDITABLES:
                raise ValueError(f"Campo no editable: {k}")
            if k in _LISTAS:
                v = json.dumps(v or [], ensure_ascii=False)
            elif isinstance(v, bool):
                v = 1 if v else 0
            sets.append(f"{k} = ?")
            params.append(v)
        if not sets:
            return
        await self.db.execute(f"UPDATE organigrama_cuadros SET {', '.join(sets)}, updated_at = ? WHERE id = ?",
                              tuple(params) + (ahora, cuadro_id))

    async def borrar_cuadro(self, cuadro_id: int) -> None:
        await self.db.execute("DELETE FROM organigrama_cuadros WHERE id = ?", (cuadro_id,))

    # ── Cambios ──
    async def insertar_cambio(self, cuadro_id: Optional[int], titulo: str, detalle: str, usuario_id: Optional[int],
                              usuario: str, fecha: str) -> None:
        await self.db.execute(
            "INSERT INTO organigrama_cambios (cuadro_id, cuadro_titulo, detalle, usuario_id, usuario, fecha) VALUES (?, ?, ?, ?, ?, ?)",
            (cuadro_id, titulo, detalle, usuario_id, usuario, fecha))

    async def get_cambios(self, cuadro_id: int, limite: int) -> List[Dict[str, Any]]:
        return await self.db.fetch_all(
            "SELECT detalle, usuario, fecha FROM organigrama_cambios WHERE cuadro_id = ? ORDER BY id DESC LIMIT ?",
            (cuadro_id, limite))

    # ── Lo que viene del resto del sistema ──
    async def get_cargos_y_areas(self) -> Dict[str, List[Dict[str, Any]]]:
        return {
            "cargos": await self.db.fetch_all("SELECT id, nombre FROM cargos"),
            "alias_cargos": await self.db.fetch_all("SELECT alias, cargo_id FROM cargos_alias"),
            "areas": await self.db.fetch_all("SELECT id, nombre FROM areas"),
            "alias_areas": await self.db.fetch_all("SELECT alias, area_id FROM areas_alias"),
        }

    async def get_personas_activas(self) -> List[Dict[str, Any]]:
        return await self.db.fetch_all("""
            SELECT e.id, TRIM(COALESCE(e.apellido_paterno, '') || ' ' || COALESCE(e.apellido_materno, '') || ' ' || COALESCE(e.nombre, '')) AS nombre,
                   e.cargo_id, c.nombre AS cargo, e.area_id, a.nombre AS area, COALESCE(e.excluido_asistencia, 0) AS art22
              FROM empleados e
              LEFT JOIN cargos c ON c.id = e.cargo_id
              LEFT JOIN areas a ON a.id = e.area_id
             WHERE e.activo = 1
        """)

    async def get_horarios_vigentes(self, fecha: str) -> List[Dict[str, Any]]:
        """Horario de cada persona en la fecha (si tiene más de una asignación vigente, la que empezó último)."""
        return await self.db.fetch_all("""
            SELECT at.empleado_id, at.fecha_inicio, t.nombre, t.tipo_programacion, t.meta_horas_semanales
              FROM asignacion_turnos at
              JOIN turnos t ON t.id = at.turno_id
             WHERE at.fecha_inicio <= ? AND (at.fecha_fin IS NULL OR at.fecha_fin >= ?)
        """, (fecha, fecha))
