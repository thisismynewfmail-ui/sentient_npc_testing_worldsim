// The NPC Display Stand's settings panel (right-click, E or X on the plate; "Field settings" in a held person's menu):
// docked on the right with the world still in view. Who is held and for how long, what they are doing, and a live
// Comfort meter worked out by the very formula the person feels (display_pose.js strain, on the values the field can
// really reach here); every setting of the field with its range and unit - motion, restraint, the field's light -
// applied live (a local preview at once, sent to the server at most every 160 ms while dragging and once more on
// release); presets (built-in and your own), Face me, Reset, Release (asks first). Two panels on the same stand stay in
// step (a control being dragged is never overwritten by the other's echo). Escape closes it, from a slider or the name
// box too; it closes itself when you walk off, the stand goes or you die.
import { h, panel, clear } from './util.js';
import { icon } from './icons.js';
import * as DP from './display_pose.js';

const SEND_MS = 160;          // at most one settings message this often while a control is dragged
const CLOSE_R = 9;            // the panel closes when you are farther than this from the stand
const SWATCHES = [['#63e6ff', 'cyan'], ['#7cff9a', 'green'], ['#ffd166', 'amber'], ['#ff5d5d', 'red'], ['#b388ff', 'violet'],
  ['#ff7ad9', 'magenta'], ['#ffffff', 'white'], ['#4d7cff', 'blue']];
const PCT = new Set(['bob', 'arm', 'leg', 'slack', 'glow', 'veil', 'sparks', 'hum', 'light']);   // 0..1, shown as %
const BAND_COL = ['#79ffa0', '#ffe066', '#ffa94d', '#ff5d5d', '#c2185b'];
const COMPASS = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW'];

const pct = (v) => Math.round(v * 100) + '%';
const sgn = (v) => (v > 0 ? '+' : v < 0 ? '−' : '') + Math.abs(v);

export function displayMenu(game, m) { return new DisplayMenu(game, m); }

class DisplayMenu {
  constructor(game, m) {
    this.game = game;
    this.kind = 'display';
    this.pos = (m.pos || [0, 0, 0]).map((v) => Math.floor(Number(v)));
    this.cfg = DP.cleanCfg(m.cfg).cfg;
    this.ctl = {};                 // cfg key -> {el, set(v), out, note}
    this.dragKey = null;           // the control the pointer is holding (another browser's echo never moves it)
    this.pending = {};
    this.sendT = 0;
    this.timer = null;
    this.tickT = 0;
    this.closed = false;
    this.presets = [];
    this.el = panel('NPC Display Stand', { id: 'display-panel', icon: 'stand' });
    this._build();
    this.refresh(m);
  }

  samePos(p) { return Array.isArray(p) && p.length >= 3 && Math.floor(p[0]) === this.pos[0] && Math.floor(p[1]) === this.pos[1] && Math.floor(p[2]) === this.pos[2]; }

  // ------------------------------------------------------------------------------------------- what the server says
  // display_open (the panel opened, or opened again): everything
  refresh(m) {
    if (!m) return;
    this.v = Number(m.v) || 0;
    this.occ = m.occ || null;
    this.name = m.name || null;
    this.since = Number.isFinite(m.since) ? m.since : null;
    this.pf = Number.isFinite(m.pf) ? m.pf : 1;
    this.lim = m.lim || null;
    this.coolUntil = this._clock() + Math.max(0, Number(m.cool) || 0);
    this.creative = !!m.creative;
    this.gone = false;
    if (!this.dragKey) this.cfg = DP.cleanCfg(m.cfg).cfg;
    this.link = this.cfg.field === this.cfg.color;
    if (Array.isArray(m.presets)) this.onPresets(m.presets);
    this._setControls();
    this._header();
  }

