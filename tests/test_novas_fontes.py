"""Novas fontes gratuitas: Trabalha Brasil e BNE.

HTML/JSON de exemplo no mesmo formato conferido nos portais em 13/12/2026
(cartões article.job-card e campo oculto #jobInfoLocal). Nada aqui acessa
a internet: buscar_url é substituído por uma resposta falsa.
"""
import html
import json
from types import SimpleNamespace

import config
from scrapers import bne, trabalha_brasil


def _responder(monkeypatch, modulo, texto, urls=None):
    def busca_falsa(sessao, url, diagnostico_nome=None, **kwargs):
        if urls is not None:
            urls.append(url)
        return SimpleNamespace(text=texto, status_code=200, headers={})

    monkeypatch.setattr(modulo, "buscar_url", busca_falsa)


HTML_TRABALHA_BRASIL = """
<html><body>
<article class="job-card" data-job-id="13814407">
  <a href="/vagas-de-emprego-em-nova-iguacu-rj/auxiliar-administrativo/13814407" class="job-link">
    <header class="job-header">
      <div class="job-title-row"><h2 class="job-title">Vaga de Auxiliar Administrativo</h2></div>
      <p class="job-company">Centro Educacional Logos</p>
      <address class="job-location">Nova Iguaçu/RJ</address>
    </header>
    <ul class="job-details">
      <li class="job-detail job-detail--type"><span class="workplace">Presencial</span></li>
      <li class="job-detail job-detail--employment"><span class="employment-type">Efetivo/CLT</span></li>
      <li class="job-detail job-detail--date"><span class="posted">Últimos 3 dias</span></li>
    </ul>
  </a>
</article>
<article class="job-card" data-job-id="13814408">
  <a href="/vagas-de-emprego-em-nova-iguacu-rj/motorista/13814408" class="job-link">
    <h2 class="job-title">5 Vagas de Motorista</h2>
    <p class="job-company">Transportadora Exemplo</p>
    <address class="job-location">Nova Iguaçu/RJ</address>
    <span class="posted">Hoje</span>
  </a>
</article>
</body></html>
"""


def test_trabalha_brasil_url_cidade_antes_do_cargo(monkeypatch):
    monkeypatch.setattr(config, "UF_ALVO", "RJ")
    url = trabalha_brasil._montar_url("Auxiliar Administrativo", "Nova Iguaçu")
    assert url == (
        "https://www.trabalhabrasil.com.br"
        "/vagas-de-emprego-em-nova-iguacu-rj/auxiliar-administrativo"
    )


def test_trabalha_brasil_extrai_cartoes(monkeypatch):
    _responder(monkeypatch, trabalha_brasil, HTML_TRABALHA_BRASIL)
    vagas = trabalha_brasil.buscar_vagas_trabalha_brasil("Auxiliar Administrativo", "Nova Iguaçu")
    principais = [v for v in vagas if v.fonte == "Trabalha Brasil"]
    assert principais[0].titulo == "Auxiliar Administrativo"
    assert principais[0].empresa == "Centro Educacional Logos"
    assert principais[0].cidade == "Nova Iguaçu/RJ"
    assert principais[0].data_publicacao == "há 3 dias"
    assert principais[0].link.endswith("/auxiliar-administrativo/13814407")
    assert principais[1].titulo == "Motorista"
    assert principais[1].data_publicacao == "hoje"


def _html_bne(itens):
    valor = html.escape(json.dumps(itens), quote=True)
    return f'<html><body><input type="hidden" id="jobInfoLocal" value="{valor}"></body></html>'


ITENS_BNE = [
    {
        "Id": 6279913, "Titulo": None,
        "Function": {"Name": "auxiliar administrativo"},
        "CompanyName": "Escola Exemplo", "Confidential": False,
        "City": {"Name": "Nova Iguaçu"}, "StateAbbreviation": "RJ",
        "Neighborhood": "Centro",
        "PostDate": "2026-12-10T11:42:28.127Z",
        "Url": "https://www.bne.com.br/vaga-de-emprego-na-area-administrativo-em-nova-iguacu-rj/auxiliar-administrativo/6279913",
        "GeneralDescription": "Rotinas administrativas e atendimento.",
        "Attributions": None, "Requirements": "Ensino médio completo.",
        "AverageWage": " R$ 2.200,00",
    },
    {
        "Id": 6279914, "Titulo": "Motorista Entregador",
        "Function": {"Name": "motorista"},
        "CompanyName": "Confidencial", "Confidential": True,
        "City": {"Name": "Nova Iguaçu"}, "StateAbbreviation": "RJ",
        "Neighborhood": None,
        "PostDate": "2025-01-13T02:33:13.987Z",
        "Url": "https://www.bne.com.br/vaga-de-emprego-em-nova-iguacu-rj/motorista/6279914",
        "GeneralDescription": "Entregas na Baixada Fluminense.",
        "Attributions": None, "Requirements": None,
        "AverageWage": " a combinar",
    },
]


