// Main menu: Continue, New World, a scrollable list of saved worlds, Settings, Quit - and your
// favourite NPC standing on the right, alive, watching the mouse and talking with you.
import { h, clear, panel, titleCase, timeAgo } from './util.js';
import { apiGet, apiPost, Link } from './net.js';
import { Portrait } from './portrait.js';
import { SettingsWindow } from './settings.js';
import { matureAck, showMatureNotice } from './mature.js';
import { icon } from './icons.js';
import { uiConfirm, uiAlert } from './dialog.js';

const ANIM_EXPR = { wave: ['happy', 0.7], laugh: ['happy', 1], shrug: ['curious', 0.4], nod: ['content', 0.5], think: ['curious', 0.6], blush: ['blushing', 0.8], hug: ['smitten', 0.8] };
const EMO_EXPR = { joy: 'happy', sadness: 'sad', anger: 'angry', surprise: 'surprised', affection: 'smitten', embarrassment: 'blushing', curiosity: 'curious' };

export class Menu {
  constructor(boot) {
    this.boot = boot;
    this.el = null;
    this.mode = 'home';
    this.saves = [];
    this.sel = null;
    this.portrait = null;
    this.windows = [];
  }

  async show() {
    const root = document.getElementById('ui');
    if (this.el) this.el.remove();
    this.el = h('div', { id: 'menu', class: 'screen' }, icon('emblem', 'menu-watermark'));
    root.appendChild(this.el);
    this.boot.input.uiMode = true;
    this.boot.input.unlock();
    this.left = h('div', { class: 'left' });
    this.mid = h('div', { class: 'menu-mid' });
    this.fav = h('div', { class: 'fav' });
    this.el.appendChild(this.left);
    this.el.appendChild(this.mid);
    this.el.appendChild(this.fav);
    this.el.appendChild(h('div', { class: 'version' }, `${this.boot.title} v${this.boot.version}`));
    await this.refreshSaves();
    this.renderLeft();
    this.renderMid();
    this.renderFav();
    // the 18+ notice, the first time in this browser (not waited for: show() resolves as before)
    if (!matureAck()) showMatureNotice(this.el, null);
  }

  hide() {
    if (this.portrait) { this.portrait.dispose(); this.portrait = null; }
    if (this.el) { this.el.remove(); this.el = null; }
  }

  async refreshSaves() {
    try { this.saves = (await apiGet('saves')).saves || []; } catch (e) { this.saves = []; }
    try { this.profile = await apiGet('profile'); } catch (e) { this.profile = {}; }
  }

  renderLeft() {
    const b = clear(this.left);
    b.appendChild(h('div', { class: 'logo' }, icon('emblem', 'logo-emblem'),
      h('div', {}, h('div', { class: 'logo-txt' }, 'RUST', h('span', { class: 'amp' }, ' & '), h('br'), 'BLOOM'), h('small', {}, 'Sentient World'))));
    const last = this.profile && this.profile.last_world && this.saves.find((s) => s.dir === this.profile.last_world);
    const btn = (label, ic, fn, cls = '') => h('button', { class: 'btn ' + cls, onclick: fn }, icon(ic), label);
    b.appendChild(h('div', { class: 'menu-btns' },
      last ? btn('Continue — ' + last.name, 'play', () => this.load(last.dir), 'primary') : null,
      btn('New world', 'newworld', () => { this.mode = 'new'; this.renderMid(); }, last ? '' : 'primary'),
      btn('Load world (' + this.saves.length + ')', 'folder', () => { this.mode = 'load'; this.renderMid(); }),
      btn('Settings', 'settings', () => this.openSettings()),
      btn('Quit', 'power', () => this.quit(), 'danger')));
    b.appendChild(h('div', { class: 'muted', style: { marginTop: 'auto', fontSize: '12px', lineHeight: '1.6' } },
      'A living world that keeps turning while you are away. Every person has a body, a mind, a family and a past. ',
      'Click the game window to capture the mouse; Esc releases it.'));
  }

