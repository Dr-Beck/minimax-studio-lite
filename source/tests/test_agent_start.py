"""Use the published entry points. Only graph construction and the GPU queue are fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

import test_agent_client_integration as integration
from studio import media_inputs
from studio.agent_prompts import MODES, guide, check
from studio.storage import StudioError

SOURCE = integration.SOURCE


class PromptTests(unittest.TestCase):
    def test_examples(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                info = guide(mode)
                checked = check(None, None, dict(mode=mode, seconds=info['example_seconds'], prompt=info['example_prompt']))
                self.assertTrue(checked['ok'], checked['errors'])
                self.assertIn('[Shot 1]', info['template'])

    def test_malformed(self):
        text = guide('t2va')['example_prompt']
        for old, new in (('[Shot 2]', '[Shot 3]'), ('00:02.000', '00:32.000'),
                         ('[Shot 1]', '[Shot 1] At 00:00.000'), ('overall_soundscape:', 'missing:'),
                         ('[Shot 2] At', '[Shot 2]'), ('blue', '{{color}}')):
            with self.subTest(old=old):
                self.assertFalse(check(None, None, dict(prompt=text.replace(old, new)))['ok'])
        for mode in ('i2va', 'l2va', 'fl2va'):
            info = guide(mode)
            bad = info['example_prompt'].split('\n\n', 1)[1]
            report = check(None, None, dict(mode=mode, prompt=bad))
            self.assertIn('alignment', [e['code'] for e in report['errors']])
            if mode != 'i2va':
                self.assertFalse(check(None, None, dict(mode=mode, seconds=5, prompt=info['example_prompt']))['ok'])


class AgentStartTests(unittest.TestCase):
    def setUp(self):
        self.fixture = integration.AgentIntegrationTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.tearDown)
        self.console = self.fixture.server.agent_console
        self.service = self.fixture.service
        self.service.graph_with_alternative = Mock(return_value=({}, {'render_spec': {'generation_profile': {'steps': 8}}}))
        self.service.render = Mock(return_value={'job_id': 'queued_fixture'})
        self.image = SOURCE/'frontend/setup-cat.png'
        root = Path(os.environ.get('STUDIO_TEST_MEDIA_ROOT', SOURCE))
        media = patch.object(media_inputs, 'APP_ROOT', root)
        media.start()
        self.addCleanup(media.stop)
        self.can_import = (root/'runtime/bin/ffmpeg.exe').is_file()
        self.example = self.fixture.cli('studio_start')['choose_one'][1]['example']['arguments']
        self.example['payload']['path'] = str(self.image)

    def mcp(self, method, params):
        request = dict(jsonrpc='2.0', id=12, method=method, params=params)
        run = subprocess.run([sys.executable,'-B',str(SOURCE/'agent.py'),'--root',str(self.fixture.root),'--mcp'],
                             input=json.dumps(request)+'\n',text=True,encoding='utf8',capture_output=True,timeout=25)
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout.splitlines()[0])['result']

    def test_both_paths_and_prompt_tool(self):
        tools = self.mcp('tools/list', {})['tools']
        self.assertEqual(tools[0]['name'], 'studio_start')
        self.assertIn('studio_prompt_check', [t['name'] for t in tools])
        start = self.mcp('tools/call', dict(name='studio_start', arguments={}))['structuredContent']
        self.assertEqual(len(start['choose_one']), 2)
        self.assertIn('renderFromImage', start['choose_one'][0]['example_mjs'])
        self.assertEqual(self.fixture.cli('studio_catalog', {'topic':'start'})['schema'], 'studio.start.v1')
        self.assertIn('studio_start', self.fixture.cli('studio_catalog', {'topic':'quick'})['start'])
        self.assertEqual(self.fixture.cli('studio_catalog', {'topic':'action','name':'render_from_image'})['example']['tool'], 'studio_do')
        self.assertTrue(self.console.call('studio_do',dict(action='prompt_check',request_id='lint',
                        payload=dict(mode='audio',prompt=guide('audio')['example_prompt'])))['ok'])
        for mode in MODES:
            entry = self.console.catalog('prompt', mode)
            self.assertTrue(self.console.call('studio_prompt_check', {'prompt':entry['example_prompt'],'mode':mode})['ok'])
        report = self.mcp('tools/call', dict(name='studio_prompt_check', arguments={'prompt':'x'}))['structuredContent']
        self.assertFalse(report['ok'])
        self.service.render.assert_not_called()

    def test_missing_and_conflict(self):
        project = self.fixture.action('create', {'recipe':'image_video'})
        self.assertNotIn('planned_scene_configs', project)
        self.assertIn('scenes', project['generation_review'])
        args = dict(project_id=project['id'], action='approve_plan', request_id='missing', payload={'revision':project['revision']})
        with self.assertRaises(StudioError) as err:
            self.console.call('studio_do', args)
        self.assertEqual(err.exception.details['missing'], ['plan','scenes[0].description'])
        with self.assertRaises(StudioError) as conflict:
            self.console.call('studio_do', dict(args,request_id='conflict',payload={'revision':-1}))
        self.assertEqual(conflict.exception.details['supplied_revision'], -1)
        self.assertEqual(conflict.exception.details['current_revision'], project['revision'])

    def test_plan_and_revision(self):
        for recipe in ('image_video','keyframes','text_video'):
            for count in (1, 2):
                project = self.console.dispatch('create', None, dict(recipe=recipe,scene_count=count))
                pid = project['id']
                current = self.console.dispatch('update', pid, {'revision':project['revision'],
                     'scenes':[{'index':0,'description':'Первая сцена'}]})
                expected = 'Первая сцена' if count == 1 and recipe != 'text_video' else ''
                self.assertEqual(current['plan'],expected)
                edited = self.console.dispatch('update', pid, {'revision':current['revision'],'plan':'Авторский план'})
                revised = self.console.dispatch('update', pid, {'revision':edited['revision'],
                     'scenes':[{'index':0,'description':'Другая сцена'}]})
                self.assertEqual(revised['plan'],'Авторский план')

    def test_mcp_prepare_and_cli_run(self):
        if not self.can_import:
            self.skipTest('Needs Studio FFmpeg')
        rpc = self.mcp('tools/call', dict(name='studio_do',arguments=self.example))
        self.assertFalse(rpc['isError'], rpc)
        draft = rpc['structuredContent']
        self.assertFalse(draft['render_started'])
        self.service.render.assert_not_called()
        self.assertEqual(draft['frame_geometry']['crop'], {'x':0, 'y':91/416, 'w':1, 'h':234/416})
        pid = draft['project_id']
        stored = self.service.store.get(pid)
        self.assertTrue(stored['plan_approved'])
        self.assertEqual(stored['plan'], self.example['payload']['prompt'])
        valid = self.fixture.cli('studio_prompt_check', dict(project_id=pid,prompt=stored['scenes'][0]['prompt']))
        self.assertTrue(valid['ok'], valid)
        self.assertEqual(self.service.store.get(pid)['revision'], stored['revision'])
        result = self.fixture.cli('studio_do', draft['next_action'])
        self.assertEqual(result['job_id'], 'queued_fixture')
        self.service.render.assert_called_once()

    def test_one_call_and_retries(self):
        if not self.can_import:
            self.skipTest('Needs Studio FFmpeg')
        data = self.example
        data['payload'].pop('prepare_only')
        result = self.fixture.cli('studio_do', data)
        self.assertTrue(result['render_started'])
        self.assertEqual(result['job_id'], 'queued_fixture')
        self.assertEqual(self.console.call('studio_do',data), result)
        data['payload']['seconds'] = 5
        with self.assertRaises(StudioError) as err:
            self.console.call('studio_do',data)
        self.assertEqual(err.exception.status,409)
        self.service.render.assert_called_once()

    def test_sdk_to_cli(self):
        if not self.can_import:
            self.skipTest('Needs Studio FFmpeg')
        import shutil
        if not shutil.which('node'):
            self.skipTest('Needs Node')
        # Run the SDK and CLI from one isolated installation, with its own local server.
        root = self.fixture.root
        shutil.copyfile(SOURCE/'agent.py',root/'agent.py')
        shutil.copytree(SOURCE/'studio',root/'studio',ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(SOURCE/'integrations/studio-sdk',root/'integrations/studio-sdk')
        script = """
