// Procedural block textures, painted deterministically from each texture's name at 32x32.
//
// Every texture becomes one layer of a WebGL2 texture array (no atlas bleeding, proper mipmaps).  The painters
// work like a pixel artist: smooth tileable fields (value noise, fbm, Worley cells) are mapped through hand-picked
// material colour ramps, posterised with ordered dithering so shading reads as clean pixel steps instead of noise,
// and discrete pieces (bricks, cobbles, planks, tiles) get bevels lit from the upper left with soft occlusion in
// the joints.  Everything wraps at the edges, so every texture tiles seamlessly.  Runs in the browser and in Node
// (tools/atlas_preview.mjs renders the whole atlas to a PNG for checking).
import { rng, hexToRgb, clamp, hsv } from './util.js';

export const S = 32;
const N = S * S;

// ----------------------------------------------------------------------------------------------- colour helpers
const C = (hex) => hexToRgb(hex);
const mixc = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
const mul = (c, f) => [c[0] * f, c[1] * f, c[2] * f];
const lum = (c) => c[0] * 0.299 + c[1] * 0.587 + c[2] * 0.114;
function hueShift(c, deg, sat = 1, val = 1) {
  const r = c[0] / 255, g = c[1] / 255, b = c[2] / 255;
  const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
  let h = 0;
  if (d > 1e-6) h = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
  h = ((h * 60 + deg) % 360 + 360) % 360;
  const s = clamp((mx ? d / mx : 0) * sat), v = clamp(mx * val);
  return hsv(h / 360, s, v);
}
// a shade ramp from one base colour: darker steps drift cooler, lighter steps warmer (how painters shade)
function rampOf(base, steps = 6, spread = 0.42, cool = 10) {
  const c = typeof base === 'string' ? C(base) : base;
  const out = [];
  for (let i = 0; i < steps; i++) {
    const k = i / (steps - 1) - 0.5;
    out.push(hueShift(c, -k * cool, 1 - Math.abs(k) * 0.12, 1 + k * spread * 1.6));
  }
  return out;
}
const R = (...hexes) => hexes.map(C);

// ordered dither matrix (8x8 Bayer), values -0.5..0.5
const BAYER = (() => {
  const m = [[0, 32, 8, 40, 2, 34, 10, 42], [48, 16, 56, 24, 50, 18, 58, 26], [12, 44, 4, 36, 14, 46, 6, 38], [60, 28, 52, 20, 62, 30, 54, 22],
    [3, 35, 11, 43, 1, 33, 9, 41], [51, 19, 59, 27, 49, 17, 57, 25], [15, 47, 7, 39, 13, 45, 5, 37], [63, 31, 55, 23, 61, 29, 53, 21]];
  return m.map((r) => r.map((v) => v / 64 - 0.5));
})();

// ----------------------------------------------------------------------------------------------- canvas
class Tex {
  constructor(r) { this.d = new Uint8ClampedArray(N * 4); this.r = r; }
  i(x, y) { return (((y % S) + S) % S * S + (((x % S) + S) % S)) * 4; }
  px(x, y, c, a = 255) {
    x |= 0; y |= 0;
    if (x < 0 || y < 0 || x >= S || y >= S) return;
    const i = (y * S + x) * 4;
    this.d[i] = c[0]; this.d[i + 1] = c[1]; this.d[i + 2] = c[2]; this.d[i + 3] = a;
  }
  pw(x, y, c, a = 255) { const i = this.i(x | 0, y | 0); this.d[i] = c[0]; this.d[i + 1] = c[1]; this.d[i + 2] = c[2]; this.d[i + 3] = a; }
  get(x, y) { const i = this.i(x, y); return [this.d[i], this.d[i + 1], this.d[i + 2]]; }
  a(x, y) { return this.d[this.i(x, y) + 3]; }
  setA(x, y, a) { this.d[this.i(x, y) + 3] = a; }
  over(x, y, c, t) { // blend colour c over the pixel by t (wrapping)
    const i = this.i(x | 0, y | 0);
    this.d[i] += (c[0] - this.d[i]) * t; this.d[i + 1] += (c[1] - this.d[i + 1]) * t; this.d[i + 2] += (c[2] - this.d[i + 2]) * t;
  }
  mul(x, y, f) { const i = this.i(x | 0, y | 0); this.d[i] *= f; this.d[i + 1] *= f; this.d[i + 2] *= f; }
  fill(c, a = 255) { for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) this.px(x, y, c, a); return this; }
  clearAll() { this.d.fill(0); return this; }
  rect(x0, y0, x1, y1, c, a = 255) { for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) this.px(x, y, c, a); return this; }
  rectw(x0, y0, x1, y1, c, a = 255) { for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) this.pw(x, y, c, a); return this; }
  hline(x0, x1, y, c, a = 255) { for (let x = x0; x <= x1; x++) this.px(x, y, c, a); return this; }
  vline(x, y0, y1, c, a = 255) { for (let y = y0; y <= y1; y++) this.px(x, y, c, a); return this; }
  line(x0, y0, x1, y1, c, a = 255, wrap = false) {
    const n = Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0), 1);
    for (let k = 0; k <= n; k++) {
      const x = Math.round(x0 + (x1 - x0) * k / n), y = Math.round(y0 + (y1 - y0) * k / n);
      if (wrap) this.pw(x, y, c, a); else this.px(x, y, c, a);
    }
    return this;
  }
  disc(cx, cy, r, c, a = 255) {
    for (let y = Math.floor(cy - r - 1); y <= Math.ceil(cy + r + 1); y++) for (let x = Math.floor(cx - r - 1); x <= Math.ceil(cx + r + 1); x++)
      if (Math.hypot(x + 0.5 - cx, y + 0.5 - cy) <= r) this.px(x, y, c, a);
    return this;
  }
  ring(cx, cy, r, c, w = 0.7, a = 255) {
    for (let y = Math.floor(cy - r - 2); y <= Math.ceil(cy + r + 2); y++) for (let x = Math.floor(cx - r - 2); x <= Math.ceil(cx + r + 2); x++)
      if (Math.abs(Math.hypot(x + 0.5 - cx, y + 0.5 - cy) - r) < w) this.px(x, y, c, a);
    return this;
  }
  ellipse(cx, cy, rx, ry, c, a = 255) {
    for (let y = Math.floor(cy - ry - 1); y <= Math.ceil(cy + ry + 1); y++) for (let x = Math.floor(cx - rx - 1); x <= Math.ceil(cx + rx + 1); x++) {
      const dx = (x + 0.5 - cx) / rx, dy = (y + 0.5 - cy) / ry;
      if (dx * dx + dy * dy <= 1) this.px(x, y, c, a);
    }
    return this;
  }
  border(c, a = 255, w = 1) { for (let k = 0; k < w; k++) { this.hline(0, S - 1, k, c, a); this.hline(0, S - 1, S - 1 - k, c, a); this.vline(k, 0, S - 1, c, a); this.vline(S - 1 - k, 0, S - 1, c, a); } return this; }
  // light from the upper left: highlight the top and left edge of a rectangle, shade the bottom and right
  bevel(x0, y0, x1, y1, hi = 1.16, lo = 0.74, w = 1) {
    for (let k = 0; k < w; k++) {
      for (let x = x0 + k; x <= x1 - k; x++) { this.mul(x, y0 + k, hi); this.mul(x, y1 - k, lo); }
      for (let y = y0 + k + 1; y <= y1 - k - 1; y++) { this.mul(x0 + k, y, hi); this.mul(x1 - k, y, lo); }
    }
    return this;
  }
  // map a 0..1 field through a colour ramp, posterised with ordered dither (d = dither strength in ramp steps)
  map(field, ramp, d = 0.6, a = 255, mask = null) {
    const n = ramp.length;
    for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
      const k = y * S + x;
      if (mask && !mask[k]) continue;
      const v = clamp(field[k]) * (n - 1) + BAYER[y & 7][x & 7] * d;
      const i = Math.max(0, Math.min(n - 1, Math.round(v)));
      this.px(x, y, ramp[i], a);
    }
    return this;
  }
  // smooth (not posterised) mapping, for glossy surfaces
  smoothMap(field, ramp, a = 255) {
    const n = ramp.length;
    for (let k = 0; k < N; k++) {
      const v = clamp(field[k]) * (n - 1), i = Math.min(n - 2, Math.floor(v));
      this.px(k % S, (k / S) | 0, mixc(ramp[i], ramp[i + 1], v - i), a);
    }
    return this;
  }
  speck(c, p, a = 255) { for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) if (this.r() < p) this.px(x, y, c, a); return this; }
  vary(f) { for (let k = 0; k < N; k++) { const m = 1 + (this.r() - 0.5) * 2 * f; this.d[k * 4] *= m; this.d[k * 4 + 1] *= m; this.d[k * 4 + 2] *= m; } return this; }
  tint(c, t) { for (let k = 0; k < N; k++) { const i = k * 4; this.d[i] += (c[0] - this.d[i]) * t; this.d[i + 1] += (c[1] - this.d[i + 1]) * t; this.d[i + 2] += (c[2] - this.d[i + 2]) * t; } return this; }
  copy() { const t = new Tex(this.r); t.d.set(this.d); return t; }
}

// ----------------------------------------------------------------------------------------------- tileable fields
function vnoise(r, cells, sx = 1, sy = 1) {
  // value noise on a cells x cells grid that wraps at the texture edge (sx/sy stretch the cell grid)
  const cx = Math.max(1, Math.round(cells * sx)), cy = Math.max(1, Math.round(cells * sy));
  const g = new Float32Array(cx * cy);
  for (let i = 0; i < g.length; i++) g[i] = r();
  const out = new Float32Array(N);
  for (let y = 0; y < S; y++) {
    const fy = y / S * cy, iy = Math.floor(fy), ty = fy - iy, uy = ty * ty * (3 - 2 * ty);
    for (let x = 0; x < S; x++) {
      const fx = x / S * cx, ix = Math.floor(fx), tx = fx - ix, ux = tx * tx * (3 - 2 * tx);
      const a = g[(iy % cy) * cx + (ix % cx)], b = g[(iy % cy) * cx + ((ix + 1) % cx)];
      const c = g[((iy + 1) % cy) * cx + (ix % cx)], d = g[((iy + 1) % cy) * cx + ((ix + 1) % cx)];
      out[y * S + x] = a + (b - a) * ux + (c - a) * uy + (a - b - c + d) * ux * uy;
    }
  }
  return out;
}
function fbm(r, base = 4, oct = 4, gain = 0.5, sx = 1, sy = 1) {
  const out = new Float32Array(N);
  let amp = 1, tot = 0, cells = base;
  for (let o = 0; o < oct; o++) {
    const f = vnoise(r, cells, sx, sy);
    for (let k = 0; k < N; k++) out[k] += f[k] * amp;
    tot += amp; amp *= gain; cells *= 2;
    if (cells > S) cells = S;
  }
  return norm(out.map((v) => v / tot));
}
function norm(f, lo = 0, hi = 1) {
  let mn = 1e9, mx = -1e9;
  for (const v of f) { if (v < mn) mn = v; if (v > mx) mx = v; }
  const d = mx - mn || 1;
  return f.map((v) => lo + (v - mn) / d * (hi - lo));
}
function combine(a, b, wa = 0.5, wb = 0.5) { return a.map((v, k) => v * wa + b[k] * wb); }
// Worley (cellular) field with wrapping: per pixel nearest distance f1, second f2, nearest cell id
function worley(r, n, jitter = 0.85) {
  const pts = [];
  for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) pts.push([(i + 0.5 + (r() - 0.5) * jitter) * S / n, (j + 0.5 + (r() - 0.5) * jitter) * S / n, r()]);
  const f1 = new Float32Array(N), f2 = new Float32Array(N), id = new Int32Array(N);
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    let a = 1e9, b = 1e9, ai = 0;
    for (let k = 0; k < pts.length; k++) {
      let dx = Math.abs(x + 0.5 - pts[k][0]), dy = Math.abs(y + 0.5 - pts[k][1]);
      if (dx > S / 2) dx = S - dx;
      if (dy > S / 2) dy = S - dy;
      const d = Math.hypot(dx, dy);
      if (d < a) { b = a; a = d; ai = k; } else if (d < b) b = d;
    }
    f1[y * S + x] = a; f2[y * S + x] = b; id[y * S + x] = ai;
  }
  return { f1, f2, id, pts };
}
// gradient of a field (for embossing / lighting a height map from the upper left)
function emboss(h, k = 1) {
  const out = new Float32Array(N);
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const c = h[y * S + x], ul = h[((y - 1 + S) % S) * S + ((x - 1 + S) % S)];
    out[y * S + x] = (c - ul) * k;
  }
  return out;
}
const at = (f, x, y) => f[(((y % S) + S) % S) * S + (((x % S) + S) % S)];

