"""Isolated cloud bridge tests: no credential decryption, Olist or live HTTP."""
import copy
import io
import json
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import cloud_sync as sync


class FakeState:
    def __init__(self, config):
        self.config = config

    def state(self, filters):
        return {'now': 2000, 'csrf_token': 'local-session-should-not-leave', 'counts': {}, 'schedule': {},
                'roles': [], 'jobs': [], 'events': [{'message': 'token=' + 'a' * 64}], 'requests': [],
                'history': [{'sku': 'SKU1', 'notes': r'C:\Users\user\Fotos Site Produtos SegSun\SKU1\foto.jpg'}]}


class CloudSyncTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = {'state_root': str(self.root), 'workspace': str(self.root),
                       'cloud_sync': {'enabled': True, 'url': 'https://dashboard.example'}}
        self.token = 'bridge-secret-' + 'b' * 48
        self.task = {'request_id': str(uuid.uuid4()), 'sku': 'KIT10TXMAX', 'instructions': 'Conferir a imagem de capa.',
                     'priority': 'urgent', 'skip_wait': True, 'created_at': 1000, 'status': 'pending'}

    def test_export_has_real_state_without_session_secret_or_local_path(self):
        seen = []
        def transport(url, token, body):
            seen.append((url, token, body))
            return {'tasks': []}
        result = sync.sync_once(self.config, token=self.token, state_factory=FakeState, transport=transport, clock=lambda: 2000)
        self.assertEqual(result['status'], 'ok')
        self.assertEqual(result['uploaded_history'], 1)
        url, token, payload = seen[0]
        self.assertEqual(url, 'https://dashboard.example')
        self.assertEqual(token, self.token)
        self.assertEqual(payload['history'][0]['sku'], 'SKU1')
        self.assertNotIn('csrf_token', payload)
        raw = json.dumps(payload)
        for forbidden in [self.token, 'a' * 64, 'local-session-should-not-leave', 'C:', 'Fotos Site Produtos']:
            self.assertNotIn(forbidden, raw)

    def test_tasks_import_once_and_never_reset_local_completed_request(self):
        post = lambda *args: {'ok': True, 'tasks': [self.task, copy.deepcopy(self.task)]}
        first = sync.sync_once(self.config, token=self.token, state_factory=FakeState, transport=post, clock=lambda: 2000)
        self.assertEqual(first['imported_tasks'], 1)
        file = self.root / 'manual_requests.json'
        rows = json.loads(file.read_text())
        self.assertEqual(rows[0]['origin'], 'cloud')
        rows[0]['status'] = 'done'
        sync.save_json_atomic(file, rows)
        second = sync.sync_once(self.config, token=self.token, state_factory=FakeState, transport=post, clock=lambda: 2001)
        self.assertEqual(second['imported_tasks'], 0)
        self.assertEqual(json.loads(file.read_text())[0]['status'], 'done')

    def test_invalid_task_batch_cannot_partially_write(self):
        invalid = dict(self.task, request_id='not-a-uuid')
        with self.assertRaises(ValueError):
            sync.import_tasks(self.root, [self.task, invalid], 2000)
        self.assertFalse((self.root / 'manual_requests.json').exists())

    def test_bad_remote_values_are_rejected(self):
        for change in [{'sku': '../bad?sku'}, {'skip_wait': 'true'}, {'priority': 'root'}, {'status': 'done'},
                       {'created_at': True}, {'created_at': 99999999}, {'instructions': 'x'}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                sync.validate_task(dict(self.task, **change), 2000)

    def test_sync_errors_saved_without_secret_or_local_paths(self):
        def fail(*args):
            raise RuntimeError('Bearer ' + self.token + ' token=' + 'c' * 64 + ' C:\\Users\\user\\secret.json')
        result = sync.sync_once(self.config, token=self.token, state_factory=FakeState, transport=fail, clock=lambda: 2000)
        self.assertEqual(result['status'], 'error')
        text = (self.root / 'cloud-last-sync.json').read_text()
        for forbidden in [self.token, 'c' * 64, 'Users', 'secret.json']:
            self.assertNotIn(forbidden, text)

    def test_disabled_bridge_does_not_read_state_or_use_network(self):
        self.config['cloud_sync']['enabled'] = False
        with patch.object(sync, 'DashboardState') as state:
            result = sync.sync_once(self.config, state_factory=state)
        self.assertEqual(result['status'], 'disabled')
        state.assert_not_called()

    def test_missing_sync_token_records_actionable_error(self):
        result = sync.sync_once(self.config, token='', state_factory=FakeState)
        self.assertEqual(result['status'], 'error')
        self.assertIn('credencial', result['error'])

    def test_instance_lock_excludes_second_worker_and_releases(self):
        with sync.instance_lock(self.root) as first:
            self.assertTrue(first)
            with sync.instance_lock(self.root) as second:
                self.assertFalse(second)
        with sync.instance_lock(self.root) as third:
            self.assertTrue(third)

    def test_http_uses_bearer_only_header_and_refuses_redirects(self):
        captured = []
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, limit): return b'{"tasks": []}'
        class Opener:
            def open(self, request, timeout):
                captured.append(request)
                self.timeout = timeout
                return Response()
        with patch.object(sync, 'build_opener', return_value=Opener()) as factory:
            sync.post_cloud('https://dashboard.example', self.token, {'now': 2000})
        request = captured[0]
        self.assertEqual(request.full_url, 'https://dashboard.example/api/agent')
        self.assertEqual(request.get_header('Authorization'), 'Bearer ' + self.token)
        self.assertEqual(request.get_header('User-agent'), 'SegSun-CatalogSync/1.0')
        self.assertNotIn(self.token.encode(), request.data)
        handler = factory.call_args.args[0]
        self.assertIsNone(handler.redirect_request(request, None, 302, '', {}, 'https://other.example'))
        for url in ['http://dashboard.example', 'https://user:pass@example.com', 'https://example.com?token=x']:
            with self.assertRaises(ValueError): sync.post_cloud(url, self.token, {})

    def test_http_error_keeps_actionable_status_and_redacts_server_detail(self):
        detail = {'error': 'Credencial recusada: Bearer ' + self.token + r' C:\Users\user\secret.json'}
        response = io.BytesIO(json.dumps(detail).encode())
        error = HTTPError('https://dashboard.example/api/agent', 403, 'Forbidden', {}, response)
        class Opener:
            def open(self, request, timeout): raise error
        with patch.object(sync, 'build_opener', return_value=Opener()):
            with self.assertRaises(RuntimeError) as result:
                sync.post_cloud('https://dashboard.example', self.token, {})
        message = str(result.exception)
        self.assertIn('HTTP 403', message)
        self.assertIn('Credencial recusada', message)
        self.assertNotIn(self.token, message)
        self.assertNotIn('Users', message)


if __name__ == '__main__':
    unittest.main(verbosity=2)
