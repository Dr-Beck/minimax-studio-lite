"""Isolated UI exercise of draft identity, recovery and + with real 1.177 storage."""
import json, shutil, subprocess, sys, threading
from pathlib import Path
ROOT = Path(sys.argv[1]).resolve(); SOURCE = Path(sys.argv[2]).resolve()
sys.path.insert(0,str(SOURCE)); sys.path.insert(1,str(ROOT))
from scripts.qa_runtime import bootstrap, qa_root
from studio.http import Handler, StudioHTTPServer
from studio.service import Service
from studio.storage import atomic_json, new_scene
from studio import film_extension
from studio.service import Service as StudioService
from studio import frontend_page, storage
bootstrap(ROOT)
work = qa_root(ROOT) / 'draft-e2e'; shutil.copytree(SOURCE/'frontend',work/'frontend')
atomic_json(work/'data/settings.json', {'setup_completed':True, 'auto_discover':False})
service = Service(work,agent_mode=True); service.discovery.servers=lambda:[]
service.engine.status=lambda *args,**kwargs:{'status':'offline','message':'CPU fixture'}
p=service.store.create({'title':'[QA] Draft', 'scene_count':2});p['plan']='1. A\n\n2. B';p['plan_approved']=True;p['status']='scenes';p=service.store.save(p,'fixture')
film=service.store.create({'title':'[QA] Continuation','scene_count':1,'idea':'Сидит'});film.update(plan='Сидит',plan_approved=True,status='scenes')
scene=film['scenes'][0];scene.update(description='Сидит',accepted_take_id='original',status='accepted',takes=[{'id':'original','status':'completed','stale':False,'prompt':'Сидит','config':{}}]);film=service.store.save(film,'fixture')
folder=service.store.project_dir(film['id'])/'takes'/'original';folder.mkdir(parents=True);(folder/'video.mp4').write_bytes(b'fixture')
def fake_proposal(planner,project,options,cancelled):
 scene=new_scene(len(project['scenes']),options['duration']);scene.update(title='Продолжение',description='Укрывается и засыпает');return [scene]
normal=service.store.create({'title':'[QA] Ordinary continuation','scene_count':1,'idea':'Сидит'});normal.update(plan='Сидит',plan_approved=True,status='scenes')
normal['scenes'][0].update(description='Сидит',accepted_take_id='normal',status='accepted',takes=[{'id':'normal','status':'completed','stale':False,'prompt':'Сидит','config':{}}]);normal=service.store.save(normal,'fixture')
folder=service.store.project_dir(normal['id'])/'takes'/'normal';folder.mkdir(parents=True);(folder/'video.mp4').write_bytes(b'fixture')
film_extension.proposal=fake_proposal
service.writer_call=lambda job,message,callback: callback()
renders=[];service.continue_requested_video=lambda *args: renders.append(args)
requests=[]
class Tracking(Handler):
 def route(self):
  if self.path.split('?')[0].startswith('/api/projects') and self.command in ('PUT','POST'): requests.append((self.command,self.path))
  return super().route()
class QuietServer(StudioHTTPServer):
 def handle_error(self,request,client):
  if not isinstance(sys.exception(), (ConnectionResetError, ConnectionAbortedError, BrokenPipeError)): super().handle_error(request,client)
server=QuietServer(('127.0.0.1',0),service);server.RequestHandlerClass=Tracking
thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
print('storage:',storage.__file__,'frontend renderer:',frontend_page.__file__,'static:',work/'frontend',flush=True)
try:
 subprocess.run(['node',str(SOURCE/'tests/qa_draft_e2e.cjs'),f'http://127.0.0.1:{server.server_port}/',p['id'],str(work/'profile'),film['id'],normal['id']],check=True)
 assert service.store.get(p['id'])['scenes'][1]['prompt']=='Вторая часть — сохранена'
 assert len([r for r in requests if r[0]=='POST' and r[1]=='/api/projects'])==1,requests
 assert any(r[0]=='PUT' and r[1]==f"/api/projects/{p['id']}" for r in requests),requests
 continued=service.store.get(film['id']);assert len(continued['scenes'])==2,continued['scenes']
 saved=continued['scenes'][1];assert saved['user_request']['text']=='  Она укрывается одеялом и засыпает  '
 assert saved['user_request']['parent_take_id']=='original' and saved['user_request']['parent_scene_id']==film['scenes'][0]['id'] and len(renders)==1 and renders[0][0]['project_id']==normal['id']
 ordinary=service.store.get(normal['id'])['scenes'][1]['user_request']
 assert ordinary['text']=='Обычное продолжение' and ordinary['parent_take_id']=='normal' and ordinary['parent_scene_id']==normal['scenes'][0]['id']
 assert continued['plan_approved'] is False
 assert 'не применено' in StudioService.feedback_problem({'feedback_assessment':'not_applied'},'edit','old')
 assert 'не уверена' in StudioService.feedback_problem({'feedback_assessment':'uncertain'},'edit','old')
 assert 'не завершилась' in StudioService.feedback_problem({'intent_review':{'status':'unavailable'}},'edit','old')
 assert 'прежний' in StudioService.feedback_problem({'prompt':'old'},'edit','old')
 print('PASS: real PUT, exactly one project POST, extension input, distinct review states, normal path requested render (mocked); no H3',requests,flush=True)
finally:
 service.closing.set();server.shutdown();thread.join();server.server_close();service.settings.codex.close()
