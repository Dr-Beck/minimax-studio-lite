import unittest
import copy
import threading
import tempfile
import json
import runpy
import sys
import types
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from studio.motion_workspace import _boundary, _boundary_motion_path, _checked, _preview_binding, _target, action, apply
from studio.storage import StudioError


class Store:
    def __init__(self):
        self.lock = threading.RLock()
        self.project = {'revision': 7, 'scenes': [
            {'id': 'first', 'accepted_take_id': 'parent', 'takes': []},
            {'id': 'second', 'takes': [{'id': 'variant', 'config': {'previous_take_id': 'parent'}}]},
        ]}

    def get(self, pid):
        return self.project


class MotionTargetTests(unittest.TestCase):
    def test_identity_parent_and_preview_binding(self):
        store = Store()
        data = {'revision': 7, 'scene_index': 1, 'scene_id': 'second',
                'take_id': 'variant', 'parent_take_id': 'parent'}
        project, scene = _checked(store, 'project', data)
        self.assertEqual(scene['id'], 'second')
        self.assertEqual(_preview_binding(project, 1, data), _target(project, 1, 'variant'))
        store.project['scenes'][0]['accepted_take_id'] = 'new-parent'
        # A selected take retains its recorded parent even when the current
        # film has subsequently selected another branch.
        _checked(store, 'project', data)
        with self.assertRaises(StudioError):
            _checked(store, 'project', {**data, 'parent_take_id': 'new-parent'})

    def test_historical_chain_is_one_render_copy(self):
        from studio.take_dependencies import with_historical_parent
        project = {'scenes': [
            {'accepted_take_id': 'new0', 'takes': [{'id': 'old0', 'status': 'completed', 'stale': True, 'config': {}}]},
            {'accepted_take_id': 'new1', 'takes': [{'id': 'old1', 'status': 'completed', 'stale': True,
                'config': {'previous_take_id': 'old0', 'continuity': 'extender'}}]},
            {'continuity': 'none', 'context_frames': 39, 'takes': [{'id': 'variant',
                'config': {'previous_take_id': 'old1', 'continuity': 'extender', 'context_frames': 22}}]},
        ]}
        snapshot = with_historical_parent(project, 2, 'variant')
        self.assertEqual([s.get('accepted_take_id') for s in snapshot['scenes'][:2]], ['old0', 'old1'])
        self.assertFalse(snapshot['scenes'][1]['takes'][0]['stale'])
        self.assertEqual(snapshot['scenes'][2]['continuity'], 'extender')
        self.assertEqual(snapshot['scenes'][2]['context_frames'], 22)
        self.assertEqual(project['scenes'][1]['accepted_take_id'], 'new1')
        self.assertTrue(project['scenes'][1]['takes'][0]['stale'])
        project['scenes'][1]['takes'].clear()
        with self.assertRaises(StudioError):
            with_historical_parent(project, 2, 'variant')

    def test_frame_fallback_retains_parent_dependency(self):
        from studio.take_dependencies import dependencies, invalidate_dependents
        store = Store()
        variant = store.project['scenes'][1]['takes'][0]
        variant['config'] = {'previous_take_id': None, 'continuity': 'none', 'boundary_parent_take_id': 'parent'}
        self.assertEqual(_target(store.project, 1, 'variant')['parent_take_id'], 'parent')
        self.assertEqual(dependencies(variant), {'parent'})
        store.project['scenes'][1]['accepted_take_id'] = 'variant'
        invalidate_dependents(store.project, 0, 'parent')
        self.assertTrue(variant['stale'])
        self.assertIsNone(store.project['scenes'][1]['accepted_take_id'])

    def test_frame_fallback_relabels_existing_materials_without_mutation(self):
        from studio.motion.boundary_reference import snapshot
        from studio.storage import Store, atomic_json
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder)); project = store.create({'scene_count': 2, 'scene_duration': 15})
            target = project['scenes'][1]
            project['references'] = [
                {'id': 'photo', 'kind': 'image', 'name': 'portrait', 'filename': 'photo.png', 'width': 1024, 'height': 576},
                {'id': 'motion', 'kind': 'video', 'name': 'motion', 'filename': 'motion.mp4', 'duration': 15,
                 'width': 1024, 'height': 576, 'has_audio': False, 'motion_scene_id': target['id']}]
            anchor = {'id': 'frame', 'filename': 'frame.png', 'name': 'frame', 'kind': 'image',
                      'width': 1024, 'height': 576, 'boundary_parent_take_id': 'parent'}
            atomic_json(store.project_dir(project['id']) / 'assets/frame.json', anchor)
            prompt = ('subject_definitions:\n<Subject 1> matches <Picture 1>; <Video 1> guides motion.\n\n'
                      'summary:\nA person moves.\n\nretention_analysis:\nKeep appearance.\n\n'
                      'detailed_description:\n[Shot 1] The person moves.\n\n'
                      'overall_soundscape:\nNatural.\n\nnon_diegetic_music:\nN/A')
            original = copy.deepcopy(project)
            result = snapshot(project, 1, 'frame', store, prompt)
            self.assertEqual(project, original)
            self.assertIn('<Picture 1> is the first frame', result['scenes'][1]['prompt'])
            self.assertIn('matches <Picture 2>', result['scenes'][1]['prompt'])
            self.assertIn('<Video 1> guides motion', result['scenes'][1]['prompt'])

    def test_service_renders_historical_parent_without_changing_selection(self):
        from studio.service import Service
        from studio.storage import read_json
        with tempfile.TemporaryDirectory() as folder:
            service = Service(Path(folder))
            project = service.store.create({'scene_count': 2, 'scene_duration': 3})
            parent, scene = project['scenes']
            base_config = {'frames': 72, 'context_frames': 0, 'width': 1024, 'height': 576,
                           'generation_mode': 'standard', 'previous_take_id': None}
            parent.update(accepted_take_id='newparent', takes=[
                {'id': 'oldparent', 'status': 'completed', 'stale': True, 'config': base_config},
                {'id': 'newparent', 'status': 'completed', 'config': base_config}])
            scene['takes'] = [{'id': 'oldvariant', 'status': 'completed', 'config': {
                'previous_take_id': 'oldparent', 'continuity': 'extender', 'context_frames': 22}}]
            scene['prompt'] = ('integrated_multimodal_description: [Shot 1] A person moves.\n\n'
                               'overall_soundscape: Natural.\n\nnon_diegetic_music: N/A')
            project = service.store.save(project, 'test_historical')
            with patch('studio.h3_terms.require'), patch.object(service, 'launch', return_value={'job_id': 'mock-job'}) as launch:
                service.render(project['id'], 1, {'revision': project['revision'], 'motion_target_take_id': 'oldvariant'})
            snapshot = launch.call_args.args[4]['render_snapshot']
            self.assertEqual(snapshot['scenes'][0]['accepted_take_id'], 'oldparent')
            latest = service.store.get(project['id'])
            self.assertEqual(latest['scenes'][0]['accepted_take_id'], 'newparent')
            take = launch.call_args.args[0]['scenes'][1]['takes'][-1]
            self.assertEqual(take['config']['previous_take_id'], 'oldparent')
            request = read_json(service.store.project_dir(project['id']) / 'takes' / take['id'] / 'request.json')
            self.assertEqual(request['config']['previous_take_id'], 'oldparent')
            service.closing.set(); service.settings.codex.close()

    def test_prepare_inputs_match_duration_override_and_historical_parent(self):
        from studio.agent_console import AgentConsole
        from studio.service import Service
        with tempfile.TemporaryDirectory() as folder:
            service = Service(Path(folder)); store = service.store
            project = store.create({'scene_count': 2, 'scene_duration': 15})
            parent, scene = project['scenes']
            base_config = {'frames': 362, 'context_frames': 0, 'width': 1024, 'height': 576,
                           'generation_mode': 'standard', 'previous_take_id': None}
            parent.update(accepted_take_id='newparent', takes=[
                {'id': 'oldparent', 'status': 'completed', 'stale': True, 'config': base_config},
                {'id': 'newparent', 'status': 'completed', 'config': base_config}])
            scene['takes'] = [{'id': 'oldvariant', 'status': 'completed', 'config': {
                'previous_take_id': 'oldparent', 'continuity': 'extender', 'context_frames': 22}}]
            scene['prompt'] = ('subject_definitions: <Subject 1> is a person. <Video 1> is motion.\n\n'
                'summary: A person moves.\n\nretention_analysis: Follow <Video 1>.\n\n'
                'detailed_description: [Shot 1] The person moves.\n\n'
                'overall_soundscape: Natural.\n\nnon_diegetic_music: N/A')
            project['references'] = [{'id': 'motion', 'kind': 'video', 'name': 'motion', 'filename': 'motion.mp4',
                'duration': 15, 'has_audio': False, 'width': 1024, 'height': 576, 'motion_scene_id': scene['id']}]
            project = store.save(project, 'qa_prepare_override')
            prepared = AgentConsole(service).prepare(project['id'], {'revision': project['revision'], 'scene_index': 1,
                'scene_duration_override': 14, 'motion_target_take_id': 'oldvariant'})
            self.assertEqual(prepared['inputs']['timing'], prepared['effective_config']['render_spec']['timing'])
            self.assertEqual(prepared['inputs']['timing']['requested_seconds'], 14)
            self.assertEqual(prepared['effective_config']['previous_take_id'], 'oldparent')
            self.assertEqual(prepared['inputs']['labels'][0]['asset_id'], 'motion')
            self.assertEqual(prepared['inputs']['h3_mode'], 'ref2va')
            from studio.h3_prompt import REFERENCE_FIELDS
            self.assertEqual(prepared['inputs']['prompt_fields'], REFERENCE_FIELDS)
            self.assertEqual(prepared['inputs']['labels'], prepared['effective_config']['render_spec']['input_contract']['labels'])
            self.assertEqual(store.get(project['id'])['scenes'][1]['duration'], 15)
            self.assertEqual(store.get(project['id'])['scenes'][0]['accepted_take_id'], 'newparent')
            service.closing.set(); service.settings.codex.close()

    def test_bad_scene_and_legacy_request(self):
        store = Store()
        with self.assertRaises(StudioError):
            _checked(store, 'project', {'revision': 7, 'scene_index': 0, 'scene_id': 'second'})
        project, _ = _checked(store, 'project', {'revision': 7, 'scene_index': 0})
        self.assertIsNone(_preview_binding(project, 0, {}))
        self.assertIsNone(_target(project, 0)['parent_take_id'])

    def test_apply_rejects_replaced_preview_and_target(self):
        store = Store()
        data = {'revision': 7, 'scene_index': 1, 'scene_id': 'second',
                'take_id': 'variant', 'parent_take_id': 'parent', 'preview_token': 'old'}
        scene = store.project['scenes'][1]
        scene['motion'] = {'render': {'token': 'new', 'target': _target(store.project, 1, 'variant')}}
        with self.assertRaises(StudioError) as error:
            apply(SimpleNamespace(store=store), 'project', data)
        self.assertEqual(error.exception.details['code'], 'motion_preview_changed')
        scene['motion']['render']['target']['take_id'] = 'another'
        with self.assertRaises(StudioError) as error:
            apply(SimpleNamespace(store=store), 'project', {**data, 'preview_token': 'new'})
        self.assertEqual(error.exception.details['code'], 'motion_target_changed')

    def test_boundary_uses_parent_snapshot_not_current_motion(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store = Store()
            store.project['id'] = 'project'
            store.project['scenes'][0]['takes'] = [{'id': 'parent', 'status': 'completed'}]
            store.project_dir = lambda pid: root
            take = root / 'takes/parent'
            take.mkdir(parents=True)
            (take / 'video.mp4').write_bytes(b'video')
            (take / 'composite.mp4').write_bytes(b'not-selected')
            (root / 'camera.json').write_text(json.dumps({'frames': [{'main': {'eye': [1, 2, 3], 'target': [0, 0, 0]}}]}))
            (root / 'pose.json').write_text(json.dumps({'names': ['Hips'], 'joints': [[[1, 2, 3]]]}))
            (take / 'request.json').write_text(json.dumps({'scene': {'motion': {'render': {
                'status': 'completed', 'camera_samples': 'camera.json', 'pose_samples': 'pose.json'}}}}))
            result = _boundary(SimpleNamespace(store=store), store.project, 1)
            self.assertEqual(result['video_url'], '/media/project/takes/parent/video.mp4')
            self.assertEqual(result['camera_point']['eye'], [1, 2, 3])
            self.assertEqual(result['pose']['joints'], [[1, 2, 3]])
            self.assertEqual(result['guide_source'], 'parent_motion_preview_not_verified_against_video')
            self.assertIsNone(_boundary(SimpleNamespace(store=store), store.project, 0)['video_url'])
            data = {'revision': 7, 'scene_index': 1, 'scene_id': 'second', 'parent_take_id': 'parent'}
            with patch('studio.motion_workspace.change', return_value={'ok': True}) as change:
                self.assertEqual(action(SimpleNamespace(store=store), 'project', data, 'use_parent_camera'), {'ok': True})
                self.assertEqual(change.call_args.args[2]['patch']['camera_points'][0]['eye'], [1, 2, 3])

    def test_saved_motion_requires_parent_take_and_no_pose_edits(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            store = Store(); store.project['id'] = 'project'; store.project_dir = lambda pid: root
            store.project['scenes'][0]['takes'] = [{'id': 'parent', 'status': 'completed'}]
            take = root / 'takes/parent'; take.mkdir(parents=True)
            (root / 'motion.npz').write_bytes(b'npz')
            motion = {'motion_path': 'motion.npz', 'scene': {'pose_edits': []}}
            (take / 'request.json').write_text(json.dumps({'scene': {'motion': motion}}))
            self.assertEqual(_boundary_motion_path(SimpleNamespace(store=store), store.project, 1), root / 'motion.npz')
            motion['scene']['pose_edits'] = [{'joint': 'Hips'}]
            (take / 'request.json').write_text(json.dumps({'scene': {'motion': motion}}))
            self.assertIsNone(_boundary_motion_path(SimpleNamespace(store=store), store.project, 1))

    def test_stitch_worker_preserves_sources_and_calls_blend(self):
        import numpy as np
        import studio.motion_workspace as workspace
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); previous = root / 'previous.npz'; incoming = root / 'incoming.npz'; output = root / 'output.npz'
            keys = ('root_positions', 'smooth_root_pos', 'local_rot_mats', 'global_rot_mats',
                    'posed_joints', 'global_root_heading', 'foot_contacts')
            sample = {key: np.array([0.0]) for key in keys}
            sample.update(fps=np.array(30), joint_names=np.array(['Hips']))
            np.savez(previous, **sample); np.savez(incoming, **sample)
            class Skeleton:
                root_idx = 0
                bone_order_names = ['Hips']
            skeleton_module = types.ModuleType('kimodo.skeleton'); skeleton_module.SOMASkeleton77 = Skeleton
            story = types.ModuleType('story_worker')
            story.align_horizontal = lambda old, new, root_idx: new['root_positions'].__setitem__(0, 2)
            story.stitch_start = lambda old, new, sk: new['root_positions'].__setitem__(0, 3)
            worker = Path(workspace.__file__).parent / 'motion/boundary_stitch_worker.py'
            with patch.dict(sys.modules, {'kimodo': types.ModuleType('kimodo'), 'kimodo.skeleton': skeleton_module, 'story_worker': story}), patch.object(sys, 'argv', [str(worker), str(previous), str(incoming), str(output)]):
                runpy.run_path(str(worker), run_name='__main__')
            with np.load(output) as result, np.load(incoming) as original:
                self.assertEqual(result['root_positions'][0], 3)
                self.assertEqual(original['root_positions'][0], 0)

    def test_graph_keeps_parent_context_and_motion_reference(self):
        from studio.engine import Engine
        from studio.settings import Settings
        from studio.storage import Store
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder))
            project = store.create({'scene_count': 2, 'scene_duration': 3})
            parent, scene = project['scenes']
            parent.update(accepted_take_id='parent', takes=[{'id': 'parent', 'status': 'completed',
                'config': {'frames': 72, 'context_frames': 0, 'width': 1024, 'height': 576,
                           'generation_mode': 'standard', 'previous_take_id': None}}])
            project['references'] = [{'id': 'motion', 'kind': 'video', 'name': 'motion', 'filename': 'motion.mp4',
                'duration': 3, 'has_audio': False, 'width': 1024, 'height': 576, 'motion_scene_id': scene['id']}]
            scene['prompt'] = ('subject_definitions: <Subject 1> is a person. <Video 1> is motion.\n\n'
                'summary: A person moves.\n\nretention_analysis: Follow <Video 1>.\n\n'
                'detailed_description: [Shot 1] The person moves.\n\n'
                'overall_soundscape: Natural.\n\nnon_diegetic_music: N/A')
            graph, config = Engine(store, Settings(store)).graph(project, 1, 'new')
            self.assertEqual(config['previous_take_id'], 'parent')
            self.assertEqual(graph['9']['class_type'], 'StudioNativeContinuation')
            self.assertEqual(graph['9']['inputs']['previous_take_id'], 'parent')
            self.assertEqual(graph['50']['inputs']['asset_id'], 'motion')
            scene['continuity'] = 'none'
            graph, config = Engine(store, Settings(store)).graph(project, 1, 'new')
            self.assertIsNone(config['previous_take_id'])
            self.assertEqual(graph['9']['inputs']['mode'], 'none')
            self.assertEqual(graph['50']['inputs']['asset_id'], 'motion')

    def test_agent_contract_for_target_preview_and_camera(self):
        from studio.agent_console import AgentConsole
        from studio.service import Service
        with tempfile.TemporaryDirectory() as folder:
            service = Service(Path(folder)); console = AgentConsole(service)
            target = {'scene_index': 1, 'scene_id': 'scene', 'take_id': 'take',
                      'parent_take_id': 'parent', 'revision': 3, 'preview_token': 'token'}
            with patch.object(console, 'enabled'), patch('studio.motion_workspace.action', return_value={'ok': True}) as mocked:
                result = console.call('studio_do', {'action': 'motion_video', 'request_id': 'test-video',
                    'project_id': 'project', 'payload': target})
                self.assertTrue(result['ok'])
                self.assertEqual(mocked.call_args.args[2], target)
                console.call('studio_do', {'action': 'motion_use_parent_camera', 'request_id': 'test-camera',
                    'project_id': 'project', 'payload': {k: v for k, v in target.items() if k != 'preview_token'}})
                self.assertEqual(mocked.call_args.args[3], 'use_parent_camera')
            with patch('studio.motion_workspace.view', return_value={'target': target}) as mocked:
                self.assertEqual(console._read('motion', 'project', 1, take_id='take')['target'], target)
                self.assertEqual(mocked.call_args.args, (service, 'project', 1, 'take'))
            self.assertIn('preview_token', console.catalog('action', 'motion_apply')['payload_fields'])
            self.assertIn('boundary.video_url', console.catalog('motion')['target'])
            service.closing.set(); service.settings.codex.close()


class MotionReferenceRolesTests(unittest.TestCase):
    def test_last_frame_route_assigns_the_camera_to_the_frame_only(self):
        from studio.motion.video_take import _prompt
        labels = [{'label': 'Video 1', 'asset_id': 'motion'}]
        native = _prompt('A performer rises.', 'Stand up.', labels, 'motion')
        anchored = _prompt('A performer rises.', 'Stand up.', labels, 'motion', boundary_frame=True)
        self.assertIn('camera path', native)
        self.assertIn('<Video 1> provides body movement, timing, and physical contacts.', anchored)
        self.assertIn('from the supplied first frame', anchored)
        self.assertNotIn('camera path', anchored)


if __name__ == '__main__':
    unittest.main()
