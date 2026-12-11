// Game windows: inventory & crafting, containers, stations, shops, market, realty, party,
// journal, NPC conversation, F2 inspection, thoughts, reading and writing, pause and death.
import { h, clear, panel, clamp, fmtMoney, titleCase, timeAgo } from './util.js';
import { itemIcon } from './sprites.js';
import { icon } from './icons.js';
import { itemName, slotContent, keyHint } from './ui.js';
import { Portrait } from './portrait.js';
import { apiGet, apiPost } from './net.js';

// key / value pairs on a two-column grid: every key and value must be its own element (bare text nodes would merge into one cell)
const kv = (...xs) => h('div', { class: 'kv' }, xs.flat().map((x) => (x instanceof Node ? x : h('span', {}, String(x ?? '')))));

const SLOT_ORDER = ['hat', 'face', 'jacket', 'inner_top', 'outer_top', 'inner_bottom', 'outer_bottom', 'feet_inner', 'feet_outer'];
const SLOT_HINT = { hat: 'Hat', face: 'Face', jacket: 'Jacket', inner_top: 'Inner top', outer_top: 'Outer top', inner_bottom: 'Inner btm',
  outer_bottom: 'Outer btm', feet_inner: 'Socks', feet_outer: 'Shoes' };

function counts(slots) {
  const c = {};
  for (const s of slots || []) if (s) c[s.k] = (c[s.k] || 0) + s.n;
  return c;
}

function recipeOut(game, r) {
  if (r.out.startsWith('cloth:')) { const t = game.reg.clothes[r.out.split(':')[1]]; return { k: r.out, n: 1, col: '#8a7a6a', slot: t && t.slot, name: t && t.name }; }
  return { k: r.out, n: r.n };
}

function recipeName(game, r) {
  if (r.out.startsWith('cloth:')) { const t = game.reg.clothes[r.out.split(':')[1]]; return t ? t.name : r.out; }
  const d = game.reg.items[r.out];
  return (d ? d.name : r.out) + (r.n > 1 ? ' ×' + r.n : '');
}

function iconBox(game, it, size = 30) {
  return h('div', { class: 'ic', style: { width: size + 'px', height: size + 'px' } }, h('div', { class: 'icon', style: { inset: '0', backgroundImage: `url(${itemIcon(it)})` } }));
}

// the creative palette's groups: [name, [item keys]] - every placeable block and useful item, each in one group
let CREATIVE = null;
// each group of creative mode's things, its icon
const GROUP_ICON = { 'Building': 'bricks', 'Glass & light': 'lantern', 'Doors & furniture': 'door', 'Workstations': 'gears', 'Nature': 'sprout',
  'Tools & gear': 'craft', 'Food & goods': 'food' };
function creativeGroups(g) {
  if (CREATIVE) return CREATIVE;
  const R = g.reg, B = R.blocks;
  const groups = [['Building', []], ['Glass & light', []], ['Doors & furniture', []], ['Workstations', []], ['Nature', []],
    ['Tools & gear', []], ['Food & goods', []]];
  const put = (i, k) => groups[i][1].push(k);
  const skip = new Set(['air', 'bedrock', 'water', 'lava']);
  for (const [k, d] of Object.entries(R.items)) {
    if (k.startsWith('cloth:')) continue;
    const b = d.block ? B[d.block] : null;
    if (b) {
      if (skip.has(b.name) || b.hardness < 0) continue;
      const sh = b.shape, mat = b.mat;
      if (sh === 'station') put(3, k);
      else if (mat === 'glass' || (b.light || 0) > 0 || ['torch', 'lantern', 'candle', 'lamp_post', 'brazier'].includes(sh)) put(1, k);
      else if (['door', 'fence', 'gate', 'pane', 'ladder', 'chain', 'sign', 'bed', 'chair', 'table', 'stool', 'bench', 'pew', 'sofa', 'chest',
        'toilet', 'bathtub', 'painting', 'banner', 'carpet', 'gravestone', 'floodgate', 'pipe'].includes(sh) || b.furniture || b.container) put(2, k);
      else if (['plant', 'leaves'].includes(mat) || ['cross', 'cactus', 'lily', 'vine', 'potted'].includes(sh)) put(4, k);
      else put(0, k);
    } else if (['tool', 'weapon', 'ammo', 'medical', 'key', 'instrument'].includes(d.cat)) put(5, k);
    else put(6, k);
  }
  CREATIVE = groups.filter(([, items]) => items.length);
  return CREATIVE;
}

