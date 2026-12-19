import json
import sys
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from studio import render_preview
from studio.storage import StudioError, atomic_json, read_json
import test_agent_client_integration as integration


class PreviewServiceTests(unittest.TestCase):
    def setUp(self):
        self.fixture = integration.AgentIntegrationTests('test_owner_workflow_and_event_wait')
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.service = self.fixture.service
        self.graph = {'9': {'class_type': 'StudioContinuation', 'inputs': {}},
                      '12': {'class_type': 'KSamplerSelect', 'inputs': {}},
                      '14': {'class_type': 'SamplerCustomAdvanced', 'inputs': {'sampler': ['12', 0], 'latent_image': ['9', 1]}}}

    def create_job(self):
        project = self.fixture.server.agent_console.dispatch('create', None, {'recipe': 'text_video', 'scene_count': 1, 'scene_duration': 5})
        token = render_preview.prepare(self.service, self.graph, {'frames': 121})
        job = {'id': 'previewjob', 'project_id': project['id'], 'preview_revision': project['revision'], 'kind': 'render', 'status': 'running', 'owned': True,
               'created_at': '2026-01-01T00:00:00+00:00', 'preview_token': token,
               'preview': {'state': 'preparing', 'url': None, 'step': None, 'steps': None, 'method': None}}
        self.service.jobs[job['id']] = job
        self.service.cancel_events[job['id']] = threading.Event()
        return job, self.fixture.root / 'runtime' / 'render-preview' / token

    def test_graph_exact_links_and_isolated_approval_http(self):
        job, folder = self.create_job()
        wrapper = self.graph[self.graph['14']['inputs']['sampler'][0]]
        self.assertEqual(wrapper['inputs']['sampler'], ['12', 0])
        self.assertEqual(wrapper['inputs']['latent_image'], ['9', 1])
        self.assertEqual(wrapper['inputs']['trim_frames'], ['9', 2])
        self.assertEqual(read_json(folder / 'request.json')['frames'], 121)
        (folder / 'preview.mp4').write_bytes(b'preview')
        atomic_json(folder / 'ready.json', {'token': 'wrong', 'step': 2, 'steps': 8, 'method': 'taeh3'})
        render_preview.refresh(self.service, job)
        self.assertEqual(job['preview']['state'], 'preparing')
        atomic_json(folder / 'ready.json', {'token': job['preview_token'], 'step': 2, 'steps': 8, 'method': 'taeh3'})
        render_preview.refresh(self.service, job)
        url = f'http://127.0.0.1:{self.fixture.server.server_port}/api/jobs/previewjob/preview'
        self.assertEqual(urllib.request.urlopen(url).read(), b'preview')
        with self.assertRaises(urllib.error.HTTPError) as err:
            urllib.request.urlopen(url.replace('previewjob', 'anotherjob'))
        self.assertEqual(err.exception.code, 404)
        def decision(action):
            request = urllib.request.Request(url, data=json.dumps({'action': action}).encode(), headers={'Content-Type': 'application/json'}, method='POST')
            with urllib.request.urlopen(request) as response:
                return json.load(response)
        self.assertEqual(decision('approve')['state'], 'approved')
        self.assertEqual(decision('approve')['state'], 'approved')
        self.assertEqual(read_json(folder / 'decision.json'), {'token': job['preview_token'], 'action': 'approve'})
        with self.assertRaises(urllib.error.HTTPError) as err:
            decision('cancel')
        self.assertEqual(err.exception.code, 409)
        self.assertEqual(job['status'], 'running')
        from studio.job_status import view
        self.assertEqual(view(self.service, job)['preview']['state'], 'approved')
        render_preview.cleanup(self.service, job)
        self.assertFalse(folder.exists())

    def test_cancel_sets_event_and_is_idempotent(self):
        job, folder = self.create_job()
        (folder / 'preview.mp4').write_bytes(b'preview')
        atomic_json(folder / 'ready.json', {'token': job['preview_token'], 'step': 2, 'steps': 8, 'method': 'test'})
        render_preview.refresh(self.service, job)
        self.assertEqual(render_preview.decide(self.service, job['id'], 'cancel')['state'], 'cancelled')
        self.assertTrue(self.service.cancel_events[job['id']].is_set())
        self.assertEqual(render_preview.decide(self.service, job['id'], 'cancel')['state'], 'cancelled')
        self.assertEqual(read_json(folder / 'decision.json')['action'], 'cancel')
        with self.assertRaises(StudioError):
            render_preview.decide(self.service, job['id'], 'approve')

    def test_keepalive_http_extends_only_own_pause_and_expiry_saves_draft(self):
        from studio import preview_presence
        job, folder = self.create_job()
        job.update(scene_index=0, take_id='draft')
        take_folder = self.service.store.project_dir(job['project_id']) / 'takes' / 'draft'
        atomic_json(take_folder / 'request.json', {'fixture': True})
        (folder / 'preview.mp4').write_bytes(b'draft video')
        atomic_json(folder / 'ready.json', {'token': job['preview_token'], 'step': 2, 'steps': 8})
        url = f'http://127.0.0.1:{self.fixture.server.server_port}/api/jobs/previewjob/preview'
        request = urllib.request.Request(url, data=b'{"action":"keepalive"}', headers={'Content-Type': 'application/json'}, method='POST')
        with patch.object(preview_presence, 'time') as clock:
            clock.monotonic.return_value = 5
            render_preview.refresh(self.service, job)
            clock.monotonic.return_value = 604
            with patch.object(self.service, 'persist_job') as save:
                with urllib.request.urlopen(request) as response:
                    self.assertEqual(json.load(response)['timeout_seconds'], 600)
                save.assert_not_called()
            clock.monotonic.return_value = 1203
            render_preview.refresh(self.service, job)
            self.assertEqual(job['preview']['state'], 'ready')
            clock.monotonic.return_value = 1204
            render_preview.refresh(self.service, job)
            self.assertEqual(read_json(folder / 'decision.json')['action'], 'cancel')
            self.assertTrue(job['preview']['expired'])
            self.assertTrue(job['preview']['draft_saved'])
            self.assertEqual((take_folder / 'preview.mp4').read_bytes(), b'draft video')
            self.assertFalse((take_folder / 'video.mp4').exists())
            with self.assertRaises(StudioError):
                preview_presence.keepalive(self.service, job['id'])
            self.service.finish(job, 'cancelled', 'cancelled')
            self.assertIn('10 минут', job['message'])
            self.assertFalse(self.service._preview_deadlines)

    def test_approved_or_unowned_preview_never_times_out(self):
        from studio import preview_presence
        job, folder = self.create_job()
        job['preview']['state'] = 'ready'
        with patch.object(preview_presence, 'time') as clock:
            clock.monotonic.return_value = 1
            preview_presence.keepalive(self.service, job['id'])
            job['owned'] = False
            clock.monotonic.return_value = 700
            preview_presence.check_presence(self.service, job)
            self.assertFalse((folder / 'decision.json').exists())
            job['owned'] = True
            render_preview.decide(self.service, job['id'], 'approve')
            clock.monotonic.return_value = 1400
            preview_presence.check_presence(self.service, job)
            self.assertEqual(read_json(folder / 'decision.json')['action'], 'approve')
            self.assertFalse(self.service.cancel_events[job['id']].is_set())

    def test_deadline_retries_failed_decision_without_breaking_heartbeat(self):
        from studio import preview_presence
        job, folder = self.create_job()
        job['preview']['state'] = 'ready'
        with patch.object(preview_presence, 'time') as clock:
            clock.monotonic.return_value = 0
            render_preview.refresh(self.service, job)
            clock.monotonic.return_value = 601
            with patch.object(render_preview, 'atomic_json', side_effect=OSError('disk busy')):
                render_preview.refresh(self.service, job)
            self.assertEqual(job['preview']['state'], 'ready')
            self.assertNotIn('expired', job['preview'])
            render_preview.refresh(self.service, job)
            self.assertEqual(read_json(folder / 'decision.json')['action'], 'cancel')
            self.assertTrue(job['preview']['expired'])

    def test_deadline_preserves_existing_draft_when_present_and_never_approves(self):
        from studio import preview_presence
        job, folder = self.create_job()
        job.update(scene_index=0, take_id='draft')
        take_folder = self.service.store.project_dir(job['project_id']) / 'takes' / 'draft'
        atomic_json(take_folder / 'request.json', {'fixture': True})
        (take_folder / 'preview.mp4').write_bytes(b'prior draft')
        (folder / 'preview.mp4').write_bytes(b'new draft')
        job['preview']['state'] = 'ready'
        with patch.object(preview_presence, 'time') as clock:
            clock.monotonic.return_value = 1
            render_preview.refresh(self.service, job)
            clock.monotonic.return_value = 602
            render_preview.refresh(self.service, job)
        self.assertEqual((take_folder / 'preview.mp4').read_bytes(), b'prior draft')
        self.assertFalse(job['preview']['draft_saved'])
        self.assertEqual(read_json(folder / 'decision.json')['action'], 'cancel')
        with self.assertRaises(StudioError):
            render_preview.decide(self.service, job['id'], 'approve')

    def test_plan_and_prompt_save_preview_request(self):
        service = self.service
        service.engine.status = Mock(return_value={'status': 'offline', 'owned': False, 'message': 'offline'})
        project = self.fixture.server.agent_console.dispatch('create', None, {'recipe': 'text_video', 'scene_count': 1, 'scene_duration': 5})
        project = service.store.update(project['id'], {'revision': project['revision'], 'idea': 'A cloud drifts across the sky'})
        service.launch = Mock(return_value={'job_id': 'fixture'})
        service.plan(project['id'], {'revision': project['revision'], 'auto_render': True, 'preview': True})
        self.assertTrue(service.launch.call_args.kwargs['extra']['preview_requested'])
        service.fresh_plan(project['id'], {'revision': project['revision'], 'auto_render': True, 'preview': True})
        self.assertTrue(service.launch.call_args.kwargs['extra']['preview_requested'])
        current = service.store.get(project['id'])
        service.prepare_prompt(project['id'], 0, {'revision': current['revision'], 'preview': True}, auto_render=True)
        self.assertTrue(service.launch.call_args.args[4]['preview_requested'])

    def test_render_writes_wrapped_graph_and_job(self):
        service = self.service
        project = self.fixture.server.agent_console.dispatch('create', None, {'recipe': 'text_video', 'scene_count': 1, 'scene_duration': 5})
        project = service.store.update(project['id'], {'revision': project['revision'], 'scenes': [{'index': 0, 'prompt': 'Clouds move.'}]})
        service.graph_with_alternative = Mock(return_value=(self.graph, {'frames': 121, 'render_spec': {}}))
        service.launch = Mock(return_value={'job_id': 'fixture'})
        with patch('studio.h3_terms.require'):
            service.render(project['id'], 0, {'revision': project['revision'], 'preview': True})
        args = service.launch.call_args.args
        self.assertEqual(args[4]['preview']['state'], 'preparing')
        self.assertEqual(len(args[4]['preview_token']), 32)
        self.assertEqual(self.graph[self.graph['14']['inputs']['sampler'][0]]['class_type'], 'StudioPreviewSampler')
        saved = read_json(service.store.project_dir(project['id']) / 'takes' / args[4]['take_id'] / 'workflow.json')
        self.assertEqual(saved, self.graph)
        current = service.store.get(project['id'])
        service.rewrite(project['id'], 0, {'revision': current['revision'], 'auto_render': True, 'preview': True, 'feedback': 'Move slowly'})
        self.assertTrue(service.launch.call_args.args[4]['preview_requested'])

    def test_heartbeat_stops_after_monitor(self):
        job, folder = self.create_job()
        old = (folder / 'heartbeat').stat().st_mtime_ns
        time.sleep(.02)
        render_preview.monitor(self.service, job, lambda: time.sleep(.1))
        self.assertGreater((folder / 'heartbeat').stat().st_mtime_ns, old)

    def test_revision_and_status_view(self):
        service = self.service
        service.engine.status = Mock(return_value={'status': 'offline', 'owned': False, 'message': 'offline'})
        project = self.fixture.server.agent_console.dispatch('create', None, {'recipe': 'text_video', 'scene_count': 1, 'scene_duration': 5})
        job, folder = self.create_job()
        job.update(project_id=project['id'], preview_revision=project['revision'])
        project = service.store.get(project['id'])
        service.store.save(project, 'render_preflight')
        self.assertEqual(service.store.get(project['id'])['revision'], job['preview_revision'])
        (folder / 'preview.mp4').write_bytes(b'preview')
        atomic_json(folder / 'ready.json', {'token': job['preview_token'], 'step': 2, 'steps': 8, 'method': 'test'})
        render_preview.refresh(service, job)
        url = f'http://127.0.0.1:{self.fixture.server.server_port}/api/status?view=1'
        with urllib.request.urlopen(url) as response:
            status = json.load(response)
        self.assertEqual(next(j for j in status['jobs'] if j['id'] == job['id'])['preview']['state'], 'ready')
        self.assertEqual(next(j for j in status['recent_jobs'] if j['id'] == job['id'])['preview']['state'], 'ready')
        current = service.store.get(project['id'])
        service.store.update(project['id'], {'revision': current['revision'], 'idea': 'Changed'})
        with self.assertRaises(StudioError) as err:
            render_preview.decide(service, job['id'], 'approve')
        self.assertEqual(err.exception.details['code'], 'preview_stale')
        self.assertFalse((folder / 'decision.json').exists())
        self.assertEqual(render_preview.decide(service, job['id'], 'approve', confirm_stale=True)['state'], 'approved')

    def test_preparing_cancel_uses_normal_job_cancel(self):
        project = self.fixture.server.agent_console.dispatch('create', None, {'recipe': 'text_video', 'scene_count': 1, 'scene_duration': 5})
        job, folder = self.create_job()
        job.update(project_id=project['id'], status='queued')
        url = f'http://127.0.0.1:{self.fixture.server.server_port}/api/jobs/{job["id"]}/preview'
        request = urllib.request.Request(url, data=b'{"action":"cancel"}', headers={'Content-Type': 'application/json'}, method='POST')
        with urllib.request.urlopen(request) as response:
            self.assertEqual(json.load(response)['state'], 'cancelled')
        self.assertEqual(self.service.jobs[job['id']]['status'], 'cancelled')
        self.assertFalse(folder.exists())

    def test_invalid_preview_types_never_start_jobs(self):
        service = self.service
        project = self.fixture.server.agent_console.dispatch('create', None, {'recipe': 'text_video', 'scene_count': 1, 'scene_duration': 5})
        base = f'http://127.0.0.1:{self.fixture.server.server_port}/api/projects/{project["id"]}'
        paths = ('/plan', '/fresh-plan', '/scenes/0/render', '/scenes/0/prepare-prompt', '/scenes/0/rewrite', '/scenes/0/rerender', '/continuous-video', '/long-motion', '/extend', '/auto-director')
        for path in paths:
            request = urllib.request.Request(base + path, data=json.dumps({'preview': 'true', 'auto_render': True, 'revision': project['revision']}).encode(), headers={'Content-Type': 'application/json'}, method='POST')
            with self.assertRaises(urllib.error.HTTPError, msg=path) as error:
                urllib.request.urlopen(request)
            self.assertEqual(error.exception.code, 400, path)
        self.assertFalse(service.jobs)

    def test_explicit_preview_cancel_restores_previous_statuses_only(self):
        from studio.job_status import view
        service = self.service
        for case in ('cancel_preparing', 'cancel_ready', 'failed', 'interrupted', 'cancel_approved', 'ordinary_cancel'):
            with self.subTest(case=case):
                project = self.fixture.server.agent_console.dispatch('create', None, {'recipe': 'text_video', 'scene_count': 1, 'scene_duration': 5})
                project = service.store.get(project['id'])
                project['status'] = 'review'
                scene = project['scenes'][0]
                scene.update(status='accepted', accepted_take_id='oldtake', prompt='Keep this draft')
                scene['takes'] = [{'id': 'oldtake', 'status': 'completed'}, {'id': 'newtake', 'status': 'queued'}]
                service.store.save(project, 'fixture')
                token = 'a' * 32
                extra = {'take_id': 'newtake'}
                if case != 'ordinary_cancel':
                    extra.update(preview_token=token, preview={'state': 'approved' if case == 'cancel_approved' else 'preparing', 'url': None})
                with patch('studio.service.threading.Thread') as thread:
                    thread.return_value.is_alive.return_value = False
                    receipt = service.launch(project, 'render', lambda job: None, 0, extra)
                job = service.jobs[receipt['job_id']]
                if case in ('cancel_preparing', 'cancel_ready'):
                    if case == 'cancel_ready':
                        folder = self.fixture.root / 'runtime' / 'render-preview' / token
                        folder.mkdir(parents=True, exist_ok=True)
                        job.update(status='running', submitted=True)
                        job['preview']['state'] = 'ready'
                        render_preview.decide(service, job['id'], 'cancel')
                        service.finish(job, 'cancelled', 'Cancelled')
                    else:
                        service.cancel(job['id'])
                    # A submitted receipt must not offer reconnect after this cancellation.
                    job['submitted'] = True
                    self.assertNotIn('reconnect', view(service, job)['available_actions'])
                    expected = ('review', 'accepted', 'cancelled')
                else:
                    status = 'failed' if case == 'failed' else 'interrupted' if case == 'interrupted' else 'cancelled'
                    service.finish(job, status, 'Stopped')
                    expected = ('error', 'error', 'failed') if case == 'failed' else ('interrupted', 'interrupted', status)
                saved = service.store.get(project['id'])
                self.assertEqual((saved['status'], saved['scenes'][0]['status'], saved['scenes'][0]['takes'][1]['status']), expected)
                self.assertEqual(saved['scenes'][0]['takes'][0]['status'], 'completed')
                self.assertEqual(saved['scenes'][0]['accepted_take_id'], 'oldtake')
                self.assertEqual(saved['scenes'][0]['prompt'], 'Keep this draft')


if __name__ == '__main__':
    unittest.main()
