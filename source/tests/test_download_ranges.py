import hashlib
import http.server
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.request

from studio.download_files import verified, receipt_for
from studio.download_network import Route
from studio.download_ranges import meter
from studio.storage import StudioError


class Server(http.server.ThreadingHTTPServer):
    request_queue_size = 64


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        t = self.server.case
        start, end = map(int, self.headers.get('Range', 'bytes=0-0')[6:].split('-'))
        with t.lock:
            t.calls.append((start, end))
            first = len(t.calls) == 1
            t.active += 1
            t.peak = max(t.peak, t.active)
            if t.peak == 16:
                t.ready.set()
        try:
            if t.mode == 'ignore':
                self.send_response(200)
                self.send_header('Content-Length', str(len(t.data)))
                self.end_headers()
                self.wfile.write(t.data)
                return
            if t.mode == '416' and first:
                self.send_error(416)
                t.mode = 'ignore'
                return
            self.send_response(206)
            self.send_header('Content-Range', f'bytes {start}-{end}/{len(t.data)}' if t.mode != 'bad' else 'bad')
            self.send_header('Content-Length', str(end - start + 1))
            self.end_headers()
            if t.mode in ('slow', 'switch', 'cancel', 'drop'):
                t.ready.wait(3)
            if first and t.mode in ('switch', 'cancel', 'drop'):
                self.wfile.write(t.data[start:start+32768])
                t.sent.set()
                if t.mode != 'drop':
                    t.release.wait(12)
                return
            if first and t.mode == 'slow':
                while start <= end:
                    self.wfile.write(t.data[start:min(end + 1, start + 10240)])
                    start += 10240
                    time.sleep(.1)
            else:
                self.wfile.write(t.data[start:end+1])
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        finally:
            with t.lock:
                t.active -= 1


class Transfers(unittest.TestCase):
    data = (bytes(range(251)) * 133686)[:32 * 1024**2]
    sha = hashlib.sha256(data).hexdigest()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name) / 'model.bin'
        self.part = Path(str(self.target) + '.studio-download.part')
        self.cancel = threading.Event()
        self.lock = threading.Lock()
        self.calls, self.progress = [], []
        self.mode = ''
        self.active = self.peak = 0
        self.ready, self.sent, self.release = (threading.Event() for _ in range(3))
        server = Server(('127.0.0.1', 0), Handler)
        server.case = self
        self.url = 'http://127.0.0.1:%d/file' % server.server_port
        threading.Thread(target=server.serve_forever, args=(.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(self.release.set)

    def fetch(self, sha=None):
        def progress(n, total):
            self.progress.append(n)
            if self.mode == 'cancel' and n:
                self.cancel.set()
        verified(self.url, self.target, len(self.data), sha or self.sha, self.cancel, progress,
                 urllib.request.build_opener(urllib.request.ProxyHandler({})), retries=2)
        self.assertEqual(self.target.read_bytes(), self.data)
        self.assertFalse(receipt_for(self.target).exists())

    def test_slow_tail(self):
        self.mode = 'slow'
        self.fetch()
        self.assertEqual(self.peak, 16)
        self.assertEqual(self.progress, sorted(self.progress))
        self.assertEqual(len(self.calls), 17)
        self.assertGreater(self.calls[-1][0], 0)
        self.assertEqual(self.calls[-1][1], self.calls[0][1])
        print('slow tail, peak', self.peak, 'resumed at', self.calls[-1][0])

    def test_switch_stalled_socket(self):
        self.mode = 'switch'
        seen = []
        def snapshot():
            seen.append(meter(self.cancel))
            return ((1, 6, '192.0.2.1', ('192.0.2.2',)),) if self.sent.is_set() else ()
        start = time.monotonic()
        with patch('studio.download_network.interfaces', snapshot):
            self.fetch()
        self.assertLess(time.monotonic() - start, 7)
        self.assertIn((32768, self.calls[0][1]), self.calls)
        self.assertTrue(any(x['network_speed'] > 0 for x in seen))
        self.assertEqual(meter(self.cancel)['network_streams'], 0)

    def test_cancel_resume(self):
        self.mode = 'cancel'
        with self.assertRaises(StudioError):
            self.fetch()
        self.assertFalse(self.target.exists())
        self.assertTrue(receipt_for(self.target).exists())
        self.cancel.clear()
        self.mode = ''
        self.release.set()
        self.calls.clear()
        self.fetch()
        self.assertGreater(sum(self.progress[:2]), 0)
        self.assertLess(sum(end - start + 1 for start, end in self.calls), len(self.data))

    def test_drop(self):
        self.mode = 'drop'
        self.fetch()
        self.assertIn((32768, self.calls[0][1]), self.calls)

    def test_single_response(self):
        self.mode = 'ignore'
        self.fetch()
        self.assertEqual(len(self.calls), 1)

    def test_no_ranges(self):
        self.mode = '416'
        self.fetch()
        self.assertEqual(len(self.calls), 2)

    def test_wrong_range(self):
        self.mode = 'bad'
        with self.assertRaises(ValueError):
            self.fetch()
        self.assertFalse(self.target.exists())

    def test_hash_repair(self):
        self.data = b'x' + self.data[1:]
        with self.assertRaises(StudioError):
            self.fetch()
        self.assertFalse(self.target.exists())
        self.data = type(self).data
        self.fetch()

    def test_legacy_prefix(self):
        self.part.write_bytes(self.data[:876543])
        self.fetch()
        self.assertEqual(self.calls[0][0], 876543)

    def test_legacy_map(self):
        self.part.write_bytes(self.data)
        receipt_for(self.target).write_text(json.dumps(dict(size=len(self.data), sha256=self.sha,
            chunk_size=64*1024**2, done=[0])))
        self.fetch()
        self.assertFalse(self.calls)

    def test_worse_cable_rolls_back(self):
        route = Route()
        wifi = (1, 71, '192.0.2.1', ('192.0.2.2',))
        cable = (2, 6, '192.0.2.3', ('192.0.2.4',))
        with patch('studio.download_network.interfaces', side_effect=[(wifi,), (wifi,), (wifi, cable), (wifi, cable)]):
            route.poll(1, 0)
            route.poll(3, 10000000)
            self.assertTrue(route.poll(5, 20000000))
            self.assertEqual(route.choice[0], cable[2])
            self.assertTrue(route.poll(16, 20001000))
            self.assertEqual(route.choice[0], wifi[2])
