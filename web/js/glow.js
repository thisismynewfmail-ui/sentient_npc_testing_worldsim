// Glow: a soft additive halo round every lamp near the camera - lanterns, hanging and paper lanterns, rune lamps,
// neon, LED panels, lamp blocks and posts, torches, campfires and braziers - so they read as glowing at dusk and
// at night (and indoors, where it is dim, by day as well).  Lamps come from the mesher's emitter lists (emitters.js),
// nearest first; the halos are camera-facing quads in one InstancedBufferGeometry, pulled a little toward the
// camera so a lamp's own faces don't cut them, flickering for flames.  Settings > Graphics "Lamp glow".
import * as THREE from 'three';
import { EK, EMIT_STRIDE } from './emitters.js';

const MAX = 360;
const RANGE = 72;

const VERT = /* glsl */`
in vec3 iPos;
in vec4 iColor;
in vec3 iInfo;
uniform float uTime;
uniform float uDark;
uniform float uFogNear;
uniform float uFogFar;
uniform float uHaze;
out vec2 vQ;
out vec3 vColor;
out float vA;
void main() {
  vec4 mv = viewMatrix * vec4(iPos, 1.0);
  // pulled toward the camera so the lamp's own faces don't cut the halo
  vec3 toCam = normalize(-mv.xyz);
  mv.xyz += toCam * iInfo.y;
  float flick = iInfo.z > 0.5 ? 0.86 + 0.08 * sin(uTime * 11.0 + iColor.a * 7.0) + 0.06 * sin(uTime * 23.0 + iColor.a * 3.0) : 1.0;
  // in fog and mist the light spreads into a wider, softer halo, and far lamps fade into the haze like the world
  float size = iInfo.x * (0.92 + 0.08 * flick) * (1.0 + min(uHaze * 16.0, 0.5));
  float dist = length(mv.xyz);
  float fog = max((1.0 - exp(-dist * uHaze)) * 0.88, smoothstep(uFogNear, uFogFar, dist));
  mv.xy += position.xy * size;
  gl_Position = projectionMatrix * mv;
  vQ = position.xy * 2.0;
  vColor = iColor.rgb;
  // indoors (iColor.a carries how open to the sky the lamp is, 0..1, in its fraction) lamps glow by day too
  float open = fract(iColor.a);
  vA = mix(max(uDark, 0.55), uDark, open) * flick * (1.0 - fog * 0.92);
}`;
const FRAG = /* glsl */`
precision highp float;
uniform float uStrength;
in vec2 vQ;
in vec3 vColor;
in float vA;
out vec4 fragColor;
void main() {
  float r = length(vQ);
  if (r > 1.0) discard;
  float core = pow(1.0 - r, 3.0);
  float halo = pow(1.0 - r, 1.4) * 0.35;
  fragColor = vec4(vColor * (core + halo) * vA * uStrength, 1.0);
}`;

export class Glow {
  constructor(game, scene) {
    this.game = game;
    const quad = new THREE.PlaneGeometry(1, 1);
    const g = new THREE.InstancedBufferGeometry();
    g.index = quad.index;
    g.setAttribute('position', quad.getAttribute('position'));
    this.pos = new THREE.InstancedBufferAttribute(new Float32Array(MAX * 3), 3);
    this.color = new THREE.InstancedBufferAttribute(new Float32Array(MAX * 4), 4);
    this.info = new THREE.InstancedBufferAttribute(new Float32Array(MAX * 3), 3);
    g.setAttribute('iPos', this.pos);
    g.setAttribute('iColor', this.color);
    g.setAttribute('iInfo', this.info);
    g.instanceCount = 0;
    this.geo = g;
    this.mat = new THREE.ShaderMaterial({
      glslVersion: THREE.GLSL3, vertexShader: VERT, fragmentShader: FRAG, transparent: true, depthWrite: false,
      blending: THREE.AdditiveBlending,
      uniforms: { uTime: { value: 0 }, uDark: { value: 1 }, uStrength: { value: 0.9 }, uFogNear: { value: 60 }, uFogFar: { value: 110 },
        uHaze: { value: 0.002 } },
    });
    this.mesh = new THREE.Mesh(g, this.mat);
    this.mesh.frustumCulled = false;
    this.mesh.renderOrder = 13;
    scene.add(this.mesh);
    this.version = -1;
    this.center = '';
    this.t = 0;
    this.time = 0;
    this.cand = [];
    // per block: halo colour, size, how far it is pulled toward the camera, flame flicker
    const reg = game.reg.blocks;
    this.look = reg.map((b) => {
      if (!(b.light >= 9)) return null;
      const c = b.color || [255, 220, 160];
      let col = [c[0] / 255, c[1] / 255, c[2] / 255];
      const m = Math.max(col[0], col[1], col[2]) || 1;
      col = col.map((v) => Math.min(1, (v / m) * 0.85 + 0.15));           // the hue at full brightness, a little paler
      const n = b.name;
      const fire = /torch|campfire|brazier|candle|fireplace|lantern/.test(n);
      if (fire && !/paper/.test(n)) col = [1.0, 0.7, 0.38];
      if (/^lava/.test(n)) return null;
      const cube = b.shape === 'cube' || b.shape === 'station';
      let size = cube ? 2.3 : 1.7;
      if (/torch|candle/.test(n)) size = 1.15;
      if (/campfire|brazier/.test(n)) size = 2.4;
      if (/led_panel|lamp_block|neon/.test(n)) size = 2.6;
      if (/crystal|mushroom|lichen/.test(n)) size = 1.2;
      return { col, size, push: cube ? 0.62 : 0.3, fire: fire ? 1 : 0, strength: /crystal|mushroom|lichen|waypoint/.test(n) ? 0.5 : 1 };
    });
  }

