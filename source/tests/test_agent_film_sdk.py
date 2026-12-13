"""Exercise the real JS SDK -> CLI -> HTTP -> film service with CPU fixtures.

Run under scripts/run_qa.py; no engine, GPU, or working Studio is used.
"""
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_agent_client_integration as integration
from studio.storage import uid

SOURCE = integration.SOURCE


SCRIPT = r'''
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
const [sdkPath, root, python] = process.argv.slice(2);
const {createStudio, createCliTransport} = await import(pathToFileURL(sdkPath));
const studio = createStudio(createCliTransport({root, python}));
const prompt = 'integrated_multimodal_description: [Shot 1] Clouds move slowly.\n\noverall_soundscape: Wind.\n\nnon_diegetic_music: N/A';
const params = {requestId:'film_prepare_e2e', plan:'Two scenes of clouds', approvePlan:true,
  resolution_mp:0.6, scenes:[
    {description:'Clouds at dawn', prompt, duration:5, steps:6},
    {description:'Clouds at dusk', prompt, duration:5, steps:6}
  ]};
const prepared = await studio.film.prepare(params);
assert.ok(prepared.projectId);
const preparedAgain = await studio.film.prepare(params);
assert.equal(preparedAgain.projectId, prepared.projectId);
const auth = await studio.film.authorize({projectId:prepared.projectId, revision:prepared.revision,
  targetSeconds:10, userInstruction:'Create the full film of two five-second scenes.', requestId:'film_auth_e2e'});
assert.ok(auth.authorization_id);
const args = {projectId:prepared.projectId, authorizationId:auth.authorization_id,
  requestId:'film_run_e2e', selection:'current', confirmPrompts:true, timeout:30};
const result = await studio.film.run(args);
assert.equal(result.status, 'completed', JSON.stringify(result));
const replay = await studio.film.run(args);
assert.equal(replay.status, 'completed', JSON.stringify(replay));
console.log(JSON.stringify({projectId:prepared.projectId, result, replay}));
'''


class FilmSdkIntegrationTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for the real SDK integration test')
    def test_prepare_authorize_run_and_replay_through_cli(self):
        fixture = integration.AgentIntegrationTests('test_owner_workflow_and_event_wait')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        root, service = fixture.root, fixture.service
        shutil.copyfile(SOURCE / 'agent.py', root / 'agent.py')
        fixture.server.agent_console.prepare = Mock(return_value={})
        renders, exports = [], []

        def fake_render(project_id, index, payload):
            project = service.checked(project_id, payload)
            tid, jid = uid(), uid()
            renders.append((project_id, index, tid))
            project['scenes'][index]['takes'].append(
                {'id': tid, 'status': 'completed', 'stale': False, 'config': {'continuity': 'none'}})
            service.store.save(project, 'cpu_fixture_take')
            service.jobs[jid] = {'id': jid, 'status': 'completed', 'take_id': tid,
                'project_id': project_id, 'owned': True, 'created_at': '2026-01-01T00:00:00Z'}
            folder = service.store.project_dir(project_id) / 'takes' / tid
            folder.mkdir(parents=True)
            (folder / 'video.mp4').write_bytes(b'CPU-fixture-not-a-video')
            return {'job_id': jid}

        def fake_export(project_id, payload):
            project = service.checked(project_id, payload)
            jid, eid = uid(), uid()
            exports.append((project_id, eid))
            folder = service.store.project_dir(project_id) / 'exports'
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'cpu-fixture.mp4').write_bytes(b'CPU-export-fixture-not-a-video')
            project['exports'].append({'id': eid, 'job_id': jid,
                'url': f'/media/{project_id}/exports/cpu-fixture.mp4'})
            service.store.save(project, 'cpu_fixture_export')
            service.jobs[jid] = {'id': jid, 'status': 'completed', 'project_id': project_id,
                'kind': 'export', 'export_id': eid, 'created_at': '2026-01-01T00:00:00Z'}
            return {'job_id': jid}

        service.render, service.export = fake_render, fake_export
        fixture.cli('studio_catalog', {'topic': 'workflow'})
        script = root / 'film-sdk-test.mjs'
        script.write_text(SCRIPT, encoding='utf-8')
        env = os.environ.copy()
        env['PYTHONPATH'] = str(SOURCE) + os.pathsep + env.get('PYTHONPATH', '')
        env['PYTHONUTF8'] = '1'
        run = subprocess.run([shutil.which('node'), str(script),
            str(SOURCE / 'integrations/studio-sdk/index.mjs'), str(root), sys.executable],
            text=True, encoding='utf-8', capture_output=True, timeout=120, env=env)
        self.assertEqual(run.returncode, 0, (run.stdout, run.stderr))
        result = json.loads(run.stdout.strip().splitlines()[-1])
        pid = result['projectId']
        self.assertEqual([(p, i) for p, i, _ in renders], [(pid, 0), (pid, 1)])
        self.assertEqual(len(exports), 1)
        project = fixture.read('project', project_id=pid)
        self.assertEqual(len(project['scenes']), 2)
        self.assertEqual([len(s['takes']) for s in project['scenes']], [1, 1])
        self.assertEqual([s['accepted_take_id'] for s in project['scenes']], [r[2] for r in renders])
        self.assertEqual(len(project['exports']), 1)
        delivered = fixture.read('result', project_id=pid)
        self.assertFalse(delivered['user_accepted'])
        self.assertEqual(delivered['bytes'], len(b'CPU-export-fixture-not-a-video'))


