import calendar
from datetime import datetime
from typing import List, Dict, Any, Tuple, Optional
from loguru import logger

from backend.core.database import db
from backend.repositories.productos_4 import Productos4Repository
from backend.repositories.empleado import EmpleadoRepository
from backend.repositories.configuracion import ConfiguracionRepository
from backend.services.bono_service import BonoService
from backend.services.asistencia_service import AsistenciaService
from backend.repositories.asistencia import AsistenciaRepository

class Productos4Service:
    def __init__(self):
        self.db = db
        self.repo = Productos4Repository()
        self.emp_repo = EmpleadoRepository(db)
        self.config_repo = ConfiguracionRepository(db)

    async def get_fechas_periodo_rrhh(self, mes: int, anio: int) -> Tuple[str, str]:
        """
        Obtiene las fechas de inicio y fin del periodo de cierre RRHH para un mes/año dado.
        Busca primero en la tabla `periodos_rrhh`. Si no existe, calcula dinámicamente con dia_cierre_rrhh.
        """
        target_mes_str = f"{anio:04d}-{mes:02d}-%"
        row = await self.db.fetch_one(
            "SELECT fecha_inicio, fecha_fin FROM periodos_rrhh WHERE fecha_fin LIKE ? ORDER BY id DESC LIMIT 1",
            (target_mes_str,)
        )
        if row and row.get("fecha_inicio") and row.get("fecha_fin"):
            return row["fecha_inicio"], row["fecha_fin"]

        # Fallback dinámico usando dia_cierre_rrhh (default 25)
        try:
            row_dc = await self.db.fetch_one("SELECT valor FROM ajustes WHERE clave = 'dia_cierre_rrhh'")
            dia_cierre = int(row_dc["valor"]) if row_dc else 25
        except Exception:
            dia_cierre = 25

        dia_inicio = dia_cierre + 1
        fecha_fin = f"{anio:04d}-{mes:02d}-{dia_cierre:02d}"
        if mes == 1:
            fecha_inicio = f"{anio - 1:04d}-12-{dia_inicio:02d}"
        else:
            fecha_inicio = f"{anio:04d}-{mes - 1:02d}-{dia_inicio:02d}"

        return fecha_inicio, fecha_fin

    # --- Ciclos de evaluación por mes (04-12-2026; reglas en productos_4_ciclos.py) ---

    @staticmethod
    def _hoy() -> str:
        return datetime.now().strftime("%Y-%m-%d")

    async def _ciclos(self) -> Dict:
        from backend.services import productos_4_ciclos as C
        return C.indexar(await self.repo.get_ciclos())

    async def ventana_del_mes(self, mes: int, anio: int, ciclos: Optional[Dict] = None) -> Dict[str, Any]:
        """Los días que se evalúan para el beneficio del mes: su ciclo programado; el período de cierre si el mes es
        anterior al primer ciclo (como antes); o «sin_ciclo» si después del primer ciclo todavía no tiene el suyo."""
        from backend.services import productos_4_ciclos as C
        ciclos = await self._ciclos() if ciclos is None else ciclos
        cierre = None
        if not ciclos or (anio, mes) < min(ciclos):
            cierre = await self.get_fechas_periodo_rrhh(mes, anio)
        return C.ventana(mes, anio, ciclos, cierre)

    async def ventana_de_hoy(self) -> Optional[Dict[str, Any]]:
        """El ciclo programado que incluye hoy (para la vista previa del bono «4 Productos»), o None."""
        from backend.services import productos_4_ciclos as C
        ciclos = await self._ciclos()
        actual = C.ciclo_de_hoy(ciclos, self._hoy())
        if not actual:
            return None
        mes, anio = actual
        return dict(ciclos[(anio, mes)], mes=mes, anio=anio)

    async def mes_actual(self) -> Optional[Dict[str, int]]:
        """El mes con el que abre la pantalla: el del ciclo que incluye hoy; si hoy no está en ninguno, el próximo ciclo
        por empezar; sin ciclos, None (la pantalla usa el período de cierre, como antes)."""
        from backend.services import productos_4_ciclos as C
        ciclos = await self._ciclos()
        hoy = self._hoy()
        actual = C.ciclo_de_hoy(ciclos, hoy)
        if actual:
            return {"mes": actual[0], "anio": actual[1]}
        proximos = [(a, m) for (a, m), c in sorted(ciclos.items()) if c["inicio"] > hoy]
        return {"mes": proximos[0][1], "anio": proximos[0][0]} if proximos else None

    async def calendario(self, anio: int) -> Dict[str, Any]:
        """Lo que muestra la pestaña Calendario: cada mes del año (y el anterior y el siguiente, para pintar los bordes)
        con sus días evaluados, su estado y los feriados."""
        from backend.services import productos_4_ciclos as C, productos_4_entregas as E
        ciclos = await self._ciclos()
        hoy = self._hoy()
        ahora = self._ahora()
        reglas = await self._reglas_entrega()
        dias_por_mes: Dict[Tuple[int, int], List[Dict]] = {}
        for d in await self.repo.get_dias_entrega():
            dias_por_mes.setdefault((d["periodo_anio"], d["periodo_mes"]), []).append(d)
        meses = C.meses_entre((12, anio - 1), (1, anio + 1))
        out = []
        for mes, a in meses:
            v = await self.ventana_del_mes(mes, a, ciclos)
            fila = {"mes": mes, "anio": a, "nombre": C.nombre_mes(mes, a), **v}
            if v["origen"] == "ciclo":
                fila["estado"] = C.estado(v, hoy)
                fila["cambia_inicio"] = hoy < v["inicio"]
                fila["cambia_fin"] = hoy <= v["fin"]
                fila["se_quita"] = hoy < v["inicio"] and not dias_por_mes.get((a, mes))
                fila["entrega"] = await self.entrega_del_mes(mes, a, ciclos, reglas, dias_por_mes.get((a, mes), []), ahora)
            elif v["origen"] == "cierre":
                fila["estado"] = "cierre"
            else:
                fila["estado"] = "sin_ciclo"
            out.append(fila)
        return {"anio": anio, "hoy": hoy, "ahora": ahora, "meses": out, "hay_ciclos": bool(ciclos),
                # hasta marzo del año siguiente: los días de entrega de Diciembre caen en Enero y Febrero
                "feriados": await self.repo.get_feriados_entre(f"{anio - 1}-12-01", f"{anio + 1}-03-01"),
                "reglas_entrega": dict(reglas, texto=E.describir_reglas(reglas) if reglas["completas"] else None,
                                       opciones_sin_retirar=E.SIN_RETIRAR, opciones_desde=E.DESDE),
                "areas_entrega": await self.repo.get_areas_entrega(),
                "dias_semana": E.DIAS_SEMANA}

    async def guardar_ciclo(self, mes: int, anio: int, fecha_inicio: str, fecha_fin: str, usuario_id: int) -> Tuple[bool, str]:
        from backend.services import productos_4_ciclos as C
        ciclos = await self._ciclos()
        m_ant, a_ant = C.mes_anterior(mes, anio)
        cierre_ant = await self.get_fechas_periodo_rrhh(m_ant, a_ant)
        error = C.validar(mes, anio, fecha_inicio, fecha_fin, ciclos, self._hoy(), cierre_ant)
        if error:
            return False, error
        dias = sorted(d["fecha"] for d in await self.repo.get_dias_entrega(mes, anio))
        if dias and (C._iso(fecha_fin) or "") >= dias[0]:
            return False, (f"La entrega de {C.nombre_mes(mes, anio)} empieza el {C.ddmmaaaa(dias[0])}: el último día "
                           "del ciclo tiene que ir antes. Cambie primero los días de entrega.")
        await self.repo.guardar_ciclo(mes, anio, str(fecha_inicio)[:10], str(fecha_fin)[:10], usuario_id)
        return True, (f"Ciclo de {C.nombre_mes(mes, anio)} guardado: del {C.ddmmaaaa(str(fecha_inicio)[:10])} "
                      f"al {C.ddmmaaaa(str(fecha_fin)[:10])}.")

    async def quitar_ciclo(self, mes: int, anio: int) -> Tuple[bool, str]:
        from backend.services import productos_4_ciclos as C
        error = C.validar_quitar(mes, anio, await self._ciclos(), self._hoy())
        if error:
            return False, error
        if await self.repo.get_dias_entrega(mes, anio):
            return False, (f"{C.nombre_mes(mes, anio)} tiene días de entrega programados: primero se quitan con "
                           "«Entregas», en su tarjeta del calendario.")
        await self.repo.quitar_ciclo(mes, anio)
        return True, f"Se quitó el ciclo de {C.nombre_mes(mes, anio)}."

    async def ciclos_en_lote(self, desde: Tuple[int, int], hasta: Tuple[int, int], modo: str, dia_desde: Optional[int],
                             dia_hasta: Optional[int], usuario_id: int, ensayo: bool) -> Dict[str, Any]:
        """Programa varios meses de una vez con el mismo tramo. Los meses que ya tienen ciclo quedan como están. Con
        ensayo, solo dice qué haría."""
        from backend.services import productos_4_ciclos as C
        if C._clave(*desde) > C._clave(*hasta):
            raise ValueError("El primer mes tiene que ir antes del último.")
        ciclos = await self._ciclos()
        hoy = self._hoy()
        nuevos, omitidos = [], []
        for mes, anio in C.meses_entre(desde, hasta):
            nombre = C.nombre_mes(mes, anio)
            if (anio, mes) in ciclos:
                omitidos.append({"mes": mes, "anio": anio, "nombre": nombre, "motivo": "Ya tiene su ciclo: queda como está."})
                continue
            ini, fin = C.tramo_del_lote(mes, anio, modo, dia_desde, dia_hasta)
            m_ant, a_ant = C.mes_anterior(mes, anio)
            error = C.validar(mes, anio, ini, fin, ciclos, hoy, await self.get_fechas_periodo_rrhh(m_ant, a_ant))
            if error:
                omitidos.append({"mes": mes, "anio": anio, "nombre": nombre, "motivo": error})
                continue
            ciclos[(anio, mes)] = {"inicio": ini, "fin": fin}
            nuevos.append({"mes": mes, "anio": anio, "nombre": nombre, "inicio": ini, "fin": fin})
        if not ensayo:
            for n in nuevos:
                await self.repo.guardar_ciclo(n["mes"], n["anio"], n["inicio"], n["fin"], usuario_id)
        return {"nuevos": nuevos, "omitidos": omitidos, "guardado": not ensayo}

    # --- Entregas por área (04-12-2026, parte 2; reglas en productos_4_entregas.py) ---

    @staticmethod
    def _ahora() -> str:
        from zoneinfo import ZoneInfo
        from backend.core.config import settings
        return datetime.now(ZoneInfo(settings.TIMEZONE)).strftime("%Y-%m-%d %H:%M:%S")

    async def _reglas_entrega(self) -> Dict[str, Any]:
        from backend.services import productos_4_entregas as E
        r = await self.repo.get_reglas_entrega()
        return E.leer_reglas(r.get("horas"), r.get("sin_retirar"), r.get("desde"))

    async def entrega_del_mes(self, mes: int, anio: int, ciclos: Optional[Dict] = None, reglas: Optional[Dict] = None,
                              dias: Optional[List[Dict]] = None, ahora: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """Cuándo se entrega lo de un mes con ciclo: sus días por área, desde cuándo, cuándo se cierra y en qué estado
        está. None si el mes no tiene ciclo (se entrega como antes, cualquier día y sin cierre)."""
        from backend.services import productos_4_ciclos as C, productos_4_entregas as E
        ciclos = await self._ciclos() if ciclos is None else ciclos
        ciclo = ciclos.get((anio, mes))
        if not ciclo:
            return None
        reglas = await self._reglas_entrega() if reglas is None else reglas
        dias = await self.repo.get_dias_entrega(mes, anio) if dias is None else dias
        ahora = ahora or self._ahora()
        nombre = C.nombre_mes(mes, anio)
        v = E.ventana(ciclo, [d["fecha"] for d in dias], reglas)
        est = E.estado(v, ahora)
        return dict(v, mes=mes, anio=anio, nombre=nombre, estado=est, fin_evaluacion=ciclo["fin"], hoy=ahora[:10],
                    dias=[{"area_id": d["area_id"], "area": d.get("area") or "", "fecha": d["fecha"]} for d in dias],
                    texto_cierre=E.texto_cierre(v["cierra"]) if v["programada"] else None,
                    mensaje=E.mensaje(nombre, v, est, reglas), sin_retirar=reglas.get("sin_retirar"),
                    se_cambia=est != "cerrada")

    async def entrega_de_hoy(self, ciclos: Optional[Dict] = None) -> Optional[Dict[str, Any]]:
        """El mes que se está entregando: el último cuya evaluación ya terminó (lo de Diciembre se entrega en Enero).
        None si todavía no termina ningún ciclo, o si su entrega ya se cerró y quien no retiró lo perdió."""
        from backend.services import productos_4_ciclos as C
        ciclos = await self._ciclos() if ciclos is None else ciclos
        hoy = self._ahora()[:10]
        terminados = [(a, m) for (a, m), c in sorted(ciclos.items()) if c["fin"] < hoy]
        if not terminados:
            return None
        anio, mes = terminados[-1]
        ent = await self.entrega_del_mes(mes, anio, ciclos)
        if ent["estado"] == "cerrada" and ent["sin_retirar"] != "despues":
            return None
        return {"mes": mes, "anio": anio, "nombre": C.nombre_mes(mes, anio), "estado": ent["estado"]}

    async def guardar_reglas_entrega(self, horas: Any, sin_retirar: Any, desde: Any) -> Tuple[bool, str]:
        from backend.services import productos_4_entregas as E
        error = E.validar_reglas(horas, sin_retirar, desde)
        if error:
            return False, error
        await self.repo.guardar_reglas_entrega(E._entero(horas), sin_retirar, desde)
        return True, "Reglas de entrega guardadas: " + E.describir_reglas(E.leer_reglas(horas, sin_retirar, desde))

    @staticmethod
    def _pares(dias: Any) -> List[Tuple[int, Any]]:
        try:
            return [(int(d["area_id"]), d["fecha"]) for d in (dias or [])]
        except (TypeError, ValueError, KeyError):
            raise ValueError("Cada día de entrega lleva su área y su fecha.")

    async def guardar_dias_entrega(self, mes: int, anio: int, dias: Any, usuario_id: int) -> Tuple[bool, str]:
        """Deja como días de entrega del mes exactamente los elegidos (pares área-fecha)."""
        from backend.services import productos_4_ciclos as C, productos_4_entregas as E
        pares = self._pares(dias)
        actuales = await self.repo.get_dias_entrega(mes, anio)
        error = E.validar_dias(mes, anio, (await self._ciclos()).get((anio, mes)), pares,
                               [(d["area_id"], d["fecha"]) for d in actuales], await self._reglas_entrega(),
                               self._ahora(), {a["id"] for a in await self.repo.get_areas()})
        if error:
            return False, error
        limpios = sorted({(a, C._iso(f)) for a, f in pares})
        await self.repo.reemplazar_dias_entrega(mes, anio, limpios, usuario_id)
        nombre = C.nombre_mes(mes, anio)
        if not limpios:
            return True, f"Se quitaron los días de entrega de {nombre}: se entrega como antes."
        n_dias, n_areas = len({f for _, f in limpios}), len({a for a, _ in limpios})
        return True, (f"Días de entrega de {nombre} guardados: {n_dias} {'día' if n_dias == 1 else 'días'} para "
                      f"{n_areas} {'área' if n_areas == 1 else 'áreas'}.")

    async def entregas_en_lote(self, desde: Tuple[int, int], hasta: Tuple[int, int], patron: Any, usuario_id: int,
                               ensayo: bool) -> Dict[str, Any]:
        """Programa los días de entrega de varios meses con el mismo patrón por área (por ejemplo, Producción el lunes):
        en cada mes, el primer lunes después del último día de su evaluación. Los meses sin ciclo o que ya tienen sus
        días quedan como están. Con ensayo, solo dice qué haría (y marca los feriados para revisarlos)."""
        from backend.services import productos_4_ciclos as C, productos_4_entregas as E
        if C._clave(*desde) > C._clave(*hasta):
            raise ValueError("El primer mes tiene que ir antes del último.")
        try:
            por_area = {int(p["area_id"]): sorted({int(d) for d in p.get("dias_semana") or []}) for p in (patron or [])}
        except (TypeError, ValueError, KeyError):
            raise ValueError("Cada área lleva sus días de la semana.")
        por_area = {a: d for a, d in por_area.items() if d}
        if not por_area:
            raise ValueError("Elija al menos un día de la semana para un área.")
        if any(x < 0 or x > 6 for d in por_area.values() for x in d):
            raise ValueError("Hay un día de la semana que no existe.")
        areas = {a["id"]: a["nombre"] for a in await self.repo.get_areas()}
        if any(a not in areas for a in por_area):
            raise ValueError("Hay un área que ya no existe: vuelva a abrir el calendario.")
        ciclos, reglas, ahora = await self._ciclos(), await self._reglas_entrega(), self._ahora()
        con_dias = {(d["periodo_anio"], d["periodo_mes"]) for d in await self.repo.get_dias_entrega()}
        nuevos, omitidos = [], []
        for mes, anio in C.meses_entre(desde, hasta):
            nombre = C.nombre_mes(mes, anio)
            ciclo = ciclos.get((anio, mes))
            if not ciclo:
                omitidos.append({"mes": mes, "anio": anio, "nombre": nombre, "motivo": "No tiene ciclo programado."})
                continue
            if (anio, mes) in con_dias:
                omitidos.append({"mes": mes, "anio": anio, "nombre": nombre, "motivo": "Ya tiene sus días de entrega: quedan como están."})
                continue
            pares = [(a, f) for a, d in por_area.items() for f in E.fechas_del_patron(ciclo["fin"], d)]
            error = E.validar_dias(mes, anio, ciclo, pares, [], reglas, ahora, set(areas))
            if error:
                omitidos.append({"mes": mes, "anio": anio, "nombre": nombre, "motivo": error})
                continue
            nuevos.append({"mes": mes, "anio": anio, "nombre": nombre, "fin_evaluacion": ciclo["fin"],
                           "dias": sorted(({"area_id": a, "area": areas[a], "fecha": f} for a, f in pares),
                                          key=lambda x: (x["fecha"], x["area"]))})
        fechas = sorted(d["fecha"] for n in nuevos for d in n["dias"])
        feriados = {}
        if fechas:
            feriados = {f["fecha"]: f["nombre"] for f in await self.repo.get_feriados_entre(fechas[0], fechas[-1])}
        for n in nuevos:
            for d in n["dias"]:
                d["feriado"] = feriados.get(d["fecha"])
        if not ensayo:
            for n in nuevos:
                await self.repo.reemplazar_dias_entrega(n["mes"], n["anio"], [(d["area_id"], d["fecha"]) for d in n["dias"]],
                                                        usuario_id)
        return {"nuevos": nuevos, "omitidos": omitidos, "guardado": not ensayo}

    async def evaluar_beneficio_empleados(self, mes: int, anio: int, areas: Optional[List[str]] = None,
                                          empleado_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """
        Evalua a todos los empleados activos del periodo actual, opcionalmente filtrados por areas (RLS).
        Retorna la lista de empleados indicando si califican o estan bloqueados con su motivo.
        Con empleado_id, solo a esa persona (para revisar al guardar su elección o al marcar su entrega).
        """
        v = await self.ventana_del_mes(mes, anio)
        if v["origen"] == "sin_ciclo" or not v["inicio"]:
            # Desde el primer ciclo programado, un mes sin ciclo no tiene días que evaluar (falta programarlo)
            return []
        fecha_inicio, fecha_fin = v["inicio"], v["fin"]
        logger.info(f"📋 [Productos4Service] Evaluando calificación de 4 Productos para {anio}-{mes:02d} ({v['origen']}: {fecha_inicio} a {fecha_fin}). Áreas: {areas}")

        # 1. Cargar todos los empleados activos filtrados por area si se especifica
        # Nota: Usamos skip=0, limit=1000 para cargar planilla activa de forma eficiente
        empleados = await self.emp_repo.get_all(activo=True, limit=1000, areas=areas)
        if empleado_id is not None:
            empleados = [e for e in empleados if e.id == empleado_id]
            if not empleados:
                return []

        # 2. Cargar contexto de asistencia masivo (optimizado) para evitar N+1
        asistencias_raw = await self.db.fetch_all(
            "SELECT * FROM asistencias WHERE fecha BETWEEN ? AND ?",
            (fecha_inicio, fecha_fin),
        )
        
        just_raw = await self.db.fetch_all(
            """
            SELECT j.*, jt.nombre AS tipo_nombre,
                   jt.con_goce_sueldo, jt.descuenta_remuneracion, jt.pagador,
                   1 AS aplica_bono_pagador
            FROM justificaciones j
            JOIN justificacion_tipos jt ON j.tipo_id = jt.id
            WHERE j.fecha_inicio <= ? AND j.fecha_fin >= ?
            """,
            (fecha_fin, fecha_inicio),
        )
        
        asist_service = AsistenciaService(AsistenciaRepository(self.db))
        matrix_res = await asist_service.get_matrix_data_with_projections(
            mes, anio, empleado_id=empleado_id, fecha_inicio_override=fecha_inicio, fecha_fin_override=fecha_fin
        )
        matrix_data = matrix_res.get("matrix", {})
        
        # 3. El bono (beneficio) de 4 Productos, por su identificador (etapa B3d del plan de bonos; antes se buscaba el
        # bono llamado «compromiso» y se le cambiaban las reglas en el código). Sus reglas y efectos se configuran en
        # Configuración → Bonos.
        bonos = await self.config_repo.get_all_bonos()
        id_p4 = await self.config_repo.get_id_bono_productos_4()
        bono_p4 = next((b for b in bonos if b.get("id") == id_p4), None)
        
        # Feriados del período
        feriados_rows = await self.db.fetch_all(
            # Por las fechas del período, que puede cruzar el año (etapa B1 del plan de bonos)
            "SELECT fecha FROM feriados WHERE fecha BETWEEN ? AND ?", (fecha_inicio, fecha_fin)
        )
        feriados_set = {r['fecha'] for r in feriados_rows}
        hoy_str = datetime.now().strftime("%Y-%m-%d")
        
        bono_service = BonoService(self.db)
        
        # Preparar mapeos de asistencia y justificaciones por empleado
        asist_map = {}
        for a in asistencias_raw:
            asist_map.setdefault(a["empleado_id"], []).append(a)
            
        just_map = {}
        for j in just_raw:
            just_map.setdefault(j["empleado_id"], []).append(j)

        # 4. Cargar asignaciones guardadas en el periodo actual
        asignaciones = await self.repo.get_asignaciones_periodo(mes, anio)
        asignaciones_map = {a["empleado_id"]: a for a in asignaciones}

        resultado_evaluacion = []
        # Antigüedad desde el inicio del turno continuo vigente en el período, nunca desde la fecha de ingreso de la ficha,
        # que es solo referencial (dueño, 23-11-2026; ver inicio_turno.py)
        from backend.services.inicio_turno import inicios_de_turno
        inicios_turno = await inicios_de_turno(self.db, [e.id for e in empleados], fecha_inicio, fecha_fin)

        for emp in empleados:
            emp_dict = (await bono_service.con_tramos_de_cargo([emp.to_dict()], fecha_inicio, fecha_fin))[0]
            emp_dict["inicio_turno"] = inicios_turno.get(emp.id)
            emp_id = emp.id
            nombre = emp.nombre_completo
            
            # --- Regla 1: Antigüedad mínima, la configurada en el bono «4 Productos» (antes escrita en el código: el
            # segundo mes). Meses desde el mes del inicio del turno hasta el mes del período. ---
            antig_min = int((bono_p4 or {}).get("antiguedad_meses") or 0)
            fecha_ingreso_str = emp_dict["inicio_turno"]
            # Artículo 22 (excluidos de asistencia): no tienen turno y reciben siempre 4 Productos, salvo que se den de
            # baja (dueño, 23-11-2026). No se mira la fecha de ingreso, ni el turno, ni la asistencia
            if getattr(emp, "excluido_asistencia", 0):
                from backend.services.bolsa_prorrateo import baja_del_periodo
                baja = baja_del_periodo(emp.fecha_salida, emp.activo, getattr(emp, "decision_vencimiento", None),
                                        fecha_inicio, fecha_fin)
                prev_asig = asignaciones_map.get(emp_id)
                resultado_evaluacion.append({
                    "empleado_id": emp_id,
                    "nombre": nombre,
                    "rut": emp.rut_formateado,
                    "cargo": emp.cargo or "Sin Cargo",
                    "area": emp.area or "Sin Area",
                    "califica": not baja,
                    "motivo": f"Se da de baja el {baja[8:10]}-{baja[5:7]}-{baja[:4]}." if baja else "OK",
                    "seleccion": {
                        "p1": prev_asig.get("producto1_codigo"),
                        "p2": prev_asig.get("producto2_codigo"),
                        "p3": prev_asig.get("producto3_codigo"),
                        "p4": prev_asig.get("producto4_codigo"),
                        "observaciones": prev_asig.get("observaciones"),
                        "updated_at": prev_asig.get("updated_at")
                    } if prev_asig else None
                })
                continue
            if not fecha_ingreso_str:
                resultado_evaluacion.append({
                    "empleado_id": emp_id,
                    "nombre": nombre,
                    "rut": emp.rut_formateado,
                    "cargo": emp.cargo or "Sin Cargo",
                    "area": emp.area or "Sin Area",
                    "califica": False,
                    "motivo": "Sin turno asignado en el período.",
                    "seleccion": None
                })
                continue
                
            try:
                hire_date = datetime.strptime(fecha_ingreso_str[:10], "%Y-%m-%d")
                diff_months = (anio - hire_date.year) * 12 + (mes - hire_date.month)
                if diff_months < antig_min:
                    resultado_evaluacion.append({
                        "empleado_id": emp_id,
                        "nombre": nombre,
                        "rut": emp.rut_formateado,
                        "cargo": emp.cargo or "Sin Cargo",
                        "area": emp.area or "Sin Area",
                        "califica": False,
                        "motivo": f"Antigüedad insuficiente. Turno desde el {fecha_ingreso_str[:10]}. Recibe desde {antig_min} "
                                  f"{'mes' if antig_min == 1 else 'meses'} después del mes de inicio del turno.",
                        "seleccion": None
                    })
                    continue
            except Exception as e:
                resultado_evaluacion.append({
                    "empleado_id": emp_id,
                    "nombre": nombre,
                    "rut": emp.rut_formateado,
                    "cargo": emp.cargo or "Sin Cargo",
                    "area": emp.area or "Sin Area",
                    "califica": False,
                    "motivo": f"Error evaluando el inicio del turno ({fecha_ingreso_str}): {e}",
                    "seleccion": None
                })
                continue

            # --- Regla 2: Asistencia (Heredada del Bono de Compromiso, sin exclusiones de cargo) ---
            califica_asistencia = True
            motivo_asistencia = "Cumple asistencia 100%."
            
            if getattr(emp, "excluido_asistencia", 0):
                # Empleados excluidos de asistencia (Art 22) califican por default en 4 productos
                califica_asistencia = True
                motivo_asistencia = "OK (Excluido de asistencia / Art 22)."
            elif bono_p4 and bono_p4.get("activo"):
                res_calif = bono_service._calificar_bono(
                    emp_dict,
                    bono_p4,
                    asist_map.get(emp_id, []),
                    just_map.get(emp_id, []),
                    matrix_data.get(emp_id),
                    hoy_str,
                    fecha_inicio,
                    fecha_fin,
                    feriados_set
                )
                if not res_calif.get("aplica"):
                    califica_asistencia = False
                    motivo_asistencia = "No le corresponde por cargo o contrato (reglas del bono «" + bono_p4["nombre"] + "»)."
                elif not res_calif.get("califica"):
                    califica_asistencia = False
                    motivo_asistencia = f"No califica por asistencia. Detalle: {res_calif.get('motivo')}"
            else:
                # Sin el bono de 4 Productos en uso no hay restricción de asistencia (igual que antes sin Compromiso activo)
                logger.warning("[Productos4Service] El bono de 4 Productos no existe o no está en uso: no se revisa la asistencia.")

            # Obtener seleccion previa si existe
            prev_asig = asignaciones_map.get(emp_id)
            seleccion = None
            if prev_asig:
                seleccion = {
                    "p1": prev_asig.get("producto1_codigo"),
                    "p2": prev_asig.get("producto2_codigo"),
                    "p3": prev_asig.get("producto3_codigo"),
                    "p4": prev_asig.get("producto4_codigo"),
                    "observaciones": prev_asig.get("observaciones"),
                    "updated_at": prev_asig.get("updated_at")
                }

            resultado_evaluacion.append({
                "empleado_id": emp_id,
                "nombre": nombre,
                "rut": emp.rut_formateado,
                "cargo": emp.cargo or "Sin Cargo",
                "area": emp.area or "Sin Area",
                "califica": califica_asistencia,
                "motivo": motivo_asistencia if not califica_asistencia else "OK",
                "seleccion": seleccion
            })
            
        return resultado_evaluacion

    async def guardar_seleccion_productos(
        self, empleado_id: int, mes: int, anio: int, 
        codigos: List[Optional[int]], observaciones: Optional[str], usuario_creador_id: int
    ) -> Tuple[bool, str]:
        """
        Valida y guarda la seleccion de productos de elaboracion propia para el empleado en el periodo.
        """
        # 0. Verificar el estado del período
        status_info = await self.get_period_status(mes, anio)
        if status_info["status"] != "open":
            return False, status_info["mensaje"]

        # 0b. La persona tiene que calificar hoy (antes solo lo revisaba la pantalla). Quien falta después de pedir
        # queda bloqueado (dueño, 04-12-2026): su elección se guarda, pero no se puede cambiar mientras no califique.
        evaluada = await self.evaluar_beneficio_empleados(mes, anio, empleado_id=empleado_id)
        if not evaluada:
            return False, "La persona no está en la planilla de este mes."
        if not evaluada[0]["califica"]:
            return False, f"No califica para 4 Productos este mes. {evaluada[0]['motivo']}"

        # 1. Validar que la lista tenga un maximo de 4 elementos
        if len(codigos) > 4:
            return False, "La seleccion no puede exceder los 4 productos propios."
            
        # Rellenar con None hasta llegar a 4 elementos
        while len(codigos) < 4:
            codigos.append(None)

        # Filtrar codigos no nulos para validacion de limites
        codigos_filtrados = [c for c in codigos if c is not None]
        if not codigos_filtrados:
            return False, "Debe seleccionar al menos un producto propio para guardar la asignacion."
            
        # 2. Validar existencia y max_cantidad de cada producto en un solo viaje de red (IN)
        placeholders = ",".join(["?"] * len(codigos_filtrados))
        query = f"SELECT codigo, max_cantidad, descripcion FROM productos_elaboracion_propia WHERE codigo IN ({placeholders}) AND activo = 1"
        rows = await self.db.fetch_all(query, tuple(codigos_filtrados))
        
        productos_map = {row["codigo"]: row for row in rows}
        
        # Validar si algun codigo seleccionado no existe o esta inactivo
        for code in codigos_filtrados:
            if code not in productos_map:
                return False, f"El codigo de producto {code} no existe en el catalogo activo."

        # Contar ocurrencias seleccionadas
        counts = {}
        for code in codigos_filtrados:
            counts[code] = counts.get(code, 0) + 1
            
        # Validar limites individuales (max_cantidad)
        for code, count in counts.items():
            prod = productos_map[code]
            max_cant = prod["max_cantidad"]
            if count > max_cant:
                return False, f"Seleccion invalida: El producto '{prod['descripcion']}' se selecciono {count} veces, pero su limite maximo es {max_cant}."

        # 3. Guardar en la base de datos
        p1, p2, p3, p4 = codigos[0], codigos[1], codigos[2], codigos[3]
        success = await self.repo.save_asignacion(
            empleado_id=empleado_id,
            mes=mes,
            anio=anio,
            p1=p1,
            p2=p2,
            p3=p3,
            p4=p4,
            observaciones=observaciones,
            usuario_creador_id=usuario_creador_id
        )
        
        if success:
            return True, "Asignacion de 4 Productos guardada exitosamente."
        else:
            return False, "Ocurrio un error al intentar guardar la asignacion en la base de datos."

    async def get_consolidado_periodo(self, mes: int, anio: int, areas: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        Obtiene el reporte consolidado de asignaciones del periodo (totales agrupados y desglose).
        """
        # 1. Obtener asignaciones filtradas opcionalmente por área
        asignaciones = await self.repo.get_raw_asignaciones_periodo(mes, anio, areas=areas)

        # 2. Cargar todos los productos (incluidos inactivos para mapeo de histórico)
        productos = await self.repo.get_all_productos(incluir_inactivos=True)
        prod_map = {p["codigo"]: p for p in productos}

        # 2b. Quién califica hoy: quien pidió y después faltó queda bloqueado (dueño, 04-12-2026) y no se cuenta para
        # preparar ni se puede entregar. Lo ya entregado queda como está. Quien se dio de baja no está en la planilla
        # de activos y sigue como antes (su elección se mantiene).
        calif = {}
        if any(not a.get("entregado") for a in asignaciones):
            calif = {e["empleado_id"]: e for e in await self.evaluar_beneficio_empleados(mes, anio, areas=areas)}

        # 2c. Cuándo se entrega lo de este mes (parte 2): para marcar lo entregado después del cierre
        from backend.services import productos_4_entregas as E
        entrega = await self.entrega_del_mes(mes, anio)

        # 3. Procesar consolidación
        resumen_counts = {}
        # Estructura del desglose de áreas por producto: {codigo: {area_nombre: cantidad}}
        desglose_areas = {}
        detalles = []
        bloqueados = 0

        for asig in asignaciones:
            ev = calif.get(asig.get("empleado_id"))
            bloqueado = bool(not asig.get("entregado") and ev is not None and not ev["califica"])
            bloqueados += bloqueado
            codigos_seleccionados = [
                asig.get("producto1_codigo"),
                asig.get("producto2_codigo"),
                asig.get("producto3_codigo"),
                asig.get("producto4_codigo")
            ]
            area_name = asig.get("area_nombre") or "Sin Área"

            prod_list = []
            for code in codigos_seleccionados:
                if code is not None:
                    prod = prod_map.get(code)
                    if prod:
                        prod_list.append({
                            "codigo": prod["codigo"],
                            "descripcion": prod["descripcion"],
                            "unidad": prod["unidad"],
                            "tipo": prod["tipo"],
                            "marca": prod["marca"]
                        })
                    else:
                        prod_list.append({
                            "codigo": code,
                            "descripcion": f"Cód. {code} (No encontrado)",
                            "unidad": "",
                            "tipo": "DESCONOCIDO",
                            "marca": ""
                        })

                    if bloqueado:
                        continue  # no se prepara: hoy no califica
                    # Sumar a totales del producto
                    resumen_counts[code] = resumen_counts.get(code, 0) + 1

                    # Sumar a desglose por área
                    desglose_areas.setdefault(code, {})
                    desglose_areas[code][area_name] = desglose_areas[code].get(area_name, 0) + 1
                else:
                    prod_list.append(None)

            detalles.append({
                "empleado_id": asig.get("empleado_id"),
                "empleado_nombre": asig.get("empleado_nombre") or "Sin Nombre",
                "empleado_rut": asig.get("empleado_rut") or "Sin RUT",
                "empleado_cargo": asig.get("empleado_cargo") or "Sin Cargo",
                "area": area_name,
                "area_id": asig.get("area_id_actual"),
                "productos": prod_list,
                "observaciones": asig.get("observaciones") or "",
                "entregado": bool(asig.get("entregado", 0)),
                "fecha_entrega": asig.get("fecha_entrega"),
                "usuario_entrega_nombre": asig.get("usuario_entrega_nombre"),
                "updated_at": asig.get("updated_at"),
                "bloqueado": bloqueado,
                "motivo_bloqueo": ev["motivo"] if bloqueado else None,
                "fuera_de_plazo": bool(asig.get("entregado")) and E.fuera_de_plazo(entrega, asig.get("fecha_entrega"))
            })

        # Armar lista ordenada de resumen
        resumen = []
        for code, total in resumen_counts.items():
            prod = prod_map.get(code)
            desglose = desglose_areas.get(code, {})
            # Formatear el desglose como lista de objetos para que sea fácil de mapear en frontend
            desglose_list = [{"area": k, "cantidad": v} for k, v in desglose.items()]

            if prod:
                resumen.append({
                    "codigo": prod["codigo"],
                    "descripcion": prod["descripcion"],
                    "unidad": prod["unidad"],
                    "tipo": prod["tipo"],
                    "marca": prod["marca"],
                    "cantidad_total": total,
                    "desglose_areas": desglose_list
                })
            else:
                resumen.append({
                    "codigo": code,
                    "descripcion": f"Código {code} (No encontrado)",
                    "unidad": "",
                    "tipo": "DESCONOCIDO",
                    "marca": "",
                    "cantidad_total": total,
                    "desglose_areas": desglose_list
                })

        resumen.sort(key=lambda x: x["descripcion"])

        return {
            "resumen": resumen,
            "detalles": detalles,
            "bloqueados": bloqueados,
            "entrega": entrega
        }

    async def marcar_entrega_producto(
        self, empleado_id: int, mes: int, anio: int, entregado: bool, usuario_entrega_id: int
    ) -> Tuple[bool, str]:
        """
        Registra la entrega física del beneficio a un empleado en base de datos.
        """
        # Verificar que ya exista una asignación guardada
        asig = await self.repo.get_asignacion_empleado(empleado_id, mes, anio)
        if not asig:
            return False, "No se puede marcar la entrega porque el empleado no tiene productos asignados para este periodo."
        if bool(entregado) != bool(asig.get("entregado")):
            # Cuándo se entrega (parte 2): antes de empezar no se registra; cerrada, si quien no retiró lo pierde, ya no
            # se registra ni se deshace. Sin reglas o sin días de entrega, como antes.
            from backend.services import productos_4_entregas as E
            reglas, ahora = await self._reglas_entrega(), self._ahora()
            ent = await self.entrega_del_mes(mes, anio, reglas=reglas, ahora=ahora)
            motivo = E.motivo_no_marca(ent["nombre"], ent, reglas, ahora, bool(entregado)) if ent else None
            if motivo:
                return False, motivo
        if entregado and not asig.get("entregado"):
            # Quien pidió y después faltó queda bloqueado: no se entrega (dueño, 04-12-2026). Quien se dio de baja no
            # está en la planilla de activos y se entrega como antes.
            evaluada = await self.evaluar_beneficio_empleados(mes, anio, empleado_id=empleado_id)
            if evaluada and not evaluada[0]["califica"]:
                return False, f"No se puede entregar: no califica para 4 Productos este mes. {evaluada[0]['motivo']}"

        success = await self.repo.update_delivery_status(
            empleado_id=empleado_id,
            mes=mes,
            anio=anio,
            entregado=entregado,
            usuario_entrega_id=usuario_entrega_id
        )

        if success:
            msg = "Entrega registrada exitosamente." if entregado else "Entrega revertida a pendiente."
            return True, msg
        else:
            return False, "Error al actualizar el estado de entrega en la base de datos."

    async def get_period_status(self, mes: int, anio: int) -> Dict[str, Any]:
        """
        Determina el estado del periodo actual para la asignacion de 4 productos:
        - 'closed': Si el periodo actual ya fue cerrado.
        - 'blocked_previous': Si el periodo anterior tiene asignaciones y no esta cerrado.
        - 'open': Si esta abierto y se puede operar.
        Con ciclo programado (04-12-2026) el estado sale solo de sus fechas: 'not_started' antes del primer día, 'open'
        hasta el último y 'closed' después (se cierra solo; no se cierra ni reabre a mano). Desde el primer ciclo, un mes
        sin el suyo queda 'sin_ciclo'.
        """
        from backend.services import productos_4_ciclos as C
        ciclos = await self._ciclos()
        v = await self.ventana_del_mes(mes, anio, ciclos)
        base = {"mes": mes, "anio": anio, "origen": v["origen"], "fecha_inicio": v["inicio"], "fecha_fin": v["fin"],
                "cierre_automatico": v["origen"] == "ciclo",
                # Cuándo se entrega lo de este mes y qué mes se está entregando hoy (parte 2)
                "entrega": await self.entrega_del_mes(mes, anio, ciclos), "entrega_de_hoy": await self.entrega_de_hoy(ciclos)}
        if v["origen"] == "sin_ciclo":
            return dict(base, status="sin_ciclo", mensaje=f"{C.nombre_mes(mes, anio)} todavía no tiene su ciclo: se programa en la pestaña Calendario.")
        if v["origen"] == "ciclo":
            e = C.estado(v, self._hoy())
            if e == "por_empezar":
                return dict(base, status="not_started", mensaje=f"El ciclo de {C.nombre_mes(mes, anio)} empieza el {C.ddmmaaaa(v['inicio'])}: desde ese día se puede pedir.")
            if e == "cerrado":
                return dict(base, status="closed", mensaje=f"El ciclo de {C.nombre_mes(mes, anio)} terminó el {C.ddmmaaaa(v['fin'])}: la elección se cerró sola.")
            return dict(base, status="open", mensaje=f"Se puede pedir hasta el {C.ddmmaaaa(v['fin'])}; ese día, al terminar, la elección se cierra sola.")

        # Sin ciclos (meses antes del primero): como antes, con el período de cierre y el cierre a mano
        # 1. ¿Está el periodo actual cerrado?
        is_closed = await self.repo.is_period_closed(mes, anio)
        if is_closed:
            return dict(base, status="closed", mensaje=f"El período {anio}-{mes:02d} se encuentra cerrado para asignación.")

        # 2. Calcular periodo anterior
        prev_mes = mes - 1
        prev_anio = anio
        if prev_mes == 0:
            prev_mes = 12
            prev_anio = anio - 1

        # 3. ¿Tiene asignaciones el periodo anterior?
        prev_has_asig = await self.repo.has_assignments_in_period(prev_mes, prev_anio)
        if prev_has_asig:
            # Si tiene asignaciones, ¿está cerrado?
            prev_closed = await self.repo.is_period_closed(prev_mes, prev_anio)
            if not prev_closed:
                return dict(base, status="blocked_previous", prev_mes=prev_mes, prev_anio=prev_anio,
                            mensaje=f"No se pueden realizar asignaciones en {anio}-{mes:02d} hasta que el período anterior ({prev_anio}-{prev_mes:02d}) esté CERRADO.")

        # 4. De lo contrario, está abierto
        return dict(base, status="open", mensaje="El período está abierto.")

    async def _se_cierra_solo(self, mes: int, anio: int) -> Optional[str]:
        from backend.services import productos_4_ciclos as C
        v = await self.ventana_del_mes(mes, anio)
        if v["origen"] == "cierre":
            return None
        if v["origen"] == "ciclo":
            return f"{C.nombre_mes(mes, anio)} tiene su ciclo programado: la elección se cierra sola al terminar el {C.ddmmaaaa(v['fin'])}."
        return f"{C.nombre_mes(mes, anio)} se mide con los ciclos programados en la pestaña Calendario: no se cierra a mano."

    async def cerrar_periodo(self, mes: int, anio: int, usuario_id: int) -> Tuple[bool, str]:
        solo = await self._se_cierra_solo(mes, anio)
        if solo:
            return False, solo
        is_closed = await self.repo.is_period_closed(mes, anio)
        if is_closed:
            return False, f"El período {anio}-{mes:02d} ya está cerrado."
            
        success = await self.repo.close_period(mes, anio, usuario_id)
        if success:
            return True, f"Período {anio}-{mes:02d} cerrado exitosamente."
        else:
            return False, "Error al guardar el cierre del período en la base de datos."

    async def reabrir_periodo(self, mes: int, anio: int) -> Tuple[bool, str]:
        solo = await self._se_cierra_solo(mes, anio)
        if solo:
            return False, solo
        is_closed = await self.repo.is_period_closed(mes, anio)
        if not is_closed:
            return False, f"El período {anio}-{mes:02d} ya está abierto."
            
        success = await self.repo.reopen_period(mes, anio)
        if success:
            return True, f"Período {anio}-{mes:02d} reabierto exitosamente."
        else:
            return False, "Error al reabrir el período en la base de datos."

