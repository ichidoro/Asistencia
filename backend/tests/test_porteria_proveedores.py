# -*- coding: utf-8 -*-
"""Ingreso de proveedores de Portería: lista de Nexacol con copia y respaldo, llegada y salida, vista del día (con lo que quedó de días
anteriores) e historial por día."""
import asyncio
import os

os.environ.setdefault("SECRET_KEY", "x" * 40)

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402

from backend.routers import porteria_proveedores as r  # noqa: E402
from backend.services import proveedores_nexacol as nx  # noqa: E402
from backend.services.gps_nexacol import GpsNexacolError  # noqa: E402


class RepoMemoria:
    def __init__(self):
        self.filas = []

    async def registrar(self, v):
        cols = ("grupo", "tipo_marca", "proveedor_id", "nombre", "rut", "chofer_nombre", "chofer_rut", "patente", "documento", "motivo",
                "observaciones", "fecha", "hora", "registrado_por_id", "registrado_por_nombre")
        f = dict(zip(cols, v)); f["id"] = len(self.filas) + 1
        self.filas.append(f)
        return f["id"]

    async def get_llegada(self, g):
        return next((f for f in self.filas if f["grupo"] == g and f["tipo_marca"] == "E"), None)

    async def tiene_salida(self, g):
        return any(f["grupo"] == g and f["tipo_marca"] == "S" for f in self.filas)

    async def movimientos(self, d, h):
        return [dict(f) for f in self.filas if d <= f["fecha"] <= h]

    async def movimientos_de_grupos(self, gs):
        return [dict(f) for f in self.filas if f["grupo"] in gs]

    async def abiertas_antes_de(self, fecha, desde):
        return [f["grupo"] for f in self.filas if f["tipo_marca"] == "E" and desde <= f["fecha"] < fecha and not any(
            s["grupo"] == f["grupo"] and s["tipo_marca"] == "S" for s in self.filas)]


class Usuario:
    user_id, username, nombre_completo = 7, "guardia", "Guardia Uno"


class Db:
    async def fetch_one(self, *a, **k):
        return None


@pytest.fixture
def repo(monkeypatch):
    rp = RepoMemoria()

    async def _r(db):
        return rp
    monkeypatch.setattr(r, "_repo", _r)
    return rp


def corre(c):
    return asyncio.run(c)


def llegada(**k):
    d = {"nombre": "Envases del Sur SpA", "rut": "76.123.456-7", "chofer_nombre": "Juan Pérez", "chofer_rut": "11.111.111-1", "patente": "ab-cd 12", "documento": "G-123", "motivo": "Descarga"}
    d.update(k)
    return corre(r.registrar_llegada(d, Db(), Usuario(), None))


def test_llegada_exige_proveedor_y_conductor(repo):
    with pytest.raises(HTTPException):
        llegada(nombre="")
    with pytest.raises(HTTPException):
        llegada(chofer_nombre=" ")
    assert repo.filas == []


def test_llegada_valida_rut_y_motivo_y_limpia_patente(repo):
    with pytest.raises(HTTPException):
        llegada(chofer_rut="12345678-0")
    with pytest.raises(HTTPException):
        llegada(motivo="Paseo")
    ok = llegada()
    assert ok["ok"] and repo.filas[0]["patente"] == "ABCD12" and repo.filas[0]["chofer_rut"] == "11111111-1"


def test_salida_una_sola_vez_y_el_dia_muestra_quien_sigue_en_planta(repo):
    a, b = llegada(), llegada(nombre="Otro Proveedor", patente="ZZ11")
    corre(r.registrar_salida({"grupo": a["grupo"]}, Db(), Usuario(), None))
    with pytest.raises(HTTPException) as e:
        corre(r.registrar_salida({"grupo": a["grupo"]}, Db(), Usuario(), None))
    assert e.value.status_code == 409
    with pytest.raises(HTTPException) as e:
        corre(r.registrar_salida({"grupo": "no-existe"}, Db(), Usuario(), None))
    assert e.value.status_code == 404
    d = corre(r.dia(None, Db(), Usuario(), None))
    assert d["stats"] == {"total": 2, "en_planta": 1, "salieron": 1}
    assert d["llegadas"][0]["grupo"] == b["grupo"] and d["llegadas"][0]["estado"] == "en_planta"
    assert d["llegadas"][1]["minutos"] is not None


