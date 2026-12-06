'use strict';
const wrWizardSystem = value => globalThis.studioMessage?.(value) ?? value;
(() => {
  const $=id=>document.getElementById(id),dialog=$('connections-dialog');if(!dialog||!$('model-sources'))return;
  const heading=dialog.querySelector('.section-heading');heading.querySelector('h2').textContent=(globalThis.studioEnglish?"Set up Studio":'Настроим Studio');
  const intro=dialog.querySelector(':scope>p');if(intro)intro.hidden=true;
  $('connections-scan').hidden=true;$('connections-auto').closest('label').hidden=true;
  const originalVideo=$('installation-path').closest('section'),originalWriter=originalVideo.nextElementSibling;
  const nav=document.createElement('div');nav.className='wizard-steps';nav.setAttribute('aria-label',(globalThis.studioEnglish?"Setup steps":'Шаги настройки'));
  const titles=[(globalThis.studioEnglish?"1 · Video":'1 · Видео'),(globalThis.studioEnglish?"2 · Writer":'2 · Сценарист'),(globalThis.studioEnglish?"3 · Readiness":'3 · Готовность')];
  const panels=titles.map((title,i)=>{const b=document.createElement('button');b.type='button';b.textContent=title;b.onclick=()=>show(i);nav.append(b);const p=document.createElement('section');p.className='wizard-step';p.hidden=i!==0;return p;});heading.after(nav);
  const video=panels[0];video.innerHTML=(globalThis.studioEnglish?"<h3>Video models</h3>":'<h3>Модели для видео</h3>');
  const runtime = document.createElement('section');
  runtime.id = 'wizard-runtime-packages';
  runtime.hidden = true;
  runtime.innerHTML = `<h4>${globalThis.studioEnglish ? 'Supporting components' : 'Вспомогательные компоненты'}</h4><p id="wizard-runtime-summary" role="status" aria-live="polite"></p><ul id="wizard-runtime-list"></ul><progress id="wizard-runtime-progress" hidden></progress><div class="button-row"><button type="button" id="wizard-runtime-download">${globalThis.studioEnglish ? 'Download components' : 'Скачать компоненты'}</button><button type="button" id="wizard-runtime-cancel" hidden>${globalThis.studioEnglish ? 'Cancel download' : 'Отменить загрузку'}</button><button type="button" id="wizard-runtime-check" hidden>${globalThis.studioEnglish ? 'Check again' : 'Проверить ещё раз'}</button></div>`;
  const maxine = document.createElement('section');
  maxine.innerHTML = `<h4>NVIDIA Maxine Video Effects 0.1.0.1</h4><p>${globalThis.studioEnglish ? 'Optional legacy video effects component; not required for setup. Download: 490 MB.' : 'Необязательный компонент прежних видеоэффектов; для настройки не требуется. Загрузка: 490 МБ.'}</p><p><a href="/maxine-licenses/NVIDIA-Software-License-Agreement-2025.05.05.pdf" target="_blank" rel="noopener">${globalThis.studioEnglish ? 'NVIDIA software license' : 'Лицензия NVIDIA'}</a> · <a href="/maxine-licenses/NVIDIA-Open-Model-License-Agreements-24-10-2025.pdf" target="_blank" rel="noopener">${globalThis.studioEnglish ? 'Model license' : 'Лицензия моделей'}</a> · <a href="/maxine-licenses/product-specific-terms-for-nvidia-ai-products-2025.05.05.pdf" target="_blank" rel="noopener">${globalThis.studioEnglish ? 'Product terms' : 'Условия продукта'}</a> · <a href="/maxine-licenses/THIRD_PARTY.md" target="_blank" rel="noopener">Third-party notices</a> · <a href="/maxine-licenses/ThirdPartyLicenses_VFX_SDK.txt" target="_blank" rel="noopener">VFX SDK licenses</a></p><p id="wizard-maxine-status" role="status" aria-live="polite"></p><progress id="wizard-maxine-progress" hidden></progress><div class="button-row"><button type="button" id="wizard-maxine-download">${globalThis.studioEnglish ? 'Download Maxine' : 'Скачать Maxine'}</button><button type="button" id="wizard-maxine-cancel" hidden>${globalThis.studioEnglish ? 'Cancel' : 'Отменить'}</button></div>`;
  const automatic = document.createElement('section');
  automatic.id = 'wizard-automatic';
  automatic.innerHTML = `<h4>${globalThis.studioEnglish ? 'Quick setup' : 'Быстрая установка'}</h4>
    <p>${globalThis.studioEnglish ? 'Install missing files automatically. Existing files are kept.' : 'Автоматически установить недостающие файлы. Существующие файлы сохранятся.'}</p>
    <p><a href="/h3-terms.html">${globalThis.studioEnglish ? 'H3 terms and confirmation' : 'Условия H3 и подтверждение'}</a> · <a href="/maxine-licenses/NVIDIA-Software-License-Agreement-2025.05.05.pdf" target="_blank" rel="noopener">${globalThis.studioEnglish ? 'NVIDIA Maxine license' : 'Лицензия NVIDIA Maxine'}</a></p>
    <p class="muted">${globalThis.studioEnglish ? 'Installing RTX Video means you accept the ' : 'Устанавливая RTX Video, вы принимаете '}<a href="/rtx-licenses/NVIDIA_RTX_Video_SDK_License.pdf" target="_blank" rel="noopener">${globalThis.studioEnglish ? 'module terms' : 'условия модуля'}</a>.</p>
    <div><p id="wizard-auto-base-info"></p><button type="button" class="primary" id="wizard-auto-base" disabled>${globalThis.studioEnglish ? 'Install recommended INT8' : 'Установить рекомендуемый INT8'}</button></div>
    <div><p id="wizard-auto-full-info"></p><button type="button" id="wizard-auto-full" disabled>${globalThis.studioEnglish ? 'Install all, including INT4' : 'Установить всё, включая INT4'}</button></div>
    <div><p id="wizard-auto-rtx-info"></p><p><a href="https://github.com/Merserk/dlss5-visual-enhancer/releases/tag/v7.0" target="_blank" rel="noopener noreferrer">Enhancer v7.0</a> · <a href="/rtx-licenses/NVIDIA_RTX_Video_SDK_License.pdf" target="_blank" rel="noopener">${globalThis.studioEnglish ? 'RTX Video SDK license' : 'Лицензия RTX Video SDK'}</a></p><button type="button" id="wizard-auto-rtx">${globalThis.studioEnglish ? 'Download RTX Video only' : 'Скачать только RTX Video'}</button></div>
    <p id="wizard-auto-status" role="status" aria-live="polite">${globalThis.studioEnglish ? 'Checking installation…' : 'Проверяем установку…'}</p>
    <progress id="wizard-auto-progress" hidden></progress>
    <div class="button-row"><button type="button" id="wizard-auto-cancel" hidden>${globalThis.studioEnglish ? 'Cancel installation' : 'Отменить установку'}</button><button type="button" id="wizard-auto-reconnect" hidden>${globalThis.studioEnglish ? 'Reconnect' : 'Восстановить связь'}</button></div>`;
  const components = document.createElement('details');
  components.innerHTML = `<summary>${globalThis.studioEnglish ? 'Individual components and licenses' : 'Отдельные компоненты и лицензии'}</summary>`;
  components.append(runtime, maxine);
  const sources = document.createElement('details');
  sources.innerHTML = '<summary>' + (globalThis.studioEnglish ? 'Installed models, other downloads and existing folders' : 'Установленные модели, другие загрузки и свои папки') + '</summary>';
  sources.append($('model-sources'));
  video.append(automatic, sources, components);
  const advanced=document.createElement('details');advanced.innerHTML=(globalThis.studioEnglish?"<summary>Engine and advanced settings</summary>":'<summary>Движок и дополнительные настройки</summary>');originalVideo.before(video,panels[1],panels[2],advanced);advanced.append($('connections-status'),originalVideo,originalWriter);
  panels[1].innerHTML=(globalThis.studioEnglish?"<h3>Who will write the script?</h3><p>Choose a model on a running server, a cloud service, or a GGUF model on this computer.</p><p id=\"wizard-writer-status\" role=\"status\"></p><button type=\"button\" id=\"wizard-writer-open\" class=\"primary\">Choose a writer</button>":'<h3>Кто будет писать сценарий?</h3><p>Выберите модель на запущенном сервере, облачный сервис или модель GGUF на компьютере.</p><p id="wizard-writer-status" role="status"></p><button type="button" id="wizard-writer-open" class="primary">Выбрать сценариста</button>');
  const quickWriter = document.createElement('section');
  quickWriter.innerHTML = `<h4>${globalThis.studioEnglish ? 'Install a local writer' : 'Установить локального сценариста'}</h4><p id="wizard-writer-plan">${globalThis.studioEnglish ? 'Checking download size…' : 'Узнаём размер загрузки…'}</p><button type="button" class="primary" id="wizard-writer-install" disabled>${globalThis.studioEnglish ? 'Install and connect' : 'Установить и подключить'}</button><p id="wizard-writer-install-status" role="status" aria-live="polite"></p><progress id="wizard-writer-progress" hidden></progress><div class="button-row"><button type="button" id="wizard-writer-cancel" hidden>${globalThis.studioEnglish ? 'Cancel installation' : 'Отменить установку'}</button><button type="button" id="wizard-writer-retry" hidden>${globalThis.studioEnglish ? 'Check again' : 'Проверить ещё раз'}</button></div>`;
  panels[1].insertBefore(quickWriter, $('wizard-writer-status'));
  panels[2].innerHTML=(globalThis.studioEnglish?"<h3>Ready to start?</h3><div id=\"wizard-readiness\" role=\"status\"></div>":'<h3>Можно начинать?</h3><div id="wizard-readiness" role="status"></div>');
  const actions=document.createElement('div');actions.className='button-row wizard-actions';actions.innerHTML=(globalThis.studioEnglish?"<button type=\"button\" id=\"wizard-back\">Back</button><button type=\"button\" id=\"wizard-next\" class=\"primary\">Next · writer →</button><button type=\"button\" id=\"wizard-later\">Later</button>":'<button type="button" id="wizard-back">Назад</button><button type="button" id="wizard-next" class="primary">Дальше · сценарист →</button><button type="button" id="wizard-later">Позже</button>');dialog.append(actions);
  let step=0,refreshing=false;
  async function request(path,body){const r=path==='/api/settings'&&body===undefined&&window.studioSettingsRead?await window.studioSettingsRead():await fetch(path,body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});const result=await r.json();if(!r.ok)throw Error(result.error||(globalThis.studioEnglish?"Could not check settings":'Не удалось проверить настройки'));return result;}
  const runtimePath = '/api/setup/runtime-packages';
  let runtimeTimer, runtimeBusy = false, runtimeSeen = false;
  const runtimeSize = n => {
    n = Number(n) || 0;
    if (n >= 1000 ** 3) return (n / 1000 ** 3).toFixed(2) + (globalThis.studioEnglish ? ' GB' : ' ГБ');
    if (n >= 1000 ** 2) return (n / 1000 ** 2).toFixed(1) + (globalThis.studioEnglish ? ' MB' : ' МБ');
    return n + (globalThis.studioEnglish ? ' bytes' : ' байт');
  };
  function networkRate(data) {
    const count = Number(data.network_streams);
    if (!count) return '';
    const speed = (Math.max(0, Number(data.network_speed) || 0) / 1e6).toFixed(2);
    return ' · ' + speed + (globalThis.studioEnglish ? ' MB/s · Connections ' : ' МБ/с · Соединений ') + count;
  }
  const automaticPath = '/api/setup/automatic';
  let automaticTimer, automaticBusy = false, automaticLastStatus = '';
  function renderAutomatic(data) {
    clearTimeout(automaticTimer);
    const base = data.plans?.base, full = data.plans?.full;
    const active = ['running', 'cancelling'].includes(data.status);
    const rtxMissing = (data.rtx_missing || []).length > 0;
    $('wizard-auto-rtx-info').textContent = rtxMissing ? (globalThis.studioEnglish ? 'Both setup options include RTX Video from Enhancer v7.0. Usually about ' : 'Оба варианта установки включают RTX Video из Enhancer v7.0. Обычно около ') + runtimeSize(data.rtx_estimate) + (globalThis.studioEnglish ? '; if the server does not support partial downloads, up to ' : '; если сервер не поддерживает частичную загрузку, до ') + runtimeSize(data.rtx_max_bytes) + '.' : (globalThis.studioEnglish ? 'RTX Video is installed.' : 'RTX Video установлен.');
    const rtxButton = $('wizard-auto-rtx'); rtxButton.disabled = automaticBusy || active || !rtxMissing;
    rtxButton.textContent = ['error', 'cancelled'].includes(data.status) && data.pack === 'rtx' ? (globalThis.studioEnglish ? 'Retry RTX Video' : 'Повторить загрузку RTX Video') : (globalThis.studioEnglish ? 'Download RTX Video only' : 'Скачать только RTX Video');
    const describeSize = plan => plan ? runtimeSize(plan.remaining_bytes) : (globalThis.studioEnglish ? 'checking…' : 'проверяем…');
    $('wizard-auto-base-info').textContent = (globalThis.studioEnglish ? 'Recommended: INT8 video models, standard Qwen NVFP4 text encoder, required components and Realism People (not applied automatically). Download remaining: ' : 'Рекомендуем: видеомодели INT8, стандартный текстовый энкодер Qwen NVFP4, необходимые компоненты и Realism People (не применяется автоматически). Осталось скачать: ') + describeSize(base);
    $('wizard-auto-full-info').textContent = (globalThis.studioEnglish ? 'Optional full collection adds Maxine, FP16 VAE, a second text encoder and two INT4 video models. INT4 gives lower quality and is suitable only for very simple clips. Download remaining: ' : 'По желанию можно скачать полную коллекцию. Она добавит Maxine, VAE FP16, второй текстовый энкодер и две видеомодели INT4. У INT4 ниже качество. Они подходят только для очень простых роликов. Осталось скачать: ') + describeSize(full);
    for (const [plan, id] of [[base, 'wizard-auto-base-info'], [full, 'wizard-auto-full-info']]) if (plan && !plan.optional_bytes_known) $(id).textContent += globalThis.studioEnglish ? ' + Realism People size will be determined during installation.' : ' + размер Realism People будет определён при установке.';
    for (const pack of ['base', 'full']) {
      const button = $('wizard-auto-' + pack);
      const complete = data.status === 'completed' && (data.pack === pack || (data.pack === 'full' && pack === 'base')) && Number(data.plans?.[pack]?.remaining_bytes) === 0;
      button.hidden = complete;
      if (!active && !complete && data.plans?.[pack]?.bytes === 0)
        $('wizard-auto-' + pack + '-info').textContent += globalThis.studioEnglish ? ' All files are present.' : ' Все файлы уже на месте.';
      if (complete) $('wizard-auto-' + pack + '-info').textContent += globalThis.studioEnglish ? ' ✓ Ready.' : ' ✓ Готово.';
      button.disabled = automaticBusy || active || !data.plans?.[pack];
      button.textContent = ['error', 'cancelled', 'completed_with_warnings'].includes(data.status) && data.pack === pack ? (globalThis.studioEnglish ? 'Retry ' : 'Повторить: ') + (pack === 'base' ? (globalThis.studioEnglish ? 'basic' : 'базовый') : (globalThis.studioEnglish ? 'full' : 'полный')) : (pack === 'base' ? (globalThis.studioEnglish ? 'Install recommended INT8' : 'Установить рекомендуемый INT8') : (globalThis.studioEnglish ? 'Install all, including INT4' : 'Установить всё, включая INT4'));
    }
    const progress = $('wizard-auto-progress'); progress.hidden = !active;
    if (!active) for (const pack of ['base', 'full']) {
      if (data.plans?.[pack]?.bytes === 0 && data.status === 'idle')
        $('wizard-auto-' + pack).textContent = (globalThis.studioEnglish ? 'Check and connect ' : 'Проверить и подключить ') +
          (pack === 'base' ? 'INT8' : (globalThis.studioEnglish ? 'full collection' : 'полную коллекцию'));
    }
    if (active) { if (Number(data.total_bytes) > 0) { progress.max = Number(data.total_bytes); progress.value = Math.min(Number(data.bytes) || 0, progress.max * 0.99); } else progress.removeAttribute('value'); }
    let status = data.status === 'running' ? (globalThis.studioEnglish ? 'Installing' : 'Установка') : data.status === 'cancelling' ? (globalThis.studioEnglish ? 'Cancelling' : 'Отмена') : data.status === 'completed' ? (globalThis.studioEnglish ? 'Installation complete. Checking readiness.' : 'Установка завершена. Проверяем готовность.') : data.status === 'completed_with_warnings' ? (globalThis.studioEnglish ? 'Installation finished with warnings.' : 'Установка завершена с замечаниями.') : data.status === 'cancelled' ? (globalThis.studioEnglish ? 'Installation cancelled. You can retry.' : 'Установка отменена. Можно повторить.') : data.status === 'error' ? (globalThis.studioEnglish ? 'Installation failed. You can retry.' : 'Установка не завершена. Можно повторить.') : (globalThis.studioEnglish ? 'Choose a set to install.' : 'Выберите комплект для установки.');
    if (active && Number(data.total_bytes) > 0) status += ' · ' + runtimeSize(data.bytes) + ' / ' + runtimeSize(data.total_bytes) + networkRate(data);
    if (data.message) status += ' · ' + wrWizardSystem(data.message);
    if (data.warnings?.length) status += ' · ' + data.warnings.map(wrWizardSystem).join(' · ');
    $('wizard-auto-status').textContent = status;
    $('wizard-auto-cancel').hidden = !active; $('wizard-auto-cancel').disabled = automaticBusy || data.status === 'cancelling';
    $('wizard-auto-reconnect').hidden = true;
    if (active) automaticTimer = setTimeout(checkAutomatic, 1500);
    else if (['completed', 'completed_with_warnings'].includes(data.status) && data.status !== automaticLastStatus) {
      window.dispatchEvent(new CustomEvent('studio:models-changed', {detail:{origin:'automatic'}}));
      checkRuntime(); checkMaxine(); refresh(); firstRun();
    }
    automaticLastStatus = data.status;
  }
  async function checkAutomatic() {
    try { renderAutomatic(await request(automaticPath)); }
    catch (e) {
      clearTimeout(automaticTimer);
      $('wizard-auto-status').textContent = (globalThis.studioEnglish ? 'Connection lost. Installation may still be running: ' : 'Связь потеряна. Установка может продолжаться: ') + wrWizardSystem(e.message);
      $('wizard-auto-base').disabled = $('wizard-auto-full').disabled = true;
      $('wizard-auto-cancel').hidden = true; $('wizard-auto-progress').hidden = true; $('wizard-auto-reconnect').hidden = false;
      automaticTimer = setTimeout(checkAutomatic, 5000);
    }
  }
  async function automaticAction(path, body) {
    if (automaticBusy) return;
    automaticBusy = true; $('wizard-auto-rtx').disabled = true; $('wizard-auto-base').disabled = $('wizard-auto-full').disabled = $('wizard-auto-cancel').disabled = true;
    $('wizard-auto-status').textContent = globalThis.studioEnglish ? 'Sending request…' : 'Отправляем запрос…';
    try { const data = await request(path, body); automaticBusy = false; renderAutomatic(data); }
    catch (e) { automaticBusy = false; $('wizard-auto-status').textContent = (globalThis.studioEnglish ? 'Could not complete the request: ' : 'Не удалось выполнить запрос: ') + wrWizardSystem(e.message); $('wizard-auto-reconnect').hidden = false; automaticTimer = setTimeout(checkAutomatic, 1500); }
  }
  $('wizard-auto-rtx').onclick = () => automaticAction(automaticPath, {pack:'rtx', confirmed:true});
  $('wizard-auto-base').onclick = () => automaticAction(automaticPath, {pack:'base', confirmed:true});
  $('wizard-auto-full').onclick = () => automaticAction(automaticPath, {pack:'full', confirmed:true});
  $('wizard-auto-cancel').onclick = () => automaticAction(automaticPath + '/cancel', {});
  $('wizard-auto-reconnect').onclick = checkAutomatic;
  const writerSetupPath = '/api/local-writer/setup-';
  let writerSetupTimer, writerSetupBusy = false, writerPlan = null, writerLastStatus = '', writerConnectionLost = false;
  async function checkWriterPlan() {
    $('wizard-writer-retry').hidden = true;
    $('wizard-writer-plan').textContent = globalThis.studioEnglish ? 'Checking download size…' : 'Узнаём размер загрузки…';
    try {
      writerPlan = await request(writerSetupPath + 'plan', {choice:'9b'});
      $('wizard-writer-plan').textContent = (globalThis.studioEnglish ? 'Qwen 3.5 9B with vision encoder and local engine. Existing writer settings are kept. Download up to: ' : 'Qwen 3.5 9B с vision-энкодером и локальным движком. Настройки выбранного сценариста сохранятся. Загрузка до: ') + runtimeSize(writerPlan.download_bytes);
      await checkWriterSetup();
    } catch (e) {
      writerPlan = null; $('wizard-writer-install').disabled = true;
      $('wizard-writer-plan').textContent = (globalThis.studioEnglish ? 'Could not check the download size: ' : 'Не удалось узнать размер загрузки: ') + wrWizardSystem(e.message);
      $('wizard-writer-retry').hidden = false;
      await checkWriterSetup();
    }
  }
  function renderWriterSetup(data) {
    clearTimeout(writerSetupTimer);
    if (data.status === 'idle' && writerPlan?.connected) data = {status:'completed', connected:true};
    const active = ['running', 'downloading', 'cancelling'].includes(data.status);
    const progress = $('wizard-writer-progress'); progress.hidden = !active;
    if (active) { if (Number(data.total_bytes) > 0) { progress.max = Number(data.total_bytes); progress.value = Math.min(Number(data.bytes) || 0, progress.max * 0.99); } else progress.removeAttribute('value'); }
    let status = data.status === 'completed' ? (data.connected ? (globalThis.studioEnglish ? 'Installed and connected.' : 'Установлен и подключён.') : (globalThis.studioEnglish ? 'Installed; the existing writer selection was kept.' : 'Установлен; прежний выбор сценариста сохранён.')) : data.status === 'error' ? (globalThis.studioEnglish ? 'Installation failed. You can retry.' : 'Установка не завершена. Можно повторить.') : data.status === 'cancelled' ? (globalThis.studioEnglish ? 'Installation cancelled.' : 'Установка отменена.') : active ? (globalThis.studioEnglish ? 'Installing…' : 'Установка…') : '';
    if (active && Number(data.total_bytes) > 0) status += ' · ' + runtimeSize(data.bytes) + ' / ' + runtimeSize(data.total_bytes) + networkRate(data);
    if (data.message) status += (status ? ' · ' : '') + wrWizardSystem(data.message);
    $('wizard-writer-install-status').textContent = status;
    $('wizard-writer-install').hidden = data.status === 'completed' && data.connected;
    $('wizard-writer-install').disabled = writerSetupBusy || active || !writerPlan;
    $('wizard-writer-install').textContent = ['error', 'cancelled'].includes(data.status) ? (globalThis.studioEnglish ? 'Retry installation' : 'Повторить установку') : (globalThis.studioEnglish ? 'Install and connect' : 'Установить и подключить');
    $('wizard-writer-cancel').hidden = !active; $('wizard-writer-cancel').disabled = writerSetupBusy || data.status === 'cancelling';
    if (active) writerSetupTimer = setTimeout(checkWriterSetup, 1500);
    const finished = data.status === 'completed' && writerLastStatus !== data.status;
    writerLastStatus = data.status;
    if (finished) { window.studioSettingsInvalidate?.(); window.studioShell?.refreshSettings(); document.dispatchEvent(new Event('studio:writer-changed')); refresh(); checkWriterPlan(); }
  }
  async function checkWriterSetup() {
    try { const data = await request(writerSetupPath + 'status'); const recovered = writerConnectionLost; writerConnectionLost = false; renderWriterSetup(data); if (recovered && step === 1) checkWriterPlan(); }
    catch (e) {
      writerConnectionLost = true; clearTimeout(writerSetupTimer); $('wizard-writer-install').disabled = true; $('wizard-writer-cancel').hidden = true;
      $('wizard-writer-install-status').textContent = (globalThis.studioEnglish ? 'Connection lost. Installation may still be running: ' : 'Связь потеряна. Установка может продолжаться: ') + wrWizardSystem(e.message);
      $('wizard-writer-retry').hidden = false; writerSetupTimer = setTimeout(checkWriterSetup, 5000);
    }
  }
  async function writerSetupAction(action, body) {
    if (writerSetupBusy) return;
    writerSetupBusy = true; $('wizard-writer-install').disabled = $('wizard-writer-cancel').disabled = true;
    $('wizard-writer-install-status').textContent = globalThis.studioEnglish ? 'Sending request…' : 'Отправляем запрос…';
    try { const data = await request(writerSetupPath + action, body); writerSetupBusy = false; renderWriterSetup(data); }
    catch (e) { writerSetupBusy = false; $('wizard-writer-install-status').textContent = (globalThis.studioEnglish ? 'Could not complete the request: ' : 'Не удалось выполнить запрос: ') + wrWizardSystem(e.message); $('wizard-writer-retry').hidden = false; writerSetupTimer = setTimeout(checkWriterSetup, 1500); }
  }
  $('wizard-writer-install').onclick = () => writerSetupAction('start', {choice:'9b'});
  $('wizard-writer-cancel').onclick = () => writerSetupAction('cancel', {});
  $('wizard-writer-retry').onclick = checkWriterPlan;
  function renderRuntime(data) {
    clearTimeout(runtimeTimer);
    if (!data.available) { runtime.hidden = true; return; }
    const packages = (data.packages || []).filter(p => Number(p.missing_files) > 0);
    const active = ['downloading', 'cancelling'].includes(data.status);
    runtime.hidden = !packages.length && !active && !['completed', 'error', 'cancelled'].includes(data.status);
    if (runtime.hidden) return;
    runtimeSeen = true;
    const list = $('wizard-runtime-list'); list.replaceChildren();
    for (const pkg of packages) {
      const li = document.createElement('li');
      li.textContent = `${pkg.name} ${pkg.version} · ${pkg.missing_files} ${globalThis.studioEnglish ? 'files missing' : 'файлов не хватает'} · ${runtimeSize(pkg.bytes)}`;
      list.append(li);
    }
    const progress = $('wizard-runtime-progress');
    progress.hidden = !active;
    if (active) { progress.max = Number(data.total_bytes) || 1; progress.value = Number(data.bytes) || 0; }
    const size = runtimeSize(data.total_bytes);
    let summary;
    if (active) summary = (data.status === 'cancelling' ? (globalThis.studioEnglish ? 'Cancelling… ' : 'Отмена загрузки… ') : (globalThis.studioEnglish ? 'Downloading: ' : 'Загружаем: ')) + runtimeSize(data.bytes) + ' / ' + size + networkRate(data);
    else if (data.status === 'completed') summary = globalThis.studioEnglish ? 'Supporting components are ready.' : 'Вспомогательные компоненты готовы.';
    else if (data.status === 'error') summary = (globalThis.studioEnglish ? 'Download failed. ' : 'Не удалось скачать компоненты. ') + wrWizardSystem(data.message || '');
    else if (data.status === 'cancelled') summary = globalThis.studioEnglish ? 'Download cancelled. You can try again.' : 'Загрузка отменена. Можно попробовать снова.';
    else summary = (globalThis.studioEnglish ? 'Needed for Studio features. Download size: ' : 'Нужны для работы функций Studio. Объём загрузки: ') + size + (globalThis.studioEnglish ? '. Existing files are kept.' : '. Существующие файлы сохранятся.');
    $('wizard-runtime-summary').textContent = summary;
    $('wizard-runtime-download').hidden = active || !packages.length;
    $('wizard-runtime-download').disabled = runtimeBusy;
    $('wizard-runtime-download').textContent = data.status === 'error' || data.status === 'cancelled' ? (globalThis.studioEnglish ? 'Try again' : 'Попробовать снова') : (globalThis.studioEnglish ? 'Download components' : 'Скачать компоненты');
    $('wizard-runtime-cancel').hidden = !active;
    $('wizard-runtime-cancel').disabled = runtimeBusy || data.status === 'cancelling';
    $('wizard-runtime-check').hidden = true;
    if (active) runtimeTimer = setTimeout(checkRuntime, 1500);
  }
  async function checkRuntime() {
    try { renderRuntime(await request(runtimePath)); }
    catch (e) {
      clearTimeout(runtimeTimer);
      if (!runtimeSeen) return;
      runtime.hidden = false;
      $('wizard-runtime-summary').textContent = (globalThis.studioEnglish ? 'Could not check the download: ' : 'Не удалось проверить загрузку: ') + wrWizardSystem(e.message);
      $('wizard-runtime-progress').hidden = true;
      $('wizard-runtime-download').hidden = true;
      $('wizard-runtime-cancel').hidden = true;
      $('wizard-runtime-check').hidden = false;
    }
  }
  async function runtimeAction(path, body) {
    if (runtimeBusy) return;
    runtimeBusy = true;
    $('wizard-runtime-download').disabled = true; $('wizard-runtime-cancel').disabled = true;
    try { const data = await request(path, body); runtimeBusy = false; renderRuntime(data); }
    catch (e) {
      $('wizard-runtime-summary').textContent = (globalThis.studioEnglish ? 'Could not start the action: ' : 'Не удалось выполнить действие: ') + wrWizardSystem(e.message);
      $('wizard-runtime-check').hidden = false;
    } finally { if (runtimeBusy) { runtimeBusy = false; $('wizard-runtime-download').disabled = false; $('wizard-runtime-cancel').disabled = false; } }
  }
  $('wizard-runtime-download').onclick = () => runtimeAction(runtimePath, {confirmed:true});
  $('wizard-runtime-cancel').onclick = () => runtimeAction(runtimePath + '/cancel', {});
  $('wizard-runtime-check').onclick = checkRuntime;
  const maxinePath = runtimePath + '/maxine';
  let maxineTimer, maxineBusy = false;
  function renderMaxine(data) {
    clearTimeout(maxineTimer);
    maxine.hidden = !data.available;
    if (!data.available) return;
    const missing = (data.packages || []).some(p => Number(p.missing_files) > 0);
    const active = ['downloading', 'cancelling'].includes(data.status);
    const progress = $('wizard-maxine-progress'); progress.hidden = !active;
    if (active) { progress.max = Number(data.total_bytes) || 1; progress.value = Number(data.bytes) || 0; }
    $('wizard-maxine-status').textContent = active ? runtimeSize(data.bytes) + ' / ' + runtimeSize(data.total_bytes) + networkRate(data) : !missing ? (globalThis.studioEnglish ? 'Maxine is installed.' : 'Maxine установлен.') : data.status === 'error' ? (globalThis.studioEnglish ? 'Download failed: ' : 'Ошибка загрузки: ') + wrWizardSystem(data.message || '') : data.status === 'cancelled' ? (globalThis.studioEnglish ? 'Download cancelled.' : 'Загрузка отменена.') : (globalThis.studioEnglish ? 'Not installed.' : 'Не установлен.');
    const button = $('wizard-maxine-download'); button.hidden = active || !missing; button.disabled = maxineBusy;
    button.textContent = ['error', 'cancelled'].includes(data.status) ? (globalThis.studioEnglish ? 'Try again' : 'Попробовать снова') : (globalThis.studioEnglish ? 'Download Maxine' : 'Скачать Maxine');
    $('wizard-maxine-cancel').hidden = !active; $('wizard-maxine-cancel').disabled = maxineBusy || data.status === 'cancelling';
    if (active) maxineTimer = setTimeout(checkMaxine, 1500);
  }
  async function checkMaxine() {
    try { renderMaxine(await request(maxinePath)); }
    catch (e) { clearTimeout(maxineTimer); $('wizard-maxine-status').textContent = (globalThis.studioEnglish ? 'Could not check Maxine: ' : 'Не удалось проверить Maxine: ') + wrWizardSystem(e.message); }
  }
  async function maxineAction(path, body) {
    if (maxineBusy) return;
    maxineBusy = true; $('wizard-maxine-download').disabled = true; $('wizard-maxine-cancel').disabled = true;
    try { const data = await request(path, body); maxineBusy = false; renderMaxine(data); }
    catch (e) { $('wizard-maxine-status').textContent = (globalThis.studioEnglish ? 'Action failed: ' : 'Не удалось выполнить действие: ') + wrWizardSystem(e.message); }
    finally { maxineBusy = false; $('wizard-maxine-download').disabled = false; $('wizard-maxine-cancel').disabled = false; }
  }
  $('wizard-maxine-download').onclick = () => maxineAction(maxinePath, {confirmed:true});
  $('wizard-maxine-cancel').onclick = () => maxineAction(maxinePath + '/cancel', {});
  function markVideo(ready){nav.children[0].textContent=ready?(globalThis.studioEnglish?"1 · Video ✓":'1 · Видео ✓'):(globalThis.studioEnglish?"1 · Video":'1 · Видео');nav.children[0].classList.toggle('wizard-step-ready',!!ready);}
  document.addEventListener('studio:models-status',e=>markVideo(e.detail?.ready));
  async function refresh(){if(refreshing)return;refreshing=true;try{const [cfg,models]=await Promise.all([request('/api/settings'),request('/api/setup/model-sources')]);const writer=cfg.provider==='builtin'?!!cfg.builtin_model:cfg.provider==='chatgpt'?!!cfg.codex_model:!!cfg.model;const name=cfg.provider==='builtin'?cfg.builtin_model:cfg.provider==='chatgpt'?'ChatGPT · '+cfg.codex_model:cfg.model;const text=writer?(globalThis.studioEnglish?"Selected: ":'Выбран: ')+name+(globalThis.studioEnglish?". Availability is checked when used.":'. Доступность проверяется при обращении.'):(globalThis.studioEnglish?"No writer selected yet.":'Сценарист пока не выбран.');$('wizard-writer-status').textContent=text;$('wizard-readiness').replaceChildren();const modes=models.summary?.modes||{};markVideo(!!modes.standard?.ready&&!!modes.keyframes?.ready);for(const [key,title] of [['standard',(globalThis.studioEnglish?"Video from description":'Видео по описанию')],['keyframes',(globalThis.studioEnglish?"First and last frame":'Первый и последний кадр')]]){const p=document.createElement('p'),ready=modes[key]?.ready;if(ready)p.className='wizard-ok';p.textContent=(ready?'✓ ':'○ ')+title+': '+(ready?(globalThis.studioEnglish?"files found":'файлы найдены'):(globalThis.studioEnglish?"files or engine setup needed":'нужны файлы или настройка движка'));$('wizard-readiness').append(p);}const p=document.createElement('p');p.textContent=text;$('wizard-readiness').append(p);}catch(e){$('wizard-writer-status').textContent=$('wizard-readiness').textContent=wrWizardSystem(e.message);}finally{refreshing=false;}}
  function show(index){step=index;panels.forEach((p,i)=>p.hidden=i!==step);for(const [i,b] of [...nav.children].entries())b.setAttribute('aria-current',i===step?'step':'false');advanced.hidden=step!==0;$('wizard-back').hidden=step===0;$('wizard-next').textContent=[(globalThis.studioEnglish?"Next · writer →":'Дальше · сценарист →'),(globalThis.studioEnglish?"Check readiness →":'Проверить готовность →'),(globalThis.studioEnglish?"Back to video":'Вернуться к видео')][step];if(step>0)refresh();if(step===1&&!writerPlan){checkWriterSetup();checkWriterPlan();}}
  $('wizard-back').onclick=()=>show(step-1);$('wizard-next').onclick=()=>{if(step<2)show(step+1);else if(document.getElementById('idea-form')){dialog.close();$('idea')?.focus();}else{dialog.close();location.href='/';}};
  $('wizard-later').onclick=()=>dialog.close();
  $('wizard-writer-open').onclick=()=>window.localWriter?.open();
  document.addEventListener('studio:writer-changed',()=>{if(dialog.open)refresh();});
  const openConnections=$('connections-open').onclick;
  $('connections-open').textContent=(globalThis.studioEnglish?"Setup wizard":'Мастер настройки');$('connections-open').onclick=()=>{if(dialog.open)return;show(0);checkAutomatic();checkRuntime();checkMaxine();const parent=$('studio-settings-dialog');if(parent?.open)parent.close();openConnections();fetch('/api/setup/welcome',{method:'POST',headers:{'Content-Type':'application/json'},body:'{}'}).catch(()=>{});};
  show(0);
  const first=document.createElement('section');first.id='studio-first-run';first.hidden=true;first.className='panel';first.innerHTML=(globalThis.studioEnglish?"<h3>First time here?</h3><p>Studio will find video models and help you choose a writer.</p><button type=\"button\" class=\"primary\">Set up Studio</button>":'<h3>Первый запуск?</h3><p>Studio найдёт модели для видео и поможет выбрать сценариста.</p><button type="button" class="primary">Настроить Studio</button>');document.getElementById('idea-panel')?.prepend(first);first.querySelector('button').onclick=()=>$('connections-open').click();
  async function firstRun(){try{const [cfg,models]=await Promise.all([request('/api/settings'),request('/api/setup/model-sources')]);const writer=cfg.provider==='builtin'?cfg.builtin_model:cfg.provider==='chatgpt'?cfg.codex_model:cfg.model;first.hidden=!!writer&&Object.values(models.summary?.modes||{}).some(m=>m.ready);}catch{}}
  document.addEventListener('studio:writer-changed',firstRun);firstRun();
  if(document.getElementById('idea-form')&&!location.search){
    let interacted=false;
    for(const event of ['pointerdown','keydown','input'])document.addEventListener(event,()=>{interacted=true;},{once:true,capture:true});
    (async()=>{try{const result=await request('/api/setup/welcome');if(result.show&&!interacted&&!document.hidden&&!document.querySelector('dialog[open],input:focus,textarea:focus,select:focus'))$('connections-open').click();}catch{}})();
  }
})();
