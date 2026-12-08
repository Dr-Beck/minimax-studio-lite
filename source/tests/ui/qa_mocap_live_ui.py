import sys, os, shutil, threading, json, argparse, hashlib
from urllib.parse import urlparse, parse_qs
from pathlib import Path
parser=argparse.ArgumentParser();parser.add_argument('--source',default=os.environ.get('MINIMAX_QA_SOURCE'));parser.add_argument('--screens');parser.add_argument('--kimodo',required=True);parser.add_argument('--fbx',required=True);parser.add_argument('--take',required=True);parser.add_argument('--preview-only',action='store_true');parser.add_argument('--import-only',action='store_true');args=parser.parse_args()
locations=[p for base in (Path(__file__).resolve().parent,*Path(__file__).resolve().parents) for p in (base,base/'source')]
PACKAGE=Path(args.source).resolve() if args.source else next((p for p in locations if (p/'frontend/motion.html').is_file() and (p/'studio/http.py').is_file()),None)
if PACKAGE is None:parser.error('Pass --source pointing to the Studio source directory')
ROOT=Path(os.environ.get('MINIMAX_QA_ROOT',str(PACKAGE))).resolve()
sys.path.insert(0,str(PACKAGE));sys.path.insert(1,str(ROOT));os.environ['PYTHONDONTWRITEBYTECODE']='1'
from scripts.qa_runtime import qa_root
from studio.http import StudioHTTPServer
from studio.service import Service
from studio.storage import atomic_json
from playwright.sync_api import sync_playwright
work=qa_root(ROOT)/'mocap-live-ui';work.mkdir();shutil.copytree(PACKAGE/'frontend',work/'frontend');shutil.copy2(PACKAGE/'VERSION',work/'VERSION')
atomic_json(work/'data/settings.json',{'setup_completed':True,'auto_discover':False,'agent_control_enabled':False})
atomic_json(work/'data/private/motion-local.json',({'root':'','import_root':str(Path(args.kimodo).resolve()),'confirmed':True} if args.import_only else {'root':str(Path(args.kimodo).resolve()),'confirmed':True}))
first_install=os.environ.get('MOCAP_QA_FIRST_INSTALL')=='1'
if first_install:
 assert not (work.parent/'Kimodo-Import').exists()
 atomic_json(work/'data/private/motion-local.json',{'root':''})
