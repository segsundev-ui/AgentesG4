"""Inicia/reutiliza o servidor privado do painel; sem instalar pacotes."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parent


def probe(url):
    try:
        with urllib.request.urlopen(url + '/api/meta', timeout=1.5) as response:
            value = json.load(response)
        if value.get('schema') == 'market-panel/v1' and value.get('write_enabled') is False:
            return value
    except (OSError, ValueError, urllib.error.URLError):
        return None
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    config_path = ROOT / 'config.json'
    config = json.loads(config_path.read_text(encoding='utf-8')) if config_path.exists() else {}
    parser.add_argument('--port', type=int, default=config.get('port',50686))
    parser.add_argument('--ui', type=Path)
    parser.add_argument('--scratch-dir', type=Path)
    parser.add_argument('--open', action='store_true', help='Abrir no navegador padrão.')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('Porta deve estar entre 1024 e 65535.')
    url = f'http://127.0.0.1:{args.port}'
    active = probe(url)
    if active and config.get('research_mode') in ('codex_local','api_local') and active.get('research_mode') != 'api_local':
        print('Painel anterior ainda está aberto; reinicie o serviço para ativar a pesquisa local.', file=sys.stderr)
        return 1
    if active:
        print(json.dumps({'url': url + '/', 'already_running': True, 'write_enabled': False}, ensure_ascii=False))
        if args.open:
            webbrowser.open(url + '/')
        return 0
    ui = args.ui or (ROOT.parent / config.get('ui_project_relative', 'panel/bundle.html'))
    if not ui.is_file() or ui.suffix.lower() != '.html':
        print('Bundle do painel não encontrado; informe --ui com o bundle.html existente.', file=sys.stderr)
        return 1
    scratch = args.scratch_dir or Path(tempfile.gettempdir()) / 'precificacao-facil-runtime'
    scratch.mkdir(parents=True, exist_ok=True)
    data = ROOT / 'data'
    data.mkdir(parents=True, exist_ok=True)
    log_path = scratch / f'server-{args.port}.log'
    command = [sys.executable, '-B', str(ROOT / 'server.py'), '--port', str(args.port), '--ui', str(ui.resolve()), '--data-dir', str(data), '--scratch-dir', str(scratch)]
    if config.get('research_mode') in ('codex_local','api_local'):
        command.append('--execute-research')
    with log_path.open('ab') as log:
        kwargs = {'stdin': subprocess.DEVNULL, 'stdout': log, 'stderr': log, 'cwd': str(ROOT.parent), 'close_fds': True}
        if os.name == 'nt':
            kwargs['creationflags'] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            kwargs['start_new_session'] = True
        process = subprocess.Popen(command, **kwargs)
    for _ in range(60):
        if probe(url):
            receipt = {'url': url + '/', 'pid': process.pid, 'already_running': False, 'write_enabled': False}
            (data / 'service.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(receipt, ensure_ascii=False))
            if args.open:
                webbrowser.open(url + '/')
            return 0
        if process.poll() is not None:
            print(f'Servidor não iniciou. Consulte o log local: {log_path}', file=sys.stderr)
            return 1
        time.sleep(0.2)
    print(f'Servidor não respondeu a tempo. PID {process.pid}; log: {log_path}', file=sys.stderr)
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
