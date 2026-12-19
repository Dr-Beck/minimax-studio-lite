"use strict";
(() => {
  const button=document.createElement('button');button.id='extend-film';button.type='button';button.textContent=(globalThis.studioEnglish?"Continue film":"Продолжить фильм");button.className='primary';
  const actions=document.createElement('div');actions.className='button-row';actions.id='film-primary-actions';$('film-other-version').before(actions);actions.append($('export-film'),button);
  const continuationInfo=document.createElement('p');continuationInfo.className='muted';actions.after(continuationInfo);
  const finalActions=document.createElement('section');finalActions.id='scene-final-actions';finalActions.hidden=true;finalActions.setAttribute('aria-label',(globalThis.studioEnglish?"Video actions":"Действия с видео"));
  finalActions.innerHTML=("<button type=\"button\" class=\"primary\" id=\"scene-add-scene\">"+(globalThis.studioEnglish?"Continue video":"Продолжить видео")+"</button><button type=\"button\" id=\"scene-new-take\">"+(globalThis.studioEnglish?"New take":"Новый дубль")+"</button><button type=\"button\" id=\"scene-build-film\">"+(globalThis.studioEnglish?"Assemble film":"Собрать фильм")+"</button>");
  document.querySelector('.viewer').after(finalActions);
  const finalPreview=document.createElement('button');finalPreview.id='scene-final-preview';finalPreview.type='button';finalPreview.textContent=globalThis.studioEnglish?'Generate preview':'Сгенерировать превью';finalPreview.onclick=()=>mutation(()=>renderScene({preview:true}));finalActions.append(finalPreview);
  const repeatActions=$('retry-scene').parentElement;
  function currentSelectionFilm(){
    const p=state.project,scenes=p?.scenes||[];
    if(!scenes.length||sceneObject()?.accepted_take_id!==state.take||scenes.some(s=>!s.accepted_take_id))return null;
    return [...(p.exports||[])].reverse().find(e=>!e.stale&&e.url&&e.available!==false&&Array.isArray(e.take_ids)&&
      e.take_ids.length===scenes.length&&e.take_ids.every((id,i)=>id===scenes[i].accepted_take_id))||null;
  }
  $('scene-build-film').onclick=async()=>{
    const readyFilm=currentSelectionFilm();
    if(readyFilm){state.exportView=readyFilm.url;changeTab('film');return;}
    let ready=false;await mutation(async()=>{if(sceneObject().accepted_take_id!==state.take)await projectPost(`/scenes/${state.scene}/accept`,{take_id:state.take,continue:false});state.tab='film';ready=true;});if(ready)$('export-film').click();
  };
  $('scene-new-take').textContent=(globalThis.studioEnglish?"Edit / regenerate":"Исправить / переснять");
  $('scene-new-take').title=(globalThis.studioEnglish?"Tell the writer what to change: regenerate the clip or edit the finished video":"Опишите сценаристу, что изменить: переснять ролик или исправить готовое видео");
  $('scene-build-film').title=(globalThis.studioEnglish?"Select this take and start film assembly":"Выбрать этот дубль и запустить сборку фильма");
  $('scene-new-take').onclick=()=>window.studioCorrection.open('reshoot');
  const dialog=document.createElement('dialog');dialog.id='extend-film-dialog';
  dialog.innerHTML=("<form id=\"extend-film-form\"><h2>"+(globalThis.studioEnglish?"Continue video":"Продолжить видео")+"</h2><label>"+(globalThis.studioEnglish?"What happens next?":"Что произойдёт дальше?")+"<textarea id=\"extend-film-idea\" rows=\"4\" maxlength=\"20000\" placeholder=\""+(globalThis.studioEnglish?"Describe the next scene…":"Опишите следующую сцену…")+"\" required></textarea></label><label>"+(globalThis.studioEnglish?"Duration, seconds":"Длительность, секунд")+"<input id=\"extend-film-duration\" type=\"number\" value=\"8\" min=\"2\" max=\"15\" required></label><p class=\"muted\" id=\"extend-film-source\"></p><div class=\"button-row\"><button id=\"extend-film-close\" type=\"button\">"+(globalThis.studioEnglish?"Cancel":"Отмена")+"</button><button type=\"submit\" class=\"primary\">"+(globalThis.studioEnglish?"Create continuation":"Создать продолжение")+"</button></div><p id=\"extend-film-error\" role=\"alert\"></p></form>");
  const motionChoice=document.createElement('label');motionChoice.innerHTML='<input id="extend-with-motion" type="checkbox"> '+(globalThis.studioEnglish?'Set up movement in Kimodo before creating video':'Сначала настроить движение в Kimodo');
  dialog.querySelector('#extend-film-source').before(motionChoice);
  document.body.append(dialog);let source=null;
  $('extend-film-close').title=(globalThis.studioEnglish?"Close without creating a continuation":"Закрыть окно без создания продолжения");
  $('extend-film-form').querySelector('[type=submit]').title=(globalThis.studioEnglish?"Select this take and create a continuation from the description":"Выбрать этот дубль и создать продолжение по описанию");
  const continuity=document.createElement('details');continuity.id='extension-continuity';continuity.innerHTML=("<summary>"+(globalThis.studioEnglish?"Scene continuity":"Непрерывность сцены")+"</summary><label>"+(globalThis.studioEnglish?"Connection to previous video":"Связь с предыдущим видео")+"<select id=\"extend-continuity\"></select></label><label>"+(globalThis.studioEnglish?"Previous frames":"Предыдущих кадров")+"<input id=\"extend-context\" type=\"number\" value=\"22\" min=\"5\" max=\"56\" step=\"17\"></label>");
  $('extend-film-source').before(continuity);
  const frameNote=document.createElement('p');
  frameNote.className='muted';frameNote.hidden=true;frameNote.setAttribute('role','status');
  frameNote.textContent=globalThis.studioEnglish
    ? 'This duration leaves no room for the selected context. In Kimodo, choose “Create from the last frame” to keep the duration. Sound starts anew.'
    : 'При такой длительности выбранный контекст не помещается. В Kimodo выберите «Создать от последнего кадра», чтобы сохранить длительность. Звук начнётся заново.';
  continuity.after(frameNote);
  function updateFrameNote(){
    const context=$('extend-continuity').value==='none'?0:Number($('extend-context').value);
    frameNote.hidden=!$('extend-with-motion').checked||Number($('extend-film-duration').value)*24+context<=362;
  }
  dialog.addEventListener('input',updateFrameNote);
  dialog.addEventListener('change',updateFrameNote);
  for(const option of $('continuity-mode').options)$('extend-continuity').append(option.cloneNode(true));
  $('extend-continuity').onchange=()=>{$('extend-context').disabled=$('extend-continuity').value==='none';};
  function open(fromFilm=false){
    const p=state.project,s=fromFilm?p?.scenes?.at(-1):sceneObject();
    const current=p?.exports?.find(e=>e.url===p.export_url);
    const id=fromFilm?(p.scenes.length===1?current?.source_take_id||s?.accepted_take_id:s?.accepted_take_id):state.take;
    const t=s?.takes?.find(t=>t.id===id);
    if(!t||t.stale||t.status!=='completed')return;
    source={project:p.id,index:s.index,take:t.id};$('extend-film-error').textContent='';$('extend-film-idea').value='';$('extend-with-motion').checked=false;
    $('extend-film-duration').value=Math.min(14,s.duration||8);$('extend-film-source').textContent=`${(globalThis.studioEnglish?"Continue the current version: scene ":"Продолжим текущую версию: сцена ")}${s.index+1}${(globalThis.studioEnglish?", take ":", дубль ")}${s.takes.indexOf(t)+1}${(globalThis.studioEnglish?". It will be selected for the film.":". Он будет выбран для фильма.")}`;
    const guided=t.config?.generation_mode==='keyframes'||t.config?.render_spec?.generation_profile?.pipeline==='deno_7_1';
    $('extend-continuity').value=guided?'guide':'extender';$('extend-context').value='22';$('extend-context').disabled=false;continuity.open=false;
    for(const option of $('extend-continuity').options)option.disabled=guided&&['extender','masked_av'].includes(option.value);
    updateFrameNote();dialog.showModal();$('extend-film-idea').focus();
  }
  button.onclick=()=>open(true);
  $('scene-add-scene').onclick=()=>{
    if(state.project?.scenes?.[state.scene+1])return mutation(async()=>{if(sceneObject().accepted_take_id!==state.take)await projectPost(`/scenes/${state.scene}/accept`,{take_id:state.take,continue:false});state.scene++;state.take=null;state.tab='scenes';});
    open();
  };
  $('extend-film-close').onclick=()=>dialog.close();
  $('extend-film-form').onsubmit=e=>{e.preventDefault();mutation(async()=>{
    try{
      if(!source||source.project!==state.selected)throw Error((globalThis.studioEnglish?"Another project is selected. Open continuation again.":"Выбран другой проект. Откройте продолжение заново."));
      await window.localWriter?.ensure();
      const s=state.project.scenes[source.index];
      if(state.project.scenes.length>1&&s.accepted_take_id!==source.take)await projectPost(`/scenes/${source.index}/accept`,{take_id:source.take,continue:false});
      const withMotion=$('extend-with-motion').checked;
      const result=await projectPost('/extend',{idea:$('extend-film-idea').value,count:1,duration:Number($('extend-film-duration').value),continuity:$('extend-continuity').value,context_frames:Number($('extend-context').value),auto_render:!withMotion,...(state.project.scenes.length===1?{source_take_id:source.take}:{})});
      state.pendingExtension={project:state.selected,index:source.index+1,jobId:result.job_id,withMotion};dialog.close();state.tab='scenes';
    }catch(error){$('extend-film-error').textContent=error.message;throw error;}
  });};
  const choose=document.createElement('button');choose.id='film-choose-missing';choose.type='button';$('film-action-hint').after(choose);
  choose.onclick=()=>{const s=state.project?.scenes.find(s=>!StudioTimeline.accepted(s));if(s){state.scene=s.index;state.take=StudioTimeline.reviewTake(s)?.id||null;changeTab('scenes');}};
  const old=window.studioUX.update;window.studioUX.update=()=>{
    old();finalPreview.disabled=$('scene-preview').disabled;finalPreview.title=$('scene-preview').title;const p=state.project,missing=p?.scenes?.find(s=>!StudioTimeline.accepted(s)),s=sceneObject(),take=s?.takes?.find(t=>t.id===state.take),busy=state.busy||!state.online||hasActiveJob();
    if(p&&state.pendingExtension?.project===p.id){
      const pending=state.pendingExtension,created=p.scenes.find(s=>s.user_request?.job_id===pending.jobId);
      if(created){state.scene=created.index;state.take=null;state.pendingExtension=null;requestAnimationFrame(()=>{render();if(pending.withMotion){const url=new URL('/motion.html',location.origin);url.searchParams.set('from','scene');url.searchParams.set('project_id',p.id);url.searchParams.set('scene_index',String(created.index));url.searchParams.set('scene_id',created.id);url.searchParams.set('project_revision',String(p.revision));location.href=url.href;}});}
      else {const job=p.jobs?.find(j=>j.id===pending.jobId);if(job&&['failed','cancelled','interrupted'].includes(job.status)){state.pendingExtension=null;notify(job.message||(globalThis.studioEnglish?'Continuation was not created.':'Продолжение не создано.'));}}
    }
    const singleReady=p?.scenes?.length===1 && p.exports?.some(e=>e.source_take_id && e.url===p.export_url && e.available!==false);
    button.disabled=busy||!p?.scenes?.length||!!missing&&!singleReady;
    const viewingPrevious=!!state.exportView&&state.exportView!==p?.export_url;
    button.textContent=viewingPrevious?(globalThis.studioEnglish?"Continue current film":"Продолжить текущий фильм"):(globalThis.studioEnglish?"Continue film":"Продолжить фильм");
    button.title=viewingPrevious?(globalThis.studioEnglish?"The current project version will continue; the older version being viewed will be preserved.":"Продолжится текущая версия проекта; просматриваемая старая версия сохранится."):(globalThis.studioEnglish?"Continue the current project version":"Продолжить текущую версию проекта");
    continuationInfo.textContent=viewingPrevious?(globalThis.studioEnglish?"An older version is open. Continuation is created from the current project version.":"Сейчас открыта прежняя версия. Продолжение создаётся от текущей версии проекта."):'';
    $('export-film').hidden=!!singleReady;
    finalActions.hidden=state.tab!=='scenes'||take?.status!=='completed';
    const repeatHome=finalActions.hidden?$('scene-action-dock'):finalActions;
    if(repeatActions.parentElement!==repeatHome)repeatHome.append(repeatActions);
    $('scene-add-scene').disabled=busy||!!take?.stale||!!p?.scenes?.slice(0,state.scene).some(x=>!StudioTimeline.accepted(x))||take?.config?.generation_mode==='intro';
    $('scene-add-scene').textContent=p?.scenes?.[state.scene+1]?(globalThis.studioEnglish?"Next scene →":"Следующая сцена →"):(globalThis.studioEnglish?"Continue video":"Продолжить видео");
    $('scene-add-scene').title=take?.stale?(globalThis.studioEnglish?"A current take is required to continue":"Для продолжения нужен актуальный дубль"):take?.config?.generation_mode==='intro'?(globalThis.studioEnglish?"Continuation after a composite beginning is not yet available":"Продолжение после составного начала пока недоступно"):p?.scenes?.[state.scene+1]?(globalThis.studioEnglish?"Select this take and open the next scene":"Выбрать этот дубль и открыть следующую сцену"):(globalThis.studioEnglish?"Describe the continuation and create the next scene":"Описать продолжение и создать следующую сцену");
    $('scene-new-take').disabled=$('render-scene').disabled;
    $('scene-build-film').disabled=$('scene-add-scene').disabled;$('scene-build-film').hidden=(p?.scenes?.length||0)<2||state.scene!==(p?.scenes?.length||0)-1;
    const readyFilm=currentSelectionFilm();
    $('scene-build-film').textContent=readyFilm?(globalThis.studioEnglish?"Open finished film":"Открыть готовый фильм"):(globalThis.studioEnglish?"Assemble film":"Собрать фильм");
    $('scene-build-film').title=readyFilm?(globalThis.studioEnglish?"Open the completed film version":"Открыть уже готовую версию фильма"):(globalThis.studioEnglish?"Select this take and start film assembly":"Выбрать этот дубль и запустить сборку фильма");
    if(!finalActions.hidden&&!draft('scene'))$('scene-action-dock').hidden=true;
    choose.hidden=!missing||!!singleReady;choose.disabled=busy;choose.textContent=missing?`${(globalThis.studioEnglish?"Open scene ":"Открыть сцену ")}${missing.index+1}`:'';
    $('scene-number').max=String(Math.max(60,p?.scenes?.length||0));
    $('extend-film-form').querySelector('[type=submit]').disabled=busy;
  };
  window.studioUX.update();
})();

