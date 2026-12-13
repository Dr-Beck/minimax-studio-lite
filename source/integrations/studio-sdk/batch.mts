import {createStudio, createCliTransport} from './index.mjs';

declare const process: {env: Record<string, string | undefined>};
// Supply agreed inputs for both clips and a unique request ID.
const {STUDIO_VIDEO, STUDIO_VIDEO_2, STUDIO_PROMPT, STUDIO_REQUEST_ID} = process.env;
if (!STUDIO_VIDEO || !STUDIO_VIDEO_2 || !STUDIO_PROMPT || !STUDIO_REQUEST_ID)
  throw new Error('Set STUDIO_VIDEO, STUDIO_VIDEO_2, STUDIO_PROMPT and STUDIO_REQUEST_ID.');
const prompt: string = STUDIO_PROMPT;
const studio = createStudio(createCliTransport({root:process.env.STUDIO_ROOT, python:process.env.STUDIO_PYTHON}));
const plans = [STUDIO_VIDEO, STUDIO_VIDEO_2].map(video => {
  const p = studio.plan();
  return p.output(p.extend(p.openVideo(video), {side:'outro', seconds:5, prompt,
    steps:8, resolution_mp:1, use_source_reference:true}));
});
const started = await studio.submit(studio.batch(plans), {requestId:STUDIO_REQUEST_ID});
console.log('Started', started.workflow_id, started.status);
let state = started;
while (state.status === 'queued' || state.status === 'running') {
  const before = Date.now();
  state = await studio.wait(started.workflow_id, {timeout:20, onProgress:p=>
    console.log(p.status, p.completed_count, '/', p.total, 'index', p.current_index, p.job_stage ?? '')});
  if ((state.status === 'queued' || state.status === 'running') && Date.now()-before < 1000)
    await new Promise(resolve=>setTimeout(resolve,1000));
}
console.log(state.status, state.output_paths ?? [], state.message ?? '');
// For needs_input, inspect state and explicitly resume the current item with a revised prompt.
