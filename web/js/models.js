// People and creatures: bodies built from phenotype (height, weight, fat, build, face shape...),
// faces with moving eyes, blinking lids, brows and a talking mouth, hair styles, layered
// garments painted from the server's clothing data (patterns, dirt and rips by quality),
// procedural animation (gaits, work, poses), look-at with neck limits, foot planting and
// items held in the hand. Creatures get rigs by body plan.
import * as THREE from 'three';
import { hexToRgb, css, shade, mix, clamp, lerp, rng, angleDiff } from './util.js';
import { itemCanvas } from './sprites.js';
import { topHeight } from './shapes.js';

let REG = null;
export function initModels(reg) { REG = reg; }

const eyeTexCache = new Map();
function eyeTexture(color) {
  if (eyeTexCache.has(color)) return eyeTexCache.get(color);
  const c = document.createElement('canvas');
  c.width = 64; c.height = 32;
  const g = c.getContext('2d');
  g.fillStyle = '#f4f1ea'; g.fillRect(0, 0, 64, 32);
  // sphere uv: front (-z) is u = 0.75
  const cx = 48, cy = 16;
  const iris = hexToRgb(color);
  const gr = g.createRadialGradient(cx, cy, 1, cx, cy, 7);
  gr.addColorStop(0, css(shade(iris, 0.6))); gr.addColorStop(0.55, css(iris)); gr.addColorStop(1, css(shade(iris, 0.55)));
  g.fillStyle = gr; g.beginPath(); g.ellipse(cx, cy, 5.2, 7.5, 0, 0, Math.PI * 2); g.fill();
  g.fillStyle = '#0a0806'; g.beginPath(); g.ellipse(cx, cy, 2.2, 3.4, 0, 0, Math.PI * 2); g.fill();
  g.fillStyle = 'rgba(255,255,255,0.9)'; g.fillRect(cx - 3, cy - 4, 2, 2);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  eyeTexCache.set(color, t);
  return t;
}

// ----------------------------------------------------------------------------- body atlas layout (512x512)
const AT = 512;
const R = {
  torso: [0, 0, 256, 256],
  uarmL: [256, 0, 64, 128], uarmR: [320, 0, 64, 128], farmL: [384, 0, 64, 128], farmR: [448, 0, 64, 128],
  thighL: [256, 128, 64, 128], thighR: [320, 128, 64, 128], shinL: [384, 128, 64, 128], shinR: [448, 128, 64, 128],
  handL: [256, 256, 32, 32], handR: [288, 256, 32, 32], footL: [320, 256, 32, 32], footR: [352, 256, 32, 32],
  neck: [384, 256, 64, 32], skirt: [0, 256, 256, 128], hat: [256, 320, 128, 64], hair: [0, 384, 256, 128], misc: [384, 320, 128, 192],
};

function remapUV(geo, rect, flipV = true) {
  const uv = geo.attributes.uv;
  if (!uv) return geo;
  for (let i = 0; i < uv.count; i++) {
    const u = uv.getX(i), v = uv.getY(i);
    uv.setXY(i, (rect[0] + u * rect[2]) / AT, (rect[1] + (flipV ? (1 - v) : v) * rect[3]) / AT);
  }
  uv.needsUpdate = true;
  return geo;
}

function limbGeo(radius, length, rect, r2 = radius) {
  // a tapered capsule hanging down from its joint (top at y = 0)
  // unit capsule: caps of radius 1 around a cylinder from y=-0.5 to 0.5 (so y spans -1.5..1.5)
  const g = new THREE.CapsuleGeometry(1, 1, 4, 12);
  const pos = g.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
    let ny, rr;
    if (y >= 0.5) { rr = radius; ny = (y - 0.5) * radius * 0.8; }
    else if (y <= -0.5) { rr = r2; ny = -length + (y + 0.5) * r2 * 0.8; }
    else { const t = 0.5 - y; rr = lerp(radius, r2, t); ny = -t * length; }
    pos.setXYZ(i, x * rr, ny, z * rr);
  }
  pos.needsUpdate = true;
  g.computeVertexNormals();
  remapUV(g, rect);
  return g;
}

function torsoGeo(dims) {
  const { T, hipW, shoulderW, fat, bust, depth, waist } = dims;
  const pts = [];
  const prof = [
    [0.0, -0.1, hipW * 0.18], [0.04, -0.07, hipW * 0.36], [0.1, -0.03, hipW * 0.47], [0.2, 0.04, hipW * 0.5],
    [0.32, 0.17, hipW * 0.46 * waist], [0.45, 0.32, hipW * 0.43 * waist + fat * 0.02], [0.58, 0.48, shoulderW * 0.4],
    [0.7, 0.62, shoulderW * 0.45], [0.82, 0.78, shoulderW * 0.48], [0.9, 0.9, shoulderW * 0.47], [0.96, 0.97, shoulderW * 0.33],
    [1.0, 1.0, shoulderW * 0.16],
  ];
  for (const [, yf, r] of prof) pts.push(new THREE.Vector2(Math.max(0.005, r), yf * T));
  const g = new THREE.LatheGeometry(pts, 20);
  const pos = g.attributes.position;
  for (let i = 0; i < pos.count; i++) {
    let x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
    const yf = y / T;
    z *= depth;
    if (z < 0 && yf > 0.55 && yf < 0.9) z *= 1 + bust * 0.18 * Math.sin((yf - 0.55) / 0.35 * Math.PI);  // chest profile (no anatomy)
    if (z < 0 && yf > 0.25 && yf < 0.55) z *= 1 + fat * 0.6 * Math.sin((yf - 0.25) / 0.3 * Math.PI);    // belly
    if (z > 0 && yf < 0.25) z *= 1 + 0.12;
    pos.setXYZ(i, x, y, z);
  }
  pos.needsUpdate = true;
  g.computeVertexNormals();
  remapUV(g, R.torso);
  return g;
}

function headGeo(dims, face) {
  const g = new THREE.SphereGeometry(1, 28, 20);
  const pos = g.attributes.position;
  const fw = 1 + (face.face_w || 0) * 0.07, jaw = face.jaw || 0, chin = face.chin || 0, cheek = face.cheek || 0, fore = face.forehead || 0;
  for (let i = 0; i < pos.count; i++) {
    let x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
    x *= dims.hw * fw; y *= dims.hh; z *= dims.hd;
    const yf = pos.getY(i);
    if (yf < -0.1) { const k = clamp((-0.1 - yf) / 0.9); x *= 1 - k * (0.32 - jaw * 0.07); if (z < 0) z *= 1 + k * (0.06 + chin * 0.05); }
    if (yf > -0.35 && yf < 0.15 && Math.abs(pos.getX(i)) > 0.6) x *= 1 + cheek * 0.04;
    if (yf > 0.25 && pos.getZ(i) < 0) z *= 1 + fore * 0.04;
    if (yf < -0.75 && pos.getZ(i) < -0.2) y -= chin * 0.006;
    pos.setXYZ(i, x, y, z);
  }
  pos.needsUpdate = true;
  g.computeVertexNormals();
  return g;
}

function boxGeo(w, h, d, rect, oy = 0) {
  const g = new THREE.BoxGeometry(w, h, d);
  g.translate(0, oy, 0);
  if (rect) remapUV(g, rect);
  return g;
}

// ----------------------------------------------------------------------------- garment painting
function region(g, r, t0, t1, col, alpha = 1) {
  g.globalAlpha = alpha;
  g.fillStyle = css(col);
  g.fillRect(r[0], r[1] + r[3] * t0, r[2], r[3] * (t1 - t0));
  g.globalAlpha = 1;
}

function pattern(g, r, t0, t1, kind, c1, c2, seed) {
  const y0 = r[1] + r[3] * t0, y1 = r[1] + r[3] * t1;
  g.save();
  g.beginPath(); g.rect(r[0], y0, r[2], y1 - y0); g.clip();
  const rr = rng(seed || 7);
  if (kind === 'stripes') { g.fillStyle = css(c2); for (let y = y0; y < y1; y += 10) g.fillRect(r[0], y, r[2], 4); }
  else if (kind === 'plaid') { g.fillStyle = css(c2, 0.5); for (let y = y0; y < y1; y += 14) g.fillRect(r[0], y, r[2], 4); for (let x = r[0]; x < r[0] + r[2]; x += 14) g.fillRect(x, y0, 4, y1 - y0); }
  else if (kind === 'dots') { g.fillStyle = css(c2); for (let y = y0 + 4; y < y1; y += 9) for (let x = r[0] + ((y / 9) % 2) * 4; x < r[0] + r[2]; x += 9) g.fillRect(x, y, 3, 3); }
  else if (kind === 'floral' || kind === 'print') { for (let k = 0; k < (r[2] * (y1 - y0)) / 160; k++) { g.fillStyle = css(rr() < 0.5 ? c2 : shade(c1, 1.4)); const x = r[0] + rr() * r[2], y = y0 + rr() * (y1 - y0); g.beginPath(); g.arc(x, y, 2 + rr() * 2, 0, 7); g.fill(); } }
  else if (kind === 'knit') { g.strokeStyle = css(shade(c1, 0.8)); g.lineWidth = 1; for (let y = y0; y < y1; y += 4) { g.beginPath(); for (let x = r[0]; x < r[0] + r[2]; x += 4) { g.lineTo(x, y + 2); g.lineTo(x + 2, y); } g.stroke(); } }
  else if (kind === 'woven') { g.fillStyle = css(shade(c1, 0.85)); for (let y = y0; y < y1; y += 3) for (let x = r[0] + (y % 6 ? 0 : 1.5); x < r[0] + r[2]; x += 3) g.fillRect(x, y, 1.5, 1.5); }
  g.restore();
}

function wear(g, r, t0, t1, q, seed, skin) {
  if (!q || q <= 1) return;
  const rr = rng(seed || 11);
  const y0 = r[1] + r[3] * t0, h = r[3] * (t1 - t0);
  const n = (q - 1) * (r[2] * h) / 700;
  for (let k = 0; k < n; k++) {
    const x = r[0] + rr() * r[2], y = y0 + rr() * h, s = 2 + rr() * (q * 2);
    g.fillStyle = `rgba(${60 + rr() * 30},${45 + rr() * 20},${25 + rr() * 15},${0.18 + q * 0.06})`;
    g.beginPath(); g.ellipse(x, y, s, s * (0.5 + rr()), rr() * 3, 0, 7); g.fill();
  }
  if (q >= 4) {
    // tears showing skin
    for (let k = 0; k < (q - 3) * 3; k++) {
      const x = r[0] + rr() * r[2], y = y0 + rr() * h;
      g.fillStyle = css(skin);
      g.beginPath(); g.moveTo(x, y); g.lineTo(x + 4 + rr() * 5, y + 2 + rr() * 3); g.lineTo(x + 1, y + 6 + rr() * 6); g.closePath(); g.fill();
    }
  }
}

function templ(inst) { return inst && REG ? REG.clothes[inst.k.split(':')[1]] || null : null; }

const LEN_T = { crop: 0.45, waist: 0.68, hip: 0.86, thigh: 1.0, knee: 1.0, ankle: 1.0, floor: 1.0, shin: 1.0 };
const SKIRT_LEN = { mini: 0.22, short: 0.28, hot: 0.18, knee: 0.5, capri: 0.6, ankle: 0.92, full: 0.95, floor: 1.0, thigh: 0.25, shin: 0.75 };