  renderMid() {
    const b = clear(this.mid);
    if (this.el) this.el.classList.toggle('nw-open', this.mode === 'new');
    if (this.mode === 'new') return this.newForm(b);
    if (this.mode === 'load') return this.loadList(b);
    if (this.mode === 'progress') return;
    // home: a little welcome
    b.appendChild(h('div', { class: 'panel welcome' },
      h('h3', {}, 'Welcome'),
      h('p', { class: 'muted' }, 'Generate a world with centuries of history, hundreds of towns and thousands of people, or return to one you know. '
        + 'Pick a favourite person in your world (talk to them and choose ', h('span', { class: 'inline-btn' }, icon('star'), 'Favourite'), ') and they will wait for you here.'),
      this.saves.length ? h('div', { class: 'muted' }, `${this.saves.length} saved world${this.saves.length > 1 ? 's' : ''}.`) : null));
  }

  // ------------------------------------------------------------------ the New World screen
  // Built from the server's description of the world options (GET /api/world_options, sentient/world/options.py):
  // sections, a short description under every option, an Advanced fold, and on the right a quick preview of the world
  // the seed and options make (GET /api/preview.png) with what creating it will take.
  async newForm(b) {
    if (!this._schema) { try { this._schema = await apiGet('world_options'); } catch (e) { this._schema = null; } }
    if (this.mode !== 'new') return;
    const sc = this._schema;
    if (!sc) return this.newFormBasic(b);
    clear(b);
    const st = this._nw || (this._nw = { world: {}, adv: false, seed: String(Math.floor(Math.random() * 2147483646) + 1), size: 4096,
      name: 'New World', pname: 'Wanderer', start: 'town', party: true });
    const opts = [];
    for (const sec of sc.sections) for (const o of sec.options) opts.push(o);
    const defaults = () => { for (const o of opts) st.world[o.key] = Array.isArray(o.default) ? o.default.slice() : o.default; };
    if (!Object.keys(st.world).length) defaults();
    const stop = (el) => { el.addEventListener('keydown', (e) => e.stopPropagation()); return el; };
    const p = panel('Create a new world', { cls: 'newworld', noclose: true, icon: 'newworld' });
    const form = h('div', { class: 'nw-form scroll' });
    const side = h('div', { class: 'nw-side' });
    p.body.appendChild(h('div', { class: 'nw' }, form, side));
    const advEls = [];
    const row = (label, el, desc, adv) => {
      const d = desc instanceof Node ? desc : (desc ? h('div', { class: 'desc' }, desc) : null);
      const r = h('div', { class: 'nw-row' + (adv ? ' adv' : '') }, h('div', { class: 'nw-label' }, label, d), h('div', { class: 'nw-ctl' }, el));
      if (adv) advEls.push(r);
      return r;
    };
    const section = (title, ...rows) => h('div', { class: 'nw-sec' }, h('h3', {}, title), ...rows);
    // -- the world
    const name = stop(h('input', { type: 'text', value: st.name, maxlength: 40, oninput: () => { st.name = name.value; } }));
    const seed = stop(h('input', { type: 'text', value: st.seed, style: { width: '150px' }, oninput: () => { st.seed = seed.value; this._nwPreview(); } }));
    const dice = h('button', { class: 'btn small', title: 'Another seed', onclick: () => {
      st.seed = seed.value = String(Math.floor(Math.random() * 2147483646) + 1); this._nwPreview(); } }, icon('dice'), 'Roll');
    const size = h('select', { onchange: () => { st.size = +size.value; this._nwSummary(); this._nwPreview(); } },
      sc.sizes.map((z) => h('option', { value: z.size, selected: z.size === st.size }, `${z.label} (${z.size} × ${z.size})`)));
    form.appendChild(section('World',
      row('World name', name),
      row('Seed', h('div', { class: 'row' }, seed, dice), 'Same seed and options, same world'),
      row('Size', size, 'Centuries of history are written for every world: peoples, wars, trade, a lost age')));
    // -- the options of each section, drawn from the schema
    const wordOf = (o, v) => {
      if (o.words.length === 5) {
        // [at the minimum, below the default, the default, above it, at the maximum]
        if (Math.abs(v - o.default) < 1e-6) return o.words[2];
        if (v <= o.min + 1e-6) return o.words[0];
        if (v >= o.max - 1e-6) return o.words[4];
        return v < o.default ? o.words[1] : o.words[3];
      }
      if (Math.abs(v - o.default) < 1e-6) return o.words[1];
      const span = v < o.default ? (o.default - o.min) : (o.max - o.default);
      const pct = Math.round(Math.abs(v - o.default) / (span || 1) * 100);
      const w = v < o.default ? o.words[0] : o.words[2];
      return pct >= 100 ? w : `${w} · ${pct}%`;
    };
    const ctl = (o) => {
      const v = st.world[o.key];
      if (o.type === 'choice') {
        const desc = h('div', { class: 'desc' });
        const setDesc = () => { const c = o.choices.find((c) => c.value === st.world[o.key]); desc.textContent = c ? c.desc : ''; };
        const sel = h('select', { onchange: () => { st.world[o.key] = sel.value; setDesc(); this._nwSummary(); this._nwPreview(); } },
          o.choices.map((c) => h('option', { value: c.value, selected: c.value === v }, c.label)));
        setDesc();
        desc.classList.add('nw-cdesc');
        return row(o.label, h('div', {}, sel, desc), o.desc, o.advanced);
      }
      if (o.type === 'slider') {
        const lab = h('span', { class: 'nw-word' }, wordOf(o, v));
        const rng = h('input', { type: 'range', min: o.min, max: o.max, step: o.step, value: v, oninput: () => {
          st.world[o.key] = +rng.value; lab.textContent = wordOf(o, +rng.value); this._nwSummary(); this._nwPreview(); } });
        return row(o.label, h('div', { class: 'nw-slider' }, rng, lab), o.desc, o.advanced);
      }
      if (o.type === 'bool') {
        const cb = h('input', { type: 'checkbox', checked: !!v, onchange: () => { st.world[o.key] = cb.checked; this._nwSummary(); } });
        return row(o.label, cb, o.desc, o.advanced);
      }
      if (o.type === 'multi') {
        const box = h('div', { class: 'nw-multi' });
        for (const c of o.choices) {
          const cb = h('input', { type: 'checkbox', checked: v.includes(c.value), onchange: () => {
            const cur = new Set(st.world[o.key]);
            if (cb.checked) cur.add(c.value); else cur.delete(c.value);
            st.world[o.key] = o.choices.map((x) => x.value).filter((x) => cur.has(x));
            this._nwSummary(); this._nwPreview();
          } });
          box.appendChild(h('label', { class: 'nw-chk' }, cb, ' ', c.label));
        }
        return row(o.label, box, o.desc, o.advanced);
      }
      return null;
    };
    for (const sec of sc.sections) form.appendChild(section(sec.title, ...sec.options.map(ctl)));
    // -- you
    const pname = stop(h('input', { type: 'text', value: st.pname, maxlength: 24, oninput: () => { st.pname = pname.value; } }));
    const start = h('select', { onchange: () => { st.start = start.value; } },
      (sc.starts || []).map((s_) => h('option', { value: s_.value, selected: s_.value === st.start }, s_.label)));
    const party = h('input', { type: 'checkbox', checked: st.party, onchange: () => { st.party = party.checked; } });
    form.appendChild(section('You',
      row('Your name', pname),
      row('Start in', start, 'Where you wake: a place of that kind, if the world has one'),
      row('Adventuring party', party, 'Begin with companions and their animals')));
    const advToggle = h('input', { type: 'checkbox', checked: st.adv, onchange: () => { st.adv = advToggle.checked; showAdv(); } });
    const showAdv = () => { for (const r of advEls) r.classList.toggle('hidden', !st.adv); };
    showAdv();
    // -- the preview, the summary and the buttons
    this._nwImg = h('img', { class: 'nw-map', alt: '' });
    this._nwMsg = h('div', { class: 'nw-prev-msg' }, 'Drawing the land...');
    this._nwSum = h('div', { class: 'nw-sum' });
    const go = h('button', { class: 'btn primary nw-go' }, icon('sprout'), 'Create world');
    go.addEventListener('click', async () => {
      if (!matureAck()) { showMatureNotice(this.el, () => go.click()); return; }      // (the 18+ notice first)
      go.disabled = true;
      try {
        const r = await apiPost('new', { name: st.name, seed: st.seed || null, size: st.size, player_name: st.pname, start: st.start,
          party: st.party, world: st.world });
        if (!r.ok) throw new Error('Another world is being created or loaded.');
        this.progress('Creating ' + st.name);
      } catch (e) { go.disabled = false; uiAlert(e.message, { title: 'Not now', icon: 'hourglass' }); }
    });
    const reset = h('button', { class: 'btn small', onclick: () => { defaults(); this.newForm(b); } }, icon('reset'), 'Defaults');
    side.appendChild(h('div', { class: 'nw-prev' }, this._nwImg, this._nwMsg));
    side.appendChild(h('div', { class: 'nw-cap muted' }, 'A quick sketch of the land from the seed and options: the real map, its rivers, towns and roads, is drawn when the world is made.'));
    side.appendChild(this._nwSum);
    side.appendChild(h('label', { class: 'nw-chk nw-advt' }, advToggle, ' Show advanced options'));
    side.appendChild(h('div', { class: 'row', style: { marginTop: 'auto' } }, reset, h('div', { class: 'grow' }), go));
    b.appendChild(p);
    this._nwSummary();
    this._nwPreview(true);
    setTimeout(() => name.focus(), 50);
  }

