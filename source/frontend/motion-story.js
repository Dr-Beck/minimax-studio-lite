'use strict';
function installMotionStory({get,action,request,project,index,refresh,say,sceneTarget=false}){
 const $=id=>document.getElementById(id);let timer,filmTimer,local=false,actionsDirty=false,shownStory='',requestId,previewReady=false,initialPlanOpened=false,films=[],selectedFilm=null,pendingFilm=null,lastData=null,initialized=false,submitPending=false,filmSending=false,filmRunning=false,pendingSubmit=null,failedAttempt=false,filmPollVersion=0,recoveredEditKey='';
 let expertStoryState;
 $('manual-story-plan').onclick=()=>{$('story-plan').open=true;$('story-plan').scrollIntoView({behavior:'smooth',block:'start'});$('story-update').focus({preventScroll:true});};
 const fullSteps=document.createElement('input');
 fullSteps.type='checkbox';fullSteps.id='motion-full-steps';
 const mode=document.createElement('label'), hint=document.createElement('p');
 mode.className='motion-full-steps';hint.id='motion-full-help';
 fullSteps.setAttribute('aria-describedby',hint.id);
 mode.append(fullSteps,globalThis.studioEnglish?'20 steps without Turbo LoRA':'Без Turbo LoRA · 20 шагов');
 hint.textContent=globalThis.studioEnglish
   ?'Try standard sampling (slower) if flips or other complex moves repeat or look distorted. Leave unchecked to use the current settings.'
   :'Если сальто, кувырки или другие сложные движения повторяются или искажаются, попробуйте обычный режим. Он медленнее. Без галочки сохраняются текущие настройки.';
 $('story-video').before(mode,hint);
 fullSteps.onchange=()=>{requestId=null;};
 const timeline=createStoryTimeline($('story-timeline'),$('story-selected'),{onChange:()=>{actionsDirty=true;sync();$('story-status').textContent=(globalThis.studioEnglish?"The timeline has changes. Click “Update preview”.":"Есть изменения дорожки. Нажмите «Обновить макет».");},onSeek:time=>{const video=$('main-video');if(video.readyState){video.pause();video.currentTime=Math.min(time,video.duration||time);}},onPlay:(start,end)=>{const video=$('main-video');if(!video.readyState)return;$('trim-start').value=start;$('trim-end').value=Math.min(end,video.duration);$('play-range').click();}});
 const titleOverlay=document.createElement('div');titleOverlay.className='story-title-overlay';titleOverlay.hidden=true;titleOverlay.setAttribute('aria-live','off');
 $('main-video').parentElement.append(titleOverlay);
 function paintTitles(){const video=$('main-video'),titles=lastData?.scene?.mode==='free'&&lastData?.render?.status==='completed'?(lastData?.story?.titles||[]):[],at=video.currentTime;const text=titles.filter(t=>at>=t.start&&at<t.end).map(t=>t.text).join('\n');titleOverlay.textContent=text;titleOverlay.hidden=!text;}
 for(const event of ['loadedmetadata','timeupdate','seeking','seeked'])$('main-video').addEventListener(event,()=>{paintTitles();timeline.setTime?.($('main-video').currentTime);});
 const comparison=createMotionComparison({reference:$('story-compare-reference'),take:$('story-compare-take'),play:$('story-compare-play'),pause:$('story-compare-pause'),seek:$('story-compare-seek'),time:$('story-compare-time'),status:$('story-compare-status'),section:$('story-compare'),unavailable:$('story-compare-unavailable'),standalone:$('story-result'),onStart:()=>$('story-result').pause()});
 $('story-result').addEventListener('play',()=>comparison.stop());
 for(const id of ['story-brief','story-duration','story-instruction'])$(id).addEventListener('input',()=>{local=true;sync();});
 for(const eventName of ['pointerdown','keydown','wheel','touchstart','input'])document.addEventListener?.(eventName,event=>{if(pendingSubmit?.accepted&&!['story-create','story-revise'].includes(event.target?.id))pendingSubmit.userMoved=true;});
 function inputsChanged(){const story=lastData?.story;if(!story)return false;const duration=$('story-duration').valueAsNumber;return $('story-brief').value.trim()!==String(story.brief||'').trim()||!Number.isFinite(duration)||Math.abs(duration-story.duration)>1e-6||!!$('story-instruction').value.trim();}
 function sync(){const st=lastData?.story_status?.status,running=['planning','planning_edit','generating'].includes(st);const failed=['failed','conflict','interrupted'].includes(st);previewReady=!!lastData?.story&&lastData?.render?.status==='completed'&&!running&&!failed&&!failedAttempt&&!actionsDirty&&!submitPending&&!inputsChanged()&&!get().dirty&&!get().busy;const manual=!lastData?.story||!!lastData?.import;const lock=sceneTarget?($('generate-movie').disabled||(!manual&&!previewReady)):manual?$('generate-movie').disabled:filmRunning||filmSending||!previewReady; fullSteps.disabled=filmRunning||filmSending; $('story-video').disabled=lock;$('story-resume').disabled=filmRunning||filmSending||!previewReady;$('story-video-hint').textContent=filmRunning||filmSending?(globalThis.studioEnglish?"Creating video…":"Создаём видео…"):running||lastData?.generation?.status==='running'?(globalThis.studioEnglish?"Preparing preview…":"Готовим макет…"):lock?(globalThis.studioEnglish?"First create or update the preview.":"Сначала создайте или обновите макет."):'';$('story-create').disabled=!lastData||running||submitPending;$('story-revise').disabled=running||submitPending;$('story-update').disabled=running||submitPending;}
 if(sceneTarget)$('story-video').textContent=(globalThis.studioEnglish?'Create new take of part ':'Создать новый дубль части ')+(index+1);
 function status(data){
   lastData=data;paintTitles();const free=data?.scene?.mode==='free';$('story-controls').hidden=!free;$('manual-motion').hidden=!free;
   const story=free?data?.story:null,hasStory=!!story?.actions?.length;
   $('manual-story-plan').hidden=!hasStory;
   if(expertStoryState!==hasStory){$('motion-expert').open=!hasStory;expertStoryState=hasStory;}
   const st=free?(data?.story_status||{}):{},running=['planning','planning_edit','generating'].includes(st.status);
   if(pendingSubmit?.accepted&&st.status==='completed'&&story?.brief===pendingSubmit.brief&&Math.abs(story.duration-pendingSubmit.duration)<.034){const same=$('story-brief').value.trim()===pendingSubmit.brief&&$('story-duration').valueAsNumber===pendingSubmit.duration&&$('story-instruction').value.trim()===pendingSubmit.instruction;if(same){$('story-instruction').value='';$('story-duration').value=story.duration;local=false;if(!pendingSubmit.userMoved){const video=$('main-video');video.focus?.({preventScroll:true});video.scrollIntoView?.({block:'nearest',behavior:'smooth'});}}failedAttempt=false;pendingSubmit=null;}else if(pendingSubmit?.accepted&&['failed','conflict','interrupted'].includes(st.status)){failedAttempt=true;pendingSubmit=null;}
   if(free&&!initialized&&!local){const failed=['failed','conflict','interrupted'].includes(st.status)&&st.operation!=='story_edit';const saved=failed?(data?.story_draft||story):(story||data?.story_draft);if(saved){if(saved.brief!=null)$('story-brief').value=saved.brief;if(saved.duration!=null)$('story-duration').value=(failed&&saved.requested_duration!=null)?saved.requested_duration:saved.duration;$('story-instruction').value=failed?(saved.instruction||''):'';initialized=true;}}
   const editDraft=data?.story_edit_draft;
   const recovered=st.operation==='story_edit'&&['failed','interrupted'].includes(st.status)&&Array.isArray(editDraft)&&Array.isArray(story?.actions)&&editDraft.length===story.actions.length&&editDraft.length>0&&editDraft.every((a,i)=>typeof a.description==='string'&&Number.isFinite(a.start)&&Number.isFinite(a.end)&&a.end>a.start&&Math.abs(a.start-(i?editDraft[i-1].end:0))<1e-5)&&Math.abs(editDraft.at(-1).end-story.duration)<1e-5;
   if(recovered&&!actionsDirty){const key=JSON.stringify([st.token,editDraft]);if(key!==recoveredEditKey){timeline.set(editDraft);recoveredEditKey=key;actionsDirty=true;}}
   sync();
   $('story-plan').hidden=!story?.actions?.length;if(story?.actions?.length&&!initialPlanOpened){$('story-plan').open=true;initialPlanOpened=true;}$('story-revision').hidden=!free||!story;
   const requested=data?.story_draft?.requested_duration,actual=data?.story_draft?.duration;
   const rounded=Number.isFinite(requested)&&Number.isFinite(actual)&&Math.abs(requested-actual)>1e-6?`${(globalThis.studioEnglish?"Duration rounded to a frame: ":"Длительность округлена до кадра: ")}${requested} → ${actual.toFixed(3)}${(globalThis.studioEnglish?" s.":" с.")}`:'';
   $('story-status').textContent=recovered&&actionsDirty&&!running?((st.error||(globalThis.studioEnglish?"Edit was interrupted.":"Правка была прервана."))+(globalThis.studioEnglish?" Action draft restored. Click “Update preview”.":" Черновик действий восстановлен. Нажмите «Обновить макет».")):actionsDirty&&!running?(globalThis.studioEnglish?"The timeline has changes. Click “Update preview”.":"Есть изменения дорожки. Нажмите «Обновить макет»."):running?(st.status==='planning'?(st.attempt>=2?(globalThis.studioEnglish?"The writer is correcting the plan after review…":"Сценарист исправляет план после проверки…"):(globalThis.studioEnglish?"The writer is preparing the plan…":"Сценарист готовит план…")):st.status==='planning_edit'?(globalThis.studioEnglish?"The writer is refining actions…":"Сценарист уточняет действия…"):(globalThis.studioEnglish?"Kimodo is creating the preview…":"Kimodo создаёт макет…")):(st.status==='failed'||st.status==='conflict'?(st.error||st.message||(globalThis.studioEnglish?"Could not prepare the preview. Check the description and try again.":"Не удалось подготовить макет. Проверьте описание и повторите.")):rounded);
   $('story-mapping-notice').textContent=story?.mapping_notice||'';$('story-mapping-notice').hidden=!story?.mapping_notice;
   if(story?.actions?.length){const signature=JSON.stringify(story.actions);if(signature!==shownStory&&!actionsDirty){timeline.set(story.actions);shownStory=signature;}}
   const titles=$('story-titles');titles.replaceChildren();if(story?.titles?.length){const heading=document.createElement('strong');heading.textContent=(globalThis.studioEnglish?"Captions":"Титры");titles.append(heading);for(const title of story.titles){const p=document.createElement('p');p.textContent=`${title.start.toFixed(1)}–${title.end.toFixed(1)}${(globalThis.studioEnglish?" s · ":" с · ")}${title.text}`;titles.append(p);}}
   $('movie').hidden=!!(free&&story&&!sceneTarget);$('story-film').hidden=!(free&&story&&!sceneTarget);$('story-comparison-holder').hidden=!(free&&story&&!sceneTarget);$('manual-comparison-holder').hidden=!!(free&&story&&!sceneTarget);if(sceneTarget)$('story-resume').hidden=true;
   if(running){clearTimeout(timer);timer=setTimeout(refresh,1500);}else if(story&&!sceneTarget)pollFilm();
 }
 async function create(instruction=''){
   if(submitPending)return;const brief=$('story-brief').value.trim(),duration=$('story-duration').valueAsNumber;
   if(!brief||!Number.isFinite(duration)||duration<2){say((globalThis.studioEnglish?"Describe the video and set its duration.":"Опишите видео и укажите длительность."),true);return;}
   submitPending=true;sync();try{if(actionsDirty && !await saveActions())return;
     local=true;pendingSubmit={brief,duration,instruction,accepted:false};const accepted=await action('story_preview',{brief,duration,...(instruction?{instruction}:{})});if(!accepted){failedAttempt=true;pendingSubmit=null;}else{pendingSubmit.accepted=true;status(accepted);}
   }catch(error){failedAttempt=true;pendingSubmit=null;say(error.message,true);}finally{submitPending=false;sync();}
 }
 $('story-create').onclick=()=>create($('story-instruction').value.trim());$('story-revise').onclick=()=>{const instruction=$('story-instruction').value.trim();if(!instruction){say((globalThis.studioEnglish?"Describe what to change.":"Напишите, что изменить."),true);return;}create(instruction);};
 async function saveActions(){
   const actions=timeline.get();if(!actions.length||actions.some(a=>!a.description?.trim())){say((globalThis.studioEnglish?"Fill in a description for each action.":"Заполните описание каждого действия."),true);return null;}
   let saved=await action('story_edit',{actions:actions.map(({start,end,description})=>({start,end,description}))});if(!saved)return null;
   while(saved.story_status?.status==='planning_edit'){
     await new Promise(resolve=>setTimeout(resolve,1500));
     saved=await request('/api/motion?project_id='+encodeURIComponent(project)+'&scene_index='+index);
   }
   if(['failed','conflict'].includes(saved.story_status?.status)){say(saved.story_status.error||saved.story_status.message||(globalThis.studioEnglish?"Could not save action changes.":"Не удалось сохранить правки действий."),true);return null;}
   actionsDirty=false;shownStory='';await refresh();return saved;
 }
 $('story-update').onclick=async()=>{
   $('story-update').disabled=true;
   try{if(!actionsDirty && lastData?.render?.status==='stale'){await action('render');return;}const saved=await saveActions();if(saved)await action('generate',{segments:saved.scene.segments,prop:saved.scene.prop});}
   catch(error){say(error.message,true);}finally{$('story-update').disabled=false;}
 };

 function showFilm(film){
   if(!film?.output_url)return;selectedFilm=film.job_id;$('story-film-choice').value=film.job_id;
   const video=$('story-result');if(video.getAttribute('src')!==film.output_url)video.src=film.output_url;
   video.hidden=false;$('motion-generate-panel').hidden=false;comparison.setTake({video_url:film.output_url,motion_reference_url:film.reference_url});
 }
 $('story-film-choice').onchange=()=>{pendingFilm=null;showFilm(films.find(f=>f.job_id===$('story-film-choice').value));};
 async function pollFilm(){
   clearTimeout(filmTimer);const pollVersion=++filmPollVersion;try{const film=await request('/api/motion/film?project_id='+encodeURIComponent(project)+'&scene_index='+index);if(pollVersion!==filmPollVersion)return;const running=['running','queued','preparing','rendering','cancelling'].includes(film.status);
     filmRunning=running;$('story-resume').hidden=!['failed','interrupted','cancelled'].includes(film.status);sync();$('story-film-status').textContent=[(globalThis.studioMessage?.(film.error||film.message)??(film.error||film.message))||({queued:(globalThis.studioEnglish?"Preparing video…":"Готовим видео…"),running:(globalThis.studioEnglish?"Creating video…":"Создаём видео…"),preparing:(globalThis.studioEnglish?"Preparing video…":"Готовим видео…"),rendering:(globalThis.studioEnglish?"Creating video…":"Создаём видео…"),completed:(globalThis.studioEnglish?"Video ready.":"Видео готово.")}[film.status]||''),film.prompt_map_warning||'',film.endpoint_warning||''].filter(Boolean).join(' ');
     films=(film.history||[]).filter(f=>f.status==='completed'&&f.output_url);
     if(film.status==='completed'&&film.output_url&&!films.some(f=>f.job_id===film.job_id))films.push(film);
     const select=$('story-film-choice'),signature=films.map(f=>f.job_id).join('|');
     if(select.dataset.signature!==signature){select.replaceChildren();films.forEach((f,i)=>{const option=document.createElement('option');option.value=f.job_id;option.textContent=(globalThis.studioEnglish?"Video ":"Видео ")+(i+1);select.append(option);});select.dataset.signature=signature;}
     $('story-film-choice-label').hidden=films.length<2;
     const fresh=film.status==='completed'&&pendingFilm===film.job_id?film:null;
     const chosen=fresh||films.find(f=>f.job_id===selectedFilm)||films.at(-1);
     if(chosen)showFilm(chosen);if(fresh)pendingFilm=null;
     if(running)filmTimer=setTimeout(pollFilm,2000);
   }catch(error){$('story-film-status').textContent=globalThis.studioMessage?.(error.message)??error.message;}
 }
 async function startFilm(resume){const data=get().data;sync();if(!data||!previewReady||filmRunning||filmSending)return;filmSending=true;sync();try{requestId=requestId||crypto.randomUUID();const started=await request('/api/motion/action',{action:'story_video',project_id:project,scene_index:index,revision:data.revision,request_id:requestId,approved:true,...(resume?{resume:true}:{motion_full_steps:fullSteps.checked})});pendingFilm=started.job_id||null;requestId=null;await pollFilm();}catch(error){$('story-film-status').textContent=globalThis.studioMessage?.(error.message)??error.message;}finally{filmSending=false;sync();}}
 $('story-video').onclick=async()=>{if(!sceneTarget&&lastData?.story&&!lastData?.import)return startFilm(false);if($('generate-movie').disabled)return;$('story-video').disabled=true;$('story-video-hint').textContent=(globalThis.studioEnglish?"Creating video…":"Создаём видео…");try{await $('generate-movie').onclick();}finally{sync();}};$('story-resume').onclick=()=>startFilm(true);

 return {status,sync};
}
