'use strict';
const $ = id => document.getElementById(id);
const state = { projects: [], project: null, selected: null, scene: 0, take: null, tab: 'idea', online: false, busy: false, epoch:0, status: {}, drafts: new Map(), conflicts: new Set() };
// Mask requests in progress; list requests started before a completed deletion
// must not resurrect its card after the mask is released.
const hiddenProjects = new Set();
const trashedListCutoffs = new Map();
const pendingProjectLists = new Set();
let projectListSequence = 0;
function pruneTrashedListCutoffs() {
  let oldest=Infinity;
  for(const sequence of pendingProjectLists)oldest=Math.min(oldest,sequence);
  for(const [id,cutoff] of trashedListCutoffs)if(cutoff<oldest)trashedListCutoffs.delete(id);
}
const activeStatuses = ['queued', 'running', 'cancelling'];
const labels = { idea:(globalThis.studioEnglish?"Concept":"Замысел"), planning:(globalThis.studioEnglish?"Writing script":"Пишем сценарий"), plan:(globalThis.studioEnglish?"Script":"Сценарий"), scenes:(globalThis.studioEnglish?"Scenes":"Сцены"), rendering:(globalThis.studioEnglish?"Rendering":"Рендер"), reviewing:(globalThis.studioEnglish?"Assembling transition":"Собираем стык"), review:(globalThis.studioEnglish?"In review":"На просмотре"), exporting:(globalThis.studioEnglish?"Film assembly":"Сборка фильма"), completed:(globalThis.studioEnglish?"Ready":"Готово"), interrupted:(globalThis.studioEnglish?"Recovery required":"Требует восстановления"), error:(globalThis.studioEnglish?"Error":"Ошибка"), pending:(globalThis.studioEnglish?"Waiting":"Ожидает"), accepted:(globalThis.studioEnglish?"Accepted":"Принята"), queued:(globalThis.studioEnglish?"Queued":"В очереди"), running:(globalThis.studioEnglish?"In progress":"В работе"), cancelling:(globalThis.studioEnglish?"Stopping":"Останавливается"), cancelled:(globalThis.studioEnglish?"Stopped":"Остановлено"), failed:(globalThis.studioEnglish?"Error":"Ошибка"), stale:(globalThis.studioEnglish?"Outdated":"Устарел") };
labels.draft=(globalThis.studioEnglish?"Not generated":"Не снято");
labels.motion_completed=(globalThis.studioEnglish?"Video ready":"Видео готово");
labels.prompting=(globalThis.studioEnglish?"Preparing prompt":"Готовим промпт");
const label = value => labels[value] || value || '—';
function hasMotionVideo(scene) {
  return [scene?.motion?.story_film,...(scene?.motion?.story_film_history||[])].some(f=>f?.status==='completed'&&f.output_url);
}
function isSingleTakeFilm(project, take) {
  return project?.scenes?.length===1 && take?.status==='completed' &&
    !!project.exports?.some(e=>e.source_take_id===take.id && e.url && e.available!==false);
}
function isPreviousFilmVersion(project, entry) {
  const ids=entry?.take_ids,scenes=project?.scenes||[];
  return entry?.stale===true && entry.available===true && Array.isArray(ids) && ids.length>0 &&
    ids.length<scenes.length && ids.every((id,i)=>id===scenes[i].accepted_take_id);
}
function projectStatus(p) {
  const active=p?.jobs?.find(j=>activeStatuses.includes(j.status));
  const paused=p&&window.studioPausedPreview?.(p.id);
  if(paused)return window.studioPausedPreviewLabel(paused);
  if(active)return ({plan:active.extension?(globalThis.studioEnglish?"Preparing continuation":"Готовим продолжение"):(globalThis.studioEnglish?"Writing script":"Составляем сценарий"),prompt:(globalThis.studioEnglish?"Preparing prompt":"Готовим промпт"),rewrite:(globalThis.studioEnglish?"Correcting prompt":"Исправляем промпт"),render:(globalThis.studioEnglish?"Creating video":"Создаём видео"),export:(globalThis.studioEnglish?"Assembling film":"Собираем фильм"),review:(globalThis.studioEnglish?"Checking transition":"Проверяем переход")})[active.kind]||(globalThis.studioEnglish?"Job in progress":"Задание выполняется");
  return !p?(globalThis.studioEnglish?"Idea":"Идея"):p.export_url?(globalThis.studioEnglish?"Film ready":"Есть готовый фильм"):p.scenes?.some(hasMotionVideo)?(globalThis.studioEnglish?"Video ready":"Видео готово"):p.plan_approved?(globalThis.studioEnglish?"Script approved":"Сценарий утверждён"):p.plan?(globalThis.studioEnglish?"Script ready":"Сценарий готов"):(globalThis.studioEnglish?"Idea":"Идея");
}
function sceneLabel(scene) {
  if(window.studioPausedPreview?.(state.project?.id,scene.index))return globalThis.studioEnglish?'Waiting for your decision':'Ждём решения';
  if(state.project?.scenes?.length===1 && ['review','accepted','completed'].includes(scene.status) &&
      scene.takes?.some(t=>isSingleTakeFilm(state.project,t)))return (globalThis.studioEnglish?"Finished film":"Готовый фильм");
  if(!scene.accepted_take_id && hasMotionVideo(scene))return (globalThis.studioEnglish?"Video ready":"Видео готово");
  if(!scene.accepted_take_id)return label(scene.status);
  const activity={rendering:(globalThis.studioEnglish?"generating a new take":"снимается новый дубль"),prompting:(globalThis.studioEnglish?"preparing a new prompt":"готовится новый промпт"),reviewing:(globalThis.studioEnglish?"checking the transition":"проверяется стык"),review:(globalThis.studioEnglish?"new take available":"есть новый дубль"),error:(globalThis.studioEnglish?"new job failed":"ошибка нового задания"),interrupted:(globalThis.studioEnglish?"new job interrupted":"новое задание прервано")}[scene.status];
  return (globalThis.studioEnglish?"Selected for film":"Выбран для фильма")+(activity?' · '+activity:'');
}
const apiPath = () => '/api/projects/' + encodeURIComponent(state.selected);
const sceneObject = () => state.project?.scenes?.find(s => s.index === state.scene);
const draftKey = kind => `${state.selected || 'new'}:${kind}:${kind === 'scene' ? (sceneObject()?.id || state.scene) : ''}`;
const draft = kind => {const d=state.drafts.get(draftKey(kind));return d?.needsReview?null:d;};
const explainError = window.studioShell.explainError;
function errorDetails(parent, id, raw, friendly){let box=$(id);if(!box){box=document.createElement('details');box.id=id;const title=document.createElement('summary');title.textContent=(globalThis.studioEnglish?"Technical details":"Технические подробности");box.append(title,document.createElement('pre'));parent.append(box);}box.hidden=!raw||raw===friendly;box.querySelector('pre').textContent=raw||'';}
let noticeTimer;
function notify(message, isError=true) { clearTimeout(noticeTimer);const friendly=isError?explainError(message):message,box=$('notice');box.dataset.project=state.selected||'new';box.dataset.kind=isError?'error':'info';box.setAttribute('role',isError?'alert':'status');box.hidden=false;box.querySelector('span').textContent=friendly;errorDetails(box,'notice-details',isError?message:'',friendly);if($('settings-dialog').open&&$('settings-feedback'))$('settings-feedback').textContent=friendly;if(!isError){const delay=Math.min(7000,1200+Math.max(0,friendly.length-40)*30);noticeTimer=setTimeout(()=>{box.hidden=true;},delay);} }

