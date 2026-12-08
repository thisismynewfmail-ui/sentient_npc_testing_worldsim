// Skins for people, painted like Minecraft skins: the standard 64x64 layout at two texels per skin pixel
// (a 256x256 canvas) plus an extras atlas for 3D pieces (hair, hats, skirts, sleeves, shoes, glasses).
//
// Two layers, as in Minecraft skins:
//   * base layer  - the underskin: a smooth, featureless body in the person's skin tone (soft pixel
//                   shading only), with underwear, socks, tights and stockings painted on it;
//   * outer layer - boxes 0.25 px (head 0.5 px) larger than the body: shirts, trousers, dresses,
//                   jackets, boot shafts and the volume of the hair. Every part has one: head, torso
//                   (shirt and trousers), arms (sleeves) and legs.
// Garment quality (1 new .. 5 filthy) fades colours and adds dirt, stains, frayed hems and rips; a rip
// opens to whatever is underneath (another garment, underwear or skin).
import * as THREE from 'three';
import { REG } from './reg.js';
import { hexToRgb, clamp, lerp, mix, shade, rng, hash3 } from './util.js';

export const U = 2;                 // texels per skin pixel
export const AU = 128;              // atlas size in skin pixels
export const AT = AU * U;           // canvas size in texels

// ----------------------------------------------------------------------------- layout
export function partLayout(slimArms) {
  const aw = slimArms ? 3 : 4;
  return {
    head: { base: [0, 0], over: [32, 0], w: 8, h: 8, d: 8 },
    body: { base: [16, 16], over: [16, 32], w: 8, h: 12, d: 4 },
    rarm: { base: [40, 16], over: [40, 32], w: aw, h: 12, d: 4 },
    larm: { base: [32, 48], over: [48, 48], w: aw, h: 12, d: 4 },
    rleg: { base: [0, 16], over: [0, 32], w: 4, h: 12, d: 4 },
    lleg: { base: [16, 48], over: [0, 48], w: 4, h: 12, d: 4 },
  };
}

// face rectangles of a box laid out Minecraft-style from origin (u, v), in skin pixels
export function boxFaces(o, w, h, d) {
  const [u, v] = o;
  return { top: [u + d, v, w, d], bottom: [u + d + w, v, w, d], right: [u, v + d, d, h], front: [u + d, v + d, w, h],
    left: [u + d + w, v + d, d, h], back: [u + 2 * d + w, v + d, w, h] };
}

class Shelf {
  constructor(areas) { this.areas = areas.map((a) => ({ x: a[0], y: a[1], w: a[2], h: a[3], cx: a[0], cy: a[1], rowH: 0 })); }
  alloc(w, h) {
    w = Math.ceil(w * U) / U; h = Math.ceil(h * U) / U;
    for (const a of this.areas) {
      if (a.cx + w > a.x + a.w) { a.cx = a.x; a.cy += a.rowH; a.rowH = 0; }
      if (a.cy + h <= a.y + a.h && a.cx + w <= a.x + a.w) {
        const r = [a.cx, a.cy];
        a.cx += w; a.rowH = Math.max(a.rowH, h);
        return r;
      }
    }
    return null;
  }
}

// ----------------------------------------------------------------------------- pixel buffer
class Pix {
  constructor(w, h) { this.w = w; this.h = h; this.d = new Uint8ClampedArray(w * h * 4); }
  set(x, y, c, a = 255) {
    if (x < 0 || y < 0 || x >= this.w || y >= this.h || !c) return;
    const i = (y * this.w + x) * 4;
    this.d[i] = c[0]; this.d[i + 1] = c[1]; this.d[i + 2] = c[2]; this.d[i + 3] = a;
  }
  get(x, y) { const i = (y * this.w + x) * 4; return [this.d[i], this.d[i + 1], this.d[i + 2], this.d[i + 3]]; }
  tint(x, y, c, t) {
    if (x < 0 || y < 0 || x >= this.w || y >= this.h) return;
    const i = (y * this.w + x) * 4;
    if (!this.d[i + 3]) return;
    this.d[i] += (c[0] - this.d[i]) * t; this.d[i + 1] += (c[1] - this.d[i + 1]) * t; this.d[i + 2] += (c[2] - this.d[i + 2]) * t;
  }
  clear(x, y) { if (x >= 0 && y >= 0 && x < this.w && y < this.h) this.d[(y * this.w + x) * 4 + 3] = 0; }
}

const noise = (x, y, s) => hash3(x, y, s | 0, 91);
const DIRT = [92, 70, 44];
const WHITE = [246, 244, 238];
const BLACK = [24, 22, 24];

// iterate the side strip of a part (right | front | left | back) between rows r0..r1 (skin pixels from the
// part's top); fn(c) gets { x, y (atlas texels), sx, sy (surface texels: strip column, row), face, fx, fy, fw }
function band(part, layer, r0, r1, fn) {
  const [u, v] = part[layer];
  const { w, d, h } = part;
  const y0 = Math.round((v + d + clamp(r0, 0, h)) * U), y1 = Math.round((v + d + clamp(r1, 0, h)) * U);
  const sw = (2 * (w + d)) * U;
  const dw = d * U, ww = w * U;
  for (let y = y0; y < y1; y++) {
    for (let s = 0; s < sw; s++) {
      let face, fx, fw;
      if (s < dw) { face = 'right'; fx = s; fw = dw; }
      else if (s < dw + ww) { face = 'front'; fx = s - dw; fw = ww; }
      else if (s < 2 * dw + ww) { face = 'left'; fx = s - dw - ww; fw = dw; }
      else { face = 'back'; fx = s - 2 * dw - ww; fw = ww; }
      fn({ x: u * U + s, y, sx: s, sy: y - (v + d) * U, face, fx, fy: y - (v + d) * U, fw, part });
    }
  }
}

// iterate one face rectangle of a part: 'top' | 'bottom' | 'front' ...
function faceIter(part, layer, name, fn, rows) {
  const f = boxFaces(part[layer], part.w, part.h, part.d)[name];
  const fw = f[2] * U, fh = f[3] * U;
  const ya = rows ? Math.round(rows[0] * U) : 0, yb = rows ? Math.round(rows[1] * U) : fh;
  for (let y = ya; y < yb; y++) for (let x = 0; x < fw; x++) fn({ x: f[0] * U + x, y: f[1] * U + y, fx: x, fy: y, fw, fh, face: name, sx: x, sy: y, part });
}

// ----------------------------------------------------------------------------- colour helpers
function desat(c, k) { const g = (c[0] + c[1] + c[2]) / 3; return [lerp(c[0], g, k), lerp(c[1], g, k), lerp(c[2], g, k)]; }
function lum(c) { return (c[0] * 0.3 + c[1] * 0.59 + c[2] * 0.11) / 255; }
function lighten(c, k) { return mix(c, [255, 255, 255], k); }

// A cloth painter for one garment: pattern, folds, edge shading and wear (dirt, fading, stains); holes and
// frayed hems return null so the layer underneath shows.
function clothPainter(inst, opts = {}) {
  const base0 = hexToRgb(inst.col || '#777777');
  const c20 = hexToRgb(inst.col2 || '#333333');
  const q = clamp(inst.q || 1, 1, 5), k = (q - 1) / 4;
  const seed = (inst.seed || 1) % 100000;
  const base = lighten(desat(base0, k * 0.35), k * 0.06);
  const c2 = lighten(desat(c20, k * 0.35), k * 0.05);
  const pat = opts.pat ?? inst.pat ?? 'solid';
  const loose = opts.loose ? 1 : 0;
  const holes = [];
  if (q >= 4 && !opts.noHoles) {
    const r = rng(seed + 31);
    const n = (q - 3) * 2 + (opts.big ? 2 : 0);
    for (let i = 0; i < n; i++) holes.push([r() * (opts.spanX || 40), (opts.y0 || 0) + r() * (opts.spanY || 20), 0.8 + r() * (q - 3) * 0.9]);
  }
  const fn = (c) => {
    const { sx, sy, fx, fw } = c;
    // holes and frayed hems
    for (const [hx, hy, hr] of holes) if (Math.abs(sx - hx) <= hr && Math.abs(sy - hy) <= hr * 0.7 && noise(sx, sy, seed) < 0.85) return null;
    if (opts.hem !== undefined && q >= 3 && sy >= opts.hem - 2 && noise(sx, sy, seed + 7) < (q - 2) * 0.16 * (sy >= opts.hem - 1 ? 1 : 0.4)) return null;
    let col = base;
    // patterns in surface space so they wrap around the body seamlessly
    switch (pat) {
      case 'stripes': if ((sy % 6) < 2) col = c2; break;
      case 'plaid': { const a = (sx % 8) < 2, b = (sy % 8) < 2; col = a && b ? c2 : a || b ? mix(base, c2, 0.45) : base; if (!a && !b && (sx + sy) % 2 === 0) col = shade(col, 0.97); break; }
      case 'dots': if (sx % 5 === 2 && sy % 5 === 2) col = c2; break;
      case 'floral': {
        const gx = Math.floor(sx / 7), gy = Math.floor(sy / 7), ox = 2 + Math.floor(noise(gx, gy, seed) * 3), oy = 2 + Math.floor(noise(gy, gx, seed) * 3);
        const dx = sx % 7 - ox, dy = sy % 7 - oy;
        if ((Math.abs(dx) + Math.abs(dy)) === 1) col = c2; else if (dx === 0 && dy === 0) col = lighten(base, 0.55);
        break;
      }
      case 'knit': col = (sy % 2) ? shade(base, 0.9) : base; if (sx % 3 === 0) col = shade(col, 0.94); break;
      case 'woven': col = (sx + sy) % 2 ? shade(base, 0.9) : base; if (sy % 6 === 0) col = mix(col, c2, 0.4); break;
      case 'print': break;
      default: break;
    }
    if (opts.denim) { if ((sx + sy) % 4 === 0) col = lighten(col, 0.1); col = shade(col, 0.95 + noise(sx, sy, seed) * 0.1); }
    if (opts.leather) col = shade(col, 0.92 + noise(sx >> 1, sy >> 1, seed) * 0.16);
    if (opts.metal) col = shade(col, 0.86 + (sy % 7 < 2 ? 0.22 : 0) + noise(sx, sy, seed) * 0.06);   // polished plate with a sheen
    if (opts.fur) col = shade(lighten(col, noise(sx, sy, seed) * 0.25), 0.85 + noise(sx + 3, sy, seed) * 0.25);
    if (opts.mail) col = (sx + (sy >> 1)) % 2 ? shade([150, 150, 156], 1 + (noise(sx, sy, seed) - 0.5) * 0.3) : [96, 96, 104];
    if (opts.straw) col = ((sx >> 1) + (sy >> 1)) % 2 ? shade(col, 0.88) : lighten(col, 0.06);
    if (opts.sheen && fx === Math.floor(fw * 0.3)) col = lighten(col, 0.12);
    // folds: a few darker columns (more for loose garments), and soft shading at the face edges
    if (noise(sx, 1, seed + 3) < 0.12 + loose * 0.14 && noise(sx, sy >> 2, seed + 4) < 0.7) col = shade(col, 0.9);
    if (fw > 2 && (fx === 0 || fx === fw - 1)) col = shade(col, 0.93);
    if (opts.hem !== undefined && sy >= opts.hem - 1) col = shade(col, 0.86);
    if (opts.top !== undefined && sy < opts.top + 1 && opts.collarDark) col = shade(col, 0.9);
    // wear: dirt specks (more near hems and the lower body), stains, a general dulling
    const dirtP = (0.01 + k * 0.2) * (0.55 + clamp(sy / 24, 0, 1) * 0.9);
    const nn = noise(sx, sy, seed + 11);
    if (nn < dirtP) col = mix(col, DIRT, 0.3 + k * 0.35);
    if (q >= 3 && noise(sx >> 2, sy >> 2, seed + 17) < 0.04 * (q - 2)) col = mix(col, shade(DIRT, 0.8), 0.32);
    if (k > 0) col = mix(col, shade(col, 0.82), k * 0.25);
    return col;
  };
  fn.base = base; fn.c2 = c2; fn.q = q;
  return fn;
}

