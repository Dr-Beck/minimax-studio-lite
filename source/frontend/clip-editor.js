'use strict';
const $=id=>document.getElementById(id);
let project=null,busy=false,rangeDirty=true,engineReady=false,selectedVersion=null,preview=false,activeClipProjectCount=null;
function updateEditorWelcome(){
  const intro=document.getElementById('clip-first-run-note'),help=document.getElementById('clip-existing-help');
  if(intro)intro.hidden=activeClipProjectCount!==0;
  if(help)help.hidden=activeClipProjectCount===null||activeClipProjectCount===0;
}
let launchMessage='',launchError='';
let manualPromptDirty=false,manualPromptProject=null,pendingWriterPrompt=null;
const seedChoices=new Map();const seedInput=document.createElement('input');seedInput.value='42';const seedControl=window.StudioSeedControl(seedInput,()=>{if(project)seedChoices.set(project.id,seedControl.values());});
function validSteps(value){return Number.isInteger(value)&&value>=1&&value<=10000;}
function loadStepsChoice(id,saved){const local=Number(localStorage.getItem('clip-steps:'+id));$('generation-steps').value=String(validSteps(local)?local:validSteps(saved)?saved:6);}
$('generation-steps').oninput=()=>{const steps=Number($('generation-steps').value);if(project&&validSteps(steps))localStorage.setItem('clip-steps:'+project.id,String(steps));drawControls();};
function validMegapixels(value){return Number.isFinite(value)&&value>0;}
function loadResolutionChoice(id,saved){const local=Number(localStorage.getItem('clip-resolution:'+id));$('generation-mp').value=String(validMegapixels(local)?local:validMegapixels(saved)?saved:.6);}
$('generation-mp').oninput=()=>{const mp=Number($('generation-mp').value);if(project&&validMegapixels(mp))localStorage.setItem('clip-resolution:'+project.id,String(mp));drawControls();};
const active=j=>['queued','running','cancelling'].includes(j.status);
async function api(path,body){let r;try{r=path==='/api/status?view=1'&&body===undefined&&window.studioViewStatusRead?await window.studioViewStatusRead():await fetch(path,{...(body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}),signal:AbortSignal.timeout(30*60*1000)});}catch(e){throw Error(e.name==='TimeoutError'?(globalThis.studioEnglish?"The server did not respond for 30 minutes.":"Сервер не ответил за 30 минут."):(globalThis.studioEnglish?"Cannot connect to the server.":"Нет связи с сервером."));}const d=await r.json();if(!r.ok){const error=new Error(d.error||(globalThis.studioEnglish?"Could not complete the action":"Не удалось выполнить действие"));error.status=r.status;throw error;}return d;}
function message(text,error=false){text=globalThis.studioMessage?.(text)??text;$('message').textContent=text;$('message').classList.toggle('error',error);$('action-message').textContent=text;$('action-message').hidden=!text;$('action-message').classList.toggle('error',error);if(error)window.studioProgress?.error(text);}
function inProgress(){return busy;}
function rangeValues(){return{start:fieldSeconds('start'),end:fieldSeconds('end')};}
function requestedRange(selection){return Number.isFinite(selection?.requested_start)&&Number.isFinite(selection?.requested_end)?{start:selection.requested_start,end:selection.requested_end}:{start:selection.start,end:selection.end};}
function sameRange(a,b){return !!a&&!!b&&Math.abs(a.start-b.start)<1e-7&&Math.abs(a.end-b.end)<1e-7;}
function matchesSelection(range=rangeValues()){return !!project?.selection&&(sameRange(range,project.selection)||sameRange(range,requestedRange(project.selection)));}
function markRangeDirty(){rangeDirty=!matchesSelection()||!!project?.generation?.needs_prepare;}
function previewRange(){return !rangeDirty&&matchesSelection()?project.selection:rangeValues();}
function currentAgreement(){return project?.agreement||project?.reference_agreement;}
function applyBlockReason(){
  if(!project)return (globalThis.studioEnglish?"Open a video to edit.":"Откройте ролик для обработки.");
  if(project.trashed)return (globalThis.studioEnglish?"Restore the video from trash first.":"Сначала восстановите ролик из корзины.");
  if(inProgress())return (globalThis.studioEnglish?"Wait for the current action to finish.":"Дождитесь завершения текущего действия.");
  if(referenceBlockReason())return referenceBlockReason();
  if(!validSteps(Number($('generation-steps').value)))return (globalThis.studioEnglish?"Generation steps: enter an integer from 1 to 10000.":"Шаги генерации: введите целое число от 1 до 10000.");
  if(!validMegapixels(Number($('generation-mp').value)))return (globalThis.studioEnglish?"MiniMax resolution: enter a positive number of MP.":"Разрешение MiniMax: введите число положительное число Мп.");
  if(!Number.isInteger(project.generation?.steps)&&Number($('generation-steps').value)!==6)return (globalThis.studioEnglish?"Restart Studio to change generation steps.":"Перезапустите Studio, чтобы менять шаги генерации.");
  return '';
}
function drawControls(){if(project){window.studioMusicEditor?.render(project,busy||!!inProgress()||!!project.trashed);window.studioScreenEditor?.render(project,busy||!!inProgress()||!!project.trashed);window.studioRegionEditor?.render(project,busy||!!inProgress()||rangeDirty);}window.studioVideoReferences?.render(project,busy||!!inProgress());window.studioShell.setPageBusy(busy);const locked=!!inProgress()||!!project?.trashed,selection=project?.selection,agreement=currentAgreement(),dirtyText=!!$('feedback').value.trim();
  window.studioClipLora?.update();window.studioClipCharacters?.update();
  for(const id of ['reassemble-version','analyze-version'])if($(id))$(id).disabled=busy||!!inProgress()||!selectedVersion;
  for(const id of ['new-project','editor-close','editor-trash'])if($(id))$(id).disabled=!!inProgress();
  $('projects')?.querySelectorAll('button').forEach(b=>b.disabled=!!inProgress());
  const audio=project?.audio_mode||'original';
  const generation=project?.generation;
  const mp=Number($('generation-mp').value),mpSupported=Number.isFinite(generation?.resolution_mp);
  seedControl.set(seedChoices.get(project?.id)||generation||{seed:42,seed_mode:'random'},locked);
  $('generation-mp').disabled=locked||!mpSupported;
  $('generation-mp').setAttribute('aria-invalid',String(!validMegapixels(mp)));
  $('generation-mp-hint').textContent=project&&!mpSupported?(globalThis.studioEnglish?"Restart Studio to change resolution.":"Перезапустите Studio, чтобы менять разрешение."):(globalThis.studioEnglish?"0.3–1.5 MP. Higher resolution requires more processing and VRAM. The final video size is preserved.":"0,3–1,5 Мп. Больше разрешение — больше нагрузка и расход видеопамяти. Размер итогового ролика сохраняется.");
  const stepsSupported=Number.isInteger(generation?.steps);
  $('generation-steps').disabled=locked||!stepsSupported;
  $('generation-steps-hint').textContent=project&&!stepsSupported?(globalThis.studioEnglish?"Restart Studio to change generation steps.":"Перезапустите Studio, чтобы менять шаги генерации."):(globalThis.studioEnglish?"Turbo LoRA · 6 steps by default. More steps take longer; better quality is not guaranteed.":"Turbo LoRA · по умолчанию 6 шагов. Больше шагов — дольше; улучшение качества не гарантировано.");
  let renderWidth=generation?.width,renderHeight=generation?.height;
  if(project&&mpSupported&&validMegapixels(mp)){const factor=Math.min(1,Math.sqrt(mp*1e6/(project.source.width*project.source.height)));renderWidth=Math.max(64,Math.round(project.source.width*factor/32)*32);renderHeight=Math.max(64,Math.round(project.source.height*factor/32)*32);}
  $('generation-size').textContent=generation?('MiniMax: '+renderWidth+' × '+renderHeight+' · '+(renderWidth*renderHeight/1e6).toFixed(2)+(globalThis.studioEnglish?" MP → result ":" Мп → результат ")+project.source.width+' × '+project.source.height):'';
  const prepared=project?.prepared_prompt;
  const promptReady=!referenceState()?.drafts.size&&!!prepared?.prompt&&JSON.stringify(prepared.agreement)===JSON.stringify(agreement);
  if(manualPromptProject!==project?.id){pendingWriterPrompt=null;manualPromptProject=project?.id;const saved=project?localStorage.getItem('clip-manual-prompt:'+project.id):null;manualPromptDirty=saved!==null;$('manual-prompt').value=saved??(promptReady?prepared.prompt:'');}
  if(pendingWriterPrompt&&promptReady&&JSON.stringify(prepared.agreement)!==pendingWriterPrompt.agreement){
    if($('manual-prompt').value===pendingWriterPrompt.text){$('manual-prompt').value=prepared.prompt;manualPromptDirty=true;localStorage.setItem('clip-manual-prompt:'+project.id,prepared.prompt);}
    pendingWriterPrompt=null;
  }
  if(!manualPromptDirty&&promptReady)$('manual-prompt').value=prepared.prompt;
  $('manual-prompt').disabled=locked||!project;
  for(const mode of ['original','generated']){$('audio-'+mode).checked=audio===mode;$('audio-'+mode).disabled=locked||!project;}
  $('audio-hint').textContent=audio==='original'?(globalThis.studioEnglish?"Only the image changes. The full video audio will be preserved.":"Меняется только изображение. Звук всего ролика сохранится."):(globalThis.studioEnglish?"Describe the desired sound to the writer too, for example, wing flaps. It will replace the original sound only within the section.":"Опишите сценаристу и нужный звук: например, взмах крыльев. Он заменит исходный звук только внутри участка.");
  for(const id of ['select-range','start','duration','end','end-second-back','end-second-forward','start-frame-back','start-frame-forward','end-frame-back','end-frame-forward','clip-project-select'])$(id).disabled=locked;
  for(const length of [5,10,15]){$('duration-'+length).disabled=locked||length>clipDuration();$('duration-'+length).setAttribute('aria-pressed',String(Number(chosenDuration().toFixed(6))===length));}
  $('duration').setAttribute('aria-invalid',String(!validDurationChoice()));
  const preciseLength=Number(chosenDuration().toFixed(6));$('duration-help').hidden=!(preciseLength>15);$('duration-help').textContent=preciseLength>15?(globalThis.studioEnglish?"You can edit up to 15 seconds per run. Process longer sections in parts: after each result, choose “Continue from this version”.":"За один запуск можно изменить до 15 секунд. Длинный участок обработайте частями: после каждого результата выберите «Продолжить с этой версии»."):validDurationChoice()&&!Number.isInteger(preciseLength)?(globalThis.studioEnglish?"Exact duration of ":"Точная длительность ")+preciseLength+(globalThis.studioEnglish?" s preserved. The 5 / 10 / 15 buttons set whole seconds.":" с сохранена. Кнопки 5 / 10 / 15 задают целые секунды."):(globalThis.studioEnglish?"Choose an integer between 2 and 15. The end is set automatically.":"Выберите целое число от 2 до 15. Конец участка определяется автоматически.");
  $('clip-project-select').disabled=!!inProgress();$('show-trash').disabled=!!inProgress();$('open-trash').disabled=!!inProgress();$('open-trash').textContent=$('show-trash').checked?(globalThis.studioEnglish?"Back to projects":"Вернуться к проектам"):(globalThis.studioEnglish?"Trash":"Корзина");
  for(const id of ['open-local','open-path','local-path'])$(id).disabled=!!inProgress();
  $('continue-version').disabled=locked||!selectedVersion;
  const range=rangeValues(),rangeOK=validRange(range);
  const referenceBlocked=referenceBlockReason()||referenceMissingReason();
  $('send').disabled=locked||!project||!rangeOK||!dirtyText||!!referenceBlockReason();
  $('feedback').disabled=!!project?.trashed;
  $('chat-hint').textContent=locked?(globalThis.studioEnglish?"You can write your next message while the action runs.":"Можно написать следующее сообщение, пока выполняется действие."):!selection||rangeDirty?(globalThis.studioEnglish?"Selected frames will be prepared automatically when you send the message.":"Выбранные кадры подготовятся автоматически при отправке сообщения."):'';
  if(referenceBlocked&&!locked)$('chat-hint').textContent=referenceBlocked;
  $('face-refine').disabled=locked;
  $('refine-face').disabled=locked||!selectedVersion;
  const blocked=applyBlockReason();
  $('apply').disabled=!!blocked;$('apply').title=blocked;
  $('apply-block-reason').textContent=blocked;$('apply-block-reason').hidden=!blocked||!!inProgress();
  $('restore-agreed-range').hidden=!(rangeDirty&&selection&&agreement?.ready&&agreement.selection===selection.signature);
  $('restore-agreed-range').disabled=locked;
  $('range-change-notice').hidden=$('restore-agreed-range').hidden;
  $('prepare-changed-range').disabled=locked||dirtyText||!rangeOK||!!referenceBlocked;
  $('range-change-text').textContent=selection?(globalThis.studioEnglish?"Was ":"Было ")+timeCode(selection.start)+'–'+timeCode(selection.end)+(globalThis.studioEnglish?". Now ":". Теперь ")+timeCode(range.start)+'–'+timeCode(range.end)+(globalThis.studioEnglish?". The prepared prompt refers to the previous frames.":". Готовый промпт относится к прежним кадрам."):'';
  $('range-change-help').textContent=dirtyText?(globalThis.studioEnglish?"There is a draft in the message field. Send it to the writer for the new section or clear it to transfer the previous edit.":"В поле сообщения есть черновик. Отправьте его сценаристу для нового участка или очистите поле, чтобы перенести прежнюю правку."):(globalThis.studioEnglish?"Restore the previous boundaries or prepare the same edit for the new frames. Click “Create edited video” to start.":"Можно вернуть прежние границы или подготовить ту же правку для новых кадров. Запуск — по кнопке «Создать исправленное видео».");
  $('generation-steps').setAttribute('aria-invalid',String(!validSteps(Number($('generation-steps').value))));
  $('apply').textContent=launchMessage?(globalThis.studioEnglish?"Preparing to start…":"Подготовка к запуску…"):project?.jobs.some(active)?(globalThis.studioEnglish?"Working…":"Выполняется…"):(globalThis.studioEnglish?"Create edited video":"Создать исправленное видео");
  $('agreement').textContent=!selection?(globalThis.studioEnglish?"Select a section and write to the writer.":"Выберите участок и напишите сценаристу."):rangeDirty?(globalThis.studioEnglish?"Boundaries changed. Send the writer a message for the new section.":"Границы изменены. Отправьте сообщение сценаристу для нового участка."):dirtyText?(globalThis.studioEnglish?"Send the writer a message before applying.":"Отправьте сообщение сценаристу перед применением."):agreement?.ready&&!agreement?.question?(globalThis.studioEnglish?"Edit agreed. Ready to start.":"Правка согласована. Можно запускать."):agreement?.question?(globalThis.studioEnglish?"The writer is waiting for your answer.":"Сценарист ждёт вашего ответа."):project?.messages.length?(globalThis.studioEnglish?"Edit conditions changed. Write to the writer to agree on them again.":"Условия правки изменились. Напишите сценаристу, чтобы согласовать их заново."):(globalThis.studioEnglish?"Describe what you want to change.":"Опишите, что хотите изменить.");
  $('apply-summary').textContent=selection&&!rangeDirty?`${timeCode(selection.start)}–${timeCode(selection.end)}${(globalThis.studioEnglish?" s · ":" с · ")}${audio==='generated'?(globalThis.studioEnglish?"New audio inside the section":"Новый звук внутри участка"):(globalThis.studioEnglish?"Original audio":"Исходный звук")}${(globalThis.studioEnglish?" · Output: full video":" · На выходе полный ролик")}`:'';
  if(project?.jobs.some(active))$('agreement').textContent=globalThis.studioMessage?.(project.jobs.find(active).message)??project.jobs.find(active).message;
  else if(agreement?.ready&&!agreement?.question&&!rangeDirty&&!dirtyText)$('agreement').textContent=promptReady?(globalThis.studioEnglish?"Prompt ready. Click the button to start generation and assembly.":"Промпт готов. Нажмите кнопку — начнётся генерация и сборка."):(globalThis.studioEnglish?"Edit agreed. The button prepares the prompt, then starts generation and assembly.":"Правка согласована. По кнопке сценарист подготовит промпт, затем начнутся генерация и сборка.");
  const job=project?.jobs.find(active)||project?.jobs.at(-1);
  const failed=!launchMessage&&job&&['failed','interrupted','cancelled'].includes(job.status);
  const status=$('apply-status');status.textContent=launchError||launchMessage||(job?(failed?(globalThis.studioEnglish?"Stopped: ":"Остановлено: "):'')+(globalThis.studioMessage?.(job.message)??job.message):'');
  status.hidden=!status.textContent;status.classList.toggle('error',!!launchError||!!failed);
  $('apply-progress').hidden=!launchMessage&&!project?.jobs.some(active);
  if(!launchMessage&&active(job||{})&&Number.isFinite(job.progress))$('apply-progress').value=job.progress;
  else $('apply-progress').removeAttribute('value');
  if(launchError||failed)$('agreement').textContent=(globalThis.studioEnglish?"The last attempt did not finish. The reason is shown below.":"Последняя попытка не завершилась. Причина указана ниже.");
  else if(agreement?.ready&&!engineReady&&!inProgress())$('agreement').textContent+=(globalThis.studioEnglish?" MiniMax will start automatically.":" MiniMax запустится автоматически.");
  drawReferenceControls();drawTimeline();
}
function render(){if(!project)return;window.studioScreenEditor?.render(project,!!inProgress()||busy);window.studioRegionEditor?.render(project,!!inProgress()||busy||rangeDirty);window.studioClipLora?.update();window.studioClipCharacters?.update();drawHistory();$('workspace').hidden=false;$('empty').hidden=true;$('title').textContent=(globalThis.studioEnglish?"Source":"Исходник");$('editor-project-title').textContent=project.title;
  $('source-info').textContent=`${timeCode(project.source.duration)} · ${project.source.width} × ${project.source.height} · ${project.source.fps.toFixed(3)}${(globalThis.studioEnglish?" fps":" кадров/с")}`;
  if($('source-video').getAttribute('src')!==project.source.url)$('source-video').src=project.source.url;
  const log=$('messages'),signature=JSON.stringify(project.messages);if(log.dataset.signature!==signature){log.dataset.signature=signature;log.replaceChildren();for(const item of project.messages){const div=document.createElement('div');div.className='bubble '+item.role;const who=document.createElement('strong');who.textContent=item.role==='user'?(globalThis.studioEnglish?"You":"Вы"):(globalThis.studioEnglish?"Writer":"Сценарист");const text=document.createElement('span');text.textContent=item.text;div.append(who,text);if(item.selection!==project.selection?.signature){const old=document.createElement('small');old.textContent=(globalThis.studioEnglish?"Previous selection history":"История предыдущего выделения");div.append(old);}log.append(div);}log.scrollTop=log.scrollHeight;}
  $('discussion-archive').hidden=!(project.discussions||[]).length;const history=$('discussion-history'),hs=JSON.stringify(project.discussions||[]);if(history.dataset.signature!==hs){history.dataset.signature=hs;history.replaceChildren();for(const [i,d] of (project.discussions||[]).entries()){const box=document.createElement('details'),title=document.createElement('summary');title.textContent=(globalThis.studioEnglish?"Discussion ":"Обсуждение ")+(i+1);box.append(title);for(const m of d.messages){const p=document.createElement('p');p.textContent=(m.role==='user'?(globalThis.studioEnglish?"You: ":"Вы: "):(globalThis.studioEnglish?"Writer: ":"Сценарист: "))+m.text;box.append(p);}history.append(box);}}
  const job=project.jobs.find(active)||project.jobs.at(-1);$('job-panel').hidden=!job;$('job-heading').textContent=job&&active(job)?(globalThis.studioEnglish?"In progress":"Выполняется"):(globalThis.studioEnglish?"Last action":"Последнее действие");$('job-status').textContent=(globalThis.studioMessage?.(job?.message)??job?.message)||'';$('cancel-job').hidden=!job||!active(job);$('recover-job').hidden=true;
  $('cancel-job').onclick=()=>perform(async()=>{await api('/api/jobs/'+job.id+'/cancel',{});await refresh();});$('recover-job').onclick=()=>perform(async()=>{await api('/api/jobs/'+job.id+'/reconnect',{});await refresh();});
  const recoveries=$('recoveries');recoveries.replaceChildren();for(const j of project.jobs.filter(j=>['interrupted','failed','cancelled'].includes(j.status)&&(j.engine_prompt_completed||j.submitted||j.sample_recovery_available||j.recovery_available||(Array.isArray(j.partial_sampler_recovery)&&j.partial_sampler_recovery.length)))){
    const finished=(project.versions||[]).some(v=>v.id===(j.result_take_id||j.take_id));if(finished)continue;
    const saved=j.sample_recovery_available||j.recovery_available||(Array.isArray(j.partial_sampler_recovery)&&j.partial_sampler_recovery.length);
    const row=document.createElement('p'),label=document.createElement('span'),button=document.createElement('button');label.textContent=saved?(globalThis.studioEnglish?"Unfinished take: ":"Незавершённый дубль: "):'';
    button.type='button';button.textContent=j.engine_prompt_completed?(globalThis.studioEnglish?"Retry assembly":"Повторить сборку"):j.sample_recovery_available?(globalThis.studioEnglish?"Finish take":"Закончить дубль"):saved?(globalThis.studioEnglish?"Continue generating take":"Продолжить генерацию дубля"):(globalThis.studioEnglish?"Check job":"Проверить задание");button.disabled=!!inProgress();
    button.onclick=()=>perform(async()=>{await api('/api/jobs/'+encodeURIComponent(j.id)+'/reconnect',{});await refresh();});row.append(label,button);
    if(saved){const discard=document.createElement('button');discard.type='button';discard.textContent=(globalThis.studioEnglish?"Do not continue · delete cache":"Не продолжать · удалить кэш");discard.disabled=!!inProgress();discard.onclick=()=>perform(async()=>{const result=await api('/api/jobs/'+encodeURIComponent(j.id)+'/discard-recovery',{});await refresh();if(result.deferred)throw Error((globalThis.studioEnglish?"The cache is in use or the engine is unavailable. Try again.":"Кэш пока используется или движок недоступен. Попробуйте ещё раз."));});row.append(document.createTextNode(' '),discard);}
    recoveries.append(row);
  }
  $('branches').replaceChildren();for(const j of project.jobs.filter(j=>j.result_project_id)){const b=document.createElement('button');b.textContent=(globalThis.studioEnglish?"Open branch with saved edits":"Открыть ветку с сохранёнными правками");b.disabled=!!inProgress();b.onclick=()=>perform(async()=>{await listing();await open(j.result_project_id);});$('branches').append(b);}
  $('results').hidden=!project.versions.length;$('versions').replaceChildren();if(project.versions.length){selectedVersion=project.versions.find(v=>v.id===selectedVersion)?.id||project.versions.at(-1).id;for(const [i,v] of project.versions.entries()){const b=document.createElement('button');b.textContent=`${(globalThis.studioEnglish?"Version ":"Версия ")}${i+1}${v.face_refine?.status==='completed'?' · faceRefine':''} · ${timeCode(v.result.selection.start)}–${timeCode(v.result.selection.end)}${(globalThis.studioEnglish?" s":" с")}`;b.onclick=()=>{selectedVersion=v.id;render();};b.setAttribute('aria-pressed',v.id===selectedVersion);$('versions').append(b);const info=document.createElement('button');info.textContent=(globalThis.studioEnglish?"Prompt / Script":"Промпт / Сценарий");info.onclick=()=>studioShell.showTakeRecipe(project.id,v.id,repeatVersion);const repeat=document.createElement('button');repeat.textContent=(globalThis.studioEnglish?"Regenerate":"Перегенерировать");repeat.disabled=!!inProgress();repeat.onclick=()=>repeatVersion(v.id);$('versions').append(info,repeat);}const v=project.versions.find(v=>v.id===selectedVersion);if($('result-video').getAttribute('src')!==v.result.url)$('result-video').src=v.result.url;$('download').href=v.result.url;$('result-path').textContent=v.result.saved_path?(globalThis.studioEnglish?"Saved on disk: ":"Сохранено на диске: ")+v.result.saved_path:(v.result.save_warning||(globalThis.studioEnglish?"The video is saved in the project. “Download” saves a separate copy.":"Ролик сохранён в проекте. Кнопка «Скачать» сохраняет отдельную копию."));const sound=v.result.audio_policy==='generated_window'?(globalThis.studioEnglish?"New audio inside the section; original audio outside it.":"В участке новый звук, за его пределами — исходный."):(globalThis.studioEnglish?"Original audio preserved.":"Исходный звук сохранён.");$('result-info').textContent=`${(globalThis.studioEnglish?"Full video ":"Полный ролик ")}${timeCode(v.result.duration)}. ${sound}${(globalThis.studioEnglish?" Edited section ":" Изменён участок ")}${timeCode(v.result.selection.start)}–${timeCode(v.result.selection.end)}${(globalThis.studioEnglish?" s.":" с.")}`;}
  const result=project.versions.find(v=>v.id===selectedVersion)?.result;
  if(result?.resize_policy==='rtx')$('result-info').textContent+=(globalThis.studioEnglish?" The insert was enlarged to source size using RTX.":" Вставка увеличена до размера исходника через RTX.");
  if(result?.resize_policy==='cached_rtx')$('result-info').textContent+=(globalThis.studioEnglish?" A previously enlarged RTX insert was used.":" Использована ранее увеличенная вставка RTX.");
  if(result?.resize_policy==='cpu_lanczos')$('result-info').textContent+=(globalThis.studioEnglish?" Standard scaling was used.":" Применено обычное масштабирование.")+(result.resize_reason?' '+result.resize_reason:'');
  const geometry=result?.geometry;
  const color=result?.color_match;
  if(color?.status==='corrected')$('result-info').textContent+=(globalThis.studioEnglish?" Color and brightness matched to the source.":" Цвет и яркость подогнаны по исходнику.");
  if(color?.status==='matched')$('result-info').textContent+=(globalThis.studioEnglish?" Color is already close to the source.":" Цвет уже близок к исходнику.");
  if(color?.temporal?.status==='corrected')$('result-info').textContent+=(globalThis.studioEnglish?" Brightness jumps corrected: ":" Скорректированы скачки яркости: ")+color.temporal.corrected_frames+(globalThis.studioEnglish?" frames.":" кадров.");
  if(color?.temporal?.status==='protected')$('result-info').textContent+=' '+(globalThis.studioMessage?.(color.temporal.reason)??color.temporal.reason);
  if(color?.temporal?.status==='skipped')$('result-info').textContent+=(globalThis.studioEnglish?" Frame-by-frame correction skipped: ":" Покадровая коррекция пропущена: ")+(globalThis.studioMessage?.(color.temporal.reason)??color.temporal.reason);
  if(['skipped','failed'].includes(color?.status))$('result-info').textContent+=(globalThis.studioEnglish?" Automatic color correction skipped: ":" Автокоррекция цвета пропущена: ")+(globalThis.studioMessage?.(color.reason)??color.reason);
  if(geometry?.status==='corrected')$('result-info').textContent+=(globalThis.studioEnglish?" Insert geometry aligned to the source.":" Геометрия вставки выровнена по исходнику.");
  if(geometry?.status==='uncertain')$('result-info').textContent+=(globalThis.studioEnglish?" Automatic geometry alignment failed: ":" Автоматически выровнять геометрию не удалось: ")+(globalThis.studioMessage?.(geometry.reason)??geometry.reason);
  renderReferences();drawControls();window.studioClipExtension?.render(project);
}
async function refresh(){if(!project)return;const id=project.id,fresh=await api('/api/clip-edits/'+id);if(project?.id!==id||fresh.revision<project.revision)return;const before=project.jobs,previousCount=project.versions.length;project=fresh;
  const prepared=project.jobs.some(j=>j.clip_prepare&&j.status==='completed'&&!before.some(old=>old.id===j.id&&old.status==='completed'));
  const branch=project.jobs.find(j=>j.result_project_id&&j.status==='completed'&&!before.some(old=>old.id===j.id&&old.status==='completed'));
  if(branch){await listing();await open(branch.result_project_id);return;}
  if(prepared)showSelection();
  if(project.versions.length>previousCount)selectedVersion=project.versions.at(-1).id;
  const analysis=project.jobs.filter(j=>j.analysis&&j.status==='completed').at(-1);
  if($('analysis-panel')){$('analysis-panel').hidden=!analysis;if(analysis){const a=analysis.analysis;$('analysis-summary').textContent=JSON.stringify({brightness:a.brightness,audio:a.audio,listening_performed:false},null,2);$('analysis-report').href='/media/'+project.id+'/analyses/'+analysis.id+'.json';}}
  render();
}
function showSelection(){if(!project.selection)return;const range=requestedRange(project.selection);putRange(range.start,range.end);rangeDirty=!!project.generation?.needs_prepare;}
$('restore-agreed-range').onclick=()=>{
  if(inProgress()||project?.trashed||!project?.selection||!project.agreement?.ready||project.agreement.selection!==project.selection.signature)return;
  stopPreview(true);showSelection();fitTimeline();seekSource(project.selection.start);drawControls();
  message((globalThis.studioEnglish?"Agreed section restored. Generation settings are preserved.":"Вернули согласованный участок. Настройки генерации сохранены."));
};
async function perform(fn,propagate=false){if(busy){if(propagate)throw Error((globalThis.studioEnglish?"Wait for the current action to finish.":"Дождитесь завершения текущего действия."));return;}busy=true;drawControls();try{await fn();message('');}catch(e){message(e.message,true);if(propagate)throw e;}finally{busy=false;drawControls();}}
async function open(id){launchError='';launchMessage='';project=await api('/api/clip-edits/'+id);rangeDirty=!project.selection||!!project.generation?.needs_prepare;selectedVersion=null;$('face-refine').checked=localStorage.getItem('clip-face-refine:'+id)==='true';loadStepsChoice(id,project.generation?.steps);loadResolutionChoice(id,project.generation?.resolution_mp);stopPreview(true);timelineView=null;
  if(project.selection)showSelection();else putRange(0,Math.min(10,Math.floor(clipDuration())));
  $('timeline-fit').onclick();$('feedback').value=localStorage.getItem('clip-edit-note:'+id)||'';localStorage.setItem('clip-edit-last',id);$('import-options').open=false;document.body.classList.add('has-project');$('clip-project-select').value=id;setEditorProjectsOpen(false);render();const opened=project.id;try{const disk=await api('/api/clip-edits/'+opened+'/storage');if(project?.id===opened)$('storage-info').textContent=(project.source.storage_mode==='linked'?(globalThis.studioEnglish?"Source linked without copying. Versions and history use ":"Исходник подключён без копирования. Версии и история занимают "):(globalThis.studioEnglish?"Copy, versions and history use ":"Копия, версии и история занимают "))+(disk.bytes/1024**3).toFixed(2)+(globalThis.studioEnglish?" GB. Free ":" ГБ. Свободно ")+(disk.free_bytes/1024**3).toFixed(1)+(globalThis.studioEnglish?" GB.":" ГБ.");}catch(e){message(e.message,true);}}