RETAKE_SCRIPT = r'''
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
const [sdkPath, root, python] = process.argv.slice(2);
const {createStudio, createCliTransport} = await import(pathToFileURL(sdkPath));
const transport = createCliTransport({root, python});
let replayed = false;
const studio = createStudio(async (name, args) => {
  const result = await transport(name, args);
  if (name === 'studio_do' && args.action === 'film_retake') {
    const again = await transport(name, args);
    assert.equal(again.job_id, result.job_id);
    replayed = true;
  }
  return result;
});
const prompt = 'integrated_multimodal_description: [Shot 1] Clouds move slowly.\n\noverall_soundscape: Wind.\n\nnon_diegetic_music: N/A';
const revised = 'integrated_multimodal_description: [Shot 1] Clouds move swiftly.\n\noverall_soundscape: Wind.\n\nnon_diegetic_music: N/A';
const prepared = await studio.film.prepare({requestId:'retake_prepare',plan:'One scene of clouds',approvePlan:true,
  seed:42,seed_mode:'fixed',scenes:[{description:'Clouds at dawn',prompt,duration:5,steps:6}]});
const auth = await studio.film.authorize({projectId:prepared.projectId,revision:prepared.revision,
  targetSeconds:5,userInstruction:'Create a five second film.',requestId:'retake_auth'});
const reviewed = [];
const args = {projectId:prepared.projectId,authorizationId:auth.authorization_id,requestId:'retake_run',
  selection:'review',confirmPrompts:true,maxRetakes:1,timeout:30,reviewTake: async review => {
    reviewed.push(review.takeId);
    return reviewed.length === 1
      ? {sceneIndex:review.sceneIndex,takeId:review.takeId,decision:'retake',reason:'Movement is too slow',prompt:revised}
      : {sceneIndex:review.sceneIndex,takeId:review.takeId,decision:'accept'};
  }};
const result = await studio.film.run(args);
assert.equal(result.status,'completed',JSON.stringify(result));
assert.equal(reviewed.length,2);
assert.notEqual(reviewed[0],reviewed[1]);
assert.ok(replayed);
const repeated = await studio.film.run(args);
assert.equal(repeated.status,'completed',JSON.stringify(repeated));
console.log(JSON.stringify({projectId:prepared.projectId,reviewed}));
'''

