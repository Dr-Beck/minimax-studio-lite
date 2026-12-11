"""CPU graph inspection using real, read-only H3 LoRA, RefMod and Kimodo preview."""
import json, sys
from pathlib import Path
from unittest.mock import patch
ROOT=Path(sys.argv[1]).resolve();SOURCE=Path(sys.argv[2]).resolve()
sys.path[:0]=[str(SOURCE),str(ROOT)]
from scripts.qa_runtime import bootstrap, qa_root, report_root
from studio.engine import Engine
from studio.storage import Store
from studio.settings import Settings
from studio.refmods import inspect_mod
from studio.user_loras import inspect, selected_many
from studio import media_inputs
bootstrap(ROOT)
work=qa_root(ROOT)/'real-motion-graph';work.mkdir()
kit=ROOT/'runtime/guided-1206/MiniMax Studio';name='studio-user/h3-realism-people-t2v-i2v-r2v.safetensors';lora=kit/'engine/models/loras'/name
character=ROOT/'Full/Персонажи/Антон — 1024 · 14 фото — Realism 0.6/character.safetensors'
motion=ROOT/'runtime/qa-reports/kimodo-h3-live-ac86101f/02-motion.mp4'
user_video=ROOT/'runtime/qa-reports/kimodo-h3-live-8f3cba9d/01-parent.mp4'
info=inspect(lora);assert info['compatibility']=='known_h3'
selected=selected_many(kit,{'comfy_path':'engine','h3_extra_loras':[{'name':name,'strength':.7}]})
mod=inspect_mod(character);assert mod['kind']=='video'
store=Store(work);project=store.create({'scene_count':2,'scene_duration':3});parent,scene=project['scenes']
parent.update(accepted_take_id='parent',takes=[{'id':'parent','status':'completed','config':{'frames':72,'context_frames':0,'width':1024,'height':576,'generation_mode':'standard','previous_take_id':None}}])
project=store.save(project,'fixture');scene=project['scenes'][1];media_inputs.APP_ROOT=ROOT
reference=media_inputs.upload_asset(store,project['id'],project['revision'],user_video,user_video.name,'reference',reference_scene_id=scene['id'],description='Обстановка и внешность',video_edit={'start':0,'end':3,'role':'identity','include_audio':False})
project=store.get(project['id']);scene=project['scenes'][1]
motion_asset=media_inputs.upload_asset(store,project['id'],project['revision'],motion,motion.name,'reference',motion_scene_id=scene['id'],description='Движение Kimodo',video_edit={'start':0,'end':3,'role':'motion','include_audio':False})
project=store.get(project['id']);scene=project['scenes'][1]
scene['refmods']=[{'id':'real_character','name':'Тест','description':'Сохранить внешность','role':'герой','clothing':'куртка',**{k:mod[k] for k in ('kind','tokens','sha256')}}]
scene['generation']={'extra_loras':selected};scene['prompt']='subject_definitions: <Subject 1> is a person. <Video 1> is motion.\n\nsummary: A person moves.\n\nretention_analysis: Follow <Video 1>.\n\ndetailed_description: [Shot 1] The person moves.\n\noverall_soundscape: Natural.\n\nnon_diegetic_music: N/A'
original=store.project_dir;store.project_dir=lambda pid: character.parent if pid=='real_character' else original(pid)
with patch('studio.user_loras.selected_many',return_value=selected):
 graph,config=Engine(store,Settings(store)).graph(project,1,'test')
contract=json.loads(graph['8']['inputs']['inputs_json'])
assert graph['8']['class_type']=='StudioRefModCondition' and [v['id'] for v in contract['videos']]==[reference['id'],motion_asset['id']] and contract['refmods'][0]['sha256']==mod['sha256']
assert graph['9']['class_type']=='StudioNativeContinuation' and graph['9']['inputs']['previous_take_id']=='parent'
assert graph['70']['inputs']['lora_name'].replace('\\','/')==name and graph['70']['inputs']['strength_model']==.7 and graph['6']['inputs']['model']==['70',0]
report={'source':str(SOURCE),'lora':str(lora),'lora_validation':info,'lora_resolution':selected,'refmod':str(character),'refmod_validation':mod,'user_video':str(user_video),'motion_reference':str(motion),'prepared_references':[{'id':a['id'],'kind':a['kind'],'duration':a['duration'],'video_reference':a.get('video_reference')} for a in (reference,motion_asset)],'parent_take_id':config['previous_take_id'],'nodes':{k:graph[k] for k in ('8','9','50','51','70')},'limitations':'Read-only model validation, actual CPU video preparation and CPU graph construction. LoRA resolution is verified against the existing kit and injected into the isolated store; no model was loaded or GPU generation performed.'}
out=report_root(ROOT)/'motion-real-combined-graph-20261211.json';out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print('PASS combined graph:',out)
