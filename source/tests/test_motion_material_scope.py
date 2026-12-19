import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio.media_inputs import input_contract, upload_asset
from studio.storage import Store, StudioError


class MotionMaterialScopeTest(unittest.TestCase):
    def test_local_attachment_role_edit_and_removal_leave_other_prompts_ready(self):
        from studio.prompt_state import bind, state, fingerprint
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder))
            p = store.create({'scene_count': 3, 'scene_duration': 5})
            pid = p['id']
            for i, scene in enumerate(p['scenes']):
                scene['prompt'] = 'original ' + str(i)
                bind(p, i, 'manual')
            p['scenes'][0]['prompt_binding'].update(version=2, fingerprint=fingerprint(p, 0, scoped=False))
            p['scenes'][2]['prompt_stale'] = True
            p = store.save(p, 'fixture')
            row = {'id':'image-fixture','filename':'image-fixture.png','name':'image.png',
                   'kind':'image','width':64,'height':64,'duration':0,'size':13,'sha256':'0'*64}
            with patch('studio.media_inputs.import_asset', return_value=row):
                asset = upload_asset(store, pid, p['revision'], b'image fixture','image.png','reference',
                                     reference_scene_id=p['scenes'][1]['id'],description='red shirt')
            p = store.get(pid)
            def check():
                self.assertEqual([state(p, i) for i in range(3)], ['ready', 'stale', 'stale'])
                self.assertEqual(p['scenes'][0]['prompt'], 'original 0')
            check()
            bind(p, 1, 'manual')
            p = store.save(p, 'ready')
            p = store.update(pid, {'revision':p['revision'], 'notes':p['notes'].replace('red shirt','blue shirt')})
            check()
            bind(p, 1, 'manual')
            p = store.save(p, 'ready')
            p = store.remove_media(pid, p['revision'], asset_id=asset['id'])
            check()
            p = store.update(pid, {'revision':p['revision'], 'notes':'New common instructions'})
            self.assertEqual(state(p, 0), 'stale')

    def test_empty_reference_workspace_and_last_removal_use_text_mode(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder))
            p = store.create({'scene_count': 1, 'scene_duration': 5, 'idea': 'A rabbit'})
            p = store.update(p['id'], {'revision': p['revision'], 'reference_workspace': True})
            self.assertEqual(input_contract(store.get(p['id']), 0)['h3_mode'], 't2va')
            row = {'id':'image-fixture','filename':'image-fixture.png','name':'image.png',
                   'kind':'image','width':64,'height':64,'duration':0,'size':13,'sha256':'0'*64}
            with patch('studio.media_inputs.import_asset', return_value=row):
                asset = upload_asset(store, p['id'], p['revision'], b'image fixture', 'image.png', 'reference')
            p = store.get(p['id'])
            self.assertEqual(input_contract(p, 0)['h3_mode'], 'ref2va')
            p = store.remove_media(p['id'], p['revision'], asset_id=asset['id'])
            self.assertEqual(input_contract(store.get(p['id']), 0)['h3_mode'], 't2va')
            with self.assertRaises(StudioError):
                store.remove_media(p['id'], p['revision'], asset_id=asset['id'])

    def test_scoped_materials_do_not_leak_or_replace_motion(self):
        with tempfile.TemporaryDirectory() as folder:
            project = Store(Path(folder)).create({'title': 'Scope', 'scene_count': 2, 'scene_duration': 3, 'idea': 'test'})
            first = project['scenes'][0]['id']
            project['references'] = [
                {'id': 'shared', 'name': 'shared.png', 'kind': 'image', 'width': 64, 'height': 64},
                {'id': 'local', 'name': 'local.png', 'kind': 'image', 'width': 64, 'height': 64, 'reference_scene_id': first},
                {'id': 'motion', 'name': 'motion.mp4', 'kind': 'video', 'duration': 3, 'width': 64, 'height': 64, 'motion_scene_id': first},
            ]
            a, b = input_contract(project, 0), input_contract(project, 1)
            self.assertEqual([x['id'] for x in a['pictures']], ['shared', 'local'])
            self.assertEqual([x['id'] for x in a['videos']], ['motion'])
            self.assertEqual([x['id'] for x in b['pictures']], ['shared'])
            self.assertEqual(b['videos'], [])

    def test_scoped_upload_validates_scene_and_keeps_scope_on_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder))
            project = store.create({'title': 'Scope', 'scene_count': 2, 'scene_duration': 3, 'idea': 'test'})
            scene = project['scenes'][0]['id']
            asset_row = {'id': 'image-fixture', 'filename': 'image-fixture.png', 'name': 'image.png',
                         'kind': 'image', 'width': 64, 'height': 64, 'duration': 0, 'size': 13, 'sha256': '0' * 64}
            with patch('studio.media_inputs.import_asset', return_value=asset_row):
                asset = upload_asset(store, project['id'], project['revision'], b'image fixture', 'image.png', 'reference',
                                     reference_scene_id=scene, upload_id='test-upload')
                project = store.get(project['id'])
                self.assertEqual(asset['reference_scene_id'], scene)
                self.assertNotIn('motion_scene_id', asset)
                self.assertEqual(len(input_contract(project, 0)['pictures']), 1)
                self.assertEqual(len(input_contract(project, 1)['pictures']), 0)
                with self.assertRaises(StudioError):
                    upload_asset(store, project['id'], project['revision'], b'image fixture', 'image.png', 'reference',
                                 reference_scene_id=project['scenes'][1]['id'], upload_id='test-upload')
                with self.assertRaises(StudioError):
                    upload_asset(store, project['id'], project['revision'], b'image fixture', 'image.png', 'reference',
                                 reference_scene_id='missing')


if __name__ == '__main__':
    unittest.main()
