/* Isolated UI adapter. Endpoints are provided by the Exo2Ego backend, not simulated here. */
(()=>{
'use strict';
const opener=document.getElementById('exo-open'); if(!opener)return;
const backgroundStatus=document.createElement('span');backgroundStatus.className='exo-background-status';backgroundStatus.setAttribute('role','status');backgroundStatus.hidden=true;opener.after(backgroundStatus);
const dialog=document.createElement('dialog');dialog.className='exo-dialog';dialog.setAttribute('aria-labelledby','exo-title');
const en=()=>!!globalThis.studioEnglish;
const tx=(ru,english)=>en()?english:ru;
function timeField(key,label){
  const buttons=[[-1,false],[-1,true],[1,true],[1,false]].map(([delta,frame])=>{
    const text=(delta<0?'−':'+')+(frame?tx('кадр','frame'):tx('1 с','1 s'));
    return `<button type="button" data-boundary="${key}" data-shift="${delta}" data-unit="${frame?'frame':'second'}" aria-label="${label} ${text}">${text}</button>`;
  }).join('');
  return `<div class="time-field"><label for="exo-${key}">${label} · ${tx('мин:сек','min:sec')}</label>
    <input id="exo-${key}" data-${key} type="text" spellcheck="false" value="00:00">
    <div class="time-buttons">${buttons}</div></div>`;
}
dialog.innerHTML=`<header class="exo-head"><div><h2 id="exo-title">Глазами героя</h2><span class="exo-muted">Новый ракурс выбранного участка</span></div><button type="button" class="exo-close" aria-label="Закрыть">×</button></header>
<div class="exo-body"><div><div class="exo-stage"><video data-source playsinline preload="metadata"></video><video data-result playsinline preload="metadata" muted hidden></video><div class="exo-overlay" aria-label="Выбор героя на кадре" title="Нажмите на героя"><div class="exo-box" hidden></div><div class="exo-point" hidden></div></div></div><div class="exo-controls"><button type="button" data-play aria-label="Воспроизвести">▶</button><input data-seek type="range" min="0" max="1" step="0.01" value="0" aria-label="Позиция видео"><span data-clock class="exo-time">0:00 / 0:00</span></div><div class="exo-controls exo-tabs" aria-label="Сравнение"><button type="button" data-view="source" aria-pressed="true">Исходник</button><button type="button" data-view="result" aria-pressed="false" disabled>Глазами героя</button><span data-audio-label class="exo-muted" hidden>Одна шкала · исходный звук</span></div>
<div class="range-fields range-primary exo-range">
  ${timeField('start',tx('Начало','Start'))}
  ${timeField('end',tx('Конец','End'))}
  <div class="range-quick">
    <label class="duration-field">${tx('Длина · с','Length · s')}<input data-duration type="number" step="any" min="0" required></label>
    <div class="duration-presets" role="group" aria-label="${tx('Длительность','Duration')}">
      ${[5,10,15].map(t=>`<button type="button" data-duration-preset="${t}" ${t===10?'data-range-from-start':''}>${t}${tx(' с',' s')}</button>`).join('')}
    </div>
    <button type="button" data-range-from-position hidden></button>
  </div>
  <p data-range-note role="status" hidden></p>
  <details><summary>${tx('Шкала участка','Section timeline')}</summary>
    <div class="exo-range-sliders"><label>Начало<input type="range" data-range-start min="0" step="0.01"></label><label>Конец<input type="range" data-range-end min="0" step="0.01"></label></div>
  </details>
</div></div>
<div class="exo-side"><p data-analysis-note hidden></p><div class="exo-choice" hidden><h3 data-choice>Выберите героя</h3><p data-choice-hint class="exo-muted">Поставьте видео на паузу и нажмите на человека в кадре</p><div class="exo-thumbs" aria-label="Проверка героя"><button type="button" data-thumb="0"><video muted preload="auto" playsinline></video><span>Начало</span><i></i></button><button type="button" data-thumb="1"><video muted preload="auto" playsinline></video><span>Середина</span><i></i></button><button type="button" data-thumb="2"><video muted preload="auto" playsinline></video><span>Конец</span><i></i></button></div><p data-view-hint class="exo-muted" hidden></p></div>
<h3 class="exo-length"><span data-length></span><small><span data-parts></span><span data-joined hidden> → ${tx('1 ролик','1 video')}</span></small></h3>
<div class="generation-settings exo-quality">
  <div class="generation-mp-option"><label for="exo-resolution">${tx('Разрешение · Мп','Resolution · MP')}</label>
    <select id="exo-resolution" data-resolution></select>
  </div>
  <div class="generation-steps-option"><label for="exo-steps">Шаги</label>
    <span class="number-stepper">
      <button type="button" data-step-delta="-1" aria-label="${tx('Уменьшить число шагов','Decrease steps')}">−</button>
      <input id="exo-steps" data-steps type="number" min="1" max="10000" step="1" value="8" required aria-describedby="exo-steps-hint">
      <button type="button" data-step-delta="1" aria-label="${tx('Увеличить число шагов','Increase steps')}">+</button>
    </span>
  </div>
  <label class="exo-turbo"><input type="checkbox" data-turbo checked> Turbo-LoRA</label>
  <span class="exo-muted" id="exo-steps-hint"></span>
</div>
<p data-audio-note class="exo-muted">Исходный звук сохранится</p><div data-status class="exo-status" role="status" aria-live="polite"></div><progress class="exo-progress" data-progress max="100" hidden></progress></div></div>
<footer class="exo-foot"><span class="exo-muted">Результат сохранится отдельным дублем</span><div class="exo-actions"><button type="button" data-cancel hidden>Отменить создание</button><button type="button" data-analyze class="primary" hidden>Анализировать весь участок</button><button type="button" data-create class="primary">Создать ракурс</button></div></footer>`;document.body.append(dialog);
const q=s=>dialog.querySelector(s),source=q('[data-source]'),result=q('[data-result]'),overlay=q('.exo-overlay'),box=q('.exo-box'),point=q('.exo-point'),seek=q('[data-seek]');let context,person=null,people=[],session=null,job=null,timer=null,view='source',tracks=null,prepareSequence=0,observationOnly=false,pendingPrepare=null,openingPosition=0;
const savedPanel=document.createElement('div');savedPanel.className='exo-saved';savedPanel.hidden=true;savedPanel.setAttribute('role','status');q('.exo-side').prepend(savedPanel);
const installPanel=document.createElement('section');installPanel.className='exo-install';installPanel.hidden=true;installPanel.setAttribute('aria-live','polite');savedPanel.after(installPanel);
let installationReady=false,installTimer=null,installJob=null;
let prepareTimer=null,rendering=false;
function syncChoice(){
  const ready=!!session&&installationReady;
  q('.exo-choice').hidden=!ready;
  overlay.hidden=!ready||view!=='source';
  overlay.inert=!ready||rendering;
  q('[data-create]').hidden=!ready||rendering;
}
function resetAnalysis(){
  clearTimeout(prepareTimer);prepareTimer=null;
  ++prepareSequence;pendingPrepare=null;
  person=null;people=[];tracks=null;session=null;
  q('[data-choice]').textContent='';
  q('[data-analysis-note]').hidden=true;
  q('[data-view-hint]').hidden=true;
  q('[data-analyze]').hidden=true;
  syncChoice();
}
const resolution=q('[data-resolution]');
// Keep the pairs in sync with casual_exo2ego/resolution.py (width × height).
const minSide=384,sizeStep=64,maxPixels=640*640;
const sizeGroups=[tx('Вертикальные','Portrait'),tx('Квадратные','Square'),tx('Горизонтальные','Landscape')].map(label=>{
  const group=document.createElement('optgroup');group.label=label;resolution.append(group);return group;
});
for(let width=minSide;width*minSide<=maxPixels;width+=sizeStep){
  for(let height=minSide;width*height<=maxPixels;height+=sizeStep){
    if(9*Math.max(width,height)>16*Math.min(width,height))continue;
    const mp=(width*height/1e6).toFixed(2);
    const size=en()?mp+' MP':mp.replace('.',',')+' Мп';
    sizeGroups[Math.sign(width-height)+1].append(new Option(`${size} · ${width} × ${height}`,`${width}x${height}`));
  }
}
function setResolution(data){
  const value=`${data.width}x${data.height}`;
  resolution.value=Array.from(resolution.options).some(option=>option.value===value)?value:'640x640';
}
setResolution({});
let settingsLoadedJob=null;
const stepsInput=q('[data-steps]'),turboInput=q('[data-turbo]');
const defaultSteps=()=>turboInput.checked?8:20;
let manualSteps=false,settingsEdited=false;
resolution.onchange=()=>{settingsEdited=true;};
function syncSteps(){
  const n=stepsInput.valueAsNumber;
  for(const button of dialog.querySelectorAll('[data-step-delta]')){
    button.disabled=stepsInput.disabled||(Number(button.dataset.stepDelta)<0?n<=Number(stepsInput.min):n>=Number(stepsInput.max));
  }
  q('#exo-steps-hint').textContent=tx('Шагов по умолчанию · ','Default steps · ')+defaultSteps();
}
function setJobSettings(data){
  settingsEdited=false;
  if(data.width&&data.height)setResolution(data);
  turboInput.checked=data.turbo!==false;
  stepsInput.value=Number.isInteger(data.steps)&&data.steps>0?data.steps:defaultSteps();
  manualSteps=stepsInput.valueAsNumber!==defaultSteps();
  syncSteps();
}
stepsInput.oninput=()=>{manualSteps=stepsInput.valueAsNumber!==defaultSteps();settingsEdited=true;syncSteps();};
for(const button of dialog.querySelectorAll('[data-step-delta]')){
  button.onclick=()=>{
    if(Number(button.dataset.stepDelta)<0)stepsInput.stepDown();else stepsInput.stepUp();
    stepsInput.dispatchEvent(new Event('input',{bubbles:true}));
  };
}
turboInput.onchange=()=>{settingsEdited=true;if(!manualSteps)stepsInput.value=defaultSteps();syncSteps();};
// Studio sets studioEnglish before deferred feature scripts run. Translate this
// feature's dynamic messages as well as its initial markup, without touching
// other screens or server-provided HTML.
if(en()){
  const words=[
    ['Разрешение','Resolution'],['Анализировать весь участок','Analyze full selection'],
    ['Подготовка кадров','Preparing frames'],['Соединяем части ракурса','Joining perspective clips'],
    ['Проверка видео','Checking video'],['Поиск человека','Finding the subject'],['Положение тела','Estimating body pose'],
    ['Черновая проекция и направления','Projecting the scene and estimating viewing directions'],
    ['Видеореференс Qwen','Qwen video reference'],['Кодирование проекции','Encoding the projection'],
    ['Кодирование тела','Encoding body pose'],['Кодирование движения камеры','Encoding camera motion'],
    ['Декодирование видео','Decoding video'],['Создаём ракурс','Creating perspective'],
    ['Человек не найден. Выберите участок, где герой хорошо виден.','No person found. Select a section where the subject is clearly visible.'],
    ['На этом участке герой теряется. Подвиньте начало ближе к моменту, где он хорошо виден.','Tracking was lost. Move the start closer to a frame where the subject is clearly visible.'],
    ['Повторите анализ выбранного участка.','Analyze the selected section again.'],
    ['Нажмите на героя','Select the subject'],
    ['Результат сохранится отдельным дублем','The result will be saved as a separate take'],['Новый ракурс выбранного участка','A new perspective for the selected section'],['Поставьте видео на паузу и нажмите на человека в кадре','Pause the video and select a person in the frame'],['Чтобы сменить героя, нажмите на другого человека в кадре','To change the subject, select another person in the frame'],['Направление взгляда оценивается по движению. Проверьте героя на трёх кадрах.','The viewing direction is estimated from motion. Check the subject in all three frames.'],['Направление взгляда оценено по движению. Проверьте момент прыжка.','The viewing direction is estimated from motion. Check the jump.'],
    ['Не удалось загрузить сохранённые ракурсы.','Could not load saved perspectives.'],['Не удалось открыть файл ракурса. Проверьте доступ к файлу и попробуйте снова.','Could not open the perspective file. Check access and try again.'],['Не удалось связаться с локальным сервером.','Could not connect to the local server.'],['Не удалось начать просмотр. Откройте ролик ещё раз.','Could not start playback. Open the video again.'],['Компонент ракурса пока недоступен. Исходник и выбор сохранены в редакторе.','The perspective component is unavailable. The source and selection remain in the editor.'],['Проверяем сохранённые ракурсы…','Checking saved perspectives…'],['Ищем героя и готовим сцену…','Finding the subject and preparing the scene…'],['Подготавливаем ракурс…','Preparing the perspective…'],['Создание продолжается. Откройте «Глазами героя», чтобы увидеть прогресс.','Creation continues. Open “Through their eyes” to see progress.'],['Расчёт продолжается. Откройте «Глазами героя», чтобы снова посмотреть прогресс.','Processing continues. Reopen “Through their eyes” to see progress.'],['Наблюдение скрыто. Расчёт продолжается.','Progress hidden. Processing continues.'],['Герой виден неуверенно на этом кадре · проверьте выделение','Subject tracking is uncertain in this frame · check the selection'],
    ['Сначала нажмите на героя в кадре.','Select the subject in the frame first.'],['Нажмите на рамку нужного героя','Select the frame around the subject'],['Нажмите на нужного человека в кадре','Select the person in the frame'],['Проверьте начало и конец участка.','Check the start and end of the section.'],['Загружаем видео, попробуйте ещё раз.','Video is loading. Try again.'],['В исходнике нет звуковой дорожки','The source has no audio track'],['Исходный звук сохранится','Original audio will be preserved'],['Исходник слева, новый ракурс справа','Source on the left, new perspective on the right'],['Выбор героя на кадре','Select the subject in the frame'],['Проверка героя','Check the subject'],['Позиция видео','Video position'],['Воспроизвести','Play'],['Пауза','Pause'],['Закрыть','Close'],['Сначала выберите участок','Choose a section first'],['Выберите героя','Choose a subject'],['Выбрать героя','Select subject'],['✓ Герой выбран','✓ Subject selected'],['С начала участка','From section start'],['С текущего кадра','From current frame'],['Точное время','Exact time'],['Параметры генерации','Generation settings'],['Шаги','Steps'],['Участок','Section'],['Начало','Start'],['Середина','Middle'],['Конец','End'],['Глазами героя','Through their eyes'],['Черновой ракурс','Draft perspective'],['Готовые ракурсы','Saved perspectives'],['Сохранённый ракурс','Saved perspective'],['Показан сохранённый ракурс','Saved perspective shown'],['Создать ещё один дубль','Create another take'],['Создать ракурс','Create perspective'],['Показать ход расчёта','Show progress'],['Посмотреть ракурс','View perspective'],['Посмотреть','View'],['Повторить','Retry'],['Сохранить MP4','Save MP4'],['Рядом','Side by side'],['Исходник','Source'],['Сравнение','Compare'],['Отменить создание','Cancel creation'],['Прекратить наблюдение','Stop watching'],['Отменяем создание…','Cancelling…'],['Создание отменено','Creation cancelled'],['Ракурс готов','Perspective ready'],['Готово · новый дубль сохранён в проекте','Ready · a separate take was saved in the project'],['Не удалось создать ракурс','Could not create the perspective'],['Не удалось выполнить действие','Could not complete the action'],['Не получен номер задания.','No job ID was returned.'],['Просмотр существующего расчёта','Viewing an existing job'],['Готовый пример · результат предварительного расчёта','Example · previously rendered result'],['Одна шкала · исходный звук','Shared timeline · original audio'],['Одна шкала','Shared timeline'],['Готов отдельный фрагмент','The separate clip is ready'],['Создание не завершено','Creation did not complete'],['В очереди','Queued'],['Подготовка','Preparing'],[' ш.',' steps']
  ].sort((a,b)=>b[0].length-a[0].length);
  words.push(['Кодирование исходного видео','Encoding source video'],['Создание ракурса','Creating perspective'],['Сохраняем отдельный дубль','Saving a separate take'],['Восстановление сцены','Reconstructing the scene'],['Загрузка модели','Loading model']);
  words.unshift(['Не хватило видеопамяти. Закройте другие программы, использующие видеокарту, или выберите карту с большей памятью. Исходник сохранён.', 'Not enough GPU memory. Close other GPU applications or select a GPU with more memory. Your source is safe.']);
  const convert=value=>{let out=value;for(const [ru,eng] of words)out=out.replaceAll(ru,eng);return out.replace(/Часть (\d+) из (\d+)/g,'Part $1 of $2').replace(/шаг (\d+) из (\d+)/g,'step $1 of $2').replace(/(\d),(\d{2}) с\b/g,'$1.$2 s').replace(/ · с(?=$|\s)/g,' · s');};
  const apply=node=>{if(node.nodeType===3){const v=convert(node.nodeValue);if(v!==node.nodeValue)node.nodeValue=v;return;}if(node.nodeType!==1)return;for(const attr of ['aria-label','title','placeholder']){const v=node.getAttribute(attr);if(v){const next=convert(v);if(next!==v)node.setAttribute(attr,next);}}for(const child of node.childNodes)apply(child);};
  apply(dialog);apply(opener);apply(backgroundStatus);
  new MutationObserver(records=>{for(const r of records){if(r.type==='characterData')apply(r.target);else if(r.type==='attributes')apply(r.target);else r.addedNodes.forEach(apply);}}).observe(dialog,{subtree:true,childList:true,characterData:true,attributes:true,attributeFilter:['aria-label','title','placeholder']});
  new MutationObserver(()=>apply(backgroundStatus)).observe(backgroundStatus,{subtree:true,childList:true,characterData:true});
}
const fmt=t=>en()?`${(t||0).toFixed(2)} s`:`${(t||0).toFixed(2).replace('.',',')} с`;
const status=t=>q('[data-status]').textContent=globalThis.studioMessage?.(t)??t;
let selectedRange={start:0,end:0};
const selection=()=>({...selectedRange});
const durationInput=q('[data-duration]');
const sourceFrame=()=>1/(project?.source?.fps||24);
const note=q('[data-range-note]');
function rangeNote(text=''){note.textContent=text;note.hidden=!text;}
function syncSliders(){
  for(const key of ['start','end']){
    const slider=q('[data-range-'+key+']');
    slider.max=videoDuration();
    slider.value=selectedRange[key];
  }
}
function displayRange(range){
  // Keep the original frame times. Only the formatted labels round to hundredths.
  selectedRange={start:range.start,end:range.end};
  putTime('exo-start',range.start);
  putTime('exo-end',range.end);
  durationInput.value=Number((range.end-range.start).toFixed(6));
  syncSliders();rangeNote();
}
const relativeTime=()=>Math.max(0,source.currentTime-selection().start);
const presetSeconds=10;
const partsPlural=new Intl.PluralRules(en()?'en':'ru');
const videoDuration=()=>Number(project?.source?.video_duration||source.duration||project?.source?.duration);
const durationText=t=>Number.isInteger(t)?t+tx(' с',' s'):fmt(t);
const currentFrame=()=>Number.isFinite(source.currentTime)?source.currentTime:openingPosition;
function validRange(s){
  return Number.isFinite(s.start)&&Number.isFinite(s.end)&&s.start>=0&&s.end>s.start&&s.end<=videoDuration()+1e-6;
}
function updateLength(){
  const s=selection(),length=s.end-s.start;
  const valid=Number.isFinite(length)&&length>0;
  const label=valid?durationText(Math.round(length*100)/100):'—';
  q('[data-length]').textContent=tx('Длина POV · ','POV length · ')+label;
  const frames=length<=1.87+1e-9?56:Math.max(57,Math.round(length*30));
  const parts=1+Math.ceil((frames-56)/50);
  const unit={one:tx('часть','part'),few:'части',many:'частей',other:tx('части','parts')}[partsPlural.select(parts)];
  q('[data-parts]').textContent=valid?`${parts} ${unit}`:'';
  q('[data-joined]').hidden=!valid||parts===1;
  for(const preset of dialog.querySelectorAll('[data-duration-preset]')){
    preset.setAttribute('aria-pressed',String(Math.abs(length-Number(preset.dataset.durationPreset))<1e-7));
  }
}
function updatePositionButton(){
  const button=q('[data-range-from-position]'),s=selection(),start=currentFrame(),remaining=videoDuration()-start;
  const length=Math.min(presetSeconds,remaining);
  const same=Math.abs(start-s.start)<.001&&Math.abs(start+length-s.end)<.001;
  button.hidden=context?.id==='offline-example'||!Number.isFinite(length)||length<=0||same;
  if(button.hidden)return;
  const label=tx('С текущего кадра · ','From current frame · ')+durationText(length);
  if(button.textContent!==label)button.textContent=label;
}
function prepareSelection(delay=false){
  updateLength();updatePositionButton();
  const s=selection();
  q('[data-analyze]').hidden=true;
  syncChoice();
  if(!validRange(s)){
    q('[data-create]').disabled=true;
    status('Проверьте начало и конец участка.');return;
  }
  if(!installationReady)return;
  // Longer selections stay intact. Wait for a deliberate click before the first full analysis.
  if(s.end-s.start>presetSeconds+1e-9&&context.id!=='offline-example'&&!context.resume){
    q('[data-analyze]').hidden=false;
    q('[data-analysis-note]').textContent=tx('Сначала найдём героя на всём участке. Ролик создадим после вашего выбора.','First we’ll find the subject throughout the selection. We’ll create the video after you choose.');
    q('[data-analysis-note]').hidden=false;
    return;
  }
  if(delay){
    const sequence=prepareSequence;
    prepareTimer=setTimeout(()=>{
      prepareTimer=null;
      if(sequence===prepareSequence&&dialog.open)queuePrepare();
    },400);
  }else queuePrepare();
}
q('[data-analyze]').onclick=()=>queuePrepare();
function applyRange(range,position=range.start){
  if(!validRange(range)){
    displayRange(selection());
    rangeNote(tx('Проверьте начало и конец участка. Доступно до ','Check the section boundaries. The source ends at ')+timeCode(videoDuration())+'.');
    return;
  }
  const old=selection();
  displayRange(range);
  source.pause();openingPosition=position;source.currentTime=position;
  if(range.start!==old.start||range.end!==old.end)changeRange();
  else clock();
}
function chooseDuration(length){
  const total=videoDuration();
  if(!Number.isFinite(length)||length<=0||length>total+1e-6){
    displayRange(selection());
    rangeNote(tx('Введите длину больше нуля. Длительность исходника · ','Enter a positive length. Source duration · ')+fmt(total));
    return;
  }
  const previous=selection().start;
  const start=Math.min(Math.max(0,previous),Math.max(0,total-length));
  applyRange({start,end:start+length});
  if(previous-start>1e-6)rangeNote(tx('Чтобы сохранить длину, начало сдвинуто на ','To keep the full length, the start moved to ')+timeCode(start)+'.');
}
durationInput.onchange=()=>chooseDuration(durationInput.valueAsNumber);
for(const button of dialog.querySelectorAll('[data-duration-preset]')){
  button.onclick=()=>chooseDuration(Number(button.dataset.durationPreset));
}
q('[data-range-from-position]').onclick=()=>{
  const start=currentFrame();
  applyRange({start,end:Math.min(videoDuration(),start+presetSeconds)});
};
function clock(){
  const s=selection(),pov=view==='result',length=s.end-s.start;
  seek.min=pov?s.start:0;seek.max=pov?s.end:source.duration||1;seek.value=source.currentTime||0;
  q('[data-clock]').textContent=pov
    ?'POV · '+fmt(Math.min(length,relativeTime()))+' / '+fmt(length)
    :tx('Исходник · ','Source · ')+fmt(source.currentTime)+' / '+fmt(videoDuration());
  updatePositionButton();
  q('[data-play]').textContent=source.paused?'▶':'❚❚';
  q('[data-play]').setAttribute('aria-label',source.paused?'Воспроизвести':'Пауза');
  q('[data-range-start]').parentElement.firstChild.textContent=tx('Начало ','Start ')+fmt(s.start);
  q('[data-range-end]').parentElement.firstChild.textContent=tx('Конец ','End ')+fmt(s.end);
  const positions=thumbTimes();
  dialog.querySelectorAll('[data-thumb]').forEach((b,i)=>b.classList.toggle('active',Math.abs(source.currentTime-positions[i])<.08));
}
function trackFrame(track,time){
  if(!track?.frames?.length)return;
  const s=selection(),start=track.start??s.start;
  if(time<start||time>s.end)return;
  const fps=track.fps||track.frames.length/(s.end-start);
  return track.frames[Math.min(track.frames.length-1,Math.round((time-start)*fps))];
}
function thumbTimes(){
  const s=selection(),step=tracks?.fps?1/tracks.fps:1/30;
  return [s.start,(s.start+s.end)/2,Math.max(s.start,s.end-step)];
}
function placeThumbBox(v){
  const el=v.parentElement.querySelector('i'),frame=trackFrame(tracks,v._exoTarget);
  el.hidden=true;
  if(!frame?.box||!v.videoWidth||!v.videoHeight||!v.clientWidth||!v.clientHeight)return;
  // Match object-fit: contain, including the side bars of a vertical source.
  const scale=Math.min(v.clientWidth/v.videoWidth,v.clientHeight/v.videoHeight);
  const width=v.videoWidth*scale,height=v.videoHeight*scale;
  const [x,y,w,h]=frame.box;
  Object.assign(el.style,{
    left:((v.clientWidth-width)/2+x*width)+'px',top:((v.clientHeight-height)/2+y*height)+'px',
    width:(w*width)+'px',height:(h*height)+'px'
  });
  el.hidden=false;
}
const thumbObserver=new ResizeObserver(entries=>entries.forEach(entry=>placeThumbBox(entry.target)));
dialog.querySelectorAll('[data-thumb] video').forEach(v=>thumbObserver.observe(v));
function thumbnails(){
  if(!session||!installationReady||!dialog.open)return;
  const times=thumbTimes();
  dialog.querySelectorAll('[data-thumb]').forEach((b,i)=>{
    const v=b.querySelector('video');v._exoTarget=times[i];
    const seekThumb=()=>{
      if(v.readyState<1||!Number.isFinite(v.duration))return;
      const target=Math.min(v._exoTarget,Math.max(0,v.duration-.01));
      if(Math.abs(v.currentTime-target)>.005){v.style.visibility='hidden';v.currentTime=target;}
      else if(!v.seeking&&v.readyState>=2)v.style.visibility='visible';
      placeThumbBox(v);
    };
    v.onloadedmetadata=seekThumb;v.onloadeddata=seekThumb;v.onseeked=seekThumb;
    if(v.getAttribute('src')!==source.getAttribute('src')){
      v.style.visibility='hidden';v.src=source.getAttribute('src');
    }else seekThumb();
    b.onclick=()=>{
      source.pause();result.pause();source.currentTime=times[i];
      if(result.getAttribute('src'))result.currentTime=relativeTime();
      clock();mark();
    };
  });
}
function stageRect(){const r=overlay.getBoundingClientRect(),ar=source.videoWidth/source.videoHeight||16/9,container=r.width/r.height;const w=container>ar?r.height*ar:r.width,h=w/ar;return {left:r.left+(r.width-w)/2,top:r.top+(r.height-h)/2,width:w,height:h,ox:(r.width-w)/2,oy:(r.height-h)/2};}
function mark(){box.hidden=true;point.hidden=true;overlay.querySelectorAll('.exo-person').forEach(el=>el.remove());if(!session||!installationReady||overlay.hidden)return;const r=stageRect();if(people.length>1)for(const candidate of people){const tr=candidate.tracks,frame=trackFrame(tr,source.currentTime),b=frame?.box||(!tr&&candidate.box);if(!b)continue;const [x,y,w,h]=b,button=document.createElement('button');button.type='button';button.className='exo-person';button.setAttribute('aria-label','Выбрать героя');Object.assign(button.style,{left:`${r.ox+x*r.width}px`,top:`${r.oy+y*r.height}px`,width:`${w*r.width}px`,height:`${h*r.height}px`});button.onclick=e=>{e.stopPropagation();if(rendering||!session||!people.includes(candidate))return;source.pause();result.pause();person={id:candidate.id,box:candidate.box};tracks=tr||null;q('[data-choice]').textContent='✓ Герой выбран';q('[data-choice-hint]').textContent='Чтобы сменить героя, нажмите на другого человека в кадре';q('[data-choice-hint]').hidden=false;status('');mark();thumbnails();};overlay.append(button);}if(!person)return;const frame=trackFrame(tracks,source.currentTime),currentBox=frame?.box||(!tracks&&person.box);if(currentBox){const [x,y,w,h]=currentBox;Object.assign(box.style,{left:`${r.ox+x*r.width}px`,top:`${r.oy+y*r.height}px`,width:`${w*r.width}px`,height:`${h*r.height}px`});box.hidden=false;}else if(person.point){Object.assign(point.style,{left:`${r.ox+person.point.x*r.width}px`,top:`${r.oy+person.point.y*r.height}px`});point.hidden=false;}if(!rendering&&frame&&frame.confidence<.5)status('Герой виден неуверенно на этом кадре · проверьте выделение');}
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
  overlay.hidden=which!=='source'||!installationReady||!session;
  if(!overlay.hidden)mark();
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
  const owner=context;
  installPanel.hidden=false;installPanel.replaceChildren();
  const heading=document.createElement('strong');heading.textContent=tx('Установите компоненты POV','Install POV components');installPanel.append(heading);
  const size=bytes=>bytes>0&&bytes<1e7?tx('меньше 0,01 ГБ','under 0.01 GB'):(bytes/1e9).toFixed(2).replace('.',tx(',','.'))+tx(' ГБ',' GB');
  const missing=(data.items||[]).filter(item=>!item.installed);
  if(missing.length){
    const details=document.createElement('details'),summary=document.createElement('summary'),list=document.createElement('ul');
    summary.textContent=tx('Что скачается','What will be downloaded');
    for(const item of missing){
      const row=document.createElement('li');
      row.textContent=(item.name||item.id)+(item.bytes>0?' · '+size(item.bytes):'');
      list.append(row);
    }
    details.append(summary,list);installPanel.append(details);
  }
  const terms=document.createElement('p');terms.textContent=tx('MiniMax H3: условия лицензии включают ограничения по территории и результатам. Pi3X: CC BY-NC 4.0, только некоммерческое использование.','MiniMax H3 license terms include restrictions on territory and outputs. Pi3X is CC BY-NC 4.0 and is for non-commercial use only.');installPanel.append(terms);
  for(const term of data.terms||[]){try{const url=new URL(term.url);if(url.protocol!=='https:')continue;const a=document.createElement('a');a.href=url.href;a.target='_blank';a.rel='noopener noreferrer';a.textContent=term.name||tx('Условия','Terms');installPanel.append(a,document.createTextNode(' '));}catch{}}
  const state=document.createElement('p');state.setAttribute('role','status');installPanel.append(state);
  const accept=document.createElement('button');accept.type='button';accept.className='primary';accept.textContent=tx('Принять и установить','Accept and install')+(Number.isFinite(data.bytes)?' · '+size(data.bytes):'');installPanel.append(accept);
  const cancel=document.createElement('button');cancel.type='button';cancel.textContent=tx('Остановить установку','Cancel installation');cancel.hidden=true;installPanel.append(cancel);
  function watch(id){
    installJob=id;accept.hidden=true;cancel.hidden=false;
    const current=()=>installJob===id&&dialog.open&&context===owner;
    async function tick(){
      try{
        const data=await request(base()+'/jobs/'+encodeURIComponent(id));
        if(!current())return;
        state.textContent=globalThis.studioMessage?.(data.stage||'')||data.stage||tx('Устанавливаем…','Installing…');
        if(data.status==='completed'){installJob=null;await checkInstall();return;}
        if(['failed','cancelled','interrupted'].includes(data.status)){
          installJob=null;accept.disabled=false;accept.hidden=false;cancel.hidden=true;
          state.textContent=data.error||tx('Установка остановлена. Можно повторить.','Installation stopped. You can retry.');
          return;
        }
        installTimer=setTimeout(tick,1200);
      }catch(e){
        if(!current())return;
        state.textContent=tx('Не удалось проверить установку. Откройте режим снова.','Could not check installation. Reopen this mode.');
      }
    }
    tick();
  }
  accept.onclick=async()=>{accept.disabled=true;state.textContent=tx('Запускаем установку…','Starting installation…');try{const data=await request(base()+'/install',{revision:context.revision,accept_terms:true});if(context!==owner||!dialog.open)return;if(!data.job_id)throw Error(tx('Установка не запущена','Installation did not start'));watch(data.job_id);}catch(e){state.textContent=globalThis.studioMessage?.(e.message)||e.message;accept.disabled=false;}};
  cancel.onclick=async()=>{if(!installJob)return;try{await request(base()+'/jobs/'+encodeURIComponent(installJob)+'/cancel',{});state.textContent=tx('Останавливаем установку…','Stopping installation…');}catch(e){state.textContent=globalThis.studioMessage?.(e.message)||e.message;}};
  if(data.job_id&&['queued','running','cancelling'].includes(data.status))watch(data.job_id);
}
async function checkInstall(){
  const owner=context;installationReady=false;syncChoice();installPanel.hidden=false;installPanel.textContent=tx('Проверяем компоненты…','Checking components…');
  try{const data=await request(base()+'/install');if(context!==owner||!dialog.open)return;if(data.ready){installationReady=true;installPanel.hidden=true;if(saveLink.hidden)prepareSelection();else{syncChoice();thumbnails();}}else renderInstall(data);}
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
    for(const [index,item] of items.entries()){const option=document.createElement('option');option.value=item.job_id;option.textContent=`${tx('Дубль','Take')} ${items.length-index} · ${item.turbo===false?tx('Без Turbo','No Turbo'):'Turbo'} · ${item.steps||8} ${tx('ш.','steps')} · ${item.width||640}×${item.height||640} · ${fmt(item.selection.start)} – ${fmt(item.selection.end)}`;select.append(option);}savedPanel.append(select);
    const button=document.createElement('button');button.type='button';button.textContent='Посмотреть';button.onclick=()=>{
      const item=items.find(x=>x.job_id===select.value);if(!item)return;
      resetAnalysis();job=null;stop();busy(false);
      displayRange(item.selection);
      updateLength();q('[data-analyze]').hidden=true;openingPosition=item.selection.start;source.pause();result.pause();source.currentTime=item.selection.start;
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
      setJobSettings({width:640,height:640,...item});
      q('[data-create]').textContent='Создать ещё один дубль';
      syncChoice();
      mark();thumbnails();clock();showAlternate(item.result_url,false);setView('result');status('Показан сохранённый ракурс');
    };savedPanel.append(button);
    if(openLast&&!job&&!rendering){openLast=false;button.click();}
  }catch(e){if(context!==owner||!dialog.open)return;savedPanel.replaceChildren();const text=document.createElement('span');text.textContent='Не удалось загрузить сохранённые ракурсы. ';const retry=document.createElement('button');retry.type='button';retry.textContent='Повторить';retry.onclick=loadResults;savedPanel.append(text,retry);}
}
function busy(on){
  rendering=on;savedPanel.inert=on;
  for(const field of dialog.querySelectorAll('.exo-range input,.exo-range button,[data-resolution],[data-steps],[data-turbo]'))field.disabled=on;
  syncSteps();syncChoice();
  q('[data-create]').disabled=on;
  q('[data-cancel]').hidden=!on;q('[data-progress]').hidden=!on;
}
function stop(){if(timer)clearTimeout(timer);timer=null;source.pause();result.pause();}
function showError(e){status(e.message||String(e));busy(false);}
function playMedia(media){
  media.play().catch(e=>{
    if(e.name==='AbortError'||!dialog.open)return;
    source.pause();result.pause();clock();
    status('Не удалось начать просмотр. Откройте ролик ещё раз.');
  });
}
async function prepare(){
  const sequence=++prepareSequence;
  try{
    const data=await request(base()+'/prepare',{revision:context.revision,selection:selection()});
    if(sequence!==prepareSequence||!dialog.open)return;
    session=data.session_id||null;syncChoice();
    q('[data-create]').textContent=data.preview_mode==='watch'?'Показать ход расчёта':data.preview_mode==='ready'?'Посмотреть ракурс':'Создать ракурс';
    const hint=q('[data-view-hint]');
    hint.textContent=typeof data.view_hint==='string'?data.view_hint:'';hint.hidden=!hint.textContent;
    status('');people=data.people||[];
    q('[data-choice]').textContent='Выберите героя';
    q('[data-choice-hint]').textContent='Поставьте видео на паузу и нажмите на человека в кадре';
    q('[data-choice-hint]').hidden=false;
    if(people.length===1&&people[0].track_complete!==false){
      person={id:people[0].id,box:people[0].box};tracks=people[0].tracks||null;
      q('[data-choice]').textContent='✓ Герой выбран';q('[data-choice-hint]').hidden=true;
    }else if(people.length>1)status('Нажмите на нужного человека в кадре');
    mark();thumbnails();
    if(data.source_has_audio===false){
      q('[data-audio-note]').textContent='В исходнике нет звуковой дорожки';
      q('[data-audio-label]').textContent='Одна шкала';
    }
    if(data.issues?.length)status(data.issues.map(x=>typeof x==='string'?x:x.message).join(' '));
    if(data.active_job_id||data.last_completed_job_id){
      job=data.active_job_id||data.last_completed_job_id;rememberRange(selection(),!!data.active_job_id);
      observationOnly=false;busy(!!data.active_job_id);poll();
    }
  }catch(e){
    if(sequence===prepareSequence&&dialog.open)status(e instanceof TypeError?'Не удалось связаться с локальным сервером.':e.message);
  }
}
function queuePrepare(){
  if(!dialog.open||!installationReady||pendingPrepare||job||!validRange(selection()))return;
  resetAnalysis();
  const pending=prepare();
  pendingPrepare=pending;
  q('[data-create]').disabled=true;
  const length=selection().end-selection().start;
  status(length>presetSeconds+1e-9
    ?tx('Ищем героя на всём участке · ','Finding the subject throughout the selection · ')+fmt(length)+tx('. Создание ролика ещё не началось.','. Video creation has not started yet.')
    :'Ищем героя и готовим сцену…');
  pending.finally(()=>{
    if(pendingPrepare!==pending)return;
    pendingPrepare=null;
    if(dialog.open&&!job){
      q('[data-create]').disabled=!session;
      if(!session){q('[data-create]').hidden=true;q('[data-analyze]').hidden=false;}
    }
  });
}
function rememberRange(value,active){
  try{
    const key='exo-range:'+context.id;
    if(active)sessionStorage.setItem(key,JSON.stringify({...value,active,revision:context.revision,editor:context.editor}));
    else sessionStorage.removeItem(key);
  }catch{}
}
opener.addEventListener('click',()=>{
if(!project||dialog.open)return;
context={id:project.id,revision:project.revision,editor:rangeValues()};
clearTimeout(installTimer);installTimer=null;installJob=null;
installationReady=false;job=null;view='source';observationOnly=false;
resetAnalysis();stop();
settingsLoadedJob=null;setJobSettings({width:640,height:640});
q('.exo-foot .exo-muted').textContent='Результат сохранится отдельным дублем';
const editorVideo=document.getElementById('source-video');
let range=context.editor;
try{
  const saved=JSON.parse(sessionStorage.getItem('exo-range:'+context.id)||'null');
  if(saved?.revision===context.revision&&saved.editor?.start===range.start&&saved.editor?.end===range.end&&
    Number.isFinite(saved.start)&&Number.isFinite(saved.end)&&validRange(saved)&&saved.active){range=saved;context.resume=true;}
}catch{}
displayRange(range);
q('[data-choice-hint]').textContent='Поставьте видео на паузу и нажмите на человека в кадре';q('[data-choice-hint]').hidden=false;q('[data-view-hint]').hidden=true;
q('[data-create]').textContent='Создать ракурс';
q('[data-audio-note]').textContent='Исходный звук сохранится';q('[data-audio-label]').textContent='Одна шкала · исходный звук';
editorVideo?.pause();
const position=editorVideo?.currentTime;
openingPosition=Number.isFinite(position)&&position>=range.start&&position<range.end?position:range.start||0;
source.src=project.source.url;clearAlternate();status('');busy(false);mark();setView('source');dialog.showModal();loadResults();
q('[data-analyze]').hidden=true;source.currentTime=openingPosition;thumbnails();updateLength();updatePositionButton();checkInstall();});
async function hideObservation(){const id=job,owner=context;if(!id)return;try{await request(base()+'/jobs/'+encodeURIComponent(id)+'/cancel',{});if(context!==owner||!dialog.open||job!==id)return;job=null;if(timer)clearTimeout(timer);timer=null;busy(false);backgroundStatus.textContent='Расчёт продолжается. Откройте «Глазами героя», чтобы снова посмотреть прогресс.';backgroundStatus.hidden=false;status('Наблюдение скрыто. Расчёт продолжается.');}catch(e){if(context===owner&&dialog.open&&job===id)status(e.message);}}
q('.exo-close').onclick=async()=>{if(job){backgroundStatus.textContent='Создание продолжается. Откройте «Глазами героя», чтобы увидеть прогресс.';backgroundStatus.hidden=false;}dialog.close();};dialog.addEventListener('close',()=>{if(dialog.open)return;if(installTimer)clearTimeout(installTimer);installTimer=null;installJob=null;resetAnalysis();job=null;stop();});dialog.addEventListener('cancel',()=>{if(job){backgroundStatus.textContent='Создание продолжается. Откройте «Глазами героя», чтобы увидеть прогресс.';backgroundStatus.hidden=false;}});
overlay.addEventListener('click',e=>{if(!session||!installationReady||overlay.hidden||rendering)return;source.pause();result.pause();if(people.length>1){status('Нажмите на рамку нужного героя');return;}const r=stageRect(),x=(e.clientX-r.left)/r.width,y=(e.clientY-r.top)/r.height;if(x<0||x>1||y<0||y>1)return;tracks=null;person={point:{x,y,time:source.currentTime}};q('[data-choice]').textContent='✓ Герой выбран';q('[data-choice-hint]').textContent='Чтобы сменить героя, нажмите на другого человека в кадре';q('[data-choice-hint]').hidden=false;mark();thumbnails();clock();});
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
  source.currentTime=Math.min(openingPosition,source.duration||0);
  syncSliders();
  clock();mark();thumbnails();
});
source.addEventListener('ended',()=>{result.pause();clock();});
result.addEventListener('error',()=>{if(result.getAttribute('src'))status('Не удалось открыть файл ракурса. Проверьте доступ к файлу и попробуйте снова.');});
window.addEventListener('resize',mark);
for(const b of dialog.querySelectorAll('[data-view]'))b.onclick=()=>setView(b.dataset.view);
dialog.addEventListener('exo-example',e=>{if(!dialog.open||!e.detail?.url)return;result.src=e.detail.url;q('[data-view="result"]').disabled=false;setView('result');status('Готовый пример · результат предварительного расчёта');});
function changeRange(){
  resetAnalysis();job=null;stop();clearAlternate();busy(false);
  q('[data-create]').textContent='Создать ракурс';
  q('.exo-foot .exo-muted').textContent='Результат сохранится отдельным дублем';
  status('');mark();
  context.resume=false;
  const s=selection();
  if(validRange(s)){
    if(source.currentTime<s.start||source.currentTime>s.end)source.currentTime=s.start;
    openingPosition=source.currentTime;
    thumbnails();clock();
  }
  prepareSelection(true);
}
function changeBoundary(key,value){
  const range=selection();
  range[key]=value;
  applyRange(range,key==='start'?range.start:Math.max(range.start,range.end-sourceFrame()));
}
for(const key of ['start','end']){
  const input=q('[data-'+key+']'),slider=q('[data-range-'+key+']');
  input.onchange=()=>changeBoundary(key,fieldSeconds(input.id));
  slider.oninput=()=>{
    source.currentTime=Number(slider.value);
    slider.parentElement.firstChild.textContent=tx(key==='start'?'Начало ':'Конец ',key==='start'?'Start ':'End ')+fmt(source.currentTime);
  };
  slider.onchange=()=>changeBoundary(key,Number(slider.value));
}
for(const button of dialog.querySelectorAll('[data-boundary]')){
  button.onclick=()=>{
    const {boundary,unit,shift}=button.dataset,range=selection();
    const delta=Number(shift)*(unit==='frame'?sourceFrame():1);
    if(boundary==='start'&&unit==='second'){
      const length=range.end-range.start;
      const start=Math.max(0,Math.min(videoDuration()-length,range.start+delta));
      applyRange({start,end:start+length});
    }else{
      changeBoundary(boundary,Math.max(0,Math.min(videoDuration(),range[boundary]+delta)));
    }
  };
}
for(const input of dialog.querySelectorAll('.exo-range input:not([type=range])')){
  input.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();input.blur();}};
}
function showAlternate(url, draft) {
  const button=q('[data-view="result"]');
  button.textContent=draft?'Черновой ракурс':'Глазами героя';
  button.disabled=false;
  saveLink.hidden=draft;
  if(!draft){
    saveLink.href=url;
    const s=selection();
    q('.exo-foot .exo-muted').textContent=tx('Дубль сохранён в проекте · ','Take saved in the project · ')+durationText(Math.round((s.end-s.start)*100)/100);
  }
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
  const id=job,owner=context,sequence=prepareSequence;
  const current=()=>dialog.open&&owner===context&&job===id&&prepareSequence===sequence;
  if(!id||!current())return;
  try {
    const data=await request(base()+'/jobs/'+encodeURIComponent(id));
    if(!current())return;
    if(settingsLoadedJob!==id){if(!settingsEdited)setJobSettings(data);settingsLoadedJob=id;}
    status(data.stage||data.status);
    const p=q('[data-progress]');
    if(Number.isFinite(data.progress))p.value=data.progress;else p.removeAttribute('value');
    if(data.preview_url)showAlternate(data.preview_url,true);
    if(data.status==='completed'){
      rememberRange(selection(),false);job=null;busy(false);backgroundStatus.hidden=true;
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
    if(['failed','cancelled','interrupted'].includes(data.status)){
      rememberRange(selection(),false);job=null;busy(false);status(data.error||(data.status==='cancelled'?'Создание отменено':'Не удалось создать ракурс'));return;
    }
    timer=setTimeout(poll,1200);
  }catch(e){if(!current())return;job=null;showError(e);}
}
q('[data-create]').onclick=async()=>{if(!installationReady){status(tx('Сначала установите компоненты режима.','Install the components for this mode first.'));return;}
  if(!session||pendingPrepare||job||rendering||!dialog.open||q('[data-create]').disabled)return;
  const s=selection();
  if(!stepsInput.reportValidity())return;
  const [width,height]=resolution.value.split('x').map(Number);
  if(!person){status('Сначала нажмите на героя в кадре.');return;}
  if(!validRange(s)){status('Проверьте начало и конец участка.');return;}
  const owner=context;
  const repeat=!saveLink.hidden;
  const seed=repeat?crypto.getRandomValues(new Uint32Array(1))[0]:42;
  busy(true);status('Подготавливаем ракурс…');
  try{
    const data=await request(base()+'/create',{revision:context.revision,session_id:session,selection:s,person:person.id!=null?{id:person.id}:person,audio_mode:'original',width,height,steps:Number(q('[data-steps]').value),turbo:q('[data-turbo]').checked,seed});
    if(owner!==context)return;
    job=data.job_id;
    observationOnly=!!data.observation_only;
    if(data.observation_only||data.reuse)q('.exo-foot .exo-muted').textContent='Просмотр существующего расчёта';
    backgroundStatus.hidden=true;
    q('[data-cancel]').textContent=data.cancel_label||(observationOnly?'Прекратить наблюдение':'Отменить создание');
    if(!job)throw Error('Не получен номер задания.');
    rememberRange(s,true);
    if(dialog.open)poll();
    else{backgroundStatus.textContent='Создание продолжается. Откройте «Глазами героя», чтобы увидеть прогресс.';backgroundStatus.hidden=false;job=null;}
  }catch(e){if(context===owner)showError(e);}
};
q('[data-cancel]').onclick=async()=>{
  if(!job)return;
  if(observationOnly){await hideObservation();return;}
  const owner=context,id=job;
  try{
    await request(base()+'/jobs/'+encodeURIComponent(id)+'/cancel',{});
    if(context===owner&&dialog.open&&job===id)status('Отменяем создание…');
  }catch(e){if(context===owner&&dialog.open&&job===id)status(e.message);}
};
})();
