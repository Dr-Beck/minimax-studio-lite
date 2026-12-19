'use strict';
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const assert=require('node:assert/strict'),test=require('node:test');
const src=fs.readFileSync(path.join(__dirname,'../frontend/studio-progress.js'),'utf8');
const jobA={id:'a',project_id:'project A',project_title:'Bear',scene_index:1,take_id:'take A',status:'running',preview:{state:'ready',step:2,steps:8}};
const jobB={...jobA,id:'b',project_id:'project B',project_title:'Forest',take_id:'take B'};
const failure=(attempt=1)=>({...jobA,status:'cancelled',preview:{state:'cancelled'},preview_retake:{state:'failed',error:'Writer unavailable',attempt,retryable:true}});
function deferred(){let done;return {promise:new Promise(resolve=>{done=resolve}),resolve:(v)=>done(v)};}
function ok(data){return {ok:true,json:async()=>data};}

function fixture(storage=new Map()){
  const nodes=new Map(),posts=[],pings=[];
  let now=100000;
  function el(name){
    if(nodes.has(name))return nodes.get(name);
    const node={style:{setProperty(){}},classList:{add(){},toggle(){},contains(){return false;}},dataset:{},
      children:[],firstChild:{style:{}},textContent:'',value:'',attrs:{},hidden:false,
      getAttribute(k){return this.attrs[k]||null;},removeAttribute(k){delete this.attrs[k];},
      setAttribute(k,v){this.attrs[k]=v;},hasAttribute(k){return k in this.attrs;},
      set src(v){this.attrs.src=v;},pause(){},play(){return Promise.resolve();},
      focus(){},querySelector:el,append(...x){this.children.push(...x);},prepend(){},before(){},after(){},
      replaceChildren(){this.children=[];},addEventListener(){}};
    nodes.set(name,node);return node;
  }
  const sessionStorage={getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)};
  const document={body:el('body'),readyState:'loading',createElement:()=>el(Symbol()),createElementNS:()=>el(Symbol()),
    querySelector:el,getElementById:el,addEventListener(){}};
  const window={sessionStorage,localWriter:{ensure:async()=>{}}};
  const context=vm.createContext({document,window,console,URLSearchParams,Date:class extends Date{static now(){return now;}}});
  let status={jobs:[]};
  const fixture={context,posts,pings,el,window,tick:ms=>{now+=ms;},
    update(jobs,recent_jobs=[]){status={jobs,recent_jobs};window.studioProgress.update(status);},
    edit:()=>el('[data-revise]').onclick(),send:()=>el('[data-submit-revise]').onclick(),
    async getEdit(job){return ok({...job,prompt:'Prompt for '+job.id,seed:job===jobA?42:77});},
    async post(url,data){return ok({job_id:'a',status:'revising',attempt:(data.attempt||0)+1});}
  };
  context.fetch=async(url,opt)=>{
    if(url==='/api/status')return ok(status);
    if(url.endsWith('/edit'))return fixture.getEdit(status.jobs[0]);
    const data=JSON.parse(opt.body);
    if(data.action==='keepalive'){pings.push(url);return ok({state:'ready'});}
    posts.push({url,data});
    return fixture.post(url,data);
  };
  vm.runInContext(src,context);
  return fixture;
}