// ----------------------------------------------------------------------------------------------- reusable material painters
const P = {};
// rock: an fbm body, a hint of strata, a few dark fissures with bright lips, embossed so lumps catch the light
function rock(t, ramp, o = {}) {
  // stone reads as grain and blotches, not smears: soft-edged Worley patches, mid and fine detail, a light emboss
  const w = worley(t.r, o.cells ?? 5, 0.95);
  const mid = fbm(t.r, 6, 2, 0.5, o.sx ?? 1, o.sy ?? 1), fine = vnoise(t.r, 16), low = fbm(t.r, 2, 2);
  const h = new Float32Array(N);
  for (let k = 0; k < N; k++) {
    const blot = w.pts[w.id[k]][2] * 0.55 + clamp(1 - w.f1[k] / (S / (o.cells ?? 5)) * 0.9) * 0.25;
    h[k] = blot * 0.38 + mid[k] * 0.3 + fine[k] * 0.17 + low[k] * 0.15;
  }
  const hn = norm(h);
  const em = emboss(hn, o.emboss ?? 1.3);
  t.map(hn.map((v, k) => clamp(v * 0.82 + 0.09 + em[k])), ramp, o.dither ?? 0.55);
  for (let k = 0; k < (o.cracks ?? 2); k++) crack(t, ramp[0], ramp[Math.min(ramp.length - 1, 4)], 4 + t.r.int(0, 5));
  return t;
}
function crack(t, dark, lip, len) {
  let x = t.r.int(0, S - 1), y = t.r.int(0, S - 1), dx = t.r() < 0.5 ? 1 : -1;
  for (let s = 0; s < len; s++) {
    t.pw(x, y, dark); t.over(x + 1, y - 1, lip, 0.45);
    if (t.r() < 0.6) y++; else x += dx;
    if (t.r() < 0.2) dx = -dx;
  }
}
// running-bond bricks: each brick its own tone, bevelled, mortar recessed with a shadow under each course
function brickwork(t, brick, mortar, o = {}) {
  const bh = o.bh ?? 8, bw = o.bw ?? 16, m = o.m ?? 1;
  const mortarField = fbm(t.r, 8, 2);
  t.map(mortarField.map((v) => 0.3 + v * 0.4), mortar, 0.6);
  const rows = S / bh;
  for (let row = 0; row < rows; row++) {
    const off = (row % 2) * (bw / 2) + (o.shift ?? 0);
    for (let b = -1; b <= S / bw; b++) {
      const x0 = b * bw + off, y0 = row * bh, x1 = x0 + bw - 1 - m, y1 = y0 + bh - 1 - m;
      const tone = t.r(), tilt = (t.r() - 0.5) * 0.25;
      for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) {
        const n = at(mortarField, x * 3, y * 3);
        const v = clamp(0.45 + (tone - 0.5) * 0.5 + (n - 0.5) * 0.35 + tilt * (x - x0) / bw);
        const i = Math.max(0, Math.min(brick.length - 1, Math.round(v * (brick.length - 1) + BAYER[y & 7][(x + 64) & 7] * 0.7)));
        t.pw(x, y, brick[i]);
      }
      for (let x = x0; x <= x1; x++) { t.mul(x, y0, 1.14); t.mul(x, y1, 0.8); t.mul(x, y1 + 1, 0.82); }
      for (let y = y0 + 1; y < y1; y++) { t.mul(x0, y, 1.1); t.mul(x1, y, 0.84); }
      if (o.chips && t.r() < o.chips) { const cx = x0 + t.r.int(1, bw - 3), cy = y0 + t.r.int(1, bh - 3); t.pw(cx, cy, mul(brick[0], 0.85)); t.over(cx + 1, cy, brick[0], 0.5); }
    }
  }
  return t;
}
// irregular cobbles from Worley cells: domed (lit top-left), dark gaps
function cobbles(t, stone, gap, n = 5, o = {}) {
  const w = worley(t.r, n, 0.9);
  const nz = fbm(t.r, 8, 2);
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const k = y * S + x;
    const edge = w.f2[k] - w.f1[k];
    if (edge < (o.gapW ?? 1.25)) { t.px(x, y, gap[Math.min(gap.length - 1, Math.round(nz[k] * (gap.length - 1)))]); continue; }
    const p = w.pts[w.id[k]];
    let dx = x + 0.5 - p[0], dy = y + 0.5 - p[1];
    if (dx > S / 2) dx -= S; if (dx < -S / 2) dx += S; if (dy > S / 2) dy -= S; if (dy < -S / 2) dy += S;
    const dome = clamp(1 - Math.hypot(dx, dy) / (S / n * 0.75));
    const light = clamp(0.5 + (-dx - dy) * 0.045 + dome * 0.25);
    const v = clamp(light * 0.7 + p[2] * 0.25 + (nz[k] - 0.5) * 0.25 - (edge < 2.2 ? 0.18 : 0));
    const i = Math.max(0, Math.min(stone.length - 1, Math.round(v * (stone.length - 1) + BAYER[y & 7][x & 7] * 0.6)));
    t.px(x, y, stone[i]);
  }
  return t;
}
// plank courses with grain that flows along the boards, knots, end joints and nail heads
function planks(t, ramp, o = {}) {
  const ph = o.ph ?? 8, vertical = !!o.vertical;
  const grain = fbm(t.r, 2, 3, 0.5, 4, 0.5);
  for (let p = 0; p < S / ph; p++) {
    const tone = (t.r() - 0.5) * 0.3, joint = t.r.int(4, S - 6), phase = t.r() * 10;
    for (let yy = 0; yy < ph; yy++) for (let x = 0; x < S; x++) {
      const y = p * ph + yy;
      const g = Math.sin((x * 0.22 + at(grain, x, y) * 9 + phase) * 1.0 + yy * 0.6) * 0.5 + 0.5;
      let v = 0.42 + tone + (g - 0.5) * 0.32 + (at(grain, x * 2, y) - 0.5) * 0.25;
      if (yy === 0) v += 0.16;
      if (yy === ph - 1) v -= 0.34;
      if (x === joint && p % 2 === 0 || x === (joint + 16) % S && p % 2 === 1) v -= 0.32;
      if (x === joint + 1 && p % 2 === 0) v += 0.1;
      const i = Math.max(0, Math.min(ramp.length - 1, Math.round(clamp(v) * (ramp.length - 1) + BAYER[y & 7][x & 7] * 0.55)));
      if (vertical) t.px(y, x, ramp[i]); else t.px(x, y, ramp[i]);
    }
    if (t.r() < 0.55) { // a knot
      const kx = t.r.int(3, S - 4), ky = p * ph + t.r.int(2, ph - 3);
      vertical ? t.ellipse(ky + 0.5, kx + 0.5, 1.2, 2, ramp[0]) : t.ellipse(kx + 0.5, ky + 0.5, 2, 1.2, ramp[0]);
      vertical ? t.px(ky, kx, ramp[1]) : t.px(kx, ky, ramp[1]);
    }
    if (o.nails) for (const nx of [2, S - 3]) { const ny = p * ph + 3; vertical ? t.px(ny, nx, ramp[0]) : t.px(nx, ny, ramp[0]); vertical ? t.px(ny - 1, nx - 1, ramp[ramp.length - 1]) : t.px(nx - 1, ny - 1, ramp[ramp.length - 1]); }
  }
  return t;
}
// bark: vertical ridges and furrows, lit from the left, a few lichen spots
function bark(t, ramp, o = {}) {
  const ridge = fbm(t.r, 3, 3, 0.5, 2.5, 0.35);
  const fine = fbm(t.r, 8, 2, 0.5, 2, 0.5);
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const rv = at(ridge, x, y), fv = at(fine, x, y);
    const furrow = Math.abs(Math.sin((x + rv * 7) * (o.freq ?? 0.75)));
    let v = 0.2 + furrow * 0.6 + (fv - 0.5) * 0.3;
    v += (at(ridge, x - 1, y) - rv) * 2.5;
    t.px(x, y, ramp[Math.max(0, Math.min(ramp.length - 1, Math.round(clamp(v) * (ramp.length - 1) + BAYER[y & 7][x & 7] * 0.5)))]);
  }
  if (o.lichen) for (let k = 0; k < 3; k++) { const x = t.r.int(0, S - 1), y = t.r.int(0, S - 1); for (let j = 0; j < 5; j++) t.over(x + t.r.int(-1, 1), y + t.r.int(-1, 1), C(o.lichen), 0.6); }
  return t;
}
// cut log end: growth rings (wobbly), radial cracks, the bark rim
function logEnd(t, wood, barkRamp) {
  const wob = fbm(t.r, 3, 2);
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const dx = x + 0.5 - 16, dy = y + 0.5 - 16, d = Math.hypot(dx, dy);
    if (d > 14.6) { t.px(x, y, barkRamp[Math.min(barkRamp.length - 1, 1 + ((x * 7 + y * 3) % 3))]); continue; }
    if (d > 13.6) { t.px(x, y, barkRamp[0]); continue; }
    const ring = Math.sin((d + wob[y * S + x] * 2.2) * 1.55) * 0.5 + 0.5;
    const v = 0.35 + ring * 0.35 + (1 - d / 14) * 0.2 + BAYER[y & 7][x & 7] * 0.08;
    t.px(x, y, wood[Math.max(0, Math.min(wood.length - 1, Math.round(v * (wood.length - 1))))]);
  }
  t.disc(16, 16, 1.2, wood[0]);
  for (let k = 0; k < 2; k++) { const a = t.r() * Math.PI * 2; for (let s = 3; s < 12; s++) t.px(16 + Math.cos(a) * s, 16 + Math.sin(a) * s, wood[0]); }
  return t;
}
// foliage: overlapping leaf clusters, lit on their upper left, gaps punched through for the cutout pass
function foliage(t, ramp, o = {}) {
  t.clearAll();
  const holes = o.holes ?? 0.16;
  const dens = fbm(t.r, 4, 2);
  const n = o.leaves ?? 70;
  for (let k = 0; k < n; k++) {
    const x = t.r() * S, y = t.r() * S, s = (o.size ?? 1.6) * (0.7 + t.r() * 0.6);
    const tone = 0.25 + t.r() * 0.5;
    for (let dy = -3; dy <= 3; dy++) for (let dx = -3; dx <= 3; dx++) {
      const d = Math.hypot(dx * (o.squash ?? 1), dy) / s;
      if (d > 1) continue;
      const v = clamp(tone + (-dx - dy) * 0.07 + (1 - d) * 0.25);
      t.pw(x + dx, y + dy, ramp[Math.max(0, Math.min(ramp.length - 1, Math.round(v * (ramp.length - 1))))]);
    }
  }
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    if (t.a(x, y) === 0) { t.pw(x, y, ramp[0]); t.setA(x, y, 255); }
    if (dens[y * S + x] < holes * 1.4 && t.r() < 0.75) t.setA(x, y, 0);
    else if (t.r() < holes * 0.35) t.setA(x, y, 0);
  }
  if (o.fruit) for (let k = 0; k < (o.fruitN ?? 6); k++) { const x = t.r.int(1, S - 2), y = t.r.int(1, S - 2); t.px(x, y, C(o.fruit)); t.px(x + 1, y, mul(C(o.fruit), 0.75)); t.px(x, y - 1, mixc(C(o.fruit), [255, 255, 255], 0.5)); }
  return t;
}
// grass blades seen from above: tufts on a mottled sward
function sward(t, ramp) {
  const patch = fbm(t.r, 3, 3);
  t.map(patch.map((v) => 0.25 + v * 0.45), ramp, 0.7);
  for (let k = 0; k < 140; k++) {
    const x = t.r.int(0, S - 1), y = t.r.int(0, S - 1), v = 0.55 + t.r() * 0.45;
    const c = ramp[Math.min(ramp.length - 1, Math.round(v * (ramp.length - 1)))];
    t.pw(x, y, c); t.pw(x, y + 1, ramp[Math.max(0, Math.round(v * (ramp.length - 1)) - 2)]);
  }
  return t;
}
// soil: lumpy, with pebbles, root threads and organic specks
function soil(t, ramp, o = {}) {
  // lumpy earth: small clods (Worley) with a lit top-left lip, mottled by fbm, a fine grain on top
  const w = worley(t.r, 7, 0.95);
  const mott = fbm(t.r, 4, 3), fine = vnoise(t.r, 16);
  const f = new Float32Array(N);
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const k = y * S + x, p = w.pts[w.id[k]];
    let dx = x + 0.5 - p[0], dy = y + 0.5 - p[1];
    if (dx > S / 2) dx -= S; if (dx < -S / 2) dx += S; if (dy > S / 2) dy -= S; if (dy < -S / 2) dy += S;
    const lip = clamp((-dx - dy) * 0.05);
    const gap = w.f2[k] - w.f1[k] < 0.9 ? -0.22 : 0;
    f[k] = clamp(0.42 + p[2] * 0.22 + (mott[k] - 0.5) * 0.4 + (fine[k] - 0.5) * 0.2 + lip + gap);
  }
  t.map(f, ramp, 0.6);
  for (let k = 0; k < (o.pebbles ?? 6); k++) {
    const x = t.r.int(0, S - 1), y = t.r.int(0, S - 1), c = C(o.pebble || '#8a8070');
    t.pw(x, y, c); t.pw(x + 1, y, mul(c, 0.8)); t.pw(x, y - 1, mul(c, 1.15)); t.pw(x + 1, y + 1, mul(ramp[0], 0.9));
  }
  if (o.roots) for (let k = 0; k < o.roots; k++) { let x = t.r.int(0, S - 1), y = t.r.int(0, S - 1); for (let s2 = 0; s2 < 6; s2++) { t.pw(x, y, ramp[0]); x += t.r.int(-1, 1); y++; } }
  return t;
}
// grains: sand-like fine stipple with soft ripples
function grains(t, ramp, o = {}) {
  const rip = fbm(t.r, 2, 2, 0.5, 0.6, 3);
  const f = new Float32Array(N);
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) f[y * S + x] = clamp(0.5 + Math.sin(y * 0.8 + rip[y * S + x] * 6) * 0.12 * (o.ripple ?? 1) + (t.r() - 0.5) * 0.45);
  t.map(f, ramp, 0.4);
  for (let k = 0; k < (o.pebbles ?? 4); k++) { const x = t.r.int(0, S - 1), y = t.r.int(0, S - 1); t.pw(x, y, ramp[0]); t.pw(x + 1, y, ramp[1]); }
  return t;
}
// smooth plaster / render: soft mottling, faint trowel arcs, hairline cracks
function render(t, base, o = {}) {
  const ramp = rampOf(base, 5, 0.18, 6);
  const f = combine(fbm(t.r, 3, 3), fbm(t.r, 12, 1), 0.8, 0.2);
  t.map(f, ramp, 0.75);
  for (let k = 0; k < 4; k++) { const cx = t.r() * S, cy = t.r() * S, rr = 5 + t.r() * 8; for (let a = 0; a < 1.2; a += 0.08) t.over(cx + Math.cos(a) * rr, cy + Math.sin(a) * rr * 0.4, ramp[3], 0.35); }
  if (o.dirty) { for (let k = 0; k < 9; k++) { const x = t.r.int(0, S - 1); for (let y = 0; y < t.r.int(3, 12); y++) t.over(x, S - 1 - y, C('#5a5040'), 0.25); } t.speck(mul(ramp[0], 0.8), 0.04); }
  if (o.cracks ?? 0.5) if (t.r() < (o.cracks ?? 0.5)) crack(t, mul(ramp[0], 0.82), ramp[4], 8);
  return t;
}
// metal: brushed sheen, edge bevel, optional rivets and panel seam
function metal(t, base, o = {}) {
  const ramp = rampOf(base, 6, 0.32, 4);
  const brush = fbm(t.r, 2, 3, 0.5, 6, 0.5);
  const f = new Float32Array(N);
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) f[y * S + x] = clamp(0.45 + (brush[y * S + x] - 0.5) * 0.35 + (1 - y / S) * 0.15);
  t.map(f, ramp, 0.5);
  t.bevel(0, 0, S - 1, S - 1, 1.18, 0.72, o.bevel ?? 1);
  if (o.rivets) for (const [x, y] of [[3, 3], [S - 4, 3], [3, S - 4], [S - 4, S - 4]]) { t.px(x, y, ramp[5]); t.px(x + 1, y + 1, ramp[0]); t.px(x + 1, y, ramp[3]); }
  if (o.seams) for (const y of o.seams) { t.hline(1, S - 2, y, ramp[0]); t.hline(1, S - 2, y + 1, ramp[4]); }
  return t;
}
// knitted cloth / wool
function knit(t, base, o = {}) {
  const ramp = rampOf(base, 5, 0.3, 6);
  const f = fbm(t.r, 4, 2);
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const st = ((x + (((y >> 1) & 1) ? 1 : 0)) % 2 === 0) ? 0.12 : -0.08;
    const v = clamp(0.5 + st + (f[y * S + x] - 0.5) * 0.35 + ((y % 4 === 3) ? -0.18 : 0));
    t.px(x, y, ramp[Math.max(0, Math.min(4, Math.round(v * 4 + BAYER[y & 7][x & 7] * 0.4)))]);
  }
  return t;
}
// tiles: a grid of slabs with bevels and grout
function tiles(t, ramp, grout, size = 8, o = {}) {
  const f = fbm(t.r, 4, 2);
  t.fill(grout);
  for (let ty = 0; ty < S / size; ty++) for (let tx = 0; tx < S / size; tx++) {
    const tone = (t.r() - 0.5) * (o.tone ?? 0.25) + (o.check && (tx + ty) % 2 ? -0.35 : 0);
    for (let y = ty * size; y < ty * size + size - 1; y++) for (let x = tx * size; x < tx * size + size - 1; x++) {
      const v = clamp(0.55 + tone + (f[y * S + x] - 0.5) * 0.3);
      t.px(x, y, ramp[Math.max(0, Math.min(ramp.length - 1, Math.round(v * (ramp.length - 1) + BAYER[y & 7][x & 7] * 0.5)))]);
    }
    t.bevel(tx * size, ty * size, tx * size + size - 2, ty * size + size - 2, 1.1, 0.86);
  }
  return t;
}
// a pane of glass in a frame (alpha = how see-through)
function pane(t, frame, glass, alpha, o = {}) {
  t.clearAll();
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) t.px(x, y, glass, alpha);
  const fw = o.fw ?? 2;
  t.rect(0, 0, S - 1, fw - 1, frame); t.rect(0, S - fw, S - 1, S - 1, frame); t.rect(0, 0, fw - 1, S - 1, frame); t.rect(S - fw, 0, S - 1, S - 1, frame);
  if (o.cross) { t.rect(15, 0, 16, S - 1, frame); t.rect(0, 15, S - 1, 16, frame); }
  t.bevel(0, 0, S - 1, S - 1, 1.25, 0.65);
  // reflections: two diagonal streaks
  const hi = mixc(glass, [255, 255, 255], 0.75);
  for (let k = 0; k < 7; k++) { t.px(5 + k, 12 - k, hi, Math.min(255, alpha + 120)); t.px(6 + k, 12 - k, hi, Math.min(255, alpha + 70)); }
  for (let k = 0; k < 4; k++) t.px(10 + k, 13 - k, hi, Math.min(255, alpha + 90));
  return t;
}
// a cross-shaped plant: blades drawn as thin curves rooted at the bottom edge
function blades(t, ramp, o = {}) {
  t.clearAll();
  const n = o.n ?? 14;
  for (let k = 0; k < n; k++) {
    let x = 3 + t.r() * 26, lean = (t.r() - 0.5) * (o.lean ?? 0.9);
    const h = (o.minH ?? 12) + t.r() * ((o.maxH ?? 30) - (o.minH ?? 12));
    const w = t.r() < 0.4 ? 2 : 1;
    for (let i = 0; i < h; i++) {
      const y = S - 1 - i, f = i / h;
      lean *= 1.012;
      x += lean * 0.35;
      const v = clamp(0.25 + f * 0.6 + (k % 3) * 0.05);
      const c = ramp[Math.max(0, Math.min(ramp.length - 1, Math.round(v * (ramp.length - 1))))];
      t.px(x, y, c);
      if (w > 1 && f < 0.75) t.px(x + 1, y, ramp[Math.max(0, Math.round(v * (ramp.length - 1)) - 1)]);
    }
  }
  return t;
}

