// HUD, notifications, chat, window manager, item slots with drag & drop and tooltips.
import { h, clear, panel, clamp, fmtMoney, titleCase, css, lerp } from './util.js';
import { itemIcon } from './sprites.js';
import { keyName } from './input.js';
import { Portrait } from './portrait.js';

export class UI {
  constructor(game) {
    this.game = game;
    this.root = document.getElementById('ui');
    this.windows = [];
    this.drag = null;
    this.gauges = {};
  }

  init() {
    const g = this.game;
    this.hud = h('div', { id: 'hud', class: 'hidden' },
      h('div', { id: 'vignette' }), h('div', { id: 'underwater' }), h('div', { id: 'damageflash' }), h('div', { id: 'blackout' }),
      this.crosshair = h('div', { id: 'crosshair' }),
      this.targetEl = h('div', { id: 'target' }),
      this.breakbar = h('div', { id: 'breakbar', class: 'hidden' }, h('div')),
      this.topbar = h('div', { id: 'topbar' },
        this.clockEl = h('span', {}, '--:--'),
        this.compass = h('div', { id: 'compass' }, this.strip = h('div', { class: 'strip' }), h('div', { class: 'needle' })),
        this.weatherEl = h('span', {}, '')),
      this.status = h('div', { id: 'status' }),
      this.modestyEl = h('div', { id: 'modesty' }),
      this.notes = h('div', { id: 'notify' }),
      this.chatEl = h('div', { id: 'chat' }),
      this.subtitle = h('div', { id: 'subtitle' }),
      this.heldName = h('div', { id: 'helditem' }),
      this.meters = h('div', { id: 'meters' }),
      this.hotbar = h('div', { id: 'hotbar' }),
      this.sleepEl = h('div', { id: 'sleepfx' }, 'Z z z'),
      this.creativeEl = h('div', { id: 'creativebadge', class: 'hidden' }, 'CREATIVE'),
      this.canister = h('div', { id: 'canister', class: 'hidden' },
        h('div', { class: 'can-title' }, 'CAPSULES'), this.canSlots = h('div', { class: 'can-slots' }), this.canHint = h('div', { class: 'can-hint' })));
    this.root.appendChild(this.hud);
    // compass strip
    const marks = [];
    for (let i = -2; i < 3; i++) for (const [d, l] of [[0, 'N'], [45, 'NE'], [90, 'E'], [135, 'SE'], [180, 'S'], [225, 'SW'], [270, 'W'], [315, 'NW']]) {
      marks.push(h('span', { style: { position: 'absolute', left: ((d + i * 360) * 2) + 'px', transform: 'translateX(-50%)', color: l.length === 1 ? '#ffb347' : '#999' } }, l));
      for (let t = 15; t < 45; t += 15) marks.push(h('span', { style: { position: 'absolute', left: ((d + t + i * 360) * 2) + 'px', color: '#555' } }, '|'));
    }
    marks.forEach((m) => this.strip.appendChild(m));
    // gauges
    for (const [k, label] of [['health', 'Health'], ['blood', 'Blood'], ['stamina', 'Stamina']]) {
      const c = h('canvas', { width: 116, height: 116 });
      this.gauges[k] = c;
      this.meters.appendChild(h('div', { class: 'gauge' }, c, h('div', { class: 'gl' }, label)));
    }
    this.tubes = h('div', { class: 'tubes' });
    this.meters.appendChild(this.tubes);
    this.tubeEls = {};
    for (const [k, label, col] of [['hunger', 'Food', '#d8a040'], ['thirst', 'Water', '#4aa8e8'], ['energy', 'Energy', '#9ad860'], ['temp', 'Temp', '#e86a4a'],
      ['pain', 'Pain', '#e04a8a'], ['bac', 'Alcohol', '#b070e0'], ['bladder', 'Bladder', '#c8c060'], ['hygiene', 'Hygiene', '#6ad8c8']]) {
      const bar = h('div', { style: { background: col, width: '50%' } });
      const v = h('span', { class: 'v' });
      const row = h('div', { class: 'tube' }, h('span', { class: 'lbl' }, label), h('div', { class: 't' }, bar), v);
      this.tubeEls[k] = { row, bar, v };
      this.tubes.appendChild(row);
    }
    for (let i = 0; i < 9; i++) {
      const s = h('div', { class: 'hslot' }, h('span', { class: 'key' }, i + 1));
      this.hotbar.appendChild(s);
    }
    // chat input
    this.chatIn = h('input', { id: 'chatin', type: 'text', class: 'hidden', maxlength: 300, placeholder: 'Say something (or /command)...' });
    this.chatIn.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        const v = this.chatIn.value.trim();
        if (v) this.game.link.send({ t: 'chat', text: v });
        this.closeChat();
        e.preventDefault();
      } else if (e.key === 'Escape') { this.closeChat(); e.preventDefault(); }
      e.stopPropagation();
    });
    this.hud.appendChild(this.chatIn);
    // drag icon and tooltip
    this.dragIcon = h('div', { id: 'dragicon', class: 'hidden' }, h('div', { class: 'icon' }), h('span', { class: 'cnt' }));
    this.tooltip = h('div', { id: 'tooltip', class: 'hidden' });
    document.body.appendChild(this.dragIcon);
    document.body.appendChild(this.tooltip);
    window.addEventListener('mousemove', (e) => {
      if (this.drag) { this.dragIcon.style.left = (e.clientX - 20) + 'px'; this.dragIcon.style.top = (e.clientY - 20) + 'px'; }
      if (!this.tooltip.classList.contains('hidden')) { this.tooltip.style.left = Math.min(window.innerWidth - 310, e.clientX + 16) + 'px'; this.tooltip.style.top = Math.min(window.innerHeight - 160, e.clientY + 12) + 'px'; }
    });
    window.addEventListener('mouseup', (e) => {
      if (!this.drag) return;
      const tgt = document.elementFromPoint(e.clientX, e.clientY);
      const slot = tgt && tgt.closest ? tgt.closest('.slot') : null;
      const d = this.drag;
      this.drag = null;
      this.dragIcon.classList.add('hidden');
      if (slot && slot.dataset.addr) {
        if (slot.dataset.addr !== d.addr) this.game.link.send({ t: 'inv', op: 'xfer', a: d.addr, b: slot.dataset.addr, n: d.n });
      } else if (!tgt || !tgt.closest || !tgt.closest('.panel')) {
        this.game.link.send({ t: 'inv', op: 'drop_ref', a: d.addr, n: d.n });
      }
    });
  }

  show(on) { this.hud.classList.toggle('hidden', !on); }

  // ------------------------------------------------------------------ windows
  isOpen() { return this.windows.length > 0 || !this.chatIn.classList.contains('hidden'); }

  open(el, opts = {}) {
    // one modal at a time unless stacked explicitly (swapping one window for another never hands the mouse back to
    // the game in between - that would lock the pointer just as the new window opens)
    this.game.input.uiMode = true;
    if (!opts.stack) { this._swapping = true; try { this.closeAll(true); } finally { this._swapping = false; } }
    const dim = opts.dim === false ? null : h('div', { class: 'dimmer', onmousedown: () => { if (!opts.sticky) this.close(win); } });
    const win = { el, dim, onclose: opts.onclose, kind: opts.kind };
    el.classList.add('win');
    if (dim) this.root.appendChild(dim);
    this.root.appendChild(el);
    if (el.closeBtn) el.closeBtn.addEventListener('click', () => this.close(win));
    this.windows.push(win);
    this.game.input.uiMode = true;
    this.game.input.unlock();
    const af = el.querySelector('[autofocus]');
    if (af) { af.focus(); setTimeout(() => af.focus(), 60); }
    return win;
  }

  close(win) {
    const i = this.windows.indexOf(win);
    if (i < 0) return;
    this.windows.splice(i, 1);
    win.el.remove();
    if (win.dim) win.dim.remove();
    this.hideTip();
    if (win.onclose) win.onclose();
    if (!this.windows.length && !this._swapping) this.game.onUIClosed();
  }

  closeAll(silent) {
    // every window goes, even if one of them fails to clean up after itself
    for (const w of [...this.windows]) {
      try { this.close(w); } catch (e) {
        console.error('close:', e);
        const i = this.windows.indexOf(w);
        if (i >= 0) this.windows.splice(i, 1);
        if (w.el) w.el.remove();
        if (w.dim) w.dim.remove();
      }
    }
    this.hideTip();
    this.cancelDrag();
  }

  // every frame: nothing left floating that belongs to something no longer there (a tooltip whose slot was redrawn
  // under the mouse never gets its mouseleave; a drag whose window closed never gets its mouseup)
  tick() {
    if (!this.tooltip.classList.contains('hidden') && (!this._tipSrc || !this._tipSrc.isConnected)) this.hideTip();
    if (this.drag && !this.windows.length) this.cancelDrag();
  }

  cancelDrag() {
    this.drag = null;
    if (this.dragIcon) this.dragIcon.classList.add('hidden');
  }

  top() { return this.windows[this.windows.length - 1] || null; }
  find(kind) { return this.windows.find((w) => w.kind === kind) || null; }

  openChat(prefix = '') {
    this.chatIn.classList.remove('hidden');
    this.chatIn.value = prefix;
    this.game.input.uiMode = true;
    this.game.input.unlock();
    setTimeout(() => this.chatIn.focus(), 10);
  }
  closeChat() {
    this.chatIn.classList.add('hidden');
    this.chatIn.blur();
    if (!this.windows.length) this.game.onUIClosed();
  }

  // ------------------------------------------------------------------ HUD updates
  breakProgress(f) {
    this.breakbar.classList.toggle('hidden', f <= 0);
    this.breakbar.firstChild.style.width = Math.round(clamp(f) * 100) + '%';
  }

  notify(kind, text) {
    // the same notice again while it is still showing (a creature biting again and again, a repeated warning):
    // one line with a count that stays up, not a column of copies pushing everything else away
    const key = (kind || '') + '|' + text;
    this._noteLive = this._noteLive || new Map();
    const live = this._noteLive.get(key);
    if (live && live.el.isConnected) {
      live.n += 1;
      live.badge.textContent = '\u00d7' + live.n;
      live.badge.style.display = '';
      live.el.style.opacity = '1';
      this.notes.appendChild(live.el);            // the newest goes to the bottom
      this._noteTimers(live, key);
      if (live.entry) { live.entry.text = text + ' (\u00d7' + live.n + ')'; live.entry.t = Date.now(); }
      return;
    }
    const badge = h('span', { class: 'count', style: { display: 'none' } });
    const n = h('div', { class: 'note ' + (kind || '') }, text, badge);
    this.notes.appendChild(n);
    while (this.notes.children.length > 7) this.notes.firstChild.remove();
    const entry = { kind, text, t: Date.now() };
    const rec = { el: n, badge, n: 1, entry, timers: [] };
    this._noteLive.set(key, rec);
    this._noteTimers(rec, key);
    this.game.journal && this.game.journal.push(entry);
  }

  _noteTimers(rec, key) {
    for (const t of rec.timers) clearTimeout(t);
    rec.timers = [
      setTimeout(() => { rec.el.style.opacity = '0'; }, 5500),
      setTimeout(() => { rec.el.remove(); if (this._noteLive.get(key) === rec) this._noteLive.delete(key); }, 6400),
    ];
  }

  chat(who, text, cls = '') {
    const line = h('div', { class: 'line ' + cls }, h('span', { class: 'who' }, who + ': '), text);
    this.chatEl.appendChild(line);
    while (this.chatEl.children.length > 9) this.chatEl.firstChild.remove();
    setTimeout(() => { line.style.opacity = '0'; }, 15000);
    setTimeout(() => line.remove(), 16500);
  }

  say(name, text) {
    if (this.game.settings.gameplay.subtitles === false) return;
    clear(this.subtitle).appendChild(h('span', {}, h('span', { class: 'who' }, name + ': '), text));
    clearTimeout(this._subT);
    this._subT = setTimeout(() => clear(this.subtitle), 2500 + text.length * 55);
  }

  damageFlash(v) {
    const el = document.getElementById('damageflash');
    el.style.transition = 'none'; el.style.opacity = String(clamp(v));
    requestAnimationFrame(() => { el.style.transition = 'opacity 0.8s'; el.style.opacity = '0'; });
  }

  updateHotbar(inv) {
    const slots = inv.slots || [];
    for (let i = 0; i < 9; i++) {
      const el = this.hotbar.children[i];
      el.classList.toggle('sel', i === inv.hotbar);
      const it = slots[i];
      const key = it ? it.k + ':' + it.n + ':' + (it.d ?? '') + ':' + (it.col || '') : '';
      if (el.dataset.key !== key) {
        if (el.dataset.key && it && el.dataset.key.split(':')[0] === it.k && +el.dataset.key.split(':')[1] < it.n) { el.classList.remove('bump'); void el.offsetWidth; el.classList.add('bump'); }
        el.dataset.key = key;
        for (const c of [...el.children]) if (!c.classList.contains('key')) c.remove();
        if (it) for (const c of slotContent(this.game, it)) el.appendChild(c);
      }
    }
    const held = slots[inv.hotbar];
    const nm = held ? itemName(this.game, held) : '';
    if (nm !== this._heldName) {
      this._heldName = nm;
      this.heldName.textContent = nm;
      this.heldName.style.opacity = '1';
      clearTimeout(this._heldT);
      this._heldT = setTimeout(() => { this.heldName.style.opacity = '0'; }, 2200);
    }
  }

  // the capsule canister (creative mode): people caught with J, the last one caught set down first
  updateCanister(list, creative, sel) {
    list = list || [];
    sel = sel === undefined || sel === null ? list.length - 1 : sel;
    this.creativeEl.classList.toggle('hidden', !creative);
    this.canister.classList.toggle('hidden', !creative && !list.length);
    this.canister.classList.toggle('dim', !creative);
    const key = list.map((c) => c.id).join(',') + '|' + (creative ? 1 : 0) + '|' + sel;
    if (this._canKey && this._canKey.split('|')[0] === key.split('|')[0] && this._canKey.split('|')[1] === key.split('|')[1]) {
      // only the selection moved: re-highlight without redrawing the portraits
      [...this.canSlots.children].forEach((el, i) => el.classList.toggle('next', i === sel && i < list.length));
      this._canKey = key;
      return;
    }
    if (this._canKey === key) return;
    this._canKey = key;
    clear(this.canSlots);
    list.forEach((c, i) => {
      const cv = h('canvas', { class: 'can-face' });
      this.canSlots.appendChild(h('div', { class: 'can-slot' + (i === sel ? ' next' : '') },
        h('div', { class: 'can-glass' }, cv), h('div', { class: 'can-name' }, (c.name || '?').split(' ')[0])));
      if (c.app) {
        // a still portrait: a few frames from the shared portrait renderer, then it lets go (the picture stays)
        requestAnimationFrame(() => {
          try {
            const pt = new Portrait(cv, { fov: 22, mode: 'bust' });
            pt.setApp(c.app);
            pt.setState({ anim: 'idle', expr: ['content', 0.3] });
            setTimeout(() => pt.dispose(), 700);
          } catch (e) { /* no picture, just the name */ }
        });
      }
    });
    for (let i = list.length; i < 6; i++) this.canSlots.appendChild(h('div', { class: 'can-slot empty' }, h('div', { class: 'can-glass' })));
    const keys = (this.game.settings.controls.keys || {});
    const kn = (a, d) => keyName(((keys[a] || [])[0]) || d);
    this.canHint.textContent = !creative ? kn('creative', 'F4') + ' for creative mode to use them'
      : (list.length ? kn('capsule_prev', 'PageUp') + ' / ' + kn('capsule_next', 'PageDown') + ': choose. ' + kn('capsule', 'KeyJ') + ': set the chosen one down where you look, put them in a Display Stand\'s field, or catch someone'
        : kn('capsule', 'KeyJ') + ': look at someone to catch them');
  }

  updateHud(hud, clock, weather) {
    if (!hud) return;
    this._gauge('health', hud.health, '#d83a3a', hud.health < 0.3);
    this._gauge('blood', hud.blood ?? 1, '#a01818', (hud.bleed || 0) > 0.05);
    this._gauge('stamina', hud.stamina, '#7ad84a', false);
    const set = (k, v, txt, show = true) => {
      const t = this.tubeEls[k];
      t.row.style.display = show ? '' : 'none';
      t.bar.style.width = Math.round(clamp(v) * 100) + '%';
      t.v.textContent = txt;
    };
    set('hunger', hud.hunger, Math.round(hud.hunger * 100));
    set('thirst', hud.thirst, Math.round(hud.thirst * 100));
    set('energy', hud.energy, Math.round(hud.energy * 100));
    set('temp', clamp((hud.temp - 33) / 8), (hud.temp || 37).toFixed(1) + '°');
    set('pain', hud.pain, Math.round(hud.pain * 100), hud.pain > 0.02);
    set('bac', clamp(hud.bac / 0.3), (hud.bac || 0).toFixed(2), hud.bac > 0.005);
    set('bladder', hud.bladder ?? 0, Math.round((hud.bladder || 0) * 100), (hud.bladder || 0) > 0.6);
    set('hygiene', hud.hygiene ?? 1, Math.round((hud.hygiene ?? 1) * 100), (hud.hygiene ?? 1) < 0.4);
    if (clock) this.clockEl.textContent = clock.label || '';
    if (weather) this.weatherEl.textContent = (weather.label || '') + '  ' + (weather.temp !== undefined ? Math.round(weather.temp) + '°C' : '');
    const g = this.game;
    const tags = Object.entries(g.tags || {}).filter(([, v]) => v > 0.15).sort((a, b) => b[1] - a[1]).slice(0, 4);
    clear(this.status).appendChild(h('div', {}, h('div', { class: 'money' }, fmtMoney(hud.wallet || 0)),
      hud.bounty > 0 ? h('div', { style: { color: '#ff7a6a' } }, 'Bounty ' + fmtMoney(hud.bounty)) : null,
      g.townName ? h('div', { class: 'muted' }, g.townName + (g.standing ? ' — ' + g.standing : '')) : null,
      h('div', { class: 'tags' }, tags.map(([k]) => h('span', { class: 'tag' + (['thief', 'murderer', 'thug', 'enemy', 'traitor'].includes(k) ? ' bad' : ['hero', 'friend', 'benefactor', 'healer'].includes(k) ? ' good' : '') }, titleCase(k)))),
      hud.god && !hud.creative ? h('div', { style: { color: '#ffd84a' } }, 'GOD MODE') : null,
      (hud.effects || []).length ? h('div', { class: 'muted' }, hud.effects.join(', ')) : null));
    const mod = +hud.modesty || 0;
    this.modestyEl.textContent = mod > 0.6 ? 'You are practically naked — people will stare' : mod > 0.25 ? 'You are not properly dressed' : '';
    document.getElementById('vignette').style.opacity = String(0.6 + (1 - hud.health) * 0.9);
    document.getElementById('blackout').style.opacity = String(clamp(1 - (hud.conscious ?? 1) * 1.15));
  }

  _gauge(k, v, col, warn) {
    const c = this.gauges[k];
    const key = Math.round(v * 200) + (warn ? 'w' : '');
    if (c.dataset.k === key) return;
    c.dataset.k = key;
    const g = c.getContext('2d');
    const W = c.width, cx = W / 2, cy = W / 2, r = W * 0.42;
    g.clearRect(0, 0, W, W);
    // bezel
    const gr = g.createRadialGradient(cx - 10, cy - 10, 4, cx, cy, r + 8);
    gr.addColorStop(0, '#3a3a36'); gr.addColorStop(1, '#141412');
    g.fillStyle = gr; g.beginPath(); g.arc(cx, cy, r + 6, 0, 7); g.fill();
    g.strokeStyle = '#8a6d3c'; g.lineWidth = 3; g.beginPath(); g.arc(cx, cy, r + 5, 0, 7); g.stroke();
    g.fillStyle = '#0b0d0c'; g.beginPath(); g.arc(cx, cy, r - 2, 0, 7); g.fill();
    // scale
    const a0 = Math.PI * 0.75, a1 = Math.PI * 2.25;
    g.lineWidth = 8; g.strokeStyle = '#222'; g.beginPath(); g.arc(cx, cy, r - 10, a0, a1); g.stroke();
    g.strokeStyle = warn ? '#ff4a3d' : col; g.beginPath(); g.arc(cx, cy, r - 10, a0, a0 + (a1 - a0) * clamp(v)); g.stroke();
    g.strokeStyle = '#555'; g.lineWidth = 2;
    for (let i = 0; i <= 10; i++) { const a = a0 + (a1 - a0) * i / 10; g.beginPath(); g.moveTo(cx + Math.cos(a) * (r - 2), cy + Math.sin(a) * (r - 2)); g.lineTo(cx + Math.cos(a) * (r - 6), cy + Math.sin(a) * (r - 6)); g.stroke(); }
    // needle
    const a = a0 + (a1 - a0) * clamp(v);
    g.strokeStyle = '#e8d8b0'; g.lineWidth = 3; g.beginPath(); g.moveTo(cx, cy); g.lineTo(cx + Math.cos(a) * (r - 14), cy + Math.sin(a) * (r - 14)); g.stroke();
    g.fillStyle = '#b08d57'; g.beginPath(); g.arc(cx, cy, 6, 0, 7); g.fill();
    g.fillStyle = warn ? '#ff6a5a' : '#ffb347'; g.font = 'bold 22px Consolas, monospace'; g.textAlign = 'center';
    g.fillText(Math.round(v * 100), cx, cy + r * 0.62);
  }

  updateCompass(yaw) {
    // yaw 0 faces north; heading in degrees clockwise from north
    let hd = (-yaw * 180 / Math.PI) % 360;
    if (hd < 0) hd += 360;
    this.strip.style.left = (130 - hd * 2) + 'px';
  }

  setTarget(text, sub, cls) {
    this.targetEl.innerHTML = '';
    if (text) {
      this.targetEl.appendChild(h('div', {}, text));
      if (sub) this.targetEl.appendChild(h('div', { class: 'sub' }, sub));
    }
    this.crosshair.className = cls || '';
  }

  sleepOverlay(on) { this.sleepEl.style.opacity = on ? '0.94' : '0'; }

  clickToPlay(on) {
    if (!this._ctp) {
      this._ctp = h('div', { style: { position: 'absolute', left: '50%', top: '38%', transform: 'translate(-50%,-50%)', padding: '14px 26px',
        background: 'rgba(10,12,13,.85)', border: '1px solid #8a6d3c', color: '#e0c07a', font: '16px Georgia', letterSpacing: '3px', textTransform: 'uppercase' } },
        'Click to play');
      this.hud.appendChild(this._ctp);
    }
    this._ctp.style.display = on ? '' : 'none';
  }

  // ------------------------------------------------------------------ slots
  slot(addr, item, opts = {}) {
    const el = h('div', { class: 'slot' + (opts.cls ? ' ' + opts.cls : '') + (item ? '' : ' empty-slot'), 'data-addr': addr, 'data-hint': opts.hint || '' });
    if (item) for (const c of slotContent(this.game, item)) el.appendChild(c);
    el.addEventListener('mousedown', (e) => {
      if (!item) return;
      e.preventDefault();
      if (e.shiftKey && e.button === 0) { this.game.link.send({ t: 'inv', op: 'quick', a: addr }); return; }
      if (opts.onclick && e.button === 0 && opts.clickOnly) { opts.onclick(e); return; }
      const n = e.button === 2 ? Math.ceil(item.n / 2) : null;
      this.drag = { addr, n, item };
      this.dragIcon.classList.remove('hidden');
      this.dragIcon.firstChild.style.backgroundImage = `url(${itemIcon(item)})`;
      this.dragIcon.lastChild.textContent = (n || item.n) > 1 ? (n || item.n) : '';
      this.dragIcon.style.left = (e.clientX - 20) + 'px'; this.dragIcon.style.top = (e.clientY - 20) + 'px';
      this.hideTip();
    });
    el.addEventListener('dblclick', () => { if (opts.ondbl && item) opts.ondbl(item); });
    el.addEventListener('mouseenter', () => { if (item && !this.drag) this.showTip(item, undefined, el); });
    el.addEventListener('mouseleave', () => this.hideTip());
    return el;
  }

  showTip(item, extra, src) {
    clear(this.tooltip).appendChild(tooltipContent(this.game, item, extra));
    this.tooltip.classList.remove('hidden');
    this._tipSrc = src || (this.windows.length ? this.windows[this.windows.length - 1].el : null);
  }
  hideTip() { this.tooltip.classList.add('hidden'); this._tipSrc = null; }
}