// Recreate a one-scene project, or only the selected scene of a longer film.
(() => {
  async function recreateVideo(){
    await window.localWriter?.ensure();
    const feedback=$('continuity').value;
    const take=sceneObject()?.takes?.find(t=>t.id===state.take&&t.status==='completed');
    if(state.project.scenes.length>1){
      const instruction=feedback.trim()?feedback:'Предложи новый вариант сценария и промпта этой сцены, сохранив общий замысел, важные условия, соседние сцены и непрерывность истории.';
      await projectPost(`/scenes/${state.scene}/rewrite`,{feedback:instruction,...(take?{take_id:take.id}:{}),auto_render:true});
      return;
    }
    const scene=readScene();
    const controls={steps:scene.steps,generation:scene.generation,face_refine:scene.face_refine,seed:scene.seed,seed_mode:scene.seed_mode};
    const values=state.tab==='idea'?{...controls,...readIdea()}:controls;
    const result=await api(apiPath()+'/fresh-plan','POST',{...values,revision:state.project.revision,auto_render:true,scene_index:state.scene,...(feedback.trim()?{feedback}:{}),...(take?{take_id:take.id}:{})});
    state.selected=result.project_id;state.scene=0;state.take=null;state.tab='scenes';
    localStorage.setItem('minimax:last-project',state.selected);
    state.project=await api(apiPath());state.projects=(await api('/api/projects')).projects;
  }
  function makeRecreateButton(){
    const button=document.createElement('button');button.type='button';
    button.onclick=()=>mutation(recreateVideo,{skipSave:state.project?.scenes?.length===1});
    return button;
  }
  const resultButton=makeRecreateButton(),ideaButton=makeRecreateButton(),failedButton=makeRecreateButton();
  const failedCorrection=document.createElement('button');failedCorrection.type='button';failedCorrection.id='failed-video-correction';failedCorrection.textContent=(globalThis.studioEnglish?"Write feedback":"Написать замечание");failedCorrection.onclick=()=>window.studioCorrection.open('reshoot');
  resultButton.id='fresh-video-result';ideaButton.id='fresh-video-idea';failedButton.id='fresh-video-failed';
  $('scene-final-actions').append(resultButton);
  $('idea-form').querySelector('.form-footer').append(ideaButton);
  $('scene-action-dock').append(failedButton,failedCorrection);
  const old=window.studioUX.update;
  function updateRecreateButtons(){
    old();const p=state.project,s=sceneObject(),take=s?.takes?.find(t=>t.id===state.take),jobs=p?.jobs||[],latest=jobs.at(-1);
    const eligible=!!p?.scenes?.length&&!!p.idea?.trim(),multiple=p?.scenes?.length>1;
    const busy=state.busy||!state.online||hasActiveJob();
    resultButton.hidden=!eligible||take?.status!=='completed';
    ideaButton.hidden=!eligible||multiple||!hasFinishedVideo();
    failedButton.hidden=!eligible||latest?.kind!=='render'||latest.scene_index!==state.scene||!['failed','interrupted','cancelled'].includes(latest.status);
    failedCorrection.hidden=failedButton.hidden;failedCorrection.disabled=busy;
    for(const b of [resultButton,ideaButton,failedButton]){
      b.disabled=busy;b.textContent=multiple?(globalThis.studioEnglish?"New scene script and video":"Новый сценарий сцены и видео"):(globalThis.studioEnglish?"New script and video":"Новый сценарий и видео");
      b.title=multiple?(globalThis.studioEnglish?"Rewrite only the current scene and its prompt, then create a new take. Old takes and other scenes are preserved.":"Переписать только текущую сцену и её промпт и создать новый дубль. Старые дубли и другие сцены сохранятся."):(globalThis.studioEnglish?"Create a separate project with a new script, prompt and one video. The current project is preserved.":"Создать отдельный проект: новый сценарий, промпт и одно видео. Текущий проект сохранится.");
    }
  }
  window.studioUX.update=updateRecreateButtons;
})();