// ----------------------------------------------------------------------------- the person
// B: body measures from person.js (skin pixels): sex, fem, child, form, slimTex, chestW, hipsW, hipsD, armW ...
export function paintSkin(app, B) {
  const P = new Pix(AT, AT);
  const L = partLayout(B.slimTex);
  const sk = hexToRgb(app.skin || '#e6c4a0');
  const seed = app.seed || 7;
  const ctx = { P, L, sk, app, B, seed, R: rng(seed), pieces: [], shelf: new Shelf([[64, 0, 64, 128], [0, 64, 64, 64]]), info: {} };
  const o = app.outfit || {};
  ctx.o = o;
  ctx.hat = o.hat ? templ(o.hat) : null;
  ctx.hatStyle = ctx.hat ? (ctx.hat.shape.style || 'cap') : null;
  underskin(ctx);
  hairBase(ctx);
  faceBase(ctx);
  // base layer: underwear and hosiery
  inner(ctx, o.inner_bottom, 'inner_bottom');
  inner(ctx, o.inner_top, 'inner_top');
  hosiery(ctx, o.feet_inner);
  // outer layer: trousers, then shirts and dresses, then jackets, boots
  const overalls = o.outer_bottom && shapeOf(o.outer_bottom).kind === 'overalls';
  if (!overalls) outerBottom(ctx, o.outer_bottom);
  outerTop(ctx, o.outer_top);
  if (overalls) outerBottom(ctx, o.outer_bottom);           // the bib and straps sit over the shirt
  jacket(ctx, o.jacket);
  footwear(ctx, o.feet_outer);
  faceWear(ctx, o.face);
  hairOver(ctx);
  hairPieces(ctx);
  hatPiece(ctx, o.hat);
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = AT;
  const g = canvas.getContext('2d');
  g.putImageData(new ImageData(P.d, AT, AT), 0, 0);
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.magFilter = THREE.NearestFilter;
  texture.minFilter = THREE.NearestFilter;
  texture.generateMipmaps = false;
  return { canvas, texture, pieces: ctx.pieces, info: ctx.info, layout: L };
}

export function templ(inst) { return inst && REG && REG.clothes ? REG.clothes[String(inst.k || '').split(':')[1]] || null : null; }
function shapeOf(inst) { const t = templ(inst); return (t && t.shape) || {}; }

// ----------------------------------------------------------------------------- underskin
// A smooth, featureless body: skin tone with soft pixel shading (top light, sides and underside darker),
// a little warmth at the knees, elbows and cheeks, hands and feet suggested by shading only.
function underskin(ctx) {
  const { P, L, sk } = ctx;
  const n = (x, y) => noise(x, y, ctx.seed + 5);
  for (const key of Object.keys(L)) {
    const part = L[key];
    const F = boxFaces(part.base, part.w, part.h, part.d);
    for (const [face, r] of Object.entries(F)) {
      const fw = r[2] * U, fh = r[3] * U;
      for (let y = 0; y < fh; y++) {
        for (let x = 0; x < fw; x++) {
          let c = sk;
          const f = face === 'front' ? 1.0 : face === 'back' ? 0.96 : face === 'top' ? 1.03 : face === 'bottom' ? 0.84 : 0.93;
          c = shade(c, f);
          if (face !== 'top' && face !== 'bottom') {
            const yy = y / fh;
            c = shade(c, 1.02 - yy * 0.05);
            if (x === 0 || x === fw - 1) c = shade(c, 0.95);
            if (face === 'front' && fw >= 8 && x > 1 && x < fw - 2 && Math.abs(x - fw / 2 + 0.5) < fw * 0.25) c = shade(c, 1.02);
          }
          c = shade(c, 0.985 + n(r[0] * U + x, r[1] * U + y) * 0.03);
          P.set(r[0] * U + x, r[1] * U + y, c);
        }
      }
    }
  }
  const warm = mix(sk, [232, 130, 120], 0.16);
  // knees (front of the legs at the joint), elbows (back of the arms)
  for (const leg of ['rleg', 'lleg']) faceIter(L[leg], 'base', 'front', (c) => { if (Math.abs(c.fy - 12) <= 1 && c.fx > 0 && c.fx < c.fw - 1) P.tint(c.x, c.y, warm, 0.5); });
  for (const arm of ['rarm', 'larm']) faceIter(L[arm], 'base', 'back', (c) => { if (Math.abs(c.fy - 12) <= 0 && c.fx > 0 && c.fx < c.fw - 1) P.tint(c.x, c.y, warm, 0.45); });
  // hands: the last three pixels of each arm; fingers hinted on the front, a soft knuckle line
  for (const arm of ['rarm', 'larm']) {
    band(L[arm], 'base', 9.5, 12, (c) => { if (c.sy === 19) P.tint(c.x, c.y, shade(sk, 0.9), 0.5); });
    faceIter(L[arm], 'base', 'front', (c) => { if (c.fy >= 22 && c.fx % 2 === 1 && c.fx < c.fw - 1) P.tint(c.x, c.y, shade(sk, 0.86), 0.35); });
  }
  // feet: toes on the front of the leg bottoms, darker soles
  for (const leg of ['rleg', 'lleg']) {
    faceIter(L[leg], 'base', 'front', (c) => { if (c.fy === 23 && c.fx % 2 === 1) P.tint(c.x, c.y, shade(sk, 0.84), 0.5); });
    faceIter(L[leg], 'base', 'bottom', (c) => P.tint(c.x, c.y, shade(sk, 0.75), 0.4));
  }
  // a faint navel and waist shading (no other anatomy: the base body is a smooth mannequin)
  if (ctx.B.child > 0.3) faceIter(L.body, 'base', 'front', (c) => { if (c.fy === 17 && (c.fx === 7 || c.fx === 8)) P.tint(c.x, c.y, shade(sk, 0.78), c.fx === 7 ? 0.45 : 0.25); });
  faceIter(L.body, 'base', 'front', (c) => { if ((c.fy >= 12 && c.fy <= 16) && (c.fx === 0 || c.fx === c.fw - 1)) P.tint(c.x, c.y, shade(sk, 0.85), 0.3); });
}

// ----------------------------------------------------------------------------- hair
const HAIR = {
  // style: [bangs, sides, back, pieces]
  long_straight: ['blunt', 'full', 'full', ['back_long', 'locks_long']],
  long_waves: ['side', 'full', 'full', ['back_long', 'locks_long'], { wavy: 1 }],
  hime: ['blunt', 'full', 'full', ['back_long', 'locks_hime']],
  shoulder: ['parted', 'full', 'full', ['back_mid', 'locks_mid']],
  layered: ['wispy', 'full', 'full', ['back_mid', 'locks_mid']],
  bob: ['blunt', 'bob', 'bob', ['bob']],
  pixie: ['side', 'short', 'short', []],
  short_waves: ['side', 'medium', 'medium', ['back_short'], { wavy: 1 }],
  ponytail: ['parted', 'medium', 'full', ['tail_low', 'locks_short']],
  high_ponytail: ['wispy', 'medium', 'full', ['tail_high', 'locks_short']],
  side_ponytail: ['side', 'medium', 'full', ['tail_side']],
  braid: ['parted', 'medium', 'full', ['braid_back', 'locks_short']],
  twin_braids: ['blunt', 'medium', 'full', ['braids_twin']],
  twin_tails: ['blunt', 'medium', 'full', ['tails_twin', 'locks_short']],
  bun: ['parted', 'medium', 'full', ['bun_back', 'locks_short']],
  updo: ['none', 'medium', 'full', ['bun_top']],
  space_buns: ['blunt', 'medium', 'full', ['buns_twin', 'locks_short']],
  bun_sticks: ['side', 'medium', 'full', ['bun_sticks', 'locks_mid']],
  messy_bun: ['wispy', 'medium', 'full', ['bun_top', 'locks_short']],
  // masculine
  buzz: ['buzz', 'shaved', 'shaved', [], { thin: 1 }],
  crew: ['crew', 'short', 'short', []],
  side_part: ['side_m', 'short', 'short', []],
  messy: ['messy', 'short', 'short', ['tufts']],
  slick_back: ['none', 'short', 'short', []],
  undercut: ['side_m', 'shaved', 'short', []],
  shaggy: ['messy', 'medium', 'medium', ['back_short', 'tufts']],
  swept: ['side', 'medium', 'medium', []],
  curly_top: ['curly', 'short', 'short', ['tufts']],
  long_tied: ['none', 'medium', 'full', ['tail_low']],
  long_loose: ['parted', 'full', 'full', ['back_mid', 'locks_mid']],
  warrior_braid: ['none', 'shaved', 'short', ['braid_back']],
  receding: ['receding', 'short', 'short', [], { thin: 1 }],
  bald: ['bald', 'bald', 'bald', []],
};
export function hairSpec(app) {
  const st = (app.hairstyle && app.hairstyle.style) || 'crew';
  const h = HAIR[st] || HAIR.crew;
  const tex = app.hairtex || 'straight';
  return { style: st, bangs: h[0], sides: h[1], back: h[2], pieces: h[3], wavy: (h[4] && h[4].wavy) || tex === 'wavy', curly: tex === 'curly' || tex === 'coily', thin: h[4] && h[4].thin };
}

// rows (skin pixels from the top of the head) each hat covers on the sides and back
const HAT_COVER = { straw: 2, wide: 2, boater: 2, cap: 2.5, baseball: 3, top: 1.5, beanie: 3.5, fur: 3.5, toque: 2, helmet: 4, hardhat: 3,
  hood: 8, scarf: 6, circlet: 0, animal_hood: 8 };