// =========================================================================== inventory
export class InventoryWindow {
  constructor(game) {
    this.game = game;
    this.kind = 'inventory';
    this.tab = 'recipes';
    this.filter = '';
    this.el = panel('Inventory', { cls: '', style: { width: '980px' }, icon: 'inventory' });
    this.doll = h('canvas', { width: 200, height: 260 });
    this.portrait = new Portrait(this.doll, { fov: 26 });
    this.portrait.setState({ anim: 'idle', expr: ['content', 0.3] });
    this.render();
  }
  dispose() { this.portrait.dispose(); this.game.link.send({ t: 'inv', op: 'grid_return' }); }
  render() {
    const g = this.game, inv = g.inv, ui = g.ui;
    const b = clear(this.el.body);
    // ---- left: paper doll + outfit
    const outfit = h('div', { class: 'outfit' }, SLOT_ORDER.map((s) => ui.slot('o:' + s, inv.outfit[s], { hint: SLOT_HINT[s] })));
    const app = Object.assign({}, g.playerApp(), { outfit: inv.outfit });
    const key = JSON.stringify(inv.outfit);
    if (key !== this._outfitKey) { this._outfitKey = key; this.portrait.setApp(app); }
    const left = h('div', { class: 'paper-doll' }, this.doll, outfit,
      h('div', { class: 'muted', style: { fontSize: '11px', textAlign: 'center' } }, 'Drag garments onto a slot. Double-click to wear.'));
    // ---- middle: crafting grid + inventory
    const grid = h('div', { class: 'slots', style: { gridTemplateColumns: 'repeat(2, 46px)' } }, [0, 1, 2, 3].map((i) => ui.slot('g:' + i, inv.grid[i])));
    const match = this.gridMatch();
    const result = h('div', { class: 'slot', style: { width: '52px', height: '52px', borderColor: match ? '#b08d57' : '' }, title: match ? 'Click to craft (shift: all)' : '' });
    if (match) {
      for (const c of slotContent(g, recipeOut(g, match))) result.appendChild(c);
      result.addEventListener('mousedown', (e) => { g.link.send({ t: 'craft', rid: match.id, src: 'grid', n: e.shiftKey ? 64 : 1 }); });
      result.addEventListener('mouseenter', () => ui.showTip(recipeOut(g, match), undefined, result));
      result.addEventListener('mouseleave', () => ui.hideTip());
    }
    const craft = h('div', {}, h('h3', {}, 'Crafting'), h('div', { class: 'craft2' }, grid, h('span', { class: 'arrow' }, icon('chev_right')), result));
    const main = h('div', { class: 'slots', style: { gridTemplateColumns: 'repeat(9, 46px)' } });
    for (let i = 9; i < 36; i++) main.appendChild(ui.slot('i:' + i, inv.slots[i], { ondbl: (it) => this.dbl(it, i) }));
    const hot = h('div', { class: 'slots', style: { gridTemplateColumns: 'repeat(9, 46px)', marginTop: '8px' } });
    for (let i = 0; i < 9; i++) hot.appendChild(ui.slot('i:' + i, inv.slots[i], { cls: 'hot', ondbl: (it) => this.dbl(it, i) }));
    const mid = h('div', { class: 'col' }, craft,
      h('div', { class: 'row' }, h('h3', {}, 'Pack'), h('span', { class: 'right muted' }, fmtMoney(inv.wallet || 0)),
        h('button', { class: 'btn small', onclick: () => g.link.send({ t: 'inv', op: 'sort' }) }, icon('sort'), 'Sort')),
      main, hot,
      h('div', { class: 'muted', style: { fontSize: '11px' } }, 'Shift-click: quick move • Right-drag: half stack • Drop outside: throw • Double-click: wear / read / use'));
    // ---- right: tabs - or, in creative mode (F4), the palette of things to take
    let right;
    if (g.creative) {
      const tb = h('div', { style: { paddingTop: '2px' } });
      this.creativeTab(tb);
      right = h('div', { style: { width: '290px' } }, h('div', { class: 'tabs' }, h('div', { class: 'tab active' }, icon('creative'), 'Creative')), tb);
    } else {
      const tabs = h('div', { class: 'tabs' }, [['recipes', 'Recipes', 'scroll'], ['skills', 'Skills', 'medal'], ['body', 'Body', 'figure']].map(([k, l, ic]) =>
        h('div', { class: 'tab' + (this.tab === k ? ' active' : ''), onclick: () => { this.tab = k; this.render(); } }, icon(ic), l)));
      const tb = h('div', { class: 'scroll', style: { height: '420px', paddingTop: '6px' } });
      if (this.tab === 'recipes') this.recipesTab(tb);
      else if (this.tab === 'skills') this.skillsTab(tb);
      else this.bodyTab(tb);
      right = h('div', { style: { width: '290px' } }, tabs, tb);
    }
    b.appendChild(h('div', { class: 'invwrap' }, left, mid, right));
  }
  // creative mode: everything you might want to build with or use, by group, searchable; click takes a stack, right-click
  // takes one (into the hotbar first, then the pack)
  creativeTab(el) {
    const g = this.game;
    const groups = creativeGroups(g);
    this.cgroup = this.cgroup || groups[0][0];
    this.cfilter = this.cfilter || '';
    const search = h('input', { type: 'text', placeholder: 'Search everything...', value: this.cfilter, style: { width: '100%', marginBottom: '6px' } });
    search.addEventListener('keydown', (e) => e.stopPropagation());
    const chips = h('div', { style: { display: 'flex', flexWrap: 'wrap', gap: '3px', marginBottom: '6px' } });
    const grid = h('div', { class: 'scroll creative-grid', style: { height: '330px', display: 'grid', gridTemplateColumns: 'repeat(5, 48px)', gap: '4px', alignContent: 'start' } });
    const fill = () => {
      clear(grid);
      const f = this.cfilter.trim().toLowerCase();
      const list = f ? groups.flatMap(([, items]) => items).filter((k) => itemName(g, { k }).toLowerCase().includes(f))
        : (groups.find(([n]) => n === this.cgroup) || groups[0])[1];
      for (const k of list.slice(0, 300)) {
        const d = g.reg.items[k];
        const tile = h('div', { class: 'slot', style: { width: '46px', height: '46px', cursor: 'pointer' }, title: '' }, iconBox(g, { k, n: 1 }, 34));
        tile.addEventListener('mousedown', (e) => {
          e.preventDefault();
          const n = e.button === 2 ? 1 : (d && d.stack) || 1;
          g.link.send({ t: 'creative_give', k, n });
          g.audio && g.audio.pickup && g.audio.pickup();
        });
        tile.addEventListener('mouseenter', () => g.ui.showTip({ k, n: 1 }, 'Click: a stack • Right-click: one', tile));
        tile.addEventListener('mouseleave', () => g.ui.hideTip());
        grid.appendChild(tile);
      }
      if (!list.length) grid.appendChild(h('div', { class: 'muted', style: { gridColumn: '1 / -1' } }, 'Nothing by that name.'));
      for (const c of chips.children) c.classList.toggle('primary', !f && c.dataset.g === this.cgroup);
    };
    for (const [name] of groups) {
      const b = h('button', { class: 'btn small', onclick: () => { this.cgroup = name; this.cfilter = ''; search.value = ''; fill(); } }, icon(GROUP_ICON[name] || 'crate'), name);
      b.dataset.g = name;
      chips.appendChild(b);
    }
    search.addEventListener('input', () => { this.cfilter = search.value; fill(); });
    el.appendChild(search);
    el.appendChild(chips);
    el.appendChild(grid);
    el.appendChild(h('div', { class: 'muted', style: { fontSize: '11px', marginTop: '4px' } }, 'Creative mode: take anything. Click for a stack, right-click for one.'));
    fill();
  }
  dbl(it, i) {
    const g = this.game;
    if (it.k.startsWith('cloth:')) g.link.send({ t: 'inv', op: 'xfer', a: 'i:' + i, b: 'o:' + it.slot });
    else if (it.text || ['book', 'note', 'letter', 'newspaper', 'map_scroll'].includes(it.k)) {
      if (it.k === 'map_scroll') g.openMap(); else g.panels.read(itemName(g, it), it.text || '(blank pages)', i, it);
    } else if (['book_blank', 'paper', 'parchment'].includes(it.k)) g.panels.write(i, it);
  }
  gridMatch() {
    const g = this.game, grid = g.inv.grid || [];
    const c = counts(grid);
    const kinds = Object.keys(c);
    if (!kinds.length) return null;
    for (const r of g.reg.recipes) {
      if (r.station) continue;
      const need = Object.keys(r.in);
      if (need.length !== kinds.filter((k) => !r.tools.includes(k)).length) continue;
      if (!need.every((k) => (c[k] || 0) >= r.in[k])) continue;
      if (!kinds.every((k) => k in r.in || r.tools.includes(k))) continue;
      return r;
    }
    return null;
  }
  recipesTab(el) {
    const g = this.game;
    const c = counts([...(g.inv.slots || []), ...(g.inv.grid || [])]);
    const search = h('input', { type: 'text', placeholder: 'Search hand recipes...', value: this.filter, style: { width: '100%', marginBottom: '6px' } });
    search.addEventListener('input', () => { this.filter = search.value; const list = el.querySelector('.reclist'); list.replaceWith(this.recipeList(c)); });
    el.appendChild(search);
    el.appendChild(this.recipeList(c));
  }
  recipeList(c) {
    const g = this.game;
    const list = h('div', { class: 'reclist' });
    const recs = g.reg.recipes.filter((r) => !r.station && recipeName(g, r).toLowerCase().includes(this.filter.toLowerCase()));
    recs.sort((a, b) => (canMake(b, c) - canMake(a, c)) || recipeName(g, a).localeCompare(recipeName(g, b)));
    for (const r of recs.slice(0, 80)) {
      const ok = canMake(r, c);
      list.appendChild(h('div', { class: 'rec' + (ok ? '' : ' no'), title: ok ? 'Click to craft from your pack (shift: as many as possible)' : '',
        onmousedown: (e) => { if (ok) g.link.send({ t: 'craft', rid: r.id, src: 'inv', n: e.shiftKey ? 64 : 1 }); } },
        iconBox(g, recipeOut(g, r)), h('div', { class: 'nm' }, recipeName(g, r),
          h('div', { class: 'ins' }, ingredientList(g, r, c)))));
    }
    return list;
  }
  skillsTab(el) {
    const sk = this.game.skills || {};
    for (const k of this.game.reg.skills) {
      const v = sk[k] || 0;
      el.appendChild(h('div', { class: 'meter', style: { marginBottom: '4px' } }, h('span', { class: 'ml' }, titleCase(k)),
        h('div', { class: 'mb' }, h('div', { style: { left: 0, width: (v * 100) + '%', background: '#b08d57' } })), h('span', { class: 'mv' }, Math.round(v * 100))));
    }
  }
  bodyTab(el) {
    const v = this.game.vitals;
    const hud = this.game.hud || {};
    el.appendChild(kv(
      'Heart rate', (hud.hr || '?') + ' bpm', 'SpO₂', (hud.spo2 || '?') + '%', 'Temperature', (hud.temp || 37).toFixed(1) + ' °C',
      'Blood', Math.round((hud.blood ?? 1) * 100) + '%', 'Bleeding', (hud.bleed || 0).toFixed(2), 'Shock', String(hud.shock ?? 0),
      'Alcohol', (hud.bac || 0).toFixed(3), 'Nausea', Math.round((hud.nausea || 0) * 100) + '%', 'Consciousness', Math.round((hud.conscious ?? 1) * 100) + '%'));
    el.appendChild(h('h3', {}, 'Wounds'));
    const wounds = v && v.wounds ? Object.entries(v.wounds) : [];
    if (!wounds.length) el.appendChild(h('div', { class: 'muted' }, 'No injuries.'));
    for (const [part, w] of wounds) el.appendChild(h('div', { class: 'li' }, h('span', {}, titleCase(part)), h('span', { class: 'muted' },
      `${Math.round(w.hp)}/${w.max}` + (w.bleed > 0 ? ' bleeding' : '') + (w.frac ? ' fracture' : '') + (w.dressed ? ' (dressed)' : '') + (w.infect > 0.1 ? ' infected' : ''))));
    el.appendChild(h('div', { class: 'muted', style: { marginTop: '8px' } }, 'Use bandages, tourniquets and splints from the hotbar to treat wounds.'));
  }
  refresh() { this.render(); }
}

function canMake(r, c) {
  for (const k in r.in) if ((c[k] || 0) < r.in[k]) return 0;
  for (const k of r.tools || []) if (!c[k]) return 0;
  return 1;
}

function ingredientList(game, r, c) {
  const out = [];
  for (const k in r.in) {
    const have = c[k] || 0;
    const nm = k.startsWith('cloth:') ? k : (game.reg.items[k]?.name || k);
    out.push(h('span', { class: have >= r.in[k] ? '' : 'miss' }, `${r.in[k]} ${nm}`), ', ');
  }
  for (const k of r.tools || []) out.push(h('span', { class: c[k] ? '' : 'miss' }, `[${game.reg.items[k]?.name || k}]`), ', ');
  if (out.length) out.pop();
  return out;
}

// =========================================================================== containers
export class ContainerWindow {
  constructor(game, msg) { this.game = game; this.kind = 'container'; this.msg = msg; this.el = panel(msg.title || 'Container', { style: { width: '520px' }, icon: 'crate' }); this.render(); }
  refresh(msg) { if (msg) this.msg = msg; this.render(); }
  dispose() { this.game.link.send({ t: 'close' }); }
  render() {
    const g = this.game, ui = g.ui, m = this.msg;
    const b = clear(this.el.body);
    if (m.owner && !m.own) b.appendChild(h('div', { style: { color: m.allowed ? '#9fd' : '#ff9d8e', marginBottom: '6px' } },
      `Belongs to ${m.owner}.` + (m.allowed ? ' They would not mind.' : ' Taking things is theft if anyone sees you.')));
    const cs = h('div', { class: 'slots', style: { gridTemplateColumns: 'repeat(9, 46px)' } });
    m.inv.forEach((it, i) => cs.appendChild(ui.slot('c:' + i, it)));
    b.appendChild(cs);
    b.appendChild(h('hr'));
    const main = h('div', { class: 'slots', style: { gridTemplateColumns: 'repeat(9, 46px)' } });
    for (let i = 9; i < 36; i++) main.appendChild(ui.slot('i:' + i, g.inv.slots[i]));
    for (let i = 0; i < 9; i++) main.appendChild(ui.slot('i:' + i, g.inv.slots[i], { cls: 'hot' }));
    b.appendChild(main);
    b.appendChild(h('div', { class: 'muted', style: { fontSize: '11px', marginTop: '6px' } }, 'Shift-click to move items between the container and your pack.'));
  }
}