export function itemName(game, it) {
  if (!it) return '';
  if (it.name && (it.k.startsWith('cloth:') || it.author || it.k === 'deed')) return it.name;
  const d = game.reg.items[it.k];
  return d ? d.name : it.k;
}

export function slotContent(game, it) {
  const out = [h('div', { class: 'icon', style: { backgroundImage: `url(${itemIcon(it)})` } })];
  if (it.n > 1) out.push(h('span', { class: 'cnt' }, it.n));
  const d = game.reg.items[it.k];
  const dur = d && d.tool ? d.tool.dur : null;
  if (it.d !== undefined && dur) {
    const f = clamp(it.d / dur);
    if (f < 0.999) out.push(h('div', { class: 'dur' }, h('div', { style: { width: (f * 100) + '%', background: f > 0.5 ? '#7ad84a' : f > 0.2 ? '#e8c040' : '#e84a3a' } })));
  }
  if (it.k.startsWith('cloth:') && it.q > 1) out.push(h('span', { class: 'qual', style: { color: ['', '#9f9', '#dd8', '#e95', '#f66', '#f44'][it.q] } }, 'Q' + it.q));
  return out;
}

const QUAL = ['', 'New', 'Good', 'Worn', 'Shabby', 'Filthy & torn'];

export function tooltipContent(game, it, extra) {
  const d = game.reg.items[it.k];
  const box = h('div');
  box.appendChild(h('div', { class: 'tt-name' }, itemName(game, it) + (it.n > 1 ? ' ×' + it.n : '')));
  if (it.k.startsWith('cloth:')) {
    const t = game.reg.clothes[it.k.split(':')[1]];
    box.appendChild(h('div', { class: 'tt-cat' }, 'Clothing — ' + titleCase(it.slot || (t && t.slot) || '')));
    box.appendChild(h('div', { class: 'tt-line' }, 'Condition: ' + (QUAL[it.q || 1] || '')));
    if (it.pat && it.pat !== 'solid') box.appendChild(h('div', { class: 'tt-line' }, 'Pattern: ' + it.pat));
    box.appendChild(h('div', { class: 'tt-line muted' }, 'Selling or trading lowers its condition by one step.'));
  } else if (d) {
    box.appendChild(h('div', { class: 'tt-cat' }, titleCase(d.cat)));
    if (d.tool) box.appendChild(h('div', { class: 'tt-line' }, `Tool: ${d.tool.kind} (tier ${d.tool.tier})` + (it.d !== undefined ? ` — ${it.d}/${d.tool.dur}` : '')));
    if (d.weapon) box.appendChild(h('div', { class: 'tt-line' }, `Damage ${d.weapon.dmg} ${d.weapon.type}, reach ${d.weapon.reach}` + (d.weapon.ammo ? `, ammo: ${game.reg.items[d.weapon.ammo]?.name || d.weapon.ammo}` : '')));
    if (d.food) box.appendChild(h('div', { class: 'tt-line' }, `Nutrition ${d.food.nutrition || 0}, water ${d.food.hydration || 0}` + (d.food.alcohol ? `, alcohol ${Math.round(d.food.alcohol * 100)}%` : '')));
    if (d.potion) box.appendChild(h('div', { class: 'tt-line' }, 'Effects: ' + (d.potion.effects || []).map((e) => e[0].replace(/_/g, ' ')).join(', ')));
    if (d.seed) box.appendChild(h('div', { class: 'tt-line' }, 'Plant on ' + (d.seed.plant === 'crop' ? 'tilled farmland' : 'soil') + ' (right click).'));
    if (d.tags && d.tags.length) box.appendChild(h('div', { class: 'tt-line muted' }, d.tags.slice(0, 6).join(', ')));
    box.appendChild(h('div', { class: 'tt-line', style: { color: '#e0c07a' } }, 'Value ' + fmtMoney(d.value * (it.n || 1))));
  }
  if (it.g) box.appendChild(h('div', { class: 'tt-line', style: { color: '#9fd' } }, 'Carries a genome — breedable'));
  if (it.author) box.appendChild(h('div', { class: 'tt-line muted' }, 'by ' + it.author));
  if (it.text) box.appendChild(h('div', { class: 'tt-line', style: { fontStyle: 'italic' } }, it.text.slice(0, 140) + (it.text.length > 140 ? '…' : '')));
  if (it.fav) box.appendChild(h('div', { class: 'tt-line', style: { color: '#ffd84a' } }, '★ A treasured possession'));
  if (extra) box.appendChild(extra);
  return box;
}

export function keyHint(game, action) {
  const k = game.settings.controls.keys[action] || [];
  return k.filter(Boolean).map(keyName).join(' / ');
}
