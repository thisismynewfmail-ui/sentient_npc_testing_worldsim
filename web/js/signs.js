// Lettering on signs. Every sign with text near the camera gets a layer of one texture array (SIGN_W x SIGN_H, one
// byte a texel: how much ink), drawn from its text in its people's style (signtext.js). The chunk mesher puts the layer
// and the style on the board's own face (mesher_worker.js, flag 11) and the chunk shader lays the ink over the wood
// there (world.js) - so the lettering is lit exactly like the board (dark at night unless a lamp is near, neon glowing),
// never z-fights, and costs no draw call or material of its own. A layer is drawn once (a few per frame at most) and
// uploaded on its own; layers are handed back when their chunk unloads or the camera goes far from it.
import * as THREE from 'three';
import { T } from './shapes.js';
import { SIGN_W, SIGN_H, STYLES, signStyle, layoutSign, signLines, runeRows } from './signtext.js';

const H = 128;
const TEXT_CHUNKS = 5;          // signs within this many chunks of the camera have their lettering (past ~80 m none can be read)
const MAX_LAYERS = 1024;
const COOL_FRAMES = 120;        // a layer let go goes to another sign only once the mesh that showed it has surely been replaced
const BUDGET_MS = 3;            // drawing lettering: at most this long a frame (at least one sign)

export class SignBoards {
  constructor(game, world) {
    this.game = game;
    this.world = world;
    this.cap = 0;
    this.tex = null;
    this.data = null;
    this.free = [];
    this.cooling = [];               // [layer, frame let go]
    this.byChunk = new Map();        // chunk key -> Map(chunk index -> {layer, style, text, queued, dead})
    this.queue = [];
    this.frame = 0;
    this.center = null;
    this.stats = { drawn: 0, ms: 0 };
    this.canvas = document.createElement('canvas');
    this.canvas.width = SIGN_W;
    this.canvas.height = SIGN_H;
    this.ctx = this.canvas.getContext('2d', { willReadFrequently: true });
    const u = world.materials.shared;
    STYLES.forEach((s, i) => {
      u.uSignInk.value[i].set(s.ink[0], s.ink[1], s.ink[2], s.how);
      u.uSignBoard.value[i].set(s.board[0], s.board[1], s.board[2], s.slate ? 1 : s.weathered ? 2 : 0);
    });
    // a style that is lettered on stone (the lost age's legends) shows that stone instead of the sign's wood
    const idx = (game.tex && game.tex.index) || new Map();
    this.boardLayer = STYLES.map((s) => (s.stone && idx.has(s.stone) ? idx.get(s.stone) : -1));
    this._grow(32);
  }

  // how many signs have lettering now, and how many layers there are
  info() {
    let signs = 0, lettered = 0;
    for (const m of this.byChunk.values()) for (const e of m.values()) { signs++; if (e.layer >= 0) lettered++; }
    return { signs, lettered, layers: this.cap, free: this.free.length + this.cooling.length, queued: this.queue.length, drawn: this.stats.drawn };
  }

  _near(c) {
    const [ccx, ccz] = this.world.center;
    return (c.cx - ccx) ** 2 + (c.cz - ccz) ** 2 <= (TEXT_CHUNKS + 0.5) ** 2;
  }

  // the signs of a chunk about to be meshed: {chunk index: [layer (-1: none), style, board layer (-1: its own)]}, or null
  forChunk(c) {
    const key = c.cx + ',' + c.cz;
    const near = this._near(c);
    const old = this.byChunk.get(key);
    const now = new Map();
    let out = null;
    for (const k in c.tiles) {
      const t = c.tiles[k];
      if (!t || t.type !== 'sign') continue;
      const i = +k;
      const id = c.ids[i];
      if (!id || T.shape[id] !== 'sign') continue;
      const text = String(t.text || '').trim();
      if (!text) continue;
      const y = i % H, col = (i - y) / H;
      const style = signStyle(t, T.name[id], c.cx * 16 + (col >> 4), y, c.cz * 16 + (col & 15));
      let e = old && old.get(i);
      if (e) old.delete(i);
      if (!near) {
        if (e && e.layer >= 0) this._letGo(e);
        e = { layer: -1, style, text };
      } else if (!e || e.layer < 0) {
        e = { layer: this._alloc(), style, text };
        if (e.layer >= 0) this._queue(e);
      } else if (e.text !== text || e.style !== style) {
        e.text = text;                       // new words on the same sign (its owner's line has come): drawn again in place
        e.style = style;
        this._queue(e);
      }
      now.set(i, e);
      (out || (out = {}))[k] = [e.layer, style, this.boardLayer[style]];
    }
    if (old) for (const e of old.values()) if (e.layer >= 0) this._letGo(e);
    if (now.size) this.byChunk.set(key, now); else this.byChunk.delete(key);
    c.signNear = near;
    return out;
  }