test('global stop, reload and a different project never transfer a draft',async()=>{
  const storage=new Map(),f=fixture(storage);
  f.update([jobA]);await f.edit();f.el('[data-feedback]').value='Only A';f.el('[data-feedback]').oninput();
  f.update([]);f.update([jobB]);
  assert.equal(f.el('.studio-preview-editor').hidden,true);
  assert.equal(f.el('[data-feedback]').value,'');
  await f.send();assert.equal(f.posts.length,0);
  await f.edit();assert.equal(f.el('[data-feedback]').value,'');
  assert.match(f.el('[data-current-seed]').textContent,/77/);
  const reopened=fixture(storage);reopened.update([jobA]);await reopened.edit();
  assert.equal(reopened.el('[data-feedback]').value,'Only A');
  for(const key of ['project_id','scene_index','take_id','id']){
    reopened.update([{...jobA,[key]:key==='scene_index'?2:'changed'}]);await reopened.edit();
    assert.equal(reopened.el('[data-feedback]').value,'');
    reopened.update([jobA]);await reopened.edit();
    assert.equal(reopened.el('[data-feedback]').value,'Only A');
  }
});
test('wrong edit context or late replies cannot reopen the wrong form',async()=>{
  for(const change of [{project_id:'p'},{take_id:'t'},{scene_index:3},{job_id:'j'}]){
    const f=fixture();f.update([jobA]);f.getEdit=async()=>ok({...jobA,...change});await f.edit();
    assert.match(f.el('[data-error]').textContent,/изменилось/);
    assert.equal(f.el('.studio-preview-editor').hidden,true);
  }
  const f=fixture(),delayed=deferred();f.update([jobA]);f.getEdit=()=>delayed.promise;
  const opening=f.edit();f.update([jobB]);f.update([jobA]);delayed.resolve(ok({...jobA,prompt:'stale'}));await opening;
  assert.equal(f.el('.studio-preview-editor').hidden,true);
  assert.equal(f.el('[data-prompt]').value,'');
});
test('stale writer setup or late submission cannot affect the next preview',async()=>{
  for(const phase of ['ensure','submit']){
    const f=fixture(),delayed=deferred();f.update([jobA]);await f.edit();f.el('[data-feedback]').value='Only A';
    if(phase==='ensure')f.window.localWriter.ensure=()=>delayed.promise;
    else f.post=()=>delayed.promise;
    const pending=f.send();await new Promise(setImmediate);
    f.update([jobB]);delayed.resolve(ok({job_id:'a',attempt:1,status:'revising'}));await pending;
    assert.equal(f.posts.length,phase==='ensure'?0:1);
    assert.equal(f.el('[data-feedback]').value,'');
    assert.equal(f.el('[data-video]').attrs.src,'/api/jobs/b/preview');
    assert.equal(f.el('[data-approve]').hidden,false);
  }
});
test('failed writer survives reload, retries once, ignores old failed attempt, continues new take',async()=>{
  const storage=new Map(),f=fixture(storage);
  f.update([jobA]);await f.edit();f.el('[data-feedback]').value='Keep the bear';await f.send();
  f.update([],[failure()]);
  assert.equal(f.el('[data-video]').hidden,true);assert.match(f.el('[data-error]').textContent,/Writer unavailable/);
  const g=fixture(storage);g.update([],[failure()]);
  assert.equal(g.el('[data-feedback]').value,'Keep the bear');assert.equal(g.el('[data-video]').hidden,true);
  assert.equal(g.el('[data-submit-revise]').disabled,false);assert.match(g.el('[data-submit-revise]').textContent,/Повторить/);
  await Promise.all([g.send(),g.send()]);
  assert.deepEqual(g.posts,[{url:'/api/jobs/a/preview',data:{action:'revise',retry:true,attempt:1,mode:'writer',feedback:'Keep the bear'}}]);
  g.update([],[failure()]);assert.equal(g.el('[data-submit-revise]').disabled,true);
  const child={...jobA,id:'new',take_id:'next take'};
  g.update([child],[{...failure(),preview_retake:{state:'started',attempt:2,render_job_id:child.id}}]);
  assert.equal(g.el('.studio-preview-editor').hidden,true);
  assert.equal(g.el('[data-video]').attrs.src,'/api/jobs/new/preview');
  assert.match(g.el('[data-context]').textContent,/Превью 2/);
  assert.equal(g.posts.length,1);await g.el('[data-approve]').onclick();
  assert.equal(g.posts.at(-1).url,'/api/jobs/new/preview');
  assert.deepEqual(g.posts.at(-1).data,{action:'approve'});
});
test('pause indicator, minimized heartbeat, client switch, expiry and orphan cleanup',async()=>{
  const f=fixture();let changed=0;f.window.studioPreviewStatusChanged=()=>changed++;f.update([jobA]);
  assert.equal(f.el('studio-progress-title').textContent,'Ждём решения · шаг 2 из 8');
  assert.equal(f.el('studio-progress-bar').value,0.25);
  assert.equal(f.window.studioPausedPreview(jobA.project_id,1),jobA.preview);
  assert.equal(f.window.studioPausedPreview(jobA.project_id),jobA.preview);
  f.el('[data-close]').onclick();f.tick(24999);f.update([jobA]);assert.deepEqual(f.pings,['/api/jobs/a/preview']);
  f.tick(1);f.update([jobA]);assert.equal(f.pings.length,2);
  f.tick(25001);f.update([jobB]);assert.deepEqual(f.pings,['/api/jobs/a/preview','/api/jobs/a/preview','/api/jobs/b/preview']);
  f.tick(25001);f.update([],[{...jobB,status:'cancelled',preview:{state:'cancelled',expired:true}}]);
  assert.equal(f.pings.length,3);assert.match(f.el('studio-progress-title').textContent,/GPU освобождён/);
  assert.equal(changed,3);
  assert.equal(f.el('studio-progress-detail').textContent,'');
  f.update([jobA]);await f.edit();f.el('[data-feedback]').value='Retry';await f.send();
  f.update([]);f.tick(180000);f.update([jobB]);
  assert.equal(f.el('[data-feedback]').value,'');
  assert.equal(f.el('[data-video]').attrs.src,'/api/jobs/b/preview');
});
test('connection lost during POST, then a second writer failure still allows a safe retry',async()=>{
  const storage=new Map(),f=fixture(storage);
  f.update([jobA]);await f.edit();f.el('[data-feedback]').value='Keep hat';
  f.post=async()=>{throw Error('Network failed');};
  await f.send();
  const g=fixture(storage);
  g.update([],[failure()]);
  assert.equal(g.el('[data-feedback]').value,'Keep hat');
  await g.send();g.update([],[failure(2)]);
  assert.equal(g.el('[data-submit-revise]').disabled,false);
  await g.send();assert.deepEqual(g.posts.map(p=>p.data.attempt),[1,2]);
  g.update([],[{...failure(3),preview_retake:{...failure(3).preview_retake,retryable:false}}]);
  assert.equal(g.el('[data-submit-revise]').hidden,true);
  await g.send();assert.equal(g.posts.length,2);
});
test('stale status after global stop cannot overwrite a new job',async()=>{
  const f=fixture(),delayed=deferred();
  f.update([jobA]);
  const fetch=f.context.fetch;
  f.context.fetch=(url,opt)=>url==='/api/status'?delayed.promise:fetch(url,opt);
  const stop=f.el('studio-progress-cancel').onclick();
  await new Promise(setImmediate);f.update([jobB]);
  delayed.resolve(ok({jobs:[]}));await stop;
  assert.equal(f.el('[data-video]').attrs.src,'/api/jobs/b/preview');
  assert.equal(f.window.studioPausedPreview(jobB.project_id,1),jobB.preview);
});
test('working without an active child cannot leave a hidden infinite wait',async()=>{
  const f=fixture();f.update([jobA]);await f.edit();
  f.el('[data-feedback]').value='Keep hat';await f.send();
  const orphan={...jobA,status:'cancelled',preview_retake:{state:'starting',attempt:1}};
  f.tick(130000);f.update([],[orphan]);
  assert.match(f.el('[data-error]').textContent,/Нет активного задания/);
  assert.equal(f.el('[data-feedback]').value,'Keep hat');
  assert.equal(f.el('[data-back]').textContent,'Закрыть');
  f.el('[data-back]').onclick();f.update([jobB]);
  assert.equal(f.el('[data-video]').attrs.src,'/api/jobs/b/preview');
});
