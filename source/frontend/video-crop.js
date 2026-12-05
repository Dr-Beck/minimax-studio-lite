(() => {
'use strict';
const dialog=document.createElement('dialog');dialog.className='video-reference-dialog';
dialog.innerHTML=`<form method="dialog"><h2>${(globalThis.studioEnglish?"Video reference":"Видеореференс")}</h2><p>${(globalThis.studioEnglish?"Choose a section. By default the full frame is used at its original aspect ratio; the crop box is only needed to select an area. The source file is preserved.":"Выберите отрезок. По умолчанию используется весь кадр в исходных пропорциях; рамка нужна только для выделения области. Исходный файл сохранится.")}</p><div class="vr-preview"><video playsinline muted></video><canvas tabindex="0" aria-label="${(globalThis.studioEnglish?"Crop box: drag inside to move, or a corner to resize":"Рамка обрезки: потяните внутри для перемещения или за угол для размера")}"></canvas></div><div class="vr-row"><button type="button" data-play>▶ ${(globalThis.studioEnglish?"Section":"Отрезок")}</button><output data-time>${(globalThis.studioEnglish?"0.00 s":"0.00 с")}</output></div><div class="vr-row"><label>${(globalThis.studioEnglish?"Start, s":"Начало, с")}<input data-start type="number" min="0" step="0.01"></label><label>${(globalThis.studioEnglish?"End, s":"Конец, с")}<input data-end type="number" min="0" step="0.01"></label><label>${(globalThis.studioEnglish?"Duration, s":"Длина, с")}<input data-length type="number" min="0.05" step="0.01"></label><label>${(globalThis.studioEnglish?"Crop":"Рамка")}<select data-ratio><option value="free">${(globalThis.studioEnglish?"Free":"Свободная")}</option><option value="2:3">2:3</option><option value="3:4">3:4</option><option value="1:1">1:1</option><option value="16:9">16:9</option><option value="9:16">9:16</option></select></label><button type="button" data-full>${(globalThis.studioEnglish?"Full frame":"Весь кадр")}</button></div><div class="vr-row"><button type="button" data-auto>${(globalThis.studioEnglish?"Auto-frame face":"Авторамка по лицу")}</button><span data-auto-status>${(globalThis.studioEnglish?"You can move the box and resize it by its corners.":"Рамку можно двигать и менять за углы.")}</span></div><label>${(globalThis.studioEnglish?"What to use from the video":"Что взять из видео")}<select data-role><option value="motion">${(globalThis.studioEnglish?"Character motion":"Движение персонажа")}</option><option value="identity">${(globalThis.studioEnglish?"Character appearance":"Внешность персонажа")}</option><option value="camera">${(globalThis.studioEnglish?"Camera motion":"Движение камеры")}</option><option value="style">${(globalThis.studioEnglish?"Style":"Стиль")}</option><option value="general">${(globalThis.studioEnglish?"Other":"Другое")}</option></select></label><label>${(globalThis.studioEnglish?"Instruction for the writer":"Инструкция сценаристу")}<textarea data-description rows="3" maxlength="1500" placeholder="${(globalThis.studioEnglish?"For example: apply continuous wing flaps to the fairy. Preserve her appearance, the background and the camera.":"Например: перенести на фею непрерывные взмахи крыльев. Сохранить её внешность, фон и камеру нашего ролика.")}"></textarea></label><label class="vr-audio"><input data-strict-motion type="checkbox"> ${(globalThis.studioEnglish?"USE MOTION":"ВЗЯТЬ ДВИЖЕНИЯ")}</label><label class="vr-audio"><input data-long-motion type="checkbox"> ${(globalThis.studioEnglish?"Long mode · up to 60 s":"Длинный режим · до 60 с")}</label><small data-long-summary hidden></small><label><input data-audio type="checkbox"> ${(globalThis.studioEnglish?"Also use this reference audio":"Использовать также звук этого референса")}</label><p data-error role="alert"></p><div class="vr-row"><button type="button" data-cancel>${(globalThis.studioEnglish?"Cancel":"Отмена")}</button><button type="button" data-save>${(globalThis.studioEnglish?"Add reference":"Добавить референс")}</button></div></form>`;
for(const [name,title] of Object.entries({play:(globalThis.studioEnglish?"Play or pause the selected section":"Воспроизвести или остановить выбранный отрезок"),full:(globalThis.studioEnglish?"Use the full frame without cropping":"Использовать весь кадр без обрезки"),auto:(globalThis.studioEnglish?"Fit the crop box to the face in the section":"Подобрать рамку по лицу на кадрах отрезка"),cancel:(globalThis.studioEnglish?"Close without applying changes":"Закрыть без применения изменений"),save:(globalThis.studioEnglish?"Use the selected section and area":"Использовать выбранный отрезок и область")}))dialog.querySelector(`[data-${name}]`).title=title;
document.body.append(dialog);
const style=document.createElement('style');style.textContent='.video-reference-dialog{width:min(950px,94vw);max-height:94vh;overflow:auto;background:var(--panel,#20212b);color:inherit;border:1px solid #777;border-radius:14px;padding:20px}.video-reference-dialog::backdrop{background:#000a}.vr-preview{position:relative;width:100%;max-height:46vh;background:#111}.video-reference-dialog .vr-preview video{position:absolute;inset:0;display:block;width:100%;height:100%;max-height:none;aspect-ratio:auto;object-fit:fill;margin:0;border-radius:0}.vr-preview canvas{position:absolute;inset:0;width:100%;height:100%;touch-action:none;cursor:move}.vr-row{display:flex;gap:12px;flex-wrap:wrap;align-items:center;margin:12px 0}.vr-row input[type=number]{width:95px}.video-reference-dialog label{display:block;margin:8px 0}.video-reference-dialog textarea{width:100%;box-sizing:border-box}.video-reference-dialog [data-error]{color:#ff9b92}';document.head.append(style);
const timeline=document.createElement('div');timeline.className='vr-timeline';timeline.innerHTML=`<div class="vr-timeline-labels"><span data-from></span><span data-selection></span><span data-to></span></div><div class="vr-rail" aria-label="${(globalThis.studioEnglish?"Select a video section":"Выбор участка видео")}"><div class="vr-selected" data-handle="move" role="slider" tabindex="0" aria-label="${(globalThis.studioEnglish?"Move section":"Сдвинуть участок")}"></div><button type="button" class="vr-handle" data-handle="start" role="slider" aria-label="${(globalThis.studioEnglish?"Section start":"Начало участка")}"></button><button type="button" class="vr-handle" data-handle="end" role="slider" aria-label="${(globalThis.studioEnglish?"Section end":"Конец участка")}"></button><span class="vr-playhead" aria-hidden="true" hidden></span></div>`;
timeline.insertAdjacentHTML('beforeend',`<small class="vr-move-hint">${(globalThis.studioEnglish?"Drag the selection to the desired motion. Drag an edge to change its length.":"Перетащите выделение к нужному движению. Потяните за край, чтобы изменить длину.")}</small><label class="vr-overview" hidden>${(globalThis.studioEnglish?"Position in video":"Положение в ролике")}<input data-position type="range" min="0" step="0.01" aria-label="${(globalThis.studioEnglish?"Section position in video":"Положение участка в ролике")}"></label>`);
dialog.querySelector('.vr-preview').after(timeline);
style.textContent+='.vr-move-hint{display:block;color:var(--muted);font-size:12px;margin:4px 5px}.vr-timeline{margin:12px 5px 4px}.vr-timeline-labels{display:flex;flex-wrap:wrap;gap:6px;justify-content:space-between;font-size:12px;font-variant-numeric:tabular-nums}.vr-rail{position:relative;height:38px;margin:4px 5px;background:var(--surface,#38343c);border-radius:5px;touch-action:none}.vr-selected{position:absolute;top:0;height:100%;min-width:3px;background:color-mix(in srgb,var(--accent,#d8e7a2) 40%,transparent);border:2px solid var(--accent,#d8e7a2);box-sizing:border-box;cursor:grab;touch-action:none}.video-reference-dialog .vr-handle{position:absolute;top:0;width:12px;height:100%;padding:0;background:var(--accent,#d8e7a2);border:0;border-radius:3px;transform:translateX(-50%);cursor:ew-resize;touch-action:none}.vr-selected:focus-visible,.vr-handle:focus-visible{outline:2px solid var(--ink,#fff);outline-offset:3px}';
style.textContent+='.vr-rail{margin-left:22px;margin-right:22px}.video-reference-dialog .vr-handle{width:20px}.video-reference-dialog .vr-handle[data-handle=start]{transform:translateX(-100%)}.video-reference-dialog .vr-handle[data-handle=end]{transform:none}.video-reference-dialog .vr-overview{font-size:12px;margin:8px 0}.video-reference-dialog .vr-overview[hidden]{display:none}.vr-overview input{width:100%;touch-action:pan-y}';
style.textContent+='.vr-playhead{position:absolute;top:0;bottom:0;width:3px;background:#151515;box-shadow:0 0 0 2px #fff;transform:translateX(-50%);z-index:5;pointer-events:none}.vr-playhead[hidden]{display:none}';
const audioLabel=dialog.querySelector('[data-audio]').parentElement;audioLabel.className='vr-audio';audioLabel.lastChild.textContent=(globalThis.studioEnglish?" Use video reference audio":" Использовать звук видеореференса");style.textContent+='.video-reference-dialog .vr-audio{display:flex;align-items:center;gap:8px;cursor:pointer}.video-reference-dialog .vr-audio input{display:inline-block;flex:none;width:auto;margin:0}';
const $=s=>dialog.querySelector(s),video=$('video'),canvas=$('canvas'),ctx=canvas.getContext('2d');
let active=null,rect={x:0,y:0,width:1,height:1},drag=null;
function error(t){$('[data-error]').textContent=globalThis.studioMessage?.(t)??t;}
function dimensions(){canvas.width=video.videoWidth||640;canvas.height=video.videoHeight||360;$('.vr-preview').style.aspectRatio=canvas.width+'/'+canvas.height;$('.vr-preview').style.width='min(100%, '+(46*canvas.width/canvas.height)+'vh)';$('.vr-preview').style.margin='auto';}
function draw(){if(!active)return;const w=canvas.width,h=canvas.height;ctx.clearRect(0,0,w,h);ctx.fillStyle='#0008';ctx.fillRect(0,0,w,h);ctx.clearRect(rect.x*w,rect.y*h,rect.width*w,rect.height*h);ctx.strokeStyle='#8fffd0';ctx.lineWidth=Math.max(2,w/400);ctx.strokeRect(rect.x*w,rect.y*h,rect.width*w,rect.height*h);ctx.fillStyle='#8fffd0';const size=w/70;for(const x of [rect.x,rect.x+rect.width])for(const y of [rect.y,rect.y+rect.height])ctx.fillRect(x*w-size/2,y*h-size/2,size,size);}
function clamp(){rect.width=Math.min(1,Math.max(.01,rect.width));rect.height=Math.min(1,Math.max(.01,rect.height));rect.x=Math.max(0,Math.min(1-rect.width,rect.x));rect.y=Math.max(0,Math.min(1-rect.height,rect.y));}
function ratio(){const v=$('[data-ratio]').value;if(v==='free')return null;const [w,h]=v.split(':').map(Number);return w/h*canvas.height/canvas.width;}
function fitRatio(){const r=ratio();if(r){const cx=rect.x+rect.width/2,cy=rect.y+rect.height/2;rect.height=Math.min(1,rect.width/r);rect.width=rect.height*r;rect.x=cx-rect.width/2;rect.y=cy-rect.height/2;}clamp();draw();}
let timelineView=null,filmstripTimer=null,playheadFrame=null;
function updatePlayhead(){
  const cursor=$('.vr-playhead'),view=timelineView||{start:0,end:video.duration},time=video.currentTime;
  if(!active||!Number.isFinite(time)||!Number.isFinite(view.end)||view.end<=view.start||time<view.start||time>view.end){cursor.hidden=true;return;}
  cursor.hidden=false;cursor.style.left=((time-view.start)/(view.end-view.start)*100)+'%';
}
function loopAtEnd(){if(active&&!video.paused&&video.currentTime>=Number($('[data-end]').value))video.currentTime=Number($('[data-start]').value);}
function animatePlayhead(){playheadFrame=null;if(!active||video.paused)return;loopAtEnd();updatePlayhead();playheadFrame=requestAnimationFrame(animatePlayhead);}
video.addEventListener('play',()=>{if(playheadFrame===null)playheadFrame=requestAnimationFrame(animatePlayhead);});
video.addEventListener('pause',()=>{if(playheadFrame!==null)cancelAnimationFrame(playheadFrame);playheadFrame=null;updatePlayhead();});
video.addEventListener('seeked',updatePlayhead);
function drawTimeline(){
  const duration=video.duration,start=Number($('[data-start]').value),end=Number($('[data-end]').value);
  if(!Number.isFinite(duration)||duration<=0||!Number.isFinite(start)||!Number.isFinite(end))return;
  const view=timelineView||{start:0,end:duration},span=view.end-view.start;
  const selected=$('[data-handle="move"]'),a=$('[data-handle="start"]'),b=$('[data-handle="end"]');
  selected.style.left=((start-view.start)/span*100)+'%';selected.style.width=((end-start)/span*100)+'%';
  a.style.left=((start-view.start)/span*100)+'%';b.style.left=((end-view.start)/span*100)+'%';
  $('[data-from]').textContent=(globalThis.studioEnglish?"FROM ":"ОТ ")+start.toFixed(2)+(globalThis.studioEnglish?" s":" с");$('[data-to]').textContent=(globalThis.studioEnglish?"TO ":"ДО ")+end.toFixed(2)+(globalThis.studioEnglish?" s":" с");
  const seconds=n=>Number(n.toFixed(2)).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU');
  $('[data-selection]').textContent=(globalThis.studioEnglish?"Selected ":"Выбрано ")+seconds(end-start)+(globalThis.studioEnglish?" of ":" из ")+seconds(duration)+(globalThis.studioEnglish?" s":" с");
  for(const [el,value,min,max] of [[a,start,0,end-.05],[b,end,start+.05,duration],[selected,start,0,Math.max(0,duration-(end-start))]]){
    el.setAttribute('aria-valuemin',min.toFixed(2));el.setAttribute('aria-valuemax',max.toFixed(2));
    el.setAttribute('aria-valuenow',value.toFixed(2));el.setAttribute('aria-valuetext',value.toFixed(2)+(globalThis.studioEnglish?" s":" с"));
  }
  const position=$('[data-position]');position.max=String(Math.max(0,duration-(end-start)));position.value=String(start);
  position.setAttribute('aria-valuetext',(globalThis.studioEnglish?"Section starts at ":"Начало участка ")+start.toFixed(2)+(globalThis.studioEnglish?" s":" с"));
  $('.vr-overview').hidden=duration<=60;updatePlayhead();
}
function selectionProblem(start,end){
  const long=$('[data-long-motion]').checked,duration=end-start;
  if(long&&duration<2)return (globalThis.studioEnglish?"In long mode, select a section between 2 and 60 seconds.":"В длинном режиме выберите отрезок от 2 до 60 секунд.");
  if(duration>(long?60.01:15.01))return long?(globalThis.studioEnglish?"In long mode, select a section up to 60 seconds.":"В длинном режиме выберите отрезок до 60 секунд."):(globalThis.studioEnglish?"The selected section exceeds 15 seconds. Select a shorter section or re-enable long mode.":"Выбран отрезок больше 15 секунд. Выберите короткий участок или снова включите длинный режим.");
  return '';
}
function updateLongSummary(start,end){
  const node=$('[data-long-summary]');node.hidden=!$('[data-long-motion]').checked;
  if(!node.hidden){const duration=Number((end-start).toFixed(2)).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU');node.textContent=`${(globalThis.studioEnglish?"Source: ":"Исходник: ")}${duration}${(globalThis.studioEnglish?" s · result: ":" с · итог: ")}${duration}${(globalThis.studioEnglish?" s. The video will be built from continuations.":" с. Видео собирается продолжениями.")}`;}
}
function setTimes(start,end,seek=start){
  $('[data-start]').value=start.toFixed(2);$('[data-end]').value=end.toFixed(2);
  $('[data-length]').value=(end-start).toFixed(2);
  error(selectionProblem(start,end));updateLongSummary(start,end);
  drawTimeline();video.currentTime=seek;
}
function fitTimeline(){
  if(!active||!Number.isFinite(video.duration))return;
  const start=Number($('[data-start]').value),end=Number($('[data-end]').value),duration=video.duration;
  const length=duration<=60?duration:Math.min(duration,Math.max(1,(end-start)*6));
  const left=Math.max(0,Math.min(duration-length,(start+end-length)/2));
  const changed=!timelineView||Math.abs(timelineView.start-left)>.01||Math.abs(timelineView.end-left-length)>.01;
  timelineView={start:left,end:left+length};drawTimeline();
  if(changed){clearTimeout(filmstripTimer);filmstripTimer=setTimeout(()=>{if(active)filmstrip(active);},180);}
}
function times(changed){let start=Number($('[data-start]').value),end=Number($('[data-end]').value);if(changed==='length')end=start+Number($('[data-length]').value);if(!Number.isFinite(start)||!Number.isFinite(end))return;start=Math.max(0,Math.min(video.duration-.05,start));end=Math.max(start+.05,Math.min(video.duration,end));setTimes(start,end);fitTimeline();}
const rail=$('.vr-rail');let timelineDrag=null;
async function filmstrip(owner){
  if(owner.filmstrip){owner.filmstrip.cancel?.();owner.filmstrip.frames.removeAttribute('src');owner.filmstrip.frames.load();}
  $('.vr-filmstrip')?.remove();
  const view={...timelineView};
  const frames=document.createElement('video'),strip=document.createElement('canvas');
  strip.className='vr-filmstrip';strip.width=640;strip.height=38;rail.prepend(strip);
  owner.filmstrip={frames,strip};frames.preload='auto';frames.muted=true;
  const waitEvent=(name)=>new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>finish(false),4000);
    const finish=ok=>{clearTimeout(timer);frames.removeEventListener(name,onReady);frames.removeEventListener('error',onError);if(owner.filmstrip?.frames===frames)owner.filmstrip.cancel=null;ok?resolve():reject(Error('frame unavailable'));};
    const onReady=()=>finish(true),onError=()=>finish(false);
    owner.filmstrip.cancel=()=>finish(false);
    frames.addEventListener(name,onReady,{once:true});frames.addEventListener('error',onError,{once:true});
  });
  try{
    const ready=waitEvent('loadeddata');frames.src=owner.url;await ready;
    const ctx=strip.getContext('2d'),count=8;
    for(let i=0;i<count&&active===owner;i++){
      const seek=waitEvent('seeked');frames.currentTime=Math.min(frames.duration-.001,view.start+(view.end-view.start)*(i+.5)/count);await seek;
      if(active!==owner)break;
      const width=strip.width/count,scale=Math.max(width/frames.videoWidth,strip.height/frames.videoHeight),w=frames.videoWidth*scale,h=frames.videoHeight*scale;
      ctx.save();ctx.beginPath();ctx.rect(i*width,0,width,strip.height);ctx.clip();ctx.drawImage(frames,i*width+(width-w)/2,(strip.height-h)/2,w,h);ctx.restore();
    }
  }catch{}finally{frames.removeAttribute('src');frames.load();if(owner.filmstrip?.frames===frames)owner.filmstrip=null;}
}
style.textContent+='.vr-filmstrip{position:absolute;inset:0;display:block;width:100%;height:100%;object-fit:fill;border-radius:5px;pointer-events:none}';
function adjustTimeline(kind,value,start,end){
  const duration=video.duration;
  if(kind==='move'){const length=end-start;start=Math.max(0,Math.min(duration-length,value));end=start+length;}
  else if(kind==='start')start=Math.max(0,Math.min(end-.05,value));
  else end=Math.max(start+.05,Math.min(duration,value));
  setTimes(start,end,kind==='end'?end:start);
}
function railTime(event){const box=rail.getBoundingClientRect(),view=timelineView||{start:0,end:video.duration};return view.start+Math.max(0,Math.min(1,(event.clientX-box.left)/box.width))*(view.end-view.start);}
rail.onpointerdown=e=>{
  if(e.button!==0||!Number.isFinite(video.duration))return;
  e.preventDefault();
  const target=e.target.closest('[data-handle]'),kind=target?.dataset.handle||'move',time=railTime(e);
  let start=Number($('[data-start]').value),end=Number($('[data-end]').value);
  if(!target){adjustTimeline('move',time-(end-start)/2,start,end);start=Number($('[data-start]').value);end=Number($('[data-end]').value);}
  timelineDrag={kind,time,start,end};(target||$('[data-handle="move"]')).focus();video.pause();rail.setPointerCapture(e.pointerId);
};
rail.onpointermove=e=>{
  if(!timelineDrag)return;
  const d=timelineDrag;adjustTimeline(d.kind,(d.kind==='end'?d.end:d.start)+railTime(e)-d.time,d.start,d.end);
};
rail.onpointerup=rail.onpointercancel=rail.onlostpointercapture=()=>{if(timelineDrag){timelineDrag=null;fitTimeline();}};
$('[data-position]').oninput=e=>{const start=Number($('[data-start]').value),end=Number($('[data-end]').value);adjustTimeline('move',Number(e.target.value),start,end);fitTimeline();};
for(const el of timeline.querySelectorAll('[data-handle]'))el.onkeydown=e=>{
  if(!['ArrowLeft','ArrowRight','Home','End'].includes(e.key)||!Number.isFinite(video.duration))return;
  e.preventDefault();
  const kind=el.dataset.handle,start=Number($('[data-start]').value),end=Number($('[data-end]').value),current=kind==='end'?end:start;
  const step=e.shiftKey?1:.1,value=e.key==='Home'?0:e.key==='End'?video.duration:current+(e.key==='ArrowRight'?step:-step);
  video.pause();adjustTimeline(kind,value,start,end);fitTimeline();
};
for(const field of ['start','end','length']){$('[data-'+field+']').onchange=()=>times(field);$('[data-'+field+']').addEventListener('input',()=>{const start=Number($('[data-start]').value),end=Number($('[data-end]').value);if(field!=='length'&&Number.isFinite(start)&&Number.isFinite(end)&&end>start){$('[data-length]').value=(end-start).toFixed(2);if(start>=0&&end<=video.duration){drawTimeline();updateLongSummary(start,end);error(selectionProblem(start,end));}}});}
$('[data-ratio]').onchange=fitRatio;$('[data-full]').onclick=()=>{rect={x:0,y:0,width:1,height:1};$('[data-ratio]').value='free';draw();};
$('[data-play]').onclick=()=>{if(video.paused){if(video.currentTime<Number($('[data-start]').value)||video.currentTime>=Number($('[data-end]').value))video.currentTime=Number($('[data-start]').value);video.play().catch(e=>error(e.message));}else video.pause();};
video.ontimeupdate=()=>{if(!active)return;loopAtEnd();$('[data-time]').textContent=video.currentTime.toFixed(2)+(globalThis.studioEnglish?" s":" с");updatePlayhead();};
video.onended=()=>{if(!active)return;video.currentTime=Number($('[data-start]').value);video.play().catch(e=>error(e.message));};
function point(e){const b=canvas.getBoundingClientRect();return {x:(e.clientX-b.left)/b.width,y:(e.clientY-b.top)/b.height};}
canvas.onpointerdown=e=>{const p=point(e),b=canvas.getBoundingClientRect();let corner=null;for(const x of [0,1])for(const y of [0,1])if(Math.hypot((p.x-rect.x-x*rect.width)*b.width,(p.y-rect.y-y*rect.height)*b.height)<20)corner={x,y};drag={p,rect:{...rect},corner};canvas.setPointerCapture(e.pointerId);};
canvas.onpointermove=e=>{if(!drag)return;const p=point(e),d=drag;if(d.corner){const ax=d.rect.x+(1-d.corner.x)*d.rect.width,ay=d.rect.y+(1-d.corner.y)*d.rect.height;let w=Math.abs(p.x-ax),h=Math.abs(p.y-ay),r=ratio();if(r){w=Math.min(w,1);h=w/r;if(h>1){h=1;w=h*r;}}rect={x:d.corner.x?ax:ax-w,y:d.corner.y?ay:ay-h,width:w,height:h};}else rect={...d.rect,x:d.rect.x+p.x-d.p.x,y:d.rect.y+p.y-d.p.y};clamp();draw();};canvas.onpointerup=()=>{drag=null;};canvas.onpointercancel=()=>{drag=null;};
canvas.onkeydown=e=>{const step=e.shiftKey?.02:.005;if(['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key)){e.preventDefault();rect.x+=e.key==='ArrowLeft'?-step:e.key==='ArrowRight'?step:0;rect.y+=e.key==='ArrowUp'?-step:e.key==='ArrowDown'?step:0;clamp();draw();}};
function close(result){if(!active)return;const a=active;active=null;if(playheadFrame!==null)cancelAnimationFrame(playheadFrame);playheadFrame=null;$('.vr-playhead').hidden=true;clearTimeout(filmstripTimer);timelineView=null;video.pause();video.removeAttribute('src');video.load();if(a.filmstrip){a.filmstrip.cancel?.();a.filmstrip.frames.removeAttribute('src');a.filmstrip.frames.load();}$('.vr-filmstrip')?.remove();if(a.blob)URL.revokeObjectURL(a.url);dialog.close();a.resolve(result);}
dialog.addEventListener('cancel',e=>{e.preventDefault();close(null);});$('[data-cancel]').onclick=()=>close(null);
const defaultVideoRoleDescriptions = {motion:'Использовать движение персонажа из этого видео для соответствующего героя нашего сценария. Сохранить внешность героя, окружение и камеру текущей сцены.',identity:'Использовать внешность персонажа из видео для соответствующего героя сценария; действия и место взять из сценария.',camera:'Перенести движение камеры из этого видео; персонажей, действия и окружение взять из сценария.',style:'Использовать визуальный стиль этого видео; сохранить сюжет и персонажей сценария.',general:'Использовать это видео по назначению, указанному в текущем сценарии и сообщении пользователя.'};
const strictDescription = 'Перенести на героя движения, позы, темп, ракурс и работу камеры из этого видео. Внешность героя и место действия взять из замысла и других назначенных референсов.';
const strictHint = 'Повторить движения и камеру по видеореференсу.';
const motionSizeText=value=>Number(value??.3).toFixed(1).replace('.',',')+(globalThis.studioEnglish?" MP":" Мп");
function motionSize(value=.5,onchange=()=>{}){
  const label=document.createElement('label');label.className='reference-motion-size';
  const title=document.createElement('span');title.textContent=(globalThis.studioEnglish?"Video reference size: ":"Размер видеореференса: ");
  const output=document.createElement('output'),input=document.createElement('input');
  input.type='range';input.min='0.3';input.max='1.0';input.step='0.1';input.value=String(value);
  input.setAttribute('aria-label',(globalThis.studioEnglish?"Motion video reference size, megapixels":"Размер видеореференса для движения, мегапиксели"));
  const update=()=>{output.textContent=Number(input.value).toFixed(1).replace('.',',')+(globalThis.studioEnglish?" MP":" Мп");onchange(Number(input.value));};
  const hint=document.createElement('small');hint.className='reference-motion-size-hint';hint.textContent=(globalThis.studioEnglish?"Guide: 0.3 MP for simple motion; 0.5–0.7 MP for dance. This is the input size, not the final video.":"Ориентир: 0,3 Мп — простые движения; 0,5–0,7 Мп — танец. Размер входа, не итогового видео.");
  input.addEventListener('input',update);label.append(title,output,input,hint);update();
  return {label,input,set(value){input.value=String(value);update();},get(){return Number(input.value);}};
}
const motionSizeControl=motionSize();motionSizeControl.label.dataset.strictMotionSize='';
$('[data-strict-motion]').closest('label').after(motionSizeControl.label);
function updateMotionSize(){motionSizeControl.label.hidden=!$('[data-strict-motion]').checked;}
$('[data-long-motion]').addEventListener('change',()=>{
  if(!active)return;
  let start=Number($('[data-start]').value),end=Number($('[data-end]').value);
  if(!Number.isFinite(start)||!Number.isFinite(end)||end<=start)return;
  if(!$('[data-long-motion]').checked){active.longRange={start,end};}
  else if(active.longRange){({start,end}=active.longRange);}
  setTimes(start,end);fitTimeline();
});
$('[data-strict-motion]').addEventListener('change',updateMotionSize);
style.textContent+='.video-reference-dialog .reference-motion-size{display:block}.video-reference-dialog .reference-motion-size[hidden]{display:none}.reference-motion-size input[type=range]{display:block;width:100%;max-width:260px;margin:6px 0}.reference-motion-size-hint{display:block;color:var(--muted);font-size:12px}';
$('[data-strict-motion]').closest('label').title=strictHint;
$('[data-save]').onclick=()=>{
  const start=Number($('[data-start]').value),end=Number($('[data-end]').value);
  if(!Number.isFinite(start)||!Number.isFinite(end)||end<=start||end>video.duration+.05)
    return error((globalThis.studioEnglish?"Select a section within the video.":"Выберите отрезок внутри видео."));
  const problem=selectionProblem(start,end);if(problem)return error(problem);
  const role=$('[data-role]').value,strictMotion=$('[data-strict-motion]').checked,longMotion=$('[data-long-motion]').checked;
  const text=$('[data-description]').value.trim();
  const defaultText=strictMotion?strictDescription:defaultVideoRoleDescriptions[role];
  const oldDefault=text===strictDescription||Object.values(defaultVideoRoleDescriptions).includes(text);
  const description=text&&!oldDefault?text:defaultText;
  close({file:active.file,video_edit:{start,end,crop:{...rect},role,include_audio:$('[data-audio]').checked,strict_motion:strictMotion,strict_motion_mp:motionSizeControl.get(),long_motion:longMotion,...(!longMotion&&active.longRange?{long_motion_range:{...active.longRange}}:{})},description});
};
$('[data-auto]').onclick=async()=>{if(!active)return;const owner=active,button=$('[data-auto]');button.disabled=true;video.pause();try{const c=document.createElement('canvas');c.width=Math.min(960,video.videoWidth);c.height=Math.round(c.width*video.videoHeight/video.videoWidth);const frames=[];for(const t of [0,.5,1]){const start=Number($('[data-start]').value),end=Number($('[data-end]').value),at=Math.min(video.duration-.02,start+(end-start)*t);if(Math.abs(video.currentTime-at)>.001)await new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(Error((globalThis.studioEnglish?"Could not read the frame.":"Не удалось прочитать кадр."))),5000);video.addEventListener('seeked',()=>{clearTimeout(timer);resolve();},{once:true});video.currentTime=at;});c.getContext('2d').drawImage(video,0,0,c.width,c.height);frames.push(c.toDataURL('image/jpeg',.8));}const response=await fetch('/api/video-references/autoframe',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({frames,aspect:$('[data-ratio]').value})});const result=await response.json();if(!response.ok)throw Error(result.error||(globalThis.studioEnglish?"Auto framing is unavailable.":"Авторамка недоступна."));if(active!==owner)return;rect=result.crop;fitRatio();$('[data-auto-status]').textContent=result.message;}catch(e){if(active===owner)error(e.message+(globalThis.studioEnglish?" Manual framing is still available.":" Ручная рамка остаётся доступна."));}finally{button.disabled=false;}};
window.studioVideoCrop={
strictDescription,strictHint,motionSize,motionSizeText,
open(file,initial={},description=''){
  if(active)return Promise.reject(Error((globalThis.studioEnglish?"A video reference is already open.":"Уже открыт видеореференс.")));
  return new Promise(resolve=>{
    const inputURL=window.studioInputLibrary?.describe(file)?.url;
    const blob=typeof file!=='string'&&!inputURL;active={file,resolve,blob,url:inputURL||(blob?URL.createObjectURL(file):file),longRange:initial.long_motion_range?{...initial.long_motion_range}:null};
    rect={...(initial.crop||{x:0,y:0,width:1,height:1})};
    $('[data-description]').value=description;$('[data-audio]').checked=!!initial.include_audio;$('[data-strict-motion]').checked=initial.strict_motion===true;$('[data-long-motion]').checked=initial.long_motion===true;
    motionSizeControl.set(initial.strict_motion_mp??(initial.strict_motion===true && initial.legacy_strict_motion ? .3 : .5));updateMotionSize();
    $('[data-role]').value=initial.role||'motion';$('[data-ratio]').value='free';
    $('[data-start]').value='';$('[data-end]').value='';$('[data-length]').value='';
    $('[data-save]').disabled=true;error('');
    video.onloadedmetadata=()=>{
      dimensions();const start=initial.start||0,end=initial.end??Math.min(15,video.duration);
      $('[data-start]').value=start;$('[data-end]').value=end.toFixed(2);$('[data-length]').value=(end-start).toFixed(2);
      video.currentTime=start;
      $('[data-save]').disabled=false;draw();fitTimeline();updateLongSummary(start,end);error(selectionProblem(start,end));
    };
    video.onerror=()=>error((globalThis.studioEnglish?"The browser could not read the video. Use MP4/H.264 or WebM.":"Браузер не прочитал видео. Используйте MP4/H.264 или WebM."));
    video.src=active.url;dialog.showModal();
  });
},
edit(asset){const ref=asset.video_reference||{},initial=asset.original?{...ref}:{strict_motion:ref.strict_motion,strict_motion_mp:ref.strict_motion_mp,long_motion:ref.long_motion,long_motion_range:ref.long_motion_range};initial.legacy_strict_motion=ref.strict_motion===true&&ref.strict_motion_mp==null;return this.open((asset.original||asset).url,initial,asset.description||'');},
append(form,item){form.append('file',item.file);form.append('video_edit',JSON.stringify(item.video_edit));form.append('description',item.description);}
};
})();
