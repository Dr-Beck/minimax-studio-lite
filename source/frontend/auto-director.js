'use strict';
// A separate explicit action; the ordinary idea form keeps its existing workflow.
(() => {
  const panel=document.createElement('details');panel.id='auto-director';
  panel.innerHTML=`<summary>${(globalThis.studioEnglish?"Automatic film · experimental":"Автоматический фильм · эксперимент")}</summary>
    <p>${(globalThis.studioEnglish?"The selected vision-capable writer will prepare scenes, review the video, regenerate if needed and assemble the film. All takes and feedback remain in the project.":"Выбранный сценарист со зрением составит сцены, посмотрит видео, при необходимости переснимет и соберёт фильм. Все дубли и замечания останутся в проекте.")}</p>
    <p class="muted">${(globalThis.studioEnglish?"Text, references and prepared keyframes are supported. For keyframes, prepare the materials and specify the total scene duration. Review audio yourself. The process does not resume automatically after Studio closes.":"Доступны текст, референсы и подготовленные ключевые кадры. Для кадров подготовьте материалы и укажите общую длительность сцен. Звук нужно оценить самостоятельно. После закрытия Studio автоматического продолжения нет.")}</p>
    <div class="button-row"><label>${(globalThis.studioEnglish?"Film length, sec":"Длина фильма, с")}<input id="director-length" type="number" min="2"  step="1" value="60"></label><label>${(globalThis.studioEnglish?"Takes per scene":"Дублей на сцену")}<input id="director-attempts" type="number" min="1" step="1" value="2"></label></div>
    <label><input id="director-until-accepted" type="checkbox"> ${(globalThis.studioEnglish?"Regenerate until the writer accepts":"Переснимать до принятия сценаристом")}</label><studio-help label="${(globalThis.studioEnglish?"When will regeneration stop?":"Когда остановится пересъёмка?")}" text="${(globalThis.studioEnglish?"The writer can regenerate a scene until acceptance; use the button to stop. Errors are not retried automatically. It does not review audio.":"Сценарист может переснимать сцену до принятия; работу можно остановить кнопкой. При ошибке автоповтор не выполняется. Звук он не оценивает.")}" example="${(globalThis.studioEnglish?"if the first take is rejected, the writer tries another.":"если первый дубль не принят, сценарист попробует следующий.")}"></studio-help>
    <div class="button-row"><button id="director-start" type="button">${(globalThis.studioEnglish?"Create film automatically":"Создать фильм автоматически")}</button><button id="director-stop" type="button" hidden>${(globalThis.studioEnglish?"Stop automatic film":"Остановить автоматический фильм")}</button><button id="director-result" type="button" hidden>${(globalThis.studioEnglish?"Watch film":"Посмотреть фильм")}</button></div><p id="director-status" role="status"></p>`;
  $('idea-form').after(panel);
  $('director-start').title=(globalThis.studioEnglish?"Start automatic scene creation and film assembly":"Запустить автоматическое создание сцен и сборку фильма");$('director-stop').title=(globalThis.studioEnglish?"Stop automatic film creation":"Остановить автоматическое создание фильма");$('director-result').title=(globalThis.studioEnglish?"Open the assembled film":"Открыть готовую сборку фильма");
  let projectId=null,readiness=null,checkingReadiness=false;
  const job=()=>[...(state.project?.jobs||[])].reverse().find(j=>j.kind==='director');
  async function checkReadiness(){
    if(checkingReadiness)return;
    checkingReadiness=true;
    try{readiness=await api('/api/auto-director/readiness');}
    catch(error){readiness={ready:false,reason:error.message||(globalThis.studioEnglish?"Could not check the writer.":"Не удалось проверить сценариста.")};}
    finally{checkingReadiness=false;window.studioUX.update();}
  }
  const old=window.studioUX.update;
  window.studioUX.update=()=>{
    old();const latest=job(),active=latest&&activeStatuses.includes(latest.status),busy=state.busy||hasActiveJob();
    const mode=state.project?mediaMode():state.newProjectMode||'standard';
    const supported=['standard','references','keyframes'].includes(mode),ready=readiness?.ready===true;
    panel.hidden=state.tab!=='idea';
    if(projectId!==state.selected){projectId=state.selected;$('director-length').value=state.project&&(state.project.plan?.trim()||mode==='keyframes')?Math.round(state.project.scenes.reduce((sum,s)=>sum+s.duration,0)):60;}
    $('director-start').disabled=busy||!state.online||!supported||!ready;
    $('director-length').disabled=busy;$('director-attempts').disabled=busy;$('director-until-accepted').disabled=busy;
    $('director-attempts').closest('label').hidden=$('director-until-accepted').checked;
    $('director-stop').hidden=!active;$('director-stop').disabled=state.busy||latest?.status==='cancelling';
    $('director-result').hidden=latest?.status!=='completed'||!state.project?.export_url;
    const child=state.project?.jobs?.find(j=>j.id===latest?.child_job_id&&activeStatuses.includes(j.status));
    $('director-status').textContent=(child?.message&&(globalThis.studioMessage?.(child.message)??child.message))||(latest?.message&&(globalThis.studioMessage?.(latest.message)??latest.message))||(!supported?(globalThis.studioEnglish?"Use regular scene preparation for this mode.":"Для этого режима используйте обычную подготовку сцены."):ready?(globalThis.studioEnglish?"Ready: ":"Готово: ")+((globalThis.studioMessage?.(readiness?.reason)??readiness?.reason)||(globalThis.studioEnglish?"a vision-capable writer is selected.":"сценарист со зрением выбран.")):(globalThis.studioMessage?.(readiness?.reason)??readiness?.reason)||(globalThis.studioEnglish?"Checking the writer…":"Проверяем сценариста…"));
  };
  $('director-start').onclick=()=>mutation(async()=>{
    if(readiness?.ready!==true)throw Error((globalThis.studioMessage?.(readiness?.reason)??readiness?.reason)||(globalThis.studioEnglish?"First choose a vision-capable writer.":"Сначала выберите сценариста со зрением."));
    if(!$('director-length').reportValidity())return;
    const values=readIdea();if(!values.idea)throw Error((globalThis.studioEnglish?"First describe the film story.":"Сначала опишите сценарий фильма."));
    if(changedIdea()&&hasFinishedVideo())throw Error((globalThis.studioEnglish?"Create a new project for a new story. All existing takes are preserved.":"Для нового сценария создайте новый проект. Все снятые дубли сохранены."));
    await window.studioGeneration?.ensure();
    if(!$('quick-steps').reportValidity()||window.studioSeed&&!window.studioSeed.valid())return;
    if(state.selected){remember('idea',changedIdea()?{...values,plan:'',story_bible:''}:values);await save('idea');await save('scene');}
    else{
      const p=await api('/api/projects','POST',values);state.drafts.delete(draftKey('idea'));
      state.selected=p.id;state.project=p;state.scene=0;state.take=null;state.restoreChecked=true;
      try{localStorage.setItem('minimax:last-project',p.id);}catch{}
    }
    await window.studioCharacters?.applyPending();await window.studioSceneLora?.applyPending?.();await window.studioNewMedia?.attachPending();
    await projectPost('/auto-director',{confirmed:true,target_seconds:Number($('director-length').value),max_attempts:Number($('director-attempts').value),until_accepted:$('director-until-accepted').checked});
    state.projects=(await api('/api/projects')).projects;panel.open=true;
  },{skipSave:true});
  $('director-stop').onclick=()=>mutation(async()=>{const current=job();if(current)await api('/api/jobs/'+current.id+'/cancel','POST',{});state.project=await api(apiPath());});
  $('director-result').onclick=()=>changeTab('film');
  $('director-until-accepted').onchange=()=>window.studioUX.update();
  document.addEventListener('studio:writer-changed',checkReadiness);
  window.studioUX.update();
  checkReadiness();
})();
