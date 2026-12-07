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
const $=id=>document.getElementById(id);let current=null,status={},pending='',problem='',choice='',signature='',autoColor=null,downloadStates={};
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
const colorSurface=()=>['/','/index.html','/clip-editor.html'].includes(location.pathname);
async function refreshAutoColor(){try{const response=await fetch('/api/settings',{cache:'no-store'});if(!response.ok)return;const data=await response.json();autoColor=data.auto_color!==false;draw();}catch{}}
document.addEventListener('studio:auto-color-setting',event=>{autoColor=event.detail===true;draw();});refreshAutoColor();
function draw(){
  recoveryWarning.textContent=(status.startup_warnings||[]).join(' ');recoveryWarning.hidden=!recoveryWarning.textContent;
  const jobs=status.jobs||[],recent=status.recent_jobs||[];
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
  const idle=!override&&!view?.active&&!view?.failed&&!current?.warnings?.length&&status.renderer?.status!=='starting';
  host.classList.toggle('is-idle',idle);
  $('studio-progress-title').textContent=override?(problem?(globalThis.studioEnglish?"Could not complete the action":'Не удалось выполнить действие'):(globalThis.studioEnglish?"Preparation":'Подготовка')):view?(idle?(globalThis.studioEnglish?"Last job: ":'Последнее задание: '):'')+view.title:(status.renderer?.status==='starting'?(globalThis.studioEnglish?"MiniMax is starting…":'MiniMax запускается…'):status.engine_online?(globalThis.studioEnglish?"MiniMax ready":'MiniMax готов'):(globalThis.studioEnglish?"Ready to start automatically":'Готов к автоматическому запуску'));
  if(!override&&!view&&status.renderer?.status==='error')
    $('studio-progress-title').textContent=globalThis.studioEnglish?'Video engine unavailable':'Видеодвижок недоступен';
  $('studio-progress-message').textContent=override||(downloadJob===current?'':view?.message)||(downloadJob===current?'':(globalThis.studioEnglish?"No active jobs. Progress will appear here.":'Активных заданий нет. Здесь появится ход выполнения.'));
  $('studio-progress-detail').textContent=override?'':view?.details||'';
  generationInfo.textContent=view?.generation||'';generationInfo.hidden=!!override||!view?.generation;
  const featureItems=override?[]:idle?[]:[...(view?.features||[])];
  const showSetting=colorSurface()&&autoColor!==null&&!featureItems.some(item=>item.key==='color');
  if(showSetting)featureItems.push({key:'color',label:autoColor?(globalThis.studioEnglish?"C-CORRECT · Auto color on":'C-CORRECT · Автоцвет включён'):(globalThis.studioEnglish?"C-CORRECT · Auto color off":'C-CORRECT · Автоцвет выключен'),state:autoColor?'active':'neutral',detail:autoColor?(globalThis.studioEnglish?"Setting enabled: Studio checks color during assembly where possible. The actual result appears after processing.":'Настройка включена: Studio проверит цвет при сборке, где это возможно. Фактический результат показывается после обработки.'):(globalThis.studioEnglish?"Setting disabled. Enable it in Studio Settings.":'Настройка выключена. Включить можно в Настройках Studio.')});
  host.classList.toggle('has-color-setting',showSetting&&idle);drawFeatures(featureItems);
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
  if(!override&&downloadJob&&downloadProgress!==null)bar.value=downloadProgress;else if(!override&&!downloadJob&&view?.progress!=null)bar.value=view.progress;else bar.removeAttribute('value');
  const tech=$('studio-progress-technical');tech.hidden=!!override||(!view?.technical&&!view?.generation);tech.querySelector('span').textContent=view?.technical||'';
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
  if(!brief.hidden){
    const job=child&&active(child)?child:current,writer=job.writer_progress;
    phase.textContent=job.writer_waiting?(globalThis.studioEnglish?'Writer':'Сценарист'):
      wrProgressSystem(job.message||job.stage||view.message);
    const bits=[];
    if(job.writer_waiting&&writer){
      if(writer.devices?.length)bits.push(writer.devices.join(' + ').replace(/^NVIDIA (GeForce )?/,''));
      else if(writer.cpu)bits.push('CPU');
      if(writer.kv_cache)bits.push(writer.kv_cache.toUpperCase());
      if(writer.context)bits.push((globalThis.studioEnglish?'ctx ':'контекст ')+writer.context.toLocaleString(globalThis.studioEnglish?'en-US':'ru-RU'));
      if(Number.isFinite(writer.tokens_per_second))bits.push(writer.tokens_per_second.toFixed(1)+(globalThis.studioEnglish?' tok/s':' ток/с'));
    }
    if(!job.writer_waiting&&Number.isFinite(job.step)&&job.steps>0)bits.push(job.step+'/'+job.steps);
    if(bar.hasAttribute('value'))bits.push(Math.floor(bar.value*100)+'%');
    const sec=Math.max(0,Math.floor((Date.now()-Date.parse(current.created_at))/1000));
    if(Number.isFinite(sec)&&sec>=0)bits.push(Math.floor(sec/60)+':'+String(sec%60).padStart(2,'0'));
    stats.textContent=bits.join(' · ');
    brief.title=[view.title,phase.textContent,view.details].filter(Boolean).join(' · ');
    fold.title=fold.getAttribute('aria-label')+' · '+view.title;
  }
}
async function action(suffix){
  if(!current)return;const id=current.id,button=$('studio-progress-'+(suffix==='cancel'?'cancel':suffix==='save-output'?'save':suffix==='force-stop'?'force':'recover'));button.disabled=true;
  try{const response=await fetch('/api/jobs/'+encodeURIComponent(id)+'/'+suffix,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(suffix==='force-stop'?{confirmed:true}:{})});const data=await response.json();if(!response.ok)throw Error(data.error||(globalThis.studioEnglish?"Action failed":'Действие не выполнено'));problem='';status=await (await fetch('/api/status')).json();draw();}
  catch(e){problem=e.message;draw();}finally{button.disabled=false;}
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
window.studioProgress={update(value){status=value;if(value.downloads)updateDownloads(value.downloads);if((value.jobs||[]).length)problem='';draw();},notice(text){pending=text;if(text)problem='';draw();},error(text){problem=text;pending='';draw();},clear(){pending='';problem='';draw();}};
})();