// =========================================================================== stations
export class StationWindow {
  constructor(game, msg) {
    this.game = game; this.kind = 'station'; this.msg = msg; this.qty = 1; this.busy = null; this.filter = '';
    this.el = panel(msg.label, { style: { width: '760px' }, icon: 'craft' });
    this.render();
  }
  refresh(msg) { if (msg) this.msg = msg; this.render(); }
  dispose() { if (this.busy) clearInterval(this.busy.iv); this.game.link.send({ t: 'close' }); }
  render() {
    const g = this.game, m = this.msg;
    const b = clear(this.el.body);
    const c = counts(g.inv.slots);
    const head = h('div', { class: 'row', style: { marginBottom: '8px' } },
      h('span', { class: 'tag' }, 'Tier ' + m.tier),
      m.owner ? h('span', { class: 'muted' }, 'Owner: ' + m.owner) : h('span', { class: 'muted' }, 'Public station'),
      m.fee > 0 ? h('span', { style: { color: '#ffb347' } }, 'Fee per craft: ' + fmtMoney(m.fee)) : null,
      h('span', { class: 'right' }));
    b.appendChild(head);
    // special services offered at some desks
    const extra = h('div', { class: 'row', style: { flexWrap: 'wrap', marginBottom: '8px' } });
    if (m.store) extra.appendChild(h('button', { class: 'btn primary', onclick: () => g.link.send({ t: 'shop_open', key: m.store }) }, icon('shop'), 'Shop here'));
    if (m.station === 'realtor_desk') extra.appendChild(h('button', { class: 'btn primary', onclick: () => g.link.send({ t: 'realty' }) }, icon('home'), 'Buy a home'));
    if (['exchange_terminal', 'teller_counter', 'ceo_desk'].includes(m.station)) extra.appendChild(h('button', { class: 'btn primary', onclick: () => g.link.send({ t: 'market_open' }) }, icon('market'), 'Stock exchange & investing'));
    if (m.station === 'guard_post') extra.appendChild(h('button', { class: 'btn', onclick: () => g.link.send({ t: 'pay_fine' }) }, icon('scales'), 'Pay fines'));
    if (m.station === 'noble_desk') extra.appendChild(h('button', { class: 'btn', onclick: () => g.openJournal('news') }, icon('crest'), 'Barony affairs'));
    if (extra.children.length) b.appendChild(extra);
    const search = h('input', { type: 'text', placeholder: 'Search recipes...', value: this.filter, style: { width: '260px' } });
    search.addEventListener('input', () => { this.filter = search.value; this.render(); const s = this.el.querySelector('input'); s.focus(); s.setSelectionRange(s.value.length, s.value.length); });
    const qty = h('input', { type: 'number', min: 1, max: 64, value: this.qty, style: { width: '64px' } });
    qty.addEventListener('change', () => { this.qty = Math.max(1, Math.min(64, +qty.value || 1)); });
    b.appendChild(h('div', { class: 'row', style: { marginBottom: '6px' } }, search, h('label', {}, 'Quantity'), qty));
    const list = h('div', { class: 'reclist scroll', style: { maxHeight: '46vh' } });
    const recs = g.reg.recipes.filter((r) => r.station === m.station && recipeName(g, r).toLowerCase().includes(this.filter.toLowerCase()));
    recs.sort((a, bb) => a.tier - bb.tier || canMake(bb, c) - canMake(a, c));
    for (const r of recs) {
      const locked = r.tier > m.tier;
      const ok = !locked && canMake(r, c);
      const btn = h('button', { class: 'btn small' + (ok ? ' primary' : ''), disabled: !ok || !!this.busy }, icon(locked ? 'lock' : 'craft'), locked ? 'Tier ' + r.tier : 'Craft');
      btn.addEventListener('click', () => this.craft(r));
      list.appendChild(h('div', { class: 'rec' + (ok ? '' : ' no') }, iconBox(g, recipeOut(g, r)),
        h('div', { class: 'nm' }, recipeName(g, r), h('div', { class: 'ins' }, ingredientList(g, r, c), ' • ', r.time + 's • ', titleCase(r.skill))), btn));
    }
    if (!recs.length) list.appendChild(h('div', { class: 'muted' }, 'This station has no recipes.'));
    b.appendChild(list);
    this.prog = h('div', { class: 'progress', style: { marginTop: '8px' } }, h('div'));
    b.appendChild(this.prog);
    if (m.upgrade && m.upgrade.need) {
      const need = m.upgrade.need;
      const have = Object.entries(need).every(([k, n]) => (c[k] || 0) >= n);
      b.appendChild(h('div', { class: 'row', style: { marginTop: '10px' } }, h('h3', { style: { margin: 0 } }, 'Upgrade to tier ' + m.upgrade.tier),
        h('span', { class: 'muted' }, Object.entries(need).map(([k, n]) => `${n} ${g.reg.items[k]?.name || k} (${c[k] || 0})`).join(', ')),
        h('button', { class: 'btn right' + (have ? ' primary' : ''), disabled: !have || !m.own, onclick: () => g.link.send({ t: 'station_upgrade', pos: m.pos }) }, icon('spark'), 'Upgrade')));
    }
  }
  craft(r) {
    if (this.busy) return;
    const total = r.time * this.qty * 0.5;
    const t0 = performance.now();
    const bar = this.prog.firstChild;
    this.busy = { iv: setInterval(() => {
      const f = (performance.now() - t0) / 1000 / Math.max(0.3, total);
      bar.style.width = Math.min(100, f * 100) + '%';
      if (f >= 1) {
        clearInterval(this.busy.iv);
        this.busy = null;
        bar.style.width = '0%';
        this.game.link.send({ t: 'craft', rid: r.id, pos: this.msg.pos, n: this.qty });
        this.game.audio && this.game.audio.craft();
      }
    }, 50) };
    this.render();
  }
}

// =========================================================================== shop
export class ShopWindow {
  constructor(game, view) { this.game = game; this.kind = 'shop'; this.view = view; this.el = panel(view ? view.name : 'Shop', { style: { width: '860px' }, icon: 'shop' }); this.render(); }
  refresh(m) { if (m && m.view) this.view = m.view; if (m && m.msg) this.flash = m.msg; this.render(); }
  render() {
    const g = this.game, v = this.view;
    const b = clear(this.el.body);
    if (!v) { b.appendChild(h('div', {}, 'This shop is closed.')); return; }
    this.el.setTitle(v.name);
    b.appendChild(h('div', { class: 'row', style: { marginBottom: '8px' } },
      h('span', { class: 'tag' }, titleCase(v.type)), h('span', { class: 'muted' }, 'Standing: ' + v.standing),
      h('span', { class: 'muted' }, 'Town closeness: ' + v.intimacy), h('span', { class: 'right price' }, 'Your purse ' + fmtMoney(g.inv.wallet || 0)),
      h('span', { class: 'muted' }, 'Till ' + fmtMoney(v.cash))));
    if (this.flash) b.appendChild(h('div', { style: { color: '#ffb347', marginBottom: '6px' } }, this.flash));
    if (v.refuse) b.appendChild(h('div', { style: { color: '#ff7a6a' } }, 'The shopkeeper refuses to deal with you.'));
    const buy = h('div', { class: 'list scroll', style: { maxHeight: '52vh' } });
    for (const row of v.items) {
      const it = row.item;
      buy.appendChild(h('div', { class: 'li', onmouseenter: (ev) => g.ui.showTip(it, undefined, ev.currentTarget), onmouseleave: () => g.ui.hideTip() }, iconBox(g, it),
        h('span', { class: 'grow' }, itemName(g, it) + (it.n > 1 ? ' ×' + it.n : '') + (it.q > 1 ? ' (Q' + it.q + ')' : '')), h('span', { class: 'price' }, fmtMoney(row.price)),
        h('button', { class: 'btn small primary', disabled: v.refuse, onclick: () => g.link.send({ t: 'shop_buy', key: v.key, i: row.i, n: 1 }) }, icon('coin'), 'Buy'),
        it.n > 1 ? h('button', { class: 'btn small', disabled: v.refuse, onclick: () => g.link.send({ t: 'shop_buy', key: v.key, i: row.i, n: it.n }) }, icon('crate'), 'All') : null));
    }
    if (!v.items.length) buy.appendChild(h('div', { class: 'muted' }, 'Sold out — come back after the next delivery.'));
    const sell = h('div', { class: 'list scroll', style: { maxHeight: '52vh' } });
    const acc = v.accepts || [];
    (g.inv.slots || []).forEach((it, i) => {
      if (!it) return;
      const d = g.reg.items[it.k];
      const cat = it.k.startsWith('cloth:') ? 'cloth' : d ? d.cat : '';
      const ok = acc.includes('*') || acc.includes(cat);
      const val = it.k.startsWith('cloth:') ? 0 : (d ? d.value : 0) * v.sell_rate;
      sell.appendChild(h('div', { class: 'li' + (ok ? '' : ' no'), style: { opacity: ok ? 1 : 0.4 } }, iconBox(g, it),
        h('span', { class: 'grow' }, itemName(g, it) + (it.n > 1 ? ' ×' + it.n : '')), val ? h('span', { class: 'price' }, '~' + fmtMoney(val)) : null,
        h('button', { class: 'btn small', disabled: !ok || v.refuse, onclick: () => g.link.send({ t: 'shop_sell', key: v.key, slot: i, n: 1 }) }, icon('wallet'), 'Sell'),
        it.n > 1 ? h('button', { class: 'btn small', disabled: !ok || v.refuse, onclick: () => g.link.send({ t: 'shop_sell', key: v.key, slot: i, n: it.n }) }, icon('crate'), 'All') : null));
    });
    b.appendChild(h('div', { class: 'row', style: { alignItems: 'flex-start', gap: '14px' } },
      h('div', { class: 'grow' }, h('h3', {}, 'For sale'), buy),
      h('div', { class: 'grow' }, h('h3', {}, 'Sell (traded garments lose a quality level)'), sell)));
  }
}

