"""Política local de domínios que o AchaVagAI não deve oferecer ao usuário.

A lista é intencionalmente pequena e explícita. Ela protege tanto resultados
coletados diretamente quanto links externos de agregadores/redirecionadores.
"""
from __future__ import annotations

from urllib.parse import urlsplit

DOMINIOS_BLOQUEADOS = ("netvagas.com.br",)


def dominio_bloqueado(url: str) -> bool:
    """Retorna True se o hostname for um domínio bloqueado ou seu subdomínio."""
    try:
        host = (urlsplit(str(url or "").strip()).hostname or "").rstrip(".").casefold()
    except (TypeError, ValueError):
        return False
    if not host:
        return False
    return any(host == dominio or host.endswith("." + dominio) for dominio in DOMINIOS_BLOQUEADOS)
