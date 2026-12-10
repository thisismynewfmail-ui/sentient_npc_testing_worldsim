// Main menu: Continue, New World, a scrollable list of saved worlds, Settings, Quit - and your
// favourite NPC standing on the right, alive, watching the mouse and talking with you.
import { h, clear, panel, titleCase, timeAgo } from './util.js';
import { apiGet, apiPost, Link } from './net.js';
import { Portrait } from './portrait.js';
import { SettingsWindow } from './settings.js';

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
    this.el = h('div', { id: 'menu', class: 'screen' });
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
    b.appendChild(h('div', { class: 'logo' }, 'SENTIENT', h('br'), 'WORLD', h('small', {}, 'Rust & Bloom')));
    const last = this.profile && this.profile.last_world && this.saves.find((s) => s.dir === this.profile.last_world);
    const btn = (label, fn, cls = '') => h('button', { class: 'btn ' + cls, onclick: fn }, label);
    b.appendChild(h('div', { class: 'menu-btns' },
      last ? btn('Continue — ' + last.name, () => this.load(last.dir), 'primary') : null,
      btn('New world', () => { this.mode = 'new'; this.renderMid(); }, last ? '' : 'primary'),
      btn('Load world (' + this.saves.length + ')', () => { this.mode = 'load'; this.renderMid(); }),
      btn('Settings', () => this.openSettings()),
      btn('Quit', () => this.quit(), 'danger')));
    b.appendChild(h('div', { class: 'muted', style: { marginTop: 'auto', fontSize: '12px', lineHeight: '1.6' } },
      'A living world that keeps turning while you are away. Every person has a body, a mind, a family and a past. ',
      'Click the game window to capture the mouse; Esc releases it.'));
  }

  renderMid() {
    const b = clear(this.mid);
    if (this.mode === 'new') return this.newForm(b);
    if (this.mode === 'load') return this.loadList(b);
    if (this.mode === 'progress') return;
    // home: a little welcome
    b.appendChild(h('div', { style: { marginTop: '18vh', maxWidth: '520px' } },
      h('h3', {}, 'Welcome'),
      h('p', { class: 'muted' }, 'Generate a world with centuries of history, hundreds of towns and thousands of people, or return to one you know. '
        + 'Pick a favourite person in your world (talk to them and choose ★ Favourite) and they will wait for you here.'),
      this.saves.length ? h('div', { class: 'muted' }, `${this.saves.length} saved world${this.saves.length > 1 ? 's' : ''}.`) : null));
  }

  newForm(b) {
    const p = panel('Create a new world', { style: { maxWidth: '620px' }, noclose: true });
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
    const go = h('button', { class: 'btn primary', style: { marginTop: '12px' } }, 'Create world');
    go.addEventListener('click', async () => {
      go.disabled = true;
      try {
        const r = await apiPost('new', { name: name.value, seed: seed.value || null, size: +size.value, player_name: pname.value, start: start.value, party: party.checked });
        if (!r.ok) throw new Error('Another world is being created or loaded.');
        this.progress('Creating ' + name.value);
      } catch (e) { go.disabled = false; alert(e.message); }
    });
    p.body.appendChild(go);
    b.appendChild(p);
    setTimeout(() => name.focus(), 50);
  }

  loadList(b) {
    const p = panel('Saved worlds', { style: { maxWidth: '760px' }, noclose: true });
    const list = h('div', { class: 'saves scroll' });
    if (!this.saves.length) list.appendChild(h('div', { class: 'muted' }, 'No saved worlds yet.'));
    for (const s of this.saves) {
      const row = h('div', { class: 'save' + (this.sel === s.dir ? ' sel' : '') },
        h('div', { class: 'grow' }, h('div', { class: 'nm' }, s.name),
          h('div', { class: 'meta' }, `${s.label || 'day ' + s.day} • ${s.towns || '?'} towns • ${s.npcs || '?'} people • ${s.size || '?'} wide • seed ${s.seed}`),
          h('div', { class: 'meta' }, 'Last played ' + timeAgo(s.last_played) + (s.player_town ? ' • started in ' + s.player_town : ''))),
        h('button', { class: 'btn primary', onclick: (e) => { e.stopPropagation(); this.load(s.dir); } }, 'Play'),
        h('button', { class: 'btn danger', onclick: async (e) => {
          e.stopPropagation();
          if (!confirm(`Delete "${s.name}" forever?`)) return;
          await apiPost('delete', { dir: s.dir });
          await this.refreshSaves(); this.renderLeft(); this.renderMid();
        } }, 'Delete'));
      row.addEventListener('click', () => { this.sel = s.dir; this.renderMid(); });
      row.addEventListener('dblclick', () => this.load(s.dir));
      list.appendChild(row);
    }
    p.body.appendChild(list);
    b.appendChild(p);
  }

  async load(dir) {
    try {
      const st = await apiGet('state');
      if (st.session && st.world && this.saves.find((s) => s.dir === dir && s.name === st.world)) { this.boot.startGame(); return; }
      const r = await apiPost('load', { dir });
      if (!r.ok) throw new Error('Busy, try again in a moment.');
      this.progress('Loading');
    } catch (e) { alert(e.message); }
  }

  progress(label) {
    this.mode = 'progress';
    const b = clear(this.mid);
    const bar = h('div');
    const msg = h('div', { class: 'muted', style: { marginTop: '8px' } }, 'Starting...');
    // the chronicle, told as it is written: the lost age, the first peoples, then the centuries year by year
    const chron = h('div', { class: 'chronicle hidden' });
    const box = panel(label, { noclose: true, style: { marginTop: '12vh', maxWidth: '640px' } });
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
    if (!confirm('Save and quit the game?')) return;
    try { await apiPost('shutdown', {}); } catch (e) { /* the server is going away */ }
    document.body.innerHTML = '<div style="color:#ddd;font:18px Georgia;padding:40px">The world is saved. You can close this window.</div>';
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
    const card = h('div', { class: 'panel fav-card' }, h('div', { class: 'fav-name' }, fav.name + (fav.profession ? ' — ' + titleCase(fav.profession) : '')),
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
