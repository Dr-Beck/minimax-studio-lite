/* World-space two-link pose editing. Rotations match scipy Rotation.from_euler('xyz'). */
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.studioMotionIK = api;
})(typeof window !== 'undefined' ? window : null, function () {
  'use strict';

  const add = (a, b) => a.map((value, i) => value + b[i]);
  const sub = (a, b) => a.map((value, i) => value - b[i]);
  const scale = (a, s) => a.map(value => value * s);
  const dot = (a, b) => a.reduce((sum, value, i) => sum + value * b[i], 0);
  const cross = (a, b) => [
    a[1] * b[2] - a[2] * b[1],
    a[2] * b[0] - a[0] * b[2],
    a[0] * b[1] - a[1] * b[0],
  ];
  const length = a => Math.hypot(...a);
  const unit = a => {
    const n = length(a);
    return n > 1e-10 ? scale(a, 1 / n) : null;
  };
  const perpendicular = a => unit(cross(a, Math.abs(a[0]) < .8 ? [1, 0, 0] : [0, 1, 0]));

  function rotationBetween(from, to) {
    const a = unit(from), b = unit(to);
    if (!a || !b) return [0, 0, 0, 1];
    const cosine = Math.max(-1, Math.min(1, dot(a, b)));
    if (cosine < -1 + 1e-10) return [...perpendicular(a), 0];
    const q = [...cross(a, b), 1 + cosine];
    const norm = Math.hypot(...q);
    return q.map(value => value / norm);
  }

  function rotate(q, v) {
    const xyz = q.slice(0, 3);
    const t = scale(cross(xyz, v), 2);
    return add(v, add(scale(t, q[3]), cross(xyz, t)));
  }

  function euler(q) {
    const [x, y, z, w] = q;
    const sine = Math.max(-1, Math.min(1, 2 * (w * y - z * x)));
    const ry = Math.asin(sine);
    let rx, rz;
    if (Math.abs(sine) > 1 - 1e-10) {
      rx = 2 * Math.atan2(x, w);
      rz = 0;
    } else {
      rx = Math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y));
      rz = Math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z));
    }
    return [rx, ry, rz].map(value => value * 180 / Math.PI);
  }

  function descendant(i, root, parents) {
    const seen = new Set();
    while (i >= 0 && i < parents.length && !seen.has(i)) {
      if (i === root) return true;
      seen.add(i);
      i = parents[i];
    }
    return false;
  }

  function applyEdits({names, parents, joints, edits, time, inverse = false}) {
    const p = joints.map(v => v.slice());
    const sequence = inverse ? [...edits].reverse() : edits;
    for (const edit of sequence) {
      const root = names.indexOf(edit.joint);
      const u = (time - edit.time) / edit.duration;
      if (root < 0 || !Number.isFinite(u) || Math.abs(u) > .5) continue;
      const weight = Math.cos(Math.PI * u) ** 2;
      const [x, y, z] = edit.rotation_degrees.map(v => v * weight * Math.PI / 360);
      const cx = Math.cos(x), sx = Math.sin(x), cy = Math.cos(y), sy = Math.sin(y);
      const cz = Math.cos(z), sz = Math.sin(z);
      let q = [
        sx * cy * cz - cx * sy * sz, cx * sy * cz + sx * cy * sz,
        cx * cy * sz - sx * sy * cz, cx * cy * cz + sx * sy * sz,
      ];
      if (inverse) q = [-q[0], -q[1], -q[2], q[3]];
      const pivot = p[root].slice();
      const shift = scale(edit.translation || [0, 0, 0], weight * (inverse ? -1 : 1));
      for (let i = 0; i < p.length; i++) {
        if (descendant(i, root, parents)) {
          p[i] = add(add(pivot, rotate(q, sub(p[i], pivot))), shift);
        }
      }
    }
    return p;
  }

  function chain(names, parents, effector) {
    const end = names.indexOf(effector);
    const side = /^(Left|Right)/.exec(effector)?.[1];
    if (end < 0 || !side) return null;
    const candidates = effector.endsWith('Foot')
      ? [[side + 'Leg', side + 'Shin'], [side + 'UpLeg', side + 'Leg']]
      : effector.endsWith('Hand') ? [[side + 'Arm', side + 'ForeArm']] : [];
    for (const [a, b] of candidates) {
      const first = names.indexOf(a), middle = names.indexOf(b);
      if (first >= 0 && middle >= 0 && first !== middle &&
          descendant(middle, first, parents) && descendant(end, middle, parents)) {
        return [first, middle, end];
      }
    }
    return null;
  }

  function solve({names, parents, joints, effector, target}) {
    if (!Array.isArray(target) || target.length !== 3 || !target.every(Number.isFinite)) return null;
    const rootIndex = names.indexOf(effector);
    if (rootIndex < 0) return null;
    if (effector === 'Hips') {
      const p = joints.map(v => v.slice());
      const feet = ['LeftFoot', 'RightFoot'].filter(name => chain(names, parents, name))
        .map(name => [name, p[names.indexOf(name)].slice()]);
      let lower = -Infinity, upper = Infinity;
      for (const [name, foot] of feet) {
        const [root, mid, end] = chain(names, parents, name), hip = p[root];
        const l1 = length(sub(p[mid], hip)), l2 = length(sub(p[end], p[mid]));
        const horizontal = Math.hypot(hip[0] - foot[0], hip[2] - foot[2]);
        const reach = Math.sqrt(Math.max(0, (l1 + l2 - 1e-7) ** 2 - horizontal ** 2));
        const minimum = Math.sqrt(Math.max(0, (Math.abs(l1 - l2) + 1e-7) ** 2 - horizontal ** 2));
        lower = Math.max(lower, foot[1] + minimum - hip[1]);
        upper = Math.min(upper, foot[1] + reach - hip[1]);
      }
      // Preserve the existing pose when no shared reachable interval exists.
      if (lower > upper) lower = upper = 0;
      const delta = Math.max(lower, Math.min(upper, target[1] - p[rootIndex][1]));
      const shift = [0, delta, 0];
      for (let i = 0; i < p.length; i++) if (descendant(i, rootIndex, parents)) p[i] = add(p[i], shift);
      const edits = [{joint: effector, rotation_degrees: [0, 0, 0], translation: shift}];
      for (const [name, position] of feet) {
        const result = solve({names, parents, joints: p, effector: name, target: position});
        if (result) { p.splice(0, p.length, ...result.joints); edits.push(...result.edits); }
      }
      return {joints: p, edits, target: p[rootIndex]};
    }
    if (effector === 'Head') {
      const left = names.indexOf('LeftShoulder'), right = names.indexOf('RightShoulder');
      const axis = left >= 0 && right >= 0 ? unit(sub(joints[right], joints[left])) : [1, 0, 0];
      if (!axis) return null;
      const angle = Math.max(-1.4, Math.min(1.4, (target[1] - joints[rootIndex][1]) * 3));
      const q = [...scale(axis, Math.sin(angle / 2)), Math.cos(angle / 2)];
      const p = joints.map(v => v.slice()), pivot = p[rootIndex].slice();
      for (let i = 0; i < p.length; i++) if (descendant(i, rootIndex, parents)) p[i] = add(pivot, rotate(q, sub(p[i], pivot)));
      return {joints: p, edits: [{joint: effector, rotation_degrees: euler(q)}], target};
    }
    const side = /^(Left|Right)/.exec(effector)?.[1];
    if (side && (effector.endsWith('ForeArm') || effector.endsWith('Shin') || effector.endsWith('Leg'))) {
      const endName = side + (effector.endsWith('ForeArm') ? 'Hand' : 'Foot');
      const indices = chain(names, parents, endName);
      if (!indices || indices[1] !== rootIndex) return null;
      const [root, mid, end] = indices;
      const p = joints.map(v => v.slice()), a = p[root].slice(), b = p[mid].slice(), c = p[end].slice();
      const direction = unit(sub(target, a));
      if (!direction || length(sub(b, a)) < 1e-8 || length(sub(c, b)) < 1e-8) return null;
      const knee = add(a, scale(direction, length(sub(b, a))));
      const q1 = rotationBetween(sub(b, a), sub(knee, a));
      for (let i = 0; i < p.length; i++) if (descendant(i, root, parents)) p[i] = add(a, rotate(q1, sub(p[i], a)));
      const q2 = rotationBetween(sub(p[end], p[mid]), sub(c, p[mid]));
      const pivot = p[mid].slice();
      for (let i = 0; i < p.length; i++) if (descendant(i, mid, parents)) p[i] = add(pivot, rotate(q2, sub(p[i], pivot)));
      return {joints: p, edits: [{joint: names[root], rotation_degrees: euler(q1)},
        {joint: names[mid], rotation_degrees: euler(q2)}], target: p[mid]};
    }
    const indices = chain(names, parents, effector);
    if (!indices || !Array.isArray(target) || target.length !== 3 || !target.every(Number.isFinite)) return null;
    const [root, mid, end] = indices;
    const p = joints.map(v => v.slice()), a = p[root], b = p[mid], c = p[end];
    const l1 = length(sub(b, a)), l2 = length(sub(c, b));
    if (l1 < 1e-8 || l2 < 1e-8) return null;
    const direction = unit(sub(target, a)) || unit(sub(c, a)) || unit(sub(b, a));
    const distance = Math.max(Math.abs(l1 - l2) + 1e-8,
      Math.min(l1 + l2 - 1e-8, length(sub(target, a))));
    const endTarget = add(a, scale(direction, distance));

    // Keep the current bend direction, even when the target direction changes.
    let bend = unit(sub(sub(b, a), scale(direction, dot(sub(b, a), direction))));
    if (!bend) {
      const oldNormal = unit(cross(sub(b, a), sub(c, b)));
      bend = oldNormal && unit(cross(oldNormal, direction));
    }
    if (!bend) bend = perpendicular(direction);
    const along = (l1 * l1 - l2 * l2 + distance * distance) / (2 * distance);
    const height = Math.sqrt(Math.max(0, l1 * l1 - along * along));
    const knee = add(a, add(scale(direction, along), scale(bend, height)));
    const q1 = rotationBetween(sub(b, a), sub(knee, a));
    for (let i = 0; i < p.length; i++) {
      if (descendant(i, root, parents)) p[i] = add(a, rotate(q1, sub(p[i], a)));
    }
    const q2 = rotationBetween(sub(p[end], p[mid]), sub(endTarget, p[mid]));
    const pivot = p[mid].slice();
    for (let i = 0; i < p.length; i++) {
      if (descendant(i, mid, parents)) p[i] = add(pivot, rotate(q2, sub(p[i], pivot)));
    }
    return {
      joints: p,
      edits: [{joint: names[root], rotation_degrees: euler(q1)},
        {joint: names[mid], rotation_degrees: euler(q2)}],
      target: endTarget,
    };
  }

  function screenToWorldOnPlane({x, y, width, height, camera, anchor}) {
    const forward = unit(sub(camera.target, camera.eye));
    if (!forward) return null;
    const right = unit(cross(forward, Math.abs(forward[1]) > .995 ? [0, 0, 1] : [0, 1, 0]));
    const up = cross(right, forward);
    const focal = height / (2 * Math.tan(19 * Math.PI / 180));
    const depth = dot(sub(anchor, camera.eye), forward);
    if (depth <= .03 || !width || !height) return null;
    return add(camera.eye, add(scale(forward, depth), add(
      scale(right, (x - width / 2) * depth / focal),
      scale(up, (height / 2 - y) * depth / focal))));
  }

  return {solve, screenToWorldOnPlane, applyEdits};
});
