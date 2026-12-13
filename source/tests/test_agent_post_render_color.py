"""Post-render color routing; analysis itself is covered separately."""
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.post_render_color import correct_take
from studio.job_features import features
from studio.storage import atomic_json
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_agent_client_integration as integration


class PostRenderColorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for tid, name in [('new', 'video.mp4'), ('parent', 'video.mp4')]:
            path = self.root / 'takes' / tid / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'untouched fixture')
        self.project = {'scenes': [{'takes': [{'id': 'parent'}]}, {'takes': [{'id': 'new'}]}]}
        self.service = SimpleNamespace(store=SimpleNamespace(project_dir=lambda _: self.root, get=lambda _: self.project))
        self.job = {'project_id': 'project', 'take_id': 'new'}
        self.correct = Mock(return_value={'status': 'unchanged'})

    def call(self, config):
        module = SimpleNamespace(correct_video=self.correct)
        with patch.dict(sys.modules, {'studio.auto_color': module}):
            return correct_take(self.service, self.job, {'config': config})

    def test_independent_and_continuation_use_expected_reference(self):
        self.call({'render_spec': {'generation_mode': 'standard'}})
        self.assertIsNone(self.correct.call_args.kwargs['reference'])
        self.call({'previous_take_id': 'parent', 'render_spec': {'generation_mode': 'standard'}})
        self.assertEqual(self.correct.call_args.kwargs['reference'], self.root / 'takes/parent/video.mp4')
        self.assertEqual(self.correct.call_args.args[0], self.root / 'takes/new/video.mp4')

    def test_editor_owns_its_local_correction(self):
        self.assertIsNone(self.call({'render_spec': {'generation_mode': 'edit'}}))
        self.assertIsNone(self.call({'clip_replacement': {'source': 'fixture'}}))
        self.correct.assert_not_called()

    def test_direct_full_frame_edit_is_corrected_but_protected_region_is_not(self):
        module = SimpleNamespace(correct_video=self.correct)
        with patch.dict(sys.modules, {'studio.auto_color': module}):
            config = {'render_spec': {'generation_mode': 'edit'}}
            correct_take(self.service, self.job, {'config': config}, direct_edit=True)
            config['render_spec']['edit_region'] = {'x': 0.1}
            self.assertIsNone(correct_take(self.service, self.job, {'config': config}, direct_edit=True))
        self.assertEqual(self.correct.call_count, 1)

    def test_face_refined_and_bookend_use_common_correction(self):
        self.call({'face_refine': True, 'render_spec': {'generation_mode': 'standard'}})
        self.assertEqual(self.correct.call_count, 1)
        self.call({'previous_take_id': 'parent', 'render_spec': {'generation_mode': 'intro'}})
        self.assertIsNone(self.correct.call_args.kwargs['reference'])
        self.call({'previous_take_id': 'parent', 'render_spec': {'generation_mode': 'outro'}})
        self.assertIsNone(self.correct.call_args.kwargs['reference'])
        self.assertEqual(self.correct.call_count, 3)

    def test_feature_status_comes_from_job_or_take_receipt(self):
        running = {'kind': 'render', 'status': 'running', 'phase': 'color_correction'}
        self.assertEqual(next(row for row in features(running) if row['key'] == 'color')['state'], 'active')
        completed = {'kind': 'render', 'status': 'completed'}
        for status, expected in [('corrected', 'done'), ('matched', 'done'), ('failed', 'skipped'), ('skipped', 'skipped')]:
            take = {'color_correction': {'status': status}}
            row = next(row for row in features(completed, take) if row['key'] == 'color')
            self.assertEqual(row['state'], expected)

    def test_complete_take_records_color_receipt_and_preserves_face_input(self):
        fixture = integration.AgentIntegrationTests('test_owner_workflow_and_event_wait')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        service = fixture.service
        project = fixture.server.agent_console.dispatch('create', None, {'recipe': 'text_video', 'scene_count': 1, 'scene_duration': 5})
        pid = project['id']
        project['scenes'][0]['takes'].append({'id': 'fixturetake', 'status': 'running', 'attention': 'none',
                                               'config': {'render_spec': {'generation_mode': 'standard'}}})
        service.store.save(project, 'fixture_take')
        folder = service.store.project_dir(pid) / 'takes/fixturetake'
        folder.mkdir(parents=True)
        (folder / 'video.mp4').write_bytes(b'face output')
        (folder / 'context.safetensors').write_bytes(b'context')
        atomic_json(folder / 'complete.json', {'frames': 120, 'decode': {'photometric_correction': 'none'}})
        atomic_json(folder / 'request.json', {'config': {'face_refine': True, 'render_spec': {'generation_mode': 'standard'}}})
        job = {'id': 'fixturejob', 'project_id': pid, 'take_id': 'fixturetake', 'scene_index': 0, 'kind': 'render', 'status': 'running'}
        service.jobs[job['id']] = job
        service.cancel_events[job['id']] = threading.Event()
        service.persist_job = Mock()
        service.finish = Mock()
        def atomic_color(path, **kwargs):
            target = path.with_suffix('.partial')
            target.write_bytes(b'corrected output')
            target.replace(path)
            return {'status': 'corrected'}
        with patch('studio.scene_memory.verify_manifest'), patch('studio.face_refine.run', return_value={'status': 'completed'}), \
             patch('studio.auto_color.correct_video', side_effect=atomic_color), patch('studio.output_jobs.publish', return_value={}), \
             patch('studio.service.os.link', side_effect=OSError('hard links unsupported')):
            service.complete_take(job)
        self.assertEqual((folder / 'video-before-color.mp4').read_bytes(), b'face output')
        self.assertIn('"photometric_correction": "none"', (folder / 'complete.json').read_text(encoding='utf-8'))
        take = service.store.get(pid)['scenes'][0]['takes'][0]
        self.assertEqual(take['color_correction']['status'], 'corrected')
        self.assertEqual(take['decode'], {'photometric_correction': 'none'})

    def test_extender_accepts_legacy_extra_color_receipt_but_rejects_other_decode_changes(self):
        from studio.render_spec import preflight_source_artifacts
        from studio.storage import StudioError
        folder = self.root / 'takes' / 'parent'
        (folder / 'context.safetensors').write_bytes(b'context')
        (folder / 'audio.wav').write_bytes(b'audio')
        header = {'delivered_frames': 120, 'width': 64, 'height': 64, 'trim_frames': 0, 'sampled_frames': 120}
        config = {'frames': 120, 'width': 64, 'height': 64, 'render_spec': {'generation_profile_sha256': 'same'}}
        source = {'id': 'parent', 'config': config, 'decode': {'photometric_correction': 'none', 'post_render_color_correction': 'corrected'}}
        complete = {'frames': 120, 'width': 64, 'height': 64, 'fps': 24, 'trim_frames': 0, 'decode': {'photometric_correction': 'none'}}
        request = {'config': config}
        workflow = {'node': {'class_type': 'fixture'}}
        def read(path):
            return ({'complete.json': complete, 'request.json': request, 'workflow.json': workflow}[path.name], 'sha')
        spec = {'continuation_method': 'extender', 'width': 64, 'height': 64, 'timing': {'context_frames': 1}, 'generation_profile_sha256': 'same'}
        store = SimpleNamespace(project_dir=lambda _: self.root)
        project = {'id': 'project'}
        with patch('studio.render_spec.validate_source_take', return_value=source), patch('studio.render_spec.inspect_checkpoint', return_value=header), patch('studio.render_spec._read_small_json', side_effect=read):
            self.assertEqual(preflight_source_artifacts(store, project, 1, spec)['take_id'], 'parent')
            self.assertIn('post_render_color_correction', source['decode'])
            source['decode']['photometric_correction'] = 'different'
            with self.assertRaises(StudioError):
                preflight_source_artifacts(store, project, 1, spec)
            source['decode']['photometric_correction'] = 'none'
            source['decode']['other'] = 'unexpected'
            with self.assertRaises(StudioError):
                preflight_source_artifacts(store, project, 1, spec)
            del source['decode']['other']
            complete['decode']['post_render_color_correction'] = 'different'
            with self.assertRaises(StudioError):
                preflight_source_artifacts(store, project, 1, spec)

    def test_direct_masked_edit_preserves_audio_before_color(self):
        fixture = integration.AgentIntegrationTests('test_owner_workflow_and_event_wait')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        service = fixture.service
        project = fixture.server.agent_console.dispatch('create', None, {'recipe': 'text_video', 'scene_count': 1, 'scene_duration': 5})
        pid = project['id']
        spec = {'generation_mode': 'edit', 'edit_source': {'duration': 5}, 'edit_region': {'x': 0.1}}
        project['scenes'][0]['takes'].append({'id': 'fixturetake', 'status': 'running', 'attention': 'none',
                                               'config': {'render_spec': spec}})
        service.store.save(project, 'fixture_take')
        folder = service.store.project_dir(pid) / 'takes/fixturetake'
        folder.mkdir(parents=True)
        (folder / 'video.mp4').write_bytes(b'generated')
        (folder / 'context.safetensors').write_bytes(b'context')
        atomic_json(folder / 'complete.json', {'frames': 120})
        atomic_json(folder / 'request.json', {'config': {'render_spec': spec}})
        job = {'id': 'fixturejob', 'project_id': pid, 'take_id': 'fixturetake', 'scene_index': 0, 'kind': 'render', 'status': 'running'}
        service.jobs[job['id']] = job
        service.cancel_events[job['id']] = threading.Event()
        service.persist_job = Mock()
        service.finish = Mock()
        service.release_idle_render_cache = Mock()
        events = []
        def audio(*args, **kwargs):
            events.append('audio')
            return {'policy': 'original_audio_stream_copy'}
        def color(*args, **kwargs):
            events.append('masked_color')
            return {'status': 'matched', 'scope': 'edit_region'}
        with patch('studio.scene_memory.verify_manifest'), patch('studio.take_edit.preserve_audio', side_effect=audio), \
             patch('studio.masked_color.correct_masked_take', side_effect=color), patch('studio.output_jobs.publish', return_value={}):
            service.complete_take(job)
        self.assertEqual(events, ['audio', 'masked_color'])
        take = service.store.get(pid)['scenes'][0]['takes'][0]
        self.assertEqual(take['color_correction']['scope'], 'edit_region')

    def test_bookend_reentry_reuses_composite(self):
        fixture = integration.AgentIntegrationTests('test_owner_workflow_and_event_wait')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        service = fixture.service
        project = fixture.server.agent_console.dispatch('create', None, {'recipe': 'text_video', 'scene_count': 1, 'scene_duration': 5})
        pid = project['id']
        spec = {'generation_mode': 'intro'}
        project['scenes'][0]['takes'].append({'id': 'fixturetake', 'status': 'running', 'attention': 'none',
                    'config': {'generation_mode': 'intro', 'render_spec': spec}})
        service.store.save(project, 'fixture_take')
        folder = service.store.project_dir(pid) / 'takes/fixturetake'
        folder.mkdir(parents=True)
        (folder / 'video.mp4').write_bytes(b'generated')
        (folder / 'context.safetensors').write_bytes(b'context')
        atomic_json(folder / 'complete.json', {'frames': 120})
        atomic_json(folder / 'request.json', {'config': {'render_spec': spec}})
        job = {'id': 'fixturejob', 'project_id': pid, 'take_id': 'fixturetake', 'scene_index': 0, 'kind': 'render', 'status': 'running'}
        service.jobs[job['id']] = job
        service.cancel_events[job['id']] = threading.Event()
        service.persist_job = Mock()
        service.finish = Mock()
        service.release_idle_render_cache = Mock()
        def compose(*args, **kwargs):
            (folder / 'composite.mp4').write_bytes(b'composite')
            atomic_json(folder / 'composite.json', {'full_decode': True})
        with patch('studio.scene_memory.verify_manifest'), \
             patch('studio.auto_color.correct_video', side_effect=[{'status': 'corrected'}, {'status': 'matched', 'reason': 'already_corrected'}]) as color, \
             patch('studio.source_media.compose_source', side_effect=compose) as assembly, \
             patch('studio.output_jobs.publish', return_value={}):
            service.complete_take(job)
            service.complete_take(job)
        self.assertEqual(color.call_count, 2)
        self.assertEqual(assembly.call_count, 1)


if __name__ == '__main__':
    unittest.main()
