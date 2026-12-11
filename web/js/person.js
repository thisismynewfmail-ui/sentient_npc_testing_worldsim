// People as blocky, skin-textured figures in the style of Minecraft player models.
//
// The body is built from boxes on a joint hierarchy: head, chest, waist and hips (the torso is split so
// it can bend and so adult women get a waist and hips), upper and lower arms and legs (so elbows and knees
// bend), and an outer-layer box over every part. Three body forms: classic (4 px arms), slim (3 px arms,
// the "thin" skin model) and skinny (thinner arms and legs); the Skinnier display option steps everyone
// down one form. Adult women get a narrower waist, wider hips, a modest bust box and a small thigh gap;
// children keep child proportions (a large head, short limbs, no adult shaping).
//
// 3D pieces come from the skin painter: hair (curtains, locks, tails, buns, braids), hats, glasses,
// shoes, puffed sleeves, hoods and skirts. Skirts, dresses, coat tails and aprons are tapered tubes whose
// hems the legs push forward when walking and that drape over the lap when sitting.
//
// Animation: gaits (a softer, swaying walk for women), work, poses, idle variety, dances, crouching,
// ducking under low openings, sitting, sleeping, falling; look-at with neck limits and eyes that follow
// the target; blinking, expressions and talking on the face; feet planted on steps; hair that sways.
import * as THREE from 'three';
import { paintSkin, partLayout, boxFaces, AU } from './skin.js';
import { FaceRig } from './face.js';
import { makeItemMesh } from './itemmesh.js';
import { clamp, lerp, angleDiff } from './util.js';
import { displayPose } from './display_pose.js';

const sstep = (a, b, x) => { const t = clamp((x - a) / (b - a)); return t * t * (3 - 2 * t); };

// display options from Settings
export const PERSON_OPTS = { skinny: false };

// People are lit like Minecraft entities rather than by the scene lights: faces toward the viewer and
// upward are bright, sides and undersides darker, all scaled by the light level where the person stands
// (setLight). Colours stay saturated in daylight and fall off in shade and at night.
// the world's light, shared by every person's material (env.js sets it each frame): sun/moon direction and colour,
// sky colour, and how strongly direct light falls (0 indoors-ish / overcast .. 1 clear noon)
export const PERSON_LIGHT = {
  uSunDir: { value: new THREE.Vector3(-0.35, 0.8, 0.45).normalize() },
  uSunColor: { value: new THREE.Color(1.0, 0.95, 0.88) },
  uAmbColor: { value: new THREE.Color(0.78, 0.84, 0.95) },
  uDirect: { value: 0.75 },
};
export function shadedMaterial(params) {
  const m = new THREE.MeshBasicMaterial(Object.assign({ alphaTest: 0.5 }, params));
  const uLight = { value: 1 }, uTorch = { value: 0 }, uRot = { value: 0 };
  m.userData.uLight = uLight;
  m.userData.uTorch = uTorch;
  m.userData.uRot = uRot;
  m.onBeforeCompile = (sh) => {
    sh.uniforms.uLight = uLight;
    sh.uniforms.uTorch = uTorch;
    sh.uniforms.uRot = uRot;
    Object.assign(sh.uniforms, PERSON_LIGHT);
    sh.vertexShader = sh.vertexShader
      .replace('#include <common>', '#include <common>\nvarying vec3 vWN;\nvarying vec3 vWP;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvWN = normalize( mat3( modelMatrix ) * normal );\nvWP = ( modelMatrix * vec4( transformed, 1.0 ) ).xyz;');
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', '#include <common>\nvarying vec3 vWN;\nvarying vec3 vWP;\nuniform float uLight;\nuniform float uTorch;\nuniform float uRot;\nuniform vec3 uSunDir;\nuniform vec3 uSunColor;\nuniform vec3 uAmbColor;\nuniform float uDirect;')
      .replace('#include <map_fragment>', `#include <map_fragment>
      {
        // a body after death: the colour drains to a dull grey over the days (skin and clothes alike)
        float grey = dot( diffuseColor.rgb, vec3( 0.3, 0.55, 0.15 ) );
        vec3 dead = vec3( grey * 0.86, grey * 0.9, grey * 0.84 ) * ( 1.0 - 0.3 * uRot );
        diffuseColor.rgb = mix( diffuseColor.rgb, dead, clamp( uRot, 0.0, 1.0 ) * 0.92 );
      }
      {
        // soft, modern character light that matches the world: cool sky light from above, warm sun wrapping
        // gently round the form, and a faint rim of light on the silhouette
        vec3 n = normalize( vWN );
        vec3 v = normalize( cameraPosition - vWP );
        float hemi = 0.72 + 0.28 * n.y;
        float wrap = clamp( ( dot( n, uSunDir ) + 0.35 ) / 1.35, 0.0, 1.0 );
        vec3 sky = uAmbColor * hemi;
        vec3 sun = uSunColor * wrap * wrap * uDirect;
        // keep a little face-to-face contrast even in flat light so the blocky form reads
        float form = 0.9 + 0.1 * max( dot( n, normalize( v + vec3( 0.0, 0.6, 0.0 ) ) ), 0.0 );
        vec3 lit = ( sky * ( 1.0 - 0.45 * uDirect ) + sun * 0.85 ) * form;
        // lit by lamps and fires: warm light from all round instead of sky and sun
        lit = mix( lit, vec3( 1.08, 0.86, 0.6 ) * ( 0.8 + 0.2 * hemi ) * form, uTorch );
        float rim = pow( 1.0 - max( dot( n, v ), 0.0 ), 3.0 ) * 0.22 * ( 0.4 + 0.6 * uDirect );
        diffuseColor.rgb = diffuseColor.rgb * min( lit, vec3( 1.25 ) ) * uLight + rim * uSunColor * uLight * 0.6;
        diffuseColor.rgb = diffuseColor.rgb / ( 1.0 + 0.22 * max( diffuseColor.rgb - 0.62, 0.0 ) );
      }`);
  };
  m.customProgramCacheKey = () => 'person-shaded-v3';
  return m;
}
export function setPersonOptions(o) { Object.assign(PERSON_OPTS, o || {}); }

// ----------------------------------------------------------------------------- geometry
const EPS = 0.004;     // keep UVs a hair inside their texels so nearest sampling never bleeds
class Geo {
  constructor() { this.p = []; this.n = []; this.uv = []; this.ix = [[], []]; }
  quad(TL, TR, BR, BL, rect, group = 0, uv01) {
    const base = this.p.length / 3;
    const ax = BL[0] - TL[0], ay = BL[1] - TL[1], az = BL[2] - TL[2];
    const bx = TR[0] - TL[0], by = TR[1] - TL[1], bz = TR[2] - TL[2];
    let nx = ay * bz - az * by, ny = az * bx - ax * bz, nz = ax * by - ay * bx;
    const nl = Math.hypot(nx, ny, nz) || 1; nx /= nl; ny /= nl; nz /= nl;
    this.p.push(TL[0], TL[1], TL[2], TR[0], TR[1], TR[2], BR[0], BR[1], BR[2], BL[0], BL[1], BL[2]);
    for (let i = 0; i < 4; i++) this.n.push(nx, ny, nz);
    let u0, v0, u1, v1;
    if (uv01) [u0, v0, u1, v1] = uv01;
    else {
      const e = EPS * Math.sign(rect[2] || 1), f = EPS * Math.sign(rect[3] || 1);
      u0 = (rect[0] + e) / AU; u1 = (rect[0] + rect[2] - e) / AU; v0 = 1 - (rect[1] + f) / AU; v1 = 1 - (rect[1] + rect[3] - f) / AU;
    }
    this.uv.push(u0, v0, u1, v0, u1, v1, u0, v1);
    this.ix[group].push(base + 3, base + 2, base + 1, base + 3, base + 1, base);
  }
  // an axis-aligned box centred at c (or rotated by rot about its centre), faces mapped to atlas rects
  box(c, s, F, opts = {}) {
    const hw = s[0] / 2, hh = s[1] / 2, hd = s[2] / 2;
    const x0 = -hw, x1 = hw, y0 = -hh, y1 = hh, z0 = -hd, z1 = hd;
    let tf = (v) => [v[0] + c[0], v[1] + c[1], v[2] + c[2]];
    if (opts.rot) {
      const m = new THREE.Matrix4().makeRotationFromEuler(new THREE.Euler(opts.rot[0], opts.rot[1], opts.rot[2]));
      const e = m.elements;
      tf = (v) => [e[0] * v[0] + e[4] * v[1] + e[8] * v[2] + c[0], e[1] * v[0] + e[5] * v[1] + e[9] * v[2] + c[1], e[2] * v[0] + e[6] * v[1] + e[10] * v[2] + c[2]];
    }
    const FACES = {
      front: [[x1, y1, z0], [x0, y1, z0], [x0, y0, z0], [x1, y0, z0]],
      back: [[x0, y1, z1], [x1, y1, z1], [x1, y0, z1], [x0, y0, z1]],
      right: [[x1, y1, z1], [x1, y1, z0], [x1, y0, z0], [x1, y0, z1]],
      left: [[x0, y1, z0], [x0, y1, z1], [x0, y0, z1], [x0, y0, z0]],
      top: [[x1, y1, z1], [x0, y1, z1], [x0, y1, z0], [x1, y1, z0]],
      bottom: [[x1, y0, z0], [x0, y0, z0], [x0, y0, z1], [x1, y0, z1]],
    };
    for (const name of ['front', 'back', 'right', 'left', 'top', 'bottom']) {
      if (!F[name] || (opts.skip && opts.skip.includes(name))) continue;
      const q = FACES[name].map(tf);
      const grp = opts.group && opts.group[name] !== undefined ? opts.group[name] : 0;
      const uv01 = opts.uv01 && opts.uv01[name];
      this.quad(q[0], q[1], q[2], q[3], F[name], grp, uv01);
      if (opts.inside) this.quad(q[1], q[0], q[3], q[2], F[name], grp, uv01);
    }
  }
  empty() { return this.p.length === 0; }
  build() {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(this.p, 3));
    g.setAttribute('normal', new THREE.Float32BufferAttribute(this.n, 3));
    g.setAttribute('uv', new THREE.Float32BufferAttribute(this.uv, 2));
    const idx = this.ix[0].concat(this.ix[1]);
    g.setIndex(idx);
    if (this.ix[1].length) { g.addGroup(0, this.ix[0].length, 0); g.addGroup(this.ix[0].length, this.ix[1].length, 1); }
    g.computeBoundingSphere();
    return g;
  }
}

