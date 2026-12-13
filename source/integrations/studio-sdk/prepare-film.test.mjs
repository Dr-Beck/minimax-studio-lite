import {test} from 'node:test';
import assert from 'node:assert/strict';
import {createStudio} from './index.mjs';

test('film prepare uses stable receipts, assigns cast before prompts, and explicitly approves', async () => {
  const receipts = new Map(), calls = []; let lost = true, count = 0;
  const transport = async (name, args) => {
    calls.push(structuredClone(args)); assert.equal(name, 'studio_do');
    const signature = JSON.stringify(args);
    if (receipts.has(args.request_id)) {
      const saved = receipts.get(args.request_id); assert.equal(signature, saved.signature); return saved.value;
    }
    count++;
    const value = {id:'p1',revision:count};
    receipts.set(args.request_id,{signature,value});
    if (args.action === 'update' && lost) {lost = false; throw Error('lost response');}
    return {structuredContent:value};
  };
  const film = createStudio(transport).film;
  const options = {requestId:'prepared_1',plan:'A story', scenes:[{description:'Clouds',prompt:'A detailed prompt',duration:8,steps:6}],characters:[{id:'person_1',role:'hero'}],resolution_mp:1,approvePlan:true};
  await assert.rejects(film.prepare(options), /lost response/);
  const result = await film.prepare(options);
  assert.deepEqual(calls.map(x=>x.action),['create','refmod_assign','update','create','refmod_assign','update','approve_plan']);
  assert.equal(count,4); assert.equal(result.projectId,'p1'); assert.equal(result.revision,4);
  assert.equal(calls[1].payload.scope,'project'); assert.equal(calls[2].payload.scenes[0].prompt,'A detailed prompt');
  assert.equal(calls[2].payload.scenes[0].index,0); assert.equal(calls[0].payload.resolution_mp,1);
  assert.ok(calls.every(x=>x.request_id.length <= 64));
});

test('film preparation does not approve unless requested', async () => {
  const actions=[];
  const studio=createStudio(async (_name,args)=>{actions.push(args.action); return {id:'p',revision:actions.length};});
  await studio.film.prepare({requestId:'x',plan:'Story',scenes:[{description:'scene',prompt:'prompt'}]});
  assert.deepEqual(actions,['create','update']);
});

test('references use separate stable receipts, precede inputs and prompts, and retry without mutations', async () => {
  const receipts = new Map(), calls = []; let revision = 0, lose = true;
  const studio = createStudio(async (name,args) => {
    calls.push({name,...structuredClone(args)});
    if (name === 'studio_read') return {scene_index:args.scene_index,labels:[{label:'Picture 1',description:'hero'}]};
    const signature = JSON.stringify(args), receipt = receipts.get(args.request_id);
    if (receipt) {assert.equal(signature,receipt.signature); return receipt.value;}
    const value = {id:'p',revision:++revision}; receipts.set(args.request_id,{signature,value});
    if (args.action === 'update' && lose) {lose = false; throw Error('lost');}
    return value;
  });
  const options = {requestId:'refs',recipe:'reference_video',plan:'Story',scenes:[{description:'scene',prompt:'prompt'}],references:[{path:'a.png',description:'hero'},{path:'b.png',description:'room'}]};
  await assert.rejects(studio.film.prepare(options), /lost/);
  const result = await studio.film.prepare(options);
  assert.equal(revision,4); assert.equal(result.inputs[0].labels[0].label,'Picture 1');
  assert.deepEqual(calls.slice(0,5).map(x=>x.action || x.kind),['create','import_media','import_media','inputs','update']);
  assert.notEqual(calls[1].request_id,calls[2].request_id);
  assert.deepEqual(calls[1].payload,{revision:1,path:'a.png',purpose:'reference',description:'hero'});
  assert.equal(calls[2].payload.revision,2);
  await assert.rejects(studio.film.prepare({...options,references:[{path:'',description:'hero'}]}), /references require/);
});