// =========================================================================== stock market
export class MarketWindow {
  constructor(game, view) { this.game = game; this.kind = 'market'; this.view = view; this.sel = null; this.el = panel('Exchange', { style: { width: '940px' }, icon: 'market' }); this.render(); }
  refresh(m) { if (m && m.view) this.view = m.view; if (m && m.msg) this.flash = m.msg; this.render(); }
  render() {
    const g = this.game, v = this.view || {};
    const b = clear(this.el.body);
    const comps = (v.companies || []).map((c) => {
      const hist = c.hist || [];
      const ref = hist.length > 8 ? hist[Math.max(0, hist.length - 9)] : hist[0];
      return Object.assign({}, c, { change: ref ? (c.price - ref) / ref : 0 });
    });
    const pf = {};
    for (const p of v.portfolio || []) pf[p.t] = p.shares;
    b.appendChild(h('div', { class: 'row', style: { marginBottom: '8px' } }, h('span', { class: 'price' }, 'Cash ' + fmtMoney(v.wallet ?? g.inv.wallet ?? 0)),
      h('span', { class: 'muted' }, 'Portfolio value ' + fmtMoney(v.value || 0)),
      h('span', { class: v.sentiment >= 0 ? 'up' : 'down' }, 'Sentiment ' + ((v.sentiment || 0) * 100).toFixed(0)),
      this.flash ? h('span', { style: { color: '#ffb347' } }, this.flash) : null));
    const tbl = h('table', { class: 'grid' }, h('tr', {}, ['Ticker', 'Company', 'Sector', 'Town', 'Price', 'Change', 'Owned', 'Trend', ''].map((x) => h('th', {}, x))));
    for (const c of comps) {
      const ch = c.change;
      const spark = h('canvas', { width: 90, height: 22 });
      drawSpark(spark, c.hist || []);
      tbl.appendChild(h('tr', { style: { cursor: 'pointer', background: this.sel === c.t ? 'rgba(176,141,87,.12)' : '' }, onclick: () => { this.sel = c.t; this.render(); } },
        h('td', { class: 'price' }, c.t), h('td', {}, c.name), h('td', { class: 'muted' }, c.sector), h('td', { class: 'muted' }, c.town || ''),
        h('td', {}, fmtMoney(c.price)), h('td', { class: ch >= 0 ? 'up' : 'down' }, (ch >= 0 ? '+' : '') + (ch * 100).toFixed(1) + '%'),
        h('td', {}, pf[c.t] || ''), h('td', {}, spark),
        h('td', {}, h('button', { class: 'btn small primary', onclick: (e) => { e.stopPropagation(); g.link.send({ t: 'stock_buy', tick: c.t, n: 1 }); } }, icon('coin'), 'Buy'),
          h('button', { class: 'btn small', disabled: !pf[c.t], onclick: (e) => { e.stopPropagation(); g.link.send({ t: 'stock_sell', tick: c.t, n: 1 }); } }, icon('wallet'), 'Sell'))));
    }
    b.appendChild(h('div', { class: 'scroll', style: { maxHeight: '44vh' } }, tbl));
    const c = comps.find((x) => x.t === this.sel);
    if (c) {
      const big = h('canvas', { width: 880, height: 150 });
      drawSpark(big, c.hist || [], true);
      const qty = h('input', { type: 'number', value: 10, min: 1, style: { width: '80px' } });
      qty.addEventListener('keydown', (e) => e.stopPropagation());
      b.appendChild(h('div', { style: { marginTop: '10px' } }, h('h3', {}, `${c.name} (${c.t}) — ${c.sector}`),
        h('div', { class: 'muted' }, `Earnings ${fmtMoney(c.earn || 0)} • dividend ${((c.div || 0) * 100).toFixed(1)}%` + (c.town ? ' • based in ' + c.town : '')),
        big, h('div', { class: 'row' }, h('label', {}, 'Shares'), qty,
          h('button', { class: 'btn primary', onclick: () => g.link.send({ t: 'stock_buy', tick: c.t, n: +qty.value || 1 }) }, icon('stock'), 'Invest'),
          h('button', { class: 'btn', onclick: () => g.link.send({ t: 'stock_sell', tick: c.t, n: +qty.value || 1 }) }, icon('wallet'), 'Sell'))));
    }
    if (v.events && v.events.length) b.appendChild(h('div', { style: { marginTop: '8px' } }, h('h3', {}, 'Market wire'), v.events.slice(-6).reverse().map((n) => h('div', { class: 'muted' }, n.text || String(n)))));
    if (v.predictor) b.appendChild(h('div', { class: 'muted', style: { marginTop: '6px', fontSize: '11px' } }, 'Analyst network: ' + JSON.stringify(v.predictor).slice(0, 160)));
  }
}

function drawSpark(c, hist, axes) {
  const g = c.getContext('2d');
  const W = c.width, H = c.height;
  g.clearRect(0, 0, W, H);
  if (!hist || hist.length < 2) return;
  const mn = Math.min(...hist), mx = Math.max(...hist);
  const up = hist[hist.length - 1] >= hist[0];
  if (axes) { g.strokeStyle = '#2a3236'; for (let y = 0; y < H; y += 30) { g.beginPath(); g.moveTo(0, y); g.lineTo(W, y); g.stroke(); } g.fillStyle = '#8b8577'; g.font = '11px Consolas'; g.fillText(mx.toFixed(2), 4, 12); g.fillText(mn.toFixed(2), 4, H - 4); }
  g.strokeStyle = up ? '#79ffa0' : '#ff4a3d';
  g.lineWidth = axes ? 2 : 1.2;
  g.beginPath();
  hist.forEach((v, i) => { const x = i / (hist.length - 1) * (W - 2) + 1, y = H - 2 - (v - mn) / Math.max(1e-6, mx - mn) * (H - 4); i ? g.lineTo(x, y) : g.moveTo(x, y); });
  g.stroke();
}

// =========================================================================== realty
export class RealtyWindow {
  constructor(game, msg) { this.game = game; this.kind = 'realty'; this.msg = msg; this.el = panel('Realtor — ' + msg.town, { style: { width: '760px' }, icon: 'home' }); this.render(); }
  refresh(m) { if (m) this.msg = m; this.render(); }
  render() {
    const g = this.game, m = this.msg;
    const b = clear(this.el.body);
    b.appendChild(h('div', { class: 'row' }, h('span', { class: 'price' }, 'Purse ' + fmtMoney(m.wallet)), m.home ? h('span', { class: 'tag good' }, 'You own a home') : h('span', { class: 'muted' }, 'You have no home yet.')));
    if (m.building && m.building.length) {
      b.appendChild(h('h3', {}, 'Under construction for you'));
      for (const p of m.building) b.appendChild(h('div', { class: 'li' }, h('span', { class: 'grow' }, titleCase(p.kind) + ' on ' + p.key),
        h('div', { class: 'progress', style: { width: '240px' } }, h('div', { style: { width: Math.round(p.progress / p.total * 100) + '%' } })), h('span', { class: 'muted' }, `${p.progress}/${p.total} blocks`)));
    }
    b.appendChild(h('h3', {}, 'Houses for sale'));
    if (!m.houses.length) b.appendChild(h('div', { class: 'muted' }, 'No vacant houses right now.'));
    for (const hs of m.houses) b.appendChild(h('div', { class: 'li' }, h('span', { class: 'grow' }, `${hs.name} — ${titleCase(hs.kind)}, ${hs.beds} bed(s), ${hs.rooms} rooms` + (hs.district ? ', ' + hs.district : '')),
      h('span', { class: 'muted' }, `beauty ${Math.round(hs.beauty * 100)}`), h('span', { class: 'price' }, fmtMoney(hs.price)),
      hs.mine ? h('span', { class: 'tag good' }, 'Yours') : h('button', { class: 'btn small primary', disabled: m.wallet < hs.price, onclick: () => g.link.send({ t: 'realty_buy', key: hs.key }) }, icon('key'), 'Buy'),
      h('button', { class: 'btn small', onclick: () => g.mapMark(hs.x, hs.z, hs.name) }, icon('map'), 'Map')));
    b.appendChild(h('h3', {}, 'Building land — the town’s builders raise a house designed for you'));
    if (!m.lots || !m.lots.length) b.appendChild(h('div', { class: 'muted' }, 'No land available.'));
    for (const l of m.lots || []) {
      b.appendChild(h('div', { class: 'li' }, h('span', { class: 'grow' }, `${l.ruin ? 'Ruin to rebuild' : 'Lot'} ${l.w}×${l.d}` + (l.district ? ' in the ' + l.district + ' district' : '')),
        h('span', { class: 'price' }, 'land ' + fmtMoney(l.price)),
        ['Cottage', 'House', 'Fine house'].map((nm, k) => h('button', { class: 'btn small' + (k === 1 ? ' primary' : ''), disabled: m.wallet < l.price + l.build[k],
          title: 'Total ' + fmtMoney(l.price + l.build[k]), onclick: () => g.link.send({ t: 'commission', key: l.key, tier: k + 1 }) }, icon('house'), `${nm} ${fmtMoney(l.build[k])}`)),
        h('button', { class: 'btn small', onclick: () => g.mapMark(l.x, l.z, 'Lot') }, icon('map'), 'Map')));
    }
  }
}

