import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createFilmClient } from './film.mjs';

const options = { projectId: 'p', authorizationId: 'a', requestId: 'run1', selection: 'current', confirmPrompts: true, timeout: 2 };
function film(next, revision = 1) {
  const actions = { run: 'film_run', select: 'film_select', export: 'film_export' };
  return { authorized: true, authorization_id: 'a', revision, next, next_scene_index: 0, ...(next === 'result' ? { export_job_id: 'j', exports: [{ id: 'j', url: '/movie.mp4' }] } : {}),
    next_action: actions[next] ? { action: actions[next], project_id: 'p', payload: { revision, authorization_id: 'a', ...(next === 'export' ? {} : { scene_index: 0 }) } } :
      next === 'wait' || next === 'wait_export' ? { tool: 'studio_read', arguments: { kind: 'job', job_id: 'j' } } : null };
}

test('film flows through explicit prompt confirmation, render, selection, export and result', async () => {
  const states = ['inspect_inputs', 'run', 'wait', 'select', 'export', 'wait_export', 'result'];
  const writes = [], reads = []; let index = 0;
  const client = createFilmClient(async (name, args) => {
    if (name === 'studio_do') { writes.push(args); index++; return { job_id: args.action === 'film_run' || args.action === 'film_export' ? 'j' : undefined }; }
    reads.push(args.kind);
    if (args.kind === 'film') return film(states[index], index + 1);
    if (args.kind === 'inputs') return { revision: 1, prompt_readiness: 'unverified', feedback_needs_review: false };
    if (args.kind === 'job') { index++; return { status: 'completed' }; }
    if (args.kind === 'result') return { project_id: 'p', path: 'movie.mp4', download_url: '/movie.mp4', stale: false, technical_success: true, user_accepted: false };
  });
  const result = await client.run(options);
  assert.equal(result.status, 'completed'); assert.equal(result.result.user_accepted, false);
  assert.deepEqual(writes.map(x => x.action), ['update', 'film_run', 'film_select', 'film_export']);
  assert.deepEqual(reads.filter(x => x === 'job'), ['job', 'job']);
  assert.equal(new Set(writes.map(x => x.request_id)).size, 4);
});

test('manual selection, missing or different authorization and failed attempt require input', async () => {
  for (const [view, opts] of [[film('select'), { selection: 'manual' }], [{ authorized: false }, {}], [{ ...film('run'), authorization_id: 'old' }, {}], [film('retry'), {}], [film('retry_export'), {}]]) {
    let writes = 0;
    const result = await createFilmClient(async name => { if (name === 'studio_do') writes++; return view; }).run({ ...options, ...opts });
    assert.equal(result.status, 'needs_input'); assert.equal(writes, 0);
  }
});

test('never confirms empty prompts or pending feedback and requires explicit confirmation', async () => {
  for (const [input, confirmPrompts] of [[{ prompt_readiness: 'empty' }, true], [{ prompt_readiness: 'stale', feedback_needs_review: true }, true], [{ prompt_readiness: 'stale' }, false]]) {
    let writes = 0;
    const client = createFilmClient(async (name, args) => { if (name === 'studio_do') writes++; return args.kind === 'film' ? film('inspect_inputs') : input; });
    assert.equal((await client.run({ ...options, confirmPrompts })).status, 'needs_input'); assert.equal(writes, 0);
  }
});

test('same run ID and same payload yield stable request IDs after uncertain transport', async () => {
  const ids = [];
  const client = createFilmClient(async (name, args) => { if (name === 'studio_read') return film('run'); ids.push(args.request_id); throw Error('connection lost'); });
  assert.equal((await client.run(options)).status, 'failed'); assert.equal((await client.run(options)).status, 'failed');
  assert.equal(ids[0], ids[1]);
});

test('stalled state does not repeat a mutation; abort does not cancel server job', async () => {
  let writes = 0;
  const stalled = createFilmClient(async (name) => { if (name === 'studio_do') { writes++; return {}; } return film('run'); });
  assert.equal((await stalled.run(options)).status, 'needs_input'); assert.equal(writes, 1);
  const aborter = new AbortController();
  const client = createFilmClient(async (name, args) => args.kind === 'film' ? film('wait') : new Promise(() => {}));
  setTimeout(() => aborter.abort(), 10);
  const result = await client.run({ ...options, signal: aborter.signal });
  assert.equal(result.status, 'interrupted'); assert.equal(result.jobId, 'j');
});

