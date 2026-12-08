"""Consulta paginada à Jooble REST API brasileira.

O coletor exclui anúncios cuja origem ou destino externo seja NetVagas,
mesmo quando a API entrega primeiro uma URL intermediária da Jooble.
"""
from __future__ import annotations

import html
import os
import re
from urllib.parse import urljoin, urlsplit

import requests

from .base import Vaga
from .diagnostico import registrar_http, registrar_parser, registrar_schema_inesperado
from filtros import normalizar_link
from politica_links import dominio_bloqueado

URL_BASE = "https://br.jooble.org/api/"
URL_DIAGNOSTICO = "https://br.jooble.org/api/[CHAVE OCULTA]"
_DOMINIO_JOOBLE = "jooble.org"
_CACHE_DESTINOS: dict[str, tuple[bool, str, str]] = {}


def _hostname(url: str) -> str:
    try:
        return (urlsplit(str(url or "")).hostname or "").rstrip(".").casefold()
    except ValueError:
        return ""


def _url_externa_jooble(url: str) -> bool:
    host = _hostname(url)
    return bool(host and (host == _DOMINIO_JOOBLE or host.endswith("." + _DOMINIO_JOOBLE)))


def _destinos_no_html(texto: str, base_url: str) -> list[str]:
    """Extrai alvos de redirecionamento; não considera links decorativos."""
    corpo = html.unescape((texto or "")[:120_000])
    candidatos: list[str] = []
    padroes = [
        r"(?is)(?:window\s*\.\s*)?(?:location(?:\s*\.\s*href)?|document\s*\.\s*location)\s*(?:=\s*|\.replace\s*\(\s*|\.assign\s*\(\s*)['\"]([^'\"]+)",
        r"(?is)window\s*\.\s*open\s*\(\s*['\"]([^'\"]+)",
        r"(?is)(?:redirectUrl|redirect_url|targetUrl|target_url|destinationUrl|destination_url)\s*[:=]\s*['\"]([^'\"]+)",
        r"(?is)<meta[^>]+http-equiv\s*=\s*['\"]?refresh[^>]+content\s*=\s*['\"][^'\"]*url\s*=\s*([^'\">;]+)",
    ]
    for padrao in padroes:
        for valor in re.findall(padrao, corpo):
            valor = str(valor).strip().strip("\\\"'")
            if valor:
                candidatos.append(urljoin(base_url, valor))

    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(corpo, "html.parser")
        for tag in soup.find_all(["a", "form"]):
            alvo = tag.get("href") or tag.get("action") or tag.get("data-href") or tag.get("data-url")
            contexto = " ".join([
                str(tag.get_text(" ", strip=True) or ""),
                str(tag.get("class") or ""),
                str(tag.get("id") or ""),
                str(tag.get("aria-label") or ""),
            ]).casefold()
            if alvo and re.search(r"vaga|an[uú]ncio|oferta|candidat|continuar|redirecion|emprego|apply", contexto):
                candidatos.append(urljoin(base_url, str(alvo)))
    except Exception:
        pass

    unicos: list[str] = []
    vistos: set[str] = set()
    for candidato in candidatos:
        try:
            partes = urlsplit(candidato)
        except ValueError:
            continue
        if partes.scheme.lower() not in {"http", "https"} or not partes.netloc:
            continue
        canonico = candidato.strip()
        if canonico not in vistos:
            vistos.add(canonico)
            unicos.append(canonico)
    return unicos