REVIEW_SCRIPT = r'''
import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
const [sdkPath, root, python] = process.argv.slice(2);
const {createStudio, createCliTransport} = await import(pathToFileURL(sdkPath));
const studio = createStudio(createCliTransport({root, python}));
const prompt = 'integrated_multimodal_description: [Shot 1] Clouds move slowly.\n\noverall_soundscape: Wind.\n\nnon_diegetic_music: N/A';
const prepared = await studio.film.prepare({requestId:'review_prepare', plan:'Two scenes of clouds', approvePlan:true,
  resolution_mp:0.6, scenes:[{description:'Dawn',prompt,duration:5,steps:6},{description:'Dusk',prompt,duration:5,steps:6}]});
const auth = await studio.film.authorize({projectId:prepared.projectId, revision:prepared.revision,
  targetSeconds:10, userInstruction:'Create a two scene film.',requestId:'review_auth'});
const progress=[];
const args={projectId:prepared.projectId, authorizationId:auth.authorization_id, requestId:'review_run',
  selection:'review',confirmPrompts:true,timeout:30,onProgress:p=>progress.push(p)};
const first=await studio.film.run(args);
assert.equal(first.status,'needs_input',JSON.stringify(first));
assert.equal(first.review.sceneIndex,0);
assert.ok(first.review.outputPath.endsWith('.mp4'));
assert.equal(first.review.result.take_id,first.review.takeId);
const foreign=await studio.film.run({...args,reviewDecision:{sceneIndex:0,takeId:'foreign_take',decision:'accept'}});
assert.equal(foreign.status,'needs_input');
assert.equal(foreign.review.takeId,first.review.takeId);
const rejected=await studio.film.run({...args,reviewDecision:{sceneIndex:0,takeId:first.review.takeId,decision:'reject',reason:'Change shot'}});
assert.equal(rejected.status,'needs_input');
assert.equal(rejected.reviewDecision.reason,'Change shot');
const second=await studio.film.run({...args,reviewDecision:{sceneIndex:0,takeId:first.review.takeId,decision:'accept'}});
assert.equal(second.status,'needs_input',JSON.stringify(second));
assert.equal(second.review.sceneIndex,1);
assert.notEqual(second.review.takeId,first.review.takeId);
const finished=await studio.film.run({...args,reviewDecision:{sceneIndex:1,takeId:second.review.takeId,decision:'accept'}});
assert.equal(finished.status,'completed',JSON.stringify(finished));
assert.ok(finished.warnings.some(w=>w.message.includes('FaceRefine')));
assert.ok(progress.some(p=>p.message?.includes('FaceRefine')));
console.log(JSON.stringify({projectId:prepared.projectId,first,second,finished}));
'''


