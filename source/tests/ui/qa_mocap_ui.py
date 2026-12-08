import sys, os, json, shutil, threading, argparse
from urllib.parse import urlparse, parse_qs
from pathlib import Path
parser=argparse.ArgumentParser();parser.add_argument('--source',default=os.environ.get('MINIMAX_QA_SOURCE'));parser.add_argument('--screens');args=parser.parse_args()
locations=[p for base in (Path(__file__).resolve().parent,*Path(__file__).resolve().parents) for p in (base,base/'source')]
PACKAGE=Path(args.source).resolve() if args.source else next((p for p in locations if (p/'frontend/motion.html').is_file() and (p/'studio/http.py').is_file()),None)
if PACKAGE is None:parser.error('Pass --source pointing to the Studio source directory')
ROOT=Path(os.environ.get('MINIMAX_QA_ROOT',str(PACKAGE))).resolve()
sys.path.insert(0,str(PACKAGE));sys.path.insert(1,str(ROOT))
from scripts.qa_runtime import qa_root
from studio.http import StudioHTTPServer
from studio.service import Service
from studio.storage import atomic_json
from playwright.sync_api import sync_playwright
print('imports done',flush=True)
work=qa_root(ROOT)/'mocap-ui';work.mkdir();shutil.copytree(PACKAGE/'frontend',work/'frontend');shutil.copy2(PACKAGE/'VERSION',work/'VERSION')
atomic_json(work/'data/settings.json',{'setup_completed':True,'auto_discover':False,'agent_control_enabled':False})
print('before service',flush=True)
service=Service(work,agent_mode=True);service.discovery.servers=lambda:[];service.engine.status=lambda *a,**k:{'status':'offline','message':'QA'}
print('before server',flush=True)
server=StudioHTTPServer(('127.0.0.1',0),service);threading.Thread(target=server.serve_forever,daemon=True).start();base=f'http://127.0.0.1:{server.server_port}'
out=Path(args.screens).resolve() if args.screens else PACKAGE.parent/'ui-check';out.mkdir(parents=True,exist_ok=True)
calls=[];started=False;phase={'status':'running'};last={};uploaded=[]
try:
 print('before playwright',flush=True)
 with sync_playwright() as pw:
  print('before browser',flush=True)
  browser=pw.chromium.launch(channel='chrome',headless=True,args=['--disable-gpu','--disable-background-networking','--disable-extensions'])
  print('browser launched',flush=True)
  context=browser.new_context(viewport={'width':1366,'height':768},locale='ru');page=context.new_page();errors=[];page.on('pageerror',lambda e: errors.append(str(e)+'\n'+str(e.stack)))
  def imp(route):
   global started
   calls.append(route.request.url);uploaded.append(route.request.post_data_buffer);started=True;route.fulfill(status=200,content_type='application/json',body='{}')
  def motion(route):
   if route.request.method!='GET':return route.continue_()
   response=route.fetch();data=response.json();last.update(data)
   if started:
    data['generation']={'operation':'import','status':phase['status'],'phase':'converting','error':'Тест: файл не распознан'}
    if phase['status']=='needs_selection':data['generation'].update(token='selection-token',takes=[{'name':'Samba','duration':18.2},{'name':'Other','duration':3}])
    if phase['status']=='completed':data['import']={'filename':'dance.npz','duration_seconds':18.2,'warnings':[]};data['render']={'status':'completed','token':'qa-preview'}
   route.fulfill(response=response,json=data)
  def act(route):
   body=route.request.post_data_json
   if body.get('action')=='cancel':
    calls.append('cancel');phase['status']='cancelled';data=dict(last);data['generation']={'operation':'import','status':'cancelled'};route.fulfill(status=200,json=data)
   elif body.get('action')=='import_select':
    calls.append(body);phase['status']='running';data=dict(last);data['generation']={'operation':'import','status':'running','phase':'converting'};route.fulfill(status=200,json=data)
   elif body.get('action')=='video':
    calls.append(body);route.fulfill(status=200,json={'job_id':'qa-job'})
   else:route.continue_()
  context.route('**/api/motion/import?*',imp);context.route('**/api/motion?*',motion);context.route('**/api/motion/action',act);context.route('**/api/motion/config',lambda route:route.fulfill(status=200,json={'import_ready':True,'installation':{'status':'idle'}}))
  print('before goto',flush=True)
  page.goto(base+'/motion.html',wait_until='domcontentloaded');page.locator('#motion-import-new').wait_for();page.screenshot(path=str(out/'library.png'))
  with page.expect_file_chooser() as fc:page.locator('#motion-import-new').click()
  fc.value.set_files({'name':'dance.npz','mimeType':'application/octet-stream','buffer':b'fixture'})
  page.wait_for_url('**/motion.html?project_id=*');page.wait_for_function("() => document.querySelector('#motion-import-status').textContent.includes('Подготавливаем движение')")
  assert len(calls)==1 and 'filename=dance.npz' in calls[0],calls
  assert page.locator('#motion-import-cancel').is_visible();assert page.locator('#motion-import-replace').is_visible();page.wait_for_timeout(800);page.screenshot(path=str(out/'import-progress.png'))
  page.locator('#motion-import-cancel').click();page.locator('#motion-import-status').get_by_text('Импорт отменён.').wait_for();assert 'cancel' in calls
  phase['status']='needs_selection';page.reload(wait_until='domcontentloaded');page.locator('#motion-import-selection').wait_for();assert page.locator('#motion-import-take option').count()==2;page.locator('#motion-import-start').fill('2');page.locator('#motion-import-end').fill('10');page.screenshot(path=str(out/'select-take.png'));page.locator('#motion-import-continue').click();page.wait_for_timeout(300);assert any(isinstance(c,dict) and c.get('action')=='import_select' and c.get('take')=='Samba' and c.get('start')==2 and c.get('end')==10 for c in calls),calls
  phase['status']='failed';page.reload(wait_until='domcontentloaded');page.locator('#motion-import-status').get_by_text('Тест: файл не распознан').wait_for();page.screenshot(path=str(out/'import-error.png'))
  phase['status']='completed';page.reload(wait_until='domcontentloaded');page.locator('#motion-import-info').get_by_text('dance.npz',exact=False).wait_for();assert '18,2 с' in page.locator('#motion-import-info').inner_text();assert 'длинного видео' in page.locator('.hint').filter(has_text='длинного видео').inner_text();assert not page.locator('#setup').evaluate('(el) => el.open');
  setup_state={'import_ready':False,'free_ready':False,'installation':{'status':'running'}}
  context.route('**/api/motion/config',lambda route:route.fulfill(status=200,json=setup_state));page.reload(wait_until='domcontentloaded');page.wait_for_function("() => document.querySelector('#setup').open");page.locator('#setup-summary').click();page.locator('#setup-summary').click();setup_state.update(import_ready=True,installation={'status':'completed'});page.wait_for_timeout(2200);assert page.locator('#setup').evaluate('(el) => el.open');page.locator('#setup-summary').click();page.locator('#motion-import-text').click();assert page.locator('#setup').evaluate('(el) => el.open') and page.locator('#setup-install').is_visible();page.screenshot(path=str(out/'text-generation-setup.png'));print('SETUP CHOICE PASS',flush=True)
  pid=parse_qs(urlparse(page.url).query)['project_id'][0];before=service.store.get(pid);before_refs=json.dumps(before.get('references',[]),sort_keys=True);before_jobs=len(before.get('jobs',[]));count=len(calls);page.locator('#motion-import-character').click();page.wait_for_url('**/?project=*');page.locator('#scene-characters-choose').wait_for(state='visible');page.locator('#scene-characters-choose').click();page.locator('#scene-characters-dialog').wait_for(state='visible');page.screenshot(path=str(out/'choose-character.png'));page.locator('#scene-characters-close').click();page.go_back(wait_until='domcontentloaded');page.locator('#motion-import-info').wait_for();after=service.store.get(pid);assert json.dumps(after.get('references',[]),sort_keys=True)==before_refs and len(after.get('jobs',[]))==before_jobs and len(calls)==count;print('CHARACTER RETURN PASS',flush=True);page.locator('#story-video').click();page.wait_for_timeout(300);assert any(isinstance(c,dict) and c.get('action')=='video' and 'duration' not in c for c in calls),calls;page.screenshot(path=str(out/'import-completed.png'))
  assert page.locator('#motion-import-cancel').is_hidden()
  page.goto(base+'/motion.html',wait_until='domcontentloaded');page.locator('#motion-import-new').wait_for()
  page.evaluate('''() => { const dt=new DataTransfer();dt.items.add(new File(['fixture'],'dropped.bvh',{type:'application/octet-stream'}));document.dispatchEvent(new DragEvent('drop',{bubbles:true,dataTransfer:dt})); }''')
  page.wait_for_function("() => location.search.includes('project_id=')");assert any(isinstance(call,str) and 'filename=dropped.bvh' in call for call in calls)
  page.goto(base+'/motion.html',wait_until='domcontentloaded');page.locator('#motion-import-new').wait_for();page.wait_for_timeout(500)
  network_count=len(context.request.get(base+'/api/motion/list').json()['motions']);tries={'count':0}
  def flaky(route):
   tries['count']+=1
   if tries['count']==1:route.abort('failed')
   else:route.fulfill(status=200,json={'import_ready':True,'installation':{'status':'idle'}})
  context.route('**/api/motion/config',flaky)
  with page.expect_file_chooser() as fc:page.locator('#motion-import-new').click()
  fc.value.set_files({'name':'network.npz','mimeType':'application/octet-stream','buffer':b'network-fixture'})
  page.get_by_role('button',name='Повторить открытие').wait_for();assert len(context.request.get(base+'/api/motion/list').json()['motions'])==network_count
  page.get_by_role('button',name='Повторить открытие').click();page.wait_for_url('**/motion.html?project_id=*');assert uploaded[-1]==b'network-fixture';assert len(context.request.get(base+'/api/motion/list').json()['motions'])==network_count+1;print('NETWORK RETRY PASS',flush=True)
  context.unroute('**/api/motion/import?*');context.unroute('**/api/motion/config');page.goto(base+'/motion.html',wait_until='domcontentloaded');page.locator('#motion-import-new').wait_for()
  before_count=len(context.request.get(base+'/api/motion/list').json()['motions'])
  with page.expect_file_chooser() as fc:page.locator('#motion-import-new').click()
  fc.value.set_files({'name':'real-error.npz','mimeType':'application/octet-stream','buffer':b'invalid'})
  page.get_by_role('button',name='Подготовить для открытия').wait_for();assert len(context.request.get(base+'/api/motion/list').json()['motions'])==before_count;page.screenshot(path=str(out/'real-server-error.png'))
  print('REAL ERROR',page.locator('#motion-import-status').inner_text(),flush=True)
  assert page.get_by_role('button',name='Подготовить для открытия').is_visible()
  received=[]
  def retry_import(route):
   received.append((route.request.url,route.request.post_data_buffer));route.fulfill(status=200,json={})
  def setup_install(route):
   assert route.request.post_data_json=={'mode':'import'};route.fulfill(status=200,json={'installation':{'status':'running'}})
  context.route('**/api/motion/import?*',retry_import);context.route('**/api/motion/install',setup_install);context.route('**/api/motion/config',lambda route:route.fulfill(status=200,json={'import_ready':True,'installation':{'status':'completed'}}))
  page.get_by_role('button',name='Подготовить для открытия').click();page.wait_for_url('**/motion.html?project_id=*');assert len(received)==1 and received[0][1]==b'invalid' and len(context.request.get(base+'/api/motion/list').json()['motions'])==before_count+1,received
  print('PREPARE AND RETRY PASS',flush=True)
  page.goto(base+'/motion.html',wait_until='domcontentloaded');page.get_by_text('Импорт движения готов',exact=True).first.wait_for();assert page.locator('#setup-install').is_hidden();print('IMPORT-ONLY UI PASS',flush=True)
  def english(route):
   response=route.fetch();route.fulfill(response=response,body=response.text().replace('<html lang="ru"','<html lang="en"'))
  context.route('**/motion.html*',english);page.set_viewport_size({'width':800,'height':700});page.goto(base+'/motion.html',wait_until='domcontentloaded');page.locator('#motion-import-new').wait_for();print('EN DEBUG',page.locator('html').get_attribute('lang'),page.evaluate('() => globalThis.studioEnglish'),page.locator('#motion-import-new').inner_text(),flush=True);assert page.locator('#motion-import-new').inner_text()=='Open motion';page.screenshot(path=str(out/'library-en-compact.png'))
  transition_errors=[];probe=context.new_page();probe.on('pageerror',lambda e:transition_errors.append(str(e)));probe.goto(base+'/motion.html',wait_until='domcontentloaded')
  simulate="""(kind) => {const e=new Event('pagereveal');const error=kind==='abort'?new DOMException('Transition was skipped. Navigation aborted','AbortError'):new Error('unexpected transition test');Object.defineProperty(e,'viewTransition',{value:{ready:Promise.reject(error),finished:Promise.resolve(),waitUntil(){}}});window.dispatchEvent(e);}"""
  probe.evaluate(simulate,'abort');probe.wait_for_timeout(100);assert not transition_errors,transition_errors
  probe.evaluate(simulate,'other');probe.wait_for_timeout(100);assert len(transition_errors)==1 and 'unexpected transition test' in transition_errors[0],transition_errors;probe.close();print('TRANSITION ABORT HANDLING PASS',flush=True)
  assert not errors,errors
  print('UI PASS',json.dumps({'screens':['library.png','import-progress.png'],'requests':len(calls),'gpu':False},ensure_ascii=False))
  context.close();browser.close()
finally:
 service.closing.set();server.shutdown();server.server_close();service.settings.codex.close()
