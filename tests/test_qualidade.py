"""Qualidade do anúncio no ranking: penalidades, prêmios e explicação."""
from types import SimpleNamespace

from qualidade import LIMITE_AJUSTE, ajuste_qualidade, aplicar_qualidade


def vaga(**kw):
    base = dict(titulo="Motorista B", empresa="ACME", cidade="Nova Iguaçu, RJ",
                data_publicacao="", link="https://exemplo.com/1",
                descricao="x" * 900, fonte="Teste", termo_busca="Motorista B")
    base.update(kw)
    return SimpleNamespace(**base)


CTX = {"cidade": "Nova Iguaçu", "cnh": "B"}


def test_vaga_completa_ganha_bonus_e_explica():
    v = vaga(descricao="Salário de R$ 3.000. " + "x" * 900 + " Exige CNH categoria B.")
    delta, explicacao = ajuste_qualidade(v, CTX)
    assert delta > 0
    assert "salário informado" in explicacao
    assert "cargo bate" in explicacao
    assert "CNH B compatível" in explicacao


def test_vaga_vaga_e_penalizada():
    v = vaga(cidade="", descricao="curta", termo_busca="Auxiliar de CPD")
    delta, explicacao = ajuste_qualidade(v, CTX)
    assert delta < 0
    assert "sem salário" in explicacao
    assert "sem cidade" in explicacao
    assert "descrição muito curta" in explicacao


def test_ajuste_respeita_limite():
    v = vaga(cidade="", descricao="", termo_busca="Nada a ver")
    delta, _ = ajuste_qualidade(v, CTX)
    assert -LIMITE_AJUSTE <= delta <= LIMITE_AJUSTE


def test_aplicar_reordena_e_guarda_explicacao():
    boa = vaga(descricao="Salário R$ 3.000 " + "x" * 900)
    ruim = vaga(cidade="", descricao="curta", termo_busca="Outro cargo")
    ranking = aplicar_qualidade([(ruim, 60.0, "m"), (boa, 58.0, "m")], CTX)
    assert ranking[0][0] is boa
    assert boa.explicacao_ranking.startswith("Qualidade do anúncio")
    assert ranking[0][1] == 58.0  # nota exibida não muda, só a posição
