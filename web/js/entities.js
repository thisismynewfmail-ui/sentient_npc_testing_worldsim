// Entities: NPCs, creatures and dropped items from server snapshots (10 Hz), interpolated,
// with models, per-position lighting, name tags and speech bubbles.
import * as THREE from 'three';
import { HumanModel, CreatureModel, makeItemMesh } from './models.js';
import { h, clamp, lerp, lerpAngle } from './util.js';
import { topHeight } from './shapes.js';

// Snapshots carry the server tick; positions are interpolated on the server's clock (not on packet
// arrival times, which bunch up when the network or the browser hiccups). A render clock runs a
// little behind the newest server time and speeds up or slows down gently to keep that margin.
const TICK = 0.05;      // server tick length (s)
const DELAY_MIN = 0.12; // render at least this far behind the newest server time (jitter buffer);
const DELAY_MAX = 0.4;  // the buffer grows with the measured delivery jitter, up to this
const EXTRAP = 0.12;    // an entity may be drawn at most this far past its newest snapshot
const KEEP = 10;        // snapshots kept per entity

export class Entities {
  constructor(game) {
    this.game = game;
    this.map = new Map();
    this.group = new THREE.Group();
    this.group.name = 'entities';
    this.apps = new Map();       // npc id -> appearance
    this.appKeys = new Map();    // npc id -> that appearance as text (to tell a real change from a repeat)
    this.appVersion = new Map();
    this.pendingApp = new Set();
    this.appAsked = new Map();   // npc id -> when we last asked the server for their look (seconds)
    this.lastAppReq = 0;
    this.labels = null;
    this.serverTime = 0;
    this.clockOff = undefined;   // local time - server time, from the fastest recent deliveries
    this.offs = [];              // recent (local - server) offsets
    this.lastST = undefined;     // newest server time heard of
    this.rt = undefined;         // render clock (server time)
    this.speech = new Map();     // id -> {text, until}
  }

  init(scene) {
    scene.add(this.group);
    this.labels = h('div', { id: 'labels', style: { position: 'fixed', inset: '0', pointerEvents: 'none' } });
    document.getElementById('ui').appendChild(this.labels);
  }

  clear() {
    for (const e of this.map.values()) this._remove(e);
    this.map.clear();
    this._resetClock();
    // a new world: people's ids repeat from world to world ("n12" is someone else there) - forget every look,
    // every question still open and every word said
    this.apps.clear(); this.appKeys.clear(); this.appVersion.clear();
    this.pendingApp.clear(); this.appAsked.clear();
    this.speech.clear();
  }

  _resetClock() { this.clockOff = undefined; this.offs = []; this.lastST = undefined; this.rt = undefined; this.delay = undefined; }

  // server clock bookkeeping for one snapshot packet; returns its server time
  _clock(m, now) {
    const st = (m.tick ?? 0) * TICK;
    if (this.lastST !== undefined && st < this.lastST - 1) {   // a new world or a restarted server
      this._resetClock();
      for (const e of this.map.values()) e.snaps.length = 0;
    }
    if (this.lastST === undefined || st > this.lastST) this.lastST = st;
    // offset of this delivery; the smallest recent one is the best guess of the true clock offset
    this.offs.push(now - st);
    if (this.offs.length > 30) this.offs.shift();
    const lo = Math.min(...this.offs);
    if (this.clockOff === undefined) this.clockOff = lo;
    else this.clockOff += (lo - this.clockOff) * (lo < this.clockOff ? 0.5 : 0.12);
    // jitter buffer: cover ~90% of late deliveries (a busy browser or network delivers packets in clumps)
    const late = this.offs.map((o) => o - lo).sort((a, b) => a - b);
    const want = clamp(0.1 + late[Math.floor((late.length - 1) * 0.9)] + 0.02, DELAY_MIN, DELAY_MAX);
    this.delay = this.delay === undefined ? want : this.delay + (want - this.delay) * (want > this.delay ? 0.3 : 0.03);
    return st;
  }

  // advance the render clock once per frame (by real elapsed time: the frame dt is capped for physics)
  _tickClock(now) {
    const dt = Math.min(0.5, Math.max(0, now - (this._clockNow ?? now)));
    this._clockNow = now;
    if (this.clockOff === undefined) return;
    const target = now - this.clockOff - (this.delay ?? DELAY_MIN);
    if (this.rt === undefined || Math.abs(target - this.rt) > 1.0) this.rt = target;
    else this.rt += dt * clamp(1 + (target - this.rt) * 2.5, 0.6, 1.6);
    if (this.rt > this.lastST + EXTRAP) this.rt = this.lastST + EXTRAP;   // never run off into the future
  }

