'use strict';
// Same deferred script scope as app.js; no extra service or dependency.
(() => {
  const sidebar=document.querySelector('.sidebar'),shell=document.querySelector('.shell');
  const notifications=document.createElement('section');notifications.id='trash-notifications';notifications.setAttribute('aria-label',(globalThis.studioEnglish?"Deleted projects":"Удалённые проекты"));document.body.append(notifications);
  window.addEventListener('studio-project-trashed',event=>{
    const {id,title}=event.detail;const row=document.createElement('div');row.className='trash-toast';row.dataset.projectId=id;
    const message=document.createElement('span');message.setAttribute('role','status');message.textContent=`«${title}${(globalThis.studioEnglish?"” is in the trash. Files are preserved.":"» в корзине. Файлы сохранены.")}`;
    const undo=document.createElement('button');undo.type='button';undo.textContent=(globalThis.studioEnglish?"Restore":"Вернуть");
    undo.onclick=()=>{if(state.busy)return;undo.disabled=true;mutation(async()=>{try{const p=await api('/api/projects/'+id);await api('/api/projects/'+id+'/restore','POST',{revision:p.revision});hiddenProjects.delete(id);state.projects=(await api('/api/projects')).projects;state.navSignature=null;row.remove();}finally{undo.disabled=false;}});};
    let timer;const close=document.createElement('button');close.type='button';close.className='quiet';close.textContent='×';close.setAttribute('aria-label',(globalThis.studioEnglish?"Dismiss notification":"Скрыть уведомление"));close.onclick=()=>{clearTimeout(timer);row.remove();};row.append(message,undo,close);notifications.append(row);
    while(notifications.children.length>3)notifications.firstElementChild.remove();
    const dismiss=()=>{clearTimeout(timer);timer=setTimeout(()=>row.remove(),8000);};
    row.onpointerenter=row.onfocusin=()=>clearTimeout(timer);row.onpointerleave=row.onfocusout=dismiss;dismiss();
  });
  const grip=document.createElement('div');grip.className='sidebar-resizer';grip.tabIndex=0;
  grip.setAttribute('role','separator');grip.setAttribute('aria-orientation','vertical');grip.setAttribute('aria-label',(globalThis.studioEnglish?"Project list width":"Ширина списка проектов"));
  grip.title=(globalThis.studioEnglish?"Drag to resize. Use arrow keys for precise adjustment; double-click to reset.":"Потяните, чтобы изменить ширину. Стрелки — точная настройка; двойной щелчок — сброс.");
  sidebar.append(grip);
  let preferred=230;try{const saved=Number(localStorage.getItem('minimax:sidebar-width'));if(saved>=160&&saved<=520)preferred=saved;}catch{}
  const resize=(width,persist=true)=>{const max=Math.min(520,Math.max(160,innerWidth-420));const value=Math.round(Math.min(max,Math.max(160,width)));shell.style.setProperty('--sidebar-width',value+'px');grip.setAttribute('aria-valuemin','160');grip.setAttribute('aria-valuemax',String(max));grip.setAttribute('aria-valuenow',String(value));if(persist){preferred=value;try{localStorage.setItem('minimax:sidebar-width',String(value));}catch{}}};
  let drag=null;
  grip.onpointerdown=e=>{if(e.button!==0)return;drag={x:e.clientX,width:sidebar.getBoundingClientRect().width};grip.setPointerCapture(e.pointerId);document.body.classList.add('resizing-sidebar');e.preventDefault();};
  grip.onpointermove=e=>{if(drag)resize(drag.width+e.clientX-drag.x);};
  const release=()=>{drag=null;document.body.classList.remove('resizing-sidebar');};grip.onpointerup=release;grip.onpointercancel=release;grip.onlostpointercapture=release;
  grip.ondblclick=()=>resize(230);
  grip.onkeydown=e=>{if(['ArrowLeft','ArrowRight','Home'].includes(e.key)){e.preventDefault();resize(e.key==='Home'?230:sidebar.getBoundingClientRect().width+(e.key==='ArrowLeft'?-20:20));}};
  window.addEventListener('resize',()=>resize(preferred,false));resize(preferred,false);

  const button=document.createElement('button');button.type='button';button.id='open-trash';button.textContent=(globalThis.studioEnglish?"Trash":"Корзина");button.className='quiet';sidebar.querySelector('.sidebar-foot').before(button);
  const dialog=document.createElement('dialog');dialog.id='trash-dialog';
  dialog.innerHTML=("<h2>"+(globalThis.studioEnglish?"Trash":"Корзина")+"</h2><p class=\"muted\">"+(globalThis.studioEnglish?"Restore projects or permanently delete their files. Copies in Output are retained.":"Восстановите проекты или удалите их файлы навсегда. Копии в Output сохранятся.")+"</p><button id=\"empty-trash\" type=\"button\" disabled>"+(globalThis.studioEnglish?"Empty trash":"Очистить корзину")+"</button><div id=\"trash-list\"></div><button id=\"close-trash\" type=\"button\">"+(globalThis.studioEnglish?"Close":"Закрыть")+"</button>");
  document.body.append(dialog);document.getElementById('close-trash').onclick=()=>dialog.close();
  const trashStatus=document.createElement('p');trashStatus.id='trash-status';trashStatus.setAttribute('role','status');dialog.querySelector('#trash-list').before(trashStatus);
  const retryTrash=document.createElement('button');retryTrash.type='button';retryTrash.className='quiet';retryTrash.textContent=(globalThis.studioEnglish?"Refresh trash":"Обновить корзину");retryTrash.onclick=()=>{trashStatus.textContent=(globalThis.studioEnglish?"Loading…":"Загружаем…");loadTrash().then(()=>trashStatus.textContent='').catch(e=>trashStatus.textContent=e.message);};trashStatus.after(retryTrash);
  const emptyTrash=document.getElementById('empty-trash');let trashProjects=[],trashBusy=false;
  async function removeTrash(projects){
    if(trashBusy||!projects.length)return;
    const changed=projects.some(p=>p.deferredChanged);
    if(!confirm((changed?(globalThis.studioEnglish?"Some projects changed since the previous request. Check the new files before deletion.\n\n":"Некоторые проекты изменились после прежнего запроса. Проверьте новые файлы перед удалением.\n\n"):'')+(projects.length===1?`${(globalThis.studioEnglish?"Permanently delete “":"Удалить «")}${projects[0].title}${(globalThis.studioEnglish?"” and its project files?":"» и файлы проекта навсегда?")}`:`${(globalThis.studioEnglish?"Empty the trash: permanently delete ":"Очистить корзину: удалить ")}${projects.length}${(globalThis.studioEnglish?" projects and their files?":" проектов и их файлы навсегда?")}`)))return;
    trashBusy=true;emptyTrash.disabled=true;dialog.querySelectorAll('#trash-list button').forEach(b=>b.disabled=true);
    try{
      const result=await api('/api/trash/empty','POST',{confirmed:true,projects:projects.map(p=>({id:p.id,revision:p.revision}))});
      if(result.deleted.includes(state.selected))resetProjectDraft();
      notifications.replaceChildren();state.projects=(await api('/api/projects')).projects;state.navSignature=null;render();
      await loadTrash();
      trashStatus.textContent=`${(globalThis.studioEnglish?"Deleted: ":"Удалено: ")}${result.deleted.length}.`+((result.deferred||[]).length?`${(globalThis.studioEnglish?" Deferred: ":" Отложено: ")}${result.deferred.length}${(globalThis.studioEnglish?". Check projects after work finishes and confirm deletion again.":". Проверьте проекты после работы и подтвердите удаление повторно.")}`:'')+(result.errors.length?(globalThis.studioEnglish?" Remaining: ":" Остались: ")+result.errors.map(e=>(projects.find(p=>p.id===e.id)?.title||e.id)+': '+e.message).join('; '):'');
    }catch(e){trashStatus.textContent=e.message;}
    finally{trashBusy=false;emptyTrash.disabled=!trashProjects.length;dialog.querySelectorAll('#trash-list button').forEach(b=>b.disabled=false);}
  }
  emptyTrash.onclick=()=>removeTrash(trashProjects.slice());
  async function loadTrash(){
    const list=document.getElementById('trash-list');emptyTrash.disabled=true;
    const data=await api('/api/trash');trashProjects=data.projects;list.replaceChildren();
    emptyTrash.disabled=trashBusy||!trashProjects.length;
    if(!trashProjects.length){list.textContent=(globalThis.studioEnglish?"Trash is empty":"Корзина пуста");return;}
    for(const p of trashProjects){
      const row=document.createElement('div');row.className='trash-row';const title=document.createElement('span');title.textContent=p.title;
      const pending=(data.deferred||[]).find(item=>item.id===p.id);
      p.deferredChanged=Boolean(pending&&pending.changed);
      if(pending){title.textContent+=pending.changed?(globalThis.studioEnglish?" · data changed":" · данные изменились"):(globalThis.studioEnglish?" · deletion deferred":" · удаление отложено");title.title=pending.message||'';}
      const restore=document.createElement('button');restore.type='button';restore.textContent=(globalThis.studioEnglish?"Restore":"Восстановить");restore.disabled=trashBusy;
      restore.onclick=()=>{if(trashBusy)return;mutation(async()=>{await api('/api/projects/'+p.id+'/restore','POST',{revision:p.revision});hiddenProjects.delete(p.id);state.projects=(await api('/api/projects')).projects;state.navSignature=null;render();await loadTrash();});};
      const remove=document.createElement('button');remove.type='button';remove.textContent=pending?(globalThis.studioEnglish?"Confirm deletion":"Подтвердить удаление"):(globalThis.studioEnglish?"Delete permanently":"Удалить навсегда");remove.disabled=trashBusy;remove.onclick=()=>removeTrash([p]);
      row.append(title,restore,remove);list.append(row);
      if(pending){const cancel=document.createElement('button');cancel.type='button';cancel.textContent=(globalThis.studioEnglish?"Cancel deletion":"Отменить удаление");cancel.onclick=()=>mutation(async()=>{await api('/api/trash/cancel-deferred','POST',{id:p.id});await loadTrash();});row.append(cancel);}
    }
  }
  button.onclick=()=>{dialog.showModal();trashStatus.textContent=(globalThis.studioEnglish?"Loading trash…":"Загружаем корзину…");loadTrash().then(()=>trashStatus.textContent='').catch(e=>trashStatus.textContent=e.message);};
  const noticeObserver=new MutationObserver(()=>{if(dialog.open&&!$('notice').hidden)trashStatus.textContent=$('notice').querySelector('span').textContent;});noticeObserver.observe($('notice'),{childList:true,subtree:true,attributes:true,attributeFilter:['hidden']});
  // One choice controls both FPS and its required interpolation, not two conflicting menus.
  const fps=document.getElementById('export-fps'),interpolation=document.getElementById('export-interpolation');
  interpolation.closest('label').hidden=true;
  const fixed=document.createElement('p');fixed.className='export-fixed';fps.closest('.form-grid').after(fixed);
  for(const option of fps.options){const value=String(Number(option.value));option.value=value;option.textContent=Number(value)===24?(globalThis.studioEnglish?"24 fps · original smoothness":"24 fps · исходная плавность"):value+(globalThis.studioEnglish?" fps · smoother with RIFE":" fps · плавнее с RIFE");}
  const updateExportUI=()=>{const composite=hasCompositeExport();fps.closest('label').hidden=composite;fixed.hidden=!composite;fixed.textContent=(globalThis.studioEnglish?"Export: 24 fps. Frame-rate enhancement is not yet available for videos with an added intro or outro.":"Экспорт: 24 fps. Для роликов с добавленным интро или аутро повышение частоты кадров пока недоступно.");
    document.getElementById('export-settings-hint').hidden=composite;
    const explanation=document.querySelector('.export-options>p.muted:not(#export-settings-hint)');if(explanation)explanation.hidden=true;
    const count=state.project?.scenes?.length||0;checkBoundary.hidden=count<2&&!composite;checkBoundary.textContent=composite&&count===1?(globalThis.studioEnglish?"View the join with the source":"Посмотреть стык с исходником"):(globalThis.studioEnglish?"View transitions between scenes":"Посмотреть переходы между сценами");
  };
  new MutationObserver(updateExportUI).observe(document.getElementById('export-settings-hint'),{childList:true,characterData:true,subtree:true});updateExportUI();

  const form=document.getElementById('scene-form'),advanced=document.createElement('details');advanced.id='advanced-scene';
  advanced.innerHTML=("<summary>"+(globalThis.studioEnglish?"Scene prompt":"Промпт сцены")+"</summary>");
  const promptLabel=document.getElementById('prompt').closest('label'),technical=document.getElementById('attention').closest('.form-grid');
  const continuity=document.getElementById('continuity').closest('details');
  form.querySelector('.render-actions').before(advanced);advanced.append(promptLabel,technical,continuity);
  const manualCheck=document.getElementById('confirm-prompt');advanced.append(manualCheck);
  form.querySelectorAll(':scope>p.render-note').forEach(p=>advanced.append(p));
  const quality=form.querySelector('.quality');if(quality?.nextElementSibling?.classList.contains('seed-note'))quality.nextElementSibling.remove();quality?.remove();
  const correction=document.createElement('section');correction.id='video-correction';correction.className='panel';correction.innerHTML=("<h3>"+(globalThis.studioEnglish?"Create video again":"Создать видео заново")+"</h3>");
  document.querySelector('.review-bar').after(correction);
  feedbackLabel.firstChild.textContent=(globalThis.studioEnglish?"What should change in the scene prompt":"Что изменить в промпте сцены");$('continuity').placeholder=(globalThis.studioEnglish?"For example: the motorcycle stays still until the rabbit sits down and takes the handlebars. Only then does it start moving.":"Например: мотоцикл должен стоять, пока заяц не сядет и не возьмётся за руль. Только после этого он начинает ехать.");
  correction.append(feedbackLabel,rewriteButton,rewriteHint);rewriteButton.textContent=(globalThis.studioEnglish?"Correct description":"Исправить описание");rewriteHint.textContent=(globalThis.studioEnglish?"The writer receives your feedback, the selected take request and the whole script. It does not watch the video itself.":"Сценарист получает ваше замечание, текст запроса выбранного дубля и весь сценарий. Само видео он не просматривает.");
  $('continuity').addEventListener('input',()=>remember('scene'));
  $('context-frames').addEventListener('change',()=>remember('scene'));
  const stamp=document.createElement('button');stamp.type='button';stamp.className='quiet';stamp.textContent=(globalThis.studioEnglish?"Use the player position":"Указать момент из плеера");stamp.onclick=()=>{const seconds=$('video').currentTime||0;const stampText=`На ${Math.floor(seconds/60)}:${String(Math.floor(seconds%60)).padStart(2,'0')}: `;$('continuity').value+=($('continuity').value?'\n':'')+stampText;remember('scene');$('continuity').focus();};feedbackLabel.before(stamp);
  stamp.title=(globalThis.studioEnglish?"Add the current player time to feedback":"Добавить текущее время плеера в замечание");
  const next=document.createElement('button');next.id='scene-next-step';next.type='button';next.className='primary';form.querySelector('.render-actions').prepend(next);
  next.onclick=()=>changeTab(state.project?'plan':'idea');
  const emptyState=document.createElement('section');emptyState.className='panel';emptyState.id='empty-workspace';emptyState.innerHTML=("<h2>"+(globalThis.studioEnglish?"Start with your project":"Начнём с вашего проекта")+"</h2><p>"+(globalThis.studioEnglish?"Choose an action and describe the video you want.":"Выберите действие и опишите, какое видео хотите получить.")+"</p><button type=\"button\" class=\"primary\">"+(globalThis.studioEnglish?"Create project":"Создать проект")+"</button>");document.querySelector('.workspace-heading').after(emptyState);emptyState.querySelector('button').onclick=()=>{changeTab('idea');$('idea').focus();};
  const startTasks=document.createElement('section');startTasks.id='start-tasks';startTasks.innerHTML=("<h3>"+(globalThis.studioEnglish?"What would you like to do?":"Что хотите сделать?")+"</h3><div class=\"media-modes\"></div>");$('idea-form').before(startTasks);
  for(const [mode,title] of [['standard',(globalThis.studioEnglish?"Video from a description":"Видео по описанию")],['references',(globalThis.studioEnglish?"From photo, video or audio":"По фото, видео или звуку")],['keyframes',(globalThis.studioEnglish?"First / last frame":"Видео по двум картинкам")],['intro',(globalThis.studioEnglish?"Add beginning to video":"Добавить начало к видео")],['outro',(globalThis.studioEnglish?"Add ending to video":"Добавить конец к видео")]]){
    const b=document.createElement('button');b.type='button';b.textContent=title;b.dataset.startMode=mode;b.onclick=()=>{if(state.busy)return;state.newProjectMode=mode;globalThis.studioUX.update();};startTasks.querySelector('div').append(b);
  }
  const modeGrid=startTasks.querySelector('div');for(const [title,modes] of [[(globalThis.studioEnglish?"Create new video":"Создать новое видео"),['standard','references','keyframes']],[(globalThis.studioEnglish?"Extend an existing video":"Дополнить готовое видео"),['intro','outro']]]){const group=document.createElement('div');group.className='start-mode-group';const caption=document.createElement('p');caption.textContent=title;group.append(caption);for(const mode of modes)group.append(modeGrid.querySelector(`[data-start-mode="${mode}"]`));modeGrid.append(group);}
  $('idea-reference-file').closest('.reference-controls').hidden=true; // The shared reference panel is moved into the active workspace.
  const loading=document.createElement('p');loading.id='composite-loading';loading.className='muted';$('composite-summary').after(loading);
  const sourceExplanation=document.createElement('details');sourceExplanation.innerHTML=("<summary>"+(globalThis.studioEnglish?"How the source appears in the result":"Как исходник войдёт в результат")+"</summary>");$('source_video-help').before(sourceExplanation);sourceExplanation.append($('source_video-help'));
  const reload=document.createElement('button');reload.id='composite-reload';reload.type='button';reload.textContent=(globalThis.studioEnglish?"Load video again":"Загрузить видео снова");reload.hidden=true;reload.onclick=()=>{$('video').load();};loading.after(reload);
  reload.title=(globalThis.studioEnglish?"Reload the video in the player":"Повторить загрузку видео в плеере");
  const search=document.createElement('input');search.id='project-search';search.type='search';search.placeholder=(globalThis.studioEnglish?"Find project":"Найти проект");search.setAttribute('aria-label',(globalThis.studioEnglish?"Search projects":"Поиск проектов"));$('projects').before(search);
  const examples=document.createElement('details');examples.id='test-projects';examples.innerHTML=("<summary>"+(globalThis.studioEnglish?"Test examples":"Тестовые примеры")+"</summary><nav aria-label=\""+(globalThis.studioEnglish?"Test projects":"Тестовые проекты")+"\"></nav>");$('projects').after(examples);
  const filterProjects=()=>{const query=search.value.trim().toLocaleLowerCase('ru');const fresh=new Set([...$('projects').querySelectorAll('.project-row')].map(r=>r.dataset.projectId));for(const row of examples.querySelectorAll('.project-row'))if(fresh.has(row.dataset.projectId)||!state.projects.some(p=>p.id===row.dataset.projectId))row.remove();for(const row of document.querySelectorAll('.project-row')){const target=row.dataset.test==='true'?examples.querySelector('nav'):$('projects');if(row.parentElement!==target)target.append(row);row.hidden=!!query&&!row.textContent.toLocaleLowerCase('ru').includes(query);}examples.hidden=!examples.querySelector('.project-row');examples.querySelector('summary').textContent=(globalThis.studioEnglish?"Test examples · ":"Тестовые примеры · ")+examples.querySelectorAll('.project-row').length;if(query)examples.open=true;};
  search.oninput=filterProjects;
  const status=document.createElement('p');status.id='viewed-take-status';status.setAttribute('role','status');document.querySelector('.viewer').before(status);
  const dock=document.createElement('div');dock.id='scene-action-dock';dock.innerHTML='<span></span><button type="button" id="scene-primary-action" class="primary"></button>';document.body.append(dock);
  const scenePreview=document.createElement('button');scenePreview.id='scene-preview';scenePreview.type='button';scenePreview.textContent=globalThis.studioEnglish?'Generate preview':'Сгенерировать превью';scenePreview.onclick=()=>mutation(()=>renderScene({preview:true}));const sceneActionPair=document.createElement('div');sceneActionPair.className='scene-generation-actions';$('scene-primary-action').before(sceneActionPair);sceneActionPair.append($('scene-primary-action'),scenePreview);
  const ideaPreview=document.createElement('button');ideaPreview.id='idea-preview';ideaPreview.type='submit';ideaPreview.textContent=globalThis.studioEnglish?'Generate preview':'Сгенерировать превью';$('idea-form').querySelector('[type=submit]').after(ideaPreview);
  const rerenderActions=document.createElement('div');rerenderActions.className='row';rerenderActions.setAttribute('aria-label',(globalThis.studioEnglish?"Retry with current prompt":"Повторить с текущим промптом"));rerenderActions.append($('retry-scene'));dock.append(rerenderActions);
  let dockTarget=null,dockView=null;$('scene-primary-action').onclick=()=>{if($('scene-primary-action').disabled)return;if(dockView){state.take=dockView;renderTakes();controls();window.studioReview?.render();$('video').scrollIntoView({block:'center'});return;}if(dockTarget&&!dockTarget.disabled&&(dockTarget===$('render-scene')||!dockTarget.hidden))dockTarget.click();};
  const history=document.createElement('details');history.id='take-history';history.innerHTML=("<summary>"+(globalThis.studioEnglish?"All takes":"Все дубли")+"</summary>");const historyPanel=document.querySelector('.takes-panel');historyPanel.before(history);history.append(historyPanel);
  const filmOptions=document.createElement('section');filmOptions.id='film-other-version';$('film-panel').append(filmOptions);
  const exportOptions=document.querySelector('.export-options');if(exportOptions)filmOptions.append(exportOptions);filmOptions.append(exportActions);
  $('ready-film').after(checkBoundary);
  let filmOptionsKey='';
  const ideaSubmit=$('idea-form').querySelector('[type=submit]');ideaSubmit.textContent=(globalThis.studioEnglish?"Create script from idea →":"Создать сценарий по идее →");
  for(const ratio of ['3:4','4:3','2:3','3:2']){if(!Array.from($('aspect').options).some(o=>o.value===ratio)){const o=document.createElement('option');o.value=ratio;o.textContent=ratio;$('aspect').append(o);}}
  for(const o of $('aspect').options){o.value=o.value;o.textContent=({'16:9':(globalThis.studioEnglish?"Landscape · 16:9":"Горизонтальное · 16:9"),'9:16':(globalThis.studioEnglish?"Portrait · 9:16":"Вертикальное · 9:16"),'1:1':(globalThis.studioEnglish?"Square · 1:1":"Квадратное · 1:1"),'3:4':(globalThis.studioEnglish?"Photo · 3:4":"Фото · 3:4"),'4:3':(globalThis.studioEnglish?"Photo · 4:3":"Фото · 4:3")})[o.value]||o.textContent;}
  $('approve-plan').textContent=(globalThis.studioEnglish?"Create video":"Создать видео");
  const scale=document.createElement('p');scale.id='idea-scale';$('idea-form').querySelector('.form-footer').before(scale);
  const updateScale=()=>{const count=!state.project&&state.newProjectMode&&!['standard','references'].includes(state.newProjectMode)?1:Number($('scene-number').value),seconds=Number($('duration').value);scale.textContent=`${(globalThis.studioEnglish?"Plan: approximately ":"План: около ")}${count*seconds}${(globalThis.studioEnglish?" seconds, scenes: ":" секунд, сцен: ")}${count}${(globalThis.studioEnglish?". Videos are created one at a time after your confirmation.":". Видео создаются по одному, после вашего подтверждения.")}`;};$('idea-form').addEventListener('input',updateScale);
  const cinemaNote=document.createElement('button');cinemaNote.type='button';cinemaNote.className='quiet';cinemaNote.textContent=(globalThis.studioEnglish?"Record feedback":"Записать замечание");document.querySelector('.viewer-top').append(cinemaNote);
  cinemaNote.title=(globalThis.studioEnglish?"Stop playback and record feedback at the current time":"Остановить просмотр и записать замечание с текущим временем");
  const correctionHome=document.createComment('correction home');correction.before(correctionHome);
  cinemaNote.onclick=()=>{$('video').pause();if(cinema.open)cinema.append(correction);stamp.click();correction.scrollIntoView({block:'nearest'});};
  cinema.addEventListener('close',()=>correctionHome.after(correction));
  globalThis.studioUX={update:()=>{
    const s=sceneObject(),p=state.project,t=s?.takes?.find(t=>t.id===state.take),dirty=!!draft('scene');
    const ready=!!s&&s.prompt_state==='ready'&&!!s.prompt?.trim();
    $('continuity').disabled=state.busy||!s;
    if(['intro','outro'].includes(mediaMode()))$('context-frames').disabled=state.busy||!s;
    startTasks.hidden=!!p;startTasks.querySelectorAll('button').forEach(b=>b.disabled=state.busy||!state.online);
    const setupMode=state.newProjectMode||'standard';startTasks.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.startMode===setupMode)));
    const singleSetup=!p&&!['standard','references'].includes(setupMode);$('scene-number').closest('label').hidden=singleSetup;
    ideaSubmit.textContent=!p?(singleSetup?(globalThis.studioEnglish?"Create project and add files →":"Создать проект и добавить файлы →"):(globalThis.studioEnglish?"Create script from idea →":"Создать сценарий по идее →")):(globalThis.studioEnglish?"Create script from idea →":"Создать сценарий по идее →");
    // The idea layout owns one stable host. Polling must not detach focused file inputs.
    const mediaParent=state.tab==='idea'?($('idea-media-options')||(p?$('idea-panel'):form)):form;
    if(mediaPanel.parentElement!==mediaParent){if(mediaParent===$('idea-panel'))mediaParent.insertBefore(mediaPanel,$('idea-form'));else if(mediaParent===form)form.prepend(mediaPanel);else mediaParent.append(mediaPanel);}
    const refParent=state.tab==='idea'?($('idea-panel')||form):form;
    if(referenceControls.parentElement!==refParent){if(refParent===$('idea-panel'))refParent.insertBefore(referenceControls,$('idea-form'));else form.prepend(referenceControls);}
    if(enableReferences.parentElement!==refParent||enableReferences.nextElementSibling!==referenceControls)referenceControls.before(enableReferences);
    const durationLabel=$('duration').closest('label');if(durationLabel.firstChild.nodeType===3)durationLabel.firstChild.textContent=['intro','outro'].includes(p?mediaMode():setupMode)?(globalThis.studioEnglish?"New part length, seconds":"Длина новой части, секунд"):(globalThis.studioEnglish?"Seconds per scene":"Секунд на сцену");
    if($('notice').dataset.project&&$('notice').dataset.project!==(state.selected||'new'))$('notice').hidden=true;
    next.hidden=!!p?.plan?.trim();next.textContent=p?(globalThis.studioEnglish?"Go to script":"Перейти к сценарию"):(globalThis.studioEnglish?"Start with an idea":"Начать с идеи");next.disabled=state.busy;
    $('prepare-prompt').hidden=!p?.plan?.trim(); $('prepare-prompt').textContent=ready?(globalThis.studioEnglish?"Update video description":"Обновить описание видео"):(globalThis.studioEnglish?"Prepare scene":"Подготовить сцену");
    const prepareParent=advanced;if($('prepare-prompt').parentElement!==prepareParent)prepareParent.append($('prepare-prompt'));
    $('render-scene').hidden=true;
    $('save-scene').hidden=true;
    $('accept-only').hidden=!t||t.status!=='completed'||s.accepted_take_id===t.id;
    $('accept-take').hidden=!t||t.status!=='completed';
    $('cinema-toggle').hidden=!t||t.status!=='completed';
    correction.hidden=!t||t.status!=='completed';stamp.disabled=state.busy;
    rewriteButton.textContent=hasActiveJob()&&p?.jobs?.some(j=>j.kind==='rewrite'&&activeStatuses.includes(j.status))?(globalThis.studioEnglish?"Writer is editing the prompt…":"Сценарист правит промпт…"):(globalThis.studioEnglish?"Only correct prompt":"Только исправить промпт");
    const different=!!t?.prompt&&ready&&s.prompt.trim()!==t.prompt.trim();
    const matching=s?.takes?.find(v=>v.status==='completed'&&v.prompt?.trim()===s.prompt?.trim());
    rewriteHint.textContent=different?(globalThis.studioEnglish?"The description differs from the displayed video. A new take is created separately; this version is preserved.":"Описание отличается от показанного видео. Новый дубль создаётся отдельно; этот вариант сохранён."):(globalThis.studioEnglish?"The writer receives your feedback, the selected take description and the whole script. It does not watch the video itself.":"Сценарист получает ваше замечание, описание выбранного дубля и весь сценарий. Само видео он не просматривает.");
    const singleFilm=isSingleTakeFilm(p,t);
    status.hidden=!t;status.textContent=t?(singleFilm?`${(globalThis.studioEnglish?"Finished film · version ":"Готовый фильм · версия ")}${s.takes.indexOf(t)+1}.`:`${(globalThis.studioEnglish?"Watching take ":"Смотрите дубль ")}${s.takes.indexOf(t)+1}${s.accepted_take_id===t.id?(globalThis.studioEnglish?" · included in film":" · входит в фильм"):(globalThis.studioEnglish?" · not selected for film":" · не выбран для фильма")}.`)+(different?(globalThis.studioEnglish?" The description changed; this video remains unchanged.":" Описание изменено — это видео осталось прежним."):''):'';
    if(!hasActiveJob()&&p)$('project-status').textContent=projectStatus(p);
    $('render-scene').textContent=different?(globalThis.studioEnglish?"Create a new corrected take":"Создать новый дубль с исправлением"):(globalThis.studioEnglish?"Create video":"Создать видео");
    const feedbackChanged=feedbackPending();
    const chooseTake=!!t&&t.status==='completed'&&s.accepted_take_id!==t.id&&!t.stale&&!singleFilm;
    dock.hidden=state.tab!=='scenes'||!p;dockView=!feedbackChanged&&!dirty&&different&&matching?matching.id:null;dockTarget=!p?.plan?.trim()?next:feedbackChanged?$('rewrite-render'):dirty?$('render-scene'):chooseTake?$('accept-only'):$('render-scene');
    $('scene-primary-action').title=dockView?(globalThis.studioEnglish?"View a take with the current prompt":"Посмотреть дубль с текущим промптом"):dockTarget.title||(globalThis.studioEnglish?"Go to project script":"Перейти к сценарию проекта");
    $('scene-primary-action').textContent=dockView?`${(globalThis.studioEnglish?"View take ":"Посмотреть дубль ")}${s.takes.indexOf(matching)+1}`:dockTarget.textContent;$('scene-primary-action').disabled=dockView?state.busy:dockTarget.disabled;
    dock.querySelector(':scope>span').textContent=hasActiveJob()?(globalThis.studioEnglish?"Job in progress":"Задание выполняется"):different?(matching?`${(globalThis.studioEnglish?"The new description corresponds to take ":"Новому описанию соответствует дубль ")}${s.takes.indexOf(matching)+1}${(globalThis.studioEnglish?". You are watching another take.":". Сейчас смотрите другой.")}`:(globalThis.studioEnglish?"The previous video is displayed. The new one still needs to be created.":"Показано прежнее видео. Новое ещё нужно создать.")):`${(globalThis.studioEnglish?"Scene ":"Сцена ")}${state.scene+1}${(globalThis.studioEnglish?" · only one take will be created":" · создаётся только один дубль")}`;
    if(dockTarget===$('accept-only')&&!dockView)dock.querySelector(':scope>span').textContent=(globalThis.studioEnglish?"Select the displayed video for the film. No new generation starts.":"Выберите показанное видео для фильма. Новая генерация не запускается.");
    const paused=s&&window.studioPausedPreview?.(p.id,s.index);
    if(paused)dock.querySelector(':scope>span').textContent=window.studioPausedPreviewLabel(paused);
    dock.classList.toggle('scene-preview-paused',!!paused);
    if(t?.status==='completed'&&!different)$('render-scene').textContent=(globalThis.studioEnglish?"Create another take":"Создать ещё один дубль");
    $('accept-take').classList.toggle('primary',!different);$('accept-take').title=different?(globalThis.studioEnglish?"The displayed previous video will be included in the film, not the new description":"В фильм войдёт показанное прежнее видео, не новое описание"):'';
    history.querySelector('summary').textContent=`${(globalThis.studioEnglish?"All takes · ":"Все дубли · ")}${s?.takes?.length||0}${t?(globalThis.studioEnglish?" · viewing ":" · смотрю ")+(s.takes.indexOf(t)+1):''}`;
    cinemaNote.hidden=!t||t.status!=='completed';cinemaNote.disabled=state.busy;
    filterProjects();updateScale();
    document.body.style.setProperty('--dock-left',sidebar.getBoundingClientRect().width+'px');
    $('save-plan').hidden=!draft('plan');
    $('approve-plan').hidden=!p?.plan?.trim();
    rewriteButton.hidden=!$('continuity').value.trim();

    emptyState.hidden=!!p||state.tab==='idea';if(!p&&state.tab!=='idea'){for(const id of ['scene-panel','plan-panel','film-panel','plan-review'])$(id).hidden=true;}
    if(s&&p?.plan_approved&&!hasActiveJob()&&!dirty&&ready)$('scene-action-hint').textContent=(globalThis.studioEnglish?"The description is ready. The main action is above the player; additional options are in settings.":"Описание готово. Основное действие находится над плеером; дополнительные варианты — в блоке параметров.");
    if(s&&p?.plan_approved&&!hasActiveJob()&&!dirty&&!s.prompt?.trim())$('scene-action-hint').textContent=(globalThis.studioEnglish?"Click Prepare scene: the writer will create the generation description.":"Нажмите «Подготовить сцену»: сценарист составит описание для генерации.");
  }};
  globalThis.studioUX.update();
})();

