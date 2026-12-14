// Run with Node.js 24. Without arguments this only prints the offline guide.
// Pass one UTF-8 JSON file containing ImageRenderOptions for an authorized task.
// Default: prepare a draft. Explicit prepare_only:false submits a real render.
import {createCliTransport, createStudio, type ImageRenderOptions} from './index.mjs';
declare const process: { argv: string[]; getBuiltinModule(name:string): {readFileSync(path:string,encoding:string):string} };
const studio = createStudio(createCliTransport());
const file = process.argv[2];
if (!file) {
  console.log(JSON.stringify(await studio.start(), null, 2));
} else {
  const request: ImageRenderOptions = JSON.parse(process.getBuiltinModule('fs').readFileSync(file, 'utf8').replace(/^\uFEFF/, ''));
  if (!request.requestId || !request.path || !request.prompt) throw Error('Provide requestId, path and prompt');
  await studio.open();
  const result = await studio.renderFromImage({prepare_only:true, ...request});
  console.log(JSON.stringify(result, null, 2));
  if (result.render_started) console.log(JSON.stringify(await studio.waitForJob(result.job_id), null, 2));
}
