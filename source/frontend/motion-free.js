'use strict';

function installFreeMotion({get, mark, action, request, project, index, say, refresh, setCameraKey, beginPoseRestore, targetFields=()=>({}), sceneTarget=false}) {
  const el = id => document.getElementById(id);
  const xyz = ['X','Y','Z'];
  const primaryJoints = ['Hips','Spine1','Chest','Head','LeftArm','LeftForeArm','LeftHand',
    'RightArm','RightForeArm','RightHand','LeftUpLeg','LeftLeg','LeftFoot','RightUpLeg','RightLeg','RightFoot'];
  let poseData, cameraData, poseUrl, movieJob, timer, submittingMovie = false;
  const jointLabels={Hips:(globalThis.studioEnglish?"Hips":"Таз"),Spine:(globalThis.studioEnglish?"Spine":"Позвоночник"),Spine1:(globalThis.studioEnglish?"Lower back":"Поясница"),Spine2:(globalThis.studioEnglish?"Back":"Спина"),Chest:(globalThis.studioEnglish?"Chest":"Грудь"),Neck:(globalThis.studioEnglish?"Neck":"Шея"),Neck1:(globalThis.studioEnglish?"Neck 1":"Шея 1"),Neck2:(globalThis.studioEnglish?"Neck 2":"Шея 2"),Head:(globalThis.studioEnglish?"Head":"Голова"),HeadEnd:(globalThis.studioEnglish?"Top of head":"Макушка"),Jaw:(globalThis.studioEnglish?"Jaw":"Челюсть"),LeftEye:(globalThis.studioEnglish?"Left eye":"Левый глаз"),RightEye:(globalThis.studioEnglish?"Right eye":"Правый глаз"),LeftShoulder:(globalThis.studioEnglish?"Left shoulder":"Левое плечо"),RightShoulder:(globalThis.studioEnglish?"Right shoulder":"Правое плечо"),LeftArm:(globalThis.studioEnglish?"Left upper arm":"Левое плечо (рука)"),RightArm:(globalThis.studioEnglish?"Right upper arm":"Правое плечо (рука)"),LeftForeArm:(globalThis.studioEnglish?"Left forearm":"Левое предплечье"),RightForeArm:(globalThis.studioEnglish?"Right forearm":"Правое предплечье"),LeftHand:(globalThis.studioEnglish?"Left hand":"Левая кисть"),RightHand:(globalThis.studioEnglish?"Right hand":"Правая кисть"),LeftUpLeg:(globalThis.studioEnglish?"Left thigh":"Левое бедро"),RightUpLeg:(globalThis.studioEnglish?"Right thigh":"Правое бедро"),LeftLeg:(globalThis.studioEnglish?"Left thigh":"Левое бедро"),RightLeg:(globalThis.studioEnglish?"Right thigh":"Правое бедро"),LeftShin:(globalThis.studioEnglish?"Left shin":"Левая голень"),RightShin:(globalThis.studioEnglish?"Right shin":"Правая голень"),LeftFoot:(globalThis.studioEnglish?"Left foot":"Левая стопа"),RightFoot:(globalThis.studioEnglish?"Right foot":"Правая стопа"),LeftToeBase:(globalThis.studioEnglish?"Left toe":"Левый носок"),RightToeBase:(globalThis.studioEnglish?"Right toe":"Правый носок"),LeftToeEnd:(globalThis.studioEnglish?"Left toe tip":"Кончик левого носка"),RightToeEnd:(globalThis.studioEnglish?"Right toe tip":"Кончик правого носка")};
  function jointLabel(name){
    if(jointLabels[name])return jointLabels[name];
    const side=name.startsWith('Left')?(globalThis.studioEnglish?"Left":"Левый"):name.startsWith('Right')?(globalThis.studioEnglish?"Right":"Правый"):'';
    const part=name.replace(/^(Left|Right)/,'');
    const finger=/^Hand(Thumb|Index|Middle|Ring|Pinky)(\d+|End)$/.exec(part);
    if(finger)return (side===(globalThis.studioEnglish?"Left":"Левый")?(globalThis.studioEnglish?"Left":"Левая"):(globalThis.studioEnglish?"Right":"Правая"))+(globalThis.studioEnglish?" hand · ":" кисть · ")+({Thumb:(globalThis.studioEnglish?"thumb":"большой"),Index:(globalThis.studioEnglish?"index":"указательный"),Middle:(globalThis.studioEnglish?"middle":"средний"),Ring:(globalThis.studioEnglish?"ring":"безымянный"),Pinky:(globalThis.studioEnglish?"little finger":"мизинец")}[finger[1]])+' · '+(finger[2]==='End'?(globalThis.studioEnglish?"tip":"кончик"):finger[2]);
    const parts={Shin:(globalThis.studioEnglish?"shin":"голень"),Leg:(globalThis.studioEnglish?"thigh":"бедро"),Foot:(globalThis.studioEnglish?"foot":"стопа"),Toe:(globalThis.studioEnglish?"toe":"носок"),ToeBase:(globalThis.studioEnglish?"toe":"носок"),Hand:(globalThis.studioEnglish?"hand":"кисть"),Arm:(globalThis.studioEnglish?"arm":"плечо"),ForeArm:(globalThis.studioEnglish?"forearm":"предплечье"),Shoulder:(globalThis.studioEnglish?"arm":"плечо"),Clavicle:(globalThis.studioEnglish?"collarbone":"ключица")};
    const entry=Object.entries(parts).find(([key])=>part.startsWith(key));
    return entry?(side?side+' ':'')+entry[1]+part.slice(entry[0].length):(globalThis.studioEnglish?"Joint ":"Сустав ")+name;
  }
  const comparison=createMotionComparison({reference:el('compare-reference'),take:el('compare-take'),play:el('compare-play'),pause:el('compare-pause'),seek:el('compare-seek'),time:el('compare-time'),status:el('compare-status'),section:el('compare'),unavailable:el('compare-unavailable'),standalone:el('movie-result'),onStart:()=>el('movie-result').pause()});
  function numbers(container, prefix, step) {
    return xyz.map(axis => {
      const label = document.createElement('label');
      label.textContent = prefix + axis;
      const input = document.createElement('input');
      input.type = 'number'; input.step = step; input.value = 0;
      label.append(input); el(container).append(label);
      return input;
    });
  }
  const chair = numbers('chair-coordinates','',.05);
  const rotation = numbers('joint-rotation',(globalThis.studioEnglish?"Angle ":"Угол "),5);
  el('movie-result').addEventListener('play',()=>comparison.stop());
  const durationHint=document.createElement('p');durationHint.className='hint';durationHint.hidden=true;el('movie-duration').closest('label').after(durationHint);
  const video = el('main-video');
  video.addEventListener('loadedmetadata',()=>{
    if(Number.isFinite(video.duration))el('movie-duration').placeholder=String(+video.duration.toFixed(2));
  });
  const stage = document.createElement('div'), overlay=document.createElement('canvas');
  stage.className='pose-stage';
  const editToggle=document.createElement('button'), editHint=document.createElement('p'), editActions=document.createElement('div'), editSaveRender=document.createElement('button'), fitPose=document.createElement('button'), chooseHandle=document.createElement('div'), poseRenderStatus=document.createElement('p');
  editToggle.type='button';editToggle.id='pose-edit-toggle';editToggle.textContent=(globalThis.studioEnglish?"Edit pose":"Изменить позу");editToggle.setAttribute('aria-pressed','false');
  editHint.className='pose-edit-hint';editHint.hidden=true;editHint.textContent=(globalThis.studioEnglish?"Drag a foot or hand. Save and recalculate the preview.":"Потяните стопу или кисть. Сохраните и пересчитайте макет.");
  chooseHandle.className='actions pose-choices';chooseHandle.hidden=true;
  editActions.className='actions';editActions.hidden=true;
  editSaveRender.type='button';editSaveRender.textContent=(globalThis.studioEnglish?"Save and recalculate preview":"Сохранить и пересчитать макет");editSaveRender.className='primary';
  fitPose.type='button';fitPose.id='pose-fit';fitPose.textContent=(globalThis.studioEnglish?"Show full figure":"Показать фигуру целиком");
  editActions.append(fitPose,editSaveRender);
  poseRenderStatus.id='pose-render-status';poseRenderStatus.className='pose-edit-hint';poseRenderStatus.hidden=true;poseRenderStatus.setAttribute('role','status');
  let savingPose=false;
  async function savePoseAndRender(){
    if(savingPose)return false;savingPose=true;
    try{
    const cancelRestore=beginPoseRestore(video.currentTime||0);
    if(get().dirty){
      const saved=await action('save',{scene:get().draft});
      if(!saved){cancelRestore();poseRenderStatus.textContent=(globalThis.studioEnglish?"Could not save the timeline. Check the message and retry.":"Не удалось сохранить дорожку. Проверьте сообщение и повторите.");poseRenderStatus.hidden=false;return false;}
    }
    if(get().dirty||get().busy){cancelRestore();return false;}
    poseRenderStatus.textContent=(globalThis.studioEnglish?"Updating preview…":"Обновляем макет…");poseRenderStatus.hidden=false;
    const started=await action('render');
    if(!started||['failed','error','cancelled','interrupted'].includes(started.render?.status)){cancelRestore();poseRenderStatus.textContent=(globalThis.studioEnglish?"Could not update the preview. Check the message and retry.":"Не удалось обновить макет. Проверьте сообщение и повторите.");poseRenderStatus.hidden=false;return false;}
    if(poseDrag){const active=handles.get(poseDrag.name),id=poseDrag.pointerId;poseDrag=null;if(active?.hasPointerCapture(id))active.releasePointerCapture(id);}
    editing=false;fitCamera=null;fitPose.textContent=(globalThis.studioEnglish?"Show full figure":"Показать фигуру целиком");editToggle.setAttribute('aria-pressed','false');
    poseRenderStatus.textContent=(globalThis.studioEnglish?"Updating preview…":"Обновляем макет…");poseRenderStatus.hidden=false;drawSkeleton();
    if(started.render?.status==='completed')poseRenderStatus.hidden=true;
    return true;
    }finally{savingPose=false;}
  }
  editSaveRender.onclick=savePoseAndRender;
  const handles=new Map();
  const handleLabels={LeftFoot:(globalThis.studioEnglish?"Left foot":"Левая стопа"),RightFoot:(globalThis.studioEnglish?"Right foot":"Правая стопа"),LeftHand:(globalThis.studioEnglish?"Left hand":"Левая кисть"),RightHand:(globalThis.studioEnglish?"Right hand":"Правая кисть"),LeftForeArm:(globalThis.studioEnglish?"Left elbow":"Левый локоть"),RightForeArm:(globalThis.studioEnglish?"Right elbow":"Правый локоть"),LeftShin:(globalThis.studioEnglish?"Left knee":"Левое колено"),RightShin:(globalThis.studioEnglish?"Right knee":"Правое колено"),Hips:(globalThis.studioEnglish?"Hips":"Таз"),Head:(globalThis.studioEnglish?"Head · tilt":"Голова · наклон")};
  for(const name of Object.keys(handleLabels)){
    const button=document.createElement('button');button.type='button';button.className='pose-handle';button.dataset.poseHandle=name;
    button.setAttribute('aria-label',handleLabels[name]);button.dataset.label=handleLabels[name];
    button.hidden=true;handles.set(name,button);stage.append(button);
    const choice=document.createElement('button');choice.type='button';choice.textContent=handleLabels[name];
    choice.onclick=()=>{if(button.hidden&&!fitCamera)fitPose.click();button.focus();};chooseHandle.append(choice);
  }
  video.before(stage); stage.prepend(video,overlay);stage.after(poseRenderStatus,editToggle,editHint,chooseHandle,editActions);
  overlay.hidden=true;
  overlay.setAttribute('aria-label',(globalThis.studioEnglish?"Select a joint on the current frame":"Выбор сустава на текущем кадре"));
  const cameraTools=document.createElement('div');
  cameraTools.className='actions';
  const orbit=document.createElement('button'), keep=document.createElement('button');
  orbit.id='motion-camera-orbit';orbit.textContent=(globalThis.studioEnglish?"Rotate view":"Повернуть ракурс");keep.textContent=(globalThis.studioEnglish?"Place camera here":"Поставить камеру здесь");keep.hidden=true;
  cameraTools.append(orbit,keep);stage.after(cameraTools);cameraTools.hidden=true;
  let orbiting=false, rig=null, drag=null, editing=false, poseDrag=null, livePose=null, liveFrame=-1, renderedEdits=[], renderedToken=null, poseTrusted=false, fitCamera=null;
  const dot=(a,b)=>a.reduce((s,v,i)=>s+v*b[i],0);
  const minus=(a,b)=>a.map((v,i)=>v-b[i]);
  const unit=v=>v.map(n=>n/(Math.hypot(...v)||1));
  const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
  function projectPoint(point,cam) {
    const forward=unit(minus(cam.target,cam.eye));
    const right=unit(cross(forward,Math.abs(forward[1])>.995?[0,0,1]:[0,1,0])),up=cross(right,forward);
    const d=minus(point,cam.eye),depth=dot(d,forward),focal=overlay.height/(2*Math.tan(19*Math.PI/180));
    return [overlay.width/2+dot(d,right)*focal/depth,overlay.height/2-dot(d,up)*focal/depth,depth>.03];
  }
  function cameraPose() {
    const {target,radius,yaw,pitch}=rig;
    return {target:[...target],eye:[target[0]+radius*Math.sin(yaw)*Math.cos(pitch),
      target[1]+radius*Math.sin(pitch),target[2]+radius*Math.cos(yaw)*Math.cos(pitch)]};
  }
  fitPose.onclick=()=>{
    if(fitCamera){fitCamera=null;fitPose.textContent=(globalThis.studioEnglish?"Show full figure":"Показать фигуру целиком");}
    else{
      const points=livePose||poseData.joints[frameNumber()],camera=cameraData.frames[frameNumber()].main;
      const center=[0,1,2].map(axis=>(Math.min(...points.map(p=>p[axis]))+Math.max(...points.map(p=>p[axis])))/2);
      const radius=Math.max(.5,...points.map(point=>Math.hypot(...minus(point,center))));
      const direction=unit(minus(camera.eye,camera.target));
      const aspect=cameraData.width/cameraData.height,halfAngle=Math.atan(Math.tan(19*Math.PI/180)*Math.min(1,aspect));
      const distance=radius/Math.sin(halfAngle)*1.2;
      fitCamera={target:center,eye:center.map((value,i)=>value+direction[i]*distance)};
      fitPose.textContent=(globalThis.studioEnglish?"Return to video view":"Вернуться к ракурсу видео");
    }
    drawSkeleton();
  };
  editToggle.onclick=()=>{
    if(!poseTrusted){editSaveRender.click();return;}
    if(!editing&&orbiting)orbit.click();editing=!editing;video.pause();
    if(!editing){fitCamera=null;fitPose.textContent=(globalThis.studioEnglish?"Show full figure":"Показать фигуру целиком");}
    editToggle.textContent=editing?(globalThis.studioEnglish?"Finish editing":"Закончить правку"):(globalThis.studioEnglish?"Edit pose":"Изменить позу");editToggle.setAttribute('aria-pressed',String(editing));
    editHint.hidden=!editing;chooseHandle.hidden=!editing;editActions.hidden=!editing;drawSkeleton();
  };
  orbit.onclick=()=>{
    if(!cameraData)return;
    if(editing){editing=false;editToggle.textContent=(globalThis.studioEnglish?"Edit pose":"Изменить позу");editToggle.setAttribute('aria-pressed','false');editHint.hidden=true;chooseHandle.hidden=true;editActions.hidden=true;}
    orbiting=!orbiting;keep.hidden=!orbiting;
    overlay.classList.toggle('pose-orbiting',orbiting);
    orbit.textContent=orbiting?(globalThis.studioEnglish?"Return to video":"Вернуться к видео"):(globalThis.studioEnglish?"Rotate view":"Повернуть ракурс");
    if(orbiting){
      video.pause();const cam=cameraData.frames[frameNumber()].main,d=minus(cam.eye,cam.target);
      const radius=Math.hypot(...d)||2;
      rig={target:[...cam.target],radius,yaw:Math.atan2(d[0],d[2]),pitch:Math.asin(d[1]/radius)};
    }
    drawSkeleton();
  };
  keep.onclick=()=>{
    if(!rig)return;
    setCameraKey(cameraData.frames.map((f,i)=>({time:i/cameraData.fps,eye:f.main.eye,target:f.main.target})),
      frameNumber()/cameraData.fps,cameraPose());orbit.click();
  };
  overlay.onpointerdown=e=>{
    if(!orbiting)return;
    overlay.setPointerCapture(e.pointerId);drag=[e.clientX,e.clientY];
  };
  overlay.onpointermove=e=>{
    if(!orbiting||!drag)return;
    rig.yaw-=(e.clientX-drag[0])*.012;
    rig.pitch=Math.max(-1.48,Math.min(1.48,rig.pitch+(e.clientY-drag[1])*.012));
    drag=[e.clientX,e.clientY];drawSkeleton();
  };
  overlay.onpointerup=overlay.onpointercancel=()=>{drag=null;};
  overlay.addEventListener('wheel',e=>{
    if(!orbiting)return;e.preventDefault();
    rig.radius=Math.max(.12,Math.min(60,rig.radius*Math.exp(Math.sign(e.deltaY)*.12)));drawSkeleton();
  },{passive:false});

  function frameNumber() {
    return Math.min(cameraData.frames.length-1,Math.round(video.currentTime * cameraData.fps));
  }
  function drawSkeleton() {
    const ready=get().draft?.mode==='free' && cameraData?.frames?.length && poseData;
    cameraTools.hidden=!ready;
    editToggle.hidden=!ready;editHint.hidden=!ready||(!editing&&poseTrusted);chooseHandle.hidden=!ready||!editing;editActions.hidden=!ready||!editing;
    if(ready&&!poseTrusted){editToggle.textContent=(globalThis.studioEnglish?"Calculate preview for editing":"Рассчитать макет для правки");editHint.textContent=(globalThis.studioEnglish?"This older preview needs an updated frame before pose editing.":"Для этого старого макета нужно обновить кадр перед правкой позы.");}
    else if(ready){
      editToggle.textContent=editing?(globalThis.studioEnglish?"Finish editing":"Закончить правку"):(globalThis.studioEnglish?"Edit pose":"Изменить позу");
      editHint.textContent=fitCamera
        ? (globalThis.studioEnglish?"Full pose. The video camera will not change. Drag a point or use the arrow keys.":"Поза целиком. Камера видео не изменится. Потяните точку или двигайте стрелками.")
        : (globalThis.studioEnglish?"Drag a point. Move the head and hips up or down. Select a point to use the arrow keys.":"Потяните точку. Голову и таз двигайте вверх или вниз. Можно выбрать точку и двигать стрелками.");
    }
    overlay.hidden = !(ready && poseTrusted && (editing || el('pose-options').open || orbiting));
    overlay.style.pointerEvents=(editing||orbiting)?'auto':'none';
    if(overlay.hidden){for(const h of handles.values())h.hidden=true;return;}
    overlay.width=cameraData.width; overlay.height=cameraData.height;
    // object-fit: contain can leave bars on either axis; align the overlay with the picture itself.
    const box=video.getBoundingClientRect(), scale=Math.min(box.width/overlay.width,box.height/overlay.height);
    const w=overlay.width*scale,h=overlay.height*scale,left=(box.width-w)/2,top=(box.height-h)/2;
    Object.assign(overlay.style,{left:left+'px',top:top+'px',width:w+'px',height:h+'px'});
    const frame=frameNumber(), camera=orbiting?cameraPose():(fitCamera||cameraData.frames[frame].main);
    if(!poseDrag){
      const opts={names:poseData.names,parents:poseData.parents,time:frame/cameraData.fps};
      const original=window.studioMotionIK.applyEdits({...opts,joints:poseData.joints[frame],edits:renderedEdits,inverse:true});
      livePose=window.studioMotionIK.applyEdits({...opts,joints:original,edits:get().draft.pose_edits});liveFrame=frame;
    }
    const points=(orbiting||editing||el('pose-options').open) ? livePose.map(p=>projectPoint(p,camera)) : camera.joints;
    const placed=[],leaders=[];
    for(const [name,handle] of handles){
      const i=poseData.names.indexOf(name),p=points[i];handle.hidden=!editing||orbiting||!p?.[2]||p[0]<0||p[1]<0||p[0]>overlay.width||p[1]>overlay.height;
      if(!handle.hidden){
        const x=left+p[0]*scale,y=top+p[1]*scale;
        let chosen=[x,y];
        for(let ring=0;ring<=50;ring++){
          let found=false;
          const offsets=ring?Array.from({length:8*ring},(_,k)=>{const side=Math.floor(k/(2*ring)),v=k%(2*ring)-ring;return [[v,-ring],[ring,v],[-v,ring],[-ring,-v]][side];}):[[0,0]];
          for(const [dx,dy] of offsets){
            const candidate=[x+dx*34,y+dy*34];
            if(candidate[0]<16||candidate[1]<16||candidate[0]>box.width-16||candidate[1]>box.height-16)continue;
            if(placed.every(q=>Math.hypot(candidate[0]-q[0],candidate[1]-q[1])>=33)){chosen=candidate;found=true;break;}
          }
          if(found)break;
        }
        placed.push(chosen);if(Math.hypot(chosen[0]-x,chosen[1]-y)>2)leaders.push([p[0],p[1],(chosen[0]-left)/scale,(chosen[1]-top)/scale]);handle.style.left=chosen[0]+'px';handle.style.top=chosen[1]+'px';
      }
    }
    const ctx=overlay.getContext('2d');
    if(orbiting||fitCamera){
      ctx.fillStyle='#14212c';ctx.fillRect(0,0,overlay.width,overlay.height);
      const prop=cameraData.prop;
      if(prop?.position && get().draft.prop.type==='chair'){
        const yaw=prop.yaw_degrees*Math.PI/180;
        const corners=[[-.25,-.25],[.25,-.25],[.25,.25],[-.25,.25]].map(([x,z])=>projectPoint(
          [prop.position[0]+x*Math.cos(yaw)+z*Math.sin(yaw),prop.position[1]+prop.seat_height,
           prop.position[2]-x*Math.sin(yaw)+z*Math.cos(yaw)],camera));
        if(corners.every(p=>p[2])){
          ctx.beginPath();corners.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));
          ctx.closePath();ctx.fillStyle='#8a7256';ctx.fill();
        }
      }
    }
    if(leaders.length){ctx.strokeStyle='rgba(255,255,255,.75)';ctx.lineWidth=2/scale;for(const [x,y,tx,ty] of leaders){ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(tx,ty);ctx.stroke();}}
    // A high-contrast articulated figure makes the provisional pose legible over the still video.
    const drawBones=(color,width)=>{
      ctx.strokeStyle=color;ctx.lineWidth=width;ctx.lineCap='round';ctx.lineJoin='round';
      for(let i=0;i<points.length;i++){
        const parent=poseData.parents[i],point=points[i];
        if(parent<0||parent===i||!point[2]||!points[parent]?.[2])continue;
        ctx.beginPath();ctx.moveTo(points[parent][0],points[parent][1]);ctx.lineTo(point[0],point[1]);ctx.stroke();
      }
    };
    if(editing){drawBones('#14212c',Math.max(6,overlay.width*.012));drawBones('#8ce0fb',Math.max(3,overlay.width*.007));}
    else drawBones('rgba(153,232,255,.8)',2);
    for(const [i,point] of points.entries()){
      if(!point[2])continue;
      const active=poseData.names[i]===el('joint-name').value;
      ctx.fillStyle=active?'#ffb93e':'#8ce0fb';
      ctx.beginPath();ctx.arc(point[0],point[1],active?7:3,0,Math.PI*2);ctx.fill();
    }
  }
  overlay.onclick=event=>{
    if(overlay.hidden || orbiting)return;
    const box=overlay.getBoundingClientRect();
    const x=(event.clientX-box.left)*overlay.width/box.width, y=(event.clientY-box.top)*overlay.height/box.height;
    const points=livePose.map(p=>projectPoint(p,cameraData.frames[frameNumber()].main));
    let selected=-1, distance=20*overlay.width/box.width;
    points.forEach(([px,py,visible],i)=>{
      const d=Math.hypot(px-x,py-y);
      if(visible&&d<distance){distance=d;selected=i;}
    });
    if(selected>=0){ video.pause();el('joint-name').value=poseData.names[selected];drawSkeleton(); }
  };
  function solveDrag(name,x,y,base,origin){
    const frame=frameNumber(),camera=fitCamera||cameraData.frames[frame].main,box=overlay.getBoundingClientRect();
    const anchor=base[poseData.names.indexOf(name)],point=projectPoint(anchor,camera);
    const target=window.studioMotionIK.screenToWorldOnPlane({x:point[0]+(x-origin.x)*overlay.width/box.width,y:point[1]+(y-origin.y)*overlay.height/box.height,width:overlay.width,height:overlay.height,camera,anchor});
    if(!target)return null;
    return window.studioMotionIK.solve({names:poseData.names,parents:poseData.parents,joints:base,effector:name,target});
  }
  function finishPose(result){
    if(!result?.edits?.length||!result.edits.some(edit=>[...(edit.rotation_degrees||[]),...(edit.translation||[])].some(value=>Math.abs(value)>.001)))return;
    const draft=get().draft,duration=el('pose-duration').valueAsNumber,time=frameNumber()/cameraData.fps;
    if(!(duration>0)||!Number.isFinite(time))return;
    draft.pose_edits.push(...result.edits.map(edit=>({...edit,time,duration})));mark();paintEdits(draft);
  }
  for(const [name,handle] of handles){
    handle.onpointerdown=e=>{
      if(e.button!==0||!editing)return;e.preventDefault();video.pause();handle.focus();handle.setPointerCapture(e.pointerId);
      const frame=frameNumber();poseDrag={name,pointerId:e.pointerId,base:(livePose||poseData.joints[frame]).map(p=>[...p]),origin:{x:e.clientX,y:e.clientY},result:null};
    };
    handle.onpointermove=e=>{
      if(!poseDrag||poseDrag.name!==name)return;
      const result=solveDrag(name,e.clientX,e.clientY,poseDrag.base,poseDrag.origin);
      if(result){poseDrag.result=result;livePose=result.joints;liveFrame=frameNumber();drawSkeleton();}
    };
    handle.onpointerup=e=>{if(poseDrag?.name===name){finishPose(poseDrag.result);poseDrag=null;if(handle.hasPointerCapture(e.pointerId))handle.releasePointerCapture(e.pointerId);drawSkeleton();}};
    const cancelDrag=()=>{
      if(poseDrag?.name!==name)return;
      livePose=poseDrag.base;poseDrag=null;drawSkeleton();
    };
    handle.onpointercancel=cancelDrag;
    handle.onlostpointercapture=cancelDrag;
    handle.onkeydown=e=>{
      if(e.key==='Escape'&&poseDrag?.name===name){e.preventDefault();const id=poseDrag.pointerId;cancelDrag();if(handle.hasPointerCapture(id))handle.releasePointerCapture(id);return;}
      if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(e.key)||!editing)return;e.preventDefault();video.pause();
      const rect=handle.getBoundingClientRect(),step=e.shiftKey?10:2,dx=e.key==='ArrowRight'?step:e.key==='ArrowLeft'?-step:0,dy=e.key==='ArrowDown'?step:e.key==='ArrowUp'?-step:0;
      const origin={x:rect.left+rect.width/2,y:rect.top+rect.height/2},base=(livePose||poseData.joints[frameNumber()]).map(p=>[...p]),result=solveDrag(name,origin.x+dx,origin.y+dy,base,origin);
      if(result){livePose=result.joints;liveFrame=frameNumber();finishPose(result);drawSkeleton();}
    };
  }
  window.addEventListener('resize',drawSkeleton);
  if(window.ResizeObserver)new ResizeObserver(drawSkeleton).observe(video);
  video.addEventListener('timeupdate',drawSkeleton);
  video.addEventListener('seeked',drawSkeleton);
  el('pose-options').ontoggle=drawSkeleton;
  el('joint-name').onchange=drawSkeleton;
  function setJoints(names) {
    const list = el('joint-name'), previous = list.value;
    const important=['Hips','Spine1','Spine2','Chest','Neck1','Neck2','Head','LeftShoulder','LeftArm','LeftForeArm','LeftHand','RightShoulder','RightArm','RightForeArm','RightHand','LeftLeg','LeftShin','LeftFoot','LeftToeBase','RightLeg','RightShin','RightFoot','RightToeBase','LeftUpLeg','RightUpLeg'];
    const main=document.createElement('optgroup'),detail=document.createElement('optgroup');main.label=(globalThis.studioEnglish?"Main joints":"Основные суставы");detail.label=(globalThis.studioEnglish?"Fingers and details":"Пальцы и детали");
    for(const name of important)if(names.includes(name))main.append(new Option(jointLabel(name),name));
    for(const name of names)if(!important.includes(name))detail.append(new Option(jointLabel(name),name));
    list.replaceChildren(main,detail);
    if (names.includes(previous)) list.value = previous;
  }
  setJoints(primaryJoints);

  function clearPlan(){
    el('planned-segments').replaceChildren();el('use-plan').hidden=true;
    el('plan-status').hidden=true;
  }
  el('plan-motion').onclick=async()=>{
    const {draft}=get();
    if(!(el('free-duration').valueAsNumber>0)){clearPlan();el('plan-status').hidden=false;el('plan-status').textContent=(globalThis.studioEnglish?"Enter a duration greater than zero.":"Укажите длительность больше нуля.");el('motion-options').open=true;el('free-duration').focus();return;}
    syncBrief();
    if(!draft?.segments?.length){clearPlan();el('plan-status').hidden=false;el('plan-status').textContent=(globalThis.studioEnglish?"Add at least one action in “Kimodo prompts” above. The Russian script can be changed in the main story field.":"Добавьте хотя бы одно действие в поле «Промпты Kimodo» выше. Русский сценарий можно изменить в основном поле сюжета.");el('motion-brief').focus();return;}
    const original=JSON.stringify(draft.segments);
    const button=el('plan-motion'),status=el('plan-status');
    clearPlan();button.disabled=true;status.hidden=false;status.textContent=(globalThis.studioEnglish?"Preparing motion plan…":"Готовим план движения…");
    try{
      const plan=await request('/api/motion/action',{action:'plan',project_id:project,scene_index:index,segments:draft.segments});
      if(get().draft?.mode!=='free'||original!==JSON.stringify(get().draft.segments)){clearPlan();status.hidden=false;status.textContent=(globalThis.studioEnglish?"Actions changed during preparation. Click the button again.":"Действия изменились во время подготовки. Нажмите кнопку ещё раз.");return;}
      clearPlan();
      status.textContent=plan.notice||'';status.hidden=!status.textContent;
      const inputs=plan.segments.map((segment,i)=>{
        const label=document.createElement('label'),timeLabel=document.createElement('label');
        const text=document.createElement('textarea'),seconds=document.createElement('input');
        label.textContent=(globalThis.studioEnglish?"Action ":"Действие ")+(i+1);text.rows=2;text.value=segment.text;
        timeLabel.textContent=(globalThis.studioEnglish?"Action duration, s":"Длительность действия, с");seconds.type='number';seconds.step=.05;seconds.value=segment.duration;
        label.append(text);timeLabel.append(seconds);el('planned-segments').append(label,timeLabel);
        return {text,seconds};
      });
      el('use-plan').hidden=false;
      el('use-plan').onclick=()=>{
        const segments=inputs.map(r=>({text:r.text.value.trim(),duration:r.seconds.valueAsNumber}));
        if(segments.some(s=>!s.text||!(s.duration>=.2&&s.duration<=10))){status.hidden=false;status.textContent=(globalThis.studioEnglish?"Enter text and a duration between 0.2 and 10 seconds for each action.":"Для каждого действия укажите текст и длительность от 0,2 до 10 секунд.");return;}
        const current=get().draft;
        if(current?.mode!=='free'||JSON.stringify(current.segments)!==original){clearPlan();status.hidden=false;status.textContent=(globalThis.studioEnglish?"Actions changed. Prepare the prompts again.":"Действия изменились. Подготовьте промпты ещё раз.");return;}
        current.source_text=current.source_text||plan.source_text||current.segments.map(s=>s.text).join('\n');
        current.segments=segments;mark();paint(current);clearPlan();
      };
    }catch(error){status.hidden=false;status.textContent=error.message;}
    finally{button.disabled=false;}
  };

  function saveBrief() {
    const {draft} = get();
    if (draft?.mode !== 'free') return;
    clearPlan();
    const text = el('motion-brief').value;
    const rows = text.split(/\n/).map(s => s.trim()).filter(Boolean);
    const duration = el('free-duration').valueAsNumber;
    if (!(duration > 0)) {el('plan-status').hidden=false;el('plan-status').textContent=(globalThis.studioEnglish?"Enter a duration greater than zero.":"Укажите длительность больше нуля.");return;}
    const old = draft.segments || [];
    // Preserve relative timing from an agent-authored multi-segment sequence.
    const weights = rows.map((row,i) => rows.length === old.length ? old[i].duration : 1);
    const sum = weights.reduce((a,b) => a+b,0);
    draft.segments = rows.map((text,i) => ({text, duration: duration*weights[i]/sum}));
    mark();
  }
  function syncBrief(){
    const draft=get().draft;if(!draft||draft.mode!=='free')return;
    const rows=el('motion-brief').value.split(/\n/).map(s=>s.trim()).filter(Boolean);
    const duration=el('free-duration').valueAsNumber,old=draft.segments||[];
    if(JSON.stringify(rows)!==JSON.stringify(old.map(s=>s.text))||Math.abs(old.reduce((n,s)=>n+s.duration,0)-duration)>.001)saveBrief();
  }
  let autoProp=true;
  el('motion-brief').oninput = () => {
    saveBrief();
    if(autoProp && get().draft?.mode==='free') {
      const hasSeat=/(?:стул|стольч|кресл|\bchair\b)/i.test(el('motion-brief').value);
      el('prop-type').value=hasSeat?'chair':'none';
      saveChair();
    }
  };
  el('free-duration').oninput = saveBrief;
  function saveChair() {
    const {draft} = get();
    if (draft?.mode !== 'free') return;
    const values = chair.map(input => input.valueAsNumber);
    if (!values.every(Number.isFinite) || !Number.isFinite(el('chair-yaw').valueAsNumber)
        || !(el('chair-height').valueAsNumber > 0)) return;
    draft.prop = {type:el('prop-type').value, anchor:el('chair-anchor').value,
      position:values, yaw_degrees:el('chair-yaw').valueAsNumber, seat_height:el('chair-height').valueAsNumber};
    el('chair-options').hidden = draft.prop.type !== 'chair'; mark();
  }
  for (const input of [...chair, el('prop-type'), el('chair-anchor'), el('chair-yaw'), el('chair-height')]) input.oninput=()=>{autoProp=false;saveChair();};

  let removedPose=null, poseListDraft=null;
  const posePages=new Map(),openPoseGroups=new Set();
  function paintEdits(draft) {
    if(poseListDraft!==draft){
      removedPose=null;poseListDraft=draft;
      openPoseGroups.clear();posePages.clear();
    }
    const host=el('pose-list');
    let panel=host.querySelector('details.pose-edit-list');
    if(!panel){
      panel=document.createElement('details');panel.className='pose-edit-list';
      const summary=document.createElement('summary');panel.append(summary);
      const content=document.createElement('div');content.className='pose-edit-groups';panel.append(content);
      panel.ontoggle=()=>{if(panel.open)paintEdits(draft);};host.replaceChildren(panel);
    }
    panel.querySelector('summary').textContent=(globalThis.studioEnglish?"Pose edits · ":"Правки позы · ")+draft.pose_edits.length;
    const content=panel.querySelector('.pose-edit-groups');
    if(!panel.open){content.replaceChildren();return;}
    content.replaceChildren();
    const note=document.createElement('p');note.className='hint';note.textContent=(globalThis.studioEnglish?"Only the selected edit for one joint on the specified frame will be deleted.":"Удаляется только выбранная правка одного сустава на указанном кадре.");content.append(note);
    if(removedPose){
      const undo=document.createElement('button');
      undo.type='button';undo.textContent=(globalThis.studioEnglish?"Restore deleted edit":"Вернуть удалённую правку");
      undo.onclick=()=>{
        draft.pose_edits.splice(Math.min(removedPose.index,draft.pose_edits.length),0,removedPose.edit);
        removedPose=null;mark();paintEdits(draft);drawSkeleton();
      };
      content.append(undo);
    }
    const sorted=draft.pose_edits.map((edit,index)=>({edit,index})).sort((a,b)=>a.edit.joint.localeCompare(b.edit.joint)||a.edit.time-b.edit.time||a.index-b.index);
    const groups=[];
    for(const item of sorted){
      let group=groups.at(-1);
      if(!group||group.joint!==item.edit.joint||item.edit.time-group.end>.15){group={joint:item.edit.joint,start:item.edit.time,end:item.edit.time,items:[]};groups.push(group);}
      group.items.push(item);group.end=item.edit.time;
    }
    for(const group of groups){
      const id=group.joint+':'+group.items[0].index,box=document.createElement('details'),summary=document.createElement('summary');
      const range=group.start===group.end?group.start.toFixed(2)+(globalThis.studioEnglish?" s":" с"):group.start.toFixed(2)+'–'+group.end.toFixed(2)+(globalThis.studioEnglish?" s":" с");
      summary.textContent=jointLabel(group.joint)+' · '+range+(globalThis.studioEnglish?" · keys: ":" · ключей: ")+group.items.length;box.append(summary);box.open=openPoseGroups.has(id);
      const rows=document.createElement('div');box.append(rows);content.append(box);
      const show=()=>{
        rows.replaceChildren();if(!box.open)return;
        const page=Math.min(posePages.get(id)||0,Math.max(0,Math.ceil(group.items.length/25)-1));
        for(const {edit,index} of group.items.slice(page*25,page*25+25)){
          const row=document.createElement('div'),time=document.createElement('button'),remove=document.createElement('button');
          const description=jointLabel(edit.joint)+' · '+edit.time.toFixed(2)+(globalThis.studioEnglish?" s":" с");time.type=remove.type='button';time.textContent=description;
          time.onclick=()=>{
            el('seek').value=edit.time;el('seek').dispatchEvent(new Event('input'));
            el('joint-name').value=edit.joint;
            edit.rotation_degrees.forEach((n,k)=>rotation[k].value=n);
            el('pose-duration').value=edit.duration;
          };
          remove.textContent=(globalThis.studioEnglish?"Delete this edit":"Удалить эту правку");remove.setAttribute('aria-label',(globalThis.studioEnglish?"Delete edit: ":"Удалить правку: ")+description);
          remove.onclick=()=>{
            removedPose={index,edit:draft.pose_edits.splice(index,1)[0]};
            mark();paintEdits(draft);drawSkeleton();
          };
          row.append(time,remove);rows.append(row);
        }
        if(group.items.length>25){
          const nav=document.createElement('div'),prev=document.createElement('button'),next=document.createElement('button'),label=document.createElement('span');
          prev.type=next.type='button';prev.textContent=(globalThis.studioEnglish?"← Previous":"← Предыдущие");next.textContent=(globalThis.studioEnglish?"Next →":"Следующие →");prev.disabled=page===0;next.disabled=(page+1)*25>=group.items.length;
          label.textContent=' '+(page*25+1)+'–'+Math.min((page+1)*25,group.items.length)+(globalThis.studioEnglish?" of ":" из ")+group.items.length+' ';
          prev.onclick=()=>{posePages.set(id,page-1);show();};next.onclick=()=>{posePages.set(id,page+1);show();};nav.append(prev,label,next);rows.append(nav);
        }
      };
      box.ontoggle=()=>{if(box.open)openPoseGroups.add(id);else openPoseGroups.delete(id);show();};if(box.open)show();
    }
  }
  el('add-pose').onclick=()=>{
    const {draft} = get(), joint=el('joint-name').value, time=Number(el('seek').value);
    const duration=el('pose-duration').valueAsNumber, angles=rotation.map(x=>x.valueAsNumber);
    if (!(duration>0) || !angles.every(Number.isFinite)) {say((globalThis.studioEnglish?"Check the angles and edit duration.":"Проверьте углы и длительность правки."),true);return;}
    const edit={joint,time,duration,rotation_degrees:angles};
    const i=draft.pose_edits.findIndex(e=>e.joint===joint && Math.abs(e.time-time)<1/48);
    if(i<0) draft.pose_edits.push(edit); else draft.pose_edits[i]=edit;
    mark(); paintEdits(draft);
  };
  el('render-phone').onclick=()=>el('render').click();
  for (const mode of ['free','phone']) el('mode-'+mode).onclick=()=>action('mode',{mode});
  el('generate-motion').onclick=async()=>{
    syncBrief();const {draft}=get();
    if (!draft.segments.length || !(el('free-duration').valueAsNumber>0)) {
      el('plan-status').hidden=false;el('plan-status').textContent=(globalThis.studioEnglish?"Add an action to “Kimodo prompts” and enter a duration greater than zero.":"Добавьте действие в поле «Промпты Kimodo» и укажите длительность больше нуля.");el('motion-options').open=true;el('segments-editor').open=true;el('motion-brief').focus();say((globalThis.studioEnglish?"Add an action and enter a duration.":"Добавьте действие и укажите длительность."),true);return;
    }
    const result=await action('generate',{segments:draft.segments,prop:draft.prop});
    if(!result){el('plan-status').hidden=false;el('plan-status').textContent=el('status').textContent||(globalThis.studioEnglish?"Could not create preview. Check the settings and try again.":"Не удалось создать макет. Проверьте настройки и попробуйте снова.");el('motion-options').open=true;el('segments-editor').open=true;}
  };
  el('cancel-motion').onclick=()=>action('cancel');

  function paint(draft) {
    const free=draft.mode==='free';
    el('mode-free').setAttribute('aria-pressed',String(free)); el('mode-phone').setAttribute('aria-pressed',String(!free));
    el('free-brief').hidden=!free; el('phone-parameters').hidden=free;el('example-current').hidden=free;
    drawSkeleton();
    if(!free)return;
    el('motion-brief').value=draft.segments.map(s=>s.text).join('\n');
    el('free-duration').value=draft.segments.length ? Number(draft.segments.reduce((a,b)=>a+b.duration,0).toFixed(3)) : 6.5;
    const prop=draft.prop;
    el('prop-type').value=prop.type; el('chair-anchor').value=prop.anchor;
    el('chair-options').hidden=prop.type!=='chair';
    prop.position.forEach((n,i)=>chair[i].value=n);
    el('chair-yaw').value=prop.yaw_degrees; el('chair-height').value=prop.seat_height;
    paintEdits(draft);
  }
  function controls(data,dirty,busy) {
    const imported=!!data?.import; const fullDuration=Number(data?.import?.duration_seconds);
    durationHint.hidden=!imported;
    if(imported){durationHint.textContent=fullDuration>15?(globalThis.studioEnglish?'Leave blank to film the entire motion using the long-video workflow. Enter 2–15 s for a shorter take.':'Оставьте поле пустым, чтобы снять всё движение в режиме длинного видео. Для короткого дубля укажите 2–15 с.'):(globalThis.studioEnglish?'Leave blank to use the full motion duration.':'Оставьте поле пустым, чтобы использовать всю длительность движения.');}

    if(!poseRenderStatus.hidden&&['completed','failed','error','cancelled','interrupted'].includes(data?.render?.status)){
      if(data.render.status==='completed')poseRenderStatus.hidden=true;
      else poseRenderStatus.textContent=(globalThis.studioEnglish?"Could not update preview. Edit the pose and recalculate.":"Не удалось обновить макет. Измените позу и повторите расчёт.");
    }
    const generating=data?.generation?.status==='running';
    editSaveRender.disabled=busy||generating||data?.render?.status==='running';
    const free=get().draft?.mode==='free';
    const hasPreview=data?.render?.status==='completed'||data?.previous_render?.status==='completed';
    el('pose-options').hidden=!free||!hasPreview;
    el('camera-options').hidden=free&&!hasPreview;
    el('motion-direct-options').hidden=!hasPreview||(free&&!!data?.story)||!!data?.import;
    document.querySelector('.motion-save').hidden=free&&!hasPreview;
    document.querySelector('.motion-preview').hidden=free&&!hasPreview;
    el('motion-generate-panel').hidden=!el('movie-result').getAttribute('src')&&!el('story-result').getAttribute('src')&&(!hasPreview||(free&&!!data?.story&&!data?.import&&!sceneTarget));
    el('render-phone').hidden=free||hasPreview;el('render-phone').disabled=el('render').disabled||generating;
    document.querySelector('.grid').classList.toggle('motion-first-step',!!free&&!hasPreview);

    for(const mode of ['free','phone']) el('mode-'+mode).disabled=!data||dirty||busy||generating;
    el('generate-motion').disabled=!data||busy||generating;
    for(const control of el('free-brief').querySelectorAll('input,select,textarea,#add-pose')){
      control.disabled=generating || (busy && !dirty);
    }
    el('cancel-motion').hidden=!generating;
    el('generate-movie').disabled=!data||busy||dirty||generating||data.render?.status!=='completed'||submittingMovie||!!movieJob;
    if(generating){el('render').disabled=true;el('direct').disabled=true;}
  }
  async function loadJoints(render) {
    const url=render?.pose_samples_url;
    if(!url){livePose=null;liveFrame=-1;poseData=null;cameraData=null;poseUrl=null;orbiting=false;rig=null;keep.hidden=true;orbit.textContent=(globalThis.studioEnglish?"Rotate view":"Повернуть ракурс");drawSkeleton();return;}
    if(poseUrl===url+'#'+render.token)return;
    poseUrl=url+'#'+render.token;
    const expected=poseUrl;
    try{
      const [result,camera]=await Promise.all([
        request(url+'&v='+encodeURIComponent(render.token)),
        request(render.camera_samples_url+'&v='+encodeURIComponent(render.token))]);
      if(expected!==poseUrl)return;
      livePose=null;liveFrame=-1;poseData=result.pose_samples||result;cameraData=camera;
      if(Array.isArray(poseData.applied_pose_edits)){renderedEdits=structuredClone(poseData.applied_pose_edits);renderedToken=render.token;poseTrusted=true;}
      else if(renderedToken===render.token){poseTrusted=true;}
      else if(get().data?.render?.token===render.token&&get().data?.render?.status==='completed'){
        renderedEdits=structuredClone(get().data.scene.pose_edits||[]);renderedToken=render.token;poseTrusted=true;
      }else{renderedEdits=[];renderedToken=null;poseTrusted=false;editing=false;}
      if(Array.isArray(poseData.names))setJoints(poseData.names);
      drawSkeleton();
    }catch{if(expected===poseUrl){poseUrl=null;poseData=null;cameraData=null;drawSkeleton();}}
  }

  let displayedTake=null, takeRows=[];
  function showTake(take){
    if(!take?.video_url)return;
    displayedTake=take.id;el('movie-take').value=take.id;
    if(el('movie-result').getAttribute('src')!==take.video_url)el('movie-result').src=take.video_url;
    el('movie-result').hidden=false;comparison.setTake(take);
  }
  el('movie-take').onchange=()=>showTake(takeRows.find(t=>t.id===el('movie-take').value));
  async function movieStatus() {
    clearTimeout(timer);
    try {
      const state = await request('/api/projects/'+encodeURIComponent(project));
      const tracked=movieJob,selection=selectMotionMovie(state,index,displayedTake,tracked),job=selection.job;
      const running=job&&['running','queued','cancelling'].includes(job.status);
      if(job)el('movie-status').textContent=globalThis.studioMessage?.(job.message||job.stage||job.status)??(job.message||job.stage||job.status);
      if(running){movieJob=job.id;timer=setTimeout(movieStatus,2000);}
      else if(tracked&&!job){el('movie-status').textContent=(globalThis.studioEnglish?"Checking job status…":"Проверяем состояние задания…");timer=setTimeout(movieStatus,3000);}
      else movieJob=null;
      takeRows=selection.rows;
      const selector=el('movie-take'),signature=takeRows.map(t=>t.id).join('|');
      if(selector.dataset.signature!==signature){
        selector.replaceChildren();takeRows.forEach((t,i)=>{const option=document.createElement('option');option.value=t.id;option.textContent=(globalThis.studioEnglish?"Take ":"Дубль ")+(i+1);selector.append(option);});selector.dataset.signature=signature;
      }
      el('movie-take-label').hidden=takeRows.length<2;
      const chosen=selection.chosen;
      if(chosen)showTake(chosen);
    } catch(error) {
      el('movie-status').textContent=error.message;
      if(movieJob)timer=setTimeout(movieStatus,3000);
    } finally { const s=get();controls(s.data,s.dirty,s.busy); }
  }
  const fallback=document.createElement('div'),fallbackText=document.createElement('p'),fallbackButton=document.createElement('button');fallback.hidden=true;fallbackText.textContent=globalThis.studioEnglish?'Use the last frame of the previous part with the motion reference. A 15-second choice produces approximately 15.08 seconds. Native video and audio continuation will not be used; scene settings remain unchanged.':'Использовать последний кадр предыдущей части вместе с движением. При выборе 15 секунд результат составит примерно 15,08 с. Непрерывное продолжение видео и звука не применяется; настройки части сохраняются.';fallbackButton.type='button';fallbackButton.textContent=globalThis.studioEnglish?'Create from the last frame':'Создать от последнего кадра';fallback.append(fallbackText,fallbackButton);el('movie-status').after(fallback);
  async function startMovie(boundaryFrameFallback=false){
    const s=get(); if(submittingMovie||movieJob||s.dirty)return;
    submittingMovie=true;controls(s.data,s.dirty,s.busy);
    try{
      const key='motion-video-request-'+project+'-'+index;
      const description=el('movie-description').value, prompt=el('movie-prompt').value;
      const useFullImport=!!s.data?.import && el('movie-duration').value==='';
      const duration=useFullImport ? undefined : el('movie-duration').value==='' ? +video.duration.toFixed(2) : el('movie-duration').valueAsNumber;
      if(!useFullImport && (!Number.isFinite(duration)||duration<2||duration>15))throw new Error((globalThis.studioEnglish?"Choose a video duration between 2 and 15 seconds.":"Выберите длительность видео от 2 до 15 секунд."));
      const motion_full_steps=!!el('motion-full-steps')?.checked;
      const signature=JSON.stringify([targetFields(),s.data.render.token,description,prompt,duration,boundaryFrameFallback,motion_full_steps]);
      let pending;
      try {pending=JSON.parse(sessionStorage.getItem(key));}catch{}
      if(pending?.signature!==signature)pending={signature,id:crypto.randomUUID()};
      sessionStorage.setItem(key,JSON.stringify(pending));
      const result=await request('/api/motion/action',{action:'video',project_id:project,scene_index:index,
        revision:s.data.revision,...targetFields(),preview_token:s.data.render.token,motion_full_steps,description,...(prompt.trim()?{prompt}:{}),...(duration===undefined?{}:{duration}),...(boundaryFrameFallback?{boundary_frame_fallback:true}:{}),request_id:pending.id});
      sessionStorage.removeItem(key);
      fallback.hidden=true;
      movieJob=result.job_id; await movieStatus();
    }catch(error){el('movie-status').textContent=error.message;fallback.hidden=error.code!=='motion_context_budget';if(!fallback.hidden)fallbackButton.focus();}
    finally{submittingMovie=false;await refresh();}
  }
  el('generate-movie').onclick=()=>startMovie(false);fallbackButton.onclick=()=>startMovie(true);
  return {paint,controls,loadJoints,movieStatus,savePoseAndRender,isEditing:()=>editing};
}
