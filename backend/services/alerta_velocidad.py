"""Alerta en vivo por exceso de velocidad de los camiones.

Lee la «Flota en vivo» de Nexacol (Logística → Ruta GPS, por la integración de gps_nexacol) y avisa por WhatsApp a los chats asignados
cuando un camión reporta más de LIMITE_KMH. Lo dispara cron-alerta-velocidad.sh cada minuto.
"""
import asyncio
import time
from typing import Any, Dict, List

from loguru import logger

from backend.services import gps_nexacol, whatsapp_service
from backend.services.velocidades_choferes import _buscador
from backend.services.whatsapp_resumen import resolver_destino

LIMITE_KMH = 100       # se avisa solo cuando el camión PASA de esta velocidad (101 km/h o más; 100 no avisa), 25-11-2026
LIMITE_MOSTRADO_KMH = 90  # el límite que dicen siempre todos los mensajes y pantallas: 90 km/h, aunque el aviso se dispare recién sobre LIMITE_KMH
EDAD_MAX_MIN = 3       # un reporte más viejo no es "en vivo": su velocidad ya no dice dónde va el camión
GRUPO = "TRADICIONAL"  # por ahora solo se avisa de camiones del grupo Tradicional (el grupo que Nexacol trae de la plataforma de GPS; sin grupo cuenta como otro)
REPETIR_MIN = 15       # mientras siga el exceso, se vuelve a avisar del mismo camión solo pasado este tiempo
PAUSA_ENTRE_ENVIOS_SEG = 1

# shortcut: la memoria de lo ya avisado vive en el proceso; si la app se reinicia en pleno exceso se repite un aviso, y con varios workers cada uno avisaría. Migrar a tabla si se escala.
_avisado: Dict[str, float] = {}


def detectar(flota: List[Dict[str, Any]], limite: float = LIMITE_KMH) -> List[Dict[str, Any]]:
    """Camiones del grupo Tradicional con reporte reciente que PASAN de `limite` (la velocidad que se muestra, redondeada, mayor que el límite), del más rápido al más lento."""
    out = []
    for c in flota:
        u = c.get("ultimo") or {}
        v = u.get("v")
        edad = c.get("edadMin")
        if str(c.get("grupo") or "").strip().upper() != GRUPO or not isinstance(v, (int, float)) or int(round(v)) <= limite or edad is None or edad > EDAD_MAX_MIN or not c.get("patente"):
            continue
        out.append({"patente": c["patente"], "chofer": c.get("chofer") or "", "vel": int(round(v)), "lugar": (u.get("lugar") or "").strip(), "f": str(u.get("f") or "")})
    return sorted(out, key=lambda e: -e["vel"])


def nuevos(excesos: List[Dict[str, Any]], ahora: float, memoria: Dict[str, float] | None = None) -> List[Dict[str, Any]]:
    """Los que aún no se avisaron en los últimos REPETIR_MIN. Un camión que ya bajó del límite se olvida (si vuelve a pasarse, es otro aviso)."""
    mem = _avisado if memoria is None else memoria
    activos = {e["patente"] for e in excesos}
    for p in [p for p in mem if p not in activos and ahora - mem[p] > 60]:
        del mem[p]
    return [e for e in excesos if ahora - mem.get(e["patente"], -1e12) >= REPETIR_MIN * 60]


def armar_mensaje(e: Dict[str, Any], limite: float = LIMITE_MOSTRADO_KMH) -> str:
    hora = e["f"][11:16] if len(e["f"]) >= 16 else ""
    lineas = ["🚨 *ALERTA DE EXCESO DE VELOCIDAD*", "", f"▪ Camión: *{e['patente']}*", f"▪ Chofer: {e['chofer'] or 'sin asignar en Despacho Diario'}",
              f"▪ Velocidad: *{e['vel']} km/h* (límite {int(limite)} km/h)", f"▪ Exceso: *{e['vel'] - int(limite)} km/h* sobre el límite"]
    if hora:
        lineas.append(f"▪ Hora del reporte: {hora}")
    if e["lugar"]:
        lineas.append(f"▪ Ubicación: {e['lugar']}")
    if "estado_chofer" in e:
        lineas.append("▪ Aviso al chofer: " + ("enviado a su WhatsApp" if e.get("destino_chofer") else "no enviado (" + {"sin_chofer": "sin chofer asignado", "ambiguo": "contacto ambiguo", "ninguno": "sin contacto en el teléfono"}.get(e["estado_chofer"], "sin contacto") + ")"))
    lineas += ["", "_Aviso automático de Asistencia Aguacol, según la Flota en vivo de Nexacol._"]
    return "\n".join(lineas)