// faces of the rows r0..r1 of a part (split limbs and torso segments)
function segFaces(part, layer, r0, r1) {
  const [u, v] = part[layer];
  const { w, h, d } = part;
  const hh = r1 - r0;
  return {
    right: [u, v + d + r0, d, hh], front: [u + d, v + d + r0, w, hh], left: [u + d + w, v + d + r0, d, hh], back: [u + 2 * d + w, v + d + r0, w, hh],
    top: r0 === 0 ? [u + d, v, w, d] : [u + d, v + d + r0, w, 0.5],
    bottom: r1 >= h ? [u + d + w, v, w, d] : [u + d, v + d + r1 - 0.5, w, 0.5],
  };
}

// ----------------------------------------------------------------------------- skirts
// A tapered tube in three rings (waist, thigh, hem) whose lower rings follow the legs.
class Skirt {
  constructor(p, mat, B) {
    this.p = p; this.B = B;
    const segs = p.len - p.topY > B.thighLen + 0.6 ? 2 : 1;
    this.segs = segs;
    this.geo = new THREE.BufferGeometry();
    const quads = 4 * segs * 2;
    this.pos = new Float32Array(quads * 4 * 3);
    this.nor = new Float32Array(quads * 4 * 3);
    const uv = new Float32Array(quads * 4 * 2);
    const idx = [];
    // uv layout: strip right | front | left | back, rows split at the thigh ring
    const X = p.o[0], Y = p.o[1], sw = p.sw, sd = p.sd;
    const cols = [[X, sd], [X + sd, sw], [X + sd + sw, sd], [X + 2 * sd + sw, sw]];
    const r1 = segs === 2 ? clamp(p.topY + B.thighLen, 1, p.len - 0.5) : p.len;
    const rows = segs === 2 ? [[0, r1], [r1, p.len]] : [[0, p.len]];
    let q = 0;
    for (let s = 0; s < segs; s++) {
      for (let f = 0; f < 4; f++) {
        for (const inside of [false, true]) {
          const [cx, cw] = cols[f];
          const u0 = (cx + EPS) / AU, u1 = (cx + cw - EPS) / AU, v0 = 1 - (Y + rows[s][0] + EPS) / AU, v1 = 1 - (Y + rows[s][1] - EPS) / AU;
          const o = q * 8;
          if (!inside) uv.set([u0, v0, u1, v0, u1, v1, u0, v1], o); else uv.set([u1, v0, u0, v0, u0, v1, u1, v1], o);
          const b = q * 4;
          idx.push(b + 3, b + 2, b + 1, b + 3, b + 1, b);
          q++;
        }
      }
    }
    this.geo.setAttribute('position', new THREE.BufferAttribute(this.pos, 3));
    this.geo.setAttribute('normal', new THREE.BufferAttribute(this.nor, 3));
    this.geo.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
    this.geo.setIndex(idx);
    this.mesh = new THREE.Mesh(this.geo, mat);
    this.mesh.frustumCulled = false;
    this.update({});
  }
  // a: { fwd, back, spread } leg angles (radians), sit 0..1
  update(a) {
    const p = this.p, B = this.B;
    const fwd = clamp(a.fwd || 0, 0, 1.6), back = clamp(a.back || 0, 0, 1.2), spread = clamp(a.spread || 0, 0, 0.8);
    const total = p.len, below = total - p.topY;           // length below the hip joint
    const thigh = Math.min(below, B.thighLen);
    const flare = (k) => [lerp(p.w0, p.w1, k) / 2, lerp(p.d0, p.d1, k) / 2];
    // ring 0 at the waist
    const rings = [];
    const [w0, d0] = flare(0);
    rings.push({ y: [p.topY, p.topY], zf: -d0 + p.z, zb: d0 + p.z, w: w0 });
    // ring 1 at the hem (short skirts) or at the knees; front pushed by the forward leg, back by the back leg
    const k1 = this.segs === 2 ? (p.topY + thigh) / total : 1;
    const [w1, d1] = flare(k1);
    const legHalf = B.legD / 2 + 0.45;
    const fz = -Math.max(d1 - p.z, thigh * Math.sin(fwd) + legHalf * Math.cos(fwd) + 0.2) + p.z;
    const fy = -thigh * Math.cos(fwd) + (p.tight ? 0 : 0);
    const bz = Math.max(d1 + p.z, thigh * Math.sin(back) + legHalf + 0.2 + p.z);
    let by = -thigh * Math.cos(back);
    if (fwd > 1.0) by = lerp(by, -legHalf * 0.6, clamp((fwd - 1.0) / 0.4));      // seated: the back rests on the seat
    rings.push({ y: [fy - (fwd > 0.9 ? legHalf * 0.8 : 0), by], zf: fz, zb: bz, w: w1 + spread * thigh * 0.6 });
    if (this.segs === 2) {
      const rest = below - thigh;
      const [w2, d2] = flare(1);
      const shinF = clamp(a.shin || 0, -1.6, 1.6);
      rings.push({ y: [rings[1].y[0] - rest * Math.cos(shinF * 0.5), by - rest], zf: Math.min(fz - (d2 - d1), fz - rest * Math.sin(Math.max(0, shinF)) * 0.6), zb: bz + (d2 - d1), w: w2 + spread * below * 0.5 });
    }
    // write the quads: faces right (+x), front (-z), left (-x), back (+z)
    const P = this.pos, N = this.nor;
    let q = 0;
    const put = (TL, TR, BR, BL) => {
      const o = q * 12;
      P.set([...TL, ...TR, ...BR, ...BL], o);
      const ax = BL[0] - TL[0], ay = BL[1] - TL[1], az = BL[2] - TL[2], bx = TR[0] - TL[0], by_ = TR[1] - TL[1], bz_ = TR[2] - TL[2];
      let nx = ay * bz_ - az * by_, ny = az * bx - ax * bz_, nz = ax * by_ - ay * bx;
      const l = Math.hypot(nx, ny, nz) || 1; nx /= l; ny /= l; nz /= l;
      for (let i = 0; i < 4; i++) N.set([nx, ny, nz], o + i * 3);
      q++;
      // the inside, reversed
      const o2 = q * 12;
      P.set([...TR, ...TL, ...BL, ...BR], o2);
      for (let i = 0; i < 4; i++) N.set([-nx, -ny, -nz], o2 + i * 3);
      q++;
    };
    for (let s = 0; s < this.segs; s++) {
      const A = rings[s], Bn = rings[s + 1];
      // corners: front-right, front-left, back-left, back-right
      const c = (R, side, fb) => [side * R.w, fb < 0 ? R.y[0] : R.y[1], fb < 0 ? R.zf : R.zb];
      const tFR = c(A, 1, -1), tFL = c(A, -1, -1), tBL = c(A, -1, 1), tBR = c(A, 1, 1);
      const bFR = c(Bn, 1, -1), bFL = c(Bn, -1, -1), bBL = c(Bn, -1, 1), bBR = c(Bn, 1, 1);
      put(tBR, tFR, bFR, bBR);       // right side (+x): image left = back
      put(tFR, tFL, bFL, bFR);       // front (-z): image left = +x
      put(tFL, tBL, bBL, bFL);       // left side (-x): image left = front
      put(tBL, tBR, bBR, bBL);       // back (+z): image left = -x
    }
    this.geo.attributes.position.needsUpdate = true;
    this.geo.attributes.normal.needsUpdate = true;
    this.geo.computeBoundingSphere();
  }
}

// ----------------------------------------------------------------------------- the person
export class HumanModel {
  constructor(app, opts = {}) {
    this.group = new THREE.Group();
    this.opts = opts;
    this.t = Math.random() * 10;
    this.phase = 0;
    this.blinkT = 1.5 + Math.random() * 3;
    this.blink = 0;
    this.cur = {};
    this.talkT = 0;
    this.headYaw = 0; this.headPitch = 0;
    this.eyeYaw = 0; this.eyePitch = 0;
    this.lightF = 1;
    this.heldKey = null; this.heldMesh = null;
    this.build(app);
  }

  // body measures in skin pixels
  _measure(app) {
    const age = app.age ?? 30;
    const grow = Math.pow(clamp(age / 18), 0.85);
    const fem = app.sex === 'f' ? sstep(11, 18, age) : 0;
    const masc = app.sex === 'm' ? sstep(12, 19, age) : 0;
    const adultF = app.sex === 'f' ? sstep(14.5, 18, age) : 0;
    let form = app.form || (app.sex === 'f' ? 'slim' : 'classic');
    if (PERSON_OPTS.skinny || this.opts.skinny) form = form === 'classic' ? 'slim' : 'skinny';
    const F = app.face || {};
    const fat = clamp(app.fat ?? 0.2, 0.05, 0.6) - 0.2;
    const build = clamp(app.build || 0, -1.5, 1.5);
    const base = { classic: [4, 4, 4, 8], slim: [3, 4, 4, 8], skinny: [2.6, 3.2, 3.5, 7.4] }[form] || [4, 4, 4, 8];
    let [armW, armD, legW, chestW] = base;
    chestW += masc * (0.25 + clamp(F.shoulders || 0, -1, 1.5) * 0.25 + build * 0.15) - fem * 0.45 + fat * 1.6;
    let chestD = 4 + masc * 0.1 - fem * 0.2 + fat * 2 + (form === 'skinny' ? -0.4 : 0);
    armW += fat * 1.1 + masc * build * 0.15; armD += fat * 1.1;
    legW += fat * 1.2 - fem * 0.1;
    // children: smaller widths
    chestW = lerp(6.4, chestW, grow); chestD = lerp(3.4, chestD, grow);
    armW = lerp(Math.min(armW, 2.8), armW, grow); armD = lerp(2.8, armD, grow); legW = lerp(3.1, legW, grow);
    // waist and hips: adult women get a waist and curved hips; extra depth goes to the rear
    const hipsGene = clamp(F.hips || 0, -1.2, 1.8);
    const waistGene = clamp(F.waist || 0, -1.2, 1.6), thighGene = clamp(F.thighs || 0, -1.2, 1.5);
    let waistW = chestW - fem * (0.7 + Math.max(0, hipsGene) * 0.1 + waistGene * 0.4) - masc * (0.2 - waistGene * 0.1) + fat * 1.4;
    waistW = Math.max(waistW, chestW * 0.62);
    const waistD = chestD - fem * (0.3 + Math.max(0, waistGene) * 0.15) + fat * 1.2;
    const gap = fem * (form === 'skinny' ? 0.55 : form === 'slim' ? 0.38 : 0.25) * (1 - clamp(fat * 3, 0, 0.8)) * (1 - clamp(thighGene * 0.25, 0, 0.4));
    let hipsW = chestW + fem * (0.35 + hipsGene * 0.45) - masc * 0.15 + fat * 1.2;
    const thighW = legW + fem * (0.15 + thighGene * 0.28) + fat * 0.2, shinW = legW - fem * 0.35 - (1 - grow) * 0.2;
    hipsW = Math.max(hipsW, 2 * thighW + gap + 0.1);
    const hipsD = chestD + fem * (0.45 + Math.max(0, hipsGene) * 0.2) + fat * 0.6;
    const hipsZ = (hipsD - chestD) * 0.4;
    const bust = adultF * clamp(0.35 + (F.bust || 0) * 0.32, 0.15, 0.95);
    // heights
    const torso = lerp(8.4, 12, grow);
    const k = torso / 12;
    const legScale = lerp(0.6, 1, grow) * (1 + clamp(F.leg_ratio || 0, -1.5, 1.5) * 0.035);
    const armScale = lerp(0.72, 1, grow);
    const B = {
      age, grow, child: grow, fem, masc, adultF, form, slimTex: form !== 'classic', sex: app.sex,
      chestW, chestD, chestH: 6 * k, waistW, waistD, waistH: 2 * k, hipsW, hipsD, hipsH: 4 * k, hipsZ, bust,
      armW, armD, upperArm: 6 * armScale, lowerArm: 6 * armScale,
      legW: thighW, legD: thighW, shinW, shinD: shinW, thighLen: 6 * legScale, shinLen: 6 * legScale, gap,
      head: 8,
    };
    B.legX = thighW / 2 + gap / 2;
    B.legLen = B.thighLen + B.shinLen;
    B.torsoH = B.chestH + B.waistH + B.hipsH;
    B.total = B.legLen + B.torsoH + B.head;
    return B;
  }