class FilmSdkReviewIntegrationTests(unittest.TestCase):
    def test_native_render_resolves_random_seed_from_payload(self):
        fixture = integration.AgentIntegrationTests('test_owner_workflow_and_event_wait')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        service = fixture.service
        project = fixture.server.agent_console.dispatch('create', None, {'recipe': 'text_video', 'scene_count': 1, 'scene_duration': 5, 'seed': 42, 'seed_mode': 'fixed'})
        pid = project['id']
        project = service.store.update(pid, {'revision': project['revision'], 'scenes': [{'index': 0, 'prompt': 'Clouds move.'}]})
        service.graph_with_alternative = Mock(return_value=({}, {}))
        service.launch = Mock(return_value={'job_id': 'fixture'})
        with patch('studio.h3_terms.require'):
            service.render(pid, 0, {'revision': project['revision'], 'seed_mode': 'random'})
        scene = service.launch.call_args.args[0]['scenes'][0]
        self.assertNotEqual(scene['seed'], 42)
        self.assertEqual(scene['seed_mode'], 'random')
        self.assertEqual(scene['takes'][0]['seed'], scene['seed'])

    def test_native_render_uses_new_seeds_after_persisted_failures(self):
        fixture = integration.AgentIntegrationTests('test_owner_workflow_and_event_wait')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        service = fixture.service
        project = fixture.server.agent_console.dispatch('create', None, {'recipe': 'text_video', 'scene_count': 1, 'scene_duration': 5, 'seed': 42, 'seed_mode': 'fixed'})
        pid = project['id']
        project = service.store.update(pid, {'revision': project['revision'], 'scenes': [{'index': 0, 'prompt': 'Clouds move.'}]})
        project['scenes'][0]['takes'].append({'id': 'failed1', 'status': 'failed', 'seed': 42, 'prompt': 'Clouds move.'})
        service.store.save(project, 'fixture_failed')
        service.graph_with_alternative = Mock(return_value=({}, {}))
        service.launch = Mock(return_value={'job_id': 'fixture'})
        with patch('studio.h3_terms.require'), patch('studio.seed_options.secrets.randbelow', return_value=42):
            project = service.store.get(pid)
            service.render(pid, 0, {'revision': project['revision']})
            dispatched = service.launch.call_args.args[0]
            self.assertEqual(dispatched['scenes'][0]['takes'][-1]['seed'], 43)
            dispatched['scenes'][0]['takes'][-1]['status'] = 'failed'
            service.store.save(dispatched, 'fixture_failed_again')
            project = service.store.get(pid)  # Reload persisted data, as on restart.
            service.render(pid, 0, {'revision': project['revision']})
            new_take = service.launch.call_args.args[0]['scenes'][0]['takes'][-1]
            self.assertEqual(new_take['seed'], 44)
            self.assertEqual(new_take['status'], 'queued')

    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for the real SDK integration test')
    def test_review_callback_retake_replay_select_export(self):
        fixture = integration.AgentIntegrationTests('test_owner_workflow_and_event_wait')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        root, service = fixture.root, fixture.service
        shutil.copyfile(SOURCE / 'agent.py', root / 'agent.py')
        fixture.server.agent_console.prepare = Mock(return_value={})
        renders, exports = [], []

        def fake_render(project_id, index, payload):
            from studio.seed_options import resolve_video_attempt
            project = service.checked(project_id, payload)
            scene = project['scenes'][index]
            if renders:
                self.assertNotEqual((scene.get('intent_review') or {}).get('status'), 'conflict')
            if 'seed_mode' in payload:
                scene['seed_mode'] = payload['seed_mode']
            resolve_video_attempt(scene, retake=payload.get('retake') is True)  # Same as Service.render.
            tid, jid = uid(), uid()
            renders.append((project_id, tid, scene['seed'], scene['prompt']))
            scene['takes'].append({'id': tid, 'status': 'completed', 'stale': False,
                                   'seed': scene['seed'], 'prompt': scene['prompt'],
                                   'config': {'continuity': 'none'}})
            if len(renders) == 1:
                scene['intent_review'] = {'status': 'conflict', 'message': 'Review the failed take'}
            service.store.save(project, 'cpu_fixture_retake')
            service.jobs[jid] = {'id': jid, 'status': 'completed', 'take_id': tid,
                'project_id': project_id, 'owned': True, 'created_at': '2026-01-01T00:00:00Z'}
            folder = service.store.project_dir(project_id) / 'takes' / tid
            folder.mkdir(parents=True)
            (folder / 'video.mp4').write_bytes(b'CPU-fixture-not-a-video')
            return {'job_id': jid}

        def fake_export(project_id, payload):
            project = service.checked(project_id, payload)
            jid, eid = uid(), uid()
            exports.append(eid)
            folder = service.store.project_dir(project_id) / 'exports'
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'cpu-fixture.mp4').write_bytes(b'CPU-export-fixture-not-a-video')
            project['exports'].append({'id': eid, 'job_id': jid,
                                       'url': f'/media/{project_id}/exports/cpu-fixture.mp4'})
            service.store.save(project, 'cpu_fixture_retake_export')
            service.jobs[jid] = {'id': jid, 'status': 'completed', 'project_id': project_id,
                'kind': 'export', 'export_id': eid, 'created_at': '2026-01-01T00:00:00Z'}
            return {'job_id': jid}

        service.render, service.export = fake_render, fake_export
        fixture.cli('studio_catalog', {'topic': 'workflow'})
        script = root / 'film-sdk-retake-test.mjs'
        script.write_text(RETAKE_SCRIPT, encoding='utf-8')
        env = os.environ.copy()
        env['PYTHONPATH'] = str(SOURCE) + os.pathsep + env.get('PYTHONPATH', '')
        env['PYTHONUTF8'] = '1'
        run = subprocess.run([shutil.which('node'), str(script),
            str(SOURCE / 'integrations/studio-sdk/index.mjs'), str(root), sys.executable],
            text=True, encoding='utf-8', capture_output=True, timeout=120, env=env)
        self.assertEqual(run.returncode, 0, (run.stdout, run.stderr))
        result = json.loads(run.stdout.strip().splitlines()[-1])
        self.assertEqual(len(renders), 2)
        self.assertEqual(len(exports), 1)
        self.assertNotEqual(renders[0][2], renders[1][2])
        self.assertNotEqual(renders[0][3], renders[1][3])
        project = fixture.read('project', project_id=result['projectId'])
        takes = project['scenes'][0]['takes']
        self.assertEqual([take['id'] for take in takes], [r[1] for r in renders])
        self.assertEqual([take['seed'] for take in takes], [r[2] for r in renders])
        self.assertEqual([take['prompt'] for take in takes], [r[3] for r in renders])
        self.assertEqual(project['scenes'][0]['accepted_take_id'], renders[1][1])
        self.assertEqual(sum(row.get('id') == exports[0] for row in project['exports']), 1)

    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for the real SDK integration test')
    def test_review_pauses_rejects_foreign_and_resumes_two_scenes(self):
        fixture = integration.AgentIntegrationTests('test_owner_workflow_and_event_wait')
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        root, service = fixture.root, fixture.service
        shutil.copyfile(SOURCE / 'agent.py', root / 'agent.py')
        fixture.server.agent_console.prepare = Mock(return_value={})
        renders, exports = [], []

        def fake_render(project_id, index, payload):
            project = service.checked(project_id, payload)
            tid, jid = uid(), uid()
            renders.append((project_id, index, tid))
            project['scenes'][index]['takes'].append(
                {'id': tid, 'status': 'completed', 'stale': False, 'config': {'continuity': 'none'}})
            service.store.save(project, 'cpu_fixture_review_take')
            service.jobs[jid] = {'id': jid, 'status': 'completed', 'take_id': tid,
                'project_id': project_id, 'owned': True, 'created_at': '2026-01-01T00:00:00Z'}
            folder = service.store.project_dir(project_id) / 'takes' / tid
            folder.mkdir(parents=True)
            (folder / 'video.mp4').write_bytes(b'CPU-fixture-not-a-video')
            return {'job_id': jid}

        def fake_export(project_id, payload):
            project = service.checked(project_id, payload)
            jid, eid = uid(), uid()
            exports.append((project_id, eid))
            folder = service.store.project_dir(project_id) / 'exports'
            folder.mkdir(parents=True, exist_ok=True)
            (folder / 'cpu-fixture.mp4').write_bytes(b'CPU-export-fixture-not-a-video')
            project['exports'].append({'id': eid, 'job_id': jid,
                'url': f'/media/{project_id}/exports/cpu-fixture.mp4'})
            service.store.save(project, 'cpu_fixture_review_export')
            service.jobs[jid] = {'id': jid, 'status': 'completed', 'project_id': project_id,
                'kind': 'export', 'export_id': eid, 'message': 'FaceRefine skipped: no face detected',
                'created_at': '2026-01-01T00:00:00Z'}
            return {'job_id': jid}

        service.render, service.export = fake_render, fake_export
        fixture.cli('studio_catalog', {'topic': 'workflow'})
        script = root / 'film-sdk-review-test.mjs'
        script.write_text(REVIEW_SCRIPT, encoding='utf-8')
        env = os.environ.copy()
        env['PYTHONPATH'] = str(SOURCE) + os.pathsep + env.get('PYTHONPATH', '')
        env['PYTHONUTF8'] = '1'
        run = subprocess.run([shutil.which('node'), str(script),
            str(SOURCE / 'integrations/studio-sdk/index.mjs'), str(root), sys.executable],
            text=True, encoding='utf-8', capture_output=True, timeout=120, env=env)
        self.assertEqual(run.returncode, 0, (run.stdout, run.stderr))
        result = json.loads(run.stdout.strip().splitlines()[-1])
        pid = result['projectId']
        self.assertEqual([(p, i) for p, i, _ in renders], [(pid, 0), (pid, 1)])
        self.assertEqual(len(exports), 1)
        project = fixture.read('project', project_id=pid)
        self.assertEqual([s['accepted_take_id'] for s in project['scenes']], [r[2] for r in renders])
        self.assertFalse(fixture.read('result', project_id=pid)['user_accepted'])


if __name__ == '__main__':
    unittest.main()
