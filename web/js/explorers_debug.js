// F10 "Full NPC Debug", explorers v2: for someone on an expedition, what the server's expedition reports
// (sim/explorers.py debug_view) drawn in the same style as the path debug - the planned route ahead as a dashed
// line, the goal as a beacon, the camp as a ring round the fire, what they found lately as markers, and the trail
// field's cells around them as squares on the ground.  debug.js creates, updates and disposes these per NPC.
import * as THREE from 'three';

const VIOLET = 0xc78cff, GOLD = 0xffd75e, TEAL = 0x5ee6c8, ORANGE = 0xff9a3c, ROSE = 0xff6fa8;
const FIND_COLOR = { site: GOLD, town: TEAL, hidden_town: VIOLET, resource: ORANGE };

function lineMat(color, opacity = 0.85, dashed = false) {
  const m = dashed
    ? new THREE.LineDashedMaterial({ color, dashSize: 0.9, gapSize: 0.6, transparent: true, opacity, depthWrite: false })
    : new THREE.LineBasicMaterial({ color, transparent: true, opacity, depthWrite: false });
  return m;
}

function keep(o) {
  o.renderOrder = 21;
  o.userData.keepInShots = true;          // tools/shots.mjs leaves these in pictures taken with the overlay on
  o.frustumCulled = false;
  return o;
}

export function makeExplorerParts(group) {
  const parts = {
    route: keep(new THREE.Line(new THREE.BufferGeometry(), lineMat(VIOLET, 0.9, true))),
    goal: keep(new THREE.LineSegments(new THREE.BufferGeometry(), lineMat(GOLD, 0.95))),
    camp: keep(new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(Array.from({ length: 40 }, (_, i) =>
      new THREE.Vector3(Math.cos(i / 40 * Math.PI * 2), 0, Math.sin(i / 40 * Math.PI * 2)))), lineMat(ROSE, 0.9))),
    finds: keep(new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.95, depthWrite: false }))),
    trail: keep(new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ vertexColors: true, transparent: true, opacity: 0.7, depthWrite: false }))),
    key: '',
  };
  for (const k of ['route', 'goal', 'camp', 'finds', 'trail']) group.add(parts[k]);
  return parts;
}

export function disposeExplorerParts(parts, group) {
  for (const k of ['route', 'goal', 'camp', 'finds', 'trail']) {
    const o = parts[k];
    if (!o) continue;
    group.remove(o);
    o.geometry.dispose();
    o.material.dispose();
  }
}

function ground(world, x, z, fallback) {
  const hgt = world && world.loadedAt(Math.floor(x), Math.floor(z)) ? world.rainHeight(Math.floor(x), Math.floor(z)) : 0;
  return hgt > 0 && Math.abs(hgt - fallback) < 24 ? hgt : fallback;
}

// d: the NPC's "dbg" record (xs state, xr route, xg goal, xc camp, xd finds, xt trail cells); pos: the NPC's position.
// Geometry is rebuilt only when what it shows changes (and now and then, as the ground under it loads); the pulsing
// and bobbing are done by moving and scaling the objects.
const PARTS = ['route', 'goal', 'camp', 'finds', 'trail'];

