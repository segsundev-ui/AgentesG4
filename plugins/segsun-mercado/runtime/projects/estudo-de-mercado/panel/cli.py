# -*- coding: utf-8 -*-
"""
cli.py — Comandos locais do assistente (Gerente de Precificação) para o painel.

Executar a partir do diretório main:
    python -B projects/estudo-de-mercado/panel/cli.py [--data-dir D] [--scratch-dir S] seed \
        --input <piloto-2-entrada.json> --result <piloto-2-resultado.json> [--no-tracking]
    python -B projects/estudo-de-mercado/panel/cli.py pending
    python -B projects/estudo-de-mercado/panel/cli.py claim --request-id <id>
    python -B projects/estudo-de-mercado/panel/cli.py complete --request-id <id> --input <consolidada.json>
    python -B projects/estudo-de-mercado/panel/cli.py fail --request-id <id> --reason "<motivo>"
    python -B projects/estudo-de-mercado/panel/cli.py state

Saída sempre JSON em stdout. Códigos: 0 ok; 2 validação/uso; 3 conflito/stale; 1 falha de cálculo/estado.
Evidências entram somente por `complete` (caminho local), nunca pelo HTTP público. Sem escrita ERP.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

PANEL_DIR = Path(__file__).resolve().parent
if str(PANEL_DIR) not in sys.path:
    sys.path.insert(0, str(PANEL_DIR))

from store import PanelError, PanelStore, strict_dumps  # noqa: E402


def _emit(obj, stream=None):
    stream = stream or sys.stdout
    try:
        stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    stream.write(strict_dumps(obj, indent=2) + "\n")
    stream.flush()


def _add_dirs(p, suppress=False):
    default = argparse.SUPPRESS if suppress else None
    p.add_argument("--data-dir", default=default, help="diretório do state.json (padrão panel/data)")
    p.add_argument("--scratch-dir", default=default, help="diretório temporário do cálculo")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="CLI do painel de Estudo de Mercado (assistente local)")
    _add_dirs(parser)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("seed", help="importa pilotos históricos (somente com estado vazio)")
    _add_dirs(p, suppress=True)
    p.add_argument("--input", required=True)
    p.add_argument("--result", required=True)
    p.add_argument("--no-tracking", action="store_true", help="importar sem acompanhamento")

    p = sub.add_parser("pending", help="lista solicitações queued/running com snapshot interno")
    _add_dirs(p, suppress=True)

    p = sub.add_parser("claim", help="queued -> running (atômico)")
    _add_dirs(p, suppress=True)
    p.add_argument("--request-id", required=True)

    p = sub.add_parser("complete", help="valida entrada consolidada, calcula de verdade e incorpora")
    _add_dirs(p, suppress=True)
    p.add_argument("--request-id", required=True)
    p.add_argument("--input", required=True)

    p = sub.add_parser("fail", help="marca solicitação ativa como error")
    _add_dirs(p, suppress=True)
    p.add_argument("--request-id", required=True)
    p.add_argument("--reason", required=True)

    p = sub.add_parser("state", help="estado público resumido (sem snapshots)")
    _add_dirs(p, suppress=True)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    st = PanelStore(data_dir=args.data_dir, scratch_dir=args.scratch_dir)
    try:
        if args.command == "seed":
            out = st.seed(args.input, args.result, tracking=not args.no_tracking)
        elif args.command == "pending":
            out = st.pending()
        elif args.command == "claim":
            out = st.claim(args.request_id)
            if out.get("status") == "stale":
                _emit(out)
                return 3
        elif args.command == "complete":
            out = st.complete(args.request_id, args.input)
            if out.get("status") != "completed" or out.get("partial"):
                _emit(out)
                return 3
        elif args.command == "fail":
            out = st.fail(args.request_id, args.reason)
        else:
            out = st.public_state()
    except PanelError as exc:
        _emit({"error": exc.message}, sys.stderr)
        if exc.status == 409:
            return 3
        if exc.status >= 500:
            return 1
        return 2
    _emit(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
