// Procedural item icons (16x16 pixel art scaled up), isometric block icons and clothing icons.
import { rng, hexToRgb, shade, mix, clamp } from './util.js';
import { textureCanvas } from './textures.js';

const S = 16;
let REG = null, TEX = null;
const cache = new Map();

export function initSprites(reg, tex) { REG = reg; TEX = tex; cache.clear(); }

class Pix {
  constructor() {
    this.c = document.createElement('canvas');
    this.c.width = this.c.height = S;
    this.g = this.c.getContext('2d');
    this.img = this.g.createImageData(S, S);
    this.d = this.img.data;
  }
  px(x, y, col, a = 255) {
    x = Math.round(x); y = Math.round(y);
    if (x < 0 || y < 0 || x >= S || y >= S || !col) return;
    const i = (y * S + x) * 4;
    this.d[i] = col[0]; this.d[i + 1] = col[1]; this.d[i + 2] = col[2]; this.d[i + 3] = a;
  }
  rect(x0, y0, x1, y1, c) { for (let y = y0; y <= y1; y++) for (let x = x0; x <= x1; x++) this.px(x, y, c); }
  line(x0, y0, x1, y1, c, w = 1) {
    const n = Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0), 1);
    for (let i = 0; i <= n; i++) {
      const x = x0 + (x1 - x0) * i / n, y = y0 + (y1 - y0) * i / n;
      this.px(x, y, c);
      if (w > 1) this.px(x + 1, y, c);
    }
  }
  circle(cx, cy, r, c, fill = true) {
    for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
      const d = Math.hypot(x + 0.5 - cx, y + 0.5 - cy);
      if (fill ? d <= r : Math.abs(d - r) < 0.55) this.px(x, y, c);
    }
  }
  ellipse(cx, cy, rx, ry, c) {
    for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) if (((x + 0.5 - cx) / rx) ** 2 + ((y + 0.5 - cy) / ry) ** 2 <= 1) this.px(x, y, c);
  }
  outline(col = [20, 16, 12]) {
    // dark outline around opaque pixels, Minecraft-like readability
    const src = new Uint8ClampedArray(this.d);
    const op = (x, y) => x >= 0 && y >= 0 && x < S && y < S && src[(y * S + x) * 4 + 3] > 0;
    for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
      if (op(x, y)) continue;
      if (op(x + 1, y) || op(x - 1, y) || op(x, y + 1) || op(x, y - 1)) this.px(x, y, col, 190);
    }
  }
  shadeAll() {
    // light from the top-left
    for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) {
      const i = (y * S + x) * 4;
      if (!this.d[i + 3]) continue;
      const f = 1.12 - (x + y) / 30 * 0.3;
      this.d[i] = clamp(this.d[i] * f, 0, 255); this.d[i + 1] = clamp(this.d[i + 1] * f, 0, 255); this.d[i + 2] = clamp(this.d[i + 2] * f, 0, 255);
    }
  }
  done(outline = true) {
    this.shadeAll();
    if (outline) this.outline();
    this.g.putImageData(this.img, 0, 0);
    return this.c;
  }
}

const WOOD = [122, 90, 50], DARKW = [84, 60, 34], STEEL = [200, 204, 210], IRON = [150, 156, 164], GOLD = [232, 196, 72];

function handle(p, col = WOOD, len = 9) {
  for (let i = 0; i < len; i++) p.px(3 + i * 0.75, 14 - i * 0.75, i % 3 === 0 ? shade(col, 0.8) : col);
  p.line(2, 15, 3, 14, shade(col, 0.7));
}

