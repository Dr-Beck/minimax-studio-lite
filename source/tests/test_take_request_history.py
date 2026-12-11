import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from studio.storage import Store, atomic_json
from studio.take_recipe import read
from studio.service import Service

class TakeRequestHistoryTests(unittest.TestCase):
    def test_receipt_keeps_request_correction_and_actual_h3_separate(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder)); project = store.create({'scene_count': 1})
            scene = project['scenes'][0]; scene['takes'].append({'id':'take1', 'prompt':'old', 'config':{}})
            scene['user_request']={'text':'  исходное продолжение  ', 'kind':'extension', 'job_id':'job1', 'parent_take_id':'parent'}
            project=store.save(project,'test')
            atomic_json(store.project_dir(project['id'])/'takes'/'take1'/'request.json', {'scene':scene, 'config':{'previous_take_id':'actual-parent', 'render_spec':{'prompt':'actual H3'}}, 'edit_feedback':'new correction', 'project_snapshot':{'plan':'writer scenario'}})
            project['scenes'][0]['user_request']['text']='later change';store.save(project,'test')
            recipe=read(SimpleNamespace(store=store), project['id'], 'take1')
            self.assertEqual(recipe['user_request']['text'],'  исходное продолжение  ')
            self.assertEqual(recipe['edit_feedback'],'new correction')
            self.assertEqual(recipe['h3_prompt'],'actual H3')
            self.assertEqual(recipe['actual_parent_take_id'],'actual-parent')
            self.assertEqual(recipe['scenario'],'writer scenario')
    def test_continuation_does_not_require_previous_dialogue(self):
        from studio.llm import _protected_dialogue
        p={'idea':'Она сказала «первая фраза»', 'scenes':[{'user_request':{'kind':'extension','text':'Она говорит «вторая фраза»'}, 'feedback_history':[]}]}
        self.assertEqual(_protected_dialogue(p,0,''),['вторая фраза'])
        p['scenes'][0]['user_request']['text']='Она засыпает'
        self.assertEqual(_protected_dialogue(p,0,''),[])
        p['scenes'][0].pop('user_request')
        self.assertEqual(_protected_dialogue(p,0,''),['первая фраза'])

    def test_multiple_extension_parts_have_their_own_parent_scene(self):
        import threading
        from unittest.mock import patch
        from studio.storage import new_scene
        from studio.film_extension import worker
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder));p=store.create({'scene_count':1,'idea':'first'})
            previous=p['scenes'][0];previous['accepted_take_id']='parent-take';p['plan']='first';p['active_job_id']='job1';p=store.save(p,'fixture')
            first,second=new_scene(1,8),new_scene(2,8)
            job={'id':'job1','project_id':p['id'],'extension':{'idea':'next','user_input':'  next  '}}
            service=SimpleNamespace(store=store,cancel_events={'job1':threading.Event()},closing=threading.Event(),
                planner=None,persist_job=lambda job:None,writer_call=lambda job,message,fn:fn(),finish=lambda *args:None)
            with patch('studio.film_extension.proposal',return_value=[first,second]):worker(service,job)
            scenes=store.get(p['id'])['scenes'];a,b=scenes[1:]
            self.assertEqual(a['user_request']['parent_scene_id'],scenes[0]['id'])
            self.assertEqual(a['user_request']['parent_take_id'],'parent-take')
            self.assertEqual(b['user_request']['parent_scene_id'],a['id'])
            self.assertIsNone(b['user_request']['parent_take_id'])
            self.assertEqual([x['user_request']['text'] for x in (a,b)],['  next  ','  next  '])

    def test_old_recipe_does_not_inherit_current_scene_request_on_replay(self):
        from studio.take_recipe import render_snapshot
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder));p=store.create({'scene_count':1})
            scene=p['scenes'][0];scene['user_request']={'kind':'extension','text':'later input'}
            scene['takes'].append({'id':'old','status':'completed','prompt':'old prompt','config':{}})
            p=store.save(p,'fixture')
            saved={k:v for k,v in scene.items() if k!='user_request'}
            atomic_json(store.project_dir(p['id'])/'takes'/'old'/'request.json', {'scene':saved,
                'config':{'render_spec':{'generation_profile':{'model':'m','encoder':'e','video_vae':'v'}}},
                'project_snapshot':{'references':[]}})
            replay=render_snapshot(SimpleNamespace(store=store),p,0,'old')
            self.assertNotIn('user_request',replay['scenes'][0])
            self.assertEqual(store.get(p['id'])['scenes'][0]['user_request']['text'],'later input')

    def test_applied_scene_guidance_is_not_sent_as_new_correction(self):
        from studio.llm import Planner
        with tempfile.TemporaryDirectory() as folder:
            p=Store(Path(folder)).create({'scene_count':1})
            p['scenes'][0]['continuity_guide']='previously applied'
            planner=Planner(SimpleNamespace());planner.writer_inputs=lambda *a,**kw:{'labels':[]}
            planner.scene_timing=lambda *a,**kw:{}
            self.assertEqual(planner.film_packet(p,0)['user_feedback_for_target'],'previously applied')
            packet=planner.film_packet(p,0,'')
            self.assertEqual(packet['user_feedback_for_target'],'')
            self.assertEqual(packet['all_scenes'][0]['feedback'],'previously applied')
            self.assertEqual(planner.film_packet(p,0,'new correction')['user_feedback_for_target'],'new correction')

    def test_failed_live_review_retains_specific_reason(self):
        from unittest.mock import patch
        from studio.llm import Planner
        from studio.storage import StudioError
        with tempfile.TemporaryDirectory() as folder:
            p=Store(Path(folder)).create({'scene_count':1,'idea':'fixture'})
            planner=Planner(SimpleNamespace());planner.writer_settings=lambda:{'provider':'compatible'}
            with patch.object(planner,'validated_call',side_effect=[{'prompt':'saved draft'},StudioError('test server unavailable')]):
                result=planner.prompt(p,0)
            self.assertEqual(result['prompt'],'saved draft')
            self.assertEqual(result['intent_review']['status'],'unavailable')
            self.assertIn('test server unavailable',result['intent_review']['message'])

    def test_feedback_outcomes_are_distinct(self):
        f=Service.feedback_problem
        self.assertIn('не применено',f({'feedback_assessment':'not_applied'},'edit','old'))
        self.assertIn('не уверена',f({'feedback_assessment':'uncertain'},'edit','old'))
        self.assertIn('не завершилась',f({'intent_review':{'status':'unavailable'}},'edit','old'))
        self.assertIn('сервер недоступен',f({'intent_review':{'status':'unavailable','message':'сервер недоступен'}},'edit','old'))
        self.assertIn('прежний',f({'prompt':'old'},'edit','old'))
