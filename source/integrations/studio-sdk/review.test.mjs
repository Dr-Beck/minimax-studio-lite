import {test} from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,readFile,writeFile,rm} from 'node:fs/promises';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {spawnSync} from 'node:child_process';
import {fileURLToPath} from 'node:url';
import {createReviewAgent} from './review-agent.mjs';
const cli=fileURLToPath(new URL('./review.mts',import.meta.url));
const run=(...args)=>spawnSync(process.execPath,[cli,...args],{encoding:'utf8'});
const delay=ms=>new Promise(r=>setTimeout(r,ms));
test('CLI review decision is bound to the displayed take and consumed by the bridge',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'studio-review-cli-'));
 try {
  const events=[];
  const bridge=createReviewAgent({directory:dir,projectId:'p',scenes:[{description:'Показать дом'}],pollMs:10,timeoutSeconds:4,notify:e=>events.push(e)});
  const pending=bridge({sceneIndex:0,takeId:'t1',outputPath:'C:/t1.mp4'});
  while(!events.length) await delay(10);
  const shown=run('show',dir); assert.equal(shown.status,0,shown.stderr);
  const view=JSON.parse(shown.stdout); assert.equal(view.review.sceneGoal,'Показать дом');
  const incomplete=run('decide',dir,'--nonce',view.nonce,'--decision','accept','--visual','Дом виден');
  assert.notEqual(incomplete.status,0);
  const done=run('decide',dir,'--nonce',view.nonce,'--decision','retake','--visual','Дома нет','--audio','Речь разборчива','--reason','Нет дома');
  assert.equal(done.status,0,done.stderr);
  assert.deepEqual(await pending,{sceneIndex:0,takeId:'t1',decision:'retake',reason:'Нет дома',prompt:undefined});
  const decision=JSON.parse(await readFile(join(dir,'t1.decision.json'),'utf8'));
  assert.equal(decision.assessment.sceneGoal,'Показать дом'); assert.equal(decision.assessment.outputPath,'C:/t1.mp4');
  const pending2=bridge({sceneIndex:0,takeId:'t2',outputPath:'C:/t2.mp4'});
  while(events.length<2) await delay(10);
  const path2=join(dir,'t2.review.json');
  const directoryView=JSON.parse(run('show',dir).stdout); assert.equal(directoryView.review.takeId,'t2');
  const retry=run('decide',join(dir,'t1.review.json'),'--nonce',view.nonce,'--decision','accept','--visual','x','--audio','y');
  assert.notEqual(retry.status,0); assert.match(retry.stderr,/уже записано/);
  assert.deepEqual(JSON.parse(await readFile(join(dir,'t1.decision.json'),'utf8')),decision);
  assert.notEqual(run('decide',path2,'--nonce',view.nonce,'--decision','accept','--visual','ok','--audio','ok').status,0);
  const next=JSON.parse(run('show',path2).stdout);
  assert.equal(run('decide',path2,'--nonce',next.nonce,'--decision','pause').status,0);
  assert.equal(await pending2,undefined);
 } finally {await rm(dir,{recursive:true,force:true});}
});
test('a changed review of the same take invalidates the displayed nonce',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'studio-review-cli-'));
 try {
  const path=join(dir,'t.review.json'), review={projectId:'p',sceneIndex:0,takeId:'t',reviewId:'one',sceneGoal:'goal',outputPath:'video'};
  await writeFile(path,JSON.stringify(review)); const view=JSON.parse(run('show',path).stdout);
  await writeFile(path,JSON.stringify({...review,reviewId:'two'}));
  const result=run('decide',path,'--nonce',view.nonce,'--decision','accept','--visual','ok','--audio','ok');
  assert.notEqual(result.status,0); assert.match(result.stderr,/устарел/);
  await assert.rejects(readFile(join(dir,'t.decision.json')));
 } finally {await rm(dir,{recursive:true,force:true});}
});