// =========================================================================== party & reputation
export class PartyWindow {
  constructor(game, msg) { this.game = game; this.kind = 'party'; this.msg = msg; this.el = panel('Party & Reputation', { style: { width: '760px' }, icon: 'party' }); this.render(); }
  refresh(m) { if (m) this.msg = m; this.render(); }
  render() {
    const g = this.game, m = this.msg;
    const b = clear(this.el.body);
    b.appendChild(h('h3', {}, 'Companions'));
    if (!m.members.length) b.appendChild(h('div', { class: 'muted' }, 'Nobody travels with you. Ask someone to follow you.'));
    for (const p of m.members) b.appendChild(h('div', { class: 'li' },
      h('span', { class: 'grow' }, h('b', {}, p.name), ` — ${titleCase(p.prof || '')} ${p.age ? Math.floor(p.age) : ''}`, h('div', { class: 'muted' }, p.act || '')),
      p.hp !== null ? h('div', { class: 'progress', style: { width: '90px' } }, h('div', { style: { width: Math.round(p.hp * 100) + '%', background: '#d83a3a' } })) : null,
      p.rel ? h('span', { class: 'muted' }, `like ${Math.round(p.rel.like * 100)} trust ${Math.round(p.rel.trust * 100)}`) : null,
      h('button', { class: 'btn small', onclick: () => g.link.send({ t: 'party_cmd', id: p.id, cmd: p.wait ? 'follow' : 'wait' }) }, icon(p.wait ? 'party' : 'pause'), p.wait ? 'Follow me' : 'Wait here'),
      h('button', { class: 'btn small danger', onclick: () => g.link.send({ t: 'party_cmd', id: p.id, cmd: 'dismiss' }) }, icon('door'), 'Dismiss')));
    b.appendChild(h('h3', {}, 'Animals'));
    if (!m.pets.length) b.appendChild(h('div', { class: 'muted' }, 'No animals. Feed one with animal feed to tame it.'));
    for (const p of m.pets) b.appendChild(h('div', { class: 'li' }, h('span', { class: 'grow' }, `${p.name} (${p.species})`), h('span', { class: 'muted' }, p.dist + ' m'),
      h('button', { class: 'btn small', onclick: () => g.link.send({ t: 'party_cmd', id: p.id, cmd: p.stay ? 'follow' : 'wait' }) }, icon(p.stay ? 'paw' : 'pause'), p.stay ? 'Follow' : 'Stay'),
      h('button', { class: 'btn small danger', onclick: () => g.link.send({ t: 'party_cmd', id: p.id, cmd: 'release' }) }, icon('door'), 'Release')));
    b.appendChild(h('h3', {}, 'What people call you'));
    b.appendChild(h('div', {}, Object.entries(m.tags || {}).sort((a, c) => c[1] - a[1]).map(([k, v]) => h('span', { class: 'tag' + (['thief', 'murderer', 'thug', 'enemy', 'traitor'].includes(k) ? ' bad' : '') }, `${titleCase(k)} ${Math.round(v * 100)}`))));
    b.appendChild(h('h3', {}, 'Standing with towns and realms'));
    const tbl = h('table', { class: 'grid' }, h('tr', {}, ['Place', 'Score', 'Standing', 'Known as'].map((x) => h('th', {}, x))));
    for (const r of m.rep || []) tbl.appendChild(h('tr', {}, h('td', {}, r.name), h('td', { class: r.score >= 0 ? 'up' : 'down' }, r.score), h('td', {}, titleCase(r.standing)),
      h('td', { class: 'muted' }, Object.keys(r.tags).map(titleCase).join(', '))));
    b.appendChild(tbl);
  }
}

// =========================================================================== journal
export class JournalWindow {
  constructor(game, tab) { this.game = game; this.kind = 'journal'; this.tab = tab || 'news'; this.el = panel('Journal', { style: { width: '760px', height: '72vh' }, icon: 'journal' }); this.render(); }
  refresh() { this.render(); }
  async render() {
    const g = this.game;
    const b = clear(this.el.body);
    b.appendChild(h('div', { class: 'tabs' }, [['news', 'News & events', 'news'], ['town', 'This town', 'crest'], ['lore', 'Chronicle', 'scroll'], ['log', 'Your log', 'quill'], ['help', 'How to play', 'help']].map(([k, l, ic]) =>
      h('div', { class: 'tab' + (this.tab === k ? ' active' : ''), onclick: () => { this.tab = k; this.render(); } }, icon(ic), l))));
    const body = h('div', { class: 'scroll', style: { maxHeight: '60vh', paddingTop: '8px' } });
    b.appendChild(body);
    if (this.tab === 'news') {
      try {
        const r = await apiGet('news');
        for (const n of (r.news || []).slice().reverse()) body.appendChild(h('div', { class: 'li' }, h('span', { class: 'tag' }, titleCase(n.kind)), h('span', { class: 'grow' }, n.text), h('span', { class: 'muted' }, 'day ' + n.day)));
        if (!(r.news || []).length) body.appendChild(h('div', { class: 'muted' }, 'Nothing noteworthy yet.'));
        if (r.active) for (const ev of r.active) body.appendChild(h('div', { style: { color: '#ffb347' } }, 'Ongoing: ' + (ev.label || ev.kind)));
      } catch (e) { body.appendChild(h('div', { class: 'muted' }, 'No news.')); }
    } else if (this.tab === 'town') {
      const t = g.currentTown;
      if (!t) { body.appendChild(h('div', { class: 'muted' }, 'You are not in a town.')); return; }
      try {
        const r = await apiGet('town?id=' + encodeURIComponent(t.id));
        const tw = r.town || {}, st = r.state || {};
        body.appendChild(h('h3', {}, tw.name || t.name));
        body.appendChild(kv( 'Type', titleCase(tw.type), 'Culture', titleCase(tw.culture), 'Founded', tw.founded ?? '', 'Realm', tw.civ ?? '',
          'Development', (st.dev || 0).toFixed(1), 'Level', st.level ?? '', 'Treasury', fmtMoney(st.treasury || 0), 'Happiness', Math.round((st.happiness || 0) * 100) + '%',
          'Homeless', st.homeless ?? 0, 'Your standing', g.standing || 'stranger'));
        if (st.stock) { body.appendChild(h('h3', {}, 'Stockpile')); body.appendChild(h('div', {}, Object.entries(st.stock).map(([k, v]) => h('span', { class: 'tag' }, `${k} ${Math.round(v)}`)))); }
        if (st.projects && st.projects.length) { body.appendChild(h('h3', {}, 'Construction')); for (const p of st.projects) body.appendChild(h('div', { class: 'li' }, titleCase(p.kind) + (p.store ? ' (' + titleCase(p.store) + ')' : '') + (p.owner ? ' for ' + (p.owner === 'player' ? 'you' : p.owner) : ''), h('span', { class: 'right muted' }, `${p.progress} blocks laid`))); }
        body.appendChild(h('div', { class: 'row', style: { marginTop: '8px' } }, h('span', { class: 'muted' }, 'Donate the held stack to speed up development:'),
          h('button', { class: 'btn small primary', onclick: () => g.link.send({ t: 'donate', town: t.id, slot: g.inv.hotbar }) }, icon('gift'), 'Donate held item')));
        if (st.history && st.history.length) { body.appendChild(h('h3', {}, 'Recent')); for (const ev of st.history.slice(-12).reverse()) body.appendChild(h('div', { class: 'muted' }, ev.text || '')); }
        if (r.lore && r.lore.length) { body.appendChild(h('h3', {}, 'Chronicle')); for (const ev of r.lore.slice().reverse()) body.appendChild(h('div', { class: 'muted' }, (ev.y ? ev.y + ': ' : '') + (ev.text || ''))); }
      } catch (e) { body.appendChild(h('div', { class: 'muted' }, String(e.message))); }
    } else if (this.tab === 'lore') {
      try { renderLore(body, await apiGet('lore')); } catch (e) { body.appendChild(h('div', { class: 'muted' }, String(e.message))); }
    } else if (this.tab === 'log') {
      for (const n of (g.journal || []).slice(-120).reverse()) body.appendChild(h('div', { class: 'li' }, h('span', { class: 'tag' }, n.kind || ''), h('span', { class: 'grow' }, n.text)));
    } else {
      const rows = [['Move', 'forward'], ['Jump / swim', 'jump'], ['Sprint', 'sprint'], ['Crouch / sneak (stealth)', 'crouch'], ['Interact / talk / open', 'interact'],
        ['Use / place', 'use'], ['Attack / break', 'attack'], ['Inventory & crafting', 'inventory'], ['Inspect NPC', 'inspect_npc'], ['Read thoughts', 'thoughts'],
        ['Map', 'map'], ['Party', 'party'], ['Journal', 'journal'], ['Stock market', 'market'], ['Draw weapon', 'holster'], ['Admin view', 'admin'], ['Debug overlay', 'debug']];
      for (const [l, a] of rows) body.appendChild(h('div', { class: 'li' }, h('span', { class: 'grow' }, l), h('span', { class: 'price' }, keyHint(g, a))));
      body.appendChild(h('p', { class: 'muted' }, 'Everyone in this world lives a full life whether you are near or not. Treat them well and towns open up to you; '
        + 'steal, fight or shame them and word spreads. Sell or donate resources to grow closer to a town. Buy land at a realtor and the town builds you a home.'));
    }
  }
}

