// Entities: NPCs, creatures and dropped items from server snapshots (10 Hz), interpolated,
// with models, per-position lighting, name tags and speech bubbles.
import * as THREE from 'three';
import { HumanModel, CreatureModel, makeItemMesh } from './models.js';
import { h, clamp, lerp, lerpAngle } from './util.js';
import { topHeight, T } from './shapes.js';
import { lineClear } from './sight.js';

// Snapshots carry the server tick; positions are interpolated on the server's clock (not on packet
// arrival times, which bunch up when the network or the browser hiccups). A render clock runs a
// little behind the newest server time and speeds up or slows down gently to keep that margin.
// The server's game time does not always run at the real-time rate: with many people about (or on a slower machine)
// its ticks take longer than 50 ms and the game runs at, say, 85% speed. So the clock learns that rate as well as
// the offset - from the fastest deliveries of the last few seconds (the lower edge of local time - server time,
// a straight line whose slope is how much slower the server runs) - and runs at it; otherwise it would run ahead of
// the snapshots and sit at the extrapolation cap, everyone pushed ahead then frozen in turn (stop-and-go, legs still).
const TICK = 0.05;      // server tick length (s)
const DELAY_MIN = 0.12; // render at least this far behind the newest server time (jitter buffer);
const DELAY_MAX = 0.4;  // the buffer grows with the measured delivery jitter, up to this
const EXTRAP = 0.2;     // an entity may be drawn at most this far past its newest snapshot
const KEEP = 30;        // snapshots kept per entity (3 s: the render clock never falls off the back of them)
const CLOCK_WIN = 6;    // seconds of deliveries the server clock's rate is learnt from
const OFF_WIN = 1.0;    // ... and its offset (the fastest of the last few deliveries)
const RATE_MIN = 0.5, RATE_MAX = 1.1;   // the server's game time runs at this share of real time, at least / at most
const STEP = 0.4;       // the edge moved this far at once (all deliveries of the last moments): a step, not a new rate
// The walk cycle follows the motion actually drawn (smoothed over GAIT_TAU): legs move when, and as fast as, the body
// does - nobody slides along with still legs, nobody walks on the spot.
const GAIT_TAU = 0.12;
// Dropped items fall like the server's (sentient/sim/entities.py ItemEntity): gravity, drag, landing.
const GRAV = 22;
const ITEM_EXTRAP = 0.3;   // an item flies on along its arc at most this far past its newest snapshot
const CORR_TAU = 0.08;     // a correction (a new snapshot that disagrees with what was drawn) is blended out over this
const GHOST_SNAPS = 15;    // a predicted Q drop nobody claims goes after this many snapshots (1.5 s of server time)
const BUILD_MS = 8;        // people's models built per frame: until this many ms are spent (at least one, nearest first)

// Name tags and speech bubbles (people only): shown while the camera can see the person's head - tested along
// two lines (to the top of the head and to the mouth) through the blocks (sight.js), a few times a second per
// person, and faded in or out so an edge going by does not make them flicker.
const TAG_DIST = 14;    // name tags within this distance
const BUBBLE_DIST = 28; // speech bubbles within this distance
const SIGHT_DT = 0.25;  // each person's line of sight is tested again after about this long
const FADE = 0.15;      // fade in / out (s)
const STALE = 3;        // no snapshot for this long: the world isn't live (link lost, server stopped) - no labels