def _validar_link_jooble(link: str, sessao: requests.Session) -> tuple[bool, str, str]:
    """Valida links /away antes de exibi-los.

    Destinos NetVagas são descartados. Se um /away não puder ser resolvido,
    também é omitido para não oferecer um redirecionamento de destino incerto.
    Retorna (permitido, link_a_usar, motivo).
    """
    original = str(link or "").strip()
    if not original:
        return False, "", "link ausente"
    if dominio_bloqueado(original):
        return False, "", "domínio bloqueado"
    try:
        partes = urlsplit(original)
        _ = partes.port
    except ValueError:
        return False, "", "URL inválida"
    if partes.scheme.lower() not in {"http", "https"} or not partes.netloc or not partes.hostname:
        return False, "", "somente URLs HTTP/HTTPS com host são permitidas"
    if partes.username or partes.password:
        return False, "", "URL com credenciais embutidas não permitida"

    host = _hostname(original)
    eh_jooble = host == _DOMINIO_JOOBLE or host.endswith("." + _DOMINIO_JOOBLE)
    eh_away = eh_jooble and partes.path.casefold().startswith("/away/")
    if not eh_away:
        return True, original, ""

    cache_key = normalizar_link(original)
    if cache_key in _CACHE_DESTINOS:
        return _CACHE_DESTINOS[cache_key]

    try:
        resposta = sessao.get(original, timeout=(5, 9), allow_redirects=True, stream=True)
        try:
            urls_observadas = [
                str(getattr(historico, "url", "") or "")
                for historico in (getattr(resposta, "history", None) or [])
            ]
            url_final = str(getattr(resposta, "url", "") or original)
            urls_observadas.append(url_final)
            if any(dominio_bloqueado(observada) for observada in urls_observadas):
                resultado = (False, "", "redirecionamento para domínio bloqueado")
                _CACHE_DESTINOS[cache_key] = resultado
                return resultado

            status = int(getattr(resposta, "status_code", 0) or 0)
            corpo = getattr(resposta, "text", "") or ""
            # Inspeciona também o HTML da última etapa: alguns intermediários
            # respondem 200 e só depois executam um redirecionamento JavaScript.
            if "netvagas.com.br" in corpo.casefold():
                resultado = (False, "", "destino NetVagas identificado no redirecionador")
                _CACHE_DESTINOS[cache_key] = resultado
                return resultado

            candidatos = _destinos_no_html(corpo, url_final)
            if any(dominio_bloqueado(candidato) for candidato in candidatos):
                resultado = (False, "", "redirecionamento para domínio bloqueado")
                _CACHE_DESTINOS[cache_key] = resultado
                return resultado
            destinos_externos = [c for c in candidatos if not _url_externa_jooble(c)]
            if destinos_externos:
                resultado = (True, destinos_externos[0], "")
                _CACHE_DESTINOS[cache_key] = resultado
                return resultado

            # Se o servidor já redirecionou para um domínio externo seguro e
            # não há outra camada de redirecionamento no HTML, usa a URL final.
            if not _url_externa_jooble(url_final):
                resultado = (True, url_final, "")
                _CACHE_DESTINOS[cache_key] = resultado
                return resultado

            motivo = (
                f"redirecionador indisponível (HTTP {status})"
                if status >= 400 else
                "destino externo do redirecionador não verificável"
            )
            resultado = (False, "", motivo)
            _CACHE_DESTINOS[cache_key] = resultado
            return resultado
        finally:
            fechar = getattr(resposta, "close", None)
            if callable(fechar):
                fechar()
    except requests.RequestException as erro:
        resultado = (False, "", f"não foi possível verificar redirecionamento ({erro.__class__.__name__})")
        _CACHE_DESTINOS[cache_key] = resultado
        return resultado


def _chave_item(item: dict) -> str:
    identificador = item.get("id")
    if identificador not in (None, ""):
        return f"id:{identificador}"
    link = str(item.get("link") or "").strip()
    if not link:
        return ""
    return normalizar_link(link)


