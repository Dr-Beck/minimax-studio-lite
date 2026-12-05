'use strict';
(() => {
  function setup(){
    const rail=document.getElementById('creation-options'),source=document.getElementById('video');if(!rail||!source)return;
    const panel=document.createElement('section');panel.id='output-processing';panel.className='output-processing';
    panel.innerHTML=("<h3>" + (globalThis.studioEnglish ? "RTX and RIFE" : "RTX и RIFE") + "</h3><div class=\"processing-option\"><div class=\"processing-option-heading\"><label class=\"check-inline\"><input id=\"output-rtx\" type=\"checkbox\"> " + (globalThis.studioEnglish ? "RTX ×2 · resolution" : "RTX ×2 · разрешение") + "</label><studio-help label=\"" + (globalThis.studioEnglish ? "What does RTX ×2 do?" : "Что делает RTX ×2?") + "\" text=\"" + (globalThis.studioEnglish ? "Doubles the width and height of the finished video." : "Увеличивает ширину и высоту готового видео вдвое.") + "\" example=\"" + (globalThis.studioEnglish ? "a 640 × 360 video becomes 1280 × 720." : "видео 640 × 360 станет 1280 × 720.") + "\"></studio-help></div></div><div class=\"processing-option\"><div class=\"processing-option-heading\"><label class=\"check-inline\"><input id=\"output-rife\" type=\"checkbox\"> " + (globalThis.studioEnglish ? "RIFE · smoother motion" : "RIFE · плавность") + "</label><studio-help label=\"" + (globalThis.studioEnglish ? "What does RIFE do?" : "Что делает RIFE?") + "\" text=\"" + (globalThis.studioEnglish ? "Adds intermediate frames for smoother motion." : "Создаёт промежуточные кадры для более плавного движения.") + "\" example=\"" + (globalThis.studioEnglish ? "convert 24 fps to 48 fps while keeping the same duration." : "из 24 кадров в секунду можно получить 48, сохранив длительность видео.") + "\"></studio-help></div><label class=\"processing-rate\">" + (globalThis.studioEnglish ? "Frame rate" : "Частота кадров") + "<select id=\"output-rife-fps\"><option>48</option><option>60</option><option>72</option><option>96</option></select></label></div>");
    const rtx=panel.querySelector('#output-rtx'),rife=panel.querySelector('#output-rife'),rate=panel.querySelector('#output-rife-fps');
    rtx.title=(globalThis.studioEnglish ? "Double the video dimensions with NVIDIA RTX Video. Applies to this take and film assembly." : "Увеличить готовое видео вдвое через NVIDIA RTX Video. Настройка применяется к этому дублю и к сборке фильма.");
    rife.title=(globalThis.studioEnglish ? "Add intermediate frames with RIFE. Applies to this take and film assembly." : "Добавить промежуточные кадры через RIFE. Настройка применяется к этому дублю и к сборке фильма.");
    const fps=document.getElementById('export-fps');
    for(const opt of rate.options){const value=opt.value;opt.value=value;opt.textContent=value+' fps';}
    const hint=document.createElement('small');hint.id='processing-hint';hint.setAttribute('role','status');panel.append(hint);
    const button=document.createElement('button');button.type='button';button.id='process-take';button.textContent=(globalThis.studioEnglish ? "Process this take" : "Обработать этот дубль");button.title=(globalThis.studioEnglish ? "Process the selected take with the current RTX and RIFE settings. Studio also uses these settings during film assembly." : "Обработать выбранный дубль с текущими RTX/RIFE. Для фильма эти же настройки применяются при сборке.");panel.append(button);rail.append(panel);
    document.querySelector('.export-options').hidden=true;
    const links=document.createElement('div');links.className='rtx-take-actions button-row';
    const open=document.createElement('a');open.textContent=(globalThis.studioEnglish ? "Open result" : "Открыть результат");open.target='_blank';open.rel='noopener';
    const download=document.createElement('a');download.textContent=(globalThis.studioEnglish ? "Download result" : "Скачать результат");download.download='';links.append(open,download);source.after(links);
    let pending={rtx:false,fps:24},key=null,saving=false;
    const policy=()=>state.project?(state.project.output_processing||{rtx:false,fps:24}):pending;
    const values=()=>({rtx:rtx.checked,fps:rife.checked?Number(rate.value):24});
    const syncExport=()=>{const chosen=values();fps.value=String(chosen.fps);document.getElementById('export-interpolation').value=rife.checked?'rife':'none';describeExportSettings();};
    async function persist(){
      const chosen=values();pending=chosen;syncExport();
      if(!state.project){remember('idea');key=null;update();return;}
      saving=true;
      try{await mutation(async()=>{state.project=await api(apiPath(),'PUT',{revision:state.project.revision,output_processing:chosen});});}
      finally{saving=false;key=null;update();}
    }
    rtx.onchange=rife.onchange=rate.onchange=persist;
    button.onclick=()=>mutation(async()=>{const chosen=values();if(chosen.fps>24)await window.ensureStudioEngine();await projectPost('/scenes/'+state.scene+'/upscale',{take_id:state.take,...chosen});});
    function update(){
      const signature=state.selected+':'+JSON.stringify(policy())+':'+state.status?.rife?.available;
      if(!saving&&signature!==key){key=signature;const p=policy();rtx.checked=!!p.rtx;rife.checked=Number(p.fps)>24;if(rife.checked)rate.value=String(p.fps);syncExport();}
      const take=sceneObject()?.takes?.find(t=>t.id===state.take),blocked=state.busy||saving;
      rtx.disabled=rife.disabled=blocked;rate.disabled=blocked||!rife.checked;
      const rifeBlocked=rife.checked&&(!state.status?.rife?.available||hasCompositeExport());
      const width=Number(take?.config?.width||take?.config?.render_spec?.width||0),height=Number(take?.config?.height||take?.config?.render_spec?.height||0);
      const rtxBlocked=rtx.checked&&Math.max(width,height)>2048;
      button.hidden=!take||take.status!=='completed'||state.project?.workspace==='audio';button.disabled=blocked||(!rtx.checked&&!rife.checked)||rifeBlocked||rtxBlocked;
      hint.textContent=rifeBlocked?(hasCompositeExport()?(globalThis.studioEnglish ? "RIFE is unavailable for combined video. You can use RTX separately." : "RIFE для составного видео пока недоступен. RTX можно использовать отдельно."):(globalThis.studioEnglish ? "RIFE unavailable. Check installed models. You can use RTX separately." : "RIFE недоступен — проверьте комплект моделей. RTX можно использовать отдельно.")):rtxBlocked?(globalThis.studioEnglish ? "RTX ×2 requires both sides to be at most 2048 px. Reduce the take resolution." : "RTX ×2: исходная сторона больше 2048 px. Уменьшите разрешение дубля."):(globalThis.studioEnglish ? "RTX and RIFE apply to this take and to film assembly. Studio keeps the original take." : "RTX и RIFE применяются и к этому дублю, и к сборке фильма. Исходный дубль сохраняется.");
      const result=[...(state.project?.jobs||[])].reverse().find(j=>j.status==='completed'&&j.source_take_id===state.take&&j.rtx_result)?.rtx_result;
      const url=safeMedia(result?.url);links.hidden=!url;if(url){open.href=download.href=url;open.textContent=`${globalThis.studioEnglish ? "Result ·" : "Результат ·"} ${result.width} × ${result.height}`;}
      if(panel.parentElement!==rail)rail.append(panel);
    }
    window.studioProcessing={values,update};
    const old=window.studioUX.update;window.studioUX.update=()=>{old();update();};update();
  }
  if(document.readyState==='complete')setup();else document.addEventListener('DOMContentLoaded',setup,{once:true});
})();
