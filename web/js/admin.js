// The overseer's view (F6): a top-down camera with a cutaway, an inspect / drag tool for people and animals, world
// controls and the full NPC control panel. The NPC notices everything done to it (the server makes it react).
//
// Going in and coming back are one camera flight, not a cut: the camera rises out of your eyes along a gentle arc to
// its place behind and above you, turning to look down at where you stood, its field of view narrowing, while the
// floors above you peel away (the cutaway sinks from the sky to its level) and the arm in your hand drops out of sight;
// F6 again (or the Live button) flies it back into your eyes the same way, and you are already free to look about as
// it lands. Pressing F6 in mid-flight turns the flight round from wherever the camera is. The tools slide in and out
// with it, the first-person HUD tucks itself away, and the iris of the view turns once (ui.js setOverseer).
import * as THREE from 'three';
import { h, clear, panel, clamp, titleCase } from './util.js';
import { slotContent } from './ui.js';
import { icon } from './icons.js';
import { keyName } from './input.js';
import { uiConfirm } from './dialog.js';

const SLOTS = ['hat', 'face', 'jacket', 'inner_top', 'outer_top', 'inner_bottom', 'outer_bottom', 'feet_inner', 'feet_outer'];
const FLY_IN = 1.05, FLY_OUT = 0.9;          // seconds: the camera's flight out of your eyes, and back into them
const CUT_SKY = 48;                          // the cutaway starts (and ends) this far above its level
const SPEEDS = [['0', 'pause', 'Pause the world'], ['1', 'play', 'Normal speed'], ['5', 'fast', 'Five times as fast'],
  ['20', 'faster', 'Twenty times as fast'], ['60', 'fastest', 'Sixty times as fast']];

const ease = (k) => (k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2);          // in and out, cubic
const easeSine = (k) => -(Math.cos(Math.PI * k) - 1) / 2;

export class Admin {
  constructor(game) {
    this.game = game;
    this.active = false;
    this.camera = new THREE.PerspectiveCamera(55, 1, 0.08, 1500);
    this.focus = new THREE.Vector3();
    this.dist = 28; this.yaw = 0.6; this.pitch = 0.95;
    this.tool = 'inspect';
    this.selected = null;
    this.dragging = null;
    this.cut = true;
    this.cutLevel = 0;
    this.cutNow = 9999;          // the cutaway as drawn this frame (sinking in from the sky, rising out again)
    this.els = null;
    this.inspectData = null;
    this.fly = null;             // the camera's flight: {dir: 1 out of your eyes / -1 back into them, t, dur, from: {pos, q, fov}}
    this._m = new THREE.Matrix4();
    this._up = new THREE.Vector3(0, 1, 0);
    this._to = { pos: new THREE.Vector3(), q: new THREE.Quaternion(), fov: 55 };
  }

  // the admin camera is the one drawn: in the view, or flying to or from it
  get camOn() { return this.active || !!this.fly; }
  viewCamera() { return this.camOn ? this.camera : this.game.camera; }
  // the cutaway as it is this frame (Infinity: none) - people and labels above it are hidden
  cutAt() { return this.cut && this.camOn ? this.cutNow : Infinity; }
  // how far the arm in your hand has dropped out of sight (0: in view, 1: gone)
  armDrop() {
    if (!this.fly) return this.active ? 1 : 0;
    const k = clamp(this.fly.t / this.fly.dur);
    return this.fly.dir > 0 ? clamp(k / 0.4) : 1 - clamp((k - 0.55) / 0.45);
  }

  toggle() { this.active ? this.disable() : this.enable(); }