async function listing(){const trash=$('show-trash').checked;const data=await api('/api/clip-edits'+(trash?'?trashed=1':''));const active=trash?await api('/api/clip-edits'):data;activeClipProjectCount=active.projects.length;updateEditorWelcome();historyProjects=data.projects;$('clip-project-select').replaceChildren(new Option((globalThis.studioEnglish?"Choose video":"Выберите ролик"),''));for(const p of data.projects)$('clip-project-select').append(new Option(p.title,p.id));if(project)$('clip-project-select').value=project.id;drawHistory();return data.projects;}
$('clip-project-select').onchange=()=>{if($('clip-project-select').value)perform(()=>open($('clip-project-select').value));};
for(const mode of ['original','generated'])$('audio-'+mode).onchange=()=>perform(async()=>{project=await api('/api/clip-edits/'+project.id+'/audio',{revision:project.revision,audio_mode:mode});render();});
// Timeline times are numeric internally; formatted fields never discard frame precision.
let timelineView=null,timelineRange=null,railDrag=null,previewTimer=null,previewFrame=null,previewEpoch=0,pendingPreviewPlay=null;
function timeCode(seconds){
  if(!Number.isFinite(seconds))return '';
  const ticks=Math.max(0,Math.round(seconds*1000)),minutes=Math.floor(ticks/60000),secs=Math.floor(ticks%60000/1000),fraction=ticks%1000;
  return String(minutes).padStart(2,'0')+':'+String(secs).padStart(2,'0')+(fraction?'.'+(fraction%10?String(fraction).padStart(3,'0'):String(fraction/10).padStart(2,'0')):'');
}
function readTime(value){
  const text=String(value).trim().replace(',','.');
  if(!/^\d+(?::\d{1,2}){0,2}(?:\.\d{1,6})?$/.test(text))return NaN;
  const parts=text.split(':').map(Number);if(parts.slice(1).some(n=>n>=60))return NaN;
  return parts.reduce((total,n)=>total*60+n,0);
}
function fieldSeconds(id){const field=$(id);return field.value===field.dataset.timeLabel?Number(field.dataset.seconds):readTime(field.value);}
function putTime(id,seconds){const field=$(id);field.value=timeCode(seconds);field.dataset.seconds=String(seconds);field.dataset.timeLabel=field.value;}
function putRange(start,end,length=end-start){putTime('start',start);putTime('end',end);timelineRange={start,end};const field=$('duration');field.value=String(Number(length.toFixed(6)));field.dataset.seconds=String(length);field.dataset.timeLabel=field.value;field.step=Number.isInteger(Number(field.value))?'1':'any';}
function chosenDuration(){const field=$('duration');return field.value===field.dataset.timeLabel?Number(field.dataset.seconds):Number(field.value);}
function validDurationChoice(){const field=$('duration'),length=chosenDuration();return Number.isFinite(length)&&length>=2-1e-7&&length<=15+1e-7&&(Number.isInteger(length)||field.value===field.dataset.timeLabel);}
const clipDuration=()=>{const source=project?.source;if(!source)return 0;const duration=Number(source.video_duration),rawFormatStart=Number(source.format_start??0),formatStart=Number.isFinite(rawFormatStart)?rawFormatStart:0,videoStart=Number(source.video_start??formatStart);return Number.isFinite(duration)&&duration>0?Math.max(0,duration+(Number.isFinite(videoStart)?videoStart:formatStart)-formatStart):0;};
const clipFrame=()=>1/(project?.source.fps||24);
const bounded=(n,low,high)=>Math.max(low,Math.min(high,n));
function validRange(r=rangeValues()){const length=r.end-r.start;return validDurationChoice()&&Number.isFinite(r.start)&&Number.isFinite(r.end)&&r.start>=0&&r.end<=clipDuration()+.0001&&length>=2-.0001&&length<=15+.0001;}
let internalSeek=null;
function seekSource(seconds){const video=$('source-video');if(video.readyState>=1){internalSeek=bounded(seconds,0,Math.max(0,clipDuration()-clipFrame()));video.currentTime=internalSeek;}}
function followManualSeek(){const video=$('source-video');if(internalSeek!==null&&Math.abs(video.currentTime-internalSeek)<.001){internalSeek=null;return;}internalSeek=null;if(preview||inProgress()||!project||project.trashed||!validDurationChoice())return;const length=bounded(chosenDuration(),2,15),start=bounded(video.currentTime,0,Math.max(0,clipDuration()-length));putRange(start,start+length,length);markRangeDirty();fitTimeline();drawControls();}
function stopPreview(pause=false){
  preview=false;previewEpoch++;clearTimeout(previewTimer);previewTimer=null;
  if(previewFrame!=null&&$('source-video').cancelVideoFrameCallback)$('source-video').cancelVideoFrameCallback(previewFrame);
  previewFrame=null;if(pause)$('source-video').pause();updatePreviewLabel();
}
function updatePreviewLabel(){
  $('preview-range').textContent=preview?(globalThis.studioEnglish?"■ Stop":"■ Стоп"):(globalThis.studioEnglish?"▶ Section":"▶ Участок");
  $('preview-range').setAttribute('aria-pressed',String(preview));
  const range=previewRange();$('preview-mode').textContent=preview?(globalThis.studioEnglish?"Repeat only ":"Повтор только ")+timeCode(range.start)+' → '+timeCode(range.end)+(globalThis.studioEnglish?". Use the player controls to return to normal playback.":". Кнопки самого плеера вернут обычный просмотр."):(globalThis.studioEnglish?"Normal playback. The repeat button plays only the selected section.":"Обычный просмотр. Кнопка повтора проигрывает только выделенный фрагмент.");
}
function updatePlayhead(){
  const time=$('source-video').currentTime||0,view=timelineView||{start:0,end:clipDuration()||1};
  $('timeline-current').textContent=(globalThis.studioEnglish?"Frame ":"Кадр ")+timeCode(time);
  $('timeline-playhead').style.left=bounded((time-view.start)/(view.end-view.start)*100,0,100)+'%';
}
function drawTimeline(){
  const range=rangeValues(),total=clipDuration(),view=timelineView||{start:0,end:total||1},width=view.end-view.start,ok=validRange(range),locked=!!inProgress()||!!project?.trashed;
  const percent=n=>bounded((n-view.start)/width*100,0,100);
  const left=Number.isFinite(range.start)?percent(range.start):0,right=Number.isFinite(range.end)?percent(range.end):left;
  $('selected-bar').style.left=left+'%';$('selected-bar').style.width=Math.max(0,right-left)+'%';
  $('range-start-handle').style.left=left+'%';$('range-end-handle').style.left=right+'%';
  for(const [id,value,label] of [['range-start-handle',range.start,(globalThis.studioEnglish?"Start":"Начало")],['range-end-handle',range.end,(globalThis.studioEnglish?"End":"Конец")],['selected-bar',range.start,(globalThis.studioEnglish?"Section":"Участок")]]){
    const node=$(id);node.setAttribute('aria-valuemin','0');node.setAttribute('aria-valuemax',String(total));node.setAttribute('aria-valuenow',String(Number.isFinite(value)?value:0));node.setAttribute('aria-valuetext',label+' '+timeCode(value));node.setAttribute('aria-disabled',String(locked));node.tabIndex=locked?-1:0;
  }
  $('timeline-from').textContent=timeCode(view.start);$('timeline-to').textContent=timeCode(view.end);
  $('timeline-selection').textContent=ok?(rangeDirty?(globalThis.studioEnglish?"Selected: ":"Выделено: "):(globalThis.studioEnglish?"Requested: ":"Запрошено: "))+timeCode(range.start)+' → '+timeCode(range.end)+' · '+Number(chosenDuration().toFixed(6))+(globalThis.studioEnglish?" s":" с"):(globalThis.studioEnglish?"Select 2–15 seconds. Enter time as 05:00 for five minutes.":"Выберите 2–15 секунд. Время вводится как 05:00 — пять минут.");
  $('range-status').textContent=ok?(globalThis.studioEnglish?"Section: ":"Участок: ")+timeCode(range.start)+'–'+timeCode(range.end):(globalThis.studioEnglish?"Enter a valid start time and a duration between 2 and 15 seconds.":"Введите корректное начало и длительность от 2 до 15 секунд.");
  const selection=project?.selection,rounded=selection&&!rangeDirty&&matchesSelection(range)&&!sameRange(range,selection);
  $('range-rounding').hidden=!rounded;$('range-rounding').textContent=rounded?(globalThis.studioEnglish?"Frame boundaries: ":"По кадрам: ")+timeCode(selection.start)+' → '+timeCode(selection.end)+' · '+selection.duration.toFixed(3)+(globalThis.studioEnglish?" s. Playback and processing use these boundaries.":" с. Просмотр и обработка используют эти границы."):'';
  $('select-range').disabled=locked||!ok;$('preview-range').disabled=!ok||$('source-video').readyState<1;
  $('timeline-fit').disabled=!ok;
  for(const id of ['shift-back','shift-forward','timeline-position'])$(id).disabled=locked||!ok;
  $('timeline-position').max=String(Math.max(0,total-(range.end-range.start||5)));$('timeline-position').step='any';$('timeline-position').value=String(Number.isFinite(range.start)?range.start:0);
  $('timeline-position').setAttribute('aria-valuetext',(globalThis.studioEnglish?"Section start ":"Начало участка ")+timeCode(range.start));
  updatePreviewLabel();updatePlayhead();
}
function changeWindow(start,end,seek,length=end-start){stopPreview(true);putRange(start,end,length);markRangeDirty();seekSource(seek);if(timelineView&&!railDrag&&(start<timelineView.start||end>timelineView.end))fitTimeline();drawControls();}
function changeBoundary(which,value){
  if(inProgress()||project?.trashed||!Number.isFinite(value))return;
  const old=timelineRange||{start:0,end:5},total=clipDuration(),length=bounded(old.end-old.start,2,15);
  let start=old.start,end=old.end;
  if(which==='start'){start=bounded(value,0,Math.max(0,total-2));if(end-start<2||end-start>15)end=Math.min(total,start+length);}
  else{end=bounded(value,2,total);if(end-start<2||end-start>15)start=Math.max(0,end-length);}
  changeWindow(start,end,which==='start'?start:end-clipFrame());
}
function moveWindow(start){
  if(inProgress()||project?.trashed||!Number.isFinite(start)||!validDurationChoice())return;
  const length=bounded(chosenDuration(),2,15);
  start=bounded(start,0,Math.max(0,clipDuration()-length));changeWindow(start,start+length,start,length);
}
function setDuration(length){if(inProgress()||project?.trashed||!Number.isInteger(length)||length<2||length>15||length>clipDuration())return;const start=bounded(rangeValues().start,0,clipDuration()-length);if(Number.isFinite(start))changeWindow(start,start+length,start,length);}
function dragBoundary(which,value){
  const old=timelineRange||rangeValues(),length=bounded(Math.round(which==='start'?old.end-value:value-old.start),2,15);
  if(which==='end'&&value>=clipDuration()-1e-7){const end=clipDuration();changeWindow(Math.max(0,end-length),end,end-clipFrame(),length);return;}
  const start=which==='start'?bounded(old.end-length,0,clipDuration()-length):bounded(old.start,0,clipDuration()-length);
  changeWindow(start,start+length,which==='start'?start:start+length-clipFrame(),length);
}
function ensureLoop(){
  if(!preview)return;const video=$('source-video'),range=previewRange();
  if(!validRange(range)){stopPreview(true);return;}
  if(video.currentTime>=range.end-clipFrame()/2||video.currentTime<range.start-clipFrame()){
    video.currentTime=range.start;
    if(video.paused)playPreview();
  }
  clearTimeout(previewTimer);
  if(!video.paused)previewTimer=setTimeout(ensureLoop,Math.max(10,(range.end-video.currentTime-clipFrame()/2)*1000/(video.playbackRate||1)));
}
function watchFrames(){if(!preview||previewFrame!=null||!$('source-video').requestVideoFrameCallback)return;previewFrame=$('source-video').requestVideoFrameCallback(()=>{previewFrame=null;ensureLoop();updatePlayhead();watchFrames();});}
function playPreview(){
  const epoch=previewEpoch;if(pendingPreviewPlay?.epoch===epoch)return;
  const pending={epoch};pendingPreviewPlay=pending;
  let started;try{started=$('source-video').play();}catch(error){started=Promise.reject(error);}
  Promise.resolve(started).then(()=>{if(preview&&previewEpoch===epoch){ensureLoop();watchFrames();}},error=>{if(preview&&previewEpoch===epoch){stopPreview();message(error.message,true);}}).finally(()=>{if(pendingPreviewPlay===pending)pendingPreviewPlay=null;});
}
$('start').oninput=()=>{const start=readTime($('start').value);if(Number.isFinite(start)&&validDurationChoice())putTime('end',start+chosenDuration());markRangeDirty();stopPreview(true);drawControls();};
$('start').onchange=()=>{const start=readTime($('start').value);if(!Number.isFinite(start)){message((globalThis.studioEnglish?"Enter time as 05:00 or 05:00.50.":"Введите время как 05:00 или 05:00.50."),true);return;}moveWindow(start);};
$('end').oninput=()=>{rangeDirty=true;stopPreview(true);drawControls();};
$('end').onchange=()=>{const end=readTime($('end').value);if(!Number.isFinite(end)){message((globalThis.studioEnglish?"Enter time as 05:00 or 05:00.50.":"Введите время как 05:00 или 05:00.50."),true);return;}changeBoundary('end',end);};
$('duration').oninput=()=>{const length=Number($('duration').value),start=fieldSeconds('start');if(Number.isInteger(length)&&length>=2&&length<=15&&Number.isFinite(start))putTime('end',start+length);markRangeDirty();if(!validDurationChoice())rangeDirty=true;stopPreview(true);drawControls();};
$('duration').onchange=()=>{const length=Number($('duration').value);if(!Number.isInteger(length)||length<2||length>15){message(length>15?(globalThis.studioEnglish?"Duration: enter an integer between 2 and 15. Process longer sections in parts using “Continue from this version”.":"Длительность: введите целое число от 2 до 15. Длинный участок обработайте частями через «Продолжить с этой версии»."):(globalThis.studioEnglish?"Duration: enter an integer between 2 and 15.":"Длительность: введите целое число от 2 до 15."),true);return;}setDuration(length);};
for(const length of [5,10,15])$('duration-'+length).onclick=()=>setDuration(length);
for(const [direction,sign] of [['back',-1],['forward',1]])$('end-second-'+direction).onclick=()=>changeBoundary('end',(timelineRange||rangeValues()).end+sign);
for(const which of ['start','end'])for(const [direction,sign] of [['back',-1],['forward',1]])$(which+'-frame-'+direction).onclick=()=>changeBoundary(which,(timelineRange||rangeValues())[which]+sign*clipFrame());
$('preview-range').onclick=()=>{
  if(preview){stopPreview(true);return;}
  const r=previewRange();if(!validRange(r))return;preview=true;$('source-video').currentTime=r.start;updatePreviewLabel();
  playPreview();
};
$('source-video').ontimeupdate=()=>{updatePlayhead();ensureLoop();};
$('source-video').onended=()=>{if(preview){$('source-video').currentTime=previewRange().start;playPreview();}};
$('source-video').addEventListener('loadedmetadata',()=>{seekSource(rangeValues().start||0);drawTimeline();});
$('source-video').addEventListener('seeked',()=>{followManualSeek();ensureLoop();});
$('source-video').addEventListener('ratechange',ensureLoop);
$('source-video').addEventListener('pointerdown',()=>{internalSeek=null;stopPreview(false);});
$('source-video').addEventListener('keydown',event=>{if(event.key!=='Tab'){internalSeek=null;stopPreview(false);}});
document.addEventListener('visibilitychange',()=>{if(document.hidden&&preview)stopPreview(true);});
function fitTimeline(){const r=rangeValues();if(!validRange(r))return;const length=Math.min(clipDuration(),Math.max(30,(r.end-r.start)*3)),start=bounded((r.start+r.end-length)/2,0,clipDuration()-length);timelineView={start,end:start+length};}
$('timeline-fit').onclick=()=>{fitTimeline();drawTimeline();};
const rail=$('selection-rail');
function railTime(event){const rect=rail.getBoundingClientRect(),view=timelineView||{start:0,end:clipDuration()};return view.start+bounded((event.clientX-rect.left)/rect.width,0,1)*(view.end-view.start);}
rail.onpointerdown=event=>{
  if(event.button!==0||inProgress()||project?.trashed)return;event.preventDefault();
  const target=event.target.closest('[data-handle]'),kind=target?.dataset.handle||'move',time=railTime(event),range=timelineRange||rangeValues();
  (target||$('selected-bar')).focus();
  railDrag={kind,time,start:range.start,end:range.end};
  if(!target){moveWindow(time-(range.end-range.start)/2);railDrag.start=timelineRange.start;railDrag.end=timelineRange.end;}
  rail.setPointerCapture(event.pointerId);stopPreview(true);
};
rail.onpointermove=event=>{if(!railDrag||inProgress()||project?.trashed)return;const delta=railTime(event)-railDrag.time;if(railDrag.kind==='move')moveWindow(railDrag.start+delta);else dragBoundary(railDrag.kind,railDrag[railDrag.kind]+delta);};
rail.onpointerup=rail.onpointercancel=rail.onlostpointercapture=()=>{railDrag=null;const r=rangeValues();if(timelineView&&(r.start<timelineView.start||r.end>timelineView.end)){fitTimeline();drawTimeline();}};
for(const [id,kind] of [['range-start-handle','start'],['range-end-handle','end'],['selected-bar','move']])$(id).onkeydown=event=>{
  if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)||inProgress()||project?.trashed)return;event.preventDefault();
  const range=timelineRange||rangeValues(),step=event.shiftKey?1:clipFrame(),current=kind==='end'?range.end:range.start;
  const value=event.key==='Home'?0:event.key==='End'?clipDuration():current+(event.key==='ArrowRight'?step:-step);
  if(kind==='move')moveWindow(value);else changeBoundary(kind,value);
};

