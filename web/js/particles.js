// Ambient particles: leaves drifting down from the trees of autumn forests and maple woods (and from every
// broadleaf tree in autumn), cherry petals, steam curling from coffee cups and off stoves and cooking stations, smoke
// from chimney pots and campfires, embers, and fireflies over meadows and swamps on warm nights.
//
// Emitters come from the mesher (ClientChunk.emit, see emitters.js), refreshed when chunks are re-meshed. Two pools
// of camera-facing sprites, each one InstancedBufferGeometry: soft ones (leaves, petals, steam, smoke) blended
// normally and lit by the light where they started, and glowing ones (embers, fireflies) added on top. Nothing is
// allocated per frame. Shown while Settings > Graphics "Weather particles" and "Ambient particles" are both on.
import * as THREE from 'three';
import { EK, EMIT_STRIDE } from './emitters.js';
import { BIOME_ID } from './biomes.js';
import { clamp } from './util.js';

const MAX_SOFT = 1400, MAX_GLOW = 320;
const LEAF = 0, PETAL = 1, STEAM = 2, SMOKE = 3, EMBER = 4, FIREFLY = 5;
const SPRITE = [0, 1, 2, 2, 3, 3];          // atlas cell per kind: leaf, petal, puff, glow dot
const F = 24;                                // floats per particle in the pool

// how far away an emitter kind still gives off particles (blocks) and how many per second
const RANGE = { [EK.cup]: 16, [EK.kitchen]: 20, [EK.chimney]: 80, [EK.campfire]: 60, [EK.brazier]: 28, [EK.maple]: 30, [EK.golden]: 30,
  [EK.autumn]: 30, [EK.blossom]: 30, [EK.deciduous]: 26 };
const COLORS = {
  [EK.maple]: [[0.86, 0.22, 0.1], [0.94, 0.42, 0.12], [0.76, 0.14, 0.09], [0.96, 0.56, 0.16]],
  [EK.golden]: [[0.98, 0.8, 0.22], [0.94, 0.66, 0.14], [1.0, 0.88, 0.38], [0.88, 0.58, 0.12]],
  [EK.autumn]: [[0.86, 0.46, 0.14], [0.72, 0.32, 0.1], [0.92, 0.62, 0.2], [0.62, 0.36, 0.14]],
  [EK.deciduous]: [[0.9, 0.58, 0.16], [0.78, 0.4, 0.12], [0.86, 0.72, 0.24], [0.6, 0.42, 0.18]],
  [EK.blossom]: [[1.0, 0.78, 0.87], [0.98, 0.66, 0.8], [1.0, 0.9, 0.95], [0.96, 0.58, 0.74]],
};
// where fireflies dance on warm nights, and how many
const FIREFLY_BIOMES = { meadow: 1.0, swamp: 1.0, plains: 0.45, river: 0.5, cherry_grove: 0.35, forest: 0.25, birch_forest: 0.3, alpine_meadow: 0.4 };
const FB = new Float32Array(256);
for (const [b, v] of Object.entries(FIREFLY_BIOMES)) if (BIOME_ID[b] !== undefined) FB[BIOME_ID[b]] = v;

const VERT = /* glsl */`
in vec3 iPos;
in float iSize;
in vec4 iColor;
in vec3 iRot;
out vec2 vUv;
out vec4 vColor;
out float vDist;
out float vPuff;
void main() {
  vec4 mv = viewMatrix * vec4(iPos, 1.0);
  float c = cos(iRot.x), s = sin(iRot.x);
  vec2 q = position.xy;
  q.x *= iRot.y;
  q = vec2(q.x * c - q.y * s, q.x * s + q.y * c);
  mv.xy += q * iSize;
  gl_Position = projectionMatrix * mv;
  vUv = vec2((position.x + 0.5 + iRot.z) * 0.25, position.y + 0.5);
  vColor = iColor;
  vDist = length(mv.xyz);
  vPuff = step(1.5, iRot.z) * step(iRot.z, 2.5);       // steam and smoke
}`;
const FRAG = /* glsl */`
precision highp float;
uniform sampler2D uTex;
uniform vec3 uFogColor;
uniform float uFogNear;
uniform float uFogFar;
uniform float uHaze;
uniform float uAdd;
in vec2 vUv;
in vec4 vColor;
in float vDist;
in float vPuff;
out vec4 fragColor;
void main() {
  vec4 t = texture(uTex, vUv);
  float a = t.a * vColor.a;
  if (a < 0.01) discard;
  vec3 rgb = t.rgb * vColor.rgb;
  float fog = max((1.0 - exp(-vDist * uHaze)) * 0.88, smoothstep(uFogNear, uFogFar, vDist));
  // steam and smoke take on the colour of the air they drift in: warm grey at sunset, pale by day, dark at night
  if (uAdd > 0.5) fragColor = vec4(rgb * (1.0 - fog), a);
  else fragColor = vec4(mix(rgb, uFogColor, max(fog, vPuff * 0.3)), a);
}`;

