'use strict';
// Use the same ready RefMods and assignment fields as the Video workspace.
(() => {
  const panel = document.createElement('section');
  panel.className = 'clip-characters';
  panel.innerHTML = `<div id="clip-character-list"></div><button type="button" id="clip-character-choose">${(globalThis.studioEnglish?"＋ Character":"＋ Персонаж")}</button> <a href="/characters.html">${(globalThis.studioEnglish?"Create character ↗":"Создать персонажа ↗")}</a>`;
  document.querySelector('.generation-settings').after(panel);

  const dialog = document.createElement('dialog');
  dialog.id = 'clip-character-dialog';
  dialog.setAttribute('aria-labelledby', 'clip-character-title');
  dialog.innerHTML = `<h2 id="clip-character-title">${(globalThis.studioEnglish?"Select characters":"Выберите персонажей")}</h2><p id="clip-character-error" role="alert"></p><div id="clip-character-options"></div><p id="clip-character-budget" role="status"></p><div class="clip-character-actions"><button type="button" id="clip-character-cancel">${(globalThis.studioEnglish?"Cancel":"Отмена")}</button><button type="button" id="clip-character-save" class="primary">${(globalThis.studioEnglish?"Save":"Сохранить")}</button></div>`;
  document.body.append(dialog);
  let session = null, saving = false;

  function node(tag, text) {
    const element = document.createElement(tag);
    if (text) element.textContent = text;
    return element;
  }
  function budget() {
    const total = session.rows.reduce((sum, row) => sum + (session.library.find(c => c.id === row.id)?.tokens || 0), 0);
    $('clip-character-budget').textContent = `${(globalThis.studioEnglish?"Selected: ":"Выбрано: ")}${session.rows.length}${(globalThis.studioEnglish?" of 8.":" из 8.")}` + (total > 65536 ? (globalThis.studioEnglish?" Character size limit exceeded.":" Превышен размер персонажей.") : '');
    $('clip-character-save').disabled = saving || session.loading || session.rows.length > 8 || total > 65536;
  }
  function options() {
    const root = $('clip-character-options');
    root.replaceChildren();
    if (!session.library.length) root.textContent = (globalThis.studioEnglish?"No ready characters yet. Create one in the library.":"Готовых персонажей пока нет. Создайте персонажа в библиотеке.");
    for (const entry of session.library) {
      const tile = node('article'), label = node('label'), check = node('input');
      const img = node('img'), name = node('strong', entry.name);
      tile.className = 'scene-character-option';
      check.type = 'checkbox';
      check.dataset.characterId = entry.id;
      check.checked = session.rows.some(row => row.id === entry.id);
      img.alt = '';
      img.loading = 'lazy';
      if (/^\/(?:media|api)\//.test(entry.preview_url || '') && !/[\\\r\n]/.test(entry.preview_url)) img.src = entry.preview_url;
      label.append(check, img, name);
      tile.append(label);

      const details = node('details'), fields = node('div');
      details.hidden = !check.checked;
      details.append(node('summary', (globalThis.studioEnglish?"Role and clothing · optional":"Роль и одежда · необязательно")));
      fields.className = 'scene-character-fields';
      details.append(fields);
      tile.append(details);
      function fill() {
        fields.replaceChildren();
        const row = session.rows.find(item => item.id === entry.id);
        if (!row) return;
        for (const [key, title] of [['name', (globalThis.studioEnglish?"Name in prompt":"Имя в промпте")], ['role', (globalThis.studioEnglish?"Role and action":"Роль и действие")], ['clothing', (globalThis.studioEnglish?"Clothing":"Одежда")]]) {
          const field = node('label', title), input = node('input');
          input.value = row[key] || '';
          input.maxLength = key === 'name' ? 80 : 1000;
          input.dataset.characterField = key;
          input.oninput = () => { row[key] = input.value; };
          field.append(input);
          fields.append(field);
        }
      }
      check.onchange = () => {
        if (check.checked) session.rows.push({id: entry.id, name: entry.name, role: '', clothing: ''});
        else session.rows = session.rows.filter(row => row.id !== entry.id);
        details.hidden = !check.checked;
        fill();
        budget();
      };
      fill();
      root.append(tile);
    }
    // Keep unavailable assignments visible until the user explicitly removes them.
    for (const row of session.rows.filter(item => !session.library.some(c => c.id === item.id))) {
      const item = node('div', `${row.name || row.id}${(globalThis.studioEnglish?" · unavailable ":" · недоступен ")}`), remove = node('button', (globalThis.studioEnglish?"Remove":"Убрать"));
      remove.type = 'button';
      remove.onclick = () => { session.rows = session.rows.filter(value => value.id !== row.id); options(); };
      item.append(remove);
      root.append(item);
    }
    budget();
  }
  $('clip-character-choose').onclick = async () => {
    if (!project || inProgress() || project.trashed) return;
    const opened = {id: project.id, revision: project.revision, rows: structuredClone(project.refmods || []), library: [], loading: true};
    session = opened;
    $('clip-character-error').textContent = '';
    $('clip-character-options').textContent = (globalThis.studioEnglish?"Loading characters…":"Загружаем персонажей…");
    budget();
    dialog.showModal();
    try {
      const data = await api('/api/refmods');
      if (session !== opened || !dialog.open || project?.id !== opened.id) return;
      opened.library = data.characters.filter(c => c.state === 'ready');
      opened.loading = false;
      options();
    } catch (error) {
      if (session === opened && dialog.open && project?.id === opened.id) $('clip-character-error').textContent = globalThis.studioMessage?.(error.message)??error.message;
    }
  };
  $('clip-character-cancel').onclick = () => dialog.close();
  dialog.oncancel = event => { if (saving) event.preventDefault(); };
  dialog.onclose = () => { if (!dialog.open) session = null; };
  $('clip-character-save').onclick = async () => {
    if (saving) return;
    saving = true;
    budget();
    $('clip-character-cancel').disabled = true;
    dialog.querySelectorAll('input').forEach(input => { input.disabled = true; });
    try {
      if (!project || project.id !== session.id || project.revision !== session.revision) throw Error((globalThis.studioEnglish?"The project changed. Close the dialog and select characters again.":"Проект изменился. Закройте окно и выберите персонажей заново."));
      await perform(async () => {
        const refmods = session.rows.map(({id, name, role, clothing}) => ({id, name, role, clothing}));
        project = await api('/api/clip-edits/' + project.id + '/characters', {revision: project.revision, refmods});
        render();
      }, true);
      dialog.close();
    } catch (error) {
      $('clip-character-error').textContent = globalThis.studioMessage?.(error.message)??error.message;
    } finally {
      saving = false;
      $('clip-character-cancel').disabled = false;
      dialog.querySelectorAll('input').forEach(input => { input.disabled = false; });
      if (session) budget();
    }
  };
  window.studioClipCharacters = {
    update() {
      const rows = project?.refmods || [], list = $('clip-character-list');
      list.replaceChildren();
      for (const row of rows) {
        const chip = node('span', row.name || row.id);
        chip.className = 'scene-character-chip';
        list.append(chip);
      }
      $('clip-character-choose').textContent = rows.length ? (globalThis.studioEnglish?"Characters…":"Персонажи…") : (globalThis.studioEnglish?"＋ Character":"＋ Персонаж");
      $('clip-character-choose').disabled = !project || inProgress() || !!project?.trashed;
    }
  };
  window.studioClipCharacters.update();
})();
