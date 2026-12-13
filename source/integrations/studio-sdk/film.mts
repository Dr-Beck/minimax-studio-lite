import {createStudio, createCliTransport} from './index.mjs';
import type {FilmPrepareOptions} from './index.mjs';
const fsModule:string = 'node:fs/promises', cryptoModule:string = 'node:crypto', pathModule:string = 'node:path', urlModule:string = 'node:url', reviewModule:string = './review-agent.mjs';
const {readFile, writeFile, rename, unlink} = await import(fsModule) as {
  readFile(path:string,encoding:'utf8'):Promise<string>; writeFile(path:string,data:string,options:unknown):Promise<void>;
  rename(oldPath:string,newPath:string):Promise<void>; unlink(path:string):Promise<void>};
const {createHash, randomUUID} = await import(cryptoModule) as {createHash(name:string):{update(data:string):{digest(format:'hex'):string}};randomUUID():string};
const {dirname,join} = await import(pathModule) as {dirname(path:string):string;join(...parts:string[]):string};
const {pathToFileURL} = await import(urlModule) as {pathToFileURL(path:string):{href:string}};
const {createReviewAgent} = await import(reviewModule) as {createReviewAgent(options:unknown):(review:import('./index.mjs').FilmReview, context?:{signal?:AbortSignal})=>Promise<import('./index.mjs').FilmReviewDecision|undefined>};

// Keep this example usable without installing @types/node in the Studio SDK.
declare const process: {env:Record<string,string|undefined>; argv:string[]; exitCode?:number};
type FilmRequest = {
  prepare:FilmPrepareOptions;
  authorization?:{requestId:string; targetSeconds:number; userInstruction:string};
  run?:{requestId:string; selection:'manual'|'current'|'review'; confirmPrompts:boolean; timeout?:number;
    maxRetakes?:number; reviewDecision?:import('./index.mjs').FilmReviewDecision};
};