// ================================================================================================ natural
const STONE = R('#4c4d50', '#5d5e61', '#6e6f72', '#7f8083', '#919295', '#a5a6a8');
P.stone = (t) => rock(t, STONE, { cracks: 2 });
P.deepslate = (t) => {
  const ramp = R('#2c2c33', '#36363e', '#41414a', '#4c4c56', '#585863', '#666672');
  const f = fbm(t.r, 3, 3, 0.5, 2, 0.6);
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) f[y * S + x] = clamp(f[y * S + x] * 0.7 + (Math.sin(y * 1.1 + f[y * S + x] * 4) * 0.5 + 0.5) * 0.3);
  t.map(f, ramp, 0.5);
  for (let y = 3; y < S; y += 5 + t.r.int(0, 2)) for (let x = 0; x < S; x++) if (t.r() < 0.8) t.over(x, y + (x % 7 === 0 ? 1 : 0), ramp[0], 0.7);
  return t;
};
P.bedrock = (t) => rock(t, R('#1a1a1d', '#26262a', '#333337', '#45454a', '#5c5c62'), { cells: 6, emboss: 5, cracks: 4 });
P.cobblestone = (t) => cobbles(t, R('#55565a', '#66676b', '#78797d', '#8a8b8f', '#9c9da1', '#b0b1b4'), R('#2a2a2c', '#353538', '#404044'), 5);
P.mossy_cobblestone = (t) => {
  cobbles(t, R('#525852', '#626a60', '#737b70', '#858c80', '#979e90'), R('#26302a', '#2f3a30', '#3a4636'), 5);
  const m = fbm(t.r, 4, 3);
  const moss = R('#2f5222', '#3d672a', '#4c7c32', '#5e923c');
  for (let k = 0; k < N; k++) if (m[k] > 0.55) t.px(k % S, (k / S) | 0, moss[Math.min(3, Math.floor((m[k] - 0.55) * 9))]);
  return t;
};
P.granite = (t) => {
  rock(t, R('#7a4e40', '#8c5c4b', '#9d6a57', '#ae7a66', '#bf8b76', '#d09d88'), { cells: 4, cracks: 1, emboss: 2 });
  t.speck(C('#e2c2b0'), 0.06); t.speck(C('#4a2e26'), 0.07); t.speck(C('#26201e'), 0.02);
  return t;
};
P.polished_granite = (t) => {
  const f = fbm(t.r, 4, 3);
  t.smoothMap(f.map((v) => 0.35 + v * 0.35), R('#8a5a4c', '#a06c5c', '#b47e6c', '#c4907e'));
  t.speck(C('#e8cab8'), 0.05); t.speck(C('#5a3a30'), 0.06);
  t.bevel(0, 0, S - 1, S - 1, 1.12, 0.8);
  for (let k = 0; k < 6; k++) t.over(4 + k, 10 - k, [255, 240, 230], 0.25);
  return t;
};
P.marble = (t) => {
  const f = fbm(t.r, 3, 4, 0.55);
  const ramp = R('#b9b6b4', '#cfcdca', '#dcdad6', '#e8e6e2', '#f2f0ec', '#faf8f5');
  t.smoothMap(f.map((v) => 0.55 + v * 0.45), ramp);
  for (let k = 0; k < 3; k++) { // veins: thin wandering grey lines
    let x = t.r() * S, y = 0, dx = (t.r() - 0.5) * 0.9;
    while (y < S) { t.over(x, y, C('#8e8c96'), 0.8); t.over(x + 1, y, C('#a8a6b0'), 0.35); x += dx + (t.r() - 0.5) * 1.2; y += 1; }
  }
  return t;
};
P.marble_tiles = (t) => {
  P.marble(t);
  for (const g of [0, 16]) { t.hline(0, S - 1, g, C('#a9a7ae')); t.vline(g, 0, S - 1, C('#a9a7ae')); }
  for (const g of [1, 17]) { t.hline(0, S - 1, g, C('#fbfaf8')); t.vline(g, 0, S - 1, C('#fbfaf8')); }
  return t;
};
P.limestone = (t) => rock(t, R('#9a9278', '#ada58a', '#bfb79b', '#cec7ab', '#ddd6bb', '#ebe5cb'), { cells: 3, emboss: 2, cracks: 1, sy: 0.6 });
P.basalt_side = (t) => {
  const ramp = R('#2a2a2f', '#34343a', '#3f3f45', '#4b4b52', '#58585f');
  const f = fbm(t.r, 3, 3, 0.5, 0.4, 2.5);
  t.map(f, ramp, 0.5);
  for (let x = 0; x < S; x += 8) { const xx = x + t.r.int(0, 2); t.vline(xx, 0, S - 1, ramp[0]); t.vline(xx + 1, 0, S - 1, ramp[4]); }
  return t;
};
P.basalt_top = (t) => {
  const ramp = R('#2c2c31', '#37373d', '#424249', '#4e4e55', '#5a5a62');
  const w = worley(t.r, 3, 0.6);
  for (let k = 0; k < N; k++) t.px(k % S, (k / S) | 0, w.f2[k] - w.f1[k] < 1.2 ? ramp[0] : ramp[1 + Math.floor(w.pts[w.id[k]][2] * 3)]);
  return t;
};
P.sandstone_side = (t) => {
  const ramp = R('#b8a370', '#c8b37e', '#d6c18c', '#e0cc98', '#eadaa8');
  const f = fbm(t.r, 3, 3, 0.5, 2, 0.5);
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) f[y * S + x] = clamp(f[y * S + x] * 0.5 + 0.25 + Math.sin(y * 0.9) * 0.08);
  t.map(f, ramp, 0.6);
  for (const y of [8, 21]) { t.hline(0, S - 1, y, ramp[0]); t.hline(0, S - 1, y + 1, ramp[4]); }
  return t;
};
P.sandstone_top = (t) => grains(t, R('#c9b37e', '#d6c18c', '#e0cc98', '#e8d6a6', '#f0e0b4'), { ripple: 0.4 });
P.sandstone_bricks = (t) => brickwork(t, R('#b39c68', '#c4ad78', '#d4bd88', '#e0ca96', '#ebd6a4'), R('#8e7c54', '#9c8960', '#a8966c'), { bh: 16, bw: 32, m: 2 });
P.obsidian = (t) => {
  const f = fbm(t.r, 4, 3);
  t.map(f, R('#0c0812', '#140e1e', '#1e152c', '#2a1e3c', '#3a2a52'), 0.5);
  for (let k = 0; k < 9; k++) { const x = t.r.int(0, S - 2), y = t.r.int(0, S - 2); t.px(x, y, C('#6a4a9a')); t.px(x + 1, y + 1, C('#9a7ad0')); }
  return t;
};
P.gravel = (t) => {
  t.map(fbm(t.r, 8, 2), R('#4e4a46', '#5c5853', '#6a6560'), 0.6);
  const cols = R('#8a847e', '#9a9690', '#7a7470', '#a8a49c', '#6e6a66', '#b4aea4');
  for (let k = 0; k < 46; k++) {
    const x = t.r() * S, y = t.r() * S, rr = 1 + t.r() * 1.6, c = t.r.pick(cols);
    for (let dy = -3; dy <= 3; dy++) for (let dx = -3; dx <= 3; dx++) {
      const d = Math.hypot(dx, dy * 1.15);
      if (d > rr) continue;
      t.pw(x + dx, y + dy, mul(c, 0.82 + (-dx - dy) * 0.06 + (1 - d / rr) * 0.15));
    }
  }
  return t;
};
P.sand = (t) => grains(t, R('#c4b07a', '#d2be88', '#ddca96', '#e6d4a3', '#eedeb2'), { pebbles: 5 });
P.red_sand = (t) => grains(t, R('#94461c', '#a65224', '#b65f2c', '#c46c36', '#d07c44'), { pebbles: 4 });
P.dirt = (t) => soil(t, R('#3f2a1c', '#4e3523', '#5e412b', '#6d4d33', '#7d5a3d', '#8d6848'), { pebbles: 7, roots: 1 });
P.coarse_dirt = (t) => { soil(t, R('#3e2b1e', '#4c3626', '#5b412e', '#6a4d37', '#7a5a42'), { pebbles: 14, pebble: '#8a8478' }); t.speck(C('#9a948a'), 0.05); return t; };
P.mud = (t) => {
  soil(t, R('#2a201a', '#332820', '#3d3027', '#47382e', '#524136'), { pebbles: 2 });
  for (let k = 0; k < 5; k++) { const x = t.r() * S, y = t.r() * S; t.ellipse(x, y, 2 + t.r() * 2, 1, C('#5a4c42')); t.ellipse(x + 0.6, y - 0.4, 1.2, 0.5, C('#6e6058')); }
  return t;
};
P.clay = (t) => { t.map(fbm(t.r, 3, 3), R('#7e8492', '#8a909e', '#969caa', '#a2a8b6', '#aeb4c2'), 0.6); for (let k = 0; k < 4; k++) crack(t, C('#6e7482'), C('#b8bec8'), 5); return t; };
P.peat = (t) => soil(t, R('#22170f', '#2c1f15', '#37281c', '#433224', '#503d2d'), { pebbles: 0, roots: 4 });
P.ash = (t) => { grains(t, R('#3e3c3a', '#4a4846', '#565452', '#63615e', '#706e6a'), { ripple: 0.3, pebbles: 3 }); t.speck(C('#a03a14'), 0.006); return t; };
P.cracked_earth = (t) => {
  const w = worley(t.r, 4, 0.9);
  const ramp = R('#8a6a44', '#9a784e', '#a8865a', '#b69466', '#c2a072');
  const f = fbm(t.r, 6, 2);
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const k = y * S + x, e = w.f2[k] - w.f1[k];
    if (e < 0.9) { t.px(x, y, C('#3e2a18')); continue; }
    const v = clamp(0.45 + (f[k] - 0.5) * 0.4 + (e < 2.2 ? -0.25 : 0.05) + w.pts[w.id[k]][2] * 0.2);
    t.px(x, y, ramp[Math.round(v * 4)]);
  }
  return t;
};
P.snow_block = (t) => {
  const f = fbm(t.r, 3, 3);
  const em = emboss(f, 2);
  t.map(f.map((v, k) => clamp(0.55 + v * 0.35 + em[k])), R('#c2d0e0', '#d4e0ec', '#e2ebf4', '#eef4fa', '#f8fbfe', '#ffffff'), 0.5);
  for (let k = 0; k < 10; k++) t.px(t.r.int(0, S - 1), t.r.int(0, S - 1), [255, 255, 255]);
  return t;
};
P.ice = (t) => {
  const f = fbm(t.r, 2, 3);
  t.clearAll();
  for (let k = 0; k < N; k++) t.px(k % S, (k / S) | 0, mixc(C('#7ea8e0'), C('#bcd8f8'), f[k]), 200);
  for (let k = 0; k < 5; k++) { let x = t.r.int(0, S - 1), y = t.r.int(0, S - 1); const dx = t.r() < 0.5 ? 1 : -1; for (let s = 0; s < 9; s++) { t.pw(x, y, C('#eef8ff'), 230); x += dx; if (t.r() < 0.5) y++; } }
  return t;
};
P.packed_ice = (t) => { t.map(fbm(t.r, 3, 3), R('#6c90c8', '#7a9ed4', '#88acdc', '#98bae4', '#a8c8ec'), 0.6); for (let k = 0; k < 6; k++) crack(t, C('#5a7ab0'), C('#d0e4fa'), 6); return t; };
P.grass_top = (t) => sward(t, R('#2f5622', '#3a6628', '#46762f', '#538637', '#619640', '#71a64c'));
P.grass_side = (t) => {
  P.dirt(t);
  const ramp = R('#2f5622', '#3a6628', '#46762f', '#538637', '#619640', '#71a64c');
  for (let x = 0; x < S; x++) {
    const h = 5 + (t.r() < 0.5 ? 1 : 0) + (t.r() < 0.3 ? 2 : 0) + (t.r() < 0.12 ? 3 : 0);
    for (let y = 0; y < h; y++) t.px(x, y, ramp[Math.max(0, Math.min(5, 5 - Math.floor(y / h * 4) - (t.r() < 0.3 ? 1 : 0)))]);
    t.px(x, h, ramp[0]);
  }
  return t;
};
P.dry_grass_top = (t) => sward(t, R('#6e6430', '#80763a', '#928744', '#a3984e', '#b2a85a', '#c2b868'));
P.dry_grass_side = (t) => {
  P.dirt(t);
  const ramp = R('#6e6430', '#80763a', '#928744', '#a3984e', '#b2a85a');
  for (let x = 0; x < S; x++) { const h = 5 + (t.r() < 0.4 ? 2 : 0); for (let y = 0; y < h; y++) t.px(x, y, ramp[Math.max(0, 4 - Math.floor(y / h * 4))]); }
  return t;
};
P.podzol_top = (t) => {
  soil(t, R('#3e2a14', '#4c3418', '#5a3f1e', '#684a24', '#76562c'), { pebbles: 2 });
  for (let k = 0; k < 30; k++) { const x = t.r.int(0, S - 1), y = t.r.int(0, S - 1); t.px(x, y, C('#8a6a30')); t.px(x + 1, y, C('#6a4e22')); }
  return t;
};
P.podzol_side = (t) => { P.dirt(t); const ramp = R('#3e2a14', '#4c3418', '#5a3f1e', '#6a4e22', '#8a6a30'); for (let x = 0; x < S; x++) { const h = 4 + (t.r() < 0.5 ? 2 : 0); for (let y = 0; y < h; y++) t.px(x, y, ramp[t.r.int(0, 4)]); } return t; };
P.mycelium_top = (t) => { soil(t, R('#4e4252', '#5c4e60', '#6a5a6e', '#78687c', '#87778a'), { pebbles: 0 }); t.speck(C('#b0a0b4'), 0.08); t.speck(C('#d8ccdc'), 0.02); return t; };
P.mycelium_side = (t) => { P.dirt(t); for (let x = 0; x < S; x++) { const h = 4 + (t.r() < 0.5 ? 2 : 0); for (let y = 0; y < h; y++) t.px(x, y, t.r() < 0.2 ? C('#b0a0b4') : C('#6a5a6e')); } return t; };
P.path_top = (t) => {
  soil(t, R('#6e5636', '#7c623e', '#8a6e48', '#987a52', '#a6885e'), { pebbles: 9, pebble: '#9a9284' });
  for (const y of [9, 22]) for (let x = 0; x < S; x++) if (t.r() < 0.7) t.over(x, y + (t.r() < 0.3 ? 1 : 0), C('#5a4630'), 0.35);
  return t;
};
P.path_side = (t) => { P.dirt(t); for (let x = 0; x < S; x++) { t.px(x, 0, C('#8a6e48')); t.px(x, 1, C('#7c623e')); } return t; };
P.farmland_top = (t) => { // tilled furrows: lit ridges and dark damp troughs
  soil(t, R('#2a1b10', '#352215', '#412a1a', '#4d3320', '#5a3d27', '#664730'), { pebbles: 2, pebble: '#6a5a48' });
  for (let y = 0; y < S; y++) { const ph = (y % 8) / 8; const f = ph < 0.5 ? 1.18 - ph * 0.5 : 0.7 + (ph - 0.5) * 0.6; for (let x = 0; x < S; x++) t.mul(x, y, f); }
  for (let y = 7; y < S; y += 8) for (let x = 0; x < S; x++) t.mul(x, y, 0.75);
  return t;
};
P.moss_block = (t) => {
  const ramp = R('#2a4818', '#355a1e', '#416c25', '#4e7e2d', '#5c9036', '#6aa240');
  t.map(combine(fbm(t.r, 4, 3), vnoise(t.r, 16), 0.65, 0.35), ramp, 0.75);
  for (let k = 0; k < 70; k++) { const x = t.r.int(0, S - 1), y = t.r.int(0, S - 1); t.pw(x, y, ramp[5]); t.pw(x + 1, y + 1, ramp[1]); }
  return t;
};
P.crystal = (t) => {
  t.clearAll();
  const ramp = R('#3a2a7a', '#5a44aa', '#7a64cc', '#9c88e4', '#c2b4f6', '#ece6ff');
  for (let k = 0; k < 7; k++) { // shards rising from the bottom
    const bx = 3 + t.r() * 26, w = 2 + t.r() * 3, h = 10 + t.r() * 20, lean = (t.r() - 0.5) * 0.4;
    for (let i = 0; i < h; i++) {
      const y = S - 1 - i, half = w * (1 - i / h * 0.85);
      for (let dx = -half; dx <= half; dx++) {
        const v = clamp(0.3 + (dx / half) * -0.25 + i / h * 0.5);
        t.px(bx + dx + lean * i, y, ramp[Math.round(v * 5)], 235);
      }
    }
  }
  return t;
};
P.slag = (t) => { rock(t, R('#221c19', '#2c2421', '#362d29', '#423833', '#4e433d'), { cells: 5, emboss: 4, cracks: 1 }); t.speck(C('#8a3a14'), 0.02); t.speck(C('#c05a1c'), 0.006); return t; };
P.bone_side = (t) => {
  t.map(fbm(t.r, 3, 2, 0.5, 0.5, 2), R('#c8c2a6', '#d4ceb2', '#e0dabe', '#eae4ca'), 0.6);
  for (let x = 3; x < S; x += 10) { t.vline(x, 0, S - 1, C('#b0aa90')); t.vline(x + 1, 0, S - 1, C('#f2ecd6')); }
  return t;
};
P.bone_top = (t) => { t.map(fbm(t.r, 3, 2), R('#c8c2a6', '#d4ceb2', '#e0dabe', '#eae4ca'), 0.6); t.ring(16, 16, 7, C('#b0aa90'), 1); t.disc(16, 16, 4, C('#a49e86')); return t; };
P.lava = (t) => {
  const f = fbm(t.r, 3, 4, 0.55);
  t.smoothMap(f, R('#6a1404', '#a82808', '#e0500c', '#ff8a1c', '#ffc040', '#fff0a0'));
  const w = worley(t.r, 3, 0.8);
  for (let k = 0; k < N; k++) if (w.f1[k] > 5.5 && f[k] < 0.45) t.px(k % S, (k / S) | 0, mixc(C('#3a0c04'), C('#6a1806'), f[k] * 2)); // cooling crust
  return t;
};
P.water = (t) => {
  const f = fbm(t.r, 2, 3, 0.55, 1.6, 0.6);
  t.clearAll();
  for (let k = 0; k < N; k++) t.px(k % S, (k / S) | 0, mixc(C('#1f4f9c'), C('#4a86d8'), f[k]), 175);
  for (let k = 0; k < 12; k++) { const y = t.r.int(0, S - 1), x = t.r.int(0, S - 1), l = t.r.int(3, 8); for (let i = 0; i < l; i++) t.pw(x + i, y + Math.round(Math.sin(i * 0.7)), C('#8ec0f4'), 200); }
  return t;
};
P.ore = (t, p) => {
  P.stone(t);
  const c = C(p || '#cccccc');
  const dark = mul(c, 0.55), light = mixc(c, [255, 255, 255], 0.45);
  for (let k = 0; k < 5; k++) { // ore nuggets: lit facets with a dark rim
    const cx = 4 + t.r() * 24, cy = 4 + t.r() * 24, n = 3 + t.r.int(0, 3);
    for (let j = 0; j < n; j++) {
      const x = Math.round(cx + (t.r() - 0.5) * 6), y = Math.round(cy + (t.r() - 0.5) * 6);
      t.pw(x + 1, y + 1, mul(STONE[0], 0.8));
      t.pw(x, y, c); t.pw(x + 1, y, mul(c, 0.8)); t.pw(x, y + 1, mul(c, 0.7)); t.pw(x, y - 1, light);
      if (t.r() < 0.4) t.pw(x - 1, y, dark);
    }
  }
  return t;
};

// ================================================================================================ wood and plants
// [planks base, bark base] per wood
const WOOD = {
  oak: ['#a07a46', '#5e4630'], birch: ['#cdbb84', '#e4e0d4'], pine: ['#7c5a36', '#3e2e20'], jungle: ['#a47048', '#5a4426'],
  acacia: ['#b45e36', '#6c645c'], dark: ['#4c3420', '#2e2216'], dead: ['#8a7a68', '#5c5248'], redwood: ['#9c4e34', '#6e3424'],
  cherry: ['#c27a6c', '#4a2c2c'], palm: ['#b89a68', '#8a7656'], maple: ['#b0784a', '#5a4436'],
};
const plankRamp = (p) => rampOf((WOOD[p] || WOOD.oak)[0], 6, 0.5, 12);
P.planks = (t, p) => planks(t, plankRamp(p), { nails: p === 'pine' || p === 'dark' });
P.log_side = (t, p) => {
  const w = WOOD[p] || WOOD.oak;
  if (p === 'birch') { // pale bark with dark lenticels and black scars
    t.map(fbm(t.r, 3, 2, 0.5, 2, 0.5), R('#cfcabd', '#dcd8cc', '#e8e4da', '#f2efe7'), 0.6);
    for (let k = 0; k < 14; k++) { const x = t.r.int(0, S - 1), y = t.r.int(0, S - 1), l = t.r.int(2, 6); t.hline(x, x + l, y, C('#2a2826')); if (t.r() < 0.5) t.hline(x + 1, x + l - 1, y + 1, C('#5a5650')); }
    return t;
  }
  if (p === 'palm') { // ringed trunk
    const ramp = rampOf(w[1], 5, 0.45, 8);
    t.map(fbm(t.r, 3, 2, 0.5, 2, 0.4), ramp, 0.6);
    for (let y = 0; y < S; y += 4) { t.hline(0, S - 1, y, ramp[0]); t.hline(0, S - 1, y + 1, ramp[4]); }
    return t;
  }
  return bark(t, rampOf(w[1], 6, 0.55, 10), { freq: p === 'redwood' ? 0.55 : 0.75, lichen: p === 'oak' || p === 'dark' ? '#6a7a4a' : null });
};
P.log_top = (t, p) => { const w = WOOD[p] || WOOD.oak; return logEnd(t, rampOf(w[0], 6, 0.4, 10), rampOf(w[1], 4, 0.4, 8)); };
const LEAF = {
  oak: '#3f7a2a', birch: '#5e8e34', pine: '#2f5e38', jungle: '#2f8a22', acacia: '#6c8c26', dark: '#264e1a', blossom: '#efa8c6',
  autumn: '#c2642a', maple: '#a3362a', golden: '#c08a2e', spruce: '#2b5644', willow: '#6a9a3c', redwood: '#336230', palm: '#3e8a2c',
};
P.leaves = (t, p) => {
  const base = LEAF[p] || LEAF.oak;
  const ramp = rampOf(base, 6, 0.55, 14);
  if (p === 'pine' || p === 'spruce' || p === 'redwood') return foliage(t, ramp, { leaves: 120, size: 1.1, squash: 2.2, holes: 0.1 });
  if (p === 'blossom') { foliage(t, ramp, { leaves: 80, size: 1.6, holes: 0.14 }); for (let k = 0; k < 14; k++) t.px(t.r.int(0, S - 1), t.r.int(0, S - 1), C('#fff0f6')); return t; }
  if (p === 'palm' || p === 'willow') return foliage(t, ramp, { leaves: 90, size: 1.4, squash: 0.45, holes: 0.2 });
  if (p === 'maple' || p === 'autumn' || p === 'golden') {
    foliage(t, ramp, { leaves: 70, size: 1.7, holes: 0.17 });
    const accent = p === 'maple' ? C('#e8661e') : p === 'golden' ? C('#f2d24a') : C('#b8401c');
    for (let k = 0; k < 18; k++) t.px(t.r.int(0, S - 1), t.r.int(0, S - 1), accent);
    return t;
  }
  return foliage(t, ramp, { leaves: 72, size: 1.7, holes: 0.16, fruit: p === 'oak' && false ? '#c02020' : null });
};
const GRASS = R('#2f5622', '#3a6628', '#46762f', '#538637', '#619640', '#71a64c');
P.tall_grass = (t) => blades(t, GRASS, { n: 16, minH: 10, maxH: 30 });
P.grass_tip = (t) => { blades(t, GRASS, { n: 11, minH: 6, maxH: 24, lean: 1.1 }); for (let k = 0; k < 4; k++) { const x = t.r.int(4, 27), y = t.r.int(6, 18); t.px(x, y, C('#c8c060')); t.px(x, y - 1, C('#e0d878')); } return t; };
P.fern = (t) => {
  t.clearAll();
  const ramp = R('#24501c', '#2e6224', '#38742a', '#468836', '#56a040');
  for (let k = 0; k < 5; k++) {
    const ang = -1.2 + k * 0.6, len = 13 + t.r() * 6;
    for (let i = 0; i < len; i++) {
      const x = 16 + Math.sin(ang) * i * 0.9, y = S - 1 - Math.cos(ang) * i * 0.85 - i * i * 0.012;
      t.px(x, y, ramp[2]);
      if (i % 2 === 0 && i > 2) { const l = Math.max(1, Math.round((1 - i / len) * 4)); for (let j = 1; j <= l; j++) { t.px(x - j * Math.cos(ang), y - j * 0.5, ramp[3 + (j === 1 ? 1 : 0)]); t.px(x + j * Math.cos(ang), y - j * 0.5, ramp[1]); } }
    }
  }
  return t;
};
P.dead_bush = (t) => {
  t.clearAll();
  const c = C('#7a5a32'), d = C('#5a4024');
  const branch = (x, y, a, l, depth) => {
    for (let i = 0; i < l; i++) { t.px(x, y, i < l / 2 ? d : c); x += Math.sin(a); y -= Math.cos(a); }
    if (depth > 0) { branch(x, y, a - 0.6, l * 0.65, depth - 1); branch(x, y, a + 0.5, l * 0.6, depth - 1); }
  };
  branch(16, 31, 0, 9, 3);
  return t;
};
P.flower = (t) => { // petals are near white: the mesher tints them with the flower's own colour (its genome)
  t.clearAll();
  const stem = C('#3a7a2a'), leaf = C('#4c8e34');
  t.line(16, 31, 15, 12, stem); t.line(17, 31, 16, 14, stem);
  t.ellipse(12, 23, 3, 1.3, leaf); t.ellipse(20, 20, 3, 1.3, leaf);
  for (let k = 0; k < 6; k++) { const a = k / 6 * Math.PI * 2; t.ellipse(15.5 + Math.cos(a) * 3.6, 9.5 + Math.sin(a) * 3.2, 2.3, 2.3, [244 - k * 3, 244 - k * 3, 244 - k * 3]); }
  for (let k = 0; k < 6; k++) { const a = (k + 0.5) / 6 * Math.PI * 2; t.px(15.5 + Math.cos(a) * 5, 9.5 + Math.sin(a) * 4.4, [214, 214, 214]); }
  t.disc(15.5, 9.5, 1.9, C('#e0b040')); t.px(15, 9, C('#f8e070'));
  return t;
};
P.mushroom_red = (t) => {
  t.clearAll();
  t.rect(14, 18, 17, 31, C('#e8e0d0')); t.vline(17, 18, 31, C('#c8c0b0'));
  t.ellipse(15.5, 15, 10, 6, C('#b81c1c')); t.ellipse(14, 13, 7, 3.5, C('#d83030')); t.hline(6, 25, 19, C('#8a1414'));
  for (const [x, y] of [[10, 13], [17, 11], [21, 15], [13, 16]]) { t.disc(x, y, 1.3, C('#f8f4ec')); }
  return t;
};
P.mushroom_brown = (t) => { t.clearAll(); t.rect(14, 20, 17, 31, C('#e0d8c6')); t.ellipse(15.5, 18, 10, 4.5, C('#7a5a3e')); t.ellipse(14, 16.5, 7, 2.5, C('#9a7656')); t.hline(6, 25, 21, C('#5a4028')); return t; };
P.glow_mushroom = (t) => { t.clearAll(); for (const [x, h] of [[9, 14], [17, 20], [24, 11]]) { t.rect(x, S - h, x + 1, 31, C('#a8f0e8')); t.ellipse(x + 0.5, S - h - 1, 4, 2.5, C('#40d8e8')); t.ellipse(x, S - h - 2, 2.5, 1.2, C('#b0fcff')); } return t; };
P.sugarcane = (t) => {
  t.clearAll();
  for (const x of [5, 15, 24]) {
    for (let y = 0; y < S; y++) { t.px(x, y, C('#8cc464')); t.px(x + 1, y, C('#a4d87a')); t.px(x + 2, y, C('#6aa048')); }
    for (let y = 3; y < S; y += 9) { t.hline(x, x + 2, y, C('#4e8030')); t.px(x + 3, y - 1, C('#7ab45a')); t.px(x + 4, y - 2, C('#7ab45a')); }
  }
  return t;
};
P.reeds = (t) => { blades(t, R('#4e6630', '#5e7838', '#6e8a42', '#809c4e'), { n: 10, minH: 18, maxH: 31, lean: 0.4 }); for (let k = 0; k < 3; k++) { const x = t.r.int(5, 26); t.rect(x, 2, x + 1, 9, C('#6a4428')); t.px(x, 1, C('#8a6440')); } return t; };
P.cattail = (t) => { blades(t, R('#3e5a28', '#4a6c30', '#587e3a', '#688e44'), { n: 9, minH: 16, maxH: 30, lean: 0.3 }); for (const x of [9, 19, 25]) { t.rect(x, 4, x + 1, 11, C('#5a3a20')); t.vline(x + 1, 4, 11, C('#7a5030')); t.vline(x, 1, 3, C('#587e3a')); } return t; };
P.sapling = (t) => { t.clearAll(); t.line(16, 31, 16, 14, C('#5a4026')); t.line(16, 22, 11, 17, C('#5a4026')); foliageBlob(t, 16, 10, 7, rampOf(LEAF.oak, 5, 0.5, 10)); foliageBlob(t, 10, 16, 4, rampOf(LEAF.oak, 5, 0.5, 10)); return t; };
function foliageBlob(t, cx, cy, r, ramp) {
  for (let y = Math.floor(cy - r); y <= cy + r; y++) for (let x = Math.floor(cx - r); x <= cx + r; x++) {
    const d = Math.hypot(x - cx, y - cy) / r;
    if (d > 1 || t.r() < 0.12) continue;
    t.px(x, y, ramp[Math.max(0, Math.min(ramp.length - 1, Math.round((0.35 + (cx - x + cy - y) / r * 0.25 + (1 - d) * 0.3) * (ramp.length - 1))))]);
  }
}
P.berry_bush = (t) => foliage(t, rampOf('#2c5e28', 6, 0.5, 10), { leaves: 80, size: 1.5, holes: 0.2, fruit: '#c41a3c', fruitN: 9 });
P.lily_pad = (t) => {
  t.clearAll();
  t.disc(16, 16, 13, C('#2e7a26')); t.disc(15, 15, 11, C('#3c8e30'));
  for (let i = 0; i < 13; i++) { t.px(16 + i * 0.15, 16 + i, [0, 0, 0], 0); t.px(17 + i * 0.15, 16 + i, [0, 0, 0], 0); }
  for (let a = 0; a < 6; a++) t.line(16, 16, 16 + Math.cos(a) * 10, 16 + Math.sin(a) * 10, C('#2a6a22'));
  return t;
};
P.vine = (t) => {
  t.clearAll();
  const ramp = rampOf('#2f6a24', 5, 0.5, 10);
  for (let k = 0; k < 5; k++) {
    let x = t.r.int(2, S - 3);
    for (let y = 0; y < S; y++) {
      t.pw(x, y, ramp[1]);
      if (y % 3 === 0) { t.pw(x - 1, y, ramp[3]); t.pw(x + 1, y + 1, ramp[2]); if (t.r() < 0.5) t.pw(x + 2, y, ramp[4]); }
      if (t.r() < 0.3) x += t.r.int(-1, 1);
    }
  }
  return t;
};
const CROP = {
  wheat: ['#d4b448', '#7a9a38'], barley: ['#dcc068', '#8aa048'], carrot: ['#e8781e', '#3e8a28'], potato: ['#c8a870', '#3e8a28'],
  flax: ['#5a7ad8', '#4e8a36'], cabbage: ['#8ac070', '#4e9a3a'], grape: ['#5a2478', '#3e7a28'], hops: ['#a8d060', '#2e7a28'],
  cotton: ['#f8f8f2', '#4e7a36'], tomato: ['#d8281c', '#3e8a28'], coffee: ['#b81c1c', '#285e24'], tobacco: ['#8aa040', '#5e9a36'],
};
P.crop = (t, p) => {
  const [fruit, leaf] = (CROP[p] || CROP.wheat).map(C);
  const lr = rampOf(leaf, 5, 0.45, 10);
  t.clearAll();
  for (const x of [3, 9, 16, 22, 28]) {
    const h = 18 + t.r.int(0, 12);
    for (let y = S - 1; y > S - h; y--) { t.px(x + ((y % 5 === 0) ? 1 : 0), y, lr[1 + ((y >> 2) % 3)]); if (y % 6 === 0) { t.px(x - 1, y - 1, lr[3]); t.px(x + 2, y - 1, lr[2]); } }
    const top = S - h;
    if (p === 'wheat' || p === 'barley') { for (let y = top - 4; y < top + 3; y++) { t.px(x, y, fruit); t.px(x + 1, y, mul(fruit, 0.85)); } t.px(x, top - 5, mixc(fruit, [255, 255, 255], 0.4)); }
    else if (p === 'carrot' || p === 'potato' || p === 'cabbage') { t.ellipse(x + 0.5, top + 2, 3, 2, lr[3]); }
    else if (p === 'cotton') { t.disc(x + 0.5, top, 2.2, fruit); }
    else { t.disc(x + 1, top + t.r.int(2, 5), 1.4, fruit); t.disc(x - 1, top + t.r.int(5, 9), 1.2, mul(fruit, 0.85)); }
  }
  return t;
};
P.cactus_side = (t) => {
  const ramp = R('#1e5218', '#26621e', '#2f7424', '#3a862c', '#489a36');
  t.map(fbm(t.r, 2, 2, 0.5, 0.5, 3), ramp.slice(1, 4), 0.5);
  for (let x = 2; x < S; x += 7) { t.vline(x, 0, S - 1, ramp[0]); t.vline(x + 1, 0, S - 1, ramp[4]); }
  for (let k = 0; k < 18; k++) { const x = t.r.int(0, S - 1), y = t.r.int(0, S - 1); t.px(x, y, C('#f0e8b0')); t.px(x + 1, y - 1, C('#c8c090')); }
  return t;
};
P.cactus_top = (t) => { t.map(fbm(t.r, 3, 2), R('#2f7424', '#3a862c', '#489a36'), 0.5); for (let k = 0; k < 8; k++) { const a = k / 8 * Math.PI * 2; t.line(16, 16, 16 + Math.cos(a) * 14, 16 + Math.sin(a) * 14, C('#26621e')); } t.disc(16, 16, 2.5, C('#e8d870')); return t; };
P.pumpkin_side = (t) => { const ramp = R('#9a4e10', '#b85e14', '#d4721c', '#e88a2c', '#f4a040'); for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) { const rib = Math.abs(Math.sin(x * Math.PI / 8)); t.px(x, y, ramp[Math.round(clamp(0.2 + rib * 0.75 + BAYER[y & 7][x & 7] * 0.2) * 4)]); } return t; };
P.pumpkin_top = (t) => { P.pumpkin_side(t); t.rect(14, 12, 17, 19, C('#5a7a2a')); t.vline(14, 12, 19, C('#7a9a3a')); return t; };
P.melon_side = (t) => { const ramp = R('#2a5a1a', '#3a7422', '#4c8a2c', '#62a23a', '#7ab84a'); for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) { const st = Math.sin((x + Math.sin(y * 0.4) * 1.5) * Math.PI / 5); t.px(x, y, ramp[Math.round(clamp(0.45 + st * 0.4 + BAYER[y & 7][x & 7] * 0.3) * 4)]); } return t; };
P.melon_top = (t) => { P.melon_side(t); t.disc(16, 16, 2.2, C('#6a4a20')); return t; };
P.hay_side = (t) => { const ramp = R('#8a6a1c', '#a68226', '#bf9a32', '#d4b040', '#e6c454'); const f = fbm(t.r, 2, 3, 0.5, 4, 0.5); for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) t.px(x, y, ramp[Math.round(clamp(0.4 + Math.sin(x * 1.3 + f[y * S + x] * 6) * 0.3 + BAYER[y & 7][x & 7] * 0.2) * 4)]); for (const y of [6, 24]) { t.hline(0, S - 1, y, C('#5a3c10')); t.hline(0, S - 1, y + 1, C('#7a5418')); } return t; };
P.hay_top = (t) => { const ramp = R('#8a6a1c', '#a68226', '#bf9a32', '#d4b040', '#e6c454'); t.map(fbm(t.r, 8, 2), ramp, 0.8); for (let k = 0; k < 40; k++) { const x = t.r.int(0, S - 1), y = t.r.int(0, S - 1); t.line(x, y, x + t.r.int(-3, 3), y + t.r.int(-3, 3), ramp[4], 255, true); } return t; };
P.leaf_litter = (t) => {
  soil(t, R('#3a2614', '#46301a', '#523a20'), { pebbles: 0 });
  const cols = R('#a8481c', '#c46a24', '#d4922e', '#8a3a18', '#b8a03a', '#6a4a22');
  for (let k = 0; k < 60; k++) { const x = t.r() * S, y = t.r() * S, c = t.r.pick(cols), a = t.r() * Math.PI; for (let i = -2; i <= 2; i++) t.pw(x + Math.cos(a) * i, y + Math.sin(a) * i * 0.6, mul(c, 0.9 + i * 0.04)); t.pw(x, y, mul(c, 0.7)); }
  return t;
};
P.moss_carpet = (t) => { P.moss_block(t); t.speck(C('#7ab04a'), 0.05); return t; };
P.pebbles = (t) => {
  soil(t, R('#4e4438', '#5a4f42', '#665a4c'), { pebbles: 0 });
  const cols = R('#9a948a', '#aaa498', '#888278', '#b8b2a6', '#7a746a');
  for (let k = 0; k < 26; k++) { const x = t.r() * S, y = t.r() * S, c = t.r.pick(cols); t.ellipse(x, y, 1.6 + t.r(), 1.1 + t.r() * 0.6, c); t.pw(x - 1, y - 1, mixc(c, [255, 255, 255], 0.35)); t.pw(x + 1, y + 1, mul(c, 0.65)); }
  return t;
};
P.glow_lichen = (t) => { t.clearAll(); for (let k = 0; k < 20; k++) { const x = t.r() * S, y = t.r() * S; for (let j = 0; j < 6; j++) t.px(x + t.r.int(-2, 2), y + t.r.int(-2, 2), t.r() < 0.3 ? C('#d8ffd0') : C('#7ac890')); } return t; };
P.bamboo = (t) => {
  const ramp = R('#4a7a22', '#5a8e2a', '#6aa234', '#7cb63e', '#94c854');
  t.map(fbm(t.r, 2, 2, 0.5, 0.5, 3), ramp.slice(1, 4), 0.5);
  for (let x = 0; x < S; x++) { const v = Math.abs(x - 16) / 16; for (let y = 0; y < S; y++) t.mul(x, y, 1.15 - v * 0.35); }
  for (const y of [7, 23]) { t.hline(0, S - 1, y, ramp[0]); t.hline(0, S - 1, y + 1, ramp[4]); }
  return t;
};
P.bamboo_top = (t) => { t.fill(C('#5a8e2a')); t.disc(16, 16, 5, C('#c8d8a0')); t.ring(16, 16, 5, C('#4a7a22'), 1); return t; };

