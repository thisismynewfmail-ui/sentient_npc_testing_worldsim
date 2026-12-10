// People and creatures. People are the blocky, skin-textured figures of person.js (skins from skin.js,
// faces from face.js); creatures get simple rigs by body plan, and the walking dead reuse the person model.
import * as THREE from 'three';
import { hexToRgb, rng } from './util.js';
import { setReg } from './reg.js';
import { HumanModel, setPersonOptions, shadedMaterial } from './person.js';
import { makeItemMesh } from './itemmesh.js';

export { HumanModel, setPersonOptions, shadedMaterial, makeItemMesh };
export function initModels(reg) { setReg(reg); }

// ----------------------------------------------------------------------------- creatures
// A creature is a rig of blocks by body plan (legs on hip pivots, a head on a neck pivot at the front (-z), a tail,
// wings), sized from the species' height and width, with the species' own features on top (ears, horns, antlers,
// beards, manes, humps, ringed or bushy tails, crowns, glowing stripes - LOOK).  The server sends what the animal
// is doing (anim: idle, walk, run, graze, drink, eat, sleep, alert, stalk, attack, warn, fly, swim) and update()
// blends into each pose: a walk cycle and head bob with the ground speed, the head down to graze or drink, lying
// down to sleep (legs folded, head down, birds' heads tucked), head up when alert, crouched when stalking, a lunge
// to bite, rearing up to warn, wings beating in flight.
const BODY = {
  quadruped: { len: 1.25, legs: 4, legH: 0.45, neck: 0.25, head: 0.32, tail: 0.4 },
  small: { len: 1.0, legs: 4, legH: 0.3, neck: 0.05, head: 0.45, tail: 0.15 },
  bird: { len: 0.9, legs: 2, legH: 0.3, neck: 0.15, head: 0.35, tail: 0.3, wings: true },
  fish: { len: 1.6, legs: 0, legH: 0, neck: 0, head: 0.35, tail: 0.5 },
  insect: { len: 0.9, legs: 8, legH: 0.35, neck: 0, head: 0.35, tail: 0.25 },
  reptile: { len: 2.6, legs: 4, legH: 0.25, neck: 0.1, head: 0.45, tail: 1.2 },
};

