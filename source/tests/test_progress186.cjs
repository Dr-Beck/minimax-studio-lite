'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const front=path.join(__dirname,'..','frontend');

test('progress draws idle and running statuses without undefined variables',()=>{
  const nodes=new Map();
  function node(){return {classList:{add(){},toggle(){},contains(){return false;}},style:{},dataset:{},children:[],firstChild:{style:{}},setAttribute(){},getAttribute(){return '';},removeAttribute(){},hasAttribute(){return false;},append(...x){this.children.push(...x);},prepend(){},before(){},after(){},replaceChildren(){this.children=[];},querySelector(){return node();},addEventListener(){}};}
  const document={body:node(),readyState:'loading',createElement:node,createElementNS:node,querySelector:node,addEventListener(){},getElementById(id){if(!nodes.has(id))nodes.set(id,node());return nodes.get(id);}};
  const context={document,window:{},fetch:()=>new Promise(()=>{}),console,URLSearchParams,Date};
  vm.runInNewContext(fs.readFileSync(path.join(front,'studio-progress.js'),'utf8'),context);
  assert.doesNotThrow(()=>context.window.studioProgress.update({jobs:[],renderer:{status:'offline'}}));
  context.window.studioProgress.error('network');
  context.window.studioProgress.clearError('other');
  context.window.studioProgress.update({jobs:[],renderer:{status:'offline'}});
  assert.equal(nodes.get('studio-progress-message').textContent,'network');
  context.window.studioProgress.clearError('network');
  context.window.studioProgress.update({jobs:[],renderer:{status:'offline'}});
  assert.notEqual(nodes.get('studio-progress-message').textContent,'network');
  assert.doesNotThrow(()=>context.window.studioProgress.update({jobs:[{id:'one',status:'running',workspace:'video',message:'Working',created_at:new Date().toISOString()}],renderer:{status:'ready'}}));
});

async function exercise({network=false,progress=false,render=false,badge=false}={}){
  const source=fs.readFileSync(path.join(front,'studio-shell.js'),'utf8').replace(/\r\n/g,'\n');
  const start=source.indexOf('async function poll() {\n  try {\n    const epoch=engineUI.epoch;');
  const end=source.indexOf('\nfor(const dialog',start);
  assert.ok(start>=0&&end>start,'main poll found');
  const elements=new Map(),state={status:{},online:false,checked:false},calls={errors:[],timers:0,progressErrors:0};
  const context={state,pollConnectionError:'',engineUI:{epoch:0,retrying:false,current(x){return x;},update(){if(render)throw Error('render');},describe(){return {message:''};}},
    api:async()=>{if(network)throw Error('network');return {engine_online:true,renderer:{status:'ready',owned:true}};},
    window:{studioProgress:{update(){if(progress)throw Error('progress');},error(){calls.progressErrors++;}}},
    $:id=>{if(!elements.has(id))elements.set(id,{classList:{toggle(){}}});return elements.get(id);},
    showRendererBadge(){},wrShellSystem:x=>x,refreshWriterBadge:async()=>{if(badge)throw Error('badge');},controls(){},
    setTimeout(){calls.timers++;},console:{error(...args){calls.errors.push(args);}}};
  vm.runInNewContext(source.slice(start,end)+'\nthis.runPoll=poll;',context);
  await context.runPoll();return {state,calls,elements};
}
for(const failure of ['progress','render','badge'])test(`${failure} failure does not mark Studio disconnected`,async()=>{
  const {state,calls}=await exercise({[failure]:true});
  assert.equal(state.online,true);assert.equal(state.checked,true);assert.equal(calls.progressErrors,0);assert.equal(calls.errors.length,1);assert.equal(calls.timers,1);
});
test('status request failure still reports disconnection and retries',async()=>{
  const {state,calls,elements}=await exercise({network:true});
  assert.equal(state.online,false);assert.equal(state.checked,true);assert.equal(calls.progressErrors,1);assert.equal(calls.timers,1);assert.match(elements.get('connection').textContent,/Нет связи/);
});