function hairPainter(ctx) {
  const hc = hexToRgb(ctx.app.hair || '#3a2a1a');
  const spec = ctx.hairSpec || (ctx.hairSpec = hairSpec(ctx.app));
  const s = ctx.seed + 41;
  const dark = shade(hc, 0.68), darker = shade(hc, 0.5), light = lighten(hc, 0.14), shine = lighten(hc, 0.32);
  return (sx, sy, opts = {}) => {
    // sx, sy: texels in the piece / face; strands run downwards
    let wob = spec.wavy ? Math.round(Math.sin(sy * 0.55 + (sx % 5)) * 1.2) : 0;
    const col = Math.floor((sx + wob) / (spec.curly ? 2 : 1));
    const v = noise(col, spec.curly ? (sy >> 1) : (sy >> 3), s);
    let c = v < 0.18 ? dark : v > 0.86 ? light : hc;
    if (spec.curly && noise(sx >> 1, sy >> 1, s + 2) < 0.3) c = dark;
    if (opts.top !== undefined) {
      // glossy ring a little below the crown
      const d = sy - opts.top;
      if (!spec.curly && d >= 0 && d < 2 && noise(col, 3, s + 5) < 0.8) c = d === 0 ? shine : light;
    }
    if (opts.under) c = shade(c, 0.82);
    if (opts.tip && noise(col, 7, s + 9) < 0.5) c = dark;
    if (opts.edge) c = shade(c, 0.9);
    return c;
  };
}

// which texels of the face front (16 x 16 texels) are hair for a bangs style; also used by the outer layer
export function bangsMask(bangs, sides, seed) {
  const m = [];
  for (let y = 0; y < 16; y++) { m.push(new Array(16).fill(0)); }
  const fill = (x, y) => { if (x >= 0 && x < 16 && y >= 0 && y < 16) m[y][x] = 1; };
  const j = (x) => noise(x, 0, seed + 3);
  for (let x = 0; x < 16; x++) {
    let rows = 0;
    switch (bangs) {
      case 'blunt': rows = 5 + (j(x) < 0.4 ? 1 : 0); break;
      case 'side': rows = Math.round(lerp(7, 2, x / 15)) + (j(x) < 0.3 ? 1 : 0); break;
      case 'parted': rows = x === 7 || x === 8 ? 1 : Math.round(1 + Math.abs(x - 7.5) * 0.75) + (j(x) < 0.3 ? 1 : 0); break;
      case 'wispy': rows = 3 + (j(x) < 0.35 ? 2 : 0); break;
      case 'none': rows = 1; break;
      case 'crew': rows = 3; break;
      case 'side_m': rows = x < 10 ? 3 + (x < 4 ? 1 : 0) : 2; break;
      case 'messy': rows = 2 + Math.floor(j(x) * 3); break;
      case 'buzz': rows = 2; break;
      case 'receding': rows = (x < 3 || x > 12) ? 0 : 1; break;
      case 'curly': rows = 3 + (x % 3 === 0 ? 1 : 0); break;
      default: rows = 0;
    }
    for (let y = 0; y < rows; y++) fill(x, y);
  }
  // long and medium styles frame the face with hair at the outer columns
  const frame = sides === 'full' ? 15 : sides === 'bob' ? 13 : sides === 'medium' ? 9 : 0;
  for (let y = 0; y < frame; y++) { fill(0, y); fill(15, y); if (y < frame - 3) { fill(1, y); fill(14, y); } }
  return m;
}

function hairBase(ctx) {
  const { P, L, app } = ctx;
  const spec = ctx.hairSpec = hairSpec(app);
  if (spec.bangs === 'bald') {
    // bald: a little shine on top
    faceIter(L.head, 'base', 'top', (c) => { if (noise(c.fx, c.fy, 3) < 0.05) P.tint(c.x, c.y, [255, 255, 255], 0.15); });
    return;
  }
  const hp = hairPainter(ctx);
  const head = L.head;
  const thin = spec.thin ? 0.55 : 1;
  const put = (c, col) => { if (thin < 1) P.tint(c.x, c.y, col, thin); else P.set(c.x, c.y, col); };
  faceIter(head, 'base', 'top', (c) => put(c, hp(c.fx, c.fy)));
  const sideRows = { full: 16, bob: 14, medium: 11, short: 6, shaved: 3, bald: 0 }[spec.sides] ?? 6;
  const backRows = { full: 16, bob: 14, medium: 15, short: 12, shaved: 5, bald: 0 }[spec.back] ?? 12;
  for (const side of ['right', 'left']) {
    faceIter(head, 'base', side, (c) => {
      // the front edge (toward the face) keeps a sideburn; short styles leave the ear area as skin
      const front = side === 'right' ? c.fx >= c.fw - 2 : c.fx <= 1;
      const rows = sideRows + (front && sideRows <= 6 ? 3 : 0);
      if (c.fy < rows) put(c, hp(c.fx, c.fy, { top: 2 }));
      else if (spec.sides === 'shaved' && c.fy < 12) P.tint(c.x, c.y, shade(hexToRgb(app.hair || '#333'), 0.7), 0.25);
    });
  }
  faceIter(head, 'base', 'back', (c) => { if (c.fy < backRows) put(c, hp(c.fx, c.fy, { top: 2 })); else if (spec.back === 'shaved' && c.fy < 13) P.tint(c.x, c.y, shade(hexToRgb(app.hair || '#333'), 0.7), 0.25); });
  // front: hairline and bangs
  const m = bangsMask(spec.bangs, spec.sides, ctx.seed);
  ctx.bangs = m;
  const f = boxFaces(head.base, 8, 8, 8).front;
  for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) if (m[y][x]) put({ x: f[0] * U + x, y: f[1] * U + y }, hp(x, y, { edge: y === 0 }));
}

function hairOver(ctx) {
  const { P, L, app } = ctx;
  const spec = ctx.hairSpec;
  if (!spec || spec.bangs === 'bald' || spec.thin) return;
  const hp = hairPainter(ctx);
  const head = L.head;
  const cover = ctx.hat ? (HAT_COVER[ctx.hatStyle] ?? 2.5) * U : 0;
  const sideRows = { full: 16, bob: 14, medium: 10, short: 5, shaved: 2, bald: 0 }[spec.sides] ?? 5;
  const backRows = { full: 16, bob: 14, medium: 14, short: 10, shaved: 3, bald: 0 }[spec.back] ?? 10;
  if (!ctx.hat) faceIter(head, 'over', 'top', (c) => P.set(c.x, c.y, hp(c.fx, c.fy)));
  for (const side of ['right', 'left']) faceIter(head, 'over', side, (c) => {
    if (c.fy < cover) return;
    // the lowest row of the side hair is ragged
    if (c.fy < sideRows - (c.fy === sideRows - 1 && noise(c.fx, 1, ctx.seed) < 0.5 ? 1 : 0)) P.set(c.x, c.y, hp(c.fx, c.fy, { top: 2 }));
  });
  faceIter(head, 'over', 'back', (c) => { if (c.fy >= cover && c.fy < backRows) P.set(c.x, c.y, hp(c.fx, c.fy, { top: 2, tip: c.fy === backRows - 1 })); });
  // bangs in front of the forehead (the face itself stays clear), shortened under a hat brim
  const m = ctx.bangs;
  const f = boxFaces(head.over, 8, 8, 8).front;
  for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) {
    if (!m[y][x]) continue;
    if (ctx.hat && y < cover && !(ctx.hatStyle === 'hood' || ctx.hatStyle === 'animal_hood')) continue;
    const frame = x <= 1 || x >= 14;
    if (!frame && y >= 5) continue;            // brows (row 5) show below the bangs
    P.set(f[0] * U + x, f[1] * U + y, hp(x, y));
  }
  // beards on the outer layer for depth
  const fh = (app.hairstyle || {}).facial;
  if (fh === 'full_beard' || fh === 'short_beard') {
    const bc = shade(hexToRgb(app.hair || '#3a2a1a'), 0.92);
    const fr = boxFaces(head.over, 8, 8, 8);
    const rows0 = fh === 'full_beard' ? 11 : 12;
    for (const nm of ['front', 'right', 'left']) {
      const r = fr[nm];
      for (let y = rows0; y < 16; y++) for (let x = 0; x < r[2] * U; x++) {
        if (nm === 'front' && ((y < 13 && x > 4 && x < 11) || (y <= 14 && x >= 6 && x <= 9))) continue;      // the mouth stays clear
        if (nm !== 'front' && (nm === 'right' ? x < 9 : x > 6)) continue;
        if (noise(x, y, 77) < 0.12 && y === 15) continue;
        P.set(r[0] * U + x, r[1] * U + y, shade(bc, 0.85 + noise(x, y, 5) * 0.25));
      }
    }
  }
}

// static parts of the face on the base head front: soft cheeks, freckles, dimples, facial hair
function faceBase(ctx) {
  const { P, L, app, sk } = ctx;
  const f = boxFaces(L.head.base, 8, 8, 8).front;
  const X = f[0] * U, Y = f[1] * U;
  const traits = app.traits || [];
  if (traits.includes('freckles')) {
    const r = rng(ctx.seed + 13);
    for (let i = 0; i < 9; i++) { const x = 3 + Math.floor(r() * 10), y = 11 + Math.floor(r() * 2); if (x >= 6 && x <= 9 && y === 11) continue; P.tint(X + x, Y + y, shade(sk, 0.72), 0.55); }
  }
  // chin shading
  for (let x = 4; x < 12; x++) P.tint(X + x, Y + 15, shade(sk, 0.9), 0.4);
  const fh = (app.hairstyle || {}).facial;
  const hc = hexToRgb(app.hair || '#3a2a1a');
  if (fh && fh !== 'none') {
    const put = (x, y, a = 1) => P.tint(X + x, Y + y, shade(hc, 0.9), a);
    if (fh === 'stubble') { for (let y = 12; y < 16; y++) for (let x = 3; x < 13; x++) if (noise(x, y, 9) < 0.5) put(x, y, 0.35); }
    if (fh === 'moustache' || fh === 'full_beard' || fh === 'short_beard' || fh === 'goatee') for (let x = 5; x < 11; x++) put(x, 12, 0.95);
    if (fh === 'full_beard' || fh === 'short_beard') for (let y = 13; y < 16; y++) for (let x = 2; x < 14; x++) { if (y === 13 && x > 5 && x < 10) continue; put(x, y, 0.92); }
    if (fh === 'goatee') for (let y = 14; y < 16; y++) for (let x = 6; x < 10; x++) put(x, y, 0.95);
    if (fh === 'mutton_chops') for (let y = 9; y < 15; y++) { put(0, y, 0.9); put(1, y, 0.9); put(14, y, 0.9); put(15, y, 0.9); }
  }
}

