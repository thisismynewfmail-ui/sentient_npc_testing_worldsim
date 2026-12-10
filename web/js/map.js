// World map: the server's terrain map image, towns, roads and rivers, with pan, zoom, markers and a detailed view of
// loaded chunks near you. Towns you have been to are marked: click one for the travel panel (distance, how long the
// journey takes, when you arrive, who comes along) and travel there (sentient/sim/travel.py). While the map is open,
// every party of explorers away from home is shown live (GET /api/explorers/away, polled every POLL_MS).
// The sites of the lost age that have been found are drawn too. In creative mode (F4) everything is: every town (the
// hidden peoples' as well) and every site - and every place on the map is a destination: a town, a site, a party of
// explorers, your marker ("arrive at once" skips the journey's time). A right-click sets your marker (beacon.js shows
// it in the world); a right-click again takes it away. The map keeps its view (zoom and centre) - in memory while you
// play and with the player on the server across saves (map_view).
import { h, panel, clear, titleCase, clamp } from './util.js';
import { apiGet } from './net.js';
import { drawStar } from './beacon.js';

const TYPE_ICON = { metropolis: '◆', city: '◆', town: '■', village: '▪', hamlet: '·', fortress: '♖', monastery: '✠',
  mining: '⚒', fishing: '⚓', farm: '❀', industrial: '⚙', camp: '△', ruins: '☠' };
const POLL_MS = 1500;
const STATE_COL = { travelling: '#e0c07a', returning: '#79ffa0', camping: '#ff8c3a', resting: '#a9b2b6', exploring: '#c792ff', working: '#d39a5a' };
const STATE_WORD = { travelling: 'Travelling to', returning: 'Returning to', camping: 'Camping on the way to', resting: 'Resting on the way to',
  exploring: 'Exploring', working: 'Working at' };
const KIND_WORD = { expedition: 'expedition', outing: 'outing', work: 'work party' };

const STYLE = `
#mapwin .mapwrap { position: relative; flex: 1; min-height: 0; display: flex; }
#mapwin canvas.fx { position: absolute; left: 0; top: 0; pointer-events: none; background: transparent; cursor: default; }
#mapwin .tpanel { position: absolute; top: 12px; right: 12px; width: 318px; max-height: calc(100% - 24px); overflow-y: auto; padding: 12px 14px 14px;
  background: linear-gradient(180deg, rgba(27,33,36,.96), rgba(18,22,24,.96)); border: 1px solid #6d5734;
  box-shadow: 0 0 0 1px #000, 0 10px 34px rgba(0,0,0,.7); font-size: 12px; }
#mapwin .tpanel .tname { font: 20px/1.15 var(--head); color: var(--brass2); padding-right: 22px; }
#mapwin .tpanel .tkind { color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 1px; margin: 2px 0 8px; }
#mapwin .tpanel .tx { position: absolute; right: 10px; top: 8px; cursor: pointer; color: var(--muted); font-size: 14px; }
#mapwin .tpanel .tx:hover { color: var(--brass2); }
#mapwin .tpanel table { width: 100%; border-collapse: collapse; margin: 6px 0 10px; }
#mapwin .tpanel td { padding: 3px 0; vertical-align: top; border-top: 1px solid rgba(58,67,72,.55); }
#mapwin .tpanel td.k { color: var(--muted); width: 84px; padding-right: 8px; }
#mapwin .tpanel .why { color: #ff9d8e; margin: 4px 0 8px; line-height: 1.35; }
#mapwin .tpanel .note { color: var(--muted); line-height: 1.4; }
#mapwin .tpanel .btn.go { width: 100%; padding: 8px; font-size: 13px; letter-spacing: .5px; }
#mapwin .etip { position: absolute; z-index: 3; pointer-events: none; max-width: 300px; padding: 8px 10px; background: rgba(10,12,13,.95);
  border: 1px solid #4a545a; font-size: 12px; line-height: 1.35; }
#mapwin .etip .en { font: 13px var(--head); color: var(--brass2); }
#mapwin .etip .em { color: var(--muted); font-size: 11px; }
#mapwin .legend .crt { color: var(--amber); }
#mapwin .tpanel .crt { color: var(--amber); font-size: 11px; letter-spacing: .5px; margin: -2px 0 8px; }
#mapwin .tpanel .lore { color: #cfc6b2; font-style: italic; line-height: 1.4; margin: 4px 0 8px; }
#mapwin .tpanel label.now { display: flex; gap: 7px; align-items: center; margin: 2px 0 10px; color: var(--text); cursor: pointer; }
#mapwin .tpanel label.now small { color: var(--muted); }
#mapwin .tpanel .btn.go { white-space: normal; line-height: 1.3; }
`;
const SITE_WORD = { ancient_vault: 'sealed vault', overgrown_temple: 'overgrown temple', ziggurat: 'ziggurat', mountain_gate: 'mountain gate',
  stone_circle: 'stone circle', dragon_shrine: 'dragon shrine' };