// ================================================================================================ construction
const NAMED = { red: '#a02722', blue: '#35399d', green: '#546d1b', white: '#e4e6e6', purple: '#792aac', straw: '#c8a85a', beige: '#d4c4a2',
  dark: '#2c2e32', gray: '#7a7c80', stained: '#8a8478', cream: '#ecdcb8', dirty: '#988e78', ochre: '#c89a4a', rose: '#d4a09c',
  sage: '#9ab08a', sky: '#a0c0d8', shingle: '#5a4a3a', slate: '#465060', terracotta: '#ae5638', tin: '#8a9098', kawara: '#3a4052',
  bedroll: '#6a7a4a' };
const colorParam = (p, fb) => (!p ? C(fb) : p[0] === '#' ? C(p) : C(NAMED[p] || fb));
P.bricks = (t) => brickwork(t, R('#6e2e22', '#82382a', '#954333', '#a64f3c', '#b75e48', '#c66e56'), R('#8c8476', '#9c9486', '#aca496'), { chips: 0.3 });
P.dirty_bricks = (t) => { brickwork(t, R('#3a221c', '#4a2a22', '#5a342a', '#6a3e32', '#7a4a3c'), R('#4a4640', '#56524a', '#625e56'), { chips: 0.4 }); for (let k = 0; k < 10; k++) { const x = t.r.int(0, S - 1); for (let y = 0; y < t.r.int(4, 16); y++) t.over(x, y, C('#1a1612'), 0.3); } return t; };
P.stone_bricks = (t) => brickwork(t, R('#5c5d60', '#6c6d70', '#7c7d80', '#8c8d90', '#9c9da0', '#acadb0'), R('#3a3a3d', '#444447', '#4e4e51'), { bh: 16, bw: 32, m: 2, chips: 0.5 });
P.cracked_stone_bricks = (t) => { P.stone_bricks(t); for (let k = 0; k < 4; k++) crack(t, C('#2e2e30'), C('#a8a9ac'), 9); return t; };
P.mossy_stone_bricks = (t) => {
  P.stone_bricks(t);
  const m = fbm(t.r, 3, 3);
  const moss = R('#2f5222', '#3d672a', '#4c7c32', '#5e923c');
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) { const v = m[y * S + x] + (y / S) * 0.25; if (v > 0.68) t.px(x, y, moss[Math.min(3, Math.floor((v - 0.68) * 10))]); }
  return t;
};
P.cobble_road = (t) => cobbles(t, R('#58554f', '#68645e', '#78746d', '#88847c', '#98938a'), R('#2a2724', '#34302c', '#3e3a35'), 6, { gapW: 1.1 });
P.asphalt = (t) => { t.map(combine(fbm(t.r, 8, 2), fbm(t.r, 16, 1), 0.5, 0.5), R('#222225', '#29292c', '#303033', '#38383b', '#424245'), 0.8); t.speck(C('#5a5a5e'), 0.04); t.speck(C('#18181a'), 0.03); return t; };
P.asphalt_line = (t, p) => { P.asphalt(t); const c = C(p || '#e8e8e8'); for (let y = 0; y < S; y++) for (let x = 13; x <= 18; x++) if (t.r() > 0.06) t.px(x, y, mul(c, 0.88 + t.r() * 0.12)); return t; };
P.zebra = (t) => { P.asphalt(t); for (let x = 0; x < S; x++) if ((x >> 3) % 2 === 0) for (let y = 0; y < S; y++) if (t.r() > 0.07) t.px(x, y, mul(C('#e6e6e2'), 0.88 + t.r() * 0.12)); return t; };
P.sidewalk = (t) => { tiles(t, R('#8e8e8a', '#9c9c98', '#aaaaa6', '#b6b6b2', '#c2c2be'), C('#76766f'), 16, { tone: 0.12 }); t.speck(C('#7a7a74'), 0.04); return t; };
P.concrete = (t, p) => {
  const c = colorParam(p, '#8a8a8a');
  const ramp = rampOf(c, 5, 0.12, 4);
  t.map(combine(fbm(t.r, 4, 2), fbm(t.r, 16, 1), 0.6, 0.4), ramp, 0.7);
  for (let k = 0; k < 3; k++) t.px(t.r.int(2, S - 3), t.r.int(2, S - 3), mul(c, 0.7));     // formwork tie holes
  if (p === 'stained') { for (let k = 0; k < 8; k++) { const x = t.r.int(0, S - 1); for (let y = 0; y < t.r.int(6, 20); y++) t.over(x, y, C('#4a4030'), 0.25); } t.speck(C('#5a5040'), 0.05); }
  return t;
};
P.facade_panel = (t) => { P.concrete(t, '#c8cacc'); for (const g of [0, 16]) { t.hline(0, S - 1, g, C('#8a8c8e')); t.vline(g, 0, S - 1, C('#8a8c8e')); t.hline(0, S - 1, g + 1, C('#e4e6e8')); t.vline(g + 1, 0, S - 1, C('#e4e6e8')); } return t; };
P.plaster = (t, p) => render(t, colorParam(p, '#e8e0d0'), { dirty: p === 'dirty', cracks: p === 'dirty' ? 1 : 0.4 });
P.terracotta = (t, p) => {
  const c = colorParam(p, '#a05a3c');
  const ramp = rampOf(c, 5, 0.22, 6);
  const f = fbm(t.r, 3, 3, 0.5, 2, 0.5);
  t.map(f.map((v, k) => clamp(v * 0.6 + 0.2 + Math.sin(((k / S) | 0) * 0.5) * 0.08)), ramp, 0.6);
  return t;
};
P.roof = (t, p) => { // overlapping shingles: each course has rounded tails and throws a deep shadow on the one below
  const c = colorParam(p, '#8a3a2a');
  const ramp = rampOf(c, 7, 0.55, 12);
  const th = 8, tw = 8, grain = fbm(t.r, 4, 2);
  if (p === 'tin') { // corrugated sheet metal
    const f = new Float32Array(N);
    for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) f[y * S + x] = clamp(0.5 + Math.sin(x / 4 * Math.PI * 2) * 0.35 + (grain[y * S + x] - 0.5) * 0.2);
    t.map(f, ramp, 0.4); t.speck(C('#8a4a20'), 0.015); t.hline(0, S - 1, 15, ramp[1]); t.hline(0, S - 1, 16, ramp[5]);
    return t;
  }
  t.fill(ramp[0]);
  for (let row = 0; row < S / th + 1; row++) {
    const off = (row % 2) * (tw / 2);
    for (let tile = -1; tile <= S / tw; tile++) {
      const x0 = tile * tw + off, tone = (((tile + 7) * 7 + row * 3) % 5) / 5 - 0.4;
      for (let ly = 0; ly < th + 2; ly++) for (let lx = 0; lx < tw; lx++) {
        // a rounded tail: the bottom corners of each shingle are cut away
        const fromBottom = th + 1 - ly, edge = Math.min(lx, tw - 1 - lx);
        if (fromBottom < 2 - Math.min(2, edge)) continue;
        const y = row * th + ly - 2, x = x0 + lx;
        let v = 0.55 + tone * 0.35 + (1 - ly / (th + 2)) * 0.25 + (at(grain, x, y) - 0.5) * 0.25;
        if (p === 'kawara') v += Math.sin((lx + 0.5) / tw * Math.PI) * 0.22 - 0.1;
        if (lx === 0) v -= 0.22;
        if (lx === tw - 1) v += 0.05;
        if (ly <= 1) v += 0.12;
        const i = Math.max(1, Math.min(6, Math.round(clamp(v) * 6 + BAYER[(y + 64) & 7][(x + 64) & 7] * 0.5)));
        t.pw(x, y, ramp[i]);
      }
      // the shadow this course casts on the one below it
      for (let lx = 0; lx < tw; lx++) { t.mul(x0 + lx, row * th + th, 0.62); t.mul(x0 + lx, row * th + th + 1, 0.8); }
    }
  }
  return t;
};
P.thatch = (t) => {
  const ramp = R('#6e5222', '#86662c', '#9e7c38', '#b49244', '#c8a654', '#d8ba66');
  const f = fbm(t.r, 2, 3, 0.5, 6, 0.4);
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const ly = y % 8;
    const v = clamp(0.3 + Math.abs(Math.sin(x * 1.7 + f[y * S + x] * 5)) * 0.45 + (1 - ly / 8) * 0.2 - (ly === 7 ? 0.3 : 0));
    t.px(x, y, ramp[Math.round(v * 5)]);
  }
  return t;
};
P.ceramic_tiles = (t) => tiles(t, R('#cfd6d8', '#dae0e2', '#e4e9ea', '#eef2f2', '#f8fafa'), C('#9aa4a8'), 8, { tone: 0.1 });
P.checker_tiles = (t) => tiles(t, R('#1a1a1e', '#2a2a2e', '#d8d4cc', '#e6e2da', '#f2eee6'), C('#6a6862'), 16, { check: true, tone: 0.0 });
P.parquet = (t) => {
  const ramp = rampOf('#9a6a3a', 6, 0.45, 10);
  for (let by = 0; by < 4; by++) for (let bx = 0; bx < 4; bx++) {
    const horiz = (bx + by) % 2 === 0, tone = (t.r() - 0.5) * 0.25;
    for (let y = by * 8; y < by * 8 + 8; y++) for (let x = bx * 8; x < bx * 8 + 8; x++) {
      const along = horiz ? x : y, across = horiz ? y - by * 8 : x - bx * 8;
      let v = 0.45 + tone + Math.sin(along * 0.9 + across * 2.1) * 0.08 + (t.r() - 0.5) * 0.12;
      if (across % 4 === 3) v -= 0.3;
      t.px(x, y, ramp[Math.max(0, Math.min(5, Math.round(clamp(v) * 5)))]);
    }
  }
  return t;
};
P.porcelain = (t) => { t.smoothMap(fbm(t.r, 2, 2).map((v) => 0.6 + v * 0.3), R('#d8dcdc', '#e8ecec', '#f4f6f6', '#ffffff')); t.bevel(0, 0, S - 1, S - 1, 1.02, 0.86, 2); return t; };
P.terrazzo = (t) => { t.map(fbm(t.r, 4, 2), R('#c4c0b8', '#d0ccc4', '#dcd8d0'), 0.6); for (const c of ['#8a6a5a', '#5a6a7a', '#f4f4f0', '#3a3a3e', '#b07a4a']) t.speck(C(c), 0.035); return t; };
P.adobe = (t) => { const ramp = R('#a07850', '#b0885c', '#be966a', '#cca478', '#d8b086'); const f = fbm(t.r, 3, 3); const em = emboss(f, 3); t.map(f.map((v, k) => clamp(v * 0.6 + 0.2 + em[k])), ramp, 0.7); for (let k = 0; k < 14; k++) { const x = t.r.int(0, S - 1), y = t.r.int(0, S - 1); t.line(x, y, x + t.r.int(1, 3), y, C('#e0c8a0')); } return t; };
const BEAM = R('#2e2014', '#3c2a1a', '#4a3420', '#583e28');
P.timber_frame = (t) => { render(t, C('#ecdcb8'), { cracks: 0.3 }); for (const [x0, y0, x1, y1] of [[0, 0, S - 1, 2], [0, S - 3, S - 1, S - 1], [0, 0, 2, S - 1], [S - 3, 0, S - 1, S - 1]]) { t.rect(x0, y0, x1, y1, BEAM[2]); } t.bevel(3, 3, S - 4, S - 4, 0.85, 1.1); for (let k = 0; k < S; k++) { t.px(k, 1, BEAM[3]); t.px(1, k, BEAM[3]); } return t; };
P.timber_cross = (t) => { P.timber_frame(t); for (let k = 3; k < S - 3; k++) { for (const o of [-1, 0, 1]) { t.px(k, k + o, BEAM[2]); t.px(S - 1 - k, k + o, BEAM[2]); } t.px(k, k - 1, BEAM[3]); } return t; };
P.column_side = (t) => { const ramp = R('#b8b4a8', '#c8c4b8', '#d8d4c8', '#e6e2d6', '#f2eee4'); for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) { const flute = Math.cos((x % 6) / 6 * Math.PI * 2); t.px(x, y, ramp[Math.round(clamp(0.55 + flute * 0.3 + (t.r() - 0.5) * 0.15 - Math.abs(x - 16) / 40) * 4)]); } return t; };
P.column_top = (t) => { t.map(fbm(t.r, 3, 2), R('#c8c4b8', '#d8d4c8', '#e6e2d6'), 0.5); t.ring(16, 16, 13, C('#a8a49a'), 1); t.ring(16, 16, 9, C('#b8b4aa'), 0.6); return t; };
P.chimney_top = (t) => { P.bricks(t); t.rect(8, 8, 23, 23, C('#141210')); t.bevel(8, 8, 23, 23, 0.6, 1.3); return t; };
P.smokestack = (t) => { brickwork(t, R('#3a2620', '#4a3028', '#5a3a30', '#6a4438'), R('#3a3632', '#44403a', '#4e4a44')); for (let k = 0; k < N; k++) if (t.r() < 0.18) t.mul(k % S, (k / S) | 0, 0.6); return t; };
P.metal_plate = (t) => metal(t, C('#747a82'), { rivets: true, seams: [] });
P.metal_grate = (t) => { t.clearAll(); const ramp = rampOf('#5e646c', 4, 0.4, 4); for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) { const gx = x % 8 < 2, gy = y % 8 < 2; if (gx || gy) t.px(x, y, ramp[gx && gy ? 3 : (x % 8 === 0 || y % 8 === 0) ? 2 : 1]); } return t; };
P.rusted_iron = (t) => { metal(t, C('#7a4a2e'), { rivets: true }); const f = fbm(t.r, 4, 3); const rust = R('#5a2810', '#7a3a18', '#9a5022', '#b86a30'); for (let k = 0; k < N; k++) if (f[k] > 0.45) t.px(k % S, (k / S) | 0, rust[Math.min(3, Math.floor((f[k] - 0.45) * 7))]); t.border(C('#3a2010')); return t; };
P.iron_block = (t) => { metal(t, C('#c4c8cc'), { bevel: 2 }); for (const y of [10, 21]) { t.hline(3, S - 4, y, C('#9a9ea4')); t.hline(3, S - 4, y + 1, C('#e8ecf0')); } return t; };
P.gold_block = (t) => { metal(t, C('#e0b028'), { bevel: 2 }); for (let k = 0; k < 8; k++) t.over(5 + k, 12 - k, C('#fff4b0'), 0.6); t.speck(C('#fff0a0'), 0.03); return t; };
P.copper_block = (t) => { metal(t, C('#c06c44'), { bevel: 2 }); t.speck(C('#e8a070'), 0.04); return t; };
P.oxidized_copper = (t) => { metal(t, C('#4e9a7e'), { bevel: 2 }); const f = fbm(t.r, 4, 2); for (let k = 0; k < N; k++) if (f[k] > 0.6) t.px(k % S, (k / S) | 0, C('#6ec4a0')); else if (f[k] < 0.2) t.px(k % S, (k / S) | 0, C('#a0623e')); return t; };
P.brass_block = (t) => { metal(t, C('#c09a44'), { bevel: 2, rivets: true }); return t; };
P.gear_block = (t) => {
  metal(t, C('#3e3e44'), {});
  const g = rampOf('#c09a44', 4, 0.4, 6);
  t.disc(16, 16, 11, g[1]); t.disc(15, 15, 9.5, g[2]); t.disc(16, 16, 4, C('#22222a')); t.ring(16, 16, 4, g[3], 0.6);
  for (let k = 0; k < 10; k++) { const a = k / 10 * Math.PI * 2; t.rect(Math.round(16 + Math.cos(a) * 12.5) - 1, Math.round(16 + Math.sin(a) * 12.5) - 1, Math.round(16 + Math.cos(a) * 12.5) + 1, Math.round(16 + Math.sin(a) * 12.5) + 1, g[1]); }
  return t;
};
P.pipe_side = (t) => { const ramp = rampOf('#8a6a48', 6, 0.5, 8); for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) t.px(x, y, ramp[Math.round(clamp(0.2 + Math.sin(y / (S - 1) * Math.PI) * 0.7 + BAYER[y & 7][x & 7] * 0.15) * 5)]); for (const x of [6, 25]) { t.vline(x, 0, S - 1, ramp[0]); t.vline(x + 1, 0, S - 1, ramp[5]); } return t; };
P.pipe_end = (t) => { metal(t, C('#8a6a48'), {}); t.disc(16, 16, 6, C('#140e0a')); t.ring(16, 16, 7, C('#b08a60'), 0.8); return t; };
P.steel_beam = (t) => { metal(t, C('#566068'), {}); t.rect(0, 0, S - 1, 4, C('#4a525a')); t.rect(0, S - 5, S - 1, S - 1, C('#4a525a')); for (let x = 3; x < S; x += 8) { t.px(x, 2, C('#a8b0b8')); t.px(x, S - 3, C('#a8b0b8')); } return t; };
P.steel_beam_end = (t) => { t.fill(C('#2a3036')); t.rect(2, 2, S - 3, 7, C('#6a7078')); t.rect(2, S - 8, S - 3, S - 3, C('#6a7078')); t.rect(13, 2, 18, S - 3, C('#6a7078')); t.bevel(2, 2, S - 3, 7); return t; };
P.boiler_side = (t) => { metal(t, C('#5a4434'), { seams: [6, 25] }); for (let x = 2; x < S; x += 6) { t.px(x, 4, C('#d0a868')); t.px(x, 27, C('#d0a868')); } return t; };
P.boiler_front = (t) => { P.boiler_side(t); t.rect(8, 13, 23, 27, C('#140c0a')); t.rect(10, 17, 21, 25, C('#e05a10')); for (let k = 0; k < 14; k++) t.px(t.r.int(10, 21), t.r.int(17, 25), C('#ffc040')); t.disc(16, 7, 3.2, C('#d8d0c0')); t.disc(16, 7, 1.2, C('#2a2a2a')); return t; };
P.boiler_top = (t) => { metal(t, C('#4a3828'), {}); t.disc(16, 16, 6, C('#1a1410')); t.ring(16, 16, 6.5, C('#8a6a4a'), 0.7); return t; };
P.glass = (t) => pane(t, C('#d0e0e8'), C('#c4dcec'), 30, { fw: 1 });
P.glass_tinted = (t) => pane(t, C('#16161c'), C('#28283a'), 160, { fw: 1 });
P.glass_blue = (t) => pane(t, C('#3a5a88'), C('#5a8ad0'), 130, { fw: 1 });
P.glass_teal = (t) => { pane(t, C('#2a5a62'), C('#4a9aa4'), 140, { fw: 1 }); t.hline(0, S - 1, 15, C('#2a5a62')); return t; };
P.steel_window = (t) => { pane(t, C('#1c1e22'), C('#b4d0e0'), 36, { fw: 2 }); t.rect(15, 0, 16, S - 1, C('#1c1e22')); return t; };
P.window_frame = (t) => pane(t, C('#5a4028'), C('#c8e0f0'), 40, { fw: 2, cross: true });
P.stained_glass = (t) => {
  t.clearAll();
  const cols = R('#b82828', '#2a48b8', '#d8b828', '#2a9a48', '#8a38b8', '#d86a28');
  const w = worley(t.r, 4, 0.9);
  for (let k = 0; k < N; k++) {
    const x = k % S, y = (k / S) | 0;
    if (w.f2[k] - w.f1[k] < 1.1) { t.px(x, y, C('#16141a')); continue; }
    const c = cols[w.id[k] % cols.length];
    t.px(x, y, mul(c, 0.85 + (1 - w.f1[k] / 8) * 0.3), 190);
  }
  t.border(C('#16141a'));
  return t;
};
P.iron_bars = (t) => { t.clearAll(); const ramp = rampOf('#56565c', 4, 0.5, 4); for (let x = 2; x < S; x += 8) { t.vline(x, 0, S - 1, ramp[2]); t.vline(x + 1, 0, S - 1, ramp[1]); t.vline(x - 1, 0, S - 1, ramp[3]); } for (const y of [2, S - 3]) { t.hline(0, S - 1, y, ramp[1]); t.hline(0, S - 1, y - 1, ramp[3]); } return t; };
P.neon = (t, p) => {
  t.fill(C('#101014'));
  const c = C(p || '#3cf0ff'), glow = mul(c, 0.35), core = mixc(c, [255, 255, 255], 0.55);
  const tube = (x0, y0, x1, y1) => { t.rect(x0 - 1, y0 - 1, x1 + 1, y1 + 1, glow); t.rect(x0, y0, x1, y1, c); };
  tube(4, 5, 27, 6); tube(4, 25, 27, 26); tube(4, 5, 5, 26); tube(26, 5, 27, 26); tube(10, 12, 21, 13); tube(10, 18, 21, 19);
  t.hline(5, 26, 5, core); t.hline(5, 26, 25, core); t.hline(11, 20, 12, core);
  return t;
};
P.lamp_block = (t) => { t.fill(C('#f8e6a8')); t.map(fbm(t.r, 3, 2).map((v) => 0.5 + v * 0.5), R('#e8c870', '#f4dc90', '#fcecb0', '#fff8d8'), 0.5); for (const g of [0, 15, 16, 31]) { t.hline(0, S - 1, g, C('#8a6e3c')); t.vline(g, 0, S - 1, C('#8a6e3c')); } return t; };
P.led_panel = (t) => { t.fill(C('#f4f6fa')); t.map(fbm(t.r, 2, 2).map((v) => 0.75 + v * 0.25), R('#e8ecf2', '#f2f5fa', '#fafcff', '#ffffff'), 0.4); t.border(C('#9aa0a8'), 255, 2); return t; };
P.lamp_top = (t) => { t.fill(C('#2a2a2e')); t.rect(8, 8, 23, 23, C('#ffe8a0')); t.rect(11, 11, 20, 20, C('#fff8d8')); return t; };
P.lamp_post = (t) => { metal(t, C('#2e2e32'), { bevel: 0 }); t.vline(15, 0, S - 1, C('#4a4a50')); t.vline(16, 0, S - 1, C('#1e1e22')); return t; };
P.signal_box = (t) => { metal(t, C('#24262a'), {}); return t; };
P.signal_face = (t) => {
  metal(t, C('#1e2024'), {});
  for (const [cy, col] of [[7, '#ff3a2a'], [16, '#ffb020'], [25, '#34e070']]) { t.disc(16, cy, 4.2, C('#0c0c0e')); t.disc(16, cy, 3.4, C(col)); t.disc(15, cy - 1, 1.3, mixc(C(col), [255, 255, 255], 0.6)); }
  return t;
};
P.scrap_heap = (t) => {
  rock(t, R('#2e2620', '#3e3228', '#4e3e32', '#5e4a3c', '#6e5848'), { cells: 6, emboss: 5, cracks: 0 });
  for (let k = 0; k < 9; k++) { const x = t.r.int(0, S - 6), y = t.r.int(0, S - 3), c = t.r.pick(R('#8a4a2a', '#9aa0a8', '#6a6e74', '#b0703a')); t.rect(x, y, x + t.r.int(2, 5), y + t.r.int(1, 2), c); t.hline(x, x + 3, y, mixc(c, [255, 255, 255], 0.3)); }
  return t;
};
P.sail = (t) => { t.map(fbm(t.r, 2, 2, 0.5, 0.5, 2), R('#d8d0b8', '#e4dcc4', '#eee6d0', '#f6f0de'), 0.5); for (let y = 6; y < S; y += 10) t.hline(0, S - 1, y, C('#c0b8a0')); return t; };
P.wool = (t, p) => knit(t, colorParam(p, '#e8e8e8'));
P.lacquer_red = (t) => { const ramp = rampOf('#b02822', 6, 0.4, 8); t.smoothMap(fbm(t.r, 2, 3, 0.5, 3, 0.5).map((v) => 0.35 + v * 0.4), ramp); for (let k = 0; k < 9; k++) t.over(4 + k, 12 - k, C('#ff9a8a'), 0.3); t.bevel(0, 0, S - 1, S - 1, 1.1, 0.75); return t; };
P.tatami = (t) => {
  const ramp = R('#8a8048', '#9c9254', '#aea462', '#bcb26e', '#c8c07c');
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) t.px(x, y, ramp[Math.round(clamp(0.5 + Math.sin(y * 2.2) * 0.25 + (t.r() - 0.5) * 0.25) * 4)]);
  t.rect(0, 0, S - 1, 2, C('#2a3a2a')); t.rect(0, S - 3, S - 1, S - 1, C('#2a3a2a')); t.hline(0, S - 1, 1, C('#4a5a3a'));
  return t;
};
P.paper_screen = (t) => {
  t.fill(C('#ece4cc'));
  t.map(fbm(t.r, 4, 2).map((v) => 0.55 + v * 0.35), R('#ddd4b8', '#e6dec6', '#eee8d4', '#f6f2e4'), 0.4);
  const w = C('#3e2a1c');
  t.rect(0, 0, S - 1, 1, w); t.rect(0, S - 2, S - 1, S - 1, w); t.rect(0, 0, 1, S - 1, w); t.rect(S - 2, 0, S - 1, S - 1, w);
  for (const g of [8, 16, 24]) { t.hline(1, S - 2, g, w); t.vline(g, 1, S - 2, w); }
  return t;
};
// -- the lost civilisation: pale weathered stone with gold inlay and blue rune light
const ANC = R('#6c7072', '#7c8082', '#8c9092', '#9ca0a1', '#acb0b0', '#bcbfbe');
const ANCM = R('#5e5e66', '#6e6e76');
P.ancient_bricks = (t) => { brickwork(t, ANC, ANCM.concat([C('#7c7c84')]), { bh: 8, bw: 16, m: 1, shift: 4, chips: 0.6 }); for (let k = 0; k < 3; k++) t.px(t.r.int(0, S - 1), t.r.int(0, S - 1), C('#c8a050')); return t; };
P.ancient_bricks_mossy = (t) => { P.ancient_bricks(t); const m = fbm(t.r, 3, 3); const moss = R('#2c4e22', '#3a622a', '#4a7832', '#5c8e3c'); for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) { const v = m[y * S + x] + (1 - y / S) * 0.2; if (v > 0.6) t.px(x, y, moss[Math.min(3, Math.floor((v - 0.6) * 10))]); } return t; };
P.ancient_bricks_cracked = (t) => { P.ancient_bricks(t); for (let k = 0; k < 5; k++) crack(t, C('#3a3c40'), C('#c8ccca'), 10); return t; };
P.ancient_tiles = (t) => {
  tiles(t, R('#8c8a84', '#9c9a94', '#acaaa4', '#bcbab4', '#cccac4'), C('#5a5850'), 16, { tone: 0.15 });
  for (const [cx, cy] of [[7.5, 7.5], [23.5, 23.5]]) { t.ring(cx, cy, 4.5, C('#b89a50'), 0.6); t.px(cx, cy, C('#d8b860')); }
  for (const [cx, cy] of [[23.5, 7.5], [7.5, 23.5]]) { t.line(cx - 4, cy, cx + 4, cy, C('#b89a50')); t.line(cx, cy - 4, cx, cy + 4, C('#b89a50')); }
  return t;
};
P.ancient_glyphs = (t) => {
  rock(t, R('#7e7a6c', '#8e8a7c', '#9e9a8c', '#aeaa9c', '#bebaac'), { cells: 3, emboss: 2, cracks: 1 });
  const ink = C('#4a463c'), gold = C('#c8a048');
  for (let gy = 0; gy < 3; gy++) for (let gx = 0; gx < 3; gx++) { // a 3x3 field of carved signs
    const x0 = 3 + gx * 9, y0 = 3 + gy * 9, kind = t.r.int(0, 5);
    if (kind === 0) { t.ring(x0 + 3, y0 + 3, 3, ink, 0.6); t.px(x0 + 3, y0 + 3, gold); }
    else if (kind === 1) { t.line(x0, y0 + 6, x0 + 3, y0, ink); t.line(x0 + 3, y0, x0 + 6, y0 + 6, ink); t.hline(x0 + 1, x0 + 5, y0 + 4, ink); }
    else if (kind === 2) { t.vline(x0 + 3, y0, y0 + 6, ink); t.hline(x0, x0 + 6, y0 + 2, ink); t.px(x0, y0 + 3, gold); t.px(x0 + 6, y0 + 3, gold); }
    else if (kind === 3) { t.rect(x0 + 1, y0 + 1, x0 + 5, y0 + 5, ink); t.rect(x0 + 2, y0 + 2, x0 + 4, y0 + 4, C('#a8a496')); t.px(x0 + 3, y0 + 3, gold); }
    else if (kind === 4) { for (let k = 0; k < 4; k++) t.px(x0 + k * 2, y0 + 6 - k * 2, ink); t.line(x0, y0, x0 + 6, y0, ink); }
    else { t.disc(x0 + 3, y0 + 3, 2, ink); t.vline(x0 + 3, y0 + 5, y0 + 6, ink); t.px(x0 + 3, y0 + 2, gold); }
  }
  return t;
};
P.ancient_pillar = (t) => {
  const ramp = R('#8e8c84', '#9e9c94', '#aeaca4', '#bebcb4', '#cecdc6');
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) { const flute = Math.cos((x % 8) / 8 * Math.PI * 2); t.px(x, y, ramp[Math.round(clamp(0.5 + flute * 0.3 + (t.r() - 0.5) * 0.18 - Math.abs(x - 16) / 48) * 4)]); }
  for (const y of [0, 1, S - 2, S - 1]) t.hline(0, S - 1, y, C('#b89a50'));
  t.hline(0, S - 1, 2, C('#6e6c64')); t.hline(0, S - 1, S - 3, C('#6e6c64'));
  return t;
};
P.ancient_pillar_top = (t) => { t.map(fbm(t.r, 3, 2), R('#9e9c94', '#aeaca4', '#bebcb4'), 0.5); t.ring(16, 16, 13, C('#b89a50'), 0.8); t.ring(16, 16, 8, C('#7e7c74'), 0.6); return t; };
P.ancient_trim = (t) => {
  brickwork(t, ANC, ANCM.concat([C('#7c7c84')]), { bh: 16, bw: 32, m: 1 });
  const g = rampOf('#c8a040', 4, 0.5, 8);
  t.rect(0, 11, S - 1, 20, g[1]); t.hline(0, S - 1, 11, g[3]); t.hline(0, S - 1, 20, g[0]);
  for (let x = 2; x < S; x += 8) { t.rect(x, 13, x + 3, 18, g[2]); t.px(x, 13, g[3]); t.px(x + 3, 18, g[0]); }
  return t;
};
P.rune_lamp = (t) => {
  brickwork(t, ANC, ANCM.concat([C('#7c7c84')]), { bh: 16, bw: 32, m: 1 });
  t.disc(16, 16, 10, C('#24343e'));
  t.disc(16, 16, 8.5, C('#6ad0f0')); t.disc(16, 16, 6, C('#aeeaff')); t.disc(15, 15, 3, C('#f0fcff'));
  for (let k = 0; k < 4; k++) { const a = k / 4 * Math.PI * 2 + 0.785; t.line(16 + Math.cos(a) * 9, 16 + Math.sin(a) * 9, 16 + Math.cos(a) * 13, 16 + Math.sin(a) * 13, C('#c8a048')); }
  return t;
};
P.ancient_core = (t) => { // a captive light: a radiant orb in a gilded cage, swirling within
  const f = fbm(t.r, 2, 3);
  t.fill(C('#1a2a36'));
  for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
    const dx = x + 0.5 - 16, dy = y + 0.5 - 16, d = Math.hypot(dx, dy) / 13;
    if (d > 1) continue;
    const swirl = Math.sin(Math.atan2(dy, dx) * 3 + d * 9 + f[y * S + x] * 4) * 0.5 + 0.5;
    const v = clamp((1 - d) * 0.85 + swirl * 0.2 + (-dx - dy) * 0.012);
    t.px(x, y, mixc(mixc(C('#1e78b8'), C('#62d4f6'), clamp(v * 1.5)), C('#f6feff'), clamp((v - 0.55) * 2.2)));
  }
  const g = rampOf('#c8a040', 4, 0.5, 8);
  t.ring(16, 16, 13.5, g[1], 0.9); t.ring(16, 16, 14.5, g[0], 0.6);
  for (let k = 0; k < 4; k++) { const a = k / 4 * Math.PI * 2 + 0.785; for (let r = 11; r < 16; r++) t.px(16 + Math.cos(a) * r, 16 + Math.sin(a) * r, g[2]); }
  t.disc(12, 11, 2, C('#ffffff'));
  return t;
};
P.jade_block = (t) => { const ramp = rampOf('#3e9a6e', 6, 0.5, 10); t.smoothMap(fbm(t.r, 3, 4, 0.55).map((v) => 0.25 + v * 0.6), ramp); for (let k = 0; k < 2; k++) { let x = t.r() * S, y = 0; while (y < S) { t.over(x, y, C('#d8f4e4'), 0.5); x += (t.r() - 0.5) * 2; y++; } } t.bevel(0, 0, S - 1, S - 1, 1.12, 0.78); return t; };

