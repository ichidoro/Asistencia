"""El recorrido del día entrega el ralentí de cada parada tal como lo calcula Nexacol y desde cuántos minutos se cuenta una parada."""
import asyncio

from backend.services import gps_nexacol as g


def test_recorrido_entrega_ralenti_y_minimo_de_parada(monkeypatch):
    visto = {}

    async def falso(ruta, params):
        visto["params"] = params
        return {"vehiculo": {"patente": "AB1234"}, "puntos": [{"s": 3600, "v": 40}, {"s": 3630, "v": 0}],
                "resumen": {"paradas": [{"desde": "08:46:00", "hasta": "09:08:00", "min": 22, "ralentiMin": 1, "lugar": "X"}]},
                "casaMatriz": {}}
    monkeypatch.setattr(g, "_get", falso)
    r = asyncio.run(g.recorrido_dia("7", "2026-11-24"))
    assert r["paradas"][0]["ralentiMin"] == 1
    assert r["parada_min"] == g.PARADA_MIN_ASISTENCIA
    assert visto["params"]["parada_min"] == str(g.PARADA_MIN_ASISTENCIA)
