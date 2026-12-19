import importlib.util
import json
from pathlib import Path
import sys
import threading
import time
import types
import unittest
from unittest import mock

PATH = Path(__file__).resolve().parents[1] / 'engine/custom_nodes/studio_bridge/preview_node.py'
spec = importlib.util.spec_from_file_location('preview_node_test', PATH)
p = importlib.util.module_from_spec(spec); spec.loader.exec_module(p)


class PreviewTests(unittest.TestCase):
    def test_same_sampler_continues_after_decision(self):
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); token = 'a' * 32
            folder = root / 'runtime/render-preview' / token; folder.mkdir(parents=True)
            (folder / 'request.json').write_text(json.dumps({'token': token, 'frames': 16, 'fps': 24}))
            (folder / 'heartbeat').touch()
            management = types.ModuleType('comfy.model_management')
            management.throw_exception_if_processing_interrupted = lambda: None
            comfy = types.ModuleType('comfy'); comfy.model_management = management
            events = []
            class Sampler:
                def sample(self, model, sigmas, args, callback, noise, **kw):
                    for i in range(8):
                        events.append(('before', i))
                        callback(i, 'x0', 'x', 8)
                        events.append(('after', i))
                    return noise
            def render(*args):
                events.append(('render',)); return 'test'
            with mock.patch.object(p, 'ROOT', root), mock.patch.object(p, '_render', render), mock.patch.dict(sys.modules, {'comfy': comfy, 'comfy.model_management': management}):
                wrapper = p._PreviewSampler(Sampler(), token, (1, 24, 2, 2, 2))
                result = []
                thread = threading.Thread(target=lambda: result.append(wrapper.sample(None, None, {}, lambda i, *a: events.append(('callback', i)), object())))
                thread.start()
                for _ in range(200):
                    if (folder / 'ready.json').exists(): break
                    time.sleep(.01)
                self.assertEqual(json.loads((folder / 'ready.json').read_text())['step'], 2)
                self.assertNotIn(('after', 1), events)
                (folder / 'decision.json').write_text(json.dumps({'token': token, 'action': 'approve'}))
                thread.join(3)
                self.assertFalse(thread.is_alive())
                self.assertEqual(len(result), 1)
                self.assertIn(('after', 7), events)
                self.assertEqual(events.count(('render',)), 1)

    def test_temporal_trim_and_aspect(self):
        self.assertEqual(p._frame_indices(3, 10, 3), [0, 1, 1, 1, 1, 2, 2])
        with self.assertRaises(ValueError):
            p._frame_indices(0, 13, 3)
        self.assertEqual(p._preview_size(64, 36), (32, 18))
        self.assertEqual(p._preview_size(36, 36), (32, 32))
        self.assertEqual(p._preview_size(36, 64), (18, 32))

    def test_invalid_token_rejected(self):
        with self.assertRaises(ValueError):
            p.StudioPreviewSampler().wrap(None, '../bad', {})

if __name__ == '__main__': unittest.main()
