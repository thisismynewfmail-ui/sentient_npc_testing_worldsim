// Procedural 16x16 block textures, painted deterministically from each texture's name.
// Every texture becomes one layer of a WebGL2 texture array (no atlas bleeding, proper mipmaps).
import { rng, hexToRgb, mix, shade, clamp, hsv } from './util.js';

const S = 16;

class Tex {
  constructor(r) {
    this.d = new Uint8ClampedArray(S * S * 4);
    this.r = r;
  }
  px(x, y, c, a = 255) {
    if (x < 0 || y < 0 || x >= S || y >= S) return;
    const i = ((y | 0) * S + (x | 0)) * 4;
    this.d[i] = c[0]; this.d[i + 1] = c[1]; this.d[i + 2] = c[2]; this.d[i + 3] = a;
  }
  get(x, y) { const i = (y * S + x) * 4; return [this.d[i], this.d[i + 1], this.d[i + 2], this.d[i + 3]]; }
  alpha(x, y, a) { this.d[(y * S + x) * 4 + 3] = a; }
  fill(c, a = 255) { for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) this.px(x, y, c, a); return this; }
  clearAll() { this.d.fill(0); return this; }
  noise(c, amt = 0.12, a = 255) {
    for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) this.px(x, y, shade(c, 1 + (this.r() - 0.5) * 2 * amt), a);
    return this;
  }
  vary(amt) { // multiply existing pixels by noise
    for (let i = 0; i < S * S; i++) {
      const f = 1 + (this.r() - 0.5) * 2 * amt;
      this.d[i * 4] *= f; this.d[i * 4 + 1] *= f; this.d[i * 4 + 2] *= f;
    }
    return this;
  }
  rect(x0, y0, x1, y1, c, a = 255) { for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) this.px(x, y, c, a); return this; }
  frect(x0, y0, x1, y1, c, amt = 0.08) { for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) this.px(x, y, shade(c, 1 + (this.r() - 0.5) * 2 * amt)); return this; }
  hline(x0, x1, y, c, a = 255) { for (let x = x0; x <= x1; x++) this.px(x, y, c, a); return this; }
  vline(x, y0, y1, c, a = 255) { for (let y = y0; y <= y1; y++) this.px(x, y, c, a); return this; }
  border(c, a = 255) { this.hline(0, 15, 0, c, a); this.hline(0, 15, 15, c, a); this.vline(0, 0, 15, c, a); this.vline(15, 0, 15, c, a); return this; }
  speckle(c, p, amt = 0.1) { for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) if (this.r() < p) this.px(x, y, shade(c, 1 + (this.r() - 0.5) * 2 * amt)); return this; }
  line(x0, y0, x1, y1, c, a = 255) {
    const n = Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0), 1);
    for (let i = 0; i <= n; i++) this.px(Math.round(x0 + (x1 - x0) * i / n), Math.round(y0 + (y1 - y0) * i / n), c, a);
    return this;
  }
  circle(cx, cy, r, c, filled = true, a = 255) {
    for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
      const d = Math.hypot(x + 0.5 - cx, y + 0.5 - cy);
      if (filled ? d <= r : Math.abs(d - r) < 0.6) this.px(x, y, c, a);
    }
    return this;
  }
  bevel(light = 1.18, dark = 0.72) {
    for (let i = 0; i < S; i++) {
      this.mul(i, 0, light); this.mul(0, i, light); this.mul(i, 15, dark); this.mul(15, i, dark);
    }
    return this;
  }
  mul(x, y, f) { const i = (y * S + x) * 4; this.d[i] *= f; this.d[i + 1] *= f; this.d[i + 2] *= f; }
}

// --------------------------------------------------------------------------- material painters
const P = {};
const C = (hex) => hexToRgb(hex);

function stoneLike(t, base, opt = {}) {
  t.noise(base, opt.amt ?? 0.1);
  const blot = opt.blot ?? 6;
  for (let k = 0; k < blot; k++) {
    const cx = t.r.int(0, 15), cy = t.r.int(0, 15), rr = t.r.range(1, 2.6), f = t.r.range(0.82, 1.12);
    for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) if (Math.hypot(x - cx, y - cy) < rr) t.mul(x, y, f);
  }
  if (opt.cracks) for (let k = 0; k < opt.cracks; k++) {
    let x = t.r.int(0, 15), y = t.r.int(0, 15);
    for (let s = 0; s < 6; s++) { t.px(x, y, shade(base, 0.55)); x += t.r.int(-1, 1); y += t.r.int(0, 1); }
  }
  return t;
}

function cobble(t, base, mortar, cells = 7) {
  const pts = [];
  for (let i = 0; i < cells; i++) pts.push([t.r.range(0, 16), t.r.range(0, 16), t.r.range(0.8, 1.15)]);
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    let best = 1e9, second = 1e9, bi = 0;
    for (let i = 0; i < pts.length; i++) {
      for (const ox of [-16, 0, 16]) for (const oy of [-16, 0, 16]) {
        const d = Math.hypot(x - pts[i][0] - ox, y - pts[i][1] - oy);
        if (d < best) { second = best; best = d; bi = i; } else if (d < second) second = d;
      }
    }
    if (second - best < 1.1) t.px(x, y, shade(mortar, 0.9 + t.r() * 0.2));
    else t.px(x, y, shade(base, pts[bi][2] * (1 + (t.r() - 0.5) * 0.14) * (1 - best * 0.025)));
  }
  return t;
}

function bricks(t, base, mortar, bh = 4, bw = 8) {
  t.fill(mortar);
  for (let row = 0; row < S / bh; row++) {
    const off = (row % 2) * (bw / 2);
    for (let b = -1; b < S / bw + 1; b++) {
      const x0 = b * bw + off, f = t.r.range(0.82, 1.15);
      for (let y = row * bh; y < row * bh + bh - 1; y++) for (let x = x0; x < x0 + bw - 1; x++) {
        if (x >= 0 && x < S) t.px(x, y, shade(base, f * (1 + (t.r() - 0.5) * 0.16)));
      }
    }
  }
  return t;
}

function planks(t, base) {
  for (let p = 0; p < 4; p++) {
    const f = t.r.range(0.88, 1.1), end = t.r.int(2, 13);
    for (let y = p * 4; y < p * 4 + 4; y++) for (let x = 0; x < S; x++) {
      let c = shade(base, f * (1 + (t.r() - 0.5) * 0.1));
      if (y === p * 4 + 3) c = shade(base, 0.62);
      if (x === end && p % 2 === 0) c = shade(base, 0.7);
      if (t.r() < 0.06) c = shade(c, 0.85);
      t.px(x, y, c);
    }
    // grain
    for (let k = 0; k < 3; k++) { const gy = p * 4 + t.r.int(0, 2), gx = t.r.int(0, 10); t.hline(gx, gx + t.r.int(2, 5), gy, shade(base, 0.8)); }
  }
  return t;
}

function logSide(t, bark) {
  for (let x = 0; x < S; x++) {
    const f = 0.8 + 0.3 * Math.abs(Math.sin(x * 1.7 + t.r() * 2));
    for (let y = 0; y < S; y++) t.px(x, y, shade(bark, f * (1 + (t.r() - 0.5) * 0.18)));
  }
  for (let k = 0; k < 5; k++) { const x = t.r.int(0, 15), y = t.r.int(0, 13); t.vline(x, y, y + t.r.int(1, 3), shade(bark, 0.6)); }
  return t;
}

function logTop(t, wood, bark) {
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const d = Math.hypot(x - 7.5, y - 7.5);
    let c = d > 6.8 ? shade(bark, 0.95 + t.r() * 0.1) : shade(wood, (Math.floor(d) % 2 ? 0.9 : 1.05) * (1 + (t.r() - 0.5) * 0.06));
    t.px(x, y, c);
  }
  return t;
}

function leaves(t, base, holes = 0.18) {
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    if (t.r() < holes) { t.px(x, y, [0, 0, 0], 0); continue; }
    t.px(x, y, shade(base, 0.75 + t.r() * 0.5));
  }
  return t;
}

function plantCross(t, stem, opts = {}) {
  t.clearAll();
  const blades = opts.blades ?? 7;
  for (let k = 0; k < blades; k++) {
    let x = t.r.int(2, 13), y = 15;
    const h = t.r.int(opts.minH ?? 6, opts.maxH ?? 14), lean = t.r.range(-0.4, 0.4);
    for (let i = 0; i < h; i++) {
      t.px(Math.round(x + lean * i), y - i, shade(stem, 0.75 + t.r() * 0.45));
    }
  }
  return t;
}