  // display_state (any browser's change, a preset, the server's clamping, the occupant or the room)
  onState(m) {
    if (!m || !this.samePos(m.pos)) return;
    if (m.gone) { this.gone = true; this._close(); return; }
    if (Number(m.v) < this.v) return;                               // (a late, older state)
    this.v = Number(m.v) || 0;
    if (m.occ !== this.occ) { this.name = m.name || null; this.pf = 1; } else if (!this.name) this.name = m.name || null;
    if (Number.isFinite(m.pf)) this.pf = m.pf;                      // (the occupant's body factor: the comfort meter)
    this.occ = m.occ || null;
    this.since = Number.isFinite(m.since) ? m.since : null;
    if (Number.isFinite(m.cool)) this.coolUntil = m.cool;
    if (m.lim) this.lim = m.lim;
    const cfg = DP.cleanCfg(m.cfg).cfg;
    // what this panel has changed but not yet sent stays as it is shown; everything else follows the server
    for (const k of DP.KEYS) if (k !== this.dragKey && !(k in this.pending)) this.cfg[k] = cfg[k];
    this._setControls();
    this._header();
  }

  onPresets(list) {
    this.presets = Array.isArray(list) ? list.filter((p) => p && typeof p.name === 'string') : [];
    const sel = this.presetSel;
    if (!sel) return;
    const keep = sel.value;
    clear(sel);
    for (const p of this.presets) sel.appendChild(h('option', { value: p.name }, p.name + (p.builtin ? ' (built-in)' : '')));
    if (this.presets.some((p) => p.name === keep)) sel.value = keep;
    this._presetButtons();
  }