$('shift-back').onclick=()=>moveWindow((timelineRange||rangeValues()).start-1);
$('shift-forward').onclick=()=>moveWindow((timelineRange||rangeValues()).start+1);
$('timeline-position').oninput=()=>{moveWindow(Number($('timeline-position').value));fitTimeline();drawTimeline();};
$('select-range').onclick=()=>perform(async()=>{const result=await api('/api/clip-edits/'+project.id+'/range',{revision:project.revision,...rangeValues()});if(result.unchanged)showSelection();else $('range-status').textContent=(globalThis.studioEnglish?"Preparing section… You can stop it below.":"Подготовка участка… Можно остановить ниже.");await refresh();});
for(const [id,action] of [['reassemble-version','reassemble'],['analyze-version','analyze']])$(id).onclick=()=>perform(async()=>{await api('/api/projects/'+project.id+'/'+action,{revision:project.revision,take_id:selectedVersion,...(action==='reassemble'?{}:{kind:'all'})});await refresh();});
$('continue-version').onclick=()=>perform(async()=>{await api('/api/clip-edits/'+project.id+'/branch',{revision:project.revision,take_id:selectedVersion});await refresh();});
$('show-trash').onchange=()=>perform(async()=>{await closeEditor();await listing();});
let deleteTarget=null;
async function manageHistoryProject(item,action){
  if(action==='delete'){
    const current=await api('/api/clip-edits/'+item.id);
    deleteTarget={id:current.id,revision:current.revision,title:current.title};
    $('delete-title').textContent=current.title;$('delete-confirm').value='';$('delete-execute').disabled=true;$('delete-dialog').showModal();return;
  }
  if(project?.id===item.id&&referenceState()?.drafts.size)await flushReferenceRoles();
  const current=await api('/api/clip-edits/'+item.id);
  await api('/api/projects/'+item.id+'/'+action,{revision:current.revision});
  if(project?.id===item.id)await closeEditor();await listing();
}
$('delete-confirm').oninput=()=>{$('delete-execute').disabled=$('delete-confirm').value!==deleteTarget?.title;};
$('delete-cancel').onclick=()=>{$('delete-dialog').close();deleteTarget=null;};
$('delete-execute').onclick=()=>perform(async()=>{if(!deleteTarget)return;await api('/api/clip-edits/'+deleteTarget.id+'/delete',{revision:deleteTarget.revision,confirm_title:$('delete-confirm').value});$('delete-dialog').close();const removed=deleteTarget.id;deleteTarget=null;if(project?.id===removed)await closeEditor();await listing();});
$('feedback').oninput=()=>{if(project){localStorage.setItem('clip-edit-note:'+project.id,$('feedback').value);localStorage.setItem('clip-mode-touched:'+project.id+':edit','1');localStorage.removeItem('clip-edit-acknowledged:'+project.id);}drawControls();};
async function prepareRangeForChat(){
  if(project.selection&&!rangeDirty)return;
  const id=project.id;
  window.studioProgress?.notice((globalThis.studioEnglish?"Preparing selected frames…":"Подготавливаем выбранные кадры…"));
  const result=await api('/api/clip-edits/'+id+'/range',{revision:project.revision,...rangeValues()});
  window.studioProgress?.notice('');
  if(!result.unchanged){
    const until=Date.now()+240000;
    while(Date.now()<until){
      await refresh();const job=project.jobs.find(j=>j.id===result.job_id);
      if(job&&!active(job)){if(job.status!=='completed')throw Error(job.message);showSelection();return;}
      $('chat-hint').textContent=(globalThis.studioMessage?.(job?.message)??job?.message)||(globalThis.studioEnglish?"Preparing selected frames…":"Подготавливаем выбранные кадры…");
      await new Promise(resolve=>setTimeout(resolve,1000));
    }
    throw Error((globalThis.studioEnglish?"Frame preparation is not finished. The message is saved; wait before sending.":"Подготовка кадров ещё не завершена. Сообщение сохранено; дождитесь завершения перед отправкой."));
  }
  showSelection();
}
$('manual-prompt').oninput=()=>{pendingWriterPrompt=null;manualPromptDirty=true;if(project)localStorage.setItem('clip-manual-prompt:'+project.id,$('manual-prompt').value);};
$('send').onclick=()=>perform(async()=>{if(window.localWriter)await window.localWriter.ensure();if(referenceBlockReason())throw Error(referenceBlockReason());const id=project.id,sent=$('feedback').value;if(referenceState()?.drafts.size)await flushReferenceRoles();if(rangeDirty||!project.selection)await prepareRangeForChat();pendingWriterPrompt={text:$('manual-prompt').value,agreement:JSON.stringify(project.prepared_prompt?.agreement)};try{await api('/api/clip-edits/'+id+'/chat',{revision:project.revision,message:sent});}catch(e){pendingWriterPrompt=null;throw e;}if(project?.id===id&&$('feedback').value===sent){$('feedback').value='';localStorage.removeItem('clip-edit-note:'+id);localStorage.setItem('clip-edit-last-sent:'+id,sent);localStorage.setItem('clip-edit-acknowledged:'+id,'1');}await refresh();});
$('prepare-changed-range').onclick=()=>perform(async()=>{
  if(!rangeDirty||!currentAgreement()?.ready||$('feedback').value.trim())return;
  if(window.localWriter)await window.localWriter.ensure();
  if(referenceBlockReason())throw Error(referenceBlockReason());
  if(referenceState()?.drafts.size)await flushReferenceRoles();
  const id=project.id,agreed=currentAgreement();
  const request='Применить ту же согласованную правку к новому выбранному участку. Проверь новые кадры; если правка подходит, подготовь промпт. Если нужны уточнения, задай вопрос.\nИзменить: '+agreed.change+'\nСохранить: '+(agreed.preserve||'')+'\nКонец участка: '+(agreed.ending||'');
  $('feedback').value=request;localStorage.setItem('clip-edit-note:'+id,request);drawControls();
  await prepareRangeForChat();
  await api('/api/clip-edits/'+id+'/chat',{revision:project.revision,message:request});
  if(project?.id===id&&$('feedback').value===request){$('feedback').value='';localStorage.removeItem('clip-edit-note:'+id);}
  await refresh();
});
$('apply').onclick=()=>perform(async()=>{
  const id=project.id,manual=$('manual-prompt').value,feedback=$('feedback').value,face_refine=$('face-refine').checked,steps=Number($('generation-steps').value),resolution_mp=Number($('generation-mp').value),mpSupported=Number.isFinite(project.generation?.resolution_mp);launchError='';
  try{
    if(!seedControl.valid())return;
    const prepared=project.prepared_prompt,agreement=currentAgreement();
    if(!manual.trim()&&!(prepared?.prompt&&JSON.stringify(prepared.agreement)===JSON.stringify(agreement)))if(window.localWriter)await window.localWriter.ensure();
    if(referenceBlockReason())throw Error(referenceBlockReason());
    if(!validSteps(steps))throw Error((globalThis.studioEnglish?"Steps: an integer from 1 to 10000.":"Число шагов: целое число от 1 до 10000."));
    if(!validMegapixels(resolution_mp))throw Error((globalThis.studioEnglish?"MiniMax resolution: a positive number of MP.":"Разрешение MiniMax: положительное число Мп."));
    if(!Number.isInteger(project.generation?.steps)&&steps!==6)throw Error((globalThis.studioEnglish?"Restart Studio to change generation steps.":"Перезапустите Studio, чтобы менять шаги генерации."));
    launchMessage=(globalThis.studioEnglish?"Saving photo descriptions…":"Сохраняем пояснения фотографий…");drawControls();if(referenceState()?.drafts.size)await flushReferenceRoles();
    if(rangeDirty||!project.selection)await prepareRangeForChat();
    if(manual.trim()){
      await api('/api/clip-edits/'+id+'/manual-prompt',{revision:project.revision,change:feedback.trim()||'Ручная правка по готовому промпту',prompt:manual});
      await refresh();
      if(project?.id===id&&$('manual-prompt').value===manual){manualPromptDirty=true;localStorage.setItem('clip-manual-prompt:'+id,manual);}
      if(project?.id===id&&$('feedback').value===feedback){$('feedback').value='';localStorage.removeItem('clip-edit-note:'+id);}
    }
    const revision=project.revision;
    launchMessage=(globalThis.studioEnglish?"Checking the source and starting the edit…":"Проверяем исходник и запускаем правку…");drawControls();
    await api('/api/clip-edits/'+id+'/apply',{revision,change:manual.trim()?'':feedback.trim(),external_author:!!manual.trim(),...seedControl.values(),face_refine,steps,...(mpSupported?{resolution_mp}:{})});await refresh();
  }catch(e){launchError=e.message;throw e;}finally{launchMessage='';drawControls();}
});
async function openLinked(route,body,hint){
  if(inProgress()){message((globalThis.studioEnglish?"Wait for the current action to finish before opening another video.":"Дождитесь завершения текущего действия перед открытием другого видео."),true);return;}
  let cancelled=false;
  await perform(async()=>{message(hint||(globalThis.studioEnglish?"Opening the source without copying. Checking a large file may take time.":"Открываю исходник без копирования. Проверка большого файла может занять время."));const result=await api(route,body);if(result.cancelled){cancelled=true;return;}$('show-trash').checked=false;await listing();await open(result.id);});
  if(cancelled)message((globalThis.studioEnglish?"Selection cancelled. The video was not copied.":"Выбор отменён. Видео не копировалось."));
}
$('open-local').onclick=()=>openLinked('/api/clip-edits/open-local',{});
$('open-path').onclick=()=>openLinked('/api/clip-edits/open-path',{path:$('local-path').value});
async function importVideo(files){
  if(inProgress()){message((globalThis.studioEnglish?"Wait for the current action to finish before uploading another video.":"Дождитесь завершения текущего действия перед загрузкой другого видео."),true);return;}
  if(!files?.length)return;
  if(files.length!==1){message((globalThis.studioEnglish?"Drag one video at a time.":"Перетащите одно видео за раз."),true);return;}
  const file=files[0];
  return perform(async()=>{
    message((globalThis.studioEnglish?"Uploading “":"Загружаем «")+file.name+(globalThis.studioEnglish?"” to Studio: 0%. The source file will be preserved.":"» в Studio: 0%. Исходный файл сохранится."));
    const result=await new Promise((resolve,reject)=>{
      const request=new XMLHttpRequest();
      request.open('POST','/api/clip-edits/import');
      request.setRequestHeader('Content-Type','application/octet-stream');
      request.setRequestHeader('X-File-Name',encodeURIComponent(file.name));
      request.upload.onprogress=event=>{if(event.lengthComputable){const pct=Math.floor(event.loaded/event.total*100);message(pct<100?(globalThis.studioEnglish?"Uploading “":"Загружаем «")+file.name+(globalThis.studioEnglish?"” to Studio: ":"» в Studio: ")+pct+(globalThis.studioEnglish?"%. The source file will be preserved.":"%. Исходный файл сохранится."):(globalThis.studioEnglish?"File uploaded. Studio is checking the video…":"Файл загружен. Studio проверяет видео…"));}};
      request.onerror=()=>reject(Error((globalThis.studioEnglish?"Could not upload the video to Studio. Check your connection and retry.":"Не удалось передать видео в Studio. Проверьте соединение и повторите.")));
      request.onabort=()=>reject(Error((globalThis.studioEnglish?"Video upload interrupted.":"Загрузка видео прервана.")));
      request.onload=()=>{let body;try{body=JSON.parse(request.responseText);}catch{reject(Error((globalThis.studioEnglish?"Studio returned an invalid response while uploading the video.":"Studio вернула некорректный ответ при загрузке видео.")));return;}if(request.status<200||request.status>=300){reject(Error(body.error||(globalThis.studioEnglish?"Could not upload the video.":"Не удалось загрузить видео.")));return;}resolve(body);};
      request.send(file);
    });
    $('show-trash').checked=false;await listing();await open(result.id);
  });
}
const dropZone=$('video-drop');let dragDepth=0;
const isFileDrag=event=>Array.from(event.dataTransfer?.types||[]).includes('Files');
function clearDrop(){dragDepth=0;dropZone.classList.remove('drag-active');}
dropZone.ondragenter=event=>{if(!isFileDrag(event))return;event.preventDefault();dragDepth++;if(!inProgress())dropZone.classList.add('drag-active');};
dropZone.ondragover=event=>{if(!isFileDrag(event))return;event.preventDefault();event.dataTransfer.dropEffect=inProgress()?'none':'copy';};
dropZone.ondragleave=event=>{if(!isFileDrag(event))return;event.preventDefault();if(--dragDepth<=0)clearDrop();};
dropZone.ondrop=event=>{if(!isFileDrag(event))return;event.preventDefault();clearDrop();return importVideo(event.dataTransfer.files);};
// Never navigate away from an open project when a file misses the drop zone.
document.addEventListener('dragover',event=>{if(isFileDrag(event))event.preventDefault();});
document.addEventListener('drop',event=>{if(!isFileDrag(event))return;event.preventDefault();clearDrop();if(!dropZone.contains(event.target)&&!$('photo-drop').contains(event.target))message((globalThis.studioEnglish?"Drag video into the video upload area, and photos into “Photos for editing”.":"Перетащите видео в область загрузки видео, а фотографии — в «Фотографии для правки»."),true);});