// the world's story as its people tell it: peoples and their stances, trade, the lost age, tales, sites found, great events
const STANCE_COL = { allied: '#79ffa0', friendly: '#56d6e8', neutral: '#8b8577', wary: '#ffb347', hostile: '#ff8a4a', war: '#ff4a3d' };
function renderLore(body, r) {
  const sec = (title, sub) => { body.appendChild(h('h3', { class: 'lore-h' }, title, sub ? h('span', { class: 'muted lore-sub' }, sub) : null)); };
  body.appendChild(h('div', { class: 'lore-intro muted' }, `As it is told in the year ${r.year}. Of peoples and places no one has found, nothing is written here.`));
  sec('The peoples of the world', `${(r.peoples || []).length} known`);
  for (const c of r.peoples || []) {
    const head = h('div', { class: 'lore-civ-head' }, h('span', { class: 'lore-swatch', style: { background: c.color } }), h('b', {}, c.name),
      h('span', { class: 'muted' }, ` — ${titleCase(c.culture)}${c.government ? ', ' + c.government : ''}${c.founded ? ', since ' + c.founded : ''}`),
      c.fallen ? h('span', { class: 'tag', style: { color: '#ff7a6a' } }, 'fallen') : null);
    const facts = [];
    if (c.capital) facts.push('Seat: ' + c.capital);
    if (c.ruler) facts.push('Ruled by ' + c.ruler + (c.dynasty ? ' of the house of ' + c.dynasty : ''));
    if (c.towns) facts.push(c.towns + ' town' + (c.towns > 1 ? 's' : '') + ' known');
    if (c.values && c.values.length) facts.push('They prize ' + c.values.join(' and '));
    if (c.heirs_of) facts.push('Heirs of ' + c.heirs_of);
    const st = h('div', { class: 'lore-stances' }, (c.stances || []).map(([id, v]) => h('span', { class: 'lore-stance', style: { borderColor: STANCE_COL[v] || '#555', color: STANCE_COL[v] || '#aaa' } },
      `${v} · ${(r.names || {})[id] || id}`)));
    body.appendChild(h('div', { class: 'lore-civ' }, head, h('div', { class: 'muted' }, facts.join(' · ')), (c.stances || []).length ? st : null));
  }
  if ((r.routes || []).length) {
    sec('Roads of trade', `${r.routes.length}`);
    for (const t of r.routes) body.appendChild(h('div', { class: 'li' }, h('span', { class: 'tag' }, t.kind === 'foreign' ? 'between realms' : 'home'),
      h('span', { class: 'grow route-pair' }, t.a, icon('road'), t.b), h('span', { class: 'muted' }, `${(t.ab || []).join(', ')} / ${(t.ba || []).join(', ')}`)));
  }
  if ((r.legends || []).length) {
    sec('Before memory', 'the peoples of the lost age');
    for (const l of r.legends) body.appendChild(h('div', { class: 'lore-legend' }, h('div', {}, h('b', {}, l.name), h('span', { class: 'muted' }, `  ${l.start}–${l.end}`)),
      h('div', { class: 'muted' }, `Remembered for ${l.known_for}. They ended in ${l.fate}${l.how ? ', ' + l.how : ''}.`)));
  }
  if ((r.tales || []).length) {
    sec('Tales told nearby');
    for (const t of r.tales) body.appendChild(h('div', { class: 'li' }, h('span', { class: 'tag' }, t.town), h('span', { class: 'grow' }, t.text)));
  }
  if ((r.sites || []).length) {
    sec('Sites of the lost age found', `${r.sites.length}`);
    for (const s of r.sites) body.appendChild(h('div', { class: 'lore-legend' }, h('b', {}, s.name || titleCase(s.kind)), h('span', { class: 'muted' }, s.by ? '  found by ' + s.by : ''),
      h('div', { class: 'muted' }, s.legend || '')));
  }
  sec('The great events', `${(r.events || []).length}`);
  for (const e of (r.events || []).slice().reverse()) body.appendChild(h('div', { class: 'chr-line' }, h('span', { class: 'chr-year' }, e.y), h('span', {}, e.text)));
}

// =========================================================================== NPC conversation
export class NPCMenu {
  constructor(game, msg) {
    this.game = game; this.kind = 'npc'; this.msg = msg; this.id = msg.id;
    this.log = [];
    // everything said before (kept by the server with the person) comes back when the window opens again
    for (const [role, text] of msg.log || []) this.log.push([role === 'you' ? 'p' : role === 'npc' ? 'n' : 's', role === 'you' ? 'You: ' + text : role === 'npc' ? msg.name + ': ' + text : text]);
    if ((msg.log || []).length) this.log.push(['s', '— earlier —']);
    this.el = panel(msg.name, { style: { width: '760px' }, icon: 'chat' });
    // a full-length live view of them: whatever they do (wave, hug, cry, dance, walk off to follow you) shows here
    this.canvas = h('canvas', { width: 150, height: 230, class: 'npc-live' });
    this.portrait = new Portrait(this.canvas, { mode: 'full', fov: 28 });
    this.app = game.entities.apps.get(msg.id) || null;
    if (this.app && !this._sheathed()) this.portrait.setApp(this.app);
    this._fieldLook();
    this.render();
    if (msg.thought && game.settings.gameplay.show_thoughts !== false) this.addLog('s', `(${msg.name} is thinking: "${msg.thought}")`);
    this.live = setInterval(() => this._mirror(), 100);
  }
  dispose() { clearInterval(this.live); this.portrait.dispose(); }
  // held in a Display Stand's field under its sheath of light (they went in underdressed): their picture here is the
  // field's light, never their body
  _sheathed() {
    const e = this.game.entities.map.get(this.id);
    return !!(e && e.last && e.last.disp && e.last.disp.sh);
  }
  _fieldLook() {
    const sh = this._sheathed();
    if (sh && this.portrait.model) this.portrait.setApp(null);
    else if (!sh && !this.portrait.model && this.app) this.portrait.setApp(this.app);
    this.canvas.style.background = sh ? 'radial-gradient(ellipse at 50% 52%, rgba(190,244,255,0.9) 0, rgba(99,230,255,0.45) 28%, rgba(99,230,255,0.08) 62%, transparent 76%)' : '';
  }
  _mirror() {
    const e = this.game.entities.map.get(this.id);
    const s = e && e.last;
    if (!s) return;
    this._fieldLook();
    const g = this.game, eye = g.camera ? g.camera.position : null;
    this.portrait.setState({ anim: s.anim === 'walk' || s.anim === 'run' ? s.anim : s.anim, pose: s.pose, expr: s.expr, em: s.em, cold: s.cold,
      pain: s.pain, held: s.held, sit: s.sit, sleep: s.sleep, dead: s.dead, uncon: s.uncon, crouch: s.crouch, speech: s.speech, speed: e.speed || 0,
      disp: s.disp });
  }
  addLog(cls, text) { this.log.push([cls, text]); if (this.log.length > 60) this.log.shift(); this.renderLog(); }
  refresh(m) {
    if (!m) return this.render();
    if (m.t === 'npc_rel') { this.msg.rel = m.rel; this.msg.emotions = m.emotions; this.renderMeters(); }
    if (m.t === 'npc_reply') {
      this.thinking = false;
      this.addLog('n', `${this.msg.name}: ${m.text}`);
      const did = { follow: 'falls in beside you', stop_following: 'stops following you', wait_here: 'waits here', leave: 'walks away', go_home: 'heads home',
        give_gift: 'hands you something', hug: 'hugs you', shake_hands: 'shakes your hand', wave: 'waves', nod: 'nods', laugh: 'laughs', cry: 'starts to cry',
        dance: 'starts dancing', sit_down: 'sits down', attack: 'attacks you!', flee: 'runs from you', trade: 'shows you their wares' }[m.action];
      if (m.action && m.action !== 'none') this.addLog('s', `(${this.msg.name} ${did || String(m.action).replace(/_/g, ' ')})`);
      if (m.rel) { this.msg.rel = m.rel; this.renderMeters(); }
      if (m.emotion) this.portrait.setState({ expr: [m.emotion, 0.7] });
    }
    if (m.t === 'npc_thoughts') { for (const th of m.thoughts.slice(-5)) this.addLog('s', `thinks: "${th[1]}"`); for (const [k, v, why] of m.emotions || []) this.addLog('s', `feels ${k} (${Math.round(v * 100)}%)${why ? ' — ' + why : ''}`); }
  }
  render() {
    const g = this.game, m = this.msg;
    const b = clear(this.el.body);
    this.meterBox = h('div', { class: 'col grow' });
    b.appendChild(h('div', { class: 'npc-head' }, this.canvas, h('div', { class: 'col grow' },
      h('div', { class: 'row' }, h('span', { class: 'npc-name' }, m.name), m.activity ? h('span', { class: 'muted' }, '— ' + m.activity) : null), this.meterBox)));
    this.renderMeters();
    const acts = h('div', { class: 'npc-actions' });
    const label = { talk: 'Talk', trade: 'Trade', give: 'Give held item', compliment: 'Compliment', insult: 'Insult', flirt: 'Flirt', ask_follow: 'Ask to join', dismiss: 'Dismiss',
      hug: 'Hug', touch_arm: 'Touch arm', push: 'Push', attack: 'Attack', thoughts: 'Read thoughts', inventory: 'Inspect', favorite: 'Favourite',
      release: 'Release from the field', field: 'Field settings' };
    const ic = { trade: 'scales', give: 'gift', compliment: 'laurel', insult: 'brand', flirt: 'hearts', ask_follow: 'party', dismiss: 'door', hug: 'hearts',
      touch_arm: 'hand', push: 'hand', attack: 'weapon', thoughts: 'thoughts', inventory: 'inspect', favorite: 'star', release: 'stand', field: 'settings' };
    for (const a of m.menu) {
      if (a === 'talk') continue;
      acts.appendChild(h('button', { class: 'btn small' + (a === 'attack' || a === 'push' || a === 'insult' ? ' danger' : ''), onclick: () => this.act(a) }, ic[a] ? icon(ic[a]) : null, label[a] || titleCase(a)));
    }
    b.appendChild(acts);
    this.logEl = h('div', { class: 'talklog scroll', style: { marginTop: '10px' } });
    b.appendChild(this.logEl);
    this.renderLog();
    const inp = h('input', { type: 'text', placeholder: 'Say something to ' + m.name + '...', style: { flex: 1 }, autofocus: true });
    const send = () => { const v = inp.value.trim(); if (!v) return; inp.value = ''; this.addLog('p', 'You: ' + v); this.thinking = true; this.renderLog(); g.link.send({ t: 'npc_talk', id: m.id, text: v }); };
    inp.addEventListener('keydown', (e) => { if (e.key === 'Enter') send(); e.stopPropagation(); });
    b.appendChild(h('div', { class: 'row', style: { marginTop: '8px' } }, inp, h('button', { class: 'btn primary', onclick: send }, icon('chat'), 'Say')));
    setTimeout(() => { if (inp.isConnected) inp.focus(); }, 30);
  }
  renderMeters() {
    const m = this.msg, box = this.meterBox;
    if (!box) return;
    clear(box);
    const rel = m.rel || {};
    const bar = (label, v, col, signed) => {
      const pct = clamp(Math.abs(v)) * (signed ? 50 : 100);
      const fill = h('div', { style: { left: signed ? (v >= 0 ? '50%' : (50 - pct) + '%') : '0', width: '0%', background: col } });
      requestAnimationFrame(() => { fill.style.width = pct + '%'; });
      return h('div', { class: 'meter' }, h('span', { class: 'ml' }, label), h('div', { class: 'mb' + (signed ? ' center' : '') }, fill), h('span', { class: 'mv' }, Math.round(v * 100)));
    };
    box.appendChild(bar('Liking', rel.like || 0, (rel.like || 0) >= 0 ? '#79ffa0' : '#ff4a3d', true));
    box.appendChild(bar('Trust', rel.trust || 0, '#56d6e8', true));
    box.appendChild(bar('Familiar', rel.familiarity || 0, '#b08d57'));
    if ((rel.romance || 0) > 0.01 || (rel.attraction || 0) > 0.01) box.appendChild(bar('Romance', rel.romance || 0, '#e070a0'));
    if ((rel.fear || 0) > 0.01) box.appendChild(bar('Fear', rel.fear || 0, '#a070e0'));
    const em = (m.emotions || []).map(([k, v]) => h('span', { class: 'tag' }, `${k} ${Math.round(v * 100)}`));
    box.appendChild(h('div', {}, em.length ? em : h('span', { class: 'muted' }, 'calm'), (rel.tags || []).map((t) => h('span', { class: 'tag good' }, t))));
    const ex = (m.emotions && m.emotions[0]) ? m.emotions[0] : null;
    if (ex) this.portrait.setState({ expr: [({ joy: 'happy', anger: 'angry', fear: 'scared', sadness: 'sad', surprise: 'surprised', disgust: 'disgusted', shame: 'ashamed', embarrassment: 'blushing', attraction: 'smitten', affection: 'smitten', curiosity: 'curious' })[ex[0]] || 'content', ex[1]] });
  }
  renderLog() {
    if (!this.logEl) return;
    clear(this.logEl);
    for (const [c, t] of this.log) this.logEl.appendChild(h('div', { class: c }, t));
    if (this.thinking) this.logEl.appendChild(h('div', { class: 's thinking' }, this.msg.name + ' is thinking'));
    this.logEl.scrollTop = 1e9;
  }
  act(a) {
    const g = this.game, m = this.msg;
    if (a === 'trade') { if (m.store) g.link.send({ t: 'shop_open', key: m.store }); return; }
    if (a === 'inventory') { g.link.send({ t: 'npc_inspect', id: m.id }); return; }
    if (['compliment', 'insult', 'flirt', 'ask_follow', 'dismiss'].includes(a)) this.thinking = true;
    g.link.send({ t: 'npc_action', id: m.id, a, slot: g.inv.hotbar });
    this.addLog('s', `(you ${({ give: 'offer your ' + itemName(g, g.inv.slots[g.inv.hotbar]), touch_arm: 'touch their arm', ask_follow: 'ask them to join you', favorite: 'mark them as your favourite',
      release: 'let them down from the field', field: 'open the field\'s settings' })[a] || a.replace(/_/g, ' ')})`);
  }
}

