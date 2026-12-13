"""
scrapers/bne.py
Busca vagas no BNE (Banco Nacional de Empregos) — portal gratuito para o
candidato. A página de resultados traz os anúncios em JSON embutido num
campo oculto (#jobInfoLocal), com empresa, cidade, data e descrição:
  https://www.bne.com.br/vagas-de-emprego-para-{cargo}-em-{cidade}-{uf}

O BNE mantém anúncios antigos no ar por meses; a data de publicação
(PostDate) vem no JSON e o filtro de idade do programa descarta os velhos.
"""
import html
import json
import re

from bs4 import BeautifulSoup

import config
from .adaptive import extrair_vagas_adaptativo, mesclar_vagas
from .base import Vaga, buscar_url, nova_sessao
from .diagnostico import registrar_parser, registrar_schema_inesperado
from .utils import slugify

BASE_URL = "https://www.bne.com.br"
FONTE = "BNE"


def _montar_url(palavra_chave: str, cidade: str) -> str:
    slug_termo = slugify(palavra_chave) if palavra_chave else "emprego"
    if cidade:
        uf = re.sub(r"[^a-z]", "", str(getattr(config, "UF_ALVO", "") or "").lower())
        sufixo_uf = f"-{uf}" if uf else ""
        return f"{BASE_URL}/vagas-de-emprego-para-{slug_termo}-em-{slugify(cidade)}{sufixo_uf}"
    return f"{BASE_URL}/vagas-de-emprego-para-{slug_termo}"


def _limpar(texto) -> str:
    return re.sub(r"\s+", " ", html.unescape(str(texto or ""))).strip()


def _vaga_do_item(item: dict, cidade_busca: str) -> Vaga | None:
    if not isinstance(item, dict):
        return None
    funcao = item.get("Function") if isinstance(item.get("Function"), dict) else {}
    titulo = _limpar(item.get("Titulo") or funcao.get("Name"))
    link = _limpar(item.get("Url"))
    if not titulo or not link:
        return None
    if link.startswith("/"):
        link = BASE_URL + link

    empresa = _limpar(item.get("CompanyName"))
    if item.get("Confidential") or empresa.lower() in ("confidencial", "empresa confidencial"):
        # Sem empresa real, a deduplicação por título+empresa+cidade fundiria
        # anúncios confidenciais diferentes da mesma cidade.
        empresa = ""

    cidade_item = item.get("City") if isinstance(item.get("City"), dict) else {}
    cidade = _limpar(cidade_item.get("Name")) or cidade_busca
    uf = _limpar(item.get("StateAbbreviation") or cidade_item.get("StateAbbreviation"))
    if cidade and uf and uf.upper() not in cidade.upper():
        cidade = f"{cidade}, {uf.upper()}"
    bairro = _limpar(item.get("Neighborhood"))
    if bairro and bairro.lower() not in cidade.lower():
        cidade = f"{bairro}, {cidade}" if cidade else bairro

    data = _limpar(item.get("PostDate") or item.get("ReleaseDate"))
    data = data[:10] if re.match(r"\d{4}-\d{2}-\d{2}", data) else ""

    partes_descricao = [
        _limpar(item.get(campo))
        for campo in ("GeneralDescription", "Attributions", "Requirements")
    ]
    descricao = " ".join(p for p in partes_descricao if p)[:4000]

    vaga = Vaga(
        titulo=titulo,
        empresa=empresa,
        cidade=cidade,
        data_publicacao=data,
        link=link,
        descricao=descricao,
        fonte=FONTE,
    )
    salario = _limpar(item.get("AverageWage"))
    if salario and "combinar" not in salario.lower():
        vaga.salario = salario
    return vaga


def buscar_vagas_bne(palavra_chave: str, cidade: str = "",
                     max_resultados: int = 30) -> list[Vaga]:
    sessao = nova_sessao()
    url = _montar_url(palavra_chave, cidade)

    resposta = buscar_url(sessao, url, diagnostico_nome=FONTE)
    if resposta is None:
        return []

    soup = BeautifulSoup(resposta.text, "html.parser")
    vagas: list[Vaga] = []
    campo = soup.select_one("#jobInfoLocal")
    if campo is not None and campo.get("value"):
        try:
            itens = json.loads(html.unescape(campo["value"]))
        except (ValueError, TypeError):
            itens = None
            registrar_schema_inesperado(FONTE, url, {}, "JSON #jobInfoLocal ilegível")
        if isinstance(itens, list):
            for item in itens:
                vaga = _vaga_do_item(item, cidade)
                if vaga is not None:
                    vagas.append(vaga)
                if len(vagas) >= max_resultados:
                    break
        elif itens is not None:
            registrar_schema_inesperado(FONTE, url, itens)

    estrategia = "JSON embutido #jobInfoLocal BNE"
    if not vagas:
        # Só sem o JSON: o extrator adaptativo também captura links de
        # navegação do BNE ("Trabalhe Conosco"), então não entra como
        # complemento quando o parser principal já funcionou.
        alternativas, estrategia_adaptativa = extrair_vagas_adaptativo(
            resposta.text, FONTE, BASE_URL, max_resultados)
        vagas = mesclar_vagas(vagas, alternativas, max_resultados)
        estrategia = estrategia_adaptativa
    registrar_parser(url, len(vagas), estrategia, resposta.text, FONTE)
    return vagas
