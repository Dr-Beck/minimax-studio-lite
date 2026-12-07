"""Run with Python, Playwright and Chrome. Simulate video readiness and transfers.
Exercise the actual UI and manual-choice endpoint in a disposable offline copy.
"""
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import json
from playwright.sync_api import sync_playwright
from playwright.sync_api import expect
from urllib.parse import urlsplit
def run(b,url,A,Q,lang,width,height,theme):
    en=lang=='en'
    (A/'data/private/setup-choices.json').unlink(missing_ok=True)
    (A/'data/interface-language.json').write_text(json.dumps(dict(language=lang)))
    p=b.new_page(viewport=dict(width=width,height=height),locale='en-US' if en else 'ru-RU',reduced_motion='reduce',service_workers='block')
    p.set_default_timeout(6400)
    errors=[];actions=[]
    p.on('pageerror',lambda e:errors.append(str(e)))
    s=dict(status='completed',accepted=True,connected=False,video=dict(status='completed',remaining_bytes=0),writer=dict(status='waiting',model='9b',configured=False,manual=False,options=[dict(id='9b',label='Qwen 3.5 9B',remaining_bytes=6600000000),dict(id='27b',label='Qwen 3.8 27B · UD-IQ3_S',remaining_bytes=13000000000)]),engine=dict(status='starting',message='MiniMax запускается…'))
    def installation(name,selected):
        profile=dict(ready=selected,files=[] if selected else [dict(ok=False,name='missing.safetensors',folder='vae')])
        return dict(path='D:/'+name+'/ComfyUI',comfy_path=name,python_path='python',selected=selected,
                    checks=[],profiles=dict(standard=profile,keyframes=profile))
    installations=[installation('Other',False),installation('Studio',True)]
    welcome=[True]
    existing=[dict(id='plain',name='Plain',path='plain.gguf',vision=True,mtp=False),dict(mtp=True,id='local-test',name='Local Qwen',path='D:/Models/Qwen.gguf',vision=True)]
    connected=[]
    base=p.request.get(url+'/api/status?view=1',timeout=18000).json()
    configured=p.request.get(url+'/api/local-writer/status').json()
    configured['settings'].update(provider='local',model='Qwen 3.8 27B')
    def route(r):
        req=r.request;path=urlsplit(req.url).path
        if not req.url.startswith(url+'/'):return r.abort()
        if path=='/api/local-writer/status' and s['writer'].get('configured'):
            data=r.fetch().json()
            data['settings'].update(provider='local',model='Qwen 3.8 27B')
            return r.fulfill(json=data)
        if path=='/api/setup/servers':return r.fulfill(json=dict(servers=[]))
        if path=='/api/local-writer/models':
            response=r.fetch()
            data=response.json()
            data.update(models=existing,gpus=[dict(uuid='GPU-test',name='Test RTX',memory_total_mb=12288,memory_used_mb=1024)])
            return r.fulfill(json=data)
        if path=='/api/local-writer/select':
            connected.append(req.post_data_json)
            s['writer']['configured']=True
            return r.fulfill(json=dict(status='offline'))
        if path=='/api/setup/discover':
            return r.fulfill(json=dict(installations=installations,servers=[]))
        if path=='/api/setup/welcome':
            if req.method=='POST':welcome[0]=False
            return r.fulfill(json=dict(show=welcome[0]))
        if path in ('/api/setup/automatic','/api/setup/prepare'):return r.fulfill(json=s)
        if path=='/api/setup/writer' and req.method=='POST':
            d=req.post_data_json;actions.append(d)
            if d['action']=='manual':
                response=r.fetch()
                assert response.ok
                s['writer']['manual']=response.json()['writer']['manual']
                assert s['writer']['manual']
            else:s['writer'].update(status='running',model=d['model'],manual=False,total_bytes=13000000000,bytes=1800000000)
            return r.fulfill(json=s)
        if path=='/api/status':
            return r.fulfill(json={**base,'renderer':s['engine']})
        if req.method not in ['GET','HEAD'] and (path.startswith('/api/setup/') or path.startswith('/api/engine/') or 'download' in path):
            return r.fulfill(status=409,json={'error':'unexpected'})
        return r.continue_()
    p.route('**/*',route)
    def el(n):return p.locator('#'+n)
    def shot(n):
        if Q:p.screenshot(path=str(Q/(n+'-'+lang+'-'+str(width)+'.png')),animations='disabled')
    def load():
        p.goto(url+'/',wait_until='domcontentloaded')
        p.wait_for_selector('#flowers-writer summary')
        if theme:p.evaluate("t=>document.documentElement.dataset.theme=t",theme)
        p.wait_for_timeout(850)
    def hit(loc):
        return loc.evaluate("""n=>{let r=n.getBoundingClientRect(),e=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return [n.contains(e),e?.id,e?.className,r.x,r.y,r.width,r.height]}""")
    load()
    summary=p.locator('#flowers-writer summary')
    choose=p.locator('.flowers-writer-panel button').last
    expect(el('connections-dialog')).to_be_visible()
    expect(el('guide-use-existing')).to_be_visible()
    expect(el('guide-writer-models')).not_to_be_visible()
    picker=el('guide-existing-choice')
    expect(picker.locator('option:checked')).to_contain_text('MTP')
    picker.select_option('1')
    expect(el('guide-existing-list').locator('small')).to_contain_text('MTP')
    picker.select_option('0')
    expect(el('guide-existing-list').locator('small')).to_be_hidden()
    shot('existing')
    el('guide-use-existing').click()
    expect(el('guide-existing')).not_to_be_visible()
    assert connected==[dict(model='local-test')] and not actions
    s['writer']['configured']=False
    existing.pop()
    welcome[0]=True;load()
    expect(el('guide-writer-models')).to_be_visible()
    expect(el('guide-use-existing')).to_be_hidden()
    el('guide-existing-choice').select_option('0')
    expect(el('guide-existing-list').locator('small')).to_contain_text('MTP')
    expect(el('guide-use-existing')).to_be_visible()
    existing.clear()
    welcome[0]=True;load()
    expect(p.locator('#guide-writer-models button')).to_have_count(2)
    expect(el('guide-writer-models')).to_be_visible()
    expect(el('guide-confirmed')).to_contain_text('files found' if en else 'на месте')
    expect(el('guide-confirmed')).not_to_contain_text('running' if en else 'работает')
    shot('resume')
    el('guide-open').click()
    assert not actions
    welcome[0]=True;load()
    expect(el('connections-dialog')).to_be_visible()
    el('guide-writer-manual').click()
    expect(el('connections-dialog')).not_to_be_visible()
    assert actions==[dict(action='manual')]
    assert json.loads((A/'data/private/setup-choices.json').read_bytes())['writer_manual'] is True
    welcome[0]=True;load()
    expect(el('connections-dialog')).not_to_be_visible()
    summary.click()
    expect(p.locator('#guide-writer-models button')).to_have_count(2)
    expect(el('guide-writer-models')).to_be_visible()
    assert not el('guide-writer-action').is_visible()
    shot('choice')
    p.locator('#guide-writer-models button[data-model="27b"]').click()
    expect(el('guide-writer-action')).to_have_text('Pause' if en else 'Пауза')
    assert actions[-1]==dict(action='start',model='27b'),actions
    s.update(connected=True,engine=dict(status='ready'))
    p.evaluate("dispatchEvent(new Event('studio:check-transfers'))")
    expect(el('guide-confirmed')).to_contain_text('Engine running' if en else 'Движок работает')
    expect(el('guide-video-action')).not_to_be_visible()
    shot('ready')
    p.locator('#guide-settings > summary').click()
    p.locator('#guide-engine > summary').click()
    expect(el('selected-engine')).to_contain_text('✓')
    expect(el('selected-engine')).to_contain_text('D:/Studio/')
    expect(el('selected-engine')).to_have_class('connection-card engine-confirmed')
    expect(el('selected-engine').locator('button')).to_have_count(0)
    expect(el('other-engines').locator('.missing-model').first).not_to_be_visible()
    expect(el('other-engines').locator('.installation-download')).not_to_be_visible()
    el('selected-engine').evaluate("e=>e.scrollIntoView({block:'center'})")
    shot('selected')
    assert el('selected-engine').evaluate("e=>getComputedStyle(e).color") == el('guide-confirmed').evaluate("e=>getComputedStyle(e).color")
    p.locator('#other-engines > summary').click()
    expect(el('other-engines').locator('.missing-model').first).to_be_visible()
    expect(el('other-engines').locator('.installation-download')).to_be_visible()
    p.locator('#other-engines > summary').click()
    installations[0]['selected'],installations[1]['selected']=True,False
    p.evaluate("dispatchEvent(new Event('studio:models-changed'))")
    expect(el('selected-engine')).to_contain_text('D:/Other/')
    expect(el('guide-confirmed')).not_to_be_visible()
    expect(el('selected-engine')).not_to_contain_text('✓')
    installations[0]['selected'],installations[1]['selected']=False,True
    p.evaluate("dispatchEvent(new Event('studio:models-changed'))")
    expect(el('selected-engine')).to_contain_text('D:/Studio/')
    p.locator('#guide-settings > summary').click()
    s.update(connected=False,engine=dict(status='error',message='Test'))
    p.evaluate("dispatchEvent(new Event('studio:check-transfers'))")
    expect(el('guide-confirmed')).to_contain_text('files found' if en else 'на месте')
    expect(el('guide-confirmed')).not_to_contain_text('running' if en else 'работает')
    s.update(connected=True,engine=dict(status='ready'))
    p.evaluate("dispatchEvent(new Event('studio:check-transfers'))")
    el('guide-open').click()
    s['writer'].update(status='completed',configured=True)
    welcome[0]=True;load()
    expect(el('connections-dialog')).not_to_be_visible()
    expect(summary).to_contain_text('Qwen 3.8 27B')
    summary.click();p.wait_for_timeout(180);shot('panel')
    print(lang,width,theme,hit(choose),flush=True)
    assert hit(choose)[0]
    choose.click();expect(el('local-writer-dialog')).to_be_visible()
    el('lw-tab-builtin').click()
    for name in ['lw-device','lw-context','lw-kv']:expect(el(name)).to_be_visible()
    expect(el('lw-kv')).to_have_value('auto')
    expect(el('lw-kv').locator('option:checked')).to_contain_text('Q4')
    shot('device')
    with p.expect_response('**/api/local-writer/options') as saved:el('lw-kv').select_option('q8_0')
    assert saved.value.ok
    cfg=p.request.get(url+'/api/local-writer/status').json()['settings']
    assert cfg['builtin_kv_auto'] is False and cfg['builtin_kv_cache']=='q8_0'
    with p.expect_response('**/api/local-writer/options') as saved:el('lw-kv').select_option('auto')
    assert saved.value.ok
    assert p.request.get(url+'/api/local-writer/status').json()['settings']['builtin_kv_auto'] is True
    el('lw-close').click()
    # Real progress preference endpoint, simulated job. Keep Stop accessible.
    job=dict(id='qa',status='running',workspace='video',project_title='Glass Ball Impact',owned=True,
             message='Generating video' if en else 'Генерация видео',step=2,steps=6,progress=.33,
             created_at=time.strftime('%Y-%m-%dT%H:%M:%SZ',time.gmtime(time.time()-59)),generation=dict(model='H3',steps=6))
    def show():
        p.evaluate("job=>window.studioProgress.update({jobs:[job],recent_jobs:[]})",job)
    p.request.post(url+'/api/ui/progress',data=dict(compact=True))
    load();show()
    expect(el('progress-brief')).to_be_visible()
    expect(el('studio-progress-cancel')).to_be_visible()
    expect(el('progress-brief')).to_contain_text('33%')
    assert el('studio-progress').bounding_box()['height']<56,el('studio-progress').bounding_box()
    shot('slim')
    with p.expect_response('**/api/ui/progress') as response:el('progress-fold').click()
    assert response.value.ok
    expect(el('studio-progress-title')).to_be_visible()
    stage='Face refinement' if en else 'Рефайн лица'
    job.update(project_title='Bowling' if en else 'Боулинг. Разбиваясь',message=stage,stage=stage,
               features=[dict(key=k,label=v,state='active',detail=v) for k,v in [('face','FACE'),('lora','LoRA'),('color','C-CORRECT')]],
               generation_mode=dict(text='Text → video' if en else 'Текст → видео'))
    show()
    expect(el('studio-progress-message')).to_have_text(stage)
    expect(el('studio-progress-detail')).not_to_contain_text(stage)
    assert hit(el('studio-progress-cancel'))[0]
    shot('expanded')
    job.update(project_title='Long title '*24)
    show()
    assert el('studio-progress').evaluate('e=>e.scrollWidth<=e.clientWidth+1')
    assert hit(el('studio-progress-cancel'))[0]
    job.update(project_title='Glass Ball Impact')
    load();show()
    expect(el('progress-brief')).not_to_be_visible()
    el('progress-fold').click()
    expect(el('progress-brief')).to_be_visible()
    job.update(writer_waiting=True,writer_started_at=job['created_at'],writer_progress=dict(
        phase='generating',devices=['NVIDIA GeForce RTX 5070 Ti Laptop GPU'],context=110592,kv_cache='q4_0',tokens_per_second=37))
    show()
    expect(el('progress-brief')).to_contain_text('Q4_0')
    shot('writing')
    job.update(status='failed',message='Test error')
    show()
    expect(el('progress-brief')).not_to_be_visible()
    expect(el('studio-progress-message')).to_contain_text('Test error')
    gpu=p.locator('#flowers-gpu summary')
    if gpu.is_visible():
        gpu.click();p.wait_for_timeout(150)
        panel=p.locator('.flowers-gpu-panel')
        if panel.is_visible():assert hit(panel)[0],hit(panel)
    assert not errors,errors
    p.unroute_all(behavior='wait')
    p.close()

