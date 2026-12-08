// Faces: a 16x16-texel canvas on the front of the head, composed in layers every time something
// changes: the static base from the skin (skin, bangs, freckles, beard), then each eye (whites, a
// two-tone iris with pupil and highlight, lashes, the eyelid frame for blinking / sleepy / angry / sad /
// smiling eyes, the gaze moving the iris), brows set by the expression, the mouth (expression shapes and
// talking frames), blush and tears. Gene values pick eye size and spacing, brow weight, mouth width.
import * as THREE from 'three';
import { hexToRgb, clamp, mix, shade } from './util.js';
import { U } from './skin.js';

const SKIN_FRONT = [8, 8];           // head front on the skin (skin pixels)
const WHITE = [246, 246, 250];
const WHITE_SH = [214, 214, 226];

// expression -> eye shape, brow [raise, inner tilt], mouth shape, extra
const EXPR = {
  neutral: ['open', [0, 0], 'neutral'],
  content: ['soft', [0, 0], 'smile'],
  happy: ['smile', [1, 0], 'grin'],
  smitten: ['soft', [1, 1], 'smile'],
  blushing: ['soft', [0, 1], 'small'],
  proud: ['lidded', [0, -1], 'smirk'],
  curious: ['wide', [1, 0], 'small'],
  surprised: ['wide', [1, 0], 'o'],
  scared: ['wide', [1, 1], 'o'],
  worried: ['open', [0, 1], 'wavy'],
  uneasy: ['open', [0, 1], 'flat'],
  sad: ['sad', [0, 1], 'frown'],
  crying: ['sad', [0, 1], 'cry'],
  angry: ['angry', [-1, -1], 'grit'],
  disgusted: ['squint', [0, -1], 'wavy'],
  ashamed: ['down', [0, 1], 'flat'],
  bored: ['lidded', [0, 0], 'flat'],
  pain: ['squeeze', [0, 1], 'grit'],
  sleepy: ['lidded', [0, 0], 'small'],
  playful: ['wink', [1, 0], 'grin'],
  dreamy: ['lidded', [1, 1], 'smile'],
};

export class FaceRig {
  constructor(app, skinCanvas, B) {
    this.canvas = document.createElement('canvas');
    this.canvas.width = this.canvas.height = 16;
    this.g = this.canvas.getContext('2d');
    this.img = this.g.createImageData(16, 16);
    const src = skinCanvas.getContext('2d').getImageData(SKIN_FRONT[0] * U, SKIN_FRONT[1] * U, 16, 16);
    this.base = new Uint8ClampedArray(src.data);
    this.tex = new THREE.CanvasTexture(this.canvas);
    this.tex.colorSpace = THREE.SRGBColorSpace;
    this.tex.magFilter = THREE.NearestFilter;
    this.tex.minFilter = THREE.NearestFilter;
    this.tex.generateMipmaps = false;
    const f = app.face || {};
    const fem = B.fem, kid = B.child < 0.85;
    this.skin = hexToRgb(app.skin || '#e6c4a0');
    this.iris = hexToRgb(app.eye || '#5a3a22');
    const hair = hexToRgb(app.hair || '#3a2a1a');
    this.lash = mix(shade(hair, 0.45), [26, 20, 24], 0.55);
    this.brow = shade(hair, 0.82);
    this.glow = app.glow ? hexToRgb(app.glow) : null;
    // eye size and placement from genes: women and children get tall, lash-framed eyes (2x4 iris, as on the
    // reference sheet), men narrower ones; eye spacing from the eye_gap gene
    const es = f.eye_size || 0, eg = f.eye_gap || 0;
    if (kid) { this.eyeW = 4; this.eyeH = 5; this.top = 8; }
    else if (fem > 0.5) { this.eyeW = 4; this.eyeH = es < -0.9 ? 4 : 5; this.top = this.eyeH === 5 ? 7 : 8; }
    else { this.eyeW = es > 0.5 ? 4 : 3; this.eyeH = es > 0.7 ? 4 : 3; this.top = this.eyeH === 4 ? 8 : 9; }
    this.gapH = this.eyeW === 3 ? 2 : (eg > 0.6 ? 2 : 1);
    this.tilt = (f.eye_tilt || 0) > 0.7 ? 1 : (f.eye_tilt || 0) < -0.8 ? -1 : 0;
    this.wing = fem > 0.6 && !kid;
    this.thickBrow = (f.brow || 0) > 0.8 && !fem;
    this.mouthW = (f.lips || 0) > 0.8 ? 1 : 0;
    this.mouthRow = kid ? 14 : 13;
    this.makeup = !!app.makeup && fem > 0.6;
    this.lip = this.makeup ? [[176, 40, 64], [200, 70, 110], [150, 40, 70], [190, 90, 100]][(app.seed || 0) % 4] : mix(shade(this.skin, 0.72), [190, 90, 96], 0.42);
    this.blushBase = this.makeup ? 0.22 : fem > 0.5 || kid ? 0.08 : 0;
    this.key = '';
    this.draw({ shape: 'open', gx: 0, gy: 0, lid: 0, brow: [0, 0], mouth: 'neutral', blush: 0, tears: false });
  }