const WOOD = { oak: ['#a8834e', '#6b5233'], birch: ['#d4c48c', '#d8d4c8'], pine: ['#7a5a36', '#4a3826'], jungle: ['#a8764e', '#5a4a26'],
  acacia: ['#b8603a', '#6a6058'], dark: ['#4a3420', '#3a2a18'], dead: ['#8a7a68', '#6a5e50'] };
const LEAF = { oak: '#4a8a2e', birch: '#6a9a3c', pine: '#2e5a34', jungle: '#3a9a26', acacia: '#7a9a2a', dark: '#2a5a1e', blossom: '#f0a8c8', autumn: '#d0702a' };
const NAMED = { red: '#a02722', blue: '#35399d', green: '#546d1b', white: '#eaecec', purple: '#792aac', straw: '#c8a85a', beige: '#d8c8a8',
  dark: '#2a2c30', gray: '#7a7c80', stained: '#8a8478', cream: '#eee0c0', dirty: '#9a907a', ochre: '#c89a4a', rose: '#d8a0a0',
  sage: '#9ab08a', sky: '#a0c0d8', shingle: '#5a4a3a', slate: '#4a5058', terracotta: '#b0583a', tin: '#8a9098' };

function colorParam(p, fallback) {
  if (!p) return C(fallback);
  if (p[0] === '#') return C(p);
  return C(NAMED[p] || fallback);
}

P.stone = (t) => stoneLike(t, C('#7d7d80'), { cracks: 1 });
// the waypoint: dark dressed stone with a glowing blue rune
P.waypoint_top = (t) => { stoneLike(t, C('#4e5360'), { amt: 0.06 }); t.circle(8, 8, 6, C('#3f9cff'), false); t.circle(8, 8, 3, C('#a6dcff'), false); t.px(8, 8, C('#e8f6ff')); t.px(7, 7, C('#e8f6ff')); t.border(C('#2e323c')); return t; };
P.waypoint_side = (t) => { stoneLike(t, C('#4e5360'), { amt: 0.06 }); t.vline(7, 3, 12, C('#3f9cff')); t.vline(8, 3, 12, C('#a6dcff')); t.hline(5, 10, 6, C('#3f9cff')); t.hline(5, 10, 9, C('#3f9cff')); t.border(C('#2e323c')); return t; };
P.waypoint_bottom = (t) => { stoneLike(t, C('#43474f'), { amt: 0.08 }); t.border(C('#2e323c')); return t; };
P.deepslate = (t) => { stoneLike(t, C('#4a4a52'), { amt: 0.08 }); for (let y = 0; y < S; y += 3) t.hline(0, 15, y, shade(C('#4a4a52'), 0.8), 255); return t; };
P.bedrock = (t) => stoneLike(t, C('#3a3a3e'), { amt: 0.35, blot: 10 });
P.cobblestone = (t) => cobble(t, C('#848484'), C('#4a4a4a'));
P.mossy_cobblestone = (t) => { cobble(t, C('#7a7d74'), C('#3e4a3a')); t.speckle(C('#4a7a30'), 0.25); return t; };
P.granite = (t) => { stoneLike(t, C('#a0705a'), { amt: 0.14 }); t.speckle(C('#d8b0a0'), 0.08); t.speckle(C('#5a3a30'), 0.08); return t; };
P.polished_granite = (t) => { t.noise(C('#a8786a'), 0.05); t.speckle(C('#c8988a'), 0.1); t.bevel(); return t; };
P.marble = (t) => {
  t.noise(C('#e8e6e0'), 0.03);
  for (let k = 0; k < 3; k++) { let x = t.r.int(0, 15), y = 0; while (y < 16) { t.px(x, y, C('#a8a8b0')); x += t.r.int(-1, 1); y++; } }
  return t;
};
P.marble_tiles = (t) => { P.marble(t); t.hline(0, 15, 7, C('#c0c0c8')); t.vline(7, 0, 15, C('#c0c0c8')); t.border(C('#b8b8c0')); return t; };
P.limestone = (t) => stoneLike(t, C('#c8c0a0'), { amt: 0.06, cracks: 1 });
P.basalt_side = (t) => { t.noise(C('#3e3e44'), 0.1); for (let x = 0; x < S; x += 4) t.vline(x, 0, 15, C('#2a2a2e')); return t; };
P.basalt_top = (t) => { t.noise(C('#45454a'), 0.12); t.circle(8, 8, 5, C('#38383c'), false); return t; };
P.sandstone_side = (t) => { t.noise(C('#d8c890'), 0.05); t.hline(0, 15, 4, C('#c8b880')); t.hline(0, 15, 11, C('#c0b078')); return t; };
P.sandstone_top = (t) => t.noise(C('#e0d098'), 0.06);
P.sandstone_bricks = (t) => bricks(t, C('#d8c890'), C('#a89868'), 8, 16);
P.obsidian = (t) => { t.noise(C('#1a1024'), 0.25); t.speckle(C('#4a2a6a'), 0.12); return t; };
P.gravel = (t) => { t.noise(C('#7a7470'), 0.1); for (let k = 0; k < 14; k++) t.circle(t.r.range(0, 16), t.r.range(0, 16), t.r.range(0.8, 1.6), shade(C('#8a8480'), t.r.range(0.7, 1.25))); return t; };
P.sand = (t) => { t.noise(C('#dccf9c'), 0.07); t.speckle(C('#c8b880'), 0.1); return t; };
P.red_sand = (t) => { t.noise(C('#c0602a'), 0.08); t.speckle(C('#a04a1a'), 0.1); return t; };
P.dirt = (t) => { t.noise(C('#7a5a3a'), 0.14); t.speckle(C('#5a4028'), 0.12); t.speckle(C('#9a7a58'), 0.05); return t; };
P.coarse_dirt = (t) => { P.dirt(t); t.speckle(C('#8a8478'), 0.12); return t; };
P.mud = (t) => { t.noise(C('#4a3a2e'), 0.1); t.speckle(C('#3a2c22'), 0.2); return t; };
P.clay = (t) => { t.noise(C('#9aa0ae'), 0.05); return t; };
P.peat = (t) => { t.noise(C('#3a2a1e'), 0.12); t.speckle(C('#5a4a2a'), 0.08); return t; };
P.ash = (t) => { t.noise(C('#6a6866'), 0.1); t.speckle(C('#3a3836'), 0.1); return t; };
P.cracked_earth = (t) => {
  t.noise(C('#a8885a'), 0.06);
  for (let k = 0; k < 5; k++) { let x = t.r.int(0, 15), y = t.r.int(0, 15); for (let s = 0; s < 9; s++) { t.px(x, y, C('#5a4028')); if (t.r() < 0.5) x += t.r() < 0.5 ? 1 : -1; else y += t.r() < 0.5 ? 1 : -1; } }
  return t;
};
P.snow_block = (t) => { t.noise(C('#f4f8fc'), 0.03); t.speckle(C('#dce6f0'), 0.1); return t; };
P.ice = (t) => { t.noise(C('#a8c8f0'), 0.04, 200); for (let k = 0; k < 4; k++) { const x = t.r.int(0, 12); t.line(x, t.r.int(0, 8), x + 3, t.r.int(8, 15), C('#e0f0ff'), 220); } return t; };
P.packed_ice = (t) => { t.noise(C('#90b0e0'), 0.05); t.speckle(C('#c8e0ff'), 0.1); return t; };
P.grass_top = (t) => { t.noise(C('#5d9a3a'), 0.13); t.speckle(C('#4a8030'), 0.2); t.speckle(C('#78b050'), 0.08); return t; };
P.grass_side = (t) => {
  P.dirt(t);
  for (let x = 0; x < S; x++) { const h = 3 + (t.r() < 0.4 ? 1 : 0) + (t.r() < 0.2 ? 1 : 0); for (let y = 0; y < h; y++) t.px(x, y, shade(C('#5d9a3a'), 0.85 + t.r() * 0.3)); }
  return t;
};
P.dry_grass_top = (t) => { t.noise(C('#a8a050'), 0.12); t.speckle(C('#8a8040'), 0.2); return t; };
P.dry_grass_side = (t) => { P.dirt(t); for (let x = 0; x < S; x++) { const h = 3 + (t.r() < 0.4 ? 1 : 0); for (let y = 0; y < h; y++) t.px(x, y, shade(C('#a8a050'), 0.85 + t.r() * 0.3)); } return t; };
P.podzol_top = (t) => { t.noise(C('#6a4a2a'), 0.12); t.speckle(C('#8a6a30'), 0.2); t.speckle(C('#4a3a1a'), 0.15); return t; };
P.podzol_side = (t) => { P.dirt(t); for (let x = 0; x < S; x++) for (let y = 0; y < 3; y++) t.px(x, y, shade(C('#6a4a2a'), 0.85 + t.r() * 0.3)); return t; };
P.mycelium_top = (t) => { t.noise(C('#7a6a78'), 0.1); t.speckle(C('#a898a8'), 0.15); return t; };
P.mycelium_side = (t) => { P.dirt(t); for (let x = 0; x < S; x++) for (let y = 0; y < 3; y++) t.px(x, y, shade(C('#7a6a78'), 0.85 + t.r() * 0.3)); return t; };
P.path_top = (t) => { t.noise(C('#9a7e50'), 0.1); t.speckle(C('#7a6040'), 0.15); return t; };
P.path_side = (t) => { P.dirt(t); for (let x = 0; x < S; x++) t.px(x, 0, C('#9a7e50')); return t; };
P.farmland_top = (t) => { t.noise(C('#5a3e24'), 0.1); for (let y = 1; y < S; y += 4) t.hline(0, 15, y, C('#3e2a18')); return t; };
P.moss_block = (t) => { t.noise(C('#4a7a2e'), 0.15); t.speckle(C('#3a6a22'), 0.2); return t; };
P.crystal = (t) => {
  t.fill(C('#40c8e0'), 230);
  for (let k = 0; k < 6; k++) t.line(t.r.int(0, 15), t.r.int(0, 15), t.r.int(0, 15), t.r.int(0, 15), C('#c0f8ff'));
  t.speckle(C('#1a8aa8'), 0.15);
  return t;
};
P.slag = (t) => { t.noise(C('#3a3430'), 0.2); t.speckle(C('#6a3a20'), 0.1); return t; };
P.bone_side = (t) => { t.noise(C('#e0dcc8'), 0.05); for (let x = 2; x < S; x += 5) t.vline(x, 0, 15, C('#c8c4b0')); return t; };
P.bone_top = (t) => { t.noise(C('#e0dcc8'), 0.05); t.circle(8, 8, 3, C('#b8b4a0')); return t; };
P.lava = (t) => {
  t.noise(C('#e05010'), 0.15);
  for (let k = 0; k < 7; k++) t.circle(t.r.range(0, 16), t.r.range(0, 16), t.r.range(1, 3), shade(C('#ffb020'), t.r.range(0.9, 1.15)));
  t.speckle(C('#802000'), 0.06);
  return t;
};
P.water = (t) => {
  t.noise(C('#3a6ac8'), 0.06, 170);
  for (let k = 0; k < 6; k++) { const y = t.r.int(0, 15), x = t.r.int(0, 12); t.hline(x, x + t.r.int(2, 4), y, C('#7aa8f0'), 190); }
  return t;
};
P.ore = (t, p) => {
  P.stone(t);
  const c = C(p || '#cccccc');
  for (let k = 0; k < 4; k++) {
    const cx = t.r.int(2, 13), cy = t.r.int(2, 13);
    for (let j = 0; j < 4; j++) {
      const x = cx + t.r.int(-1, 1), y = cy + t.r.int(-1, 1);
      t.px(x, y, shade(c, 0.85 + t.r() * 0.3));
      t.px(x + 1, y, shade(c, 0.6));
    }
  }
  return t;
};

