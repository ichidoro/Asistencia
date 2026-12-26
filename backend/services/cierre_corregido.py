"""El cierre corregido: qué cambió, persona por persona, entre el cierre que se reabrió y el nuevo.

Decisión de la persona dueña (26-12-2026): si un cierre salió mal, se reabre, se corrige y se vuelve a cerrar; el informe
completo va otra vez a los mismos destinatarios, titulado «Corregido», dice a cuál reemplaza y muestra el antes y el ahora.
Solo se compara lo que se carga en remuneraciones (horas extra a pagar, horas a descontar, ausencias, jornadas extra, bonos).
"""
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from backend.core.config import settings
from backend.services.informe_cierre_pdf import AUS, CLASES_DIA, nombre_clase, nombres_justif, pesos


def hora_local(utc: Any) -> str:
    """«26-12-2026 11:24» desde la hora de la base, que se guarda en UTC."""
    try:
        m = utc if isinstance(utc, datetime) else datetime.fromisoformat(str(utc).replace('Z', '+00:00'))
    except (TypeError, ValueError):
        return ''
    if m.tzinfo is None:
        m = m.replace(tzinfo=timezone.utc)
    return m.astimezone(ZoneInfo(settings.TIMEZONE)).strftime('%d-%m-%Y %H:%M')


def _texto(fmt: str, v: Any) -> str:
    if fmt == 'h':
        t = int(round(v or 0))
        return f'{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}'
    return pesos(v) if fmt == 'm' else str(int(v or 0))


def cifras_persona(p: Dict[str, Any], nombres: Dict[str, str]) -> Dict[str, List[Any]]:
    """Lo que se carga de una persona del informe: {clave: [texto, formato, valor]}, sin los ceros.
    Formatos: 'h' segundos, 'n' cantidad, 'm' pesos."""
    out = {'pagar': ['Horas extra a pagar', 'h', p.get('pagar') or 0], 'descontar': ['Horas a descontar', 'h', p.get('descontar') or 0]}
    for c in CLASES_DIA:
        out[c] = [f'{nombre_clase(c, nombres)} (días)', 'n', p.get(c) or 0]
    for cod, n in (p.get('aus') or {}).items():
        out[AUS + cod] = [f'{nombre_clase(AUS + cod, nombres)} (días)', 'n', n]
    out['jextra'] = ['Jornadas extra', 'n', p.get('jextra') or 0]
    for b, m in (p.get('bonos') or {}).items():
        out['bono:' + b] = [b, 'm', m or 0]
        d = ((p.get('bonos_det') or {}).get(b) or {}).get('descuento') or 0
        out['desc:' + b] = [f'{b}: a descontar por productos', 'm', d]
    return {k: v for k, v in out.items() if v[2]}


def foto(personas: List[Dict[str, Any]], justif: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Las personas del informe con lo que se carga de cada una: {id: {nombre, rut, tipo, cifras}}."""
    nombres = nombres_justif(justif)
    return {str(p['emp_id']): {'nombre': p['nombre'], 'rut': p.get('rut') or '', 'tipo': p['tipo'],
                               'cifras': cifras_persona(p, nombres)} for p in personas}


def comparar(antes: Dict[str, Any], ahora: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Quién cambió: [{nombre, rut, tipo, nota, cambios: [{t, antes, ahora}]}], por nombre."""
    out = []
    for eid in set(antes) | set(ahora):
        a, b = antes.get(eid), ahora.get(eid)
        ca, cb = (a or {}).get('cifras') or {}, (b or {}).get('cifras') or {}
        cambios = []
        for k in list(cb) + [k for k in ca if k not in cb]:
            t, fmt, _ = cb.get(k) or ca[k]
            va, vb = (ca.get(k) or (0, 0, 0))[2], (cb.get(k) or (0, 0, 0))[2]
            if _texto(fmt, va) != _texto(fmt, vb):
                cambios.append({'t': t, 'antes': _texto(fmt, va), 'ahora': _texto(fmt, vb)})
        nota = 'No estaba en el informe anterior' if a is None else ('Ya no está en el informe' if b is None else '')
        if cambios or nota:
            q = b or a
            out.append({'nombre': q['nombre'], 'rut': q.get('rut') or '', 'tipo': q['tipo'], 'nota': nota, 'cambios': cambios})
    return sorted(out, key=lambda x: x['nombre'])


def armar_correccion(anterior: Optional[Dict[str, Any]], personas: List[Dict[str, Any]],
                     justif: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """{'reemplaza': '26-12-2026 11:24', 'cerro', 'cambios'} si este cierre corrige a uno anterior; None si es el primero."""
    if not anterior:
        return None
    return {'reemplaza': hora_local(anterior.get('cerrado_en')), 'cerro': anterior.get('cerrado_por') or '',
            'cambios': comparar(anterior['personas'], foto(personas, justif))}


async def cierre_anterior(db, area: str, fecha_inicio: str, cierre_id: Optional[int]) -> Optional[Dict[str, Any]]:
    """El cierre que se reabrió y que este corrige: el de un área cerrada (cierre_id) o, si está abierta, el pendiente."""
    from backend.repositories.cierres_reabiertos import CierresReabiertosRepository
    repo = CierresReabiertosRepository(db)
    return await (repo.reemplazado_por(cierre_id) if cierre_id else repo.pendiente(area, fecha_inicio))


async def guardar_antes_de_reabrir(db, cierre: Dict[str, Any], usuario: str) -> int:
    """Guarda cómo quedó el cierre antes de borrarlo y devuelve cuántas personas tenía. Un cierre reabierto ya no se
    puede volver a armar: los días se corrigen y los bonos guardados se borran."""
    from backend.repositories.asistencia import AsistenciaRepository
    from backend.repositories.cierres_reabiertos import CierresReabiertosRepository
    from backend.services.asistencia_service import AsistenciaService
    from backend.services.informe_cierre_pdf import _personas_del_area
    fi, ff = str(cierre['fecha_inicio'])[:10], str(cierre['fecha_fin'])[:10]
    personas, justif, _ = await _personas_del_area(db, AsistenciaService(AsistenciaRepository(db)), fi, ff, cierre['area'])
    u = await db.fetch_one("SELECT nombre_completo FROM usuarios WHERE id = ?", (cierre.get('usuario_id'),))
    cerro = (u and u.get('nombre_completo')) or cierre.get('username') or ''
    await CierresReabiertosRepository(db).guardar(cierre, cerro, usuario, foto(personas, justif))
    return len(personas)
