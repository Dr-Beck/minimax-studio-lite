'use strict';
// Show the output clock and real previous-take connection before generation.
(() => {
  const input=$('duration'),label=input.closest('label'),modeLabel=document.createElement('label');
  modeLabel.textContent=(globalThis.studioEnglish?"How to set duration":"Как задать длительность");const mode=document.createElement('select');mode.id='duration-mode';
  mode.add(new Option((globalThis.studioEnglish?"Total video":"Всего видео"),'total'));mode.add(new Option((globalThis.studioEnglish?"Per scene":"На сцену"),'scenes'));modeLabel.append(mode);label.before(modeLabel);
  const preview=document.createElement('p');preview.id='duration-plan-preview';preview.className='muted';$('multiple-scenes').after(preview);
  const autoHint=document.createElement('p');autoHint.id='continuous-hint';autoHint.className='continuous-hint';autoHint.hidden=true;$('idea-form').querySelector('.form-footer').before(autoHint);
  const longHint=document.createElement('p');longHint.id='long-motion-duration-hint';longHint.className='muted';longHint.hidden=true;label.after(longHint);
  const durations=seconds=>{const frames=Math.round(seconds*24),count=frames<=360?1:Math.ceil(frames/336),base=Math.floor(frames/(24*count))*24;let remainder=frames-base*count;const parts=Array.from({length:count},()=>{const extra=Math.min(24,remainder);remainder-=extra;return (base+extra)/24;});return {frames,count,each:parts[0],parts};};
  const supported=()=>['standard','references','keyframes'].includes(state.project?mediaMode():state.newProjectMode||'standard');
  function values(){
    const seconds=Number(input.value);
    if(mode.value!=='total'||!supported())return {duration_mode:'scenes'};
    if((seconds>15||isKeyframes())&&!longMotion())return {duration_mode:state.project?.duration_mode||'scenes',duration:state.project?.scene_duration||8,scene_count:state.project?.scene_count||1};
    const plan=durations(seconds);return {duration_mode:'total',total_duration:seconds,duration:plan.each,scene_count:plan.count};
  }
  let selectedMode=null,totalSeconds=null,selectedMethod='guides',owner=null;
  const syncOwner=()=>{const key=state.selected||'new';if(owner!==key){owner=key;selectedMode=null;totalSeconds=null;selectedMethod='guides';try{const saved=JSON.parse(localStorage.getItem('minimax:duration-choice:'+key)||'null');if(saved){selectedMode=saved.mode;totalSeconds=saved.seconds;if(['pin','guides'].includes(saved.method))selectedMethod=saved.method;}}catch{}}};
  const persistChoice=()=>{try{localStorage.setItem('minimax:duration-choice:'+owner,JSON.stringify({mode:selectedMode,seconds:totalSeconds,method:selectedMethod}));}catch{}};
  window.studioDuration={values,update:()=>update(),continuous:()=>supported()&&mode.value==='total'&&(Number(input.value)>15||isKeyframes())&&!longMotion(),seconds:()=>Number(input.value),method:()=>{syncOwner();return selectedMethod;},adopt:(seconds,method)=>{syncOwner();selectedMode='total';totalSeconds=seconds;if(['pin','guides'].includes(method))selectedMethod=method;persistChoice();}};
  function isKeyframes(){return (state.project?mediaMode():state.newProjectMode)==='keyframes';}
  function longMotion(){return !!(state.project?(state.project.references||[]).some(a=>a.kind==='video'&&a.video_reference?.long_motion):window.studioNewMedia?.longMotionSelections?.().length);}
  mode.onchange=()=>{syncOwner();selectedMode=mode.value;if(mode.value==='total')input.value=String((state.project?.scenes||[]).reduce((sum,s)=>sum+s.duration,0)||Number(input.value));else input.value=String(state.project?.scene_duration||Math.min(14,Number(input.value)));if(mode.value==='total')totalSeconds=Number(input.value);persistChoice();remember('idea');};
  // Keep the continuation choice beside the generation action, out of collapsed
  // prompt internals. Existing accepted takes retain their recorded method.
  continuityControls.id='scene-continuity-controls';$('scene-action-dock').before(continuityControls);
  const connection=document.createElement('p');connection.id='scene-connection-summary';connection.className='seed-note';continuityControls.prepend(connection);
  const fit=document.createElement('button');fit.id='fit-continuation';fit.type='button';continuityControls.append(fit);
  fit.title=(globalThis.studioEnglish?"Keep the connection to the previous scene and set the length of the new part":"Сохранить связь с предыдущей сценой и подобрать длительность новой части");
  fit.onclick=()=>mutation(async()=>{
    const scene=sceneObject(),context=$('continuity-mode').value==='none'?22:Number($('context-frames').value);
    const seconds=Math.min(scene.duration,Math.floor((362-context)/24*100)/100);
    state.project=await api(apiPath(),'PUT',{revision:state.project.revision,scenes:[{index:state.scene,duration:seconds,continuity:$('continuity-mode').value==='none'?'extender':$('continuity-mode').value,context_frames:context}]});
    state.drafts.delete(draftKey('scene'));
  });
  const geometry=document.createElement('p');geometry.id='export-geometry-hint';geometry.className='muted';$('export-settings-hint').after(geometry);
  function update(){
    syncOwner();const p=state.project,idea=draft('idea')?.values||p||{},selected=selectedMode||idea.duration_mode||(p?'scenes':'total');
    const sceneId=sceneObject()?.id;
    const longRefs=p?(p.references||[]).filter(a=>a.kind==='video'&&a.video_reference?.long_motion&&(!(a.motion_scene_id||a.reference_scene_id)||(a.motion_scene_id||a.reference_scene_id)===sceneId)).map(a=>({name:a.name,start:a.video_reference.start,end:a.video_reference.end})):window.studioNewMedia?.longMotionSelections?.()||[];
    const long=longRefs[0];longHint.hidden=!long;
    if(long){const duration=Number((long.end-long.start).toFixed(2)).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU');const multiple=longRefs.length>1?(globalThis.studioEnglish?" When starting from a scene, the first video is used; choose another on its card.":" При запуске из сцены используется первое видео; другое можно выбрать на его карточке."):'';longHint.textContent=`${(globalThis.studioEnglish?"Long video using “":"Длинное видео по «")}${long.name}${(globalThis.studioEnglish?"”: section ":"»: участок ")}${long.start.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU')}–${long.end.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU')}${(globalThis.studioEnglish?" sec, total ≈ ":" с, итог ≈ ")}${duration}${(globalThis.studioEnglish?" sec, with continuations. The duration field applies to the standard plan.":" с, продолжениями. Поле длительности относится к обычному плану.")}${multiple}`;}

    if(document.activeElement!==mode)mode.value=supported()?selected:'scenes';mode.disabled=!supported()||state.busy;
    const total=mode.value==='total';input.max=total?'840':'15';input.step='any';
    label.firstChild.textContent=total?(long?(globalThis.studioEnglish?"Standard video duration, seconds":"Длительность обычного видео, секунд"):(globalThis.studioEnglish?"Total video duration, seconds":"Длительность всего видео, секунд")):(globalThis.studioEnglish?"Seconds per scene":"Секунд на сцену");
    if(document.activeElement!==input)input.value=String(total?(totalSeconds??idea.total_duration??idea.scene_duration??8):(idea.duration??idea.scene_duration??8));
    $('multiple-scenes').hidden=total;$('scene-number').disabled=total;
    if(total){const plan=durations(Number(input.value));$('scene-number').value=String(plan.count);const parts=plan.parts.length<=6?plan.parts.map(s=>s.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU',{maximumFractionDigits:2})).join(' + '):`${(globalThis.studioEnglish?"about ":"примерно по ")}${plan.each.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU',{maximumFractionDigits:2})}`;preview.textContent=`${long?(globalThis.studioEnglish?"Standard plan":"Обычный план"):(globalThis.studioEnglish?"Total":"Итог")}: ${Number(input.value).toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU')}${(globalThis.studioEnglish?" sec · scenes: ":" с · сцен: ")}${plan.count} (${parts}${(globalThis.studioEnglish?" sec). Transition context is calculated in addition to the new part and removed from takes; it does not increase the final duration.":" с). Контекст переходов рассчитывается сверх новой части и удаляется из дублей; итоговая длительность не увеличивается.")}`;}
    else preview.textContent=(globalThis.studioEnglish?"Set the number and duration of scenes manually. The connection to the previous take can be configured in each scene.":"Количество сцен и длительность каждой задаются вручную. Связь с предыдущим дублем можно настроить в каждой сцене.");
    const auto=total&&(Number(input.value)>15||isKeyframes())&&!long;autoHint.hidden=!auto;const seconds=Number(input.value),count=durations(seconds).count,word=count%10===1&&count%100!==11?(globalThis.studioEnglish?"part":"часть"):[2,3,4].includes(count%10)&&![12,13,14].includes(count%100)?(globalThis.studioEnglish?"parts":"части"):(globalThis.studioEnglish?"parts":"частей");autoHint.textContent=count>1?`${seconds.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU')}${(globalThis.studioEnglish?" sec · ":" с · ")}${count} ${word}${(globalThis.studioEnglish?". Studio will continue motion and sound from 22 frames and assemble the film. Keep Studio open.":". Studio сама продолжит движение и звук по 22 кадрам и соберёт фильм. Оставьте Studio открытой.")}`:`${seconds.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU')}${(globalThis.studioEnglish?" sec · 1 part. The video will be created automatically. Keep Studio open.":" с · 1 часть. Видео создастся автоматически. Оставьте Studio открытой.")}`;
    const manual=$('manual-scene-setup');if(manual){manual.hidden=!auto;manual.disabled=state.busy||!state.online;}
    if(auto)$('idea-form').querySelector('[type=submit]').textContent=(globalThis.studioEnglish?"Create video":"Создать видео");
    const scene=sceneObject(),method=$('continuity-mode').value,context=Number($('context-frames').value),previousScene=p?.scenes?.[state.scene-1],previous=previousScene?.accepted_take_id,available=previousScene?.takes?.some(t=>t.status==='completed'&&!t.stale);
    continuityControls.hidden=state.tab!=='scenes'||mediaMode()!=='standard'||!state.scene;
    connection.textContent=method==='none'?(globalThis.studioEnglish?"Next take: separate scene. Frames and audio from the previous take are not passed on; a reference photo does not link motion.":"Следующий дубль: отдельная сцена. Кадры и звук предыдущего дубля не передаются; фото-референс не связывает движение."):`${(globalThis.studioEnglish?"Next take: ":"Следующий дубль: ")}${method==='extender'?(globalThis.studioEnglish?"motion and audio continuation":"продолжение движения и звука"):method==='guide'?(globalThis.studioEnglish?"visual connection using frames":"визуальная связь по кадрам"):(globalThis.studioEnglish?"fixed beginning":"закреплённое начало")} · ${context}${(globalThis.studioEnglish?" context frames · ":" кадров контекста · ")}${previous?(globalThis.studioEnglish?"source: accepted take of scene ":"источник — принятый дубль сцены ")+state.scene:available?(globalThis.studioEnglish?"source: completed take of the previous scene without acceptance":"источник — готовый дубль предыдущей сцены без принятия"):(globalThis.studioEnglish?"a completed take of the previous scene is required":"нужен готовый дубль предыдущей сцены")}.`;
    const tooLong=scene&&Math.ceil((Math.ceil(scene.duration*24)+context-5)/17)*17+5>362;
    fit.hidden=!scene||!(method==='none'||tooLong);fit.disabled=state.busy;
    const target=Math.min(scene?.duration||14,Math.floor((362-(method==='none'?22:context))/24*100)/100);
    fit.textContent=(method==='none'?(globalThis.studioEnglish?"Continue previous scene":"Продолжить предыдущую сцену"):(globalThis.studioEnglish?"Keep connection":"Сохранить связь"))+`${(globalThis.studioEnglish?" · new part ":" · новая часть ")}${target.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU')}${(globalThis.studioEnglish?" sec":" с")}`;
    $('context-budget').hidden=method==='none'||!tooLong;
    const accepted=(p?.scenes||[]).map(s=>s.takes?.find(t=>t.id===s.accepted_take_id)).filter(Boolean),sizes=accepted.map(t=>t.composite||t.metadata||t.config).filter(x=>x?.width&&x?.height);
    const largest=sizes.reduce((a,b)=>!a||b.width*b.height>a.width*a.height?b:a,null);
    geometry.textContent=largest?`${(globalThis.studioEnglish?"Assembly: ":"Сборка: ")}${2*Math.ceil(largest.width/2)} × ${2*Math.ceil(largest.height/2)}${(globalThis.studioEnglish?" pixels based on the largest accepted take. Other sizes are fitted without cropping, with padding if necessary. Sources are preserved.":" пикселей по самому крупному принятому дублю. Другие размеры приводятся к этому формату без обрезки, при необходимости с полями. Исходники сохранены.")}`:(globalThis.studioEnglish?"Assembly size is determined by accepted takes. The resolution setting applies to future generations.":"Размер сборки определяется по принятым дублям. Разрешение в параметрах применяется к следующим генерациям.");
  }
  const old=window.studioUX.update;window.studioUX.update=()=>{old();update();};
  input.addEventListener('input',e=>{e.stopPropagation();if(mode.value==='total')totalSeconds=Number(input.value);persistChoice();remember('idea');});$('continuity-mode').addEventListener('change',update);$('context-frames').addEventListener('change',update);
  update();
})();
