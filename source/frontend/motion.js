'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const query = new URLSearchParams(location.search);
  const project = query.get('project_id'), index = Number(query.get('scene_index'));
  const sceneTarget = query.get('from')==='scene';
  if(sceneTarget){document.querySelector('#movie h2').textContent=globalThis.studioEnglish?'New take settings':'Параметры нового дубля';$('movie-duration').closest('label').firstChild.textContent=globalThis.studioEnglish?'Take duration, s':'Длительность дубля, с';$('movie-description').closest('label').firstChild.textContent=globalThis.studioEnglish?'Appearance and setting (MiniMax)':'Внешность и обстановка (MiniMax)';document.querySelector('label[for="story-duration"]').textContent=globalThis.studioEnglish?'Motion duration, s':'Длительность движения, с';document.querySelector('label[for="story-brief"]').textContent=globalThis.studioEnglish?'Character movement (Kimodo)':'Движение персонажа (Kimodo)';const imports=document.querySelector('.motion-import-actions'),details=document.createElement('details'),summary=document.createElement('summary');summary.textContent=globalThis.studioEnglish?'Import existing motion':'Импортировать готовое движение';details.append(summary);imports.before(details);details.append(imports);}
  const requestedScene = query.get('scene_id'), requestedTake = query.get('take_id');
  const linked = !!project && query.has('scene_index') && Number.isInteger(index) && index>=0;
  $('motion-start').hidden=linked; $('motion-editor').hidden=!linked; $('motion-home').hidden=!linked; $('back').hidden=!linked || query.get('from')==='hub';
  const back = new URL('/', location.origin); if (project) back.searchParams.set('project', project); if(Number.isInteger(index) && index>=0)back.searchParams.set('scene',String(index)); if(requestedTake)back.searchParams.set('take',requestedTake); $('back').href = back.href;
  let data, draft, dirty = false, busy = false, selected = 0, pollTimer, editRevision, pendingMerge, workingAction;
  let boundTarget;
  const clone = value => JSON.parse(JSON.stringify(value));
  const say = (message, error = false) => { $('status').textContent = globalThis.studioMessage?.(message)??message; $('status').dataset.error = String(error); };
  async function request(path, body) {
    const response = await fetch(path, body ? {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)} : {cache:'no-store'});
    const result = await response.json(); if (!response.ok) {const error=new Error(result.error || `${(globalThis.studioEnglish?"Server error ":"Ошибка сервера ")}${response.status}`);error.status=response.status;error.code=result.code;error.details=result;throw error;} return result;
  }
  const targetFields = () => boundTarget ? {scene_id:boundTarget.scene_id, take_id:boundTarget.take_id, parent_take_id:boundTarget.parent_take_id} : {};
  const base = () => ({project_id:project, scene_index:index, revision:dirty ? editRevision : data.revision, ...targetFields()});
  const motionUrl = () => `/api/motion?project_id=${encodeURIComponent(project)}&scene_index=${index}`+(requestedTake?'&take_id='+encodeURIComponent(requestedTake):'');
  let updateBoundary=()=>{}, parentCameraButton, boundaryAnalyze;
  const boundaryStatus=document.createElement('p');boundaryStatus.setAttribute('role','status');boundaryStatus.hidden=true;
  if(linked){
    const panel=document.createElement('section'),heading=document.createElement('h2'),details=document.createElement('details'),summary=document.createElement('summary'),list=document.createElement('ul'),edit=document.createElement('a'),note=document.createElement('p');
    panel.className='motion-panel';panel.id='motion-scene-context';heading.textContent=(globalThis.studioEnglish?'Selected part':'Выбранная часть');
    summary.textContent=(globalThis.studioEnglish?'Materials and settings':'Материалы и настройки');edit.href=back.href;edit.textContent=(globalThis.studioEnglish?'Other materials in Video':'Другие материалы в «Видео»');
    note.textContent=(globalThis.studioEnglish?'The motion preview shows a mannequin. The finished video uses the scene’s materials and settings.':'Предпросмотр показывает манекен. Для готового видео используются материалы и настройки части.');
    details.append(summary,list,edit);panel.append(heading,note,details);$('motion-editor').prepend(panel);
    window.installMotionMaterials?.({host:details,project,index,sceneId:requestedScene,request,refresh,get:()=>({dirty,busy})});
    const boundary=document.createElement('section'),boundaryTitle=document.createElement('h2'),boundaryNote=document.createElement('p'),views=document.createElement('div'),buttons=document.createElement('div');
    boundary.className='motion-panel';boundary.hidden=true;boundaryTitle.textContent=globalThis.studioEnglish?'Compare the transition':'Сравнить стык';views.className='previews';buttons.className='actions';
    boundaryNote.textContent=globalThis.studioEnglish?'Compare the end of the previous part with the beginning of the motion preview. Adjust pose and camera if needed.':'Сравните конец предыдущей части с началом движения. При необходимости поправьте позу и камеру.';
    const makeView=(caption,end)=>{const figure=document.createElement('figure'),label=document.createElement('figcaption'),video=document.createElement('video');label.textContent=caption;video.controls=true;video.muted=true;video.playsInline=true;video.preload='metadata';video.addEventListener('loadedmetadata',()=>{if(Number.isFinite(video.duration))video.currentTime=end?Math.max(0,video.duration-1/24):0;});figure.append(label,video);views.append(figure);return video;};
    const parentVideo=makeView(globalThis.studioEnglish?'End of previous part':'Конец предыдущей части',true),previewVideo=makeView(globalThis.studioEnglish?'Start of motion preview':'Начало предпросмотра движения',false);
    const parentStage=document.createElement('div'),landmarksCanvas=document.createElement('canvas'),observationNote=document.createElement('p');parentStage.className='boundary-observation-stage';landmarksCanvas.setAttribute('aria-hidden','true');observationNote.setAttribute('role','status');parentVideo.before(parentStage);parentStage.append(parentVideo,landmarksCanvas);
    let observation;
    function drawObservation(){const ctx=landmarksCanvas.getContext('2d'),rect=parentVideo.getBoundingClientRect();landmarksCanvas.width=Math.max(1,Math.round(rect.width));landmarksCanvas.height=Math.max(1,Math.round(rect.height));ctx.clearRect(0,0,landmarksCanvas.width,landmarksCanvas.height);const sample=observation?.status==='ok'?observation.samples?.at(-1):null;if(!sample||!parentVideo.videoWidth||Math.abs((parentVideo.currentTime||0)-sample.time)>.15)return;const scale=Math.min(rect.width/parentVideo.videoWidth,rect.height/parentVideo.videoHeight),w=parentVideo.videoWidth*scale,h=parentVideo.videoHeight*scale,x=(rect.width-w)/2,y=(rect.height-h)/2;ctx.fillStyle='#ffdd55';ctx.strokeStyle='#252525';ctx.lineWidth=2;for(const point of Object.values(sample.landmarks||{})){if(!Number.isFinite(point.x)||!Number.isFinite(point.y)||(point.visibility??0)<.65||(point.presence??0)<.65)continue;ctx.beginPath();ctx.arc(x+point.x*w,y+point.y*h,4,0,Math.PI*2);ctx.fill();ctx.stroke();}}
    for(const event of ['loadedmetadata','seeked','timeupdate'])parentVideo.addEventListener(event,drawObservation);window.addEventListener('resize',drawObservation);
    for(const [id,title] of [['pose-options',globalThis.studioEnglish?'Adjust pose':'Изменить позу'],['camera-options',globalThis.studioEnglish?'Adjust camera':'Изменить камеру']]){const button=document.createElement('button');button.type='button';button.textContent=title;button.onclick=()=>{const target=$(id);target.hidden=false;target.open=true;for(let p=target.parentElement;p;p=p.parentElement)if(p.tagName==='DETAILS')p.open=true;target.scrollIntoView({block:'start',behavior:'smooth'});};buttons.append(button);}
    parentCameraButton=document.createElement('button');parentCameraButton.type='button';parentCameraButton.textContent=globalThis.studioEnglish?'Use camera from previous part':'Взять ракурс из предыдущей части';parentCameraButton.hidden=true;parentCameraButton.onclick=()=>action('use_parent_camera');buttons.append(parentCameraButton);
    boundaryAnalyze=document.createElement('button');boundaryAnalyze.type='button';boundaryAnalyze.textContent=globalThis.studioEnglish?'Recognize pose':'Распознать позу';boundaryAnalyze.onclick=()=>action('analyze_boundary');buttons.prepend(boundaryAnalyze);
    boundary.append(boundaryTitle,boundaryNote,views,observationNote,buttons);panel.after(boundaryStatus,boundary);
    const safeVideo=url=>{try{const u=new URL(url,location.origin);return u.origin===location.origin&&/^\/(media|api)\//.test(u.pathname)?u.href:'';}catch{return '';}};
    const sourceNote=document.createElement('li');list.append(sourceNote);
    updateBoundary=state=>{const b=state?.boundary,render=state?.render?.status==='completed'?state.render:state?.previous_render?.status==='completed'?state.previous_render:null;
      const en=!!globalThis.studioEnglish, actual=b?.parent_number, selected=b?.accepted_number;
      sourceNote.hidden=index===0;
      sourceNote.textContent=actual?(en?`Continues part ${index}, take ${actual}.`:`Продолжает часть ${index}, вариант ${actual}.`):(en?'No previous take linked.':'Нет привязки к предыдущему дублю.');
      if(actual && selected && actual!==selected) sourceNote.textContent+=en?` Take ${selected} is selected for the film.`:` Для фильма выбран вариант ${selected}.`;
      parentVideo.closest('figure').querySelector('figcaption').textContent=actual?(en?`End of part ${index}, take ${actual}`:`Конец части ${index}, вариант ${actual}`):(en?'End of previous part':'Конец предыдущей части');
      const parent=safeVideo(b?.video_url),preview=safeVideo(render?.main_url),matching=b?.parent_take_id===boundTarget?.parent_take_id;boundary.hidden=index===0;views.hidden=!parent||!preview||!matching;parentCameraButton.hidden=!b?.camera_point||!matching;boundaryAnalyze.hidden=!parent||!matching;observation=matching?b?.observation:null;const reasons={pose_runtime_or_models_missing:globalThis.studioEnglish?'Pose recognition components are unavailable.':'Компоненты распознавания позы недоступны.',no_pose_detected:globalThis.studioEnglish?'No pose was detected in the video.':'На видео не удалось обнаружить позу.',pose_worker_failed:globalThis.studioEnglish?'Pose recognition failed.':'Не удалось выполнить распознавание позы.',pose_worker_unavailable:globalThis.studioEnglish?'Pose recognition could not start or timed out.':'Распознавание позы не запустилось или превысило время ожидания.'};observationNote.textContent=[observation?.status==='unavailable'?(reasons[observation.reason]||(globalThis.studioEnglish?'Pose recognition is unavailable.':'Распознавание позы недоступно.')):'',observation?.notice||''].filter(Boolean).join(' ');drawObservation();
      boundaryNote.textContent=views.hidden?(globalThis.studioEnglish?'Comparison is unavailable until the previous video and motion preview are ready. You can adjust the camera manually.':'Сравнение появится, когда будут доступны предыдущее видео и предпросмотр движения. Ракурс можно настроить вручную.'):(globalThis.studioEnglish?'Compare the end of the previous part with the beginning of the motion preview. Adjust pose and camera if needed.':'Сравните конец предыдущей части с началом движения. При необходимости поправьте позу и камеру.');
      if(views.hidden)return;
      const versioned=render.token?preview+'&v='+encodeURIComponent(render.token):preview;
      for(const [video,url] of [[parentVideo,parent],[previewVideo,versioned]])if(video.src!==url)video.src=url;
    };
    let sceneProject, loraControl;
    if(window.studioLoraControl){
      loraControl=window.studioLoraControl.mount(details,{
        get:()=>{const scene=sceneProject?.scenes?.[index];return scene?{key:scene.id+':'+JSON.stringify(scene.generation),generation:scene.generation}:null;},
        locked:()=>busy||dirty,
        set:async choice=>{
          if(busy||dirty)throw new Error(globalThis.studioEnglish?'Save the motion timeline first.':'Сначала сохраните дорожку движения.');
          const current=await request('/api/projects/'+encodeURIComponent(project)),scene=current.scenes?.[index];
          if(!scene||requestedScene&&scene.id!==requestedScene)throw new Error(globalThis.studioEnglish?'The selected part changed. Return to Video.':'Выбранная часть изменилась. Вернитесь в «Видео».');
          if(JSON.stringify(scene.generation||{})!==JSON.stringify(sceneProject?.scenes?.[index]?.generation||{}))throw new Error(globalThis.studioEnglish?'Scene settings changed. Return to Video and review them.':'Настройки части изменились. Вернитесь в «Видео» и проверьте их.');
          const response=await fetch('/api/projects/'+encodeURIComponent(project),{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision:current.revision,scenes:[{index,id:scene.id,generation:{...scene.generation,...choice}}]})});
          const result=await response.json();if(!response.ok)throw new Error(result.error||String(response.status));sceneProject=result;await refresh();
        }
      });
    }
    request('/api/projects/'+encodeURIComponent(project)).then(p=>{
      sceneProject=p;loraControl?.update();
      const scene=p.scenes?.[index];if(!scene||requestedScene&&scene.id!==requestedScene)return;
      if(sceneTarget){if(!data?.story && $('story-duration').value==='30')$('story-duration').value=String(scene.duration);if(!$('movie-duration').value)$('movie-duration').value=String(scene.duration);if(!$('movie-description').value)$('movie-description').value=scene.description||'';}
      const take=(scene.takes||[]).find(t=>t.id===requestedTake),number=take?(scene.takes.indexOf(take)+1):null;
      heading.textContent=(globalThis.studioEnglish?'Part ':'Часть ')+(index+1)+(number?(globalThis.studioEnglish?' · take ':' · вариант ')+number:'');
    }).catch(error=>{const row=document.createElement('li');row.textContent=error.message;list.append(row);});
  }
  function setCameraKey(samples,time,pose){
    if(!draft.camera_points.length)draft.camera_points=simplifyCamera(samples);
    draft.camera_points=draft.camera_points.filter(p=>Math.abs(p.time-time)>1/48);
    const point={time,...pose};draft.camera_points.push(point);
    draft.camera_points.sort((a,b)=>a.time-b.time);
    selected=draft.camera_points.indexOf(point);mark();drawPoints();drawMaps();
  }
  let pendingPoseTime=null;
  function beginPoseRestore(time){
    const previous=data?.render?.token||data?.previous_render?.token||null;
    const pending={time,previous,token:null};pendingPoseTime=pending;
    return ()=>{if(pendingPoseTime===pending)pendingPoseTime=null;};
  }
  function restorePoseTime(){
    const pending=pendingPoseTime;
    if(!pending?.token)return;
    const main=$('main-video'),side=$('side-video');
    const ready=player=>player.readyState>=1&&Number.isFinite(player.duration)&&player.seekable.length>0;
    if(!pending.mainDone){
      if(!ready(main))return;
      const maxTime=Math.max(0,main.duration-1/24);
      pending.mainDone=true;main.pause();main.currentTime=Math.min(Math.max(0,pending.time),maxTime);
    }
    if(!side.dataset.url){pendingPoseTime=null;return;}
    if(!ready(side))return;
    const target=Math.min(main.currentTime,Math.max(0,side.duration-1/24));
    pendingPoseTime=null;side.pause();side.currentTime=target;
  }
  for(const id of ['main-video','side-video','seek','frame-back','frame-next','play-range']){
    const element=$(id);
    for(const event of ['pointerdown','keydown'])element.addEventListener(event,()=>{pendingPoseTime=null;});
  }
  for(const eventName of ['pointerdown','keydown'])document.addEventListener(eventName,event=>{
    if(event.target.closest?.('.pose-stage, #story-timeline, #story-selected'))pendingPoseTime=null;
  });
  for(const id of ['main-video','side-video']){
    for(const event of ['loadedmetadata','durationchange','progress','canplay'])$(id).addEventListener(event,restorePoseTime);
  }
  const motionImport = installMotionImport({linked, project, index, request, get:()=>({data,draft,dirty,busy}), action, refresh, say, showTextSetup});
  const freeMotion = installFreeMotion({get:()=>({data,draft,dirty,busy}),mark,action,request,project,index,say,refresh,setCameraKey,beginPoseRestore,targetFields,sceneTarget});
  const storyMotion = installMotionStory({get:()=>({data,draft,dirty,busy}),action,request,project,index,refresh,say,sceneTarget});
  const controls = () => {
    if(parentCameraButton)parentCameraButton.disabled=busy||dirty||!data;
    if(boundaryAnalyze)boundaryAnalyze.disabled=busy||dirty||!data;
    for (const id of ['save','undo','render','apply','add-point','clear-points','direct']) $(id).disabled = busy || !data;
    document.querySelectorAll('#event-time,#orbit-side,#palm-roll,#gaze,#contact,#points input,#points select,#points button').forEach(control=>{control.disabled=busy && workingAction!=='direct';});
    $('save').disabled ||= !dirty; $('undo').disabled ||= dirty || !data?.can_undo; $('direct').disabled ||= dirty; $('render').disabled ||= dirty || data?.render?.status === 'running'; $('apply').disabled ||= dirty || data?.render?.status !== 'completed';
    motionImport.sync(data,dirty,busy);freeMotion.controls(data,dirty,busy);const primary=document.querySelector('.story-final-action'),hasPreview=data?.render?.status==='completed'||data?.previous_render?.status==='completed';const primaryHost=hasPreview?document.querySelector('.motion-feedback'):draft?.mode==='free'?$('story-controls'):document.querySelector('.motion-controls');if(primary.parentElement!==primaryHost){if(primaryHost===$('story-controls'))primaryHost.insertBefore(primary,$('story-plan'));else primaryHost.append(primary);}$('motion-format').disabled=busy||dirty||!data||data?.generation?.status==='running'||['planning','planning_edit','generating'].includes(data?.story_status?.status);storyMotion.sync();
  };
  $('motion-format').onchange=async()=>{const ratio=$('motion-format').value;const saved=await action('format',{aspect_ratio:ratio});if(!saved&&data)$('motion-format').value=data.aspect_ratio||'16:9';};
  function mark() { if (!dirty) editRevision = data.revision; dirty = true; say((globalThis.studioEnglish?"You have unsaved changes. Save the timeline before calculating.":"Есть несохранённые изменения. Сохраните дорожку перед расчётом.")); controls(); }
  function field(id, value) { $(id).value = value; }
  function paint() {
    freeMotion.paint(draft);
    const format=$('motion-format'), ratio=data?.aspect_ratio||'16:9'; if(![...format.options].some(o=>o.value===ratio))format.add(new Option(ratio,ratio)); format.value=ratio;for(const option of format.options)option.textContent=option.value===ratio&&data?.frame_size?ratio+' · '+data.frame_size.join('×'):option.value;
    if(setupState)showSetup(setupState);
    if(draft.mode !== 'free'){
    field('event-time', draft.event_time); field('orbit-side', draft.orbit_side);
    field('palm-roll', draft.pose.palm_roll_degrees); field('gaze', draft.pose.gaze_strength); field('contact', draft.pose.contact_offset);
    for (const [id, out, suffix] of [['palm-roll','palm-output','°'],['gaze','gaze-output',''],['contact','contact-output','']]) $(out).textContent = $(id).value + suffix;
    }
    drawPoints(); drawMaps(); controls();
  }
  let setupState, setupTimer, setupBusy = false, setupEpoch = 0, setupError = '';
  let setupUserChoice=null, setupAutoOpened=false, forceTextSetup=false;
  $('setup-summary').addEventListener('click',()=>{setupUserChoice=!$('setup').open;setupAutoOpened=false;});
  function showTextSetup(){
    if(setupState?.free_ready)return false;
    forceTextSetup=true;setupUserChoice=true;
    if(setupState)showSetup(setupState);
    $('setup').open=true;$('setup').scrollIntoView({block:'start',behavior:'smooth'});
    return true;
  }
  function showSetup(value) {
    setupState = value;
    // The library creates ordinary free-motion scenes by default.
    const useFree = !draft || draft.mode === 'free';
    const useImport = !forceTextSetup && (!!data?.import || data?.generation?.operation === 'import' || (!linked && value.import_ready && !value.free_ready));
    const ready = useImport ? (value.import_ready ?? value.free_ready ?? value.ready) : useFree ? (value.free_ready ?? value.ready) : (value.ready || value.free_ready);
    const missing = useImport ? (value.import_missing ?? value.free_missing ?? value.missing) : useFree ? (value.free_missing ?? value.missing) : value.missing;
    const installation = value.installation || {};
    const running = installation.status === 'running';
    $('setup-summary').textContent = ready && !running ? (useImport && !value.free_ready ? (globalThis.studioEnglish?"Motion import ready":"Импорт движения готов") : (globalThis.studioEnglish?"Kimodo ready":"Kimodo готова")) : (globalThis.studioEnglish?"Set up Kimodo":"Настройка Kimodo");
    $('setup-status').textContent = running ? (globalThis.studioEnglish?"Studio is installing Kimodo. You can continue using other sections.":"Studio устанавливает Kimodo. Можно продолжать пользоваться другими разделами.")
      : ready ? (useImport && !value.free_ready ? (globalThis.studioEnglish?"Motion import is ready. Open a file. Text generation needs additional components.":"Импорт движения готов. Откройте файл. Для генерации по тексту нужны дополнительные компоненты.") : (globalThis.studioEnglish?"Kimodo is connected. Create a motion or open a saved one.":"Kimodo подключена. Создайте движение или откройте сохранённое."))
      : value.configured ? (globalThis.studioEnglish?"Kimodo is not ready yet. Studio can install the necessary components.":"Kimodo пока не готова. Studio может установить необходимые компоненты.")
      : useImport ? (globalThis.studioEnglish?"The preview needs Kimodo components. Connect an existing installation or install them.":"Для макета нужны компоненты Kimodo. Подключите установленную версию или установите их.") : (globalThis.studioEnglish?"To create a preview, Studio will download and install Kimodo and the required models.":"Для создания макета Studio скачает и установит Kimodo и необходимые модели.");
    $('setup-missing').hidden = ready || !value.configured || !(missing || []).length;
    $('setup-missing-list').textContent = (missing || []).join(', ');
    $('setup-path').textContent = value.root ? (globalThis.studioEnglish?"Folder: ":"Папка: ") + value.root : '';
    $('setup-install-status').textContent = setupError || installation.message || '';
    $('setup-progress').hidden = !running;
    $('setup-browse').disabled = setupBusy || running;
    $('setup-install').disabled = setupBusy || running;
    $('setup-install').hidden = !!ready && !running;
    $('setup-install').textContent = running ? (globalThis.studioEnglish?"Installing…":"Установка…") : installation.status === 'failed' || setupError ? (globalThis.studioEnglish?"Retry installation":"Повторить установку") : (globalThis.studioEnglish?"Download and install Kimodo":"Скачать и установить Kimodo");
    if(setupUserChoice===null){
      if(!ready || running || installation.status==='failed' || setupError){$('setup').open=true;setupAutoOpened=true;}
      else if(setupAutoOpened){$('setup').open=false;setupAutoOpened=false;}
    }
  }
  function setupControls() {
    if (setupState) showSetup(setupState);
    else {
      $('setup-browse').disabled = setupBusy;
      $('setup-install').disabled = setupBusy;
      if (setupError) $('setup-install-status').textContent = setupError;
    }
  }
  function scheduleSetupPoll(value) {
    clearTimeout(setupTimer);
    if (value?.installation?.status === 'running') setupTimer = setTimeout(loadSetup, 1500);
  }
  async function loadSetup() {
    const epoch = ++setupEpoch;
    try {
      const value = await request('/api/motion/config');
      if (epoch !== setupEpoch) return;
      setupError = '';
      showSetup(value);
      scheduleSetupPoll(value);
    } catch (error) {
      if (epoch !== setupEpoch) return;
      setupError = (globalThis.studioEnglish?"Could not check installation: ":"Не удалось проверить установку: ") + error.message;
      setupControls();
      setupTimer = setTimeout(loadSetup, 5000);
    }
  }
  async function setupAction(action) {
    if (setupBusy || setupState?.installation?.status === 'running') return;
    setupBusy = true;
    ++setupEpoch; // A previous poll must not overwrite this action or its error.
    clearTimeout(setupTimer);
    setupError = '';
    setupControls();
    try {
      const value = await action();
      if (value) {
        showSetup(value);
        scheduleSetupPoll(value);
      }
    } catch (error) {
      setupError = error.message;
    } finally {
      setupBusy = false;
      setupControls();
    }
  }
  $('setup-browse').onclick = () => setupAction(async () => {
    const choice = await request('/api/setup/browse', {
      purpose: 'kimodo', initial_path: setupState?.root || ''
    });
    if (!choice.path) return null;
    $('setup-status').textContent = (globalThis.studioEnglish?"Connecting folder…":"Подключаем папку…");
    return request('/api/motion/config', {root: choice.path});
  });
  $('setup-install').onclick = () => setupAction(() => request('/api/motion/install', {}));
  function drawPoints() {
    const host = $('points'); host.replaceChildren();
    if(draft.camera_points.length>1){const label=document.createElement('label');label.textContent=(globalThis.studioEnglish?"Selected key":"Выбранный ключ");const select=document.createElement('select');draft.camera_points.forEach((point,i)=>{const option=document.createElement('option');option.value=i;option.textContent=`${i+1} · ${point.time.toFixed(2)}${(globalThis.studioEnglish?" s":" с")}${point.anchor==='play'?(globalThis.studioEnglish?" from touch":" от касания"):''}`;select.append(option);});select.value=selected;select.onchange=()=>{selected=Number(select.value);drawPoints();drawMaps();};label.append(select);host.append(label);}
    draft.camera_points.forEach((point,i) => { if(i!==selected)return;
      const box=document.createElement('div'); box.className='point';
      const head=document.createElement('div'); head.className='point-head';
      const choose=document.createElement('button'); choose.type='button'; choose.textContent=`${i===selected?'● ':'○ '}${(globalThis.studioEnglish?"Point ":"Точка ")}${i+1}`; choose.setAttribute('aria-pressed',String(i===selected)); choose.onclick=()=>{selected=i;drawPoints();drawMaps();};
      const remove=document.createElement('button'); remove.type='button'; remove.textContent=(globalThis.studioEnglish?"Delete":"Удалить"); remove.onclick=()=>{draft.camera_points.splice(i,1);selected=Math.max(0,Math.min(selected,draft.camera_points.length-1));mark();drawPoints();drawMaps();}; head.append(choose,remove);box.append(head);
      const input=(label,value,handler)=>{const wrap=document.createElement('label');wrap.textContent=label;const el=document.createElement('input');el.type='number';el.step='0.1';el.value=value;el.onchange=()=>{if(Number.isFinite(el.valueAsNumber)){handler(el.valueAsNumber);mark();drawMaps();}else el.value=value;};wrap.append(el);return wrap;};
      box.append(input((globalThis.studioEnglish?"Time, s":"Время, с"),point.time,v=>point.time=v)); const anchor=document.createElement('label'); anchor.textContent=(globalThis.studioEnglish?"Time reference":"Привязка времени"); const anchorSelect=document.createElement('select'); for(const [value,label] of (draft.mode==='free'?[['absolute',(globalThis.studioEnglish?"From start":"От начала")]]:[['absolute',(globalThis.studioEnglish?"From start":"От начала")],['play',(globalThis.studioEnglish?"From touch":"От касания")]])){const opt=document.createElement('option');opt.value=value;opt.textContent=label;anchorSelect.append(opt);} anchorSelect.value=point.anchor==='play'?'play':'absolute'; anchorSelect.onchange=()=>{if(anchorSelect.value==='play')point.anchor='play';else delete point.anchor;mark();}; anchor.append(anchorSelect);box.append(anchor);
      for(const [key,title] of [['eye',(globalThis.studioEnglish?"Camera":"Камера")],['target',(globalThis.studioEnglish?"Target":"Цель")]]){const group=document.createElement('div');group.className='point-grid';for(let k=0;k<3;k++)group.append(input(`${title} ${'XYZ'[k]}`,point[key][k],v=>point[key][k]=v));box.append(group);} host.append(box);
    });
  }
  function drawMaps() {
    const ns='http://www.w3.org/2000/svg',point=draft.camera_points[selected];
    for(const [id,mode] of [['map-top','top'],['map-side','side']]){
      const svg=$(id);svg.replaceChildren();
      function element(tag, attrs){const el=document.createElementNS(ns,tag);for(const [k,v] of Object.entries(attrs))el.setAttribute(k,String(v));svg.append(el);return el;}
      const xy=vec=>mode==='top'?[vec[0],-vec[2]]:[vec[2],-vec[1]];
      const extent=point?Math.ceil(Math.max(3,...[...xy(point.eye),...xy(point.target)].map(v=>Math.abs(v)+.4))):3;
      svg.setAttribute('viewBox',[-extent,-extent,2*extent,2*extent].join(' '));
      const spacing=Math.max(1,Math.ceil(extent/5));
      for(let i=-Math.floor(extent/spacing)*spacing;i<=extent;i+=spacing){element('line',{x1:i,y1:-extent,x2:i,y2:extent});element('line',{x1:-extent,y1:i,x2:extent,y2:i});}
      if(!point)continue;
      const e=xy(point.eye),t=xy(point.target);element('line',{x1:e[0],y1:e[1],x2:t[0],y2:t[1]});
      for(const [key,pos,color] of [['eye',e,'#70c8f8'],['target',t,'#f2cb6d']]){
        const circle=element('circle',{cx:pos[0],cy:pos[1],r:extent*.05,fill:color});
        circle.addEventListener('pointerdown',event=>{if(busy && workingAction!=='direct')return;event.preventDefault();circle.setPointerCapture(event.pointerId);});
        circle.addEventListener('pointermove',event=>{if(!circle.hasPointerCapture(event.pointerId))return;const p=svg.createSVGPoint();p.x=event.clientX;p.y=event.clientY;const q=p.matrixTransform(svg.getScreenCTM().inverse()),v=point[key];if(mode==='top'){v[0]=q.x;v[2]=-q.y;}else{v[2]=q.x;v[1]=-q.y;}v[0]=+v[0].toFixed(2);v[1]=+v[1].toFixed(2);v[2]=+v[2].toFixed(2);circle.setAttribute('cx',q.x);circle.setAttribute('cy',q.y);mark();});
        circle.addEventListener('pointerup',()=>{drawPoints();drawMaps();});
      }
    }
  }
  function setVideo(id,url){const video=$(id);let valid='';try{const parsed=new URL(url,location.origin);if(parsed.origin===location.origin && /^\/(api|media)\//.test(parsed.pathname))valid=parsed.href;}catch{}if(video.dataset.url!==valid){video.dataset.url=valid;if(valid)video.src=valid;else video.removeAttribute('src');video.load();}}
  function updateRender(){
    const boundaryInfo=data.generation?.boundary;boundaryStatus.hidden=!boundaryInfo?.notice;boundaryStatus.textContent=boundaryInfo?.notice||'';
    const current=data.render||{},previous=data.previous_render||{};
    const render=current.status==='completed'?current:previous.status==='completed'?previous:{};
    const old=render===previous;
    if(pendingPoseTime&&current.status==='completed'&&current.token&&current.token!==pendingPoseTime.previous){
      pendingPoseTime.token=current.token;
    }
    if(['failed','cancelled','interrupted','error'].includes(current.status))pendingPoseTime=null;
    $('preview-version').hidden=!old;$('preview-version').textContent=old?(globalThis.studioEnglish?"Previous version: calculate new views after editing.":"Предыдущая версия: после правки рассчитайте новые ракурсы."):'';
    for(const key of ['main','side']){const video=$(key+'-video'),url=render[key+'_url'];setVideo(key+'-video',url?url+'&v='+encodeURIComponent(render.token||data.revision):'');const poster=render[key+'_still_url'];video.poster=poster?poster+'&v='+encodeURIComponent(render.token||data.revision):'';}
    restorePoseTime();freeMotion.loadJoints(render);storyMotion.status(data);
    if(['running','cancelling'].includes(data.generation?.status)){
      if(data.generation.operation==='import') { if(['Загрузка сцены…','Loading scene…'].includes($('status').textContent))say(''); motionImport.sync(data,dirty,busy); clearTimeout(pollTimer);pollTimer=setTimeout(refresh,1500);return; }
      say(data.generation.phase==='rendering'?(globalThis.studioEnglish?"Preparing two views…":"Готовим два ракурса…"):(globalThis.studioEnglish?"Kimodo is generating motion…":"Kimodo генерирует движение…"));
      clearTimeout(pollTimer);pollTimer=setTimeout(refresh,1500);return;
    }
    if(data.generation?.status==='failed'){say(data.generation.error||(globalThis.studioEnglish?"Could not generate motion.":"Не удалось сгенерировать движение."),true);return;}
    if(current.status==='running'||current.status==='queued'){say((globalThis.studioEnglish?"Calculating two views…":"Рассчитываем два ракурса…"));clearTimeout(pollTimer);pollTimer=setTimeout(refresh,2000);}
    else if(current.status==='failed'||current.status==='error')say(current.error||(globalThis.studioEnglish?"Could not calculate views.":"Не удалось рассчитать ракурсы."),true);
    else if(current.status==='completed'){
      const rows=data.generation?.step_quality?.segments||[];
      const counts=rows.map(r=>(globalThis.studioEnglish?"Steps requested: ":"Запрошено шагов: ")+r.requested+(globalThis.studioEnglish?". Foot lifts detected: ":". Обнаружено подъёмов стоп: ")+r.estimated_swings+'.');
      say([(globalThis.studioEnglish?"Both views are ready.":"Оба ракурса готовы."),...counts,rows.length?(globalThis.studioEnglish?"Check foot contact and the turn in the side view.":"Проверьте опоры и момент разворота в боковом ракурсе."):'',data.generation?.step_adjustment?.notice||''].filter(Boolean).join(' '));
    } else if(['Загрузка сцены…','Loading scene…'].includes($('status').textContent)) say('');
  }
  async function refresh(){try{const next=await request(motionUrl());if(requestedScene && next.target?.scene_id!==requestedScene)throw new Error(globalThis.studioEnglish?'The selected scene changed. Return to Video and select it again.':'Выбранная часть изменилась. Вернитесь в «Видео» и выберите её снова.');if(!boundTarget && next.target)boundTarget=clone(next.target);data=next;if(!dirty){draft=clone(data.scene);paint();}updateRender();updateBoundary(data);}catch(error){say(error.message,true);}controls();}
  async function action(name, extra={}) {
    if(busy||!data)return; busy=true;workingAction=name;controls();
    try {
      const before=clone(draft);
      if(['generate','render','story_preview'].includes(name) && dirty){
        data=await request('/api/motion/action',{...base(),action:'save',scene:draft});
        dirty=false;
      }
      const result=await request('/api/motion/action',{...base(),action:name,...(name==='apply'?{preview_token:data.render?.token}:{}),...extra});
      if(name==='direct') {
        if(!result.job_id)throw new Error((globalThis.studioEnglish?"The writer did not return a job number.":"Сценарист не вернул номер задания."));
        say((globalThis.studioEnglish?"The writer is editing the timeline…":"Сценарист меняет дорожку…"));
        let job;
        do {
          await new Promise(resolve=>setTimeout(resolve,1500));
          const projectState=await request('/api/projects/'+encodeURIComponent(project));
          job=(projectState.jobs||[]).find(item=>item.id===result.job_id);
          if(!job)throw new Error((globalThis.studioEnglish?"Writer job not found. Check the project status.":"Задание сценариста не найдено. Проверьте состояние проекта."));
        } while(['queued','running','cancelling'].includes(job.status));
        if(job.status!=='completed')throw new Error(job.message||(globalThis.studioEnglish?"The writer could not edit the timeline.":"Сценарист не смог изменить дорожку."));
        if(dirty) {
          const local=clone(draft), latest=await request(motionUrl());
          const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
          function mergeLocal(base,edited,remote) {
            if(same(base,edited))return {value:remote,conflict:false};
            if(base && edited && remote && !Array.isArray(base) && !Array.isArray(edited) && !Array.isArray(remote) && typeof base==='object' && typeof edited==='object' && typeof remote==='object') {
              const out={...remote};let conflict=false;for(const key of new Set([...Object.keys(base),...Object.keys(edited)])){const item=mergeLocal(base[key],edited[key],remote[key]);if(item.value===undefined)delete out[key];else out[key]=item.value;conflict ||= item.conflict;}return {value:out,conflict};
            }
            return {value:edited,conflict:!same(base,remote)&&!same(edited,remote)};
          }
          const merged=mergeLocal(before,local,latest.scene);data=latest;
          if(merged.conflict){pendingMerge={scene:merged.value,revision:latest.revision};$('resolve-conflict').hidden=false;say((globalThis.studioEnglish?"You and the writer changed the same fields. Your edits remain in the form and can be kept in the conflicting fields.":"Сценарист и вы изменили одни поля. Ваша правка сохранена в форме; можно оставить её в совпавших полях."),true);}
          else{draft=merged.value;editRevision=latest.revision;paint();say((globalThis.studioEnglish?"The writer’s changes were merged with yours. Save the timeline.":"Правка сценариста объединена с вашими изменениями. Сохраните дорожку."));}
        } else {await refresh();say(job.message||(globalThis.studioEnglish?"Timeline changed according to the description.":"Дорожка изменена по описанию."));}
      } else {
        data=result;draft=clone(data.scene);dirty=false;paint();updateRender();updateBoundary(data);
        if(['save','undo','render','apply'].includes(name))say(({save:(globalThis.studioEnglish?"Timeline saved.":"Дорожка сохранена."),undo:(globalThis.studioEnglish?"Previous saved timeline restored.":"Возвращена предыдущая сохранённая дорожка."),render:(globalThis.studioEnglish?"Calculation started.":"Расчёт запущен."),apply:(globalThis.studioEnglish?"Motion applied to the scene.":"Движение применено к сцене.")})[name]);
        if(name==='use_parent_camera')say(globalThis.studioEnglish?'Camera copied. Recalculate the preview and compare the transition.':'Камера перенесена. Пересчитайте предпросмотр и сравните стык.');
      }
      return result;
    } catch(error){say(error.message,true);return null;} finally{busy=false;workingAction=null;controls();}
  }
  for(const [id,assign] of [['event-time',v=>draft.event_time=v],['orbit-side',v=>draft.orbit_side=v],['palm-roll',v=>draft.pose.palm_roll_degrees=v],['gaze',v=>draft.pose.gaze_strength=v],['contact',v=>draft.pose.contact_offset=v]])$(id).addEventListener('input',event=>{const value=id==='orbit-side'?event.target.value:event.target.valueAsNumber;if(typeof value==='number'&&!Number.isFinite(value))return;assign(value);if(id==='palm-roll')$('palm-output').textContent=value+'°';if(id==='gaze')$('gaze-output').textContent=value;if(id==='contact')$('contact-output').textContent=value;mark();});
  $('clear-points').onclick=()=>{if(!draft.camera_points.length)return;draft.camera_points=[];selected=0;mark();drawPoints();drawMaps();};
  // Preserve the renderer's smoothstep interpolation within 1 cm at sampled frames.
  function simplifyCamera(samples,tolerance=.01){
    if(samples.length<3)return clone(samples);
    const keep=new Set([0,samples.length-1]),stack=[[0,samples.length-1]];
    while(stack.length){const [first,last]=stack.pop(),a=samples[first],b=samples[last];let worst=tolerance,split=-1;
      for(let i=first+1;i<last;i++){const point=samples[i],t=(point.time-a.time)/(b.time-a.time),u=t*t*(3-2*t);
        for(const key of ['eye','target']){const delta=point[key].map((v,j)=>v-(a[key][j]+(b[key][j]-a[key][j])*u));const error=Math.hypot(...delta);if(error>worst){worst=error;split=i;}}}
      if(split>=0){keep.add(split);stack.push([first,split],[split,last]);}}
    return [...keep].sort((a,b)=>a-b).map(i=>clone(samples[i]));
  }
  $('add-point').onclick=async()=>{
    const samplesUrl=data.render?.camera_samples_url||data.previous_render?.camera_samples_url;
    if(!draft.camera_points.length && samplesUrl){
      try{const samples=await request(samplesUrl);const baseline=Array.isArray(samples.frames)?samples.frames.map((f,i)=>({time:i/samples.fps,eye:f.main.eye,target:f.main.target})):samples.camera_points;if(Array.isArray(baseline) && baseline.length){draft.camera_points=simplifyCamera(baseline);const t=Number($('seek').value)||0;selected=draft.camera_points.reduce((best,p,i,a)=>Math.abs(p.time-t)<Math.abs(a[best].time-t)?i:best,0);mark();say((globalThis.studioEnglish?"The original trajectory is approximated by keys within 1 cm at calculated frames. Select and move a key.":"Исходная траектория приближена ключами с точностью до 1 см в рассчитанных кадрах. Выберите и переместите ключ."));drawPoints();drawMaps();return;}}catch(error){say((globalThis.studioEnglish?"Could not load trajectory: ":"Не удалось загрузить траекторию: ")+error.message,true);return;}
    }
    const timeOf=p=>p.time+(p.anchor==='play'?draft.event_time:0);
    const points=draft.camera_points, current=Number($('seek').value)||0;
    let time=current;while(points.some(p=>Math.abs(timeOf(p)-time)<.001))time=+(time+1/24).toFixed(5);
    let eye=[0,1.4,2],target=[0,1.2,0];
    if(points.length){
      const ordered=[...points].sort((a,b)=>timeOf(a)-timeOf(b));
      const right=ordered.find(p=>timeOf(p)>=time)||ordered[ordered.length-1];
      const left=[...ordered].reverse().find(p=>timeOf(p)<=time)||ordered[0];
      let alpha=left===right?0:(time-timeOf(left))/(timeOf(right)-timeOf(left));alpha=alpha*alpha*(3-2*alpha);
      eye=left.eye.map((v,i)=>v+(right.eye[i]-v)*alpha);target=left.target.map((v,i)=>v+(right.target[i]-v)*alpha);
    }
    const point={time,eye,target};points.push(point);points.sort((a,b)=>timeOf(a)-timeOf(b));selected=points.indexOf(point);
    mark();if(points.length===1)say((globalThis.studioEnglish?"There is no calculated trajectory: this point replaces the original camera orbit. Calculate the original preview first to preserve the orbit.":"Нет рассчитанной траектории: точка заменяет исходный облёт. Для сохранения облёта сначала рассчитайте исходный макет."));drawPoints();drawMaps();
  };
  $('resolve-conflict').onclick=()=>{if(!pendingMerge)return;draft=pendingMerge.scene;editRevision=pendingMerge.revision;pendingMerge=null;$('resolve-conflict').hidden=true;paint();say((globalThis.studioEnglish?"Your changes were kept in the conflicting fields. Review and save the timeline.":"Ваши изменения оставлены в совпавших полях. Проверьте и сохраните дорожку."));};
  $('direct').onclick=()=>{const instruction=$('instruction').value.trim();if(!instruction){say((globalThis.studioEnglish?"Describe what to change.":"Напишите, что изменить."),true);return;}action('direct',{instruction});}; $('save').onclick=()=>{const poseChanged=draft?.mode==='free'&&JSON.stringify(draft.pose_edits)!==JSON.stringify(data?.scene?.pose_edits);return poseChanged?freeMotion.savePoseAndRender():action('save',{scene:draft});};$('undo').onclick=()=>action('undo');$('render').onclick=()=>action('render');$('apply').onclick=()=>action('apply');
  const main=$('main-video'),side=$('side-video'),seek=$('seek');
  const sync=()=>{seek.max=Number.isFinite(main.duration)?main.duration:0;seek.value=main.currentTime||0;$('seek-label').textContent=Number(seek.value).toFixed(2)+(globalThis.studioEnglish?" s":" с");};
  let rangePlaying=false;main.addEventListener('loadedmetadata',()=>{sync();$('trim-end').value=main.duration.toFixed(2);});main.addEventListener('timeupdate',()=>{sync();if(rangePlaying && main.currentTime>=Number($('trim-end').value)){main.pause();side.pause();rangePlaying=false;}});$('play-range').onclick=()=>{const start=Number($('trim-start').value),end=Number($('trim-end').value);if(!Number.isFinite(start)||!Number.isFinite(end)||end<=start||end>main.duration){say((globalThis.studioEnglish?"Select the start and end within the video.":"Выберите начало и конец внутри видео."),true);return;}main.currentTime=start;if(side.readyState)side.currentTime=start;rangePlaying=true;main.play().catch(error=>say(error.message,true));if(side.readyState)side.play().catch(()=>{});};seek.oninput=()=>{main.currentTime=Number(seek.value);if(side.readyState)side.currentTime=Math.min(Number(seek.value),side.duration||0);sync();};
  linkMotionPreviews(main,side,message=>say(message,true));
  for(const [id,delta] of [['frame-back',-1],['frame-next',1]])$(id).onclick=()=>{main.pause();side.pause();seek.value=Math.max(0,Math.min(Number(seek.max),Number(seek.value)+delta/24));seek.oninput();};
  window.addEventListener('beforeunload',event=>{if(dirty){event.preventDefault();event.returnValue='';}});
  controls();
  loadSetup();
  if(!linked){
    installMotionLibrary({request,project,index});
    return;
  }
  refresh();freeMotion.movieStatus();
})();
