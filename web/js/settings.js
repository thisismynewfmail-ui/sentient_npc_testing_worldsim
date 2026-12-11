// Settings: controls (two bindings per action, FOV, sensitivity...), graphics, gameplay (ageing,
// Bright Night, seasons), audio, appearance and the LLM endpoint with sampling and template preview.
import { h, panel, clear, titleCase } from './util.js';
import { apiGet, apiPost } from './net.js';
import { ACTION_LABELS, keyName } from './input.js';
import { icon } from './icons.js';
import { uiConfirm } from './dialog.js';

const SEASONS = ['spring', 'summer', 'autumn', 'winter'];

export class SettingsWindow {
  constructor(boot, game) {
    this.boot = boot;
    this.game = game;
    this.kind = 'settings';
    this.s = JSON.parse(JSON.stringify(boot.settings));
    this.tab = 'controls';
    this.el = panel('Settings', { id: 'settings', icon: 'settings' });
    this.el.style.display = 'flex';
    this.el.style.flexDirection = 'column';
    this.render();
  }
  refresh() { this.render(); }

  async save(patch) {
    try {
      const res = await apiPost('settings', patch);
      this.boot.applySettings(res);
      this.s = JSON.parse(JSON.stringify(res));
    } catch (e) { console.warn(e); }
  }

  row(label, control, desc) {
    return h('div', { class: 'set-row' }, h('div', {}, h('div', {}, label), desc ? h('div', { class: 'desc' }, desc) : null), h('div', { class: 'row' }, control));
  }

  range(path, min, max, step, fmt) {
    const v = this._get(path);
    const out = h('span', { class: 'mono', style: { width: '56px' } }, fmt ? fmt(v) : v);
    const r = h('input', { type: 'range', min, max, step, value: v, style: { width: '260px' } });
    r.addEventListener('input', () => { out.textContent = fmt ? fmt(+r.value) : r.value; });
    r.addEventListener('change', () => this.save(this._patch(path, +r.value)));
    return [r, out];
  }
  check(path) {
    const c = h('input', { type: 'checkbox', checked: !!this._get(path) });
    c.addEventListener('change', () => this.save(this._patch(path, c.checked)));
    return c;
  }
  text(path, opts = {}) {
    const i = h('input', { type: opts.type || 'text', value: this._get(path) ?? '', placeholder: opts.placeholder || '', style: { width: opts.width || '320px' } });
    i.addEventListener('keydown', (e) => e.stopPropagation());
    i.addEventListener('change', () => {
      let v = i.value;
      if (opts.num) v = v === '' ? null : +v;
      this.save(this._patch(path, v));
    });
    return i;
  }
  select(path, options) {
    const cur = this._get(path);
    const s = h('select', {}, options.map(([v, l]) => h('option', { value: v ?? '', selected: String(cur ?? '') === String(v ?? '') }, l)));
    s.addEventListener('change', () => this.save(this._patch(path, s.value === '' ? null : (isNaN(+s.value) || typeof options[0][0] === 'string' ? s.value : +s.value))));
    return s;
  }
  _get(path) { return path.split('.').reduce((o, k) => (o ? o[k] : undefined), this.s); }
  _patch(path, v) {
    const keys = path.split('.');
    const root = {};
    let o = root;
    keys.forEach((k, i) => { if (i === keys.length - 1) o[k] = v; else { o[k] = {}; o = o[k]; } });
    return root;
  }

  render() {
    const b = clear(this.el.body);
    b.style.display = 'flex'; b.style.flexDirection = 'column'; b.style.overflow = 'hidden';
    const tabs = h('div', { class: 'tabs' }, [['controls', 'Controls', 'mouse'], ['keys', 'Key bindings', 'key'], ['graphics', 'Graphics', 'monitor'], ['gameplay', 'Gameplay & seasons', 'dice'],
      ['appearance', 'Your look', 'mirror'], ['audio', 'Audio', 'speaker'], ['llm', 'AI / LLM', 'chip']].map(([k, l, ic]) =>
      h('div', { class: 'tab' + (this.tab === k ? ' active' : ''), onclick: () => { this.tab = k; this.render(); } }, icon(ic), l)));
    const body = h('div', { class: 'scroll', style: { flex: '1', padding: '8px 4px' } });
    b.appendChild(tabs);
    b.appendChild(body);
    this[this.tab](body);
    b.appendChild(h('div', { class: 'row', style: { paddingTop: '10px' } }, icon('seal'), h('span', { class: 'muted' }, 'Changes are saved immediately.'),
      h('button', { class: 'btn danger right', onclick: async () => { if (!(await uiConfirm('Every setting back to its default - your keys, graphics, gameplay, look, sound and the LLM?', { title: 'Reset settings', ok: 'Reset', okIcon: 'reset', danger: true, icon: 'settings' }))) return; const r = await apiPost('settings/reset', {}); this.boot.applySettings(r); this.s = JSON.parse(JSON.stringify(r)); this.render(); } }, icon('reset'), 'Reset to defaults')));
  }

