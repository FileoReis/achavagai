from politica_links import DOMINIOS_BLOQUEADOS, dominio_bloqueado


def test_netvagas_bloqueado_no_dominio_raiz_e_subdominios():
    assert "netvagas.com.br" in DOMINIOS_BLOQUEADOS
    assert dominio_bloqueado("https://www.netvagas.com.br/empresa/anuncios/vaga/")
    assert dominio_bloqueado("https://netvagas.com.br/empresa/anuncios/vaga/")
    assert dominio_bloqueado("https://sub.netvagas.com.br/vaga/")


def test_dominio_parecido_nao_e_bloqueado_por_engano():
    assert not dominio_bloqueado("https://netvagas.com.br.exemplo.org/vaga")
    assert not dominio_bloqueado("https://outronetvagas.com.br/vaga")
    assert not dominio_bloqueado("https://br.jooble.org/desc/123")
