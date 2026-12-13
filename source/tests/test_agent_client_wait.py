import io
import json
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import agent
from studio.agent_wait import compact, wait_job


class AgentClientWaitTests(unittest.TestCase):
    def test_network_failure_distinguishes_reads_and_mutations(self):
        import urllib.error
        class Offline:
            def open(self, request, timeout):
                raise urllib.error.URLError('isolated')
        with patch.object(agent, 'connection', return_value={'url': 'http://127.0.0.1:1234', 'secret': 'x' * 64}), patch('urllib.request.build_opener', return_value=Offline()):
            for name in ('studio_read', 'studio_catalog'):
                with self.assertRaises(agent.StudioError) as caught:
                    agent.remote_call(name, {})
                self.assertEqual(caught.exception.status, 503)
                self.assertNotIn('request_id', str(caught.exception))
                self.assertIn('изолировать', str(caught.exception))
            with self.assertRaises(agent.StudioError) as caught:
                agent.remote_call('studio_do', {'request_id': 'same'})
            self.assertEqual(caught.exception.status, 503)
            self.assertIn('неизвестен', str(caught.exception))
            self.assertIn('тем же request_id', str(caught.exception))
            self.assertIn('теми же аргументами', str(caught.exception))

    def test_wait_timeout_keeps_job_and_terminal_is_returned(self):
        value = wait_job(lambda _: {'job_id': 'j', 'status': 'running'}, 'j', .001)
        self.assertTrue(value['timed_out'])
        self.assertEqual(value['status'], 'running')
        self.assertNotIn('timed_out', wait_job(lambda _: {'status': 'completed'}, 'j', 1))

    def test_wait_event_and_missing_publication(self):
        from studio.job_events import JobEvents
        events = JobEvents()
        job = {'id': 'j', 'status': 'running'}
        def finish():
            job['status'] = 'completed'
            events.publish(job)
        timer = threading.Timer(.03, finish); timer.start()
        self.assertEqual(wait_job(lambda _: dict(job), 'j', 2, events=events)['status'], 'completed')
        timer.join()
        job['status'] = 'running'
        self.assertTrue(wait_job(lambda _: dict(job), 'j', .03, events=events)['timed_out'])

    def test_compact_omits_large_and_sensitive_fields(self):
        value = compact('job', {'job_id': 'job one', 'status': 'running', 'secret': 'hidden', 'telemetry': {'large': True}})
        self.assertEqual(value['events_url'], '/api/agent/events?job_id=job+one')
        self.assertNotIn('secret', value)
        self.assertNotIn('telemetry', value)
        action = compact('action', {'revision': 7, 'next_action': {'action': 'film_select'}, 'eligible_takes': ['t'], 'cancel_if_requested': {'job_id': 'j'}, 'prompt': 'long'}, action='film_run')
        self.assertEqual(action['revision'], 7)
        self.assertEqual(action['cancel_if_requested']['job_id'], 'j')
        self.assertNotIn('prompt', action)
        receipt = {'asset': {'id': 'uploaded'}, 'unrecognized': 'needed'}
        self.assertEqual(compact('action', receipt, action='import_media'), receipt)
        prepared = compact('action', {'prepared_id': 'p', 'revision': 2, 'effective_config': {'steps': 8}, 'render_started': False, 'prompt': 'long'}, action='prepare')
        self.assertEqual(prepared['prepared_id'], 'p')
        self.assertEqual(prepared['effective_config']['steps'], 8)
        self.assertFalse(prepared['render_started'])
        self.assertNotIn('prompt', prepared)
        self.assertEqual(prepared, compact('action', prepared, action='prepare'))
        project = {'scenes': [{'index': 0, 'title': 'Сцена', 'duration': 12, 'prompt_state': 'ready', 'prompt': 'x' * 1000}], 'generation_review': {'instruction': 'Согласовать', 'scenes': [{'scene_index': 0, 'steps': 8, 'profile_id': 'p', 'profile': {'prompt': 'x' * 1000}}]}, 'planned_scene_configs': ['duplicate']}
        short = compact('project', project)
        self.assertEqual(short['plan_scenes'][0]['prompt_state'], 'ready')
        self.assertNotIn('profile', short['generation_review']['scenes'][0])
        self.assertNotIn('planned_scene_configs', short)
        self.assertEqual(short, compact('project', short))

    def test_template_reads_local_prompt_and_expands_scenes(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as folder:
            path = Path(folder)
            (path / 'prompt.txt').write_text('\ufeffПривет мир', encoding='utf-8')
            (path / 'template.json').write_text(json.dumps({'request': {'action': 'update', 'payload': {}}, 'repeat_scenes': {'count': 2, 'scene': {'duration': 12}, 'prompt_file': 'prompt.txt'}}), encoding='utf-8')
            result = agent.template_input(path / 'template.json')
            self.assertEqual(result['payload']['scenes'], [{'index': 0, 'duration': 12, 'prompt': 'Привет мир'}, {'index': 1, 'duration': 12, 'prompt': 'Привет мир'}])
            self.assertNotIn('prompt_file', json.dumps(result))

    def test_cli_wait_outputs_one_compact_result_with_bom_stdin(self):
        calls = []
        def fake_call(name, data, root):
            calls.append((name, data))
            if name == 'studio_do':
                return {'job_id': 'j', 'status': 'queued'}
            return {'job_id': 'j', 'status': 'completed', 'message': 'готово', 'telemetry': 'large'}
        output = io.StringIO()
        with patch.object(sys, 'argv', ['agent.py', 'studio_do', '--input', '-', '--wait', '--summary']), patch.object(sys, 'stdin', io.StringIO('\ufeff{"action":"фильм"}')), patch.object(sys, 'stdout', output), patch.object(agent, 'call', fake_call):
            agent.main()
        result = json.loads(output.getvalue())
        self.assertEqual(result['status'], 'completed')
        self.assertEqual(calls[0][1]['action'], 'фильм')
        self.assertTrue(calls[0][1]['summary'])
        self.assertNotIn('telemetry', result)

    def test_cli_wait_existing_job_timeout_does_not_cancel(self):
        calls = []
        def fake_call(name, data, root):
            calls.append(name)
            return {'job_id': 'j', 'status': 'running'}
        output = io.StringIO()
        with patch.object(sys, 'argv', ['agent.py', 'studio_read', '--input', '-', '--wait', '--summary', '--timeout', '0.01']), patch.object(sys, 'stdin', io.StringIO('{"kind":"job","job_id":"j"}')), patch.object(sys, 'stdout', output), patch.object(agent, 'call', fake_call), patch('studio.agent_notifications.stream', return_value=iter([])):
            agent.main()
        self.assertTrue(json.loads(output.getvalue())['timed_out'])
        self.assertEqual(calls, ['studio_read', 'studio_read', 'studio_read'])

    def test_wait_on_synchronous_action_keeps_success(self):
        output = io.StringIO()
        with patch.object(sys, 'argv', ['agent.py', 'studio_do', '--input', '-', '--wait', '--summary']), patch.object(sys, 'stdin', io.StringIO('{"action":"create"}')), patch.object(sys, 'stdout', output), patch.object(agent, 'call', return_value={'id': 'new-project', 'revision': 1}):
            agent.main()
        result = json.loads(output.getvalue())
        self.assertEqual(result['id'], 'new-project')
        self.assertIn('wait_note', result)

    def test_sse_disconnect_obeys_deadline_without_credential_in_url(self):
        from studio.agent_notifications import stream
        requests = []
        class Offline:
            def open(self, request, timeout):
                requests.append(request)
                raise OSError('closed')
        deadline = time.monotonic() + .03
        with patch.object(agent, 'connection', return_value={'url': 'http://127.0.0.1:1234', 'secret': 'x' * 64}), patch('urllib.request.build_opener', return_value=Offline()):
            self.assertEqual(list(stream(Path('.'), 'job', threading.Event(), deadline)), [])
        self.assertTrue(requests)
        self.assertNotIn('x' * 64, requests[0].full_url)
        self.assertLess(time.monotonic() - deadline, 1)

    def test_template_inserts_plan_and_story_files(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as folder:
            path = Path(folder)
            (path / 'plan.txt').write_text('План', encoding='utf-8')
            (path / 'bible.txt').write_text('Мир', encoding='utf-8')
            (path / 'template.json').write_text(json.dumps({'request': {'payload': {}}, 'text_files': {'plan': 'plan.txt', 'story_bible': 'bible.txt'}}), encoding='utf-8')
            self.assertEqual(agent.template_input(path / 'template.json')['payload'], {'plan': 'План', 'story_bible': 'Мир'})


if __name__ == '__main__':
    unittest.main()