  controls(el) {
    el.appendChild(this.row('Field of view', this.range('controls.fov', 50, 120, 1, (v) => v + '°'), 'Default 90'));
    el.appendChild(this.row('Mouse sensitivity', this.range('controls.sensitivity', 0.1, 4, 0.05, (v) => (+v).toFixed(2))));
    el.appendChild(this.row('Invert mouse Y', this.check('controls.invert_y')));
    el.appendChild(this.row('Toggle crouch', this.check('controls.toggle_crouch'), 'Press once instead of holding'));
    el.appendChild(this.row('Toggle sprint', this.check('controls.toggle_sprint')));
    el.appendChild(this.row('Raw mouse input', this.check('controls.raw_input'), 'Unaccelerated pointer movement where supported'));
    el.appendChild(this.row('Head bob', this.check('controls.head_bob')));
  }

  keys(el) {
    el.appendChild(h('div', { class: 'muted', style: { marginBottom: '8px' } }, 'Every action has two bindings. Click a key to rebind it (Esc cancels, Backspace clears). Mouse buttons work too.'));
    const keys = this.s.controls.keys;
    for (const a of Object.keys(ACTION_LABELS)) {
      if (!keys[a]) continue;
      const caps = [0, 1].map((i) => {
        const cap = h('span', { class: 'keycap' }, keyName(keys[a][i]));
        cap.addEventListener('click', (e) => {
          e.stopPropagation();
          cap.classList.add('listen'); cap.textContent = 'press...';
          this.boot.input.listen((code) => {
            cap.classList.remove('listen');
            if (code === null) { cap.textContent = keyName(keys[a][i]); return; }
            const pair = [...keys[a]];
            pair[i] = code;
            this.save({ controls: { keys: { [a]: pair } } }).then(() => this.render());
          });
        });
        return cap;
      });
      el.appendChild(this.row(ACTION_LABELS[a], caps));
    }
  }

  graphics(el) {
    el.appendChild(this.row('View distance', this.range('graphics.view_distance', 3, 14, 1, (v) => v + ' chunks'), 'Higher needs a faster PC and CPU for world generation'));
    el.appendChild(this.row('Render scale', this.range('graphics.pixel_ratio', 0.5, 1.5, 0.05, (v) => Math.round(v * 100) + '%')));
    el.appendChild(this.row('Frame limit', this.select('graphics.max_fps', [[0, 'Unlimited (vsync)'], [30, '30'], [60, '60'], [90, '90'], [144, '144']])));
    el.appendChild(this.row('Clouds', this.check('graphics.clouds'), 'Blocky clouds that follow the weather'));
    el.appendChild(this.row('Cloud shadows', this.check('graphics.cloud_shadows'), 'Soft shadows of the clouds drifting over the land'));
    el.appendChild(this.row('Weather particles', this.check('graphics.weather_particles'), 'Rain and snow falling'));
    el.appendChild(this.row('Ambient particles', this.check('graphics.ambient_particles'), 'Falling leaves and petals, steam, chimney and campfire smoke, embers, fireflies (with weather particles on)'));
    el.appendChild(this.row('Lamp glow', this.check('graphics.glow'), 'Lanterns, lamps, neon and fires glow at dusk and at night'));
    el.appendChild(this.row('Biome colours', this.check('graphics.biome_colors'), 'Grass, leaves and water take the colours of their land and season'));
    el.appendChild(this.row('Snow and wet ground', this.check('graphics.ground_fx'), 'Snow lying on the ground, roofs and leaves; surfaces dark and glistening after rain'));
    el.appendChild(this.row('Fog', this.check('graphics.fog'), 'Distance haze and weather fog'));
    el.appendChild(this.row('Sun shadows', this.check('graphics.sun_shadows'), 'Blocks cast shadows in the sun (needs a fast graphics card)'));
    el.appendChild(this.row('NPC detail', this.select('graphics.npc_detail', [['high', 'High'], ['medium', 'Medium'], ['low', 'Low']])));
  }