  onSnapshot(m) {
    const now = performance.now() / 1000;
    const st = this._clock(m, now);
    const seen = new Set();
    for (const s of m.list) {
      seen.add(s.id);
      let e = this.map.get(s.id);
      if (!e) {
        e = { id: s.id, type: s.type, snaps: [], model: null, obj: new THREE.Group(), label: null, bubble: null, created: now };
        this.group.add(e.obj);
        this.map.set(s.id, e);
      }
      const sn = e.snaps;
      if (sn.length && st <= sn[sn.length - 1].t) sn[sn.length - 1] = { t: st, s };   // same tick again: keep the newest
      else sn.push({ t: st, s });
      if (sn.length > KEEP) sn.shift();
      e.last = s;
      if (s.type === 'npc') {
        const v = s.v || 0;
        if (!this.apps.has(s.id) || this.appVersion.get(s.id) !== v) { this.pendingApp.add(s.id); this.appVersion.set(s.id, v); }
        if (s.speech) this.speech.set(s.id, { text: s.speech, until: now + 4 });
      }
    }
    for (const [id, e] of this.map) if (!seen.has(id)) { this._remove(e); this.map.delete(id); this.pendingApp.delete(id); this.appAsked.delete(id); }
    this._askLooks(now);
  }

  // Ask the server for the looks of people we see without one. Only people still in view are asked for, nearest
  // first, and anyone asked for in the last two seconds waits their turn: someone who walked off (or was sent to the
  // background) before the answer came must never hold the queue - once thirty such people piled up at the front,
  // nobody new was ever asked for again and everyone met after a long walk stayed invisible.
  _askLooks(now) {
    if (!this.pendingApp.size || now - this.lastAppReq < 0.3) return;
    const want = [];
    for (const id of this.pendingApp) {
      const e = this.map.get(id);
      if (!e) { this.pendingApp.delete(id); this.appAsked.delete(id); continue; }
      if (now - (this.appAsked.get(id) ?? -1e9) < 2.0) continue;
      want.push(e);
    }
    if (!want.length) return;
    want.sort((a, b) => (a.dist ?? 1e9) - (b.dist ?? 1e9));
    const ids = want.slice(0, 30).map((e) => e.id);
    for (const id of ids) this.appAsked.set(id, now);
    this.lastAppReq = now;
    this.game.link.send({ t: 'npc_app', ids });
  }

  // a person's look changed: rebuild their model - but only if it really is different (a rebuild restarts their
  // animation, and the same look sent again and again would make them flicker in place)
  _setApp(id, app) {
    const key = JSON.stringify(app);
    const same = this.appKeys.get(id) === key;
    this.apps.set(id, app);
    this.appKeys.set(id, key);
    const e = this.map.get(id);
    if (e && (!same || !e.model)) this._rebuild(e);
  }

  onApps(apps) {
    for (const id in apps) {
      this.pendingApp.delete(id);
      this.appAsked.delete(id);
      if (apps[id]) this._setApp(id, apps[id]);   // (null: not in the world any more - asked again if seen again)
    }
    // looks of people long gone are kept for a while (they may come back), but not without end
    if (this.apps.size > 800) {
      for (const id of this.apps.keys()) {
        if (this.apps.size <= 600) break;
        if (this.map.has(id)) continue;
        this.apps.delete(id); this.appKeys.delete(id); this.appVersion.delete(id);
      }
    }
  }

  onLook(m) { this._setApp(m.id, m.app); }

  say(id, text, name) {
    this.speech.set(id, { text, until: performance.now() / 1000 + Math.min(9, 2.5 + text.length * 0.06), name });
  }

  // rebuild every person (e.g. after the Skinnier display option changes)
  rebuildAll() { for (const e of this.map.values()) if (e.last && e.last.type === 'npc') this._rebuild(e); }

  _rebuild(e) {
    if (e.model) { e.model.dispose(); e.model = null; }
    this._ensureModel(e);
  }

