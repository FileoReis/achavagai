"""Garante que o NetVagas não seja consultado nem oferecido como fonte."""
import config
from scrapers.generic_wordpress import SITES_WORDPRESS


def test_netvagas_esta_fora_das_fontes_ativas_e_regionais():
    ativos = " ".join(str(x) for x in config.SITES_ATIVOS.keys()).casefold()
    wordpress = " ".join(
        [str(nome) + " " + str(url) for nome, url in SITES_WORDPRESS.items()]
    ).casefold()
    assert "netvagas" not in ativos
    assert "netvagas" not in wordpress


def test_netvagas_direto_continua_bloqueado_fora_da_jooble():
    from politica_links import dominio_bloqueado

    assert dominio_bloqueado("https://www.netvagas.com.br/empresa/anuncios/vaga/")


def test_link_netvagas_com_origem_jooble_passa_na_deduplicacao(vaga):
    from filtros import remover_duplicadas

    item = vaga(
        titulo="Técnico de Informática",
        empresa="Empresa",
        cidade="Rio de Janeiro",
        fonte="Jooble",
        link="https://www.netvagas.com.br/empresa/anuncios/vaga/123",
    )
    resultado = remover_duplicadas([item])
    assert len(resultado) == 1
    assert resultado[0].link == item.link
