'use strict';
// Independent, revision-aware scene-level motion library.
function installMotionLibrary({request}) {
  const $ = id => document.getElementById(id);
  const list = $('motion-list'), status = $('motion-list-status');
  const search = $('motion-search'), toggle = $('motion-trash-toggle');
  const pending = new Map();
  let trashed = false, rows = [], busy = false, loadEpoch = 0;

  function element(tag, value, className) {
    const node = document.createElement(tag);
    node.textContent = value;
    if (className) node.className = className;
    return node;
  }
  const itemKey = item => `${item.project_id}:${item.scene_index}`;
  const itemURL = item => '/motion.html?project_id='+encodeURIComponent(item.project_id)+'&scene_index='+encodeURIComponent(item.scene_index)+'&from=hub';
  const itemTitle = item => String(item.title || item.project_title || item.scene_title || (globalThis.studioEnglish?"Untitled motion":"Движение без названия"));
  const actionsOf = item => Array.isArray(item.actions) ? item.actions.filter(v=>typeof v==='string'&&v.trim()) : [];
  const folded = value => String(value||'').toLocaleLowerCase('ru');
  function formatDate(value, precise=false) {
    const date = new Date(value);
    return value && Number.isFinite(date.getTime()) ? new Intl.DateTimeFormat('ru-RU',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',...(precise?{fractionalSecondDigits:3}:{})}).format(date) : '';
  }
  function syncControls() {
    toggle.disabled = busy;
    $('motion-new').disabled = busy;
    list.querySelectorAll('button').forEach(button=>{button.disabled=busy;});
  }
  function addThumbnail(card, item) {
    if (!item.main_still_url) return;
    try {
      const u = new URL(item.main_still_url,location.origin);
      if (u.origin!==location.origin || u.pathname!=='/api/motion/file') return;
      const img=document.createElement('img');img.className='motion-list-thumb';img.src=u.href;img.alt='';img.loading='lazy';img.onerror=()=>img.remove();card.append(img);
    } catch {}
  }
  function addActions(body, item, query, name) {
    const actions=actionsOf(item);
    if (!actions.length) {
      if (!item.empty && item.preview_available===true) return;
      const summary=item.empty?(globalThis.studioEnglish?"Empty draft":"Пустой черновик"):item.mode==='phone'?(globalThis.studioEnglish?"Phone intro":"Заставка с телефоном"):(globalThis.studioEnglish?"No description yet":"Содержание пока не описано");
      if (folded(summary)!==folded(name)) body.append(element('p',summary,'motion-card-summary'));
      return;
    }
    const first=actions.slice(0,3).join(' → ');
    if (folded(first)!==folded(name)) body.append(element('p',first,'motion-card-summary'));
    if (actions.length<=3) return;
    const details=document.createElement('details');details.className='motion-card-more';
    const extra=element('summary',`${(globalThis.studioEnglish?"All actions · ":"Все действия · ")}${actions.length}`);
    details.append(extra);
    const match=query?actions.findIndex((action,i)=>i>=3&&folded(action).includes(query)):-1;
    if(match>=0){details.open=true;details.append(element('p',`${(globalThis.studioEnglish?"Found in action ":"Найдено в действии ")}${match+1}`,'motion-card-match'));}
    const ordered=document.createElement('ol');
    for(const action of actions)ordered.append(element('li',action));
    details.append(ordered);body.append(details);
  }
  function addMetadata(body, item, name, precise) {
    const meta=[];
    if (item.mode==='phone'&&!folded(name).includes('телефон')) meta.push((globalThis.studioEnglish?"Phone example":"Пример с телефоном"));
    if (typeof item.duration==='number'&&Number.isFinite(item.duration)&&item.duration>0) {
      meta.push(new Intl.NumberFormat(globalThis.studioEnglish ? 'en-US' : 'ru-RU',{maximumFractionDigits:2}).format(item.duration)+(globalThis.studioEnglish?" s":" с"));
    }
    if(item.preview_available===true)meta.push((globalThis.studioEnglish?"Preview ready":"Макет готов"));
    else if(item.preview_note&&!item.empty&&folded(item.preview_note)!==folded(name))meta.push(item.preview_note);
    const created=formatDate(item.created_at,precise),updated=formatDate(item.updated_at,precise);
    if(item.empty && created)meta.push((globalThis.studioEnglish?"Created ":"Создано ")+created);
    else if(item.empty && updated)meta.push((globalThis.studioEnglish?"Modified ":"Изменено ")+updated);
    if(meta.length)body.append(element('p',meta.join(' · '),'motion-card-meta'));
  }
  function cardFor(item, query, precise) {
    const card=element('article','','motion-library-card');addThumbnail(card,item);
    const body=element('div','','motion-card-body'),heading=element('div','','motion-card-heading'),name=itemTitle(item);
    if (!trashed) {
      const link=element('a',name,'motion-card-title');link.href=itemURL(item);heading.append(link);
    } else heading.append(element('strong',name,'motion-card-title'));
    const remove=element('button',trashed?(globalThis.studioEnglish?"Restore":"Восстановить"):'×',trashed?'motion-restore':'motion-trash');
    remove.type='button';
    remove.setAttribute('aria-label',trashed?(globalThis.studioEnglish?"Restore motion “":"Восстановить движение «")+name+'»':(globalThis.studioEnglish?"Move to trash: motion “":"В корзину: движение «")+name+'»');
    remove.title=trashed?(globalThis.studioEnglish?"Restore motion from trash":"Вернуть движение из корзины"):(globalThis.studioEnglish?"Move motion to trash":"Отправить движение в корзину");
    remove.onclick=()=>mutate(trashed?'restore':'trash',item);heading.append(remove);body.append(heading);
    addActions(body,item,query,name);addMetadata(body,item,name,precise);
    if (!trashed) {
      const buttons=element('div','','motion-card-actions'),copy=element('button',(globalThis.studioEnglish?"Create copy":"Создать копию"));
      copy.type='button';copy.setAttribute('aria-label',(globalThis.studioEnglish?"Create a copy of motion “":"Создать копию движения «")+name+'»');
      copy.onclick=()=>mutate('duplicate',item);buttons.append(copy);body.append(buttons);
    }
    card.append(body);return card;
  }
  function render() {
    const query=folded(search.value.trim());list.replaceChildren();
    const filtered=rows.filter(item=>[itemTitle(item),item.project_title,...actionsOf(item)].filter(Boolean).map(folded).join(' ').includes(query));
    const sameSecond=new Map();
    for(const item of filtered){if(!item.empty)continue;const time=new Date(item.created_at||item.updated_at).getTime();if(Number.isFinite(time)){const second=Math.floor(time/1000);sameSecond.set(second,(sameSecond.get(second)||0)+1);}}
    for(const item of filtered){const time=new Date(item.created_at||item.updated_at).getTime();list.append(cardFor(item,query,item.empty&&Number.isFinite(time)&&sameSecond.get(Math.floor(time/1000))>1));}
    if (!filtered.length) status.textContent=query?(globalThis.studioEnglish?"No results. Try another name or action.":"Ничего не найдено. Попробуйте другое название или действие."):trashed?(globalThis.studioEnglish?"Trash is empty.":"Корзина пуста."):(globalThis.studioEnglish?"No saved motions yet. Create your first one.":"Пока нет сохранённых движений. Создайте первое.");
    else status.textContent='';
    syncControls();
  }
  async function load() {
    const epoch=++loadEpoch;status.textContent=(globalThis.studioEnglish?"Loading motions…":"Загружаем движения…");
    try {
      const result=await request('/api/motion/list'+(trashed?'?trashed=1':''));
      if(epoch!==loadEpoch)return false;
      rows=Array.isArray(result.motions)?result.motions:[];render();return true;
    } catch(error) {
      if(epoch===loadEpoch){rows=[];list.replaceChildren();status.textContent=(globalThis.studioEnglish?"Could not load motions: ":"Не удалось загрузить движения: ")+error.message;}
      return false;
    }
  }
  function duplicateRequest(item) {
    const operationKey=itemKey(item)+':'+item.revision, storageKey='motion-duplicate:'+operationKey;
    if(!pending.has(operationKey)) {
      let saved;try{saved=sessionStorage.getItem(storageKey);}catch{}
      pending.set(operationKey,saved||crypto.randomUUID());
      try{sessionStorage.setItem(storageKey,pending.get(operationKey));}catch{}
    }
    return {operationKey,storageKey,requestId:pending.get(operationKey)};
  }
  async function mutate(action,item) {
    if(busy)return;
    busy=true;syncControls();status.textContent=action==='duplicate'?(globalThis.studioEnglish?"Creating copy…":"Создаём копию…"):action==='trash'?(globalThis.studioEnglish?"Moving to trash…":"Перемещаем в корзину…"):(globalThis.studioEnglish?"Restoring motion…":"Восстанавливаем движение…");
    let focusTarget=null;
    const payload={project_id:item.project_id,scene_index:item.scene_index,revision:item.revision};
    const identity=action==='duplicate'?duplicateRequest(item):null;
    if(identity)payload.request_id=identity.requestId;
    try {
      const result=await request('/api/motion/library/'+action,payload);
      if(identity) {
        pending.delete(identity.operationKey);try{sessionStorage.removeItem(identity.storageKey);}catch{}
        const loaded=await load();
        const message=(result.notice||(result.preview_copied?(globalThis.studioEnglish?"Copy created with preview.":"Копия создана вместе с макетом."):(globalThis.studioEnglish?"Copy created. Recalculate the preview.":"Копия создана. Пересчитайте макет.")))+(loaded?'':(globalThis.studioEnglish?" The list was not refreshed.":" Список не обновился."));
        status.replaceChildren(document.createTextNode(message+' '));
        const link=element('a',(globalThis.studioEnglish?"Open copy":"Открыть копию"));link.href=itemURL(result);status.append(link);focusTarget=link;
      } else {
        const loaded=await load();
        status.textContent=loaded?(action==='trash'?(globalThis.studioEnglish?"Motion is in the trash. You can restore it.":"Движение в корзине. Его можно восстановить."):(globalThis.studioEnglish?"Motion restored.":"Движение восстановлено.")):(globalThis.studioEnglish?"Action completed, but the list did not refresh. Open the section again.":"Действие выполнено, но список не обновился. Откройте раздел снова.");
        focusTarget=toggle;
      }
    } catch(error) {
      if(error.status===409) {
        const loaded=await load();
        status.textContent=loaded?(globalThis.studioEnglish?"Motion changed. Check the updated data and retry.":"Движение изменилось. Проверьте обновлённые данные и повторите действие."):(globalThis.studioEnglish?"Motion changed, but the list did not refresh. Open the section again.":"Движение изменилось, но список не обновился. Откройте раздел снова.");
      } else status.textContent=error.message;
    } finally {busy=false;syncControls();focusTarget?.focus();}
  }
  search.oninput=render;
  toggle.onclick=()=>{
    if(busy)return;
    trashed=!trashed;toggle.setAttribute('aria-pressed',String(trashed));toggle.textContent=trashed?(globalThis.studioEnglish?"Back to motions":"К движениям"):(globalThis.studioEnglish?"Trash":"Корзина");
    $('motion-library-title').textContent=trashed?(globalThis.studioEnglish?"Motion trash":"Корзина движений"):(globalThis.studioEnglish?"Saved motions":"Сохранённые движения");
    // Remove the previous scope before the asynchronous response arrives.
    rows=[];list.replaceChildren();load();
  };
  $('motion-new').onclick=async()=>{
    if(busy)return;
    busy=true;syncControls();
    try{const created=await request('/api/motion/create',{});location.href=itemURL(created);}
    catch(error){status.textContent=error.message;busy=false;syncControls();}
  };
  load().finally(()=>window.studioPageReady?.done('content'));
}
