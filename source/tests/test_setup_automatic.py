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
from studio.setup_automatic import AutomaticSetup, _PackageInstaller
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
        self.args = args
        self.starts += 1
        if not self.fail: self.total = 0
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
        self.setup = _PackageInstaller(self.service, self.runtime, self.maxine)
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
        self.writer = Manager(8)
        self.writer.plan = lambda choice: dict(download_bytes=self.writer.total, connected=not self.writer.total)
        for mock in (patch.object(_PackageInstaller, '_writer', return_value=self.writer),
                     patch('studio.setup_automatic.metadata', return_value=(None,dict(edition='lite',guided_setup=True)))):
            mock.start()
            self.addCleanup(mock.stop)
        wait = self.setup.cancel.wait
        self.setup.cancel.wait = lambda timeout: wait(0 if timeout in (2, 4, 8) else timeout)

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
        self.assertEqual(plans['base']['bytes'], 35)
        self.assertEqual(plans['full']['bytes'], 35)
        self.setup.start({'pack': 'base', 'confirmed': True})
        result = self.wait()
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(self.values['comfy_path'], 'engine')
        self.assertEqual(self.maxine.starts, 1)
        self.assertEqual(self.lora.starts, 0)

    def guided(self):
        self.writer.runtime_plan = lambda: dict(download_bytes=0)
        self.service.closing = threading.Event()
        self.setup = AutomaticSetup(self.service,self.runtime,self.maxine)
        self.addCleanup(self.setup.shutdown)
        return self.setup

    def test_writer_decision_survives_reopen_without_starting_a_download(self):
        setup = self.guided()
        self.assertFalse(setup.status()['writer']['manual'])
        self.assertFalse(setup.status()['writer']['configured'])
        setup.choose('writer', {'action':'manual'})
        self.assertTrue(self.guided().status()['writer']['manual'])
        self.assertEqual(self.setup.status()['writer']['status'], 'waiting')
        self.assertNotIn('writer', self.setup.tasks)

    def test_writer_decision_uses_only_the_selected_provider(self):
        setup = self.guided()
        for provider, field in [('builtin','builtin_model'), ('local','model'), ('chatgpt','codex_model')]:
            self.values.update(provider=provider, builtin_model='a', model='b', codex_model='c')
            self.assertTrue(setup.status()['writer']['configured'])
            self.values[field]=''
            self.assertFalse(setup.status()['writer']['configured'])

    def test_manual_choice_never_interrupts_a_writer_transfer(self):
        setup = self.guided()
        setup.lanes['writer']['status']='running'
        with self.assertRaises(StudioError) as caught:
            setup.choose('writer', {'action':'manual'})
        self.assertEqual(caught.exception.status,409)
        self.assertEqual(setup.lanes['writer']['status'],'running')

    def test_open_never_selects_models_even_after_old_full_queue(self):
        self.guided().preference.write_text('{"phase":"running","total":126000000000}')
        setup = self.guided()
        setup.prepare_on_open()
        setup.prepare_on_open()
        self.assertEqual(self.wait()['status'], 'completed')
        setup.tasks['discovery'].join(2)
        self.assertEqual(setup.status()['video']['status'],'waiting')
        self.assertEqual([m.starts for m in (self.runtime,self.maxine,self.models,self.writer)], [1,1,0,0])

    def test_patched_original_lite_has_no_installer_flag(self):
        setup = self.guided()
        with patch('studio.setup_automatic.metadata', return_value=('1.165',dict(edition='lite'))):
            setup.prepare_on_open()
            self.assertEqual(self.wait()['status'], 'completed')
            setup.tasks['discovery'].join(2)
        self.assertEqual([m.starts for m in (self.runtime,self.maxine,self.models,self.writer)], [1,1,0,0])

    def test_video_can_finish_while_components_install(self):
        setup = self.guided()
        started = threading.Event()
        engine = threading.Event()
        self.service.desktop_mode = True
        self.service.engine = SimpleNamespace(start=engine.set)
        def hold(*args):
            self.runtime.state.update(status='downloading')
            started.set()
        self.runtime.start = hold
        setup.prepare_on_open()
        self.assertTrue(started.wait(2))
        setup.choose('video',dict(action='start'))
        setup.tasks['video'].join(2)
        self.assertEqual(self.models.args[1:],(16,'standard'))
        self.assertEqual(setup.status()['video']['status'],'completed')
        self.assertEqual(setup.status()['status'],'running')
        self.assertFalse(engine.is_set())
        self.runtime.total=0
        self.runtime.state.update(status='completed')
        self.assertTrue(engine.wait(2))
        self.assertEqual(self.writer.starts,0)

    def test_installed_models_connect_without_transfer(self):
        setup=self.guided()
        self.models.total=0
        setup.prepare_on_open()
        self.wait()
        setup.tasks['discovery'].join(2)
        self.assertTrue(setup.status()['connected'])
        self.assertEqual(self.models.starts,0)

    def test_no_start_full_agent_or_without_consent(self):
        self.guided()
        with patch('studio.setup_automatic.metadata',return_value=(None,dict(edition='full',guided_setup=True))):
            self.setup.prepare_on_open()
        self.service.agent_mode=True
        self.setup.prepare_on_open()
        self.service.agent_mode=False
        (self.service.store.root/'data/private/h3-terms-v1.accepted').unlink()
        self.setup.prepare_on_open()
        self.assertIsNone(self.setup.thread)

    def test_mtp_recommendations_and_old_transfer(self):
        from studio.writer_setup import bundle, writer_options
        from studio.writer_catalog import PRESETS
        from studio.storage import atomic_json
        setup=self.guided()
        root=self.service.store.root
        self.assertTrue(all('MTP' in p['name'] for p in PRESETS))
        options=writer_options(root)
        self.assertEqual(options[0]['repo'],'bartowski/Qwen_Qwen3.5-9B-GGUF')
        self.assertEqual(options[0]['remaining_bytes'],7091046880)
        self.assertTrue(all('MTP' in o['label'] for o in options))
        atomic_json(setup.choices_path,dict(writer='running',writer_model='9b',video='paused'))
        reopened=self.guided()
        self.assertNotIn('writer',reopened.choices)
        self.assertEqual(reopened.choices['video'],'paused')
        reopened.choose('writer',dict(action='start',model='9b'))
        self.assertEqual(self.guided().choices['writer_repo'],bundle('9b')['repo'])

    def test_writer_choice_queues_only_until_runtime_is_available(self):
        setup=self.guided()
        self.writer.runtime_plan=lambda:dict(download_bytes=3)
        self.writer.start_runtime=lambda:self.writer.state.update(status='completed',bytes=3,total_bytes=3)
        self.assertEqual(setup.choose('writer',dict(action='start'))['writer']['status'],'queued')
        setup.prepare_on_open()
        self.wait()
        setup.tasks['writer'].join(2)
        self.assertEqual(self.writer.starts,1)
        self.assertEqual(self.models.starts,0)
        self.assertEqual(setup.status()['writer']['status'],'completed')

    def test_writer_choice_survives_pause_and_reopen_without_starting_both(self):
        setup = self.guided()
        queued = setup.choose('writer', dict(action='start', model='27b'))['writer']
        self.assertEqual((queued['status'], queued['model']), ('queued', '27b'))
        self.assertEqual(queued['files'][0], 'Qwen3.8-27B-UD-IQ3_S.gguf')
        self.assertEqual([o['remaining_bytes'] for o in queued['options']], [7091046880, 12972029536])
        self.assertEqual(setup.choose('writer', dict(action='start', model='9b'))['writer']['model'], '27b')
        setup.choose('writer', dict(action='pause'))
        reopened = self.guided()
        state = reopened.status()['writer']
        self.assertEqual((state['status'], state['model']), ('cancelled', '27b'))
        self.assertEqual(self.writer.starts, 0)
        started = []
        start = self.writer.start
        def record(choice):
            started.append(choice)
            return start(choice)
        self.writer.start = record
        reopened.runtime_ready = True
        reopened.choose('writer', dict(action='start'))
        reopened.tasks['writer'].join(2)
        self.assertEqual(started, ['27b'])
        self.assertEqual(reopened.status()['writer']['status'], 'completed')

    def test_separate_downloads_are_visible_and_runtime_is_not_a_model(self):
        setup = self.guided()
        self.service.settings.local_writer = SimpleNamespace(downloads=self.writer)
        self.models.state.update(status='downloading', files=['video.safetensors'])
        self.writer.state.update(status='downloading')
        current = setup.status()
        self.assertTrue(current['video']['external_active'])
        self.assertEqual(current['video']['external_files'], ['video.safetensors'])
        self.assertFalse(current['writer']['external_active'])
        self.writer.state.update(repo='other/writer', files=['model.gguf'])
        self.assertTrue(setup.status()['writer']['external_active'])
        self.assertEqual(setup.status()['writer']['external_repo'], 'other/writer')
        self.models.state.update(status='ready')
        self.writer.state.update(status='completed')
        self.assertFalse(setup.status()['video']['external_active'])
        self.assertFalse(setup.status()['writer']['external_active'])

    def test_unknown_writer_cannot_start_the_default(self):
        setup = self.guided()
        with self.assertRaises(StudioError):
            setup.choose('writer', dict(action='start', model='unknown'))
        self.assertEqual(setup.status()['writer']['status'], 'waiting')

    def test_maxine_required(self):
        self.guided()
        self.setup.cancel.wait=lambda timeout:False
        self.maxine.fail=True
        self.setup.prepare_on_open()
        self.assertEqual(self.wait()['status'],'error')
        self.assertEqual(self.maxine.starts,4)
        self.assertEqual(self.models.starts,0)

    def test_pause_is_independent_and_only_interrupted_choices_resume(self):
        for closing in (False,True):
            setup=self.guided()
            started=threading.Event()
            original=self.models.start
            def hold(*args,**kwargs):
                self.models.state.update(status='downloading')
                started.set()
            self.models.total=20
            self.models.start=hold
            setup.prepare_on_open()
            setup.choose('video',dict(action='start'))
            self.assertTrue(started.wait(2))
            if not closing:setup.choose('video',dict(action='pause'))
            self.assertEqual(self.wait()['status'],'completed')
            setup.shutdown()
            self.models.start=original
            again=self.guided()
            again.prepare_on_open()
            if not closing:
                self.assertEqual(again.status()['video']['status'],'cancelled')
                again.choose('video',dict(action='start'))
            again.tasks['video'].join(2)
            self.assertEqual(again.status()['video']['status'],'completed')
            self.assertEqual(self.writer.starts,0)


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
        with patch('studio.discovery.find_model', side_effect=lambda *a, **k: self.lora.starts > 0):
            self.lora.plan = lambda url: {'plan_id': 'test', 'bytes': 131229656}
            plans = self.setup.status()['plans']
            self.assertEqual(plans['base']['bytes'], 35 + 131229656)
            self.setup.start({'pack': 'base', 'confirmed': True})
            self.assertEqual(self.wait()['status'], 'completed')
            self.assertEqual(self.lora.starts, 1)
            self.assertNotIn('h3_extra_lora', self.values)
            self.setup.start({'pack': 'full', 'confirmed': True})
            self.assertEqual(self.wait()['status'], 'completed')
            self.assertEqual(self.lora.starts, 1)
            self.assertNotIn('h3_extra_lora', self.values)

    def test_rtx_in_both_packs_and_failure_requires_retry(self):
        from studio import rtx_download
        with patch('studio.setup_automatic.rtx_download.missing', return_value=['nvngx_vsr.dll']):
            with patch('studio.setup_automatic.rtx_download.install', side_effect=RuntimeError('offline')) as install:
                self.assertEqual(self.setup.status()['plans']['base']['bytes'], 35 + rtx_download.ESTIMATE)
                for pack in ('base', 'full'):
                    self.setup.start({'pack': pack, 'confirmed': True})
                    result = self.wait()
                    self.assertEqual(result['status'], 'error')
                self.assertEqual(install.call_count, 8)

    def test_rtx_only_retry_and_cancel_without_models(self):
        from studio import rtx_download
        started = threading.Event()
        def cancelled(root, cancel, progress):
            started.set()
            self.assertTrue(cancel.wait(3))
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
