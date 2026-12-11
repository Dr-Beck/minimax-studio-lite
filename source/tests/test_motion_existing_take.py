import copy
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from studio import film_extension
from studio.h3_prompt import validate_h3_prompt
from studio.llm import Planner
from studio.motion.video_take import _prepare_saved, start
from studio.storage import Store, StudioError


TEXT = ('integrated_multimodal_description:\n[Shot 1] A man in a blue jacket says "Hello".\n\n'
        'overall_soundscape:\nWaves.\n\nnon_diegetic_music:\nGuitar.')


class ExistingMotionTests(unittest.TestCase):
    def setUp(self):
        sandbox = tempfile.TemporaryDirectory()
        self.addCleanup(sandbox.cleanup)
        self.store = Store(Path(sandbox.name))
        p = self.store.create({'scene_count': 2, 'scene_duration': 15})
        for i, scene in enumerate(p['scenes']):
            tid = ('parent', 'current')[i]
            scene.update(prompt=TEXT, accepted_take_id=tid, status='accepted',
                         takes=[{'id': tid, 'status': 'completed', 'prompt': TEXT,
                                 'config': {'previous_take_id': 'parent' if i else None}}])
        p['scenes'][1]['motion'] = {'scene': {'mode': 'free', 'segments': [{'text':'Jump.', 'duration':5}]},
                                    'render': {'status': 'completed', 'token': 'preview'}}
        self.p = self.store.save(p, 'fixture')

    def test_text_take_adapts_to_ref2va_and_preserves_sound_and_action(self):
        old = copy.deepcopy(self.p)
        for fallback in (False, True):
            prompt = _prepare_saved(self.p, 1, TEXT, 'Beach.', 'Jump.', fallback, False)
            self.assertEqual(validate_h3_prompt(prompt, video_count=1), prompt)
            for word in ('blue jacket', 'Hello', 'Waves.', 'Guitar.', 'Beach.', 'Jump.', '<Video 1>'):
                self.assertIn(word, prompt)
            self.assertEqual('supplied first frame' in prompt, fallback)
        self.assertEqual(self.p, old)

    def test_full_steps_only_changes_render_copy(self):
        from studio.generation_options import motion_full_steps, motion_overrides, scene_profile
        self.assertFalse(motion_full_steps({}))
        self.assertFalse(motion_full_steps({'motion_full_steps': False}))
        with self.assertRaises(StudioError):
            motion_full_steps({'motion_full_steps': 'false'})
        scene = {'steps': 8, 'generation': {'lora_enabled': True, 'extra_lora': 'costume.safetensors'}}
        render = {**scene, **motion_overrides(scene)}
        profile = scene_profile(render)
        self.assertEqual(profile['steps'], 20)
        self.assertIsNone(profile['lora'])
        self.assertEqual(render['generation']['extra_lora'], 'costume.safetensors')
        self.assertTrue(scene['generation']['lora_enabled'])
        self.assertEqual(scene_profile(scene)['steps'], 8)
        scene['generation']['pipeline'] = 'deno_7_1'
        self.assertEqual(scene_profile(motion_overrides(scene))['steps'], 20)
        self.assertEqual(scene['generation']['pipeline'], 'deno_7_1')

    def test_retake_does_not_repeat_the_same_shot(self):
        action = 'He performs one standing backward somersault.'
        saved = TEXT.replace('A man in a blue jacket says "Hello".', action)
        for fallback in (False, True):
            prompt = _prepare_saved(self.p, 1, saved, '  ' + action, action, fallback, False)
            self.assertEqual(prompt.count(action), 1)
            self.assertIn('Waves.', prompt)

    def test_existing_reference_keeps_label_and_manual_prompt_wins(self):
        self.p['references'] = [{'id': 'other', 'kind': 'video', 'description': 'Room'}]
        old = _prepare_saved(self.p, 1, TEXT, 'Room.', 'Jump.', False, False)
        self.p['references'].append({'id':'guide', 'kind':'video', 'motion_scene_id':self.p['scenes'][1]['id']})
        self.assertEqual(_prepare_saved(self.p, 1, old, 'Outside.', 'Turn.', False, True), old)
        adapted = _prepare_saved(self.p, 1, old, 'Outside.', 'Turn.', False, False)
        self.assertIn('<Video 1>: Room', adapted)
        self.assertIn('<Video 2> provides', adapted)
        self.assertIn('Turn.', adapted)
        self.assertNotIn('<Video 3>', adapted)

    def test_invalid_manual_prompt_never_attaches_the_preview(self):
        service = SimpleNamespace(store=self.store)
        with patch('studio.motion_workspace.apply') as attach, self.assertRaises(StudioError) as caught:
            start(service, self.p['id'], dict(scene_index=1, take_id='current', revision=self.p['revision'],
                                             preview_token='preview', prompt='incomplete', duration=14))
        self.assertIn('subject_definitions', str(caught.exception))
        attach.assert_not_called()
        self.assertEqual(self.store.get(self.p['id']), self.p)

    def test_planning_defers_frame_choice_but_auto_render_keeps_budget(self):
        p = self.p
        service = SimpleNamespace(store=self.store, checked=lambda *_: p, launch=lambda *a, **kw: kw['extra'])
        payload = dict(duration=15, count=1, idea='Continue', continuity='extender', context_frames=22)
        with self.assertRaises(StudioError):
            film_extension.extend(service, p['id'], dict(payload, auto_render=True))
        job = film_extension.extend(service, p['id'], dict(payload, auto_render=False))
        planner = SimpleNamespace(settings=None, film_packet=lambda *_: {}, scene_timing=Planner.scene_timing,
                                  validated_call=lambda p, k, s, r, validate, c:
                                      validate({'scenes': [dict(title='Next', description='Jump.', control_card={})]}))
        scene, = film_extension.proposal(planner, p, job['extension'], lambda: False)
        self.assertEqual((scene['duration'], scene['continuity'], scene['context_frames']), (15, 'extender', 22))
        self.assertFalse(job['auto_render'])
        regular = film_extension.extend(service, p['id'], dict(payload, duration=14, auto_render=False))
        self.assertNotIn('defer_frame_choice', regular['extension'])
