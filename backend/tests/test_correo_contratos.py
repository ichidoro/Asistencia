"""Toda decisión de contrato avisa por correo a RR.HH. (persona dueña, 28-12-2026).

Al renovar o pasar a indefinido, el contrato quedaba bien pero el correo no salía: un `import date` dentro de la rama
«desactivar» dejaba `date` sin valor en las otras dos. Pasó con dos renovaciones el 15-12-2026 y una el 28-12-2026.
"""
import asyncio
from datetime import date, timedelta

import pytest

from backend.models.empleado import Empleado
from backend.services.empleado_service import EmpleadoService, antiguedad
from backend.services.notification_service import NotificationService

HOY = date.today()
FUTURO = (HOY + timedelta(days=20)).isoformat()
AYER = (HOY - timedelta(days=1)).isoformat()


class _Db:
    async def execute(self, *a, **k):
        return None


class _Repo:
    db = _Db()

    async def update(self, _id, empleado):
        return empleado


class _Config:
    async def get_destinatarios_rrhh(self, area=None):
        return ['rrhh@ejemplo.cl']


def _decidir(accion, termina, nueva=None):
    enviados = []
    correo = NotificationService()

    async def falso(to, subject, html, images=[], attachments=[]):
        enviados.append((to, subject, html))
        return True
    correo._send_email = falso
    s = EmpleadoService(_Repo(), _Config(), correo)
    emp = Empleado(id=1, rut='111111111', nombre='ANA', apellido_paterno='PRUEBA', apellido_materno='UNO', cargo='OPERARIO',
                   area='PRODUCCION', tipo_contrato='Temporal', fecha_ingreso='2025-03-01', fecha_salida=termina)

    async def nada(*a, **k):
        return None

    async def ficha(_id):
        return emp
    s.get_empleado, s._adjust_shift_assignments, s._clean_ghost_data = ficha, nada, nada
    asyncio.run(s.procesar_vencimiento(1, accion, nueva))
    return enviados


@pytest.mark.parametrize('accion,termina,nueva,asunto', [
    ('renovar', FUTURO, '2027-12-31', 'Contrato renovado'),
    ('renovar', AYER, '2027-12-31', 'Contrato renovado'),
    ('indefinido', FUTURO, None, 'Contrato indefinido'),
    ('desactivar', FUTURO, None, 'Término de contrato'),
    ('desactivar', AYER, None, 'Término de contrato'),
])
def test_cada_decision_de_contrato_envia_un_correo(accion, termina, nueva, asunto):
    enviados = _decidir(accion, termina, nueva)
    assert len(enviados) == 1
    to, subject, html = enviados[0]
    assert to == ['rrhh@ejemplo.cl'] and subject == f'{asunto} · PRUEBA UNO ANA · Produccion'
    assert '/20' not in subject and '01-03-2025' in html


def test_la_renovacion_dice_el_termino_anterior_y_el_nuevo():
    html = _decidir('renovar', '2026-12-31', '2027-03-31')[0][2]
    assert 'Término anterior' in html and '31-12-2026' in html and '31-03-2027' in html and 'N° 2' in html
    assert '2027-03-31' not in html and '31/03/2027' not in html


def test_el_indefinido_no_muestra_una_fecha_de_termino():
    html = _decidir('indefinido', '2026-12-31')[0][2]
    assert 'Sin fecha de término' in html and 'El contrato pasa a indefinido.' in html


def test_la_antiguedad_se_cuenta_por_calendario():
    assert antiguedad(date(2025, 3, 1), date(2026, 12, 28)) == '1 año y 9 meses'
    assert antiguedad(date(2024, 12, 28), date(2026, 12, 28)) == '2 años'
    assert antiguedad(date(2026, 11, 28), date(2026, 12, 28)) == '1 mes' and antiguedad(date(2026, 12, 1), date(2026, 12, 28)) == 'Menos de 1 mes'
