import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp, writeFile, rm} from 'node:fs/promises';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {fileURLToPath} from 'node:url';
import {createStudio, createCliTransport, StudioError} from './index.mjs';

const options={side:'outro',seconds:5,prompt:'{{endpoint}} turns; {{source}} moves.',steps:8,resolution_mp:1};
test('one submission sends the complete plan without hiding settings or prompting the writer',async()=>{
  const calls=[], studio=createStudio(async(name,args)=>{calls.push({name,args});return {workflow_id:'request_1',status:'queued',stage:'queued'};});
  const p=studio.plan(), clip=p.openVideo('C:/A B/видео.mp4','тест'), result=p.extend(clip,options), body=p.output(result);
  const started=await studio.submit(body,{requestId:'request_1'});
  assert.equal(started.workflow_id,'request_1');assert.equal(calls.length,1);
  assert.deepEqual(calls[0],{name:'studio_do',args:{action:'workflow_start',request_id:'request_1',payload:{plan:{version:1,source:{path:'C:/A B/видео.mp4',title:'тест'},extend:options}}}});
  body.extend.prompt='changed';assert.equal(calls[0].args.payload.plan.extend.prompt,options.prompt);
});
test('existing project, dry run and explicit recovery use the versioned envelopes',async()=>{
  const calls=[],s=createStudio(async(name,args)=>{calls.push({name,args});return {structuredContent:{workflow_id:'wf',status:'needs_input',stage:'labels',job_stage:'sampling',step:4,steps:8}};});
  const p=s.plan(), result=p.extend(p.existingProject('clip_1',7),options);
  await s.submit(p.output(result),{requestId:'wf',dryRun:true});
  const progress=[];await s.wait('wf',{timeout:12,onProgress:item=>progress.push(item)});
  await s.resume('wf',{requestId:'resume_1',prompt:'changed prompt'});await s.stop('wf',{requestId:'stop_1'});
  assert.deepEqual(calls[0].args.payload.plan.source,{project_id:'clip_1',revision:7});assert.equal(calls[0].args.payload.dry_run,true);
  assert.deepEqual(calls[1],{name:'studio_read',args:{kind:'workflow',request_id:'wf',wait:true,timeout:12}});
  assert.deepEqual(calls[2].args,{action:'workflow_resume',request_id:'resume_1',payload:{workflow_id:'wf',prompt:'changed prompt'}});
  assert.deepEqual(calls[3].args,{action:'workflow_stop',request_id:'stop_1',payload:{workflow_id:'wf'}});assert.equal(progress[0].status,'needs_input');assert.equal(progress[0].job_stage,'sampling');assert.equal(progress[0].step,4);assert.equal(progress[0].steps,8);
});
test('invalid plans and foreign references fail before any transport call',()=>{
  let calls=0;const s=createStudio(async()=>{calls++;return {};});const a=s.plan(),b=s.plan();
  assert.throws(()=>a.extend(b.openVideo('x'),options),/different plan/);
  assert.throws(()=>a.extend(a.openVideo('x'),{...options,steps:0}),/steps/);
  assert.throws(()=>s.submit({version:1,source:{path:'x'},extend:options},{requestId:'bad id'}),/requestId/);
  assert.equal(calls,0);
});
test('MCP tool and transport errors are surfaced without automatic retries',async()=>{
  let count=0;const s=createStudio(async()=>{count++;return {isError:true,structuredContent:{error:'conflict',status:409}};});
  await assert.rejects(s.status('wf'),e=>e instanceof StudioError&&e.status===409);assert.equal(count,1);
  const t=createStudio(async()=>{count++;throw Error('offline');});await assert.rejects(t.status('wf'),/offline/);assert.equal(count,2);
});
test('local CLI sends JSON through stdin with no shell and reports structured errors',async()=>{
  const python=process.env.STUDIO_TEST_PYTHON;if(!python)throw Error('STUDIO_TEST_PYTHON must name a Python executable');
  const root=await mkdtemp(join(tmpdir(),'studio-sdk-'));
  try{
    await writeFile(join(root,'agent.py'),`import json,sys\ndata=json.load(sys.stdin)\nif data.get('fail'):\n print(json.dumps({'error':'denied','status':403}));sys.exit(1)\nprint(json.dumps({'tool':sys.argv[-3], 'received':data},ensure_ascii=False))\n`);
    const call=createCliTransport({root,python});const value=await call('studio_do',{text:'Привет & $(no shell)'});
    assert.equal(value.tool,'studio_do');assert.equal(value.received.text,'Привет & $(no shell)');
    await assert.rejects(call('studio_do',{fail:true}),e=>e instanceof StudioError&&e.status===403);
  }finally{await rm(root,{recursive:true,force:true});}
});
test('real TypeScript example runs end to end through the CLI transport',async()=>{
  const python=process.env.STUDIO_TEST_PYTHON;if(!python)throw Error('STUDIO_TEST_PYTHON must name a Python executable');
  const root=await mkdtemp(join(tmpdir(),'studio-sdk-example-'));
  try{
    await writeFile(join(root,'agent.py'),`import json,sys\ndata=json.load(sys.stdin)\nif data.get('action')=='workflow_start':\n print(json.dumps({'workflow_id':data['request_id'],'status':'queued','stage':'queued'}))\nelse:\n print(json.dumps({'workflow_id':data['request_id'],'status':'completed','stage':'done','output_path':'C:/result.mp4'}))\n`);
    const example=fileURLToPath(new URL('./example.mts',import.meta.url));
    const {stdout}=await promisify(execFile)(process.execPath,['--experimental-strip-types',example],{env:{...process.env,STUDIO_ROOT:root,STUDIO_PYTHON:python,STUDIO_VIDEO:'C:/input.mp4',STUDIO_PROMPT:'{{endpoint}} walks',STUDIO_REQUEST_ID:'example_1'}});
    assert.match(stdout,/Started example_1 queued/);assert.match(stdout,/completed C:\/result\.mp4/);
  }finally{await rm(root,{recursive:true,force:true});}
});