// wood
P.planks = (t, p) => planks(t, C((WOOD[p] || WOOD.oak)[0]));
P.log_side = (t, p) => {
  const w = WOOD[p] || WOOD.oak;
  if (p === 'birch') {
    t.noise(C('#e0dccc'), 0.04);
    for (let k = 0; k < 7; k++) { const x = t.r.int(0, 13), y = t.r.int(0, 15); t.hline(x, x + t.r.int(1, 3), y, C('#2a2a26')); }
    return t;
  }
  return logSide(t, C(w[1]));
};
P.log_top = (t, p) => { const w = WOOD[p] || WOOD.oak; return logTop(t, C(w[0]), C(w[1])); };
P.leaves = (t, p) => leaves(t, C(LEAF[p] || LEAF.oak), p === 'pine' ? 0.1 : 0.18);

// built surfaces
P.bricks = (t) => bricks(t, C('#9a4a3a'), C('#b0a898'));
P.dirty_bricks = (t) => { bricks(t, C('#6a3a2e'), C('#6a645a')); t.speckle(C('#2a2420'), 0.12); return t; };
P.stone_bricks = (t) => bricks(t, C('#7e7e80'), C('#58585a'), 8, 16);
P.cracked_stone_bricks = (t) => { P.stone_bricks(t); for (let k = 0; k < 3; k++) { let x = t.r.int(0, 15), y = t.r.int(0, 15); for (let s = 0; s < 7; s++) { t.px(x, y, C('#38383a')); x += t.r.int(-1, 1); y += 1; } } return t; };
P.mossy_stone_bricks = (t) => { P.stone_bricks(t); t.speckle(C('#4a7a30'), 0.22); return t; };
P.cobble_road = (t) => cobble(t, C('#76726c'), C('#3a3632'), 9);
P.asphalt = (t) => { t.noise(C('#2e2e30'), 0.12); t.speckle(C('#4a4a4c'), 0.08); return t; };
P.asphalt_line = (t, p) => { P.asphalt(t); t.rect(7, 0, 8, 15, shade(C(p || '#e8e8e8'), 0.95)); t.speckle(C('#3a3a3c'), 0.05); return t; };
P.sidewalk = (t) => { t.noise(C('#a8a8a4'), 0.05); t.hline(0, 15, 0, C('#7a7a78')); t.vline(0, 0, 15, C('#7a7a78')); return t; };
P.concrete = (t, p) => { const c = colorParam(p, '#8a8a8a'); t.noise(c, 0.04); if (p === 'stained') t.speckle(C('#5a5040'), 0.15); return t; };
P.plaster = (t, p) => {
  const c = colorParam(p, '#e8e0d0');
  t.noise(c, 0.05);
  if (p === 'dirty') { t.speckle(C('#6a6050'), 0.18); t.vary(0.1); }
  if (t.r() < 0.5) { let x = t.r.int(2, 13), y = t.r.int(0, 6); for (let s = 0; s < 6; s++) { t.px(x, y, shade(c, 0.75)); x += t.r.int(-1, 1); y++; } }
  return t;
};
P.terracotta = (t, p) => { t.noise(colorParam(p, '#a05a3c'), 0.06); return t; };
P.roof = (t, p) => {
  const c = colorParam(p, '#8a3a2a');
  for (let row = 0; row < 4; row++) {
    const off = (row % 2) * 2;
    for (let y = row * 4; y < row * 4 + 4; y++) for (let x = 0; x < S; x++) {
      const tile = Math.floor((x + off) / 4);
      let f = 0.9 + ((tile * 7 + row * 3) % 5) * 0.04;
      if (y === row * 4 + 3) f *= 0.65;
      if ((x + off) % 4 === 0) f *= 0.8;
      t.px(x, y, shade(c, f * (1 + (t.r() - 0.5) * 0.08)));
    }
  }
  if (p === 'tin') for (let x = 1; x < S; x += 3) t.vline(x, 0, 15, shade(c, 1.2));
  return t;
};
P.thatch = (t) => { for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) t.px(x, y, shade(C('#b8984a'), 0.75 + 0.35 * Math.abs(Math.sin(x * 2.1 + y * 0.3)) + (t.r() - 0.5) * 0.15)); for (let y = 3; y < S; y += 5) t.hline(0, 15, y, C('#7a6030')); return t; };
P.ceramic_tiles = (t) => { t.noise(C('#e8e8e4'), 0.03); for (let i = 0; i < S; i += 4) { t.hline(0, 15, i, C('#b0b0b0')); t.vline(i, 0, 15, C('#b0b0b0')); } return t; };
P.checker_tiles = (t) => { for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) t.px(x, y, ((x >> 3) + (y >> 3)) % 2 ? shade(C('#1e1e22'), 1 + (t.r() - 0.5) * 0.1) : shade(C('#e8e4dc'), 1 + (t.r() - 0.5) * 0.05)); return t; };
P.parquet = (t) => {
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const blk = ((x >> 2) + (y >> 2)) % 2;
    const c = shade(C('#9a6a3a'), (blk ? 0.92 : 1.06) * (1 + (t.r() - 0.5) * 0.1));
    t.px(x, y, (blk ? x % 4 === 0 : y % 4 === 0) ? shade(c, 0.7) : c);
  }
  return t;
};
P.porcelain = (t) => { t.noise(C('#f4f4f0'), 0.02); t.bevel(1.02, 0.85); return t; };
P.terrazzo = (t) => { t.noise(C('#d8d4cc'), 0.03); t.speckle(C('#8a6a5a'), 0.08); t.speckle(C('#5a6a7a'), 0.06); t.speckle(C('#f0f0f0'), 0.08); return t; };
P.adobe = (t) => { t.noise(C('#c89a6a'), 0.06); t.speckle(C('#a87a4a'), 0.08); return t; };
P.timber_frame = (t) => { P.plaster(t, 'cream'); const w = C('#4a3220'); t.rect(0, 0, 15, 1, w); t.rect(0, 14, 15, 15, w); t.rect(0, 0, 1, 15, w); t.rect(14, 0, 15, 15, w); return t; };
P.timber_cross = (t) => { P.timber_frame(t); const w = C('#4a3220'); t.line(1, 1, 14, 14, w); t.line(2, 1, 14, 13, w); t.line(14, 1, 1, 14, w); t.line(13, 1, 1, 13, w); return t; };
P.column_side = (t) => { t.noise(C('#d8d4c8'), 0.03); for (let x = 1; x < S; x += 3) t.vline(x, 0, 15, C('#a8a49a')); return t; };
P.column_top = (t) => { t.noise(C('#d8d4c8'), 0.03); t.circle(8, 8, 6.5, C('#b8b4aa'), false); return t; };
P.chimney_top = (t) => { bricks(t, C('#8a4a3a'), C('#9a948a')); t.rect(4, 4, 11, 11, C('#141210')); return t; };
P.smokestack = (t) => { bricks(t, C('#5a3a30'), C('#4a4440')); t.speckle(C('#1a1a1a'), 0.15); return t; };
P.metal_plate = (t) => { t.noise(C('#7a8088'), 0.04); t.border(C('#5a6068')); for (const [x, y] of [[2, 2], [13, 2], [2, 13], [13, 13]]) { t.px(x, y, C('#c8ccd0')); t.px(x + 1, y + 1, C('#3a4048')); } return t; };
P.metal_grate = (t) => { t.clearAll(); for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) if (x % 4 === 0 || y % 4 === 0) t.px(x, y, shade(C('#6a7078'), 0.85 + t.r() * 0.3)); return t; };
P.rusted_iron = (t) => { t.noise(C('#8a4a2a'), 0.15); t.speckle(C('#5a2a14'), 0.2); t.speckle(C('#b8703a'), 0.1); t.border(C('#4a2a18')); return t; };
P.iron_block = (t) => { t.noise(C('#d0d0d4'), 0.03); t.bevel(); t.hline(2, 13, 5, C('#b0b0b4')); t.hline(2, 13, 10, C('#b0b0b4')); return t; };
P.gold_block = (t) => { t.noise(C('#f0c830'), 0.05); t.bevel(1.2, 0.75); t.speckle(C('#fff0a0'), 0.05); return t; };
P.copper_block = (t) => { t.noise(C('#c87048'), 0.06); t.bevel(); return t; };
P.oxidized_copper = (t) => { t.noise(C('#5aa88a'), 0.08); t.speckle(C('#3a8a6a'), 0.15); t.bevel(); return t; };
P.brass_block = (t) => { t.noise(C('#c8a048'), 0.05); t.bevel(1.2, 0.7); return t; };
P.gear_block = (t) => {
  t.noise(C('#4a4a50'), 0.05);
  const g = C('#c8a048');
  t.circle(8, 8, 5.5, g); t.circle(8, 8, 2.2, C('#2a2a2e'));
  for (let k = 0; k < 8; k++) { const a = k * Math.PI / 4; t.rect(Math.round(8 + Math.cos(a) * 6.3) - 1, Math.round(8 + Math.sin(a) * 6.3) - 1, Math.round(8 + Math.cos(a) * 6.3), Math.round(8 + Math.sin(a) * 6.3), g); }
  return t;
};
P.pipe_side = (t) => { for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) t.px(x, y, shade(C('#8a6a48'), 0.7 + 0.5 * Math.sin((y / 15) * Math.PI))); for (let x = 3; x < S; x += 6) t.vline(x, 0, 15, C('#5a4028')); return t; };
P.pipe_end = (t) => { t.noise(C('#8a6a48'), 0.05); t.circle(8, 8, 3, C('#1a1410')); return t; };
P.steel_beam = (t) => { t.noise(C('#5a6068'), 0.05); t.rect(0, 0, 15, 2, C('#4a5058')); t.rect(0, 13, 15, 15, C('#4a5058')); for (let x = 2; x < S; x += 5) t.px(x, 1, C('#a0a8b0')); return t; };
P.steel_beam_end = (t) => { t.noise(C('#3a4048'), 0.05); t.rect(1, 1, 14, 3, C('#6a7078')); t.rect(1, 12, 14, 14, C('#6a7078')); t.rect(6, 1, 9, 14, C('#6a7078')); return t; };
P.boiler_side = (t) => { t.noise(C('#5a4a3a'), 0.08); for (let y = 2; y < S; y += 5) t.hline(0, 15, y, C('#3a2a1a')); for (let x = 1; x < S; x += 4) t.px(x, 2, C('#c8a060')); return t; };
P.boiler_front = (t) => { P.boiler_side(t); t.rect(4, 7, 11, 13, C('#1a1010')); t.rect(5, 9, 10, 12, C('#e06010')); t.speckle(C('#ffb030'), 0.02); t.circle(8, 4, 2, C('#d8d0c0')); return t; };
P.boiler_top = (t) => { t.noise(C('#4a3a2a'), 0.08); t.circle(8, 8, 3, C('#2a2018')); return t; };
P.glass = (t) => { t.clearAll(); t.border(C('#d8e8f0'), 255); t.line(3, 4, 6, 1, C('#ffffff'), 200); t.line(4, 6, 8, 2, C('#ffffff'), 150); for (let y = 1; y < 15; y++) for (let x = 1; x < 15; x++) t.px(x, y, C('#c8e0f0'), 28); return t; };
P.glass_tinted = (t) => { t.fill(C('#2a2a34'), 150); t.border(C('#1a1a20')); return t; };
P.glass_blue = (t) => { t.fill(C('#5a8ad0'), 120); t.border(C('#3a5a90')); t.line(3, 4, 6, 1, C('#e0f0ff'), 200); return t; };
P.stained_glass = (t) => {
  const cols = ['#c03030', '#3050c0', '#e0c030', '#30a050', '#9040c0'].map(C);
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) t.px(x, y, cols[((x >> 2) * 3 + (y >> 2) * 7 + ((x + y) >> 3)) % cols.length], 170);
  for (let i = 0; i < S; i += 4) { t.hline(0, 15, i, C('#1a1a1a')); t.vline(i, 0, 15, C('#1a1a1a')); }
  return t;
};
P.window_frame = (t) => { t.clearAll(); const w = C('#5a4028'); t.rect(0, 0, 15, 1, w); t.rect(0, 14, 15, 15, w); t.rect(0, 0, 1, 15, w); t.rect(14, 0, 15, 15, w); t.rect(7, 0, 8, 15, w); t.rect(0, 7, 15, 8, w); for (let y = 2; y < 14; y++) for (let x = 2; x < 14; x++) if (x < 7 || x > 8) if (y < 7 || y > 8) t.px(x, y, C('#c8e0f0'), 40); return t; };
P.iron_bars = (t) => { t.clearAll(); for (let x = 1; x < S; x += 4) t.vline(x, 0, 15, C('#5a5a60')); t.hline(0, 15, 1, C('#4a4a50')); t.hline(0, 15, 14, C('#4a4a50')); return t; };
P.neon = (t, p) => { t.noise(C('#141418'), 0.05); const c = C(p || '#3cf0ff'); t.rect(2, 3, 13, 4, c); t.rect(2, 11, 13, 12, c); t.rect(2, 3, 3, 12, c); t.rect(12, 3, 13, 12, c); return t; };
P.lamp_block = (t) => { t.noise(C('#ffe8a0'), 0.04); t.border(C('#8a7040')); t.hline(1, 14, 7, C('#d8b870')); t.vline(7, 1, 14, C('#d8b870')); return t; };
P.lamp_top = (t) => { t.noise(C('#3a3a3e'), 0.05); t.rect(4, 4, 11, 11, C('#ffe8a0')); return t; };
P.lamp_post = (t) => { t.noise(C('#2a2a2e'), 0.08); t.vline(7, 0, 15, C('#4a4a50')); return t; };
P.scrap_heap = (t) => { t.noise(C('#5a5048'), 0.25); t.speckle(C('#8a4a2a'), 0.2); t.speckle(C('#9aa0a8'), 0.1); return t; };
P.sail = (t) => { t.noise(C('#e8e0c8'), 0.04); for (let y = 3; y < S; y += 5) t.hline(0, 15, y, C('#c8c0a8')); return t; };
P.hay_side = (t) => { for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) t.px(x, y, shade(C('#c8a840'), 0.8 + 0.3 * Math.abs(Math.sin(x * 2.3 + t.r())))); t.hline(0, 15, 3, C('#7a5a20')); t.hline(0, 15, 12, C('#7a5a20')); return t; };
P.hay_top = (t) => { t.noise(C('#c8a840'), 0.15); return t; };
P.melon_side = (t) => { for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) t.px(x, y, (x % 4 < 2) ? shade(C('#4a8a2a'), 0.9 + t.r() * 0.2) : shade(C('#7ab040'), 0.9 + t.r() * 0.2)); return t; };
P.melon_top = (t) => { t.noise(C('#5a9a32'), 0.1); t.circle(8, 8, 1.5, C('#6a4a20')); return t; };
P.pumpkin_side = (t) => { for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) t.px(x, y, shade(C('#e08020'), (x % 4 === 0 ? 0.75 : 1) * (0.9 + t.r() * 0.15))); return t; };
P.pumpkin_top = (t) => { t.noise(C('#d07018'), 0.08); t.rect(7, 6, 8, 9, C('#5a7a2a')); return t; };
P.cactus_side = (t) => { t.noise(C('#3a7a2a'), 0.1); for (let x = 2; x < S; x += 4) t.vline(x, 0, 15, C('#2a5a1e')); for (let k = 0; k < 8; k++) t.px(t.r.int(0, 15), t.r.int(0, 15), C('#e8e0a0')); return t; };
P.cactus_top = (t) => { t.noise(C('#4a8a32'), 0.08); t.circle(8, 8, 6, C('#3a6a26'), false); return t; };
P.beehive_side = (t) => { planks(t, C('#c8a05a')); return t; };
P.beehive_top = (t) => { t.noise(C('#d0a860'), 0.08); t.border(C('#8a6a30')); return t; };
P.beehive_front = (t) => { P.beehive_side(t); t.rect(5, 7, 10, 10, C('#2a1a0a')); return t; };
P.dummy_side = (t) => { t.noise(C('#c8a850'), 0.15); t.circle(8, 8, 5, C('#c02020'), false); t.circle(8, 8, 2, C('#c02020')); return t; };