// Keep a render action beside both prompt preparation and correction.
(() => {
  function makePromptRenderButton(){
    const button=document.createElement('button');button.type='button';button.className='primary';
    button.textContent=(globalThis.studioEnglish?"Create video with this prompt":"Создать видео с этим промптом");button.title=(globalThis.studioEnglish?"Create a new take with the current prompt without calling the writer":"Создать новый дубль с текущим промптом без вызова сценариста");
    button.onclick=()=>mutation(()=>rerenderScene(false));return button;
  }
  const prepared=makePromptRenderButton(),corrected=makePromptRenderButton();prepared.id='render-prepared-prompt';corrected.id='render-corrected-prompt';
  $('prepare-prompt').after(prepared);$('rewrite-render').after(corrected);
  const old=window.studioUX.update;
  function updatePromptRenderButtons(){
    old();const scene=sceneObject(),take=scene?.takes?.find(t=>t.id===state.take),text=$('prompt').value.trim();
    const jobs=(state.project?.jobs||[]).filter(j=>j.scene_index===state.scene);
    const promptJob=jobs.findLastIndex(j=>['prompt','rewrite'].includes(j.kind)&&j.status==='completed');
    const renderJob=jobs.findLastIndex(j=>j.kind==='render');
    const preparedSinceRender=promptJob>renderJob&&text===scene?.prompt?.trim();
    const changed=!!text&&(!take?.prompt||text!==take.prompt.trim()||preparedSinceRender);
    const busy=state.busy||!state.online||hasActiveJob();
    if(prepared.previousElementSibling!==$('prepare-prompt'))$('prepare-prompt').after(prepared);
    for(const b of [prepared,corrected]){b.hidden=!changed;b.disabled=busy;}
  }
  window.studioUX.update=updatePromptRenderButtons;
  $('prompt').addEventListener('input',updatePromptRenderButtons);
})();

