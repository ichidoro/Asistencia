"""Acceso a datos del ingreso de proveedores de Portería: una fila por movimiento (E = llegada, S = salida); las dos de una misma visita comparten `grupo`."""
from typing import Any, Dict, List, Optional

from backend.core.database import Database

_COLUMNAS = """id, grupo, tipo_marca, proveedor_id, nombre, rut, chofer_nombre, chofer_rut, patente, documento, motivo,
               observaciones, fecha, hora, registrado_por_nombre"""


class PorteriaProveedoresRepository:
    def __init__(self, db: Database):
        self.db = db

    async def init_tables(self) -> None:
        await self.db.execute("""
            CREATE TABLE IF NOT EXISTS porteria_proveedores (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                grupo TEXT NOT NULL,
                tipo_marca TEXT NOT NULL DEFAULT 'E',
                proveedor_id TEXT DEFAULT '',
                nombre TEXT NOT NULL,
                rut TEXT DEFAULT '',
                chofer_nombre TEXT DEFAULT '',
                chofer_rut TEXT DEFAULT '',
                patente TEXT DEFAULT '',
                documento TEXT DEFAULT '',
                motivo TEXT DEFAULT '',
                observaciones TEXT DEFAULT '',
                fecha TEXT NOT NULL,
                hora TEXT NOT NULL,
                registrado_por_id INTEGER,
                registrado_por_nombre TEXT DEFAULT '',
                created_at TEXT DEFAULT (datetime('now'))
            )
        """)
        await self.db.execute("CREATE INDEX IF NOT EXISTS idx_porteria_prov_fecha ON porteria_proveedores(fecha)")
        await self.db.execute("CREATE INDEX IF NOT EXISTS idx_porteria_prov_grupo ON porteria_proveedores(grupo)")

    async def registrar(self, valores: tuple) -> Optional[int]:
        """Guarda un movimiento y devuelve su id. Orden: grupo, tipo_marca, proveedor_id, nombre, rut, chofer_nombre, chofer_rut,
        patente, documento, motivo, observaciones, fecha, hora, registrado_por_id, registrado_por_nombre."""
        cur = await self.db.execute(
            """INSERT INTO porteria_proveedores
               (grupo, tipo_marca, proveedor_id, nombre, rut, chofer_nombre, chofer_rut, patente, documento, motivo,
                observaciones, fecha, hora, registrado_por_id, registrado_por_nombre)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            valores)
        return getattr(cur, "lastrowid", None)

    async def get_llegada(self, grupo: str) -> Optional[Dict[str, Any]]:
        return await self.db.fetch_one(
            "SELECT * FROM porteria_proveedores WHERE grupo = ? AND tipo_marca = 'E' ORDER BY id LIMIT 1", (grupo,))

    async def tiene_salida(self, grupo: str) -> bool:
        return await self.db.fetch_one(
            "SELECT id FROM porteria_proveedores WHERE grupo = ? AND tipo_marca = 'S' LIMIT 1", (grupo,)) is not None

    async def movimientos(self, desde: str, hasta: str) -> List[Dict[str, Any]]:
        """Todos los movimientos entre dos fechas, del más antiguo al más nuevo."""
        return await self.db.fetch_all(
            f"SELECT {_COLUMNAS} FROM porteria_proveedores WHERE fecha BETWEEN ? AND ? ORDER BY fecha, hora, id", (desde, hasta))

    async def movimientos_de_grupos(self, grupos: List[str]) -> List[Dict[str, Any]]:
        if not grupos:
            return []
        marcas = ",".join("?" for _ in grupos)
        return await self.db.fetch_all(
            f"SELECT {_COLUMNAS} FROM porteria_proveedores WHERE grupo IN ({marcas}) ORDER BY fecha, hora, id", tuple(grupos))

    async def abiertas_antes_de(self, fecha: str, desde: str) -> List[str]:
        """Grupos con llegada entre `desde` y antes de `fecha` y sin salida: vehículos que siguen en planta de un día anterior."""
        filas = await self.db.fetch_all(
            """SELECT e.grupo FROM porteria_proveedores e
               WHERE e.tipo_marca = 'E' AND e.fecha >= ? AND e.fecha < ?
                 AND NOT EXISTS (SELECT 1 FROM porteria_proveedores s WHERE s.grupo = e.grupo AND s.tipo_marca = 'S')
               ORDER BY e.fecha, e.hora""",
            (desde, fecha))
        return [f["grupo"] for f in filas]
