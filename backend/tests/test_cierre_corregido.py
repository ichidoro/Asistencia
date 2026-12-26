# -*- coding: utf-8 -*-
"""Reabrir, corregir y volver a cerrar: el informe sale como «Corregido», dice a cuál reemplaza y muestra quién cambió, con el
antes y el ahora (decisión de la persona dueña, 26-12-2026)."""
import asyncio
import os
import sqlite3
from pathlib import Path

import pytest

os.environ.setdefault("SECRET_KEY", "x" * 40)

from backend.repositories.cierres_reabiertos import CierresReabiertosRepository  # noqa: E402
from backend.services import cierre_corregido as cc  # noqa: E402
from backend.services import informe_cierre_pdf as icp  # noqa: E402
from backend.services.cierre_service import CierreService  # noqa: E402

RAIZ = Path(__file__).resolve().parents[2]
JUSTIF = [{'nombre': 'Vacaciones', 'nomenclatura': 'VAC'}]
FI, FF, AREA = '2026-11-26', '2026-12-25', 'AREA DE PRUEBA'


def _persona(eid, nombre, tipo='CICLO', **kw):
    p = {'emp_id': eid, 'rut': '1.111.111-1', 'nombre': nombre, 'activo': True, 'tipo': tipo, 'horario': 'Horario A', 'cargo': '',
         'horas': 42.0 if tipo == 'CICLO' else 180.0, 'n_atr': 0, 'n_sad': 0, 'bonos': {}, 'bonos_det': {}, 'trab': 18, 'aus': {},
         'per': 0, 'comp': 0, 'ina': 0, 'ano': 0, 'dias_aus': {}, 'jextra': 0, 'jextra_dias': [], 'jextra_fechas': []}
    if tipo == 'BOLSA':
        p.update(meta=648000, acum=600000, no_usadas=48000, pagar=0)
    else:
        p.update(atr=0, sad=0, col=0, h_per=0, otros=0, total=0, comp_inas=0, cubren=0, descontar=0, he_trab=0, he_noap=0,
                 he_decidir=0, he_inas=0, pagar=0, h_prog=600000, sin_desc=0, h_aus={}, h_otros={}, he_mas2=0, he_dia={})
    p.update(kw)
    return p


def _antes():
    return [_persona(1, 'PERSONA UNO', pagar=12600, he_trab=111779, he_noap=99179), _persona(2, 'PERSONA DOS', descontar=600, total=600, atr=600),
            _persona(3, 'PERSONA TRES', bonos={'Bono 1': 20000}), _persona(4, 'CHOFER CUATRO', 'BOLSA')]


def _ahora():
    return [_persona(1, 'PERSONA UNO', pagar=111779, he_trab=111779), _persona(2, 'PERSONA DOS', descontar=600, total=600, atr=600),
            _persona(3, 'PERSONA TRES', ina=1, trab=17, bonos={'Bono 1': 0}), _persona(4, 'CHOFER CUATRO', 'BOLSA')]


class Base:
    def __init__(self):
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.executescript("""
            CREATE TABLE cierres_periodos (id INTEGER PRIMARY KEY AUTOINCREMENT, fecha_inicio TEXT, fecha_fin TEXT, usuario_id INTEGER,
                username TEXT, tipo_cierre TEXT, comentarios TEXT, area TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE usuarios (id INTEGER PRIMARY KEY, nombre_completo TEXT);
            INSERT INTO usuarios VALUES (1, 'Quien Cierra');
            INSERT INTO cierres_periodos (id, fecha_inicio, fecha_fin, usuario_id, username, area, created_at)
                VALUES (93, '2026-11-26', '2026-12-25', 1, 'quien', 'AREA DE PRUEBA', '2026-12-26 14:24:00');""")

    async def execute(self, sql, params=()):
        return self.con.execute(sql, params)

    async def fetch_one(self, sql, params=()):
        f = self.con.execute(sql, params).fetchone()
        return dict(f) if f else None

    async def fetch_all(self, sql, params=()):
        return [dict(f) for f in self.con.execute(sql, params).fetchall()]

    async def table_exists(self, nombre):
        return bool(self.con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (nombre,)).fetchone())


