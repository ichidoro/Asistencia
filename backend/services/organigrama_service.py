"""Organigrama (02-12-2026): lo que hace el módulo. Las reglas puras están en organigrama_arbol.py.

El servidor hace cumplir las reglas (no solo la pantalla): un cargo no puede terminar dependiendo de sí mismo, la
empresa tiene que existir, solo se quita un cuadro sin subordinados y cada cambio queda registrado con quién lo hizo y
cuándo, en el organigrama y en la auditoría general.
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
from backend.services.organigrama_arbol import armar_vista, etiqueta_horario, forma_circulo, resolver_semilla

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
        await self.repo.init_tables()
        if await self.repo.ya_tiene_datos() or not SEMILLA.exists():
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
                        c, padre_id=padre_id, empresa_id=ids_empresa.get(c.get("empresa")), orden=orden))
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
        v["empresas"] = await self.repo.get_empresas()
        v["fecha"] = _ahora().strftime("%d-%m-%Y")
        return v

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
        """Agrega al organigrama un cargo (de un área) que tiene personas y no estaba."""
        cargo_id, area_id = datos.get("cargo_id"), datos.get("area_id")
        if not cargo_id:
            raise OrganigramaError("Falta el cargo.")
        if any(c["cargo_id"] == cargo_id and c["area_id"] == area_id for c in await self.repo.get_cuadros()):
            raise OrganigramaError("Ese cargo de esa área ya está en el organigrama.")
        padre_id = datos.get("padre_id")
        jefe = await self._validar_jefe(None, padre_id)
        compartido = bool(datos.get("compartido"))
        empresa_id = None if compartido else datos.get("empresa_id")
        await self._validar_empresa(empresa_id, compartido)
        titulo = str(datos.get("titulo") or "").strip()
        if not titulo:
            raise OrganigramaError("Falta el nombre del cuadro.")
        hermanos = [c for c in await self.repo.get_cuadros() if c["padre_id"] == padre_id]
        nuevo = await self.repo.insertar_cuadro({"cargo_id": cargo_id, "area_id": area_id, "titulo": titulo, "padre_id": padre_id,
                                                 "empresa_id": empresa_id, "compartido": compartido, "orden": len(hermanos)})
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
        if "titulo" in datos:
            titulo = str(datos["titulo"] or "").strip()
            if not titulo:
                raise OrganigramaError("El nombre del cuadro no puede quedar vacío.")
            if titulo != c["titulo"]:
                campos["titulo"] = titulo
                partes.append(f"nombre «{c['titulo']}» → «{titulo}»")
        if "dotacion_planificada" in datos:
            d = datos["dotacion_planificada"]
            d = None if d in (None, "") else int(d)
            if d is not None and d < 0:
                raise OrganigramaError("La dotación planificada no puede ser negativa.")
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

    async def mover(self, cuadro_id: int, direccion: int, usuario_id: Optional[int], usuario: str) -> None:
        """Cambia el lugar del cuadro entre los que dependen del mismo jefe (antes o después)."""
        c = await self._cuadro(cuadro_id)
        hermanos = [x for x in await self.repo.get_cuadros() if x["padre_id"] == c["padre_id"]]
        hermanos.sort(key=lambda x: (x["orden"], x["id"]))
        i = next(k for k, x in enumerate(hermanos) if x["id"] == cuadro_id)
        j = i + (1 if direccion > 0 else -1)
        if j < 0 or j >= len(hermanos):
            return
        hermanos[i], hermanos[j] = hermanos[j], hermanos[i]
        ahora = _ahora().strftime("%Y-%m-%d %H:%M:%S")
        async with self.db.transaction():
            for k, x in enumerate(hermanos):
                if x["orden"] != k:
                    await self.repo.actualizar_cuadro(x["id"], {"orden": k}, ahora)
            await self._registrar(cuadro_id, c["titulo"], f"Movido {'después de' if direccion > 0 else 'antes de'} «{hermanos[i]['titulo']}».",
                                  usuario_id, usuario)

    async def quitar(self, cuadro_id: int, usuario_id: Optional[int], usuario: str) -> None:
        c = await self._cuadro(cuadro_id)
        if any(x["padre_id"] == cuadro_id for x in await self.repo.get_cuadros()):
            raise OrganigramaError("Tiene cargos que dependen de él: cámbielos de jefe antes de quitarlo.")
        await self.repo.borrar_cuadro(cuadro_id)
        await self._registrar(cuadro_id, c["titulo"], "Quitado del organigrama (sus personas vuelven a «fuera del organigrama»).",
                              usuario_id, usuario)
