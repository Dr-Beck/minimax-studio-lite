'use strict';
(() => {
  const panel = document.createElement('details');
  panel.id = 'scene-memory-panel';
  panel.innerHTML = `
    <summary>${(globalThis.studioEnglish?"Setting from previous scenes":"Обстановка из прошлых сцен")}</summary>
    <div class="scene-memory-name">
      <label for="scene-memory-location">${(globalThis.studioEnglish?"Location name":"Название места")}</label>
      <studio-help button-id="scene-memory-help-button" help-id="scene-memory-help" label="${(globalThis.studioEnglish?"Why name the location?":"Зачем указывать название места?")}" text="${(globalThis.studioEnglish?"Helps keep the setting consistent.":"Помогает сохранить обстановку.")}" example="${(globalThis.studioEnglish?"use ‘kitchen’ in two scenes: a frame from the first accepted take can guide the second.":"укажите «кухня» в двух сценах: кадр принятого первого дубля может стать образцом для второй.")}"></studio-help>
    </div>
    <input id="scene-memory-location" maxlength="160" placeholder="${(globalThis.studioEnglish?"For example, kitchen":"Например, кухня")}">
    <label>${(globalThis.studioEnglish?"Source of setting":"Откуда взять обстановку")}<select id="scene-memory-source"></select></label>
    <p id="scene-memory-status" role="status" class="muted"></p>
    <div id="scene-memory-previews" class="scene-memory-previews"></div>`;
  ($('advanced-scene') || $('scene-form').querySelector('.render-note')).before(panel);
  const messages = {
    off: (globalThis.studioEnglish?"Memory is off for this scene.":"Память выключена для этой сцены."),
    empty: (globalThis.studioEnglish?"After a take is accepted, its setting can be used in later scenes.":"После принятия дубля его обстановку можно использовать в следующих сценах."),
    new_location: (globalThis.studioEnglish?"No accepted scenes use this location yet. The previous setting will not be carried over.":"Принятых сцен этой локации ещё нет. Предыдущее окружение не переносится."),
    needs_location: (globalThis.studioEnglish?"Enter a location or choose an accepted scene. Previous surroundings are not used for a new location.":"Укажите локацию или выберите принятую сцену. Для новой локации прежнее окружение не используется."),
    reference_limit: (globalThis.studioEnglish?"All slots are occupied by your images and characters. Free at least one for memory.":"Все места заняты вашими изображениями и персонажами. Для памяти освободите хотя бы одно."),
    source_unavailable: (globalThis.studioEnglish?"The source is no longer accepted. Choose another or return to automatic selection.":"Источник больше не принят. Выберите другой или вернитесь к автоматическому выбору."),
    unsupported: (globalThis.studioEnglish?"Memory is available for standard H3 scenes. Keyframes and inserts use their own guides.":"Память доступна для обычных сцен H3. Ключевые кадры и вставки используют собственные ориентиры.")
  };
  let signature = '';
  window.studioSceneMemory = {
    values() {
      return {location: $('scene-memory-location').value.trim(), memory_source: $('scene-memory-source').value};
    },
    update(values = {}) {
      const p = state.project, scene = sceneObject();
      panel.hidden = !p || p.workspace === 'audio' || p.workspace === 'refmod';
      if (panel.hidden) return;
      const input = $('scene-memory-location'), select = $('scene-memory-source');
      if (document.activeElement !== input) input.value = values.location || '';
      input.placeholder = scene?.control_card?.location_id || scene?.control_card?.location || (globalThis.studioEnglish?"For example, kitchen":"Например, кухня");
      const source = values.memory_source || 'auto';
      const previous = (p.scenes || []).slice(0, state.scene).filter(s => s.takes?.some(t => t.id === s.accepted_take_id && t.status === 'completed' && !t.stale));
      const next = JSON.stringify([p.id, state.scene, source, previous.map(s => [s.id, s.title, s.accepted_take_id])]);
      if (signature !== next) {
        signature = next;
        select.replaceChildren();
        for (const [value, title] of [['auto', (globalThis.studioEnglish?"Automatic by location":"Автоматически по месту")], ['off', (globalThis.studioEnglish?"Off":"Выключено")], ...previous.map(s => [s.id, `${(globalThis.studioEnglish?"Scene ":"Сцена ")}${s.index + 1} · ${s.title}`])]) {
          const option = document.createElement('option'); option.value = value; option.textContent = title; select.append(option);
        }
        if (!Array.from(select.options).some(o => o.value === source)) {
          const option = document.createElement('option'); option.value = source; option.textContent = (globalThis.studioEnglish?"Source no longer available":"Источник больше недоступен"); select.append(option);
        }
        select.value = source;
      }
      if (document.activeElement !== select) select.value = source;
      const unsupported = (scene?.generation_mode || 'standard') !== 'standard';
      input.disabled = select.disabled = state.busy || unsupported;
      input.title = select.title = unsupported ? messages.unsupported : '';
      const memory = scene?.scene_memory, images = memory?.images || [];
      const dirty = values.location !== (scene?.location || '') || source !== (scene?.memory_source || 'auto');
      const status = $('scene-memory-status'), previews = $('scene-memory-previews');
      let text = dirty ? (globalThis.studioEnglish?"Memory will update when the H3 prompt is prepared.":"Память обновится при подготовке H3-промпта.") : messages[memory?.status] || (globalThis.studioEnglish?"Frames will be selected when the H3 prompt is prepared after the previous scene is accepted.":"Кадры подберутся при подготовке H3-промпта после принятия предыдущей сцены.");
      if (!dirty && memory?.status === 'ready') {
        text = `${(globalThis.studioEnglish?"Settings from scenes: ":"Окружение из сцен: ")}${memory.sources.map(s => s.scene_index + 1).join(', ')}${(globalThis.studioEnglish?". Frames: ":". Кадров: ")}${images.length}.`;
        if (memory.sources.some(s => !s.user_reviewed)) text += (globalThis.studioEnglish?" Includes an automatic or earlier selection without a manual review mark.":" Есть выбор автоматики или прежний выбор без отметки ручной проверки.");
      }
      if (source === 'off') text = messages.off;
      if ((scene?.generation_mode || 'standard') !== 'standard') text = messages.unsupported;
      if (source !== 'off' && window.localWriter?.visionStatus() === false) text += (globalThis.studioEnglish?" Reviewing memory requires a vision-capable writer.":" Для просмотра памяти нужен сценарист со зрением.");
      status.textContent = text;
      const imageKey = JSON.stringify([p.id, dirty, source, images.map(a => [a.id, a.sha256])]);
      if (previews.dataset.key !== imageKey) {
        previews.dataset.key = imageKey; previews.replaceChildren();
        if (!dirty && source !== 'off') for (const asset of images) {
          const figure = document.createElement('figure'), img = document.createElement('img'), caption = document.createElement('figcaption');
          const url = safeMedia(`/media/${encodeURIComponent(p.id)}/assets/${encodeURIComponent(asset.filename)}`);
          if (url) img.src = url;
          img.alt = asset.name; img.loading = 'lazy';
          caption.textContent = `${asset.name} · ${asset.memory_source.timestamp_seconds.toFixed(1)}${(globalThis.studioEnglish?" sec":" с")}`;
          figure.append(img, caption); previews.append(figure);
        }
      }
    }
  };
  window.studioSceneMemory.update(editableScene(sceneObject()));
})();