// a 64 x 16 sheet of four white 16 x 16 sprites (tinted per particle): a maple leaf, a petal, a soft blocky puff, a
// glowing dot
function atlas() {
  const c = document.createElement('canvas');
  c.width = 64; c.height = 16;
  const g = c.getContext('2d');
  const px = (x, y, a = 1) => { g.fillStyle = `rgba(255,255,255,${a})`; g.fillRect(x, y, 1, 1); };
  // leaf: five points, a stem
  const leaf = ['......#.......', '.....###......', '..#..###..#...', '..##.###.##...', '.###########..', '..#########...', '...#######....',
    '.###########..', '..#########...', '....#####.....', '......#.......', '......#.......', '.......#......'];
  leaf.forEach((row, y) => [...row].forEach((ch, x) => { if (ch === '#') px(x + 1, y + 1, x === 7 || y === 4 ? 0.82 : 1); }));
  // petal: a small rounded heart-like blob
  const pet = ['....##.##.....', '...########...', '..##########..', '..##########..', '...########...', '....######....', '.....####.....', '......##......'];
  pet.forEach((row, y) => [...row].forEach((ch, x) => { if (ch === '#') px(16 + x + 1, y + 4, 1); }));
  // puff: a round blob with soft stepped rings (round, so a turning puff never shows corners)
  for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) {
    const r = Math.hypot(x - 7.5, y - 7.5) / 7.5;
    const a = r < 0.5 ? 0.92 : r < 0.72 ? 0.62 : r < 0.9 ? 0.3 : r < 1.0 ? 0.1 : 0;
    if (a) px(32 + x, y, a);
  }
  // glow dot: a bright core and a soft halo
  for (let y = 0; y < 16; y++) for (let x = 0; x < 16; x++) {
    const r = Math.hypot(x - 7.5, y - 7.5) / 7.5;
    const a = Math.max(0, 1 - r) ** 1.7 * 0.8 + (r < 0.22 ? 0.55 : 0);
    if (a > 0.01) px(48 + x, y, Math.min(1, a));
  }
  const t = new THREE.CanvasTexture(c);
  t.magFilter = THREE.NearestFilter;
  t.minFilter = THREE.LinearFilter;
  t.generateMipmaps = false;
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

class Pool {
  constructor(scene, max, tex, additive) {
    this.max = max;
    this.n = 0;
    this.p = new Float32Array(max * F);
    const quad = new THREE.PlaneGeometry(1, 1);
    const g = new THREE.InstancedBufferGeometry();
    g.index = quad.index;
    g.setAttribute('position', quad.getAttribute('position'));
    this.pos = new THREE.InstancedBufferAttribute(new Float32Array(max * 3), 3);
    this.size = new THREE.InstancedBufferAttribute(new Float32Array(max), 1);
    this.color = new THREE.InstancedBufferAttribute(new Float32Array(max * 4), 4);
    this.rot = new THREE.InstancedBufferAttribute(new Float32Array(max * 3), 3);
    for (const a of [this.pos, this.size, this.color, this.rot]) a.setUsage(THREE.DynamicDrawUsage);
    g.setAttribute('iPos', this.pos);
    g.setAttribute('iSize', this.size);
    g.setAttribute('iColor', this.color);
    g.setAttribute('iRot', this.rot);
    g.instanceCount = 0;
    this.geo = g;
    this.mat = new THREE.ShaderMaterial({
      glslVersion: THREE.GLSL3, vertexShader: VERT, fragmentShader: FRAG, transparent: true, depthWrite: false,
      blending: additive ? THREE.AdditiveBlending : THREE.NormalBlending,
      uniforms: { uTex: { value: tex }, uFogColor: { value: new THREE.Color() }, uFogNear: { value: 60 }, uFogFar: { value: 110 },
        uHaze: { value: 0.002 }, uAdd: { value: additive ? 1 : 0 } },
    });
    this.mesh = new THREE.Mesh(g, this.mat);
    this.mesh.frustumCulled = false;
    this.mesh.renderOrder = additive ? 12 : 11;
    scene.add(this.mesh);
  }
  // a free slot (or null when full); fields are set by the caller
  take() { if (this.n >= this.max) return -1; return this.n++ * F; }
  kill(o) { const last = (this.n - 1) * F; if (o !== last) this.p.copyWithin(o, last, last + F); this.n--; }
}