  _ensureModel(e) {
    if (e.model) return;
    const s = e.last;
    if (s.type === 'npc') {
      const app = this.apps.get(e.id);
      if (!app) return;
      e.model = new HumanModel(app);
      e.obj.add(e.model.group);
    } else if (s.type === 'creature') {
      e.model = new CreatureModel(s);
      e.obj.add(e.model.group);
    } else if (s.type === 'item') {
      const m = makeItemMesh({ k: s.k, n: s.n, col: s.col }, 0.38);
      e.model = { group: m, update: () => {}, dispose: () => { m.traverse((o) => { if (o.geometry) o.geometry.dispose(); }); }, setLight: (f) => { m.traverse((o) => { if (o.material && o.material.color) o.material.color.setScalar(f); }); } };
      e.obj.add(m);
    }
  }

  _remove(e) {
    if (e.model) e.model.dispose();
    this.group.remove(e.obj);
    if (e.label) e.label.remove();
    if (e.bubble) e.bubble.remove();
  }

  // interpolated state at render time (server clock)
  _state(e) {
    const sn = e.snaps;
    const last = sn[sn.length - 1];
    const t = this.rt ?? last.t;
    if (sn.length < 2 || t <= sn[0].t) {
      const f = t <= sn[0].t ? sn[0] : last;
      return { pos: f.s.p.slice(0, 3), yaw: f.s.yaw || 0, speed: 0, s: f.s };
    }
    if (t >= last.t) {
      // past the newest snapshot: carry on along the last step for a moment, then hold
      const prev = sn[sn.length - 2], span = last.t - prev.t;
      const pa = prev.s.p, pb = last.s.p;
      const jump = Math.hypot(pb[0] - pa[0], pb[2] - pa[2]);
      let pos = pb.slice(0, 3), speed = 0;
      if (span > 0 && span <= 0.3 && jump < 3 && !last.s.dead) {
        const x = Math.min(t - last.t, EXTRAP) / span;
        pos = [pb[0] + (pb[0] - pa[0]) * x, pb[1] + Math.max(0, pb[1] - pa[1]) * x, pb[2] + (pb[2] - pa[2]) * x];
        speed = t - last.t < EXTRAP ? jump / span : 0;
      }
      return { pos, yaw: last.s.yaw || 0, speed, s: last.s };
    }
    let i = sn.length - 2;
    while (i > 0 && sn[i].t > t) i--;
    const a = sn[i], b = sn[i + 1];
    const span = Math.max(1e-3, b.t - a.t);
    const k = clamp((t - a.t) / span, 0, 1);
    const pa = a.s.p, pb = b.s.p;
    const step = Math.hypot(pb[0] - pa[0], pb[2] - pa[2]);
    if (step > 4 || Math.abs(pb[1] - pa[1]) > 4) return { pos: (k < 0.5 ? pa : pb).slice(0, 3), yaw: (k < 0.5 ? a : b).s.yaw || 0, speed: 0, s: b.s };   // teleported
    const pos = [lerp(pa[0], pb[0], k), lerp(pa[1], pb[1], k), lerp(pa[2], pb[2], k)];
    const yaw = lerpAngle(a.s.yaw || 0, b.s.yaw || 0, k);
    return { pos, yaw, speed: step / span, s: k < 0.5 ? a.s : b.s };
  }

