import { createStudio, createCliTransport } from './index.mjs';

// Set these inputs to a real local source, an already agreed prompt and settings.
declare const process: { env: Record<string, string | undefined> };
const video = process.env.STUDIO_VIDEO;
const prompt = process.env.STUDIO_PROMPT;
const requestId = process.env.STUDIO_REQUEST_ID;
if (!video || !prompt || !requestId) throw new Error('Set STUDIO_VIDEO, STUDIO_PROMPT and a unique STUDIO_REQUEST_ID.');

const studio = createStudio(createCliTransport({root:process.env.STUDIO_ROOT,python:process.env.STUDIO_PYTHON}));
const plan = studio.plan();
const source = plan.openVideo(video);
const result = plan.extend(source, {
  side:'outro', seconds:5, prompt, steps:8, resolution_mp:1,
  description:'Continue the agreed action.', use_source_reference:true
});
// One submission starts the workflow; later reads do not submit another render.
const started = await studio.submit(plan.output(result), {requestId});
console.log('Started', started.workflow_id, started.status);
let state = started, lastStage = '';
while (state.status === 'queued' || state.status === 'running') {
  const before = Date.now();
  state = await studio.wait(started.workflow_id, {timeout:20, onProgress:p=>{
    const stage = `${p.status}:${p.stage}:${p.job_stage ?? ''}:${p.step ?? ''}:${p.steps ?? ''}`;
    if (stage !== lastStage) {
      console.log(p.status, p.stage, p.job_stage ?? '', p.step === undefined ? '' : `${p.step}${p.steps === undefined ? '' : `/${p.steps}`}`);
      lastStage = stage;
    }
  }});
  // A fast timeout/unchanged response must not turn into a busy polling loop.
  if ((state.status === 'queued' || state.status === 'running') && Date.now()-before < 1000)
    await new Promise(resolve=>setTimeout(resolve,1000));
}
console.log(state.status, state.output_path ?? state.message ?? '');
