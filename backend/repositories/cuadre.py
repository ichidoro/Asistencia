"""Decisiones del cuadre de un tramo: política por persona y tramo, excepciones por día y tolerancia.

La política es la instrucción permanente que el dueño da para una persona en un tramo («llevar todo a cero» o
«pagar horas extra: tantas»). No guarda montos por día: cada vez que cambian los hechos (marcas nuevas, un
perdonazo, un umbral) la aplicación vuelve a repartir las horas extra del tramo con la misma instrucción.
"""
import json
from typing import Any, Dict, List, Optional

from loguru import logger

from backend.core.database import Database

CLAVE_TOLERANCIA = "cuadre_tolerancia_minutos"
DESCRIPCION_TOLERANCIA = ("Cuadre: minutos de deuda de un día que se dejan pasar sin cobrar (segundos de redondeo). "
                          "0 = se cobra todo.")
POLITICAS = ("CERO", "PAGAR")
# Diferencia mínima para volver a preguntar por una decisión ya tomada (menos de un minuto es redondeo)
MINUTOS_PARA_CONFIRMAR = 1.0


class CuadreRepository:
    def __init__(self, db: Database):
        self.db = db

    async def init_tables(self):
        if not await self.db.table_exists("cuadre_politicas"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS cuadre_politicas (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    empleado_id INTEGER NOT NULL,
                    fecha_inicio TEXT NOT NULL,
                    fecha_fin TEXT NOT NULL,
                    politica TEXT NOT NULL,
                    minutos_a_pagar REAL,
                    minutos_perdonados REAL DEFAULT 0,
                    minutos_no_pagados REAL,
                    decidido_por TEXT,
                    decidido_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    motivo TEXT,
                    activa INTEGER DEFAULT 1,
                    UNIQUE (empleado_id, fecha_inicio, fecha_fin)
                )
            """)
        await self._asegurar_no_pagados()
        # Perdonazos que puso la guía del cuadre (regla del dueño, 26-10-2026): solo atrasos y salidas adelantadas.
        # Cada fila recuerda su origen y los minutos aprobados, para no borrar nunca un perdonazo del interruptor y para
        # no perdonar nunca más de lo aprobado aunque después cambien las marcas.
        if not await self.db.table_exists("cuadre_perdonazos"):
            await self.db.execute("""
                CREATE TABLE IF NOT EXISTS cuadre_perdonazos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    empleado_id INTEGER NOT NULL,
                    fecha TEXT NOT NULL,
                    fecha_inicio TEXT NOT NULL,
                    fecha_fin TEXT NOT NULL,
                    tipo INTEGER NOT NULL DEFAULT 0,
                    minutos_atraso REAL DEFAULT 0,
                    minutos_salida REAL DEFAULT 0,
                    minutos_marca REAL DEFAULT 0,
                    minutos_cuadre REAL DEFAULT 0,
                    estado_antes TEXT,
                    creado_por TEXT,
                    creado_en TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    activa INTEGER DEFAULT 1,
                    revocado_por TEXT,
                    revocado_en TIMESTAMP
                )
            """)
        # Una decisión tomada día por día a mano (excepción) no la pisa la política del tramo.
        try:
            columnas = set(await self.db.get_column_names("horas_extras"))
            if 'excepcion' not in columnas:
                await self.db.execute("ALTER TABLE horas_extras ADD COLUMN excepcion INTEGER DEFAULT 0")
            # Las horas extra que tenía el día cuando se decidió a mano: si después suma más, el cierre pide confirmarlo (26-12-2026)
            if 'bruto_decidido' not in columnas:
                await self.db.execute("ALTER TABLE horas_extras ADD COLUMN bruto_decidido REAL")
        except Exception as e:
            logger.warning(f"Columna excepcion en horas_extras: {e}")
        try:
            await self.db.execute(
                "INSERT OR IGNORE INTO ajustes (clave, valor, descripcion) VALUES (?, ?, ?)",
                (CLAVE_TOLERANCIA, '0', DESCRIPCION_TOLERANCIA))
        except Exception as e:
            logger.warning(f"Ajuste {CLAVE_TOLERANCIA}: {e}")

    async def _asegurar_no_pagados(self) -> None:
        """Lo que quedaba sin pagar al decidir (26-12-2026). Las decisiones anteriores a la columna lo toman de su registro
        de auditoría (DECIDIR_CUADRE), que siempre lo anotó."""
        if 'minutos_no_pagados' not in set(await self.db.get_column_names("cuadre_politicas")):
            await self.db.execute("ALTER TABLE cuadre_politicas ADD COLUMN minutos_no_pagados REAL")
        faltan = await self.db.fetch_all(
            "SELECT id, empleado_id, fecha_inicio, fecha_fin FROM cuadre_politicas WHERE activa = 1 AND minutos_no_pagados IS NULL")
        if not faltan or not await self.db.table_exists("logs_auditoria"):
            return
        anotado: Dict[tuple, float] = {}
        for r in await self.db.fetch_all("SELECT detalle FROM logs_auditoria WHERE accion = 'DECIDIR_CUADRE' ORDER BY id"):
            try:
                d = json.loads(r['detalle'] or '{}')
                anotado[(int(d['empleado_id']), d['tramo'][0], d['tramo'][1])] = float(d['no_pagadas'])   # manda la última
            except (KeyError, IndexError, TypeError, ValueError):
                continue
        n = 0
        for f in faltan:
            v = anotado.get((int(f['empleado_id']), str(f['fecha_inicio'])[:10], str(f['fecha_fin'])[:10]))
            if v is not None:
                await self.db.execute("UPDATE cuadre_politicas SET minutos_no_pagados = ? WHERE id = ?", (v, int(f['id'])))
                n += 1
        logger.info(f"[Cuadre] Lo que quedaba sin pagar al decidir: {n} de {len(faltan)} decisiones completadas desde la auditoría")

    async def tolerancia_minutos(self) -> float:
        row = await self.db.fetch_one("SELECT valor FROM ajustes WHERE clave = ?", (CLAVE_TOLERANCIA,))
        try:
            return max(0.0, float(row['valor'])) if row else 0.0
        except (TypeError, ValueError):
            return 0.0

    async def guardar_tolerancia(self, minutos: float) -> None:
        await self.db.execute(
            "INSERT INTO ajustes (clave, valor, descripcion) VALUES (?, ?, ?) ON CONFLICT(clave) DO UPDATE SET valor = excluded.valor",
            (CLAVE_TOLERANCIA, str(float(minutos)), DESCRIPCION_TOLERANCIA))

    async def get_politica(self, empleado_id: int, fecha_inicio: str, fecha_fin: str) -> Optional[Dict[str, Any]]:
        row = await self.db.fetch_one(
            "SELECT * FROM cuadre_politicas WHERE empleado_id = ? AND fecha_inicio = ? AND fecha_fin = ? AND activa = 1",
            (empleado_id, fecha_inicio, fecha_fin))
        return dict(row) if row else None

    async def politicas_que_cubren(self, empleado_ids: List[int], fecha: str) -> List[Dict[str, Any]]:
        if not empleado_ids:
            return []
        ph = ",".join("?" * len(empleado_ids))
        rows = await self.db.fetch_all(
            f"SELECT * FROM cuadre_politicas WHERE activa = 1 AND fecha_inicio <= ? AND fecha_fin >= ? AND empleado_id IN ({ph})",
            tuple([fecha, fecha] + list(empleado_ids)))
        return [dict(r) for r in rows]

    async def politicas_en_rango(self, empleado_id: int, desde: str, hasta: str) -> List[Dict[str, Any]]:
        rows = await self.db.fetch_all(
            "SELECT * FROM cuadre_politicas WHERE activa = 1 AND empleado_id = ? AND fecha_inicio <= ? AND fecha_fin >= ?",
            (empleado_id, hasta, desde))
        return [dict(r) for r in rows]

    async def politicas_del_tramo(self, fecha_inicio: str, fecha_fin: str) -> List[Dict[str, Any]]:
        rows = await self.db.fetch_all(
            "SELECT * FROM cuadre_politicas WHERE activa = 1 AND fecha_inicio = ? AND fecha_fin = ?", (fecha_inicio, fecha_fin))
        return [dict(r) for r in rows]

    async def guardar_politica(self, empleado_id: int, fecha_inicio: str, fecha_fin: str, politica: str,
                               minutos_a_pagar: Optional[float], minutos_perdonados: float, decidido_por: str, motivo: Optional[str],
                               minutos_no_pagados: Optional[float] = None) -> None:
        """minutos_no_pagados: las horas extra que quedan sin pagar con esta decisión. Solo se escribe al decidir (nunca al
        volver a repartir): es con lo que el cierre compara para saber si después aparecieron más."""
        if politica not in POLITICAS:
            raise ValueError(f"Política desconocida: {politica}")
        await self.db.execute("""
            INSERT INTO cuadre_politicas (empleado_id, fecha_inicio, fecha_fin, politica, minutos_a_pagar, minutos_perdonados, minutos_no_pagados, decidido_por, decidido_en, motivo, activa)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, ?, 1)
            ON CONFLICT(empleado_id, fecha_inicio, fecha_fin) DO UPDATE SET
                politica = excluded.politica, minutos_a_pagar = excluded.minutos_a_pagar, minutos_perdonados = excluded.minutos_perdonados,
                minutos_no_pagados = excluded.minutos_no_pagados, decidido_por = excluded.decidido_por, decidido_en = CURRENT_TIMESTAMP, motivo = excluded.motivo, activa = 1
        """, (empleado_id, fecha_inicio, fecha_fin, politica, minutos_a_pagar, float(minutos_perdonados or 0.0),
              None if minutos_no_pagados is None else float(minutos_no_pagados), decidido_por, motivo))

    async def decisiones_por_confirmar(self, fecha_inicio: str, fecha_fin: str, area: Optional[str] = None,
                                       empleado_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """Personas con el cuadre del tramo ya decidido a las que hoy les quedan más horas extra sin pagar que cuando se
        decidió: [{empleado_id, nombre_completo, politica, minutos_a_pagar, decidido_por, decidido_en, al_decidir, hoy}].
        Se comparan los minutos y no las fechas: también crecen si después se corrige un día anterior o se perdona un
        atraso que esas horas estaban cubriendo. Las filas son las mismas que reparte el cuadre (sin las decididas a mano
        ni las de orígenes fijos); las que siguen por decidir ya frenan el cierre por su cuenta."""
        filtro, params = "", [fecha_inicio, fecha_fin]
        if empleado_id is not None:
            filtro += " AND p.empleado_id = ?"
            params.append(int(empleado_id))
        if area and area != 'Todas':
            # El área de cada día, según historial_areas (igual que las demás revisiones del cierre)
            filtro += """ AND EXISTS (
                SELECT 1 FROM horas_extras hx
                JOIN historial_areas ha ON ha.empleado_id = hx.empleado_id AND ha.validado = 1 AND hx.fecha >= ha.fecha_desde
                    AND (ha.fecha_hasta IS NULL OR ha.fecha_hasta = '' OR hx.fecha <= ha.fecha_hasta)
                JOIN areas ar ON ar.id = ha.area_id
                WHERE hx.empleado_id = p.empleado_id AND hx.fecha BETWEEN p.fecha_inicio AND p.fecha_fin AND ar.nombre = ?)"""
            params.append(area)
        rows = await self.db.fetch_all(f"""
            SELECT p.empleado_id, e.apellido_paterno || ' ' || COALESCE(e.apellido_materno, '') || ', ' || e.nombre AS nombre_completo,
                   p.politica, p.minutos_a_pagar, p.decidido_por, p.decidido_en, p.minutos_no_pagados AS al_decidir,
                   SUM(CASE WHEN he.estado = 'RECHAZADO' THEN COALESCE(he.minutos_bruto, 0)
                            WHEN he.estado = 'APROBADO' AND he.minutos_bruto > COALESCE(he.minutos_autorizados, 0)
                                THEN he.minutos_bruto - COALESCE(he.minutos_autorizados, 0)
                            ELSE 0 END) AS hoy
            FROM cuadre_politicas p
            JOIN empleados e ON e.id = p.empleado_id
            JOIN horas_extras he ON he.empleado_id = p.empleado_id AND he.fecha BETWEEN p.fecha_inicio AND p.fecha_fin
            WHERE p.activa = 1 AND p.minutos_no_pagados IS NOT NULL AND p.fecha_inicio = ? AND p.fecha_fin = ?
              AND COALESCE(he.excepcion, 0) = 0
              AND COALESCE(he.origen, '') NOT IN ('COBERTURA_TURNO', 'DIA_LIBRE', 'FERIADO', 'JORNADA_ESPECIAL')
              {filtro}
            GROUP BY p.empleado_id, e.apellido_paterno, e.apellido_materno, e.nombre, p.politica, p.minutos_a_pagar,
                     p.decidido_por, p.decidido_en, p.minutos_no_pagados
            ORDER BY e.apellido_paterno, e.nombre
        """, tuple(params))
        out = []
        for r in rows:
            d = dict(r)
            d['al_decidir'], d['hoy'] = float(d['al_decidir'] or 0), float(d['hoy'] or 0)
            if d['minutos_a_pagar'] is not None:
                d['minutos_a_pagar'] = float(d['minutos_a_pagar'])
            if d['hoy'] - d['al_decidir'] >= MINUTOS_PARA_CONFIRMAR:
                out.append(d)
        return out

    async def por_confirmar(self, fecha_inicio: str, fecha_fin: str, area: str) -> List[Dict[str, Any]]:
        """Todo lo que el cierre pide confirmar, porque se puede decidir de a poco durante el mes (dueño, 26-12-2026):
          POLITICA  el cuadre de la persona (ver decisiones_por_confirmar);
          QUITADA   se le quitó el cuadre y le quedan horas extra sin pagar, sin una decisión que lo respalde;
          DIA       un día aprobado o rechazado a mano que después sumó más horas extra, sin pagar."""
        de_area = """ AND EXISTS (SELECT 1 FROM historial_areas ha JOIN areas ar ON ar.id = ha.area_id
                WHERE ha.empleado_id = he.empleado_id AND ha.validado = 1 AND he.fecha >= ha.fecha_desde
                  AND (ha.fecha_hasta IS NULL OR ha.fecha_hasta = '' OR he.fecha <= ha.fecha_hasta) AND ar.nombre = ?)"""
        con_area = bool(area) and area != 'Todas'
        params = (fecha_inicio, fecha_fin) + ((area,) if con_area else ())
        filtro = de_area if con_area else ""
        nombre = "e.apellido_paterno || ' ' || COALESCE(e.apellido_materno, '') || ', ' || e.nombre AS nombre_completo"
        quitadas = await self.db.fetch_all(f"""
            SELECT he.empleado_id, {nombre}, COUNT(*) AS dias,
                   SUM(CASE WHEN COALESCE(he.minutos_bruto, 0) > COALESCE(he.minutos_autorizados, 0)
                            THEN he.minutos_bruto - COALESCE(he.minutos_autorizados, 0) ELSE 0 END) AS hoy
            FROM horas_extras he JOIN empleados e ON e.id = he.empleado_id
            WHERE he.fecha BETWEEN ? AND ? AND he.origen = 'POLITICA' AND COALESCE(he.excepcion, 0) = 0
              AND NOT EXISTS (SELECT 1 FROM cuadre_politicas p WHERE p.empleado_id = he.empleado_id AND p.activa = 1
                              AND he.fecha BETWEEN p.fecha_inicio AND p.fecha_fin)
              {filtro}
            GROUP BY he.empleado_id, e.apellido_paterno, e.apellido_materno, e.nombre
        """, params)
        a_mano = await self.db.fetch_all(f"""
            SELECT he.empleado_id, {nombre}, he.fecha, he.estado, he.minutos_bruto AS hoy, he.bruto_decidido AS al_decidir,
                   he.minutos_autorizados
            FROM horas_extras he JOIN empleados e ON e.id = he.empleado_id
            WHERE he.fecha BETWEEN ? AND ? AND COALESCE(he.excepcion, 0) = 1 AND he.estado IN ('APROBADO', 'RECHAZADO')
              AND he.bruto_decidido IS NOT NULL {filtro}
        """, params)
        lista = [{**d, 'tipo': 'POLITICA'} for d in await self.decisiones_por_confirmar(fecha_inicio, fecha_fin, area)]
        for r in quitadas:
            if float(r['hoy'] or 0) >= MINUTOS_PARA_CONFIRMAR:
                lista.append({'tipo': 'QUITADA', 'empleado_id': r['empleado_id'], 'nombre_completo': r['nombre_completo'],
                              'dias': int(r['dias']), 'hoy': float(r['hoy'] or 0)})
        for r in a_mano:
            hoy, antes = float(r['hoy'] or 0), float(r['al_decidir'] or 0)
            if min(hoy - antes, hoy - float(r['minutos_autorizados'] or 0)) >= MINUTOS_PARA_CONFIRMAR:
                lista.append({'tipo': 'DIA', 'empleado_id': r['empleado_id'], 'nombre_completo': r['nombre_completo'],
                              'fecha': str(r['fecha'])[:10], 'estado': r['estado'], 'autorizado': float(r['minutos_autorizados'] or 0),
                              'al_decidir': antes, 'hoy': hoy})
        return sorted(lista, key=lambda x: (x['nombre_completo'], x.get('fecha', '')))

    async def quitar_politica(self, empleado_id: int, fecha_inicio: str, fecha_fin: str) -> None:
        await self.db.execute(
            "UPDATE cuadre_politicas SET activa = 0 WHERE empleado_id = ? AND fecha_inicio = ? AND fecha_fin = ?",
            (empleado_id, fecha_inicio, fecha_fin))

    async def filas_he(self, empleado_id: int, fecha_inicio: str, fecha_fin: str) -> List[Dict[str, Any]]:
        rows = await self.db.fetch_all(
            "SELECT fecha, minutos_bruto, minutos_autorizados, estado, origen, COALESCE(excepcion, 0) AS excepcion "
            "FROM horas_extras WHERE empleado_id = ? AND fecha BETWEEN ? AND ? ORDER BY fecha",
            (empleado_id, fecha_inicio, fecha_fin))
        return [dict(r) for r in rows]

    async def escribir_reparto(self, empleado_id: int, reparto: List[Dict[str, Any]]) -> int:
        """Escribe el reparto de la política en las filas SIN excepción. Devuelve cuántas filas tocó."""
        n = 0
        for r in reparto:
            await self.db.execute(
                "UPDATE horas_extras SET estado = ?, minutos_autorizados = ?, origen = 'POLITICA', updated_at = datetime('now') "
                "WHERE empleado_id = ? AND fecha = ? AND COALESCE(excepcion, 0) = 0 "
                "AND COALESCE(origen, '') NOT IN ('COBERTURA_TURNO', 'DIA_LIBRE', 'FERIADO', 'JORNADA_ESPECIAL')",
                (r['estado'], float(r['minutos_autorizados']), empleado_id, r['fecha']))
            n += 1
        return n

    async def marcar_excepcion(self, empleado_id: int, fecha: str, excepcion: bool = True) -> None:
        await self.db.execute(
            "UPDATE horas_extras SET excepcion = ?, bruto_decidido = minutos_bruto WHERE empleado_id = ? AND fecha = ?",
            (1 if excepcion else 0, empleado_id, fecha))

    # ── Perdonazos de la guía del cuadre ──────────────────────────────────
    async def perdonazos_activos(self, empleado_id: int, fecha_inicio: str, fecha_fin: str) -> List[Dict[str, Any]]:
        rows = await self.db.fetch_all(
            "SELECT * FROM cuadre_perdonazos WHERE empleado_id = ? AND fecha_inicio = ? AND fecha_fin = ? AND activa = 1 ORDER BY fecha",
            (empleado_id, fecha_inicio, fecha_fin))
        return [dict(r) for r in rows]

    async def perdonazos_del_tramo(self, fecha_inicio: str, fecha_fin: str) -> Dict[int, List[Dict[str, Any]]]:
        rows = await self.db.fetch_all(
            "SELECT * FROM cuadre_perdonazos WHERE fecha_inicio = ? AND fecha_fin = ? AND activa = 1 ORDER BY empleado_id, fecha",
            (fecha_inicio, fecha_fin))
        salida: Dict[int, List[Dict[str, Any]]] = {}
        for r in rows:
            salida.setdefault(int(r['empleado_id']), []).append(dict(r))
        return salida

    async def tiene_perdonazos_en_fecha(self, empleado_id: int, fecha: str) -> bool:
        row = await self.db.fetch_one(
            "SELECT COUNT(*) AS n FROM cuadre_perdonazos WHERE empleado_id = ? AND fecha_inicio <= ? AND fecha_fin >= ? AND activa = 1",
            (empleado_id, fecha, fecha))
        return bool(row and int(row['n'] or 0) > 0)

    async def guardar_perdonazos(self, empleado_id: int, fecha_inicio: str, fecha_fin: str, filas: List[Dict[str, Any]], creado_por: str) -> None:
        for f in filas:
            await self.db.execute("""
                INSERT INTO cuadre_perdonazos (empleado_id, fecha, fecha_inicio, fecha_fin, tipo, minutos_atraso, minutos_salida,
                                               minutos_marca, minutos_cuadre, estado_antes, creado_por, creado_en, activa)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, 1)
            """, (empleado_id, f['fecha'], fecha_inicio, fecha_fin, int(f['tipo']), float(f['atraso']), float(f['salida']),
                  float(f['minutos_marca']), float(f['minutos_cuadre']), f.get('estado_antes'), creado_por))

    async def desactivar_perdonazos(self, ids: List[int], revocado_por: str) -> None:
        for i in ids:
            await self.db.execute(
                "UPDATE cuadre_perdonazos SET activa = 0, revocado_por = ?, revocado_en = CURRENT_TIMESTAMP WHERE id = ?",
                (revocado_por, int(i)))

    async def marca_del_dia(self, empleado_id: int, fecha: str) -> int:
        row = await self.db.fetch_one("SELECT deuda_condonada FROM asistencias WHERE empleado_id = ? AND fecha = ?", (empleado_id, fecha))
        try:
            return int(row['deuda_condonada'] or 0) if row else 0
        except (TypeError, ValueError):
            return 0

    async def poner_marca(self, empleado_id: int, fecha: str, tipo: int) -> None:
        """La misma marca que escribe el interruptor de perdonazo (condonar-deuda)."""
        await self.db.execute(
            "UPDATE asistencias SET deuda_condonada = ?, updated_at = datetime('now') WHERE empleado_id = ? AND fecha = ?",
            (int(tipo), empleado_id, fecha))