// pool layout (F floats per particle)
const X = 0, Y = 1, Z = 2, VX = 3, VY = 4, VZ = 5, AGE = 6, LIFE = 7, S0 = 8, S1 = 9, ROT = 10, ROTV = 11, FLIP = 12,
  R = 13, G = 14, B = 15, A = 16, KIND = 17, GROUND = 18, SEED = 19, HX = 20, HZ = 21, LIT = 22;

export class Particles {
  constructor(game, scene) {
    this.game = game;
    const tex = atlas();
    this.soft = new Pool(scene, MAX_SOFT, tex, false);
    this.glow = new Pool(scene, MAX_GLOW, tex, true);
    this.emitters = new Float32Array(0);     // x, y, z, kind, id, accumulator, accumulator 2 per emitter
    this.nEmit = 0;
    this.emitVersion = -1;
    this.emitCenter = '';
    this.emitT = 0;
    this.time = 0;
    this.fireflyAcc = 0;
    this.on = true;
  }

  clear() { this.soft.n = 0; this.glow.n = 0; this.soft.geo.instanceCount = 0; this.glow.geo.instanceCount = 0; }

  // emitters of the chunks within reach of the camera
  _gather(cam) {
    const w = this.game.world;
    const ccx = Math.floor(cam.x) >> 4, ccz = Math.floor(cam.z) >> 4;
    const R = 5;
    let n = 0;
    for (let dx = -R; dx <= R; dx++) for (let dz = -R; dz <= R; dz++) {
      const c = w.chunk(ccx + dx, ccz + dz);
      if (c && c.emit) n += c.emit.length / EMIT_STRIDE;
    }
    if (this.emitters.length < n * 7) this.emitters = new Float32Array(Math.ceil(n * 1.5) * 7);
    const out = this.emitters;
    let k = 0;
    for (let dx = -R; dx <= R; dx++) for (let dz = -R; dz <= R; dz++) {
      const c = w.chunk(ccx + dx, ccz + dz);
      if (!c || !c.emit) continue;
      const e = c.emit;
      for (let i = 0; i < e.length; i += EMIT_STRIDE) {
        const kind = e[i + 3];
        if (kind === EK.glow) continue;
        out[k] = c.cx * 16 + e[i]; out[k + 1] = e[i + 1]; out[k + 2] = c.cz * 16 + e[i + 2];
        out[k + 3] = kind; out[k + 4] = e[i + 4]; out[k + 5] = Math.random(); out[k + 6] = Math.random();
        k += 7;
      }
    }
    this.nEmit = k / 7;
  }

  // env: { dt, cam, wind [x, z], windSpeed, daylight, night (0..1), season, temp, raining (0..1), density (0..1.5) }
  update(dt, cam, env) {
    this.time += dt;
    const gs = (this.game.settings && this.game.settings.graphics) || {};
    const on = gs.weather_particles !== false && gs.ambient_particles !== false;
    if (!on) { if (this.on) { this.clear(); this.on = false; } return; }
    this.on = true;
    const w = this.game.world;
    const key = (Math.floor(cam.x) >> 4) + ',' + (Math.floor(cam.z) >> 4);
    this.emitT -= dt;
    if ((w.emitVersion !== this.emitVersion || key !== this.emitCenter) && this.emitT <= 0) {
      this.emitVersion = w.emitVersion;
      this.emitCenter = key;
      this.emitT = 0.4;
      this._gather(cam);
    }
    this._spawn(dt, cam, env);
    this._step(this.soft, dt, env);
    this._step(this.glow, dt, env);
    this._write(this.soft);
    this._write(this.glow);
  }