// wool, cloth, furniture
P.wool = (t, p) => { const c = colorParam(p, '#e8e8e8'); t.noise(c, 0.07); for (let k = 0; k < 10; k++) { const x = t.r.int(0, 14), y = t.r.int(0, 15); t.px(x, y, shade(c, 0.82)); t.px(x + 1, y, shade(c, 1.1)); } return t; };
P.table_cloth = (t) => { t.noise(C('#e8e0d0'), 0.03); t.border(C('#a02722')); t.hline(0, 15, 2, C('#a02722')); return t; };
P.sofa = (t) => { t.noise(C('#6a2a3a'), 0.06); for (let x = 3; x < S; x += 5) for (let y = 3; y < S; y += 5) t.px(x, y, C('#3a1a22')); return t; };
P.bed = (t, p) => {
  const c = p === 'straw' ? C('#c8a85a') : colorParam(p, '#a02722');
  t.noise(c, 0.06);
  t.rect(0, 0, 15, 4, C('#f0ece4')); t.hline(0, 15, 5, shade(c, 0.7));
  for (let x = 0; x < S; x += 4) t.vline(x, 6, 15, shade(c, 0.88));
  return t;
};
P.chest_side = (t) => { planks(t, C('#9a6a36')); t.border(C('#4a3018')); return t; };
P.chest_top = (t) => { planks(t, C('#9a6a36')); t.border(C('#4a3018')); return t; };
P.chest_front = (t) => { P.chest_side(t); t.hline(0, 15, 6, C('#3a2410')); t.rect(7, 5, 8, 8, C('#c8b070')); return t; };
P.barrel_side = (t) => { for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) t.px(x, y, shade(C('#8a5a30'), (x % 4 === 0 ? 0.75 : 1) * (0.9 + t.r() * 0.15))); t.hline(0, 15, 2, C('#4a4a4e')); t.hline(0, 15, 13, C('#4a4a4e')); return t; };
P.barrel_top = (t) => { logTop(t, C('#9a6a3a'), C('#4a4a4e')); return t; };
P.crate = (t) => { planks(t, C('#a8824e')); const w = C('#6a4a26'); t.rect(0, 0, 15, 1, w); t.rect(0, 14, 15, 15, w); t.rect(0, 0, 1, 15, w); t.rect(14, 0, 15, 15, w); t.line(1, 14, 14, 1, w); return t; };
P.bookshelf = (t) => {
  planks(t, C('#8a6038'));
  const cols = ['#8a2020', '#204a8a', '#2a6a2a', '#8a6a20', '#5a2a6a', '#3a3a3a', '#a05a20'].map(C);
  for (const row of [1, 9]) {
    let x = 1;
    while (x < 15) { const w = t.r.int(1, 2), h = t.r.int(4, 6), c = t.r.pick(cols); t.rect(x, row + 6 - h, x + w - 1, row + 5, c); t.px(x, row + 6 - h, shade(c, 1.3)); x += w; }
  }
  return t;
};
P.books_pile = (t) => { t.clearAll(); const cols = ['#8a2020', '#204a8a', '#2a6a2a', '#8a6a20'].map(C); let y = 15; for (let k = 0; k < 4; k++) { const x0 = t.r.int(2, 5), x1 = t.r.int(10, 13); t.rect(x0, y - 2, x1, y, cols[k]); t.hline(x0, x1, y - 1, C('#e8e0c8')); y -= 3; } return t; };
P.counter_front = (t) => { planks(t, C('#7a5030')); t.rect(0, 0, 15, 2, C('#5a3a20')); t.rect(3, 5, 12, 12, shade(C('#7a5030'), 0.8)); return t; };
P.counter_side = (t) => { planks(t, C('#7a5030')); t.rect(0, 0, 15, 2, C('#5a3a20')); return t; };
P.counter_top = (t) => { t.noise(C('#6a4a2a'), 0.05); t.bevel(); return t; };
P.shop_counter_side = (t) => { planks(t, C('#8a5a30')); t.rect(0, 0, 15, 2, C('#3a2a18')); t.rect(2, 5, 13, 13, C('#c8b070')); t.rect(3, 6, 12, 12, C('#8a5a30')); return t; };
P.desk_side = (t) => { planks(t, C('#6a4428')); t.rect(2, 4, 13, 7, shade(C('#6a4428'), 0.75)); t.px(8, 5, C('#c8b070')); return t; };
P.desk_top = (t) => { t.noise(C('#5a3a22'), 0.05); t.rect(3, 4, 10, 10, C('#e8e0c8')); t.line(4, 6, 9, 6, C('#404040')); t.line(4, 8, 8, 8, C('#404040')); return t; };
P.dresser_front = (t) => { planks(t, C('#7a5030')); for (const y of [1, 6, 11]) { t.rect(1, y, 14, y + 3, shade(C('#7a5030'), 0.85)); t.px(7, y + 1, C('#d8c070')); t.px(8, y + 1, C('#d8c070')); } return t; };
P.wardrobe_front = (t) => { planks(t, C('#6a4428')); t.vline(7, 0, 15, C('#3a2414')); t.vline(8, 0, 15, C('#3a2414')); t.px(6, 8, C('#d8c070')); t.px(9, 8, C('#d8c070')); t.border(C('#4a2e18')); return t; };
P.keg_front = (t) => { P.barrel_top(t); t.rect(7, 9, 8, 13, C('#8a8a8e')); return t; };
P.fireplace_front = (t) => { bricks(t, C('#8a4a3a'), C('#9a948a')); t.rect(3, 6, 12, 15, C('#120c08')); t.rect(4, 11, 11, 14, C('#e06010')); for (let k = 0; k < 8; k++) t.px(t.r.int(4, 11), t.r.int(9, 13), C('#ffc040')); return t; };
P.stove_front = (t) => { t.noise(C('#2a2a2e'), 0.06); t.rect(3, 8, 12, 13, C('#141416')); t.rect(4, 10, 11, 12, C('#a03010')); t.border(C('#4a4a50')); t.rect(3, 2, 4, 3, C('#c8c8c8')); t.rect(11, 2, 12, 3, C('#c8c8c8')); return t; };
P.stove_side = (t) => { t.noise(C('#2a2a2e'), 0.06); t.border(C('#4a4a50')); return t; };
P.stove_top = (t) => { t.noise(C('#2a2a2e'), 0.06); t.circle(5, 5, 3, C('#4a4a50'), false); t.circle(11, 11, 3, C('#4a4a50'), false); return t; };
P.sink_top = (t) => { t.noise(C('#e8e8e4'), 0.02); t.rect(3, 3, 12, 12, C('#a8b0b8')); t.circle(8, 8, 1, C('#404048')); t.rect(7, 0, 8, 3, C('#c0c0c8')); return t; };
P.bathtub_top = (t) => { t.noise(C('#f0f0ec'), 0.02); t.rect(2, 2, 13, 13, C('#b8c8d8')); return t; };
P.washtub_top = (t) => { t.noise(C('#7a5a3a'), 0.05); t.circle(8, 8, 6, C('#8aa0b0')); return t; };
P.privy_top = (t) => { planks(t, C('#8a6a40')); t.circle(8, 8, 3, C('#141210')); return t; };
P.clock_front = (t) => { planks(t, C('#5a3a22')); t.circle(8, 8, 6, C('#f0e8d0')); t.circle(8, 8, 6, C('#c8a050'), false); t.line(8, 8, 8, 4, C('#202020')); t.line(8, 8, 11, 9, C('#202020')); return t; };
P.register_front = (t) => { t.noise(C('#4a4a50'), 0.05); t.rect(2, 2, 13, 6, C('#1a3a1a')); t.hline(4, 11, 4, C('#7cff9a')); for (let y = 9; y < 14; y += 2) for (let x = 3; x < 13; x += 3) t.rect(x, y, x + 1, y, C('#c8c8c8')); return t; };
P.register_side = (t) => { t.noise(C('#4a4a50'), 0.05); t.border(C('#2a2a2e')); return t; };
P.register_top = (t) => { t.noise(C('#5a5a60'), 0.05); return t; };
P.terminal_front = (t) => { t.noise(C('#3a3e44'), 0.04); t.rect(2, 2, 13, 10, C('#081208')); for (let y = 3; y < 10; y += 2) t.hline(3, t.r.int(6, 12), y, C('#5aff80')); t.rect(3, 12, 12, 13, C('#2a2e34')); return t; };
P.terminal_side = (t) => { t.noise(C('#3a3e44'), 0.04); for (let y = 3; y < 13; y += 2) t.hline(4, 11, y, C('#2a2e34')); return t; };
P.vending_front = (t) => { t.noise(C('#a02020'), 0.05); t.rect(2, 2, 10, 12, C('#1a1a22')); for (let y = 3; y < 12; y += 3) for (let x = 3; x < 10; x += 2) t.px(x, y, t.r.pick([C('#f0c020'), C('#30a0e0'), C('#e04040'), C('#40c060')])); t.rect(12, 4, 13, 8, C('#c8c8c8')); return t; };
P.vending_side = (t) => { t.noise(C('#a02020'), 0.05); t.border(C('#701010')); return t; };
P.altar_side = (t) => { stoneLike(t, C('#c8c4b8'), { amt: 0.04, blot: 2 }); t.rect(0, 0, 15, 3, C('#8a1a2a')); t.hline(0, 15, 3, C('#d8b040')); return t; };
P.altar_top = (t) => { t.noise(C('#8a1a2a'), 0.05); t.border(C('#d8b040')); t.rect(7, 3, 8, 12, C('#d8b040')); t.rect(4, 6, 11, 7, C('#d8b040')); return t; };
P.lectern_top = (t) => { planks(t, C('#6a4428')); t.rect(2, 3, 13, 12, C('#e8e0c8')); t.vline(7, 3, 12, C('#8a7a5a')); for (let y = 5; y < 12; y += 2) { t.hline(3, 6, y, C('#606060')); t.hline(9, 12, y, C('#606060')); } return t; };
P.statue_front = (t) => { stoneLike(t, C('#b8b4a8'), { amt: 0.05, blot: 3 }); t.circle(8, 4, 2.5, C('#d8d4c8')); t.rect(5, 7, 10, 14, C('#d0ccc0')); t.rect(3, 8, 4, 11, C('#d0ccc0')); t.rect(11, 8, 12, 11, C('#d0ccc0')); return t; };
P.statue_side = (t) => { stoneLike(t, C('#b8b4a8'), { amt: 0.05, blot: 3 }); t.rect(6, 7, 9, 14, C('#d0ccc0')); t.circle(8, 4, 2.2, C('#d8d4c8')); return t; };
P.statue_top = (t) => stoneLike(t, C('#c8c4b8'), { amt: 0.05, blot: 3 });
P.gravestone = (t) => { stoneLike(t, C('#8a8a8c'), { amt: 0.08, cracks: 1 }); t.rect(7, 3, 8, 10, C('#5a5a5c')); t.rect(5, 5, 10, 6, C('#5a5a5c')); return t; };
P.fountain_top = (t) => { stoneLike(t, C('#b0aca4'), { amt: 0.04, blot: 2 }); t.rect(2, 2, 13, 13, C('#4a7ac8')); t.speckle(C('#9ac0f0'), 0.05); return t; };
P.well_top = (t) => { cobble(t, C('#8a8680'), C('#4a4640')); t.circle(8, 8, 4.5, C('#0a1830')); return t; };
P.trough_top = (t) => { planks(t, C('#8a6a40')); t.rect(2, 2, 13, 13, C('#4a7ac8')); return t; };
P.throne_front = (t) => { t.noise(C('#8a1a2a'), 0.06); t.border(C('#e0b840')); t.rect(1, 1, 14, 2, C('#e0b840')); return t; };
P.throne_side = (t) => { t.noise(C('#c09030'), 0.08); t.bevel(); return t; };
P.painting = (t) => {
  const w = C('#8a6a30');
  const sky = hsv(t.r.range(0.5, 0.65), 0.4, 0.85), land = hsv(t.r.range(0.2, 0.35), 0.5, 0.55);
  for (let y = 1; y < 15; y++) for (let x = 1; x < 15; x++) {
    const hz = 8 + Math.round(Math.sin(x * 0.7 + t.r() * 0.3) * 1.5);
    t.px(x, y, y < hz ? shade(sky, 1 + (t.r() - 0.5) * 0.1) : shade(land, 0.9 + t.r() * 0.2));
  }
  t.circle(11, 4, 1.6, [250, 230, 160]);
  t.border(w); t.hline(1, 14, 1, shade(w, 1.3)); return t;
};
P.banner = (t) => { const c = hsv(t.r(), 0.6, 0.6); t.noise(c, 0.05); t.circle(8, 7, 3, C('#e0c040')); t.rect(0, 0, 15, 1, C('#4a3a20')); return t; };
P.potted_plant = (t) => { t.clearAll(); t.rect(4, 10, 11, 15, C('#a05a3a')); t.hline(4, 11, 10, C('#7a4028')); for (let k = 0; k < 14; k++) { const x = t.r.int(3, 12), y = t.r.int(1, 9); t.px(x, y, shade(C('#3a8a2a'), 0.8 + t.r() * 0.4)); t.px(x, y + 1, shade(C('#2a6a1e'), 1)); } return t; };
P.ladder = (t) => { t.clearAll(); const w = C('#8a6a3a'); t.rect(2, 0, 3, 15, w); t.rect(12, 0, 13, 15, w); for (let y = 1; y < S; y += 4) t.rect(2, y, 13, y + 1, shade(w, 1.1)); return t; };
P.torch = (t) => { t.clearAll(); t.rect(7, 6, 8, 15, C('#7a5a32')); t.rect(7, 3, 8, 5, C('#ffc040')); t.px(7, 2, C('#fff0a0')); t.px(8, 4, C('#ff8020')); return t; };
P.lantern = (t) => { t.clearAll(); t.rect(4, 4, 11, 13, C('#2a2a2e')); t.rect(5, 5, 10, 12, C('#ffd060')); t.rect(6, 6, 9, 11, C('#fff0b0')); t.rect(6, 1, 9, 3, C('#3a3a3e')); return t; };
P.candle = (t) => { t.clearAll(); t.rect(6, 6, 9, 15, C('#f0e8d0')); t.px(7, 4, C('#ffc040')); t.px(8, 5, C('#ff9020')); t.px(7, 5, C('#202020')); return t; };
P.brazier = (t) => { t.clearAll(); t.rect(2, 8, 13, 15, C('#3a3a3e')); t.rect(3, 4, 12, 8, C('#e06010')); for (let k = 0; k < 10; k++) t.px(t.r.int(3, 12), t.r.int(2, 7), C('#ffc040')); return t; };
P.chain = (t) => { t.clearAll(); for (let y = 0; y < S; y += 4) { t.rect(7, y, 8, y + 2, C('#6a6a70')); t.px(6, y + 1, C('#4a4a50')); t.px(9, y + 1, C('#4a4a50')); } return t; };
P.floodgate_side = (t) => { t.noise(C('#5a6068'), 0.05); t.border(C('#3a4048')); for (let x = 0; x < S; x++) t.px(x, 13, ((x >> 1) % 2) ? C('#e0c020') : C('#202020')); for (let x = 0; x < S; x++) t.px(x, 14, ((x >> 1) % 2) ? C('#202020') : C('#e0c020')); t.rect(6, 3, 9, 9, C('#3a4048')); return t; };
P.floodgate_top = (t) => { t.noise(C('#4a5058'), 0.05); t.border(C('#3a4048')); return t; };
P.door = (t, p, part) => {
  const kind = p || 'wood';
  const base = { wood: C('#9a7040'), dark: C('#4a3020'), iron: C('#b8bcc0'), glass: C('#9a7040'), rusty: C('#8a5030') }[kind] || C('#9a7040');
  if (kind === 'iron') { t.noise(base, 0.04); for (let y = 2; y < 15; y += 4) t.hline(2, 13, y, shade(base, 0.8)); t.border(shade(base, 0.7)); }
  else if (kind === 'rusty') { t.noise(base, 0.2); t.speckle(C('#4a2a14'), 0.2); t.border(C('#3a2010')); }
  else { for (let x = 0; x < S; x++) for (let y = 0; y < S; y++) t.px(x, y, shade(base, (x % 5 === 0 ? 0.78 : 1) * (0.92 + t.r() * 0.12))); t.border(shade(base, 0.65)); }
  if (part === 'upper' && (kind === 'glass' || kind === 'wood' || kind === 'dark')) {
    const win = kind === 'glass' ? [2, 2, 13, 12] : [4, 3, 11, 8];
    for (let y = win[1]; y <= win[3]; y++) for (let x = win[0]; x <= win[2]; x++) t.px(x, y, C('#b8d8e8'), kind === 'glass' ? 90 : 120);
  }
  if (part === 'lower') { t.px(12, 2, C('#d8c070')); t.px(12, 3, C('#a08040')); }
  return t;
};

