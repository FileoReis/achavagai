"""
cache_local.py
Cache persistente em disco (JSON local, ignorado pelo git) para descrições
de vagas já buscadas na análise profunda.

Guarda só texto público do anúncio (descrição + data de publicação),
indexado pelo hash do link normalizado. Nunca guarda segredos, chaves de
API nem dados do currículo. TTL configurável; pode ser desativado no
config.py (CACHE_DESCRICOES_ATIVO = False). Arquivo corrompido ou disco
recusando gravação nunca derruba a busca: o cache simplesmente não é usado.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

import config

VERSAO = 1


def _cfg(nome: str, padrao):
    return getattr(config, nome, padrao)


def _chave(url: str) -> str:
    try:
        from filtros import normalizar_link

        base = normalizar_link(url or "") or (url or "")
    except Exception:
        base = url or ""
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


class CacheDescricoes:
    def __init__(self, caminho: str | Path | None = None, ttl_dias: float | None = None,
                 ativo: bool | None = None, agora=None):
        self.ativo = bool(_cfg("CACHE_DESCRICOES_ATIVO", True) if ativo is None else ativo)
        self.ttl_segundos = float(
            ttl_dias if ttl_dias is not None else _cfg("CACHE_DESCRICOES_TTL_DIAS", 7)
        ) * 86400
        self.caminho = Path(caminho or _cfg("CACHE_DESCRICOES_ARQUIVO", ".achavagai_cache_descricoes.json"))
        self._agora = agora or time.time
        self.itens: dict[str, dict] = {}
        self._sujo = False
        if self.ativo:
            self._carregar()

    def _carregar(self) -> None:
        try:
            dados = json.loads(self.caminho.read_text(encoding="utf-8"))
            if dados.get("versao") == VERSAO and isinstance(dados.get("itens"), dict):
                self.itens = {k: v for k, v in dados["itens"].items() if isinstance(v, dict)}
        except (OSError, ValueError, AttributeError):
            self.itens = {}

    def obter(self, url: str) -> tuple[str, str] | None:
        """(descrição, data) em cache e dentro do TTL, ou None."""
        if not self.ativo or not url:
            return None
        item = self.itens.get(_chave(url))
        if not item:
            return None
        if self._agora() - float(item.get("ts", 0)) > self.ttl_segundos:
            return None
        descricao = str(item.get("descricao", "") or "")
        data = str(item.get("data", "") or "")
        if not descricao and not data:
            return None
        return descricao, data

    def guardar(self, url: str, descricao: str, data: str = "") -> None:
        if not self.ativo or not url or not ((descricao or "").strip() or (data or "").strip()):
            return
        self.itens[_chave(url)] = {
            "descricao": descricao[:20000],
            "data": data or "",
            "ts": self._agora(),
        }
        self._sujo = True

    def salvar(self) -> bool:
        if not self.ativo or not self._sujo:
            return False
        limite = self._agora() - self.ttl_segundos
        self.itens = {k: v for k, v in self.itens.items() if float(v.get("ts", 0)) >= limite}
        temporario = self.caminho.with_name(self.caminho.name + ".tmp")
        try:
            temporario.write_text(
                json.dumps({"versao": VERSAO, "itens": self.itens}, ensure_ascii=False),
                encoding="utf-8",
            )
            os.replace(temporario, self.caminho)
        except OSError:
            return False
        self._sujo = False
        return True