  setFog(color, near, far, haze) {
    for (const p of [this.soft, this.glow]) {
      p.mat.uniforms.uFogColor.value.copy(color);
      p.mat.uniforms.uFogNear.value = near;
      p.mat.uniforms.uFogFar.value = far;
      p.mat.uniforms.uHaze.value = haze;
    }
  }

  _spawn(dt, cam, env) {
    const em = this.emitters;
    const autumn = env.season === 'autumn' ? 1 : (env.season === 'winter' ? 0 : (env.season === 'summer' ? 0.04 : 0));
    const spring = env.season === 'spring' ? 1.6 : 1;
    const dens = env.density;
    const smokeK = 0.75 + 0.35 * clamp((12 - env.temp) / 14) + 0.25 * env.night;     // more fires when cold, and in the evening
    for (let i = 0; i < this.nEmit; i++) {
      const o = i * 7;
      const kind = em[o + 3];
      const ex = em[o] + 0.5, ey = em[o + 1], ez = em[o + 2] + 0.5;
      const dx = ex - cam.x, dy = ey - cam.y, dz = ez - cam.z;
      const d = Math.sqrt(dx * dx + dy * dy + dz * dz);
      const range = RANGE[kind] || 24;
      if (d > range) continue;
      const near = 1 - (d / range) * 0.5;
      let rate = 0, rate2 = 0;
      switch (kind) {
        case EK.cup: rate = 3.2; break;
        case EK.kitchen: rate = 1.1; break;
        case EK.chimney: rate = 1.25 * smokeK; break;
        case EK.campfire: rate = 1.4; rate2 = d < 26 ? 3.0 : 0; break;
        case EK.brazier: rate2 = d < 26 ? 2.0 : 0; break;
        case EK.maple: case EK.golden: case EK.autumn: rate = 0.08 * (1 + env.wind01 * 1.5); break;
        case EK.blossom: rate = 0.08 * spring * (1 + env.wind01 * 1.5); break;
        case EK.deciduous: rate = 0.05 * autumn * (1 + env.wind01 * 1.5); break;
        default: break;
      }
      if (rate > 0) {
        em[o + 5] += rate * dt * dens * near;
        while (em[o + 5] >= 1) { em[o + 5] -= 1; this._emit(kind, ex, ey, ez, em[o + 4], env); }
      }
      if (rate2 > 0) {
        em[o + 6] += rate2 * dt * dens;
        while (em[o + 6] >= 1) { em[o + 6] -= 1; this._ember(ex, ey, ez); }
      }
    }
    // fireflies: warm, dry, dark nights, over meadows and swamps round the camera
    const want = env.night > 0.55 && env.season !== 'winter' && env.temp > 7 && env.raining < 0.1;
    if (want) {
      this.fireflyAcc += dt * 10 * dens;
      while (this.fireflyAcc >= 1) { this.fireflyAcc -= 1; this._firefly(cam); }
    } else this.fireflyAcc = 0;
  }

  _light(x, y, z, env) {
    const L = this.game.world.lightAt(x, y, z);
    const sky = L[0] / 15, blk = L[1] / 15;
    return Math.max(0.12, Math.max(sky * sky * env.daylight, blk * 0.95));
  }

