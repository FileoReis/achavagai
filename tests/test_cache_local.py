"""Cache persistente de descrições + invalidação da nota por conteúdo."""
from types import SimpleNamespace

import descricoes
from cache_local import CacheDescricoes
from historico import Historico


def test_cache_guarda_e_reaproveita_entre_instancias(tmp_path):
    caminho = tmp_path / "cache.json"
    c1 = CacheDescricoes(caminho)
    c1.guardar("https://a.com.br/v/1?utm_source=x", "Descrição completa " * 30, "2026-12-10")
    assert c1.salvar()
    c2 = CacheDescricoes(caminho)
    obtido = c2.obter("https://a.com.br/v/1")
    assert obtido and obtido[0].startswith("Descrição completa")
    assert obtido[1] == "2026-12-10"


def test_cache_respeita_ttl_e_desativado(tmp_path):
    relogio = [1000.0]
    c = CacheDescricoes(tmp_path / "c.json", ttl_dias=1, agora=lambda: relogio[0])
    c.guardar("https://a.com.br/1", "texto " * 50)
    relogio[0] += 2 * 86400
    assert c.obter("https://a.com.br/1") is None
    desligado = CacheDescricoes(tmp_path / "c2.json", ativo=False)
    desligado.guardar("https://a.com.br/1", "texto " * 50)
    assert desligado.obter("https://a.com.br/1") is None


def test_enriquecer_usa_cache_sem_baixar_de_novo(tmp_path, vaga):
    cache = CacheDescricoes(tmp_path / "cache.json")
    cache.guardar("https://a.com.br/v", "D" * 600, "2026-12-01")
    v = vaga(titulo="Motorista", link="https://a.com.br/v", descricao="")
    est = descricoes.enriquecer_descricoes(
        [v], limite=5, atraso=0, hosts_ignorados=(),
        baixar=lambda url: (_ for _ in ()).throw(AssertionError("não deveria baixar")),
        cache=cache,
    )
    assert est["do_cache"] == 1 and est["tentadas"] == 0
    assert v.descricao == "D" * 600 and v.data_publicacao == "2026-12-01"


def test_nota_em_cache_invalida_quando_anuncio_muda(tmp_path):
    h = Historico(tmp_path / "hist.json")
    v = SimpleNamespace(titulo="Motorista B", descricao="Entregas urbanas.", link="https://a.com.br/1",
                        empresa="ACME", cidade="Nova Iguaçu")
    h.guardar_avaliacao(v, "ctx", 80.0, "boa")
    assert h.nota_em_cache(v, "ctx") == (80.0, "boa")
    v.descricao = "Agora exige CNH D e viagens longas."
    assert h.nota_em_cache(v, "ctx") is None