$('notice').querySelector('button').onclick = () => { $('notice').hidden = true; };
async function api(path, method = 'GET', data, timeout) {
  const listSequence=path==='/api/projects'&&method==='GET'?++projectListSequence:null;
  if(listSequence!==null)pendingProjectLists.add(listSequence);
  try {
  const form = data instanceof FormData;
  const limit = timeout ?? (form ? 30 * 60 * 1000 : 30000);
  const options = { method, cache:'no-store', signal:AbortSignal.timeout(limit) };
  if (form) options.body = data;
  else if (data !== undefined) { options.headers = {'Content-Type':'application/json'}; options.body = JSON.stringify(data); }
  let response;
  if(path==='/api/settings'&&method!=='GET')window.studioSettingsInvalidate?.();
  try { response = path==='/api/settings'&&method==='GET'&&window.studioSettingsRead?await window.studioSettingsRead(options.signal):path==='/api/status?view=1'&&method==='GET'&&window.studioViewStatusRead?await window.studioViewStatusRead(options.signal):await fetch(path, options); } catch (error) { throw new Error(error.name === 'TimeoutError' ? `${(globalThis.studioEnglish?"The server did not respond within ":"Сервер не ответил за ")}${Math.round(limit / 1000)}${(globalThis.studioEnglish?" seconds. Check the job before retrying.":" секунд. Проверьте состояние задания перед повтором.")}` : (globalThis.studioEnglish?"Cannot reach the server. Entered text remains in this tab.":"Нет связи с сервером. Введённый текст остаётся в этой вкладке.")); }
  let result;
  try { result = await response.json(); } catch { throw new Error(`${(globalThis.studioEnglish?"The server returned an invalid response (":"Сервер вернул некорректный ответ (")}${response.status}).`); }
  if (!response.ok) { const error = new Error(typeof result.error === 'string' ? result.error : `${(globalThis.studioEnglish?"Server error: ":"Ошибка сервера: ")}${response.status}`); error.status = response.status; error.code = result.code; error.alternative = result.alternative; throw error; }
  if(listSequence!==null&&Array.isArray(result.projects))result.projects=result.projects.filter(p=>listSequence>(trashedListCutoffs.get(p.id)||0));
  return result;
  } finally {
    if(listSequence!==null){pendingProjectLists.delete(listSequence);pruneTrashedListCutoffs();}
  }
}
window.studioReferencePicker=async()=>{
  return window.studioInputLibrary.choose();
};
function editableScene(s = {}) { return {memory_source:s.memory_source||'auto',location:s.location||'',face_refine:s.face_refine===true,steps:s.steps??null,generation:s.generation||{},keyframe_model:s.keyframe_model||'fl2va',index:state.scene, title:s.title || `Сцена ${state.scene+1}`, prompt:s.prompt || '', seed:s.seed ?? 42, seed_mode:s.seed_mode||'fixed', attention:s.attention || 'sla', quality:s.quality || 'draft', continuity:s.continuity || (state.scene===0?'none':'extender'), context_frames:s.context_frames ?? (s.continuity==='masked_av'?39:22), continuity_guide:s.continuity_guide || ''}; }
function readIdea() { return {output_processing:window.studioProcessing?.values()||{rtx:false,fps:24},...(!state.project?{...window.studioSeed?.values(),reference_workspace:false}:{}),steps:window.studioGeneration?.steps()??null,generation:window.studioGeneration?.values()||{},face_refine:$('face-refine').checked,generation_pipeline:['standard','references'].includes(state.newProjectMode||'standard')?(window.studioGeneration?.newPipeline()||'standard'):'standard',title:$('title').value.trim(), idea:$('idea').value.trim(), scene_count:Number($('scene-number').value), duration:Number($('duration').value), aspect_ratio:$('aspect').value,resolution_mp:Number($('resolution-mp')?.value??state.project?.resolution_mp??0.6),...window.studioDuration?.values()}; }
function readScene() { return {...editableScene(sceneObject()), ...window.studioSceneMemory?.values(), face_refine:$('face-refine').checked, steps:window.studioGeneration?.steps()??null, generation:window.studioGeneration?.values()||sceneObject()?.generation||{}, prompt:$('prompt').value, ...window.studioSeed?.values(), seed:Number($('seed').value), attention:$('attention').value, quality:'final', continuity:$('continuity-mode').value, context_frames:Number($('context-frames').value), continuity_guide:$('continuity').value}; }
function remember(kind, values) {
  const key=draftKey(kind),blocked=state.drafts.get(key);
  if(blocked?.needsReview){state.drafts.delete(key);blocked.reviewKind=kind;state.drafts.set((state.selected||'new')+':review:'+crypto.randomUUID(),blocked);}
  const existing = draft(kind);
  state.drafts.set(draftKey(kind), {revision:existing?.revision ?? state.project?.revision, projectId:state.selected, sceneId:kind==='scene'?sceneObject()?.id:null, values:values ?? (kind === 'idea' ? readIdea() : kind === 'plan' ? {plan:$('plan-text').value} : readScene())});
  try{localStorage.setItem('minimax:editable-drafts',JSON.stringify([...state.drafts]));}catch{}
  controls();
  window.studioSave?.schedule();
}
$('idea-form').addEventListener('input', e => {if(!e.target.closest('#creation-options')&&e.target.id!=='quick-steps')remember('idea');});
$('plan-text').addEventListener('input', () => remember('plan'));
$('scene-form').addEventListener('input', e => { if (e.target.type !== 'file' && e.target.id !== 'quick-steps' && e.target.name !== 'generation-mode' && e.target.id !== 'ref-keyframe-model') remember('scene'); });
function hasActiveJob() { return (state.project?.jobs || []).some(j => activeStatuses.includes(j.status)); }
function safeMedia(raw) { if (!raw) return null; try { const u = new URL(raw, location.origin); return u.origin === location.origin && /^\/(media|api)\//.test(u.pathname) ? u.href : null; } catch { return null; } }
function setVideo(id, raw) {
  const video = $(id), url = safeMedia(raw);
  if (video.dataset.source !== (url || '')) {
    video.pause(); video.dataset.source = url || '';
    if (url) video.src = url; else video.removeAttribute('src');
    video.load();
  }
  video.hidden = !url;
  if (id === 'video') $('video-empty').hidden = !!url;
}
for (const id of ['video','film-video']) $(id).addEventListener('error', () => { if ($(id).dataset.source) notify((globalThis.studioEnglish?"Could not play the video. Check that the file is available and its format is supported by the browser.":"Не удалось воспроизвести видео. Проверьте доступность файла и поддерживаемый браузером формат.")); });
function makeButton(title, subtitle, onClick, active) {
  const button = document.createElement('button'); button.type = 'button'; button.className = active ? 'active' : ''; button.onclick = onClick;if(active)button.setAttribute('aria-current','true');
  const copy = document.createElement('span'); copy.className = 'nav-copy';
  const strong = document.createElement('strong'); strong.textContent = title;
  const small = document.createElement('small'); small.textContent = subtitle; copy.append(strong,small); button.append(copy); return button;
}
function empty(parent, text) { const p = document.createElement('p'); p.className = 'muted'; p.textContent = text; parent.append(p); }
function navigation() {
  state.projects=state.projects.filter(p=>!hiddenProjects.has(p.id));
  const signature=JSON.stringify([state.online,state.selected,state.scene,state.projects.map(p=>[p.id,p.title,p.status,p.updated_at,p.motion_film,p.single_film_ready]),state.project?.exports,state.project?.scenes?.map(s=>[s.index,s.title,s.status,s.accepted_take_id,hasMotionVideo(s)])]);
  if(state.navSignature===signature)return;state.navSignature=signature;
  window.studioFlowers?.restoreScenes();
  $('projects').replaceChildren();
  for (const p of state.projects) {
    const row=document.createElement('div');row.className='project-row';row.dataset.projectId=p.id;row.dataset.test=String(/^\[QA/i.test(p.title||''));row.title=p.title+' · '+(p.updated_at?new Date(p.updated_at).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU'):'');
    const filmReady=p.single_film_ready && ['review','scenes','completed'].includes(p.status);
    const paused=window.studioPausedPreview?.(p.id);
    const subtitle=paused?(globalThis.studioEnglish?'Waiting for your decision':'Ждём решения'):
      p.motion_film?(globalThis.studioEnglish?"Video ready":"Видео готово"):filmReady?(globalThis.studioEnglish?"Finished film":"Готовый фильм"):label(p.status);
    const open=makeButton(p.title || (globalThis.studioEnglish?"Untitled":"Без названия"),subtitle,() => selectProject(p.id),state.selected === p.id);
    if(p.updated_at){const time=document.createElement('time');time.className='project-updated';time.dateTime=p.updated_at;time.textContent=(globalThis.studioEnglish?"Modified ":"Изменён ")+new Date(p.updated_at).toLocaleDateString(globalThis.studioEnglish ? 'en-US' : 'ru-RU');open.querySelector('.nav-copy').append(time);}
    const remove=document.createElement('button');remove.type='button';remove.className='project-delete';remove.textContent='×';remove.title=(globalThis.studioEnglish?"Move project to trash":"Удалить проект в корзину");remove.setAttribute('aria-label',(globalThis.studioEnglish?"Move project to trash: ":"Удалить проект ")+p.title);
    remove.onclick=()=>trashProjectInBackground(p);
    row.append(open,remove);$('projects').append(row);
    if(p.motion_film){const link=document.createElement('a');link.href=p.motion_film.output_url;link.textContent=(globalThis.studioEnglish?"Watch video":"Посмотреть видео");link.className='project-motion-link';row.append(link);}
  }
  if (!state.projects.length) empty($('projects'), state.online ? (globalThis.studioEnglish?"No projects yet":"Пока ни одного проекта") : state.lastPollError ? (globalThis.studioEnglish?"Server unavailable":"Сервер недоступен") : (globalThis.studioEnglish?"Loading projects…":"Загружаю проекты…"));
  $('scenes').replaceChildren();
  for (const s of state.project?.scenes || []) $('scenes').append(makeButton(`${String(s.index+1).padStart(2,'0')}  ${s.title || (globalThis.studioEnglish?"Scene":"Сцена")}`, sceneLabel(s), () => { if(state.busy) return; state.scene=s.index; state.take=null; changeTab('scenes'); requestAnimationFrame(()=>{const viewer=document.querySelector('.viewer'),main=document.querySelector('.shell>main');if(!viewer||!main)return;if(getComputedStyle(main).overflowY==='auto')main.scrollTop+=viewer.getBoundingClientRect().top-main.getBoundingClientRect().top;else viewer.scrollIntoView({block:'start'});}); }, s.index === state.scene));
  if (!state.project?.scenes?.length) empty($('scenes'), (globalThis.studioEnglish?"Scenes will appear after the script":"Сцены появятся после сценария"));
  $('scene-count').textContent = state.project?.scenes?.length || '—';
  window.studioFlowers?.placeScenes();
}
function trashProjectInBackground(p) {
  if(state.busy||hiddenProjects.has(p.id))return;
  const order=state.projects.map(item=>item.id),index=order.indexOf(p.id);
  const selected=state.selected===p.id?{project:state.project,scene:state.scene,take:state.take,tab:state.tab,newProjectMode:state.newProjectMode,newFaceRefine:state.newFaceRefine}:null;
  hiddenProjects.add(p.id);
  const saving=selected?window.studioSave?.flush({projectId:p.id,excludeIdea:!!(state.project?.plan&&changedIdea())}):null;
  if(selected)resetProjectDraft();
  state.epoch++;state.projects=state.projects.filter(item=>item.id!==p.id);state.navSignature=null;render();
  const removalEpoch=state.epoch;
  (async()=>{
    let postStarted=false;
    try {
      const saved=await saving;
      if(saved&&selected)selected.project=saved;
      const latest=await api('/api/projects/'+encodeURIComponent(p.id));
      postStarted=true;
      await api('/api/projects/'+encodeURIComponent(p.id)+'/trash','POST',{revision:latest.revision});
    } catch(error) {
      let confirmedTrashed=false,uncertain=false;
      if(postStarted){
        try {
          confirmedTrashed=!!(await api('/api/projects/'+encodeURIComponent(p.id))).trashed_at;
          if(!confirmedTrashed&&!error.status)uncertain=true;
        } catch { uncertain=true; }
      }
      if(!confirmedTrashed){
        hiddenProjects.delete(p.id);
        if(!state.projects.some(item=>item.id===p.id)){
          const positions=new Map(state.projects.map((item,i)=>[item.id,i]));
          const next=order.slice(index+1).find(id=>positions.has(id));
          const previous=order.slice(0,index).reverse().find(id=>positions.has(id));
          let at=Math.min(Math.max(index,0),state.projects.length);
          if(next)at=positions.get(next);
          else if(previous)at=positions.get(previous)+1;
          state.projects.splice(at,0,p);
        }
        if(selected&&state.selected===null&&state.epoch===removalEpoch&&![...state.drafts.keys()].some(key=>key.startsWith('new:'))){
          Object.assign(state,{selected:p.id,project:selected.project,scene:selected.scene,take:selected.take,tab:selected.tab,newProjectMode:selected.newProjectMode,newFaceRefine:selected.newFaceRefine});
          try{localStorage.setItem('minimax:last-project',p.id);}catch{}
        }
        state.navSignature=null;
        render();
        const message=uncertain
          ? `${(globalThis.studioEnglish?"Could not confirm deletion of “":"Не удалось подтвердить удаление «")}${p.title}${(globalThis.studioEnglish?"”. Check the project and trash: ":"». Проверьте проект и корзину: ")}${error.message}`
          : `${(globalThis.studioEnglish?"Could not delete “":"Не удалось удалить «")}${p.title}»: ${error.message}`;
        notify(message);
        return;
      }
    }
    trashedListCutoffs.set(p.id,projectListSequence);
    pruneTrashedListCutoffs();
    hiddenProjects.delete(p.id);
    window.dispatchEvent(new CustomEvent('studio-project-trashed',{detail:{id:p.id,title:p.title}}));
  })();
}
function changeTab(tab) { if(state.busy)return;state.tab = tab; render(); }
function pauseMedia() { window.studioReview?.stop(); document.querySelectorAll('video').forEach(video=>{if(!video.matches('#studio-preview-panel [data-video]'))video.pause();}); }
document.addEventListener('play',event=>{
  if(event.target.tagName!=='VIDEO')return;
  if(['video','film-video'].includes(event.target.id))window.studioReview?.stop();
  document.querySelectorAll('video').forEach(video=>{if(video!==event.target)video.pause();});
},true);
document.querySelectorAll('[data-tab]').forEach(button => button.onclick = () => changeTab(button.dataset.tab));
function fillForms() {
  const formContext=state.selected+':'+state.scene;
  if(state.formContext!==formContext){
    const active=document.activeElement;
    if(active?.closest?.('#idea-form, #scene-form, #video-correction')||active?.id==='plan-text')active.blur();
    state.formContext=formContext;
  }
  const p = state.project || {}, idea = draft('idea')?.values || p;
  const aspect=idea.aspect_ratio||p.aspect_ratio;
  if(aspect&&$('aspect')&&!Array.from($('aspect').options).some(o=>o.value===aspect)){
    const option=document.createElement('option');option.value=aspect;option.textContent=(globalThis.studioEnglish?"Source format · ":"Исходный формат · ")+aspect;$('aspect').append(option);
  }
  for (const [id, key, fallback] of [['title','title',''],['idea','idea',''],['scene-number','scene_count',1],['duration','duration',8],['aspect','aspect_ratio','16:9'],['resolution-mp','resolution_mp',0.6]]) {
    if ($(id) && document.activeElement !== $(id)) $(id).value = idea[key] ?? fallback;
  }
  window.studioResolution?.update();
  if(document.activeElement !== $('plan-text')) $('plan-text').value = draft('plan')?.values.plan ?? p.plan ?? '';
  const s = draft('scene')?.values || editableScene(sceneObject());
  window.studioGeneration?.update(s);
  window.studioSceneMemory?.update(s);
  $('face-refine').checked=state.project?s.face_refine===true:(draft('idea')?.values.face_refine??state.newFaceRefine??true);
  for (const [id,key] of [['prompt','prompt'],['attention','attention'],['continuity','continuity_guide'],['continuity-mode','continuity'],['context-frames','context_frames']]) if(document.activeElement !== $(id)&&!($('generation-options-dialog')?.open&&['seed','attention'].includes(id))) $(id).value=s[key];
  $('context-frames').disabled=s.continuity==='none';
  $('context-budget').hidden=!(Number(p.duration)>=15 && s.continuity!=='none');
  renderMediaInputs();
}
// Shared progress hides #job-panel. Keep the project's recovery action outside it.
const jobFallback=document.createElement('section');
jobFallback.id='job-fallback';jobFallback.className='job-panel';jobFallback.hidden=true;
jobFallback.setAttribute('aria-live','polite');
const jobAlternativeInfo=document.createElement('p');jobAlternativeInfo.id='job-fallback-info';
const jobAlternative=document.createElement('button');jobAlternative.type='button';jobAlternative.id='job-alternative';
jobAlternative.setAttribute('aria-describedby',jobAlternativeInfo.id);
jobFallback.append(jobAlternativeInfo,jobAlternative);
$('job-panel').after(jobFallback);
jobAlternative.onclick=()=>{
  const alternative=jobAlternative.alternative;
  return mutation(async()=>{
    if(!alternative || alternative.project_id!==state.project?.id)throw new Error((globalThis.studioEnglish?"Open the source job project.":"Откройте проект исходного задания."));
    await projectPost(`/scenes/${alternative.scene_index}/render`,fallbackFields(alternative,alternative.preview));
  });
};
function fallbackFields(alternative,preview){
  const fields={retake:true};
  if(preview===true)fields.preview=true;
  for(const key of ['fallback_take_id','fallback_parent_take_id'])if(alternative[key])fields[key]=alternative[key];
  return fields;
}
function fallbackLabel(alternative){
  const parent=!!alternative.fallback_parent_take_id;
  if(alternative.preview)return parent
    ?(globalThis.studioEnglish?'Start preview with the previous scene profile':'Запустить превью с профилем предыдущей сцены')
    :(globalThis.studioEnglish?'Start preview with previous settings':'Запустить превью с прежними настройками');
  return parent
    ?(globalThis.studioEnglish?'Run with the previous scene profile':'Запустить с профилем предыдущей сцены')
    :(globalThis.studioEnglish?'Run with previous settings':'Запустить с прежними настройками');
}
function showJobAlternative(job){
  const offered=job?.error_details?.alternative;
  const alternative=job?.status==='failed'&&(offered?.fallback_take_id||offered?.fallback_parent_take_id)
    ?{...offered,preview:job.preview_requested===true||!!job.preview}:null;
  jobFallback.hidden=!alternative;
  jobAlternative.alternative=alternative;
  const scene=Number.isInteger(alternative?.scene_index)?(globalThis.studioEnglish?'Scene ':'Сцена ')+(alternative.scene_index+1)+' · ':'';
  const info=scene+(alternative?.description||'');
  if(jobAlternativeInfo.textContent!==info)jobAlternativeInfo.textContent=info;
  if(alternative){
    const text=fallbackLabel(alternative);
    if(jobAlternative.textContent!==text)jobAlternative.textContent=text;
  }
}
const jobRecoveries=document.createElement('div');jobRecoveries.id='job-recoveries';$('job-message').after(jobRecoveries);
function hasSavedRecovery(job){return job?.sample_recovery_available===true||(Array.isArray(job?.partial_sampler_recovery)&&job.partial_sampler_recovery.length>0)||job?.recovery_available===true;}
function finishedJobTake(job){const id=job?.result_take_id||job?.take_id;return !!id&&(state.project?.scenes||[]).some(s=>(s.takes||[]).some(t=>t.id===id&&t.status==='completed'));}
function recoveryCandidate(job){return job?.kind==='render'&&['interrupted','failed','cancelled'].includes(job.status)&&hasSavedRecovery(job)&&!finishedJobTake(job);}
function recoveryLabel(job){return job.sample_recovery_available?(globalThis.studioEnglish?"Finish take":"Закончить дубль"): (globalThis.studioEnglish?"Continue generating take":"Продолжить генерацию дубля");}
function renderRecoveries(jobs){
  jobRecoveries.replaceChildren();
  for(const job of jobs.filter(recoveryCandidate)){
    const row=document.createElement('p'),description=document.createElement('span'),resume=document.createElement('button'),discard=document.createElement('button');
    description.textContent=`${(globalThis.studioEnglish?"Scene ":"Сцена ")}${(job.scene_index??0)+1}${(globalThis.studioEnglish?": unfinished take generation was saved. ":": сохранено незавершённое создание дубля. ")}`;
    resume.type=discard.type='button';resume.textContent=recoveryLabel(job);discard.textContent=(globalThis.studioEnglish?"Do not continue · delete cache":"Не продолжать · удалить кэш");
    resume.disabled=discard.disabled=state.busy||!state.online;
    resume.onclick=()=>mutation(async()=>{const result=await api('/api/jobs/'+encodeURIComponent(job.id)+'/reconnect','POST',{});state.project=await api(apiPath());if(result.status==='recovery_graph')notify(result.message||(globalThis.studioEnglish?"Continuation has been queued as a separate take.":"Продолжение поставлено в очередь как отдельный дубль."),false);},{skipSave:true});
    discard.onclick=()=>mutation(async()=>{const result=await api('/api/jobs/'+encodeURIComponent(job.id)+'/discard-recovery','POST',{});state.project=await api(apiPath());notify(result.deferred?(globalThis.studioEnglish?"The cache is in use or the engine is unavailable. Try again.":"Кэш пока используется или движок недоступен. Попробуйте ещё раз."):(globalThis.studioEnglish?"Unfinished take cache deleted.":"Кэш незавершённого дубля удалён."),false);},{skipSave:true});
    row.append(description,resume,document.createTextNode(' '),discard);jobRecoveries.append(row);
  }
}
const continuousActions=document.createElement('section');continuousActions.id='continuous-actions';continuousActions.className='job-panel';continuousActions.hidden=true;$('job-panel').after(continuousActions);
const continuousResumeButton=document.createElement('button');continuousResumeButton.type='button';continuousResumeButton.textContent=(globalThis.studioEnglish?"Continue creating film":"Продолжить создание фильма");continuousResumeButton.hidden=true;continuousActions.append(continuousResumeButton);
const continuousResultButton=document.createElement('button');continuousResultButton.type='button';continuousResultButton.textContent=(globalThis.studioEnglish?"Open finished film":"Открыть готовый фильм");continuousResultButton.hidden=true;continuousActions.append(continuousResultButton);continuousResultButton.onclick=()=>changeTab('film');
const continuousCheckButton=document.createElement('button');continuousCheckButton.type='button';continuousCheckButton.textContent=(globalThis.studioEnglish?"Check job":"Проверить задание");continuousCheckButton.hidden=true;continuousActions.append(continuousCheckButton);continuousCheckButton.onclick=()=>reconnectButton.click();
continuousResumeButton.onclick=()=>mutation(async()=>{const run=state.project?.continuous_video;if(!run?.total_duration)throw new Error((globalThis.studioEnglish?"Saved film duration was not found.":"Не найдена длительность сохранённого фильма."));await submitContinuous(run.total_duration,true);},{skipSave:true});
function renderJob() {
  const jobs = state.project?.jobs || [];
  const latest = jobs[jobs.length - 1];
  const parent=jobs.find(j=>j.id===state.project?.continuous_video?.job_id);
  const activeJob=jobs.find(j=>activeStatuses.includes(j.status));
  const job = (parent&&activeStatuses.includes(parent.status)?parent:null) || activeJob || (parent&&(!latest||latest.id===parent.id||latest.id===parent.child_job_id)&&['failed','interrupted','cancelled','completed'].includes(parent.status)?parent:null) || (latest && (['failed','interrupted','cancelled'].includes(latest.status)||(latest.kind==='continuous_video'&&latest.status==='completed')) ? latest : null);
  showJobAlternative(job);
  const savedJobs=jobs.filter(recoveryCandidate);renderRecoveries(jobs);
  $('job-panel').hidden = !job&&!savedJobs.length;
  const continuousResume=job?.kind==='continuous_video'&&['failed','interrupted','cancelled'].includes(job.status);
  continuousResumeButton.hidden=!continuousResume;continuousResumeButton.disabled=state.busy||!state.online;
  const priorMethod=state.project?.continuous_video?.context_method||'guides';continuousResumeButton.title=priorMethod==='pin'?(globalThis.studioEnglish?"Continue with 22 fixed frames":"Продолжить с закреплением 22 кадров"):(globalThis.studioEnglish?"Continue with the previous Extender guide":"Продолжить с прежним ориентиром Extender");
  continuousResultButton.hidden=!(job?.kind==='continuous_video'&&job.status==='completed'&&state.project?.export_url);
  const child=job?.kind==='continuous_video'?jobs.find(j=>j.id===job.child_job_id):null;
  const recoveryJob=child&&['interrupted','failed','cancelled'].includes(child.status)?child:job;
  const finalizeOnly=recoveryJob?.kind==='render' && recoveryJob.engine_prompt_completed===true;
  const reconnectable=['interrupted','failed','cancelled'].includes(recoveryJob?.status) && !recoveryCandidate(recoveryJob) && (recoveryJob.submitted===true || finalizeOnly) && ['render','export'].includes(recoveryJob.kind);
  continuousCheckButton.hidden=!(job?.kind==='continuous_video'&&reconnectable);continuousCheckButton.disabled=state.busy||!state.online;
  const childRecovery=!!child&&recoveryCandidate(child);if(childRecovery)continuousActions.append(jobRecoveries);else $('job-message').after(jobRecoveries);
  continuousActions.hidden=continuousResumeButton.hidden&&continuousResultButton.hidden&&continuousCheckButton.hidden&&!childRecovery;
  $('reconnect-job').hidden=!reconnectable;
  $('reconnect-job').textContent=finalizeOnly?(globalThis.studioEnglish?"Retry assembly":"Повторить сборку"):(globalThis.studioEnglish?"Check job":"Проверить задание");
  $('reconnect-job').dataset.job=reconnectable?recoveryJob.id:'';
  if (!job) {$('job-title').textContent=(globalThis.studioEnglish?"Unfinished takes":"Незавершённые дубли");$('job-message').textContent='';$('job-stage').textContent='';$('job-progress').hidden=true;$('cancel-job').hidden=true;return;}
  $('job-title').textContent = `${label(job.status)} · ${job.kind === 'continuous_video' ? (globalThis.studioEnglish?"Continuous film":"Непрерывный фильм") : job.kind === 'prompt' ? (globalThis.studioEnglish?"H3 prompt · scene ":"H3-промпт · сцена ")+((job.scene_index ?? 0)+1) : job.kind === 'rewrite' ? (globalThis.studioEnglish?"Refining H3 prompt · scene ":"Уточнение H3-промпта · сцена ")+((job.scene_index ?? 0)+1) : job.kind === 'render' ? (globalThis.studioEnglish?"Scene ":"Сцена ")+((job.scene_index ?? 0)+1) : job.kind === 'review' ? (globalThis.studioEnglish?"Transition review · scene ":"Просмотр стыка · сцена ")+((job.scene_index ?? 0)+1) : job.kind === 'export' ? (globalThis.studioEnglish?"Film":"Фильм") : job.kind === 'publish' ? (globalThis.studioEnglish?"Video processing":"Обработка видео") : (globalThis.studioEnglish?"Script":"Сценарий")}`;
  $('job-message').textContent = (job.message&&(globalThis.studioMessage?.(job.message)??job.message)) || (reconnectable ? (globalThis.studioEnglish?"Connection to the submitted job was lost. Check its state; no new generation is started.":"Связь с отправленным заданием прервалась. Проверьте его состояние — новая генерация не запускается.") : job.status === 'interrupted' ? (globalThis.studioEnglish?"The job was interrupted. Saved takes are available; restart manually.":"Задание прервано. Сохранённые дубли доступны; повторный запуск выполняется вручную.") : job.status === 'cancelled' ? (globalThis.studioEnglish?'Job stopped.':'Задание остановлено.') : (globalThis.studioEnglish?"Waiting for server confirmation":"Состояние подтверждается сервером"));
  if(['failed','error','interrupted'].includes(job.status)){const raw=job.error_details||$('job-message').textContent;$('job-message').textContent=explainError($('job-message').textContent);errorDetails($('job-message').parentElement,'job-error-details',raw,$('job-message').textContent);}else if($('job-error-details'))$('job-error-details').hidden=true;
  const stages={planning:(globalThis.studioEnglish?"Script":"Сценарий"),prompt:(globalThis.studioEnglish?"Preparing description":"Подготовка описания"),render:(globalThis.studioEnglish?"Creating video":"Создание видео"),export:(globalThis.studioEnglish?"Film assembly":"Сборка фильма"),preflight:(globalThis.studioEnglish?"Checking engine":"Проверка движка"),queued:(globalThis.studioEnglish?"Waiting in queue":"Ожидание очереди"),sampling:(globalThis.studioEnglish?"Generating frames":"Генерация кадров"),encoding:(globalThis.studioEnglish?"Encoding video":"Кодирование видео"),exporting:(globalThis.studioEnglish?"Assembly":"Сборка"),interpolation:(globalThis.studioEnglish?"Interpolation":"Интерполяция"),loading:(globalThis.studioEnglish?"Loading model":"Загрузка модели")};
  const details=[];
  if(job.stage)details.push(`${(globalThis.studioEnglish?"Stage: ":"Этап: ")}${stages[job.stage] || job.stage}`);
  if(job.kind==='continuous_video'&&Number.isFinite(job.scene_index)&&job.scene_count)details.push(`${(globalThis.studioEnglish?"Part ":"Часть ")}${job.scene_index+1}${(globalThis.studioEnglish?" of ":" из ")}${job.scene_count}`);
  if(job.node_title || job.node_id!=null)details.push(`${(globalThis.studioEnglish?"Node: ":"Узел: ")}${job.node_title || job.node_id}${job.node_title && job.node_id!=null?' · '+job.node_id:''}`);
  if(Number.isFinite(job.step)&&Number.isFinite(job.steps)&&job.steps>0)details.push(`${(globalThis.studioEnglish?"Step ":"Шаг ")}${job.step}/${job.steps}`);
  if(activeStatuses.includes(job.status)&&job.kind!=='continuous_video')details.push(job.progress_scope==='node'?(globalThis.studioEnglish?"Progress of the current node, not the entire film":"Прогресс текущего узла, не всего фильма"):(globalThis.studioEnglish?"Overall film progress is unavailable":"Общий прогресс фильма не определён"));
  $('job-stage').textContent=details.join(' · ');
  $('job-progress').hidden = !activeStatuses.includes(job.status);
  if (typeof job.progress === 'number') $('job-progress').value = Math.max(0,Math.min(1,job.progress)); else $('job-progress').removeAttribute('value');
  $('job-progress').setAttribute('aria-label',job.progress_scope==='node'?(globalThis.studioEnglish?"Current node progress":"Прогресс текущего узла"):(globalThis.studioEnglish?"Current stage progress":"Прогресс текущего этапа"));
  $('cancel-job').hidden = !(job.owned === true && activeStatuses.includes(job.status));
  $('cancel-job').disabled = state.busy || !state.online || job.status === 'cancelling';
  $('cancel-job').dataset.job = job.id;
}
function renderTakes() {
  const s = sceneObject(), takes = s?.takes || [];
  if (!takes.some(t => t.id === state.take)) state.take = globalThis.StudioTimeline?.reviewTake(s)?.id || [...takes].reverse().find(t => t.status === 'completed')?.id || null;
  const selected = takes.find(t => t.id === state.take);
  setVideo('video', selected?.status === 'completed' ? selected.video_url : null);
  renderComposite(selected);
  $('viewer-label').textContent = `${(globalThis.studioEnglish?"SCENE ":"СЦЕНА ")}${String(state.scene+1).padStart(2,'0')}${(globalThis.studioEnglish?" / VIEW":" / ПРОСМОТР")}`;
  $('take-label').textContent = selected ? `${(globalThis.studioEnglish?"TAKE ":"ДУБЛЬ ")}${takes.indexOf(selected)+1}` : (globalThis.studioEnglish?"NO TAKE":"НЕТ ДУБЛЯ");
  $('take-count').textContent = takes.length;
  $('scene-eyebrow').textContent = `${(globalThis.studioEnglish?"03 / SCENE ":"03 / СЦЕНА ")}${String(state.scene+1).padStart(2,'0')}`;
  $('scene-title').textContent = s?.title || (globalThis.studioEnglish?"Prepare the script first":"Сначала подготовьте сценарий");
  const takesSignature=JSON.stringify([state.selected,state.scene,state.take,s?.accepted_take_id,takes]);
  if(state.takesSignature!==takesSignature){state.takesSignature=takesSignature;$('takes').replaceChildren();
  [...takes].reverse().forEach((take, i) => {
    const accepted = s.accepted_take_id === take.id;
    const date=take.created_at?new Date(take.created_at).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU'):'';
    const b = makeButton(`${(globalThis.studioEnglish?"Take ":"Дубль ")}${takes.length-i}${take.face_refine?.status==='completed'?' · faceRefine':''}${accepted ? (globalThis.studioEnglish?" · In film":" · В фильме") : ''}${state.take===take.id?(globalThis.studioEnglish?" · Viewing":" · Смотрю"):''}`, `${label(take.status)} · ${date}${take.error ? (globalThis.studioEnglish?" · Video is not ready. Choose settings and create a new take; previous videos are preserved.":" · Видео не готово. Выберите параметры и создайте новый дубль; прежние видео сохранены.") : ''}`, () => {state.take=take.id; renderTakes(); controls();window.studioReview?.render();}, state.take===take.id);
    b.title=take.error?(globalThis.studioEnglish?"Video was not created. Details are available in diagnostics.":"Видео не создано. Подробности доступны в диагностике."):`${(globalThis.studioEnglish?"View take ":"Посмотреть дубль ")}${takes.length-i}${(globalThis.studioEnglish?". The film selection will not change.":". Выбор для фильма не изменится.")}`;
    b.dataset.takeId = take.id;
    b.classList.add('take');
    const row=document.createElement('div');row.className='take-entry';row.append(b);
    const actions=document.createElement('div');actions.className='row take-actions';
    const info=document.createElement('button');info.type='button';info.textContent=(globalThis.studioEnglish?"Prompt / Script":"Промпт / Сценарий");info.title=(globalThis.studioEnglish?"View this take’s prompt and settings":"Посмотреть промпт и параметры этого дубля");info.onclick=()=>showTakeRecipe(take.id);
    const repeat=document.createElement('button');repeat.type='button';repeat.textContent=(globalThis.studioEnglish?"Regenerate":"Перегенерировать");repeat.title=(globalThis.studioEnglish?"Load this take’s prompt and settings for regeneration.":"Загрузить промпт и параметры этого дубля для повторной генерации.");repeat.onclick=()=>repeatTake(take.id);repeat.disabled=state.busy||!state.online;
    actions.append(info,repeat);row.append(actions);$('takes').append(row);
  });
  if (!takes.length) empty($('takes'),(globalThis.studioEnglish?"No takes yet. Create the first one to see the scene.":"Дублей пока нет. Создайте первый, чтобы увидеть сцену."));
  }
  const needsReview=selected?.config?.continuity==='extender'&&!safeMedia(selected?.review_url);
  const faceDescription=window.studioFaceReference?.description(selected);
  $('refine-face').title=faceDescription||(globalThis.studioEnglish?"Choose a source photo or character to refine the face in a separate take.":"Выберите исходное фото или персонажа для доработки лица отдельным дублем.");
  $('review-hint').textContent = faceDescription || (isSingleTakeFilm(state.project,selected) ? (globalThis.studioEnglish?"The film is ready. You can watch, download or continue it.":"Готовый фильм. Можно посмотреть, скачать или продолжить.") : s?.accepted_take_id === state.take && state.take ? (globalThis.studioEnglish?"This take is selected for the film":"Этот дубль выбран для фильма") : needsReview ? (globalThis.studioEnglish?"Check the transition before selecting":"Перед выбором проверьте переход") : (globalThis.studioEnglish?"Watch the take and choose the result you want":"Посмотрите дубль и выберите подходящий результат"));
}
async function showTakeRecipe(tid){return window.studioShell.showTakeRecipe(state.project.id,tid,repeatTake);}
function repeatTake(tid){
  return mutation(async()=>{
    const result=await api(apiPath()+`/takes/${encodeURIComponent(tid)}/restore`,'POST',{revision:state.project.revision});
    state.drafts.delete(draftKey('scene'));state.drafts.delete(draftKey('plan'));state.drafts.delete(draftKey('idea'));
    state.project=result;state.take=tid;state.tab='scenes';state.takesSignature=null;render();
    $('retry-scene').scrollIntoView({block:'center'});$('retry-scene').focus({preventScroll:true});
    notify((globalThis.studioEnglish?"The take prompt and settings are loaded. Make any changes and click Regenerate video. The current GPU will be used.":"Промпт и параметры дубля загружены. Измените нужное и нажмите «Перегенерировать видео». Используется текущая GPU."),false);
  });
}
function fullFilm(project, id=null) {
  const exports=project?.exports||[];
  const eligible=e=>e&&e.available!==false&&safeMedia(e.url)&&!e.source_take_id&&!String(e.id||'').startsWith('single-');
  return (id&&exports.find(e=>e.id===id&&eligible(e))) || (!id&&[...exports].reverse().find(e=>eligible(e)&&!e.stale)) || null;
}
function filmMatchesCurrent(project) {
  const scenes=project?.scenes||[], chosen=window.studioProcessing?.values()||project?.output_processing||{fps:24,rtx:false};
  return (project?.exports||[]).some(e=>{
    if(e.available===false||e.stale||!safeMedia(e.url)||!Array.isArray(e.take_ids)||e.take_ids.length!==scenes.length||!scenes.length)return false;
    if(!scenes.every((scene,i)=>scene.accepted_take_id&&scene.accepted_take_id===e.take_ids[i]))return false;
    const single=!!e.source_take_id||String(e.id||'').startsWith('single-');
    const fps=Number(e.fps|| (single?24:0));
    const job=project.jobs?.find(j=>j.id===e.id);
    const rtx=!!(job?.rtx_upscale||e.verification?.rtx);
    return fps===Number(chosen.fps||24)&&rtx===!!chosen.rtx;
  });
}
function completedFilm(before, after) {
  if(!before||before.id!==after?.id)return null;
  const prior=new Map((before.jobs||[]).map(j=>[j.id,j.status]));
  const jobs=after.jobs||[];
  for(const job of [...jobs].reverse()){
    if(!['export','continuous_video'].includes(job.kind)||job.status!=='completed'||prior.get(job.id)==='completed')continue;
    if(job.kind==='export'&&job.director_parent&&jobs.some(p=>p.id===job.director_parent&&p.kind==='continuous_video'))continue;
    const id=job.export_id||(job.kind==='continuous_video'?after.continuous_video?.export_id:job.id);
    const entry=fullFilm(after,id);if(entry)return entry;
  }
  return null;
}
function canShowFinishedFilm() {
  const active=document.activeElement;
  return ![...state.drafts.keys()].some(k=>k.startsWith(state.selected+':')) &&
    !window.studioEditing?.filmSource() && !(active&&active.matches('input, textarea, select, [contenteditable="true"]'));
}
function showFilmInPane() {
  requestAnimationFrame(()=>{
    if(state.tab!=='film')return;
    const pane=document.querySelector('.shell > main'),video=$('film-video');
    if(pane&&video&&!video.hidden){const box=pane.getBoundingClientRect(),frame=video.getBoundingClientRect();
      if(frame.top<box.top||frame.bottom>box.bottom)pane.scrollTop+=frame.top-box.top-16;}
  });
}
function openFinishedFilm(entry) {
  state.exportViewProject=state.selected;state.exportView=entry.url;state.exportSeam=null;state.tab='film';
  render();
  requestAnimationFrame(()=>{if(state.tab==='film'&&state.exportView===entry.url){const video=$('film-video');video.pause();try{video.currentTime=0;}catch{}showFilmInPane();}});
}
function renderFilm() {
  const scenes=state.project?.scenes || [], accepted=scenes.filter(s=>s.accepted_take_id);
  const sourceSeams=accepted.filter(s=>s.takes?.some(t=>t.id===s.accepted_take_id&&t.composite)).length;
  $('film-summary').textContent = scenes.length===1&&state.project?.export_url?(globalThis.studioEnglish?"The video is ready. Continue it or create another version.":"Видео готово. Его можно продолжить или создать другой вариант."):`${(globalThis.studioEnglish?"Accepted scenes: ":"Принятые сцены: ")}${accepted.length} / ${scenes.length}${(globalThis.studioEnglish?". Transitions between scenes: ":". Переходы между сценами: ")}${Math.max(0,scenes.length-1)}${(globalThis.studioEnglish?"; joins with source: ":"; стыки с исходником: ")}${sourceSeams}.`;
  const chipsSignature=JSON.stringify([state.selected,scenes.map(s=>[s.index,s.title,s.status,s.accepted_take_id])]);
  if(state.chipsSignature!==chipsSignature){state.chipsSignature=chipsSignature;$('film-scenes').replaceChildren();
  scenes.forEach(s => {const chip=document.createElement('button');chip.className='film-chip'+(s.accepted_take_id?' accepted':'');chip.textContent=`${String(s.index+1).padStart(2,'0')} · ${s.title || (globalThis.studioEnglish?"Scene":"Сцена")} · ${sceneLabel(s)}`;chip.onclick=()=>{state.scene=s.index;state.take=null;changeTab('scenes');};$('film-scenes').append(chip);});
  }
  if(state.exportViewProject!==state.selected){state.exportViewProject=state.selected;state.exportView=null;}
  const exports=state.project?.exports||[];
  const exportSig=JSON.stringify([state.selected,exports.map(e=>[e.id,e.url,e.fps,e.stale,e.available,e.take_ids]),scenes.map(s=>s.accepted_take_id)]);
  if(state.exportSignature!==exportSig){state.exportSignature=exportSig;$('export-version').replaceChildren();for(const e of exports){const o=document.createElement('option');o.value=e.url;const status=e.available===false?(globalThis.studioEnglish?" · file unavailable":" · файл недоступен"):isPreviousFilmVersion(state.project,e)?(globalThis.studioEnglish?" · previous version":" · предыдущая версия"):e.stale?(globalThis.studioEnglish?" · outdated":" · устарела"):'';o.textContent=`${(globalThis.studioEnglish?"Version ":"Версия ")}${exports.indexOf(e)+1} · ${e.fps?e.fps+(globalThis.studioEnglish?" fps":" кадр/с"):(globalThis.studioEnglish?"frame rate not saved":"частота кадров не сохранена")}${status}`;$('export-version').append(o);}}
  if(state.exportView&&!exports.some(e=>e.url===state.exportView))state.exportView=null;
  const raw=state.exportView||state.project?.export_url,url=safeMedia(raw),entry=exports.find(e=>e.url===raw),job=state.project?.jobs?.find(j=>j.id===entry?.id);
  $('export-version').value=raw||'';$('export-version').closest('label').hidden=exports.length<2;
  $('ready-film').hidden=!url;downloadFilm.hidden=!url||entry?.available===false;if(url)downloadFilm.href=url;else downloadFilm.removeAttribute('href');
  const versionStatus=entry?.available===false?(globalThis.studioEnglish?" · file unavailable":" · файл недоступен"):isPreviousFilmVersion(state.project,entry)?(globalThis.studioEnglish?" · previous film version":" · предыдущая версия фильма"):entry?.stale?(globalThis.studioEnglish?" · outdated":" · устарела"):'';
  $('ready-film-info').textContent=url?`${(globalThis.studioEnglish?"Finished file: ":"Готовый файл: ")}${entry?.fps?entry.fps+(globalThis.studioEnglish?" fps":" кадр/с"):(globalThis.studioEnglish?"frame rate not saved":"частота кадров не сохранена")} · ${Number.isFinite(entry?.verification?.duration)?entry.verification.duration+(globalThis.studioEnglish?" sec":" с"):(globalThis.studioEnglish?"duration not saved":"длительность не сохранена")}${job?.interpolation==='rife'?(globalThis.studioEnglish?" · enhanced smoothness":" · повышенная плавность"):''}${versionStatus}.`:'';
  if(url && state.exportSeam?.project===state.selected && state.exportSeam?.id===entry?.id)$('ready-film-info').textContent+=`${(globalThis.studioEnglish?" Join at ":" Стык на ")}${state.exportSeam.at.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU')}${(globalThis.studioEnglish?" sec.":" с.")}`;
  setVideo('film-video',window.studioEditing?.filmSource()||url);$('reveal-film').disabled=!entry||state.busy||!state.online;$('reveal-film').dataset.exportId=entry?.id||'';
  $('refine-film-face').disabled=!entry||!url||state.busy||!state.online;$('refine-film-face').dataset.exportId=entry?.id||'';
  if(entry?.face_refine)$('ready-film-info').textContent+=`${(globalThis.studioEnglish?" Face: processed ":" Лицо: обработано ")}${entry.face_refine.completed_segments}${(globalThis.studioEnglish?" of ":" из ")}${entry.face_refine.total_segments}${(globalThis.studioEnglish?" sections. Original audio is preserved.":" участков. Исходный звук сохранён.")}`;
}
function controls() {
  const p=state.project,s=sceneObject(),blocked=state.busy||!state.online;
  $('clone-project').hidden=!!p&&['audio','clip_edit','refmod'].includes(p.workspace);
  $('clone-project').disabled=blocked||!p;
  const sceneDirty=!!draft('scene'),planDirty=!!draft('plan'),ideaDirty=!!draft('idea');
  const previous=p?.scenes?.find(item=>item.index===state.scene-1);
  const previousReady=mediaMode()!=='standard'||s?.continuity==='none'||state.scene===0||!!previous?.accepted_take_id||!!previous?.takes?.some(t=>t.status==='completed'&&!t.stale);
  $('reconnect-job').disabled=state.busy||!state.online;
  jobAlternative.disabled=blocked;
  $('idea-form').querySelector('[type="submit"]').disabled=blocked;
  for(const id of ['generate-plan','save-plan']) $(id).disabled=blocked||!p;
  const anyDirty=[...state.drafts.keys()].some(k=>k.startsWith(state.selected+':'));
  const filmReady=!!p?.scenes?.length&&p.scenes.every(s=>s.takes?.some(t=>t.id===s.accepted_take_id&&t.status==='completed'&&!t.stale));
  $('approve-plan').disabled=blocked||!p||!$('plan-text').value.trim()||!p.scenes?.length;
  $('save-scene').disabled=blocked||!s;
  $('prepare-prompt').disabled=blocked||!s||!p?.plan?.trim()||!previousReady;
  $('rewrite-scene').disabled=blocked||!s||!$('continuity').value.trim()||!$('prompt').value.trim();
  $('plan-review').hidden=true;
  const needsPromptCheck=!!s&&s.prompt_state!=='ready';
  $('render-scene').disabled=blocked||!s||(!s.prompt?.trim()&&!p?.plan?.trim());
  $('retry-scene').disabled=blocked||!s;
  $('confirm-prompt').hidden=true;
  $('confirm-prompt').disabled=blocked||!p?.plan_approved||!previousReady||planDirty||ideaDirty;
  $('prompt-check-hint').hidden=true; // The shared action hint below presents this text once.
  $('prompt-check-hint').textContent=(globalThis.studioEnglish?"Create video will save changes and prepare the required prompt automatically.":"По «Создать видео» изменения сохранятся, а нужный промпт подготовится автоматически.");
  const attempted=s?.takes?.length||p?.jobs?.some(j=>j.kind==='render'&&j.scene_index===s?.index&&['failed','interrupted','cancelled'].includes(j.status));
  $('retry-scene').hidden=!s?.prompt?.trim()||!attempted;
  $('retry-scene').textContent=(globalThis.studioEnglish?"Regenerate video":"Перегенерировать видео");
  $('retry-scene').classList.remove('quiet');
  $('retry-scene').title=(globalThis.studioEnglish?"Save settings and start a new take with the current prompt, without the writer.":"Сохранить настройки и запустить новый дубль с текущим промптом. Без сценариста.");
  const take=s?.takes?.find(t=>t.id===state.take);
  const nativeReviewMissing=take?.config?.continuity==='extender'&&!safeMedia(take?.review_url);
  $('accept-take').disabled=blocked||!take||take.status!=='completed'||!safeMedia(take.video_url)||take.stale===true||nativeReviewMissing;
  $('accept-only').disabled=$('accept-take').disabled;
  $('refine-face').disabled=blocked||!take||take.status!=='completed'||!safeMedia(take.video_url);
  $('face-refine').disabled=blocked;
  const boundaryAction=$('open-take-boundary');
  if(boundaryAction){boundaryAction.hidden=!(state.scene>0&&take?.status==='completed');boundaryAction.disabled=blocked||!take;}
  const alreadyAccepted=!!take&&s?.accepted_take_id===take.id;
  $('accept-only').disabled=$('accept-only').disabled||alreadyAccepted;
  $('accept-only').textContent=(globalThis.studioEnglish?"Select for film":"Выбрать для фильма");
  $('accept-take').textContent=state.scene===(p?.scenes?.length||0)-1?(globalThis.studioEnglish?"Select and open film →":"Выбрать и открыть фильм →"):(globalThis.studioEnglish?"Select and create next scene →":"Выбрать и создать следующую сцену →");
  if(alreadyAccepted)$('accept-take').textContent=state.scene===(p?.scenes?.length||0)-1?(globalThis.studioEnglish?"Open film →":"Открыть фильм →"):(globalThis.studioEnglish?"Create next scene →":"Создать следующую сцену →");
  if(alreadyAccepted && (state.scene===(p?.scenes?.length||0)-1||p.scenes.find(next=>next.index===state.scene+1)?.accepted_take_id))$('accept-take').textContent=state.scene===(p.scenes.length-1)?(globalThis.studioEnglish?"Open film →":"Открыть фильм →"):(globalThis.studioEnglish?"Open next scene →":"Открыть следующую сцену →");
  $('reference-file').disabled=blocked||!p;
  $('idea-reference-file').disabled=blocked||!p;
  $('manual-scenes').disabled=state.busy||!p;
  $('export-fps').disabled=blocked||hasCompositeExport();$('export-interpolation').disabled=blocked||hasCompositeExport();
  describeExportSettings();
  window.studioShell.setPageBusy(state.busy);
  $('export-film').disabled=blocked||!filmReady;
  const assembled=filmMatchesCurrent(p)&&!anyDirty;
  const exportButton=$('export-film');
  exportButton.textContent=assembled?(globalThis.studioEnglish?"Reassemble film":"Пересобрать фильм"):(p?.exports?.length?(globalThis.studioEnglish?"Assemble new version":"Собрать новую версию"):(globalThis.studioEnglish?"Assemble film":"Собрать фильм"));
  exportButton.classList.toggle('primary',!assembled);
  if(assembled){if(exportButton.parentElement!==rebuildDetails)rebuildDetails.append(exportButton);}
  else if(exportButton.parentElement!==exportActions)exportActions.append(exportButton);
  rebuildDetails.hidden=!assembled;
  $('export-film').title=(globalThis.studioEnglish?"Uses RTX/RIFE from the RTX and RIFE panel.":"Использует RTX/RIFE из панели «RTX и RIFE».");
  const singleFilmReady=assembled||(p?.scenes?.length===1 && p.scenes[0].takes?.some(t=>isSingleTakeFilm(p,t)));
  $('film-action-hint').textContent=!p?(globalThis.studioEnglish?"Select a project.":"Выберите проект."):!state.online?(globalThis.studioEnglish?"Cannot reach the server. The completed local file may still be available.":"Нет связи с сервером. Готовый локальный файл может оставаться доступным."):hasActiveJob()?(globalThis.studioEnglish?"Wait for the current job to finish.":"Дождитесь завершения текущего задания."):singleFilmReady?(globalThis.studioEnglish?"The film is ready. Watch it or continue it.":"Фильм готов. Можно посмотреть его или продолжить."):anyDirty?(globalThis.studioEnglish?"Changes will be saved automatically before assembly.":"Правки сохранятся автоматически перед сборкой."):!p.scenes?.length?(globalThis.studioEnglish?"Prepare scenes first.":"Сначала подготовьте сцены."):!filmReady?(globalThis.studioEnglish?"Open unaccepted or outdated scenes and select a current take for each.":"Откройте непринятые или устаревшие сцены и выберите актуальный дубль каждой."):(globalThis.studioEnglish?"You can assemble from accepted takes. Unaccepted alternatives will not be included.":"Можно собирать из принятых дублей. Непринятые альтернативы в фильм не попадут.");
  $('scene-action-hint').textContent=!s?(globalThis.studioEnglish?"Select a scene first.":"Сначала выберите сцену."):!state.online?(globalThis.studioEnglish?"Cannot reach the server. Changes remain in this tab.":"Нет связи с сервером. Правки остаются в этой вкладке."):hasActiveJob()?(globalThis.studioEnglish?"A job is running. You can watch finished videos.":"Задание выполняется. Можно просматривать готовые видео."):ideaDirty||planDirty||!p.plan_approved?(globalThis.studioEnglish?"Create video will save changes and use the current script.":"По «Создать видео» сохраним правки и используем текущий сценарий."):!previousReady?(globalThis.studioEnglish?"First accept a take of the previous scene; it will provide continuation context.":"Сначала примите дубль предыдущей сцены — он станет контекстом продолжения."):!$('prompt').value.trim()?(globalThis.studioEnglish?"Create video will have the writer prepare a prompt and start one take.":"По «Создать видео» сценарист подготовит промпт и запустит один дубль."):sceneDirty?(globalThis.studioEnglish?"The current text and settings will be saved on launch.":"Текущий текст и параметры сохранятся при запуске."):(globalThis.studioEnglish?"The H3 prompt is ready; you can create a take.":"H3-промпт готов — можно создавать дубль.");
  if(s&&p?.plan_approved&&previousReady&&!blocked&&!ideaDirty&&!planDirty&&needsPromptCheck&&s.prompt?.trim())$('scene-action-hint').textContent=$('prompt-check-hint').textContent;
  const paused=s&&state.online&&window.studioPausedPreview?.(p.id,s.index);
  if(paused)$('scene-action-hint').textContent=window.studioPausedPreviewLabel(paused);
  $('new-project').disabled=state.busy;
  for(const form of ['idea-form','scene-form']) {
    $(form).inert=false;
    $(form).querySelectorAll('textarea,input:not([type=checkbox]):not([type=radio]):not([type=file]):not([type=range]),select').forEach(control=>{if(control.tagName==='SELECT')control.disabled=blocked;else control.readOnly=blocked;});
  }
  $('prompt').readOnly=blocked;
  $('plan-text').readOnly=state.busy;
  document.querySelectorAll('.steps button,#projects button,#test-projects button,#scenes button,#film-scenes button,#takes button').forEach(b=>{b.disabled=state.busy;});
  $('idea-hint').textContent=ideaDirty?(globalThis.studioEnglish?"Draft saved in this browser":"Черновик сохранён в этом браузере"):p?(globalThis.studioEnglish?"Saved on server":"Сохранено на сервере"):(globalThis.studioEnglish?"Click the button below to create a project":"Нажмите кнопку ниже, чтобы создать проект");
  $('save-plan').hidden=true;
  $('generate-plan').textContent=$('plan-text').value.trim()?(globalThis.studioEnglish?"New project with this script":"Новый проект с этим сценарием"):(globalThis.studioEnglish?"Create script from idea":"Создать сценарий по идее");
  $('generate-plan').title=$('plan-text').value.trim()?(globalThis.studioEnglish?"Creates a separate project; the current script, takes and film remain.":"Создаст отдельный проект; текущий сценарий, дубли и фильм останутся."):(globalThis.studioEnglish?"The writer will break the idea into scenes.":"Сценарист разобьёт идею на сцены.");
  $('save-scene').textContent=sceneDirty?(globalThis.studioEnglish?"Save settings draft •":"Сохранить черновик настроек •"):(globalThis.studioEnglish?"Save settings draft":"Сохранить черновик настроек");
  $('prepare-prompt').textContent=$('prompt').value.trim()?(globalThis.studioEnglish?"Prepare H3 prompt again":"Переподготовить H3-промпт"):(globalThis.studioEnglish?"Prepare H3 prompt":"Подготовить H3-промпт");
  $('conflict-panel').hidden=![...state.conflicts].some(k=>k.startsWith((state.selected||'new')+':'));
  mediaControls(blocked,anyDirty);
  globalThis.studioUX?.update();
  window.studioCharacters?.update();
  $('request-status').hidden=!state.busy;
  $('idea-form').setAttribute('aria-busy',String(state.busy));
  $('scene-form').setAttribute('aria-busy',String(state.busy));
}
function render() {
  const mediaNavigationKey=JSON.stringify([state.selected,state.tab,state.scene]);
  if(state.mediaNavigationKey!==mediaNavigationKey){state.mediaNavigationKey=mediaNavigationKey;pauseMedia();}
  // Keep the same chrome geometry on every stage; only cinema changes layout.
  document.body.classList.add('scene-view');
  navigation();
  for(const name of ['idea','plan','scenes','film']) { $(name==='scenes'?'scene-panel':name+'-panel').hidden=state.tab!==name;const step=document.querySelector(`[data-tab="${name}"]`);step.classList.toggle('active',state.tab===name);if(state.tab===name)step.setAttribute('aria-current','step');else step.removeAttribute('aria-current'); }
  $('project-title').textContent=state.project?.title || (globalThis.studioEnglish?"Every film starts with an idea.":"Каждый фильм начинается с идеи.");
  $('project-status').textContent=projectStatus(state.project);
  $('project-notice').textContent=state.project?.notice || '';
  $('project-notice').hidden=!state.project?.notice;
  fillForms();renderTakes();renderFilm();renderJob();controls();
  window.studioReview?.render();
}
// Preview decisions arrive independently of the project list poll. Refresh only
// the affected labels and controls, leaving unsaved fields and playback intact.
window.studioPreviewStatusChanged=()=>{
  state.navSignature=null;
  state.chipsSignature=null;
  navigation();
  $('project-status').textContent=projectStatus(state.project);
  globalThis.studioUX?.update();
};
function restoreSceneDrafts(project){
  const groups=new Map();
  for(const [key,d] of state.drafts){
    if(!key.startsWith(project.id+':scene:'))continue;
    const id=d.sceneId||d.values?.id;
    const scene=id?project.scenes?.find(s=>s.id===id):(d.revision===project.revision&&Number.isInteger(d.values?.index)&&key===project.id+':scene:'+d.values.index?project.scenes?.find(s=>s.index===d.values.index):null);
    if(!scene||d.needsReview){d.needsReview=true;d.reviewReason=globalThis.studioEnglish?'Scene cannot be identified uniquely':'Не удалось однозначно определить сцену';continue;}
    const group=groups.get(scene.id)||[];group.push([key,d,scene]);groups.set(scene.id,group);
  }
  for(const group of groups.values()){
    if(group.length>1){for(const [,d] of group){d.needsReview=true;d.reviewReason=globalThis.studioEnglish?'Multiple drafts for the same scene':'Несколько черновиков одной сцены';}continue;}
    const [key,d,scene]=group[0],newKey=project.id+':scene:'+scene.id;
    d.sceneId=scene.id;d.projectId=project.id;d.values={...d.values,index:scene.index,id:scene.id};
    if(key!==newKey){state.drafts.delete(key);state.drafts.set(newKey,d);}
  }
  try{localStorage.setItem('minimax:editable-drafts',JSON.stringify([...state.drafts]));}catch{}
}
async function selectProject(id) {
  if(state.busy)return; const previous=state.selected;
  window.studioCharacters?.clearPending();
  state.epoch++;state.selected=id;state.busy=true;controls();
  try {const p=await api(apiPath());state.project=p;restoreSceneDrafts(p);state.scene=p.scenes?.find(s=>s.status!=='accepted')?.index ?? 0;state.take=null;state.tab=fullFilm(p)&&canShowFinishedFilm()?'film':p.plan_approved?'scenes':p.plan?'plan':'idea';state.restoreChecked=true;try{localStorage.setItem('minimax:last-project',p.id);}catch{}}
  catch(error){state.selected=previous;notify(error.message);}finally{state.busy=false;render();if(state.tab==='film')showFilmInPane();}
}
function resetProjectDraft(){state.restoreChecked=true;try{localStorage.removeItem('minimax:last-project');}catch{}state.epoch++;state.selected=null;state.project=null;state.scene=0;state.take=null;state.tab='idea';state.newProjectMode='standard';state.newFaceRefine=true;}
let newProjectRequestId=null;try{newProjectRequestId=localStorage.getItem('minimax:new-project-request');}catch{}
async function createBlankProject(){
  // A timeout can hide a successful write. Retry that id until we get an
  // authoritative answer, then retire a closed receipt without restoring trash.
  for(let attempt=0;attempt<2;attempt++){
    newProjectRequestId ||= crypto.randomUUID();
    const id=newProjectRequestId;
    try{localStorage.setItem('minimax:new-project-request',id);}catch{}
    let project;
    try{
      project=await api('/api/projects','POST',{scene_count:1,duration:8,request_id:id});
    }catch(error){
      if(error.status!==409||error.code!=='create_request_closed')throw error;
      if(attempt)throw error;
    }
    newProjectRequestId=null;
    try{if(localStorage.getItem('minimax:new-project-request')===id)localStorage.removeItem('minimax:new-project-request');}catch{}
    if(project)return project;
  }
}
$('new-project').onclick=()=>mutation(async()=>{
  try { await window.studioSave?.flush(); } catch(error) { notify(error.message); }
  if(!state.selected&&(draft('idea')||window.studioNewMedia?.hasFiles())){
    const previous=await api('/api/projects','POST',readIdea());state.drafts.delete(draftKey('idea'));state.project=previous;state.selected=previous.id;
    await window.studioCharacters?.applyPending();await window.studioSceneLora?.applyPending?.();await window.studioNewMedia?.attachPending();
  }
  const p=await createBlankProject();

  resetProjectDraft();window.studioCharacters?.clearPending();window.studioSceneLora?.resetPending?.();state.project=p;state.selected=p.id;window.studioDuration?.adopt(8);state.projects=(await api('/api/projects')).projects;
  try{localStorage.setItem('minimax:last-project',p.id);}catch{}
  requestAnimationFrame(()=>$('idea').focus());
},{skipSave:true});
async function mutation(task, {skipSave=false}={}) {
  if(state.busy)return;state.epoch++;state.busy=true;controls();
  try {if(!skipSave)await window.studioSave?.flush();await task();}catch(error){notify(error.message);}finally{state.busy=false;render();}
}
const cloneButton=document.createElement('button');
cloneButton.id='clone-project';cloneButton.type='button';
cloneButton.textContent=globalThis.studioEnglish?'Create copy':'Создать копию';
document.querySelector('.studio-page-actions').prepend(cloneButton);
const cloneDialog=document.createElement('dialog');cloneDialog.id='clone-dialog';
cloneDialog.innerHTML=globalThis.studioEnglish
  ? '<form method="dialog"><h2>Create a copy</h2><p class="muted">The script, prompts, settings and assigned materials are copied. Takes and exports stay in the original.</p><label>Title<input name="title" maxlength="120" required></label><label>Resolution, MP <input name="resolution" type="number" min="0.01" step="any" placeholder="Keep original"></label><label>Steps <input name="steps" type="number" min="1" max="10000" step="1" placeholder="Keep each scene’s setting"></label><div class="button-row"><button value="cancel" type="button">Cancel</button><button type="submit" class="primary">Create copy</button></div></form>'
  : '<form method="dialog"><h2>Создать копию</h2><p class="muted">Сценарий, промпты, настройки и назначенные материалы сохранятся. Дубли и готовые видео останутся в исходном проекте.</p><label>Название<input name="title" maxlength="120" required></label><label>Разрешение, Мп <input name="resolution" type="number" min="0.01" step="any" placeholder="Сохранить исходное"></label><label>Шаги <input name="steps" type="number" min="1" max="10000" step="1" placeholder="Сохранить для каждой сцены"></label><div class="button-row"><button value="cancel" type="button">Отмена</button><button type="submit" class="primary">Создать копию</button></div></form>';
cloneDialog.querySelector('[name=resolution]').min='0';
const cloneForm=cloneDialog.querySelector('form'),cloneGrid=document.createElement('div');cloneGrid.className='clone-grid';
cloneForm.querySelector('[name=resolution]').closest('label').before(cloneGrid);
cloneGrid.append(cloneForm.querySelector('[name=resolution]').closest('label'),cloneForm.querySelector('[name=steps]').closest('label'));
const cloneAspect=document.createElement('label');cloneAspect.textContent=globalThis.studioEnglish?'Frame format':'Формат кадра';
const cloneAspectInput=document.createElement('input');cloneAspectInput.name='aspect';cloneAspectInput.placeholder='16:9';cloneAspectInput.setAttribute('list','clone-aspect-options');cloneAspect.append(cloneAspectInput);
const cloneAspectOptions=document.createElement('datalist');cloneAspectOptions.id='clone-aspect-options';cloneAspectOptions.innerHTML='<option value="16:9"><option value="9:16"><option value="1:1">';cloneAspect.append(cloneAspectOptions);
const cloneSettings=document.createElement('p');cloneSettings.className='muted';
const cloneGeometry=document.createElement('p');cloneGeometry.className='muted';cloneGeometry.hidden=true;cloneGeometry.textContent=globalThis.studioEnglish?'Fit or crop incompatible frames before generation. Originals stay intact.':'Несовместимые кадры перед генерацией впишите или обрежьте. Исходники сохранятся.';
cloneGrid.before(cloneSettings,cloneAspect,cloneGeometry);
document.body.append(cloneDialog);
cloneDialog.querySelector('[value="cancel"]').onclick=()=>cloneDialog.close();
let cloneRequestId=null;
cloneDialog.querySelector('form').addEventListener('input',()=>{cloneRequestId=null;});
cloneAspectInput.addEventListener('input',()=>{cloneGeometry.hidden=!cloneAspectInput.value.trim()||cloneAspectInput.value.trim()===cloneAspectInput.placeholder;});
cloneButton.onclick=async()=>{if(!state.project)return;cloneRequestId=null;const form=cloneDialog.querySelector('form'),pid=state.selected;form.elements.title.value=(state.project.title+(globalThis.studioEnglish?' — copy':' — копия')).slice(0,120);form.elements.aspect.value='';form.elements.aspect.placeholder=state.project.aspect_ratio;form.elements.resolution.value='';form.elements.steps.value='';cloneGeometry.hidden=true;cloneSettings.textContent=globalThis.studioEnglish?'Checking current settings…':'Проверяем текущие параметры…';cloneDialog.showModal();form.elements.title.focus();try{const review=await api('/api/projects/'+encodeURIComponent(pid)+'/generation-review');if(!cloneDialog.open||pid!==state.selected)return;const groups=new Map();for(const row of review.scenes){const k=(row.resolution_mp??0.6)+' Мп / '+(row.steps??'?')+(globalThis.studioEnglish?' steps':' шагов');groups.set(k,(groups.get(k)||0)+1);}cloneSettings.textContent=(globalThis.studioEnglish?'Current: ':'Сейчас: ')+state.project.aspect_ratio+' · '+[...groups].map(([k,n])=>k+(n>1?' × '+n:'')).join('; ');}catch(error){cloneSettings.textContent=(globalThis.studioEnglish?'Could not read settings: ':'Не удалось прочитать параметры: ')+error.message;}};
cloneDialog.querySelector('form').onsubmit=event=>{
  event.preventDefault();const form=event.currentTarget;if(!form.reportValidity())return;
  const source=state.selected, data={title:form.elements.title.value};
  if(form.elements.resolution.value)data.resolution_mp=Number(form.elements.resolution.value);
  if(form.elements.aspect.value.trim())data.aspect_ratio=form.elements.aspect.value.trim();
  if(form.elements.steps.value)data.steps=Number(form.elements.steps.value);
  mutation(async()=>{
    if(source!==state.selected)throw new Error(globalThis.studioEnglish?'The selected project changed.':'Выбран другой проект.');
    cloneRequestId ||= crypto.randomUUID();
    const result=await api(apiPath()+'/clone','POST',{revision:state.project.revision,...data,request_id:cloneRequestId});
    state.selected=result.project_id;state.project=await api(apiPath());state.scene=0;state.take=null;
    state.tab=state.project.plan?'plan':'idea';state.projects=(await api('/api/projects')).projects;
    try{localStorage.setItem('minimax:last-project',state.selected);}catch{}
    cloneDialog.close();notify(globalThis.studioEnglish?'Copy created and opened.':'Копия создана и открыта.',false);
  });
};
function isRevisionConflict(error){return error.status===409&&/^Проект изменился[.!]/.test(error.message);}
async function save(kind) {
  const key=draftKey(kind), d=draft(kind),pid=state.selected;
  if(!d)return;
  if(state.conflicts.has(key))throw new Error((globalThis.studioEnglish?"Resolve the version conflict above the workspace first.":"Сначала разрешите конфликт версий над рабочей областью."));
  if(kind==='scene'){
    const current=await api(apiPath()),scene=current.scenes?.find(s=>s.id===(d.sceneId||d.values?.id));
    if(!scene||d.needsReview){d.needsReview=true;try{localStorage.setItem('minimax:editable-drafts',JSON.stringify([...state.drafts]));}catch{}throw Error(globalThis.studioEnglish?'Review the draft and select its scene.':'Разберите черновик и выберите его сцену.');}
    d.values={...d.values,id:scene.id,index:scene.index};
  }
  const body={revision:d.revision,...(kind==='scene'?{scenes:[d.values]}:d.values)};
  try {
    const result=await api('/api/projects/'+encodeURIComponent(pid),'PUT',body);if(state.selected===pid)state.project=result;
    if(state.drafts.get(key)===d)state.drafts.delete(key);
    for(const [k,edit] of state.drafts)if(k.startsWith(pid+':')&&edit.revision===d.revision&&!state.conflicts.has(k))edit.revision=result.revision;
    try{localStorage.setItem('minimax:editable-drafts',JSON.stringify([...state.drafts]));}catch{}
  }
  catch(error){if(isRevisionConflict(error)){state.conflicts.add(key);throw new Error((globalThis.studioEnglish?"The project changed on the server. Your text is saved in this tab. Compare versions and choose an action above the workspace.":"Проект изменился на сервере. Ваш текст сохранён в этой вкладке. Сравните версии и выберите действие над рабочей областью."));}throw error;}
}
async function projectPost(suffix,body={},kind) {
  const projectPath=apiPath();
  const base=kind?draft(kind):null;
  if(kind&&state.conflicts.has(draftKey(kind)))throw new Error((globalThis.studioEnglish?"Resolve the version conflict first.":"Сначала разрешите конфликт версий."));
  let result;
  try{result=await api(projectPath+suffix,'POST',{revision:base?.revision ?? state.project.revision,...body});}
  catch(error){
    if(isRevisionConflict(error)&&kind)state.conflicts.add(draftKey(kind));
    const alternative=error.alternative;
    if(!(alternative?.fallback_take_id||alternative?.fallback_parent_take_id)||!suffix.endsWith('/render')||apiPath()!==projectPath)throw error;
    if(alternative.project_id&&alternative.project_id!==state.project?.id)throw error;
    if(alternative.scene_index!=null&&suffix!==`/scenes/${alternative.scene_index}/render`)throw error;
    const question=body.preview===true?fallbackLabel({...alternative,preview:true})+'?':(globalThis.studioEnglish?'Start this take?':'Запустить этот дубль?');
    if(!window.confirm(error.message+'\n\n'+alternative.description+'\n\n'+question))throw error;
    result=await api(projectPath+suffix,'POST',{revision:state.project.revision,...fallbackFields(alternative,body.preview)});
  }
  if(result.id && Array.isArray(result.scenes))state.project=result;
  else state.project=await api(apiPath());
  return result;
}
function changedIdea() {const p=state.project,timing=window.studioDuration?.values();return !!p&&($('idea').value.trim()!==p.idea?.trim()||(timing&&timing.duration_mode!==(p.duration_mode||'scenes'))||(timing?.duration_mode==='total'&&timing.total_duration!==p.total_duration));}
function hasFinishedVideo() {return !!state.project?.scenes?.some(s=>s.takes?.some(t=>t.status==='completed'));}
async function ensureContinuousBranch(seconds){
  const method=window.studioDuration?.method(),source=state.selected,branch=await api(apiPath()+'/continuous-video/branch','POST',{revision:state.project.revision});
  if(branch.project_id&&branch.project_id!==source){
    const edits=[...state.drafts].filter(([key])=>key.startsWith(source+':'));
    state.selected=branch.project_id;state.project=await api(apiPath());state.scene=0;state.take=null;
    for(const [key,d] of edits){state.drafts.delete(key);state.drafts.set(branch.project_id+key.slice(source.length),{...d,revision:state.project.revision});state.conflicts.delete(key);}
    window.studioDuration?.adopt(seconds,method);state.projects=(await api('/api/projects')).projects;
    try{localStorage.setItem('minimax:last-project',state.selected);}catch{}
  }
}
async function submitContinuous(seconds, resume=false, method=window.studioDuration?.method()||'guides'){
  await window.studioGeneration?.ensure();
  if(!$('quick-steps').reportValidity() || window.studioSeed&&!window.studioSeed.valid())return;
  if(!resume){
    if(!state.selected){const values=readIdea();const mode=state.newProjectMode||'standard';const p=await api('/api/projects','POST',values);state.drafts.delete(draftKey('idea'));state.project=p;state.selected=p.id;state.scene=0;state.take=null;state.restoreChecked=true;if(mode==='keyframes')state.project=await api(apiPath(),'PUT',{revision:p.revision,scenes:[{index:0,generation_mode:mode}]});}
    else {
      remember('idea');
      await ensureContinuousBranch(seconds);
      await save('idea');await save('scene');
    }
    await window.studioCharacters?.applyPending();await window.studioSceneLora?.applyPending?.();await window.studioNewMedia?.attachPending();
    await window.studioSave?.flush();
    await window.localWriter?.ensure();
  }
  const result=await projectPost('/continuous-video',{total_duration:seconds,...(resume?{resume:true}:{})});
  if(document.activeElement&&$('idea-form').contains(document.activeElement))document.activeElement.blur();
  if(result.project_id && result.project_id!==state.selected){state.selected=result.project_id;state.project=await api(apiPath());state.scene=0;state.take=null;}
  window.studioDuration?.adopt(seconds,method);state.projects=(await api('/api/projects')).projects;state.tab='idea';try{localStorage.setItem('minimax:last-project',state.selected);}catch{}
}
async function submitIdea(options={}){
  if(!options.manual&&window.studioDuration?.continuous()){if(options.preview)throw Error(globalThis.studioEnglish?'Preview is not available for continuous video yet.':'Превью для непрерывного видео пока недоступно.');return submitContinuous(window.studioDuration.seconds());}
  await window.studioGeneration?.ensure();
  if(!$('quick-steps').reportValidity())return;
  if(window.studioSeed&&!window.studioSeed.valid())return;
  const values=readIdea(),changed=changedIdea(),quick=values.scene_count===1&&mediaMode()==='standard';
  if(options.preview&&!quick)throw Error(globalThis.studioEnglish?'Preview is available for a single scene.':'Превью доступно для одной сцены.');
  if(options.preview&&hasLongMotionPreviewInput())throw Error(globalThis.studioEnglish?'Preview is not available for long motion yet.':'Превью для длинного движения пока недоступно.');
  await window.localWriter?.ensure();
  if(state.selected&&changed&&hasFinishedVideo()){
    const oldKey=draftKey('idea');
    const result=await api(apiPath()+'/fresh-plan','POST',{...values,revision:state.project.revision,auto_render:quick,...(options.preview?{preview:true}:{})});
    state.drafts.delete(oldKey);state.selected=result.project_id;state.project=await api(apiPath());state.scene=0;state.take=null;
    state.tab=quick?'scenes':'plan';localStorage.setItem('minimax:last-project',state.selected);state.projects=(await api('/api/projects')).projects;return;
  }
  if(state.selected){remember('idea',changed?{...values,plan:'',story_bible:''}:values);await save('idea');await save('scene');}
  else {const mode=state.newProjectMode==='references'?'standard':state.newProjectMode||'standard';if(mode!=='standard')values.scene_count=1;const p=await api('/api/projects','POST',values);state.drafts.delete(draftKey('idea'));state.project=p;state.selected=p.id;state.scene=0;state.take=null;state.restoreChecked=true;state.projects=(await api('/api/projects')).projects;
    if(mode!=='standard'){state.project=await api(apiPath(),'PUT',{revision:p.revision,scenes:[{index:0,generation_mode:mode}]});state.tab='idea';return;}}
  await window.studioCharacters?.applyPending();await window.studioSceneLora?.applyPending?.();
  state.tab=quick?'scenes':'plan';
  if(changed||!state.project.plan?.trim())await projectPost('/plan',quick?{auto_render:true,...(options.preview?{preview:true}:{})}:{});
  else if(quick)await renderScene(options.preview?{preview:true}:{});
}
$('idea-form').onsubmit=e=>{e.preventDefault();mutation(()=>submitIdea({preview:e.submitter?.id==='idea-preview'}),{skipSave:true});};
$('save-plan').onclick=()=>mutation(async()=>{remember('plan');await save('plan');});
$('generate-plan').onclick=()=>mutation(async()=>{
  const attempts=state.project?.scenes?.flatMap(s=>s.takes)||[],failedOnly=attempts.length&&attempts.every(t=>['failed','cancelled','interrupted'].includes(t.status))&&!state.project.scenes.some(s=>s.accepted_take_id);
  if(failedOnly||(!state.project?.plan?.trim()&&!attempts.length)){await save('idea');await save('plan');await projectPost('/plan');return;}
  const result=await api(apiPath()+'/fresh-plan','POST',{revision:state.project.revision,idea:state.project.idea});state.selected=result.project_id;state.project=await api(apiPath());state.scene=0;state.take=null;state.tab='plan';localStorage.setItem('minimax:last-project',state.selected);state.projects=(await api('/api/projects')).projects;
});
$('approve-plan').onclick=()=>mutation(async()=>{await approveCurrentPlan();const next=state.project.scenes.find(s=>!s.accepted_take_id);if(next){state.scene=next.index;state.take=null;}state.tab='scenes';fillForms();await renderScene();});
$('save-scene').onclick=()=>mutation(async()=>{remember('scene');await save('scene');});
const confirmPrompt=document.createElement('button');confirmPrompt.id='confirm-prompt';confirmPrompt.type='button';confirmPrompt.textContent=(globalThis.studioEnglish?"Prompt reviewed for this scene — confirm":"Промпт проверен для этой сцены — подтвердить");confirmPrompt.title=(globalThis.studioEnglish?"Confirm the current prompt for this scene without starting video":"Подтвердить текущий промпт для этой сцены без запуска видео");confirmPrompt.hidden=true;$('prepare-prompt').after(confirmPrompt);
const promptCheckHint=document.createElement('p');promptCheckHint.id='prompt-check-hint';promptCheckHint.className='muted';promptCheckHint.hidden=true;confirmPrompt.after(promptCheckHint);
confirmPrompt.onclick=()=>mutation(async()=>{if(!$('scene-form').reportValidity())return;remember('scene',{...readScene(),confirm_prompt:true});await save('scene');});
$('prepare-prompt').onclick=()=>mutation(async()=>{const feedback=$('continuity').value,take=sceneObject()?.takes?.find(t=>t.id===state.take&&t.status==='completed');remember('scene');await save('scene');await approveCurrentPlan();await projectPost(`/scenes/${state.scene}/prepare-prompt`,{...(feedback.trim()?{feedback}:{}),...(take?{take_id:take.id}:{})});});
$('prepare-prompt').title=(globalThis.studioEnglish?"The writer will prepare the scene prompt without starting video":"Сценарист подготовит промпт сцены без запуска видео");
$('save-scene').title=(globalThis.studioEnglish?"Save changes to the prompt and scene settings":"Сохранить изменения промпта и настроек сцены");
$('render-scene').title=(globalThis.studioEnglish?"Create a take; if the prompt is not ready, the writer will prepare it first":"Создать дубль; если промпт не готов, сценарист сначала его подготовит");
$('accept-take').title=(globalThis.studioEnglish?"Select a take for the film and continue":"Выбрать дубль для фильма и перейти дальше");
$('cancel-job').title=(globalThis.studioEnglish?"Request cancellation of your job":"Отправить запрос на остановку своего задания");
$('export-film').title=(globalThis.studioEnglish?"Assemble the film from selected scene takes":"Собрать фильм из выбранных дублей сцен");
async function approveCurrentPlan(){if(!state.project.plan_approved)await projectPost('/approve-plan');}
function feedbackPending(){const scene=sceneObject(),text=$('continuity').value;return !!text.trim()&&(scene?.feedback_pending===true||text!==(scene?.continuity_guide||''));}
async function rewriteSceneWithFeedback(auto_render,options={}){const feedback=$('continuity').value;if(!feedback.trim())throw new Error((globalThis.studioEnglish?"Describe what to correct.":"Напишите, что исправить."));const scene=state.scene,selected=state.selected,take=sceneObject()?.takes?.find(t=>t.id===state.take&&t.status==='completed');remember('scene');await save('scene');if(selected!==state.selected||scene!==state.scene)throw new Error((globalThis.studioEnglish?"The selected scene changed. Start the action for the current scene.":"Выбор сцены изменился. Запустите действие для текущей сцены."));await projectPost(`/scenes/${scene}/rewrite`,{feedback,...(take?{take_id:take.id}:{}),auto_render,...(options.preview?{preview:true}:{})});}
function hasLongMotionPreviewInput(){if(state.project&&mediaMode()!=='standard')return false;const id=sceneObject()?.id;return (state.project?.references||[]).some(a=>a.kind==='video'&&a.video_reference?.long_motion===true&&(!a.motion_scene_id||a.motion_scene_id===id)&&(!a.reference_scene_id||a.reference_scene_id===id));}
async function renderScene(options={}) {if(options.preview&&hasLongMotionPreviewInput())throw Error(globalThis.studioEnglish?'Preview is not available for long motion yet.':'Превью для длинного движения пока недоступно.');if(window.studioSeed&&!window.studioSeed.valid())return;await window.studioGeneration?.ensure();if(!$('scene-form').reportValidity()||!$('quick-steps').reportValidity())return;if(missingMedia())throw new Error(missingMedia());if(feedbackPending()){await rewriteSceneWithFeedback(true,options);return;}const selected=state.selected,scene=state.scene;remember('scene');const manual=!!$('prompt').value.trim();if(manual)remember('scene',{...readScene(),confirm_prompt:true});await save('scene');if(selected!==state.selected||scene!==state.scene)throw new Error((globalThis.studioEnglish?"The selected scene changed. Start the action for the current scene.":"Выбор сцены изменился. Запустите действие для текущей сцены."));if(!manual)await approveCurrentPlan();const {index,title,...values}=readScene();if(mediaMode()==='standard'&&state.scene>0&&values.continuity!=='none'&&Math.ceil((Math.ceil(sceneObject().duration*24)+values.context_frames-5)/17)*17+5>362)throw new Error((globalThis.studioEnglish?"15 seconds with previous-scene context exceeds the 362-frame limit. Reduce duration or choose No context.":"15 секунд с контекстом предыдущей сцены превышают лимит 362 кадра. Уменьшите длительность или выберите «Без контекста»."));if(!manual){await projectPost(`/scenes/${scene}/prepare-prompt`,{auto_render:true,...(options.preview?{preview:true}:{})});return;}await projectPost(`/scenes/${scene}/render`,options.preview?{...values,preview:true}:values);state.drafts.delete(draftKey('scene'));}
$('scene-form').onsubmit=e=>{e.preventDefault();mutation(renderScene);};
$('retry-scene').onclick=()=>mutation(()=>rerenderScene(false));
async function rerenderScene(random){
  if(!$('scene-form').reportValidity())return;
  if(!$('prompt').value.trim())throw new Error((globalThis.studioEnglish?"The prompt is empty. Enter text or click Prepare prompt.":"Промпт пуст. Введите текст или нажмите «Подготовить промпт»."));
  await window.studioGeneration?.ensure();
  remember('scene',{...readScene(),confirm_prompt:true});await save('scene');
  await projectPost(`/scenes/${state.scene}/${random?'reroll':'rerender'}`,{approve_plan:false});
  notify((globalThis.studioEnglish?"A new take is queued. The prompt is saved; the writer is not called.":"Новый дубль поставлен в очередь. Промпт сохранён, сценарист не вызывается."),false);
}
$('accept-take').onclick=()=>{return mutation(async()=>{const s=sceneObject(),nextBefore=state.project.scenes.find(s=>s.index===state.scene+1);if(!(s?.accepted_take_id===state.take && (!nextBefore||nextBefore.accepted_take_id)))await projectPost(`/scenes/${state.scene}/accept`,{take_id:state.take,continue:true});const next=state.project.scenes.find(s=>s.index===state.scene+1);if(next){state.scene=next.index;state.take=null;}else state.tab='film';});};
$('cancel-job').onclick=()=>mutation(async()=>{await api('/api/jobs/'+encodeURIComponent($('cancel-job').dataset.job)+'/cancel','POST',{});state.project=await api(apiPath());});
const reconnectButton=document.createElement('button');reconnectButton.id='reconnect-job';reconnectButton.type='button';reconnectButton.textContent=(globalThis.studioEnglish?"Check job":"Проверить задание");reconnectButton.hidden=true;reconnectButton.title=(globalThis.studioEnglish?"Reconnect to the submitted job without regenerating":"Подхватить уже отправленное задание без повторной генерации");$('cancel-job').after(reconnectButton);
reconnectButton.onclick=()=>mutation(async()=>{const job=state.project?.jobs?.find(j=>j.id===reconnectButton.dataset.job);if(!job||!['interrupted','failed','cancelled'].includes(job.status)||!(job.submitted===true||(job.kind==='render'&&job.engine_prompt_completed===true))||!['render','export'].includes(job.kind))throw new Error((globalThis.studioEnglish?"The job state changed. Wait for the project to refresh.":"Состояние задания изменилось. Дождитесь обновления проекта."));await api('/api/jobs/'+encodeURIComponent(job.id)+'/reconnect','POST',{});state.project=await api(apiPath());});
$('export-film').onclick=()=>mutation(async()=>{const chosen=window.studioProcessing?.values()||{fps:Number($('export-fps').value)};await projectPost('/export',{...chosen,interpolation:chosen.fps>24?'rife':'none'});});
const exportControls=document.createElement('div');exportControls.className='export-options';
exportControls.innerHTML=("<div class=\"form-grid\"><label>"+(globalThis.studioEnglish?"Frame rate":"Частота кадров")+"<select id=\"export-fps\"><option>24</option><option>48</option><option>60</option><option>72</option><option>96</option></select></label><label>"+(globalThis.studioEnglish?"Interpolation":"Интерполяция")+"<select id=\"export-interpolation\"><option value=\"none\">"+(globalThis.studioEnglish?"No interpolation":"Без интерполяции")+"</option><option value=\"rife\">"+(globalThis.studioEnglish?"RIFE · smooth motion":"RIFE · плавное движение")+"</option></select></label></div><p class=\"muted\">"+(globalThis.studioEnglish?"RIFE creates intermediate frames. To obtain 60 fps from 24 fps, it first makes 72 fps with RIFE and then 60 fps, without speeding up video or audio. Without interpolation, no new phases of motion are created.":"RIFE создаёт промежуточные кадры. Для 60 fps из 24 fps: сначала 72 fps через RIFE, затем 60 fps — без ускорения видео и звука. Без интерполяции новые фазы движения не создаются.")+"</p>");
$('film-video').before(exportControls);
const assemblyHeading=document.createElement('h3');assemblyHeading.textContent=(globalThis.studioEnglish?"New assembly settings":"Настройки новой сборки");assemblyHeading.className='assembly-heading';exportControls.prepend(assemblyHeading);
const exportActions=$('export-film').parentElement;$('film-video').before(exportActions);
const rebuildDetails=document.createElement('details');rebuildDetails.id='rebuild-film-options';rebuildDetails.innerHTML=("<summary>"+(globalThis.studioEnglish?"Additional actions":"Дополнительные действия")+"</summary>");rebuildDetails.hidden=true;exportActions.after(rebuildDetails);
const filmHint=document.createElement('p');filmHint.id='film-action-hint';filmHint.className='muted';exportActions.after(filmHint);
const checkBoundary=document.createElement('button');checkBoundary.type='button';checkBoundary.textContent=(globalThis.studioEnglish?"View transitions between scenes":"Посмотреть переходы между сценами");checkBoundary.title=(globalThis.studioEnglish?"Manually review the end of one scene and the start of the next. No automatic quality assessment runs.":"Ручной просмотр конца одной сцены и начала следующей. Автоматическая оценка качества не запускается.");checkBoundary.onclick=()=>{if((state.project?.scenes?.length||0)<2){const s=sceneObject(),t=s?.takes?.find(t=>t.id===s.accepted_take_id&&t.composite);if(t){state.take=t.id;changeTab('scenes');setTimeout(()=>{seekComposite(2);$('composite-review').scrollIntoView({block:'center',behavior:'smooth'});},100);}else notify((globalThis.studioEnglish?"The project has one scene, so there are no scene transitions yet. For intro/outro, use the join preview in the scene player.":"В проекте одна сцена — переходов между сценами пока нет. Для интро/аутро используйте просмотр стыка в плеере сцены."),false);return;}window.studioReview?.openBoundary();};exportActions.prepend(checkBoundary);
const readyFilm=document.createElement('section');readyFilm.id='ready-film';readyFilm.hidden=true;readyFilm.innerHTML=("<div class=\"ready-film-heading\"><h3>"+(globalThis.studioEnglish?"Finished film":"Готовый фильм")+"</h3><button type=\"button\" id=\"reveal-film\">"+(globalThis.studioEnglish?"Show file in folder":"Показать файл в папке")+"</button></div><label>"+(globalThis.studioEnglish?"File version":"Версия файла")+"<select id=\"export-version\"></select></label><p id=\"ready-film-info\" class=\"muted\"></p>");$('film-video').before(readyFilm);const downloadFilm=$('download-film');downloadFilm.textContent=(globalThis.studioEnglish?"Download film":"Скачать фильм");readyFilm.append(downloadFilm);
$('reveal-film').onclick=()=>mutation(()=>api('/api/results/reveal-export','POST',{project_id:state.selected,export_id:$('reveal-film').dataset.exportId}));
const filmFaceButton=document.createElement('button');filmFaceButton.type='button';filmFaceButton.id='refine-film-face';filmFaceButton.textContent=(globalThis.studioEnglish?"Restore face":"Восстановить лицо");filmFaceButton.title=(globalThis.studioEnglish?"A separate version of the full film. Video frames provide the face reference; the original film and audio are preserved.":"Отдельная версия всего фильма. Образец лица — кадры видео; исходный фильм и звук сохранятся.");$('ready-film').querySelector('.ready-film-heading').append(filmFaceButton);
filmFaceButton.onclick=()=>mutation(async()=>{const exportId=filmFaceButton.dataset.exportId;await projectPost(`/exports/${exportId}/refine-face`);notify((globalThis.studioEnglish?"Restoring the face throughout the film in a separate version. Scenes are not regenerated; the original audio is preserved.":"Восстанавливаем лицо во всём фильме отдельной версией. Сцены не генерируются заново; исходный звук сохранится."),false);});
$('export-version').onchange=()=>{state.exportView=$('export-version').value;renderFilm();};
const exportHint=document.createElement('p');exportHint.id='export-settings-hint';exportHint.className='muted';exportControls.append(exportHint);
function hasCompositeExport(){return (state.project?.scenes||[]).some(s=>(s.takes||[]).some(t=>t.id===s.accepted_take_id&&!!t.composite));}
function describeExportSettings(){const composite=hasCompositeExport(),rife=state.status?.rife;for(const option of $('export-fps').options)option.disabled=Number(option.value)>24&&(composite||!rife?.available);if(composite||!rife?.available)$('export-fps').value='24';const fps=Number($('export-fps').value);if(fps===24){$('export-interpolation').value='none';}$('export-interpolation').querySelector('[value="rife"]').disabled=composite||fps===24||!rife?.available;$('export-settings-hint').textContent=!rife?.available?(rife?.message||(globalThis.studioEnglish?"Checking RIFE availability; 24 fps is available.":"Проверяем наличие RIFE; доступно 24 fps.")):composite?(globalThis.studioEnglish?"The film contains source video with an added beginning or ending. Only 24 fps without RIFE is currently supported; interpolation for composite videos is not yet available.":"В фильме есть исходное видео с добавленным началом или концом. Сейчас поддерживается сборка только 24 fps без RIFE; интерполяция составных роликов пока недоступна."):fps===24?(globalThis.studioEnglish?"New assembly: original 24 fps, no interpolation.":"Новая сборка: исходные 24 fps, без интерполяции."):$('export-interpolation').value==='rife'?`${(globalThis.studioEnglish?"New assembly: ":"Новая сборка: ")}${fps}${(globalThis.studioEnglish?" fps with RIFE. Duration does not change; a narrative discontinuity between scenes is not corrected.":" fps с RIFE. Длительность не меняется; смысловой разрыв между сценами не исправляется.")}`:`${(globalThis.studioEnglish?"New assembly: ":"Новая сборка: ")}${fps}${(globalThis.studioEnglish?" fps without RIFE: frames are repeated without adding smoothness.":" fps без RIFE — повтор кадров, без добавления плавности.")}`;}
$('export-fps').onchange=()=>{if(Number($('export-fps').value)>24)$('export-interpolation').value='rife';describeExportSettings();};$('export-interpolation').onchange=describeExportSettings;describeExportSettings();
const sceneHint=document.createElement('p');sceneHint.id='scene-action-hint';sceneHint.className='muted';$('scene-form').querySelector('.render-actions').before(sceneHint);
const takesHint=document.createElement('p');takesHint.className='muted render-note';takesHint.textContent=(globalThis.studioEnglish?"A scene is part of the story. Takes are different video variants of a scene; only the selected accepted take appears in the film.":"Сцена — часть истории. Дубли — разные варианты видео одной сцены; в фильм входит только выбранный принятый дубль.");$('takes').before(takesHint);
const projectNotice=document.createElement('section');projectNotice.id='project-notice';projectNotice.className='job-panel';projectNotice.setAttribute('role','status');projectNotice.hidden=true;$('job-panel').before(projectNotice);
// Technical continuity comes from the previous accepted take, never from an upload.
const continuityControls=document.createElement('div');
continuityControls.innerHTML=("<div class=\"form-grid\"><label>"+(globalThis.studioEnglish?"Connection to previous scene":"Связь с предыдущей сценой")+"<select id=\"continuity-mode\"><option value=\"none\">"+(globalThis.studioEnglish?"No context":"Без контекста")+"</option><option value=\"extender\">"+(globalThis.studioEnglish?"Continue motion and audio (Extender)":"Продолжить движение и звук (Extender)")+"</option><option value=\"masked_av\">"+(globalThis.studioEnglish?"Anchor the beginning to the previous take (Masked AV)":"Закрепить начало по предыдущему дублю (Masked AV)")+"</option><option value=\"guide\">"+(globalThis.studioEnglish?"Link using the last frames (Guide)":"Связать по последним кадрам (Guide)")+"</option></select></label><label>"+(globalThis.studioEnglish?"Number of previous frames to use":"Сколько предыдущих кадров учитывать")+"<select id=\"context-frames\"><option>5</option><option>22</option><option>39</option><option>56</option></select></label></div><studio-help label=\""+(globalThis.studioEnglish?"How are scenes connected?":"Как связать сцены?")+"\" text=\""+(globalThis.studioEnglish?"The source is the previously selected take. Extender continues motion and audio, Masked AV anchors the start, and Guide links images without guaranteeing a smooth join. More context leaves less time for the new part; review the transition.":"Источник — предыдущий выбранный дубль. Extender продолжает движение и звук, Masked AV закрепляет начало, Guide связывает изображение без гарантии плавного стыка. Больше кадров контекста оставляет меньше времени новой части; переход нужно проверить.")+"\" example=\""+(globalThis.studioEnglish?"for continuous motion, choose Extender and watch the join before accepting the take.":"для продолжающегося движения выберите Extender и посмотрите стык перед принятием дубля.")+"\"></studio-help>");
$('continuity').closest('label').before(continuityControls);
const contextBudget=document.createElement('p');contextBudget.id='context-budget';contextBudget.className='seed-note';contextBudget.textContent=(globalThis.studioEnglish?"15 seconds with context exceeds the 362-frame limit. Reduce duration in Idea or turn off context.":"15 секунд с контекстом превышают лимит 362 кадра. Уменьшите длительность в «Идее» или отключите контекст.");continuityControls.append(contextBudget);
const feedbackLabel=$('continuity').closest('label');
feedbackLabel.firstChild.textContent=(globalThis.studioEnglish?"What should change in the scene prompt":"Что изменить в промпте сцены");
$('continuity').placeholder=(globalThis.studioEnglish?"For example: preserve the character’s clothing and make camera movement calmer…":"Например: сохранить одежду героя, сделать движение камеры спокойнее…");
const rewriteButton=document.createElement('button');rewriteButton.id='rewrite-scene';rewriteButton.type='button';rewriteButton.textContent=(globalThis.studioEnglish?"Refine prompt using feedback":"Уточнить промпт по замечанию");
  const rewriteHint=document.createElement('p');rewriteHint.className='muted';rewriteHint.textContent=(globalThis.studioEnglish?"Feedback alone starts nothing. The button sends the whole film to the writer and asks it to change only this scene’s H3 prompt. The approved script and accepted videos remain unchanged.":"Замечание само по себе ничего не запускает. Кнопка отправит сценаристу весь фильм и попросит изменить только H3-промпт этой сцены. Утверждённый сценарий и принятые видео останутся прежними.");
feedbackLabel.after(rewriteButton,rewriteHint);
rewriteButton.onclick=()=>mutation(async()=>{const feedback=$('continuity').value.trim();if(!feedback||!$('scene-form').reportValidity())return;const take_id=state.take;remember('scene');await save('scene');await approveCurrentPlan();await projectPost(`/scenes/${state.scene}/rewrite`,{feedback,take_id});});
  const planReview=document.createElement('section');planReview.id='plan-review';planReview.className='job-panel';planReview.hidden=true;planReview.innerHTML=("<div><strong>"+(globalThis.studioEnglish?"Script approval required":"Нужно утверждение сценария")+"</strong><p>"+(globalThis.studioEnglish?"Check the complete story and scene order. H3 prompts are prepared afterwards.":"Проверьте цельную историю и порядок сцен. H3-промпты готовятся уже после этого.")+"</p></div><button type=\"button\" id=\"review-plan\">"+(globalThis.studioEnglish?"Review script →":"Проверить сценарий →")+"</button>");$('scene-panel').before(planReview);$('review-plan').onclick=()=>changeTab('plan');
$('continuity-mode').onchange=()=>{if($('continuity-mode').value!=='none')$('context-frames').value=$('continuity-mode').value==='masked_av'?'39':'22';remember('scene');$('context-frames').disabled=$('continuity-mode').value==='none';$('context-budget').hidden=!(Number(state.project?.duration)>=15 && $('continuity-mode').value!=='none');};
$('masked-file').closest('label').remove();$('masked-name').parentElement.remove();
const referenceControls=document.createElement('section');referenceControls.className='reference-controls';
referenceControls.innerHTML=("<h3>"+(globalThis.studioEnglish?"References · photos, video and audio":"Референсы · фото, видео и аудио")+"</h3><label class=\"reference-drop\">"+(globalThis.studioEnglish?"Drop photos, video or audio here, or click to choose":"Перетащите сюда фото, видео или аудио — или нажмите для выбора")+"<input id=\"reference-file\" type=\"file\" accept=\"image/*,video/*,audio/*\" multiple></label><p class=\"muted\">"+(globalThis.studioEnglish?"Photos, video and audio can be dropped anywhere in the window. Set each file’s purpose below.":"Фото, видео и звук можно перетащить в любое место окна. Назначение каждого файла задаётся ниже.")+"</p><div id=\"reference-list\" class=\"media-assets\"></div>");
const enableReferences=document.createElement('button');enableReferences.type='button';enableReferences.textContent=(globalThis.studioEnglish?"+ Add references":"+ Добавить референсы");
enableReferences.title=(globalThis.studioEnglish?"Open the controls to add photos, video and audio to the project":"Открыть добавление фото, видео и аудио к проекту");
let referencePanelProject=null;
enableReferences.onclick=()=>{referencePanelProject=state.project?.id;referenceControls.hidden=false;enableReferences.hidden=true;closeReferences.hidden=false;referenceControls.scrollIntoView({block:'start',behavior:'smooth'});closeReferences.focus();};
const closeReferences=document.createElement('button');closeReferences.type='button';closeReferences.textContent=globalThis.studioEnglish?'Close':'Закрыть';closeReferences.onclick=()=>{referencePanelProject=null;referenceControls.hidden=true;enableReferences.hidden=false;enableReferences.focus();};referenceControls.prepend(closeReferences);
let referenceScope=null;
$('prompt').closest('label').before(referenceControls);
referenceControls.before(enableReferences);
const mediaModes={standard:[(globalThis.studioEnglish?"Description and references":"По описанию и референсам"),(globalThis.studioEnglish?"Create a scene from text and shared references, such as rabbit + room + car. Shared references are used only in this mode.":"Создать сцену по тексту и общим референсам: например, заяц + комната + машина. Общие референсы используются только в этом режиме.")],keyframes:[(globalThis.studioEnglish?"First and last frame":"Первый и последний кадр"),(globalThis.studioEnglish?"Two image slots for the beginning and end of the video. Supply both frames or just one. H3 anchors the frames; inspect the match. Shared references are not used here.":"Два места для изображений: начало и конец видео. Можно задать оба кадра или только один. H3 закрепляет кадры; совпадение нужно просмотреть. Общие референсы здесь не используются.")],intro:[(globalThis.studioEnglish?"Add beginning":"Добавить начало"),(globalThis.studioEnglish?"This creates a beginning for your video and automatically joins it to the source. A source clip is required; shared references are not used. Review the match and join.":"Эта опция создаёт начало к вашему видео и автоматически склеивает его с исходником. Нужен исходный видеоклип; общие референсы здесь не используются. Просмотрите совпадение и стык.")],outro:[(globalThis.studioEnglish?"Add ending":"Добавить конец"),(globalThis.studioEnglish?"This creates a continuation at the end of your video and automatically joins it to the source. A source clip is required; shared references are not used. Review the match and join.":"Эта опция создаёт продолжение в конце вашего видео и автоматически склеивает его с исходником. Нужен исходный видеоклип; общие референсы здесь не используются. Просмотрите совпадение и стык.")]};
function mediaMode(){return sceneObject()?.generation_mode||'standard';}
const mediaPanel=document.createElement('section');mediaPanel.className='media-inputs';
mediaPanel.innerHTML=("<fieldset class=\"media-modes\"><legend>"+(globalThis.studioEnglish?"What should happen in this scene?":"Что сделать в этой сцене?")+"</legend></fieldset><p id=\"media-mode-hint\" class=\"muted\"></p><div id=\"media-slots\" class=\"media-slots\"></div><p id=\"media-action-hint\" class=\"muted\" role=\"status\" hidden></p>");
referenceControls.before(mediaPanel);
for(const [mode,[title,hint]] of Object.entries(mediaModes)){
  const choice=document.createElement('label');choice.className='media-mode';
  const radio=document.createElement('input');radio.type='radio';radio.name='generation-mode';radio.value=mode;radio.setAttribute('aria-describedby',`mode-help-${mode}`);
  const copy=document.createElement('span'),strong=document.createElement('strong'),help=document.createElement('span');strong.textContent=title;help.id=`mode-help-${mode}`;help.className='media-tooltip';help.textContent=hint;help.setAttribute('role','tooltip');copy.append(strong,help);choice.append(radio,copy);mediaPanel.querySelector('fieldset').append(choice);
  if(mode==='standard')choice.addEventListener('click',()=>{if(!radio.disabled)referenceControls.open=true;});
  radio.onchange=()=>{return mediaMutation(async()=>{state.project=await api(apiPath(),'PUT',{revision:state.project.revision,scenes:[{index:state.scene,generation_mode:mode,generation:{},steps:null}]});});};
}
const refKeyframeToggle=document.createElement('label');refKeyframeToggle.className='keyframe-model-toggle';refKeyframeToggle.innerHTML=("<input id=\"ref-keyframe-model\" type=\"checkbox\"><span>"+(globalThis.studioEnglish?"Use reference model (Ref2VA)":"Использовать модель референсов (Ref2VA)")+"</span>");
mediaPanel.querySelector('fieldset').after(refKeyframeToggle);refKeyframeToggle.title=(globalThis.studioEnglish?"A different model profile is in use; check the prompt and result.":"Используется другой профиль модели; проверьте промпт и результат.");
$('ref-keyframe-model').onchange=()=>{return mediaMutation(async()=>{state.project=await api(apiPath(),'PUT',{revision:state.project.revision,scenes:[{index:state.scene,keyframe_model:$('ref-keyframe-model').checked?'ref2va':'fl2va',...(sceneObject()?.generation_mode==='keyframes'?{generation:{},steps:null}:{})}]});});};

const slotDefinitions={first_frame:[(globalThis.studioEnglish?"First frame":"Первый кадр"),'image/*',(globalThis.studioEnglish?"The video will start with this image.":"Видео начнётся с этого изображения.")],last_frame:[(globalThis.studioEnglish?"Last frame":"Последний кадр"),'image/*',(globalThis.studioEnglish?"The video will end at this image.":"Видео придёт к этому изображению.")],source_video:[(globalThis.studioEnglish?"Your source video":"Ваше исходное видео"),'video/*',(globalThis.studioEnglish?"The result includes the entire source timeline without shortening it; the original file is unchanged. The new part is joined automatically. At the join, up to eight source frames are reconstructed and matched at the same times to reduce encoding discontinuity. This is not an artistic dissolve between different moments. Review image, motion and sound; an invisible join is not guaranteed.":"В результат входит весь таймлайн исходника, без сокращения его длительности; оригинальный файл не изменяется. Новая часть склеивается автоматически. У стыка до 8 кадров исходника реконструируются и согласуются с теми же моментами времени, чтобы уменьшить скачок от кодирования. Это не художественное наплывание между разными моментами. Просмотрите совпадение изображения, движения и звука — незаметный стык не гарантируется.")]};
for(const [slot,[title,accept,hint]] of Object.entries(slotDefinitions)){
  const card=document.createElement('section');card.className='media-slot';card.dataset.slot=slot;
  card.innerHTML=`<h3>${title}</h3><p class="muted" id="${slot}-help">${hint}</p><div id="${slot}-preview"></div><label><span id="${slot}-upload-label">${(globalThis.studioEnglish?"Choose file":"Выбрать файл")}</span><input type="file" id="${slot}-file" accept="${accept}" aria-describedby="${slot}-help"></label><button type="button" id="${slot}-remove">${(globalThis.studioEnglish?"Remove from scene":"Убрать из сцены")}</button>`;
  $('media-slots').append(card);$(slot+'-file').title=hint;$(slot+'-file').onchange=()=>uploadReference(slot+'-file',slot);
  $(slot+'-remove').title=(globalThis.studioEnglish?"Remove the file from the scene; the source file remains on disk":"Убрать файл из сцены; исходный файл останется на диске");
  $(slot+'-remove').onclick=()=>mediaMutation(()=>projectPost(`/scenes/${state.scene}/media`,{slot}));
}
// Context count belongs to both source-video modes and legacy scene continuity.
const sourceContext=document.createElement('details');sourceContext.className='source-context';sourceContext.innerHTML=("<summary>"+(globalThis.studioEnglish?"Connection to source":"Связь с исходником")+"</summary><p class=\"muted\">"+(globalThis.studioEnglish?"By default H3 anchors 22 frames at the source boundary. This guides the transition; a seamless join is not guaranteed.":"По умолчанию 22 крайних кадра исходника закрепляются H3. Это опора для перехода, а не обещание незаметного стыка.")+"</p>");
mediaPanel.append(sourceContext);
const originalContextParent=$('context-frames').closest('label').parentElement;
const referenceHint=(globalThis.studioEnglish?"Shared references are used only in Description and references mode. Select multiple files at once, for example rabbit + room + car. Up to 9 images, 3 videos and 3 audio files are supported. Reference clips are limited to 15 seconds; source video for a beginning or ending is kept whole. Files are stored locally. Images are sent to the selected writer for review and to H3 for generation. A local writer needs vision support; it receives video and audio only as descriptions. Describe in the idea or feedback what to take from each file.":"Общие референсы используются только в режиме «По описанию и референсам». Выберите несколько файлов сразу: например, заяц + комната + машина. До 9 изображений, 3 видео и 3 аудио. Референс-клипы ограничиваются 15 секундами; исходное видео для начала/конца сохраняется целиком. Файлы хранятся локально. Картинки передаются выбранному сценаристу для просмотра и H3 для генерации. Локальной модели нужна поддержка зрения; видео и аудио сценарист получает только в виде описаний. Опишите в идее или замечании, что взять из каждого файла.");
for(const inputId of ['reference-file','idea-reference-file']){
  const input=$(inputId);input.accept='image/*,video/*,audio/*';input.multiple=true;input.title=referenceHint;
  input.closest('label').firstChild.textContent=(globalThis.studioEnglish?"Add image, video or audio":"Добавить изображение, видео или аудио");
  const hint=document.createElement('p');hint.className='muted';hint.id=inputId+'-help';hint.textContent=referenceHint;input.setAttribute('aria-describedby',hint.id);input.closest('label').after(hint);
  const count=document.createElement('p');count.id=inputId+'-count';count.className='muted';hint.after(count);
}
const referenceDrop=referenceControls.querySelector('.reference-drop');
referenceDrop.onclick=async event=>{
  event.preventDefault();
  if(state.busy||$('reference-file').disabled)return;
  try{const files=await window.studioReferencePicker();if(files.length)await uploadReferenceFiles(files,'reference');}
  catch(error){notify(error.message+(globalThis.studioEnglish?" You can choose a file normally.":" Можно выбрать файл обычным способом."));referenceDrop.onclick=null;$('reference-file').click();}
};
function projectHasDrafts(){return [...state.drafts.keys()].some(k=>k.startsWith(state.selected+':'));}
window.studioPreviewHasDraft=projectId=>[...state.drafts.keys()].some(k=>projectId?k.startsWith(projectId+':'):true)||(state.selected===projectId&&changedIdea());
function mediaMutation(task){return mutation(async()=>{await task();});}
function assetPreview(asset,purpose='reference'){
  const box=document.createElement('article');box.className='media-asset';
  const url=safeMedia(asset.kind==='image'?(asset.preview_url||asset.url):asset.url),name=document.createElement('strong');name.textContent=asset.name||asset.filename||(globalThis.studioEnglish?"File":"Файл");box.append(name);
  if(url){const tag={image:'img',video:'video',audio:'audio'}[asset.kind];if(tag){const preview=document.createElement(tag);preview.src=url;if(tag==='img'){preview.alt=asset.name||(globalThis.studioEnglish?"Reference":"Референс");preview.loading='lazy';}else{preview.controls=true;preview.preload='metadata';if(tag==='video')preview.playsInline=true;}preview.addEventListener('error',()=>{preview.hidden=true;const error=document.createElement('p');error.className='muted';error.textContent=(globalThis.studioEnglish?"Preview unavailable. You can replace the file.":"Предпросмотр недоступен. Можно заменить файл.");box.append(error);},{once:true});box.prepend(preview);}}
  const detail=document.createElement('small');detail.textContent=[{image:(globalThis.studioEnglish?"Image":"Изображение"),video:(globalThis.studioEnglish?"Video":"Видео"),audio:(globalThis.studioEnglish?"Audio":"Аудио")}[asset.kind]||(globalThis.studioEnglish?"File":"Файл"),asset.kind!=='image'&&Number.isFinite(asset.duration)?`${asset.duration.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU')}${(globalThis.studioEnglish?" sec":" с")}`:null,asset.width&&asset.height?`${asset.width} × ${asset.height}`:null].filter(Boolean).join(' · ');box.append(detail);
  if(asset.kind==='video'&&purpose==='reference'){
    const edit=document.createElement('button');edit.type='button';edit.textContent=(globalThis.studioEnglish?"✂ Select range / crop":"✂ Выбрать участок / обрезать");edit.dataset.mediaRemove='true';
    edit.title=(globalThis.studioEnglish?"Select a range and region of the video reference":"Выбрать отрезок и область видеореференса");
    edit.onclick=()=>mediaMutation(async()=>{const item=await window.studioVideoCrop.edit(asset);if(!item)return;await api(apiPath()+'/references/video-edit','POST',{revision:state.project.revision,asset_id:asset.id,video_edit:item.video_edit,description:item.description});state.project=await api(apiPath());});
    box.append(edit);
    if(asset.video_reference){
      const ref=asset.video_reference,range=document.createElement('small');
      range.textContent=`${(globalThis.studioEnglish?"Source range: ":"Участок исходника: ")}${ref.start.toFixed(2)}–${ref.end.toFixed(2)}${(globalThis.studioEnglish?" sec":" с")}`+
        (ref.strict_motion?(globalThis.studioEnglish?" · USE MOTION · up to ":" · ВЗЯТЬ ДВИЖЕНИЯ · до ")+window.studioVideoCrop.motionSizeText(ref.strict_motion_mp):'')+
        (ref.long_motion?(globalThis.studioEnglish?" · long mode, total ":" · длинный режим, итог ")+(ref.end-ref.start).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU')+(globalThis.studioEnglish?" sec":" с"):'');
      box.append(range);
      if(ref.long_motion){
        const run=state.project?.long_motion_runs?.[asset.id],active=run&&activeStatuses.includes(run.status);
        const info=document.createElement('small');info.className='long-motion-status';
        info.textContent=(run?.message&&(globalThis.studioMessage?.(run.message)??run.message))||({queued:(globalThis.studioEnglish?"Waiting to start":"Ожидает запуска"),running:(globalThis.studioEnglish?"Video is being created in continuations":"Видео создаётся продолжениями"),cancelling:(globalThis.studioEnglish?"Stopping":"Останавливается"),completed:(globalThis.studioEnglish?"Video ready":"Видео готово"),failed:(globalThis.studioEnglish?"Creation stopped":"Создание остановилось"),cancelled:(globalThis.studioEnglish?"Creation cancelled":"Создание отменено"),interrupted:(globalThis.studioEnglish?"Creation interrupted":"Создание прервано")}[run?.status]||(globalThis.studioEnglish?"Creates a connected film from the selected range; this project’s settings are preserved.":"Создаст связанный фильм по выбранному отрезку; настройки этого проекта сохранятся."));box.append(info);
        if(Number.isInteger(run?.part_index)&&Number.isInteger(run?.total_parts)&&run.part_index>=0&&run.part_index<run.total_parts){const progress=document.createElement('small');progress.textContent=`${(globalThis.studioEnglish?"Part ":"Часть ")}${run.part_index+1}${(globalThis.studioEnglish?" of ":" из ")}${run.total_parts}`;box.append(progress);}
        for(const warning of Array.isArray(run?.warnings)?run.warnings:[]){if(typeof warning==='string'&&warning.trim()){const text=document.createElement('small');text.className='long-motion-warning';text.textContent=warning;box.append(text);}}
        if(!run&&!sceneObject()?.prompt?.trim()){
          const hint=document.createElement('small');hint.textContent=(globalThis.studioEnglish?"The prompt has not been prepared; the current idea will be used on launch.":"Промпт ещё не подготовлен: при запуске будет использован текущий замысел.");box.append(hint);
          const prepare=document.createElement('button');prepare.type='button';prepare.className='long-motion-prepare';prepare.textContent=(globalThis.studioEnglish?"Go to prompt preparation":"Перейти к подготовке промпта");prepare.onclick=()=>{changeTab('scenes');requestAnimationFrame(()=>$('prepare-prompt').focus());};box.append(prepare);
        }
        if(active){
          const cancel=document.createElement('button');cancel.type='button';cancel.className='long-motion-action';cancel.textContent=(globalThis.studioEnglish?"Stop":"Остановить");cancel.dataset.cancelling=String(run.status==='cancelling');cancel.disabled=run.status==='cancelling';
          cancel.onclick=()=>mutation(async()=>{await api('/api/jobs/'+encodeURIComponent(run.job_id)+'/cancel','POST',{});state.project=await api(apiPath());});box.append(cancel);
        }else{
          const action=document.createElement('button');action.type='button';action.className='long-motion-action';
          const resume=!!run&&['failed','cancelled','interrupted'].includes(run.status);
          action.textContent=resume?(globalThis.studioEnglish?"Continue creation":"Продолжить создание"):run?.status==='completed'?(globalThis.studioEnglish?"Create another variant":"Создать ещё вариант"):(globalThis.studioEnglish?"Create long video":"Создать длинное видео");
          action.onclick=()=>mutation(async()=>{await api(apiPath()+'/long-motion','POST',{revision:state.project.revision,asset_id:asset.id,scene_index:state.scene,...(resume?{resume:true}:{})});state.project=await api(apiPath());});box.append(action);
          if(resume){const fresh=document.createElement('button');fresh.type='button';fresh.className='long-motion-action';fresh.textContent=(globalThis.studioEnglish?"Start over":"Начать заново");fresh.onclick=()=>mutation(async()=>{await api(apiPath()+'/long-motion','POST',{revision:state.project.revision,asset_id:asset.id,scene_index:state.scene});state.project=await api(apiPath());});box.append(fresh);}
        }
        if(run?.child_project_id){const child=document.createElement('button');child.type='button';child.className='long-motion-open-project';child.textContent=(globalThis.studioEnglish?"Open project with parts":"Открыть проект с частями");child.onclick=()=>selectProject(run.child_project_id);box.append(child);}
        const result=safeMedia(run?.download_url);if(result){const link=document.createElement('a');link.href=result;link.textContent=(globalThis.studioEnglish?"Open finished video":"Открыть готовое видео");link.target='_blank';link.rel='noopener';box.append(link);}
      }
    }
  }
  if(asset.kind==='image'&&purpose!=='reference'){
    const crop=document.createElement('button');crop.type='button';crop.textContent=(globalThis.studioEnglish?"✂ Change crop":"✂ Изменить обрезку");crop.dataset.mediaRemove='true';crop.setAttribute('aria-label',(globalThis.studioEnglish?"Change crop of ":"Изменить обрезку ")+(asset.name||(globalThis.studioEnglish?"image":"изображения")));
    crop.title=(globalThis.studioEnglish?"Choose another region of the source image":"Выбрать другую область исходного изображения");
    crop.onclick=()=>mediaMutation(async()=>{const original=asset.original||asset;const result=await window.studioCrop.open(safeMedia(original.url),state.project.aspect_ratio,asset.crop,original.name);if(!result)return;const form=new FormData();window.studioCrop.append(form,result);form.append('replace_asset_id',asset.id);form.append('project_id',state.selected);form.append('revision',state.project.revision);form.append('purpose',purpose);if(purpose!=='reference')form.append('scene_index',state.scene);await api('/api/uploads','POST',form);state.project=await api(apiPath());});
    box.append(crop);
  }
  return box;
}
function visibleReferences(project,scene){
  return (project?.references||[]).filter(asset=>{
    const scope=asset.motion_scene_id||asset.reference_scene_id;
    return !scope||scope===scene?.id;
  });
}
function renderMediaInputs(){
  const mode=mediaMode(),scene=sceneObject(),p=state.project,source=['intro','outro'].includes(mode);
  mediaPanel.querySelectorAll('[name="generation-mode"]').forEach(r=>r.checked=r.value===mode);
  refKeyframeToggle.hidden=!['keyframes','intro','outro'].includes(mode);$('ref-keyframe-model').checked=scene?.keyframe_model==='ref2va'||!!scene?.refmods?.length;
  $('media-mode-hint').textContent=mediaModes[mode]?.[1]||(globalThis.studioEnglish?"Unknown mode":"Неизвестный режим");
  const referencesEnabled=!!p&&(referencePanelProject===p.id||!!p.references?.length);
  closeReferences.hidden=!!p?.references?.length;
  referenceControls.hidden=mode!=='standard'||!referencesEnabled;
  enableReferences.hidden=mode!=='standard'||!p||referencesEnabled;
  const scope=p?.id+':'+state.scene;if(referenceScope!==scope){referenceScope=scope;referenceControls.open=!!p?.references?.length||state.newProjectMode==='references';}
  const sceneAssets=visibleReferences(p,scene),commonAssets=visibleReferences(p);
  for(const id of ['reference-file','idea-reference-file']){const counts=referenceCounts(id==='reference-file'?sceneAssets:commonAssets);$(id+'-count').textContent=`${(globalThis.studioEnglish?"Images ":"Изображения ")}${counts.image}${(globalThis.studioEnglish?"/9 · video ":"/9 · видео ")}${counts.video}${(globalThis.studioEnglish?"/3 · audio ":"/3 · аудио ")}${counts.audio}/3`;}
  continuityControls.hidden=mode!=='standard';sourceContext.hidden=!source;
  const contextLabel=$('context-frames').closest('label'),contextParent=source?sourceContext:originalContextParent;if(contextLabel.parentElement!==contextParent)contextParent.append(contextLabel);
  $('context-frames').disabled=!source&&$('continuity-mode').value==='none';
  for(const slot of Object.keys(slotDefinitions)){
    const card=$('media-slots').querySelector(`[data-slot="${slot}"]`),asset=scene?.media?.[slot];card.hidden=slot==='source_video'?!source:mode!=='keyframes';
    const preview=$(slot+'-preview'),signature=JSON.stringify([p?.id,scene?.index,asset]);
    if(preview.dataset.signature!==signature){preview.dataset.signature=signature;preview.replaceChildren();if(asset)preview.append(assetPreview(asset,slot));}
    $(slot+'-upload-label').textContent=asset?(globalThis.studioEnglish?"Replace file":"Заменить файл"):(globalThis.studioEnglish?"Select ":"Выбрать ")+(slot==='source_video'?(globalThis.studioEnglish?"video":"видео"):(globalThis.studioEnglish?"image":"изображение"));$(slot+'-remove').hidden=!asset;
  }
  for(const id of ['reference-list','idea-reference-list']){
    // Role autosave changes description metadata, not the media card. Replacing
    // the card here detaches the focused textarea on the next polling response.
    const assets=id==='reference-list'?sceneAssets:commonAssets;
    const list=$(id),signature=JSON.stringify([p?.id,assets.map(({description,...asset})=>asset),p?.long_motion_runs]);if(list.dataset.signature===signature)continue;list.dataset.signature=signature;list.className='media-assets';list.replaceChildren();
    for(const asset of assets){const card=assetPreview(asset),remove=document.createElement('button');if(asset.reference_scene_id||asset.motion_scene_id){const scope=document.createElement('small');scope.textContent=globalThis.studioEnglish?'This part only':'Только для этой части';card.prepend(scope);}remove.type='button';remove.textContent=(globalThis.studioEnglish?"Remove reference":"Убрать референс");remove.title=(globalThis.studioEnglish?"Remove from project. The source file stays on disk.":"Убрать из проекта. Исходный файл останется на диске.");remove.setAttribute('aria-label',`${(globalThis.studioEnglish?"Remove reference ":"Убрать референс ")}${asset.name||(globalThis.studioEnglish?"file":"файл")}`);remove.dataset.mediaRemove='true';remove.onclick=()=>mediaMutation(()=>projectPost('/references/remove',{asset_id:asset.id}));card.append(remove);list.append(card);}
    if(!assets.length)empty(list,p?(globalThis.studioEnglish?"Add a character image, motion example or sound.":"Добавьте образ героя, пример движения или звука."):(globalThis.studioEnglish?"Save the project before adding materials.":"Сначала сохраните проект, затем добавьте материалы."));
  }
}
function missingMedia(){const s=sceneObject(),mode=mediaMode(),images=mode==='keyframes'?[s?.media?.first_frame,s?.media?.last_frame]:[];if(images.some(a=>a?.crop&&a.crop.aspect_ratio!==state.project?.aspect_ratio))return (globalThis.studioEnglish?"The video format changed. Click the scissors by the image and confirm the new crop.":"Формат видео изменился. Нажмите ножницы у изображения и подтвердите новую рамку.");return mode==='keyframes'&&!s?.media?.first_frame&&!s?.media?.last_frame?(globalThis.studioEnglish?"Add a first or last frame, or both.":"Добавьте первый или последний кадр — можно оба."):['intro','outro'].includes(mode)&&!s?.media?.source_video?(globalThis.studioEnglish?"Select the source video above.":"Выберите исходное видео выше."):'';}
function mediaControls(blocked,dirty){
  const lock=blocked||!state.project;
  document.querySelectorAll('[name="generation-mode"],#ref-keyframe-model,#media-slots input,#media-slots button,[data-media-remove],#reference-file,#idea-reference-file').forEach(el=>el.disabled=lock||(!sceneObject()&&el.closest('.media-inputs')));
  document.querySelectorAll('.long-motion-action,.long-motion-prepare,.long-motion-open-project').forEach(el=>el.disabled=state.busy||!state.online||el.dataset.cancelling==='true');
  const missing=missingMedia(), hint=$('media-action-hint');
  hint.textContent=hasActiveJob()?(globalThis.studioEnglish?"Materials can be changed after the job finishes.":"Материалы можно изменить после завершения задания."):missing||'';
  hint.hidden=!hint.textContent;
  if(missing)for(const id of ['prepare-prompt','rewrite-scene','render-scene','retry-scene','confirm-prompt'])$(id).disabled=true;
}
const referenceLimits={image:9,video:3,audio:3};
function referenceCounts(assets){const counts={image:0,video:0,audio:0};for(const asset of assets)if(asset.kind in counts)counts[asset.kind]++;return counts;}
function fileKind(file){const mime=(file.type||'').split('/')[0];if(['image','video','audio'].includes(mime))return mime;const ext=(file.name||'').split('.').pop().toLowerCase();return /^(png|jpg|jpeg|webp|gif|bmp|avif)$/.test(ext)?'image':/^(mp4|mov|webm|mkv|avi|m4v)$/.test(ext)?'video':/^(wav|mp3|flac|m4a|ogg|aac|opus)$/.test(ext)?'audio':null;}
function validateMediaFiles(files,purpose,assets=[]){
  if(purpose!=='reference'&&files.length!==1)throw new Error((globalThis.studioEnglish?"Choose one file for this slot.":"Для этого места выберите один файл."));
  const counts=referenceCounts(assets);
  for(const file of files){const kind=fileKind(file);if(!kind)throw new Error(`${(globalThis.studioEnglish?"Could not identify file type for “":"Не удалось определить тип файла «")}${file.name}${(globalThis.studioEnglish?"”. Choose an image, video or audio file.":"». Выберите изображение, видео или аудио.")}`);if(purpose==='reference')counts[kind]++;else if(kind!==(purpose==='source_video'?'video':'image'))throw new Error(purpose==='source_video'?(globalThis.studioEnglish?"Choose a video for the source.":"Для исходника выберите видео."):(globalThis.studioEnglish?"Choose an image for the first or last frame.":"Для первого или последнего кадра выберите изображение."));}
  if(purpose==='reference'&&Object.keys(referenceLimits).some(kind=>counts[kind]>referenceLimits[kind]))throw new Error((globalThis.studioEnglish?"Too many references: at most 9 images, 3 videos and 3 audio files per part. Remove excess files from the selection or project.":"Слишком много референсов: максимум 9 изображений, 3 видео и 3 аудио на часть. Уберите лишние файлы из выбора или проекта."));
}
let referenceUploadBatch=null;
function uploadReferenceFiles(files,purpose='reference'){
  files=Array.from(files||[]).filter(Boolean);
  if(!files.length){notify(globalThis.studioEnglish?'No files received. Please try dropping them again.':'Файлы не получены. Попробуйте перетащить их ещё раз.',true);return Promise.resolve();}
  if(purpose!=='reference'){
    if(state.busy){notify(globalThis.studioEnglish?'Wait for the current operation to finish.':'Дождитесь завершения текущего действия.',true);return Promise.resolve();}
    return uploadReferenceFilesNow(files,purpose);
  }
  if(state.busy&&!referenceUploadBatch){notify(globalThis.studioEnglish?'Wait for the current operation to finish, then add the files again.':'Дождитесь завершения текущего действия и добавьте файлы снова.',true);return Promise.resolve();}
  let batch=referenceUploadBatch;
  if(!batch){batch={projectId:state.selected,tail:Promise.resolve(),pending:0};referenceUploadBatch=batch;}
  else if(state.selected!==batch.projectId){notify(globalThis.studioEnglish?'The project changed. Add these files again in the intended project.':'Проект изменился. Добавьте файлы снова в нужном проекте.',true);return Promise.resolve();}
  if(batch.pending)notify(globalThis.studioEnglish?'Files queued for upload.':'Файлы добавлены в очередь загрузки.',false);
  batch.pending++;
  const operation=batch.tail.then(async()=>{
    if(state.selected!==batch.projectId){notify(globalThis.studioEnglish?'The project changed. Queued files were not added; add them again in the intended project.':'Проект изменился. Файлы из очереди не добавлены; добавьте их снова в нужном проекте.',true);return;}
    if(state.busy){notify(globalThis.studioEnglish?'Another operation is running. Add the queued files again after it finishes.':'Идёт другое действие. После его завершения добавьте файлы из очереди снова.',true);return;}
    await uploadReferenceFilesNow(files,purpose);
    if(batch.projectId===null&&state.selected)batch.projectId=state.selected;
  }).finally(()=>{if(--batch.pending===0&&referenceUploadBatch===batch)referenceUploadBatch=null;});
  batch.tail=operation.catch(error=>notify(error.message));return operation;
}
async function uploadReferenceFilesNow(files,purpose='reference'){
  return mediaMutation(async()=>{
  const ideaMedia=document.getElementById('idea-media-options');if(ideaMedia)ideaMedia.open=true;
  if(!state.project||!state.selected){
    if(purpose!=='reference'){notify((globalThis.studioEnglish?"Create a project before adding a frame or source video.":"Сначала создайте проект, затем добавьте кадр или исходное видео."),true);return;}
    const values=readIdea();
    try{
      const p=await api('/api/projects','POST',values);
      if(state.selected||state.project){notify(globalThis.studioEnglish?'The project changed. Add the files again in the intended project.':'Проект изменился. Добавьте файлы снова в нужном проекте.',true);return;}
      state.drafts.delete(draftKey('idea'));state.project=p;state.selected=p.id;state.scene=0;state.take=null;state.restoreChecked=true;
      if(purpose==='reference'&&referenceUploadBatch?.projectId===null)referenceUploadBatch.projectId=p.id;
      state.projects=(await api('/api/projects')).projects;state.navSignature=null;render();
    }catch(error){notify(error.message);return;}
  }
    // A shared file uses one slot in every scene. Count each scene separately.
    const scenes=state.project?.scenes;
    if(purpose==='reference'&&scenes?.length){
      for(const scene of scenes)validateMediaFiles(files,purpose,visibleReferences(state.project,scene));
    }else validateMediaFiles(files,purpose,visibleReferences(state.project));
    let uploaded=0,uploadProject=state.selected;
    try{for(const file of files){const item=purpose==='reference'&&fileKind(file)==='video'?await prepareReferenceVideo(file):purpose!=='reference'&&fileKind(file)==='image'?await window.studioCrop.open(file,state.project.aspect_ratio):file;if(!item){notify(globalThis.studioEnglish?'File preparation cancelled; this file was not added.':'Подготовка отменена: файл не добавлен.',true);continue;}if(state.selected!==uploadProject)throw Error(globalThis.studioEnglish?'The project changed.':'Проект изменился.');if(hasFinishedVideo()&&window.studioDuration?.continuous()){await ensureContinuousBranch(window.studioDuration.seconds());uploadProject=state.selected;if(purpose==='reference'&&referenceUploadBatch)referenceUploadBatch.projectId=uploadProject;}if(state.selected!==uploadProject)throw Error(globalThis.studioEnglish?'The project changed.':'Проект изменился.');const form=new FormData();if(item.video_edit)window.studioVideoCrop.append(form,item);else window.studioCrop.append(form,item);form.append('project_id',state.selected);form.append('revision',state.project.revision);form.append('purpose',purpose);if(purpose!=='reference')form.append('scene_index',state.scene);await api('/api/uploads','POST',form);uploaded++;if(state.selected!==uploadProject)throw Error(globalThis.studioEnglish?'The project changed.':'Проект изменился.');const refreshed=await api('/api/projects/'+encodeURIComponent(uploadProject));if(state.selected!==uploadProject)throw Error(globalThis.studioEnglish?'The project changed.':'Проект изменился.');state.project=refreshed;}}
    catch(error){throw new Error(`${uploaded?`${(globalThis.studioEnglish?"Files saved: ":"Сохранено файлов: ")}${uploaded}${(globalThis.studioEnglish?" of ":" из ")}${files.length}. `:''}${error.message}${(globalThis.studioEnglish?" Check the materials list before uploading again.":" Проверьте список материалов перед повторной загрузкой.")}`);}
    if(uploaded)notify(`${(globalThis.studioEnglish?"Files added: ":"Добавлено файлов: ")}${uploaded}.`,false);
  });
}
async function prepareReferenceVideo(file, stagedMotion, stagedMotionMp=.5){
  // The new-project card already asks for this choice. Short videos need no
  // second dialog; a strict reference still sends its explicit full-frame edit.
  if(stagedMotion === undefined)return window.studioVideoCrop.open(file);
  const existing=window.studioInputLibrary?.describe(file);
  let duration=existing?.duration;
  if(!Number.isFinite(duration)){
    const url=existing?.url||URL.createObjectURL(file),video=document.createElement('video');video.preload='metadata';
    try{duration=await new Promise(resolve=>{video.onloadedmetadata=()=>resolve(video.duration);video.onerror=()=>resolve(Infinity);video.src=url;});}
    finally{video.removeAttribute('src');video.load();if(!existing?.url)URL.revokeObjectURL(url);}
  }
  if(!Number.isFinite(duration)||duration>15.01||(existing?.size??file.size)>256*1024*1024)return window.studioVideoCrop.open(file,{strict_motion:stagedMotion,strict_motion_mp:stagedMotionMp});
  if(!stagedMotion)return file;
  return {file,video_edit:{start:0,end:duration,crop:{x:0,y:0,width:1,height:1},role:'motion',include_audio:true,strict_motion:true,strict_motion_mp:stagedMotionMp},description:window.studioVideoCrop.strictDescription};
}
function uploadReference(inputId,purpose='reference'){
  const input=$(inputId),files=Array.from(input.files||[]);if(!files.length)return;input.value='';
  return uploadReferenceFiles(files,purpose);
}
function fileDrag(event){return !!(event.dataTransfer&&(Array.from(event.dataTransfer.types||[]).includes('Files')||event.dataTransfer.files?.length));}
function wireFileDrop(element,onFiles,hint){
  if(!element)return;
  element.addEventListener('dragover',event=>{if(!fileDrag(event))return;event.preventDefault();event.dataTransfer.dropEffect='copy';element.classList.add('drag-active');});
  element.addEventListener('dragleave',event=>{if(!element.contains(event.relatedTarget))element.classList.remove('drag-active');});
  element.addEventListener('drop',event=>{if(!fileDrag(event))return;event.preventDefault();event.stopPropagation();element.classList.remove('drag-active');onFiles(Array.from(event.dataTransfer.files||[]));});
  if(hint&&!element.querySelector('.drop-hint')){const p=document.createElement('p');p.className='muted drop-hint';p.textContent=hint;element.append(p);}
}
$('reference-file').onchange=()=>uploadReference('reference-file');
$('idea-reference-file').onchange=()=>uploadReference('idea-reference-file');
wireFileDrop(referenceControls,files=>uploadReferenceFiles(files,'reference'));
for(const slot of Object.keys(slotDefinitions))wireFileDrop(mediaPanel.querySelector(`[data-slot="${slot}"]`),files=>{
  if(files.length!==1)return notify((globalThis.studioEnglish?"One file can be dropped into a frame slot.":"В слот кадра можно перетащить один файл."),true);
  uploadReferenceFiles(files,slot);
});
wireFileDrop(mediaPanel,files=>{
  const mode=mediaMode();
  if(mode==='standard')return uploadReferenceFiles(files,'reference');
  notify(mode==='keyframes'?(globalThis.studioEnglish?"Drop an image into First frame or Last frame.":"Перетащите картинку в «Первый кадр» или «Последний кадр»."):(globalThis.studioEnglish?"Drop a video into Your source video.":"Перетащите видео в слот «Ваше исходное видео»."),true);
},(globalThis.studioEnglish?"You can drop files here.":"Можно перетащить файлы сюда."));
wireFileDrop(document.querySelector('main'),files=>{
  if(!state.project||mediaMode()==='standard')return uploadReferenceFiles(files,'reference');
  notify((globalThis.studioEnglish?"Drop the file into the appropriate frame or source-video slot.":"Перетащите файл в нужный слот кадра или исходного видео."),true);
});
document.addEventListener('dragover',event=>{if(fileDrag(event))event.preventDefault();});
document.addEventListener('dragenter',event=>{if(fileDrag(event)){event.preventDefault();document.body.classList.add('file-drag');}});
document.addEventListener('dragleave',event=>{if(!event.relatedTarget)document.body.classList.remove('file-drag');});
// Inner drop zones stop bubbling to avoid duplicate uploads; clear the global hint
// during capture so it also disappears for those handled drops.
document.addEventListener('drop',()=>document.body.classList.remove('file-drag'),true);
document.addEventListener('dragend',()=>document.body.classList.remove('file-drag'),true);
window.addEventListener('blur',()=>document.body.classList.remove('file-drag'));
document.addEventListener('drop',event=>{
  document.body.classList.remove('file-drag');
  if(!fileDrag(event))return;event.preventDefault();
  uploadReferenceFiles(Array.from(event.dataTransfer.files||[]),'reference');
});
// Composite metadata belongs to the viewed take, never to the editable scene mode.
function compositeInfo(take){
  const c=take?.composite;if(!c||take.status!=='completed')return null;
  const fps=c.fps??24,seam=c.seam_frame,total=c.source_frames+c.generated_frames;
  if(!Number.isFinite(fps)||fps<=0||!Number.isFinite(seam)||!Number.isFinite(total)||total<=0||seam<0||seam>=total)return null;
  return {seam:seam/fps,duration:total/fps,source:c.source_frames/fps,generated:c.generated_frames/fps,percent:100*seam/total};
}
function renderComposite(take){
  const box=$('composite-review'),info=compositeInfo(take),composite=take?.status==='completed'&&!!take.composite;
  box.hidden=!composite;if(!composite)return;
  const seconds=value=>value.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU',{maximumFractionDigits:2})+(globalThis.studioEnglish?" sec":" с");
  $('composite-summary').textContent=info?`${(globalThis.studioEnglish?"The player shows the full video: ":"В плеере полный ролик: ")}${seconds(info.duration)}${(globalThis.studioEnglish?". Source: ":". Исходник: ")}${seconds(info.source)}${(globalThis.studioEnglish?" · new part: ":" · новая часть: ")}${seconds(info.generated)}${(globalThis.studioEnglish?". Join at ":". Стык на ")}${seconds(info.seam)}${(globalThis.studioEnglish?". Check the match of motion, image and audio.":". Просмотрите совпадение движения, изображения и звука.")}`:(globalThis.studioEnglish?"The player shows the complete video: source and new part. Join metadata is unavailable; review the transition manually.":"В плеере полный ролик: исходное видео и новая часть. Метаданные стыка недоступны; просмотрите переход вручную.");
  $('composite-marker').hidden=!info;
  if(info){$('composite-marker').style.left=info.percent+'%';$('composite-marker').textContent=(globalThis.studioEnglish?"Join · ":"Стык · ")+seconds(info.seam);}
  const video=$('video'),ready=!!info&&!video.error&&video.readyState>=1&&Number.isFinite(video.duration)&&video.duration>info.seam;
  for(const id of ['composite-seek','composite-before'])$(id).disabled=!ready;
  if($('composite-loading')){$('composite-loading').textContent=video.error?(globalThis.studioEnglish?"Could not open video. Try loading it again.":"Не удалось открыть видео. Попробуйте загрузить его снова."):ready?(globalThis.studioEnglish?"The buttons below seek through the video. Press Play in the player to watch.":"Кнопки ниже перематывают ролик. Нажмите Play в плеере для просмотра."):(globalThis.studioEnglish?"Loading video for seeking…":"Загружаем видео для перемотки…");$('composite-reload').hidden=!video.error;}
  const url=safeMedia(take.generated_video_url);$('generated-only').hidden=!url;if(url)$('generated-only').href=url;else $('generated-only').removeAttribute('href');
}
function seekComposite(before=0){const take=sceneObject()?.takes?.find(t=>t.id===state.take),info=compositeInfo(take),video=$('video');if(!info||video.error||video.readyState<1||!Number.isFinite(video.duration)||video.duration<=info.seam)return;video.pause();video.currentTime=Math.max(0,info.seam-before);}
const compositeBox=document.createElement('section');compositeBox.id='composite-review';compositeBox.hidden=true;
compositeBox.innerHTML=("<h3>"+(globalThis.studioEnglish?"Full video · source + new part":"Полный ролик · исходник + новая часть")+"</h3><p id=\"composite-summary\" class=\"muted\"></p><div class=\"composite-track\" aria-hidden=\"true\"><span id=\"composite-marker\"></span></div><div class=\"button-row\"><button id=\"composite-before\" type=\"button\" title=\""+(globalThis.studioEnglish?"Seek the full video to 2 seconds before the transition; press Play to watch":"Перемотать полный ролик за 2 секунды до перехода; нажмите Play для просмотра")+"\">"+(globalThis.studioEnglish?"2 sec before join":"За 2 с до стыка")+"</button><button id=\"composite-seek\" type=\"button\" title=\""+(globalThis.studioEnglish?"Show the first frame after the boundary between source and new part":"Показать первый кадр после границы исходника и новой части")+"\">"+(globalThis.studioEnglish?"Go to join":"К стыку")+"</button><a id=\"generated-only\" class=\"button\" target=\"_blank\" rel=\"noopener\">"+(globalThis.studioEnglish?"Open only the new part ↗":"Открыть только новую часть ↗")+"</a></div>");
$('video').closest('.viewer').after(compositeBox);
$('composite-seek').onclick=()=>seekComposite();$('composite-before').onclick=()=>seekComposite(2);
for(const event of ['loadedmetadata','error','emptied'])$('video').addEventListener(event,()=>renderComposite(sceneObject()?.takes?.find(t=>t.id===state.take)));
const acceptOnly=document.createElement('button');acceptOnly.id='accept-only';acceptOnly.textContent=(globalThis.studioEnglish?"Accept":"Принять");acceptOnly.onclick=()=>{return mutation(async()=>{await projectPost(`/scenes/${state.scene}/accept`,{take_id:state.take,continue:false});});};$('accept-take').before(acceptOnly);
acceptOnly.title=(globalThis.studioEnglish?"Select the displayed take for the film without moving to the next scene":"Выбрать показанный дубль для фильма без перехода к следующей сцене");
const openTakeBoundary=document.createElement('button');openTakeBoundary.id='open-take-boundary';openTakeBoundary.type='button';openTakeBoundary.textContent=(globalThis.studioEnglish?"View join":"Посмотреть стык");openTakeBoundary.hidden=true;openTakeBoundary.onclick=()=>window.studioReview?.openBoundary();acceptOnly.before(openTakeBoundary);
openTakeBoundary.title=(globalThis.studioEnglish?"Open the scene transition preview":"Открыть просмотр перехода между сценами");
const manual=document.createElement('button');manual.id='manual-scenes';manual.textContent=(globalThis.studioEnglish?"Edit scenes manually":"Редактировать сцены вручную");manual.onclick=()=>changeTab('scenes');$('save-plan').before(manual);

// Conflict controls are explicit: polling never changes an edit's base revision.
const conflict=document.createElement('section');conflict.id='conflict-panel';conflict.className='job-panel';conflict.hidden=true;
conflict.innerHTML=("<div><strong>"+(globalThis.studioEnglish?"A new project version is available":"Есть новая версия проекта")+"</strong><p>"+(globalThis.studioEnglish?"Entered text is saved in this tab. Compare it with the server version first.":"Введённый текст сохранён в этой вкладке. Сначала сравните его с серверной версией.")+"</p><details><summary>"+(globalThis.studioEnglish?"Show current server version":"Показать текущую серверную версию")+"</summary><pre id=\"server-version\"></pre></details></div><div class=\"conflict-actions\"><button id=\"rebase-edits\">"+(globalThis.studioEnglish?"Save my fields over the new version":"Сохранить мои поля поверх новой версии")+"</button><button id=\"reload-edits\" class=\"quiet\">"+(globalThis.studioEnglish?"Discard my changes":"Отбросить мои изменения")+"</button></div>");
$('job-panel').before(conflict);
$('rebase-edits').onclick=()=>mutation(async()=>{state.project=await api(apiPath());for(const kind of ['idea','plan','scene']){const key=draftKey(kind),d=draft(kind);if(d&&state.conflicts.has(key)){d.revision=state.project.revision;state.conflicts.delete(key);await save(kind);}}});
$('reload-edits').onclick=()=>mutation(async()=>{state.project=await api(apiPath());for(const kind of ['idea','plan','scene']){const key=draftKey(kind);if(state.conflicts.has(key)){state.drafts.delete(key);state.conflicts.delete(key);}}});

  const planHint=document.createElement('p');planHint.className='seed-note';planHint.textContent=(globalThis.studioEnglish?"Select a scene and click Create video. The prompt will be prepared automatically.":"Выберите сцену и нажмите «Создать видео». Промпт подготовится автоматически.");$('plan-text').closest('label').after(planHint);
function connection(status) {state.status=status;}
async function poll() {
  try {
    const status=await api('/api/status?view=1');state.online=true;connection(status);
    if(!state.busy){const id=state.selected,epoch=state.epoch;const [listing,p]=await Promise.all([api('/api/projects'),id?api('/api/projects/'+encodeURIComponent(id)):Promise.resolve(null)]);
      if(!state.busy && id===state.selected && epoch===state.epoch){state.projects=listing.projects||[];if(p){const oldTakes=sceneObject()?.takes||[],newTakes=p.scenes?.find(s=>s.index===state.scene)?.takes||[];const justCompleted=[...newTakes].reverse().find(t=>t.status==='completed'&&!oldTakes.some(old=>old.id===t.id&&old.status==='completed'));const finished=completedFilm(state.project,p);state.project=p;if(justCompleted)state.take=justCompleted.id;if(finished&&canShowFinishedFilm())openFinishedFilm(finished);}render();
        if(state.conflicts.size)$('server-version').textContent=JSON.stringify({revision:p?.revision,title:p?.title,idea:p?.idea,plan:p?.plan,notes:p?.notes,scenes:p?.scenes?.map(s=>({index:s.index,title:s.title,prompt:s.prompt,feedback:s.continuity_guide}))},null,2);
        if(!state.restoreChecked){state.restoreChecked=true;const params=new URLSearchParams(location.search);let saved=params.has('character')?null:params.get('project');if(!saved&&!params.has('character'))try{saved=localStorage.getItem('minimax:last-project');}catch{}if(!state.selected&&state.projects.some(project=>project.id===saved)){await selectProject(saved);const requestedScene=Number(params.get('scene'));if(params.has('scene')&&Number.isInteger(requestedScene)&&state.project?.scenes?.some(s=>s.index===requestedScene)){state.scene=requestedScene;state.tab='scenes';const requestedTake=params.get('take');if(requestedTake&&sceneObject()?.takes?.some(t=>t.id===requestedTake))state.take=requestedTake;render();}}}
      }
    }
    if(state.lastPollError){if($('notice').querySelector('span').textContent===state.lastPollError)$('notice').hidden=true;state.lastPollError=null;}
  }catch(error){state.online=false;controls();if(state.lastPollError!==error.message){notify(error.message);state.lastPollError=error.message;}if(!$('projects').children.length)empty($('projects'),error.message);}
  finally{setTimeout(poll,2000);}
}
// Move the same player into a modal: source, playback position and controls stay intact.
const viewer=document.querySelector('.viewer');
const viewerHome=document.createComment('viewer home');viewer.before(viewerHome);
const cinema=document.createElement('dialog');cinema.id='cinema';cinema.setAttribute('aria-label',(globalThis.studioEnglish?"Cinema · take preview":"Кинозал · просмотр дубля"));document.body.append(cinema);
const cinemaButton=document.createElement('button');cinemaButton.id='cinema-toggle';cinemaButton.type='button';cinemaButton.textContent=(globalThis.studioEnglish?"Cinema ⛶":"Кинозал ⛶");cinemaButton.setAttribute('aria-haspopup','dialog');cinemaButton.setAttribute('aria-label',(globalThis.studioEnglish?"Cinema: enlarge video preview":"Кинозал: увеличить просмотр видео"));viewer.querySelector('.viewer-top').append(cinemaButton);
cinemaButton.title=(globalThis.studioEnglish?"Enlarge video preview":"Увеличить просмотр видео");
cinemaButton.onclick=()=>{
  if(cinema.open){cinema.close();return;}
  const playing=!$('video').paused;
  cinema.append(viewer);document.body.classList.add('cinema-open');cinema.showModal();
  cinemaButton.textContent=(globalThis.studioEnglish?"Return to Studio · Esc":"Вернуться в студию · Esc");cinemaButton.setAttribute('aria-label',(globalThis.studioEnglish?"Return to Studio, Escape":"Вернуться в студию, Escape"));
  cinemaButton.title=(globalThis.studioEnglish?"Return to scene editor":"Вернуться к редактору сцены");
  if(playing)$('video').play().catch(()=>{});
};
cinema.addEventListener('close',()=>{
  const playing=!$('video').paused;
  viewerHome.after(viewer);document.body.classList.remove('cinema-open');cinemaButton.textContent=(globalThis.studioEnglish?"Cinema ⛶":"Кинозал ⛶");cinemaButton.setAttribute('aria-label',(globalThis.studioEnglish?"Cinema: enlarge video preview":"Кинозал: увеличить просмотр видео"));cinemaButton.focus({preventScroll:true});
  cinemaButton.title=(globalThis.studioEnglish?"Enlarge video preview":"Увеличить просмотр видео");
  if(playing)$('video').play().catch(()=>{});
});
// All deferred UI modules must finish creating their fields before the first render.
window.addEventListener('DOMContentLoaded',()=>{render();poll();},{once:true});


// Read-only media review. No project saves, accepts or generation requests here.
(() => {
  const completed = take => take?.status === 'completed' && !!safeMedia(take.video_url);
  const chosen = new Map();
  const key = scene => `${state.selected}:${scene.index}`;
  const acceptedTake = scene => scene?.takes?.find(t => t.id === scene.accepted_take_id && completed(t));
  function viewedTake(scene) {
    if (!scene) return null;
    const id = scene.index === state.scene ? state.take : chosen.get(key(scene));
    return scene.takes?.find(t => t.id === id && completed(t)) || acceptedTake(scene) || [...(scene.takes || [])].reverse().find(completed) || null;
  }
  const durationText = value => Number.isFinite(Number(value)) && Number(value) > 0 ? `${Number(value).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU',{maximumFractionDigits:2})}${(globalThis.studioEnglish?" sec":" с")}` : (globalThis.studioEnglish?"Duration unknown":"Длительность неизвестна");
  const root = document.createElement('section');root.id='scene-review';root.hidden=true;
  root.innerHTML=("<div class=\"timeline-heading\"><h2>"+(globalThis.studioEnglish?"Scene timeline":"Лента сцен")+"</h2><span class=\"muted\">"+(globalThis.studioEnglish?"Choose a scene · edits remain in the editor":"Выберите сцену · правки остаются в редакторе")+"</span></div><nav id=\"scene-timeline\" aria-label=\""+(globalThis.studioEnglish?"Scene timeline":"Лента сцен")+"\"></nav><details id=\"boundary-review\"><summary>"+(globalThis.studioEnglish?"Check join · end of previous and start of next":"Проверить стык · конец предыдущей и начало следующей")+"</summary><div class=\"boundary-toolbar\"><label>"+(globalThis.studioEnglish?"Adjacent scenes":"Соседние сцены")+"<select id=\"boundary-pair\"></select></label><button type=\"button\" id=\"seam-play\">"+(globalThis.studioEnglish?"Play end → beginning":"Проиграть конец → начало")+"</button><button type=\"button\" id=\"seam-stop\">"+(globalThis.studioEnglish?"Stop playback":"Остановить просмотр")+"</button></div><p class=\"muted\">"+(globalThis.studioEnglish?"Last 2 seconds on the left, then first 2 seconds on the right. These are two players: there may be a pause when switching. This is not a seamless assembly preview.":"Последние 2 секунды слева, затем первые 2 секунды справа. Это два плеера: при переключении возможна пауза, это не бесшовный предпросмотр сборки.")+"</p><div class=\"boundary-grid\"><section><h3 id=\"boundary-left-label\"></h3><video id=\"boundary-left\" controls playsinline preload=\"metadata\" hidden></video><p id=\"boundary-left-empty\" class=\"muted\"></p></section><section><h3 id=\"boundary-right-label\"></h3><label>"+(globalThis.studioEnglish?"Next scene take":"Дубль следующей сцены")+"<select id=\"boundary-take\"></select></label><video id=\"boundary-right\" controls playsinline preload=\"metadata\" hidden></video><p id=\"boundary-right-empty\" class=\"muted\"></p></section></div><p id=\"boundary-provenance\" class=\"muted\"></p><p id=\"seam-status\" role=\"status\"></p></details>");
  $('film-panel').after(root);
  const strip=$('scene-timeline'), pair=$('boundary-pair'), takeSelect=$('boundary-take');
  const unifiedBox=document.createElement('section');unifiedBox.id='boundary-unified';unifiedBox.hidden=true;
  unifiedBox.innerHTML=("<div class=\"section-heading\"><h3>"+(globalThis.studioEnglish?"Single transition video":"Единый ролик стыка")+"</h3><span id=\"boundary-unified-time\" class=\"muted\"></span></div><video id=\"boundary-unified-video\" controls playsinline preload=\"metadata\"></video><p class=\"muted\">"+(globalThis.studioEnglish?"Before the marker is the end of the accepted scene; after it is the new take. This is one file without switching players.":"До метки — конец принятой сцены, после неё — новый дубль. Это один файл без переключения плееров.")+"</p>");
  $('boundary-review').querySelector('.boundary-toolbar').after(unifiedBox);
  const retryReview=document.createElement('button');retryReview.type='button';retryReview.id='retry-boundary-review';retryReview.textContent=(globalThis.studioEnglish?"Assemble a single preview":"Собрать единый просмотр");retryReview.hidden=true;unifiedBox.after(retryReview);
  const separateGrid=root.querySelector('.boundary-grid'),separateHint=separateGrid.previousElementSibling,separateCompare=document.createElement('details');separateCompare.id='boundary-separate';separateCompare.innerHTML=("<summary>"+(globalThis.studioEnglish?"More: compare the two source videos separately":"Дополнительно: сравнить два исходных видео отдельно")+"</summary>");separateHint.before(separateCompare);separateCompare.append(separateHint,separateGrid);
  const exportSeam=document.createElement('button');exportSeam.type='button';exportSeam.id='export-seam';exportSeam.textContent=(globalThis.studioEnglish?"View the join in the assembled film":"Посмотреть стык в собранном фильме");$('seam-stop').after(exportSeam);
  $('seam-play').title=(globalThis.studioEnglish?"Play the end of the previous scene and start of the next":"Проиграть конец предыдущей и начало следующей сцены");$('seam-stop').title=(globalThis.studioEnglish?"Stop transition preview":"Остановить просмотр перехода");retryReview.title=(globalThis.studioEnglish?"Create a single transition preview file":"Создать единый файл просмотра перехода");exportSeam.title=(globalThis.studioEnglish?"Go to the transition in the finished film":"Перейти к переходу в готовой сборке фильма");
  const exportSeamHint=document.createElement('p');exportSeamHint.id='export-seam-hint';exportSeamHint.className='muted';$('boundary-provenance').after(exportSeamHint);
  const contextCopy=document.createElement('p');contextCopy.id='boundary-context';contextCopy.className='muted';$('boundary-provenance').before(contextCopy);
  const technical=document.createElement('details');technical.className='boundary-technical';technical.innerHTML=("<summary>"+(globalThis.studioEnglish?"Technical details":"Технические сведения")+"</summary>");$('boundary-provenance').before(technical);technical.append($('boundary-provenance'));
  const mediaDurations=new Map();
  const left=$('boundary-left'), right=$('boundary-right'), unified=$('boundary-unified-video');
  let signature='', pairSignature='', boundarySignature='', focusKey='', boundaryIndex=1, sequence=0, playingSequence=false;
  let leftReady=false,rightReady=false,unifiedReady=false,useUnified=false,unifiedBoundary=0;
  function stopSequence(message='') {sequence++;playingSequence=false;left.pause();right.pause();unified.pause();$('seam-status').textContent=message;}
  function seekInitial(video) {
    if (!Number.isFinite(video.duration) || video.duration<=0) return;
    video.currentTime=video===left?Math.max(0,video.duration-2):0;
  }
  for(const video of [left,right]) {
    video.addEventListener('loadedmetadata',()=>{seekInitial(video);if(video===left)leftReady=true;else rightReady=true;updateButtons();});
    video.addEventListener('error',()=>{if(video===left)leftReady=false;else rightReady=false;stopSequence((globalThis.studioEnglish?"Video is unavailable or unsupported by the browser.":"Видео недоступно или не поддерживается браузером."));updateButtons();});
    video.addEventListener('play',()=>{if(!playingSequence)(video===left?right:left).pause();$('video').pause();$('film-video').pause();});
  }
  unified.addEventListener('loadedmetadata',()=>{unifiedReady=true;unified.currentTime=Math.max(0,unifiedBoundary-2);updateButtons();});
  unified.addEventListener('error',()=>{unifiedReady=false;useUnified=false;unifiedBox.hidden=true;retryReview.hidden=false;separateCompare.open=true;stopSequence((globalThis.studioEnglish?"The single transition file is unavailable. Reassemble it without another H3 generation; the separate sources are open below.":"Единый файл стыка недоступен. Его можно пересобрать без новой H3-генерации; отдельные исходники открыты ниже."));updateButtons();});
  function matchingExport(){const scenes=state.project?.scenes||[],ids=scenes.map(s=>s.accepted_take_id);if(!ids.length||ids.some(id=>!id))return null;return [...(state.project?.exports||[])].reverse().find(e=>!e.stale && safeMedia(e.url) && e.take_ids?.length===ids.length && e.take_ids.every((id,i)=>id===ids[i]));}
  function updateButtons(){ $('seam-play').disabled=state.busy||(useUnified?!unifiedReady:(!leftReady||!rightReady));const scene=state.project?.scenes?.find(s=>s.index===boundaryIndex),view=viewedTake(scene);const matching=matchingExport();exportSeam.disabled=state.busy||!matching||!view||view.id!==scene?.accepted_take_id;retryReview.disabled=state.busy;$('export-seam-hint').textContent=matching?(view?.id===scene?.accepted_take_id?(globalThis.studioEnglish?"View the actual join in one file without switching between two players.":"Можно посмотреть реальную склейку в едином файле — без переключения двух плееров."):(globalThis.studioEnglish?"The finished film contains the accepted take, while another is selected on the right. Use the two-player comparison for it.":"Готовый фильм содержит принятый дубль, а справа выбран другой. Для него используйте сравнение двух плееров.")):(globalThis.studioEnglish?"There is no current assembly of all accepted takes. The two-player comparison is available for now.":"Нет актуальной сборки из всех текущих принятых дублей. Пока доступно сравнение двух плееров."); }
  function source(video,take) {
    const url=safeMedia(take?.video_url) || '';
    if(video.dataset.source===url)return;
    if(video===left)leftReady=false;else rightReady=false;
    video.pause();video.dataset.source=url;video.hidden=!url;
    if(url)video.src=url;else video.removeAttribute('src');video.load();
  }
  function renderBoundary() {
    if(!$('boundary-review').open)return;
    const scenes=state.project?.scenes||[], prev=scenes.find(s=>s.index===boundaryIndex-1), next=scenes.find(s=>s.index===boundaryIndex);
    const a=acceptedTake(prev), b=viewedTake(next);
    const sig=JSON.stringify([state.selected,boundaryIndex,a?.id,a?.video_url,b?.id,b?.video_url,b?.review_url,b?.review,b?.review_error,prev?.title,next?.title,next?.accepted_take_id,b?.stale,next?.takes?.map(t=>[t.id,t.status]),b?.config,b?.metadata]);
    if(sig===boundarySignature){updateButtons();return;}boundarySignature=sig;
    stopSequence();source(left,a);source(right,b);
    const reviewUrl=safeMedia(b?.review_url),review=b?.review;
    useUnified=!!(reviewUrl&&a&&review?.status==='ready'&&review.parent_take_id===a.id&&review.take_id===b.id);
    unifiedBox.hidden=!useUnified;separateCompare.open=!useUnified;
    retryReview.hidden=!(b?.config?.continuity==='extender'&&!useUnified);
    unifiedBoundary=Number(review?.boundary_frame||0)/24;
    $('boundary-unified-time').textContent=useUnified?`${(globalThis.studioEnglish?"Join at ":"Стык на ")}${unifiedBoundary.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU',{maximumFractionDigits:2})}${(globalThis.studioEnglish?" sec":" с")}`:(b?.review_error||'');
    if(unified.dataset.source!==(reviewUrl||'')){unifiedReady=false;unified.pause();unified.dataset.source=reviewUrl||'';if(reviewUrl)unified.src=reviewUrl;else unified.removeAttribute('src');unified.load();}
    $('boundary-left-label').textContent=`${(globalThis.studioEnglish?"Scene ":"Сцена ")}${boundaryIndex}${a?(globalThis.studioEnglish?" · Take ":" · Дубль ")+(prev.takes.indexOf(a)+1)+(globalThis.studioEnglish?" · Accepted":" · Принят"):(globalThis.studioEnglish?" · No accepted take":" · Нет принятого дубля")}`;
    $('boundary-right-label').textContent=`${(globalThis.studioEnglish?"Scene ":"Сцена ")}${boundaryIndex+1}${b?(globalThis.studioEnglish?" · Take ":" · Дубль ")+(next.takes.indexOf(b)+1)+(globalThis.studioEnglish?" · Preview":" · Просмотр"):(globalThis.studioEnglish?" · No completed take":" · Нет готового дубля")}${b?.id===next?.accepted_take_id?(globalThis.studioEnglish?" · Accepted":" · Принят"):''}${b?.stale?(globalThis.studioEnglish?" · Outdated":" · Устарел"):''}`;
    $('boundary-left-empty').textContent=a?'':(globalThis.studioEnglish?"The previous scene has no accepted completed video.":"У предыдущей сцены нет принятого готового видео.");
    $('boundary-right-empty').textContent=b?'':(globalThis.studioEnglish?"The next scene has no completed video.":"У следующей сцены нет готового видео.");
    takeSelect.replaceChildren();
    for(const t of next?.takes||[])if(completed(t)){const o=document.createElement('option');o.value=t.id;o.textContent=`${(globalThis.studioEnglish?"Take ":"Дубль ")}${(next.takes.indexOf(t)+1)}${t.id===next.accepted_take_id?(globalThis.studioEnglish?" · accepted":" · принят"):''}${t.stale?(globalThis.studioEnglish?" · outdated":" · устарел"):''}`;takeSelect.append(o);}
    if(b)takeSelect.value=b.id;takeSelect.disabled=!b||state.busy;
    const context=b?.config?.previous_take_id;
    const method=b?.config?.continuity==='extender'?(globalThis.studioEnglish?"original H3 Extender context":"исходный H3-контекст Extender"):b?.config?.continuity==='masked_av'?(globalThis.studioEnglish?"fixed beginning":"закреплённое начало"):b?.config?.continuity==='guide'?(globalThis.studioEnglish?"soft connection":"мягкая связь"):(globalThis.studioEnglish?"connection method not specified":"метод связи не указан");
    $('boundary-context').textContent=!b?'':context && a && context===a.id?`${(globalThis.studioEnglish?"Continues the accepted take of scene ":"Продолжает принятый дубль сцены ")}${boundaryIndex} · ${method}${(globalThis.studioEnglish?". Check that action and camera match.":". Проверьте совпадение действия и камеры.")}`:context?(globalThis.studioEnglish?"Note: the next take used a different context source, not the accepted take on the left.":"Внимание: следующий дубль использовал другой источник контекста, а не принятый дубль слева."):(globalThis.studioEnglish?"The next take was generated without a specified context source from the previous scene.":"Следующий дубль снят без указанного источника контекста предыдущей сцены.");
    $('boundary-provenance').textContent=!b?'':context?`${(globalThis.studioEnglish?"Next take context source: ":"Источник контекста следующего дубля: ")}${context.slice(0,8)}${a && context!==a.id?(globalThis.studioEnglish?" — differs from the accepted take on the left":" — отличается от принятого дубля слева"):''}${(globalThis.studioEnglish?". Method: ":". Метод: ")}${b.config.continuity || (globalThis.studioEnglish?"not specified":"не указан")}${(globalThis.studioEnglish?", context frames: ":", кадров контекста: ")}${b.config.context_frames ?? (globalThis.studioEnglish?"not specified":"не указано")}${(globalThis.studioEnglish?". Trimmed in finished video: ":". В готовом видео обрезано: ")}${b.metadata?.trim_frames ?? (globalThis.studioEnglish?"not specified":"не указано")}${(globalThis.studioEnglish?" frames.":" кадров.")}`:(globalThis.studioEnglish?"The next take has no specified context source from the previous scene.":"У следующего дубля не указан источник контекста предыдущей сцены.");
    updateButtons();
  }
  function renderTimeline() {
    root.hidden=!['scenes','film'].includes(state.tab);
    if(root.hidden){if(playingSequence||!left.paused||!right.paused)stopSequence();return;}
    const scenes=state.project?.scenes||[];
    if(state.take)chosen.set(`${state.selected}:${state.scene}`,state.take);
    const nextFocus=`${state.selected}:${state.scene}`;
    if(focusKey!==nextFocus){focusKey=nextFocus;boundaryIndex=state.scene>0?state.scene:1;boundarySignature='';stopSequence();}
    const pairs=JSON.stringify([state.selected,scenes.map(s=>[s.index,s.title])]);
    if(pairSignature!==pairs){pairSignature=pairs;pair.replaceChildren();for(const s of scenes)if(scenes.some(p=>p.index===s.index-1)){const o=document.createElement('option');o.value=s.index;o.textContent=`${s.index} → ${s.index+1} · ${s.title}`;pair.append(o);}}
    pair.value=String(boundaryIndex);pair.disabled=scenes.length<2||state.busy;
    $('boundary-review').hidden=scenes.length<2;
    const sig=JSON.stringify([state.selected,state.scene,scenes.map(s=>{const t=viewedTake(s);return [s.index,s.title,s.status,s.accepted_take_id,t?.id,t?.video_url,t?.stale,t?.metadata?.duration,!!window.studioPausedPreview?.(state.selected,s.index)];})]);
    if(signature!==sig){signature=sig;
      const scroll=strip.scrollLeft;strip.replaceChildren();
      for(const scene of scenes){
        const take=viewedTake(scene),card=document.createElement('button');card.type='button';card.className='timeline-card'+(scene.index===state.scene?' active':'');card.setAttribute('aria-current',scene.index===state.scene?'step':'false');
        const thumb=document.createElement('span');thumb.className='timeline-thumb';
        const duration=document.createElement('span');duration.className='timeline-duration';duration.textContent=take?durationText(take.metadata?.duration):(globalThis.studioEnglish?"Not generated yet":"Ещё не снято");
        if(take){const video=document.createElement('video');video.preload='metadata';video.muted=true;video.playsInline=true;video.tabIndex=-1;video.setAttribute('aria-hidden','true');video.src=safeMedia(take.video_url);video.addEventListener('loadedmetadata',()=>{duration.textContent=durationText(video.duration);if(video.duration>0){mediaDurations.set(safeMedia(take.video_url),video.duration);video.currentTime=Math.min(.08,video.duration/2);}});video.addEventListener('error',()=>{video.hidden=true;duration.textContent=(globalThis.studioEnglish?"Video unavailable":"Видео недоступно");});thumb.append(video);}else{const blank=document.createElement('span');blank.textContent=(globalThis.studioEnglish?"No video":"Нет видео");thumb.append(blank);}
        thumb.append(duration);
        const title=document.createElement('strong');title.textContent=`${String(scene.index+1).padStart(2,'0')} · ${scene.title || (globalThis.studioEnglish?"Scene":"Сцена")}`;
        const status=document.createElement('small');status.textContent=`${sceneLabel(scene)}${take?' · '+(take.id===scene.accepted_take_id?(globalThis.studioEnglish?"accepted take":"принятый дубль"):(globalThis.studioEnglish?"take being viewed":"просматриваемый дубль")):''}${take?.stale?(globalThis.studioEnglish?" · outdated":" · устарел"):''}`;
        card.append(thumb,title,status);card.title=title.textContent+' — '+status.textContent;
        card.onclick=()=>{if(state.busy)return;stopSequence();state.scene=scene.index;state.take=take?.id||null;changeTab('scenes');};strip.append(card);
      }
      if(!scenes.length)empty(strip,(globalThis.studioEnglish?"Save the project to see scenes.":"Сохраните проект, чтобы увидеть сцены."));strip.scrollLeft=scroll;
    }
    strip.querySelectorAll('button').forEach(b=>{b.disabled=state.busy;});renderBoundary();
  }
  pair.onchange=()=>{boundaryIndex=Number(pair.value);boundarySignature='';renderBoundary();};
  takeSelect.onchange=()=>{const scene=state.project?.scenes.find(s=>s.index===boundaryIndex);if(!scene)return;chosen.set(key(scene),takeSelect.value);if(scene.index===state.scene){state.take=takeSelect.value;renderTakes();controls();}boundarySignature='';renderTimeline();};
  retryReview.onclick=()=>mutation(async()=>{const scene=state.project?.scenes.find(s=>s.index===boundaryIndex),take=viewedTake(scene);if(!take)return;await projectPost(`/scenes/${boundaryIndex}/review`,{take_id:take.id});});
  $('boundary-review').addEventListener('toggle',()=>{if($('boundary-review').open){boundarySignature='';renderBoundary();}else stopSequence();});
  $('seam-stop').onclick=()=>stopSequence((globalThis.studioEnglish?"Playback stopped.":"Просмотр остановлен."));
  exportSeam.onclick=async()=>{
    const entry=matchingExport();if(!entry||exportSeam.disabled)return;
    const durations=state.project.scenes.filter(s=>s.index<boundaryIndex).map(s=>{const t=acceptedTake(s);return mediaDurations.get(safeMedia(t?.video_url))??t?.metadata?.duration;});
    if(durations.some(d=>!Number.isFinite(d)||d<=0)){notify((globalThis.studioEnglish?"Accepted video durations are not known yet. Wait for thumbnails to load.":"Длительности принятых видео ещё не известны. Дождитесь загрузки миниатюр."),false);return;}
    const at=durations.reduce((a,b)=>a+b,0),projectId=state.selected;
    stopSequence();state.exportViewProject=state.selected;state.exportView=entry.url;state.exportSeam={project:state.selected,id:entry.id,at};changeTab('film');const video=$('film-video');
    try{
      if(video.readyState<1)await new Promise((resolve,reject)=>{const timer=setTimeout(()=>finish(new Error((globalThis.studioEnglish?"Could not load the finished film.":"Не удалось загрузить готовый фильм."))),8000);const ready=()=>finish();const failed=()=>finish(new Error((globalThis.studioEnglish?"The finished film is unavailable.":"Готовый фильм недоступен.")));function finish(error){clearTimeout(timer);video.removeEventListener('loadedmetadata',ready);video.removeEventListener('error',failed);error?reject(error):resolve();}video.addEventListener('loadedmetadata',ready,{once:true});video.addEventListener('error',failed,{once:true});});
      if(state.selected!==projectId||video.dataset.source!==safeMedia(entry.url))return;
      await seek(video,Math.max(0,Math.min(video.duration,at)-2));
      video.scrollIntoView({block:'center',behavior:'smooth'});
      await video.play();
    }catch(error){notify(error.message||(globalThis.studioEnglish?"Press Play on the finished film.":"Нажмите Play на готовом фильме."));}
  };
  async function seek(video,time) {
    video.pause();if(Math.abs(video.currentTime-time)<.01&&!video.seeking)return;
    await new Promise((resolve,reject)=>{const timer=setTimeout(()=>done(new Error((globalThis.studioEnglish?"Seeking did not finish. Try the player controls.":"Перемотка не завершилась. Попробуйте controls плеера."))),8000);const ready=()=>done();const failed=()=>done(new Error((globalThis.studioEnglish?"Could not read the video.":"Не удалось прочитать видео.")));function done(error){clearTimeout(timer);video.removeEventListener('seeked',ready);video.removeEventListener('error',failed);error?reject(error):resolve();}video.addEventListener('seeked',ready,{once:true});video.addEventListener('error',failed,{once:true});video.currentTime=time;});
  }
  $('seam-play').onclick=async()=>{
    stopSequence();const token=sequence;
    if(useUnified){if(!unifiedReady)return;playingSequence=true;$('seam-status').textContent=(globalThis.studioEnglish?"Single video: 2 seconds before and 2 after the join…":"Единый ролик: 2 секунды до стыка и 2 после…");try{await seek(unified,Math.max(0,unifiedBoundary-2));if(token===sequence)await unified.play();}catch(error){if(token===sequence)stopSequence(error.message);}return;}
    if(!leftReady||!rightReady)return;
    playingSequence=true;$('seam-status').textContent=(globalThis.studioEnglish?"End of the previous accepted take…":"Конец предыдущего принятого дубля…");
    try{await Promise.all([seek(left,Math.max(0,left.duration-2)),seek(right,0)]);if(token!==sequence)return;await left.play();}
    catch(error){if(token===sequence)stopSequence(error.message);}
  };
  unified.addEventListener('timeupdate',()=>{if(playingSequence&&useUnified&&unified.currentTime>=Math.min(unified.duration,unifiedBoundary+2))stopSequence((globalThis.studioEnglish?"Join preview finished. The take was not accepted.":"Просмотр стыка завершён. Дубль не принимался."));});
  left.addEventListener('ended',async()=>{if(!playingSequence)return;const token=sequence;$('seam-status').textContent=(globalThis.studioEnglish?"Beginning of the next take being viewed…":"Начало просматриваемого следующего дубля…");try{await right.play();}catch(error){if(token===sequence)stopSequence((globalThis.studioEnglish?"The browser did not start the second video. Press Play on the right.":"Браузер не начал второе видео. Нажмите Play справа."));}});
  right.addEventListener('timeupdate',()=>{if(playingSequence&&right.currentTime>=Math.min(2,right.duration))stopSequence((globalThis.studioEnglish?"Comparison complete. No takes were accepted and the film was not assembled.":"Сравнение завершено. Дубли не принимались, фильм не собирался."));});
  right.addEventListener('ended',()=>{if(playingSequence)stopSequence((globalThis.studioEnglish?"Comparison complete.":"Сравнение завершено."));});
  window.studioReview={render:renderTimeline,stop:stopSequence,openBoundary:()=>{root.hidden=false;$('boundary-review').open=true;renderBoundary();$('boundary-review').scrollIntoView({block:'start',behavior:'smooth'});}};renderTimeline();
})();

$('refine-face').onclick=()=>mutation(async()=>{const take_id=state.take;const take=sceneObject()?.takes?.find(t=>t.id===take_id);const face_reference=await window.studioFaceReference.choose(take);if(face_reference===null)return;await projectPost(`/scenes/${state.scene}/refine-face`,{take_id,...face_reference});notify((globalThis.studioEnglish?"Creating a separate version with face enhancement. The original take is shown for now; the film selection is preserved.":"Создаём отдельную версию с улучшением лица. Пока показан исходный дубль; выбор для фильма сохранён."),false);});