'use strict';
// Shared by the browser and CPU tests. The film lane always describes accepted takes.
((root)=>{
  const accepted=scene=>scene?.takes?.find(t=>t.id===scene.accepted_take_id&&t.status==='completed'&&!t.stale)||null;
  const reviewTake=(scene,selected)=>{
    const ready=t=>t?.status==='completed'&&!t.stale;
    return scene?.takes?.find(t=>t.id===selected&&ready(t))||accepted(scene)||[...(scene?.takes||[])].reverse().find(ready)||null;
  };
  function duration(take){const c=take?.composite;if(c&&Number(c.fps)>0){const seconds=(Number(c.source_frames)+Number(c.generated_frames))/Number(c.fps);if(Number.isFinite(seconds)&&seconds>0)return seconds;}const n=Number(take?.config?.render_spec?.timing?.requested_seconds??take?.metadata?.duration);return Number.isFinite(n)&&n>0?n:0;}
  function layout(scenes){let cursor=0;return (scenes||[]).map(scene=>{const take=accepted(scene),seconds=duration(take),start=cursor;cursor+=seconds;return {scene,take,start,end:cursor,duration:seconds};});}
  function atTime(parts,time){return parts.find(p=>p.duration>0&&time>=p.start&&time<p.end)||[...parts].reverse().find(p=>p.duration>0)||null;}
  const chain=project=>JSON.stringify([project?.id,(project?.scenes||[]).map(s=>[s.id,s.accepted_take_id,s.takes?.find(t=>t.id===s.accepted_take_id)?.stale])]);
  const clock=n=>{const ticks=Math.round(Math.max(0,Number.isFinite(Number(n))?Number(n):0)*100);return `${String(Math.floor(ticks/6000)).padStart(2,'0')}:${((ticks%6000)/100).toFixed(2).padStart(5,'0')}`;};
  const model={accepted,reviewTake,duration,layout,atTime,chain,clock};root.StudioTimeline=model;
  if(typeof module!=='undefined')module.exports=model;
})(globalThis);