test('batch sends one complete plan and exposes current progress and completed outputs',async()=>{
  const calls=[], s=createStudio(async(name,args)=>{
    calls.push({name,args});
    if(name==='studio_read') return {workflow_id:'batch_1',status:'needs_input',stage:'labels',job_id:'job_2',job_stage:'sampling',step:4,steps:8,total:2,completed_count:1,current_index:1,output_paths:['C:/first.mp4']};
    return {workflow_id:'batch_1',status:'queued',stage:'queued'};
  });
  const single=path=>{const p=s.plan();return p.output(p.extend(p.openVideo(path),options));};
  const items=[single('C:/first.mp4'),single('C:/second.mp4')];
  const plan=s.batch(items);items[0].extend.prompt='changed';
  await s.submit(plan,{requestId:'batch_1'});
  assert.equal(calls.length,1);assert.deepEqual(calls[0].args.payload.plan,{version:1,items:[single('C:/first.mp4'),single('C:/second.mp4')]});
  plan.items[1].extend.prompt='changed after submit';assert.equal(calls[0].args.payload.plan.items[1].extend.prompt,options.prompt);
  const progress=[];const state=await s.wait('batch_1',{onProgress:p=>progress.push(p)});
  assert.deepEqual(state.output_paths,['C:/first.mp4']);assert.equal(progress[0].total,2);assert.equal(progress[0].completed_count,1);assert.equal(progress[0].current_index,1);assert.deepEqual(progress[0].output_paths,['C:/first.mp4']);assert.equal(progress[0].job_id,'job_2');assert.equal(progress[0].step,4);
  await s.resume('batch_1',{requestId:'resume_batch',prompt:'revised current prompt'});
  assert.deepEqual(calls[2].args.payload,{workflow_id:'batch_1',prompt:'revised current prompt'});
});
test('batch rejects empty, nested, mixed and invalid items before transport',()=>{
  let calls=0;const s=createStudio(async()=>{calls++;return {};});
  const good={version:1,source:{path:'x'},extend:options};
  assert.throws(()=>s.batch([]),/non-empty/);
  assert.throws(()=>s.batch([s.batch([good])]),/single plans/);
  assert.throws(()=>s.batch([good,{...good,extend:{...options,steps:0}}]),/steps/);
  assert.throws(()=>s.submit({version:1,items:[good],source:{path:'x'}},{requestId:'x'}),/cannot have/);
  assert.throws(()=>s.submit({version:1,items:[]},{requestId:'x'}),/non-empty/);
  assert.equal(calls,0);
});
test('batch TypeScript example runs through CLI with one submission',async()=>{
  const python=process.env.STUDIO_TEST_PYTHON;if(!python)throw Error('STUDIO_TEST_PYTHON must name a Python executable');
  const root=await mkdtemp(join(tmpdir(),'studio-sdk-batch-'));
  try{
    await writeFile(join(root,'agent.py'),`import json,sys\ndata=json.load(sys.stdin)\nif data.get('action')=='workflow_start':\n assert len(data['payload']['plan']['items'])==2\n print(json.dumps({'workflow_id':data['request_id'],'status':'queued','stage':'queued'}))\nelse:\n print(json.dumps({'workflow_id':data['request_id'],'status':'completed','stage':'done','total':2,'completed_count':2,'current_index':1,'output_paths':['C:/one.mp4','C:/two.mp4']}))\n`);
    const example=fileURLToPath(new URL('./batch.mts',import.meta.url));
    const {stdout}=await promisify(execFile)(process.execPath,['--experimental-strip-types',example],{env:{...process.env,STUDIO_ROOT:root,STUDIO_PYTHON:python,STUDIO_VIDEO:'C:/one.mp4',STUDIO_VIDEO_2:'C:/two.mp4',STUDIO_PROMPT:'walks',STUDIO_REQUEST_ID:'batch_1'}});
    assert.match(stdout,/Started batch_1 queued/);assert.match(stdout,/completed.*C:\/one\.mp4.*C:\/two\.mp4/);
  }finally{await rm(root,{recursive:true,force:true});}
});