const D = {};
D.stick = (p, a) => { p.line(4, 13, 12, 3, a, 1); p.line(5, 13, 13, 3, shade(a, 0.8)); };
D.rock = (p, a) => { p.ellipse(8, 9, 5.5, 4.5, a); p.px(6, 7, shade(a, 1.3)); p.px(10, 11, shade(a, 0.7)); };
D.pebble = (p, a) => { p.ellipse(8, 10, 3.5, 2.5, a); };
D.shard = (p, a, b) => { p.line(5, 13, 11, 3, a, 2); p.line(7, 13, 12, 5, b || shade(a, 1.3)); p.px(9, 6, [255, 255, 255]); };
D.lump = (p, a, b) => { p.ellipse(8, 9, 5, 4, a); if (b) { p.px(6, 8, b); p.px(9, 10, b); p.px(10, 7, b); } };
D.ore = (p, a, b) => { p.ellipse(8, 9, 5.5, 4.5, [110, 110, 114]); for (const [x, y] of [[6, 8], [9, 7], [10, 10], [7, 11]]) { p.px(x, y, a); p.px(x + 1, y, shade(a, 0.8)); } };
D.ingot = (p, a) => { for (let y = 7; y < 12; y++) p.rect(3 + (11 - y) * 0.5, y, 13 - (11 - y) * 0.5, y, y === 7 ? shade(a, 1.25) : a); p.rect(3, 12, 13, 12, shade(a, 0.7)); };
D.nugget = (p, a) => { p.ellipse(7, 9, 2.5, 2, a); p.ellipse(10, 11, 2, 1.6, shade(a, 0.9)); p.px(6, 8, [255, 255, 240]); };
D.gem = (p, a) => { for (let y = 4; y < 13; y++) { const w = y < 8 ? (y - 3) : (13 - y); p.rect(8 - w, y, 7 + w, y, y < 8 ? shade(a, 1.2) : a); } p.px(6, 6, [255, 255, 255]); };
D.dust = (p, a) => { p.ellipse(8, 11, 5, 2.5, a); for (let k = 0; k < 6; k++) p.px(5 + k, 8 + (k % 2), shade(a, 1.2)); };
D.sheet = (p, a, b) => { p.rect(4, 2, 12, 14, a); for (let y = 4; y < 13; y += 2) p.line(5, y, 11, y, b || [70, 70, 70]); };
D.bolt = (p, a, b) => { p.rect(3, 5, 13, 11, a); p.rect(3, 5, 4, 11, shade(a, 0.7)); for (let x = 5; x < 13; x += 2) p.line(x, 5, x, 11, shade(a, 0.9)); if (b) p.rect(8, 5, 9, 11, b); };
// a steel collar with its ring, and a few links of chain trailing away
D.collar = (p, a, b) => {
  p.circle(6.5, 6.5, 4.6, a, false); p.circle(6.5, 6.5, 3.6, shade(a, 0.75), false);
  p.px(6, 2, [235, 238, 245]); p.px(4, 3, [235, 238, 245]);
  p.rect(6, 10, 7, 12, b || shade(a, 0.6));
  for (let k = 0; k < 3; k++) { const x = 8 + k * 2, y = 12 + (k % 2); p.px(x, y, a); p.px(x + 1, y, shade(a, 0.7)); p.px(x, y + 1, shade(a, 0.8)); }
};
D.rope = (p, a) => { p.circle(8, 8, 5, a, false); p.circle(8, 8, 3.5, shade(a, 0.8), false); p.line(11, 11, 14, 14, a); };
D.spool = (p, a, b) => { p.rect(5, 3, 11, 4, WOOD); p.rect(5, 12, 11, 13, WOOD); p.rect(6, 5, 10, 11, a); };
D.fiber = (p, a) => { for (let k = 0; k < 4; k++) p.line(4 + k * 2, 13, 6 + k * 2, 3, shade(a, 0.85 + k * 0.08)); };
D.hide = (p, a) => { p.ellipse(8, 8, 6, 5, a); p.px(2, 3, a); p.px(13, 3, a); p.px(2, 13, a); p.px(13, 13, a); p.ellipse(8, 8, 3, 2, shade(a, 1.1)); };
D.bone = (p, a) => { p.line(4, 12, 12, 4, a, 2); p.circle(4, 12, 1.6, a); p.circle(12, 4, 1.6, a); };
D.feather = (p, a, b) => { p.line(4, 14, 12, 2, b || [240, 240, 240]); for (let k = 0; k < 8; k++) p.line(5 + k, 12 - k * 1.3, 8 + k, 13 - k * 1.3, a); };
D.coil = (p, a) => { for (let k = 0; k < 4; k++) p.ellipse(8, 4 + k * 3, 4, 1.3, k % 2 ? a : shade(a, 0.8)); };
D.spring = D.coil;
D.pipe = (p, a) => { p.rect(3, 6, 13, 10, a); p.rect(3, 6, 13, 6, shade(a, 1.3)); p.rect(2, 5, 3, 11, shade(a, 0.8)); p.rect(13, 5, 14, 11, shade(a, 0.8)); };
D.gear = (p, a) => { p.circle(8, 8, 5, a); p.circle(8, 8, 1.8, null); for (let k = 0; k < 8; k++) { const an = k * Math.PI / 4; p.rect(Math.round(8 + Math.cos(an) * 6) - 1, Math.round(8 + Math.sin(an) * 6) - 1, Math.round(8 + Math.cos(an) * 6), Math.round(8 + Math.sin(an) * 6), a); } p.circle(8, 8, 1.6, [30, 30, 30]); };
D.lens = (p, a, b) => { p.circle(8, 8, 5, a); p.circle(8, 8, 5, b || [60, 90, 110], false); p.px(6, 6, [255, 255, 255]); };
D.rod = (p, a, b) => { p.line(3, 14, 13, 2, a); p.line(13, 2, 13, 10, b || [230, 230, 230]); p.px(13, 11, [160, 160, 160]); };
D.nails = (p, a) => { for (const x of [5, 8, 11]) { p.line(x, 4, x, 12, a); p.rect(x - 1, 4, x + 1, 4, shade(a, 1.2)); } };
D.scrap = (p, a, b) => { p.rect(4, 7, 9, 12, a); p.line(9, 5, 13, 10, b || [150, 90, 50], 2); p.px(6, 9, [60, 60, 60]); };
D.comb = (p, a) => { p.rect(3, 5, 13, 7, a); for (let x = 3; x < 14; x += 2) p.line(x, 8, x, 11, a); };
D.candle = (p, a) => { p.rect(6, 6, 9, 14, a || [240, 232, 208]); p.px(7, 4, [255, 192, 64]); p.px(8, 5, [255, 144, 32]); };
D.letter = (p, a, b) => { p.rect(2, 4, 13, 12, a); p.line(2, 4, 8, 9, shade(a, 0.75)); p.line(13, 4, 8, 9, shade(a, 0.75)); p.circle(8, 9, 1.5, b || [160, 30, 30]); };
D.pot = (p, a) => { p.ellipse(8, 10, 5, 4, a); p.rect(5, 4, 11, 6, shade(a, 0.9)); p.rect(4, 4, 12, 4, shade(a, 1.2)); };
D.jug = (p, a, b) => { p.ellipse(8, 10, 4.5, 4, a); p.rect(6, 3, 10, 6, a); p.circle(12, 9, 2, a, false); if (b) p.rect(6, 3, 10, 3, b); };
D.jug_drink = (p, a, b) => { D.jug(p, a); p.rect(6, 3, 10, 4, b || [200, 160, 60]); };
D.plate = (p, a) => { p.ellipse(8, 10, 6.5, 3, a); p.ellipse(8, 10, 4.5, 2, shade(a, 0.9)); };
D.bowl = (p, a, b) => { p.ellipse(8, 9, 6, 2, b || [160, 100, 50]); for (let y = 9; y < 14; y++) p.rect(2 + (y - 9), y, 13 - (y - 9), y, a); };
D.mug = (p, a, b) => { p.rect(4, 5, 10, 13, a); p.circle(12, 9, 2.2, a, false); p.rect(4, 4, 10, 6, b || [240, 236, 220]); };
D.cup = (p, a, b) => { p.rect(5, 7, 11, 13, a); p.circle(12, 10, 1.6, a, false); p.rect(5, 7, 11, 8, b || [90, 50, 30]); };
D.goblet = (p, a, b) => { p.ellipse(8, 6, 4, 3, a); p.rect(7, 8, 8, 12, a); p.rect(5, 13, 10, 13, a); if (b) p.ellipse(8, 5, 3, 1.2, b); };
D.goblet_full = (p, a, b) => { D.goblet(p, a, b || [120, 30, 60]); };
D.bottle = (p, a, b) => { p.rect(5, 6, 10, 14, a); p.rect(7, 2, 8, 5, a); p.rect(7, 1, 8, 1, [140, 100, 60]); if (b) p.rect(5, 9, 10, 14, b); p.px(6, 7, [255, 255, 255]); };
D.flask = (p, a, b) => { p.ellipse(8, 11, 4.5, 3.5, a); p.rect(7, 3, 8, 7, a); if (b) p.ellipse(8, 12, 3.5, 2, b); p.rect(7, 2, 8, 2, [120, 80, 40]); };
D.vial = (p, a, b) => { p.rect(7, 3, 9, 13, [210, 225, 235]); p.rect(7, 7, 9, 13, a); p.rect(6, 2, 10, 2, [140, 100, 60]); };
D.potion = (p, a, b) => { p.circle(8, 10, 4.5, [200, 220, 235]); p.circle(8, 10.5, 3.6, a); p.rect(7, 3, 8, 6, [200, 220, 235]); p.rect(6, 2, 9, 2, b || [130, 90, 50]); p.px(6, 8, [255, 255, 255]); };
D.can = (p, a, b) => { p.rect(5, 4, 11, 13, a); p.rect(5, 4, 11, 4, [200, 200, 200]); p.rect(5, 7, 11, 10, b || [230, 230, 230]); };
D.jar = (p, a, b) => { p.rect(5, 5, 11, 13, [200, 220, 230]); p.rect(5, 7, 11, 13, a); p.rect(5, 3, 11, 4, b || [120, 80, 40]); };
D.box = (p, a, b) => { p.rect(3, 5, 13, 13, a); p.rect(3, 5, 13, 6, shade(a, 1.25)); if (b) p.rect(7, 5, 9, 13, b); };
D.sack = (p, a, b) => { p.ellipse(8, 10, 5.5, 4.5, a); p.rect(7, 3, 9, 6, shade(a, 0.85)); p.line(6, 5, 10, 5, b || [90, 60, 30]); };
D.pouch = (p, a, b) => { p.ellipse(8, 10, 4.5, 4, a); p.rect(7, 4, 9, 6, shade(a, 0.8)); p.px(8, 10, b || GOLD); };
D.bucket = (p, a, b) => { for (let y = 5; y < 14; y++) p.rect(3 + (y - 5) * 0.3, y, 12 - (y - 5) * 0.3, y, a); p.circle(8, 6, 5, shade(a, 0.7), false); if (b) p.rect(4, 5, 12, 6, b); };
D.bandage = (p, a, b) => { p.rect(3, 6, 13, 10, a); p.rect(7, 6, 9, 10, b || [190, 30, 30]); p.rect(6, 7, 10, 9, b || [190, 30, 30]); };
D.scroll = (p, a, b) => { p.rect(4, 3, 11, 13, a); p.rect(3, 2, 12, 3, shade(a, 0.8)); p.rect(3, 13, 12, 14, shade(a, 0.8)); if (b) for (let y = 5; y < 12; y += 2) p.line(5, y, 10, y, b); };
D.book = (p, a, b) => { p.rect(3, 2, 12, 14, a); p.rect(12, 3, 13, 14, b || [230, 220, 200]); p.rect(3, 2, 4, 14, shade(a, 0.7)); p.rect(6, 5, 10, 6, GOLD); };
D.key = (p, a) => { p.circle(5, 6, 2.5, a, false); p.line(7, 7, 13, 13, a); p.px(12, 14, a); p.px(10, 12, a); p.px(11, 13, a); };
D.compass = (p, a, b) => { p.circle(8, 8, 6, a); p.circle(8, 8, 4.5, [240, 236, 220]); p.line(8, 4, 8, 8, b || [220, 40, 40]); p.line(8, 8, 8, 12, [60, 60, 70]); };
D.watch = (p, a, b) => { p.circle(8, 9, 5, a); p.circle(8, 9, 3.8, b || [245, 245, 240]); p.line(8, 9, 8, 6, [30, 30, 30]); p.line(8, 9, 10, 9, [30, 30, 30]); p.rect(7, 2, 8, 3, a); };
D.spyglass = (p, a, b) => { p.line(3, 13, 12, 4, a, 2); p.line(2, 14, 4, 12, shade(a, 0.7), 2); p.px(12, 3, b || [190, 230, 250]); };
D.ring = (p, a, b) => { p.circle(8, 10, 4, a, false); p.circle(8, 10, 3, a, false); p.ellipse(8, 5, 2, 1.6, b || [120, 200, 255]); };
D.necklace = (p, a, b) => { for (let k = 0; k < 14; k++) { const an = Math.PI * (0.1 + k / 16); p.px(8 + Math.cos(an) * 6, 3 + Math.sin(an) * 8, a); } p.ellipse(8, 12, 2, 2, b || [200, 30, 60]); };
D.dice = (p, a) => { p.rect(3, 5, 9, 11, a || [240, 240, 240]); p.rect(8, 3, 13, 9, shade(a || [240, 240, 240], 0.9)); for (const [x, y] of [[5, 7], [7, 9], [10, 5], [11, 7]]) p.px(x, y, [20, 20, 20]); };
D.cards = (p, a, b) => { p.rect(3, 4, 10, 13, a || [240, 240, 240]); p.rect(6, 2, 13, 11, [250, 250, 250]); p.px(9, 6, b || [200, 30, 30]); p.px(10, 7, b || [200, 30, 30]); p.px(8, 7, b || [200, 30, 30]); };
D.lute = (p, a, b) => { p.ellipse(6, 10, 4, 4, a); p.line(8, 8, 13, 2, b || DARKW, 2); p.circle(6, 10, 1.3, [30, 20, 10]); };
D.fiddle = (p, a, b) => { p.ellipse(7, 11, 3.5, 3, a); p.ellipse(7, 7, 2.5, 2, a); p.line(8, 5, 12, 1, b || DARKW); p.line(3, 14, 13, 8, [220, 220, 220]); };
D.flute = (p, a) => { p.line(2, 13, 13, 2, a, 2); for (let k = 0; k < 4; k++) p.px(5 + k * 2, 10 - k * 2, [40, 30, 20]); };
D.drum = (p, a, b) => { p.rect(3, 6, 13, 13, a); p.ellipse(8, 6, 5.5, 2, b || [240, 225, 190]); p.line(3, 7, 13, 12, shade(a, 0.7)); };
D.doll = (p, a, b) => { p.circle(8, 4, 2.5, [240, 210, 180]); p.rect(6, 7, 10, 12, a); p.rect(6, 13, 7, 14, [240, 210, 180]); p.rect(9, 13, 10, 14, [240, 210, 180]); p.rect(6, 2, 10, 3, b || [120, 70, 30]); };
D.toy_horse = (p, a) => { p.rect(4, 6, 11, 9, a); p.rect(10, 3, 12, 7, a); p.rect(4, 10, 5, 13, a); p.rect(10, 10, 11, 13, a); p.px(3, 6, a); };
D.perfume = (p, a, b) => { p.rect(5, 6, 11, 13, a); p.rect(7, 3, 9, 5, b || GOLD); p.px(6, 7, [255, 255, 255]); };
D.phone = (p, a, b) => { p.rect(5, 2, 11, 14, a || [30, 30, 34]); p.rect(6, 4, 10, 11, b || [80, 160, 220]); };
D.briefcase = (p, a, b) => { p.rect(2, 6, 13, 13, a); p.rect(6, 3, 9, 5, shade(a, 0.7)); p.rect(7, 8, 8, 9, b || GOLD); };
D.saddle = (p, a, b) => { p.ellipse(8, 9, 6, 3.5, a); p.rect(4, 5, 6, 8, shade(a, 0.8)); p.rect(4, 11, 5, 14, b || GOLD); };
D.worm = (p, a) => { for (let k = 0; k < 9; k++) p.px(3 + k, 9 + Math.round(Math.sin(k * 0.9) * 2), a); };
D.lantern = (p, a, b) => { p.rect(5, 4, 10, 13, a); p.rect(6, 5, 9, 12, b || [255, 210, 100]); p.rect(7, 2, 8, 3, a); };
D.torch = (p, a, b) => { p.line(5, 14, 10, 5, a, 2); p.rect(9, 2, 11, 4, b || [255, 180, 40]); p.px(10, 1, [255, 240, 160]); };
D.pick = (p, a) => { p.line(3, 13, 12, 4, a); p.line(12, 4, 13, 6, a); p.rect(2, 12, 4, 14, [90, 60, 30]); };
D.bar = (p, a, b) => { p.rect(3, 6, 13, 11, a); p.rect(3, 6, 13, 6, shade(a, 1.25)); if (b) p.rect(5, 8, 11, 9, b); };
D.ball = (p, a, b) => { p.circle(8, 9, 5, a); if (b) p.line(3, 9, 13, 9, b); };
D.egg = (p, a) => { p.ellipse(8, 9, 3.8, 5, a || [240, 230, 210]); p.px(7, 6, [255, 255, 255]); };
D.bread = (p, a) => { p.ellipse(8, 9, 6.5, 4, a); p.line(5, 7, 6, 10, shade(a, 0.75)); p.line(8, 6, 9, 10, shade(a, 0.75)); p.line(11, 7, 12, 10, shade(a, 0.75)); };
D.bun = (p, a) => { p.ellipse(8, 9, 5, 4, a); p.px(7, 7, [250, 245, 230]); p.px(9, 8, [250, 245, 230]); };
D.cake = (p, a, b) => { p.rect(3, 7, 13, 13, a); p.rect(3, 6, 13, 7, b || [250, 245, 240]); p.px(5, 5, [200, 30, 30]); p.px(8, 5, [200, 30, 30]); p.px(11, 5, [200, 30, 30]); };
D.pie = (p, a, b) => { p.ellipse(8, 10, 6.5, 3.5, a); p.ellipse(8, 9, 5, 2.4, b || shade(a, 1.15)); };
D.cheese_wedge = (p, a) => { for (let y = 6; y < 13; y++) p.rect(3, y, 3 + (y - 5) * 1.4, y, a); p.px(5, 10, shade(a, 0.8)); p.px(7, 11, shade(a, 0.8)); };
D.cheese = (p, a, b) => { p.ellipse(8, 10, 6, 3.5, b || shade(a, 0.9)); p.ellipse(8, 8.5, 6, 3, a); };
D.apple = (p, a, b) => { p.circle(8, 9, 4.8, a); p.line(8, 3, 8, 5, DARKW); p.px(9, 3, b || [60, 140, 40]); p.px(10, 3, b || [60, 140, 40]); p.px(6, 7, [255, 255, 255]); };
D.pear = (p, a) => { p.circle(8, 11, 4, a); p.circle(8, 6.5, 2.6, a); p.line(8, 2, 8, 4, DARKW); };
D.slice = (p, a, b) => { for (let y = 5; y < 13; y++) p.rect(8 - (y - 5) * 0.8, y, 8 + (y - 5) * 0.8, y, a); p.rect(2, 12, 14, 13, b || [80, 140, 50]); };
D.carrot = (p, a, b) => { p.line(4, 13, 11, 6, a, 2); p.line(11, 6, 14, 3, b || [70, 150, 50]); p.line(12, 6, 14, 5, b || [70, 150, 50]); };
D.tomato = (p, a) => { p.circle(8, 9, 4.8, a); p.rect(7, 4, 9, 5, [60, 140, 40]); };
D.potato = (p, a) => { p.ellipse(8, 9, 5.5, 4, a); p.px(6, 8, shade(a, 0.7)); p.px(10, 10, shade(a, 0.7)); };
D.veg = (p, a, b) => { p.circle(8, 10, 4.5, a); p.line(8, 5, 6, 2, b || [70, 150, 50]); p.line(8, 5, 10, 2, b || [70, 150, 50]); };
D.berries = (p, a) => { for (const [x, y] of [[6, 8], [9, 7], [8, 10], [11, 10], [5, 11]]) p.circle(x, y, 1.7, a); p.line(8, 4, 8, 7, [60, 120, 40]); };
D.mushroom = (p, a, b) => { p.rect(7, 9, 8, 14, b || [235, 225, 205]); p.ellipse(8, 8, 5, 3, a); };
D.meat = (p, a, b) => { p.ellipse(8, 8, 5.5, 4.5, a); p.ellipse(8, 8, 3, 2.2, b || shade(a, 1.25)); p.line(11, 11, 14, 14, [240, 235, 220], 2); };
D.fish = (p, a, b) => { p.ellipse(7, 8, 5, 2.8, a); p.line(12, 8, 14, 5, a); p.line(12, 8, 14, 11, a); p.px(4, 7, [20, 20, 20]); if (b) p.line(4, 9, 10, 9, b); };
D.beans = (p, a) => { for (const [x, y] of [[5, 8], [8, 7], [10, 10], [6, 11], [9, 12]]) p.ellipse(x, y, 1.8, 1.2, a); };
D.hops = (p, a) => { p.ellipse(8, 9, 3.5, 5, a); for (let y = 5; y < 14; y += 2) p.line(5, y, 11, y, shade(a, 0.8)); };
D.wheat = (p, a) => { for (let k = 0; k < 3; k++) { p.line(5 + k * 2, 14, 7 + k * 2, 5, [160, 140, 60]); p.ellipse(7 + k * 2, 4, 1.2, 2.5, a); } };
D.seeds = (p, a) => { for (const [x, y] of [[5, 7], [8, 6], [11, 8], [6, 10], [9, 11], [12, 12], [4, 12]]) { p.px(x, y, a); p.px(x + 1, y, shade(a, 0.8)); } };
D.sapling = (p, a, b) => { p.line(8, 14, 8, 7, b || DARKW); p.ellipse(8, 6, 4, 3, a); p.ellipse(6, 8, 2, 1.5, a); };
D.leaf = (p, a) => { p.ellipse(8, 8, 3.5, 6, a); p.line(8, 3, 8, 14, shade(a, 0.7)); };
D.flower = (p, a, b) => { p.line(8, 14, 8, 8, [60, 130, 40]); p.px(7, 11, [70, 150, 50]); for (const [x, y] of [[8, 4], [6, 6], [10, 6], [7, 8], [9, 8], [8, 5], [7, 5], [9, 5]]) p.px(x, y, a); p.px(8, 6, b || [250, 220, 90]); };
D.bouquet = (p, a, b) => { p.line(8, 14, 6, 8, [60, 130, 40]); p.line(8, 14, 10, 8, [60, 130, 40]); for (const [x, y, c] of [[5, 6, a], [8, 5, b || [250, 240, 240]], [11, 6, a], [7, 8, b || [240, 200, 60]], [10, 8, a]]) p.circle(x, y, 1.6, c); p.rect(6, 11, 10, 12, [200, 60, 80]); };
D.wreath = (p, a, b) => { p.circle(8, 8, 5.5, [50, 120, 40], false); p.circle(8, 8, 4.5, [60, 140, 50], false); for (let k = 0; k < 5; k++) { const an = k * 1.25; p.px(8 + Math.cos(an) * 5, 8 + Math.sin(an) * 5, a); } };
// tools
const head = {
  pickaxe: (p, m) => { p.line(4, 5, 8, 2, m, 1); p.line(8, 2, 12, 5, m, 1); p.line(5, 4, 11, 4, m); },
  axe: (p, m) => { p.rect(9, 2, 12, 7, m); p.rect(12, 3, 13, 6, shade(m, 1.2)); },
  shovel: (p, m) => { p.ellipse(11, 4, 2.5, 3, m); },
  hoe: (p, m) => { p.rect(9, 2, 13, 3, m); p.rect(12, 3, 13, 5, m); },
  knife: (p, m) => { p.line(7, 9, 13, 3, m, 2); p.px(13, 2, shade(m, 1.3)); },
  hammer: (p, m) => { p.rect(8, 2, 13, 5, m); },
  saw: (p, m) => { for (let k = 0; k < 7; k++) { p.rect(6 + k, 7 - k, 8 + k, 8 - k, m); if (k % 2) p.px(7 + k, 9 - k, shade(m, 0.7)); } },
  sickle: (p, m) => { p.circle(10, 6, 4, m, false); p.circle(10, 6, 3.4, m, false); },
  shears: (p, m) => { p.line(4, 13, 12, 3, m, 1); p.line(4, 3, 12, 13, m, 1); p.circle(5, 12, 1.5, [180, 40, 40], false); p.circle(5, 4, 1.5, [180, 40, 40], false); },
};
for (const k of Object.keys(head)) {
  D[k] = (p, a, b) => { if (k !== 'shears') handle(p, b ? hexOr(b, WOOD) : WOOD, k === 'knife' ? 6 : 9); head[k](p, a); };
}
function hexOr(c, d) { return Array.isArray(c) ? c : d; }
// weapons
D.sword = (p, a, b) => { p.line(4, 12, 13, 3, a, 2); p.px(13, 2, shade(a, 1.3)); p.line(3, 10, 6, 13, GOLD); p.line(2, 14, 4, 12, b || DARKW, 1); };
D.dagger = (p, a, b) => { p.line(6, 10, 12, 4, a, 2); p.line(4, 9, 7, 12, [90, 90, 90]); p.line(2, 14, 5, 11, b || DARKW, 1); };
D.club = (p, a) => { p.line(3, 13, 10, 6, a, 2); p.circle(11, 5, 2.6, a); };
D.knuckles = (p, a) => { for (let k = 0; k < 4; k++) p.circle(4 + k * 2.6, 7, 1.4, a, false); p.rect(3, 9, 13, 11, a); };
D.spear = (p, a, b) => { p.line(2, 14, 11, 5, b || WOOD); p.line(11, 5, 14, 2, a, 2); };
D.mace = (p, a, b) => { p.line(3, 13, 9, 7, b || DARKW, 2); p.circle(11, 5, 3, a); for (const [x, y] of [[11, 1], [15, 5], [7, 5], [11, 9]]) p.px(x, y, shade(a, 1.2)); };
D.crowbar = (p, a) => { p.line(4, 13, 11, 3, a, 2); p.line(11, 3, 13, 4, a); p.line(4, 13, 3, 11, a); };
D.bow = (p, a, b) => { for (let k = 0; k <= 12; k++) { const t = k / 12; p.px(3 + t * 10 + Math.sin(t * Math.PI) * 2, 13 - t * 10 + Math.sin(t * Math.PI) * 2, a); } p.line(3, 13, 13, 3, b || [230, 230, 230]); };
D.crossbow = (p, a, b) => { p.line(3, 13, 12, 4, a, 2); p.line(6, 4, 13, 11, b || [130, 130, 130], 1); p.line(6, 4, 9, 8, [220, 220, 220]); };
D.pistol = (p, a, b) => { p.rect(3, 5, 12, 7, b || [130, 130, 130]); p.rect(3, 8, 6, 13, a); p.px(7, 8, [40, 40, 40]); };
D.revolver = (p, a, b) => { p.rect(2, 5, 12, 6, b || [150, 150, 160]); p.circle(7, 8, 2.2, b || [150, 150, 160]); p.rect(3, 8, 5, 13, a); };
D.rifle = (p, a, b) => { p.line(1, 11, 14, 4, b || [110, 110, 120], 1); p.rect(1, 10, 6, 13, a); p.px(9, 8, [40, 40, 40]); };
D.shotgun = (p, a, b) => { p.line(1, 11, 14, 5, b || [90, 90, 100], 2); p.rect(1, 10, 5, 13, a); };
D.arrow = (p, a, b) => { p.line(3, 13, 12, 4, a); p.rect(12, 2, 13, 4, [180, 180, 190]); p.line(2, 12, 4, 14, b || [230, 230, 230]); p.line(3, 11, 5, 13, b || [230, 230, 230]); };
D.ammo = (p, a, b) => { for (const x of [4, 7, 10]) { p.rect(x, 6, x + 1, 13, a); p.rect(x, 4, x + 1, 5, b || [120, 120, 130]); } };
D.shield = (p, a, b) => { for (let y = 2; y < 15; y++) { const w = y < 9 ? 6 : 6 - (y - 9); p.rect(8 - w, y, 7 + w, y, a); } p.rect(7, 3, 8, 12, b || GOLD); };
D.cheese_wheel = D.cheese;

