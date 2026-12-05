'use strict';
// Reuse the real editor nodes and their handlers, preserving the original API.
const columns=document.querySelector('.columns');
const right=document.createElement('div');right.className='preview-right';
const dialogue=document.querySelector('.dialogue');
const applyCard=document.querySelector('.apply-card');
columns.append(right);right.append(dialogue,applyCard);
const references=dialogue.querySelector('.reference-details');
dialogue.insertBefore(references,document.getElementById('send'));
const extras=document.createElement('details');extras.className='preview-advanced';
const summary=document.createElement('summary');summary.textContent=(globalThis.studioEnglish?"Additional settings":"Дополнительные настройки");extras.append(summary);
for(const selector of ['.edit-options','#prepared-prompt']){const node=applyCard.querySelector(selector);if(node)extras.append(node);}
applyCard.insertBefore(extras,document.getElementById('apply-block-reason'));
const referenceActions=document.createElement('div');referenceActions.className='preview-reference-actions';
references.before(referenceActions);referenceActions.append(document.getElementById('send'),references);
const refSummary=references.querySelector('summary');
function updateReferenceCount(){const photos=references.querySelectorAll('#photo-list .photo-card').length;const videos=references.querySelectorAll('section [data-list] > div').length;const label=(globalThis.studioEnglish?"References · ":"Референсы · ")+(photos+videos);if(refSummary.textContent!==label)refSummary.textContent=label;}
new MutationObserver(updateReferenceCount).observe(references,{childList:true,subtree:true});updateReferenceCount();
document.querySelector('label[for="start"]').textContent=(globalThis.studioEnglish?"Start":"Начало");document.querySelector('label[for="end"]').textContent=(globalThis.studioEnglish?"End":"Конец");
// Use the original timeline controls over a real, sampled strip of the source.
timeCode=function(seconds){if(!Number.isFinite(seconds))return '';const ms=Math.max(0,Math.round(seconds*1000)),m=Math.floor(ms/60000),s=Math.floor(ms%60000/1000);return String(m).padStart(2,'0')+':'+String(s).padStart(2,'0')+'.'+String(ms%1000).padStart(3,'0');};
let stripZoom=true;
fitTimeline=function(){const total=clipDuration()||1;if(!stripZoom||total<=30){timelineView={start:0,end:total};return;}const r=rangeValues(),width=Math.min(total,Math.max(30,(r.end-r.start)*3||30)),start=bounded((r.start+r.end-width)/2||0,0,total-width);timelineView={start,end:start+width};};
dragBoundary=function(which,value){changeBoundary(which,value);};
const filmstrip=document.createElement('div');filmstrip.className='preview-filmstrip';
const stripTools=document.createElement('div');stripTools.className='preview-strip-tools';
const stripZoomButton=document.createElement('button');stripZoomButton.type='button';stripZoomButton.textContent=(globalThis.studioEnglish?"Entire video":"Весь ролик");stripZoomButton.title=(globalThis.studioEnglish?"Show the full video timeline":"Показать шкалу всего ролика");
stripTools.append(document.getElementById('preview-range'),stripZoomButton);
const stripBody=document.createElement('div');stripBody.className='preview-strip-body';
const stripLabels=document.createElement('div');stripLabels.className='preview-strip-labels';
const stripCanvas=document.createElement('canvas');stripCanvas.className='preview-strip-canvas';stripCanvas.width=1200;stripCanvas.height=120;stripCanvas.setAttribute('aria-label',(globalThis.studioEnglish?"Source video frames":"Кадры исходного видео"));
const stripWrap=document.querySelector('.timeline-wrap');stripWrap.classList.add('preview-strip-rail');
stripBody.append(stripLabels,stripCanvas,stripWrap);filmstrip.append(stripTools,stripBody);
document.querySelector('.range-quick').after(filmstrip);
const sourceVideo=document.getElementById('source-video');let stripGeneration=0,stripUrl='';
function previewStripLabels(view){stripLabels.replaceChildren();for(let i=0;i<=6;i++){const span=document.createElement('span');span.textContent=timeCode(view.start+(view.end-view.start)*i/6).replace(/\.000$/,'');stripLabels.append(span);}}
async function drawSourceFrames(){
 const url=sourceVideo.currentSrc||sourceVideo.src;if(!url||!Number.isFinite(sourceVideo.duration)||sourceVideo.duration<=0)return;
 const duration=sourceVideo.duration,view=timelineView||{start:0,end:duration},key=url+'|'+view.start+'|'+view.end;
 if(key===stripUrl)return;stripUrl=key;const generation=++stripGeneration,context=stripCanvas.getContext('2d');
 drawTimeline();previewStripLabels(view);stripCanvas.title=(globalThis.studioEnglish?"Loading frames…":"Загрузка кадров…");stripCanvas.setAttribute('aria-label',(globalThis.studioEnglish?"Loading source video frames":"Загрузка кадров исходного видео"));context.clearRect(0,0,stripCanvas.width,stripCanvas.height);
 const video=document.createElement('video');video.muted=true;video.preload='metadata';video.src=url;
 const wait=(type)=>new Promise((resolve,reject)=>{const ok=()=>{clean();resolve();},fail=()=>{clean();reject(Error((globalThis.studioEnglish?"Could not read source frames":"Не удалось прочитать кадры исходника")));},clean=()=>{video.removeEventListener(type,ok);video.removeEventListener('error',fail);};video.addEventListener(type,ok,{once:true});video.addEventListener('error',fail,{once:true});});
 try{
  if(video.readyState<1)await wait('loadedmetadata');
  const count=12,w=stripCanvas.width/count;
  for(let i=0;i<count;i++){
   if(generation!==stripGeneration)return;
   const t=Math.min(Math.max(0,duration-.05),view.start+(view.end-view.start)*(i+.5)/count);
   if(Math.abs(video.currentTime-t)>.001){const seek=wait('seeked');video.currentTime=t;await seek;}
   if(generation!==stripGeneration)return;
   const ratio=Math.max(w/video.videoWidth,stripCanvas.height/video.videoHeight),sw=w/ratio,sh=stripCanvas.height/ratio;
   context.drawImage(video,(video.videoWidth-sw)/2,(video.videoHeight-sh)/2,sw,sh,i*w,0,w,stripCanvas.height);
  }
  if(generation===stripGeneration){stripCanvas.title='';stripCanvas.setAttribute('aria-label',(globalThis.studioEnglish?"Source video frames":"Кадры исходного видео"));}
 }catch(error){if(generation===stripGeneration){stripUrl='';stripCanvas.setAttribute('aria-label',(globalThis.studioEnglish?"Could not load frames":"Кадры не удалось загрузить"));stripCanvas.title=(globalThis.studioEnglish?"Could not load source frames. Change the zoom to retry.":"Не удалось загрузить кадры исходника. Измените масштаб, чтобы повторить.");}}
 finally{video.pause();video.removeAttribute('src');video.load();}
}
sourceVideo.addEventListener('loadedmetadata',drawSourceFrames);
stripZoomButton.onclick=()=>{stripZoom=!stripZoom;stripZoomButton.textContent=stripZoom?(globalThis.studioEnglish?"Entire video":"Весь ролик"):(globalThis.studioEnglish?"Zoom in":"Приблизить");stripZoomButton.title=stripZoom?(globalThis.studioEnglish?"Show the full video timeline":"Показать шкалу всего ролика"):(globalThis.studioEnglish?"Zoom in on the selected section":"Приблизить выбранный участок");fitTimeline();drawSourceFrames();};
let stripUpdateTimer;function scheduleStripUpdate(){clearTimeout(stripUpdateTimer);stripUpdateTimer=setTimeout(drawSourceFrames,350);}
sourceVideo.addEventListener('seeked',scheduleStripUpdate);
for(const id of ['start','end','duration','timeline-position'])document.getElementById(id).addEventListener('change',scheduleStripUpdate);
document.getElementById('timeline-fit').addEventListener('click',scheduleStripUpdate);
document.getElementById('selection-rail').addEventListener('pointerup',scheduleStripUpdate);
new MutationObserver(()=>{if(!sourceVideo.getAttribute('src')){stripGeneration++;stripUrl='';stripCanvas.getContext('2d').clearRect(0,0,stripCanvas.width,stripCanvas.height);stripLabels.replaceChildren();}}).observe(sourceVideo,{attributes:true,attributeFilter:['src']});
if(sourceVideo.readyState>=1)drawSourceFrames();
// Keep duration presets on the same line as the boundaries when space permits.
document.querySelector('.range-fields').append(document.querySelector('.duration-presets'));
document.getElementById('drop-help').textContent=(globalThis.studioEnglish?"Drag a video here or open a file. Studio will save a copy of the source when you drag it here.":"Перетащите видео сюда или откройте файл. При перетаскивании Studio сохранит копию исходника.");
const clipWelcome=document.createElement('p');clipWelcome.id='clip-first-run-note';clipWelcome.hidden=true;clipWelcome.textContent=(globalThis.studioEnglish?"Select a section up to 15 seconds and describe what to change. The video itself can be longer.":"Выберите фрагмент до 15 секунд и опишите, что в нём изменить. Само видео может быть длиннее.");
document.getElementById('drop-help').after(clipWelcome);
const clipWelcomeHelp=document.createElement('studio-help');clipWelcomeHelp.id='clip-existing-help';clipWelcomeHelp.hidden=true;clipWelcomeHelp.setAttribute('label',(globalThis.studioEnglish?"How do I edit part of a video?":"Как изменить участок видео?"));clipWelcomeHelp.setAttribute('text',(globalThis.studioEnglish?"Open a video, select a section up to 15 seconds, and describe what to change. The video itself can be longer.":"Откройте видео, выберите фрагмент до 15 секунд и опишите, что в нём изменить. Само видео может быть длиннее."));
document.getElementById('open-local').after(clipWelcomeHelp);updateEditorWelcome();
// A burst of programmatic seeks while dragging may settle at an intermediate
// position. It must never be interpreted as the user's manual player seek.
const previewManualSeek=followManualSeek;
followManualSeek=function(){if(internalSeek!==null||railDrag){internalSeek=null;return;}return previewManualSeek();};
// Resizable divider. Stored as a ratio so it adapts to the window.
const previewSplit=document.createElement('div');previewSplit.className='preview-splitter';previewSplit.tabIndex=0;previewSplit.setAttribute('role','separator');previewSplit.setAttribute('aria-orientation','vertical');previewSplit.setAttribute('aria-label',(globalThis.studioEnglish?"Change column widths":"Изменить ширину колонок"));previewSplit.title=(globalThis.studioEnglish?"Drag the divider; double-click to reset":"Перетащите разделитель; двойной щелчок — сброс");
columns.insertBefore(previewSplit,right);
const previewSplitKey='minimax:clip-editor-split';let previewSplitRatio=.5;
try{const stored=Number(localStorage.getItem(previewSplitKey));if(Number.isFinite(stored)&&stored>0&&stored<1)previewSplitRatio=stored;}catch{}
function previewSplitLimits(){const width=Math.max(0,columns.getBoundingClientRect().width-16),minimum=Math.min(340,width/2);return {width,minimum};}
function renderPreviewSplit(){const {width,minimum}=previewSplitLimits();if(!width)return;const left=Math.max(minimum,Math.min(width-minimum,width*previewSplitRatio));columns.style.setProperty('--preview-left-width',left+'px');previewSplit.setAttribute('aria-valuemin',String(Math.round(minimum/width*100)));previewSplit.setAttribute('aria-valuemax',String(Math.round((width-minimum)/width*100)));previewSplit.setAttribute('aria-valuenow',String(Math.round(left/width*100)));previewSplit.setAttribute('aria-valuetext',Math.round(left/width*100)+(globalThis.studioEnglish?"% width for video":"% ширины для видео"));}
function savePreviewSplit(){try{localStorage.setItem(previewSplitKey,String(previewSplitRatio));}catch{}}
function setPreviewSplitAt(clientX){const rect=columns.getBoundingClientRect(),{width,minimum}=previewSplitLimits();if(!width)return;const left=Math.max(minimum,Math.min(width-minimum,clientX-rect.left-8));previewSplitRatio=left/width;renderPreviewSplit();}
previewSplit.addEventListener('pointerdown',event=>{if(event.button!==0)return;event.preventDefault();previewSplit.setPointerCapture(event.pointerId);previewSplit.classList.add('dragging');setPreviewSplitAt(event.clientX);});
previewSplit.addEventListener('pointermove',event=>{if(!previewSplit.hasPointerCapture(event.pointerId))return;setPreviewSplitAt(event.clientX);});
function finishPreviewSplit(event){if(previewSplit.classList.contains('dragging')){previewSplit.classList.remove('dragging');savePreviewSplit();}}
previewSplit.addEventListener('pointerup',finishPreviewSplit);previewSplit.addEventListener('pointercancel',finishPreviewSplit);previewSplit.addEventListener('lostpointercapture',finishPreviewSplit);
previewSplit.addEventListener('keydown',event=>{if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();const {width,minimum}=previewSplitLimits();if(!width)return;const current=Math.max(minimum,Math.min(width-minimum,width*previewSplitRatio));const left=event.key==='Home'?minimum:event.key==='End'?width-minimum:current+(event.key==='ArrowLeft'?-20:20);previewSplitRatio=Math.max(minimum,Math.min(width-minimum,left))/width;renderPreviewSplit();savePreviewSplit();});
previewSplit.addEventListener('dblclick',()=>{previewSplitRatio=.5;renderPreviewSplit();savePreviewSplit();});
window.addEventListener('resize',renderPreviewSplit);renderPreviewSplit();