// ----------------------------------------------------------------------------- base-layer garments
function inner(ctx, inst, slot) {
  if (!inst) return;
  const { P, L } = ctx;
  const s = shapeOf(inst);
  const cp = clothPainter(inst, { spanX: 24, spanY: 10, noHoles: inst.q < 5 });
  const lace = s.lace ? (c) => (c.sx + c.sy) % 3 === 0 : null;
  const paint = (c) => { const col = cp(c); if (!col) return; P.set(c.x, c.y, lace && lace(c) ? lighten(col, 0.25) : col); };
  const body = L.body;
  if (slot === 'inner_bottom') {
    const kind = s.kind || 'briefs';
    if (kind === 'loincloth') {
      band(body, 'base', 9, 12, (c) => { if (c.face === 'front' || c.face === 'back') paint(c); });
      for (const leg of ['rleg', 'lleg']) band(L[leg], 'base', 0, 3.5, (c) => { if ((c.face === 'front' || c.face === 'back') && c.fx > 1) paint(c); });
      return;
    }
    const top = kind === 'boxers' ? 9 : 9.5;
    band(body, 'base', top, 12, paint);
    faceIter(body, 'base', 'bottom', paint);
    const legRows = kind === 'boxers' ? (s.long ? 6 : 3) : 0.5;
    for (const leg of ['rleg', 'lleg']) {
      band(L[leg], 'base', 0, legRows, (c) => {
        // briefs and panties are cut higher on the outside of the leg
        if (kind !== 'boxers' && ((leg === 'rleg' && c.face === 'right') || (leg === 'lleg' && c.face === 'left'))) return;
        paint(c);
      });
    }
    // a waistband row
    band(body, 'base', top, top + 0.5, (c) => P.set(c.x, c.y, shade(cp.base, 0.85)));
    return;
  }
  // inner top
  const kind = s.kind || 'tank';
  if (kind === 'bra' || kind === 'sportsbra' || kind === 'wrap') {
    const r0 = kind === 'sportsbra' ? 1.5 : 2, r1 = kind === 'sportsbra' ? 5 : kind === 'wrap' ? 4.5 : 4.5;
    band(body, 'base', r0, r1, (c) => {
      if (kind === 'bra' && c.face !== 'front' && c.sy > r0 * U + 1) return;   // a narrow band around the back
      paint(c);
    });
    // straps over the shoulders
    if (kind !== 'wrap') {
      const strap = (c) => { const x = c.fx; return x === 3 || x === 12 || (kind === 'sportsbra' && (x === 2 || x === 13)); };
      band(body, 'base', 0, r0, (c) => { if ((c.face === 'front' || c.face === 'back') && strap(c)) paint(c); });
      faceIter(body, 'base', 'top', (c) => { if (strap(c)) paint(c); });
    }
    return;
  }
  // undershirts, camisoles, chemises, thermals
  const r0 = kind === 'tank' ? 1 : 0;
  const r1 = 9.5;
  band(body, 'base', r0, r1, (c) => {
    if (kind === 'tank' && c.sy < 4 && (c.face === 'front' || c.face === 'back') && c.fx > 3 && c.fx < 12) return;   // scoop
    paint(c);
  });
  if (kind === 'tank') band(body, 'base', 0, r0, (c) => { if ((c.face === 'front' || c.face === 'back') && (c.fx === 3 || c.fx === 12)) paint(c); });
  else faceIter(body, 'base', 'top', paint);
  const sl = s.sleeve;
  if (sl === 'short' || sl === 'long') for (const arm of ['rarm', 'larm']) { band(L[arm], 'base', 0, sl === 'long' ? 9.5 : 3, paint); faceIter(L[arm], 'base', 'top', paint); }
  if (s.neck === 'lace' || s.neck === 'drawstring') band(body, 'base', r0, r0 + 0.5, (c) => { if (c.face === 'front' && c.fx % 2 === 0) P.set(c.x, c.y, lighten(cp.base, 0.3)); });
}

function hosiery(ctx, inst) {
  if (!inst) return;
  const { P, L, sk } = ctx;
  const s = shapeOf(inst);
  const cp = clothPainter(inst, { spanX: 16, spanY: 24, noHoles: false });
  const top = { ankle: 9.5, calf: 7.5, knee: 5.5, thigh: 1.5 }[s.height] ?? 9.5;
  for (const leg of ['rleg', 'lleg']) {
    band(L[leg], 'base', top, 12, (c) => {
      let col = cp(c);
      if (!col) return;
      if (s.kind === 'wraps' && c.sy % 3 === 0) col = shade(col, 0.82);
      if (s.stripe && c.sy >= top * U + 1 && c.sy < top * U + 3) col = cp.c2;
      if (s.band && c.sy < top * U + 3) col = shade(col, 0.72);              // the elastic band at the top
      if (c.sy === Math.round(top * U)) col = s.sheer ? shade(col, 0.8) : shade(col, 0.88);
      if (s.sheer) col = mix(sk, col, 0.55);
      P.set(c.x, c.y, col);
    });
    faceIter(L[leg], 'base', 'bottom', (c) => { const col = cp(c); if (col) P.set(c.x, c.y, s.sheer ? mix(sk, col, 0.6) : col); });
  }
  ctx.info.hosiery = { top, col: cp.base };
}

// ----------------------------------------------------------------------------- outer layer
const SKIRT_LEN = { mini: 0.35, hot: 0.3, thigh: 0.48, short: 0.55, knee: 1.0, capri: 1.35, shin: 1.45, ankle: 1.85, full: 1.95, floor: 2.02 };

function outerBottom(ctx, inst) {
  if (!inst) return;
  const { P, L } = ctx;
  const s = shapeOf(inst);
  const kind = s.kind || 'pants';
  const body = L.body;
  if (kind === 'skirt') {
    const cp = clothPainter(inst, { spanX: 24, spanY: 8 });
    band(body, 'over', 8, 12, (c) => { const col = cp(c); if (col) P.set(c.x, c.y, c.sy < 17 ? shade(col, 0.88) : col); });
    skirtPiece(ctx, inst, { len: SKIRT_LEN[s.length] ?? 1.0, fit: s.fit || 'regular', from: 'hips' });
    return;
  }
  const len = { full: 12, capri: 9, knee: 6.5, short: 3, hot: 1.5 }[s.length] ?? 12;
  const cp = clothPainter(inst, { spanX: 16, spanY: 24, hem: len * U, denim: (inst.col && s.seams) || /2a4a7a|3a5a8a|1a2a4a|5a7aa0/.test(inst.col || ''), loose: s.fit === 'loose' || s.fit === 'wide', fur: s.fur, leather: s.mat === 'leather' });
  const cpTop = clothPainter(inst, { spanX: 24, spanY: 8, denim: s.seams });
  const top = kind === 'overalls' ? 2.5 : 8;
  band(body, 'over', top, 12, (c) => {
    if (kind === 'overalls' && c.sy < 16 && (c.face === 'right' || c.face === 'left')) return;      // bib: front and back only
    if (kind === 'overalls' && c.sy < 16 && c.face === 'front' && (c.fx < 3 || c.fx > 12)) return;
    if (kind === 'overalls' && c.sy < 16 && c.face === 'back' && !(c.fx === 3 || c.fx === 4 || c.fx === 11 || c.fx === 12)) return;
    let col = cpTop(c);
    if (!col) return;
    if (c.sy === 16 || c.sy === 17) col = shade(col, 0.82);        // waistband
    if (s.seams && c.face === 'front' && c.sy > 17 && (c.fx === 3 || c.fx === 12) && c.sy < 21) col = lighten(col, 0.18);   // pocket stitching
    P.set(c.x, c.y, col);
  });
  faceIter(body, 'over', 'bottom', (c) => { const col = cpTop(c); if (col) P.set(c.x, c.y, col); });
  if (kind === 'overalls') {
    // straps over the shoulders and a bib pocket
    faceIter(body, 'over', 'top', (c) => { if (c.fx === 3 || c.fx === 4 || c.fx === 11 || c.fx === 12) P.set(c.x, c.y, cpTop.base); });
    band(body, 'over', 0, 2.5, (c) => { if ((c.face === 'front' || c.face === 'back') && (c.fx === 3 || c.fx === 4 || c.fx === 11 || c.fx === 12)) P.set(c.x, c.y, cpTop.base); });
    band(body, 'over', 4, 6, (c) => { if (c.face === 'front' && c.fx > 5 && c.fx < 10) P.set(c.x, c.y, shade(cpTop.base, 0.85)); });
    band(body, 'over', 2.5, 3, (c) => { if (c.face === 'front' && (c.fx === 3 || c.fx === 12)) P.set(c.x, c.y, [200, 180, 90]); });
  }
  if (kind === 'skirt' || len <= 0) return;
  for (const leg of ['rleg', 'lleg']) {
    band(L[leg], 'over', 0, len, (c) => {
      let col = cp(c);
      if (!col) return;
      if (s.crease && c.face === 'front' && c.fx === 3) col = shade(col, 0.85);
      if (s.stripe && ((leg === 'rleg' && c.face === 'right') || (leg === 'lleg' && c.face === 'left')) && (c.fx === 3 || c.fx === 4)) col = cp.c2;
      if (s.seams && ((leg === 'rleg' && c.face === 'right') || (leg === 'lleg' && c.face === 'left')) && c.fx === 4) col = lighten(col, 0.12);
      if (s.patches && c.face === 'front' && c.sy >= 10 && c.sy < 14 && c.fx >= 2 && c.fx < 6) col = shade(mix(col, [140, 110, 70], 0.6), 0.95);
      P.set(c.x, c.y, col);
    });
    faceIter(L[leg], 'over', 'top', (c) => { const col = cp(c); if (col) P.set(c.x, c.y, col); });
  }
  if (s.flare) for (const leg of ['rleg', 'lleg']) band(L[leg], 'over', len - 1, len, (c) => { const col = cp(c); if (col) P.set(c.x, c.y, shade(col, 0.8)); });
  ctx.info.pantsLen = len;
}