export function updateExplorerParts(parts, d, t, pos, world) {
  const on = !!d.xs;
  for (const k of PARTS) parts[k].visible = on;
  if (!on) return;
  parts.frame = (parts.frame || 0) + 1;
  const refresh = parts.frame % 90 === 1;
  // the route ahead, from where they stand (a dashed line flowing toward the goal, like the path debug)
  if (d.xr && d.xr.length) {
    const key = d.xr.length + ':' + d.xr[0].join(',') + ':' + d.xr[d.xr.length - 1].join(',');
    if (parts.key !== key || refresh) {
      parts.key = key;
      const pts = [new THREE.Vector3(pos[0], pos[1] + 0.35, pos[2])];
      for (const p of d.xr) pts.push(new THREE.Vector3(p[0], ground(world, p[0], p[2], p[1]) + 0.35, p[2]));
      parts.route.geometry.dispose();
      parts.route.geometry = new THREE.BufferGeometry().setFromPoints(pts);
      parts.route.computeLineDistances();
    }
    parts.route.material.dashOffset = -t * 3;
    parts.route.visible = true;
  } else parts.route.visible = false;
  // the goal: a beacon of light over it, with a cross at its foot that pulses
  if (d.xg) {
    const [x, y, z] = d.xg;
    const gkey = x + ',' + z;
    if (parts.gkey !== gkey || refresh) {
      parts.gkey = gkey;
      parts.gy = ground(world, x, z, y);
      if (!parts.goal.geometry.attributes.position) {
        parts.goal.geometry.dispose();
        parts.goal.geometry = new THREE.BufferGeometry().setFromPoints([
          new THREE.Vector3(0, 0, 0), new THREE.Vector3(0, 48, 0),
          new THREE.Vector3(-1, 0.3, 0), new THREE.Vector3(1, 0.3, 0),
          new THREE.Vector3(0, 0.3, -1), new THREE.Vector3(0, 0.3, 1)]);
      }
    }
    const k = 2.5 + Math.sin(t * 3) * 0.4;
    parts.goal.position.set(x, parts.gy, z);
    parts.goal.scale.set(k, 1, k);           // (the beacon stands on the axis: only the cross grows and shrinks)
  } else parts.goal.visible = false;
  // the camp: a ring round the fire
  if (d.xc) {
    parts.camp.visible = true;
    parts.camp.position.set(d.xc[0] + 0.5, d.xc[1] + 0.08, d.xc[2] + 0.5);
    const r = 3.2 + Math.sin(t * 2.5) * 0.25;
    parts.camp.scale.set(r, 1, r);
  } else parts.camp.visible = false;
  // what they found lately: a diamond over each find on a stalk (gold: an old site, teal: a town, violet: a hidden
  // town, orange: a resource region); dim until the town has heard of it
  const col = new THREE.Color();
  const fkey = JSON.stringify(d.xd || []);
  if (parts.fkey !== fkey || refresh) {
    parts.fkey = fkey;
    const fp = [], fc = [];
    for (const f of d.xd || []) {
      const [x, y, z, , kind, reported] = f;
      const gy = ground(world, x, z, y);
      const top = gy + 10;
      col.setHex(FIND_COLOR[kind] || GOLD);
      if (!reported) col.multiplyScalar(0.55);
      const s = 1.4;
      const v = [[x, gy, z], [x, top - s, z], [x, top + s, z], [x + s, top, z], [x + s, top, z], [x, top - s, z], [x, top - s, z], [x - s, top, z],
        [x - s, top, z], [x, top + s, z], [x, top + s, z], [x + s, top, z]];
      for (const p of v) { fp.push(new THREE.Vector3(p[0], p[1], p[2])); fc.push(col.r, col.g, col.b); }
    }
    parts.finds.geometry.dispose();
    parts.finds.geometry = new THREE.BufferGeometry().setFromPoints(fp);
    parts.finds.geometry.setAttribute('color', new THREE.Float32BufferAttribute(fc, 3));
  }
  parts.finds.position.y = Math.sin(t * 2) * 0.5;
  // the trail field: a square per 16-block cell, brighter where it is stronger
  const tkey = JSON.stringify(d.xt || []);
  if (parts.tkey !== tkey || refresh) {
    parts.tkey = tkey;
    const tp = [], tc = [];
    for (const c of d.xt || []) {
      const [cx, cz, s] = c;
      const y = ground(world, cx, cz, pos[1]) + 0.15;
      const h = 7.5;
      col.setHex(TEAL).multiplyScalar(0.35 + Math.min(1, s) * 0.65);
      const sq = [[cx - h, cz - h], [cx + h, cz - h], [cx + h, cz - h], [cx + h, cz + h], [cx + h, cz + h], [cx - h, cz + h], [cx - h, cz + h], [cx - h, cz - h]];
      for (const q of sq) { tp.push(new THREE.Vector3(q[0], y, q[1])); tc.push(col.r, col.g, col.b); }
    }
    parts.trail.geometry.dispose();
    parts.trail.geometry = new THREE.BufferGeometry().setFromPoints(tp);
    parts.trail.geometry.setAttribute('color', new THREE.Float32BufferAttribute(tc, 3));
  }
}

// the extra line of the floating readout for someone on an expedition (or an explorer at home)
export function explorerLabel(d) {
  if (!d.xs) return null;
  if (d.xs === 'home') return 'EXPLORER  at home';
  const g = d.xg ? d.xg[3] : '';
  const sup = d.xu ? `  packs ${d.xu.ration || 0}r ${d.xu.water_flask || 0}w ${d.xu.bedroll || 0}b` : '';
  const found = (d.xd || []).length ? `  found ${(d.xd || []).map((f) => f[3]).slice(-2).join(', ')}` : '';
  return `${(d.xk || 'expedition').toUpperCase()} ${d.xs.toUpperCase()} -> ${g}${d.xl === 'leader' ? '  (leads ' + (d.xn || 1) + ')' : ''}${d.xp ? '  PHONE' : ''}${sup}${found}`;
}