'use strict';
(() => {
  const model=StudioTimeline;
  const viewer=document.querySelector('.viewer'), viewColumn=document.querySelector('.view-column'), reviewBar=document.querySelector('.review-bar');
  const director=document.querySelector('.director');
  const settings=document.createElement('section');settings.className='scene-settings';
  settings.innerHTML=("<h2 class=\"scene-settings-summary\">"+(globalThis.studioEnglish?"Scene description and materials":"Описание и материалы сцены")+"</h2>");
  director.before(settings);settings.append(director);
  const dock=$('scene-action-dock');reviewBar.after(dock);
  dock.append($('accept-take'));
  const strip=document.createElement('section');strip.id='film-workspace-strip';
  strip.innerHTML=("<div class=\"film-strip-heading\"><h2>"+(globalThis.studioEnglish?"Film contents":"Состав фильма")+"</h2><small>"+(globalThis.studioEnglish?"Only selected takes appear on the timeline":"В полосе — только выбранные дубли")+"</small></div><div class=\"film-transport\"><button type=\"button\" id=\"film-play-toggle\">"+(globalThis.studioEnglish?"Play":"Воспроизвести")+"</button><output id=\"film-clock\">00:00.00</output><button type=\"button\" id=\"film-frame-back\" aria-label=\""+(globalThis.studioEnglish?"Previous frame":"Предыдущий кадр")+"\">"+(globalThis.studioEnglish?"− frame":"− кадр")+"</button><button type=\"button\" id=\"film-frame-next\" aria-label=\""+(globalThis.studioEnglish?"Next frame":"Следующий кадр")+"\">"+(globalThis.studioEnglish?"+ frame":"+ кадр")+"</button></div><input id=\"film-position\" type=\"range\" min=\"0\" max=\"1\" step=\"0.0416666667\" value=\"0\" aria-label=\""+(globalThis.studioEnglish?"Playback position in seconds":"Позиция воспроизведения в секундах")+"\"><nav id=\"film-lane\" aria-label=\""+(globalThis.studioEnglish?"Selected film scenes":"Выбранные сцены фильма")+"\"></nav><div id=\"film-boundaries\" aria-label=\""+(globalThis.studioEnglish?"Film transitions":"Переходы фильма")+"\"></div><div class=\"film-strip-footer\"><span id=\"film-lane-hint\"></span><button type=\"button\" id=\"film-edit-scene\">"+(globalThis.studioEnglish?"Open scene editor":"Открыть редактор сцены")+"</button></div>");
  dock.after(strip);
  $('film-play-toggle').title=(globalThis.studioEnglish?"Start or stop playback":"Запустить или остановить просмотр");$('film-frame-back').title=(globalThis.studioEnglish?"Go to previous frame":"Перейти на предыдущий кадр");$('film-frame-next').title=(globalThis.studioEnglish?"Go to next frame":"Перейти на следующий кадр");$('film-edit-scene').title=(globalThis.studioEnglish?"Open scene for editing":"Открыть сцену для редактирования");
  $('film-other-version').before($('ready-film'));
  checkBoundary.id='legacy-boundary-button';
  const previewStatus=document.createElement('p');previewStatus.id='film-preview-status';previewStatus.setAttribute('role','status');previewStatus.hidden=true;$('film-video').before(previewStatus);
  const returnFilm=document.createElement('button');returnFilm.id='film-preview-return';returnFilm.type='button';returnFilm.textContent=(globalThis.studioEnglish?"Return to film":"Вернуться к фильму");returnFilm.hidden=true;previewStatus.after(returnFilm);
  returnFilm.title=(globalThis.studioEnglish?"Close the separate preview and return to the film":"Закрыть отдельный просмотр и вернуться к фильму");
  let preview=null,playToken=0,stopAt=null,stripSignature='';
  let editingScene=0;
  const playable=t=>t?.status==='completed'&&!t.stale&&safeMedia(t.video_url);
  const currentTake=()=>sceneObject()?.takes?.find(t=>t.id===state.take);
  const filmSource=()=>{
    if(preview&&(preview.project!==state.selected||preview.chain!==model.chain(state.project))){preview=null;playToken++;stopAt=null;}
    return preview?.url||null;
  };
  function currentExport(){const p=state.project,raw=state.exportViewProject===state.selected&&state.exportView||p?.export_url;return p?.exports?.find(e=>e.url===raw&&!e.stale&&e.take_ids?.length===p.scenes.length&&e.take_ids.every((id,i)=>id===p.scenes[i].accepted_take_id))||null;}
  const activePlayer=()=>state.tab==='film'?$('film-video'):$('video');
  function stop(){playToken++;stopAt=null;for(const id of ['video','film-video'])$(id).pause();window.studioReview?.stop();}
  async function loaded(video){if(video.readyState>=1)return;await new Promise((resolve,reject)=>{const timer=setTimeout(()=>done(new Error((globalThis.studioEnglish?"The video has not loaded yet. Try playback again.":"Видео ещё не загрузилось. Повторите просмотр."))),8000);function done(error){clearTimeout(timer);video.removeEventListener('loadedmetadata',ok);video.removeEventListener('error',bad);error?reject(error):resolve();}const ok=()=>done(),bad=()=>done(new Error((globalThis.studioEnglish?"Could not open video.":"Не удалось открыть видео.")));video.addEventListener('loadedmetadata',ok,{once:true});video.addEventListener('error',bad,{once:true});});}
  async function showPreview(url,title,options={}){
    stop();const token=playToken;
    preview={project:state.selected,chain:model.chain(state.project),url:safeMedia(url),title,index:options.index??state.scene,boundary:options.boundary};
    if(!preview.url){preview=null;notify((globalThis.studioEnglish?"No video is available to watch yet.":"Видео для просмотра ещё нет."));return;}
    editingScene=preview.index;changeTab('film');previewStatus.scrollIntoView({block:'start',behavior:'smooth'});
    const video=$('film-video');
    try{await loaded(video);if(token!==playToken||filmSource()!==safeMedia(url))return;video.currentTime=Math.max(0,Math.min(video.duration,options.start||0));stopAt=options.boundary==null?null:Math.min(video.duration,options.boundary+2);if(options.play)await video.play();updateTransport();}
    catch(error){if(token===playToken)notify(error.message);}
  }
  async function showBoundary(index,chosen){
    const scenes=state.project?.scenes||[],s=scenes.find(s=>s.index===index),t=chosen||model.reviewTake(s,index===state.scene?state.take:null);
    if(!playable(t)){state.scene=index;state.take=null;changeTab('scenes');notify(`${(globalThis.studioEnglish?"Scene ":"У сцены ")}${index+1}${(globalThis.studioEnglish?" has no current completed take. Create a continuation from the selected previous scene.":" пока нет актуального готового дубля. Создайте продолжение от выбранной предыдущей сцены.")}`);return;}
    const composite=compositeInfo(t);
    if(composite){await showPreview(t.video_url,`${(globalThis.studioEnglish?"Transition: ":"Переход: ")}${t.config?.generation_mode==='intro'?(globalThis.studioEnglish?"new beginning → your video":"новое начало → ваше видео"):(globalThis.studioEnglish?"your video → continuation":"ваше видео → продолжение")}`,{index,boundary:composite.seam,start:Math.max(0,composite.seam-2),play:true});return;}
    const prev=model.accepted(scenes.find(s=>s.index===index-1));
    if(!prev){notify((globalThis.studioEnglish?"First select a take of the previous scene.":"Сначала выберите дубль предыдущей сцены."));return;}
    const review=t.review;
    if(safeMedia(t.review_url)&&review?.status==='ready'&&review.parent_take_id===prev.id&&review.take_id===t.id){const boundary=Number(review.boundary_frame)/24;await showPreview(t.review_url,`${(globalThis.studioEnglish?"Transition ":"Переход ")}${index} → ${index+1} · ${t.id===s.accepted_take_id?(globalThis.studioEnglish?"takes from the film":"дубли из фильма"):(globalThis.studioEnglish?"viewing new take":"просмотр нового дубля")}`,{index,boundary,start:Math.max(0,boundary-2),play:true});return;}
    const entry=currentExport(),parts=model.layout(scenes);
    if(entry&&t.id===s.accepted_take_id&&parts.slice(0,index).every(p=>p.duration>0)){const boundary=parts[index].start;await showPreview(entry.url,`${(globalThis.studioEnglish?"Transition ":"Переход ")}${index} → ${index+1}${(globalThis.studioEnglish?" · finished film":" · готовый фильм")}`,{index,boundary,start:Math.max(0,boundary-2),play:true});return;}
    notify((globalThis.studioEnglish?"No single transition video exists yet. Open the scene and prepare a preview; no new generation is needed.":"Единого видео перехода пока нет. Откройте сцену и подготовьте просмотр; новая генерация для сборки просмотра не нужна."));
    state.scene=index;state.take=t.id;changeTab('scenes');$('prepare-boundary').hidden=t.config?.continuity!=='extender';
  }
  const prepareBoundary=document.createElement('button');prepareBoundary.type='button';prepareBoundary.id='prepare-boundary';prepareBoundary.textContent=(globalThis.studioEnglish?"Prepare transition preview":"Подготовить просмотр перехода");prepareBoundary.hidden=true;reviewBar.after(prepareBoundary);
  prepareBoundary.title=(globalThis.studioEnglish?"Create a single transition preview without a new generation":"Создать единое видео перехода без новой генерации");
  prepareBoundary.onclick=()=>mutation(async()=>{await projectPost(`/scenes/${state.scene}/review`,{take_id:state.take});});
  returnFilm.onclick=()=>{stop();preview=null;render();};
  const selectExport=$('export-version').onchange;
  $('export-version').onchange=()=>{stop();preview=null;selectExport();update();};
  $('film-play-toggle').onclick=async()=>{const v=activePlayer();if(!v.paused){v.pause();return;}try{if(v.ended)v.currentTime=0;await v.play();}catch{notify((globalThis.studioEnglish?"Video is not ready to play yet.":"Видео ещё не готово к воспроизведению."));}};
  $('film-position').oninput=()=>{const v=activePlayer();stopAt=null;if(v.readyState>=1&&Number.isFinite(v.duration)){v.pause();v.currentTime=Math.min(v.duration,Number($('film-position').value));updateTransport();}};
  function frame(delta){const v=activePlayer();if(v.readyState<1)return;v.pause();stopAt=null;const fps=state.tab==='film'&&!preview?(currentExport()?.fps||24):24;v.currentTime=Math.max(0,Math.min(v.duration,v.currentTime+delta/fps));updateTransport();}
  $('film-frame-back').onclick=()=>frame(-1);$('film-frame-next').onclick=()=>frame(1);
  $('film-edit-scene').onclick=()=>{stop();state.scene=editingScene;state.take=model.accepted(state.project?.scenes.find(s=>s.index===editingScene))?.id||null;changeTab('scenes');};
  function updateTransport(){
    if(!['scenes','film'].includes(state.tab))return;const v=activePlayer(),ready=!!v.dataset.source&&!v.error&&v.readyState>=1&&Number.isFinite(v.duration);
    $('film-position').disabled=!ready;$('film-play-toggle').disabled=!ready;$('film-frame-back').disabled=!ready;$('film-frame-next').disabled=!ready;
    if(ready){$('film-position').max=v.duration;$('film-position').value=v.currentTime;$('film-position').setAttribute('aria-valuetext',`${model.clock(v.currentTime)}${(globalThis.studioEnglish?" of ":" из ")}${model.clock(v.duration)}`);$('film-clock').textContent=`${model.clock(v.currentTime)} / ${model.clock(v.duration)}`;}else $('film-clock').textContent=(globalThis.studioEnglish?"Video has not been created yet":"Видео ещё не создано");
    $('film-play-toggle').textContent=v.paused?(globalThis.studioEnglish?"Play":"Воспроизвести"):(globalThis.studioEnglish?"Pause":"Пауза");
    const parts=model.layout(state.project?.scenes),p=state.tab==='film'&&!preview?model.atTime(parts,v.currentTime):null;
    if(p)editingScene=p.scene.index;
    $('film-lane').querySelectorAll('button').forEach(b=>b.setAttribute('aria-current',String(Number(b.dataset.index)===(state.tab==='scenes'?state.scene:editingScene))));
  }
  for(const id of ['video','film-video']){const v=$(id);for(const e of ['timeupdate','loadedmetadata','play','pause','error'])v.addEventListener(e,()=>{if(id==='film-video'&&stopAt!==null&&v.currentTime>=stopAt){v.pause();stopAt=null;previewStatus.textContent=(preview?.title||(globalThis.studioEnglish?"Transition":"Переход"))+(globalThis.studioEnglish?" · playback finished":" · просмотр завершён");}updateTransport();});}
  document.addEventListener('keydown',e=>{if(e.target.closest('input,textarea,select,button,summary,dialog,[contenteditable=true]')||!['scenes','film'].includes(state.tab))return;if(e.code==='Space'){e.preventDefault();$('film-play-toggle').click();}else if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();frame(e.key==='ArrowLeft'?-1:1);}});

  const switcher=document.createElement('div');switcher.id='take-switcher';switcher.innerHTML=("<span id=\"take-switch-label\"></span><button type=\"button\" id=\"take-previous\">"+(globalThis.studioEnglish?"← Take":"← Дубль")+"</button><button type=\"button\" id=\"take-next\">"+(globalThis.studioEnglish?"Take →":"Дубль →")+"</button><button type=\"button\" id=\"compare-accepted\">"+(globalThis.studioEnglish?"Compare with selected":"Сравнить с выбранным")+"</button>");viewer.after(switcher);
  $('take-previous').title=(globalThis.studioEnglish?"View previous completed take":"Посмотреть предыдущий готовый дубль");$('take-next').title=(globalThis.studioEnglish?"View next completed take":"Посмотреть следующий готовый дубль");$('compare-accepted').title=(globalThis.studioEnglish?"Switch between the displayed take and the one selected for the film":"Переключиться между показанным и выбранным для фильма дублем");
  let comparison=null;
  function viewTake(t){if(!t)return;const time=$('video').currentTime;state.take=t.id;renderTakes();controls();const v=$('video');loaded(v).then(()=>{if(state.take===t.id)v.currentTime=Math.min(time,v.duration||0);}).catch(()=>{});}
  const adjacent=delta=>{const list=sceneObject()?.takes?.filter(t=>playable(t))||[],at=list.findIndex(t=>t.id===state.take);viewTake(list[at+delta]);};
  $('take-previous').onclick=()=>adjacent(-1);$('take-next').onclick=()=>adjacent(1);
  $('compare-accepted').onclick=()=>{const s=sceneObject(),a=model.accepted(s);if(state.take!==a?.id){comparison={project:state.selected,scene:state.scene,take:state.take};viewTake(a);}else if(comparison?.project===state.selected&&comparison.scene===state.scene){viewTake(s.takes.find(t=>t.id===comparison.take));comparison=null;}};
  const impact=document.createElement('p');impact.id='accept-impact';impact.hidden=true;reviewBar.before(impact);
  const correctionToggle=document.createElement('button');correctionToggle.type='button';correctionToggle.className='correction-toggle';correctionToggle.textContent=(globalThis.studioEnglish?"What should be corrected in this take?":"Что исправить в этом дубле?");$('video-correction').before(correctionToggle);
  let correctionKey='',correctionOpen=false;
  correctionToggle.onclick=()=>{correctionOpen=!correctionOpen;update();if(correctionOpen)$('continuity').focus();};
  const originalNote=document.querySelector('.viewer-top .quiet').onclick;
  document.querySelector('.viewer-top .quiet').onclick=()=>{correctionOpen=true;originalNote();};
  // Keep the identity status in a stable position when cinema reparents the viewer.
  cinema.addEventListener('close',()=>{viewer.before($('viewed-take-status'));});
  const projectMenu=document.createElement('button');projectMenu.type='button';projectMenu.id='project-menu-toggle';projectMenu.textContent=(globalThis.studioEnglish?"Projects":"Проекты");projectMenu.style.display='none';document.querySelector('.studio-page-actions').prepend(projectMenu);projectMenu.onclick=()=>{const open=document.querySelector('.sidebar').classList.toggle('mobile-open');projectMenu.setAttribute('aria-expanded',String(open));};

  const planCards=document.createElement('div');planCards.id='plan-cards';$('plan-text').closest('label').before(planCards);
  const planText=document.createElement('details');planText.id='plan-full-text';planText.innerHTML=("<summary>"+(globalThis.studioEnglish?"Edit full script text":"Редактировать полный текст сценария")+"</summary>");$('plan-text').closest('label').before(planText);planText.append($('plan-text').closest('label'));
  const goScenes=document.createElement('button');goScenes.type='button';goScenes.textContent=(globalThis.studioEnglish?"Open scenes":"Открыть сцены");goScenes.className='primary';$('generate-plan').after(goScenes);goScenes.onclick=()=>changeTab('scenes');
  let planSignature='',planProject=null;

  // Reference roles travel through the existing notes field consumed by both writer stages.
  // Keep unrelated notes byte-for-byte outside this dedicated, human-readable block.
  const roleStart='\n[Роли файлов Studio]\n',roleEnd='\n[/Роли файлов Studio]';
  function readRoles(notes){const start=(notes||'').indexOf(roleStart),end=(notes||'').indexOf(roleEnd,start);if(start<0||end<0)return{};try{const value=JSON.parse(notes.slice(start+roleStart.length,end));return value&&typeof value==='object'&&!Array.isArray(value)?value:{};}catch{return{};}}
  function roleNotes(notes,roles){const start=notes.indexOf(roleStart),end=notes.indexOf(roleEnd,start);const block=Object.keys(roles).length?roleStart+JSON.stringify(roles,null,2)+roleEnd:'';return start>=0&&end>=0?notes.slice(0,start)+block+notes.slice(end+roleEnd.length):notes+block;}
  function decorateReferences(){
    const roles=readRoles(state.drafts.get((state.selected||'new')+':roles:')?.values.notes??state.project?.notes??'');
    for(const listId of ['reference-list','idea-reference-list']){
      const assets=visibleReferences(state.project,listId==='reference-list'?sceneObject():null);
      $(listId).querySelectorAll('.media-asset').forEach((card,i)=>{const asset=assets[i];if(!asset)return;const existing=card.querySelector('.reference-role'),value=roles[asset.id]?.description??asset.description??'';if(existing){if(document.activeElement!==existing&&existing.value!==value)existing.value=value;return;}
      const number=assets.slice(0,i+1).filter(a=>a.kind===asset.kind).length,heading=document.createElement('strong');heading.className='reference-label';heading.textContent=asset.kind==='image'?`${(globalThis.studioEnglish?"Image ":"Картинка ")}${number} · Picture ${number}`:asset.kind==='video'?`${(globalThis.studioEnglish?"Video ":"Видео ")}${number}`:`${(globalThis.studioEnglish?"Audio ":"Аудио ")}${number}`;card.prepend(heading);
      const label=document.createElement('label');label.textContent=(globalThis.studioEnglish?"What should be taken from this file?":"Что взять из этого файла?");const input=document.createElement('textarea');input.className='reference-role';input.rows=2;input.maxLength=1500;input.placeholder=(globalThis.studioEnglish?"For example: character appearance, interior, movement or sound":"Например: внешность героя, интерьер, движение или звук");input.value=roles[asset.id]?.description??asset.description??'';label.append(input);
      const saveRole=document.createElement('button');saveRole.type='button';saveRole.className='role-save';saveRole.textContent=(globalThis.studioEnglish?"Save purpose":"Сохранить назначение");saveRole.hidden=true;
      saveRole.title=(globalThis.studioEnglish?"Save the description of what to take from this file":"Сохранить описание того, что взять из файла");
      input.addEventListener('input',e=>{e.stopPropagation();const notes=state.drafts.get((state.selected||'new')+':roles:')?.values.notes??state.project.notes??'',all=readRoles(notes);if(input.value.trim())all[asset.id]={file:asset.name,description:input.value};else all[asset.id]={file:asset.name,description:''};remember('roles',{notes:roleNotes(notes,all)});saveRole.hidden=true;});
      input.addEventListener('keydown',e=>e.stopPropagation());
      saveRole.onclick=()=>mutation(async()=>{const notes=state.project.notes||'',all=readRoles(notes);if(input.value.trim())all[asset.id]={file:asset.name,description:input.value.trim()};else all[asset.id]={file:asset.name,description:''};state.project=await api(apiPath(),'PUT',{revision:state.project.revision,notes:roleNotes(notes,all)});saveRole.hidden=true;notify((globalThis.studioEnglish?"Purpose saved. It will be given to the writer when preparing the description.":"Назначение сохранено. Оно будет передано сценаристу при подготовке описания."),false);});
      card.append(label,saveRole);
    });
    }
    document.querySelectorAll('#reference-list .reference-role,#reference-list .role-save,#idea-reference-list .reference-role,#idea-reference-list .role-save').forEach(el=>el.disabled=state.busy);
  }

  const staged=document.createElement('div');staged.className='new-media-inputs';staged.id='new-media-inputs';$('start-tasks').after(staged);
  try{const saved=localStorage.getItem('minimax:new-project-mode');if(['standard','references','intro','outro','keyframes'].includes(saved))state.newProjectMode=saved;}catch{}
  const files=new Map();let stageMode='',stageUrls=[],referenceSequence=0,pendingUpload=null,stageDragDepth=0;
  const resumeBox=document.createElement('section');resumeBox.hidden=true;const resumeInfo=document.createElement('p'),resumeButton=document.createElement('button');resumeButton.type='button';resumeButton.textContent=(globalThis.studioEnglish?"Continue uploading materials":"Продолжить загрузку материалов");resumeBox.append(resumeInfo,resumeButton);document.querySelector('.workspace-heading').after(resumeBox);
  async function finishSubmission(){const preview=pendingUpload?.preview===true,startWriter=pendingUpload?.startWriter,continuousSeconds=pendingUpload?.continuousSeconds,continuousMethod=pendingUpload?.continuousMethod;if(preview&&continuousSeconds)throw Error(globalThis.studioEnglish?'Preview is not available for continuous video yet.':'Превью для непрерывного видео пока недоступно.');await uploadPending();if(continuousSeconds){window.studioDuration?.adopt(continuousSeconds,continuousMethod);await submitContinuous(continuousSeconds,false,continuousMethod);}else if(startWriter)await submitIdea({preview});}
  resumeButton.onclick=()=>mutation(finishSubmission,{skipSave:true});
  async function uploadPending(){
    if(!pendingUpload)return;
    const pending=pendingUpload,path='/api/projects/'+pending.id;
    state.project=await api(path);state.selected=pending.id;state.scene=0;state.take=null;
    if(state.project.scenes[0].generation_mode!==pending.mode)state.project=await api(path,'PUT',{revision:state.project.revision,scenes:[{index:0,generation_mode:pending.mode}]});
    for(const [key,item] of pending.items){
      if(item.uploaded)continue;
      const purpose=key.startsWith('reference:')?'reference':key,data=new FormData();
      const original=item.file.file||item.file;
      if(purpose==='reference'&&fileKind(original)==='video'&&!item.prepared){item.prepared=await prepareReferenceVideo(original,item.strictMotion,item.strictMotionMp);if(!item.prepared)throw new Error((globalThis.studioEnglish?"Range selection cancelled. Continue uploading when ready.":"Выбор участка отменён. Продолжите загрузку, когда будете готовы."));}
      if(item.prepared?.video_edit){data.append('file',item.prepared.file);data.append('video_edit',JSON.stringify(item.prepared.video_edit));}
      else window.studioCrop.append(data,item.file);
      data.append('project_id',pending.id);data.append('revision',state.project.revision);data.append('purpose',purpose);data.append('upload_id',item.token);
      if(purpose==='reference')data.append('description',item.description||item.prepared?.description||'');else data.append('scene_index',0);
      await api('/api/uploads','POST',data);item.uploaded=true;state.project=await api(path);
    }
    state.projects=(await api('/api/projects')).projects;state.tab='plan';pendingUpload=null;resetFiles();
  }
  function resetFiles(){files.clear();stageUrls.forEach(URL.revokeObjectURL);stageUrls=[];staged.querySelectorAll('input').forEach(input=>input.value='');staged.querySelectorAll('label>div').forEach(box=>box.replaceChildren());window.studioDuration?.update?.();}
  window.studioNewMedia={hasFiles:()=>!!files.size,longMotionSelections:()=>[...files.values()].filter(item=>item.prepared?.video_edit?.long_motion).map(item=>({name:item.originalName,start:item.prepared.video_edit.start,end:item.prepared.video_edit.end})),attachPending:async()=>{
    if(!files.size)return;
    pendingUpload={id:state.selected,mode:state.newProjectMode==='references'?'standard':state.newProjectMode||'standard',items:[...files].map(([key,file])=>[key,{file,description:file.description?.trim()||'',strictMotion:!!file.strictMotion,strictMotionMp:file.strictMotionMp??.5,prepared:file.prepared,token:crypto.randomUUID(),uploaded:false}])};
    await uploadPending();
  }};
  window.addEventListener('drop',event=>{
    if(!fileDrag(event))return;
    const isReferenceMode=!state.project?(state.newProjectMode==='references'):
      mediaMode()==='standard';
    if(!isReferenceMode)return;
    event.preventDefault();event.stopImmediatePropagation();document.body.classList.remove('file-drag');stageDragDepth=0;document.querySelectorAll('.drag-active').forEach(el=>el.classList.remove('drag-active'));
    const dropped=Array.from(event.dataTransfer.files||[]);
    if(!dropped.length){notify(globalThis.studioEnglish?'No files received. Please try dropping them again.':'Файлы не получены. Попробуйте перетащить их ещё раз.',true);return;}
    if(!state.project){
      if(state.busy){notify(globalThis.studioEnglish?'Wait for the current operation to finish, then add the files again.':'Дождитесь завершения текущего действия и добавьте файлы снова.',true);return;}
      if(!window.studioNewMedia.addReferences){notify(globalThis.studioEnglish?'Materials are not ready yet. Please try again.':'Панель материалов ещё не готова. Попробуйте снова.',true);return;}
      window.studioNewMedia.addReferences(dropped);
      staged.scrollIntoView({block:'start',behavior:'smooth'});
    }else{
      Promise.resolve(uploadReferenceFiles(dropped,'reference')).then(()=>{
        for(let parent=referenceControls.parentElement;parent;parent=parent.parentElement)if(parent.tagName==='DETAILS')parent.open=true;
        referenceControls.scrollIntoView({block:'start',behavior:'smooth'});
      });
    }
  },true);
  function updateStart(){
    resumeBox.hidden=!pendingUpload;resumeButton.disabled=state.busy;if(pendingUpload)resumeInfo.textContent=(globalThis.studioEnglish?"Material upload is incomplete: ":"Загрузка материалов не завершена: ")+pendingUpload.items.filter(([,item])=>item.uploaded).length+(globalThis.studioEnglish?" of ":" из ")+pendingUpload.items.length+(globalThis.studioEnglish?". The purposes of uploaded files are saved. Continue uploading before closing the page.":". Назначения уже загруженных файлов сохранены. Продолжите загрузку до закрытия страницы.");
    const mode=state.newProjectMode||'standard';staged.hidden=!!state.project||mode==='standard'||!!pendingUpload;
    $('idea-reference-file').closest('.reference-controls').hidden=true;
    try{localStorage.setItem('minimax:new-project-mode',mode);}catch{}
    if(stageMode!==mode&&!pendingUpload){staged.ondragenter=staged.ondragover=staged.ondragleave=staged.ondrop=null;stageMode=mode;resetFiles();staged.replaceChildren();
      if(mode==='references'){
        const heading=document.createElement('h3');heading.textContent=(globalThis.studioEnglish?"Photos, video and sound for the new video":"Фото, видео и звук для нового видео");
        const hint=document.createElement('p');hint.textContent=(globalThis.studioEnglish?"Images can define the character and background; videos can define motion. Choose multiple files at once: up to 9 images, 3 videos and 3 audio files. Images are uploaded whole. Under each file, describe what to take from it.":"Картинки могут задавать персонажа и фон, видео — движения. Можно выбрать несколько файлов сразу: до 9 картинок, 3 видео и 3 аудио. Картинки загружаются целиком. Под каждым файлом напишите, что из него взять.");
        const label=document.createElement('label');label.textContent=(globalThis.studioEnglish?"Add references":"Добавить референсы");const input=document.createElement('input');input.type='file';input.multiple=true;input.accept='image/*,video/*,audio/*';input.id='new-reference-files';label.hidden=true;label.append(input);
        const drop=document.createElement('button');drop.type='button';drop.className='reference-drop';drop.textContent=(globalThis.studioEnglish?"Drop photos, video or audio here, or click to choose":"Перетащите сюда фото, видео или аудио — или нажмите для выбора");drop.onclick=async()=>{if(state.busy)return;try{const selected=await window.studioReferencePicker();addReferences(selected);}catch(e){notify(e.message+(globalThis.studioEnglish?" You can choose a file normally.":" Можно выбрать файл обычным способом."));label.hidden=false;drop.onclick=()=>input.click();input.click();}};
        const tabs=document.createElement('div');tabs.className='reference-tabs';tabs.setAttribute('role','tablist');tabs.setAttribute('aria-label',(globalThis.studioEnglish?"Added references":"Добавленные референсы"));let activeReference=null;
        const list=document.createElement('div');list.id='new-reference-list';list.className='media-assets reference-tab-panels';staged.append(heading,hint,drop,label,tabs,list);
        stageDragDepth=0;
        staged.ondragenter=e=>{e.preventDefault();stageDragDepth++;drop.classList.add('drag-active');};
        staged.ondragover=e=>{e.preventDefault();if(e.dataTransfer)e.dataTransfer.dropEffect='copy';};
        staged.ondragleave=()=>{if(--stageDragDepth<=0){stageDragDepth=0;drop.classList.remove('drag-active');}};
        staged.ondrop=e=>{e.preventDefault();e.stopPropagation();stageDragDepth=0;drop.classList.remove('drag-active');addReferences(Array.from(e.dataTransfer?.files||[]));};
        function drawReferences(){list.replaceChildren();tabs.replaceChildren();tabs.hidden=true;if(!files.has(activeReference))activeReference=files.keys().next().value;const counts={image:0,video:0,audio:0};for(const [key,item] of files){const kind=fileKind(item.file),number=++counts[kind],card=document.createElement('article');card.className='media-asset';card.id='reference-panel-'+key.replace(':','-');
          const name=document.createElement('strong');name.textContent=(kind==='image'?`${(globalThis.studioEnglish?"Image ":"Картинка ")}${number} · Picture ${number}`:kind==='video'?`${(globalThis.studioEnglish?"Video ":"Видео ")}${number}`:`${(globalThis.studioEnglish?"Audio ":"Аудио ")}${number}`)+' — '+item.originalName;card.append(name);
          const media=document.createElement({image:'img',video:'video',audio:'audio'}[kind]);media.src=item.previewURL;if(kind==='image')media.alt=item.originalName;else{media.controls=true;media.preload='metadata';}card.append(media);
          const role=document.createElement('label');role.textContent=(globalThis.studioEnglish?"What should be taken from this file?":"Что взять из этого файла?");const text=document.createElement('textarea');text.rows=2;text.maxLength=1500;text.placeholder=kind==='video'?(globalThis.studioEnglish?"For example: dancer’s movements; take the character’s appearance from Image 1":"Например: движения танцора; внешность героя взять из Картинки 1"):kind==='audio'?(globalThis.studioEnglish?"For example: voice or rhythm":"Например: голос или ритм"):(globalThis.studioEnglish?"For example: character appearance, background or object":"Например: внешность персонажа, фон или предмет");text.value=item.description||'';text.oninput=()=>item.description=text.value;role.append(text);card.append(role);
          if(kind==='video'){
            const motion=document.createElement('label');motion.className='reference-motion';motion.title=window.studioVideoCrop.strictHint;
            const check=document.createElement('input');check.type='checkbox';check.checked=!!item.strictMotion;
            const size=window.studioVideoCrop.motionSize(item.strictMotionMp??.5,value=>{item.strictMotionMp=value;if(item.prepared?.video_edit)item.prepared.video_edit.strict_motion_mp=value;});
            size.label.hidden=!check.checked;check.onchange=()=>{item.strictMotion=check.checked;size.label.hidden=!check.checked;if(item.prepared?.video_edit)item.prepared.video_edit.strict_motion=check.checked;};
            motion.append(check,document.createTextNode((globalThis.studioEnglish?" USE MOTION":" ВЗЯТЬ ДВИЖЕНИЯ")));
            const choose=document.createElement('button');choose.type='button';choose.className='reference-choose-range';choose.textContent=(globalThis.studioEnglish?"Select range":"Выбрать отрезок");choose.title=(globalThis.studioEnglish?"Choose a time range and optionally a crop":"Выбрать время и при необходимости рамку кадра");choose.setAttribute('aria-label',(globalThis.studioEnglish?"Select range ":"Выбрать отрезок ")+item.originalName);
            const range=document.createElement('small');range.className='reference-chosen-range';
            const showRange=()=>{const edit=item.prepared?.video_edit;range.textContent=edit?`${(globalThis.studioEnglish?"Selected: ":"Выбрано: ")}${edit.start.toFixed(2)}–${edit.end.toFixed(2)}${(globalThis.studioEnglish?" sec":" с")}`+(edit.long_motion?`${(globalThis.studioEnglish?" · long mode, total ":" · длинный режим, итог ")}${(edit.end-edit.start).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU')}${(globalThis.studioEnglish?" sec":" с")}`:''):(globalThis.studioEnglish?"No range selected":"Отрезок не выбран");};showRange();
            choose.onclick=async()=>{if(state.busy)return;choose.disabled=true;try{
              const initial={...(item.prepared?.video_edit||{}),strict_motion:!!item.strictMotion,strict_motion_mp:item.strictMotionMp??.5,include_audio:item.prepared?.video_edit?.include_audio??true};
              const selected=await window.studioVideoCrop.open(item.file,initial,item.description||'');
              if(!selected||files.get(key)!==item)return;
              item.prepared=selected;item.strictMotion=selected.video_edit.strict_motion;item.strictMotionMp=selected.video_edit.strict_motion_mp;item.description=selected.description;
              check.checked=item.strictMotion;size.set(item.strictMotionMp);size.label.hidden=!check.checked;text.value=item.description;showRange();window.studioDuration?.update?.();
            }catch(error){notify(error.message);}finally{choose.disabled=false;}};
            card.append(motion,size.label,choose,range);
          }
          const remove=document.createElement('button');remove.type='button';remove.textContent=(globalThis.studioEnglish?"Remove":"Убрать");remove.setAttribute('aria-label',(globalThis.studioEnglish?"Remove ":"Убрать ")+item.originalName);remove.onclick=()=>{URL.revokeObjectURL(item.previewURL);files.delete(key);drawReferences();window.studioDuration?.update?.();};card.append(remove);list.append(card);
        }}
        function addReferences(selected){if(!selected.length||state.busy)return;try{validateMediaFiles(selected,'reference',[...files.values()].map(item=>({kind:fileKind(item.file)})));for(const f of selected){const item={file:f,originalName:f.name,description:'',previewURL:(window.studioInputLibrary?.urlFor(f)||URL.createObjectURL(f))};stageUrls.push(item.previewURL);activeReference='reference:'+ ++referenceSequence;files.set(activeReference,item);}drawReferences();}catch(e){notify(e.message);}}
        window.studioNewMedia.addReferences=addReferences;
        input.onchange=()=>{const selected=Array.from(input.files||[]);input.value='';addReferences(selected);};
      }
      const slots=mode==='keyframes'?[['first_frame',(globalThis.studioEnglish?"First frame · optional":"Первый кадр · необязательно"),'image/*'],['last_frame',(globalThis.studioEnglish?"Last frame · optional":"Последний кадр · необязательно"),'image/*']]:[['source_video',(globalThis.studioEnglish?"Your source video":"Ваше исходное видео"),'video/*']];
      if(!['standard','references'].includes(mode))for(const [slot,title,accept] of slots){
        const label=document.createElement('label');label.textContent=title;const input=document.createElement('input');input.type='file';input.accept=accept;input.id='new-'+slot;label.append(input);const box=document.createElement('div');label.append(box);staged.append(label);
        function preview(item){const url=(window.studioInputLibrary?.urlFor(item.file||item)||URL.createObjectURL(item.file||item));stageUrls.push(url);box.replaceChildren();const media=document.createElement(slot==='source_video'?'video':'img');media.src=url;if(media.tagName==='VIDEO'){media.controls=true;media.preload='metadata';}else media.alt=(globalThis.studioEnglish?"Selected frame":"Выбранный кадр");box.append(media);
          if(item.crop){const scissors=document.createElement('button');scissors.type='button';scissors.textContent=(globalThis.studioEnglish?"✂ Change crop":"✂ Изменить обрезку");scissors.onclick=async e=>{e.preventDefault();try{const next=await window.studioCrop.open(item.original,$('aspect').value,item.crop);if(next){files.set(slot,next);preview(next);}}catch(e){notify(e.message);}};box.append(scissors);}}
        input.onchange=async()=>{const f=input.files?.[0];if(!f)return;input.value='';try{validateMediaFiles([f],slot);const item=slot==='source_video'?f:await window.studioCrop.open(f,$('aspect').value);if(!item)return;files.set(slot,item);preview(item);if(!$('title').value.trim())$('title').value=f.name.replace(/\.[^.]+$/,'');remember('idea');}catch(e){notify(e.message);}};
      }
    }
    if(!state.project){const intro=mode==='intro',outro=mode==='outro';$('idea').closest('label').firstChild.textContent=intro?(globalThis.studioEnglish?"What should happen before your video?":"Что должно произойти перед вашим видео?"):outro?(globalThis.studioEnglish?"What should happen after your video?":"Что должно произойти после вашего видео?"):mode==='keyframes'?(globalThis.studioEnglish?"What happens between the frames?":"Что происходит между кадрами?"):(globalThis.studioEnglish?"What video would you like to create?":"Какое видео хотите получить?");$('idea').placeholder=intro?(globalThis.studioEnglish?"For example: the rabbit approaches the motorcycle and gets on. The source video starts when it is already riding.":"Например: заяц подходит к мотоциклу и садится. Исходное видео начинается, когда он уже едет."):outro?(globalThis.studioEnglish?"For example: the rabbit continues riding, stops at the gate and waves.":"Например: заяц продолжает ехать, останавливается у ворот и машет рукой."):mode==='keyframes'?(globalThis.studioEnglish?"Describe the character’s action between the beginning and the end.":"Опишите действие героя между началом и концом."):(globalThis.studioEnglish?"Describe the character, setting and action.":"Опишите героя, место и действие.");if(!['standard','references'].includes(mode))$('idea-form').querySelector('[type=submit]').textContent=(globalThis.studioEnglish?"Create project with these materials →":"Создать проект с этими материалами →");}
  }
  $('idea-form').addEventListener('submit',e=>{
    if(pendingUpload){e.preventDefault();e.stopImmediatePropagation();const requestPreview=e.submitter?.id==='idea-preview';mutation(async()=>{if(requestPreview)pendingUpload.preview=true;await finishSubmission();},{skipSave:true});return;}
    if(state.project||(['standard','references'].includes(state.newProjectMode||'standard')&&!files.size))return;
    e.preventDefault();e.stopImmediatePropagation();
    const mode=state.newProjectMode||'standard';
    mutation(async()=>{
      if(!files.size&&mode!=='keyframes')throw new Error(globalThis.studioEnglish?'Select a source video.':'Выберите исходное видео.');
      for(const [slot,item] of files){if(item.crop&&item.crop.aspect_ratio!==$('aspect').value){const next=await window.studioCrop.open(item.original,$('aspect').value,item.crop);if(!next)return;Object.assign(item,next);}}
      const continuousSeconds=window.studioDuration?.continuous()?window.studioDuration.seconds():null,continuousMethod=window.studioDuration?.method()||'guides';
      const p=await api('/api/projects','POST',{...readIdea(),...(['standard','references'].includes(mode)?{}:{scene_count:1})});state.drafts.delete(draftKey('idea'));state.project=p;state.selected=p.id;state.scene=0;state.take=null;
      try{localStorage.setItem('minimax:last-project',p.id);}catch{}
      pendingUpload={id:p.id,continuousSeconds,continuousMethod,preview:e.submitter?.id==='idea-preview',mode:mode==='references'?'standard':mode,startWriter:['standard','references'].includes(mode),items:[...files].map(([key,file])=>[key,{file,description:file.description?.trim()||'',strictMotion:!!file.strictMotion,strictMotionMp:file.strictMotionMp??.5,prepared:file.prepared,token:crypto.randomUUID(),uploaded:false}])};
      await window.studioCharacters?.applyPending();
      await window.studioSceneLora?.applyPending?.();
      await finishSubmission();
    },{skipSave:true});
  },true);
  // Persist editable drafts, not credentials or model settings. Revisions remain untouched.
  try{const saved=JSON.parse(localStorage.getItem('minimax:editable-drafts')||'[]');if(Array.isArray(saved))for(const [k,v] of saved)if(typeof k==='string'&&v&&typeof v.values==='object'&&!state.drafts.has(k))state.drafts.set(k,v);}catch{}
  if(state.project)restoreSceneDrafts(state.project);
  let draftSignature='';
  function syncPreviewButtons(){
    const scenePreview=$('scene-preview'),ideaPreview=$('idea-preview'),ideaSubmit=$('idea-form').querySelector('[type=submit]');
    const previewReason=hasLongMotionPreviewInput()?(globalThis.studioEnglish?'Preview is not available for long motion yet.':'Превью для длинного движения пока недоступно.'):'';
    scenePreview.hidden=state.tab!=='scenes'||!state.project;scenePreview.disabled=$('render-scene').disabled||!!previewReason;scenePreview.title=previewReason;
    const ideaQuick=Number($('scene-number').value)===1&&!window.studioDuration?.continuous()&&['standard','references'].includes(state.project?mediaMode():state.newProjectMode||'standard');
    ideaPreview.hidden=!ideaQuick;ideaPreview.disabled=ideaSubmit.disabled||hasLongMotionPreviewInput()||!!window.studioNewMedia?.longMotionSelections?.().length;ideaPreview.title=(hasLongMotionPreviewInput()||!!window.studioNewMedia?.longMotionSelections?.().length)?(globalThis.studioEnglish?'Preview is not available for long motion yet.':'Превью для длинного движения пока недоступно.'):'';
  }
  $('idea-form').addEventListener('input',syncPreviewButtons);$('idea-form').addEventListener('change',syncPreviewButtons);$('scene-form').addEventListener('input',syncPreviewButtons);
  function update(){
    const p=state.project,s=sceneObject(),t=currentTake(),ready=s?.prompt_state==='ready',dirty=!!draft('scene');filmSource();
    const correctionId=state.selected+':'+state.scene;if(correctionKey!==correctionId){correctionKey=correctionId;correctionOpen=false;}
    const failedAttempt=(p?.jobs||[]).some(j=>j.scene_index===state.scene&&j.kind==='render'&&['failed','interrupted','cancelled'].includes(j.status));
    correctionToggle.hidden=true;correctionToggle.setAttribute('aria-expanded',String(correctionOpen));$('video-correction').hidden=!(playable(t)||failedAttempt)||(!correctionOpen&&!cinema.open);
    const label=$('render-scene');if(t?.status==='completed'&&t.prompt===s?.prompt)label.textContent=(globalThis.studioEnglish?"Create another take":"Создать ещё один дубль");
    $('prepare-prompt').textContent=ready?(globalThis.studioEnglish?"Rewrite prompt":"Переписать промпт"):(globalThis.studioEnglish?"Prepare prompt":"Подготовить промпт");$('save-scene').textContent=(globalThis.studioEnglish?"Apply changes":"Применить изменения");
    const singleFilm=isSingleTakeFilm(p,t);
    const newTake=playable(t)&&t.id!==s?.accepted_take_id&&!singleFilm,accepted=!!t&&t.id===s?.accepted_take_id,changed=ready&&t?.prompt&&t.prompt.trim()!==s.prompt.trim();
    const composite=compositeInfo(t);if(composite)$('composite-summary').textContent=`${(globalThis.studioEnglish?"Full video ":"Полный ролик ")}${model.clock(composite.duration)}${(globalThis.studioEnglish?" · your video ":" · ваше видео ")}${model.clock(composite.source)}${(globalThis.studioEnglish?" · new part ":" · новая часть ")}${model.clock(composite.generated)}`;
    $('accept-take').classList.remove('primary');$('accept-take').hidden=!playable(t)||!accepted;
    $('accept-only').hidden=!newTake;
    strip.classList.toggle('scene-film-strip',state.tab==='scenes');
    reviewBar.hidden=$('open-take-boundary').hidden;
    if(!feedbackPending()&&!dirty&&!changed&&accepted&&!hasActiveJob()){$('scene-primary-action').textContent=$('accept-take').textContent;$('scene-primary-action').disabled=$('accept-take').disabled;dock.querySelector(':scope>span').textContent=(globalThis.studioEnglish?"This take is already selected for the film.":"Этот дубль уже выбран для фильма.");}
    if(!feedbackPending()&&!dirty&&newTake&&!hasActiveJob()){$('scene-primary-action').textContent=(globalThis.studioEnglish?"Select for film":"Выбрать для фильма");$('scene-primary-action').disabled=$('accept-only').disabled;dock.querySelector(':scope>span').textContent=(globalThis.studioEnglish?"Watch the video and transition, then select this take for the film.":"Посмотрите видео и переход, затем выберите этот дубль для фильма.");}
    if(!feedbackPending()&&!dirty&&!changed&&!newTake&&!accepted)$('scene-primary-action').textContent=label.textContent;
    if(!feedbackPending()&&playable(t)&&(!accepted||!changed)&&!dirty&&!hasActiveJob())$('scene-primary-action').title=singleFilm?(globalThis.studioEnglish?"Create another take":"Создать ещё один дубль"):accepted?(globalThis.studioEnglish?"Continue with the selected take":"Перейти дальше с выбранным дублем"):(globalThis.studioEnglish?"Select the displayed take for the film":"Выбрать показанный дубль для фильма");
    const later=p?.scenes?.filter(x=>x.index>state.scene&&x.accepted_take_id)||[];impact.hidden=!newTake||!later.length;impact.textContent=`${(globalThis.studioEnglish?"Replacing this take requires recreating scenes ":"Замена этого дубля потребует пересоздать сцены ")}${later.map(x=>x.index+1).join(', ')}${(globalThis.studioEnglish?": they continue the previous video. Old takes and the film are preserved.":": они продолжают прежнее видео. Старые дубли и фильм сохранятся.")}`;
    const playableTakes=s?.takes?.filter(playable)||[],ix=playableTakes.findIndex(x=>x.id===state.take);switcher.hidden=playableTakes.length<2;$('take-switch-label').textContent=`${(globalThis.studioEnglish?"Take ":"Дубль ")}${s?.takes?.indexOf(t)+1||'—'}${(globalThis.studioEnglish?" of ":" из ")}${s?.takes?.length||0}`;$('take-previous').disabled=ix<=0;$('take-next').disabled=ix<0||ix>=playableTakes.length-1;$('compare-accepted').hidden=!model.accepted(s)||(accepted&&!comparison);$('compare-accepted').textContent=accepted?(globalThis.studioEnglish?"Return to comparison":"Вернуться к сравнению"):(globalThis.studioEnglish?"Compare with selected":"Сравнить с выбранным");
    prepareBoundary.hidden=!(playable(t)&&t.config?.continuity==='extender'&&!safeMedia(t.review_url));prepareBoundary.disabled=state.busy;
    const parent=state.tab==='film'?$('film-panel'):viewColumn;if(strip.parentElement!==parent){if(state.tab==='film')$('film-video').after(strip);else $('quick-generation').after(strip);}
    strip.hidden=!p||!['scenes','film'].includes(state.tab);previewStatus.hidden=state.tab!=='film'||!preview;returnFilm.hidden=previewStatus.hidden;previewStatus.textContent=preview?.title||'';
    $('film-lane-hint').textContent=singleFilm?(globalThis.studioEnglish?"The film is ready: watch it or continue.":"Готовый фильм: можно смотреть или продолжить."):state.tab==='scenes'?`${(globalThis.studioEnglish?"Player: scene ":"Плеер: сцена ")}${state.scene+1}${t?' · '+(accepted?(globalThis.studioEnglish?"take in film":"дубль из фильма"):(globalThis.studioEnglish?"alternative take":"альтернативный дубль")):''}${(globalThis.studioEnglish?". The timeline shows the film contents.":". Полоса показывает состав фильма.")}`:preview?(globalThis.studioEnglish?"Previewing a segment. Selected takes do not change.":"Просмотр фрагмента. Выбранные дубли не меняются."):currentExport()?(globalThis.studioEnglish?"Click a scene or move the slider to seek through the film.":"Нажмите сцену или передвиньте ползунок, чтобы перемотать фильм."):(globalThis.studioEnglish?"Choose a scene to watch. Assembly is required for a continuous film.":"Выберите сцену для просмотра. Для непрерывного фильма нужна сборка.");
    $('film-edit-scene').hidden=state.tab==='scenes';
    const filmEntry=p?.exports?.find(e=>e.url===(state.exportView||p.export_url));
    const shownFilmTake=p?.scenes?.length===1 && p.scenes[0].takes?.find(x=>x.id===filmEntry?.source_take_id);
    const layoutScenes=shownFilmTake?[{...p.scenes[0],accepted_take_id:shownFilmTake.id}]:p?.scenes;
    strip.querySelector('.film-strip-heading small').textContent=shownFilmTake?(globalThis.studioEnglish?"Showing film version":"Показана версия фильма"):(globalThis.studioEnglish?"Only selected takes appear on the timeline":"В полосе — только выбранные дубли");
    const parts=model.layout(layoutScenes),signature=JSON.stringify([state.selected,state.tab,parts.map(x=>[x.scene.index,x.scene.title,x.take?.id,x.duration]),preview?.url]);
    if(signature!==stripSignature){stripSignature=signature;$('film-lane').replaceChildren();$('film-boundaries').replaceChildren();
      for(const part of parts){const b=document.createElement('button');b.type='button';b.dataset.index=part.scene.index;b.style.flexGrow=String(part.duration||p?.duration||3);const title=document.createElement('strong');title.textContent=`${part.scene.index+1}. ${part.scene.title}`;const subtitle=document.createElement('small');subtitle.textContent=part.take?`${part.duration.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU',{maximumFractionDigits:2})}${(globalThis.studioEnglish?" sec · take ":" с · дубль ")}${part.scene.takes.indexOf(part.take)+1}`:(globalThis.studioEnglish?"Not selected yet":"Ещё не выбрано");b.append(title,subtitle);b.onclick=async()=>{editingScene=part.scene.index;if(state.tab==='scenes'){state.scene=part.scene.index;state.take=part.take?.id||null;render();return;}if(!part.take){state.scene=part.scene.index;state.take=null;changeTab('scenes');return;}const exp=currentExport();if(exp&&!preview&&parts.every(x=>x.duration>0)){const v=$('film-video');try{await loaded(v);v.pause();v.currentTime=part.start;updateTransport();}catch(e){notify(e.message);}}else await showPreview(part.take.video_url,`${(globalThis.studioEnglish?"Scene ":"Сцена ")}${part.scene.index+1}${(globalThis.studioEnglish?" · take in film":" · дубль из фильма")}`,{index:part.scene.index});};$('film-lane').append(b);
        const info=compositeInfo(part.take);if(info){const sb=document.createElement('button');sb.type='button';sb.textContent=`${(globalThis.studioEnglish?"Your video ":"Ваше видео ")}${model.clock(info.source)}${(globalThis.studioEnglish?" + new part ":" + новая часть ")}${model.clock(info.generated)}${(globalThis.studioEnglish?" · watch transition":" · смотреть переход")}`;sb.onclick=()=>showBoundary(part.scene.index,part.take);$('film-boundaries').append(sb);}else if(part.scene.index>0){const sb=document.createElement('button');sb.type='button';sb.textContent=`${(globalThis.studioEnglish?"Watch transition ":"Смотреть переход ")}${part.scene.index} → ${part.scene.index+1}`;sb.onclick=()=>showBoundary(part.scene.index);$('film-boundaries').append(sb);}
      }
    }
    // Existing preview controls now use the same film player instead of a remote disclosure.
    $('open-take-boundary').textContent=(globalThis.studioEnglish?"Watch transition":"Смотреть переход");$('open-take-boundary').onclick=()=>showBoundary(state.scene,currentTake());
    $('composite-before').textContent=(globalThis.studioEnglish?"Watch transition":"Смотреть переход");$('composite-before').onclick=()=>showBoundary(state.scene,currentTake());
    checkBoundary.textContent=(globalThis.studioEnglish?"Watch transition":"Смотреть переход");checkBoundary.onclick=()=>{const first=p?.scenes.find(x=>compositeInfo(model.accepted(x)));showBoundary(first?.index??1,first?model.accepted(first):undefined);};
    $('project-status').textContent=projectStatus(p);
    const ps=JSON.stringify([p?.id,p?.scenes?.map(x=>[x.title,x.description,x.duration]),p?.plan]);if(ps!==planSignature){planSignature=ps;planCards.replaceChildren();for(const x of p?.scenes||[]){if(!x.description)continue;const card=document.createElement('article'),h=document.createElement('h3'),text=document.createElement('p');h.textContent=`${x.index+1}. ${x.title} · ${x.duration}${(globalThis.studioEnglish?" sec":" с")}`;text.textContent=x.description;card.append(h,text);planCards.append(card);}}
    planText.hidden=!p?.plan?.trim();if(!planCards.children.length)planCards.textContent=hasActiveJob()?projectStatus(p):(globalThis.studioEnglish?"The writer will create the script from your idea. You do not need to enter it again.":"Сценарий создаст сценарист по вашей идее. Писать её повторно не нужно.");if(planProject!==p?.id){planProject=p?.id;planText.open=!!draft('plan');}goScenes.hidden=true;$('generate-plan').classList.toggle('primary',!p?.plan_approved);$('generate-plan').textContent=p?.plan?(globalThis.studioEnglish?"New project with this script":"Новый проект с этим сценарием"):(globalThis.studioEnglish?"Create script from idea":"Создать сценарий по идее");$('generate-plan').title=p?.plan?(globalThis.studioEnglish?"Creates a separate project; the current script, takes and film remain.":"Создаст отдельный проект; текущий сценарий, дубли и фильм останутся."):(globalThis.studioEnglish?"The writer will break the idea into scenes.":"Сценарист разобьёт идею на сцены.");
    updateStart();decorateReferences();
    syncPreviewButtons();

    const ds=JSON.stringify([...state.drafts]);if(ds!==draftSignature){draftSignature=ds;try{localStorage.setItem('minimax:editable-drafts',ds);}catch{}}
    for(const b of $('takes').querySelectorAll('button.take')){if(b.querySelector('.take-thumbnail'))continue;const take=s?.takes?.find(item=>item.id===b.dataset.takeId);if(playable(take)){const thumb=document.createElement('video');thumb.className='take-thumbnail';thumb.src=safeMedia(take.video_url);thumb.muted=true;thumb.preload='metadata';thumb.setAttribute('aria-hidden','true');b.prepend(thumb);}}
    updateTransport();
  }
  // Avoid a stale target in the original dock after choosing a result.
  const originalDock=$('scene-primary-action').onclick;
  $('scene-primary-action').onclick=()=>{const t=currentTake(),s=sceneObject(),accepted=t?.id===s?.accepted_take_id,changed=s?.prompt_state==='ready'&&t?.prompt&&t.prompt.trim()!==s.prompt.trim();if(!isSingleTakeFilm(state.project,t)&&!feedbackPending()&&playable(t)&&(!accepted||!changed)&&!draft('scene')&&!hasActiveJob()){(accepted?$('accept-take'):$('accept-only')).click();return;}originalDock();};
  const oldUpdate=window.studioUX.update;window.studioUX.update=()=>{oldUpdate();update();};
  window.studioEditing={filmSource,update,showBoundary,openCorrection(){correctionKey=state.selected+':'+state.scene;correctionOpen=true;update();}};
  update();
})();