// plants
P.tall_grass = (t) => plantCross(t, C('#5a9a3a'), { blades: 9, minH: 5, maxH: 13 });
P.fern = (t) => { t.clearAll(); for (let k = 0; k < 4; k++) { const x = 3 + k * 3; for (let y = 4; y < 16; y++) { t.px(x, y, C('#3a7a2a')); if (y % 2 === 0) { t.px(x - 1, y - 1, C('#4a8a32')); t.px(x + 1, y - 1, C('#4a8a32')); } } } return t; };
P.dead_bush = (t) => { t.clearAll(); const c = C('#7a5a32'); t.line(8, 15, 8, 8, c); t.line(8, 10, 4, 5, c); t.line(8, 9, 12, 4, c); t.line(6, 7, 6, 3, c); t.line(10, 6, 13, 7, c); return t; };
P.flower = (t) => {
  t.clearAll();
  t.line(8, 15, 8, 7, C('#3a7a2a')); t.px(7, 11, C('#4a8a32')); t.px(9, 12, C('#4a8a32'));
  for (const [x, y] of [[8, 3], [6, 5], [10, 5], [7, 7], [9, 7], [8, 4], [7, 4], [9, 4], [6, 6], [10, 6]]) t.px(x, y, C('#f4f4f4'));
  t.px(8, 5, C('#f0e0a0')); t.px(8, 6, C('#f0e0a0'));
  return t;
};
P.mushroom_red = (t) => { t.clearAll(); t.rect(7, 9, 8, 15, C('#e8e0d0')); t.rect(4, 5, 11, 8, C('#c02020')); t.rect(5, 4, 10, 4, C('#c02020')); t.px(6, 6, C('#ffffff')); t.px(9, 5, C('#ffffff')); return t; };
P.mushroom_brown = (t) => { t.clearAll(); t.rect(7, 10, 8, 15, C('#e8e0d0')); t.rect(4, 7, 11, 9, C('#8a6a4a')); t.rect(5, 6, 10, 6, C('#8a6a4a')); return t; };
P.glow_mushroom = (t) => { t.clearAll(); t.rect(7, 9, 8, 15, C('#a0f0f0')); t.rect(4, 5, 11, 8, C('#40e0f0')); t.rect(5, 4, 10, 4, C('#80f8ff')); return t; };
P.sugarcane = (t) => { t.clearAll(); for (const x of [3, 8, 12]) { t.vline(x, 0, 15, C('#8ac060')); t.vline(x + 1, 0, 15, C('#6aa048')); for (let y = 2; y < S; y += 5) t.hline(x, x + 1, y, C('#5a8a3a')); } return t; };
P.reeds = (t) => { plantCross(t, C('#7a9a4a'), { blades: 6, minH: 9, maxH: 15 }); for (let k = 0; k < 3; k++) { const x = t.r.int(3, 12); t.rect(x, 1, x + 1, 4, C('#6a4a2a')); } return t; };
P.sapling = (t) => { t.clearAll(); t.line(8, 15, 8, 8, C('#6a4a2a')); for (let k = 0; k < 18; k++) t.px(t.r.int(4, 12), t.r.int(2, 9), shade(C('#3a8a2a'), 0.8 + t.r() * 0.4)); return t; };
P.berry_bush = (t) => { leaves(t, C('#2e6a2a'), 0.25); for (let k = 0; k < 7; k++) t.px(t.r.int(1, 14), t.r.int(1, 14), C('#c02040')); return t; };
P.lily_pad = (t) => { t.clearAll(); t.circle(8, 8, 6.5, C('#3a8a2a')); for (let y = 8; y < 15; y++) t.px(8 + (y - 8) % 2, y, [0, 0, 0], 0); return t; };
P.vine = (t) => { t.clearAll(); for (let k = 0; k < 4; k++) { let x = t.r.int(1, 14); for (let y = 0; y < S; y++) { t.px(x, y, shade(C('#3a7a2a'), 0.8 + t.r() * 0.4)); if (t.r() < 0.3) x = clamp(x + t.r.int(-1, 1), 0, 15); if (t.r() < 0.25) t.px(x + 1, y, C('#4a9a32')); } } return t; };
const CROP = {
  wheat: ['#c8b040', '#8a9a3a'], barley: ['#d0b860', '#9aa04a'], carrot: ['#e07020', '#4a8a2a'], potato: ['#c8a870', '#4a8a2a'],
  flax: ['#6a8ad0', '#5a8a3a'], cabbage: ['#8ac070', '#5a9a40'], grape: ['#6a2a8a', '#4a7a2a'], hops: ['#a8d060', '#3a7a2a'],
  cotton: ['#f4f4f0', '#5a7a3a'], tomato: ['#d02a20', '#4a8a2a'], coffee: ['#b02020', '#2a6a2a'], tobacco: ['#8aa040', '#6a9a3a'],
};
P.crop = (t, p) => {
  const [fruit, leaf] = (CROP[p] || CROP.wheat).map(C);
  t.clearAll();
  for (const x of [2, 6, 10, 13]) {
    const h = t.r.int(9, 14);
    for (let y = 15; y > 15 - h; y--) t.px(x + ((y % 3 === 0) ? 1 : 0), y, shade(leaf, 0.85 + t.r() * 0.3));
    if (p === 'wheat' || p === 'barley') t.rect(x, 15 - h - 1, x + 1, 15 - h + 2, fruit);
    else if (p === 'carrot' || p === 'potato') { t.px(x - 1, 15 - h + 2, leaf); t.px(x + 1, 15 - h + 3, leaf); }
    else { t.px(x + 1, 15 - h + t.r.int(1, 4), fruit); t.px(x - 1, 15 - h + t.r.int(3, 6), fruit); }
  }
  return t;
};