  enable() {
    const g = this.game;
    if (this.active) return;
    // from your eyes - or, turned round in mid-flight, from wherever the camera is now
    const from = this.fly ? this._pose(this.camera) : this._pose(g.camera);
    const fresh = !this.fly;
    this.active = true;
    g.ui.closeAll();
    g.input.uiMode = true;
    g.input.unlock();
    if (fresh) {
      const p = g.player.pos;
      this.focus.set(p[0], p[1] + 1, p[2]);
      this.yaw = g.player.yaw;                 // behind you, looking the way you were looking
      this.pitch = 0.95;
      this.cutLevel = Math.floor(p[1]) + 3;
      this.cutNow = this.cutLevel + CUT_SKY;
    }
    this.fly = { dir: 1, t: 0, dur: FLY_IN, from };
    document.body.classList.add('admin');
    g.ui.clickToPlay(false);
    this._build();
    this._bind();
    g.ui.setOverseer(true);
    if (g.audio && g.audio.open) g.audio.open();
    g.ui.notify('system', 'Overseer view: drag with the right mouse to turn, the middle to pan, the wheel to zoom, WASD to move. '
      + this._key() + ' or the Live button to return.');
  }

  disable(silent) {
    if (!this.active) return;
    this.active = false;
    document.body.classList.remove('admin');
    this._dropEls(!silent);
    if (this._unbind) this._unbind();
    this._unbind = null;
    clearInterval(this._poll);
    this.selected = null;
    this.dragging = null;
    if (silent) { this._landed(); return; }           // (the game is closing: no flight)
    this.fly = { dir: -1, t: 0, dur: FLY_OUT, from: this._pose(this.camera) };
    this.game.ui.setOverseer(false);
    if (this.game.audio && this.game.audio.open) this.game.audio.open();
    this.game.onUIClosed();                           // (the pointer comes back now: you can look about as it lands)
  }

  _key() { return keyName(((this.game.settings.controls.keys || {}).admin || [])[0] || 'F6'); }

  // the flight is over and you are back in your eyes: no cutaway, everyone visible
  _landed() {
    this.fly = null;
    this.cutNow = 9999;
    const sh = this.game.world.materials && this.game.world.materials.shared;
    if (sh && sh.uCut) sh.uCut.value = 9999;
    for (const e of this.game.entities.map.values()) if (e.obj) e.obj.visible = true;
  }

  _pose(cam) { return { pos: cam.position.clone(), q: cam.quaternion.clone(), fov: cam.fov }; }

  // the tools, the bar and the banner slide away (or go at once when the game is closing)
  _dropEls(animate) {
    const els = this.els;
    this.els = null;
    if (!els) return;
    for (const e of Object.values(els)) {
      if (!e || !e.remove) continue;
      if (animate) { e.classList.add('adm-leaving'); setTimeout(() => e.remove(), 420); } else e.remove();
    }
  }

