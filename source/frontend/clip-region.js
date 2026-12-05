/* Spatial editor: ordinary rectangle first, optional point editing and movement. */
(()=>{'use strict';
const el=id=>document.getElementById(id),canvas=el('region-canvas'),ctx=canvas.getContext('2d'),video=el('source-video');
let project=null,locked=true,owner=null,rows=[],points=[],dirty=false,signature='',mode='rectangle',pointer=null,pointDirty=false,autoProject=null;
const status=text=>{el('region-status').textContent=text;};
const time=()=>Math.max(0,Math.min(project?.selection?.duration||0,video.currentTime-(project?.selection?.start||0)));
const clone=poly=>poly.map(p=>[...p]);
function polygonAt(t){if(!rows.length)return [];let j=rows.findIndex(r=>r.time>t);if(j===0)return clone(rows[0].polygon);if(j<0)return clone(rows.at(-1).polygon);const a=rows[j-1],b=rows[j],u=(t-a.time)/(b.time-a.time);return a.polygon.map((p,i)=>p.map((v,k)=>v+(b.polygon[i][k]-v)*u));}
function paint(){if(!project)return;const w=640,h=Math.max(1,Math.round(w*project.source.height/project.source.width));if(canvas.width!==w)canvas.width=w;if(canvas.height!==h)canvas.height=h;ctx.clearRect(0,0,w,h);if(video.readyState>=2)ctx.drawImage(video,0,0,w,h);const ps=points.length?points:polygonAt(time());if(!ps.length)return;ctx.beginPath();ps.forEach(([x,y],i)=>i?ctx.lineTo(x*w,y*h):ctx.moveTo(x*w,y*h));if(ps.length>2)ctx.closePath();ctx.fillStyle='rgba(255,174,30,.25)';ctx.strokeStyle='#ffe09a';ctx.lineWidth=2;if(ps.length>2)ctx.fill();ctx.stroke();for(const [x,y] of ps){ctx.beginPath();ctx.arc(x*w,y*h,5,0,Math.PI*2);ctx.fillStyle='#fff';ctx.fill();}}
function list(){el('region-frames').replaceChildren();rows.forEach((row,i)=>{const b=document.createElement('button');b.type='button';b.textContent=row.time.toFixed(2)+(globalThis.studioEnglish?" s ×":" с ×");b.title=(globalThis.studioEnglish?"Delete position":"Удалить положение");b.disabled=locked;b.onclick=()=>{rows.splice(i,1);dirty=true;list();paint();status((globalThis.studioEnglish?"Position deleted. Save the region.":"Положение удалено. Сохраните область."));};el('region-frames').append(b);});}
function remember(t=time()){
  if(locked)return false;
  if(points.length<3){
    status(mode==='rectangle'?(globalThis.studioEnglish?"Hold and drag to draw a box around the desired part of the frame.":"Зажмите кнопку мыши и протяните рамку по нужной части кадра."):(globalThis.studioEnglish?"Mark at least three points on the frame.":"Отметьте на кадре не меньше трёх точек."));
    return false;
  }
  if(rows.length&&points.length!==rows[0].polygon.length){
    status((globalThis.studioEnglish?"To animate, move the existing points: their number must stay the same.":"Для движения передвигайте существующие точки: их число должно оставаться одинаковым."));
    return false;
  }
  const area=Math.abs(points.reduce((sum,p,i)=>{
    const q=points[(i+1)%points.length];return sum+p[0]*q[1]-q[0]*p[1];
  },0))/2;
  if(area<.0001){status((globalThis.studioEnglish?"Select a slightly larger area.":"Выделите область немного больше."));return false;}
  t=Math.max(0,Math.min(project.selection.duration,Math.round(t*24)/24));
  rows=rows.filter(r=>Math.abs(r.time-t)>.01);
  rows.push({time:t,polygon:clone(points)});
  rows.sort((a,b)=>a.time-b.time);
  dirty=true;pointDirty=false;list();
  return true;
}
function pos(e){const r=canvas.getBoundingClientRect();return [Math.max(0,Math.min(1,(e.clientX-r.left)/r.width)),Math.max(0,Math.min(1,(e.clientY-r.top)/r.height))];}
function rect(a,b){const x=Math.min(a[0],b[0]),y=Math.min(a[1],b[1]),X=Math.max(a[0],b[0]),Y=Math.max(a[1],b[1]);return [[x,y],[X,y],[X,Y],[x,Y]];}
function inside(poly,p){
  let hit=false;
  for(let i=0,j=poly.length-1;i<poly.length;j=i++){
    const a=poly[i],b=poly[j];
    if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])hit=!hit;
  }
  return hit;
}
function isRectangle(poly){
  return poly.length===4&&Math.abs(poly[0][1]-poly[1][1])<1e-6&&Math.abs(poly[1][0]-poly[2][0])<1e-6&&Math.abs(poly[2][1]-poly[3][1])<1e-6&&Math.abs(poly[3][0]-poly[0][0])<1e-6;
}
canvas.onpointerdown=e=>{
  if(locked){status(el('region-prepare').hidden?(globalThis.studioEnglish?"Wait for the current action to finish.":"Дождитесь завершения текущего действия."):(globalThis.studioEnglish?"Prepare the section first.":"Сначала подготовьте участок."));return;}
  video.pause();
  const p=pos(e),r=canvas.getBoundingClientRect();
  if(!points.length&&rows.length)points=polygonAt(time());
  const index=points.findIndex(q=>Math.hypot((q[0]-p[0])*r.width,(q[1]-p[1])*r.height)<14);
  if(index>=0){
    pointer={index,original:clone(points),rectangle:mode==='rectangle'&&isRectangle(points)};
    canvas.setPointerCapture(e.pointerId);
  }else if(points.length>=3&&inside(points,p)){
    pointer={move:p,original:clone(points)};
    canvas.setPointerCapture(e.pointerId);
  }else if(mode==='rectangle'){
    pointer={start:p};canvas.setPointerCapture(e.pointerId);
    status((globalThis.studioEnglish?"Drag a box and release the button.":"Протяните рамку и отпустите кнопку."));
  }else{
    points.push(p);dirty=pointDirty=true;paint();
    status((globalThis.studioEnglish?"Add points around the desired area, then save the region.":"Добавьте точки вокруг нужной части кадра, затем сохраните область."));
  }
};
canvas.onpointermove=e=>{
  if(!pointer||locked)return;
  const p=pos(e);
  if(pointer.move){
    const xs=pointer.original.map(q=>q[0]),ys=pointer.original.map(q=>q[1]);
    const dx=Math.max(-Math.min(...xs),Math.min(1-Math.max(...xs),p[0]-pointer.move[0]));
    const dy=Math.max(-Math.min(...ys),Math.min(1-Math.max(...ys),p[1]-pointer.move[1]));
    points=pointer.original.map(q=>[q[0]+dx,q[1]+dy]);
  }else if(pointer.index!==undefined){
    if(pointer.rectangle)points=rect(pointer.original[(pointer.index+2)%4],p);
    else points[pointer.index]=p;
  }else points=rect(pointer.start,p);
  dirty=pointDirty=true;paint();
};
canvas.onpointerup=()=>{
  if(!pointer)return;
  if(pointer.start&&!pointDirty)status((globalThis.studioEnglish?"Hold and drag to draw a box around the desired part of the frame.":"Зажмите кнопку мыши и протяните рамку по нужной части кадра."));
  else status((globalThis.studioEnglish?"Region selected. Click “Save region”.":"Область выделена. Нажмите «Сохранить область»."));
  pointer=null;
};
canvas.onpointercancel=()=>{pointer=null;};
function setMode(value){mode=value;el('region-controls').querySelector('.region-help').textContent=value==='rectangle'?(globalThis.studioEnglish?"Hold and drag a box around the object. The rest of the frame will be preserved.":"Зажмите и протяните рамку вокруг объекта. Остальная часть кадра сохранится."):(globalThis.studioEnglish?"Click along the object edge to mark its boundary. The rest of the frame will be preserved.":"Нажимайте по краю объекта, чтобы отметить его границу. Остальная часть кадра сохранится.");el('region-rectangle').setAttribute('aria-pressed',String(value==='rectangle'));el('region-free').setAttribute('aria-pressed',String(value==='free'));el('region-undo').hidden=value!=='free';status('');}
el('region-rectangle').onclick=()=>setMode('rectangle');el('region-free').onclick=()=>setMode('free');el('region-undo').onclick=()=>{if(!locked&&points.length){points.pop();dirty=pointDirty=true;paint();}};
el('region-frame').onclick=()=>{if(remember())status((globalThis.studioEnglish?"Position saved. You can select another moment or save the region.":"Положение запомнено. Можно выбрать другой момент или сохранить область."));};
el('region-time').oninput=e=>{if(locked)return;const target=Number(e.target.value),old=time();if(points.length&&pointDirty&&!remember(old)){e.target.value=old;return;}window.studioClipRegionContext.seek(project.selection.start+target);points=polygonAt(target);pointDirty=false;el('region-time-label').textContent=target.toFixed(2)+(globalThis.studioEnglish?" s":" с");paint();};
el('region-save').onclick=async()=>{if(locked)return;if((pointDirty||!rows.length)&&!remember())return;await window.studioClipRegionContext.save({keyframes:rows});const p=window.studioClipRegionContext.get();if(JSON.stringify(p.region?.keyframes)===JSON.stringify(rows)){dirty=pointDirty=false;status((globalThis.studioEnglish?"Region saved. Describe what to change.":"Область сохранена. Опишите, что нужно изменить."));}};
el('region-clear').onclick=async()=>{if(locked)return;await window.studioClipRegionContext.save(null);if(!window.studioClipRegionContext.get().region){rows=[];points=[];dirty=pointDirty=false;list();paint();status((globalThis.studioEnglish?"The entire frame will be changed.":"Будет изменяться весь кадр."));}};
el('region-prepare').onclick=()=>window.studioClipRegionContext.prepare();
video.addEventListener('timeupdate',()=>{if(!pointer&&!pointDirty){points=polygonAt(time());el('region-time').value=time();el('region-time-label').textContent=time().toFixed(2)+(globalThis.studioEnglish?" s":" с");}paint();});video.addEventListener('seeked',paint);video.addEventListener('loadeddata',paint);function autoPrepare(){if(!project||!el('region-controls').open||!window.studioClipRegionContext?.needsPrepare?.()||window.studioClipRegionContext?.isBusy?.()||autoProject===project.id)return;autoProject=project.id;window.studioClipRegionContext.prepare();}
el('region-controls').addEventListener('toggle',()=>{paint();if(!el('region-controls').open)autoProject=null;else autoPrepare();});
window.studioRegionEditor={
  render(p,busy){
    project=p;
    queueMicrotask(autoPrepare);
    const needs=window.studioClipRegionContext?.needsPrepare?.()??!p.selection;
    locked=busy||needs||p.trashed;
    el('region-prepare').hidden=!needs;
    el('region-prepare').disabled=!!window.studioClipRegionContext?.isBusy?.()||p.trashed;
    canvas.style.cursor=locked?'not-allowed':'crosshair';
    const sig=p.id+':'+p.selection?.signature;
    if(sig!==owner){
      owner=sig;dirty=pointDirty=false;points=[];
      if(p.selection&&(video.currentTime<p.selection.start||video.currentTime>p.selection.end))
        window.studioClipRegionContext?.seek?.(p.selection.start);
      rows=JSON.parse(JSON.stringify(p.region_selection===p.selection?.signature?p.region?.keyframes||[]:[]));
      signature=JSON.stringify(p.region);
    }else if(!dirty&&signature!==JSON.stringify(p.region)){
      signature=JSON.stringify(p.region);
      rows=JSON.parse(JSON.stringify(p.region?.keyframes||[]));points=[];
    }
    el('region-time').max=p.selection?.duration||0;
    for(const id of ['region-rectangle','region-free','region-undo','region-frame','region-save','region-clear','region-time'])el(id).disabled=locked;
    el('region-undo').hidden=mode!=='free';
    list();paint();
    if(needs)status(window.studioClipRegionContext?.isBusy?.()?(globalThis.studioEnglish?"Preparing the selected section…":"Подготавливаем выбранный участок…"):(globalThis.studioEnglish?"The section is not ready. Click the button above and try again.":"Участок не подготовлен. Нажмите кнопку выше и попробуйте ещё раз."));
    else if(locked)status((globalThis.studioEnglish?"Wait for the current action to finish.":"Дождитесь завершения текущего действия."));
    else if(!dirty)status(rows.length?(globalThis.studioEnglish?"Region saved. You can change it.":"Область сохранена. Её можно изменить."):'');
  }
};
})();
