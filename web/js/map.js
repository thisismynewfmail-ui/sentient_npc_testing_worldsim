// World map: the server's terrain map image, towns, roads and rivers, with pan, zoom, markers and a detailed view of
// loaded chunks near you. It is your map: outside creative mode it shows only what you have found - the towns you have
// been to or come within sight of, the hidden peoples' towns once anyone has found them, the sites of the lost age
// explorers have found or you have come upon (GET /api/travel: discovered, places; sentient/sim/travel.py) - and every
// party of explorers away from home, live (GET /api/explorers/away, polled every POLL_MS). Towns you have been to are
// marked: click one for the travel panel (distance, how long the journey takes, when you arrive, who comes along) and
// travel there. In creative mode (F4) everything is shown: every town (the hidden peoples' as well) and every site -
// and every place on the map is a destination: a town, a site, a party of explorers, your marker ("arrive at once"
// skips the journey's time). A right-click sets your marker (beacon.js shows it in the world); a right-click again
// takes it away. The map keeps its view (zoom and centre) - in memory while you play and with the player on the server
// across saves (map_view).
//
// Every picture on it comes from mapicons.js - settlements as enamel medallions in their realm's colours, the sites of
// the lost age as brass plaques, roads drawn by what they are made of, rivers by their width - and the Map Key at the
// bottom left (tabs: towns, places, routes, life, realms) draws its entries with the very same functions. Each entry is
// a switch with a count beside it (how many are on your map): a click shows only that kind of thing (more clicks add
// more kinds, a double-click shows it alone, "Show all" brings everything back - the filter is kept while you play),
// hovering it makes every such place glow on the map; "you", "your marker", "a house or lot" and "chosen" centre the
// map on them. Above the key, as wide, the Address Book: the places you have bookmarked (the Bookmark toggle under a
// place's name in its travel panel - a town, a site, your marker kept as a spot), newest first, each with its own picture,
// its name and a line about it (what it is, its realm, how far, whether you can travel there); a click there is a click
// on the place on the map (centred, its travel panel open), hovering makes it glow, x takes it out. The book is kept with
// you on the server (map_bookmark, bookmarks); bookmarked places wear a pink ribbon on the map, and a kept spot a brass
// stud. Round buttons at the bottom right zoom, centre on you and on your marker; a compass rose and a scale frame the
// view.
import { h, panel, clear, titleCase, clamp } from './util.js';
import { apiGet } from './net.js';
import { icon } from './icons.js';
import {
  TOWN_KINDS, SITE_KINDS, ROAD_KINDS, LIFE_KINDS, EXP_KINDS, EXP_STATES, EXP_COL, townRadius, drawTown, drawWaystone, drawSelection,
  drawSite, drawRoads, drawRivers, strokeRoads, drawRoute, drawPlayer, drawPin, drawMarkerPin, drawDot, drawExplorer, drawLabel,
  drawCompassRose, drawGrid, drawScaleBar, keyCanvas, keySegment, drawHalo, drawLineGlow, lineLength, drawBookmarkTab, drawSpot,
} from './mapicons.js';

const POLL_MS = 1500;
const STATE_WORD = { travelling: 'Travelling to', returning: 'Returning to', camping: 'Camping on the way to', resting: 'Resting on the way to',
  exploring: 'Exploring', working: 'Working at' };
const KIND_WORD = { expedition: 'expedition', outing: 'outing', work: 'work party' };
const KEY_TABS = [['towns', 'settlements', 'Towns'], ['places', 'ruin', 'Places'], ['routes', 'road', 'Routes'], ['life', 'people', 'Life'], ['realms', 'realm', 'Realms']];
const KEY_STORE = 'rb_mapkey';
const BOOK_STORE = 'rb_mapbook';
// the key's switches - each kind of thing it can show alone - and the tab each lives on
const FILTERS = { town: 'towns', mark: 'towns', site: 'places', line: 'routes', life: 'life', exp: 'life', state: 'life', realm: 'realms' };
const MARKS = [['visited', 'Visited'], ['hidden', "Hidden people's town"], ['ruined', 'Ruined']];
const newFilter = () => Object.fromEntries(Object.keys(FILTERS).map((k) => [k, new Set()]));
// a person or a creature near you, as the map draws them (null: nothing it draws)
const lifeKind = (e) => (!e.pos || !e.last ? null : e.last.type === 'npc' ? (e.last.party ? 'party' : 'npc') : e.last.type === 'creature' ? (e.last.hostile ? 'hostile' : 'animal') : null);
const fmtLen = (m) => (m < 1000 ? Math.round(m) + ' m' : (m / 1000).toFixed(m < 9950 ? 1 : 0) + ' km');

const STYLE = `
#mapwin .mapwrap { position: relative; flex: 1; min-height: 0; display: flex; }
#mapwin canvas.fx { position: absolute; left: 0; top: 0; pointer-events: none; background: transparent; cursor: default; }
#mapwin .tpanel { position: absolute; top: 12px; right: 12px; z-index: 5; width: 330px; max-height: calc(100% - 24px); overflow-y: auto; padding: 14px 16px 16px;
  border-radius: 20px; border: 2.5px solid transparent; background: linear-gradient(180deg, rgba(40,36,28,.97), rgba(18,16,12,.97)) padding-box, var(--frame) border-box;
  box-shadow: 0 0 0 1px var(--ink), 0 12px 34px rgba(0,0,0,.7); font-size: 12px; animation: tpanel-in .35s cubic-bezier(.25,1.35,.5,1); }
@keyframes tpanel-in { from { opacity: 0; transform: translateX(30px); } to { opacity: 1; transform: none; } }
#mapwin .tpanel .tname { display: flex; align-items: center; gap: 8px; font: 600 20px/1.15 var(--head); color: var(--brass2); padding-right: 30px; text-shadow: 0 1px 0 #000; }
#mapwin .tpanel .tname canvas { flex: none; }
#mapwin .tpanel .tkind { color: var(--verd2); font: 700 10px var(--font); text-transform: uppercase; letter-spacing: 1.2px; margin: 4px 0 10px; }
#mapwin .tpanel .tx { position: absolute; right: 10px; top: 10px; cursor: pointer; width: 26px; height: 26px; border-radius: 50%; display: flex; align-items: center; justify-content: center;
  border: 1.5px solid transparent; background: linear-gradient(180deg, #4a3d2a, #221b12) padding-box, var(--frame) border-box; box-shadow: 0 0 0 1px var(--ink); transition: transform .15s; }
#mapwin .tpanel .tx .ri { width: 15px; height: 15px; }
#mapwin .tpanel .tx:hover { transform: rotate(90deg); }
#mapwin .tpanel table { width: 100%; border-collapse: collapse; margin: 6px 0 12px; }
#mapwin .tpanel td { padding: 4px 0; vertical-align: top; border-top: 1px solid rgba(74,66,52,.55); }
#mapwin .tpanel td.k { color: var(--muted); width: 88px; padding-right: 8px; font: 700 10px var(--font); text-transform: uppercase; letter-spacing: .6px; padding-top: 6px; }
#mapwin .tpanel .why { display: flex; gap: 6px; align-items: flex-start; color: #ffb0a0; margin: 4px 0 10px; line-height: 1.4; }
#mapwin .tpanel .why .ri { width: 18px; height: 18px; }
#mapwin .tpanel .note { color: var(--muted); line-height: 1.45; }
#mapwin .tpanel .btn.go { width: 100%; padding: 10px; font-size: 12.5px; letter-spacing: .8px; white-space: normal; line-height: 1.3; }
#mapwin .tpanel .crt { display: flex; align-items: center; gap: 5px; color: var(--bloom2); font: 700 10px var(--font); letter-spacing: .8px; margin: -4px 0 10px; }
#mapwin .tpanel .crt .ri { width: 16px; height: 16px; }
#mapwin .tpanel .lore { color: #cfc6b2; font-style: italic; line-height: 1.4; margin: 4px 0 8px; }
#mapwin .tpanel label.now { display: flex; gap: 8px; align-items: center; margin: 2px 0 10px; color: var(--text); cursor: pointer; }
#mapwin .tpanel label.now small { color: var(--muted); }
#mapwin .etip { position: absolute; z-index: 6; pointer-events: none; max-width: 300px; padding: 9px 12px; border-radius: 14px; border: 2px solid transparent;
  background: linear-gradient(180deg, rgba(36,33,26,.97), rgba(16,15,12,.97)) padding-box, var(--frame) border-box; box-shadow: 0 0 0 1px var(--ink), 0 8px 20px rgba(0,0,0,.6);
  font-size: 12px; line-height: 1.38; }
#mapwin .etip .en { display: flex; align-items: center; gap: 6px; font: 600 14px var(--head); color: var(--brass2); }
#mapwin .etip .en .ri { width: 18px; height: 18px; }
#mapwin .etip .em { color: var(--muted); font-size: 11px; }
#mapwin .legend .crt { color: var(--bloom2); }
`;

function ensureStyle() {
  if (document.getElementById('mapwin-style')) return;
  const st = document.createElement('style');
  st.id = 'mapwin-style';
  st.textContent = STYLE;
  document.head.appendChild(st);
}

// the size of a settlement's medallion at this zoom: small when the whole land is in view, full size up close
const zoomK = (scale) => clamp(0.58 + scale * 0.55, 0.62, 1.15);