  _build() {
    const g = this.game;
    const root = document.getElementById('ui');
    for (const el of document.querySelectorAll('#admintools, #adminbar, .adm-banner, #adminpanel')) el.remove();   // (still leaving from before)
    const tools = h('div', { id: 'admintools' });
    const addTool = (k, ic, label) => {
      const el = h('div', { class: 'tool' + (this.tool === k || (k === 'cut' && this.cut) ? ' active' : ''), 'data-tool': k }, icon(ic), h('span', { class: 'tl' }, label));
      el.addEventListener('click', () => {
        if (k === 'cut') { this.cut = !this.cut; el.classList.toggle('active', this.cut); return; }
        if (k === 'home') { const p = g.player.pos; this.focus.set(p[0], p[1] + 1, p[2]); this.cutLevel = Math.floor(p[1]) + 3; return; }
        this.tool = k;
        for (const t of tools.querySelectorAll('.tool[data-tool=inspect], .tool[data-tool=drag]')) t.classList.toggle('active', t.dataset.tool === k);
      });
      tools.appendChild(el);
    };
    addTool('inspect', 'inspect', 'Inspect: click a person or an animal');
    addTool('drag', 'hand', 'Drag: carry people or animals about');
    tools.appendChild(h('div', { class: 'sep' }));
    addTool('cut', 'cutaway', 'Cutaway: hide the floors above');
    addTool('home', 'locate', 'Back to where you stand');
    const sel = (opts, cb, cur) => { const s = h('select', {}, opts.map(([v, l]) => h('option', { value: v, selected: String(cur) === String(v) }, l))); s.addEventListener('change', () => cb(s.value)); s.addEventListener('keydown', (e) => e.stopPropagation()); return s; };
    const send = (m) => g.link.send(Object.assign({ t: 'admin' }, m));
    const grp = (ic, label, ...kids) => h('div', { class: 'grp' }, h('span', { class: 'gl' }, icon(ic), label), ...kids);
    // time: the speed buttons and the hour of the day
    this.speedBtns = SPEEDS.map(([v, ic, tip]) => {
      const b = h('button', { title: tip, 'data-v': v }, icon(ic));
      b.addEventListener('click', () => { if (v === '0') send({ op: 'pause', on: true }); else { send({ op: 'pause', on: false }); send({ op: 'scale', v: +v }); } });
      return b;
    });
    const hour = h('input', { type: 'range', class: 'hour', min: 0, max: 23.9, step: 0.25, value: 12 });
    const hourV = h('span', { class: 'hourv' }, '12:00');
    const showHour = (v) => { hourV.textContent = String(Math.floor(v)).padStart(2, '0') + ':' + String(Math.round((v % 1) * 60)).padStart(2, '0'); };
    hour.addEventListener('input', () => showHour(+hour.value));
    hour.addEventListener('change', () => send({ op: 'time', hour: +hour.value, forward: false }));
    const cl = g.env && g.env.clock;
    if (cl && typeof cl.tod === 'number') { hour.value = String(Math.round(cl.tod * 24 * 4) / 4); showHour(+hour.value); }
    const give = h('input', { type: 'text', placeholder: 'give item id...', list: 'itemlist', style: { width: '140px' } });
    give.addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Enter') { send({ op: 'give', k: give.value.trim(), n: 16 }); give.value = ''; } });
    const dl = h('datalist', { id: 'itemlist' }, Object.keys(g.reg.items).slice(0, 2000).map((k) => h('option', { value: k })), Object.keys(g.reg.clothes).map((k) => h('option', { value: 'cloth:' + k })));
    const btn = (ic, label, fn, tip) => h('button', { class: 'btn small', title: tip || label, onclick: fn }, icon(ic), label);
    const bar = h('div', { id: 'adminbar' },
      grp('hourglass', 'Time', h('div', { class: 'speed' }, this.speedBtns), hour, hourV),
      grp('spring', 'Season',
        sel([['', 'Calendar'], ['0', 'Spring'], ['1', 'Summer'], ['2', 'Autumn'], ['3', 'Winter']], (v) => send({ op: 'season', i: v === '' ? null : +v }), ''),
        sel([['', 'Seasons run'], ['0', 'Lock spring'], ['1', 'Lock summer'], ['2', 'Lock autumn'], ['3', 'Lock winter']], (v) => send({ op: 'season_lock', i: v === '' ? null : +v }), '')),
      grp('cloud_sun', 'Weather', sel([['auto', 'Natural'], ['clear', 'Clear'], ['overcast', 'Overcast'], ['rain', 'Rain'], ['storm', 'Storm'], ['snow', 'Snow'], ['blizzard', 'Blizzard'], ['fog', 'Fog']], (v) => g.link.send({ t: 'weather_set', kind: v, seconds: 1200 }), 'auto')),
      btn('bright', 'Bright night', () => send({ op: 'bright_night', on: !g.env.clock?.bright_night }), 'Nights stay light enough to see'),
      btn('fly', 'Fly', () => { g.player.fly = !g.player.fly; g.ui.notify('system', 'Fly ' + (g.player.fly ? 'on' : 'off')); }),
      btn('god', 'God', () => send({ op: 'god', on: !(g.hud && g.hud.god) }), 'God mode: nothing can hurt you'),
      btn('heal', 'Heal', () => send({ op: 'heal' })),
      btn('coin', '+¤500', () => send({ op: 'money', v: 500 }), 'Five hundred into your purse'),
      grp('crate', 'Give', give, dl),
      grp('paw', 'Spawn', sel([['', 'Spawn...'], ...Object.keys(g.reg.species).map((k) => [k, titleCase(k)])], (v) => { if (v) send({ op: 'spawn', sp: v }); }, '')),
      grp('spark', 'Event', sel([['', 'Event...'], ...['festival', 'raid', 'plague', 'boom', 'crash', 'storm', 'demand', 'plot', 'settlers', 'scandal', 'caravan', 'ceo'].map((k) => [k, titleCase(k)])], (v) => { if (v) send({ op: 'event', kind: v }); }, '')),
      btn('portal', 'Teleport here', () => { const f = this.focus; g.link.send({ t: 'admin', op: 'tp', pos: [f.x, this._groundAt(f.x, f.z) + 0.05, f.z] }); }, 'Move yourself to the middle of the view'));
    const banner = h('div', { class: 'adm-banner' }, icon('overseer'), 'Overseer view', h('span', { class: 'k' }, this._key()));
    root.appendChild(tools); root.appendChild(bar); root.appendChild(banner);
    this.els = { tools, bar, banner, panel: null };
    this._speedKey = null;
  }

