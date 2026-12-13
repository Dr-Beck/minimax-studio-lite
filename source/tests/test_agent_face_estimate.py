import json
import tempfile
import unittest
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.face_refine_estimate import estimate


class FaceEstimateTests(unittest.TestCase):
    def test_only_matching_completed_measured_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service = SimpleNamespace(store=SimpleNamespace(root=root),
                                      settings=SimpleNamespace(get=lambda: {'gpu_execution': {'primary_uuid': 'gpu-a'}}),
                                      engine=SimpleNamespace())
            scene = {'face_refine': True}
            def preview():
                with patch('studio.resolution.project_dimensions', return_value=(1024, 576)):
                    return estimate(service, {}, scene, {'delivered_frames': 120})
            self.assertEqual(preview()['status'], 'unavailable')
            for name, status, gpu, frames, seconds in [('a', 'completed', 'gpu-a', 120, 10),
                    ('b', 'completed', 'gpu-a', 120, 20), ('c', 'skipped', 'gpu-a', 120, 2),
                    ('d', 'completed', 'gpu-b', 120, 3), ('e', 'completed', 'gpu-a', 121, 4),
                    ('f', 'completed', 'gpu-a', 120, None)]:
                path = root/'Output'/'project'/'takes'/name/'face-refine.json'
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps({'status': status, 'timing_sample': {'gpu_uuid': gpu,
                    'width': 1024, 'height': 576, 'frames': frames, 'seconds': seconds}}), encoding='utf-8')
            del service._face_refine_estimate_cache
            result = preview()
            self.assertEqual((result['status'], result['samples'], result['seconds']), ('estimated', 2, 15))
            scene['face_refine'] = False
            self.assertEqual(preview()['status'], 'disabled')