const PLACE_WORD = { town: 'town', site: 'site', exp: 'party', marker: 'marker' };

// a site of the lost age on the map: a small brass emblem on a dark disc - a stepped pyramid, a ring of stones, a vault
// door, a temple, a gate cut into the mountain, a dragon's flame
function siteIcon(g, kind, x, y, sel) {
  g.save();
  g.translate(x, y);
  g.fillStyle = 'rgba(16,19,21,0.9)'; g.strokeStyle = sel ? '#fff2d6' : '#b08d57'; g.lineWidth = sel ? 2 : 1.3;
  g.beginPath(); g.arc(0, 0, 8.5, 0, 7); g.fill(); g.stroke();
  g.fillStyle = '#e0c07a'; g.strokeStyle = '#e0c07a'; g.lineWidth = 1.4;
  g.beginPath();
  if (kind === 'ziggurat') { g.rect(-5, 2, 10, 2.5); g.rect(-3.5, -0.5, 7, 2.5); g.rect(-2, -3, 4, 2.5); g.fill(); }
  else if (kind === 'stone_circle') { for (let i = 0; i < 7; i++) { const a = i / 7 * Math.PI * 2; g.rect(Math.cos(a) * 4.6 - 0.9, Math.sin(a) * 4.6 - 0.9, 1.8, 1.8); } g.fill(); }
  else if (kind === 'ancient_vault') { g.rect(-4.5, -4, 9, 8); g.stroke(); g.beginPath(); g.arc(0, 1.5, 2.2, Math.PI, 0); g.lineTo(2.2, 4); g.lineTo(-2.2, 4); g.closePath(); g.fill(); }
  else if (kind === 'overgrown_temple') { g.moveTo(-5.5, -1); g.lineTo(0, -5); g.lineTo(5.5, -1); g.closePath(); g.fill(); g.fillRect(-4, 0, 1.6, 4.5); g.fillRect(-0.8, 0, 1.6, 4.5); g.fillRect(2.4, 0, 1.6, 4.5); }
  else if (kind === 'mountain_gate') { g.moveTo(-5, 4.5); g.lineTo(-5, -3); g.lineTo(5, -3); g.lineTo(5, 4.5); g.moveTo(-6, -4.5); g.lineTo(6, -4.5); g.moveTo(-2, 4.5); g.lineTo(-2, 0); g.lineTo(2, 0); g.lineTo(2, 4.5); g.stroke(); }
  else if (kind === 'dragon_shrine') { g.moveTo(0, -5.5); g.quadraticCurveTo(5, 0, 0, 5); g.quadraticCurveTo(-5, 0, 0, -5.5); g.fill(); g.fillStyle = '#ff8c3a'; g.beginPath(); g.arc(0, 1, 1.6, 0, 7); g.fill(); }
  else { g.moveTo(0, -5); g.lineTo(5, 0); g.lineTo(0, 5); g.lineTo(-5, 0); g.closePath(); g.fill(); }
  g.restore();
}

function ensureStyle() {
  if (document.getElementById('mapwin-style')) return;
  const st = document.createElement('style');
  st.id = 'mapwin-style';
  st.textContent = STYLE;
  document.head.appendChild(st);
}