export function paintBody(app) {
  const c = document.createElement('canvas');
  c.width = c.height = AT;
  const g = c.getContext('2d');
  const skin = hexToRgb(app.skin || '#d8b090');
  // skin with soft shading per region
  g.fillStyle = css(skin); g.fillRect(0, 0, AT, AT);
  const shadeRegion = (r) => {
    const gr = g.createLinearGradient(r[0], 0, r[0] + r[2], 0);
    gr.addColorStop(0, 'rgba(0,0,0,0.10)'); gr.addColorStop(0.5, 'rgba(255,255,255,0.05)'); gr.addColorStop(1, 'rgba(0,0,0,0.10)');
    g.fillStyle = gr; g.fillRect(r[0], r[1], r[2], r[3]);
  };
  for (const k of ['uarmL', 'uarmR', 'farmL', 'farmR', 'thighL', 'thighR', 'shinL', 'shinR']) shadeRegion(R[k]);
  // nails / knuckles on hands, soles on feet
  for (const k of ['handL', 'handR']) { const r = R[k]; g.fillStyle = css(shade(skin, 0.88)); g.fillRect(r[0], r[1] + r[3] * 0.75, r[2], r[3] * 0.25); }
  const o = app.outfit || {};
  const info = { skirt: null, coat: null, hat: o.hat || null, face: o.face || null, shoes: o.feet_outer || null, sleeveless: true };
  const paintGarment = (inst, fn) => {
    if (!inst) return;
    const t = templ(inst) || { shape: {} };
    const a = hexToRgb(inst.col || '#777777'), b = hexToRgb(inst.col2 || '#333333');
    fn(t.shape || {}, a, b, inst);
  };
  const legs = ['thighL', 'thighR', 'shinL', 'shinR'];
  // ---- underwear
  paintGarment(o.inner_bottom, (s, a, b, inst) => {
    region(g, R.torso, 0.74, 1.0, a);
    if (s.kind === 'boxers' || s.long) for (const k of ['thighL', 'thighR']) region(g, R[k], 0, s.long ? 1 : 0.3, a);
    if (s.lace) pattern(g, R.torso, 0.74, 0.8, 'dots', a, shade(a, 1.3), inst.seed);
  });
  paintGarment(o.inner_top, (s, a, b, inst) => {
    if (s.kind === 'bra' || s.kind === 'sportsbra') { region(g, R.torso, 0.18, s.kind === 'sportsbra' ? 0.42 : 0.36, a); g.fillStyle = css(a); g.fillRect(R.torso[2] * 0.4, R.torso[1], 6, R.torso[3] * 0.2); g.fillRect(R.torso[2] * 0.6, R.torso[1], 6, R.torso[3] * 0.2); }
    else {
      region(g, R.torso, s.kind === 'tank' ? 0.1 : 0.04, 0.8, a);
      if (s.kind === 'tee' || s.sleeve === 'short' || s.sleeve === 'long') for (const k of ['uarmL', 'uarmR']) region(g, R[k], 0, s.sleeve === 'long' ? 1 : 0.45, a);
      if (s.sleeve === 'long') for (const k of ['farmL', 'farmR']) region(g, R[k], 0, 0.95, a);
    }
  });
  // ---- socks
  paintGarment(o.feet_inner, (s, a, b, inst) => {
    const top = { ankle: 0.85, calf: 0.45, knee: 0.08, thigh: 0 }[s.height] ?? 0.7;
    for (const k of ['shinL', 'shinR']) region(g, R[k], top, 1, a, s.sheer ? 0.5 : 1);
    if ((s.height === 'thigh')) for (const k of ['thighL', 'thighR']) region(g, R[k], 0.35, 1, a, s.sheer ? 0.5 : 1);
    if (s.stripe) for (const k of ['shinL', 'shinR']) region(g, R[k], top + 0.03, top + 0.08, b);
    for (const k of ['footL', 'footR']) region(g, R[k], 0, 1, a);
  });
  // ---- trousers / skirts
  paintGarment(o.outer_bottom, (s, a, b, inst) => {
    if (s.kind === 'skirt') {
      region(g, R.torso, 0.7, 1.0, a);
      info.skirt = { col: a, col2: b, len: SKIRT_LEN[s.length] ?? 0.5, flare: s.fit === 'full' ? 1.5 : s.fit === 'tight' ? 1.05 : 1.25, pat: inst.pat, q: inst.q, seed: inst.seed };
      return;
    }
    region(g, R.torso, s.kind === 'overalls' ? 0.3 : 0.7, 1.0, a);
    const len = SKIRT_LEN[s.length] ?? 0.95;
    // len: fraction of the leg (thigh 0..0.5, shin 0.5..1)
    for (const side of ['L', 'R']) {
      region(g, R['thigh' + side], 0, Math.min(1, len * 2), a);
      if (len > 0.5) region(g, R['shin' + side], 0, Math.min(1, (len - 0.5) * 2), a);
      if (inst.pat && inst.pat !== 'solid') { pattern(g, R['thigh' + side], 0, Math.min(1, len * 2), inst.pat, a, b, inst.seed); if (len > 0.5) pattern(g, R['shin' + side], 0, (len - 0.5) * 2, inst.pat, a, b, inst.seed); }
      if (s.crease) { g.fillStyle = css(shade(a, 0.8)); g.fillRect(R['thigh' + side][0] + 31, R['thigh' + side][1], 2, R['thigh' + side][3]); }
      wear(g, R['thigh' + side], 0, Math.min(1, len * 2), inst.q, inst.seed, skin);
      if (s.torn || s.frayed) wear(g, R['shin' + side], 0, 1, 4, inst.seed + 3, skin);
    }
    g.fillStyle = css(shade(a, 0.6)); g.fillRect(0, R.torso[3] * 0.7, R.torso[2], 4);
    if (s.kind === 'overalls') { g.fillStyle = css(shade(a, 0.9)); g.fillRect(R.torso[2] * 0.38, 0, 10, R.torso[3] * 0.32); g.fillRect(R.torso[2] * 0.58, 0, 10, R.torso[3] * 0.32); }
    pattern(g, R.torso, 0.7, 1.0, inst.pat, a, b, inst.seed);
    wear(g, R.torso, 0.7, 1.0, inst.q, inst.seed, skin);
  });
  // ---- shirts, dresses, robes
  paintGarment(o.outer_top, (s, a, b, inst) => {
    const kind = s.kind || 'shirt';
    let bottom = LEN_T[s.length] ?? 0.78;
    if (kind === 'corset') { region(g, R.torso, 0.35, 0.72, a); g.strokeStyle = css(b); for (let y = R.torso[3] * 0.38; y < R.torso[3] * 0.7; y += 7) { g.beginPath(); g.moveTo(120, y); g.lineTo(136, y + 4); g.stroke(); } return; }
    if (kind === 'harness') { g.fillStyle = css(a); g.fillRect(100, 0, 10, R.torso[3] * 0.7); g.fillRect(146, 0, 10, R.torso[3] * 0.7); g.fillRect(0, R.torso[3] * 0.45, 256, 8); return; }
    const top = s.neck === 'off_shoulder' ? 0.12 : 0.0;
    region(g, R.torso, top, Math.min(1, bottom), a);
    if (inst.pat && inst.pat !== 'solid') pattern(g, R.torso, top, Math.min(1, bottom), inst.pat, a, b, inst.seed);
    // neckline (front centre x = 128)
    g.fillStyle = css(skin);
    if (s.neck === 'v') { g.beginPath(); g.moveTo(108, 0); g.lineTo(148, 0); g.lineTo(128, R.torso[3] * 0.22); g.fill(); }
    else if (s.neck === 'scoop') { g.beginPath(); g.ellipse(128, 0, 26, R.torso[3] * 0.14, 0, 0, Math.PI); g.fill(); }
    else if (s.neck === 'collar') { g.fillStyle = '#f2f0ea'; g.beginPath(); g.moveTo(110, 0); g.lineTo(126, 16); g.lineTo(118, 0); g.fill(); g.beginPath(); g.moveTo(146, 0); g.lineTo(130, 16); g.lineTo(138, 0); g.fill(); }
    else if (s.neck === 'turtle' || s.neck === 'high') region(g, R.neck, 0.2, 1, a);
    if (s.buttons) { g.fillStyle = css(shade(b, 1.1)); for (let y = 18; y < R.torso[3] * Math.min(1, bottom) - 6; y += 16) g.fillRect(126, y, 4, 4); }
    if (s.tie) { g.fillStyle = css(b); g.beginPath(); g.moveTo(124, 6); g.lineTo(132, 6); g.lineTo(134, 90); g.lineTo(128, 100); g.lineTo(122, 90); g.fill(); }
    if (s.belt) { g.fillStyle = '#2a1e14'; g.fillRect(0, R.torso[3] * 0.68, 256, 7); g.fillStyle = '#c8a050'; g.fillRect(124, R.torso[3] * 0.68, 8, 7); }
    if (s.apron) { g.fillStyle = '#e8e4d8'; g.fillRect(96, R.torso[3] * 0.3, 64, R.torso[3] * 0.7); }
    if (s.pocket) { g.strokeStyle = css(shade(a, 0.7)); g.strokeRect(140, 40, 18, 18); }
    if (s.insignia) { g.fillStyle = '#d8b040'; g.fillRect(150, 30, 10, 10); }
    if (kind === 'mail') { g.fillStyle = 'rgba(255,255,255,0.18)'; for (let y = 0; y < R.torso[3] * bottom; y += 4) for (let x = (y / 4) % 2 * 2; x < 256; x += 4) g.fillRect(x, y, 2, 2); }
    if (s.laced || s.neck === 'laced') { g.strokeStyle = css(b); for (let y = 4; y < 60; y += 8) { g.beginPath(); g.moveTo(122, y); g.lineTo(134, y + 5); g.stroke(); } }
    // sleeves
    const sl = s.sleeve || (kind === 'tank' || kind === 'vest' ? 'none' : 'short');
    if (sl !== 'none') {
      for (const side of ['L', 'R']) {
        region(g, R['uarm' + side], 0, sl === 'short' || sl === 'puff' ? 0.5 : 1, a);
        if (sl === 'long') region(g, R['farm' + side], 0, s.rolled ? 0.4 : 0.96, a);
        if (inst.pat && inst.pat !== 'solid') pattern(g, R['uarm' + side], 0, 1, inst.pat, a, b, inst.seed);
        wear(g, R['uarm' + side], 0, 1, inst.q, inst.seed + 5, skin);
      }
      info.sleeveless = false;
      if (sl === 'puff') info.puff = a;
    }
    wear(g, R.torso, top, Math.min(1, bottom), inst.q, inst.seed, skin);
    if (kind === 'dress' || kind === 'robe' || (s.length && ['knee', 'ankle', 'floor'].includes(s.length)) || s.skirt) {
      const len = { knee: 0.5, ankle: 0.92, floor: 1.0, thigh: 0.28 }[s.length] ?? 0.55;
      info.skirt = { col: a, col2: b, len, flare: s.skirt === 'full' ? 1.55 : s.skirt === 'tight' ? 1.05 : kind === 'robe' ? 1.2 : 1.3, pat: inst.pat, q: inst.q, seed: inst.seed };
    } else if (s.length === 'thigh' || kind === 'tunic') {
      info.skirt = info.skirt || { col: a, col2: b, len: 0.22, flare: 1.15, pat: inst.pat, q: inst.q, seed: inst.seed };
    }
  });
  // ---- jacket / coat / cloak / apron / tabard
  paintGarment(o.jacket, (s, a, b, inst) => {
    const kind = s.kind || 'jacket';
    if (kind === 'apron') { g.fillStyle = css(a); g.fillRect(92, R.torso[3] * 0.25, 72, R.torso[3] * 0.75); g.fillRect(0, R.torso[3] * 0.62, 256, 5); info.apron = a; return; }
    if (kind === 'tabard') { g.fillStyle = css(a); g.fillRect(84, 0, 88, R.torso[3]); g.fillStyle = css(b); g.fillRect(120, 30, 16, 40); info.tabard = a; return; }
    if (kind === 'cloak') { info.cloak = { col: a, len: s.length === 'shin' ? 0.8 : 0.6, hood: s.hood }; return; }
    region(g, R.torso, 0, 0.86, a);
    // open front: show the shirt in a narrow strip
    const under = o.outer_top ? hexToRgb(o.outer_top.col || '#ddd') : skin;
    if (!s.zip) { g.fillStyle = css(under); g.fillRect(118, 0, 20, R.torso[3] * 0.62); }
    if (s.lapels) { g.fillStyle = css(shade(a, 0.75)); g.beginPath(); g.moveTo(104, 0); g.lineTo(118, 70); g.lineTo(118, 0); g.fill(); g.beginPath(); g.moveTo(152, 0); g.lineTo(138, 70); g.lineTo(138, 0); g.fill(); }
    if (s.buttons) { g.fillStyle = '#1a1410'; for (let y = 80; y < 200; y += 24) g.fillRect(113, y, 4, 4); }
    if (s.fur) { g.fillStyle = '#d8ccb8'; g.fillRect(0, 0, 256, 12); }
    for (const side of ['L', 'R']) { region(g, R['uarm' + side], 0, 1, a); region(g, R['farm' + side], 0, 0.95, a); if (s.fur) region(g, R['farm' + side], 0.85, 0.95, [216, 204, 184]); }
    pattern(g, R.torso, 0, 0.86, inst.pat, a, b, inst.seed);
    wear(g, R.torso, 0, 0.86, inst.q, inst.seed, skin);
    info.sleeveless = false;
    if (s.length === 'knee' || s.length === 'shin' || s.length === 'thigh') info.coat = { col: a, len: { thigh: 0.28, knee: 0.5, shin: 0.75 }[s.length], q: inst.q, seed: inst.seed };
    if (s.hood) info.hoodDown = a;
  });
  // ---- shoes
  paintGarment(o.feet_outer, (s, a, b, inst) => {
    for (const k of ['footL', 'footR']) region(g, R[k], 0, 1, a);
    if (s.kind === 'boots') {
      const top = { ankle: 0.75, mid: 0.5, calf: 0.35, knee: 0.05 }[s.height] ?? 0.45;
      for (const k of ['shinL', 'shinR']) { region(g, R[k], top, 1, a); if (s.laces) for (let y = R[k][1] + R[k][3] * top; y < R[k][1] + R[k][3]; y += 8) { g.fillStyle = '#ddd'; g.fillRect(R[k][0] + 28, y, 8, 2); } }
      if (s.fur) for (const k of ['shinL', 'shinR']) region(g, R[k], top, top + 0.08, [220, 210, 190]);
    }
    if (s.style === 'sandal' || s.kind === 'sandals') for (const k of ['footL', 'footR']) { region(g, R[k], 0, 1, skin); region(g, R[k], 0.7, 1, a); }
  });
  if (app.makeup) { info.makeup = true; }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.flipY = false;
  t.anisotropy = 2;
  return { texture: t, canvas: c, info };
}