  _nwSummary() {
    const st = this._nw, sc = this._schema, el = this._nwSum;
    if (!st || !sc || !el) return;
    const z = sc.sizes.find((x) => x.size === st.size) || sc.sizes[1];
    const land = sc.sections[0].options[0].choices.find((c) => c.value === st.world.terrain);
    const era = sc.sections[1].options[0].choices.find((c) => c.value === st.world.era);
    const t = (s) => s >= 120 ? `about ${Math.round(s / 60)} minutes` : `about ${Math.round(s / 5) * 5} seconds`;
    clear(el).appendChild(h('div', { class: 'nw-sum-head' }, `${land ? land.label : ''}${era && era.value !== 'mixed' ? ' · ' + era.label : ''}`));
    el.appendChild(h('div', { class: 'kv' },
      h('span', {}, 'Size'), h('span', {}, `${z.size} × ${z.size} blocks`),
      h('span', {}, 'Towns'), h('span', {}, z.towns),
      h('span', {}, 'Creating it'), h('span', {}, t(z.secs)),
      h('span', {}, 'Memory'), h('span', {}, `about ${z.mem} MB`),
      h('span', {}, 'On disk'), h('span', {}, `about ${z.disk} MB at first`)));
    if (z.lazy) el.appendChild(h('div', { class: 'desc', style: { marginTop: '6px' } },
      'A world this large wakes as you travel: the towns near where you start are peopled at once, the others the first time someone comes near.'));
  }