def main():
    source=Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory)
        app=root/'app'
        app.mkdir()
        for name in ('app.py','VERSION','DISTRIBUTION_VERSION','MODEL_DOWNLOADS.json'):
            shutil.copyfile(source/name,app/name)
        for name in ('studio','frontend'):
            shutil.copytree(source/name,app/name,ignore=shutil.ignore_patterns('__pycache__'))
        (app/'data/private').mkdir(parents=True)
        (app/'data/settings.json').write_text('{"auto_discover":false}')
        (app/'BUILD.json').write_text(json.dumps(dict(version=(app/'VERSION').read_text().strip(),edition='lite')))
        # Fixture for the post-consent page. No downloads or model execution.
        (app/'data/private/h3-terms-v1.accepted').write_text('h3-2026-08-02-v1')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port=sock.getsockname()[1]
        url='http://127.0.0.1:'+str(port)
        env=dict(os.environ,USERPROFILE=directory,HOME=directory,MINIMAX_QA_WORK=str(root),CUDA_VISIBLE_DEVICES='-1',PYTHONUTF8='1',TEMP=directory,TMP=directory)
        with subprocess.Popen([sys.executable,'-B','app.py','--port',str(port)],cwd=app,env=env,
                                                                                                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as server:
            try:
                for _ in range(80):
                    if server.poll() is not None:raise RuntimeError('Studio stopped')
                    try:
                        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url+'/api/status',timeout=5):break
                    except OSError:time.sleep(.15)
                else:raise RuntimeError('Studio did not start')
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(channel='chrome',headless=True,args=['--no-proxy-server'])
                    try:
                        for args in [('ru',1280,720,None),('ru',1024,600,None),('en',1366,768,None),('en',960,540,'dark')]:
                            run(browser,url,app,None,*args)
                    finally:browser.close()
            finally:
                if server.poll() is None:server.terminate()

if __name__=='__main__':main()
