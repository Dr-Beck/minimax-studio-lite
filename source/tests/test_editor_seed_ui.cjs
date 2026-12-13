'use strict';
const {test}=require('node:test');const assert=require('node:assert/strict');const vm=require('node:vm');const fs=require('node:fs');const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../frontend/app.js'),'utf8');
const between=(a,b)=>source.slice(source.indexOf(a),source.indexOf(b,source.indexOf(a)));
test('regenerate and feedback actions route to distinct server retake paths',async()=>{
  const calls=[];const state={scene:0,selected:'p',project:{scenes:[]},drafts:new Map()};
  const fields={prompt:{value:'prompt'},continuity:{value:'fix'}};
  const ctx={state,window:{},$:id=>fields[id]||{reportValidity:()=>true},sceneObject:()=>({takes:[]}),
    remember:()=>{},readScene:()=>({seed:42}),save:async()=>{},projectPost:async(url,body)=>calls.push({url,body}),notify:()=>{},draftKey:()=>''};
  vm.runInNewContext(between('async function rewriteSceneWithFeedback(', 'async function renderScene()')+between('async function rerenderScene(', "$('accept-take')"),ctx);
  await ctx.rerenderScene(false);await ctx.rewriteSceneWithFeedback(true);
  assert.equal(calls[0].url,'/scenes/0/rerender');assert.equal(calls[1].url,'/scenes/0/rewrite');assert.equal(calls[1].body.auto_render,true);
});

test('fallback button explicitly requests fresh take',async()=>{
  const calls=[];const jobAlternative={alternative:{project_id:'p',scene_index:0,fallback_take_id:'old'}};
  const ctx={jobAlternative,state:{project:{id:'p'}},mutation:fn=>fn(),projectPost:async(url,body)=>calls.push({url,body})};
  vm.runInNewContext(between('jobAlternative.onclick=', 'const jobRecoveries='),ctx);
  await jobAlternative.onclick(); assert.equal(calls[0].url,'/scenes/0/render');assert.equal(calls[0].body.retake,true);
  assert.equal(calls[0].body.fallback_take_id,'old');
  jobAlternative.alternative={project_id:'p',scene_index:0,fallback_parent_take_id:'parent'};
  await jobAlternative.onclick(); assert.equal(calls[1].body.retake,true);assert.equal(calls[1].body.fallback_parent_take_id,'parent');
});