  // a chunk unloaded: its meshes are gone, its layers are free at once
  release(c) {
    const key = c.cx + ',' + c.cz;
    const m = this.byChunk.get(key);
    if (!m) return;
    for (const e of m.values()) { e.dead = true; if (e.layer >= 0) this.free.push(e.layer); e.layer = -1; }
    this.byChunk.delete(key);
  }

  _letGo(e) {
    e.dead = true;
    this.cooling.push([e.layer, this.frame]);
    e.layer = -1;
  }

  _queue(e) {
    if (!e.queued) { e.queued = true; this.queue.push(e); }
  }

  _alloc() {
    if (!this.free.length) {
      if (this.cap >= MAX_LAYERS) return -1;
      this._grow(Math.min(MAX_LAYERS, this.cap * 2));
    }
    return this.free.pop();
  }

  _grow(n) {
    const per = SIGN_W * SIGN_H;
    const data = new Uint8Array(per * n);
    if (this.data) data.set(this.data);
    const tex = new THREE.DataArrayTexture(data, SIGN_W, SIGN_H, n);
    tex.format = THREE.RedFormat;
    tex.type = THREE.UnsignedByteType;
    tex.minFilter = THREE.LinearFilter;
    tex.magFilter = THREE.LinearFilter;
    tex.wrapS = tex.wrapT = THREE.ClampToEdgeWrapping;
    tex.generateMipmaps = false;
    tex.unpackAlignment = 1;
    tex.needsUpdate = true;
    for (let L = n - 1; L >= this.cap; L--) this.free.push(L);
    const u = this.world.materials.shared.uSignTex;
    if (u.value && u.value !== this.tex) u.value.dispose();          // the stand-in from world.js
    if (this.tex) this.tex.dispose();
    this.tex = tex;
    this.data = data;
    this.cap = n;
    u.value = tex;
  }

  // every frame: free layers that have cooled, re-mesh chunks the camera came near or went away from, draw a few signs
  update() {
    this.frame++;
    while (this.cooling.length && this.frame - this.cooling[0][1] > COOL_FRAMES) this.free.push(this.cooling.shift()[0]);
    const [ccx, ccz] = this.world.center;
    if (!this.center || this.center[0] !== ccx || this.center[1] !== ccz) {
      this.center = [ccx, ccz];
      for (const key of this.byChunk.keys()) {
        const c = this.world.chunks.get(key);
        if (c && c.ids && this._near(c) !== !!c.signNear) this.world._markDirty(c, false);
      }
    }
    if (!this.queue.length) return;
    const t0 = performance.now();
    let n = 0;
    while (this.queue.length && (n < 1 || performance.now() - t0 < BUDGET_MS)) {
      const e = this.queue.shift();
      e.queued = false;
      if (e.dead || e.layer < 0) continue;
      try { this._draw(e); } catch (err) { if (!this.failed) console.error('sign lettering:', err); this.failed = true; }
      n++;
    }
    if (n) this.tex.needsUpdate = true;
    this.stats.ms = this.stats.ms * 0.9 + (performance.now() - t0) * 0.1;
  }

  _draw(e) {
    drawLettering(this.ctx, e.text, e.style);
    const img = this.ctx.getImageData(0, 0, SIGN_W, SIGN_H).data;
    const per = SIGN_W * SIGN_H, o = e.layer * per, d = this.data;
    for (let i = 0; i < per; i++) d[o + i] = img[i * 4 + 3];
    this.tex.addLayerUpdate(e.layer);
    this.stats.drawn++;
  }

  dispose() {
    for (const m of this.byChunk.values()) for (const e of m.values()) e.dead = true;
    this.byChunk.clear();
    this.queue = [];
    if (this.tex) this.tex.dispose();
    this.tex = null;
    this.data = null;
  }
}

const css = (rgb, k = 1) => `rgb(${rgb.map((v) => Math.round(Math.min(1, v * k) * 255)).join(',')})`;

// Draw a sign's lettering on a 2D canvas (SIGN_W x SIGN_H): in white on clear for the atlas (the alpha is the ink), or
// in the style's own colours over a board for the editor's preview (opts.ink: a CSS colour, opts.clear false).
export function drawLettering(g, text, style, opts = {}) {
  if (opts.clear !== false) g.clearRect(0, 0, SIGN_W, SIGN_H);
  g.save();
  try { letter(g, text, style, opts.ink || '#fff'); } finally { g.restore(); }
}

