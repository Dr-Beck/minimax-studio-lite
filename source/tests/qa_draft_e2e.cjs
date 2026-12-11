'use strict';
const fs=require('fs'),path=require('path'),{spawn}=require('child_process'),assert=require('assert');
const [home,pid,profile,film,normal]=process.argv.slice(2),pause=ms=>new Promise(r=>setTimeout(r,ms));
async function session(run){
 const active=path.join(profile,'DevToolsActivePort');try{fs.unlinkSync(active)}catch{}
 const chrome=spawn('C:/Program Files/Google/Chrome/Application/chrome.exe',['--headless=new','--disable-gpu','--no-first-run','--disable-background-networking','--disable-extensions','--remote-debugging-port=0','--user-data-dir='+profile,'about:blank'],{windowsHide:true,stdio:'ignore'});
 let ws;
 try{
  for(let i=0;i<150&&!fs.existsSync(active);i++)await pause(100);
  const port=Number(fs.readFileSync(active,'utf8').split('\n')[0]);
  const tab=(await (await fetch('http://127.0.0.1:'+port+'/json/list')).json()).find(x=>x.type==='page');
  ws=new WebSocket(tab.webSocketDebuggerUrl);await new Promise((ok,fail)=>{ws.onopen=ok;ws.onerror=fail});let seq=0;const pending=new Map();
  ws.onmessage=e=>{const x=JSON.parse(e.data),p=pending.get(x.id);if(p){pending.delete(x.id);x.error?p.reject(Error(x.error.message)):p.resolve(x.result)}};
  const call=(method,params={})=>new Promise((resolve,reject)=>{pending.set(++seq,{resolve,reject});ws.send(JSON.stringify({id:seq,method,params}))});
  const js=async expression=>{const r=await call('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description||r.exceptionDetails.text);return r.result.value};
  // Runtime contexts disappear while a document navigates. Retry only the
  // readiness read; never retry a click, submission or any other mutation.
  const readiness=async()=>{try{return await js("document.readyState==='complete' && typeof selectProject==='function' && !!window.studioSave && state.online");}catch(e){if(/Inspected target navigated or closed|Cannot find context|Execution context was destroyed/.test(e.message))return false;throw e;}};
  const readTargetUrl=async()=>{const tabs=await (await fetch('http://127.0.0.1:'+port+'/json/list')).json();return tabs.find(item=>item.id===tab.id)?.url||'';};
  await call('Page.navigate',{url:home});
  for(let i=0;i<150;i++){if(await readiness())break;await pause(100);if(i===149)throw Error('Studio did not initialize');}
  async function select(id){for(let i=0;i<100;i++){if(await js(`state.selected===${JSON.stringify(id)} && state.project?.id===${JSON.stringify(id)} && !state.busy`))return;await js(`selectProject(${JSON.stringify(id)})`);await pause(100);}throw Error('Project selection timed out');}
  await run(js,pause,select,readTargetUrl);
  await call('Browser.close').catch(()=>{});
 }finally{ws?.close();if(chrome.exitCode===null){await Promise.race([new Promise(r=>chrome.once('exit',r)),pause(5000)]);if(chrome.exitCode===null){chrome.kill();await new Promise(r=>chrome.once('exit',r));}}}
}
(async()=>{
 await session(async(js,pause,select)=>{
  await select(pid);
  await js("state.scene=1;state.tab='scenes';render();document.getElementById('prompt').value='Вторая часть — сохранена';document.getElementById('prompt').dispatchEvent(new Event('input',{bubbles:true}));");
  await js('window.studioSave.flush()');
  const p=await js(`api('/api/projects/${pid}')`);assert.equal(p.scenes[1].prompt,'Вторая часть — сохранена');
  await js(`state.drafts.set(${JSON.stringify(pid+':scene:5')},{revision:${p.revision},values:{index:5,prompt:'Потерянный черновик'}});localStorage.setItem('minimax:editable-drafts',JSON.stringify([...state.drafts]));localStorage.setItem('minimax:last-project',${JSON.stringify(pid)})`);
 });
 await session(async(js,pause,select)=>{
  await select(pid);
  assert(await js("[...state.drafts.values()].some(d=>d.needsReview&&d.values.prompt==='Потерянный черновик')"));
  await js("document.getElementById('new-project').click()");
  for(let i=0;i<100;i++){if(await js(`state.selected && state.selected!==${JSON.stringify(pid)} && !state.busy`))break;await pause(100);if(i===99)throw Error('Plus did not create project');}
  assert(await js("[...state.drafts.values()].some(d=>d.needsReview&&d.values.prompt==='Потерянный черновик')"));
 });
 await session(async(js,pause,select,readTargetUrl)=>{
  assert(await js("[...state.drafts.values()].some(d=>d.needsReview&&d.values.prompt==='Потерянный черновик')"));
  await select(pid);
  assert.equal(await js("state.project.scenes[1].prompt"),'Вторая часть — сохранена');
  await select(film);
  await js("state.scene=0;state.take='original';state.tab='scenes';render();window.localWriter.ensure=async()=>{};document.getElementById('scene-add-scene').click()");
  assert(await js("document.getElementById('extend-film-dialog').open"));
  await js("document.getElementById('extend-film-idea').value='  Она укрывается одеялом и засыпает  ';document.getElementById('extend-with-motion').checked=true;document.getElementById('extend-film-form').requestSubmit()");
  let targetUrl='';
  for(let i=0;i<200;i++){targetUrl=await readTargetUrl();if(targetUrl&&new URL(targetUrl).pathname==='/motion.html')break;await pause(100);if(i===199)throw Error('Continuation did not open Kimodo; last URL: '+targetUrl);}
  const target=Object.fromEntries(new URL(targetUrl).searchParams);
  assert.equal(target.project_id,film);assert.equal(target.scene_index,'1');assert(target.scene_id);assert(!target.take_id);
 });
 await session(async(js,pause,select)=>{
  await select(normal);
  await js("state.scene=0;state.take='normal';state.tab='scenes';render();window.localWriter.ensure=async()=>{};document.getElementById('scene-add-scene').click()");
  assert.equal(await js("document.getElementById('extend-with-motion').checked"),false);
  await js("document.getElementById('extend-film-idea').value='Обычное продолжение';document.getElementById('extend-film-form').requestSubmit()");
  for(let i=0;i<120;i++){if(await js("state.project?.scenes?.length===2 && !state.pendingExtension"))break;await pause(100);if(i===119)throw Error('Ordinary continuation did not complete');}
  assert.equal(await js("location.pathname"),'/');
 });
 console.log('PASS: scene edit, legacy orphan, +, two Chrome restarts, recovery and both continuation paths');
})().catch(e=>{console.error(e);process.exitCode=1});