  // st: { open 0..1, gaze [x, y] (-1..1, image space: +x right, +y down), expr name, ei 0..1, talk 0..1, blush 0..1, closed }
  update(st) {
    const [en, ei0] = st.expr || ['neutral', 0];
    const ei = clamp(ei0 * 1.4);
    let ex = EXPR[en] || EXPR.neutral;
    if (ei < 0.25) ex = EXPR.neutral;
    let shape = ex[0];
    if (shape === 'smile' && ei < 0.55) shape = 'soft';
    let lid = 0;
    if (st.closed) shape = 'closed';
    else if (st.open !== undefined && st.open < 0.95) lid = st.open < 0.3 ? 3 : st.open < 0.7 ? 2 : 1;
    const gx = Math.round(clamp(st.gaze ? st.gaze[0] : 0, -1, 1));
    const gy = Math.round(clamp(st.gaze ? st.gaze[1] : 0, -1, 1));
    let mouth = ex[2];
    if (ei < 0.25 && !st.talk) mouth = 'neutral';
    if (st.talk > 0.15) mouth = st.talk > 0.6 ? 'talk2' : 'talk1';
    if (st.closed && st.dead) mouth = 'flat';
    const blush = Math.round(clamp((st.blush || 0)) * 3);
    const key = `${shape}|${lid}|${gx}|${gy}|${ex[1]}|${mouth}|${blush}|${en === 'crying' && ei > 0.3 ? 1 : 0}`;
    if (key === this.key) return;
    this.key = key;
    this.draw({ shape, lid, gx, gy, brow: ei >= 0.25 ? ex[1] : [0, 0], mouth, blush: blush / 3, tears: en === 'crying' && ei > 0.3 });
  }

  // ------------------------------------------------------------------ drawing
  _set(x, y, c, a = 1) {
    if (x < 0 || y < 0 || x > 15 || y > 15) return;
    const i = (y * 16 + x) * 4, d = this.img.data;
    if (a >= 1) { d[i] = c[0]; d[i + 1] = c[1]; d[i + 2] = c[2]; d[i + 3] = 255; return; }
    d[i] += (c[0] - d[i]) * a; d[i + 1] += (c[1] - d[i + 1]) * a; d[i + 2] += (c[2] - d[i + 2]) * a;
  }