test('authorization and stop are separate explicit actions', async () => {
  const writes = []; const client = createFilmClient(async (name, args) => { writes.push({ name, ...args }); return {}; });
  await client.authorize({ projectId: 'p', revision: 4, targetSeconds: 30, userInstruction: 'whole film', requestId: 'auth' });
  await client.stop({ projectId: 'p', authorizationId: 'a', requestId: 'stop' });
  assert.deepEqual(writes.map(x => x.action), ['film_authorize', 'film_stop']);
  assert.deepEqual(writes[0].payload, { revision: 4, target_seconds: 30, user_instruction: 'whole film' });
  assert.deepEqual(writes[1].payload, { authorization_id: 'a' });
});

test('export must belong to this authorization and be current', async () => {
  for (const [view, result] of [
    [{ ...film('result'), exports: [{ job_id: 'other', url: '/movie.mp4' }] }, { stale: false }],
    [film('result'), { stale: true }],
    [{ ...film('result'), exports: [{ job_id: 'j', url: '/movie.mp4', stale: true }] }, { stale: false }],
  ]) {
    const client = createFilmClient(async (name, args) => args.kind === 'film' ? view : { project_id: 'p', download_url: '/movie.mp4', technical_success: true, ...result });
    assert.equal((await client.run(options)).status, 'needs_input');
  }
});

test('job wait continues after a short server window expires', async () => {
  let windows = 0, done = false;
  const client = createFilmClient(async (name, args) => {
    if (args.kind === 'film') return done ? film('select', 2) : film('wait');
    if (args.kind === 'job') { assert.ok(args.timeout <= 3); if (++windows === 1) return { status: 'running', timed_out: true }; done = true; return { status: 'completed' }; }
  });
  const result = await client.run({ ...options, selection: 'manual', timeout: undefined });
  assert.equal(result.status, 'needs_input'); assert.equal(windows, 2);
});

test('review pauses for the current MP4, rejects safely and accepts only the exact current take', async () => {
  let scene = 0; const writes = [], reads = [], progress = [];
  const client = createFilmClient(async (name, args) => {
    if (name === 'studio_do') { writes.push(args); scene++; return {}; }
    reads.push(args);
    if (args.kind === 'film') return { ...film('select', scene + 1), next_scene_index: scene,
      next_action: { action: 'film_select', project_id: 'p', payload: { revision: scene + 1, authorization_id: 'a', scene_index: scene } },
      eligible_takes: [{ take_id: 'old', job_id: 'oldjob', current: false }, { take_id: `t${scene}`, job_id: `j${scene}`, current: true }] };
    if (args.kind === 'job') return { status: 'completed', message: 'FaceRefine: лицо не найдено' };
    if (args.kind === 'result') return { project_id: 'p', take_id: args.take_id, output_path: `C:/takes/${args.take_id}.mp4`, technical_success: true, stale: false };
  });
  const opts = { ...options, selection: 'review', onProgress: item => progress.push(item) };
  const first = await client.run(opts);
  assert.equal(first.status, 'needs_input'); assert.equal(first.review.takeId, 't0'); assert.equal(first.review.outputPath, 'C:/takes/t0.mp4');
  assert.equal(first.warnings[0].message, 'FaceRefine: лицо не найдено'); assert.equal(progress.find(x => x.status === 'completed').sceneIndex, 0);
  assert.equal(reads.find(x => x.kind === 'result').take_id, 't0'); assert.equal(writes.length, 0);
  const rejected = await client.run({ ...opts, reviewDecision: { sceneIndex: 0, takeId: 't0', decision: 'reject', reason: 'нет кнопки' } });
  assert.equal(rejected.reviewDecision.reason, 'нет кнопки'); assert.match(rejected.message, /согласуйте пересъёмку/); assert.equal(writes.length, 0);
  const mismatch = await client.run({ ...opts, reviewDecision: { sceneIndex: 0, takeId: 'old', decision: 'accept' } });
  assert.equal(mismatch.review.takeId, 't0'); assert.equal(writes.length, 0);
  const next = await client.run({ ...opts, reviewDecision: { sceneIndex: 0, takeId: 't0', decision: 'accept' } });
  assert.equal(writes.length, 1); assert.equal(writes[0].payload.take_id, 't0'); assert.equal(next.review.takeId, 't1');
});

