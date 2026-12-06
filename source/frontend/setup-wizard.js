'use strict';
(() => {
  const $ = id => document.getElementById(id), dialog = $('connections-dialog');
  if (!dialog || !$('model-sources')) return;
  const t = (ru,en) => globalThis.studioEnglish ? en : ru;
  const message = value => globalThis.studioMessage?.(value) ?? value;
  const button = $('connections-open'), openConnections = button.onclick;
  const originalVideo = $('installation-path').closest('section');
  const originalWriter = originalVideo.nextElementSibling;
  const css = document.createElement('link');
  css.rel='stylesheet'; css.href='/setup-guided.css'; document.head.append(css);
  dialog.querySelector('.section-heading h2').textContent='MiniMax Studio';
  const intro = dialog.querySelector(':scope>p');
  if (intro) intro.hidden=true;
  $('connections-scan').hidden=true;
  $('connections-auto').closest('label').hidden=true;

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
        ${meter('guide',t('Подготовка Studio','Studio setup'))}
      </div>
      <img alt="" src="/setup-cat.png">
    </div>
    <p id="guide-offline" class="guide-error" role="alert"></p>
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
      <div class="guide-row">
        <button type="button" id="guide-writer-action"></button>
        <button type="button" id="guide-writer">${t('Подключить своего сценариста','Connect my own writer')}</button>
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
  $('guide-settings').append($('model-sources'),$('connections-status'),originalVideo,originalWriter);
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
  const connecting=s=>ready(s)&&ready(s.video)&&s.connected===false;
  const finished=s=>ready(s)&&ready(s.video)&&s.connected!==false;
  // The first snapshot can contain empty queues while local files are being
  // discovered. Only offer setup once there is actual work or a choice to make.
  function needsSetup(s) {
    if(!s||finished(s)||connecting(s))return false;
    const v=s.video;
    return s.accepted===false||failed(s)||paused(s)||failed(v)||paused(v)||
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
  let last=null,timer,opened=false,sequence=0;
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
  function render() {
    const s=last||{status:'idle'},v=s.video||{status:'waiting'},w=s.writer||{status:'waiting'};
    const terms=s.accepted===false,done=finished(s),choose=waiting(v);
    const title=terms?t('Условия использования','Terms of use'):
      done?t('Всё готово','All set'):
      connecting(s)?t('Подключаем видеодвижок…','Connecting the video engine…'):
      ready(s)?t('Studio установлена','Studio is installed'):
      failed(s)?t('Не удалось подготовить Studio','Studio setup needs attention'):
      paused(s)?t('Подготовка на паузе','Setup paused'):t('Готовим Studio','Setting up Studio');
    note('guide-title',title);
    note('guide-note',terms?t('Откройте условия, чтобы начать установку.','Review the terms to begin setup.'):
      done?t('Можно создавать видео.','You can start creating videos.'):
      transferNote(s)||(running(s)&&choose?t('Пока идёт установка, выберите модели для видео.','Choose your video models while Studio installs.'):''));
    drawMeter('guide',s);
    control('guide',s,terms?t('Открыть условия','Review terms'):actionLabel(s),!terms&&(ready(s)||(!paused(s)&&s.status==='idle')));
    $('guide-video').hidden=terms||done;
    note('guide-video-title',ready(v)?t('Модели для видео готовы','Video models are ready'):
      choose?t('Модели для видео','Video models'):
      paused(v)?t('Загрузка моделей на паузе','Video download paused'):
      failed(v)?t('Не удалось подключить модели','Could not connect video models'):
      t('Загружаем модели для видео','Downloading video models'));
    note('guide-video-note',choose?t('REF создаёт видео по описанию и референсам. FL работает с первым и последним кадрами.','REF creates videos from prompts and references. FL works with the first and last frames.'):transferNote(v));
    drawMeter('guide-video',v);
    const amount=v.remaining_bytes;
    const download=amount===0?t('Подключить модели','Connect models'):
      t('Скачать FL и REF','Download FL and REF')+' · '+(Number.isFinite(amount)?size(amount):t('до 63,6 ГБ','up to 63.6 GB'));
    control('guide-video',v,choose?download:actionLabel(v),ready(v));
    $('guide-video-action').classList.toggle('primary',!running(v));
    const canLink=!running(v)&&!ready(v);
    $('guide-folder').hidden=$('guide-folder-note').hidden=$('guide-candidates').hidden=!canLink;
    $('guide-folder').disabled=pending.has('guide-video')||!last;
    $('guide-writing').hidden=terms||(choose&&waiting(w));
    note('guide-writer-title',ready(w)?t('Сценарист установлен','Writer installed'):t('Сценарист','Writer'));
    note('guide-writer-note',w.status==='queued'?(paused(s)||failed(s)?t('Продолжите подготовку Studio, чтобы началась загрузка сценариста.','Resume Studio setup to start the writer download.'):t('Загрузка начнётся, когда Studio подготовит сценариста.','The download will start when the writer tools are ready.')):
      waiting(w)?t('Qwen 9B поможет описать сцену по идее или картинке. Можно писать промпты самостоятельно.','Qwen 9B can write a scene from an idea or image. You can also write your own prompts.'):
      paused(w)?t('Загрузка на паузе.','Download paused.'):transferNote(w));
    drawMeter('guide-writer',w);
    const writerChoice=w.remaining_bytes===0?t('Подключить Qwen 9B','Connect Qwen 9B'):
      t('Скачать Qwen 9B','Download Qwen 9B')+' · '+size(w.remaining_bytes??6602227488);
    control('guide-writer',w,waiting(w)?writerChoice:actionLabel(w),ready(w));
    $('guide-writer').hidden=running(w);
    note('guide-writer',ready(w)?t('Настройки сценариста','Writer settings'):t('Подключить своего сценариста','Connect my own writer'));
    $('guide-open').hidden=!done;
    $('guide-hide').hidden=done;
    banner.hidden=done?(ready(w)||waiting(w)):!needsSetup(last)&&!opened;
    banner.querySelector('strong').textContent=done?$('guide-writer-title').textContent:choose?$('guide-video-title').textContent:title;
    const summary=[['guide',s,t('Studio','Studio')],['guide-video',v,t('Видео','Video')],['guide-writer',w,t('Сценарист','Writer')]]
      .filter(([,state])=>running(state)||paused(state)||failed(state))
      .map(([id,state,label])=>label+' · '+(failed(state)?t('Нужна проверка','Needs attention'):paused(state)?t('Пауза','Paused'):$(id+'-metrics').textContent||t('Подготовка…','Preparing…')));
    banner.querySelector('p').textContent=summary.join('\n');
  }

  const changed=()=>window.dispatchEvent(new CustomEvent('studio:models-changed',{detail:{origin:'guided'}}));
  function accept(s) {
    const newlyReady=ready(s.video)&&!ready(last?.video);
    last=s; note('guide-offline','');
    if(!waiting(s.video)&&!pending.has('guide-video'))note('guide-feedback','');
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
      const retry=s.accepted&&s.status==='idle'&&!paused(s);
      const active=connecting(s)||[s,s.video,s.writer].some(running);
      if(retry||active||dialog.open||(!finished(s)&&!paused(s)))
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
  $('guide-action').onclick=()=>{
    if(last?.accepted===false){location.href='/h3-terms.html';return;}
    act('guide',()=>running(last)?request(api+'/cancel',{}):request(api,{pack:'prepare',confirmed:true}));
  };
  $('guide-video-action').onclick=()=>act('guide-video',()=>request(videoAPI,{action:running(last?.video)?'pause':'start'}));
  $('guide-writer-action').onclick=()=>act('guide-writer',()=>request(writerAPI,{action:running(last?.writer)?'pause':'start'}));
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
    opened=true;
    const parent=$('studio-settings-dialog');if(parent?.open)parent.close();
    openConnections.call(button);
    poll();
    request('/api/setup/welcome',{}).catch(()=>{});
  };
  window.addEventListener('studio:models-changed',e=>{if(e.detail?.origin!=='guided')poll();});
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
  }
})();
