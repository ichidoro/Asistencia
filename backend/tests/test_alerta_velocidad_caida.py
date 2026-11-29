"""Caída de Nexacol en la alerta de velocidad: una línea al empezar, un aviso a los chats si dura y otro cuando vuelve."""
import asyncio

from backend.services import alerta_velocidad as av

TZ = "America/Santiago"


class RepoFalso:
    def __init__(self):
        self.estado = {}

    async def leer_estado(self, clave):
        return dict(self.estado.get(clave, {}))

    async def fijar_estado(self, clave, valor):
        self.estado[clave] = dict(valor)


def _envios(monkeypatch, acepta=True):
    enviados = []

    async def enviar(destino, texto):
        enviados.append((destino, texto))
        return acepta
    monkeypatch.setattr(av.whatsapp_service, "enviar", enviar)
    return enviados


def test_minutos_caida():
    assert av.minutos_caida([{"clave": av.AJUSTE_CAIDA, "valor": "10"}]) == 10
    assert av.minutos_caida([{"valor": "x"}]) == 0
    assert av.minutos_caida([{"valor": "-3"}]) == 0
    assert av.minutos_caida([]) == 0


def test_paso_caida_sin_novedad():
    assert av.paso_caida({}, True, 100.0, 10) == (None, {}, False)


def test_paso_caida_avisa_al_cumplir_el_umbral_y_una_sola_vez():
    acc, est, primera = av.paso_caida({}, False, 0.0, 10)
    assert (acc, primera, est["desde"]) == (None, True, 0.0)
    acc, est, primera = av.paso_caida(est, False, 9 * 60.0, 10)
    assert (acc, primera) == (None, False)
    acc, est, _ = av.paso_caida(est, False, 10 * 60.0, 10)
    assert acc == "caida"
    est["avisada"] = True
    acc, est, _ = av.paso_caida(est, False, 30 * 60.0, 10)
    assert acc is None
    acc, est, _ = av.paso_caida(est, True, 40 * 60.0, 10)
    assert acc == "vuelta" and est == {"desde": 0.0, "hasta": 40 * 60.0}


def test_paso_caida_corta_no_avisa_la_vuelta():
    _, est, _ = av.paso_caida({}, False, 0.0, 10)
    acc, _, _ = av.paso_caida(est, True, 120.0, 10)
    assert acc is None


def test_umbral_cero_no_avisa():
    _, est, _ = av.paso_caida({}, False, 0.0, 0)
    acc, _, _ = av.paso_caida(est, False, 10 ** 6, 0)
    assert acc is None


def test_registrar_avisa_caida_y_vuelta_a_los_chats(monkeypatch):
    enviados = _envios(monkeypatch)
    repo = RepoFalso()
    r = asyncio.run(av.registrar_nexacol(repo, ["g1", "g2"], False, "Nexacol respondió 502", 10, TZ, ahora=1000.0))
    assert r["nexacol"] == "sin_respuesta" and r["repetido"] is False and not enviados
    r = asyncio.run(av.registrar_nexacol(repo, ["g1", "g2"], False, "Nexacol respondió 502", 10, TZ, ahora=1060.0))
    assert r["repetido"] is True and not enviados
    r = asyncio.run(av.registrar_nexacol(repo, ["g1", "g2"], False, "Nexacol respondió 502", 10, TZ, ahora=1600.0))
    assert r["aviso_caida"] == 2 and [d for d, _ in enviados] == ["g1", "g2"] and "DETENIDA" in enviados[0][1]
    r = asyncio.run(av.registrar_nexacol(repo, ["g1", "g2"], False, "x", 10, TZ, ahora=1700.0))
    assert r["repetido"] is True and len(enviados) == 2
    r = asyncio.run(av.registrar_nexacol(repo, ["g1", "g2"], True, "", 10, TZ, ahora=2000.0))
    assert r == {"aviso_vuelta": 2} and "FUNCIONANDO" in enviados[-1][1]
    assert repo.estado[av.ESTADO_CAIDA] == {}


def test_registrar_reintenta_si_el_aviso_no_llego(monkeypatch):
    enviados = _envios(monkeypatch, acepta=False)
    repo = RepoFalso()
    asyncio.run(av.registrar_nexacol(repo, ["g1"], False, "x", 1, TZ, ahora=0.0))
    asyncio.run(av.registrar_nexacol(repo, ["g1"], False, "x", 1, TZ, ahora=60.0))
    asyncio.run(av.registrar_nexacol(repo, ["g1"], False, "x", 1, TZ, ahora=120.0))
    assert len(enviados) == 2 and not repo.estado[av.ESTADO_CAIDA]["avisada"]