test('resumed select reports final job message even without prior wait', async () => {
  const progress = [];
  const client = createFilmClient(async (name, args) => {
    if (args.kind === 'film') return { ...film('select'), job_id: 'j' };
    if (args.kind === 'job') return { status: 'completed', message: 'FaceRefine skipped' };
  });
  const result = await client.run({ ...options, selection: 'manual', onProgress: item => progress.push(item) });
  assert.equal(result.warnings[0].message, 'FaceRefine skipped'); assert.ok(progress.some(item => item.message === 'FaceRefine skipped'));
});

test('completed result carries render warnings but not ordinary completion messages', async () => {
  let state = 0;
  const views = [
    { ...film('select', 1), job_id: 'render' },
    film('export', 2),
    { ...film('result', 3), export_job_id: 'export', exports: [{ id: 'export', url: '/movie.mp4' }] },
  ];
  const client = createFilmClient(async (name, args) => {
    if (name === 'studio_do') { state++; return {}; }
    if (args.kind === 'film') return views[state];
    if (args.kind === 'job') return { status: 'completed', message: args.job_id === 'render' ? 'FaceRefine пропущен: лицо не найдено' : 'Готово' };
    if (args.kind === 'result') return { project_id: 'p', download_url: '/movie.mp4', technical_success: true };
  });
  const result = await client.run(options);
  assert.equal(result.status, 'completed');
  assert.deepEqual(result.warnings, [{ jobId: 'render', message: 'FaceRefine пропущен: лицо не найдено' }]);
});

test('abort in progress callback prevents the next mutation', async () => {
  const controller = new AbortController(); let writes = 0;
  const client = createFilmClient(async name => { if (name === 'studio_do') writes++; return film('run'); });
  const result = await client.run({ ...options, signal: controller.signal, onProgress: () => controller.abort() });
  assert.equal(result.status, 'interrupted'); assert.equal(writes, 0);
});


test('review callback retakes exact current take, then reviews new take before selection', async () => {
  let revision = 1, current = 't0', selected = false; const writes = [], seen = [];
  const client = createFilmClient(async (name, args) => {
    if (name === 'studio_do') {
      writes.push(args);
      if (args.action === 'film_retake') { assert.equal(args.payload.take_id, 't0'); current = 't1'; revision++; }
      if (args.action === 'film_select') { assert.equal(args.payload.take_id, 't1'); selected = true; revision++; }
      return {};
    }
    if (args.kind === 'film') return selected ? film('retry', revision) : { ...film('select', revision), retake_count: revision - 1,
      eligible_takes: [{ take_id: current, job_id: `job-${current}`, current: true }] };
    if (args.kind === 'job') return { status: 'completed', message: `warning ${args.job_id}` };
    if (args.kind === 'result') return { project_id: 'p', take_id: args.take_id, output_path: `${args.take_id}.mp4`, technical_success: true };
  });
  const result = await client.run({ ...options, selection: 'review', previousWarnings: [{ jobId: 'earlier', message: 'warning earlier' }],
    reviewTake: review => { seen.push(review.takeId); return { sceneIndex: 0, takeId: review.takeId, decision: review.takeId === 't0' ? 'retake' : 'accept', reason: 'нет кнопки', prompt: 'Показать кнопку' }; } });
  assert.equal(result.status, 'needs_input'); assert.deepEqual(seen, ['t0', 't1']);
  assert.deepEqual(writes.map(x => x.action), ['film_retake', 'film_select']);
  assert.deepEqual(writes[0].payload, { authorization_id: 'a', revision: 1, scene_index: 0, take_id: 't0', reason: 'нет кнопки', prompt: 'Показать кнопку', max_retakes: 1 });
  assert.equal(result.warnings.length, 3); assert.equal(result.warnings[0].jobId, 'earlier');
});

