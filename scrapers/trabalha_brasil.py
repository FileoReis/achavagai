"""
scrapers/trabalha_brasil.py
Busca vagas no Trabalha Brasil — portal gratuito para o candidato,
renderizado no servidor, com busca combinada de cargo + cidade na URL:
  https://www.trabalhabrasil.com.br/vagas-de-emprego-em-{cidade}-{uf}/{cargo}

Atenção à ordem: cidade antes do cargo. O padrão inverso
(/vagas-de-emprego/{cargo}/em-{cidade}-{uf}) responde 200 mas ignora a
cidade e devolve vagas do Brasil inteiro (conferido em 13/12/2026).
"""
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

import config
from .adaptive import extrair_vagas_adaptativo, mesclar_vagas
from .base import Vaga, buscar_url, nova_sessao
from .diagnostico import registrar_parser
from .utils import slugify

BASE_URL = "https://www.trabalhabrasil.com.br"
FONTE = "Trabalha Brasil"


def _montar_url(palavra_chave: str, cidade: str) -> str:
    slug_termo = slugify(palavra_chave) if palavra_chave else "emprego"
    if cidade:
        uf = re.sub(r"[^a-z]", "", str(getattr(config, "UF_ALVO", "") or "").lower())
        sufixo_uf = f"-{uf}" if uf else ""
        return f"{BASE_URL}/vagas-de-emprego-em-{slugify(cidade)}{sufixo_uf}/{slug_termo}"
    return f"{BASE_URL}/vagas-de-emprego/{slug_termo}"


def _limpar_titulo(titulo: str) -> str:
    """'Vaga de Auxiliar Administrativo' / '5 Vagas de Motorista' -> cargo."""
    titulo = re.sub(r"\s+", " ", titulo or "").strip()
    titulo = re.sub(r"^(?:\d+\s+)?vagas?\s+de\s+", "", titulo, flags=re.IGNORECASE)
    return titulo.strip()


def _data_do_cartao(texto: str) -> str:
    """'Últimos 3 dias' -> 'há 3 dias' (formato que o filtro de idade entende)."""
    texto = (texto or "").strip().lower()
    if "hoje" in texto:
        return "hoje"
    if "ontem" in texto:
        return "ontem"
    match = re.search(r"(\d+)\s*dias?", texto)
    if match:
        return f"há {match.group(1)} dias"
    match = re.search(r"(\d+)\s*semanas?", texto)
    if match:
        return f"há {int(match.group(1)) * 7} dias"
    match = re.search(r"(\d+)\s*m[eê]s", texto)
    if match:
        return f"há {int(match.group(1)) * 30} dias"
    return ""


def _texto(tag) -> str:
    return re.sub(r"\s+", " ", tag.get_text(" ", strip=True)).strip() if tag else ""


def buscar_vagas_trabalha_brasil(palavra_chave: str, cidade: str = "",
                                max_resultados: int = 30) -> list[Vaga]:
    sessao = nova_sessao()
    url = _montar_url(palavra_chave, cidade)

    resposta = buscar_url(sessao, url, diagnostico_nome=FONTE)
    if resposta is None:
        return []

    soup = BeautifulSoup(resposta.text, "html.parser")
    vagas: list[Vaga] = []
    links_vistos: set[str] = set()

    for cartao in soup.select("article.job-card"):
        link_tag = cartao.select_one("a.job-link[href]")
        if link_tag is None:
            continue
        link = urljoin(BASE_URL, link_tag["href"])
        if link in links_vistos:
            continue
        links_vistos.add(link)

        titulo = _limpar_titulo(_texto(cartao.select_one(".job-title")))
        if not titulo:
            continue
        detalhes = [
            _texto(cartao.select_one(".workplace")),
            _texto(cartao.select_one(".employment-type")),
        ]
        empresa = _texto(cartao.select_one(".job-company"))
        if empresa.lower() in ("confidencial", "empresa confidencial"):
            empresa = ""
        vagas.append(Vaga(
            titulo=titulo,
            empresa=empresa,
            cidade=_texto(cartao.select_one(".job-location")) or cidade,
            data_publicacao=_data_do_cartao(_texto(cartao.select_one(".posted"))),
            link=link,
            descricao=" · ".join(d for d in detalhes if d),
            fonte=FONTE,
        ))
        if len(vagas) >= max_resultados:
            break

    estrategia = "cartões job-card Trabalha Brasil"
    if not vagas:
        alternativas, estrategia_adaptativa = extrair_vagas_adaptativo(
            resposta.text, FONTE, BASE_URL, max_resultados)
        vagas = mesclar_vagas(vagas, alternativas, max_resultados)
        estrategia = estrategia_adaptativa
    registrar_parser(url, len(vagas), estrategia, resposta.text, FONTE)
    return vagas
