'use strict';
const STORY_FPS = 30;
const STORY_MIN = .2;
const STORY_MAX = 10;

function storyBoundaryRange(actions, index) {
  const left = actions[index];
  const right = actions[index + 1];
  if (!left || !right) return null;
  const lo = Math.ceil(Math.max(left.start + STORY_MIN, right.end - STORY_MAX) * STORY_FPS - 1e-6);
  const hi = Math.floor(Math.min(right.end - STORY_MIN, left.start + STORY_MAX) * STORY_FPS + 1e-6);
  return {lo, hi};
}

function adjustStoryBoundary(actions, index, time) {
  const copy = actions.map(action => ({...action}));
  const range = storyBoundaryRange(copy, index);
  if (!range || range.lo > range.hi || !Number.isFinite(time)) return copy;
  const frame = Math.max(range.lo, Math.min(range.hi, Math.round(time * STORY_FPS)));
  copy[index].end = frame / STORY_FPS;
  copy[index + 1].start = frame / STORY_FPS;
  return copy;
}

function createStoryTimeline(root, detail, {onChange, onSeek, onPlay = () => {}}) {
  let actions = [], selected = 0, currentTime = null;
  let segments = [], rows = [], handles = [], selectedTitle = null, boundaryInput = null;
  const clock = value => Number(value).toFixed(2);
  const same = (left, right) => JSON.stringify(left) === JSON.stringify(right);
  const describe = (action, index) =>
    `${(globalThis.studioEnglish?"Action ":"Действие ")}${index + 1}, ${clock(action.start)}–${clock(action.end)}${(globalThis.studioEnglish?" s: ":" с: ")}${action.description}`;

  function boundaryState(index) {
    const range = storyBoundaryRange(actions, index);
    const value = actions[index].end;
    const impossible = range.lo > range.hi;
    const fixed = !impossible && range.lo === range.hi && Math.abs(value - range.lo / STORY_FPS) < 1e-6;
    const needsRepair = !impossible && (value < range.lo / STORY_FPS - 1e-6 || value > range.hi / STORY_FPS + 1e-6);
    const reason = impossible
      ? (globalThis.studioEnglish?"Cannot adjust the boundary: adjacent actions together are outside the 0.4–20 second range. Edit the plan.":"Границу нельзя согласовать: соседние действия вместе выходят за диапазон 0,4–20 секунд. Измените план.")
      : fixed ? (globalThis.studioEnglish?"The boundary cannot move: each adjacent action must last 0.2–10 seconds.":"Граница неподвижна: соседние действия должны длиться от 0,2 до 10 секунд.")
      : needsRepair ? (globalThis.studioEnglish?"The old boundary is outside the allowed range. Move it to correct the duration.":"Старая граница вне допустимого диапазона. Передвиньте её, чтобы исправить длительность.") : '';
    return {range, value, impossible, fixed, needsRepair, reason};
  }

  function updateCurrent() {
    actions.forEach((action, index) => {
      const last = index === actions.length - 1;
      const active = currentTime !== null && currentTime >= action.start &&
        (currentTime < action.end || (last && currentTime <= action.end));
      for (const node of [segments[index], rows[index]]) {
        if (!node) continue;
        node.classList.toggle('is-current', active);
        if (active) node.setAttribute('aria-current', 'true');
        else node.removeAttribute('aria-current');
      }
    });
  }

  function updateBoundary(handle, index) {
    const state = boundaryState(index);
    // Old tracks can have an impossible interval. Expose a valid, fixed ARIA
    // range while reporting the actual saved time instead of changing it.
    const minimum = state.impossible ? state.value : state.range.lo / STORY_FPS;
    const maximum = state.impossible ? state.value : state.range.hi / STORY_FPS;
    const ariaValue = Math.max(minimum, Math.min(maximum, state.value));
    handle.setAttribute('aria-valuemin', String(minimum));
    handle.setAttribute('aria-valuemax', String(maximum));
    handle.setAttribute('aria-valuenow', String(ariaValue));
    handle.setAttribute('aria-valuetext', `${clock(state.value)}${(globalThis.studioEnglish?" s":" с")}${state.reason ? '. ' + state.reason : ''}`);
    handle.setAttribute('aria-disabled', String(state.fixed || state.impossible));
    if (state.needsRepair || state.impossible) handle.setAttribute('aria-invalid', 'true');
    else handle.removeAttribute('aria-invalid');
    handle.title = state.reason;
  }

  function updateViews() {
    const duration = actions.at(-1)?.end || 1;
    actions.forEach((action, index) => {
      const segment = segments[index], row = rows[index];
      if (segment) {
        segment.style.width = ((action.end - action.start) / duration * 100) + '%';
        segment.setAttribute('aria-label', describe(action, index));
        segment.querySelector('.story-segment-caption').textContent = action.description;
      }
      if (row) {
        row.textContent = `${index + 1} · ${clock(action.start)}–${clock(action.end)}${(globalThis.studioEnglish?" s · ":" с · ")}${action.description}`;
        row.setAttribute('aria-label', describe(action, index));
      }
      if (handles[index]) updateBoundary(handles[index], index);
    });
    const action = actions[selected];
    if (selectedTitle) selectedTitle.textContent = `${(globalThis.studioEnglish?"Action ":"Действие ")}${selected + 1} · ${clock(action.start)}–${clock(action.end)}${(globalThis.studioEnglish?" s":" с")}`;
    if (boundaryInput) {
      const state = boundaryState(selected);
      boundaryInput.min = String(state.impossible ? state.value : state.range.lo / STORY_FPS);
      boundaryInput.max = String(state.impossible ? state.value : state.range.hi / STORY_FPS);
      boundaryInput.readOnly = state.fixed || state.impossible;
      if (document.activeElement !== boundaryInput) boundaryInput.value = state.value;
      boundaryInput.title = state.reason;
      if (state.reason) boundaryInput.setAttribute('aria-description', state.reason);
      else boundaryInput.removeAttribute('aria-description');
    }
    updateCurrent();
  }

  function addBoundary(rail, index) {
    const handle = document.createElement('span');
    handle.className = 'story-boundary';
    handle.tabIndex = 0;
    handle.setAttribute('role', 'slider');
    handle.setAttribute('aria-label', `${(globalThis.studioEnglish?"Action boundary ":"Граница действий ")}${index + 1}${(globalThis.studioEnglish?" and ":" и ")}${index + 2}${(globalThis.studioEnglish?", seconds":", секунды")}`);
    let before = null;
    handle.onpointerdown = event => {
      const state = boundaryState(index);
      if (state.fixed || state.impossible) return;
      event.preventDefault();
      before = actions.map(action => ({...action}));
      handle.setPointerCapture(event.pointerId);
    };
    handle.onpointermove = event => {
      if (!before || !handle.hasPointerCapture(event.pointerId)) return;
      const box = rail.getBoundingClientRect();
      if (!box.width) return;
      const time = (event.clientX - box.left) / box.width * (actions.at(-1).end || 1);
      actions = adjustStoryBoundary(actions, index, time);
      updateViews();
    };
    handle.onpointerup = () => {
      if (!before) return;
      const changed = !same(actions, before);
      before = null;
      if (changed) onChange(actions);
      draw('boundary', index);
    };
    handle.onpointercancel = () => {
      if (!before) return;
      actions = before;
      before = null;
      draw('boundary', index);
    };
    handle.onkeydown = event => {
      if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
      event.preventDefault();
      const state = boundaryState(index);
      if (state.fixed || state.impossible) return;
      const offset = (event.key === 'ArrowLeft' ? -1 : 1) / STORY_FPS;
      const next = adjustStoryBoundary(actions, index, actions[index].end + offset);
      if (same(next, actions)) return;
      actions = next;
      onChange(actions);
      draw('boundary', index);
    };
    handles.push(handle);
    rail.append(handle);
  }

  function draw(focusKind = null, focusIndex = selected) {
    root.replaceChildren();
    detail.replaceChildren();
    segments = []; rows = []; handles = [];
    selectedTitle = null; boundaryInput = null;
    if (!actions.length) return;

    const rail = document.createElement('div');
    rail.className = 'story-rail';
    actions.forEach((action, index) => {
      const button = document.createElement('button');
      const number = document.createElement('span');
      const caption = document.createElement('span');
      button.type = 'button'; button.className = 'story-segment';
      number.className = 'story-segment-number'; number.textContent = String(index + 1);
      caption.className = 'story-segment-caption'; caption.textContent = action.description;
      button.append(number, caption);
      button.setAttribute('aria-pressed', String(index === selected));
      button.onclick = () => { selected = index; onSeek(actions[index].start); draw('segment', index); };
      segments.push(button); rail.append(button);
      if (index < actions.length - 1) addBoundary(rail, index);
    });
    root.append(rail);

    const list = document.createElement('div');
    list.className = 'story-action-list';
    actions.forEach((action, index) => {
      const button = document.createElement('button');
      button.type = 'button'; button.className = 'story-action-row';
      button.setAttribute('aria-pressed', String(index === selected));
      button.onclick = () => { selected = index; onSeek(actions[index].start); draw('row', index); };
      rows.push(button); list.append(button);
    });
    root.append(list);

    selectedTitle = document.createElement('strong');
    detail.append(selectedTitle);
    const preview = document.createElement('button');
    preview.type = 'button'; preview.textContent = (globalThis.studioEnglish?"View action":"Посмотреть действие");
    preview.onclick = () => onPlay(actions[selected].start, actions[selected].end);
    detail.append(preview);

    const label = document.createElement('label');
    label.textContent = (globalThis.studioEnglish?"What happens":"Что происходит");
    const text = document.createElement('textarea');
    text.rows = 2; text.value = actions[selected].description;
    text.oninput = () => {
      if (actions[selected].description === text.value) return;
      actions[selected].description = text.value;
      updateViews();
      onChange(actions);
    };
    label.append(text); detail.append(label);

    if (selected < actions.length - 1) {
      const wrap = document.createElement('label');
      wrap.textContent = (globalThis.studioEnglish?"Boundary with next action, s":"Граница со следующим действием, с");
      boundaryInput = document.createElement('input');
      boundaryInput.type = 'number'; boundaryInput.step = String(1 / STORY_FPS);
      boundaryInput.value = actions[selected].end;
      boundaryInput.onchange = () => {
        const value = boundaryInput.valueAsNumber;
        if (!Number.isFinite(value)) { boundaryInput.value = actions[selected].end; return; }
        const next = adjustStoryBoundary(actions, selected, value);
        if (!same(next, actions)) { actions = next; onChange(actions); }
        boundaryInput.value = actions[selected].end;
        // Do not replace the focused input: a change event can occur during Tab.
        updateViews();
      };
      wrap.append(boundaryInput); detail.append(wrap);
    }
    updateViews();
    if (focusKind === 'segment') segments[focusIndex]?.focus();
    else if (focusKind === 'row') rows[focusIndex]?.focus();
    else if (focusKind === 'boundary') handles[focusIndex]?.focus();
  }

  return {
    set(value) {
      actions = (value || []).map(action => ({...action}));
      selected = Math.max(0, Math.min(selected, actions.length - 1));
      draw();
    },
    get() { return actions.map(action => ({...action})); },
    setTime(seconds) { currentTime = Number.isFinite(seconds) ? seconds : null; updateCurrent(); }
  };
}
