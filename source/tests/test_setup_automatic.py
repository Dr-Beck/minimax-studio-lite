import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / 'source'
if not (SOURCE / 'studio').is_dir(): SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
from studio.setup_automatic import AutomaticSetup
from studio.storage import StudioError


class Manager:
    def __init__(self, total=10):
        self.state = {'status': 'idle', 'bytes': 0, 'total_bytes': total, 'message': ''}
        self.total = total
        self.starts = 0
        self.fail = False
    def status(self):
        return {**self.state, 'available': True, 'packages': [{'bytes': self.total}]}
    def plan(self, *args):
        return {'bytes': self.total, 'remaining_bytes': self.total}
    def start(self, *args, **kwargs):
        self.starts += 1
        self.state.update(status='error' if self.fail else 'completed', bytes=self.total,
                          message='failed' if self.fail else 'done')
    def stop(self):
        self.state.update(status='cancelled')


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        marker = root / 'data/private/h3-terms-v1.accepted'
        marker.parent.mkdir(parents=True)
        marker.write_text('h3-2026-08-02-v1', encoding='utf-8')
        (root / 'engine/comfy').mkdir(parents=True)
        (root / 'engine/main.py').touch()
        (root / 'python').touch()
        self.values = {'comfy_path': 'engine', 'python_path': 'python', 'text_encoder': 'encoder'}
        settings = SimpleNamespace(get=lambda: dict(self.values), update=lambda values: self.values.update(values))
        self.models, self.runtime, self.maxine, self.lora = Manager(20), Manager(10), Manager(5), Manager(3)
        self.service = SimpleNamespace(store=SimpleNamespace(root=root, lock=threading.RLock()), settings=settings,
                                       model_downloads=self.models, jobs={})
        self.setup = AutomaticSetup(self.service, self.runtime, self.maxine)
        self.rtx_missing = patch('studio.setup_automatic.rtx_download.missing', return_value=[])
        self.rtx_install = patch('studio.setup_automatic.rtx_download.install', side_effect=AssertionError('unexpected network'))
        self.rtx_missing.start(); self.addCleanup(self.rtx_missing.stop)
        self.rtx_install.start(); self.addCleanup(self.rtx_install.stop)
        self.lora_patch = patch('studio.setup_automatic.lora_manager', return_value=self.lora)
        self.lora_patch.start(); self.addCleanup(self.lora_patch.stop)
        self.inspect_patch = patch('studio.discovery.inspect_installation', return_value={'ready': True, 'comfy_path': 'engine', 'python_path': 'python', 'encoder': 'encoder'})
        self.inspect_patch.start(); self.addCleanup(self.inspect_patch.stop)
        self.find_patch = patch('studio.discovery.find_model', return_value=True)
        self.find_patch.start(); self.addCleanup(self.find_patch.stop)

    def test_h3_consent_required_but_rtx_remains_available(self):
        (self.service.store.root / 'data/private/h3-terms-v1.accepted').unlink()
        for pack in ('base', 'full'):
            with self.assertRaises(StudioError) as error:
                self.setup.start({'confirmed': True, 'pack': pack})
            self.assertEqual(error.exception.details.get('code'), 'h3_terms_required')
        self.setup.start({'confirmed': True, 'pack': 'rtx'})
        self.wait()

    def wait(self):
        self.setup.thread.join(3)
        self.assertFalse(self.setup.thread.is_alive())
        return self.setup.status()

    def test_preview_offline_and_base_does_not_change_settings(self):
        with patch('studio.lora_downloads.public_metadata', side_effect=AssertionError('network')):
            plans = self.setup.status()['plans']
        self.assertEqual(plans['base']['bytes'], 30)
        self.assertEqual(plans['full']['bytes'], 35)
        self.assertTrue(plans['full']['optional_bytes_known'])
        self.setup.start({'pack': 'base', 'confirmed': True})
        result = self.wait()
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(self.values['comfy_path'], 'engine')
        self.assertEqual(self.maxine.starts, 0)
        self.assertEqual(self.lora.starts, 0)

    def test_optional_failure_does_not_fail_core(self):
        self.maxine.fail = True
        with patch('studio.setup_automatic.find_model', create=True), patch('studio.discovery.find_model', return_value=True):
            self.setup.start({'pack': 'full', 'confirmed': True})
            result = self.wait()
        self.assertEqual(result['status'], 'completed_with_warnings')
        self.assertIn('Maxine', result['warnings'][0])
        self.assertEqual(self.lora.starts, 0)

    def test_conflict_confirmation_and_core_failure(self):
        with self.assertRaises(StudioError): self.setup.start({'pack': 'base'})
        self.runtime.state['status'] = 'downloading'
        with self.assertRaises(StudioError): self.setup.start({'pack': 'base', 'confirmed': True})
        self.runtime.state['status'] = 'idle'
        self.runtime.fail = True
        self.setup.start({'pack': 'base', 'confirmed': True})
        self.assertEqual(self.wait()['status'], 'error')
        self.assertEqual(self.models.starts, 0)

    def test_both_packs_include_and_install_lora_without_activation(self):
        self.find_patch.stop()
        with patch('studio.discovery.find_model', return_value=False):
            self.lora.plan = lambda url: {'plan_id': 'test', 'bytes': 131229656}
            plans = self.setup.status()['plans']
            self.assertEqual(plans['base']['bytes'], 30 + 131229656)
            self.setup.start({'pack': 'base', 'confirmed': True})
            self.assertEqual(self.wait()['status'], 'completed')
            self.assertEqual(self.lora.starts, 1)
            self.assertNotIn('h3_extra_lora', self.values)
            self.setup.start({'pack': 'full', 'confirmed': True})
            self.assertEqual(self.wait()['status'], 'completed')
            self.assertEqual(self.lora.starts, 2)
            self.assertNotIn('h3_extra_lora', self.values)

    def test_rtx_in_both_packs_and_failure_is_optional(self):
        from studio import rtx_download
        with patch('studio.setup_automatic.rtx_download.missing', return_value=['nvngx_vsr.dll']):
            with patch('studio.setup_automatic.rtx_download.install', side_effect=RuntimeError('offline')) as install:
                self.assertEqual(self.setup.status()['plans']['base']['bytes'], 30 + rtx_download.ESTIMATE)
                for pack in ('base', 'full'):
                    self.setup.start({'pack': pack, 'confirmed': True})
                    result = self.wait()
                    self.assertEqual(result['status'], 'completed_with_warnings')
                    self.assertTrue(any('RTX Video' in warning for warning in result['warnings']))
                self.assertEqual(install.call_count, 2)

    def test_rtx_only_retry_and_cancel_without_models(self):
        from studio import rtx_download
        started = threading.Event()
        def cancelled(root, cancel, progress):
            started.set()
            self.assertTrue(cancel.wait(2))
            raise rtx_download.Cancelled()
        with patch('studio.setup_automatic.rtx_download.missing', return_value=['nvngx_vsr.dll']):
            with patch('studio.setup_automatic.rtx_download.install', side_effect=cancelled):
                self.setup.start({'pack': 'rtx', 'confirmed': True})
                self.assertTrue(started.wait(2))
                self.setup.stop()
                self.assertEqual(self.wait()['status'], 'cancelled')
            with patch('studio.setup_automatic.rtx_download.install') as install:
                self.setup.start({'pack': 'rtx', 'confirmed': True})
                self.assertEqual(self.wait()['status'], 'completed')
                self.assertEqual(install.call_count, 1)
        self.assertEqual(self.runtime.starts, 0)
        self.assertEqual(self.models.starts, 0)

    def test_cancellation_stops_owned_stage(self):
        started = threading.Event()
        def begin(*args, **kwargs):
            self.runtime.state.update(status='downloading')
            started.set()
        self.runtime.start = begin
        self.setup.start({'pack': 'base', 'confirmed': True})
        self.assertTrue(started.wait(2))
        self.setup.stop()
        self.assertEqual(self.wait()['status'], 'cancelled')
        self.assertEqual(self.models.starts, 0)


if __name__ == '__main__':
    unittest.main()