  _nwPreview(now) {
    clearTimeout(this._nwT);
    this._nwT = setTimeout(() => {
      const st = this._nw;
      if (!st || !this._nwImg) return;
      const q = `seed=${encodeURIComponent(st.seed || '')}&size=${st.size}&opts=${encodeURIComponent(JSON.stringify(st.world))}`;
      const n = (this._nwN = (this._nwN || 0) + 1);
      this._nwMsg.textContent = 'Drawing the land...';
      this._nwMsg.classList.remove('hidden');
      const img = new Image();
      img.onload = () => { if (n === this._nwN && this._nwImg) { this._nwImg.src = img.src; this._nwMsg.classList.add('hidden'); } };
      img.onerror = () => { if (n === this._nwN && this._nwMsg) this._nwMsg.textContent = 'No preview (the server is busy)'; };
      img.src = '/api/preview.png?' + q;
    }, now ? 0 : 450);
  }

  newFormBasic(b) {
    // (the form as it was, if the server cannot describe the world options)
    const p = panel('Create a new world', { style: { maxWidth: '620px' }, noclose: true, icon: 'newworld' });
    const field = (label, el, desc) => h('div', { class: 'set-row' }, h('div', {}, label, desc ? h('div', { class: 'desc' }, desc) : null), el);
    const stop = (el) => { el.addEventListener('keydown', (e) => e.stopPropagation()); return el; };
    const name = stop(h('input', { type: 'text', value: 'New World', maxlength: 40 }));
    const seed = stop(h('input', { type: 'text', placeholder: 'random' }));
    const pname = stop(h('input', { type: 'text', value: 'Wanderer', maxlength: 24 }));
    const size = h('select', {}, h('option', { value: 2048 }, 'Region (2048 × 2048) — quicker'), h('option', { value: 4096, selected: true }, 'Continent (4096 × 4096)'),
      h('option', { value: 8192 }, 'Vast lands (8192 × 8192) — slow'));
    const start = h('select', {}, h('option', { value: 'town' }, 'A town or village'), h('option', { value: 'city' }, 'A city'));
    const party = h('input', { type: 'checkbox', checked: true });
    p.body.appendChild(field('World name', name));
    p.body.appendChild(field('Seed', seed, 'Same seed, same world'));
    p.body.appendChild(field('Size', size, 'Centuries of history are written for every world: peoples, wars, trade, a lost age'));
    p.body.appendChild(field('Your name', pname));
    p.body.appendChild(field('Start in', start));
    p.body.appendChild(field('Adventuring party', party, 'Begin with companions and their animals'));
    const go = h('button', { class: 'btn primary', style: { marginTop: '12px' } }, icon('sprout'), 'Create world');
    go.addEventListener('click', async () => {
      if (!matureAck()) { showMatureNotice(this.el, () => go.click()); return; }      // (the 18+ notice first)
      go.disabled = true;
      try {
        const r = await apiPost('new', { name: name.value, seed: seed.value || null, size: +size.value, player_name: pname.value, start: start.value, party: party.checked });
        if (!r.ok) throw new Error('Another world is being created or loaded.');
        this.progress('Creating ' + name.value);
      } catch (e) { go.disabled = false; uiAlert(e.message, { title: 'Not now', icon: 'hourglass' }); }
    });
    p.body.appendChild(go);
    b.appendChild(p);
    setTimeout(() => name.focus(), 50);
  }