export class MapWindow {
  constructor(game) {
    ensureStyle();
    this.game = game;
    this.kind = 'map';
    // what the map knows - filled in from the server as soon as it answers
    this.visited = new Set();
    this.discovered = new Set();   // the towns on your map: been there or seen (and the hidden peoples' that anyone has found)
    this.here = null;
    this.places = [];      // what the server adds to the towns of the map: found sites; in creative mode every site and hidden town
    this.creative = this._gameCreative = !!game.creative;
    this.instant = false;  // (creative) arrive at once
    this.sel = null;       // the place chosen for the travel panel: a town, a site, a party of explorers, the marker
    this.plan = null;      // its journey, as the server plans it
    this.exps = new Map(); // explorers away from home: id -> {a, b, t, d} (positions interpolated between polls)
    this.hoverExp = null;
    this.keyHover = null;  // the key's entry under the mouse, {cat, val}: every such place glows on the map
    this.bookHover = null; // the address book's entry under the mouse: that place glows
    this.filter = game.mapFilter || (game.mapFilter = newFilter());   // what the key shows alone (kept while you play)
    this.shown = null;     // what was drawn last: {towns, sites, exps, of} (the info line)
    this.disposed = false;
    this.legend = h('span', { class: 'legend' });
    this.el = panel('World Map', { id: 'mapwin', icon: 'map', extra: this.legend });
    this.canvas = h('canvas');
    this.fx = h('canvas', { class: 'fx' });
    this.tip = h('div', { class: 'etip hidden' });
    this.side = h('div', { class: 'tpanel hidden' });
    // the left: the address book above the key, as wide (a column: the book takes what room the key leaves it)
    this.leftCol = h('div', { class: 'mapside' }, this._buildBook(), this._buildKey());
    this.wrap = h('div', { class: 'mapwrap' }, this.canvas, this.fx, this.tip, this.side, this.leftCol, this._buildZoom());
    this.info = h('div', { class: 'info legend' });
    this.el.body.style.display = 'flex';
    this.el.body.style.flexDirection = 'column';
    this.el.body.style.flex = '1';
    this.el.body.appendChild(this.wrap);
    this.el.body.appendChild(this.info);
    this.img = new Image();
    this.img.onload = () => this.draw();
    this.img.src = '/api/worldmap.png?' + Date.now();
    const p = game.player.pos;
    this.cx = p[0]; this.cz = p[2];
    this.scale = 0.5;      // pixels per block
    // where it was looking when last closed (in memory while you play; with the player on the server across saves)
    const v = game.mapView;
    if (v && isFinite(v.cx) && isFinite(v.cz) && isFinite(v.scale)) { this.cx = v.cx; this.cz = v.cz; this.scale = clamp(v.scale, 0.01, 8); }
    this._sentView = v ? [v.cx, v.cz, v.scale].join(',') : null;
    this._view0 = v ? null : [this.cx, this.cz, this.scale];     // (no view known yet: the server's saved one, if it has one)
    this._legend();
    this._bind();
    // the zoom buttons step aside, to the left of the travel panel, only while the panel reaches down to them (measured
    // whenever the panel, the map or the buttons change size: a place chosen, its journey planned, the window resized)
    this._ro = typeof ResizeObserver === 'function' ? new ResizeObserver(() => this._fitZoom()) : null;
    if (this._ro) for (const el of [this.side, this.wrap, this.zoomEl]) this._ro.observe(el);
    this._travelReady = this._refreshTravel();
    this._poll();
    this._pollT = setInterval(() => this._poll(), POLL_MS);
    this._loop();
    setTimeout(() => this.draw(), 30);
  }

  refresh() { this._refreshTravel(); this.draw(); this._fillKey(); }

  dispose() {
    this.disposed = true;
    clearInterval(this._pollT);
    clearTimeout(this._viewT);
    cancelAnimationFrame(this._raf);
    if (this._ro) this._ro.disconnect();
    window.removeEventListener('mouseup', this._onUp);
    window.removeEventListener('mousemove', this._onMove);
    this._keepView(true);
  }

  // the view as it is now: kept in memory at once, sent to the server (with the player's saved state) when the map
  // closes - and a moment after panning or zooming stops, in case the game ends some other way
  _keepView(now) {
    const v = { cx: Math.round(this.cx * 10) / 10, cz: Math.round(this.cz * 10) / 10, scale: Math.round(this.scale * 10000) / 10000 };
    this.game.mapView = v;
    const key = [v.cx, v.cz, v.scale].join(',');
    if (key === this._sentView) return;
    clearTimeout(this._viewT);
    const send = () => { this._sentView = key; try { this.game.link.send(Object.assign({ t: 'map_view' }, v)); } catch (e) { /* offline */ } };
    if (now) send(); else this._viewT = setTimeout(() => { if (!this.disposed) send(); }, 1200);
  }

  _legend() {
    const bits = ['Drag to pan • wheel to zoom • double-click to centre on you • right-click: ' + (this.game.marker ? 'remove your marker' : 'set a marker')];
    clear(this.legend);
    if (this.creative) {
      this.legend.appendChild(document.createTextNode(bits[0] + ' • '));
      this.legend.appendChild(h('span', { class: 'crt' }, 'creative: click any place on the map to travel there'));
    } else this.legend.appendChild(document.createTextNode(bits[0] + ' • click a town you have visited to travel'));
    if (this.markBtn) this.markBtn.classList.toggle('hidden', !this.game.marker);
  }

  // the marker was set or taken away (here or by the server)
  onMarker() {
    this._legend();
    if (this.sel && this.sel.kind === 'marker') {
      const mk = this.game.marker;
      if (!mk) this.select(null); else this.select(this._markerPlace());
    }
    this.draw();
    this._keyState();
  }