if(window.ResizeObserver)new ResizeObserver(renderPreviewSplit).observe(columns);
// The same width control used by the Video sidebar.
(()=>{
 const sidebar=editorHistory,shell=editorShell;
 const grip=document.createElement('div');grip.className='sidebar-resizer';grip.tabIndex=0;
 grip.setAttribute('role','separator');grip.setAttribute('aria-orientation','vertical');grip.setAttribute('aria-label',(globalThis.studioEnglish?"Project list width":"Ширина списка проектов"));
 grip.title=(globalThis.studioEnglish?"Drag to resize. Use arrow keys for precise adjustment; double-click to reset.":"Потяните, чтобы изменить ширину. Стрелки — точная настройка; двойной щелчок — сброс.");sidebar.append(grip);
 let preferred=230;try{const saved=Number(localStorage.getItem('minimax:sidebar-width'));if(saved>=160&&saved<=520)preferred=saved;}catch{}
 const resize=(width,persist=true)=>{const max=Math.min(520,Math.max(160,innerWidth-420));const value=Math.round(Math.min(max,Math.max(160,width)));shell.style.setProperty('--sidebar-width',value+'px');grip.setAttribute('aria-valuemin','160');grip.setAttribute('aria-valuemax',String(max));grip.setAttribute('aria-valuenow',String(value));if(persist){preferred=value;try{localStorage.setItem('minimax:sidebar-width',String(value));}catch{}}};
 let drag=null;
 grip.onpointerdown=e=>{if(e.button!==0)return;drag={x:e.clientX,width:sidebar.getBoundingClientRect().width};grip.setPointerCapture(e.pointerId);document.body.classList.add('resizing-sidebar');e.preventDefault();};
 grip.onpointermove=e=>{if(drag)resize(drag.width+e.clientX-drag.x);};
 const release=()=>{drag=null;document.body.classList.remove('resizing-sidebar');};grip.onpointerup=release;grip.onpointercancel=release;grip.onlostpointercapture=release;
 grip.ondblclick=()=>resize(230);grip.onkeydown=e=>{if(['ArrowLeft','ArrowRight','Home'].includes(e.key)){e.preventDefault();resize(e.key==='Home'?230:sidebar.getBoundingClientRect().width+(e.key==='ArrowLeft'?-20:20));}};
 window.addEventListener('resize',()=>resize(preferred,false));resize(preferred,false);
})();

// Keep the shared LoRA help beside the editor controls it describes.
{const box=document.querySelector(".apply-card .generation-lora"),help=box?.querySelector("studio-help"),toolbar=box?.querySelector(".lora-toolbar");if(help&&toolbar)toolbar.prepend(help);}