def armar_mensaje_chofer(e: Dict[str, Any], limite: float = LIMITE_MOSTRADO_KMH) -> str:
    """Lo que recibe el propio chofer en su WhatsApp."""
    nombre = (e["chofer"].split() or [""])[0].capitalize()
    hora = e["f"][11:16] if len(e["f"]) >= 16 else ""
    lineas = ["⚠️ *AVISO DE VELOCIDAD*", "", f"Estimado/a {nombre}," if nombre else "Estimado/a,",
              f"El camión *{e['patente']}* registró *{e['vel']} km/h*" + (f" a las {hora}" if hora else "")
              + f", {e['vel'] - int(limite)} km/h sobre el límite de {int(limite)} km/h."]
    if e["lugar"]:
        lineas.append(f"▪ Ubicación: {e['lugar']}")
    lineas += ["", "Le pedimos reducir la velocidad y conducir con precaución. Su jefatura también recibió este aviso.", "", "_Aviso automático de Asistencia Aguacol._"]
    return "\n".join(lineas)


def contacto_del_chofer(nombre: str, choferes: List[Dict[str, Any]], manuales: Dict[Any, Any], contactos: List[Dict[str, Any]]) -> tuple:
    """El WhatsApp del chofer que Despacho Diario puso en el camión: se calza con la persona de Asistencia y se usa el mismo contacto que en el resumen personal
    (el fijado a mano, o el del teléfono encontrado por nombre). Devuelve (estado, contacto): manual | ok | ambiguo | ninguno | sin_chofer."""
    emp = _buscador(choferes)(nombre) if str(nombre).strip() else None
    if emp is None:
        return "sin_chofer", None
    return resolver_destino(emp.get("nombre") or "", emp.get("apellido_paterno") or "", emp.get("apellido_materno") or "", (manuales or {}).get(int(emp["id"])), contactos)


async def revisar(destinos: List[str], simular: bool = True, choferes: List[Dict[str, Any]] | None = None, manuales: Dict[Any, Any] | None = None) -> Dict[str, Any]:
    """Una pasada: lee la flota; por cada camión nuevo sobre el límite avisa a cada chat de jefatura y, si se le encuentra contacto, al chofer.
    simular=True no envía ni recuerda nada."""
    flota = (await gps_nexacol._get("/api/reports/camiones-gps-flota", {})).get("flota") or []
    excesos = detectar(flota)
    ahora = time.time()
    por_avisar = nuevos(excesos, ahora)
    contactos = await whatsapp_service.contactos() if por_avisar and choferes is not None else []  # no se consulta el teléfono si no hay nada que avisar
    for e in por_avisar:
        e["estado_chofer"], hallado = contacto_del_chofer(e["chofer"], choferes or [], manuales or {}, contactos)
        e["destino_chofer"] = hallado["id"] if hallado else None
    res: Dict[str, Any] = {"simulado": simular, "aviso": "exceso_velocidad", "limite": LIMITE_MOSTRADO_KMH, "sobre_limite": len(excesos), "a_avisar": len(por_avisar),
                           "vista_previa": [{"patente": e["patente"], "chofer": e["chofer"], "chofer_recibe": e["destino_chofer"] is not None, "estado_chofer": e["estado_chofer"],
                                             "mensaje_jefatura": armar_mensaje(e), "mensaje_chofer": armar_mensaje_chofer(e)} for e in por_avisar[:2]]}
    if simular:
        return res
    enviados = fallidos = choferes_avisados = 0
    for e in por_avisar:
        ok = False
        if e["destino_chofer"] and await whatsapp_service.enviar(e["destino_chofer"], armar_mensaje_chofer(e)):
            choferes_avisados += 1
            ok = True
        for d in destinos:
            if await whatsapp_service.enviar(d, armar_mensaje(e)):
                enviados += 1
                ok = True
            else:
                fallidos += 1
        if ok:
            _avisado[e["patente"]] = ahora  # si nadie lo recibió se reintenta en la próxima pasada
        await asyncio.sleep(PAUSA_ENTRE_ENVIOS_SEG)
    if por_avisar:
        logger.info(f"Alerta de velocidad: {len(por_avisar)} camión(es), {enviados} a jefatura, {choferes_avisados} a choferes, {fallidos} fallidos")
    res.update(enviados=enviados, fallidos=fallidos, choferes_avisados=choferes_avisados)
    return res