  // ------------------------------------------------------------------------------------------- building it
  _build() {
    const b = this.el.body;
    b.classList.add('dp-body');
    // the header: who, how long, doing what, how it feels
    this.who = h('div', { class: 'dp-who' });
    this.act = h('div', { class: 'dp-act muted' });
    this.meterFill = h('div', { class: 'dp-fill' });
    this.meterTxt = h('span', { class: 'dp-mtxt' });
    this.meter = h('div', { class: 'dp-meter', title: 'How the cuffs feel to the person held: the strain of the spread, the hip bend and the tilt, '
      + 'as their own body feels it, on the values the field can reach here' }, h('span', { class: 'dp-ml' }, 'Comfort'), h('div', { class: 'dp-bar' }, this.meterFill), this.meterTxt);
    this.hint = h('div', { class: 'dp-hint' });
    b.appendChild(h('div', { class: 'dp-head' }, this.who, this.act, this.meter, this.hint));
    // motion
    const sec = (title, ic) => { const s = h('div', { class: 'dp-section' }, h('div', { class: 'dp-st' }, ic ? icon(ic) : null, title)); b.appendChild(s); return s; };
    let s = sec('Motion', 'compass');
    this._slider(s, 'rot', 'Rotation', -90, 90, 1, 'How fast the field turns them, and which way (seen from above)');
    this.faceMe = h('button', { class: 'btn small', title: 'Turn them to face you and stop the rotation', onclick: () => this._faceMe() }, icon('target'), 'Face me');
    this._slider(s, 'face', 'Facing', 0, 359, 1, 'The way they rest facing when the field does not turn them (compass)', this.faceMe);
    this._slider(s, 'sway', 'Sway', 0, 45, 1, 'A slow eight-second turn back and forth when not rotating');
    this._slider(s, 'height', 'Float height', 0.30, 2.50, 0.05, 'From the plate to their feet (the room overhead may limit it)');
    this._slider(s, 'bob', 'Bob', 0, 100, 1, 'A gentle float up and down (up to 6 cm)');
    this._slider(s, 'tilt', 'Tilt', -20, 20, 1, 'Leaning back (+) or forward (−)');
    // restraint
    s = sec('Restraint', 'lock');
    this._slider(s, 'arm', 'Arm spread', 0, 100, 1, 'How far the wrist cuffs draw the arms out (wide is a strain)');
    this._slider(s, 'leg', 'Leg spread', 0, 100, 1, 'How far the ankle cuffs part the legs (always drawn in as the hips bend or the body leans back)');
    this._slider(s, 'hip', h('span', {}, 'Ankle cuffs', h('small', {}, 'the hip bend they cause')), -20, 45, 1, 'Where the ankle cuffs hold the feet: forward draws the thighs forward, back arches the body');
    this._slider(s, 'slack', 'Cuff slack', 0, 100, 1, 'How much the cuffs let the limbs move (more slack: less strain, more visible struggle)');
    this._check(s, 'waist', 'Waist band', 'An energy band at the waist (steadier, a little more strain)');
    const style = h('div', { class: 'dp-radios' });
    this.styleIn = {};
    for (const [val, lab] of [['ring', 'Energy rings'], ['band', 'Metal bands']]) {
      const r = h('input', { type: 'radio', name: 'dp-cuffs-' + this.pos.join('_'), value: val, 'data-k': 'cuffs' });
      r.addEventListener('change', () => { if (r.checked) this._edit({ cuffs: val }, true); });
      this.styleIn[val] = r;
      style.appendChild(h('label', {}, r, ' ' + lab));
    }
    s.appendChild(h('div', { class: 'dp-row' }, h('span', { class: 'dp-l' }, 'Cuff style'), style, h('span', { class: 'dp-v' })));
    this.ctl.cuffs = { set: (v) => { for (const k in this.styleIn) this.styleIn[k].checked = k === v; } };
    // the field
    s = sec('Field', 'spark');
    this._colour(s, 'color', 'Energy colour', 'The cuffs, tethers, rings and the plate\'s glow');
    const sw = h('div', { class: 'dp-swatches' });
    for (const [c, nm] of SWATCHES) {
      sw.appendChild(h('button', { title: nm, style: { background: c }, 'data-col': c, onclick: () => { const p = { color: c }; if (this.link) p.field = c; this._edit(p, true); } }));
    }
    s.appendChild(h('div', { class: 'dp-row' }, h('span', { class: 'dp-l' }), sw));
    this.linkIn = h('input', { type: 'checkbox', title: 'One colour drives both' });
    this.linkIn.addEventListener('change', () => {
      this.link = this.linkIn.checked;
      this.ctl.field.el.disabled = this.link;
      if (this.link && this.cfg.field !== this.cfg.color) this._edit({ field: this.cfg.color }, true);
    });
    this._colour(s, 'field', 'Field colour', 'The column of light (and the light that covers anyone held underdressed)', h('label', { class: 'dp-link' }, this.linkIn, ' Link'));
    this._slider(s, 'glow', 'Glow', 0, 100, 1, 'How bright everything is (glaring above 85%)');
    this._slider(s, 'veil', 'Veil', 0, 100, 1, 'How frosted the column is: others see them less - and they see out less');
    this._slider(s, 'pulse', 'Pulse', 0, 2, 0.05, 'The column\'s gentle throb (it quickens with their fear; never a flicker)');
    this._slider(s, 'sparks', 'Sparks', 0, 100, 1, 'Rising motes and sparks at the cuffs');
    this._slider(s, 'hum', 'Hum', 0, 100, 1, 'The field\'s drone');
    this._check(s, 'scan', 'Scan lines', 'Bands of light drifting up the column');
    this._slider(s, 'light', 'Light', 0, 100, 1, 'How much the field lights the person (seen at night)');
    // presets
    s = sec('Presets', 'scroll');
    this.presetSel = h('select', { class: 'dp-psel', 'data-k': 'preset' });
    this.presetSel.addEventListener('change', () => this._presetButtons());
    this.loadBtn = h('button', { class: 'btn small', onclick: () => this._loadPreset() }, icon('folder'), 'Load');
    this.delBtn = h('button', { class: 'btn small danger', onclick: () => this._deletePreset() }, icon('trash'), 'Delete');
    s.appendChild(h('div', { class: 'dp-prow' }, this.presetSel, this.loadBtn, this.delBtn));
    this.nameIn = h('input', { type: 'text', maxlength: DP.PRESET_NAME_MAX, placeholder: 'Name these settings...', class: 'dp-pname' });
    this.nameIn.addEventListener('keydown', (e) => { if (e.key === 'Enter') this._savePreset(); });
    this.saveBtn = h('button', { class: 'btn small primary', onclick: () => this._savePreset() }, icon('seal'), 'Save');
    s.appendChild(h('div', { class: 'dp-prow' }, this.nameIn, this.saveBtn));
    // the footer
    this.relTxt = h('span', {}, 'Release');                  // (its words change: "Release Mara?" while it asks)
    this.relBtn = h('button', { class: 'btn danger', onclick: () => this._release() }, icon('door'), this.relTxt);
    b.appendChild(h('div', { class: 'dp-foot' },
      h('button', { class: 'btn', title: 'Every setting back to its default (the facing kept)', onclick: () => this._reset() }, icon('reset'), 'Reset'),
      this.relBtn, h('div', { class: 'grow' }),
      h('button', { class: 'btn', onclick: () => this._close() }, icon('close'), 'Close')));
  }

