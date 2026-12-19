"""Real local HTTP/CLI/MCP, isolated data and a simulated engine without live telemetry.

Set MINIMAX_AGENT_SOURCE to test another installed source tree. Run under run_qa.py.
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import Mock, patch

SOURCE = Path(os.environ.get('MINIMAX_AGENT_SOURCE', Path(__file__).resolve().parents[1])).resolve()
sys.path.insert(0, str(SOURCE))
from studio.http import StudioHTTPServer
from studio.service import Service
from studio.storage import atomic_json, uid


class AgentIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / 'VERSION').write_text((SOURCE / 'VERSION').read_text(encoding='utf-8'), encoding='utf-8')
        atomic_json(self.root / 'data/settings.json', {'agent_control_enabled': True})
        # Service captures the WebSocket listener when it constructs the
        # progress thread. The fixture has no ComfyUI endpoint to monitor.
        with patch('studio.progress.listen', new=lambda service: None):
            self.service = Service(self.root)
        # These tests use an isolated loopback Studio fixture only. Do not
        # discover real writers even when run outside the QA supervisor.
        self.service.disable_writer_discovery = True
        self.service.engine.status = Mock(return_value={'status': 'offline', 'owned': False})
        self.server = StudioHTTPServer(('127.0.0.1', 0), self.service)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)
        self.service.closing.set()
        self.service.settings.codex.close()
        self.tmp.cleanup()

    def cli(self, tool, args=None, flags=(), template=None):
        command = [sys.executable, '-B', str(SOURCE / 'agent.py'), '--root', str(self.root), tool, *flags]
        if template:
            command += ['--template', str(template)]
            data = None
        else:
            command += ['--input', '-']
            data = '\ufeff' + json.dumps(args or {}, ensure_ascii=False)
        result = subprocess.run(command, input=data, text=True, encoding='utf-8', capture_output=True, timeout=30)
        self.assertEqual(result.returncode, 0, (result.stdout, result.stderr))
        return json.loads(result.stdout)

    def action(self, action, payload, project_id=None, request_id=None, summary=False):
        args = {'action': action, 'request_id': request_id or uuid.uuid4().hex, 'payload': payload}
        if project_id:
            args['project_id'] = project_id
        return self.cli('studio_do', args, ['--summary'] if summary else ())

    def read(self, kind, **kwargs):
        return self.cli('studio_read', {'kind': kind, **kwargs})

    def test_project_read_includes_face_refine_receipt(self):
        console = self.server.agent_console
        p = console.dispatch('create', None, {'recipe': 'text_video', 'scene_count': 1, 'scene_duration': 5})
        stored = self.service.store.get(p['id'])
        stored['scenes'][0]['takes'].append({'id': 'fixturetake', 'status': 'completed',
                                            'face_refine': {'status': 'skipped'}})
        self.service.store.save(stored, 'test_fixture')
        project = console.read('project', project_id=p['id'])
        self.assertEqual(project['scenes'][0]['takes'][0]['face_refine']['status'], 'skipped')

    def test_owner_workflow_and_event_wait(self):
        import urllib.request
        with urllib.request.urlopen(f'http://127.0.0.1:{self.server.server_port}/api/agent/setup', timeout=3) as response:
            self.assertEqual(response.status, 200)
        p = self.action('create', {'recipe': 'text_video', 'scene_count': 5, 'scene_duration': 12, 'resolution_mp': .6})
        pid = p['id']
        prompt = 'integrated_multimodal_description: [Shot 1] ' + ('Облака движутся. ' * 200) + '\n\noverall_soundscape: Wind.\n\nnon_diegetic_music: N/A'
        (self.root / 'prompt.txt').write_text(prompt, encoding='utf-8')
        (self.root / 'plan.txt').write_text('Пять сцен облаков', encoding='utf-8')
        template = {'request': {'action': 'update', 'request_id': 'update-plan', 'project_id': pid,
                               'payload': {'revision': p['revision']}},
                    'text_files': {'plan': 'plan.txt'},
                    'repeat_scenes': {'count': 5, 'scene': {'description': 'Облака', 'duration': 12, 'steps': 6}, 'prompt_file': 'prompt.txt'}}
        path = self.root / 'template.json'
        path.write_text(json.dumps(template, ensure_ascii=False), encoding='utf-8')
        updated = self.cli('studio_do', flags=['--summary'], template=path)
        self.assertNotIn(prompt, json.dumps(updated, ensure_ascii=False))
        self.assertIn('revision', updated)
        p = self.action('approve_plan', {'revision': updated['revision']}, pid)
        original = self.read('project', project_id=pid)
        clone_args = {'revision': p['revision'], 'resolution_mp': 1, 'steps': 8,
                      'authorize': {'target_seconds': 60, 'user_instruction': 'Создай весь фильм из пяти сцен по 12 секунд.'}}
        clone = self.action('project_clone', clone_args, pid, 'clone-fixed', summary=True)
        again = self.action('project_clone', clone_args, pid, 'clone-fixed', summary=True)
        self.assertEqual(clone, again)
        target = clone['project_id']
        self.assertNotEqual(target, pid)
        self.assertTrue(clone['authorization_id'])
        self.assertEqual(clone['next_action']['action'], 'film_run')
        copy = self.read('project', project_id=target)
        self.assertEqual(copy['resolution_mp'], 1)
        self.assertEqual([x['steps'] for x in copy['scenes']], [8] * 5)
        self.assertEqual([x['prompt'] for x in copy['scenes']], [prompt] * 5)
        self.assertEqual(self.read('project', project_id=pid)['revision'], original['revision'])
        self.assertIn('planned_scene_configs', copy)
        concise = self.cli('studio_read', {'kind': 'project', 'project_id': target}, ['--summary'])
        # Count actual HTTP response bytes, including the server JSON formatting.
        connection = json.loads((self.root / 'runtime/agent-connection.json').read_text(encoding='utf-8'))
        def response_size(summary):
            data = json.dumps({'name': 'studio_read', 'arguments': {'kind': 'project', 'project_id': target, 'summary': summary}}).encode('utf-8')
            request = urllib.request.Request(connection['url'] + '/api/agent/call', data=data, headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + connection['secret']})
            with urllib.request.urlopen(request, timeout=5) as response:
                return len(response.read())
        full_bytes, concise_bytes = response_size(False), response_size(True)
        print(f'\nPROJECT_HTTP_RESPONSE_BYTES full={full_bytes} summary={concise_bytes}', flush=True)
        self.assertLess(concise_bytes, full_bytes / 3)
        self.assertNotIn(prompt, json.dumps(concise, ensure_ascii=False))
        self.assertTrue(concise['generation_review']['instruction'])
        self.assertEqual(len(concise['generation_review']['scenes']), 5)
        self.assertEqual(len(concise['plan_scenes']), 5)
        self.assertNotIn('planned_scene_configs', concise)
        self.assertNotIn('profile', concise['generation_review']['scenes'][0])
        self.assertEqual(concise['generation_review']['scenes'][0]['steps'], 8)
        self.assertTrue(concise['generation_review']['scenes'][0]['aspect_ratio'])

        # A real SSE endpoint delivers a transition for an existing CPU-only job.
        self.service.jobs['fixturejob'] = {'id': 'fixturejob', 'project_id': target, 'status': 'running', 'created_at': '2026-01-01T00:00:00Z'}
        started = time.monotonic()
        timeout = self.cli('studio_read', {'kind': 'job', 'job_id': 'fixturejob'}, ['--wait', '--summary', '--timeout', '.15'])
        self.assertLess(time.monotonic() - started, 3)
        self.assertTrue(timeout['timed_out'])
        self.assertFalse(timeout['has_engine_prompt'])
        def finish():
            job = self.service.jobs['fixturejob']
            job['status'] = 'completed'
            self.service.events.publish(job)
        timer = threading.Timer(.5, finish)
        timer.start()
        result = self.cli('studio_read', {'kind': 'job', 'job_id': 'fixturejob'}, ['--wait', '--summary', '--timeout', '5'])
        timer.join()
        self.assertEqual(result['status'], 'completed')
        self.assertNotIn('timed_out', result)

        # MCP speaks its actual stdio JSON-RPC protocol to the same HTTP service.
        message = {'jsonrpc': '2.0', 'id': 42, 'method': 'tools/call', 'params': {'name': 'studio_read', 'arguments': {'kind': 'film', 'project_id': target, 'summary': True}}}
        process = subprocess.Popen([sys.executable, '-B', str(SOURCE / 'agent.py'), '--root', str(self.root), '--mcp'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8')
        try:
            process.stdin.write(json.dumps(message) + '\n'); process.stdin.flush()
            rpc = json.loads(process.stdout.readline())
            self.assertFalse(rpc['result']['isError'])
            self.assertEqual(rpc['result']['structuredContent']['next_action']['action'], 'film_run')
            self.service.jobs['fixturejob']['status'] = 'running'
            wait = {'jsonrpc': '2.0', 'id': 43, 'method': 'tools/call', 'params': {'name': 'studio_read', 'arguments': {'kind': 'job', 'job_id': 'fixturejob', 'wait': True, 'timeout': 5, 'summary': True}}}
            ping = {'jsonrpc': '2.0', 'id': 44, 'method': 'ping'}
            timer = threading.Timer(1, finish); timer.start()
            process.stdin.write(json.dumps(wait) + '\n' + json.dumps(ping) + '\n'); process.stdin.flush()
            self.assertEqual(json.loads(process.stdout.readline())['id'], 44)
            waited = json.loads(process.stdout.readline())
            timer.join()
            self.assertEqual(waited['id'], 43)
            self.assertEqual(waited['result']['structuredContent']['status'], 'completed')
        finally:
            process.stdin.close()
            process.wait(timeout=10)
            process.stdout.close(); process.stderr.close()

        # Replace only GPU rendering/export. The bytes are test markers, not video.
        self.server.agent_console.prepare = Mock(return_value={})
        def fake_render(project_id, index, payload):
            project = self.service.checked(project_id, payload)
            tid, jid = uid(), uid()
            project['scenes'][index]['takes'].append({'id': tid, 'status': 'completed', 'stale': False, 'config': {'continuity': 'none'}})
            self.service.store.save(project, 'cpu_fixture_take')
            self.service.jobs[jid] = {'id': jid, 'status': 'completed', 'take_id': tid, 'project_id': project_id, 'owned': True, 'created_at': '2026-01-01T00:00:00Z'}
            folder = self.service.store.project_dir(project_id) / 'takes' / tid
            folder.mkdir(parents=True)
            (folder / 'video.mp4').write_bytes(b'CPU-fixture-not-a-video')
            return {'job_id': jid}
        self.service.render = fake_render
        for index in range(5):
            film = self.read('film', project_id=target)
            if film['next'] == 'inspect_inputs':
                self.read('inputs', project_id=target, scene_index=index)
                updated = self.action('update', {'revision': film['revision'], 'scenes': [{'index': index, 'confirm_prompt': True}]}, target, summary=True)
                self.assertEqual(updated['next_action']['action'], 'film_run')
                film['next_action'] = updated['next_action']
            run = self.cli('studio_do', film['next_action'], ['--wait', '--summary', '--timeout', '5'])
            self.assertEqual(run['status'], 'completed')
            self.assertEqual(run['next_action']['action'], 'film_select')
            self.assertIsInstance(run['revision'], int)
            if index == 0:
                args = {'kind': 'job', 'job_id': run['job_id'], 'wait': True, 'timeout': 5, 'summary': True}
                body = json.dumps({'name': 'studio_read', 'arguments': args}).encode('utf-8')
                request = urllib.request.Request(connection['url'] + '/api/agent/call', data=body, headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + connection['secret']})
                with urllib.request.urlopen(request, timeout=5) as response:
                    direct = json.load(response)
                self.assertEqual(direct['next_action']['action'], 'film_select')
                self.assertTrue(direct['next_action']['request_id'])
                message = {'jsonrpc': '2.0', 'id': 45, 'method': 'tools/call', 'params': {'name': 'studio_read', 'arguments': args}}
                process = subprocess.Popen([sys.executable, '-B', str(SOURCE / 'agent.py'), '--root', str(self.root), '--mcp'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding='utf-8')
                try:
                    process.stdin.write(json.dumps(message) + '\n'); process.stdin.flush()
                    rpc = json.loads(process.stdout.readline())
                    self.assertEqual(rpc['result']['structuredContent']['next_action']['action'], 'film_select')
                    self.assertTrue(rpc['result']['structuredContent']['next_action']['request_id'])
                finally:
                    process.stdin.close(); process.wait(timeout=10)
                    process.stdout.close(); process.stderr.close()
            film = self.read('film', project_id=target)
            self.assertEqual(film['next_action']['action'], 'film_select')
            self.assertEqual(film['next_action']['payload']['scene_index'], index)
            self.cli('studio_do', film['next_action'], ['--summary'])
            stale = self.cli('studio_read', {'kind': 'job', 'job_id': run['job_id']}, ['--summary'])
            self.assertNotIn('next_action', stale)
        film = self.read('film', project_id=target)
        self.assertEqual(film['next_action']['action'], 'film_export')
        def fake_export(project_id, payload):
            project = self.service.checked(project_id, payload)
            jid, eid = uid(), uid()
            folder = self.service.store.project_dir(project_id) / 'exports'
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'cpu-fixture.mp4').write_bytes(b'CPU-export-fixture-not-a-video')
            project['exports'].append({'id': eid, 'job_id': jid, 'url': f'/media/{project_id}/exports/cpu-fixture.mp4'})
            self.service.store.save(project, 'cpu_fixture_export')
            self.service.jobs[jid] = {'id': jid, 'status': 'completed', 'project_id': project_id, 'kind': 'export', 'export_id': eid, 'created_at': '2026-01-01T00:00:00Z'}
            return {'job_id': jid}
        self.service.export = fake_export
        exported = self.cli('studio_do', film['next_action'], ['--wait', '--summary', '--timeout', '5'])
        self.assertEqual(exported['status'], 'completed')
        self.assertEqual(self.read('film', project_id=target)['next'], 'result')
        delivered = self.read('result', project_id=target)
        self.assertEqual(delivered['bytes'], len(b'CPU-export-fixture-not-a-video'))
        self.assertFalse(delivered['user_accepted'])


if __name__ == '__main__':
    unittest.main()
