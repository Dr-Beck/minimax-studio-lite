/* Isolated UI adapter. Endpoints are provided by the Exo2Ego backend, not simulated here. */
(()=>{
'use strict';
const opener=document.getElementById('exo-open'); if(!opener)return;
const backgroundStatus=document.createElement('span');backgroundStatus.className='exo-background-status';backgroundStatus.setAttribute('role','status');backgroundStatus.hidden=true;opener.after(backgroundStatus);
const dialog=document.createElement('dialog');dialog.className='exo-dialog';dialog.setAttribute('aria-labelledby','exo-title');
dialog.innerHTML=`<header class="exo-head"><div><h2 id="exo-title">Глазами героя</h2><span class="exo-muted">Новый ракурс выбранного участка</span></div><button type="button" class="exo-close" aria-label="Закрыть">×</button></header>
<div class="exo-body"><div><div class="exo-stage"><video data-source playsinline preload="metadata"></video><video data-result playsinline preload="metadata" muted hidden></video><div class="exo-overlay" aria-label="Выбор героя на кадре" title="Нажмите на героя"><div class="exo-box" hidden></div><div class="exo-point" hidden></div></div></div><div class="exo-controls"><button type="button" data-play aria-label="Воспроизвести">▶</button><input data-seek type="range" min="0" max="1" step="0.01" value="0" aria-label="Позиция видео"><span data-clock class="exo-time">0:00 / 0:00</span></div><div class="exo-controls exo-tabs" aria-label="Сравнение"><button type="button" data-view="source" aria-pressed="true">Исходник</button><button type="button" data-view="result" aria-pressed="false" disabled>Глазами героя</button><span data-audio-label class="exo-muted" hidden>Одна шкала · исходный звук</span></div></div>
<div class="exo-side"><h3 data-choice>Выберите героя</h3><p data-choice-hint class="exo-muted">Поставьте видео на паузу и нажмите на человека в кадре</p><div class="exo-thumbs" aria-label="Проверка героя"><button type="button" data-thumb="0"><video muted preload="auto" playsinline></video><span>Начало</span><i></i></button><button type="button" data-thumb="1"><video muted preload="auto" playsinline></video><span>Середина</span><i></i></button><button type="button" data-thumb="2"><video muted preload="auto" playsinline></video><span>Конец</span><i></i></button></div><p data-view-hint class="exo-muted" hidden></p><h3>Участок</h3><div data-range-offer hidden><p>Для первого ракурса выберите 1,87 с</p><button type="button" data-range-from-start>С начала участка</button> <button type="button" data-range-from-position>С текущего кадра</button></div><div class="exo-range-sliders"><label>Начало<input type="range" data-range-start min="0" step="0.01"></label><label>Конец<input type="range" data-range-end min="0" step="0.01"></label></div><details><summary>Точное время</summary><div class="exo-range"><label>Начало · с<input type="number" data-start min="0" step="0.01"></label><label>Конец · с<input type="number" data-end min="0" step="0.01"></label></div></details><details><summary>Параметры генерации</summary><div class="exo-quality"><label class="exo-turbo"><input type="checkbox" data-turbo checked> Turbo-LoRA</label><label>Шаги <select data-steps><option value="8">8</option><option value="18">18</option><option value="20">20</option><option value="50">50</option></select></label></div></details><p data-audio-note class="exo-muted">Исходный звук сохранится</p><div data-status class="exo-status" role="status" aria-live="polite"></div><progress class="exo-progress" data-progress max="100" hidden></progress></div></div>
<footer class="exo-foot"><span class="exo-muted">Результат сохранится отдельным дублем</span><div class="exo-actions"><button type="button" data-cancel hidden>Отменить создание</button><button type="button" data-create class="primary">Создать ракурс</button></div></footer>`;document.body.append(dialog);
const q=s=>dialog.querySelector(s),source=q('[data-source]'),result=q('[data-result]'),overlay=q('.exo-overlay'),box=q('.exo-box'),point=q('.exo-point'),seek=q('[data-seek]');let context,person=null,people=[],session=null,job=null,timer=null,view='source',tracks=null,prepareSequence=0,observationOnly=false,pendingPrepare=null,openingPosition=0;
const savedPanel=document.createElement('div');savedPanel.className='exo-saved';savedPanel.hidden=true;savedPanel.setAttribute('role','status');q('.exo-side').prepend(savedPanel);
const installPanel=document.createElement('section');installPanel.className='exo-install';installPanel.hidden=true;installPanel.setAttribute('aria-live','polite');savedPanel.after(installPanel);
let installationReady=false,installTimer=null,installJob=null;
const en=()=>!!globalThis.studioEnglish;
const tx=(ru,english)=>en()?english:ru;
let settingsLoadedJob=null;
function setJobSettings(data){const steps=Number.isInteger(data.steps)&&data.steps>0?data.steps:8;const select=q('[data-steps]');if(!Array.from(select.options).some(option=>Number(option.value)===steps))select.add(new Option(String(steps),String(steps)));select.value=String(steps);q('[data-turbo]').checked=data.turbo!==false;}
q('[data-turbo]').addEventListener('change',()=>{q('[data-steps]').value=q('[data-turbo]').checked?'8':'20';});
// Studio sets studioEnglish before deferred feature scripts run. Translate this
// feature's dynamic messages as well as its initial markup, without touching
// other screens or server-provided HTML.
if(en()){
  const words=[
    ['Результат сохранится отдельным дублем','The result will be saved as a separate take'],['Новый ракурс выбранного участка','A new perspective for the selected section'],['Для первого ракурса выберите 1,87 с','Choose 1.87 seconds for this perspective'],['Поставьте видео на паузу и нажмите на человека в кадре','Pause the video and select a person in the frame'],['Чтобы сменить героя, нажмите на другого человека в кадре','To change the subject, select another person in the frame'],['Направление взгляда оценивается по движению. Проверьте героя на трёх кадрах.','The viewing direction is estimated from motion. Check the subject in all three frames.'],['Направление взгляда оценено по движению. Проверьте момент прыжка.','The viewing direction is estimated from motion. Check the jump.'],
    ['Не удалось загрузить сохранённые ракурсы.','Could not load saved perspectives.'],['Не удалось открыть файл ракурса. Проверьте доступ к файлу и попробуйте снова.','Could not open the perspective file. Check access and try again.'],['Не удалось связаться с локальным сервером.','Could not connect to the local server.'],['Не удалось начать просмотр. Откройте ролик ещё раз.','Could not start playback. Open the video again.'],['Компонент ракурса пока недоступен. Исходник и выбор сохранены в редакторе.','The perspective component is unavailable. The source and selection remain in the editor.'],['Проверяем сохранённые ракурсы…','Checking saved perspectives…'],['Ищем героя и готовим сцену…','Finding the subject and preparing the scene…'],['Подготавливаем ракурс…','Preparing the perspective…'],['Создание продолжается. Откройте «Глазами героя», чтобы увидеть прогресс.','Creation continues. Open “Through their eyes” to see progress.'],['Расчёт продолжается. Откройте «Глазами героя», чтобы снова посмотреть прогресс.','Processing continues. Reopen “Through their eyes” to see progress.'],['Наблюдение скрыто. Расчёт продолжается.','Progress hidden. Processing continues.'],['Герой виден неуверенно на этом кадре · проверьте выделение','Subject tracking is uncertain in this frame · check the selection'],
    ['Сначала нажмите на героя в кадре.','Select the subject in the frame first.'],['Нажмите на рамку нужного героя','Select the frame around the subject'],['Нажмите на нужного человека в кадре','Select the person in the frame'],['Проверьте начало и конец участка.','Check the start and end of the section.'],['Загружаем видео, попробуйте ещё раз.','Video is loading. Try again.'],['В исходнике нет звуковой дорожки','The source has no audio track'],['Исходный звук сохранится','Original audio will be preserved'],['Исходник слева, новый ракурс справа','Source on the left, new perspective on the right'],['Выбор героя на кадре','Select the subject in the frame'],['Проверка героя','Check the subject'],['Позиция видео','Video position'],['Воспроизвести','Play'],['Пауза','Pause'],['Закрыть','Close'],['Сначала выберите участок','Choose a section first'],['Выберите героя','Choose a subject'],['Выбрать героя','Select subject'],['✓ Герой выбран','✓ Subject selected'],['С начала участка','From section start'],['С текущего кадра','From current frame'],['Точное время','Exact time'],['Параметры генерации','Generation settings'],['Шаги','Steps'],['Участок','Section'],['Начало','Start'],['Середина','Middle'],['Конец','End'],['Глазами героя','Through their eyes'],['Черновой ракурс','Draft perspective'],['Готовые ракурсы','Saved perspectives'],['Сохранённый ракурс','Saved perspective'],['Показан сохранённый ракурс','Saved perspective shown'],['Создать ещё один дубль','Create another take'],['Создать ракурс','Create perspective'],['Показать ход расчёта','Show progress'],['Посмотреть ракурс','View perspective'],['Посмотреть','View'],['Повторить','Retry'],['Сохранить MP4','Save MP4'],['Рядом','Side by side'],['Исходник','Source'],['Сравнение','Compare'],['Отменить создание','Cancel creation'],['Прекратить наблюдение','Stop watching'],['Отменяем создание…','Cancelling…'],['Создание отменено','Creation cancelled'],['Ракурс готов','Perspective ready'],['Готово · новый дубль сохранён в проекте','Ready · a separate take was saved in the project'],['Не удалось создать ракурс','Could not create the perspective'],['Не удалось выполнить действие','Could not complete the action'],['Не получен номер задания.','No job ID was returned.'],['Просмотр существующего расчёта','Viewing an existing job'],['Готовый пример · результат предварительного расчёта','Example · previously rendered result'],['Одна шкала · исходный звук','Shared timeline · original audio'],['Одна шкала','Shared timeline'],['Готов отдельный фрагмент','The separate clip is ready'],['Создание не завершено','Creation did not complete'],['В очереди','Queued'],['Подготовка','Preparing'],[' ш.',' steps']
  ].sort((a,b)=>b[0].length-a[0].length);
  words.push(['Кодирование исходного видео','Encoding source video'],['Создание ракурса','Creating perspective'],['Сохраняем отдельный дубль','Saving a separate take'],['Восстановление сцены','Reconstructing the scene'],['Загрузка модели','Loading model']);
  words.unshift(['Не хватило видеопамяти. Закройте другие программы, использующие видеокарту, или выберите карту с большей памятью. Исходник сохранён.', 'Not enough GPU memory. Close other GPU applications or select a GPU with more memory. Your source is safe.']);
  const convert=value=>{let out=value;for(const [ru,eng] of words)out=out.replaceAll(ru,eng);return out.replace(/шаг (\d+) из (\d+)/g,'step $1 of $2').replace(/(\d),(\d{2}) с\b/g,'$1.$2 s').replace(/ · с\b/g,' · s');};
  const apply=node=>{if(node.nodeType===3){const v=convert(node.nodeValue);if(v!==node.nodeValue)node.nodeValue=v;return;}if(node.nodeType!==1)return;for(const attr of ['aria-label','title','placeholder']){const v=node.getAttribute(attr);if(v){const next=convert(v);if(next!==v)node.setAttribute(attr,next);}}for(const child of node.childNodes)apply(child);};
  apply(dialog);apply(opener);apply(backgroundStatus);
  new MutationObserver(records=>{for(const r of records){if(r.type==='characterData')apply(r.target);else if(r.type==='attributes')apply(r.target);else r.addedNodes.forEach(apply);}}).observe(dialog,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['aria-label','title','placeholder']});
  new MutationObserver(()=>apply(backgroundStatus)).observe(backgroundStatus,{subtree:true,childList:true,characterData:true});
}
const fmt=t=>en()?`${(t||0).toFixed(2)} s`:`${(t||0).toFixed(2).replace('.',',')} с`;
const status=t=>q('[data-status]').textContent=globalThis.studioMessage?.(t)??t;
const selection=()=>({start:Number(q('[data-start]').value),end:Number(q('[data-end]').value)});
const relativeTime=()=>Math.max(0,source.currentTime-selection().start);
const tooLong=()=>selection().end-selection().start>1.87+1e-9;
function offerRange(){const needed=tooLong()&&context.id!=='offline-example';q('[data-range-offer]').hidden=!needed;q('[data-create]').disabled=needed;q('.exo-thumbs').hidden=needed;overlay.style.pointerEvents=needed?'none':'';if(needed){q('[data-choice]').textContent='Сначала выберите участок';q('[data-choice-hint]').hidden=true;}else if(!person){q('[data-choice]').textContent='Выберите героя';q('[data-choice-hint]').hidden=false;}return needed;}
function chooseRange(start){source.pause();const duration=Number.isFinite(source.duration)?source.duration:Number(project.source.video_duration||project.source.duration);if(!Number.isFinite(duration)||duration<=0){status('Загружаем видео, попробуйте ещё раз.');return;}const end=Math.min(duration,start+56/30);q('[data-start]').value=start;q('[data-end]').value=end;q('[data-range-start]').value=start;q('[data-range-end]').value=end;source.currentTime=start;offerRange();thumbnails();clock();queuePrepare();}
q('[data-range-from-start]').onclick=()=>chooseRange(selection().start);
q('[data-range-from-position]').onclick=()=>{const duration=Number.isFinite(source.duration)?source.duration:Number(project.source.video_duration||project.source.duration);chooseRange(Math.max(0,Math.min(source.currentTime||openingPosition,duration-1/30)));};
function clock(){seek.min=view==='result'?selection().start:0;seek.max=view==='result'?selection().end:source.duration||1;seek.value=source.currentTime||0;q('[data-clock]').textContent=`${fmt(source.currentTime)} / ${fmt(source.duration)}`;q('[data-play]').textContent=source.paused?'▶':'❚❚';q('[data-play]').setAttribute('aria-label',source.paused?'Воспроизвести':'Пауза');q('[data-range-start]').parentElement.firstChild.textContent=`Начало ${fmt(selection().start)} `;q('[data-range-end]').parentElement.firstChild.textContent=`Конец ${fmt(selection().end)} `;const positions=thumbTimes();dialog.querySelectorAll('[data-thumb]').forEach((b,i)=>b.classList.toggle('active',Math.abs(source.currentTime-positions[i])<.08));}
function thumbTimes(){const s=selection();return [s.start,(s.start+s.end)/2,Math.max(s.start,s.end-1/30)];}
function thumbnails(){const times=thumbTimes();dialog.querySelectorAll('[data-thumb]').forEach((b,i)=>{const v=b.querySelector('video');v._exoTarget=times[i];const seekThumb=()=>{if(v.readyState<1||!Number.isFinite(v.duration))return;const target=Math.min(v._exoTarget,Math.max(0,v.duration-.01));if(Math.abs(v.currentTime-target)>.005){v.style.visibility='hidden';v.currentTime=target;}else if(!v.seeking&&v.readyState>=2)v.style.visibility='visible';};v.onloadedmetadata=seekThumb;v.onloadeddata=seekThumb;v.onseeked=seekThumb;if(v.getAttribute('src')!==source.getAttribute('src')){v.style.visibility='hidden';v.src=source.getAttribute('src');}else seekThumb();const frame=tracks?.frames?.[Math.round((times[i]-(tracks.start||0))*tracks.fps)],el=b.querySelector('i');if(frame?.box){const [x,y,w,h]=frame.box;Object.assign(el.style,{left:`${x*100}%`,top:`${y*100}%`,width:`${w*100}%`,height:`${h*100}%`});el.hidden=false;}else el.hidden=true;b.onclick=()=>{source.pause();result.pause();source.currentTime=times[i];if(result.getAttribute('src'))result.currentTime=relativeTime();clock();mark();};});}
function stageRect(){const r=overlay.getBoundingClientRect(),ar=source.videoWidth/source.videoHeight||16/9,container=r.width/r.height;const w=container>ar?r.height*ar:r.width,h=w/ar;return {left:r.left+(r.width-w)/2,top:r.top+(r.height-h)/2,width:w,height:h,ox:(r.width-w)/2,oy:(r.height-h)/2};}
function mark(){box.hidden=true;point.hidden=true;overlay.querySelectorAll('.exo-person').forEach(el=>el.remove());const r=stageRect();if(people.length>1)for(const candidate of people){const tr=candidate.tracks,frame=tr?.frames?.[Math.round((source.currentTime-(tr.start||0))*tr.fps)],b=frame?.box||(!tr&&candidate.box);if(!b)continue;const [x,y,w,h]=b,button=document.createElement('button');button.type='button';button.className='exo-person';button.setAttribute('aria-label','Выбрать героя');Object.assign(button.style,{left:`${r.ox+x*r.width}px`,top:`${r.oy+y*r.height}px`,width:`${w*r.width}px`,height:`${h*r.height}px`});button.onclick=e=>{e.stopPropagation();source.pause();result.pause();person={id:candidate.id,box:candidate.box};tracks=tr||null;q('[data-choice]').textContent='✓ Герой выбран';q('[data-choice-hint]').textContent='Чтобы сменить героя, нажмите на другого человека в кадре';q('[data-choice-hint]').hidden=false;status('');mark();thumbnails();};overlay.append(button);}if(!person)return;const frame=tracks?.frames?.[Math.round((source.currentTime-(tracks.start||0))*tracks.fps)],currentBox=frame?.box||(!tracks&&person.box);if(currentBox){const [x,y,w,h]=currentBox;Object.assign(box.style,{left:`${r.ox+x*r.width}px`,top:`${r.oy+y*r.height}px`,width:`${w*r.width}px`,height:`${h*r.height}px`});box.hidden=false;}else if(person.point){Object.assign(point.style,{left:`${r.ox+person.point.x*r.width}px`,top:`${r.oy+person.point.y*r.height}px`});point.hidden=false;}if(frame&&frame.confidence<.5)status('Герой виден неуверенно на этом кадре · проверьте выделение');}
const sideBySide=document.createElement('button');
sideBySide.type='button';
sideBySide.textContent='Рядом';
sideBySide.title='Исходник слева, новый ракурс справа';
sideBySide.setAttribute('aria-pressed','false');
sideBySide.hidden=true;
q('[data-view="result"]').after(sideBySide);
sideBySide.onclick=()=>setView('both');
function setView(which){
  view=which==='both'?'result':which;
  const split=which==='both';
  q('.exo-stage').classList.toggle('exo-split',split);
  sideBySide.setAttribute('aria-pressed',String(split));
  sideBySide.hidden=q('[data-view="result"]').disabled;
  source.style.visibility=which==='result'?'hidden':'visible';
  result.hidden=view!=='result';
  overlay.hidden=which!=='source';
  for(const b of dialog.querySelectorAll('[data-view]'))b.setAttribute('aria-pressed',String(b.dataset.view===which));
  if(view==='result'){
    const s=selection();if(source.currentTime<s.start-.001||source.currentTime>=s.end-.001){source.pause();result.pause();source.currentTime=s.start;}result.currentTime=relativeTime();
    if(!source.paused)playMedia(result);
  }else result.pause();
  clock();
}
async function request(path,body){const response=await fetch(path,{method:body===undefined?'GET':'POST',headers:{'Content-Type':'application/json'},...(body===undefined?{}:{body:JSON.stringify(body)})});let data;try{data=await response.json();}catch{throw Error('Компонент ракурса пока недоступен. Исходник и выбор сохранены в редакторе.');}if(!response.ok)throw Error(data.error||'Не удалось выполнить действие');return data;}
function base(){return `/api/clip-edits/${encodeURIComponent(context.id)}/exo2ego`;}
function renderInstall(data){
  installPanel.hidden=false;installPanel.replaceChildren();
  const heading=document.createElement('strong');heading.textContent=tx('Для этого ракурса нужны дополнительные компоненты','This view needs additional components');installPanel.append(heading);
  const amount=document.createElement('p');amount.textContent=Number.isFinite(data.bytes)?tx(`Осталось скачать: ${(data.bytes/1e9).toFixed(2)} ГБ`,`Download needed: ${(data.bytes/1e9).toFixed(2)} GB`):tx('Размер загрузки уточняется','Download size is being checked');installPanel.append(amount);
  const missing=(data.items||[]).filter(item=>!item.installed);if(missing.length){const list=document.createElement('p');list.textContent=missing.map(item=>(item.name||item.id)+(Number.isFinite(item.bytes)?` (${(item.bytes/1e9).toFixed(2)} ${tx('ГБ','GB')})`:'')).join(' · ');installPanel.append(list);}
  const terms=document.createElement('p');terms.textContent=tx('MiniMax H3: условия лицензии включают ограничения по территории и результатам. Pi3X: CC BY-NC 4.0, только некоммерческое использование. Испытано на 48 ГБ видеопамяти; на меньшем объёме работа не проверена.','MiniMax H3 license terms include restrictions on territory and outputs. Pi3X is CC BY-NC 4.0 and is for non-commercial use only. Tested with 48 GB of VRAM; smaller GPUs have not been tested.');installPanel.append(terms);
  for(const term of data.terms||[]){try{const url=new URL(term.url);if(url.protocol!=='https:')continue;const a=document.createElement('a');a.href=url.href;a.target='_blank';a.rel='noopener noreferrer';a.textContent=term.name||tx('Условия','Terms');installPanel.append(a,document.createTextNode(' '));}catch{}}
  const state=document.createElement('p');state.setAttribute('role','status');installPanel.append(state);
  const accept=document.createElement('button');accept.type='button';accept.className='primary';accept.textContent=tx('Принять и установить','Accept and install');installPanel.append(accept);
  const cancel=document.createElement('button');cancel.type='button';cancel.textContent=tx('Остановить установку','Cancel installation');cancel.hidden=true;installPanel.append(cancel);
  function watch(id){installJob=id;accept.hidden=true;cancel.hidden=false;async function tick(){try{const data=await request(base()+'/jobs/'+encodeURIComponent(id));if(installJob!==id||!dialog.open)return;state.textContent=globalThis.studioMessage?.(data.stage||'')||data.stage||tx('Устанавливаем…','Installing…');if(data.status==='completed'){installJob=null;await checkInstall();return;}if(['failed','cancelled'].includes(data.status)){installJob=null;accept.hidden=false;cancel.hidden=true;state.textContent=data.error||tx('Установка остановлена. Можно повторить.','Installation stopped. You can retry.');return;}installTimer=setTimeout(tick,1200);}catch(e){if(installJob!==id)return;state.textContent=tx('Не удалось проверить установку. Откройте режим снова.','Could not check installation. Reopen this mode.');}}tick();}
  accept.onclick=async()=>{accept.disabled=true;state.textContent=tx('Запускаем установку…','Starting installation…');try{const data=await request(base()+'/install',{revision:context.revision,accept_terms:true});if(!data.job_id)throw Error(tx('Установка не запущена','Installation did not start'));watch(data.job_id);}catch(e){state.textContent=globalThis.studioMessage?.(e.message)||e.message;accept.disabled=false;}};
  cancel.onclick=async()=>{if(!installJob)return;try{await request(base()+'/jobs/'+encodeURIComponent(installJob)+'/cancel',{});state.textContent=tx('Останавливаем установку…','Stopping installation…');}catch(e){state.textContent=globalThis.studioMessage?.(e.message)||e.message;}};
  if(data.job_id&&['queued','running','cancelling'].includes(data.status))watch(data.job_id);
}
async function checkInstall(){
  const owner=context;installationReady=false;installPanel.hidden=false;installPanel.textContent=tx('Проверяем компоненты…','Checking components…');
  try{const data=await request(base()+'/install');if(context!==owner||!dialog.open)return;if(data.ready){installationReady=true;installPanel.hidden=true;if(!offerRange())queuePrepare();}else renderInstall(data);}
  catch(e){if(context!==owner||!dialog.open)return;installPanel.replaceChildren();const text=document.createElement('span');text.textContent=tx('Не удалось проверить компоненты. ','Could not check components. ');const retry=document.createElement('button');retry.type='button';retry.textContent=tx('Повторить','Retry');retry.onclick=checkInstall;installPanel.append(text,retry);}
}
const saveLink=document.createElement('a');
saveLink.download='Глазами героя.mp4';saveLink.textContent='Сохранить MP4';saveLink.hidden=true;
q('.exo-foot .exo-muted').after(saveLink);
let openLast=false;
dialog.addEventListener('exo-last-take',()=>{openLast=true;});
async function loadResults(){
  if(context.id==='offline-example'){savedPanel.hidden=true;return;}
  const owner=context;openLast=false;savedPanel.hidden=false;savedPanel.textContent='Проверяем сохранённые ракурсы…';
  try{
    const data=await request(base()+'/results');if(context!==owner||!dialog.open)return;
    if(!Array.isArray(data.results))throw Error('Некорректный ответ');
    const items=data.results.filter(x=>x.result_url&&Number.isFinite(x.selection?.start)&&Number.isFinite(x.selection?.end)&&x.selection.end>x.selection.start).reverse();
    savedPanel.replaceChildren();if(!items.length){savedPanel.hidden=true;return;}
    const title=document.createElement('strong');title.textContent='Готовые ракурсы';savedPanel.append(title);
    const select=document.createElement('select');select.setAttribute('aria-label','Сохранённый ракурс');
    for(const item of items){const option=document.createElement('option');option.value=item.job_id;option.textContent=`${item.turbo===false?tx('Без Turbo','No Turbo'):'Turbo'} · ${item.steps||8} ${tx('ш.','steps')} · ${fmt(item.selection.start)} – ${fmt(item.selection.end)}`;select.append(option);}savedPanel.append(select);
    const button=document.createElement('button');button.type='button';button.textContent='Посмотреть';button.onclick=()=>{
      const item=items.find(x=>x.job_id===select.value);if(!item)return;
      ++prepareSequence;pendingPrepare=null;job=null;if(timer)clearTimeout(timer);timer=null;busy(false);person=null;people=[];tracks=null;session=null;
      q('[data-start]').value=item.selection.start;q('[data-end]').value=item.selection.end;q('[data-range-start]').value=item.selection.start;q('[data-range-end]').value=item.selection.end;
      q('[data-range-offer]').hidden=true;q('.exo-thumbs').hidden=false;overlay.style.pointerEvents='';source.pause();result.pause();source.currentTime=item.selection.start;
      const a=data.sessions?.[item.session_id];
      people=a?.people||[];
      session=a?item.session_id:null;
      const selected=people.find(p=>p.id===item.person?.id)||(people.length===1?people[0]:null);
      person=selected?{id:selected.id,box:selected.box}:item.person?.point?item.person:null;
      tracks=selected?.tracks||null;
      q('[data-choice]').textContent=person?'✓ Герой выбран':'Сохранённый ракурс';
      q('[data-choice-hint]').hidden=true;
      q('[data-view-hint]').hidden=!a?.view_hint;
      q('[data-view-hint]').textContent=a?.view_hint||'';
      if(a?.source_has_audio===false)q('[data-audio-note]').textContent='В исходнике нет звуковой дорожки';
      setJobSettings(item);
      q('[data-create]').textContent='Создать ещё один дубль';
      q('[data-create]').hidden=!session;
      try{sessionStorage.setItem('exo-range:'+context.id,JSON.stringify({...item.selection,revision:context.revision}));}catch{}
      mark();thumbnails();clock();showAlternate(item.result_url,false);setView('result');status('Показан сохранённый ракурс');
    };savedPanel.append(button);
    if(openLast&&!job){openLast=false;button.click();}
  }catch(e){if(context!==owner||!dialog.open)return;savedPanel.replaceChildren();const text=document.createElement('span');text.textContent='Не удалось загрузить сохранённые ракурсы. ';const retry=document.createElement('button');retry.type='button';retry.textContent='Повторить';retry.onclick=loadResults;savedPanel.append(text,retry);}
}
function busy(on){savedPanel.inert=on;for(const field of dialog.querySelectorAll('.exo-range input,.exo-range-sliders input,[data-steps],[data-turbo]'))field.disabled=on;q('[data-create]').disabled=on;q('[data-create]').hidden=on;q('[data-cancel]').hidden=!on;q('[data-progress]').hidden=!on;}
function stop(){if(timer)clearTimeout(timer);timer=null;source.pause();result.pause();}
function showError(e){status(e.message||String(e));busy(false);}
function playMedia(media){
  media.play().catch(e=>{
    if(e.name==='AbortError'||!dialog.open)return;
    source.pause();result.pause();clock();
    status('Не удалось начать просмотр. Откройте ролик ещё раз.');
  });
}
async function prepare(){const sequence=++prepareSequence;try{const data=await request(base()+'/prepare',{revision:context.revision,selection:selection()});if(sequence!==prepareSequence)return;session=data.session_id||null;q('[data-create]').textContent=data.preview_mode==='watch'?'Показать ход расчёта':data.preview_mode==='ready'?'Посмотреть ракурс':'Создать ракурс';const hint=q('[data-view-hint]');hint.textContent=typeof data.view_hint==='string'?data.view_hint:'';hint.hidden=!hint.textContent;status('');people=data.people||[];if(people.length===1&&people[0].track_complete!==false){person={id:people[0].id,box:people[0].box};tracks=people[0].tracks||null;q('[data-choice]').textContent='✓ Герой выбран';q('[data-choice-hint]').hidden=true;mark();thumbnails();}else if(people.length>1){status('Нажмите на нужного человека в кадре');mark();}if(data.source_has_audio===false){q('[data-audio-note]').textContent='В исходнике нет звуковой дорожки';q('[data-audio-label]').textContent='Одна шкала';}if(data.issues?.length)status(data.issues.map(x=>typeof x==='string'?x:x.message).join(' '));if(data.active_job_id||data.last_completed_job_id){job=data.active_job_id||data.last_completed_job_id;observationOnly=false;busy(!!data.active_job_id);poll();}}catch(e){if(sequence===prepareSequence){if(!person){q('[data-choice]').textContent='Выберите героя';q('[data-choice-hint]').hidden=false;}status(e instanceof TypeError?'Не удалось связаться с локальным сервером.':e.message);}}}
function queuePrepare(){
  if(!installationReady)return;
  const pending=prepare();
  pendingPrepare=pending;
  q('[data-create]').disabled=true;
  status('Ищем героя и готовим сцену…');
  pending.finally(()=>{
    if(pendingPrepare!==pending)return;
    pendingPrepare=null;
    if(dialog.open&&!job)q('[data-create]').disabled=!session;
  });
}
opener.addEventListener('click',()=>{if(!project)return;context={id:project.id,revision:project.revision};person=null;people=[];tracks=null;session=null;job=null;view='source';pendingPrepare=null;observationOnly=false;
q('[data-steps]').value='8';q('[data-turbo]').checked=true;settingsLoadedJob=null;
q('.exo-foot .exo-muted').textContent='Результат сохранится отдельным дублем';
openingPosition=document.getElementById('source-video')?.currentTime||0;let range=rangeValues();try{const saved=JSON.parse(sessionStorage.getItem('exo-range:'+context.id)||'null');if(saved?.revision===context.revision&&Number.isFinite(saved.start)&&Number.isFinite(saved.end)&&saved.end>saved.start)range=saved;}catch{}q('[data-start]').value=range.start;q('[data-end]').value=range.end;q('[data-range-start]').value=range.start;q('[data-range-end]').value=range.end;q('[data-choice-hint]').hidden=false;q('[data-view-hint]').hidden=true;q('[data-create]').textContent='Создать ракурс';q('[data-audio-note]').textContent='Исходный звук сохранится';q('[data-audio-label]').textContent='Одна шкала · исходный звук';document.getElementById('source-video')?.pause();source.src=project.source.url;clearAlternate();q('[data-choice]').textContent='Выберите героя';status('');busy(false);mark();setView('source');dialog.showModal();loadResults();source.currentTime=range.start||0;thumbnails();offerRange();checkInstall();});
async function hideObservation(){const id=job;if(!id)return;try{await request(base()+'/jobs/'+encodeURIComponent(id)+'/cancel',{});job=null;if(timer)clearTimeout(timer);timer=null;busy(false);backgroundStatus.textContent='Расчёт продолжается. Откройте «Глазами героя», чтобы снова посмотреть прогресс.';backgroundStatus.hidden=false;status('Наблюдение скрыто. Расчёт продолжается.');}catch(e){status(e.message);}}
q('.exo-close').onclick=async()=>{if(job){backgroundStatus.textContent='Создание продолжается. Откройте «Глазами героя», чтобы увидеть прогресс.';backgroundStatus.hidden=false;}dialog.close();};dialog.addEventListener('close',()=>{if(installTimer)clearTimeout(installTimer);installTimer=null;installJob=null;++prepareSequence;job=null;stop();});dialog.addEventListener('cancel',()=>{if(job){backgroundStatus.textContent='Создание продолжается. Откройте «Глазами героя», чтобы увидеть прогресс.';backgroundStatus.hidden=false;}});
overlay.addEventListener('click',e=>{source.pause();result.pause();if(people.length>1){status('Нажмите на рамку нужного героя');return;}const r=stageRect(),x=(e.clientX-r.left)/r.width,y=(e.clientY-r.top)/r.height;if(x<0||x>1||y<0||y>1)return;tracks=null;person={point:{x,y,time:source.currentTime}};q('[data-choice]').textContent='✓ Герой выбран';q('[data-choice-hint]').textContent='Чтобы сменить героя, нажмите на другого человека в кадре';q('[data-choice-hint]').hidden=false;mark();thumbnails();clock();});
q('[data-play]').onclick=()=>{
  if(!source.paused){source.pause();result.pause();clock();return;}
  if(view==='result'){
    const s=selection();
    if(source.currentTime<s.start-.001||source.currentTime>=s.end-.001||result.ended)source.currentTime=s.start;
    if(Math.abs(result.currentTime-relativeTime())>1/60)result.currentTime=relativeTime();
    playMedia(result);
  }
  playMedia(source);clock();
};
source.addEventListener('play',clock);
source.addEventListener('pause',()=>{result.pause();clock();});
seek.oninput=()=>{
  const s=selection();
  source.currentTime=view==='result'?Math.max(s.start,Math.min(s.end,Number(seek.value))):Number(seek.value);
  if(result.getAttribute('src'))result.currentTime=relativeTime();
  clock();mark();
};
source.addEventListener('timeupdate',()=>{
  clock();mark();
  if(view!=='result')return;
  const s=selection();
  if(source.currentTime<s.start-.001||source.currentTime>=s.end-.001){source.pause();result.pause();return;}
  if(!result.seeking&&!source.seeking&&Math.abs(result.currentTime-relativeTime())>(source.paused?1/30:.09))result.currentTime=relativeTime();
});
source.addEventListener('loadedmetadata',()=>{
  source.currentTime=Math.min(tooLong()&&openingPosition?openingPosition:selection().start,source.duration||0);
  for(const el of dialog.querySelectorAll('.exo-range-sliders input'))el.max=source.duration;
  clock();mark();thumbnails();
});
source.addEventListener('ended',()=>{result.pause();clock();});
result.addEventListener('error',()=>{if(result.getAttribute('src'))status('Не удалось открыть файл ракурса. Проверьте доступ к файлу и попробуйте снова.');});
window.addEventListener('resize',mark);
for(const b of dialog.querySelectorAll('[data-view]'))b.onclick=()=>setView(b.dataset.view);
dialog.addEventListener('exo-example',e=>{if(!dialog.open||!e.detail?.url)return;result.src=e.detail.url;q('[data-view="result"]').disabled=false;setView('result');status('Готовый пример · результат предварительного расчёта');});
for(const field of dialog.querySelectorAll('.exo-range input'))field.addEventListener('change',()=>{++prepareSequence;pendingPrepare=null;job=null;stop();clearAlternate();busy(false);q('[data-view-hint]').hidden=true;session=null;person=null;people=[];tracks=null;mark();q('[data-range-start]').value=q('[data-start]').value;q('[data-range-end]').value=q('[data-end]').value;thumbnails();const s=selection();if(Number.isFinite(s.start)&&Number.isFinite(s.end)&&s.start>=0&&s.end>s.start&&s.end<=Math.round(source.duration*100)/100){if(!offerRange())queuePrepare();}else{q('[data-create]').disabled=true;status('Проверьте начало и конец участка.');}});
for(const [slider,input] of [['[data-range-start]','[data-start]'],['[data-range-end]','[data-end]']]){q(slider).addEventListener('input',()=>{q(input).value=q(slider).value;source.currentTime=Number(q(slider).value);thumbnails();});q(slider).addEventListener('change',()=>q(input).dispatchEvent(new Event('change')));}
function showAlternate(url, draft) {
  const button=q('[data-view="result"]');
  button.textContent=draft?'Черновой ракурс':'Глазами героя';
  button.disabled=false;
  sideBySide.hidden=false;
  saveLink.hidden=draft;if(!draft)saveLink.href=url;
  if (result.getAttribute('src')===url) return;
  result.src=url;
  result.currentTime=relativeTime();
  if (view==='result' && !source.paused) playMedia(result);
}
function clearAlternate() {
  saveLink.hidden=true;saveLink.removeAttribute('href');
  setView('source');
  result.removeAttribute('src');result.load();
  const button=q('[data-view="result"]');
  button.textContent='Глазами героя';
  button.disabled=true;
  sideBySide.hidden=true;
}
async function poll(){
  const id=job;
  try {
    const data=await request(base()+'/jobs/'+encodeURIComponent(id));
    if(job!==id)return;
    if(settingsLoadedJob!==id){setJobSettings(data);settingsLoadedJob=id;}
    status(data.stage||data.status);
    const p=q('[data-progress]');
    if(Number.isFinite(data.progress))p.value=data.progress;else p.removeAttribute('value');
    if(data.preview_url)showAlternate(data.preview_url,true);
    if(data.status==='completed'){
      job=null;busy(false);backgroundStatus.hidden=true;
      if(data.result_url){
        showAlternate(data.result_url,false);
        setView('result');
        q('[data-create]').textContent='Создать ещё один дубль';
        if(data.reuse)q('[data-create]').hidden=true;
        if(!data.reuse)loadResults();
      }
      status(data.reuse?'Ракурс готов':data.stage||'Готово · новый дубль сохранён в проекте');
      await refresh();return;
    }
    if(['failed','cancelled'].includes(data.status)){
      job=null;busy(false);status(data.error||(data.status==='cancelled'?'Создание отменено':'Не удалось создать ракурс'));return;
    }
    timer=setTimeout(poll,1200);
  }catch(e){if(job!==id)return;job=null;showError(e);}
}
q('[data-create]').onclick=async()=>{if(!installationReady){status(tx('Сначала установите компоненты режима.','Install the components for this mode first.'));return;}
  if(pendingPrepare||job||!dialog.open||q('[data-create]').disabled)return;
  const s=selection();
  if(offerRange())return;
  if(!person){status('Сначала нажмите на героя в кадре.');return;}
  if(!Number.isFinite(s.start)||!Number.isFinite(s.end)||s.start<0||s.end<=s.start||s.end>source.duration&&Math.round(s.end*100)!==Math.round(source.duration*100)){status('Проверьте начало и конец участка.');return;}
  const owner=context;
  const repeat=!saveLink.hidden;
  const seed=repeat?crypto.getRandomValues(new Uint32Array(1))[0]:42;
  busy(true);status('Подготавливаем ракурс…');
  try{sessionStorage.setItem('exo-range:'+context.id,JSON.stringify({...s,revision:context.revision}));}catch{}
  try{
    const data=await request(base()+'/create',{revision:context.revision,session_id:session,selection:s,person:person.id!=null?{id:person.id}:person,audio_mode:'original',steps:Number(q('[data-steps]').value),turbo:q('[data-turbo]').checked,seed});
    if(owner!==context)return;
    job=data.job_id;
    observationOnly=!!data.observation_only;
    if(data.observation_only||data.reuse)q('.exo-foot .exo-muted').textContent='Просмотр существующего расчёта';
    backgroundStatus.hidden=true;
    q('[data-cancel]').textContent=data.cancel_label||(observationOnly?'Прекратить наблюдение':'Отменить создание');
    if(!job)throw Error('Не получен номер задания.');
    if(dialog.open)poll();
    else{backgroundStatus.textContent='Создание продолжается. Откройте «Глазами героя», чтобы увидеть прогресс.';backgroundStatus.hidden=false;job=null;}
  }catch(e){if(context===owner)showError(e);}
};
q('[data-cancel]').onclick=async()=>{if(!job)return;if(observationOnly){await hideObservation();return;}try{await request(base()+'/jobs/'+encodeURIComponent(job)+'/cancel',{});status('Отменяем создание…');}catch(e){status(e.message);}};
})();
