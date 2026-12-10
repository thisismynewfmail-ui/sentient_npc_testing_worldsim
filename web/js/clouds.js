// Blocky clouds: a field of cells round the camera drifting with the wind (cloudfield.js).  Every cell has a base
// slab and two narrower boxes stacked on it, sized on the GPU from the cell's density, so clouds are heaps of
// boxes of varying thickness - fair-weather heaps when it is clear, a continuous grey deck when overcast, thick dark low cloud in a
// storm.  They are lit from above and darker beneath, catch warm light on the sides turned to a low sun, flash with
// lightning from inside, and thin out and melt into the sky toward the edge of the field (nothing pops).  Clouds
// float at somewhat different heights, and a second, high layer of small pale patches gives fair skies depth.  All
// instanced: the CPU only sets uniforms each frame.
import * as THREE from 'three';
import { CLOUD_GLSL, cloudUniforms } from './cloudfield.js';
import { SKY_GLSL } from './skyshade.js';

const N = 64;            // main field: cells across
const NH = 36;           // high layer: cells across
const WHITE = new THREE.Color(1, 1, 1);

const VERT = /* glsl */`
in vec3 aCell;
uniform vec2 uOrigin;
uniform vec3 uCam;
uniform float uRadius;
uniform float uThick;
uniform float uSheet;
uniform float uLift;
out vec3 vW;
out vec3 vN;
out float vH;
out float vFar;
${CLOUD_GLSL}
float rnd(vec2 p) { return cHash(p * 1.7 + 13.0); }
void main() {
  vec2 c = uOrigin + aCell.xy;
  float d = cloudDensity(c);
  vec2 centre = (c + 0.5) * uCloudCell + uCloudOff;
  float far = length(centre - uCam.xz) / uRadius;
  vFar = far;
  // every cloud has a body; its middle heaps up to the full thickness
  float h = d > 0.0 ? uThick * (0.3 + 0.7 * pow(clamp(d / 0.26, 0.0, 1.0), 0.75)) : 0.0;
  h *= 1.0 - smoothstep(0.8, 1.0, far);
  // clouds float at somewhat different heights (less so in a deck)
  // (in whole blocks: neighbouring cells sit flush or a clear block apart, never a sliver)
  float y0 = floor(uCloudBase + (cNoise(c / 9.0 + 71.0) - 0.5) * uLift - h * 0.006 * uLift);
  vec3 p = position;
  vec3 w;
  float lo, hi, inset = 0.0;
  vec2 off = vec2(0.0);
  float part = aCell.z;
  if (uSheet > 0.5) { lo = 0.0; hi = h > 0.05 ? uThick * (0.6 + 0.4 * rnd(c)) : 0.0; }
  else if (part < 0.5) { lo = 0.0; hi = max(min(h, 2.5), h * 0.5); }
  else if (part < 1.5) {
    inset = 0.12 + 0.12 * rnd(c + 3.0);
    off = (vec2(rnd(c + 7.0), rnd(c + 11.0)) - 0.5) * inset;
    lo = h * 0.3; hi = h > 4.0 ? h * (0.72 + 0.1 * rnd(c + 5.0)) : 0.0;
  } else {
    inset = 0.3 + 0.14 * rnd(c + 13.0);
    off = (vec2(rnd(c + 17.0), rnd(c + 19.0)) - 0.5) * inset * 1.2;
    lo = h * 0.5; hi = h > 7.0 ? h : 0.0;
  }
  lo = floor(lo + 0.5);
  hi = floor(hi + 0.5);
  if (hi - lo < 0.5) { gl_Position = vec4(2.0, 2.0, 2.0, 1.0); vW = vec3(0.0); vN = normal; vH = 0.0; return; }
  w = vec3(centre.x + (p.x * (1.0 - inset) + off.x) * uCloudCell, y0 + lo + (p.y + 0.5) * (hi - lo), centre.y + (p.z * (1.0 - inset) + off.y) * uCloudCell);
  vH = (w.y - y0) / max(h, 0.01);
  vW = w;
  vN = normal;
  gl_Position = projectionMatrix * viewMatrix * vec4(w, 1.0);
}`;