test('review retake requires exact identity, explicit valid decision and remaining persisted budget', async () => {
  let writes = 0;
  const view = { ...film('select'), retake_count: 1, eligible_takes: [{ take_id: 't', job_id: 'j', current: true }] };
  const client = createFilmClient(async (name, args) => {
    if (name === 'studio_do') { writes++; return {}; }
    if (args.kind === 'film') return view;
    if (args.kind === 'job') return { status: 'completed' };
    return { project_id: 'p', take_id: 't', output_path: 't.mp4', technical_success: true };
  });
  for (const reviewTake of [() => undefined, () => ({ sceneIndex: 0, takeId: 'old', decision: 'retake', reason: 'x', prompt: 'y' }),
    () => ({ sceneIndex: 0, takeId: 't', decision: 'retake', reason: '', prompt: 'y' }),
    () => ({ sceneIndex: 0, takeId: 't', decision: 'retake', reason: 'x', prompt: 'y' })]) {
    assert.equal((await client.run({ ...options, selection: 'review', reviewTake })).status, 'needs_input');
  }
  assert.equal(writes, 0);
});

test('uncertain retake uses stable request ID on a resumed call', async () => {
  const ids = []; const view = { ...film('select'), retake_count: 0, eligible_takes: [{ take_id: 't', job_id: 'j', current: true }] };
  const client = createFilmClient(async (name, args) => {
    if (name === 'studio_do') { ids.push(args.request_id); throw Error('connection lost'); }
    if (args.kind === 'film') return view;
    if (args.kind === 'job') return { status: 'completed' };
    return { project_id: 'p', take_id: 't', output_path: 't.mp4', technical_success: true };
  });
  const opts = { ...options, selection: 'review', reviewDecision: { sceneIndex: 0, takeId: 't', decision: 'retake', reason: 'x', prompt: 'y' } };
  assert.equal((await client.run(opts)).status, 'failed'); assert.equal((await client.run(opts)).status, 'failed'); assert.equal(ids[0], ids[1]);
});


test('review timeout and abort cancel callback signal and never apply late decisions', async () => {
  for (const mode of ['timeout', 'abort']) {
    let writes = 0, release, callbackSignal;
    const controller = new AbortController();
    const client = createFilmClient(async (name, args) => {
      if (name === 'studio_do') { writes++; return {}; }
      if (args.kind === 'film') return { ...film('select'), eligible_takes: [{ take_id: 't', job_id: 'j', current: true }] };
      if (args.kind === 'job') return { status: 'completed' };
      return { project_id: 'p', take_id: 't', output_path: 't.mp4', technical_success: true };
    });
    const promise = client.run({ ...options, selection: 'review', timeout: mode === 'timeout' ? 0.03 : 2, signal: controller.signal,
      reviewTake: (review, { signal }) => { callbackSignal = signal; if (mode === 'abort') setTimeout(() => controller.abort(), 5); return new Promise(resolve => { release = resolve; }); } });
    const result = await promise;
    assert.equal(result.status, 'interrupted'); assert.equal(callbackSignal.aborted, true);
    release({ sceneIndex: 0, takeId: 't', decision: 'accept' });
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(writes, 0);
  }
});

test('successful review removes external abort listener and timer', async () => {
  const controller = new AbortController(); let added = 0, removed = 0;
  const add = controller.signal.addEventListener.bind(controller.signal), remove = controller.signal.removeEventListener.bind(controller.signal);
  controller.signal.addEventListener = (...args) => { if (args[0] === 'abort') added++; return add(...args); };
  controller.signal.removeEventListener = (...args) => { if (args[0] === 'abort') removed++; return remove(...args); };
  const client = createFilmClient(async (name, args) => {
    if (args.kind === 'film') return { ...film('select'), eligible_takes: [{ take_id: 't', job_id: 'j', current: true }] };
    if (args.kind === 'job') return { status: 'completed' };
    return { project_id: 'p', take_id: 't', output_path: 't.mp4', technical_success: true };
  });
  const result = await client.run({ ...options, selection: 'review', signal: controller.signal, reviewTake: () => undefined });
  assert.equal(result.status, 'needs_input'); assert.equal(added, removed);
});