// A saved comment is not proof that the writer incorporated it into the prompt.
(() => {
  const box=document.createElement('div');box.id='feedback-action-status';box.setAttribute('role','status');
  const message=document.createElement('p');
  const revise=document.createElement('button');revise.type='button';revise.className='primary';revise.textContent=(globalThis.studioEnglish?"Refine and create video":"Доработать и создать видео");
  revise.onclick=()=>mutation(()=>rewriteSceneWithFeedback(true));
  const usePrompt=document.createElement('button');usePrompt.type='button';usePrompt.textContent=(globalThis.studioEnglish?"Create video with this prompt":"Создать видео с этим промптом");
  usePrompt.title=(globalThis.studioEnglish?"Run the current prompt without another writer pass":"Запустить текущий промпт без новой работы сценариста");usePrompt.onclick=()=>mutation(()=>rerenderScene(false));
  box.append(message,revise,usePrompt);$('scene-final-actions').after(box);
  const old=window.studioUX.update;
  function updateFeedbackStatus(){
    old();const scene=sceneObject(),review=scene?.intent_review,conflict=review?.status==='conflict';
    const pending=feedbackPending(),busy=state.busy||!state.online||hasActiveJob();
    box.hidden=!scene||(!pending&&!conflict);
    message.textContent=conflict?(review.message||state.project?.notice||(globalThis.studioEnglish?"The writer could not fully reconcile the correction with the original idea. Review the new take.":"Сценарист не смог полностью согласовать исправление с исходным замыслом. Проверьте новый дубль.")):pending?(state.project?.notice||(globalThis.studioEnglish?"Feedback is saved but not yet applied to the prompt. Ask the writer to refine it or explicitly run the current prompt.":"Замечание сохранено, но ещё не применено к промпту. Доработайте его у сценариста или явно запустите текущий промпт.")):'';
    revise.disabled=busy||!$('continuity').value.trim();usePrompt.disabled=busy||!$('prompt').value.trim();
    usePrompt.hidden=!$('prompt').value.trim();
  }
  window.studioUX.update=updateFeedbackStatus;
})();