  _gather(cam) {
    const w = this.game.world;
    const ccx = Math.floor(cam.x) >> 4, ccz = Math.floor(cam.z) >> 4;
    const R = Math.ceil(RANGE / 16);
    const cand = [];
    for (let dx = -R; dx <= R; dx++) for (let dz = -R; dz <= R; dz++) {
      const c = w.chunk(ccx + dx, ccz + dz);
      if (!c || !c.emit) continue;
      const e = c.emit;
      for (let i = 0; i < e.length; i += EMIT_STRIDE) {
        const k = e[i + 3];
        if (k !== EK.glow && k !== EK.campfire && k !== EK.brazier) continue;
        const L = this.look[e[i + 4]];
        if (!L) continue;
        const x = c.cx * 16 + e[i] + 0.5, y = e[i + 1] + (k === EK.glow ? 0.5 : 0.45), z = c.cz * 16 + e[i + 2] + 0.5;
        const d2 = (x - cam.x) ** 2 + (y - cam.y) ** 2 + (z - cam.z) ** 2;
        if (d2 > RANGE * RANGE) continue;
        const sky = w.lightAt(x, y, z)[0] / 15;
        cand.push({ x, y, z, d2, L, open: sky * sky, seed: (e[i] * 7 + e[i + 2] * 13 + e[i + 1]) % 97 });
      }
    }
    cand.sort((a, b) => a.d2 - b.d2);
    this.cand = cand.slice(0, MAX);
  }

  setFog(near, far, haze) {
    const u = this.mat.uniforms;
    u.uFogNear.value = near; u.uFogFar.value = far; u.uHaze.value = haze;
  }

  // dark: 0 in broad daylight .. 1 at night
  update(dt, cam, dark) {
    this.time += dt;
    const gs = (this.game.settings && this.game.settings.graphics) || {};
    const on = gs.glow !== false;
    this.mesh.visible = on;
    if (!on) return;
    const w = this.game.world;
    const key = (Math.floor(cam.x) >> 3) + ',' + (Math.floor(cam.y) >> 3) + ',' + (Math.floor(cam.z) >> 3);
    this.t -= dt;
    if ((w.emitVersion !== this.version || key !== this.center) && this.t <= 0) {
      this.version = w.emitVersion;
      this.center = key;
      this.t = 0.35;
      this._gather(cam);
      const pos = this.pos.array, col = this.color.array, info = this.info.array;
      let n = 0;
      for (const c of this.cand) {
        const L = c.L;
        pos[n * 3] = c.x; pos[n * 3 + 1] = c.y; pos[n * 3 + 2] = c.z;
        col[n * 4] = L.col[0] * L.strength; col[n * 4 + 1] = L.col[1] * L.strength; col[n * 4 + 2] = L.col[2] * L.strength;
        col[n * 4 + 3] = c.seed + Math.min(0.999, c.open);
        info[n * 3] = L.size; info[n * 3 + 1] = L.push; info[n * 3 + 2] = L.fire;
        n++;
      }
      this.geo.instanceCount = n;
      this.pos.needsUpdate = true; this.color.needsUpdate = true; this.info.needsUpdate = true;
    }
    this.mat.uniforms.uTime.value = this.time;
    this.mat.uniforms.uDark.value = dark;
  }
}
