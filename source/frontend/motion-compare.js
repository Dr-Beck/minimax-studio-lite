'use strict';
// The comparison uses only the reference attached to this exact generated take.
function createMotionComparison({reference,take,play,pause,seek,time,status,section,unavailable,standalone=null,onStart=()=>{}}) {
  let sourceKey='',wanted=false,buffering=false,starting=false,limit=0,epoch=0,pendingTime=null,pendingStandaloneTime=null,standaloneWasHidden=false,comparisonOpen=false;
  const container=section.closest?.('.motion-comparison');
  reference.muted=true;reference.volume=0;
  standalone?.addEventListener('loadedmetadata',()=>{if(pendingStandaloneTime===null||!Number.isFinite(standalone.duration)||standalone.duration<=0)return;standalone.currentTime=Math.max(0,Math.min(standalone.duration,pendingStandaloneTime));pendingStandaloneTime=null;});
  const safe=raw=>{try{const u=new URL(raw,location.origin);return u.origin===location.origin&&/^\/(api|media)\//.test(u.pathname)?u.href:'';}catch{return '';}};
  function pauseBoth(){reference.pause();take.pause();}
  function stop(message){wanted=false;buffering=false;epoch++;pauseBoth();if(message)status.textContent=message;}
  function position(seconds){if(!limit)return;const target=Math.max(0,Math.min(limit,seconds));if(Math.abs(reference.currentTime-target)>.005)reference.currentTime=target;if(Math.abs(take.currentTime-target)>.005)take.currentTime=target;seek.value=target;time.textContent=target.toFixed(2)+(globalThis.studioEnglish?" s":" с");}
  function ready(){
    const a=reference.duration,b=take.duration;
    limit=Number.isFinite(a)&&a>0&&Number.isFinite(b)&&b>0?Math.min(a,b):0;
    play.disabled=!limit;pause.disabled=!limit;seek.disabled=!limit;seek.max=limit||0;
    if(limit&&pendingTime!==null){const value=pendingTime;pendingTime=null;position(value);}
    if(limit&&!buffering)status.textContent=`${(globalThis.studioEnglish?"Common section: ":"Общий участок: ")}${limit.toFixed(2)}${(globalThis.studioEnglish?" s. Preview: ":" с. Макет: ")}${a.toFixed(2)}${(globalThis.studioEnglish?" s · take: ":" с · дубль: ")}${b.toFixed(2)}${(globalThis.studioEnglish?" s.":" с.")}`;
  }
  async function start(){
    if(!wanted||starting||!limit)return;starting=true;const attempt=++epoch;
    try{await Promise.all([reference.play(),take.play()]);}
    catch(error){if(attempt===epoch&&wanted&&!buffering)stop((globalThis.studioEnglish?"Could not start playback: ":"Не удалось начать воспроизведение: ")+error.message);}
    finally{starting=false;if(wanted&&buffering&&reference.readyState>=3&&take.readyState>=3){buffering=false;queueMicrotask(start);}}
  }
  for(const video of [reference,take]){
    video.addEventListener('loadedmetadata',ready);
    video.addEventListener('error',()=>{stop((globalThis.studioEnglish?"Could not load the video for comparison.":"Не удалось загрузить видео для сравнения."));play.disabled=true;seek.disabled=true;});
    video.addEventListener('waiting',()=>{if(wanted){buffering=true;epoch++;pauseBoth();status.textContent=(globalThis.studioEnglish?"Loading videos for synchronized playback…":"Загружаем видео для совместного просмотра…");}});
    video.addEventListener('canplay',()=>{if(wanted&&buffering&&reference.readyState>=3&&take.readyState>=3){buffering=false;position(take.currentTime);ready();start();}else if(!wanted)ready();});
    video.addEventListener('seeked',()=>{if(!wanted)ready();});
    video.addEventListener('ended',()=>{stop();position(limit);});
  }
  take.addEventListener('timeupdate',()=>{if(!wanted||buffering||!limit)return;if(take.currentTime>=limit-.015){stop();position(limit);return;}if(Math.abs(reference.currentTime-take.currentTime)>.12)reference.currentTime=take.currentTime;seek.value=take.currentTime;time.textContent=take.currentTime.toFixed(2)+(globalThis.studioEnglish?" s":" с");});
  play.onclick=()=>{if(!limit)return;if(Number(seek.value)>=limit-.015)position(0);else position(Number(seek.value)||0);onStart();wanted=true;buffering=false;return start();};
  pause.onclick=()=>stop();seek.oninput=()=>{stop();position(Number(seek.value));};
  function showComparison(){
    if(!comparisonOpen){comparisonOpen=true;standaloneWasHidden=!!standalone?.hidden;pendingTime=Number.isFinite(standalone?.currentTime)?standalone.currentTime:0;}
    if(standalone){standalone.pause();standalone.hidden=true;}
    container?.classList.add('is-comparing');
    if(limit&&pendingTime!==null){const value=pendingTime;pendingTime=null;position(value);}
  }
  function closeComparison(){
    if(!comparisonOpen)return;
    const at=Number.isFinite(take.currentTime)?take.currentTime:Number(seek.value)||0;
    stop();comparisonOpen=false;pendingTime=null;container?.classList.remove('is-comparing');
    if(standalone){if(Number.isFinite(standalone.duration)&&standalone.duration>0){standalone.currentTime=Math.max(0,Math.min(standalone.duration,at));pendingStandaloneTime=null;}else pendingStandaloneTime=at;standalone.hidden=standaloneWasHidden;}
  }
  section.addEventListener('toggle',()=>{if(section.open&&!section.hidden)showComparison();else closeComparison();});
  function setTake(item){
    const a=safe(item?.motion_reference_url),b=safe(item?.video_url),key=a+'|'+b;
    if(!a||!b){closeComparison();stop();sourceKey='';section.open=false;section.hidden=true;unavailable.hidden=!b;unavailable.textContent=b?(globalThis.studioEnglish?"The exact preview for this take was not found; comparison is unavailable.":"Для этого дубля точный макет не найден, сравнение недоступно."):'';reference.removeAttribute('src');take.removeAttribute('src');return;}
    unavailable.hidden=true;section.hidden=false;if(key===sourceKey){if(section.open&&standalone)standalone.hidden=true;return;}const resume=section.open?(Number(seek.value)||0):0;if(!section.open)pendingStandaloneTime=null;stop();if(section.open&&standalone){standalone.pause();standalone.hidden=true;}sourceKey=key;limit=0;pendingTime=section.open?resume:null;seek.value=resume;play.disabled=true;pause.disabled=true;seek.disabled=true;status.textContent=(globalThis.studioEnglish?"Loading preview and take…":"Загружаем макет и дубль…");reference.src=a;take.src=b;reference.load();take.load();
  }
  return {setTake,stop};
}

// Recover the latest available take even when job history has been pruned.
function selectMotionMovie(state,index,displayed,tracked) {
  const jobs=state.jobs||[],job=tracked?jobs.find(j=>j.id===tracked):[...jobs].reverse().find(j=>j.motion_preview_token&&j.scene_index===index);
  const rows=(state.scenes?.[index]?.takes||[]).filter(t=>t.status==='completed'&&t.video_url);
  const fresh=tracked&&job?.status==='completed'?rows.find(t=>t.id===job.take_id):null;
  const current=rows.find(t=>t.id===displayed);
  const jobTake=job?.status==='completed'?rows.find(t=>t.id===job.take_id):null;
  const fallback=[...rows].reverse().find(t=>t.motion_reference_url)||rows.at(-1);
  return {job,rows,chosen:fresh||current||jobTake||fallback};
}

// Echoed asynchronous media events are idempotent: correct only mismatches.
function linkMotionPreviews(main,side,notify) {
  for(const [source,other] of [[main,side],[side,main]]){
    source.addEventListener('play',()=>{if(!other.src||other.readyState<1||!other.paused)return;if(Math.abs(other.currentTime-source.currentTime)>.08)other.currentTime=Math.min(source.currentTime,other.duration||source.currentTime);const task=other.play();if(task?.catch)task.catch(()=>{if(!source.paused)source.pause();notify((globalThis.studioEnglish?"The second view is not ready yet.":"Второй ракурс ещё не готов к просмотру."));});});
    source.addEventListener('pause',()=>{if(!other.paused)other.pause();});
    source.addEventListener('seeked',()=>{if(other.readyState<1)return;const target=Math.min(source.currentTime,other.duration||source.currentTime);if(Math.abs(other.currentTime-target)>.08)other.currentTime=target;});
    source.addEventListener('timeupdate',()=>{if(source.paused||other.paused)return;const target=Math.min(source.currentTime,other.duration||source.currentTime);if(Math.abs(target-other.currentTime)>.12)other.currentTime=target;});
    source.addEventListener('waiting',()=>{if(!source.paused){source.pause();other.pause();notify((globalThis.studioEnglish?"Views are loading. Click play again.":"Ракурсы загружаются. Нажмите воспроизведение ещё раз."));}});
    source.addEventListener('ended',()=>{if(!other.paused)other.pause();});
  }
}