// Show one correction workflow at a time; preserve both drafts when switching.
(() => {
  const panel=$('video-correction'),edit=panel.querySelector('.existing-video-edit'),reshoot=document.createElement('section');
  reshoot.id='reshoot-panel';
  for(const child of [...panel.childNodes])if(child!==edit)reshoot.append(child);
  panel.prepend(reshoot);
  const choices=document.createElement('div');choices.className='correction-choices';choices.setAttribute('aria-label',(globalThis.studioEnglish?"Correction method":"Способ исправления"));
  let mode='reshoot';
  for(const [value,text] of [['reshoot',(globalThis.studioEnglish?"Regenerate with a new prompt":"Переснять по новому промпту")],['edit',(globalThis.studioEnglish?"Edit this video":"Править это видео")]]){
    const b=document.createElement('button');b.type='button';b.textContent=text;b.dataset.mode=value;b.title=value==='reshoot'?(globalThis.studioEnglish?"Choose regeneration with a new prompt":"Выбрать пересъёмку по новому промпту"):(globalThis.studioEnglish?"Choose to edit the displayed video":"Выбрать правку показанного видео");
    b.onclick=()=>{mode=value;draw();};choices.append(b);
  }
  panel.prepend(choices);
  function draw(){const take=sceneObject()?.takes?.find(t=>t.id===state.take&&t.status==='completed');if(!take)mode='reshoot';reshoot.hidden=mode!=='reshoot';edit.hidden=mode!=='edit';for(const b of choices.children){b.hidden=b.dataset.mode==='edit'&&!take;b.setAttribute('aria-pressed',String(b.dataset.mode===mode));}}
  window.studioCorrection={open(value='reshoot'){mode=value;window.studioEditing.openCorrection();draw();panel.scrollIntoView({block:'nearest'});(mode==='edit'?$('take-edit-feedback'):$('continuity')).focus();}};
  draw();
})();