function outerTop(ctx, inst) {
  if (!inst) return;
  const { P, L, sk } = ctx;
  const s = shapeOf(inst);
  const kind = s.kind || 'shirt';
  const body = L.body;
  const cp = clothPainter(inst, { spanX: 24, spanY: 22, hem: 99, loose: kind === 'robe' || kind === 'sweater' || kind === 'tunic', mail: kind === 'mail',
    leather: kind === 'vest' && s.mat !== 'metal', metal: s.mat === 'metal', pat: kind === 'sweater' && inst.pat === 'solid' ? 'knit' : undefined });
  if (kind === 'harness') {
    const strap = (c) => (c.face === 'front' || c.face === 'back') && (c.fx === 4 || c.fx === 11 || (c.sy >= 12 && c.sy < 14));
    band(body, 'over', 0, 9, (c) => { if (strap(c) || (c.sy >= 12 && c.sy < 14)) P.set(c.x, c.y, shade(cp.base, 0.9 + noise(c.sx, c.sy, 3) * 0.2)); });
    return;
  }
  if (kind === 'corset') {
    band(body, 'over', 3, 9, (c) => {
      let col = cp(c); if (!col) return;
      if (c.face === 'front' && (c.fx === 7 || c.fx === 8) && c.sy % 2 === 0) col = cp.c2;
      P.set(c.x, c.y, col);
    });
    return;
  }
  const lenRows = { crop: 5, waist: 8, hip: 10, thigh: 12, knee: 12, ankle: 12, floor: 12, shin: 12 }[s.length] ?? (kind === 'tunic' ? 12 : 9.5);
  const neck = s.neck || 'crew';
  const offShoulder = neck === 'off_shoulder';
  const r0 = offShoulder ? 1.5 : 0;
  const hemT = lenRows * U;
  const paintTorso = (c) => {
    // necklines are cut from the front (and a little of the back)
    const fx = c.fx, sy = c.sy;
    if (c.face === 'front') {
      const mid = Math.abs(fx - 7.5);
      if (neck === 'v' && sy < 6 - mid * 1.1) return;
      if ((neck === 'scoop' || neck === 'lace') && sy < 3 && mid < 4.5 - sy) return;
      if (neck === 'torn' && sy < 2 && mid < 3) return;
      if (neck === 'crew' && sy === 0 && mid < 2.5) return;
    }
    let col = cp(c);
    if (!col) return;
    if (sy >= hemT - 1) col = shade(col, 0.86);
    if (s.buttons && c.face === 'front' && (fx === 7) && sy % 4 === 2 && sy < hemT - 2) col = lighten(cp.c2, 0.2);
    if (s.tie && c.face === 'front' && (fx === 7 || fx === 8) && sy >= 1 && sy < 15 - (fx === 8 ? 1 : 0)) col = cp.c2;
    if (s.belt && sy >= 15 && sy < 17) col = (c.face === 'front' && (fx === 7 || fx === 8)) ? [214, 180, 80] : [52, 36, 24];
    if (s.pocket && c.face === 'front' && sy >= 12 && sy < 16 && fx >= 3 && fx < 13) col = sy === 12 ? shade(col, 0.8) : shade(col, 0.93);
    if (s.insignia && c.face === 'front' && sy >= 3 && sy < 5 && fx >= 10 && fx < 12) col = [220, 186, 70];
    if (s.vest && (c.face === 'front' || c.face === 'back') && sy >= 2 && !(c.face === 'front' && Math.abs(fx - 7.5) < 1.6 && sy < 8)) col = shade(cp.c2, 0.95 + noise(c.sx, c.sy, 4) * 0.08);
    if (s.apron && c.face === 'front' && sy >= 12 && fx >= 2 && fx < 14) col = [232, 228, 216];
    if ((neck === 'ruffle' || neck === 'collar') && sy < 2 && c.face === 'front' && Math.abs(fx - 7.5) < 4) col = neck === 'ruffle' ? lighten(col, 0.25) : lighten(col, 0.12);
    if (neck === 'laced' && c.face === 'front' && sy < 7 && (fx === 7 || fx === 8)) col = (sy % 2) ? cp.c2 : skinOrUnder(ctx, c);
    if (neck === 'fur' && sy < 2) col = shade([214, 204, 186], 0.9 + noise(c.sx, sy, 2) * 0.2);
    if (inst.pat === 'print' && c.face === 'front' && sy >= 4 && sy < 12 && fx >= 4 && fx < 12) col = printPixel(inst, fx - 4, sy - 4, cp);
    if (s.bow && c.face === 'front' && sy >= 2 && sy < 7) {
      // a ribbon bow at the collar: two wings, a knot and two tails
      const r = sy - 2, d = Math.abs(fx - 7.5);
      const bowC = lum(cp.c2) > 0.2 && lum(cp.c2) < 0.85 ? cp.c2 : [204, 56, 78];
      if ((r <= 2 && d >= 1.5 && d <= 3.5 && !(r === 0 && d < 2.5)) || (r >= 1 && r <= 2 && d < 1)) col = d < 1 ? shade(bowC, 0.8) : bowC;
      else if ((r === 3 && Math.abs(d - 1.5) < 0.6) || (r === 4 && Math.abs(d - 2.5) < 0.6)) col = shade(bowC, 0.9);
    }
    P.set(c.x, c.y, col);
  };
  band(body, 'over', r0, Math.min(12, lenRows), paintTorso);
  if (!offShoulder) faceIter(body, 'over', 'top', (c) => { const col = cp(c); if (col) P.set(c.x, c.y, col); });
  if (lenRows >= 12) faceIter(body, 'over', 'bottom', (c) => { const col = cp(c); if (col) P.set(c.x, c.y, col); });
  // tunics and long shirts hang over the top of the thighs
  if (lenRows >= 12 && !['dress', 'robe'].includes(kind) && !(s.skirt)) {
    const over = s.length === 'thigh' || kind === 'tunic' ? 3 : 0;
    if (over) skirtPiece(ctx, inst, { len: 0.5, fit: 'regular', from: 'hips', tunic: true });
  }
  // sleeves
  const sl = s.sleeve || (['tank', 'vest', 'wrap'].includes(kind) ? 'none' : 'short');
  const sleeveRows = { none: 0, short: 3.5, puff: 3, long: 9.5, rolled: 6 }[s.rolled ? 'rolled' : sl] ?? 3.5;
  if (sleeveRows > 0 && kind !== 'vest' && kind !== 'wrap') {
    const scp = clothPainter(inst, { spanX: 14, spanY: 18, hem: sleeveRows * U, mail: kind === 'mail', pat: kind === 'sweater' && inst.pat === 'solid' ? 'knit' : undefined });
    for (const arm of ['rarm', 'larm']) {
      band(L[arm], 'over', offShoulder ? 1 : 0, sleeveRows, (c) => {
        let col = scp(c); if (!col) return;
        if (s.rolled && c.sy >= sleeveRows * U - 2) col = lighten(col, 0.08);
        if (kind === 'sweater' && sl === 'long' && c.sy >= sleeveRows * U - 2) col = shade(col, 0.85);      // ribbed cuffs
        P.set(c.x, c.y, col);
      });
      if (!offShoulder) faceIter(L[arm], 'over', 'top', (c) => { const col = scp(c); if (col) P.set(c.x, c.y, col); });
    }
    if (sl === 'puff') puffSleeves(ctx, inst);
  }
  if (neck === 'hood') hoodDown(ctx, inst, kind);
  if (kind === 'dress' || kind === 'robe' || s.skirt) {
    skirtPiece(ctx, inst, { len: SKIRT_LEN[s.length] ?? 1.0, fit: s.skirt || (kind === 'robe' ? 'regular' : 'flared'), from: 'waist' });
    // the dress also covers the hips under its skirt
    band(body, 'over', Math.max(r0, 8), 12, paintTorso);
  }
  if (s.hood && kind === 'robe') hoodDown(ctx, inst, kind);
  if (neck === 'hood' && /hoodie|crop_hoodie/.test(inst.k)) drawstrings(ctx);
  ctx.info.topLen = lenRows;
}

function skinOrUnder(ctx, c) { const p = ctx.P.get(c.x - (ctx.L.body.over[0] - ctx.L.body.base[0]) * U, c.y - (ctx.L.body.over[1] - ctx.L.body.base[1]) * U); return [p[0], p[1], p[2]]; }

function printPixel(inst, x, y, cp) {
  // a small emblem on the chest: one of a few pixel designs (gear, star, heart, skull, stripe)
  const designs = [
    ['..XXXX..', '.X....X.', 'X..XX..X', 'X.X..X.X', 'X.X..X.X', 'X..XX..X', '.X....X.', '..XXXX..'],
    ['...XX...', '...XX...', 'XXXXXXXX', '.XXXXXX.', '..XXXX..', '.XX..XX.', 'XX....XX', '........'],
    ['.XX..XX.', 'XXXXXXXX', 'XXXXXXXX', 'XXXXXXXX', '.XXXXXX.', '..XXXX..', '...XX...', '........'],
    ['.XXXXXX.', 'XXXXXXXX', 'X..XX..X', 'X..XX..X', 'XXXXXXXX', '.XX..XX.', '.XXXXXX.', '.X.X.X..'],
    ['XXXXXXXX', '........', 'XXXXXXXX', '........', 'XXXXXXXX', '........', 'XXXXXXXX', '........'],
  ];
  const d = designs[(inst.seed || 0) % designs.length];
  const row = d[Math.floor(y / 1)] || '';
  return row[x] === 'X' ? cp.c2 : cp.base;
}

function jacket(ctx, inst) {
  if (!inst) return;
  const { P, L } = ctx;
  const s = shapeOf(inst);
  const kind = s.kind || 'jacket';
  const body = L.body;
  const cp = clothPainter(inst, { spanX: 24, spanY: 22, leather: s.style === 'biker' || s.mat === 'leather', denim: s.style === 'denim', fur: s.fur, loose: kind === 'coat',
    pat: s.style === 'cardigan' && inst.pat === 'solid' ? 'knit' : undefined });
  if (kind === 'apron') {
    band(body, 'over', 2, 12, (c) => { if (c.face === 'front' && c.fx >= 2 && c.fx < 14) { const col = cp(c); if (col) P.set(c.x, c.y, col); } else if (c.sy >= 14 && c.sy < 15) P.set(c.x, c.y, shade(cp.base, 0.8)); });
    band(body, 'over', 0, 2, (c) => { if ((c.face === 'front' || c.face === 'back') && (c.fx === 3 || c.fx === 12)) P.set(c.x, c.y, shade(cp.base, 0.85)); });
    skirtPiece(ctx, inst, { len: 1.0, fit: 'tight', from: 'waist', apron: true });
    return;
  }
  if (kind === 'tabard') {
    band(body, 'over', 0, 12, (c) => {
      if (!(c.face === 'front' || c.face === 'back') || c.fx < 2 || c.fx > 13) return;
      let col = cp(c); if (!col) return;
      if (s.insignia && c.face === 'front' && c.sy >= 6 && c.sy < 14 && c.fx >= 6 && c.fx < 10) col = cp.c2;
      P.set(c.x, c.y, col);
    });
    faceIter(body, 'over', 'top', (c) => { if (c.fx >= 2 && c.fx < 14) P.set(c.x, c.y, cp.base); });
    skirtPiece(ctx, inst, { len: 0.75, fit: 'tight', from: 'hips', tabard: true });
    return;
  }
  if (kind === 'cloak') {
    capePiece(ctx, inst, s);
    return;
  }
  // jackets and coats: open front shows what is under them; lapels, buttons, zips, fur collars
  const len = kind === 'coat' ? 12 : 10.5;
  const open = !s.zip && s.style !== 'denim';
  band(body, 'over', 0, len, (c) => {
    const fx = c.fx, sy = c.sy;
    if (open && c.face === 'front' && Math.abs(fx - 7.5) < (sy < 10 ? 2.2 - sy * 0.12 : 1.2) && sy < 20) return;
    let col = cp(c); if (!col) return;
    if (s.lapels && c.face === 'front' && sy < 10 && Math.abs(fx - 7.5) >= 1.5 && Math.abs(fx - 7.5) < 3.5 - sy * 0.15) col = shade(col, 0.78);
    if (s.zip && c.face === 'front' && fx === 7) col = [180, 180, 186];
    if (s.buttons && c.face === 'front' && (fx === 5 || fx === 10) && sy % 5 === 2) col = [30, 24, 20];
    if (s.fur && sy < 2) col = shade([216, 204, 184], 0.88 + noise(c.sx, sy, 6) * 0.2);
    if (s.belt && sy >= 15 && sy < 17) col = shade(col, 0.7);
    if (sy >= len * U - 1) col = shade(col, 0.85);
    P.set(c.x, c.y, col);
  });
  faceIter(body, 'over', 'top', (c) => { const col = cp(c); if (col) P.set(c.x, c.y, s.fur ? [214, 202, 182] : col); });
  const scp = clothPainter(inst, { spanX: 14, spanY: 20, hem: 9.5 * U, leather: s.style === 'biker', denim: s.style === 'denim', pat: s.style === 'cardigan' && inst.pat === 'solid' ? 'knit' : undefined });
  for (const arm of ['rarm', 'larm']) {
    band(L[arm], 'over', 0, 9.5, (c) => { let col = scp(c); if (!col) return; if (c.sy >= 17) col = s.fur ? [214, 202, 182] : shade(col, 0.86); P.set(c.x, c.y, col); });
    faceIter(L[arm], 'over', 'top', (c) => { const col = scp(c); if (col) P.set(c.x, c.y, col); });
  }
  if (kind === 'coat' && s.length) skirtPiece(ctx, inst, { len: SKIRT_LEN[s.length] ?? 1.0, fit: 'regular', from: 'hips', coat: true });
  if (s.hood) hoodDown(ctx, inst, kind);
}