  // ------------------------------------------------------------------ the key
  _buildKey() {
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(KEY_STORE) || '{}') || {}; } catch (e) { saved = {}; }
    this.keyTab = KEY_TABS.some((t) => t[0] === saved.tab) ? saved.tab : 'towns';
    const key = h('div', { class: 'mapkey' + (saved.closed ? ' closed' : '') });
    this.keyBadge = h('span', { class: 'mk-badge hidden', title: 'The key is showing only some kinds of place' }, icon('eye'), 'filtered');
    const head = h('div', { class: 'mk-head', title: 'Show or hide the map key' }, icon('scroll'), 'Map key', this.keyBadge, icon('chev_down', 'tog'));
    head.addEventListener('click', () => { key.classList.toggle('closed'); this._saveKey(); });
    const tabs = this.keyTabs = h('div', { class: 'mk-tabs' });
    for (const [k, ic, label] of KEY_TABS) {
      const t = h('div', { class: 'mk-tab' + (k === this.keyTab ? ' active' : ''), 'data-k': k, title: label }, icon(ic), label);
      t.addEventListener('click', () => {
        this.keyTab = k;
        for (const x of tabs.children) x.classList.toggle('active', x.dataset.k === k);
        this._fillKey();
        this._saveKey();
      });
      tabs.appendChild(t);
    }
    this.keyBar = h('div', { class: 'mk-filter hidden' });
    this.keyBody = h('div', { class: 'mk-body scroll' });
    key.appendChild(head); key.appendChild(tabs); key.appendChild(this.keyBar); key.appendChild(this.keyBody);
    // a right-click over the key is a right-click on the map (the marker: set there, or taken away)
    key.addEventListener('contextmenu', (e) => e.preventDefault());
    key.addEventListener('mousedown', (e) => { if (e.button === 2) { e.preventDefault(); this._rightClick(e); } });
    key.addEventListener('mouseleave', () => { this.keyHover = null; });
    this.key = key;
    this._fillKey();
    return key;
  }

  _saveKey() {
    try { localStorage.setItem(KEY_STORE, JSON.stringify({ tab: this.keyTab, closed: this.key.classList.contains('closed') })); } catch (e) { /* private mode */ }
  }

  // the key's entries for the tab chosen, each drawn by the map's own drawing (mapicons.js). A switch (cat, val): a
  // click shows only that kind on the map (more clicks add more), a double-click shows it alone, hovering it makes every
  // such place glow; the number is how many are on your map ("2/5": two of your five shown by the filter). An entry for
  // something that is somewhere (go) centres the map on it.
  _fillKey() {
    if (!this.keyBody) return;
    const b = clear(this.keyBody);
    this.keyRows = [];
    const row = (draw, label, o = {}) => {
      const { cat, val, go, wide, w = 30, hh = 24 } = o;
      const num = h('span', { class: 'mk-n' });
      const el = h('div', { class: 'mk-row' + (wide ? ' wide' : '') + (cat ? ' sw' : '') + (go ? ' go' : '') }, keyCanvas(w, hh, draw), h('span', { class: 'mk-l' }, label), num);
      if (cat) {
        el.dataset.cat = cat; el.dataset.val = String(val);
        el.addEventListener('click', () => { if (!el.classList.contains('none')) this._toggle(cat, val); });
        el.addEventListener('dblclick', () => { if (!el.classList.contains('none')) this._toggle(cat, val, true); });
        el.addEventListener('mouseenter', () => { this.keyHover = { cat, val }; });
        el.addEventListener('mouseleave', () => { this.keyHover = null; });
      } else if (go) {
        el.addEventListener('click', () => { const at = go(); if (at) { this.cx = at[0]; this.cz = at[1]; this.draw(); } });
      } else num.remove();
      this.keyRows.push({ el, num, cat, val, go });
      b.appendChild(el);
    };
    const sub = (t) => b.appendChild(h('div', { class: 'mk-sub' }, t));
    const note = (t) => b.appendChild(h('div', { class: 'mk-note' }, t));
    const ident = (v) => v;
    const pp = () => this.game.player.pos;
    const tab = this.keyTab;
    if (tab === 'towns') {
      for (const [k, label] of TOWN_KINDS) row((g) => drawTown(g, k, 15, 12, { k: 0.84 }), label, { cat: 'town', val: k });
      sub('Marks on a settlement');
      row((g) => { drawTown(g, 'town', 15, 12, { k: 0.55 }); drawWaystone(g, 15, 12, 5.2); }, 'Visited: travel there', { cat: 'mark', val: 'visited', wide: true });
      row((g) => drawTown(g, 'city', 15, 12, { k: 0.66, state: 'hidden' }), "A hidden people's town", { cat: 'mark', val: 'hidden', wide: true });
      row((g) => drawTown(g, 'village', 15, 12, { k: 0.88, state: 'ruined' }), 'Ruined (destroyed)', { cat: 'mark', val: 'ruined' });
      row((g) => drawSelection(g, 15, 12, 9.5, 0), 'Chosen to travel to', { go: () => this.sel && [this.sel.x, this.sel.z] });
      note(this.creative ? "Creative mode: every settlement is on the map. Each one's ring is the colour of its realm (Realms tab)."
        : "Only the settlements you have been to or seen are on your map. Each one's ring is the colour of its realm (Realms tab).");
    } else if (tab === 'places') {
      sub('Sites of the lost age');
      for (const [k, label] of SITE_KINDS) row((g) => drawSite(g, k, 15, 12), label, { cat: 'site', val: k });
      sub('You and your marks');
      row((g) => { g.translate(15, 14); g.scale(0.72, 0.72); drawPlayer(g, 0, 0, 0); }, 'You (the way you face)', { go: () => [pp()[0], pp()[2]], wide: true });
      row((g) => { g.translate(15, 22); g.scale(0.62, 0.62); drawMarkerPin(g, 0, 0, 0.5); }, 'Your marker (right-click)', { go: () => this.game.marker && [this.game.marker.x, this.game.marker.z], wide: true });
      row((g) => { g.translate(15, 22); g.scale(0.78, 0.78); drawPin(g, 0, 0); }, 'A house or lot (its "Map")', { go: () => this.game.mapPin && [this.game.mapPin.x, this.game.mapPin.z], wide: true });
      row((g) => { drawTown(g, 'town', 13, 14, { k: 0.7 }); drawBookmarkTab(g, 21, 7, 0.95); }, 'In your address book (a spot: a stud)', { go: () => { const b = (this.game.bookmarks || [])[0]; return b && [b.x, b.z]; }, wide: true });
      note(this.creative ? 'Creative mode: every site is on the map.' : 'A site is on your map once explorers have found it or you have come upon it.');
    } else if (tab === 'routes') {
      const seg = keySegment(64, 20);
      for (const [mat, label] of ROAD_KINDS) row((g) => strokeRoads(g, [seg], mat, 1.7, ident, ident), label, { cat: 'line', val: mat, wide: true, w: 64, hh: 20 });
      row((g) => drawRivers(g, [{ pts: seg, w: 4.5 }], 1, ident, ident), 'River', { cat: 'line', val: 'river', wide: true, w: 64, hh: 20 });
      row((g) => drawRoute(g, seg, ident, ident, true, 0), 'Your journey', { wide: true, w: 64, hh: 20 });
      row((g) => drawRoute(g, seg, ident, ident, false, 0), 'No way there just now', { wide: true, w: 64, hh: 20 });
      note('Roads show what they are made of (zoom in for the lines and the cobbles); the length is all of it in the land.');
    } else if (tab === 'life') {
      sub('Near you');
      for (const [k, label] of LIFE_KINDS) row((g) => drawDot(g, k, 15, 12), label, { cat: 'life', val: k });
      sub('Explorers away from home');
      for (const [k, label] of EXP_KINDS) row((g) => drawExplorer(g, k, 'exploring', 15, 12, { pulse: 0.5 }), label, { cat: 'exp', val: k });
      sub('What a party is doing');
      for (const [st, , label] of EXP_STATES) row((g) => drawExplorer(g, 'expedition', st, 15, 12, { pulse: 0.5 }), label, { cat: 'state', val: st });
      note('Explorers are always on the map. Hover a party to see who they are and where they are going.');
    } else {
      const civs = ((this.game.mapInfo && this.game.mapInfo.civs) || []).slice().sort((a, c) => String(a.name).localeCompare(String(c.name)));
      if (!civs.length) note('No realm is known to you yet.');
      for (const c of civs) row((g) => drawTown(g, 'town', 15, 12, { k: 0.8, ring: c.color, state: c.fallen ? 'ruined' : null }), c.name + (c.fallen ? ' (fallen)' : ''), { cat: 'realm', val: c.id, wide: true });
      if (civs.length) note("A realm's towns wear its colour; the number is how many of them are on your map. Peoples no one has found are not shown.");
    }
    if (tab !== 'realms' || ((this.game.mapInfo && this.game.mapInfo.civs) || []).length) note('Click to show only that kind (more clicks add more) · double-click: that kind alone.');
    this._keyState();
  }

  // the key brought up to date: each entry's count, whether the filter shows it (on), hides it (off) or there is none
  // on your map (none); the filter's chips; the dot on a tab with a choice in it; the badge on the key's head
  _keyState() {
    if (!this.keyRows) return;
    const cnt = this._counts(), f = this.filter;
    for (const r of this.keyRows) {
      if (r.cat) {
        const [n, shown] = cnt[r.cat].get(r.val) || [0, 0];
        const on = f[r.cat].has(r.val);
        const line = r.cat === 'line';
        const txt = line ? fmtLen(n) : shown > 0 && shown < n ? shown + '/' + n : String(n);
        if (r.num.textContent !== txt) r.num.textContent = txt;
        r.el.classList.toggle('on', on);
        r.el.classList.toggle('none', !on && n <= 0);
        r.el.classList.toggle('off', !on && n > 0 && shown <= 0);
        r.el.title = n <= 0 && !on ? 'None on your map' + (this.creative ? '' : ' yet') : on ? 'Shown by the filter - click to drop it (double-click: only this)' : 'Click to show only this kind (more clicks add more) · double-click: this alone';
      } else if (r.go) {
        const there = !!r.go();
        r.num.textContent = there ? '' : '—';
        r.el.classList.toggle('none', !there);
        r.el.title = there ? 'Click to centre the map on it' : 'Not on the map just now';
      }
    }
    this._fillBar();
  }

  // the filter's chips (each takes its kind away again) and "Show all"
  _fillBar() {
    const f = this.filter, bar = this.keyBar;
    if (!bar) return;
    const chips = [];
    for (const cat of Object.keys(FILTERS)) for (const v of f[cat]) chips.push([cat, v]);
    const key = chips.map((c) => c.join(':')).join(',');
    for (const t of this.keyTabs.children) t.classList.toggle('has', Object.keys(FILTERS).some((c) => FILTERS[c] === t.dataset.k && f[c].size > 0));
    this.keyBadge.classList.toggle('hidden', !chips.length);
    this.key.classList.toggle('filtered', chips.length > 0);
    bar.classList.toggle('hidden', !chips.length);
    if (key === this._barKey) return;
    this._barKey = key;
    clear(bar);
    if (!chips.length) return;
    bar.appendChild(h('span', { class: 'mk-fl' }, icon('eye'), 'Showing only'));
    for (const [cat, v] of chips) {
      const x = h('span', { class: 'mk-chip', title: 'Show the rest too' }, h('span', {}, this._filterLabel(cat, v)), icon('close'));
      x.addEventListener('click', () => this._toggle(cat, v));
      bar.appendChild(x);
    }
    const all = h('button', { class: 'btn small mk-all', title: 'Every kind of place on the map again' }, icon('reset'), 'Show all');
    all.addEventListener('click', () => this._clearFilter());
    bar.appendChild(all);
  }

  _filterLabel(cat, v) {
    const find = (list, i = 1) => (list.find((x) => x[0] === v) || [])[i] || titleCase(String(v));
    if (cat === 'town') return find(TOWN_KINDS);
    if (cat === 'mark') return find(MARKS);
    if (cat === 'site') return find(SITE_KINDS);
    if (cat === 'line') return v === 'river' ? 'River' : find(ROAD_KINDS);
    if (cat === 'life') return find(LIFE_KINDS);
    if (cat === 'exp') return find(EXP_KINDS);
    if (cat === 'state') return find(EXP_STATES, 2);
    const c = ((this.game.mapInfo && this.game.mapInfo.civs) || []).find((x) => x.id === v);
    return c ? c.name : 'A realm';
  }

  // ------------------------------------------------------------------ what is on your map, and what the key lets through
  // the towns on your map: where you have been or what you have seen (and the hidden peoples' that anyone has found) -
  // in creative mode every town there is, the hidden peoples' too
  _mapTowns() {
    const mi = this.game.mapInfo;
    if (!mi) return [];
    if (this.creative) return mi.towns.concat(this._hiddenTowns());
    if (!this._travelKnown) return [];
    return mi.towns.filter((t) => this.discovered.has(t.id) || this.visited.has(t.id));
  }

  // which kinds of thing the key is showing alone just now (markers: towns, sites, people and creatures, explorers; the
  // roads and rivers are filtered on their own - choosing a kind of town leaves the land's roads drawn)
  _eng() {
    const f = this.filter;
    const e = { towns: f.town.size + f.mark.size + f.realm.size > 0, sites: f.site.size > 0, life: f.life.size > 0, exps: f.exp.size + f.state.size > 0, lines: f.line.size > 0 };
    e.markers = e.towns || e.sites || e.life || e.exps;
    return e;
  }

  _marks(t) {
    const m = [];
    if (this.visited.has(t.id)) m.push('visited');
    if (t.hidden) m.push('hidden');
    if (t.destroyed) m.push('ruined');
    return m;
  }

  // a town passes when nothing is chosen in the key, or towns are and it is of a kind, a mark and a realm chosen (each
  // where any is chosen); other kinds of thing likewise
  _passTown(t, e = this._eng()) {
    if (!e.markers) return true;
    if (!e.towns) return false;
    const f = this.filter;
    return (!f.town.size || f.town.has(t.type)) && (!f.mark.size || this._marks(t).some((m) => f.mark.has(m))) && (!f.realm.size || f.realm.has(t.civ));
  }

  _passSite(q, e = this._eng()) { return !e.markers || (e.sites && this.filter.site.has(q.site)); }
  _passLife(kind, e = this._eng()) { return !e.markers || (e.life && this.filter.life.has(kind)); }
  _passLine(kind, e = this._eng()) { return !e.lines || this.filter.line.has(kind); }
  _passExp(d, e = this._eng()) {
    if (!e.markers) return true;
    if (!e.exps) return false;
    const f = this.filter;
    return (!f.exp.size || f.exp.has(d.kind)) && (!f.state.size || f.state.has(d.state));
  }

  // a click in the key: that kind shown (or not); solo - that kind alone
  _toggle(cat, val, solo) {
    const f = this.filter;
    if (solo) { for (const k of Object.keys(f)) f[k].clear(); f[cat].add(val); } else if (f[cat].has(val)) f[cat].delete(val); else f[cat].add(val);
    this._filterChanged();
  }

  _clearFilter() { for (const k of Object.keys(this.filter)) this.filter[k].clear(); this._filterChanged(); }

  // (a place chosen that the filter hides stays chosen, its panel open - only the map and the key change)
  _filterChanged() { this._keyState(); this.draw(); this._infoLine(); }

  // how many of each kind are on your map and how many of them the filter lets through: cat -> Map(val -> [on map, shown])
  // (roads and rivers: metres of them)
  _counts() {
    const e = this._eng();
    const c = Object.fromEntries(Object.keys(FILTERS).map((k) => [k, new Map()]));
    const add = (cat, val, pass, n = 1) => { const r = c[cat].get(val) || [0, 0]; r[0] += n; if (pass) r[1] += n; c[cat].set(val, r); };
    for (const t of this._mapTowns()) {
      const pass = this._passTown(t, e);
      add('town', t.type, pass);
      for (const m of this._marks(t)) add('mark', m, pass);
      if (t.civ !== undefined && t.civ !== null) add('realm', t.civ, pass);
    }
    for (const q of this._sites()) add('site', q.site, this._passSite(q, e));
    for (const x of this.exps.values()) { const pass = this._passExp(x.d, e); add('exp', x.d.kind, pass); add('state', x.d.state, pass); }
    for (const ent of this.game.entities.map.values()) { const k = lifeKind(ent); if (k) add('life', k, this._passLife(k, e)); }
    const ll = this._lineLens();
    if (ll) {
      for (const [mat, len] of ll.roads) add('line', mat, this._passLine(mat, e), len);
      for (const len of ll.rivers) add('line', 'river', this._passLine('river', e), len);
    }
    return c;
  }

  // the lengths of the land's roads and rivers (measured once for each map the server sends)
  _lineLens() {
    const mi = this.game.mapInfo;
    if (!mi) return null;
    if (this._llFor !== mi) {
      this._llFor = mi;
      this._ll = { roads: (mi.roads || []).map((r) => [r.mat, lineLength(r.pts)]), rivers: (mi.rivers || []).map((r) => lineLength(r.pts)) };
    }
    return this._ll;
  }

  // ------------------------------------------------------------------ the address book
  // the places you have bookmarked, newest first: each with its own picture, its name and a line about it; a click is a
  // click on the place itself (centred, its travel panel open), hovering makes it glow, x takes it out. It folds like the
  // key (kept in localStorage); a right-click over it is a right-click on the map.
  _buildBook() {
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem(BOOK_STORE) || '{}') || {}; } catch (e) { saved = {}; }
    const book = h('div', { class: 'mapbook' + (saved.closed ? ' closed' : '') });
    this.bookCount = h('span', { class: 'mb-count', title: 'Places in your address book' }, '0');
    const head = h('div', { class: 'mk-head mb-head', title: 'Show or hide your address book' }, icon('addressbook'), 'Address book', this.bookCount, icon('chev_down', 'tog'));
    head.addEventListener('click', () => {
      book.classList.toggle('closed');
      try { localStorage.setItem(BOOK_STORE, JSON.stringify({ closed: book.classList.contains('closed') })); } catch (e) { /* private mode */ }
    });
    this.bookList = h('div', { class: 'mb-list scroll' });
    book.appendChild(head); book.appendChild(this.bookList);
    book.addEventListener('contextmenu', (e) => e.preventDefault());
    book.addEventListener('mousedown', (e) => { if (e.button === 2) { e.preventDefault(); this._rightClick(e); } });
    book.addEventListener('mouseleave', () => { this.bookHover = null; });
    this.book = book;
    this._fillBook();
    return book;
  }

  // the book changed (here or on the server): listed again, the open panel's toggle brought up to date
  onBookmarks() {
    this._fillBook();
    if (this.sel) this._panel();
    this.draw();
    this._keyState();
  }

  // a bookmark as a place on the map: the live one where the map knows it, else as it was kept
  _bookPlace(b) {
    if (b.kind === 'spot') return { kind: 'spot', id: b.id, name: b.name, x: b.x, z: b.z };
    if (b.kind === 'site') return this.places.find((q) => q.id === b.id) || { kind: 'site', id: b.id, name: b.name, x: b.x, z: b.z, site: b.sub };
    const mi = this.game.mapInfo;
    return (mi && mi.towns.find((t) => t.id === b.id)) || this.places.find((q) => q.kind === 'town' && q.id === b.id)
      || { kind: 'town', id: b.id, name: b.name, x: b.x, z: b.z, type: b.sub, r: 40 };
  }

  // on your map just now (a place kept in creative mode may not be, in survival)
  _bookOnMap(b) {
    if (b.kind === 'spot') return true;
    if (b.kind === 'site') return this._sites().some((q) => q.id === b.id);
    return this._mapTowns().some((t) => t.id === b.id);
  }

  // what a bookmark is, in a line: its kind (a town's realm), how far from you - or that it is not on your map
  _bookLine(b, q) {
    const p = this.game.player.pos;
    const far = fmtLen(Math.hypot(q.x - p[0], q.z - p[2]));
    if (!this._bookOnMap(b)) return 'not on your map yet · ' + far;
    if (b.kind === 'spot') return 'your spot · x ' + Math.round(q.x) + '  z ' + Math.round(q.z) + ' · ' + far;
    if (b.kind === 'site') return ((SITE_KINDS.find((k) => k[0] === (q.site || b.sub)) || [])[1] || 'Site of the lost age') + ' · ' + far;
    const civ = ((this.game.mapInfo && this.game.mapInfo.civs) || []).find((c) => c.id === q.civ);
    const kind = (TOWN_KINDS.find((k) => k[0] === (q.type || b.sub)) || [])[1] || 'Town';
    return [kind, civ ? civ.name : null, this.visited.has(q.id) ? 'visited' : null, far].filter(Boolean).join(' · ');
  }

  // whether you could travel there now (a visited town; in creative mode anywhere)
  _bookCanGo(b, q) { return b.kind === 'spot' ? this.creative : this._bookOnMap(b) && this._canTravel(q); }

  _fillBook() {
    if (!this.bookList) return;
    const list = this.game.bookmarks || [];
    const box = clear(this.bookList);
    this.bookCount.textContent = String(list.length);
    this.bookRows = [];
    if (!list.length) {
      box.appendChild(h('div', { class: 'mb-empty' }, icon('bookmark'),
        h('span', {}, 'No addresses yet. Choose a place on the map and press ', h('b', {}, 'Bookmark'), ' under its name.')));
      return;
    }
    for (const b of list) {
      const q = this._bookPlace(b);
      const sub = h('div', { class: 'mb-sub' }, this._bookLine(b, q));
      const go = h('i', { class: 'ri ri-compass mb-go' + (this._bookCanGo(b, q) ? '' : ' no'), title: 'You can travel there' });
      const x = h('span', { class: 'mb-x', title: 'Take it out of your address book' }, icon('close'));
      const row = h('div', { class: 'mb-row' + (this._bookOnMap(b) ? '' : ' away'), 'data-id': b.id, title: b.name + ' - click for it on the map' },
        this._placeIcon(q), h('div', { class: 'mb-txt' }, h('div', { class: 'mb-name' }, b.name), sub), go, x);
      row.addEventListener('click', () => this._openBook(b));
      row.addEventListener('mouseenter', () => { this.bookHover = b; });
      row.addEventListener('mouseleave', () => { this.bookHover = null; });
      x.addEventListener('click', (e) => { e.stopPropagation(); this.game.link.send({ t: 'map_bookmark', remove: b.id }); row.classList.add('going'); });
      this.bookRows.push({ b, row, sub, go });
      box.appendChild(row);
    }
    this._bookState();
  }

  // the book's rows brought up to date where you are (distances, travel) and with the place chosen (lit)
  _bookState() {
    for (const r of this.bookRows || []) {
      const q = this._bookPlace(r.b);
      const line = this._bookLine(r.b, q);
      if (r.sub.textContent !== line) r.sub.textContent = line;
      r.go.classList.toggle('no', !this._bookCanGo(r.b, q));
      const s = this.sel;
      r.row.classList.toggle('sel', !!s && (s.id === r.b.id || (r.b.kind === 'spot' && s.kind === 'marker' && Math.abs(s.x - r.b.x) < 0.05 && Math.abs(s.z - r.b.z) < 0.05)));
    }
  }

  // a click in the book: as a click on the place itself - the map centred on it, its travel panel open (a spot: your
  // marker set there again, and its panel)
  _openBook(b) {
    const q = this._bookPlace(b);
    this.cx = q.x; this.cz = q.z;
    if (b.kind === 'spot') {
      const mk = this.game.marker;
      if (!mk || Math.abs(mk.x - b.x) > 0.05 || Math.abs(mk.z - b.z) > 0.05) {
        this._markerTouched = true;
        this.game.marker = { x: b.x, z: b.z, y: null };
        this.game.link.send({ t: 'map_marker', x: b.x, z: b.z });
        this._legend();
      }
      this.select(this._markerPlace());
    } else this.select(q);
    this.draw();
  }

  // the bookmark of a place on the map, if it has one (your marker: a spot kept where it is)
  _bmOf(t) {
    const list = this.game.bookmarks || [];
    if ((t.kind || 'town') === 'marker') return list.find((b) => b.kind === 'spot' && Math.abs(b.x - t.x) < 0.05 && Math.abs(b.z - t.z) < 0.05) || null;
    return list.find((b) => b.id === t.id) || null;
  }

  // the travel panel's Bookmark toggle, under the place's name: in your address book or not (a party of explorers moves
  // on - nothing to keep). Your marker is kept as a spot named after the nearest town on your map.
  _bmToggle(t) {
    const kind = t.kind || 'town';
    if (kind === 'exp') return null;
    const bm = this._bmOf(t);
    const btn = h('button', { class: 'btn small bm-toggle' + (bm ? ' on' : ''),
      title: bm ? 'In your address book - click to take it out' : 'Keep this place in your address book (left, above the map key)' },
    icon(bm ? 'check' : 'bookmark'), bm ? 'Bookmarked' : 'Bookmark');
    btn.addEventListener('click', () => {
      const cur = this._bmOf(t);
      if (cur) this.game.link.send({ t: 'map_bookmark', remove: cur.id });
      else if (kind === 'marker') {
        let near = null;
        for (const tw of this._mapTowns()) { const d = Math.hypot(tw.x - t.x, tw.z - t.z); if (d < 700 && (!near || d < near[0])) near = [d, tw]; }
        this.game.link.send({ t: 'map_bookmark', add: 'marker', name: near ? 'Spot near ' + near[1].name : 'Marked spot' });
      } else this.game.link.send({ t: 'map_bookmark', add: t.id });
      btn.disabled = true;                     // (until the server answers: the book and this panel drawn again)
      setTimeout(() => { if (!this.disposed && btn.isConnected) this._panel(); }, 2500);
    });
    return h('div', { class: 'bm-row' }, btn, h('span', { class: 'bm-note' }, bm ? 'in your address book' : 'keep it in your address book'));
  }

  _buildZoom() {
    const z = this.zoomEl = h('div', { class: 'mapzoom' });
    const b = (ic, tip, fn) => { const x = h('button', { class: 'btn round', title: tip }, icon(ic)); x.addEventListener('click', (e) => { e.stopPropagation(); fn(); }); return x; };
    z.appendChild(b('zoom_in', 'Zoom in (wheel)', () => this._zoomBy(1.25)));
    z.appendChild(b('zoom_out', 'Zoom out (wheel)', () => this._zoomBy(0.8)));
    z.appendChild(b('locate', 'Centre on you (double-click)', () => { const p = this.game.player.pos; this.cx = p[0]; this.cz = p[2]; this.draw(); }));
    this.markBtn = b('marker', 'Centre on your marker', () => { const mk = this.game.marker; if (mk) { this.cx = mk.x; this.cz = mk.z; this.draw(); } });
    this.markBtn.classList.toggle('hidden', !this.game.marker);
    z.appendChild(this.markBtn);
    return z;
  }

  _fitZoom() {
    const z = this.zoomEl, s = this.side;
    if (!z || this.disposed) return;
    let aside = false;
    if (!s.classList.contains('hidden')) {
      const zr = z.getBoundingClientRect(), sr = s.getBoundingClientRect();
      aside = sr.height > 0 && sr.bottom + 8 > zr.top;
    }
    z.classList.toggle('aside', aside);
  }

  // (the largest worlds zoom out further: the whole map fits the window)
  _minScale() { return Math.min(0.08, 0.9 * Math.min(this.canvas.clientWidth || 800, this.canvas.clientHeight || 600) / ((this.game.mapInfo && this.game.mapInfo.size) || 4096)); }
  _zoomBy(f) { this.scale = Math.max(this._minScale(), Math.min(8, this.scale * f)); this.draw(); }

  // ------------------------------------------------------------------ data
  async _refreshTravel() {
    try {
      const r = await apiGet('travel');
      if (this.disposed) return;
      this.visited = new Set(r.visited || []);
      this.discovered = new Set(r.discovered || r.visited || []);
      this.here = r.here || null;
      this.places = r.places || [];
      if (r.creative !== undefined) this.creative = !!r.creative;
      if (r.marker !== undefined && !this._markerTouched) this.game.marker = r.marker || null;
      if (Array.isArray(r.bookmarks)) this.game.bookmarks = r.bookmarks;
      const v0 = this._view0;
      if (r.view && v0 && this.cx === v0[0] && this.cz === v0[1] && this.scale === v0[2]) {   // (untouched since it opened)
        this.cx = r.view.cx; this.cz = r.view.cz; this.scale = clamp(r.view.scale, 0.01, 8);
        this._sentView = [r.view.cx, r.view.cz, r.view.scale].join(',');
      }
      this._view0 = null;
      this._legend();
      if (this.sel) this._panel();
    } catch (e) { /* the map works without it */ } finally {
      this._travelKnown = true;
      if (!this.disposed) { this.draw(); this._keyState(); this._fillBook(); this._infoLine(); }
    }
  }

  async _poll() {
    if (this.disposed || this._polling) return;
    this._polling = true;
    try {
      const r = await apiGet('explorers/away');
      if (this.disposed) return;
      const now = performance.now();
      const seen = new Set();
      for (const d of r.list || []) {
        seen.add(d.id);
        const cur = this.exps.get(d.id);
        const at = cur ? this._expPos(cur, now) : d.pos;
        this.exps.set(d.id, { a: at, b: d.pos, t: now, d });
      }
      for (const id of [...this.exps.keys()]) if (!seen.has(id)) this.exps.delete(id);
      this._infoLine();
      this._keyState();                        // (the explorers' counts, and the people about you)
      this._bookState();                       // (how far each address is now)
      // the journey shown in the panel follows the clock (setting off later can mean a night on the road)
      this._polls = (this._polls || 0) + 1;
      if (this._polls % 6 === 0 && this.sel && this.plan && this.plan.dur !== undefined) this._replan(this.sel);
    } catch (e) { /* not now */ } finally { this._polling = false; }
  }

  async _replan(t) {
    try {
      const plan = await apiGet(this._planUrl(t));
      if (this.disposed || this.sel !== t || this._going) return;
      this.plan = plan;
      this._panel();
      this.draw();
    } catch (e) { /* keep the one shown */ }
  }

  _planUrl(t) { return 'travel/plan?to=' + encodeURIComponent(t.id) + (this.creative && this.instant ? '&instant=1' : ''); }

  // the places on the map, each {kind, id (its travel id), name, x, z, ...}
  _markerPlace() {
    const mk = this.game.marker;
    return mk ? { kind: 'marker', id: 'marker', name: 'Your marker', x: mk.x, z: mk.z } : null;
  }

  _expPlace(e) {
    const d = e.d;
    const [x, z] = this._expPos(e, performance.now());
    return { kind: 'exp', id: 'exp:' + d.id, name: (d.leader ? d.leader + "'s " : '') + (KIND_WORD[d.kind] || 'expedition'), x, z, d };
  }

  _hiddenTowns() { return this.creative ? this.places.filter((q) => q.kind === 'town') : []; }
  _sites() { return this.places.filter((q) => q.kind === 'site'); }
  _canTravel(t) { return this.creative || ((t.kind || 'town') === 'town' && this.visited.has(t.id)); }

  _expPos(e, now) {
    const k = clamp((now - e.t) / POLL_MS);
    return [e.a[0] + (e.b[0] - e.a[0]) * k, e.a[1] + (e.b[1] - e.a[1]) * k];
  }

  // ------------------------------------------------------------------ input
  _bind() {
    let drag = null;
    this.canvas.addEventListener('mousedown', (e) => {
      if (e.button === 2) { e.preventDefault(); this._rightClick(e); return; }        // the marker: set, or take away
      if (e.button !== 0) return;
      drag = [e.clientX, e.clientY, this.cx, this.cz, false]; this.canvas.style.cursor = 'grabbing';
    });
    this.canvas.addEventListener('contextmenu', (e) => e.preventDefault());
    this._onUp = (e) => {
      if (drag && !drag[4] && e.target === this.canvas) this._click(e);
      drag = null; this.canvas.style.cursor = 'grab';
    };
    this._onMove = (e) => {
      if (drag) {
        if (Math.hypot(e.clientX - drag[0], e.clientY - drag[1]) > 4) drag[4] = true;
        if (drag[4]) { this.cx = drag[2] - (e.clientX - drag[0]) / this.scale; this.cz = drag[3] - (e.clientY - drag[1]) / this.scale; this.draw(); }
      }
      const r = this.canvas.getBoundingClientRect();
      if (e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom) {
        const sx = e.clientX - r.left, sy = e.clientY - r.top;
        this.mouse = [sx, sy];
        this.hover = [this.cx + (sx - r.width / 2) / this.scale, this.cz + (sy - r.height / 2) / this.scale];
        this._hoverExp(sx, sy);
        this._infoLine();
      } else { this.mouse = null; this._hoverExp(-1e9, -1e9); }
    };
    window.addEventListener('mouseup', this._onUp);
    window.addEventListener('mousemove', this._onMove);
    this.canvas.addEventListener('wheel', (e) => { e.preventDefault(); this._zoomBy(e.deltaY < 0 ? 1.25 : 0.8); }, { passive: false });
    this.canvas.addEventListener('dblclick', () => { const p = this.game.player.pos; this.cx = p[0]; this.cz = p[2]; this.draw(); });
  }

  _townAt(sx, sy) {
    const w = this.canvas.clientWidth, hh = this.canvas.clientHeight;
    const e = this._eng();
    let best = null;
    for (const t of this._mapTowns()) {
      if (!this._passTown(t, e)) continue;
      const x = w / 2 + (t.x - this.cx) * this.scale, y = hh / 2 + (t.z - this.cz) * this.scale;
      const d = Math.hypot(x - sx, y - sy);
      if (d < Math.max(t.r * this.scale, 14) && (!best || d < best[0])) best = [d, t];
    }
    return best ? best[1] : null;
  }

  // what is under the mouse: a party of explorers, the marker, a site of the lost age, else a town
  _placeAt(sx, sy) {
    const w = this.canvas.clientWidth, hh = this.canvas.clientHeight;
    const px = (x) => w / 2 + (x - this.cx) * this.scale, py = (z) => hh / 2 + (z - this.cz) * this.scale;
    const now = performance.now();
    const eng = this._eng();
    let best = null;
    for (const e of this.exps.values()) {
      if (!this._passExp(e.d, eng)) continue;
      const [x, z] = this._expPos(e, now);
      const d = Math.hypot(px(x) - sx, py(z) - sy);
      if (d < 11 && (!best || d < best[0])) best = [d, e];
    }
    if (best) return this._expPlace(best[1]);
    const mk = this._markerPlace();
    if (mk && Math.hypot(px(mk.x) - sx, py(mk.z) - 11 - sy) < 13) return mk;          // (the star on its pin)
    for (const q of this._sites()) {
      if (!this._passSite(q, eng)) continue;
      const d = Math.hypot(px(q.x) - sx, py(q.z) - sy);
      if (d < 11 && (!best || d < best[0])) best = [d, q];
    }
    if (best) return best[1];
    return this._townAt(sx, sy);
  }

  _click(e) {
    const r = this.canvas.getBoundingClientRect();
    const t = this._placeAt(e.clientX - r.left, e.clientY - r.top);
    if (t) this.select(t); else this.select(null);
  }

  // a right-click: your marker there - or, with one set already, gone (wherever you click)
  _rightClick(e) {
    const r = this.canvas.getBoundingClientRect();
    const sx = e.clientX - r.left, sy = e.clientY - r.top;
    const size = (this.game.mapInfo && this.game.mapInfo.size) || 4096;
    this._markerTouched = true;
    if (this.game.marker) {
      this.game.marker = null;
      this.game.link.send({ t: 'map_marker', clear: true });
      this.game.ui.notify('system', 'Marker removed.');
    } else {
      const x = clamp(this.cx + (sx - r.width / 2) / this.scale, 0.5, size - 0.5), z = clamp(this.cz + (sy - r.height / 2) / this.scale, 0.5, size - 0.5);
      this.game.marker = { x: Math.round(x * 10) / 10, z: Math.round(z * 10) / 10, y: null };
      this.game.link.send({ t: 'map_marker', x: this.game.marker.x, z: this.game.marker.z });
      this.game.ui.notify('system', 'Marker set: it shows in the world as a beacon, and on your compass. Right-click the map again to remove it.');
    }
    this.onMarker();
  }

  _hoverExp(sx, sy) {
    let best = null;
    const now = performance.now();
    const w = this.canvas.clientWidth, hh = this.canvas.clientHeight;
    const eng = this._eng();
    for (const e of this.exps.values()) {
      if (!this._passExp(e.d, eng)) continue;
      const [x, z] = this._expPos(e, now);
      const px = w / 2 + (x - this.cx) * this.scale, py = hh / 2 + (z - this.cz) * this.scale;
      const d = Math.hypot(px - sx, py - sy);
      if (d < 11 && (!best || d < best[0])) best = [d, e];
    }
    const id = best ? best[1].d.id : null;
    if (id !== (this.hoverExp && this.hoverExp.d.id)) {
      this.hoverExp = best ? best[1] : null;
      this._tip();
    }
    if (this.hoverExp && this.mouse) {
      const tw = this.tip.offsetWidth || 240;
      this.tip.style.left = Math.min(w - tw - 6, this.mouse[0] + 16) + 'px';
      this.tip.style.top = Math.min(hh - (this.tip.offsetHeight || 80) - 6, this.mouse[1] + 14) + 'px';
    }
  }

  _tip() {
    const e = this.hoverExp;
    if (!e) { this.tip.classList.add('hidden'); return; }
    const d = e.d;
    const who = d.leader ? d.leader + "'s " + (KIND_WORD[d.kind] || 'expedition') : titleCase(KIND_WORD[d.kind] || 'expedition');
    const doing = (STATE_WORD[d.state] || titleCase(d.state)) + ' ' + (d.to || 'the unknown');
    const out = d.days >= 0.05 ? (d.days < 1 ? Math.round(d.days * 24) + ' h out' : d.days.toFixed(1) + ' days out') : 'just set off';
    clear(this.tip).appendChild(h('div', {},
      h('div', { class: 'en' }, icon('compass'), who),
      h('div', { class: 'em' }, 'from ' + (d.town || 'a town') + ' · ' + d.size + (d.size === 1 ? ' person' : ' people') + ' · ' + out +
        (d.active ? ' · near you' : '')),
      h('div', { style: { marginTop: '4px', color: EXP_COL[d.state] || '#ddd' } }, doing),
      d.members && d.members.length > 1 ? h('div', { class: 'em', style: { marginTop: '3px' } }, d.members.join(', ')) : null,
      d.found ? h('div', { class: 'em', style: { marginTop: '3px' } }, d.found + (d.found === 1 ? ' find' : ' finds') + ' so far') : null,
      this.creative ? h('div', { class: 'em', style: { marginTop: '3px', color: '#d2ffb4' } }, 'click to travel to them') : null));
    this.tip.classList.remove('hidden');
  }

  _infoLine() {
    const bits = [];
    const towns = this._mapTowns(), e = this._eng();
    if (this.hover) {
      const [x, z] = this.hover;
      let best = null;
      for (const t of towns) {
        if (!this._passTown(t, e)) continue;
        const d = Math.hypot(t.x - x, t.z - z);
        if (d < Math.max(t.r, 12 / this.scale) && (!best || d < best[0])) best = [d, t];
      }
      bits.push(['target', `x ${Math.round(x)}  z ${Math.round(z)}` + (best ? `  —  ${best[1].name}: ${titleCase(best[1].type)}, ${titleCase(best[1].culture)}${best[1].destroyed ? ' (ruined)' : ''}, ${best[1].asleep != null ? `about ${best[1].asleep} people` : `population ${best[1].pop}`}${this.visited.has(best[1].id) ? ', visited' : ''}` : '')]);
    }
    const n = this.exps.size;
    bits.push(['compass', n ? `${n} part${n === 1 ? 'y' : 'ies'} of explorers away from home` : 'no explorers out just now']);
    const nv = towns.filter((t) => this.visited.has(t.id)).length;
    bits.push(['crest', this.creative ? `${towns.length} towns, ${nv} visited` : `${towns.length} town${towns.length === 1 ? '' : 's'} on your map, ${nv} visited`]);
    if (e.markers || e.lines) {
      const sh = this.shown;
      bits.push(['eye', sh ? `the key shows ${sh.towns + sh.sites + sh.exps} of ${sh.of} places` : 'the key is showing only some kinds']);
    }
    const mk = this.game.marker, pp = this.game.player.pos;
    if (mk) bits.push(['marker', `your marker ${Math.round(Math.hypot(mk.x - pp[0], mk.z - pp[2])).toLocaleString()} m away`]);
    if (this.creative) bits.push(['creative', 'creative: every place is open to you']);
    const b = clear(this.info);
    bits.forEach(([ic, text], i) => {
      if (i) b.appendChild(h('span', { class: 'dim' }, '·'));
      b.appendChild(icon(ic));
      b.appendChild(h('span', {}, text));
    });
  }

  // ------------------------------------------------------------------ the travel panel
  async select(t) {
    this.sel = t;
    this.plan = null;
    this._keyState();                        // ("chosen to travel to" in the key: somewhere to centre on, or not)
    this._bookState();                       // (its row in the address book lit)
    if (!t) { this.side.classList.add('hidden'); this.draw(); return; }
    this._panel();
    this.draw();
    await this._travelReady;                 // (the towns you have visited, asked for when the map opened)
    if (this.disposed || this.sel !== t) return;
    this._panel();
    if (this._canTravel(t) && t.id !== this.here) {
      try {
        const plan = await apiGet(this._planUrl(t));
        if (this.disposed || this.sel !== t) return;
        this.plan = plan;
      } catch (e) {
        if (this.sel === t) this.plan = { ok: false, reason: 'The way there could not be worked out just now.' };
      }
      this._panel();
      this.draw();
    }
  }

  onRefused(m) {
    this._going = false;
    if (this.sel && m.to === this.sel.id) { this.plan = Object.assign({}, this.plan || {}, { ok: false, reason: m.reason }); this._panel(); }
  }

  // the panel's heading for each kind of place
  _heading(t) {
    const kind = t.kind || 'town';
    if (kind === 'site') return ['Site of the lost age', (SITE_KINDS.find((s) => s[0] === t.site) || [0, titleCase(t.site || '')])[1], t.builder ? 'built by ' + t.builder : null];
    if (kind === 'exp') {
      const d = t.d || {};
      return [titleCase(KIND_WORD[d.kind] || 'expedition') + ' from ' + (d.town || 'a town'), d.size + (d.size === 1 ? ' person' : ' people'),
        (STATE_WORD[d.state] || titleCase(d.state || '')) + ' ' + (d.to || 'the unknown')];
    }
    if (kind === 'marker') return ['Your marker', `x ${Math.round(t.x)}  z ${Math.round(t.z)}`];
    const civ = ((this.game.mapInfo && this.game.mapInfo.civs) || []).find((c) => c.id === t.civ);
    return [titleCase(t.type), titleCase(t.culture), civ ? civ.name : null, t.destroyed ? 'ruined' : null, t.hidden ? 'hidden from every map' : null];
  }

  // the place's own picture beside its name in the panel
  _placeIcon(t) {
    const kind = t.kind || 'town';
    const civ = ((this.game.mapInfo && this.game.mapInfo.civs) || []).find((c) => c.id === t.civ);
    return keyCanvas(30, 30, (g) => {
      if (kind === 'site') drawSite(g, t.site, 15, 15);
      else if (kind === 'exp') drawExplorer(g, (t.d || {}).kind, (t.d || {}).state, 15, 15, { pulse: 0.5 });
      else if (kind === 'marker') { g.translate(15, 27); g.scale(0.7, 0.7); drawMarkerPin(g, 0, 0, 0.5); }
      else if (kind === 'spot') drawSpot(g, 13, 18);
      else drawTown(g, t.type, 15, 15, { k: 1, ring: civ && civ.color, state: t.destroyed ? 'ruined' : t.hidden ? 'hidden' : null });
    });
  }

  _panel() {
    const t = this.sel, pl = this.plan, s = this.side;
    clear(s);
    if (!t) { s.classList.add('hidden'); return; }
    s.classList.remove('hidden');
    const kind = t.kind || 'town';
    s.appendChild(h('span', { class: 'tx', title: 'Close', onclick: () => this.select(null) }, icon('close')));
    s.appendChild(h('div', { class: 'tname' }, this._placeIcon(t), h('span', {}, t.name)));
    s.appendChild(h('div', { class: 'tkind' }, this._heading(t).filter(Boolean).join(' · ')));
    if (kind === 'exp' && t.d && t.d.members && t.d.members.length > 1) s.appendChild(h('div', { class: 'lore' }, t.d.members.join(', ')));
    const bmt = this._bmToggle(t);
    if (bmt) s.appendChild(bmt);
    if (this.creative) s.appendChild(h('div', { class: 'crt' }, icon('creative'), 'CREATIVE — every place on the map is open to you'));
    const p = this.game.player.pos;
    const crow = Math.round(Math.hypot(t.x - p[0], t.z - p[2]));
    if (kind === 'town' && t.id === this.here) { s.appendChild(h('div', { class: 'note' }, 'You are here.')); return; }
    if (!this._travelKnown) { s.appendChild(h('div', { class: 'note' }, 'Looking at your map...')); return; }
    if (!this._canTravel(t)) {
      const why = kind === 'town' ? `You haven't been to ${t.name} yet. You can travel only to towns you have visited — walk there once and it is marked on your map.`
        : kind === 'marker' ? 'Fast travel goes only to towns you have visited (in creative mode, F4, anywhere). A right-click on the map takes the marker away.'
          : 'Fast travel goes only to towns you have visited (in creative mode, F4, anywhere on the map).';
      s.appendChild(h('div', { class: 'note' }, why));
      s.appendChild(h('table', {}, h('tr', {}, h('td', { class: 'k' }, 'Distance'), h('td', {}, `${crow.toLocaleString()} blocks as the crow flies`))));
      return;
    }
    if (this.creative) {
      const cb = h('input', { type: 'checkbox', class: 'instant' });
      cb.checked = this.instant;
      cb.addEventListener('change', () => { this.instant = cb.checked; this.plan = null; this._panel(); this._replan(t); });
      s.appendChild(h('label', { class: 'now', title: 'Skip the journey: you are there at once and no time passes' }, cb, 'Arrive at once', h('small', {}, '— no time passes')));
    }
    if (!pl) { s.appendChild(h('div', { class: 'note' }, 'Working out the way...')); return; }
    const rows = [];
    const row = (k, v) => { if (v) rows.push(h('tr', {}, h('td', { class: 'k' }, k), h('td', {}, v))); };
    if (pl.dist !== undefined) {
      row('Distance', `${(pl.dist || 0).toLocaleString()} blocks ${pl.boat ? `(${pl.boat.toLocaleString()} of them by boat)` : 'by road and track'} — ${(pl.straight || crow).toLocaleString()} as the crow flies`);
      row('Journey', pl.instant ? 'at once — no time passes on the way' : `${pl.label}, ${pl.pace === 'riding' ? 'riding' + (pl.mount ? ' ' + pl.mount : '') : 'on foot'}` +
        (pl.nights ? `, ${pl.nights === 1 ? 'one night' : pl.nights + ' nights'} camping` : '') + (pl.rests ? `, ${pl.rests} rest${pl.rests === 1 ? '' : 's'}` : ''));
      row('Set off', pl.depart);
      if (!pl.instant) row('Arrive', pl.arrive);
      row('Arrive at', pl.arrival + (kind === 'exp' && !pl.instant ? ' — wherever they have got to by then' : ''));
      const come = [...(pl.party || []), ...(pl.pets || [])];
      row('With you', (come.length ? come.join(', ') : 'nobody') + (pl.chain ? ` — and ${pl.chain} on your chain` : ''));
      if (pl.stays && pl.stays.length) row('Staying', pl.stays.join(', ') + ' (told to wait)');
      const sup = pl.supplies || {}, fc = pl.forecast || {};
      const feel = [];
      if (fc.hunger !== undefined) {
        feel.push(fc.hunger > 0.6 ? 'hungry' : fc.hunger > 0.35 ? 'peckish' : 'fed');
        feel.push(fc.thirst > 0.6 ? 'thirsty' : fc.thirst > 0.35 ? 'a little thirsty' : 'not thirsty');
        feel.push(fc.energy < 0.25 ? 'worn out' : fc.energy < 0.55 ? 'tired' : 'rested');
      }
      if (!pl.creative) {
        row('Your pack', `${sup.meals || 0} meal${sup.meals === 1 ? '' : 's'}, ${sup.drinks || 0} drink${sup.drinks === 1 ? '' : 's'}` +
          (fc.ate || fc.drank ? ` — you'll use ${fc.ate || 0} meal${fc.ate === 1 ? '' : 's'} and ${fc.drank || 0} drink${fc.drank === 1 ? '' : 's'}` : '') +
          (fc.shared ? `, your companions ${fc.shared} more` : ''));
        if (feel.length) row('On arrival', feel.join(', '));
      } else if (!pl.instant) row('On the way', 'the world lives through the hours you spend on the road');
    }
    s.appendChild(h('table', {}, ...rows));
    if (!pl.ok) s.appendChild(h('div', { class: 'why' }, icon('warn'), h('span', {}, pl.reason || "You can't travel there now.")));
    const what = kind === 'marker' ? 'your marker' : kind === 'exp' ? 'them' : t.name;
    const go = h('button', { class: 'btn primary go', disabled: !pl.ok }, icon('compass'), pl.ok ? `Travel to ${what}` : 'Travel');
    go.addEventListener('click', () => {
      if (!pl.ok) return;
      go.disabled = true;
      go.textContent = 'Setting off...';
      this._going = true;
      setTimeout(() => { this._going = false; }, 4000);
      this.game.link.send({ t: 'travel', to: t.id, instant: this.creative && this.instant ? true : undefined });
    });
    s.appendChild(go);
  }

  // ------------------------------------------------------------------ drawing
  _loop() {
    const step = () => {
      if (this.disposed) return;
      this.drawFx();
      this._raf = requestAnimationFrame(step);
    };
    this._raf = requestAnimationFrame(step);
  }

  // a canvas sized to its box at the screen's pixel ratio (crisp pictures and words); drawing is in css pixels
  _fit(c, w, hh) {
    const pr = Math.min(2, window.devicePixelRatio || 1);
    const W = Math.round(w * pr), H = Math.round(hh * pr);
    if (c.width !== W || c.height !== H) { c.width = W; c.height = H; }
    const g = c.getContext('2d');
    g.setTransform(pr, 0, 0, pr, 0, 0);
    return g;
  }

  draw() {
    const c = this.canvas;
    const w = c.clientWidth, hh = c.clientHeight;
    if (!w || !hh) return;
    const g = this._fit(c, w, hh);
    g.imageSmoothingEnabled = false;
    g.fillStyle = '#0b0d0c'; g.fillRect(0, 0, w, hh);
    const mi = this.game.mapInfo;
    const size = mi ? mi.size : 4096;
    const toX = (x) => w / 2 + (x - this.cx) * this.scale, toY = (z) => hh / 2 + (z - this.cz) * this.scale;
    if (this.img.complete && this.img.naturalWidth) g.drawImage(this.img, toX(0), toY(0), size * this.scale, size * this.scale);
    // loaded chunks drawn at block resolution when zoomed in
    if (this.scale >= 1.5) {
      const world = this.game.world, reg = this.game.reg, avg = this.game.tex.avg, idx = this.game.tex.index;
      for (const ch of world.chunks.values()) {
        if (!ch.ids) continue;
        for (let lx = 0; lx < 16; lx++) for (let lz = 0; lz < 16; lz++) {
          const y = Math.max(0, ch.height[(lz << 4) | lx] - 1);
          const id = ch.ids[((lx << 4) | lz) * 128 + y];
          if (!id) continue;
          const b = reg.blocks[id];
          const tn = b.tex.top || b.tex.all || b.tex.side;
          const col = avg[idx.get(tn) || 0];
          const shade = 0.75 + (y % 8) * 0.03;
          g.fillStyle = `rgb(${col[0] * shade | 0},${col[1] * shade | 0},${col[2] * shade | 0})`;
          g.fillRect(toX(ch.cx * 16 + lx), toY(ch.cz * 16 + lz), Math.ceil(this.scale), Math.ceil(this.scale));
        }
      }
    }
    g.imageSmoothingEnabled = true;
    drawGrid(g, w, hh, this.cx, this.cz, this.scale, size);
    const eng = this._eng(), f = this.filter;
    const shown = { towns: 0, sites: 0, exps: 0, of: 0 };
    if (mi) {
      drawRivers(g, eng.lines && !f.line.has('river') ? [] : mi.rivers, this.scale, toX, toY);
      drawRoads(g, eng.lines ? mi.roads.filter((r) => f.line.has(r.mat)) : mi.roads, this.scale, toX, toY);
      // the journey to the chosen place
      const route = this.plan && this.plan.route;
      if (route && route.length > 1) drawRoute(g, route, toX, toY, this.plan.ok, 0);
      const civ = {};
      for (const cv of mi.civs || []) civ[cv.id] = cv;
      const k = zoomK(this.scale);
      // the towns on your map (creative mode: every one, the hidden peoples' too) that the key's filter lets through
      const all = this._mapTowns();
      const towns = all.filter((t) => this._passTown(t, eng));
      const marked = new Set((this.game.bookmarks || []).map((b) => b.id));      // (in your address book: a ribbon)
      shown.towns = towns.length; shown.of += all.length;
      // the land each town holds: a soft disc in its realm's colour (once it is big enough to see)
      for (const t of towns) {
        const x = toX(t.x), y = toY(t.z), R = t.r * this.scale;
        if (R < 10 || x < -R || y < -R || x > w + R || y > hh + R) continue;
        g.globalAlpha = 0.13; g.fillStyle = t.destroyed ? '#777' : t.hidden ? '#56d6e8' : (civ[t.civ] && civ[t.civ].color) || '#e0c07a';
        g.beginPath(); g.arc(x, y, R, 0, Math.PI * 2); g.fill();
        g.globalAlpha = 0.45; g.strokeStyle = g.fillStyle; g.lineWidth = 1; g.setLineDash([5, 4]); g.stroke(); g.setLineDash([]);
        g.globalAlpha = 1;
      }
      for (const t of towns) {
        const x = toX(t.x), y = toY(t.z);
        if (x < -50 || y < -50 || x > w + 50 || y > hh + 50) continue;
        const R = townRadius(t.type) * k;
        const tab = () => { if (marked.has(t.id)) drawBookmarkTab(g, x + R * 0.8, y - R * 0.9, Math.max(0.75, k)); };
        if (t.hidden) {
          // creative mode: a hidden people's town nobody has found - teal, the name in italics
          drawTown(g, t.type, x, y, { k, state: 'hidden' });
          tab();
          drawLabel(g, t.name, x, y - R - 8, { font: 'italic 12px Georgia, serif', color: '#a8eef7' });
          drawLabel(g, 'hidden', x, y + R + 15, { font: '10px Consolas, monospace', color: '#7fd8e4' });
          continue;
        }
        const vis = this.visited.has(t.id);
        if (vis) drawWaystone(g, x, y, R);
        drawTown(g, t.type, x, y, { k, ring: (civ[t.civ] && civ[t.civ].color) || '#e0c07a', state: t.destroyed ? 'ruined' : null });
        tab();
        if (this.scale > 0.22 || ['city', 'metropolis'].includes(t.type) || vis) {
          drawLabel(g, t.name, x, y - R - (vis ? 9 : 6), { font: (vis ? 'bold ' : '') + '12px Georgia, serif', color: t.destroyed ? '#b9b2a4' : vis ? '#ffe2a8' : '#f4ead4' });
        }
        if (t.id === this.here) drawLabel(g, 'you are here', x, y + R + 15, { font: 'bold 10px Consolas, monospace', color: '#d2ffb4' });
      }
      // the sites of the lost age on your map - every one of them in creative mode - as brass plaques
      const sites = this._sites();
      shown.of += sites.length;
      for (const q of sites) {
        if (!this._passSite(q, eng)) continue;
        shown.sites++;
        const x = toX(q.x), y = toY(q.z);
        if (x < -30 || y < -30 || x > w + 30 || y > hh + 30) continue;
        const on = !!(this.sel && this.sel.id === q.id);
        drawSite(g, q.site, x, y, on);
        if (marked.has(q.id)) drawBookmarkTab(g, x + 8.5, y - 9.5);
        if (this.scale > 0.3 || on) drawLabel(g, q.name, x, y - 15, { font: 'italic 11px Georgia, serif', color: on ? '#fff2d6' : '#e8d3a2' });
      }
    }
    // the spots kept in your address book: a brass stud, its ribbon, its name close up
    for (const b of this.game.bookmarks || []) {
      if (b.kind !== 'spot') continue;
      const x = toX(b.x), y = toY(b.z);
      if (x < -30 || y < -30 || x > w + 30 || y > hh + 30) continue;
      drawSpot(g, x, y);
      if (this.scale > 0.3) drawLabel(g, b.name, x, y + 16, { font: 'italic 11px Georgia, serif', color: '#ffd0e0' });
    }
    for (const x of this.exps.values()) { shown.of++; if (this._passExp(x.d, eng)) shown.exps++; }
    this.shown = shown;
    // a house or a lot shown from its window ("Map"), and the people and animals near you, and you
    const pin = this.game.mapPin;
    if (pin) { drawPin(g, toX(pin.x), toY(pin.z)); if (pin.label) drawLabel(g, pin.label, toX(pin.x), toY(pin.z) - 24, { font: 'bold 11px Georgia, serif', color: '#ffd0c8' }); }
    for (const e of this.game.entities.map.values()) {
      const kind = lifeKind(e);
      if (kind && this._passLife(kind, eng)) drawDot(g, kind, toX(e.pos[0]), toY(e.pos[2]));
    }
    const p = this.game.player;
    drawPlayer(g, toX(p.pos[0]), toY(p.pos[2]), p.yaw, ((this.game.settings.controls.fov || 90) * Math.PI) / 180);
    drawCompassRose(g, 44, 46, 22);
    drawScaleBar(g, w / 2, hh - 16, this.scale);
    this._keepView(false);
  }

  // your marker on the map: a brass compass-star on a pin, an ember ring breathing round the spot
  _drawMarker(g, toX, toY, now) {
    const mk = this.game.marker;
    if (!mk) return;
    const x = toX(mk.x), y = toY(mk.z);
    const w = this.canvas.clientWidth, hh = this.canvas.clientHeight;
    if (x < -40 || y < -40 || x > w + 40 || y > hh + 40) return;
    const pulse = 0.5 + 0.5 * Math.sin(now / 420);
    drawMarkerPin(g, x, y, pulse);
    if (this.scale > 0.15 || (this.sel && this.sel.kind === 'marker')) drawLabel(g, 'Marker', x, y - 27, { font: '11px Georgia, serif', color: '#ffe2a8' });
  }

  // the key's preview: the places (or roads, or rivers) of the kind under the mouse glow on the map
  _drawKeyHover(g, toX, toY, now) {
    const { cat, val } = this.keyHover;
    const pulse = 0.5 + 0.5 * Math.sin(now / 260);
    const w = this.canvas.clientWidth, hh = this.canvas.clientHeight;
    const at = (x, z, r) => { const px = toX(x), py = toY(z); if (px > -40 && py > -40 && px < w + 40 && py < hh + 40) drawHalo(g, px, py, r, pulse); };
    const mi = this.game.mapInfo;
    if (cat === 'line') {
      if (!mi) return;
      const lines = val === 'river' ? (mi.rivers || []).map((r) => r.pts) : (mi.roads || []).filter((r) => r.mat === val).map((r) => r.pts);
      drawLineGlow(g, lines, toX, toY, Math.min(12, Math.max(3, (val === 'river' ? 4 : 2.5) * this.scale)), pulse);
      return;
    }
    if (cat === 'town' || cat === 'mark' || cat === 'realm') {
      const k = zoomK(this.scale);
      for (const t of this._mapTowns()) {
        if (cat === 'town' ? t.type === val : cat === 'mark' ? this._marks(t).includes(val) : t.civ === val) at(t.x, t.z, townRadius(t.type) * k);
      }
    } else if (cat === 'site') {
      for (const q of this._sites()) if (q.site === val) at(q.x, q.z, 11);
    } else if (cat === 'exp' || cat === 'state') {
      for (const e of this.exps.values()) {
        if ((cat === 'exp' ? e.d.kind : e.d.state) !== val) continue;
        const [x, z] = this._expPos(e, now);
        at(x, z, 9);
      }
    } else if (cat === 'life') {
      for (const e of this.game.entities.map.values()) if (lifeKind(e) === val) at(e.pos[0], e.pos[2], 4);
    }
  }

  // the live layer, every frame: the ring round what is chosen, your marker, explorers away from home
  drawFx() {
    const c = this.fx, base = this.canvas;
    const w = base.clientWidth, hh = base.clientHeight;
    if (!w || !hh) return;
    if (c.style.width !== w + 'px' || c.style.height !== hh + 'px') { c.style.width = w + 'px'; c.style.height = hh + 'px'; }
    const g = this._fit(c, w, hh);
    g.clearRect(0, 0, w, hh);
    const now = performance.now();
    const toX = (x) => w / 2 + (x - this.cx) * this.scale, toY = (z) => hh / 2 + (z - this.cz) * this.scale;
    if (!!this.game.creative !== this._gameCreative) {     // (F4 with the map open: everything comes - or goes)
      this._gameCreative = this.creative = !!this.game.creative;
      this._legend();
      this._fillKey();
      this._travelReady = this._refreshTravel();
      if (this.sel) this.select(this.sel);
    }
    // the key's entry under the mouse: every place of that kind on your map glows (shown by the filter or not)
    if (this.keyHover) this._drawKeyHover(g, toX, toY, now);
    // the address book's entry under the mouse: that place glows
    if (this.bookHover) {
      const q = this._bookPlace(this.bookHover);
      const r = q.kind === 'spot' ? 6 : q.kind === 'site' ? 11 : townRadius(q.type) * zoomK(this.scale);
      drawHalo(g, toX(q.x), toY(q.z), r, 0.5 + 0.5 * Math.sin(now / 260));
    }
    // the place chosen for the travel panel: a turning ring
    const s = this.sel;
    if (s && s.kind !== 'exp') {
      const k = zoomK(this.scale);
      const r = s.kind === 'marker' ? 16 : s.kind === 'site' ? 15 : townRadius(s.type) * k + 8;
      drawSelection(g, toX(s.x), toY(s.z) - (s.kind === 'marker' ? 9 : 0), r, now / 1000);
    }
    this._drawMarker(g, toX, toY, now);
    if (!this.exps.size) return;
    const pulse = 0.5 + 0.5 * Math.sin(now / 300);
    const eng = this._eng();
    // the party chosen for the travel panel
    const se = s && s.kind === 'exp' ? this.exps.get(s.d.id) : null;
    if (se) {
      const [x, z] = this._expPos(se, now);
      drawSelection(g, toX(x), toY(z), 15, now / 1000);
    }
    // the hovered party's way ahead
    const hv = this.hoverExp;
    if (hv && hv.d.goal) {
      const [x, z] = this._expPos(hv, now);
      g.setLineDash([4, 4]); g.strokeStyle = 'rgba(255,255,255,0.55)'; g.lineWidth = 1.5;
      g.beginPath(); g.moveTo(toX(x), toY(z)); g.lineTo(toX(hv.d.goal[0]), toY(hv.d.goal[1])); g.stroke(); g.setLineDash([]);
      g.strokeStyle = EXP_COL[hv.d.state] || '#fff'; g.beginPath(); g.arc(toX(hv.d.goal[0]), toY(hv.d.goal[1]), 5, 0, Math.PI * 2); g.stroke();
    }
    for (const e of this.exps.values()) {
      const d = e.d;
      if (!this._passExp(d, eng)) continue;
      const [x, z] = this._expPos(e, now);
      const px = toX(x), py = toY(z);
      if (px < -30 || py < -30 || px > w + 30 || py > hh + 30) continue;
      const hot = !!(hv && hv.d.id === d.id);
      drawExplorer(g, d.kind, d.state, px, py, { pulse, hot, dir: d.dir });
      if (this.scale > 0.3 || hot) {
        const label = (d.leader || '?').split(' ')[0] + (d.size > 1 ? ' +' + (d.size - 1) : '');
        drawLabel(g, label, px + 11, py + 4, { font: '11px Consolas, monospace', align: 'left', color: hot ? '#ffffff' : '#e8dcc0', halo: 3 });
      }
    }
  }
}