// ================================================================================================ furniture & fixtures
const WOODR = (hex) => rampOf(hex, 6, 0.5, 10);
const brassC = C('#d4b060');
P.bed = (t, p) => { // top: pillow at the head (upper half of the texture), folded sheet, blanket over the foot half
  const c = p === 'straw' ? C('#c8a85a') : colorParam(p, '#a02722');
  const blanket = rampOf(c, 5, 0.35, 8);
  if (p === 'bedroll') { t.map(fbm(t.r, 3, 2), rampOf('#6a7a4a', 5, 0.35, 8), 0.6); for (let y = 4; y < S; y += 9) { t.hline(0, S - 1, y, C('#3e4a2a')); } t.rect(0, 2, S - 1, 9, C('#8a7656')); return t; }
  knit(t, c);
  for (let y = 0; y < 13; y++) for (let x = 0; x < S; x++) t.px(x, y, mixc(C('#f0ece2'), C('#d8d2c4'), clamp((Math.abs(x - 16) / 16) * 0.6 + (y < 2 || y > 10 ? 0.4 : 0))));
  t.rect(3, 3, S - 4, 10, C('#f8f6f0')); t.bevel(3, 3, S - 4, 10, 1.05, 0.88);
  t.rect(0, 13, S - 1, 15, C('#f4f0e8')); t.hline(0, S - 1, 15, mul(c, 0.7));
  for (let y = 16; y < S; y++) for (let x = 0; x < S; x += 8) t.px(x, y, blanket[1]);
  return t;
};
P.chest_side = (t) => { planks(t, WOODR('#8e5e30'), { ph: 8 }); t.border(C('#3a2412'), 255, 2); t.hline(2, S - 3, 12, C('#3a2412')); t.hline(2, S - 3, 13, C('#5a3a1e')); return t; };
P.chest_top = (t) => { planks(t, WOODR('#8e5e30'), { ph: 8, vertical: true }); t.border(C('#3a2412'), 255, 2); return t; };
P.chest_front = (t) => { P.chest_side(t); t.rect(13, 9, 18, 17, C('#2a1a0c')); t.rect(14, 10, 17, 16, brassC); t.px(15, 13, C('#2a1a0c')); t.px(16, 13, C('#2a1a0c')); return t; };
P.barrel_side = (t) => { const ramp = WOODR('#7e5230'); for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) { const stave = x % 6; t.px(x, y, ramp[Math.round(clamp(0.35 + Math.sin(stave / 6 * Math.PI) * 0.35 + (t.r() - 0.5) * 0.2 - (stave === 0 ? 0.25 : 0)) * 5)]); } for (const y of [4, 5, 26, 27]) t.hline(0, S - 1, y, y % 2 ? C('#62646a') : C('#3e4046')); return t; };
P.barrel_top = (t) => { logEnd(t, WOODR('#8a5c34'), rampOf('#3e4046', 4, 0.4, 4)); for (let x = 4; x < S - 4; x += 6) t.vline(x, 3, S - 4, C('#5a3a1c')); return t; };
P.crate = (t) => { planks(t, WOODR('#a07a48'), { ph: 8 }); const w = C('#5e4224'); t.rect(0, 0, S - 1, 2, w); t.rect(0, S - 3, S - 1, S - 1, w); t.rect(0, 0, 2, S - 1, w); t.rect(S - 3, 0, S - 1, S - 1, w); for (let k = 2; k < S - 2; k++) { t.px(k, S - 1 - k, w); t.px(k + 1, S - 1 - k, w); } t.bevel(0, 0, S - 1, S - 1, 1.12, 0.78, 2); return t; };
P.bookshelf = (t) => {
  planks(t, WOODR('#7e5632'), { ph: 16 });
  const cols = R('#8a2020', '#204a8a', '#2a6a2a', '#8a6a20', '#5a2a6a', '#3a3a3a', '#a05a20', '#1e5a5a', '#6a1e3a');
  for (const row of [2, 18]) {
    t.rect(1, row, S - 2, row + 12, C('#2a1a0e'));
    let x = 2;
    while (x < S - 2) {
      const w = t.r.int(2, 3), h = t.r.int(8, 12), c = t.r.pick(cols);
      if (x + w > S - 2) break;
      if (t.r() < 0.12) { // a leaning book
        for (let k = 0; k < h - 1; k++) t.px(x + Math.round(k * 0.25), row + 12 - k, c);
        x += 2; continue;
      }
      t.rect(x, row + 13 - h, x + w - 1, row + 12, c);
      t.vline(x, row + 13 - h, row + 12, mixc(c, [255, 255, 255], 0.25));
      t.hline(x, x + w - 1, row + 15 - h, C('#d8c070'));
      x += w;
    }
  }
  return t;
};
P.books_pile = (t) => { t.clearAll(); const cols = R('#8a2020', '#204a8a', '#2a6a2a', '#8a6a20', '#5a2a6a'); let y = 31; for (let k = 0; k < 5; k++) { const x0 = t.r.int(3, 9), x1 = t.r.int(22, 28); t.rect(x0, y - 4, x1, y, cols[k]); t.hline(x0 + 1, x1, y - 2, C('#ece4cc')); t.vline(x0, y - 4, y, mul(cols[k], 0.7)); y -= 5; } return t; };
P.counter_front = (t) => { planks(t, WOODR('#6e4a2c'), { ph: 8, vertical: true }); t.rect(0, 0, S - 1, 4, C('#4a3220')); t.rect(5, 9, 26, 27, mul(C('#6e4a2c'), 0.82)); t.bevel(5, 9, 26, 27, 0.8, 1.15); t.rect(14, 12, 17, 13, brassC); return t; };
P.counter_side = (t) => { planks(t, WOODR('#6e4a2c'), { ph: 8, vertical: true }); t.rect(0, 0, S - 1, 4, C('#4a3220')); return t; };
P.counter_top = (t) => { t.smoothMap(fbm(t.r, 3, 3, 0.5, 2, 0.5).map((v) => 0.3 + v * 0.4), R('#4e3820', '#5e4428', '#6e5232', '#7e603c')); t.bevel(0, 0, S - 1, S - 1, 1.15, 0.75, 2); return t; };
P.shop_counter_side = (t) => { planks(t, WOODR('#7e5230'), { ph: 8 }); t.rect(0, 0, S - 1, 4, C('#3a2a18')); t.rect(4, 9, 27, 27, C('#c8a860')); t.rect(6, 11, 25, 25, C('#7e5230')); t.bevel(6, 11, 25, 25, 0.85, 1.12); return t; };
P.desk_side = (t) => { planks(t, WOODR('#5e3c22'), { ph: 8 }); t.rect(4, 8, 27, 15, mul(C('#5e3c22'), 0.75)); t.bevel(4, 8, 27, 15, 1.15, 0.8); t.rect(15, 11, 16, 12, brassC); return t; };
P.desk_top = (t) => { t.smoothMap(fbm(t.r, 3, 2, 0.5, 2, 0.5).map((v) => 0.3 + v * 0.3), R('#3e2814', '#4e341c', '#5e4026')); t.rect(5, 7, 19, 22, C('#ece4cc')); for (let y = 10; y < 21; y += 3) t.hline(7, 7 + t.r.int(7, 11), y, C('#4a4a4e')); t.rect(23, 6, 25, 8, C('#20202a')); t.line(22, 22, 27, 12, C('#e8d8a0')); return t; };
P.dresser_front = (t) => { planks(t, WOODR('#7e5230'), { ph: 16 }); for (const y of [2, 12, 22]) { t.rect(2, y, S - 3, y + 7, mul(C('#7e5230'), 0.88)); t.bevel(2, y, S - 3, y + 7); t.rect(14, y + 3, 17, y + 4, brassC); } return t; };
P.wardrobe_front = (t) => { planks(t, WOODR('#5e3c22'), { ph: 32, vertical: true }); t.border(C('#3a2414'), 255, 2); t.rect(15, 0, 16, S - 1, C('#2a1a0e')); for (const x0 of [3, 18]) { t.rect(x0, 4, x0 + 10, 27, mul(C('#5e3c22'), 0.88)); t.bevel(x0, 4, x0 + 10, 27); } t.rect(12, 15, 13, 17, brassC); t.rect(18, 15, 19, 17, brassC); return t; };
P.keg_front = (t) => { P.barrel_top(t); t.rect(14, 18, 17, 28, C('#8a8a90')); t.rect(13, 18, 18, 20, C('#a0a0a8')); return t; };
P.fireplace_front = (t) => {
  P.bricks(t);
  t.rect(5, 11, 26, 31, C('#120c08')); t.bevel(5, 11, 26, 31, 0.6, 1.2);
  for (let x = 8; x < 24; x++) { const h = 3 + Math.abs(Math.sin(x * 1.3)) * 9; for (let y = 0; y < h; y++) t.px(x, 29 - y, mixc(C('#ff4a10'), C('#ffd060'), y / h)); }
  t.rect(7, 28, 24, 30, C('#3a2010')); for (let k = 0; k < 10; k++) t.px(t.r.int(8, 23), t.r.int(26, 30), C('#ffb040'));
  return t;
};
P.stove_front = (t) => { metal(t, C('#2a2a2e'), {}); t.rect(6, 15, 25, 27, C('#141416')); t.rect(8, 18, 23, 25, C('#a03010')); for (let k = 0; k < 8; k++) t.px(t.r.int(8, 23), t.r.int(18, 25), C('#ff7020')); for (const x of [6, 22]) t.rect(x, 4, x + 3, 7, C('#c8c8c8')); return t; };
P.stove_side = (t) => metal(t, C('#2a2a2e'), {});
P.stove_top = (t) => { metal(t, C('#2a2a2e'), {}); for (const [x, y] of [[9, 9], [22, 22], [22, 9], [9, 22]]) { t.ring(x, y, 5, C('#4a4a50'), 0.8); t.ring(x, y, 2.5, C('#3a3a40'), 0.6); } return t; };
P.sink_top = (t) => { P.porcelain(t); t.rect(5, 5, 26, 26, C('#9aa4ac')); t.bevel(5, 5, 26, 26, 0.75, 1.15); t.disc(16, 17, 1.6, C('#3a3a42')); t.rect(15, 0, 16, 7, C('#c0c4cc')); t.rect(13, 6, 18, 7, C('#d8dce2')); return t; };
P.bathtub_top = (t) => { P.porcelain(t); t.rect(4, 4, 27, 27, C('#a8c0d4')); t.bevel(4, 4, 27, 27, 0.75, 1.15); for (let k = 0; k < 6; k++) t.hline(7 + k * 2, 14 + k * 2, 8 + k * 3, C('#c8dcec')); return t; };
P.washtub_top = (t) => { logEnd(t, WOODR('#7a5a3a'), rampOf('#4a4a4e', 4, 0.4, 4)); t.disc(16, 16, 11, C('#7a96aa')); t.disc(14, 14, 4, C('#a8c0d0')); return t; };
P.privy_top = (t) => { planks(t, WOODR('#8a6a40'), {}); t.ellipse(16, 16, 7, 6, C('#141210')); t.ring(16, 16, 7, C('#5a4026'), 0.8); return t; };
P.clock_front = (t) => { planks(t, WOODR('#5a3a22'), { ph: 32, vertical: true }); t.disc(16, 13, 10, C('#c8a050')); t.disc(16, 13, 8.5, C('#f2ead4')); for (let k = 0; k < 12; k++) { const a = k / 12 * Math.PI * 2; t.px(16 + Math.cos(a) * 7, 13 + Math.sin(a) * 7, C('#3a3a3a')); } t.line(16, 13, 16, 7, C('#1a1a1a')); t.line(16, 13, 20, 15, C('#1a1a1a')); t.rect(14, 25, 17, 30, C('#c8a050')); return t; };
P.register_front = (t) => { metal(t, C('#4a4a52'), {}); t.rect(4, 4, 27, 12, C('#0e2a14')); t.hline(7, 22, 8, C('#7cff9a')); t.hline(7, 15, 10, C('#4ac070')); for (let y = 16; y < 28; y += 4) for (let x = 5; x < 27; x += 6) { t.rect(x, y, x + 3, y + 2, C('#c8c8cc')); t.hline(x, x + 3, y + 2, C('#7a7a80')); } return t; };
P.register_side = (t) => metal(t, C('#4a4a52'), {});
P.register_top = (t) => { metal(t, C('#5a5a62'), {}); t.rect(6, 6, 25, 25, C('#3a3a42')); return t; };
P.terminal_front = (t) => { metal(t, C('#363a40'), {}); t.rect(3, 3, 28, 20, C('#04100a')); for (let y = 5; y < 19; y += 3) t.hline(5, 5 + t.r.int(6, 20), y, C('#5aff80')); t.px(6, 17, C('#c0ffd0')); t.rect(4, 23, 27, 28, C('#262a30')); for (let x = 5; x < 27; x += 3) t.px(x, 25, C('#8a9098')); return t; };
P.terminal_side = (t) => { metal(t, C('#363a40'), {}); for (let y = 6; y < 26; y += 3) t.hline(8, 23, y, C('#24282e')); return t; };
P.vending_front = (t) => { metal(t, C('#a82020'), {}); t.rect(3, 3, 20, 27, C('#14141c')); for (let y = 5; y < 26; y += 5) for (let x = 5; x < 19; x += 4) { const c = t.r.pick(R('#f0c020', '#30a0e0', '#e04040', '#40c060', '#f4f4f4')); t.rect(x, y, x + 2, y + 3, c); t.px(x, y, mixc(c, [255, 255, 255], 0.5)); } t.rect(23, 6, 27, 14, C('#c8c8cc')); t.rect(23, 18, 27, 21, C('#101014')); return t; };
P.vending_side = (t) => { metal(t, C('#a82020'), {}); t.rect(4, 4, 27, 27, C('#c02a2a')); return t; };
P.altar_side = (t) => { rock(t, R('#a8a498', '#b8b4a8', '#c8c4b8', '#d6d2c6'), { cells: 3, emboss: 1.5, cracks: 0 }); t.rect(0, 0, S - 1, 6, C('#7a1424')); t.hline(0, S - 1, 6, C('#d8b040')); t.hline(0, S - 1, 7, C('#a88830')); return t; };
P.altar_top = (t) => { knit(t, C('#7a1424')); t.border(C('#d8b040'), 255, 2); t.rect(15, 5, 16, 26, C('#d8b040')); t.rect(9, 11, 22, 12, C('#d8b040')); return t; };
P.lectern_top = (t) => { planks(t, WOODR('#6a4428'), {}); t.rect(4, 6, 27, 25, C('#ece4cc')); t.vline(15, 6, 25, C('#8a7a5a')); t.vline(16, 6, 25, C('#c8b890')); for (let y = 9; y < 24; y += 3) { t.hline(6, 13, y, C('#5a5a5a')); t.hline(18, 25, y, C('#5a5a5a')); } return t; };
P.statue_front = (t) => { rock(t, R('#9a968a', '#aaa69a', '#bab6aa', '#cac6ba', '#d8d4c8'), { cracks: 0, emboss: 1.5 }); const c = C('#e2ded2'), sh = C('#a8a498'); t.disc(16, 7, 4.5, c); t.rect(10, 12, 21, 28, c); t.rect(6, 13, 9, 22, c); t.rect(22, 13, 25, 22, c); t.vline(21, 12, 28, sh); t.vline(25, 13, 22, sh); t.rect(9, 29, 22, 31, sh); return t; };
P.statue_side = (t) => { rock(t, R('#9a968a', '#aaa69a', '#bab6aa', '#cac6ba'), { cracks: 0, emboss: 1.5 }); t.rect(12, 12, 19, 28, C('#d8d4c8')); t.disc(16, 7, 4, C('#e2ded2')); return t; };
P.statue_top = (t) => rock(t, R('#a8a498', '#b8b4a8', '#c8c4b8'), { cracks: 0 });
P.gravestone = (t) => { rock(t, R('#5e5e62', '#6e6e72', '#7e7e82', '#8e8e92', '#9e9ea2'), { cracks: 2 }); t.rect(14, 6, 17, 22, C('#4a4a4e')); t.rect(9, 10, 22, 13, C('#4a4a4e')); t.speck(C('#4a6a30'), 0.03); return t; };
P.fountain_top = (t) => { rock(t, R('#a09c94', '#b0aca4', '#c0bcb4'), { cracks: 0 }); t.rect(4, 4, 27, 27, C('#3a6ab8')); t.map(fbm(t.r, 3, 2).map((v) => v), R('#2e5aa8', '#3a6ab8', '#4a7ec8', '#6a9ad8'), 0.6, 255, (() => { const m = new Uint8Array(N); for (let y = 5; y < 27; y++) for (let x = 5; x < 27; x++) m[y * S + x] = 1; return m; })()); t.bevel(4, 4, 27, 27, 0.7, 1.2); t.disc(16, 16, 3, C('#c8c4bc')); return t; };
P.well_top = (t) => { cobbles(t, R('#6a6660', '#7a766f', '#8a867e', '#9a968e'), R('#3a3632', '#44403a'), 4); t.disc(16, 16, 9, C('#0a1626')); t.disc(16, 16, 6, C('#14304e')); t.ring(16, 16, 9.5, C('#2a2622'), 1); return t; };
P.trough_top = (t) => { planks(t, WOODR('#8a6a40'), { vertical: true }); t.rect(4, 4, 27, 27, C('#3a6ab8')); t.bevel(4, 4, 27, 27, 0.7, 1.2); t.speck(C('#c8a848'), 0.02); return t; };
P.throne_front = (t) => { knit(t, C('#8a1a2a')); t.border(C('#e0b840'), 255, 2); t.rect(2, 2, S - 3, 5, C('#e0b840')); for (let x = 6; x < S - 6; x += 6) t.disc(x + 2, 14, 1.5, C('#f0d060')); return t; };
P.throne_side = (t) => metal(t, C('#c09030'), { bevel: 2 });
P.painting = (t) => {
  const frame = rampOf('#8a6a30', 4, 0.5, 6);
  const sky = hsv(t.r.range(0.52, 0.64), 0.42, 0.88), sky2 = hsv(t.r.range(0.0, 0.12), 0.5, 0.95), land = hsv(t.r.range(0.18, 0.34), 0.5, 0.55), hill = hsv(t.r.range(0.2, 0.3), 0.45, 0.4);
  const hz = 18;
  for (let y = 2; y < S - 2; y++) for (let x = 2; x < S - 2; x++) {
    const h1 = hz - 4 + Math.round(Math.sin(x * 0.25 + 1) * 3), h2 = hz + 2 + Math.round(Math.sin(x * 0.4) * 1.5);
    let c = y < h1 ? mixc(sky2, sky, y / h1) : y < h2 ? hill : mixc(land, mul(land, 0.7), (y - h2) / 10);
    t.px(x, y, mul(c, 0.95 + BAYER[y & 7][x & 7] * 0.1));
  }
  t.disc(23, 7, 2.6, [252, 236, 170]);
  t.rect(0, 0, S - 1, 1, frame[3]); t.rect(0, 0, 1, S - 1, frame[2]); t.rect(0, S - 2, S - 1, S - 1, frame[0]); t.rect(S - 2, 0, S - 1, S - 1, frame[1]);
  return t;
};
P.banner = (t) => { const c = hsv(t.r(), 0.62, 0.62); knit(t, c); t.rect(0, 0, S - 1, 2, C('#4a3a20')); const g = C('#e0c040'); t.disc(16, 14, 6, g); t.disc(16, 14, 4, c); t.line(16, 8, 16, 20, g); t.line(10, 14, 22, 14, g); for (let x = 0; x < S; x++) if (x % 8 < 4) t.vline(x, 28, 31, mul(c, 0.8)); return t; };
P.potted_plant = (t) => { t.clearAll(); const pot = rampOf('#a8583a', 4, 0.4, 8); for (let y = 20; y < 32; y++) for (let x = 9 + (y - 20) / 4; x < 23 - (y - 20) / 4; x++) t.px(x, y, pot[Math.round(clamp(0.6 - (x - 9) / 28) * 3)]); t.rect(8, 19, 23, 21, pot[3]); t.hline(9, 22, 21, C('#3a2a18')); foliageBlob(t, 16, 11, 8, rampOf('#3a8a2a', 5, 0.5, 10)); return t; };
P.ladder = (t) => { t.clearAll(); const w = WOODR('#8a6a3a'); t.rect(4, 0, 6, S - 1, w[3]); t.vline(6, 0, S - 1, w[1]); t.rect(25, 0, 27, S - 1, w[3]); t.vline(27, 0, S - 1, w[1]); for (let y = 3; y < S; y += 8) { t.rect(4, y, 27, y + 2, w[4]); t.hline(4, 27, y + 2, w[1]); } return t; };
P.torch = (t) => { t.clearAll(); t.rect(15, 13, 16, 31, C('#6a4a2a')); t.vline(16, 13, 31, C('#4a321c')); t.rect(14, 8, 17, 12, C('#ffb030')); t.rect(15, 5, 16, 9, C('#fff0a0')); t.px(15, 4, C('#ffe080')); t.px(17, 10, C('#ff7020')); return t; };
P.lantern = (t) => { t.clearAll(); const m = C('#26262a'); t.rect(8, 8, 23, 27, m); t.rect(10, 10, 21, 25, C('#ffcc50')); t.rect(12, 12, 19, 23, C('#fff0b0')); t.rect(12, 2, 19, 6, m); t.rect(14, 0, 17, 2, m); t.rect(7, 27, 24, 29, m); return t; };
// a square iron lantern with amber glass panes and a glowing heart (hangs on its chain from the ceiling)
P.hanging_lantern = (t) => {
  t.clearAll();
  const iron = C('#1c1d22'), rim = C('#3a3328');
  t.rect(5, 3, 26, 29, iron);
  for (let y = 6; y <= 26; y++) for (let x = 8; x <= 23; x++) {
    const d = Math.hypot((x - 15.5) / 8, (y - 16) / 10.5);
    t.px(x, y, mixc(C('#fff3c4'), mixc(C('#ffb43c'), C('#d86a18'), clamp((d - 0.35) / 0.65)), clamp(d * 1.6)));
  }
  t.vline(15, 6, 26, iron); t.vline(16, 6, 26, iron); t.hline(8, 23, 16, iron);
  t.rect(4, 2, 27, 4, rim); t.rect(4, 28, 27, 30, rim); t.rect(13, 0, 18, 2, iron);
  return t;
};
P.paper_lantern = (t) => { t.clearAll(); for (let y = 2; y < 30; y++) { const half = 12 * Math.sin((y - 2) / 28 * Math.PI) + 2; for (let x = 16 - half; x < 16 + half; x++) t.px(x, y, mixc(C('#c82a1c'), C('#ff7a4a'), clamp(1 - Math.abs(x - 15) / half))); } for (let y = 6; y < 28; y += 5) t.hline(2, 29, y, C('#8a1a10')); t.rect(10, 0, 21, 2, C('#1a1a1a')); t.rect(10, 29, 21, 31, C('#1a1a1a')); return t; };
P.candle = (t) => { t.clearAll(); t.rect(13, 12, 18, 31, C('#efe6cc')); t.vline(18, 12, 31, C('#d0c6aa')); t.rect(15, 8, 16, 11, C('#202020')); t.rect(14, 4, 17, 8, C('#ffc040')); t.rect(15, 2, 16, 5, C('#fff4b0')); return t; };
P.brazier = (t) => { t.clearAll(); const m = rampOf('#3a3a40', 4, 0.4, 4); t.rect(4, 16, 27, 31, m[1]); t.hline(4, 27, 16, m[3]); t.vline(4, 16, 31, m[2]); for (let x = 6; x < 26; x++) { const h = 4 + Math.abs(Math.sin(x * 0.9)) * 10; for (let y = 0; y < h; y++) t.px(x, 15 - y, mixc(C('#ff4a10'), C('#ffe080'), y / h)); } return t; };
P.chain = (t) => { t.clearAll(); const m = rampOf('#5a5a62', 4, 0.5, 4); for (let y = 0; y < S; y += 8) { t.rect(14, y, 17, y + 5, m[2]); t.rect(15, y + 1, 16, y + 4, [0, 0, 0], 0); t.vline(14, y, y + 5, m[3]); t.rect(15, y + 5, 16, y + 8, m[1]); } return t; };
P.floodgate_side = (t) => { metal(t, C('#566068'), { rivets: true }); for (let x = 0; x < S; x++) { t.px(x, 26, ((x >> 2) % 2) ? C('#e0c020') : C('#202020')); t.px(x, 27, ((x >> 2) % 2) ? C('#e0c020') : C('#202020')); t.px(x, 28, ((x >> 2) % 2) ? C('#202020') : C('#e0c020')); } t.rect(12, 6, 19, 18, C('#3a4048')); return t; };
P.floodgate_top = (t) => metal(t, C('#4a5058'), { rivets: true });
P.door = (t, p, part) => {
  const kind = p || 'wood';
  const base = { wood: '#946a3c', dark: '#4a301e', iron: '#b4b8bc', glass: '#946a3c', rusty: '#8a5030' }[kind] || '#946a3c';
  if (kind === 'iron') metal(t, C(base), { rivets: true, seams: [10, 21] });
  else if (kind === 'rusty') { P.rusted_iron(t); }
  else {
    planks(t, WOODR(base), { ph: 32, vertical: true });
    t.border(mul(C(base), 0.6), 255, 2);
    const y0 = part === 'upper' ? 4 : 2, y1 = part === 'upper' ? S - 3 : S - 5;
    t.rect(5, y0, 26, y1, mul(C(base), 0.9)); t.bevel(5, y0, 26, y1, 0.82, 1.15);
  }
  if (part === 'upper' && (kind === 'glass' || kind === 'wood' || kind === 'dark')) {
    const win = kind === 'glass' ? [4, 4, 27, 26] : [8, 6, 23, 17];
    for (let y = win[1]; y <= win[3]; y++) for (let x = win[0]; x <= win[2]; x++) t.px(x, y, C('#b4d4e6'), kind === 'glass' ? 80 : 110);
    if (kind !== 'glass') { t.vline(15, win[1], win[3], mul(C(base), 0.6)); t.vline(16, win[1], win[3], mul(C(base), 0.6)); t.hline(win[0], win[2], 11, mul(C(base), 0.6)); }
    for (let k = 0; k < 6; k++) t.px(win[0] + 2 + k, win[1] + 7 - k, [240, 250, 255], 180);
  }
  if (part === 'lower') { t.rect(24, 2, 25, 6, brassC); t.px(24, 7, C('#806020')); }
  return t;
};
P.sofa = (t) => { knit(t, C('#5e3a6e')); for (let y = 4; y < S; y += 9) for (let x = 4; x < S; x += 9) { t.px(x, y, C('#3a1e46')); t.px(x + 1, y + 1, C('#8a6a9a')); } return t; };
P.table_cloth = (t) => { knit(t, C('#e8e0d0')); t.border(C('#a02722'), 255, 2); t.hline(0, S - 1, 5, C('#a02722')); t.hline(0, S - 1, S - 6, C('#a02722')); return t; };
P.dummy_side = (t) => { P.hay_side(t); t.disc(16, 16, 10, C('#c02020')); t.disc(16, 16, 8, C('#f0e8d8')); t.disc(16, 16, 5, C('#c02020')); t.disc(16, 16, 2, C('#f0e8d8')); return t; };
P.beehive_side = (t) => planks(t, WOODR('#c49a52'), { ph: 8 });
P.beehive_top = (t) => { planks(t, WOODR('#c49a52'), { vertical: true }); t.border(C('#8a6a30'), 255, 2); return t; };
P.beehive_front = (t) => { P.beehive_side(t); t.rect(11, 14, 20, 19, C('#2a1a0a')); t.hline(11, 20, 20, C('#e0b040')); for (let k = 0; k < 4; k++) t.px(t.r.int(10, 21), t.r.int(10, 13), C('#f0c030')); return t; };
P.waypoint_top = (t) => { rock(t, R('#3e434e', '#4a505c', '#565c68', '#626874'), { cracks: 0 }); t.ring(16, 16, 12, C('#3f9cff'), 1); t.ring(16, 16, 7, C('#a6dcff'), 0.8); t.disc(16, 16, 2, C('#e8f6ff')); t.border(C('#2a2e38'), 255, 2); return t; };
P.waypoint_side = (t) => { rock(t, R('#3e434e', '#4a505c', '#565c68', '#626874'), { cracks: 0 }); t.rect(15, 6, 16, 25, C('#3f9cff')); t.rect(10, 11, 21, 12, C('#3f9cff')); t.rect(10, 19, 21, 20, C('#a6dcff')); t.border(C('#2a2e38'), 255, 2); return t; };
P.waypoint_bottom = (t) => { rock(t, R('#363a44', '#40444e', '#4a4e58'), { cracks: 0 }); t.border(C('#2a2e38'), 255, 2); return t; };
// -- the NPC Display Stand (sim/display.py): a dark alien alloy plate - a ring groove, eight angular glyph ticks (no
// letters) with thin circuit lines toward the lens seat, emitter slits along its edge, and the bright emitter pattern of
// its studs and lens (drawn glowing by the mesher; web/js/display.js lays the stand's energy colour over it)
const overLine = (t, x0, y0, x1, y1, c, k) => {
  const n = Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0), 1);
  for (let i = 0; i <= n; i++) t.over(Math.round(x0 + (x1 - x0) * i / n), Math.round(y0 + (y1 - y0) * i / n), c, k);
};
P.display_top = (t) => {
  metal(t, C('#222a33'), { bevel: 1 });
  t.ring(16, 16, 13, C('#11161c'), 1);
  const tick = C('#2fb9d6'), wire = C('#1d6f84');
  for (let i = 0; i < 8; i++) {
    const a = i * Math.PI / 4 + Math.PI / 8;
    const cx = 16 + Math.cos(a) * 11, cy = 16 + Math.sin(a) * 11;
    // a short angular mark: two strokes meeting at a corner
    overLine(t, cx - Math.sin(a) * 1.5, cy + Math.cos(a) * 1.5, cx + Math.cos(a) * 1.2, cy + Math.sin(a) * 1.2, tick, 160 / 255);
    overLine(t, cx + Math.cos(a) * 1.2, cy + Math.sin(a) * 1.2, cx + Math.sin(a) * 1.5, cy - Math.cos(a) * 1.5, tick, 160 / 255);
    // a circuit line from the mark toward the lens seat
    overLine(t, 16 + Math.cos(a) * 9, 16 + Math.sin(a) * 9, 16 + Math.cos(a) * 6, 16 + Math.sin(a) * 6, wire, 0.8);
  }
  t.disc(16, 16, 5, C('#0e1318'));
  t.ring(16, 16, 4, C('#58e2ff'), 0.6);
  for (const [x, y] of [[2, 2], [26, 2], [2, 26], [26, 26]]) t.rect(x, y, x + 3, y + 3, C('#11161c'));
  t.border(C('#151a21'), 255, 1);
  return t;
};
P.display_side = (t) => {
  metal(t, C('#1c232b'), { bevel: 0 });
  t.hline(0, S - 1, 26, C('#0d1115'));
  const slit = C('#46d4f2');
  for (const [x0, x1] of [[5, 10], [14, 18], [22, 27]]) for (let y = 28; y <= 29; y++) for (let x = x0; x <= x1; x++) t.over(x, y, slit, 200 / 255);
  return t;
};
P.display_emit = (t) => {
  t.fill(C('#c8f6ff'));
  t.border(C('#7fe8ff'), 255, 2);
  for (let k = 0; k < 7; k++) t.px(t.r.int(3, 28), t.r.int(3, 28), C('#ffffff'));
  return t;
};
// -- café, construction, camp
P.coffee_cup = (t) => { t.clearAll(); const c = R('#d8d2c6', '#ece6da', '#fbf8f2'); t.rect(4, 6, 27, 27, c[1]); t.vline(4, 6, 27, c[2]); t.vline(27, 6, 27, c[0]); t.rect(6, 6, 25, 9, C('#4a2a14')); t.rect(9, 7, 20, 8, C('#c69a6a')); t.hline(4, 27, 27, c[0]); return t; };
P.menu_board = (t) => { t.fill(C('#1e2420')); t.map(fbm(t.r, 4, 2), R('#1a201c', '#202622', '#262c28'), 0.4); t.border(C('#5a4028'), 255, 2); const ch = C('#ece8dc'); for (let y = 6; y < 27; y += 4) { t.hline(5, 5 + t.r.int(8, 16), y, ch); t.hline(23, 26, y, C('#e8c070')); } t.hline(5, 18, 4, C('#e8c070')); return t; };
P.bar_stool = (t) => metal(t, C('#3e3a36'), {});
P.bar_stool_top = (t) => { t.fill(C('#3e3a36')); t.disc(16, 16, 13, C('#5a2e22')); t.disc(15, 15, 10, C('#7a3e2c')); t.ring(16, 16, 13, C('#2e1a12'), 0.7); return t; };
P.cafe_table_top = (t) => { t.smoothMap(fbm(t.r, 3, 3, 0.5, 2, 0.5).map((v) => 0.3 + v * 0.4), R('#3e2a18', '#4e3620', '#5e4228', '#6e5034')); t.disc(16, 16, 4, C('#ece6da')); t.disc(16, 16, 2.5, C('#4a2a14')); t.bevel(0, 0, S - 1, S - 1, 1.15, 0.75, 2); return t; };
P.scaffold = (t) => { t.clearAll(); const w = WOODR('#b08a50'); for (const x of [0, 1, 30, 31]) t.vline(x, 0, S - 1, w[3]); t.vline(1, 0, S - 1, w[1]); t.vline(31, 0, S - 1, w[1]); for (const y of [0, 1, 30, 31]) t.hline(0, S - 1, y, w[4]); for (let k = 2; k < S - 2; k++) { t.px(k, k, w[2]); t.px(k + 1, k, w[3]); } t.rect(0, 14, S - 1, 16, w[3]); t.hline(0, S - 1, 16, w[1]); return t; };
P.scaffold_top = (t) => { planks(t, WOODR('#b08a50'), { ph: 8 }); for (let y = 2; y < S; y += 8) for (let x = 0; x < S; x++) if ((x + y) % 11 === 0) t.setA(x, y, 0); return t; };
P.campfire_log = (t) => { bark(t, rampOf('#4a3422', 5, 0.5, 8), { freq: 0.9 }); for (let k = 0; k < 20; k++) t.over(t.r.int(0, S - 1), t.r.int(0, 8), C('#1a1410'), 0.6); return t; };
P.campfire_fire = (t) => {
  t.clearAll();
  for (let k = 0; k < 7; k++) {
    const cx = 5 + k * 3.6 + t.r() * 2, h = 14 + t.r() * 16, w = 2.5 + t.r() * 2;
    for (let y = 0; y < h; y++) { const half = w * (1 - y / h) * (1 + Math.sin(y * 0.6 + k) * 0.25); for (let x = -half; x <= half; x++) t.px(cx + x, 31 - y, mixc(C('#ff3a08'), C('#fff0a0'), clamp(y / h * 0.6 + (1 - Math.abs(x) / Math.max(0.5, half)) * 0.5)), 255); }
  }
  return t;
};
P.cairn = (t) => { t.clearAll(); const st = R('#6e6a62', '#7e7a72', '#8e8a82', '#9e9a92', '#aeaaa2'); const rocks = [[16, 27, 9, 4.5], [15, 20, 7, 3.6], [17, 14, 5.5, 3], [16, 9, 4, 2.6], [16, 5, 2.6, 2]]; for (const [x, y, rx, ry] of rocks) { t.ellipse(x, y, rx, ry, st[1]); t.ellipse(x - 1, y - 1, rx * 0.7, ry * 0.6, st[3]); t.px(x - rx * 0.4, y - ry * 0.4, st[4]); } return t; };
P.planter_side = (t) => { P.concrete(t, '#7a7a76'); t.rect(0, 0, S - 1, 3, C('#5a5a56')); return t; };
P.planter_top = (t) => { P.concrete(t, '#7a7a76'); t.rect(3, 3, 28, 28, C('#3e2a1a')); soil(t, R('#2e1e12', '#3a2618', '#46301e'), { pebbles: 0 }); t.border(C('#8a8a86'), 255, 3); foliageBlob(t, 12, 12, 6, rampOf('#3a8a2a', 5, 0.5, 10)); foliageBlob(t, 21, 20, 5, rampOf('#4a9a32', 5, 0.5, 10)); return t; };

