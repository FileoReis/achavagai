"""Melhorias 1 e 2 (24/12/2026): data real das vagas sem data e
anti-duplicação de candidaturas."""
from types import SimpleNamespace

import descricoes
from candidaturas import HistoricoCandidaturas, chave_empresa_cargo
from cache_local import CacheDescricoes


def vaga(titulo="Auxiliar Administrativo", empresa="Empresa X", link="https://exemplo.com/vaga/1",
         data="", descricao="descricao curta"):
    return SimpleNamespace(titulo=titulo, empresa=empresa, link=link,
                           data_publicacao=data, descricao=descricao, cidade="Rio de Janeiro",
                           fonte="Teste")


# -- Melhoria 1: extração de data do texto da página ---------------------------

def test_extrai_publicada_em_dd_mm_aaaa():
    html = "<html><body><p>Publicada em 12/03/2026 pela empresa</p></body></html>"
    assert descricoes.extrair_data_publicacao(html) == "12/03/2026"


def test_extrai_publicado_ha_x_dias():
    html = "<html><body><span>Publicado há 5 dias</span></body></html>"
    assert "5 dias" in descricoes.extrair_data_publicacao(html)


def test_extrai_ha_x_semanas():
    html = "<html><body><span>há 3 semanas</span></body></html>"
    assert "3 semanas" in descricoes.extrair_data_publicacao(html)


def test_nao_confunde_prazo_com_publicacao():
    html = "<html><body><p>Inscrições até 30/12/2026. Comparecer dia 02/01/2027.</p></body></html>"
    assert descricoes.extrair_data_publicacao(html) == ""


def test_confirmar_datas_descarta_antigas_e_mantem_sem_data(tmp_path):
    antiga = vaga(link="https://exemplo.com/antiga")
    nova = vaga(link="https://exemplo.com/nova")
    sem = vaga(link="https://exemplo.com/sem")
    com_data = vaga(link="https://exemplo.com/com", data="2026-12-24")
    paginas = {
        antiga.link: ("texto " * 100, "2026-04-09"),
        nova.link: ("texto " * 100, "2026-12-23"),
        sem.link: ("texto " * 100, ""),
    }
    mantidas, stats = descricoes.confirmar_datas_sem_data(
        [antiga, nova, sem, com_data], dias_maximo=2, limite=80,
        cache=CacheDescricoes(tmp_path / "cache.json"),
        baixar=lambda url: paginas[url],
    )
    assert antiga not in mantidas
    assert nova in mantidas and nova.data_publicacao == "2026-12-23"
    assert sem in mantidas  # sem data extraível: fica, como antes
    assert com_data in mantidas
    assert stats["datas_confirmadas"] == 2
    assert stats["antigas_descartadas"] == 1
    assert stats["sem_data_restantes"] == 1


def test_confirmar_datas_usa_cache_sem_reabrir(tmp_path):
    cache = CacheDescricoes(tmp_path / "cache.json")
    chamadas = []

    def baixar(url):
        chamadas.append(url)
        return "texto " * 100, "2026-12-23"

    primeira = vaga()
    descricoes.confirmar_datas_sem_data([primeira], dias_maximo=2, cache=cache, baixar=baixar)
    segunda = vaga()  # mesma URL, execução do dia seguinte
    _mantidas, stats = descricoes.confirmar_datas_sem_data(
        [segunda], dias_maximo=2, cache=CacheDescricoes(tmp_path / "cache.json"), baixar=baixar)
    assert chamadas == [primeira.link]  # só abriu uma vez
    assert segunda.data_publicacao == "2026-12-23"
    assert stats["do_cache"] == 1 and stats["tentadas"] == 0


def test_confirmar_datas_respeita_limite(tmp_path):
    vagas = [vaga(link=f"https://exemplo.com/{i}") for i in range(5)]
    _mantidas, stats = descricoes.confirmar_datas_sem_data(
        vagas, dias_maximo=2, limite=2,
        cache=CacheDescricoes(tmp_path / "cache.json"),
        baixar=lambda url: ("texto " * 100, "2026-12-23"),
    )
    assert stats["tentadas"] == 2
    assert stats["datas_confirmadas"] == 2