service=Service(work,agent_mode=True);service.discovery.servers=lambda:[];service.engine.status=lambda *a,**k:{'status':'offline','message':'QA'}
server=StudioHTTPServer(('127.0.0.1',0),service);threading.Thread(target=server.serve_forever,daemon=True).start();base=f'http://127.0.0.1:{server.server_port}'
out=Path(args.screens).resolve() if args.screens else PACKAGE.parent/'ui-check';out.mkdir(parents=True,exist_ok=True)
fbx=Path(args.fbx).resolve()
try:
 with sync_playwright() as pw:
  browser=pw.chromium.launch(channel='chrome',headless=True,args=['--disable-gpu','--disable-background-networking','--disable-extensions'])
  context=browser.new_context(viewport={'width':1366,'height':900},locale='ru');page=context.new_page();page.set_default_timeout(120000);errors=[];page.on('pageerror',lambda e: errors.append(str(e)))
  page.goto(base+'/motion.html',wait_until='domcontentloaded');page.locator('#motion-import-new').wait_for()
  if args.import_only and not first_install:
   config=context.request.get(base+'/api/motion/config').json();assert config['root']=='' and config['import_ready'] and not config['free_ready'],config
   page.get_by_text('Импорт движения готов',exact=True).first.wait_for();print('IMPORT-ONLY CONFIG PASS',flush=True)
  with page.expect_file_chooser() as fc:page.locator('#motion-import-new').click()
  fc.value.set_files(str(fbx))
  if first_install:
   page.wait_for_timeout(1600)
   page.screenshot(path=str(out/'before-install.png'))
   print(page.locator('#motion-import-status').text_content(),errors,flush=True)
   page.get_by_role('button',name='Подготовить для открытия',exact=True).click(timeout=30000)
   page.screenshot(path=str(out/'preparing.png'))
   for _ in range(1200):
    if '?project_id=' in page.url:break
    status=page.locator('#motion-import-status').inner_text()
    if _%20==0:print(status,flush=True)
    if 'Повторить подготовку' in status or 'Повторить открытие' in status:raise RuntimeError(status)
    page.wait_for_timeout(1000)
   config=context.request.get(base+'/api/motion/config').json()
   assert config['import_ready'] and not config['free_ready'],config
   print('FRESH INSTALL PASS',flush=True)
  page.wait_for_url('**/motion.html?project_id=*')
  page.wait_for_function("() => !document.querySelector('#motion-import-selection').hidden || !document.querySelector('#motion-import-info').hidden || document.querySelector('#motion-import-status').dataset.error === 'true'",timeout=420000)
  if page.locator('#motion-import-selection').is_visible():
   opts=page.locator('#motion-import-take option');print('TAKES',opts.all_text_contents(),flush=True)
   page.locator('#motion-import-take').select_option(value=args.take);page.locator('#motion-import-start').fill('0');page.locator('#motion-import-end').fill('6');page.screenshot(path=str(out/'real-fbx-selection.png'));page.locator('#motion-import-continue').click()
  else: print('SINGLE NONEMPTY TAKE AUTO-SELECTED',flush=True)
  print('RENDER STARTED',flush=True)
  page.wait_for_function("() => document.querySelector('#motion-import-info').textContent.includes('Из файла') || document.querySelector('#motion-import-status').dataset.error === 'true'",timeout=420000)
  status=page.locator('#motion-import-status').inner_text();print('RENDER STATUS',status,flush=True)
  assert page.locator('#motion-import-status').get_attribute('data-error')!='true',status
  page.locator('#main-video').wait_for(state='visible',timeout=120000)
  if '6 с' not in page.locator('#motion-import-info').inner_text():
   page.locator('#motion-import-range-title').click();page.locator('#motion-import-range-start').fill('0');page.locator('#motion-import-range-end').fill('6');page.locator('#motion-import-range-apply').click();page.wait_for_function("() => document.querySelector('#motion-import-info').textContent.includes('6 с') || document.querySelector('#motion-import-status').dataset.error === 'true'",timeout=420000);assert page.locator('#motion-import-status').get_attribute('data-error')!='true';page.locator('#motion-import-range-title').click()
  page.wait_for_function("() => document.querySelector('#main-video').readyState >= 2",timeout=120000)
  page.locator('#main-video').scroll_into_view_if_needed();page.screenshot(path=str(out/'real-fbx-preview.png'));url=page.url
  print('PREVIEW READY',url,flush=True)
  if args.preview_only:
   assert page.locator('#motion-import-character').is_visible();context.close();browser.close();sys.exit(0)
  page.reload(wait_until='domcontentloaded');page.locator('#main-video').wait_for(state='visible',timeout=120000);page.wait_for_function("() => document.querySelector('#main-video').readyState >= 2",timeout=120000)
  page.locator('#main-video').scroll_into_view_if_needed();page.screenshot(path=str(out/'real-fbx-reopened.png'));print('REOPENED',flush=True)
  page.locator('#motion-import-camera').click();canvas=page.locator('canvas.pose-orbiting');box=canvas.bounding_box();assert box
  page.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2);page.mouse.down();page.mouse.move(box['x']+box['width']/2+80,box['y']+box['height']/2+10,steps=6);page.mouse.up()
  page.get_by_role('button',name='Поставить камеру здесь',exact=True).click();page.locator('#save').click();page.wait_for_function("() => !document.querySelector('#render').disabled",timeout=120000);before=page.locator('#main-video').get_attribute('src');page.locator('.preview-details > summary').click();page.locator('#render').click();print('CAMERA RECALC',flush=True)
  page.wait_for_function("old => document.querySelector('#main-video').getAttribute('src') !== old || document.querySelector('#status').dataset.error === 'true'",arg=before,timeout=420000)
  status=page.locator('#status').inner_text();print('CAMERA STATUS',status,flush=True);assert page.locator('#status').get_attribute('data-error')!='true',status
  page.wait_for_function("() => document.querySelector('#main-video').readyState >= 2",timeout=120000);page.locator('#main-video').scroll_into_view_if_needed();page.screenshot(path=str(out/'real-fbx-camera.png'))
  assert page.locator('#motion-direct-options').is_hidden();assert page.locator('#story-video').is_enabled()
  page.locator('#motion-import-range-title').click();page.locator('#motion-import-range-start').fill('1');page.locator('#motion-import-range-end').fill('3');page.locator('#motion-import-range-apply').click();print('RANGE RECALC',flush=True)
  page.wait_for_function("() => document.querySelector('#motion-import-info').textContent.includes('2 с') || document.querySelector('#motion-import-status').dataset.error === 'true'",timeout=420000)
  assert page.locator('#motion-import-status').get_attribute('data-error')!='true',page.locator('#motion-import-status').inner_text();page.locator('#main-video').scroll_into_view_if_needed();page.screenshot(path=str(out/'real-fbx-range.png'));print('RANGE READY',flush=True)
  pid=parse_qs(urlparse(page.url).query)['project_id'][0]
  def current():return context.request.get(base+'/api/motion',params={'project_id':pid,'scene_index':0}).json()
  def pose(view):return context.request.get(base+view['render']['pose_samples_url']).json()['joints']
  initial=current();source=service.store.project_dir(pid)/initial['import']['source_path'];digest=hashlib.sha256(source.read_bytes()).hexdigest();before_pose=pose(initial);before_token=initial['render']['token']
  page.locator('#pose-edit-toggle').click();handle=page.locator('[data-pose-handle=LeftHand]');handle.wait_for(state='visible');handle.focus()
  for i in range(8):handle.press('Shift+ArrowUp')
  page.screenshot(path=str(out/'real-fbx-pose-edit.png'));page.get_by_role('button',name='Сохранить и пересчитать макет').click();print('POSE RECALC',flush=True)
  page.wait_for_function("old => {const v=document.querySelector('#main-video');return v.getAttribute('src') && !v.getAttribute('src').includes(encodeURIComponent(old));}",arg=before_token,timeout=420000)
  changed=current();after_pose=pose(changed);assert changed['scene']['pose_edits'];assert before_pose!=after_pose;assert hashlib.sha256(source.read_bytes()).hexdigest()==digest
  page.locator('#undo').click();page.wait_for_function("() => !document.querySelector('#render').disabled",timeout=120000);prior=page.locator('#main-video').get_attribute('src');page.locator('#render').click();print('UNDO RECALC',flush=True)
  page.wait_for_function("old => document.querySelector('#main-video').getAttribute('src') !== old || document.querySelector('#status').dataset.error === 'true'",arg=prior,timeout=420000)
  restored=current();assert not restored['scene']['pose_edits'];assert pose(restored)==before_pose;assert hashlib.sha256(source.read_bytes()).hexdigest()==digest
  page.locator('#main-video').scroll_into_view_if_needed();page.screenshot(path=str(out/'real-fbx-pose-restored.png'));print('POSE AND UNDO PASS',flush=True)
  assert not errors,errors;print('LIVE UI PASS',flush=True);context.close();browser.close()
finally:
 if first_install:
  log=work.parent/'Kimodo-Import/install.log'
  if log.exists():shutil.copyfile(log,out/'install.log')
 service.closing.set();server.shutdown();server.server_close();service.settings.codex.close()
