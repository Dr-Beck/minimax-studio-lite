'use strict';
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const path=require('path');
const source=fs.readFileSync(path.join(__dirname,'../frontend/app.js'),'utf8');
const code=source.slice(source.indexOf('function restoreSceneDrafts('),source.indexOf('async function selectProject('));
const saved={};const context={state:{drafts:new Map()},localStorage:{setItem:(k,v)=>saved[k]=v},globalThis:{studioEnglish:false}};vm.createContext(context);vm.runInContext(code,context);
const p={id:'p',revision:4,scenes:[{id:'a',index:0},{id:'b',index:1}]};
context.state.drafts.set('p:scene:1',{revision:4,values:{index:1,prompt:'preserve'}});context.restoreSceneDrafts(p);
assert.equal(context.state.drafts.get('p:scene:b').values.prompt,'preserve');
assert.equal(context.state.drafts.get('p:scene:b').sceneId,'b');
context.state.drafts.clear();context.state.drafts.set('p:scene:1',{revision:3,values:{index:1,prompt:'uncertain'}});context.restoreSceneDrafts(p);
assert.equal(context.state.drafts.get('p:scene:1').needsReview,true);
context.state.drafts.clear();context.state.drafts.set('p:scene:1',{revision:4,values:{index:1}});context.state.drafts.set('p:scene:b',{revision:4,sceneId:'b',values:{index:1}});context.restoreSceneDrafts(p);
assert([...context.state.drafts.values()].every(d=>d.needsReview));
assert(JSON.parse(saved['minimax:editable-drafts']).length===2);
console.log('Draft migration, ambiguity and persistence passed');

const createCode=source.slice(source.indexOf('let newProjectRequestId='),source.indexOf("$('new-project').onclick"));
const scopeCode=source.slice(source.indexOf('function visibleReferences('),source.indexOf('function renderMediaInputs('));
const store=new Map(),requests=[];
function page(){
  const env={
    localStorage:{setItem:(k,v)=>store.set(k,v),getItem:k=>store.get(k),removeItem:k=>store.delete(k)},
    crypto:{randomUUID:()=>String(requests.length+1)},
    api:async(path,method,payload)=>{
      requests.push(payload.request_id);
      if(requests.length===1)throw Error('timeout');
      if(requests.length===2)throw Object.assign(Error('trashed'),{status:409,code:'create_request_closed'});
      return {id:'fresh'};
    }
  };
  vm.createContext(env);vm.runInContext(createCode+scopeCode,env);return env;
}
(async()=>{
  await assert.rejects(page().createBlankProject(),/timeout/);
  const reopened=page();
  assert.equal((await reopened.createBlankProject()).id,'fresh');
  assert.deepStrictEqual(requests,['1','1','3']);
  assert.equal(store.size,0);
  const project={references:[{id:'a'},{id:'b',reference_scene_id:'part2'},{id:'c',motion_scene_id:'part2'}]};
  assert.equal(reopened.visibleReferences(project,{id:'part1'}).length,1);
  assert.equal(reopened.visibleReferences(project,{id:'part2'}).length,3);
  assert.equal(reopened.visibleReferences(project).length,1);
  console.log('Closed creation receipt recovery and reference scope passed');
})().catch(error=>{console.error(error);process.exitCode=1});
