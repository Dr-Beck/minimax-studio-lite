import hashlib
import json
import sys
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / 'source'
if not (SOURCE / 'studio').is_dir(): SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
from studio.settings import Settings
from studio.storage import Store, StudioError, atomic_json
from studio.writer_runtime import installed
from studio.writer_catalog import PRESETS
from studio.writer_setup import WriterSetup
from studio.gguf_catalog import model_id


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(self.tmp.name)
        self.settings = Settings(self.store)
        atomic_json(self.settings.path, json.loads((SOURCE / 'data/settings.json').read_text(encoding='utf-8')))
        self.writer = self.settings.local_writer
        self.addCleanup(self.writer.close)
        self.setup = WriterSetup(self.writer, SimpleNamespace(store=self.store))
        preset = PRESETS[0]
        self.meta = {'repo': preset['repo'], 'revision': 'a' * 40, 'files': [
            {'name': preset['file'], 'bytes': 5, 'sha256': hashlib.sha256(b'abcde').hexdigest()},
            {'name': preset['projector'], 'bytes': 3, 'sha256': hashlib.sha256(b'xyz').hexdigest()}]}
        self.target = self.store.root / 'models/writer' / preset['repo'].replace('/', '--')
        self.patches = [patch('studio.writer_setup.WRITER_BUNDLE', self.meta),
                        patch('studio.gpu_telemetry.snapshot', return_value={'gpus': []}),
                        patch('studio.writer_setup.installed', return_value=True)]
        for item in self.patches:
            item.start(); self.addCleanup(item.stop)

    def start(self):
        self.setup.start('9b'); self.setup.thread.join(3)
        self.assertFalse(self.setup.thread.is_alive())
        return self.setup.status()

    def test_factory_selection_repeat_uses_existing_files(self):
        self.assertEqual(self.setup.plan('9b')['download_bytes'], 8)
        def fake_download(url, target, size, sha, cancel, progress, status=None):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'abcde' if size == 5 else b'xyz')
        with patch('studio.writer_downloads.download_model', side_effect=fake_download):
            result = self.start()
        self.assertTrue(result['connected'], result)
        selected = model_id(self.target / self.meta['files'][0]['name'], self.store.root)
        self.assertEqual(self.settings.get()['builtin_model'], selected)
        self.assertEqual(self.setup.plan('9b')['download_bytes'], 0)
        self.assertTrue(self.setup.plan('9b')['connected'])
        with patch('urllib.request.build_opener', side_effect=AssertionError('unexpected network')):
            result = self.start()
        self.assertTrue(result['connected'], result)
        manifest = json.loads((self.target / 'download-manifest.json').read_text(encoding='utf-8'))
        self.assertEqual(manifest['projectors'][self.meta['files'][0]['name']], self.meta['files'][1]['name'])

    def test_27b_uses_only_its_own_model_and_projector_and_reconnects(self):
        from studio.writer_setup import WRITER_27B, writer_options
        meta = dict(WRITER_27B, files=[dict(f, bytes=4) for f in WRITER_27B['files']])
        urls = []
        def fake_download(url, target, size, sha, cancel, progress, status=None):
            urls.append(url)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'test')
        with patch('studio.writer_setup.WRITER_27B', meta), patch('studio.writer_downloads.download_model', fake_download):
            self.assertEqual(self.setup.plan('27b')['download_bytes'], 8)
            writer_options(self.store.root)
            self.setup.start('27b')
            self.setup.thread.join(3)
            self.assertTrue(self.setup.status().get('connected'), self.setup.status())
            self.assertEqual(urls, ['https://huggingface.co/' + meta['repo'] + '/resolve/' +
                                    meta['revision'] + '/' + f['name'] for f in meta['files']])
            self.assertFalse(self.target.exists())
            self.assertEqual(self.setup.plan('27b')['download_bytes'], 0)
            self.assertEqual([o['remaining_bytes'] for o in writer_options(self.store.root)], [8, 0])

    def test_switch_only_replaces_the_writer_explicitly_selected_for_replacement(self):
        def fake_download(url, target, size, sha, cancel, progress, status=None):
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b'x' * size)
        self.settings.update({'provider': 'builtin', 'builtin_model': '1' * 24})
        with patch('studio.writer_downloads.download_model', fake_download):
            self.setup.plan('9b')
            self.setup.start('9b', replace_model='2' * 24)
            self.setup.thread.join(3)
            self.assertEqual(self.settings.get()['builtin_model'], '1' * 24)
            self.setup.plan('9b')
            self.setup.start('9b', replace_model='1' * 24)
            self.setup.thread.join(3)
            self.assertTrue(self.setup.plan('9b')['connected'])

    def test_credentials_and_selection_changes_are_preserved(self):
        self.setup.plan('9b')
        def complete(plan):
            atomic_json(self.settings.secret_path, {'https://api.openai.com/v1': 'encrypted'})
            self.writer.downloads.update(status='completed')
        with patch.object(self.writer.downloads, 'run', side_effect=complete):
            result = self.start()
        self.assertFalse(result['connected'])
        self.assertEqual(self.settings.get()['provider'], 'openai')
        atomic_json(self.settings.path, {**self.settings.get(), 'provider': 'local', 'model': 'user-choice', 'base_url': 'http://127.0.0.1:1234/v1'})
        with patch.object(self.writer.downloads, 'run', side_effect=lambda plan: self.writer.downloads.update(status='completed')):
            result = self.start()
        self.assertFalse(result['connected'])
        self.assertEqual(self.settings.get()['model'], 'user-choice')

    def test_stop_does_not_cancel_unrelated_download(self):
        event = threading.Event()
        unrelated = threading.Thread(target=lambda: event.wait(3))
        unrelated.start()
        try:
            self.writer.downloads.thread = unrelated
            self.setup.stop()
            self.assertFalse(self.writer.downloads.cancel.is_set())
        finally:
            event.set(); unrelated.join()

    def test_failure_retry(self):
        self.setup.plan('9b')
        with patch.object(self.writer.downloads, 'run', side_effect=lambda plan: self.writer.downloads.update(status='error', message='network error')):
            self.assertEqual(self.start()['status'], 'error')
        with patch.object(self.writer.downloads, 'run', side_effect=lambda plan: self.writer.downloads.update(status='completed')):
            self.assertTrue(self.start()['connected'])

    def test_missing_runtime_uses_existing_install_signature(self):
        plans = []
        def fake_run(plan):
            plans.append(plan)
            self.writer.downloads.update(status='completed')
        with patch('studio.writer_setup.installed', return_value=False), \
             patch.object(self.writer.downloads, 'run', side_effect=fake_run):
            result = self.setup.plan('9b')
            self.assertGreater(result['runtime_bytes'], 0)
            self.assertTrue(self.start()['connected'])
        self.assertEqual(plans[1], {'runtime': 'cpu', 'variant': 'standard'})

    def test_runtime_only_cuda_archives_report_combined_progress_and_preserve_settings(self):
        root = self.store.root
        license_file = root / 'integrations/llama.cpp/LICENSE'
        license_file.parent.mkdir(parents=True, exist_ok=True)
        license_file.write_text('test')
        atomic_json(self.settings.secret_path, {'example': 'encrypted'})
        before = self.settings.path.read_bytes(), self.settings.secret_path.read_bytes()
        gpu = dict(uuid='test', memory_total_mb=12000, memory_used_mb=500)
        packages = {'cuda': [('server.zip', 10, 'a'*64), ('libs.zip', 20, 'b'*64)]}
        seen = []
        def fake_download(url, target, size, sha, cancel, progress):
            target.parent.mkdir(parents=True, exist_ok=True)
            progress(size//2, size)
            state = self.setup.status()
            seen.append((target.name, state['bytes'], state['total_bytes'], state['setup_bytes']))
            with zipfile.ZipFile(target, 'w') as archive:
                archive.writestr('llama-server.exe' if size == 10 else 'library.dll', b'test')
            progress(size, size)
        with patch('studio.gpu_telemetry.snapshot', return_value={'gpus':[gpu]}), \
             patch('studio.writer_setup.installed', installed), \
             patch('studio.writer_setup.RUNTIME', packages), \
             patch('studio.writer_downloads.RUNTIME', packages), \
             patch('studio.writer_downloads.download', side_effect=fake_download), \
             patch('studio.writer_downloads.download_model') as models:
            self.assertEqual(self.setup.runtime_plan(), dict(runtime_kind='cuda', download_bytes=30))
            self.assertEqual(self.setup.plan('9b')['runtime_bytes'], 30)
            self.setup.start_runtime()
            self.setup.thread.join(3)
            state = self.setup.status()
            self.assertEqual(state['status'], 'completed', state)
            self.assertEqual((state['bytes'], state['total_bytes'], state['network_speed']), (30,30,0))
            self.assertEqual(self.setup.runtime_plan()['download_bytes'], 0)
            self.assertEqual(self.setup.start_runtime()['total_bytes'], 0)
            self.assertEqual(self.setup.plan('9b')['download_bytes'], 8)
            models.assert_not_called()
        self.assertEqual(seen, [('server.zip',5,30,5),('libs.zip',20,30,20)])
        self.assertFalse(self.target.exists())
        self.assertEqual(before, (self.settings.path.read_bytes(), self.settings.secret_path.read_bytes()))

    def test_runtime_pause_retry_and_missing_installation(self):
        active = threading.Event()
        def hold(root, kind, cancel, progress, variant):
            progress(12, 100)
            active.set()
            cancel.wait(3)
            raise StudioError('cancelled')
        with patch('studio.writer_setup.installed', return_value=False), \
             patch('studio.writer_downloads.install_runtime', side_effect=hold):
            self.assertEqual(self.setup.runtime_plan()['runtime_kind'], 'cpu')
            self.setup.start_runtime()
            self.assertTrue(active.wait(2))
            self.assertEqual(self.setup.status()['bytes'], 12)
            with self.assertRaises(StudioError):
                self.setup.start_runtime()
            self.setup.stop()
            self.setup.thread.join(3)
            self.assertEqual(self.setup.status()['status'], 'cancelled')
        with patch('studio.writer_setup.installed', return_value=False), \
             patch('studio.writer_downloads.install_runtime'):
            self.setup.start_runtime()
            self.setup.thread.join(3)
            self.assertEqual(self.setup.status()['status'], 'error')
        with patch('studio.writer_setup.installed', side_effect=[False,True]), \
             patch('studio.writer_downloads.install_runtime'):
            self.setup.start_runtime()
            self.setup.thread.join(3)
            self.assertEqual(self.setup.status()['status'], 'completed')


if __name__ == '__main__': unittest.main()
