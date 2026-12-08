'use strict';
// Import uses the same scene and preview as generated motion. The source remains on the server.
function installMotionImport({linked, project, index, request, get, action, refresh, say, showTextSetup}) {
  const $=id=>document.getElementById(id), file=$('motion-import-file');
  const status=$('motion-import-status');
  const cancel=$('motion-import-cancel');
  const tr=(ru,en)=>globalThis.studioEnglish?en:ru;
  let replace=false, uploading=false, transferring=false, controller=null, target=null, selectionToken=null;
  function message(value,error=false){status.hidden=false;status.textContent=value;status.dataset.error=String(error);}
  function open(asReplacement){replace=asReplacement;file.value='';file.click();}
  $('motion-import-new').textContent=tr('Открыть движение','Open motion');
  $('motion-import-editor').textContent=tr('Открыть движение','Open motion');
  $('motion-import-replace').textContent=tr('Заменить текущее движение','Replace current motion');
  cancel.textContent=tr('Отменить импорт','Cancel import');
  $('motion-import-take-label').firstChild.textContent=tr('Выберите дубль ','Choose a take ');
  $('motion-import-start-label').firstChild.textContent=tr('Начало, с ','Start, s ');
  $('motion-import-end-label').firstChild.textContent=tr('Конец, с ','End, s ');
  $('motion-import-continue').textContent=tr('Открыть выбранный фрагмент','Open selected range');
  $('motion-import-details-title').textContent=tr('Подробности импорта','Import details');
  $('motion-import-actions-title').textContent=tr('Работа с движением','Work with motion');
  $('motion-import-range-title').textContent=tr('Выбрать фрагмент','Choose a range');
  $('motion-import-range-hint').textContent=tr('Время от начала исходного файла. Пустые поля — всё движение.','Times are relative to the original file. Leave both blank for the whole motion.');
  $('motion-import-range-start-label').firstChild.textContent=tr('Начало, с ','Start, s ');
  $('motion-import-range-end-label').firstChild.textContent=tr('Конец, с ','End, s ');
  $('motion-import-range-apply').textContent=tr('Открыть фрагмент','Open range');
  $('motion-import-video-note').textContent=tr('Длительность и движения готового видео могут отличаться от макета.','The result may differ from the preview in duration and movement.');
  $('motion-import-character').textContent=tr('Выбрать персонажа в сцене','Choose character in scene');
  $('motion-import-character').onclick=()=>{const url=new URL('/',location.origin);url.searchParams.set('project',project);url.searchParams.set('scene',String(index));location.href=url.href;};
  $('motion-import-camera').textContent=tr('Изменить камеру','Change camera');
  $('motion-import-text').textContent=tr('Создать движение по тексту','Create motion from text');
  $('motion-import-camera').onclick=()=>{const button=$('motion-camera-orbit');button?.scrollIntoView({block:'center',behavior:'smooth'});button?.click();};
  $('motion-import-text').onclick=()=>{$('manual-motion').open=true;$('motion-expert').open=true;$('segments-editor').open=true;if(!showTextSetup()){$('motion-brief').scrollIntoView({block:'center',behavior:'smooth'});$('motion-brief').focus();}};
  $('motion-import-range-apply').onclick=async()=>{
    if(get().dirty){message(tr('Сначала сохраните изменения дорожки.','Save changes to the track first.'),true);return;}
    const first=$('motion-import-range-start'),last=$('motion-import-range-end'),begin=first.value===''?undefined:first.valueAsNumber,end=last.value===''?undefined:last.valueAsNumber;
    if((begin!==undefined&&(!Number.isFinite(begin)||begin<0))||(end!==undefined&&(!Number.isFinite(end)||end<=0))||(begin!==undefined&&end!==undefined&&end<=begin)){message(tr('Проверьте начало и конец фрагмента.','Check the start and end of the range.'),true);return;}
    await action('import_range',{...(begin===undefined?{}:{start:begin}),...(end===undefined?{}:{end})});
  };
  const take=$('motion-import-take'),startTime=$('motion-import-start'),endTime=$('motion-import-end');
  function updateTakeRange(){const option=take.selectedOptions[0];startTime.value='0';endTime.value=option?.dataset.duration||'';}
  take.onchange=updateTakeRange;
  $('motion-import-continue').onclick=async()=>{
    const begin=startTime.value===''?undefined:startTime.valueAsNumber,end=endTime.value===''?undefined:endTime.valueAsNumber;
    if((begin!==undefined&&(!Number.isFinite(begin)||begin<0))||(end!==undefined&&(!Number.isFinite(end)||end<=0))||(begin!==undefined&&end!==undefined&&end<=begin)){
      message(tr('Проверьте начало и конец фрагмента.','Check the start and end of the range.'),true);return;
    }
    const result=await action('import_select',{take:take.value,...(begin===undefined?{}:{start:begin}),...(end===undefined?{}:{end})});
    if(result)await refresh();
  };
  $('motion-import-new').onclick=() => open(false);
  $('motion-import-editor').onclick=() => open(false);
  $('motion-import-replace').onclick=() => open(true);
  file.onchange=()=>{if(file.files[0])start(file.files[0],replace);};
  for(const name of ['dragenter','dragover'])document.addEventListener(name,e=>{if([...e.dataTransfer.types].includes('Files'))e.preventDefault();});
  document.addEventListener('drop',e=>{if(!e.dataTransfer?.files?.length)return;e.preventDefault();start(e.dataTransfer.files[0],false);});
  async function start(selected,asReplacement,reuseTarget=false){
    if(uploading)return;
    if(asReplacement&&get().dirty){message(tr('Сначала сохраните изменения текущей дорожки.','Save changes to the current motion first.'),true);return;}
    if(asReplacement&&!reuseTarget&&!window.confirm(tr('Заменить движение в этой дорожке? Текущий результат сохранится до завершения импорта.','Replace the motion in this track? The current result remains until import completes.')))return;
    if(!reuseTarget)target=null;
    uploading=true;controller=new AbortController();cancel.hidden=true;
    try {
      message(tr('Проверяем готовность импорта…','Checking import readiness…'));
      const config=await request('/api/motion/config');
      if(!config?.import_ready){
        message(tr('Для открытия движения подготовьте необходимые компоненты. Выбранный файл сохранён на этой вкладке.','Prepare the required components to open the motion. Your selected file is kept in this tab.'));
        const prepare=document.createElement('button');prepare.type='button';prepare.textContent=tr('Подготовить для открытия','Prepare for import');prepare.onclick=()=>prepareImport(selected,asReplacement);status.append(' ',prepare);return;
      }
      message(tr('Подготавливаем дорожку…','Preparing the track…'));
      if(reuseTarget&&target){const current=await request('/api/motion?project_id='+encodeURIComponent(target.project_id)+'&scene_index='+target.scene_index);target.revision=current.revision;}
      else if(asReplacement)target={project_id:project,scene_index:index,revision:get().data.revision};
      else {
        const created=await request('/api/motion/create',{});
        target={project_id:created.project_id,scene_index:created.scene_index};
        const current=await request('/api/motion?project_id='+encodeURIComponent(target.project_id)+'&scene_index='+target.scene_index);
        target.revision=current.revision;
      }
      message(tr('Загружаем файл…','Uploading file…'));transferring=true;cancel.hidden=false;
      const args=new URLSearchParams({...target,filename:selected.name});
      const response=await fetch('/api/motion/import?'+args,{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:selected,signal:controller.signal});
      let result;try{result=await response.json();}catch{throw new Error(tr('Сервер не вернул ответ.','The server did not return a response.'));}
      if(!response.ok){const error=new Error(result.error||tr('Не удалось открыть файл.','Could not open the file.'));error.code=result.code;throw error;}
      if(!asReplacement){location.href='/motion.html?project_id='+encodeURIComponent(target.project_id)+'&scene_index='+target.scene_index+'&from=hub';return;}
      message(tr('Подготавливаем движение…','Preparing motion…'));await refresh();
    } catch(error){
      const note=error.name==='AbortError'?tr('Загрузка отменена.','Upload cancelled.'):error.message;
      message(note,true);
      if(error.code==='motion_kimodo_unavailable'){const prepare=document.createElement('button');prepare.type='button';prepare.textContent=tr('Подготовить для открытия','Prepare for import');prepare.onclick=()=>prepareImport(selected,asReplacement);status.append(' ',prepare);}
      if(error.name!=='AbortError'){const retry=document.createElement('button');retry.type='button';retry.textContent=tr('Повторить открытие','Retry opening');retry.onclick=()=>start(selected,asReplacement,true);status.append(' ',retry);}
      if(target&&!asReplacement){const link=document.createElement('a');link.textContent=tr(' Открыть созданную дорожку',' Open created track');link.href='/motion.html?project_id='+encodeURIComponent(target.project_id)+'&scene_index='+target.scene_index+'&from=hub';status.append(link);}
    } finally {uploading=false;transferring=false;controller=null;if(!asReplacement)cancel.hidden=true;}
  }
  async function prepareImport(selected,asReplacement){
    if(uploading)return;
    uploading=true;
    try{
      message(tr('Подготавливаем компоненты для открытия движения…','Preparing components to open motion…'));
      let config=await request('/api/motion/install',{mode:'import'});
      while(!config?.import_ready&&['running','queued'].includes(config?.installation?.status)){
        message(config.installation.message||tr('Подготавливаем компоненты для открытия движения…','Preparing components to open motion…'));
        await new Promise(resolve=>setTimeout(resolve,1500));config=await request('/api/motion/config');
      }
      if(!config?.import_ready)throw new Error(config?.installation?.message||tr('Не удалось подготовить компоненты.','Could not prepare the components.'));
      uploading=false;await start(selected,asReplacement,true);return;
    }catch(error){
      message(error.message,true);const retry=document.createElement('button');retry.type='button';retry.textContent=tr('Повторить подготовку','Retry preparation');retry.onclick=()=>prepareImport(selected,asReplacement);status.append(' ',retry);
    }finally{uploading=false;}
  }
  cancel.onclick=async()=>{if(controller){controller.abort();return;} await action('cancel');await refresh();};
  function sync(data,dirty,busy){
    if(!linked)return;
    const info=data?.import, gen=data?.generation;
    const active=['running','cancelling'].includes(gen?.status)&&(gen?.operation==='import');
    const choosing=gen?.operation==='import'&&gen.status==='needs_selection'&&Array.isArray(gen.takes)&&gen.takes.length>0;
    const selection=$('motion-import-selection');selection.hidden=!choosing;
    if(choosing&&selectionToken!==gen.token){
      selectionToken=gen.token;take.replaceChildren();
      for(const row of gen.takes){const option=document.createElement('option'),duration=Number(row.duration);const empty=row.duration!=null&&Number.isFinite(duration)&&duration<=0;option.value=row.name;option.disabled=empty;option.textContent=row.name+(empty?tr(' · нет движения',' · no motion'):Number.isFinite(duration)?' · '+duration.toFixed(2)+tr(' с',' s'):'');option.dataset.duration=String(row.duration??'');take.append(option);}
      const available=[...take.options].find(option=>!option.disabled);if(available)take.value=available.value;
      updateTakeRange();message(available?tr('В файле несколько дублей. Выберите дубль и при необходимости фрагмент.','This file has multiple takes. Choose a take and, optionally, a range.'):tr('В дублях нет движения. Отмените импорт и выберите другой файл.','The takes contain no motion. Cancel the import and choose another file.'));

    }
    $('motion-import-continue').disabled=busy||(choosing&&![...take.options].some(option=>!option.disabled));
    cancel.hidden=!active&&!transferring&&!choosing;cancel.disabled=gen?.status==='cancelling';
    if(active)message(gen.status==='cancelling'?tr('Отменяем импорт…','Cancelling import…'):gen.phase==='rendering'?tr('Рассчитываем два ракурса…','Preparing two views…'):tr('Подготавливаем движение…','Preparing motion…'));
    else if(gen?.operation==='import'&&['failed','conflict'].includes(gen.status))message(gen.error||tr('Не удалось открыть движение.','Could not open motion.'),true);
    else if(gen?.operation==='import'&&gen.status==='cancelled')message(tr('Импорт отменён.','Import cancelled.'));
    else if(gen?.operation==='import'&&gen.status==='completed')message(tr('Движение открыто. Можно проверить макет и сгенерировать видео.','Motion opened. Review the preview and generate a video.'));
    const output=$('motion-import-info');output.hidden=!info;
    if(info){const sec=Number(info.duration_seconds);output.textContent=[info.filename,Number.isFinite(sec)?new Intl.NumberFormat(globalThis.studioEnglish?'en-US':'ru-RU',{maximumFractionDigits:2}).format(sec)+tr(' с',' s'):'',tr('Из файла','From file')].filter(Boolean).join(' · ');}
    const warnings=Array.isArray(info?.warnings)?info.warnings:[];$('motion-import-details').hidden=!warnings.length;$('motion-import-warnings').textContent=warnings.join(' · ');
    $('motion-import-actions').hidden=!info;$('motion-import-camera').disabled=!data?.render?.camera_samples_url;$('motion-import-range-apply').disabled=busy||active;
    $('motion-import-replace').disabled=busy||uploading;
  }
  return {sync};
}