  draw(s) {
    this.img.data.set(this.base);
    const W = this.eyeW, H = this.eyeH, T = this.top;
    const xL = 8 - this.gapH - W, xR = 8 + this.gapH;
    const skinLid = shade(this.skin, 0.94);
    for (const [x0, side] of [[xL, -1], [xR, 1]]) {
      // side: -1 image-left eye (outer corner on the left), +1 image-right eye
      const outer = side < 0 ? x0 : x0 + W - 1;
      const inner = side < 0 ? x0 + W - 1 : x0;
      let shape = s.shape;
      if (shape === 'wink' && side > 0) shape = 'smile';
      else if (shape === 'wink') shape = 'soft';
      if (shape === 'closed' || shape === 'smile' || shape === 'squeeze') {
        // closed eyes: a lash line; smiling eyes curve up (^), squeezed eyes point inward (> <)
        for (let i = 0; i < W; i++) {
          const x = x0 + i;
          let y = T + H - 2;
          if (shape === 'smile') y = T + 1 + ((i === 0 || i === W - 1) ? 1 : 0);
          if (shape === 'squeeze') y = T + 1 + Math.abs((side < 0 ? i : W - 1 - i) - (W - 1)) * 0.5 | 0;
          if (shape === 'closed') y = T + H - 2 + ((i === 0 || i === W - 1) ? 0 : 1) - 1;
          this._set(x, y, this.lash);
        }
        if (this.wing && shape !== 'squeeze') this._set(outer - side, shape === 'smile' ? T + 2 : T + H - 2, this.lash);
        continue;
      }
      // open eyes: rows T..T+H-1; row T is the lash line
      let lidRows = s.lid;
      if (shape === 'lidded' || shape === 'down') lidRows = Math.max(lidRows, 1);
      if (shape === 'soft') lidRows = Math.max(lidRows, H >= 4 ? 1 : 0);
      if (s.gy > 0) lidRows = Math.max(lidRows, 1);
      lidRows = Math.min(lidRows, H - 1);
      const wide = shape === 'wide';
      // whites
      for (let y = T + 1; y < T + H; y++) for (let x = x0; x < x0 + W; x++) this._set(x, y, y === T + 1 ? WHITE_SH : WHITE);
      if (wide) for (let x = x0; x < x0 + W; x++) this._set(x, T, WHITE_SH);
      // iris (2 wide), moved by the gaze; pupil and a highlight
      const iw = 2;
      let ix = x0 + Math.floor((W - iw) / 2) + s.gx;
      ix = clamp(ix, x0, x0 + W - iw);
      if (s.shape === 'down') ix = clamp(x0 + Math.floor((W - iw) / 2), x0, x0 + W - iw);
      const iy0 = wide ? T + 1 : T + 1 + (s.gy < 0 ? 0 : 0);
      const iy1 = wide ? T + H - 2 : T + H - 1 - (s.gy < 0 ? 1 : 0);
      const irisC = this.glow || this.iris;
      for (let y = iy0; y <= iy1; y++) {
        for (let k = 0; k < iw; k++) {
          const x = ix + k;
          let c = irisC;
          const r = (y - iy0) / Math.max(1, iy1 - iy0);
          if (!this.glow) c = r < 0.2 ? shade(irisC, 0.5) : r > 0.8 ? mix(irisC, [255, 255, 255], 0.24) : r > 0.5 ? mix(irisC, [255, 255, 255], 0.08) : irisC;
          if (!this.glow && y === iy0 + (iy1 - iy0 > 1 ? 1 : 0) && k === (side < 0 ? 1 : 0) && !wide) c = shade(irisC, 0.32);   // pupil
          this._set(x, y, c);
        }
      }
      if (!this.glow) this._set(ix, iy0, [255, 255, 255]);                       // highlight, light from the upper left
      if (wide && !this.glow) this._set(ix + 1, iy1, mix(irisC, [255, 255, 255], 0.35));
      // eyelids: skin over the top rows, the lash line moving down
      const lashY = T + (wide ? -1 : 0) + lidRows;
      for (let y = T; y < lashY; y++) for (let x = x0; x < x0 + W; x++) this._set(x, y, skinLid);
      for (let x = x0; x < x0 + W; x++) this._set(x, lashY, this.lash);
      if (shape === 'angry') { this._set(inner, lashY + 1, this.lash); this._set(inner, lashY, skinLid); }
      if (shape === 'sad') { this._set(outer, lashY + 1, this.lash); this._set(outer, lashY, skinLid); }
      if (shape === 'squint') for (let x = x0; x < x0 + W; x++) this._set(x, T + H - 1, skinLid);
      if (this.tilt > 0) this._set(outer, lashY - 1, this.lash); else if (this.tilt < 0) this._set(outer, lashY + 1, this.lash, 0.7);
      if (this.wing) { this._set(outer - side, lashY, this.lash); this._set(outer - side, lashY - 1, this.lash, 0.6); }
      if (this.wing && H >= 4 && !wide) this._set(outer, T + H, shade(this.skin, 0.82), 0.6);         // lower lash
      if (this.makeup) for (let x = x0; x < x0 + W; x++) this._set(x, lashY - 1, [150, 96, 150], 0.35);
    }
    // brows: rows T-2 (raised T-3), inner end tilts up for sad / worried, down for angry
    const [raise, tiltB] = s.brow || [0, 0];
    const by = T - 2 - (raise > 0 ? 1 : 0) + (raise < 0 ? 0 : 0);
    for (const [x0, side] of [[xL, -1], [xR, 1]]) {
      for (let i = 0; i < W; i++) {
        const x = x0 + i;
        const innerness = side < 0 ? i / (W - 1) : 1 - i / (W - 1);       // 1 at the inner end
        let y = by;
        if (tiltB > 0 && innerness > 0.6) y -= 1;
        if (tiltB < 0 && innerness > 0.6) y += 1;
        if (tiltB < 0 && innerness < 0.2) y -= 0;
        this._set(x, y, this.brow);
        if (this.thickBrow) this._set(x, y - 1, this.brow, 0.8);
      }
    }
    // blush
    const blush = Math.max(this.blushBase, s.blush * 0.75);
    if (blush > 0.02) {
      const yb = T + H;
      for (const x of [xL, xL + 1, xR + W - 2, xR + W - 1]) this._set(x, yb, [238, 104, 118], clamp(blush, 0, 0.75));
      if (s.blush > 0.5) for (const x of [xL + 2, xR + W - 3]) this._set(x, yb, [238, 104, 118], 0.4);
    }
    if (s.tears) for (const x of [xL + W - 1, xR]) { this._set(x, T + H, [170, 214, 250], 0.85); this._set(x, T + H + 1, [170, 214, 250], 0.6); }
    this._mouth(s.mouth);
    this.g.putImageData(this.img, 0, 0);
    this.tex.needsUpdate = true;
  }