  loadList(b) {
    const p = panel('Saved worlds', { style: { maxWidth: '760px' }, noclose: true, icon: 'folder' });
    const list = h('div', { class: 'saves scroll' });
    if (!this.saves.length) list.appendChild(h('div', { class: 'muted' }, 'No saved worlds yet.'));
    for (const s of this.saves) {
      const row = h('div', { class: 'save' + (this.sel === s.dir ? ' sel' : '') }, icon('globe'),
        h('div', { class: 'grow' }, h('div', { class: 'nm' }, s.name),
          h('div', { class: 'meta' }, `${s.type || 'Continents'} • ${s.size || '?'} × ${s.size || '?'} • ${s.label || 'day ' + s.day} • ${s.towns || '?'} towns • ${s.npcs || '?'} people • seed ${s.seed}`),
          h('div', { class: 'meta' }, 'Last played ' + timeAgo(s.last_played) + (s.player_town ? ' • started in ' + s.player_town : ''))),
        h('button', { class: 'btn primary', onclick: (e) => { e.stopPropagation(); this.load(s.dir); } }, icon('play'), 'Play'),
        h('button', { class: 'btn danger', onclick: async (e) => {
          e.stopPropagation();
          if (!(await uiConfirm(`Delete "${s.name}" forever? Its people, towns and history go with it.`, { title: 'Delete a world', ok: 'Delete', okIcon: 'trash', danger: true, icon: 'trash' }))) return;
          await apiPost('delete', { dir: s.dir });
          await this.refreshSaves(); this.renderLeft(); this.renderMid();
        } }, icon('trash'), 'Delete'));
      row.addEventListener('click', () => { this.sel = s.dir; this.renderMid(); });
      row.addEventListener('dblclick', () => this.load(s.dir));
      list.appendChild(row);
    }
    p.body.appendChild(list);
    b.appendChild(p);
  }