function letter(g, text, style, ink) {
  const st = STYLES[style] || STYLES[0];
  g.fillStyle = ink;
  g.strokeStyle = ink;
  const font = (sz) => `${st.weight || 'bold'} ${sz.toFixed(1)}px ${st.font}`;
  const spacing = 'letterSpacing' in g;
  if (spacing) g.letterSpacing = '0px';
  const measure = (t, sz) => { g.font = font(sz); return g.measureText(t).width; };
  if (st.runes) return drawRunes(g, text, style, measure, font);
  const lay = layoutSign(text, style, measure);
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  const pass = () => {
    for (const l of lay.lines) {
      g.font = font(l.size);
      if (spacing) g.letterSpacing = ((st.spacing || 0) * l.size / 30).toFixed(1) + 'px';
      g.fillText(l.t, SIGN_W / 2, l.y);
    }
  };
  if (st.how === 2) {
    // a glowing tube: a soft halo round the letters (kept faint: the shader reads under half as halo), then the tube
    g.shadowColor = ink;
    g.shadowBlur = 10;
    pass();
    g.shadowBlur = 0;
    g.shadowColor = 'transparent';
  }
  pass();
  if (st.frame && lay.lines.length) {
    if (spacing) g.letterSpacing = '0px';
    g.lineWidth = 3;
    const ix = lay.mx * 0.42, iy = lay.my * 0.42;
    g.strokeRect(ix, iy, SIGN_W - 2 * ix, SIGN_H - 2 * iy);
  }
}

// the lost age's legend: the site's name in capitals at the top, the legend in runes under it
function drawRunes(g, text, style, measure, font) {
  const lines = signLines(text, style);
  const name = lines[0] || '';
  const legend = lines.slice(1).join(' ');
  const top = legend ? SIGN_H * 0.36 : SIGN_H;
  const lay = layoutSign(name, style, measure, { h: top });
  g.textAlign = 'center';
  g.textBaseline = 'middle';
  for (const l of lay.lines) { g.font = font(l.size); g.fillText(l.t, SIGN_W / 2, l.y); }
  if (!legend) return;
  const cw = 17, ch = 27, gap = 7;
  const x0 = SIGN_W * 0.08, w = SIGN_W * 0.84;
  const perRow = Math.floor(w / cw), nRows = Math.max(1, Math.floor((SIGN_H * 0.94 - top) / (ch + gap)));
  const rows = runeRows(legend, perRow, nRows);
  g.lineWidth = 2.8;
  g.lineCap = 'round';
  g.lineJoin = 'round';
  rows.forEach((row, r) => {
    const y0 = top + r * (ch + gap);
    const rx = x0 + (w - row.length * cw) / 2;
    row.forEach((rune, k) => {
      if (!rune) return;
      const bx = rx + k * cw + 4, by = y0 + 2, sx = (cw - 8) / 2, sy = (ch - 4) / 3;
      g.beginPath();
      for (const [ax, ay, bx2, by2] of rune) { g.moveTo(bx + ax * sx, by + ay * sy); g.lineTo(bx + bx2 * sx, by + by2 * sy); }
      g.stroke();
    });
  });
}

// the editor's preview: the board in its style's colours (roughly) and the lettering on it, as it will look
export function drawSignPreview(canvas, text, style) {
  const g = canvas.getContext('2d');
  const st = STYLES[style] || STYLES[0];
  const W = canvas.width, Hh = canvas.height;
  let wood = st.stone ? [0.8, 0.77, 0.7] : [0.63, 0.5, 0.31];
  if (st.weathered) { const l = 0.3 * wood[0] + 0.59 * wood[1] + 0.11 * wood[2]; wood = wood.map((v) => l + (v - l) * 0.25); }
  const base = st.slate ? st.board : wood.map((v, i) => v * st.board[i]);
  g.fillStyle = css(base);
  g.fillRect(0, 0, W, Hh);
  if (!st.slate && !st.stone) {
    // planks
    g.fillStyle = 'rgba(0,0,0,0.14)';
    for (let y = Hh / 5; y < Hh; y += Hh / 5) g.fillRect(0, y - 1, W, 2);
  }
  if (st.slate) { g.strokeStyle = 'rgb(87,61,38)'; g.lineWidth = 8; g.strokeRect(4, 4, W - 8, Hh - 8); }
  if (W !== SIGN_W || Hh !== SIGN_H) { g.save(); g.scale(W / SIGN_W, Hh / SIGN_H); }
  const k = st.how === 1 ? 0.55 : 1;
  drawLettering(g, text, style, { ink: st.how === 1 ? 'rgba(20,14,8,0.75)' : css(st.ink, k), clear: false });
  if (W !== SIGN_W || Hh !== SIGN_H) g.restore();
}