// =========================================================================== F2 inspect
export class InspectWindow {
  constructor(game, data) { this.game = game; this.kind = 'inspect'; this.data = data; this.tab = 'overview'; this.el = panel(data.name || 'Inspect', { style: { width: '860px', height: '80vh' }, icon: 'inspect' }); this.render(); }
  refresh(m) { if (m && m.data && m.data.id === this.data.id) { this.data = m.data; this.render(); } }
  render() {
    const g = this.game, d = this.data;
    const b = clear(this.el.body);
    if (d.error) { b.appendChild(h('div', {}, d.error)); return; }
    b.appendChild(h('div', { class: 'tabs' }, [['overview', 'Overview', 'eye'], ['inventory', 'Inventory & outfit', 'inventory'], ['mind', 'Mind', 'brain'], ['body', 'Body', 'figure'], ['people', 'Relationships', 'hearts'], ['brain', 'Brain', 'gears']].map(([k, l, ic]) =>
      h('div', { class: 'tab' + (this.tab === k ? ' active' : ''), onclick: () => { this.tab = k; this.render(); } }, icon(ic), l))));
    const body = h('div', { class: 'scroll', style: { maxHeight: '66vh', paddingTop: '8px' } });
    b.appendChild(body);
    const app = d.appearance || {};
    if (this.tab === 'overview') {
      body.appendChild(kv( 'Name', d.name, 'Age', Math.floor(d.age), 'Sex', d.sex === 'f' ? 'female' : 'male', 'Profession', titleCase(d.profession || 'none'),
        'Town', d.town || '', 'Doing', d.activity || '', 'Role', d.role || '', 'Height', (app.h || 0).toFixed(2) + ' m', 'Weight', Math.round(app.w || 0) + ' kg',
        'Body fat', Math.round((app.fat || 0) * 100) + '%', 'Body form', titleCase((d.phen && d.phen.form) || ''), 'Eyes', (d.phen && d.phen.eye_name) || app.eye, 'Hair', ((d.phen && d.phen.hair_name) || '') + ' ' + (app.hairtex || ''),
        'Traits', (app.traits || []).join(', ') || '-', 'Wallet', fmtMoney(d.wallet || 0), 'Home', d.home ? d.home.key || '' : 'none'));
      body.appendChild(h('h3', {}, 'Story'));
      body.appendChild(h('p', {}, d.backstory || ''));
      body.appendChild(h('h3', {}, 'Personality'));
      body.appendChild(h('div', {}, Object.entries(d.tags || {}).sort((a, c) => c[1] - a[1]).slice(0, 16).map(([k, v]) => h('span', { class: 'tag' }, `${k} ${Math.round(v * 100)}`))));
      body.appendChild(h('h3', {}, 'Values'));
      body.appendChild(h('div', {}, Object.entries(d.values || {}).map(([k, v]) => h('span', { class: 'tag' }, `${k} ${Math.round(v * 100)}`))));
      body.appendChild(h('h3', {}, 'Skills'));
      body.appendChild(h('div', {}, Object.entries(d.skills || {}).sort((a, c) => c[1] - a[1]).slice(0, 12).map(([k, v]) => h('span', { class: 'tag' }, `${k} ${Math.round(v * 100)}`))));
    } else if (this.tab === 'inventory') {
      body.appendChild(h('h3', {}, 'Wearing'));
      const of = h('div', { class: 'slots', style: { gridTemplateColumns: 'repeat(9, 46px)' } });
      for (const s of SLOT_ORDER) { const it = (d.outfit || {})[s]; const el = h('div', { class: 'slot' + (it ? '' : ' empty-slot'), 'data-hint': SLOT_HINT[s] }); if (it) { for (const c of slotContent(g, it)) el.appendChild(c); el.onmouseenter = () => g.ui.showTip(it, undefined, el); el.onmouseleave = () => g.ui.hideTip(); } of.appendChild(el); }
      body.appendChild(of);
      body.appendChild(h('h3', {}, 'Carrying'));
      const inv = h('div', { class: 'slots', style: { gridTemplateColumns: 'repeat(9, 46px)' } });
      for (const it of (d.inv && d.inv.slots) || []) { const el = h('div', { class: 'slot' + (it ? '' : ' empty-slot') }); if (it) { for (const c of slotContent(g, it)) el.appendChild(c); el.onmouseenter = () => g.ui.showTip(it, undefined, el); el.onmouseleave = () => g.ui.hideTip(); } inv.appendChild(el); }
      body.appendChild(inv);
      if (d.wardrobe) { body.appendChild(h('h3', {}, 'Wardrobe')); body.appendChild(h('div', { class: 'muted' }, Object.keys(d.wardrobe).map(titleCase).join(', '))); }
    } else if (this.tab === 'mind') {
      body.appendChild(h('h3', {}, 'Emotions (and why)'));
      for (const [k, v] of Object.entries(d.emotions || {}).sort((a, c) => c[1] - a[1])) {
        if (v < 0.02) continue;
        const src = (d.emotion_sources || {})[k];
        body.appendChild(h('div', { class: 'meter' }, h('span', { class: 'ml' }, k), h('div', { class: 'mb' }, h('div', { style: { left: 0, width: (v * 100) + '%', background: '#56d6e8' } })),
          h('span', { class: 'mv' }, Math.round(v * 100)), h('span', { class: 'muted', style: { width: '320px' } }, src ? (Array.isArray(src) ? src.map((s) => s.why || s[1] || '').filter(Boolean).slice(-2).join('; ') : (src.why || '')) : '')));
      }
      body.appendChild(h('h3', {}, 'Needs'));
      for (const [k, v] of Object.entries(d.needs || {})) body.appendChild(h('div', { class: 'meter' }, h('span', { class: 'ml' }, k), h('div', { class: 'mb' }, h('div', { style: { left: 0, width: (v * 100) + '%', background: v < 0.3 ? '#ff4a3d' : '#79ffa0' } })), h('span', { class: 'mv' }, Math.round(v * 100))));
      body.appendChild(h('h3', {}, 'Thoughts'));
      for (const t of (d.thoughts || []).slice().reverse()) body.appendChild(h('div', { class: 'muted' }, '“' + t[1] + '”'));
      body.appendChild(h('h3', {}, 'Memories'));
      for (const mm of (d.memories || []).slice().reverse()) body.appendChild(h('div', { class: 'muted' }, (mm.text || mm[2] || JSON.stringify(mm)).toString().slice(0, 160)));
    } else if (this.tab === 'body') {
      const v = d.vitals || {};
      body.appendChild(kv( 'Heart rate', v.hr + ' bpm', 'Blood pressure', v.bp, 'SpO₂', v.spo2 + '%', 'Temperature', v.temp + ' °C', 'Blood', `${v.blood}/${v.blood_max} ml`,
        'Shock class', v.shock, 'Pain', v.pain, 'Alcohol', v.bac, 'Toxins', v.toxin, 'Conscious', v.conscious, 'Hunger', v.hunger, 'Thirst', v.thirst, 'Energy', v.energy,
        'Bladder', v.bladder, 'Hygiene', v.hygiene, 'Pregnant', v.pregnant ? 'yes' : 'no'));
      body.appendChild(h('h3', {}, 'Injuries'));
      const w = Object.entries(v.wounds || {});
      if (!w.length) body.appendChild(h('div', { class: 'muted' }, 'None.'));
      for (const [p, x] of w) body.appendChild(h('div', { class: 'li' }, titleCase(p), h('span', { class: 'right muted' }, `${x.hp}/${x.max}` + (x.bleed > 0 ? ' bleeding' : '') + (x.frac ? ' fracture' : ''))));
      body.appendChild(h('h3', {}, 'Physique (from genes)'));
      body.appendChild(h('div', {}, Object.entries(d.phen || {}).filter(([k, x]) => typeof x !== 'object').map(([k, x]) => h('span', { class: 'tag' }, `${k}: ${x}`))));
      if (d.face) body.appendChild(h('div', {}, Object.entries(d.face).map(([k, x]) => h('span', { class: 'tag' }, `${k} ${x}`))));
    } else if (this.tab === 'people') {
      if (d.rel_player) body.appendChild(h('div', { class: 'li' }, h('b', {}, 'You'), h('span', { class: 'muted right' }, Object.entries(d.rel_player).filter(([k]) => k !== 'tags').map(([k, x]) => `${k} ${Math.round(x * 100)}`).join('  '))));
      for (const [id, r] of Object.entries(d.relationships || {})) body.appendChild(h('div', { class: 'li' }, h('span', { class: 'grow' }, r.name || id, (r.tags || []).map((t) => h('span', { class: 'tag' }, t))),
        h('span', { class: 'muted' }, `like ${Math.round((r.like || 0) * 100)} trust ${Math.round((r.trust || 0) * 100)}` + (r.romance ? ` romance ${Math.round(r.romance * 100)}` : ''))));
      if (d.family) body.appendChild(h('div', { class: 'muted', style: { marginTop: '8px' } }, 'Family: ' + JSON.stringify(d.family).slice(0, 400)));
    } else if (this.tab === 'brain') {
      body.appendChild(h('h3', {}, 'Current options (utility scores)'));
      for (const s of d.scores || []) body.appendChild(h('div', { class: 'meter' }, h('span', { class: 'ml' }, s[1]), h('div', { class: 'mb' }, h('div', { style: { left: 0, width: clamp(s[0] / 1.6) * 100 + '%', background: '#b08d57' } })), h('span', { class: 'mv' }, s[0].toFixed(2)), h('span', { class: 'muted' }, s[2])));
      if (d.habits) { body.appendChild(h('h3', {}, 'Habit network')); body.appendChild(h('pre', { class: 'tpl' }, JSON.stringify(d.habits, null, 1).slice(0, 1600))); }
      body.appendChild(h('h3', {}, 'Senses'));
      body.appendChild(h('div', { class: 'muted' }, 'Sees: ' + (d.percepts || []).map((p) => p.kind + (p.name ? ' ' + p.name : '')).join(', ')));
      body.appendChild(h('div', { class: 'muted' }, 'Hears: ' + (d.heard || []).map((x) => `${x[0]} (${x[1]})`).join(', ')));
      body.appendChild(h('div', { class: 'muted' }, 'Awareness of you: ' + Math.round(((d.aware || {}).player || 0) * 100) + '%'));
      body.appendChild(h('pre', { class: 'tpl' }, JSON.stringify(d.debug || {}, null, 1)));
    }
  }
}

