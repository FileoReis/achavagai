"""Testes da API do app (api.py), sem rede: motor e IA são substituídos."""

import time

import pytest
from fastapi.testclient import TestClient

import api
from scrapers.base import Vaga


def _vaga(titulo, **kw):
    base = dict(
        titulo=titulo,
        empresa="Empresa",
        cidade="Rio de Janeiro, RJ",
        data_publicacao="hoje",
        link=f"https://exemplo.com/{titulo.lower().replace(chr(32), chr(45))}",
        descricao="Vaga CLT R$ 2.000,00",
        fonte="Teste",
    )
    base.update(kw)
    return Vaga(**base)


@pytest.fixture()
def cliente(monkeypatch):
    monkeypatch.setenv("ACHAVAGAI_API_TOKEN", "token-teste")
    api._buscas.clear()
    return TestClient(api.app)


def test_healthz_sem_token(cliente):
    resposta = cliente.get("/healthz")
    assert resposta.status_code == 200
    assert resposta.json()["ok"] is True
    assert resposta.json()["token_configurado"] is True


def test_buscar_exige_token(cliente):
    assert cliente.post("/buscar", json={}).status_code == 401
    assert cliente.post(
        "/buscar", json={}, headers={"X-AchaVagAI-Token": "errado"}
    ).status_code == 401


def test_sem_token_no_servidor_recusa(monkeypatch):
    monkeypatch.delenv("ACHAVAGAI_API_TOKEN", raising=False)
    cliente = TestClient(api.app)
    resposta = cliente.post("/buscar", json={}, headers={"X-AchaVagAI-Token": "x"})
    assert resposta.status_code == 503


def test_busca_completa_cpd_primeiro_e_descartes(cliente, monkeypatch):
    vagas = [
        _vaga("Auxiliar Administrativo"),
        _vaga("Operador de CPD"),
        _vaga("Auxiliar Administrativo (PCD)"),
        _vaga("Motoboy Entregador"),
        _vaga("Motorista Categoria D", descricao="Exige CNH D. R$ 3.000,00"),
    ]

    def buscar_falso(filtros, ao_concluir_fonte=None):
        if ao_concluir_fonte:
            ao_concluir_fonte({"nome": "Teste", "vagas": vagas, "erros": []})
        return list(vagas)

    monkeypatch.setattr(api.motor, "buscar_todas_vagas", buscar_falso)
    monkeypatch.setattr(
        api.motor, "_montar_fontes", lambda filtros: [("Teste", lambda termo: [])]
    )
    monkeypatch.setattr(api.ia, "provedor_disponivel", lambda: None)

    cabecalho = {"X-AchaVagAI-Token": "token-teste"}
    inicio = cliente.post("/buscar", json={"dias": 2}, headers=cabecalho)
    assert inicio.status_code == 202
    busca_id = inicio.json()["id"]

    limite = time.time() + 10
    while time.time() < limite:
        corpo = cliente.get(f"/buscar/{busca_id}", headers=cabecalho).json()
        if corpo["status"] in ("concluida", "erro"):
            break
        time.sleep(0.05)

    assert corpo["status"] == "concluida", corpo.get("erro")
    titulos = [item["titulo"] for item in corpo["resultado"]]
    assert titulos[0] == "Operador de CPD"  # prioridade total CPD
    assert corpo["resultado"][0]["cpd"] is True
    assert "Auxiliar Administrativo (PCD)" not in titulos  # PCD exclusiva fora
    assert "Motoboy Entregador" not in titulos  # cargo indesejado fora
    assert corpo["fontes"][0]["status"] == "concluida"
    assert corpo["fontes"][0]["vagas"] == 5
    assert corpo["descartes"]["pcd_exclusiva"] == 1
    assert corpo["descartes"]["cargos_indesejados"] == 1


def test_busca_inexistente(cliente):
    resposta = cliente.get(
        "/buscar/naoexiste", headers={"X-AchaVagAI-Token": "token-teste"}
    )
    assert resposta.status_code == 404