def buscar_vagas_jooble(
    palavra_chave: str,
    cidade: str = "",
    max_resultados: int | None = None,
    max_paginas: int | None = None,
) -> list[Vaga]:
    """Busca várias páginas, parando ao atingir totalCount, página curta ou limite.

    ``max_resultados`` e ``max_paginas`` podem ser passados em testes/uso avançado.
    Sem argumentos, os limites vêm de config.py.
    """
    import config

    chave = (os.getenv("JOOBLE_API_KEY") or "").strip().strip('"').strip("'")
    if not chave:
        registrar_http(URL_DIAGNOSTICO, None, erro="JOOBLE_API_KEY não configurada", fonte="Jooble")
        return []

    tamanho_pagina = max(1, min(30, int(getattr(config, "JOOBLE_RESULTADOS_POR_PAGINA", 30))))
    limite_paginas = max(1, int(max_paginas or getattr(config, "JOOBLE_MAX_PAGINAS_POR_TERMO", 3)))
    limite_resultados = max(1, int(max_resultados or (tamanho_pagina * limite_paginas)))
    limite_paginas = min(limite_paginas, (limite_resultados + tamanho_pagina - 1) // tamanho_pagina)

    url_real = URL_BASE + chave
    vagas: list[Vaga] = []
    vistos: set[str] = set()
    total_informado: int | None = None
    netvagas_descartadas = 0
    redirecionamentos_nao_verificados = 0
    sessao = requests.Session()
    sessao.headers.update({
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "AchaVagAI/1.0 (job-search client)",
    })

    for pagina in range(1, limite_paginas + 1):
        payload = {
            "keywords": palavra_chave,
            "location": cidade or "Rio de Janeiro",
            "radius": "80",
            "page": pagina,
            "ResultOnPage": tamanho_pagina,
            "companysearch": False,
        }
        try:
            resposta = sessao.post(url_real, json=payload, timeout=25)
            registrar_http(URL_DIAGNOSTICO, resposta.status_code, resposta.text[:30000],
                           fonte="Jooble", content_type=resposta.headers.get("Content-Type", ""))
            resposta.raise_for_status()
            dados = resposta.json()
        except requests.exceptions.JSONDecodeError:
            registrar_schema_inesperado("Jooble", URL_DIAGNOSTICO, {},
                                        "A API respondeu, mas o corpo não é JSON válido")
            break
        except requests.HTTPError:
            # O status e a URL sanitizada já foram registrados antes de raise_for_status.
            # Não usar str(erro): requests inclui a URL real, que contém a chave.
            break
        except requests.RequestException as erro:
            registrar_http(URL_DIAGNOSTICO, None,
                           erro=f"{erro.__class__.__name__}: falha de comunicação com a API Jooble",
                           fonte="Jooble")
            break
        except ValueError:
            registrar_schema_inesperado("Jooble", URL_DIAGNOSTICO, {},
                                        "A API respondeu, mas o corpo não é JSON válido")
            break

        if not isinstance(dados, dict) or not isinstance(dados.get("jobs", []), list):
            registrar_schema_inesperado("Jooble", URL_DIAGNOSTICO, dados,
                                        "Formato JSON inesperado: campo jobs ausente ou inválido")
            break

        try:
            total_informado = int(dados.get("totalCount")) if dados.get("totalCount") is not None else total_informado
        except (TypeError, ValueError):
            total_informado = None

        itens = dados.get("jobs", [])
        novos_nesta_pagina = 0
        for item in itens:
            if not isinstance(item, dict):
                continue
            titulo = str(item.get("title") or "").strip()
            link = str(item.get("link") or "").strip()
            if not titulo or not link:
                continue

            # A API Jooble documenta `source` como a fonte de publicação. O
            # NetVagas pode aparecer como editor/destino mesmo quando o link
            # visível começa em br.jooble.org/desc/.
            campos_origem = " ".join(
                str(item.get(campo) or "")
                for campo in (
                    "link", "url", "applyUrl", "apply_url", "redirectUrl",
                    "redirect_url", "targetUrl", "target_url", "source",
                    "publisher", "sourceName", "source_name", "sourceDomain",
                    "source_domain", "publisherName", "publisher_name",
                    "publisherUrl", "publisher_url",
                )
            ).casefold()
            if "netvagas" in campos_origem:
                netvagas_descartadas += 1
                continue

            permitido, link_validado, motivo_link = _validar_link_jooble(link, sessao)
            if not permitido:
                if "netvagas" in motivo_link.casefold() or "domínio bloqueado" in motivo_link.casefold():
                    netvagas_descartadas += 1
                else:
                    redirecionamentos_nao_verificados += 1
                continue

            link = link_validado or link
            chave_item = _chave_item(item) or f"link:{link}"
            if chave_item in vistos:
                continue
            vistos.add(chave_item)
            vagas.append(Vaga(
                titulo=titulo,
                empresa=str(item.get("company") or ""),
                cidade=str(item.get("location") or ""),
                data_publicacao=str(item.get("updated") or ""),
                link=link,
                descricao=str(item.get("snippet") or "")[:3000],
                fonte="Jooble",
            ))
            novos_nesta_pagina += 1
            if len(vagas) >= limite_resultados:
                break

        if len(vagas) >= limite_resultados:
            break
        if not itens or len(itens) < tamanho_pagina or novos_nesta_pagina == 0:
            break
        if total_informado is not None and pagina * tamanho_pagina >= total_informado:
            break

    detalhes = f"API REST Jooble paginada (até {limite_paginas} página(s))"
    if netvagas_descartadas:
        detalhes += f"; {netvagas_descartadas} anúncio(s) do NetVagas removido(s)"
    if redirecionamentos_nao_verificados:
        detalhes += f"; {redirecionamentos_nao_verificados} redirecionamento(s) /away sem destino verificável removido(s)"
    registrar_parser(URL_DIAGNOSTICO, len(vagas), detalhes, fonte="Jooble")
    return vagas
