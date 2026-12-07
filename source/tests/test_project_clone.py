import copy
import tempfile
import sys
import shutil
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.project_clone import clone
from studio.storage import Store, StudioError
from studio.service import Service
from studio.agent_console import AgentConsole


class TestService:
    checked = Service.checked
    approve = Service.approve
    def __init__(self, store):
        self.store = store
        self.jobs = {}
    def project(self, pid):
        return self.store.get(pid)


class TestConsole:
    validate_inputs = AgentConsole.validate_inputs
    def __init__(self, service):
        self.service = service


class CloneTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))
        self.service = TestService(self.store)
        self.project = self.store.create({'title': 'Source', 'scene_count': 2})
        self.project['plan'] = 'Exact plan'
        for scene in self.project['scenes']:
            scene.update(description='Exact description', prompt='Exact prompt')
        self.project = self.store.save(self.project, 'user_edit')

    def tearDown(self):
        self.tmp.cleanup()

    def test_copy_and_retry(self):
        p = self.project
        folder = self.store.project_dir(p['id']) / 'assets'
        folder.mkdir()
        (folder / 'abc.png').write_bytes(b'image')
        p['references'] = [{'id': 'abc', 'kind': 'image', 'filename': 'abc.png',
                            'url': '/media/' + p['id'] + '/assets/abc.png',
                            'motion_scene_id': p['scenes'][1]['id']}]
        p['scenes'][0]['takes'] = [{'id': 'old', 'status': 'completed'}]
        p['scenes'][0]['accepted_take_id'] = 'old'
        p = self.store.save(p, 'test')
        before = copy.deepcopy(p)
        payload = {'revision': p['revision'], 'steps': 30, 'resolution_mp': 1.0}
        result = clone(self.service, p['id'], payload, request_id='request1')
        self.assertEqual(result, clone(self.service, p['id'], payload, request_id='request1'))
        new = self.store.get(result['project_id'])
        self.assertEqual(self.store.get(p['id']), before)
        self.assertEqual(new['plan'], p['plan'])
        self.assertEqual(new['scenes'][0]['prompt'], 'Exact prompt')
        self.assertEqual(new['scenes'][0]['steps'], 30)
        self.assertEqual(new['scenes'][0]['takes'], [])
        self.assertIsNone(new['scenes'][0]['accepted_take_id'])
        self.assertEqual(new['references'][0]['motion_scene_id'], new['scenes'][1]['id'])
        self.assertEqual((self.store.project_dir(new['id']) / 'assets' / 'abc.png').read_bytes(), b'image')
        with self.assertRaises(StudioError):
            clone(self.service, p['id'], {**payload, 'steps': 31}, request_id='request1')
        shutil.rmtree(self.store.project_dir(p['id']))
        self.assertEqual((self.store.project_dir(new['id']) / 'assets' / 'abc.png').read_bytes(), b'image')

    def test_authorize_and_stale_prompt(self):
        p = self.project
        p['scenes'][0]['prompt_stale'] = True
        p = self.store.save(p, 'test')
        data = {'revision': p['revision'], 'authorize': {'target_seconds': 20, 'user_instruction': 'Create the whole film'}}
        result = clone(self.service, p['id'], data, console=TestConsole(self.service), request_id='film1')
        project = self.store.get(result['project_id'])
        self.assertTrue(project['plan_approved'])
        self.assertTrue(result['authorized'])
        self.assertEqual(result['next_action']['tool'], 'studio_read')
        self.assertEqual(result['next_action']['arguments']['kind'], 'inputs')
        self.assertEqual(result['prompt_states'][0], 'stale')
        self.assertFalse(project['scenes'][0]['takes'])
        self.assertEqual(result, clone(self.service, p['id'], data, console=TestConsole(self.service), request_id='film1'))

    def test_failure_does_not_publish(self):
        p = self.project
        p['references'] = [{'id': 'abc', 'kind': 'image', 'filename': 'abc.png'}]
        p = self.store.save(p, 'test')
        with self.assertRaises(StudioError):
            clone(self.service, p['id'], {'revision': p['revision']})
        self.assertEqual(len(self.store.list()), 1)

    def test_input_library_file_is_copied(self):
        p = self.project
        (self.store.root / 'Input' / 'shared.png').write_bytes(b'shared')
        (self.store.data/'input-library').mkdir(parents=True)
        (self.store.data/'input-library'/'shared.jpg').write_bytes(b'preview')
        p['references'] = [{'id': 'abc', 'kind': 'image', 'filename': 'abc.png', 'input_path': 'shared.png', 'input_id':'shared', 'preview_url':'/api/input/shared/preview',
                            'url': '/media/' + p['id'] + '/assets/abc.png'}]
        p = self.store.save(p, 'test')
        result = clone(self.service, p['id'], {'revision': p['revision']})
        copy_project = self.store.get(result['project_id'])
        (self.store.root / 'Input' / 'shared.png').unlink()
        from studio.media_inputs import asset_path
        self.assertEqual(asset_path(self.store, copy_project['id'], copy_project['references'][0]).read_bytes(), b'shared')
        self.assertEqual(copy_project['references'][0]['preview_url'], '/media/'+copy_project['id']+'/assets/abc-preview.jpg')
        self.assertEqual((self.store.project_dir(copy_project['id'])/'assets'/'abc-preview.jpg').read_bytes(), b'preview')

    def test_change_aspect_keeps_source_and_material(self):
        p = self.project
        folder = self.store.project_dir(p['id']) / 'assets'; folder.mkdir()
        (folder / 'abc.png').write_bytes(b'frame')
        p['scenes'][0]['media'] = {'first_frame': {'id':'abc', 'kind':'image', 'filename':'abc.png'}}
        p = self.store.save(p, 'test')
        result = clone(self.service, p['id'], {'revision':p['revision'], 'aspect_ratio':'9:16'})
        cloned = self.store.get(result['project_id'])
        self.assertEqual(cloned['aspect_ratio'], '9:16')
        self.assertEqual(self.store.get(p['id'])['aspect_ratio'], '16:9')
        self.assertEqual(cloned['scenes'][0]['prompt'], p['scenes'][0]['prompt'])
        self.assertEqual(result['prompt_states'][0], 'stale')
        self.assertEqual((self.store.project_dir(cloned['id'])/'assets'/'abc.png').read_bytes(), b'frame')

    def test_active_original_can_be_copied(self):
        p = self.project
        p['active_job_id'] = 'active_job'
        p = self.store.save(p, 'test')
        before = copy.deepcopy(p)
        result = clone(self.service, p['id'], {'revision':p['revision']})
        self.assertIsNone(self.store.get(result['project_id'])['active_job_id'])
        self.assertEqual(self.store.get(p['id']), before)

    def test_refmod_settings_and_scene_memory_mapping(self):
        p = self.project
        cast = [{'id':'character1', 'name':'Hero', 'role':'lead', 'clothing':'coat', 'description':'portrait',
                 'kind':'image', 'tokens':100, 'sha256':'a'*64}]
        p.update(refmod_cast=copy.deepcopy(cast), motion_exact_aspect='16:9', _agent_source_aspect=True,
                 experts={'cinema':'chosen'}, expert_settings={'tone':'quiet'})
        p['scenes'][0]['refmods']=copy.deepcopy(cast)
        p['scenes'][1]['refmods']=copy.deepcopy(cast)
        p['scenes'][1]['memory_source']=p['scenes'][0]['id']
        p['scenes'][1]['scene_memory']={'sources':[{'scene_id':p['scenes'][0]['id'],'take_id':'old_take'}]}
        p['scenes'][1]['seed']=123456
        p=self.store.save(p,'test')
        result=clone(self.service,p['id'],{'revision':p['revision']})
        clone_project=self.store.get(result['project_id'])
        self.assertEqual(clone_project['motion_exact_aspect'],'16:9')
        self.assertTrue(clone_project['_agent_source_aspect'])
        self.assertEqual(clone_project['expert_settings'],p['expert_settings'])
        self.assertEqual(clone_project['scenes'][1]['seed'],123456)
        self.assertEqual(clone_project['scenes'][1]['memory_source'],clone_project['scenes'][0]['id'])
        self.assertNotIn('scene_memory',clone_project['scenes'][1])
        self.assertEqual(clone_project['refmod_cast'],cast)
        clone_project['scenes'][0]['refmods'][0]['role']='other'
        self.store.save(clone_project,'test')
        self.assertEqual(self.store.get(p['id'])['scenes'][0]['refmods'][0]['role'],'lead')

    def test_authorize_requires_instruction(self):
        p=self.project
        for instruction in ('', '  ', None):
            with self.assertRaises(StudioError):
                clone(self.service,p['id'],{'revision':p['revision'], 'authorize':{'target_seconds':20,'user_instruction':instruction}},console=TestConsole(self.service))
        self.assertEqual(len(self.store.list()),1)


if __name__ == '__main__':
    unittest.main()
