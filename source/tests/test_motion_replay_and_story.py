import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio import motion_workspace as ws, take_recipe
from studio.motion import story
from studio.motion.boundary_reference import snapshot
from studio.service import Service
from studio.storage import atomic_json
from studio.take_dependencies import dependencies, invalidate_dependents


class MotionReplayTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.service = Service(Path(temp.name))
        self.addCleanup(self.service.settings.codex.close)
        self.addCleanup(self.service.closing.set)
        self.store = self.service.store
        p = self.store.create({'scene_count': 2, 'scene_duration': 5})
        first, second = p['scenes']
        first.update(accepted_take_id='now', takes=[
            {'id': 'old', 'status': 'completed', 'config': {}},
            {'id': 'now', 'status': 'completed', 'config': {}}])
        second.update(takes=[{'id': 'earlier', 'status': 'completed', 'config': {'previous_take_id': 'old'}}],
                      motion={'scene': copy.deepcopy(ws.FREE_DEFAULT)})
        self.p = self.store.save(p, 'fixture')
        self.pid = self.p['id']
        self.folder = self.store.project_dir(self.pid)

    def story(self, take, change_parent=False):
        data = ws._target(self.p, 1, take)
        def writer(*args):
            if change_parent:
                p = self.store.get(self.pid)
                p['scenes'][0]['accepted_take_id'] = 'old'
                self.store.save(p, 'changed')
            return {'visual_description': 'Мужчина встаёт.', 'actions': [{'description': 'Мужчина встаёт.'}],
                    'segments': [{'text': 'A man gets up.', 'duration': 5}],
                    'camera_points': [], 'camera_follow': True, 'prop': {'type': 'none'}, 'titles': []}
        with patch.object(story, '_call_motion_writer', side_effect=writer), \
             patch.object(story, '_improve_auto_labels'), \
             patch('studio.motion_free_workspace.action', return_value={'generation': {'token': 'test'}}) as start:
            result = story.start(self.service, self.pid, dict(data, revision=self.p['revision'], duration=5, brief='Встаёт'))
            for thread in list(self.service._motion_threads):
                thread.join(4)
        return data, result, start

    def test_story_honors_historical_take_and_reports_both_numbers(self):
        folder = self.folder / 'takes/old'
        folder.mkdir(parents=True)
        (folder / 'video.mp4').touch()
        target, result, start = self.story('earlier')
        self.assertEqual(result['target'], target)
        self.assertTrue(result['boundary']['video_url'].endswith('/old/video.mp4'))
        self.assertEqual(result['boundary']['parent_number'], 1)
        self.assertEqual(result['boundary']['accepted_number'], 2)
        start.assert_called_once()
        self.assertEqual({k: start.call_args.args[2][k] for k in target}, target)

    def test_changed_parent_preserves_preview(self):
        p = self.p
        p['scenes'][1]['motion']['render'] = {'status': 'completed', 'token': 'prior'}
        self.p = self.store.save(p, 'preview')
        _, _, start = self.story(None, change_parent=True)
        start.assert_not_called()
        state = self.store.get(self.pid)['scenes'][1]['motion']
        self.assertEqual(state['story_status']['status'], 'conflict')
        self.assertEqual(state['render']['token'], 'prior')

    def test_restored_frame_tracks_parent_until_replaced(self):
        frame = {'id': 'frame', 'filename': 'frame.png', 'name': 'frame', 'kind': 'image',
                 'width': 1024, 'height': 576, 'boundary_parent_take_id': 'now'}
        atomic_json(self.folder / 'assets/frame.json', frame)
        (self.folder / 'assets/frame.png').touch()
        prompt = ('subject_definitions:\n<Subject 1> is a person.\n\n'
                  'summary:\nA person moves.\n\nretention_analysis:\nKeep appearance.\n\n'
                  'detailed_description:\n[Shot 1] The person moves.\n\n'
                  'overall_soundscape:\nNatural.\n\nnon_diegetic_music:\nN/A')
        shot = snapshot(self.p, 1, 'frame', self.store, prompt)
        config = {'boundary_parent_take_id': 'now', 'generation_mode': 'keyframes', 'previous_take_id': None}
        self.p['scenes'][1]['takes'].append({'id': 'anchored', 'status': 'completed', 'config': config})
        p = self.store.save(self.p, 'fixture')
        atomic_json(self.folder / 'takes/anchored/request.json', {'scene': shot['scenes'][1], 'config': config,
                                                               'project_snapshot': take_recipe.snapshot(shot)})
        self.assertEqual(take_recipe.read(self.service, self.pid, 'anchored')['actual_parent_take_id'], 'now')
        with patch.object(self.service, 'project'):
            take_recipe.restore(self.service, self.pid, 'anchored', {'revision': p['revision']})
        restored = self.store.get(self.pid)
        with patch('studio.h3_terms.require'), patch.object(self.service, 'launch', return_value={'job_id': 'test'}) as launch:
            self.service.render(self.pid, 1, {'revision': restored['revision']})
        take = launch.call_args.args[0]['scenes'][1]['takes'][-1]
        self.assertEqual(dependencies(take), {'now'})
        second = restored['scenes'][1]
        second['takes'].append(take)
        second['accepted_take_id'] = take['id']
        invalidate_dependents(restored, 0, 'now')
        self.assertTrue(take['stale'])
        self.assertIsNone(second['accepted_take_id'])
        second['media']['first_frame'].pop('boundary_parent_take_id')
        _, config = self.service.engine.graph(restored, 1, 'replacement')
        self.assertNotIn('boundary_parent_take_id', config)