const record = (value:unknown):Record<string,unknown> => value && typeof value === 'object' && !Array.isArray(value) ? value as Record<string,unknown> : {};
type Warning = {jobId:string;message:string};
// Journal contains only warning text and a one-way scope key, never the request or authorization.
export function safeWarnings(value:unknown):Warning[] {
  if (!Array.isArray(value)) return [];
  return value.map(record).filter(x=>typeof x.jobId === 'string' && typeof x.message === 'string').map(x=>({
    jobId:String(x.jobId).replace(/[^a-zA-Z0-9_.-]/g,'_'),
    message:String(x.message).replace(/(authorization|api[_-]?key|token|password|secret)(\s*[:=]\s*)(?:Bearer\s+)?[^\s,;]+/gi,'$1$2[скрыто]')
      .replace(/Bearer\s+[^\s,;]+/gi,'Bearer [скрыто]')
  }));
}
export function mergeWarnings(...groups:unknown[]):Warning[] {
  const all=groups.flatMap(safeWarnings); return all.filter((x,i)=>all.findIndex(y=>y.jobId===x.jobId && y.message===x.message)===i);
}
export function journalPath(input:string, projectId:string, authorizationId:string):string|undefined {
  if (input.trimStart().startsWith('{')) return undefined;
  const key=createHash('sha256').update(JSON.stringify([projectId,authorizationId])).digest('hex');
  return join(dirname(input),`.studio-film-warnings-${key}.json`);
}
export async function readJournal(path:string|undefined):Promise<Warning[]> {
  if (!path) return [];
  try { const data=JSON.parse(await readFile(path,'utf8')); if (data.version !== 1 || !Array.isArray(data.warnings)) throw Error('неверный формат'); return safeWarnings(data.warnings); }
  catch(error) { if ((error as {code?:string}).code === 'ENOENT') return []; throw error; }
}
export async function writeJournal(path:string|undefined,warnings:Warning[]):Promise<void> {
  if (!path) return;
  const temp=path+'.'+randomUUID()+'.tmp';
  try { await writeFile(temp,JSON.stringify({version:1,warnings:mergeWarnings(warnings)},null,2),{encoding:'utf8',flag:'wx'}); await rename(temp,path); }
  finally { await unlink(temp).catch(()=>{}); }
}
// Only stable, non-secret identifiers are persisted; a pending receipt permits safe replay.
type Recovery = {version:1; ids:string[]; pending?:{oldId:string; revision:number; requestId:string}};
export function recoveryPath(input:string, projectId:string, originalId:string):string|undefined {
  if (input.trimStart().startsWith('{')) return undefined;
  const key=createHash('sha256').update(JSON.stringify([projectId,originalId])).digest('hex');
  return join(dirname(input),`.studio-film-recovery-${key}.json`);
}
const canonical = (x:unknown):unknown => Array.isArray(x) ? x.map(canonical) : x && typeof x === 'object' ? Object.fromEntries(Object.entries(record(x)).sort(([a],[b])=>a.localeCompare(b)).map(([k,v])=>[k,canonical(v)])) : x;
function planSignature(project:Record<string,unknown>):string {
  const sceneKeys=['id','title','description','duration','control_card'];
  return JSON.stringify(canonical({idea:project.idea ?? null,plan:project.plan ?? null,story_bible:project.story_bible ?? null,
    scenes:(Array.isArray(project.scenes) ? project.scenes : []).map(raw=>{const scene=record(raw); return Object.fromEntries(sceneKeys.map(k=>[k,scene[k] ?? null]));})}));
}
export async function resolveFilmAuthorization(options:{projectId:string; initial:Record<string,unknown>; prepared:Record<string,unknown>; project:Record<string,unknown>; film:Record<string,unknown>; instruction:string; targetSeconds:number; recovery:Recovery; save:(value:Recovery)=>Promise<void>; authorize:(revision:number,requestId:string)=>Promise<Record<string,unknown>>}):Promise<string> {
  const {projectId,initial,prepared,project,film,instruction,targetSeconds,recovery,save,authorize}=options;
  const original=initial.authorization_id, current=film.authorization_id;
  if (typeof original !== 'string' || typeof current !== 'string' || film.authorized !== true || (project.id ?? project.project_id)!==projectId) throw Error('Не удалось подтвердить разрешение и проект фильма.');
  const prior=record(project.agent_film);
  const completed = prior.state === 'completed' && film.state === 'completed' && film.next === 'result' && !film.problem;
  if (current !== original || film.next === 'blocked' || completed) {
    if (prior.id !== current || project.plan_approved !== true || (!['active','exporting'].includes(String(prior.state)) && !completed) || prior.user_instruction !== instruction.trim() || prior.target_seconds !== targetSeconds || !Array.isArray(prepared.scenes) || !Array.isArray(project.scenes) || planSignature(prepared)!==planSignature(project))
      throw Error('Проект, утверждённый план или исходное разрешение изменились; повторная авторизация остановлена.');
  }
  if (current !== original && !recovery.ids.includes(current)) {
    if (completed) throw Error('Готовый результат не принадлежит подтверждённой цепочке разрешений.');
    const pending=recovery.pending;
    if (!pending || !recovery.ids.includes(pending.oldId)) throw Error('Обнаружено чужое или неподтверждённое разрешение фильма.');
    const receipt=await authorize(pending.revision,pending.requestId);
    if (receipt.authorization_id !== current) throw Error('Не удалось подтвердить предыдущую повторную авторизацию.');
    recovery.ids.push(current); delete recovery.pending; await save(recovery);
  }
  if (film.next !== 'blocked') return current;
  if (film.problem !== 'Studio была закрыта. Продолжение автоматически не возобновляется.' || !Number.isInteger(film.revision) || film.revision !== project.revision) throw Error(String(film.problem || 'Состояние фильма требует проверки.'));
  const revision=film.revision as number;
  const requestId='film_resume_'+createHash('sha256').update(JSON.stringify([projectId,current,revision])).digest('hex').slice(0,40);
  recovery.pending={oldId:current,revision,requestId}; await save(recovery);
  const receipt=await authorize(revision,requestId);
  if (typeof receipt.authorization_id !== 'string' || receipt.authorization_id === current) throw Error('Не удалось подтвердить новое разрешение фильма.');
  recovery.ids.push(receipt.authorization_id); delete recovery.pending; await save(recovery);
  return receipt.authorization_id;
}
async function readRecovery(path:string|undefined,original:string):Promise<Recovery> {
  if (!path) return {version:1,ids:[original]};
  try { const data=JSON.parse(await readFile(path,'utf8')); if (data.version!==1 || !Array.isArray(data.ids) || !data.ids.includes(original) || data.ids.some((x:unknown)=>typeof x!=='string')) throw Error('неверный формат'); return data as Recovery; }
  catch(error) { if ((error as {code?:string}).code==='ENOENT') return {version:1,ids:[original]}; throw error; }
}
async function writeRecovery(path:string|undefined,value:Recovery):Promise<void> {
  if (!path) throw Error('Для восстановления после перезапуска укажите STUDIO_FILM_JSON как путь к файлу.');
  const temp=path+'.'+randomUUID()+'.tmp';
  try { await writeFile(temp,JSON.stringify(value),{encoding:'utf8',flag:'wx'}); await rename(temp,path); }
  finally { await unlink(temp).catch(()=>{}); }
}
export function progressView(p:Record<string,unknown>) {
  const detail = record(p.current_part_progress);
  const progress = Object.keys(detail).length ? detail : record(p.progress);
  const stage=p.stage ?? p.phase ?? progress.stage;
  const message=p.current_part_message ?? p.message;
  return {stage:'progress',state:p.state,next:p.next,status:p.status,jobId:p.job_id ?? p.id,
    sceneIndex:p.scene_index ?? p.sceneIndex ?? p.next_scene_index,selectedCount:p.selected_count,sceneCount:p.scene_count,
    jobStage:humanStage(stage),step:p.step ?? progress.step,steps:p.steps ?? progress.steps,
    startedAt:p.submit_started_at ?? p.created_at,updatedAt:p.updated_at,message:humanStage(message),
    warnings:p.warnings,saveWarning:p.save_warning};
}