export function itemIcon(inst) {
  if (!inst) return null;
  const k = inst.k;
  if (k.startsWith('cloth:')) return clothIcon(inst);
  const d = REG && REG.items[k];
  const key = 'i:' + k + ':' + (inst.col || '') + ':' + (inst.hue ?? '');
  if (cache.has(key)) return cache.get(key);
  let canvas;
  if (!d) canvas = drawSprite({ t: 'lump', c: ['#ff00ff'] });
  else if (d.sprite && d.sprite.t === 'block') canvas = blockIcon(d.sprite.b);
  else {
    const sp = d.sprite || { t: 'lump', c: ['#888888'] };
    if (k === 'flower_item' && (inst.col || inst.hue !== undefined)) {
      const c = inst.col || hsvHex((inst.hue % 64) / 64);
      canvas = drawSprite({ t: 'flower', c: [c] });
    } else canvas = drawSprite(sp);
  }
  const url = canvas.toDataURL();
  cache.set(key, url);
  return url;
}

function hsvHex(h) {
  const i = Math.floor(h * 6), f = h * 6 - i, v = 0.95, s = 0.75, p = v * (1 - s), q = v * (1 - f * s), t = v * (1 - (1 - f) * s);
  const m = [[v, t, p], [q, v, p], [p, v, t], [p, q, v], [t, p, v], [v, p, q]][((i % 6) + 6) % 6];
  return '#' + m.map((x) => Math.round(x * 255).toString(16).padStart(2, '0')).join('');
}

