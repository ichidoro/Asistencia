"""Organigrama (02-12-2026): lo que hace el módulo. Las reglas puras están en organigrama_arbol.py.

El servidor hace cumplir las reglas (no solo la pantalla): un cargo no puede terminar dependiendo de sí mismo, la
empresa, el cargo y el área tienen que existir, y cada cambio queda registrado con quién lo hizo y cuándo, en el
organigrama y en la auditoría general. Desde el 03-12-2026 la pantalla es como el ejemplo de la persona dueña: cada
cuadro queda donde lo dejaron en el lienzo, «Auto-alinear» ordena todo por niveles y al eliminar un cargo los que
dependían de él pasan a su jefe.
"""
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from loguru import logger

from backend.core.config import settings
from backend.core.database import Database
from backend.repositories.organigrama import OrganigramaRepository
from backend.repositories.seguridad import SeguridadRepository
from backend.services.organigrama_arbol import (TONOS, armar_vista, disponer, etiqueta_horario, forma_circulo, posiciones,
                                                 resolver_semilla)

SEMILLA = Path(__file__).resolve().parents[1] / "data" / "organigrama_inicial.json"
CAMBIOS_EN_FICHA = 20  # cuántos cambios se muestran en la ficha de un cuadro


class OrganigramaError(ValueError):
    """Un pedido que no se puede hacer (el texto va tal cual a la pantalla)."""


def _ahora() -> datetime:
    return datetime.now(ZoneInfo(settings.TIMEZONE)).replace(tzinfo=None)


def _texto_lista(v: Any) -> List[str]:
    if isinstance(v, str):
        v = v.splitlines()
    return [str(x).strip() for x in (v or []) if str(x).strip()]


