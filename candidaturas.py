"""
candidaturas.py
Histórico local de candidaturas já enviadas (anti-duplicação).

Guarda, num JSON ao lado do script (historico_candidaturas.json, ignorado
pelo git porque é dado pessoal), a URL normalizada, empresa + cargo
normalizados e a data de cada candidatura. Na busca, uma vaga que casa com
o histórico é marcada como "já candidatado em dd/mm/aaaa" e sai da lista
principal/top do dia, mas continua na exportação completa da planilha.

Registro manual:
    python main.py --registrar-candidatura "https://..." --empresa "X" --cargo "Y"
Importação do registro em Markdown usado no serviço diário:
    python main.py --importar-candidaturas registro-candidaturas.md

Arquivo corrompido ou disco recusando gravação nunca derruba a busca:
o histórico simplesmente é ignorado.
"""

from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path

from filtros import normalizar_link, normalizar_texto

VERSAO_ARQUIVO = 1
ARQUIVO_PADRAO = "historico_candidaturas.json"

# Empresas genéricas não identificam ninguém: casar "empresa confidencial +
# auxiliar administrativo" marcaria metade das vagas como duplicadas.
_EMPRESAS_GENERICAS = {
    "", "empresa confidencial", "confidencial", "empresa", "nao informado",
    "nao informada", "sigiloso", "sigilosa",
}

_URL_RE = re.compile(r"https?://[^\s)>\]]+")
_DATA_SECAO_RE = re.compile(r"^##\s+(\d{4})-(\d{2})-(\d{2})\b|^##\s+(\d{2})/(\d{2})/(\d{4})\b")
# Linhas do registro que NÃO são candidatura enviada.
_NAO_ENVIADA_RE = re.compile(
    r"nao enviad|não enviad|pulad|eliminad|duplicad|sem confirmacao|sem confirmação|"
    r"nenhuma candidatada|total \d|restante da lista",
    re.IGNORECASE,
)
_ENVIADA_RE = re.compile(r"enviad|confirmad", re.IGNORECASE)


def _cfg(nome: str, padrao):
    try:
        import config

        return getattr(config, nome, padrao)
    except Exception:
        return padrao


def chave_empresa_cargo(empresa: str, cargo: str) -> str:
    """Chave normalizada empresa|cargo, ou "" se a empresa for genérica/vazia."""
    empresa_norm = normalizar_texto(empresa or "").strip()
    cargo_norm = normalizar_texto(cargo or "").strip()
    if empresa_norm in _EMPRESAS_GENERICAS or not cargo_norm:
        return ""
    return f"{empresa_norm}|{cargo_norm}"


def _data_iso(valor) -> str:
    texto = str(valor or "").strip()
    try:
        return date.fromisoformat(texto).isoformat()
    except ValueError:
        achado = re.match(r"(\d{2})/(\d{2})/(\d{4})", texto)
        if achado:
            try:
                return date(int(achado.group(3)), int(achado.group(2)), int(achado.group(1))).isoformat()
            except ValueError:
                return ""
    return ""


def formatar_data_br(data_iso: str) -> str:
    iso = _data_iso(data_iso)
    if not iso:
        return ""
    ano, mes, dia = iso.split("-")
    return f"{dia}/{mes}/{ano}"