// ================================================================================================ profession stations
// Each station is a workbench in its own colour with a plaque on the front carrying the trade's sign, drawn as a
// little glyph in a 16x16 box (x0, y0 = its top-left corner; ink = the sign's colour, hi = its highlight).
const GLYPH = {
  anvil: (t, x, y, k, h) => { t.rect(x + 1, y + 4, x + 14, y + 6, k); t.rect(x + 4, y + 7, x + 11, y + 9, k); t.rect(x + 6, y + 10, x + 9, y + 12, k); t.rect(x + 3, y + 13, x + 12, y + 14, k); t.rect(x, y + 4, x + 2, y + 5, k); t.hline(x + 1, x + 14, y + 4, h); },
  cleaver: (t, x, y, k, h) => { t.rect(x + 2, y + 2, x + 13, y + 8, k); t.hline(x + 2, x + 13, y + 2, h); t.rect(x + 11, y + 9, x + 13, y + 14, k); t.px(x + 4, y + 4, [30, 30, 30]); },
  bread: (t, x, y, k, h) => { t.ellipse(x + 8, y + 9, 7, 4.5, k); for (let i = 0; i < 3; i++) t.line(x + 4 + i * 3, y + 7, x + 6 + i * 3, y + 11, mul(k, 0.7)); t.hline(x + 4, x + 11, y + 5, h); },
  saw: (t, x, y, k, h) => { t.rect(x + 1, y + 5, x + 12, y + 9, k); for (let i = 0; i < 6; i++) t.px(x + 2 + i * 2, y + 10, k); t.rect(x + 12, y + 3, x + 15, y + 11, mul(k, 0.75)); t.hline(x + 1, x + 12, y + 5, h); },
  threads: (t, x, y, k, h) => { for (const cx of [4, 11]) { t.rect(x + cx - 2, y + 3, x + cx + 2, y + 13, k); t.hline(x + cx - 3, x + cx + 3, y + 3, h); t.hline(x + cx - 3, x + cx + 3, y + 13, h); } t.line(x + 4, y + 8, x + 11, y + 6, h); },
  needle: (t, x, y, k, h) => { t.line(x + 13, y + 2, x + 3, y + 13, k); t.line(x + 14, y + 2, x + 4, y + 13, h); t.ring(x + 13, y + 3, 1.5, k, 0.6); t.line(x + 12, y + 4, x + 6, y + 6, mul(h, 0.9)); },
  hide: (t, x, y, k, h) => { t.ellipse(x + 8, y + 8, 6, 5.5, k); for (const [a, b] of [[2, 2], [13, 2], [2, 13], [13, 13]]) t.rect(x + a - 1, y + b - 1, x + a, y + b, k); t.ellipse(x + 7, y + 7, 3, 2, h); },
  pot: (t, x, y, k, h) => { t.ellipse(x + 8, y + 10, 6, 4.5, k); t.rect(x + 5, y + 3, x + 10, y + 6, k); t.hline(x + 4, x + 11, y + 3, h); t.vline(x + 5, y + 8, y + 12, h); },
  flame: (t, x, y, k, h) => { for (let yy = 0; yy < 13; yy++) { const half = 5 * Math.sin(yy / 13 * Math.PI) + (yy > 6 ? 1 : 0); t.hline(x + 8 - half, x + 8 + half, y + 14 - yy, k); } t.ellipse(x + 8, y + 11, 2, 3, h); },
  bottle: (t, x, y, k, h) => { t.rect(x + 4, y + 7, x + 11, y + 14, k); t.rect(x + 6, y + 2, x + 9, y + 6, k); t.vline(x + 5, y + 8, y + 13, h); t.hline(x + 6, x + 9, y + 2, h); },
  mug: (t, x, y, k, h) => { t.rect(x + 3, y + 4, x + 11, y + 14, k); t.ring(x + 12.5, y + 9, 2.5, k, 0.7); t.hline(x + 3, x + 11, y + 4, h); t.rect(x + 4, y + 2, x + 10, y + 3, [240, 240, 230]); },
  flask: (t, x, y, k, h) => { t.rect(x + 6, y + 1, x + 9, y + 6, k); for (let yy = 7; yy < 15; yy++) { const half = 2 + (yy - 7) * 0.8; t.hline(x + 8 - half, x + 8 + half, y + yy, k); } t.hline(x + 4, x + 11, y + 11, h); },
  beaker: (t, x, y, k, h) => GLYPH.flask(t, x, y, k, h),
  gem: (t, x, y, k, h) => { for (let yy = 0; yy < 4; yy++) t.hline(x + 5 - yy, x + 10 + yy, y + 3 + yy, k); for (let yy = 0; yy < 7; yy++) t.hline(x + 2 + yy, x + 13 - yy, y + 7 + yy, k); t.hline(x + 4, x + 11, y + 4, h); t.line(x + 8, y + 7, x + 8, y + 13, h); },
  page: (t, x, y, k, h) => { t.rect(x + 3, y + 1, x + 12, y + 14, k); for (let yy = 4; yy < 13; yy += 2) t.hline(x + 5, x + 10, y + yy, mul(k, 0.6)); t.px(x + 12, y + 1, h); },
  press: (t, x, y, k, h) => { t.rect(x + 1, y + 1, x + 14, y + 3, k); t.rect(x + 7, y + 4, x + 8, y + 8, k); t.rect(x + 3, y + 9, x + 12, y + 11, k); t.rect(x + 1, y + 13, x + 14, y + 14, k); t.hline(x + 1, x + 14, y + 1, h); },
  quill: (t, x, y, k, h) => { for (let i = 0; i < 10; i++) { t.hline(x + 13 - i - 2, x + 13 - i + 1, y + 1 + i, k); } t.line(x + 4, y + 10, x + 2, y + 14, k); t.line(x + 13, y + 1, x + 5, y + 9, h); },
  cheese: (t, x, y, k, h) => { for (let yy = 0; yy < 10; yy++) t.hline(x + 1, x + 1 + yy * 1.4, y + 4 + yy, k); t.disc(x + 4, y + 10, 1.2, mul(k, 0.6)); t.disc(x + 8, y + 12, 1, mul(k, 0.6)); t.line(x + 1, y + 4, x + 14, y + 13, h); },
  bubbles: (t, x, y, k, h) => { for (const [cx, cy, r] of [[5, 10, 3.5], [11, 6, 2.6], [11, 12, 2], [5, 3, 1.6]]) { t.ring(x + cx, y + cy, r, k, 0.7); t.px(x + cx - 1, y + cy - 1, h); } },
  bee: (t, x, y, k, h) => { t.ellipse(x + 8, y + 9, 5, 3.5, k); for (const xx of [6, 9]) t.vline(x + xx, y + 6, y + 12, [30, 26, 20]); t.ellipse(x + 6, y + 4, 2.5, 2, h); t.ellipse(x + 10, y + 4, 2.5, 2, h); },
  drops: (t, x, y, k, h) => { for (const [cx, cy] of [[5, 6], [11, 9]]) { for (let yy = 0; yy < 6; yy++) { const half = Math.sin(yy / 6 * Math.PI) * 2.6 + yy * 0.2; t.hline(x + cx - half, x + cx + half, y + cy + yy, k); } t.px(x + cx - 1, y + cy + 2, h); } },
  wheat: (t, x, y, k, h) => { t.vline(x + 8, y + 3, y + 14, k); for (let yy = 2; yy < 10; yy += 2) { t.rect(x + 5, y + yy, x + 7, y + yy + 1, k); t.rect(x + 9, y + yy + 1, x + 11, y + yy + 2, k); } t.px(x + 8, y + 1, h); },
  brick: (t, x, y, k, h) => { for (let r = 0; r < 3; r++) for (let c = -1; c < 3; c++) { const bx = x + c * 6 + (r % 2) * 3 + 1, by = y + 2 + r * 4; t.rect(Math.max(x + 1, bx), by, Math.min(x + 14, bx + 4), by + 2, k); t.hline(Math.max(x + 1, bx), Math.min(x + 14, bx + 4), by, h); } },
  gun: (t, x, y, k, h) => { t.rect(x + 1, y + 4, x + 14, y + 6, k); t.rect(x + 9, y + 7, x + 12, y + 13, k); t.rect(x + 6, y + 7, x + 8, y + 9, mul(k, 0.8)); t.hline(x + 1, x + 14, y + 4, h); },
  gear: (t, x, y, k, h) => { t.disc(x + 8, y + 8, 5, k); for (let i = 0; i < 8; i++) { const a = i / 8 * Math.PI * 2; t.rect(Math.round(x + 8 + Math.cos(a) * 6) - 1, Math.round(y + 8 + Math.sin(a) * 6) - 1, Math.round(x + 8 + Math.cos(a) * 6), Math.round(y + 8 + Math.sin(a) * 6), k); } t.disc(x + 8, y + 8, 2, mul(k, 0.4)); t.px(x + 6, y + 5, h); },
  cog: (t, x, y, k, h) => GLYPH.gear(t, x, y, k, h),
  fish: (t, x, y, k, h) => { t.ellipse(x + 7, y + 8, 5.5, 3.5, k); for (let i = 0; i < 4; i++) t.vline(x + 12 + i, y + 8 - i, y + 8 + i, k); t.px(x + 4, y + 7, [20, 20, 20]); t.hline(x + 3, x + 9, y + 5, h); },
  apple: (t, x, y, k, h) => { t.disc(x + 8, y + 9, 5.2, k); t.vline(x + 8, y + 2, y + 4, [90, 60, 30]); t.ellipse(x + 11, y + 3, 2, 1, [80, 150, 60]); t.disc(x + 6, y + 7, 1.4, h); },
  pan: (t, x, y, k, h) => { t.ellipse(x + 6, y + 9, 5.5, 4, k); t.rect(x + 11, y + 8, x + 15, y + 9, k); t.ellipse(x + 5, y + 8, 3, 2, h); },
  coin: (t, x, y, k, h) => { t.disc(x + 8, y + 8, 6, k); t.ring(x + 8, y + 8, 4.5, mul(k, 0.7), 0.6); t.vline(x + 8, y + 4, y + 12, mul(k, 0.6)); t.disc(x + 6, y + 6, 1.2, h); },
  chart: (t, x, y, k, h) => { t.vline(x + 1, y + 1, y + 14, k); t.hline(x + 1, x + 14, y + 14, k); t.line(x + 2, y + 12, x + 6, y + 7, h); t.line(x + 6, y + 7, x + 9, y + 9, h); t.line(x + 9, y + 9, x + 14, y + 2, h); },
  cross: (t, x, y, k, h) => { t.rect(x + 6, y + 1, x + 9, y + 14, k); t.rect(x + 1, y + 6, x + 14, y + 9, k); t.hline(x + 6, x + 9, y + 1, h); t.vline(x + 1, y + 6, y + 9, h); },
  sun: (t, x, y, k, h) => { t.disc(x + 8, y + 8, 3.6, k); for (let i = 0; i < 8; i++) { const a = i / 8 * Math.PI * 2; t.line(x + 8 + Math.cos(a) * 5, y + 8 + Math.sin(a) * 5, x + 8 + Math.cos(a) * 7, y + 8 + Math.sin(a) * 7, k); } t.disc(x + 7, y + 7, 1.2, h); },
  book: (t, x, y, k, h) => { t.rect(x + 2, y + 2, x + 13, y + 13, k); t.vline(x + 7, y + 2, y + 13, mul(k, 0.6)); t.vline(x + 8, y + 2, y + 13, h); for (let yy = 5; yy < 12; yy += 2) { t.hline(x + 3, x + 6, y + yy, mul(k, 0.75)); t.hline(x + 9, x + 12, y + yy, mul(k, 0.75)); } },
  sack: (t, x, y, k, h) => { t.ellipse(x + 8, y + 10, 6, 4.8, k); t.rect(x + 6, y + 3, x + 9, y + 5, k); t.hline(x + 5, x + 10, y + 5, mul(k, 0.6)); t.disc(x + 6, y + 9, 1.3, h); },
  shirt: (t, x, y, k, h) => { t.rect(x + 4, y + 4, x + 11, y + 14, k); t.rect(x + 1, y + 4, x + 3, y + 8, k); t.rect(x + 12, y + 4, x + 14, y + 8, k); t.line(x + 6, y + 4, x + 8, y + 7, h); t.line(x + 10, y + 4, x + 8, y + 7, h); },
  scissors: (t, x, y, k, h) => { t.ring(x + 4, y + 11, 2.4, k, 0.7); t.ring(x + 11, y + 11, 2.4, k, 0.7); t.line(x + 5, y + 9, x + 11, y + 1, k); t.line(x + 10, y + 9, x + 4, y + 1, k); t.px(x + 8, y + 5, h); },
  horseshoe: (t, x, y, k, h) => { for (let a = 0; a <= 16; a++) { const an = Math.PI + a / 16 * Math.PI; t.rect(Math.round(x + 8 + Math.cos(an) * 5) - 1, Math.round(y + 8 - Math.sin(an) * -5), Math.round(x + 8 + Math.cos(an) * 5), Math.round(y + 8 - Math.sin(an) * -5) + 1, k); } t.rect(x + 2, y + 9, x + 4, y + 13, k); t.rect(x + 12, y + 9, x + 14, y + 13, k); },
  shield: (t, x, y, k, h) => { for (let yy = 0; yy < 13; yy++) { const half = yy < 7 ? 6 : 6 - (yy - 6) * 0.9; t.hline(x + 8 - half, x + 8 + half, y + 2 + yy, k); } t.vline(x + 8, y + 3, y + 13, h); t.hline(x + 3, x + 13, y + 6, h); },
  arrow: (t, x, y, k, h) => { t.line(x + 2, y + 13, x + 13, y + 2, k); t.line(x + 3, y + 13, x + 14, y + 2, k); t.rect(x + 10, y + 1, x + 14, y + 2, h); t.rect(x + 13, y + 1, x + 14, y + 5, h); t.line(x + 1, y + 11, x + 4, y + 14, mul(k, 0.7)); },
  sprout: (t, x, y, k, h) => { t.vline(x + 8, y + 6, y + 14, k); t.ellipse(x + 5, y + 6, 3, 2, k); t.ellipse(x + 11, y + 4, 3, 2, h); t.hline(x + 3, x + 13, y + 14, mul(k, 0.6)); },
  axe: (t, x, y, k, h) => { t.line(x + 3, y + 14, x + 11, y + 4, [140, 100, 60]); t.rect(x + 8, y + 1, x + 14, y + 6, k); t.vline(x + 14, y + 1, y + 6, h); },
  pick: (t, x, y, k, h) => { t.line(x + 4, y + 14, x + 10, y + 5, [140, 100, 60]); for (let a = 0; a < 12; a++) t.px(x + 2 + a, y + 4 + Math.round(Math.abs(a - 6) * 0.5), k); t.px(x + 2, y + 6, h); },
  sword: (t, x, y, k, h) => { t.line(x + 4, y + 11, x + 13, y + 2, k); t.line(x + 5, y + 11, x + 14, y + 2, h); t.line(x + 2, y + 9, x + 7, y + 14, mul(k, 0.8)); t.line(x + 2, y + 14, x + 4, y + 12, [140, 100, 60]); },
  crown: (t, x, y, k, h) => { t.rect(x + 2, y + 8, x + 13, y + 12, k); for (const xx of [2, 7, 13]) { t.vline(x + xx, y + 3, y + 8, k); t.disc(x + xx, y + 3, 1.3, h); } t.line(x + 2, y + 8, x + 5, y + 5, k); t.line(x + 13, y + 8, x + 10, y + 5, k); },
  note: (t, x, y, k, h) => { t.disc(x + 5, y + 12, 2.6, k); t.disc(x + 12, y + 10, 2.6, k); t.vline(x + 7, y + 2, y + 12, k); t.vline(x + 14, y + 1, y + 10, k); t.rect(x + 7, y + 1, x + 14, y + 3, h); },
  abc: (t, x, y, k, h) => { t.line(x + 1, y + 13, x + 4, y + 3, k); t.line(x + 4, y + 3, x + 7, y + 13, k); t.hline(x + 2, x + 6, y + 9, k); t.vline(x + 9, y + 3, y + 13, k); t.ring(x + 11, y + 6, 2.2, k, 0.6); t.ring(x + 11, y + 11, 2.2, k, 0.6); },
  flower: (t, x, y, k, h) => { for (let i = 0; i < 5; i++) { const a = i / 5 * Math.PI * 2; t.disc(x + 8 + Math.cos(a) * 3.5, y + 7 + Math.sin(a) * 3.5, 2.4, k); } t.disc(x + 8, y + 7, 1.8, h); t.vline(x + 8, y + 11, y + 15, [80, 150, 60]); },
  hammer: (t, x, y, k, h) => { t.line(x + 3, y + 14, x + 10, y + 6, [140, 100, 60]); t.rect(x + 6, y + 2, x + 14, y + 6, k); t.hline(x + 6, x + 14, y + 2, h); },
  bow: (t, x, y, k, h) => { for (let a = -7; a <= 7; a++) t.px(x + 4 + Math.round(Math.cos(a / 7 * 1.2) * 6), y + 8 + a, k); t.vline(x + 4, y + 1, y + 15, h); },
  wool: (t, x, y, k, h) => { t.disc(x + 8, y + 8, 6, k); for (let i = 0; i < 4; i++) t.line(x + 3, y + 5 + i * 2, x + 13, y + 3 + i * 2 + 2, mul(k, 0.7)); t.disc(x + 6, y + 6, 1.3, h); },
  scroll: (t, x, y, k, h) => { t.rect(x + 3, y + 3, x + 12, y + 12, k); t.rect(x + 2, y + 2, x + 13, y + 3, h); t.rect(x + 2, y + 12, x + 13, y + 13, h); for (let yy = 5; yy < 11; yy += 2) t.hline(x + 5, x + 10, y + yy, mul(k, 0.6)); },
  cup: (t, x, y, k, h) => { t.rect(x + 3, y + 6, x + 11, y + 13, k); t.ring(x + 12.5, y + 9, 2.2, k, 0.6); t.hline(x + 1, x + 13, y + 14, k); t.hline(x + 4, x + 10, y + 6, mul(k, 0.55)); for (const xx of [5, 8]) { t.px(x + xx, y + 3, h); t.px(x + xx + 1, y + 1, h); } },
  compass: (t, x, y, k, h) => { t.ring(x + 8, y + 8, 6, k, 0.8); for (let i = 0; i < 5; i++) { t.px(x + 8, y + 2 + i, [210, 50, 40]); t.px(x + 8, y + 10 + i, k); } t.line(x + 4, y + 8, x + 12, y + 8, mul(k, 0.7)); t.disc(x + 8, y + 8, 1, h); },
  bowl: (t, x, y, k, h) => { for (let yy = 0; yy < 6; yy++) { const half = 7 - yy * 0.6; t.hline(x + 8 - half, x + 8 + half, y + 8 + yy, k); } t.ellipse(x + 8, y + 8, 6, 1.6, [240, 210, 140]); t.line(x + 9, y + 1, x + 6, y + 7, h); t.line(x + 12, y + 1, x + 9, y + 7, h); },
  joystick: (t, x, y, k, h) => { t.rect(x + 2, y + 10, x + 13, y + 14, k); t.vline(x + 8, y + 4, y + 10, mul(k, 0.8)); t.disc(x + 8, y + 3, 2.4, [220, 50, 60]); t.disc(x + 4, y + 12, 1, h); t.disc(x + 11, y + 12, 1, h); },
  relic: (t, x, y, k, h) => { for (let yy = 0; yy < 12; yy++) { const half = 6 - Math.abs(yy - 6) * 0.9; t.hline(x + 8 - half, x + 8 + half, y + 2 + yy, k); } t.disc(x + 8, y + 8, 2, [150, 220, 250]); t.px(x + 7, y + 7, [240, 252, 255]); t.ring(x + 8, y + 8, 3.5, h, 0.5); },
};
let STATIONS = {};
export function setStations(list) { STATIONS = {}; for (const s of list) STATIONS[s.key] = s; }
const METAL_ST = /anvil|gun|tinker|terminal|exchange|teller|register|medical|glass|kiln|press|espresso|arcade|konbini|ceo/;
function stationFace(t, key, face) {
  const st = STATIONS[key] || { color: '#8a6a40', motif: 'cog' };
  const col = C(st.color);
  const metalic = METAL_ST.test(key);
  const body = (vertical) => (metalic ? metal(t, mul(col, 0.8), { rivets: true }) : planks(t, rampOf(mul(col, 0.92), 6, 0.45, 10), { vertical }));
  if (face === 'top') {
    body(true);
    t.border(mul(col, 0.5), 255, 2);
    if (/cooking|bakery|kiln|furnace|soap|brewing|dye|noodle/.test(key)) { t.disc(16, 16, 9, C('#141010')); t.ring(16, 16, 9, mul(col, 0.6), 1); t.disc(16, 16, 6, C('#5a2a10')); for (let k = 0; k < 6; k++) t.px(t.r.int(11, 21), t.r.int(11, 21), C('#ff8a30')); }
    else if (/table|desk|bench|counter|stall|cartographer|curator/.test(key)) { t.rect(5, 7, 15, 15, C('#e4dcc4')); for (let y = 9; y < 15; y += 2) t.hline(6, 13, y, C('#7a7060')); t.rect(19, 18, 26, 25, mul(col, 0.6)); t.bevel(19, 18, 26, 25); if (key === 'cartographer_table') { t.rect(4, 4, 27, 27, C('#e8dcb8')); t.line(6, 22, 12, 10, C('#4a7a3a')); t.line(12, 10, 20, 14, C('#3a6aa8')); t.line(20, 14, 25, 6, C('#a84a2a')); t.ring(22, 22, 3, C('#7a5a30'), 0.6); } }
    else if (key === 'espresso_machine') { t.rect(6, 6, 25, 25, C('#3a3a40')); for (const x of [10, 20]) { t.disc(x, 16, 3, C('#1a1a1e')); t.ring(x, 16, 3, C('#c0c0c8'), 0.6); } }
    return t;
  }
  body(false);
  t.rect(0, 0, S - 1, 2, mul(col, 0.5)); t.border(mul(col, 0.5), 255, 1);
  if (face === 'front') {
    const plaque = mul(col, 0.42);
    t.rect(7, 7, 24, 24, plaque);
    t.bevel(7, 7, 24, 24, 0.7, 1.25);
    const ink = col.map((v) => Math.min(255, v * 1.35 + 70)), hi = mixc(ink, [255, 255, 255], 0.55);
    const g = GLYPH[st.motif] || GLYPH.cog;
    g(t, 8, 8, ink, hi);
    if (key === 'espresso_machine') { t.rect(3, 27, 28, 29, C('#c0c0c8')); }
    if (key === 'arcade_cabinet') { t.rect(4, 3, 27, 6, C('#ff3ad0')); t.hline(4, 27, 4, C('#ffb0f0')); }
    if (key === 'konbini_counter') { t.rect(2, 26, 29, 29, C('#e84a3a')); t.rect(2, 3, 29, 5, C('#3ac08a')); }
  } else {
    t.rect(6, 12, 25, 19, mul(col, 0.7)); t.bevel(6, 12, 25, 19); t.rect(14, 15, 17, 16, brassC);
  }
  return t;
}
P.st_front = (t, p) => stationFace(t, p, 'front');
P.st_side = (t, p) => stationFace(t, p, 'side');
P.st_top = (t, p) => stationFace(t, p, 'top');