const FRAG = /* glsl */`
precision highp float;
${SKY_GLSL}
uniform vec3 uLightDir;
uniform vec3 uSunCol;
uniform vec3 uAmb;
uniform vec3 uAlbedo;
uniform vec3 uRimCol;
uniform float uRim;
uniform float uFlash;
uniform vec2 uFlashPos;
uniform vec2 uFarFade;
uniform float uFade;
uniform float uOpacity;
uniform float uEdgeAlpha;
in vec3 vW;
in vec3 vN;
in float vH;
in float vFar;
out vec4 fragColor;
void main() {
  vec3 N = normalize(vN);
  float top = step(0.5, N.y), bottom = step(0.5, -N.y), side = 1.0 - top - bottom;
  float hh = clamp(vH, 0.0, 1.0);
  // tops in full light; sides darken a little toward the underside, which is in soft shade
  float shade = top + side * mix(0.74, 1.0, hh) + bottom * 0.72;
  float sunF = max(0.0, dot(N, uLightDir));
  vec3 col = uAlbedo * (uAmb * shade + uSunCol * (0.25 * shade + 0.75 * sunF));
  // a low sun: warm light on the sides turned to it and along the tops, and a glow on the undersides
  col += uRimCol * uRim * (pow(sunF, 1.3) * (0.4 + 0.6 * hh) + bottom * 0.45 + side * 0.15);
  // lightning lights the cloud from inside
  float fd = length(vW.xz - uFlashPos);
  col += vec3(0.78, 0.82, 1.0) * uFlash * exp(-fd * fd / 14000.0) * (0.45 + 0.55 * (1.0 - hh));
  // far off they melt into the sky behind them
  col = mix(col, skyColor(normalize(vW - cameraPosition)), clamp(smoothstep(uFarFade.x, uFarFade.y, vFar) + uFade, 0.0, 1.0));
  fragColor = vec4(col, uOpacity * mix(1.0, 1.0 - smoothstep(0.7, 1.0, vFar), uEdgeAlpha));
}`;

function cellGeometry(n, parts) {
  const box = new THREE.BoxGeometry(1, 1, 1);
  const g = new THREE.InstancedBufferGeometry();
  g.index = box.index;
  g.setAttribute('position', box.getAttribute('position'));
  g.setAttribute('normal', box.getAttribute('normal'));
  const a = new Float32Array(n * n * parts * 3);
  let k = 0;
  for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) for (let p = 0; p < parts; p++) { a[k++] = i; a[k++] = j; a[k++] = p; }
  g.setAttribute('aCell', new THREE.InstancedBufferAttribute(a, 3));
  g.instanceCount = n * n * parts;
  return g;
}

function lookUniforms() {
  return {
    uOrigin: { value: new THREE.Vector2() }, uCam: { value: new THREE.Vector3() }, uRadius: { value: 300 }, uThick: { value: 18 },
    uSheet: { value: 0 }, uLightDir: { value: new THREE.Vector3(0, 1, 0) }, uSunCol: { value: new THREE.Color(1, 1, 1) },
    uAmb: { value: new THREE.Color(0.6, 0.65, 0.75) }, uAlbedo: { value: new THREE.Color(1, 1, 1) }, uRimCol: { value: new THREE.Color(1, 0.6, 0.35) },
    uRim: { value: 0 }, uFlash: { value: 0 }, uFlashPos: { value: new THREE.Vector2() }, uFarFade: { value: new THREE.Vector2(0.35, 1.0) },
    uFade: { value: 0 }, uOpacity: { value: 1 }, uEdgeAlpha: { value: 0 }, uLift: { value: 0 },
  };
}