function humanStage(value:unknown):unknown {
  if (value === 'StudioDecodeContinuation' || value === 'Обработка: StudioDecodeContinuation') return 'Подготовка видео';
  if (typeof value === 'string') {
    const node = /^(?:Обработка: )?studio-recovery-(\d+)$/.exec(value);
    if (node) return `Узел обработки ${node[1]}`;
  }
  return value;
}
export function faceRefineExplanation(scene:Record<string,unknown>, requestedScene:Record<string,unknown>, prepare:Record<string,unknown>) {
  const sceneSpecified=Object.hasOwn(requestedScene,'face_refine');
  const projectSpecified=Object.hasOwn(prepare,'face_refine');
  const effective=typeof scene.face_refine==='boolean' ? scene.face_refine : null;
  const requestNote=sceneSpecified ? 'face_refine указан в запросе сцены; фактическое значение сверяйте с настройкой Studio.' :
    projectSpecified ? 'face_refine указан в запросе создания проекта; фактическое значение сверяйте с настройкой Studio.' :
    'face_refine в запросе не указан; показана настройка сцены, возвращённая Studio. Её первоначальный источник не сообщён.';
  const passNote=effective===true ? 'Включён дополнительный проход улучшения лица после генерации. Результат прохода проверяйте по сообщению задания.' :
    effective===false ? 'Дополнительный проход улучшения лица для сцены выключен.' : 'Studio не вернула известное булево значение настройки; необходимость дополнительного прохода неизвестна.';
  return {effective,sceneRequestSpecified:sceneSpecified,sceneRequest:sceneSpecified ? requestedScene.face_refine : null,
    projectRequestSpecified:projectSpecified,projectRequest:projectSpecified ? prepare.face_refine : null,requestNote,passNote};
}
async function main() {
  const input = process.env.STUDIO_FILM_JSON;
  const root = process.env.STUDIO_ROOT;
  if (!input || !root) throw new Error('Set STUDIO_FILM_JSON and STUDIO_ROOT.');
  // JSON object inline, or a path to a UTF-8 JSON file in the agent environment.
  const text = input.trimStart().startsWith('{') ? input : await readFile(input, 'utf8');
  const request = JSON.parse(text.replace(/^\uFEFF/, '')) as FilmRequest;
  if (!request.prepare || !Array.isArray(request.prepare.scenes)) throw new Error('Provide prepare with the agreed plan and scenes.');
  if (request.run && !request.authorization) throw new Error('run requires explicit film authorization.');
  if (request.authorization && request.prepare.approvePlan !== true) throw new Error('Film authorization requires explicit screenplay approval.');
  if (request.run && (!['manual','current','review'].includes(request.run.selection) || typeof request.run.confirmPrompts !== 'boolean'))
    throw new Error('Choose selection and confirmPrompts explicitly.');
  const transport = createCliTransport({root,python:process.env.STUDIO_PYTHON});
  const studio = createStudio(transport);
  const prepared = await studio.film.prepare(request.prepare);
  console.log(JSON.stringify({stage:'prepared',projectId:prepared.projectId,revision:prepared.revision,referenceLabels:prepared.inputs?.map(input=>({sceneIndex:input.scene_index,labels:input.labels}))}));
  const projectResponse = await transport('studio_read', {kind:'project',project_id:prepared.projectId});
  const project = record(projectResponse.structuredContent ?? projectResponse);
  if (projectResponse.isError || project.error) throw new Error(String(project.error ?? 'project unavailable'));
  const scenes = Array.isArray(project.scenes) ? project.scenes : [];
  const planned = Array.isArray(project.planned_scene_configs) ? project.planned_scene_configs : [];
  const accepted = new Set(scenes.map(scene=>record(scene).accepted_take_id).filter(id=>typeof id === 'string'));
  for (const rawJob of Array.isArray(project.jobs) ? project.jobs : []) {
    const job = record(rawJob);
    const takeId = job.result_take_id ?? job.take_id;
    if (typeof takeId === 'string' && accepted.has(takeId) && (job.warnings || job.save_warning || job.message))
      console.log(JSON.stringify({stage:'selected_take_notice',takeId,jobId:job.id,message:job.message,warnings:job.warnings,saveWarning:job.save_warning}));
  }
  for (let index = 0; index < request.prepare.scenes.length; index++) {
    const scene = record(scenes[index]);
    try {
      const response = await transport('studio_read', {kind:'inputs',project_id:prepared.projectId,scene_index:index});
      const inputs = record(response.structuredContent ?? response);
      if (response.isError || inputs.error) throw new Error(String(inputs.error ?? 'inputs unavailable'));
      const config = record(planned[index]);
      const timing = record(inputs.timing);
      const duration = scene.duration;
      const fps = timing.fps;
      const plannedTimelineSeconds = typeof duration === 'number' && typeof fps === 'number' && fps > 0 ? Math.round(duration * fps) / fps : undefined;
      console.log(JSON.stringify({stage:'scene_inputs',sceneIndex:index,continuity:scene.continuity,configuredContextFrames:scene.context_frames,
        generationMode:inputs.generation_mode,h3Mode:inputs.h3_mode,requestedSeconds:timing.requested_seconds,
        nativeTakeSeconds:timing.delivered_seconds,plannedTimelineSeconds,
        durationNote:'Native take duration is before the normal timeline fit.',timing:inputs.timing,aspectRatio:project.aspect_ratio,
        resolutionMp:project.resolution_mp,plannedWidth:config.width,plannedHeight:config.height,plannedSteps:config.steps,faceRefine:scene.face_refine,faceRefineDetails:faceRefineExplanation(scene,record(request.prepare.scenes[index]),record(request.prepare)),profileError:config.profile_error,
        faceRefineEstimate:inputs.face_refine_estimate ?? null,labels:inputs.labels,promptReadiness:inputs.prompt_readiness}));
    } catch (error) { console.log(JSON.stringify({stage:'scene_inputs_unavailable',sceneIndex:index,message:String(error)})); }
  }
  if (!request.authorization) return;
  const authorization = await studio.film.authorize({...request.authorization,projectId:prepared.projectId,revision:prepared.revision});
  if (typeof authorization.authorization_id !== 'string') throw new Error('Studio did not return authorization_id.');
  if (!request.run) { console.log(JSON.stringify({stage:'authorized',authorization})); return; }
  const originalAuthorizationId=authorization.authorization_id;
  const filmResponse=await transport('studio_read',{kind:'film',project_id:prepared.projectId});
  const filmView=record(filmResponse.structuredContent ?? filmResponse);
  if (filmResponse.isError || filmView.error) throw new Error(String(filmView.error ?? 'film unavailable'));
  const recoveryFile=recoveryPath(input,prepared.projectId,originalAuthorizationId);
  const recovery=await readRecovery(recoveryFile,originalAuthorizationId);
  const authorizationId=await resolveFilmAuthorization({projectId:prepared.projectId,initial:authorization,prepared:prepared.project,project,film:filmView,
    instruction:request.authorization.userInstruction,targetSeconds:request.authorization.targetSeconds,recovery,save:value=>writeRecovery(recoveryFile,value),
    authorize:(revision,requestId)=>studio.film.authorize({...request.authorization!,projectId:prepared.projectId,revision,requestId})});
  const journal = journalPath(input,prepared.projectId,originalAuthorizationId);
  let previousWarnings:Warning[] = [];
  let journalReadable = true;
  try { previousWarnings = await readJournal(journal); }
  catch (error) { journalReadable = false; console.log(JSON.stringify({stage:'journal_warning',message:'Не удалось прочитать журнал предупреждений; он не будет перезаписан.',error:String(error)})); }
  if (!journal) console.log(JSON.stringify({stage:'journal_warning',message:'Для сохранения предупреждений между вызовами используйте JSON-файл вместо строки окружения.'}));
  console.log(JSON.stringify({stage:'selection_policy',selection:request.run.selection,
    message:request.run.selection === 'current' ? 'Current take selection is technical, not visual or audio review.' : request.run.selection === 'review' ? 'Inspect the defect and prompt ambiguities; if needed, clarify roles, counts and objects in the first retake while using a new seed. Otherwise keep the prompt.' : 'Select each take manually.'}));
  const reviewDirectory = process.env.STUDIO_REVIEW_DIR;
  const reviewTimeout = Number(process.env.STUDIO_REVIEW_TIMEOUT_SECONDS || 300);
  const reviewTake = reviewDirectory && request.run.selection === 'review'
    ? createReviewAgent({directory:reviewDirectory,projectId:prepared.projectId,scenes:request.prepare.scenes,timeoutSeconds:reviewTimeout,
      notify:(event:unknown)=>console.log(JSON.stringify(event)),
      getContext:async (review:import('./index.mjs').FilmReview)=>{
        const response=await transport('studio_read',{kind:'project',project_id:prepared.projectId});
        const current=record(response.structuredContent ?? response);
        if (response.isError || current.error || (current.id ?? current.project_id)!==prepared.projectId) throw new Error(String(current.error ?? 'Проект недоступен'));
        const scene=record((Array.isArray(current.scenes) ? current.scenes : [])[review.sceneIndex]);
        const take=(Array.isArray(scene.takes) ? scene.takes : []).map(record).find(t=>t.id===review.takeId);
        if (scene.index!==review.sceneIndex || !take) throw new Error('Текущий дубль не найден в проекте.');
        const spec=record(record(take.config).render_spec), timing=record(spec.timing);
        return {prompt:typeof take.prompt==='string' ? take.prompt : null,
          previousTakeId:spec.parent_take_id ?? null,contextFrames:timing.context_frames ?? null,
          faceRefine:take.face_refine ?? null,references:spec.references ?? null};
      }}) : undefined;
  let lastProgress = '';
  const jobWaitStarted = new Map<string,number>();
  const result = await studio.film.run({...request.run,projectId:prepared.projectId,authorizationId,previousWarnings,reviewTake,retryJobId:process.env.STUDIO_RETRY_JOB_ID,
    onProgress:progress=>{const view = progressView(progress); const jobId = view.jobId;
      if (typeof jobId === 'string' && !jobWaitStarted.has(jobId)) jobWaitStarted.set(jobId,Date.now());
      const {updatedAt: _updatedAt, ...stableView} = view;
      const line = JSON.stringify(stableView);
      if (line !== lastProgress) {console.log(JSON.stringify({...view,...(typeof jobId === 'string' ? {elapsedSeconds:Math.floor((Date.now() - jobWaitStarted.get(jobId)!) / 1000)} : {})})); lastProgress = line;}}});
  if (result.review) {
    let receipt:Record<string,unknown> = {status:'missing'};
    try {
      const response = await transport('studio_read', {kind:'project',project_id:prepared.projectId});
      const current = record(response.structuredContent ?? response);
      if (!response.isError && !current.error && (current.id ?? current.project_id) === prepared.projectId && Array.isArray(current.scenes)) {
        const scene = record(current.scenes[result.review.sceneIndex]);
        const takes = Array.isArray(scene.takes) ? scene.takes : [];
        const take = takes.map(record).find(t=>t.id === result.review!.takeId);
        if (scene.index === result.review.sceneIndex && take) {
          const spec = record(record(take.config).render_spec);
          const timing = record(spec.timing), profile = record(spec.generation_profile), inputs = record(spec.input_contract);
          const refs = Array.isArray(spec.references) ? spec.references.map(value=>{const ref=record(value); return {asset_id:ref.asset_id ?? 'missing',label:ref.label ?? 'missing',role:ref.role ?? 'missing'};}) : 'missing';
          receipt = {status:Object.keys(spec).length ? 'available' : 'missing',continuity:spec.continuation_method ?? 'missing',
            previous_take_id:spec.parent_take_id === undefined ? 'missing' : spec.parent_take_id,context_frames:timing.context_frames ?? 'missing',
            h3_mode:inputs.h3_mode ?? 'missing',references:refs,steps:profile.steps ?? 'missing',
            face_refine:record(take.face_refine).status ?? 'missing',
            face_refine_requested:record(take.config).face_refine ?? spec.face_refine ?? 'missing'};
        }
      }
    } catch { /* The review remains usable if this read fails. */ }
    console.log(JSON.stringify({stage:'review_receipt',projectId:prepared.projectId,sceneIndex:result.review.sceneIndex,takeId:result.review.takeId,...receipt}));
  }
  // Deliver the result first: a disk error must not hide a successful render or a real failure.
  console.log(JSON.stringify({stage:'result',...result}));
  if (journalReadable) try { await writeJournal(journal,mergeWarnings(previousWarnings,result.warnings)); }
  catch (error) { console.log(JSON.stringify({stage:'journal_warning',message:'Результат выведен, но журнал предупреждений не сохранён. Сохраните предупреждения из результата и проверьте доступ к папке.',error:String(error)})); }
  console.log(JSON.stringify({stage:'next_action',message:result.review ? 'Проверьте изображение и звук указанного дубля. Затем передайте решение для этого дубля при повторном вызове.' : result.status === 'completed' ? 'Фильм собран технически. Проверьте изображение и звук; принятие пользователем не подтверждено.' : 'Изучите результат и состояние Studio; при обрыве проверьте существующее задание перед повтором.'}));
}
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) main().catch(error=>{console.error(error);process.exitCode=1;});