  _mouth(m) {
    const y = this.mouthRow, lip = this.lip, dark = [70, 26, 34], teeth = [244, 242, 236], tongue = [214, 104, 116];
    const w = this.mouthW;
    const S = (x, yy, c, a) => this._set(x, yy, c, a);
    switch (m) {
      case 'smile': S(6 - w, y - 1, lip); S(7, y, lip); S(8, y, lip); S(9 + w, y - 1, lip); if (w) { S(6, y, lip, 0.6); S(9, y, lip, 0.6); } break;
      case 'grin': S(6 - w, y - 1, lip); S(9 + w, y - 1, lip); for (let x = 6; x <= 9; x++) S(x, y, x === 6 || x === 9 ? lip : teeth); S(7, y + 1, dark); S(8, y + 1, tongue); break;
      case 'small': S(7, y, lip); S(8, y, lip, 0.7); break;
      case 'smirk': S(7, y, lip); S(8, y, lip); S(9, y - 1, lip); break;
      case 'o': S(7, y, dark); S(8, y, dark); S(7, y + 1, dark); S(8, y + 1, shade(dark, 1.3)); S(6, y, lip, 0.5); S(9, y, lip, 0.5); break;
      case 'frown': S(6 - w, y + 1, lip); S(7, y, lip); S(8, y, lip); S(9 + w, y + 1, lip); break;
      case 'cry': S(6, y + 1, lip); S(7, y, dark); S(8, y, dark); S(9, y + 1, lip); S(7, y + 1, lip, 0.6); S(8, y + 1, lip, 0.6); break;
      case 'grit': for (let x = 6; x <= 9; x++) S(x, y, x % 2 ? teeth : shade(teeth, 0.75)); S(5, y, lip, 0.6); S(10, y, lip, 0.6); break;
      case 'wavy': S(6, y, lip); S(7, y + 1, lip); S(8, y, lip); S(9, y + 1, lip); break;
      case 'flat': for (let x = 6; x <= 9; x++) S(x, y, lip, x === 6 || x === 9 ? 0.55 : 1); break;
      case 'talk1': S(6, y, lip, 0.6); S(7, y, dark); S(8, y, dark); S(9, y, lip, 0.6); break;
      case 'talk2': S(6, y, lip); S(7, y, dark); S(8, y, dark); S(9, y, lip); S(7, y + 1, dark); S(8, y + 1, tongue); break;
      default: S(7, y, lip); S(8, y, lip); break;
    }
  }

  dispose() { this.tex.dispose(); }
}