test('preview revision exposes original job and exact agent-authored prompt',async()=>{
  const calls=[], s=createStudio(async(name,args)=>{calls.push({name,args}); return {job_id:'old',status:'revising',revision_job_id:null};});
  await s.previewEdit('old',{projectId:'p'});
  await s.previewRevise('old',{requestId:'r',projectId:'p',mode:'prompt',prompt:'exact',feedback:'left'});
  assert.deepEqual(calls[0],{name:'studio_read',args:{kind:'preview_edit',job_id:'old',project_id:'p'}});
  assert.deepEqual(calls[1],{name:'studio_do',args:{action:'preview_revise',request_id:'r',project_id:'p',payload:{job_id:'old',mode:'prompt',prompt:'exact',feedback:'left'}}});
  assert.throws(()=>s.previewRevise('old',{requestId:'r',mode:'writer'}),/external author/);
});

test('retry an explicitly failed preview attempt with a fresh request id',async()=>{
  const calls=[];
  const s=createStudio(async(name,args)=>{
    calls.push({name,args});
    return name==='studio_read'?{attempt:2,retryable:true,error:'busy'}:
      {job_id:'old',status:'revising',revision_job_id:null,attempt:3};
  });
  const failure=await s.previewEdit('old');
  const options={requestId:'retry3',mode:'seed',seed:42,retry:true,attempt:failure.attempt};
  assert.equal((await s.previewRevise('old',options)).attempt,3);
  assert.deepEqual(calls[1],{name:'studio_do',args:{action:'preview_revise',request_id:'retry3',
    payload:{job_id:'old',mode:'seed',seed:42,retry:true,attempt:2}}});
  for(const invalid of [{attempt:0},{attempt:undefined},{attempt:1.5},{retry:false},{retry:1}])
    assert.throws(()=>s.previewRevise('old',{...options,...invalid}),/retry/);
  assert.equal(calls.length,2);
});

test('preview receipts preserve failure details without swallowing MCP or CLI errors',async()=>{
  const failed={job_id:'old',status:'failed',error:'busy',attempt:1,retryable:true};
  const args={mode:'seed',requestId:'first'};
  const mcp=createStudio(async()=>({isError:false,structuredContent:failed}));
  assert.deepEqual(await mcp.previewRevise('old',args),failed);
  const denied=createStudio(async()=>({isError:true,structuredContent:failed}));
  await assert.rejects(denied.previewRevise('old',args),/busy/);
  const invalid=createStudio(async()=>({error:'denied',status:403,attempt:1,retryable:false}));
  await assert.rejects(invalid.previewEdit('old'),e=>e.status===403);
  const root=await mkdtemp(join(tmpdir(),'studio-sdk-preview-'));
  try{
    await writeFile(join(root,'agent.py'),`import json,sys
data=json.load(sys.stdin)
receipt={'job_id':'old','error':'busy','attempt':1,'retryable':True}
if 'action' in data:receipt['status']='failed'
print(json.dumps(receipt))
if data.get('request_id')=='denied':sys.exit(1)
`);
    const cli=createStudio(createCliTransport({root,python:process.env.STUDIO_TEST_PYTHON}));
    assert.equal((await cli.previewEdit('old')).attempt,1);
    assert.deepEqual(await cli.previewRevise('old',args),failed);
    await assert.rejects(cli.previewRevise('old',{...args,requestId:'denied'}),/busy/);
  }finally{await rm(root,{recursive:true,force:true});}
});