export function drawSprite(sp) {
  const p = new Pix();
  const cols = (sp.c || []).map((c) => hexToRgb(c));
  const fn = D[sp.t] || D.lump;
  try { fn(p, cols[0] || [136, 136, 136], cols[1], cols[2]); } catch (e) { D.lump(p, cols[0] || [136, 136, 136]); }
  return p.done();
}

// isometric cube from the block's own textures (64 px: each 32 px face is drawn 1:1, no pixels dropped)
export function blockIcon(bid) {
  const b = REG.blocks[bid];
  const c = document.createElement('canvas');
  c.width = c.height = 64;
  const g = c.getContext('2d');
  g.imageSmoothingEnabled = false;
  if (!b || !TEX) return c;
  const t = b.tex || {};
  const L = (n) => (TEX.index.has(n) ? TEX.index.get(n) : 0);
  const flat = ['cross', 'crop', 'torch', 'lantern', 'candle', 'ladder', 'potted', 'chain', 'sign', 'painting', 'banner', 'vine', 'lily', 'pane',
    'door', 'brazier', 'hanging', 'cup', 'campfire', 'scaffold'];
  if (flat.includes(b.shape)) {
    if (b.shape === 'door') {
      g.drawImage(textureCanvas(TEX, L(t.top || t.all)), 16, 0, 32, 32);
      g.drawImage(textureCanvas(TEX, L(t.all)), 16, 32, 32, 32);
    } else if (b.shape === 'campfire') {
      g.drawImage(textureCanvas(TEX, L(t.top)), 0, 0, 64, 64);
    } else {
      g.drawImage(textureCanvas(TEX, L(t.all || t.side || t.top)), 0, 0, 64, 64);
    }
    return c;
  }
  const top = textureCanvas(TEX, L(t.top || t.all || t.side));
  // (the Display Stand's plate: its 'front' slot is the glowing emitter pattern of its studs, never a face of its own)
  const left = textureCanvas(TEX, L((b.shape === 'plate' ? null : t.front) || t.side || t.all || t.top));
  const right = textureCanvas(TEX, L(t.side || t.all || t.top));
  const hgt = b.shape === 'slab' ? 0.5 : b.shape === 'carpet' || b.shape === 'layer' ? 0.15 : b.shape === 'plate' ? 0.2 : 1;
  // top face
  g.setTransform(1, 0.5, -1, 0.5, 32, 4 + (1 - hgt) * 28);
  g.drawImage(top, 0, 0, 32, 32);
  // left face
  g.setTransform(1, 0.5, 0, 1 * hgt, 0, 20 + (1 - hgt) * 28);
  g.drawImage(left, 0, 0, 32, 32);
  g.fillStyle = 'rgba(0,0,0,0.25)'; g.fillRect(0, 0, 32, 32);
  // right face
  g.setTransform(1, -0.5, 0, 1 * hgt, 32, 36 + (1 - hgt) * 28);
  g.drawImage(right, 0, 0, 32, 32);
  g.fillStyle = 'rgba(0,0,0,0.42)'; g.fillRect(0, 0, 32, 32);
  g.setTransform(1, 0, 0, 1, 0, 0);
  return c;
}