  async load(dir) {
    if (!matureAck()) return showMatureNotice(this.el, () => this.load(dir));       // Continue, Play: the 18+ notice first
    try {
      const st = await apiGet('state');
      if (st.session && st.world && this.saves.find((s) => s.dir === dir && s.name === st.world)) { this.boot.startGame(); return; }
      const r = await apiPost('load', { dir });
      if (!r.ok) throw new Error('Busy, try again in a moment.');
      this.progress('Loading');
    } catch (e) { uiAlert(e.message, { title: 'Not now', icon: 'hourglass' }); }
  }

  progress(label) {
    this.mode = 'progress';
    const b = clear(this.mid);
    const bar = h('div');
    const msg = h('div', { class: 'muted', style: { marginTop: '8px' } }, 'Starting...');
    // the chronicle, told as it is written: the lost age, the first peoples, then the centuries year by year
    const chron = h('div', { class: 'chronicle hidden' });
    const box = panel(label, { noclose: true, style: { marginTop: '12vh', maxWidth: '640px' }, icon: 'hourglass' });
    box.body.appendChild(h('div', { class: 'bar', style: { width: '100%' } }, bar));
    box.body.appendChild(msg);
    box.body.appendChild(chron);
    b.appendChild(box);
    let told = 0;
    const tell = (line) => {
      let el;
      const m = /^Year (\d+): (.*)$/.exec(line);
      if (m) el = h('div', { class: 'chr-line' }, h('span', { class: 'chr-year' }, m[1]), h('span', {}, m[2]));
      else if (line.startsWith('Before memory:')) el = h('div', { class: 'chr-line chr-lost' }, h('span', { class: 'chr-year' }, 'before'), h('span', {}, line.slice(15)));
      else el = h('div', { class: 'chr-line chr-head' }, line);
      chron.appendChild(el);
      while (chron.childNodes.length > 40) chron.removeChild(chron.firstChild);
      chron.scrollTop = chron.scrollHeight;
    };
    // history is written in seconds; it is told at a reading pace while the towns and their people are made
    const queue = [];
    const pump = () => {
      if (this.mode !== 'progress') return;
      if (queue.length) { tell(queue.shift()); chron.classList.remove('hidden'); }
      setTimeout(pump, queue.length > 40 ? 140 : queue.length > 15 ? 280 : 560);
    };
    pump();
    const poll = async () => {
      try {
        const st = await apiGet('state');
        const j = st.job || {};
        bar.style.width = Math.round((j.progress || 0) * 100) + '%';
        msg.textContent = (j.label || '').startsWith('Year ') ? 'Writing history' : (j.label || '');
        const lines = j.chronicle || [];
        const total = j.chronicle_n || lines.length;
        if (total > told) {
          for (const line of lines.slice(Math.max(0, lines.length - (total - told)))) queue.push(line);
          told = total;
        }
        if (j.error) { msg.textContent = 'Failed: ' + j.error; msg.style.color = '#ff7a6a'; this.mode = 'home'; return; }
        if (j.done && st.session) { this.boot.startGame(); return; }
      } catch (e) { msg.textContent = 'Waiting for the server...'; }
      setTimeout(poll, 400);
    };
    poll();
  }