  gameplay(el) {
    el.appendChild(this.row('Ageing', this.check('gameplay.aging'), 'Off: children still grow up, adults stop ageing at 25'));
    el.appendChild(this.row('Bright Night', this.check('gameplay.bright_night'), 'Nights stay light enough to see'));
    el.appendChild(this.row('Time speed', this.range('gameplay.time_scale', 0.1, 20, 0.1, (v) => '×' + (+v).toFixed(1)), 'One day lasts 20 minutes at ×1'));
    el.appendChild(this.row('The dead rise from graves', this.check('gameplay.grave_zombies'), 'At night, risen dead and skeletons climb out of graveyards and crypts near you (off by default)'));
    el.appendChild(h('h3', {}, 'Seasons'));
    el.appendChild(this.row('Current season', this.select('gameplay.season', [[null, 'Follow the calendar'], ...SEASONS.map((s, i) => [i, titleCase(s)])]), 'Jump straight to a season'));
    el.appendChild(this.row('Pause on season', this.select('gameplay.season_lock', [[null, 'Seasons change normally'], ...SEASONS.map((s, i) => [i, 'Stay in ' + titleCase(s)])]), 'Freeze the world in one season'));
    el.appendChild(h('h3', {}, 'Display'));
    el.appendChild(this.row('Show NPC thoughts', this.check('gameplay.show_thoughts')));
    el.appendChild(this.row('NPC World Subtitles', this.check('gameplay.subtitles'), 'People\'s names and what they say, in the middle of the screen'));
    el.appendChild(this.row('Name tags', this.check('gameplay.show_names')));
    el.appendChild(this.row('Skinnier bodies', this.check('gameplay.skinny'), 'Draw everyone one body form slimmer (classic → slim arms, slim → skinny arms and legs)'));
    el.appendChild(this.row('Blood & injuries', this.check('gameplay.gore')));
    el.appendChild(this.row('Romance', this.check('gameplay.romance'), 'Adult NPCs may court and form couples (never explicit)'));
    el.appendChild(this.row('Strong language (18+)', this.check('gameplay.strong_language'),
      'Once the 18+ notice is accepted: rougher words and rawer distress from people in a Display Stand\'s field and those who see them (never sexual)'));
    el.appendChild(this.row('Difficulty', this.select('gameplay.difficulty', [['easy', 'Easy'], ['normal', 'Normal'], ['hard', 'Hard']])));
    el.appendChild(this.row('Autosave', this.select('gameplay.autosave_minutes', [[0, 'Off'], [2, 'Every 2 min'], [5, 'Every 5 min'], [10, 'Every 10 min']])));
  }

  appearance(el) {
    el.appendChild(h('div', { class: 'muted', style: { marginBottom: '8px' } }, 'How your character looks on the inventory paper doll.'));
    el.appendChild(this.row('Body', this.select('gameplay.appearance.sex', [['m', 'Masculine'], ['f', 'Feminine']])));
    el.appendChild(this.row('Body form', this.select('gameplay.appearance.form', [[null, 'By body (classic or slim)'], ['classic', 'Classic (4 px arms)'], ['slim', 'Slim (3 px arms)'], ['skinny', 'Skinny']])));
    el.appendChild(this.row('Skin tone', this.select('gameplay.appearance.skin', [['#f8e0cc', 'Fair'], ['#f2d2b6', 'Light'], ['#e6bc98', 'Light-medium'], ['#d8aa82', 'Medium'], ['#c99a72', 'Tan']])));
    el.appendChild(this.row('Hair colour', this.select('gameplay.appearance.hair', [['#16120f', 'Black'], ['#3a2a1a', 'Dark brown'], ['#7a5a38', 'Brown'], ['#d6b26e', 'Blonde'], ['#a44e28', 'Red'], ['#c4c4c4', 'Grey']])));
    el.appendChild(this.row('Hair style', this.select('gameplay.appearance.style', ['crew', 'buzz', 'side_part', 'messy', 'slick_back', 'shaggy', 'long_loose', 'pixie', 'bob', 'shoulder', 'layered', 'ponytail', 'high_ponytail', 'side_ponytail', 'braid', 'twin_braids', 'twin_tails', 'bun', 'messy_bun', 'bun_sticks', 'space_buns', 'long_straight', 'long_waves', 'hime', 'bald'].map((s) => [s, titleCase(s)]))));
    el.appendChild(this.row('Eye colour', this.select('gameplay.appearance.eye', [['#3b2416', 'Dark brown'], ['#7a5a2a', 'Hazel'], ['#4a7a3a', 'Green'], ['#3a6ab0', 'Blue'], ['#6a7a6a', 'Grey']])));
    el.appendChild(this.row('Facial hair', this.select('gameplay.appearance.facial', [['none', 'None'], ['stubble', 'Stubble'], ['moustache', 'Moustache'], ['short_beard', 'Short beard'], ['full_beard', 'Full beard']])));
  }