// One atomic save for the current project's edited fields; never retries conflicts.
(() => {
  const status=document.createElement('span');status.id='save-status';status.setAttribute('role','status');
  const button=document.createElement('button');button.type='button';button.id='save-all';button.textContent=(globalThis.studioEnglish?"Save now":"Сохранить сейчас");
  document.querySelector('.studio-page-actions').append(status,button);
  let timer=null,inflight=null,flushing=null,failure='';
  const recovery=document.createElement('dialog');
  recovery.innerHTML='<h2></h2><p></p><div></div><button type="button" data-close></button>';
  recovery.querySelector('h2').textContent=globalThis.studioEnglish?'Draft recovery':'Восстановление черновиков';
  recovery.querySelector('p').textContent=globalThis.studioEnglish?'These drafts need a scene choice. Review the content before applying it.':'Этим черновикам нужно выбрать сцену. Проверьте содержимое перед применением.';
  recovery.querySelector('[data-close]').textContent=globalThis.studioEnglish?'Close':'Закрыть';
  recovery.querySelector('[data-close]').onclick=()=>recovery.close();document.body.append(recovery);
  const recoverButton=document.createElement('button');recoverButton.type='button';recoverButton.textContent=globalThis.studioEnglish?'Recover drafts':'Разобрать черновики';button.after(recoverButton);
  function showRecovery(){const list=recovery.querySelector('div');list.replaceChildren();for(const [key,d] of state.drafts){if(!d.needsReview)continue;const row=document.createElement('section'),title=document.createElement('p'),content=document.createElement('textarea'),copy=document.createElement('button'),apply=document.createElement('button');title.textContent=key+' · '+(d.reviewReason||'');content.value=JSON.stringify(d.values,null,2);content.readOnly=true;copy.type=apply.type='button';copy.textContent=globalThis.studioEnglish?'Copy':'Копировать';copy.onclick=()=>{content.select();document.execCommand('copy');};apply.textContent=globalThis.studioEnglish?'Apply to selected scene':'Применить к выбранной сцене';apply.disabled=!sceneObject()||!(key.startsWith(state.selected+':scene:')||(key.startsWith(state.selected+':review:')&&d.reviewKind==='scene'));apply.onclick=()=>{const scene=sceneObject();if(!scene)return;const nextKey=draftKey('scene');if(state.drafts.has(nextKey)&&nextKey!==key){notify(globalThis.studioEnglish?'The selected scene already has a draft.':'У выбранной сцены уже есть черновик.');return;}state.drafts.delete(key);state.drafts.set(nextKey,{...d,needsReview:false,reviewReason:'',projectId:state.selected,sceneId:scene.id,revision:state.project.revision,values:{...d.values,index:scene.index,id:scene.id}});localStorage.setItem('minimax:editable-drafts',JSON.stringify([...state.drafts]));recovery.close();fillForms();draw();};row.append(title,content,copy,apply);list.append(row);}recovery.showModal();}
  recoverButton.onclick=showRecovery;
  const entries=()=>[...state.drafts].filter(([key])=>key.startsWith((state.selected||'new')+':'));
  function draw(){recoverButton.hidden=![...state.drafts.values()].some(d=>d.needsReview);const dirty=entries().length;status.textContent=inflight?(globalThis.studioEnglish?"Saving…":"Сохраняем…"):failure?(globalThis.studioEnglish?"Not saved: ":"Не сохранено: ")+failure:dirty?(state.selected?(globalThis.studioEnglish?"Unsaved changes":"Есть изменения"):(globalThis.studioEnglish?"Browser draft":"Черновик в браузере")):state.selected?(globalThis.studioEnglish?"Saved":"Сохранено"):(globalThis.studioEnglish?'New project':'Новый проект');button.hidden=!failure;button.disabled=!state.selected||!dirty||!!inflight;}
  async function flush(snapshot=null){
    if(flushing)await flushing;
    const operation=flushOne(snapshot);flushing=operation;
    try{return await operation;}finally{if(flushing===operation)flushing=null;}
  }
  async function flushOne(snapshot=null){
    clearTimeout(timer);
    if(inflight)await inflight;
    const pid=snapshot?snapshot.projectId:state.selected;
    const protectOriginal=!snapshot&&window.studioDuration?.continuous()&&hasFinishedVideo();
    let selected=snapshot?[...state.drafts].filter(([key])=>key.startsWith(pid+':')&&!(key.split(':')[1]==='idea'&&snapshot.excludeIdea)):entries().filter(([key])=>!(key.split(':')[1]==='idea'&&state.project?.plan&&changedIdea())&&!(protectOriginal&&['idea','scene'].includes(key.split(':')[1])));
    if(!pid||!selected.length)return;
    const current=await api('/api/projects/'+encodeURIComponent(pid));
    const candidates=new Map();
    for(const [key,d] of selected){
      if(key.split(':')[1]!=='scene')continue;
      const id=d.sceneId||d.values?.id;
      let scene=id?current.scenes?.find(s=>s.id===id):null;
      if(!id&&d.revision===current.revision&&Number.isInteger(d.values?.index)&&key===pid+':scene:'+d.values.index)scene=current.scenes?.find(s=>s.index===d.values.index);
      if(d.needsReview||!scene){
        d.needsReview=true;d.reviewReason=globalThis.studioEnglish?'Scene cannot be identified uniquely':'Не удалось однозначно определить сцену';
      }else{d.sceneId=scene.id;d.projectId=pid;d.values={...d.values,id:scene.id,index:scene.index};const group=candidates.get(scene.id)||[];group.push([key,d]);candidates.set(scene.id,group);}
    }
    for(const group of candidates.values())if(group.length>1)for(const [,d] of group){d.needsReview=true;d.reviewReason=globalThis.studioEnglish?'Multiple drafts for the same scene':'Несколько черновиков одной сцены';}
    for(const group of candidates.values())if(group.length===1){const [key,d]=group[0],newKey=pid+':scene:'+d.sceneId;if(key!==newKey&&!state.drafts.has(newKey)){state.drafts.delete(key);state.drafts.set(newKey,d);const row=selected.find(item=>item[0]===key);row[0]=newKey;}}
    try{localStorage.setItem('minimax:editable-drafts',JSON.stringify([...state.drafts]));}catch{}
    selected=selected.filter(([,d])=>!d.needsReview);
    draw();if(!selected.length)return;
    if(selected.some(([key])=>state.conflicts.has(key)))throw new Error((globalThis.studioEnglish?"There is a version conflict. Compare changes before saving.":"Есть конфликт версий. Сравните изменения перед сохранением."));
    const revisions=new Set(selected.map(([,d])=>d.revision));
    if(revisions.size!==1){selected.forEach(([key])=>state.conflicts.add(key));throw new Error((globalThis.studioEnglish?"Drafts belong to different project versions. Compare changes before saving.":"Черновики относятся к разным версиям проекта. Сравните изменения перед сохранением."));}
    const revision=selected[0][1].revision, body={revision};
    for(const [key,d] of selected){if(key.split(':')[1]==='scene')(body.scenes??=[]).push(d.values);else Object.assign(body,d.values);}
    failure='';
    inflight=(async()=>{try{
      const result=await api('/api/projects/'+encodeURIComponent(pid),'PUT',body);
      for(const [key,d] of selected)if(state.drafts.get(key)===d)state.drafts.delete(key);
      // Only our successful write can advance the base of edits typed during that write.
      for(const [key,d] of state.drafts)if(key.startsWith(pid+':')&&d.revision===revision&&!state.conflicts.has(key))d.revision=result.revision;
      if(state.selected===pid)state.project=result;
      try{localStorage.setItem('minimax:editable-drafts',JSON.stringify([...state.drafts]));}catch{}
      if(snapshot)return result;
    }catch(e){failure=explainError(e.message);if(isRevisionConflict(e))selected.forEach(([key])=>state.conflicts.add(key));throw e;}
    finally{inflight=null;draw();if(state.selected===pid){controls();window.studioEditing?.update();}}})();draw();return await inflight;
  }
  function schedule(){clearTimeout(timer);failure='';draw();timer=setTimeout(()=>{if(state.busy){schedule();return;}flush().catch(()=>draw());},2000);}
  window.studioSave={flush,schedule};button.onclick=()=>flush().catch(e=>notify(e.message));
  $('rebase-edits').onclick=()=>mutation(async()=>{if(inflight)await inflight.catch(()=>{});state.project=await api(apiPath());for(const [key,d] of entries()){if(d.needsReview)continue;d.revision=state.project.revision;state.conflicts.delete(key);}failure='';await flush();},{skipSave:true});
  $('reload-edits').onclick=()=>mutation(async()=>{if(inflight)await inflight.catch(()=>{});state.project=await api(apiPath());for(const [key,d] of entries()){if(d.needsReview)continue;state.drafts.delete(key);state.conflicts.delete(key);}failure='';try{localStorage.setItem('minimax:editable-drafts',JSON.stringify([...state.drafts]));}catch{}draw();},{skipSave:true});

  const old=window.studioUX.update;window.studioUX.update=()=>{old();draw();};draw();
})();

