"""Cómo estaba un cierre antes de reabrirlo (decisión de la persona dueña, 26-12-2026).

Al reabrir se borra el cierre, y las cifras que ya se enviaron a Recursos Humanos se pierden en cuanto se corrige algo.
Por eso, antes de borrarlo, se guarda lo que se iba a cargar de cada persona. Al cerrar de nuevo, el informe sale como
«Corregido» y muestra quién cambió, con el antes y el ahora.
"""
import json
from typing import Any, Dict, Optional

from loguru import logger

from backend.core.database import Database


class CierresReabiertosRepository:
    def __init__(self, db: Database):
        self.db = db

    async def init_tables(self) -> None:
        if not await self.db.table_exists("cierres_reabiertos"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS cierres_reabiertos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    cierre_id INTEGER NOT NULL,
                    area TEXT NOT NULL,
                    fecha_inicio TEXT NOT NULL,
                    fecha_fin TEXT NOT NULL,
                    cerrado_por TEXT,
                    cerrado_en TEXT,
                    reabierto_por TEXT,
                    reabierto_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    personas TEXT NOT NULL,
                    cierre_nuevo_id INTEGER
                )
            """)
            logger.info("✨ Tabla 'cierres_reabiertos' creada")

    @staticmethod
    def _leer(row) -> Optional[Dict[str, Any]]:
        if not row:
            return None
        d = dict(row)
        d['personas'] = json.loads(d.get('personas') or '{}')
        return d

    async def guardar(self, cierre: Dict[str, Any], cerrado_por: str, reabierto_por: str, personas: Dict[str, Any]) -> None:
        """La foto del cierre que se va a reabrir. Si un intento anterior quedó a medias, la reemplaza."""
        await self.db.execute("DELETE FROM cierres_reabiertos WHERE cierre_id = ? AND cierre_nuevo_id IS NULL", (int(cierre['id']),))
        await self.db.execute(
            "INSERT INTO cierres_reabiertos (cierre_id, area, fecha_inicio, fecha_fin, cerrado_por, cerrado_en, reabierto_por, personas) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (int(cierre['id']), cierre['area'], str(cierre['fecha_inicio'])[:10], str(cierre['fecha_fin'])[:10], cerrado_por,
             str(cierre.get('created_at') or ''), reabierto_por, json.dumps(personas, ensure_ascii=False)))

    async def pendiente(self, area: str, fecha_inicio: str) -> Optional[Dict[str, Any]]:
        """La reapertura del área en ese período que todavía no se vuelve a cerrar. Se busca por la fecha de inicio: el fin
        del período se puede cambiar mientras está abierto."""
        return self._leer(await self.db.fetch_one(
            "SELECT * FROM cierres_reabiertos WHERE area = ? AND fecha_inicio = ? AND cierre_nuevo_id IS NULL ORDER BY id DESC LIMIT 1",
            (area, fecha_inicio)))

    async def enlazar(self, reabierto_id: int, cierre_nuevo_id: int) -> None:
        """El cierre nuevo reemplaza a ese: así, al descargar el informe después, también sale como corregido."""
        await self.db.execute("UPDATE cierres_reabiertos SET cierre_nuevo_id = ? WHERE id = ?", (int(cierre_nuevo_id), int(reabierto_id)))

    async def reemplazado_por(self, cierre_id: int) -> Optional[Dict[str, Any]]:
        """El cierre anterior que ese cierre corrige, o None si fue el primero."""
        return self._leer(await self.db.fetch_one(
            "SELECT * FROM cierres_reabiertos WHERE cierre_nuevo_id = ? ORDER BY id DESC LIMIT 1", (int(cierre_id),)))