  _emit(kind, x, y, z, id, env) {
    const pool = this.soft;
    const o = pool.take();
    if (o < 0) return;
    const p = pool.p;
    const r = Math.random;
    p[o + SEED] = r() * 100;
    p[o + AGE] = 0;
    p[o + ROT] = r() * 6.28;
    p[o + FLIP] = 1;
    p[o + HX] = 0; p[o + HZ] = 0; p[o + GROUND] = -999;
    if (kind === EK.cup || kind === EK.kitchen) {
      const cup = kind === EK.cup;
      p[o + KIND] = STEAM;
      p[o + X] = x + (r() - 0.5) * (cup ? 0.1 : 0.5); p[o + Y] = y + (cup ? 0.3 : 1.02); p[o + Z] = z + (r() - 0.5) * (cup ? 0.1 : 0.5);
      p[o + VX] = 0; p[o + VY] = cup ? 0.32 + r() * 0.12 : 0.45 + r() * 0.2; p[o + VZ] = 0;
      p[o + LIFE] = cup ? 1.7 + r() * 0.9 : 2.0 + r() * 1.0;
      p[o + S0] = cup ? 0.07 : 0.14; p[o + S1] = cup ? 0.2 + r() * 0.06 : 0.42;
      p[o + ROTV] = 0; p[o + ROT] = 0;
      p[o + R] = p[o + G] = p[o + B] = 0.97; p[o + A] = cup ? 0.62 : 0.45;
      p[o + LIT] = this._light(x, y + 1, z, env);
    } else if (kind === EK.chimney || kind === EK.campfire) {
      const fire = kind === EK.campfire;
      p[o + KIND] = SMOKE;
      p[o + X] = x + (r() - 0.5) * 0.35; p[o + Y] = y + (fire ? 0.6 : 1.05); p[o + Z] = z + (r() - 0.5) * 0.35;
      p[o + VX] = (r() - 0.5) * 0.12; p[o + VY] = (fire ? 0.9 : 1.15) + r() * 0.35; p[o + VZ] = (r() - 0.5) * 0.12;
      p[o + LIFE] = (fire ? 5.0 : 7.0) + r() * 3.0;
      p[o + S0] = fire ? 0.25 : 0.35; p[o + S1] = (fire ? 1.6 : 2.4) + r() * 0.8;
      p[o + ROTV] = (r() - 0.5) * 0.4;
      const gr = fire ? 0.68 + r() * 0.12 : 0.62 + r() * 0.16;            // pale wood smoke
      p[o + R] = gr; p[o + G] = gr; p[o + B] = gr * 1.03; p[o + A] = fire ? 0.38 : 0.44;
      p[o + LIT] = this._light(x, y + 1.5, z, env);
    } else {
      const petal = kind === EK.blossom;
      p[o + KIND] = petal ? PETAL : LEAF;
      p[o + X] = x - 0.5 + r(); p[o + Y] = y - 0.05; p[o + Z] = z - 0.5 + r();
      p[o + VX] = 0; p[o + VY] = -(petal ? 0.35 + r() * 0.2 : 0.55 + r() * 0.3); p[o + VZ] = 0;
      p[o + LIFE] = 22;
      const s = petal ? 0.16 + r() * 0.06 : 0.2 + r() * 0.08;
      p[o + S0] = s; p[o + S1] = s;
      p[o + ROTV] = (r() - 0.5) * (petal ? 5 : 3.5);
      const pal = COLORS[kind] || COLORS[EK.autumn];
      const c = pal[(r() * pal.length) | 0];
      const v = 0.9 + r() * 0.2;
      p[o + R] = c[0] * v; p[o + G] = c[1] * v; p[o + B] = c[2] * v; p[o + A] = 1;
      p[o + GROUND] = this._ground(p[o + X], y - 1, p[o + Z]);
      p[o + LIT] = this._light(x, y - 1, z, env);
    }
  }

  _ember(x, y, z) {
    const pool = this.glow;
    const o = pool.take();
    if (o < 0) return;
    const p = pool.p, r = Math.random;
    p[o + KIND] = EMBER; p[o + SEED] = r() * 100; p[o + AGE] = 0;
    p[o + X] = x + (r() - 0.5) * 0.4; p[o + Y] = y + 0.35; p[o + Z] = z + (r() - 0.5) * 0.4;
    p[o + VX] = (r() - 0.5) * 0.5; p[o + VY] = 1.4 + r() * 1.4; p[o + VZ] = (r() - 0.5) * 0.5;
    p[o + LIFE] = 0.7 + r() * 1.0;
    p[o + S0] = 0.07 + r() * 0.05; p[o + S1] = 0.03;
    p[o + ROT] = 0; p[o + ROTV] = 0; p[o + FLIP] = 1;
    p[o + R] = 1.0; p[o + G] = 0.5 + r() * 0.25; p[o + B] = 0.12; p[o + A] = 1;
    p[o + HX] = 0; p[o + HZ] = 0; p[o + GROUND] = -999; p[o + LIT] = 1;
  }

