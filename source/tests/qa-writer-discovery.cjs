'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const path=require('node:path');
const source=name=>fs.readFileSync(path.join(__dirname,'../frontend',name),'utf8');
const picker=source('local-writer.js');
const code=picker.slice(picker.indexOf('async function setSource('),picker.indexOf('function drawServers('));
const idle={servers:[],searching:false,id:null,scope:null,total:0,checked:0};
const running={...idle,id:'one',searching:true,scope:'lan',checked:3,total:10};
const saved={provider:'local',model:'my-model',base_url:'http://127.0.0.1:8080/v1'};

// No transport can leave the VM. Each request consumes a deliberately queued reply.
function make({settings=saved,english=false,storage=new Map(),initial=[]}={}){
  const elements=new Map(),timers=new Set(),calls=[],replies=[...initial];
  const element=()=>({
    classList:{toggle(){}},hidden:false,open:false,events:{},textContent:'',
    addEventListener(event,fn){this.events[event]=fn;},setAttribute(){},removeAttribute(){},
    append(child){child.parentElement=this;elements.set(child.id,child);},
    showModal(){this.open=true;},close(){this.open=false;this.events.close?.();},focus(){this.focused=true;}
  });
  const $=id=>{if(!elements.has(id))elements.set(id,element());return elements.get(id);};
  const dialog=element(),document={...element(),body:element(),createElement:element};
  const ctx=vm.createContext({$,dialog,document,studioEnglish:english,AbortSignal,source:'local',
    snapshot:{settings:{...settings}},servers:[],choosing:false,
    sessionStorage:{getItem:key=>storage.get(key),setItem:(k,v)=>storage.set(k,v),removeItem:key=>storage.delete(key)},
    wrWriterSystem:x=>x,drawServers(){},placeCloudForm(){},drawReasoning(){},refresh(){},
    setTimeout:fn=>{timers.add(fn);return fn;},clearTimeout:fn=>timers.delete(fn),
    fetch:async(url,options)=>{
      calls.push({url,method:options.method||'GET',body:options.body&&JSON.parse(options.body)});
      const result=await replies.shift();
      if(!result)throw Error('Missing fixture');
      if(result instanceof Error)throw result;
      return {ok:!result.error,status:result.error?409:200,json:async()=>result};
    }});
  vm.runInContext(code,ctx);
  return {ctx,$,calls,timers,replies,dialog,document,
    open:()=>{dialog.showModal();return ctx.setSource('local');},
    tick:async()=>{assert.equal(timers.size,1);await [...timers][0]();},
    posts:()=>calls.filter(x=>x.method==='POST')};
}

test('opening, changing tabs and closing only read a snapshot, with and without a writer',async()=>{
  for(const settings of [saved,{}]){
    const h=make({settings});
    assert.equal(h.calls.length,0);
    h.replies.push(idle,idle);
    await h.open();await h.ctx.setSource('builtin');await h.ctx.setSource('local');
    h.dialog.close();
    assert.equal(h.calls.length,2);
    assert.ok(h.calls.every(x=>x.url==='/api/setup/servers'&&x.method==='GET'));
    assert.equal(h.timers.size,0);
    assert.equal(h.$('lw-selected').hidden,!settings.model);
  }
});

test('only explicit local and LAN actions start discovery, progress stops after completion',async()=>{
  for(const [id,scope] of [['lw-server-refresh','local'],['lw-server-lan','lan']]){
    const h=make();
    h.replies.push(idle,{...running,scope},{...running,scope,searching:false,message:'Done'});
    await h.open();
    await Promise.all([h.$(id).onclick(),h.$(id).onclick()]);
    await h.$('lw-server-lan').onclick();
    assert.deepEqual(h.posts(),[{method:'POST',url:'/api/setup/servers/search',body:{scope}}]);
    assert.equal(h.$('lw-server-progress').value,3);
    assert.equal(h.$('lw-server-progress').max,10);
    assert.equal(h.$('lw-server-refresh').disabled,true);
    await h.tick();
    assert.equal(h.timers.size,0);
    assert.equal(h.$('lw-server-cancel').hidden,true);
    assert.match(h.$('lw-server-status').textContent,/Done/);
    assert.equal(h.ctx.snapshot.settings.model,saved.model);
  }
});