test('seed-only retake omits prompt and cannot launch again after persisted reservation', async () => {
  let count = 0, writes = 0; const ids = [];
  const client = createFilmClient(async (name, args) => {
    if (name === 'studio_do') { writes++; ids.push(args.request_id); assert.equal(Object.hasOwn(args.payload, 'prompt'), false); count = 1; throw Error('connection lost after reservation'); }
    if (args.kind === 'film') return { ...film('select'), retake_count: count, eligible_takes: [{ take_id: 't', job_id: 'j', current: true }] };
    if (args.kind === 'job') return { status: 'completed' };
    return { project_id: 'p', take_id: 't', output_path: 't.mp4', technical_success: true };
  });
  const opts = { ...options, selection: 'review', reviewDecision: { sceneIndex: 0, takeId: 't', decision: 'retake', reason: 'missing object' } };
  assert.equal((await client.run(opts)).status, 'failed');
  assert.equal((await client.run(opts)).status, 'needs_input');
  assert.equal(writes, 1);
});

test('explicit retry is restricted to the exact failed unsubmitted scene and one server command', async () => {
 const base={...film('retry',7),job_id:'bad',job_status:'failed',attempt:{job_id:'bad'},next_action:{action:'film_run',project_id:'p',payload:{revision:7,authorization_id:'a',scene_index:0,retry:true}}};
 const job={id:'bad',project_id:'p',scene_index:0,kind:'render',status:'failed',submitted:false,has_engine_prompt:true};
 async function scenario(view=base, jobView=job, opts={retryJobId:'bad'}, failWrite=false) {
  const writes=[]; let readCount=0;
  const client=createFilmClient(async (name,args)=>{
   if(name==='studio_do'){writes.push(args);if(failWrite) throw Error('lost');return {job_id:'new'};}
   if(args.kind==='job') return jobView;
   if(args.kind==='film') {readCount++;return view;}
  });
  const result=await client.run({...options,...opts}); return {result,writes,client};
 }
 const success=await scenario(); assert.equal(success.writes.length,1); assert.equal(success.writes[0].payload.retry,true); assert.equal(success.result.status,'needs_input');
 const repeat=await scenario(base,job,{retryJobId:'bad'},true); const repeat2=await scenario(base,job,{retryJobId:'bad'},true);
 assert.equal(repeat.writes[0].request_id,repeat2.writes[0].request_id);
 const invalid=[
  [base,job,{}], [{...base,next:'reconnect'},job,{retryJobId:'bad'}], [{...base,job_status:'cancelled'},job,{retryJobId:'bad'}],
  [{...base,job_id:'other'},job,{retryJobId:'bad'}], [{...base,attempt:{job_id:'other'}},job,{retryJobId:'bad'}],
  [{...base,next_action:{...base.next_action,project_id:'other'}},job,{retryJobId:'bad'}],
  [{...base,next_action:{...base.next_action,payload:{...base.next_action.payload,revision:8}}},job,{retryJobId:'bad'}],
  [{...base,next_action:{...base.next_action,payload:{...base.next_action.payload,scene_index:1}}},job,{retryJobId:'bad'}],
  [{...base,next_action:{...base.next_action,payload:{...base.next_action.payload,authorization_id:'other'}}},job,{retryJobId:'bad'}],
  [{...base,next_action:{...base.next_action,payload:{...base.next_action.payload,retry:false}}},job,{retryJobId:'bad'}],
  [base,{...job,status:'cancelled'},{retryJobId:'bad'}], [base,{...job,submitted:true},{retryJobId:'bad'}],
  [base,{...job,submit_started_at:'time'},{retryJobId:'bad'}], [base,{...job,submitted:undefined},{retryJobId:'bad'}], [base,{...job,engine_prompt_completed:true},{retryJobId:'bad'}], [base,{...job,sample_recovery_available:true},{retryJobId:'bad'}],
  [base,{...job,project_id:'other'},{retryJobId:'bad'}], [base,{...job,scene_index:1},{retryJobId:'bad'}],
 ];
 for(const [view,j,opts] of invalid) { const result=await scenario(view,j,opts); assert.equal(result.writes.length,0,JSON.stringify([view,j,opts])); }
});