// species -> body-plan overrides and features (colours are hex strings; 'coat' features take the animal's coat)
const LOOK = {
  deer: { ears: 0.8, antlers: 'deer', tailK: 0.4, rump: '#e8dcc4' },
  elk: { legH: 0.5, neck: 0.36, head: 0.28, ears: 0.8, antlers: 'elk', mane: '#4a3424', legC: '#3e2c1e', rump: '#d8c49a', tailK: 0.3 },
  rabbit: { ears: 2.6, tailK: 0.3, puff: '#f2eee6' },
  snow_hare: { ears: 3.0, tailK: 0.3, puff: '#ffffff', feet: true, legH: 0.34 },
  horse: { neck: 0.4, head: 0.3, ears: 0.8, mane: '#2e2218', tailK: 1.2, tailC: '#2e2218' },
  boar: { legH: 0.38, ears: 0.7, snout: '#5a4438', tusks: true, bristle: '#3a2c24', tailK: 0.5 },
  goat: { ears: 0.8, horns: 'goat', beard: 0.5, tailK: 0.3 },
  mountain_goat: { ears: 0.8, horns: 'spike', beard: 0.8, skirt: 0.3, hoof: '#2a2620', tailK: 0.25 },
  yak: { legH: 0.38, neck: 0.15, head: 0.3, horns: 'yak', skirt: 0.5, hump: 0.45, tailK: 0.9 },
  camel: { neck: 0.45, head: 0.28, ears: 0.6, hump: 0.55, tailK: 0.5 },
  cow: { ears: 0.8, horns: 'cow', tailK: 0.8 },
  sheep: { ears: 0.8, wool: true, tailK: 0.3 },
  pig: { legH: 0.32, ears: 0.8, snout: '#e8a0a0', tailK: 0.25 },
  wolf: { ears: 1.4, tailL: 0.5, bushy: 1.2 },
  rad_hound: { ears: 1.4, tailK: 0.8 },
  fox: { ears: 1.5, tailL: 0.7, bushy: 1.7, tailC: '#d06a20', tip: '#f4efe6', legC: '#3a2418' },
  white_fox: { ears: 1.1, tailL: 0.75, bushy: 2.0, tip: '#f8f8f8' },
  dog: { ears: 1.0, tailK: 0.8 },
  cat: { ears: 1.4, tailL: 0.8 },
  bear: { ears: 0.7, tailK: 0.2, neck: 0.2, rears: true },
  polar_bear: { ears: 0.6, tailK: 0.2, neck: 0.25, rears: true },
  lion: { ears: 0.7, tailL: 0.7, maneM: '#7a4e22', tip: '#5a3a1e' },
  jaguar: { ears: 1.0, tailL: 0.75 },
  marmot: { legH: 0.22, ears: 0.6, chubby: true, tailL: 0.35, tailC: '#5a4028', sits: true },
  red_panda: { legH: 0.26, ears: 0.9, mask: '#f4f0e8', legC: '#2a1a14', ring: '#f0d8b8', tailL: 0.9, bushy: 1.6, sits: true },
  scavenger_rat: { ears: 0.8, tailK: 1.4 },
  crane: { legH: 0.48, neck: 0.42, head: 0.16, legC: '#2a2a2a', crown: '#c8282a', beak: '#6a6a5a', beakL: 1.6, tailC: '#202020', tailK: 0.8 },
  pheasant: { legH: 0.22, head: 0.3, legC: '#8a7a6a', beak: '#d8c890', tailK: 3.2, tailC: '#8a5a2a', headM: '#1e5a3a', wattle: '#c82020' },
  parrot: { beak: '#e8d040', head: 0.38, tailK: 1.4, tailC: '#d02a20' },
  vulture: { beak: '#c8b890', head: 0.32, ruff: '#e8e0d0' },
  chicken: { beak: '#e8a030', comb: '#d02020', legC: '#e8b040' },
  ember_lizard: { glow: '#ff7a1a', spines: true, legH: 0.3 },
  crocodile: { spines: true },
  bee: { stripes: true },
  crab: { claws: true },
  scorpion: { claws: true, sting: true, tailL: 0.8 },
};
// the big animals that rear up on their hind legs to warn someone off
const REARS = { bear: 0.55, polar_bear: 0.55, horse: 0.45, elk: 0.4, yak: 0.25, mountain_goat: 0.35, goat: 0.35, boar: 0.2 };

