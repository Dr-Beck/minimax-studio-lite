'use strict';
const wrShellSystem = value => globalThis.studioMessage?.(value) ?? value;
// Shared across all workspaces. No project state or render submission lives here.
(() => {
const $ = id => document.getElementById(id);
const state = {online:false, checked:false, busy:false, pageBusy:false, writerSelectionPending:false, settingsLoaded:false, status:{}};
const activeStatuses = ['queued','running','cancelling'];
const hasActiveJob = () => (state.status.jobs || []).some(j => activeStatuses.includes(j.status));
const releaseButton=document.createElement('button');releaseButton.id='unload-all-models';releaseButton.type='button';releaseButton.textContent='⏏';releaseButton.setAttribute('aria-label',(globalThis.studioEnglish?"Unload models":'Выгрузить модели'));releaseButton.title=(globalThis.studioEnglish?"Free video and writer model memory. Current Studio jobs will be cancelled; files are preserved.":'Освободить память видео и сценаристов Studio. Текущие задания Studio будут отменены, файлы сохранятся.');
document.querySelector('.studio-nav').append(releaseButton);
const engineBadge=document.createElement('small');engineBadge.className='engine-ready-label';engineBadge.setAttribute('role','status');releaseButton.before(engineBadge);
const releaseStatus=document.createElement('span');releaseStatus.setAttribute('role','status');releaseStatus.className='memory-release-status';releaseButton.after(releaseStatus);
async function unloadModels(scope='all', report=()=>{}){
  const receipt=await api('/api/engine/unload','POST',{scope});
  report((globalThis.studioEnglish?"Unloading…":'Выгружаем…'));
  return new Promise((resolve,reject)=>{
    const events=new EventSource('/api/events?job_id='+encodeURIComponent(receipt.job_id));
    const show=job=>{
      if((job.job_id||job.id)!==receipt.job_id||!['completed','failed','cancelled','interrupted'].includes(job.status))return;
      events.close();
      const r=job.command_result;
      if(!r){reject(Error(job.message||(globalThis.studioEnglish?"Unload did not finish.":'Выгрузка не завершилась.')));return;}
      const gb=n=>n==null?'—':(n/1024**3).toFixed(1)+(globalThis.studioEnglish?" GB":' ГБ');
      const used=value=>Object.values(value?.gpus||{}).filter(Number.isFinite).reduce((a,b)=>a+b,0)*1024**2;
      const freed=Object.values(r.freed_vram_mb||{}).reduce((a,b)=>a+b,0)*1024**2;
      report(r.status==='unconfirmed'?(globalThis.studioEnglish?"Unload not confirmed":'Выгрузка не подтверждена'):`VRAM −${gb(freed)} · RAM +${gb(r.freed_ram_bytes)}`,
        `${r.message||''} VRAM: ${gb(used(r.before))} → ${gb(used(r.after))}${globalThis.studioEnglish?". Free RAM: ":". Свободно RAM: "}${gb(r.before?.ram_available_bytes)} → ${gb(r.after?.ram_available_bytes)}. ${r.measurement_note||''}`);
      resolve(r);
    };
    events.addEventListener('job',e=>show(JSON.parse(e.data)));
    events.addEventListener('snapshot',e=>JSON.parse(e.data).jobs.forEach(show));
    events.onerror=()=>report((globalThis.studioEnglish?"Reconnecting…":'Восстанавливаем связь…'));
    window.addEventListener('pagehide',()=>events.close(),{once:true});
  });
}
releaseButton.onclick=async event=>{
  event.preventDefault();event.stopPropagation();
  releaseStatus.textContent=(globalThis.studioEnglish?"Unloading…":'Выгружаем…');releaseStatus.title='';
  try{
    await unloadModels('configured',(text,details=text)=>{releaseStatus.textContent=text;releaseStatus.title=details;});
  }catch(error){releaseStatus.textContent=wrShellSystem(error.message);releaseStatus.title=wrShellSystem(error.message);}
};
// Shared header is present in the initial HTML; retain it during enhancement.
document.body.insertAdjacentHTML('beforeend',`<dialog id="settings-dialog"><form id="settings-form"><div class="section-heading"><div><p class="eyebrow">${globalThis.studioEnglish?"CONNECTION":"ПОДКЛЮЧЕНИЕ"}</p><h2>${globalThis.studioEnglish?"Writer":"Сценарист"}</h2></div><button type="button" id="settings-close" class="icon-button" aria-label="${globalThis.studioEnglish?"Close settings":"Закрыть настройки"}">×</button></div><p class="muted">${globalThis.studioEnglish?"The writer prepares descriptions and prompts; local MiniMax creates video and sound.":"Сценарист готовит описания и промпты; локальный MiniMax создаёт видео и звук."}</p><label>${globalThis.studioEnglish?"Provider":"Провайдер"}<select id="provider"><option value="openai">OpenAI</option><option value="deepseek">DeepSeek</option><option value="openrouter">OpenRouter</option><option value="compatible">${globalThis.studioEnglish?"Compatible API":"Совместимый API"}</option></select></label><label>${globalThis.studioEnglish?"API URL":"URL API"}<input id="base-url" type="url" required placeholder="https://api.openai.com/v1"></label><label>${globalThis.studioEnglish?"Model":"Модель"}<input id="model" required placeholder="${globalThis.studioEnglish?"Provider model name":"Имя модели у провайдера"}"></label><label>${globalThis.studioEnglish?"API key":"Ключ API"}<input id="api-key" type="password" autocomplete="new-password" placeholder="${globalThis.studioEnglish?"Enter key":"Введите ключ"}"></label><p id="key-status" class="muted">${globalThis.studioEnglish?"The key is not saved in browser storage.":"Ключ не сохраняется в хранилище браузера."}</p><button type="submit" class="primary full">${globalThis.studioEnglish?"Save settings":"Сохранить настройки"}</button></form></dialog>`);
function explainError(raw) {
  const text=String(raw||(globalThis.studioEnglish?"Could not complete the action.":'Не удалось выполнить действие.'));
  if(/out of memory|CUDA.*memory|недостаточно.*видеопам/i.test(text))return (globalThis.studioEnglish?"Not enough GPU memory. Choose Quick test or reduce the frame size. If other programs use the GPU, close them and retry this take.":'Не хватает видеопамяти. Выберите «Быстрая проба» или уменьшите кадр. Если другие программы используют видеокарту, завершите их работу и повторите этот дубль.');
  if(/401|unauthorized|invalid.api.key/i.test(text))return (globalThis.studioEnglish?"Writer authorization failed. Open Connections and sign in or check the selected server key.":'Сценарист не принял авторизацию. Откройте «Подключения» и войдите в аккаунт или проверьте ключ выбранного сервера.');
  if(/429|rate.limit|quota/i.test(text))return (globalThis.studioEnglish?"The writer reached its request limit. Wait for the limit to reset or choose another writer in Connections.":'Сценарист достиг лимита запросов. Дождитесь восстановления лимита или выберите другого сценариста в «Подключениях».');
  if(/DLL|ModuleNotFound|No module named|не найден.*Python|CUDA.*driver/i.test(text))return wrShellSystem(text);
  if(/ConnectionRefused|WinError 10061|Failed to fetch|Connection reset|timed? ?out/i.test(text))return (globalThis.studioEnglish?"Connection to the server was interrupted. Check Connections and the current job before retrying. Saved takes remain available.":'Связь с сервером прервалась. Проверьте «Подключения» и состояние текущего задания перед повторным запуском. Сохранённые дубли остаются доступны.');
  if(/В движке отсутствуют узлы|class_type|node_errors/i.test(text))return (globalThis.studioEnglish?"The selected MiniMax does not support the required nodes. Choose a compatible build in Connections or use the full Studio bundle.":'Выбранный MiniMax не поддерживает необходимые узлы. Выберите совместимую сборку в «Подключениях» или используйте полный комплект Studio.');
  if(/Traceback|RuntimeError|AssertionError|Внутренняя ошибка/i.test(text))return (globalThis.studioEnglish?"Could not complete the action. Saved takes remain available. Check the computer in Connections; expand the error details below.":'Не удалось завершить действие. Сохранённые дубли остаются доступны. Проверьте компьютер в «Подключениях»; подробности ошибки можно раскрыть ниже.');
  return wrShellSystem(text);
}
async function api(path, method = 'GET', data, timeout = 30000) {
  const options = { method, cache:'no-store', signal:AbortSignal.timeout(timeout) };
  if (data instanceof FormData) options.body = data;
  else if (data !== undefined) { options.headers = {'Content-Type':'application/json'}; options.body = JSON.stringify(data); }
  let response;
  if(path==='/api/settings'&&method!=='GET')window.studioSettingsInvalidate?.();
  try { response = path==='/api/settings'&&method==='GET'&&window.studioSettingsRead?await window.studioSettingsRead(options.signal):path==='/api/status?view=1'&&method==='GET'&&window.studioViewStatusRead?await window.studioViewStatusRead(options.signal):await fetch(path, options); } catch (error) { throw new Error(error.name === 'TimeoutError' ? (globalThis.studioEnglish?"Server did not respond within 30 seconds. Check the job status before retrying.":'Сервер не ответил за 30 секунд. Проверьте состояние задания перед повтором.') : (globalThis.studioEnglish?"No server connection. Your text remains in this tab.":'Нет связи с сервером. Введённый текст остаётся в этой вкладке.')); }
  let result;
  try { result = await response.json(); } catch { throw new Error(`${globalThis.studioEnglish?"Server returned an invalid response (":"Сервер вернул некорректный ответ ("}${response.status}).`); }
  if (!response.ok) { const error = new Error(typeof result.error === 'string' ? result.error : `${globalThis.studioEnglish?"Server error: ":"Ошибка сервера: "}${response.status}`); error.status = response.status; throw error; }
  return result;
}
$('output-folder-open').onclick=async()=>{const button=$('output-folder-open');if(button.disabled)return;button.disabled=true;try{const gallery=await import('/results-gallery.js');await gallery.openResultsGallery();}catch(e){notify(e.message||(globalThis.studioEnglish?"Could not open the video list.":'Не удалось открыть список видео.'));}finally{button.disabled=false;}};
function notify(message) {
  const friendly=explainError(message);
  $('shell-message').hidden=false;$('shell-message').querySelector('span').textContent=friendly;
  if(($('settings-dialog').open||window.localWriter?.cloudOpen()))$('settings-feedback').textContent=friendly;
}
const message=document.createElement('div');message.id='shell-message';message.hidden=true;message.setAttribute('role','alert');
message.innerHTML=`<span></span><button type="button" aria-label="${globalThis.studioEnglish?"Close message":"Закрыть сообщение"}">×</button>`;
document.querySelector('.studio-nav').after(message);message.querySelector('button').onclick=()=>message.hidden=true;
// A failed engine is independent of the Studio install and the model queue.
// Render the same recovery in the workspace, settings and first-run dialog.
const engineUI=(()=>{
  const t=(ru,en)=>globalThis.studioEnglish?en:ru;
  const cards=[];
  let retrying=false,requestError='',epoch=0,setupEngine=null;
  const set=(node,value)=>{if(node.textContent!==value)node.textContent=value;};
  function describe(engine){
    const d=engine?.diagnostic||{};
    const message=(globalThis.studioEnglish&&(d.title_en||d.message_en||engine?.message_en))||wrShellSystem(d.title||d.message||engine?.message||'');
    const action=(globalThis.studioEnglish&&d.action_en)||wrShellSystem(d.action||'');
    return {message,action,diagnostic:d};
  }
  function summary(d){
    // Copy only typed diagnostic fields. Exclude messages, paths, environment,
    // account names, serial numbers and raw tracebacks even on unknown errors.
    const token=x=>/^[a-zA-Z0-9_.+\-]{1,64}$/.test(String(x??''))?String(x):'—';
    const names=(Array.isArray(d.gpu)?d.gpu:[]).filter(n=>typeof n==='string'&&/^[\w ()+.,\-]{1,96}$/.test(n));
    const details=String(d.error||'').match(/\b(?:cudaGetDeviceCount|cudaError[A-Za-z]{1,48}|0xC0000005)\b/g)||[];
    return ['Studio '+token(state.status.version||state.status.build_version),
      'GPU '+(names.join(', ')||'—'),'NVIDIA driver '+token(d.driver),'CUDA '+token(d.cuda),
      'PyTorch '+token(d.torch),'Code '+token(d.code),
      ...(Number.isInteger(d.cuda_error)?['CUDA error '+d.cuda_error]:[]),...new Set(details)].join('\n');
  }
  function create(prefix,onRetry){
    const host=document.createElement('div');
    host.className='engine-notice';host.hidden=true;
    const progress=document.createElement('section');
    progress.id=prefix+'-engine-progress';progress.className='engine-compatibility';progress.hidden=true;
    progress.innerHTML=`<strong role="status"></strong><progress max="100" aria-label="${t('Подготовка видеодвижка','Video engine setup')}"></progress><small></small>`;
    const box=document.createElement('section');
    host.append(progress,box);
    box.id=prefix+'-engine-error';box.className='engine-recovery';box.hidden=true;
    box.innerHTML=`<div class="engine-reason" role="status"><strong></strong><p></p><small></small></div>
      <div class="engine-actions">
        <button type="button" id="${prefix}-engine-retry" class="primary"></button>
        <button type="button" id="${prefix}-engine-copy">${t('Скопировать диагностику','Copy diagnostics')}</button>
      </div><p class="engine-feedback" role="status"></p>
      <textarea readonly hidden rows="7" aria-label="${t('Диагностика','Diagnostics')}"></textarea>`;
    const [again,copy]=box.querySelectorAll('button');
    const fallback=box.querySelector('textarea'),feedback=box.querySelector('.engine-feedback');
    let current=null,signature='';
    again.onclick=()=>onRetry?onRetry():retry();
    copy.onclick=async()=>{
      const value=summary(current?.diagnostic||{});
      try{
        await navigator.clipboard.writeText(value);
        set(feedback,t('Диагностика скопирована.','Diagnostics copied.'));
      }catch{
        fallback.value=value;fallback.hidden=false;fallback.focus();fallback.select();
        const copied=document.execCommand?.('copy');
        fallback.hidden=!!copied;
        set(feedback,copied?t('Диагностика скопирована.','Diagnostics copied.'):t('Нажмите Ctrl+C, чтобы скопировать.','Press Ctrl+C to copy.'));
      }
    };
    function drawProgress(engine){
      const stage=engine.stage;
      const fallback=stage==='download'?t('Загружаем совместимую версию CUDA для Studio','Downloading a compatible CUDA version for Studio'):
        stage==='testing'||!engine.compatibility?t('Проверяем видеокарту','Checking the GPU'):
        t('Подбираем компоненты Studio для вашей видеокарты','Finding compatible Studio components for your GPU');
      set(progress.querySelector('strong'),describe(engine).message||fallback);
      const bar=progress.querySelector('progress'),metrics=[];
      const number=x=>x.toLocaleString(t('ru-RU','en-US'),{maximumFractionDigits:1});
      const size=x=>x>=1e9?number(x/1e9)+t(' ГБ',' GB'):number(x/1e6)+t(' МБ',' MB');
      if(stage==='download'&&engine.total_bytes>0){
        const done=Math.max(0,Math.min(engine.total_bytes,Number(engine.bytes)||0));
        bar.value=Math.floor(100*done/engine.total_bytes);
        metrics.push(bar.value+'%',size(done)+t(' из ',' of ')+size(engine.total_bytes));
      }else{
        bar.removeAttribute('value');
        if(stage==='download'&&engine.bytes>0)metrics.push(size(engine.bytes));
      }
      if(stage==='download'&&engine.network_speed>0)
        metrics.push(number(engine.network_speed/1e6)+t(' МБ/с',' MB/s'));
      set(progress.querySelector('small'),metrics.join(' · '));
    }
    function render(engine){
      current=engine;
      progress.hidden=!(engine?.status==='starting'&&(engine.compatibility||engine.early));
      box.hidden=engine?.status!=='error';
      host.hidden=progress.hidden&&box.hidden;
      if(!progress.hidden)drawProgress(engine);
      if(box.hidden){signature='';return;}
      const {message,action,diagnostic:d}=describe(engine);
      const key=JSON.stringify([message,action,d,requestError]);
      if(key!==signature){signature=key;fallback.hidden=true;set(feedback,requestError);}
      set(box.querySelector('strong'),message||t('Не удалось запустить видеодвижок','The video engine could not start'));
      set(box.querySelector('.engine-reason p'),action);
      const gpu=Array.isArray(d.gpu)?d.gpu.join(', '):'';
      set(box.querySelector('small'),[gpu&&!message.includes(gpu)&&gpu,
        d.driver&&!message.includes(d.driver)&&t('Драйвер ','Driver ')+d.driver,
        Number.isInteger(d.cuda_error)&&!message.includes(String(d.cuda_error))?t('Ошибка CUDA ','CUDA error ')+d.cuda_error:''
      ].filter(Boolean).join(' · '));
      again.disabled=retrying;
      set(again,engine.early
        ? (retrying?t('Проверяем…','Checking…'):t('Проверить снова','Check again'))
        : (retrying?t('Запускаем…','Starting…'):t('Повторить запуск','Retry start')));
    }
    const card={box:host,render,redraw:()=>render(current)};
    cards.push(card);
    return card;
  }
  const main=create('studio'),settings=create('settings');
  message.after(main.box);
  function update(engine){
    if(engine?.status==='ready')requestError='';
    main.render(engine);settings.render(engine);
  }
  function current(renderer){
    if((!renderer||['offline','idle'].includes(renderer.status))&&['error','starting'].includes(setupEngine?.status))
      return setupEngine;
    return renderer;
  }
  function setup(engine){
    setupEngine=engine;
    if(!retrying)update(current(state.status.renderer));
  }
  async function retry(){
    if(retrying)return;
    retrying=true;requestError='';epoch++;cards.forEach(c=>c.redraw());
    sessionStorage.removeItem('minimax:engine-stopped');
    try{
      const snapshot=await api('/api/setup/automatic/engine','POST',{action:'retry'});
      update(snapshot.engine);
      window.dispatchEvent(new CustomEvent('studio:engine-attempt',{detail:snapshot}));
      return snapshot;
    }catch(e){
      requestError=wrShellSystem(e.message);
      if(cards.every(c=>c.box.hidden))notify(requestError);
      return {error:requestError};
    }finally{retrying=false;epoch++;cards.forEach(c=>c.redraw());}
  }
  return {create,describe,retry,update,current,setup,settings,get epoch(){return epoch;},get retrying(){return retrying;}};
})();
window.studioEngineUI=engineUI;
function controls() {
  const locked=state.busy||(state.pageBusy&&!state.writerSelectionPending)||!state.online;
  $('settings-form').querySelector('[type="submit"]').disabled=locked||!state.settingsLoaded;

  if($('quick-model'))writerControls();
}
async function mutation(action) {
  if(state.busy||(state.pageBusy&&!state.writerSelectionPending)){notify((globalThis.studioEnglish?"Wait for the current action to finish.":'Дождитесь завершения текущего действия.'));return;}
  state.busy=true;controls();
  try{await action();await refreshWriterBadge(true);}catch(error){notify(error.message);}
  finally{state.busy=false;controls();}
}
const engine=document.createElement('section');engine.className='engine-settings';
engine.innerHTML=`<p class="eyebrow">${globalThis.studioEnglish?"LOCAL RENDER":"ЛОКАЛЬНЫЙ РЕНДЕР"}</p><label>${globalThis.studioEnglish?"Engine address":"Адрес движка"}<input id="renderer-url" type="url" required placeholder="http://127.0.0.1:8189"></label><p id="renderer-status" class="muted" role="status">${globalThis.studioEnglish?"Checking status…":"Проверяем состояние…"}</p><p class="muted">${globalThis.studioEnglish?"Studio’s own engine keeps materials within the project. Startup may take time.":"Собственный движок студии хранит материалы внутри проекта. Запуск может занять время."}</p>`;
$('settings-form').querySelector('[type="submit"]').before(engine);
const settingsFeedback=document.createElement('p');settingsFeedback.id='settings-feedback';settingsFeedback.className='settings-feedback';settingsFeedback.setAttribute('role','alert');$('settings-form').append(settingsFeedback);
$('model').required=false;
const advanced=document.createElement('details');advanced.innerHTML=`<summary>${globalThis.studioEnglish?"Advanced settings · API and Studio migration":"Расширенные настройки · API и перенос студии"}</summary><label>${globalThis.studioEnglish?"Request format":"Формат запросов"}<select id="api-style"><option value="chat">Chat Completions</option><option value="responses">Responses</option></select></label><label>${globalThis.studioEnglish?"ComfyUI folder":"Папка ComfyUI"}<input id="comfy-path" required value="../ComfyUI" placeholder="../ComfyUI" spellcheck="false"></label><label>${globalThis.studioEnglish?"Python for MiniMax":"Python для MiniMax"}<input id="python-path" required value="../python_embeded/python.exe" placeholder="../python_embeded/python.exe" spellcheck="false"></label><p class="muted">${globalThis.studioEnglish?"Relative paths start from the MiniMax Studio folder. After moving, specify existing ComfyUI and Python locations. Saving settings does not start the engine.":"Относительные пути считаются от папки «Минимакс студия». После переноса укажите расположение существующих ComfyUI и Python. Сохранение настроек не запускает движок."}</p>`;$('key-status').after(advanced);
const imageConsent=document.createElement('label');imageConsent.className='check-inline';imageConsent.id='writer-image-consent';
imageConsent.innerHTML=`<input id="allow-cloud-images" type="checkbox"><span><span>${globalThis.studioEnglish?"Allow sending images to the selected writer provider":"Разрешить отправку изображений выбранному поставщику сценариста"}</span><small>${globalThis.studioEnglish?"Without permission, the writer can work with text. Enable permission to analyze references and frames through this API. Video generation from a ready prompt remains available.":"Без разрешения сценарист сможет работать с текстом. Для анализа референсов и кадров через этот API включите разрешение. Генерация видео по готовому промпту доступна."}</small></span>`;$('key-status').before(imageConsent);
let consentRecipient=null,consentSaved=false;
const recipient=()=>JSON.stringify([$('provider').value,$('provider').value==='chatgpt'?'chatgpt':$('base-url').value.trim()]);
function refreshConsentVisibility(){
  const provider=$('provider').value;let loopback=false;
  if(provider==='compatible')try{const host=new URL($('base-url').value.trim()).hostname.toLowerCase().replace(/^\[|\]$/g,'');loopback=host==='localhost'||host==='::1'||/^127(?:\.\d{1,3}){3}$/.test(host);}catch{}
  imageConsent.hidden=!['openai','deepseek','openrouter','compatible'].includes(provider)||loopback;
}
function updateConsentRecipient(){if(consentRecipient!==null)$('allow-cloud-images').checked=recipient()===consentRecipient&&consentSaved;refreshConsentVisibility();}
$('base-url').addEventListener('input',updateConsentRecipient);$('provider').addEventListener('change',updateConsentRecipient);
$('settings-open').onclick=async()=>{state.settingsLoaded=false;if(!window.localWriter?.cloudOpen())$('settings-dialog').showModal();$('settings-form').querySelector('[type="submit"]').disabled=true;try{const settings=await api('/api/settings');$('comfy-path').value=settings.comfy_path||'../ComfyUI';$('python-path').value=settings.python_path||'../python_embeded/python.exe';$('api-style').value=settings.api_style||'chat';$('provider').value=settings.provider||'compatible';$('base-url').value=settings.base_url||'';consentRecipient=recipient();consentSaved=settings.allow_cloud_images===true;$('allow-cloud-images').checked=consentSaved;$('model').value=settings.model||'';$('renderer-url').value=settings.renderer_url||'http://127.0.0.1:8189';$('api-key').value='';$('key-status').textContent=settings.has_api_key?(globalThis.studioEnglish?"Studio stores the key on this computer separately from projects. Leave blank to keep it.":'Studio хранит ключ на этом компьютере отдельно от проектов. Оставьте поле пустым, чтобы использовать его.'):(globalThis.studioEnglish?"Studio stores the key on this computer separately from projects.":'Studio хранит ключ на этом компьютере отдельно от проектов.');state.settingsLoaded=true;controls();}catch(error){notify(error.message);} };
$('settings-close').onclick=()=>{$('api-key').value='';$('settings-dialog').close();window.localWriter?.close();};
$('settings-dialog').addEventListener('close',()=>{$('api-key').value='';$('settings-feedback').textContent='';});
$('provider').onchange=()=>{const urls={openai:'https://api.openai.com/v1',deepseek:'https://api.deepseek.com/v1',openrouter:'https://openrouter.ai/api/v1'};if(urls[$('provider').value])$('base-url').value=urls[$('provider').value];};
$('settings-form').onsubmit=e=>{e.preventDefault();mutation(async()=>{const body={comfy_path:$('comfy-path').value.trim(),python_path:$('python-path').value.trim(),api_style:$('api-style').value,provider:$('provider').value,base_url:$('base-url').value.trim(),model:$('model').value.trim(),allow_cloud_images:$('allow-cloud-images').checked,renderer_url:$('renderer-url').value.trim()};if($('api-key').value)body.api_key=$('api-key').value;await api('/api/settings','PUT',body);$('api-key').value='';$('settings-dialog').close();window.localWriter?.close();});};

// OpenRouter model discovery uses only the entered or OpenRouter's saved key.
const routerPanel=document.createElement('section');routerPanel.id='openrouter-panel';routerPanel.className='openrouter-settings';routerPanel.hidden=true;
routerPanel.innerHTML=`<p class="muted">${globalThis.studioEnglish?"Enter an OpenRouter API key and load available models. Costs depend on the selected model and OpenRouter terms.":"Введите API-ключ OpenRouter и загрузите доступные модели. Стоимость зависит от выбранной модели и условий OpenRouter."}</p><button type="button" id="or-load">${globalThis.studioEnglish?"Load models":"Загрузить модели"}</button><p id="or-status" role="status" aria-live="polite"></p><div id="or-results" hidden><label>${globalThis.studioEnglish?"Search models":"Поиск модели"}<input type="search" id="or-search" placeholder="${globalThis.studioEnglish?"For example, qwen 27b":"Например, qwen 27b"}" autocomplete="off"></label><button type="button" id="or-clear">${globalThis.studioEnglish?"Clear search":"Очистить поиск"}</button><p id="or-count" class="muted"></p><label>${globalThis.studioEnglish?"Model":"Модель"}<select id="or-model" size="8" aria-label="${globalThis.studioEnglish?"OpenRouter model":"Модель OpenRouter"}"></select></label><p id="or-selected" class="muted"></p></div>`;
$('api-key').closest('label').after(routerPanel);
let routerModels=[],routerSelected='',routerOriginalProvider='',routerOriginalModel='',routerHasKey=false,routerOriginalHasKey=false,routerPreviousProvider='',routerEpoch=0,routerLoadedAt=0,routerDebounce=null,routerTimer=null,routerCompatible=null;
const routerVisible=()=>$('provider').value==='openrouter'&&($('settings-dialog').open||window.localWriter?.cloudOpen())&&!document.hidden;
function scheduleRouterRefresh(){clearTimeout(routerTimer);if(routerVisible())routerTimer=setTimeout(()=>{if(routerVisible())loadRouterModels();},15*60*1000);}
function renderRouterModels(){
 const terms=$('or-search').value.toLocaleLowerCase().trim().split(/\s+/).filter(Boolean);
 const filtered=routerModels.filter(m=>{const text=[m.name,m.id,m.developer].join(' ').toLocaleLowerCase();return terms.every(term=>text.includes(term));});
 const select=$('or-model');select.replaceChildren();
 for(const [title,vision] of [[(globalThis.studioEnglish?"Image support confirmed":'С поддержкой изображений'),true],[(globalThis.studioEnglish?"Image support not confirmed":'Поддержка изображений не подтверждена'),false]]){
  const group=document.createElement('optgroup');group.label=title;
  for(const model of filtered.filter(m=>(m.vision===true)===vision)){const option=document.createElement('option');option.value=model.id;option.textContent=(model.name||model.id)+(model.name&&model.name!==model.id?' · '+model.id:'');group.append(option);}
  if(group.children.length)select.append(group);
 }
 if(filtered.some(m=>m.id===routerSelected))select.value=routerSelected;else select.selectedIndex=-1;
 $('or-count').textContent=filtered.length?`${globalThis.studioEnglish?"Models found: ":"Найдено моделей: "}${filtered.length}`:(globalThis.studioEnglish?"No models found. Change or clear the search.":'Модели не найдены. Измените запрос или очистите поиск.');
 $('or-selected').textContent=routerSelected?(globalThis.studioEnglish?"Selected model: ":'Выбрана модель: ')+routerSelected+(routerLoadedAt&&!routerModels.some(m=>m.id===routerSelected)?(globalThis.studioEnglish?" · no longer in the loaded list. You may keep this selection or choose another.":' · её больше нет в загруженном списке. Вы можете сохранить прежний выбор или выбрать другую.'):''):(globalThis.studioEnglish?"Choose a model from the list.":'Выберите модель из списка.');
}
$('or-search').oninput=renderRouterModels;
$('or-clear').onclick=()=>{$('or-search').value='';renderRouterModels();$('or-search').focus();};
$('or-model').onchange=()=>{routerSelected=$('or-model').value;$('model').value=routerSelected;renderRouterModels();};
async function loadRouterModels(){
 if(!routerVisible()||(!$('api-key').value&&!routerHasKey))return;
 const epoch=++routerEpoch,button=$('or-load');button.disabled=true;$('or-status').textContent=(globalThis.studioEnglish?"Loading models…":'Загружаем список моделей…');
 try{const result=await api('/api/openrouter/models','POST',{api_key:$('api-key').value});if(epoch!==routerEpoch)return;routerModels=Array.isArray(result.models)?result.models:[];routerLoadedAt=Date.now();$('or-results').hidden=false;renderRouterModels();$('or-status').textContent=routerModels.length?(globalThis.studioEnglish?"List updated. Choose a model and save settings.":'Список обновлён. Выберите модель и сохраните настройки.'):(globalThis.studioEnglish?"The list is empty. Check model access in OpenRouter and retry.":'Список пуст. Проверьте доступные модели в OpenRouter и повторите.');button.textContent=(globalThis.studioEnglish?"Refresh list":'Обновить список');}
 catch(error){if(epoch!==routerEpoch)return;$('or-status').textContent=(routerModels.length?(globalThis.studioEnglish?"Could not refresh the list; showing previous results. ":'Не удалось обновить список; показаны предыдущие результаты. '):'')+(error.status===401?(globalThis.studioEnglish?"OpenRouter rejected the key. Check it and retry.":'Ключ OpenRouter не принят. Проверьте ключ и повторите.'):error.message)+(globalThis.studioEnglish?" Try again.":' Попробуйте снова.');}
 finally{if(epoch===routerEpoch){button.disabled=false;scheduleRouterRefresh();}}
}
$('or-load').onclick=loadRouterModels;
$('api-key').addEventListener('input',()=>{if($('provider').value==='openrouter'){routerEpoch++;routerModels=[];routerLoadedAt=0;$('or-load').disabled=false;$('or-results').hidden=true;$('or-status').textContent=(globalThis.studioEnglish?"The model list will load after you enter the key.":'После ввода ключа загрузим список моделей.');clearTimeout(routerDebounce);if($('api-key').value.trim())routerDebounce=setTimeout(loadRouterModels,900);}});
document.addEventListener('visibilitychange',()=>{if(routerVisible()){if(!routerLoadedAt||Date.now()-routerLoadedAt>=15*60*1000)loadRouterModels();else scheduleRouterRefresh();}else clearTimeout(routerTimer);});
document.addEventListener('studio:cloud-hidden',()=>{clearTimeout(routerTimer);clearTimeout(routerDebounce);routerEpoch++;$('or-load').disabled=false;});
document.addEventListener('close',event=>{if(['settings-dialog','local-writer-dialog'].includes(event.target.id)){clearTimeout(routerTimer);clearTimeout(routerDebounce);routerEpoch++;$('or-load').disabled=false;}},true);

// Official Codex login lives in a separate, project-local app-server.
const chatgptOption=document.createElement('option');chatgptOption.value='chatgpt';chatgptOption.textContent=(globalThis.studioEnglish?"ChatGPT / Codex · sign in via browser":'ChatGPT / Codex · вход через браузер');$('provider').prepend(chatgptOption);
const chatgptPanel=document.createElement('section');chatgptPanel.id='chatgpt-panel';chatgptPanel.className='engine-settings';chatgptPanel.hidden=true;
chatgptPanel.innerHTML=`<p class="eyebrow">${globalThis.studioEnglish?"CHATGPT ACCOUNT":"АККАУНТ CHATGPT"}</p><p class="muted">${globalThis.studioEnglish?"Subscription sign-in through Codex uses your account limits. No API key is needed; Studio authorization is stored separately.":"Вход по подписке через Codex. Используются лимиты вашего аккаунта. API-ключ не нужен; авторизация студии хранится отдельно."}</p><p id="chatgpt-account" role="status">${globalThis.studioEnglish?"Checking connection…":"Проверяем подключение…"}</p><div class="button-row"><button type="button" id="chatgpt-login">${globalThis.studioEnglish?"Sign in via browser":"Войти через браузер"}</button><button type="button" id="chatgpt-device">${globalThis.studioEnglish?"Sign in with code":"Войти по коду"}</button><button type="button" id="chatgpt-refresh">${globalThis.studioEnglish?"Refresh":"Обновить"}</button><button type="button" id="chatgpt-logout" hidden>${globalThis.studioEnglish?"Sign out":"Выйти"}</button></div><div id="chatgpt-pending" hidden><a id="chatgpt-url" target="_blank" rel="noopener noreferrer">${globalThis.studioEnglish?"Open sign-in page ↗":"Открыть страницу входа ↗"}</a><p id="chatgpt-code"></p><button type="button" id="chatgpt-cancel">${globalThis.studioEnglish?"Cancel sign-in":"Отменить вход"}</button></div><label>${globalThis.studioEnglish?"ChatGPT model":"Модель ChatGPT"}<select id="chatgpt-model"><option value="">${globalThis.studioEnglish?"Load models":"Загрузите список моделей"}</option></select></label><p class="muted">${globalThis.studioEnglish?"Codex supplies this list; actual access depends on your account. After choosing, click Save settings.":"Список предоставляет Codex; фактический доступ зависит от аккаунта. После выбора нажмите «Сохранить настройки»."}</p>`;
$('provider').closest('label').after(chatgptPanel);
$('chatgpt-login').textContent=(globalThis.studioEnglish?"Sign in using your usual browser":'Войти в обычном браузере');
$('chatgpt-url').textContent=(globalThis.studioEnglish?"Open sign-in in your usual browser ↗":'Открыть вход в обычном браузере ↗');
$('chatgpt-url').onclick=async e=>{e.preventDefault();try{await api('/api/chatgpt/open-browser','POST',{});}catch(error){notify(error.message);}};
const copyLogin=document.createElement('button');copyLogin.type='button';copyLogin.textContent=(globalThis.studioEnglish?"Copy link":'Скопировать ссылку');$('chatgpt-url').after(copyLogin);
copyLogin.onclick=async()=>{try{const link=$('chatgpt-url').getAttribute('href');if(!link)throw new Error((globalThis.studioEnglish?"Start sign-in first.":'Сначала начните вход.'));await navigator.clipboard.writeText(link);$('chatgpt-code').textContent=(globalThis.studioEnglish?"Link copied. Paste it into the browser where you sign in to ChatGPT.":'Ссылка скопирована. Вставьте её в обычный браузер, где вы входили в ChatGPT.');}catch(error){notify(error.message);}};
const browserHint=document.createElement('p');browserHint.className='muted';browserHint.textContent=(globalThis.studioEnglish?"Sign-in opens in your default Windows browser using your usual profile. You do not need to copy your profile or sign in to Google. A device code is an optional alternative.":'Вход откроется в браузере Windows по умолчанию, с вашим обычным профилем. Копировать профиль или входить в Google для этого не нужно. Код устройства — необязательный запасной вариант.');$('chatgpt-account').before(browserHint);
let chatgptAwaitingLogin=false;
let chatgptTimer=null,chatgptRefreshing=false,chatgptSavedModel='';
let chatgptModels=[],chatgptSavedEffort='low';
const effortLabel=document.createElement('label');effortLabel.textContent=(globalThis.studioEnglish?"Reasoning · depth":'Reasoning · глубина рассуждения');
const effortSelect=document.createElement('select');effortSelect.id='chatgpt-effort';effortLabel.append(effortSelect);$('chatgpt-model').closest('label').after(effortLabel);
const effortHint=document.createElement('p');effortHint.className='muted';effortHint.textContent=(globalThis.studioEnglish?"Low uses less reasoning; higher levels may take longer and use more of your limit. The selected level is sent explicitly. Actual usage also depends on task size.":'Low — меньше рассуждений; высокие уровни могут увеличивать время и расход лимита. Выбранный уровень передаётся явно. Точный расход зависит и от объёма задачи.');effortLabel.after(effortHint);
function renderEfforts(preferred='low',preserveMissing=false){
  const model=chatgptModels.find(m=>m.id===$('chatgpt-model').value);const levels=model?.efforts||[];effortSelect.replaceChildren();
  for(const level of levels){const option=document.createElement('option');option.value=level.id;option.textContent=level.id;option.title=level.description||'';effortSelect.append(option);}
  if(levels.some(e=>e.id===preferred))effortSelect.value=preferred;
  else if(preserveMissing&&preferred){const option=document.createElement('option');option.value=preferred;option.textContent=preferred+(globalThis.studioEnglish?" · not in list":' · нет в списке');option.disabled=true;option.selected=true;effortSelect.prepend(option);}
  else effortSelect.value=levels.some(e=>e.id==='low')?'low':model?.default_effort||levels[0]?.id||'';
  if(!levels.length&&!effortSelect.options.length){const option=document.createElement('option');option.value='';option.textContent=(globalThis.studioEnglish?"Could not load levels — click Refresh":'Не удалось получить уровни — нажмите «Обновить»');effortSelect.append(option);}
}
$('chatgpt-model').onchange=()=>renderEfforts(effortSelect.value||'low');
function chatgptMode(){
  const enabled=$('provider').value==='chatgpt', router=$('provider').value==='openrouter';chatgptPanel.hidden=!enabled;routerPanel.hidden=!router;
  const managed=enabled||!$('provider').value||$('provider').value==='builtin';
  refreshConsentVisibility();
  for(const id of ['base-url','model','api-key','api-style']){const input=$(id);input.closest('label').hidden=managed||(router&&id!=='api-key');input.disabled=managed||(router&&id!=='api-key');}
  $('key-status').hidden=managed;
  if(!enabled){stopChatgptRefresh();chatgptAwaitingLogin=false;}
}
const codexInterval=15*60*1000;
let codexEpoch=0,codexCheckedAt=0;
const codexVisible=()=>$('provider').value==='chatgpt'&&!document.hidden&&($('settings-dialog').open||window.localWriter?.cloudOpen());
function stopChatgptRefresh(){
  if(chatgptRefreshing)codexCheckedAt=0;
  ++codexEpoch;chatgptRefreshing=false;clearTimeout(chatgptTimer);chatgptTimer=null;
}
function scheduleChatgptRefresh(){
  clearTimeout(chatgptTimer);
  if(!codexVisible()||chatgptRefreshing)return;
  const delay=chatgptAwaitingLogin?3000:Math.max(0,codexCheckedAt+codexInterval-Date.now());
  chatgptTimer=setTimeout(()=>refreshChatgpt(!chatgptAwaitingLogin),delay);
}
document.addEventListener('studio:cloud-hidden',stopChatgptRefresh);
document.addEventListener('visibilitychange',()=>{
  if(!codexVisible())stopChatgptRefresh();
  else if(chatgptAwaitingLogin)refreshChatgpt();
  else scheduleChatgptRefresh();
});
async function refreshChatgpt(withModels=false,forceModels=false){
  if(chatgptRefreshing||!codexVisible())return;
  const epoch=codexEpoch,current=()=>epoch===codexEpoch&&codexVisible();
  chatgptRefreshing=true;let loginPending=false;
  try{
    const result=await api('/api/chatgpt/status','POST',forceModels?{refresh:true}:{});
    if(!current())return;
    loginPending=!!result.login_pending;withModels=withModels||(chatgptAwaitingLogin&&!loginPending&&result.signed_in);chatgptAwaitingLogin=loginPending;
    $('chatgpt-account').textContent=result.signed_in?`${globalThis.studioEnglish?"Connected: ":"Подключён: "}${result.email||'ChatGPT'}${result.plan?' · '+result.plan:''}`:result.login_pending?(globalThis.studioEnglish?"Waiting for confirmation in the browser…":'Ожидаем подтверждения в браузере…'):result.login_result?.success===false?(globalThis.studioEnglish?"Sign-in did not complete. Retry or use a device code.":'Вход не завершён. Повторите вход или попробуйте код устройства.'):(globalThis.studioEnglish?"Account not connected yet":'Аккаунт ещё не подключён');
    if(result.client_version)$('chatgpt-account').textContent+=' · Codex '+result.client_version;
    $('chatgpt-logout').hidden=!result.signed_in;
    $('chatgpt-login').disabled=result.signed_in||result.login_pending;
    $('chatgpt-device').disabled=result.signed_in||result.login_pending;
    $('chatgpt-login').hidden=!!result.signed_in;
    $('chatgpt-device').hidden=!!result.signed_in;
    browserHint.hidden=!!result.signed_in;
    if(result.login_pending&&result.login){const link=new URL(result.login.url);if(link.protocol==='https:'&&['auth.openai.com','chatgpt.com','auth0.openai.com'].includes(link.hostname)){$('chatgpt-url').href=link.href;$('chatgpt-code').textContent=result.login.code?(globalThis.studioEnglish?"One-time code: ":'Одноразовый код: ')+result.login.code:(globalThis.studioEnglish?"Open the link and confirm sign-in on the OpenAI website.":'Откройте ссылку и подтвердите вход на сайте OpenAI.');$('chatgpt-pending').hidden=false;}}
    if(!result.login_pending){$('chatgpt-pending').hidden=true;$('chatgpt-url').removeAttribute('href');$('chatgpt-code').textContent='';}
    if(!result.signed_in){
      chatgptModels=[];$('chatgpt-model').replaceChildren();effortSelect.replaceChildren();
    }
    if(withModels&&result.signed_in){
      const listing=await api('/api/chatgpt/models','POST',forceModels?{refresh:true}:{});
      if(!current())return;
      const selected=$('chatgpt-model').value||chatgptSavedModel;
      const preferredEffort=effortSelect.value||chatgptSavedEffort;
      chatgptModels=listing.models;$('chatgpt-model').replaceChildren();
      for(const model of listing.models){const option=document.createElement('option');option.value=model.id;option.textContent=model.name;$('chatgpt-model').append(option);}
      if([...$('chatgpt-model').options].some(o=>o.value===selected))$('chatgpt-model').value=selected;
      else if(selected){const missing=document.createElement('option');missing.value=selected;missing.textContent=selected+(globalThis.studioEnglish?" · no longer offered":' · больше не предлагается');missing.disabled=true;missing.selected=true;$('chatgpt-model').prepend(missing);}
      else $('chatgpt-model').value=(listing.models.find(m=>m.default)||listing.models[0])?.id||'';
      renderEfforts(preferredEffort,!!selected);
    }
  }catch(error){if(current())$('chatgpt-account').textContent=wrShellSystem(error.message);}
  finally{if(epoch===codexEpoch){chatgptRefreshing=false;codexCheckedAt=Date.now();scheduleChatgptRefresh();}}
}
const oldSettingsOpen=$('settings-open').onclick;
$('settings-open').onclick=async()=>{await oldSettingsOpen();if(!state.settingsLoaded)return;try{const settings=await api('/api/settings');routerOriginalProvider=settings.provider||'';routerPreviousProvider=routerOriginalProvider;routerCompatible=routerOriginalProvider==='compatible'?{base:settings.base_url||'',model:settings.model||''}:null;routerOriginalModel=settings.model||'';routerOriginalHasKey=!!settings.has_api_key;routerHasKey=!!settings.has_openrouter_key||(settings.provider==='openrouter'&&!!settings.has_api_key);routerModels=[];routerSelected=routerOriginalProvider==='openrouter'?routerOriginalModel:'';$('or-results').hidden=true;$('or-search').value='';$('or-status').textContent=routerSelected?(globalThis.studioEnglish?"Saved model: ":'Сохранённая модель: ')+routerSelected:'';chatgptSavedModel=settings.codex_model||'';chatgptSavedEffort=settings.codex_effort||'low';effortSelect.replaceChildren();$('chatgpt-model').replaceChildren();chatgptMode();if(settings.provider==='openrouter'&&routerHasKey)loadRouterModels();if(settings.provider==='chatgpt')await refreshChatgpt(true);}catch(error){notify(error.message);}};
const oldProviderChange=$('provider').onchange;
$('provider').onchange=()=>{const next=$('provider').value,previous=routerPreviousProvider;if(next!==previous){if(previous==='compatible'&&next==='openrouter')routerCompatible={base:$('base-url').value,model:$('model').value};$('api-key').value='';routerPreviousProvider=next;$('key-status').textContent=next===routerOriginalProvider&&routerOriginalHasKey?(globalThis.studioEnglish?"Studio stores this provider key on this computer separately from projects. Leave blank to use it.":'Studio хранит ключ этого поставщика на этом компьютере отдельно от проектов. Оставьте поле пустым, чтобы использовать его.'):(globalThis.studioEnglish?"Studio stores the key on this computer separately from projects.":'Studio хранит ключ на этом компьютере отдельно от проектов.');if(next==='openrouter'){$('model').value=routerOriginalProvider==='openrouter'?routerOriginalModel:'';routerSelected=$('model').value;routerModels=[];$('or-results').hidden=true;$('or-status').textContent=routerSelected?(globalThis.studioEnglish?"Saved model: ":'Сохранённая модель: ')+routerSelected:'';}}oldProviderChange();if(previous==='openrouter'&&next==='compatible'){$('base-url').value=routerCompatible?.base||'';$('model').value=routerCompatible?.model||'';}updateConsentRecipient();chatgptMode();if(next==='openrouter'&&routerHasKey){$('key-status').textContent=(globalThis.studioEnglish?"The OpenRouter key is stored on this computer. Leave blank to use it.":'Ключ OpenRouter сохранён на этом компьютере. Оставьте поле пустым, чтобы использовать его.');loadRouterModels();}else if(next!=='openrouter'){routerEpoch++;clearTimeout(routerTimer);clearTimeout(routerDebounce);}$('or-load').disabled=false;if(next==='chatgpt')refreshChatgpt(true);};
$('settings-dialog').addEventListener('close',stopChatgptRefresh);
async function loginChatgpt(kind){
  for(const id of ['chatgpt-login','chatgpt-device'])$(id).disabled=true;
  try{
    const result=await api('/api/chatgpt/login','POST',{kind});
    if(result.browser_error)notify(result.browser_error);
    const url=new URL(result.url);if(url.protocol!=='https:'||!['auth.openai.com','chatgpt.com','auth0.openai.com'].includes(url.hostname))throw new Error((globalThis.studioEnglish?"Unexpected sign-in address.":'Неожиданный адрес входа.'));
    $('chatgpt-url').href=result.url;$('chatgpt-code').textContent=result.code?(globalThis.studioEnglish?"One-time code: ":'Одноразовый код: ')+result.code:(globalThis.studioEnglish?"Open the link above and confirm sign-in. Enter your password only on the OpenAI website.":'Откройте ссылку выше и подтвердите вход. Пароль вводится только на странице OpenAI.');$('chatgpt-pending').hidden=false;
    chatgptAwaitingLogin=true;await refreshChatgpt();
  }catch(error){notify(error.message);$('chatgpt-login').disabled=false;$('chatgpt-device').disabled=false;}
}
$('chatgpt-login').onclick=()=>loginChatgpt('browser');$('chatgpt-device').onclick=()=>loginChatgpt('device');
$('chatgpt-refresh').onclick=()=>refreshChatgpt(true,true);
$('chatgpt-cancel').onclick=async()=>{try{await api('/api/chatgpt/cancel-login','POST',{});await refreshChatgpt();}catch(error){notify(error.message);}};
$('chatgpt-logout').onclick=async()=>{try{await api('/api/chatgpt/logout','POST',{});await refreshChatgpt();}catch(error){notify(error.message);}};
const oldSettingsSubmit=$('settings-form').onsubmit;
$('settings-form').onsubmit=e=>{
  if(!$('provider').value){e.preventDefault();$('provider').focus();return;}
  if($('provider').value==='openrouter'&&!$('model').value.trim()){e.preventDefault();$('or-status').textContent=(globalThis.studioEnglish?"Load the list and select an OpenRouter model.":'Загрузите список и выберите модель OpenRouter.');return;}
  if($('provider').value!=='chatgpt')return oldSettingsSubmit(e);
  e.preventDefault();
  mutation(async()=>{
    if(!$('chatgpt-model').value||$('chatgpt-model').selectedOptions[0]?.disabled)throw new Error((globalThis.studioEnglish?"Choose an available ChatGPT model.":'Выберите доступную модель ChatGPT.'));
    if(!effortSelect.value||effortSelect.selectedOptions[0]?.disabled)throw new Error((globalThis.studioEnglish?"Choose an available reasoning level.":'Выберите доступный уровень рассуждения.'));
    await api('/api/settings','PUT',{provider:'chatgpt',codex_model:$('chatgpt-model').value,codex_effort:effortSelect.value,comfy_path:$('comfy-path').value.trim(),python_path:$('python-path').value.trim(),renderer_url:$('renderer-url').value.trim()});
    $('api-key').value='';$('settings-dialog').close();window.localWriter?.close();
  });
};

// Independent inline dropdowns: selection saves immediately, without a modal.
const writerBadge=$('writer-inline')||document.createElement('div');writerBadge.id='writer-inline';writerBadge.setAttribute('role','group');writerBadge.setAttribute('aria-label',(globalThis.studioEnglish?"Quick writer selection":'Быстрый выбор сценариста'));
if(!$('quick-model'))writerBadge.innerHTML=`<span id="writer-caption">${globalThis.studioEnglish?"Writer":"Сценарист"}</span><select id="quick-model" aria-label="${globalThis.studioEnglish?"Writer model":"Модель сценариста"}" aria-describedby="writer-saving" disabled><option>${globalThis.studioEnglish?"Connecting…":"Подключение…"}</option></select><select id="quick-effort" aria-label="${globalThis.studioEnglish?"Writer reasoning":"Мышление сценариста"}" aria-describedby="writer-saving" disabled><option>low</option></select><button id="writer-stop" type="button" hidden>${globalThis.studioEnglish?"Stop":"Остановить"}</button><span id="writer-saving" role="status"></span>`;
document.querySelector('.top-actions').prepend(writerBadge);
let writerBadgeRefresh=0,writerBadgeBusy=false,writerSaving=false,writerSaveEpoch=0,quickModels=[],writerSettings=null,writerBadgeError='',writerVerified=false,writerRedrawPending=false;
// Only display metadata is cached, never API keys, account details or paths.
function cacheWriter(){try{const {provider,model,codex_model,codex_effort,writer_catalog_version}=writerSettings;sessionStorage.setItem('minimax:header-writer',JSON.stringify({settings:{provider,model,codex_model,codex_effort,writer_catalog_version},models:quickModels}));}catch{}}
try{const saved=JSON.parse(sessionStorage.getItem('minimax:header-writer'));if(saved?.settings&&Array.isArray(saved.models)){writerSettings=saved.settings;quickModels=saved.models;showWriterSettings();}}catch{}
function writerControls(){
  const job=(state.status.jobs||[]).find(j=>activeStatuses.includes(j.status));
  const reason=writerSaving?(globalThis.studioEnglish?"Saving selection…":'Сохраняю выбор…'):!state.checked?(writerSettings?'':(globalThis.studioEnglish?"Connecting to Studio…":'Подключение к Studio…')):!state.online?(globalThis.studioEnglish?"No connection to Studio":'Нет связи со студией'):state.pageBusy?(globalThis.studioEnglish?"Action in progress…":'Выполняется действие…'):state.busy?(globalThis.studioEnglish?"Saving changes…":'Сохраняю изменения…'):writerBadgeError||(!writerVerified?(writerSettings?'':(globalThis.studioEnglish?"Loading models…":'Загружаю список моделей…')):writerSettings.provider!=='chatgpt'?(globalThis.studioEnglish?"Select and configure with the Writer button":'Выбор и настройки — кнопка «Сценарист»'):!quickModels.length?(globalThis.studioEnglish?"Open Writer to load models.":'Откройте «Сценарист», чтобы загрузить список моделей.'):'');
  const locked=!!reason||!state.checked||!writerVerified;
  $('quick-model').disabled=locked;
  $('quick-effort').disabled=locked||!$('quick-effort').value;
  $('writer-saving').textContent=writerSettings?.provider==='builtin'?'':reason;
  $('quick-model').title=reason||(globalThis.studioEnglish?"Choose writer model":'Выбрать модель сценариста');
  $('quick-effort').title=reason||(globalThis.studioEnglish?"Choose reasoning level":'Выбрать уровень мышления');
  $('writer-stop').hidden=!job||!job.owned;
  $('writer-stop').disabled=!state.online||job?.status==='cancelling';
}
$('writer-stop').onclick=async()=>{
  const job=(state.status.jobs||[]).find(j=>j.owned&&activeStatuses.includes(j.status));
  if(!job)return;
  $('writer-stop').disabled=true;
  try{await api('/api/jobs/'+job.id+'/cancel','POST',{});job.status='cancelling';writerControls();}
  catch(error){notify(error.message);writerControls();}
};
function quickEfforts(preferred,preserveMissing=false){
  const m=quickModels.find(m=>m.id===$('quick-model').value);$('quick-effort').replaceChildren();
  for(const e of m?.efforts||[]){const o=document.createElement('option');o.value=e.id;o.textContent=e.id;o.title=e.description||'';$('quick-effort').append(o);}
  const valid=[...$('quick-effort').options].map(o=>o.value);if(preserveMissing&&preferred&&!valid.includes(preferred)){const o=document.createElement('option');o.value=preferred;o.textContent=quickModels.length?preferred+(globalThis.studioEnglish?" · not in list":' · нет в списке'):preferred;o.disabled=true;$('quick-effort').prepend(o);$('quick-effort').value=preferred;}else $('quick-effort').value=valid.includes(preferred)?preferred:valid.includes('low')?'low':m?.default_effort||valid[0]||'';
}
function showWriterSettings(){
  const s=writerSettings;if(!s)return;
  $('quick-model').hidden=s.provider!=='chatgpt';$('quick-effort').hidden=s.provider!=='chatgpt';$('quick-model').replaceChildren();
  if(s.provider==='chatgpt'){
    for(const m of quickModels){const o=document.createElement('option');o.value=m.id;o.textContent=m.name;$('quick-model').append(o);}
    if(!quickModels.some(m=>m.id===s.codex_model)){const o=document.createElement('option');o.value=s.codex_model||'';o.textContent=s.codex_model||(globalThis.studioEnglish?"Choose a model":'Выберите модель');o.disabled=true;$('quick-model').prepend(o);}
    $('quick-model').value=s.codex_model||'';quickEfforts(s.codex_effort||'low',true);
  }else{const o=document.createElement('option');o.textContent=(s.model||s.provider)+' · API';$('quick-model').append(o);}
  $('quick-model').title=s.provider==='chatgpt'?(s.codex_model||(globalThis.studioEnglish?"Choose a model":'Выберите модель')):(s.model||s.provider);
  writerControls();
}
async function refreshWriterBadge(force=false){
  writerControls();
  if(writerBadgeBusy||writerSaving||(!force&&(Date.now()-writerBadgeRefresh<5000||writerBadge.contains(document.activeElement))))return;
  writerBadgeBusy=true;writerBadgeRefresh=Date.now();const saveEpoch=writerSaveEpoch;
  try{const s=await api('/api/settings');
    if(writerSaving||saveEpoch!==writerSaveEpoch)return;
    const models=s.provider==='chatgpt'&&Array.isArray(s.cached_writer_models)?s.cached_writer_models:[];
    const modelsChanged=JSON.stringify(models)!==JSON.stringify(quickModels);
    quickModels=models;
    writerBadgeError='';const changed=modelsChanged||!writerVerified||!writerSettings||['provider','model','codex_model','codex_effort','writer_catalog_version'].some(k=>s[k]!==writerSettings[k]);writerSettings=s;writerVerified=true;cacheWriter();if(changed||force||writerRedrawPending){if(writerBadge.contains(document.activeElement))writerRedrawPending=true;else{writerRedrawPending=false;showWriterSettings();}}
  }catch(error){writerBadgeError=error.message||(globalThis.studioEnglish?"Could not load models. Check the connection.":'Не удалось загрузить модели. Проверьте подключение.');}
  finally{writerBadgeBusy=false;writerControls();}
}
async function saveInlineWriter(){
  if(writerSaving)return;writerSaving=true;writerSaveEpoch++;writerControls();$('writer-saving').textContent=(globalThis.studioEnglish?"Saving…":'Сохраняю…');
  try{if(!$('quick-model').value||$('quick-model').selectedOptions[0]?.disabled||!$('quick-effort').value||$('quick-effort').selectedOptions[0]?.disabled)throw new Error((globalThis.studioEnglish?"Model or reasoning level unavailable.":'Модель или мышление недоступны.'));writerSettings=await api('/api/settings','PUT',{codex_model:$('quick-model').value,codex_effort:$('quick-effort').value});cacheWriter();$('writer-saving').textContent='';}
  catch(error){notify(error.message);$('writer-saving').textContent=(globalThis.studioEnglish?"Not saved":'Не сохранено');}
  finally{writerSaving=false;showWriterSettings();}
}
$('quick-model').onchange=()=>{quickEfforts($('quick-effort').value||'low');saveInlineWriter();};
$('quick-effort').onchange=()=>saveInlineWriter();
// First-run connections: read-only discovery never launches a model.
(() => {
  const localOption=document.createElement('option');localOption.value='local';localOption.textContent=(globalThis.studioEnglish?"Local model · no key":'Локальная модель · без ключа');$('provider').append(localOption);
  const button=document.createElement('button');button.type='button';button.id='connections-open';button.textContent=(globalThis.studioEnglish?"Connections":'Подключения');document.querySelector('.top-actions').append(button);
  const dialog=document.createElement('dialog');dialog.id='connections-dialog';dialog.innerHTML=`<div class="section-heading"><h2>${globalThis.studioEnglish?"Everything you need":"Всё для работы"}</h2><button type="button" id="connections-close" aria-label="${globalThis.studioEnglish?"Close connections":"Закрыть подключения"}">×</button></div><p>${globalThis.studioEnglish?"Studio searches for MiniMax and a local writer automatically. Existing connections are preserved.":"Студия сама ищет MiniMax и локального сценариста. Уже настроенные подключения сохраняются."}</p><div class="button-row"><button type="button" id="connections-scan" class="primary">${globalThis.studioEnglish?"Find automatically":"Найти автоматически"}</button><label class="auto-search"><input type="checkbox" id="connections-auto">${globalThis.studioEnglish?"Search at startup and detect new servers":"Искать при запуске и замечать новые серверы"}</label></div><p id="connections-status" role="status"></p><section><h3>1. ${globalThis.studioEnglish?"MiniMax creates video":"MiniMax создаёт видео"}</h3><div class="connection-path"><label>${globalThis.studioEnglish?"Installed MiniMax folder":"Папка установленного MiniMax"}<input id="installation-path" placeholder="${globalThis.studioEnglish?"Select a folder or enter a path":"Можно выбрать папку или вставить путь"}"></label><button type="button" id="installation-browse">${globalThis.studioEnglish?"Choose folder…":"Выбрать папку…"}</button><button type="button" id="installation-inspect">${globalThis.studioEnglish?"Check folder":"Проверить папку"}</button></div><div id="installation-list"></div></section><section><h3>2. ${globalThis.studioEnglish?"The writer creates the story":"Сценарист придумывает историю"}</h3><p id="local-writer-current"></p><div id="local-server-list"></div><p class="muted">${globalThis.studioEnglish?"Open LM Studio: its local server starts automatically. For Ollama or another writer, start its server.":"Откройте LM Studio: её локальный сервер включится автоматически. Для Ollama или другого сценариста запустите его сервер."}</p><p class="muted">${globalThis.studioEnglish?"Discovery does not start generation. Some servers load the selected model on the first request. If a password is required, configure access in advanced writer settings.":"Обнаружение не запускает генерацию. Некоторые серверы загружают выбранную модель при первом запросе. Если сервер требует пароль, настройте доступ через расширенные настройки сценариста."}</p><button type="button" id="connections-cloud">${globalThis.studioEnglish?"Another writer / account sign-in":"Другой сценарист / вход в аккаунт"}</button></section>`;document.body.append(dialog);
  let scanning=false,rescan=false,timer=null,lastSettings=null,first=true;
  const message=text=>$('connections-status').textContent=wrShellSystem(text);
  const locked=()=>state.busy||state.pageBusy;
  function error(e){message(e.message.includes('404')||e.message==='Не найдено.'?(globalThis.studioEnglish?"The Studio server must be updated for new connections. Finish jobs and restart Studio itself; ComfyUI and LLM do not need restarting.":'Для новых подключений нужно обновить сервер Studio. Завершите задания и перезапустите саму Studio; ComfyUI и LLM перезапускать не нужно.'):e.message);}
  let lastDiscovery=null;
  const serverStatus=document.createElement('p');serverStatus.id='local-server-status';serverStatus.setAttribute('role','status');$('local-server-list').before(serverStatus);
  function discoveryFailure(e){serverStatus.textContent=(globalThis.studioEnglish?"Could not refresh local servers. ":'Не удалось обновить список локальных серверов. ')+e.message+(globalThis.studioEnglish?" Retrying every 5 seconds; you can click Find automatically.":' Повторяем поиск каждые 5 секунд; можно нажать «Найти автоматически».');serverStatus.className='settings-feedback';button.textContent=(globalThis.studioEnglish?"Connections · search error":'Подключения · ошибка поиска');}
  function current(s){lastSettings=s;$('connections-auto').checked=s.auto_discover!==false;$('local-writer-current').textContent=s.provider==='chatgpt'?(globalThis.studioEnglish?"ChatGPT selected: ":'Сейчас выбран ChatGPT: ')+(s.codex_model||(globalThis.studioEnglish?"no model selected":'модель не выбрана')):s.model?(globalThis.studioEnglish?"Selected: ":'Сейчас выбран: ')+s.model:(globalThis.studioEnglish?"No writer connected yet.":'Сценарист пока не подключён.');}
  async function save(patch){if(locked())throw new Error((globalThis.studioEnglish?"Wait for the job to finish.":'Дождитесь завершения задания.'));current(await api('/api/settings','PUT',patch));message((globalThis.studioEnglish?"Settings saved. Running models were not restarted.":'Настройки сохранены. Работающие модели не перезапускались.'));}
  function drawInstallations(items, inspecting) {
    const list=$('installation-list'), en=globalThis.studioEnglish;
    const current=items.find(item=>item.selected);
    const others=items.filter(item=>!item.selected);
    const expanded=new Set(Array.from(list.querySelectorAll('details[open]'),d=>d.dataset.key));
    const node=(tag,parent,text,cls)=>{
      const el=document.createElement(tag);
      if(text)el.textContent=text;
      if(cls)el.className=cls;
      parent.append(el);
      return el;
    };
    const group=(parent,key,title,open=false)=>{
      const d=node('details',parent);
      d.dataset.key=key;
      d.open=open||expanded.has(key);
      node('summary',d,title);
      return d;
    };
    list.replaceChildren();
    list.dataset.checked='true';
    if(!current)node('p',list,en?'No selected engine found.':'Выбранный движок не найден.');
    function card(item,parent){
      const complete=!!(item.profiles.standard?.ready&&item.profiles.keyframes?.ready);
      const box=node('article',parent,'','connection-card');
      if(item.selected){
        box.id='selected-engine';
        box.dataset.complete=String(complete);
        box.classList.toggle('engine-confirmed',complete);
        node('h4',box,complete?(en?'✓ Selected engine':'✓ Выбранный движок'):(en?'Selected engine':'Выбранный движок'));
      }
      node('p',box,item.path,'engine-path');
      if(complete)node('p',box,en?'FL and REF files found':'Файлы FL и REF на месте');
      const inventory=group(box,'files:'+item.path,en?'Check results':'Результаты проверки',!complete);
      inventory.className='installation-inventory';
      const checks=node('ul',inventory);
      for(const check of item.checks)
        node('li',checks,(check.ok?'✓ ':(en?'Required: ':'Нужно добавить: '))+check.name+(check.ok?'':' — '+check.help));
      for(const [mode,profile] of Object.entries(item.profiles)){
        node('p',inventory,(mode==='standard'?'REF':'FL')+' · '+(profile.ready?(en?'files found':'файлы найдены'):(en?'check required':'проверьте комплект')));
        for(const f of profile.files.filter(x=>!x.ok))
          node('p',inventory,(en?'Missing here: ':'В этой папке нет ')+f.name+' · models/'+f.folder,'missing-model');
      }
      if(!item.selected){
        const apply=node('button',box,en?'Use this engine':'Использовать этот движок');
        apply.type='button';
        apply.disabled=!item.python_path;
        apply.onclick=async()=>{
          try{
            await save({comfy_path:item.comfy_path,python_path:item.python_path,text_encoder:item.encoder||''});
            window.dispatchEvent(new Event('studio:models-changed'));
          }catch(e){error(e);}
        };
      }
      if(!complete){
        const download=node('button',box,en?'Download for this installation':'Скачать для этой установки','installation-download'+(item.selected?'':' other-engine'));
        download.type='button';
        download.onclick=()=>window.studioDownloads.plan(item.path);
      }
    }
    if(current)card(current,list);
    if(others.length){
      const more=group(list,'alternatives',(en?'Other ComfyUI installations':'Другие установки ComfyUI')+' · '+others.length,inspecting||!current);
      more.id='other-engines';
      node('p',more,en?'Studio is not using these engines. Missing files here do not affect the selected engine.':'Studio не использует эти движки. Для выбранного движка ничего сюда скачивать не нужно.');
      for(const item of others)card(item,more);
    }
    window.dispatchEvent(new Event('studio:inventory-rendered'));
  }
  function draw(result,inspecting=false,serversOnly=false){
    serverStatus.textContent=(globalThis.studioEnglish?"Local server list refreshed.":'Список локальных серверов обновлён.');serverStatus.className='muted';
    if(!serversOnly)drawInstallations(result.installations,inspecting);
    $('local-server-list').replaceChildren();
    if(!result.servers.length){const p=document.createElement('p');p.textContent=(globalThis.studioEnglish?"No other local servers found.":'Другие локальные серверы не найдены.');$('local-server-list').append(p);}
    for(const server of result.servers){const card=document.createElement('article');card.className='connection-card';const h=document.createElement('h4');h.textContent=server.name;card.append(h);const p=document.createElement('p');p.className='muted';p.textContent=server.base_url+' · '+server.message;card.append(p);for(const model of server.models){const b=document.createElement('button');b.type='button';b.textContent=(lastSettings?.provider==='local'&&lastSettings.base_url===server.base_url&&lastSettings.model===model.id?(globalThis.studioEnglish?"Selected: ":'Выбрана: '):(globalThis.studioEnglish?"Use: ":'Использовать: '))+model.name;b.onclick=async()=>{if(locked()){message((globalThis.studioEnglish?"Wait for the job to finish.":'Дождитесь завершения задания.'));return;}b.disabled=true;try{current(await api('/api/setup/connect','POST',{base_url:server.base_url,model:model.id}));message((globalThis.studioEnglish?"Local writer connected: ":'Локальный сценарист подключён: ')+model.name+(globalThis.studioEnglish?". No key required.":'. Ключ не требуется.'));draw(result);}catch(e){error(e);}finally{b.disabled=false;}};card.append(b);const vision=document.createElement('p');vision.className='muted';vision.textContent=model.vision_message||(globalThis.studioEnglish?"Image support unknown":'Поддержка картинок неизвестна');card.append(vision);}$('local-server-list').append(card);}
    const count=result.servers.reduce((n,s)=>n+s.models.length,0);button.textContent=(globalThis.studioEnglish?"Setup wizard":'Мастер настройки');
  }
  async function scan(path,inspecting=false){if(scanning){if(inspecting||!rescan?.inspecting)rescan={path,inspecting};return;}scanning=true;$('connections-scan').disabled=true;message((globalThis.studioEnglish?"Searching installations and local models…":'Ищем установки и локальные модели…'));try{current(await api('/api/settings'));const result=await api('/api/setup/discover','POST',{path:path||''});lastDiscovery=result;draw(result,inspecting);message($('guide-settings')?'':(globalThis.studioEnglish?"Search complete. If there are several options, choose one.":'Поиск завершён. Если вариантов несколько, выберите нужный.'));first=false;}catch(e){error(e);}finally{scanning=false;$('connections-scan').disabled=false;if(rescan){const next=rescan;rescan=false;scan(next.path,next.inspecting);}}}
  window.addEventListener('studio:models-changed',()=>{lastDiscovery=null;if(dialog.open)scan(lastSettings?.comfy_path);});
  button.onclick=()=>{
    $('installation-list').replaceChildren();
    delete $('installation-list').dataset.checked;
    window.dispatchEvent(new Event('studio:inventory-rendered'));
    dialog.showModal();
    scan();
  };$('connections-close').onclick=()=>{localStorage.setItem('minimax:setup-seen','1');dialog.close();};$('connections-scan').onclick=()=>scan();
  $('installation-inspect').onclick=()=>scan($('installation-path').value.trim(),true);
  $('installation-browse').onclick=async()=>{message((globalThis.studioEnglish?"Choose a folder in the Windows dialog.":'Выберите папку в окне Windows.'));try{const result=await api('/api/setup/browse','POST',{},125000);if(result.path){$('installation-path').value=result.path;await scan(result.path,true);}else message((globalThis.studioEnglish?"Folder selection cancelled.":'Выбор папки отменён.'));}catch(e){error(e);}};
  $('connections-auto').onchange=async()=>{try{await save({auto_discover:$('connections-auto').checked});}catch(e){error(e);}};
  $('connections-cloud').onclick=()=>{dialog.close();$('settings-open').click();};
  async function tick(){try{if(!document.hidden&&!scanning){
    const instance=state.status.process_instance,root=state.status.root_hash;
    let checked='';try{checked=sessionStorage.getItem('minimax:auto-setup-instance')||'';}catch{}
    const key=instance&&root?root+':'+instance:'';
    if(!lastDiscovery&&(!key||checked!==key)){
      if(!state.checked||!state.online)return;
      const config=lastSettings||(writerVerified?writerSettings:null);if(!config)return;
      if(config.auto_discover===false)return;
      await scan();
      if(lastDiscovery&&key)try{sessionStorage.setItem('minimax:auto-setup-instance',key);}catch{}
    }else if(dialog.open&&lastDiscovery&&lastSettings?.auto_discover!==false){const result=await api('/api/setup/servers');const before=JSON.stringify(lastDiscovery.servers),recovering=serverStatus.className==='settings-feedback';lastDiscovery={...lastDiscovery,servers:result.servers};if(recovering||before!==JSON.stringify(result.servers))draw(lastDiscovery,false,true);}
  }}catch(e){discoveryFailure(e);}finally{timer=setTimeout(tick,5000);}}
  setTimeout(tick,1500);
})();

// Local agent controls share the same settings entry across all workspaces.
(() => {
  function installAgentSettings(){
    const settings=document.getElementById('studio-settings-dialog');
    if(!settings)return;
    const section=document.createElement('section');section.className='engine-settings';section.id='studio-agent-settings';
    section.innerHTML=`<h3>${globalThis.studioEnglish?"Agents":"Агенты"}</h3><div class="studio-help-field"><label><input type="checkbox" id="agent-access" disabled> ${globalThis.studioEnglish?"Allow agent control":"Разрешить управление агентам"}</label><studio-help label="${globalThis.studioEnglish?"What can an agent do?":"Что разрешено агенту?"}" text="${globalThis.studioEnglish?"The agent can prepare prompts and start jobs. You assess the result.":"Агент сможет готовить промпты и запускать задания. Результат оцениваете вы."}" example="${globalThis.studioEnglish?"an agent can prepare a scene and queue a video.":"агент может подготовить сцену и поставить видео в очередь."}"></studio-help></div><p>${globalThis.studioEnglish?"An agent can start Studio without a window. Closing an open window stops jobs. Disabling access prevents new commands.":"Агент может запустить Studio без окна. Закрытие открытого окна останавливает задания. Отключение доступа запрещает новые команды."}</p><details><summary>${globalThis.studioEnglish?"Connect OpenClaw or another agent":"Подключить OpenClaw или другого агента"}</summary><p>${globalThis.studioEnglish?"For an MCP agent, copy the configuration. For OpenClaw with command tools, provide the path to the supplied instructions, which contain commands and workflow.":"Для агента с MCP скопируйте конфигурацию. Для OpenClaw с командными инструментами передайте путь к готовой инструкции: она содержит команды и порядок работы."}</p><div class="button-row"><button type="button" id="agent-copy-config">${globalThis.studioEnglish?"Copy MCP":"Копировать MCP"}</button><button type="button" id="agent-copy-instructions">${globalThis.studioEnglish?"Copy instructions":"Копировать инструкцию"}</button></div><textarea id="agent-connection-info" rows="8" readonly aria-label="${globalThis.studioEnglish?"Agent connection setup":"Настройка подключения агента"}" style="width:100%;box-sizing:border-box"></textarea></details><p id="agent-access-status" role="status"></p>`;
    settings.querySelector('#studio-settings-links').after(section);
    const toggle=section.querySelector('#agent-access'),status=section.querySelector('#agent-access-status'),info=section.querySelector('#agent-connection-info');
    let config=null;
    async function request(path,options){const response=await fetch(path,options);const value=await response.json();if(!response.ok)throw new Error(value.error||(globalThis.studioEnglish?"Connection unavailable.":'Подключение недоступно.'));return value;}
    async function refresh(){try{config=await request('/api/agent/setup');toggle.checked=config.enabled;toggle.disabled=false;info.value=JSON.stringify(config.mcp,null,2)+(globalThis.studioEnglish?"  OpenClaw instructions: ":'\n\nИнструкция OpenClaw: ')+config.skill_path;status.textContent=config.enabled?(globalThis.studioEnglish?"Local control enabled.":'Локальное управление включено.'):(globalThis.studioEnglish?"Agent control disabled.":'Управление агентами выключено.');}catch(e){status.textContent=wrShellSystem(e.message);toggle.disabled=true;}}
    document.getElementById('studio-settings-open').addEventListener('click',refresh);
    toggle.addEventListener('change',async()=>{toggle.disabled=true;try{const result=await request('/api/agent/access',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({enabled:toggle.checked})});toggle.checked=result.enabled;status.textContent=result.enabled?(globalThis.studioEnglish?"The agent can control Studio.":'Агент может управлять Studio.'):(globalThis.studioEnglish?"New agent commands are disabled.":'Новые команды агента запрещены.');}catch(e){toggle.checked=!toggle.checked;status.textContent=wrShellSystem(e.message);}finally{toggle.disabled=false;}});
    async function copy(text){try{await navigator.clipboard.writeText(text);status.textContent=(globalThis.studioEnglish?"Copied.":'Скопировано.');}catch{info.value=text;info.focus();info.select();status.textContent=(globalThis.studioEnglish?"You can copy the selected text manually.":'Выделенный текст можно скопировать вручную.');}}
    section.querySelector('#agent-copy-config').onclick=()=>{if(config)copy(JSON.stringify(config.mcp,null,2));};
    section.querySelector('#agent-copy-instructions').onclick=()=>{if(config)copy('Управляй локальной MiniMax Studio. Прочитай инструкцию '+config.skill_path+'. Используй готовый пульт: '+JSON.stringify(config.cli)+'. Начни с studio_catalog. До первой генерации спроси недостающие разрешение, число шагов и формат кадра; согласованные параметры повторно не спрашивай. Предлагай разрешение от 0,6 Мп: 0,6 Мп и 4 шага как черновой вариант, для качества предложи 8 шагов, например 1 Мп и 8 шагов. Это рекомендации без гарантии результата; пользователь может выбрать и меньше 0,6 Мп. Предложение пресета не означает согласия пользователя. В обычной работе ты сам пишешь сценарий и промпты; не запускай автоматические пересъёмки без моего поручения. Если я прямо поручил Studio самой срежиссировать полный фильм, визуально проверить сцены и переснять их при необходимости, прочитай catalog для director_film и director_start, затем используй director_start с confirmed=true и согласованными параметрами. Следи за возвращённым job; выбор модели не означает моей приёмки. Верни мне результат и дождись обратной связи.');};
  }
  // The shared settings dialog is constructed later in this script.
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',installAgentSettings,{once:true});
  else queueMicrotask(installAgentSettings);
})();
(() => {
})();
(() => {
  const dialog=document.createElement('dialog');dialog.id='model-download-dialog';dialog.innerHTML=`<h2>${globalThis.studioEnglish?"Missing MiniMax models":"Недостающие модели MiniMax"}</h2><p id="download-plan-info"></p><ul id="download-plan-files"></ul><p><a href="https://huggingface.co/Comfy-Org/MiniMax-H3" target="_blank" rel="noopener">${globalThis.studioEnglish?"MiniMax H3 source and terms of use":"Источник и условия использования MiniMax H3"}</a> · Turbo LoRA: drbaph/MiniMax-H3-Turbo-Lora-ComfyUI.</p><label>${globalThis.studioEnglish?"Download threads":"Потоки скачивания"} <select id="model-download-threads"><option value="16">${globalThis.studioEnglish?"16 — faster with a good connection":"16 — быстрее при хорошем интернете"}</option><option value="8">8</option><option value="4">4</option><option value="1">${globalThis.studioEnglish?"1 — if the source does not support parts":"1 — если источник не поддерживает части"}</option></select></label><p>${globalThis.studioEnglish?"Speed depends on the connection and source. Completed parts are retained after stopping.":"Скорость зависит от интернета и источника. После остановки готовые части сохраняются."}</p><p id="model-download-status" role="status"></p><div class="button-row"><button type="button" id="model-download-close">${globalThis.studioEnglish?"Close":"Закрыть"}</button><button type="button" id="model-download-stop" hidden>${globalThis.studioEnglish?"Stop download":"Остановить скачивание"}</button><button type="button" id="model-download-start" class="primary">${globalThis.studioEnglish?"Download this bundle":"Скачать этот комплект"}</button></div>`;document.body.append(dialog);let selected=null;
  const start=$('model-download-start'),stop=$('model-download-stop'),threads=$('model-download-threads');
  const status=$('model-download-status');
  let generation=0,submitting=false,active=false;
  function controls(){
    const canStart=selected?.files.length&&selected.free_bytes>=selected.remaining_bytes+512*1024**2;
    start.hidden=!selected?.files.length||active||submitting;
    start.disabled=!canStart||active||submitting;
    threads.closest('label').hidden=start.hidden;
    stop.hidden=!active;
  }
  async function readStatus(ticket){
    const s=await api('/api/setup/downloads');
    if(!dialog.open||ticket!==generation)return;
    const wasActive=active;
    active=['downloading','verifying','cancelling'].includes(s.status);
    if(active||wasActive){
      status.textContent=wrShellSystem(s.message)+(s.total_bytes?' · '+(100*s.bytes/s.total_bytes).toFixed(1)+'%':'');
    }
    if(wasActive&&!active&&s.status==='ready'){
      selected=null;
      $('download-plan-files').replaceChildren();
      $('download-plan-info').textContent='';
      window.dispatchEvent(new Event('studio:models-changed'));
    }
    controls();
  }
  window.studioDownloads={plan:async(path,pack='base')=>{
    const ticket=++generation;
    selected=null; active=false; submitting=false;
    $('download-plan-files').replaceChildren();
    const info=$('download-plan-info');
    info.textContent=globalThis.studioEnglish?'Checking files and disk space…':'Проверяем файлы и место на диске…';
    status.textContent='';controls();dialog.showModal();
    try{
      const plan=await api('/api/setup/download-plan','POST',{path,pack});
      await readStatus(ticket);
      if(ticket!==generation||!dialog.open)return;
      selected=plan;
      for(const f of plan.files){
        const li=document.createElement('li');
        li.textContent=f.name+' · '+(f.bytes/1e9).toFixed(2)+(globalThis.studioEnglish?' GB':' ГБ');
        $('download-plan-files').append(li);
      }
      const gb=n=>(n/1e9).toFixed(1)+(globalThis.studioEnglish?' GB':' ГБ');
      info.textContent=plan.message+(globalThis.studioEnglish?' Remaining ':' Осталось ')+gb(plan.remaining_bytes)+
        (globalThis.studioEnglish?', free ':', свободно ')+gb(plan.free_bytes)+
        (globalThis.studioEnglish?'. Files will be saved to ':'. Файлы попадут в ')+plan.path+'\\models.';
      controls();
    }catch(e){if(ticket===generation)info.textContent=wrShellSystem(e.message);}
  }};
  start.onclick=async()=>{
    if(start.disabled||!selected)return;
    const ticket=generation;
    submitting=true;controls();
    try{
      await api('/api/setup/download','POST',{path:selected.path,pack:selected.pack||'base',confirmed:true,threads:Number(threads.value)});
      window.dispatchEvent(new Event('studio:check-transfers'));
      if(ticket!==generation)return;
      active=true;
      status.textContent=globalThis.studioEnglish?'Download started.':'Скачивание запущено.';
    }catch(e){if(ticket===generation)status.textContent=wrShellSystem(e.message);}
    finally{if(ticket===generation){submitting=false;controls();}}
  };
  $('model-download-close').onclick=()=>dialog.close();
  dialog.addEventListener('close',()=>{if(!dialog.open)generation++;});
  stop.onclick=async()=>{try{await api('/api/setup/download-cancel','POST',{});}catch(e){status.textContent=wrShellSystem(e.message);}};
  async function poll(){
    if(dialog.open&&!submitting){try{await readStatus(generation);}catch{}}
    setTimeout(poll,1500);
  }
  poll();
})();
(() => {
  const box=document.createElement('section');box.innerHTML=`<h3>${globalThis.studioEnglish?"Check this computer":"Проверка этого компьютера"}</h3><p>${globalThis.studioEnglish?"Check MiniMax libraries and GPU availability. Models are not loaded.":"Проверим библиотеки MiniMax и доступность видеокарты. Модели не загружаются."}</p><button type="button" id="computer-check">${globalThis.studioEnglish?"Check computer":"Проверить компьютер"}</button><p id="computer-status" role="status"></p><ul id="computer-checks"></ul><p id="computer-gpus"></p>`;$('installation-list').after(box);
  const check=$('computer-check');
  const report=engineUI.create('computer',()=>check.onclick());
  $('computer-status').before(report.box);
  let lastCheck='';
  function drawCheck(s){
    if(!s.diagnostic&&s.cuda?.code&&s.cuda.code!=='ok')s={...s,diagnostic:s.cuda};
    const wizardError=!$('guide-engine-error')?.hidden&&!!$('guide-engine-error');
    const showDiagnostic=s.status==='error'&&!!s.diagnostic&&!wizardError;
    const key=JSON.stringify([s,showDiagnostic,wizardError]);
    if(key===lastCheck)return;
    lastCheck=key;
    report.render(showDiagnostic?{...s,early:true}:null);
    check.hidden=showDiagnostic;
    check.disabled=s.status==='checking';
    $('computer-status').textContent=showDiagnostic||s.status==='idle'||(wizardError&&s.diagnostic)
      ?'':wrShellSystem(s.message||'');
    $('computer-checks').replaceChildren();
    for(const c of s.checks||[]){
      if(!c.ok&&s.diagnostic&&c.name.includes('NVIDIA'))continue;
      const li=document.createElement('li');
      const name=globalThis.studioEnglish&&c.name==='Видеокарта NVIDIA и драйвер'?'NVIDIA GPU and driver':wrShellSystem(c.name);
      li.textContent=(c.ok?'✓ ':(globalThis.studioEnglish?'Fix required: ':'Нужно исправить: '))+
        name+(c.ok?'':' — '+explainError(c.reason));
      $('computer-checks').append(li);
    }
    $('computer-gpus').textContent=(s.gpu||[]).map(g=>g.name+(globalThis.studioEnglish?': free ':': свободно ')+
      (g.free_bytes/1e9).toFixed(1)+(globalThis.studioEnglish?' of ':' из ')+(g.total_bytes/1e9).toFixed(1)+
      (globalThis.studioEnglish?' GB':' ГБ')).join(' · ');
  }
  let checkEpoch=0;
  check.onclick=async()=>{
    const token=++checkEpoch;
    drawCheck({status:'checking',message:globalThis.studioEnglish?'Checking environment…':'Проверяем окружение…'});
    try{
      const s=await api('/api/setup/computer','POST',{});
      if(token===checkEpoch)drawCheck(s);
    }catch(e){drawCheck({status:'error',message:explainError(e.message)});}
  };
  async function poll(){
    // The guided dialog keeps these diagnostics collapsed until requested.
    if($('connections-dialog').open&&(!$('guide-engine')||$('guide-engine').open)){
      const token=checkEpoch;
      try{const s=await api('/api/setup/computer');if(token===checkEpoch)drawCheck(s);}catch{}
    }
    setTimeout(poll,2000);
  }
  poll();
  const stop=document.createElement('button');stop.type='button';stop.id='stop-own-engine';stop.textContent=(globalThis.studioEnglish?"Stop this Studio’s MiniMax":'Остановить MiniMax этой Studio');$('computer-check').after(stop);
  stop.onclick=async()=>{try{await api('/api/engine/stop','POST',{});sessionStorage.setItem('minimax:engine-stopped','1');$('computer-status').textContent=(globalThis.studioEnglish?"Stop requested. Wait for MiniMax to disconnect.":'Остановка запрошена. Дождитесь отключения MiniMax.');}catch(e){$('computer-status').textContent=explainError(e.message);}};
  // The backend owns startup. A second timer here used to relaunch a failed
  // process and replace its diagnostic while the user was reading it.
  stop.disabled=true;
})();
(() => {
  const gpuAnchor=$('studio-progress')?.querySelector('.studio-progress-actions');if(!gpuAnchor){return;}
  const box=$('job-gpu')||document.createElement('section');box.id='job-gpu';box.className='gpu-mini-cards gpu-header';box.setAttribute('aria-label',(globalThis.studioEnglish?"Computer GPUs":'Видеокарты компьютера'));const gpuHome=document.createComment('GPU home');gpuAnchor.before(gpuHome);box.studioHomeMarker=gpuHome;const floral=['flowers','blossom','blossom-dark'].includes(document.documentElement.dataset.theme);if(!floral)gpuHome.after(box);$('writer-caption').hidden=true;
  const picker=document.createElement('label');picker.className='gpu-picker';picker.textContent=(globalThis.studioEnglish?"Generation GPU":'GPU генерации');
  const select=document.createElement('select');select.id='generation-gpu';select.disabled=true;select.setAttribute('aria-label',(globalThis.studioEnglish?"GPUs for generation":'Видеокарты для генерации'));picker.append(select);
  const hint=document.createElement('small');hint.id='generation-gpu-status';picker.append(hint);const pickerHome=document.createComment('GPU picker home');gpuHome.before(pickerHome);picker.studioHomeMarker=pickerHome;if(floral)document.querySelector('#flowers-gpu .flowers-gpu-panel').append(picker);else pickerHome.after(picker);
  let applying=false,choices=new Map(),optionsSignature='';
  function choiceKey(config){return config?config.mode+':'+config.primary_uuid+(config.secondary_uuid?','+config.secondary_uuid:''):'';}
  function selection(data){
    if(applying)return;
    const options=new Map();
    for(const card of data.gpus||[])if(card.uuid)options.set('single:'+card.uuid,{label:card.name.replace('NVIDIA GeForce ','')+' · '+(card.memory_total_mb/1024).toFixed(0)+(globalThis.studioEnglish?" GiB":' ГиБ'),config:{version:1,mode:'single',primary_uuid:card.uuid,secondary_uuid:null,video_vae_role:'primary'}});
    const pair=(data.gpus||[]).filter(g=>g.uuid).sort((a,b)=>b.memory_total_mb-a.memory_total_mb).slice(0,2);
    if(pair.length===2){const config={version:1,mode:'split',primary_uuid:pair[0].uuid,secondary_uuid:pair[1].uuid,video_vae_role:'primary'};options.set(choiceKey(config),{label:(globalThis.studioEnglish?"Both · ":'Обе · ')+pair.map(g=>g.name.replace('NVIDIA GeForce ','')).join(' + '),config});}
    const chosen=choiceKey(data.requested||data.selection);
    if(chosen&&!options.has(chosen))options.set(chosen,{label:(globalThis.studioEnglish?"Saved selection · unavailable":'Сохранённый выбор · недоступен'),config:data.requested,unavailable:true});
    choices=options;
    const signature=JSON.stringify([...options].map(([key,item])=>[key,item.label,!!item.unavailable]));
    if(signature!==optionsSignature){
      optionsSignature=signature;select.replaceChildren();
      for(const [value,item]of options){const option=document.createElement('option');option.value=value;option.textContent=item.label;option.disabled=!!item.unavailable;select.append(option);}
    }
    if(chosen)select.value=chosen;
    const renderer=state.status.renderer||{};
    select.disabled=!options.size||applying;
    hint.textContent=wrShellSystem(data.selection_error)||(['starting','switching'].includes(renderer.status)?wrShellSystem(renderer.message):data.selection?.mode==='split'?(data.selection.video_vae_role==='secondary'?(globalThis.studioEnglish?"Primary GPU — H3 and audio · secondary — encoder and Video VAE":'Основная GPU — H3 и звук · вторая — энкодер и Video VAE'):(globalThis.studioEnglish?"Primary GPU — H3 and VAE · secondary — text encoder":'Основная GPU — H3 и VAE · вторая — текстовый энкодер')):(globalThis.studioEnglish?"Selection applies to Studio video, audio and post-processing":'Выбор применяется к видео, аудио и постобработке Studio'));
  }
  select.onchange=async()=>{
    const item=choices.get(select.value);if(!item||item.unavailable||applying)return;
    applying=true;select.disabled=true;hint.textContent=(globalThis.studioEnglish?"Applying GPU selection…":'Применяем выбор GPU…');
    try{const saved=await api('/api/settings','PUT',{gpu_execution:item.config},200000);window.dispatchEvent(new Event('studio-settings-changed')); hint.textContent=saved.renderer_restart?.message||(globalThis.studioEnglish?"GPU selection saved":'Выбор GPU сохранён');}
    catch(error){notify(error.message);hint.textContent=wrShellSystem(error.message);}
    finally{applying=false;}
  };
  let gpuTimer=null,gpuPending=false,gpuInstance='';
  function paintCards(data){box.replaceChildren();
    if(!data.available){box.title=wrShellSystem(data.message);const p=document.createElement('small');p.textContent=wrShellSystem(data.message);box.append(p);}else{
      box.title=data.gpus.map(g=>g.name+': '+(g.load==null?'—':Math.round(g.load)+'%')).join(' · ');
      for(const card of data.gpus){
        const row=document.createElement('div');row.className='gpu-mini-card';const title=document.createElement('small');title.textContent=card.name.replace('NVIDIA GeForce ','');row.append(title);
        const meters=document.createElement('div');meters.className='gpu-mini-meters';row.append(meters);
        const memory=card.memory_used_mb==null||!card.memory_total_mb?null:100*card.memory_used_mb/card.memory_total_mb;
        for(const [name,value,detail] of [['GPU',card.load,(globalThis.studioEnglish?"Usage":'Загрузка')],['VRAM',memory,(globalThis.studioEnglish?"Memory: ":'Память: ')+(card.memory_used_mb==null?(globalThis.studioEnglish?"no data":'нет данных'):(card.memory_used_mb/1024).toFixed(1)+' / '+(card.memory_total_mb/1024).toFixed(1)+(globalThis.studioEnglish?" GB":' ГБ'))]]){
          const meter=document.createElement('div');meter.className='gpu-vessel';meter.title=card.name+' · '+detail+(value==null?(globalThis.studioEnglish?" · no data":' · нет данных'):' · '+Math.round(value)+'%');meter.setAttribute('role','meter');meter.setAttribute('aria-label',meter.title);meter.setAttribute('aria-valuemin','0');meter.setAttribute('aria-valuemax','100');if(value!=null)meter.setAttribute('aria-valuenow',String(Math.round(value)));
          const fill=document.createElement('i');fill.style.height=(value==null?0:Math.max(0,Math.min(100,value)))+'%';const text=document.createElement('span');text.textContent=value==null?'—':Math.round(value)+'%';const label=document.createElement('small');label.textContent=name;meter.append(fill,text,label);meters.append(meter);
        }box.append(row);
      }
      const note=document.createElement('small');note.textContent=(globalThis.studioEnglish?"Whole-computer utilization · every 2 seconds":'Нагрузка всего компьютера · каждые 2 с');if(!box.classList.contains('gpu-header'))box.append(note);
    }
  }
  function identity(){return state.status.process_instance&&state.status.root_hash?state.status.root_hash+':'+state.status.process_instance:'';}
  function publicTelemetry(data){return {available:!!data.available,message:data.message||'',gpus:(data.gpus||[]).map(({name,load,memory_used_mb,memory_total_mb})=>({name,load,memory_used_mb,memory_total_mb}))};}
  function schedule(ms){clearTimeout(gpuTimer);gpuTimer=setTimeout(update,Math.max(0,ms));}
  async function update(){
    if(gpuPending)return;
    if(!state.checked){schedule(100);return;}
    if(!state.online){box.hidden=false;box.textContent=(globalThis.studioEnglish?"GPU metrics unavailable":'Показатели GPU недоступны');schedule(2000);return;}
    const instance=identity();
    if(instance!==gpuInstance){
      gpuInstance=instance;
      try{
        const saved=JSON.parse(sessionStorage.getItem('minimax:gpu-telemetry')||'null');
        const age=Date.now()-(saved?.at||0);
        if(instance&&saved?.instance===instance&&age>=0&&age<2000){box.hidden=false;paintCards(saved.data);schedule(2000-age);return;}
      }catch{}
    }
    gpuPending=true;box.hidden=false;
    try{
      const data=await api('/api/gpu','GET',undefined,4000);selection(data);paintCards(data);
      if(instance)try{sessionStorage.setItem('minimax:gpu-telemetry',JSON.stringify({instance,at:Date.now(),data:publicTelemetry(data)}));}catch{}
    }catch{box.textContent=(globalThis.studioEnglish?"GPU metrics unavailable":'Показатели GPU недоступны');}
    finally{gpuPending=false;schedule(2000);}
  }
  window.addEventListener('studio-settings-changed',()=>{gpuInstance='';try{sessionStorage.removeItem('minimax:gpu-telemetry');}catch{}schedule(0);});
  update();
})();
// Dismissal never depends on a render job or a save operation.
(()=>{
  for(const [id,closeId] of [['settings-dialog','settings-close'],['connections-dialog','connections-close']]){
    const dialog=$(id);if(!dialog)continue;
    const close=$(closeId);close.title=id==='connections-dialog'?(globalThis.studioEnglish?"Close connections":'Закрыть подключения'):(globalThis.studioEnglish?"Close without saving":'Закрыть без сохранения');
    dialog.addEventListener('cancel',event=>{event.preventDefault();close.click();});
  }
})();



function showRendererBadge(renderer, online=true){
  let label;
  const actual=renderer?.actual_engine;
  if(!online)label=(globalThis.studioEnglish?"Engine · no connection to Studio":'Движок · нет связи со Studio');
  else if(renderer?.status==='ready'){
    if((actual?.live&&actual?.verified||renderer.cached&&actual?.verified_at_observation&&renderer.cache_age_seconds<2)&&actual.primary?.name){
      const devices=renderer.execution_profile?.mode==='split'&&Array.isArray(actual.devices)?actual.devices:[actual.primary];
      const names=devices.map(device=>device.name?.replace(/^NVIDIA GeForce /,'')).filter(Boolean);
      label=(globalThis.studioEnglish?"Engine: ":'Движок: ')+names.join(' + ')+(globalThis.studioEnglish?" · ready":' · готов');
    }else label=(globalThis.studioEnglish?"Engine ready · GPU not confirmed":'Движок готов · видеокарта не подтверждена');
  }else label=({starting:(globalThis.studioEnglish?"Engine starting…":'Движок запускается…'),switching:(globalThis.studioEnglish?"Engine switching…":'Движок переключается…'),stopping:(globalThis.studioEnglish?"Engine stopping…":'Движок останавливается…'),offline:(globalThis.studioEnglish?"Engine not running":'Движок не запущен'),stopped:(globalThis.studioEnglish?"Engine not running":'Движок не запущен'),error:(globalThis.studioEnglish?"Engine error":'Ошибка движка'),configuration_changed:(globalThis.studioEnglish?"Engine settings changed":'Настройки движка изменены'),foreign:(globalThis.studioEnglish?"Another engine is connected":'Подключён другой движок')})[renderer?.status]||(globalThis.studioEnglish?"Engine state unknown":'Состояние движка неизвестно');
  engineBadge.title=engineUI.describe(renderer).message;
  if(engineBadge.textContent!==label)engineBadge.textContent=label;
}
async function poll() {
  try {
    const epoch=engineUI.epoch;
    const next=await api('/api/status?view=1');
    if(epoch!==engineUI.epoch||engineUI.retrying)return;
    state.status=next;state.online=true;state.checked=true;
    window.studioProgress?.update(state.status);
    const renderer=engineUI.current(state.status.renderer)||{};showRendererBadge(renderer);
    engineUI.update(renderer);
    $('stop-own-engine').disabled=!renderer.owned;
    $('connection').textContent=state.status.engine_online?(globalThis.studioEnglish?"MiniMax ready":'MiniMax готов'):renderer.status==='starting'?(globalThis.studioEnglish?"MiniMax starting…":'MiniMax запускается…'):renderer.status==='error'?(globalThis.studioEnglish?"MiniMax startup error":'Ошибка запуска MiniMax'):(globalThis.studioEnglish?"MiniMax will start automatically":'MiniMax запустится автоматически');
    $('connection').classList.toggle('online',!!state.status.engine_online);
    $('renderer-status').textContent=engineUI.describe(renderer).message||wrShellSystem(state.status.message)||$('connection').textContent;

    await refreshWriterBadge();
  } catch(error) {
    state.online=false;state.checked=true;showRendererBadge(null,false);$('connection').textContent=(globalThis.studioEnglish?"No connection to Studio":'Нет связи со Studio');$('renderer-status').textContent=wrShellSystem(error.message);
    window.studioProgress?.error((globalThis.studioEnglish?"No connection to Studio. Checking state; generation is not resubmitted.":'Нет связи со Studio. Проверяем состояние; повторная генерация не отправляется.'));
  } finally {controls();setTimeout(poll,2000);}
}
for(const dialog of document.querySelectorAll('#settings-dialog,#connections-dialog,#model-download-dialog'))dialog.classList.add('studio-dialog');
// Automatic renderer readiness, shared by every generation button.
let engineWait=null;
async function ensureEngine(onStatus=()=>{}) {
  const report=onStatus;onStatus=text=>{window.studioProgress?.notice(text);report(text);};
  if(engineWait){onStatus((globalThis.studioEnglish?"MiniMax starting…":'MiniMax запускается…'));return engineWait;}
  engineWait=(async()=>{
    onStatus((globalThis.studioEnglish?"Checking MiniMax readiness…":'Проверяем готовность MiniMax…'));
    let status=await api('/api/status');
    if(status.engine_online)return true;
    sessionStorage.removeItem('minimax:engine-stopped');
    onStatus((globalThis.studioEnglish?"Starting MiniMax. The job will start automatically after preparation…":'Запускаем MiniMax. После подготовки задание начнётся автоматически…'));
    // An early compatibility check has no pending engine launch yet.
    if(status.renderer?.status!=='starting'||status.renderer.early)await api('/api/engine/start','POST',{});
    let until=Date.now()+240000;
    while(Date.now()<until){
      status=await api('/api/status');state.status=status;
      if(status.engine_online)return true;
      if(status.renderer?.compatibility&&status.renderer.status==='starting')until=Date.now()+240000;
      if(['error','configuration_changed'].includes(status.renderer?.status)){
        engineUI.update(status.renderer);
        throw Error(engineUI.describe(status.renderer).message||status.message);
      }
      onStatus(engineUI.describe(status.renderer).message||wrShellSystem(status.message)||(globalThis.studioEnglish?"MiniMax starting…":'MiniMax запускается…'));
      await new Promise(resolve=>setTimeout(resolve,1000));
    }
    throw Error((globalThis.studioEnglish?"MiniMax did not start within 4 minutes. The job was not submitted. Check Connections.":'MiniMax не успел запуститься за 4 минуты. Задание не отправлено. Проверьте состояние в «Подключениях».'));
  })();
  try{return await engineWait;}catch(e){window.studioProgress?.error(e.message);throw e;}finally{engineWait=null;window.studioProgress?.notice('');}
}
window.ensureStudioEngine=()=>ensureEngine(text=>{$('connection').textContent=text;});
// End automatic renderer readiness.
async function showTakeRecipe(pid,tid,repeatTake){
  try{
    const recipe=await api(`/api/projects/${encodeURIComponent(pid)}/takes/${encodeURIComponent(tid)}/recipe`);
    const dialog=document.createElement('dialog');dialog.className='take-recipe-dialog';
    const title=document.createElement('h2');title.textContent=(globalThis.studioEnglish?"Prompt / Take script":'Промпт / Сценарий дубля');dialog.append(title);
    const facts=document.createElement('p'),p=recipe.profile,c=recipe.config;
    facts.textContent=[recipe.mode,recipe.h3_mode,p.model,`${p.steps??'—'}${globalThis.studioEnglish?" steps":" шагов"}`,`${globalThis.studioEnglish?"seed ":"сид "}${recipe.seed}`,c.width&&`${c.width} × ${c.height}`,p.sampler,p.scheduler,p.author_preset||p.id].filter(Boolean).join(' · ');dialog.append(facts);
    for(const [label,text] of [[(globalThis.studioEnglish?"My request":'Мой запрос'),recipe.user_request?.text],[(globalThis.studioEnglish?"Take correction":'Правка дубля'),recipe.edit_feedback],[(globalThis.studioEnglish?"H3 prompt":'Промпт H3'),recipe.h3_prompt],[(globalThis.studioEnglish?"Scene description":'Описание сцены'),recipe.scene_description],[recipe.scenario_source==='saved'?(globalThis.studioEnglish?"Script":'Сценарий'):(globalThis.studioEnglish?"Saved scene description (the full script was not stored in this old take)":'Сохранённое описание сцены (полный сценарий в старом дубле не записан)'),recipe.scenario],['LoRA',[p.lora,...(p.extra_loras||(p.extra_lora?[p.extra_lora]:[])).map(a=>`${a.name} · ${a.strength}`)].filter(Boolean).join('\n')||(globalThis.studioEnglish?"No LoRA":'Без LoRA')],[(globalThis.studioEnglish?"References":'Референсы'),recipe.references.map(r=>`${r.label||r.asset_id||r.id}: ${r.role||r.purpose||r.kind||''} ${r.description||''}`).join('\n')||(globalThis.studioEnglish?"None":'Нет')]]){
      const heading=document.createElement('h3');heading.textContent=label;const pre=document.createElement('pre');pre.textContent=text||(globalThis.studioEnglish?"Not saved in this take":'Не сохранено в этом дубле');dialog.append(heading,pre);
    }
    const actions=document.createElement('div');actions.className='row';
    const repeat=document.createElement('button');repeat.type='button';repeat.className='primary';repeat.textContent=(globalThis.studioEnglish?"Retry with changes":'Повторить с изменениями');repeat.title=(globalThis.studioEnglish?"Load the take prompt and settings for editing. Generation does not start yet.":'Загрузить промпт и параметры дубля для изменений. Генерация пока не запускается.');repeat.onclick=()=>{dialog.close();repeatTake(tid);};
    const close=document.createElement('button');close.type='button';close.textContent=(globalThis.studioEnglish?"Close":'Закрыть');close.title=(globalThis.studioEnglish?"Close recipe without changes":'Закрыть рецепт без изменений');close.onclick=()=>dialog.close();actions.append(repeat,close);dialog.append(actions);
    dialog.addEventListener('close',()=>dialog.remove());document.body.append(dialog);dialog.showModal();
  }catch(error){notify(error.message);}
}
window.studioShell={ensureEngine,unloadModels,showTakeRecipe,setPageBusy(value){state.pageBusy=!!value;controls();},setWriterSelectionPending(value){state.writerSelectionPending=!!value;controls();},explainError,refreshSettings:()=>refreshWriterBadge(true)};
const modelSettingsScript=document.createElement('script');modelSettingsScript.src='/h3-models.js';document.head.append(modelSettingsScript);
poll();
})();