function footwear(ctx, inst) {
  if (!inst) return;
  const { P, L } = ctx;
  const s = shapeOf(inst);
  const kind = s.kind || 'shoes';
  const cp = clothPainter(inst, { spanX: 16, spanY: 6, leather: kind === 'boots' || s.style === 'oxford' || s.style === 'loafer', fur: s.fur, noHoles: !s.holes && inst.q < 5 });
  if (kind === 'boots') {
    const top = { ankle: 9, mid: 7.5, calf: 6, knee: 4.5 }[s.height] ?? 8;
    for (const leg of ['rleg', 'lleg']) band(L[leg], 'over', top, 12, (c) => {
      let col = cp(c); if (!col) return;
      if (s.laces && c.face === 'front' && (c.fx === 3 || c.fx === 4) && c.sy % 2 === 0) col = [214, 206, 190];
      if (s.fur && c.sy < top * U + 2) col = shade([220, 208, 186], 0.9 + noise(c.sx, c.sy, 3) * 0.2);
      if (c.sy === Math.round(top * U)) col = shade(col, 0.85);
      P.set(c.x, c.y, col);
    });
  }
  shoePiece(ctx, inst, s, cp);
}

function faceWear(ctx, inst) {
  if (!inst) return;
  const s = shapeOf(inst);
  if (s.kind === 'scarf') {
    // a face scarf wraps the lower head on the outer layer
    const { P, L } = ctx;
    const cp = clothPainter(inst, { spanX: 32, spanY: 6, noHoles: true });
    band(L.head, 'over', 4.5, 8, (c) => { const col = cp(c); if (col) P.set(c.x, c.y, col); });
    return;
  }
  glassesPiece(ctx, inst, s);
}

// ----------------------------------------------------------------------------- 3D pieces
// A piece is a box (or a skirt) attached to a joint, textured from its own region of the extras atlas.
// pos/size in skin pixels in the joint's space; hinge pieces swing about `hinge`.
function boxRegion(ctx, w, h, d) {
  const tw = Math.max(0.5, Math.round(w * U) / U), th = Math.max(0.5, Math.round(h * U) / U), td = Math.max(0.5, Math.round(d * U) / U);
  const o = ctx.shelf.alloc(2 * (tw + td), td + th);
  if (!o) return null;
  return { o, w: tw, h: th, d: td, faces: boxFaces(o, tw, th, td) };
}
function paintRegion(ctx, reg, fn) {
  for (const [face, r] of Object.entries(reg.faces)) {
    const fw = Math.round(r[2] * U), fh = Math.round(r[3] * U);
    for (let y = 0; y < fh; y++) for (let x = 0; x < fw; x++) {
      const col = fn(face, x, y, fw, fh);
      if (col) ctx.P.set(Math.round(r[0] * U) + x, Math.round(r[1] * U) + y, col, col[3] === undefined ? 255 : col[3]);
    }
  }
}
function addPiece(ctx, p) { ctx.pieces.push(p); return p; }

function hairPieces(ctx) {
  const spec = ctx.hairSpec;
  if (!spec || !spec.pieces.length) return;
  const B = ctx.B;
  const hp = hairPainter(ctx);
  // a hat hides pieces on top of the head; hoods, helmets and scarves also hide a bun at the back
  const topHidden = !!ctx.hat;
  const covered = !!ctx.hat && ['beanie', 'helmet', 'hood', 'animal_hood', 'fur', 'top', 'toque', 'scarf'].includes(ctx.hatStyle);
  const hairBox = (name, joint, size, pos, opts = {}) => {
    const reg = boxRegion(ctx, size[0], size[1], size[2]);
    if (!reg) return null;
    paintRegion(ctx, reg, (face, x, y, fw, fh) => {
      if (opts.braid && face !== 'top' && face !== 'bottom') {
        const k = (y + (x % 2 ? 2 : 0)) % 4;
        const c = hp(x + 30, y, {});
        return k === 0 ? shade(c, 0.7) : c;
      }
      if (opts.ragged && (face === 'front' || face === 'back' || face === 'right' || face === 'left') && y >= fh - 2 && noise(x, y, ctx.seed + name.length) < (y === fh - 1 ? 0.55 : 0.2)) return null;
      return hp(x + (face === 'back' ? 20 : face === 'left' ? 40 : 0), y, { top: opts.ring !== undefined ? opts.ring : undefined, under: face === 'bottom', tip: y >= fh - 2 });
    });
    return addPiece(ctx, Object.assign({ name, joint, kind: 'box', size, pos, reg, hair: true }, opts.extra || {}));
  };
  const W = 8, chestH = B.chestH;
  for (const p of spec.pieces) {
    switch (p) {
      case 'back_long': {
        // a curtain of hair from the nape down the back; it hangs from the chest so turning the head doesn't swing it
        const len = 10 + (B.fem ? 2 : 0);
        hairBox('back_long', 'chest', [W + 0.6, len, 1.4], [0, chestH + 1.5 - len / 2, B.chestD / 2 + 0.9], { ragged: true, extra: { hinge: [0, chestH + 1.5, B.chestD / 2 + 0.9], sway: 0.6 } });
        break;
      }
      case 'back_mid': hairBox('back_mid', 'chest', [W + 0.6, 5.5, 1.3], [0, chestH + 1.2 - 2.75, B.chestD / 2 + 0.85], { ragged: true, extra: { hinge: [0, chestH + 1.2, B.chestD / 2 + 0.85], sway: 0.35 } }); break;
      case 'back_short': hairBox('back_short', 'head', [W + 0.9, 2.5, 1.0], [0, -0.75, 4.2], { ragged: true }); break;
      case 'bob': {
        hairBox('bob_back', 'head', [W + 1.0, 3, 1.2], [0, -0.5, 4.1], { ragged: false });
        for (const sx of [-1, 1]) hairBox('bob_side' + sx, 'head', [1.1, 3.2, W + 0.6], [sx * 4.55, 0.4, 0.4], { ragged: false });
        break;
      }
      case 'locks_long': case 'locks_mid': case 'locks_short': case 'locks_hime': {
        const len = p === 'locks_long' ? 9 : p === 'locks_mid' ? 6 : p === 'locks_hime' ? 7 : 3.2;
        for (const sx of [-1, 1]) {
          const w = p === 'locks_hime' ? 1.6 : 1.2;
          hairBox('lock' + sx, 'head', [w, len, 2.2], [sx * (4.2 + w / 2 - 0.15), 3 - len / 2 + 0.5, -2.6], { ragged: true, extra: { lock: sx } });
        }
        break;
      }
      case 'tail_low': case 'tail_high': {
        const hy = p === 'tail_high' ? 6.6 : 3.2;
        const len = p === 'tail_high' ? 9 : 7.5;
        hairBox('tail', 'head', [2.6, len, 2.4], [0, hy - len / 2, 5.1], { ragged: true, extra: { hinge: [0, hy, 4.6], sway: 1.0, swing: true } });
        tie(ctx, 'head', [0, hy, 4.45], p === 'tail_high' ? 0 : 1);
        break;
      }
      case 'tail_side': {
        hairBox('tail', 'head', [2.4, 8, 2.4], [-4.9, 4.5 - 4, 1.2], { ragged: true, extra: { hinge: [-4.9, 4.5, 1.2], sway: 0.8, swing: true } });
        tie(ctx, 'head', [-4.3, 4.6, 1.2], 2);
        break;
      }
      case 'tails_twin': {
        for (const sx of [-1, 1]) hairBox('tail' + sx, 'head', [2.4, 10, 2.4], [sx * 5.0, 6.2 - 5, 1.6], { ragged: true, extra: { hinge: [sx * 5.0, 6.2, 1.6], sway: 0.8, swing: true } });
        for (const sx of [-1, 1]) tie(ctx, 'head', [sx * 4.45, 6.3, 1.6], 3 + sx);
        break;
      }
      case 'braid_back': hairBox('braid', 'head', [2, 9, 2], [0, 0.5 - 4.5, 3.4], { braid: true, extra: { hinge: [0, 0.5, 3.4], sway: 0.6, swing: true } }); tie(ctx, 'head', [0, -8.2, 3.4], 4); break;
      case 'braids_twin': for (const sx of [-1, 1]) hairBox('braid' + sx, 'head', [1.8, 9, 1.8], [sx * 4.6, 1 - 4.5, -0.8], { braid: true, extra: { hinge: [sx * 4.6, 1, -0.8], sway: 0.4, swing: true } }); break;
      case 'bun_back': if (!covered) { hairBox('bun', 'head', [3.2, 3.2, 2.6], [0, 4.8, 5.0], {}); } break;
      case 'bun_top': if (!topHidden) { hairBox('bun', 'head', [3.6, 3, 3.6], [0, 9.8, 0.6], { ring: 0 }); } break;
      case 'buns_twin': if (!topHidden) for (const sx of [-1, 1]) hairBox('bun' + sx, 'head', [2.8, 2.8, 2.8], [sx * 3.6, 8.9, 1.2], { ring: 0 }); break;
      case 'bun_sticks': if (!topHidden) {
        hairBox('bun', 'head', [3.4, 3.4, 3.0], [1.4, 8.6, 2.6], { ring: 0 });
        stick(ctx, [1.4, 9.2, 2.6], 0.5);
        stick(ctx, [1.4, 8.8, 2.6], -0.35);
      } break;
      case 'tufts': if (!topHidden) {
        const r = rng(ctx.seed + 3);
        for (let i = 0; i < 5; i++) hairBox('tuft' + i, 'head', [1.4 + r(), 1 + r() * 0.8, 1.4 + r()], [-3 + r() * 6, 8.6 + r() * 0.3, -3 + r() * 6], {});
      } break;
      default: break;
    }
  }
}

