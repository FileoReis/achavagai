"""API do AchaVagAI para o app (PWA).

Expõe o mesmo motor do CLI (main.py) de forma assíncrona, porque a busca
completa leva minutos:

    POST /buscar        inicia uma busca e devolve o id
    GET  /buscar/{id}   status, progresso por fonte e resultado
    GET  /healthz       saúde do serviço (sem autenticação)

Autenticação: token simples no cabeçalho ``X-AchaVagAI-Token`` (ou
``Authorization: Bearer ...``), definido na variável de ambiente
``ACHAVAGAI_API_TOKEN`` do servidor. Sem essa variável, a API recusa
buscas (fail-closed), para nunca ficar aberta por esquecimento.

As chaves de IA/Jooble ficam só no servidor (variáveis de ambiente ou
.env local) e nunca são devolvidas nas respostas.

Uso local:  uvicorn api:app --host 0.0.0.0 --port 8000
Render:     start command usa $PORT (veja render.yaml).
"""

from __future__ import annotations

import os
import re
import secrets
import threading
import time
import uuid
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

import ia
import main as motor
from filtros import (
    dividir_palavras_chave,
    enriquecer_vaga,
    filtrar_cargos_indesejados,
    filtrar_encerradas,
    filtrar_por_data,
    filtrar_por_regiao,
    filtrar_vagas_pcd,
    idade_em_dias,
    motivo_cargo_indesejado,
    motivo_de_encerramento,
    motivo_vaga_pcd,
    normalizar_texto,
    remover_duplicadas,
)
from habilitacao import filtrar_por_habilitacao, motivo_de_eliminacao
from intencao_busca import filtrar_por_intencao
from matcher import MOTIVO_SEM_IA, ranquear_detalhado, ranquear_por_similaridade