// ----------------------------------------------------------------------------- face
export function paintFace(app, expr = 'neutral', blush = 0) {
  const W = 256, Hh = 128;
  const c = document.createElement('canvas');
  c.width = W; c.height = Hh;
  const g = c.getContext('2d');
  const skin = hexToRgb(app.skin || '#d8b090');
  g.fillStyle = css(skin); g.fillRect(0, 0, W, Hh);
  const cx = W * 0.75;          // front of the head
  // subtle shading: cheeks, temples, under-chin
  const sh = g.createRadialGradient(cx, Hh * 0.55, 6, cx, Hh * 0.55, 70);
  sh.addColorStop(0, 'rgba(255,255,255,0.06)'); sh.addColorStop(1, 'rgba(0,0,0,0.10)');
  g.fillStyle = sh; g.fillRect(0, 0, W, Hh);
  // nose shadow
  g.fillStyle = css(shade(skin, 0.82), 0.7); g.fillRect(cx - 2, Hh * 0.47, 4, Hh * 0.12);
  g.fillStyle = css(shade(skin, 0.7), 0.8); g.fillRect(cx - 5, Hh * 0.6, 3, 2); g.fillRect(cx + 2, Hh * 0.6, 3, 2);
  const traits = app.traits || [];
  const r = rng(app.seed || 3);
  if (traits.includes('freckles')) { g.fillStyle = css(shade(skin, 0.72), 0.8); for (let k = 0; k < 40; k++) g.fillRect(cx - 22 + r() * 44, Hh * 0.46 + r() * 14, 1.5, 1.5); }
  if (traits.includes('dimples')) { g.fillStyle = css(shade(skin, 0.85)); g.fillRect(cx - 14, Hh * 0.68, 2, 2); g.fillRect(cx + 12, Hh * 0.68, 2, 2); }
  if (traits.includes('cleft_chin')) { g.fillStyle = css(shade(skin, 0.8)); g.fillRect(cx - 0.5, Hh * 0.82, 1.5, 5); }
  // facial hair shadow
  const hs = app.hairstyle || {};
  const hairc = hexToRgb(app.hair || '#3a2a1a');
  if (hs.facial === 'stubble' || hs.facial === 'short_beard' || hs.facial === 'full_beard' || hs.facial === 'goatee') {
    g.fillStyle = css(hairc, hs.facial === 'stubble' ? 0.35 : 0.55);
    g.beginPath(); g.ellipse(cx, Hh * 0.76, 30, 16, 0, 0, Math.PI * 2); g.fill();
  }
  // makeup: eyeshadow and blush
  if (app.makeup) {
    g.fillStyle = 'rgba(120,60,110,0.35)'; g.fillRect(cx - 24, Hh * 0.38, 16, 5); g.fillRect(cx + 8, Hh * 0.38, 16, 5);
    g.fillStyle = 'rgba(230,90,110,0.22)'; g.beginPath(); g.arc(cx - 22, Hh * 0.58, 7, 0, 7); g.arc(cx + 22, Hh * 0.58, 7, 0, 7); g.fill();
  }
  if (blush > 0.05) { g.fillStyle = `rgba(230,70,80,${0.35 * blush})`; g.beginPath(); g.arc(cx - 21, Hh * 0.57, 8, 0, 7); g.arc(cx + 21, Hh * 0.57, 8, 0, 7); g.fill(); }
  if (expr === 'crying') { g.fillStyle = 'rgba(160,200,255,0.6)'; g.fillRect(cx - 18, Hh * 0.5, 2, 14); g.fillRect(cx + 16, Hh * 0.5, 2, 12); }
  // ears darker
  g.fillStyle = css(shade(skin, 0.9)); g.fillRect(W * 0.5 - 6, Hh * 0.42, 12, 16); g.fillRect(W - 6, Hh * 0.42, 6, 16); g.fillRect(0, Hh * 0.42, 6, 16);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

function paintMouth(g, expr, open, lip, w = 64, h = 32) {
  g.clearRect(0, 0, w, h);
  const cx = w / 2, cy = h / 2;
  g.lineCap = 'round';
  g.strokeStyle = css(lip); g.fillStyle = css(shade(lip, 0.45));
  g.lineWidth = 3;
  const smile = { happy: 1, content: 0.5, smitten: 0.8, proud: 0.6, curious: 0.2, blushing: 0.6, sad: -0.7, crying: -0.9, angry: -0.5,
    worried: -0.4, scared: -0.3, disgusted: -0.5, uneasy: -0.3, ashamed: -0.5, bored: -0.1, neutral: 0, surprised: 0 }[expr] ?? 0;
  if (open > 0.15 || expr === 'surprised' || expr === 'scared') {
    const oh = Math.max(open, expr === 'surprised' ? 0.8 : expr === 'scared' ? 0.6 : 0) * 10;
    g.beginPath(); g.ellipse(cx, cy + 1, 9 - oh * 0.2 + (smile > 0 ? 3 : 0), 1.5 + oh, 0, 0, Math.PI * 2); g.fill();
    g.lineWidth = 2; g.stroke();
    if (smile > 0.5) { g.fillStyle = '#f4f0e8'; g.fillRect(cx - 7, cy - oh * 0.6, 14, 2.5); }
    return;
  }
  if (expr === 'angry' || expr === 'disgusted') {
    g.beginPath(); g.moveTo(cx - 10, cy + 2); g.lineTo(cx, cy - 1 + (expr === 'disgusted' ? -2 : 0)); g.lineTo(cx + 10, cy + 3); g.stroke();
    return;
  }
  if (expr === 'proud' || expr === 'curious') {
    g.beginPath(); g.moveTo(cx - 10, cy + 1); g.quadraticCurveTo(cx, cy + 3, cx + 11, cy - 3); g.stroke();
    return;
  }
  g.beginPath(); g.moveTo(cx - 11, cy - smile * 4); g.quadraticCurveTo(cx, cy + smile * 7, cx + 11, cy - smile * 4); g.stroke();
}

// expression -> [browRaise, browInnerUp, browAngry, lidOpen (0..1), lowerLidUp, squint]
const EXPR = {
  neutral: [0, 0, 0, 0.92, 0, 0], happy: [0.15, 0, 0, 0.78, 0.35, 0.3], content: [0.05, 0, 0, 0.82, 0.15, 0.1], smitten: [0.2, 0.2, 0, 0.75, 0.3, 0.2],
  sad: [0, 0.8, 0, 0.62, 0, 0], crying: [0, 1, 0, 0.45, 0.2, 0.3], angry: [-0.4, 0, 1, 0.85, 0.2, 0.2], scared: [0.9, 0.6, 0, 1.0, 0, 0],
  worried: [0.3, 0.7, 0, 0.88, 0, 0], disgusted: [-0.3, 0, 0.6, 0.6, 0.4, 0.5], uneasy: [0.1, 0.4, 0, 0.8, 0.1, 0.1],
  surprised: [1, 0.2, 0, 1.0, 0, 0], ashamed: [0, 0.6, 0, 0.5, 0, 0], blushing: [0.2, 0.3, 0, 0.7, 0.2, 0.1], bored: [-0.1, 0, 0, 0.55, 0, 0],
  curious: [0.5, -0.2, 0, 0.95, 0, 0], proud: [0.2, 0, 0, 0.72, 0.1, 0.15], pain: [0, 0.6, 0.6, 0.4, 0.4, 0.6],
};

// ----------------------------------------------------------------------------- hair
function hairTexture(col, texture, seed) {
  const c = document.createElement('canvas');
  c.width = 64; c.height = 64;
  const g = c.getContext('2d');
  const base = hexToRgb(col);
  g.fillStyle = css(base); g.fillRect(0, 0, 64, 64);
  const r = rng(seed || 5);
  for (let k = 0; k < 220; k++) {
    g.fillStyle = css(shade(base, 0.7 + r() * 0.6), 0.55);
    if (texture === 'curly' || texture === 'coily') { g.beginPath(); g.arc(r() * 64, r() * 64, 1 + r() * 2, 0, 7); g.fill(); }
    else g.fillRect(r() * 64, r() * 64, 1, 4 + r() * 10);
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  return t;
}

function capGeo(hr, coverage, front) {
  // sphere shell around the head; drop triangles over the face (front lower area) and below the coverage line
  const g = new THREE.SphereGeometry(1.0, 24, 18).toNonIndexed();
  const p = g.attributes.position, uv = g.attributes.uv;
  const keepP = [], keepU = [];
  for (let i = 0; i < p.count; i += 3) {
    let cy = 0, cz = 0;
    for (let k = 0; k < 3; k++) { cy += p.getY(i + k); cz += p.getZ(i + k); }
    cy /= 3; cz /= 3;
    const faceZone = cz < -0.25 && cy < front;      // forehead hairline
    const below = cy < coverage + (cz > 0.2 ? -0.25 : 0);
    if (faceZone || below) continue;
    for (let k = 0; k < 3; k++) { keepP.push(p.getX(i + k) * hr.x, p.getY(i + k) * hr.y, p.getZ(i + k) * hr.z); keepU.push(uv.getX(i + k), uv.getY(i + k)); }
  }
  const out = new THREE.BufferGeometry();
  out.setAttribute('position', new THREE.Float32BufferAttribute(keepP, 3));
  out.setAttribute('uv', new THREE.Float32BufferAttribute(keepU, 2));
  out.computeVertexNormals();
  return out;
}

function buildHair(app, dims, mat) {
  const grp = new THREE.Group();
  const hs = app.hairstyle || {};
  const style = hs.style || 'crew';
  const thick = 1.04 + (app.hairtex === 'curly' || app.hairtex === 'coily' ? 0.05 : 0);
  const hr = new THREE.Vector3(dims.hw * thick * 1.02, dims.hh * thick, dims.hd * thick * 1.02);
  const add = (geo, x = 0, y = 0, z = 0) => { const m = new THREE.Mesh(geo, mat); m.position.set(x, y, z); grp.add(m); return m; };
  const shortStyles = { buzz: [0.05, 0.62], crew: [-0.1, 0.5], side_part: [-0.15, 0.45], messy: [-0.2, 0.42], slick_back: [-0.1, 0.55],
    undercut: [0.15, 0.4], pixie: [-0.2, 0.38], receding: [0.0, 0.75], short_waves: [-0.3, 0.4], curly_top: [-0.05, 0.4] };
  if (style === 'bald') return grp;
  const [cov, front] = shortStyles[style] || [-0.45, 0.42];
  add(capGeo(hr, cov, front));
  const L = dims.headH;
  const long = ['long_straight', 'long_waves', 'long_loose', 'long_tied', 'shoulder', 'layered', 'bob', 'twin_braids', 'warrior_braid', 'braid',
    'ponytail', 'high_ponytail', 'bun', 'updo', 'shaggy', 'swept'];
  if (['long_straight', 'long_waves', 'long_loose', 'shoulder', 'layered', 'shaggy'].includes(style)) {
    const len = style === 'shoulder' || style === 'shaggy' ? L * 0.9 : style === 'layered' ? L * 1.2 : L * 1.9;
    const g = new THREE.CylinderGeometry(hr.x * 1.0, hr.x * (style === 'long_waves' ? 1.25 : 1.1), len, 16, 4, true, Math.PI * 0.5, Math.PI);
    g.translate(0, -len / 2, 0);
    const m = add(g, 0, -dims.hh * 0.05, dims.hd * 0.05);
    m.scale.z = hr.z / hr.x;
    m.material = mat.clone(); m.material.side = THREE.DoubleSide;
  }
  if (style === 'bob') {
    const g = new THREE.CylinderGeometry(hr.x * 1.04, hr.x * 1.1, dims.hh * 1.0, 16, 2, true, Math.PI * 0.3, Math.PI * 1.4);
    g.translate(0, -dims.hh * 0.45, 0);
    const m = add(g, 0, 0, 0); m.scale.z = hr.z / hr.x; m.material = mat.clone(); m.material.side = THREE.DoubleSide;
  }
  if (style === 'ponytail' || style === 'high_ponytail' || style === 'long_tied') {
    const g = new THREE.CapsuleGeometry(dims.hw * 0.22, L * (style === 'long_tied' ? 1.3 : 0.9), 4, 8);
    g.translate(0, -L * 0.45, 0);
    const m = add(g, 0, style === 'high_ponytail' ? dims.hh * 0.55 : dims.hh * 0.1, hr.z * 0.98);
    m.rotation.x = 0.35;
    m.userData.swing = true;
  }
  if (style === 'bun' || style === 'updo') add(new THREE.SphereGeometry(dims.hw * 0.42, 12, 8), 0, dims.hh * (style === 'updo' ? 0.85 : 0.35), hr.z * 0.9);
  if (style === 'braid' || style === 'warrior_braid' || style === 'twin_braids') {
    const sides = style === 'twin_braids' ? [-1, 1] : [0];
    for (const s of sides) for (let k = 0; k < 7; k++) add(new THREE.SphereGeometry(dims.hw * 0.17, 8, 6), s * hr.x * 0.75, -dims.hh * 0.3 - k * dims.hw * 0.24, hr.z * (s ? 0.3 : 0.95));
  }
  if (style === 'messy' || style === 'shaggy' || style === 'curly_top') {
    const r = rng(app.seed || 9);
    for (let k = 0; k < 10; k++) {
      const a = r() * Math.PI * 2, e = r() * 0.9;
      const m = add(new THREE.BoxGeometry(dims.hw * 0.25, dims.hw * 0.25, dims.hw * 0.25), Math.cos(a) * hr.x * 0.8 * (1 - e * 0.5), hr.y * (0.55 + e * 0.4), Math.sin(a) * hr.z * 0.8 * (1 - e * 0.5));
      m.rotation.set(r() * 3, r() * 3, r() * 3);
    }
  }
  // facial hair
  const fh = hs.facial;
  if (fh && fh !== 'none' && fh !== 'stubble') {
    if (fh === 'full_beard' || fh === 'short_beard') {
      const g = new THREE.SphereGeometry(1, 16, 12, Math.PI * 1.15, Math.PI * 0.7, Math.PI * 0.55, Math.PI * 0.4);
      const m = add(g, 0, -dims.hh * 0.05, 0);
      m.scale.set(dims.hw * 1.04, dims.hh * (fh === 'full_beard' ? 1.18 : 1.05), dims.hd * 1.08);
    }
    if (fh === 'moustache' || fh === 'full_beard' || fh === 'goatee' || fh === 'short_beard') add(new THREE.BoxGeometry(dims.hw * 0.5, dims.hh * 0.06, dims.hw * 0.1), 0, -dims.hh * 0.34, -dims.hd * 0.97);
    if (fh === 'goatee') add(new THREE.BoxGeometry(dims.hw * 0.25, dims.hh * 0.22, dims.hw * 0.14), 0, -dims.hh * 0.72, -dims.hd * 0.78);
    if (fh === 'mutton_chops') for (const s of [-1, 1]) add(new THREE.BoxGeometry(dims.hw * 0.22, dims.hh * 0.45, dims.hw * 0.25), s * dims.hw * 0.86, -dims.hh * 0.3, -dims.hd * 0.35);
  }
  return grp;
}

// ----------------------------------------------------------------------------- the person
export class HumanModel {
  constructor(app, opts = {}) {
    this.group = new THREE.Group();
    this.opts = opts;
    this.t = Math.random() * 10;
    this.phase = 0;
    this.blinkT = 2 + Math.random() * 3;
    this.blink = 0;
    this.expr = 'neutral';
    this.exprI = 0;
    this.cur = {};
    this.mouthOpen = 0;
    this.talkT = 0;
    this.headYaw = 0; this.headPitch = 0;
    this.eyeYaw = 0; this.eyePitch = 0;
    this.lightF = 1;
    this.build(app);
  }

  dispose() {
    this.group.traverse((o) => {
      if (o.geometry) o.geometry.dispose();
      if (o.material) { const ms = Array.isArray(o.material) ? o.material : [o.material]; for (const m of ms) { if (m.map && !m.map.isShared) m.map.dispose(); m.dispose(); } }
    });
    if (this.group.parent) this.group.parent.remove(this.group);
  }

  build(app) {
    // clear old
    for (const ch of [...this.group.children]) { this.group.remove(ch); }
    this.app = app;
    const H = clamp(app.h || 1.7, 0.45, 2.3);
    const age = app.age ?? 30;
    const child = clamp(age / 18);
    const face = app.face || {};
    const fat = clamp(app.fat ?? 0.2, 0.05, 0.6);
    const build = app.build || 0;
    const headH = H * lerp(0.205, 0.138, child);
    const legLen = H * lerp(0.39, 0.47, child) * (1 + (face.leg_ratio || 0) * 0.03);
    const neckLen = H * 0.04 * (1 + (face.neck || 0) * 0.12);
    const T = H - legLen - neckLen - headH * 0.92;
    const shoulderW = H * 0.24 * (1 + (face.shoulders || 0) * 0.07) * lerp(0.82, 1, child) * (1 + build * 0.03);
    const hipW = H * 0.18 * (1 + (face.hips || 0) * 0.08) * (1 + fat * 0.3);
    const bulk = (1 + (fat - 0.2) * 1.3 + build * 0.07) * lerp(0.85, 1, child);
    const d = this.dims = {
      H, headH, legLen, neckLen, T, shoulderW, hipW, bulk, child,
      hw: headH * 0.39 * (1 + (face.face_w || 0) * 0.05), hh: headH * 0.5, hd: headH * 0.46,
      uarm: H * 0.172, farm: H * 0.148, thigh: legLen * 0.5, shin: legLen * 0.44, foot: legLen * 0.06,
      armR: H * 0.027 * bulk, legR: H * 0.042 * bulk,
    };
    this.paint = paintBody(app);
    const bodyMat = new THREE.MeshLambertMaterial({ map: this.paint.texture });
    this.bodyMat = bodyMat;
    const skin = hexToRgb(app.skin || '#d8b090');
    this.skin = skin;
    // skeleton
    const J = (name, parent, x = 0, y = 0, z = 0) => { const o = new THREE.Object3D(); o.name = name; o.position.set(x, y, z); parent.add(o); return o; };
    this.root = J('root', this.group);
    const j = this.j = {};
    j.hips = J('hips', this.root, 0, legLen, 0);
    j.spine = J('spine', j.hips, 0, 0.0, 0);
    j.chest = J('chest', j.spine, 0, T * 0.5, 0);
    j.neck = J('neck', j.chest, 0, T * 0.5, 0);
    j.head = J('head', j.neck, 0, neckLen, 0);
    // torso mesh: lathe from the crotch to the neck base, spine pivot at the hips
    const torso = new THREE.Mesh(torsoGeo({ T, hipW, shoulderW, fat, bust: clamp(face.bust || 0, 0, 1.5) * child, depth: 0.62 + fat * 0.45 + build * 0.03, waist: 1 - (face.hips || 0) * 0.03 + fat * 0.25 }), bodyMat);
    torso.position.y = -T * 0.0;
    j.spine.add(torso);
    // the torso is split visually at the chest pivot by rotating the whole lathe with the spine; chest rotates arms/neck
    const neckM = new THREE.Mesh(limbGeo(H * 0.03 * (1 + fat * 0.4), neckLen + 0.03, R.neck), bodyMat);
    neckM.position.y = neckLen + 0.01;
    j.neck.add(neckM);
    // head
    this.faceTex = paintFace(app, 'neutral', 0);
    const headMat = new THREE.MeshLambertMaterial({ map: this.faceTex });
    this.headMat = headMat;
    const head = new THREE.Mesh(headGeo(d, face), headMat);
    head.position.y = d.hh * 0.92;
    j.head.add(head);
    this.headMesh = head;
    const hy = d.hh * 0.92;
    // ears
    const earMat = new THREE.MeshLambertMaterial({ color: new THREE.Color(...shade(skin, 0.95).map((v) => v / 255)) });
    for (const s of [-1, 1]) {
      const ear = new THREE.Mesh(new THREE.SphereGeometry(1, 8, 6), earMat);
      ear.scale.set(d.hw * 0.12, d.hh * 0.26 * (1 + (face.ears || 0) * 0.1), d.hd * 0.2);
      ear.position.set(s * d.hw * 0.98, hy - d.hh * 0.05, d.hd * 0.05);
      j.head.add(ear);
    }
    // nose
    const nose = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), earMat);
    nose.scale.set(d.hw * 0.2 * (1 + (face.nose_w || 0) * 0.15), d.hh * 0.28 * (1 + (face.nose_len || 0) * 0.12), d.hd * 0.16);
    nose.position.set(0, hy - d.hh * 0.12, -d.hd * 1.0);
    nose.rotation.x = -0.25;
    j.head.add(nose);
    // eyes, lids and brows
    const eyeR = d.hh * 0.17 * (1 + (face.eye_size || 0) * 0.06);
    const gap = d.hw * 0.38 * (1 + (face.eye_gap || 0) * 0.06);
    const eyeY = hy + d.hh * 0.08;
    const eyeTex = eyeTexture(app.eye || '#5a3a22');
    this.eyes = [];
    this.lids = [];
    this.brows = [];
    const lidMat = new THREE.MeshLambertMaterial({ color: new THREE.Color(...shade(skin, 0.93).map((v) => v / 255)), side: THREE.DoubleSide });
    const browMat = new THREE.MeshLambertMaterial({ color: new THREE.Color(...shade(hexToRgb(app.hair || '#3a2a1a'), 0.85).map((v) => v / 255)) });
    for (const s of [-1, 1]) {
      const pivot = J('eye', j.head, s * gap, eyeY, -d.hd * 0.78);
      const eye = new THREE.Mesh(new THREE.SphereGeometry(eyeR, 14, 10), new THREE.MeshBasicMaterial({ map: eyeTex }));
      pivot.add(eye);
      pivot.rotation.z = s * (face.eye_tilt || 0) * 0.08;
      this.eyes.push(pivot);
      const lid = new THREE.Mesh(new THREE.SphereGeometry(eyeR * 1.12, 12, 6, 0, Math.PI * 2, 0, Math.PI / 2), lidMat);
      const lidPivot = J('lid', j.head, s * gap, eyeY, -d.hd * 0.78);
      lidPivot.add(lid);
      this.lids.push(lidPivot);
      const brow = new THREE.Mesh(new THREE.BoxGeometry(eyeR * 2.8, eyeR * 0.62 * (1 + (face.brow || 0) * 0.15), eyeR * 0.7), browMat);
      brow.position.set(s * gap, eyeY + eyeR * 1.7, -d.hd * 0.9);
      j.head.add(brow);
      brow.userData.side = s;
      brow.userData.base = brow.position.clone();
      this.brows.push(brow);
    }
    // mouth: a small canvas on a plane
    this.mouthCanvas = document.createElement('canvas');
    this.mouthCanvas.width = 64; this.mouthCanvas.height = 32;
    this.mouthTex = new THREE.CanvasTexture(this.mouthCanvas);
    this.mouthTex.colorSpace = THREE.SRGBColorSpace;
    const mouth = new THREE.Mesh(new THREE.PlaneGeometry(d.hw * 0.95 * (1 + (face.lips || 0) * 0.08), d.hw * 0.475), new THREE.MeshBasicMaterial({ map: this.mouthTex, transparent: true, depthWrite: false }));
    mouth.position.set(0, hy - d.hh * 0.42, -d.hd * 0.94);
    mouth.rotation.y = Math.PI;
    mouth.rotation.x = 0.12;
    j.head.add(mouth);
    this.mouth = mouth;
    this.lip = app.makeup ? [170, 40, 60] : mix(shade(skin, 0.75), [170, 80, 80], 0.35);
    this._drawMouth();
    // hair
    this.hairMat = new THREE.MeshLambertMaterial({ map: hairTexture(app.hair || '#3a2a1a', app.hairtex, app.seed) });
    const hair = buildHair(app, d, this.hairMat);
    hair.position.y = hy;
    j.head.add(hair);
    this.hair = hair;
    // arms
    const sh = shoulderW * 0.5;
    for (const s of ['L', 'R']) {
      const sx = s === 'L' ? -1 : 1;
      const shoulder = J('shoulder' + s, j.chest, sx * sh, T * 0.42, 0.0);
      shoulder.rotation.order = 'ZXY';     // twist about the upper arm first, then flex forward, then raise sideways
      const uarm = new THREE.Mesh(limbGeo(d.armR * 1.1, d.uarm, R['uarm' + s], d.armR * 0.95), bodyMat);
      shoulder.add(uarm);
      const elbow = J('elbow' + s, shoulder, 0, -d.uarm, 0);
      const farm = new THREE.Mesh(limbGeo(d.armR * 0.95, d.farm, R['farm' + s], d.armR * 0.75), bodyMat);
      elbow.add(farm);
      const wrist = J('wrist' + s, elbow, 0, -d.farm, 0);
      const hand = new THREE.Mesh(boxGeo(d.armR * 1.5, H * 0.075, d.armR * 0.8, R['hand' + s], -H * 0.0375), bodyMat);
      wrist.add(hand);
      const thumb = new THREE.Mesh(boxGeo(d.armR * 0.45, H * 0.035, d.armR * 0.45, R['hand' + s], -H * 0.017), bodyMat);
      thumb.position.set(0, -H * 0.01, -d.armR * 0.6);
      thumb.rotation.x = 0.4;
      wrist.add(thumb);
      const grip = J('grip' + s, wrist, 0, -H * 0.055, -d.armR * 0.2);
      j['shoulder' + s] = shoulder; j['elbow' + s] = elbow; j['wrist' + s] = wrist; j['grip' + s] = grip;
      if (this.paint.info.puff) {
        const puff = new THREE.Mesh(new THREE.SphereGeometry(d.armR * 1.8, 10, 8), new THREE.MeshLambertMaterial({ color: new THREE.Color(...this.paint.info.puff.map((v) => v / 255)) }));
        puff.position.y = -d.armR * 0.5;
        shoulder.add(puff);
      }
    }
    // legs
    for (const s of ['L', 'R']) {
      const sx = s === 'L' ? -1 : 1;
      const hip = J('hip' + s, j.hips, sx * hipW * 0.24, -T * 0.01, 0);
      const thigh = new THREE.Mesh(limbGeo(d.legR * 1.12, d.thigh, R['thigh' + s], d.legR * 0.85), bodyMat);
      hip.add(thigh);
      const knee = J('knee' + s, hip, 0, -d.thigh, 0);
      const shin = new THREE.Mesh(limbGeo(d.legR * 0.85, d.shin, R['shin' + s], d.legR * 0.6), bodyMat);
      knee.add(shin);
      const ankle = J('ankle' + s, knee, 0, -d.shin, 0);
      const foot = new THREE.Mesh(boxGeo(d.legR * 1.3, d.foot * 1.25, H * 0.15, R['foot' + s], 0), bodyMat);
      foot.position.set(0, -d.foot * 0.45, -H * 0.04);
      ankle.add(foot);
      j['hip' + s] = hip; j['knee' + s] = knee; j['ankle' + s] = ankle;
    }
    // skirts, coat tails and cloaks hang from the hips
    const info = this.paint.info;
    const skirtOf = (sk) => {
      const len = d.legLen * sk.len;
      const g = new THREE.CylinderGeometry(hipW * 0.55, hipW * 0.5 * sk.flare + len * 0.18 * (sk.flare - 1), len, 18, 3, true);
      g.translate(0, -len / 2, 0);
      const c = document.createElement('canvas'); c.width = 64; c.height = 64;
      const gg = c.getContext('2d'); gg.fillStyle = css(sk.col); gg.fillRect(0, 0, 64, 64);
      if (sk.pat && sk.pat !== 'solid') pattern(gg, [0, 0, 64, 64], 0, 1, sk.pat, sk.col, sk.col2 || [40, 40, 40], sk.seed);
      wear(gg, [0, 0, 64, 64], 0, 1, sk.q, sk.seed, this.skin);
      gg.fillStyle = 'rgba(0,0,0,0.15)'; for (let x = 0; x < 64; x += 8) gg.fillRect(x, 0, 2, 64);
      const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace;
      const m = new THREE.Mesh(g, new THREE.MeshLambertMaterial({ map: t, side: THREE.DoubleSide }));
      m.scale.z = 0.62 + fat * 0.45;
      m.position.y = T * 0.12;
      return m;
    };
    if (info.skirt) { this.skirt = skirtOf(info.skirt); j.hips.add(this.skirt); }
    if (info.coat) { this.coat = skirtOf({ col: info.coat.col, len: info.coat.len, flare: 1.25, q: info.coat.q, seed: info.coat.seed }); j.hips.add(this.coat); this.coat.position.y = T * 0.18; }
    if (info.cloak) {
      const len = H * info.cloak.len;
      const g = new THREE.CylinderGeometry(shoulderW * 0.5, shoulderW * 0.75, len, 14, 2, true, Math.PI * 0.6, Math.PI * 0.8);
      g.translate(0, -len / 2, 0);
      const m = new THREE.Mesh(g, new THREE.MeshLambertMaterial({ color: new THREE.Color(...info.cloak.col.map((v) => v / 255)), side: THREE.DoubleSide }));
      m.position.set(0, T * 0.47, 0);
      m.scale.z = 0.8;
      j.chest.add(m);
      this.cloak = m;
    }
    // hat
    const hat = app.outfit && app.outfit.hat;
    if (hat) this._hat(hat, d, hy);
    const fc = app.outfit && app.outfit.face;
    if (fc) this._faceItem(fc, d, eyeY, gap, eyeR);
    // held item slot
    this.heldKey = null;
    this.heldMesh = null;
    this.group.traverse((o) => { if (o.isMesh) { o.castShadow = false; o.receiveShadow = false; } });
    this.materials = [];
    this.group.traverse((o) => { if (o.isMesh && o.material && o.material.color) this.materials.push(o.material); });
    this._baseColors = this.materials.map((m) => m.color.clone());
  }

  _hat(inst, d, hy) {
    const t = templ(inst) || { shape: {} };
    const s = t.shape || {};
    const col = new THREE.Color(...hexToRgb(inst.col || '#444').map((v) => v / 255));
    const col2 = new THREE.Color(...hexToRgb(inst.col2 || '#222').map((v) => v / 255));
    const m = new THREE.MeshLambertMaterial({ color: col });
    const grp = new THREE.Group();
    const r = d.hw * 1.08;
    const st = s.style;
    const add = (geo, y, mat = m) => { const me = new THREE.Mesh(geo, mat); me.position.y = y; grp.add(me); return me; };
    if (st === 'top') { add(new THREE.CylinderGeometry(r * 0.9, r * 0.95, d.hh * 1.3, 16), d.hh * 1.25); add(new THREE.CylinderGeometry(r * 1.6, r * 1.6, d.hh * 0.06, 20), d.hh * 0.62); add(new THREE.CylinderGeometry(r * 0.96, r * 0.96, d.hh * 0.18, 16), d.hh * 0.75, new THREE.MeshLambertMaterial({ color: col2 })); }
    else if (st === 'wide' || st === 'straw') { add(new THREE.CylinderGeometry(r * 2.0, r * 2.1, d.hh * 0.05, 22), d.hh * 0.55); add(new THREE.CylinderGeometry(r * 0.8, r * 1.0, d.hh * 0.6, 16), d.hh * 0.82); }
    else if (st === 'beanie' || st === 'toque' || st === 'fur') { const b = add(new THREE.SphereGeometry(r * 1.02, 16, 10, 0, Math.PI * 2, 0, Math.PI * 0.55), d.hh * 0.18); b.scale.y = 1.1; if (st === 'toque') add(new THREE.SphereGeometry(r * 0.25, 8, 6), d.hh * 1.25, new THREE.MeshLambertMaterial({ color: col2 })); }
    else if (st === 'hardhat' || st === 'helmet') { add(new THREE.SphereGeometry(r * 1.08, 16, 10, 0, Math.PI * 2, 0, Math.PI * 0.5), d.hh * 0.2); add(new THREE.CylinderGeometry(r * 1.3, r * 1.3, d.hh * 0.05, 18), d.hh * 0.2); }
    else if (st === 'circlet') { const tor = add(new THREE.TorusGeometry(r * 1.0, r * 0.06, 6, 20), d.hh * 0.45, new THREE.MeshLambertMaterial({ color: 0xd8b040, emissive: 0x332200 })); tor.rotation.x = Math.PI / 2; }
    else if (st === 'hood') { const hd = add(new THREE.SphereGeometry(r * 1.18, 16, 10, Math.PI * 0.15, Math.PI * 1.7, 0, Math.PI * 0.75), 0.0); hd.material.side = THREE.DoubleSide; if (this.hair) this.hair.visible = false; }
    else if (st === 'scarf') { const sc = add(new THREE.SphereGeometry(r * 1.1, 16, 10, 0, Math.PI * 2, 0, Math.PI * 0.6), d.hh * 0.05); sc.material.side = THREE.DoubleSide; }
    else { const cap = add(new THREE.SphereGeometry(r * 1.03, 16, 10, 0, Math.PI * 2, 0, Math.PI * 0.5), d.hh * 0.3); const visor = add(new THREE.BoxGeometry(r * 1.2, d.hh * 0.04, r * 0.9), d.hh * 0.32); visor.position.z = -r * 1.0; }
    grp.position.y = hy;
    this.j.head.add(grp);
    this.hatMesh = grp;
  }

  _faceItem(inst, d, eyeY, gap, eyeR) {
    const t = templ(inst) || { shape: {} };
    const s = t.shape || {};
    const col = new THREE.Color(...hexToRgb(inst.col || '#222').map((v) => v / 255));
    const grp = new THREE.Group();
    const mat = new THREE.MeshLambertMaterial({ color: col });
    if (s.kind === 'glasses' || s.kind === 'goggles') {
      for (const sx of [-1, 1]) {
        const ring = new THREE.Mesh(new THREE.TorusGeometry(eyeR * 1.35, eyeR * 0.18, 6, 16), mat);
        ring.position.set(sx * gap, eyeY, -d.hd * 0.98);
        grp.add(ring);
        if (s.frame === 'shades' || s.kind === 'goggles') {
          const lens = new THREE.Mesh(new THREE.CircleGeometry(eyeR * 1.3, 14), new THREE.MeshBasicMaterial({ color: s.kind === 'goggles' ? 0x88aa88 : 0x101014, transparent: true, opacity: 0.85 }));
          lens.position.set(sx * gap, eyeY, -d.hd * 0.99); lens.rotation.y = Math.PI; grp.add(lens);
        }
      }
      const bridge = new THREE.Mesh(new THREE.BoxGeometry(gap * 0.7, eyeR * 0.2, eyeR * 0.2), mat);
      bridge.position.set(0, eyeY + eyeR * 0.3, -d.hd * 0.99); grp.add(bridge);
    } else if (s.kind === 'eyepatch') {
      const p = new THREE.Mesh(new THREE.CircleGeometry(eyeR * 1.5, 12), new THREE.MeshLambertMaterial({ color: 0x111111, side: THREE.DoubleSide }));
      p.position.set(gap, eyeY, -d.hd * 0.97); grp.add(p);
    } else if (s.kind === 'monocle') {
      const ring = new THREE.Mesh(new THREE.TorusGeometry(eyeR * 1.35, eyeR * 0.14, 6, 16), new THREE.MeshLambertMaterial({ color: 0xd8b040 }));
      ring.position.set(gap, eyeY, -d.hd * 0.98); grp.add(ring);
    } else if (s.kind === 'scarf') {
      const sc = new THREE.Mesh(new THREE.CylinderGeometry(d.hw * 0.75, d.hw * 0.8, d.hh * 0.45, 14, 1, true), new THREE.MeshLambertMaterial({ color: col, side: THREE.DoubleSide }));
      sc.position.set(0, -d.hh * 0.05, 0); grp.add(sc);
    }
    this.j.head.add(grp);
    this.faceItem = grp;
  }

  setHeld(k) {
    if (k === this.heldKey) return;
    this.heldKey = k;
    if (this.heldMesh) { this.heldMesh.parent && this.heldMesh.parent.remove(this.heldMesh); this.heldMesh.traverse((o) => { if (o.geometry) o.geometry.dispose(); }); this.heldMesh = null; }
    if (!k) return;
    this.heldMesh = makeItemMesh({ k, n: 1 }, this.dims.H * 0.28);
    this.heldMesh.rotation.set(-Math.PI / 2 + 0.3, 0, 0);
    this.j.gripR.add(this.heldMesh);
  }

  _drawMouth() {
    const g = this.mouthCanvas.getContext('2d');
    paintMouth(g, this.expr, this.mouthOpen, this.lip);
    this.mouthTex.needsUpdate = true;
  }

  setLight(f) {
    if (Math.abs(f - this.lightF) < 0.02) return;
    this.lightF = f;
    for (let i = 0; i < this.materials.length; i++) {
      const m = this.materials[i];
      m.color.copy(this._baseColors[i]).multiplyScalar(f);
    }
  }

  // ------------------------------------------------------------------ animation
  // s: {anim, pose, expr:[name,i], look:[x,y,z]|['yaw',v]|null, held, crouch, duck, sit, sleep, dead, uncon, speech, speed, yaw, pos}
  update(dt, s, ctx = {}) {
    this.t += dt;
    const d = this.dims;
    const anim = s.dead || s.uncon ? 'down' : (s.anim || 'idle');
    const speed = s.speed || 0;
    const moving = speed > 0.25;
    // gait phase
    const stride = d.legLen * 1.15;
    this.phase += dt * speed / stride * Math.PI;
    const p = {};       // target joint angles
    const w = Math.sin(this.phase), wc = Math.cos(this.phase);
    let hipsY = d.legLen, lean = 0, bob = 0;
    const breathe = Math.sin(this.t * 1.7) * 0.015;
    p.chestX = breathe; p.spineX = 0; p.spineZ = 0; p.chestY = 0;
    p.shLX = 0.03; p.shLZ = -0.13; p.shRX = 0.03; p.shRZ = 0.13; p.elL = 0.18; p.elR = 0.18; p.wrL = 0; p.wrR = 0;
    p.shLY = 0; p.shRY = 0;
    p.hipLX = 0; p.hipRX = 0; p.knL = 0; p.knR = 0; p.anL = 0; p.anR = 0; p.hipLZ = 0; p.hipRZ = 0;
    // standing at rest: slow weight shifts (contrapposto), breathing in the shoulders, small fidgets
    const still = !moving && !s.sit && !s.sleep && !s.dead && !s.uncon && (anim === 'idle' || anim === 'talk' || anim === 'stand_guard');
    let hipsTilt = 0;
    if (still) {
      const w8 = Math.sin(this.t * 0.35 + (this.dims.H * 10));
      hipsTilt = w8 * 0.035;
      p.spineZ = -w8 * 0.03;
      if (w8 > 0) { p.knL = -0.12 * w8; p.anL = 0.08 * w8; } else { p.knR = 0.12 * w8; p.anR = -0.08 * w8; }
      p.shLZ -= breathe * 0.6; p.shRZ += breathe * 0.6;
      this.fidgetT = (this.fidgetT ?? 4 + Math.random() * 6) - dt;
      if (this.fidgetT <= 0) { this.fidget = { kind: ['look', 'face', 'clothes', 'stretch', 'shift'][Math.floor(Math.random() * 5)], t: 0 }; this.fidgetT = 7 + Math.random() * 9; }
      const f = this.fidget;
      if (f) {
        f.t += dt;
        const k = Math.sin(Math.min(1, f.t / 1.6) * Math.PI);
        if (f.kind === 'look') p.headY = Math.sin(f.t * 2.2) * 0.7 * k;
        else if (f.kind === 'face') { p.shRX = 0.03 + 0.9 * k; p.shRY = 0.7 * k; p.shRZ = 0.13; p.elR = 0.18 + 2.1 * k; }
        else if (f.kind === 'clothes') { p.shLX = 0.03 + 0.35 * k; p.shRX = 0.03 + 0.35 * k; p.shLY = -0.9 * k; p.shRY = 0.9 * k; p.elL = 0.18 + 1.3 * k; p.elR = 0.18 + 1.3 * k; p.headX = 0.3 * k; }
        else if (f.kind === 'stretch') { p.shLZ = -0.13 - 0.9 * k; p.shRZ = 0.13 + 0.9 * k; p.chestX = -0.12 * k; }
        else if (f.kind === 'shift') { hipsTilt += 0.05 * k; }
        if (f.t > 1.6) this.fidget = null;
      }
    } else this.fidget = null;
    let lieDown = 0;
    if (moving && !s.sit && anim !== 'down' && anim !== 'sleep') {
      const run = speed > 3.2;
      const A = run ? 0.75 : clamp(speed / 3, 0.2, 0.48);
      p.hipLX = w * A; p.hipRX = -w * A;
      p.knL = -Math.max(0, -wc) * (run ? 1.3 : 0.75) - 0.05; p.knR = -Math.max(0, wc) * (run ? 1.3 : 0.75) - 0.05;
      p.anL = Math.max(0, w) * 0.2; p.anR = Math.max(0, -w) * 0.2;
      p.shLX = -w * A * 0.85; p.shRX = w * A * 0.85;
      p.elL = 0.25 + (run ? 0.9 : 0.2) + Math.max(0, -w) * 0.3; p.elR = 0.25 + (run ? 0.9 : 0.2) + Math.max(0, w) * 0.3;
      bob = Math.abs(wc) * (run ? 0.05 : 0.025);
      lean = run ? 0.18 : 0.04;
      p.chestY = w * 0.06;
    }
    // activities
    const swing = (f, a) => Math.sin(this.t * f) * a;
    switch (anim) {
      case 'hammer': case 'chop': case 'mine': case 'build':
        p.shRX = 1.4 + swing(5, 0.7); p.elR = 0.6 + swing(5, 0.4); p.shLX = 0.6; p.elL = 0.8; lean = 0.15; break;
      case 'saw': p.shRX = 0.9 + swing(4, 0.25); p.elR = 1.0 + swing(4, 0.5); p.shLX = 0.7; p.elL = 0.9; lean = 0.25; break;
      case 'knead': case 'press': case 'farm':
        p.shLX = 0.9 + swing(3, 0.2); p.shRX = 0.9 + swing(3, 0.2); p.elL = 0.7; p.elR = 0.7; lean = 0.35 + swing(3, 0.05); break;
      case 'weave': case 'sew': case 'type': case 'write': case 'examine':
        p.shLX = 0.7; p.shRX = 0.7; p.elL = 1.1 + swing(6, 0.1); p.elR = 1.1 + swing(7, 0.1); lean = 0.18; break;
      case 'serve': case 'reach': p.shRX = 1.2 + swing(2, 0.2); p.elR = 0.3; break;
      case 'lecture': case 'preach': case 'talk':
        p.shRX = 0.5 + swing(2.3, 0.3); p.elR = 1.0 + swing(3.1, 0.3); p.shRZ = 0.2; p.shLX = 0.3 + swing(1.7, 0.2); p.elL = 0.6; break;
      case 'play_music': p.shLX = 0.9; p.shLY = -0.6; p.shLZ = -0.35; p.elL = 1.5; p.shRX = 0.5; p.shRY = 0.7; p.elR = 1.4 + swing(8, 0.2); break;
      case 'eat': case 'drink': { const k = (Math.sin(this.t * 1.6) + 1) / 2; p.shRX = 0.45 + k * 0.35; p.shRY = 0.55; p.shRZ = 0.05; p.elR = 1.5 + k * 0.85; p.chestX = 0.05; break; }
      case 'wash': p.shLX = 0.9; p.shRX = 0.9; p.elL = 1.0 + swing(5, 0.4); p.elR = 1.0 - swing(5, 0.4); lean = 0.3; break;
      case 'dress': p.shLX = 1.3 + swing(2, 0.3); p.shRX = 1.3 - swing(2, 0.3); p.shLY = -0.8; p.shRY = 0.8; p.elL = 1.6; p.elR = 1.6; break;
      case 'pray': p.shLX = 0.55; p.shRX = 0.55; p.shLY = -0.95; p.shRY = 0.95; p.shLZ = 0.05; p.shRZ = -0.05; p.elL = 1.75; p.elR = 1.75; p.headX = 0.35; break;
      case 'stand_guard': p.shLZ = -0.05; p.shRZ = 0.05; p.chestX = -0.04; break;
      case 'look_around': p.headY = Math.sin(this.t * 0.8) * 0.9; break;
      case 'look_down': p.headX = 0.5; break;
      case 'embrace': p.shLX = 1.3; p.shRX = 1.3; p.shLY = -0.9; p.shRY = 0.9; p.shLZ = -0.2; p.shRZ = 0.2; p.elL = 1.3; p.elR = 1.3; break;
      case 'fight_stance': p.shLX = 1.0; p.shRX = 0.8; p.shLY = -0.6; p.shRY = 0.5; p.elL = 1.9; p.elR = 2.0; p.knL = -0.35; p.knR = -0.35; p.hipLX = 0.25; p.hipRX = 0.25; hipsY -= 0.08; lean = 0.1; break;
      case 'vomit': lean = 0.8; p.shLX = 0.4; p.shRX = 0.4; break;
      case 'jump': p.hipLX = 0.6; p.hipRX = 0.6; p.knL = -1.0; p.knR = -1.0; p.shLX = -0.4; p.shRX = -0.4; break;
      case 'faint': case 'down': case 'unconscious': case 'dead': lieDown = 1; break;
      case 'sleep': lieDown = s.sit ? 0 : 1; break;
      case 'crouch': case 'sneak': hipsY -= d.legLen * 0.28; p.hipLX += 0.9; p.hipRX += 0.9; p.knL -= 1.5; p.knR -= 1.5; p.anL += 0.6; p.anR += 0.6; lean += 0.35; break;
      default: break;
    }
    // poses
    switch (s.pose) {
      case 'hands_on_hips': p.shLZ = -0.62; p.shRZ = 0.62; p.shLX = -0.18; p.shRX = -0.18; p.shLY = -1.45; p.shRY = 1.45; p.elL = 1.55; p.elR = 1.55; p.wrL = 0.2; p.wrR = 0.2; break;
      case 'arms_crossed': p.shLX = 0.42; p.shRX = 0.42; p.shLY = -1.25; p.shRY = 1.25; p.shLZ = 0.0; p.shRZ = 0.0; p.elL = 1.95; p.elR = 1.85; break;
      case 'cover_body': p.shLX = 0.45; p.shLY = -1.25; p.shLZ = 0.05; p.elL = 1.95; p.shRX = 0.3; p.shRY = 1.1; p.shRZ = -0.05; p.elR = 1.2; lean = 0.25; p.headX = 0.35; break;
      case 'cower': p.shLX = 1.35; p.shRX = 1.35; p.shLY = -0.7; p.shRY = 0.7; p.shLZ = 0.1; p.shRZ = -0.1; p.elL = 2.1; p.elR = 2.1; lean = 0.4; hipsY -= 0.2; p.knL -= 0.6; p.knR -= 0.6; p.hipLX += 0.4; p.hipRX += 0.4; p.headX = 0.4; break;
      case 'hands_on_counter': p.shLX = 0.65; p.shRX = 0.65; p.shLY = -0.3; p.shRY = 0.3; p.elL = 0.45; p.elR = 0.45; lean = 0.12; break;
      default: break;
    }
    if (s.crouch || s.duck) { hipsY -= d.legLen * (s.duck ? 0.15 : 0.25); p.hipLX += 0.7; p.hipRX += 0.7; p.knL -= 1.2; p.knR -= 1.2; p.anL += 0.45; p.anR += 0.45; lean += 0.3; }
    if (s.sit && !lieDown) {
      hipsY = 0.04; p.hipLX = 1.5; p.hipRX = 1.5; p.knL = -1.45; p.knR = -1.45; p.anL = 0; p.anR = 0;
      if (anim === 'idle' || anim === 'sit') { p.shLX = 0.35; p.shRX = 0.35; p.elL = 0.7; p.elR = 0.7; }
    }
    if (s.held && !['hammer', 'chop', 'mine', 'saw', 'build', 'eat', 'drink', 'play_music'].includes(anim) && !s.pose) {
      p.elR = Math.max(p.elR, 0.7); p.shRX = Math.max(p.shRX, 0.25);
    }
    // ---- foot planting: bend the leg that stands on a higher surface (stairs, slabs)
    if (!moving && !lieDown && !s.sit && ctx.ground) {
      const gl = ctx.ground(-1), gr = ctx.ground(1);
      for (const [side, gh] of [['L', gl], ['R', gr]]) {
        if (gh > 0.02 && gh < 0.6) {
          const L1 = d.thigh, L2 = d.shin;
          const D = clamp(L1 + L2 - gh, Math.abs(L1 - L2) + 0.01, L1 + L2 - 0.001);
          const kneeA = Math.PI - Math.acos(clamp((L1 * L1 + L2 * L2 - D * D) / (2 * L1 * L2), -1, 1));
          const hipA = Math.acos(clamp((L1 * L1 + D * D - L2 * L2) / (2 * L1 * D), -1, 1));
          p['hip' + side + 'X'] += hipA; p['kn' + side] -= kneeA; p['an' + side] += kneeA - hipA;
        }
      }
    }
    // ---- smoothing towards the targets
    const k = 1 - Math.exp(-dt * 12);
    const c = this.cur;
    for (const key in p) c[key] = c[key] === undefined ? p[key] : lerp(c[key], p[key], k);
    for (const key in c) if (!(key in p)) c[key] = lerp(c[key], 0, k);
    const j = this.j;
    c.lie = lerp(c.lie || 0, lieDown, 1 - Math.exp(-dt * 4));
    c.hipsY = lerp(c.hipsY ?? hipsY, hipsY - bob, k);
    c.lean = lerp(c.lean || 0, lean, k);
    j.hips.position.y = lerp(c.hipsY, d.H * 0.09, c.lie);
    this.root.rotation.x = -c.lie * Math.PI / 2 * (s.sleep ? 1 : 1);
    this.root.position.y = c.lie * 0.0;
    c.tilt = lerp(c.tilt || 0, hipsTilt, k);
    j.hips.rotation.z = c.tilt;
    j.spine.rotation.z = c.spineZ || 0;
    j.spine.rotation.x = c.lean * 0.6 + (c.spineX || 0);
    j.chest.rotation.x = c.lean * 0.4 + (c.chestX || 0);
    j.chest.rotation.y = c.chestY || 0;
    j.shoulderL.rotation.set(c.shLX, c.shLY || 0, c.shLZ); j.shoulderR.rotation.set(c.shRX, c.shRY || 0, c.shRZ);
    j.elbowL.rotation.x = c.elL; j.elbowR.rotation.x = c.elR;
    j.wristL.rotation.x = c.wrL || 0; j.wristR.rotation.x = c.wrR || 0;
    j.hipL.rotation.set(c.hipLX, 0, c.hipLZ || 0); j.hipR.rotation.set(c.hipRX, 0, c.hipRZ || 0);
    j.kneeL.rotation.x = c.knL; j.kneeR.rotation.x = c.knR;
    j.ankleL.rotation.x = c.anL; j.ankleR.rotation.x = c.anR;
    if (this.skirt) this.skirt.rotation.x = (c.hipLX + c.hipRX) * 0.25;
    if (this.coat) this.coat.rotation.x = Math.max(c.hipLX, c.hipRX) * 0.3;
    // ---- look-at with neck and head limits; the body is turned by the server when the target leaves the cone
    let tyaw = 0, tpitch = c.headX || 0;
    if (s.look && s.look[0] !== 'yaw' && ctx.worldPos) {
      const eye = ctx.worldPos.clone(); eye.y += d.H * 0.93;
      const dx = s.look[0] - eye.x, dy = s.look[1] - eye.y, dz = s.look[2] - eye.z;
      const yawTo = Math.atan2(-dx, -dz);
      tyaw = angleDiff(s.yaw || 0, yawTo);
      tpitch = Math.atan2(dy, Math.hypot(dx, dz));
    } else if (c.headY) tyaw = c.headY;
    const lim = 1.22;  // ~70 degrees
    const hy = clamp(tyaw, -lim, lim), hp = clamp(tpitch, -0.6, 0.5);
    this.headYaw = lerp(this.headYaw, hy, 1 - Math.exp(-dt * 6));
    this.headPitch = lerp(this.headPitch, hp, 1 - Math.exp(-dt * 6));
    j.neck.rotation.set(-this.headPitch * 0.35, this.headYaw * 0.4, 0);
    j.head.rotation.set(-this.headPitch * 0.65 + (c.lie > 0.5 ? 0 : 0), this.headYaw * 0.6, Math.sin(this.t * 0.7) * 0.02);
    const ey = clamp(tyaw - hy, -0.45, 0.45), ep = clamp(tpitch - hp, -0.35, 0.35);
    this.eyeYaw = lerp(this.eyeYaw, ey + Math.sin(this.t * 0.37) * 0.04, 1 - Math.exp(-dt * 18));
    this.eyePitch = lerp(this.eyePitch, ep, 1 - Math.exp(-dt * 18));
    for (const e of this.eyes) e.rotation.set(-this.eyePitch, this.eyeYaw, e.rotation.z);
    // ---- expression, blinking, speech
    const [en, ei] = s.expr || ['neutral', 0];
    const ex = EXPR[en] || EXPR.neutral;
    const closed = s.sleep || s.dead || s.uncon;
    this.blinkT -= dt;
    if (this.blinkT <= 0) { this.blink = 0.14; this.blinkT = 2 + Math.random() * 4.5; }
    this.blink = Math.max(0, this.blink - dt);
    const open = closed ? 0 : this.blink > 0 ? 0.05 : lerp(EXPR.neutral[3], ex[3], clamp(ei * 1.4));
    for (const l of this.lids) l.rotation.x = lerp(-0.75, 1.15, open);
    for (const b of this.brows) {
      const sd = b.userData.side;
      const raise = lerp(0, ex[0], clamp(ei * 1.3)) * this.dims.hh * 0.17;
      b.position.y = b.userData.base.y + raise;
      // the face looks down -z, so a positive z-rotation appears clockwise to someone facing the person
      b.rotation.z = -sd * (lerp(0, ex[1], clamp(ei * 1.3)) * 0.5 - lerp(0, ex[2], clamp(ei * 1.3)) * 0.62);
    }
    let mouthOpen = 0;
    if (s.speech && !closed) {
      this.talkT += dt;
      mouthOpen = (Math.sin(this.talkT * 17) * 0.5 + 0.5) * (Math.sin(this.talkT * 3.1) > -0.6 ? 0.7 : 0.05);
    } else this.talkT = 0;
    const exprKey = en + ':' + (Math.round(mouthOpen * 4) / 4);
    if (exprKey !== this._mouthKey && (!ctx.far)) {
      this._mouthKey = exprKey;
      this.expr = en;
      this.mouthOpen = mouthOpen;
      this._drawMouth();
    }
    const blush = en === 'blushing' || en === 'smitten' || en === 'ashamed' ? clamp(ei * 1.5) : 0;
    const fk = en + ':' + Math.round(blush * 3) + (en === 'crying' ? 'c' : '');
    if (fk !== this._faceKey && !ctx.far) {
      this._faceKey = fk;
      const old = this.faceTex;
      this.faceTex = paintFace(this.app, en, blush);
      this.headMat.map = this.faceTex;
      this.headMat.needsUpdate = true;
      if (old) old.dispose();
    }
    // hair sways with motion
    if (this.hair) for (const h of this.hair.children) if (h.userData.swing) h.rotation.x = 0.35 + Math.sin(this.t * 3 + this.phase) * 0.08 * (moving ? 1.5 : 0.3);
    this.setHeld(s.held || null);
  }
}

