"""CPU-only coverage for shared video seed decisions and persistent take receipts."""
import copy
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.seed_options import resolve_video_attempt


class SeedRetakeTests(unittest.TestCase):
    def scene(self, takes=None, seed=10, accepted=None, prompt='same'):
        return {'seed': seed, 'seed_mode': 'fixed', 'takes': takes or [],
                'accepted_take_id': accepted, 'prompt': prompt}

    def test_failures_and_unselected_retries_exclude_all_prior_seeds_after_restart(self):
        scene = self.scene([{'id': 'a', 'status': 'failed', 'seed': 10, 'prompt': 'same'}])
        with patch('studio.seed_options.secrets.randbelow', return_value=10):
            self.assertEqual(resolve_video_attempt(scene), 11)
            scene['takes'].append({'id': 'b', 'status': 'failed', 'seed': 11, 'prompt': 'same'})
            restarted = json.loads(json.dumps(scene))
            self.assertEqual(resolve_video_attempt(restarted), 12)
            restarted['takes'].append({'id': 'c', 'status': 'completed', 'seed': 12, 'prompt': 'same'})
            self.assertEqual(resolve_video_attempt(restarted), 13)

    def test_new_scene_manual_seed_and_reproduce_success(self):
        scene = self.scene()
        self.assertEqual(resolve_video_attempt(scene), 10)
        scene['takes'].append({'id': 'a', 'status': 'failed', 'seed': 10, 'prompt': 'same'})
        scene['seed'] = 95
        self.assertEqual(resolve_video_attempt(scene), 95)
        scene['takes'].append({'id': 'b', 'status': 'failed', 'seed': 95, 'prompt': 'same'})
        scene['seed'] = 10  # An old client sent A after A -> B; do not repeat it.
        with patch('studio.seed_options.secrets.randbelow', return_value=10):
            self.assertEqual(resolve_video_attempt(scene), 11)
        accepted = self.scene([{'id': 'ok', 'status': 'completed', 'seed': 10, 'prompt': 'same'}], accepted='ok')
        self.assertEqual(resolve_video_attempt(accepted), 10)
        self.assertEqual(resolve_video_attempt(copy.deepcopy(accepted), reuse_seed=True), 10)
        with patch('studio.seed_options.secrets.randbelow', return_value=10):
            self.assertEqual(resolve_video_attempt(accepted, retake=True, reuse_seed=True), 11)

    def test_changed_prompt_of_accepted_take_is_a_correction(self):
        scene = self.scene([{'id': 'ok', 'status': 'completed', 'seed': 10, 'prompt': 'same'}],
                           accepted='ok', prompt='corrected')
        with patch('studio.seed_options.secrets.randbelow', return_value=10):
            self.assertEqual(resolve_video_attempt(scene), 11)


if __name__ == '__main__':
    unittest.main()