// Preparing a correction and rendering it are separate explicit actions.
(() => {
  const button=$('rewrite-scene');
  const auto=document.createElement('label');auto.className='check-inline';auto.innerHTML=("<input type=\"checkbox\" id=\"rewrite-auto-render\"> "+(globalThis.studioEnglish?"Start regeneration immediately":"Запустить перегенерацию сразу")+"");button.before(auto);
  const render=document.createElement('button');render.type='button';render.id='rewrite-render';render.className='primary';render.textContent=(globalThis.studioEnglish?"Correct and create take":"Исправить и создать дубль");button.after(render);
  button.title=(globalThis.studioEnglish?"The writer will correct the prompt and create a take if automatic start is enabled":"Сценарист исправит промпт; при включённом автозапуске создаст дубль");
  render.title=(globalThis.studioEnglish?"The writer will correct the prompt and start a new take":"Сценарист исправит промпт и запустит новый дубль");
  const rewrite=(auto_render)=>mutation(()=>rewriteSceneWithFeedback(auto_render));
  button.onclick=()=>rewrite($('rewrite-auto-render').checked);
  render.onclick=()=>rewrite(true);
  const old=window.studioUX.update;window.studioUX.update=()=>{old();button.hidden=false;button.textContent=(globalThis.studioEnglish?"Correct prompt":"Исправить промпт");render.disabled=$('render-scene').disabled||!$('continuity').value.trim();$('rewrite-auto-render').disabled=state.busy;};
})();

