// The NPC Collar's chain: simulated, not animated.
//
// A Verlet chain of short rigid links between two pinned ends - the player's hand and the ring on the collar.  Each
// frame is split into small substeps (stable at any frame rate).  In each substep the free links move under gravity
// with a little drag, the length constraints are relaxed many times in alternating sweeps (one-sided: a chain can
// bunch up and pile on the ground, but never stretch), and every link is pushed out of the blocks of the world with
// friction where it rests on them - so the chain sags, swings with the hand that holds it, whips straight and taut
// when the person on it is pulled or pulls back, drags along the ground and drapes over a ledge or a fence.  It is
// drawn as interlocking oval steel links (one instanced mesh), each turned a quarter turn from the last, and it
// rattles: a clink when it snaps taut, a soft rattle as it moves.
import * as THREE from 'three';
import { blockBoxes } from './physics.js';

const GRAV = 9.81;
const R = 0.022;                  // collision radius of a link

export class Chain {
  constructor(scene, world, length = 4.2, segments = 34, audio = null) {
    this.scene = scene;
    this.world = world;
    this.audio = audio;
    this.n = segments;
    this.L = length;
    this.seg = length / segments;
    const m = segments + 1;
    this.p = new Float32Array(m * 3);
    this.q = new Float32Array(m * 3);
    this.ground = new Uint8Array(m);
    this.ready = false;
    this.tension = 0;
    this.taut = false;
    this.prevA = new THREE.Vector3();
    this.prevB = new THREE.Vector3();
    // links: an oval steel ring, a quarter turn from the next
    const g = new THREE.TorusGeometry(0.026, 0.0068, 6, 14);
    g.scale(1, 1.75, 1);
    const mat = new THREE.MeshPhongMaterial({ color: 0x7b8088, specular: 0xe6e9f0, shininess: 70, emissive: 0x16181c });
    this.mesh = new THREE.InstancedMesh(g, mat, segments);
    this.mesh.frustumCulled = false;
    this.mesh.castShadow = false;
    this.mesh.name = 'collar-chain';
    scene.add(this.mesh);
    this._m = new THREE.Matrix4();
    this._qa = new THREE.Quaternion();
    this._qt = new THREE.Quaternion();
    this._qq = new THREE.Quaternion();
    this._d = new THREE.Vector3();
    this._c = new THREE.Vector3();
    this._s = new THREE.Vector3(1, 1, 1);
    this._Y = new THREE.Vector3(0, 1, 0);
    this._twist = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), Math.PI / 2);
    this.rattleT = 0;
  }

  // a new length (from a hand, the chain is shorter by the hand's reach; from a hook on the wall it runs full length)
  setLength(L) {
    if (Math.abs(L - this.L) < 1e-3) return;
    this.L = L;
    this.seg = L / this.n;
  }

  // a sharp yank from the hand: the links nearest the hand jump back toward it and the wave runs down the chain
  tug() {
    if (!this.ready || this.free) return;
    const p = this.p, q = this.q, n = this.n;
    const hx = p[0], hy = p[1], hz = p[2];
    for (let i = 1; i < n; i++) {
      const k = i * 3, f = Math.pow(1 - i / n, 1.6) * 0.16;
      const dx = hx - p[k], dy = hy - p[k + 1], dz = hz - p[k + 2];
      const d = Math.hypot(dx, dy, dz) || 1;
      q[k] -= dx / d * f; q[k + 1] -= dy / d * f - f * 0.25; q[k + 2] -= dz / d * f;    // a velocity toward the hand (and a little up)
    }
  }

  dispose() {
    this.scene.remove(this.mesh);
    this.mesh.geometry.dispose();
    this.mesh.material.dispose();
    this.mesh.dispose && this.mesh.dispose();
  }

  // lay the chain out between the two ends, sagging under its own weight (no hand: hanging straight down)
  reset(a, b) {
    const n = this.n;
    if (!a) a = new THREE.Vector3(b.x, b.y - this.L, b.z);
    const d = Math.hypot(b.x - a.x, b.y - a.y, b.z - a.z);
    const sag = d < this.L ? Math.sqrt(Math.max(0, this.L * this.L - d * d)) * 0.5 : 0;
    for (let i = 0; i <= n; i++) {
      const f = i / n;
      const k = i * 3;
      this.p[k] = a.x + (b.x - a.x) * f;
      this.p[k + 1] = a.y + (b.y - a.y) * f - Math.sin(f * Math.PI) * sag;
      this.p[k + 2] = a.z + (b.z - a.z) * f;
      this.q[k] = this.p[k]; this.q[k + 1] = this.p[k + 1]; this.q[k + 2] = this.p[k + 2];
    }
    this.prevA.copy(a);
    this.prevB.copy(b);
    this.ready = true;
  }

  // a: the hand (world) - or null: nobody holds it, its end trails free - and b: the collar ring (world)
  update(dt, a, b) {
    const free = !a;
    if (free) a = this._freeEnd || (this._freeEnd = new THREE.Vector3());
    if (free) a.set(this.p[0], this.p[1], this.p[2]);
    if (!this.ready || this.free !== free) { this.free = free; this.reset(free && !this.ready ? null : a, b); if (free) a.set(this.p[0], this.p[1], this.p[2]); }
    dt = Math.min(dt, 1 / 20);
    // a teleport (or the person shoved far): start again rather than snap the simulation
    if (this.prevB.distanceTo(b) > 3 || (!free && this.prevA.distanceTo(a) > 3)) { this.reset(free ? null : a, b); if (free) a.set(this.p[0], this.p[1], this.p[2]); }
    const sub = Math.max(2, Math.min(8, Math.ceil(dt / (1 / 240))));
    const h = dt / sub;
    const n = this.n, p = this.p, q = this.q;
    const drag = Math.pow(0.9, h * 10);          // air and link friction
    const gy = -GRAV * h * h;
    for (let s = 1; s <= sub; s++) {
      const f = s / sub;
      // the ends follow the hand and the collar smoothly through the substeps
      const ax = this.prevA.x + (a.x - this.prevA.x) * f, ay = this.prevA.y + (a.y - this.prevA.y) * f, az = this.prevA.z + (a.z - this.prevA.z) * f;
      const bx = this.prevB.x + (b.x - this.prevB.x) * f, by = this.prevB.y + (b.y - this.prevB.y) * f, bz = this.prevB.z + (b.z - this.prevB.z) * f;
      // integrate the free links
      for (let i = free ? 0 : 1; i < n; i++) {
        const k = i * 3;
        const fr = this.ground[i] ? 0.55 : 1.0;           // resting on something: friction slows it along the surface
        const vx = (p[k] - q[k]) * drag * fr, vy = (p[k + 1] - q[k + 1]) * drag, vz = (p[k + 2] - q[k + 2]) * drag * fr;
        q[k] = p[k]; q[k + 1] = p[k + 1]; q[k + 2] = p[k + 2];
        p[k] += vx; p[k + 1] += vy + gy; p[k + 2] += vz;
      }
      // pin the ends (the hand only if someone holds it)
      if (!free) { p[0] = ax; p[1] = ay; p[2] = az; }
      const e = n * 3;
      p[e] = bx; p[e + 1] = by; p[e + 2] = bz;
      // the links: never longer than a link (but free to bunch up), relaxed in alternating sweeps
      const seg = this.seg;
      for (let it = 0; it < 14; it++) {
        const fwd = (it & 1) === 0;
        for (let j = 0; j < n; j++) {
          const i = fwd ? j : n - 1 - j;
          const k0 = i * 3, k1 = k0 + 3;
          const dx = p[k1] - p[k0], dy = p[k1 + 1] - p[k0 + 1], dz = p[k1 + 2] - p[k0 + 2];
          const dist = Math.sqrt(dx * dx + dy * dy + dz * dz);
          if (dist <= seg || dist < 1e-6) continue;
          const w0 = i === 0 && !free ? 0 : 1, w1 = i + 1 === n ? 0 : 1;
          const wsum = w0 + w1;
          if (!wsum) continue;
          const c = (dist - seg) / dist / wsum;
          if (w0) { p[k0] += dx * c; p[k0 + 1] += dy * c; p[k0 + 2] += dz * c; }
          if (w1) { p[k1] -= dx * c; p[k1 + 1] -= dy * c; p[k1 + 2] -= dz * c; }
        }
      }
      // the world: out of blocks, resting on top of them
      for (let i = free ? 0 : 1; i < n; i++) this._collide(i);
    }
    if (free) a.set(p[0], p[1], p[2]);
    this.prevA.copy(a);
    this.prevB.copy(b);
    // tension: how far beyond its length the ends are pulled
    const span = a.distanceTo(b);
    const t = free ? 0 : Math.max(0, Math.min(1, (span - this.L * 0.97) / (this.L * 0.06)));
    if (t > 0.6 && !this.taut && this.audio) this.audio.chain && this.audio.chain(0.6 + t * 0.4, true);
    this.taut = t > 0.6;
    this.tension = t;
    // a soft rattle while it swings
    let mv = 0;
    for (let i = 1; i < n; i += 4) { const k = i * 3; mv += Math.abs(p[k] - q[k]) + Math.abs(p[k + 1] - q[k + 1]) + Math.abs(p[k + 2] - q[k + 2]); }
    this.rattleT -= dt;
    if (this.audio && this.audio.chain && mv / (dt * 9) > 1.2 && this.rattleT <= 0) {
      this.rattleT = 0.12 + Math.random() * 0.15;
      this.audio.chain(Math.min(0.5, mv / (dt * 9) * 0.06), false);
    }
    this._draw();
  }

  _collide(i) {
    const p = this.p, q = this.q, k = i * 3;
    this.ground[i] = 0;
    for (let pass = 0; pass < 2; pass++) {
      const x = p[k], y = p[k + 1], z = p[k + 2];
      const cx = Math.floor(x), cz = Math.floor(z);
      const cy = Math.floor(pass === 0 ? y - R : y + R);
      if (pass === 1 && cy === Math.floor(y - R)) break;
      let boxes;
      try { boxes = blockBoxes(this.world, cx, cy, cz); } catch (e) { boxes = []; }
      for (const bb of boxes) {
        const x0 = cx + bb[0] - R, y0 = cy + bb[1] - R, z0 = cz + bb[2] - R, x1 = cx + bb[3] + R, y1 = cy + bb[4] + R, z1 = cz + bb[5] + R;
        if (x <= x0 || x >= x1 || y <= y0 || y >= y1 || z <= z0 || z >= z1) continue;
        // out along the shallowest way
        const pen = [x - x0, x1 - x, y - y0, y1 - y, z - z0, z1 - z];
        let m = 0;
        for (let j = 1; j < 6; j++) if (pen[j] < pen[m]) m = j;
        if (m === 0) p[k] = x0; else if (m === 1) p[k] = x1;
        else if (m === 2) p[k + 1] = y0; else if (m === 3) { p[k + 1] = y1; this.ground[i] = 1; }
        else if (m === 4) p[k + 2] = z0; else p[k + 2] = z1;
        if (m === 3) {
          // resting on it: no bounce, and friction along the surface
          q[k + 1] = p[k + 1];
          q[k] += (p[k] - q[k]) * 0.35;
          q[k + 2] += (p[k + 2] - q[k + 2]) * 0.35;
        }
        return;
      }
    }
  }

  _draw() {
    const p = this.p, n = this.n;
    const d = this._d, c = this._c, m = this._m;
    for (let i = 0; i < n; i++) {
      const k0 = i * 3, k1 = k0 + 3;
      d.set(p[k1] - p[k0], p[k1 + 1] - p[k0 + 1], p[k1 + 2] - p[k0 + 2]);
      const len = d.length();
      c.set((p[k0] + p[k1]) * 0.5, (p[k0 + 1] + p[k1 + 1]) * 0.5, (p[k0 + 2] + p[k1 + 2]) * 0.5);
      if (len < 1e-5) d.set(0, 1, 0); else d.multiplyScalar(1 / len);
      if (d.y < 0) d.multiplyScalar(-1);          // a ring looks the same either way up: keep clear of the flip
      this._qa.setFromUnitVectors(this._Y, d);
      if (i & 1) this._qa.multiply(this._twist); // each link a quarter turn from the last: interlocking
      // a bunched-up stretch: the links lie a little shorter along the chain
      const sy = Math.max(0.55, Math.min(1.0, len / this.seg));
      this._s.set(1, sy, 1);
      m.compose(c, this._qa, this._s);
      this.mesh.setMatrixAt(i, m);
    }
    this.mesh.instanceMatrix.needsUpdate = true;
  }
}