  _firefly(cam) {
    const w = this.game.world;
    const r = Math.random;
    const a = r() * 6.283, d = 3 + r() * 18;
    const x = cam.x + Math.cos(a) * d, z = cam.z + Math.sin(a) * d;
    const ix = Math.floor(x), iz = Math.floor(z);
    const c = w.chunk(ix >> 4, iz >> 4);
    if (!c || !c.biomes || !c.ids) return;
    if (r() > FB[c.biomes[((ix & 15) << 4) | (iz & 15)]]) return;
    // over grass or still water only: not on roofs, paving or in the treetops
    const gy = w.rainHeight(ix, iz);
    const top = gy > 0 ? w.get(ix, gy - 1, iz) : 0;
    const tb = top > 0 ? this.game.reg.blocks[top] : null;
    if (!tb || !(tb.tint === 'grass' || tb.tint === 'water') || Math.abs(gy - cam.y) > 24) return;
    const pool = this.glow;
    const o = pool.take();
    if (o < 0) return;
    const p = pool.p;
    p[o + KIND] = FIREFLY; p[o + SEED] = r() * 100; p[o + AGE] = 0;
    p[o + X] = x; p[o + Y] = gy + 0.4 + r() * 2.2; p[o + Z] = z;
    p[o + HX] = x; p[o + HZ] = z; p[o + GROUND] = gy;
    p[o + VX] = 0; p[o + VY] = 0; p[o + VZ] = 0;
    p[o + LIFE] = 8 + r() * 8;
    p[o + S0] = 0.5 + r() * 0.15; p[o + S1] = p[o + S0];
    p[o + ROT] = 0; p[o + ROTV] = 0; p[o + FLIP] = 1;
    p[o + R] = 0.78; p[o + G] = 1.0; p[o + B] = 0.36; p[o + A] = 1; p[o + LIT] = 1;
  }

  // the first block below that a falling leaf would land on
  _ground(x, y, z) {
    const w = this.game.world, T = this.game.reg.blocks;
    const ix = Math.floor(x), iz = Math.floor(z);
    for (let yy = Math.floor(y); yy > y - 48 && yy > 0; yy--) {
      const id = w.get(ix, yy, iz);
      if (id < 0) return y - 48;
      if (id > 0 && T[id].solid) return yy + 1;
      if (id > 0 && T[id].shape === 'liquid') return yy + 0.88;
    }
    return y - 48;
  }

  _step(pool, dt, env) {
    const p = pool.p, t = this.time;
    const wx = env.wind[0] * env.windSpeed, wz = env.wind[1] * env.windSpeed;
    for (let i = 0; i < pool.n;) {
      const o = i * F;
      const age = p[o + AGE] + dt;
      if (age >= p[o + LIFE]) { pool.kill(o); continue; }
      p[o + AGE] = age;
      const kind = p[o + KIND], sd = p[o + SEED];
      if (kind === LEAF || kind === PETAL) {
        const landed = p[o + Y] <= p[o + GROUND] + 0.03;
        if (landed) {
          // lies on the ground a little while, then is gone
          if (p[o + VY] !== 0) { p[o + VY] = 0; p[o + LIFE] = age + 1.6 + Math.random(); p[o + Y] = p[o + GROUND] + 0.03; p[o + FLIP] = 0.35; }
        } else {
          const flutter = kind === PETAL ? 1.4 : 1.0;
          p[o + X] += (wx * 0.55 + Math.sin(t * 1.7 * flutter + sd) * 0.55) * dt;
          p[o + Z] += (wz * 0.55 + Math.cos(t * 1.3 * flutter + sd * 1.3) * 0.55) * dt;
          p[o + Y] += p[o + VY] * dt * (0.75 + 0.25 * Math.sin(t * 2.3 + sd));
          p[o + ROT] += p[o + ROTV] * dt;
          p[o + FLIP] = Math.sin(t * (kind === PETAL ? 4.2 : 2.6) + sd);
        }
      } else if (kind === STEAM) {
        p[o + X] += (Math.sin(age * 2.6 + sd) * 0.14 + wx * 0.05) * dt;
        p[o + Z] += (Math.cos(age * 2.1 + sd) * 0.14 + wz * 0.05) * dt;
        p[o + Y] += p[o + VY] * dt;
        p[o + VY] *= 1 - 0.35 * dt;
      } else if (kind === SMOKE) {
        const k = age / p[o + LIFE];
        p[o + X] += (p[o + VX] + wx * (0.25 + 0.75 * k) * 0.8 + Math.sin(age * 0.9 + sd) * 0.15) * dt;
        p[o + Z] += (p[o + VZ] + wz * (0.25 + 0.75 * k) * 0.8 + Math.cos(age * 0.8 + sd) * 0.15) * dt;
        p[o + Y] += p[o + VY] * dt;
        p[o + VY] = Math.max(0.35, p[o + VY] * (1 - 0.18 * dt));
        p[o + ROT] += p[o + ROTV] * dt;
      } else if (kind === EMBER) {
        p[o + X] += (p[o + VX] + Math.sin(age * 9 + sd) * 0.4 + wx * 0.2) * dt;
        p[o + Z] += (p[o + VZ] + Math.cos(age * 8 + sd) * 0.4 + wz * 0.2) * dt;
        p[o + Y] += p[o + VY] * dt;
        p[o + VY] *= 1 - 0.9 * dt;
      } else if (kind === FIREFLY) {
        // a lazy wander that stays near where it rose
        const ax = Math.sin(t * 0.7 + sd) + Math.sin(t * 1.9 + sd * 2.1) * 0.5 + (p[o + HX] - p[o + X]) * 0.25;
        const az = Math.cos(t * 0.6 + sd * 1.7) + Math.cos(t * 1.7 + sd) * 0.5 + (p[o + HZ] - p[o + Z]) * 0.25;
        const ay = Math.sin(t * 1.1 + sd * 0.7) * 0.6 + (p[o + GROUND] + 1.3 - p[o + Y]) * 0.4;
        p[o + VX] += (ax * 0.8 - p[o + VX]) * dt; p[o + VZ] += (az * 0.8 - p[o + VZ]) * dt; p[o + VY] += (ay * 0.6 - p[o + VY]) * dt;
        p[o + X] += p[o + VX] * dt; p[o + Y] += p[o + VY] * dt; p[o + Z] += p[o + VZ] * dt;
      }
      i++;
    }
  }