  audio(el) {
    for (const [k, l] of [['master', 'Master'], ['effects', 'Effects'], ['voices', 'Voices'], ['music', 'Music']]) el.appendChild(this.row(l, this.range('audio.' + k, 0, 1, 0.05, (v) => Math.round(v * 100) + '%')));
  }

  llm(el) {
    el.appendChild(h('div', { class: 'muted', style: { marginBottom: '8px' } }, 'NPCs think, talk and write with any OpenAI-compatible endpoint (llama.cpp server, text-generation-webui, LM Studio, vLLM...). Without one they use their built-in behaviour and phrasebook.'));
    el.appendChild(this.row('Use the LLM', this.check('llm.enabled')));
    el.appendChild(this.row('Endpoint', this.text('llm.endpoint', { placeholder: 'http://10.0.0.125:5080/v1' }), 'Default http://10.0.0.125:5080/v1'));
    el.appendChild(this.row('API key', this.text('llm.api_key', { type: 'password', placeholder: '(none)' })));
    el.appendChild(this.row('Model', this.text('llm.model', { placeholder: '(server default)' })));
    el.appendChild(this.row('Context size', this.text('llm.context', { num: true, width: '120px' }), 'Tokens the conversation may use'));
    el.appendChild(this.row('Max reply tokens', this.text('llm.max_tokens', { num: true, width: '120px' })));
    el.appendChild(this.row('Thinking', this.select('llm.think', [['off', 'Off'], ['low', 'Low'], ['medium', 'Medium'], ['high', 'High']]), 'Reasoning effort for thinking models; off is fastest'));
    el.appendChild(this.row('Use the endpoint’s sampling', this.check('llm.use_endpoint_sampling'), 'When on, the values below are not sent and the server’s own settings apply'));
    for (const k of ['temperature', 'top_p', 'top_k', 'min_p', 'repeat_penalty']) el.appendChild(this.row(titleCase(k), this.text('llm.' + k, { num: true, width: '120px', placeholder: 'endpoint default' })));
    el.appendChild(this.row('Timeout (s)', this.text('llm.timeout', { num: true, width: '120px' })));
    el.appendChild(this.row('Parallel requests', this.text('llm.concurrency', { num: true, width: '120px' })));
    const out = h('div', { style: { marginTop: '10px' } });
    const btn = h('button', { class: 'btn primary', onclick: () => this.probe(out, true) }, icon('chip'), 'Test connection & read endpoint settings');
    el.appendChild(h('div', { class: 'row', style: { marginTop: '10px' } }, btn));
    el.appendChild(out);
    this.probe(out, false);
  }

  async probe(out, force) {
    clear(out).appendChild(h('div', { class: 'muted thinking' }, 'Contacting the endpoint'));
    try {
      const r = await apiGet('llm/probe' + (force ? '?force=1' : ''));
      clear(out);
      out.appendChild(h('div', { style: { color: r.ok ? '#79ffa0' : '#ff7a6a', marginBottom: '6px' } }, r.ok ? `Connected to ${r.server || 'an OpenAI-compatible server'} at ${r.endpoint}` : `Not reachable: ${r.error || 'no answer'} (${r.endpoint})`));
      if (r.models && r.models.length) out.appendChild(this.row('Models', h('span', { class: 'mono' }, r.models.join(', '))));
      out.appendChild(this.row('Context (server)', h('span', { class: 'mono' }, r.n_ctx || 'unknown')));
      out.appendChild(h('h3', {}, 'Current endpoint sampling'));
      const samp = r.sampling || {};
      if (Object.keys(samp).length) out.appendChild(h('div', { class: 'kv mono' }, Object.entries(samp).flatMap(([k, v]) => [h('span', {}, k), h('span', {}, String(v))])));
      else out.appendChild(h('div', { class: 'muted' }, 'The endpoint does not publish its sampling settings.'));
      out.appendChild(h('h3', {}, 'Chat template preview'));
      out.appendChild(h('pre', { class: 'tpl' }, r.template_preview || '(the endpoint did not provide a template)'));
      if (r.stats) out.appendChild(h('div', { class: 'muted' }, `Requests ${r.stats.requests || 0}, failures ${r.stats.failures || 0}, avg ${Math.round(r.stats.avg_ms || 0)} ms`));
    } catch (e) {
      clear(out).appendChild(h('div', { style: { color: '#ff7a6a' } }, String(e.message)));
    }
  }
}
