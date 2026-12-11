'use strict';
(() => {
  const button = document.createElement('button');
  button.type = 'button'; button.id = 'open-studio-motion';
  button.textContent = (globalThis.studioEnglish?"Open in Kimodo →":"Открыть в Kimodo →"); button.setAttribute('aria-label', (globalThis.studioEnglish?"Open this scene in Kimodo":"Открыть эту сцену в Kimodo"));
  button.onclick = () => mutation(async () => {
    if (!state.selected || !sceneObject()) return;
    const url = new URL('/motion.html', location.origin);
    url.searchParams.set('from', 'scene');
    url.searchParams.set('project_id', state.selected);
    url.searchParams.set('scene_index', String(state.scene));
    url.searchParams.set('scene_id', sceneObject().id);
    if (state.take) url.searchParams.set('take_id', state.take);
    url.searchParams.set('project_revision', String(state.project.revision));
    location.href = url.href;
  });
  $('scene-form').before(button);
})();