def _personas(monkeypatch, lista):
    async def falso(db, svc, fi, ff, area):
        return lista, JUSTIF, ['Bono 1']
    monkeypatch.setattr(icp, '_personas_del_area', falso)


@pytest.fixture
def base(monkeypatch):
    db = Base()
    asyncio.run(CierresReabiertosRepository(db).init_tables())
    return db


@pytest.fixture
def correos(monkeypatch):
    """Los correos que saldrían, sin enviar ninguno."""
    from backend.services.configuracion_service import ConfiguracionService
    from backend.services.notification_service import NotificationService
    enviados = []

    async def enviar(self, to, subject, html, images=[], attachments=[]):
        enviados.append({'para': to, 'asunto': subject, 'html': html, 'adjuntos': attachments})
        return True

    async def destinatarios(self, area):
        return ['rrhh@ejemplo.cl']

    async def evaluar(self, fi, ff, area):
        return {k: 0 for k in ('he_pendientes', 'anomalias', 'en_curso', 'inasistencias_injustificadas')}
    monkeypatch.setattr(NotificationService, '_send_email', enviar)
    monkeypatch.setattr(ConfiguracionService, 'get_destinatarios_cierre', destinatarios)
    monkeypatch.setattr(CierreService, 'evaluar_cierre', evaluar)
    return enviados


def _cerrar(db):
    return asyncio.run(CierreService(db).ejecutar_cierre(FI, FF, AREA, False, {'id': 1, 'username': 'quien', 'rol_global': 1}))


def _reabrir(db, cierre_id):
    cierre = asyncio.run(db.fetch_one("SELECT * FROM cierres_periodos WHERE id = ?", (cierre_id,)))
    asyncio.run(cc.guardar_antes_de_reabrir(db, cierre, 'admin'))
    db.con.execute("DELETE FROM cierres_periodos WHERE id = ?", (cierre_id,))


def test_la_hora_del_cierre_que_se_reemplaza_es_la_local():
    # La base guarda UTC: el cierre de Producción de las 14:24 se envió a las 11:24
    assert cc.hora_local('2026-12-26 14:24:00') == '26-12-2026 11:24'
    assert cc.hora_local(None) == ''


def test_compara_solo_lo_que_se_carga_y_a_quien_le_cambio():
    r = cc.comparar(cc.foto(_antes(), JUSTIF), cc.foto(_ahora(), JUSTIF))
    assert [x['nombre'] for x in r] == ['PERSONA TRES', 'PERSONA UNO']
    assert r[1]['cambios'] == [{'t': 'Horas extra a pagar', 'antes': '03:30:00', 'ahora': '31:02:59'}]
    assert r[0]['cambios'] == [{'t': 'Inasistencias (días)', 'antes': '0', 'ahora': '1'}, {'t': 'Bono 1', 'antes': '$20.000', 'ahora': '$0'}]


def test_quien_entra_o_sale_del_informe_se_dice():
    r = cc.comparar(cc.foto(_antes()[:1], JUSTIF), cc.foto(_ahora()[1:2], JUSTIF))
    assert [(x['nombre'], x['nota']) for x in r] == [('PERSONA DOS', 'No estaba en el informe anterior'),
                                                    ('PERSONA UNO', 'Ya no está en el informe')]
    assert r[1]['cambios'] == [{'t': 'Horas extra a pagar', 'antes': '03:30:00', 'ahora': '00:00:00'}]


def test_el_primer_cierre_sale_como_siempre(base, correos, monkeypatch):
    base.con.execute("DELETE FROM cierres_periodos")
    _personas(monkeypatch, _antes())
    res = _cerrar(base)
    assert res['correo'] == 'enviado' and res['corregido'] is False
    assert 'orregid' not in correos[0]['asunto'] and 'orregid' not in correos[0]['html']
    assert all('CORREGIDO' not in a['filename'] and b'corregido' not in a['content'] for a in correos[0]['adjuntos'])


