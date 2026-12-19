'use strict';
const {test}=require('node:test');const assert=require('node:assert/strict');const vm=require('node:vm');const fs=require('node:fs');const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../frontend/app.js'),'utf8');
const between=(a,b)=>source.slice(source.indexOf(a),source.indexOf(b,source.indexOf(a)));
test('regenerate and feedback actions route to distinct server retake paths',async()=>{
  const calls=[];const state={scene:0,selected:'p',project:{scenes:[]},drafts:new Map()};
  const fields={prompt:{value:'prompt'},continuity:{value:'fix'}};
  const ctx={state,window:{},$:id=>fields[id]||{reportValidity:()=>true},sceneObject:()=>({takes:[]}),
    remember:()=>{},readScene:()=>({seed:42}),save:async()=>{},projectPost:async(url,body)=>calls.push({url,body}),notify:()=>{},draftKey:()=>''};
  vm.runInNewContext(between('async function rewriteSceneWithFeedback(', 'async function renderScene(')+between('async function rerenderScene(', "$('accept-take')"),ctx);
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

function fallbackHarness(key,confirm=true){
  const calls=[],questions=[],jobAlternative={};
  const alternative={project_id:'p',scene_index:1,[key]:'saved',description:'Recipe'};
  const project={id:'p',revision:7,scenes:[]};
  const ctx={jobAlternative,jobAlternativeInfo:{},jobFallback:{},state:{project},mutation:fn=>fn(),
    window:{confirm:text=>{questions.push(text);return confirm;}},
    isRevisionConflict:()=>false,apiPath:()=>'/api/projects/p',
    api:async(url,method,body)=>{
      if(!method)return project;
      calls.push({url,body:{...body}});
      if(!body[key])throw Object.assign(Error('Invalid inputs'),{alternative});
      return {job_id:'j'};
    }};
  vm.runInNewContext(between('jobAlternative.onclick=', 'const jobRecoveries=')+
    between('async function projectPost(', 'function changedIdea('),ctx);
  return {ctx,calls,questions,alternative,jobAlternative};
}

test('the fallback action sits beside the legacy panel hidden by shared progress',()=>{
  const siblings=[];
  const ctx={document:{createElement:()=>({setAttribute(){},append(...nodes){this.children=nodes;}})},
    $:id=>{assert.equal(id,'job-panel');return {after:node=>siblings.push(node)};}};
  vm.runInNewContext(between('const jobFallback=', 'const jobRecoveries='),ctx);
  const [panel]=siblings;
  assert.equal(panel.hidden,true);
  assert.equal(panel.children[1].id,'job-alternative');
  ctx.showJobAlternative({status:'failed',preview_requested:true,error_details:{alternative:{fallback_take_id:'old'}}});
  assert.equal(panel.hidden,false);
  assert.equal(panel.children[1].textContent,'Запустить превью с прежними настройками');
});

test('pause appears immediately in its project and scene only, then clears on resume',()=>{
  const project={id:'p',jobs:[{kind:'render',status:'running'}]};
  const state={project,navSignature:'running',chipsSignature:'running'};
  const title={},window={
    studioPausedPreview:(id,index)=>id==='p'&&(index==null||index===1)?{step:2,steps:8}:null,
    studioPausedPreviewLabel:p=>`Ждём решения · шаг ${p.step} из ${p.steps}`
  };
  let redraws=0;
  const ctx={state,window,activeStatuses:['running'],label:x=>x,hasMotionVideo:()=>false,
    $:()=>title,navigation:()=>redraws++};
  vm.runInNewContext(between('function projectStatus(', 'const apiPath =')+
    between('window.studioPreviewStatusChanged=', 'function restoreSceneDrafts('),ctx);
  window.studioPreviewStatusChanged();
  assert.equal(title.textContent,'Ждём решения · шаг 2 из 8');
  assert.equal(ctx.sceneLabel({index:1,status:'rendering'}),'Ждём решения');
  assert.equal(ctx.sceneLabel({index:0,status:'ready'}),'ready');
  assert.equal(ctx.projectStatus({...project,id:'other'}),'Создаём видео');
  window.studioPausedPreview=()=>null;
  window.studioPreviewStatusChanged();
  assert.equal(title.textContent,'Создаём видео');
  assert.equal(redraws,2);
  assert.equal(state.navSignature,null);
  assert.equal(state.chipsSignature,null);
});

for(const key of ['fallback_take_id','fallback_parent_take_id']){
  for(const preview of [true,false]){
    test(`immediate ${key} keeps requested preview=${preview} after explicit approval`,async()=>{
      const {ctx,calls,questions}=fallbackHarness(key);
      const mode=preview?{preview:true}:{};
      await ctx.projectPost('/scenes/1/render',{...mode,seed:42,prompt:'current'});
      assert.equal(calls.length,2);
      assert.equal(questions.length,1);
      assert.equal(questions[0].includes('Запустить превью'),preview);
      assert.deepEqual(calls[1],{url:'/api/projects/p/scenes/1/render',body:{revision:7,retake:true,[key]:'saved',...mode}});
    });
  }
  test(`declining ${key} never starts a second request`,async()=>{
    const {ctx,calls}=fallbackHarness(key,false);
    await assert.rejects(ctx.projectPost('/scenes/1/render',{preview:true}),/Invalid inputs/);
    assert.equal(calls.length,1);
  });
  test(`failed job ${key} follows the selected job, including after a preview`,async()=>{
    const {ctx,calls,alternative,jobAlternative}=fallbackHarness(key);
    for(const mode of [{preview:{state:'cancelled'}},{preview_requested:true},{}]){
      const preview=!!(mode.preview||mode.preview_requested);
      ctx.showJobAlternative({status:'failed',error_details:{alternative},...mode});
      assert.equal(ctx.jobFallback.hidden,false);
      assert.equal(ctx.jobAlternativeInfo.textContent,'Сцена 2 · Recipe');
      assert.equal(jobAlternative.textContent.includes('Запустить превью'),preview);
      assert.equal(jobAlternative.textContent.includes('профилем предыдущей сцены'),key==='fallback_parent_take_id');
      await jobAlternative.onclick();
      assert.deepEqual(calls.at(-1).body,{revision:7,retake:true,[key]:'saved',...(preview?{preview:true}:{})});
    }
    ctx.showJobAlternative(null);
    assert.equal(ctx.jobFallback.hidden,true);
    assert.equal(jobAlternative.alternative,null);
  });
}