import assert from 'node:assert/strict';
import {createStudio,createCliTransport} from './integrations/studio-sdk/index.mjs';
const studio=createStudio(createCliTransport({python:process.argv[1]}));
const guide=await studio.start();
assert.ok(guide.choose_one[0].installed);
const ready=guide.choose_one[0].image_json;
assert.equal(ready.prepare_only,true);
assert.equal((await studio.promptCheck({mode:'i2va',prompt:'[Shot 1] Missing sections.'})).ok,false);
const snippet=guide.choose_one[0].example_mjs
    .replace('createCliTransport()', 'createCliTransport({python:process.argv[1]})')
    .replace('await studio.open();','')
    .replace('C:/Videos/frame.png',JSON.stringify(process.argv[2]).slice(1,-1))
    .replace('console.log(result);','export default result;');
const {default:draft}=await import('data:text/javascript;charset=utf-8,'+encodeURIComponent(snippet));
assert.equal(draft.next_action.action,'run');
const form=await studio.promptTemplate('i2va');
const frame={path:process.argv[2],frame_fit:'crop'};
const both=await studio.film.prepare({recipe:'keyframes',aspect_ratio:'16:9',requestId:'sdk_both',
  references:[{...frame,purpose:'first_frame'},{...frame,purpose:'last_frame'}],
  scenes:[{description:'A kitten waves.',prompt:(await studio.promptTemplate('fl2va')).example_prompt}],approvePlan:true});
