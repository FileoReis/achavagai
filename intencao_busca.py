"""Validação local e conservadora da intenção da busca.

Normaliza acentos, espaços e títulos concatenados por alguns portais. Siglas curtas
como CPD continuam exigindo correspondência exata para não confundir CPD com PCD.

Também reconhece famílias de cargos: quem procura "Auxiliar de CPD" também quer
"Operador de CPD"; quem procura "Auxiliar Administrativo" também quer "Assistente
Administrativa"; quem procura "Motorista Categoria B" também quer "Motorista
Entregador". A mesma família gera os termos alternativos consultados nos portais
(``aliases_por_termo``), porque vários portais regionais fazem busca literal e
não encontram o cargo quando o anúncio usa outro nome para a mesma função.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or ""))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", texto.lower()).strip()


def _compactar(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", normalizar(texto))


@dataclass(frozen=True)
class Intencao:
    termo_original: str
    padroes: tuple[str, ...]
    exige_correspondencia_exata: bool = True
    compacto: tuple[str, ...] = ()


_PADROES_ESPECIAIS: dict[str, tuple[str, ...]] = {
    "cpd": (
        r"\bcpd\b",
        r"\bcentral de processamento de dados\b",
        r"\bcentro de processamento de dados\b",
        # Em supermercados e varejo, a função de CPD costuma ser anunciada
        # como "operador de sistemas".
        r"\boperador(?:a)? de sistemas\b",
    ),
    "informatica": (
        # Sufixos comuns de nível/turno que alguns portais juntam ao cargo:
        # "Técnico deInformaticaN1", "Analista InformaticaJR" etc.
        r"\binformatica(?:n[0-9]+|jr|junior|pleno|senior|sr)?\b",
        r"\btecnic[oa] de\s*informatica(?:n[0-9]+|jr|junior|pleno|senior|sr)?\b",
        r"\btecnic[oa] em\s*informatica(?:n[0-9]+|jr|junior|pleno|senior|sr)?\b",
        r"\b(?:analista|assistente|auxiliar|operador)\s*de\s*informatica(?:n[0-9]+|jr|junior|pleno|senior|sr)?\b",
        r"\btecnic[oa] de\s*ti(?:\s*(?:jr|junior|pleno|senior|sr))?\b",
        r"\btecnic[oa] em\s*ti(?:\s*(?:jr|junior|pleno|senior|sr))?\b",
        r"\banalista de\s*ti(?:\s*(?:jr|junior|pleno|senior|sr))?\b",
        r"\bassistente de\s*ti\b",
        r"\btecnic[oa] de suporte\b",
        r"\banalista de suporte(?: tecnico)?(?: de)?\s*ti\b",
        r"\bsuporte (?:tecnico )?(?:de )?ti\b",
        r"\bsuporte tecnico em informatica\b",
        r"\bhelp ?desk\b",
        r"\bservice desk\b",
        r"\bmanutencao de (?:microcomputadores|computadores|micros)\b",
        r"\binfraestrutura de ti\b",
        r"\bredes de computadores\b",
    ),
    "motorista": (
        # Prefixo deliberado: cobre "MotoristaCarga" e "Motoristade Caminhão".
        r"\bmotorista",
        r"\bcondutor(?:a)?\b",
        r"\bentregador(?:a)?\b",
        r"\bmotoboy\b",
        r"\bmotofretista\b",
    ),
    "administrativo": (
        # Auxiliar e assistente são usados como sinônimos nos anúncios, nos
        # dois gêneros. "Auxiliar de escritório" é a mesma função em empresas
        # menores.
        r"\b(?:auxiliar|assistente)\s*administrativ[oa]\b",
        r"\b(?:auxiliar|assistente) de escritorio\b",
    ),
}

# Termos alternativos consultados nos portais para cada família, do mais
# provável para o menos. São nomes reais usados nos anúncios para a mesma
# função; a intenção acima continua sendo o filtro do que entra no resultado.
_ALIASES_POR_FAMILIA: dict[str, tuple[str, ...]] = {
    "cpd": (
        "Operador de CPD",
        "Auxiliar de CPD",
        "Assistente de CPD",
        "Supervisor de CPD",
        "Gerente de CPD",
        "Operador de Sistemas",
    ),
    "administrativo": (
        "Assistente Administrativo",
        "Auxiliar Administrativo",
        "Assistente Administrativa",
        "Auxiliar Administrativa",
        "Auxiliar de Escritório",
    ),
    "motorista": (
        "Motorista Entregador",
        "Motorista de Utilitários",
        "Motorista Categoria B",
        "Motorista de Entrega",
        "Condutor",
    ),
    "informatica": (
        "Técnico de Informática",
        "Técnico de Suporte",
        "Analista de TI",
        "Help Desk",
    ),
}


def familia_do_termo(termo: str) -> str | None:
    """Família de cargos de um termo pesquisado, ou None se não houver.

    Reconhece a família mesmo quando o termo é mais específico que a chave:
    "Auxiliar de CPD" e "Operador de CPD" são da família CPD; "Motorista
    Categoria B" é da família motorista. Antes, só o termo exato ("CPD",
    "Motorista") ativava os sinônimos, e o cargo completo caía na
    correspondência literal da frase.
    """
    canonico = normalizar(termo)
    if not canonico:
        return None
    if re.search(r"\bcpd\b", canonico) or "processamento de dados" in canonico:
        return "cpd"
    if re.search(r"\b(?:auxiliar|assistente)\s+administrativ[oa]\b", canonico):
        return "administrativo"
    # "Entregador" sozinho não vira família motorista: pode ser vaga de moto
    # ou bicicleta, e ampliar sem o usuário pedir mudaria a busca dele.
    if re.search(r"\b(?:motorista|condutor)\b", canonico):
        return "motorista"
    if canonico in _PADROES_ESPECIAIS:
        return canonico
    if re.search(r"\binformatica\b", canonico):
        return "informatica"
    return None


def aliases_por_termo(termos: list[str] | tuple[str, ...]) -> list[list[str]]:
    """Termos alternativos de cada termo pesquisado, na mesma ordem da entrada.

    Não repete nenhum termo já pesquisado (comparando sem acento/caixa) nem
    repete o mesmo alternativo para dois termos da mesma família. Termos sem
    família conhecida devolvem lista vazia: a busca continua literal.
    """
    ja_pesquisados = {normalizar(t) for t in termos if normalizar(t)}
    usados: set[str] = set()
    resultado: list[list[str]] = []
    for termo in termos:
        familia = familia_do_termo(termo)
        aliases: list[str] = []
        if familia:
            for alias in _ALIASES_POR_FAMILIA.get(familia, ()):
                chave = normalizar(alias)
                if chave in ja_pesquisados or chave in usados:
                    continue
                usados.add(chave)
                aliases.append(alias)
        resultado.append(aliases)
    return resultado


def compilar_intencoes(termos: list[str] | tuple[str, ...]) -> list[Intencao]:
    resultado: list[Intencao] = []
    vistos: set[str] = set()
    for termo in termos:
        original = str(termo or "").strip()
        canonico = normalizar(original)
        if not canonico or canonico in vistos:
            continue
        vistos.add(canonico)
        familia = familia_do_termo(original)
        especiais = _PADROES_ESPECIAIS.get(familia) if familia else None
        if especiais:
            # CPD não tem busca compacta/prefixal: isso preserva a diferença CPD/PCD.
            # Administrativo aceita título concatenado ("AssistenteAdministrativoI",
            # visto em anúncio real), que a regex com \b não reconhece.
            compactos = (
                "auxiliaradministrativo", "auxiliaradministrativa",
                "assistenteadministrativo", "assistenteadministrativa",
                "auxiliardeescritorio", "assistentedeescritorio",
            ) if familia == "administrativo" else ()
            resultado.append(Intencao(original, especiais, compacto=compactos))
            continue
        tokens = [t for t in canonico.split() if len(t) > 1]
        if not tokens:
            padroes = (rf"\b{re.escape(canonico)}\b",)
        else:
            frase = r"\b" + r"\s+".join(re.escape(t) for t in tokens) + r"\b"
            padroes = (frase,)
        compact = _compactar(canonico)
        # A alternativa compacta só é habilitada para frases com pelo menos 8
        # caracteres: reduz falsos positivos com siglas/termos curtos.
        compactos = (compact,) if len(compact) >= 8 else ()
        resultado.append(Intencao(original, padroes, compacto=compactos))
    return resultado


def _texto_corresponde(texto: str, intencoes: list[Intencao] | tuple[Intencao, ...]) -> bool:
    normal = normalizar(texto)
    compacto = _compactar(texto)
    for intencao in intencoes:
        if any(re.search(padrao, normal) for padrao in intencao.padroes):
            return True
        if intencao.compacto and any(p in compacto for p in intencao.compacto):
            return True
    return False


def vaga_corresponde_titulo(vaga, intencoes: list[Intencao] | tuple[Intencao, ...]) -> bool:
    """True somente quando o título da vaga corresponde ao cargo pesquisado."""
    return _texto_corresponde(getattr(vaga, "titulo", ""), intencoes)


def vaga_corresponde(vaga, intencoes: list[Intencao] | tuple[Intencao, ...]) -> bool:
    if not intencoes:
        return True
    # Só título e descrição. Cidade, empresa e termo de busca são metadados e
    # podem estar contaminados; não podem validar uma vaga irrelevante.
    titulo = getattr(vaga, "titulo", "") or ""
    descricao = getattr(vaga, "descricao", "") or ""
    return _texto_corresponde(titulo, intencoes) or _texto_corresponde(descricao, intencoes)


def filtrar_por_intencao(vagas: list, termos: list[str] | tuple[str, ...]) -> tuple[list, list]:
    """Retorna (mantidas, descartadas) pela aderência aos termos selecionados."""
    intencoes = compilar_intencoes(termos)
    if not intencoes:
        return list(vagas), []
    mantidas, descartadas = [], []
    for vaga in vagas:
        (mantidas if vaga_corresponde(vaga, intencoes) else descartadas).append(vaga)
    return mantidas, descartadas