  dispose() {
    this.group.traverse((o) => {
      if (o.geometry) o.geometry.dispose();
      if (o.material) { const ms = Array.isArray(o.material) ? o.material : [o.material]; for (const m of ms) { if (m.map && !m.map.isShared) m.map.dispose(); m.dispose(); } }
    });
    if (this.face) this.face.dispose();
    if (this.group.parent) this.group.parent.remove(this.group);
  }

  build(app) {
    for (const ch of [...this.group.children]) this.group.remove(ch);
    this.app = app;
    const H = clamp(app.h || 1.7, 0.45, 2.3);
    const B = this.B = this._measure(app);
    const s = H / B.total;                        // metres per skin pixel
    this.s = s;
    this.dims = { H, s, B, child: B.grow, legLen: B.legLen * s };
    const skin = this.skin = paintSkin(app, B);
    const L = partLayout(B.slimTex);
    this.face = new FaceRig(app, skin.canvas, B);
    const mat = this.mat = shadedMaterial({ map: skin.texture });
    const faceMat = this.faceMat = shadedMaterial({ map: this.face.tex, alphaTest: 0 });
    this.materials = [mat, faceMat];
    const J = (name, parent, x = 0, y = 0, z = 0) => { const o = new THREE.Object3D(); o.name = name; o.position.set(x, y, z); parent.add(o); return o; };
    const root = this.root = J('root', this.group);
    root.scale.setScalar(s);
    const j = this.j = {};
    j.hips = J('hips', root, 0, B.legLen, 0);
    j.spine = J('spine', j.hips, 0, B.hipsH, 0);
    j.chest = J('chest', j.spine, 0, B.waistH, 0);
    j.neck = J('neck', j.chest, 0, B.chestH, 0);
    j.head = J('head', j.neck, 0, 0, 0);
    for (const side of ['L', 'R']) {
      const sx = side === 'L' ? -1 : 1;
      const sh = J('shoulder' + side, j.chest, sx * (B.chestW / 2 + B.armW / 2), B.chestH - 1.5, 0);
      sh.rotation.order = 'ZXY';
      j['shoulder' + side] = sh;
      j['elbow' + side] = J('elbow' + side, sh, 0, -(B.upperArm - 1.5), 0);
      j['wrist' + side] = J('wrist' + side, j['elbow' + side], 0, -B.lowerArm, 0);
      j['grip' + side] = J('grip' + side, j['elbow' + side], 0, -B.lowerArm + 1.3, -0.3);
      j['hip' + side] = J('hip' + side, j.hips, sx * B.legX, 0, 0);
      j['knee' + side] = J('knee' + side, j['hip' + side], 0, -B.thighLen, 0);
      j['ankle' + side] = J('ankle' + side, j['knee' + side], 0, -B.shinLen, 0);
    }
    // ------------------------------------------------------------ body boxes per joint
    const geos = {};
    const G = (joint) => geos[joint] || (geos[joint] = new Geo());
    const OV = 0.25;
    const add = (joint, c, sz, F, opts) => G(joint).box(c, sz, F, opts);
    const both = (joint, part, r0, r1, c, sz, ov = OV, opts = {}) => {
      add(joint, c, sz, segFaces(part, 'base', r0, r1), opts.base);
      add(joint, c, [sz[0] + ov * 2, sz[1] + ov * 2 * (opts.ovY ?? 1), sz[2] + ov * 2], segFaces(part, 'over', r0, r1), opts.over);
    };
    // head: the front of the base head is the face canvas (material 1)
    add('head', [0, 4, 0], [8, 8, 8], boxFaces(L.head.base, 8, 8, 8), { group: { front: 1 }, uv01: { front: [0, 1, 1, 0] } });
    add('head', [0, 4, 0], [9, 9, 9], boxFaces(L.head.over, 8, 8, 8));
    // torso segments: chest rows 0-6, waist 6-8, hips 8-12 of the body texture. A woman's torso steps in
    // through the lower ribs to the waist and flares out into the hips, so the outline reads as a curve
    if (B.fem > 0.3 && B.hipsW - B.waistW > 0.5) {
      const cH = B.chestH, rib = lerp(B.chestW, B.waistW, 0.45), flare = lerp(B.waistW, B.hipsW, 0.62);
      both('chest', L.body, 0, 4.5, [0, cH * 1.5 / 6 + cH * 4.5 / 12, 0], [B.chestW, cH * 4.5 / 6, B.chestD]);
      both('chest', L.body, 4.5, 6, [0, cH * 1.5 / 12, 0], [rib, cH * 1.5 / 6 + 0.05, lerp(B.chestD, B.waistD, 0.5)], OV, { ovY: 0.6 });
      both('spine', L.body, 6, 8, [0, B.waistH / 2 - 0.15, 0], [B.waistW, B.waistH + 0.3, B.waistD], OV, { ovY: 0.5 });
      const hH = B.hipsH, top = 1.3;                   // rows 8-9.3: the flare; 9.3-12: the full hips
      both('hips', L.body, 8, 8 + top, [0, hH - hH * top / 8, B.hipsZ * 0.6], [flare, hH * top / 4 + 0.05, lerp(B.waistD, B.hipsD, 0.6)], OV, { ovY: 0.6 });
      both('hips', L.body, 8 + top, 12, [0, (hH - hH * top / 4) / 2, B.hipsZ], [B.hipsW, hH - hH * top / 4, B.hipsD]);
    } else {
      both('chest', L.body, 0, 6, [0, B.chestH / 2, 0], [B.chestW, B.chestH, B.chestD]);
      both('spine', L.body, 6, 8, [0, B.waistH / 2 - 0.15, 0], [B.waistW, B.waistH + 0.3, B.waistD], OV, { ovY: 0.5 });
      both('hips', L.body, 8, 12, [0, B.hipsH / 2, B.hipsZ], [B.hipsW, B.hipsH, B.hipsD]);
    }
    if (B.bust > 0.12) {
      // a modest bust box textured from the chest rows it sits on, under and over the clothes
      const bw = B.chestW - 1.5, bh = 3 * B.chestH / 6, cy = B.chestH / 2 + 0.1 * B.chestH / 6;
      for (const [layer, ov] of [['base', 0], ['over', OV]]) {
        const [u, v] = L.body[layer];
        const fx = u + 4 + 1, fy = v + 4 + 1.5;
        const F = { front: [fx, fy, 6, 3], top: [fx, fy, 6, 0.5], bottom: [fx, fy + 2.5, 6, 0.5], right: [fx, fy, 0.5, 3], left: [fx + 5.5, fy, 0.5, 3] };
        const d = B.bust + 0.3 + ov;
        add('chest', [0, cy, -B.chestD / 2 - d / 2 + 0.3 - (ov ? 0.05 : 0)], [bw + ov * 2, bh + ov * 2, d], F);
      }
    }
    // arms: upper rows 0-6, lower 6-12; legs: thigh rows 0-6, shin 6-12 (each piece overlaps the next a little)
    for (const side of ['L', 'R']) {
      const arm = side === 'L' ? L.larm : L.rarm, leg = side === 'L' ? L.lleg : L.rleg;
      both('shoulder' + side, arm, 0, 6, [0, 1.5 - B.upperArm / 2, 0], [B.armW, B.upperArm, B.armD]);
      both('elbow' + side, arm, 6, 12, [0, -B.lowerArm / 2 + 0.2, 0], [B.armW * 0.98, B.lowerArm + 0.4, B.armD * 0.98]);
      both('hip' + side, leg, 0, 6, [0, -B.thighLen / 2 + 0.35, 0], [B.legW, B.thighLen + 0.7, B.legD]);
      both('knee' + side, leg, 6, 12, [0, -B.shinLen / 2 + 0.25, 0], [B.shinW, B.shinLen + 0.5, B.shinD]);
      // joint cubes at the elbow and knee: hidden inside the limb when straight, they fill the notch when it bends
      const cap = (joint, part, c, w, d) => {
        add(joint, c, [w - 0.2, d - 0.2, d - 0.2], segFaces(part, 'base', 5.5, 6.5));
        add(joint, c, [w + OV * 2 - 0.2, d + OV * 2 - 0.2, d + OV * 2 - 0.2], segFaces(part, 'over', 5.5, 6.5));
      };
      cap('shoulder' + side, arm, [0, -(B.upperArm - 1.5), 0], B.armW, B.armD);
      cap('hip' + side, leg, [0, -B.thighLen, 0], Math.min(B.legW, B.shinW + 0.2), Math.min(B.legD, B.shinD + 0.2));
    }
    // ------------------------------------------------------------ pieces from the skin painter
    this.hinges = [];
    this.skirts = [];
    const jointName = { shoulderL: 'shoulderL', shoulderR: 'shoulderR', ankleL: 'ankleL', ankleR: 'ankleR' };
    for (const p of skin.pieces) {
      if (p.kind === 'skirt') {
        const sk = new Skirt(p, mat, B);
        sk.mesh.position.y = 0;
        j.hips.add(sk.mesh);
        this.skirts.push(sk);
        continue;
      }
      const joint = jointName[p.joint] || p.joint;
      if (p.hinge) {
        const piv = J('hinge_' + p.name, j[joint], p.hinge[0], p.hinge[1], p.hinge[2]);
        const g = new Geo();
        g.box([p.pos[0] - p.hinge[0], p.pos[1] - p.hinge[1], p.pos[2] - p.hinge[2]], p.size, p.reg.faces, { rot: p.rot });
        const m = new THREE.Mesh(g.build(), mat);
        piv.add(m);
        this.hinges.push({ piv, sway: p.sway || 0.5, swing: !!p.swing, cape: !!p.cape, side: Math.sign(p.hinge[0]), k: Math.random() * 6 });
        continue;
      }
      G(joint).box(p.pos, p.size, p.reg.faces, { rot: p.rot });
    }
    // meshes
    this.meshes = {};
    for (const [joint, geo] of Object.entries(geos)) {
      if (geo.empty()) continue;
      const m = new THREE.Mesh(geo.build(), joint === 'head' ? [mat, faceMat] : mat);
      j[joint].add(m);
      this.meshes[joint] = m;
    }
    // pregnancy (adult women only): a rounded belly on the waist, textured from the belly rows of the body
    // texture under and over the clothes - so whatever they wear covers it. Grown with setPregnancy (0..1).
    this.belly = null;
    if (B.adultF > 0.5 && (app.age ?? 30) >= 18) {
      const bg = new Geo();
      for (const [layer, ov] of [['base', 0], ['over', OV]]) {
        const [u, v] = L.body[layer];
        const fx = u + 4 + 1, fy = v + 4 + 5.5;
        const F = { front: [fx, fy, 6, 4], top: [fx, fy, 6, 0.5], bottom: [fx, fy + 3.5, 6, 0.5], right: [fx, fy, 0.5, 4], left: [fx + 5.5, fy, 0.5, 4] };
        const w = B.waistW - 0.6 + ov * 2, hgt = B.waistH + 2.6 + ov * 2, d = 2.6 + ov;
        bg.box([0, 0, -d / 2], [w, hgt, d], F);              // its back face at z = 0: it grows out of the body
      }
      this.belly = new THREE.Mesh(bg.build(), mat);
      this.belly.position.set(0, B.waistH / 2 - 0.9, -B.waistD / 2 + 0.25);
      this.belly.scale.set(0.001, 0.001, 0.001);
      this.belly.visible = false;
      j.spine.add(this.belly);
    }
    this.pregF = 0;
    // the NPC Collar, if they wear it (rebuilt with the body)
    if (this.collar) this.collar.traverse((o) => { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
    this.collar = null;
    if (this.collarOn) { this.collarOn = false; this.setCollar(true); }
    // glowing eyes for creatures of the night
    if (app.glow) {
      const gm = new THREE.MeshBasicMaterial({ color: app.glow });
      for (const sx of [-1, 1]) { const e = new THREE.Mesh(new THREE.BoxGeometry(1.2, 0.8, 0.1), gm); e.position.set(sx * 1.9, 3.1, -4.06); j.head.add(e); }
    }
    this.group.traverse((o) => { if (o.isMesh) { o.castShadow = false; o.receiveShadow = false; } });
    this._applyLight();
    this.heldKey = null;
    if (this.heldMesh) this.heldMesh = null;
  }

  setHeld(k) {
    if (k === this.heldKey) return;
    this.heldKey = k;
    if (this.heldMesh) { this.heldMesh.parent && this.heldMesh.parent.remove(this.heldMesh); this.heldMesh.traverse((o) => { if (o.geometry) o.geometry.dispose(); }); this.heldMesh = null; }
    if (!k) return;
    const m = makeItemMesh({ k, n: 1 }, this.dims.H * 0.26);
    m.scale.setScalar(1 / this.s);
    m.rotation.set(-Math.PI / 2 + 0.3, 0, 0);
    this.j.gripR.add(m);
    this.heldMesh = m;
  }

  setLight(f, torch = 0) {
    if (Math.abs(f - this.lightF) < 0.02 && Math.abs(torch - (this.torchF || 0)) < 0.04) return;
    this.lightF = f;
    this.torchF = torch;
    this._applyLight();
  }
  _applyLight() {
    for (const m of this.materials) {
      m.userData.uLight.value = this.lightF;
      if (m.userData.uTorch) m.userData.uTorch.value = this.torchF || 0;
    }
  }

  // pregnancy 0..1: the belly shows from about the third month and grows to term
  // the NPC Collar: a band of steel round the neck with a ring at the front for the chain
  setCollar(on) {
    on = !!on;
    if (on === !!this.collarOn) return;
    this.collarOn = on;
    if (!on) {
      if (this.collar) {
        this.collar.parent && this.collar.parent.remove(this.collar);
        this.collar.traverse((o) => { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); });
      }
      this.collar = null;
      return;
    }
    if (!this.j || !this.j.head) return;
    const g = new THREE.Group();
    const mat = new THREE.MeshPhongMaterial({ color: 0x8a8f98, specular: 0xf0f2f8, shininess: 80, emissive: 0x1a1c20 });
    const W = 9.5, Hh = 1.25, T = 0.55, y = 0.55;
    for (const [sx, sz, w, d] of [[0, -1, W, T], [0, 1, W, T], [-1, 0, T, W], [1, 0, T, W]]) {
      const m = new THREE.Mesh(new THREE.BoxGeometry(w, Hh, d), mat);
      m.position.set(sx * (W / 2 - T / 2), y, sz * (W / 2 - T / 2));
      g.add(m);
    }
    // the buckle behind, and the ring in front that the chain hangs from
    const buckle = new THREE.Mesh(new THREE.BoxGeometry(1.6, 1.6, 0.4), mat);
    buckle.position.set(0, y, W / 2 + 0.1);
    g.add(buckle);
    const ring = new THREE.Mesh(new THREE.TorusGeometry(0.75, 0.2, 6, 14), mat);
    ring.position.set(0, y - 0.85, -W / 2 - 0.15);
    g.add(ring);
    const anchor = new THREE.Object3D();
    anchor.position.set(0, y - 1.55, -W / 2 - 0.15);
    g.add(anchor);
    g.name = 'collar';
    this.collarAnchor = anchor;
    this.j.head.add(g);
    this.collar = g;
  }

  // where the chain is fixed: the bottom of the collar's ring, in world space
  collarPoint(out) {
    if (!this.collarAnchor) return null;
    this.group.updateMatrixWorld(true);
    return this.collarAnchor.getWorldPosition(out);
  }

  setPregnancy(f) {
    f = Math.max(0, Math.min(1, f || 0));
    if (!this.belly || Math.abs(f - this.pregF) < 0.005) return;
    this.pregF = f;
    // it shows from about the fourth month and grows steadily to a full, rounded bump at term
    const g = Math.max(0, Math.min(1, (f - 0.15) / 0.75));
    const e = Math.pow(g, 0.8);
    this.belly.visible = e > 0.02;
    this.belly.scale.set(0.72 + 0.3 * e, 0.75 + 0.27 * e, Math.max(0.001, e * 1.2));
  }

  // how far a dead body has decayed: 0 fresh .. 1 grey
  setRot(r) {
    r = Math.max(0, Math.min(1, r || 0));
    if (Math.abs(r - (this.rotF || 0)) < 0.01) return;
    this.rotF = r;
    for (const m of this.materials) if (m.userData.uRot) m.userData.uRot.value = r;
  }

  // ------------------------------------------------------------------ animation
  // s: {anim, pose, expr:[name,i], look:[x,y,z]|['yaw',v]|null, held, crouch, duck, sit, sleep, dead, uncon, speech, speed, yaw}
  // and, for a portrait (selfview.js), optionally: lids (0..1, the eyelids - closed below 0.3 without lying down),
  // flinch (0..1: the head jerks back, the shoulders come up), breath ([rate, depth]: panting, the slow breath of sleep)
  update(dt, s, ctx = {}) {
    this.t += dt;
    const B = this.B, S = this.s;
    const px = (m) => m / S;                         // metres to skin pixels
    const anim = s.dead || s.uncon ? 'down' : (s.anim || 'idle');
    const speed = s.speed || 0;
    const moving = speed > 0.25;
    const fem = B.fem, kid = 1 - B.grow;
    const stride = this.dims.legLen * 1.15;
    this.phase += dt * speed / Math.max(0.2, stride) * Math.PI;
    const p = {};
    const w = Math.sin(this.phase), wc = Math.cos(this.phase);
    let hipsY = B.legLen, lean = 0, bob = 0, spin = 0;
    // breathing: a phase of its own, so its pace can change (panting, sleep) without a jump - begun from the model's own
    // clock, which starts somewhere different for everyone (a crowd never breathes in step)
    const br = s.breath;
    this.brPh = (this.brPh ?? (this.t - dt) * 1.7) + dt * (br ? br[0] : 1.7);
    const breathe = Math.sin(this.brPh) * (br ? br[1] : 0.015);
    p.chestX = breathe; p.spineX = 0; p.spineZ = 0; p.chestY = 0; p.chestZ = 0;
    p.shLX = 0.03; p.shLZ = -0.05 - fem * 0.03; p.shRX = 0.03; p.shRZ = 0.05 + fem * 0.03; p.elL = 0.12 + fem * 0.1; p.elR = 0.12 + fem * 0.1; p.wrL = 0; p.wrR = 0;
    p.shLY = 0; p.shRY = 0;
    p.hipLX = 0; p.hipRX = 0; p.knL = 0; p.knR = 0; p.anL = 0; p.anR = 0; p.hipLZ = 0; p.hipRZ = 0;
    p.headZ = 0; p.pelvisY = 0; p.pelvisZ = 0;
    const still = !moving && !s.sit && !s.sleep && !s.dead && !s.uncon && (anim === 'idle' || anim === 'talk' || anim === 'stand_guard');
    // ---- standing at rest: weight shifts (more hip for women), breathing, idle variety and small fidgets
    if (still) {
      const w8 = Math.sin(this.t * 0.35 + B.legLen * 3);
      p.pelvisZ = w8 * (0.035 + fem * 0.03);
      p.spineZ = -w8 * (0.03 + fem * 0.02);
      if (w8 > 0) { p.knL = -0.14 * w8; p.anL = 0.1 * w8; p.hipLZ = -0.02 * w8 * fem; } else { p.knR = 0.14 * w8; p.anR = -0.1 * w8; p.hipRZ = -0.02 * w8 * fem; }
      p.shLZ -= breathe * 0.6; p.shRZ += breathe * 0.6;
      this.fidgetT = (this.fidgetT ?? 4 + Math.random() * 6) - dt;
      if (this.fidgetT <= 0) {
        const kinds = ['look', 'face', 'clothes', 'stretch', 'shift', 'tilt'];
        if (fem > 0.5) kinds.push('hair', 'tilt', 'sway');
        this.fidget = { kind: kinds[Math.floor(Math.random() * kinds.length)], t: 0 };
        this.fidgetT = 6 + Math.random() * 9;
      }
      const f = this.fidget;
      if (f && !s.pose) {
        f.t += dt;
        const k = Math.sin(Math.min(1, f.t / 1.8) * Math.PI);
        if (f.kind === 'look') p.headY = Math.sin(f.t * 2.2) * 0.7 * k;
        else if (f.kind === 'face') { p.shRX = 0.03 + 1.0 * k; p.shRY = 0.6 * k; p.elR = 0.18 + 2.0 * k; }
        else if (f.kind === 'clothes') { p.shLX = 0.03 + 0.35 * k; p.shRX = 0.03 + 0.35 * k; p.shLY = -0.9 * k; p.shRY = 0.9 * k; p.elL = 0.18 + 1.3 * k; p.elR = 0.18 + 1.3 * k; p.headX = 0.3 * k; }
        else if (f.kind === 'stretch') { p.shLZ = -0.05 - 2.6 * k; p.shRZ = 0.05 + 2.6 * k; p.elL = 0.3 * k; p.elR = 0.3 * k; p.chestX = -0.12 * k; p.headX = -0.2 * k; }
        else if (f.kind === 'shift') p.pelvisZ += 0.06 * k;
        else if (f.kind === 'tilt') { p.headZ = 0.22 * k; p.headX = -0.05 * k; }
        else if (f.kind === 'hair') { p.shRX = 0.9 * k; p.shRZ = 0.05 + 0.75 * k; p.shRY = 0.6 * k; p.elR = 0.2 + 2.2 * k; p.headZ = -0.12 * k; }
        else if (f.kind === 'sway') { p.pelvisZ += Math.sin(f.t * 3) * 0.06 * k; p.pelvisY = Math.sin(f.t * 3) * 0.08 * k; p.headZ = Math.sin(f.t * 3 + 1) * 0.06 * k; }
        if (f.t > 1.8) this.fidget = null;
      }
    } else this.fidget = null;
    let lieDown = 0;
    if (anim !== 'despair') this.despT = 0;
    // ---- gaits
    if (moving && !s.sit && anim !== 'down' && anim !== 'sleep') {
      const run = speed > 3.2;
      const A = run ? 0.78 : clamp(speed / 3, 0.22, 0.5);
      p.hipLX = w * A; p.hipRX = -w * A;
      p.knL = -Math.max(0, -wc) * (run ? 1.3 : 0.8) - 0.05; p.knR = -Math.max(0, wc) * (run ? 1.3 : 0.8) - 0.05;
      p.anL = Math.max(0, w) * 0.2; p.anR = Math.max(0, -w) * 0.2;
      const armA = A * (0.85 - fem * 0.3 + kid * 0.2);
      p.shLX = -w * armA; p.shRX = w * armA;
      p.elL = 0.2 + (run ? 0.9 : 0.15 + fem * 0.25) + Math.max(0, -w) * 0.3; p.elR = 0.2 + (run ? 0.9 : 0.15 + fem * 0.25) + Math.max(0, w) * 0.3;
      bob = Math.abs(wc) * px(run ? 0.04 : kid * 0.02);         // walking rises and falls through the planted legs
      lean = run ? 0.18 : 0.04;
      p.chestY = w * 0.06;
      if (fem > 0 && !run) {
        // a softer walk: feet placed toward the midline, hips sway and roll with the stride
        p.hipLZ = 0.035 * fem; p.hipRZ = -0.035 * fem;
        p.pelvisY = w * 0.13 * fem; p.pelvisZ = -wc * 0.06 * fem;
        p.chestY = -w * 0.07 * fem;
        p.shLZ -= 0.1 * fem; p.shRZ += 0.1 * fem;
        p.wrL = 0.25 * fem; p.wrR = 0.25 * fem;
      }
      if (B.masc > 0.5 && !run) { p.shLZ -= 0.04; p.shRZ += 0.04; }
    }
    const swing = (fq, a) => Math.sin(this.t * fq) * a;
    // ---- activities
    switch (anim) {
      case 'hammer': case 'chop': case 'mine': case 'build':
        p.shRX = 1.4 + swing(5, 0.7); p.elR = 0.6 + swing(5, 0.4); p.shLX = 0.6; p.elL = 0.8; lean = 0.15; break;
      case 'saw': p.shRX = 0.9 + swing(4, 0.25); p.elR = 1.0 + swing(4, 0.5); p.shLX = 0.7; p.elL = 0.9; lean = 0.25; break;
      case 'knead': case 'press':
        p.shLX = 0.9 + swing(3, 0.2); p.shRX = 0.9 + swing(3, 0.2); p.elL = 0.7; p.elR = 0.7; lean = 0.35 + swing(3, 0.05); break;
      case 'farm': case 'kneel': case 'garden': {
        // kneeling on one knee, working the soil with both hands
        p.hipLX = 1.5; p.knL = -1.5; p.anL = 0.05; p.hipRX = -0.12; p.knR = -1.5; p.anR = 1.0;
        lean = 0.5; p.shLX = 1.0 + swing(3, 0.25); p.shRX = 1.1 - swing(3, 0.25); p.elL = 0.5; p.elR = 0.5; p.headX = 0.35; break;
      }
      case 'pickup': case 'squat': {
        // a squat to reach the ground, knees together
        const k = anim === 'pickup' ? 0.85 + swing(2, 0.1) : 1;
        p.hipLX = 1.65 * k; p.hipRX = 1.65 * k; p.knL = -2.2 * k; p.knR = -2.2 * k; p.anL = 0.55 * k; p.anR = 0.55 * k;
        lean = 0.45 * k; p.shRX = 0.9 + 0.4 * k; p.elR = 0.2; p.shLX = 0.5 * k; p.elL = 0.9; p.hipLZ = -0.05; p.hipRZ = 0.05; p.headX = 0.3; break;
      }
      case 'bend': lean = 1.1; p.shLX = 1.2; p.shRX = 1.2; p.elL = 0.3; p.elR = 0.3; p.knL = -0.15; p.knR = -0.15; break;
      case 'weave': case 'sew': case 'type': case 'write': case 'examine':
        p.shLX = 0.7; p.shRX = 0.7; p.elL = 1.1 + swing(6, 0.1); p.elR = 1.1 + swing(7, 0.1); lean = 0.18; break;
      case 'serve': case 'reach': p.shRX = 1.2 + swing(2, 0.2); p.elR = 0.3; break;
      case 'lecture': case 'preach': case 'talk':
        p.shRX = 0.5 + swing(2.3, 0.3); p.elR = 1.0 + swing(3.1, 0.3); p.shRZ = 0.2; p.shLX = 0.3 + swing(1.7, 0.2); p.elL = 0.6; break;
      case 'play_music': p.shLX = 0.9; p.shLY = -0.6; p.shLZ = -0.35; p.elL = 1.5; p.shRX = 0.5; p.shRY = 0.7; p.elR = 1.4 + swing(8, 0.2); break;
      case 'eat': case 'drink': { const k = (Math.sin(this.t * 1.6) + 1) / 2; p.shRX = 0.55 + k * 0.35; p.shRY = 0.55; p.shRZ = 0.05; p.elR = 1.6 + k * 0.8; p.chestX = 0.05; break; }
      case 'wash': p.shLX = 0.9; p.shRX = 0.9; p.elL = 1.0 + swing(5, 0.4); p.elR = 1.0 - swing(5, 0.4); lean = 0.3; break;
      case 'dress': p.shLX = 1.3 + swing(2, 0.3); p.shRX = 1.3 - swing(2, 0.3); p.shLY = -0.8; p.shRY = 0.8; p.elL = 1.6; p.elR = 1.6; break;
      case 'pray': p.shLX = 0.6; p.shRX = 0.6; p.shLY = -0.95; p.shRY = 0.95; p.elL = 1.75; p.elR = 1.75; p.headX = 0.35; break;
      case 'stand_guard': p.shLZ = -0.04; p.shRZ = 0.04; p.chestX = -0.04; break;
      case 'look_around': p.headY = Math.sin(this.t * 0.8) * 0.9; break;
      case 'dizzy': { // just set down out of a capsule: a hand to the forehead, swaying, unsteady on their feet
        const sw = Math.sin(this.t * 2.1), sw2 = Math.sin(this.t * 1.3 + 1.0);
        p.shRX = 1.0; p.shRY = 0.5; p.shRZ = 0.25; p.elR = 2.45;
        p.shLX = 0.25 + sw * 0.15; p.shLZ = -0.35; p.elL = 0.3;
        p.headX = 0.15 + sw2 * 0.06; p.headZ = sw * 0.16; p.chestX = 0.06;
        p.knL = -0.2; p.knR = -0.2; lean = 0.08 + sw2 * 0.05; break;
      }
      case 'look_down': p.headX = 0.5; break;
      case 'nod': p.headX = 0.15 + swing(7, 0.15); break;
      case 'wave': p.shRZ = 2.5; p.shRX = 0.2; p.elR = 0.5 + swing(9, 0.45); p.headZ = 0.08; break;
      case 'embrace': p.shLX = 1.3; p.shRX = 1.3; p.shLY = -0.9; p.shRY = 0.9; p.shLZ = -0.2; p.shRZ = 0.2; p.elL = 1.3; p.elR = 1.3; break;
      case 'fight_stance': p.shLX = 1.0; p.shRX = 0.8; p.shLY = -0.6; p.shRY = 0.5; p.elL = 1.9; p.elR = 2.0; p.knL = -0.35; p.knR = -0.35; p.hipLX = 0.25; p.hipRX = 0.25; lean = 0.1; break;
      case 'vomit': lean = 0.8; p.shLX = 0.4; p.shRX = 0.4; break;
      case 'jump': p.hipLX = 0.6; p.hipRX = 0.6; p.knL = -1.0; p.knR = -1.0; p.shLX = -0.4; p.shRX = -0.4; break;
      case 'dance': this._dance(p, B, (o) => { hipsY += o.dy || 0; spin = o.spin || 0; }); break;
      case 'clap': { const k = (Math.sin(this.t * 9) + 1) / 2; p.shLX = 0.9; p.shRX = 0.9; p.shLY = -0.7 - k * 0.25; p.shRY = 0.7 + k * 0.25; p.elL = 1.2; p.elR = 1.2; break; }
      case 'cheer': {
        // jumping for joy: little hops with both arms thrown up, a twirl now and then
        const hop = Math.max(0, Math.sin(this.t * 7.5));
        hipsY += px(0.16) * hop; p.hipLX = 0.25 * hop; p.hipRX = 0.25 * hop; p.knL = -0.5 * hop; p.knR = -0.5 * hop;
        p.shLZ = -2.6 - swing(7.5, 0.2); p.shRZ = 2.6 + swing(7.5, 0.2); p.elL = 0.3; p.elR = 0.3; p.chestX = -0.12; p.headX = -0.2;
        if (Math.sin(this.t * 0.9) > 0.85) spin = 7;
        break;
      }
      case 'giddy': { // a happy little sway and clap for those past jumping
        const k = (Math.sin(this.t * 6) + 1) / 2; p.shLX = 0.9; p.shRX = 0.9; p.shLY = -0.7 - k * 0.25; p.shRY = 0.7 + k * 0.25; p.elL = 1.2; p.elR = 1.2;
        p.pelvisZ = swing(3, 0.07); p.headZ = swing(3, 0.1); p.headX = -0.12; break;
      }
      case 'cry': {
        // face in the hands, shoulders shaking with each sob
        const sob = Math.max(0, Math.sin(this.t * 5.5)) * (Math.sin(this.t * 0.7) > -0.3 ? 1 : 0.3);
        p.shLX = 1.55; p.shRX = 1.55; p.shLY = -0.55; p.shRY = 0.55; p.shLZ = 0.15; p.shRZ = -0.15; p.elL = 2.35; p.elR = 2.35;
        p.headX = 0.45 + sob * 0.06; p.chestX = 0.18 + sob * 0.05; p.spineX = 0.1; lean = 0.12;
        p.shLZ += sob * 0.05; p.shRZ -= sob * 0.05; p.knL = -0.12; p.knR = -0.05;
        break;
      }
      case 'despair': {
        // sinking down: first onto the knees, then forward onto the hands - head hanging, sobbing
        this.despT = (this.despT || 0) + dt;
        const k = clamp(this.despT / 2.5);                 // knees
        const f = clamp((this.despT - 4) / 2.5);           // forward onto all fours
        const sob = Math.max(0, Math.sin(this.t * 4.5));
        p.hipLX = 1.35 * k - 0.2 * f; p.hipRX = 1.35 * k - 0.2 * f; p.knL = -2.6 * k; p.knR = -2.6 * k; p.anL = 1.2 * k; p.anR = 1.2 * k;
        lean = 0.25 * k + 0.85 * f;
        // arms: first to the face, then down to the floor in front of the knees (palms on the ground)
        p.shLX = lerp(1.5, -1.25, f) + sob * 0.05 * (1 - f); p.shRX = lerp(1.5, -1.25, f); p.elL = lerp(2.3, 0.1, f); p.elR = lerp(2.3, 0.1, f);
        p.shLY = -0.5 * (1 - f); p.shRY = 0.5 * (1 - f); p.shLZ = -0.1 * f; p.shRZ = 0.1 * f;
        p.headX = 0.5 + sob * 0.08; p.chestX = 0.1 + sob * 0.06;
        break;
      }
      case 'rage': {
        // fists clenched, stamping, a fist shaken at the sky
        const st = Math.max(0, Math.sin(this.t * 6));
        p.hipLX = 0.5 * st; p.knL = -0.7 * st; p.shLX = 0.25; p.shLZ = -0.25; p.elL = 1.9; p.shRX = 2.6 + swing(12, 0.15); p.shRZ = 0.2; p.elR = 0.7 + swing(12, 0.3);
        p.chestX = 0.1; p.headX = -0.25; lean = 0.08; break;
      }
      case 'sulk': p.shLX = 0.42; p.shRX = 0.42; p.shLY = -1.25; p.shRY = 1.25; p.elL = 1.95; p.elR = 1.85; p.headX = 0.25; p.headZ = 0.12;
        p.pelvisZ = 0.06; p.knR = -0.3; p.anR = 0.2; break;
      case 'phone': p.shRX = 1.0; p.shRY = 0.9; p.shRZ = 0.35; p.elR = 2.5; p.headZ = 0.12; p.shLX = 0.15; p.elL = 0.5; break;
      case 'faint': case 'down': case 'unconscious': case 'dead': lieDown = 1; break;
      case 'sleep': lieDown = s.sit ? 0 : 1; break;
      case 'crouch': case 'sneak': p.hipLX += 0.9; p.hipRX += 0.9; p.knL -= 1.5; p.knR -= 1.5; p.anL += 0.6; p.anR += 0.6; lean += 0.35; break;
      default: break;
    }
    // ---- poses (server-chosen or idle) - never on the dead, who lie straight and still
    if (!s.dead) this._pose(p, s.pose, B);
    else { p.shLZ = -0.25; p.shRZ = 0.25; p.elL = 0.2; p.elR = 0.25; p.headZ = 0.25; p.knL = -0.1; p.knR = -0.05; }
    // ---- the body shows the feeling: posture, tension and tremble layered over whatever they are doing
    const busyAnim = ['cheer', 'giddy', 'cry', 'despair', 'rage', 'sulk', 'dance', 'sleep', 'down', 'dead', 'faint', 'unconscious', 'fight_stance'].includes(anim);
    if (!lieDown && !busyAnim) this._emotionLayer(p, s, B, moving, (o) => { if (o.lean) lean += o.lean; if (o.dy) hipsY += o.dy; });
    // ---- a flinch (a blow, a fright): the head jerks back, the shoulders come up and in
    if (s.flinch > 0.01 && !lieDown) {
      const f = clamp(s.flinch);
      p.headX = (p.headX || 0) - 0.3 * f; p.headZ = (p.headZ || 0) + 0.1 * f; p.chestX -= 0.12 * f;
      p.shLZ += 0.14 * f; p.shRZ -= 0.14 * f; p.elL = Math.max(p.elL, 0.6 * f); p.elR = Math.max(p.elR, 0.6 * f);
    }
    // ---- held in a Display Stand's field (display_pose.js): the cuffs pose the floating body, the person's own state
    // (struggle, sag, a flinch, dizziness, the mode's head) moves it; out cold or dozing they hang limp, never lie down
    if (s.disp) { const o = displayPose(this, p, s, dt); lieDown = 0; hipsY = o.hipsY; lean = o.lean; }
    if ((s.crouch || s.duck) && !s.disp) { p.hipLX += 0.7; p.hipRX += 0.7; p.knL -= 1.2; p.knR -= 1.2; p.anL += 0.45; p.anR += 0.45; lean += s.duck ? 0.45 : 0.3; }
    if (s.sit && !lieDown && !s.disp) {
      hipsY = px(0.04) + B.legD * 0.3; p.hipLX = 1.5; p.hipRX = 1.5; p.knL = -1.45; p.knR = -1.45; p.anL = 0; p.anR = 0;
      if (fem > 0.5) { p.hipLZ = 0.06; p.hipRZ = -0.06; p.knL = -1.35; p.knR = -1.55; }
      if (anim === 'idle' || anim === 'sit') { p.shLX = 0.35; p.shRX = 0.35; p.elL = 0.75; p.elR = 0.75; if (fem > 0.5) { p.shLY = -0.35; p.shRY = 0.35; } }
    }
    if (s.held && !s.dead && !s.disp && !['hammer', 'chop', 'mine', 'saw', 'build', 'eat', 'drink', 'play_music', 'dance'].includes(anim) && !s.pose) {
      p.elR = Math.max(p.elR, 0.7); p.shRX = Math.max(p.shRX, 0.25);
    }
    // ---- foot planting on steps and slabs (two-bone IK on each leg)
    if (!moving && !lieDown && !s.sit && !s.disp && ctx.ground && anim !== 'farm' && anim !== 'pickup' && anim !== 'squat' && anim !== 'kneel') {
      const gl = px(ctx.ground(-1)), gr = px(ctx.ground(1));
      for (const [side, gh] of [['L', gl], ['R', gr]]) {
        if (gh > px(0.02) && gh < px(0.6)) {
          const L1 = B.thighLen, L2 = B.shinLen;
          const D = clamp(L1 + L2 - gh, Math.abs(L1 - L2) + 0.01, L1 + L2 - 0.001);
          const kneeA = Math.PI - Math.acos(clamp((L1 * L1 + L2 * L2 - D * D) / (2 * L1 * L2), -1, 1));
          const hipA = Math.acos(clamp((L1 * L1 + D * D - L2 * L2) / (2 * L1 * D), -1, 1));
          p['hip' + side + 'X'] += hipA; p['kn' + side] -= kneeA; p['an' + side] += kneeA - hipA;
        }
      }
    }
    // ---- keep the feet (or a kneeling knee) on the ground: the pelvis height follows the lowest point of the legs
    if (!s.sit && !lieDown && !s.disp && anim !== 'jump') {
      const low = (h, kn) => { const ky = -B.thighLen * Math.cos(h); return Math.min(ky, ky - B.shinLen * Math.cos(h + kn)); };
      const lowest = Math.min(low(p.hipLX, p.knL), low(p.hipRX, p.knR));
      hipsY = -lowest + (hipsY - B.legLen);           // keep extra offsets (dance bounce, stance) on top
    }
    // ---- smoothing towards the targets
    const k = 1 - Math.exp(-dt * 12);
    const c = this.cur;
    for (const key in p) c[key] = c[key] === undefined ? p[key] : lerp(c[key], p[key], k);
    for (const key in c) if (!(key in p) && typeof c[key] === 'number' && !['lie', 'hipsY', 'lean', 'spin'].includes(key)) c[key] = lerp(c[key], 0, k);
    const j = this.j;
    c.lie = lerp(c.lie || 0, lieDown, 1 - Math.exp(-dt * 4));
    c.hipsY = lerp(c.hipsY ?? hipsY, hipsY - bob, k);
    c.lean = lerp(c.lean || 0, lean, k);
    j.hips.position.y = lerp(c.hipsY, px(this.dims.H * 0.09), c.lie);
    this.spinA = spin ? ((this.spinA || 0) + spin * dt) % (Math.PI * 2) : (this.spinA || 0) + angleDiff(this.spinA || 0, 0) * k;
    // lying down (sleep, fainting, death): turn over and lie back, head toward the facing (the pillow), face up,
    // resting on the back rather than sinking into the bed or the ground
    this.root.rotation.set(-c.lie * Math.PI / 2, this.spinA + c.lie * Math.PI, 0);
    this.root.position.y = c.lie * (B.hipsD / 2 + B.hipsZ + 0.1) * S;
    j.hips.rotation.set(0, c.pelvisY || 0, c.pelvisZ || 0);
    j.spine.rotation.set(c.lean * 0.6 + (c.spineX || 0), -(c.pelvisY || 0) * 0.5, c.spineZ || 0);
    j.chest.rotation.set(c.lean * 0.4 + (c.chestX || 0), c.chestY || 0, c.chestZ || 0);
    j.shoulderL.rotation.set(c.shLX, c.shLY || 0, c.shLZ); j.shoulderR.rotation.set(c.shRX, c.shRY || 0, c.shRZ);
    j.elbowL.rotation.x = c.elL; j.elbowR.rotation.x = c.elR;
    j.hipL.rotation.set(c.hipLX, 0, c.hipLZ || 0); j.hipR.rotation.set(c.hipRX, 0, c.hipRZ || 0);
    j.kneeL.rotation.x = c.knL; j.kneeR.rotation.x = c.knR;
    j.ankleL.rotation.x = c.anL; j.ankleR.rotation.x = c.anR;
    // ---- skirts follow the legs
    if (this.skirts.length) {
      const fwd = Math.max(0, c.hipLX, c.hipRX), back = Math.max(0, -Math.min(c.hipLX, c.hipRX));
      const spread = Math.max(0, -(c.hipLZ || 0), c.hipRZ || 0);
      const shin = Math.max(c.hipLX + c.knL, c.hipRX + c.knR);
      for (const sk of this.skirts) sk.update({ fwd, back, spread, shin });
    }
    // ---- look-at with neck and head limits; the server turns the body when the target leaves the cone
    // pitch: positive bows the head (looks down)
    let tyaw = 0, tpitch = c.headX || 0;
    if (s.look && s.look[0] !== 'yaw' && ctx.worldPos) {
      const eye = ctx.worldPos.clone(); eye.y += this.dims.H * 0.9;
      const dx = s.look[0] - eye.x, dy = s.look[1] - eye.y, dz = s.look[2] - eye.z;
      const yawTo = Math.atan2(-dx, -dz);
      tyaw = angleDiff((s.yaw || 0) + (this.spinA || 0), yawTo);
      tpitch = -Math.atan2(dy, Math.hypot(dx, dz)) + (c.headX || 0) * 0.5;
    } else if (c.headY) tyaw = c.headY;
    if (c.lie > 0.3) { tyaw = 0; tpitch = 0; }        // lying down: the head rests
    const lim = 1.22;  // ~70 degrees
    const hy = clamp(tyaw, -lim, lim), hp = clamp(tpitch, -0.5, 0.6);
    this.headYaw = lerp(this.headYaw, hy, 1 - Math.exp(-dt * 6));
    this.headPitch = lerp(this.headPitch, hp, 1 - Math.exp(-dt * 6));
    j.neck.rotation.set(-this.headPitch * 0.35, this.headYaw * 0.4, 0);
    j.head.rotation.set(-this.headPitch * 0.65, this.headYaw * 0.6, (c.headZ || 0) + Math.sin(this.t * 0.7) * 0.015);
    // eyes: what the head can't turn to, the eyes follow (iris moves a texel left/right, up/down)
    const ey = clamp(tyaw - hy, -0.5, 0.5), ep = clamp(tpitch - hp, -0.4, 0.4);
    this.eyeYaw = lerp(this.eyeYaw, ey + Math.sin(this.t * 0.37) * 0.05, 1 - Math.exp(-dt * 18));
    this.eyePitch = lerp(this.eyePitch, ep, 1 - Math.exp(-dt * 18));
    // ---- face: blinking, expression, talking
    const [en, ei] = s.expr || ['neutral', 0];
    // (held in a field, the eyes follow the person's state too: squeezed shut enduring it, half-lidded hanging limp)
    // (a portrait sets the lids itself: half-lidded and tired, shut asleep - upright, not lying down)
    const lids = Number.isFinite(s.lids) ? clamp(s.lids) : s.disp && Number.isFinite(s.disp.ey) ? clamp(s.disp.ey) : 1;
    const shut = lids < 0.3 && !(s.sleep || s.dead || s.uncon);
    const closed = !!(s.sleep || s.dead || s.uncon || lids < 0.3);
    this.blinkT -= dt;
    if (this.blinkT <= 0) { this.blink = 0.16; this.blinkT = 1.8 + Math.random() * 4.5; if (Math.random() < 0.12) this.blinkT = 0.35; }
    this.blink = Math.max(0, this.blink - dt);
    const open = closed ? 0 : Math.min(lids, this.blink > 0 ? (this.blink > 0.11 || this.blink < 0.04 ? 0.5 : 0.1) : 1);
    let talk = 0;
    if (s.speech && (!closed || shut)) {
      this.talkT += dt;
      talk = (Math.sin(this.talkT * 15) * 0.5 + 0.5) * (Math.sin(this.talkT * 2.7) > -0.55 ? 1 : 0.05);
    } else this.talkT = 0;
    const blush = en === 'blushing' || en === 'smitten' || en === 'ashamed' ? clamp(ei * 1.5) : 0;
    if (!ctx.far) {
      const g = [clamp(this.eyeYaw / 0.22, -1, 1), clamp(this.eyePitch / 0.22, -1, 1)];
      // (eyes shut in the field keep the face's feeling - a pained squeeze reads as shut - rather than a sleepy face)
      this.face.update({ expr: [closed && !s.dead && !shut ? 'sleepy' : en, ei], open, gaze: g, talk, blush, closed: closed && !(shut && en === 'pain'), dead: s.dead });
    }
    // ---- hair, tails and capes sway with movement
    for (const h of this.hinges) {
      const tgt = h.cape ? 0.2 + clamp(speed * 0.12, 0, 0.7) : clamp(speed * 0.07, 0, 0.35) * h.sway;
      const wob = Math.sin(this.t * (moving ? 6 : 1.6) + h.k) * (moving ? 0.07 : 0.025) * h.sway;
      h.piv.rotation.x = lerp(h.piv.rotation.x, tgt + wob - (c.lean || 0) * 0.5, 1 - Math.exp(-dt * 6));
      if (h.swing) h.piv.rotation.z = lerp(h.piv.rotation.z, Math.sin(this.t * 1.3 + h.k) * 0.06 + (c.pelvisY || 0) * 0.3 * h.side, 1 - Math.exp(-dt * 5));
    }
    this.setHeld(s.held || null);
  }

  // emotional body language. s.em = [strongest feeling, intensity], s.cold = cold stress, s.pain = pain
  _emotionLayer(p, s, B, moving, set) {
    const [emo, xi] = s.em || [null, 0];
    const k = clamp(xi);
    const free = !s.pose && !s.sit;                  // arms are free unless a pose or a seat already uses them
    const t = this.t;
    if (s.cold > 0.4) {                               // shivering: a fast fine tremble, arms in when standing
      const sh = Math.sin(t * 34) * 0.03 * s.cold;
      p.chestX += 0.06 * s.cold + sh; p.headX = (p.headX || 0) + 0.12 * s.cold;
      if (free && !moving) { p.shLX = 0.7; p.shRX = 0.7; p.shLY = -1.05; p.shRY = 1.05; p.elL = 2.0; p.elR = 2.0; p.shLZ = 0.18 + sh; p.shRZ = -0.18 - sh; }
    }
    if (s.pain > 0.45) { p.chestX += 0.1 * s.pain; set({ lean: 0.08 * s.pain }); if (free && !moving) { p.shRX = 0.9; p.elR = 1.4; } }
    if (!emo || k < 0.15) return;
    switch (emo) {
      case 'joy': case 'contentment': case 'gratitude': case 'hope': {
        p.chestX -= 0.06 * k; p.headX = (p.headX || 0) - 0.1 * k;
        if (!moving) { set({ dy: Math.max(0, Math.sin(t * 5)) * 0.012 * k }); p.pelvisZ += Math.sin(t * 2.5) * 0.04 * k; }
        else { p.shLX *= 1 + 0.4 * k; p.shRX *= 1 + 0.4 * k; set({ dy: Math.abs(Math.sin(this.phase)) * 0.02 * k }); }
        break;
      }
      case 'pride': p.chestX -= 0.1 * k; p.headX = (p.headX || 0) - 0.15 * k; if (free && !moving && k > 0.5) this._pose(p, 'hands_on_hips', B); break;
      case 'affection': case 'attraction':
        p.headZ = (p.headZ || 0) + 0.12 * k; p.pelvisZ += Math.sin(t * 1.6) * 0.05 * k;
        if (free && !moving && k > 0.4) this._pose(p, 'hands_clasped', B); break;
      case 'embarrassment': case 'shame':
        p.headX = (p.headX || 0) + 0.35 * k; p.chestX += 0.08 * k; if (free && !moving && k > 0.35) this._pose(p, 'shy', B); break;
      case 'sadness': case 'grief': case 'loneliness': {
        // slumped: shoulders rolled in, head hanging, a slower heavier walk
        p.chestX += 0.18 * k; p.spineX += 0.08 * k; p.headX = (p.headX || 0) + 0.38 * k;
        p.shLZ += 0.12 * k; p.shRZ -= 0.12 * k; p.shLX *= 1 - 0.5 * k; p.shRX *= 1 - 0.5 * k;
        if (free && !moving && k > 0.55 && emo === 'loneliness') this._pose(p, 'hug_self', B);
        if (k > 0.7 && !moving) p.shLZ += Math.max(0, Math.sin(t * 5)) * 0.03;           // a sob
        break;
      }
      case 'fear': case 'anxiety': {
        // hunched and tense, a tremble, eyes darting
        const tr = Math.sin(t * 27) * 0.02 * k;
        p.chestX += 0.12 * k + tr; p.shLZ += 0.08 * k; p.shRZ -= 0.08 * k; p.headY = (p.headY || 0) + Math.sin(t * 2.3) * 0.35 * k;
        if (free && !moving) { p.elL = Math.max(p.elL, 1.1 * k); p.elR = Math.max(p.elR, 1.1 * k); p.shLX = Math.max(p.shLX, 0.35 * k); p.shRX = Math.max(p.shRX, 0.35 * k); }
        if (emo === 'anxiety' && free && !moving) { p.shLY = -0.7 * k; p.shRY = 0.7 * k; p.elL = 1.4 + Math.sin(t * 4) * 0.15; p.elR = 1.4 - Math.sin(t * 4) * 0.15; }
        break;
      }
      case 'anger': case 'jealousy': {
        // fists, squared shoulders, chin forward, a heavier stamp to the step
        p.chestX -= 0.04 * k; p.headX = (p.headX || 0) + 0.12 * k; p.shLZ -= 0.12 * k; p.shRZ += 0.12 * k;
        if (free) { p.elL = Math.max(p.elL, 0.9 * k); p.elR = Math.max(p.elR, 0.9 * k); }
        if (!moving && k > 0.5 && free) { p.shRX = 0.4 + Math.max(0, Math.sin(t * 3)) * 0.8 * (k - 0.5); }
        break;
      }
      case 'disgust': set({ lean: -0.08 * k }); p.headY = (p.headY || 0) + 0.4 * k; p.headX = (p.headX || 0) - 0.1 * k;
        if (free && !moving && k > 0.4) { p.shRX = 0.9; p.elR = 1.6; } break;
      case 'surprise': p.headX = (p.headX || 0) - 0.2 * k; set({ lean: -0.06 * k }); if (free && k > 0.4) { p.shLX = 0.5 * k; p.shRX = 0.5 * k; p.elL = 1.3 * k; p.elR = 1.3 * k; } break;
      case 'boredom':
        p.chestX += 0.1 * k; p.headX = (p.headX || 0) + 0.1 * k; p.pelvisZ += 0.07 * k;
        if (!moving && free) { p.headY = (p.headY || 0) + Math.sin(t * 0.4) * 0.6 * k; if (Math.sin(t * 0.21) > 0.9) { p.shLZ -= 0.3; p.shRZ += 0.3; } } break;
      case 'curiosity': set({ lean: 0.06 * k }); p.headZ = (p.headZ || 0) + 0.15 * k; break;
      default: break;
    }
  }

  _pose(p, pose, B) {
    switch (pose) {
      case 'hands_on_hips': p.shLZ = -0.7; p.shRZ = 0.7; p.shLX = -0.2; p.shRX = -0.2; p.shLY = -1.45; p.shRY = 1.45; p.elL = 1.6; p.elR = 1.6; break;
      case 'hand_on_hip': p.shLZ = -0.7; p.shLX = -0.2; p.shLY = -1.45; p.elL = 1.6; p.pelvisZ = (p.pelvisZ || 0) + 0.06 * (1 + B.fem); p.headZ = 0.06; break;
      case 'hand_on_belly': p.shRX = 0.55; p.shRY = 0.75; p.shRZ = 0.12; p.elR = 1.55; p.shLX = -0.3; p.shLY = 0.85; p.shLZ = -0.1; p.elL = 1.1; p.chestX = -0.06; break;
      case 'arms_crossed': p.shLX = 0.42; p.shRX = 0.42; p.shLY = -1.25; p.shRY = 1.25; p.shLZ = 0.0; p.shRZ = 0.0; p.elL = 1.95; p.elR = 1.85; break;
      case 'arms_behind_back': p.shLX = -0.35; p.shRX = -0.35; p.shLY = 0.9; p.shRY = -0.9; p.shLZ = -0.12; p.shRZ = 0.12; p.elL = 0.9; p.elR = 0.9; p.chestX = -0.05; break;
      case 'hands_clasped': p.shLX = 0.3; p.shRX = 0.3; p.shLY = -0.85; p.shRY = 0.85; p.shLZ = 0.05; p.shRZ = -0.05; p.elL = 0.8; p.elR = 0.8; p.headX = 0.12; p.knL = -0.2; p.hipLZ = 0.06; break;
      case 'head_tilt': p.headZ = 0.24; p.shLX = -0.25; p.shRX = -0.25; p.shLY = 0.9; p.shRY = -0.9; p.elL = 0.9; p.elR = 0.9; p.pelvisZ = (p.pelvisZ || 0) - 0.05; break;
      case 'thinking': p.shLX = 0.42; p.shLY = -1.25; p.elL = 1.9; p.shRX = 0.75; p.shRY = 0.55; p.elR = 2.3; p.headX = 0.1; p.headZ = -0.08; break;
      case 'hair_tuck': p.shRX = 0.9; p.shRZ = 0.8; p.shRY = 0.6; p.elR = 2.4; p.headZ = -0.14; p.shLX = 0.2; p.elL = 0.4; break;
      case 'shy': p.shLX = 0.3; p.shRX = 0.3; p.shLY = -0.85; p.shRY = 0.85; p.elL = 0.8; p.elR = 0.8; p.headX = 0.28; p.headZ = 0.1; p.knR = -0.35; p.hipRZ = -0.08; p.anR = 0.25; break;
      case 'cover_body': p.shLX = 0.45; p.shLY = -1.25; p.shLZ = 0.05; p.elL = 1.95; p.shRX = 0.3; p.shRY = 1.1; p.shRZ = -0.05; p.elR = 1.2; p.headX = 0.35; p.knL = -0.25; p.knR = -0.25; p.hipLZ = 0.05; p.hipRZ = -0.05; break;
      // pulled along on a chain and fighting it: leaning back, both hands on the chain in front, heels dug in
      case 'dragged': p.shLX = 1.15; p.shRX = 1.15; p.shLY = -0.55; p.shRY = 0.55; p.shLZ = 0.05; p.shRZ = -0.05; p.elL = 0.9; p.elR = 0.9;
        p.chestX = -0.26; p.headX = -0.12; p.knL -= 0.35; p.knR -= 0.2; p.hipLX += 0.25; p.hipRX += 0.1; break;
      // both hands at the throat, pulling at the collar
      case 'collar_tug': { const j = Math.sin(this.t * 7.5) * 0.07;
        p.shLX = 1.05 + j; p.shRX = 1.05 - j; p.shLY = -1.05; p.shRY = 1.05; p.shLZ = 0.15; p.shRZ = -0.15; p.elL = 2.35; p.elR = 2.35;
        p.headX = -0.18; p.headZ = j * 0.6; break; }
      case 'cower': p.shLX = 1.35; p.shRX = 1.35; p.shLY = -0.7; p.shRY = 0.7; p.shLZ = 0.1; p.shRZ = -0.1; p.elL = 2.1; p.elR = 2.1; p.knL -= 0.6; p.knR -= 0.6; p.hipLX += 0.4; p.hipRX += 0.4; p.headX = 0.4; break;
      case 'hands_on_counter': p.shLX = 0.65; p.shRX = 0.65; p.shLY = -0.3; p.shRY = 0.3; p.elL = 0.45; p.elR = 0.45; break;
      case 'wave': p.shRZ = 2.5; p.shRX = 0.2; p.elR = 0.5 + Math.sin(this.t * 9) * 0.45; p.headZ = 0.08; break;
      case 'hug_self': { // cold or lonely: arms wrapped around the body, a shiver now and then
        const sh = Math.sin(this.t * 31) * 0.025;
        p.shLX = 0.75; p.shRX = 0.75; p.shLY = -1.1; p.shRY = 1.1; p.shLZ = 0.2; p.shRZ = -0.2; p.elL = 2.1; p.elR = 2.1;
        p.chestX = 0.12 + sh; p.headX = 0.2; p.shLZ += sh; p.shRZ -= sh; break;
      }
      case 'hands_to_fire': p.shLX = 1.2; p.shRX = 1.2; p.shLY = -0.25; p.shRY = 0.25; p.elL = 0.35; p.elR = 0.35; p.chestX = 0.05; break;
      case 'tend_wound': p.shLX = 1.3; p.shRX = 1.2; p.shLY = -0.4; p.shRY = 0.5; p.elL = 1.0; p.elR = 1.2; p.headX = 0.5; break;
      case 'stretch': { const k = (Math.sin(this.t * 0.8) + 1) / 2; p.shLZ = -2.7 - k * 0.2; p.shRZ = 2.7 + k * 0.2; p.elL = 0.25; p.elR = 0.25; p.chestX = -0.1 * k; p.headX = -0.15; break; }
      // a portrait's own (selfview.js), close up: a bite - the food to the mouth and down again
      case 'bite': {
        const k = Math.pow(Math.max(0, Math.sin(this.t * 2.2)), 0.6);
        p.shRX = 0.5 + 0.58 * k; p.shRY = 0.15 + 0.5 * k; p.shRZ = 0.05; p.elR = 1.4 + 0.9 * k; p.headX = (p.headX || 0) + 0.06 * k; break;
      }
      // ... and a sip - the drink raised, the head tipped back to it
      case 'sip': {
        const k = Math.pow(clamp(Math.sin(this.t * 1.5) * 1.3), 0.7);
        p.shRX = 0.55 + 0.62 * k; p.shRY = 0.1 + 0.45 * k; p.shRZ = 0.08; p.elR = 1.5 + 0.85 * k; p.headX = (p.headX || 0) - 0.24 * k; break;
      }
      default: break;
    }
  }

  // dances cycle through variations: arms raised, hip sway, twirl, bounce, side steps
  _dance(p, B, set) {
    const t = this.t, seedOff = (B.legLen * 7) % 4;
    const v = Math.floor(t / 7 + seedOff) % 5;
    const beat = t * 4.2;
    const b = Math.sin(beat), b2 = Math.sin(beat * 0.5);
    const fem = B.fem;
    if (v === 0) {           // arms raised, swaying
      p.shLZ = -2.5 - b * 0.2; p.shRZ = 2.5 - b * 0.2; p.elL = 0.4; p.elR = 0.4; p.pelvisZ = b * 0.08; p.pelvisY = b2 * 0.12; p.headZ = b * 0.08;
      p.knL = -0.2 - Math.max(0, b) * 0.3; p.knR = -0.2 - Math.max(0, -b) * 0.3;
    } else if (v === 1) {    // hip sway with a hand on the hip
      p.shLZ = -0.7; p.shLX = -0.2; p.shLY = -1.45; p.elL = 1.6; p.shRZ = 0.6 + b * 0.3; p.shRX = 0.4; p.elR = 1.2 + b * 0.3;
      p.pelvisZ = b * (0.1 + fem * 0.05); p.pelvisY = b * 0.15; p.chestZ = -b * 0.06; p.headZ = -b * 0.06;
      p.knL = -0.15 - Math.max(0, b) * 0.35; p.knR = -0.15 - Math.max(0, -b) * 0.35;
    } else if (v === 2) {    // twirl
      p.shLZ = -1.2; p.shRZ = 1.2; p.elL = 0.3; p.elR = 0.3; p.headX = -0.1;
      set({ spin: 3.2 });
    } else if (v === 3) {    // bounce and clap
      const k = (Math.sin(beat * 2) + 1) / 2;
      p.shLX = 0.9; p.shRX = 0.9; p.shLY = -0.7 - k * 0.25; p.shRY = 0.7 + k * 0.25; p.elL = 1.2; p.elR = 1.2;
      p.knL = -0.35 * k; p.knR = -0.35 * k; p.hipLX = 0.15 * k; p.hipRX = 0.15 * k;
      set({ dy: -k * 0.6 });
    } else {                 // side steps, arms swinging
      p.hipLZ = -Math.max(0, b) * 0.25; p.hipRZ = Math.max(0, -b) * 0.25; p.shLX = b * 0.6; p.shRX = -b * 0.6; p.elL = 0.8; p.elR = 0.8;
      p.pelvisZ = b * 0.06; p.headZ = b * 0.05;
    }
  }
}