export class Clouds {
  // field: the cloud-field uniforms shared with the world shader (its cloud shadows follow the same clouds);
  // sky: the sky dome's uniforms (skyshade.js), so far clouds melt into the sky behind them
  constructor(scene, field, sky) {
    this.group = new THREE.Group();
    this.group.name = 'clouds';
    // main layer
    this.u = Object.assign(lookUniforms(), field, sky);
    this.mat = new THREE.ShaderMaterial({ glslVersion: THREE.GLSL3, vertexShader: VERT, fragmentShader: FRAG, uniforms: this.u, fog: false });
    this.mesh = new THREE.Mesh(cellGeometry(N, 3), this.mat);
    this.mesh.frustumCulled = false;
    this.mesh.renderOrder = 4;
    this.group.add(this.mesh);
    // high thin layer: its own field (no shadows)
    this.hf = cloudUniforms();
    this.hf.uCloudCell.value = 22;
    this.hf.uCloudScale.value = 2.4;
    this.hu = Object.assign(lookUniforms(), this.hf, sky);
    this.hu.uFarFade.value.set(0.12, 0.62);
    this.hu.uSheet.value = 1;
    this.hu.uThick.value = 1.6;
    this.hmat = new THREE.ShaderMaterial({ glslVersion: THREE.GLSL3, vertexShader: VERT, fragmentShader: FRAG, uniforms: this.hu, fog: false });
    this.hmesh = new THREE.Mesh(cellGeometry(NH, 1), this.hmat);
    this.hmesh.frustumCulled = false;
    this.hmesh.renderOrder = 3;
    this.group.add(this.hmesh);
    scene.add(this.group);
    this.drift = new THREE.Vector2();
    this.hdrift = new THREE.Vector2(37, -91);
    this.evo = 0;
  }

  get visible() { return this.group.visible; }
  set visible(v) { this.group.visible = v; }

  // w: { cover, thick, base, scale, lift, albedo (Color), amb (Color), sun (Color), sunDir (Vector3), rim, rimCol (Color),
  //      wind [x, z], speed, flash, flashPos [x, z], high (0..1: how much of the high layer shows) }
  update(dt, cam, w) {
    const u = this.u;
    this.drift.x += w.wind[0] * w.speed * dt;
    this.drift.y += w.wind[1] * w.speed * dt;
    this.evo += dt * 0.004;
    u.uCloudOff.value.copy(this.drift);
    u.uCloudCover.value = w.cover;
    u.uCloudScale.value = w.scale;
    u.uCloudEvo.value = this.evo;
    u.uCloudBase.value = w.base;
    u.uThick.value = w.thick;
    u.uLift.value = w.lift;
    const cell = u.uCloudCell.value;
    u.uOrigin.value.set(Math.floor((cam.x - this.drift.x) / cell) - (N >> 1), Math.floor((cam.z - this.drift.y) / cell) - (N >> 1));
    u.uCam.value.copy(cam);
    u.uRadius.value = cell * N * 0.5;
    for (const uu of [u, this.hu]) {
      uu.uLightDir.value.copy(w.sunDir);
      uu.uSunCol.value.copy(w.sun);
      uu.uAmb.value.copy(w.amb);
      uu.uRimCol.value.copy(w.rimCol);
      uu.uRim.value = w.rim;
      uu.uFlash.value = w.flash;
      uu.uFlashPos.value.set(w.flashPos[0], w.flashPos[1]);
    }
    u.uAlbedo.value.copy(w.albedo);
    // high layer: slower, its own coverage, fading out under a deck or in a storm
    const h = this.hu;
    this.hdrift.x += w.wind[0] * w.speed * 0.6 * dt;
    this.hdrift.y += w.wind[1] * w.speed * 0.6 * dt;
    h.uCloudOff.value.copy(this.hdrift);
    h.uCloudCover.value = 0.36;
    h.uCloudEvo.value = this.evo * 0.7 + 17;
    h.uCloudBase.value = 226;
    const hc = h.uCloudCell.value;
    h.uOrigin.value.set(Math.floor((cam.x - this.hdrift.x) / hc) - (NH >> 1), Math.floor((cam.z - this.hdrift.y) / hc) - (NH >> 1));
    h.uCam.value.copy(cam);
    h.uRadius.value = hc * NH * 0.5;
    h.uAlbedo.value.copy(w.albedo).lerp(WHITE, 0.3);
    h.uFade.value = 0.15 + (1 - w.high) * 0.85;
    this.hmesh.visible = w.high > 0.05;
  }
}
