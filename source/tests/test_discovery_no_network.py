"""Local setup inventory is passive. All explicit search inputs here are synthetic."""
import os
import tempfile
import threading
import unittest
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from studio import discovery
from studio.storage import StudioError


class DiscoveryIsolationTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ, MINIMAX_QA_WORK=str(self.root)))
        self.physical = [stack.enter_context(patch(target, side_effect=AssertionError(target))) for target in (
            'subprocess.run', 'urllib.request.build_opener', 'socket.create_connection', 'socket.getaddrinfo',
        )]
        self.settings = {'comfy_path': 'engine', 'text_encoder': 'encoder', 'base_url': 'http://192.168.10.3:8080/v1'}
        self.service = SimpleNamespace(
            store=SimpleNamespace(root=self.root, lock=threading.RLock()),
            settings=SimpleNamespace(get=lambda: dict(self.settings), update=Mock(side_effect=self.settings.update)),
            jobs={}, engine=SimpleNamespace(status=Mock(side_effect=AssertionError('ComfyUI probe'))))
        self.inventory = discovery.Discovery(self.service)

    def tearDown(self):
        # probe() handles transport errors, so also assert calls independently.
        for operation in self.physical:
            operation.assert_not_called()
        self.service.engine.status.assert_not_called()

    def test_inventory_auto_and_inspection_do_not_even_schedule_a_search(self):
        with patch.object(discovery, 'discover_servers') as search, patch.object(discovery, 'probe') as probe, \
                patch.object(discovery, '_listener_snapshot') as listeners, \
                patch.object(discovery, 'installation_paths', return_value=[self.root / 'engine']), \
                patch.object(discovery, 'inspect_installation', return_value={'ready': False}):
            for provider, model in [('local', 'configured'), ('local', ''), ('builtin', ''), ('openai', 'cloud')]:
                self.settings.update(provider=provider, model=model)
                for _ in range(3):
                    self.assertEqual(self.inventory.servers(), [])
                    self.assertEqual(self.inventory.scan()['servers'], [])
                    self.assertEqual(self.inventory.scan('another-directory')['servers'], [])
                    self.assertEqual(self.inventory.auto()['applied'], [])
            self.assertFalse(hasattr(self.service, 'writer_server_search'))
            self.service.settings.update.assert_not_called()
            for operation in (search, probe, listeners):
                operation.assert_not_called()

    def test_inventory_reads_live_snapshot_without_refreshing_or_reusing_stale_results(self):
        from studio.writer_servers import search
        first = {'base_url': 'http://127.0.0.1:32109/v1', 'models': [{'id': 'example'}]}
        with patch.object(discovery, 'installation_paths', return_value=[]), \
                patch('threading.Thread.start') as start, patch.object(discovery, '_listener_snapshot') as listeners:
            current = search(self.service)
            current.value['servers'] = [first]
            snapshot = self.inventory.scan()['servers']
            self.assertEqual(snapshot, [first])
            snapshot[0]['models'].clear()
            self.assertEqual(self.inventory.servers()[0]['models'], [{'id': 'example'}])
            current.value['servers'] = []
            self.assertEqual(self.inventory.servers(), [])
            self.assertEqual(self.inventory.auto()['servers'], [])
            start.assert_not_called()
            listeners.assert_not_called()

    def test_auto_does_not_replace_active_renderer_or_select_a_writer(self):
        self.service.engine._status = {'status': 'ready'}
        alternate = {'ready': True, 'comfy_path': 'other', 'path': str(self.root / 'other'),
                     'python_path': 'python.exe', 'encoder': 'another-encoder'}
        with patch.object(discovery, 'installation_paths', return_value=[self.root / 'other']), \
                patch.object(discovery, 'inspect_installation', return_value=alternate):
            self.assertEqual(self.inventory.auto()['applied'], [])
            self.service.settings.update.assert_not_called()
            self.service.engine._status = {'status': 'offline'}
            self.assertTrue(self.inventory.auto()['applied'])
            self.service.settings.update.assert_called_once_with({
                'comfy_path': 'other', 'python_path': 'python.exe', 'text_encoder': 'another-encoder'})

    def test_direct_and_saved_probes_are_inert_in_qa(self):
        base = self.settings['base_url']
        self.assertIsNone(discovery.probe(base))
        self.assertIsNone(discovery.probe('http://127.0.0.1:1234/v1'))
        self.assertEqual(discovery.discover_servers(base), [])
        with self.assertRaises(StudioError):
            discovery.local_json(base + '/models')

    def test_single_snapshot_handles_custom_ports_and_never_targets_studio(self):
        snapshot = f"""
 TCP    127.0.0.1:34567  0.0.0.0:0  LISTENING   100000001
 TCP    [::1]:34567      [::]:0     LISTENING   100000001
 TCP    0.0.0.0:8080     0.0.0.0:0  LISTENING   100000002
 TCP    [::]:8080        [::]:0     LISTENING   100000002
 TCP    [::1]:45321      [::]:0     LISTENING   100000003
 TCP    192.168.1.4:9876 0.0.0.0:0  LISTENING   100000004
 TCP    127.0.0.1:9988   0.0.0.0:0  LISTENING   {os.getpid()}
 TCP    127.0.0.1:2222   0.0.0.0:0  LISTENING   100000005
 TCP    127.0.0.1:4567   0.0.0.0:0  ESTABLISHED 100000006
 TCP    203.0.113.8:4000 0.0.0.0:0  LISTENING   100000007
 UDP    127.0.0.1:5445   *:*                    100000008
"""
        progress = []
        def fake(base, *, cancelled):
            return {'base_url': base}
        with patch.object(discovery, '_listener_snapshot', return_value=snapshot) as listeners, \
                patch.object(discovery, 'probe', side_effect=fake):
            found = discovery.discover_servers('http://127.0.0.1:9988/v1', exclude_port=2222,
                                               progress=lambda *args: progress.append(args))
            listeners.assert_called_once_with()
            self.assertEqual([x['base_url'] for x in found], [
                'http://127.0.0.1:34567/v1', 'http://127.0.0.1:8080/v1',
                'http://[::1]:45321/v1', 'http://192.168.1.4:9876/v1'])
            self.assertEqual([(n, total) for n, total, _ in progress], [(i, 4) for i in range(1, 5)])

    def test_explicit_saved_model_metadata_with_fake_transport(self):
        base = self.settings['base_url']
        def reply(url):
            if url == base + '/models':
                return {'data': [{'id': 'a'}]}
            return {'models': [{'key': 'a', 'loaded_instances': [], 'capabilities': {'vision': True}}]}
        get = Mock(side_effect=reply)
        found = discovery.discover_servers(base, fetch=get)
        self.assertEqual(found[0]['base_url'], base)
        self.assertTrue(found[0]['models'][0]['vision'])
        self.assertEqual(get.call_count, 2)
        self.assertEqual(discovery.discover_servers('https://cloud.example/v1', fetch=get), [])
        self.assertEqual(get.call_count, 2)

    def test_cancel_stops_new_probes_and_metadata_requests(self):
        cancelled = threading.Event()
        def reply(url):
            cancelled.set()
            return {'data': [{'id': 'a'}]}
        with patch.object(discovery, 'local_json', side_effect=reply) as get, \
                patch.object(discovery, '_listener_snapshot', return_value='') as listeners:
            self.assertEqual(discovery.discover_servers(self.settings['base_url'], cancelled=cancelled.is_set), [])
            self.assertEqual(get.call_count, 1)
            self.assertEqual(discovery.discover_servers(cancelled=cancelled.is_set), [])
            listeners.assert_called_once_with()