// File objects and role drafts belong to each project for this browser session.
// A draft keeps its first-edit revision: polling cannot silently authorize an overwrite.
const referenceStates=new Map();
const referenceTimers=new Map();
let referenceRenderedProject=null;
function referenceState(){if(!project)return null;if(!referenceStates.has(project.id)){let drafts=[];try{const saved=JSON.parse(localStorage.getItem('clip-reference-drafts:'+project.id)||'[]');if(Array.isArray(saved))drafts=saved;}catch{}referenceStates.set(project.id,{drafts:new Map(drafts),queue:[],rows:new Map(),signature:null,slots:2});}return referenceStates.get(project.id);}
function persistReferenceDrafts(state,id=project?.id){if(!id||!state)return;try{if(state.drafts.size)localStorage.setItem('clip-reference-drafts:'+id,JSON.stringify([...state.drafts]));else localStorage.removeItem('clip-reference-drafts:'+id);}catch{}}
function scheduleReferenceRoleSave(assetId){
  clearTimeout(referenceTimers.get(assetId));
  referenceTimers.set(assetId,setTimeout(()=>{
    referenceTimers.delete(assetId);
    if(!project||project.trashed||inProgress()||referenceBlockReason())return;
    saveReferenceRole(assetId,true).catch(()=>{});
  },1200));
}
function referenceOccupied(){const state=referenceState(),assets=project?.references||[];return assets.length+(state?.queue.filter(q=>q.status!=='saved'&&!assets.some(a=>a.id===q.assetId)).length||0);}
function referenceUploadLocked(){return !!inProgress()||!project||!!project.trashed||!Array.isArray(project.references)||referenceOccupied()>=9;}
function chooseReferencePhotos(){if(!referenceUploadLocked())$('photo-picker').click();}
$('photo-multi').onclick=chooseReferencePhotos;
$('photo-add-slot').onclick=()=>{const state=referenceState();if(referenceUploadLocked()||!state||state.slots>=9)return;state.slots++;renderReferences();drawControls();};
function referenceBlockReason(){const state=referenceState();for(const [id,draft] of state?.drafts||[]){const asset=project.references?.find(a=>a.id===id);if(!asset)return (globalThis.studioEnglish?"The photo was removed from the project. Remove its remaining draft.":"Фото было снято с проекта. Уберите его оставшийся черновик.");if(draft.revision!==project.revision&&draft.base!==(asset.description||''))return (globalThis.studioEnglish?"The photo description changed in another window. Check the current text on the card.":"Описание фото изменилось в другом окне. Проверьте актуальный текст на карточке.");}if(state?.queue.some(item=>item.status!=='saved'))return (globalThis.studioEnglish?"Not all photos have uploaded. Click “Retry upload” or remove the remaining files from the queue.":"Не все фотографии загружены. Нажмите «Повторить загрузку» или уберите оставшиеся файлы из очереди.");return '';}
function referenceMissingReason(){const state=referenceState(),missing=(project?.references||[]).filter(asset=>!(state?.drafts.get(asset.id)?.text??asset.description??'').trim()&&(!project?.references_described_in_chat||state?.drafts.has(asset.id)));return missing.length?(globalThis.studioEnglish?"Describe the role and action of photo: ":"Опишите роль и действие фото: ")+missing.map(a=>a.label||a.name).join(', ')+(globalThis.studioEnglish?". You can explain in the cards or in a message to the writer.":". Можно пояснить в карточках или сообщении сценаристу."):'';}
async function flushReferenceRoles(){const state=referenceState();for(const id of Array.from(state?.drafts.keys()||[])){clearTimeout(referenceTimers.get(id));referenceTimers.delete(id);await saveReferenceRole(id,true);}}
function referenceNode(tag,text,className){const node=document.createElement(tag);if(text!==undefined)node.textContent=text;if(className)node.className=className;return node;}
function referenceURL(url){return typeof url==='string'&&/^\/(?:media|api)\//.test(url)&&!/[\\\r\n]/.test(url)?url:'';}
function renderReferences(){
  const state=referenceState();if(!state)return;
  const assets=project.references||[];state.slots=Math.min(9,Math.max(state.slots,referenceOccupied()));
  const signature=JSON.stringify([project.id,assets,state.slots,state.queue.map(item=>[item.token,item.status,item.error])]);
  if(state.signature===signature&&referenceRenderedProject===project.id)return;state.signature=signature;referenceRenderedProject=project.id;state.rows.clear();$('photo-list').replaceChildren();$('photo-queue').replaceChildren();
  for(const [index,asset] of assets.entries()){
    const card=referenceNode('div',undefined,'photo-card'),img=referenceNode('img'),label=asset.label||'Picture '+(index+1);
    // Use the original URL, never a potentially cropped thumbnail or a canvas derivative.
    img.src=referenceURL(asset.url)||referenceURL(asset.preview_url);img.alt=label+' · '+(asset.name||(globalThis.studioEnglish?"Photo":"Фото"));img.loading='lazy';
    card.append(img,referenceNode('strong',label),referenceNode('p',(asset.name||(globalThis.studioEnglish?"Photo":"Фото"))+' · '+asset.width+' × '+asset.height));
    const roleLabel=referenceNode('label',(globalThis.studioEnglish?"Role and action":"Роль и действие")),field=referenceNode('textarea');field.rows=3;field.maxLength=1500;field.placeholder=(globalThis.studioEnglish?"Wife; approaches me at 2 seconds":"Жена; подходит ко мне на 2-й секунде");field.value=state.drafts.get(asset.id)?.text??asset.description??'';field.setAttribute('aria-label',label+(globalThis.studioEnglish?" — role and action":" — роль и действие"));roleLabel.append(field);
    const status=referenceNode('p'),actions=referenceNode('div',undefined,'actions'),save=referenceNode('button',(globalThis.studioEnglish?"Save role":"Сохранить роль")),rebase=referenceNode('button',(globalThis.studioEnglish?"Save my text over the current version":"Сохранить мой текст поверх актуальной версии")),remove=referenceNode('button',(globalThis.studioEnglish?"Remove photo":"Убрать фото"));
    for(const button of [save,rebase,remove])button.type='button';
    field.oninput=()=>{const previous=state.drafts.get(asset.id),server=(project.references||[]).find(a=>a.id===asset.id);if(field.value===(server?.description||''))state.drafts.delete(asset.id);else state.drafts.set(asset.id,{text:field.value,base:previous?.base??server?.description??'',revision:previous?.revision??project.revision,error:previous?.error||''});persistReferenceDrafts(state);drawControls();scheduleReferenceRoleSave(asset.id);};
    save.onclick=()=>saveReferenceRole(asset.id);
    rebase.onclick=()=>{if(inProgress()||project?.trashed)return;const draft=state.drafts.get(asset.id);if(!draft)return;draft.revision=project.revision;draft.error='';return saveReferenceRole(asset.id);};
    remove.title=(globalThis.studioEnglish?"Remove from project. The source file stays on disk.":"Убрать из проекта. Исходный файл останется на диске.");
    remove.onclick=()=>{if(inProgress()||project?.trashed)return;return perform(async()=>{const id=project.id;await api('/api/projects/'+id+'/references/remove',{revision:project.revision,asset_id:asset.id});state.drafts.delete(asset.id);persistReferenceDrafts(state,id);await refresh();});};
    actions.append(save,rebase,remove);card.append(roleLabel,status,actions);$('photo-list').append(card);state.rows.set(asset.id,{field,status,save,rebase,remove});
  }
  $('photo-slots').replaceChildren();
  for(let index=referenceOccupied();index<state.slots;index++){const slot=referenceNode('button',undefined,'photo-empty-slot');slot.type='button';slot.setAttribute('aria-label',(globalThis.studioEnglish?"Add photo reference ":"Добавить фото-референс ")+(index+1));slot.setAttribute('aria-describedby','photo-help');slot.append(referenceNode('span','▧','photo-slot-icon'),referenceNode('small',(globalThis.studioEnglish?"REFERENCE PHOTO":"ФОТО РЕФЕРЕНСА")),referenceNode('strong',(globalThis.studioEnglish?"Add photo":"Добавить фото")),referenceNode('span',(globalThis.studioEnglish?"Click or drag here":"Нажмите или перетащите сюда")));slot.onclick=chooseReferencePhotos;$('photo-slots').append(slot);}
  for(const [id,draft] of state.drafts){if(assets.some(a=>a.id===id))continue;const card=referenceNode('div',undefined,'photo-orphan-draft'),discard=referenceNode('button',(globalThis.studioEnglish?"Delete draft of removed photo":"Удалить черновик снятой фотографии"));card.append(referenceNode('p',(globalThis.studioEnglish?"Photo is no longer assigned to the project. Unsaved role: ":"Фото больше не назначено проекту. Несохранённая роль: ")+draft.text));discard.type='button';discard.dataset.draftDiscard='true';discard.disabled=!!inProgress()||!!project.trashed;discard.onclick=()=>{if(inProgress()||project.trashed)return;state.drafts.delete(id);persistReferenceDrafts(state);state.signature=null;renderReferences();drawControls();};card.append(discard);$('photo-list').append(card);}
  for(const item of state.queue){
    const row=referenceNode('div'),text=referenceNode('p',item.file.name+' · '+({waiting:(globalThis.studioEnglish?"Waiting to upload":"Ожидает загрузки"),uploading:(globalThis.studioEnglish?"Uploading…":"Загружается…"),saved:(globalThis.studioEnglish?"Uploaded":"Загружено"),failed:(globalThis.studioEnglish?"Not uploaded":"Не загружено"),unknown:(globalThis.studioEnglish?"Checking upload result":"Проверяем результат загрузки")}[item.status]||item.status)+(item.error?' · '+item.error:''),item.error?'error':'');row.append(text);
    if(item.status!=='saved'){const retry=referenceNode('button',(globalThis.studioEnglish?"Retry upload":"Повторить загрузку")),discard=referenceNode('button',(globalThis.studioEnglish?"Remove from queue":"Убрать из очереди"));retry.type=discard.type='button';retry.disabled=discard.disabled=!!inProgress()||!!project?.trashed;retry.onclick=()=>uploadReferenceQueue();discard.onclick=()=>{if(inProgress()||project?.trashed)return;state.queue=state.queue.filter(q=>q!==item);renderReferences();drawControls();};row.append(retry,discard);}
    $('photo-queue').append(row);
  }
}
function drawReferenceControls(){
  const state=referenceState(),locked=!!inProgress()||!!project?.trashed;
  $('photo-picker').disabled=referenceUploadLocked();
  $('photo-multi').disabled=$('photo-picker').disabled;
  $('photo-add-slot').disabled=$('photo-picker').disabled||!state||state.slots>=9;
  for(const slot of $('photo-slots').querySelectorAll?.('button')||[])slot.disabled=$('photo-picker').disabled;
  $('photo-drop').setAttribute('aria-disabled',String($('photo-picker').disabled));
  $('photo-status').textContent=project&&!Array.isArray(project.references)?(globalThis.studioEnglish?"Restart Studio with photo support in the AI editor.":"Перезапустите Studio с поддержкой фотографий в АИ-редакторе."):referenceBlockReason()||referenceMissingReason()||((project?.references?.length||0)+(globalThis.studioEnglish?" / 9 photos":" / 9 фото")+(state?.drafts.size?(globalThis.studioEnglish?" · descriptions will be saved automatically.":" · пояснения сохранятся автоматически."):project?.references?.length?(globalThis.studioEnglish?" · roles saved.":" · роли сохранены."):(globalThis.studioEnglish?" · Add character appearance, surroundings or objects.":" · Добавьте внешность персонажей, окружение или предметы.")));
  if(!state)return;
  for(const [id,row] of state.rows){const draft=state.drafts.get(id),asset=(project.references||[]).find(a=>a.id===id),conflict=!!draft&&draft.revision!==project.revision&&draft.base!==(asset?.description||'');
    row.field.disabled=locked;row.save.hidden=!draft?.error;row.save.textContent=(globalThis.studioEnglish?"Retry save":"Повторить сохранение");row.save.disabled=locked||!draft||conflict;row.remove.disabled=locked;row.rebase.hidden=!conflict;row.rebase.disabled=locked;
    row.status.textContent=conflict?(globalThis.studioEnglish?"The description changed in another window. Current text: ":"Описание изменилось в другом окне. Актуальный текст: ")+(asset?.description||(globalThis.studioEnglish?"not specified":"не указана"))+'.':draft?.error|| (draft?(globalThis.studioEnglish?"Will be saved when sending to the writer or creating video.":"Сохранится при отправке сценаристу или создании видео."):asset?.description?(globalThis.studioEnglish?"Role saved.":"Роль сохранена."):(globalThis.studioEnglish?"Describe who or what is in the photo and what should happen.":"Опишите, кто или что на фото и что нужно сделать."));row.status.classList.toggle('error',conflict||!!draft?.error);
  }
  // Queue buttons are rebuilt only on queue changes, but their lock follows every job poll.
  for(const button of $('photo-queue').querySelectorAll?.('button')||[])button.disabled=locked;
  for(const button of $('photo-list').querySelectorAll?.('[data-draft-discard]')||[])button.disabled=locked;
}
async function saveReferenceRole(assetId,automatic=false){
  if((inProgress()&&!automatic)||project?.trashed)return;
  const state=referenceState(),draft=state.drafts.get(assetId);if(!draft)return;
  if(draft.revision!==project.revision){const asset=project.references?.find(a=>a.id===assetId);if(automatic&&asset&&draft.base===(asset.description||''))draft.revision=project.revision;else {const error=Error((globalThis.studioEnglish?"The photo description changed in another window. Check the current text on the card.":"Описание фото изменилось в другом окне. Проверьте актуальный текст на карточке."));if(automatic)throw error;message(error.message,true);return;}}
  const save=async()=>{const id=project.id,text=draft.text,revision=draft.revision;
    try{
      const fresh=await api('/api/clip-edits/'+id+'/reference-role',{revision,asset_id:assetId,description:text});
      if(project?.id!==id||fresh.id!==id||fresh.revision<project.revision)throw Error((globalThis.studioEnglish?"An outdated version was received. The role draft is preserved; refresh the project and check the role.":"Получена устаревшая версия. Черновик роли сохранён; обновите проект и проверьте роль."));
      project=fresh;
      if(state.drafts.get(assetId)?.text===text){state.drafts.delete(assetId);const row=state.rows.get(assetId);if(row)row.field.value=(fresh.references||[]).find(a=>a.id===assetId)?.description||'';}
      // Only our known single revision increment can advance the other role drafts.
      if(fresh.revision===revision+1)for(const other of state.drafts.values())if(other.revision===revision)other.revision=fresh.revision;
      persistReferenceDrafts(state,id);
      if(automatic)drawControls();else render();
    }catch(error){draft.error=error.message;persistReferenceDrafts(state,id);try{await refresh();}catch(_){}throw error;}
  };
  if(automatic)await save();else await perform(save);
}
async function addReferencePhotos(files){
  if(!files?.length)return;
  if(inProgress()||!project||project.trashed){message((globalThis.studioEnglish?"Open a video and wait for the current action to finish before uploading photos.":"Откройте ролик и дождитесь завершения текущего действия перед загрузкой фотографий."),true);return;}
  if(!Array.isArray(project.references)){message((globalThis.studioEnglish?"Restart Studio with photo support in the AI editor.":"Перезапустите Studio с поддержкой фотографий в АИ-редакторе."),true);return;}
  const state=referenceState(),incoming=Array.from(files);
  if(project.references.length+state.queue.filter(q=>q.status!=='saved').length+incoming.length>9){message((globalThis.studioEnglish?"You can add up to 9 photos. Select fewer files or remove unneeded photos.":"Можно добавить до 9 фотографий. Выберите меньше файлов или уберите ненужные фото."),true);return;}
  if(incoming.some(file=>!['image/png','image/jpeg','image/webp'].includes(file.type)&&!(!file.type&&/\.(png|jpe?g|webp)$/i.test(file.name)))){message((globalThis.studioEnglish?"Select PNG, JPEG or WebP only.":"Выберите только PNG, JPEG или WebP."),true);return;}
  if(incoming.some(file=>!file.size||file.size>256*1024**2)){message((globalThis.studioEnglish?"The photo must be nonempty and no larger than 256 MiB.":"Фотография должна быть непустой и не больше 256 МиБ."),true);return;}
  for(const file of incoming)state.queue.push({file,token:crypto.randomUUID().replaceAll('-',''),status:'waiting',error:'',description:''});
  await uploadReferenceQueue();
}
async function uploadReferenceQueue(){
  if(inProgress()||!project||project.trashed)return;
  const id=project.id,state=referenceState();
  await perform(async()=>{
    for(const item of state.queue){
      if(item.status==='saved')continue;

      item.status='uploading';item.error='';renderReferences();drawControls();
      try{
        const form=new FormData();form.append('project_id',id);form.append('revision',String(project.revision));form.append('purpose','reference');form.append('description',item.description);form.append('upload_id',item.token);form.append('file',item.file,item.file.name);
        // Browser supplies multipart boundary and same-origin Origin header.
        const response=await fetch('/api/uploads',{method:'POST',body:form}),asset=await response.json();if(!response.ok){const error=Error(asset.error||(globalThis.studioEnglish?"Could not upload photo":"Не удалось загрузить фото"));error.status=response.status;throw error;}
        item.status='unknown';item.assetId=asset.id;
        await refresh();
        if(!project.references.some(a=>a.id===asset.id))throw Error((globalThis.studioEnglish?"Photo accepted but not yet visible in the project. Check the upload again.":"Фото принято, но ещё не появилось в проекте. Повторите проверку загрузки."));
        item.status='saved';renderReferences();drawControls();
      }catch(error){item.status='failed';item.error=error.message;try{await refresh();if(item.assetId&&project.references?.some(a=>a.id===item.assetId)){item.status='saved';item.error='';}}catch(_){}renderReferences();throw Error((globalThis.studioEnglish?"Upload stopped at “":"Загрузка остановилась на «")+item.file.name+'»: '+error.message+(globalThis.studioEnglish?". Saved photos remain; other files are still queued.":". Сохранённые фото остались; остальные файлы — в очереди."));}
    }
    renderReferences();
  });
  renderReferences();drawControls();
}
$('photo-picker').onchange=async()=>{await addReferencePhotos($('photo-picker').files);$('photo-picker').value='';};
const photoDrop=$('photo-drop');
photoDrop.ondragover=event=>{if(!isFileDrag(event))return;event.preventDefault();event.dataTransfer.dropEffect=$('photo-picker').disabled?'none':'copy';if(!$('photo-picker').disabled)photoDrop.classList.add('drag-active');};
photoDrop.ondragleave=()=>photoDrop.classList.remove('drag-active');
photoDrop.ondrop=event=>{if(!isFileDrag(event))return;event.preventDefault();photoDrop.classList.remove('drag-active');if(referenceUploadLocked())return;return addReferencePhotos(event.dataTransfer.files);};

async function poll(){try{const status=await api('/api/status?view=1');engineReady=status.engine_online;if(!busy&&project)await refresh();drawControls();}catch(e){message((globalThis.studioEnglish?"Connection to Studio was interrupted: ":"Связь со студией прервалась: ")+e.message,true);}setTimeout(poll,3000);}
(async()=>{try{const incoming=new URLSearchParams(location.search).get('open');if(incoming){history.replaceState(null,'',location.pathname);await openLinked('/api/clip-edits/open-path',{path:incoming});}const rows=await listing(),id=new URLSearchParams(location.search).get('project');if(rows.some(p=>p.id===id))await open(id);}catch(e){message(e.message,true);}poll();})();

$('open-results').onclick=()=>perform(()=>api('/api/results/reveal',{project_id:project.id,take_id:selectedVersion}));

$('face-refine').onchange=()=>{if(project)localStorage.setItem('clip-face-refine:'+project.id,String($('face-refine').checked));};
$('refine-face').onclick=()=>perform(async()=>{const id=project.id,take_id=selectedVersion,revision=project.revision;const full=await api('/api/projects/'+id);const take=full.scenes?.[0]?.takes?.find(t=>t.id===take_id);const face_reference=await window.studioFaceReference.choose(take);if(face_reference===null)return;try{await window.studioShell.ensureEngine(text=>{launchMessage=text;drawControls();});await api('/api/projects/'+id+'/scenes/0/refine-face',{revision,take_id,...face_reference});await refresh();}finally{launchMessage='';drawControls();}});

// History is the editor's navigation. Closing keeps the project and all versions.
let historyProjects=[];
const editorShell=document.querySelector('.editor-shell');
const editorMain=editorShell.querySelector('main');
const editorHistory=editorShell.querySelector('.sidebar');
editorHistory.id='editor-projects-sidebar';
const editorProjectsButton=document.createElement('button');editorProjectsButton.type='button';editorProjectsButton.id='editor-projects-toggle';editorProjectsButton.textContent=(globalThis.studioEnglish?"Projects":"Проекты");editorProjectsButton.setAttribute('aria-controls',editorHistory.id);editorHistory.before(editorProjectsButton);
function setEditorProjectsOpen(open){
  if(!open&&editorHistory.contains(document.activeElement)&&matchMedia('(max-width: 800px)').matches)editorProjectsButton.focus();
  editorHistory.classList.toggle('mobile-open',open);editorProjectsButton.setAttribute('aria-expanded',String(open));
}
editorProjectsButton.onclick=()=>setEditorProjectsOpen(!editorHistory.classList.contains('mobile-open'));
setEditorProjectsOpen(true);
const toolbar=document.createElement('div');toolbar.className='workspace-toolbar';toolbar.innerHTML=`<h2 id="editor-project-title"></h2><div class="actions"><button type="button" id="editor-close">${(globalThis.studioEnglish?"Close project":"Закрыть проект")}</button></div>`;$('workspace').prepend(toolbar);
async function closeEditor(){if(referenceState()?.drafts.size)await flushReferenceRoles();stopPreview(true);for(const id of ['source-video','result-video']){const video=$(id);video.pause();video.removeAttribute('src');video.load();}project=null;selectedVersion=null;localStorage.removeItem('clip-edit-last');document.body.classList.remove('has-project');$('workspace').hidden=true;$('empty').hidden=false;$('import-options').open=true;setEditorProjectsOpen(true);history.replaceState(null,'',location.pathname);drawHistory();drawControls();}
$('editor-close').onclick=()=>perform(closeEditor);
$('new-project').onclick=()=>openLinked('/api/clip-edits/open-local',{});
$('project-search').oninput=drawHistory;
function drawHistory(){const host=$('projects');if(!host)return;const query=$('project-search').value.trim().toLocaleLowerCase('ru');host.replaceChildren();
  for(const p of historyProjects.filter(p=>p.title.toLocaleLowerCase('ru').includes(query))){
    // Same project row and nav-copy structure as the Video workspace; actions remain clip-editor actions.
    const row=document.createElement('div');row.className='project-row';row.dataset.projectId=p.id;row.title=p.title+' · '+(p.updated_at?new Date(p.updated_at).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU'):'');
    const button=document.createElement('button');button.type='button';button.className=project?.id===p.id?'active':'';if(project?.id===p.id)button.setAttribute('aria-current','true');
    const copy=document.createElement('span');copy.className='nav-copy';const title=document.createElement('strong');title.textContent=p.title||(globalThis.studioEnglish?"Untitled":"Без названия");const status=document.createElement('small');status.textContent=({review:(globalThis.studioEnglish?"Ready":"Готово"),completed:(globalThis.studioEnglish?"Ready":"Готово"),rendering:(globalThis.studioEnglish?"Generating":"Генерация"),error:(globalThis.studioEnglish?"Error":"Ошибка"),cancelled:(globalThis.studioEnglish?"Stopped":"Остановлено"),interrupted:(globalThis.studioEnglish?"Interrupted":"Прервано"),draft:(globalThis.studioEnglish?"Draft":"Черновик"),scenes:(globalThis.studioEnglish?"Saved":"Сохранено")})[p.status]||(globalThis.studioEnglish?"Saved":"Сохранено");copy.append(title,status);
    if(p.updated_at){const time=document.createElement('time');time.className='project-updated';time.dateTime=p.updated_at;time.textContent=(globalThis.studioEnglish?"Modified ":"Изменён ")+new Date(p.updated_at).toLocaleDateString(globalThis.studioEnglish ? 'en-US' : 'ru-RU');copy.append(time);}button.append(copy);button.onclick=()=>perform(()=>open(p.id));button.disabled=!!inProgress();row.append(button);
    if(p.trashed||$('show-trash').checked){const actions=document.createElement('div');actions.className='history-actions';for(const [action,label] of [['restore',(globalThis.studioEnglish?"Restore":"Восстановить")],['delete',(globalThis.studioEnglish?"Delete":"Удалить")]]){const control=document.createElement('button');control.type='button';control.textContent=label;control.disabled=!!inProgress();control.onclick=()=>perform(()=>manageHistoryProject(p,action));actions.append(control);}row.append(actions);}
    else{const remove=document.createElement('button');remove.type='button';remove.className='project-delete';remove.textContent='×';remove.title=(globalThis.studioEnglish?"Move project to trash":"Удалить проект в корзину");remove.setAttribute('aria-label',(globalThis.studioEnglish?"Delete project ":"Удалить проект ")+p.title);remove.disabled=!!inProgress();remove.onclick=()=>perform(()=>manageHistoryProject(p,'trash'));row.append(remove);}
    host.append(row);
  }
  if(!host.children.length){const empty=document.createElement('p');empty.className='muted';empty.textContent=query?(globalThis.studioEnglish?"No results":"Ничего не найдено"):$('show-trash').checked?(globalThis.studioEnglish?"Trash is empty":"Корзина пуста"):(globalThis.studioEnglish?"Your projects will appear here":"Здесь появятся ваши проекты");host.append(empty);}
}
$('open-trash').onclick=()=>{if(inProgress())return;$('show-trash').checked=!$('show-trash').checked;$('open-trash').textContent=$('show-trash').checked?(globalThis.studioEnglish?"Back to projects":"Вернуться к проектам"):(globalThis.studioEnglish?"Trash":"Корзина");$('show-trash').onchange();};
$('seed-slot').append(seedControl.box);
$('source-video').closest('section').append($('range-change-notice'));

window.studioClipRegionContext={get:()=>project, needsPrepare:()=>!project?.selection||rangeDirty, isBusy:()=>busy, seek:seconds=>seekSource(seconds), prepare:()=>perform(async()=>{await prepareRangeForChat();render();}),
editVideo:asset=>perform(async()=>{const item=await window.studioVideoCrop.edit(asset);if(!item)return;await api('/api/projects/'+project.id+'/references/video-edit',{revision:project.revision,asset_id:asset.id,video_edit:item.video_edit,description:item.description});await refresh();},true),
uploadVideo:item=>perform(async()=>{const form=new FormData();window.studioVideoCrop.append(form,item);form.append('project_id',project.id);form.append('revision',project.revision);form.append('purpose','reference');const response=await fetch('/api/uploads',{method:'POST',body:form});const result=await response.json();if(!response.ok)throw Error(result.error||(globalThis.studioEnglish?"Could not add video.":"Не удалось добавить видео."));await refresh();},true),
removeVideo:asset_id=>perform(async()=>{await api('/api/projects/'+project.id+'/references/remove',{revision:project.revision,asset_id});await refresh();}),save:region=>perform(async()=>{if(!project?.selection||rangeDirty)throw Error((globalThis.studioEnglish?"Prepare the selected section first.":"Сначала подготовьте выбранный участок."));project=await api('/api/clip-edits/'+project.id+'/region',{revision:project.revision,region});render();})};

function repeatVersion(tid){return perform(async()=>{const restored=await api(`/api/projects/${project.id}/takes/${tid}/restore`,{revision:project.revision});const values=restored.clip_editor;for(const key of ['clip-steps:','clip-resolution:'])localStorage.removeItem(key+project.id);seedChoices.delete(project.id);await refresh();showSelection();seedControl.set(restored.scenes[0]);loadStepsChoice(project.id,values.generation_steps);loadResolutionChoice(project.id,values.resolution_mp);rangeDirty=false;message((globalThis.studioEnglish?"Version recipe restored. Change settings and click “Create edited video”. The writer will not be called again.":"Рецепт версии восстановлен. Измените параметры и нажмите «Создать исправленное видео». Сценарист повторно не вызывается."));render();});}

window.studioClipExtensionContext={get:()=>project, api, refresh, perform, draftChanged:drawControls, videoEnd:clipDuration, seed:()=>seedControl.values(), openResult:async id=>{await listing();await open(id);}, prepareReferences:async()=>{if(referenceBlockReason())throw Error(referenceBlockReason());await flushReferenceRoles();}};