export class MapWindow {
  constructor(game) {
    ensureStyle();
    this.game = game;
    this.kind = 'map';
    this.legend = h('span', { class: 'legend' });
    this.el = panel('World Map', { id: 'mapwin', extra: this.legend });
    this.canvas = h('canvas');
    this.fx = h('canvas', { class: 'fx' });
    this.tip = h('div', { class: 'etip hidden' });
    this.side = h('div', { class: 'tpanel hidden' });
    this.wrap = h('div', { class: 'mapwrap' }, this.canvas, this.fx, this.tip, this.side);
    this.info = h('div', { class: 'legend', style: { padding: '6px 2px' } });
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
    this.visited = new Set();
    this.here = null;
    this.places = [];      // what the server adds to the towns of the map: found sites; in creative mode every site and hidden town
    this.creative = this._gameCreative = !!game.creative;
    this.instant = false;  // (creative) arrive at once
    this.sel = null;       // the place chosen for the travel panel: a town, a site, a party of explorers, the marker
    this.plan = null;      // its journey, as the server plans it
    this.exps = new Map(); // explorers away from home: id -> {a, b, t, d} (positions interpolated between polls)
    this.hoverExp = null;
    this.disposed = false;
    this._legend();
    this._bind();
    this._travelReady = this._refreshTravel();
    this._poll();
    this._pollT = setInterval(() => this._poll(), POLL_MS);
    this._loop();
    setTimeout(() => this.draw(), 30);
  }

  refresh() { this._refreshTravel(); this.draw(); }

  dispose() {
    this.disposed = true;
    clearInterval(this._pollT);
    clearTimeout(this._viewT);
    cancelAnimationFrame(this._raf);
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
  }

  // the marker was set or taken away (here or by the server)
  onMarker() {
    this._legend();
    if (this.sel && this.sel.kind === 'marker') {
      const mk = this.game.marker;
      if (!mk) this.select(null); else this.select(this._markerPlace());
    }
    this.draw();
  }

  // ------------------------------------------------------------------ data
  async _refreshTravel() {
    try {
      const r = await apiGet('travel');
      if (this.disposed) return;
      this.visited = new Set(r.visited || []);
      this.here = r.here || null;
      this.places = r.places || [];
      if (r.creative !== undefined) this.creative = !!r.creative;
      if (r.marker !== undefined && !this._markerTouched) this.game.marker = r.marker || null;
      const v0 = this._view0;
      if (r.view && v0 && this.cx === v0[0] && this.cz === v0[1] && this.scale === v0[2]) {   // (untouched since it opened)
        this.cx = r.view.cx; this.cz = r.view.cz; this.scale = clamp(r.view.scale, 0.01, 8);
        this._sentView = [r.view.cx, r.view.cz, r.view.scale].join(',');
      }
      this._view0 = null;
      this._legend();
      if (this.sel) this._panel();
      this.draw();
    } catch (e) { /* the map works without it */ } finally { this._travelKnown = true; }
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
    // (the largest worlds zoom out further: the whole map fits the window)
    const minScale = () => Math.min(0.08, 0.9 * Math.min(this.canvas.clientWidth || 800, this.canvas.clientHeight || 600) / ((this.game.mapInfo && this.game.mapInfo.size) || 4096));
    this.canvas.addEventListener('wheel', (e) => { e.preventDefault(); this.scale = Math.max(minScale(), Math.min(8, this.scale * (e.deltaY < 0 ? 1.25 : 0.8))); this.draw(); }, { passive: false });
    this.canvas.addEventListener('dblclick', () => { const p = this.game.player.pos; this.cx = p[0]; this.cz = p[2]; this.draw(); });
  }

