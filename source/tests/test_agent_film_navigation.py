import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio import agent_film
from studio.storage import StudioError


class Store:
    def __init__(self, project):
        from threading import RLock
        self.project = project
        self.lock = RLock()

    def get(self, pid):
        return self.project

    def save(self, project, reason):
        project['revision'] += 1

    def update(self, pid, payload):
        self.project['scenes'][payload['scenes'][0]['index']]['prompt'] = payload['scenes'][0]['prompt']
        self.save(self.project, 'user_edit')

    def project_dir(self, pid):
        return '.'


class FilmNavigationTests(unittest.TestCase):
    def setUp(self):
        scene = {'id': 'scene', 'title': '', 'description': 'scene', 'duration': 5,
                 'control_card': None, 'takes': [], 'accepted_take_id': None}
        self.p = {'id': 'project', 'revision': 1, 'plan': 'plan', 'plan_approved': True,
                  'scenes': [scene], 'exports': []}
        self.p['agent_film'] = {'id': 'auth', 'state': 'active', 'host_pid': os.getpid(),
            'contract': agent_film.contract(self.p), 'prefix': [], 'selected': [], 'start_index': 0,
            'attempts': {}, 'attempt_history': {}, 'target_seconds': 5, 'planned_seconds': 5,
            'expected_seconds': 5}
        self.store = Store(self.p)
        self.s = SimpleNamespace(store=self.store, jobs={})
        self.s.checked = lambda pid, payload: self.p
        def accept(pid, index, payload, **kwargs):
            self.p['scenes'][index]['accepted_take_id'] = payload['take_id']
        self.s.accept = accept
        self.console = SimpleNamespace(service=self.s)
        self.patch = patch('studio.single_film.add_single_films')
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def test_select_explicit_owned_history_and_export(self):
        scene = self.p['scenes'][0]
        scene['takes'] = [{'id': 'old', 'status': 'completed'}, {'id': 'new', 'status': 'completed'},
                          {'id': 'foreign', 'status': 'completed'}]
        a = self.p['agent_film']
        a['attempt_history'] = {'0': [{'state': 'submitted', 'job_id': 'j1', 'take_id': 'old'}]}
        a['attempts'] = {'0': {'state': 'submitted', 'job_id': 'j2', 'take_id': 'new'}}
        self.s.jobs = {'j1': {'id': 'j1', 'status': 'completed', 'take_id': 'old'},
                       'j2': {'id': 'j2', 'status': 'completed', 'take_id': 'new'}}
        self.assertEqual(len(agent_film.view(self.s, 'project')['eligible_takes']), 2)
        with self.assertRaises(StudioError):
            agent_film.dispatch(self.console, 'film_select', 'project', {'revision': 1, 'authorization_id': 'auth', 'scene_index': 0, 'take_id': 'foreign'})
        result = agent_film.dispatch(self.console, 'film_select', 'project', {'revision': 1, 'authorization_id': 'auth', 'scene_index': 0, 'take_id': 'old'})
        self.assertEqual(scene['accepted_take_id'], 'old')
        self.assertEqual(result['next_action']['action'], 'film_export')
        self.assertEqual(result['next_action']['payload']['revision'], result['revision'])

    def test_stop_exposes_separate_exact_cancel(self):
        self.p['agent_film']['attempts'] = {'0': {'job_id': 'j1', 'take_id': 't'}}
        self.s.jobs['j1'] = {'id': 'j1', 'status': 'running'}
        result = agent_film.dispatch(self.console, 'film_stop', 'project', {'authorization_id': 'auth'})
        self.assertEqual(result['cancel_if_requested']['payload']['job_id'], 'j1')
        self.assertEqual(self.s.jobs['j1']['status'], 'running')

    def test_completed_export_points_to_result(self):
        self.p['scenes'][0]['accepted_take_id'] = 't'
        a = self.p['agent_film']
        a['selected'] = [{'index': 0, 'take_id': 't'}]
        a['state'] = 'exporting'
        a['export_attempt'] = {'state': 'submitted', 'job_id': 'export'}
        a['export_job_id'] = 'export'
        self.s.jobs['export'] = {'id': 'export', 'status': 'completed'}
        result = agent_film.view(self.s, 'project')
        self.assertEqual(result['next_action']['arguments'], {'kind': 'result', 'project_id': 'project'})

    def test_unapproved_film_points_to_approve(self):
        self.p.pop('agent_film')
        self.p['plan_approved'] = False
        result = agent_film.view(self.s, 'project')
        self.assertEqual(result['next_action']['action'], 'approve_plan')
        self.assertEqual(result['next_action']['payload']['revision'], 1)

    def test_planned_controls_use_model_turbo_when_steps_null(self):
        from studio.agent_generation_review import review
        self.store.root = Path('.')
        self.s.settings = SimpleNamespace(get=lambda: {'comfy_path': '.', 'h3_turbo_models': {'model.safetensors': True}})
        self.p.update(resolution_mp=.6, aspect_ratio='9:16')
        self.p['scenes'][0]['steps'] = None
        with patch('studio.h3_models.effective_model', return_value='model.safetensors'):
            data = review(self.s, self.p)
        row = data['scenes'][0]
        self.assertEqual((row['steps'], row['resolution_mp'], row['aspect_ratio']), (4, .6, '9:16'))
        self.assertLess(row['width'], row['height'])
        self.assertIn('draft', data['instruction'])

    def test_unverified_prompt_points_to_inputs(self):
        self.p['scenes'][0]['prompt'] = 'Unverified prompt'
        result = agent_film.view(self.s, 'project')
        self.assertEqual(result['prompt_readiness'], 'unverified')
        self.assertEqual(result['next_action']['arguments']['kind'], 'inputs')

    def test_retake_preserves_attempt_and_enforces_budget(self):
        scene = self.p['scenes'][0]
        scene.update(prompt='old prompt', takes=[{'id': 'old', 'status': 'completed',
                                                  'face_refine': {'status': 'skipped'}}])
        self.p['agent_film']['attempts']['0'] = {'state': 'submitted', 'job_id': 'oldjob', 'take_id': 'old'}
        self.s.jobs['oldjob'] = {'id': 'oldjob', 'status': 'completed', 'take_id': 'old'}
        self.console.prepare = lambda *args: None
        def render(pid, index, payload):
            self.s.jobs['newjob'] = {'id': 'newjob', 'status': 'running', 'take_id': 'new'}
            scene['takes'].append({'id': 'new', 'status': 'running'})
            return {'job_id': 'newjob'}
        self.s.render = render
        payload = {'revision': 1, 'authorization_id': 'auth', 'scene_index': 0, 'take_id': 'old',
                   'reason': 'Wrong action', 'prompt': 'new prompt', 'max_retakes': 1}
        result = agent_film.dispatch(self.console, 'film_retake', 'project', payload)
        self.assertEqual(result['job_id'], 'newjob')
        self.assertEqual(scene['prompt'], 'new prompt')
        self.assertEqual(scene['takes'][0]['face_refine']['status'], 'skipped')
        self.assertEqual(self.p['agent_film']['attempt_history']['0'][0]['take_id'], 'old')
        self.assertEqual(agent_film.view(self.s, 'project')['retake_count'], 1)
        with self.assertRaises(StudioError):
            agent_film.dispatch(self.console, 'film_retake', 'project', payload)
        self.s.jobs['newjob']['status'] = 'completed'
        scene['takes'][1]['status'] = 'completed'
        with self.assertRaises(StudioError):
            agent_film.dispatch(self.console, 'film_retake', 'project',
                                {**payload, 'take_id': 'new', 'prompt': 'another prompt'})
        self.assertEqual(len(scene['takes']), 2)

    def test_retake_without_prompt_preserves_the_original_prompt(self):
        scene = self.p['scenes'][0]
        scene.update(prompt='same prompt', takes=[{'id': 'old', 'status': 'completed'}])
        self.p['agent_film']['attempts']['0'] = {'state': 'submitted', 'job_id': 'oldjob', 'take_id': 'old'}
        self.s.jobs['oldjob'] = {'id': 'oldjob', 'status': 'completed', 'take_id': 'old'}
        self.console.prepare = lambda *args: None
        def render(pid, index, payload):
            self.assertTrue(payload['retake'])
            self.s.jobs['newjob'] = {'id': 'newjob', 'status': 'running', 'take_id': 'new'}
            scene['takes'].append({'id': 'new', 'status': 'running'})
            return {'job_id': 'newjob'}
        self.s.render = render
        result = agent_film.dispatch(self.console, 'film_retake', 'project',
            {'revision': 1, 'authorization_id': 'auth', 'scene_index': 0,
             'take_id': 'old', 'reason': 'Wrong action', 'max_retakes': 1})
        self.assertEqual(result['job_id'], 'newjob')
        self.assertEqual(scene['prompt'], 'same prompt')


if __name__ == '__main__':
    unittest.main()
