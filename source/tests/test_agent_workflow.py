"""Independent workflow acceptance checks against the real AgentConsole.

Only open/prepare/render are substituted; receipts and workflow state use the
real console and an isolated Service. Run via the workspace QA supervisor.
"""
import copy
import hashlib
import json
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from studio.agent_console import AgentConsole
from studio.service import Service
from studio.storage import atomic_json, StudioError


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='workflow-'))
        atomic_json(self.root / 'data/settings.json', {'agent_control_enabled': True})
        self.service = Service(self.root)
        self.addCleanup(self.service.settings.codex.close)
        self.addCleanup(self.service.closing.set)
        self.console = AgentConsole(self.service)
        self.addCleanup(self.stop_workers)
        self.video = self.root / 'source.mp4'
        self.video.write_bytes(b'isolated source fixture')
        (self.root / 'composite.mp4').write_bytes(b'isolated result fixture')
        self.plan = {'version': 1, 'source': {'path': str(self.video)},
                     'extend': {'side': 'outro', 'seconds': 5,
                                'prompt': 'Continue {{endpoint}} and {{source}}. Sound {{audio}}.',
                                'steps': 8, 'resolution_mp': .6}}

    def stop_workers(self):
        self.service.closing.set()
        for worker in list(self.console.workflow.workers.values()):
            worker.join(5)

    def do(self, action, request, payload):
        return self.console.call('studio_do', {'action': action, 'request_id': request, 'payload': payload})

    def read(self, request):
        return self.console.call('studio_read', {'kind': 'workflow', 'request_id': request})

    def wait(self, request, states, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            state = self.read(request)
            if state['status'] in states:
                return state
            time.sleep(.02)
        self.fail(f'workflow {request} did not reach {states}: {state}')

    def fake_backend(self, with_audio=True, render_status='running'):
        project = self.service.store.create({'title': 'Fixture', 'scene_count': 1})
        pid = project['id']
        original = self.console.dispatch
        calls = []
        self.active_workflow = ''
        labels = [{'label': 'Picture 1', 'role': 'source_endpoint', 'kind': 'image', 'asset_id': 'source123'},
                  {'label': 'Video 1', 'role': 'motion', 'kind': 'video', 'asset_id': 'source123'}]
        if with_audio:
            labels.append({'label': 'Audio 1', 'role': 'Video 1 soundtrack', 'kind': 'audio', 'asset_id': 'source123'})
        def dispatch(action, project_id, payload):
            if action not in ('open_video', 'edit_extend', 'edit_extend_render'):
                return original(action, project_id, payload)
            calls.append((action, copy.deepcopy(payload)))
            if action == 'open_video':
                return {'project_id': pid, 'id': pid, 'revision': project['revision']}
            if action == 'edit_extend':
                return {'extension_project_id': 'child123', 'parent_revision': project['revision'],
                        'prepared': True, 'inputs': {'labels': labels, 'source_video': {'id': 'source123'}}}
            self.service.jobs['job123'] = {'id': 'job123', 'project_id': 'child123', 'status': render_status,
                                           'take_id': 'take123', 'result_take_id': 'take123',
                                           'agent_request_id': hashlib.sha256((self.active_workflow + ':render').encode()).hexdigest()[:32]}
            return {'job_id': 'job123', 'project_id': 'child123', 'status': render_status}
        p1 = patch.object(self.console, 'dispatch', side_effect=dispatch)
        p2 = patch.object(self.console, 'result', return_value={'output_path': str(self.root / 'composite.mp4')})
        p1.start(); p2.start()
        self.addCleanup(p1.stop); self.addCleanup(p2.stop)
        return calls

    def test_repeated_start_and_lost_response_do_not_duplicate_generation(self):
        calls = self.fake_backend()
        request = 'same-request'
        self.active_workflow = request
        self.do('workflow_start', request, {'plan': self.plan})  # Client loses the response.
        deadline = time.monotonic() + 8
        while 'job123' not in self.service.jobs and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertIn('job123', self.service.jobs)
        again = self.do('workflow_start', request, {'plan': self.plan})
        self.assertEqual(again['workflow_id'], request)
        self.service.jobs['job123']['status'] = 'completed'
        done = self.wait(request, {'completed'})
        self.assertEqual(done['output_path'], str(self.root / 'composite.mp4'))
        repeated = self.do('workflow_start', request, {'plan': self.plan})
        self.assertEqual(repeated['workflow_id'], request)
        self.assertEqual(repeated['status'], 'completed')
        self.assertEqual(repeated['output_path'], str(self.root / 'composite.mp4'))
        self.assertEqual([x[0] for x in calls].count('open_video'), 1)
        self.assertEqual([x[0] for x in calls].count('edit_extend'), 1)
        self.assertEqual([x[0] for x in calls].count('edit_extend_render'), 1)
        changed = copy.deepcopy(self.plan)
        changed['extend']['seconds'] = 6
        with self.assertRaises(StudioError):
            self.do('workflow_start', request, {'plan': changed})

    def check_lost_step_response(self, saved_stage):
        calls = self.fake_backend()
        wid = 'lost-' + saved_stage
        self.active_workflow = wid
        manager = self.console.workflow
        update = manager._update
        fault = threading.Event()
        def fail_once(workflow_id, **fields):
            if fields.get('stage') == saved_stage and not fault.is_set():
                fault.set()
                raise OSError('simulated crash after durable action receipt')
            return update(workflow_id, **fields)
        with patch.object(manager, '_update', side_effect=fail_once):
            self.do('workflow_start', wid, {'plan': self.plan})
            interrupted = self.wait(wid, {'interrupted', 'failed'})
            self.assertEqual(interrupted['status'], 'interrupted')
        worker = manager.workers.get(wid)
        if worker: worker.join(5)
        self.do('workflow_resume', 'resume-' + wid, {'workflow_id': wid})
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            state = self.read(wid)
            if state.get('job_id') == 'job123': break
            if state['status'] in ('interrupted', 'failed'): self.fail(str(state))
            time.sleep(.02)
        self.assertEqual(state.get('job_id'), 'job123')
        for action in ('open_video', 'edit_extend', 'edit_extend_render'):
            self.assertEqual([x[0] for x in calls].count(action), 1, (action, calls))

    def test_lost_open_response_recovers_from_receipt(self):
        self.check_lost_step_response('prepare')

    def test_lost_prepare_response_recovers_from_receipt(self):
        self.check_lost_step_response('render')

    def test_lost_render_response_reattaches_without_resubmitting(self):
        self.check_lost_step_response('waiting')

    def test_prepare_unknown_outcome_is_not_replayed(self):
        calls = self.fake_backend()
        self.active_workflow = 'uncertain-prepare'
        fake = self.console.dispatch.side_effect
        def lose_after_prepare(action, pid, payload):
            value = fake(action, pid, payload)
            if action == 'edit_extend':
                raise ConnectionError('lost preparation response')
            return value
        self.console.dispatch.side_effect = lose_after_prepare
        self.do('workflow_start', self.active_workflow, {'plan': self.plan})
        self.wait(self.active_workflow, {'interrupted'})
        worker = self.console.workflow.workers.get(self.active_workflow)
        if worker: worker.join(5)
        try:
            self.do('workflow_resume', 'uncertain-prepare-resume', {'workflow_id': self.active_workflow})
        except StudioError:
            pass
        self.wait(self.active_workflow, {'interrupted', 'failed'})
        self.assertEqual([a for a, _ in calls].count('edit_extend'), 1)
        self.assertEqual([a for a, _ in calls].count('edit_extend_render'), 0)

    def test_lost_render_response_with_existing_job_reattaches(self):
        calls = self.fake_backend()
        self.active_workflow = 'uncertain-render'
        fake = self.console.dispatch.side_effect
        def lose_after_render(action, pid, payload):
            value = fake(action, pid, payload)
            if action == 'edit_extend_render':
                raise ConnectionError('lost render response')
            return value
        self.console.dispatch.side_effect = lose_after_render
        self.do('workflow_start', self.active_workflow, {'plan': self.plan})
        self.wait(self.active_workflow, {'interrupted'})
        worker = self.console.workflow.workers.get(self.active_workflow)
        if worker: worker.join(5)
        self.do('workflow_resume', 'uncertain-render-resume', {'workflow_id': self.active_workflow})
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            state = self.read(self.active_workflow)
            if state.get('job_id') == 'job123': break
            time.sleep(.02)
        self.assertEqual(state.get('job_id'), 'job123')
        self.assertEqual([a for a, _ in calls].count('edit_extend_render'), 1)

    def test_new_console_resumes_persisted_job_without_resubmitting(self):
        calls = self.fake_backend()
        self.active_workflow = 'new-console'
        self.do('workflow_start', self.active_workflow, {'plan': self.plan})
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and self.read(self.active_workflow).get('job_id') != 'job123':
            time.sleep(.02)
        self.assertIn('job123', self.service.jobs)
        self.service.closing.set()
        worker = self.console.workflow.workers.get(self.active_workflow)
        if worker: worker.join(5)
        self.service.closing.clear()
        first = self.console
        resumed = AgentConsole(self.service)
        self.console = resumed
        self.addCleanup(lambda: setattr(self, 'console', first))
        resumed_dispatch = resumed.dispatch
        def guarded_dispatch(action, project_id, payload):
            if action in ('open_video', 'edit_extend', 'edit_extend_render'):
                self.fail('Unexpected repeated operation: ' + action)
            return resumed_dispatch(action, project_id, payload)
        with patch.object(resumed, 'dispatch', side_effect=guarded_dispatch), \
             patch.object(resumed, 'result', return_value={'output_path': str(self.root / 'composite.mp4')}):
            self.do('workflow_resume', 'resume-new-console', {'workflow_id': self.active_workflow})
            self.service.jobs['job123']['status'] = 'completed'
            state = self.wait(self.active_workflow, {'completed'})
            self.assertEqual(state['output_path'], str(self.root / 'composite.mp4'))
        self.assertEqual([a for a, _ in calls].count('edit_extend_render'), 1)

    def test_revoked_access_interrupts_and_resume_keeps_existing_job(self):
        calls = self.fake_backend()
        self.active_workflow = 'revoked-access'
        self.do('workflow_start', self.active_workflow, {'plan': self.plan})
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and self.read(self.active_workflow).get('job_id') != 'job123':
            time.sleep(.02)
        self.assertIn('job123', self.service.jobs)
        with patch.object(self.service.settings, 'get', return_value={'agent_control_enabled': False}):
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                state = self.console.workflow._load(self.active_workflow)
                if state['status'] == 'interrupted': break
                time.sleep(.02)
            self.assertEqual(state['status'], 'interrupted')
            with self.assertRaises(StudioError):
                self.read(self.active_workflow)
        worker = self.console.workflow.workers.get(self.active_workflow)
        if worker: worker.join(5)
        self.do('workflow_resume', 'after-revoke', {'workflow_id': self.active_workflow})
        self.service.jobs['job123']['status'] = 'completed'
        self.wait(self.active_workflow, {'completed'})
        self.assertEqual([a for a, _ in calls].count('edit_extend_render'), 1)

    def test_failed_job_does_not_resubmit_on_resume(self):
        calls = self.fake_backend(render_status='failed')
        self.active_workflow = 'failed-job'
        self.do('workflow_start', 'failed-job', {'plan': self.plan})
        self.wait('failed-job', {'failed', 'interrupted'})
        try:
            self.do('workflow_resume', 'resume-failed', {'workflow_id': 'failed-job'})
        except StudioError:
            pass
        time.sleep(.15)
        self.assertEqual([x[0] for x in calls].count('edit_extend_render'), 1)

    def test_stop_cancels_only_own_active_job(self):
        calls = self.fake_backend()
        self.active_workflow = 'stoppable'
        self.service.jobs['unrelated'] = {'id': 'unrelated', 'project_id': 'other', 'status': 'running'}
        with patch.object(self.service, 'cancel', return_value={'status': 'cancelled'}) as cancel:
            self.do('workflow_start', 'stoppable', {'plan': self.plan})
            deadline = time.monotonic() + 8
            while 'job123' not in self.service.jobs and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertIn('job123', self.service.jobs)
            self.do('workflow_stop', 'stop-once', {'workflow_id': 'stoppable'})
            self.wait('stoppable', {'cancelled'})
            cancel.assert_called_once_with('job123')
            self.assertEqual(self.service.jobs['unrelated']['status'], 'running')
            self.assertEqual([x[0] for x in calls].count('edit_extend_render'), 1)

    def test_resume_while_previous_worker_finishes(self):
        calls = self.fake_backend(with_audio=False)
        self.active_workflow = 'resume-race'
        manager = self.console.workflow
        execute = manager._execute
        finishing, release = threading.Event(), threading.Event()
        def delayed_finish(wid):
            execute(wid)
            if not finishing.is_set():
                finishing.set()
                release.wait(5)
        with patch.object(manager, '_execute', side_effect=delayed_finish):
            try:
                self.do('workflow_start', 'resume-race', {'plan': self.plan})
                self.assertTrue(finishing.wait(5))
                self.assertEqual(self.read('resume-race')['status'], 'needs_input')
                self.do('workflow_resume', 'resume-race-command', {'workflow_id': 'resume-race',
                    'prompt': 'Continue {{endpoint}} and {{source}}.'})
            finally:
                release.set()
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and not any(a == 'edit_extend_render' for a, _ in calls):
                time.sleep(.02)
            self.assertEqual([a for a, _ in calls].count('edit_extend_render'), 1)

    def test_missing_audio_label_requires_input_and_does_not_render(self):
        calls = self.fake_backend(with_audio=False)
        self.active_workflow = 'missing-audio'
        self.do('workflow_start', 'missing-audio', {'plan': self.plan})
        state = self.wait('missing-audio', {'needs_input', 'failed'})
        self.assertEqual(state['status'], 'needs_input')
        self.assertNotIn('edit_extend_render', [x[0] for x in calls])
        self.do('workflow_resume', 'with-new-prompt', {'workflow_id': 'missing-audio',
                                                        'prompt': 'Continue {{endpoint}} and {{source}}.'})
        deadline = time.monotonic() + 8
        while not any(action == 'edit_extend_render' for action, _ in calls) and time.monotonic() < deadline:
            time.sleep(.02)
        render = [args for action, args in calls if action == 'edit_extend_render']
        self.assertEqual(len(render), 1)
        self.assertIn('<Picture 1>', render[0]['prompt'])
        self.assertIn('<Video 1>', render[0]['prompt'])
        self.assertNotIn('{{', render[0]['prompt'])

    def test_catalog_and_dry_run_have_no_side_effects(self):
        catalog = self.console.call('studio_catalog', {'topic': 'workflow'})
        self.assertTrue(catalog)
        before = list((self.root / 'Output').glob('*')) if (self.root / 'Output').exists() else []
        result = self.do('workflow_start', 'dry-run', {'plan': self.plan, 'dry_run': True})
        self.assertEqual(result['status'], 'validated')
        self.assertEqual(before, list((self.root / 'Output').glob('*')) if (self.root / 'Output').exists() else [])
        self.assertFalse(self.service.jobs)

    def test_invalid_plan_rejected_before_any_mutation(self):
        for change in (lambda p: p.update(version=999),
                       lambda p: p['extend'].update(side='intro'),
                       lambda p: p['extend'].update(seconds=-1),
                       lambda p: p['extend'].update(unknown=True)):
            bad = copy.deepcopy(self.plan)
            change(bad)
            with self.subTest(plan=bad), self.assertRaises((StudioError, ValueError)):
                self.do('workflow_start', uuid.uuid4().hex, {'plan': bad})
        self.assertFalse(self.service.jobs)
        self.assertFalse((self.root / 'Output').exists() and list((self.root / 'Output').iterdir()))

    def test_disabled_console_cannot_start_or_read(self):
        with patch.object(self.service.settings, 'get', return_value={'agent_control_enabled': False}):
            with self.assertRaises(StudioError):
                self.do('workflow_start', 'disabled', {'plan': self.plan})
            with self.assertRaises(StudioError):
                self.read('disabled')

    def test_unknown_workflow_is_not_readable(self):
        with self.assertRaises(StudioError):
            self.read('not-existing-workflow')

    def batch_backend(self, with_audio=True, render_status='completed'):
        calls=[]
        project=self.service.store.create({'title':'batch', 'scene_count':1})
        labels=[{'label':'Picture 1','role':'source_endpoint','kind':'image','asset_id':'src'},
                {'label':'Video 1','kind':'video','asset_id':'src'}]
        if with_audio:labels.append({'label':'Audio 1','kind':'audio','asset_id':'src'})
        original=self.console.dispatch
        def dispatch(action,pid,payload):
            if action not in ('open_video','edit_extend','edit_extend_render'):return original(action,pid,payload)
            calls.append(action)
            index=self.console.workflow._load('batch')['current_index']
            if action=='open_video':return {'id':project['id'],'revision':project['revision']}
            if action=='edit_extend':return {'extension_project_id':'child'+str(index),'parent_revision':project['revision'],
                                              'inputs':{'labels':labels,'source_video':{'id':'src'}}}
            child='@'+hashlib.sha256(('batch:batch:'+str(index)).encode()).hexdigest()[:32]
            rid=hashlib.sha256((child+':render').encode()).hexdigest()[:32]
            job='job'+str(index)
            self.service.jobs[job]={'id':job,'project_id':'child'+str(index),'status':render_status,
                                    'take_id':'take123','agent_request_id':rid}
            return {'job_id':job}
        p1=patch.object(self.console,'dispatch',side_effect=dispatch)
        p2=patch.object(self.console,'result',return_value={'output_path':str(self.root/'composite.mp4')})
        p1.start();p2.start();self.addCleanup(p1.stop);self.addCleanup(p2.stop)
        return calls

    def test_batch_preflight_rejects_all_before_dispatch(self):
        calls=self.batch_backend()
        bad=copy.deepcopy(self.plan);bad['source']['path']=str(self.root/'missing.mp4')
        with self.assertRaises(StudioError):
            self.do('workflow_start','batch',{'plan':{'version':1,'items':[self.plan,bad]}})
        self.assertEqual(calls,[])
        self.assertFalse((self.console.workflow.root/'batch.json').exists())

    def test_batch_sequential_completion_and_repeated_start(self):
        calls=self.batch_backend()
        plan={'version':1,'items':[self.plan,copy.deepcopy(self.plan)]}
        self.do('workflow_start','batch',{'plan':plan})
        done=self.wait('batch',{'completed','failed'})
        self.assertEqual(done['status'],'completed')
        self.assertEqual((done['total'],done['completed_count'],done['current_index']),(2,2,2))
        self.assertEqual(done['output_paths'],[str(self.root/'composite.mp4')]*2)
        self.assertEqual(self.do('workflow_start','batch',{'plan':plan})['status'],'completed')
        self.assertEqual(calls,['open_video','edit_extend','edit_extend_render']*2)

    def test_batch_prompt_resume_and_stop_current_only(self):
        calls=self.batch_backend(with_audio=False,render_status='running')
        plan={'version':1,'items':[self.plan,copy.deepcopy(self.plan)]}
        self.do('workflow_start','batch',{'plan':plan})
        state=self.wait('batch',{'needs_input','failed'})
        self.assertEqual(state['status'],'needs_input')
        self.assertEqual(state['completed_count'],0)
        self.do('workflow_resume','batch-resume',{'workflow_id':'batch','prompt':'Continue {{endpoint}}.'})
        deadline=time.monotonic()+8
        while 'job0' not in self.service.jobs and time.monotonic()<deadline:time.sleep(.02)
        self.assertIn('job0',self.service.jobs)
        self.service.jobs['job0']['message']='Проверка прогресса'
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            if self.read('batch').get('message')=='Проверка прогресса':break
            time.sleep(.02)
        self.assertEqual(self.read('batch')['message'],'Проверка прогресса')
        with patch.object(self.service,'cancel',return_value={'status':'cancelled'}) as cancel:
            self.do('workflow_stop','batch-stop',{'workflow_id':'batch'})
            cancel.assert_called_once_with('job0')
        self.assertEqual(self.read('batch')['status'],'cancelled')
        self.assertEqual(self.do('workflow_resume','after-stop',{'workflow_id':'batch'})['status'],'cancelled')
        self.assertEqual(calls.count('edit_extend_render'),1)

    def test_batch_restart_reattaches_current_job(self):
        calls=self.batch_backend(render_status='running')
        plan={'version':1,'items':[self.plan,copy.deepcopy(self.plan)]}
        self.do('workflow_start','batch',{'plan':plan})
        deadline=time.monotonic()+8
        while 'job0' not in self.service.jobs and time.monotonic()<deadline:time.sleep(.02)
        self.assertIn('job0',self.service.jobs)
        self.service.closing.set()
        worker=self.console.workflow.workers.get('batch')
        if worker:worker.join(5)
        self.service.closing.clear()
        old=self.console
        resumed=AgentConsole(self.service)
        self.console=resumed
        self.addCleanup(lambda:setattr(self,'console',old))
        resumed_dispatch=resumed.dispatch
        batch_dispatch=old.dispatch.side_effect
        def guarded_dispatch(action,pid,payload):
            if action in ('open_video','edit_extend','edit_extend_render'):
                if resumed.workflow._load('batch')['current_index']==0:
                    self.fail('Unexpected repeated operation: '+action)
                return batch_dispatch(action,pid,payload)
            return resumed_dispatch(action,pid,payload)
        with patch.object(resumed,'dispatch',side_effect=guarded_dispatch), \
             patch.object(resumed,'result',return_value={'output_path':str(self.root/'composite.mp4')}):
            self.do('workflow_resume','batch-after-restart',{'workflow_id':'batch'})
            self.service.jobs['job0']['status']='completed'
            deadline=time.monotonic()+8
            while 'job1' not in self.service.jobs and time.monotonic()<deadline:time.sleep(.02)
            self.assertIn('job1',self.service.jobs)
            state=self.read('batch')
            self.assertEqual((state['completed_count'],state['current_index']),(1,1))
            self.service.jobs['job1']['status']='completed'
            self.assertEqual(self.wait('batch',{'completed','failed'})['status'],'completed')
        self.assertEqual(calls.count('edit_extend_render'),2)

    def test_batch_children_are_private_and_do_not_collide(self):
        calls=self.batch_backend()
        manager=self.console.workflow
        external=hashlib.sha256(b'batch:batch:0').hexdigest()[:32]
        manager._save({'workflow_id':external,'plan':self.plan,'status':'completed','stage':'completed',
                       'output_path':'external-result'})
        self.do('workflow_start','batch',{'plan':{'version':1,'items':[self.plan]}})
        self.assertEqual(self.wait('batch',{'completed','failed'})['status'],'completed')
        self.assertEqual(self.read(external)['output_path'],'external-result')
        with self.assertRaises(StudioError):self.read('@'+external)
        self.assertEqual(calls.count('edit_extend_render'),1)

    def test_batch_recovers_completed_child_without_job(self):
        manager=self.console.workflow
        plan={'version':1,'items':[self.plan]}
        child='@'+hashlib.sha256(b'batch:batch:0').hexdigest()[:32]
        manager._save({'workflow_id':'batch','plan':plan,'status':'interrupted','stage':'waiting',
                       'stop_requested':False,'completed_count':0,'current_index':0,'output_paths':[]})
        manager._save({'workflow_id':child,'plan':self.plan,'status':'completed','stage':'completed',
                       'job_id':'gone','output_path':str(self.root/'composite.mp4')})
        self.do('workflow_resume','recover-completed',{'workflow_id':'batch'})
        state=self.wait('batch',{'completed','failed','interrupted'})
        self.assertEqual(state['status'],'completed')
        self.assertEqual(state['output_paths'],[str(self.root/'composite.mp4')])


if __name__ == '__main__':
    unittest.main()