  _townAt(sx, sy) {
    const mi = this.game.mapInfo;
    if (!mi) return null;
    const w = this.canvas.clientWidth, hh = this.canvas.clientHeight;
    let best = null;
    for (const t of [...mi.towns, ...this._hiddenTowns()]) {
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
    let best = null;
    for (const e of this.exps.values()) {
      const [x, z] = this._expPos(e, now);
      const d = Math.hypot(px(x) - sx, py(z) - sy);
      if (d < 11 && (!best || d < best[0])) best = [d, e];
    }
    if (best) return this._expPlace(best[1]);
    const mk = this._markerPlace();
    if (mk && Math.hypot(px(mk.x) - sx, py(mk.z) - 11 - sy) < 13) return mk;          // (the star on its pin)
    for (const q of this._sites()) {
      const d = Math.hypot(px(q.x) - sx, py(q.z) - sy);
      if (d < 10 && (!best || d < best[0])) best = [d, q];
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
    for (const e of this.exps.values()) {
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
      h('div', { class: 'en' }, who),
      h('div', { class: 'em' }, 'from ' + (d.town || 'a town') + ' · ' + d.size + (d.size === 1 ? ' person' : ' people') + ' · ' + out +
        (d.active ? ' · near you' : '')),
      h('div', { style: { marginTop: '4px', color: STATE_COL[d.state] || '#ddd' } }, doing),
      d.members && d.members.length > 1 ? h('div', { class: 'em', style: { marginTop: '3px' } }, d.members.join(', ')) : null,
      d.found ? h('div', { class: 'em', style: { marginTop: '3px' } }, d.found + (d.found === 1 ? ' find' : ' finds') + ' so far') : null,
      this.creative ? h('div', { class: 'em', style: { marginTop: '3px', color: '#ffb347' } }, 'click to travel to them') : null));
    this.tip.classList.remove('hidden');
  }

  _infoLine() {
    const mi = this.game.mapInfo;
    const bits = [];
    if (this.hover) {
      const [x, z] = this.hover;
      let best = null;
      if (mi) for (const t of mi.towns) { const d = Math.hypot(t.x - x, t.z - z); if (d < Math.max(t.r, 12 / this.scale) && (!best || d < best[0])) best = [d, t]; }
      bits.push(`x ${Math.round(x)}  z ${Math.round(z)}` + (best ? `  —  ${best[1].name}: ${titleCase(best[1].type)}, ${titleCase(best[1].culture)}${best[1].destroyed ? ' (ruined)' : ''}, ${best[1].asleep != null ? `about ${best[1].asleep} people` : `population ${best[1].pop}`}${this.visited.has(best[1].id) ? ', visited' : ''}` : ''));
    }
    const n = this.exps.size;
    bits.push(n ? `${n} part${n === 1 ? 'y' : 'ies'} of explorers away from home` : 'no explorers out just now');
    bits.push(`${this.visited.size} town${this.visited.size === 1 ? '' : 's'} visited`);
    const mk = this.game.marker, pp = this.game.player.pos;
    if (mk) bits.push(`your marker ${Math.round(Math.hypot(mk.x - pp[0], mk.z - pp[2])).toLocaleString()} m away`);
    if (this.creative) bits.push('creative: every place is open to you');
    clear(this.info).appendChild(document.createTextNode(bits.join('   ·   ')));
  }

  // ------------------------------------------------------------------ the travel panel
  async select(t) {
    this.sel = t;
    this.plan = null;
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
    if (kind === 'site') return ['Site of the lost age', SITE_WORD[t.site] || titleCase(t.site || ''), t.builder ? 'built by ' + t.builder : null];
    if (kind === 'exp') {
      const d = t.d || {};
      return [titleCase(KIND_WORD[d.kind] || 'expedition') + ' from ' + (d.town || 'a town'), d.size + (d.size === 1 ? ' person' : ' people'),
        (STATE_WORD[d.state] || titleCase(d.state || '')) + ' ' + (d.to || 'the unknown')];
    }
    if (kind === 'marker') return ['Your marker', `x ${Math.round(t.x)}  z ${Math.round(t.z)}`];
    const civ = ((this.game.mapInfo && this.game.mapInfo.civs) || []).find((c) => c.id === t.civ);
    return [titleCase(t.type), titleCase(t.culture), civ ? civ.name : null, t.destroyed ? 'ruined' : null, t.hidden ? 'hidden from every map' : null];
  }

  _panel() {
    const t = this.sel, pl = this.plan, s = this.side;
    clear(s);
    if (!t) { s.classList.add('hidden'); return; }
    s.classList.remove('hidden');
    const kind = t.kind || 'town';
    s.appendChild(h('span', { class: 'tx', title: 'Close', onclick: () => this.select(null) }, '✕'));
    s.appendChild(h('div', { class: 'tname' }, t.name));
    s.appendChild(h('div', { class: 'tkind' }, this._heading(t).filter(Boolean).join(' · ')));
    if (kind === 'exp' && t.d && t.d.members && t.d.members.length > 1) s.appendChild(h('div', { class: 'lore' }, t.d.members.join(', ')));
    if (this.creative) s.appendChild(h('div', { class: 'crt' }, 'CREATIVE — every place on the map is open to you'));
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
    if (!pl.ok) s.appendChild(h('div', { class: 'why' }, pl.reason || "You can't travel there now."));
    const what = kind === 'marker' ? 'your marker' : kind === 'exp' ? 'them' : t.name;
    const go = h('button', { class: 'btn primary go', disabled: !pl.ok }, pl.ok ? `Travel to ${what}` : 'Travel');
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

  draw() {
    const c = this.canvas;
    const w = c.clientWidth, hh = c.clientHeight;
    if (!w || !hh) return;
    if (c.width !== w || c.height !== hh) { c.width = w; c.height = hh; }
    const g = c.getContext('2d');
    g.imageSmoothingEnabled = false;
    g.fillStyle = '#0b0e10'; g.fillRect(0, 0, w, hh);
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
    if (mi) {
      g.lineWidth = Math.max(1, this.scale * 1.5);
      g.strokeStyle = 'rgba(90,150,230,0.8)';
      for (const r of mi.rivers || []) { g.beginPath(); r.pts.forEach((p, i) => (i ? g.lineTo(toX(p[0]), toY(p[1])) : g.moveTo(toX(p[0]), toY(p[1])))); g.stroke(); }
      g.strokeStyle = 'rgba(200,170,120,0.75)';
      g.lineWidth = Math.max(1, this.scale);
      for (const r of mi.roads || []) { g.beginPath(); r.pts.forEach((p, i) => (i ? g.lineTo(toX(p[0]), toY(p[1])) : g.moveTo(toX(p[0]), toY(p[1])))); g.stroke(); }
      // the journey to the chosen town
      const route = this.plan && this.plan.route;
      if (route && route.length > 1) {
        g.lineCap = 'round'; g.lineJoin = 'round';
        g.strokeStyle = 'rgba(0,0,0,0.65)'; g.lineWidth = 5;
        g.beginPath(); route.forEach((q, i) => (i ? g.lineTo(toX(q[0]), toY(q[1])) : g.moveTo(toX(q[0]), toY(q[1])))); g.stroke();
        g.setLineDash([7, 5]); g.strokeStyle = this.plan.ok ? 'rgba(255,196,96,0.95)' : 'rgba(255,120,100,0.8)'; g.lineWidth = 2.4;
        g.beginPath(); route.forEach((q, i) => (i ? g.lineTo(toX(q[0]), toY(q[1])) : g.moveTo(toX(q[0]), toY(q[1])))); g.stroke();
        g.setLineDash([]);
      }
      const civ = {};
      for (const cv of mi.civs || []) civ[cv.id] = cv;
      g.textAlign = 'center';
      for (const t of mi.towns) {
        const x = toX(t.x), y = toY(t.z);
        if (x < -40 || y < -40 || x > w + 40 || y > hh + 40) continue;
        const col = t.destroyed ? '#777' : (civ[t.civ] && civ[t.civ].color) || '#e0c07a';
        const vis = this.visited.has(t.id);
        g.strokeStyle = col; g.globalAlpha = 0.5;
        g.beginPath(); g.arc(x, y, Math.max(3, t.r * this.scale), 0, 7); g.stroke();
        g.globalAlpha = 1;
        if (vis) {
          // a waystone: towns you have been to (and can travel back to)
          g.fillStyle = 'rgba(255,196,96,0.16)'; g.beginPath(); g.arc(x, y, Math.max(9, t.r * this.scale * 0.55), 0, 7); g.fill();
          g.strokeStyle = '#ffc460'; g.lineWidth = 1.6; g.beginPath(); g.arc(x, y, 9.5, 0, 7); g.stroke();
        }
        if (this.sel && this.sel.id === t.id) {
          g.strokeStyle = '#fff2d6'; g.lineWidth = 2; g.setLineDash([3, 3]); g.beginPath(); g.arc(x, y, 14, 0, 7); g.stroke(); g.setLineDash([]);
        }
        g.fillStyle = col; g.font = (this.scale > 0.4 ? 14 : 11) + 'px Georgia';
        g.fillText(TYPE_ICON[t.type] || '▪', x, y + 5);
        if (this.scale > 0.22 || ['city', 'metropolis'].includes(t.type) || vis) {
          g.font = (vis ? 'bold ' : '') + '12px Georgia'; g.fillStyle = '#000'; g.fillText(t.name, x + 1, y - 11);
          g.fillStyle = t.destroyed ? '#aaa' : vis ? '#ffe2a8' : '#f0e6d0'; g.fillText(t.name, x, y - 12);
        }
        if (t.id === this.here) { g.font = '10px Consolas'; g.fillStyle = '#ffe2a8'; g.fillText('you are here', x, y + 20); }
      }
      // creative mode: the hidden peoples' towns too, that no map shows - a dashed teal ring, the name in italics
      for (const t of this._hiddenTowns()) {
        const x = toX(t.x), y = toY(t.z);
        if (x < -40 || y < -40 || x > w + 40 || y > hh + 40) continue;
        g.strokeStyle = '#56d6e8'; g.globalAlpha = 0.8; g.lineWidth = 1.4; g.setLineDash([4, 3]);
        g.beginPath(); g.arc(x, y, Math.max(7, t.r * this.scale), 0, 7); g.stroke(); g.setLineDash([]); g.globalAlpha = 1;
        if (this.sel && this.sel.id === t.id) {
          g.strokeStyle = '#fff2d6'; g.lineWidth = 2; g.setLineDash([3, 3]); g.beginPath(); g.arc(x, y, 14, 0, 7); g.stroke(); g.setLineDash([]);
        }
        g.fillStyle = '#56d6e8'; g.font = (this.scale > 0.4 ? 14 : 11) + 'px Georgia'; g.fillText(TYPE_ICON[t.type] || '▪', x, y + 5);
        g.font = 'italic 12px Georgia'; g.fillStyle = '#000'; g.fillText(t.name, x + 1, y - 11); g.fillStyle = '#a8eef7'; g.fillText(t.name, x, y - 12);
        g.font = '10px Consolas'; g.fillStyle = '#7fd8e4'; g.fillText('hidden', x, y + 19);
      }
      // the sites of the lost age that have been found - every one of them in creative mode - in brass
      for (const q of this._sites()) {
        const x = toX(q.x), y = toY(q.z);
        if (x < -30 || y < -30 || x > w + 30 || y > hh + 30) continue;
        const on = !!(this.sel && this.sel.id === q.id);
        siteIcon(g, q.site, x, y, on);
        if (this.scale > 0.3 || on) {
          g.font = 'italic 11px Georgia'; g.fillStyle = '#000'; g.fillText(q.name, x + 1, y - 12); g.fillStyle = on ? '#fff2d6' : '#e8d3a2'; g.fillText(q.name, x, y - 13);
        }
      }
    }
    // a house or a lot shown from its window ("Map"), and the player
    const pin = this.game.mapPin;
    if (pin) { g.fillStyle = '#ff4a3d'; g.beginPath(); g.arc(toX(pin.x), toY(pin.z), 6, 0, 7); g.fill(); g.fillText(pin.label || '', toX(pin.x), toY(pin.z) - 10); }
    const p = this.game.player;
    const px = toX(p.pos[0]), py = toY(p.pos[2]);
    g.save(); g.translate(px, py); g.rotate(-p.yaw);
    g.fillStyle = '#ffffff'; g.strokeStyle = '#000'; g.lineWidth = 2;
    g.beginPath(); g.moveTo(0, -10); g.lineTo(6, 7); g.lineTo(0, 3); g.lineTo(-6, 7); g.closePath(); g.stroke(); g.fill();
    g.restore();
    for (const e of this.game.entities.map.values()) {
      if (!e.pos || !e.last) continue;
      if (e.last.type === 'npc') g.fillStyle = e.last.party ? '#79ffa0' : '#56d6e8';
      else if (e.last.type === 'creature') g.fillStyle = e.last.hostile ? '#ff4a3d' : '#d8c070';
      else continue;
      g.fillRect(toX(e.pos[0]) - 2, toY(e.pos[2]) - 2, 4, 4);
    }
    // scale bar
    const meters = 100 * Math.pow(10, Math.floor(Math.log10(120 / this.scale / 100 + 1e-9)));
    g.fillStyle = '#ddd'; g.fillRect(16, hh - 20, meters * this.scale, 3); g.font = '11px Consolas'; g.textAlign = 'left'; g.fillText(meters + ' m', 16, hh - 26);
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
    g.strokeStyle = `rgba(255,140,58,${0.35 + 0.35 * (1 - pulse)})`; g.lineWidth = 2;
    g.beginPath(); g.arc(x, y, 6 + pulse * 9, 0, 7); g.stroke();
    g.fillStyle = 'rgba(0,0,0,0.45)'; g.beginPath(); g.ellipse(x, y + 1, 4, 2, 0, 0, 7); g.fill();
    g.strokeStyle = '#2a1d0c'; g.lineWidth = 3; g.beginPath(); g.moveTo(x, y); g.lineTo(x, y - 9); g.stroke();
    g.strokeStyle = '#e0c07a'; g.lineWidth = 1.4; g.beginPath(); g.moveTo(x, y); g.lineTo(x, y - 9); g.stroke();
    drawStar(g, x, y - 13, 10 + pulse * 0.9);
    const on = this.sel && this.sel.kind === 'marker';
    if (on) { g.strokeStyle = '#fff2d6'; g.lineWidth = 1.6; g.setLineDash([3, 3]); g.beginPath(); g.arc(x, y - 9, 16, 0, 7); g.stroke(); g.setLineDash([]); }
    if (this.scale > 0.15 || on) {
      g.textAlign = 'center'; g.font = '11px Georgia'; g.fillStyle = '#000'; g.fillText('Marker', x + 1, y - 26); g.fillStyle = '#ffe2a8'; g.fillText('Marker', x, y - 27);
    }
  }

  // the live layer, every frame: explorers away from home, moving between polls
  drawFx() {
    const c = this.fx, base = this.canvas;
    const w = base.clientWidth, hh = base.clientHeight;
    if (!w || !hh) return;
    if (c.width !== w || c.height !== hh) { c.width = w; c.height = hh; c.style.width = w + 'px'; c.style.height = hh + 'px'; }
    const g = c.getContext('2d');
    g.clearRect(0, 0, w, hh);
    const now = performance.now();
    const toX = (x) => w / 2 + (x - this.cx) * this.scale, toY = (z) => hh / 2 + (z - this.cz) * this.scale;
    if (!!this.game.creative !== this._gameCreative) {     // (F4 with the map open: everything comes - or goes)
      this._gameCreative = this.creative = !!this.game.creative;
      this._legend();
      this._travelReady = this._refreshTravel();
      if (this.sel) this.select(this.sel);
    }
    this._drawMarker(g, toX, toY, now);
    if (!this.exps.size) return;
    const pulse = 0.5 + 0.5 * Math.sin(now / 300);
    // the party chosen for the travel panel
    const se = this.sel && this.sel.kind === 'exp' ? this.exps.get(this.sel.d.id) : null;
    if (se) {
      const [x, z] = this._expPos(se, now);
      g.strokeStyle = '#fff2d6'; g.lineWidth = 2; g.setLineDash([3, 3]); g.beginPath(); g.arc(toX(x), toY(z), 15, 0, 7); g.stroke(); g.setLineDash([]);
    }
    // the hovered party's way ahead
    const hv = this.hoverExp;
    if (hv && hv.d.goal) {
      const [x, z] = this._expPos(hv, now);
      g.setLineDash([4, 4]); g.strokeStyle = 'rgba(255,255,255,0.55)'; g.lineWidth = 1.5;
      g.beginPath(); g.moveTo(toX(x), toY(z)); g.lineTo(toX(hv.d.goal[0]), toY(hv.d.goal[1])); g.stroke(); g.setLineDash([]);
      g.strokeStyle = STATE_COL[hv.d.state] || '#fff'; g.beginPath(); g.arc(toX(hv.d.goal[0]), toY(hv.d.goal[1]), 5, 0, 7); g.stroke();
    }
    g.textAlign = 'left';
    for (const e of this.exps.values()) {
      const d = e.d;
      const [x, z] = this._expPos(e, now);
      const px = toX(x), py = toY(z);
      if (px < -30 || py < -30 || px > w + 30 || py > hh + 30) continue;
      const col = STATE_COL[d.state] || '#e0c07a';
      const hot = hv && hv.d.id === d.id;
      // a soft halo, brighter while they walk
      const moving = d.state === 'travelling' || d.state === 'returning';
      g.fillStyle = col; g.globalAlpha = (moving ? 0.16 + 0.14 * pulse : 0.14) + (hot ? 0.15 : 0);
      g.beginPath(); g.arc(px, py, 11 + (moving ? pulse * 2 : 0), 0, 7); g.fill();
      g.globalAlpha = 1;
      // the way they are heading
      if (d.dir && moving) {
        const ax = px + d.dir[0] * 15, ay = py + d.dir[1] * 15;
        g.strokeStyle = col; g.lineWidth = 2; g.beginPath(); g.moveTo(px + d.dir[0] * 8, py + d.dir[1] * 8); g.lineTo(ax, ay); g.stroke();
        const a = Math.atan2(d.dir[1], d.dir[0]);
        g.fillStyle = col; g.beginPath(); g.moveTo(ax + Math.cos(a) * 4, ay + Math.sin(a) * 4);
        g.lineTo(ax + Math.cos(a + 2.4) * 4, ay + Math.sin(a + 2.4) * 4); g.lineTo(ax + Math.cos(a - 2.4) * 4, ay + Math.sin(a - 2.4) * 4); g.closePath(); g.fill();
      }
      // the badge: a compass diamond for an expedition, a square for a work party, a ring for an outing
      g.fillStyle = '#14181a'; g.strokeStyle = col; g.lineWidth = hot ? 2.4 : 1.8;
      g.beginPath();
      if (d.kind === 'work') g.rect(px - 6, py - 6, 12, 12);
      else if (d.kind === 'outing') g.arc(px, py, 6.5, 0, 7);
      else { g.moveTo(px, py - 8); g.lineTo(px + 7, py); g.lineTo(px, py + 8); g.lineTo(px - 7, py); g.closePath(); }
      g.fill(); g.stroke();
      if (d.state === 'camping') {
        // a little fire
        g.fillStyle = '#ff8c3a'; g.beginPath(); g.moveTo(px, py - 4.5 - pulse); g.lineTo(px + 3, py + 3); g.lineTo(px - 3, py + 3); g.closePath(); g.fill();
        g.fillStyle = '#ffe08a'; g.beginPath(); g.moveTo(px, py - 1.5 - pulse * 0.6); g.lineTo(px + 1.6, py + 3); g.lineTo(px - 1.6, py + 3); g.closePath(); g.fill();
      } else {
        g.fillStyle = col; g.beginPath(); g.arc(px, py, 2.2, 0, 7); g.fill();
      }
      if (this.scale > 0.3 || hot) {
        const label = (d.leader || '?').split(' ')[0] + (d.size > 1 ? ' +' + (d.size - 1) : '');
        g.font = '11px Consolas'; g.fillStyle = '#000'; g.fillText(label, px + 11, py + 4); g.fillStyle = hot ? '#fff' : '#e8dcc0'; g.fillText(label, px + 10, py + 3);
      }
    }
  }
}