  update(dt, camera) {
    const now = performance.now() / 1000;
    this._tickClock(now);
    this._placed = [];
    const world = this.game.world;
    const cam = camera.position;
    const w2 = window.innerWidth / 2, h2 = window.innerHeight / 2;
    const v = new THREE.Vector3();
    const daylight = this.game.env ? this.game.env.daylight : 1;
    const bright = this.game.env && this.game.env.clock && this.game.env.clock.bright_night;
    // nearest first (last frame's distances), so close speakers keep their bubble in place
    const list = [...this.map.values()].sort((a, b) => (a.dist ?? 1e9) - (b.dist ?? 1e9));
    for (const e of list) {
      this._ensureModel(e);
      // an animal's winter coat came in (or it grew up): draw it again
      if (e.model && e.model.coatKey !== undefined && e.last && (e.last.coat !== e.model.coatKey || Math.abs((e.last.size || 1) - e.model.sizeKey) > 0.06)) this._rebuild(e);
      const st = this._state(e);
      e.pos = st.pos;
      e.obj.position.set(st.pos[0], st.pos[1], st.pos[2]);
      e.obj.rotation.y = st.yaw;
      // smoothed ground speed drives the gait; it settles quickly to zero so nobody walks on the spot
      e.speed = e.speed === undefined ? st.speed : lerp(e.speed, st.speed, 1 - Math.exp(-dt * (st.speed < e.speed ? 12 : 7)));
      if (e.speed < 0.05) e.speed = 0;
      const dist = Math.hypot(st.pos[0] - cam.x, st.pos[1] - cam.y, st.pos[2] - cam.z);
      e.dist = dist;
      if (!e.model) continue;
      // light at the entity
      const L = world.lightAt(st.pos[0], st.pos[1] + 1.0, st.pos[2]);
      const sky = Math.pow(L[0] / 15, 1.6) * (0.12 + daylight * 0.98), blk = Math.pow(L[1] / 15, 1.5);
      const torch = blk > 0.05 ? clamp(blk / (blk + sky * 1.3 + 0.05)) : 0;     // share of the light from lamps and fires
      e.model.setLight && e.model.setLight(clamp(Math.max(sky * 1.12, blk * 0.95, bright ? 0.5 : 0.06), 0.06, 1.15), torch);
      if (e.model.setRot) e.model.setRot(e.last && e.last.dead ? (e.last.rot || 0) : 0);
      if (e.model.setPregnancy) e.model.setPregnancy(e.last && e.last.preg ? e.last.preg : 0);
      if (e.model.setCollar) e.model.setCollar(!!(e.last && e.last.collar));
      const s = st.s;
      if (s.type === 'item') {
        e.obj.rotation.y = now * 1.5 + (e.created % 7);
        e.obj.position.y += 0.25 + Math.sin(now * 2 + e.created) * 0.06;
        continue;
      }
      const far = dist > 36;
      if (far && (this.frame || 0) % 3 !== (e.id.length % 3)) continue;
      const ctx = { worldPos: new THREE.Vector3(st.pos[0], st.pos[1], st.pos[2]), far,
        ground: (side) => {
          // height of the ground under one foot relative to the body's feet
          const fx = st.pos[0] + Math.cos(st.yaw) * side * 0.12, fz = st.pos[2] - Math.sin(st.yaw) * side * 0.12;
          const by = Math.floor(st.pos[1] - 0.01), bx = Math.floor(fx), bz = Math.floor(fz);
          let hgt = null;
          for (const yy of [by + 1, by]) {
            const id = world.get(bx, yy, bz);
            if (id > 0) { const t = topHeight(id, world.getMeta(bx, yy, bz)); if (t !== null) { hgt = yy + t; break; } }
          }
          return hgt === null ? 0 : hgt - st.pos[1];
        } };
      e.model.update(dt, Object.assign({}, s, { speed: e.speed, yaw: st.yaw, speech: this.speech.has(e.id) ? 1 : 0 }), ctx);
      // labels: name tag and speech bubble
      this._labels(e, s, st, dist, v, camera, w2, h2, now);
    }
    this.frame = (this.frame || 0) + 1;
    for (const [id, sp] of this.speech) if (sp.until < now) this.speech.delete(id);
  }