  _slider(parent, k, label, lo, hi, step, tip, extra) {
    const sp = DP.SPEC[k];
    const r = h('input', { type: 'range', min: lo, max: hi, step, 'data-k': k, title: tip || '' });
    const out = h('span', { class: 'dp-v' });
    const note = h('div', { class: 'dp-note' });
    const read = () => {
      let v = Number(r.value);
      if (PCT.has(k)) v = v / 100;
      if (k === 'rot' && Math.abs(v) < 2) { v = 0; if (Number(r.value) !== 0) r.value = 0; }      // a centre detent: still
      return DP.roundD(Math.min(sp[2], Math.max(sp[1], v)), sp[4]);
    };
    r.addEventListener('pointerdown', () => { this.dragKey = k; });
    r.addEventListener('input', () => { this.dragKey = k; this._edit({ [k]: read() }, false); });
    r.addEventListener('change', () => { this.dragKey = null; this._edit({ [k]: read() }, true); });
    r.addEventListener('pointerup', () => { if (this.dragKey === k) this.dragKey = null; });
    r.addEventListener('blur', () => { if (this.dragKey === k) this.dragKey = null; });
    const lab = h('span', { class: 'dp-l', title: tip || '' }, label);
    parent.appendChild(h('div', { class: 'dp-row' }, lab, extra ? h('div', { class: 'dp-ctl' }, r, extra) : r, out));
    parent.appendChild(note);
    this.ctl[k] = { el: r, out, note, set: (v) => { r.value = PCT.has(k) ? Math.round(v * 100) : v; } };
  }

  _check(parent, k, label, tip) {
    const c = h('input', { type: 'checkbox', 'data-k': k, title: tip || '' });
    c.addEventListener('change', () => this._edit({ [k]: c.checked }, true));
    parent.appendChild(h('div', { class: 'dp-row' }, h('span', { class: 'dp-l', title: tip || '' }, label), h('div', { class: 'dp-ctl' }, c), h('span', { class: 'dp-v' })));
    this.ctl[k] = { el: c, set: (v) => { c.checked = !!v; } };
  }

