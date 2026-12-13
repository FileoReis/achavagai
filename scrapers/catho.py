"""
scrapers/catho.py
Busca vagas na Catho — candidatura gratuita para o candidato desde 2021
(os planos pagos vendem destaque do currículo, não o acesso às vagas).
Renderizado no servidor, com busca combinada de cargo + cidade na URL:
  https://www.catho.com.br/vagas/{cargo}/{uf}/{cidade}/
"""
import re
from datetime import date, timedelta
from urllib.parse import urljoin

from bs4 import BeautifulSoup

import config
from .adaptive import extrair_vagas_adaptativo, mesclar_vagas
from .base import Vaga, buscar_url, nova_sessao
from .diagnostico import registrar_parser
from .utils import slugify

BASE_URL = "https://www.catho.com.br"
FONTE = "Catho"


def _montar_url(palavra_chave: str, cidade: str) -> str:
    slug_termo = slugify(palavra_chave) if palavra_chave else "emprego"
    if cidade:
        uf = re.sub(r"[^a-z]", "", str(getattr(config, "UF_ALVO", "") or "").lower())
        if uf:
            return f"{BASE_URL}/vagas/{slug_termo}/{uf}/{slugify(cidade)}/"
    return f"{BASE_URL}/vagas/{slug_termo}/"


def _texto(tag) -> str:
    return re.sub(r"\s+", " ", tag.get_text(" ", strip=True)).strip() if tag else ""


def _data_publicacao(texto: str, hoje: date | None = None) -> str:
    """'Publicada em 11/12' -> ISO. Sem ano: ano corrente, ou o anterior se a
    data ainda não chegou (vaga de dezembro lida em janeiro)."""
    match = re.search(r"(\d{1,2})/(\d{1,2})(?:/(\d{4}))?", texto or "")
    if not match:
        return ""
    dia, mes = int(match.group(1)), int(match.group(2))
    referencia = hoje or date.today()
    ano = int(match.group(3)) if match.group(3) else referencia.year
    try:
        data = date(ano, mes, dia)
    except ValueError:
        return ""
    if not match.group(3) and data > referencia + timedelta(days=1):
        try:
            data = data.replace(year=ano - 1)
        except ValueError:
            return ""
    return data.isoformat()


def _local(texto: str, cidade_busca: str) -> str:
    """'1 vaga - Nova Iguaçu' -> 'Nova Iguaçu'."""
    local = re.sub(r"^\d+\s+vagas?\s*-\s*", "", (texto or "").strip(), flags=re.IGNORECASE)
    return local or cidade_busca


def buscar_vagas_catho(palavra_chave: str, cidade: str = "",
                       max_resultados: int = 30) -> list[Vaga]:
    sessao = nova_sessao()
    url = _montar_url(palavra_chave, cidade)

    resposta = buscar_url(sessao, url, diagnostico_nome=FONTE)
    if resposta is None:
        return []

    soup = BeautifulSoup(resposta.text, "html.parser")
    vagas: list[Vaga] = []
    links_vistos: set[str] = set()

    for item in soup.select("li[data-offer-item]"):
        link_tag = item.select_one("h2.title_offer a[href]")
        if link_tag is None:
            continue
        link = urljoin(BASE_URL, link_tag["href"])
        if link in links_vistos:
            continue
        links_vistos.add(link)

        titulo = _texto(link_tag)
        if not titulo:
            continue
        empresa = _texto(item.select_one("span.text-12"))
        if empresa.lower() in ("confidencial", "empresa confidencial"):
            empresa = ""

        local = cidade
        salario = ""
        for paragrafo in item.find_all("p"):
            texto = _texto(paragrafo)
            if re.match(r"\d+\s+vagas?\s*-", texto, re.IGNORECASE):
                local = _local(texto, cidade)
            elif "R$" in texto:
                salario = texto

        vaga = Vaga(
            titulo=titulo,
            empresa=empresa,
            cidade=local,
            data_publicacao=_data_publicacao(
                " ".join(_texto(tag) for tag in item.select("span.tag"))),
            link=link,
            descricao="",
            fonte=FONTE,
        )
        if salario:
            vaga.salario = salario
        vagas.append(vaga)
        if len(vagas) >= max_resultados:
            break

    estrategia = "cartões data-offer-item Catho"
    if not vagas:
        alternativas, estrategia_adaptativa = extrair_vagas_adaptativo(
            resposta.text, FONTE, BASE_URL, max_resultados)
        vagas = mesclar_vagas(vagas, alternativas, max_resultados)
        estrategia = estrategia_adaptativa
    registrar_parser(url, len(vagas), estrategia, resposta.text, FONTE)
    return vagas
