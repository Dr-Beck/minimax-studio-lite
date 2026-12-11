'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');

let button,flushed=false;
const state={selected:'project-a',scene:1,take:'take-b',project:{revision:7}};
const context={state,URL,location:{origin:'http://localhost',href:''},
  document:{createElement(){return button={setAttribute(){}};}},
  $:()=>({before(){}}),sceneObject:()=>({id:'scene-b'}),
  mutation:async task=>{flushed=true;state.project.revision=8;await task();}};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../frontend/motion-entry.js'),'utf8'),context);
(async()=>{
  await button.onclick();
  const url=new URL(context.location.href);
  assert.equal(flushed,true);
  assert.equal(url.searchParams.get('project_id'),'project-a');
  assert.equal(url.searchParams.get('scene_index'),'1');
  assert.equal(url.searchParams.get('scene_id'),'scene-b');
  assert.equal(url.searchParams.get('take_id'),'take-b');
  assert.equal(url.searchParams.get('project_revision'),'8');
})().catch(error=>{console.error(error);process.exitCode=1;});