  _labels(e, s, st, dist, v, camera, w2, h2, now) {
    const headY = s.type === 'npc' ? (this.apps.get(e.id)?.h || 1.7) + 0.35 : (s.h || 1) + 0.3;
    v.set(st.pos[0], st.pos[1] + headY, st.pos[2]);
    v.project(camera);
    const vis = v.z < 1 && v.z > -1 && Math.abs(v.x) < 1.2 && Math.abs(v.y) < 1.2;
    const showTag = vis && dist < 14 && !s.dead && this.game.settings.gameplay.show_names !== false;
    const sx = (v.x * w2 + w2) + 'px', sy = (-v.y * h2 + h2) + 'px';
    if (showTag) {
      if (!e.label) {
        e.label = h('div', { class: 'nametag' });
        this.labels.appendChild(e.label);
      }
      const name = s.name || (s.type === 'creature' ? s.sp.replace(/_/g, ' ') : '');
      const key = name + (s.hp ?? '') + (s.party ? 'p' : '') + (s.hostile ? 'h' : '') + (s.act || '');
      if (e.labelKey !== key) {
        e.labelKey = key;
        e.label.className = 'nametag' + (s.party ? ' party' : '') + (s.hostile ? ' hostile' : '');
        e.label.innerHTML = '';
        e.label.appendChild(document.createTextNode(name + (s.fav ? ' ★' : '')));
        if (s.act && dist < 8) e.label.appendChild(h('div', { style: { fontSize: '10px', color: '#aaa' } }, s.act));
        if (s.hp !== undefined && s.hp < 0.999) e.label.appendChild(h('div', { class: 'hp' }, h('div', { style: { width: (s.hp * 100) + '%' } })));
      }
      e.label.style.left = sx; e.label.style.top = sy;
      e.label.style.opacity = clamp(1.4 - dist / 14, 0, 1);
      e.label.style.display = '';
    } else if (e.label) e.label.style.display = 'none';
    const sp = this.speech.get(e.id);
    if (sp && vis && dist < 28) {
      if (!e.bubble) { e.bubble = h('div', { class: 'bubble' }); this.labels.appendChild(e.bubble); }
      if (e.bubble.textContent !== sp.text) e.bubble.textContent = sp.text;
      // keep bubbles of people standing together from covering each other: nearest first, push others up
      let bx = v.x * w2 + w2, by = -v.y * h2 + h2 - 22;
      const bw = Math.min(260, 24 + sp.text.length * 6.2), bh = 18 + Math.ceil(sp.text.length * 6.2 / 240) * 15;
      for (let k = 0; k < 6; k++) {
        const hit = this._placed.find((r) => Math.abs(r[0] - bx) < (r[2] + bw) / 2 && by > r[1] - bh && by - bh < r[1]);
        if (!hit) break;
        by = hit[1] - hit[3] - 4;
      }
      this._placed.push([bx, by, bw, bh]);
      e.bubble.style.left = bx + 'px';
      e.bubble.style.top = by + 'px';
      e.bubble.style.display = '';
      e.bubble.style.opacity = clamp((sp.until - now) * 1.5, 0, 1);
    } else if (e.bubble) e.bubble.style.display = 'none';
  }

  // pick the entity under the crosshair (ray vs capsule)
  pick(origin, dir, maxDist = 6) {
    let best = null;
    for (const e of this.map.values()) {
      if (!e.pos || !e.last) continue;
      const s = e.last;
      const hgt = s.type === 'npc' ? (this.apps.get(e.id)?.h || 1.7) : s.type === 'creature' ? (s.h || 1) * (s.size || 1) : 0.4;
      const rad = s.type === 'npc' ? 0.38 : s.type === 'creature' ? Math.max(0.25, (s.w || 0.4) * (s.size || 1)) : 0.3;
      // anyone lying down (dead, passed out, asleep, sunk to the floor) is picked as a low, wide shape on the ground
      const lying = !!(s.dead || s.uncon || s.sleep || s.anim === 'faint' || s.anim === 'unconscious' || (s.type === 'creature' && s.anim === 'sleep'));
      const t = rayCapsule(origin, dir, e.pos, hgt, rad, lying);
      if (t !== null && t <= maxDist && (!best || t < best.t)) best = { e, t };
    }
    return best;
  }
}

function rayCapsule(o, d, p, hgt, r, lying) {
  // vertical cylinder test (or a flat box when lying down)
  const y0 = p[1], y1 = p[1] + (lying ? 0.5 : hgt);
  const ox = o.x - p[0], oz = o.z - p[2];
  const a = d.x * d.x + d.z * d.z, b = 2 * (ox * d.x + oz * d.z), c = ox * ox + oz * oz - (lying ? r * 3 : r) ** 2;
  let tHit = null;
  if (a > 1e-9) {
    const disc = b * b - 4 * a * c;
    if (disc >= 0) {
      const sq = Math.sqrt(disc);
      for (const t of [(-b - sq) / (2 * a), (-b + sq) / (2 * a)]) {
        if (t < 0) continue;
        const y = o.y + d.y * t;
        if (y >= y0 && y <= y1) { tHit = t; break; }
      }
    }
  }
  if (tHit === null && Math.abs(d.y) > 1e-9) {
    for (const yy of [y1, y0]) {
      const t = (yy - o.y) / d.y;
      if (t < 0) continue;
      const x = o.x + d.x * t - p[0], z = o.z + d.z * t - p[2];
      if (x * x + z * z <= (lying ? r * 3 : r) ** 2) { if (tHit === null || t < tHit) tHit = t; }
    }
  }
  return tHit;
}
