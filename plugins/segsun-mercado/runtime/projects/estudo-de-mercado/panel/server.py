# -*- coding: utf-8 -*-
"""
server.py — Serviço HTTP local (loopback) do painel de Estudo de Mercado.

Uso (a partir do diretório main):
    python -B projects/estudo-de-mercado/panel/server.py --port 50686 \
        --ui <caminho/bundle.html> [--data-dir <dir>] [--scratch-dir <dir>]

Segurança:
- Bind exclusivo em 127.0.0.1; Host precisa ser 127.0.0.1:<porta> ou localhost:<porta>
  (bloqueia DNS rebinding) em TODAS as requisições.
- Gravações (POST/PUT) exigem Origin próprio, Content-Type application/json, Content-Length
  e Sec-Fetch-Site same-origin (quando enviado). Nenhum cabeçalho CORS é emitido.
- GET nunca altera estado; não há listagem de diretórios nem leitura de caminhos do cliente
  (a UI é um único arquivo fixado na inicialização).
- JSON estrito (sem NaN/Infinity/chaves duplicadas), limite de payload, erros {"error": "..."}
  sem stack trace.
"""

from __future__ import annotations

import argparse
import json
import re
import socket
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

PANEL_DIR = Path(__file__).resolve().parent
if str(PANEL_DIR) not in sys.path:
    sys.path.insert(0, str(PANEL_DIR))

import store as store_mod  # noqa: E402
from store import PanelError, PanelStore, strict_dumps, strict_loads  # noqa: E402

MAX_BODY = 256 * 1024
ITEM_PATH_RE = re.compile(r"^/api/items/([a-z0-9](?:[a-z0-9-]{0,78}[a-z0-9])?)$")

JSON_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
UI_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; "
          "font-src data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


class PanelHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, port: int, store: PanelStore, ui_path=None, execute_research=False):
        super().__init__(("127.0.0.1", port), PanelHandler)
        self.store = store
        self.ui_path = Path(ui_path).resolve() if ui_path else None
        real_port = self.server_address[1]
        self.port = real_port
        self.allowed_hosts = {f"127.0.0.1:{real_port}", f"localhost:{real_port}"}
        self.allowed_origins = {f"http://{h}" for h in self.allowed_hosts}
        from olist_execution import recover_running
        recover_running(store)
        from research_executor import ResearchExecutor
        self.executor = ResearchExecutor(store, enabled=execute_research, api_only=True)
        self.executor.start()

    def server_close(self):
        self.executor.stop()
        super().server_close()


