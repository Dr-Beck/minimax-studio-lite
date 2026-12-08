"""Regression coverage for Windows cold start, including real local sockets."""
import os
from pathlib import Path
import socket
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from studio import engine as M


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.e = M.Engine.__new__(M.Engine)
        self.e.process = self.e.stopping_pid = None
        self.e.settings = SimpleNamespace(get=lambda: dict(comfy_url=self.url))
        self.url = 'http://127.0.0.1:8189'
        self.e.start_pending = (1, threading.current_thread())

    @unittest.skipUnless(os.name == 'nt', 'Windows socket semantics')
    def test_free_occupied_released(self):
        with socket.socket() as server:
            server.bind(('127.0.0.1', 0))
            self.url = 'http://127.0.0.1:%s' % server.getsockname()[1]
            self.assertFalse(M._windows_loopback_port_free(self.url))
            server.listen()
            with patch.object(M, 'request_json', return_value={'ok': True}):
                self.assertTrue(self.e.call('/system_stats')['ok'])
        with patch.object(M, 'request_json', side_effect=AssertionError('unexpected HTTP')):
            for path in ('/system_stats', '/object_info/StudioSaveTake'):
                with self.assertRaises(M.StudioError) as err:
                    self.e.call(path)
                self.assertEqual(err.exception.status, 502)
        with socket.socket() as s:
            s.bind(('127.0.0.1', int(self.url.rsplit(':', 1)[1])))

    def test_other_urls_and_uncertainty(self):
        for url in ('https://127.0.0.1:8189', 'http://localhost:8189',
                    'http://192.0.2.1:8189', 'http://127.0.0.1:bad'):
            self.assertFalse(M._windows_loopback_port_free(url))
        with patch.object(socket, 'socket', side_effect=OSError('unavailable')):
            self.assertFalse(M._windows_loopback_port_free(self.url))

    def test_heartbeat_during_start_and_unrelated_calls_never_bind(self):
        with patch.object(M, '_windows_loopback_port_free', side_effect=AssertionError('bind')), \
                patch.object(M, 'request_json') as http:
            self.e.call('/studio/identity')
            self.e.call('/system_stats', {'test': True})
            self.e.start_pending = (1, threading.Thread())
            self.e.call('/object_info/StudioSaveTake')
            self.e.start_pending = None
            self.e.process = object()
            self.e.call('/system_stats')
            self.e.process = None
            self.e.stopping_pid = 45
            self.e.call('/system_stats')
            self.assertEqual(http.call_count, 5)

    def test_foreign_engine_still_checked_and_relocated(self):
        e = self.e
        e.store = SimpleNamespace(root=Path(__file__).resolve().parents[1], lock=threading.RLock())
        config = dict(comfy_url=self.url, comfy_path='missing', python_path='missing')
        e.settings = SimpleNamespace(get=config.copy, update=config.update)
        e.compat = SimpleNamespace(state=None)
        e.switching = False
        e._status_lock = threading.RLock()
        e._status_at = 0
        e.launch_state = {'status': 'starting'}
        with patch.object(M, '_windows_loopback_port_free', return_value=False), \
                patch.object(M, 'request_json', side_effect=[{'StudioSaveTake': {}}, {'root_hash': 'other'}, {}]) as http:
            with self.assertRaisesRegex(M.StudioError, 'MiniMax не найден'):
                e._start_reserved(0, False, None, e.start_pending)
        self.assertEqual([x.args[0] for x in http.call_args_list],
                         [self.url + path for path in ('/object_info/StudioSaveTake', '/studio/identity', '/system_stats')])
        self.assertNotEqual(config['comfy_url'], self.url)


    def test_only_owned_runtimes_cache_under_runtime(self):
        root = Path(__file__).resolve().parents[1]
        cache = root/'runtime/pycache'
        env = dict(PYTHONPYCACHEPREFIX=str(cache))
        for relative in ('MiniMaxRuntime/python_embeded', 'runtime/compat/cu128-py313-v1'):
            env['PYTHONDONTWRITEBYTECODE'] = '1'
            flags = M._engine_python_flags(root, root/relative/'python.exe', env)
            self.assertNotIn('PYTHONDONTWRITEBYTECODE', env)
            self.assertEqual(flags, ['-X', 'pycache_prefix=' + str(cache/'engine')])
        env['PYTHONDONTWRITEBYTECODE'] = '1'
        self.assertEqual(M._engine_python_flags(root, root/'other/python.exe', env), ['-B'])
        self.assertEqual(env['PYTHONDONTWRITEBYTECODE'], '1')

    def test_cancelled_start_never_spawns(self):
        e = self.e
        e.store = SimpleNamespace(lock=threading.RLock())
        e.compat = SimpleNamespace(begin=lambda *_: None)
        e.start_pending = None
        e.switching = False
        with patch.object(M.subprocess, 'Popen', side_effect=AssertionError('spawn')):
            self.assertEqual(e.start(cancelled=lambda: True)['status'], 'cancelled')
        self.assertIsNone(e.start_pending)

    def test_embedded_cache_and_source_change(self):
        import subprocess
        import tempfile
        root = Path(__file__).resolve().parents[1]
        python = root/'MiniMaxRuntime/python_embeded/python.exe'
        if not python.is_file():
            self.skipTest('requires embedded runtime')
        temp = root/'runtime/tmp'
        temp.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=temp) as folder:
            base = Path(folder)
            env = dict(os.environ, PYTHONPYCACHEPREFIX=str(base/'cache'), PYTHONDONTWRITEBYTECODE='1')
            flags = M._engine_python_flags(root, python, env)
            source = base/'studio_cache_probe.py'
            script = 'import sys; sys.path.insert(0,sys.argv[1]); import studio_cache_probe as p; print(p.value)'
            for value in (1, 200):
                source.write_text('value = ' + str(value), encoding='utf8')
                out = subprocess.check_output([str(python), *flags, '-s', '-c', script, str(base)],
                                              env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                self.assertEqual(int(out), value)
                self.assertTrue(list((base/'cache/engine').rglob('studio_cache_probe.*.pyc')))
                self.assertFalse((base/'__pycache__').exists())
