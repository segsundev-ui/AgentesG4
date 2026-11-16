"""Synchronize dashboard state and manual requests; never access the Olist API."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import time
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from dashboard_server import DashboardState, manual_requests_lock, read_json, save_json_atomic

TOKEN_ENV = 'SEGSUN_DASHBOARD_SYNC_TOKEN'
BLOCKED_KEYS = re.compile(r'(?i)(csrf|token|secret|password|credential|authorization|api[_ -]?key)')


def sanitize(value, secret=''):
    """Remove local-only session data and accidental secrets before cloud export."""
    if isinstance(value, dict):
        return {str(k): sanitize(v, secret) for k, v in value.items() if not BLOCKED_KEYS.search(str(k))}
    if isinstance(value, list):
        return [sanitize(item, secret) for item in value]
    if not isinstance(value, str):
        return value
    if secret:
        value = value.replace(secret, '[protegido]')
    value = re.sub(r'(?i)\bBearer\s+\S+', 'Bearer [protegido]', value)
    value = re.sub(r'(?i)\b(token|api[_ -]?key|authorization|senha|password|secret)\s*[:=]\s*["\']?[^\s"\'<>]+', r'\1=[protegido]', value)
    value = re.sub(r'(?i)\b[0-9a-f]{32,}\b', '[identificador protegido]', value)
    value = re.sub(r'(?i)\b[A-Z]:[\\/][^\r\n<>"\']+', '[arquivo local]', value)
    value = re.sub(r'(?i)file://[^\s<>"\']+', '[arquivo local]', value)
    value = re.sub(r'(?i)(?:/Users/|/home/|/workspace/)[^\r\n<>"\']+', '[arquivo local]', value)
    return value


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def post_cloud(url, token, payload):
    parts = urlsplit(url)
    if parts.scheme != 'https' or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError('A sincronização exige um endereço HTTPS sem credenciais ou parâmetros.')
    endpoint = url.rstrip('/') + '/api/agent'
    body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
    if len(body) > 8 * 1024 * 1024:
        raise ValueError('O estado excedeu o limite de sincronização.')
    request = Request(endpoint, data=body, headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json', 'Accept': 'application/json', 'User-Agent': 'SegSun-CatalogSync/1.0'}, method='POST')
    try:
        with build_opener(NoRedirects()).open(request, timeout=20) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
            if len(raw) > 2 * 1024 * 1024:
                raise ValueError('Resposta da nuvem maior que o limite.')
            result = json.loads(raw)
    except HTTPError as error:
        try:
            detail = error.read(2048).decode('utf-8', errors='replace')
            try:
                parsed = json.loads(detail)
                detail = str(parsed.get('error') or parsed.get('message') or '') if isinstance(parsed, dict) else ''
            except ValueError:
                detail = re.sub(r'<[^>]*>', ' ', detail)
            detail = re.sub(r'\s+', ' ', sanitize(detail, token)).strip()[:240]
        except Exception:
            detail = ''
        raise RuntimeError('Sincronização recusada pela nuvem (HTTP %d).%s' % (error.code, ' ' + detail if detail else '')) from None
    except (URLError, OSError):
        raise RuntimeError('Não foi possível conectar ao painel na nuvem.') from None
    if not isinstance(result, dict) or not isinstance(result.get('tasks', []), list):
        raise ValueError('Resposta de sincronização inválida.')
    return result


def validate_task(row, now):
    if not isinstance(row, dict):
        raise ValueError('Solicitação remota inválida.')
    request_id = str(row.get('request_id', ''))
    try:
        if str(uuid.UUID(request_id)) != request_id.lower():
            raise ValueError()
    except (ValueError, AttributeError):
        raise ValueError('Solicitação remota sem identificador UUID válido.') from None
    sku = row.get('sku', '')
    instructions = row.get('instructions', '')
    priority = row.get('priority', 'normal')
    skip_wait = row.get('skip_wait', False)
    created_at = row.get('created_at')
    if not isinstance(sku, str) or not re.fullmatch(r'[A-Za-z0-9._+ /-]{1,80}', sku.strip()):
        raise ValueError('Solicitação remota sem SKU válido.')
    if not isinstance(instructions, str) or not 5 <= len(instructions.strip()) <= 4000:
        raise ValueError('Solicitação remota sem instruções válidas.')
    if priority not in {'normal', 'urgent'} or type(skip_wait) is not bool or row.get('status', 'pending') != 'pending':
        raise ValueError('Solicitação remota com prioridade ou status inválido.')
    if type(created_at) is not int or not 1 <= created_at <= now + 300:
        raise ValueError('Solicitação remota com horário inválido.')
    return {'request_id': request_id.lower(), 'sku': sku.strip(), 'instructions': instructions.strip(),
            'priority': priority, 'skip_wait': skip_wait, 'created_at': created_at, 'status': 'pending', 'origin': 'cloud'}


def import_tasks(state_root, tasks, now):
    if not isinstance(tasks, list) or len(tasks) > 1000:
        raise ValueError('Lote de solicitações remotas inválido.')
    validated = [validate_task(row, now) for row in tasks]
    if not validated:
        return 0
    root = Path(state_root)
    with manual_requests_lock(root):
        path = root / 'manual_requests.json'
        rows = read_json(path, [])
        if not isinstance(rows, list):
            raise ValueError('A fila local precisa de revisão antes da importação.')
        known = {str(row.get('request_id', '')).lower() for row in rows if isinstance(row, dict)}
        added = 0
        for row in validated:
            if row['request_id'] in known:
                continue
            rows.append(row)
            known.add(row['request_id'])
            added += 1
        if len(rows) > 5000:
            raise ValueError('A fila local atingiu o limite de solicitações.')
        if added:
            save_json_atomic(path, rows)
    return added


def sync_once(config, *, token=None, transport=post_cloud, state_factory=DashboardState, clock=time.time):
    options = config.get('cloud_sync', {})
    if not isinstance(options, dict) or options.get('enabled') is not True:
        return {'status': 'disabled'}
    root = Path(config['state_root'])
    root.mkdir(parents=True, exist_ok=True)
    now = int(clock())
    token = os.environ.get(TOKEN_ENV, '') if token is None else token
    try:
        if not token or len(token) < 32 or any(c.isspace() for c in token):
            raise ValueError('A ponte precisa da credencial protegida de sincronização.')
        snapshot = sanitize(state_factory(config).state({}), token)
        result = transport(options.get('url', ''), token, snapshot)
        if not isinstance(result, dict):
            raise ValueError('Resposta de sincronização inválida.')
        added = import_tasks(root, result.get('tasks', []), now)
        status = {'status': 'ok', 'at': now, 'imported_tasks': added, 'uploaded_jobs': len(snapshot.get('jobs', [])),
                  'uploaded_history': len(snapshot.get('history', [])), 'uploaded_events': len(snapshot.get('events', []))}
    except Exception as error:
        safe_error = sanitize(str(error), token)
        status = {'status': 'error', 'at': now, 'error': safe_error[:400] or 'Falha de sincronização; tentar novamente.'}
    save_json_atomic(root / 'cloud-last-sync.json', status)
    return status


@contextlib.contextmanager
def instance_lock(state_root):
    root = Path(state_root)
    root.mkdir(parents=True, exist_ok=True)
    with (root / 'cloud-sync.lock').open('a+b') as stream:
        stream.seek(0, 2)
        if not stream.tell():
            stream.write(b'0')
            stream.flush()
        acquired = False
        try:
            stream.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except (OSError, BlockingIOError):
            pass
        try:
            yield acquired
        finally:
            if acquired:
                stream.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream, fcntl.LOCK_UN)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--config', default=str(Path(__file__).resolve().parents[1] / 'config.json'))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--once', action='store_true')
    mode.add_argument('--loop', action='store_true')
    args = parser.parse_args()
    config = read_json(args.config, None)
    if not isinstance(config, dict) or 'state_root' not in config:
        raise SystemExit('Configuração da ponte indisponível.')
    with instance_lock(config['state_root']) as acquired:
        if not acquired:
            return
        while True:
            # Reload non-secret settings so disabling the bridge takes effect.
            config = read_json(args.config, config)
            result = sync_once(config)
            if args.once:
                print(json.dumps(result, ensure_ascii=False), flush=True)
                return
            if result['status'] == 'disabled':
                return
            time.sleep(30)


if __name__ == '__main__':
    main()
