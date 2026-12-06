'use strict';
// Additional learned effects. RefMods and the accelerator have their own controls.
(() => {
  const $ = id => document.getElementById(id);
  if(location.pathname!=='/loras.html'){
    window.studioLoraLibrary={open:()=>{location.href='/loras.html';}};return;
  }
  const dialog=document.createElement('dialog');dialog.id='lora-library-dialog';dialog.className='lora-page';
  dialog.innerHTML=`<div class="library-heading"><div><h1>LoRA</h1><p class="muted">${globalThis.studioEnglish ? "Effects and styles. Choose LoRAs in the generation settings." : "Эффекты и стиль. Выбирайте LoRA в параметрах нужной генерации."}</p></div><button type="button" id="lora-import">${globalThis.studioEnglish ? "＋ Add file" : "＋ Добавить файл"}</button><input type="file" id="lora-file" accept=".safetensors" hidden></div>
    <div class="library-toolbar"><input id="lora-search" type="search" aria-label="${globalThis.studioEnglish ? "Find a LoRA" : "Найти LoRA"}" placeholder="${globalThis.studioEnglish ? "Find a LoRA" : "Найти LoRA"}"><button type="button" id="lora-refresh">${globalThis.studioEnglish ? "Refresh" : "Обновить"}</button><button type="button" id="lora-folder">${globalThis.studioEnglish ? "LoRA folder" : "Папка LoRA"}</button></div><p id="lora-library-message" role="status"></p><div id="lora-library-cards" class="lora-gallery"></div><p id="lora-import-message" role="status"></p>
    <details id="lora-download-details"><summary>${globalThis.studioEnglish ? "Download LoRA from a link" : "Скачать LoRA по ссылке"}</summary><form id="lora-plan-form"><label for="lora-url">${globalThis.studioEnglish ? "Hugging Face file" : "Файл Hugging Face"}<input id="lora-url" type="url" required placeholder="https://huggingface.co/…/LoRA.safetensors"></label><button type="submit" id="lora-plan-button">${globalThis.studioEnglish ? "Check" : "Проверить"}</button></form><div id="lora-download-plan" hidden></div><label id="lora-threads-label" for="lora-download-threads" hidden>${globalThis.studioEnglish ? "Threads" : "Потоки"}<select id="lora-download-threads"><option value="1">1</option><option value="4">4</option><option value="8">8</option><option value="16" selected>16</option></select></label><button type="button" id="lora-download-start" class="primary" hidden>${globalThis.studioEnglish ? "Download" : "Скачать"}</button><p id="lora-plan-message" role="status"></p></details><div id="lora-download-state" hidden><p id="lora-download-message" role="status"></p><progress id="lora-download-progress" max="1" value="0"></progress><button type="button" id="lora-download-cancel" hidden>${globalThis.studioEnglish ? "Cancel download" : "Отменить скачивание"}</button></div>`;
  document.querySelector('main').append(dialog);dialog.show();
  const recommended=document.createElement('div');recommended.id='lora-recommended';$('lora-import-message').after(recommended);
  const filters=document.createElement('details');filters.id='lora-filters';
  filters.innerHTML=("<summary>" + (globalThis.studioEnglish ? "LoRA folders and filters" : "Папки и фильтр LoRA") + "</summary><p class=\"muted\">" + (globalThis.studioEnglish ? "Studio always searches this folder" : "Папка этой Studio читается всегда:") + " <span id=\"lora-studio-path\"></span></p><label class=\"check-inline\"><input type=\"checkbox\" id=\"lora-include-external\"> " + (globalThis.studioEnglish ? "Show all LoRAs from connected ComfyUI installations" : "Показывать все LoRA из подключённых ComfyUI") + "</label><label>" + (globalThis.studioEnglish ? "Additional LoRA folders" : "Дополнительные папки LoRA") + "<textarea id=\"lora-filter-folders\" rows=\"3\" placeholder=\"" + (globalThis.studioEnglish ? "One folder per line, such as C:\\ComfyUI\\models\\loras\\minimax" : "Одна папка на строку. Например: C:\\ComfyUI\\models\\loras\\minimax") + "\"></textarea></label><label class=\"check-inline\"><input type=\"checkbox\" id=\"lora-hide-incompatible\"> " + (globalThis.studioEnglish ? "Hide known incompatible LoRAs" : "Скрывать распознанные несовместимые LoRA") + "</label><button type=\"button\" id=\"lora-filter-save\">" + (globalThis.studioEnglish ? "Apply filter" : "Применить фильтр") + "</button><p id=\"lora-filter-message\" role=\"status\"></p><label class=\"check-inline\"><input type=\"checkbox\" id=\"lora-show-hidden\"> " + (globalThis.studioEnglish ? "Show manually hidden items" : "Показать скрытые вручную") + "</label>");
  dialog.querySelector('.library-toolbar').after(filters);let filtersLoaded=false;
  const editor=document.createElement('dialog');editor.className='studio-dialog lora-editor';editor.id='lora-card-editor';document.body.append(editor);
  let catalog = null, plan = null, polling = null, revision = 0, session = 0, fieldId = 0, busy = false, lastDownload = '', transferActive = false;
  const activeStates = new Set(['planning', 'downloading', 'verifying', 'cancelling']);
  async function api(path, method = 'GET', body) {
    const response = await fetch(path, {method, cache:'no-store', signal:AbortSignal.timeout(120000),
      ...(body === undefined ? {} : {headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)})});
    const result = await response.json();
    if (!response.ok) throw Error(result.error || (globalThis.studioEnglish ? "Could not complete the LoRA action." : "Не удалось выполнить действие с LoRA."));
    return result;
  }
  const bytes = value => Number.isFinite(Number(value)) && value != null ? `${(Number(value) / 1024 ** 2).toFixed(1)} ${globalThis.studioEnglish ? "MiB" : "МиБ"}` : (globalThis.studioEnglish ? "unknown size" : "размер неизвестен");
  function compatibility(value) {
    if (value === 'accelerator') return (globalThis.studioEnglish ? "Choose acceleration in generation settings." : "Ускоритель выбирается в параметрах генерации.");
    if (value === 'known_h3') return (globalThis.studioEnglish ? "Listed for MiniMax H3. Check the author’s notes for quality and mode compatibility." : "Указана MiniMax H3. Это не проверка качества или совместимости со всеми режимами; сверьтесь с автором.");
    if (value === 'incompatible') return (globalThis.studioEnglish ? "This file is incompatible with MiniMax H3 and cannot be enabled." : "Файл определён как несовместимый с MiniMax H3. Подключение недоступно.");
    return (globalThis.studioEnglish ? "Compatibility with MiniMax H3 is unconfirmed." : "Совместимость с MiniMax H3 не подтверждена.");
  }
  const selectable = item => item && item.selectable !== false && item.kind !== 'accelerator' && !['incompatible', 'accelerator'].includes(item.compatibility);
  function text(tag, value, className) { const node = document.createElement(tag); node.textContent = value; if (className) node.className = className; return node; }
  function action(label, handler) { const button = text('button', label); button.type = 'button'; button.onclick = handler; return button; }
  async function run(message, handler) {
    if (busy) return;
    busy = true; message.textContent = '';
    const controls = [...dialog.querySelectorAll('button,input,select,textarea')].filter(node => node.id!=='lora-download-cancel');
    const disabled = controls.map(node => node.disabled); controls.forEach(node => { node.disabled = true; });
    try { await handler(); } catch (error) { message.textContent = error.message; }
    finally { controls.forEach((node, i) => { node.disabled = disabled[i]; }); busy = false; syncControls(); }
  }
  function syncControls(){
    // The transfer card already shows the file, progress and cancel action.
    recommended.hidden=transferActive;
    $('lora-download-details').hidden=transferActive;
    $('lora-import').disabled=busy||transferActive;$('lora-plan-button').disabled=busy||transferActive;
    $('lora-download-threads').disabled=busy||transferActive;$('lora-download-start').disabled=busy||transferActive||!plan||plan.compatibility==='incompatible';
  }
  function field(label,value,multiline=false){const wrapper=text('label',label),control=document.createElement(multiline?'textarea':'input');control.id=`lora-field-${++fieldId}`;wrapper.htmlFor=control.id;control.value=value||'';control.maxLength=multiline?2000:160;if(multiline)control.rows=2;wrapper.append(control);return{wrapper,control};}
  function edit(item){
    editor.replaceChildren();const heading=text('div','', 'section-heading');heading.append(text('h2',item.title||item.name),action('×',()=>editor.close()));heading.lastChild.setAttribute('aria-label',(globalThis.studioEnglish ? "Close LoRA settings" : "Закрыть настройки LoRA"));editor.append(heading);
    const strength=field((globalThis.studioEnglish ? "Default strength" : "Сила по умолчанию"),String(item.default_strength??1));strength.control.type='number';strength.control.min='0';strength.control.max='2';strength.control.step='.05';
    const trigger=field((globalThis.studioEnglish ? "Trigger phrase" : "Фраза для промпта"),item.trigger_words,true);trigger.control.placeholder=(globalThis.studioEnglish ? "For example, r34l1sm" : "Например: r34l1sm");
    const auto=text('label',(globalThis.studioEnglish ? "Add the phrase automatically" : "Добавлять фразу автоматически"),'check-inline'),check=document.createElement('input');check.type='checkbox';check.checked=item.auto_trigger!==false;auto.prepend(check);
    const hiddenLabel=text('label',(globalThis.studioEnglish ? "Hide in the library and future selection lists" : "Скрыть из библиотеки и новых списков выбора"),'check-inline'),hidden=document.createElement('input');hidden.id='lora-card-hidden';hidden.type='checkbox';hidden.checked=!!item.hidden;hiddenLabel.prepend(hidden);
    const withHelp=(field,label,description,example)=>{const row=document.createElement('div'),help=document.createElement('studio-help');row.className='studio-help-field';help.setAttribute('label',label);help.setAttribute('text',description);help.setAttribute('example',example);row.append(field,help);return row;};
    editor.append(withHelp(strength.wrapper,(globalThis.studioEnglish ? "What is LoRA strength?" : "Что такое сила LoRA?"),(globalThis.studioEnglish ? "Controls how much the LoRA affects generation." : "Определяет степень влияния LoRA на генерацию."),(globalThis.studioEnglish ? "0 removes the effect. 1 applies normal strength." : "0 выключает влияние, 1 задаёт обычную силу.")),withHelp(trigger.wrapper,(globalThis.studioEnglish ? "What is a trigger phrase?" : "Что такое фраза для промпта?"),(globalThis.studioEnglish ? "Words the LoRA author recommends including in the prompt." : "Слова, которые автор LoRA рекомендует добавить в промпт."),(globalThis.studioEnglish ? "if the author specifies r34l1sm, enter it here." : "если автор указал r34l1sm, впишите его сюда.")),auto,hiddenLabel);
    const details=document.createElement('details');details.append(text('summary',(globalThis.studioEnglish ? "Description and file" : "Описание и файл")));
    const title=field((globalThis.studioEnglish ? "Name" : "Название"),item.title),description=field((globalThis.studioEnglish ? "Description" : "Описание"),item.description,true);description.control.maxLength=4000;
    details.append(title.wrapper,description.wrapper,text('p',item.path,'lora-path'),text('p',item.source_url||(globalThis.studioEnglish ? "Local file" : "Локальный файл"),'lora-path'),action((globalThis.studioEnglish ? "Open folder" : "Открыть папку"),()=>run(message,()=>api('/api/loras/open-folder','POST',{name:item.name}))));editor.append(details);
    const message=text('p','');message.setAttribute('role','status');
    const saveButton=action((globalThis.studioEnglish ? "Save" : "Сохранить"),async()=>{
      const value=Number(strength.control.value);if(!strength.control.value||!Number.isFinite(value)||value<0||value>2){message.textContent=(globalThis.studioEnglish ? "Strength must be between 0 and 2." : "Сила: от 0 до 2.");return;}
      saveButton.disabled=true;
      try{await api('/api/loras/metadata','POST',{name:item.name,title:title.control.value,description:description.control.value,trigger_words:trigger.control.value,auto_trigger:check.checked,default_strength:value,hidden:hidden.checked});await refresh();editor.close();}catch(e){message.textContent=e.message;}finally{saveButton.disabled=false;}
    });editor.append(saveButton,message);editor.showModal();
  }
  function card(item){const node=text('button','', 'lora-tile');node.type='button';node.append(text('span',(item.title||'LoRA').slice(0,2).toUpperCase(),'lora-art'),text('h2',item.title||item.name),text('p',item.description||(globalThis.studioEnglish ? "Set strength and trigger phrase" : "Настроить силу и фразу для промпта"),'muted'));if(item.compatibility!=='known_h3'||item.selectable===false)node.append(text('small',item.compatibility_message||compatibility(item.compatibility),'muted'));node.onclick=()=>edit(item);return node;}
  function render(){const query=$('lora-search').value.trim().toLocaleLowerCase('ru');const items=[...catalog.items,...($('lora-show-hidden').checked?catalog.hidden_items||[]:[])].filter(x=>[x.title,x.description,x.name].join(' ').toLocaleLowerCase('ru').includes(query));$('lora-library-cards').replaceChildren(...items.map(item=>{const node=card(item);if(item.hidden)node.append(text('small',(globalThis.studioEnglish ? "Hidden from selection" : "Скрыта из выбора"),'muted'));return node;}));$('lora-library-message').textContent=items.length?`${items.length} ${globalThis.studioEnglish ? "LoRA files" : "файлов LoRA"}`:query?(globalThis.studioEnglish ? "No matches" : "Ничего не найдено"):(globalThis.studioEnglish ? "No LoRAs in the selected folders. Add a file or change the filter." : "В выбранных папках нет LoRA. Добавьте файл или измените фильтр.");syncControls();}
  $('lora-search').oninput=render;
  $('lora-show-hidden').onchange=render;
  $('lora-filter-save').onclick=()=>run($('lora-filter-message'),async()=>{
    await api('/api/loras/filters','POST',{include_external:$('lora-include-external').checked,hide_incompatible:$('lora-hide-incompatible').checked,folders:$('lora-filter-folders').value.split(/\r?\n/).map(x=>x.trim()).filter(Boolean)});
    filtersLoaded=false;await refresh();$('lora-filter-message').textContent=(globalThis.studioEnglish ? "Filter saved. Files and LoRAs in existing projects are unchanged." : "Фильтр сохранён. Файлы и LoRA в готовых проектах сохранены.");
  });
  async function refresh(preserve = false) {
    const current = ++revision, result = await api('/api/loras');
    if (current !== revision || !dialog.open) return;
    catalog = {...result, items:result.items || []}; render(preserve); showDownload(result.download);
    recommended.replaceChildren(...(result.recommended||[]).filter(item=>![...catalog.items,...(catalog.hidden_items||[])].some(row=>row.name.split('/').pop()===item.filename)).map(item=>{
      const box=text('div','');box.append(text('p',`${item.title} · ${globalThis.studioMessage?.(item.description) ?? item.description} ${globalThis.studioEnglish ? "Strength" : "Сила"} ${item.default_strength}${globalThis.studioEnglish ? " · phrase" : "; фраза"} ${item.trigger_words}.`),action((globalThis.studioEnglish ? "Check and download" : "Проверить и скачать"),()=>{$('lora-download-details').open=true;$('lora-url').value=item.url;$('lora-plan-form').requestSubmit();}));return box;
    }));
    document.dispatchEvent(new CustomEvent('studio:lora-library-changed', {detail:catalog}));
    if(!filtersLoaded&&result.filters){filtersLoaded=true;const f=result.filters;$('lora-include-external').checked=f.include_external;$('lora-hide-incompatible').checked=f.hide_incompatible;$('lora-filter-folders').value=f.folders.join('\n');$('lora-studio-path').textContent=f.studio_folder;}
  }
  document.addEventListener('studio:lora-folders-changed', () => { filtersLoaded=false; refresh().catch(error => { $('lora-library-message').textContent=error.message; }); });
  function showDownload(value) {
    if (!value) return;
    const status = value.status || 'idle'; transferActive = activeStates.has(status);
    $('lora-download-state').hidden = status === 'idle';
    const labels = {planning:(globalThis.studioEnglish ? "Checking link" : "Проверяем ссылку"), downloading:(globalThis.studioEnglish ? "Downloading" : "Скачиваем"), verifying:(globalThis.studioEnglish ? "Checking file" : "Проверяем файл"), completed:(globalThis.studioEnglish ? "LoRA downloaded and added to the gallery" : "LoRA скачана. добавлена в галерею"), cancelled:(globalThis.studioEnglish ? "Download canceled" : "Загрузка отменена"), error:(globalThis.studioEnglish ? "Download failed" : "Ошибка загрузки"), cancelling:(globalThis.studioEnglish ? "Canceling download" : "Отменяем загрузку")};
    $('lora-download-message').textContent = `${labels[status] || status}${value.filename ? ' · ' + value.filename : ''}${value.bytes_total ? ` · ${bytes(value.bytes_downloaded || 0)} / ${bytes(value.bytes_total)}` : ''}${value.message ? '. ' + value.message : ''}`;
    $('lora-download-progress').value = Math.max(0, Math.min(1, Number(value.progress) || 0));
    $('lora-download-progress').hidden = !transferActive;
    $('lora-download-cancel').hidden = !transferActive;
    $('lora-download-cancel').disabled = status === 'cancelling';
    if (status === 'completed') clearPlan();
    syncControls();
    const finished = status === 'completed' && lastDownload && lastDownload !== 'completed'; lastDownload = status;
    if (finished) refresh(true).catch(error => { $('lora-library-message').textContent = error.message; });
  }
  async function poll(currentSession) {
    if (!dialog.open || currentSession !== session) return;
    try { const result = await api('/api/loras/status'); if (dialog.open && currentSession === session) showDownload(result.download || result); }
    catch (error) { if (dialog.open && currentSession === session) { $('lora-download-state').hidden = false; $('lora-download-message').textContent = ((globalThis.studioEnglish ? "Could not refresh download status" : "Не удалось обновить состояние загрузки:") + " ") + error.message; } }
    if (dialog.open && currentSession === session) polling = setTimeout(() => poll(currentSession), 1500);
  }
  $('lora-refresh').onclick = () => run($('lora-library-message'), () => refresh(true));
  $('lora-folder').onclick = () => run($('lora-import-message'), async () => { await api('/api/loras/open-folder', 'POST', {}); $('lora-import-message').textContent = (globalThis.studioEnglish ? "LoRA folder opened." : "Папка LoRA открыта."); });
  $('lora-import').onclick = () => $('lora-file').click();
  $('lora-file').onchange = () => {
    const file = $('lora-file').files[0]; if (!file) return;
    run($('lora-import-message'), async () => {
      try {
        if (!file.name.toLowerCase().endsWith('.safetensors') || file.size > 4 * 1024 ** 3) throw Error((globalThis.studioEnglish ? "Choose a .safetensors file up to 4 GiB." : "Выберите .safetensors размером до 4 ГиБ."));
        $('lora-import-message').textContent = (globalThis.studioEnglish ? "Copying and checking file…" : "Копируем и проверяем файл…");
        const result = await new Promise((resolve, reject) => {
          const request = new XMLHttpRequest();
          request.open('POST', '/api/models/lora');
          request.setRequestHeader('Content-Type', 'application/octet-stream');
          request.setRequestHeader('X-File-Name', encodeURIComponent(file.name));
          request.upload.onprogress = event => {
            if (event.lengthComputable && event.total) $('lora-import-message').textContent = `${globalThis.studioEnglish ? "Copying…" : "Копируем…"} ${Math.round(event.loaded / event.total * 100)}%`;
          };
          request.onload = () => {
            let data = {};
            try { data = JSON.parse(request.responseText || '{}'); } catch {}
            if (request.status >= 200 && request.status < 300) resolve(data);
            else reject(Error(data.error || `${globalThis.studioEnglish ? "Server returned" : "Сервер вернул"} ${request.status}.`));
          };
          request.onerror = () => reject(Error((globalThis.studioEnglish ? "Cannot reach the server." : "Нет связи с сервером.")));
          request.send(file);
        });
        await refresh(true); $('lora-import-message').textContent = (globalThis.studioEnglish ? "LoRA added to the gallery." : "LoRA добавлена в галерею.");
      } finally { $('lora-file').value = ''; }
    });
  };
  function clearPlan() { plan = null; $('lora-download-plan').hidden = true; $('lora-download-start').hidden = true; $('lora-threads-label').hidden = true; syncControls(); }
  $('lora-url').oninput = clearPlan;
  $('lora-plan-form').onsubmit = event => {
    event.preventDefault(); if (busy) return;
    clearPlan(); const url = $('lora-url').value.trim();
    run($('lora-plan-message'), async () => {
      $('lora-plan-message').textContent = (globalThis.studioEnglish ? "Checking the file and repository details…" : "Проверяем файл и сведения репозитория…");
      const result = await api('/api/loras/download-plan', 'POST', {url});
      if ($('lora-url').value.trim() !== url) return;
      plan = result; const panel = $('lora-download-plan'); panel.replaceChildren();
      for (const [label, value] of [[(globalThis.studioEnglish ? "File" : "Файл"), plan.filename], [(globalThis.studioEnglish ? "Size" : "Размер"), bytes(plan.bytes)], [(globalThis.studioEnglish ? "Repository" : "Репозиторий"), plan.repo], [(globalThis.studioEnglish ? "Source" : "Источник"), plan.source_url], [(globalThis.studioEnglish ? "License" : "Лицензия"), plan.license || (globalThis.studioEnglish ? "unspecified · check the author’s terms" : "не указана — проверьте условия автора")], [(globalThis.studioEnglish ? "Base model" : "Базовая модель"), plan.base_model || (globalThis.studioEnglish ? "unspecified" : "не указана")]]) panel.append(text('p', `${label}: ${value || (globalThis.studioEnglish ? "unspecified" : "не указано")}`));
      panel.append(text('p', compatibility(plan.compatibility), 'lora-compatibility'));
      panel.hidden = false; $('lora-download-start').hidden = false; $('lora-threads-label').hidden = false;
      $('lora-plan-message').textContent = (globalThis.studioEnglish ? "Review the details, then click Download. If the server cannot download in parts, choose 1 thread." : "Файл ещё не скачан. Проверьте сведения и нажмите «Скачать». Если сервер не поддерживает загрузку по частям, выберите 1 поток.");
    });
  };
  $('lora-download-start').onclick = () => run($('lora-plan-message'), async () => {
    if (!plan) throw Error((globalThis.studioEnglish ? "Check the link first." : "Сначала проверьте ссылку."));
    const threads = Number($('lora-download-threads').value);
    if (![1,4,8,16].includes(threads)) throw Error((globalThis.studioEnglish ? "Choose 1, 4, 8 or 16 threads." : "Выберите 1, 4, 8 или 16 потоков."));
    const result = await api('/api/loras/download', 'POST', {plan_id:plan.plan_id, threads});
    showDownload(result.download || result); $('lora-plan-message').textContent = (globalThis.studioEnglish ? "Download requested. Track it below. You can close the library while it runs. If it fails, change the thread count and try again." : "Загрузка запрошена. Её состояние показано ниже. Закрытие библиотеки не отменяет загрузку. При ошибке можно изменить число потоков и повторить скачивание.");
  });
  $('lora-download-cancel').onclick = async () => {
    $('lora-download-cancel').disabled = true;
    try { const result = await api('/api/loras/download-cancel', 'POST', {}); showDownload(result.download || result); }
    catch (error) { $('lora-download-message').textContent = error.message; $('lora-download-cancel').disabled = false; }
  };
  refresh().catch(e=>{$('lora-library-message').textContent=e.message;}).finally(()=>{window.studioPageReady?.done('library');poll(session);});
})();
