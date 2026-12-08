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
    const mat = shadedMaterial({ color: coat });
    const dark = shadedMaterial({ color: coat.clone().multiplyScalar(0.55) });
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
      for (const s of [-1, 1]) { const horn = new THREE.Mesh(new THREE.ConeGeometry(hs * 0.07, hs * (sp === 'deer' ? 0.9 : 0.4), 5), shadedMaterial({ color: 0xd8ccb0 })); horn.position.set(s * hs * 0.2, hs * 0.6, hs * 0.05); horn.rotation.z = -s * 0.4; head.add(horn); }
    }
    if (snap.model === 'bird') { const beak = new THREE.Mesh(new THREE.ConeGeometry(hs * 0.15, hs * 0.5, 4), shadedMaterial({ color: sp === 'vulture' ? 0xc8b890 : 0xe8a030 })); beak.rotation.x = -Math.PI / 2; beak.position.set(0, -hs * 0.05, -hs * 0.6); head.add(beak); }
    if (sp === 'pig') { const sn = new THREE.Mesh(new THREE.BoxGeometry(hs * 0.4, hs * 0.3, hs * 0.1), shadedMaterial({ color: 0xe8a0a0 })); sn.position.set(0, -hs * 0.05, -hs * 0.6); head.add(sn); }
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
      const tm = new THREE.Mesh(snap.model === 'fish' ? new THREE.ConeGeometry(bodyH * 0.6, tl, 4) : new THREE.BoxGeometry(Wd * 0.12, Wd * 0.12, tl), sp === 'fox' ? shadedMaterial({ color: 0xd06a20 }) : mat);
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
    if (sp === 'sheep') { const wool = new THREE.Mesh(new THREE.BoxGeometry(Wd * 1.15, bodyH * 1.15, bodyL * 1.05), shadedMaterial({ color: 0xf2f0e8 })); wool.position.copy(body.position); root.add(wool); }
    if (sp === 'camel') { const hump = new THREE.Mesh(new THREE.SphereGeometry(bodyH * 0.45, 10, 8), mat); hump.position.set(0, bodyY + bodyH * 0.55, 0); root.add(hump); }
    if (sp === 'bee') { const stripe = new THREE.Mesh(new THREE.BoxGeometry(Wd * 1.02, bodyH * 1.02, bodyL * 0.2), shadedMaterial({ color: 0x1a1a1a })); stripe.position.copy(body.position); root.add(stripe); }
    this.bodyY = bodyY;
  }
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