assert.equal(both.inputs[0].h3_mode,'fl2va');
const prepared=await studio.film.prepare({recipe:'image_video',aspect_ratio:'16:9',requestId:'sdk_image',
  references:[{...frame,purpose:'first_frame'}],
  scenes:[{description:'A kitten waves.',prompt:form.example_prompt}],approvePlan:true});
assert.equal(prepared.inputs[0].h3_mode,'i2va');
assert.equal(prepared.project.plan,'A kitten waves.');
const checked=await studio.promptCheck({prompt:form.example_prompt,project_id:prepared.projectId});
assert.equal(checked.ok,true);
const options={...guide.choose_one[1].example.arguments.payload,...frame,requestId:'sdk_one',prepare_only:false};
const a=await studio.renderFromImage(options);
assert.equal(a.job_id,'queued_fixture');
assert.deepEqual(a,await studio.renderFromImage(options));
const b=await studio.renderFromImage({...options,prepare_only:true,requestId:'sdk_draft'});
assert.equal(b.render_started,false);
assert.equal((await studio.runPrepared(b.next_action)).job_id,'queued_fixture');
"""
        env = dict(os.environ, PYTHONPATH=str(SOURCE))
        subprocess.run(['node','--input-type=module','-e',script,sys.executable,str(self.image)],
                       cwd=root,env=env,check=True,timeout=60)
        self.assertEqual(self.service.render.call_count,2)

    def test_failed_call_does_not_duplicate_project(self):
        if not self.can_import:
            self.skipTest('Needs Studio FFmpeg')
        self.example['payload']['frame_fit'] = 'reject'
        ids = []
        for _ in range(2):
            with self.assertRaises(StudioError) as err:
                self.console.call('studio_do',self.example)
            ids.append(err.exception.details['project_id'])
        self.assertEqual(ids[0], ids[1])
        self.service.render.assert_not_called()
