'use strict';
(() => {
  const $ = id => document.getElementById(id), dialog = $('connections-dialog');
  if (!dialog || !$('model-sources')) return;
  const t = (ru,en) => globalThis.studioEnglish ? en : ru;
  const button = $('connections-open'), openConnections = button.onclick;
  const video = $('installation-path').closest('section'), writer = video.nextElementSibling;
  const css = document.createElement('link');
  css.rel='stylesheet'; css.href='/setup-guided.css'; document.head.append(css);
  const heading = dialog.querySelector('.section-heading');
  heading.querySelector('h2').textContent='MiniMax Studio';
  const intro = dialog.querySelector(':scope>p');
  if (intro) intro.hidden=true;
  $('connections-scan').hidden=true;
  $('connections-auto').closest('label').hidden=true;
  const panel=document.createElement('section');
  panel.className='guide';
  panel.innerHTML=`
    <div class="guide-intro"><div><p id="guide-step"></p><h3 id="guide-title"></h3>
    <p id="guide-note"></p></div><img alt="" src="/setup-cat.png"></div>
    <progress id="guide-bar" max="100" aria-label="${t('Установка','Installation')}"></progress>
    <p id="guide-metrics" class="guide-metrics"></p>
    <div class="guide-row"><button type="button" id="guide-action" class="primary"></button>
    <button type="button" id="guide-hide">${t('Свернуть','Hide')}</button></div>
    <button type="button" id="guide-folder">${t('У меня уже есть модели','I already have models')}</button>
    <p id="guide-feedback" role="status"></p>
    <details id="guide-error" hidden><summary>${t('Подробности','Details')}</summary><p></p></details>
    <details id="guide-settings"><summary>${t('Настройки','Settings')}</summary>
    <button type="button" id="guide-writer">${t('Настроить сценариста','Writer settings')}</button>
    <p><a href="/h3-terms.html" target="_blank" rel="noopener">MiniMax H3</a> ·
    <a href="/rtx-licenses/NVIDIA_RTX_Video_SDK_License.pdf" target="_blank" rel="noopener">RTX Video</a> ·
    <a href="/maxine-licenses/NVIDIA-Software-License-Agreement-2025.05.05.pdf" target="_blank" rel="noopener">Maxine</a></p></details>`;
  video.before(panel);
  $('guide-settings').append($('model-sources'),$('connections-status'),video,writer);
  const banner=document.createElement('section');
  banner.id='studio-first-run'; banner.hidden=true; banner.className='panel';
  banner.innerHTML='<strong></strong><p></p><button type="button"></button>';
  $('idea-panel')?.prepend(banner);
  banner.querySelector('button').onclick=()=>button.click();
  banner.querySelector('button').textContent=t('Открыть настройку','Open setup');
  const api='/api/setup/automatic', prep='/api/setup/prepare';
  async function request(url,body) {
    const r=await fetch(url,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const data=await r.json();
    if(!r.ok) throw Error(data.error||t('Повторите попытку','Try again'));
    return data;
  }
  const action=$('guide-action'),folder=$('guide-folder'),bar=$('guide-bar');
  const running=s=>['running','cancelling'].includes(s?.status);
  const ready=s=>s?.status==='completed';
  const number=(x,d=1)=>x.toLocaleString(t('ru-RU','en-US'),{maximumFractionDigits:d});
  let last=null,timer,changing=false,linking=false,opened=false,epoch=0;
  function render(s) {
    const prev=last; last=s;
    const paused=s.status==='cancelled'||s.preparation?.phase==='paused';
    const attention=s.status==='completed_with_warnings';
    const ok=ready(s), failed=s.status==='error', stopping=s.status==='cancelling';
    const stage=paused?s.preparation?.stage:s.stage;
    const step=stage==='writer'?3:stage==='models'?2:1;
    const labels=[t('Готовим Studio','Setting up Studio'),t('Загружаем модели для видео','Downloading video models'),t('Настраиваем сценариста','Setting up the writer')];
    const title=s.accepted===false?t('Условия использования','Terms of use'):attention?t('Проверьте подключение движка','Check the engine connection'):ok?t('Всё готово','All set'):stopping?t('Сохраняем загрузку','Saving progress'):paused?t('Загрузка на паузе','Download paused'):failed?t('Загрузка прервалась','Download interrupted'):labels[step-1];
    $('guide-step').textContent=ok||attention?'':t('Шаг ','Step ')+step+t(' из 3',' of 3');
    $('guide-title').textContent=title;
    $('guide-note').textContent=s.accepted===false?t('Откройте условия, чтобы начать установку.','Review the terms to begin setup.'):attention?t('Файлы установлены. Откройте настройки и проверьте путь к движку.','Files are installed. Open settings and check the engine path.'):ok?t('Можно создавать видео.','You can start creating videos.'):
      failed?t('Проверьте соединение и место на диске. Уже скачанные файлы сохранятся.','Check your connection and disk space. Downloaded files are saved.'):
      paused?t('Продолжим с того места, где остановились.','Resume where you left off.'):
      stage==='retry'||s.detail==='waiting_connection'?t('Восстанавливаем соединение…','Reconnecting…'):
      s.detail==='verifying'?t('Проверяем скачанный файл…','Checking the downloaded file…'):
      t('Всё установится автоматически. Окно можно свернуть.','Setup is automatic. You can hide this window.');
    const total=s.total_bytes||s.preparation?.total||0, done=s.bytes||(paused?s.preparation?.saved:0)||0;
    const pct=Math.min(99,Math.floor(100*done/(total||1)));
    if(ok||attention)feedback('');
    bar.hidden=ok||attention;
    if(total)bar.value=pct;else bar.removeAttribute('value');
    const unit=total>=1e9?1e9:1e6;
    const metrics=[];
    if(total)metrics.push(pct+'%',number(done/unit)+t(' из ',' of ')+number(total/unit)+(unit===1e9?t(' ГБ',' GB'):t(' МБ',' MB')));
    if(running(s)&&!stopping&&s.detail!=='verifying'&&s.network_speed>0)metrics.push(number((s.network_speed||0)/1e6,2)+t(' МБ/с',' MB/s'));
    $('guide-metrics').textContent=ok||attention?'':metrics.join('   ·   ');
    action.textContent=s.accepted===false?t('Открыть условия','Review terms'):attention?t('Открыть настройки','Open settings'):ok?t('Перейти в Studio','Open Studio'):running(s)?t('Пауза','Pause'):t('Продолжить','Resume');
    action.disabled=changing||linking||stopping;
    $('guide-hide').hidden=ok;
    folder.hidden=ok; folder.disabled=changing||linking||stopping;
    $('guide-error').hidden=!failed;
    $('guide-error').querySelector('p').textContent=failed?s.message:'';
    banner.hidden=ok;
    banner.querySelector('strong').textContent=title;
    banner.querySelector('p').textContent=$('guide-metrics').textContent;
    if(ok&&!ready(prev))window.dispatchEvent(new CustomEvent('studio:models-changed',{detail:{origin:'automatic'}}));
  }
  const feedback=msg=>{$('guide-feedback').textContent=globalThis.studioMessage?.(msg)??msg;};
  async function sync(url=api,body) {
    const token=++epoch; clearTimeout(timer);
    changing=body!==undefined; if(changing)action.disabled=folder.disabled=true;
    try {
      const s=await request(url,body);
      if(token!==epoch)return;
      changing=false;render(s);
      if(running(s)||s.accepted&&s.status==='idle'&&s.preparation?.phase!=='paused')
        timer=setTimeout(()=>sync(s.status==='idle'?prep:api,s.status==='idle'?{}:undefined),s.status==='idle'?3000:850);
    } catch(e) {
      if(token!==epoch)return;
      changing=false;render({status:'error',message:e.message});
      timer=setTimeout(()=>sync(prep,{}),4000);
    }
  }
  action.onclick=()=>{
    feedback('');
    if(last?.status==='completed_with_warnings'){
      $('guide-settings').open=true;
      $('guide-settings').scrollIntoView({block:'start'});
      return;
    }
    if(ready(last)){dialog.close();if(!$('idea-form'))location.href='/';return;}
    if(running(last))return sync(api+'/cancel',{});
    if(last?.accepted===false){location.href='/h3-terms.html';return;}
    return sync(api,{pack:'all',confirmed:true});
  };
  $('guide-hide').onclick=()=>dialog.close();
  $('guide-writer').onclick=()=>window.localWriter?.open();
  folder.onclick=async()=>{
    linking=true; action.disabled=folder.disabled=true;
    let resume=false;
    try {
      feedback(t('Выберите папку с моделями или ComfyUI.','Choose your models or ComfyUI folder.'));
      const picked=await request('/api/setup/browse',{purpose:'models'});
      if(!picked.path){feedback('');return;}
      const preview=await request('/api/setup/model-sources/inspect',{path:picked.path});
      if(!preview.source||!preview.files?.length)throw Error(t('Выберите папку models или конкретную установку ComfyUI.','Choose a models folder or a specific ComfyUI installation.'));
      resume=running(last);
      if(resume){
        feedback(t('Подключаем папку…','Linking folder…'));
        ++epoch;clearTimeout(timer);
        let state=await request(api+'/cancel',{});
        while(running(state)){await new Promise(r=>setTimeout(r,350));state=await request(api);}
      }
      await request('/api/setup/model-sources',{path:preview.source.path});
      window.dispatchEvent(new CustomEvent('studio:models-changed',{detail:{origin:'guided'}}));
      feedback(t('Папка подключена. Скачаем только недостающие файлы.','Folder linked. Only missing files will download.'));
    } catch(e){feedback(e.message);}
    finally{linking=false;if(resume)await sync(api,{pack:'all',confirmed:true});else await sync();}
  };
  button.textContent=t('Настройка Studio','Studio setup');
  button.onclick=()=>{
    if(dialog.open)return;
    opened=true;
    const parent=$('studio-settings-dialog');if(parent?.open)parent.close();
    openConnections.call(button);
    if(!changing&&!linking)sync();
    request('/api/setup/welcome',{}).catch(()=>{});
  };
  render({status:'running'});
  if($('idea-form')){
    let interacted=false;
    for(const e of ['pointerdown','keydown','input'])document.addEventListener(e,()=>{interacted=true;},{once:true,capture:true});
    (async()=>{
      const welcome=request('/api/setup/welcome').catch(()=>({show:false}));
      await sync(prep,{});
      if((await welcome).show&&!ready(last)&&!opened&&!interacted&&!document.hidden&&!document.querySelector('dialog[open]'))button.click();
    })();
  }
})();
