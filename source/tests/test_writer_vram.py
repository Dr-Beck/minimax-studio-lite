import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from studio.local_writer import (LocalWriter, ContextMemoryError, WriterStartError,
                                 cache_for, fit_margins, writer_roots)
from studio.settings import DEFAULTS, Settings
from studio.storage import atomic_json


class WriterMemory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.gpu = dict(uuid='GPU-test', name='Laptop', memory_total_mb=12288, memory_used_mb=1200)
        self.cfg = dict(DEFAULTS, builtin_devices=['GPU-test'], builtin_runtime='standard')
        self.w = LocalWriter(SimpleNamespace(store=SimpleNamespace(root=self.root), get=lambda: self.cfg))
        self.addCleanup(self.w.close)
        self.model = dict(id='m', name='Qwen', path='model.gguf', context_max=262144, mtp=False)
        for name, value in [('studio.gpu_telemetry.snapshot', dict(gpus=[self.gpu])),
                            ('studio.local_writer.runtime_installed', True)]:
            stub = patch(name, return_value=value)
            stub.start()
            self.addCleanup(stub.stop)

    def test_cache_is_selected_by_capacity_and_manual_wins(self):
        for size, expected in [(12288,'q4_0'), (16384,'q8_0'), (24576,'q8_0'), (49152,'q8_0')]:
            self.gpu['memory_total_mb'] = size
            self.assertEqual(cache_for(self.cfg,[self.gpu]),expected)
            self.assertEqual(cache_for(dict(self.cfg,builtin_kv_auto=False,builtin_kv_cache='f16'),
                                       [self.gpu]),'f16')

    def test_old_factory_q8_is_automatic_but_explicit_new_q8_survives(self):
        obj = SimpleNamespace(path=self.root/'settings.json')
        for fields, expected in [({},True), (dict(builtin_kv_cache='q8_0'),True),
                                 (dict(builtin_kv_cache='q4_0'),False),
                                 (dict(builtin_context_auto=False,builtin_kv_cache='q8_0'),False),
                                 (dict(builtin_kv_auto=False,builtin_kv_cache='q8_0'),False)]:
            atomic_json(obj.path,fields)
            self.assertEqual(Settings.get(obj)['builtin_kv_auto'],expected)

    def test_fit_before_allocation_then_retry_same_card(self):
        attempts=[]
        def start(settings,model,vision,cancelled=None,probe=False):
            args,env,_,_=self.w.command(settings,model,vision)
            self.assertEqual(env['CUDA_VISIBLE_DEVICES'],'GPU-test')
            self.assertTrue(probe)
            self.assertEqual(args[args.index('--gpu-layers')+1],'all')
            self.assertEqual(args[args.index('--fit-ctx')+1],'16384')
            for key in ['--cache-type-k','--cache-type-v']:
                self.assertEqual(args[args.index(key)+1],'q4_0')
            attempts.append(args)
            if len(attempts)==1:
                self.assertNotIn('--ctx-size',args)
                err=ContextMemoryError('memory')
                err.context=131072
                raise err
            self.assertEqual(args[args.index('--ctx-size')+1],'65536')
            self.w.update(context=65536)
        self.w._ensure_once=start
        self.w.ensure(self.cfg,self.model,False)
        self.assertEqual(len(attempts),2)

    def test_never_try_below_floor_or_silently_switch_to_cpu(self):
        sizes=[]
        def fail(settings,*a,**kw):
            self.assertEqual(settings['builtin_devices'],['GPU-test'])
            sizes.append(settings['builtin_context'])
            err=ContextMemoryError('memory')
            err.context=sizes[-1] or 32768
            raise err
        self.w._ensure_once=fail
        with self.assertRaises(WriterStartError):self.w.ensure(self.cfg,self.model,False)
        self.assertEqual(sizes,[0,16384])

    def test_manual_context_and_cache(self):
        cfg=dict(self.cfg,builtin_context_auto=False,builtin_context=65536,
                 builtin_kv_auto=False,builtin_kv_cache='q8_0')
        args,_,_,_=self.w.command(cfg,self.model,False)
        self.assertEqual(args[args.index('--ctx-size')+1],'65536')
        self.assertEqual(args[args.index('--cache-type-k')+1],'q8_0')

    def test_projector_and_other_apps_reduce_budget(self):
        path=self.root/'vision.gguf'
        path.write_bytes(b'fixture')
        a=fit_margins([self.gpu],None,0)[0]
        self.assertGreater(fit_margins([self.gpu],path,0)[0],a)
        self.gpu['memory_used_mb']+=800
        self.assertEqual(fit_margins([self.gpu],None,0)[0],a+800)

    def test_custom_lm_studio_library(self):
        directory=self.root/'other'
        atomic_json(self.root/'.lmstudio/settings.json',dict(downloadsFolder=str(directory)))
        self.assertIn(directory,writer_roots(self.root,self.root))