// station faces: workbench body in the station colour with a motif glyph on the front
const MOTIF = {
  anvil: ['..........', '.########.', '..######..', '....##....', '...####...', '..######..'],
  cleaver: ['.######...', '.#######..', '.######...', '..##......', '..##......', '..##......'],
  oven: ['.########.', '.#......#.', '.#.####.#.', '.#.####.#.', '.#......#.', '.########.'],
  loom: ['#.#.#.#.#.', '#.#.#.#.#.', '##########', '#.#.#.#.#.', '#.#.#.#.#.', '##########'],
  needle: ['........#.', '.......#..', '......#...', '.....#....', '...##.....', '..#.......'],
  hide: ['.#......#.', '.########.', '..######..', '..######..', '.########.', '.#......#.'],
  pot: ['..######..', '...####...', '..######..', '.########.', '.########.', '..######..'],
  flame: ['....#.....', '...##.#...', '..####.#..', '..######..', '.########.', '..######..'],
  beaker: ['...##.....', '...##.....', '..####....', '.######...', '.######...', '..####....'],
  gem: ['..######..', '.########.', '..######..', '...####...', '....##....', '..........'],
  press: ['##########', '....##....', '....##....', '.########.', '.########.', '##########'],
  quill: ['........##', '.......##.', '......##..', '.....##...', '...##.....', '..#.......'],
  wheel: ['..######..', '.#..##..#.', '.########.', '.#..##..#.', '..######..', '..........'],
  cog: ['.#.##.#...', '.######...', '###..###..', '.######...', '.#.##.#...', '..........'],
};
P.st_front = (t, p) => stationFace(t, p, 'front');
P.st_side = (t, p) => stationFace(t, p, 'side');
P.st_top = (t, p) => stationFace(t, p, 'top');
let STATIONS = {};
export function setStations(list) { STATIONS = {}; for (const s of list) STATIONS[s.key] = s; }
function stationFace(t, key, face) {
  const st = STATIONS[key] || { color: '#8a6a40', motif: 'cog' };
  const col = C(st.color);
  const metal = /anvil|gun|tinker|terminal|exchange|teller|register|medical|glass|kiln|boiler|press/.test(key);
  if (face === 'top') {
    if (metal) { t.noise(shade(col, 0.8), 0.06); t.bevel(); } else planks(t, shade(col, 0.95));
    t.border(shade(col, 0.55));
    if (/cooking|bakery|kiln|furnace|soap|brewing|dye/.test(key)) t.circle(8, 8, 4, C('#1a1210'));
    if (/table|desk|bench|counter|stall/.test(key)) { t.rect(3, 4, 7, 7, C('#d8d0b8')); t.rect(9, 9, 12, 12, shade(col, 0.6)); }
    return t;
  }
  if (metal) { t.noise(shade(col, 0.75), 0.07); } else planks(t, shade(col, 0.85));
  t.rect(0, 0, 15, 1, shade(col, 0.5)); t.border(shade(col, 0.5));
  if (face === 'front') {
    const m = MOTIF[st.motif] || MOTIF[Object.keys(MOTIF)[(st.motif || key).length % Object.keys(MOTIF).length]];
    const ink = shade(col, 1.65).map((v) => Math.min(255, v + 40));
    t.rect(2, 4, 13, 13, shade(col, 0.45));
    for (let y = 0; y < m.length; y++) for (let x = 0; x < m[y].length; x++) if (m[y][x] === '#') t.px(3 + x, 5 + y + (y > 2 ? 1 : 0), ink);
  } else {
    t.rect(3, 6, 12, 7, shade(col, 0.6));
  }
  return t;
}

