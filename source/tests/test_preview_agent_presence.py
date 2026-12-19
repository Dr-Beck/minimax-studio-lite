import os
import sys
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.agent_console import AgentConsole
from studio.storage import StudioError


class PreviewAgentPresenceTests(unittest.TestCase):
    def setUp(self):
        console = self.console = AgentConsole.__new__(AgentConsole)
        self.job = {'id': 'job', 'project_id': 'p', 'owned': True, 'status': 'running',
                    'preview': {'state': 'ready'}, 'preview_token': 'a' * 32}
        root = Path(os.environ['MINIMAX_QA_WORK']) / self.id()
        console.store = SimpleNamespace(root=root, lock=threading.RLock(), get=lambda _: {'revision': 7})
        console.service = SimpleNamespace(store=console.store, jobs={'job': self.job},
                                           events=SimpleNamespace(condition=threading.Condition()),
                                           settings=SimpleNamespace(local_writer=SimpleNamespace()),
                                           closing=threading.Event())
        console.job = lambda _: dict(self.job)
        console.private = root
        console.lock = threading.RLock()
        console.inflight = {}
        console.enabled = lambda: None

    def test_explicit_job_and_edit_reads_keep_only_the_selected_preview_alive(self):
        console = self.console
        for args in ({}, {'wait': True, 'summary': True}):
            console.service._preview_deadlines = {}
            console.read('job', job_id='job', **args)
            self.assertEqual(list(console.service._preview_deadlines), [self.job['preview_token']])
        console.service._preview_deadlines.clear()
        with patch('studio.render_preview.edit_context', return_value={'project_id': 'p'}):
            console.read('preview_edit', job_id='job')
        self.assertEqual(list(console.service._preview_deadlines), [self.job['preview_token']])

    def test_unrelated_reads_and_ended_previews_do_not_claim_presence(self):
        console = self.console
        with patch('studio.preview_presence.keepalive') as beat:
            console._read('job', job_id='job')
            with patch.object(console, '_read', return_value={}):
                console.read('status', job_id='job')
            console.read('job', project_id='other', job_id='job')
            self.job['owned'] = False
            console.read('job', job_id='job')
            self.job.update(owned=True, status='cancelled')
            console.read('job', job_id='job')
            self.job.update(status='running', preview={'state': 'approved'})
            console.read('job', job_id='job')
            beat.assert_not_called()

    def test_concurrent_decision_does_not_break_a_valid_read(self):
        with patch('studio.preview_presence.keepalive', side_effect=StudioError('Approved', 409)) as beat:
            result = self.console.read('job', job_id='job')
            beat.assert_called_once_with(self.console.service, 'job')
            self.assertEqual(result['revision'], 7)

    def test_failed_attempt_retry_and_network_replay_are_distinct(self):
        args = {'action': 'preview_revise', 'request_id': 'first', 'project_id': 'p', 'summary': True,
                'payload': {'job_id': 'job', 'mode': 'seed', 'seed': 123}}
        failed = {'job_id': 'job', 'status': 'failed', 'retryable': True, 'error': 'busy', 'attempt': 1}
        started = {'job_id': 'job', 'status': 'revising', 'revision_job_id': None, 'attempt': 2}
        retry = {**args, 'payload': {**args['payload'], 'retry': True, 'attempt': 1}}
        with patch('studio.render_preview.revise', side_effect=[failed, started]) as revise:
            self.assertEqual(self.console.call('studio_do', args), failed)
            with self.assertRaises(StudioError):
                self.console.call('studio_do', retry)
            retry['request_id'] = 'retry'
            self.assertEqual(self.console.call('studio_do', retry), started)
            self.assertEqual(self.console.call('studio_do', retry), started)
            self.assertEqual(revise.call_count, 2)
            self.assertEqual(revise.call_args.args[2], {'mode': 'seed', 'seed': 123, 'retry': True, 'attempt': 1})
