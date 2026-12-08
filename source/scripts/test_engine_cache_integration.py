"""CPU-only integration checks for optional engine cache scheduling."""
import io
from pathlib import Path
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from studio import service, setup_automatic, setup_runtime_packages as packages, cuda_recovery


class Settings:
    def __init__(self, values): self.values = values
    def get(self): return dict(self.values)
    def update(self, values): self.values.update(values)


class IntegrationTests(unittest.TestCase):
    def setUp(self):
        bench = ROOT / 'runtime/bench'
        bench.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(prefix='cache-integration-', dir=bench)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.mock_cache = types.ModuleType('studio.engine_cache')
        self.mock_cache.schedule = mock.Mock()
        self.mock_cache.stop = mock.Mock()
        self.modules = mock.patch.dict(sys.modules, {'studio.engine_cache': self.mock_cache})
        self.modules.start()
        self.addCleanup(self.modules.stop)

    def paths(self, python='custom/python.exe', comfy='custom/ComfyUI'):
        exe = self.root / python; exe.parent.mkdir(parents=True, exist_ok=True); exe.touch()
        folder = self.root / comfy; folder.mkdir(parents=True, exist_ok=True); (folder / 'main.py').touch()
        return exe, folder

    def fake_service(self, settings):
        obj = service.Service.__new__(service.Service)
        obj.store = types.SimpleNamespace(root=self.root)
        obj.settings = Settings(settings)
        return obj

    def test_selected_paths_and_refresh(self):
        exe, comfy = self.paths()
        obj = self.fake_service({'python_path': 'custom/python.exe', 'comfy_path': 'custom/ComfyUI'})
        obj.prepare_engine_cache(refresh=True)
        self.mock_cache.schedule.assert_called_once_with(self.root, exe, comfy, refresh=True)
        obj.stop_engine_cache(); self.mock_cache.stop.assert_called_once_with(self.root)

    def test_first_open_bundled_fallback_and_missing_install(self):
        exe, comfy = self.paths('MiniMaxRuntime/python_embeded/python.exe', 'MiniMaxRuntime/ComfyUI')
        obj = self.fake_service({'python_path': 'missing/python.exe', 'comfy_path': 'missing/comfy'})
        obj.prepare_engine_cache()
        self.mock_cache.schedule.assert_called_once_with(self.root, exe, comfy, refresh=False)
        self.mock_cache.schedule.reset_mock(); exe.unlink(); obj.prepare_engine_cache()
        self.mock_cache.schedule.assert_not_called()

    def test_cache_failure_never_blocks_service(self):
        self.paths()
        obj = self.fake_service({'python_path': 'custom/python.exe', 'comfy_path': 'custom/ComfyUI'})
        self.mock_cache.schedule.side_effect = RuntimeError('cache failure')
        obj.prepare_engine_cache()
        self.mock_cache.stop.side_effect = RuntimeError('cache failure')
        obj.stop_engine_cache()

    def test_normal_service_start_schedules_before_planner(self):
        exe, comfy = self.paths()
        store = types.SimpleNamespace(root=self.root)
        settings = Settings({'python_path': 'custom/python.exe', 'comfy_path': 'custom/ComfyUI'})
        settings.local_writer = types.SimpleNamespace(external_only=False)
        class EndOfTest(Exception): pass
        def planner(_):
            self.mock_cache.schedule.assert_called_once_with(self.root, exe, comfy, refresh=False)
            raise EndOfTest()
        with mock.patch.object(service, 'Store', return_value=store), mock.patch.object(service, 'Settings', return_value=settings), mock.patch.object(service, 'Engine'), mock.patch.object(service, 'Planner', side_effect=planner):
            with self.assertRaises(EndOfTest): service.Service(self.root)

    def test_wizard_open_schedules_during_setup(self):
        obj = setup_automatic.AutomaticSetup.__new__(setup_automatic.AutomaticSetup)
        obj.service = types.SimpleNamespace(store=types.SimpleNamespace(root=self.root), agent_mode=False, desktop_mode=False, jobs={}, prepare_engine_cache=mock.Mock())
        obj.lock = threading.RLock(); obj.opened = False; obj.closing = False
        obj.preparation = {}; obj.lanes = {}; obj.tasks = {}; obj.status = mock.Mock(return_value={})
        obj._start_components = mock.Mock(); obj._discover = mock.Mock()
        with mock.patch.object(setup_automatic, 'metadata', return_value=(None, {'edition': 'lite'})), mock.patch.object(setup_automatic, 'accepted', return_value=True), mock.patch.object(setup_automatic.threading, 'Thread'):
            obj.prepare_on_open()
        obj.service.prepare_engine_cache.assert_called_once_with()
        obj._start_components.assert_called_once_with()

    def test_install_callback_only_after_actual_new_file(self):
        callback = mock.Mock()
        runner = packages.RuntimePackages(self.root, on_changed=callback)
        item = {'url':'https://files.pythonhosted.org/example', 'filename':'component.bin', 'size':3, 'sha256':'unused', 'name':'component', 'files':['runtime/python/component.bin']}
        def fake_download(url, archive, *args, **kwargs): Path(archive).write_bytes(b'abc')
        with mock.patch.object(packages, 'verified', side_effect=fake_download):
            runner._run([item]); self.assertEqual(runner.state['status'], 'completed')
            self.assertEqual((self.root / item['files'][0]).read_bytes(), b'abc')
            callback.assert_called_once_with()
            callback.reset_mock(); runner._run([item]); callback.assert_not_called()

    def test_partial_install_refreshes_even_if_following_download_fails(self):
        callback = mock.Mock(); runner = packages.RuntimePackages(self.root, on_changed=callback)
        item = {'url':'https://files.pythonhosted.org/example', 'filename':'component.bin', 'size':3, 'sha256':'unused', 'name':'component', 'files':['runtime/python/component.bin']}
        def fake_download(url, archive, *args, **kwargs):
            if Path(archive).exists(): raise OSError('download failed')
            Path(archive).write_bytes(b'abc')
        with mock.patch.object(packages, 'verified', side_effect=fake_download): runner._run([item, item])
        self.assertEqual(runner.state['status'], 'error'); callback.assert_called_once_with()

    def test_http_server_wires_runtime_callback(self):
        from studio import http, agent_console
        obj = self.fake_service({})
        obj.prepare_engine_cache = mock.Mock()
        console = types.SimpleNamespace(shutdown_callback=None)
        with mock.patch.object(http.ThreadingHTTPServer, '__init__', return_value=None), mock.patch.object(setup_automatic, 'AutomaticSetup'), mock.patch.object(agent_console, 'AgentConsole', return_value=console), mock.patch.object(agent_console, 'publish_connection'):
            server = http.StudioHTTPServer(('127.0.0.1', 0), obj)
        server.runtime_packages.on_changed()
        obj.prepare_engine_cache.assert_called_once_with(refresh=True)
        self.assertIsNone(server.maxine_packages.on_changed)

    def test_cu128_switch_cancels_then_reschedules_selected_python(self):
        base, comfy = self.paths('MiniMaxRuntime/python_embeded/python.exe', 'MiniMaxRuntime/ComfyUI')
        lean = self.root / 'MiniMaxRuntime/studio-cu128-base.json'; lean.touch()
        candidate = self.root / 'runtime/compat/cu128/python.exe'; candidate.parent.mkdir(parents=True); candidate.touch()
        obj = self.fake_service({'python_path': str(base.relative_to(self.root)), 'comfy_path': str(comfy.relative_to(self.root))})
        obj.computer_check = types.SimpleNamespace(lock=threading.RLock())
        obj.stop_engine_cache = mock.Mock(wraps=obj.stop_engine_cache)
        obj.prepare_engine_cache = mock.Mock(wraps=obj.prepare_engine_cache)
        engine = types.SimpleNamespace(store=types.SimpleNamespace(root=self.root, lock=threading.RLock()), settings=obj.settings, service=obj)
        compat = cuda_recovery.Compatibility(engine); compat.managed = mock.Mock(return_value=True)
        selection = compat.selection()
        checker = mock.Mock(); checker._run.return_value = {'ready': True, 'cuda': {'code':'ok'}}
        from studio import cuda_runtime, cuda_check, computer_check
        with mock.patch.object(cuda_runtime, 'install', return_value=str(candidate)), mock.patch.object(cuda_check, 'hardware', return_value={}), mock.patch.object(computer_check, 'ComputerCheck', return_value=checker):
            compat._prepare(False, selection)
        self.mock_cache.stop.assert_called_once_with(self.root)
        self.mock_cache.schedule.assert_called_once_with(self.root, candidate, comfy, refresh=False)
        self.assertEqual((self.root / obj.settings.get()['python_path']).resolve(), candidate)


if __name__ == '__main__': unittest.main(verbosity=2)