class HistoricoCandidaturas:
    def __init__(self, caminho: str | Path | None = None, hoje: date | None = None):
        if caminho is None:
            caminho = Path(__file__).resolve().parent / _cfg("CANDIDATURAS_ARQUIVO", ARQUIVO_PADRAO)
        self.caminho = Path(caminho)
        self.hoje = hoje or date.today()
        self.candidaturas: list[dict] = []
        self.aviso: str | None = None
        self._carregar()

    def _carregar(self) -> None:
        if not self.caminho.is_file():
            return
        try:
            dados = json.loads(self.caminho.read_text(encoding="utf-8"))
            lista = dados.get("candidaturas") if isinstance(dados, dict) else dados
            if not isinstance(lista, list):
                raise ValueError("formato desconhecido")
        except (OSError, ValueError, AttributeError):
            self.aviso = "O histórico de candidaturas estava ilegível e foi ignorado."
            return
        self.candidaturas = [item for item in lista if isinstance(item, dict)]

    def salvar(self) -> bool:
        conteudo = json.dumps(
            {"versao": VERSAO_ARQUIVO, "candidaturas": self.candidaturas},
            ensure_ascii=False, indent=1,
        )
        temporario = self.caminho.with_name(self.caminho.name + ".tmp")
        try:
            temporario.write_text(conteudo, encoding="utf-8")
            os.replace(temporario, self.caminho)
        except OSError:
            return False
        return True

    # -- registro -----------------------------------------------------------

    def registrar(self, url: str = "", empresa: str = "", cargo: str = "",
                  data_candidatura: str | date | None = None, fonte: str = "",
                  permitir_sem_chave: bool = False) -> dict | None:
        """Anota uma candidatura. Devolve a entrada, ou None se já constava
        (mesma URL normalizada ou mesma empresa+cargo) ou se não há como
        identificar a vaga (sem URL e sem empresa+cargo)."""
        url_norm = normalizar_link(url or "")
        chave = chave_empresa_cargo(empresa, cargo)
        if not url_norm and not chave and not (permitir_sem_chave and cargo.strip()):
            return None
        if (url_norm or chave) and self._buscar(url_norm, chave) is not None:
            return None
        if isinstance(data_candidatura, date):
            data_iso = data_candidatura.isoformat()
        else:
            data_iso = _data_iso(data_candidatura) or self.hoje.isoformat()
        entrada = {
            "url": (url or "").strip(),
            "url_normalizada": url_norm,
            "empresa": (empresa or "").strip(),
            "cargo": (cargo or "").strip(),
            "chave_empresa_cargo": chave,
            "data": data_iso,
        }
        if fonte:
            entrada["fonte"] = fonte.strip()
        self.candidaturas.append(entrada)
        return entrada

    # -- consulta -------------------------------------------------------------

    def _buscar(self, url_norm: str, chave: str) -> dict | None:
        for entrada in self.candidaturas:
            if url_norm and entrada.get("url_normalizada") == url_norm:
                return entrada
            if chave and entrada.get("chave_empresa_cargo") == chave:
                return entrada
        return None

    def ja_candidatado(self, vaga) -> dict | None:
        """Entrada do histórico se esta vaga já foi candidatada, senão None.
        Casa pela URL normalizada ou por empresa+cargo normalizados."""
        if not self.candidaturas:
            return None
        url_norm = normalizar_link(getattr(vaga, "link", "") or "")
        chave = chave_empresa_cargo(
            getattr(vaga, "empresa", "") or "", getattr(vaga, "titulo", "") or ""
        )
        if not url_norm and not chave:
            return None
        return self._buscar(url_norm, chave)

    def marcar(self, vagas: list) -> int:
        """Marca vaga.ja_candidatado_em = 'dd/mm/aaaa' nas já candidatadas
        ("" nas demais). Devolve quantas foram marcadas."""
        marcadas = 0
        for vaga in vagas:
            entrada = self.ja_candidatado(vaga)
            if entrada:
                vaga.ja_candidatado_em = formatar_data_br(entrada.get("data", ""))
                marcadas += 1
            else:
                vaga.ja_candidatado_em = ""
        return marcadas

    # -- importação do registro em Markdown -----------------------------------

    def importar_registro_md(self, texto: str) -> int:
        """Semeia o histórico a partir do registro-candidaturas.md do serviço
        diário. Lê as seções de data (## dd/mm/aaaa ou ## aaaa-mm-dd) e as
        linhas de candidatura enviada; ignora puladas/eliminadas/duplicadas.
        URLs só entram se constarem na linha (nada é inventado). Empresa e
        cargo vêm dos dois primeiros trechos da linha, separados por – ou ,.
        Devolve quantas entradas novas entraram."""
        novas = 0
        data_secao = ""
        for linha in (texto or "").splitlines():
            secao = _DATA_SECAO_RE.match(linha.strip())
            if secao:
                if secao.group(1):
                    data_secao = f"{secao.group(1)}-{secao.group(2)}-{secao.group(3)}"
                else:
                    data_secao = f"{secao.group(6)}-{secao.group(5)}-{secao.group(4)}"
                continue
            conteudo = linha.strip()
            if not conteudo.startswith("- ") or not data_secao:
                continue
            conteudo = conteudo[2:].strip()
            if _NAO_ENVIADA_RE.search(normalizar_texto(conteudo)) or not _ENVIADA_RE.search(conteudo):
                continue
            url_achada = _URL_RE.search(conteudo)
            url = url_achada.group(0).rstrip(".,;") if url_achada else ""
            # Cargo e empresa: trechos antes do primeiro separador de status.
            base = re.split(r":\s*(?:enviad|confirmad)|\s+–\s+enviad|\s+-\s+enviad", conteudo, flags=re.IGNORECASE)[0]
            partes = [p.strip(" []") for p in re.split(r"\s+[–—-]\s+|,\s+", base) if p.strip()]
            cargo = partes[0] if partes else ""
            empresa = partes[1] if len(partes) > 1 else ""
            # Trecho que é cidade/salário/portal não vira empresa.
            if empresa and (re.search(
                    r"R\$|/rio\b|rio de janeiro|nova iguacu|duque de caxias|sao goncalo|"
                    r"sao joao de meriti|niteroi|jacarepagua|barra da tijuca|tijuca|botafogo|"
                    r"benfica|bonsucesso|paciencia|olaria|cascadura|santissimo|riachuelo|"
                    r"ilha do governador|taquara|freguesia|pavuna|recreio|ipanema|laranjeiras|"
                    r"vila valqueire|quintino|penha|caju|mage|itaguai|engenho de dentro|"
                    r"jardim primavera|centro|riovagas|gupy|catho|infojobs|pandape|"
                    r"empregando|trampo|descartad",
                    normalizar_texto(empresa))):
                empresa = ""
            if re.match(r"(?i)cpd\s*:|total\b", cargo):
                continue
            if self.registrar(url=url, empresa=empresa, cargo=cargo,
                              data_candidatura=data_secao, fonte="registro-md",
                              permitir_sem_chave=True):
                novas += 1
        return novas