test('late start response keeps an indicator, reopening and cancelling retain partial results',async()=>{
  const h=make();let resolve;
  const found=[{base_url:saved.base_url,models:[]}];
  h.replies.push(idle,new Promise(r=>resolve=r),running,{...running,searching:false,cancelled:true,servers:found});
  await h.open();
  const starting=h.$('lw-server-lan').onclick();
  h.dialog.close();resolve(running);await starting;
  assert.equal(h.$('lw-search-return').hidden,false);
  await h.$('lw-search-return').onclick();
  assert.equal(h.dialog.open,true);
  await Promise.all([h.$('lw-server-cancel').onclick(),h.$('lw-server-cancel').onclick()]);
  assert.deepEqual(h.posts().map(x=>x.body),[{scope:'lan'},{id:'one'}]);
  assert.equal(h.posts()[1].url,'/api/setup/servers/cancel');
  assert.equal(h.ctx.servers,found);
  assert.equal(h.timers.size,0);
  assert.match(h.$('lw-server-status').textContent,/отменён/);
});

test('polling pauses while hidden, restores across navigation and never resubmits',async()=>{
  const storage=new Map(),h=make({storage});
  h.replies.push(idle,running);
  await h.open();await h.$('lw-server-lan').onclick();
  h.document.hidden=true;h.document.events.visibilitychange();
  assert.equal(h.timers.size,0);
  const restored=make({storage,initial:[running]});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(restored.$('lw-search-return').hidden,false);
  restored.replies.push({...running,searching:false});
  await restored.tick();
  assert.equal(restored.posts().length,0);
  assert.equal(storage.size,0);
  assert.equal(restored.$('lw-search-return').hidden,true);
});

test('check, retry and manual settings retain the selected writer and only target /check',async()=>{
  const h=make();
  h.replies.push(idle,{available:true,model_available:false,message:'missing'},{available:true,model_available:true,message:'ok'});
  await h.open();
  await h.$('lw-server-check').onclick();
  assert.equal(h.$('lw-server-check').textContent,'Повторить');
  h.$('lw-server-settings').onclick();
  assert.equal(h.$('lw-manual').open,true);
  assert.equal(h.$('lw-manual-url').value,saved.base_url);
  assert.equal(h.$('lw-manual-model').value,saved.model);
  await h.$('lw-server-check').onclick();
  assert.equal(h.$('lw-selected-status').textContent,'ok');
  assert.equal(h.posts().length,2);
  assert.ok(h.posts().every(x=>x.url==='/api/setup/servers/check'&&!Object.keys(x.body).length));
  assert.deepEqual(h.ctx.snapshot.settings,saved);
});

test('a late poll cannot revive a cancelled search, a failed read cannot restart discovery',async()=>{
  const h=make({english:true});let resolve;
  h.replies.push(running,new Promise(r=>resolve=r),{...running,cancelled:true,searching:false},Error('offline'));
  await h.open();
  const pending=h.tick();
  await h.$('lw-server-cancel').onclick();
  resolve(running);await pending;
  assert.equal(h.timers.size,0);
  assert.match(h.$('lw-server-status').textContent,/cancelled/);
  await h.ctx.readServerSnapshot();
  assert.match(h.$('lw-server-status').textContent,/offline/);
  assert.equal(h.posts().length,1);
  assert.equal(h.timers.size,0);
});

test('no physical LAN or interrupted search displays the reason, with a manual fallback',async()=>{
  for(const message of ['Подходящих физических сетей нет. Укажите адрес сервера вручную.',
    'Проверка прервана. Можно повторить поиск или указать адрес вручную.']){
    const h=make();
    h.replies.push(idle,running,{...running,searching:false,message});
    await h.open();
    await h.$('lw-server-lan').onclick();
    await h.tick();
    assert.ok(h.$('lw-server-status').textContent.includes(message));
    assert.equal(h.$('lw-server-lan').disabled,false);
    assert.equal(h.timers.size,0);
    assert.deepEqual(h.ctx.snapshot.settings,saved);
  }
});

test('a concurrent search is observable but closing this picker cannot cancel it',async()=>{
  const h=make();
  h.replies.push(idle,running,{...running,searching:false});
  await h.open();
  await h.$('lw-server-refresh').onclick();
  assert.match(h.$('lw-server-status').textContent,/Локальная сеть/);
  h.dialog.close();
  assert.equal(h.$('lw-search-return').hidden,false);
  await h.tick();
  assert.equal(h.$('lw-search-return').hidden,true);
  assert.deepEqual(h.posts().map(x=>x.body),[{scope:'local'}]);
});

test('the first-run inventory has no discovery command and the old background loop is gone',()=>{
  const shell=source('studio-shell.js'),guide=source('setup-wizard.js');
  assert.doesNotMatch(shell,/setup\/servers|auto-setup-instance|connections-auto/);
  assert.doesNotMatch(guide,/setup\/servers\/|\?refresh=1/);
  assert.match(guide,/!w\.configured/);
  assert.doesNotMatch(picker,/\?refresh=1|refreshServers\(|lastServerPoll/);
  assert.equal((picker.match(/runServerAction\('search'/g)||[]).length,2);
});