// ----------------------------------------------------------------------------- items in the world / in hand
const itemTexCache = new Map();
export function makeItemMesh(inst, size = 0.4) {
  const key = inst.k + ':' + (inst.col || '') + ':' + (inst.hue ?? '');
  let tex = itemTexCache.get(key);
  if (!tex) {
    const cv = itemCanvas(inst);
    tex = new THREE.CanvasTexture(cv);
    tex.magFilter = THREE.NearestFilter;
    tex.minFilter = THREE.NearestFilter;
    tex.colorSpace = THREE.SRGBColorSpace;
    tex.isShared = true;
    if (cv instanceof Image && !cv.complete) cv.onload = () => { tex.needsUpdate = true; };
    itemTexCache.set(key, tex);
  }
  const d = REG && REG.items[inst.k];
  const grp = new THREE.Group();
  if (d && d.block && d.sprite && d.sprite.t === 'block' && REG.blocks[d.block] && ['cube', 'station', 'slab', 'stairs', 'chest'].includes(REG.blocks[d.block].shape)) {
    const m = new THREE.Mesh(new THREE.BoxGeometry(size * 0.6, size * 0.6, size * 0.6), new THREE.MeshLambertMaterial({ map: tex }));
    grp.add(m);
    return grp;
  }
  const mat = new THREE.MeshLambertMaterial({ map: tex, transparent: true, alphaTest: 0.5, side: THREE.DoubleSide });
  for (let i = 0; i < 3; i++) {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(size, size), mat);
    m.position.z = (i - 1) * size * 0.022;
    grp.add(m);
  }
  return grp;
}