# -- Melhoria 2: anti-duplicação ------------------------------------------------

def test_registrar_e_marcar_por_url(tmp_path):
    historico = HistoricoCandidaturas(tmp_path / "hist.json")
    assert historico.registrar(url="https://exemplo.com/vaga/1?utm_source=x",
                               empresa="Empresa X", cargo="Auxiliar Administrativo",
                               data_candidatura="2026-12-22")
    assert historico.registrar(url="https://exemplo.com/vaga/1") is None  # duplicada
    historico.salvar()

    recarregado = HistoricoCandidaturas(tmp_path / "hist.json")
    alvo = vaga()
    outra = vaga(link="https://exemplo.com/vaga/2", empresa="Outra", titulo="Motorista")
    assert recarregado.marcar([alvo, outra]) == 1
    assert alvo.ja_candidatado_em == "22/12/2026"
    assert outra.ja_candidatado_em == ""


def test_marcar_por_empresa_cargo_sem_url(tmp_path):
    historico = HistoricoCandidaturas(tmp_path / "hist.json")
    historico.registrar(empresa="NIU STORE", cargo="Assistente Administrativo",
                        data_candidatura="23/12/2026")
    alvo = vaga(titulo="Assistente Administrativo", empresa="Niu Store",
                link="https://catho.com.br/vaga/999")
    assert historico.marcar([alvo]) == 1
    assert alvo.ja_candidatado_em == "23/12/2026"


def test_empresa_confidencial_nao_casa(tmp_path):
    assert chave_empresa_cargo("Empresa confidencial", "Auxiliar Administrativo") == ""
    historico = HistoricoCandidaturas(tmp_path / "hist.json")
    historico.registrar(empresa="Empresa confidencial", cargo="Auxiliar Administrativo",
                        data_candidatura="2026-12-22", permitir_sem_chave=True)
    alvo = vaga(empresa="Empresa confidencial", link="https://exemplo.com/outra")
    assert historico.marcar([alvo]) == 0


def test_importar_registro_md(tmp_path):
    texto = """# Registro

## 21/12/2026
- Assistente Administrativo – NIU STORE, Rio – Catho 123 – enviada
- Motorista Entregador – loja de móveis, Taquara – enviada
- Não enviadas: Auxiliar Administrativo Gonza (login pendente)
- Motorista Carros Leve – CS Brasil – eliminada por CNH

## 2026-12-22 (parcial)
- Operador(a) de Computador CPD, São Gonçalo, RioVagas: enviada, confirmação 16:43
- Total 22/12: 15 candidaturas confirmadas.
"""
    historico = HistoricoCandidaturas(tmp_path / "hist.json")
    assert historico.importar_registro_md(texto) == 3
    datas = sorted(e["data"] for e in historico.candidaturas)
    assert datas == ["2026-12-21", "2026-12-21", "2026-12-22"]
    # importar de novo não duplica os casáveis
    historico.importar_registro_md(texto)
    casaveis = [e for e in historico.candidaturas if e["chave_empresa_cargo"]]
    assert len(casaveis) == len({e["chave_empresa_cargo"] for e in casaveis})


def test_planilha_marca_ja_candidatado_e_link_na_coluna_e(tmp_path):
    from exportar import montar_planilha

    alvo = vaga()
    alvo.ja_candidatado_em = "22/12/2026"
    wb = montar_planilha([(alvo, 90.0, "motivo")], [], termos_busca=["Auxiliar Administrativo"])
    ws = wb["Data não confirmada"] if "Data não confirmada" in wb.sheetnames else wb.worksheets[0]
    cabecalho = [c.value for c in ws[1]]
    assert cabecalho[4] == "Link"  # coluna E, padrão do Leo
    assert cabecalho[-1] == "Já candidatado"
    assert ws.cell(row=2, column=len(cabecalho)).value == "Já candidatado em 22/12/2026"
