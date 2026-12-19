'use strict';
const wrProgressSystem = value => globalThis.studioMessage?.(value) ?? value;
// One progress surface for all workspaces; percentages belong to a stage.
(function(){
const active=job=>['queued','running','cancelling'].includes(job?.status);
function writerDetails(progress){
  if(!progress)return '';
  const phases={loading:(globalThis.studioEnglish?"Loading writer model":'Загрузка модели сценариста'),processing:(globalThis.studioEnglish?"Processing request and references":'Обработка запроса и референсов'),generating:(globalThis.studioEnglish?"Generating response, including reasoning":'Генерация ответа, включая размышления'),completed:(globalThis.studioEnglish?"Writer response ready":'Ответ сценариста готов'),error:(globalThis.studioEnglish?"Writer request failed":'Запрос сценариста завершился с ошибкой')};
  const parts=[phases[progress.phase]||(globalThis.studioEnglish?"Writer is working":'Сценарист работает')];
  if(progress.devices?.length)parts.push(progress.devices.join(' + '));
  else if(progress.cpu)parts.push('CPU');
  if(progress.kv_cache)parts.push('KV '+progress.kv_cache.toUpperCase());
  if(progress.context)parts.push((globalThis.studioEnglish?'Context ':'Контекст ')+progress.context.toLocaleString(globalThis.studioEnglish?'en-US':'ru-RU'));
  if(Number.isFinite(progress.generated_tokens))parts.push(progress.generated_tokens.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU')+(globalThis.studioEnglish?" tokens":' токенов'));
  if(Number.isFinite(progress.tokens_per_second))parts.push(progress.tokens_per_second.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU',{maximumFractionDigits:1})+(globalThis.studioEnglish?" tok/s":' ток/с'));
  else if(progress.phase==='generating')parts.push((globalThis.studioEnglish?"Speed unavailable":'Скорость пока недоступна'));
  if(Number.isFinite(progress.elapsed_seconds)){const s=Math.floor(progress.elapsed_seconds);parts.push((globalThis.studioEnglish?"Request: ":'Запрос: ')+Math.floor(s/60)+(globalThis.studioEnglish?" min ":' мин ')+s%60+(globalThis.studioEnglish?" s":' с'));}
  if(progress.mtp)parts.push((globalThis.studioEnglish?"MTP enabled":'MTP включён'));
  if(progress.phase==='generating'&&progress.seconds_without_tokens>=15)parts.push((globalThis.studioEnglish?"No new tokens for ":'Нет новых токенов ')+Math.floor(progress.seconds_without_tokens)+(globalThis.studioEnglish?" s":' с'));
  if(progress.phase==='generating'&&progress.metrics_available===false)parts.push((globalThis.studioEnglish?"Metrics temporarily unavailable":'Метрики временно недоступны'));
  else if(progress.phase==='processing'&&progress.metrics_available===false&&progress.elapsed_seconds>=3)parts.push((globalThis.studioEnglish?"Engine has not reported token count":'Движок пока не сообщил число токенов'));
  return parts.join(' · ');
}
function describe(job,now=Date.now()){
  const names={queued:(globalThis.studioEnglish?"Queued":'В очереди'),running:(globalThis.studioEnglish?"Running":'Выполняется'),cancelling:(globalThis.studioEnglish?"Stopping":'Останавливается'),completed:(globalThis.studioEnglish?"Done":'Готово'),failed:(globalThis.studioEnglish?"Error":'Ошибка'),interrupted:(globalThis.studioEnglish?"Interrupted":'Прервано'),cancelled:(globalThis.studioEnglish?"Stopped":'Остановлено')};
  const workspace={clip_edit:(globalThis.studioEnglish?"AI video editor":'АИ-видеоредактор'),audio:(globalThis.studioEnglish?"Audio":'Аудио'),video:(globalThis.studioEnglish?"Video":'Видео'),refmod:(globalThis.studioEnglish?"Characters":'Персонажи')}[job.workspace]||'Studio';
  const details=[];
  if(job.kind==='continuous_video'&&Number.isFinite(job.scene_index)&&job.scene_count)details.push(`${globalThis.studioEnglish?"Part ":"Часть "}${job.scene_index+1}${globalThis.studioEnglish?" of ":" из "}${job.scene_count}`);
  if(job.generation_mode?.text)details.push(job.generation_mode.text);
  if(job.generation_mode?.references?.length)details.push(job.generation_mode.references.map(r=>[r.label,r.role].filter(Boolean).join(' = ')).join(', '));
  const config=job.generation,short=name=>String(name).replaceAll('\\','/').split('/').pop().replace(/\.safetensors$/i,'');
  const generation=config?.model?['H3: '+short(config.model),Number.isFinite(config.steps)?config.steps+(globalThis.studioEnglish?" steps":' шагов'):'',config.lora?'LoRA: '+short(config.lora)+' ×'+config.lora_strength:(globalThis.studioEnglish?"No acceleration LoRA":'Без ускоряющей LoRA'),config.extra_loras?.length?(globalThis.studioEnglish?"Extra: ":'Доп.: ')+config.extra_loras.map(x=>short(x.name)+' ×'+x.strength).join(', '):config.extra_lora?(globalThis.studioEnglish?"Extra: ":'Доп.: ')+short(config.extra_lora.name)+' ×'+config.extra_lora.strength:''].filter(Boolean).join(' · '):'';
  if(active(job)&&job.writer_waiting){
    const elapsed=Math.max(0,Math.floor((now-Date.parse(job.writer_started_at))/1000));
    details.push(job.writer_progress?writerDetails(job.writer_progress):elapsed>=300?(globalThis.studioEnglish?"The writer is taking longer than usual. You can stop waiting and change the request.":'Сценарист отвечает дольше обычного. Можно остановить ожидание и изменить запрос.'):(globalThis.studioEnglish?"Waiting for the writer response. You can stop waiting.":'Ждём готовый ответ сценариста. Можно остановить ожидание.'));
    if(job.writer_timeout_seconds)details.push(`${globalThis.studioEnglish?"Single request limit: ":"Лимит одного запроса: "}${Math.round(job.writer_timeout_seconds/60)}${globalThis.studioEnglish?" min":" мин"}`);
  }
  const stage=job.stage&&job.stage!=='download_vae'?wrProgressSystem(job.stage):'';
  const normalize=x=>String(x||'').trim().replace(/[. …]+$/u,'').toLowerCase();
  if(stage&&normalize(stage)!==normalize(wrProgressSystem(job.message||'')))details.push(stage);
  details.push(...(job.warnings||[]).map(wrProgressSystem));
  const lastEvent=Date.parse(job.progress_updated_at||job.submit_started_at||job.created_at);
  const quietSeconds=Number.isFinite(lastEvent)?Math.max(0,Math.floor((now-lastEvent)/1000)):0;
  if(active(job)&&job.submitted&&quietSeconds>=120&&!job.engine_error)details.push(`${globalThis.studioEnglish?"No progress update for ":"Нет нового сигнала прогресса "}${Math.floor(quietSeconds/60)}${globalThis.studioEnglish?" min. Loading or offloading to RAM may take time; this alone is not an OOM. You can stop waiting.":" мин. Долгая загрузка или выгрузка в RAM возможна; это само по себе не OOM. Можно остановить ожидание."}`);
  const cancellingSince=Date.parse(job.cancel_requested_at||job.updated_at);
  const forceStop=job.owned&&job.submitted&&((job.status==='cancelling'&&now-cancellingSince>=15000)||job.status==='interrupted');
  if(Number.isFinite(job.step)&&Number.isFinite(job.steps)&&job.steps>0)details.push(`${globalThis.studioEnglish?"Step ":"Шаг "}${job.step}${globalThis.studioEnglish?" of ":" из "}${job.steps}`);
  if(active(job)&&job.stage!=='download_vae'&&Number.isFinite(job.progress))details.push(`${Math.round(Math.max(0,Math.min(1,job.progress))*100)}${globalThis.studioEnglish?"% of current stage":"% текущего этапа"}`);
  const started=Date.parse(job.created_at),ended=active(job)?now:Date.parse(job.updated_at);
  if(Number.isFinite(started)&&Number.isFinite(ended)){
    const seconds=Math.max(0,Math.floor((ended-started)/1000));details.push(`${Math.floor(seconds/60)}${globalThis.studioEnglish?" min ":" мин "}${seconds%60}${globalThis.studioEnglish?" s":" с"}`);
  }
  const partial=Array.isArray(job.partial_sampler_recovery)?job.partial_sampler_recovery[0]:null;
  if(partial&&!job.engine_prompt_completed&&!job.sample_recovery_available)
    details.push((globalThis.studioEnglish?"Checkpoint found; integrity will be checked before launch. Video and audio may change if VAE decoders were replaced.":'Checkpoint найден; целостность проверится перед запуском. Видео и звук могут измениться, если заменены декодеры VAE.'));
  const recover=['interrupted','failed','cancelled'].includes(job.status)&&(job.submitted||job.engine_prompt_completed||job.sample_recovery_available||!!partial);
  const title=!active(job)&&job.save_warning?(globalThis.studioEnglish?"Video is ready, but saving did not finish":'Видео готово, сохранение не завершено'):names[job.status]||job.status;
  let message=wrProgressSystem((!active(job)&&job.save_warning)||job.message)||(globalThis.studioEnglish?"Checking job status…":'Проверяем состояние задания…');
  const engine=job.error_details?.renderer;
  if(engine?.diagnostic&&window.studioEngineUI)message=window.studioEngineUI.describe(engine).message;
  const technical=engine?.diagnostic
    ? [engine.diagnostic.code,engine.diagnostic.error].filter(Boolean).join(' · ')
    : typeof job.error_details==='object'?[job.error_details?.code,job.error_details?.message].filter(Boolean).join(' · '):job.error_details;
  if(job.single_film && job.status==='completed' && !job.save_warning)
    message=message.replace((globalThis.studioEnglish?"Take ready. Watch the video and choose a suitable version.":'Дубль готов. Посмотрите видео и выберите подходящий вариант.'),(globalThis.studioEnglish?"Film ready to watch.":'Фильм готов к просмотру.'));
  return {title:`${title} · ${workspace}${job.project_title?' · '+job.project_title:''}`,
    message,details:details.join(' · '),
    generation,features:job.features||[],forceStop,technical:[job.node_title,job.node_id!=null?(globalThis.studioEnglish?"node ":'узел ')+job.node_id:null,technical].filter(Boolean).join(' · '),
    active:active(job),failed:['failed','interrupted'].includes(job.status)||(!active(job)&&!!job.save_warning),recover,
    retryOutput:!active(job)&&!!job.save_warning,
    recoveryLabel:job.engine_prompt_completed?(globalThis.studioEnglish?"Finish assembly":'Завершить сборку'):job.sample_recovery_available?(globalThis.studioEnglish?"Recover result":'Восстановить результат'):partial?`${globalThis.studioEnglish?"Graph after step ":"Граф после шага "}${partial.completed_steps}${globalThis.studioEnglish?" of ":" из "}${partial.total_steps}`:(globalThis.studioEnglish?"Reconnect":'Восстановить связь'),
    progress:active(job)&&Number.isFinite(job.progress)?Math.max(0,Math.min(1,job.progress)):null};
}
if(typeof module!=='undefined'&&module.exports){module.exports={describe,writerDetails};return;}
window.studioWriterProgress=writerDetails;
const host=document.createElement('section');host.id='studio-progress';host.classList.add('is-idle');host.setAttribute('aria-label',(globalThis.studioEnglish?"Progress":'Ход выполнения'));
host.innerHTML=`<div class="studio-progress-copy"><strong id="studio-progress-title">${globalThis.studioEnglish?"Connecting to Studio…":"Подключение к Studio…"}</strong><p id="studio-progress-message" role="status"></p><p id="studio-progress-detail"></p><progress id="studio-progress-bar" max="1" aria-label="${globalThis.studioEnglish?"Current stage progress":"Прогресс текущего этапа"}" hidden></progress><details id="studio-progress-technical" hidden><summary>${globalThis.studioEnglish?"Technical details":"Технические подробности"}</summary><span></span></details></div><div class="studio-progress-actions"><label id="studio-progress-choice" hidden>${globalThis.studioEnglish?"Show job progress":"Показывать ход задания"}<select id="studio-progress-jobs" aria-label="${globalThis.studioEnglish?"Show job progress":"Показывать ход задания"}"></select><small>${globalThis.studioEnglish?"The Stop button applies to the selected job.":"Кнопка «Остановить» относится к выбранному заданию."}</small></label><button id="studio-progress-cancel" hidden>${globalThis.studioEnglish?"Stop":"Остановить"}</button><button id="studio-progress-recover" hidden>${globalThis.studioEnglish?"Finish assembly":"Завершить сборку"}</button></div>`;
document.querySelector('.studio-nav').after(host);document.body.classList.add('studio-shared-progress');
const fold=document.createElement('button'),brief=document.createElement('div');
fold.type='button';fold.id='progress-fold';fold.hidden=true;
brief.id='progress-brief';brief.hidden=true;
const phase=document.createElement('span'),stats=document.createElement('span');
brief.append(phase,stats);
host.querySelector('.studio-progress-copy').prepend(brief);
host.querySelector('.studio-progress-actions').prepend(fold);
let compact=true,touched=false,storeView=Promise.resolve();
function compactView(allowed){
  fold.hidden=!allowed;
  const small=allowed&&compact;
  host.classList.toggle('progress-slim',small);
  brief.hidden=!small;
  fold.setAttribute('aria-expanded',String(!small));
  fold.title=small?(globalThis.studioEnglish?'Show details':'Развернуть подробности'):(globalThis.studioEnglish?'Collapse to one line':'Свернуть в строку');
  fold.setAttribute('aria-label',fold.title);
  if(!fold.firstChild)fold.innerHTML='<svg width="16" height="16" viewBox="0 0 16 16" fill="none" aria-hidden="true"><path d="m3 6 5 5 5-5" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  fold.firstChild.style.transform=small?'':'rotate(180deg)';
}
fold.onclick=()=>{
  compact=!compact;touched=true;draw();
  const body=JSON.stringify({compact});
  storeView=storeView.then(()=>fetch('/api/ui/progress',{method:'POST',headers:{'Content-Type':'application/json'},body,keepalive:true})).catch(()=>{});
};
fetch('/api/ui/progress',{cache:'no-store'}).then(r=>r.json()).then(v=>{
  if(!touched&&typeof v.compact==='boolean'){compact=v.compact;draw();}
}).catch(()=>{});
const recoveryWarning=document.createElement('p');recoveryWarning.id='studio-recovery-warning';recoveryWarning.setAttribute('role','alert');recoveryWarning.hidden=true;host.after(recoveryWarning);
const generationInfo=document.createElement('p');generationInfo.id='studio-progress-generation';generationInfo.hidden=true;host.querySelector('#studio-progress-detail').before(generationInfo);
const badges=document.createElement('div');badges.id='studio-progress-features';badges.setAttribute('aria-label',(globalThis.studioEnglish?"Job features":'Функции этого задания'));badges.hidden=true;generationInfo.before(badges);
const vaeDownload=document.createElement('p');vaeDownload.id='studio-progress-vae-download';vaeDownload.setAttribute('role','status');vaeDownload.hidden=true;badges.after(vaeDownload);
const globalDownloads=document.createElement('div');globalDownloads.id='studio-progress-downloads';globalDownloads.setAttribute('aria-label',(globalThis.studioEnglish?"Model downloads":'Скачивание моделей'));globalDownloads.hidden=true;vaeDownload.after(globalDownloads);
host.querySelector('#studio-progress-technical').append(generationInfo);
const icons={opt:'M3 12h5l2-9v7h5l-5 11v-7H3',face:'M8 9a4 4 0 1 0 8 0a4 4 0 1 0-8 0M5 21c0-7 14-7 14 0',color:'M12 3a9 9 0 1 0 0 18V3M12 3a9 9 0 0 1 0 18',lora:'m3 8 9-5 9 5-9 5-9-5m0 5 9 5 9-5m-18 5 9 5 9-5',mod:'M4 4h16v16H4V4m5 5a3 3 0 1 0 6 0a3 3 0 1 0-6 0m-2 9c0-5 10-5 10 0',seam:'M3 6h11v12H3V6m7 0h11v12H10V6'};
function drawFeatures(items){badges.replaceChildren();for(const item of items){const chip=document.createElement('span');chip.className='job-feature';chip.dataset.state=item.state;chip.dataset.key=item.key;chip.tabIndex=0;chip.setAttribute('aria-label',wrProgressSystem(item.label)+': '+wrProgressSystem(item.detail));chip.title=wrProgressSystem(item.detail);
  const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');const path=document.createElementNS(svg.namespaceURI,'path');path.setAttribute('d',icons[item.key]||icons.opt);svg.append(path);
  const label=document.createElement('span');label.textContent=wrProgressSystem(item.label);const hint=document.createElement('span');hint.className='job-feature-hint';hint.textContent=wrProgressSystem(item.detail);chip.append(svg,label,hint);badges.append(chip);}badges.hidden=!items.length;}
const saveButton=document.createElement('button');saveButton.id='studio-progress-save';saveButton.hidden=true;saveButton.textContent=(globalThis.studioEnglish?"Retry file check":'Повторить проверку файла');host.querySelector('.studio-progress-actions').append(saveButton);
const rawButton=document.createElement('button');rawButton.id='studio-progress-raw';rawButton.hidden=true;rawButton.textContent=(globalThis.studioEnglish?"Recovery graph":'Граф восстановления');host.querySelector('.studio-progress-actions').append(rawButton);
const directButton=document.createElement('button');directButton.id='studio-direct-recovery';directButton.type='button';directButton.textContent=(globalThis.studioEnglish?"Check ComfyUI ID":'Проверить номер ComfyUI');
let recoveryMessage;
function placeDirectRecovery(){
  const settings=document.getElementById('studio-settings-dialog');
  const details=document.createElement('details');details.id='studio-direct-recovery-menu';
  details.innerHTML=`<summary>${globalThis.studioEnglish?"Recovery after failure":"Восстановление после сбоя"}</summary><p>${globalThis.studioEnglish?"First check the project takes. If the video was not saved, select a run below. You can also try retrieving a finished result from Studio notifications.":"Сначала проверьте дубли в проекте. Если видео не сохранилось, выберите запуск ниже. В уведомлениях Studio можно попробовать забрать готовый результат."}</p><p>${globalThis.studioEnglish?"Opening settings starts nothing. Regeneration starts only when you click and takes time.":"Открытие параметров ничего не запускает. Повторная генерация начнётся только по вашему нажатию и займёт время."}</p><button type="button" id="studio-recovery-refresh">${globalThis.studioEnglish?"Refresh runs":"Обновить список запусков"}</button><div id="studio-recovery-list" aria-live="polite"></div><details><summary>${globalThis.studioEnglish?"Enter a ComfyUI job ID manually":"Указать номер задания ComfyUI вручную"}</summary><p>${globalThis.studioEnglish?"Use the prompt_id returned by the ComfyUI API after submission. You may also find it among the keys in the ComfyUI JSON history at http://127.0.0.1:8189/history, if ComfyUI uses that address and retained its history. A Studio job ID does not work here. Example: 3b240d36-1b35-48bd-a264-0f32cb470b1d.":"Нужен prompt_id из ответа API ComfyUI после отправки задания. Также его можно найти среди ключей в JSON истории ComfyUI по адресу http://127.0.0.1:8189/history, если ComfyUI использует этот адрес и сохранила историю. Номер задания Studio здесь не подходит. Пример: 3b240d36-1b35-48bd-a264-0f32cb470b1d."}</p><label>${globalThis.studioEnglish?"ComfyUI ID · prompt_id":"Номер ComfyUI · prompt_id"}<input id="studio-recovery-prompt-id" type="text" autocomplete="off" placeholder="${globalThis.studioEnglish?"For example, 3b240d36-1b35-48bd-a264-0f32cb470b1d":"Например, 3b240d36-1b35-48bd-a264-0f32cb470b1d"}"></label></details><p id="studio-recovery-message" role="status"></p>`;
  details.querySelector('details').append(directButton);
  recoveryMessage=details.querySelector('#studio-recovery-message');
  const list=details.querySelector('#studio-recovery-list'), refresh=details.querySelector('#studio-recovery-refresh');
  const names={queued:(globalThis.studioEnglish?"Queued":'В очереди'),running:(globalThis.studioEnglish?"Running":'Выполняется'),cancelling:(globalThis.studioEnglish?"Stopping":'Останавливается'),completed:(globalThis.studioEnglish?"Completed":'Завершён'),failed:(globalThis.studioEnglish?"Error":'Ошибка'),interrupted:(globalThis.studioEnglish?"Interrupted":'Прерван'),cancelled:(globalThis.studioEnglish?"Stopped":'Остановлен')};
  async function load(){
    refresh.disabled=true;list.textContent=(globalThis.studioEnglish?"Looking for saved runs…":'Ищем сохранённые запуски…');recoveryMessage.textContent='';
    try{
      const response=await fetch('/api/recovery-candidates'),data=await response.json();
      if(!response.ok)throw Error(data.error||(globalThis.studioEnglish?"Could not load the list.":'Не удалось получить список.'));
      list.replaceChildren();
      if(!data.jobs?.length){list.textContent=(globalThis.studioEnglish?"No saved Studio runs with a ComfyUI ID yet. If you know the ID, enter it below.":'Сохранённых запусков Studio с номером ComfyUI пока нет. Если номер известен, укажите его ниже.');return;}
      for(const job of data.jobs){
        const row=document.createElement('section'),title=document.createElement('strong'),info=document.createElement('p'),link=document.createElement('a'),open=document.createElement('button');
        row.className='studio-recovery-item';row.style.cssText='padding:12px 0;border-bottom:1px solid var(--line)';title.textContent=job.project_title||(globalThis.studioEnglish?"Project":'Проект');
        const date=new Date(job.created_at);const time=!job.created_at||Number.isNaN(date.getTime())?(globalThis.studioEnglish?"Date not saved":'Дата не сохранена'):date.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU',{dateStyle:'short',timeStyle:'short'});
        const scene=job.scene_index===null?(globalThis.studioEnglish?"Export":'Экспорт'):(globalThis.studioEnglish?"Scene ":'Сцена ')+(job.scene_index+1);
        info.textContent=[time,scene+(job.scene_title&&job.scene_title!==scene?' · '+job.scene_title:''),names[job.status]||(globalThis.studioEnglish?"Unknown status":'Статус неизвестен'),job.has_result?(globalThis.studioEnglish?"Take saved":'Дубль сохранён'):(globalThis.studioEnglish?"Check project takes":'Проверьте дубли в проекте')].join(' · ');
        const url=job.workspace==='audio'?'/audio.html':job.workspace==='clip_edit'?'/clip-editor.html':'/';
        const query=new URLSearchParams({project:job.project_id});if(job.workspace==='video'&&job.scene_index!==null)query.set('scene',String(job.scene_index));
        link.href=url+'?'+query;link.textContent=(globalThis.studioEnglish?"Open project and takes":'Открыть проект и дубли');
        open.type='button';open.textContent=(globalThis.studioEnglish?"Open run settings":'Открыть параметры запуска');open.style.margin='6px 0 0 8px';open.onclick=()=>{recoveryMessage.textContent=(globalThis.studioEnglish?"Checking saved graph…":'Проверяем сохранённый граф…');openRaw('/api/jobs/'+encodeURIComponent(job.id)+'/raw-recovery',null,recoveryMessage);};
        row.append(title,info,link,document.createTextNode(' '),open);list.append(row);
      }
    }catch(e){list.textContent=(globalThis.studioEnglish?"Could not load list: ":'Не удалось загрузить список: ')+e.message;}
    finally{refresh.disabled=false;}
  }
  refresh.onclick=load;details.addEventListener('toggle',()=>{if(details.open)load();});
  if(settings)settings.append(details);else host.after(details);
}
if(document.readyState!=='complete')document.addEventListener('DOMContentLoaded',placeDirectRecovery,{once:true});else placeDirectRecovery();
const forceButton=document.createElement('button');forceButton.id='studio-progress-force';forceButton.hidden=true;forceButton.textContent=(globalThis.studioEnglish?"Emergency stop engine":'Аварийно остановить движок');host.querySelector('.studio-progress-actions').append(forceButton);
const $=id=>document.getElementById(id);let current=null,status={},pending='',problem='',choice='',signature='',downloadStates={};
const downloadHistory=new Map();
function renderDownloads(activeVae){
  globalDownloads.replaceChildren();
  for(const [key,value] of Object.entries(downloadStates)){
    const status=value?.status,phase=['downloading','retrying','verifying','waiting_connection'].includes(status)?(value.stage||status):status;if(!['downloading','retrying','verifying','waiting_connection','cancelling','cancelled','error'].includes(phase))continue;
    const raw=value.filename||value.name||'',name=String(raw).replaceAll('\\','/').split('/').pop();
    if(activeVae&&key==='models'&&name&&name===activeVae.name)continue;
    const done=value.file_bytes??value.bytes_downloaded??value.bytes,total=value.file_total_bytes??value.bytes_total??value.total_bytes;
    const reported=value.bytes_per_second,speed=Number.isFinite(reported)?reported:value._estimatedSpeed;
    const shownName=name||String(value.message||'').replace(/^Скачиваем\s+/i,'')||(key==='writer'?(globalThis.studioEnglish?"writer model":'модель сценариста'):key==='lora'?'LoRA':(globalThis.studioEnglish?"models":'модели'));
    const label=phase==='verifying'?(globalThis.studioEnglish?"Checking":'Проверяем'):phase==='waiting_connection'?(globalThis.studioEnglish?"Waiting for connection":'Ждём соединения'):phase==='retrying'?(globalThis.studioEnglish?"Waiting to retry download":'Ожидаем повтор скачивания'):phase==='cancelling'?(globalThis.studioEnglish?"Stopping download":'Останавливаем скачивание'):phase==='cancelled'?(globalThis.studioEnglish?"Download stopped":'Скачивание остановлено'):phase==='error'?(globalThis.studioEnglish?"Download error":'Ошибка скачивания'):(globalThis.studioEnglish?"Downloading":'Скачиваем');
    const parts=[label+' · '+shownName],valid=Number.isFinite(done)&&done>=0&&Number.isFinite(total)&&total>0;
    if(valid&&phase==='downloading'){parts.push(Math.round(Math.min(1,done/total)*100)+'%');parts.push((done/1e9).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU',{maximumFractionDigits:2})+(globalThis.studioEnglish?" of ":' из ')+(total/1e9).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU',{maximumFractionDigits:2})+(globalThis.studioEnglish?" GB":' ГБ'));}
    if(phase==='downloading'&&speed>0)parts.push((speed/1e6).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU',{maximumFractionDigits:1})+(globalThis.studioEnglish?" MB/s":' МБ/с'));
    if(phase==='downloading'&&Number.isInteger(value.threads)&&value.threads>0)parts.push((globalThis.studioEnglish?"up to ":'до ')+value.threads+(globalThis.studioEnglish?" threads":' потоков'));
    if(['error','retrying'].includes(phase)&&value.message&&value.message!==shownName)parts.push(wrProgressSystem(value.message));
    const row=document.createElement('div'),text=document.createElement('p');row.className='studio-download-row';text.textContent=parts.join(' · ');text.setAttribute('role','status');row.append(text);
    if(['downloading','retrying','verifying','waiting_connection','cancelling'].includes(phase)){const bar=document.createElement('progress');bar.max=1;bar.setAttribute('aria-label',(globalThis.studioEnglish?"Model download":'Скачивание модели'));if(valid&&phase==='downloading')bar.value=Math.min(1,done/total);row.append(bar);}
    globalDownloads.append(row);
  }
  globalDownloads.hidden=!globalDownloads.children.length;host.classList.toggle('has-download-status',!globalDownloads.hidden&&host.classList.contains('is-idle'));
}
function updateDownloads(values){
  const now=Date.now();
  for(const key of ['models','writer','lora']){
    const value={...(values?.[key]||{})},name=value.filename||value.name||value.message||'',done=value.file_bytes??value.bytes_downloaded??value.bytes,old=downloadHistory.get(key);
    if(value.status==='downloading'&&(!value.stage||value.stage==='downloading')&&old&&old.name===name&&Number.isFinite(done)&&done>=old.done&&now-old.at>=500)value._estimatedSpeed=(done-old.done)*1000/(now-old.at);
    if(value.status==='downloading'&&Number.isFinite(done))downloadHistory.set(key,{name,done,at:now});else downloadHistory.delete(key);
    downloadStates[key]=value;
  }
}
// Preview state comes from the same status feed as the progress strip, including after reload.
const previewPanel=document.createElement('section');
const label=(ru,en)=>globalThis.studioEnglish?en:ru;
previewPanel.id='studio-preview-panel';
previewPanel.hidden=true;
previewPanel.setAttribute('aria-label',label('Превью генерации','Generation preview'));
previewPanel.innerHTML=`
  <div class="studio-preview-heading"><strong>${label('Превью генерации','Generation preview')}</strong><button type="button" data-close>${label('Свернуть','Minimize')}</button></div>
  <p data-status role="status"><span data-context></span><span data-phase></span></p>
  <p data-preview-note hidden></p>
  <div class="studio-preview-body">
    <video data-video muted loop playsinline controls hidden></video>
    <section class="studio-preview-editor" aria-label="${label('Правка превью','Edit preview')}" hidden>
      <label>${label('Способ правки','Edit method')}<select data-edit-mode>
        <option value="writer">${label('Сценаристу','Tell the writer')}</option>
        <option value="prompt">${label('Промпт','Prompt')}</option>
        <option value="seed">${label('Только сид','Seed only')}</option>
      </select></label>
      <label data-feedback-label>${label('Что изменить?','What should change?')}<textarea data-feedback rows="3"></textarea></label>
      <label data-prompt-label hidden>${label('Промпт','Prompt')}<textarea data-prompt rows="5"></textarea></label>
      <p data-current-seed></p>
      <label>${label('Новый сид','New seed')}<input data-seed type="text" inputmode="numeric" autocomplete="off" placeholder="${label('Оставьте пустым для случайного сида','Leave blank for a random seed')}"></label>
    </section>
  </div>
  <p data-error role="alert"></p>
  <div class="studio-preview-buttons studio-preview-edit-actions" hidden>
    <button type="button" class="primary" data-submit-revise>${label('Новое превью','New preview')}</button>
    <button type="button" data-back>${label('Назад','Back')}</button>
  </div>
  <div class="studio-preview-buttons studio-preview-main-actions">
    <button type="button" class="primary" data-approve>${label('Сгенерировать полное видео','Generate full video')}</button>
    <button type="button" data-regenerate>${label('Перегенерировать превью','Regenerate preview')}</button>
    <button type="button" data-revise>${label('Правка','Edit')}</button>
    <button type="button" data-stale hidden>${label('Продолжить с прежними настройками','Continue previous settings')}</button>
    <button type="button" data-cancel>${label('Отменить','Cancel')}</button>
    <button type="button" data-retake-close hidden>${label('Закрыть','Close')}</button>
  </div>`;
const previewReopen=document.createElement('button');
previewReopen.type='button';previewReopen.id='studio-preview-reopen';previewReopen.textContent=label('Открыть превью','Open preview');previewReopen.hidden=true;
host.querySelector('.studio-progress-actions').append(previewReopen);document.body.append(previewPanel);
const field=name=>previewPanel.querySelector('[data-'+name+']');
const previewVideo=field('video'),previewError=field('error'),previewNote=field('preview-note'),previewEditor=previewPanel.querySelector('.studio-preview-editor');
const editMode=field('edit-mode'),editFeedback=field('feedback'),editPrompt=field('prompt'),editSeed=field('seed'),editSubmit=field('submit-revise'),editBack=field('back');
const previewApprove=field('approve'),previewCancel=field('cancel'),previewStaleButton=field('stale'),previewRegenerate=field('regenerate'),previewRetakeClose=field('retake-close'),previewRevise=field('revise');
const editActions=previewPanel.querySelector('.studio-preview-edit-actions'),mainActions=previewPanel.querySelector('.studio-preview-main-actions');
let previewJob=null,previewClosed=false,previewBusy=false,previewStale=false,previewEditing=false,quickRetake=false;
let previewKey=null,editKey=null,generation=0,retakeAccepted=false,retakeFailed=false,retryable=false,attempt=0,previewNumber=1;
const draftPrefix='studio:preview-edit:v2:';
const pendingKey=draftPrefix+'pending';
function stored(key){try{return JSON.parse(window.sessionStorage?.getItem(key)||'null');}catch{return null;}}
function storePreview(key,value){try{if(value==null)window.sessionStorage?.removeItem(key);else window.sessionStorage?.setItem(key,JSON.stringify(value));}catch{}}
function jobKey(j){
  return j?.id&&j.project_id&&Number.isInteger(j.scene_index)&&j.take_id?JSON.stringify([j.id,j.project_id,j.scene_index,j.take_id]):null;
}
function saveEditDraft(){
  if(!editKey||editKey!==previewKey)return;
  storePreview(draftPrefix+editKey,{mode:editMode.value,feedback:editFeedback.value,prompt:editPrompt.value,seed:editSeed.value,current:field('current-seed').textContent});
}
function restoreEditDraft(d){
  editKey=previewKey;editMode.value=['writer','prompt','seed'].includes(d.mode)?d.mode:'writer';
  editFeedback.value=d.feedback||'';editPrompt.value=d.prompt||'';editSeed.value=d.seed||'';
  field('current-seed').textContent=d.current||'';drawEditMode();
}
function drawEditMode(){field('feedback-label').hidden=editMode.value!=='writer';field('prompt-label').hidden=editMode.value!=='prompt';}
editMode.onchange=()=>{drawEditMode();saveEditDraft();};
editFeedback.oninput=editPrompt.oninput=editSeed.oninput=saveEditDraft;
function clearVideo(){
  if(previewVideo.getAttribute('src')){previewVideo.pause();previewVideo.removeAttribute('src');previewVideo.load?.();}
  previewVideo.hidden=true;
}
function resetPreview(){
  // Invalidate pending editor, writer and status responses, including A → B → A.
  generation++;clearVideo();
  previewJob=previewKey=editKey=null;
  previewBusy=previewEditing=previewClosed=previewStale=quickRetake=false;
  retakeAccepted=retakeFailed=retryable=false;attempt=0;previewNumber=1;
  editMode.value='writer';editFeedback.value=editPrompt.value=editSeed.value='';
  field('current-seed').textContent=previewError.textContent='';
  previewPanel.hidden=previewReopen.hidden=true;
}
function backToPreview(){
  if(previewBusy)return;
  saveEditDraft();
  if(retakeFailed){trackRetake(null);resetPreview();draw();return;}
  if(retakeAccepted){field('close').onclick();return;}
  previewEditing=false;previewError.textContent='';draw();if(!previewRevise.hidden)previewRevise.focus();
}
editBack.onclick=previewRetakeClose.onclick=backToPreview;
field('close').onclick=()=>{previewClosed=true;previewVideo.pause();previewPanel.hidden=true;previewReopen.hidden=false;draw();previewReopen.focus();};
previewReopen.onclick=()=>{previewClosed=false;previewPanel.hidden=false;previewReopen.hidden=true;draw();if(!previewVideo.hidden)previewVideo.play().catch(()=>{});field('close').focus();};
function positionPreview(){
  const width=window.innerWidth,height=window.innerHeight;if(!width||!height)return;
  const viewer=document.querySelector('.viewer')?.getBoundingClientRect(),bar=host.getBoundingClientRect();
  const center=width<=650||!viewer||viewer.right<=0||viewer.left>=width?width/2:(Math.max(0,viewer.left)+Math.min(width,viewer.right))/2;
  previewPanel.style.setProperty('--preview-center-x',center+'px');
  previewPanel.style.setProperty('--preview-safe-top',Math.max(8,Math.min(height-80,bar.bottom+8))+'px');
}
window.addEventListener?.('resize',positionPreview);window.addEventListener?.('scroll',positionPreview,{passive:true});
function isLivePreview(j){return j&&['running','queued'].includes(j.status)&&['preparing','ready'].includes(j.preview?.state)&&!j.preview_retake;}
const awaitingDecision=j=>isLivePreview(j)&&j.preview.state==='ready';
window.studioPausedPreview=(projectId,sceneIndex)=>(status.jobs||[]).find(j=>j.project_id===projectId&&(sceneIndex==null||j.scene_index===sceneIndex)&&awaitingDecision(j))?.preview;
let pausedSignature='';
function stepText(p){
  return Number.isFinite(p?.step)&&Number.isFinite(p.steps)?label(` · шаг ${p.step} из ${p.steps}`,` · step ${p.step} of ${p.steps}`):'';
}
window.studioPausedPreviewLabel=p=>label('Ждём решения','Waiting for your decision')+stepText(p);
function previewContext(job){
  const scene=Number.isInteger(job.scene_index)?label('Сцена ','Scene ')+(job.scene_index+1):'';
  return [job.project_title,scene,label('Превью ','Preview ')+previewNumber].filter(Boolean).join(' · ');
}
let submitted=stored(pendingKey),lastHeartbeat=0,decisionPending=false;
function trackRetake(value){submitted=value;storePreview(pendingKey,value);}
function previewUrl(job){return '/api/jobs/'+encodeURIComponent(job.id)+'/preview';}
function heartbeat(){
  if(!isLivePreview(previewJob)||previewJob.preview.state!=='ready'||submitted||decisionPending||Date.now()-lastHeartbeat<25000)return;
  lastHeartbeat=Date.now();
  fetch(previewUrl(previewJob),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({action:'keepalive'})}).catch(()=>{});
}
document.addEventListener?.('visibilitychange',()=>{if(!document.hidden)heartbeat();});
function retakeStatus(source,all){
  const info=source.preview_retake;
  if(!info||info.attempt<submitted.attempt){
    // Let the first poll catch up with the POST. If it never reached the
    // service, return to the confirmed draft or earlier failed attempt.
    if(Date.now()-submitted.since<15000)return {};
    if(!info)return null;
    if(info.state==='failed'&&submitted.confirmed)return {error:label('Не удалось подтвердить повтор. Проверьте состояние сцены.','Retry status is unknown. Check the scene.')};
    trackRetake({...submitted,attempt:info.attempt,confirmed:true});
  }
  const ids=[info.writer_job_id,info.render_job_id,info.job_id].filter(Boolean);
  const related=all.filter(j=>ids.includes(j.id));
  const failed=related.find(j=>['failed','interrupted','cancelled'].includes(j.status));
  if(info.state==='failed'||failed){
    return {error:info.error||failed?.message||label('Проверьте параметры сцены.','Check the scene settings.'),retryable:info.state==='failed'&&info.retryable===true,attempt:info.attempt};
  }
  if(related.some(j=>active(j)))return {};
  if(info.state==='started'&&info.render_job_id&&related.some(j=>j.id===info.render_job_id&&j.status==='completed'))return null;
  // A missing child is transient while the service starts a render. Do not
  // keep an abandoned parent in the foreground indefinitely after a restart.
  if(Date.now()-submitted.since>125000)return {error:label('Нет активного задания. Запустите превью из сцены.','No active job. Start a preview from the scene.')};
  return {};
}
function drawPreview(jobs,recent=[]){
  const all=[...jobs,...recent],source=submitted&&all.find(j=>jobKey(j)===submitted.key);
  const live=jobs.filter(isLivePreview);
  const next=source&&source.preview_retake?.attempt>=submitted.attempt&&live.find(j=>j.id===source.preview_retake.render_job_id&&j.project_id===source.project_id&&j.scene_index===source.scene_index);
  const follow=source&&!next?retakeStatus(source,all):null;
  const job=next||live.find(j=>jobKey(j)===previewKey)||live[0]||(follow?source:null);
  if(!job){
    if(submitted&&Array.isArray(status.jobs))trackRetake(null);
    if(previewJob)resetPreview();return;
  }
  const key=jobKey(job),following=!!follow&&job===source;
  const number=next?submitted.number+1:following?submitted.number:null;
  if(submitted&&!following){
    if(next)storePreview(draftPrefix+submitted.key,null);
    trackRetake(null);
    retakeAccepted=retakeFailed=retryable=false;
  }
  if(!previewJob||previewJob.id!==job.id||previewKey!==key){
    resetPreview();previewKey=key;lastHeartbeat=-Infinity;decisionPending=false;
    previewNumber=number||stored(draftPrefix+'number:'+key)||1;
    if(number&&key)storePreview(draftPrefix+'number:'+key,number);
    if(following){
      quickRetake=submitted.quick;
      const draft=stored(draftPrefix+key);
      if(!quickRetake&&draft){restoreEditDraft(draft);previewEditing=true;}
    }
  }
  previewJob=job;
  if(following){
    if(follow.error&&(!retakeFailed||attempt!==follow.attempt)){
      previewError.textContent=label('Прежняя генерация остановлена. ','The previous generation stopped. ')+wrProgressSystem(follow.error);
    }
    attempt=follow.attempt||submitted.attempt;
    if(attempt>submitted.attempt)trackRetake({...submitted,attempt,confirmed:true});
    retakeFailed=!!follow.error;retakeAccepted=!retakeFailed;
    retryable=!!follow.retryable&&(quickRetake||editKey===key);
  }
  const p=job.preview||{},ready=!following&&isLivePreview(job)&&p.state==='ready';
  positionPreview();previewPanel.hidden=previewClosed;previewReopen.hidden=!previewClosed;
  field('context').textContent=previewContext(job);
  field('context').title=field('context').textContent;
  field('phase').textContent=retakeFailed?label('Не удалось запустить превью','Preview failed'):
    retakeAccepted?label('Запускаем новое превью…','Starting a new preview…'):
    ready?window.studioPausedPreviewLabel(p):label('Готовим превью…','Preparing preview…')+stepText(p);
  previewNote.hidden=!ready;
  previewNote.textContent=previewEditing?
    label('Новое превью заменит текущее. Сид изменится автоматически, если не указать свой.','The new preview replaces this one. A new seed is chosen unless you enter one.'):
    label('Черновик без звука. Полное видео продолжит этот дубль. Перегенерация заменит его с тем же промптом и новым сидом.','Silent draft. Full video continues this take. Regeneration replaces it using the same prompt and a new seed.');
  if(ready)previewNote.textContent+=label(' GPU занят. Без связи со Studio расчёт остановится через 10 минут.',' GPU in use. Generation stops after 10 minutes without a connection to Studio.');
  previewEditor.hidden=!previewEditing;
  editActions.hidden=!previewEditing;mainActions.hidden=previewEditing;
  previewRevise.hidden=previewRegenerate.hidden=!ready||previewEditing;
  previewRevise.disabled=previewRegenerate.disabled=previewBusy;
  previewRetakeClose.hidden=previewEditing||!following;
  previewRetakeClose.textContent=retakeAccepted?label('Скрыть ожидание','Hide waiting'):label('Закрыть','Close');
  previewRetakeClose.disabled=previewBusy;
  previewApprove.hidden=previewEditing||following||previewStale;
  previewStaleButton.hidden=!previewStale||previewEditing||following;
  previewStaleButton.disabled=previewBusy;previewApprove.disabled=!ready||previewBusy;
  previewCancel.hidden=previewEditing||following;previewCancel.disabled=previewBusy;
  editSubmit.hidden=retakeFailed&&!retryable;
  editSubmit.disabled=previewBusy||retakeAccepted||(!ready&&!retryable);
  editSubmit.textContent=retakeFailed?label('Повторить с этими правками','Retry with these edits'):label('Новое превью','New preview');
  editBack.disabled=previewBusy;
  editBack.textContent=retakeAccepted?label('Скрыть ожидание','Hide waiting'):retakeFailed?label('Закрыть','Close'):label('Назад','Back');
  editMode.disabled=editFeedback.disabled=editPrompt.disabled=editSeed.disabled=previewBusy||retakeAccepted;
  if(!ready){clearVideo();return;}
  previewVideo.hidden=false;
  const url=previewUrl(job);
  if(previewVideo.getAttribute('src')!==url){previewVideo.src=url;if(!previewClosed)previewVideo.play().catch(()=>{});}
  heartbeat();
}
async function refreshPreview(epoch){
  const previous=status;
  const response=await fetch('/api/status',{cache:'no-store'});
  if(!response.ok)throw Error(label('Не удалось обновить состояние задания','Could not refresh job status'));
  const update=await response.json();
  if(epoch===generation&&previous===status)status=update;
}
async function previewAction(action,confirmStale=false){
  if(!isLivePreview(previewJob)||previewBusy||retakeFailed||retakeAccepted)return;
  if(action==='approve'&&!confirmStale&&window.studioPreviewHasDraft?.(previewJob.project_id)){
    previewStale=true;previewError.textContent=label('Несохранённые изменения не войдут в этот расчёт. Продолжение использует прежние настройки и материалы.','Unsaved changes are not included. Continuing will use the earlier settings and materials.');draw();return;
  }
  const epoch=generation;
  previewBusy=true;decisionPending=true;previewError.textContent='';draw();
  try{
    const response=await fetch(previewUrl(previewJob),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(confirmStale?{action,confirm_stale:true}:{action})});
    const data=await response.json();if(epoch!==generation)return;
    if(!response.ok&&data.code==='preview_stale'){
      previewStale=true;previewError.textContent=label('Проект изменился после запуска превью. Продолжение использует прежние настройки и материалы.','The project changed after this preview started. Continuing will use the earlier settings and materials.');return;
    }
    if(!response.ok)throw Error(data.error||label('Не удалось выполнить действие','Action failed'));
    await refreshPreview(epoch);
  }catch(error){if(epoch===generation)previewError.textContent=wrProgressSystem(error.message);}
  finally{if(epoch===generation){previewBusy=false;decisionPending=false;draw();}}
}
async function openPreviewEditor(){
  if(!isLivePreview(previewJob)||previewJob.preview.state!=='ready'||previewBusy||retakeAccepted)return;
  const epoch=generation,id=previewJob.id;
  previewBusy=true;previewError.textContent='';draw();
  try{
    const response=await fetch(previewUrl(previewJob)+'/edit',{cache:'no-store'});
    const data=await response.json();if(epoch!==generation)return;
    if(!response.ok)throw Error(data.error||label('Не удалось получить настройки превью.','Could not load preview settings.'));
    if(!previewKey||jobKey({...data,id:data.job_id||id})!==previewKey||!isLivePreview(previewJob)||previewJob.preview.state!=='ready'){
      throw Error(label('Превью изменилось. Откройте правку заново.','Preview changed. Open the editor again.'));
    }
    restoreEditDraft(stored(draftPrefix+previewKey)||{prompt:data.prompt});
    field('current-seed').textContent=label('Текущий сид: ','Current seed: ')+String(data.seed??'—');
    saveEditDraft();previewEditing=true;
  }catch(error){if(epoch===generation)previewError.textContent=wrProgressSystem(error.message);}
  finally{
    if(epoch===generation){
      previewBusy=false;draw();
      if(previewEditing&&!previewClosed)(editMode.value==='prompt'?editPrompt:editMode.value==='seed'?editSeed:editFeedback).focus();
    }
  }
}
async function submitPreviewEdit(quick=false){
  if(!previewJob||previewBusy||retakeAccepted||(!quick&&!previewEditing))return;
  const epoch=generation,key=previewKey,retrying=retakeFailed,expectedAttempt=attempt;
  function canSend(){
    if(!key||key!==jobKey(previewJob)||(!quick&&editKey!==key))return false;
    if(retrying)return retakeFailed&&retryable&&attempt===expectedAttempt;
    return isLivePreview(previewJob)&&previewJob.preview.state==='ready';
  }
  if(!canSend()){previewError.textContent=label('Проверьте выбранное превью и откройте правку заново.','Check the selected preview and reopen the editor.');return;}
  const mode=quick?'seed':editMode.value,seedText=quick?'':editSeed.value.trim(),feedback=editFeedback.value.trim(),prompt=editPrompt.value;
  if(!['writer','prompt','seed'].includes(mode)){previewError.textContent=label('Выберите способ правки.','Choose an edit mode.');return;}
  if(mode==='writer'&&!feedback){previewError.textContent=label('Напишите, что изменить.','Describe what to change.');editFeedback.focus();return;}
  if(mode==='prompt'&&!prompt.trim()){previewError.textContent=label('Введите промпт.','Enter a prompt.');editPrompt.focus();return;}
  if(seedText&&(!/^\d+$/.test(seedText)||!Number.isSafeInteger(Number(seedText)))){
    previewError.textContent=label('Введите целый сид от 0 до 9007199254740991 или оставьте поле пустым.','Enter a whole seed from 0 to 9007199254740991, or leave it blank.');editSeed.focus();return;
  }
  const payload={action:'revise',mode,...(mode==='writer'?{feedback}:mode==='prompt'?{prompt}:{}),...(seedText?{seed:Number(seedText)}:{})};
  if(retrying)Object.assign(payload,{retry:true,attempt:expectedAttempt});
  previewBusy=true;previewError.textContent='';saveEditDraft();draw();
  try{
    if(mode==='writer'){
      if(!window.localWriter?.ensure)throw Error(label('Настройки сценариста недоступны. Откройте раздел видео и повторите.','Writer settings are unavailable. Open the video workspace and try again.'));
      await window.localWriter.ensure();
    }
    if(epoch!==generation||!canSend())return;
    // The status poll (or a reload) can observe cancellation of the old
    // render before the POST response arrives. Bind the request first.
    const previous=submitted;
    trackRetake({key,quick,attempt:expectedAttempt+1,number:previewNumber,since:Date.now()});
    const response=await fetch(previewUrl(previewJob),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    const data=await response.json();if(epoch!==generation)return;
    if(!response.ok){
      trackRetake(previous);
      retakeAccepted=false;retakeFailed=retrying;attempt=expectedAttempt;
      throw Error(data.error||label('Не удалось запустить новое превью.','Could not start a new preview.'));
    }
    if(data.job_id!==previewJob.id||data.attempt<attempt)return;
    attempt=data.attempt||1;
    trackRetake({key,quick,attempt,number:previewNumber,since:Date.now(),confirmed:true});
    retakeFailed=data.status==='failed';retakeAccepted=!retakeFailed;
    quickRetake=quick;retryable=retakeFailed&&data.retryable;
    previewError.textContent=retakeFailed?wrProgressSystem(data.error):'';
    try{await refreshPreview(epoch);}
    catch{if(epoch===generation)previewError.textContent=label('Запрос принят. Ждём обновления состояния задания.','Request accepted. Waiting to reconnect to job status.');}
  }catch(error){if(epoch===generation)previewError.textContent=wrProgressSystem(error.message);}
  finally{if(epoch===generation){previewBusy=false;draw();}}
}
previewRevise.onclick=openPreviewEditor;editSubmit.onclick=()=>submitPreviewEdit();previewRegenerate.onclick=()=>submitPreviewEdit(true);
previewApprove.onclick=()=>previewAction('approve');previewStaleButton.onclick=()=>previewAction('approve',true);previewCancel.onclick=()=>previewAction('cancel');
function draw(){
  recoveryWarning.textContent=(status.startup_warnings||[]).join(' ');recoveryWarning.hidden=!recoveryWarning.textContent;
  const jobs=status.jobs||[],recent=status.recent_jobs||[];drawPreview(jobs,recent);
  current=jobs.find(j=>j.id===choice)||jobs.find(j=>j.kind==='continuous_video'&&active(j))||jobs[0]||recent[0]||null;
  if(current){const summary=recent.find(j=>j.id===current.id);if(summary)current={...current,...summary};}
  const sig=JSON.stringify(jobs.map(j=>[j.id,j.project_title,j.message]));
  if(sig!==signature){signature=sig;$('studio-progress-jobs').replaceChildren();for(const job of jobs){const option=document.createElement('option');option.value=job.id;option.textContent=job.project_title||wrProgressSystem(job.message)||(globalThis.studioEnglish?"Job":'Задание');$('studio-progress-jobs').append(option);}}
  $('studio-progress-choice').hidden=jobs.length<2;$('studio-progress-jobs').value=current?.id||'';
  const view=current?describe(current):null,override=problem||pending;
  const child=current?.kind==='continuous_video'&&active(current)?jobs.find(j=>j.id===current.child_job_id):null;
  if(view&&child&&child.stage!=='download_vae'){const part=[wrProgressSystem(child.message),wrProgressSystem(child.stage),Number.isFinite(child.step)&&Number.isFinite(child.steps)&&child.steps>0?`${globalThis.studioEnglish?"Step ":"Шаг "}${child.step}${globalThis.studioEnglish?" of ":" из "}${child.steps}`:''].filter(Boolean).join(' · ');if(part)view.details=[view.details,part].filter(Boolean).join(' · ');}
  const downloadJob=[child,current].find(job=>active(job)&&job?.stage==='download_vae'&&job.download_vae);
  // Engine recovery has its own shared controls. Keep this strip for jobs.
  const paused=awaitingDecision(current)?current.preview:null;
  const expired=!!current?.preview?.expired&&!view?.active;
  const idle=!expired&&!previewJob&&!override&&!view?.active&&!view?.failed&&!current?.warnings?.length&&status.renderer?.status!=='starting';
  host.classList.toggle('is-idle',idle);
  $('studio-progress-title').textContent=override?(problem?(globalThis.studioEnglish?"Could not complete the action":'Не удалось выполнить действие'):(globalThis.studioEnglish?"Preparation":'Подготовка')):view?(idle?(globalThis.studioEnglish?"Last job: ":'Последнее задание: '):'')+view.title:(status.renderer?.status==='starting'?(globalThis.studioEnglish?"MiniMax is starting…":'MiniMax запускается…'):status.engine_online?(globalThis.studioEnglish?"MiniMax ready":'MiniMax готов'):(globalThis.studioEnglish?"Ready to start automatically":'Готов к автоматическому запуску'));
  if(!override&&!view&&status.renderer?.status==='error')
    $('studio-progress-title').textContent=globalThis.studioEnglish?'Video engine unavailable':'Видеодвижок недоступен';
  $('studio-progress-message').textContent=override||(downloadJob===current?'':view?.message)||(downloadJob===current?'':(globalThis.studioEnglish?"No active jobs. Progress will appear here.":'Активных заданий нет. Здесь появится ход выполнения.'));
  if(!override&&paused){
    $('studio-progress-title').textContent=window.studioPausedPreviewLabel(paused);
    $('studio-progress-message').textContent=previewContext(current)+(previewClosed?label(' · Откройте превью, чтобы продолжить или отменить.',' · Open the preview to continue or cancel.'):'');
  }else if(!override&&expired){
    $('studio-progress-title').textContent=label('Пауза завершена · GPU освобождён','Preview expired · GPU released');
    $('studio-progress-message').textContent=label('После 10 минут без связи со Studio расчёт остановлен. Запустите превью заново из сцены.','Generation stopped after 10 minutes without a connection to Studio. Start a new preview from the scene.');
  }
  $('studio-progress-detail').textContent=override||expired||paused?'':view?.details||'';
  generationInfo.textContent=view?.generation||'';generationInfo.hidden=!!override||expired||!view?.generation;
  const featureItems=override||expired||idle?[]:[...(view?.features||[])];
  drawFeatures(featureItems);
  vaeDownload.hidden=!!override||!downloadJob;
  let downloadProgress=null;
  if(!vaeDownload.hidden){
    const data=downloadJob.download_vae,done=data.bytes_downloaded,total=data.bytes_total,speed=data.bytes_per_second;
    if(Number.isFinite(done)&&done>=0&&Number.isFinite(total)&&total>0)downloadProgress=Math.max(0,Math.min(1,done/total));
    else if(Number.isFinite(downloadJob.progress)&&downloadJob.progress>=0&&downloadJob.progress<=1)downloadProgress=downloadJob.progress;
    const name=String(data.name||'').toLowerCase(),kind=name.includes('audio')?(globalThis.studioEnglish?"audio VAE":'аудио-VAE'):name.includes('int8')?(globalThis.studioEnglish?"INT8 video VAE":'видео-VAE INT8'):name.includes('fp16')?(globalThis.studioEnglish?"FP16 video VAE":'видео-VAE FP16'):(globalThis.studioEnglish?"video VAE":'видео-VAE');
    const phase=data.stage||'downloading';if(phase!=='downloading')downloadProgress=null;
    const parts=[(phase==='verifying'?(globalThis.studioEnglish?"Checking ":'Проверяем '):phase==='waiting_connection'?(globalThis.studioEnglish?"Waiting for connection · ":'Ждём соединения · '):phase==='retrying'?(globalThis.studioEnglish?"Waiting to retry download ":'Ожидаем повтор скачивания '):(globalThis.studioEnglish?"Downloading ":'Скачиваем '))+kind];if(downloadProgress!==null)parts.push(Math.round(downloadProgress*100)+'%');
    if(phase==='downloading'&&Number.isFinite(done)&&done>=0&&Number.isFinite(total)&&total>0)parts.push((done/1e9).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU',{maximumFractionDigits:2})+(globalThis.studioEnglish?" of ":' из ')+(total/1e9).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU',{maximumFractionDigits:2})+(globalThis.studioEnglish?" GB":' ГБ'));
    if(phase==='downloading'&&Number.isFinite(speed)&&speed>0)parts.push((speed/1e6).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU',{maximumFractionDigits:1})+(globalThis.studioEnglish?" MB/s":' МБ/с'));
    if(phase==='downloading'&&Number.isInteger(data.threads)&&data.threads>0)parts.push((globalThis.studioEnglish?"up to ":'до ')+data.threads+(globalThis.studioEnglish?" threads":' потоков'));
    vaeDownload.textContent=parts.join(' · ');
  }else vaeDownload.textContent='';
  renderDownloads(downloadJob?.download_vae);
  host.classList.toggle('error',!!problem||(!override&&!!view?.failed));
  const bar=$('studio-progress-bar');bar.hidden=!pending&&!view?.active;
  if(paused&&paused.steps>0)bar.value=paused.step/paused.steps;else if(!override&&downloadJob&&downloadProgress!==null)bar.value=downloadProgress;else if(!override&&!downloadJob&&view?.progress!=null)bar.value=view.progress;else bar.removeAttribute('value');
  const tech=$('studio-progress-technical');tech.hidden=!!override||expired||(!view?.technical&&!view?.generation);tech.querySelector('span').textContent=view?.technical||'';
  $('studio-progress-cancel').hidden=!!override||!view?.active||!current?.owned;
  $('studio-progress-cancel').disabled=current?.status==='cancelling';
  $('studio-progress-recover').hidden=!!override||!view?.recover||jobs.length>0;
  $('studio-progress-recover').textContent=view?.recoveryLabel||(globalThis.studioEnglish?"Recover":'Восстановить');
  saveButton.hidden=!!override||!view?.retryOutput||jobs.length>0;
  rawButton.hidden=!!override||!view?.recover||!current?.has_engine_prompt||jobs.length>0;
  forceButton.hidden=!!pending||!view?.forceStop;
  $('studio-progress-title').title=$('studio-progress-title').textContent;
  host.classList.toggle('progress-running',!!view?.active&&!override&&!view.forceStop&&!current.warnings?.length);
  compactView(!!view?.active&&!override&&!view.forceStop&&!current.warnings?.length);
  if(previewJob&&!previewClosed)positionPreview();
  if(!brief.hidden){
    const job=child&&active(child)?child:current,writer=job.writer_progress;
    phase.textContent=paused?window.studioPausedPreviewLabel(paused):job.writer_waiting?(globalThis.studioEnglish?'Writer':'Сценарист'):
      wrProgressSystem(job.message||job.stage||view.message);
    const bits=[];
    if(job.writer_waiting&&writer){
      if(writer.devices?.length)bits.push(writer.devices.join(' + ').replace(/^NVIDIA (GeForce )?/,''));
      else if(writer.cpu)bits.push('CPU');
      if(writer.kv_cache)bits.push(writer.kv_cache.toUpperCase());
      if(writer.context)bits.push((globalThis.studioEnglish?'ctx ':'контекст ')+writer.context.toLocaleString(globalThis.studioEnglish?'en-US':'ru-RU'));
      if(Number.isFinite(writer.tokens_per_second))bits.push(writer.tokens_per_second.toFixed(1)+(globalThis.studioEnglish?' tok/s':' ток/с'));
    }
    if(!paused&&!job.writer_waiting&&Number.isFinite(job.step)&&job.steps>0)bits.push(job.step+'/'+job.steps);
    if(!paused&&bar.hasAttribute('value'))bits.push(Math.floor(bar.value*100)+'%');
    const sec=Math.max(0,Math.floor((Date.now()-Date.parse(current.created_at))/1000));
    if(!paused&&Number.isFinite(sec)&&sec>=0)bits.push(Math.floor(sec/60)+':'+String(sec%60).padStart(2,'0'));
    if(paused)bits.push(current.project_title||'');
    stats.textContent=bits.join(' · ');
    brief.title=[view.title,phase.textContent,view.details].filter(Boolean).join(' · ');
    fold.title=fold.getAttribute('aria-label')+' · '+view.title;
  }
  const waiting=jobs.filter(awaitingDecision).map(jobKey).join('|');
  if(pausedSignature!==waiting){
    pausedSignature=waiting;
    window.studioPreviewStatusChanged?.();
  }
}
async function action(suffix){
  if(!current)return;const id=current.id,button=$('studio-progress-'+(suffix==='cancel'?'cancel':suffix==='save-output'?'save':suffix==='force-stop'?'force':'recover'));button.disabled=true;
  const epoch=generation;
  try{
    const response=await fetch('/api/jobs/'+encodeURIComponent(id)+'/'+suffix,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(suffix==='force-stop'?{confirmed:true}:{})});
    const data=await response.json();
    if(epoch!==generation||id!==current?.id)return;
    if(!response.ok)throw Error(data.error||label('Действие не выполнено','Action failed'));
    problem='';await refreshPreview(epoch);draw();
  }catch(e){if(epoch===generation&&id===current?.id){problem=e.message;draw();}}
  finally{if(epoch===generation&&id===current?.id)button.disabled=false;}
}
$('studio-progress-cancel').onclick=()=>action('cancel');$('studio-progress-recover').onclick=()=>{
  if(current?.partial_sampler_recovery?.length&&!current.engine_prompt_completed&&!current.sample_recovery_available){rawButton.click();return;}
  action('reconnect');
};
rawButton.onclick=()=>{if(current)openRaw('/api/jobs/'+encodeURIComponent(current.id)+'/raw-recovery');};
directButton.onclick=()=>{const id=$('studio-recovery-prompt-id').value.trim();if(!id){recoveryMessage.textContent=(globalThis.studioEnglish?"Enter the ComfyUI prompt_id.":'Введите номер prompt_id из ComfyUI.');return;}recoveryMessage.textContent=(globalThis.studioEnglish?"Checking saved graph…":'Проверяем сохранённый граф…');openRaw('/api/direct-recovery?'+new URLSearchParams({prompt_id:id}),id,recoveryMessage);};
async function openRaw(endpoint,directId=null,entryMessage=null){
  rawButton.disabled=true;directButton.disabled=true;
  try{
    const response=await fetch(endpoint);
    const data=await response.json();if(!response.ok)throw Error(data.error||(globalThis.studioEnglish?"Graph unavailable":'Граф недоступен'));
    const dialog=document.createElement('dialog');dialog.setAttribute('aria-label',(globalThis.studioEnglish?"Recovery graph":'Граф восстановления'));
    const title=document.createElement('h2');title.textContent=(globalThis.studioEnglish?"Recovery graph":'Граф восстановления');
    const info=document.createElement('p');info.textContent=(globalThis.studioEnglish?"Restore missing inputs and removed secrets. Starting sends a separate graph to the engine and does not automatically finish the Studio job. Check and save the result separately. Standard output nodes are redirected to a new folder; third-party nodes may write to their own paths. Name and registration checks cannot detect every in-memory node method change; inspect the graph and extensions.":'Исправьте недостающие входы и верните удалённые секреты. Запуск отправит отдельный граф в движок и не завершит задание Studio автоматически. Проверьте и сохраните результат отдельно. Штатные узлы записи направляются в новый каталог; сторонние узлы могут записывать по указанным путям. Проверка имени и регистрации не обнаруживает все изменения методов узлов в памяти — проверьте граф и расширения.');
    const warning=document.createElement('pre');warning.style.cssText='white-space:pre-wrap;overflow-wrap:anywhere';warning.textContent=(globalThis.studioEnglish?"Outputs saved: ":'Сохранено выходов: ')+(data.checkpoints||[]).length+(globalThis.studioEnglish?" Warnings: ":'\nПредупреждения: ')+JSON.stringify(data.warnings||[],null,2);
    const editor=document.createElement('textarea');editor.setAttribute('aria-label',(globalThis.studioEnglish?"Recovery graph JSON":'Граф восстановления JSON'));editor.style.cssText='display:block;width:100%;max-width:100%;box-sizing:border-box;height:min(45vh,360px)';editor.value=JSON.stringify(data.prompt,null,2);
    const risk=document.createElement('p');risk.textContent=(globalThis.studioEnglish?"Model, code and checkpoint conditions may differ; the result may change. Third-party nodes can write to their own paths.":'Модель, код и условия checkpoint могут отличаться; результат может измениться. Сторонние узлы могут записывать по собственным путям.');
    const message=document.createElement('p');message.setAttribute('role','status');message.style.overflowWrap='anywhere';
    const outputs=document.createElement('div');
    const send=document.createElement('button');send.textContent=(globalThis.studioEnglish?"Run corrected graph":'Запустить исправленный граф');
    const check=document.createElement('button');check.textContent=(globalThis.studioEnglish?"Check result":'Проверить результат');check.hidden=true;
    const close=document.createElement('button');close.textContent=(globalThis.studioEnglish?"Close":'Закрыть');close.onclick=()=>dialog.close();
    const requestId=crypto.randomUUID();
    const attemptSelect=document.createElement('select');attemptSelect.setAttribute('aria-label',(globalThis.studioEnglish?"Recovery attempt":'Попытка восстановления'));
    function addAttempt(id,state){const option=document.createElement('option');option.value=id;option.textContent=id+(state?' · '+state:'');attemptSelect.append(option);}
    addAttempt(requestId,(globalThis.studioEnglish?"new":'новая'));for(const row of data.attempts||[])if(row.request_id)addAttempt(row.request_id,row.state);
    if((data.attempts||[]).length){attemptSelect.selectedIndex=1;check.hidden=false;}else attemptSelect.hidden=true;
    send.onclick=async()=>{let prompt;try{prompt=JSON.parse(editor.value);}catch(e){message.textContent=(globalThis.studioEnglish?"JSON error: ":'Ошибка JSON: ')+e.message;return;}
      send.disabled=true;message.textContent=(globalThis.studioEnglish?"Submitting graph. Attempt ID: ":'Отправляем граф. ID попытки: ')+requestId;
      try{const r=await fetch(directId===null?endpoint:'/api/direct-recovery',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({prompt_id:directId,prompt,request_id:requestId})});const result=await r.json();if(!r.ok){if(r.status>=400&&r.status<500){message.textContent=(globalThis.studioEnglish?"Graph was not submitted: ":'Граф не отправлен: ')+(wrProgressSystem(result.error)||(globalThis.studioEnglish?"check the settings":'проверьте параметры'));return;}throw Error(result.error||(globalThis.studioEnglish?"Could not submit":'Не удалось отправить'));}message.textContent=wrProgressSystem(result.message)+' Prompt ID: '+result.prompt_id+(globalThis.studioEnglish?" Folders: ":'\nКаталоги: ')+JSON.stringify(result.recovery_takes||[]);if(result.state!=='active_source'){attemptSelect.hidden=false;attemptSelect.value=requestId;check.hidden=false;}}
      catch(e){attemptSelect.hidden=false;attemptSelect.value=requestId;check.hidden=false;message.textContent=(globalThis.studioEnglish?"Submission status unconfirmed: ":'Статус отправки не подтверждён: ')+wrProgressSystem(e.message)+(globalThis.studioEnglish?". Attempt ID: ":'. ID попытки: ')+requestId+(globalThis.studioEnglish?". Check the engine queue and history before retrying.":'. Перед повтором проверьте очередь и историю движка.');}
      finally{send.disabled=false;}
    };
    check.onclick=async()=>{check.disabled=true;try{
      const statusUrl=directId===null?endpoint+'/'+encodeURIComponent(attemptSelect.value):endpoint+'&'+new URLSearchParams({request_id:attemptSelect.value});
      const r=await fetch(statusUrl);
      const result=await r.json();if(!r.ok)throw Error(result.error||(globalThis.studioEnglish?"Status unavailable":'Статус недоступен'));
      message.textContent=(globalThis.studioEnglish?"Engine status: ":'Статус движка: ')+result.engine_status+'. ID: '+result.prompt_id+(globalThis.studioEnglish?". The original Studio job is unchanged.":'. Исходное задание Studio не изменено.');
      outputs.replaceChildren();for(const item of result.outputs||[]){if(item.url){const a=document.createElement('a');a.href=item.url;a.target='_blank';a.rel='noopener';a.textContent=(globalThis.studioEnglish?"Open or download ":'Открыть или скачать ')+item.name;outputs.append(a,document.createElement('br'));}else{const p=document.createElement('p');p.textContent=(globalThis.studioEnglish?"Engine file: ":'Файл движка: ')+item.comfy_path;outputs.append(p);}}
    }catch(e){message.textContent=(globalThis.studioEnglish?"Could not check result: ":'Не удалось проверить результат: ')+e.message+'. ID: '+requestId;}finally{check.disabled=false;}};
    dialog.append(title,info,warning,editor,risk,message,outputs,attemptSelect,send,check,close);dialog.addEventListener('close',()=>dialog.remove());document.body.append(dialog);document.getElementById?.('studio-settings-dialog')?.close();dialog.showModal();
  }catch(e){if(entryMessage)entryMessage.textContent=(globalThis.studioEnglish?"Could not open graph: ":'Не удалось открыть граф: ')+wrProgressSystem(e.message)+(globalThis.studioEnglish?". Check the engine and job ID.":'. Проверьте запуск движка и номер задания.');else{problem=e.message;draw();}}finally{rawButton.disabled=false;directButton.disabled=false;}
}
saveButton.onclick=()=>action('save-output');
forceButton.onclick=()=>{if(confirm((globalThis.studioEnglish?"Stop this Studio engine process? The unfinished job will stop; completed videos and character mods remain. If another user’s job is active, stopping will be refused.":'Завершить процесс движка этой Studio? Незавершённое задание будет остановлено, готовые видео и моды сохранятся. При наличии чужого задания остановка будет отклонена.')))action('force-stop');};
$('studio-progress-jobs').onchange=()=>{choice=$('studio-progress-jobs').value;draw();};
window.studioProgress={update(value){status=value;if(value.downloads)updateDownloads(value.downloads);if((value.jobs||[]).length)problem='';draw();},notice(text){pending=text;if(text)problem='';draw();},error(text){problem=text;pending='';draw();},clearError(text){if(problem===text)problem='';},clear(){pending='';problem='';draw();}};
})();
