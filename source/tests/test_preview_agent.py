import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio import agent_wait, quick_render
from studio.agent_console import AgentConsole
from studio.storage import StudioError


class PreviewAgentTests(unittest.TestCase):
    def test_wait_stops_on_ready_and_compact_keeps_preview(self):
        value = {'job_id': 'job', 'status': 'running', 'preview': {'state': 'ready', 'url': '/preview'}}
        self.assertEqual(agent_wait.wait_job(lambda _: value, 'job', 2), value)
        self.assertEqual(agent_wait.compact('job', value)['preview'], value['preview'])

    def test_preview_decision_requires_matching_owned_job(self):
        service = SimpleNamespace()
        console = SimpleNamespace(service=service, job=lambda _: {'owned': True, 'project_id': 'one'})
        with patch('studio.render_preview.decide', return_value={'state': 'approved'}) as decide:
            self.assertEqual(AgentConsole.dispatch(console, 'preview_decide', 'one', {'job_id':'abc', 'decision':'approve'})['state'], 'approved')
            decide.assert_called_once_with(service, 'abc', 'approve', confirm_stale=False)
            AgentConsole.dispatch(console, 'preview_decide', 'one', {'job_id':'abc', 'decision':'approve', 'confirm_stale':True})
            decide.assert_called_with(service, 'abc', 'approve', confirm_stale=True)
            with self.assertRaises(StudioError):
                AgentConsole.dispatch(console, 'preview_decide', 'one', {'job_id':'abc', 'decision':'approve', 'confirm_stale':'true'})
            with self.assertRaises(StudioError):
                AgentConsole.dispatch(console, 'preview_decide', 'other', {'job_id':'abc', 'decision':'approve'})
            console.job = lambda _: {'owned': False, 'project_id': 'one'}
            with self.assertRaises(StudioError):
                AgentConsole.dispatch(console, 'preview_decide', 'one', {'job_id':'abc', 'decision':'approve'})

    def test_invalid_preview_types_cannot_start(self):
        console = SimpleNamespace(service=SimpleNamespace())
        for action in ('render', 'reroll', 'run', 'render_from_image'):
            with self.subTest(action=action), self.assertRaises(StudioError):
                AgentConsole.dispatch(console, action, None, {'preview': 'true'})

    def test_studio_read_wait_summary_returns_ready(self):
        job = {'id': 'job', 'project_id': 'p', 'status': 'running', 'preview': {'state': 'ready', 'url': '/preview'}}
        events = SimpleNamespace(condition=threading.Condition())
        service = SimpleNamespace(jobs={'job': job}, events=events)
        store = SimpleNamespace(get=lambda _: {'revision': 1})
        console = SimpleNamespace(service=service, store=store, job=lambda _: {'job_id': 'job', **job})
        result = AgentConsole.read(console, 'job', job_id='job', wait=True, timeout=.2, summary=True)
        self.assertEqual(result['preview'], job['preview'])
        self.assertNotIn('timed_out', result)

    def test_quick_render_passes_preview_to_run(self):
        project = {'revision': 1, 'workspace': 'video', 'scenes': [{}], 'plan_approved': True}
        class Store:
            lock = threading.RLock()
            def get(self, pid): return project
            def update(self, pid, data): return project
        class Service:
            def checked(self, pid, data): return project
        calls = []
        console = SimpleNamespace(store=Store(), service=Service(), prepare=lambda *a: {'prepared_id':'p'}, dispatch=lambda *a: calls.append(a) or {'job_id':'j'})
        with patch('studio.long_motion_worker.references', return_value=[]):
            quick_render.dispatch(console, 'render', 'project', {'preview': True})
        self.assertTrue(calls[0][2]['preview'])

    def test_clip_and_long_motion_do_not_silently_render(self):
        project = {'revision': 1, 'workspace': 'clip_edit', 'scenes': [{}]}
        class Store:
            lock = threading.RLock()
            def get(self, pid): return project
        console = SimpleNamespace(store=Store(), service=SimpleNamespace(checked=lambda pid, data: project))
        with patch('studio.long_motion_worker.references', return_value=[{'id': 'ref'}]):
            with self.assertRaises(StudioError): quick_render.dispatch(console, 'render', 'p', {'preview': True})
            project['workspace'] = 'video'
            with self.assertRaises(StudioError): quick_render.dispatch(console, 'reroll', 'p', {'preview': True})

if __name__ == '__main__': unittest.main()