class PanelHandler(BaseHTTPRequestHandler):
    server_version = "market-panel"
    sys_version = ""

    # ----- respostas -----
    def _common_headers(self, csp):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Content-Security-Policy", csp)

    def _send_json(self, status: int, obj) -> None:
        body = strict_dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._common_headers(JSON_CSP)
        self.end_headers()
        self.wfile.write(body)

    def _error(self, status: int, message: str) -> None:
        self.close_connection = True
        self._send_json(status, {"error": message})
        self.wfile.flush()
        # Rejeição precoce com corpo ainda em trânsito pode causar TCP reset no Windows.
        # Descartar sem interpretar, com teto de bytes/tempo: o limite aceito segue MAX_BODY.
        if not getattr(self, "_body_consumed", False):
            raw_length = self.headers.get("Content-Length", "0")
            remaining = min(int(raw_length), MAX_BODY * 2) if raw_length.isdigit() and len(raw_length) <= 10 else 0
            deadline = time.monotonic() + 0.25
            try:
                while remaining and time.monotonic() < deadline:
                    self.connection.settimeout(max(0.001, deadline - time.monotonic()))
                    chunk = self.rfile.read1(min(8192, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            except (OSError, socket.timeout):
                pass

    def log_message(self, fmt, *args):  # sem query/corpo nos logs
        try:
            path = urlsplit(self.path).path
        except Exception:  # pragma: no cover
            path = "?"
        sys.stderr.write(f"[painel] {self.command} {path} {args[1] if len(args) > 1 else ''}\n")

    # ----- guardas -----
    def _host_ok(self) -> bool:
        host = self.headers.get("Host")
        return isinstance(host, str) and host in self.server.allowed_hosts

    def _guard(self, write: bool, api: bool) -> bool:
        if not self._host_ok():
            self._error(403, "Host não permitido: acesse por http://127.0.0.1:<porta>/")
            return False
        site = self.headers.get("Sec-Fetch-Site")
        if api and site is not None and site not in ("same-origin", "none"):
            self._error(403, "Requisição de outro site bloqueada")
            return False
        if write:
            origin = self.headers.get("Origin")
            if origin not in self.server.allowed_origins:
                self._error(403, "Origem não permitida para gravação")
                return False
            if site is not None and site != "same-origin":
                self._error(403, "Gravação exige requisição same-origin")
                return False
        return True

    def _read_json_body(self):
        if self.headers.get("Transfer-Encoding"):
            raise PanelError(400, "Transfer-Encoding não suportado; envie Content-Length")
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype != "application/json":
            raise PanelError(400, "Content-Type deve ser application/json")
        length_raw = self.headers.get("Content-Length")
        if length_raw is None or not length_raw.isdigit():
            raise PanelError(400, "Content-Length obrigatório")
        length = int(length_raw)
        if length > MAX_BODY:
            self.close_connection = True
            raise PanelError(413, f"Payload acima de {MAX_BODY // 1024} KB")
        raw = self.rfile.read(length)
        self._body_consumed = True
        try:
            data = strict_loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, RecursionError):
            raise PanelError(400, "JSON inválido (estrito: sem NaN/Infinity ou chaves duplicadas)")
        if not isinstance(data, dict):
            raise PanelError(400, "Corpo deve ser um objeto JSON")
        return data

    def _run(self, fn):
        try:
            status, obj = fn()
            self._send_json(status, obj)
        except PanelError as exc:
            self._error(exc.status, exc.message)
        except Exception as exc:  # sem stack trace ou dados na resposta
            sys.stderr.write(f"[painel] erro interno: {type(exc).__name__}\n")
            self._error(500, "Erro interno do painel")

    # ----- métodos -----
    def do_GET(self):
        path = urlsplit(self.path).path
        api = path.startswith("/api/")
        if not self._guard(write=False, api=api):
            return
        if path == "/api/state":
            def state():
                value = self.server.store.public_state()
                value['executor'] = self.server.executor.status()
                return 200, value
            return self._run(state)
        if path == "/api/meta":
            def meta():
                m = self.server.store.meta()
                m["revision"] = self.server.store.read_state()["revision"]
                m['research_execution'] = self.server.executor.status()
                m['research_mode'] = self.server.executor.mode if self.server.executor.enabled else 'chat'
                m['olist_workflow'] = {'available':True,'mode':'strategy_approval_then_review_then_exact_confirmation','automatic_write':False,
                    'separate_strategy_approval':True,
                    'supports':['simple','kit','new_variations','existing_family_preserving_links'],
                    'requires_specific_review':['relink_existing_simple','convert_product_type','kit_variations_creation']}
                return 200, m
            return self._run(meta)
        if path in ("/", "/index.html"):
            return self._serve_ui()
        self._error(404, "Recurso não encontrado")

    def do_POST(self):
        path = urlsplit(self.path).path
        if not self._guard(write=True, api=True):
            return
        st = self.server.store
        routes = {
            "/api/olist/authorize": lambda b: (200, __import__('olist_api').start_authorization()),
            "/api/olist/connection": lambda b: (200, __import__('olist_api').OlistAPI().verify()),
            "/api/olist/organize": lambda b: (200, __import__('olist_organizer').start(st,b)),
            "/api/olist/lookup": lambda b: (200, __import__('olist_api').lookup(b)),
            "/api/olist/list-price/preview": lambda b: (200, __import__('olist_list_price').prepare(st,b)),
            "/api/olist/list-price/confirm": lambda b: (200, __import__('olist_list_price').execute(st,b)),
            "/api/olist/title-suggestion": lambda b: (200, __import__('title_suggestion').suggest(st,b)),
            "/api/olist/strategy/approve": lambda b: (200, __import__('olist_execution').approve_strategy(st,b)),
            "/api/olist/prepare": lambda b: (200, __import__('olist_execution').prepare(st,b)),
            "/api/olist/audit": lambda b: (200, __import__('olist_execution').audit(st,b)),
            "/api/olist/execute": lambda b: (200, __import__('olist_execution').execute(st,b)),
            "/api/olist/reconcile": lambda b: (200, __import__('olist_execution').reconcile(st,b)),
            "/api/olist/plans": lambda b: (200, __import__('olist_plan').save_draft(st,b)),
            "/api/executor/start": lambda b: (200, self._start_executor()),
            "/api/team/reviews": lambda b: (200, __import__('team_study').review(st, b)),
            "/api/market/confirm": lambda b: (200, __import__('market_decision').record(st,b)),
            "/api/pricing/preview": lambda b: (200, st.preview_pricing(b)),
            "/api/items": lambda b: (201, self._create_item(b)),
            "/api/recalculate": lambda b: (200, st.recalculate(b)),
            "/api/requests": lambda b: (200, self._create_research(b)),
            "/api/requests/archive": lambda b: (200, st.archive_request(b)),
            "/api/reviews": lambda b: (200, st.review(b)),
        }
        handler = routes.get(path)
        if handler is None:
            return self._error(404, "Recurso não encontrado")
        self._run(lambda: handler(self._read_json_body()))

    def _create_research(self, body):
        value = self.server.store.create_request(body)
        value['execution'] = self.server.executor.notify()
        return value

    def _create_item(self, body):
        result=self.server.store.create_item(body)
        if self.server.executor.enabled:
            from initial_analysis import start
            start(self.server.store,result['item']['id'])
        return result

    def _start_executor(self):
        self.server.executor.start()
        return {'execution':self.server.executor.notify(),'executor':self.server.executor.status()}

    def do_PUT(self):
        path = urlsplit(self.path).path
        if not self._guard(write=True, api=True):
            return
        m = ITEM_PATH_RE.match(path)
        if not m:
            return self._error(404, "Recurso não encontrado")
        self._run(lambda: (200, self.server.store.update_item(m.group(1), self._read_json_body())))

    def _method_not_allowed(self):
        if not self._host_ok():
            return self._error(403, "Host não permitido")
        self._error(405, "Método não permitido")

    do_DELETE = do_PATCH = do_OPTIONS = do_HEAD = do_TRACE = do_CONNECT = _method_not_allowed

    def _serve_ui(self):
        ui = self.server.ui_path
        if ui is None or not ui.is_file():
            body = ("<!doctype html><meta charset=utf-8><title>Painel</title>"
                    "<p>UI não configurada: inicie o servidor com --ui &lt;bundle.html&gt;.</p>").encode("utf-8")
            status = 404
        else:
            body = ui.read_bytes()
            status = 200
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._common_headers(UI_CSP)
        self.end_headers()
        self.wfile.write(body)


def make_server(port: int, data_dir=None, scratch_dir=None, ui_path=None, store=None, execute_research=False) -> PanelHTTPServer:
    st = store or PanelStore(data_dir=data_dir, scratch_dir=scratch_dir)
    return PanelHTTPServer(port, st, ui_path, execute_research)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Painel local de estudo e cadastro (Olist somente após revisão e confirmação exata)")
    parser.add_argument("--port", type=int, default=50686)
    parser.add_argument("--ui", default=None, help="bundle.html autossuficiente da UI")
    parser.add_argument("--data-dir", default=None, help=f"padrão: {store_mod.DEFAULT_DATA_DIR}")
    parser.add_argument("--scratch-dir", default=None, help=f"padrão: {store_mod.DEFAULT_SCRATCH_DIR}")
    parser.add_argument('--execute-research', action='store_true', help='Consumir a fila com o Codex local autenticado.')
    args = parser.parse_args(argv)
    if not (1024 <= args.port <= 65535):
        parser.error("--port deve estar entre 1024 e 65535")
    if args.ui and not Path(args.ui).is_file():
        parser.error("--ui não encontrado")
    srv = make_server(args.port, args.data_dir, args.scratch_dir, args.ui, execute_research=args.execute_research)
    eng = store_mod.engine_status()
    print(f"Painel em http://127.0.0.1:{srv.port}/  (motor verificado: {eng['engine_verified']})", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