def test_bne_url_cargo_e_cidade(monkeypatch):
    monkeypatch.setattr(config, "UF_ALVO", "RJ")
    url = bne._montar_url("Motorista Categoria B", "Nova Iguaçu")
    assert url == (
        "https://www.bne.com.br"
        "/vagas-de-emprego-para-motorista-categoria-b-em-nova-iguacu-rj"
    )


def test_bne_extrai_json_embutido(monkeypatch):
    _responder(monkeypatch, bne, _html_bne(ITENS_BNE))
    vagas = bne.buscar_vagas_bne("Auxiliar Administrativo", "Nova Iguaçu")
    principais = [v for v in vagas if v.fonte == "BNE"]
    assert len(principais) == 2
    primeira = principais[0]
    assert primeira.titulo == "auxiliar administrativo"
    assert primeira.empresa == "Escola Exemplo"
    assert primeira.cidade == "Centro, Nova Iguaçu, RJ"
    assert primeira.data_publicacao == "2026-12-10"
    assert "Rotinas administrativas" in primeira.descricao
    assert primeira.salario == "R$ 2.200,00"
    # Empresa confidencial não vira nome de empresa (deduplicação segura) e
    # a data antiga fica visível para o filtro de idade descartar.
    assert principais[1].empresa == ""
    assert principais[1].data_publicacao == "2025-01-13"
    assert not hasattr(principais[1], "salario")


def test_bne_sem_json_nao_quebra(monkeypatch):
    _responder(monkeypatch, bne, "<html><body><p>sem vagas</p></body></html>")
    assert bne.buscar_vagas_bne("Motorista", "Nova Iguaçu") == []


def test_fontes_novas_ativas_por_padrao():
    assert config.SITES_ATIVOS["trabalhabrasil"] is True
    assert config.SITES_ATIVOS["bne"] is True


HTML_CATHO = """
<html><body><ul>
<li data-offer-item="39436563" class="mb-5">
  <article class="offer">
    <span class="tag pub_ontem mb-2">Publicada em 11/12</span>
    <span class="tag rec_ativo mb-2">Recrutador ativo</span>
    <h2 class="title_offer"><a href="/vagas/assistente-administrativo/39436563">Assistente Administrativo</a></h2>
    <p class="mb-2"><span class="text-12">TRIADE DESENVOLVIMENTO</span></p>
    <p><span class="icon i_job_location"></span> <strong>1 vaga</strong> - Nova Iguaçu </p>
    <p><span class="icon i_salary"></span> <strong>A partir de R$ 2.000,00</strong></p>
  </article>
</li>
<li data-offer-item="39648533" class="mb-5">
  <article class="offer highlight">
    <span class="of_highlight mb-1">VAGA PATROCINADA</span>
    <span class="tag pub_ontem mb-2">Publicada em 26/11</span>
    <h2 class="title_offer"><a href="/vagas/auxiliar-administrativo/39648533">Auxiliar Administrativo</a></h2>
    <p class="mb-2"><span class="text-12 mr-2">Empresa Confidencial</span></p>
    <p><strong>1 vaga</strong> - Rio de Janeiro </p>
  </article>
</li>
</ul></body></html>
"""


def test_catho_url_cargo_uf_cidade(monkeypatch):
    from scrapers import catho
    monkeypatch.setattr(config, "UF_ALVO", "RJ")
    assert catho._montar_url("Auxiliar Administrativo", "Nova Iguaçu") == (
        "https://www.catho.com.br/vagas/auxiliar-administrativo/rj/nova-iguacu/"
    )


def test_catho_extrai_cartoes(monkeypatch):
    from datetime import date

    from scrapers import catho
    _responder(monkeypatch, catho, HTML_CATHO)
    vagas = [v for v in catho.buscar_vagas_catho("Assistente Administrativo", "Nova Iguaçu")
             if v.fonte == "Catho"]
    assert len(vagas) == 2
    assert vagas[0].titulo == "Assistente Administrativo"
    assert vagas[0].empresa == "TRIADE DESENVOLVIMENTO"
    assert vagas[0].cidade == "Nova Iguaçu"
    assert vagas[0].salario == "A partir de R$ 2.000,00"
    assert vagas[0].data_publicacao == f"{date.today().year}-12-11" or vagas[0].data_publicacao.endswith("-12-11")
    assert vagas[1].empresa == ""


def test_catho_data_sem_ano_vira_ano_anterior_quando_ainda_nao_chegou():
    from datetime import date

    from scrapers.catho import _data_publicacao
    assert _data_publicacao("Publicada em 28/12", hoje=date(2027, 1, 5)) == "2026-12-28"
    assert _data_publicacao("Publicada em 03/01", hoje=date(2027, 1, 5)) == "2027-01-03"
    assert config.SITES_ATIVOS["catho"] is True