// Correct the viewed video itself, distinct from rewriting and reshooting.
(() => {
  const button=document.createElement('button'),hint=document.createElement('p'),section=document.createElement('section');
  section.className='existing-video-edit';section.innerHTML=("<div><h3>"+(globalThis.studioEnglish?"Edit an existing video segment":"Изменить уже готовый фрагмент видео")+"</h3><p>"+(globalThis.studioEnglish?"The displayed video will be edited. Its audio is preserved and the source remains in history.":"Внесём изменения в показанное видео. Его звук сохранится, исходник останется в истории.")+"</p></div><label>"+(globalThis.studioEnglish?"What do you dislike and what should change":"Что не нравится и что изменить")+"<textarea id=\"take-edit-feedback\" rows=\"4\" placeholder=\""+(globalThis.studioEnglish?"For example: remove the object in the background. Keep the character, their movements and the camera.":"Например: убери предмет на заднем плане. Сохрани героя, его движения и камеру.")+"\"></textarea></label>");
  const intro=section.firstElementChild,feedbackInput=section.querySelector('textarea');
  button.id='edit-take';button.type='button';button.className='primary';button.textContent=(globalThis.studioEnglish?"Apply changes to this video":"Внести изменения в это видео");
  button.title=(globalThis.studioEnglish?"Edit the displayed video from feedback and preserve the original take":"Изменить показанное видео по замечанию, сохранив исходный дубль");
  hint.className='muted';hint.id='edit-take-hint';intro.append(button,hint);$('video-correction').append(section);
  const drafts=new Map();let currentKey='';
  feedbackInput.addEventListener('input',()=>drafts.set(currentKey,feedbackInput.value));
  button.onclick=()=>{const take_id=state.take,index=state.scene,projectId=state.project?.id,feedback=feedbackInput.value.trim();
    mutation(async()=>{if(state.project?.id!==projectId||state.scene!==index||state.take!==take_id)throw new Error((globalThis.studioEnglish?"The selected video changed. Check it and click the button again.":"Выбранное видео изменилось. Проверьте его и нажмите кнопку ещё раз."));
      if(!feedback)throw new Error((globalThis.studioEnglish?"Describe what to correct in the displayed take.":"Напишите, что исправить в показанном дубле."));
      await projectPost(`/scenes/${index}/edit-take`,{feedback,take_id});});};
  const update=window.studioUX.update;window.studioUX.update=()=>{update();const take=sceneObject()?.takes?.find(t=>t.id===state.take);
    const key=JSON.stringify([state.project?.id,state.scene,state.take]);if(key!==currentKey){currentKey=key;feedbackInput.value=drafts.get(key)||'';}
    button.disabled=state.busy||!state.online||take?.status!=='completed';
    feedbackInput.disabled=button.disabled;
    hint.textContent=take?.status==='completed'?(globalThis.studioEnglish?"The displayed take will be changed: ":"Изменится показанный дубль ")+(sceneObject().takes.indexOf(take)+1)+(globalThis.studioEnglish?". Other details may also change slightly.":". Другие детали тоже могут немного измениться."):(globalThis.studioEnglish?"Choose a completed take to edit.":"Выберите готовый дубль для изменения.");};
})();

