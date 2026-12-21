"""Expansão da busca por sinônimos do cargo.

Quem procura "Auxiliar de CPD" precisa achar o anúncio "Operador de CPD":
vários portais fazem busca literal, então o programa consulta também os
sinônimos da família do cargo, sem fragmentar o agrupamento por termo.
"""
from types import SimpleNamespace

import config
import main
from intencao_busca import aliases_por_termo, compilar_intencoes, familia_do_termo, vaga_corresponde


def vaga(titulo, link=None, descricao=""):
    return SimpleNamespace(
        titulo=titulo, empresa="Empresa", cidade="Rio de Janeiro, RJ",
        data_publicacao="hoje", link=link or f"https://portal.exemplo/{titulo}",
        descricao=descricao, fonte="Portal teste", termo_busca="",
    )


# ---------------------------------------------------------------------------
# Famílias e intenção
# ---------------------------------------------------------------------------

def test_cargo_completo_ativa_a_familia():
    assert familia_do_termo("Auxiliar de CPD") == "cpd"
    assert familia_do_termo("Operador de CPD") == "cpd"
    assert familia_do_termo("Auxiliar Administrativo") == "administrativo"
    assert familia_do_termo("Assistente Administrativa") == "administrativo"
    assert familia_do_termo("Motorista Categoria B") == "motorista"
    assert familia_do_termo("Vendedor") is None
    # Entregador sozinho não vira motorista (pode ser moto/bicicleta).
    assert familia_do_termo("Entregador") is None


def test_auxiliar_de_cpd_reconhece_operador_de_cpd_e_de_sistemas():
    intencoes = compilar_intencoes(["Auxiliar de CPD"])
    assert vaga_corresponde(vaga("Operador de CPD - Supermercado"), intencoes)
    assert vaga_corresponde(vaga("Operador de Sistemas"), intencoes)
    assert not vaga_corresponde(vaga("Assistente PCD"), intencoes)
    assert not vaga_corresponde(vaga("Operador de Caixa"), intencoes)


def test_auxiliar_administrativo_reconhece_assistente_e_genero_feminino():
    intencoes = compilar_intencoes(["Auxiliar Administrativo"])
    assert vaga_corresponde(vaga("Assistente Administrativo"), intencoes)
    assert vaga_corresponde(vaga("Assistente Administrativa"), intencoes)
    assert vaga_corresponde(vaga("Auxiliar de Escritório"), intencoes)
    assert not vaga_corresponde(vaga("Auxiliar de Produção"), intencoes)


def test_motorista_categoria_b_reconhece_motorista_entregador():
    intencoes = compilar_intencoes(["Motorista Categoria B"])
    assert vaga_corresponde(vaga("Motorista Entregador"), intencoes)
    assert vaga_corresponde(vaga("Motorista de Utilitários 6x1"), intencoes)
    assert not vaga_corresponde(vaga("Vendedor Externo"), intencoes)


def test_aliases_nao_repetem_termo_pesquisado_nem_entre_familias():
    aliases = aliases_por_termo(["Auxiliar de CPD", "Operador de CPD", "Vendedor"])
    assert "Auxiliar de CPD" not in aliases[0]
    assert "Operador de CPD" not in aliases[0]  # já é termo pesquisado
    assert aliases[1] == []  # mesma família: sinônimos já cobertos pelo 1º termo
    assert aliases[2] == []  # sem família conhecida: busca continua literal


# ---------------------------------------------------------------------------
# Consulta às fontes
# ---------------------------------------------------------------------------

def _fonte_que_registra(respostas):
    consultas = []

    def busca(termo):
        consultas.append(termo)
        return list(respostas.get(termo, []))

    return busca, consultas


def test_sinonimo_mais_provavel_e_consultado_e_mantem_termo_original():
    busca, consultas = _fonte_que_registra({
        "Auxiliar de CPD": [],
        "Operador de CPD": [vaga("Operador de CPD - Supermercado")],
    })
    resultado = main._buscar_na_fonte("Portal teste", busca, ["Auxiliar de CPD"])
    assert "Operador de CPD" in consultas
    assert len(resultado["vagas"]) == 1
    achada = resultado["vagas"][0]
    assert achada.termo_busca == "Auxiliar de CPD"
    assert achada.termo_consulta == "Operador de CPD"


def test_segunda_leva_so_quando_fonte_tem_poucas_relevantes(monkeypatch):
    monkeypatch.setattr(config, "EXPANSAO_MINIMO_RELEVANTES_POR_FONTE", 2)
    muitas = [vaga(f"Auxiliar de CPD {i}", link=f"https://portal.exemplo/{i}") for i in range(3)]
    busca, consultas = _fonte_que_registra({"Auxiliar de CPD": muitas})
    main._buscar_na_fonte("Portal teste", busca, ["Auxiliar de CPD"])
    # Primeira leva (Operador de CPD) roda sempre; a segunda, não.
    assert consultas == ["Auxiliar de CPD", "Operador de CPD"]


def test_segunda_leva_roda_quando_fonte_vem_quase_vazia():
    busca, consultas = _fonte_que_registra({})
    main._buscar_na_fonte("Portal teste", busca, ["Auxiliar de CPD"])
    assert consultas == [
        "Auxiliar de CPD", "Operador de CPD", "Assistente de CPD", "Supervisor de CPD",
        "Gerente de CPD", "Operador de Sistemas",
    ]


def test_fonte_que_falha_nao_recebe_consultas_sinonimas():
    consultas = []

    def busca(termo):
        consultas.append(termo)
        raise RuntimeError("portal fora do ar")

    resultado = main._buscar_na_fonte("Portal teste", busca, ["Auxiliar de CPD"])
    assert consultas == ["Auxiliar de CPD"]
    assert resultado["erros"]


def test_jooble_respeita_teto_de_consultas_sinonimas(monkeypatch):
    monkeypatch.setattr(config, "JOOBLE_MAX_CONSULTAS_SINONIMOS", 2)
    busca, consultas = _fonte_que_registra({})
    main._buscar_na_fonte(
        "Jooble", busca,
        ["Auxiliar de CPD", "Auxiliar Administrativo", "Motorista Categoria B"],
    )
    sinonimos = [c for c in consultas if c not in (
        "Auxiliar de CPD", "Auxiliar Administrativo", "Motorista Categoria B")]
    assert len(sinonimos) == 2


def test_expansao_desativada_volta_a_busca_literal(monkeypatch):
    monkeypatch.setattr(config, "EXPANDIR_BUSCA_COM_SINONIMOS", False)
    busca, consultas = _fonte_que_registra({})
    main._buscar_na_fonte("Portal teste", busca, ["Auxiliar de CPD"])
    assert consultas == ["Auxiliar de CPD"]


def test_titulo_concatenado_assistente_administrativo_e_reconhecido():
    # Título real descartado numa execução: "AssistenteAdministrativoI V027817".
    intencoes = compilar_intencoes(["Auxiliar Administrativo"])
    assert vaga_corresponde(vaga("AssistenteAdministrativoI  V027817"), intencoes)
