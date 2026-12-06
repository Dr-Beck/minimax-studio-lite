import io
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from studio.cuda_recovery import BUNDLED, needs_runtime
from studio.cuda_runtime import PROFILE
from studio.engine import Engine
from studio.setup_automatic import AutomaticSetup
from studio.storage import StudioError


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / 'BUILD.json').write_text('{"edition":"lite"}')
        self.candidate = self.root / 'runtime/compat' / PROFILE / 'python.exe'
        for p in (self.root / BUNDLED, self.candidate):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.touch()
        self.values = dict(python_path=BUNDLED, comfy_url='http://127.0.0.1:8189')
        store = SimpleNamespace(root=self.root, lock=threading.RLock())
        settings = SimpleNamespace(get=lambda:dict(self.values), update=self.values.update)
        self.engine = Engine(store, settings)
        self.engine.service = SimpleNamespace(store=store, settings=settings, engine=self.engine,
            desktop_mode=True, closing=threading.Event(), events=Mock(),
            computer_check=SimpleNamespace(lock=threading.Lock()))
        self.c = self.engine.compat
        self.old = dict(code='driver_old', message='CUDA 13', cuda='13.0', cuda_error=801,
                        driver='576.00', gpu=['RTX 5070 Ti Laptop'])
        self.ok = dict(ready=True, cuda=dict(code='ok', cuda='12.8'))
        for target, name in [('studio.cuda_check.hardware','hardware'), ('studio.computer_check.ComputerCheck._run','probe'),
                             ('studio.cuda_runtime.install','install'), ('studio.cuda_runtime.installed','installed')]:
            p = patch(target)
            setattr(self, name, p.start())
            self.addCleanup(p.stop)
        self.hardware.return_value = dict(driver='576.00', gpu=self.old['gpu'])
        self.probe.side_effect = [dict(ready=False,cuda=self.old), self.ok]
        self.install.return_value = self.installed.return_value = self.candidate
        self.addCleanup(self.c.close)

    def wait(self):
        self.c.thread.join(3)
        self.assertFalse(self.c.thread.is_alive())

    def test_automatic_recovery_queues_one_launch_and_tests_before_switching(self):
        entered, release = threading.Event(), threading.Event()
        def install(root, cancel, progress, *, repair=False):
            progress(120, 300, 'test')
            entered.set()
            release.wait(3)
            return self.candidate
        self.install.side_effect = install
        with patch.object(self.engine, '_start_reserved', return_value=dict(status='starting')) as launch:
            self.c.begin()
            self.assertTrue(entered.wait(2))
            self.assertEqual(self.engine.status()['bytes'],120)
            self.assertEqual(self.values['python_path'], BUNDLED)
            for _ in range(3):
                self.assertEqual(self.engine.start()['status'],'starting')
            self.assertFalse(self.engine.status()['early'])
            release.set()
            self.wait()
            self.install.assert_called_once()
            launch.assert_called_once()
            self.assertEqual(self.probe.call_args.kwargs['python_override'],self.candidate)
            self.assertEqual(self.root/self.values['python_path'],self.candidate)

    def test_new_lightweight_base_installs_only_the_selected_profile(self):
        (self.root/'MiniMaxRuntime/studio-cu128-base.json').write_text('{"schema":1,"cuda":"12.8"}')
        self.probe.side_effect = [self.ok]
        self.c.begin()
        self.wait()
        self.install.assert_called_once()
        self.probe.assert_called_once_with(python_override=self.candidate)
        self.assertEqual(self.root/self.values['python_path'], self.candidate)
        self.assertIsNone(self.c.begin())
        self.assertTrue(self.c.stamp.is_file())
        self.values['gpu_execution'] = {'mode':'single', 'primary_uuid':'other'}
        self.probe.side_effect = [self.ok]
        self.c.begin()
        self.wait()
        self.assertEqual(self.probe.call_count, 2)
        self.install.assert_called_once()

    def test_new_base_resumes_after_losing_network(self):
        (self.root/'MiniMaxRuntime/studio-cu128-base.json').touch()
        self.install.side_effect = [OSError('offline'), self.candidate]
        self.probe.side_effect = [self.ok]
        self.c.begin()
        self.wait()
        self.assertEqual(self.c.state['status'], 'error')
        self.assertEqual(self.values['python_path'], BUNDLED)
        self.c.begin(retry=True)
        self.wait()
        self.assertEqual(self.root/self.values['python_path'], self.candidate)

    def test_native_exit_after_cached_success_can_recover_once(self):
        proc = self.engine.process = SimpleNamespace(pid=42, _studio_launch={'allow_switch':False}, poll=lambda:1)
        with patch.object(self.engine, '_start_reserved', return_value=dict(status='starting')) as launch:
            self.c.after_exit(proc, self.old)
            self.wait()
            self.c.after_exit(proc, self.old)
            self.install.assert_called_once()
            launch.assert_called_once()

    def test_no_reinstall_on_transient_failure_with_selected_profile(self):
        self.values['python_path'] = self.candidate.relative_to(self.root).as_posix()
        self.probe.side_effect = [dict(cuda=dict(code='cuda_init', message='busy', cuda='12.8'))]
        self.c.begin(retry=True)
        self.wait()
        self.assertEqual(self.c.state['status'], 'error')
        self.install.assert_not_called()

    def test_failure_preserves_original_and_retry_recovers(self):
        self.probe.side_effect = [dict(cuda=self.old), dict(ready=False, cuda=dict(code='cuda_init',message='test')),
                                  dict(cuda=self.old), self.ok]
        self.c.begin()
        self.wait()
        self.assertEqual(self.values['python_path'], BUNDLED)
        self.assertEqual(self.engine.status()['status'],'error')
        self.assertEqual(self.engine.status()['diagnostic']['code'],'cuda_init')
        self.c.begin(retry=True)
        self.wait()
        self.assertIsNone(self.c.state)
        self.assertEqual(self.root/self.values['python_path'],self.candidate)

    def test_gpu_selection_changed_during_check_is_retested_before_launch(self):
        def first(*args, **kwargs):
            self.values['gpu_execution'] = {'mode':'single', 'primary_uuid':'changed'}
            self.probe.side_effect = [self.ok]
            return self.ok
        self.probe.side_effect = first
        self.c.begin()
        self.wait()
        self.assertEqual(self.probe.call_count, 2)
        self.assertEqual(self.c.checked, self.c.selection())
        self.assertIsNone(self.c.state)

    def test_healthy_or_external_unchanged(self):
        self.probe.side_effect = [self.ok]
        self.c.begin()
        self.wait()
        self.assertEqual(self.values['python_path'], BUNDLED)
        self.install.assert_not_called()
        self.values['python_path']='external/python.exe'
        self.assertIsNone(self.c.begin(retry=True))
        self.probe.assert_called_once()

    def test_no_blind_download_for_missing_gpu_or_other_cuda(self):
        self.assertFalse(needs_runtime(dict(code='gpu_unavailable',cuda='13.0',cuda_error=100)))
        self.assertFalse(needs_runtime(dict(self.old,cuda='12.8')))
        self.assertTrue(needs_runtime(dict(self.old,code='cuda_init',driver='600.00')))

    def test_never_overwrite_user_selection_during_install(self):
        def change(*args, **kwargs):
            self.values['python_path']='external/python.exe'
            return self.candidate
        self.install.side_effect=change
        self.c.begin()
        self.wait()
        self.assertEqual(self.values['python_path'],'external/python.exe')

    def test_engine_failed_after_spawn_does_not_mark_models_missing(self):
        e=self.engine
        setup=AutomaticSetup(e.service, None, None)
        setup.lanes['video']['status']='completed'
        setup.state['status']='completed'
        e.launch_state=dict(status='starting', message='starting')
        self.assertFalse(setup.status()['connected'])
        line=('STUDIO_CUDA='+json.dumps(self.old)+'\n').encode()
        e.process=SimpleNamespace(pid=42,stdout=io.BytesIO(line),wait=lambda:1,poll=lambda:1)
        e.watch_process(e.process,self.root/'engine.log')
        with patch.object(e,'call',side_effect=StudioError('offline')):
            self.assertEqual(e.status(True)['diagnostic']['cuda_error'],801)
        status=setup.status()
        self.assertEqual(status['video']['status'],'completed')
        self.assertEqual(status['engine']['status'],'error')
        self.assertFalse(status['connected'])
        e.launch_state=dict(status='ready', message='ready')
        self.assertTrue(setup.status()['connected'])
        e.launch_state=dict(status='stopped', message='')
        self.assertFalse(setup.status()['connected'])
        old=e.process
        old.stdout=io.BytesIO(line)
        e.process=None
        e.watch_process(old,self.root/'engine.log')
        self.assertEqual(setup.status()['engine']['status'],'stopped')
