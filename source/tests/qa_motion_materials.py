import copy, shutil, subprocess, sys, threading
from datetime import datetime
from pathlib import Path
ROOT=Path(sys.argv[1]).resolve(); SOURCE=Path(sys.argv[2]).resolve()
sys.path[:0]=[str(SOURCE),str(ROOT)]
from scripts.qa_runtime import bootstrap, qa_root, report_root
from studio.http import Handler, StudioHTTPServer
from studio.service import Service
from studio.storage import atomic_json
from studio import media_inputs, motion_anchors
from studio import refmods
from studio.motion_workspace import FREE_DEFAULT, _target
bootstrap(ROOT)
work=qa_root(ROOT)/'motion-materials';shutil.copytree(SOURCE/'frontend',work/'frontend')
atomic_json(work/'data/settings.json',{'setup_completed':True,'auto_discover':False})
media_inputs.APP_ROOT=ROOT
service=Service(work,agent_mode=True);service.discovery.servers=lambda:[];service.engine.status=lambda *a,**k:{'status':'offline','message':'CPU fixture'}
p=service.store.create({'title':'[QA] Materials','scene_count':2,'scene_duration':15,'idea':'test'})
movie=ROOT/'runtime/qa-reports/kimodo-h3-live-ac86101f/02-motion.mp4'
parent=ROOT/'runtime/qa-reports/kimodo-h3-live-8f3cba9d/01-parent.mp4'
motion_anchors._python=lambda:ROOT/'Full/MiniMaxRuntime/python_embeded/python.exe'
motion_anchors.ASSETS=ROOT/'studio/motion_pose_assets'
first,second=p['scenes'];first.update(accepted_take_id='parent',takes=[{'id':'parent','status':'completed','config':{'frames':360,'context_frames':0,'width':1024,'height':576,'generation_mode':'standard','previous_take_id':None}}]);first['status']='accepted'
second['motion']={'scene':copy.deepcopy(FREE_DEFAULT),'story':{'brief':'Мужчина делает сальто назад','duration':15,'actions':[{'start':0,'end':15,'description':'Мужчина делает сальто назад'}],'titles':[]},'story_status':{'status':'completed'},'render':{'status':'completed','token':'preview','main':'motion/main.mp4','side':'motion/main.mp4','aspect_ratio':'16:9','target':_target(p,1)}}
p.update(plan='Тест',plan_approved=True,status='scenes');p=service.store.save(p,'fixture')
project_dir=service.store.project_dir(p['id']);(project_dir/'takes/parent').mkdir(parents=True);(project_dir/'motion').mkdir(parents=True)
shutil.copyfile(parent,project_dir/'takes/parent/video.mp4');shutil.copyfile(movie,project_dir/'motion/main.mp4')
sys.path.insert(2,str(ROOT/'tests'))
from test_refmods import mod, png
character=refmods.create(service,{'name':'Тестовый герой','width':384,'height':512})
card=refmods.card(service.store,character['id']);folder=service.store.project_dir(card['id']);mod(folder/'character.safetensors');(folder/'character.png').write_bytes(png());card['refmod'].update(refmods.inspect_mod(folder/'character.safetensors'),state='ready');service.store.save(card,'fixture')
class TestHandler(Handler):
 def route(self):
  if self.path=='/api/loras' and self.command=='GET':return self.send_json({'items':[{'name':'fixture.safetensors','title':'Fixture LoRA','kind':'effect','selectable':True,'compatibility':'compatible','default_strength':1}]})
  return super().route()
server=StudioHTTPServer(('127.0.0.1',0),service);server.RequestHandlerClass=TestHandler;thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
image=work/'fixture.png'
subprocess.run([str(ROOT/'runtime/bin/ffmpeg.exe'),'-v','error','-f','lavfi','-i','color=red:s=64x64','-frames:v','1','-update','1',str(image)],check=True)
print('source:',media_inputs.__file__,'static:',work/'frontend',flush=True)
report=report_root(ROOT)/('kimodo-route-review-'+datetime.now().strftime('%Y%m%d-%H%M%S'));report.mkdir()
(report/'README.txt').write_text('Промежуточный набор: проверка не завершена.\n',encoding='utf-8')
try:
 subprocess.run(['node',str(SOURCE/'tests/qa_motion_materials.cjs'),f'http://127.0.0.1:{server.server_port}',p['id'],p['scenes'][1]['id'],str(work/'profile'),str(image),str(movie),str(report)],check=True)
 p=service.store.get(p['id']);assert len(p['references'])==2 and all(a.get('reference_scene_id')==p['scenes'][1]['id'] for a in p['references'])
 video=next(a for a in p['references'] if a['kind']=='video');assert video['video_reference']['end']==3 and video.get('original')
 assert p['scenes'][1]['refmods'][0]['role']=='Путешественник' and not p['scenes'][0].get('refmods')
 assert media_inputs.input_contract(p,1)['refmods'][0]['id']==card['id']
 assert p['scenes'][1]['generation']['extra_loras'][0]['name']=='fixture.safetensors'
 assert p['scenes'][1]['generation']['extra_loras'][0]['strength']==0.7
 assert p['scenes'][1]['motion']['boundary_observation']['status']=='ok'
 (report/'README.txt').write_text('Изолированная проверка: заранее созданные тестовые проект и превью; предыдущее видео и ранее рассчитанный 15-секундный макет с сальто из QA. Изображение и ролик выбраны и подготовлены через UI; распознавание позы выполнено на CPU. RefMod — тестовый, LoRA — проверочный каталог. Ответ сервера о бюджете контекста получен реально, альтернативный запуск перехвачен до GPU. Новая GPU-генерация не запускалась.\n',encoding='utf-8')
 print('PASS: browser added real video, scoped image, RefMod and mock-catalog LoRA; screenshots:',report,flush=True)
finally:
 service.closing.set();server.shutdown();thread.join();server.server_close();service.settings.codex.close()