class OrganigramaService:
    def __init__(self, db: Database):
        self.db = db
        self.repo = OrganigramaRepository(db)

    # ── Arranque: tablas y, la primera vez, la carga inicial ──
    async def preparar(self) -> None:
        agregadas = await self.repo.init_tables()
        if not SEMILLA.exists():
            return
        if await self.repo.ya_tiene_datos():
            if "tono" in agregadas:  # una sola vez: los cuadros de la carga inicial toman el color del ejemplo
                semilla = json.loads(SEMILLA.read_text(encoding="utf-8"))
                ref = await self.repo.get_cargos_y_areas()
                listos, _ = resolver_semilla(semilla, ref["cargos"], ref["alias_cargos"], ref["areas"], ref["alias_areas"])
                for c in listos:
                    if c.get("tono") in TONOS:
                        await self.repo.poner_tono_si_falta(c["cargo_id"], c["area_id"], c["tono"])
                logger.info("✨ [Organigrama] Colores del ejemplo puestos en los cuadros de la carga inicial")
            return
        semilla = json.loads(SEMILLA.read_text(encoding="utf-8"))
        ref = await self.repo.get_cargos_y_areas()
        listos, faltan = resolver_semilla(semilla, ref["cargos"], ref["alias_cargos"], ref["areas"], ref["alias_areas"])
        for f in faltan:
            logger.warning(f"[Organigrama] Carga inicial: {f}")
        async with self.db.transaction():
            ids_empresa = {}
            existentes = {e["nombre"]: e["id"] for e in await self.repo.get_empresas()}
            for i, nombre in enumerate(semilla.get("empresas", [])):
                ids_empresa[nombre] = existentes.get(nombre) or await self.repo.insertar_empresa(nombre, i)
            ids, hermanos = {}, {}
            pendientes = list(listos)
            # Los jefes primero, para tener su id al guardar a sus subordinados
            while pendientes:
                avance = False
                for c in list(pendientes):
                    if c.get("padre") and c["padre"] not in ids:
                        continue
                    padre_id = ids.get(c.get("padre"))
                    orden = hermanos.get(padre_id, 0)
                    hermanos[padre_id] = orden + 1
                    ids[c["clave"]] = await self.repo.insertar_cuadro(dict(
                        c, padre_id=padre_id, empresa_id=ids_empresa.get(c.get("empresa")), orden=orden,
                        tono=c.get("tono") if c.get("tono") in TONOS else None))
                    pendientes.remove(c)
                    avance = True
                if not avance:  # jefe que no está: el cuadro queda arriba, sin jefe
                    for c in pendientes:
                        c["padre"] = None
            if ids:  # sin nada enganchado no se marca: el próximo arranque lo vuelve a intentar
                await self.repo.insertar_cambio(None, "Organigrama", f"Carga inicial: {len(ids)} cuadros del ejemplo.",
                                                None, "Sistema", _ahora().strftime("%Y-%m-%d %H:%M:%S"))
        logger.info(f"✨ [Organigrama] Carga inicial: {len(ids)} cuadros, {len(faltan)} sin enganchar")

    # ── Lectura ──
    async def vista(self, areas_visibles: Optional[List[str]]) -> Dict[str, Any]:
        cuadros = await self.repo.get_cuadros()
        hoy = _ahora().strftime("%Y-%m-%d")
        vigentes: Dict[int, Dict[str, Any]] = {}
        for h in await self.repo.get_horarios_vigentes(hoy):
            previo = vigentes.get(h["empleado_id"])
            if previo is None or str(h["fecha_inicio"]) > str(previo["fecha_inicio"]):
                vigentes[h["empleado_id"]] = h
        personas = []
        for p in await self.repo.get_personas_activas():
            h = vigentes.get(p["id"]) or {}
            personas.append(dict(p, horario=etiqueta_horario(h.get("nombre"), h.get("tipo_programacion"),
                                                             h.get("meta_horas_semanales"), bool(p.get("art22")))))
        v = armar_vista(cuadros, personas, set(areas_visibles) if areas_visibles is not None else None)
        lugar = posiciones(cuadros)
        for c in v["cuadros"]:
            c["x"], c["y"] = lugar[c["id"]]
        ref = await self.repo.get_cargos_y_areas()
        v["cargos"] = sorted(ref["cargos"], key=lambda c: str(c["nombre"] or ""))
        v["areas"] = sorted(ref["areas"], key=lambda a: str(a["nombre"] or ""))
        v["tonos"] = list(TONOS)
        v["empresas"] = await self.repo.get_empresas()
        v["fecha"] = _ahora().strftime("%d-%m-%Y")
        return v

    async def aviso(self) -> Dict[str, int]:
        """Para la campana: cuántos cargos (con su área) tienen personas activas sin cuadro, y cuántas personas son.
        Sale del mismo reparto que la pantalla, así la campana y la tarjeta «Fuera del organigrama» dicen lo mismo.
        Solo números: los nombres no salen de aquí."""
        fuera = armar_vista(await self.repo.get_cuadros(), await self.repo.get_personas_activas(), None)["fuera"]
        return {"cargos": len(fuera), "personas": sum(len(f["personas"]) for f in fuera)}

    async def cambios(self, cuadro_id: int) -> List[Dict[str, Any]]:
        return await self.repo.get_cambios(cuadro_id, CAMBIOS_EN_FICHA)

    # ── Cambios ──
    async def _registrar(self, cuadro_id: Optional[int], titulo: str, detalle: str, usuario_id: Optional[int], usuario: str) -> None:
        await self.repo.insertar_cambio(cuadro_id, titulo, detalle, usuario_id, usuario, _ahora().strftime("%Y-%m-%d %H:%M:%S"))
        await SeguridadRepository(self.db).log_auditoria(usuario_id, usuario, "ORGANIGRAMA", "Organigrama", f"{titulo}: {detalle}")

    async def _cuadro(self, cuadro_id: int) -> Dict[str, Any]:
        c = await self.repo.get_cuadro(cuadro_id)
        if not c:
            raise OrganigramaError("Ese cuadro ya no está en el organigrama. Actualice la pantalla.")
        return c

    async def _validar_empresa(self, empresa_id: Optional[int], compartido: bool) -> None:
        if compartido:
            return
        if empresa_id is None or empresa_id not in {e["id"] for e in await self.repo.get_empresas()}:
            raise OrganigramaError("Elija a qué empresa atiende el cargo, o «Ambas».")

    async def _validar_cargo_area(self, cargo_id: Optional[int], area_id: Optional[int], cuadro_id: Optional[int]) -> None:
        ref = await self.repo.get_cargos_y_areas()
        if cargo_id not in {c["id"] for c in ref["cargos"]}:
            raise OrganigramaError("Ese cargo no existe en el sistema. Actualice la pantalla.")
        if area_id is not None and area_id not in {a["id"] for a in ref["areas"]}:
            raise OrganigramaError("Esa área no existe en el sistema. Actualice la pantalla.")
        if any(c["cargo_id"] == cargo_id and c["area_id"] == area_id and c["id"] != cuadro_id for c in await self.repo.get_cuadros()):
            raise OrganigramaError("Ese cargo de esa área ya está en el organigrama.")

    @staticmethod
    def _validar_tono(tono: Any) -> Optional[str]:
        if tono in (None, ""):
            return None
        if tono not in TONOS:
            raise OrganigramaError("Ese color no está en la lista.")
        return tono

    @staticmethod
    def _dotacion(d: Any) -> Optional[int]:
        d = None if d in (None, "") else int(d)
        if d is not None and d < 0:
            raise OrganigramaError("La dotación planificada no puede ser negativa.")
        return d

    async def _validar_jefe(self, cuadro_id: Optional[int], padre_id: Optional[int]) -> Optional[str]:
        if padre_id is None:
            return None
        todos = await self.repo.get_cuadros()
        jefe = next((c for c in todos if c["id"] == padre_id), None)
        if not jefe:
            raise OrganigramaError("El jefe elegido ya no está en el organigrama. Actualice la pantalla.")
        if cuadro_id is not None and forma_circulo({c["id"]: c["padre_id"] for c in todos}, cuadro_id, padre_id):
            raise OrganigramaError("Así un cargo terminaría dependiendo de sí mismo. Elija otro jefe.")
        return jefe["titulo"]

    async def ubicar(self, datos: Dict[str, Any], usuario_id: Optional[int], usuario: str) -> int:
        """«Agregar nuevo cargo»: un cargo del sistema en un área (tenga o no personas), con su ficha. Queda una fila más
        abajo que su jefe, en el primer lugar libre."""
        cargo_id, area_id = datos.get("cargo_id"), datos.get("area_id")
        if not cargo_id:
            raise OrganigramaError("Falta el cargo.")
        await self._validar_cargo_area(cargo_id, area_id, None)
        padre_id = datos.get("padre_id")
        jefe = await self._validar_jefe(None, padre_id)
        compartido = bool(datos.get("compartido"))
        empresa_id = None if compartido else datos.get("empresa_id")
        await self._validar_empresa(empresa_id, compartido)
        titulo = str(datos.get("titulo") or "").strip()
        if not titulo:
            raise OrganigramaError("Falta el nombre del cuadro.")
        tono = self._validar_tono(datos.get("tono"))
        dotacion = self._dotacion(datos.get("dotacion_planificada"))
        todos = await self.repo.get_cuadros()
        hermanos = [c for c in todos if c["padre_id"] == padre_id]
        async with self.db.transaction():
            if any(c.get("pos_x") is None for c in todos):  # que los demás no se muevan al aparecer uno nuevo
                await self.repo.guardar_posiciones(posiciones(todos))
            nuevo = await self.repo.insertar_cuadro({
                "cargo_id": cargo_id, "area_id": area_id, "titulo": titulo, "padre_id": padre_id, "empresa_id": empresa_id,
                "compartido": compartido, "orden": len(hermanos), "dotacion_planificada": dotacion, "tono": tono,
                "mision": str(datos.get("mision") or "").strip(), "funciones": _texto_lista(datos.get("funciones")),
                "requisitos": str(datos.get("requisitos") or "").strip(), "seguridad": str(datos.get("seguridad") or "").strip(),
                "indicadores": _texto_lista(datos.get("indicadores"))})
            lugar = posiciones(await self.repo.get_cuadros())[nuevo]
            await self.repo.guardar_posiciones({nuevo: lugar})
            await self._registrar(nuevo, titulo, f"Agregado al organigrama: depende de «{jefe or 'nadie'}».", usuario_id, usuario)
        return nuevo

    async def actualizar(self, cuadro_id: int, datos: Dict[str, Any], usuario_id: Optional[int], usuario: str) -> None:
        c = await self._cuadro(cuadro_id)
        campos, partes = {}, []
        if "padre_id" in datos and datos["padre_id"] != c["padre_id"]:
            jefe = await self._validar_jefe(cuadro_id, datos["padre_id"])
            hermanos = [x for x in await self.repo.get_cuadros() if x["padre_id"] == datos["padre_id"]]
            campos.update(padre_id=datos["padre_id"], orden=len(hermanos), dependencia_por_confirmar=False)
            partes.append(f"ahora depende de «{jefe or 'nadie'}»")
        if "compartido" in datos or "empresa_id" in datos:
            compartido = bool(datos.get("compartido", c["compartido"]))
            empresa_id = None if compartido else datos.get("empresa_id", c["empresa_id"])
            if compartido != c["compartido"] or empresa_id != c["empresa_id"]:
                await self._validar_empresa(empresa_id, compartido)
                campos.update(compartido=compartido, empresa_id=empresa_id, empresa_por_confirmar=False)
                nombre = "ambas empresas" if compartido else next(
                    (e["nombre"] for e in await self.repo.get_empresas() if e["id"] == empresa_id), "")
                partes.append(f"atiende a {nombre}")
        if "area_id" in datos and datos["area_id"] != c["area_id"]:
            await self._validar_cargo_area(c["cargo_id"], datos["area_id"], cuadro_id)
            areas = {a["id"]: a["nombre"] for a in (await self.repo.get_cargos_y_areas())["areas"]}
            campos["area_id"] = datos["area_id"]
            partes.append(f"área «{areas.get(c['area_id'], '—')}» → «{areas.get(datos['area_id'], '—')}»")
        if "tono" in datos:
            tono = self._validar_tono(datos["tono"])
            if tono != c.get("tono"):
                campos["tono"] = tono
                partes.append("color de la franja")
        if "titulo" in datos:
            titulo = str(datos["titulo"] or "").strip()
            if not titulo:
                raise OrganigramaError("El nombre del cuadro no puede quedar vacío.")
            if titulo != c["titulo"]:
                campos["titulo"] = titulo
                partes.append(f"nombre «{c['titulo']}» → «{titulo}»")
        if "dotacion_planificada" in datos:
            d = self._dotacion(datos["dotacion_planificada"])
            if d != c["dotacion_planificada"]:
                campos["dotacion_planificada"] = d
                partes.append(f"dotación planificada {c['dotacion_planificada'] if c['dotacion_planificada'] is not None else '—'} → {d if d is not None else '—'}")
        for campo, nombre in (("mision", "misión"), ("requisitos", "requisitos"), ("seguridad", "seguridad")):
            if campo in datos and str(datos[campo] or "").strip() != (c[campo] or ""):
                campos[campo] = str(datos[campo] or "").strip()
                partes.append(f"ficha: {nombre}")
        for campo in ("funciones", "indicadores"):
            if campo in datos and _texto_lista(datos[campo]) != c[campo]:
                campos[campo] = _texto_lista(datos[campo])
                partes.append(f"ficha: {campo}")
        if not campos:
            return
        await self.repo.actualizar_cuadro(cuadro_id, campos, _ahora().strftime("%Y-%m-%d %H:%M:%S"))
        texto = "; ".join(partes)
        await self._registrar(cuadro_id, campos.get("titulo", c["titulo"]), texto[:1].upper() + texto[1:] + ".", usuario_id, usuario)

    async def confirmar(self, cuadro_id: int, que: str, usuario_id: Optional[int], usuario: str) -> None:
        c = await self._cuadro(cuadro_id)
        if que == "dependencia":
            await self.repo.actualizar_cuadro(cuadro_id, {"dependencia_por_confirmar": False}, _ahora().strftime("%Y-%m-%d %H:%M:%S"))
            await self._registrar(cuadro_id, c["titulo"], "Confirmado de quién depende.", usuario_id, usuario)
        elif que == "empresa":
            await self.repo.actualizar_cuadro(cuadro_id, {"empresa_por_confirmar": False}, _ahora().strftime("%Y-%m-%d %H:%M:%S"))
            await self._registrar(cuadro_id, c["titulo"], "Confirmada la empresa.", usuario_id, usuario)
        else:
            raise OrganigramaError("No se sabe qué confirmar.")

    async def guardar_lugares(self, lugares: List[Dict[str, Any]]) -> None:
        """Dónde quedó cada cuadro al soltarlo en el lienzo. Es solo dibujo: no cambia la ficha ni va al historial."""
        todos = await self.repo.get_cuadros()
        ids = {c["id"] for c in todos}
        nuevos: Dict[int, Any] = {}
        for l in lugares:
            try:
                cid, x, y = int(l["id"]), float(l["x"]), float(l["y"])
            except (KeyError, TypeError, ValueError):
                raise OrganigramaError("Lugar mal escrito.")
            if cid not in ids:
                raise OrganigramaError("Ese cuadro ya no está en el organigrama. Actualice la pantalla.")
            if not (x == x and y == y) or abs(x) > 1e6 or abs(y) > 1e6:  # descarta NaN e infinitos
                raise OrganigramaError("Lugar fuera del lienzo.")
            nuevos[cid] = (max(0.0, x), max(0.0, y))
        async with self.db.transaction():
            if any(c.get("pos_x") is None for c in todos):  # la primera vez se guarda también dónde estaban los demás
                await self.repo.guardar_posiciones({k: v for k, v in posiciones(todos).items() if k not in nuevos})
            await self.repo.guardar_posiciones(nuevos)

    async def auto_alinear(self, usuario_id: Optional[int], usuario: str) -> None:
        """Cada nivel en una fila y cada jefe centrado sobre los suyos; entre hermanos se respeta el orden de izquierda a
        derecha en que estaban."""
        todos = await self.repo.get_cuadros()
        lugar = disponer(todos)
        ahora = _ahora().strftime("%Y-%m-%d %H:%M:%S")
        async with self.db.transaction():
            await self.repo.guardar_posiciones(lugar)
            hermanos: Dict[Any, List[int]] = {}
            for cid in sorted(lugar, key=lambda k: lugar[k][0]):
                padre = next(c["padre_id"] for c in todos if c["id"] == cid)
                hermanos.setdefault(padre, []).append(cid)
            orden_actual = {c["id"]: c["orden"] for c in todos}
            for ids in hermanos.values():
                for k, cid in enumerate(ids):
                    if orden_actual.get(cid) != k:
                        await self.repo.actualizar_cuadro(cid, {"orden": k}, ahora)
            await self._registrar(None, "Organigrama", "Jerarquía auto-alineada.", usuario_id, usuario)

    async def quitar(self, cuadro_id: int, usuario_id: Optional[int], usuario: str) -> None:
        """«Eliminar este cargo» (como el ejemplo): los que dependían de él pasan a depender de su jefe. Sus personas
        quedan fuera del organigrama y se pueden volver a agregar."""
        c = await self._cuadro(cuadro_id)
        todos = await self.repo.get_cuadros()
        subs = sorted((x for x in todos if x["padre_id"] == cuadro_id), key=lambda x: (x["orden"], x["id"]))
        jefe = next((x for x in todos if x["id"] == c["padre_id"]), None)
        siguiente = len([x for x in todos if x["padre_id"] == c["padre_id"] and x["id"] != cuadro_id])
        ahora = _ahora().strftime("%Y-%m-%d %H:%M:%S")
        async with self.db.transaction():
            for k, x in enumerate(subs):
                await self.repo.actualizar_cuadro(x["id"], {"padre_id": c["padre_id"], "orden": siguiente + k}, ahora)
                await self._registrar(x["id"], x["titulo"], f"Ahora depende de «{jefe['titulo'] if jefe else 'nadie'}» "
                                      f"(se eliminó «{c['titulo']}»).", usuario_id, usuario)
            await self.repo.borrar_cuadro(cuadro_id)
            await self._registrar(cuadro_id, c["titulo"], "Eliminado del organigrama (sus personas quedan fuera del organigrama)."
                                  + (f" Los {len(subs)} que dependían de él pasan a «{jefe['titulo'] if jefe else 'nadie'}»." if subs else ""),
                                  usuario_id, usuario)