function tie(ctx, joint, pos, k) {
  const col = [[200, 60, 80], [60, 60, 70], [230, 200, 80], [90, 140, 220], [200, 60, 80]][((ctx.seed + k) % 5 + 5) % 5];
  const reg = boxRegion(ctx, 1.2, 1.2, 1.2);
  if (!reg) return;
  paintRegion(ctx, reg, (f, x, y) => shade(col, 0.9 + ((x + y) % 2) * 0.1));
  addPiece(ctx, { name: 'tie', joint, kind: 'box', size: [1.4, 1.2, 1.4], pos, reg });
}
function stick(ctx, pos, rz) {
  const reg = boxRegion(ctx, 0.5, 0.5, 6);
  if (!reg) return;
  paintRegion(ctx, reg, (f, x, y) => x % 3 === 0 ? [180, 170, 150] : [232, 228, 214]);
  addPiece(ctx, { name: 'stick', joint: 'head', kind: 'box', size: [0.5, 0.5, 6], pos, reg, rot: [0, rz, 0.4 * Math.sign(rz)] });
}

// skirts, dress skirts, coat tails, aprons and tunic hems: a tapered tube around the hips that the legs push
function skirtPiece(ctx, inst, o) {
  const B = ctx.B;
  const s = shapeOf(inst);
  const fit = o.fit;
  const L = clamp(o.len, 0.3, 2.05);
  const topY = o.from === 'waist' ? B.hipsH + 0.2 : B.hipsH - 1.2;
  const legLen = B.thighLen + B.shinLen;
  const lenPx = Math.max(2.5, topY + (L <= 1 ? B.thighLen * L : B.thighLen + (L - 1) * B.shinLen));
  const len = Math.min(lenPx, topY + legLen - 0.2);
  const flare = { tight: 0.25, regular: 0.6, wrap: 0.7, pleated: 1.0, flared: 1.4, full: 2.1 }[fit] ?? 0.7;
  const w0 = B.hipsW + 0.6, d0 = B.hipsD + 0.6;
  const w1 = w0 + flare * 2 * clamp(len / 8, 0.4, 1.4), d1 = d0 + flare * 2 * clamp(len / 8, 0.4, 1.4);
  const sw = (w0 + w1) / 2, sd = (d0 + d1) / 2;
  const o2 = ctx.shelf.alloc(2 * (sw + sd), len);
  if (!o2) return;
  const cp = clothPainter(inst, { spanX: 2 * (sw + sd) * U, spanY: len * U, hem: Math.round(len * U), loose: fit !== 'tight' });
  const fw = Math.round(2 * (sw + sd) * U), fh = Math.round(len * U);
  const fdw = Math.round(sd * U), fww = Math.round(sw * U);
  const X = Math.round(o2[0] * U), Y = Math.round(o2[1] * U);
  for (let y = 0; y < fh; y++) for (let x = 0; x < fw; x++) {
    const face = x < fdw ? 'right' : x < fdw + fww ? 'front' : x < 2 * fdw + fww ? 'left' : 'back';
    const fx = face === 'right' ? x : face === 'front' ? x - fdw : face === 'left' ? x - fdw - fww : x - 2 * fdw - fww;
    if (o.apron && face !== 'front') continue;
    if (o.tabard && face !== 'front' && face !== 'back') continue;
    if (o.tabard && (fx < 2 || fx > fww - 3)) continue;
    if (o.coat && face === 'front' && Math.abs(fx - fww / 2 + 0.5) < 1.6) continue;              // open front
    if (o.apron && (fx < 2 || fx > fww - 3)) continue;
    let col = cp({ sx: x, sy: y, fx, fw: face === 'front' || face === 'back' ? fww : fdw, face });
    if (!col) continue;
    if (fit === 'pleated' && (fx % 3 === 0)) col = shade(col, 0.82);
    if (fit === 'pleated' && (fx % 3 === 1)) col = lighten(col, 0.05);
    if (y < 2) col = o.from === 'waist' ? col : shade(col, 0.88);
    if (s.apron && face === 'front' && fx > 2 && fx < fww - 3) col = [234, 230, 218];
    if (fit === 'wrap' && face === 'front' && Math.abs(fx - (fww * 0.7 - y * 0.15)) < 1) col = shade(col, 0.78);
    if (o.tunic && y >= fh - 2) col = shade(col, 0.85);
    ctx.P.set(X + x, Y + y, col);
  }
  addPiece(ctx, { name: o.coat ? 'coat' : o.apron ? 'apron' : 'skirt', joint: 'hips', kind: 'skirt', topY, len, w0, d0, w1, d1, z: B.hipsZ, o: o2, sw, sd, tight: fit === 'tight' });
  ctx.info.skirt = { len, from: o.from };
}

function puffSleeves(ctx, inst) {
  const B = ctx.B;
  const cp = clothPainter(inst, { spanX: 20, spanY: 6, noHoles: true });
  const w = B.armW + 1.4, d = B.armD + 1.4, h = 2.8;
  const reg = boxRegion(ctx, w, h, d);
  if (!reg) return;
  paintRegion(ctx, reg, (f, x, y, fw, fh) => { let c = cp({ sx: x, sy: y, fx: x, fw, face: f }); if (!c) return null; if (f !== 'top' && f !== 'bottom' && x % 3 === 0) c = shade(c, 0.86); if (y === fh - 1 && f !== 'top') c = shade(c, 0.8); return c; });
  for (const side of ['L', 'R']) addPiece(ctx, { name: 'puff' + side, joint: 'shoulder' + side, kind: 'box', size: [w, h, d], pos: [0, 1.5 - h / 2 + 0.3, 0], reg });
}

function hoodDown(ctx, inst, kind) {
  const B = ctx.B;
  const cp = clothPainter(inst, { spanX: 30, spanY: 8, noHoles: true });
  const w = B.chestW * 0.72, h = 2.6, d = 2.2;
  const reg = boxRegion(ctx, w, h, d);
  if (!reg) return;
  paintRegion(ctx, reg, (f, x, y, fw, fh) => { let c = cp({ sx: x, sy: y, fx: x, fw, face: f }); if (!c) return null; if (f === 'top') c = shade(c, 0.75); return c; });
  addPiece(ctx, { name: 'hood_down', joint: 'chest', kind: 'box', size: [w, h, d], pos: [0, B.chestH - h / 2 + 0.6, B.chestD / 2 + d / 2 - 0.2], reg });
}

function drawstrings(ctx) {
  const B = ctx.B;
  const reg = boxRegion(ctx, 0.5, 3, 0.5);
  if (!reg) return;
  paintRegion(ctx, reg, (f, x, y, fw, fh) => (y >= fh - 2 ? [190, 190, 196] : [244, 242, 236]));
  for (const sx of [-1, 1]) addPiece(ctx, { name: 'string', joint: 'chest', kind: 'box', size: [0.5, 3, 0.5], pos: [sx * 1.4, B.chestH - 2.2, -B.chestD / 2 - 0.55], reg, sway: 0.2 });
}

function capePiece(ctx, inst, s) {
  const B = ctx.B;
  const len = s.length === 'shin' || s.trim ? 17 : 13;
  const cp = clothPainter(inst, { spanX: 40, spanY: len * U, hem: len * U, fur: false, loose: true });
  const w = B.chestW + 1.6;
  const reg = boxRegion(ctx, w, len, 0.6);
  if (!reg) return;
  paintRegion(ctx, reg, (f, x, y, fw, fh) => { let c = cp({ sx: x, sy: y, fx: x, fw, face: f }); if (!c) return null; if ((s.fur || s.trim) && y < 3) c = s.trim ? [216, 184, 80] : shade([214, 202, 182], 0.9 + noise(x, y, 4) * 0.2); return c; });
  addPiece(ctx, { name: 'cape', joint: 'chest', kind: 'box', size: [w, len, 0.6], pos: [0, B.chestH + 0.3 - len / 2, B.chestD / 2 + 1.0], reg, hinge: [0, B.chestH + 0.3, B.chestD / 2 + 0.9], sway: 0.9, cape: true });
  // collar over the shoulders
  const creg = boxRegion(ctx, w, 1.2, B.chestD + 1.2);
  if (creg) { paintRegion(ctx, creg, (f, x, y) => (s.fur ? shade([214, 202, 182], 0.85 + noise(x, y, 8) * 0.25) : shade(cp.base, 0.9))); addPiece(ctx, { name: 'collar', joint: 'chest', kind: 'box', size: [w, 1.2, B.chestD + 1.2], pos: [0, B.chestH - 0.2, 0], reg: creg }); }
}

function shoePiece(ctx, inst, s, cp) {
  const B = ctx.B;
  const kind = s.kind || 'shoes', style = s.style || (kind === 'boots' ? 'boot' : 'plain');
  const sandal = kind === 'sandals';
  const h = sandal ? 0.9 : style === 'heel' ? 1.4 : style === 'flat' || style === 'loafer' ? 1.3 : style === 'sneaker' ? (s.high ? 3.2 : 2.2) : 2.0;
  const w = B.shinW + 0.5, d = B.shinD + 1.1;
  const reg = boxRegion(ctx, w, h, d);
  if (!reg) return;
  const sole = style === 'sneaker' ? [238, 236, 230] : style === 'clog' ? [150, 110, 60] : style === 'oxford' || style === 'heel' ? [30, 24, 22] : [52, 40, 30];
  paintRegion(ctx, reg, (f, x, y, fw, fh) => {
    if (f === 'bottom') return shade(sole, 0.8);
    let c = cp({ sx: x + (f === 'back' ? 20 : 0), sy: y, fx: x, fw, face: f });
    if (!c) return null;
    if (sandal) {
      // straps over bare feet
      if (f === 'top') return (y % 3 === 1) ? c : null;
      if (y < fh - 1) return (x % 3 === 0 ? c : null);
      return shade(sole, 0.95);
    }
    if (f !== 'top' && y >= fh - (style === 'sneaker' ? 2 : 1)) return sole;
    if (style === 'sneaker' && f === 'top' && x > 1 && x < fw - 2 && y % 2 === 0 && y < fh * 0.6) return [246, 244, 238];   // laces
    if (style === 'sneaker' && (f === 'right' || f === 'left') && y === Math.floor(fh / 2) && x > 2) return [246, 244, 238];
    if (style === 'oxford' && f === 'top' && (x + y) % 5 === 0) return lighten(c, 0.25);
    if (s.holes && inst.q >= 4 && f === 'front' && noise(x, y, inst.seed) < 0.2) return null;
    if (f === 'top' && y >= fh - 3 && (style === 'flat' || style === 'loafer' || style === 'heel')) return null;     // opening for the foot
    return c;
  });
  for (const side of ['L', 'R']) addPiece(ctx, { name: 'shoe' + side, joint: 'ankle' + side, kind: 'box', size: [w, h, d], pos: [0, h / 2 - 0.25, -(d - B.shinD) / 2], reg });
  if (style === 'heel') {
    const hreg = boxRegion(ctx, 0.8, 1.2, 0.8);
    if (hreg) { paintRegion(ctx, hreg, () => shade(cp.base, 0.85)); for (const side of ['L', 'R']) addPiece(ctx, { name: 'heel' + side, joint: 'ankle' + side, kind: 'box', size: [0.9, 1.2, 0.9], pos: [0, -0.2, B.shinD / 2 - 0.2], reg: hreg }); }
  }
}

