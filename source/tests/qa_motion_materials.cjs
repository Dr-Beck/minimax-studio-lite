'use strict';
const fs=require('fs'),path=require('path'),{spawn}=require('child_process'),assert=require('assert');
const [home,pid,scene,profile,file,video,report]=process.argv.slice(2),pause=ms=>new Promise(r=>setTimeout(r,ms));
(async()=>{const active=path.join(profile,'DevToolsActivePort');const chrome=spawn('C:/Program Files/Google/Chrome/Application/chrome.exe',['--headless=new','--disable-gpu','--no-first-run','--disable-background-networking','--disable-extensions','--remote-debugging-port=0','--user-data-dir='+profile,'about:blank'],{windowsHide:true,stdio:'ignore'});let ws;
try{for(let i=0;i<150&&!fs.existsSync(active);i++)await pause(100);const port=Number(fs.readFileSync(active,'utf8').split('\n')[0]);const tab=(await(await fetch('http://127.0.0.1:'+port+'/json/list')).json()).find(x=>x.type==='page');ws=new WebSocket(tab.webSocketDebuggerUrl);await new Promise((ok,fail)=>{ws.onopen=ok;ws.onerror=fail});let seq=0;const pending=new Map();ws.onmessage=e=>{const x=JSON.parse(e.data),p=pending.get(x.id);if(p){pending.delete(x.id);x.error?p.reject(Error(x.error.message)):p.resolve(x.result)}};const call=(method,params={})=>new Promise((resolve,reject)=>{pending.set(++seq,{resolve,reject});ws.send(JSON.stringify({id:seq,method,params}))});const js=async expression=>{const r=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value};
 await call('Emulation.setDeviceMetricsOverride',{width:1440,height:1000,deviceScaleFactor:1,mobile:false});
 const shot=async name=>{await pause(350);const result=await call('Page.captureScreenshot',{format:'png'});fs.writeFileSync(path.join(report,name+'.png'),Buffer.from(result.data,'base64'));};
 await call('Page.navigate',{url:home+'/'});
 for(let i=0;i<150;i++){if(await js("document.readyState==='complete' && typeof selectProject==='function' && state.online"))break;await pause(100);if(i===149)throw Error('Video workspace did not load');}
 await js(`selectProject(${JSON.stringify(pid)})`);await js("state.scene=1;state.tab='scenes';render()");await shot('01-part');
 await js("document.getElementById('open-studio-motion').click()");
 for(let i=0;i<150;i++){if(await js("document.readyState==='complete' && !!document.querySelector('#motion-scene-context input[type=file]')"))break;await pause(100);if(i===149)throw Error('Materials did not load: '+await js("JSON.stringify({url:location.href,ready:document.readyState,context:!!document.querySelector('#motion-scene-context'),install:typeof installMotionMaterials,video:typeof studioVideoCrop,body:document.body.innerText.slice(0,600)})"));}
 for(let i=0;i<100;i++){if(await js("document.getElementById('status').textContent!=='Загрузка сцены…' && !!document.getElementById('main-video').getAttribute('src')"))break;await pause(100);if(i===99)throw Error('Motion scene did not finish loading');}
 assert((await js("document.querySelector('#motion-scene-context h2').textContent")).includes('2'));
 // Kimodo receives the shared Input library from studio-chrome.html.
 await js("document.getElementById('input-folder-open').click()");
 assert.equal(await js("document.querySelectorAll('dialog.input-library-dialog[open]').length"),1);
 await js("document.querySelector('dialog.input-library-dialog .section-heading button').click()");
 assert.equal(await js("document.querySelectorAll('dialog.input-library-dialog').length"),0);
 await js("document.getElementById('motion-scene-context').scrollIntoView({block:'start'});window.scrollBy(0,-150)");await shot('02-motion-target');
 await js("document.querySelector('#story-brief').value='Мужчина делает сальто назад';document.querySelector('#story-brief').scrollIntoView({block:'center'})");await shot('03-motion-description');
 await js("document.querySelector('#motion-scene-context details').open=true;document.querySelector('#motion-scene-context input[placeholder]').value='Внешность героя'");
 const root=await call('DOM.getDocument'),input=await call('DOM.querySelector',{nodeId:root.root.nodeId,selector:'#motion-scene-context input[type=file]'});await call('DOM.setFileInputFiles',{nodeId:input.nodeId,files:[file]});
 for(let i=0;i<150;i++){const text=await js("document.querySelector('#motion-scene-context section [role=status]')?.textContent||''");if(text.includes('добавлен'))break;if(text&&/ошиб|не удалось|не найден/i.test(text))throw Error(text);await pause(100);if(i===149)throw Error('Upload did not complete: '+text);}
 assert(await js("document.querySelector('#motion-scene-context').textContent.includes('fixture.png')"));
 await js("document.querySelector('#motion-scene-context').scrollIntoView({block:'start'})");await shot('04-image');
 const fileNode=await call('DOM.querySelector',{nodeId:(await call('DOM.getDocument')).root.nodeId,selector:'#motion-scene-context input[type=file]'});await call('DOM.setFileInputFiles',{nodeId:fileNode.nodeId,files:[video]});
 for(let i=0;i<100;i++){if(await js("document.querySelector('.video-reference-dialog')?.open && !document.querySelector('.video-reference-dialog [data-save]').disabled"))break;await pause(100);if(i===99)throw Error('Video reference editor did not open');}
 await js("{const endInput=document.querySelector('.video-reference-dialog [data-end]');endInput.value='3';endInput.dispatchEvent(new Event('input',{bubbles:true}));endInput.dispatchEvent(new Event('change',{bubbles:true}))}");await shot('05-video-selection');await js("document.querySelector('.video-reference-dialog [data-save]').click()");
 for(let i=0;i<200;i++){if(await js("document.querySelector('#motion-scene-context').textContent.includes('02-motion-reference.mp4')"))break;await pause(100);if(i===199)throw Error('Video upload: '+await js("document.querySelector('#motion-scene-context section [role=status]')?.textContent"));}
 await js("[...document.querySelectorAll('#motion-scene-context details')].find(x=>x.querySelector(':scope > summary')?.textContent==='Моды персонажей').open=true");
 for(let i=0;i<100;i++){if(await js("[...document.querySelectorAll('#motion-scene-context label')].some(x=>x.textContent.includes('Тестовый герой'))"))break;await pause(100);if(i===99)throw Error('Character library did not load');}
 await js("[...document.querySelectorAll('#motion-scene-context label')].find(x=>x.textContent.includes('Тестовый герой')).querySelector('input').click();[...document.querySelectorAll('#motion-scene-context label')].find(x=>x.textContent==='Роль').querySelector('input').value='Путешественник';[...document.querySelectorAll('#motion-scene-context label')].find(x=>x.textContent==='Роль').querySelector('input').dispatchEvent(new Event('input',{bubbles:true}));[...document.querySelectorAll('#motion-scene-context button')].find(x=>x.textContent==='Сохранить персонажей').click()");
 for(let i=0;i<100;i++){if(await js("document.querySelector('#motion-scene-context section [role=status]')?.textContent==='Персонажи сохранены.'"))break;await pause(100);if(i===99)throw Error('Character selection was not saved');}
 for(let i=0;i<100;i++){if(await js("!document.querySelector('#motion-scene-context .lora-add')?.disabled"))break;await pause(100);if(i===99)throw Error('LoRA catalog did not load');}
 await js("document.querySelector('#motion-scene-context .lora-add').click();const s=document.querySelector('#motion-scene-context .lora-choices select');s.value='fixture.safetensors';s.dispatchEvent(new Event('change',{bubbles:true}))");
 for(let i=0;i<100;i++){if(await js("document.querySelector('#motion-scene-context .lora-choices input') && !document.querySelector('#motion-scene-context .lora-choices input').disabled"))break;await pause(100);if(i===99)throw Error('LoRA selection not saved');}
 await js("const i=document.querySelector('#motion-scene-context .lora-choices input');i.value='0.7';i.dispatchEvent(new Event('change',{bubbles:true}))");
 for(let i=0;i<100;i++){const p=await js(`fetch('/api/projects/${pid}').then(r=>r.json())`);if(p.scenes[1].generation?.extra_loras?.[0]?.strength===0.7)break;await pause(100);if(i===99)throw Error('LoRA strength not saved');}
 await js("document.querySelector('#motion-scene-context').scrollIntoView({block:'start'})");await shot('06-materials');
 await js("document.querySelector('#motion-scene-context .generation-lora').scrollIntoView({block:'center'})");await shot('06b-lora');
 assert(await js("[...document.querySelectorAll('h2')].some(x=>x.textContent==='Сравнить стык')"));
 await js("[...document.querySelectorAll('h2')].find(x=>x.textContent==='Сравнить стык').scrollIntoView({block:'start'});window.scrollBy(0,-145);[...document.querySelectorAll('button')].find(x=>x.textContent==='Распознать позу').click()");
 for(let i=0;i<200;i++){if(await js("document.body.innerText.includes('Положение суставов оценено по видео')"))break;await pause(100);if(i===199)throw Error('Pose analysis did not complete: '+await js("document.getElementById('status').textContent"));}
 assert(await js("(()=>{const c=document.querySelector('.boundary-observation-stage canvas');return [...c.getContext('2d').getImageData(0,0,c.width,c.height).data].some((v,i)=>i%4===3&&v>0)})()"));await shot('07-comparison');
 assert.equal(await js("document.getElementById('story-video').textContent"),'Создать новый дубль части 2');
 assert.equal(await js("document.getElementById('movie-duration').value"),'15');
 assert.equal(await js("document.getElementById('motion-full-steps').checked"),false);
 await js("document.getElementById('motion-full-steps').click();document.getElementById('story-video').scrollIntoView({block:'center'})");
 await pause(300);await shot('07b-motion-quality');
 await js("window.__motionRequests=[];window.__originalFetch=window.fetch;window.fetch=async (url,options)=>{if(url==='/api/motion/action'&&options?.body){const body=JSON.parse(options.body);window.__motionRequests.push(body);if(body.boundary_frame_fallback)return new Response(JSON.stringify({error:'Тест: запуск H3 остановлен до GPU'}),{status:409,headers:{'Content-Type':'application/json'}});const response=await window.__originalFetch(url,options);window.__motionResponse=await response.clone().json();return response}return window.__originalFetch(url,options)};document.getElementById('story-video').click()");
 for(let i=0;i<100;i++){if(await js("window.__motionRequests.length>0"))break;await pause(100);if(i===99)throw Error('Selected part action did not dispatch');}
 const sent=await js('window.__motionRequests[0]');assert.equal(sent.action,'video');assert.equal(sent.scene_index,1);assert.equal(sent.scene_id,scene);assert.equal(sent.parent_take_id,'parent');assert.equal(sent.preview_token,'preview');assert.equal(sent.duration,15);assert.equal(sent.motion_full_steps,true);
 for(let i=0;i<100;i++){if(await js("[...document.querySelectorAll('button')].some(b=>b.textContent==='Создать от последнего кадра' && !b.parentElement.hidden)"))break;await pause(100);if(i===99)throw Error('Boundary fallback not offered');}
 assert.equal(await js('window.__motionResponse.code'),'motion_context_budget');
 await js("[...document.querySelectorAll('button')].find(b=>b.textContent==='Создать от последнего кадра').scrollIntoView({block:'center'})");await shot('08-context-choice');
 await js("[...document.querySelectorAll('button')].find(b=>b.textContent==='Создать от последнего кадра').click()");for(let i=0;i<100;i++){if(await js("window.__motionRequests.length>1"))break;await pause(100);if(i===99)throw Error('Boundary fallback did not dispatch');}
 const fallback=await js('window.__motionRequests[1]');assert.equal(fallback.action,'video');assert.equal(fallback.boundary_frame_fallback,true);assert.notEqual(fallback.request_id,sent.request_id);assert.equal(fallback.duration,15);assert.equal(fallback.motion_full_steps,true);
 await js("document.getElementById('back').click()");
 for(let i=0;i<150;i++){if(await js(`location.pathname==='/' && typeof state!=='undefined' && state.selected===${JSON.stringify(pid)} && state.scene===1`))break;await pause(100);if(i===149)throw Error('Return did not restore the selected part');}
 // The resolution label has three rows, including the live pixel readout.
 await js("state.tab='idea';render();document.getElementById('resolution-mp').scrollIntoView({block:'center',behavior:'instant'})");
 await pause(350);
 const slider=await js(`(()=>{
   const input=document.getElementById('resolution-mp'), rect=input.getBoundingClientRect();
   const output=input.parentElement.querySelector('output').getBoundingClientRect();
   return {x:rect.x,y:rect.y+rect.height/2,width:rect.width,gap:output.top-rect.bottom};
 })()`);
 assert(slider.width>0 && slider.gap>=0,'Resolution text overlaps its slider');
 const moveSlider=(type,at)=>call('Input.dispatchMouseEvent',{type,x:slider.x+at*slider.width,y:slider.y,
   button:'left',buttons:type==='mouseReleased'?0:1,clickCount:1});
 await moveSlider('mousePressed',.18);
 const previousMP=await js('readIdea().resolution_mp');
 await moveSlider('mouseMoved',.42);await moveSlider('mouseReleased',.42);
 assert(await js(`readIdea().resolution_mp>${previousMP} && readIdea().resolution_mp===document.getElementById('scene-resolution-mp').valueAsNumber`));
 await shot('resolution-slider');
 const firstScene=await js('state.project.scenes[0].id');await call('Page.navigate',{url:home+'/motion.html?from=scene&project_id='+pid+'&scene_index=0&scene_id='+firstScene});
 for(let i=0;i<100;i++){if(await js("document.querySelector('.grid.motion-first-step') && !document.getElementById('story-controls').hidden"))break;await pause(100);if(i===99)throw Error('First opening did not show motion entry');}
 const firstOpen=await js("JSON.stringify({display:getComputedStyle(document.querySelector('.motion-generate')).display,label:document.querySelector('label[for=story-brief]').textContent,grid:document.querySelector('.grid').className})");assert(await js("document.querySelector('label[for=story-brief]').textContent==='Движение персонажа (Kimodo)' && document.getElementById('story-brief').getBoundingClientRect().top < document.getElementById('movie-description').getBoundingClientRect().top"),firstOpen);
 await js("document.getElementById('story-controls').scrollIntoView({block:'start'});window.scrollBy(0,-140)");await shot('09-first-opening');
 assert(await js("[...document.querySelectorAll('summary')].some(s=>s.textContent==='Импортировать готовое движение')"));
 await call('Page.navigate',{url:home+'/motion.html'});for(let i=0;i<100;i++){if(await js("document.readyState==='complete' && !document.getElementById('motion-start').hidden"))break;await pause(100);if(i===99)throw Error('Motion library did not open');}
 await call('Browser.close').catch(()=>{});
}finally{ws?.close();if(chrome.exitCode===null){chrome.kill();await new Promise(r=>chrome.once('exit',r));}}})().catch(e=>{console.error(e);process.exitCode=1;});
