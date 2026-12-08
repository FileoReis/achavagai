"""Servidor local e privado para recursos interativos do painel AchaVagAI.

Usa somente a biblioteca padrão para HTTP/SQLite. Escuta exclusivamente em
127.0.0.1; não publica dados na rede. O HTML pode ser aberto diretamente, mas
este servidor habilita persistência SQLite e análises sob demanda via IA.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

from dotenv import load_dotenv

from carreira_store import CareerStore, STATUS_VALIDOS
from geografia import distancia_km

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _safe_text(value, limit=5000):
    return re.sub(r"\x00", "", str(value or ""))[:limit]


def _normalizar_evidencia(value: str) -> str:
    import unicodedata
    text = unicodedata.normalize("NFD", str(value or "").casefold())
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", text)).strip()


def _trechos_comprovaveis(profile: dict) -> list[dict]:
    """Retorna somente frases concretas que já vieram do currículo estruturado."""
    allowed = []
    for exp in profile.get("experiencias_relevantes", []) if isinstance(profile.get("experiencias_relevantes"), list) else []:
        if not isinstance(exp, dict):
            continue
        cargo = _safe_text(exp.get("cargo"), 120)
        for field in ("evidencias", "atividades"):
            values = exp.get(field, [])
            if not isinstance(values, list):
                continue
            for value in values:
                phrase = _safe_text(value, 240).strip()
                if len(_normalizar_evidencia(phrase)) >= 16:
                    allowed.append({"cargo": cargo, "trecho": phrase})
    for value in profile.get("formacao", []) if isinstance(profile.get("formacao"), list) else []:
        phrase = _safe_text(value, 200).strip()
        if len(_normalizar_evidencia(phrase)) >= 16:
            allowed.append({"cargo": "Formação", "trecho": phrase})
    return allowed[:60]


def _perfil_tem_evidencia_experiencia(profile: dict, area: str) -> bool:
    """Flags explícitas do parser prevalecem; não inferimos experiência de habilidades genéricas."""
    if area == "motorista":
        return bool(profile.get("experiencia_conducao_comprovada"))
    if area == "cpd":
        return bool(profile.get("experiencia_cpd_comprovada"))
    return False


def _profile_hash(profile: dict) -> str:
    raw = json.dumps(profile or {}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _advice_cache_key(profile_hash: str, job: dict) -> str:
    """Invalida o cache quando descrição, requisitos ou dados essenciais da vaga mudam."""
    material = {
        "profile": profile_hash,
        "title": _safe_text(job.get("title"), 240),
        "company": _safe_text(job.get("company"), 180),
        "city": _safe_text(job.get("city"), 160),
        "description": _safe_text(job.get("description"), 12000),
        "requirements": _safe_text(job.get("requirements"), 5000),
        "url": _safe_text(job.get("url"), 1000),
    }
    raw = json.dumps(material, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


from consultor import _analisar_localmente, _analisar_com_ia


class PainelHandler(BaseHTTPRequestHandler):
    server_version = "AchaVagAI-Local/1.0"

    @property
    def ctx(self):
        return self.server.context

    def log_message(self, fmt, *args):
        # Evita imprimir query strings ou dados do usuário no terminal.
        print("[Painel local] " + (fmt % args).split("?")[0], flush=True)

    def _json(self, status: int, payload: dict):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _origin_ok(self):
        host = self.headers.get("Host", "").split(":", 1)[0].strip("[]").casefold()
        if host not in {"127.0.0.1", "localhost"}:
            return False
        origin = self.headers.get("Origin")
        if not origin:
            return True
        allowed = {
            f"http://127.0.0.1:{self.server.server_port}",
            f"http://localhost:{self.server.server_port}",
        }
        return origin in allowed

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length < 1 or length > 64000:
            raise ValueError("Corpo da solicitação vazio ou grande demais.")
        data = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Formato de dados inválido.")
        return data

    def do_GET(self):
        host = self.headers.get("Host", "").split(":", 1)[0].strip("[]").casefold()
        if host not in {"127.0.0.1", "localhost"}:
            return self._json(403, {"error": "host_forbidden"})
        parsed = urlsplit(self.path)
        if parsed.path == "/api/health":
            return self._json(200, {"ok": True, "mode": "localhost", "ai": self.ctx["ai_available"]})
        if parsed.path == "/api/tracker":
            return self._json(200, {"items": self.ctx["store"].listar(), "summary": self.ctx["store"].resumo()})
        if parsed.path == "/api/summary":
            return self._json(200, self.ctx["store"].resumo())
        if parsed.path == "/api/research-history":
            return self._json(200, {"items": self.ctx["store"].pesquisas_recentes(20)})
        if parsed.path == "/api/events":
            job_id = parse_qs(parsed.query).get("job_id", [""])[0]
            return self._json(200, {"events": self.ctx["store"].eventos(job_id)})
        if parsed.path not in {"/", "/index.html"}:
            return self._json(404, {"error": "not_found"})
        try:
            raw = self.ctx["html"].read_bytes()
        except OSError:
            return self._json(404, {"error": "html_not_found"})
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        if not self._origin_ok():
            return self._json(403, {"error": "origin_forbidden"})
        parsed = urlsplit(self.path)
        try:
            data = self._read_json()
            if parsed.path == "/api/tracker":
                saved = self.ctx["store"].atualizar(data)
                return self._json(200, {"ok": True, "item": saved})
            if parsed.path == "/api/advice":
                job_id = str(data.get("job_id") or "")
                job = self.ctx["jobs"].get(job_id)
                if not job:
                    return self._json(404, {"error": "job_not_found"})
                cache_key = _advice_cache_key(self.ctx["profile_hash"], job)
                cached = self.ctx["store"].obter_conselho(job_id, cache_key)
                if cached:
                    return self._json(200, {"ok": True, "cached": True, "advice": cached})
                advice = _analisar_com_ia(job, self.ctx["profile"])
                self.ctx["store"].guardar_conselho(job_id, cache_key, advice)
                return self._json(200, {"ok": True, "cached": False, "advice": advice})
            return self._json(404, {"error": "not_found"})
        except ValueError as erro:
            return self._json(400, {"error": str(erro)})
        except Exception as erro:
            return self._json(500, {"error": f"{type(erro).__name__}: {str(erro)[:240]}"})

    def do_OPTIONS(self):
        return self._json(405, {"error": "method_not_allowed"})


def criar_servidor(html_path: Path, db_path: Path, data_path: Path, port: int = 0, ai_available: bool | None = None):
    """Cria o servidor local sem iniciá-lo; útil também para testes automatizados."""
    html_path = Path(html_path).resolve()
    data_path = Path(data_path).resolve()
    if not html_path.is_file():
        raise FileNotFoundError(f"Painel HTML não encontrado: {html_path}")
    if not data_path.is_file():
        raise FileNotFoundError(f"Dados do painel não encontrados: {data_path}")
    payload = json.loads(data_path.read_text(encoding="utf-8"))
    jobs = {str(j.get("id")): j for j in payload.get("jobs", []) if isinstance(j, dict) and j.get("id")}
    profile = payload.get("profile") if isinstance(payload.get("profile"), dict) else {}
    store = CareerStore(db_path)
    store.registrar_vagas(list(jobs.values()))
    store.registrar_pesquisa(payload)
    if ai_available is None:
        try:
            import ia
            ai_available = bool(ia.provedor_disponivel())
        except Exception:
            ai_available = False
    context = {"html": html_path, "data": data_path, "jobs": jobs, "profile": profile,
               "profile_hash": _profile_hash(profile), "store": store, "ai_available": bool(ai_available)}
    server = ThreadingHTTPServer(("127.0.0.1", int(port)), partial(PainelHandler))
    server.context = context
    server.daemon_threads = True
    return server


def iniciar(html_path: Path, db_path: Path, data_path: Path, port: int = 8765, browser: str | None = None):
    server = criar_servidor(html_path, db_path, data_path, port)
    url = f"http://127.0.0.1:{server.server_port}/"
    print("\nAchaVagAI | Plataforma local de carreira", flush=True)
    print(f"Painel: {url}", flush=True)
    print(f"Acompanhamento salvo em: {Path(db_path).resolve()}", flush=True)
    print("Servidor acessível somente neste computador. Pressione Ctrl+C nesta janela para encerrar.\n", flush=True)
    if browser and Path(browser).is_file():
        subprocess.Popen([str(Path(browser)), url], close_fds=True)
    else:
        webbrowser.open_new(url)
    try:
        server.serve_forever(poll_interval=0.4)
    except KeyboardInterrupt:
        print("\nEncerrando painel local...", flush=True)
    finally:
        server.shutdown()
        server.server_close()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Painel local privado do AchaVagAI")
    parser.add_argument("--html", required=True, help="HTML gerado pelo AchaVagAI")
    parser.add_argument("--data", default=None, help="JSON estruturado ao lado do HTML")
    parser.add_argument("--db", default=None, help="Banco SQLite de candidaturas")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--browser", default=None, help="Caminho para o navegador a abrir")
    args = parser.parse_args(argv)
    html_path = Path(args.html).expanduser().resolve()
    data_path = Path(args.data).expanduser().resolve() if args.data else html_path.with_suffix(".json")
    db_path = Path(args.db).expanduser().resolve() if args.db else html_path.parent / "carreira.sqlite3"
    if args.port == 8765:
        # Porta ocupada é comum quando outro painel já está aberto: permite uma efêmera.
        import socket
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", 8765))
            except OSError:
                args.port = 0
    iniciar(html_path, db_path, data_path, args.port, args.browser)

if __name__ == "__main__":
    main()