function fallback(t, name, color) {
  const base = color ? color : hexToRgb('#' + ((rng(name)() * 0xffffff) | 0).toString(16).padStart(6, '0'));
  return stoneLike(t, base, { amt: 0.08, blot: 3 });
}

// ---------------------------------------------------------------------------
// build all layers
export function buildBlockTextures(blocks, stations) {
  setStations(stations || []);
  const names = [];
  const index = new Map();
  const colorOf = new Map();
  const add = (n, col) => { if (!index.has(n)) { index.set(n, names.length); names.push(n); colorOf.set(n, col); } };
  add('missing', [255, 0, 255]);
  for (const b of blocks) for (const k in b.tex) add(b.tex[k], b.color);
  // extra textures used by entities/particles
  add('cracks_1'); add('cracks_2'); add('cracks_3'); add('cracks_4'); add('snow_cover');
  const count = names.length;
  const data = new Uint8Array(S * S * 4 * count);
  const avg = [];
  for (let i = 0; i < count; i++) {
    const name = names[i];
    const tex = paint(name, colorOf.get(name));
    data.set(tex.d, i * S * S * 4);
    let r = 0, g = 0, bb = 0, n = 0;
    for (let k = 0; k < S * S; k++) { if (tex.d[k * 4 + 3] > 40) { r += tex.d[k * 4]; g += tex.d[k * 4 + 1]; bb += tex.d[k * 4 + 2]; n++; } }
    avg.push(n ? [r / n, g / n, bb / n] : [128, 128, 128]);
  }
  return { names, index, data, count, avg, size: S };
}