  _write(pool) {
    const p = pool.p, n = pool.n;
    const pos = pool.pos.array, size = pool.size.array, col = pool.color.array, rot = pool.rot.array;
    const t = this.time;
    for (let i = 0; i < n; i++) {
      const o = i * F;
      const kind = p[o + KIND];
      const k = p[o + AGE] / p[o + LIFE];
      let a = p[o + A], s = p[o + S0] + (p[o + S1] - p[o + S0]) * k, lit = 1;
      if (kind === LEAF || kind === PETAL) {
        a *= Math.min(1, p[o + AGE] * 3) * (p[o + VY] === 0 ? Math.min(1, (p[o + LIFE] - p[o + AGE]) / 0.8) : 1);
        lit = p[o + LIT];
      } else if (kind === STEAM) {
        a *= Math.min(1, k * 6) * (1 - k) * (1 - k);
        lit = 0.55 + 0.45 * p[o + LIT];
        s = p[o + S0] + (p[o + S1] - p[o + S0]) * Math.sqrt(k);
      } else if (kind === SMOKE) {
        a *= Math.min(1, k * 5) * (1 - k);
        lit = 0.4 + 0.6 * p[o + LIT];
        s = p[o + S0] + (p[o + S1] - p[o + S0]) * Math.sqrt(k);
      } else if (kind === EMBER) {
        a *= (1 - k) * (0.6 + 0.4 * Math.sin(t * 30 + p[o + SEED]));
      } else if (kind === FIREFLY) {
        // blink: a slow pulse, dark most of the time
        const ph = (t * 0.45 + p[o + SEED] * 0.137) % 1;
        a *= Math.max(0, Math.sin(Math.min(1, ph * 2.4) * Math.PI)) * Math.min(1, p[o + AGE]) * Math.min(1, (p[o + LIFE] - p[o + AGE]) * 0.7);
      }
      pos[i * 3] = p[o + X]; pos[i * 3 + 1] = p[o + Y]; pos[i * 3 + 2] = p[o + Z];
      size[i] = s;
      col[i * 4] = p[o + R] * lit; col[i * 4 + 1] = p[o + G] * lit; col[i * 4 + 2] = p[o + B] * lit; col[i * 4 + 3] = a;
      rot[i * 3] = p[o + ROT]; rot[i * 3 + 1] = p[o + FLIP]; rot[i * 3 + 2] = SPRITE[kind];
    }
    pool.geo.instanceCount = n;
    pool.pos.needsUpdate = true; pool.size.needsUpdate = true; pool.color.needsUpdate = true; pool.rot.needsUpdate = true;
  }
}
