'use strict';
// The gallery lists existing results without opening every video stream.
let dialog, list, player, viewer, status, openVideo, folderButton, loading = false;
const typeNames = {take: (globalThis.studioEnglish ? "Take" : "Дубль"), clip: (globalThis.studioEnglish ? "Video edit" : "Правка видео"), film: (globalThis.studioEnglish ? "Film" : "Фильм"), processed: (globalThis.studioEnglish ? "Processed video" : "Обработанное видео"), seam: (globalThis.studioEnglish ? "Transition variant" : "Вариант перехода"), legacy: (globalThis.studioEnglish ? "Video" : "Видео")};
function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}
function mediaURL(value) {
  if (typeof value !== 'string') return '';
  try {
    const url = new URL(value, location.origin);
    if (url.origin !== location.origin || !(/^\/media\/[\w-]+\/(?:takes\/[\w-]+\/(?:video|full-video|composite)\.mp4|exports\/[\w-]+\.mp4)$/.test(url.pathname) || /^\/api\/results\/legacy\/[\w-]+$/.test(url.pathname))) return '';
    return url.pathname + url.search;
  } catch { return ''; }
}
function dateLabel(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleString(globalThis.studioEnglish ? 'en-US' : 'ru-RU', {day:'2-digit', month:'short', year:'numeric', hour:'2-digit', minute:'2-digit'});
}
function makeDialog() {
  dialog = element('dialog', '', 'results-gallery');
  dialog.setAttribute('aria-labelledby', 'results-gallery-title');
  dialog.innerHTML = ("<div class=\"results-gallery-head\"><h2 id=\"results-gallery-title\">" + (globalThis.studioEnglish ? "My videos" : "Мои видео") + "</h2><button type=\"button\" data-close aria-label=\"" + (globalThis.studioEnglish ? "Close" : "Закрыть") + "\">×</button></div><p data-status role=\"status\"></p><div class=\"results-gallery-body\"><div data-list class=\"results-gallery-list\" aria-label=\"" + (globalThis.studioEnglish ? "Finished videos" : "Готовые видео") + "\"></div><section data-viewer class=\"results-gallery-viewer\" hidden><h3 data-title></h3><video controls playsinline preload=\"none\"></video><a data-open target=\"_blank\" rel=\"noopener\">" + (globalThis.studioEnglish ? "Open video ↗" : "Открыть видео ↗") + "</a></section></div><div class=\"results-gallery-actions\"><button type=\"button\" data-folder>" + (globalThis.studioEnglish ? "Open video folder" : "Открыть папку с видео") + "</button></div>");
  document.body.append(dialog);
  list = dialog.querySelector('[data-list]');
  player = dialog.querySelector('video');
  viewer = dialog.querySelector('[data-viewer]');
  status = dialog.querySelector('[data-status]');
  openVideo = dialog.querySelector('[data-open]');
  folderButton = dialog.querySelector('[data-folder]');
  dialog.querySelector('[data-close]').onclick = () => dialog.close();
  dialog.addEventListener('close', () => {
    player.pause();player.removeAttribute('src');player.load();viewer.hidden = true;
  });
  folderButton.onclick = async () => {
    if (folderButton.disabled) return;
    folderButton.disabled = true;
    try {
      const response = await fetch('/api/results/open', {method:'POST', headers:{'Content-Type':'application/json'}, body:'{}', signal:AbortSignal.timeout(30000)});
      const value = await response.json();
      if (!response.ok) throw Error(value.error || (globalThis.studioEnglish ? "Could not open folder." : "Не удалось открыть папку."));
      status.textContent = (globalThis.studioEnglish ? "Video folder opened." : "Папка с видео открыта.");
    } catch (error) { status.textContent = error.name === 'TimeoutError' ? (globalThis.studioEnglish ? "Opening the folder timed out. Try again." : "Папка не открылась вовремя. Попробуйте ещё раз.") : error.message; }
    finally { folderButton.disabled = false; }
  };
  const style = document.createElement('style');
  style.textContent = `
.results-gallery{width:min(940px,calc(100vw - 32px));max-height:min(86vh,900px);box-sizing:border-box;overflow:auto;border:1px solid var(--line);border-radius:14px;background:var(--panel);color:var(--ink);padding:20px}
.results-gallery::backdrop{background:#000a}.results-gallery-head{display:flex;justify-content:space-between;align-items:center;gap:12px}.results-gallery-head h2{margin:0}.results-gallery-head button{width:auto;flex:none}.results-gallery [data-status]{margin:.6rem 0;color:var(--muted)}
.results-gallery-body{display:grid;grid-template-columns:minmax(210px, .8fr) minmax(0,1.2fr);gap:16px;align-items:start}.results-gallery-list{display:grid;gap:6px;max-height:55vh;overflow:auto}.results-gallery-list button{width:100%;text-align:left;min-width:0;padding:10px;border:1px solid var(--line);border-radius:8px;background:var(--surface);color:var(--ink)}.results-gallery-list button[aria-pressed=true]{border-color:var(--accent);background:var(--panel)}.results-gallery-list strong,.results-gallery-list small{display:block;overflow-wrap:anywhere}.results-gallery-list small{margin-top:4px;color:var(--muted)}
.results-gallery-viewer{min-width:0}.results-gallery-viewer h3{margin:0 0 8px;overflow-wrap:anywhere}.results-gallery-viewer video{display:block;width:100%;height:auto;aspect-ratio:auto;max-height:48vh;object-fit:contain;background:#111}.results-gallery-viewer a{display:inline-block;margin-top:8px}.results-gallery-actions{margin-top:14px}.results-gallery-actions button{width:auto}
@media(max-width:700px){.results-gallery{padding:14px;max-height:90vh}.results-gallery-body{grid-template-columns:minmax(0,1fr)}.results-gallery-list{max-height:34vh}.results-gallery-viewer video{max-height:38vh}}
`;
  document.head.append(style);
}
function showVideo(item, button) {
  const url = mediaURL(item.url);
  if (!url) { status.textContent = (globalThis.studioEnglish ? "Video unavailable. Refresh the list or open the folder." : "Видео недоступно. Обновите список или откройте папку.");return; }
  list.querySelectorAll('button').forEach(row => row.setAttribute('aria-pressed', String(row === button)));
  viewer.querySelector('[data-title]').textContent = item.project_title || item.title || (globalThis.studioEnglish ? "Video" : "Видео");
  openVideo.href = mediaURL(item.download_url) || url;
  player.src = url;
  player.preload = 'metadata';
  viewer.hidden = false;
  status.textContent = '';
  if (innerWidth <= 700) viewer.scrollIntoView({block:'nearest'});
}
export async function openResultsGallery() {
  if (!dialog) makeDialog();
  if (!dialog.open) dialog.showModal();
  if (loading) return;
  loading = true;list.replaceChildren();viewer.hidden = true;player.pause();player.removeAttribute('src');player.load();
  status.textContent = (globalThis.studioEnglish ? "Loading videos…" : "Загружаем видео…");
  try {
    const response = await fetch('/api/results/videos', {cache:'no-store', signal:AbortSignal.timeout(30000)});
    let result;try{result=await response.json();}catch{throw Error((globalThis.studioEnglish ? "Could not read the video list. Try again." : "Не удалось прочитать список видео. Попробуйте ещё раз."));}
    if (!response.ok) throw Error(result.error || (globalThis.studioEnglish ? "Could not load video." : "Не удалось загрузить видео."));
    const videos = Array.isArray(result.videos) ? result.videos : [];
    if (!videos.length) { status.textContent = (globalThis.studioEnglish ? "No finished videos yet." : "Готовых видео пока нет.");return; }
    videos.sort((a,b) => (Date.parse(b.created_at) || 0) - (Date.parse(a.created_at) || 0));
    for (const item of videos) {
      const row = element('button');row.type = 'button';row.setAttribute('aria-pressed','false');
      row.append(element('strong', item.project_title || item.title || (globalThis.studioEnglish ? "Video" : "Видео")), element('small', [typeNames[item.kind] || (globalThis.studioEnglish ? "Video" : "Видео"), dateLabel(item.created_at)].filter(Boolean).join(' · ')));
      row.onclick = () => showVideo(item, row);list.append(row);
    }
    status.textContent = (globalThis.studioEnglish ? "Choose a video to watch." : "Выберите видео для просмотра.");
  } catch (error) { status.textContent = error.name === 'TimeoutError' ? (globalThis.studioEnglish ? "Loading the list timed out. Close this window and try again." : "Список не загрузился вовремя. Закройте окно и попробуйте снова.") : error.message; }
  finally { loading = false; }
}
