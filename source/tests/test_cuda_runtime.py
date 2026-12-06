"""Install miniature local fixtures through the same staging and recovery path."""
import hashlib
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT if (ROOT/'studio').is_dir() else ROOT/'source'))
from studio import cuda_runtime as runtime
from studio.storage import StudioError


class Runtime(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.original = self.root/'MiniMaxRuntime/python_embeded'
        for name in ('python.exe','python313.dll','python313.zip','Include/Python.h','libs/python313.lib',
                     'Lib/site-packages/comfy_kitchen/__init__.py',
                     'Lib/site-packages/comfy_kitchen/backends/cuda/_C.abi3.pyd'):
            path = self.original/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'base')
        self.source = self.root/'fixture.whl'
        with zipfile.ZipFile(self.source,'w') as wheel:
            for name in ('torch/__init__.py','torch/lib/torch_cuda.dll','torch/lib/cudart64_12.dll',
                         'triton/_C/libtriton.pyd'):
                wheel.writestr(name,b'compatible')
        self.content = self.source.read_bytes()
        self.sha = hashlib.sha256(self.content).hexdigest()
        self.calls = []
        self.cancel = threading.Event()
        self.dest = self.root/'runtime/compat'/runtime.PROFILE
        self.cache = self.dest.parent/'downloads'/(self.sha+'.whl')
        def download(url, target, size, sha, cancel, progress, client, **kwargs):
            self.calls.append((url,kwargs['workers']))
            target.write_bytes(self.content)
            progress(size,size)
        for item in (patch.object(runtime,'verified',download),
                     patch.object(runtime,'WHEELS',[('torch','https://example.invalid/',len(self.content),self.sha)]),
                     patch.object(runtime,'TOTAL',len(self.content))):
            item.start()
            self.addCleanup(item.stop)
        self.progress = []

    def install(self, **kw):
        return runtime.install(self.root,self.cancel,lambda *args:self.progress.append(args),**kw)

    def test_idempotent_relocatable_install(self):
        exe = self.install()
        self.assertEqual(exe,self.dest/'python.exe')
        self.assertEqual(exe,self.install())
        self.assertEqual(self.calls,[('https://example.invalid/',16)])
        self.assertFalse(self.cache.exists())
        self.assertEqual(self.progress[-1][:2],(len(self.content),len(self.content)))
        self.assertNotIn(str(self.root),(self.dest/'python313._pth').read_text())
        self.assertIn('addsitedir',(self.dest/'Lib/site-packages/studio_shared.pth').read_text())
        self.assertEqual((self.original/'python.exe').read_bytes(),b'base')
        native = 'Lib/site-packages/comfy_kitchen/backends/cuda/_C.abi3.pyd'
        self.assertTrue((self.original/native).is_file())
        self.assertFalse((self.dest/native).exists())

    def test_compat_child_uses_its_own_assembler_and_cache(self):
        import os
        self.install()
        tools = self.dest/'Lib/site-packages/triton/backends/nvidia'
        (tools/'bin').mkdir(parents=True)
        (tools/'bin/ptxas.exe').touch()
        knobs=NS(cache=NS(),nvidia=NS())
        with patch.object(sys,'prefix',str(self.dest)),patch.dict(os.environ,CUDA_HOME='external',TRITON_CACHE_DIR='cache'),\
                patch.dict(sys.modules,triton=NS(knobs=knobs)),patch.object(runtime,'_short',side_effect=lambda p:p):
            runtime.configure_process()
            self.assertEqual(os.environ['CUDA_HOME'],str(tools))
            self.assertEqual(knobs.nvidia.ptxas,str(tools/'bin/ptxas.exe'))
            self.assertEqual(knobs.nvidia.ptxas_blackwell,knobs.nvidia.ptxas)
            self.assertTrue(os.environ.get('TRITON_PTXAS_PATH','').isascii())
            self.assertEqual(Path(os.environ['TRITON_CACHE_DIR']),Path('cache')/runtime.PROFILE)

    def test_non_ascii_compiler_stays_in_python_knobs(self):
        import os
        prefix = self.root/'профиль'/runtime.PROFILE
        prefix.parent.mkdir()
        self.install().parent.rename(prefix)
        path = prefix/'Lib/site-packages/triton/backends/nvidia/bin/ptxas.exe'
        path.parent.mkdir(parents=True)
        path.touch()
        knobs=NS(cache=NS(),nvidia=NS())
        with patch.object(sys,'prefix',str(prefix)),patch.dict(os.environ,TRITON_CACHE_DIR='кэш'),\
                patch.dict(sys.modules,triton=NS(knobs=knobs)),patch.object(runtime,'_short',side_effect=lambda p:p):
            runtime.configure_process()
            self.assertEqual(knobs.nvidia.ptxas,str(path))
            self.assertEqual(knobs.nvidia.ptxas_blackwell,str(path))
            self.assertTrue(knobs.cache.dir.startswith('кэш'))
            self.assertNotIn('TRITON_CACHE_DIR',os.environ)
            self.assertNotIn('TRITON_PTXAS_PATH',os.environ)

    def test_backup_only_when_replacement_is_ready(self):
        self.install().unlink()
        old = self.dest/'marker.txt'
        old.write_text('preserve')
        self.assertIsNone(runtime.installed(self.root))
        with patch.object(runtime,'_extract',side_effect=OSError('test')):
            with self.assertRaises(OSError):
                self.install()
        self.assertTrue(old.exists())
        self.assertTrue(self.cache.is_file())
        self.assertTrue(self.install().is_file())
        backups = list(self.dest.parent.glob(runtime.PROFILE+'-backup-*'))
        self.assertEqual(len(backups),1)
        self.assertEqual((backups[0]/'marker.txt').read_text(),'preserve')
        self.assertEqual(len(self.calls),2)

    def test_failed_activation_returns_old_profile(self):
        self.install()
        original = Path.rename
        def fail(stage,dest):
            if stage.name=='python':
                raise PermissionError('busy')
            return original(stage,dest)
        with patch.object(Path,'rename',fail):
            with self.assertRaises(PermissionError):
                self.install(repair=True)
        self.assertEqual(runtime.installed(self.root),self.dest/'python.exe')

    def test_space_checked_after_cached_download_before_unpack(self):
        self.cache.parent.mkdir(parents=True)
        self.cache.write_bytes(self.content)
        with patch.object(runtime.shutil,'disk_usage',return_value=NS(free=0)):
            with self.assertRaisesRegex(StudioError,'освободите'):
                self.install()
        self.assertTrue(self.cache.exists())
        self.assertFalse(self.dest.exists())
        self.assertFalse(self.calls)

    def test_short_windows_lock_is_retried(self):
        attempt = []
        original = Path.rename
        def busy_once(src,dest):
            if src.name=='python' and not attempt:
                attempt.append(True)
                error=PermissionError('brief lock')
                error.winerror=32
                raise error
            return original(src,dest)
        with patch.object(Path,'rename',busy_once):
            self.assertTrue(self.install().is_file())
        self.assertTrue(attempt)

    def test_cancel_does_not_displace_previous_runtime(self):
        exe = self.install()
        self.cancel.set()
        with self.assertRaises(InterruptedError):
            self.install(repair=True)
        self.assertEqual(runtime.installed(self.root),exe)

    def test_no_archive_escape_or_overwrite(self):
        for name in ('../escape','/escape',r'..\escape','C:/escape','folder/../escape','file:stream','CON.txt'):
            with zipfile.ZipFile(self.source,'w') as wheel:
                wheel.writestr(name,b'bad')
            with self.assertRaises(StudioError):
                runtime._extract(self.source,self.root/'target',self.cancel)
        self.assertFalse((self.root/'escape').exists())

    def test_cached_damage_gets_new_verified_download(self):
        self.cache.parent.mkdir(parents=True)
        self.cache.write_bytes(b'x'*len(self.content))
        self.install()
        self.assertEqual(len(self.calls),1)

    def test_interrupted_download_keeps_resumable_files_and_existing_profile(self):
        exe = self.install()
        part = Path(str(self.cache)+'.studio-download.part')
        def interrupt(*args,**kwargs):
            part.write_bytes(b'first part')
            raise InterruptedError()
        with patch.object(runtime,'verified',interrupt):
            with self.assertRaises(InterruptedError):
                self.install(repair=True)
        self.assertEqual(part.read_bytes(),b'first part')
        self.assertEqual(runtime.installed(self.root),exe)


class Release(unittest.TestCase):
    def test_manifest(self):
        self.assertEqual(runtime.TOTAL,2833427881)
        self.assertEqual({w[0] for w in runtime.WHEELS},{'torch','torchvision','torchaudio','sageattention','triton'})
        for name,url,size,sha in runtime.WHEELS:
            self.assertTrue(url.startswith('https://'))
            self.assertRegex(sha,r'^[0-9a-f]{64}$')


if __name__ == '__main__':
    unittest.main()