// Distinct, proportional source/generated segments for the take currently viewed.
(() => {
  const strip=document.createElement('section');strip.id='source-generated-strip';strip.setAttribute('aria-label',(globalThis.studioEnglish?"Contents of the displayed video":"Состав просматриваемого видео"));$('video').after(strip);let signature='';
  function update(){const take=sceneObject()?.takes?.find(t=>t.id===state.take),info=compositeInfo(take);strip.hidden=!info;if(!info)return;
    const key=take.id+':'+info.duration;if(key===signature)return;signature=key;strip.replaceChildren();
    const mode=take.composite?.generation_mode||take.config?.generation_mode;const intro=mode==='intro'||(!mode&&Math.abs(info.seam-info.generated)<.01);
    const parts=intro?[[(globalThis.studioEnglish?"New part":"Новая часть"),info.generated,'generated'],[(globalThis.studioEnglish?"Your video":"Ваше видео"),info.source,'source']]:[[(globalThis.studioEnglish?"Your video":"Ваше видео"),info.source,'source'],[(globalThis.studioEnglish?"New part":"Новая часть"),info.generated,'generated']];let offset=0;
    for(const [title,seconds,kind] of parts){const start=offset,b=document.createElement('button');b.type='button';b.className=kind;b.style.flexGrow=String(seconds);b.textContent=title+' · '+seconds.toFixed(2)+(globalThis.studioEnglish?" sec":" с");b.setAttribute('aria-label',title+(globalThis.studioEnglish?": watch from ":": смотреть с ")+start.toFixed(2)+(globalThis.studioEnglish?" seconds":" секунды"));b.onclick=()=>{const v=$('video');if(v.readyState>=1){v.pause();v.currentTime=start;}};strip.append(b);offset+=seconds;}
  }
  const old=window.studioUX.update;window.studioUX.update=()=>{old();update();};update();
})();




(() => {
  const create=(id)=>{const label=document.createElement('label');label.className='resolution-control';label.innerHTML=(""+(globalThis.studioEnglish?"Video resolution":"Разрешение видео")+"<input type=\"range\" min=\"0.3\" max=\"3\" step=\"0.05\" value=\"0.6\" id=\"")+id+'" aria-describedby="'+id+'-help"><output></output><small id="'+id+("-help\">"+(globalThis.studioEnglish?"0.3–3 MP in 0.05 increments. Above 1.5 MP is experimental.":"0,3–3 Мп, шаг 0,05. Выше 1,5 Мп — экспериментальный диапазон.")+"</small>");return label;};
  const idea=create('resolution-mp'),scene=create('scene-resolution-mp');$('aspect').closest('label').after(idea);$('scene-form').querySelector('.render-actions').before(scene);
  function update(){const mp=Number($('resolution-mp').value),[a,b]=$('aspect').value.split(':').map(Number),deno=window.studioGeneration?.values().pipeline==='deno_7_1',snap=n=>{const regular=Math.max(32,Math.round(n/32)*32);return deno?Math.max(64,Math.round(regular/64)*64):regular;},w=snap(Math.sqrt(mp*1000000*a/b)),h=snap(Math.sqrt(mp*1000000*b/a));
    if(document.activeElement!==$('scene-resolution-mp'))$('scene-resolution-mp').value=mp;
    for(const control of [idea,scene]){control.querySelector('output').textContent=`${mp.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU')}${(globalThis.studioEnglish?" MP · ":" Мп · ")}${w} × ${h}${(globalThis.studioEnglish?" pixels":" пикселей")}`;control.querySelector('input').disabled=state.busy;}
  }
  $('resolution-mp').addEventListener('input',update);
  $('scene-resolution-mp').addEventListener('input',e=>{e.stopPropagation();$('resolution-mp').value=e.target.value;remember('idea');update();});
  window.studioResolution={update};update();
})();

(() => {
  let options={},catalog=null;
  const taomate='taomate_h3_3step_MAXQUALITY_bf16.safetensors';
  const row=document.createElement('div');row.className='form-grid';
  row.innerHTML=("<label>"+(globalThis.studioEnglish?"Generation steps":"Шаги генерации")+"<input id=\"quick-steps\" type=\"number\" min=\"1\" max=\"10000\" step=\"1\" value=\"6\" required><small>"+(globalThis.studioEnglish?"1–10,000 steps":"1–10000 шагов")+"</small></label><studio-help id=\"generation-steps-help\" label=\""+(globalThis.studioEnglish?"What do generation steps change?":"Что меняют шаги генерации?")+"\" text=\""+(globalThis.studioEnglish?"Steps are the number of video computation stages. More steps take longer and do not guarantee better quality; the count must suit the model and acceleration.":"Шаги — число этапов расчёта видео. Больше шагов занимает больше времени и не гарантирует лучшее качество; число должно подходить модели и ускорению.")+"\" example=\""+(globalThis.studioEnglish?"for the first take, keep the profile steps, then compare another setting.":"для первого дубля оставьте шаги профиля, затем сравните другой вариант.")+"\"></studio-help><button type=\"button\" id=\"generation-settings\">"+(globalThis.studioEnglish?"Generation settings":"Настройки генерации")+"</button>");
  const quick=document.createElement('details');quick.className='panel';quick.id='quick-generation';quick.innerHTML=("<summary>"+(globalThis.studioEnglish?"Generation parameters":"Параметры генерации")+"</summary>");$('scene-action-dock').before(quick);quick.append($('scene-resolution-mp').closest('label'),row,$('face-refine').closest('label'),$('refine-face'));quick.addEventListener('invalid',()=>{quick.open=true;},true);$('face-refine').addEventListener('change',()=>{if(state.project)remember('scene');else{state.newFaceRefine=$('face-refine').checked;remember('idea');}});$('quick-steps').addEventListener('input',()=>{if($('quick-steps').validity.valid)remember(state.project?'scene':'idea');});$('quick-steps').addEventListener('change',()=>{const input=$('quick-steps');input.value=String(Math.max(1,Math.min(10000,Number(input.value)||defaultSteps())));remember(state.project?'scene':'idea');});
  const stepPresets=document.createElement('div');stepPresets.className='button-row';
  stepPresets.innerHTML=("<button type=\"button\" id=\"steps-draft\">"+(globalThis.studioEnglish?"Draft · 4 steps":"Черновик · 4 шага")+"</button><button type=\"button\" id=\"steps-profile\">"+(globalThis.studioEnglish?"Profile steps":"Шаги профиля")+"</button><small>"+(globalThis.studioEnglish?"Draft quality can differ.":"Для черновика качество может отличаться.")+"</small>");
  row.after(stepPresets);
  $('generation-settings').title=(globalThis.studioEnglish?"Open settings for future takes":"Открыть настройки следующих дублей");$('steps-draft').title=(globalThis.studioEnglish?"Set 4 steps for a draft take":"Установить 4 шага для чернового дубля");$('steps-profile').title=(globalThis.studioEnglish?"Use the current profile step count":"Установить число шагов текущего профиля");
  $('steps-draft').onclick=()=>{const input=$('quick-steps');input.value='4';input.dispatchEvent(new Event('input',{bubbles:true}));};
  $('steps-profile').onclick=()=>{const input=$('quick-steps');input.value=String(defaultSteps());input.dispatchEvent(new Event('input',{bubbles:true}));};
  const dialog=document.createElement('dialog');dialog.id='generation-options-dialog';
  dialog.innerHTML=("<h2>"+(globalThis.studioEnglish?"Generation settings":"Настройки генерации")+"</h2><p>"+(globalThis.studioEnglish?"Applies to future takes in this scene.":"Применяются к следующим дублям этой сцены.")+"</p><label>"+(globalThis.studioEnglish?"Acceleration LoRA":"Ускоряющая LoRA")+"<select id=\"generation-lora\"></select></label><label>"+(globalThis.studioEnglish?"LoRA strength":"Сила LoRA")+"<input id=\"generation-strength\" type=\"number\" min=\"0\" max=\"2\" step=\"0.05\"></label><studio-help label=\""+(globalThis.studioEnglish?"How are LoRA and steps related?":"Как связаны LoRA и шаги?")+"\" text=\""+(globalThis.studioEnglish?"An acceleration LoRA helps the model work in fewer steps. The tested profile matches them; other combinations are experimental, and more steps do not guarantee quality.":"Ускоряющая LoRA помогает модели работать за меньшее число шагов. Проверенный профиль согласует их; другие сочетания экспериментальные, больше шагов не гарантирует качество.")+"\" example=\""+(globalThis.studioEnglish?"for a first try, keep the profile steps; compare changes in a separate take.":"для первой пробы оставьте шаги профиля; сравните изменения на отдельном дубле.")+"\"></studio-help><p id=\"generation-used\"></p><p id=\"generation-feedback\" role=\"status\"></p><div class=\"button-row\"><button type=\"button\" id=\"generation-reset\">"+(globalThis.studioEnglish?"Restore tested profile":"Вернуть проверенный профиль")+"</button><button type=\"button\" id=\"generation-close\">"+(globalThis.studioEnglish?"Close":"Закрыть")+"</button><button type=\"button\" id=\"generation-apply\">"+(globalThis.studioEnglish?"Apply":"Применить")+"</button></div>");
  document.body.append(dialog);
  $('generation-reset').title=(globalThis.studioEnglish?"Restore tested profile settings":"Вернуть параметры проверенного профиля");$('generation-close').title=(globalThis.studioEnglish?"Close settings":"Закрыть настройки");$('generation-apply').title=(globalThis.studioEnglish?"Apply settings to future takes":"Применить параметры к следующим дублям");
  const pipelineLabel=document.createElement('label');pipelineLabel.innerHTML=(""+(globalThis.studioEnglish?"Generation method":"Метод генерации")+"<select id=\"generation-pipeline\"></select>");
  const pipelineHint=document.createElement('p');pipelineHint.className='muted';
  dialog.querySelector('p').after(pipelineLabel,pipelineHint);
  function showPipeline(){const deno=$('generation-pipeline').value==='deno_7_1';
    $('generation-lora').disabled=$('generation-strength').disabled=deno||!!profile()?.accelerated_steps||options.lora_enabled===false;$('attention').disabled=deno;
    for(const id of ['generation-lora','generation-strength','attention'])$(id).closest('label').hidden=deno;
    $('generation-feedback').textContent=deno?(globalThis.studioEnglish?"Saved method from an older scene. Previously installed models are required to repeat it.":"Сохранённый метод старой сцены. Для повтора нужны ранее установленные модели."):(globalThis.studioEnglish?"Profile: ":"Профиль: ")+(profile()?.steps||6)+(globalThis.studioEnglish?" steps.":" шагов.");
    pipelineHint.textContent=deno?(globalThis.studioEnglish?"Seven steps at reduced size, upscaling and one refinement step. Standalone scenes only. VRAM use is selected automatically; acceleration is enabled when enough is available. Additional effect LoRA and FaceRefine are configured separately.":"7 шагов в уменьшенном размере, увеличение разрешения и 1 шаг доработки. Только самостоятельная сцена. Использование видеопамяти подбирается автоматически; при достаточном запасе включается ускорение. Дополнительная LoRA эффекта и FaceRefine настраиваются отдельно."):(globalThis.studioEnglish?"Previous Studio method; model and encoder come from Connections.":"Прежний метод Studio; модель и энкодер из Подключений.");
  }
  $('generation-pipeline').onchange=showPipeline;
  // Keep the existing seed and attention controls and their event wiring in one settings surface.
  const technical=$('attention').closest('.form-grid');dialog.querySelector('.button-row').before(technical);
  $('attention').append(new Option('Comfy Kitchen','comfy_kitchen'));
  dialog.addEventListener('close',()=>fillForms());
  const profileKey=()=>!state.project?(state.newProjectMode==='references'?'standard':state.newProjectMode||'standard'):(sceneObject()?.keyframe_model==='ref2va'||sceneObject()?.refmods?.length)&&['keyframes','intro','outro'].includes(sceneObject()?.generation_mode)?(sceneObject().generation_mode==='keyframes'?'keyframes_ref':'bookend_ref'):sceneObject()?.generation_mode||'standard';
  const profile=()=>catalog?.profiles[profileKey()];
  $('attention').addEventListener('change',()=>{options={...options,attention:$('attention').value};remember(state.project?'scene':'idea');});
  const defaultSteps=()=>((state.project?options.pipeline:newPipeline)==='deno_7_1'?8:profile()?.accelerated_steps||(options.lora_enabled===false?20:profile()?.steps||(['keyframes','intro','outro'].includes(state.project?mediaMode():state.newProjectMode)?8:6)));
  const turbo=document.createElement('label');turbo.id='turbo-lora-option';turbo.className='check-inline';turbo.innerHTML='<input id="turbo-lora" type="checkbox" checked> Turbo-LoRA';const turboHint=document.createElement('small');turboHint.id='turbo-lora-hint';turbo.append(turboHint);quick.append(turbo);
  $('turbo-lora').onchange=()=>{options={...options,lora_enabled:$('turbo-lora').checked};$('quick-steps').value=String(defaultSteps());remember(state.project?'scene':'idea');};
  let newPipeline='standard',methodTouched=false;
  const methodRow=document.createElement('label');methodRow.id='visible-generation-method';methodRow.textContent=(globalThis.studioEnglish?"Generation method":"Метод генерации");
  const methodSelect=document.createElement('select');methodSelect.id='scene-generation-method';methodSelect.append(new Option((globalThis.studioEnglish?"Standard":"Стандартный"),'standard'));methodRow.append(methodSelect);
  const methodHint=document.createElement('small');methodHint.id='scene-generation-method-hint';methodRow.append(methodHint);$('idea-form').append(methodRow);
  methodSelect.onchange=()=>{methodTouched=true;if(!state.project){newPipeline=methodSelect.value;update();return;}options={...options,pipeline:methodSelect.value};if(methodSelect.value==='deno_7_1'){delete options.lora;delete options.lora_strength;delete options.lora_enabled;options.deno_memory='auto';$('quick-steps').value='';}remember('scene');mutation(async()=>{await save('scene');});};
  let generationKey=null;
  function update(s){const key=state.selected||'new';if(key!==generationKey){generationKey=key;options={...(state.project?s?.generation:draft('idea')?.values.generation)||{}};}if(s&&state.project)options={...s.generation};if(document.activeElement!==$('quick-steps'))$('quick-steps').value=String((state.project?(draft('scene')?.values.steps??s?.steps??sceneObject()?.steps):draft('idea')?.values.steps)??defaultSteps());
    const builtin=!!profile()?.accelerated_steps,denoSelected=(state.project?options.pipeline:newPipeline)==='deno_7_1';
    $('turbo-lora').checked=!builtin&&options.lora_enabled!==false;$('turbo-lora').disabled=builtin||denoSelected||state.busy;turboHint.textContent=builtin?(profile()?.author_preset||(globalThis.studioEnglish?"Built-in acceleration":"Встроенное ускорение"))+' · '+profile().accelerated_steps+(globalThis.studioEnglish?" steps by default":" шага по умолчанию"):denoSelected?(globalThis.studioEnglish?"Acceleration is set by the 7+1 profile":"Ускорение задано профилем 7+1"):'';
    if(document.activeElement!==$('attention')&&!dialog.open)$('attention').value=options.attention||profile()?.attention||s?.attention||sceneObject()?.attention||'sla';
    const methodParent=$('creation-options')||(state.tab==='idea'?$('idea-form'):$('scene-action-dock'));if(methodRow.parentElement!==methodParent)methodParent.prepend(methodRow);
    const savedLegacy=!!state.project&&options.pipeline==='deno_7_1';
    if(savedLegacy&&!Array.from(methodSelect.options).some(o=>o.value==='deno_7_1'))methodSelect.add(new Option((globalThis.studioEnglish?"Saved 7+1 method":"Сохранённый метод 7+1"),'deno_7_1'));
    if(!savedLegacy)methodSelect.querySelector('option[value="deno_7_1"]')?.remove();
    methodSelect.value=savedLegacy?'deno_7_1':'standard';methodRow.hidden=!savedLegacy;
    methodSelect.disabled=state.busy;
    methodHint.textContent=savedLegacy?(globalThis.studioEnglish?"This method was saved in an older scene. Keep it or switch to standard.":"Метод сохранён в старой сцене. Можно оставить его или перейти на стандартный."):'';
    $('quick-steps').placeholder=String(defaultSteps());
    $('quick-steps').closest('label').querySelector('small').textContent=denoSelected?(globalThis.studioEnglish?"8 steps · fixed 7+1 method":"8 шагов · фиксированный метод 7+1"):(globalThis.studioEnglish?"1–10,000 steps":"1–10000 шагов");
    if(denoSelected)$('quick-steps').value='8';
    $('generation-settings').disabled=state.busy||!sceneObject();
    $('quick-steps').disabled=state.busy||denoSelected;
    $('steps-draft').disabled=$('steps-profile').disabled=$('quick-steps').disabled;
    window.studioResolution?.update();
  }
  $('generation-close').onclick=()=>{dialog.close();fillForms();};
  $('generation-settings').onclick=async()=>{dialog.showModal();$('generation-feedback').textContent=(globalThis.studioEnglish?"Checking installed LoRAs…":"Проверяем установленные LoRA…");$('generation-apply').disabled=true;
    try{catalog=await api('/api/generation/options');const select=$('generation-lora');select.replaceChildren();
      const pipelineSelect=$('generation-pipeline');pipelineSelect.replaceChildren();
      for(const item of catalog.pipelines||[]){if(item.id!=='standard')continue;const option=document.createElement('option');option.value=item.id;option.textContent=item.title+(item.available?'':(globalThis.studioEnglish?" · package not installed":" · комплект не установлен"));option.disabled=!item.available;pipelineSelect.append(option);}
      if(options.pipeline==='deno_7_1')pipelineSelect.add(new Option((globalThis.studioEnglish?"Saved 7+1 method":"Сохранённый метод 7+1"),'deno_7_1'));
      pipelineLabel.hidden=options.pipeline!=='deno_7_1';pipelineHint.hidden=pipelineLabel.hidden;
      pipelineSelect.value=options.pipeline||'standard';
      const add=(value,text)=>{const o=document.createElement('option');o.value=value;o.textContent=text;select.append(o);};
      add('',profile().accelerated_steps?(globalThis.studioEnglish?"Built-in acceleration · no Turbo LoRA":"Встроенное ускорение · без Turbo-LoRA"):(globalThis.studioEnglish?"Standard Turbo LoRA · ":"Штатная Turbo-LoRA · ")+profile().lora);
      for(const name of catalog.loras){if(name===taomate||!catalog.lora_modes[name]?.includes(profileKey()))continue;add(name,name===taomate?(globalThis.studioEnglish?"TaoMate H3 · test · 3 steps":"TaoMate H3 · тест · 3 шага"):name);}
      if(options.lora&&!catalog.loras.includes(options.lora))add(options.lora,options.lora+(globalThis.studioEnglish?" · file not found":" · файл не найден"));
      select.value=options.lora||'';$('generation-strength').value=options.lora_strength??profile().lora_strength;
      showPipeline();
      const take=sceneObject()?.takes?.find(t=>t.id===state.take),used=take?.config?.render_spec?.generation_profile;
      $('generation-used').textContent=used?(globalThis.studioEnglish?"In the selected take: ":"В выбранном дубле: ")+used.model+' · '+used.lora+(globalThis.studioEnglish?" · strength ":" · сила ")+used.lora_strength+' · '+used.steps+(globalThis.studioEnglish?" steps.":" шагов."):(globalThis.studioEnglish?"Select a completed take to see the model and LoRA actually used.":"Выберите готовый дубль, чтобы увидеть фактически использованную модель и LoRA.");
      $('attention').value=options.attention||profile()?.attention||sceneObject()?.attention||'sla';
      showPipeline();$('generation-apply').disabled=false;
    }catch(e){$('generation-feedback').textContent=explainError(e.message);}
  };
  $('generation-lora').onchange=()=>{$('generation-strength').value='1';};
  $('generation-apply').onclick=()=>{if(!$('seed').reportValidity())return;const strength=Number($('generation-strength').value);if(!$('generation-strength').value||!Number.isFinite(strength)||strength<0||strength>2){$('generation-feedback').textContent=(globalThis.studioEnglish?"LoRA strength must be between 0 and 2.":"Сила LoRA должна быть от 0 до 2.");return;}
    if($('generation-pipeline').value==='deno_7_1'){
      if($('generation-pipeline').selectedOptions[0]?.disabled){$('generation-feedback').textContent=(globalThis.studioEnglish?"This method is unavailable: check the package and standalone scene mode.":"Этот метод недоступен: проверьте комплект и режим самостоятельной сцены.");return;}
      remember('scene');mutation(async()=>{await save('scene');dialog.close();});return;
    }
    const selected=$('generation-lora').value;
    options={...options,pipeline:'standard',lora:selected,lora_strength:strength};remember('scene');mutation(async()=>{await save('scene');dialog.close();});};
  $('generation-reset').onclick=()=>{options={};$('seed').value=(draft('scene')?.values||editableScene(sceneObject())).seed;$('attention').value=profile()?.attention||'sla';$('quick-steps').value='';remember('scene');mutation(async()=>{await save('scene');dialog.close();});};
  window.studioGeneration={ensure:async()=>{if(!catalog)await refreshProfiles();if(!catalog)throw Error((globalThis.studioEnglish?"Could not load model settings. Refresh the page.":"Не удалось загрузить параметры модели. Обновите страницу."));},newPipeline:()=>newPipeline,steps:()=>((state.project?options.pipeline:newPipeline)==='deno_7_1'?null:($('quick-steps').value?Number($('quick-steps').value):defaultSteps())),values:()=>({...options,pipeline:state.project?(options.pipeline||'standard'):newPipeline,...(window.studioSceneLora?.values()||{})}),update};
  const old=window.studioUX.update;window.studioUX.update=()=>{old();update();};update();
  async function refreshProfiles(){try{catalog=await api('/api/generation/options');update(draft('scene')?.values||editableScene(sceneObject()));}catch{}}document.addEventListener('studio:h3-model-changed',refreshProfiles);refreshProfiles();
})();