test('directory ignores only matching decisions and refuses ambiguous pending reviews',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'studio-review-cli-'));
 try {
  const one={projectId:'p',sceneIndex:0,takeId:'one',reviewId:'r1'}, two={projectId:'p',sceneIndex:1,takeId:'two',reviewId:'r2'};
  await writeFile(join(dir,'one.review.json'),JSON.stringify(one));
  await writeFile(join(dir,'two.review.json'),JSON.stringify(two));
  await writeFile(join(dir,'one.decision.json'),JSON.stringify({...one,reviewId:'old',decision:'accept'}));
  assert.notEqual(run('show',dir).status,0);
  await writeFile(join(dir,'one.decision.json'),JSON.stringify({...one,decision:'accept'}));
  assert.equal(JSON.parse(run('show',dir).stdout).review.takeId,'two');
  await writeFile(join(dir,'one.decision.json'),JSON.stringify({...one,decision:'invalid'}));
  assert.notEqual(run('show',dir).status,0);
 } finally { await rm(dir,{recursive:true,force:true}); }
});
import {existsSync} from 'node:fs';
test('show --media prepares separate evidence and leaves ordinary show independent',async t=>{
 const root=process.cwd(), ffmpeg=join(root,'runtime','bin','ffmpeg.exe'), python=join(root,'runtime','python','python.exe');
 if (!existsSync(ffmpeg) || !existsSync(python) || !existsSync(join(root,'runtime','bin','ffprobe.exe'))) return t.skip('Studio media tools unavailable');
 const dir=await mkdtemp(join(tmpdir(),'студия-проверка-'));
 try {
  const video=join(dir,'video.mp4');
  const gen=spawnSync(ffmpeg,['-v','error','-f','lavfi','-i','color=c=red:s=64x64:r=5:d=1','-f','lavfi','-i','sine=frequency=440:duration=1','-c:v','libx264','-c:a','aac','-shortest',video],{encoding:'utf8'});
  assert.equal(gen.status,0,gen.stderr);
  const review=join(dir,'take.review.json');
  await writeFile(review,JSON.stringify({projectId:'p',sceneIndex:0,takeId:'take',reviewId:'r',sceneGoal:'Красный экран',outputPath:video}));
  const invoke=()=>spawnSync(process.execPath,[cli,'show',review,'--media'],{encoding:'utf8',env:{...process.env,STUDIO_ROOT:root},timeout:60000});
  const first=invoke(); assert.equal(first.status,0,first.stderr);
  const result=JSON.parse(first.stdout); assert.equal(result.media.sceneGoal,'Красный экран');
  assert.ok(result.nonce && existsSync(result.media.report) && existsSync(result.media.overview) && existsSync(result.media.audio));
  const saved=JSON.parse(await readFile(result.media.report,'utf8'));
  assert.equal(result.media.sceneGoal,saved.sceneGoal); assert.equal(result.media.overview,saved.overview); assert.equal(result.media.audio,saved.audio); assert.ok(result.media.report.includes('студия-проверка-')); assert.match(result.audioNotice,/не означают/);
  assert.ok(result.media.frames.length && result.media.frames.every(frame=>Number.isFinite(frame.seconds)));
  const motion=spawnSync(process.execPath,[cli,'show',review,'--media','--at','0.5','--window','0.5'],{encoding:'utf8',env:{...process.env,STUDIO_ROOT:root},timeout:60000});
  assert.equal(motion.status,0,motion.stderr); const movement=JSON.parse(motion.stdout);
  assert.ok(existsSync(movement.media.motion)); assert.ok(movement.media.motionNote); assert.ok(movement.media.detail); assert.equal(movement.nonce,result.nonce);
  assert.notEqual(run('show',review,'--window','1').status,0);
  const second=invoke(); assert.equal(second.status,0,second.stderr);
  assert.notEqual(JSON.parse(second.stdout).media.report,result.media.report);
  assert.ok(existsSync(result.media.report));
  const ordinary=spawnSync(process.execPath,[cli,'show',review],{encoding:'utf8',env:{...process.env,STUDIO_ROOT:join(dir,'missing')}});
  assert.equal(ordinary.status,0,ordinary.stderr);
 } finally {await rm(dir,{recursive:true,force:true});}
});

test('audio observations distinguish a listener from unverified sound',async()=>{
 const dir=await mkdtemp(join(tmpdir(),'studio-audio-review-'));
 try {
  const path=join(dir,'t.review.json'), review={projectId:'p',sceneIndex:0,takeId:'t',reviewId:'r'};
  await writeFile(path,JSON.stringify(review)); let view=JSON.parse(run('show',path).stdout);
  let done=run('decide',path,'--nonce',view.nonce,'--decision','retake','--visual','Нет дома','--audio-status','not_checked','--reason','Нет дома');
  assert.equal(done.status,0,done.stderr);
  let choice=JSON.parse(await readFile(join(dir,'t.decision.json'),'utf8'));
  assert.equal(choice.assessment.audioStatus,'not_checked'); assert.equal(choice.assessment.audio,null); assert.equal(choice.assessment.audioListener,null);
  await writeFile(path,JSON.stringify({...review,reviewId:'next'})); view=JSON.parse(run('show',path).stdout);
  done=run('decide',path,'--nonce',view.nonce,'--decision','accept','--visual','Дом есть','--audio','Слышна реплика','--audio-status','heard','--audio-listener','Антон');
  assert.equal(done.status,0,done.stderr); choice=JSON.parse(await readFile(join(dir,'t.decision.json'),'utf8'));
  assert.equal(choice.assessment.audioStatus,'heard'); assert.equal(choice.assessment.audioListener,'Антон');
 } finally {await rm(dir,{recursive:true,force:true});}
});