# ── Caída de Nexacol (29-11-2026) ──
# Si Nexacol no responde, la alerta no puede ver la flota. En vez de un error por minuto en los registros, se deja una línea al
# empezar la caída y, si dura más que el ajuste AJUSTE_CAIDA (minutos, en Configuración), se avisa una vez a los chats de la
# alerta que está detenida, y otra vez cuando vuelve. El estado se guarda en la base: un reinicio de la app no repite el aviso.
AJUSTE_CAIDA = "gps_aviso_caida_minutos"
SEMILLA_CAIDA = (AJUSTE_CAIDA, "10", "Minutos seguidos sin respuesta de Nexacol antes de avisar por WhatsApp, a los chats de la alerta de velocidad, que la alerta está detenida; también se avisa cuando vuelve (0 = no avisar)")
ESTADO_CAIDA = "velocidad_nexacol"


def minutos_caida(filas: List[Dict[str, Any]]) -> int:
    """El ajuste en minutos enteros; vacío, inválido o negativo = 0 (no se avisa)."""
    for f in filas or []:
        try:
            return max(0, int(float(str(f.get("valor")).replace(",", "."))))
        except (TypeError, ValueError):
            return 0
    return 0


def paso_caida(estado: Dict[str, Any] | None, ok: bool, ahora: float, umbral_min: int) -> tuple:
    """Un paso del estado de la caída. Devuelve (accion, estado_nuevo, primera): accion = 'caida' | 'vuelta' | None;
    primera = True en el primer minuto sin respuesta. 'caida' se pide mientras no se haya logrado avisar."""
    est = dict(estado or {})
    if ok:
        if est.get("desde") is None:
            return None, {}, False
        return ("vuelta" if est.get("avisada") else None), {"desde": est["desde"], "hasta": ahora}, False
    primera = est.get("desde") is None
    if primera:
        est = {"desde": ahora, "avisada": False}
    if umbral_min > 0 and not est.get("avisada") and ahora - est["desde"] >= umbral_min * 60:
        return "caida", est, primera
    return None, est, primera


def _hora(ts: float, tz: str) -> str:
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.fromtimestamp(ts, ZoneInfo(tz)).strftime("%H:%M del %d-%m")


def mensaje_caida(desde: float, tz: str) -> str:
    return "\n".join(["⚠️ *ALERTA DE VELOCIDAD DETENIDA*", "",
                      f"Asistencia no logra leer el GPS de los camiones en Nexacol desde las {_hora(desde, tz)}. Mientras siga así no llegarán avisos de exceso de velocidad.",
                      "", "Se avisará aquí cuando vuelva a funcionar.", "", "_Aviso automático de Asistencia Aguacol._"])


def mensaje_vuelta(desde: float, hasta: float, tz: str) -> str:
    return "\n".join(["✅ *ALERTA DE VELOCIDAD FUNCIONANDO*", "",
                      f"Nexacol volvió a responder. La alerta estuvo detenida desde las {_hora(desde, tz)} hasta las {_hora(hasta, tz)}.",
                      "", "_Aviso automático de Asistencia Aguacol._"])


async def registrar_nexacol(repo: Any, destinos: List[str], ok: bool, detalle: str, umbral_min: int, tz: str, ahora: float | None = None) -> Dict[str, Any]:
    """Actualiza el estado de la caída tras una pasada y, si toca, avisa a los chats. Devuelve lo que pasó (para la respuesta del cron)."""
    ahora = time.time() if ahora is None else ahora
    accion, nuevo, primera = paso_caida(await repo.leer_estado(ESTADO_CAIDA), ok, ahora, umbral_min)
    res: Dict[str, Any] = {}
    if accion:
        texto = mensaje_caida(nuevo["desde"], tz) if accion == "caida" else mensaje_vuelta(nuevo["desde"], nuevo["hasta"], tz)
        enviados = 0
        for d in destinos:
            if await whatsapp_service.enviar(d, texto):
                enviados += 1
        res["aviso_" + accion] = enviados
        if accion == "caida" and enviados:
            nuevo["avisada"] = True  # si no llegó a nadie, se reintenta en la próxima pasada
        logger.warning(f"Alerta de velocidad: aviso de {'caída' if accion == 'caida' else 'vuelta'} de Nexacol a {enviados} de {len(destinos)} chat(s)")
    if not ok and primera:
        logger.warning(f"Alerta de velocidad detenida: Nexacol no responde ({detalle})")
    if ok and nuevo.get("hasta") is not None:
        logger.info(f"Alerta de velocidad: Nexacol volvió a responder (detenida {round((nuevo['hasta'] - nuevo['desde']) / 60)} min)")
        nuevo = {}
    await repo.fijar_estado(ESTADO_CAIDA, nuevo)
    if not ok:
        res.update(nexacol="sin_respuesta", detalle=detalle, desde=_hora(nuevo["desde"], tz),
                   repetido=not primera and not accion)  # el cron no registra los minutos repetidos
    return res