function fallback(t, name, color) {
  const base = color || hexToRgb('#' + ((rng(name)() * 0xffffff) | 0).toString(16).padStart(6, '0'));
  return rock(t, rampOf(base, 5, 0.3, 6), { cracks: 0, emboss: 1.5 });
}

// ================================================================================================ build all layers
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
  const data = new Uint8Array(N * 4 * count);
  const avg = [];
  for (let i = 0; i < count; i++) {
    const name = names[i];
    const tex = paint(name, colorOf.get(name));
    data.set(tex.d, i * N * 4);
    let r = 0, g = 0, bb = 0, n = 0;
    for (let k = 0; k < N; k++) { if (tex.d[k * 4 + 3] > 40) { r += tex.d[k * 4]; g += tex.d[k * 4 + 1]; bb += tex.d[k * 4 + 2]; n++; } }
    avg.push(n ? [r / n, g / n, bb / n] : [128, 128, 128]);
  }
  return { names, index, data, count, avg, size: S };
}

export function paint(name, color) {
  const t = new Tex(rng('tex:' + name));
  if (name.startsWith('cracks_')) {
    const lvl = +name.slice(7);
    t.clearAll();
    for (let k = 0; k < lvl * 4; k++) { let x = t.r.int(0, S - 1), y = t.r.int(0, S - 1); for (let s = 0; s < 8 + lvl * 2; s++) { t.px(x, y, [16, 16, 16], 210); t.px(x + 1, y, [60, 60, 60], 90); x += t.r.int(-1, 1); y += t.r.int(-1, 1); } }
    return t;
  }
  if (name === 'snow_cover') return P.snow_block(t);
  if (name === 'missing') { for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) t.px(x, y, ((x >> 3) + (y >> 3)) % 2 ? [255, 0, 255] : [0, 0, 0]); return t; }
  if (name === 'air') return t.clearAll();
  let base = name, param = null;
  const ci = name.indexOf(':');
  if (ci > 0) { base = name.slice(0, ci); param = name.slice(ci + 1); }
  const dm = /^door_([a-z]+)_(lower|upper)$/.exec(name);
  if (dm) return P.door(t, dm[1], dm[2]);
  const fn = P[base];
  if (fn) {
    try { return fn(t, param) || t; } catch (e) { console.warn('texture', name, e); }
  }
  return fallback(t, name, color ? hexToRgb(Array.isArray(color) ? '#' + color.map((v) => Math.round(v).toString(16).padStart(2, '0')).join('') : color) : null);
}

export function hasPainter(name) {
  const base = name.indexOf(':') > 0 ? name.slice(0, name.indexOf(':')) : name;
  return !!P[base] || /^door_([a-z]+)_(lower|upper)$/.test(name) || name.startsWith('cracks_') || ['snow_cover', 'missing', 'air'].includes(name);
}

// Canvas for an individual texture (used for item icons of blocks and particles)
export function textureCanvas(tex, layer) {
  const c = document.createElement('canvas');
  c.width = c.height = tex.size || S;
  const ctx = c.getContext('2d');
  const img = ctx.createImageData(c.width, c.height);
  const n = c.width * c.height * 4;
  img.data.set(tex.data.subarray(layer * n, (layer + 1) * n));
  ctx.putImageData(img, 0, 0);
  return c;
}