// ----------------------------------------------------------------------------- creatures
const BODY = {
  quadruped: { len: 1.25, legs: 4, legH: 0.45, neck: 0.25, head: 0.32, tail: 0.4 },
  small: { len: 1.0, legs: 4, legH: 0.3, neck: 0.05, head: 0.45, tail: 0.15 },
  bird: { len: 0.9, legs: 2, legH: 0.3, neck: 0.15, head: 0.35, tail: 0.3, wings: true },
  fish: { len: 1.6, legs: 0, legH: 0, neck: 0, head: 0.35, tail: 0.5 },
  insect: { len: 0.9, legs: 8, legH: 0.35, neck: 0, head: 0.35, tail: 0.25 },
  reptile: { len: 2.6, legs: 4, legH: 0.25, neck: 0.1, head: 0.45, tail: 1.2 },
};

export class CreatureModel {
  constructor(snap) {
    this.group = new THREE.Group();
    this.t = Math.random() * 10;
    this.phase = 0;
    this.sp = snap.sp;
    this.build(snap);
  }
  dispose() {
    this.group.traverse((o) => { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
    if (this.group.parent) this.group.parent.remove(this.group);
  }
  build(snap) {
    if (snap.model === 'biped') return this._biped(snap);
    const plan = BODY[snap.model] || BODY.quadruped;
    const sz = snap.size || 1;
    const H = (snap.h || 1) * sz, Wd = (snap.w || 0.4) * sz * 2;
    const coat = new THREE.Color(...hexToRgb(snap.coat || '#806040').map((v) => v / 255));
    const mat = new THREE.MeshLambertMaterial({ color: coat });
    const dark = new THREE.MeshLambertMaterial({ color: coat.clone().multiplyScalar(0.55) });
    if (snap.spots) {
      const c = document.createElement('canvas'); c.width = c.height = 32;
      const g = c.getContext('2d'); g.fillStyle = '#' + coat.getHexString(); g.fillRect(0, 0, 32, 32);
      const r = rng(snap.id || 'x');
      g.fillStyle = 'rgba(30,24,20,0.85)'; for (let k = 0; k < 7; k++) { g.beginPath(); g.ellipse(r() * 32, r() * 32, 2 + r() * 4, 2 + r() * 3, r() * 3, 0, 7); g.fill(); }
      if (snap.sp === 'cow') { g.fillStyle = '#f4f2ee'; for (let k = 0; k < 5; k++) { g.beginPath(); g.ellipse(r() * 32, r() * 32, 3 + r() * 5, 3 + r() * 4, r() * 3, 0, 7); g.fill(); } }
      const t = new THREE.CanvasTexture(c); t.magFilter = THREE.NearestFilter; t.colorSpace = THREE.SRGBColorSpace;
      mat.map = t; mat.color.set(0xffffff);
    }
    this.mat = mat;
    const legH = plan.legs ? H * plan.legH : 0;
    const bodyH = (H - legH) * (plan.model === 'fish' ? 1 : 0.62);
    const bodyL = Math.max(Wd, H * plan.len * 0.75);
    const root = new THREE.Group();
    this.group.add(root);
    this.root = root;
    const bodyGeo = snap.model === 'fish' || snap.model === 'bird' ? new THREE.SphereGeometry(1, 12, 10) : new THREE.BoxGeometry(1, 1, 1);
    const body = new THREE.Mesh(bodyGeo, mat);
    body.scale.set(Wd * (snap.model === 'fish' ? 0.35 : 0.5) * (bodyGeo.type === 'BoxGeometry' ? 2 : 1), bodyH * (bodyGeo.type === 'BoxGeometry' ? 1 : 0.5), bodyL * (bodyGeo.type === 'BoxGeometry' ? 1 : 0.5));
    const bodyY = legH + bodyH * 0.5;
    body.position.y = bodyY;
    root.add(body);
    this.body = body;
    // head on a neck pivot at the front (-z)
    const neck = new THREE.Object3D();
    neck.position.set(0, bodyY + bodyH * 0.25, -bodyL * 0.5);
    root.add(neck);
    const hs = H * plan.head * (snap.model === 'small' ? 0.8 : 0.6);
    const head = new THREE.Mesh(new THREE.BoxGeometry(hs * 0.8, hs * 0.75, hs * (snap.model === 'reptile' ? 2.2 : snap.model === 'bird' ? 0.8 : 1.15)), mat);
    head.position.set(0, H * plan.neck * 0.6, -hs * 0.45);
    neck.add(head);
    this.neck = neck; this.head = head;
    // eyes (glow for hostile night creatures)
    const eyeMat = snap.hostile ? new THREE.MeshBasicMaterial({ color: 0xff3020 }) : new THREE.MeshBasicMaterial({ color: 0x111111 });
    for (const s of [-1, 1]) { const e = new THREE.Mesh(new THREE.BoxGeometry(hs * 0.12, hs * 0.12, hs * 0.05), eyeMat); e.position.set(s * hs * 0.3, hs * 0.12, -hs * (snap.model === 'reptile' ? 0.7 : 0.45) - 0.005); head.add(e); }
    // ears / horns / beak / snout
    const sp = snap.sp;
    if (['wolf', 'fox', 'dog', 'cat', 'rabbit', 'jaguar', 'lion', 'rad_hound', 'scavenger_rat', 'horse', 'deer', 'goat', 'cow', 'pig', 'sheep', 'bear', 'polar_bear', 'camel'].includes(sp)) {
      const tall = sp === 'rabbit' ? 2.6 : ['fox', 'wolf', 'cat', 'jaguar', 'rad_hound'].includes(sp) ? 1.4 : 0.8;
      for (const s of [-1, 1]) { const ear = new THREE.Mesh(new THREE.BoxGeometry(hs * 0.18, hs * 0.3 * tall, hs * 0.08), mat); ear.position.set(s * hs * 0.28, hs * 0.45 + hs * 0.15 * tall, hs * 0.1); head.add(ear); }
    }
    if (['goat', 'cow', 'deer'].includes(sp) && (sp === 'deer' ? snap.sex !== 'f' : true)) {
      for (const s of [-1, 1]) { const horn = new THREE.Mesh(new THREE.ConeGeometry(hs * 0.07, hs * (sp === 'deer' ? 0.9 : 0.4), 5), new THREE.MeshLambertMaterial({ color: 0xd8ccb0 })); horn.position.set(s * hs * 0.2, hs * 0.6, hs * 0.05); horn.rotation.z = -s * 0.4; head.add(horn); }
    }
    if (snap.model === 'bird') { const beak = new THREE.Mesh(new THREE.ConeGeometry(hs * 0.15, hs * 0.5, 4), new THREE.MeshLambertMaterial({ color: sp === 'vulture' ? 0xc8b890 : 0xe8a030 })); beak.rotation.x = -Math.PI / 2; beak.position.set(0, -hs * 0.05, -hs * 0.6); head.add(beak); }
    if (sp === 'pig') { const sn = new THREE.Mesh(new THREE.BoxGeometry(hs * 0.4, hs * 0.3, hs * 0.1), new THREE.MeshLambertMaterial({ color: 0xe8a0a0 })); sn.position.set(0, -hs * 0.05, -hs * 0.6); head.add(sn); }
    // legs
    this.legs = [];
    const n = plan.legs;
    for (let i = 0; i < n; i++) {
      const pivot = new THREE.Object3D();
      let x, z;
      if (n === 4) { x = (i % 2 ? 1 : -1) * Wd * 0.32; z = (i < 2 ? -1 : 1) * bodyL * 0.36; }
      else if (n === 2) { x = (i % 2 ? 1 : -1) * Wd * 0.2; z = 0; }
      else { x = (i % 2 ? 1 : -1) * Wd * 0.45; z = (Math.floor(i / 2) - 1.5) * bodyL * 0.22; }
      pivot.position.set(x, legH + (snap.model === 'insect' ? bodyH * 0.3 : 0), z);
      const lg = new THREE.Mesh(new THREE.BoxGeometry(Wd * (n === 8 ? 0.06 : 0.16), legH + (n === 8 ? bodyH * 0.4 : 0.02), Wd * (n === 8 ? 0.06 : 0.16)), n === 8 ? dark : mat);
      lg.position.y = -(legH + (n === 8 ? bodyH * 0.3 : 0)) / 2;
      if (n === 8) { pivot.rotation.z = (i % 2 ? -1 : 1) * 0.9; }
      pivot.add(lg);
      root.add(pivot);
      this.legs.push(pivot);
    }
    // tail
    if (plan.tail) {
      const tail = new THREE.Object3D();
      tail.position.set(0, bodyY + bodyH * 0.2, bodyL * 0.5);
      const tl = H * plan.tail * (sp === 'rabbit' ? 0.3 : 1);
      const tm = new THREE.Mesh(snap.model === 'fish' ? new THREE.ConeGeometry(bodyH * 0.6, tl, 4) : new THREE.BoxGeometry(Wd * 0.12, Wd * 0.12, tl), sp === 'fox' ? new THREE.MeshLambertMaterial({ color: 0xd06a20 }) : mat);
      if (snap.model === 'fish') { tm.rotation.x = Math.PI / 2; tm.position.z = tl * 0.4; } else tm.position.z = tl / 2;
      tail.add(tm);
      tail.rotation.x = snap.model === 'quadruped' ? 0.6 : 0;
      root.add(tail);
      this.tail = tail;
    }
    if (plan.wings) {
      this.wings = [];
      for (const s of [-1, 1]) { const wp = new THREE.Object3D(); wp.position.set(s * Wd * 0.3, bodyY + bodyH * 0.2, 0); const wm = new THREE.Mesh(new THREE.BoxGeometry(Wd * 0.8, Wd * 0.05, bodyL * 0.6), mat); wm.position.x = s * Wd * 0.4; wp.add(wm); root.add(wp); this.wings.push(wp); }
    }
    if (sp === 'sheep') { const wool = new THREE.Mesh(new THREE.BoxGeometry(Wd * 1.15, bodyH * 1.15, bodyL * 1.05), new THREE.MeshLambertMaterial({ color: 0xf2f0e8 })); wool.position.copy(body.position); root.add(wool); }
    if (sp === 'camel') { const hump = new THREE.Mesh(new THREE.SphereGeometry(bodyH * 0.45, 10, 8), mat); hump.position.set(0, bodyY + bodyH * 0.55, 0); root.add(hump); }
    if (sp === 'bee') { const stripe = new THREE.Mesh(new THREE.BoxGeometry(Wd * 1.02, bodyH * 1.02, bodyL * 0.2), new THREE.MeshLambertMaterial({ color: 0x1a1a1a })); stripe.position.copy(body.position); root.add(stripe); }
    this.bodyY = bodyY;
  }
  _biped(snap) {
    const sp = snap.sp;
    const skin = { risen_dead: '#7a8a6a', skeleton: '#e8e4d4', ghoul: '#6a7480', night_stalker: '#1c1c24' }[sp] || '#808080';
    const tall = (snap.h || 1.8) * (snap.size || 1);
    const app = { sex: 'u', age: 30, h: tall, w: sp === 'skeleton' ? 45 : 65, fat: sp === 'skeleton' ? 0.06 : 0.12, build: sp === 'night_stalker' ? 1 : 0, skin,
      eye: sp === 'night_stalker' || sp === 'ghoul' ? '#ff2a10' : '#c8d040', hair: '#2a2620', hairtex: 'straight', hairstyle: { style: sp === 'skeleton' ? 'bald' : 'messy', facial: 'none' },
      face: { face_w: -0.6, jaw: 0.8, shoulders: 0.4, leg_ratio: sp === 'night_stalker' ? 1.5 : 0, neck: sp === 'night_stalker' ? 1.5 : 0 },
      traits: [], outfit: sp === 'skeleton' || sp === 'night_stalker' ? {} : {
        outer_top: { k: 'cloth:tunic', col: '#4a4038', col2: '#2a2420', q: 5, seed: 3, pat: 'solid', slot: 'outer_top' },
        outer_bottom: { k: 'cloth:work_pants', col: '#3a3430', col2: '#222', q: 5, seed: 4, pat: 'solid', slot: 'outer_bottom' } }, seed: 77 };
    this.human = new HumanModel(app);
    this.group.add(this.human.group);
    if (sp === 'night_stalker') this.human.group.scale.set(0.85, 1, 0.85);
    for (const e of this.human.eyes) e.children[0].material = new THREE.MeshBasicMaterial({ color: sp === 'skeleton' ? 0x101010 : 0xff3018 });
  }
  setLight(f) {
    if (this.human) return this.human.setLight(f);
    if (!this.mat) return;
    if (this._lf !== undefined && Math.abs(this._lf - f) < 0.02) return;
    this._lf = f;
    this.group.traverse((o) => { if (o.isMesh && o.material && o.material.color && !o.material.isMeshBasicMaterial) { o.material.userData.base = o.material.userData.base || o.material.color.clone(); o.material.color.copy(o.material.userData.base).multiplyScalar(f); } });
  }
  update(dt, s, ctx = {}) {
    this.t += dt;
    if (this.human) {
      return this.human.update(dt, { anim: s.anim === 'attack' ? 'fight_stance' : s.anim === 'graze' ? 'look_down' : s.anim, speed: s.speed, dead: s.dead, expr: ['angry', 0.8], yaw: s.yaw, look: null }, ctx);
    }
    const speed = s.speed || 0;
    this.phase += dt * speed * 4;
    const w = Math.sin(this.phase);
    const n = this.legs.length;
    for (let i = 0; i < n; i++) {
      const ph = (n === 4 ? [0, Math.PI, Math.PI, 0][i] : i * 1.3);
      this.legs[i].rotation.x = speed > 0.1 ? Math.sin(this.phase + ph) * 0.6 : 0;
    }
    if (this.tail) this.tail.rotation.y = Math.sin(this.t * (speed > 0.1 ? 8 : 2)) * 0.3;
    if (this.wings) for (const [i, wg] of this.wings.entries()) wg.rotation.z = (i ? -1 : 1) * (speed > 0.5 ? Math.sin(this.t * 18) * 0.8 : 0.1);
    if (this.neck) this.neck.rotation.x = s.anim === 'graze' ? 0.9 + Math.sin(this.t * 2) * 0.05 : s.anim === 'attack' ? Math.sin(this.t * 12) * 0.3 : Math.sin(this.t * 0.9) * 0.05;
    this.root.rotation.z = s.dead ? Math.PI / 2 : 0;
    this.root.position.y = s.dead ? (this.bodyY || 0.3) * 0.5 : Math.abs(w) * 0.02 * Math.min(1, speed);
    if (this.sp === 'fish') this.root.rotation.y = Math.sin(this.t * 5) * 0.15;
  }
}