  openSettings() {
    const w = new SettingsWindow(this.boot, null);
    const dim = h('div', { class: 'dimmer', onmousedown: () => { dim.remove(); w.el.remove(); } });
    w.el.classList.add('win');
    w.el.closeBtn.addEventListener('click', () => { dim.remove(); w.el.remove(); });
    document.getElementById('ui').appendChild(dim);
    document.getElementById('ui').appendChild(w.el);
  }

  async quit() {
    if (!(await uiConfirm('Save the world and quit the game?', { title: 'Quit', ok: 'Save & quit', okIcon: 'power', danger: true, icon: 'power' }))) return;
    try { await apiPost('shutdown', {}); } catch (e) { /* the server is going away */ }
    document.body.innerHTML = '<div class="screen center quit-screen"><i class="ri ri-emblem"></i><div class="boot-title">RUST<span class="amp">&amp;</span>BLOOM</div>'
      + '<div class="boot-sub">The world is saved. You can close this window.</div></div>';
    setTimeout(() => window.close(), 300);
  }

  // ------------------------------------------------------------------ favourite NPC
  async renderFav() {
    const b = clear(this.fav);
    const fav = this.profile && this.profile.favorite;
    if (!fav || !fav.app) {
      b.appendChild(h('div', { class: 'muted', style: { marginTop: '30vh', textAlign: 'center' } }, 'Your favourite person will wait for you here.'));
      return;
    }
    const canvas = h('canvas');
    b.appendChild(canvas);
    this.portrait = new Portrait(canvas, { fov: 26 });
    const app = Object.assign({}, fav.app);
    this.portrait.setApp(app);
    this.portrait.setState({ anim: 'idle', expr: ['content', 0.4] });
    const line = h('div', { class: 'fav-line' }, '');
    const inp = h('input', { type: 'text', placeholder: 'Say something to ' + (fav.name || '').split(' ')[0] + '...', style: { width: '100%', marginTop: '6px' } });
    const card = h('div', { class: 'panel fav-card' }, h('div', { class: 'fav-name' }, icon('star'), fav.name + (fav.profession ? ' — ' + titleCase(fav.profession) : '')),
      h('div', { class: 'muted' }, `${Math.floor(fav.age || 0)} • from "${fav.world}"`), line, inp);
    b.appendChild(card);
    const say = (r) => {
      if (!r || !r.say) return;
      line.textContent = '“' + r.say + '”';
      const ex = r.anim && ANIM_EXPR[r.anim] ? ANIM_EXPR[r.anim] : r.emotion && EMO_EXPR[r.emotion] ? [EMO_EXPR[r.emotion], 0.7] : ['content', 0.5];
      this.portrait.setState({ expr: ex, anim: r.anim === 'wave' ? 'talk' : r.anim === 'think' ? 'look_down' : 'talk', speech: 1 });
      this.boot.audio.voice(fav.id || 'fav', r.say, 2);
      clearTimeout(this._talkT);
      this._talkT = setTimeout(() => this.portrait && this.portrait.setState({ anim: 'idle', speech: 0, expr: ['content', 0.4] }), 1800 + r.say.length * 45);
    };
    inp.addEventListener('keydown', async (e) => {
      e.stopPropagation();
      if (e.key !== 'Enter' || !inp.value.trim()) return;
      const text = inp.value.trim();
      inp.value = '';
      line.textContent = '...';
      this.portrait.setState({ expr: ['curious', 0.6] });
      try { say(await apiPost('menu_npc/talk', { text })); } catch (err) { line.textContent = ''; }
    });
    canvas.addEventListener('click', () => {
      // a tap on the shoulder: they notice and react in persona
      this.portrait.setState({ expr: ['surprised', 0.6] });
      setTimeout(() => this.portrait && this.portrait.setState({ expr: ['happy', 0.6] }), 600);
    });
    try { say(await apiPost('menu_npc/greet', {})); } catch (e) { /* offline */ }
  }
}