(() => {
  const stages=document.createElement('ol');stages.id='scene-milestones';stages.setAttribute('aria-label',(globalThis.studioEnglish?"Current take creation stages":"Этапы создания текущего дубля"));$('quick-generation').before(stages);
  function update(){const scene=sceneObject();stages.hidden=state.tab!=='scenes'||!scene;if(stages.hidden)return;
    const jobs=(state.project.jobs||[]).filter(j=>j.scene_index===scene.index),active=jobs.find(j=>activeStatuses.includes(j.status)),latest=jobs.at(-1);
    const writing=active&&['rewrite','prompt'].includes(active.kind),rendering=active?.kind==='render';
    const take=[...(scene.takes||[])].reverse().find(t=>t.status==='completed');
    const viewed=scene.takes?.find(t=>t.id===state.take),editReady=viewed?.config?.generation_mode==='edit'&&viewed.status==='completed';
    const ready=scene.prompt_state==='ready'||editReady;
    const spec=take?.config?.render_spec;
    const sameSettings=!!take&&take.prompt?.trim()===scene.prompt?.trim()&&take.seed===scene.seed&&take.attention===scene.attention&&(!scene.steps||spec?.generation_profile?.steps===scene.steps)&&(!scene.generation?.lora||spec?.generation_profile?.lora===scene.generation.lora)&&(!('lora_strength' in (scene.generation||{}))||spec?.generation_profile?.lora_strength===scene.generation.lora_strength);
    const pipeline=scene.generation?.pipeline||'standard',samePipeline=(spec?.generation_profile?.pipeline||'standard')===pipeline&&(pipeline!=='deno_7_1'||spec?.generation_profile?.deno_memory===(scene.generation?.deno_memory||'author'));
    const mp=state.project.resolution_mp,[aw,ah]=state.project.aspect_ratio.split(':').map(Number),snap=v=>{const regular=Math.max(32,Math.round(v/32)*32);return pipeline==='deno_7_1'?Math.max(64,Math.round(regular/64)*64):regular;};
    const sameSize=mp==null||(spec?.width===snap(Math.sqrt(mp*1e6*aw/ah))&&spec?.height===snap(Math.sqrt(mp*1e6*ah/aw)));
    const done=!active&&(editReady||(ready&&sameSettings&&samePipeline&&sameSize&&!draft('scene')&&!draft('idea')&&latest?.kind==='render'&&latest.status==='completed'));
    const lastWriter=[...jobs].reverse().find(j=>['rewrite','prompt'].includes(j.kind));
    const corrected=lastWriter?.kind==='rewrite'&&lastWriter.status==='completed';
    const items=[{text:writing?(active.kind==='rewrite'?(globalThis.studioEnglish?"Writer is correcting the prompt":"Сценарист исправляет промпт"):(globalThis.studioEnglish?"Writer is preparing the prompt":"Сценарист готовит промпт")):ready?(corrected?(globalThis.studioEnglish?"Prompt corrected":"Промпт исправлен"):(globalThis.studioEnglish?"Prompt ready":"Промпт готов")):(globalThis.studioEnglish?"Prompt waiting for preparation":"Промпт ожидает подготовки"),done:ready&&!writing,current:!!writing},{text:rendering?(globalThis.studioEnglish?"Video is generating":"Видео генерируется"):(globalThis.studioEnglish?"Generation":"Генерация"),done,current:!!rendering},{text:done?(globalThis.studioEnglish?"Take ready to watch":"Дубль готов к просмотру"):(globalThis.studioEnglish?"Take ready":"Дубль готов"),done,current:false}];
    const paused=window.studioPausedPreview?.(state.project.id,scene.index);
    if(paused)items[1]={text:window.studioPausedPreviewLabel(paused),current:true};
    stages.replaceChildren();for(const item of items){const li=document.createElement('li');li.textContent=(item.done?'✓ ':item.current?'◉ ':'○ ')+item.text;li.dataset.state=item.done?'done':item.current?'current':'pending';if(item.current)li.setAttribute('aria-current','step');stages.append(li);}
  }
  const previous=window.studioUX.update;window.studioUX.update=()=>{previous();update();};update();
})();

(() => {
  const takeTime=document.createElement('p');takeTime.id='take-generation-time';takeTime.className='muted';$('viewed-take-status').after(takeTime);
  const liveTime=document.createElement('p');liveTime.id='job-elapsed-time';$('job-stage').after(liveTime);
  const duration=ms=>{if(!Number.isFinite(ms)||ms<0)return null;const seconds=Math.floor(ms/1000),hours=Math.floor(seconds/3600),minutes=Math.floor(seconds%3600/60);return (hours?hours+(globalThis.studioEnglish?" h ":" ч "):'')+minutes+(globalThis.studioEnglish?" min ":" мин ")+seconds%60+(globalThis.studioEnglish?" sec":" с");};
  function update(){const jobs=state.project?.jobs||[],job=jobs.find(j=>activeStatuses.includes(j.status)),takeJob=[...jobs].reverse().find(j=>j.kind==='render'&&j.take_id===state.take);
    const elapsed=job?duration(Date.now()-Date.parse(job.created_at)):null;liveTime.hidden=!elapsed;liveTime.textContent=elapsed?(globalThis.studioEnglish?"Elapsed: ":"Прошло: ")+elapsed:'';
    const done=takeJob?.status==='completed',spent=done?duration(Date.parse(takeJob.finished_at||takeJob.updated_at)-Date.parse(takeJob.created_at)):null;
    takeTime.hidden=state.tab!=='scenes'||!state.take;takeTime.textContent=spent?(globalThis.studioEnglish?"Take creation time: ":"Время создания дубля: ")+spent:takeJob&&activeStatuses.includes(takeJob.status)?(globalThis.studioEnglish?"Creating take…":"Дубль создаётся…"):(globalThis.studioEnglish?"Creation time was not recorded for this take.":"Время создания этого дубля не записано.");
    takeTime.title=(globalThis.studioEnglish?"Total job time from launch to completed file, including queueing, preparation and saving.":"Полное время задания: от запуска до готового файла, включая очередь, подготовку и сохранение.");
  }
  const previous=window.studioUX.update;window.studioUX.update=()=>{previous();update();};setInterval(update,1000);update();
})();

// Dismissal never depends on a render job or a save operation.
(()=>{
  for(const [id,closeId] of [['generation-options-dialog','generation-close']]){
    const dialog=$(id);if(!dialog)continue;
    const bar=document.createElement('div');bar.className='settings-dismiss-bar';
    const close=document.createElement('button');close.type='button';close.textContent=id==='connections-dialog'?(globalThis.studioEnglish?"Close":"Закрыть"):(globalThis.studioEnglish?"Close without saving":"Закрыть без сохранения");
    close.onclick=()=>$(closeId).onclick();bar.append(close);dialog.prepend(bar);
    dialog.addEventListener('cancel',event=>{event.preventDefault();close.click();});
  }
})();

// Provenance and a direct return to the exact source of an edited take.
(() => {
  const note=document.createElement('p'),button=document.createElement('button');note.className='muted';note.id='edited-take-origin';button.type='button';button.textContent=(globalThis.studioEnglish?"Show original take":"Показать исходный дубль");$('viewed-take-status').after(note,button);
  button.title=(globalThis.studioEnglish?"View the take used to create this version":"Посмотреть дубль, из которого получена эта версия");
  const previous=window.studioUX.update;window.studioUX.update=()=>{previous();const scene=sceneObject(),take=scene?.takes?.find(t=>t.id===state.take),source=scene?.takes?.find(t=>t.id===take?.edit_source_take_id);note.hidden=button.hidden=!source;if(!source)return;note.textContent=(globalThis.studioEnglish?"Corrected version of take ":"Исправленная версия дубля ")+(scene.takes.indexOf(source)+1)+(globalThis.studioEnglish?". Original audio is preserved. ":". Исходный звук сохранён. ")+(isSingleTakeFilm(state.project,take)?(globalThis.studioEnglish?"This version is available as a film.":"Эта версия доступна как фильм."):scene.accepted_take_id===take.id?(globalThis.studioEnglish?"This version is selected for the film.":"Эта версия выбрана для фильма."):(globalThis.studioEnglish?"Select this version for the film if you like the result.":"Выберите этот вариант для фильма, если результат устраивает."));button.disabled=state.busy;button.onclick=()=>{state.take=source.id;renderTakes();controls();window.studioReview?.render();};};
})();

// Completed videos are usable before acceptance into a multi-scene film.
(() => {
  const panel=document.createElement('section');panel.id='ready-take-actions';panel.className='panel';panel.hidden=true;
  panel.innerHTML=("<h3>"+(globalThis.studioEnglish?"Video ready":"Видео готово")+"</h3><p>"+(globalThis.studioEnglish?"You can open or download it now. Select it for the film only when assembling scenes.":"Его уже можно открыть или скачать. Выбирать для фильма нужно только для сборки из сцен.")+"</p><div class=\"button-row\"><a id=\"open-ready-take\" class=\"button primary\" target=\"_blank\" rel=\"noopener\">"+(globalThis.studioEnglish?"Open video ↗":"Открыть видео ↗")+"</a><button id=\"reveal-ready-take\" type=\"button\">"+(globalThis.studioEnglish?"Show in folder":"Показать в папке")+"</button><a id=\"download-ready-take\" class=\"button\" download>"+(globalThis.studioEnglish?"Download video":"Скачать видео")+"</a></div><p id=\"ready-take-caption\" class=\"muted\"></p>");
  $('quick-generation').before(panel);
  $('open-ready-take').title=(globalThis.studioEnglish?"Open displayed take":"Открыть показанный дубль");$('reveal-ready-take').title=(globalThis.studioEnglish?"Show the displayed take file in its folder":"Показать файл показанного дубля в папке");$('download-ready-take').title=(globalThis.studioEnglish?"Download a copy of the displayed take":"Скачать копию показанного дубля");
  $('reveal-ready-take').onclick=()=>{const project_id=state.project?.id,take_id=state.take;mutation(()=>api('/api/results/reveal','POST',{project_id,take_id}));};
  const update=window.studioUX.update;window.studioUX.update=()=>{update();const scene=sceneObject(),take=scene?.takes?.find(t=>t.id===state.take),url=take?.status==='completed'?safeMedia(take.video_url):null;
    panel.hidden=!url;
    for(const id of ['open-ready-take','download-ready-take']){if(url)$(id).href=url;else $(id).removeAttribute('href');}
    $('reveal-ready-take').disabled=!url||!state.online||state.busy;
    $('ready-take-caption').textContent=url?(globalThis.studioEnglish?"Showing take ":"Показан дубль ")+(scene.takes.indexOf(take)+1)+(take.stale?(globalThis.studioEnglish?" · created for a previous scene version.":" · создан для прежней версии сцены."):'.'):'';
    if(url&&!hasActiveJob()&&!draft('scene'))$('scene-action-dock').querySelector(':scope>span').textContent=isSingleTakeFilm(state.project,take)?(globalThis.studioEnglish?"The film is ready. You can watch, download or continue it.":"Фильм готов. Можно посмотреть, скачать или продолжить."):take.stale?(globalThis.studioEnglish?"This video belongs to the previous scene beginning. Prepare a new continuation.":"Это видео относится к прежнему началу сцены. Подготовьте новое продолжение."):scene.accepted_take_id===take.id?(globalThis.studioEnglish?"This take is selected for the film. You can continue.":"Этот дубль выбран для фильма. Можно перейти дальше."):(globalThis.studioEnglish?"This take is not selected for the film yet. Watch the video and choose a suitable variant.":"Этот дубль пока не выбран для фильма. Посмотрите видео и выберите подходящий вариант.");
  };
  window.studioUX.update();
})();
