'use strict';
// Load the bundled example only when the viewer opens it.
(() => {
  const $ = id => document.getElementById(id);
  const section = $('motion-demo');
  if (!section) return;
  const comparison = createMotionComparison({
    reference: $('demo-motion'), take: $('demo-result'), play: $('demo-play'),
    pause: $('demo-pause'), seek: $('demo-seek'), time: $('demo-time'),
    status: $('demo-status'), section, unavailable: $('demo-unavailable')
  });
  let loaded = false;
  section.addEventListener('toggle', () => {
    if (!section.open) { comparison.stop(); return; }
    if (!section.open || loaded) return;
    loaded = true;
    comparison.setTake({
      motion_reference_url: '/api/demo/kimodo-motion.mp4',
      video_url: '/api/demo/kimodo-result.mp4'
    });
  });
  $('demo-create').onclick = async () => {
    const button = $('demo-create'), status = $('demo-status');
    if (button.disabled) return;
    button.disabled = true;
    status.textContent = (globalThis.studioEnglish?"Creating a copy of the example…":"Создаём копию примера…");
    try {
      const response = await fetch('/api/motion/create', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({example: 'kimodo'})
      });
      const result = await response.json();
      if (!response.ok) throw Error(result.error || (globalThis.studioEnglish?"Could not create a copy":"Не удалось создать копию"));
      const url = new URL('/motion.html', location.origin);
      url.searchParams.set('project_id', result.project_id);
      url.searchParams.set('scene_index', String(result.scene_index));
      url.searchParams.set('from', 'hub');
      location.href = url.href;
    } catch (error) {
      status.textContent = (globalThis.studioEnglish?"Could not create a copy: ":"Не удалось создать копию: ") + (globalThis.studioMessage?.(error.message)??error.message);
      button.disabled = false;
    }
  };
})();
