// Explicit local REST integration test. Creates and retains one [QA] project.
// Never calls plan generation, render, accept, engine, upload or export endpoints.
const assert=require('node:assert/strict');
const origin='http://127.0.0.1:8190';
async function request(route,method='GET',body){const r=await fetch(origin+route,{method,headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined});const data=await r.json();return {status:r.status,data};}
(async()=>{
 const created=await request('/api/projects','POST',{title:'[QA] Designer integration — 09.09',idea:'Проверка сохранения интерфейса. Герой на берегу читает письмо. Без генерации.',scene_count:2,duration:8,aspect_ratio:'9:16'});
 assert.ok([200,201].includes(created.status));let p=created.data;console.log('QA_PROJECT_ID='+p.id);const route='/api/projects/'+p.id;
 assert.equal(p.scenes.length,2);const untouched=JSON.stringify(p.scenes[1]);const oldRevision=p.revision;
 const saved=await request(route,'PUT',{revision:p.revision,title:'[QA] Designer integration — сохранено',plan:'Сцена 1: герой на берегу. Сцена 2: герой читает письмо.',scenes:[{index:0,prompt:'Герой на берегу; плавный наезд камеры. Тест без рендера.',continuity:'none',context_frames:22,quality:'draft',attention:'sla',seed:12345}]});
 assert.equal(saved.status,200);p=saved.data;assert.ok(p.revision>oldRevision);assert.equal(JSON.stringify(p.scenes[1]),untouched);
 const read=await request(route);assert.equal(read.status,200);assert.equal(read.data.scenes[0].prompt,p.scenes[0].prompt);assert.equal(read.data.title,p.title);
 const conflict=await request(route,'PUT',{revision:oldRevision,title:'MUST NOT OVERWRITE'});assert.equal(conflict.status,409);
 const final=await request(route);assert.equal(final.data.title,p.title);assert.equal(final.data.jobs.length,0);assert.ok(final.data.scenes.every(s=>s.takes.length===0));
 console.log(JSON.stringify({id:p.id,revision:final.data.revision,checks:['create','sparse edit','read persisted fields','other scene unchanged','409 rejects stale write','zero jobs and takes'],generation:false},null,2));
})().catch(e=>{console.error(e);process.exitCode=1;});