def test_un_vehiculo_de_ayer_sin_salida_sigue_a_la_vista_hoy(repo):
    hoy = r._ahora().strftime("%Y-%m-%d")
    repo.filas.append({"id": 1, "grupo": "ayer1", "tipo_marca": "E", "proveedor_id": "", "nombre": "Nocturno", "rut": "", "chofer_nombre": "X", "chofer_rut": "",
                       "patente": "AA11", "documento": "", "motivo": "", "observaciones": "", "fecha": "2000-01-01", "hora": "22:00:00", "registrado_por_nombre": "g"})
    antes = r.DIAS_PLANTA_ABIERTA
    r.DIAS_PLANTA_ABIERTA = 40000      # el vehículo de la prueba es de hace décadas
    try:
        d = corre(r.dia(None, Db(), Usuario(), None))
    finally:
        r.DIAS_PLANTA_ABIERTA = antes
    assert d["hoy"] == hoy and d["llegadas"][0]["de_otro_dia"] and d["stats"]["en_planta"] == 1


def test_historial_agrupa_por_dia_y_limita_el_rango(repo):
    llegada()
    h = corre(r.historial(None, None, Db(), Usuario(), None))
    assert h["total"] == 1 and len(h["dias"]) == 1 and h["dias"][0]["total"] == 1
    with pytest.raises(HTTPException):
        corre(r.historial("2026-01-01", "2026-12-31", Db(), Usuario(), None))
    with pytest.raises(HTTPException):
        corre(r.historial("2026-05-02", "2026-05-01", Db(), Usuario(), None))


def test_lista_de_nexacol_usa_copia_si_cae_y_sin_conexion_si_nunca_hubo(monkeypatch):
    nx._copia.update({"hora": 0.0, "lista": []})
    async def cae(*a, **k):
        raise GpsNexacolError(502, "caído")
    monkeypatch.setattr(nx, "_get", cae)
    assert corre(nx.listar()) == {"proveedores": [], "origen": "sin_conexion", "pendiente": False}

    async def bien(*a, **k):
        return {"success": True, "proveedores": [{"id": "P1", "nombre": " Envases del Sur ", "rut": "76-1"}, {"id": "P2", "nombre": "  ", "rut": ""}]}
    monkeypatch.setattr(nx, "_get", bien)
    assert corre(nx.listar())["proveedores"] == [{"id": "P1", "nombre": "Envases del Sur", "rut": "76-1"}]

    nx._copia["hora"] = 0.0            # la copia venció: Nexacol cae y se usa la última buena
    monkeypatch.setattr(nx, "_get", cae)
    res = corre(nx.listar())
    assert res["origen"] == "copia" and len(res["proveedores"]) == 1


def test_varias_guias_o_facturas_en_una_llegada(repo):
    llegada(documento=["G-1", " g-1 ", "F-2", ""])
    llegada(documento="G-5; G-6,\nF-7")
    llegada(documento="")
    assert [f["documento"] for f in repo.filas] == ["G-1, F-2", "G-5, G-6, F-7", ""]
    assert len(r._documentos(["X%d" % i for i in range(50)]).split(", ")) == r.MAX_DOCUMENTOS


def test_el_rut_del_conductor_es_obligatorio_salvo_extranjero_o_sin_rut(repo):
    with pytest.raises(HTTPException) as e:
        llegada(chofer_rut="")
    assert "RUT" in e.value.detail
    assert llegada(chofer_rut="", chofer_sin_rut=True)["ok"] and repo.filas[-1]["chofer_rut"] == ""


def test_motivo_servicio_o_contratistas_y_el_antiguo_servicio(repo):
    llegada(motivo="Servicio o contratistas")
    llegada(motivo="Servicio")
    assert [f["motivo"] for f in repo.filas] == ["Servicio o contratistas", "Servicio"]