// One explicit cleanup entry in settings, shared by video, editor and audio.
(() => {
  const settings=document.createElement('dialog');settings.id='studio-settings-dialog';settings.className='studio-dialog';settings.setAttribute('aria-labelledby','studio-settings-title');
  settings.innerHTML=`<div class="section-heading"><h2 id="studio-settings-title">${globalThis.studioEnglish?"Studio settings":"Настройки Studio"}</h2><button type="button" aria-label="${globalThis.studioEnglish?"Close settings":"Закрыть настройки"}">×</button></div><p>${globalThis.studioEnglish?"Connections, writer, models and application data.":"Подключения, сценарист, модели и данные программы."}</p><div id="studio-settings-links" class="button-row"></div><section class="engine-settings"><h3>${globalThis.studioEnglish?"Data and disk space":"Данные и место на диске"}</h3><p>${globalThis.studioEnglish?"Delete projects, uploaded materials, finished videos and audio, Output and temporary files. Studio will close.":"Удалить проекты, загруженные материалы, готовые видео и звук, Output и временные файлы. Studio закроется."}</p><p><strong>${globalThis.studioEnglish?"Models, settings and account sign-ins will be preserved.":"Модели, настройки и входы в аккаунты сохранятся."}</strong></p><button type="button" id="data-cleanup-open">${globalThis.studioEnglish?"Delete project data…":"Удалить данные проектов…"}</button></section>`;
  document.body.append(settings);
  settings.querySelector('.section-heading').after(window.studioEngineUI.settings.box);
  const settingsButton=document.getElementById('studio-settings-open')||document.createElement('button');settingsButton.id='studio-settings-open';settingsButton.type='button';settingsButton.textContent=(globalThis.studioEnglish?"Settings":'Настройки');settingsButton.setAttribute('aria-haspopup','dialog');document.querySelector('.top-actions').append(settingsButton);
  const versionButton=document.getElementById('studio-version-open')||document.createElement('span');versionButton.id='studio-version-open';if(!versionButton.isConnected){versionButton.textContent=(globalThis.studioEnglish?"Studio version":'Версия Studio');versionButton.className='studio-version';versionButton.setAttribute('role','status');settingsButton.before(versionButton);}
  const versionInfo=document.createElement('section');versionInfo.className='engine-settings';versionInfo.innerHTML=`<h3>${globalThis.studioEnglish?"Version and update":"Версия и обновление"}</h3><p id="studio-version" role="status">${globalThis.studioEnglish?"Checking version…":"Проверяем версию…"}</p><label><input id="studio-update-enabled" type="checkbox"> ${globalThis.studioEnglish?"Install updates automatically at startup":"Автоматически устанавливать обновления при запуске"}</label><p class="muted">${globalThis.studioEnglish?"On launch Studio checks for the latest version and installs all fixes together. While you work, updates download in the background.":"При запуске Studio проверяет последнюю версию и устанавливает все исправления сразу. Во время работы обновления скачиваются в фоне."}</p><p id="studio-update-status" role="status">${globalThis.studioEnglish?"Checking update status…":"Проверяем состояние обновления…"}</p><progress id="studio-update-progress" max="1" hidden aria-label="${globalThis.studioEnglish?"Downloading update":"Скачивание обновления"}"></progress><button id="studio-update-check" type="button">${globalThis.studioEnglish?"Check now":"Проверить сейчас"}</button>`;settings.querySelector('#studio-settings-links').after(versionInfo);
  const updateEnabled=versionInfo.querySelector('#studio-update-enabled'),updateStatus=versionInfo.querySelector('#studio-update-status'),updateProgress=versionInfo.querySelector('#studio-update-progress'),updateCheck=versionInfo.querySelector('#studio-update-check');let updateBusy=false;
  const updateNotice=document.createElement('div');
  updateNotice.className='studio-update-notice';
  updateNotice.setAttribute('role','status');
  updateNotice.setAttribute('popover','manual');
  document.body.append(updateNotice);
  const compactProgress=document.createElement('progress');
  compactProgress.max=1;compactProgress.setAttribute('aria-label',(globalThis.studioEnglish?"Studio update download":'Загрузка обновления Studio'));
  let announcedUpdate='',noticeTimer,updatePoll,updateSequence=0;
  function announceUpdate(key,text){
    if(key===announcedUpdate)return;
    announcedUpdate=key;
    clearTimeout(noticeTimer);
    if(updateNotice.matches(':popover-open'))updateNotice.hidePopover();
    if(!key)return;
    updateNotice.textContent=text;
    updateNotice.showPopover();
    noticeTimer=setTimeout(()=>updateNotice.hidePopover(),6500);
  }
  const updateInstall=document.createElement('button');
  updateInstall.type='button';updateInstall.className='primary';updateInstall.hidden=true;
  updateCheck.after(updateInstall);
  let installVersion='';
  const trUpdate=(ru,en)=>globalThis.studioEnglish?en:ru;
  async function installNow(){
    const version=installVersion;
    if(!version||updateBusy)return;
    if(!window.confirm(trUpdate('Перезапустить Studio и установить обновление? Сохраните открытые правки.','Restart Studio to install the update? Save your open edits first.')))return;
    updateBusy=true;updateInstall.disabled=true;
    try{
      await window.studioSave?.flush();
      const response=await fetch('/api/update/restart',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({version})});
      const result=await response.json();
      if(!response.ok)throw Error(result.error||trUpdate('Не удалось перезапустить Studio.','Could not restart Studio.'));
    }catch(error){
      if(document.visibilityState!=='hidden')window.alert(wrShellSystem(error.message));
    }finally{updateBusy=false;updateInstall.disabled=false;}
  }
  updateInstall.onclick=installNow;
  versionButton.setAttribute('role','button');versionButton.tabIndex=0;
  versionButton.style.cursor='pointer';
  versionButton.onclick=()=>{
    if(installVersion){installNow();return;}
    settingsButton.click();versionInfo.scrollIntoView({block:'nearest'});
  };
  versionButton.onkeydown=event=>{
    if(event.key==='Enter'||event.key===' '){event.preventDefault();versionButton.click();}
  };
  function drawUpdate(value){
    if(globalThis.studioEnglish&&value.install_issue){
      value={...value,message:({deferred:'Installation was deferred. Finish your work and restart Studio.',
        rejected:'Installation failed. Studio will check for a newer release.',
        rollback_failed:'Recovery failed. Back up your projects and contact support.'})[value.install_issue]||value.message};
    }
    const version=value.current_version||(globalThis.studioEnglish?"unknown":'не определена'),target=value.version?' '+value.version:'';
    const downloading=value.state==='downloading',verifying=value.state==='verifying',ready=value.state==='ready';
    const done=value.bytes_downloaded,total=value.bytes_total;
    const valid=Number.isFinite(done)&&Number.isFinite(total)&&total>0;
    const fraction=valid?Math.min(1,Math.max(0,done/total)):0;
    const mb=n=>(n/1e6).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU',{maximumFractionDigits:1});
    const percent=valid?Math.floor(fraction*100)+'%':'';
    const speed=value.bytes_per_second>0?mb(value.bytes_per_second)+(globalThis.studioEnglish?" MB/s":' МБ/с'):'';
    const parts=[wrShellSystem(value.message)||({checking:(globalThis.studioEnglish?"Checking for updates…":'Проверяем обновления…'),downloading:(globalThis.studioEnglish?"Downloading update…":'Скачиваем обновление…'),verifying:(globalThis.studioEnglish?"Checking update…":'Проверяем обновление…'),ready:(globalThis.studioEnglish?"Update ready to install.":'Обновление готово к установке.'),error:(globalThis.studioEnglish?"Could not check for updates.":'Не удалось проверить обновление.'),idle:(globalThis.studioEnglish?"Waiting to check for updates.":'Ожидаем проверки обновлений.')}[value.state]||(globalThis.studioEnglish?"Checking status…":'Проверяем состояние…'))];
    if(value.version)parts.push((globalThis.studioEnglish?"Version ":'Версия ')+value.version);
    if(downloading&&valid)parts.push(percent,mb(done)+(globalThis.studioEnglish?" of ":' из ')+mb(total)+(globalThis.studioEnglish?" MB":' МБ'));
    if(downloading&&speed)parts.push(speed);
    if(ready)parts.push(value.enabled?(globalThis.studioEnglish?"Will install the next time Studio starts.":'Установим при следующем запуске Studio.'):(globalThis.studioEnglish?"Enable auto-update to install at the next Studio start.":'Включите автообновление для установки при следующем запуске.'));
    updateStatus.textContent=parts.join(' · ');
    updateProgress.hidden=!downloading&&!verifying;
    for(const bar of [updateProgress,compactProgress]){
      if(downloading&&valid)bar.value=fraction;
      else bar.removeAttribute('value');
    }
    const active=downloading||verifying||ready;
    installVersion=ready&&value.enabled?value.version:'';
    updateInstall.hidden=!installVersion;
    updateInstall.textContent=trUpdate('Перезапустить и установить','Restart and install')+target;
    const label=downloading?[(globalThis.studioEnglish?"Downloading Studio":'Скачиваем Studio')+target,percent,speed].filter(Boolean).join(' · '):
      verifying?(globalThis.studioEnglish?"Checking update":'Проверяем обновление')+target:
      ready?(installVersion?trUpdate('Установить','Install')+target:trUpdate('Обновления отключены','Updates off')):'';
    versionButton.classList.toggle('has-update',active);
    versionButton.classList.toggle('can-install',!!installVersion);
    versionButton.title=active?updateStatus.textContent:'';
    const title=installVersion?'':'Studio '+version;
    versionButton.setAttribute('aria-label',installVersion?updateInstall.textContent:[title,label].filter(Boolean).join(' '));
    if(!active){
      if(versionButton.textContent!==title)versionButton.textContent=title;
    }else{
      if(!versionButton.querySelector('.studio-update-line')){
        const line=document.createElement('span');line.className='studio-update-line';
        versionButton.replaceChildren(document.createTextNode(title),line,compactProgress);
      }
      versionButton.firstChild.data=title;
      versionButton.querySelector('.studio-update-line').textContent=label;
      compactProgress.hidden=ready;
    }
    if(!document.hidden)announceUpdate(active?(ready?'ready':'transfer')+target:'',
      ready?label+'. '+parts.at(-1):label);
    versionInfo.querySelector('#studio-version').textContent=(globalThis.studioEnglish?"Studio version: ":'Версия Studio: ')+version;
    updateEnabled.checked=value.enabled===true;
    updateCheck.disabled=updateBusy||['checking','downloading','verifying'].includes(value.state);
    updateEnabled.disabled=updateBusy;
    clearTimeout(updatePoll);
    updatePoll=setTimeout(showVersion,downloading||verifying?1000:5000);
  }
  async function updateRequest(path,method='GET',body){const sequence=++updateSequence;const response=await fetch('/api/update/'+path,{method,cache:'no-store',...(body?{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})});const value=await response.json();if(!response.ok)throw Error(value.error||(globalThis.studioEnglish?"No connection to Studio":'Нет связи со Studio'));if(sequence===updateSequence)drawUpdate(value);return value;}
  async function showVersion(){
    clearTimeout(updatePoll);
    if(document.hidden||updateBusy){updatePoll=setTimeout(showVersion,5000);return;}
    try{await updateRequest('status');}
    catch(e){updateStatus.textContent=(globalThis.studioEnglish?"Could not get update status. ":'Не удалось получить состояние обновления. ')+wrShellSystem(e.message);updatePoll=setTimeout(showVersion,5000);}
  }
  updateEnabled.onchange=async()=>{updateBusy=true;updateEnabled.disabled=true;try{await updateRequest('settings','PUT',{enabled:updateEnabled.checked});}catch(e){updateStatus.textContent=(globalThis.studioEnglish?"Could not save setting: ":'Не удалось сохранить настройку: ')+wrShellSystem(e.message);await showVersion();}finally{updateBusy=false;updateEnabled.disabled=false;await showVersion();}};
  updateCheck.onclick=async()=>{updateBusy=true;updateCheck.disabled=true;try{await updateRequest('check','POST',{});}catch(e){updateStatus.textContent=(globalThis.studioEnglish?"Could not check updates: ":'Не удалось проверить обновления: ')+wrShellSystem(e.message);}finally{updateBusy=false;await showVersion();}};
  document.addEventListener('visibilitychange',showVersion);showVersion();
  settingsButton.onclick=()=>{settings.showModal();showVersion();};settings.querySelector('.section-heading button').onclick=()=>settings.close();
  const links=settings.querySelector('#studio-settings-links');
  const defaults=document.createElement('section');defaults.innerHTML=`<h3>${globalThis.studioEnglish?"Default generation":"Генерация по умолчанию"}</h3><p id="default-generation-feedback" role="status"></p>`;settings.querySelector('#studio-settings-links').after(defaults);
  async function generationDefault(body){if(body)window.studioSettingsInvalidate?.();const response=body?await fetch('/api/settings',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}):await (window.studioSettingsRead?.()||fetch('/api/settings'));const result=await response.json();if(!response.ok)throw Error(result.error);return result;}
  const colorSettings=document.createElement('label');colorSettings.className='check-inline';colorSettings.innerHTML=`<input id="global-auto-color" type="checkbox"> ${globalThis.studioEnglish?"Automatic color correction":"Автокоррекция цвета"}`;defaults.append(colorSettings);
  const continuousSettings=document.createElement('label');continuousSettings.innerHTML=`${globalThis.studioEnglish?"Transition between film parts":"Переход между частями фильма"}<select id="global-continuous-method"><option value="guides">${globalThis.studioEnglish?"Extender · 22 frames as a guide":"Extender · 22 кадра как ориентир"}</option><option value="pin">${globalThis.studioEnglish?"Pin 22 frames":"Закрепить 22 кадра"}</option></select><small>${globalThis.studioEnglish?"For new films. An existing film continues using its original method.":"Для новых фильмов. Начатый фильм продолжится прежним способом."}</small>`;defaults.append(continuousSettings);const continuousSelect=continuousSettings.querySelector('select');
  generationDefault().then(cfg=>{continuousSelect.value=cfg.continuous_context_method||'guides';}).catch(e=>defaults.querySelector('p').textContent=wrShellSystem(e.message));
  continuousSelect.onchange=async()=>{continuousSelect.disabled=true;try{const cfg=await generationDefault({continuous_context_method:continuousSelect.value});continuousSelect.value=cfg.continuous_context_method||'guides';defaults.querySelector('p').textContent=(globalThis.studioEnglish?"Transition method saved for new films.":'Способ перехода сохранён для новых фильмов.');}catch(e){defaults.querySelector('p').textContent=wrShellSystem(e.message);try{continuousSelect.value=(await generationDefault()).continuous_context_method||'guides';}catch{}}finally{continuousSelect.disabled=false;}};
  const colorHelp=document.createElement('p');colorHelp.textContent=(globalThis.studioEnglish?"During assembly Studio checks color where possible. Enabling it does not guarantee a correction was applied.":'При сборке Studio проверяет цвет, где это возможно. Само включение не означает, что поправка применена.');defaults.append(colorHelp);
  const colorToggle=colorSettings.querySelector('input');
  function updateColor(cfg){const enabled=cfg.auto_color!==false;colorToggle.checked=enabled;document.dispatchEvent(new CustomEvent('studio:auto-color-setting',{detail:enabled}));}
  generationDefault().then(updateColor).catch(e=>defaults.querySelector('p').textContent=wrShellSystem(e.message));
  colorToggle.onchange=async()=>{const requested=colorToggle.checked;colorToggle.disabled=true;try{const cfg=await generationDefault({auto_color:requested});updateColor(cfg);defaults.querySelector('p').textContent=(globalThis.studioEnglish?"Auto color: saved.":'Автоцвет: сохранено.');try{localStorage.setItem('minimax:auto-color-updated',String(Date.now()));}catch{}}catch(e){colorToggle.checked=!requested;defaults.querySelector('p').textContent=wrShellSystem(e.message);}finally{colorToggle.disabled=false;}};
  window.addEventListener('storage',e=>{if(e.key==='minimax:auto-color-updated')generationDefault().then(updateColor).catch(()=>{});});

  for(const id of ['connections-open','settings-open','h3-models-open']){const button=document.getElementById(id);if(button){button.hidden=false;links.append(button);}}
  links.addEventListener('click',event=>{if(event.target.closest('button'))settings.close();},true);
  const dialog=document.createElement('dialog');dialog.id='data-cleanup-dialog';dialog.className='studio-dialog';
  dialog.innerHTML=`<h2>${globalThis.studioEnglish?"Delete all Studio data?":"Удалить все данные Studio?"}</h2><p>${globalThis.studioEnglish?"After Yes, Studio immediately closes and deletes projects, source files inside Studio, video, audio, Output, frames, prompts, drafts and logs.":"После «Да» Studio сразу закроется и удалит проекты, исходники внутри Studio, видео, звук, Output, кадры, промпты, черновики и логи."}</p><p><strong>${globalThis.studioEnglish?"Characters (including their source files), settings, keys, ChatGPT sign-in, the application and models are preserved.":"Персонажи (включая их исходники), настройки, ключи, вход в ChatGPT, программа и модели сохранятся."}</strong> ${globalThis.studioEnglish?"Files outside the Studio folder remain.":"Файлы вне папки Studio останутся."}</p><p id="data-cleanup-size" role="status"></p><div class="button-row"><button type="button" id="data-cleanup-cancel">${globalThis.studioEnglish?"Cancel":"Отмена"}</button><button type="button" id="data-cleanup-submit" disabled>${globalThis.studioEnglish?"Yes, delete everything now":"Да, удалить всё сейчас"}</button></div><p id="data-cleanup-message" role="alert"></p>`;
  document.body.append(dialog);
  const size=dialog.querySelector('#data-cleanup-size'),message=dialog.querySelector('#data-cleanup-message'),submit=dialog.querySelector('#data-cleanup-submit');
  async function request(method='GET',body){const response=await fetch('/api/storage/cleanup',{method,headers:{'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})});const value=await response.json();if(!response.ok)throw new Error(value.error||(globalThis.studioEnglish?"Cleanup unavailable.":'Очистка недоступна.'));return value;}
  async function open(){message.textContent='';size.textContent=(globalThis.studioEnglish?"Projects and results will be deleted without recovery through Studio.":'Проекты и результаты будут удалены без возможности восстановления через Studio.');submit.disabled=false;dialog.showModal();}
  settings.querySelector('#data-cleanup-open').onclick=()=>{settings.close();open();};
  dialog.querySelector('#data-cleanup-cancel').onclick=()=>{dialog.close();settings.showModal();};
  submit.onclick=async()=>{submit.disabled=true;message.textContent=(globalThis.studioEnglish?"Stopping Studio and deleting data…":'Останавливаем Studio и удаляем данные…');try{const result=await request('POST',{confirm:true});message.textContent=wrShellSystem(result.message);try{localStorage.removeItem('minimax:editable-drafts');}catch{}}catch(e){message.textContent=wrShellSystem(e.message);submit.disabled=false;}};
})();


(() => {
  const host=document.querySelector('#settings-form');if(!host)return;
  const box=document.createElement('details');box.innerHTML=`<summary>${globalThis.studioEnglish?"Completion notifications":"Уведомления о завершении"}</summary><label>${globalThis.studioEnglish?"Completed job webhook":"Webhook готового задания"}<input name="on_complete_url" type="url" placeholder="http://127.0.0.1:…"></label><label>${globalThis.studioEnglish?"Error webhook":"Webhook ошибки"}<input name="on_error_url" type="url" placeholder="http://127.0.0.1:…"></label><label><input name="notify_windows" type="checkbox"> ${globalThis.studioEnglish?"Windows notification":"Уведомление Windows"}</label><label><input name="notify_sound" type="checkbox"> ${globalThis.studioEnglish?"Sound notification":"Звуковой сигнал"}</label><button type="button">${globalThis.studioEnglish?"Save notifications":"Сохранить уведомления"}</button><p role="status"></p>`;host.append(box);
  const names=['on_complete_url','on_error_url','notify_windows','notify_sound'];
  const request=async body=>{const r=await fetch('/api/notifications',{method:body?'POST':'GET',headers:{'Content-Type':'application/json'},...(body?{body:JSON.stringify(body)}:{})});const d=await r.json();if(!r.ok)throw Error(d.error);return d;};
  box.addEventListener('toggle',async()=>{if(!box.open)return;try{const data=await request();for(const name of names){const input=box.querySelector('[name="'+name+'"]');input[input.type==='checkbox'?'checked':'value']=data[name];}}catch(e){box.querySelector('[role="status"]').textContent=wrShellSystem(e.message);}});
  box.querySelector('button').onclick=async()=>{try{await request(Object.fromEntries(names.map(name=>{const input=box.querySelector('[name="'+name+'"]');return [name,input.type==='checkbox'?input.checked:input.value];})));box.querySelector('[role="status"]').textContent=(globalThis.studioEnglish?"Notifications saved. Events are also recorded in runtime/events.":'Уведомления сохранены. События также записываются в runtime/events.');}catch(e){box.querySelector('[role="status"]').textContent=wrShellSystem(e.message);}};
})();

(() => {
  const host=document.querySelector('#studio-settings-dialog');
  const box=document.createElement('details');
  box.innerHTML=`<summary>${globalThis.studioEnglish?"Fast regeneration and unloading":"Быстрая перегенерация и выгрузка"}</summary><p>${globalThis.studioEnglish?"Video weights remain loaded for 5 minutes after a take. A new project or different model automatically releases the previous weights.":"Видеовеса сохраняются 5 минут после дубля. Новый проект или другая модель освобождают прежние веса автоматически."}</p><label><input name="unload_video" type="checkbox"> ${globalThis.studioEnglish?"Button unloads generation models":"Кнопка выгружает модели генерации"}</label><label><input name="unload_writers" type="checkbox"> ${globalThis.studioEnglish?"Button unloads writers":"Кнопка выгружает сценаристов"}</label><p role="status"></p>`;
  host.append(box);
  const fields=['unload_video','unload_writers'];
  const request=async patch=>{if(patch)window.studioSettingsInvalidate?.();const r=patch?await fetch('/api/settings',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(patch)}):await (window.studioSettingsRead?.()||fetch('/api/settings'));const d=await r.json();if(!r.ok)throw Error(d.error);return d;};
  box.addEventListener('toggle',async()=>{if(!box.open)return;try{const data=await request();for(const name of fields)box.querySelector('[name="'+name+'"]').checked=data[name];}catch(e){box.querySelector('[role="status"]').textContent=wrShellSystem(e.message);}});
  box.onchange=async()=>{try{await request(Object.fromEntries(fields.map(name=>[name,box.querySelector('[name="'+name+'"]').checked])));box.querySelector('[role="status"]').textContent=(globalThis.studioEnglish?"Saved.":'Сохранено.');}catch(e){box.querySelector('[role="status"]').textContent=wrShellSystem(e.message);}};
})();
