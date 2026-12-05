'use strict';
// One idea, one video. Reuse the existing controls and revision-aware saves.
(() => {
  document.body.classList.add('idea-first');
  const main=document.querySelector('main'), rail=document.createElement('aside');
  const stepNavigation=main.querySelector('.steps'),pageActions=main.querySelector('.studio-page-actions');if(stepNavigation&&pageActions)stepNavigation.append(pageActions);
  rail.id='creation-options';rail.setAttribute('aria-label',(globalThis.studioEnglish?"Video settings":"Параметры видео"));main.append(rail);
  const handle=document.createElement('div');handle.className='creation-rail-resize';handle.tabIndex=0;handle.setAttribute('role','separator');handle.setAttribute('aria-orientation','vertical');handle.setAttribute('aria-label',(globalThis.studioEnglish?"Resize the settings panel":"Изменить ширину панели параметров"));rail.append(handle);
  function resizeRail(width,save=true){const max=Math.max(200,Math.min(600,main.getBoundingClientRect().width-300));width=Math.max(200,Math.min(max,Math.round(width)));document.body.classList.add('rail-resized');document.body.style.setProperty('--creation-rail-width',width+'px');handle.setAttribute('aria-valuenow',String(width));handle.setAttribute('aria-valuemin','200');handle.setAttribute('aria-valuemax',String(Math.round(max)));if(save)try{localStorage.setItem('minimax:creation-rail-width',String(width));}catch{}}
  try{const saved=Number(localStorage.getItem('minimax:creation-rail-width'));if(saved>=200)resizeRail(saved,false);}catch{}
  handle.addEventListener('pointerdown',event=>{if(event.button!==0)return;event.preventDefault();const x=event.clientX,width=rail.getBoundingClientRect().width;handle.setPointerCapture(event.pointerId);function move(e){resizeRail(width+x-e.clientX);}function end(){handle.removeEventListener('pointermove',move);handle.removeEventListener('pointerup',end);handle.removeEventListener('pointercancel',end);}handle.addEventListener('pointermove',move);handle.addEventListener('pointerup',end);handle.addEventListener('pointercancel',end);});
  handle.addEventListener('keydown',event=>{if(!['ArrowLeft','ArrowRight'].includes(event.key))return;event.preventDefault();resizeRail(rail.getBoundingClientRect().width+(event.key==='ArrowLeft'?16:-16));});
  const form=$('idea-form'), titleLabel=$('title').closest('label');titleLabel.hidden=true;
  const face=$('face-refine'),faceOption=face.closest('label');
  faceOption.lastChild.textContent=(globalThis.studioEnglish?" Face enhancement":" Улучшение лица");
  faceOption.title=(globalThis.studioEnglish?"A separate pass after generation enhances facial details.":"После генерации — отдельный проход для деталей лица.");
  const faceHelp=document.createElement('studio-help');faceHelp.setAttribute('label',(globalThis.studioEnglish?"How does face enhancement work?":"Как улучшается лицо?"));faceHelp.setAttribute('text',(globalThis.studioEnglish?"After generation, a separate pass handles one person using a character photo, the first scene reference, or a video frame if neither is available. Review the result.":"После генерации выполняется отдельный проход для одного человека: используется фото персонажа, первый референс сцены или, при их отсутствии, кадр видео. Результат нужно проверить."));faceHelp.setAttribute('example',(globalThis.studioEnglish?"add a character photo and compare the enhanced version with the original take.":"добавьте фото героя и сравните обработанную версию с исходным дублем."));
  const faceRow=document.createElement('div');faceRow.className='creation-face-row';faceOption.before(faceRow);faceRow.append(faceOption,faceHelp);
  const steps=$('quick-steps').closest('label'),stepsHelp=$('generation-steps-help'),stepsRow=document.createElement('div');stepsRow.className='creation-steps-row';steps.before(stepsRow);stepsRow.append(steps,stepsHelp);
  $('idea').rows=4;$('idea').placeholder=(globalThis.studioEnglish?"Describe the video you want…":"Опишите, какое видео хотите получить…");
  $('idea').closest('label').firstChild.textContent=(globalThis.studioEnglish?"What would you like in the video?":"Что хотите получить в видео?");
  const multi=document.createElement('details');multi.id='multiple-scenes';multi.innerHTML=("<summary>"+(globalThis.studioEnglish?"Multiple scenes at once":"Несколько сцен сразу")+"</summary>");
  form.querySelector('.form-footer').before(multi);multi.append($('scene-number').closest('label'));
  const media=document.createElement('section');media.id='idea-media-options';
  form.before(media);
  const rename=document.createElement('button');rename.id='rename-project';rename.type='button';rename.className='quiet';rename.textContent='✎';rename.title=(globalThis.studioEnglish?"Rename project":"Переименовать проект");rename.setAttribute('aria-label',(globalThis.studioEnglish?"Rename project":"Переименовать проект"));$('project-title').after(rename);
  const dialog=document.createElement('dialog');dialog.id='rename-project-dialog';dialog.innerHTML=("<form><h2>"+(globalThis.studioEnglish?"Project name":"Название проекта")+"</h2><label>"+(globalThis.studioEnglish?"Name":"Название")+"<input id=\"rename-project-value\" maxlength=\"120\" required></label><div class=\"button-row\"><button type=\"button\">"+(globalThis.studioEnglish?"Cancel":"Отмена")+"</button><button class=\"primary\" type=\"submit\">"+(globalThis.studioEnglish?"Save":"Сохранить")+"</button></div><p role=\"alert\"></p></form>");document.body.append(dialog);
  rename.onclick=()=>{$('rename-project-value').value=state.project?.title||'';dialog.querySelector('[role=alert]').textContent='';dialog.showModal();$('rename-project-value').select();};
  dialog.querySelector('[type=button]').onclick=()=>dialog.close();
  dialog.querySelector('form').onsubmit=e=>{e.preventDefault();mutation(async()=>{try{state.project=await api(apiPath(),'PUT',{revision:state.project.revision,title:$('rename-project-value').value.trim()});state.projects=(await api('/api/projects')).projects;state.navSignature=null;dialog.close();}catch(error){dialog.querySelector('[role=alert]').textContent=error.message;throw error;}});};
  $('new-project').title=(globalThis.studioEnglish?'New project':'Новый проект');
  const manualPlan=document.createElement('button');manualPlan.id='manual-scene-setup';manualPlan.type='button';manualPlan.textContent=(globalThis.studioEnglish?"Configure scenes manually":"Настроить сцены вручную");form.querySelector('.form-footer').prepend(manualPlan);manualPlan.onclick=()=>{const mode=$('duration-mode');mode.value='scenes';mode.dispatchEvent(new Event('change',{bubbles:true}));$('multiple-scenes').open=true;$('scene-number').focus();};
  const old=window.studioUX.update;
  let layoutProject=null;
  window.studioUX.update=()=>{
    old();const p=state.project,scene=sceneObject(),idea=state.tab==='idea',busy=state.busy||hasActiveJob();
    if(layoutProject!==state.selected&&(!state.selected||p?.id===state.selected)){layoutProject=state.selected;multi.open=(p?.scene_count||1)>1;media.open=true;}
    rail.hidden=!['idea','scenes','film'].includes(state.tab);rail.classList.toggle('film-processing',state.tab==='film');document.body.classList.toggle('has-creation-options',!rail.hidden);
    if(innerWidth<=760){const anchor=idea?form.querySelector('.form-footer'):state.tab==='film'?null:$('quick-generation');if(anchor&&anchor.previousElementSibling!==rail)anchor.before(rail);else if(state.tab==='film'&&rail.parentElement!==$('film-panel'))$('film-panel').prepend(rail);}
    else {const target=innerWidth>1000?document.querySelector('.shell'):main;if(rail.parentElement!==target)target.append(rail);}
    rename.hidden=!p;rename.disabled=busy;
    document.body.classList.toggle('single-video',(p?.scenes?.length||1)===1);
    const result=scene?.takes?.find(t=>t.id===state.take);
    if($('scene-milestones')&&result?.status==='completed')$('scene-milestones').hidden=true;
    for(const element of [$('visible-generation-method'),$('scene-characters'),window.studioSceneLora?.box,$('turbo-lora-option'),faceRow])if(element&&element.parentElement!==rail)rail.append(element);
    face.disabled=busy||!state.online;
    if($('scene-characters')){
      $('scene-characters-choose').textContent=(p?.refmod_cast||scene?.refmods||[]).length?(globalThis.studioEnglish?"Characters…":"Персонажи…"):(globalThis.studioEnglish?"+ Character":"+ Персонаж");
      $('scene-characters-create').textContent=(globalThis.studioEnglish?"Create":"Создать");
    }
    media.hidden=!idea;
    if(idea){
      const resolution=$('resolution-mp').closest('label');if(stepsRow.parentElement!==resolution.parentElement)resolution.after(stepsRow);
      for(const element of [$('start-tasks'),document.querySelector('.bookend-choice'),$('new-media-inputs'),mediaPanel])if(element&&element.parentElement!==media)media.append(element);
      mediaPanel.hidden=!p;
      const nonText=mediaMode()!=='standard'||(!p&&!['standard','references'].includes(state.newProjectMode||'standard'));
      if(nonText)media.open=true;
      const count=Number($('scene-number').value);if(count>1)multi.open=true;
      manualPlan.hidden=!window.studioDuration?.continuous();manualPlan.disabled=busy||!state.online;
      form.querySelector('[type=submit]').textContent=window.studioDuration?.continuous()?(globalThis.studioEnglish?"Create video":"Создать видео"):nonText?(globalThis.studioEnglish?"Prepare scene":"Подготовить сцену"):count>1?(globalThis.studioEnglish?"Write script":"Составить сценарий"):changedIdea()&&hasFinishedVideo()?(globalThis.studioEnglish?"Create new video":"Создать новое видео"):(globalThis.studioEnglish?"Create video":"Создать видео");
    }else {mediaPanel.hidden=false;if(stepsRow.parentElement!==$('generation-settings').parentElement)$('generation-settings').before(stepsRow);}
    $('idea-hint').textContent='';
    if(!p)$('project-title').textContent=(globalThis.studioEnglish?'New project':'Новый проект');
    document.querySelector('[data-tab=idea]').textContent=(globalThis.studioEnglish?"Idea":"Идея");
    document.querySelector('[data-tab=plan]').textContent=(globalThis.studioEnglish?"Script":"Сценарий");
    document.querySelector('[data-tab=scenes]').textContent=(globalThis.studioEnglish?"Video":"Видео");
    document.querySelector('[data-tab=film]').textContent=(globalThis.studioEnglish?"Film":"Фильм");
  };
  form.addEventListener('input',()=>{
    const count=Number($('scene-number').value);
    if(mediaMode()==='standard')form.querySelector('[type=submit]').textContent=count>1?(globalThis.studioEnglish?"Write script":"Составить сценарий"):changedIdea()&&hasFinishedVideo()?(globalThis.studioEnglish?"Create new video":"Создать новое видео"):(globalThis.studioEnglish?"Create video":"Создать видео");
  });
  // Each moved control retains its own validation and explicit save handler.
  window.addEventListener('resize',()=>{if(innerWidth>999&&document.body.classList.contains('rail-resized'))resizeRail(parseFloat(document.body.style.getPropertyValue('--creation-rail-width')),false);window.studioUX.update();});
  window.studioUX.update();
})();