export class CreatureModel {
  constructor(snap) {
    this.group = new THREE.Group();
    this.t = Math.random() * 10;
    this.phase = 0;
    this.sp = snap.sp;
    this.coatKey = snap.coat;
    this.sizeKey = snap.size || 1;
    this.k = { sleep: 0, down: 0, up: 0, low: 0, fly: snap.air ? 1 : 0, rear: 0, sit: 0, swim: 0, bite: 0 };
    this.build(snap);
  }
  dispose() {
    // the walking dead, skeletons, ghouls and night stalkers are person models: those free themselves (their heads
    // carry two materials, skin and face - an array, which has no dispose(): calling it threw, and the throw stopped
    // the entity list from ever removing anything after them - see entities.js _remove)
    if (this.human) this.human.dispose();
    this.group.traverse((o) => {
      if (o.geometry) o.geometry.dispose();
      const ms = Array.isArray(o.material) ? o.material : o.material ? [o.material] : [];
      for (const m of ms) { if (m.map && !m.map.isShared) m.map.dispose(); m.dispose(); }
    });
    if (this.group.parent) this.group.parent.remove(this.group);
  }
  _mat(c) { return shadedMaterial({ color: new THREE.Color(c) }); }
  _box(w, h, d, mat, parent, x = 0, y = 0, z = 0) {
    const m = new THREE.Mesh(new THREE.BoxGeometry(Math.max(0.01, w), Math.max(0.01, h), Math.max(0.01, d)), mat);
    m.position.set(x, y, z);
    parent.add(m);
    return m;
  }
  build(snap) {
    if (snap.model === 'biped') return this._biped(snap);
    const sp = snap.sp;
    const look = LOOK[sp] || {};
    const plan = Object.assign({}, BODY[snap.model] || BODY.quadruped);
    for (const k of ['legH', 'neck', 'head']) if (look[k] !== undefined) plan[k] = look[k];
    const sz = snap.size || 1;
    const H = (snap.h || 1) * sz, Wd = (snap.w || 0.4) * sz * 2;
    const coat = new THREE.Color(...hexToRgb(snap.coat || '#806040').map((v) => v / 255));
    const mat = shadedMaterial({ color: coat });
    const dark = shadedMaterial({ color: coat.clone().multiplyScalar(0.55) });
    if (snap.spots) {
      const c = document.createElement('canvas'); c.width = c.height = 32;
      const g = c.getContext('2d'); g.fillStyle = '#' + coat.getHexString(); g.fillRect(0, 0, 32, 32);
      const r = rng(snap.id || 'x');
      g.fillStyle = 'rgba(30,24,20,0.85)'; for (let k = 0; k < 7; k++) { g.beginPath(); g.ellipse(r() * 32, r() * 32, 2 + r() * 4, 2 + r() * 3, r() * 3, 0, 7); g.fill(); }
      if (sp === 'cow') { g.fillStyle = '#f4f2ee'; for (let k = 0; k < 5; k++) { g.beginPath(); g.ellipse(r() * 32, r() * 32, 3 + r() * 5, 3 + r() * 4, r() * 3, 0, 7); g.fill(); } }
      const t = new THREE.CanvasTexture(c); t.magFilter = THREE.NearestFilter; t.colorSpace = THREE.SRGBColorSpace;
      mat.map = t; mat.color.set(0xffffff);
    }
    this.mat = mat;
    const male = snap.sex !== 'f';
    const legMat = look.legC ? this._mat(look.legC) : mat;
    const legH = plan.legs ? H * plan.legH : 0;
    const bodyH = (H - legH) * (snap.model === 'fish' ? 1 : 0.62) * (look.chubby ? 1.15 : 1);
    const bodyL = Math.max(Wd, H * plan.len * 0.75) * (look.chubby ? 0.85 : 1);
    const root = new THREE.Group();
    this.group.add(root);
    this.root = root;
    const round = snap.model === 'fish' || snap.model === 'bird';
    const bodyGeo = round ? new THREE.SphereGeometry(1, 12, 10) : new THREE.BoxGeometry(1, 1, 1);
    const body = new THREE.Mesh(bodyGeo, mat);
    if (round) body.scale.set(Wd * (snap.model === 'fish' ? 0.35 : 0.5), bodyH * 0.5, bodyL * 0.5);
    else body.scale.set(Wd, bodyH, bodyL);
    const bodyY = legH + bodyH * 0.5;
    body.position.y = bodyY;
    root.add(body);
    this.body = body;
    this.bodyY = bodyY; this.bodyH = bodyH; this.bodyL = bodyL; this.legH = legH; this.H = H;
    // ---- body extras
    if (look.wool) this._box(Wd * 1.15, bodyH * 1.15, bodyL * 1.05, this._mat('#f2f0e8'), root, 0, bodyY, 0);
    if (look.skirt) {
      // long hair hanging from the flanks (yaks, mountain goats)
      const hair = shadedMaterial({ color: coat.clone().multiplyScalar(0.82) });
      this._box(Wd * 1.12, bodyH * (0.55 + look.skirt * 0.6), bodyL * 0.96, hair, root, 0, bodyY - bodyH * (0.15 + look.skirt * 0.35), 0);
    }
    if (look.hump) this._box(Wd * 0.7, bodyH * look.hump, bodyL * 0.36, mat, root, 0, bodyY + bodyH * (0.5 + look.hump * 0.45), sp === 'yak' ? -bodyL * 0.22 : 0);
    if (look.bristle) this._box(Wd * 0.2, bodyH * 0.18, bodyL * 0.8, this._mat(look.bristle), root, 0, bodyY + bodyH * 0.55, -bodyL * 0.05);
    if (look.rump) this._box(Wd * 0.8, bodyH * 0.5, 0.02, this._mat(look.rump), root, 0, bodyY + bodyH * 0.05, bodyL * 0.5 + 0.01);
    if (look.stripes) this._box(Wd * 1.02, bodyH * 1.02, bodyL * 0.2, this._mat('#1a1a1a'), root, 0, bodyY, 0);
    if (look.spines) for (let i = 0; i < 5; i++) this._box(Wd * 0.12, bodyH * 0.35, bodyL * 0.08, look.glow ? this._glow(look.glow) : dark, root, 0, bodyY + bodyH * 0.6, -bodyL * 0.38 + i * bodyL * 0.19);
    if (look.glow) {
      // ember lizard: glowing seams along the flanks (unlit: they shine in the dark)
      const gm = this._glow(look.glow);
      for (const s of [-1, 1]) for (let i = 0; i < 3; i++) this._box(0.02, bodyH * 0.25, bodyL * 0.22, gm, root, s * (Wd * 0.5 + 0.01), bodyY + bodyH * 0.1, -bodyL * 0.3 + i * bodyL * 0.3);
    }
    // ---- head on a neck pivot at the front (-z)
    const neck = new THREE.Object3D();
    neck.position.set(0, bodyY + bodyH * 0.25, -bodyL * 0.5);
    root.add(neck);
    const hs = H * plan.head * (snap.model === 'small' ? 0.8 : 0.6);
    const neckLen = H * plan.neck;
    if (neckLen > H * 0.3 || sp === 'horse' || sp === 'camel') {
      // a long neck reaching up and forward (horses, camels, elk, cranes)
      const nk = this._box(Math.max(hs * 0.45, Wd * (round ? 0.18 : 0.3)), neckLen, Math.max(hs * 0.45, Wd * (round ? 0.18 : 0.32)), mat, neck, 0, neckLen * 0.42, -hs * 0.1);
      nk.rotation.x = round ? 0.05 : 0.35;
      if (look.mane) {
        const mt = Math.max(hs * 0.45, Wd * 0.32);
        this._box(Wd * 0.14, neckLen * 0.9, mt * 0.5, this._mat(look.mane), neck, 0, neckLen * 0.46, -hs * 0.1 + mt * 0.42).rotation.x = 0.35;
      }
    } else if (look.mane) this._box(Wd * 0.5, hs * 0.6, hs * 0.7, this._mat(look.mane), neck, 0, -hs * 0.1, hs * 0.2);
    const headLen = hs * (snap.model === 'reptile' ? 2.2 : snap.model === 'bird' ? 0.8 : 1.15);
    const headMat = look.headM && male ? this._mat(look.headM) : mat;
    const head = this._box(hs * 0.8, hs * 0.75, headLen, headMat, neck, 0, neckLen * 0.6 + (neckLen > H * 0.3 ? neckLen * 0.25 : 0), -hs * 0.45);
    this.neck = neck; this.head = head;
    if (look.maneM && male) this._box(hs * 1.5, hs * 1.4, hs * 0.8, this._mat(look.maneM), neck, 0, head.position.y - hs * 0.05, -hs * 0.05);
    // eyes (glowing for the hostile things of the night)
    const eyeMat = snap.hostile ? new THREE.MeshBasicMaterial({ color: 0xff3020 }) : new THREE.MeshBasicMaterial({ color: 0x111111 });
    for (const s of [-1, 1]) this._box(hs * 0.12, hs * 0.12, hs * 0.05, eyeMat, head, s * hs * 0.3, hs * 0.12, -headLen * 0.39 - 0.005);
    // ears
    if (look.ears) {
      const tall = look.ears;
      for (const s of [-1, 1]) this._box(hs * 0.18, hs * 0.3 * tall, hs * 0.08, mat, head, s * hs * 0.28, hs * 0.45 + hs * 0.15 * tall, hs * 0.1);
    }
    if (look.mask) {
      // red panda: white cheeks and brows on a rusty face
      const wm = this._mat(look.mask);
      for (const s of [-1, 1]) { this._box(hs * 0.22, hs * 0.2, hs * 0.05, wm, head, s * hs * 0.24, -hs * 0.12, -headLen * 0.5 - 0.004); this._box(hs * 0.12, hs * 0.07, hs * 0.05, wm, head, s * hs * 0.28, hs * 0.26, -headLen * 0.5 - 0.004); }
      this._box(hs * 0.3, hs * 0.18, hs * 0.05, wm, head, 0, -hs * 0.26, -headLen * 0.5 - 0.004);
    }
    // horns and antlers
    const hornMat = this._mat(look.horns === 'spike' ? '#1e1c1a' : '#d8ccb0');
    if (look.horns === 'goat' || look.horns === 'cow') {
      for (const s of [-1, 1]) { const horn = new THREE.Mesh(new THREE.ConeGeometry(hs * 0.07, hs * 0.4, 5), hornMat); horn.position.set(s * hs * 0.2, hs * 0.6, hs * 0.05); horn.rotation.z = -s * 0.4; if (look.horns === 'goat') horn.rotation.x = 0.6; head.add(horn); }
    } else if (look.horns === 'spike') {
      for (const s of [-1, 1]) { const horn = new THREE.Mesh(new THREE.ConeGeometry(hs * 0.06, hs * 0.55, 5), hornMat); horn.position.set(s * hs * 0.16, hs * 0.62, hs * 0.12); horn.rotation.x = 0.45; head.add(horn); }
    } else if (look.horns === 'yak') {
      for (const s of [-1, 1]) {
        const base = this._box(hs * 0.6, hs * 0.18, hs * 0.18, hornMat, head, s * hs * 0.62, hs * 0.35, hs * 0.1);
        const tip = new THREE.Mesh(new THREE.ConeGeometry(hs * 0.1, hs * 0.7, 5), hornMat); tip.position.set(s * hs * 0.98, hs * 0.68, hs * 0.1); tip.rotation.z = -s * 0.3; head.add(tip);
        base.rotation.z = s * 0.15;
      }
    }
    if (look.antlers && male) {
      const am = this._mat(look.antlers === 'elk' ? '#c8b48c' : '#d8ccb0');
      const big = look.antlers === 'elk' ? 2.1 : 1.35;
      const tk = look.antlers === 'elk' ? 0.12 : 0.09;
      for (const s of [-1, 1]) {
        const beam = this._box(hs * tk, hs * 0.9 * big, hs * tk, am, head, s * hs * 0.32, hs * 0.75 + hs * 0.4 * big, hs * 0.15);
        beam.rotation.z = -s * 0.45; beam.rotation.x = 0.35;
        for (let i = 0; i < (look.antlers === 'elk' ? 4 : 2); i++) {
          const tine = this._box(hs * tk * 0.8, hs * 0.38 * big, hs * tk * 0.8, am, head, s * hs * (0.42 + i * 0.12 * big), hs * (0.9 + i * 0.32) * big, hs * (0.05 - i * 0.06));
          tine.rotation.z = s * 0.25; tine.rotation.x = -0.35;
        }
      }
    }
    if (look.beard) this._box(hs * 0.3, hs * 0.55 * look.beard, hs * 0.25, this._mat(sp === 'mountain_goat' ? '#f4f2ec' : '#8a8070'), head, 0, -hs * 0.55, -headLen * 0.25);
    // snouts, beaks, crowns
    if (look.snout) this._box(hs * 0.42, hs * 0.32, hs * 0.12, this._mat(look.snout), head, 0, -hs * 0.05, -headLen * 0.5 - 0.04);
    if (look.tusks) for (const s of [-1, 1]) this._box(hs * 0.06, hs * 0.22, hs * 0.06, this._mat('#f0e8d8'), head, s * hs * 0.24, hs * 0.0, -headLen * 0.48).rotation.x = -0.4;
    if (snap.model === 'bird') {
      const bl = hs * 0.5 * (look.beakL || 1);
      const beak = new THREE.Mesh(new THREE.ConeGeometry(hs * 0.15, bl, 4), this._mat(look.beak || (sp === 'vulture' ? '#c8b890' : '#e8a030')));
      beak.rotation.x = -Math.PI / 2; beak.position.set(0, -hs * 0.05, -headLen * 0.5 - bl * 0.45); head.add(beak);
    }
    if (look.crown) this._box(hs * 0.5, hs * 0.12, hs * 0.5, this._mat(look.crown), head, 0, hs * 0.42, 0);
    if (look.comb) this._box(hs * 0.12, hs * 0.3, hs * 0.5, this._mat(look.comb), head, 0, hs * 0.5, 0);
    if (look.wattle && male) for (const s of [-1, 1]) this._box(hs * 0.06, hs * 0.3, hs * 0.3, this._mat(look.wattle), head, s * hs * 0.41, hs * 0.05, -hs * 0.15);
    if (look.ruff) this._box(hs * 1.1, hs * 0.5, hs * 0.9, this._mat(look.ruff), neck, 0, 0, hs * 0.1);
    // ---- legs
    this.legs = [];
    const n = plan.legs;
    for (let i = 0; i < n; i++) {
      const pivot = new THREE.Object3D();
      let x, z;
      if (n === 4) { x = (i % 2 ? 1 : -1) * Wd * 0.32; z = (i < 2 ? -1 : 1) * bodyL * 0.36; }
      else if (n === 2) { x = (i % 2 ? 1 : -1) * Wd * 0.2; z = 0; }
      else { x = (i % 2 ? 1 : -1) * Wd * 0.45; z = (Math.floor(i / 2) - 1.5) * bodyL * 0.22; }
      pivot.position.set(x, legH + (snap.model === 'insect' ? bodyH * 0.3 : 0), z);
      const thin = n === 8 ? 0.06 : (sp === 'crane' ? 0.07 : (round ? 0.12 : 0.16));
      this._box(Wd * thin, legH + (n === 8 ? bodyH * 0.4 : 0.02), Wd * thin, n === 8 ? dark : legMat, pivot, 0, -(legH + (n === 8 ? bodyH * 0.3 : 0)) / 2, 0);
      if (look.hoof) this._box(Wd * thin * 1.15, legH * 0.14, Wd * thin * 1.15, this._mat(look.hoof), pivot, 0, -legH + legH * 0.07, 0);
      if (look.feet && n === 4 && i >= 2) this._box(Wd * 0.2, legH * 0.12, Wd * 0.5, mat, pivot, 0, -legH + legH * 0.06, -Wd * 0.15);
      if (n === 8) pivot.rotation.z = (i % 2 ? -1 : 1) * 0.9;
      root.add(pivot);
      this.legs.push(pivot);
    }
    if (look.claws) {
      // crabs and scorpions hold up a pair of pincers
      this.claws = [];
      for (const s of [-1, 1]) {
        const cp = new THREE.Object3D(); cp.position.set(s * Wd * 0.35, bodyY, -bodyL * 0.5); root.add(cp);
        this._box(Wd * 0.18, bodyH * 0.4, bodyL * 0.4, dark, cp, 0, 0, -bodyL * 0.2);
        this._box(Wd * 0.26, bodyH * 0.55, bodyL * 0.22, mat, cp, 0, bodyH * 0.1, -bodyL * 0.45);
        this.claws.push(cp);
      }
    }
    // ---- tail
    if (plan.tail) {
      const tail = new THREE.Object3D();
      tail.position.set(0, bodyY + bodyH * 0.2, bodyL * 0.5);
      const tl = look.tailL ? bodyL * look.tailL : H * plan.tail * (look.tailK !== undefined ? look.tailK : 1);
      const thick = Wd * 0.12 * (look.bushy || 1);
      const tm = look.tailC ? this._mat(look.tailC) : mat;
      if (snap.model === 'fish') {
        const fin = new THREE.Mesh(new THREE.ConeGeometry(bodyH * 0.6, tl, 4), tm);
        fin.rotation.x = Math.PI / 2; fin.position.z = tl * 0.4; tail.add(fin);
      } else if (look.ring) {
        // a ringed tail: bands of the coat and a pale ring
        const segs = 6, rm = this._mat(look.ring);
        for (let i = 0; i < segs; i++) this._box(thick, thick, tl / segs, i % 2 ? rm : tm, tail, 0, 0, tl * (i + 0.5) / segs);
      } else {
        this._box(thick, thick, tl, tm, tail, 0, 0, tl / 2);
        if (look.tip) this._box(thick * 1.05, thick * 1.05, tl * 0.22, this._mat(look.tip), tail, 0, 0, tl * 0.9);
      }
      if (look.puff) this._box(Wd * 0.3, Wd * 0.3, Wd * 0.25, this._mat(look.puff), tail, 0, 0, Wd * 0.05);
      if (look.sting) { tail.rotation.x = -1.6; }
      this.tailRest = snap.model === 'quadruped' ? 0.6 : (sp === 'pheasant' ? -0.25 : (look.sting ? -1.6 : 0));
      tail.rotation.x = this.tailRest;
      root.add(tail);
      this.tail = tail;
    }
    if (plan.wings || sp === 'bee') {
      this.wings = [];
      const wm = sp === 'bee' ? this._glow('#e8f0ff') : mat;
      for (const s of [-1, 1]) {
        const wp = new THREE.Object3D(); wp.position.set(s * Wd * 0.3, bodyY + bodyH * 0.2, 0);
        this._box(Wd * 0.8, Wd * 0.05, bodyL * 0.6, wm, wp, s * Wd * 0.4, 0, 0);
        if (sp === 'crane') this._box(Wd * 0.3, Wd * 0.055, bodyL * 0.6, this._mat('#1e1e1e'), wp, s * Wd * 0.72, 0, bodyL * 0.05);
        root.add(wp); this.wings.push(wp);
      }
    }
    this.rears = !!REARS[sp];
    this.rearH = REARS[sp] || 0;
    this.sits = !!look.sits || sp === 'rabbit' || sp === 'snow_hare';
    this.bird = snap.model === 'bird';
    this.gait = snap.model === 'small' ? 6 : snap.model === 'insect' ? 9 : snap.model === 'reptile' ? 3.5 : 4;
  }
  _glow(c) { return new THREE.MeshBasicMaterial({ color: new THREE.Color(c) }); }
  _biped(snap) {
    const sp = snap.sp;
    const skin = { risen_dead: '#9aa88a', skeleton: '#ece6d6', ghoul: '#8a94a0', night_stalker: '#3a3a46' }[sp] || '#9a9a9a';
    const tall = (snap.h || 1.8) * (snap.size || 1);
    const app = { sex: 'm', age: 30, h: tall, w: sp === 'skeleton' ? 45 : 65, fat: sp === 'skeleton' ? 0.06 : 0.12, build: sp === 'night_stalker' ? 1 : 0, skin,
      form: sp === 'skeleton' || sp === 'night_stalker' ? 'skinny' : 'classic',
      eye: sp === 'skeleton' ? '#101010' : '#c8d040', glow: sp === 'night_stalker' || sp === 'ghoul' ? '#ff3018' : sp === 'risen_dead' ? '#d8e050' : null,
      hair: '#2a2620', hairtex: 'straight', hairstyle: { style: sp === 'skeleton' || sp === 'night_stalker' ? 'bald' : 'messy', facial: 'none' },
      face: { shoulders: 0.4, leg_ratio: sp === 'night_stalker' ? 1.5 : 0 },
      traits: [], outfit: sp === 'skeleton' || sp === 'night_stalker' ? {} : {
        outer_top: { k: 'cloth:tunic', col: '#4a4038', col2: '#2a2420', q: 5, seed: 3, pat: 'solid', slot: 'outer_top' },
        outer_bottom: { k: 'cloth:work_trousers', col: '#3a3430', col2: '#222', q: 5, seed: 4, pat: 'solid', slot: 'outer_bottom' } }, seed: 77 };
    this.human = new HumanModel(app);
    this.group.add(this.human.group);
    if (sp === 'night_stalker') this.human.group.scale.set(0.85, 1, 0.85);
  }
  setLight(f) {
    if (this.human) return this.human.setLight(f);
    if (!this.mat) return;
    if (this._lf !== undefined && Math.abs(this._lf - f) < 0.02) return;
    this._lf = f;
    this.group.traverse((o) => { if (o.isMesh && o.material && o.material.userData.uLight) o.material.userData.uLight.value = f; });
  }
  update(dt, s, ctx = {}) {
    this.t += dt;
    if (this.human) {
      return this.human.update(dt, { anim: s.anim === 'attack' ? 'fight_stance' : s.anim === 'graze' ? 'look_down' : s.anim === 'sleep' ? 'idle' : s.anim, speed: s.speed, dead: s.dead, expr: ['angry', 0.8], yaw: s.yaw, look: null }, ctx);
    }
    const anim = s.dead ? 'dead' : (s.anim || 'idle');
    const speed = s.speed || 0;
    const K = this.k;
    // ease from pose to pose (lying down or getting up takes a moment)
    const ease = 1 - Math.exp(-dt * 6);
    const want = {
      sleep: anim === 'sleep' ? 1 : 0,
      down: anim === 'graze' || anim === 'drink' || anim === 'eat' ? 1 : 0,
      up: anim === 'alert' || anim === 'warn' ? 1 : 0,
      low: anim === 'stalk' ? 1 : 0,
      fly: anim === 'fly' || s.air ? 1 : 0,
      rear: anim === 'warn' && this.rears ? 1 : 0,
      sit: anim === 'alert' && this.sits ? 1 : 0,
      swim: anim === 'swim' ? 1 : 0,
      bite: anim === 'attack' ? 1 : 0,
    };
    for (const k in want) K[k] += (want[k] - K[k]) * ease;
    const t = this.t;
    // ---- the walk: legs swing with the ground speed, the head nods in time
    const moving = speed > 0.1 && anim !== 'sleep' && anim !== 'dead';
    this.phase += dt * (moving ? speed * this.gait : K.swim * 3);
    const amp = Math.min(0.85, 0.3 + speed * 0.1) * (1 - K.sleep) * (1 - K.fly);
    const n = this.legs.length;
    for (let i = 0; i < n; i++) {
      const front = n === 4 && i < 2;
      const ph = n === 4 ? [0, Math.PI, Math.PI, 0][i] : i * 1.3;
      let r = moving ? Math.sin(this.phase + ph) * amp : Math.sin(this.phase + ph) * 0.5 * K.swim;
      if (n === 4) r += K.sleep * (front ? -1.35 : 1.35) + K.sit * (front ? -0.6 : 1.1) + K.rear * (front ? -0.8 : 0.2);
      else if (n === 2) r += K.sleep * -1.2 + K.fly * -1.3;
      else r *= 1 - K.sleep;
      this.legs[i].rotation.x = r;
    }
    // ---- the body
    const root = this.root;
    const legH = this.legH, bodyL = this.bodyL;
    if (anim === 'dead') {
      root.rotation.set(0, 0, Math.PI / 2);
      root.position.set(0, (this.bodyY || 0.3) * 0.5, 0);
    } else {
      const bob = moving ? Math.abs(Math.sin(this.phase)) * 0.025 * Math.min(1, speed) : 0;
      const sleepDrop = legH * (this.bird ? 0.9 : n === 8 ? 0.5 : 0.85) * K.sleep;
      root.rotation.set(0.62 * K.rear + 0.95 * K.sit - 0.08 * K.low - (this.bird && moving ? 0.15 * K.fly : 0), 0, 0);
      root.position.set(0, bob - sleepDrop - legH * 0.3 * K.low - legH * 0.45 * K.swim + Math.sin(t * 3) * 0.03 * K.swim
        + K.rear * bodyL * 0.28 + K.sit * bodyL * 0.32, -Math.max(0, Math.sin(t * 14)) * 0.1 * K.bite);
    }
    // ---- the head: down to graze, drink or eat; up when alert; low when stalking; resting when asleep
    if (this.neck) {
      const nib = anim === 'drink' ? Math.sin(t * 9) * 0.05 : anim === 'eat' ? Math.sin(t * 7) * 0.12 : this.bird ? Math.max(0, Math.sin(t * 10)) * 0.3 : Math.sin(t * 3) * 0.06;
      let nx = Math.sin(t * 0.9) * 0.05 + (moving ? Math.sin(this.phase * 2) * 0.07 * amp : 0);
      nx += -K.down * (anim === 'drink' ? 1.15 : 0.95) - nib * K.down;
      nx += 0.3 * K.up - 0.55 * K.sleep * (this.bird ? -0.5 : 1) - 0.25 * K.low + Math.sin(t * 14) * 0.35 * K.bite;
      nx += -0.95 * K.sit - 0.45 * K.rear;
      this.neck.rotation.x = nx;
      this.neck.rotation.y = this.bird ? 2.6 * K.sleep : 0.35 * K.sleep;
    }
    if (this.tail) {
      this.tail.rotation.y = Math.sin(t * (moving ? 8 : 2)) * 0.3 * (1 - K.sleep) + 1.1 * K.sleep * (this.bird ? 0 : 1);
      this.tail.rotation.x = (this.tailRest || 0) - 0.25 * K.up;
    }
    if (this.wings) {
      const beat = this.sp === 'vulture' ? 5 : this.sp === 'bee' ? 40 : 16;
      for (const [i, wg] of this.wings.entries()) wg.rotation.z = (i ? -1 : 1) * (0.1 + K.fly * (Math.sin(t * beat) * 0.85 + 0.1));
    }
    if (this.claws) for (const [i, cl] of this.claws.entries()) cl.rotation.x = 0.7 * K.up + Math.sin(t * 12 + i) * 0.3 * K.bite;
    if (this.sp === 'fish') root.rotation.y = Math.sin(t * 5) * 0.15;
  }
}