  _colour(parent, k, label, tip, extra) {
    const c = h('input', { type: 'color', 'data-k': k, title: tip || '' });
    const out = h('span', { class: 'dp-v mono' });
    const val = () => (/^#[0-9a-fA-F]{6}$/.test(c.value) ? c.value.toLowerCase() : null);
    const patch = (v) => { const p = { [k]: v }; if (k === 'color' && this.link) p.field = v; return p; };
    c.addEventListener('input', () => { const v = val(); if (v) { this.dragKey = k; this._edit(patch(v), false); } });
    c.addEventListener('change', () => { const v = val(); this.dragKey = null; if (v) this._edit(patch(v), true); });
    parent.appendChild(h('div', { class: 'dp-row' }, h('span', { class: 'dp-l', title: tip || '' }, label), h('div', { class: 'dp-ctl' }, c, extra || null), out));
    this.ctl[k] = { el: c, out, set: (v) => { c.value = v; } };
  }

  // ------------------------------------------------------------------------------------------- showing the values
  _setControls() {
    for (const k of DP.KEYS) {
      const c = this.ctl[k];
      if (!c || k === this.dragKey) continue;
      c.set(this.cfg[k]);
    }
    if (this.linkIn) { this.linkIn.checked = this.link; this.ctl.field.el.disabled = this.link; }
    this._values();
  }

  _values() {
    const c = this.cfg, lim = this.lim || DP.NO_LIMIT;
    const out = (k, text, note) => { const x = this.ctl[k]; if (!x) return; if (x.out) x.out.textContent = text; if (x.note) { x.note.textContent = note || ''; x.note.style.display = note ? '' : 'none'; } };
    out('rot', c.rot === 0 ? 'still' : Math.abs(c.rot) + '°/s', c.rot === 0 ? '' : (c.rot > 0 ? 'clockwise' : 'counter-clockwise') + ' seen from above');
    out('face', Math.round(c.face) + '° ' + COMPASS[Math.round(c.face / 45) % 8]);
    out('sway', c.sway ? Math.round(c.sway) + '°' : 'none');
    const hl = Number(lim.h);
    out('height', c.height.toFixed(2) + ' m', Number.isFinite(hl) && hl < c.height - 0.005 ? 'limited to ' + Math.max(0.05, hl).toFixed(2) + ' m by the ceiling' : '');
    out('bob', pct(c.bob));
    out('tilt', sgn(Math.round(c.tilt)) + '°', c.tilt > 0 ? 'reclined' : c.tilt < 0 ? 'leaning forward' : '');
    const st = this.game.displays && this.game.displays.standAt(...this.pos);
    const why = st && st.wmax < 1 ? 'walls too close' : 'no room overhead';
    const la = Number(lim.arm), ll = Number(lim.leg);
    out('arm', pct(c.arm), Number.isFinite(la) && la < c.arm - 0.005 ? 'drawn in to ' + pct(la) + ': ' + why : '');
    out('leg', pct(c.leg), Number.isFinite(ll) && ll < c.leg - 0.005 ? 'drawn in to ' + pct(ll) + ': walls too close' : '');
    out('hip', sgn(Math.round(c.hip)) + '°', c.hip > 0 ? 'thighs drawn forward' : c.hip < 0 ? 'arched back' : 'straight');
    out('slack', pct(c.slack));
    out('glow', pct(c.glow), c.glow > 0.85 ? 'glaring: hard on their eyes' : '');
    out('veil', pct(c.veil));
    out('pulse', c.pulse.toFixed(2) + ' Hz', c.pulse > 1.5 ? 'a throb they feel in their head' : '');
    out('sparks', pct(c.sparks));
    out('hum', pct(c.hum), c.hum > 0.8 ? 'a grating drone' : '');
    out('light', pct(c.light));
    out('color', c.color);
    out('field', c.field);
  }

  // who is held, for how long, doing what; the comfort meter; the hints
  _header() {
    if (this.closed) return;
    const g = this.game;
    if (this.occ) {
      const held = this.since !== null ? Math.max(0, this._clock() - this.since) : null;
      this.who.textContent = 'Holding ' + (this.name || 'someone') + (held !== null ? ' — ' + heldFor(held) : '');
      const e = g.entities && g.entities.map.get(this.occ);
      this.act.textContent = e && e.last && e.last.act ? titleFirst(e.last.act) : '';
      this.meter.style.display = '';
      const lim = DP.limited(this.cfg, this.lim || DP.NO_LIMIT);
      const { felt } = DP.strain(lim, this.pf);
      const band = DP.comfortBand(felt);
      this.meterFill.style.width = Math.round((1 - felt) * 100) + '%';
      this.meterFill.style.background = BAND_COL[band];
      this.meterTxt.textContent = Math.round((1 - felt) * 100) + '% · ' + DP.comfortWord(felt);
      this.meterTxt.style.color = BAND_COL[band];
    } else {
      this.who.textContent = 'Empty';
      this.act.textContent = '';
      this.meter.style.display = 'none';
    }
    const cool = Math.max(0, this.coolUntil - this._clock());
    const hints = [];
    if (cool > 0.5) hints.push('Recovering (' + Math.ceil(cool) + ' s)');
    if (!this.occ) hints.push(this.creative || g.creative ? 'J with a capsule selected puts someone in.' : 'Capsules (creative mode, F4) put people into the field.');
    this.hint.textContent = hints.join('  ');
    this.relBtn.disabled = !this.occ;
    if (!this.occ && this._relArm) this._disarm();
  }

  _presetButtons() {
    const p = this.presets.find((x) => x.name === this.presetSel.value);
    this.loadBtn.disabled = !p;
    this.delBtn.disabled = !p || !!p.builtin;
  }

  // ------------------------------------------------------------------------------------------- changing things
  // a change made here: shown at once (the field, the pose and the comfort meter too), sent - throttled while dragging
  _edit(patch, final) {
    if (this.closed) return;
    this.cfg = DP.cleanCfg(patch, this.cfg).cfg;
    if (this.game.displays) this.game.displays.preview(this.pos, patch);
    Object.assign(this.pending, patch);
    this._values();
    this._header();
    if (final) this._flush(true);
    else {
      const now = performance.now();
      if (now - this.sendT >= SEND_MS) this._flush(false);
      else if (!this.timer) this.timer = setTimeout(() => { this.timer = null; this._flush(false); }, SEND_MS - (now - this.sendT));
    }
  }

  _flush(final) {
    clearTimeout(this.timer);
    this.timer = null;
    const keys = Object.keys(this.pending);
    if (!keys.length && !final) return;
    const [x, y, z] = this.pos;
    this.game.link.send({ t: 'display_cfg', x, y, z, cfg: this.pending, final: !!final });
    this.pending = {};
    this.sendT = performance.now();
  }

  // Face me: the facing toward you (as the server works it out for a stand you place) and the rotation stopped
  _faceMe() {
    const p = this.game.player && this.game.player.pos;
    if (!p) return;
    const dx = p[0] - (this.pos[0] + 0.5), dz = p[2] - (this.pos[2] + 0.5);
    if (Math.hypot(dx, dz) < 0.05) return;
    const yaw = Math.atan2(-dx, -dz);
    const face = (((-yaw * 180 / Math.PI) % 360) + 360) % 360;
    this._edit({ face: DP.roundD(face, 1), rot: 0 }, true);
  }

  _reset() {
    this._flush(true);
    const patch = Object.assign({}, DP.DEFAULTS, { face: this.cfg.face });
    this.cfg = DP.cleanCfg(patch, this.cfg).cfg;
    this.link = true;
    if (this.game.displays) this.game.displays.preview(this.pos, patch);
    const [x, y, z] = this.pos;
    this.game.link.send({ t: 'display_reset', x, y, z });
    this._setControls();
    this._header();
  }

  _loadPreset() {
    const p = this.presets.find((x) => x.name === this.presetSel.value);
    if (!p) return;
    this._flush(true);
    const patch = Object.assign({}, p.cfg || {}, { face: this.cfg.face });          // the stand keeps its facing
    this.cfg = DP.cleanCfg(patch, this.cfg).cfg;
    this.link = this.cfg.field === this.cfg.color;
    if (this.game.displays) this.game.displays.preview(this.pos, patch);
    const [x, y, z] = this.pos;
    this.game.link.send({ t: 'display_preset', op: 'load', name: p.name, x, y, z });
    this._setControls();
    this._header();
  }

  _savePreset() {
    const name = DP.presetName(this.nameIn.value);
    if (!name) { this.game.ui.notify('system', 'A preset needs a name (1-24 letters).'); return; }
    if (DP.BUILTIN_PRESETS[name]) { this.game.ui.notify('system', 'That name belongs to a built-in preset.'); return; }
    this._flush(true);
    const [x, y, z] = this.pos;
    this.game.link.send({ t: 'display_preset', op: 'save', name, x, y, z });
    this.nameIn.value = '';
    this.presetSel.value = name;
  }

  _deletePreset() {
    const p = this.presets.find((x) => x.name === this.presetSel.value);
    if (!p || p.builtin) return;
    this.game.link.send({ t: 'display_preset', op: 'delete', name: p.name });
  }

  // Release asks first: the button becomes "Release Mara?" for 3 s, and a second click lets them down
  _release() {
    if (!this.occ) return;
    if (!this._relArm) {
      this._relArm = true;
      this.relTxt.textContent = 'Release ' + ((this.name || '').split(' ')[0] || 'them') + '?';
      this.relBtn.classList.add('armed');
      this._relT = setTimeout(() => this._disarm(), 3000);
      return;
    }
    this._disarm();
    this._flush(true);
    const [x, y, z] = this.pos;
    this.game.link.send({ t: 'display_release', x, y, z });
  }
  _disarm() {
    clearTimeout(this._relT);
    this._relArm = false;
    this.relTxt.textContent = 'Release';
    this.relBtn.classList.remove('armed');
  }

  // ------------------------------------------------------------------------------------------- every frame (display.js)
  tick(dt) {
    if (this.closed) return;
    this.tickT -= dt;
    if (this.tickT > 0) return;
    this.tickT = 0.5;
    const g = this.game, p = g.player && g.player.pos;
    const far = p ? Math.hypot(p[0] - (this.pos[0] + 0.5), p[1] - (this.pos[1] + 0.5), p[2] - (this.pos[2] + 0.5)) > CLOSE_R : false;
    const standId = g.displays ? g.displays.standId : -1;
    const id = g.world ? g.world.get(this.pos[0], this.pos[1], this.pos[2]) : -1;
    if (far || this.gone || (g.player && g.player.dead) || (id >= 0 && standId >= 0 && id !== standId)) { this._close(); return; }
    this._header();
  }

  _close() {
    const w = this.game.ui && this.game.ui.find('display');
    if (w && w.obj === this) this.game.ui.close(w);
    else this.dispose();
  }

  // (the window closed: by Escape, the cross, Close, or itself)
  dispose() {
    if (this.closed) return;
    if (Object.keys(this.pending).length) this._flush(true);
    this.closed = true;
    clearTimeout(this.timer);
    clearTimeout(this._relT);
    const [x, y, z] = this.pos;
    try { this.game.link.send({ t: 'display_close', x, y, z }); } catch (e) { /* the link is gone */ }
  }

  // the server clock now (clock seconds), from the last clock the server sent
  _clock() {
    const env = this.game.env, c = env && env.clock;
    if (!c || !Number.isFinite(c.t)) return 0;
    return c.t + Math.max(0, (performance.now() - (env.clockAt || performance.now())) / 1000) * (c.paused ? 0 : (c.scale || 1));
  }
}

// how long someone has been held, in the world's own time (a game hour is 50 clock seconds)
function heldFor(secs) {
  const mins = Math.floor(secs * 60 / 50);
  if (mins < 1) return 'just now';
  if (mins < 60) return mins + ' min';
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return hrs + ' h' + (mins % 60 ? ' ' + (mins % 60) + ' min' : '');
  const days = Math.floor(hrs / 24);
  return days + ' day' + (days > 1 ? 's' : '') + (hrs % 24 ? ' ' + (hrs % 24) + ' h' : '');
}
function titleFirst(s) { s = String(s || ''); return s ? s[0].toUpperCase() + s.slice(1) : ''; }
