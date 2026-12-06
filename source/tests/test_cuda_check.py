"""No GPU, real driver, model files or network required."""
import contextlib
import importlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
import warnings

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT if (ROOT/'studio').is_dir() else ROOT/'source'))
from studio import cuda_check as cuda, computer_check as computer

HW = dict(gpu=['NVIDIA GeForce RTX 5070 Ti Laptop GPU'], driver='576.80')
WARNING = ('CUDA initialization: Unexpected error from cudaGetDeviceCount(). '
           'Error 801: operation not supported (Triggered internally at C:/Users/private/test.cpp)')


def fake(count):
    return NS(__version__='2.13.0+cu130', version=NS(cuda='13.0'), _C=NS(_cuda_getDeviceCount=count),
              cuda=NS(is_available=lambda: True))


class Diagnosis(unittest.TestCase):
    def test_old_driver_and_warning_without_paths(self):
        def count():
            warnings.warn(WARNING)
            return 0
        with patch.object(cuda,'hardware',return_value=HW), contextlib.redirect_stdout(io.StringIO()) as output:
            result = cuda.check(fake(count))
        self.assertTrue(output.getvalue().isascii())
        self.assertNotIn('private', output.getvalue())
        self.assertEqual(result['code'],'driver_old')
        self.assertEqual(result['cuda_error'],801)
        self.assertEqual(result['driver'],'576.80')
        self.assertIn('cudaGetDeviceCount',result['error'])
        self.assertNotIn('driver_url',result)
        self.assertEqual(cuda.failure_from_output(output.getvalue(),1),result)

    def test_modern_driver_is_not_declared_old_on_801(self):
        info = dict(HW, driver='581.10', cuda='13.0')
        self.assertEqual(cuda.failure(info,WARNING)['code'],'cuda_init')
        self.assertEqual(cuda.failure(dict(HW,cuda='12.8'),WARNING)['code'],'cuda_init')
        self.assertEqual(cuda.failure(dict(driver='',gpu=[],cuda='13.0'),WARNING)['code'],'gpu_unavailable')

    def test_ok_uses_real_count_without_driver_subprocess(self):
        with patch.object(cuda,'hardware',side_effect=AssertionError),contextlib.redirect_stdout(io.StringIO()) as out:
            result = cuda.check(fake(lambda: 1))
        self.assertEqual(result['code'],'ok')
        self.assertIsNone(cuda.failure_from_output(out.getvalue()+'\nUnrelated failure',1))

    def test_fatal_lazy_init_and_failed_computer_check(self):
        begin = cuda.BEGIN+json.dumps(dict(HW,torch='2.13.0',cuda='13.0'))
        result = computer.probe_result(begin.encode(),b'',-1073741819)
        self.assertFalse(result['ready'])
        self.assertEqual(result['cuda']['code'],'driver_old')
        self.assertIn('0xC0000005',result['cuda']['error'])
        with patch.object(cuda,'hardware',return_value=HW):
            failed = cuda.failure_from_output(WARNING+'\nWindows fatal exception: access violation',1)
        self.assertEqual(failed['cuda_error'],801)
        self.assertNotIn('private',str(failed))
        self.assertIsNone(cuda.failure_from_output('Traceback: invalid model',1))

    def test_hardware_requests_only_name_and_version(self):
        completed = NS(stdout=b'NVIDIA GeForce RTX 5070 Ti Laptop GPU, 576.80\n')
        with patch.object(cuda.shutil,'which',return_value='nvidia-smi'),patch.object(cuda.subprocess,'run',return_value=completed) as run:
            self.assertEqual(cuda.hardware(),HW)
        self.assertEqual(run.call_args.args[0][1],'--query-gpu=name,driver_version')
        with patch.object(cuda.shutil,'which',return_value='nvidia-smi'),patch.object(cuda.subprocess,'run',side_effect=OSError):
            self.assertEqual(cuda.hardware(),dict(driver='',gpu=[]))

    def test_first_torch_import_respects_allocator_and_restores_loader(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root/'torch.py').write_text("import os\nallocator = os.environ['PYTORCH_ALLOC_CONF']\n")
            with patch.dict(sys.modules),patch.object(sys,'path',[d]+sys.path),patch.object(sys,'platform','win32'),\
                    patch.object(sys,'meta_path',list(sys.meta_path)),patch.dict(os.environ),patch.object(cuda,'_before_devices') as probe:
                sys.modules.pop('torch',None)
                previous = list(sys.meta_path)
                cuda.watch_torch([])
                # cuda_malloc reads the package location before choosing the
                # allocator. Finding the spec must not consume the observer.
                self.assertEqual(Path(importlib.util.find_spec('torch').origin),root/'torch.py')
                probe.assert_not_called()
                self.assertNotIn('torch',sys.modules)
                os.environ['PYTORCH_ALLOC_CONF']='backend:cudaMallocAsync'
                torch = importlib.import_module('torch')
                self.assertEqual(torch.allocator,'backend:cudaMallocAsync')
                self.assertIs(importlib.import_module('torch'),torch)
                self.assertEqual(previous,sys.meta_path)
                self.assertIs(torch.__loader__,torch.__spec__.loader)
                probe.assert_called_once_with(torch)

    def test_cpu_and_directml_paths_are_not_gated(self):
        with patch.object(sys,'platform','win32'),patch.object(cuda,'_before_devices',side_effect=AssertionError):
            before = list(sys.meta_path)
            for args in (['--cpu'],['--directml'],['--directml=1']):
                cuda.watch_torch(args)
            self.assertEqual(before,sys.meta_path)
        cuda._before_devices(NS(version=NS(cuda=None)))

    def test_override_uses_target_process_and_preserves_native_crash(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            exe = root/'isolated.exe'
            exe.touch()
            service = NS(store=NS(root=root), settings=NS(get=lambda:dict(python_path='other',comfy_path='ComfyUI')))
            check = computer.ComputerCheck(service)
            begin = cuda.BEGIN+json.dumps(dict(HW,cuda='13.0'))
            crash = subprocess.CompletedProcess([], -1073741819, begin.encode(), b'')
            with patch('studio.gpu_policy.resolve',return_value=None),patch.object(computer.subprocess,'run',return_value=crash) as run:
                result = check._run(python_override=exe)
            command = run.call_args.args[0]
            self.assertEqual(Path(command[0]),exe)
            self.assertEqual(command[-1],'verify')
            self.assertEqual(result,check.status())
            self.assertEqual(result,json.loads((root/'runtime/logs/computer-check.log').read_text(encoding='utf8')))
            self.assertEqual(result['cuda']['driver'],HW['driver'])

    def test_verify_computes_and_imports_paired_packages_without_a_real_gpu(self):
        class Value:
            def __add__(self,n):
                return NS(item=lambda:1+n)
        torch=fake(lambda:1)
        torch.ones=lambda n,device:Value() if n==1 and device=='cuda' else None
        torch.cuda.device_count=lambda:1
        torch.cuda.get_device_properties=lambda i:NS(name='GPU',major=12,minor=0)
        torch.cuda.mem_get_info=lambda i:(1,2)
        modules={n:NS() for n in ('triton','sageattention','numpy','transformers','yaml','torchvision','torchaudio')}
        with patch.dict(sys.modules,dict(modules,torch=torch)),patch.object(cuda,'hardware',return_value=HW),\
                contextlib.redirect_stdout(io.StringIO()) as output:
            computer.probe(True)
        result=computer.probe_result(output.getvalue(),' ',0)
        self.assertTrue(result['ready'])
        self.assertEqual([x['name'] for x in result['checks']][-2:],['torchvision','torchaudio'])


class Attention(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.python=self.root/'runtime/compat/cu128-py313-v1/python.exe'
        self.env={'CUDA_VISIBLE_DEVICES':'private-device-1'}
        self.report=dict(cuda='12.8',torch='2.11.0',driver='576.80')
        self.devices=[dict(name='GPU',compute=[8,9])]

    def select(self):
        return cuda.select_attention(self.root,self.python,self.env,self.report,self.devices)

    def test_ada_skips_bad_fp8_and_caches_by_device_driver_and_profile(self):
        with patch.object(cuda,'_try_attention',return_value=True) as attempt:
            self.assertEqual(self.select(),'fp16')
            self.assertEqual(attempt.call_args.args[-1],'fp16')
            self.assertEqual(self.select(),'fp16')
            self.assertEqual(attempt.call_count,1)
            self.assertTrue(cuda.attention_cached(self.root,self.python,self.env))
            path=cuda._attention_path(self.root,self.python,self.env)
            self.assertNotIn('private-device-1',path.read_text())
            self.assertFalse(cuda.attention_cached(self.root,self.python,{'CUDA_VISIBLE_DEVICES':'other'}))
            self.report['driver']='577.80'
            self.select()
            self.assertEqual(attempt.call_count,2)
            self.report['torch']='2.12.0'
            self.select()
            self.assertEqual(attempt.call_count,3)

    def test_native_first_on_blackwell_then_fp16_then_sdpa(self):
        self.devices[0]['compute']=[12,0]
        with patch.object(cuda,'_try_attention',side_effect=[False,False,True]) as attempt:
            self.assertEqual(self.select(),'sdpa')
            self.assertEqual([c.args[-1] for c in attempt.call_args_list],['native','fp16','sdpa'])
        args=['--use-sage-attention','--lowvram']
        cuda.configure_attention(self.root,self.python,args,self.env)
        self.assertEqual(args,['--use-pytorch-cross-attention','--lowvram'])
        self.assertEqual(self.env['STUDIO_ATTENTION'],'sdpa')

    def test_no_success_is_not_cached(self):
        with patch.object(cuda,'_try_attention',return_value=False):
            self.assertEqual(self.select(),'failed')
        self.assertFalse(cuda.attention_cached(self.root,self.python,self.env))

    def test_real_child_abort_is_contained_and_next_child_can_run(self):
        # No torch or GPU here. Exercise the actual subprocess boundary even
        # when the worker exits immediately, without a Python exception.
        pkg=self.root/'studio'
        pkg.mkdir()
        (pkg/'__init__.py').touch()
        (pkg/'cuda_check.py').write_text("import os\ndef attention_probe(mode):\n if mode=='native': os._exit(17)\n return True\n")
        self.python=Path(sys.executable)
        self.env=dict(os.environ)
        self.devices[0]['compute']=[12,0]
        self.assertEqual(self.select(),'fp16')

    def test_fp16_binding_is_lazy_and_sets_fp32_accumulation(self):
        (self.root/'sageattention.py').write_text("def sageattn_qk_int8_pv_fp16_cuda(**kw): return kw\n")
        with patch.dict(sys.modules),patch.object(sys,'path',[str(self.root)]+sys.path),\
                patch.object(sys,'meta_path',list(sys.meta_path)),patch.object(sys,'platform','win32'),\
                patch.dict(os.environ,STUDIO_ATTENTION='fp16'),contextlib.redirect_stdout(io.StringIO()):
            sys.modules.pop('sageattention',None)
            sys.modules['torch']=NS(version=NS(cuda=None))
            cuda.watch_torch([])
            self.assertIsNotNone(importlib.util.find_spec('sageattention'))
            self.assertNotIn('sageattention',sys.modules)
            sage=importlib.import_module('sageattention')
            self.assertEqual(sage.sageattn(tensor_layout='NHD'),dict(pv_accum_dtype='fp32',tensor_layout='NHD'))


if __name__ == '__main__':
    unittest.main()
