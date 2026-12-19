"""Only synthetic adapters, listeners and writer responses. No HTTP server."""
import ipaddress
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from studio import discovery, writer_servers as ws
from studio.http import Handler
from studio.storage import StudioError


def adapter(ip, index=1, **fields):
    return dict(IPAddress=ip, Index=index, PrefixLength=24, Hardware=True, Virtual=False,
                Type=6, Alias='Ethernet', Description='Network adapter') | fields


class WriterSearchTests(unittest.TestCase):
    def setUp(self):
        self.settings = Mock()
        self.saved = dict(provider='local', base_url='http://127.0.0.1:1234/v1', model='demo')
        self.settings.get.return_value = self.saved
        self.service = SimpleNamespace(settings=self.settings, closing=threading.Event(), studio_http_port=7654)
        self.release = threading.Event()
        self.enterContext(patch.dict('os.environ', MINIMAX_QA_WORK='isolated'))
        self.transports = [self.enterContext(patch(target, side_effect=AssertionError(target)))
                           for target in ('socket.create_connection', 'subprocess.run',
                                          'urllib.request.build_opener', 'studio.writer_servers.request_json')]

    def tearDown(self):
        current = getattr(self.service, 'writer_server_search', None)
        if current:
            current.close()
            self.release.set()
            if hasattr(current, 'worker'):
                self.finish()
        for transport in self.transports:
            transport.assert_not_called()
        self.settings.update.assert_not_called()
        self.settings.key_for.assert_not_called()

    def route(self, path, body=None):
        fake = SimpleNamespace(service=self.service, path='/api/setup/' + path,
                               command='GET' if body is None else 'POST',
                               json_body=lambda: body, send_json=lambda data, status=200: (data, status))
        return Handler.route(fake)

    def finish(self):
        current = self.service.writer_server_search
        current.worker.join(3)
        self.assertFalse(current.worker.is_alive())
        self.assertFalse(current.get()['searching'])
        self.assertFalse(current.busy)
        return current.get()

    def test_reads_including_old_refresh_only_return_an_isolated_snapshot(self):
        with patch.object(ws, 'local_networks') as networks, patch.object(ws, 'discover_servers') as discover, \
                patch('threading.Thread.start') as start:
            for path in ('servers', 'servers?refresh=1', 'servers?refresh=1&force=1'):
                data, status = self.route(path)
                self.assertEqual(status, 200)
                self.assertEqual(data, ws.catalog(self.service, force=True))
                self.assertEqual(set(data), {'id', 'scope', 'searching', 'message', 'servers',
                                             'checked', 'total', 'cancelled'})
                self.assertFalse(data['searching'])
                self.assertEqual(data['servers'], [])
            self.assertFalse(hasattr(self.service, 'writer_server_search'))
            current = ws.search(self.service)
            current.value['servers'] = [{'models': ['demo']}]
            self.route('servers?refresh=1')[0]['servers'][0]['models'].clear()
            self.assertEqual(current.get(force=True)['servers'], [{'models': ['demo']}])
            for operation in (self.settings.get, networks, discover, start):
                operation.assert_not_called()

    def test_rejects_bad_actions_and_prevents_network_calls_in_qa(self):
        for path, body in [('search', {}), ('search', {'scope': 'any'}),
                           ('search', {'scope': 'lan', 'host': 'other'}),
                           ('check', {'base_url': self.saved['base_url']}), ('cancel', {})]:
            with self.assertRaises(StudioError):
                self.route('servers/' + path, body)
        self.assertEqual(ws.local_networks(), ([], set()))
        self.assertIsNone(ws.reachable(('127.0.0.1', 1234)))
        self.assertFalse(self.route('servers/check', {})[0]['available'])
        self.service.disable_writer_discovery = True
        with patch.object(discovery, 'probe') as probe:
            for path, body in [('servers/search', {'scope': 'local'}), ('servers/search', {'scope': 'lan'}),
                               ('servers/check', {}), ('connect', self.saved)]:
                with self.assertRaises(StudioError) as error:
                    self.route(path, body)
                self.assertEqual(error.exception.status, 409)
            probe.assert_not_called()
        self.service.store = SimpleNamespace(lock=threading.Lock())
        self.settings.local_writer.apply_options.return_value = {'saved': True}
        self.assertEqual(self.route('connect', self.saved | {'manual': True})[0], {'saved': True})

    def test_local_scope_only_forwards_saved_loopback_and_never_own_port(self):
        with patch.object(ws, 'local_networks') as networks, patch.object(ws, 'discover_servers', return_value=[]) as discover:
            for provider, url, allowed in [
                    ('local', 'http://localhost:8001/v1', True),
                    ('local', 'http://127.0.0.9:8200/v1', True),
                    ('local', 'http://[::1]:8888/v1', True),
                    ('local', 'http://127.0.0.2:7654/v1', False),
                    ('local', 'http://192.168.10.2:8200/v1', False),
                    ('local', 'http://10.1.1.9:8200/v1', False),
                    ('local', 'https://other.invalid/v1', False),
                    ('local', 'http://user:pass@localhost:1234/v1', False),
                    ('builtin', 'http://127.0.0.1:1234/v1', False)]:
                self.saved.update(provider=provider, base_url=url)
                self.route('servers/search', {'scope': 'local'})
                self.finish()
                self.assertEqual(discover.call_args.args, (url if allowed else None,))
                self.assertEqual(discover.call_args.kwargs['exclude_port'], 7654)
                self.assertTrue(callable(discover.call_args.kwargs['fetch']))
                discover.assert_called_once()
                discover.reset_mock()
            networks.assert_not_called()

    def test_coalesces_tabs_stale_cancel_and_late_results_do_not_overwrite(self):
        started = threading.Event()
        first, late = {'base_url': self.saved['base_url']}, {'base_url': 'http://localhost:9000/v1'}

        def fake(extra, *, progress, **options):
            progress(1, 2, first)
            started.set()
            self.release.wait(3)
            progress(2, 2, late)
            return [first, late]

        with patch.object(ws, 'discover_servers', side_effect=fake) as discover:
            initial, status = self.route('servers/search', {'scope': 'local'})
            self.assertEqual(status, 202)
            self.assertTrue(started.wait(2))
            again = self.route('servers/search', {'scope': 'lan'})[0]
            self.assertEqual((again['id'], again['scope']), (initial['id'], 'local'))
            self.assertEqual(again['servers'], [first])
            with self.assertRaises(StudioError) as stale:
                self.route('servers/cancel', {'id': 'old'})
            self.assertEqual(stale.exception.status, 409)
            self.assertTrue(self.route('servers')[0]['searching'])
            with self.assertRaises(StudioError):
                self.route('servers/check', {})
            stopped = self.route('servers/cancel', {'id': initial['id']})[0]
            self.assertFalse(stopped['searching'])
            self.assertTrue(stopped['cancelled'])
            self.assertEqual((stopped['checked'], stopped['total']), (1, 2))
            with self.assertRaises(StudioError):
                self.route('servers/search', {'scope': 'local'})
            self.release.set()
            self.assertEqual(self.finish(), stopped)
            discover.assert_called_once()

    def test_only_two_physical_private_segments_excluding_virtual_and_vpn(self):
        rows = [adapter('10.0.1.1', Hardware=False), adapter('10.0.2.1', Virtual=True),
                adapter('10.0.3.1', Description='Hyper-V Virtual Ethernet'),
                adapter('10.0.4.1', Alias='VPN'), adapter('10.0.5.1', Type=131),
                adapter('127.0.0.1'), adapter('203.0.113.12'), adapter('bad'),
                adapter('10.1.2.7', PrefixLength=8), adapter('10.1.3.4'),
                adapter('10.1.2.43', 2), adapter('192.168.1.2', 3, Type=71, PrefixLength=29),
                adapter('172.16.0.1', 4)]
        networks, own = ws.physical_networks(rows)
        self.assertEqual(list(map(str, networks)), ['10.1.2.0/24', '192.168.1.0/29'])
        self.assertIn(ipaddress.ip_address('10.1.2.43'), own)

    def test_lan_and_metadata_share_rate_limit_preserve_local_result_and_skip_self(self):
        current = ws.search(self.service)
        local = {'base_url': self.saved['base_url']}
        with patch.object(ws, 'discover_servers', return_value=[local]):
            current.start('local')
            self.finish()
        self.settings.get.reset_mock()
        segments = ws.physical_networks([adapter('10.0.0.1', PrefixLength=30)])
        calls = []

        def response(url):
            calls.append((time.monotonic(), url))
            return {'data': [{'id': 'demo'}]} if url.endswith('/v1/models') else {}

        def available(pair):
            calls.append((time.monotonic(), pair))
            return 'http://10.0.0.2:1234/v1'

        with patch.object(ws, 'local_networks', return_value=segments), patch.object(ws, 'PORTS', (1234,)), \
                patch.object(ws, 'reachable', side_effect=available), patch.object(discovery, 'local_json', side_effect=response):
            current.start('lan')
            result = self.finish()
        self.assertEqual((result['checked'], result['total']), (1, 1))
        self.assertEqual(len(result['servers']), 2)
        self.assertIn(local, result['servers'])
        self.assertEqual(calls[0][1], ('10.0.0.2', 1234))
        self.assertEqual(len(calls), 5)
        self.assertGreaterEqual(calls[-1][0] - calls[0][0], .18)
        self.settings.get.assert_not_called()

    def test_close_halts_lan_without_queuing_remaining_work_or_metadata(self):
        started, lock = threading.Event(), threading.Lock()
        calls = []

        def blocked(pair):
            with lock:
                calls.append(pair)
                if len(calls) == 4:
                    started.set()
            self.release.wait(3)
            return 'http://10.0.0.2:1234/v1'

        segments = ws.physical_networks([adapter('10.0.0.1')])
        current = ws.search(self.service)
        with patch.object(ws, 'local_networks', return_value=segments), patch.object(ws, 'probe') as probe, \
                patch.object(ws, 'reachable', side_effect=blocked):
            current.start('lan')
            self.assertTrue(started.wait(2))
            current.close()
            self.assertTrue(current.get()['cancelled'])
            self.release.set()
            self.finish()
            self.assertEqual(len(calls), 4)
            probe.assert_not_called()
            with self.assertRaises(StudioError):
                current.start('lan')

    def test_shutdown_or_cancellation_during_adapter_inventory_prevents_any_work(self):
        started = threading.Event()

        def delayed():
            started.set()
            self.release.wait(3)
            return ws.physical_networks([adapter('10.0.0.1')])

        current = ws.search(self.service)
        with patch.object(ws, 'local_networks', side_effect=delayed), patch.object(ws, 'reachable') as reachable:
            for shutdown in (False, True):
                started.clear()
                self.release.clear()
                snapshot = current.start('lan')
                self.assertTrue(started.wait(2))
                if shutdown:
                    self.service.closing.set()
                else:
                    current.cancel(snapshot['id'])
                self.release.set()
                self.assertTrue(self.finish()['cancelled'])
                reachable.assert_not_called()
            with self.assertRaises(StudioError):
                current.start('local')

    def test_no_interfaces_or_worker_error_expose_no_private_failure_and_can_retry(self):
        current = ws.search(self.service)
        with patch.object(ws, 'local_networks', side_effect=[RuntimeError('sensitive'), ([], set())]) as inventory:
            first = current.start('lan')
            self.assertNotIn('sensitive', self.finish()['message'])
            self.assertEqual(inventory.call_count, 1)
            retry = current.start('lan')
            self.assertNotEqual(retry['id'], first['id'])
            self.assertIn('вручную', self.finish()['message'])
            self.assertEqual(inventory.call_count, 2)

    def test_check_only_saved_endpoint_without_server_errors_or_model_list_in_output(self):
        self.saved.update(base_url='http://192.168.1.33:8200/v1/')
        with patch.object(ws, 'discover_servers') as discover, patch.object(ws, '_check_models') as read:
            for answer, expected in [([{'id': 'demo'}], True), ([{'id': 'other'}], False)]:
                read.return_value = {'data': answer, 'untrusted': 'private'}
                data, status = self.route('servers/check', {})
                self.assertEqual(status, 200)
                self.assertEqual(set(data), {'available', 'model_available', 'message'})
                self.assertTrue(data['available'])
                self.assertIs(data['model_available'], expected)
                read.assert_called_once_with(self.settings, self.saved, 'http://192.168.1.33:8200/v1')
                read.reset_mock()
            read.side_effect = RuntimeError('private')
            data = self.route('servers/check', {})[0]
            self.assertFalse(data['available'])
            self.assertNotIn('private', str(data))
            for provider, url in [('local', 'http://localhost:7654/v1'), ('openrouter', 'https://other.invalid')]:
                self.saved.update(provider=provider, base_url=url)
                with self.assertRaises(StudioError):
                    self.route('servers/check', {})
            read.assert_called_once()
            discover.assert_not_called()
            self.assertIsNone(self.route('servers')[0]['id'])
