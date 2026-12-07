"""Disposable localhost UI test. Optional argument: source directory of delivered build."""
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from contextlib import nullcontext

from playwright.sync_api import sync_playwright, expect


def main():
    source = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]
    runtime_python = Path(__file__).resolve().parents[5] / 'python' / 'python.exe'
    runtime_python = Path(os.environ.get('STUDIO_TEST_PYTHON', str(runtime_python)))
    # Supervisor owns this tree and removes it after its child processes exit.
    with nullcontext(tempfile.mkdtemp()) as directory:
        root = Path(directory)
        app = root / 'app'
        app.mkdir()
        for name in ('app.py', 'VERSION', 'DISTRIBUTION_VERSION', 'MODEL_DOWNLOADS.json'):
            shutil.copyfile(source / name, app / name)
        for name in ('studio', 'frontend'):
            shutil.copytree(source / name, app / name, ignore=shutil.ignore_patterns('__pycache__'))
        (app / 'data/private').mkdir(parents=True)
        (app / 'data/settings.json').write_text('{"auto_discover":false}')
        (app / 'BUILD.json').write_text(json.dumps({'version': (app/'VERSION').read_text().strip(), 'edition': 'lite'}))
        (app / 'data/private/h3-terms-v1.accepted').write_text('h3-2026-08-02-v1')
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
        url = f'http://127.0.0.1:{port}'
        env = dict(os.environ, USERPROFILE=directory, HOME=directory, MINIMAX_QA_WORK=str(root), CUDA_VISIBLE_DEVICES='-1', PYTHONUTF8='1', TEMP=directory, TMP=directory)
        with subprocess.Popen([str(runtime_python), '-B', 'app.py', '--port', str(port)], cwd=app, env=env,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as server:
            try:
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                for _ in range(80):
                    if server.poll() is not None: raise RuntimeError('Studio stopped')
                    try:
                        opener.open(url+'/api/status', timeout=5).close(); break
                    except OSError: time.sleep(.15)
                else: raise RuntimeError('Studio did not start')
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(channel='chrome', headless=True, args=['--no-proxy-server'])
                    try:
                        for lang in ('ru', 'en'):
                            (app/'data/interface-language.json').write_text(json.dumps({'language':lang}))
                            page = browser.new_page(viewport={'width': 960, 'height':540})
                            errors=[]
                            page.on('pageerror', lambda error: errors.append(str(error)))
                            page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(url+'/') else route.abort())
                            page.route('**/api/setup/welcome', lambda route: route.fulfill(json={'show':False}))
                            html=page.request.get(url+'/')
                            assert 'no-store' in html.headers.get('cache-control','')
                            app_js=page.request.get(url+'/app.js')
                            assert 'must-revalidate' in app_js.headers.get('cache-control','') and 'clone-project' in app_js.text()
                            styles=page.request.get(url+'/workspace-controls.css')
                            assert 'must-revalidate' in styles.headers.get('cache-control','') and '#clone-dialog' in styles.text()
                            response = page.request.post(url+'/api/projects', data={'title':'Source '+lang, 'scene_count':2, 'scene_duration':8})
                            assert response.ok, response.text()
                            project=response.json()
                            response=page.request.put(url+'/api/projects/'+project['id'], data={'revision':project['revision'], 'plan':'Plan', 'scenes':[{'index':0,'description':'Scene one','prompt':'Prompt one','steps':4},{'index':1,'description':'Scene two','prompt':'Prompt two','steps':8}]})
                            assert response.ok, response.text()
                            page.goto(url+'/?project='+project['id'], wait_until='domcontentloaded')
                            expect(page.locator('#project-title')).to_have_text('Source '+lang, timeout=20000)
                            expect(page.locator('#clone-project')).to_be_visible()
                            page.locator('#clone-project').click()
                            dialog=page.locator('#clone-dialog'); expect(dialog).to_be_visible()
                            expect(dialog.locator('p').nth(1)).to_contain_text('0.6', timeout=15000)
                            expect(dialog.locator('p').nth(1)).to_contain_text('4')
                            expect(dialog.locator('p').nth(1)).to_contain_text('8')
                            bounds=dialog.locator('button[type=submit]').bounding_box()
                            assert bounds and bounds['y'] >= 0 and bounds['y']+bounds['height'] <= 540, bounds
                            if os.environ.get('STUDIO_TEST_SCREENSHOT_DIR'):
                                page.screenshot(path=str(Path(os.environ['STUDIO_TEST_SCREENSHOT_DIR']) / ('clone-dialog-'+lang+'.png')))
                            assert page.locator('#clone-dialog [name=steps]').input_value()==''
                            assert page.locator('#clone-dialog [name=resolution]').input_value()==''
                            assert page.locator('#clone-dialog [name=aspect]').get_attribute('placeholder')=='16:9'
                            page.locator('#clone-dialog [name=aspect]').fill('9:16')
                            if os.environ.get('STUDIO_TEST_SCREENSHOT_DIR'):
                                page.screenshot(path=str(Path(os.environ['STUDIO_TEST_SCREENSHOT_DIR']) / ('clone-dialog-changed-'+lang+'.png')))
                            page.locator('#clone-dialog [name=title]').fill('Copy '+lang)
                            page.locator('#clone-dialog button[type=submit]').click()
                            expect(dialog).not_to_be_visible(timeout=20000)
                            expect(page.locator('#project-title')).to_have_text('Copy '+lang)
                            listing=page.request.get(url+'/api/projects').json()['projects']
                            copied=next(row for row in listing if row['title']=='Copy '+lang)
                            result_project=page.request.get(url+'/api/projects/'+copied['id']).json()
                            assert result_project['aspect_ratio']=='9:16'
                            assert [scene['steps'] for scene in result_project['scenes']]==[4,8]
                            assert page.request.get(url+'/api/projects/'+project['id']).json()['aspect_ratio']=='16:9'
                            assert not errors, errors
                            print('clone UI passed',lang)
                            page.close()
                    finally: browser.close()
            finally:
                if server.poll() is None: server.terminate(); server.wait(timeout=10)


if __name__ == '__main__': main()