const _pv = new THREE.Matrix4(), _sph = new THREE.Sphere(), _v3 = new THREE.Vector3();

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
    this.drift = 0;              // how much slower than real time the server's game time runs (0: real time)
    this.rate = 1;               // = 1 - drift
    this.speech = new Map();     // id -> {text, until}
  }

  init(scene) {
    scene.add(this.group);
    // one labels layer: one left behind by an earlier game goes (with whatever it still held)
    for (const old of document.querySelectorAll('#labels')) old.remove();
    this.labels = h('div', { id: 'labels', style: { position: 'fixed', inset: '0', pointerEvents: 'none' } });
    document.getElementById('ui').appendChild(this.labels);
  }

  // leaving the world (or a new one): nothing of it may stay - no body, no tag, no bubble, and no remembered look or
  // words either, since ids repeat from world to world ("n12" is someone in every world)
  clear() {
    this._forgetAll();
    if (this.labels) this.labels.replaceChildren();
    this._resetClock();
    this.lastSnap = undefined;
    this._camAt = undefined;
  }

  _forgetAll() {
    for (const g of this.ghosts || []) this._freeGhostMesh(g);
    this.ghosts = [];
    for (const e of this.map.values()) this._remove(e);
    this.map.clear();
    this.apps.clear();
    this.appKeys.clear();
    this.appVersion.clear();
    this.pendingApp.clear();
    this.appAsked.clear();
    this.lastAppReq = 0;
    this.speech.clear();
  }

  _resetClock() {
    this.clockOff = undefined; this.clockAt = undefined; this.offs = []; this.lastST = undefined; this.rt = undefined;
    this.delay = undefined; this.drift = 0; this.rate = 1; this.driftAt = undefined;
  }

  // server clock bookkeeping for one snapshot packet; returns its server time
  _clock(m, now) {
    const st = (m.tick ?? 0) * TICK;
    if (this.lastST !== undefined && st < this.lastST - 1) {   // a new world or a restarted server: start afresh
      this._forgetAll();
      this._resetClock();
    }
    if (this.lastST === undefined || st > this.lastST) this.lastST = st;
    // offset of this delivery (local - server time); the fastest deliveries mark its true course
    const offs = this.offs;
    offs.push([now, now - st]);
    while (offs.length > 2 && (now - offs[0][0] > CLOCK_WIN || offs.length > 150)) offs.shift();
    let drift = this.drift;
    // the edge's height now: the lowest offset of the last moments carried forward along its slope (only the last
    // OFF_WIN s, at least a few deliveries: while the slope is still being learnt - the server has just slowed down -
    // an old delivery carried forward would put the clock ahead of the snapshots)
    let lo = Infinity, iLo = offs.length;
    for (let i = offs.length - 1; i >= 0; i--) {
      const o = offs[i];
      if (now - o[0] > OFF_WIN && offs.length - i > 6) break;
      lo = Math.min(lo, o[1] + drift * (now - o[0]));
      iLo = i;
    }
    let suspect = false;
    if (this.clockOff === undefined) this.clockOff = lo;
    else {
      const cur = this.clockOff + drift * (now - this.clockAt);
      suspect = now - st - cur > STEP;     // (this one came that late: a step may be starting - nothing learnt from it)
      if (Math.abs(lo - cur) > STEP && now - offs[iLo][0] > 0.5) {     // (over half a second of deliveries, not one clump)
        // every delivery of the last moments came that much later (or earlier) than the clock's course: a step, not a
        // change of rate - the server's game thread held up for over half a second (a long save, a fast-travel
        // arrival) loses that time for good; or the deliveries were held up for seconds and then came all at once.
        // The clock goes with it at once (it used to follow late deliveries at 12% a packet: for seconds it ran ahead
        // of the snapshots, everyone pushed on and stopped), and the older deliveries are moved by the step, so the
        // edge the rate is read from runs on unbroken (taken over the window, a step read as a server at half speed -
        // everyone walked in slow motion for seconds afterwards - or a burst as one far too fast)
        let before = Infinity;                // (the edge just before those: the step is from there to here)
        for (let i = iLo - 1; i >= 0 && i >= iLo - 10; i--) before = Math.min(before, offs[i][1] + drift * (now - offs[i][0]));
        const jump = before < Infinity ? lo - before : lo - cur;
        for (let i = 0; i < iLo; i++) offs[i][1] += jump;
        this.clockOff = lo;
      } else this.clockOff = cur + (lo - cur) * (lo < cur ? 0.5 : 0.12);   // (late ones raise it only slowly)
    }
    // the rate: the slope of that lower edge, from the fastest delivery of the older and of the newer half of the
    // window (each half a few seconds long: a late packet or two, or a clump read after a long frame, cannot tilt it),
    // learnt over a second or so of time (not per packet: a clump of packets read at once counts once)
    const t0 = offs[0][0];
    if (now - t0 > 3 && !suspect) {
      const mid = (t0 + now) / 2;
      let a = null, b = null;
      for (const o of offs) {
        if (o[0] < mid) { if (!a || o[1] < a[1]) a = o; } else if (!b || o[1] < b[1]) b = o;
      }
      if (a && b && b[0] - a[0] > 2) {
        const d = clamp((b[1] - a[1]) / (b[0] - a[0]), 1 - RATE_MAX, 1 - RATE_MIN);
        const k = 1 - Math.exp(-Math.min(1, now - (this.driftAt ?? now)) / 0.8);
        this.drift = drift = drift + (d - drift) * k;
      }
    }
    this.driftAt = now;
    this.rate = 1 - drift;
    this.clockAt = now;
    // jitter buffer: cover ~90% of late deliveries (a busy browser or network delivers packets in clumps); one
    // snapshot step (0.1 s of server time) plus how late they come, in server time
    const late = offs.map((o) => o[1] + drift * (now - o[0]) - lo).sort((x, y) => x - y);
    const want = clamp(0.1 + late[Math.floor((late.length - 1) * 0.9)] * this.rate + 0.02, DELAY_MIN, DELAY_MAX);
    this.delay = this.delay === undefined ? want : this.delay + (want - this.delay) * (want > this.delay ? 0.3 : 0.03);
    return st;
  }

  // the server time the freshest delivery would carry now (the learnt offset and rate)
  serverNow(now) {
    if (this.clockOff === undefined) return undefined;
    return now - (this.clockOff + this.drift * (now - this.clockAt));
  }

  // advance the render clock once per frame (by real elapsed time - the frame dt is capped for physics - times the
  // rate the server's time runs at)
  _tickClock(now) {
    const dt = Math.min(2, Math.max(0, now - (this._clockNow ?? now)));   // (a long frame moves it on by all of its time)
    this._clockNow = now;
    if (this.clockOff === undefined) return;
    const target = this.serverNow(now) - (this.delay ?? DELAY_MIN);
    if (this.rt === undefined || Math.abs(target - this.rt) > 1.0) { this.rt = Math.min(target, this.lastST + EXTRAP); return; }
    // on at the server's rate, and a share of the way to the target (both at this moment: a long frame - a busy
    // browser - must not be steered by the error of the frame before, which made the clock overshoot by a lot)
    const pred = this.rt + dt * this.rate;
    let step = clamp(pred + (target - pred) * (1 - Math.exp(-dt * 2.5)) - this.rt, dt * this.rate * 0.6, dt * Math.max(this.rate * 1.6, 1.3));
    // past the newest snapshot (a late one): slow down into the cap rather than run into it and stop dead
    const lead = this.rt - this.lastST;
    if (lead > 0) step *= Math.max(0, 1 - (lead / EXTRAP) ** 2);
    this.rt = Math.min(this.rt + step, this.lastST + EXTRAP);   // never run off into the future
  }

  onSnapshot(m) {
    const now = performance.now() / 1000;
    const st = this._clock(m, now);
    for (const g of this.ghosts || []) if (!g.e) g.snaps++;     // (predicted drops still waiting: see _claimGhost)
    this.lastSnap = now;
    const seen = new Set();
    for (const s of m.list) {
      seen.add(s.id);
      let e = this.map.get(s.id);
      if (!e) {
        e = { id: s.id, type: s.type, snaps: [], model: null, obj: new THREE.Group(), label: null, bubble: null, created: now };
        this.group.add(e.obj);
        this.map.set(s.id, e);
        if (s.type === 'item') this._claimGhost(e, s, now);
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
    // gone from the snapshot: gone from the screen (out of the list first, so nothing can keep it there)
    for (const id of [...this.map.keys()]) if (!seen.has(id)) this.forget(id);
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
  // animation, and the same look sent again and again would make them flicker in place). Not here and now, though:
  // models are built in the frame loop, a few per frame, nearest first (_modelFor) - thirty looks arriving in one
  // message used to build thirty models in one go, a frame of 40-50 ms. Until then the old body stays drawn.
  _setApp(id, app) {
    const key = JSON.stringify(app);
    const same = this.appKeys.get(id) === key;
    this.apps.set(id, app);
    this.appKeys.set(id, key);
    const e = this.map.get(id);
    if (e && (!same || !e.model)) { e.modelFail = undefined; e.stale = true; }
  }

  onApps(apps) {
    for (const id in apps) {
      this.pendingApp.delete(id);
      this.appAsked.delete(id);
      if (!apps[id]) continue;   // (null: not in the world any more - asked again if seen again)
      try { this._setApp(id, apps[id]); } catch (err) { this._fail('look', this.map.get(id) || { id }, err); }   // one bad look can't stop the rest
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

  onLook(m) { try { this._setApp(m.id, m.app); } catch (err) { this._fail('look', this.map.get(m.id) || { id: m.id }, err); } }

  say(id, text, name) {
    this.speech.set(id, { text, until: performance.now() / 1000 + Math.min(9, 2.5 + text.length * 0.06), name });
  }

  // rebuild every person (e.g. after the Skinnier display option changes)
  rebuildAll() {
    for (const e of this.map.values()) {
      if (!e.last || e.last.type !== 'npc') continue;
      e.modelFail = undefined;
      e.stale = true;          // (rebuilt in the frame loop, a few per frame)
    }
  }

  _rebuild(e) {
    this._dropModel(e);
    this._ensureModel(e);
  }

  // may another person's or animal's model be built this frame? (at least one, then until BUILD_MS are spent)
  _mayBuild() { return !this._built || performance.now() - this._buildT0 < BUILD_MS; }

  // build (or rebuild) an entity's model if it needs one and this frame still has room for it
  _modelFor(e) {
    const s = e.last;
    const coat = e.model && e.model.coatKey !== undefined && s && (s.coat !== e.model.coatKey || Math.abs((s.size || 1) - e.model.sizeKey) > 0.06);
    if (e.model && !e.stale && !coat) return;      // (an animal's winter coat came in, or it grew up: drawn again)
    if (!s || (s.type === 'npc' && !this.apps.has(e.id))) return;          // (no look yet: nothing to build)
    const costly = s.type !== 'item';
    if (costly) {
      if (!this._mayBuild()) return;
      if (!this._built) this._buildT0 = performance.now();
      this._built = (this._built || 0) + 1;
    }
    e.stale = false;
    if (e.model) this._rebuild(e); else this._ensureModel(e);
  }

  _dropModel(e) {
    const m = e.model;
    e.model = null;
    if (!m) return;
    try { m.dispose(); } catch (err) { this._fail('dispose', e, err); }
    if (m.group && m.group.parent) m.group.parent.remove(m.group);      // (gone from view even if freeing it failed)
  }

  _ensureModel(e) {
    if (e.model) return;
    const s = e.last;
    // a model that could not be built is tried again only now and then (building one is costly)
    if (e.modelFail !== undefined && performance.now() / 1000 - e.modelFail < 5) return;
    try { this._buildModel(e, s); } catch (err) { e.modelFail = performance.now() / 1000; this._dropModel(e); throw err; }
  }

  _buildModel(e, s) {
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

  // an entity is gone (left the snapshot, or picked up): out of the map and the scene first, then its model freed -
  // so a model that fails to free can never leave it drawn, nor stop the next ones from going
  forget(id) {
    const e = this.map.get(id);
    if (!e) return;
    this.map.delete(id);
    this.pendingApp.delete(id);
    this.appAsked.delete(id);
    this._remove(e);
  }

  // everything of one entity goes, whatever happens on the way: a model that fails to free itself must never leave its
  // body, name tag or speech bubble behind, nor keep the others from being removed (that is how a skeleton's model,
  // whose dispose() threw, left ghost items, frozen people and their name tags stuck on the screen - even over the menu
  // and the next game)
  _remove(e) {
    this._dropModel(e);
    this.group.remove(e.obj);
    if (e.label) { e.label.remove(); e.label = null; }
    if (e.bubble) { e.bubble.remove(); e.bubble = null; }
  }

  // an entity's frame failed: say so once (not sixty times a second) and show nothing of it until it works again
  _fail(where, e, err) {
    const s = e && e.last;
    const key = where + ' ' + (s ? s.sp || s.type : '?') + ' ' + (err && err.message);
    this._errs = this._errs || new Map();
    const n = (this._errs.get(key) || 0) + 1;
    this._errs.set(key, n);
    if (n === 1 && this._errs.size <= 50) console.error('entities: ' + where + ' failed for ' + (e && e.id) + ' (' + (s ? s.sp || s.type : '?') + ')', err);
    if (e && e.label) e.label.style.display = 'none';
    if (e && e.bubble) e.bubble.style.display = 'none';
  }

  // interpolated state at render time (server clock)
  _state(e) { return this._stateAt(e, this.rt ?? e.snaps[e.snaps.length - 1].t); }

  // interpolated state at server time t: people and animals along straight steps between snapshots, things on the
  // ground or in the air along their arc (_itemAt)
  _stateAt(e, t) {
    const sn = e.snaps;
    const last = sn[sn.length - 1];
    if (last.s.type === 'item') return { pos: this._itemAt(e, t), yaw: 0, speed: 0, s: last.s };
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
        speed = jump / span;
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
    if (step > 4 || Math.abs(pb[1] - pa[1]) > 4) return { pos: (k < 0.5 ? pa : pb).slice(0, 3), yaw: (k < 0.5 ? a : b).s.yaw || 0, speed: 0, s: b.s, jump: true };   // teleported
    const pos = [lerp(pa[0], pb[0], k), lerp(pa[1], pb[1], k), lerp(pa[2], pb[2], k)];
    const yaw = lerpAngle(a.s.yaw || 0, b.s.yaw || 0, k);
    return { pos, yaw, speed: step / span, s: k < 0.5 ? a.s : b.s };
  }

  // ------------------------------------------------------------------ dropped items
  // A thrown or dropped thing at server time t. Between snapshots: a smooth curve through them (monotone cubic per
  // axis - it never rises while the snapshots fall, never steps back while they go forward), meeting the ground at the
  // speed it fell; past the newest snapshot: on along its arc under gravity down to the ground, for a moment. (Straight
  // steps at 10 Hz, held heights while extrapolating and a snap back at the next snapshot made items shudder down.)
  _itemAt(e, t) {
    const sn = e.snaps, n = sn.length, last = sn[n - 1];
    if (n < 2 || t <= sn[0].t) return (t <= sn[0].t ? sn[0] : last).s.p.slice(0, 3);
    if (t >= last.t) return this._itemFly(e, t);
    let i = n - 2;
    while (i > 0 && sn[i].t > t) i--;
    const a = sn[i], b = sn[i + 1], h = b.t - a.t;
    const pa = a.s.p, pb = b.s.p;
    if (h <= 0 || Math.abs(pb[0] - pa[0]) + Math.abs(pb[1] - pa[1]) + Math.abs(pb[2] - pa[2]) > 6) return (t - a.t < h / 2 ? pa : pb).slice(0, 3);
    const u = (t - a.t) / h, u2 = u * u, u3 = u2 * u;
    const h00 = 2 * u3 - 3 * u2 + 1, h10 = u3 - 2 * u2 + u, h01 = -2 * u3 + 3 * u2, h11 = u3 - u2;
    const out = [0, 0, 0];
    for (let ax = 0; ax < 3; ax++) {
      const m0 = this._itemSlope(sn, i, ax, false), m1 = this._itemSlope(sn, i + 1, ax, true);
      out[ax] = h00 * pa[ax] + h10 * h * m0 + h01 * pb[ax] + h11 * h * m1;
    }
    return out;
  }

  // the slope (units per second) of an item's curve at snapshot i along one axis - as the segment that ends there sees
  // it (end), or as the one that starts there. Where the snapshots keep going one way: the harmonic mean of the steps
  // on either side (a monotone curve); a turn (the top of the throw, a bounce): zero; where it lands or stops: it comes
  // in at its speed (a fall speeding up under gravity) and leaves at rest.
  _itemSlope(sn, i, ax, end) {
    const n = sn.length;
    const sec = (j) => (sn[j + 1].s.p[ax] - sn[j].s.p[ax]) / Math.max(1e-3, sn[j + 1].t - sn[j].t);
    const fall = (d, h) => (ax === 1 && d < 0 ? Math.max(2 * d, d - GRAV * h / 2) : d);
    const dP = i > 0 ? sec(i - 1) : null, dN = i < n - 1 ? sec(i) : null;
    if (dP === null) return dN;
    if (dN === null) return fall(dP, sn[i].t - sn[i - 1].t);
    if (dP * dN > 0) return 2 * dP * dN / (dP + dN);
    if (end && Math.abs(dN) < 0.05) return fall(dP, sn[i].t - sn[i - 1].t);
    return 0;
  }

  // past an item's newest snapshot: on along its arc (gravity while it is in the air), never into the ground. The
  // snapshot of a thing in flight or sliding carries its velocity (v, blocks/s); one at rest carries none and stays put
  // (carried on along its last step, a thing that had just stopped skidded on past where it lay, then was pulled back)
  _itemFly(e, t) {
    const sn = e.snaps, n = sn.length, b = sn[n - 1], pb = b.s.p, v = b.s.v;
    if (n < 2 || !v) return pb.slice(0, 3);
    const tau = Math.min(t - b.t, ITEM_EXTRAP);
    const slow = (1 - Math.exp(-2 * tau)) / 2;          // the server's drag on the way along (v *= 1 - 2 dt a tick)
    const x = pb[0] + v[0] * slow, z = pb[2] + v[2] * slow;
    let y = pb[1];
    if (Math.abs(v[1]) > 0.05) {
      y = pb[1] + v[1] * tau - GRAV / 2 * (tau * tau + tau * TICK);   // (gravity taken off before each 50 ms step)
      y = Math.max(y, Math.min(pb[1], this._itemFloor(x, pb[1], z)));
    }
    return [x, y, z];
  }

  // the top of the ground under an item (what it would land on, as sentient/sim/entities.py _solid has it), or -Infinity
  _itemFloor(x, y, z) {
    const w = this.game.world;
    if (!w) return -Infinity;
    const bx = Math.floor(x), bz = Math.floor(z);
    for (let by = Math.floor(y - 0.001), k = 0; k < 4; k++, by--) if (itemSolid(w, bx, by, bz)) return by + itemTop(w, bx, by, bz);
    return -Infinity;
  }

  // Q (or Shift+Q): the thing leaves the hand at once - flying the way the server will throw it (session.py _throw)
  // until the server's own item turns up and takes over (onSnapshot), instead of appearing a third of a second later
  predictDrop(inst, n) {
    const p = this.game.player;
    if (!p || !p.pos || !inst) return;
    const dx = -Math.sin(p.yaw), dz = -Math.cos(p.yaw);
    let mesh = null;
    try { mesh = makeItemMesh({ k: inst.k, n, col: inst.col }, 0.38); } catch (err) { return; }
    const now = performance.now() / 1000;
    const g = { k: inst.k, n, born: now, created: now, mesh, e: null, snaps: 0,
      sim: new ItemSim([p.pos[0] + dx * 0.6, p.pos[1] + 1.4, p.pos[2] + dz * 0.6], [dx * 4.5, 2.5, dz * 4.5], this.game.world) };
    this.group.add(mesh);
    (this.ghosts || (this.ghosts = [])).push(g);
    this._placeGhost(g, now);
  }

  _placeGhost(g, now) {
    const pos = g.sim.at();
    g.mesh.position.set(pos[0], pos[1] + 0.25 + Math.sin(now * 2 + g.created) * 0.06, pos[2]);
    g.mesh.rotation.y = now * 1.5 + (g.created % 7);
  }

  // a new item in the snapshot: the one a predicted drop is waiting for? (the same kind, thrown from about there).
  // How long a prediction waits is counted in snapshots received since the key (GHOST_SNAPS), not in seconds: a browser
  // that stalls for a second or two (a busy machine) receives nothing meanwhile, and on the clock alone its drop was
  // given up just before the server's item came in - which then appeared at the hand and was thrown a second time.
  _claimGhost(e, s, now) {
    if (!this.ghosts || !this.ghosts.length || s.type !== 'item') return;
    let best = null, bd = 2.5;
    for (const g of this.ghosts) {
      if (g.e || g.k !== s.k || g.snaps > GHOST_SNAPS + 5) continue;
      const d = Math.hypot(s.p[0] - g.sim.p0[0], s.p[1] - g.sim.p0[1], s.p[2] - g.sim.p0[2]);
      if (d < bd) { bd = d; best = g; }
    }
    if (!best) return;
    best.e = e;
    e.ghost = best;
    e.created = best.created;
    this._freeGhostMesh(best);     // from now on the server's item is drawn - where the prediction has it, for now
  }

  _stepGhosts(rdt, now) {
    if (!this.ghosts || !this.ghosts.length) return;
    const w = this.game.world;
    for (const g of [...this.ghosts]) {
      // handed over, gone, or never came (GHOST_SNAPS snapshots went by without it - or the link is dead)
      if (g.e ? g.e.ghost !== g || !this.map.has(g.e.id) : g.snaps > GHOST_SNAPS || now - g.born > 8) {
        this.ghosts.splice(this.ghosts.indexOf(g), 1);
        this._freeGhostMesh(g);
        continue;
      }
      g.sim.advance(w, rdt);
      if (g.mesh) this._placeGhost(g, now);
    }
  }

  _freeGhostMesh(g) {
    if (!g.mesh) return;
    if (g.mesh.parent) g.mesh.parent.remove(g.mesh);
    g.mesh.traverse((o) => { if (o.geometry) o.geometry.dispose(); });
    g.mesh = null;
  }

  // where a predicted item is drawn: on its own flight until it has landed and the server's item (on the delayed
  // render clock) has come to rest too - then a short slide over to the server's place, which is the truth
  _ghostPos(e, t, now, rdt) {
    const g = e.ghost, own = g.sim.at();
    const srv = this._itemAt(e, t);
    if (g.blend === undefined) {
      const back = this._itemAt(e, t - 0.15);
      const srvRest = e.snaps.length >= 2 && t > e.snaps[0].t + 0.1 && Math.hypot(srv[0] - back[0], srv[1] - back[1], srv[2] - back[2]) < 0.01;
      if ((g.sim.rest && srvRest) || now - g.born > 3) g.blend = 0;
    }
    if (g.blend !== undefined) g.blend = Math.min(1, g.blend + rdt / 0.2);
    const k = g.blend === undefined ? 0 : g.blend * g.blend * (3 - 2 * g.blend);
    if (g.blend === 1) e.ghost = null;
    return [lerp(own[0], srv[0], k), lerp(own[1], srv[1], k), lerp(own[2], srv[2], k)];
  }

  update(dt, camera) {
    const now = performance.now() / 1000;
    const rdt = Math.min(0.5, Math.max(1e-3, now - (this._clockNow ?? now - dt)));   // real time since the last frame
    this._tickClock(now);
    this._stepGhosts(rdt, now);
    this._placed = [];
    this._built = 0;
    // the camera's view: people out of it are posed less often (nobody sees their arms swing)
    camera.updateMatrixWorld();
    _pv.multiplyMatrices(camera.projectionMatrix, camera.matrixWorldInverse);
    this._frustum = (this._frustum || new THREE.Frustum()).setFromProjectionMatrix(_pv);
    const frame = this.frame || 0;
    const cam = camera.position;
    const w2 = window.innerWidth / 2, h2 = window.innerHeight / 2;
    const v = new THREE.Vector3();
    // what the labels need this frame: whether the world is live, whether the camera jumped (respawn, teleport, fast
    // travel: every line of sight is looked at again at once, no fading), the admin view's cutaway
    const adm = this.game.admin;
    const lc = { now, dt, frame, w2, h2, v, camera,
      live: this.lastSnap !== undefined && now - this.lastSnap < STALE,
      jumped: !this._camAt || cam.distanceToSquared(this._camAt) > 16,
      cutY: adm && adm.active && adm.cut ? adm.cutLevel : Infinity };
    (this._camAt || (this._camAt = new THREE.Vector3())).copy(cam);
    // nearest first (last frame's distances), so close speakers keep their bubble in place
    const list = [...this.map.values()].sort((a, b) => (a.dist ?? 1e9) - (b.dist ?? 1e9));
    for (const e of list) {
      // each entity on its own: one that fails (a model that can't be built or animated) can't stop the others
      let st = null;
      try { st = this._step(e, dt, rdt, now, frame, cam); } catch (err) { this._fail('update', e, err); }
      if (!st || !lc.live) continue;
      try { this._labels(e, st.s, st, e.dist, lc); } catch (err) { this._fail('labels', e, err); }
    }
    // nothing may stay where it was drawn last: a tag or bubble not placed this frame is hidden
    for (const e of this.map.values()) {
      if (e.label && e.labelFrame !== frame && e.label.style.display !== 'none') e.label.style.display = 'none';
      if (e.bubble && e.bubbleFrame !== frame && e.bubble.style.display !== 'none') e.bubble.style.display = 'none';
    }
    this.frame = frame + 1;
    for (const [id, sp] of this.speech) if (sp.until < now) this.speech.delete(id);
  }

  // where an entity is drawn this frame: its state at the render clock, plus what is left of a correction. When a new
  // snapshot says something else about a moment already drawn (it came late, so the entity was carried on past its
  // newest one), the difference is not jumped at once but blended out over CORR_TAU - nobody snaps sideways or back.
  _place(e, rdt, now) {
    const t = this.rt ?? e.snaps[e.snaps.length - 1].t;
    const st = this._stateAt(e, t);
    let c = e.corr;
    if (e.drawT !== undefined && e.drawTo && !st.jump) {
      const again = this._stateAt(e, e.drawT);
      if (!again.jump) {
        const dx = e.drawTo[0] - again.pos[0], dy = e.drawTo[1] - again.pos[1], dz = e.drawTo[2] - again.pos[2];
        if (Math.abs(dx) + Math.abs(dy) + Math.abs(dz) > 1e-6) c = c ? [c[0] + dx, c[1] + dy, c[2] + dz] : [dx, dy, dz];
      }
    }
    e.drawT = t;
    e.drawTo = st.pos;
    if (c) {
      if (st.jump || Math.hypot(c[0], c[1], c[2]) > 1.5) c = null;          // a real jump (teleported): no blending
      else {
        const f = Math.exp(-rdt / CORR_TAU);
        c = [c[0] * f, c[1] * f, c[2] * f];
        if (Math.abs(c[0]) + Math.abs(c[1]) + Math.abs(c[2]) < 1e-4) c = null;
      }
    }
    e.corr = c;
    let pos = c ? [st.pos[0] + c[0], st.pos[1] + c[1], st.pos[2] + c[2]] : st.pos;
    if (e.ghost) pos = this._ghostPos(e, t, now, rdt);                      // a predicted drop: its own flight first
    return { pos, yaw: st.yaw, s: st.s, jump: st.jump };
  }

  // one entity's frame: place it, light it, animate it; returns its state when its labels are to be looked at
  _step(e, dt, rdt, now, frame, cam) {
    const world = this.game.world;
    this._modelFor(e);
    const st = this._place(e, rdt, now);
    // the gait follows the ground speed actually drawn (smoothed): legs move when, and as fast as, the body does
    const prev = e.drawnAt;
    let gv = 0;
    if (prev && !st.jump) {
      const d = Math.hypot(st.pos[0] - prev[0], st.pos[2] - prev[1]);
      if (d < Math.max(3, 10 * rdt)) gv = d / rdt;     // (more is a jump, not a step: a long frame - a busy browser - still is a step)
    }
    e.drawnAt = [st.pos[0], st.pos[2]];
    e.speed = e.speed === undefined ? 0 : e.speed + (gv - e.speed) * (1 - Math.exp(-rdt / GAIT_TAU));
    if (e.speed < 0.05) e.speed = 0;
    e.pos = st.pos;
    e.obj.position.set(st.pos[0], st.pos[1], st.pos[2]);
    e.obj.rotation.y = st.yaw;
    const dist = Math.hypot(st.pos[0] - cam.x, st.pos[1] - cam.y, st.pos[2] - cam.z);
    e.dist = dist;
    if (!e.model) return null;
    // light at the entity
    const daylight = this.game.env ? this.game.env.daylight : 1;
    const bright = this.game.env && this.game.env.clock && this.game.env.clock.bright_night;
    const L = world.lightAt(st.pos[0], st.pos[1] + 1.0, st.pos[2]);
    const sky = Math.pow(L[0] / 15, 1.6) * (0.12 + daylight * 0.98), blk = Math.pow(L[1] / 15, 1.5);
    const torch = blk > 0.05 ? clamp(blk / (blk + sky * 1.3 + 0.05)) : 0;     // share of the light from lamps and fires
    e.model.setLight && e.model.setLight(clamp(Math.max(sky * 1.12, blk * 0.95, bright ? 0.5 : 0.06), 0.06, 1.15), torch);
    if (e.model.setRot) e.model.setRot(e.last && e.last.dead ? (e.last.rot || 0) : 0);
    if (e.model.setPregnancy) e.model.setPregnancy(e.last && e.last.preg ? e.last.preg : 0);
    if (e.model.setCollar) e.model.setCollar(!!(e.last && e.last.collar));
    const s = st.s;
    if (s.type === 'item') {
      // not shown before the render clock reaches its first snapshot: a thing thrown by someone would otherwise hang
      // where it left their hand for the length of the jitter buffer, then fall (a predicted drop is drawn already)
      if (e.model.group) e.model.group.visible = !!e.ghost || this.rt === undefined || this.rt >= e.snaps[0].t - 1e-6;
      e.obj.rotation.y = now * 1.5 + (e.created % 7);
      e.obj.position.y += 0.25 + Math.sin(now * 2 + e.created) * 0.06;
      return null;
    }
    // far away: animated every third frame - by the time gone since it was last animated (the walk cycle keeps pace
    // with the body; with one frame's time it ran at a third of the speed and the feet slid)
    e.animDt = (e.animDt || 0) + dt;
    // out of view (not even close by), likewise every fourth frame
    const far = dist > 36;
    const unseen = !far && dist > 4 && this._frustum && !this._frustum.intersectsSphere(_sph.set(_v3.set(st.pos[0], st.pos[1] + 1, st.pos[2]), 1.4));
    if (far && frame % 3 !== (e.id.length % 3)) return null;
    if (unseen && frame % 4 !== (e.id.length % 4)) return null;
    const adt = Math.min(0.3, e.animDt);
    e.animDt = 0;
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
    e.model.update(adt, Object.assign({}, s, { speed: e.speed, yaw: st.yaw, speech: this.speech.has(e.id) ? 1 : 0 }), ctx);
    return st;
  }

  // a person's name tag and speech bubble: over their head while the camera can see it. Animals and things have none
  // (the crosshair still names what you look at, and F7 / F10 show the creatures).
  _labels(e, s, st, dist, lc) {
    if (s.type !== 'npc' || !e.obj.visible) return;            // (the admin cutaway hides people above the cut)
    const sp = this.speech.get(e.id);
    const wantTag = dist < TAG_DIST && !s.dead && this.game.settings.gameplay.show_names !== false;
    const wantBubble = !!sp && dist < BUBBLE_DIST;
    if (!wantTag && !wantBubble) return;
    const { v, w2, h2, now } = lc;
    v.set(st.pos[0], st.pos[1] + (this.apps.get(e.id)?.h || 1.7) + 0.35, st.pos[2]);
    v.project(lc.camera);
    if (!(v.z < 1 && v.z > -1 && Math.abs(v.x) < 1.2 && Math.abs(v.y) < 1.2)) return;
    const seen = this._seen(e, st, lc);
    const tagA = wantTag ? clamp(1.4 - dist / TAG_DIST, 0, 1) * seen : 0;     // (behind a wall even an arm's length away: no tag)
    if (tagA > 0.01) {
      if (!e.label) {
        e.label = h('div', { class: 'nametag' });
        this.labels.appendChild(e.label);
      }
      const name = s.name || '';
      const key = name + (s.hp ?? '') + (s.party ? 'p' : '') + (s.hostile ? 'h' : '') + (s.act || '') + (dist < 8 ? 'n' : '') + (s.fav ? 'f' : '');
      if (e.labelKey !== key) {
        e.labelKey = key;
        e.label.className = 'nametag' + (s.party ? ' party' : '') + (s.hostile ? ' hostile' : '');
        e.label.innerHTML = '';
        e.label.appendChild(document.createTextNode(name + (s.fav ? ' ★' : '')));
        if (s.act && dist < 8) e.label.appendChild(h('div', { style: { fontSize: '10px', color: '#aaa' } }, s.act));
        if (s.hp !== undefined && s.hp < 0.999) e.label.appendChild(h('div', { class: 'hp' }, h('div', { style: { width: (s.hp * 100) + '%' } })));
      }
      e.label.style.left = (v.x * w2 + w2) + 'px'; e.label.style.top = (-v.y * h2 + h2) + 'px';
      e.label.style.opacity = tagA;
      e.label.style.display = '';
      e.labelFrame = lc.frame;
    }
    const bubA = wantBubble ? clamp((sp.until - now) * 1.5, 0, 1) * seen : 0;
    if (bubA > 0.01) {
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
      e.bubble.style.opacity = bubA;
      e.bubbleFrame = lc.frame;
    }
  }

  // can the camera see this person's head? 0..1, faded. Two lines through the blocks - to the top of the head and to
  // the mouth - and seen if either is clear. Tested again every SIGHT_DT or so (each person at their own moment, so the
  // tests spread over the frames), at once after a camera jump or when they come back into view.
  _seen(e, st, lc) {
    const back = e.sightFrame !== lc.frame - 1;               // not looked at last frame (out of view, out of range)
    e.sightFrame = lc.frame;
    if (back || lc.jumped || !(lc.now < e.sightAt)) {
      const c = lc.camera.position, [a, b] = this._headPoints(e, st), w = this.game.world;
      e.seen = lineClear(w, c.x, c.y, c.z, a.x, a.y, a.z, lc.cutY) || lineClear(w, c.x, c.y, c.z, b.x, b.y, b.z, lc.cutY);
      e.headDist = c.distanceTo(a);
      e.sightAt = lc.now + SIGHT_DT * (0.75 + Math.random() * 0.5);
      if (back || lc.jumped || e.seenF === undefined) e.seenF = e.seen ? 1 : 0;   // (no fading from a stale state)
    }
    const k = Math.min(1, lc.dt / FADE);
    e.seenF = e.seen ? Math.min(1, e.seenF + k) : Math.max(0, e.seenF - k);
    return e.seenF;
  }

  // the top of a person's head and their mouth, in the world (from the head joint, so sitting, kneeling or lying
  // people are looked at where their head really is)
  _headPoints(e, st) {
    const out = this._hp || (this._hp = [new THREE.Vector3(), new THREE.Vector3()]);
    const head = e.model && e.model.j && e.model.j.head;
    if (head) {
      head.updateWorldMatrix(true, false);
      head.localToWorld(out[0].set(0, 7.4, 0));               // (skin pixels: the head is 8 high, its face at -z)
      head.localToWorld(out[1].set(0, 2.4, -4.3));
    } else {
      const hgt = this.apps.get(e.id)?.h || 1.7;
      out[0].set(st.pos[0], st.pos[1] + hgt * 0.97, st.pos[2]);
      out[1].set(st.pos[0], st.pos[1] + hgt * 0.86, st.pos[2]);
    }
    return out;
  }

  // pick the person or animal under the crosshair (ray vs capsule); things lying on the ground are not picked - they
  // are walked over, never clicked, and must not stand between the crosshair and the block behind them
  pick(origin, dir, maxDist = 6) {
    let best = null;
    for (const e of this.map.values()) {
      if (!e.pos || !e.last || e.last.type === 'item') continue;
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

// ----------------------------------------------------------------------------- item physics (the server's, in step)
// what a thrown thing lands on - sentient/sim/entities.py _solid: solid blocks but the thin ones; unloaded ground holds
const THIN = new Set(['carpet', 'layer', 'door', 'fence', 'pane', 'gate', 'torch', 'sign']);
function itemSolid(w, x, y, z) {
  const id = w.get(x, y, z);
  if (id === undefined || id === null || id < 0) return true;
  return id > 0 && !!T.solid && !!T.solid[id] && !THIN.has(T.shape[id]);
}

// the height of the top of what a falling thing lands on in a (solid) cell: 1 for a full block, 0.5 for a bottom slab...
function itemTop(w, x, y, z) {
  const id = w.get(x, y, z);
  if (!(id > 0)) return 1;
  const t = topHeight(id, w.getMeta ? w.getMeta(x, y, z) : 0);
  return t === null ? 1 : t;
}

// A thrown item flying on its own, in the server's 50 ms steps (ItemEntity.step) - landing on the top of what it
// falls onto - and drawn between the step just made and the next one (worked out a step ahead), so it moves smoothly
// at any frame rate from the moment it leaves the hand.
const ITEM_DT = 0.05;
export class ItemSim {
  constructor(pos, vel, w) {
    this.p0 = pos.slice();
    this.p = pos.slice(); this.prev = pos.slice(); this.v = vel.slice();
    this.acc = 0; this.rest = false; this.steps = 0;
    if (w) this.step(w);
  }

  advance(w, dt) {
    this.acc += Math.min(dt, 0.5);
    while (this.acc >= ITEM_DT) {
      this.acc -= ITEM_DT;
      this.prev = this.p.slice();
      if (w) this.step(w);
    }
  }

  // drawn: between the step made and the next one
  at() {
    const k = this.acc / ITEM_DT;
    return [lerp(this.prev[0], this.p[0], k), lerp(this.prev[1], this.p[1], k), lerp(this.prev[2], this.p[2], k)];
  }

  step(w) {
    const p = this.p, v = this.v, dt = ITEM_DT;
    this.steps++;
    const solid = (x, y, z) => itemSolid(w, Math.floor(x), Math.floor(y), Math.floor(z));
    if (this.rest && !solid(p[0], p[1] - 0.05, p[2])) this.rest = false;
    if (this.rest || this.steps > 1200) return;
    v[1] -= GRAV * dt;
    for (const ax of [0, 2]) {
      const np = p.slice();
      np[ax] += v[ax] * dt;
      if (solid(np[0], np[1], np[2])) v[ax] *= -0.25; else p[ax] = np[ax];
    }
    const ny = p[1] + v[1] * dt;
    if (v[1] < 0) {
      const land = this._landing(w, ny);
      if (land !== null) {
        // down on the top of what it hit, in that step (a slab's top too, as the server has it)
        p[1] = land; v[1] = 0; v[0] *= 0.5; v[2] *= 0.5;
        if (Math.abs(v[0]) + Math.abs(v[2]) < 0.05) { v[0] = v[2] = 0; this.rest = true; }
      } else p[1] = ny;
    } else if (solid(p[0], ny, p[2])) v[1] *= -0.25;   // up against a ceiling
    else p[1] = ny;
    v[0] *= 1 - 2 * dt; v[2] *= 1 - 2 * dt;
  }

  // sentient/sim/entities.py ItemEntity._landing: the top of the first solid thing in the cells passed through on the
  // way down to ny (a fast fall crosses more than one), or null; one already inside a block stays where it is
  _landing(w, ny) {
    const p = this.p, x = p[0], y = p[1], z = p[2];
    const bx = Math.floor(x), bz = Math.floor(z);
    for (let cy = Math.floor(y); cy >= Math.floor(ny); cy--) {
      if (!itemSolid(w, bx, cy, bz)) continue;
      const surf = cy + itemTop(w, bx, cy, bz);
      if (surf > y + 1e-6) return itemSolid(w, bx, Math.floor(y - 0.01), bz) ? Math.floor(y) + 0.001 : y;
      if (ny < surf) return surf + 0.001;
      return null;
    }
    return null;
  }
}
