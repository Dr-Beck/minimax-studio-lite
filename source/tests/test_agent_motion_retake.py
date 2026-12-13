"""CPU-only seed history and recovery checks for long motion chains."""
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from studio import long_motion_worker
from studio.seed_options import resolve_video_attempt
import test_agent_client_integration as integration


class Store:
    def __init__(self, rows):
        self.rows = rows
        self.lock = threading.RLock()

    def get(self, pid):
        return self.rows[pid]


class MotionRetakeTests(unittest.TestCase):
    def test_new_chain_collects_all_prior_part_seeds(self):
        store = Store({'child': {'scenes': [
            {'takes': [{'seed': 42, 'status': 'failed'}, {'seed': 43, 'status': 'completed'}]},
            {'takes': [{'seed': 55, 'status': 'completed'}]}]}})
        service = SimpleNamespace(store=store)
        runs = {'asset': {'scene_index': 0, 'child_project_id': 'child', 'initial_seed': 10,
                          'seed_history': {'0': [40], '1': [54]}}}
        history = long_motion_worker.previous_seed_history(service, runs, 0)
        self.assertEqual(history, {'0': [10, 40, 42, 43], '1': [10, 54, 55]})
        scene = {'seed': 10, 'seed_mode': 'fixed', 'takes': [], '_retake_seed_history': history['0']}
        with patch('studio.seed_options.secrets.randbelow', return_value=40):
            self.assertEqual(resolve_video_attempt(scene), 44)
        self.assertEqual(long_motion_worker.previous_seed_history(service, runs, 1), {})

    def test_existing_completed_child_is_reused_without_render(self):
        completed = {'id': 'job', 'project_id': 'child', 'agent_request_id': 'run-render-0',
                     'status': 'completed', 'created_at': '1', 'take_id': 'old'}
        service = SimpleNamespace(store=Store({}), jobs={'job': completed})
        parent = {'long_motion_run': 'run', 'id': 'parent'}
        with patch.object(long_motion_worker, '_check'), patch.object(long_motion_worker, 'request_id'):
            result = long_motion_worker._step(service, parent, 'child', 'render-0',
                                              lambda revision: self.fail('must not launch'))
        self.assertIs(result, completed)

    def test_motion_boundary_render_uses_fresh_seed_without_mutating_previous_take(self):
        fixture = integration.AgentIntegrationTests('test_owner_workflow_and_event_wait')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        service = fixture.service
        project = fixture.server.agent_console.dispatch('create', None, {'recipe': 'text_video', 'scene_count': 2, 'scene_duration': 5, 'seed': 42, 'seed_mode': 'fixed'})
        pid = project['id']
        project = service.store.update(pid, {'revision': project['revision'], 'scenes': [{'index': 1, 'prompt': 'Move.'}]})
        project['scenes'][1]['takes'].append({'id': 'old', 'status': 'completed', 'seed': 42, 'prompt': 'Move.'})
        service.store.save(project, 'fixture_motion_take')
        service.graph_with_alternative = Mock(return_value=({}, {}))
        service.launch = Mock(return_value={'job_id': 'fixture'})
        def boundary(project, index, asset_id, store, prompt):
            project['scenes'][index]['motion_boundary_parent_take_id'] = 'parent'
            return project
        with patch('studio.h3_terms.require'), patch('studio.motion.boundary_reference.snapshot', side_effect=boundary), \
             patch('studio.motion_workspace._parent', return_value='parent'), \
             patch('studio.take_dependencies.with_historical_parent', side_effect=lambda project, *_: project), \
             patch('studio.seed_options.secrets.randbelow', return_value=42):
            project = service.store.get(pid)
            service.render(pid, 1, {'revision': project['revision'], 'motion_boundary_asset_id': 'frame', 'retake': True})
        takes = service.launch.call_args.args[0]['scenes'][1]['takes']
        self.assertEqual(takes[0]['seed'], 42)
        self.assertEqual(takes[-1]['seed'], 43)


if __name__ == '__main__':
    unittest.main()