function glassesPiece(ctx, inst, s) {
  const kind = s.kind || 'glasses', frame = s.frame || 'round';
  const fc = hexToRgb(inst.col || '#222222');
  const reg = boxRegion(ctx, 8.8, 3, 0.5);
  if (!reg) return;
  const lens = frame === 'shades' ? [22, 22, 30] : kind === 'goggles' ? [120, 160, 130] : null;
  paintRegion(ctx, reg, (f, x, y, fw, fh) => {
    if (f !== 'front' && f !== 'back') return f === 'top' && (x < 3 || x > fw - 4) ? fc : null;
    // two rims (x 1..7 and 10..16 of 18 texels), a bridge in the middle
    const xs = f === 'back' ? fw - 1 - x : x;
    if (kind === 'eyepatch') return xs >= 9 && xs <= 15 && y >= 0 ? [20, 18, 18] : (y === 1 ? [30, 26, 24] : null);
    if (kind === 'monocle') { const inRim = xs >= 10 && xs <= 15; if (!inRim) return null; const edge = xs === 10 || xs === 15 || y === 0 || y === fh - 1; return edge ? [214, 180, 70] : null; }
    const rim = (x0) => {
      const lx = xs - x0;
      if (lx < 0 || lx > 6) return 0;
      const edge = lx === 0 || lx === 6 || y === 0 || y === fh - 1;
      if (frame === 'round' && ((lx === 0 || lx === 6) && (y === 0 || y === fh - 1))) return 0;
      return edge ? 2 : 1;
    };
    const r = Math.max(rim(1), rim(10));
    if (r === 2) return frame === 'wire' ? [196, 176, 110] : fc;
    if (r === 1) return lens || null;
    if (xs >= 7 && xs <= 9 && y === 1) return fc;               // bridge
    if ((xs === 0 || xs === fw - 1) && y === 1) return fc;      // hinges
    return null;
  });
  addPiece(ctx, { name: 'glasses', joint: 'head', kind: 'box', size: [8.8, 3, 0.5], pos: [0, 3.45, -4.65], reg });
  // temples along the sides of the head
  const treg = boxRegion(ctx, 0.3, 0.4, 6);
  if (treg && kind !== 'eyepatch' && kind !== 'monocle') {
    paintRegion(ctx, treg, () => fc);
    for (const sx of [-1, 1]) addPiece(ctx, { name: 'temple', joint: 'head', kind: 'box', size: [0.3, 0.4, 5.4], pos: [sx * 4.45, 3.9, -1.9], reg: treg });
  }
  if (kind === 'eyepatch') {
    const sreg = boxRegion(ctx, 8.6, 0.5, 8.6);
    if (sreg) { paintRegion(ctx, sreg, (f) => (f === 'top' || f === 'bottom' ? null : [26, 22, 22])); addPiece(ctx, { name: 'strap', joint: 'head', kind: 'box', size: [8.7, 0.45, 8.7], pos: [0, 5.2, 0], reg: sreg, rot: [0, 0, -0.35] }); }
  }
}

// ----------------------------------------------------------------------------- hats
function hatPiece(ctx, inst) {
  if (!inst) return;
  const s = shapeOf(inst);
  const st = s.style || 'cap';
  const cp = clothPainter(inst, { spanX: 40, spanY: 12, noHoles: inst.q < 5, straw: st === 'straw' || st === 'boater', fur: st === 'fur', leather: st === 'helmet' });
  const c2 = cp.c2;
  const box = (name, size, pos, paint, extra) => {
    const reg = boxRegion(ctx, size[0], size[1], size[2]);
    if (!reg) return;
    paintRegion(ctx, reg, paint || ((f, x, y, fw, fh) => cp({ sx: x + (f === 'back' ? 30 : f === 'left' ? 15 : 0), sy: y, fx: x, fw, face: f })));
    addPiece(ctx, Object.assign({ name, joint: 'head', kind: 'box', size, pos, reg, hat: true }, extra || {}));
  };
  const ribbon = (y0, y1, col) => (f, x, y, fw, fh) => { const c = cp({ sx: x, sy: y, fx: x, fw, face: f }); if (!c) return null; return (f !== 'top' && f !== 'bottom' && y >= y0 && y < y1) ? col : c; };
  const metal = (f, x, y) => shade([150, 154, 160], 0.85 + noise(x, y, 7) * 0.2 + (y < 2 ? 0.1 : 0));
  switch (st) {
    case 'straw': case 'wide': case 'boater': {
      const brim = st === 'boater' ? 13 : st === 'wide' ? 15 : 14.5;
      const crownH = st === 'boater' ? 2.4 : 3;
      box('brim', [brim, 0.5, brim], [0, 7.2, 0], (f, x, y, fw, fh) => { const c = cp({ sx: x, sy: y, fx: x, fw, face: f }); return c && f === 'bottom' ? shade(c, 0.8) : c; });
      box('crown', [8.8, crownH, 8.8], [0, 7.4 + crownH / 2, 0], ribbon(Math.round(crownH * U) - 2, Math.round(crownH * U), c2));
      break;
    }
    case 'cap': box('crown', [9, 3.4, 9.2], [0, 7.0, 0.1]); box('brim', [8.6, 0.45, 2.6], [0, 5.55, -5.6]); break;
    case 'baseball': box('crown', [9, 3.6, 9], [0, 7.0, 0]); box('visor', [7.2, 0.45, 3.6], [0, 5.45, -6.0], (f, x, y, fw, fh) => cp({ sx: x, sy: y, fx: x, fw, face: f })); break;
    case 'beanie': case 'toque': case 'fur': {
      box('crown', [8.9, 4.4, 8.9], [0, 6.7, 0], (f, x, y, fw, fh) => { const c = cp({ sx: x, sy: y, fx: x, fw, face: f }); if (!c) return null; return (f !== 'top' && f !== 'bottom' && y >= fh - 3) ? shade(c, 0.82) : (st !== 'fur' && x % 2 === 0 ? shade(c, 0.92) : c); });
      if (st === 'toque') box('pom', [2.2, 2.2, 2.2], [0, 9.6, 0], () => [244, 242, 236]);
      if (st === 'beanie' && (ctx.seed % 3 === 0)) box('pom', [2, 2, 2], [0, 9.4, 0], (f, x, y) => shade(c2, 0.9 + noise(x, y, 2) * 0.2));
      break;
    }
    case 'top': box('brim', [11, 0.45, 11], [0, 7.6, 0]); box('crown', [7.6, 6.4, 7.6], [0, 10.9, 0], ribbon(Math.round(6.4 * U) - 3, Math.round(6.4 * U) - 1, c2)); break;
    case 'helmet': box('crown', [9, 4.6, 9], [0, 6.6, 0], metal); box('nose', [1, 2.6, 0.5], [0, 4.4, -4.75], metal); break;
    case 'hardhat': box('crown', [9.2, 3.6, 9.2], [0, 7.4, 0], (f, x, y, fw, fh) => { const c = cp({ sx: x, sy: y, fx: x, fw, face: f }); return c && f === 'top' && x === Math.floor(fw / 2) ? lighten(c, 0.2) : c; }); box('brim', [10.4, 0.45, 11], [0, 5.8, -0.6]); break;
    case 'circlet': box('band', [9.3, 0.7, 9.3], [0, 6.2, 0], (f, x, y, fw) => (f === 'front' && Math.abs(x - fw / 2) < 1.2 ? [140, 40, 180] : shade([222, 184, 70], 0.9 + noise(x, y, 3) * 0.15))); break;
    case 'scarf': {
      box('scarf', [8.9, 6.6, 8.9], [0, 4.9, 0.05], (f, x, y, fw, fh) => (f === 'front' || f === 'bottom' ? null : cp({ sx: x + (f === 'back' ? 20 : 0), sy: y, fx: x, fw, face: f })));
      box('knot', [2.2, 2, 1.4], [0, 2, 4.9]);
      break;
    }
    case 'hood': case 'animal_hood': {
      // a hood framing the face: every side but the front; ears for animal hoods
      box('hood', [9.6, 9.2, 9.6], [0, 4.35, 0.25], (f, x, y, fw, fh) => (f === 'front' || f === 'bottom' ? null : cp({ sx: x + (f === 'back' ? 20 : 0), sy: y, fx: x, fw, face: f })));
      box('hood_rim', [9.6, 1.0, 0.6], [0, 8.45, -4.55]);
      for (const sx of [-1, 1]) box('hood_side' + sx, [0.6, 7.2, 0.6], [sx * 4.5, 4.4, -4.55]);
      const an = s.animal;
      if (st === 'animal_hood' && an) {
        if (an === 'frog') for (const sx of [-1, 1]) box('eye' + sx, [2.4, 2.4, 2.2], [sx * 2.6, 9.9, -2.2], (f, x, y, fw, fh) => (f === 'front' ? ((x >= 1 && x <= 3 && y >= 1 && y <= 3) ? [20, 20, 24] : [246, 246, 240]) : cp({ sx: x, sy: y, fx: x, fw, face: f })));
        else {
          const tall = an === 'bunny' ? 4.5 : 2.2;
          const lining = { fox: [246, 240, 232], bunny: [244, 176, 196], bear: [204, 164, 122] }[an] || c2;
          for (const sx of [-1, 1]) box('ear' + sx, [2, tall, 1], [sx * 3, 9 + tall / 2, 0.6], (f, x, y, fw, fh) => (f === 'front' && x > 0 && x < fw - 1 && y > 0 ? lining : cp({ sx: x, sy: y, fx: x, fw, face: f })));
        }
      }
      break;
    }
    default: box('crown', [9, 3.4, 9], [0, 7.0, 0]); break;
  }
  ctx.info.hat = st;
}
