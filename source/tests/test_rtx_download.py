import hashlib
import importlib.util
import io
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock
import zipfile

MODULE = Path(__file__).resolve().parents[1] / 'source' / 'studio' / 'rtx_download.py'
if not MODULE.is_file(): MODULE = Path(__file__).resolve().parents[1] / 'studio' / 'rtx_download.py'
spec = importlib.util.spec_from_file_location('rtx_download', MODULE)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class Response(io.BytesIO):
    def __init__(self, data, status, headers):
        super().__init__(data)
        self.status, self.headers = status, headers


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.cancel = threading.Event()
        self.progress = []
        self.contents = {name: (name.encode() * 100) for name in mod.FILES}
        self.files = {name: (len(data), hashlib.sha256(data).hexdigest()) for name, data in self.contents.items()}
        bio = io.BytesIO()
        with zipfile.ZipFile(bio, 'w', compression=zipfile.ZIP_DEFLATED) as z:
            for name, data in self.contents.items():
                z.writestr(mod.PREFIX + name, data)
            z.writestr('other-large-file', b'other')
        self.archive = bio.getvalue()
        self.patches = [mock.patch.object(mod, 'FILES', self.files), mock.patch.object(mod, 'SIZE', len(self.archive)), mock.patch.object(mod, 'ZIP_SHA256', hashlib.sha256(self.archive).hexdigest())]
        for p in self.patches:
            p.start()
        self.addCleanup(self.cleanup)

    def cleanup(self):
        for p in reversed(self.patches):
            p.stop()
        self.temp.cleanup()

    def report(self, *args):
        self.progress.append(args)

    def ranges(self, headers):
        start, end = map(int, headers['Range'][6:].split('-'))
        return Response(self.archive[start:end + 1], 206, {'Content-Range': f'bytes {start}-{end}/{len(self.archive)}'})

    def test_range_install_and_repeat_without_network(self):
        with mock.patch.object(mod, '_open', side_effect=self.ranges) as get:
            mod.install(self.root, self.cancel, self.report)
            self.assertTrue(get.called)
        self.assertEqual(mod.missing(self.root), [])
        with mock.patch.object(mod, '_open', side_effect=AssertionError('network')):
            mod.install(self.root, self.cancel, self.report)
        for name, data in self.contents.items():
            self.assertEqual((self.root / 'runtime/bin/rtx-video' / name).read_bytes(), data)

    def test_fallback_and_integrity(self):
        def get(headers):
            return Response(self.archive, 200, {'Content-Length': str(len(self.archive))})
        with mock.patch.object(mod, '_open', side_effect=get):
            mod.install(self.root, self.cancel, self.report)
        self.assertEqual(mod.missing(self.root), [])
        self.assertTrue(any('полного' in p[2] for p in self.progress))

    def test_bad_content_range_and_corrupt_archive_do_not_install(self):
        with mock.patch.object(mod, '_open', return_value=Response(b'bad', 206, {'Content-Range': 'bad'})):
            with self.assertRaises(ValueError):
                mod.install(self.root, self.cancel, self.report)
        self.assertEqual(set(mod.missing(self.root)), set(self.files))
        with mock.patch.object(mod, '_open', side_effect=lambda h: Response(self.archive, 200, {'Content-Length': str(len(self.archive))})), mock.patch.object(mod, 'ZIP_SHA256', 'bad'):
            with self.assertRaises(ValueError):
                mod.install(self.root, self.cancel, self.report)
        self.assertEqual(set(mod.missing(self.root)), set(self.files))

    def test_cancel_during_commit_restores_originals(self):
        target = self.root / 'runtime/bin/rtx-video'
        target.mkdir(parents=True)
        for name in self.files:
            (target / name).write_bytes(b'old')
        replace = os.replace
        def fail_second(src, dst):
            if str(dst).endswith('nvngx_vsr.dll'):
                raise OSError('injected')
            replace(src, dst)
        with mock.patch.object(mod, '_open', side_effect=self.ranges), mock.patch.object(mod.os, 'replace', side_effect=fail_second):
            with self.assertRaises(OSError):
                mod.install(self.root, self.cancel, self.report)
        for name in self.files:
            self.assertEqual((target / name).read_bytes(), b'old')
        self.assertFalse(any(p.name.startswith('.rtx-setup-') for p in target.iterdir()))

    def test_cancel_and_url_validation(self):
        self.cancel.set()
        with self.assertRaises(mod.Cancelled):
            mod.install(self.root, self.cancel, self.report)
        for url in ('http://github.com/x', 'https://github.com.evil.test/x', 'https://user@github.com/x'):
            with self.assertRaises(ValueError):
                mod._safe_url(url)
        mod._safe_url('https://release-assets.githubusercontent.com/file')


if __name__ == '__main__':
    unittest.main()
