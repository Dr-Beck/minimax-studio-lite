'use strict';
(() => {
  const $ = id => document.getElementById(id), dialog = $('connections-dialog');
  if (!dialog || !$('model-sources')) return;
  const t = (ru,en) => globalThis.studioEnglish ? en : ru;
  const message = value => globalThis.studioMessage?.(value) ?? value;
  const button = $('connections-open'), openConnections = button.onclick;
  const originalVideo = $('installation-path').closest('section');
  const originalWriter = originalVideo.nextElementSibling;
  originalWriter.hidden=true; // The guided section already has the writer settings button.
  const css = document.createElement('link');
  css.rel='stylesheet'; css.href='/setup-guided.css'; document.head.append(css);
  dialog.querySelector('.section-heading h2').textContent='MiniMax Studio';
  const intro = dialog.querySelector(':scope>p');
  if (intro) intro.hidden=true;
  $('connections-scan').hidden=true;

  const panel=document.createElement('section');
  panel.className='guide';
  const meter=(id,label)=>`
    <progress id="${id}-bar" max="100" aria-label="${label}" hidden></progress>
    <div class="guide-metrics" id="${id}-metrics"></div>
    <p class="guide-error" id="${id}-error" role="alert"></p>`;
  panel.innerHTML=`
    <div class="guide-intro">
      <div>
        <div class="guide-line"><h3 id="guide-title"></h3>
          <button type="button" id="guide-action" hidden></button></div>
        <p id="guide-note"></p>
        <p id="guide-confirmed" class="engine-confirmed" role="status" hidden></p>
        ${meter('guide',t('Подготовка Studio','Studio setup'))}
      </div>
      <img alt="" src="/setup-cat.png">
    </div>
    <p id="guide-offline" class="guide-error" role="alert"></p>
    <button type="button" id="guide-engine-start" hidden>${t('Запустить движок','Start engine')}</button>
    <p id="guide-engine-feedback" class="guide-error" role="status"></p>
    <div id="guide-video" class="guide-group">
      <h4 id="guide-video-title"></h4>
      <p id="guide-video-note"></p>
      ${meter('guide-video',t('Модели для видео','Video models'))}
      <div class="guide-row">
        <button type="button" id="guide-video-action" class="primary"></button>
        <button type="button" id="guide-folder">${t('Выбрать папку ComfyUI','Choose ComfyUI folder')}</button>
      </div>
      <p class="guide-hint" id="guide-folder-note">${t('Уже есть модели? Выберите папку ComfyUI или models. Studio подключит найденные файлы и скачает недостающие.','Already have models? Choose your ComfyUI or models folder. Studio will use the files there and download anything missing.')}</p>
      <div id="guide-candidates"></div>
      <p id="guide-feedback" role="status"></p>
    </div>
    <div id="guide-writing" class="guide-group" hidden>
      <h4 id="guide-writer-title"></h4>
      <p id="guide-writer-note"></p>
      ${meter('guide-writer',t('Сценарист','Writer'))}
      <section id="guide-existing" hidden>
        <p id="guide-existing-status" role="status"></p>
        <div id="guide-existing-list" class="guide-row"></div>
        <button id="guide-more-writers" type="button" hidden></button>
      </section>
      <div class="guide-row" id="guide-writer-models" hidden></div>
      <label id="guide-writer-choice" hidden>${t('Модель сценариста','Writer model')}
        <select id="guide-writer-model"></select>
      </label>
      <div class="guide-row">
        <button type="button" id="guide-writer-action"></button>
        <button type="button" id="guide-writer-change" hidden></button>
        <button type="button" id="guide-writer">${t('Подключить своего сценариста','Connect my own writer')}</button>
        <button type="button" id="guide-writer-manual" hidden></button>
      </div>
    </div>
    <div class="guide-footer">
      <details id="guide-settings"><summary>${t('Настройки','Settings')}</summary>
        <button type="button" id="guide-writer-settings">${t('Настроить сценариста','Writer settings')}</button>
        <p><a href="/h3-terms.html" target="_blank" rel="noopener">MiniMax H3</a> ·
        <a href="/rtx-licenses/NVIDIA_RTX_Video_SDK_License.pdf" target="_blank" rel="noopener">RTX Video</a> ·
        <a href="/maxine-licenses/NVIDIA-Software-License-Agreement-2025.05.05.pdf" target="_blank" rel="noopener">Maxine</a></p>
      </details>
      <button type="button" id="guide-hide">${t('Свернуть','Hide')}</button>
      <button type="button" id="guide-open" class="primary" hidden>${t('Перейти в Studio','Open Studio')}</button>
    </div>`;
  originalVideo.before(panel);
  originalVideo.querySelector('h3').textContent=t('Видеодвижок','Video engine');
  $('installation-list').after($('installation-path').closest('.connection-path'));
  const engineNotice=window.studioEngineUI.create('guide');
  $('guide-engine-start').before(engineNotice.box);
  $('guide-engine-start').onclick=async()=>{
    const start=$('guide-engine-start');
    start.disabled=true;
    note('guide-engine-feedback','');
    try{
      const result=await window.studioEngineUI.retry();
      if(result?.error)note('guide-engine-feedback',result.error);
    }finally{start.disabled=false;}
  };
  const manualStart=$('model-source-start');
  if(manualStart)manualStart.onclick=async()=>{
    manualStart.disabled=true;
    try{
      const result=await window.studioEngineUI.retry();
      note('model-source-status',result?.error||'');
      if(result?.engine?.status==='error')engineNotice.box.scrollIntoView({block:'nearest'});
    }finally{manualStart.disabled=false;}
  };
  // The guide owns the standard download. Keep the independent source browser
  // available for connecting folders, inspecting files and choosing other kits.
  function details(id,label,...children) {
    const box=document.createElement('details'),summary=document.createElement('summary');
    box.id=id; summary.textContent=label; box.append(summary,...children);
    return box;
  }
  $('guide-settings').append(
    details('guide-sources',t('Папки и файлы моделей','Model folders and files'),$('model-sources')),
    details('guide-engine',t('Движок и диагностика','Engine and diagnostics'),$('connections-status'),originalVideo),
    originalWriter);
  const packs=$('model-source-full')?.closest('details');
  if(packs)packs.querySelector('p')?.classList.add('guide-pack-help');
  const banner=document.createElement('section');
  banner.id='studio-first-run'; banner.hidden=true; banner.className='panel';
  banner.innerHTML='<strong></strong><p></p><button type="button"></button>';
  $('idea-panel')?.prepend(banner);
  banner.querySelector('button').onclick=()=>button.click();
  banner.querySelector('button').textContent=t('Открыть настройку','Open setup');

  const api='/api/setup/automatic', prep='/api/setup/prepare';
  const videoAPI='/api/setup/video', writerAPI='/api/setup/writer';
  async function request(url,body) {
    const opts=body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)};
    const r=await fetch(url,{...opts,cache:'no-store'});
    const data=await r.json();
    if(!r.ok) throw Error(data.error||t('Повторите попытку','Try again'));
    return data;
  }

  const running=s=>['running','cancelling','queued'].includes(s?.status);
  const paused=s=>s?.status==='cancelled'||s?.preparation?.phase==='paused';
  const ready=s=>s?.status==='completed';
  const failed=s=>['error','completed_with_warnings'].includes(s?.status);
  const waiting=s=>!s||['waiting','idle'].includes(s.status);
  const filesReady=s=>ready(s)&&ready(s.video);
  const engineFailed=s=>s?.engine?.status==='error';
  const stopped=s=>s?.engine?.status==='stopped';
  const connecting=s=>s?.engine?.status==='starting'||(!s?.engine&&filesReady(s)&&s.connected===false);
  const finished=s=>filesReady(s)&&s.connected!==false&&!engineFailed(s)&&!stopped(s)&&!connecting(s);
  // The first snapshot can contain empty queues while local files are being
  // discovered. Only offer setup once there is actual work or a choice to make.
  const undecided=w=>!!w?.options?.length&&waiting(w)&&!w.configured&&!w.manual&&!w.external_active;
  function needsSetup(s) {
    if(!s)return false;
    if(s.accepted===false)return true;
    if(filesReady(s))return undecided(s.writer)||paused(s.writer)||failed(s.writer);
    const v=s.video;
    return failed(s)||paused(s)||failed(v)||paused(v)||
      (running(s)&&s.total_bytes>0)||(running(v)&&v.total_bytes>0)||
      (waiting(v)&&Number.isFinite(v?.remaining_bytes));
  }
  const number=(x,d=1)=>x.toLocaleString(t('ru-RU','en-US'),{maximumFractionDigits:d});
  const size=x=>x>=1e9?number(x/1e9)+t(' ГБ',' GB'):number(x/1e6)+t(' МБ',' MB');
  const transferNote=s=>s?.stage==='retry'||s?.detail==='waiting_connection'
    ? t('Восстанавливаем соединение…','Reconnecting…')
    : s?.detail==='verifying'?t('Проверяем скачанный файл…','Checking the downloaded file…'):'';
  const actionLabel=s=>s.status==='cancelling'?t('Сохраняем…','Saving…'):
    running(s)?t('Пауза','Pause'):failed(s)?t('Повторить','Retry'):t('Продолжить','Resume');
  const note=(id,text)=>{if($(id).textContent!==text)$(id).textContent=text;};
  const pending=new Set(), errors={};
  let last=null,timer,opened=false,sequence=0,writerChoice='',changingWriter=false,lastTransferKey='';
  const writerSelect=$('guide-writer-model');
  writerSelect.onchange=()=>{writerChoice=writerSelect.value;render();};
  $('guide-writer-change').onclick=()=>{
    changingWriter=!changingWriter;
    writerChoice=changingWriter?last.writer.options.find(o=>o.id!==last.writer.model)?.id:'';
    render();
    if(changingWriter)writerSelect.focus();
  };
  function writerOption(w) {
    const options=w.options?.length?w.options:[{id:'9b',label:'Qwen 9B · Bartowski · MTP',remaining_bytes:w.remaining_bytes}];
    const canChoose=waiting(w)||paused(w)||failed(w)||changingWriter;
    const selected=options.find(o=>o.id===(canChoose&&writerChoice||w.model))||options[0];
    const key=JSON.stringify(options.map(o=>[o.id,o.label]));
    if(writerSelect.dataset.options!==key){
      writerSelect.replaceChildren(...options.map(o=>new Option(o.label,o.id)));
      writerSelect.dataset.options=key;
    }
    writerSelect.value=selected.id;
    writerSelect.disabled=pending.has('guide-writer');
    $('guide-writer-choice').hidden=!canChoose||w.external_active||options.length<2;
    return selected;
  }
  function publishTransfers(s) {
    // Also tell the individual model pickers which files Studio already owns.
    // Progress ticks must not replace an open selection or erase an edited form.
    const key=JSON.stringify([s.video,s.writer].map(l=>l&&[
      l.status,l.files,l.repo,l.external_active,l.external_files,l.external_repo,l.model
    ]));
    window.studioSetupState=s;
    if(key!==lastTransferKey){
      lastTransferKey=key;
      window.dispatchEvent(new Event('studio:setup-transfers'));
    }
  }
  function drawMeter(id,s) {
    const total=s.total_bytes||s.preparation?.total||0;
    const done=s.bytes||(paused(s)?s.preparation?.saved:0)||0;
    const bar=$(id+'-bar'), metrics=[];
    bar.hidden=ready(s)||(!running(s)&&!total)||s.status==='queued';
    if(total){
      const pct=Math.min(99,Math.floor(100*done/total));
      bar.value=pct;
      metrics.push(pct+'%',size(done)+t(' из ',' of ')+size(total));
    } else bar.removeAttribute('value');
    if(s.status==='running'&&s.detail!=='verifying'&&s.network_speed>0)
      metrics.push(number(s.network_speed/1e6,2)+t(' МБ/с',' MB/s'));
    note(id+'-metrics',bar.hidden?'':metrics.join('  ·  '));
    const error=failed(s)?s.warnings?.[0]||s.message||t('Повторите загрузку.','Try the download again.'):'';
    note(id+'-error',message(errors[id]||error));
  }
  function control(id,s,label,hide=false) {
    const b=$(id+'-action');
    b.hidden=hide;
    b.disabled=pending.has(id)||s.status==='cancelling'||!last;
    note(b.id,pending.has(id)?t('Подождите…','Please wait…'):label);
  }
  let searchId=0,searching=false,searched=false,showDownloads=false,found=[],searchFailed=false;
  function loadSavedWriters(){
    const id=++searchId;
    searching=true;searched=true;searchFailed=false;found=[];showDownloads=false;
    const collect=async(url,map)=>{
      const abort=new AbortController(),timeout=setTimeout(()=>abort.abort(),12000);
      try{
        const r=await fetch(url,{cache:'no-store',signal:abort.signal});
        if(!r.ok)throw Error();
        const items=map(await r.json());
        if(id===searchId)found.push(...items);
      }catch{if(id===searchId)searchFailed=true;}
      finally{clearTimeout(timeout);}
    };
    Promise.all([
      collect('/api/local-writer/models',data=>(data.models||[]).map(m=>({
        name:m.name,detail:m.path,source:'GGUF',mtp:!!m.mtp,vision:m.vision,url:'/api/local-writer/select',body:{model:m.id}
      }))),
      collect('/api/setup/servers',data=>(data.servers||[]).flatMap(server=>(server.models||[]).map(m=>({
        name:m.name||m.id,detail:server.base_url,source:server.name||server.base_url,vision:m.vision,
        url:'/api/setup/connect',body:{base_url:server.base_url,model:m.id}
      }))))
    ]).then(()=>{if(id===searchId){found.sort((a,b)=>Number(b.mtp===true)-Number(a.mtp===true));searching=false;render();}});
  }
  function existingWriters(offer){
    $('guide-existing').hidden=!offer;
    if(!offer)return false;
    if(!searched)loadSavedWriters();
    const list=$('guide-existing-list'),more=$('guide-more-writers');
    const key=JSON.stringify(found);
    if(list.dataset.key!==key){
      list.dataset.key=key;
      list.replaceChildren();
      if(found.length){
        const select=document.createElement('select');
        select.id='guide-existing-choice';
        select.setAttribute('aria-label',t('Найденные сценаристы','Existing writers'));
        if(found[0].mtp===false){
          select.add(new Option(t('Другие модели на компьютере','Other models on this PC'),'-1'));
        }
        for(const [i,m] of found.entries()){
          const o=new Option(m.name+(m.mtp?' · MTP':'')+' · '+m.source+(m.vision===true?t(' · с картинками',' · images'):m.vision===false?t(' · текст',' · text'):''),String(i));
          o.title=m.detail;select.add(o);
        }
        const connect=document.createElement('button');
        connect.type='button';connect.id='guide-use-existing';connect.className='primary';
        connect.textContent=t('Использовать','Use this writer');
        connect.onclick=()=>act('guide-writer',async()=>{
          const m=found[Number(select.value)];
          if(!m)return;
          await request(m.url,m.body);
          document.dispatchEvent(new Event('studio:writer-changed'));
          window.studioShell?.refreshSettings();
          return request(api);
        });
        const hint=document.createElement('small');
        hint.setAttribute('role','status');
        hint.style.gridColumn='1 / -1';
        const advise=()=>{
          connect.hidden=select.value==='-1';
          hint.hidden=found[Number(select.value)]?.mtp!==false;
          hint.textContent=hint.hidden?'':t('У этой модели не найден MTP. Для более быстрой работы выбирайте модели с MTP. На некоторых системах они пишут примерно вдвое быстрее.','No MTP detected in this model. For faster writing, choose a model with MTP. On some systems it can be about twice as fast.');
        };
        select.onchange=advise;advise();
        list.append(select,connect,hint);
      }
    }
    for(const el of list.children)el.disabled=pending.has('guide-writer');
    note('guide-existing-status',searching?t('Читаем список GGUF и сохранённых серверов…','Reading GGUF files and saved servers…'):
      found.length?t('Моделей в списке · ','Models listed · ')+found.length:
      searchFailed?t('Не удалось прочитать весь список. Откройте настройки сценариста.','Could not read the full list. Open writer settings.'):
      t('Нет GGUF и сохранённых серверов. Поиск доступен в настройках сценариста.','No GGUF files or saved servers. Open writer settings to search.'));
    const preferLocal=found.some(m=>m.mtp!==false);
    more.hidden=!preferLocal||searching;
    more.textContent=showDownloads?t('Скрыть загрузки','Hide downloads'):t('Скачать другую модель','Download another model');
    more.setAttribute('aria-expanded',String(showDownloads));
    return (searching||preferLocal)&&!showDownloads;
  }
  $('guide-more-writers').onclick=()=>{showDownloads=!showDownloads;render();};
  document.addEventListener('studio:writer-changed',()=>{searched=false;poll();});
  function render() {
    const s=last||{status:'idle'},v=s.video||{status:'waiting'},w=s.writer||{status:'waiting'};
    const terms=s.accepted===false,done=finished(s),choose=waiting(v)&&!v.external_active;
    const problem=engineFailed(s),installed=filesReady(s);
    const checking=choose&&v.checking&&!Number.isFinite(v.remaining_bytes);
    const currentEngine=$('selected-engine');
    const verified=installed&&currentEngine?.dataset.complete==='true'&&!v.external_active;
    const live=verified&&s.engine?.status==='ready';
    const incomplete=installed&&$('installation-list').dataset.checked==='true'&&!verified&&!v.external_active;
    $('guide-confirmed').hidden=!verified||terms;
    note('guide-confirmed',live?t('✓ Движок работает · FL и REF готовы','✓ Engine running · FL and REF ready'):
      verified?t('✓ Файлы FL и REF на месте','✓ FL and REF files found'):'');
    const canEnter=done||problem||installed;
    engineNotice.render(terms?null:s.engine);
    $('guide-engine-start').hidden=terms||problem||connecting(s)||s.engine?.status==='ready'||
      !(stopped(s)||(installed&&s.engine?.status==='idle'));
    panel.classList.toggle('guide-engine-managed',problem||connecting(s)||!$('guide-engine-start').hidden||s.engine?.status==='ready');
    const videoBusy=!last||v.external_active||running(v)||pending.has('guide-video');
    panel.classList.toggle('guide-video-busy',!!videoBusy);
    panel.classList.toggle('guide-video-reserved',!!videoBusy||paused(v)||failed(v));
    panel.classList.toggle('guide-video-ready',ready(v));
    const title=terms?t('Условия использования','Terms of use'):
      connecting(s)&&(s.engine?.early||s.engine?.compatibility)?(ready(s)?t('Studio установлена','Studio is installed'):t('Готовим Studio','Setting up Studio')):
      incomplete?t('Проверьте выбранный движок','Check the selected engine'):
      problem&&installed?t('Модели установлены','Models installed'):
      stopped(s)&&installed?t('Видеодвижок остановлен','Video engine stopped'):
      done&&s.engine?.status==='idle'?t('Модели подключены','Models connected'):
      live&&running(w)?t('Загружаем сценариста','Downloading the writer'):
      live&&undecided(w)?t('Настройка Studio','Studio setup'):
      done&&undecided(w)?t('Модели видео готовы','Video models are ready'):
      done&&(running(w)||paused(w)||failed(w)||w.external_active)?t('Видео готово к работе','Video setup is complete'):
      done?t('Всё готово','All set'):
      connecting(s)&&installed?t('Подключаем видеодвижок…','Connecting the video engine…'):
      ready(s)?t('Studio установлена','Studio is installed'):
      failed(s)?t('Не удалось подготовить Studio','Studio setup needs attention'):
      paused(s)?t('Подготовка на паузе','Setup paused'):t('Готовим Studio','Setting up Studio');
    note('guide-title',title);
    note('guide-note',terms?t('Откройте условия, чтобы начать установку.','Review the terms to begin setup.'):
      incomplete?t('Откройте «Настройки» → «Движок и диагностика», чтобы увидеть, чего не хватает.','Open Settings → Engine and diagnostics to see what is missing.'):
      problem&&installed?t('Скачивать модели заново не нужно. Проекты можно открыть уже сейчас.','Your models are saved. You can open your projects now.'):
      live?'':
      done&&(!s.engine||s.engine.status==='ready')?t('Можно создавать видео.','You can start creating videos.'):
      transferNote(s)||(running(s)&&choose?t('Пока идёт установка, выберите модели для видео.','Choose your video models while Studio installs.'):''));
    drawMeter('guide',s);
    control('guide',s,terms?t('Открыть условия','Review terms'):actionLabel(s),!terms&&(ready(s)||(!paused(s)&&s.status==='idle')));
    $('guide-video').hidden=terms||installed;
    note('guide-video-title',!last||checking?t('Проверяем модели…','Checking models…'):
      v.external_active?t('Загружаем модели для видео','Downloading video models'):
      ready(v)?t('Модели для видео готовы','Video models are ready'):
      choose?t('Модели для видео','Video models'):
      paused(v)?t('Загрузка моделей на паузе','Video download paused'):
      failed(v)?t('Не удалось подключить модели','Could not connect video models'):
      t('Загружаем модели для видео','Downloading video models'));
    note('guide-video-note',!last||checking?'':v.external_active?t('Загрузка уже идёт в настройках моделей.','A download is in progress in model settings.'):
      choose?t('REF создаёт видео по описанию и референсам. FL работает с первым и последним кадрами.','REF creates videos from prompts and references. FL works with the first and last frames.'):transferNote(v));
    drawMeter('guide-video',v);
    const amount=v.remaining_bytes;
    const download=amount===0?t('Подключить модели','Connect models'):
      t('Скачать FL и REF','Download FL and REF')+' · '+(Number.isFinite(amount)?size(amount):t('до 63,6 ГБ','up to 63.6 GB'));
    control('guide-video',v,choose?download:actionLabel(v),!last||checking||!!v.external_active||ready(v));
    $('guide-video-action').classList.toggle('primary',!running(v));
    const canLink=!!last&&!v.external_active&&!running(v)&&!ready(v);
    $('guide-folder').hidden=$('guide-folder-note').hidden=$('guide-candidates').hidden=!canLink;
    $('guide-folder').disabled=pending.has('guide-video')||!last;
    const selected=writerOption(w);
    const switching=!!w.model&&selected.id!==w.model&&(paused(w)||failed(w)||changingWriter);
    $('guide-writer-change').hidden=!ready(w)||!!w.external_active||!(w.options?.length>1);
    $('guide-writer-change').disabled=pending.has('guide-writer');
    note('guide-writer-change',changingWriter?t('Отмена','Cancel'):t('Сменить модель','Change model'));
    $('guide-writing').hidden=!last||terms;
    const manual=$('guide-writer-manual');
    manual.hidden=!undecided(w);
    manual.disabled=pending.has('guide-writer');
    manual.textContent=t('Писать самостоятельно','Write my own prompts');
    note('guide-open',undecided(w)?t('Выбрать позже','Choose later'):t('Перейти в Studio','Open Studio'));
    note('guide-writer-title',undecided(w)?t('Выберите сценариста','Choose a writer'):w.configured&&waiting(w)?t('Сценарист подключён','Writer connected'):
      w.manual&&waiting(w)?t('Вы пишете самостоятельно','Writing your own prompts'):ready(w)?t('Сценарист установлен','Writer installed'):
      waiting(w)||switching||w.external_active?t('Сценарист','Writer'):t('Сценарист · ','Writer · ')+selected.label);
    note('guide-writer-note',w.external_active?t('Загрузка уже идёт в настройках сценариста.','A download is in progress in writer settings.'):
      switching&&ready(w)?t('Текущая модель останется на диске.','Your current model will stay on disk.'):
      switching?t('Уже скачанные части предыдущей модели сохранятся.','Downloaded parts of the previous model will be kept.'):
      w.status==='queued'?(paused(s)||failed(s)?t('Продолжите подготовку Studio, чтобы началась загрузка сценариста.','Resume Studio setup to start the writer download.'):t('Загрузка начнётся, когда Studio подготовит сценариста.','The download will start when the writer tools are ready.')):
      waiting(w)?t('Сценарист поможет описать сцену по идее или картинке. Можно писать промпты самостоятельно.','A writer can describe a scene from an idea or image. You can also write your own prompts.'):
      paused(w)?t('Загрузка на паузе.','Download paused.'):transferNote(w));
    drawMeter('guide-writer',switching?{status:'waiting'}:w);
    const modelLabel=o=>o.remaining_bytes===0?t('Подключить ','Connect ')+o.label:
      t('Скачать ','Download ')+o.label+(Number.isFinite(o.remaining_bytes)?' · '+size(o.remaining_bytes):'');
    const writerLabel=modelLabel(selected);
    // Keep the same buttons (and keyboard focus) across progress refreshes.
    const models=$('guide-writer-models');
    const offer=!!(waiting(w)&&!w.external_active&&!w.configured&&w.options?.length);
    const preferExisting=existingWriters(offer);
    models.hidden=!offer||preferExisting;
    if(!models.hidden){
      const key=JSON.stringify(w.options.map(o=>o.id));
      if(models.dataset.key!==key){
        models.replaceChildren(...w.options.map(o=>{
          const button=document.createElement('button');
          button.type='button';button.dataset.model=o.id;
          button.onclick=()=>act('guide-writer',()=>request(writerAPI,{action:'start',model:o.id}));
          return button;
        }));
        models.dataset.key=key;
      }
      w.options.forEach((o,i)=>{
        const b=models.children[i],label=modelLabel(o);
        if(b.textContent!==label)b.textContent=label;
        b.disabled=pending.has('guide-writer');
        b.classList.toggle('primary',o.id===w.model);
      });
      $('guide-writer-choice').hidden=true;
    }
    control('guide-writer',w,waiting(w)||switching?writerLabel:actionLabel(w),(ready(w)&&!switching)||!!w.external_active);
    if(preferExisting||!models.hidden||(w.configured&&waiting(w)&&!w.external_active)){
      $('guide-writer-action').hidden=true;
      $('guide-writer-choice').hidden=true;
      if(w.configured)note('guide-writer-note','');
    }
    $('guide-writer').hidden=running(w);
    $('guide-writer-settings').hidden=!$('guide-writing').hidden&&!$('guide-writer').hidden;
    note('guide-writer',ready(w)||w.configured?t('Настройки сценариста','Writer settings'):t('Подключить своего сценариста','Connect my own writer'));
    $('guide-open').classList.toggle('primary',!undecided(w));
    $('guide-open').hidden=!canEnter;
    $('guide-hide').hidden=canEnter;
    banner.hidden=installed?(ready(w)||waiting(w)):!needsSetup(last)&&!opened;
    banner.querySelector('strong').textContent=done?$('guide-writer-title').textContent:choose?$('guide-video-title').textContent:title;
    const summary=[['guide',s,t('Studio','Studio')],['guide-video',v,t('Видео','Video')],['guide-writer',w,t('Сценарист','Writer')]]
      .filter(([,state])=>running(state)||paused(state)||failed(state))
      .map(([id,state,label])=>label+' · '+(failed(state)?t('Нужна проверка','Needs attention'):paused(state)?t('Пауза','Paused'):$(id+'-metrics').textContent||t('Подготовка…','Preparing…')));
    banner.querySelector('p').textContent=summary.join('\n');
  }

  const changed=()=>window.dispatchEvent(new CustomEvent('studio:models-changed',{detail:{origin:'guided'}}));
  function accept(s) {
    const newlyReady=(ready(s.video)&&!ready(last?.video))||
      (s.engine?.status==='ready'&&last?.engine?.status!=='ready');
    if(running(s.writer)||(ready(s.writer)&&(!ready(last?.writer)||last?.writer?.model!==s.writer.model))){
      writerChoice='';changingWriter=false;
    }
    last=s; note('guide-offline','');
    window.studioEngineUI.setup(s.engine);
    if(!waiting(s.video)&&!pending.has('guide-video'))note('guide-feedback','');
    publishTransfers(s);
    render();
    if(newlyReady)changed();
    offerSetup();
  }
  // Polling stays live during the Windows folder picker. A stale poll may never
  // replace newer button results, and each action only disables its own lane.
  async function poll(start=false) {
    const token=++sequence;
    clearTimeout(timer);
    try {
      const s=await request(start?prep:api,start?{}:undefined);
      if(token!==sequence)return;
      accept(s);
      const retry=!!$('idea-form')&&s.accepted&&s.status==='idle'&&!paused(s);
      const active=connecting(s)||s.video?.checking||[s,s.video,s.writer].some(l=>running(l)||l?.external_active);
      const pickerOpen=$('local-writer-dialog')?.open||$('h3-models-form')?.closest('dialog')?.open;
      if(retry||active||dialog.open||pickerOpen||engineFailed(s)||(!filesReady(s)&&!paused(s)&&$('idea-form')))
        timer=setTimeout(()=>poll(retry),active?900:4000);
    } catch(e) {
      if(token!==sequence)return;
      note('guide-offline',t('Нет связи со Studio. Повторяем подключение…','Lost connection to Studio. Reconnecting…'));
      timer=setTimeout(()=>poll(start),3000);
    }
  }
  async function act(id,fn) {
    if(pending.has(id))return;
    pending.add(id); errors[id]=''; render();
    try {
      const result=await fn();
      if(result){
        ++sequence;
        accept(result);
      }
    } catch(e){errors[id]=e.message;}
    finally {
      pending.delete(id);
      if(id==='guide-video')note('guide-feedback','');
      render();
      poll();
    }
  }
  $('guide-action').onclick=async()=>{
    if(last?.accepted===false){
      try { if (!window.openH3Terms || !await window.openH3Terms()) return; }
      catch(e) { errors.guide=e.message; render(); return; }
    }
    act('guide',()=>running(last)?request(api+'/cancel',{}):request(api,{pack:'prepare',confirmed:true}));
  };
  $('guide-video-action').onclick=()=>act('guide-video',()=>request(videoAPI,{action:running(last?.video)?'pause':'start'}));
  $('guide-writer-action').onclick=()=>act('guide-writer',()=>{
    const w=last.writer;
    if(running(w))return request(writerAPI,{action:'pause'});
    const body={action:'start',model:writerSelect.value};
    if(changingWriter&&ready(w)&&w.model!==body.model)body.switch_model=true;
    return request(writerAPI,body);
  });
  $('guide-writer-manual').onclick=()=>act('guide-writer',async()=>{
    const result=await request(writerAPI,{action:'manual'});
    if(filesReady(result)&&!engineFailed(result))dialog.close();
    return result;
  });
  $('guide-hide').onclick=()=>dialog.close();
  $('guide-open').onclick=()=>{dialog.close();if(!$('idea-form'))location.href='/';};
  $('guide-writer').onclick=$('guide-writer-settings').onclick=()=>window.localWriter?.open();

  async function linkFolder(path) {
    const list=$('guide-candidates');
    list.replaceChildren();
    if(!path){
      note('guide-feedback',t('Выберите папку в открывшемся окне.','Choose a folder in the window that opened.'));
      const picked=await request('/api/setup/browse',{purpose:'models'});
      if(!picked.path)return;
      path=picked.path;
    }
    note('guide-feedback',t('Ищем модели в папке…','Looking for models in the folder…'));
    const preview=await request('/api/setup/model-sources/inspect',{path});
    if(preview.candidates?.length){
      const prompt=document.createElement('p');
      prompt.textContent=t('Нашли несколько папок. Выберите нужную.','Several folders found. Select one.');
      list.append(prompt);
      for(const item of preview.candidates){
        const b=document.createElement('button');
        b.type='button';b.textContent=item.path;
        b.onclick=()=>act('guide-video',()=>linkFolder(item.path));
        list.append(b);
      }
      return;
    }
    if(!preview.source||!preview.files?.length)
      throw Error(t('В этой папке модели не найдены. Выберите папку ComfyUI или models.','No models found here. Choose a ComfyUI or models folder.'));
    await request('/api/setup/model-sources',{path:preview.source.path});
    window.studioSettingsInvalidate?.();
    changed();
    return request(videoAPI,{action:'start'});
  }
  $('guide-folder').onclick=()=>act('guide-video',()=>linkFolder(''));
  button.textContent=t('Настройка Studio','Studio setup');
  button.onclick=()=>{
    if(dialog.open)return;
    searched=false;opened=true;
    const parent=$('studio-settings-dialog');if(parent?.open)parent.close();
    openConnections.call(button);
    poll();
    request('/api/setup/welcome',{}).catch(()=>{});
  };
  window.studioChooseWriter=()=>{
    if(last?.accepted===false||last?.writer?.configured||!last?.writer?.options?.length){
      window.localWriter?.open();return;
    }
    if(!dialog.open)button.click();
    requestAnimationFrame(()=>{
      if(!dialog.open)return;
      const group=$('guide-writing');
      group.scrollIntoView({block:'nearest'});
      const target=Array.from(group.querySelectorAll('select:not(:disabled),button:not(:disabled)')).find(node=>node.getClientRects().length);
      target?.focus({preventScroll:true});
    });
  };
  document.addEventListener('close',e=>{if(e.target.id==='local-writer-dialog')poll();},true);
  window.addEventListener('studio:models-changed',e=>{if(e.detail?.origin!=='guided')poll();});
  window.addEventListener('studio:inventory-rendered',render);
  window.addEventListener('studio:check-transfers',()=>poll());
  window.addEventListener('studio:engine-attempt',event=>{
    ++sequence;
    note('guide-engine-feedback','');
    accept(event.detail);
    clearTimeout(timer);
    timer=setTimeout(()=>poll(),650);
  });
  render();
  let checkingWelcome=false, dismissed=false, editing=false;
  function canOffer() {
    return !!$('idea-form')&&!opened&&!dismissed&&!editing&&!document.hidden&&needsSetup(last)&&
      !document.querySelector('dialog[open], [aria-modal="true"]:not([hidden])')&&
      !document.activeElement?.matches('input,textarea,select,[contenteditable="true"]');
  }
  async function offerSetup() {
    if(checkingWelcome||!canOffer())return;
    checkingWelcome=true;
    try {
      const welcome=await request('/api/setup/welcome');
      if(!welcome.show) dismissed=true;
      else if(canOffer()) button.click();
    } catch {
      // The next status refresh retries. Manual access stays available.
    } finally { checkingWelcome=false; }
  }
  if($('idea-form')){
    document.addEventListener('input',e=>{
      if(e.isTrusted&&!e.target.closest('dialog'))editing=true;
    },true);
    document.addEventListener('visibilitychange',offerSetup);
    document.addEventListener('close',()=>setTimeout(offerSetup,0),true);
    document.addEventListener('focusout',()=>setTimeout(offerSetup,0),true);
    poll(true);
  }else poll();
})();