def test_el_ciclo_completo_cierra_reabre_corrige_y_vuelve_a_cerrar(base, correos, monkeypatch):
    _personas(monkeypatch, _antes())
    _reabrir(base, 93)
    _personas(monkeypatch, _ahora())
    # Antes de sellar, el resumen ya muestra lo que va a cambiar
    previo = asyncio.run(icp.resumen_y_correccion(base, None, FI, FF, AREA))['correccion']
    assert previo['reemplaza'] == '26-12-2026 11:24' and previo['cerro'] == 'Quien Cierra' and len(previo['cambios']) == 2

    res = _cerrar(base)
    assert res['correo'] == 'enviado' and res['corregido'] is True
    m = correos[-1]
    assert m['asunto'].startswith('CORREGIDO · Cierre de Diciembre 2026') and m['para'] == ['rrhh@ejemplo.cl']
    assert 'El anterior, del 26-12-2026 11:24, ya no vale.' in m['html']
    for t in ('Qué cambió · 2 personas', 'PERSONA UNO', '03:30:00', '31:02:59', '$20.000'):
        assert t in m['html'], t
    assert 'Balance de horas' in m['html']                              # va el informe completo, no solo los cambios
    assert len(m['adjuntos']) == 2 and all(a['filename'].endswith('_CORREGIDO.pdf') for a in m['adjuntos'])
    assert all(b'Informe de cierre corregido' in a['content'] for a in m['adjuntos'])

    # Descargado después desde la aplicación, sigue siendo el corregido
    r = asyncio.run(icp.informes_del_area(base, None, FI, FF, AREA, solo_lista=True))
    assert r['preinforme'] is False and all(a['filename'].endswith('_CORREGIDO.pdf') for a in r['archivos'])


def test_una_segunda_reapertura_compara_con_el_ultimo_cierre(base, correos, monkeypatch):
    _personas(monkeypatch, _antes())
    _reabrir(base, 93)
    _personas(monkeypatch, _ahora())
    _cerrar(base)
    nuevo = base.con.execute("SELECT id FROM cierres_periodos").fetchone()[0]
    _reabrir(base, nuevo)
    res = _cerrar(base)                                                 # se cierra igual que la vez anterior
    assert res['corregido'] is True and 'Ninguna de las cifras que se cargan cambió.' in correos[-1]['html']
    assert base.con.execute("SELECT COUNT(*) FROM cierres_reabiertos WHERE cierre_nuevo_id IS NULL").fetchone()[0] == 0


def test_reintentar_la_reapertura_no_deja_dos_fotos(base, monkeypatch):
    _personas(monkeypatch, _antes())
    cierre = asyncio.run(base.fetch_one("SELECT * FROM cierres_periodos WHERE id = 93"))
    for _ in range(2):
        asyncio.run(cc.guardar_antes_de_reabrir(base, cierre, 'admin'))
    assert base.con.execute("SELECT COUNT(*) FROM cierres_reabiertos").fetchone()[0] == 1


def test_si_no_se_puede_guardar_como_estaba_no_se_reabre():
    texto = (RAIZ / "backend" / "routers" / "cierre.py").read_text(encoding="utf-8")
    cuerpo = texto[texto.index("async def reabrir_cierre("):]
    assert cuerpo.index("get_otro_periodo_reabierto(") < cuerpo.index("await guardar_antes_de_reabrir(") < cuerpo.index("eliminar_cierre(")
    assert "raise HTTPException" in cuerpo[cuerpo.index("await guardar_antes_de_reabrir("):cuerpo.index("log_auditoria(")]


def test_la_pantalla_muestra_lo_que_cambia_antes_de_sellar():
    js = (RAIZ / "frontend" / "js" / "marcaciones_ui.js").read_text(encoding="utf-8")
    assert "window.cierreCorreccionHtml = function (c, porCerrar)" in js and 'id="cz-correccion"' in js and 'id="cz-correccion-vista"' in js
    assert "enviado: res.corregido ?" in js
