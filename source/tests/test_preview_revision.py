import copy
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_agent_client_integration as integration
from studio import render_preview
from studio.storage import atomic_json, StudioError


class PreviewRevisionTests(unittest.TestCase):
    def setUp(self):
        self.fixture = integration.AgentIntegrationTests('test_owner_workflow_and_event_wait')
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.s = self.fixture.service
        project = self.fixture.server.agent_console.dispatch('create', None, {'recipe': 'text_video', 'scene_count': 1, 'scene_duration': 5})
        project = self.s.store.get(project['id'])
        scene = project['scenes'][0]
        scene.update(prompt='draft prompt', seed=100, status='rendering', job_id='oldjob')
        scene['takes'] = [{'id': 'earlier', 'seed': 50, 'status': 'completed', 'prompt': 'previous'}, {'id': 'viewed', 'seed': 100, 'status': 'running', 'prompt': 'draft prompt'}]
        project.update(status='rendering', active_job_id='oldjob')
        self.s.store.save(project, 'fixture')
        project = self.s.store.get(project['id'])
        self.pid = project['id']
        self.job = {'id': 'oldjob', 'project_id': self.pid, 'scene_index': 0, 'take_id': 'viewed', 'status': 'running', 'owned': True, 'kind': 'render', 'created_at': '2026-01-01T00:00:00+00:00', 'submitted': True, 'preview_token': 'a'*32, 'preview_revision': project['revision'], 'preview': {'state': 'ready'}, 'preview_project_status_before': 'review', 'preview_scene_status_before': 'draft', 'render_snapshot': copy.deepcopy(project)}
        self.s.jobs['oldjob'] = self.job
        self.s.cancel_events['oldjob'] = threading.Event()
        self.folder = self.fixture.root / 'runtime' / 'render-preview' / ('a'*32)
        self.folder.mkdir(parents=True)
        take_folder = self.s.store.project_dir(self.pid) / 'takes' / 'viewed'
        atomic_json(take_folder / 'request.json', {'scene': copy.deepcopy(scene)})

    def stop_old(self):
        self.job['submitted'] = False
        self.s.finish(self.job, 'cancelled', 'Cancelled')

    def wait_result(self):
        for _ in range(100):
            info = self.job['preview_retake']
            if info['state'] in ('started', 'failed'):
                return info
            time.sleep(.03)
        self.fail('retake did not finish starting')

    def test_seed_retake_waits_for_stop_preserves_snapshot_and_is_idempotent(self):
        self.s.render = Mock(return_value={'job_id': 'newjob'})
        result = render_preview.revise(self.s, 'oldjob', {'action': 'revise', 'mode': 'seed', 'seed': 456})
        self.assertEqual(result['status'], 'revising')
        self.assertEqual(render_preview.revise(self.s, 'oldjob', {'action': 'revise', 'mode': 'seed', 'seed': 456})['status'], 'revising')
        self.s.render.assert_not_called()
        self.stop_old()
        info = self.wait_result()
        self.assertEqual(info['render_job_id'], 'newjob', info)
        args, kwargs = self.s.render.call_args
        self.assertEqual(args[2]['seed'], 456)
        self.assertTrue(args[2]['preview'])
        self.assertEqual(args[2]['prompt'], 'draft prompt')
        self.assertIs(kwargs['preview_source'], self.job)

    def test_rejects_bad_inputs_before_cancel_and_external_writer(self):
        for payload in ({'mode': 'seed', 'seed': 100}, {'mode': 'seed', 'seed': 50}, {'mode': 'seed', 'seed': True}, {'mode': 'prompt', 'prompt': ''}, {'mode': 'prompt', 'prompt': 'invalid H3 prompt'}, {'mode': 'writer', 'feedback': ''}):
            with self.assertRaises(StudioError):
                render_preview.revise(self.s, 'oldjob', payload)
            self.assertEqual(self.job['preview']['state'], 'ready')
            self.assertFalse(self.s.cancel_events['oldjob'].is_set())
        self.s.agent_mode = True
        with self.assertRaises(StudioError) as err:
            render_preview.revise(self.s, 'oldjob', {'mode': 'writer', 'feedback': 'Move faster'})
        self.assertEqual(err.exception.details['code'], 'external_author_required')

    def test_writer_gets_viewed_take_and_fresh_seed_after_stop(self):
        self.s.rewrite = Mock(return_value={'job_id': 'writerjob'})
        with patch('studio.seed_options.secrets.randbelow', return_value=51):
            render_preview.revise(self.s, 'oldjob', {'mode': 'writer', 'feedback': 'Move faster'})
        self.s.rewrite.assert_not_called()
        self.stop_old()
        info = self.wait_result()
        self.assertEqual(info['writer_job_id'], 'writerjob', info)
        args, kwargs = self.s.rewrite.call_args
        self.assertEqual(args[2]['take_id'], 'viewed')
        self.assertTrue(args[2]['preview'])
        self.assertEqual(kwargs['preview_retake'], 'oldjob')
        stored = self.s.store.get(self.pid)['scenes'][0]
        self.assertEqual(stored['prompt'], 'draft prompt')
        self.assertNotIn(stored['seed'], (50, 100))

    def test_public_status_excludes_draft_but_failed_edit_recovers_it(self):
        render_preview.revise(self.s, 'oldjob', {'mode': 'writer', 'feedback': 'A long editable request'})
        from studio.job_status import view
        public = view(self.s, self.job)['preview_retake']
        self.assertNotIn('input', public)
        self.assertNotIn('source', public)
        render_preview.retake_failed(self.s, 'oldjob', 'Writer failed')
        self.assertEqual(render_preview.edit_context(self.s, 'oldjob')['draft']['feedback'], 'A long editable request')
        self.s.closing.set()
        for thread in threading.enumerate():
            if thread.name == 'studio-preview-retake':
                thread.join(3)

    def test_writer_receives_viewed_take_and_starts_only_new_preview(self):
        captured = {}
        def rewrite(project, index, feedback, cancelled):
            captured.update(project=copy.deepcopy(project), feedback=feedback)
            return {'prompt': 'corrected prompt'}
        self.s.planner.rewrite = rewrite
        self.s.writer_call = lambda job, message, fn: fn()
        self.s.render = Mock(return_value={'job_id': 'rendered'})
        render_preview.revise(self.s, 'oldjob', {'mode': 'writer', 'feedback': 'Move faster', 'seed': 456})
        self.stop_old()
        for _ in range(150):
            if self.job['preview_retake'].get('render_job_id') or self.job['preview_retake']['state'] == 'failed':
                break
            time.sleep(.04)
        self.assertEqual(self.job['preview_retake'].get('render_job_id'), 'rendered', self.job['preview_retake'])
        self.assertEqual(captured['project']['reviewed_take']['id'], 'viewed')
        self.assertEqual(captured['project']['reviewed_take']['prompt'], 'draft prompt')
        self.assertEqual(captured['project']['scenes'][0]['prompt'], 'draft prompt')
        self.assertEqual(captured['feedback'], 'Move faster')
        args, kwargs = self.s.render.call_args
        self.assertTrue(args[2]['preview'])
        self.assertEqual(args[2]['seed'], 456)
        self.assertIs(kwargs['preview_source'], self.job)

    def test_new_graph_keeps_old_profile_and_uses_new_prompt_and_seed(self):
        self.stop_old()
        self.job['render_snapshot']['scenes'][0]['generation']['extra_lora'] = 'kept-profile'
        project = self.s.store.get(self.pid)
        graph = {'9': {'class_type': 'StudioContinuation', 'inputs': {}}, '12': {'class_type': 'KSamplerSelect', 'inputs': {}},
                 '14': {'class_type': 'SamplerCustomAdvanced', 'inputs': {'sampler': ['12', 0], 'latent_image': ['9', 1]}}}
        self.s.graph_with_alternative = Mock(return_value=(graph, {'frames': 121, 'render_spec': {}}))
        self.s.launch = Mock(return_value={'job_id': 'newjob'})
        with patch('studio.h3_terms.require'), patch('studio.render_preview.generation_settings', return_value={}):
            self.s.render(self.pid, 0, {'revision': project['revision'], 'prompt': 'revised prompt', 'seed': 456, 'retake': True, 'preview': True}, preview_source=self.job)
        rendered_scene = self.s.graph_with_alternative.call_args.args[0]['scenes'][0]
        self.assertEqual(rendered_scene['prompt'], 'revised prompt')
        self.assertEqual(rendered_scene['seed'], 456)
        self.assertEqual(rendered_scene['generation']['extra_lora'], 'kept-profile')
        self.assertEqual(self.s.launch.call_args.args[4]['preview']['state'], 'preparing')

    def test_manual_h3_prompt_is_checked_before_cancel_and_used_in_preview(self):
        self.s.render = Mock(return_value={'job_id': 'newjob'})
        prompt = 'integrated_multimodal_description: [Shot 1] Clouds move.\n\noverall_soundscape: Wind.\n\nnon_diegetic_music: N/A'
        render_preview.revise(self.s, 'oldjob', {'mode': 'prompt', 'prompt': prompt, 'seed': 456})
        self.stop_old()
        self.assertEqual(self.wait_result()['render_job_id'], 'newjob')
        self.assertEqual(self.s.render.call_args.args[2]['prompt'], prompt)

    def test_three_previews_do_not_report_delivered_child_cancel_as_parent_failure(self):
        self.stop_old()
        self.job['preview_retake'] = {'state': 'started', 'render_job_id': 'second', 'job_id': 'second', 'error': None}
        project = self.s.store.get(self.pid)
        project['status'] = 'rendering'
        project['active_job_id'] = 'second'
        scene = project['scenes'][0]
        scene.update(status='rendering', job_id='second', seed=222)
        scene['takes'].append({'id': 'secondtake', 'seed': 222, 'status': 'running', 'prompt': 'second prompt'})
        self.s.store.save(project, 'render_started')
        project = self.s.store.get(self.pid)
        second = {'id': 'second', 'project_id': self.pid, 'scene_index': 0, 'take_id': 'secondtake', 'status': 'running', 'owned': True, 'kind': 'render',
                  'created_at': '2026-01-01T00:00:00+00:00', 'submitted': True, 'preview_token': 'b'*32, 'preview_revision': project['revision'],
                  'preview': {'state': 'ready', 'step': 2}, 'preview_was_ready': True, 'preview_retake_parent': 'oldjob',
                  'preview_project_status_before': 'review', 'preview_scene_status_before': 'draft', 'render_snapshot': copy.deepcopy(project)}
        self.s.jobs['second'] = second
        self.s.cancel_events['second'] = threading.Event()
        (self.fixture.root / 'runtime' / 'render-preview' / ('b'*32)).mkdir(parents=True)
        atomic_json(self.s.store.project_dir(self.pid) / 'takes' / 'secondtake' / 'request.json', {'scene': {'prompt': 'second prompt', 'seed': 222}})
        self.s.render = Mock(return_value={'job_id': 'third'})
        render_preview.revise(self.s, 'second', {'mode': 'seed', 'seed': 333})
        second['submitted'] = False
        self.s.finish(second, 'cancelled', 'Cancelled for revision')
        for _ in range(100):
            if second['preview_retake']['state'] in ('started', 'failed'):
                break
            time.sleep(.03)
        self.assertEqual(second['preview_retake']['render_job_id'], 'third', second['preview_retake'])
        self.assertEqual(self.job['preview_retake']['state'], 'started')
        self.assertIsNone(self.job['preview_retake']['error'])

    def test_only_intentional_cancellation_of_ready_child_is_not_parent_error(self):
        for case in ('ready_cancel', 'preparing_cancel', 'ready_failure'):
            with self.subTest(case=case):
                self.job['preview_retake'] = {'state': 'started', 'render_job_id': 'child', 'error': None}
                child = copy.deepcopy(self.job)
                child.update(id='child', preview_retake_parent='oldjob', preview_token='c'*32,
                             preview={'state': 'preparing' if case == 'preparing_cancel' else 'ready'},
                             preview_was_ready=case != 'preparing_cancel', preview_cancel_requested=case != 'ready_failure')
                child.pop('preview_retake', None)
                self.s.jobs['child'] = child
                project = self.s.store.get(self.pid)
                project['active_job_id'] = 'child'
                project['scenes'][0]['job_id'] = 'child'
                self.s.store.save(project, 'render_started')
                self.s.finish(child, 'failed' if case == 'ready_failure' else 'cancelled', 'Stopped')
                self.assertEqual(self.job['preview_retake']['state'], 'started' if case == 'ready_cancel' else 'failed')

    def run_writer(self, rewrite, **kwargs):
        self.s.writer_call = lambda job, message, fn: fn()
        self.s.planner.rewrite = rewrite
        self.s.release_idle_render_cache = Mock()
        data = {'mode': 'writer', 'feedback': 'Move faster', 'seed': 456, **kwargs}
        receipt = render_preview.revise(self.s, 'oldjob', data)
        if not kwargs.get('retry'):
            self.stop_old()
        self.wait_writer()
        return receipt

    def wait_writer(self):
        info = self.wait_result()
        writer = self.s.workers[info['writer_job_id']]
        writer.join(5)
        self.assertFalse(writer.is_alive())
        return info

    def test_writer_cannot_overwrite_new_seed_or_steps_or_render_old_snapshot(self):
        self.s.render = Mock()
        def rewrite(project, *args, **kwargs):
            self.s.store.update(self.pid, {'revision': project['revision'], 'scenes': [{'index': 0, 'seed': 777, 'steps': 12}]})
            return {'prompt': 'writer response'}
        self.run_writer(rewrite)
        info = self.job['preview_retake']
        self.assertEqual(info['state'], 'failed')
        self.assertFalse(info['retryable'])
        self.assertEqual(self.s.jobs[info['writer_job_id']]['writer_result']['prompt'], 'writer response')
        saved = self.s.store.get(self.pid)
        self.assertNotEqual(saved['status'], 'planning')
        scene = saved['scenes'][0]
        self.assertNotEqual(scene['status'], 'prompting')
        self.assertEqual((scene['seed'], scene['steps'], scene['prompt']), (777, 12, 'draft prompt'))
        self.s.render.assert_not_called()

    def test_global_encoder_change_during_rewrite_preserves_reply_separately(self):
        self.s.render = Mock()
        self.job['preview_settings'] = render_preview.generation_settings(self.s, self.job['render_snapshot']['scenes'][0])
        before = self.s.settings.get()
        values = copy.deepcopy(before)
        def rewrite(*args, **kwargs):
            values['text_encoder'] = 'another-encoder.safetensors'
            return {'prompt': 'changed'}
        with patch.object(self.s.settings, 'get', return_value=values):
            self.run_writer(rewrite)
        info = self.job['preview_retake']
        self.assertEqual(info['state'], 'failed')
        self.assertEqual(self.s.jobs[info['writer_job_id']]['writer_result']['prompt'], 'changed')
        self.s.render.assert_not_called()

    def test_writer_retry_idempotent_after_failure_no_second_cancel(self):
        self.s.render = Mock(return_value={'job_id': 'new'})
        self.run_writer(Mock(side_effect=StudioError('writer offline')))
        failure = self.job['preview_retake']
        failed = render_preview.revise(self.s, 'oldjob', failure['input'])
        self.assertEqual(failed['status'], 'failed')
        self.assertTrue(failed['retryable'])
        retry = dict(failure['input'], retry=True, attempt=1, feedback='Move much faster')
        self.s.planner.rewrite = Mock(return_value={'prompt': 'now faster'})
        with patch.object(render_preview, 'decide') as decision:
            first = render_preview.revise(self.s, 'oldjob', retry)
            self.assertEqual(first['attempt'], 2)
            self.assertEqual(render_preview.revise(self.s, 'oldjob', retry)['attempt'], 2)
            info = self.wait_writer()
            decision.assert_not_called()
        self.assertNotEqual(info['writer_job_id'], failure['writer_job_id'])
        self.assertEqual(self.s.planner.rewrite.call_args.args[2], 'Move much faster')
        self.assertEqual(info['render_job_id'], 'new')
        self.s.render.assert_called_once()
        self.assertEqual(self.s.render.call_args.args[2]['seed'], 456)
        with self.assertRaises(StudioError):
            render_preview.revise(self.s, 'oldjob', dict(retry, feedback='unrelated'))

    def test_retry_rejects_newer_edits_even_after_successful_internal_save(self):
        self.s.render = Mock()
        self.run_writer(Mock(side_effect=StudioError('writer offline')))
        p = self.s.store.get(self.pid)
        self.s.store.update(self.pid, {'revision': p['revision'], 'scenes': [{'index': 0, 'seed': 888}]})
        with self.assertRaises(StudioError) as err:
            render_preview.revise(self.s, 'oldjob', dict(self.job['preview_retake']['input'], retry=True, attempt=1))
        self.assertEqual(err.exception.details['code'], 'preview_stale')
        self.assertEqual(self.s.store.get(self.pid)['scenes'][0]['seed'], 888)
        self.s.render.assert_not_called()

    def test_no_phantom_render_after_writer_graph_error(self):
        self.s.graph_with_alternative = Mock(side_effect=OSError('fixture I/O failure'))
        with patch('studio.h3_terms.require'):
            self.run_writer(Mock(return_value={'prompt': 'new prompt'}))
        info = self.job['preview_retake']
        self.assertEqual(info['state'], 'failed')
        self.assertTrue(info['retryable'])
        self.assertIsNone(info['render_job_id'])
        self.assertEqual(self.s.store.get(self.pid)['scenes'][0]['prompt'], 'new prompt')
        self.assertEqual(render_preview.revise(self.s, 'oldjob', info['input'])['status'], 'failed')

    def test_sampler_cancel_before_or_after_history_and_real_failure(self):
        from studio.progress import reduce_event
        for before in (True, False):
            for expected in (True, False):
                with self.subTest(history_known=before, is_cancel=expected):
                    job = copy.deepcopy(self.job)
                    job.update(prompt_id='prompt', preview_cancel_requested=True, preview={'state': 'cancelled'})
                    self.s.cancel_events['oldjob'].set()
                    event = {'prompt_id': 'prompt', 'exception_message': 'Preview cancelled' if expected else 'CUDA out of memory',
                             'exception_type': 'RuntimeError', 'node_id': '14', 'node_type': 'SamplerCustomAdvanced'}
                    def call(path):
                        if path == '/history/prompt':
                            return {'prompt': {'status': {'status_str': 'error', 'messages': [['execution_error', event]]}}} if before else {}
                        self.assertEqual(path, '/queue')
                        reduce_event(job, {'type': 'execution_error', 'data': event}, {})
                        return {'queue_running': [], 'queue_pending': []}
                    self.s.engine.call = call
                    with patch.object(self.s.closing, 'wait', side_effect=[False, True]):
                        self.s._monitor_render(job)
                    self.assertEqual(job['status'], 'cancelled' if expected else 'failed')
                    self.assertFalse(job['submitted'])
                    if not expected:
                        self.assertIn('out of memory', job['error_details'])

if __name__ == '__main__':
    unittest.main()