app = FastAPI(title="AchaVagAI API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # o token é a barreira; o app roda em outro domínio
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# Perfil padrão (resumo público do currículo, sem telefone/e-mail/CPF).
# O app pode mandar outro texto em ``curriculo_texto``.
PERFIL_PADRAO = (
    "Leandro Reis dos Santos, Nova Iguaçu, RJ. Operador de Computador e Auxiliar "
    "de CPD (sub-encarregado) em rede de supermercados Casas Guanabara de 2009 a "
    "2012: lançamento de notas fiscais, controle de estoque, manutenção de rede e "
    "supervisão de equipe. Gerente Operacional em fábrica de cosméticos de 2025 a "
    "2026: gestão de equipes, controle de ponto, notas fiscais, estoque e "
    "expedição. Motorista de carga e distribuição e motorista de aplicativo. "
    "Promotor de vendas e consultor especialista Motorola e Samsung. Ensino médio "
    "completo, SENAI Montagem e Manutenção de Micros e Redes, especializações "
    "Intel, Samsung e Motorola. CNH AB com EAR. Inglês intermediário e espanhol "
    "com vivência na Argentina. Pacote Office, Windows, Linux, HTML e Python."
)


class PedidoBusca(BaseModel):
    cidade: str = "Rio de Janeiro"
    cargos: list[str] = Field(
        default_factory=lambda: ["Auxiliar de CPD", "Auxiliar Administrativo", "Motorista"]
    )
    dias: int = 2
    cnh: str = "AB"
    descartar_cnh_fora: bool = True
    descartar_pcd_exclusiva: bool = True
    descartar_cargos_indesejados: bool = True
    prioridade_cpd: bool = True
    meta: int = 15
    curriculo_texto: Optional[str] = None


_buscas: dict[str, dict] = {}
_trava = threading.Lock()
_SALARIO_RE = re.compile(r"R\$\s?[\d.]+(?:,\d{2})?(?:\s*(?:a|até|-)\s*R?\$?\s?[\d.]+(?:,\d{2})?)?")


def _exigir_token(token: Optional[str], authorization: Optional[str]) -> None:
    esperado = os.environ.get("ACHAVAGAI_API_TOKEN", "").strip()
    if not esperado:
        raise HTTPException(503, "API sem token configurado no servidor (ACHAVAGAI_API_TOKEN).")
    recebido = (token or "").strip()
    if not recebido and authorization and authorization.lower().startswith("bearer "):
        recebido = authorization[7:].strip()
    if not recebido or not secrets.compare_digest(recebido, esperado):
        raise HTTPException(401, "Token de acesso inválido ou ausente.")


def _eh_cpd(titulo: str) -> bool:
    # CPD é o cargo alvo; PCD (exclusiva) é outra coisa e já foi descartada.
    return bool(re.search(r"\bcpd\b", normalizar_texto(titulo or "")))


def _salario(vaga) -> str:
    for campo in ("salario", "faixa_salarial"):
        valor = getattr(vaga, campo, "")
        if valor:
            return str(valor)
    achado = _SALARIO_RE.search(getattr(vaga, "descricao", "") or "")
    return achado.group(0) if achado else ""


def _vaga_json(vaga, nota: float, motivo: str) -> dict:
    return {
        "titulo": vaga.titulo,
        "empresa": vaga.empresa,
        "cidade": vaga.cidade,
        "salario": _salario(vaga),
        "data_publicacao": vaga.data_publicacao,
        "idade_dias": idade_em_dias(vaga.data_publicacao),
        "fonte": vaga.fonte,
        "link": vaga.link,
        "nota": round(float(nota), 1),
        "motivo": motivo,
        "avaliada_por_ia": motivo != MOTIVO_SEM_IA,
        "cpd": _eh_cpd(vaga.titulo),
        "termo_busca": getattr(vaga, "termo_busca", ""),
        "ja_candidatado": bool(getattr(vaga, "ja_candidatado_em", "")),
        "ja_candidatado_em": getattr(vaga, "ja_candidatado_em", "") or None,
        "descricao": (vaga.descricao or "")[:1200],
    }


def _rodar_busca(busca_id: str, pedido: PedidoBusca) -> None:
    def atualizar(**campos) -> None:
        with _trava:
            _buscas[busca_id].update(campos)

    try:
        atualizar(status="rodando", etapa="buscando_fontes")
        filtros = {
            "cidade": pedido.cidade,
            "bairro": "",
            "palavra_chave": ", ".join(pedido.cargos),
            "dias": str(pedido.dias),
        }
        fontes = motor._montar_fontes(filtros)
        atualizar(fontes=[{"nome": nome, "status": "rodando", "vagas": None} for nome, _ in fontes])

        def ao_concluir_fonte(resultado: dict) -> None:
            with _trava:
                for fonte in _buscas[busca_id]["fontes"]:
                    if fonte["nome"] == resultado["nome"]:
                        fonte["status"] = "concluida"
                        fonte["vagas"] = len(resultado.get("vagas") or [])
                        if resultado.get("erros"):
                            fonte["erros"] = [str(e)[:200] for e in resultado["erros"][:3]]

        bruto = motor.buscar_todas_vagas(filtros, ao_concluir_fonte=ao_concluir_fonte)
        vagas = remover_duplicadas(bruto)
        atualizar(etapa="filtrando", total_bruto=len(bruto), total_sem_duplicadas=len(vagas))

        for vaga in vagas:
            enriquecer_vaga(vaga)
        termos = dividir_palavras_chave(filtros["palavra_chave"])
        descartes: dict[str, int] = {}
        if termos:
            vagas, fora = filtrar_por_intencao(vagas, termos)
            descartes["fora_dos_cargos"] = len(fora)
        if pedido.dias:
            vagas, antigas, _sem_data = filtrar_por_data(vagas, pedido.dias)
            descartes["publicadas_ha_mais_de_dias"] = antigas
        vagas, encerradas = filtrar_encerradas(vagas)
        descartes["encerradas"] = len(encerradas)
        vagas, fora_regiao = filtrar_por_regiao(vagas)
        descartes["fora_da_regiao"] = fora_regiao

        categorias = [c for c in re.split(r"[^A-Ea-e]+", pedido.cnh.upper()) if c]
        categorias = [letra for grupo in categorias for letra in grupo]
        if pedido.descartar_cnh_fora and categorias:
            vagas, sem_cnh = filtrar_por_habilitacao(vagas, categorias)
            descartes["cnh_fora"] = len(sem_cnh)
        if pedido.descartar_pcd_exclusiva:
            vagas, pcd = filtrar_vagas_pcd(vagas)
            descartes["pcd_exclusiva"] = len(pcd)
        if pedido.descartar_cargos_indesejados:
            vagas, indesejadas = filtrar_cargos_indesejados(vagas)
            descartes["cargos_indesejados"] = len(indesejadas)
        # Melhoria 1: confirmar data real das sem data mais bem ranqueadas.
        if pedido.dias and vagas:
            import descricoes
            from cache_local import CacheDescricoes

            texto_pre = (pedido.curriculo_texto or "").strip() or PERFIL_PADRAO
            sem_data_ordenadas = [
                vaga for vaga, _n, _m in ranquear_por_similaridade(texto_pre, vagas)
                if idade_em_dias(getattr(vaga, "data_publicacao", "")) is None
            ]
            if sem_data_ordenadas:
                ids_sem_data = {id(v) for v in sem_data_ordenadas}
                vagas, stats_datas = descricoes.confirmar_datas_sem_data(
                    sem_data_ordenadas + [v for v in vagas if id(v) not in ids_sem_data],
                    dias_maximo=pedido.dias,
                    cache=CacheDescricoes(motor.BASE_DIR / ".achavagai_cache_descricoes.json"),
                )
                descartes["antigas_apos_confirmar_data"] = stats_datas["antigas_descartadas"]
                descartes["datas_confirmadas_na_pagina"] = stats_datas["datas_confirmadas"]
        # Melhoria 2: marcar já candidatadas (continuam no resultado, sinalizadas).
        try:
            from candidaturas import HistoricoCandidaturas

            HistoricoCandidaturas(
                motor.BASE_DIR / motor._cfg("CANDIDATURAS_ARQUIVO", "historico_candidaturas.json")
            ).marcar(vagas)
        except Exception:
            pass
        atualizar(descartes=descartes, total_elegiveis=len(vagas))

        def regra_depois_da_leitura(vaga) -> Optional[str]:
            if pedido.descartar_cnh_fora and categorias:
                motivo = motivo_de_eliminacao(vaga, categorias)
                if motivo:
                    return motivo
            if pedido.descartar_pcd_exclusiva:
                motivo = motivo_vaga_pcd(vaga)
                if motivo:
                    return motivo
            if pedido.descartar_cargos_indesejados:
                motivo = motivo_cargo_indesejado(vaga)
                if motivo:
                    return motivo
            if pedido.dias:
                idade = idade_em_dias(getattr(vaga, "data_publicacao", ""))
                if idade is not None and idade > pedido.dias:
                    return f"publicada há {idade} dias (o limite é {pedido.dias})"
            return motivo_de_encerramento(vaga)

        texto_curriculo = (pedido.curriculo_texto or "").strip() or PERFIL_PADRAO
        atualizar(etapa="avaliando_ia")
        provedor = ia.provedor_disponivel()
        usou_ia = False
        if provedor and vagas:
            contexto = {
                "cidade": pedido.cidade,
                "bairro": "",
                "uf": motor.UF_ALVO,
                "cnh": ", ".join(categorias),
                "termos_busca": termos,
                "experiencia_cpd_comprovada": True,
                "experiencia_conducao_comprovada": True,
            }

            def analise_profunda(vagas_para_ia: list) -> None:
                atualizar(etapa="lendo_descricoes")
                import descricoes
                from cache_local import CacheDescricoes

                descricoes.enriquecer_descricoes(
                    vagas_para_ia,
                    cache=CacheDescricoes(motor.BASE_DIR / ".achavagai_cache_descricoes.json"),
                )
                atualizar(etapa="avaliando_ia")

            resultado = ranquear_detalhado(
                texto_curriculo,
                vagas,
                contexto=contexto,
                antes_da_ia=analise_profunda,
                ao_avancar=lambda feitos, total: atualizar(
                    etapa="avaliando_ia", lotes_ia={"feitos": feitos, "total": total}
                ),
                eliminatoria=regra_depois_da_leitura,
            )
            ranking = resultado.ranking_completo or resultado.ranking
            usou_ia = bool(resultado.usou_ia)
            eliminadas = len(resultado.eliminadas or [])
        elif vagas:
            ranking = [
                (vaga, nota, MOTIVO_SEM_IA)
                for vaga, nota, _ in ranquear_por_similaridade(texto_curriculo, vagas)
            ]
            eliminadas = 0
        else:
            ranking, eliminadas = [], 0

        itens = [_vaga_json(vaga, nota, motivo) for vaga, nota, motivo in ranking]
        if pedido.prioridade_cpd:
            itens.sort(key=lambda item: (not item["cpd"], -item["nota"]))
        else:
            itens.sort(key=lambda item: -item["nota"])
        atualizar(
            status="concluida",
            etapa="pronto",
            usou_ia=usou_ia,
            provedor_ia=ia.nome_provedor() if provedor else None,
            avaliadas_por_ia=sum(1 for item in itens if item["avaliada_por_ia"]),
            eliminadas_depois_da_leitura=eliminadas,
            vagas_cpd=sum(1 for item in itens if item["cpd"]),
            resultado=itens,
            concluida_em=time.time(),
        )
    except Exception as erro:  # a busca não pode derrubar o serviço
        atualizar(status="erro", etapa="erro", erro=f"{type(erro).__name__}: {erro}"[:500])


@app.get("/healthz")
def healthz() -> dict:
    return {
        "ok": True,
        "servico": "achavagai-api",
        "ia_disponivel": bool(ia.provedor_disponivel()),
        "token_configurado": bool(os.environ.get("ACHAVAGAI_API_TOKEN", "").strip()),
    }


@app.post("/buscar", status_code=202)
def iniciar_busca(
    pedido: PedidoBusca,
    x_achavagai_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> dict:
    _exigir_token(x_achavagai_token, authorization)
    if not [c for c in pedido.cargos if c.strip()]:
        raise HTTPException(422, "Informe ao menos um cargo.")
    busca_id = uuid.uuid4().hex[:16]
    with _trava:
        _buscas[busca_id] = {
            "id": busca_id,
            "status": "na_fila",
            "etapa": "na_fila",
            "fontes": [],
            "parametros": pedido.model_dump(exclude={"curriculo_texto"}),
            "criada_em": time.time(),
            "resultado": None,
        }
    threading.Thread(target=_rodar_busca, args=(busca_id, pedido), daemon=True).start()
    return {"id": busca_id, "status": "na_fila"}


@app.get("/buscar/{busca_id}")
def consultar_busca(
    busca_id: str,
    x_achavagai_token: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
) -> dict:
    _exigir_token(x_achavagai_token, authorization)
    with _trava:
        busca = _buscas.get(busca_id)
        if busca is None:
            raise HTTPException(404, "Busca não encontrada (o serviço pode ter reiniciado).")
        return dict(busca)
