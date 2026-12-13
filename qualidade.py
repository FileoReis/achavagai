"""
qualidade.py
Ajuste determinístico de qualidade do anúncio sobre a nota do ranking.

A nota da IA (ou a similaridade local) mede aderência ao currículo. Este módulo
mede outra coisa: o quanto o anúncio é completo e confiável para decidir.
Vaga sem salário, sem cidade ou com descrição vaga demais desce; vaga com
cargo batendo com o termo buscado, CNH compatível e cidade próxima sobe.

O ajuste é pequeno de propósito (limitado a ±12 pontos): ele desempata e
organiza o topo, sem esconder uma vaga muito aderente só porque o anúncio é
ruim, nem promover uma vaga fraca só porque o anúncio é bonito.

Cada ajuste gera uma explicação curta e legível ("Por que nesta posição"),
exibida no HTML e no Excel.
"""
from __future__ import annotations

import re
import unicodedata

LIMITE_AJUSTE = 12.0

_RE_SALARIO = re.compile(
    r"r\$\s*\d|sal[aá]rio\s*(de|:)?\s*r?\$?\s*\d|remunera[cç][aã]o\s*(de|:)",
    re.IGNORECASE,
)


def _norm(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in texto if not unicodedata.combining(c)).lower()


def _tem_salario(vaga) -> bool:
    for campo in ("salario", "faixa_salarial"):
        if str(getattr(vaga, campo, "") or "").strip():
            return True
    return bool(_RE_SALARIO.search(str(getattr(vaga, "descricao", "") or "")))


def ajuste_qualidade(vaga, contexto: dict | None = None) -> tuple[float, str]:
    """Devolve (ajuste_em_pontos, explicação curta) para uma vaga."""
    contexto = contexto or {}
    delta = 0.0
    motivos: list[str] = []

    # Salário informado ajuda a decidir sem abrir o anúncio.
    if _tem_salario(vaga):
        delta += 3
        motivos.append("salário informado")
    else:
        delta -= 4
        motivos.append("sem salário informado")

    # Cidade: ausente penaliza; mesma cidade da busca ou perto premia.
    cidade = str(getattr(vaga, "cidade", "") or "").strip()
    cidade_base = str(contexto.get("cidade", "") or "").strip()
    if not cidade:
        delta -= 5
        motivos.append("sem cidade no anúncio")
    elif cidade_base and _norm(cidade).split(",")[0].strip() == _norm(cidade_base).split(",")[0].strip():
        delta += 4
        motivos.append(f"na cidade da busca ({cidade_base})")
    elif cidade_base:
        try:
            from geografia import distancia_km

            km = distancia_km(cidade_base, cidade)
        except Exception:
            km = None
        if km is not None and km <= 30:
            delta += 3
            motivos.append(f"perto da cidade da busca (≈{km:.0f} km)")
        elif km is not None and km > 100:
            delta -= 4
            motivos.append(f"longe da cidade da busca (≈{km:.0f} km)")

    # Descrição: curta demais não dá para confiar; completa ajuda.
    descricao = str(getattr(vaga, "descricao", "") or "").strip()
    if len(descricao) < 120:
        delta -= 6
        motivos.append("descrição muito curta")
    elif len(descricao) < 400:
        delta -= 3
        motivos.append("descrição curta")
    elif len(descricao) >= 800:
        delta += 2
        motivos.append("descrição completa")

    # Cargo batendo com o termo buscado.
    termo = _norm(getattr(vaga, "termo_busca", "") or "")
    titulo = _norm(getattr(vaga, "titulo", "") or "")
    palavras = [p for p in re.findall(r"[a-z0-9]+", termo) if len(p) > 2]
    if palavras:
        acertos = sum(1 for p in palavras if p in titulo)
        if acertos / len(palavras) >= 0.5:
            delta += 5
            motivos.append("cargo bate com o termo buscado")

    # CNH exigida e compatível com a do candidato.
    cnh = str(contexto.get("cnh", "") or "").strip()
    if cnh:
        try:
            from habilitacao import exigencias_da_vaga, motivo_de_eliminacao

            categorias = tuple(c for c in cnh.upper() if c in "ABCDE")
            if categorias and exigencias_da_vaga(vaga) and motivo_de_eliminacao(vaga, categorias) is None:
                delta += 4
                motivos.append(f"CNH {cnh.upper()} compatível com a exigência")
        except Exception:
            pass

    delta = max(-LIMITE_AJUSTE, min(LIMITE_AJUSTE, delta))
    sinal = f"{delta:+.0f} pts" if delta else "sem ajuste"
    explicacao = f"Qualidade do anúncio ({sinal}): " + "; ".join(motivos) + "."
    return delta, explicacao


def aplicar_qualidade(ranking: list[tuple], contexto: dict | None = None) -> list[tuple]:
    """Guarda a explicação em `vaga.explicacao_ranking` e reordena por
    nota + ajuste de qualidade. A nota exibida NÃO muda: ela continua sendo
    a nota da IA (ou a similaridade local), comparável com a nota mínima;
    a qualidade do anúncio só influencia a posição na lista."""
    ajustado = []
    for vaga, nota, motivo in ranking:
        delta, explicacao = ajuste_qualidade(vaga, contexto)
        try:
            vaga.explicacao_ranking = explicacao
        except Exception:
            pass
        ajustado.append((float(nota) + delta, vaga, nota, motivo))
    ajustado.sort(key=lambda item: item[0], reverse=True)
    return [(vaga, nota, motivo) for _ordem, vaga, nota, motivo in ajustado]