  // the speed button lit for the speed the world runs at
  _speeds() {
    if (!this.speedBtns) return;
    const c = this.game.env && this.game.env.clock;
    if (!c) return;
    const v = c.paused ? '0' : String(Math.round(c.scale || 1));
    if (v === this._speedKey) return;
    this._speedKey = v;
    for (const b of this.speedBtns) b.classList.toggle('on', b.dataset.v === v);
  }

  _groundAt(x, z) {
    const w = this.game.world;
    for (let y = 127; y > 0; y--) { const id = w.get(Math.floor(x), y, Math.floor(z)); if (id > 0 && this.game.reg.blocks[id].solid) return y + 1; }
    return 64;
  }

  _bind() {
    const c = this.game.canvas;
    let rot = null, pan = null;
    const md = (e) => {
      if (!this.active) return;
      if (e.button === 2) rot = [e.clientX, e.clientY, this.yaw, this.pitch];
      else if (e.button === 1) pan = [e.clientX, e.clientY, this.focus.clone()];
      else if (e.button === 0) this._click(e);
    };
    const mm = (e) => {
      if (!this.active) return;
      if (rot) { this.yaw = rot[2] - (e.clientX - rot[0]) * 0.006; this.pitch = clamp(rot[3] + (e.clientY - rot[1]) * 0.006, 0.15, 1.5); }
      if (pan) {
        const dx = (e.clientX - pan[0]) * this.dist * 0.0025, dz = (e.clientY - pan[1]) * this.dist * 0.0025;
        this.focus.x = pan[2].x - (Math.cos(this.yaw) * dx + Math.sin(this.yaw) * dz);
        this.focus.z = pan[2].z - (-Math.sin(this.yaw) * dx + Math.cos(this.yaw) * dz);
      }
      if (this.dragging) this._dragMove(e);
    };
    const mu = (e) => {
      rot = null; pan = null;
      if (this.dragging && e.button === 0) this._dragEnd(e);
    };
    const wh = (e) => { if (!this.active) return; this.dist = clamp(this.dist * (e.deltaY > 0 ? 1.12 : 0.89), 4, 160); };
    c.addEventListener('mousedown', md); window.addEventListener('mousemove', mm); window.addEventListener('mouseup', mu); c.addEventListener('wheel', wh);
    this._unbind = () => { c.removeEventListener('mousedown', md); window.removeEventListener('mousemove', mm); window.removeEventListener('mouseup', mu); c.removeEventListener('wheel', wh); };
  }