// --------------------------------------------------------------------------- clothing
export function clothIcon(inst) {
  const key = 'c:' + inst.k + ':' + inst.col + ':' + inst.col2 + ':' + inst.q + ':' + inst.pat;
  if (cache.has(key)) return cache.get(key);
  const tmpl = REG && REG.clothes[inst.k.split(':')[1]];
  const icon = tmpl ? tmpl.icon : 'shirt';
  const shape = (tmpl && tmpl.shape) || {};
  const p = new Pix();
  const a = hexToRgb(inst.col || '#777777'), b = hexToRgb(inst.col2 || '#333333');
  const r = rng(inst.seed || 1);
  switch (icon) {
    case 'shirt': case 'undershirt': case 'armor': {
      const long = shape.sleeve === 'long', none = shape.sleeve === 'none' || icon === 'undershirt' && shape.kind !== 'tee';
      p.rect(4, 3, 11, 14, a);
      if (!none) { p.rect(1, 3, 3, long ? 12 : 7, a); p.rect(12, 3, 14, long ? 12 : 7, a); }
      if (shape.kind === 'dress' || shape.kind === 'robe') { for (let y = 10; y < 16; y++) p.rect(4 - (y - 10) * 0.5, y, 11 + (y - 10) * 0.5, y, a); }
      p.rect(6, 3, 9, 4, shade(a, 0.6));
      if (shape.neck === 'collar') { p.px(5, 3, [240, 240, 240]); p.px(10, 3, [240, 240, 240]); }
      if (shape.buttons) for (let y = 5; y < 13; y += 2) p.px(8, y, b);
      if (shape.kind === 'mail' || icon === 'armor') for (let y = 4; y < 14; y += 2) for (let x = 4; x < 12; x += 2) p.px(x, y, shade(a, 1.3));
      if (shape.kind === 'bra' || shape.kind === 'sportsbra') { p.d.fill(0); p.ellipse(5.5, 8, 3, 2.5, a); p.ellipse(10.5, 8, 3, 2.5, a); p.line(2, 8, 14, 8, b); p.line(4, 4, 5, 6, b); p.line(12, 4, 11, 6, b); }
      break;
    }
    case 'pants': {
      if (shape.kind === 'skirt') { for (let y = 3; y < (shape.length === 'mini' ? 9 : shape.length === 'knee' ? 12 : 15); y++) p.rect(5 - (y - 3) * 0.4, y, 10 + (y - 3) * 0.4, y, a); }
      else {
        const len = shape.length === 'short' || shape.length === 'hot' ? 8 : shape.length === 'knee' || shape.length === 'capri' ? 11 : 15;
        p.rect(4, 2, 11, 5, a); p.rect(4, 5, 7, len, a); p.rect(8, 5, 11, len, a);
        if (shape.kind === 'overalls') { p.rect(5, 0, 10, 2, a); }
      }
      p.rect(4, 2, 11, 2, shade(a, 0.7));
      break;
    }
    case 'underwear': { p.rect(4, 5, 11, 7, a); p.rect(5, 8, 10, 9, a); p.rect(6, 10, 9, 10, a); if (shape.kind === 'boxers') p.rect(4, 8, 11, 10, a); break; }
    case 'jacket': {
      const len = shape.length === 'knee' || shape.length === 'shin' ? 15 : 12;
      p.rect(3, 2, 12, len, a); p.rect(0, 3, 2, 12, a); p.rect(13, 3, 15, 12, a); p.line(7, 2, 7, len, shade(a, 0.6)); p.line(8, 2, 8, len, shade(a, 0.6));
      if (shape.lapels) { p.line(5, 2, 7, 6, shade(a, 0.75)); p.line(10, 2, 8, 6, shade(a, 0.75)); }
      if (shape.kind === 'apron') { p.d.fill(0); p.rect(4, 4, 11, 14, a); p.line(4, 4, 6, 1, b); p.line(11, 4, 9, 1, b); }
      if (shape.kind === 'apron' && shape.waist) { p.d.fill(0); p.rect(1, 4, 14, 5, shade(a, 0.7)); p.rect(4, 6, 11, 15, a); if (shape.crest) p.circle(8, 10, 2.2, [238, 234, 222], false); }
      if (shape.kind === 'sash') { p.d.fill(0); p.line(3, 1, 13, 14, a, 2); p.line(4, 1, 14, 14, shade(a, 0.8)); p.rect(11, 11, 12, 12, [62, 150, 112]); }
      break;
    }
    case 'shoes': {
      if (shape.style === 'geta' || shape.style === 'zori') {
        // a sole seen from the side (geta on two teeth) with the thong over it
        p.rect(2, 10, 13, shape.style === 'geta' ? 11 : 12, a);
        if (shape.style === 'geta') { p.rect(3, 12, 4, 14, shade(a, 0.75)); p.rect(10, 12, 11, 14, shade(a, 0.75)); }
        p.line(4, 9, 7, 6, b); p.line(7, 6, 10, 9, b);
        break;
      }
      p.rect(2, 9, 13, 12, a); p.rect(2, 12, 14, 13, shade(a, 0.5)); if (shape.kind === 'boots') p.rect(2, 3, 7, 9, a); if (shape.laces) p.line(7, 9, 10, 9, [230, 230, 230]); if (shape.style === 'heel') p.rect(2, 13, 3, 15, shade(a, 0.5));
      break;
    }
    case 'socks': { const top = shape.height === 'thigh' ? 1 : shape.height === 'knee' ? 3 : shape.height === 'calf' ? 6 : 8; p.rect(5, top, 9, 12, a); p.rect(5, 11, 13, 13, a); if (shape.stripe) { p.rect(5, top + 1, 9, top + 1, b); } break; }
    case 'hat': case 'helmet': {
      const st = shape.style;
      if (st === 'top') { p.rect(5, 2, 10, 10, a); p.rect(2, 11, 13, 12, a); p.rect(5, 9, 10, 9, b); }
      else if (st === 'wide' || st === 'straw') { p.ellipse(8, 10, 7, 2, a); p.ellipse(8, 7, 3.5, 3, a); }
      else if (st === 'beanie' || st === 'toque' || st === 'fur') { p.ellipse(8, 9, 5.5, 5, a); p.rect(3, 11, 12, 12, shade(a, 0.8)); if (st === 'toque') p.circle(8, 3, 1.5, b); }
      else if (st === 'circlet') { p.rect(3, 8, 12, 9, GOLD); p.px(8, 7, [200, 30, 60]); }
      else if (st === 'hood') { p.ellipse(8, 9, 6, 6, a); p.ellipse(8, 10, 3.5, 4, [30, 26, 22]); }
      else if (st === 'diadem') { p.rect(3, 9, 12, 10, GOLD); p.rect(6, 6, 9, 8, GOLD); p.px(7, 7, [132, 212, 248]); p.px(8, 7, [132, 212, 248]); }
      else if (st === 'headband') { p.rect(1, 7, 14, 9, a); p.rect(12, 6, 14, 10, shade(a, 0.85)); p.line(13, 11, 14, 14, a); }
      else if (st === 'kanzashi') { p.line(3, 13, 12, 4, GOLD); p.circle(11, 5, 2.6, a); p.px(11, 5, [250, 226, 120]); p.line(9, 8, 9, 13, GOLD); }
      else if (st === 'eboshi') { p.rect(3, 11, 12, 12, a); p.rect(5, 3, 10, 11, a); p.px(6, 4, shade(a, 1.8)); }
      else if (st === 'bucket') { p.ellipse(8, 11, 7, 2, shade(a, 0.85)); p.rect(4, 5, 11, 10, a); }
      else if (st === 'peaked') { p.rect(3, 6, 12, 10, a); p.rect(3, 9, 12, 10, shade(a, 0.5)); p.rect(5, 11, 13, 12, [22, 22, 26]); p.rect(7, 7, 8, 8, GOLD); }
      else { p.ellipse(8, 9, 5.5, 4, a); p.rect(8, 11, 14, 12, a); }
      break;
    }
    case 'glasses': {
      if (shape.kind === 'eyepatch') { p.line(1, 6, 15, 8, [30, 30, 30]); p.ellipse(6, 8, 2.5, 2, [30, 30, 30]); }
      else if (shape.kind === 'monocle') { p.circle(8, 8, 3, GOLD, false); p.line(10, 10, 12, 15, GOLD); }
      else if (shape.kind === 'scarf') { p.rect(2, 6, 13, 10, a); p.rect(10, 10, 12, 14, a); }
      else if (shape.kind === 'mask') { p.rect(3, 5, 12, 11, a); p.line(3, 7, 12, 7, shade(a, 0.85)); p.line(3, 9, 12, 9, shade(a, 0.85)); p.line(0, 4, 3, 6, shade(a, 0.7)); p.line(15, 4, 12, 6, shade(a, 0.7)); }
      else { const lens = shape.frame === 'shades' ? [30, 30, 40] : [190, 220, 240]; p.circle(5, 8, 2.8, lens); p.circle(11, 8, 2.8, lens); p.circle(5, 8, 2.8, a, false); p.circle(11, 8, 2.8, a, false); p.line(7, 7, 9, 7, a); }
      break;
    }
    default: p.rect(4, 4, 12, 12, a);
  }
  // pattern and wear (quality 1 new .. 5 filthy & ripped)
  if (inst.pat === 'stripes') for (let y = 0; y < S; y += 3) for (let x = 0; x < S; x++) { const i = (y * S + x) * 4; if (p.d[i + 3]) p.px(x, y, b); }
  if (inst.pat === 'plaid') for (let y = 0; y < S; y++) for (let x = 0; x < S; x++) { const i = (y * S + x) * 4; if (p.d[i + 3] && (x % 4 === 0 || y % 4 === 0)) p.px(x, y, mix(a, b, 0.6)); }
  if (inst.pat === 'dots') for (let y = 1; y < S; y += 3) for (let x = 1 + (y % 2); x < S; x += 3) { const i = (y * S + x) * 4; if (p.d[i + 3]) p.px(x, y, b); }
  const q = inst.q || 1;
  for (let k = 0; k < (q - 1) * 6; k++) {
    const x = r.int(0, 15), y = r.int(0, 15), i = (y * S + x) * 4;
    if (p.d[i + 3]) p.px(x, y, q >= 4 && r() < 0.3 ? null : mix([p.d[i], p.d[i + 1], p.d[i + 2]], [70, 55, 35], 0.5));
    if (q >= 5 && r() < 0.25 && p.d[i + 3]) p.d[i + 3] = 0;
  }
  const url = p.done().toDataURL();
  cache.set(key, url);
  return url;
}

// a canvas (not url) for 3D sprites (held items, dropped entities)
export function itemCanvas(inst) {
  if (!inst) return null;
  const k = inst.k;
  const d = REG && REG.items[k];
  if (k.startsWith('cloth:')) { const img = new Image(); img.src = clothIcon(inst); return img; }
  if (d && d.sprite && d.sprite.t === 'block') return blockIcon(d.sprite.b);
  return drawSprite(k === 'flower_item' && (inst.col || inst.hue !== undefined) ? { t: 'flower', c: [inst.col || hsvHex((inst.hue % 64) / 64)] } : (d ? d.sprite : { t: 'lump', c: ['#888'] }));
}
