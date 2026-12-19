'use strict';
const wrWriterSystem = value => globalThis.studioMessage?.(value) ?? value;
(() => {
const $=id=>document.getElementById(id);
const api=async(path,body)=>{const r=await fetch('/api/local-writer/'+path,{method:body===undefined?'GET':'POST',headers:{'Content-Type':'application/json'},...(body===undefined?{}:{body:JSON.stringify(body)})});const v=await r.json();if(!r.ok)throw new Error(v.error||(globalThis.studioEnglish?"Could not complete the action.":'Не удалось выполнить действие.'));return v;};
const dialog=document.createElement('dialog');dialog.id='local-writer-dialog';dialog.className='writer-picker';
dialog.innerHTML=`<div class="section-heading"><h2>${globalThis.studioEnglish?"Writer":"Сценарист"}</h2><button type="button" id="lw-close" aria-label="${globalThis.studioEnglish?"Close":"Закрыть"}">×</button></div>
 <div class="writer-source-row"><div class="writer-tabs" role="tablist" aria-label="${globalThis.studioEnglish?"Writer source":"Источник сценариста"}"><button type="button" role="tab" id="lw-tab-local" aria-selected="true">${globalThis.studioEnglish?"Local servers":"Локальные серверы"}</button><button type="button" role="tab" id="lw-tab-cloud" aria-selected="false">${globalThis.studioEnglish?"Cloud services":"Облачные сервисы"}</button><button type="button" role="tab" id="lw-tab-builtin" aria-selected="false">${globalThis.studioEnglish?"Built-in server":"Встроенный сервер"}</button></div>
 <studio-help label="${globalThis.studioEnglish?"How do I choose a writer source?":"Как выбрать источник сценариста?"}" text="${globalThis.studioEnglish?"Local servers are already running; Studio starts its built-in server; cloud services work over the internet.":"Локальные серверы уже запущены; встроенный сервер Studio запускает сама; облачные сервисы работают через интернет."}" example="${globalThis.studioEnglish?"for GGUF on this computer, choose Built-in server.":"для GGUF на этом компьютере выберите «Встроенный сервер»."}"></studio-help></div> <p id="lw-status" role="status"></p>
 <details id="lw-reasoning-controls" class="writer-reasoning-controls"><summary>${globalThis.studioEnglish?"Advanced · reasoning depth":"Дополнительно · глубина размышлений"}</summary><label>${globalThis.studioEnglish?"Depth":"Глубина"}<select id="lw-effort" aria-describedby="lw-effort-hint"></select></label><small id="lw-effort-hint"></small></details>
 <section id="lw-local" role="tabpanel" aria-labelledby="lw-tab-local">
  <div id="lw-selected" hidden>
   <strong id="lw-selected-name"></strong>
   <span id="lw-selected-address"></span>
   <p role="status" id="lw-selected-status"></p>
   <div class="lw-actions">
    <button type="button" id="lw-server-check">${globalThis.studioEnglish?"Check connection":"Проверить подключение"}</button>
    <button type="button" id="lw-server-settings">${globalThis.studioEnglish?"Settings":"Настройки"}</button>
   </div>
  </div>
  <div class="lw-search-actions">
   <button type="button" id="lw-server-refresh">${globalThis.studioEnglish?"Find on this computer":"Найти на этом компьютере"}</button>
   <button type="button" id="lw-server-lan">${globalThis.studioEnglish?"Search the local network":"Поиск серверов в локальной сети"}</button>
  </div>
  <div class="lw-actions">
   <p id="lw-server-status" role="status"></p>
   <button type="button" id="lw-server-reload" hidden>${globalThis.studioEnglish?"Refresh status":"Обновить статус"}</button>
   <button type="button" id="lw-server-cancel" hidden>${globalThis.studioEnglish?"Cancel search":"Отменить поиск"}</button>
  </div>
  <progress id="lw-server-progress" aria-labelledby="lw-server-status" hidden></progress>
  <div id="lw-servers" class="writer-models"></div>
  <details id="lw-manual"><summary>${globalThis.studioEnglish?"Enter server address manually":"Указать адрес сервера вручную"}</summary><label>${globalThis.studioEnglish?"API address":"Адрес API"}<input id="lw-manual-url" type="url" placeholder="http://192.168.1.10:1234/v1" autocomplete="url"></label><label>${globalThis.studioEnglish?"Model name":"Имя модели"}<input id="lw-manual-model" placeholder="${globalThis.studioEnglish?"Model name from server settings":"Имя модели из настроек сервера"}" autocomplete="off"></label><label>${globalThis.studioEnglish?"API key · if required":"Ключ API · если требуется"}<input id="lw-manual-key" type="password" autocomplete="new-password"></label><p class="muted">${globalThis.studioEnglish?"Get the model name and address from server settings.":"Имя модели и адрес возьмите из настроек сервера."}</p><button type="button" id="lw-manual-save">${globalThis.studioEnglish?"Use server":"Использовать сервер"}</button><p id="lw-manual-status" role="status"></p></details></section>
 <section id="lw-cloud" role="tabpanel" aria-labelledby="lw-tab-cloud" hidden></section>
 <section id="lw-builtin" role="tabpanel" aria-labelledby="lw-tab-builtin" hidden><p id="lw-loaded-status" role="status"></p><p>${globalThis.studioEnglish?"Studio starts the selected GGUF model when a writer is needed.":"Studio сама запустит выбранную GGUF-модель, когда понадобится сценарист."}</p><button type="button" id="lw-browse" class="primary">${globalThis.studioEnglish?"Choose a model on this computer…":"Выбрать модель на компьютере…"}</button><p id="lw-folder-status" role="status"></p>
 <div id="lw-device-main"><div id="lw-device-controls"><label>${globalThis.studioEnglish?"Where to run":"Где запускать"}<select id="lw-device"><option value="auto">${globalThis.studioEnglish?"Auto · most free memory":"Автоматически · больше свободной памяти"}</option><option value="cpu">${globalThis.studioEnglish?"CPU · no GPU":"Процессор · без видеокарты"}</option><option value="choose">${globalThis.studioEnglish?"Multiple GPUs…":"Несколько видеокарт…"}</option></select></label><div id="lw-gpus" hidden></div></div></div>
 <label class="check-inline"><input type="checkbox" id="lw-keep">${globalThis.studioEnglish?"Keep model loaded":"Оставлять модель в памяти"}</label>
 <div class="button-row"><input id="lw-search" type="search" placeholder="${globalThis.studioEnglish?"Find model":"Найти модель"}" aria-label="${globalThis.studioEnglish?"Find model":"Найти модель"}"><button type="button" id="lw-refresh" aria-label="${globalThis.studioEnglish?"Refresh list":"Обновить список"}">↻</button></div><div id="lw-models" class="writer-models"></div><button type="button" id="lw-load" class="primary">${globalThis.studioEnglish?"Load model":"Загрузить модель"}</button>
 <details id="lw-advanced"><summary>${globalThis.studioEnglish?"Advanced":"Дополнительно"}</summary><div id="lw-device-advanced"></div>
 <label>${globalThis.studioEnglish?"Writer engine":"Движок сценариста"}<select id="lw-engine" aria-describedby="lw-engine-hint"></select></label><small id="lw-engine-hint" class="muted"></small>
 <label>${globalThis.studioEnglish?"Script budget · tokens":"Бюджет сценария · токены"}<input id="lw-thinking-budget" type="number" min="-1" max="2147483647" step="1" value="1000" required></label>
 <label>${globalThis.studioEnglish?"H3 prompt budget · tokens":"Бюджет H3-промпта · токены"}<input id="lw-prompt-thinking-budget" type="number" min="-1" max="2147483647" step="1" value="1500" required></label>
 <label>${globalThis.studioEnglish?"Context":"Контекст"}<select id="lw-context" aria-describedby="lw-context-hint lw-context-status"><option value="auto">${globalThis.studioEnglish?"Auto · GPU memory":"Авто · по видеопамяти"}</option><option value="8192">${globalThis.studioEnglish?"8 thousand tokens":"8 тысяч токенов"}</option><option value="16384">${globalThis.studioEnglish?"16 thousand tokens":"16 тысяч токенов"}</option><option value="25600">${globalThis.studioEnglish?"25,600 tokens":"25 600 токенов"}</option><option value="32768">${globalThis.studioEnglish?"32 thousand tokens":"32 тысячи токенов"}</option><option value="65536">${globalThis.studioEnglish?"64 thousand tokens":"64 тысячи токенов"}</option></select></label><p id="lw-context-hint" class="muted">${globalThis.studioEnglish?"Auto uses dedicated GPU memory, starting at 16,384 tokens. Below 16 GB the default cache is Q4. From 16 GB it is Q8. Manual changes apply on the next load.":"Авто подбирает контекст от 16 384 токенов по свободной видеопамяти. При объёме меньше 16 ГБ по умолчанию Q4, от 16 ГБ — Q8. Изменения применятся при следующей загрузке модели."}</p><p id="lw-context-status" role="status"></p>
 <label>${globalThis.studioEnglish?"KV cache":"KV-кеш"}<select id="lw-kv"><option value="auto">${globalThis.studioEnglish?"Auto · by GPU":"Авто · по видеокарте"}</option><option value="q4_0">${globalThis.studioEnglish?"4-bit · Q4_0 · less memory":"4 бита · Q4_0 · меньше памяти"}</option><option value="q8_0">${globalThis.studioEnglish?"8-bit · Q8_0":"8 бит · Q8_0"}</option><option value="f16">${globalThis.studioEnglish?"16-bit · F16":"16 бит · F16"}</option></select></label>
 <div class="button-row"><button type="button" id="lw-unload">${globalThis.studioEnglish?"Unload model":"Выгрузить модель"}</button><button type="button" id="lw-runtime" hidden>${globalThis.studioEnglish?"Install engine":"Установить движок"}</button></div>
 <label>${globalThis.studioEnglish?"Additional GGUF folder":"Дополнительная папка GGUF"}<input id="lw-folder" placeholder="${globalThis.studioEnglish?"Folder path":"Путь к папке"}"></label><button type="button" id="lw-add-folder">${globalThis.studioEnglish?"Find models in folder":"Найти модели в папке"}</button></details>
 <details id="lw-catalog"><summary>${globalThis.studioEnglish?"Model catalog":"Каталог моделей"}</summary><label>${globalThis.studioEnglish?"Model":"Модель"}<select id="lw-preset"></select></label><label id="lw-custom-label" hidden>${globalThis.studioEnglish?"Hugging Face · author/model":"Hugging Face · автор/модель"}<input id="lw-repo" placeholder="${globalThis.studioEnglish?"Author/model":"Автор/модель"}"></label><div class="button-row"><button type="button" id="lw-files">${globalThis.studioEnglish?"Show options":"Показать варианты"}</button><button type="button" id="lw-repo-save" hidden>${globalThis.studioEnglish?"Save repository":"Сохранить репозиторий"}</button><button type="button" id="lw-repo-remove" hidden>${globalThis.studioEnglish?"Remove from saved":"Удалить из сохранённых"}</button></div>
 <div id="lw-download-options" hidden><label>GGUF<select id="lw-file"></select></label><label>${globalThis.studioEnglish?"Vision encoder":"Vision-энкодер"}<select id="lw-projector"><option value="">${globalThis.studioEnglish?"No encoder · text only":"Без энкодера · только текст"}</option></select></label><p id="lw-size"></p><button type="button" id="lw-download">${globalThis.studioEnglish?"Download":"Скачать"}</button></div>
 <p id="lw-download-status" role="status"></p><button type="button" id="lw-download-cancel" hidden>${globalThis.studioEnglish?"Stop download":"Остановить скачивание"}</button></details>
 </section>`;
// Put help beside its field, never inside a label.
function addHelp(id,label,text,example){
 const field=dialog.querySelector('#'+id)?.closest('label');if(!field)return;
 const row=document.createElement('div'),help=document.createElement('studio-help');row.className='studio-help-field';
 help.setAttribute('label',label);help.setAttribute('text',text);help.setAttribute('example',example);
 field.before(row);row.append(field,help);
}
addHelp('lw-manual-url',(globalThis.studioEnglish?"How do I specify the writer address and port?":'Как указать адрес и порт сценариста?'),(globalThis.studioEnglish?"The address and port must match the running server.":'Адрес и порт должны совпадать с адресом запущенного сервера.'),(globalThis.studioEnglish?"http://127.0.0.1:1234/v1 — a server on this computer at port 1234.":'http://127.0.0.1:1234/v1 — сервер на этом компьютере и порт 1234.'));
addHelp('lw-keep',(globalThis.studioEnglish?"What does keeping a model loaded mean?":'Что значит оставлять модель в памяти?'),(globalThis.studioEnglish?"Speeds up subsequent requests but uses memory. On a single GPU, the model unloads after answering.":'Ускоряет повторные обращения, занимая память. На одной видеокарте модель выгружается после ответа.'),(globalThis.studioEnglish?"with two GPUs, you can keep the writer on one and generate video on the other.":'на двух картах можно оставить сценариста на одной, а видео создавать на другой.'));
addHelp('lw-thinking-budget',(globalThis.studioEnglish?"What is the script budget?":'Что такое бюджет сценария?'),(globalThis.studioEnglish?"Maximum reasoning tokens per request. 0 means answer immediately, −1 means unlimited.":'Максимум токенов размышления на один запрос. 0 — сразу ответ, −1 — без ограничения.'),(globalThis.studioEnglish?"a budget of 1000 limits reasoning during script creation.":'бюджет 1000 ограничивает размышление при создании сценария.'));
addHelp('lw-prompt-thinking-budget',(globalThis.studioEnglish?"What is the H3 prompt budget?":'Что такое бюджет H3-промпта?'),(globalThis.studioEnglish?"Maximum reasoning tokens per writer request. 0 means answer immediately, −1 means unlimited.":'Максимум токенов размышления на один запрос к сценаристу. 0 — сразу ответ, −1 — без ограничения.'),(globalThis.studioEnglish?"a budget of 1500 applies to H3 prompt preparation.":'бюджет 1500 применяется к подготовке H3-промпта.'));
const deviceBox=dialog.querySelector('#lw-device-main');
const contextLabel=dialog.querySelector('#lw-context').closest('label'),cacheLabel=dialog.querySelector('#lw-kv').closest('label');
deviceBox.append(contextLabel,cacheLabel);
deviceBox.after(dialog.querySelector('#lw-context-hint'),dialog.querySelector('#lw-context-status'));
addHelp('lw-context',(globalThis.studioEnglish?"What is context?":'Что такое контекст?'),(globalThis.studioEnglish?"The combined size of the model input and response. Auto fits the context to dedicated GPU memory. Larger context uses more memory.":'Общий объём входа и ответа модели. Авто учитывает свободную видеопамять. Больший контекст занимает больше памяти.'),(globalThis.studioEnglish?"a long script with scene history needs more context.":'длинный сценарий с историей сцен требует больше контекста.'));
addHelp('lw-kv',(globalThis.studioEnglish?"What is KV cache?":'Что такое KV-кеш?'),(globalThis.studioEnglish?"Context memory format. Q4_0 saves memory but may reduce response quality. If incompatible, choose Q8_0.":'Формат памяти контекста. Q4_0 экономит память, но может снизить качество ответа. При несовместимости выберите Q8_0.'),(globalThis.studioEnglish?"4-bit cache may fit a longer script.":'4 бита могут помочь вместить более длинный сценарий.'));
addHelp('lw-device',(globalThis.studioEnglish?"Where does the writer run?":'Где работает сценарист?'),(globalThis.studioEnglish?"Choose the CPU or GPUs for the local model.":'Выбор процессора или видеокарт для локальной модели.'),(globalThis.studioEnglish?"automatic selection looks for a GPU with free memory.":'автоматический выбор ищет карту со свободной памятью.'));
dialog.append(dialog.querySelector('#lw-reasoning-controls'));
document.body.append(dialog);$('provider')?.append(new Option((globalThis.studioEnglish?"Built-in local model":'Встроенная локальная модель'),'builtin'));
const liveProgress=document.createElement('p');liveProgress.id='lw-progress';liveProgress.setAttribute('role','status');liveProgress.hidden=true;$('lw-loaded-status').after(liveProgress);
const header=document.createElement('button');header.id='local-writer-choice';header.type='button';header.textContent=(globalThis.studioEnglish?"Choose a writer":'Выбрать сценариста');$('quick-model')?.parentElement.prepend(header);
const headerEffort=document.createElement('select');headerEffort.id='writer-reasoning';headerEffort.setAttribute('aria-label',(globalThis.studioEnglish?"Writer reasoning depth":'Глубина размышлений сценариста'));header.after(headerEffort);
let catalog={models:[],gpus:[],presets:[]},snapshot=null,loading=false,choosing=false,optionsSaving=false,pendingSave=false,repoPlan=null,polling=false,actionError=null;
let source='local',servers=[],serverSignature='';
let reasoningSaving=false,awaitingSelection=false;
function paintEffort(control,builtin){
 const s=snapshot?.settings||{},m=builtin?selected():null,levels=m&&!m.reasoning?['none']:m&&!m.reasoning_effort?['none','on']:['none','low','medium','xhigh'];
 const signature=levels.join();if(control.dataset.levels!==signature){control.replaceChildren(...levels.map(x=>new Option(x,x)));control.dataset.levels=signature;}
 const value=builtin?(s.builtin_reasoning?(m&&!m.reasoning_effort?'on':s.builtin_reasoning_effort||'low'):'none'):s.local_reasoning_effort||'low';
 if(!reasoningSaving)control.value=levels.includes(value)?value:levels[0];
 control.disabled=reasoningSaving||!!snapshot?.status.busy||!!(m&&!m.reasoning);
}
function drawReasoning(){
 $('lw-reasoning-controls').hidden=source==='cloud';paintEffort($('lw-effort'),source==='builtin');
 const m=source==='builtin'?selected():null;$('lw-effort-hint').textContent=m&&!m.reasoning?(globalThis.studioEnglish?"This model does not support reasoning.":'Эта модель не поддерживает размышления.'):m&&!m.reasoning_effort?(globalThis.studioEnglish?"This model only supports turning reasoning on or off.":'Эта модель поддерживает только включение и выключение размышлений.'):(globalThis.studioEnglish?"Low uses less reasoning, Medium is balanced, Xhigh is deeper and slower. Levels depend on the model and server.":'Low — меньше размышлений, Medium — баланс, Xhigh — глубже и дольше. Доступность уровней зависит от модели и сервера.');
 const cfg=snapshot?.settings,provider=cfg?.provider;headerEffort.hidden=provider==='local'?!cfg.model:provider==='builtin'?!cfg.builtin_model:true;paintEffort(headerEffort,provider==='builtin');
}
async function saveEffort(builtin,value){
 if(reasoningSaving)return;reasoningSaving=true;drawReasoning();
 try{if(builtin)await api('options',{builtin_reasoning:value!=='none',builtin_reasoning_effort:['none','on'].includes(value)?snapshot?.settings.builtin_reasoning_effort||'low':value});
  else{window.studioSettingsInvalidate?.();const response=await fetch('/api/settings',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({local_reasoning_effort:value})});const result=await response.json();if(!response.ok)throw Error(result.error);}
  snapshot=await api('status');window.studioShell?.refreshSettings();message('Reasoning: '+value);
 }catch(e){error(e);}finally{reasoningSaving=false;drawReasoning();}
}
$('lw-effort').onchange=()=>saveEffort(source==='builtin',$('lw-effort').value);headerEffort.onchange=()=>saveEffort(snapshot?.settings.provider==='builtin',headerEffort.value);
const cloudForm=$('settings-form'),cloudHome=cloudForm.parentElement;
function placeCloudForm(embedded){
  if(!embedded)document.dispatchEvent(new Event('studio:cloud-hidden'));
  const target=embedded?$('lw-cloud'):cloudHome;
  if(cloudForm.parentElement!==target)target.append(cloudForm);
  cloudForm.querySelector('.section-heading').hidden=embedded;
  cloudForm.querySelector('p.muted').hidden=embedded;
  for(const section of cloudForm.querySelectorAll('details'))section.hidden=embedded;
}
for(const option of $('provider').options)if(['local','builtin'].includes(option.value))option.hidden=true;
const chooseCloud=new Option((globalThis.studioEnglish?"Choose a cloud writer":'Выберите облачного сценариста'),'');
chooseCloud.disabled=true;$('provider').prepend(chooseCloud);
const openApi=$('settings-open').onclick;
async function setSource(next){source=next;showSearchBadge();placeCloudForm(next==='cloud');for(const key of ['local','cloud','builtin']){$('lw-'+key).hidden=key!==next;$('lw-tab-'+key).setAttribute('aria-selected',String(key===next));}drawReasoning();if(next==='cloud'){await openApi();if(!['chatgpt','openai','deepseek','openrouter','compatible'].includes($('provider').value)){$('provider').value='';$('provider').onchange();}}else if(next==='local'){updateServerStatus();await readServerSnapshot();}else if(next==='builtin')await refresh();}
for(const key of ['local','cloud','builtin'])$('lw-tab-'+key).onclick=()=>setSource(key);
// The writer picker only reads snapshots until the user explicitly starts a search.
const serverText=(ru,en)=>globalThis.studioEnglish?en:ru;
let serverSnapshot={},searchTimer=null,searchPending='',searchError='',readGeneration=0;
let checkPending=false,selectionKey='',checkedSelection=null;
const localVisible=()=>dialog.open&&source==='local'&&!document.hidden;
const searchResumeKey='minimax:writer-search';
const searchBadge=document.createElement('button');
searchBadge.type='button';searchBadge.id='lw-search-return';searchBadge.hidden=true;
document.body.append(searchBadge);
function showSearchBadge(){
  const active=!!(searchPending||serverSnapshot.searching);
  searchBadge.hidden=!active||localVisible();
  if(searchBadge.hidden)return;
  const parent=dialog.open?dialog:$('connections-dialog')?.open?$('connections-dialog'):document.body;
  if(searchBadge.parentElement!==parent)parent.append(searchBadge);
  const {checked,total}=serverSnapshot;
  const count=total>0&&searchPending!=='search'?' · '+checked+' / '+total:'';
  const label=searchError&&!searchPending?serverText('Уточнить статус поиска','Check search status'):serverText('Поиск серверов','Server search')+count;
  searchBadge.textContent=label+serverText(' · открыть',' · open');
}
searchBadge.onclick=async()=>{
  if(!dialog.open)dialog.showModal();
  dialog.scrollTop=0;
  await setSource('local');
  if(!$('lw-server-cancel').hidden)$('lw-server-cancel').focus();
};
const selectedServer=()=>{
  const cfg=snapshot?.settings;
  return cfg?.provider==='local'&&cfg.model&&cfg.base_url?cfg:null;
};
const serverKey=cfg=>cfg?JSON.stringify([cfg.base_url,cfg.model]):'';
async function serverRequest(action='',body){
  const options={cache:'no-store',signal:AbortSignal.timeout(15000)};
  if(action)Object.assign(options,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const response=await fetch('/api/setup/servers'+action,options);
  const result=await response.json();
  if(!response.ok)throw Object.assign(Error(result.error||response.statusText),{status:response.status});
  return result;
}
function updateServerStatus(){
  showSearchBadge();
  const cfg=selectedServer(),key=serverKey(cfg);
  if(selectionKey!==key){selectionKey=key;checkedSelection=null;}
  const active=!!serverSnapshot.searching,busy=active||!!searchPending||checkPending||choosing;
  $('lw-selected').hidden=!cfg;
  if(cfg){
    $('lw-selected-name').textContent=cfg.model;
    $('lw-selected-address').textContent=cfg.base_url;
    const text=checkPending?serverText('Проверяем подключение…','Checking connection…'):checkedSelection?.message||'';
    if($('lw-selected-status').textContent!==text)$('lw-selected-status').textContent=text;
    $('lw-selected-status').classList.toggle('writer-error',checkedSelection?.failed===true);
    $('lw-server-check').textContent=checkedSelection?.failed?serverText('Повторить','Retry'):serverText('Проверить подключение','Check connection');
    $('lw-server-check').disabled=busy;
  }
  $('lw-server-refresh').disabled=$('lw-server-lan').disabled=busy;
  $('lw-server-cancel').hidden=!active;
  $('lw-server-cancel').disabled=!!searchPending||!serverSnapshot.id;
  $('lw-server-reload').hidden=!searchError||!!searchPending;
  const {scope,checked=0,total=0,cancelled}=serverSnapshot;
  const progress=$('lw-server-progress');
  progress.hidden=!active;
  if(total>0){progress.max=total;progress.value=checked;}else progress.removeAttribute('value');
  const area=scope==='lan'?serverText('Локальная сеть','Local network'):serverText('Этот компьютер','This computer');
  const count=total>0?' · '+checked+' / '+total:'';
  const empty=serverText('Сохранённых серверов нет. Можно указать адрес вручную.','No saved servers. You can enter an address manually.');
  const summary=servers.length?serverText('Серверов в списке: ','Servers listed: ')+servers.length:empty;
  const status=searchPending==='cancel'?serverText('Останавливаем поиск…','Stopping search…'):
    searchPending==='search'?serverText('Запускаем поиск…','Starting search…'):
    searchError|| (active?area+serverText(' · идёт поиск',' · searching')+count:
    cancelled?serverText('Поиск отменён. ','Search cancelled. ')+summary:
    scope?area+' · '+(wrWriterSystem(serverSnapshot.message)||summary):
    servers.length?serverText('Ранее найденные серверы','Previously found servers'):cfg?'':empty);
  if($('lw-server-status').textContent!==status)$('lw-server-status').textContent=status;
}
function stopServerPolling(){
  clearTimeout(searchTimer);
  searchTimer=null;
  readGeneration++;
}
function scheduleServerPoll(){
  clearTimeout(searchTimer);
  if(!document.hidden&&serverSnapshot.searching&&!searchPending&&!searchError)
    searchTimer=setTimeout(readServerSnapshot,1000);
}
function displayServerSnapshot(result){
  serverSnapshot=result;
  servers=result.servers||[];
  searchError='';
  try{
    if(result.searching)sessionStorage.setItem(searchResumeKey,result.id);
    else sessionStorage.removeItem(searchResumeKey);
  }catch{}
  if(localVisible())drawServers();
}
async function readServerSnapshot(){
  if(document.hidden||searchPending||(!localVisible()&&!serverSnapshot.searching))return;
  stopServerPolling();
  const generation=readGeneration;
  try{
    const result=await serverRequest();
    if(generation===readGeneration)displayServerSnapshot(result);
  }catch(e){
    if(generation===readGeneration)searchError=wrWriterSystem(e.message);
  }finally{
    if(generation===readGeneration){updateServerStatus();scheduleServerPoll();}
  }
}
async function runServerAction(action,body){
  if(searchPending||!localVisible())return;
  if(action==='search'&&(serverSnapshot.searching||checkPending||choosing))return;
  if(action==='cancel'&&(!serverSnapshot.searching||!body.id))return;
  stopServerPolling();
  searchPending=action;
  if(action==='search')try{sessionStorage.setItem(searchResumeKey,'starting');}catch{}
  updateServerStatus();
  try{
    displayServerSnapshot(await serverRequest('/'+action,body));
  }catch(e){
    searchError=wrWriterSystem(e.message);
    // A lost response can hide an accepted start. Reconcile once, never repeat a POST.
    try{
      const latest=await serverRequest();
      if(latest.searching||action==='cancel')displayServerSnapshot(latest);
      else try{sessionStorage.removeItem(searchResumeKey);}catch{}
    }catch{}
  }finally{
    searchPending='';
    updateServerStatus();
    scheduleServerPoll();
  }
}
async function checkSelectedServer(){
  const key=serverKey(selectedServer());
  if(!localVisible()||!key||checkPending||choosing||searchPending||serverSnapshot.searching)return;
  checkPending=true;
  updateServerStatus();
  let result;
  try{
    const check=await serverRequest('/check',{});
    const failed=!check.available||check.model_available===false;
    result={failed,message:wrWriterSystem(check.message)||(failed?serverText('Сервер или модель недоступны','Server or model unavailable'):serverText('Сервер доступен','Server available'))};
  }catch(e){result={failed:true,message:wrWriterSystem(e.message)};}
  finally{
    checkPending=false;
    if(key===serverKey(selectedServer()))checkedSelection=result;
    updateServerStatus();
  }
}
$('lw-server-refresh').onclick=()=>runServerAction('search',{scope:'local'});
$('lw-server-reload').onclick=readServerSnapshot;
$('lw-server-lan').onclick=()=>runServerAction('search',{scope:'lan'});
$('lw-server-cancel').onclick=()=>runServerAction('cancel',{id:serverSnapshot.id});
$('lw-server-check').onclick=checkSelectedServer;
$('lw-server-settings').onclick=()=>{
  const cfg=selectedServer();
  if(!cfg)return;
  $('lw-manual').open=true;
  $('lw-manual-url').value=cfg.base_url;
  $('lw-manual-model').value=cfg.model;
  $('lw-manual-key').value='';
  $('lw-manual-url').focus();
};
document.addEventListener('visibilitychange',()=>{if(document.hidden)stopServerPolling();else readServerSnapshot();});
dialog.addEventListener('close',()=>{showSearchBadge();scheduleServerPoll();});
$('connections-dialog')?.addEventListener('close',showSearchBadge);
try{
  if(sessionStorage.getItem(searchResumeKey)){
    serverSnapshot.searching=true;
    readServerSnapshot();
  }
}catch{}
function drawServers(){const sig=JSON.stringify([servers,snapshot?.settings,choosing]);if(sig===serverSignature)return;serverSignature=sig;const root=$('lw-servers');root.replaceChildren();for(const server of servers){const title=document.createElement('h3');title.textContent=server.name+' · '+new URL(server.base_url).host;root.append(title);if(!server.models.length){const empty=document.createElement('p');empty.textContent=wrWriterSystem(server.message);root.append(empty);}for(const model of server.models){const row=document.createElement('label');row.className='writer-model';const radio=document.createElement('input');radio.type='radio';radio.name='writer-server';radio.checked=snapshot?.settings.provider==='local'&&snapshot.settings.base_url===server.base_url&&snapshot.settings.model===model.id;radio.disabled=choosing;const text=document.createElement('span'),name=document.createElement('strong'),meta=document.createElement('small');name.textContent=model.name||model.id;meta.textContent=model.vision===true?(globalThis.studioEnglish?"Text and images":'Текст и картинки'):model.vision===false?(globalThis.studioEnglish?"Text only":'Только текст'):(globalThis.studioEnglish?"Text · server did not report image support":'Текст · поддержку картинок сервер не сообщил');text.append(name,meta);row.append(radio,text);radio.onchange=async()=>{if(choosing)return;window.studioSettingsInvalidate?.();choosing=true;root.querySelectorAll('input').forEach(x=>x.disabled=true);message((globalThis.studioEnglish?"Connecting ":'Подключаем ')+model.name+'…');try{const response=await fetch('/api/setup/connect',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({base_url:server.base_url,model:model.id})});const result=await response.json();if(!response.ok)throw Error(result.error);checkedSelection=null;if(snapshot)snapshot.settings=result;await poll();message((globalThis.studioEnglish?"Connected ":'Подключена ')+model.name);window.studioShell?.refreshSettings();document.dispatchEvent(new Event('studio:writer-changed'));if(awaitingSelection&&dialog.open)dialog.close();}catch(e){error(e);}finally{choosing=false;serverSignature='';drawServers();updateServerStatus();}};root.append(row);}}}
$('lw-manual-save').onclick=async()=>{
 if(choosing)return;
 const base_url=$('lw-manual-url').value.trim(),model=$('lw-manual-model').value.trim(),key=$('lw-manual-key').value;
 if(!base_url||!model){$('lw-manual-status').textContent=(globalThis.studioEnglish?"Enter the API address and model name from the server settings.":'Введите адрес API и имя модели из настроек сервера.');return;}
 window.studioSettingsInvalidate?.();choosing=true;$('lw-manual-save').disabled=true;$('lw-manual-status').textContent=(globalThis.studioEnglish?"Saving selection…":'Сохраняем выбор…');
 try{
  const body={base_url,model,manual:true};if(key)body.api_key=key;
  const response=await fetch('/api/setup/connect',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal:AbortSignal.timeout(30000)});
  const result=await response.json();if(!response.ok)throw Error(result.error||(globalThis.studioEnglish?"Could not save selection.":'Не удалось сохранить выбор.'));
  checkedSelection=null;if(snapshot)snapshot.settings=result;await poll();drawServers();window.studioShell?.refreshSettings();
  $('lw-manual-status').textContent=(globalThis.studioEnglish?"Saved.":'Сохранено.');
  document.dispatchEvent(new Event('studio:writer-changed'));if(awaitingSelection&&dialog.open)dialog.close();
 }catch(e){$('lw-manual-status').textContent=e.name==='TimeoutError'?(globalThis.studioEnglish?"No response. Check the selection before retrying.":'Нет ответа. Проверьте выбор перед повтором.'):e.message;}
 finally{$('lw-manual-key').value='';choosing=false;$('lw-manual-save').disabled=false;drawServers();updateServerStatus();}
};
const error=e=>{actionError=e.message;$('lw-status').textContent=wrWriterSystem(e.message);$('lw-status').classList.add('writer-error');};
const message=text=>{actionError=null;$('lw-status').textContent=wrWriterSystem(text);$('lw-status').classList.remove('writer-error');};
const selected=()=>catalog.models.find(m=>m.id===snapshot?.settings.builtin_model);
const qwenAdvice=name=>/qwen\s*3[.\-_]?(?:5|8).*27\s*b/i.test(name)?(globalThis.studioEnglish?"Recommended for complex scenes":'Рекомендуем для сложных сцен'):/qwen\s*3[.\-_]?(?:5|8).*9\s*b/i.test(name)?(globalThis.studioEnglish?"For simple scenes. May miss details in complex scenes":'Для простых сцен. В сложных сценах может упускать детали'):'';
let textModelsOpen=false;
function draw(){
 $('lw-models').replaceChildren();const needle=$('lw-search').value.toLocaleLowerCase();
 const textModels=catalog.models.filter(m=>!m.vision&&!m.projector_offer&&m.name.toLocaleLowerCase().includes(needle));
 const textGroup=document.createElement('details');textGroup.className='writer-text-models';textGroup.open=textModelsOpen||textModels.some(m=>m.id===(snapshot?.status.pending_selection?.model||snapshot?.settings.builtin_model));
 const summary=document.createElement('summary');summary.textContent=`${globalThis.studioEnglish?"Without images (":"Без изображений ("}${textModels.length})`;const hint=document.createElement('small');hint.textContent=(globalThis.studioEnglish?"No image encoder connected; suitable for text.":'Нет подключённого энкодера, подходят для текста.');textGroup.append(summary,hint);textGroup.ontoggle=()=>{textModelsOpen=textGroup.open;};
 for(const m of catalog.models.filter(m=>m.name.toLocaleLowerCase().includes(needle)).sort((a,b)=>Number(!!b.mtp)-Number(!!a.mtp)||Number(b.vision&&qwenAdvice(b.name).startsWith((globalThis.studioEnglish?"Recommended":'Рекомендуем')))-Number(a.vision&&qwenAdvice(a.name).startsWith((globalThis.studioEnglish?"Recommended":'Рекомендуем'))))){
  const row=document.createElement('label');row.className='writer-model';const radio=document.createElement('input');radio.type='radio';radio.name='local-writer';radio.value=m.id;radio.checked=snapshot?.status.pending_selection?snapshot.status.pending_selection.model===m.id:snapshot?.settings.provider==='builtin'&&snapshot.settings.builtin_model===m.id;
  const text=document.createElement('span'),name=document.createElement('strong'),meta=document.createElement('small');name.textContent=m.name;meta.textContent=(m.bytes/1024**3).toFixed(1)+(globalThis.studioEnglish?" GB · ":' ГБ · ')+(m.vision?(globalThis.studioEnglish?"With images":'С картинками'):(globalThis.studioEnglish?"Text only":'Только текст'))+(m.mtp?' · MTP':'');text.append(name,meta);if(m.mtp&&m.vision&&qwenAdvice(m.name)){const note=document.createElement('small');note.textContent=qwenAdvice(m.name);text.append(note);}row.append(radio,text);row.dataset.status=snapshot?.status.model_id===m.id?snapshot.status.status:'offline';if(row.dataset.status==='ready')meta.textContent+=(globalThis.studioEnglish?" · ✓ Loaded":' · ✓ Загружена');
  if(m.projector_offer){const offer=m.projector_offer,button=document.createElement('button'),cancel=document.createElement('button'),progress=document.createElement('small');button.type=cancel.type='button';button.className='writer-vision-download';button.dataset.model=m.id;cancel.className='writer-vision-cancel';cancel.dataset.model=m.id;cancel.textContent=(globalThis.studioEnglish?"Stop download":'Остановить скачивание');cancel.hidden=true;const parts=[];if(offer.need_projector)parts.push((globalThis.studioEnglish?"encoder":'энкодер'));if(offer.need_runtime)parts.push((globalThis.studioEnglish?"Prism engine":'движок Prism'));button.textContent=(globalThis.studioEnglish?"Download ":'Докачать ')+parts.join((globalThis.studioEnglish?" and ":' и '))+' · '+(offer.download_bytes/1e9).toFixed(2)+(globalThis.studioEnglish?" GB":' ГБ');progress.className='writer-vision-progress';progress.dataset.model=m.id;button.onclick=async e=>{e.preventDefault();e.stopPropagation();button.disabled=true;try{message((globalThis.studioEnglish?"Preparing download for ":'Подготавливаем загрузку для ')+m.name+'…');await api('vision-download',{model:m.id});await poll();}catch(e){error(e);button.disabled=false;}};cancel.onclick=async e=>{e.preventDefault();e.stopPropagation();try{await api('download-cancel',{});await poll();}catch(e){error(e);}};text.append(button,cancel,progress);}
  if(!m.mtp&&radio.checked){
   const tip=document.createElement('small');tip.setAttribute('role','status');
   tip.textContent=globalThis.studioEnglish?'No MTP detected in this model. For faster writing, choose a model with MTP. On some systems it can be about twice as fast.':'У этой модели не найден MTP. Для более быстрой работы выбирайте модели с MTP. На некоторых системах они пишут примерно вдвое быстрее.';text.append(tip);
  }
  radio.onclick=async()=>{if(choosing||optionsSaving||((snapshot?.status.pending_selection?.model||snapshot?.settings.builtin_model)===m.id&&snapshot?.settings.provider==='builtin'))return;choosing=true;paintDisabled();message((globalThis.studioEnglish?"Selecting ":'Выбираем ')+m.name);try{await api('select',{model:m.id});await poll();window.studioShell?.refreshSettings();}catch(e){error(e);}finally{choosing=false;draw();}};(textModels.includes(m)?textGroup:$('lw-models')).append(row);
 }
 if(textModels.length)$('lw-models').append(textGroup);
 if(!catalog.models.length){const p=document.createElement('p');p.textContent=(globalThis.studioEnglish?"No models found yet. Download a model or choose a GGUF folder.":'Модели пока не найдены. Скачайте модель или укажите папку GGUF.');$('lw-models').append(p);}
 drawReasoning();paintDisabled();
}
function drawRuntime(){
 const variants=catalog.runtime_variants||[{id:'standard',label:(globalThis.studioEnglish?"Official llama.cpp":'Официальный llama.cpp'),description:(globalThis.studioEnglish?"Standard writer engine.":'Штатный движок сценариста.'),available:catalog.runtime||{}}],control=$('lw-engine');
 const signature=JSON.stringify(variants);if(control.dataset.options!==signature){control.replaceChildren(...variants.map(x=>new Option(x.label+(x.id==='standard'&&x.release?' · '+x.release:''),x.id)));control.dataset.options=signature;}
 if(!optionsSaving)control.value=snapshot?.settings.builtin_runtime||'auto';
 const info=variants.find(x=>x.id===control.value),kind=$('lw-device').value==='cpu'||!catalog.gpus.length?'cpu':'cuda';
 $('lw-engine-hint').textContent=info?.description||'';$('lw-runtime').hidden=!!info?.available?.[kind];
}
function patch(){const device=$('lw-device').value;return {builtin_runtime:$('lw-engine').value||'auto',...($('lw-kv').value==='auto'?{builtin_kv_auto:true}:{builtin_kv_auto:false,builtin_kv_cache:$('lw-kv').value}),builtin_keep_loaded:$('lw-keep').checked,builtin_reasoning_budget:Number($('lw-thinking-budget').value),builtin_prompt_reasoning_budget:Number($('lw-prompt-thinking-budget').value),...($('lw-context').value==='auto'?{builtin_context_auto:true}:{builtin_context:Number($('lw-context').value),builtin_context_auto:false}),builtin_devices:device==='choose'?[...$('lw-gpus').querySelectorAll('input:checked')].map(x=>x.value):device.startsWith('GPU-')?[device]:device};}
function showDeviceDefaults(){
 const gpus=(catalog.gpus||[]).filter(g=>g.uuid);
 const free=g=>(g.memory_total_mb||0)-(g.memory_used_mb||0);
 const preferred=gpus.slice().sort((a,b)=>free(b)-free(a))[0];
 const device=$('lw-device'),en=globalThis.studioEnglish;
 const short=g=>g.name.replace(/^NVIDIA (GeForce )?/,'').replace(/ Laptop GPU$/,'');
 device.querySelector('[value=auto]').textContent=(en?'Auto':'Авто')+(preferred?' · '+short(preferred):'');
 const ids=Array.from($('lw-gpus').querySelectorAll('input:checked'),x=>x.value);
 const chosen=device.value==='auto'?(preferred?[preferred]:[]):gpus.filter(g=>device.value==='choose'?ids.includes(g.uuid):device.value===g.uuid);
 const q4=chosen.some(g=>g.memory_total_mb>0&&g.memory_total_mb<16384);
 $('lw-kv').querySelector('[value=auto]').textContent=(en?'Auto':'Авто')+' · '+(q4?'Q4':'Q8');
}
function settings(){const s=snapshot?.settings;if(!s)return;drawReasoning();$('lw-keep').checked=s.builtin_keep_loaded;$('lw-thinking-budget').value=String(s.builtin_reasoning_budget??1000);$('lw-prompt-thinking-budget').value=String(s.builtin_prompt_reasoning_budget??s.builtin_reasoning_budget??1500);const context=$('lw-context'),chosen=s.builtin_context_auto===true||s.builtin_context===0?'auto':String(s.builtin_context??32768);if(chosen!=='auto'&&![...context.options].some(o=>o.value===chosen))context.add(new Option(Number(chosen).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU')+(globalThis.studioEnglish?" tokens":' токенов'),chosen));context.value=chosen;$('lw-kv').value=s.builtin_kv_auto?'auto':s.builtin_kv_cache||'q8_0';const devices=s.builtin_devices;if(Array.isArray(devices)&&devices.length===1&&![...$('lw-device').options].some(o=>o.value===devices[0]))$('lw-device').add(new Option((globalThis.studioEnglish?"Unavailable GPU · ":'Недоступная видеокарта · ')+devices[0],devices[0]),$('lw-device').querySelector('[value=choose]'));const single=Array.isArray(devices)&&devices.length===1;$('lw-device').value=single?devices[0]:Array.isArray(devices)?'choose':devices;$('lw-gpus').hidden=$('lw-device').value!=='choose';for(const x of $('lw-gpus').querySelectorAll('input'))x.checked=Array.isArray(devices)&&devices.includes(x.value);showDeviceDefaults();}
function paintDisabled(){const s=snapshot?.status||{},locked=optionsSaving||choosing||!!s.busy,missing=$('lw-device').value==='choose'&&!$('lw-gpus').querySelector('input:checked');for(const x of $('lw-models').querySelectorAll('input'))x.disabled=optionsSaving||choosing||missing;$('lw-load').disabled=locked||missing||s.status==='ready'||snapshot?.settings.provider!=='builtin'||!selected();$('lw-unload').disabled=locked||s.status!=='ready';for(const x of [$('lw-engine'),$('lw-kv'),$('lw-keep'),$('lw-context'),$('lw-thinking-budget'),$('lw-prompt-thinking-budget'),$('lw-device'),...$('lw-gpus').querySelectorAll('input')])x.disabled=locked;}
async function save(){showDeviceDefaults();if(optionsSaving){pendingSave=true;return;}const values=patch();optionsSaving=true;actionError=null;paintDisabled();try{await api('options',values);snapshot=await api('status');}catch(e){error(e);settings();}finally{optionsSaving=false;draw();await poll();paintDisabled();if(pendingSave){pendingSave=false;await save();}}}
for(const id of ['lw-engine','lw-kv','lw-keep','lw-context','lw-thinking-budget','lw-prompt-thinking-budget'])$(id).onchange=()=>{if($('lw-thinking-budget').reportValidity()&&$('lw-prompt-thinking-budget').reportValidity())save();};
$('lw-device').onchange=()=>{$('lw-gpus').hidden=$('lw-device').value!=='choose';if($('lw-device').value!=='choose')save();else{const devices=snapshot?.settings.builtin_devices;for(const x of $('lw-gpus').querySelectorAll('input'))x.checked=Array.isArray(devices)&&devices.includes(x.value);paintDisabled();}};
async function refresh(){
 if(loading)return;loading=true;actionError=null;
 try{catalog=await api('models');$('lw-gpus').replaceChildren();for(const o of [...$('lw-device').options])if(o.value.startsWith('GPU-'))o.remove();for(const g of catalog.gpus){if(!g.uuid)continue;$('lw-device').add(new Option(g.name,g.uuid),$('lw-device').querySelector('[value=choose]'));const l=document.createElement('label');l.className='check-inline';const x=document.createElement('input');x.type='checkbox';x.value=g.uuid;x.onchange=()=>{if($('lw-gpus').querySelector('input:checked'))save();else paintDisabled();};l.append(x,document.createTextNode(g.name));$('lw-gpus').append(l);}
  const previous=$('lw-preset').value;$('lw-preset').replaceChildren();catalog.presets.map((p,i)=>({p,i})).sort((a,b)=>Number(qwenAdvice(b.p.name).startsWith((globalThis.studioEnglish?"Recommended":'Рекомендуем')))-Number(qwenAdvice(a.p.name).startsWith((globalThis.studioEnglish?"Recommended":'Рекомендуем')))).forEach(({p,i})=>$('lw-preset').append(new Option(p.name+(qwenAdvice(p.name)?' · '+qwenAdvice(p.name):''),String(i))));(catalog.saved_repositories||[]).forEach((repo,i)=>$('lw-preset').append(new Option((globalThis.studioEnglish?"My · ":'Мой · ')+repo,'saved:'+i)));$('lw-preset').append(new Option((globalThis.studioEnglish?"Other repository…":'Другой репозиторий…'),'custom'));if([...$('lw-preset').options].some(o=>o.value===previous))$('lw-preset').value=previous;
  await poll();settings();drawRuntime();draw();
 }catch(e){error(e);}finally{loading=false;}
}
async function poll(){
 if(polling)return;polling=true;
 try{const before=snapshot;snapshot=await api('status');const s=snapshot.status;
  if(snapshot.settings.provider==='builtin'&&snapshot.settings.builtin_model){const name=s.name||selected()?.name||(globalThis.studioEnglish?"Local model":'Локальная модель');header.textContent=(globalThis.studioEnglish?"Writer · ":'Сценарист · ')+name;header.title=name;header.dataset.status=s.status;header.classList.add('active-writer');$('quick-model').hidden=true;$('quick-effort').hidden=true;
   if(dialog.open&&!actionError)message(s.status==='ready'?(s.busy?(globalThis.studioEnglish?"Writing script":'Пишет сценарий'):(globalThis.studioEnglish?"Ready":'Готова')+(s.mtp?(globalThis.studioEnglish?" · MTP enabled":' · MTP включён'):'')):s.status==='loading'?(globalThis.studioEnglish?"Loading…":'Загружается…'):s.status==='error'?s.message:(globalThis.studioEnglish?"Selected · will load when needed":'Выбрана · загрузится, когда понадобится'));
  }else{const cfg=snapshot.settings,configured=cfg.provider==='chatgpt'?!!cfg.codex_model:cfg.provider!=='builtin'&&!!cfg.model;header.textContent=configured?(globalThis.studioEnglish?"Writer · ":'Сценарист · ')+(cfg.provider==='chatgpt'?'ChatGPT':cfg.model):(globalThis.studioEnglish?"Choose a writer":'Выбрать сценариста');header.title=configured?(globalThis.studioEnglish?"Selected: ":'Выбран: ')+(cfg.provider==='chatgpt'?'ChatGPT':cfg.model)+(globalThis.studioEnglish?" · availability checked when used":' · доступность проверяется при обращении'):(globalThis.studioEnglish?"Choose a writer":'Выберите сценариста');header.classList.toggle('active-writer',configured);header.dataset.status=configured?'selected':'offline';$('quick-model').hidden=cfg.provider!=='chatgpt';$('quick-effort').hidden=cfg.provider!=='chatgpt';}
  if(dialog.open&&(before?.settings.builtin_model!==snapshot.settings.builtin_model||before?.status.status!==s.status||before?.status.model_id!==s.model_id||before?.status.pending_selection?.model!==s.pending_selection?.model))draw();
  const loaded=$('lw-loaded-status');loaded.dataset.status=s.status;const actual=s.actual_gpus?.length?s.actual_gpus.join(', '):s.gpus?.join(', ')||(globalThis.studioEnglish?"CPU":'процессор');const unverified=s.status==='ready'&&s.device_verified===false?(globalThis.studioEnglish?" · GPU unconfirmed":' · карта не подтверждена'):'';const stopped=s.status==='offline'&&s.last_stop_reason?' · '+wrWriterSystem(s.last_stop_reason):'';loaded.textContent=s.status==='ready'?(globalThis.studioEnglish?"✓ Model loaded":'✓ Модель загружена')+(s.busy?(globalThis.studioEnglish?" · running":' · работает'):(globalThis.studioEnglish?" · ready":' · готова к работе'))+' — '+(s.name||selected()?.name||'')+' · '+actual+(s.auto_selected?(globalThis.studioEnglish?" · auto":' · авто'):'')+unverified:s.status==='loading'?(globalThis.studioEnglish?"◉ Loading — ":'◉ Загружается — ')+(s.name||selected()?.name||'')+' · '+actual+(s.auto_selected?(globalThis.studioEnglish?" · auto":' · авто'):''):s.status==='error'?(globalThis.studioEnglish?"Loading error: ":'Ошибка загрузки: ')+wrWriterSystem(s.message):(globalThis.studioEnglish?"Model unloaded":'Модель выгружена')+stopped+(selected()?(globalThis.studioEnglish?" · will load on request":' · загрузится при обращении'):(globalThis.studioEnglish?" · select a model":' · выберите модель'));
  if(s.pending_selection){loaded.textContent+=(globalThis.studioEnglish?" · Selected ":' · Выбрана ')+s.pending_selection.name+(globalThis.studioEnglish?"; will load when the writer and a suitable GPU are free.":'; загрузится, когда освободится сценарист и подходящая карта.');}
  if(s.status==='ready'&&s.kv_cache)loaded.textContent+=' · KV '+s.kv_cache.toUpperCase();
  if(s.status==='ready'&&s.runtime_label)loaded.textContent+=' · '+s.runtime_label;
  if(s.status==='ready'){
   if(s.actual_gpus?.length&&s.device_verified)loaded.textContent+=' · CUDA';
   loaded.textContent+=s.mtp?(globalThis.studioEnglish?' · MTP requested':' · запуск с MTP'):(globalThis.studioEnglish?' · no MTP':' · без MTP');
   if(s.runtime_route==='cu128')loaded.textContent+=globalThis.studioEnglish?' · CUDA 12.8 compatibility':' · совместимость с CUDA 12.8';
  }
  if(s.runtime_fallback_reason)loaded.textContent+=(globalThis.studioEnglish?" · switching to official engine: ":' · переход на официальный движок: ')+s.runtime_fallback_reason;
  const contextStatus=$('lw-context-status'),actualContext=Number(s.context),modelMax=Number(s.context_model_max),fallback=s.context_fallback_reason;
  contextStatus.textContent=s.status==='ready'&&Number.isFinite(actualContext)&&actualContext>0?(globalThis.studioEnglish?"Loaded context: ":'Загруженный контекст: ')+actualContext.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU')+(globalThis.studioEnglish?" tokens":' токенов')+(Number.isFinite(modelMax)&&modelMax>0?(globalThis.studioEnglish?" · model limit: ":' · предел модели: ')+modelMax.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU'):'')+(fallback?' · '+fallback:'')+'.':s.status==='loading'&&Number(s.context_attempt)>0?(globalThis.studioEnglish?"Selecting context: trying ":'Подбираем контекст: пробуем ')+Number(s.context_attempt).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU')+(globalThis.studioEnglish?" tokens":' токенов')+(fallback?' · '+fallback:'')+'.':(globalThis.studioEnglish?"Actual context appears after the model loads.":'Фактический контекст появится после загрузки модели.');
  if(s.status==='ready'&&Number.isFinite(actualContext)&&actualContext>0)loaded.textContent+=(globalThis.studioEnglish?" · context ":' · контекст ')+actualContext.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU')+(globalThis.studioEnglish?" tokens":' токенов')+(fallback?' · '+fallback:'');
  liveProgress.textContent=window.studioWriterProgress?.(s.progress)||'';liveProgress.hidden=!s.busy||!liveProgress.textContent;
  const d=snapshot.downloads,active=['downloading','verifying','cancelling'].includes(d.status);$('lw-download-cancel').hidden=!active;$('lw-download').disabled=active||!repoPlan||!$('lw-file').value||!$('lw-projector').value;$('lw-runtime').disabled=active;$('lw-download-status').textContent=d.status==='idle'?'':wrWriterSystem(d.message)+(d.total_bytes?' · '+Math.round(d.bytes/d.total_bytes*100)+'%':'');
  for(const button of $('lw-models').querySelectorAll('.writer-vision-download')){
    button.disabled=active;
    button.hidden=active||guidedWriterBusy();
  }
  for(const cancel of $('lw-models').querySelectorAll('.writer-vision-cancel'))cancel.hidden=!active||cancel.dataset.model!==d.vision_model_id;
  for(const status of $('lw-models').querySelectorAll('.writer-vision-progress'))status.textContent=status.dataset.model===d.vision_model_id&&d.status!=='idle'?wrWriterSystem(d.message||'')+(d.total_bytes?' · '+Math.round(d.bytes/d.total_bytes*100)+'%':'')+(d.bytes_per_second>0?' · '+(d.bytes_per_second/1e6).toFixed(1)+(globalThis.studioEnglish?" MB/s":' МБ/с'):''):'';
  if(['completed','error','cancelled'].includes(d.status)&&before?.downloads.status!==d.status&&dialog.open)queueMicrotask(refresh);
  drawReasoning();drawRuntime();paintDisabled();if(localVisible()){updateServerStatus();drawServers();}size();
 }catch(e){if(dialog.open)error(e);}finally{polling=false;}
}
async function open(){window.dispatchEvent(new Event('studio:check-transfers'));if(!snapshot)await poll();if(!dialog.open){const cfg=snapshot?.settings;if(cfg?.provider==='local'){$('lw-manual-url').value=cfg.base_url||'';$('lw-manual-model').value=cfg.model||'';}$('lw-manual-status').textContent='';dialog.showModal();}dialog.scrollTop=0;const cfg=snapshot?.settings,cloud=['chatgpt','openai','deepseek','openrouter','compatible'].includes(cfg?.provider)&&(cfg.provider==='chatgpt'?!!cfg.codex_model:!!cfg.model);await setSource(cfg?.provider==='builtin'?'builtin':cloud?'cloud':'local');if(source==='local'&&!cfg?.model)await refresh();}
header.onclick=open;$('lw-close').onclick=()=>{dialog.close();document.dispatchEvent(new Event('studio:writer-changed'));};dialog.addEventListener('close',()=>{placeCloudForm(false);$('lw-manual-key').value='';});$('lw-refresh').onclick=refresh;$('lw-search').oninput=draw;
$('lw-unload').onclick=async()=>{try{await api('unload',{});await poll();}catch(e){error(e);}};
$('lw-load').onclick=async()=>{try{await api('load',{});await poll();}catch(e){error(e);}};
async function scanFolder(path){$('lw-folder-status').textContent=(globalThis.studioEnglish?"Searching for GGUF models…":'Ищем GGUF-модели…');$('lw-add-folder').disabled=$('lw-browse').disabled=true;try{const result=await api('scan',{path});await refresh();$('lw-folder-status').textContent=result.models.length?(globalThis.studioEnglish?"Models found: ":'Найдено моделей: ')+result.models.length+(globalThis.studioEnglish?". Choose one from the list.":'. Выберите нужную в списке.'):(globalThis.studioEnglish?"No suitable GGUF models found in this folder. Choose a model file, not an mmproj.":'В этой папке не найдены подходящие GGUF-модели. Выберите файл модели, а не mmproj.');}catch(e){$('lw-folder-status').textContent=wrWriterSystem(e.message);}finally{$('lw-add-folder').disabled=$('lw-browse').disabled=false;}}
$('lw-add-folder').onclick=()=>scanFolder($('lw-folder').value.trim());
$('lw-browse').onclick=async()=>{$('lw-folder-status').textContent=(globalThis.studioEnglish?"Choose a GGUF file in the Windows dialog.":'Выберите файл GGUF в окне Windows.');try{const chosen=await api('browse',{});if(chosen.path){$('lw-folder').value=chosen.path;await scanFolder(chosen.path);}else $('lw-folder-status').textContent=(globalThis.studioEnglish?"Selection cancelled.":'Выбор отменён.');}catch(e){$('lw-folder-status').textContent=wrWriterSystem(e.message);}};
$('lw-runtime').onclick=async()=>{try{await api('runtime',{kind:$('lw-device').value==='cpu'||!catalog.gpus.length?'cpu':'cuda',variant:$('lw-engine').value||'standard'});await poll();}catch(e){error(e);}};
$('settings-open').onclick=()=>{$('studio-settings-dialog')?.close();open();};
let repoRequest=0;
function clearRepoPlan(){repoRequest++;repoPlan=null;$('lw-download-options').hidden=true;}
$('lw-preset').onchange=()=>{
 const v=$('lw-preset').value;
 $('lw-custom-label').hidden=v!=='custom';
 $('lw-repo-save').hidden=v!=='custom';
 $('lw-repo-remove').hidden=!v.startsWith('saved:');
 clearRepoPlan();
};
$('lw-repo').oninput=clearRepoPlan;
$('lw-repo-save').onclick=async()=>{
 try{
  const result=await api('repository-save',{repo:$('lw-repo').value.trim()});
  catalog.saved_repositories=result.repositories;
  await refresh();
  $('lw-preset').value='saved:'+catalog.saved_repositories.findIndex(r=>r.toLowerCase()===result.repo.toLowerCase());
  $('lw-preset').onchange();
  $('lw-download-status').textContent=(globalThis.studioEnglish?"Repository saved. Choose variants to download.":'Репозиторий сохранён. Выберите варианты для скачивания.');
 }catch(e){error(e);}
};
$('lw-repo-remove').onclick=async()=>{
 try{
  const i=Number($('lw-preset').value.slice(6));
  await api('repository-remove',{repo:catalog.saved_repositories[i]});
  $('lw-preset').value='';await refresh();$('lw-preset').onchange();
  $('lw-download-status').textContent=(globalThis.studioEnglish?"Repository removed from the list; model files were kept.":'Репозиторий удалён из списка; файлы моделей сохранены.');
 }catch(e){error(e);}
};
$('lw-files').onclick=async()=>{
 const request=++repoRequest,choice=$('lw-preset').value;
 const preset=/^\d+$/.test(choice)?catalog.presets[Number(choice)]:null;
 const repo=choice==='custom'?$('lw-repo').value.trim():choice.startsWith('saved:')?catalog.saved_repositories[Number(choice.slice(6))]:preset.repo;
 $('lw-files').disabled=true;repoPlan=null;$('lw-download-options').hidden=true;
 try{
  const plan=await api('repository',{repo});
  if(request!==repoRequest)return;
  repoPlan=plan;
  $('lw-file').replaceChildren(new Option((globalThis.studioEnglish?"Choose GGUF":'Выберите GGUF'),''));
  $('lw-projector').replaceChildren(new Option((globalThis.studioEnglish?"Choose vision encoder":'Выберите vision-энкодер'),''),new Option((globalThis.studioEnglish?"Text only · no encoder":'Только текст · без энкодера'),'text-only'));
  const projectors=[];
  for(const f of plan.files){
   if(/fastmtp/i.test(f.name))continue;
   const isProjector=/mmproj|projector/i.test(f.name);
   if(isProjector)projectors.push(f.name);
   $(isProjector?'lw-projector':'lw-file').append(new Option(f.name+' · '+(f.bytes/1024**3).toFixed(1)+(globalThis.studioEnglish?" GB":' ГБ'),f.name));
  }
  if(preset){
   $('lw-file').value=preset.file;$('lw-projector').value=preset.projector;
   if(!$('lw-file').value||!$('lw-projector').value)$('lw-download-status').textContent=(globalThis.studioEnglish?"Selected file pair is unavailable. Choose available files or another source.":'Выбранная пара файлов недоступна. Выберите доступные файлы или другой источник.');
  }else if(projectors.length===1)$('lw-projector').value=projectors[0];
  $('lw-download-options').hidden=false;size();
 }catch(e){if(request===repoRequest){repoPlan=null;error(e);}}
 finally{$('lw-files').disabled=false;}
};
function guidedWriterBusy(){
 const w=window.studioSetupState?.writer;
 return ['queued','running','cancelling'].includes(w?.status);
}
function writerReservation(repo,names){
 const w=window.studioSetupState?.writer;
 const same=(a,b)=>!!a&&a.toLowerCase()===b?.toLowerCase();
 const includes=(source,files)=>same(repo,source)&&!!names[0]&&files?.some(f=>same(f,names[0]));
 if((w?.external_active&&includes(w.external_repo,w.external_files))||
    (guidedWriterBusy()&&includes(w.repo,w.files)))
   return globalThis.studioEnglish?'Already in the download queue':'Уже в очереди загрузки';
 if(['cancelled','error','completed_with_warnings'].includes(w?.status)&&includes(w.repo,w.files))
   return globalThis.studioEnglish?'Resume in Studio setup':'Продолжите в настройке Studio';
 const installed=w?.options?.some(o=>o.remaining_bytes===0&&includes(o.repo,o.files)&&
   names.filter(n=>n&&n!=='text-only').every(n=>o.files.some(f=>same(f,n))));
 if(installed)return globalThis.studioEnglish?'Already installed':'Уже установлено';
 return '';
}
window.addEventListener('studio:setup-transfers',size);
function size(){
 const active=window.studioSetupState?.writer?.external_active||['downloading','verifying','cancelling'].includes(snapshot?.downloads?.status);
 // Preserve the expanded catalog and the selected files. A guide-owned
 // transfer is paused/resumed in the guide, including between its two files.
 const guided=guidedWriterBusy();
 if(guided)$('lw-download-cancel').hidden=true;
 for(const opt of $('lw-preset').options){
   const preset=catalog?.presets?.[Number(opt.value)];
   if(!preset)continue;
   const reason=writerReservation(preset.repo,[preset.file,preset.projector]);
   opt.dataset.label??=opt.textContent;
   const label=reason?preset.name+' · '+reason:opt.dataset.label;
   if(opt.textContent!==label)opt.textContent=label;
 }
 if(!repoPlan)return;
 const names=[$('lw-file').value,$('lw-projector').value],missing=!names[0]||!names[1];
 const reason=writerReservation(repoPlan.repo,names);
 $('lw-download').hidden=active||guided||!!reason;
 $('lw-download').disabled=missing||$('lw-download').hidden;
 if($('lw-download').hidden){
   $('lw-size').textContent=reason||(globalThis.studioEnglish?'A download is in progress.':'Загрузка уже идёт.');
   return;
 }
 $('lw-size').textContent=missing?(globalThis.studioEnglish?"Choose a model and vision encoder, or explicitly select text-only mode.":'Выберите модель и vision-энкодер или явно укажите режим только текста.'):(globalThis.studioEnglish?"Download ":'Скачать ')+(repoPlan.files.filter(x=>names.includes(x.name)).reduce((n,x)=>n+x.bytes,0)/1024**3).toFixed(1)+(globalThis.studioEnglish?" GB":' ГБ');
}
$('lw-file').onchange=size;$('lw-projector').onchange=size;
$('lw-download').onclick=async()=>{
 size();
 if(!repoPlan||$('lw-download').disabled)return;
 $('lw-download').disabled=true;
 try{
  await api('download',{repo:repoPlan.repo,files:[$('lw-file').value,$('lw-projector').value].filter(x=>x&&x!=='text-only')});
  window.dispatchEvent(new Event('studio:check-transfers'));
  await poll();
 }catch(e){error(e);size();}
};
$('lw-download-cancel').onclick=async()=>{try{await api('download-cancel',{});await poll();}catch(e){error(e);}};
const providerChange=$('provider').onchange;$('provider').onchange=()=>{providerChange();if($('provider').value==='builtin'){$('settings-dialog').close();open();}};
window.localWriter={visionStatus(){const cfg=snapshot?.settings;if(cfg?.provider==='local')return servers.find(s=>s.base_url===cfg.base_url)?.models.find(m=>m.id===cfg.model)?.vision;return undefined;},async ensure(){const configured=cfg=>(cfg.provider==='builtin'&&cfg.builtin_model)||(cfg.provider==='chatgpt'&&cfg.codex_model)||(!['builtin','chatgpt'].includes(cfg.provider)&&cfg.model);if(snapshot?.settings&&configured(snapshot.settings))return;const r=await (window.studioSettingsRead?.()||fetch('/api/settings'));if(!r.ok)throw Error((globalThis.studioEnglish?"Could not read writer settings.":'Не удалось прочитать настройки сценариста.'));if(configured(await r.json()))return;window.studioShell?.setWriterSelectionPending(true);awaitingSelection=true;try{const closed=new Promise(resolve=>dialog.addEventListener('close',resolve,{once:true}));await open();await closed;const latest=await (window.studioSettingsRead?.()||fetch('/api/settings'));if(!latest.ok||!configured(await latest.json()))throw Error((globalThis.studioEnglish?"Choose a writer and retry. Your text was saved.":'Выберите сценариста и повторите действие. Ваш текст сохранён.'));}finally{awaitingSelection=false;window.studioShell?.setWriterSelectionPending(false);}},open,settingsPatch:patch,cloudOpen:()=>dialog.open&&source==='cloud',close:()=>{dialog.close();document.dispatchEvent(new Event('studio:writer-changed'));}};
async function tick(){if(!document.hidden)await poll();setTimeout(tick,1500);}tick();
})();
