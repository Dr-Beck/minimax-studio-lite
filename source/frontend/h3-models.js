'use strict';
const wrH3System = value => globalThis.studioMessage?.(value) ?? value;
// One model settings surface for video, interval editing and audio.
(() => {
  const $ = id => document.getElementById(id);
  const button = document.createElement('button');
  button.id = 'h3-models-open'; button.type = 'button'; button.textContent = (globalThis.studioEnglish?"MiniMax H3 models":'Модели MiniMax H3');
  (document.getElementById('studio-settings-links')||document.querySelector('.top-actions')).append(button);
  const dialog = document.createElement('dialog');
  dialog.id = 'h3-models-dialog'; dialog.className = 'studio-dialog';
  dialog.innerHTML = `<form id="h3-models-form">
    <div class="section-heading"><h2>${globalThis.studioEnglish?"MiniMax H3 models":"Модели MiniMax H3"}</h2><button type="button" id="h3-models-close" aria-label="${globalThis.studioEnglish?"Close models":"Закрыть модели"}">×</button></div>
    <p>${globalThis.studioEnglish?"Selections apply to new generations in this copy of Studio. Finished takes are preserved.":"Выбор применяется к новым генерациям в этой копии Studio. Готовые дубли сохраняются."}</p>
    <p id="h3-device" class="muted"></p>
    <label>${globalThis.studioEnglish?"Video, AI editor and audio":"Видео, АИ-редактор и аудио"} · Ref2VA<select id="h3-ref2va"></select></label>
    <div class="button-row"><label class="check-inline"><input type="checkbox" id="h3-ref2va-turbo"> ${globalThis.studioEnglish?"Turbo model":"Турбо-модель"}</label><button type="button" id="h3-ref2va-turbo-auto" class="quiet">${globalThis.studioEnglish?"Auto":"Авто"}</button><small id="h3-ref2va-turbo-note"></small></div>
    <p id="h3-ref2va-note" class="muted"></p>
    <label>${globalThis.studioEnglish?"First / last frame, intro and outro":"Первый / последний кадр, начало и конец"} · FL2VA<select id="h3-fl2va"></select></label>
    <div class="button-row"><label class="check-inline"><input type="checkbox" id="h3-fl2va-turbo"> ${globalThis.studioEnglish?"Turbo model":"Турбо-модель"}</label><button type="button" id="h3-fl2va-turbo-auto" class="quiet">${globalThis.studioEnglish?"Auto":"Авто"}</button><small id="h3-fl2va-turbo-note"></small></div>
    <p id="h3-fl2va-note" class="muted"></p>
    <studio-help label="${globalThis.studioEnglish?"What is a turbo model?":"Что означает турбо-модель?"}" text="${globalThis.studioEnglish?"Built-in acceleration replaces an extra Turbo-LoRA. Unknown turbo models default to 4 steps; you can change them. The checkbox is saved per file; Auto restores detection. The author profile may select its own encoder and VAE.":"Встроенное ускорение заменяет дополнительную Turbo-LoRA. Для неизвестной турбо-модели по умолчанию 4 шага; их можно изменить. Галка сохраняется для каждого файла, «Авто» возвращает распознавание. Профиль автора может выбирать свои энкодер и VAE."}" example="${globalThis.studioEnglish?"if the file already includes acceleration, a separate Turbo-LoRA is not added.":"если файл уже содержит ускорение, отдельная Turbo-LoRA к нему не добавляется."}"></studio-help>
    <section class="engine-settings"><h3>${globalThis.studioEnglish?"LoRA: motion and effects":"LoRA: движения и эффекты"}</h3><p>${globalThis.studioEnglish?"Add, download and connect extra LoRAs in the separate library. Acceleration LoRA remains in generation settings.":"Добавить, скачать и подключить дополнительную LoRA можно в отдельной библиотеке. Ускоряющая LoRA остаётся в параметрах генерации."}</p><button type="button" id="h3-lora-library">${globalThis.studioEnglish?"Open LoRA library":"Открыть библиотеку LoRA"}</button></section>
    <label>${globalThis.studioEnglish?"Video VAE · converts output to frames":"Видео-VAE · преобразование результата в кадры"}<select id="h3-vae"></select></label><p id="h3-vae-auto-note" class="muted"></p><button type="button" id="h3-vae-download-fp16">${globalThis.studioEnglish?"Download FP16 separately…":"Скачать FP16 отдельно…"}</button><small id="h3-vae-download-hint">${globalThis.studioEnglish?"After downloading, refresh the list and optionally select FP16. Your current selection will not change.":"После скачивания обновите список и при желании выберите FP16. Текущий выбор не изменится."}</small><studio-help label="${globalThis.studioEnglish?"How do I choose a video VAE?":"Как выбрать видео-VAE?"}" text="${globalThis.studioEnglish?"The video VAE converts model output to frames. Auto uses a suitable option for this edition. FP16 can be downloaded separately; an explicitly selected missing VAE is included in the normal installation plan. Audio VAE is unchanged.":"Видео-VAE преобразует результат модели в кадры. Авто использует подходящий вариант этой редакции. FP16 можно скачать отдельно; при явном выборе недостающий VAE входит в обычный план установки. Аудио-VAE не меняется."}" example="${globalThis.studioEnglish?"select FP16 if you specifically want to use it.":"выберите FP16, если хотите использовать именно его."}"></studio-help>
    <details><summary>${globalThis.studioEnglish?"Text encoder":"Текстовый энкодер"}</summary><label>${globalThis.studioEnglish?"Processing descriptions and references":"Обработка описаний и референсов"}<select id="h3-encoder"></select></label><p class="muted">${globalThis.studioEnglish?"Place another encoder here:":"Другой энкодер положите сюда:"} <span id="h3-encoder-folder"></span>. ${globalThis.studioEnglish?"File names are not filtered here.":"Здесь имена файлов не фильтруются."}</p><label>${globalThis.studioEnglish?"Where to process the prompt":"Где обрабатывать промпт"}<select id="h3-encoder-device"><option value="default">${globalThis.studioEnglish?"Automatic · GPU with offloading as needed":"Автоматически · GPU с выгрузкой по необходимости"}</option><option value="cpu">${globalThis.studioEnglish?"CPU only · less VRAM, slower":"Только CPU · меньше VRAM, медленнее"}</option></select></label></details>
    <div class="button-row"><label class="auto-search"><input id="h3-memory" type="checkbox">Low VRAM — ${globalThis.studioEnglish?"save GPU memory":"экономия видеопамяти"}</label><button type="button" id="h3-memory-auto">${globalThis.studioEnglish?"Auto":"Авто"}</button></div>
    <p id="h3-memory-note" class="muted"></p><p class="muted">${globalThis.studioEnglish?"On: models not needed at the current stage are offloaded to RAM. Off: ComfyUI keeps models in VRAM while space allows. The engine restarts after applying; the window and project stay open.":"Включено — ненужные на текущем этапе модели выгружаются в RAM. Выключено — ComfyUI сохраняет модели в VRAM, пока хватает места. После применения движок перезапустится автоматически; окно и проект останутся открытыми."}</p>
    <button type="button" id="h3-models-unload">${globalThis.studioEnglish?"Unload models from memory":"Выгрузить модели из памяти"}</button>
    <details><summary>${globalThis.studioEnglish?"How to add an INT4, NVFP4 or other H3 model":"Как добавить INT4, NVFP4 или другую H3-модель"}</summary>
      <p>${globalThis.studioEnglish?"Place the main file":"Положите основной файл"} <strong>.safetensors</strong> ${globalThis.studioEnglish?"in one of the folders below and click Refresh list. Subfolders are supported.":"в одну из папок ниже и нажмите «Обновить список». Подпапки тоже поддерживаются."}</p>
      <ul id="h3-folders"></ul><p class="muted">${globalThis.studioEnglish?"Put encoders in models/text_encoders. GGUF needs another loader and cannot be connected here. Incomplete files and other model families are not listed.":"Энкодеры кладите в models/text_encoders. GGUF требует другого загрузчика и здесь не подключается. Неполные файлы и модели других семейств не появляются в списке."}</p>
      <p class="muted">${globalThis.studioEnglish?"NVFP4 uses RTX 50 / Blackwell hardware acceleration. We recommend INT8 for video. Use INT4 only for very simple clips because quality is lower.":"NVFP4 рассчитан на аппаратное ускорение RTX 50 / Blackwell. Для видео рекомендуем INT8. У INT4 ниже качество, используйте её только для очень простых роликов."}</p>
    </details>
    <p id="h3-models-status" role="status" aria-live="polite"></p>
    <div class="button-row"><button type="button" id="h3-models-refresh">${globalThis.studioEnglish?"Refresh list":"Обновить список"}</button><button type="button" id="h3-models-reset">${globalThis.studioEnglish?"Auto-select models":"Автоподбор моделей"}</button><button type="submit" id="h3-models-save" class="primary">${globalThis.studioEnglish?"Apply":"Применить"}</button></div>
  </form>`;
  document.body.append(dialog);
  let catalog = null, loading = false, token = 0, memoryChoice = 'auto', turboDraft = {};
  const turboKey = mode => ($('h3-'+mode).value || catalog?.automatic[mode].model || '').replaceAll('\\', '/').toLowerCase();
  function showTurbo(mode) {
    const key=turboKey(mode), model=catalog?.models.find(m=>m.id.replaceAll('\\','/').toLowerCase()===key), manual=turboDraft[key];
    $('h3-'+mode+'-turbo').checked=manual??!!model?.accelerated_steps;
    $('h3-'+mode+'-turbo-note').textContent=manual===undefined?(globalThis.studioEnglish?"Detected automatically":'Определено автоматически'):(globalThis.studioEnglish?"Set manually":'Задано вручную');
    $('h3-'+mode+'-turbo-auto').setAttribute('aria-pressed',String(manual===undefined));
  }
  async function api(path, method = 'GET', body, timeout = 30000) {
    let response;
    if(path==='/api/settings'&&method!=='GET')window.studioSettingsInvalidate?.();
    try {
      response = await fetch(path, {method, cache:'no-store', signal:AbortSignal.timeout(timeout),
        ...(body === undefined ? {} : {headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)})});
    } catch (error) {
      throw Error(error?.name === 'TimeoutError'
        ? `${globalThis.studioEnglish?"Server did not respond within ":"Сервер не ответил за "}${Math.round(timeout / 1000)}${globalThis.studioEnglish?" seconds.":" секунд."}`
        : (globalThis.studioEnglish?"No connection to the server.":'Нет связи с сервером.'));
    }
    const data = await response.json();
    if (!response.ok) throw Error(data.error || (globalThis.studioEnglish?"Could not save model settings.":'Не удалось сохранить настройки моделей.'));
    return data;
  }
  function busy(value) {
    loading = value;
    for (const control of dialog.querySelectorAll('select,input,button')) control.disabled = value && control.id !== 'h3-models-close';
    $('h3-models-save').disabled = value || !catalog;
  }
  function option(select, value, label, missing = false) {
    const node = document.createElement('option'); node.value = value; node.textContent = label;
    node.dataset.missing = String(missing); select.append(node);
  }
  const compactVideo = model => /int4/i.test([model?.name, model?.id, model?.quantization].join(' '));
  const compactHint = () => globalThis.studioEnglish
    ? 'INT4 gives lower quality. Use it only for very simple clips. We recommend INT8.'
    : 'У INT4 ниже качество. Она подходит только для очень простых роликов. Рекомендуем INT8.';
  function description(mode) {
    showTurbo(mode);
    const automatic = !$('h3-' + mode).value;
    const name = $('h3-' + mode).value || catalog.automatic[mode].model;
    const model = catalog.models.find(m => m.id.replaceAll('\\', '/') === name.replaceAll('\\', '/'));
    $('h3-' + mode + '-note').textContent = model
      ? `${model.quantization} · ${(model.bytes / 1024 ** 3).toFixed(2)}${globalThis.studioEnglish?" GiB. ":" ГиБ. "}` + (name === catalog.defaults[mode] ? (globalThis.studioEnglish?"Standard Studio model.":'Стандартная модель Studio.') : (globalThis.studioEnglish?"Experimental model: quality must be checked.":'Экспериментальная модель: качество ещё нужно проверить.')) + (!model.mode_known ? (globalThis.studioEnglish?" Model mode was not specified by its author.":' Режим не указан автором файла.') : '')
      : (globalThis.studioEnglish?"File not found. Add the model or choose an installed one.":'Файл не найден. Добавьте модель или выберите установленную.');
    if (compactVideo(model)) $('h3-' + mode + '-note').textContent = compactHint();
    if (automatic) $('h3-' + mode + '-note').textContent += ' ' + wrH3System(catalog.automatic[mode].reason);
    if(model?.author_profile)$('h3-' + mode + '-note').textContent += (globalThis.studioEnglish?" Author profile: Euler / Simple, Comfy Kitchen, NVFP4 encoder and INT8 video VAE. ":' Профиль автора: Euler / Simple, Comfy Kitchen, энкодер NVFP4 и видео-VAE INT8. ')+(turboDraft[turboKey(mode)]===false?(globalThis.studioEnglish?"Built-in acceleration was disabled manually.":'Встроенное ускорение отключено вручную.'):(globalThis.studioEnglish?"4 steps by default, without Turbo-LoRA; steps can be changed.":'4 шага по умолчанию, без Turbo-LoRA; шаги можно менять.'));
    if (model?.experimental_modes?.includes(mode)) $('h3-' + mode + '-note').textContent += (globalThis.studioEnglish?" Hybrid DaSiWa: available for Ref2VA and FL2VA. This FL path requires separate quality review.":' Гибридная DaSiWa: доступна в Ref2VA и FL2VA. Этот FL-путь требует отдельной проверки результата.');
  }
  function fill(preserved) {
    turboDraft = {...(preserved?.turbo ?? catalog.turbo_models ?? {})};
    for (const mode of ['ref2va', 'fl2va']) {
      const select = $('h3-' + mode), value = (preserved?.[mode] ?? catalog.selected[mode] ?? '').replaceAll('\\', '/');
      select.replaceChildren();
      option(select, '', (globalThis.studioEnglish?"Auto · ":'Авто · ') + catalog.automatic[mode].model);
      for (const model of catalog.models.filter(m => m.modes.includes(mode)))
        option(select, model.id, (compactVideo(model) ? (globalThis.studioEnglish ? 'Lower quality, very simple clips only · ' : 'Качество ниже, только простые ролики · ') : '') + `${model.name} · ${model.quantization} · ${(model.bytes / 1024 ** 3).toFixed(2)}${globalThis.studioEnglish?" GiB":" ГиБ"}` + (model.experimental_modes?.includes(mode) ? (globalThis.studioEnglish?" · experimental FL":' · экспериментальный FL') : ''));
      if (value && ![...select.options].some(o => o.value === value)) option(select, value, value + (globalThis.studioEnglish?" · file unavailable for this mode":' · файл недоступен для этого режима'), true);
      select.value = value; description(mode);
    }
    fillEncoders(preserved?.encoder ?? catalog.text_encoder ?? '');
    $('h3-encoder-folder').textContent = catalog.encoder_folder || 'engine/models/text_encoders';
    const vae = $('h3-vae'), vaeValue = (preserved?.vae ?? catalog.video_vae ?? '').replaceAll('\\', '/');
    const automatic=(catalog.automatic_video_vae||'').replaceAll('\\', '/');
    vae.replaceChildren(); option(vae, '', (globalThis.studioEnglish?"Auto":'Авто') + (automatic ? ' · ' + automatic : (globalThis.studioEnglish?" · Studio default":' · по установке Studio')));
    for (const item of catalog.video_vaes) option(vae, item.id, item.name + ' · ' + (item.bytes / 1024 ** 3).toFixed(2) + (globalThis.studioEnglish?" GiB":' ГиБ'));
    for (const name of ['minimax_h3_video_vae_int8_convrot.safetensors','minimax_h3_video_vae_fp16.safetensors'])
      if (![...vae.options].some(o => o.value.toLowerCase() === name.toLowerCase())) option(vae, name, name + (globalThis.studioEnglish?" · not installed; will be downloaded with the bundle":' · не установлен, скачается с комплектом'));
    if (vaeValue && ![...vae.options].some(o => o.value === vaeValue)) {
      const supported=['minimax_h3_video_vae_int8_convrot.safetensors','minimax_h3_video_vae_fp16.safetensors'].includes(vaeValue.split('/').at(-1).toLowerCase());
      option(vae, vaeValue, vaeValue + (supported?(globalThis.studioEnglish?" · not installed; will be downloaded with the bundle":' · не установлен, скачается с комплектом'):(globalThis.studioEnglish?" · file not found":' · файл не найден')), !supported);
    }
    vae.value = vaeValue;
    $('h3-vae-auto-note').textContent=automatic?(globalThis.studioEnglish?"Auto: ":'Авто: ')+automatic+(globalThis.studioEnglish?". Explicit selection takes priority.":'. Явный выбор имеет приоритет.'):(globalThis.studioEnglish?"Auto selects a VAE based on the edition and installed files; explicit selection takes priority.":'Авто выбирает VAE по редакции и установленным файлам; явный выбор имеет приоритет.');
    $('h3-vae-download-fp16').hidden=catalog.video_vaes.some(item=>item.name.toLowerCase()==='minimax_h3_video_vae_fp16.safetensors');
    $('h3-encoder-device').value = preserved?.encoderDevice ?? catalog.encoder_device;
    memoryChoice = preserved?.memory ?? catalog.memory_mode;
    showMemory();
    $('h3-device').textContent = catalog.device ? catalog.device.name + ' · ' + (catalog.device.memory_total_mb / 1024).toFixed(1) + (globalThis.studioEnglish?" GiB VRAM. Auto chooses from installed models; manual selection takes priority.":' ГиБ VRAM. Авто выбирает из установленных моделей; ручной выбор имеет приоритет.') : (globalThis.studioEnglish?"No GPU detected. Auto selected the standard profile.":'Видеокарта не определена. В режиме «Авто» выбран стандартный профиль.');
    $('h3-folders').replaceChildren();
    for (const folder of catalog.folders) { const li = document.createElement('li'); li.textContent = folder; $('h3-folders').append(li); }
  }
  function fillEncoders(selected) {
    const encoder = $('h3-encoder'), value = selected.replaceAll('\\', '/');
    encoder.replaceChildren(); option(encoder, '', (globalThis.studioEnglish?"Standard Studio encoder":'Стандартный энкодер Studio'));
    for (const item of catalog.encoders) option(encoder, item.id.replaceAll('\\', '/'), item.name + ' · ' + (item.bytes / 1024 ** 3).toFixed(2) + (globalThis.studioEnglish?" GiB":' ГиБ'));
    if (value && ![...encoder.options].some(o => o.value === value)) option(encoder, value, value + (globalThis.studioEnglish?" · file not found":' · файл не найден'), true);
    encoder.value = value;
  }
  function showMemory() {
    const small = catalog.effective_memory_mode === 'lowvram';
    $('h3-memory').checked = memoryChoice === 'auto' ? small : memoryChoice === 'lowvram';
    $('h3-memory-auto').setAttribute('aria-pressed', String(memoryChoice === 'auto'));
    $('h3-memory-note').textContent = memoryChoice === 'auto' ? (globalThis.studioEnglish?"Auto: memory profile selected for the primary GPU. Cards with up to 24 GiB use offloading between stages.":'Авто: профиль памяти выбран для основной GPU. Для карт до 24 ГиБ включена выгрузка между этапами.') : (globalThis.studioEnglish?"Selected manually. Auto restores selection based on the chosen GPU.":'Выбран вручную. «Авто» вернёт подбор по выбранной видеокарте.');
  }
  async function refresh(preserve = false) {
    const revision = ++token;
    const values = preserve && catalog ? {ref2va:$('h3-ref2va').value, fl2va:$('h3-fl2va').value, vae:$('h3-vae').value, encoder:$('h3-encoder').value, encoderDevice:$('h3-encoder-device').value, memory:memoryChoice, turbo:{...turboDraft}} : null;
    busy(true); $('h3-models-status').textContent = (globalThis.studioEnglish?"Checking model files…":'Проверяем файлы моделей…');
    try {
      const data = await api('/api/models/h3');
      if (revision !== token) return;
      catalog = data; fill(values); $('h3-models-status').textContent = `${globalThis.studioEnglish?"H3 models found: ":"Найдено моделей H3: "}${catalog.models.length}. ${wrH3System(catalog.note)}`;
    } catch (error) {
      if (revision !== token) return;
      catalog = null; $('h3-models-status').textContent = wrH3System(error.message);
    } finally { if (revision === token) busy(false); }
  }
  button.onclick = () => { dialog.showModal(); refresh(); };
  $('h3-models-close').onclick = () => dialog.close();
  dialog.addEventListener('close', () => { if (!dialog.open) ++token; });
  let encoderScan = false;
  setInterval(async () => {
    if (!dialog.open || !catalog || loading || encoderScan || document.hidden || document.activeElement === $('h3-encoder')) return;
    const revision = token; encoderScan = true;
    try {
      const data = await api('/api/models/encoders');
      if (!dialog.open || revision !== token || loading || document.activeElement === $('h3-encoder')) return;
      if (JSON.stringify(data.encoders) !== JSON.stringify(catalog.encoders)) {
        const selected = $('h3-encoder').value;
        catalog.encoders = data.encoders; fillEncoders(selected);
      }
    } catch { /* Explicit refresh reports errors without interrupting an edited choice. */ }
    finally { encoderScan = false; }
  }, 5000);
  $('h3-models-refresh').onclick = () => refresh(true);
  $('h3-vae-download-fp16').onclick = () => window.studioDownloads.plan(undefined, 'vae_fp16');
  $('h3-lora-library').onclick = () => { dialog.close(); window.studioLoraLibrary?.open(); };
  for (const mode of ['ref2va', 'fl2va']) $('h3-' + mode).onchange = () => description(mode);
  for (const mode of ['ref2va', 'fl2va']) {
    $('h3-'+mode+'-turbo').onchange=()=>{const key=turboKey(mode);if(key)turboDraft[key]=$('h3-'+mode+'-turbo').checked;for(const m of ['ref2va','fl2va'])description(m);};
    $('h3-'+mode+'-turbo-auto').onclick=()=>{delete turboDraft[turboKey(mode)];for(const m of ['ref2va','fl2va'])description(m);};
  }
  $('h3-memory').onchange = () => { memoryChoice = $('h3-memory').checked ? 'lowvram' : 'normal'; showMemory(); };
  $('h3-memory-auto').onclick = () => { memoryChoice = 'auto'; showMemory(); };
  $('h3-models-unload').onclick = async () => {
    busy(true); $('h3-models-status').textContent = (globalThis.studioEnglish?"Releasing model memory…":'Освобождаем память моделей…');
    try { const result = await window.studioShell.unloadModels('video', text => { $('h3-models-status').textContent = text; }); }
    catch (error) { $('h3-models-status').textContent = wrH3System(error.message); }
    finally { busy(false); }
  };
  $('h3-models-reset').onclick = () => {
    for (const mode of ['ref2va', 'fl2va']) { $('h3-' + mode).value = ''; description(mode); }
    $('h3-models-status').textContent = (globalThis.studioEnglish?"Standard installed models selected. The GPU does not change the recipe. Click Apply.":'Выбраны стандартные установленные модели. GPU не меняет рецепт. Нажмите «Применить».');
  };
  $('h3-models-form').onsubmit = async event => {
    event.preventDefault(); if (loading || !catalog) return;
    if ([...dialog.querySelectorAll('select')].some(s => s.selectedOptions[0]?.dataset.missing === 'true')) {
      $('h3-models-status').textContent = (globalThis.studioEnglish?"Select installed files or restore standard models.":'Выберите установленные файлы или верните стандартные модели.'); return;
    }
    busy(true);
    try {
      const patch = {h3_ref2va_model:$('h3-ref2va').value, h3_fl2va_model:$('h3-fl2va').value, h3_video_vae:$('h3-vae').value, h3_memory_mode:memoryChoice, h3_encoder_device:$('h3-encoder-device').value, h3_turbo_models:{...turboDraft}};
      if ($('h3-encoder').value !== (catalog.text_encoder || '').replaceAll('\\', '/')) patch.text_encoder = $('h3-encoder').value;
      $('h3-models-status').textContent = (globalThis.studioEnglish?"Applying settings…":'Применяем настройки…');
      const saved = await api('/api/settings', 'PUT', patch, 200000);
      document.dispatchEvent(new Event('studio:h3-model-changed'));
      catalog.selected = {ref2va:patch.h3_ref2va_model, fl2va:patch.h3_fl2va_model};
      catalog.turbo_models = {...turboDraft};
      catalog.text_encoder = $('h3-encoder').value;
      catalog.memory_mode = patch.h3_memory_mode;
      catalog.encoder_device = patch.h3_encoder_device;
      catalog.video_vae = patch.h3_video_vae;
      if (saved.renderer_restart?.status === 'error') throw Error((globalThis.studioEnglish?"Settings saved, but the engine did not restart: ":'Настройки сохранены, но движок не перезапустился: ') + wrH3System(saved.renderer_restart.message));
      if (saved.renderer_restart) {
        $('h3-models-status').textContent = (globalThis.studioEnglish?"Settings saved. Restarting MiniMax with the new memory mode…":'Настройки сохранены. Перезапускаем MiniMax с новым режимом памяти…');
        await window.studioShell.ensureEngine(text => { $('h3-models-status').textContent = text; });
        $('h3-models-status').textContent = (globalThis.studioEnglish?"Done. Engine restarted with the new memory mode.":'Готово. Движок перезапущен с новым режимом памяти.');
      } else $('h3-models-status').textContent = (globalThis.studioEnglish?"Saved. The next generation will use the selected settings. No generation was started.":'Сохранено. Следующая генерация использует выбранные настройки. Генерация сейчас не запускалась.');
    } catch (error) { $('h3-models-status').textContent = wrH3System(error.message); }
    finally { busy(false); }
  };
})();