export function paint(name, color) {
  const t = new Tex(rng('tex:' + name));
  if (name.startsWith('cracks_')) {
    const lvl = +name.slice(7);
    t.clearAll();
    for (let k = 0; k < lvl * 3; k++) { let x = t.r.int(0, 15), y = t.r.int(0, 15); for (let s = 0; s < 5 + lvl; s++) { t.px(x, y, [20, 20, 20], 200); x += t.r.int(-1, 1); y += t.r.int(-1, 1); } }
    return t;
  }
  if (name === 'snow_cover') return P.snow_block(t);
  if (name === 'missing') { for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) t.px(x, y, ((x >> 3) + (y >> 3)) % 2 ? [255, 0, 255] : [0, 0, 0]); return t; }
  if (name === 'air') return t.clearAll();
  let base = name, param = null;
  const ci = name.indexOf(':');
  if (ci > 0) { base = name.slice(0, ci); param = name.slice(ci + 1); }
  // door_<kind>_<part>
  const dm = /^door_([a-z]+)_(lower|upper)$/.exec(name);
  if (dm) return P.door(t, dm[1], dm[2]);
  const fn = P[base];
  if (fn) {
    try { return fn(t, param) || t; } catch (e) { console.warn('texture', name, e); }
  }
  return fallback(t, name, color ? hexToRgb(Array.isArray(color) ? '#' + color.map((v) => v.toString(16).padStart(2, '0')).join('') : color) : null);
}

// Canvas for an individual texture (used for item icons of blocks and particles)
export function textureCanvas(tex, layer) {
  const c = document.createElement('canvas');
  c.width = c.height = S;
  const ctx = c.getContext('2d');
  const img = ctx.createImageData(S, S);
  img.data.set(tex.data.subarray(layer * S * S * 4, (layer + 1) * S * S * 4));
  ctx.putImageData(img, 0, 0);
  return c;
}