  _ray(e) {
    const r = this.game.canvas.getBoundingClientRect();
    const ndc = new THREE.Vector2(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    const rc = new THREE.Raycaster();
    rc.setFromCamera(ndc, this.camera);
    return rc.ray;
  }

  _click(e) {
    const ray = this._ray(e);
    const hit = this.game.entities.pick(ray.origin, ray.direction, 200);
    if (this.tool === 'drag' && hit && hit.e.last.type !== 'item') {
      this.dragging = { id: hit.e.id, e: hit.e };
      return;
    }
    if (hit && hit.e.last.type === 'npc') {
      this.selected = hit.e.id;
      this.game.link.send({ t: 'npc_inspect', id: hit.e.id });
      clearInterval(this._poll);
      this._poll = setInterval(() => { if (this.active && this.selected) this.game.link.send({ t: 'npc_inspect', id: this.selected }); }, 1500);
    } else if (hit && hit.e.last.type === 'creature') {
      this.game.creatureMenu(hit.e);
    } else {
      const b = this.game.world.raycast(ray.origin, ray.direction, 300);
      if (b) { this.focus.set(b.point[0], b.point[1], b.point[2]); this.cutLevel = b.y + 3; }
    }
  }

  _dragMove(e) {
    const ray = this._ray(e);
    const b = this.game.world.raycast(ray.origin, ray.direction, 300);
    if (!b) return;
    const pos = [b.point[0], b.y + 1.02, b.point[2]];
    if (b.face !== 1) pos[1] = b.y + 1.02;
    this.dragging.last = pos;
    this.game.link.send({ t: 'npc_drag', id: this.dragging.id, pos: [pos[0], pos[1] + 0.8, pos[2]] });
  }

  _dragEnd() {
    const d = this.dragging;
    this.dragging = null;
    if (d.last) this.game.link.send({ t: 'npc_drag', id: d.id, pos: d.last, release: true });
  }

  // ------------------------------------------------------------------ NPC control panel
  onInspect(data) {
    if (!this.active || !data || data.error || !this.els) return;
    this.inspectData = data;
    if (this.els.panel && this.els.panel.dataset.id === data.id) { this._refreshPanel(data); return; }
    if (this.els.panel) this.els.panel.remove();
    const p = panel(data.name, { id: 'adminpanel', icon: 'overseer' });
    p.dataset.id = data.id;
    p.closeBtn.addEventListener('click', () => {
      p.classList.add('adm-leaving');
      setTimeout(() => p.remove(), 420);
      if (this.els) this.els.panel = null;
      this.selected = null;
      clearInterval(this._poll);
    });
    document.getElementById('ui').appendChild(p);
    this.els.panel = p;
    this._buildPanel(p, data);
  }

  _buildPanel(p, d) {
    const g = this.game;
    const b = clear(p.body);
    const send = (op, extra) => g.link.send(Object.assign({ t: 'npc_admin', id: d.id, op }, extra || {}));
    const stop = (el) => { el.addEventListener('keydown', (e) => e.stopPropagation()); return el; };
    const age = stop(h('input', { type: 'number', value: Math.floor(d.age), min: 0, max: 120, style: { width: '70px' } }));
    const god = h('input', { type: 'checkbox', checked: !!d.god });
    god.addEventListener('change', () => send('god', { on: god.checked }));
    // Pause meters: their needs stop wearing down (they can still improve). Not God mode: no protection, no
    // healing, and the person feels nothing about it.
    const pause = h('input', { type: 'checkbox', checked: !!d.paused });
    pause.addEventListener('change', () => send('pause_meters', { on: pause.checked }));
    // only the food and water meters: they never get hungry or thirsty (everything else runs as normal)
    const nofood = h('input', { type: 'checkbox', checked: !!d.no_food });
    nofood.addEventListener('change', () => send('no_food', { on: nofood.checked }));
    b.appendChild(h('div', { class: 'row', style: { flexWrap: 'wrap' } }, h('label', {}, 'Age'), age, h('button', { class: 'btn small primary', onclick: () => send('set_age', { age: +age.value }) }, icon('check'), 'Apply'),
      h('label', { style: { marginLeft: '10px' } }, god, ' God mode'),
      h('label', { style: { marginLeft: '10px' }, title: 'Freeze hunger, thirst, tiredness and other needs where they are (they can still get better). Not God mode.' }, pause, ' Pause meters'),
      h('label', { style: { marginLeft: '10px' }, title: 'Switch off only their food and water meters: they never get hungry or thirsty. Everything else runs as normal.' }, nofood, ' No hunger/thirst')));
    if (d.sex === 'f' && (d.age ?? 0) >= 18 && d.alive !== false) {
      // pregnancy (adult women): on/off and how far along; the belly, gait and the birth at term all follow
      const month = (f) => (f === null || f === undefined ? '' : 'month ' + Math.min(9, Math.floor(f * 9) + 1) + ' of 9');
      const preg = h('input', { type: 'checkbox', checked: d.preg !== null && d.preg !== undefined });
      const stage = stop(h('input', { type: 'range', min: 0, max: 99, value: Math.round((d.preg || 0) * 100), style: { width: '150px', verticalAlign: 'middle' } }));
      const lbl = h('span', { class: 'muted', style: { marginLeft: '6px' } }, month(d.preg));
      const apply = () => { send('pregnancy', { on: preg.checked, stage: +stage.value / 100 }); lbl.textContent = preg.checked ? month(+stage.value / 100) : ''; };
      preg.addEventListener('change', apply);
      stage.addEventListener('input', () => { lbl.textContent = month(+stage.value / 100); });
      stage.addEventListener('change', () => { if (preg.checked) apply(); });
      b.appendChild(h('div', { class: 'row', style: { flexWrap: 'wrap', marginTop: '6px', alignItems: 'center' } },
        h('label', {}, preg, ' Pregnant'), h('span', { style: { marginLeft: '12px' } }, 'Stage '), stage, lbl));
    }
    // what they make of their situation: on a chain, held captive (how sure, how frantic, how much hope is left)
    const cap = d.captive;
    if (d.collar || (cap && (cap.b || 0) > 0.05)) {
      const bits = [];
      if (d.collar) bits.push('Wearing the NPC Collar');
      if (cap && (cap.b || 0) > 0.05) {
        bits.push(`Believes they are ${cap.kind === 'trapped' ? 'trapped' : 'held captive'}: ${Math.round(cap.b * 100)}%`);
        bits.push(`frantic ${Math.round((cap.frantic || 0) * 100)}%`, `hope ${Math.round((cap.hope ?? 1) * 100)}%`);
        if (cap.tries) bits.push(`${Math.round(cap.tries)} tries to get out`);
      }
      b.appendChild(h('div', { class: 'row muted', style: { flexWrap: 'wrap', marginTop: '6px', color: '#ffb48a' } }, icon('lock'), bits.join(' · ')));
    }
    b.appendChild(h('div', { class: 'row', style: { flexWrap: 'wrap', marginTop: '8px' } },
      h('button', { class: 'btn small', onclick: () => send('heal') }, icon('heal'), 'Heal'), h('button', { class: 'btn small', onclick: () => send('teleport_player') }, icon('portal'), 'Bring to me'),
      h('button', { class: 'btn small', onclick: () => { const e = g.entities.map.get(d.id); if (e && e.pos) this.focus.set(e.pos[0], e.pos[1] + 1, e.pos[2]); } }, icon('target'), 'Focus'),
      h('button', { class: 'btn small danger', onclick: async () => { if (await uiConfirm('Kill ' + d.name + '? They die, and the world goes on without them.', { title: 'Kill', ok: 'Kill', okIcon: 'skull', danger: true, icon: 'skull' })) send('kill'); } }, icon('skull'), 'Kill')));
    const cmd = stop(h('input', { type: 'text', placeholder: 'Command / inner voice (e.g. "go home and sleep")', style: { flex: 1 } }));
    cmd.addEventListener('keydown', (e) => { if (e.key === 'Enter' && cmd.value.trim()) { send('command', { text: cmd.value.trim() }); cmd.value = ''; } });
    b.appendChild(h('h3', {}, 'Full control'));
    b.appendChild(h('div', { class: 'row' }, cmd, h('button', { class: 'btn small primary', onclick: () => { if (cmd.value.trim()) { send('command', { text: cmd.value.trim() }); cmd.value = ''; } } }, icon('chat'), 'Send')));
    this.live = h('div');
    b.appendChild(this.live);
    this._refreshPanel(d);
  }

  _refreshPanel(d) {
    const g = this.game;
    const send = (op, extra) => g.link.send(Object.assign({ t: 'npc_admin', id: d.id, op }, extra || {}));
    const b = clear(this.live);
    b.appendChild(h('div', { class: 'muted' }, `${titleCase(d.profession || '')} • ${d.town || ''} • ${d.activity || ''}`));
    const minor = (d.age ?? 30) < 18;
    b.appendChild(h('h3', {}, minor ? 'Clothing (children\'s clothing can\'t be changed)' : 'Clothing (click to take off / put on; the hat slot shows or hides the hair under it)'));
    const of = h('div', { class: 'slots', style: { gridTemplateColumns: 'repeat(5, 46px)' } });
    for (const s of SLOTS) {
      const it = (d.outfit || {})[s];
      const el = h('div', { class: 'slot' + (it ? '' : ' empty-slot') + (minor ? ' locked' : ''), 'data-hint': s.replace('_', ' '), title: minor ? (it ? it.name : '') : it ? 'Remove ' + it.name : 'Put on a ' + s.replace('_', ' ') + ' from their inventory' });
      if (it) for (const c of slotContent(g, it)) el.appendChild(c);
      if (!minor) el.addEventListener('click', () => send('toggle_slot', { slot: s }));
      of.appendChild(el);
    }
    b.appendChild(of);
    b.appendChild(h('h3', {}, 'Inventory'));
    const inv = h('div', { class: 'slots', style: { gridTemplateColumns: 'repeat(7, 46px)' } });
    ((d.inv && d.inv.slots) || []).forEach((it, i) => {
      const el = h('div', { class: 'slot' + (it ? '' : ' empty-slot'), title: it ? 'Click to remove' : '' });
      if (it) { for (const c of slotContent(g, it)) el.appendChild(c); el.addEventListener('click', () => send('remove_item', { slot: i })); el.onmouseenter = () => g.ui.showTip(it, undefined, el); el.onmouseleave = () => g.ui.hideTip(); }
      inv.appendChild(el);
    });
    b.appendChild(inv);
    const giveIn = h('input', { type: 'text', placeholder: 'give item id', list: 'itemlist', style: { width: '170px' } });
    giveIn.addEventListener('keydown', (e) => { e.stopPropagation(); if (e.key === 'Enter') { send('give_item', { item: giveIn.value.trim(), n: 1 }); giveIn.value = ''; } });
    const money = h('input', { type: 'number', value: Math.round(d.wallet || 0), style: { width: '90px' } });
    money.addEventListener('keydown', (e) => e.stopPropagation());
    b.appendChild(h('div', { class: 'row', style: { marginTop: '6px' } }, giveIn, h('button', { class: 'btn small', onclick: () => { send('give_item', { item: giveIn.value.trim(), n: 1 }); giveIn.value = ''; } }, icon('gift'), 'Give'),
      money, h('button', { class: 'btn small', onclick: () => send('set_money', { value: +money.value }) }, icon('coin'), 'Set ¤')));
    b.appendChild(h('h3', {}, 'Needs'));
    const needs = Object.assign({}, d.needs || {}, { hunger: d.vitals?.hunger, thirst: d.vitals?.thirst, energy: d.vitals?.energy });
    for (const [k, v] of Object.entries(needs)) {
      if (v === undefined) continue;
      const r = h('input', { type: 'range', min: 0, max: 1, step: 0.05, value: v, style: { width: '160px' } });
      r.addEventListener('change', () => send('set_need', { need: k, value: +r.value }));
      b.appendChild(h('div', { class: 'meter' }, h('span', { class: 'ml' }, k), r, h('span', { class: 'mv' }, Math.round(v * 100))));
    }
    b.appendChild(h('h3', {}, 'Emotions'));
    b.appendChild(h('div', {}, Object.entries(d.emotions || {}).filter(([, v]) => v > 0.03).sort((a, c) => c[1] - a[1]).map(([k, v]) => h('span', { class: 'tag' }, `${k} ${Math.round(v * 100)}`))));
    const em = h('div', { class: 'row', style: { flexWrap: 'wrap', marginTop: '4px' } }, ['joy', 'sadness', 'anger', 'fear', 'surprise', 'affection', 'shame', 'curiosity'].map((k) =>
      h('button', { class: 'btn small', onclick: () => send('set_emotion', { emotion: k, value: 0.7 }) }, icon('plus'), k)));
    b.appendChild(em);
    b.appendChild(h('h3', {}, 'Awareness — what they think right now'));
    for (const t of (d.thoughts || []).slice(-6).reverse()) b.appendChild(h('div', { class: 'muted' }, '“' + t[1] + '”'));
    b.appendChild(h('h3', {}, 'Vitals'));
    const v = d.vitals || {};
    b.appendChild(h('div', { class: 'kv mono' }, 'HR', v.hr, 'BP', v.bp, 'SpO₂', v.spo2, 'Temp', v.temp, 'Blood', `${v.blood}/${v.blood_max}`, 'Pain', v.pain, 'Conscious', v.conscious));
  }

  // ------------------------------------------------------------------ per frame (while the admin camera is drawn)
  update(dt) {
    const g = this.game, input = g.input;
    if (this.active) {
      const sp = this.dist * 0.9 * dt;
      const fx = Math.sin(this.yaw), fz = Math.cos(this.yaw);
      let mx = 0, mz = 0;
      if (input.isDown('forward')) { mx -= fx; mz -= fz; }
      if (input.isDown('back')) { mx += fx; mz += fz; }
      if (input.isDown('left')) { mx -= fz; mz += fx; }
      if (input.isDown('right')) { mx += fz; mz -= fx; }
      this.focus.x += mx * sp; this.focus.z += mz * sp;
      if (input.isDown('jump')) { this.focus.y += sp; this.cutLevel = Math.floor(this.focus.y) + 2; }
      if (input.isDown('crouch')) { this.focus.y -= sp; this.cutLevel = Math.floor(this.focus.y) + 2; }
      // follow the selected NPC gently
      if (this.selected && !this.dragging) {
        const e = g.entities.map.get(this.selected);
        if (e && e.pos && this._follow) this.focus.lerp(new THREE.Vector3(e.pos[0], e.pos[1] + 1, e.pos[2]), 1 - Math.exp(-dt * 2));
      }
      this._speeds();
    }
    const cam = this.camera;
    cam.aspect = window.innerWidth / window.innerHeight;
    // the overseer's place: dist back from the focus at the yaw and pitch, looking at it
    const d = this.dist, to = this._to;
    to.pos.set(this.focus.x + Math.sin(this.yaw) * Math.cos(this.pitch) * d, this.focus.y + Math.sin(this.pitch) * d, this.focus.z + Math.cos(this.yaw) * Math.cos(this.pitch) * d);
    this._m.lookAt(to.pos, this.focus, this._up);
    to.q.setFromRotationMatrix(this._m);
    to.fov = 55;
    let cut = this.cutLevel;
    if (this.fly) {
      const f = this.fly;
      f.t += dt;
      const k = clamp(f.t / f.dur), e = ease(k), eo = easeSine(k);
      // out of your eyes to the overseer's place - or from there back to your eyes, wherever they are now
      const goal = f.dir > 0 ? to : this._pose(g.camera);
      cam.position.lerpVectors(f.from.pos, goal.pos, e);
      cam.position.y += Math.sin(Math.PI * e) * Math.min(9, f.from.pos.distanceTo(goal.pos) * 0.2);       // a gentle arc
      cam.quaternion.slerpQuaternions(f.from.q, goal.q, eo);
      cam.fov = f.from.fov + (goal.fov - f.from.fov) * e;
      // the floors above come away as the camera rises (and close over again as it comes down)
      cut = f.dir > 0 ? this.cutLevel + CUT_SKY * (1 - e) : this.cutLevel + CUT_SKY * e;
      if (k >= 1) {
        if (f.dir < 0) { cam.updateProjectionMatrix(); this._landed(); return; }
        this.fly = null;
      }
    } else {
      cam.position.copy(to.pos);
      cam.quaternion.copy(to.q);
      cam.fov = to.fov;
    }
    cam.updateProjectionMatrix();
    cam.updateMatrixWorld();
    this.cutNow = cut;
    g.world.materials.shared.uCut.value = this.cut ? cut : 9999;
    // hide entity models above the cutaway
    const cy = this.cutAt();
    for (const e of g.entities.map.values()) if (e.obj) e.obj.visible = cy === Infinity || !e.pos || e.pos[1] < cy + 0.5;
  }
}
