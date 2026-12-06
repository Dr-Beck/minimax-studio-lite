'use strict';
// Theme-only presentation: move the original controls, never duplicate their saves.
(() => {
  const $=id=>document.getElementById(id),flower=()=>true;
  const homes=new Map();
  function home(node){if(!node||homes.has(node))return;const marker=node.studioHomeMarker||document.createComment('theme home');if(!node.studioHomeMarker)node.before(marker);homes.set(node,marker);}
  function restore(node){const marker=homes.get(node);if(marker?.isConnected)marker.after(node);}
  let heading,scenes,group,writer,menu,summary,panel,controls=[],gpuMenu;
  let loraMenu,loraSummary;
  function positionMenus(){
    if(!flower())return;
    for(const panel of document.querySelectorAll('#flowers-writer[open] .flowers-writer-panel,#flowers-gpu[open] .flowers-gpu-panel,.flowers-lora-menu[open] .flowers-lora-panel')){
      panel.style.translate='0px 0px';
      const rect=panel.getBoundingClientRect();
      if(panel.closest('.studio-header'))panel.style.setProperty('--menu-space',Math.max(80,innerHeight-rect.top-12)+'px');
      const left=Math.max(12,Math.min(rect.left,innerWidth-12-rect.width));
      panel.style.translate=(left-rect.left)+'px 0px';
    }
  }
  document.addEventListener('toggle',()=>requestAnimationFrame(positionMenus),true);
  window.addEventListener('resize',positionMenus);
  function syncOptions(){
    const ideaLabel=$('idea')?.closest('label');
    if(ideaLabel?.firstChild?.nodeType===Node.TEXT_NODE){const title=document.createElement('span');title.className='flowers-idea-title';ideaLabel.firstChild.replaceWith(title);title.textContent=(globalThis.studioEnglish ? "What video would you like to create?" : "Какое видео хотите получить?");}
    const box=window.studioSceneLora?.box;
    if(box&&!loraMenu){
      loraMenu=document.createElement('details');loraMenu.className='flowers-lora-menu';
      loraSummary=document.createElement('summary');loraSummary.setAttribute('aria-label',(globalThis.studioEnglish ? "Choose LoRA" : "Выбрать LoRA"));
      const content=document.createElement('div');content.className='flowers-lora-panel';
      content.append(...box.childNodes);loraMenu.append(loraSummary,content);box.append(loraMenu);
      loraMenu.open=!flower();
    }
    if(loraMenu){
      const selected=[...box.querySelectorAll('select')].filter(x=>x.value),name=selected.map(x=>x.selectedOptions[0]?.textContent||x.value).join(', ');
      const text=selected.length>1?'LoRA · '+selected.length:name||'+ LoRA';if(loraSummary.textContent!==text)loraSummary.textContent=text;
      loraSummary.title=name||(globalThis.studioEnglish ? "Choose LoRA for this video" : "Выбрать LoRA для этого видео");
    }
    const picker=$('scene-characters-dialog');
    if(picker&&!picker.querySelector('.flowers-create-character')){
      const link=document.createElement('a');link.className='flowers-create-character';link.href='/characters.html';link.textContent=(globalThis.studioEnglish ? "Create character" : "Создать персонажа");picker.querySelector('.button-row')?.prepend(link);
    }
    const label=$('scene-generation-method')?.closest('label');
    if(label?.firstChild?.nodeType===Node.TEXT_NODE){label.dataset.flowerOriginal??=label.firstChild.textContent;label.firstChild.textContent=flower()?(globalThis.studioEnglish ? "Method" : "Метод"):label.dataset.flowerOriginal;}
  }
  function restoreScenes(){restore(heading);restore(scenes);group?.remove();}
  function placeScenes(){
    restoreScenes();
    if(!flower()||!scenes||!$('projects'))return;
    const selected=$('projects').querySelector('.project-row:has([aria-current=true])');
    if(!selected)return;
    selected.after(group);group.append(heading,scenes);
    heading.querySelector('span').textContent=(globalThis.studioEnglish ? "Scenes in this project" : "Сцены этого проекта");
  }
  function syncWriter(){
    syncOptions();
    if(!menu)return;
    const local=$('writer-reasoning'),quick=$('quick-effort'),model=$('quick-model');
    if(!$('local-writer-choice').dataset.status)return;
    for(const [node,label] of controls)label.hidden=node.hidden;
    const effort=!local.hidden?local:!quick.hidden?quick:null;
    const mode=effort?.value||'';
    const name=!model.hidden?model.selectedOptions[0]?.textContent:$('local-writer-choice').textContent;
    const modelName=(name||(globalThis.studioEnglish ? "Choose a writer" : "Выбрать сценариста")).replace(/^(?:Сценарист|Scriptwriter|Writer)\s*·\s*/,'');
    const modelLabel=summary.querySelector('.writer-model-name'),chip=summary.querySelector('.writer-effort-chip');
    if(modelLabel.textContent!==modelName)modelLabel.textContent=modelName;
    chip.hidden=!mode;if(chip.textContent!==(' · '+mode))chip.textContent=' · '+mode;
    summary.title=(globalThis.studioEnglish ? "Scriptwriter model and reasoning effort" : "Сценарист: модель и глубина размышления");
    const status=$('local-writer-choice').dataset.status||'';
    if(summary.dataset.status!==status)summary.dataset.status=status;
    window.studioChromeCache?.saveWriter(modelName,mode,status);
    const saving=$('writer-saving');if(saving)saving.classList.toggle('flowers-idle-hint',saving.textContent===(globalThis.studioEnglish ? "Use Scriptwriter to choose a model and adjust settings" : "Выбор и настройки — кнопка «Сценарист»"));
    $('flowers-reasoning-unavailable').hidden=!!effort;
  }
  function initWriter(){
    if(menu||!$('local-writer-choice')||!$('writer-reasoning'))return;
    writer=$('writer-inline');menu=$('flowers-writer')||document.createElement('details');menu.id='flowers-writer';
    summary=menu.querySelector('summary')||document.createElement('summary');summary.setAttribute('aria-label',(globalThis.studioEnglish ? "Scriptwriter model and reasoning effort" : "Сценарист: модель и глубина размышления"));
    if(!summary.querySelector('.writer-model-name'))summary.innerHTML='<span class="writer-model-name"></span><span class="writer-effort-chip" hidden></span>';
    panel=menu.querySelector('.flowers-writer-panel')||document.createElement('div');panel.className='flowers-writer-panel';
    for(const [id,title] of [['quick-model',(globalThis.studioEnglish ? "Model" : "Модель")],['quick-effort',(globalThis.studioEnglish ? "Reasoning effort" : "Глубина размышления")],['writer-reasoning',(globalThis.studioEnglish ? "Reasoning effort" : "Глубина размышления")]]){
      const node=$(id),label=document.createElement('label');home(node);label.textContent=title;label.htmlFor=id;controls.push([node,label]);panel.append(label);
    }
    const unavailable=document.createElement('small');unavailable.id='flowers-reasoning-unavailable';unavailable.textContent=(globalThis.studioEnglish ? "The selected service controls reasoning effort." : "Глубиной размышления управляет выбранный сервис.");panel.append(unavailable);
    const choose=document.createElement('button');choose.type='button';choose.textContent=(globalThis.studioEnglish ? "Choose another scriptwriter" : "Выбрать другого сценариста");choose.onclick=()=>{menu.open=false;window.localWriter?.open();};panel.append(choose);
    menu.append(summary,panel);writer.prepend(menu);
    // With no selected model there are no reasoning controls to adjust.
    // Go straight to the same model choices as first setup.
    summary.addEventListener('click',e=>{
      if($('local-writer-choice').classList.contains('active-writer'))return;
      const open=window.studioChooseWriter||window.localWriter?.open;
      if(!open)return;
      e.preventDefault();menu.open=false;open();
    });
    document.addEventListener('pointerdown',e=>{if(!menu.contains(e.target))menu.open=false;if(gpuMenu&&!gpuMenu.contains(e.target))gpuMenu.open=false;});
    document.addEventListener('keydown',e=>{if(e.key==='Escape'&&menu.open){menu.open=false;summary.focus();}if(e.key==='Escape'&&gpuMenu?.open)gpuMenu.open=false;});
    menu.addEventListener('toggle',()=>{if(menu.open)syncWriter();});
    apply();setInterval(syncWriter,750);
  }
  function apply(){
    const active=flower();
    syncOptions();if(loraMenu)loraMenu.open=!active;
    if(menu){menu.open=false;for(const [node,label] of controls){if(active)label.append(node);else restore(node);}syncWriter();}
    const saving=$('writer-saving');if(saving&&panel){home(saving);if(active)panel.append(saving);else restore(saving);}
    const gpu=$('job-gpu'),picker=$('generation-gpu')?.closest('label');
    if(gpu&&picker){home(gpu);home(picker);if(active){document.querySelector('.studio-header').append(gpuMenu);gpuMenu.querySelector('summary').append(gpu);gpuMenu.querySelector('.flowers-gpu-panel').append(picker);}else{restore(gpu);restore(picker);gpuMenu.remove();}}
    const unload=$('unload-all-models');if(unload){if(active)gpuMenu.querySelector('summary').append(unload);else document.querySelector('.studio-nav').append(unload);}
    if(heading)heading.querySelector('span').textContent=active?(globalThis.studioEnglish ? "Scenes in this project" : "Сцены этого проекта"):(globalThis.studioEnglish ? "SCENES" : "СЦЕНЫ");
    placeScenes();
    const rail=$('creation-options');if(rail&&!rail.querySelector('.flowers-rail-title')){const title=document.createElement('h2');title.className='flowers-rail-title';title.textContent=(globalThis.studioEnglish ? "For this video" : "Для этого видео");rail.prepend(title);}
    for(const [selector,title] of [['#output-folder-open',(globalThis.studioEnglish ? "My videos" : "Мои видео")],['#aspect',(globalThis.studioEnglish ? "Format" : "Формат")]]){
      const node=document.querySelector(selector);if(!node)continue;
      const text=node.matches('input,select')?node.closest('label').firstChild:node.firstChild;
      if(text?.nodeType===Node.TEXT_NODE){node.dataset.flowerOriginal??=text.textContent;text.textContent=active?title:node.dataset.flowerOriginal;}
    }
  }
  function init(){
    heading=document.querySelector('.scenes-heading');scenes=$('scenes');home(heading);home(scenes);
    group=document.createElement('section');group.className='flowers-scenes';group.setAttribute('aria-label',(globalThis.studioEnglish ? "Scenes in the selected project" : "Сцены выбранного проекта"));
    gpuMenu=$('flowers-gpu')||document.createElement('details');gpuMenu.id='flowers-gpu';if(!gpuMenu.querySelector('summary'))gpuMenu.innerHTML=("<summary aria-label=\"" + (globalThis.studioEnglish ? "GPU monitoring and selection" : "Показатели и выбор видеокарт") + "\"></summary><div class=\"flowers-gpu-panel\"></div>");
    const art=document.createElement('div');art.className='flowers-corner';art.setAttribute('aria-hidden','true');
    (document.querySelector('.sidebar')||document.querySelector('.editor-history')||document.body).append(art);
    window.studioFlowers={restoreScenes,placeScenes};
    new MutationObserver(apply).observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']});
    initWriter();const observer=new MutationObserver(()=>{initWriter();if(menu)observer.disconnect();});if(!menu)observer.observe(document.body,{childList:true,subtree:true});
    apply();document.documentElement.dataset.shellReady='true';
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',init,{once:true});else init();
})();
