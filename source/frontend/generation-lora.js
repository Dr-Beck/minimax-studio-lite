'use strict';
// Each scene/clip owns its ordered effect adapters; GPU defaults stay independent.
(() => {
  let pickerId=0;
  function boundedPicker(select){
    const button=document.createElement('button'),caption=document.createElement('span'),arrow=document.createElement('span');
    button.type='button';button.className='lora-picker';button.setAttribute('role','combobox');
    button.setAttribute('aria-label',select.getAttribute('aria-label'));button.setAttribute('aria-haspopup','listbox');
    button.setAttribute('aria-expanded','false');arrow.textContent='⌄';arrow.setAttribute('aria-hidden','true');button.append(caption,arrow);
    const menu=document.createElement('div');menu.className='lora-picker-menu';menu.id='lora-options-'+(++pickerId);
    menu.setAttribute('role','listbox');menu.setAttribute('aria-label',select.getAttribute('aria-label'));menu.setAttribute('popover','auto');
    button.setAttribute('aria-controls',menu.id);select.hidden=true;select.after(button);document.body.append(menu);
    const nativePopover=typeof menu.showPopover==='function';
    if(!nativePopover)menu.removeAttribute('popover');
    const events=new AbortController(),options=[...select.options];let active=select.selectedIndex,opened=false,search='',typedAt=0;
    const rows=options.map((option,i)=>{const row=document.createElement('div');row.id=menu.id+'-'+i;row.setAttribute('role','option');row.setAttribute('aria-disabled',String(option.disabled));row.textContent=option.text;row.onclick=()=>choose(i);menu.append(row);return row;});
    function sync(){caption.textContent=select.selectedOptions[0]?.text||(globalThis.studioEnglish ? "Choose a LoRA" : "Выберите LoRA");button.title=caption.textContent;button.disabled=select.disabled;if(button.disabled)close();}
    function mark(){rows.forEach((row,i)=>{row.setAttribute('aria-selected',String(i===select.selectedIndex));row.classList.toggle('highlighted',i===active);});button.setAttribute('aria-activedescendant',rows[active]?.id||'');const row=rows[active];if(row){const r=row.getBoundingClientRect(),m=menu.getBoundingClientRect();if(r.top<m.top+4)menu.scrollTop+=r.top-m.top-4;else if(r.bottom>m.bottom-4)menu.scrollTop+=r.bottom-m.bottom+4;}}
    function close(){opened=false;button.setAttribute('aria-expanded','false');button.removeAttribute('aria-activedescendant');if(nativePopover&&menu.matches(':popover-open'))menu.hidePopover();else menu.hidden=true;}
    function position(){
      const r=button.getBoundingClientRect(),width=Math.min(Math.max(r.width,280),innerWidth-16);
      menu.style.width=width+'px';menu.style.maxHeight='min(320px,calc(100dvh - 16px))';
      const below=innerHeight-r.bottom-8,above=r.top-8,up=below<Math.min(240,menu.scrollHeight)&&above>below;
      const height=Math.max(0,Math.min(320,up?above:below,innerHeight-16));menu.style.maxHeight=height+'px';
      menu.style.left=Math.max(8,Math.min(r.left,innerWidth-width-8))+'px';
      menu.style.top=Math.max(8,Math.min(up?r.top-Math.min(menu.scrollHeight,height)-4:r.bottom+4,innerHeight-height-8))+'px';
    }
    function open(){if(select.disabled)return;menu.hidden=false;if(menu.showPopover)menu.showPopover();opened=true;button.setAttribute('aria-expanded','true');active=select.selectedIndex;position();mark();}
    function choose(index){if(options[index]?.disabled)return;select.value=options[index].value;close();sync();button.focus();select.dispatchEvent(new Event('change',{bubbles:true}));}
    button.onclick=e=>{e.preventDefault();opened?close():open();};
    button.onkeydown=e=>{
      const enabled=options.map((o,i)=>o.disabled?-1:i).filter(i=>i>=0);
      if(['ArrowDown','ArrowUp','Home','End'].includes(e.key)){e.preventDefault();if(!opened)open();const at=enabled.indexOf(active);active=e.key==='Home'?enabled[0]:e.key==='End'?enabled.at(-1):enabled[(at+(e.key==='ArrowDown'?1:-1)+enabled.length)%enabled.length];mark();}
      else if(e.key==='Escape'&&opened){e.preventDefault();e.stopPropagation();close();}
      else if(e.key==='Tab')close();
      else if((e.key==='Enter'||e.key===' ')&&opened){e.preventDefault();choose(active);}
      else if(e.key.length===1&&!e.ctrlKey&&!e.metaKey&&!e.altKey){e.preventDefault();if(!opened)open();const now=Date.now();search=(now-typedAt<750?search:'')+e.key.toLocaleLowerCase();typedAt=now;const match=enabled.find(i=>options[i].text.toLocaleLowerCase().startsWith(search));if(match!==undefined){active=match;mark();}}
    };
    menu.addEventListener('toggle',()=>{if(nativePopover&&!menu.matches(':popover-open')){opened=false;button.setAttribute('aria-expanded','false');button.removeAttribute('aria-activedescendant');}});
    document.addEventListener('pointerdown',e=>{if(opened&&!menu.contains(e.target)&&!button.contains(e.target))close();},{signal:events.signal});
    window.addEventListener('resize',()=>{if(opened)position();},{signal:events.signal});
    window.addEventListener('scroll',e=>{if(opened&&!menu.contains(e.target))close();},{capture:true,signal:events.signal});
    sync();return {button,sync,destroy(){events.abort();close();menu.remove();}};
  }
  async function loadCatalog(){const r=await fetch('/api/loras',{cache:'no-store'}),d=await r.json();if(!r.ok)throw Error(d.error||(globalThis.studioEnglish ? "LoRAs unavailable" : "LoRA недоступны"));return d;}
  function mount(parent,config){
    const box=document.createElement('section');box.className='generation-lora';
    box.innerHTML=("<studio-help label=\"" + (globalThis.studioEnglish ? "What does a LoRA do?" : "Для чего LoRA?") + "\" text=\"" + (globalThis.studioEnglish ? "An extra model can change specific features or effects in future generations." : "Дополнительная модель меняет отдельные черты или эффекты в следующих генерациях.") + "\" example=\"" + (globalThis.studioEnglish ? "A motion LoRA can suggest a particular movement. Review the result." : "LoRA движения может подсказать модели определённое движение; результат нужно проверить.") + "\"></studio-help><div class=\"lora-choices\"></div><div class=\"lora-toolbar\"><button type=\"button\" class=\"lora-add\">＋ LoRA</button><button type=\"button\" class=\"lora-reload\" title=\"" + (globalThis.studioEnglish ? "Refresh installed files" : "Обновить установленные файлы") + "\">" + (globalThis.studioEnglish ? "Refresh" : "Обновить") + "</button><a href=\"/loras.html\">" + (globalThis.studioEnglish ? "Gallery ↗" : "Галерея ↗") + "</a></div><small role=\"status\"></small>");
    parent.append(box);
    const list=box.querySelector('.lora-choices'),add=box.querySelector('.lora-add'),reload=box.querySelector('.lora-reload'),message=box.querySelector('small');
    add.title=(globalThis.studioEnglish ? "Add a LoRA for the next generation" : "Добавить LoRA к параметрам следующей генерации");
    add.disabled=true;
    let data=null,key=null,pending=false,choices=[],pickers=[];
    const itemFor=name=>data?.items.find(x=>x.name===name||x.aliases?.includes(name));
    function values(){const rows=choices.filter(x=>x.name).map(x=>({...x}));return {extra_loras:rows,extra_lora:rows[0]?.name||'',extra_lora_strength:rows[0]?.strength??1};}
    function show(){
      const chosen=choices.filter(x=>x.name);
      const unavailable=chosen.filter(x=>itemFor(x.name)?.selectable===false),unknown=chosen.some(x=>itemFor(x.name)?.compatibility==='unknown');
      const available=data.items.some(x=>x.selectable!==false&&x.kind!=='accelerator');
      message.textContent=!available?(globalThis.studioEnglish ? "No extra LoRAs found. Open the gallery to install one. Acceleration is configured separately." : "Дополнительные LoRA не найдены. Ускорители настраиваются отдельно; откройте Галерею для установки."):!chosen.length?(globalThis.studioEnglish ? "No extra LoRAs selected · acceleration is configured separately" : "Дополнительные LoRA не выбраны · ускорители настраиваются отдельно"):unavailable.length?unavailable.map(x=>`${itemFor(x.name)?.title||x.name}: ${itemFor(x.name)?.compatibility_message||(globalThis.studioEnglish ? "unavailable" : "недоступна")}`).join(' · '):unknown?(globalThis.studioEnglish ? "Compatibility with H3 is unconfirmed for the selected LoRAs." : "Совместимость выбранных LoRA с H3 не подтверждена."):'';
    }
    function draw(){
      pickers.forEach(p=>p.destroy());pickers=[];
      list.replaceChildren();
      choices.forEach((choice,index)=>{
        const row=document.createElement('div');row.className='lora-inline';
        row.innerHTML=("<label>LoRA<select></select></label><label>" + (globalThis.studioEnglish ? "Strength" : "Сила") + "<input type=\"number\" min=\"0\" max=\"2\" step=\"0.05\" required></label><button type=\"button\" class=\"lora-remove\" title=\"" + (globalThis.studioEnglish ? "Remove LoRA" : "Убрать LoRA") + "\">×</button>");
        const select=row.querySelector('select'),strength=row.querySelector('input'),remove=row.querySelector('button');
        select.setAttribute('aria-label',index?'LoRA '+(index+1)+(" " + (globalThis.studioEnglish ? "for this generation" : "этой генерации")):(globalThis.studioEnglish ? "LoRA for this generation" : "LoRA этой генерации"));
        strength.setAttribute('aria-label',index?((globalThis.studioEnglish ? "LoRA strength" : "Сила LoRA") + " ")+(index+1)+(" " + (globalThis.studioEnglish ? "for this generation" : "этой генерации")):(globalThis.studioEnglish ? "LoRA strength for this generation" : "Сила LoRA этой генерации"));
        remove.setAttribute('aria-label',((globalThis.studioEnglish ? "Remove LoRA" : "Убрать LoRA") + " ")+(index+1));select.append(new Option((globalThis.studioEnglish ? "Choose a LoRA" : "Выберите LoRA"),''));
        for(const item of data.items.filter(x=>x.selectable!==false&&x.kind!=='accelerator')){const opt=new Option(item.title+(item.compatibility==='unknown'?(" " + (globalThis.studioEnglish ? "· check compatibility" : "· проверить совместимость")):''),item.name);opt.disabled=choices.some((x,i)=>i!==index&&x.name===item.name);select.append(opt);}
        if(choice.name&&![...select.options].some(x=>x.value===choice.name)){const item=itemFor(choice.name);select.append(new Option((item?.title||choice.name)+(item?.selectable===false?(" " + (globalThis.studioEnglish ? "· unavailable" : "· недоступна")):(" " + (globalThis.studioEnglish ? "· outside current list" : "· вне текущего списка"))),choice.name));}
        select.value=choice.name;strength.value=String(choice.strength);
        select.onchange=async()=>{choice.name=select.value;choice.strength=itemFor(select.value)?.default_strength??1;await save();if(document.activeElement===document.body)pickers[index]?.button.focus();};
        strength.onchange=()=>{if(!strength.checkValidity()){message.textContent=(globalThis.studioEnglish ? "Strength must be between 0 and 2." : "Сила: от 0 до 2.");return;}choice.strength=Number(strength.value);save();};
        remove.onclick=()=>{choices.splice(index,1);save();};list.append(row);pickers.push(boundedPicker(select));
      });
      show();lock();
    }
    function lock(){const locked=pending||config.locked()||!config.get();for(const control of list.querySelectorAll('input,select,button'))control.disabled=locked;pickers.forEach(p=>p.sync());add.disabled=locked||!data||choices.length>=8;reload.disabled=pending;}
    function update(){
      if(!data)return;const current=config.get(),signature=current?.key;
      if(signature!==key&&!pending){key=signature;const g=current?.generation||{};
        const name=Object.hasOwn(g,'extra_lora')?g.extra_lora:data.selected||'';
        choices=Array.isArray(g.extra_loras)?g.extra_loras.map(x=>({...x})):name?[{name,strength:g.extra_lora_strength??data.strength??itemFor(name)?.default_strength??1}]:[];
        draw();
      }
      lock();
    }
    async function save(){
      if(pending||config.locked())return;
      if(new Set(choices.filter(x=>x.name).map(x=>x.name)).size!==choices.filter(x=>x.name).length){message.textContent=(globalThis.studioEnglish ? "This LoRA is already selected." : "Эта LoRA уже добавлена.");return;}
      pending=true;lock();
      try{await config.set(values());key=null;}
      catch(e){message.textContent=e.message;key=null;pending=false;lock();return;}
      finally{pending=false;}
      update();
    }
    add.onclick=()=>{choices.push({name:'',strength:1});draw();pickers.at(-1).button.focus();};
    async function refresh(){reload.disabled=true;try{data=await loadCatalog();key=null;update();}catch(e){message.textContent=e.message;}finally{lock();}}
    reload.onclick=refresh;refresh();
    return {values:()=>data?values():{},update,box};
  }
  window.studioLoraControl={mount};
  if(location.pathname==='/'||location.pathname==='/index.html'){
    let pendingChoice={extra_lora:'',extra_lora_strength:1};
    window.studioSceneLora=mount(document.getElementById('scene-form'),{get:()=>sceneObject()?{key:state.selected+':'+state.scene+':'+JSON.stringify(sceneObject().generation),generation:draft('scene')?.values?.generation||sceneObject().generation}:{key:'new',generation:pendingChoice},locked:()=>state.busy||hasActiveJob(),set:choice=>{if(sceneObject())remember('scene');else pendingChoice=choice;}});
    window.studioSceneLora.applyPending=async()=>{if(!pendingChoice.extra_lora||!sceneObject())return;state.project=await api(apiPath(),'PUT',{revision:state.project.revision,scenes:[{index:state.scene,generation:{...sceneObject().generation,...pendingChoice}}]});pendingChoice={extra_lora:'',extra_lora_strength:1};};
    window.studioSceneLora.resetPending=()=>{pendingChoice={extra_lora:'',extra_lora_strength:1};};
    const old=window.studioUX.update;window.studioUX.update=()=>{old();window.studioSceneLora.update();};
    document.getElementById('render-scene').before(window.studioSceneLora.box);
  }
  if(location.pathname==='/clip-editor.html'){
    window.studioClipLora=mount(document.querySelector('.apply-card'),{get:()=>project?{key:project.id+':'+JSON.stringify(project.lora),generation:project.lora}:null,locked:()=>!!inProgress()||!!project?.trashed,set:choice=>perform(async()=>{project=await api('/api/clip-edits/'+project.id+'/lora',{revision:project.revision,...choice});render();})});
    document.getElementById('apply').before(window.studioClipLora.box);
  }
  window.dispatchEvent(new Event('studio-lora-ready'));
})();