// A preference for future takes is separate from a completed take's receipt.
(() => {
  const status=document.createElement('p');status.id='face-result';status.setAttribute('role','status');document.querySelector('.viewer').after(status);
  const face=$('refine-face');status.after(face);face.textContent=(globalThis.studioEnglish?"Process the face in this take":"Обработать лицо этого дубля");
  const correction=document.createElement('p');correction.id='correction-status';correction.setAttribute('role','status');$('rewrite-render').after(correction);
  const viewPrompt=document.createElement('button');viewPrompt.type='button';viewPrompt.className='quiet';viewPrompt.textContent=(globalThis.studioEnglish?"View prompt":"Посмотреть промпт");viewPrompt.title=(globalThis.studioEnglish?"Open the current scene prompt":"Открыть текущий промпт сцены");correction.after(viewPrompt);
  viewPrompt.onclick=()=>{for(let parent=$('prompt').parentElement;parent;parent=parent.parentElement)if(parent.tagName==='DETAILS')parent.open=true;$('prompt').scrollIntoView({block:'center'});$('prompt').focus();};
  const old=window.studioUX.update;window.studioUX.update=()=>{
    old();const s=sceneObject(),t=s?.takes?.find(t=>t.id===state.take),receipt=t?.face_refine||t?.config?.face_refine_skipped;
    status.hidden=t?.status!=='completed'||(!receipt&&!t?.config?.face_refine);status.dataset.status=receipt?.status||'unknown';
    status.textContent=receipt?.status==='completed'?(globalThis.studioEnglish?"✓ Face processing completed":"✓ Обработка лица выполнена"):receipt?.status==='no_face'?(globalThis.studioEnglish?"No face detected — processing was not applied":"Лицо не обнаружено — обработка не применена"):receipt?.status==='skipped'||receipt?.status==='failed'?(globalThis.studioEnglish?"Face enhancement was not completed. ":"Улучшение лица не выполнено. ")+((globalThis.studioMessage?.(receipt.message)??receipt.message)||(globalThis.studioEnglish?"Details are in the job log.":"Подробности в журнале задания.")):(globalThis.studioEnglish?"There is no confirmation that face processing ran for this take.":"Нет подтверждения обработки лица для этого дубля.");
    face.hidden=t?.status!=='completed'||receipt?.status==='completed';
    const continuity=$('scene-continuity-controls')||$('continuity-mode').closest('details');if(continuity)continuity.hidden=!s||s.index===0;
    $('manual-scenes').textContent=(globalThis.studioEnglish?"Edit scenes":"Редактировать сцены");
    const jobs=state.project?.jobs?.filter(j=>j.scene_index===state.scene)||[],active=jobs.find(j=>activeStatuses.includes(j.status)),last=[...jobs].reverse().find(j=>['rewrite','prompt'].includes(j.kind));
    correction.textContent=active?.kind==='rewrite'?(globalThis.studioEnglish?"Writer is correcting the prompt…":"Сценарист исправляет промпт…"):active?.kind==='prompt'?(globalThis.studioEnglish?"Writer is preparing the prompt…":"Сценарист готовит промпт…"):active?.kind==='render'?(globalThis.studioEnglish?"Video is generating. You can read and copy the prompt.":"Видео генерируется. Промпт можно читать и копировать."):last?.status==='completed'&&last.kind==='rewrite'?(globalThis.studioEnglish?"Prompt corrected. Review the text before creating a new take.":"Промпт исправлен. Проверьте текст перед созданием нового дубля."):'';
    const latest=jobs.at(-1);if(!active&&latest?.kind==='render'&&latest.status==='completed')correction.textContent=(globalThis.studioEnglish?"New take is ready.":"Новый дубль готов.");
    $('rewrite-render').textContent=(globalThis.studioEnglish?"Correct and create take":"Исправить и создать дубль");
    viewPrompt.hidden=!s?.prompt?.trim();
  };
})();
