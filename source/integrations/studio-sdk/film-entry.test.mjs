import {test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp, readFile, writeFile, rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {journalPath, readJournal, writeJournal, mergeWarnings, progressView, resolveFilmAuthorization, faceRefineExplanation} from './film.mts';

test('warning journal survives repeated calls and is scoped to project and authorization', async () => {
  const dir=await mkdtemp(join(tmpdir(),'studio-film-'));
  try {
    const path=journalPath(join(dir,'film.json'),'project','secret-authorization');
    assert.notEqual(path,journalPath(join(dir,'film.json'),'project','different'));
    assert.equal(journalPath('{}','project','authorization'),undefined);
    assert.deepEqual(await readJournal(path),[]);
    await writeJournal(path,[{jobId:'job-1',message:'FaceRefine skipped'}]);
    const old=await readJournal(path);
    await writeJournal(path,mergeWarnings(old,[{jobId:'job-2',message:'token=abc'}],old));
    const text=await readFile(path,'utf8');
    assert.ok(!text.includes('secret-authorization')); assert.ok(!text.includes('token=abc'));
    assert.deepEqual(await readJournal(path),[{jobId:'job-1',message:'FaceRefine skipped'},{jobId:'job-2',message:'token=[скрыто]'}]);
    await writeFile(path,'broken'); await assert.rejects(readJournal(path));
  } finally { await rm(dir,{recursive:true,force:true}); }
});
test('technical stage names are replaced without concealing error messages', () => {
  const p=progressView({stage:'StudioDecodeContinuation',message:'CUDA failed'});
  assert.equal(p.jobStage,'Подготовка видео'); assert.equal(p.message,'CUDA failed');
  assert.equal(progressView({stage:'studio-recovery-12',message:'studio-recovery-12'}).message,'Узел обработки 12');
  assert.equal(progressView({stage:'Обработка: StudioDecodeContinuation'}).jobStage,'Подготовка видео');
  assert.equal(progressView({message:'Обработка: studio-recovery-12'}).message,'Узел обработки 12');
  for (const value of ['Генерация видео', 'Рефайн лица', 'Шаг 12 из 30', 'Rendering failed: CUDA error', 'decode failed', 'StudioDecodeContinuation failed']) {
    const view=progressView({stage:value,message:value});
    assert.equal(view.jobStage,value); assert.equal(view.message,value);
  }
  assert.equal(progressView({stage:12,message:34}).jobStage,12);
  assert.equal(progressView({stage:12,message:34}).message,34);
});
import {createReviewAgent} from './review-agent.mjs';
const wait = ms => new Promise(resolve=>setTimeout(resolve,ms));
test('agent review ignores stale and unrelated decisions, then accepts the matching one', async () => {
  const dir=await mkdtemp(join(tmpdir(),'studio-review-'));
  try {
    const path=join(dir,'t1.review.json'), decision=join(dir,'t1.decision.json');
    const events=[];
    await writeFile(decision,JSON.stringify({projectId:'other',sceneIndex:0,takeId:'t1',reviewId:'stale',decision:'accept',reason:'',prompt:''}));
    const review=createReviewAgent({directory:dir,projectId:'p1',scenes:[{description:'Goal',prompt:'Original'}],timeoutSeconds:2,pollMs:10,notify:x=>events.push(x),getContext:async r=>({prompt:r.takeId==='t1'?'Original':'Revised',contextFrames:22})});
    const pending=review({sceneIndex:0,takeId:'t1',outputPath:'C:/take.mp4'});
    while (!events.length) await wait(10);
    const request=JSON.parse(await readFile(path,'utf8'));
    assert.equal(request.sceneGoal,'Goal'); assert.equal(request.prompt,'Original');
    await writeFile(decision,JSON.stringify({...request,projectId:'wrong',decision:'accept',reason:'',prompt:''}));
    await wait(40);
    await writeFile(decision,JSON.stringify({...request,decision:'retake',reason:'missing object',prompt:'Revised'}));
    assert.deepEqual(await pending,{sceneIndex:0,takeId:'t1',decision:'retake',reason:'missing object',prompt:'Revised'});
    const pending2=review({sceneIndex:0,takeId:'t2',outputPath:'C:/take2.mp4'});
    while (events.length<2) await wait(10);
    const second=JSON.parse(await readFile(join(dir,'t2.review.json'),'utf8'));
    assert.equal(second.prompt,'Revised'); assert.equal(second.contextFrames,22);
    await writeFile(join(dir,'t2.decision.json'),JSON.stringify({...second,decision:'pause'}));
    assert.equal(await pending2,undefined);
  } finally { await rm(dir,{recursive:true,force:true}); }
});
test('agent review timeout safely pauses and unsafe take IDs are rejected', async () => {
  const dir=await mkdtemp(join(tmpdir(),'studio-review-'));
  try {
    const review=createReviewAgent({directory:dir,projectId:'p',scenes:[],timeoutSeconds:0.03,pollMs:5});
    assert.equal(await review({sceneIndex:0,takeId:'t',outputPath:'x'}),undefined);
    await assert.rejects(review({sceneIndex:0,takeId:'../bad'}));
  } finally { await rm(dir,{recursive:true,force:true}); }
});
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
test('film entry runs twice against a fake CLI and restores warnings', {skip:!process.env.STUDIO_TEST_PYTHON}, async () => {
  const dir=await mkdtemp(join(tmpdir(),'studio-entry-'));
  try {
    await writeFile(join(dir,'agent.py'), `import json,sys\na=json.load(sys.stdin)\nkind=a.get('kind')\naction=a.get('action')\nif action=='film_authorize': r={'authorization_id':'a'}\nelif action: r={'id':'p','revision':1}\nelif kind=='project': r={'id':'p','scenes':[{'index':0,'takes':[{'id':'t','prompt':'Current prompt'}]}]}\nelif kind=='inputs': r={}\nelif kind=='film': r={'authorized':True,'authorization_id':'a','revision':1,'next':'select','next_scene_index':0,'eligible_takes':[{'current':True,'take_id':'t','job_id':'j'}]}\nelif kind=='job': r={'status':'completed','message':'FaceRefine skipped'}\nelif kind=='result': r={'project_id':'p','take_id':'t','output_path':'C:/take.mp4','technical_success':True}\nelse: r={}\nprint(json.dumps(r))\n`);
    const input=join(dir,'film.json');
    await writeFile(input,JSON.stringify({prepare:{requestId:'prep',plan:'plan',scenes:[{description:'scene',prompt:'prompt'}],approvePlan:true},authorization:{requestId:'auth',targetSeconds:8,userInstruction:'film'},run:{requestId:'run',selection:'review',confirmPrompts:true}}));
    const script=fileURLToPath(new URL('./film.mts',import.meta.url));
    for (let i=0;i<2;i++) {
      const run=spawnSync(process.execPath,[script],{encoding:'utf8',env:{...process.env,STUDIO_ROOT:dir,STUDIO_PYTHON:process.env.STUDIO_TEST_PYTHON,STUDIO_FILM_JSON:input,STUDIO_REVIEW_DIR:''}});
      assert.equal(run.status,0,run.stderr);
      const lines=run.stdout.trim().split(/\r?\n/).map(x=>JSON.parse(x));
      const result=lines.find(x=>x.stage==='result');
      assert.equal(result.status,'needs_input'); assert.equal(result.review.takeId,'t');
      assert.deepEqual(result.warnings,[{jobId:'j',message:'FaceRefine skipped'}]);
    }
  } finally { await rm(dir,{recursive:true,force:true}); }
});

test('agent review abort cancels the polling timer without taking a decision', async () => {
  const dir=await mkdtemp(join(tmpdir(),'studio-review-abort-'));
  try {
    const events=[]; const controller=new AbortController();
    const review=createReviewAgent({directory:dir,projectId:'p',scenes:[],timeoutSeconds:20,pollMs:15000,notify:x=>events.push(x)});
    const pending=review({sceneIndex:0,takeId:'t',outputPath:'x'},{signal:controller.signal});
    while (!events.length) await wait(5);
    const started=Date.now(); controller.abort();
    assert.equal(await pending,undefined); assert.ok(Date.now()-started<1000);
    assert.ok(!events.some(x=>x.stage==='review_timeout'));
  } finally { await rm(dir,{recursive:true,force:true}); }
});


test('review bridge accepts seed-only retake with no prompt', async () => {
  const dir=await mkdtemp(join(tmpdir(),'studio-review-seed-'));
  try {
    const events=[];
    const review=createReviewAgent({directory:dir,projectId:'p',scenes:[],timeoutSeconds:2,pollMs:5,notify:x=>events.push(x),getContext:()=>({prompt:'Original'})});
    const pending=review({sceneIndex:0,takeId:'t',outputPath:'t.mp4'});
    while (!events.length) await wait(5);
    const request=JSON.parse(await readFile(join(dir,'t.review.json'),'utf8'));
    const {prompt, ...identity}=request;
    await writeFile(join(dir,'t.decision.json'),JSON.stringify({...identity,decision:'retake',reason:'missing object'}));
    assert.deepEqual(await pending,{sceneIndex:0,takeId:'t',decision:'retake',reason:'missing object',prompt:undefined});
  } finally { await rm(dir,{recursive:true,force:true}); }
});


test('restart reauthorization checks project and exact contract, preserves lineage and replays pending receipt', async () => {
  const prepared={id:'p',plan:'plan',idea:'idea',scenes:[{id:'s',description:'scene',duration:5}]};
  const project={...prepared,plan_approved:true,revision:7,agent_film:{id:'old',state:'active',user_instruction:'make film',target_seconds:5}};
  const film={authorized:true,authorization_id:'old',next:'blocked',revision:7,problem:'Studio была закрыта. Продолжение автоматически не возобновляется.'};
  let saved; const calls=[];
  const args={projectId:'p',initial:{authorization_id:'old'},prepared,project,film,instruction:'make film',targetSeconds:5,
    recovery:{version:1,ids:['old']},save:async v=>{saved=structuredClone(v)},authorize:async (revision,id)=>{calls.push({revision,id}); return {authorization_id:'new'}}};
  assert.equal(await resolveFilmAuthorization(args),'new'); assert.equal(calls.length,1); assert.deepEqual(saved.ids,['old','new']);
  const next={...args,project:{...project,revision:8,agent_film:{...project.agent_film,id:'new'}},film:{...film,authorization_id:'new',revision:8,next:'select',problem:null},recovery:saved};
  assert.equal(await resolveFilmAuthorization(next),'new'); assert.equal(calls.length,1);
  await assert.rejects(resolveFilmAuthorization({...next,project:{...next.project,plan:'foreign'}}));
  await assert.rejects(resolveFilmAuthorization({...next,instruction:'another request'}));
  await assert.rejects(resolveFilmAuthorization({...next,recovery:{version:1,ids:['old']}}));
  const pending={version:1,ids:['old'],pending:{oldId:'old',revision:7,requestId:calls[0].id}};
  assert.equal(await resolveFilmAuthorization({...next,recovery:pending}),'new'); assert.equal(calls[1].id,calls[0].id);
  await assert.rejects(resolveFilmAuthorization({...args,film:{...film,problem:'другая ошибка'}}));
});


test('known completed authorization returns result without authorizing, rejects stopped, unapproved and foreign cases', async () => {
  const prepared={id:'p',plan:'plan',scenes:[{id:'s',description:'scene',duration:5}]};
  const project={...prepared,plan_approved:true,revision:8,agent_film:{id:'new',state:'completed',user_instruction:'make film',target_seconds:5}};
  const film={authorized:true,authorization_id:'new',state:'completed',next:'result',revision:8,problem:null};
  let writes=0;
  const args={projectId:'p',initial:{authorization_id:'old'},prepared,project,film,instruction:'make film',targetSeconds:5,
    recovery:{version:1,ids:['old','new']},save:async()=>{writes++},authorize:async()=>{writes++; return {}}};
  assert.equal(await resolveFilmAuthorization(args),'new'); assert.equal(writes,0);
  await assert.rejects(resolveFilmAuthorization({...args,project:{...project,plan_approved:false}}));
  await assert.rejects(resolveFilmAuthorization({...args,project:{...project,agent_film:{...project.agent_film,state:'stopped'}}}));
  await assert.rejects(resolveFilmAuthorization({...args,film:{...film,next:'blocked'}}));
  await assert.rejects(resolveFilmAuthorization({...args,recovery:{version:1,ids:['old'],pending:{oldId:'old',revision:7,requestId:'old-request'}}}));
  await assert.rejects(resolveFilmAuthorization({...args,instruction:'other'}));
  assert.equal(writes,0);
});

test('face refinement reports Studio setting and request provenance without inventing timing or origin',()=>{
 const inherited=faceRefineExplanation({face_refine:true},{},{});
 assert.equal(inherited.effective,true); assert.equal(inherited.sceneRequestSpecified,false); assert.equal(inherited.projectRequestSpecified,false);
 assert.match(inherited.requestNote,/источник не сообщён/); assert.match(inherited.passNote,/дополнительный проход/);
 const explicit=faceRefineExplanation({face_refine:false},{},{face_refine:true});
 assert.equal(explicit.projectRequest,true); assert.equal(explicit.effective,false); assert.match(explicit.passNote,/выключен/);
 const unknown=faceRefineExplanation({}, {face_refine:false}, {});
 assert.equal(unknown.effective,null); assert.equal(unknown.sceneRequest,false); assert.match(unknown.passNote,/неизвестна/);
});
