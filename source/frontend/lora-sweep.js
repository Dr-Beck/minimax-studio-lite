(() => {
  'use strict';
  const el = (tag, text) => { const node = document.createElement(tag); if (text) node.textContent = text; return node; };
  const panel = el('section'); panel.className = 'lora-sweep';
  panel.innerHTML = `
    <div class="sweep-heading"><div><h1>${globalThis.studioEnglish ? "Compare LoRAs" : "Сравнить LoRA"}</h1><p class="muted">${globalThis.studioEnglish ? "Choose MiniMax LoRAs, set up a test and run the comparison. For example, 10 LoRAs and one test produce 10 videos. Review the results and pick your favorites." : "Выберите LoRA для MiniMax, задайте тест и запустите сравнение. Например, 10 LoRA и один тест дадут 10 видео. Посмотрите результаты и выберите лучшие."}</p></div><button type="button" data-library>${globalThis.studioEnglish ? "Library and files" : "Библиотека и файлы"}</button></div>
    <div class="sweep-presets row"><input data-preset-name aria-label="${globalThis.studioEnglish ? "Preset name" : "Название пресета"}" placeholder="${globalThis.studioEnglish ? "Preset name" : "Название пресета"}"><button type="button" data-preset-save>${globalThis.studioEnglish ? "Save preset" : "Сохранить пресет"}</button><select data-preset aria-label="${globalThis.studioEnglish ? "Saved presets" : "Сохранённые пресеты"}"><option value="">${globalThis.studioEnglish ? "Presets" : "Пресеты"}</option></select><button type="button" data-preset-load>${globalThis.studioEnglish ? "Load" : "Загрузить"}</button><small data-draft-status role="status"></small></div>
    <section class="sweep-model panel" aria-labelledby="sweep-model-title">
      <div class="section-heading"><h2 id="sweep-model-title">${globalThis.studioEnglish ? "Model and generation" : "Модель и генерация"}</h2><button type="button" data-profile-reload>${globalThis.studioEnglish ? "Refresh models" : "Обновить модели"}</button></div>
      <div class="sweep-model-row">
        <label class="sweep-model-select">${globalThis.studioEnglish ? "H3 model" : "Модель H3"}<select data-model aria-describedby="sweep-model-name"><option>${globalThis.studioEnglish ? "Loading models…" : "Загружаем модели…"}</option></select></label>
        <label>${globalThis.studioEnglish ? "Mode" : "Режим"}<select data-mode><option value="standard">${globalThis.studioEnglish ? "Text / references" : "Текст / референсы"}</option><option value="keyframes">${globalThis.studioEnglish ? "First / last frame" : "Первый / последний кадр"}</option><option value="intro">${globalThis.studioEnglish ? "Prepend to video" : "Начало к видео"}</option><option value="outro">${globalThis.studioEnglish ? "Extend video" : "Продолжение видео"}</option></select></label>
        <label data-family-label hidden>${globalThis.studioEnglish ? "Keyframe model" : "Модель кадров"}<select data-family><option value="fl2va">FL2VA</option><option value="ref2va">Ref2VA</option></select></label>
      </div>
      <p id="sweep-model-name" data-model-name class="sweep-model-name">${globalThis.studioEnglish ? "Checking selected model…" : "Определяем выбранную модель…"}</p>
      <div class="sweep-profile-row">
        <div class="sweep-turbo"><label class="check-inline"><input type="checkbox" data-model-turbo> ${globalThis.studioEnglish ? "Turbo model" : "Турбо-модель"}</label><button type="button" class="quiet" data-turbo-auto>${globalThis.studioEnglish ? "Auto" : "Авто"}</button><small data-model-turbo-note></small></div>
        <div class="sweep-turbo"><label class="check-inline"><input type="checkbox" data-lora-turbo checked> Turbo-LoRA</label><small data-lora-turbo-note></small></div>
        <label class="sweep-step-label">${globalThis.studioEnglish ? "Steps" : "Шаги"}<div class="sweep-field-action"><input data-steps type="number" min="1" max="10000" step="1" required aria-label="${globalThis.studioEnglish ? "Generation steps" : "Шаги генерации"}"><button type="button" data-default-steps>${globalThis.studioEnglish ? "Use preset" : "По профилю"}</button></div></label>
      </div>
      <div class="sweep-settings">
        <label>${globalThis.studioEnglish ? "Resolution, MP" : "Разрешение, Мп"}<input data-mp type="number" min="0.01" step="any" value="0.3" required></label>
        <label>${globalThis.studioEnglish ? "Duration, s" : "Длительность, с"}<input data-duration type="number" min="2" max="15" step="0.1" value="3" required></label>
        <label>${globalThis.studioEnglish ? "Format" : "Формат"}<select data-aspect><option>16:9</option><option>9:16</option><option>1:1</option><option>4:3</option><option>3:4</option></select></label>
        <label>${globalThis.studioEnglish ? "Test LoRA strength" : "Сила тестируемых LoRA"}<input data-strength type="number" min="0" max="2" step="0.05" value="1" required></label>
        <label>${globalThis.studioEnglish ? "Processing" : "Расчёт"}<select data-attention><option value="">${globalThis.studioEnglish ? "Use model preset" : "По профилю модели"}</option><option value="sla">SLA</option><option value="sage">Sage</option><option value="comfy_kitchen">Comfy Kitchen</option></select></label>
        <label>${globalThis.studioEnglish ? "Shared seed" : "Общий сид"}<div class="sweep-field-action"><input data-seed type="number" min="0" max="9007199254740991" step="1" value="42" required aria-label="${globalThis.studioEnglish ? "Comparison seed" : "Сид для сравнения"}"><button type="button" data-random title="${globalThis.studioEnglish ? "New random seed for the whole batch" : "Новый случайный сид для всей серии"}">${globalThis.studioEnglish ? "New" : "Новый"}</button></div></label>
      </div>
      <p data-profile-status role="status" class="sweep-note"></p>
    </section>
    <div class="sweep-workspace">
      <section class="sweep-selection panel" aria-labelledby="sweep-loras-title">
        <div class="section-heading"><h2 id="sweep-loras-title">${globalThis.studioEnglish ? "LoRAs to compare" : "LoRA для сравнения"}</h2><span data-selected-count class="sweep-badge">0</span></div>
        <div class="sweep-lora-toolbar"><button type="button" data-folder>${globalThis.studioEnglish ? "LoRA folder…" : "Папка с LoRA…"}</button><button type="button" data-reload>${globalThis.studioEnglish ? "Refresh" : "Обновить"}</button></div>
        <input type="search" data-search placeholder="${globalThis.studioEnglish ? "Find a LoRA" : "Найти LoRA"}" aria-label="${globalThis.studioEnglish ? "Search LoRAs" : "Поиск LoRA"}">
        <div class="sweep-select-actions"><button type="button" class="quiet" data-all>${globalThis.studioEnglish ? "Select matches" : "Выбрать найденные"}</button><button type="button" class="quiet" data-clear>${globalThis.studioEnglish ? "Clear selection" : "Снять выбор"}</button></div>
        <p data-library-status role="status" class="sweep-note">${globalThis.studioEnglish ? "Loading list…" : "Загружаем список…"}</p>
        <div data-loras class="sweep-loras"></div>
      </section>
      <section class="sweep-tests" aria-labelledby="sweep-tests-title"><div class="section-heading"><h2 id="sweep-tests-title">${globalThis.studioEnglish ? "Tests" : "Тесты"}</h2><button type="button" data-add>${globalThis.studioEnglish ? "Add test" : "Добавить тест"}</button></div><p class="sweep-note">${globalThis.studioEnglish ? "Each selected LoRA runs every test. Add media to each test separately." : "Каждая выбранная LoRA пройдёт все тесты. Материалы — отдельно для каждого."}</p><div data-prompts class="sweep-prompts"></div></section>
    </div>
    <div class="sweep-run-bar"><div><strong data-count>${globalThis.studioEnglish ? "Choose LoRAs and enter a prompt" : "Выберите LoRA и добавьте промпт"}</strong><small data-run-summary></small></div><div class="row"><button type="button" class="primary" data-run disabled>${globalThis.studioEnglish ? "Start comparison" : "Начать сравнение"}</button><button type="button" data-cancel hidden>${globalThis.studioEnglish ? "Stop queue" : "Остановить очередь"}</button></div></div>
    <p data-status role="status" aria-live="polite" class="sweep-status"></p>
    <section class="sweep-results" aria-labelledby="sweep-results-title"><div class="section-heading"><h2 id="sweep-results-title">${globalThis.studioEnglish ? "Results" : "Результаты"} <span data-result-count class="sweep-badge">0</span></h2><div class="row"><label class="sweep-filter-label">${globalThis.studioEnglish ? "Batch" : "Серия"}<select data-sweep-filter><option value="latest">${globalThis.studioEnglish ? "Latest batch" : "Последняя серия"}</option><option value="all">${globalThis.studioEnglish ? "All batches" : "Все серии"}</option></select></label><label class="sweep-filter-label">${globalThis.studioEnglish ? "Show" : "Показать"}<select data-result-filter><option value="all">${globalThis.studioEnglish ? "All results" : "Все результаты"}</option><option value="keep">${globalThis.studioEnglish ? "Keep" : "Оставить"}</option><option value="unrated">${globalThis.studioEnglish ? "Unrated" : "Без отметки"}</option><option value="discard">${globalThis.studioEnglish ? "Rejected" : "Отсеянные"}</option><option value="failed">${globalThis.studioEnglish ? "Failed" : "С ошибкой"}</option></select></label></div></div><div data-gallery class="sweep-gallery"></div></section>`;
  // Help sits outside labels so opening it cannot toggle a field.
  for(const [selector,label,text,example] of [
    ['[data-strength]',(globalThis.studioEnglish ? "What is LoRA strength?" : "Что такое сила LoRA?"),(globalThis.studioEnglish ? "Controls the strength of the LoRA under test." : "Степень влияния тестируемой LoRA."),(globalThis.studioEnglish ? "0 removes the effect. 1 applies normal strength." : "0 выключает влияние, 1 задаёт обычную силу.")],
    ['[data-seed]',(globalThis.studioEnglish ? "Why share a seed?" : "Зачем общий seed?"),(globalThis.studioEnglish ? "All tests in the batch use the same seed for easier comparison." : "Все тесты серии получают одно число для более удобного сравнения."),(globalThis.studioEnglish ? "seed 42 applies to every variation in the batch." : "seed 42 применяется ко всем вариантам серии.")],
    ['[data-attention]',(globalThis.studioEnglish ? "What does processing change?" : "Что такое расчёт?"),(globalThis.studioEnglish ? "The computation method can affect speed and output." : "Способ расчёта модели; скорость и результат могут отличаться."),(globalThis.studioEnglish ? "choose Use model preset to restore its settings." : "выберите «По профилю модели» для её настроек.")],
    ['[data-steps]',(globalThis.studioEnglish ? "What are steps?" : "Что такое шаги?"),(globalThis.studioEnglish ? "The number of generation passes affects time and output." : "Число проходов генерации; меняет время и результат."),(globalThis.studioEnglish ? "Use preset restores the step count for the selected model." : "«По профилю» вернёт число для выбранной модели.")],
    ['[data-model-turbo]',(globalThis.studioEnglish ? "What is a turbo model?" : "Что такое турбо-модель?"),(globalThis.studioEnglish ? "A model can have built-in acceleration." : "Модель может содержать встроенное ускорение."),(globalThis.studioEnglish ? "Auto detects acceleration from the model." : "«Авто» возвращает определение по модели.")],
    ['[data-lora-turbo]',(globalThis.studioEnglish ? "What is Turbo-LoRA?" : "Что такое Turbo-LoRA?"),(globalThis.studioEnglish ? "An extra way to speed up generation." : "Дополнительное ускорение генерации."),(globalThis.studioEnglish ? "enable it for a standard model and review the result." : "её можно включить для обычной модели и проверить результат.")]
  ]){const field=panel.querySelector(selector)?.closest('label');if(!field)continue;const row=document.createElement('div'),help=document.createElement('studio-help');row.className='studio-help-field';help.setAttribute('label',label);help.setAttribute('text',text);help.setAttribute('example',example);field.before(row);row.append(field,help);}

  const library = document.querySelector('.library-main'); library.before(panel);
  const $ = selector => panel.querySelector(selector);
  let inventory = [], models = {}, settings = {}, selected = new Set(), variants = [], sweeps = [];
  let busy = false, currentJob = null, profile = null, profilePending = false, profileSequence = 0, events = null, disposed = false;
  let listPending = false, listRefreshAgain = false, folderPending = false, lastFolder = '', turboOverrides = {}, modelChoices = {}, loraTurbo = true;
  let importQueue = Promise.resolve(), importCount = 0;
  let restoring = true, draftTimer, presetRows = [];
  const draftKey = 'studio:lora-sweep:draft:v1';
  const draftFields = ['mode','family','steps','mp','duration','aspect','strength','attention','seed','search'];
  function captureDraft(){return {fields:Object.fromEntries(draftFields.map(key=>[key,$(`[data-${key}]`).value])),selected:[...selected],modelChoices:{...modelChoices,...($('[data-model]').value?{[family()]:$('[data-model]').value}:{})},turboOverrides,loraTurbo,variants:variants.map(v=>({prompt:v.text.value,project_id:v.project?.id,...(v.project?{materials:{references:v.project.references,notes:v.project.notes,media:v.project.scenes[0].media,refmods:v.project.scenes[0].refmods}}:{})}))};}
  function saveDraft(){
    if(restoring)return;
    const draft=captureDraft();
    let localSaved=false;
    try{localStorage.setItem(draftKey,JSON.stringify(draft));localSaved=true;}catch(error){$('[data-draft-status]').textContent=(globalThis.studioEnglish ? "Saving settings in Studio…" : "Сохраняем настройки в Studio…");}
    clearTimeout(draftTimer);draftTimer=setTimeout(async()=>{try{await api('/api/lora-sweeps/presets',{draft});$('[data-draft-status]').textContent='';}catch(error){$('[data-draft-status]').textContent=(localSaved?((globalThis.studioEnglish ? "Browser draft ·" : "Черновик в браузере ·") + " "):((globalThis.studioEnglish ? "Could not save draft ·" : "Не удалось сохранить черновик ·") + " "))+error.message;}},400);
  }
  function showPresets(data){presetRows=data.presets||[];const select=$('[data-preset]');select.replaceChildren(new Option((globalThis.studioEnglish ? "Choose a preset" : "Выберите пресет"),''));for(const row of presetRows)select.append(new Option(row.name,row.id));}
  async function restoreDraft(draft){
    restoring=true;
    try{
      if(draft){for(const key of draftFields)if(draft.fields?.[key]!=null)$(`[data-${key}]`).value=draft.fields[key];selected=new Set(draft.selected||[]);modelChoices={...draft.modelChoices};turboOverrides={...draft.turboOverrides};loraTurbo=draft.loraTurbo!==false;}
      variants=[];$('[data-prompts]').replaceChildren();
      for(const row of draft?.variants||[{prompt:''},{prompt:''}]){addVariant();const v=variants.at(-1);v.text.value=row.prompt||'';if(row.project_id){try{v.project=await api('/api/projects/'+row.project_id);if(row.materials){Object.assign(v.project,{references:row.materials.references||[],notes:row.materials.notes||''});Object.assign(v.project.scenes[0],{media:row.materials.media||{},refmods:row.materials.refmods||[]});}}catch(error){message(((globalThis.studioEnglish ? "Could not load test media" : "Не удалось загрузить материалы теста:") + " ")+error.message,true);}}}
      await refreshModels(false);await refreshLoras();updateVariantModes();
    }finally{count();restoring=false;}
  }
  panel.addEventListener('input',saveDraft);panel.addEventListener('change',saveDraft);
  $('[data-preset-save]').onclick=async()=>{try{const name=$('[data-preset-name]').value.trim();if(!name){$('[data-preset-name]').focus();return;}showPresets(await api('/api/lora-sweeps/presets',{name,draft:captureDraft()}));message((globalThis.studioEnglish ? "Preset “" : "Пресет «")+name+(globalThis.studioEnglish ? "” saved." : "» сохранён."));}catch(error){message(error.message,true);}};
  $('[data-preset-load]').onclick=async()=>{const id=$('[data-preset]').value;if(!id)return;try{clearTimeout(draftTimer);const saved=await api('/api/lora-sweeps/presets',{preset_id:id});await restoreDraft(saved.draft);saveDraft();}catch(error){message(error.message,true);}};
  const galleryCards = new Map();
  const stateNames = {pending:(globalThis.studioEnglish ? "Queued" : "В очереди"), queued:(globalThis.studioEnglish ? "Queued" : "В очереди"), preparing:(globalThis.studioEnglish ? "Preparing" : "Подготовка"), running:(globalThis.studioEnglish ? "Generating" : "Генерация"), cancelling:(globalThis.studioEnglish ? "Stopping" : "Остановка"), cancelled:(globalThis.studioEnglish ? "Canceled" : "Отменено"), interrupted:(globalThis.studioEnglish ? "Interrupted" : "Прервано"), completed:(globalThis.studioEnglish ? "Ready" : "Готово"), failed:(globalThis.studioEnglish ? "Error" : "Ошибка")};
  async function api(path, body, method = body === undefined ? 'GET' : 'POST') {
    const response = await fetch(path, {method, cache:'no-store', ...(body instanceof FormData ? {body} : body === undefined ? {} : {headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})});
    const data = await response.json(); if (!response.ok) throw Error(data.error || (globalThis.studioEnglish ? "Could not complete the action." : "Не удалось выполнить действие.")); return data;
  }
  function message(text, error = false) { $('[data-status]').textContent = text; $('[data-status]').classList.toggle('is-error', error); }
  const family = () => $('[data-mode]').value === 'standard' || $('[data-family]').value === 'ref2va' ? 'ref2va' : 'fl2va';
  const modelKey = () => $('[data-model]').value.replaceAll('\\', '/').toLowerCase();
  const filteredLoras = () => inventory.filter(item => item.kind !== 'accelerator' && [item.title,item.name].join(' ').toLocaleLowerCase().includes($('[data-search]').value.trim().toLocaleLowerCase()));
  const promptsWithText = () => variants.filter(v => v.text.value.trim());
  function count(persist = true) {
    if (persist) saveDraft();
    const total = selected.size * promptsWithText().length;
    $('[data-count]').textContent = total ? `${selected.size} LoRA × ${promptsWithText().length} ${globalThis.studioEnglish ? "tests =" : "тестов ="} ${total} ${globalThis.studioEnglish ? "videos" : "видео"}` : !selected.size ? (globalThis.studioEnglish ? "Choose LoRAs to compare" : "Выберите LoRA для сравнения") : (globalThis.studioEnglish ? "Enter a prompt in at least one test" : "Добавьте промпт хотя бы в один тест");
    $('[data-selected-count]').textContent = selected.size;
    $('[data-run]').textContent = busy ? (globalThis.studioEnglish ? "Preparing…" : "Подготовка…") : currentJob ? (globalThis.studioEnglish ? "Queue running" : "Очередь работает") : total ? `${globalThis.studioEnglish ? "Start ·" : "Начать ·"} ${total} ${globalThis.studioEnglish ? "videos" : "видео"}` : (globalThis.studioEnglish ? "Start comparison" : "Начать сравнение");
    $('[data-run]').disabled = busy || !!currentJob || profilePending || !profile || !total;
    $('[data-run-summary]').textContent = profile ? `${profile.model.split(/[\\/]/).pop()} · ${$('[data-steps]').value} ${globalThis.studioEnglish ? "steps · seed" : "шагов · сид"} ${$('[data-seed]').value}` : (globalThis.studioEnglish ? "Model settings are still loading" : "Параметры модели ещё не загружены");
    const locked = busy || !!currentJob;
    for (const input of panel.querySelectorAll('.sweep-model input,.sweep-model select,.sweep-model button,.sweep-selection input,.sweep-selection button,.sweep-tests input,.sweep-tests textarea,.sweep-tests button')) input.disabled = locked;
    $('[data-lora-turbo]').disabled = locked || !!profile?.profile?.accelerated_steps;
    $('[data-model]').disabled = locked || !models.models;
    $('[data-default-steps]').disabled = locked || !profile || profilePending;
    $('[data-profile-reload]').disabled = locked || profilePending;
    $('[data-reload]').disabled = locked || listPending;
    $('[data-folder]').disabled = locked || folderPending;
    for (const input of panel.querySelectorAll('[data-unavailable]')) input.disabled = true;
    $('[data-cancel]').hidden = !currentJob;
  }
  function drawLoras(persist = true) {
    const box = $('[data-loras]'); box.replaceChildren();
    const rows = filteredLoras();
    for (const item of rows) {
      const label = el('label'), input = el('input'), text = el('span'); label.className = 'sweep-lora-choice';
      input.type = 'checkbox'; input.checked = selected.has(item.name); input.disabled = !!currentJob || item.selectable === false;
      if (item.selectable === false) input.dataset.unavailable = 'true';
      input.onchange = () => { input.checked ? selected.add(item.name) : selected.delete(item.name); label.classList.toggle('selected', input.checked); count(); };
      text.append(el('strong', item.title || item.name), el('small', item.name)); label.title = item.path || item.name;
      label.classList.toggle('selected', input.checked); label.append(input, text); box.append(label);
      if (item.selectable === false) text.append(el('small', item.compatibility_message || (globalThis.studioEnglish ? "File unavailable" : "Файл недоступен")));
    }
    for (const name of selected) if (!inventory.some(item => item.name === name)) {
      const row = el('div'); row.className = 'sweep-missing'; row.append(el('small', name + (" " + (globalThis.studioEnglish ? "· outside current list" : "· вне текущего списка"))));
      const remove = el('button', (globalThis.studioEnglish ? "Remove" : "Убрать")); remove.type = 'button'; remove.onclick = () => { selected.delete(name); drawLoras(); }; row.append(remove); box.append(row);
    }
    if (!rows.length) { const empty = el('p', inventory.length ? (globalThis.studioEnglish ? "No matches for this search." : "По этому запросу ничего не найдено.") : (globalThis.studioEnglish ? "Choose a LoRA folder or add a file in the library." : "Выберите папку с LoRA или добавьте файл в библиотеке.")); empty.className = 'sweep-empty'; box.append(empty); }
    count(persist);
  }
  async function refreshLoras(catalog) {
    if (listPending) { listRefreshAgain = true; return; }
    listPending = true; count(false);
    try { const data = catalog || await api('/api/loras'); inventory = data.items || []; lastFolder = data.filters?.folders?.at(-1) || lastFolder; $('[data-library-status]').textContent = inventory.length ? `${inventory.filter(i => i.kind !== 'accelerator').length} ${globalThis.studioEnglish ? "LoRAs in folder" : "LoRA в каталоге"}` : ''; drawLoras(false); }
    catch (error) { $('[data-library-status]').textContent = error.message; }
    finally { listPending = false; count(false); if (listRefreshAgain) { listRefreshAgain = false; refreshLoras(); } }
  }
  function loadModels() {
    const mode = family(), select = $('[data-model]'); select.replaceChildren();
    let chosen = modelChoices[mode] || models.selected?.[mode] || settings['h3_' + mode + '_model'] || models.automatic?.[mode]?.model || models.defaults?.[mode];
    for (const model of models.models || []) { if (model.modes?.length && !model.modes.includes(mode)) continue; const option = el('option', model.name); option.value = model.id; select.append(option); }
    if (chosen && ![...select.options].some(o => o.value === chosen)) { const option = el('option', chosen + (" " + (globalThis.studioEnglish ? "· check availability" : "· проверьте наличие"))); option.value = chosen; select.append(option); }
    if (!chosen) chosen = select.options[0]?.value || '';
    select.value = chosen; modelChoices[mode] = chosen; $('[data-family-label]').hidden = $('[data-mode]').value === 'standard';
    updateVariantModes();
  }
  async function refreshProfile(resetSteps = true) {
    const sequence = ++profileSequence; profilePending = true; count();
    $('[data-profile-status]').textContent = (globalThis.studioEnglish ? "Finding the preset for this model…" : "Подбираем профиль выбранной модели…"); $('[data-profile-status]').classList.remove('is-error');
    try {
      const result = await api('/api/lora-sweeps/profile', {generation_mode:$('[data-mode]').value, keyframe_model:$('[data-family]').value, model:$('[data-model]').value,
        turbo_model:Object.hasOwn(turboOverrides, modelKey()) ? turboOverrides[modelKey()] : null,
        generation:{lora_enabled:loraTurbo, ...($('[data-attention]').value ? {attention:$('[data-attention]').value} : {})}});
      if (sequence !== profileSequence || disposed) return;
      profile = result; const p = result.profile;
      $('[data-model-name]').textContent = result.model; $('[data-model-name]').title = result.model;
      $('[data-model-turbo]').checked = result.turbo_model; $('[data-lora-turbo]').checked = !p.accelerated_steps && loraTurbo;
      $('[data-model-turbo-note]').textContent = result.turbo_override == null ? (globalThis.studioEnglish ? "Detected from model" : "Определено по модели") : (globalThis.studioEnglish ? "Set manually" : "Задано вручную");
      $('[data-lora-turbo-note]').textContent = p.accelerated_steps ? (globalThis.studioEnglish ? "Built-in acceleration" : "Ускорение уже в модели") : loraTurbo ? (p.lora?.split(/[\\/]/).pop() || (globalThis.studioEnglish ? "Standard accelerator" : "Штатный ускоритель")) : (globalThis.studioEnglish ? "Off · standard generation" : "Выключена · обычная генерация");
      $('[data-attention] option[value=""]').textContent = ((globalThis.studioEnglish ? "Preset ·" : "По профилю ·") + " ") + (p.attention || 'SLA').toUpperCase();
      if (resetSteps || !$('[data-steps]').value) $('[data-steps]').value = String(p.steps);
      $('[data-profile-status]').textContent = `${globalThis.studioEnglish ? "Preset" : "Профиль:"} ${p.steps} ${globalThis.studioEnglish ? "steps" : "шагов"}${result.device?.name ? ' · ' + result.device.name : ''}${globalThis.studioEnglish ? ". You can adjust the steps manually." : ". Шаги можно изменить вручную."}`;
    } catch (error) { if (sequence !== profileSequence) return; profile = null; $('[data-profile-status]').textContent = (globalThis.studioMessage?.(error.message) ?? error.message) + (" " + (globalThis.studioEnglish ? "Click Refresh models." : "Нажмите «Обновить модели».")); $('[data-profile-status]').classList.add('is-error'); }
    finally { if (sequence === profileSequence) { profilePending = false; count(); } }
  }
  async function refreshModels(resetSteps = true) {
    try { models = await api('/api/models/h3'); settings = await api('/api/settings'); turboOverrides = {...(models.turbo_models || settings.h3_turbo_models || {}), ...turboOverrides}; loadModels(); await refreshProfile(resetSteps); }
    catch (error) { profile = null; $('[data-profile-status]').textContent = error.message; $('[data-profile-status]').classList.add('is-error'); count(); }
  }
  async function template(v) {
    if (!v.project) v.project = await api('/api/projects', {title:'Материалы LoRA-теста ' + (variants.indexOf(v) + 1), scene_count:1, duration:3});
    v.project = await api('/api/projects/' + v.project.id, {revision:v.project.revision, aspect_ratio:$('[data-aspect]').value, scenes:[{index:0,generation_mode:$('[data-mode]').value,keyframe_model:$('[data-family]').value}]}, 'PUT');
    return v.project;
  }
  function drawRefs(v) {
    v.list.replaceChildren(); const p = v.project; v.useReferences.hidden = !p?.references?.length || $('[data-mode]').value === 'standard' || $('[data-family]').value === 'ref2va'; if (!p) return;
    const refs = [...(p.references || []), ...Object.entries(p.scenes[0].media || {}).filter(([,a]) => a).map(([slot,a]) => ({...a,slot}))];
    let picture = 0;
    for (const asset of refs) {
      const card = el('div'); card.className = 'sweep-reference'; const media = el(asset.kind === 'image' ? 'img' : asset.kind);
      media.src = asset.kind === 'image' ? asset.preview_url || asset.url : asset.url;
      if (asset.kind !== 'image') { media.controls = true; media.preload = 'metadata'; } media.alt = asset.name;
      const name = asset.slot ? {first_frame:(globalThis.studioEnglish ? "First frame" : "Первый кадр"),last_frame:(globalThis.studioEnglish ? "Last frame" : "Последний кадр"),source_video:(globalThis.studioEnglish ? "Source video" : "Исходное видео")}[asset.slot] : asset.kind === 'image' ? 'Picture ' + (++picture) : asset.kind === 'video' ? (globalThis.studioEnglish ? "Video" : "Видео") : (globalThis.studioEnglish ? "Audio" : "Аудио");
      const remove = el('button', (globalThis.studioEnglish ? "Remove" : "Убрать")); remove.type = 'button'; remove.setAttribute('aria-label', ((globalThis.studioEnglish ? "Remove" : "Убрать") + " ") + name);
      remove.onclick = async () => { try { await api('/api/projects/' + p.id + (asset.slot ? '/scenes/0/media' : '/references/remove'), {revision:v.project.revision, ...(asset.slot ? {slot:asset.slot} : {asset_id:asset.id})}); v.project = await api('/api/projects/' + p.id); drawRefs(v); } catch (error) { message(error.message, true); } };
      const mode = $('[data-mode]').value;
      const active = asset.slot === 'source_video' ? ['intro','outro'].includes(mode) : asset.slot ? mode === 'keyframes' : mode === 'standard' || $('[data-family]').value === 'ref2va';
      card.append(media, el('small', name));
      if (!active) { card.classList.add('is-inactive'); card.append(el('small', asset.slot ? (globalThis.studioEnglish ? "Unused in this mode" : "Не используется в этом режиме") : (globalThis.studioEnglish ? "Unused in FL2VA" : "Не используется в FL2VA"))); }
      card.append(remove); card.title = asset.name; v.list.append(card);
    }
  }
  function addFiles(v, files, purpose = 'reference') {
    if (currentJob || !files.length) return Promise.resolve();
    importCount++; busy = true; count();
    const work = importQueue.then(() => importFiles(v,files,purpose)).finally(() => { importCount--; busy = importCount > 0; count(); });
    importQueue = work.catch(() => {}); return work;
  }
  async function importFiles(v, files, purpose) {
    try {
      const switchForReferences = purpose === 'reference' && $('[data-mode]').value !== 'standard' && $('[data-family]').value !== 'ref2va';
      if (switchForReferences) { $('[data-family]').value = 'ref2va'; loadModels(); await refreshProfile(); }
      await template(v);
      for (const file of files) {
        let item = file;
        if (purpose === 'reference' && file.type.startsWith('video/')) { item = await window.studioVideoCrop.open(file); if (!item) continue; }
        const form = new FormData(); if (item.video_edit) window.studioVideoCrop.append(form, item); else form.append('file', file);
        form.append('project_id', v.project.id); form.append('revision', v.project.revision); form.append('purpose', purpose);
        if (purpose !== 'reference') { form.append('scene_index', '0'); if (file.type.startsWith('image/')) form.append('frame_fit','pad'); }
        else if (!item.video_edit) form.append('description', file.type.startsWith('image/') ? 'Visual reference for the subject described in this test.' : 'Sound reference for this test.');
        await api('/api/uploads', form); v.project = await api('/api/projects/' + v.project.id);
      }
      drawRefs(v); message(switchForReferences ? (globalThis.studioEnglish ? "Switched to Ref2VA for extra references. Model and steps updated. Media saved in Input." : "Для дополнительных референсов выбран Ref2VA. Модель и шаги обновлены; материалы сохранены в Input.") : (globalThis.studioEnglish ? "Test media added to Input." : "Материалы теста добавлены в Input."));
    } catch (error) { message(error.message, true); }
  }
  function updateVariantModes() {
    const mode = $('[data-mode]').value;
    for (const v of variants) {
      for (const button of v.slots.querySelectorAll('button')) button.hidden = button.dataset.slot === 'source_video' ? !['intro','outro'].includes(mode) : mode !== 'keyframes';
      v.drop.textContent = mode !== 'standard' && $('[data-family]').value !== 'ref2va' ? (globalThis.studioEnglish ? "＋ Photos, video, audio · Ref2VA" : "＋ Фото, видео, аудио · Ref2VA") : (globalThis.studioEnglish ? "＋ Add photos, video, audio" : "＋ Добавить фото, видео, аудио");
      v.modeNote.textContent = mode === 'keyframes' ? (globalThis.studioEnglish ? "Add a first frame, a last frame or both." : "Добавьте первый и/или последний кадр.") : mode === 'intro' ? (globalThis.studioEnglish ? "Add a video to generate a new beginning for it." : "Добавьте видео, перед которым появится новое начало.") : mode === 'outro' ? (globalThis.studioEnglish ? "Add the video you want to extend." : "Добавьте видео, которое нужно продолжить.") : (globalThis.studioEnglish ? "Photos, video and audio guide the test." : "Фото, видео и аудио помогают задать содержание теста.");
      if (mode !== 'standard' && $('[data-family]').value !== 'ref2va') v.modeNote.textContent += (" " + (globalThis.studioEnglish ? "Adding extra references switches the model to Ref2VA." : "Дополнительные референсы переключат модель на Ref2VA."));
      drawRefs(v);
    }
  }
  function addVariant() {
    const v = {}, box = el('section'); box.className = 'sweep-prompt panel';
    const head = el('div'); head.className = 'section-heading'; const title = el('h3', ((globalThis.studioEnglish ? "Test" : "Тест") + " ") + (variants.length + 1)), remove = el('button',(globalThis.studioEnglish ? "Remove" : "Убрать")); remove.type = 'button'; head.append(title, remove); v.title = title;
    v.text = el('textarea'); v.text.rows = 3; v.text.placeholder = (globalThis.studioEnglish ? "Describe the action, camera and light or paste an H3 prompt" : "Что происходит, камера и свет — или готовый H3-промпт"); v.text.setAttribute('aria-label', ((globalThis.studioEnglish ? "Test prompt" : "Промпт теста") + " ") + (variants.length + 1)); v.text.oninput = count;
    const materials = el('div'); materials.className = 'sweep-materials'; const drop = el('button', (globalThis.studioEnglish ? "Add references" : "Добавить референсы")); drop.type = 'button'; drop.className = 'reference-drop'; v.drop = drop;
    drop.onclick = async () => { try { await addFiles(v, await window.studioInputLibrary.choose()); } catch (error) { message(error.message,true); } };
    box.ondragover = event => { if (currentJob || !Array.from(event.dataTransfer?.types || []).includes('Files')) return; event.preventDefault(); box.classList.add('drag-active'); };
    box.ondragleave = event => { if (!box.contains(event.relatedTarget)) box.classList.remove('drag-active'); };
    box.ondrop = event => { event.preventDefault(); event.stopPropagation(); box.classList.remove('drag-active'); addFiles(v, Array.from(event.dataTransfer.files)); };
    v.slots = el('div'); v.slots.className = 'row';
    for (const [slot,label] of [['first_frame',(globalThis.studioEnglish ? "First frame" : "Первый кадр")],['last_frame',(globalThis.studioEnglish ? "Last frame" : "Последний кадр")],['source_video',(globalThis.studioEnglish ? "Source video" : "Исходное видео")]]) {
      const button = el('button', label); button.type = 'button'; button.dataset.slot = slot;
      button.onclick = async () => { try { await addFiles(v, await window.studioInputLibrary.choose({accept:slot === 'source_video' ? 'video/*' : 'image/*',multiple:false}),slot); } catch (error) { message(error.message,true); } }; v.slots.append(button);
    }
    v.modeNote = el('small'); v.modeNote.className = 'sweep-note'; v.list = el('div'); v.list.className = 'sweep-references';
    v.useReferences = el('button',(globalThis.studioEnglish ? "Use references · Ref2VA" : "Использовать референсы · Ref2VA")); v.useReferences.type = 'button'; v.useReferences.className = 'sweep-use-references'; v.useReferences.hidden = true;
    v.useReferences.onclick = async () => { $('[data-family]').value = 'ref2va'; loadModels(); await refreshProfile(); message((globalThis.studioEnglish ? "Ref2VA selected. Extra references will be used." : "Выбран Ref2VA: дополнительные референсы будут использованы.")); };
    const hint = el('small',(globalThis.studioEnglish ? "Drop files here" : "Можно перетащить сюда файлы")); hint.className = 'sweep-drop-hint'; materials.append(drop,v.slots,hint);
    box.append(head,v.text,materials,v.modeNote,v.list,v.useReferences); v.box = box; variants.push(v); $('[data-prompts]').append(box);
    remove.onclick = () => { if (currentJob) return; variants = variants.filter(item => item !== v); box.remove(); variants.forEach((item,index) => { item.title.textContent = ((globalThis.studioEnglish ? "Test" : "Тест") + " ") + (index + 1); item.text.setAttribute('aria-label',((globalThis.studioEnglish ? "Test prompt" : "Промпт теста") + " ") + (index + 1)); }); count(); };
    updateVariantModes(); count();
  }
  async function refreshResults() {
    const data = await api('/api/lora-sweeps'); sweeps = data.sweeps || []; currentJob = sweeps.find(sweep => ['queued','running','cancelling'].includes(sweep.status))?.job_id || null;
    drawGallery(); count(false);
  }
  function resultCard(sweep, item, index) {
    const key = sweep.job_id + ':' + index; let card = galleryCards.get(key);
    if (!card) {
      card = el('article'); card.className = 'sweep-result'; card.innerHTML = ("<div class=\"sweep-result-media\"></div><div class=\"sweep-result-body\"><div class=\"section-heading\"><h3></h3><span class=\"sweep-result-state\"></span></div><p class=\"sweep-result-label\"></p><p class=\"sweep-result-message\"></p><div class=\"sweep-result-controls\"><button type=\"button\" data-decision=\"keep\">" + (globalThis.studioEnglish ? "Keep" : "Оставить") + "</button><button type=\"button\" data-decision=\"discard\">" + (globalThis.studioEnglish ? "Reject" : "Отсеять") + "</button><a target=\"_blank\" rel=\"noopener\" hidden>" + (globalThis.studioEnglish ? "Open video" : "Открыть видео") + "</a></div><details><summary>" + (globalThis.studioEnglish ? "Settings and prompt" : "Настройки и промпт") + "</summary><dl></dl><pre></pre></details></div>");
      for (const button of card.querySelectorAll('[data-decision]')) button.onclick = async () => { try { const current = card.item; await api('/api/lora-sweeps/decision',{job_id:sweep.job_id,index,decision:current.decision === button.dataset.decision ? null : button.dataset.decision}); await refreshResults(); } catch (error) { message(error.message,true); } };
      galleryCards.set(key,card);
    }
    card.item = item; card.dataset.status = item.status; card.dataset.decision = item.decision || '';
    const media = card.querySelector('.sweep-result-media');
    if (item.download_url) {
      let video = media.querySelector('video');
      if (!video) { video = el('video'); video.controls = true; video.preload = 'metadata'; video.playsInline = true; media.replaceChildren(video); }
      if (video.getAttribute('src') !== item.download_url) video.src = item.download_url;
    } else if (media.dataset.status !== item.status) { media.replaceChildren(el('span', stateNames[item.status] || item.status)); media.dataset.status = item.status; }
    card.querySelector('h3').textContent = item.lora.split(/[\\/]/).pop().replace(/\.safetensors$/i,'');
    card.querySelector('.sweep-result-state').textContent = stateNames[item.status] || item.status;
    card.querySelector('.sweep-result-label').textContent = item.label + (" " + (globalThis.studioEnglish ? "· seed" : "· сид") + " ") + (item.seed ?? sweep.config?.seed ?? '—');
    card.querySelector('.sweep-result-message').textContent = item.status !== 'completed' ? item.message || '' : '';
    for (const button of card.querySelectorAll('[data-decision]')) { button.setAttribute('aria-pressed',String(item.decision === button.dataset.decision)); button.disabled = item.status !== 'completed'; }
    const link = card.querySelector('a'); link.hidden = !item.download_url; if (item.download_url) link.href = item.download_url;
    const config = item.effective_config || {}, generation = config.render_spec?.generation_profile || config.generation_profile || config;
    const facts = card.querySelector('dl'); facts.replaceChildren();
    for (const [label,value] of [[(globalThis.studioEnglish ? "Model" : "Модель"),generation.model || sweep.config?.model],[(globalThis.studioEnglish ? "Steps" : "Шаги"),generation.steps || sweep.config?.steps],[(globalThis.studioEnglish ? "LoRA strength" : "Сила LoRA"),sweep.config?.strength],[(globalThis.studioEnglish ? "Resolution" : "Разрешение"),config.width && config.height ? config.width + ' × ' + config.height : sweep.config?.resolution_mp ? sweep.config.resolution_mp + (" " + (globalThis.studioEnglish ? "MP" : "Мп")) : null]]) if (value != null) facts.append(el('dt',label),el('dd',String(value)));
    card.querySelector('pre').textContent = item.prompt || config.prompt || sweep.prompts?.[item.prompt_index]?.prompt || '';
    if (!card.querySelector('pre').textContent) card.querySelector('pre').textContent = JSON.stringify(config,null,2);
    return card;
  }
  function drawGallery() {
    const grid = $('[data-gallery]'), filter = $('[data-result-filter]').value, shown = $('[data-sweep-filter]').value === 'latest' ? sweeps.slice(0,1) : sweeps, wanted = [];
    let completed = 0, total = 0;
    for (const sweep of shown) for (const [index,item] of sweep.items.entries()) {
      total++; if (item.status === 'completed') completed++;
      if (filter === 'unrated' && item.decision || ['keep','discard'].includes(filter) && item.decision !== filter || filter === 'failed' && !['failed','interrupted'].includes(item.status)) continue;
      wanted.push(resultCard(sweep,item,index));
    }
    $('[data-result-count]').textContent = total ? `${completed}/${total}` : '0';
    // Keep mounted players when another result arrives or a decision changes.
    // Moving/detaching the whole grid would interrupt video playback.
    for (const child of [...grid.children]) if (!wanted.includes(child)) child.remove();
    wanted.forEach((card,index) => { if (grid.children[index] !== card) grid.insertBefore(card,grid.children[index] || null); });
    if (!wanted.length) { const empty = el('div'); empty.className = 'sweep-results-empty'; empty.append(el('strong',total ? (globalThis.studioEnglish ? "No results with this rating" : "Нет результатов с этой отметкой") : (globalThis.studioEnglish ? "Comparison videos will appear here" : "Здесь будут видео для сравнения")),el('p',total ? (globalThis.studioEnglish ? "Choose another filter." : "Выберите другой фильтр.") : (globalThis.studioEnglish ? "Start a batch. Videos appear as they finish. Rate them to pick your favorites." : "Запустите серию. Готовые видео появятся по мере генерации; отметки помогут выбрать лучшие."))); grid.append(empty); }
  }
  $('[data-run]').onclick = async () => {
    if (busy || currentJob || profilePending || !profile) return;
    if (![...panel.querySelectorAll('input[type=number]')].every(input => input.reportValidity())) return;
    busy = true; count();
    try {
      const prompts = promptsWithText().map(v => ({prompt:v.text.value.trim(),label:((globalThis.studioEnglish ? "Test" : "Тест") + " ") + (variants.indexOf(v) + 1),...(v.project ? {source_project_id:v.project.id,materials:{references:v.project.references,notes:v.project.notes,media:v.project.scenes[0].media,refmods:v.project.scenes[0].refmods}} : {})}));
      const result = await api('/api/lora-sweeps', {loras:[...selected],prompts,steps:Number($('[data-steps]').value),strength:Number($('[data-strength]').value),resolution_mp:Number($('[data-mp]').value),duration:Number($('[data-duration]').value),aspect_ratio:$('[data-aspect]').value,seed:Number($('[data-seed]').value),seed_mode:'fixed',generation_mode:$('[data-mode]').value,keyframe_model:$('[data-family]').value,model:profile.model,turbo_model:profile.turbo_override ?? null,generation:{lora_enabled:loraTurbo,...($('[data-attention]').value ? {attention:$('[data-attention]').value} : {})}});
      currentJob = result.job_id; $('[data-sweep-filter]').value = 'latest'; message((globalThis.studioEnglish ? "Comparison started. Finished videos will appear below." : "Сравнение запущено. Готовые видео появятся ниже.")); await refreshResults();
    } catch (error) { message(error.message,true); } finally { busy = false; count(); }
  };
  $('[data-cancel]').onclick = async () => { try { if (currentJob) await api('/api/jobs/' + currentJob + '/cancel',{}); await refreshResults(); } catch (error) { message(error.message,true); } };
  $('[data-add]').onclick = addVariant; $('[data-search]').oninput = drawLoras;
  $('[data-all]').onclick = () => { for (const item of filteredLoras()) if (item.selectable !== false) selected.add(item.name); drawLoras(); };
  $('[data-clear]').onclick = () => { selected.clear(); drawLoras(); };
  $('[data-reload]').onclick = () => refreshLoras(); $('[data-profile-reload]').onclick = refreshModels;
  $('[data-mode]').onchange = $('[data-family]').onchange = () => { loadModels(); refreshProfile(); };
  $('[data-model]').onchange = () => { modelChoices[family()] = $('[data-model]').value; loraTurbo = true; refreshProfile(); };
  $('[data-model-turbo]').onchange = () => { turboOverrides[modelKey()] = $('[data-model-turbo]').checked; if (!$('[data-model-turbo]').checked) loraTurbo = false; refreshProfile(); };
  $('[data-turbo-auto]').onclick = () => { turboOverrides[modelKey()] = null; loraTurbo = true; refreshProfile(); };
  $('[data-lora-turbo]').onchange = () => { loraTurbo = $('[data-lora-turbo]').checked; refreshProfile(); };
  $('[data-attention]').onchange = () => refreshProfile(false);
  $('[data-default-steps]').onclick = () => { if (profile) $('[data-steps]').value = String(profile.profile.steps); count(); };
  $('[data-steps]').oninput = $('[data-seed]').oninput = count;
  $('[data-random]').onclick = () => { $('[data-seed]').value = crypto.getRandomValues(new Uint32Array(1))[0]; count(); };
  $('[data-result-filter]').onchange = $('[data-sweep-filter]').onchange = drawGallery;
  $('[data-folder]').onclick = async () => {
    const button = $('[data-folder]'); folderPending = true; button.disabled = true; button.textContent = (globalThis.studioEnglish ? "Opening dialog…" : "Открываем окно…"); $('[data-library-status]').textContent = (globalThis.studioEnglish ? "Choose a folder in the Windows dialog." : "Выберите папку в окне Windows.");
    try { const choice = await api('/api/setup/browse',{purpose:'loras',initial_path:lastFolder}); if (!choice.path) { $('[data-library-status]').textContent = (globalThis.studioEnglish ? "Folder selection canceled." : "Выбор папки отменён."); return; } const current = await api('/api/loras'); await api('/api/loras/filters',{folders:[...new Set([...(current.filters?.folders || []),choice.path])]}); await refreshLoras(); document.dispatchEvent(new CustomEvent('studio:lora-folders-changed')); }
    catch (error) { $('[data-library-status]').textContent = error.message; }
    finally { folderPending = false; button.textContent = (globalThis.studioEnglish ? "LoRA folder…" : "Папка с LoRA…"); button.disabled = !!currentJob || busy; }
  };
  $('[data-library]').onclick = () => { library.scrollIntoView({behavior:'smooth',block:'start'}); document.getElementById('lora-import')?.focus({preventScroll:true}); };
  document.addEventListener('studio:lora-library-changed', event => refreshLoras(event.detail));
  document.addEventListener('studio:h3-model-changed', refreshModels);
  document.addEventListener('dragover', event => { if (Array.from(event.dataTransfer?.types || []).includes('Files')) event.preventDefault(); });
  document.addEventListener('drop', event => { if (!event.dataTransfer?.files.length || event.defaultPrevented || currentJob) return; event.preventDefault(); const v = variants.find(v => v.box.contains(event.target)) || variants[0]; if (v) addFiles(v, Array.from(event.dataTransfer.files)); });
  (async()=>{let draft;try{draft=JSON.parse(localStorage.getItem(draftKey)||'null');}catch(error){}try{const saved=await api('/api/lora-sweeps/presets');showPresets(saved);draft=draft||saved.draft;}catch(error){message(error.message,true);}await restoreDraft(draft);await refreshResults();})().catch(error=>message(error.message,true)).finally(()=>window.studioPageReady?.done('content'));
  if (window.EventSource) {
    events = new EventSource('/api/events'); let timer;
    events.addEventListener('job', event => { const job = JSON.parse(event.data); if (job.kind === 'sweep' || job.sweep_id) { clearTimeout(timer); timer = setTimeout(() => refreshResults().catch(error => message(error.message,true)),200); if (job.job_id === currentJob) message([job.stage,job.message].filter(Boolean).join(' · '),job.status === 'failed'); } });
    window.addEventListener('pagehide', () => { disposed = true; events.close(); clearTimeout(timer); });
  }
})();