// =========================================================================== read / write / thoughts / creature / pause / death
export function readWindow(game, title, text) {
  const p = panel(title || 'Text', { style: { width: '620px' }, icon: 'book' });
  p.body.appendChild(h('div', { class: 'reader' }, text || ''));
  return { kind: 'read', el: p };
}

export function writeWindow(game, slot, it) {
  const p = panel(it.k === 'book_blank' ? 'Write a book' : 'Write a note', { style: { width: '620px' }, icon: 'quill' });
  const title = h('input', { type: 'text', placeholder: 'Title', style: { width: '100%', marginBottom: '6px' } });
  const ta = h('textarea', { rows: 14, placeholder: 'Write here...' });
  for (const el of [title, ta]) el.addEventListener('keydown', (e) => e.stopPropagation());
  p.body.appendChild(title);
  p.body.appendChild(ta);
  const win = { kind: 'write', el: p };
  p.body.appendChild(h('div', { class: 'row', style: { marginTop: '8px' } },
    h('button', { class: 'btn primary', onclick: () => { game.link.send({ t: 'write', slot, title: title.value, text: ta.value }); game.ui.closeAll(); } }, icon('seal'), 'Sign and keep')));
  return win;
}

export function creatureWindow(game, e) {
  const s = e.last;
  const p = panel(s.name || titleCase(s.sp), { style: { width: '380px' }, icon: 'paw' });
  p.body.appendChild(kv( 'Species', titleCase(s.sp), 'Health', Math.round((s.hp || 0) * 100) + '%', 'Temper', s.hostile ? 'hostile' : 'calm', 'Owner', s.owner ? (s.owner === 'player' ? 'you' : s.owner) : 'wild'));
  const row = h('div', { class: 'row', style: { marginTop: '10px', flexWrap: 'wrap' } });
  if (s.owner === 'player') {
    row.appendChild(h('button', { class: 'btn', onclick: () => { game.link.send({ t: 'party_cmd', id: s.id, cmd: 'follow' }); game.ui.closeAll(); } }, icon('party'), 'Follow'));
    row.appendChild(h('button', { class: 'btn', onclick: () => { game.link.send({ t: 'party_cmd', id: s.id, cmd: 'wait' }); game.ui.closeAll(); } }, icon('home'), 'Stay'));
  } else row.appendChild(h('div', { class: 'muted' }, 'Hold animal feed and use it on the animal to tame it. Feed two of a kind to breed them.'));
  p.body.appendChild(row);
  return { kind: 'creature', el: p };
}

export function pauseWindow(game) {
  const p = panel('Paused', { style: { width: '380px' }, noclose: false, icon: 'pause' });
  const b = (label, ic, fn, cls = '') => h('button', { class: 'btn ' + cls, style: { width: '100%', padding: '11px 16px', justifyContent: 'flex-start', fontSize: '12.5px' }, onclick: fn }, icon(ic), label);
  p.body.appendChild(h('div', { class: 'col', style: { gap: '9px' } },
    h('div', { class: 'row', style: { justifyContent: 'center', gap: '10px', margin: '2px 0 8px' } }, icon('emblem', 'xl'),
      h('div', {}, h('div', { style: { font: '600 18px var(--head)', color: 'var(--brass2)', letterSpacing: '3px' } }, 'RUST & BLOOM'),
        h('div', { class: 'muted', style: { fontSize: '11px', letterSpacing: '1px' } }, game.worldName ? 'The world of ' + game.worldName + ' waits' : 'The world waits'))),
    b('Resume', 'play', () => game.ui.closeAll(), 'primary'),
    b('Settings', 'settings', () => game.openSettings()),
    b('Journal & help', 'journal', () => game.openJournal('help')),
    b('Save world', 'seal', async () => { await apiPost('save', {}); game.ui.notify('system', 'World saved'); }),
    b('Save & quit to menu', 'door', () => game.quitToMenu(), 'danger')));
  return { kind: 'pause', el: p };
}

export function deathWindow(game, cause) {
  const el = h('div', { id: 'deathscreen' }, icon('skull'), h('h1', {}, 'YOU DIED'), h('div', { class: 'muted' }, cause || ''),
    h('div', { class: 'row' },
      h('button', { class: 'btn primary', onclick: () => { game.link.send({ t: 'respawn' }); game.ui.closeAll(); } }, icon('sprout'), 'Wake up again'),
      h('button', { class: 'btn', onclick: () => game.quitToMenu() }, icon('door'), 'Quit to menu')));
  return { kind: 'death', el };
}
