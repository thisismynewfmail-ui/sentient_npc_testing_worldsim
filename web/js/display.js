// The NPC Display Stand in the browser (sentient/sim/display.py on the server). Every stand near the camera: the plate's
// glow (a decal in the stand's energy colour, turning with the person held, slowly when empty), a few motes rising and a
// faint hum - and when it holds someone, the field: a ghostly, translucent energy column (a shader: drifting noise, a
// fresnel rim, scan lines, the field's colour and glow, a frosted veil, a gentle throb that quickens with the person's
// fear), the energy cuffs at wrists and ankles (and the waist band) placed every frame from the person's own joints,
// tethers of light from the cuffs to two broken rings that turn with the body, sparks where a cuff jerks, the field's
// light on the person (seen at night), the opaque sheath of light over anyone held underdressed (the field never
// displays an undressed body: the sheath is kept with the person's own body, whatever the distance or the stand's
// visuals, and their body is not drawn at all in a frame its sheath could not be), and the field coming up, collapsing,
// breaking and being pried at (fx).
//
// place(e, st, dt), called by entities.js for a held person, turns them on the server's clock (every browser draws the
// same yaw for the same server instant), floats them (bob) and tilts them at the hips; display_pose.js poses them.
//
// Light rule: nothing here flashes. The throb is a +/-22 % swell at 2 Hz at most; the recovering and breaking field dims
// and recovers smoothly (display_pose.js flickerAt) - never a fresh random brightness per frame.
//
// Where a stand is: chunk payloads carry its tile (onChunk), a 'blocks' edit brings a new one (_onBlock), live
// 'display_state' messages change it without re-meshing anything (onState; the newer cfg version v always wins, so a
// chunk still loading never undoes a change). Errors never stop the frame: each stand is updated in its own try/catch.
import * as THREE from 'three';
import { clamp, angleDiff } from './util.js';
import * as DP from './display_pose.js';

const H = 128;                 // chunk height (world.js)
const BUILD_R = 64;            // a stand's visuals are built within this many metres of the camera ...
const FREE_R = 80;             // ... and freed after 3 s farther than this
const LOD_FULL = 48;           // farther: no column, cuffs, tethers or motes (the glow and the sheath only)
const LOD_ANY = 72;            // farther: nothing at all
const HUM_R = 18;
const SPARKS = 320;            // the shared spark pool (cuffs, fx)
const MOTES = 90;              // motes per stand at most
const UP = new THREE.Vector3(0, 1, 0);
const TAU = Math.PI * 2;

const keyOf = (p) => Math.floor(p[0]) + ',' + Math.floor(p[1]) + ',' + Math.floor(p[2]);
const vOf = (t) => (t && Number.isFinite(Number(t.v)) ? Math.floor(Number(t.v)) : 0);
const wrapA = (a) => a - TAU * Math.floor((a + Math.PI) / TAU);
const ease = (x) => { const t = clamp(x); return t * t * (3 - 2 * t); };

// ------------------------------------------------------------------------------------------------- shaders
const NOISE = /* glsl */`
float cHash(vec2 p) {
  uint h = uint(int(p.x)) * 374761393u + uint(int(p.y)) * 668265263u;
  h = (h ^ (h >> 13u)) * 1274126177u;
  h ^= h >> 16u;
  return float(h & 0xffffffu) / 16777216.0;
}
float cNoise(vec2 p) {
  vec2 i = floor(p), f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(mix(cHash(i), cHash(i + vec2(1.0, 0.0)), u.x), mix(cHash(i + vec2(0.0, 1.0)), cHash(i + vec2(1.0, 1.0)), u.x), u.y);
}`;
const FOG = /* glsl */`
float fogK(float dist) { return 1.0 - max((1.0 - exp(-dist * uHaze)) * 0.88, smoothstep(uFogNear, uFogFar, dist)) * 0.92; }`;
const COL_VERT = /* glsl */`
out vec3 vWorld;
out vec3 vNormal;
out float vY;
void main() {
  vec4 w = modelMatrix * vec4(position, 1.0);
  vWorld = w.xyz;
  vNormal = normalize(mat3(modelMatrix) * normal);
  vY = uv.y;                                   // 0 at the plate, 1 at the top
  gl_Position = projectionMatrix * viewMatrix * w;
}`;
const COL_FRAG = /* glsl */`
precision highp float;
uniform float uTime, uIntensity, uFlare, uPulsePhase, uScan, uHeight, uSide, uFogNear, uFogFar, uHaze, uFlicker;
uniform vec3 uColor;
in vec3 vWorld;
in vec3 vNormal;
in float vY;
out vec4 fragColor;
${NOISE}
${FOG}
void main() {
  vec3 V = normalize(cameraPosition - vWorld);
  float fres = pow(1.0 - abs(dot(normalize(vNormal), V)), 2.5);
  vec2 q = vec2((vWorld.x + vWorld.z) * 3.0, vWorld.y * 3.0 - uTime * 0.8);      // world space: no seam round the back
  float n = cNoise(q) * 0.6 + cNoise(q * 2.7 + 3.1) * 0.4;
  float scan = uScan * smoothstep(0.93, 1.0, fract(vY * uHeight * 5.0 - uTime * 0.35));
  float pulse = 0.78 + 0.22 * sin(uPulsePhase);                                    // a swell, never a strobe
  float ripple = uFlare * exp(-pow((vY - fract(uTime * 0.9)) * 7.0, 2.0));         // flares run up the column
  float ends = smoothstep(0.0, 0.06, vY) * smoothstep(1.0, 0.8, vY);
  float a = (0.05 + 0.12 * n) * ends + fres * (0.35 + 0.45 * n) * ends + scan * 0.25 * ends + ripple * 0.7 * ends;
  a *= uIntensity * pulse * uFlicker * (uSide < 0.5 ? 0.55 : 1.0);
  a *= fogK(length(vWorld - cameraPosition));
  fragColor = vec4(uColor * a * 1.6, a);
}`;
// the veil: frosted light just inside the column - additive light can't hide anything, the veil can
const VEIL_FRAG = /* glsl */`
precision highp float;
uniform float uTime, uVeil, uIntensity, uFlicker, uFogNear, uFogFar, uHaze;
uniform vec3 uColor;
in vec3 vWorld;
in vec3 vNormal;
in float vY;
out vec4 fragColor;
${NOISE}
${FOG}
void main() {
  vec2 q = vec2((vWorld.x + vWorld.z) * 2.2, vWorld.y * 2.2 - uTime * 0.25);
  float n = cNoise(q) * 0.6 + cNoise(q * 2.3 + 1.7) * 0.4;
  float ends = smoothstep(0.0, 0.05, vY) * smoothstep(1.0, 0.85, vY);
  float a = uVeil * 0.8 * (0.55 + 0.45 * n) * ends * uFlicker;
  a *= fogK(length(vWorld - cameraPosition));
  fragColor = vec4(mix(uColor, vec3(1.0), 0.55) * (0.6 + 0.4 * uIntensity), a);
}`;
// a tether: a thin line of light whose dashes flow toward the cuff (faster when the field flares)
const TETHER_VERT = /* glsl */`
out vec2 vUv;
void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;
const TETHER_FRAG = /* glsl */`
precision highp float;
uniform float uTime, uLen, uSpeed, uBright, uAlpha;
uniform vec3 uColor;
in vec2 vUv;
out vec4 fragColor;
void main() {
  float d = fract(vUv.y * max(uLen, 0.2) * 3.0 - uTime * uSpeed);
  float dash = smoothstep(0.0, 0.25, d) * smoothstep(0.8, 0.45, d);
  float a = clamp((0.45 + 0.55 * dash) * uBright * uAlpha, 0.0, 1.0);
  fragColor = vec4(uColor * a * 1.4, 1.0);                      // (additive: the light adds as bright as it is)
}`;

// ------------------------------------------------------------------------------------------------- canvas textures
function canvasTex(size, draw) {
  const c = document.createElement('canvas');
  c.width = c.height = size;
  draw(c.getContext('2d'), size);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}
// the plate's glow: a soft disc of light, a ring of eight angular glyph ticks, the lens (white: tinted by the material)
function decalTexture() {
  return canvasTex(128, (g, S) => {
    const c = S / 2;
    const rg = g.createRadialGradient(c, c, 0, c, c, c);
    rg.addColorStop(0, 'rgba(255,255,255,0.55)'); rg.addColorStop(0.45, 'rgba(255,255,255,0.22)'); rg.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = rg; g.fillRect(0, 0, S, S);
    g.strokeStyle = 'rgba(255,255,255,0.95)'; g.lineWidth = 3;
    g.beginPath(); g.arc(c, c, S * 0.33, 0, TAU); g.stroke();
    g.lineWidth = 2; g.strokeStyle = 'rgba(255,255,255,0.7)';
    g.beginPath(); g.arc(c, c, S * 0.205, 0, TAU); g.stroke();
    g.lineWidth = 3; g.strokeStyle = 'rgba(255,255,255,0.9)';
    for (let i = 0; i < 8; i++) {                         // short angular marks - no letters
      const a = i * TAU / 8, r0 = S * 0.24, r1 = S * 0.3;
      g.beginPath();
      g.moveTo(c + Math.cos(a) * r0, c + Math.sin(a) * r0);
      g.lineTo(c + Math.cos(a + 0.12) * r1, c + Math.sin(a + 0.12) * r1);
      g.lineTo(c + Math.cos(a + 0.24) * r1, c + Math.sin(a + 0.24) * r1);
      g.stroke();
    }
    const lg = g.createRadialGradient(c, c, 0, c, c, S * 0.09);
    lg.addColorStop(0, 'rgba(255,255,255,1)'); lg.addColorStop(1, 'rgba(255,255,255,0.15)');
    g.fillStyle = lg; g.beginPath(); g.arc(c, c, S * 0.09, 0, TAU); g.fill();
  });
}
function dotTexture() {
  return canvasTex(32, (g, S) => {
    const rg = g.createRadialGradient(S / 2, S / 2, 0, S / 2, S / 2, S / 2);
    rg.addColorStop(0, 'rgba(255,255,255,1)'); rg.addColorStop(0.35, 'rgba(255,255,255,0.65)'); rg.addColorStop(1, 'rgba(255,255,255,0)');
    g.fillStyle = rg; g.fillRect(0, 0, S, S);
  });
}

// '#rrggbb' -> the components as they are written to the screen (the field's own shaders draw sRGB values directly)
function setRaw(col, hex) { const c = DP.rgb(hex); col.setRGB(c[0], c[1], c[2], THREE.LinearSRGBColorSpace); return col; }

export class DisplayFields {
  constructor(game) {
    this.game = game;
    const reg = game.reg && game.reg.blocks;
    this.standId = reg ? reg.findIndex((b) => b && b.name === 'display_stand') : -1;
    this.stands = new Map();           // 'x,y,z' -> the stand as this browser knows it (and its visuals, once built)
    this.tracked = new Set();          // entity ids posed by place(): put back as they were once out of the field
    this.fx = [];                      // field effects running (each with its own meshes)
    this.sheaths = new Map();          // entity id -> the sheath of light over that held person's body
    this.hidden = new Set();           // entity ids whose body is not drawn this frame: their sheath could not be
    this.time = 0;
    this._valT = 0;
    this._errs = new Map();
    this.disposed = false;
    this.group = new THREE.Group();
    this.group.name = 'display-stands';
    if (game.scene) game.scene.add(this.group);
    this._v = [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()];
    this._q = new THREE.Quaternion();
    this._makeShared();
    this._onBlock = this._onBlock.bind(this);
    if (game.world && game.world.listeners) game.world.listeners.push(this._onBlock);
    this._offChunk = game.on ? game.on('chunk', (c) => this.onChunk(c)) : null;
    if (game.world && game.world.chunks) for (const c of game.world.chunks.values()) this.onChunk(c);    // (already in)
  }

  _makeShared() {
    const S = this.S = {};
    S.colGeo = new THREE.CylinderGeometry(1, 1, 1, 48, 1, true);
    S.colGeo.translate(0, 0.5, 0);                         // its foot at the plate: scaled (r, h, r)
    S.decalGeo = new THREE.PlaneGeometry(1.36, 1.36);
    S.decalGeo.rotateX(-Math.PI / 2);
    S.arcGeo = new THREE.TorusGeometry(1, 0.014, 6, 32, 1.75);     // a 100 degree arc of a ring (radius 1: scaled)
    S.arcGeo.rotateX(Math.PI / 2);
    S.boxGeo = new THREE.BoxGeometry(1, 1, 1);
    S.coreGeo = new THREE.CylinderGeometry(0.01, 0.016, 1, 6, 1, true);    // a tether's core (thin end at the cuff)
    S.haloGeo = new THREE.CylinderGeometry(0.03, 0.045, 1, 6, 1, true);
    S.beamGeo = new THREE.CylinderGeometry(0.05, 0.05, 1, 12, 1, true);
    S.beamGeo.translate(0, 0.5, 0);
    S.shockGeo = new THREE.TorusGeometry(1, 0.035, 6, 48);
    S.shockGeo.rotateX(Math.PI / 2);
    S.flashGeo = new THREE.SphereGeometry(1, 10, 8);
    S.decalTex = decalTexture();
    S.dotTex = dotTexture();
    // the spark pool: every spark of every stand and effect, one draw
    const pos = new Float32Array(SPARKS * 3), col = new Float32Array(SPARKS * 3);
    for (let i = 0; i < SPARKS; i++) pos[i * 3 + 1] = -1e4;
    S.sparkGeo = new THREE.BufferGeometry();
    S.sparkGeo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    S.sparkGeo.setAttribute('color', new THREE.BufferAttribute(col, 3));
    S.sparkMat = new THREE.PointsMaterial({ size: 0.1, map: S.dotTex, vertexColors: true, blending: THREE.AdditiveBlending, depthWrite: false,
      transparent: true, sizeAttenuation: true, toneMapped: false, fog: false });
    S.sparks = new THREE.Points(S.sparkGeo, S.sparkMat);
    S.sparks.frustumCulled = false;
    S.sparks.renderOrder = 17;
    this.group.add(S.sparks);
    S.sp = { vel: new Float32Array(SPARKS * 3), life: new Float32Array(SPARKS), max: new Float32Array(SPARKS), rgb: new Float32Array(SPARKS * 3), next: 0, live: 0 };
  }

  // ---------------------------------------------------------------------------------------------- where stands are
  _track(pos) {
    const st = { key: keyOf(pos), pos: [Math.floor(pos[0]), Math.floor(pos[1]), Math.floor(pos[2])], cfg: Object.assign({}, DP.DEFAULTS), v: -1,
      occ: null, name: null, since: null, cool: 0, lim: null, vis: null, ph: Math.random() * TAU, flare: 0, r: 0.55, h: 0, idle: Math.random() * TAU,
      far: 0, miss: 0, gone: 0, inT: 99, wmax: 1.45, ceil: 99, seed: (Math.random() * 1e6) | 0, crackT: 0,
      cuffKey: null, lastMT: null, lastLocal: null, sparkT: [0, 0, 0, 0], patch: null, preview: null, prevT: 0, prevV: -1, lastCuffs: null };
    this.stands.set(st.key, st);
    return st;
  }

  _fromTile(st, t) {
    st.cfg = DP.cleanCfg(t.cfg).cfg;
    st.v = vOf(t);
    st.occ = t.occ || null;
    st.name = t.name || null;
    st.since = Number.isFinite(t.since) ? t.since : null;
    st.cool = Number.isFinite(t.cool) ? t.cool : 0;
    if (t.lim && typeof t.lim === 'object') st.lim = t.lim;
  }

  // the browser's copy of the stand's tile, as a payload would carry it
  _tileOf(st) {
    return { type: 'display', v: st.v, occ: st.occ, name: st.name, since: st.since, cool: st.cool, cfg: Object.assign({}, st.cfg), lim: st.lim };
  }

  onChunk(c) {
    if (this.disposed || !c || !c.ids || this.standId < 0) return;
    try {
      const seen = new Set();
      for (const k in c.tiles) {
        const t = c.tiles[k];
        if (!t || t.type !== 'display') continue;
        const i = +k;
        if (c.ids[i] !== this.standId) continue;
        const y = i % H, col = (i - y) / H;
        const pos = [c.cx * 16 + (col >> 4), y, c.cz * 16 + (col & 15)];
        const st = this.stands.get(keyOf(pos)) || this._track(pos);
        // a display_state that came while the chunk was on its way is newer than the payload fetched before it: kept
        if (st.v < 0 || vOf(t) >= st.v) this._fromTile(st, t); else c.tiles[k] = this._tileOf(st);
        st.miss = st.gone = 0;
        seen.add(i);
      }
      // a stand with no tile (one put down by a world edit before its tile came): drawn with the default settings
      const ids = c.ids, id = this.standId;
      for (let i = 0; i < ids.length; i++) {
        if (ids[i] !== id || seen.has(i)) continue;
        const y = i % H, col = (i - y) / H;
        const pos = [c.cx * 16 + (col >> 4), y, c.cz * 16 + (col & 15)];
        const st = this.stands.get(keyOf(pos)) || this._track(pos);
        st.miss = st.gone = 0;
      }
    } catch (err) { this._fail('chunk', err); }
  }

  // a world edit: the stand placed (its tile came with it) - or anything else where a stand was
  _onBlock(x, y, z, id) {
    if (this.disposed || (id !== this.standId && !this.stands.size)) return;
    try {
      const key = x + ',' + y + ',' + z;
      if (id === this.standId) {
        const t = this.game.world.getTile(x, y, z);
        const st = this.stands.get(key) || this._track([x, y, z]);
        if (t && t.type === 'display' && (st.v < 0 || vOf(t) >= st.v)) this._fromTile(st, t);
        st.miss = st.gone = 0;
      } else if (this.stands.has(key)) this._remove(key);
    } catch (err) { this._fail('block', err); }
  }

  // display_state: a stand's settings, occupant, cooldown or room limits changed (or it is gone)
  onState(m) {
    if (this.disposed || !m || !Array.isArray(m.pos) || m.pos.length < 3) return;
    const pos = m.pos.map((v) => Math.floor(Number(v)));
    if (!pos.every(Number.isFinite)) return;
    const key = keyOf(pos);
    if (m.gone) { this._remove(key); return; }
    const st = this.stands.get(key) || this._track(pos);
    if (st.v >= 0 && vOf(m) < st.v) return;                   // (an older state, late: what we have is newer)
    const before = st.occ;
    this._fromTile(st, m);
    // this browser's panel is dragging a control: its preview stays on top of the server's echo until it rests; once
    // it rests, a server state that says otherwise (another browser, a preset) ends the preview at once
    if (st.patch) {
      if (performance.now() / 1000 - st.prevT < 0.6) st.cfg = DP.cleanCfg(st.patch, st.cfg).cfg;
      else if (DP.cleanCfg(st.patch, st.cfg).changed.length) { st.patch = null; st.preview = null; }
    }
    if (before !== st.occ) st.lastMT = st.lastLocal = null;
    // the client's copy of the tile (no world.set: nothing is re-meshed)
    const w = this.game.world, c = w && w.chunk(pos[0] >> 4, pos[2] >> 4);
    if (c && c.ids && w.get(pos[0], pos[1], pos[2]) === this.standId) c.tiles[String((((pos[0] & 15) << 4) | (pos[2] & 15)) * H + pos[1])] = this._tileOf(st);
  }

  // the panel's live preview: the new values at once (the field, the pose and the comfort meter react in this frame),
  // until the server's echo of them comes and the control rests
  preview(pos, patch) {
    const st = this.stands.get(keyOf(pos));
    if (!st || !patch) return;
    st.patch = Object.assign(st.patch || {}, patch);
    st.cfg = DP.cleanCfg(patch, st.cfg).cfg;
    st.prevT = performance.now() / 1000;
    st.prevV = st.v;
    const t = DP.limited(st.cfg, st.lim);
    st.preview = { arm: t.arm, leg: t.leg, hip: st.cfg.hip, tilt: st.cfg.tilt };
  }

  cfgAt(at) {
    const st = at && this.stands.get(keyOf(at));
    return st ? st.cfg : DP.DEFAULT_CFG;
  }

  standAt(x, y, z) { return this.stands.get(x + ',' + y + ',' + z) || null; }

  _remove(key) {
    const st = this.stands.get(key);
    if (!st) return;
    this.stands.delete(key);
    this._freeVis(st);
  }

  // ---------------------------------------------------------------------------------------------- the held body
  // entities.js: a held person's state at render time - turned on the server's clock, floating, tilted at the hips
  place(e, st, dt) {
    const s = st && st.s, d = s && s.disp;
    if (!d || !Array.isArray(d.at) || d.at.length < 3) return;
    const at = d.at, stand = this.stands.get(keyOf(at));
    const cfg = stand ? stand.cfg : DP.DEFAULT_CFG;
    const ents = this.game.entities;
    // the turn on the server's clock: the newest snapshot's yaw carried on at its angular velocity to the render
    // clock (a late snapshot never makes a spin stutter); without a clock, the interpolated yaw
    let yaw = Number.isFinite(st.yaw) ? st.yaw : 0;
    const sn = e.snaps, last = sn && sn.length ? sn[sn.length - 1] : null;
    if (last && last.s && last.s.disp && ents && Number.isFinite(ents.rt)) yaw = DP.yawAt(last.s.yaw, last.s.disp.w, last.t, ents.rt);
    if (!Number.isFinite(e.dispYaw)) e.dispYaw = yaw;
    else e.dispYaw = wrapA(e.dispYaw + angleDiff(e.dispYaw, yaw) * Math.min(1, Math.max(0, dt) * 20));
    st.yaw = e.dispYaw;
    st.speed = 0;
    if (e.dispPh === undefined) e.dispPh = DP.idPhase(e.id);
    const y = Number.isFinite(st.pos && st.pos[1]) ? st.pos[1] : at[1] + DP.PLATE_H + 0.8;
    st.pos = [at[0] + 0.5, y + DP.bobAt(performance.now() / 1000, cfg, e.dispPh), at[2] + 0.5];
    this.tracked.add(e.id);
    const m = e.model;
    if (!m || !m.group) return;                               // (a look still on its way)
    m.dispCfg = cfg;
    m.dispPreview = stand && stand.preview ? stand.preview : null;
    // the tilt: + reclines back (the model faces -z: a positive x rotation moves the top toward +z), about the hips
    const tilt = (m.dispCur ? DP.envelope(m.dispCur).tilt : clamp(cfg.tilt, -DP.TILT_MAX, DP.TILT_MAX)) * Math.PI / 180;
    const pv = (m.dims && m.dims.legLen) || 0.9;
    m.group.rotation.x = tilt;
    m.group.position.set(0, pv - pv * Math.cos(tilt), -pv * Math.sin(tilt));
  }

  // people who were held and no longer are (released, gone): their model put back as it was
  _untrack() {
    const ents = this.game.entities;
    for (const id of [...this.tracked]) {
      const e = ents && ents.map.get(id);
      if (e && e.last && e.last.disp) continue;
      this.tracked.delete(id);
      if (!e) continue;
      e.dispYaw = undefined;
      const m = e.model;
      if (m) {
        if (m.group) { m.group.rotation.x = 0; m.group.position.set(0, 0, 0); }
        m.dispCur = null; m.dispCfg = null; m.dispPreview = null;
      }
    }
  }

  // ---------------------------------------------------------------------------------------------- every frame
  update(dt) {
    if (this.disposed) return;
    const g = this.game;
    this.time += dt;
    try { this._untrack(); } catch (err) { this._fail('untrack', err); }
    this._sheaths(dt);                         // first: a held person's body is never drawn without its sheath
    const cam = g.admin && g.admin.camOn ? g.admin.camera : g.camera;     // (the overseer's while it is drawn)
    if (!cam) return;
    const now = performance.now() / 1000;
    this._valT -= dt;
    if (this._valT <= 0) { this._valT = 0.5; try { this._validate(); } catch (err) { this._fail('validate', err); } }
    this._fog = this._fogParams();
    for (const st of [...this.stands.values()]) {
      try { this._updateStand(st, dt, now, cam); } catch (err) { this._fail('stand', err); }
    }
    try { this._updateFx(dt); } catch (err) { this._fail('fx', err); }
    try { this._updateSparks(dt); } catch (err) { this._fail('sparks', err); }
    try { this._hum(cam); } catch (err) { this._fail('hum', err); }
    try { const w = g.ui && g.ui.find('display'); if (w && w.obj && w.obj.tick) w.obj.tick(dt); } catch (err) { this._fail('panel', err); }
  }

  _fogParams() {
    const u = this.game.env && this.game.env.glow && this.game.env.glow.mat && this.game.env.glow.mat.uniforms;
    return u ? [u.uFogNear.value, u.uFogFar.value, u.uHaze.value] : [60, 110, 0.002];
  }
  _fogK(d) {
    const [near, far, haze] = this._fog;
    const s = clamp((d - near) / Math.max(1e-3, far - near));
    return 1 - Math.max((1 - Math.exp(-d * haze)) * 0.88, s * s * (3 - 2 * s)) * 0.92;
  }

  // every half second: stands whose block is gone are forgotten (a chunk not loaded only after a while: a
  // display_state for a chunk still on its way must survive until it comes); what the room round each field allows
  _validate() {
    const w = this.game.world, p = this.game.player;
    if (!w) return;
    for (const st of [...this.stands.values()]) {
      const [x, y, z] = st.pos;
      const id = w.get(x, y, z);
      if (id === -1) {
        st.miss += 0.5;
        const far = p && p.pos ? Math.hypot(x - p.pos[0], z - p.pos[2]) > 200 : false;
        if (st.miss > 30 || far) this._remove(st.key);
        continue;
      }
      st.miss = 0;
      if (id !== this.standId) { st.gone += 0.5; if (st.gone > 1.5) this._remove(st.key); continue; }
      st.gone = 0;
      // the ceiling over the plate (the column never passes into it) and whether a wall stands beside the field
      let ceil = 99;
      for (let k = 1; k <= 7; k++) { if (this._solid(x, y + k, z)) { ceil = y + k; break; } }
      st.ceil = ceil;
      let blocked = false;
      for (let dx = -1; dx <= 1 && !blocked; dx++) for (let dz = -1; dz <= 1 && !blocked; dz++) {
        if (!dx && !dz) continue;
        for (let k = 1; k <= 4; k++) if (this._solid(x + dx, y + k, z + dz)) { blocked = true; break; }
      }
      st.wmax = blocked ? 0.45 : 1.45;
    }
  }
  _solid(x, y, z) {
    const id = this.game.world.get(x, y, z);
    const T = this.game.reg && this.game.reg.blocks;
    return id > 0 && T && T[id] && !!T[id].solid;
  }

  // has the field's own current pose (the occupant's snapshot) reached this browser's preview of it?
  _caughtUp(st) {
    const pv = st.preview;
    if (!pv || !st.occ) return true;
    const e = this.game.entities && this.game.entities.map.get(st.occ);
    const cur = e && e.last && e.last.disp && e.last.disp.cur;
    if (!Array.isArray(cur) || cur.length < 4) return true;
    return Math.abs(cur[0] - pv.arm) < 0.011 && Math.abs(cur[1] - pv.leg) < 0.011 && Math.abs(cur[2] - pv.hip) < 0.6 && Math.abs(cur[3] - pv.tilt) < 0.6;
  }

  _clockNow() {
    const env = this.game.env, c = env && env.clock;
    if (!c || !Number.isFinite(c.t)) return 0;
    const run = c.paused ? 0 : (c.scale || 1);
    return c.t + Math.max(0, (performance.now() - (env.clockAt || performance.now())) / 1000) * run;
  }
  // how long (clock seconds) a stand's field is still recovering after a rescue (0: ready)
  coolLeft(st) { return st ? Math.max(0, (st.cool || 0) - this._clockNow()) : 0; }

  _updateStand(st, dt, now, cam) {
    const [x, y, z] = st.pos;
    const top = y + DP.PLATE_H;
    const dist = Math.hypot(x + 0.5 - cam.position.x, top + 0.8 - cam.position.y, z + 0.5 - cam.position.z);
    // the panel's preview ends once the control rests, the server has answered (or plainly won't) and the field's own
    // values have caught up with it (else the body would step back to them: the server began moving a moment later)
    if (st.patch && now - st.prevT > 0.6 && (st.v > st.prevV || now - st.prevT > 2.5) && (this._caughtUp(st) || now - st.prevT > 4)) {
      st.patch = null; st.preview = null;
    }
    if (dist > FREE_R) { st.far += dt; if (st.far > 3 && st.vis) this._freeVis(st); } else st.far = 0;
    if (!st.vis) {
      if (dist > BUILD_R || this.game.world.get(x, y, z) !== this.standId) return;
      this._buildVis(st);
    }
    const v = st.vis, cfg = st.cfg;
    const adm = this.game.admin;
    const cut = !!(adm && adm.cutAt && y >= adm.cutAt() + 0.5);         // (the cutaway as drawn this frame)
    v.grp.visible = dist <= LOD_ANY && !cut;
    if (!v.grp.visible) return;
    const full = dist <= LOD_FULL;
    const fogK = this._fogK(dist);
    // who is held here, and their body (a model can be missing while their look is on its way)
    const ents = this.game.entities;
    const e = st.occ && ents ? ents.map.get(st.occ) : null;
    const disp = e && e.last && e.last.disp && Array.isArray(e.last.disp.at) && keyOf(e.last.disp.at) === st.key ? e.last.disp : null;
    const m = disp && e.model && e.model.j && e.model.B ? e.model : null;
    const held = !!disp;
    const cooling = this.coolLeft(st) > 0;
    st.inT += dt;
    // the throb: its phase integrated here (a change of rate never makes it jump), quickening with their fear
    const f = DP.pulseRate(cfg.pulse, held ? disp.fr : 0, held && disp.m === 'doze');
    st.ph = (st.ph + TAU * f * dt) % (TAU * 1000);
    const pw = DP.pulseWave(st.ph);
    const flick = cooling ? DP.flickerAt(this.time, st.seed) : 1;
    const glow = DP.c01(cfg.glow);
    // the cuffs' points from the joints (world), their speed in the body's own frame (a struggle, not the turning)
    let cuffs = null, fast = 0, fastI = -1;
    if (m && full) {
      e.obj.updateMatrixWorld(true);
      cuffs = this._cuffPoints(m, v);
      if (m.t !== st.lastMT) {
        const span = st.lastMT === null ? 0 : m.t - st.lastMT;
        const loc = cuffs.map((c) => e.obj.worldToLocal(this._v[0].copy(c.pos)).toArray());
        if (st.lastLocal && span > 1e-3 && span < 0.5) {
          for (let i = 0; i < 4; i++) {
            const a = st.lastLocal[i], b = loc[i];
            const sp = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]) / span;
            cuffs[i].speed = sp;
            if (sp > fast) { fast = sp; fastI = i; }
          }
        }
        st.lastLocal = loc;
        st.lastMT = m.t;
      } else if (st.cuffSpeeds) { for (let i = 0; i < 4; i++) cuffs[i].speed = st.cuffSpeeds[i]; fast = Math.max(...st.cuffSpeeds); }
      st.cuffSpeeds = cuffs.slice(0, 4).map((c) => c.speed || 0);
      st.lastCuffs = cuffs.slice(0, 4).map((c) => c.pos.toArray());
    }
    // the flare: the snapshot's, the fastest cuff's, the effects' - decaying at 1.5 a second
    const prevFlare = st.flare;
    const want = Math.max(held ? DP.c01(disp.fl) : 0, fast / 3, st.fxFlare || 0);
    st.flare = Math.max(want, st.flare - 1.5 * dt);
    st.fxFlare = Math.max(0, (st.fxFlare || 0) - 1.5 * dt);
    if (st.flare >= 0.6 && prevFlare < 0.6 && now - st.crackT > 0.25 && dist < 24) {
      st.crackT = now;
      this._crackle(dist, 1);
    }
    // sparks where a cuff jerks (or a flinch)
    if (cuffs && held) {
      const flinch = DP.c01(disp.fl) - (st.lastFl || 0) > 0.35;
      for (let i = 0; i < 4; i++) {
        if (((cuffs[i].speed || 0) > 1.2 || (flinch && i === (fastI < 0 ? 0 : fastI))) && now - st.sparkT[i] > 0.25) {
          st.sparkT[i] = now;
          this._emitSparks(cuffs[i].pos, 6 + Math.floor(Math.random() * 7), cfg.color, 1.6, 0.3);
        }
      }
    }
    st.lastFl = held ? DP.c01(disp.fl) : 0;
    // the column: round the limbs (inside the walls), from the plate to above the head or the raised hands
    let rT = 0.55, hT = 2.6;
    if (cuffs) {
      const cx = x + 0.5, cz = z + 0.5;
      let reach = 0, hands = 0;
      for (let i = 0; i < 4; i++) reach = Math.max(reach, Math.hypot(cuffs[i].pos.x - cx, cuffs[i].pos.z - cz));
      rT = Math.max(0.55, reach + 0.18);
      const feet = e.pos[1] - top;
      hands = Math.max(cuffs[0].pos.y, cuffs[1].pos.y) - e.pos[1] + 0.12;
      hT = Math.max(0.6, feet + Math.max((m.dims && m.dims.H) || 1.7, hands) + DP.FIELD_PAD);
    }
    rT = Math.min(rT, st.wmax);
    hT = Math.min(hT, Math.max(0.5, st.ceil - top - 0.02));
    const k6 = 1 - Math.exp(-6 * dt);
    st.r = st.r + (rT - st.r) * k6;
    st.h = st.h > 0 ? st.h + (hT - st.h) * k6 : hT;
    const grow = ease(st.inT / 0.6);                         // the column grows up out of the plate as the field comes up
    const showCol = full && (held || cooling);
    const colH = Math.max(0.01, st.h * grow);
    v.column.visible = showCol;
    if (showCol) {
      v.column.scale.set(st.r, colH, st.r);                      // (the veil, inside it, at 0.97 of its radius)
      const u = v.u;
      u.uTime.value = this.time;
      u.uIntensity.value = (0.25 + 0.95 * glow) * (held ? 1 : 0.65);          // (recovering: a fainter field, dimming and coming back)
      u.uFlare.value = st.flare;
      u.uScan.value = cfg.scan ? 1 : 0;
      u.uHeight.value = colH;
      u.uPulsePhase.value = st.ph;
      u.uFlicker.value = flick;
      u.uFogNear.value = this._fog[0]; u.uFogFar.value = this._fog[1]; u.uHaze.value = this._fog[2];
      setRaw(u.uColor.value, cfg.field);
      const vu = v.vu;
      vu.uTime.value = this.time; vu.uVeil.value = held ? DP.c01(cfg.veil) : 0; vu.uIntensity.value = 0.25 + 0.95 * glow;
      vu.uFlicker.value = flick; vu.uFogNear.value = this._fog[0]; vu.uFogFar.value = this._fog[1]; vu.uHaze.value = this._fog[2];
      setRaw(vu.uColor.value, cfg.field);
    }
    // the plate's glow: turning with the body when someone is held, slowly when empty
    if (held && Number.isFinite(e.dispYaw)) st.idle = e.dispYaw; else st.idle += 0.2 * dt;
    v.decal.rotation.y = st.idle;
    v.decalMat.color.set(cfg.color);
    v.decalMat.opacity = clamp((0.25 + 0.5 * glow) * pw * flick * fogK * (held ? 1 : 0.75));
    // the rings: one at the foot of the column, one at its top, turning with the body
    const showRings = held && full;
    v.rings[0].visible = v.rings[1].visible = showRings;
    if (showRings) {
      const rr = Math.max(0.3, st.r * 0.98);
      v.rings[0].position.y = 0.05;
      v.rings[1].position.y = Math.max(0.2, colH - 0.06);
      for (const rg of v.rings) { rg.scale.set(rr, 1, rr); rg.rotation.y = st.idle; }
      v.ringMat.color.set(cfg.color);
      v.ringMat.opacity = clamp((0.55 + 0.4 * glow) * flick * fogK * (0.85 + 0.15 * pw));
    }
    // the cuffs, tethers and sheath
    this._limbs(st, v, e, m, disp, cuffs, cfg, glow, pw, flick, fogK, colH, now);
    // the motes: a few rising from an empty plate, more in a field
    this._motes(st, v, dt, full, held, colH, cfg, fogK, flick);
    // the field lights the person held in it (seen at night)
    if (m && m.setLight) {
      const L = Math.max(m.lightF || 0, 0.45 + 0.5 * DP.c01(cfg.light) * glow);
      m.setLight(L, 0.15);
    }
  }

  // wrists, ankles and the waist (world), from the model's joints; the inner radius of each cuff
  _cuffPoints(m, v) {
    const B = m.B, j = m.j, s = m.s;
    const pts = v.pts || (v.pts = [0, 1, 2, 3, 4].map(() => ({ pos: new THREE.Vector3(), quat: new THREE.Quaternion(), r: 0.05, speed: 0 })));
    const set = (i, joint, ly, r) => { const c = pts[i]; joint.localToWorld(c.pos.set(0, ly, 0)); joint.getWorldQuaternion(c.quat); c.r = r; c.speed = 0; };
    const ra = (Math.max(B.armW, B.armD) / 2 + 0.35) * s, rl = (Math.max(B.shinW, B.shinD) / 2 + 0.35) * s;
    set(0, j.elbowL, -B.lowerArm + 1.5, ra);
    set(1, j.elbowR, -B.lowerArm + 1.5, ra);
    set(2, j.kneeL, -B.shinLen + 1.4, rl);
    set(3, j.kneeR, -B.shinLen + 1.4, rl);
    set(4, j.spine, 0.6, (B.waistW / 2 + 0.6) * s);
    return pts;
  }

  _limbs(st, v, e, m, disp, cuffs, cfg, glow, pw, flick, fogK, colH, now) {
    const show = !!(cuffs && disp);
    const o = v.grp.position;
    // cuffs: built for this body (their radii) and this style
    if (show) {
      const key = cfg.cuffs + ':' + cuffs.map((c) => c.r.toFixed(3)).join(',');
      if (key !== st.cuffKey) { this._buildCuffs(st, v, cuffs, cfg.cuffs); st.cuffKey = key; }
    }
    const inK = st.inT < 0.4 ? 2 - ease(st.inT / 0.4) : 1;                              // cuffs snap shut: 2 -> 1
    const flash = st.inT >= 0.4 && st.inT < 0.7 ? Math.sin(((st.inT - 0.4) / 0.3) * Math.PI) : 0;   // one flash, eased
    const strainV = show ? DP.c01(disp.st) : 0;
    const sg = show ? DP.c01(disp.sg) : 0;
    const cuffPulse = 0.85 + 0.15 * Math.sin(this.time * TAU * Math.min(3, 0.8 + 2.2 * strainV));   // faster with strain, <= 3 Hz
    for (let i = 0; i < 5; i++) {
      const g = v.cuffs[i];
      if (!g) continue;
      const on = show && (i < 4 || cfg.waist === true);
      g.visible = on;
      if (!on) continue;
      const c = cuffs[i];
      g.position.set(c.pos.x - o.x, c.pos.y - o.y, c.pos.z - o.z);
      g.quaternion.copy(c.quat);
      g.scale.setScalar(inK);
    }
    if (show) {
      v.cuffGlow.color.set(cfg.color);
      v.cuffGlow.opacity = clamp((0.55 + 0.35 * glow + 0.3 * st.flare) * cuffPulse * flick * fogK + flash);
    }
    // tethers: wrists to the top ring, ankles to the bottom ring, at the cuff's own bearing from the axis
    for (let i = 0; i < 4; i++) {
      const core = v.tethers[i], halo = v.halos[i];
      core.visible = halo.visible = show;
      if (!show) continue;
      const c = cuffs[i].pos;
      const ax = st.pos[0] + 0.5, az = st.pos[2] + 0.5;
      let bx = c.x - ax, bz = c.z - az;
      let bl = Math.hypot(bx, bz);
      if (bl < 0.05) {                                    // a cuff on the axis: the body's own side
        const yaw = Number.isFinite(e.dispYaw) ? e.dispYaw : 0, side = i % 2 === 0 ? -1 : 1;
        bx = Math.cos(yaw) * side; bz = -Math.sin(yaw) * side; bl = 1;
      }
      const rr = Math.max(0.3, st.r * 0.98);
      const anchor = this._v[1].set(ax + bx / bl * rr, o.y + (i < 2 ? Math.max(0.2, colH - 0.06) : 0.05), az + bz / bl * rr);
      const dir = this._v[2].subVectors(c, anchor);
      const len = Math.max(0.01, dir.length());
      dir.multiplyScalar(1 / len);
      const mid = this._v[3].addVectors(c, anchor).multiplyScalar(0.5);
      const thick = 1 + 0.6 * strainV;
      for (const [mesh, a] of [[core, 1], [halo, 0.25]]) {
        mesh.position.set(mid.x - o.x, mid.y - o.y, mid.z - o.z);
        mesh.quaternion.setFromUnitVectors(UP, dir);
        mesh.scale.set(thick, len, thick);
        const u = mesh.material.uniforms;
        u.uTime.value = this.time;
        u.uLen.value = len;
        u.uSpeed.value = 1.2 + 2.5 * st.flare;
        const swell = sg > 0.5 ? 1 + 0.35 * (0.5 + 0.5 * Math.sin(this.time * TAU * 2.5 + i)) : 1;     // smooth, <= 3 Hz
        u.uBright.value = (0.85 + 0.15 * Math.sin(this.time * TAU * 1.2 + i)) * swell * thick * (0.5 + 0.7 * glow) * flick * fogK * (0.6 + 0.4 * inK / 2 + flash);
        u.uAlpha.value = a;
        setRaw(u.uColor.value, cfg.color);
      }
    }
  }

  // The sheath: the field's light closed round anyone held underdressed (the snapshot's disp.sh), from the shoulders to
  // the knees - opaque, so nothing shows through, and deep enough in front for a bust or a belly. Kept with the person's
  // body (not the stand's visuals): wherever their body is drawn, at any distance, so is the sheath. As the field takes
  // them it closes round them as white light and settles into the field's colour - it never grows out of nothing.
  _sheaths(dt) {
    const ents = this.game.entities;
    const ids = new Set([...this.tracked, ...this.sheaths.keys()]);
    for (const id of ids) {
      const e = ents && ents.map.get(id);
      const d = e && e.last && e.last.disp;
      const m = e && e.model;
      const want = !!(d && d.sh && m && m.j && m.B);
      let sh = this.sheaths.get(id);
      if (!want) {
        if (sh) this._freeSheath(id, sh);
        if (this.hidden.delete(id) && m && m.group) m.group.visible = true;
        continue;
      }
      try {
        if (!sh || sh.model !== m) { if (sh) this._freeSheath(id, sh); sh = this._makeSheath(id, m); }
        sh.t += dt;
        const stand = Array.isArray(d.at) ? this.stands.get(keyOf(d.at)) : null;
        const fresh = stand && stand.inT < 1 ? 1 - ease(stand.inT / 0.6) : 0;          // the field taking them: white light
        const field = stand ? stand.cfg.field : DP.DEFAULTS.field;
        sh.mat.color.set(DP.mixHex(DP.mixHex(field, '#ffffff', 0.35), '#ffffff', fresh));
        sh.glow.color.set(field);
        e.obj.updateMatrixWorld(true);
        this._placeSheath(sh, m);
        sh.grp.visible = e.obj.visible !== false;
        if (this.hidden.delete(id)) m.group.visible = true;
      } catch (err) {
        this._fail('sheath', err);
        if (m && m.group) { m.group.visible = false; this.hidden.add(id); }   // (no sheath this frame: no body either)
      }
    }
  }

  _makeSheath(id, m) {
    const S = this.S, grp = new THREE.Group();
    const mat = new THREE.MeshBasicMaterial({ color: 0xbff4ff, toneMapped: false, fog: false });      // opaque: nothing shows through
    const glow = new THREE.MeshBasicMaterial({ color: 0x63e6ff, transparent: true, opacity: 0.4, blending: THREE.AdditiveBlending,
      depthWrite: false, side: THREE.BackSide, toneMapped: false, fog: false });
    const parts = [0, 1, 2].map(() => { const b = new THREE.Mesh(S.boxGeo, mat); b.frustumCulled = false; grp.add(b); return b; });
    const glows = [0, 1, 2].map(() => { const b = new THREE.Mesh(S.boxGeo, glow); b.frustumCulled = false; grp.add(b); return b; });
    this.group.add(grp);
    const sh = { grp, mat, glow, parts, glows, model: m, t: 0 };
    this.sheaths.set(id, sh);
    return sh;
  }

  _freeSheath(id, sh) {
    this.sheaths.delete(id);
    this.group.remove(sh.grp);
    sh.mat.dispose();
    sh.glow.dispose();
  }

  _placeSheath(sh, m) {
    const B = m.B, j = m.j, s = m.s;
    const hp = j.hips.getWorldPosition(this._v[0]), nk = j.neck.getWorldPosition(this._v[1]);
    const q = j.spine.getWorldQuaternion(this._q);
    // the torso: deep enough in front for a bust or a belly and behind for the hips; past the shoulders' line
    const bust = B.bust > 0.12 ? B.bust + 0.6 : 0;
    const belly = m.pregF > 0.15 ? 3.4 * Math.min(1, (m.pregF - 0.15) / 0.75) : 0;
    const front = B.chestD / 2 + Math.max(bust, belly) + 0.6, back = Math.max(B.chestD / 2, B.hipsZ + B.hipsD / 2) + 0.6;
    const zoff = (back - front) / 2;
    const tall = hp.distanceTo(nk) / s + 1.0;
    const torso = sh.parts[0];
    torso.position.copy(hp).add(nk).multiplyScalar(0.5).add(this._v[2].set(0, 0, zoff * s).applyQuaternion(q));
    torso.quaternion.copy(q);
    torso.scale.set((Math.max(B.chestW, B.hipsW) + 1.2) * s, tall * s, (front + back) * s);
    // the thighs, to the knees
    for (const [i, side] of [[1, 'L'], [2, 'R']]) {
      const hip = j['hip' + side].getWorldPosition(this._v[0]), kn = j['knee' + side].getWorldPosition(this._v[1]);
      const p = sh.parts[i];
      p.position.copy(hip).add(kn).multiplyScalar(0.5);
      j['hip' + side].getWorldQuaternion(p.quaternion);
      p.scale.set((B.legW + 1.0) * s, (B.thighLen + 0.6) * s, (B.legD + 1.0) * s);
    }
    for (let i = 0; i < 3; i++) {
      const gl = sh.glows[i], p = sh.parts[i];
      gl.position.copy(p.position); gl.quaternion.copy(p.quaternion); gl.scale.copy(p.scale).multiplyScalar(1.04);
    }
  }

  _motes(st, v, dt, full, held, colH, cfg, fogK, flick) {
    const M = v.motes;
    M.points.visible = full;
    if (!full) return;
    const want = Math.round(DP.c01(cfg.sparks) * (held ? MOTES : 25));
    const pos = M.pos, col = M.col, base = DP.rgb(cfg.color);
    const top = held ? Math.max(0.6, colH - 0.1) : 1.1;
    const rad = Math.max(0.2, (held ? st.r : 0.5) * 0.9);
    for (let i = 0; i < MOTES; i++) {
      if (M.life[i] <= 0) {
        if (i >= want || Math.random() > dt * 3) { col[i * 3] = col[i * 3 + 1] = col[i * 3 + 2] = 0; continue; }
        const a = Math.random() * TAU, r = Math.sqrt(Math.random()) * rad;
        M.ang[i] = a; M.rad[i] = r;
        pos[i * 3 + 1] = 0.02 + Math.random() * 0.1;
        M.vy[i] = 0.25 + Math.random() * 0.35;
        M.life[i] = 1;
      }
      M.ang[i] += dt * 0.3;
      const y = pos[i * 3 + 1] + M.vy[i] * dt;
      pos[i * 3 + 1] = y;
      pos[i * 3] = Math.cos(M.ang[i]) * M.rad[i];
      pos[i * 3 + 2] = Math.sin(M.ang[i]) * M.rad[i];
      const fade = clamp((top - y) / 0.4) * clamp(y / 0.15);
      if (y >= top) M.life[i] = 0;
      const k = fade * fogK * flick * 0.9;
      col[i * 3] = base[0] * k; col[i * 3 + 1] = base[1] * k; col[i * 3 + 2] = base[2] * k;
    }
    M.geo.attributes.position.needsUpdate = true;
    M.geo.attributes.color.needsUpdate = true;
  }

  // ---------------------------------------------------------------------------------------------- building the visuals
  _buildVis(st) {
    const S = this.S, g = new THREE.Group();
    g.name = 'display-stand ' + st.key;
    g.position.set(st.pos[0] + 0.5, st.pos[1] + DP.PLATE_H, st.pos[2] + 0.5);    // the plate's top, at its centre
    this.group.add(g);
    const v = st.vis = { grp: g, own: [] };
    const mat = (m) => { v.own.push(m); return m; };
    // the plate's glow
    v.decalMat = mat(new THREE.MeshBasicMaterial({ map: S.decalTex, color: 0xffffff, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -2, toneMapped: false, fog: false }));
    v.decal = new THREE.Mesh(S.decalGeo, v.decalMat);
    v.decal.position.y = 0.004;
    v.decal.renderOrder = 12;
    g.add(v.decal);
    // the column: drawn back then front (the opaque person reads as inside it), and the veil just inside it
    const u = v.u = { uTime: { value: 0 }, uIntensity: { value: 1 }, uFlare: { value: 0 }, uPulsePhase: { value: 0 }, uScan: { value: 1 },
      uHeight: { value: 2 }, uFogNear: { value: 60 }, uFogFar: { value: 110 }, uHaze: { value: 0.002 }, uFlicker: { value: 1 },
      uColor: { value: new THREE.Color(0.39, 0.9, 1.0) } };
    const colMat = (side, uSide) => mat(new THREE.ShaderMaterial({ glslVersion: THREE.GLSL3, vertexShader: COL_VERT, fragmentShader: COL_FRAG,
      uniforms: Object.assign({}, u, { uSide: { value: uSide } }), transparent: true, depthWrite: false, blending: THREE.AdditiveBlending,
      side, toneMapped: false, fog: false }));
    v.column = new THREE.Group();
    const back = new THREE.Mesh(S.colGeo, colMat(THREE.BackSide, 0));
    const front = new THREE.Mesh(S.colGeo, colMat(THREE.FrontSide, 1));
    back.renderOrder = 14; front.renderOrder = 15;
    back.frustumCulled = front.frustumCulled = false;
    v.column.add(back, front);
    const vu = v.vu = { uTime: { value: 0 }, uVeil: { value: 0.15 }, uIntensity: { value: 1 }, uFlicker: { value: 1 }, uFogNear: { value: 60 },
      uFogFar: { value: 110 }, uHaze: { value: 0.002 }, uColor: { value: new THREE.Color(0.39, 0.9, 1.0) } };
    v.veil = new THREE.Mesh(S.colGeo, mat(new THREE.ShaderMaterial({ glslVersion: THREE.GLSL3, vertexShader: COL_VERT, fragmentShader: VEIL_FRAG,
      uniforms: vu, transparent: true, depthWrite: false, blending: THREE.NormalBlending, side: THREE.FrontSide, toneMapped: false, fog: false })));
    v.veil.renderOrder = 16;
    v.veil.frustumCulled = false;
    v.veil.scale.set(0.97, 1, 0.97);
    v.column.add(v.veil);
    v.column.visible = false;
    g.add(v.column);
    // the rings: two broken rings of three arcs each
    v.ringMat = mat(new THREE.MeshBasicMaterial({ color: 0x63e6ff, transparent: true, opacity: 0.85, blending: THREE.AdditiveBlending, depthWrite: false,
      toneMapped: false, fog: false }));
    v.rings = [0, 1].map(() => {
      const rg = new THREE.Group();
      for (let k = 0; k < 3; k++) { const a = new THREE.Mesh(S.arcGeo, v.ringMat); a.rotation.y = k * TAU / 3; rg.add(a); }
      rg.visible = false;
      g.add(rg);
      return rg;
    });
    // the cuffs (their meshes are made for the body they hold: _buildCuffs) and the tethers
    v.cuffGlow = mat(new THREE.MeshBasicMaterial({ color: 0x63e6ff, transparent: true, opacity: 0.85, blending: THREE.AdditiveBlending, depthWrite: false,
      toneMapped: false, fog: false }));
    v.cuffBand = mat(new THREE.MeshPhongMaterial({ color: 0x2a3038, specular: 0xdfe6ee, shininess: 70, emissive: 0x0b0e12, side: THREE.DoubleSide }));
    v.cuffs = [null, null, null, null, null];
    v.cuffGeos = [];
    const tether = (geo) => {
      const m = mat(new THREE.ShaderMaterial({ glslVersion: THREE.GLSL3, vertexShader: TETHER_VERT, fragmentShader: TETHER_FRAG,
        uniforms: { uTime: { value: 0 }, uLen: { value: 1 }, uSpeed: { value: 1.2 }, uBright: { value: 1 }, uAlpha: { value: 1 },
          uColor: { value: new THREE.Color(0.39, 0.9, 1.0) } },
        transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, toneMapped: false, fog: false }));
      const mesh = new THREE.Mesh(geo, m);
      mesh.visible = false;
      mesh.frustumCulled = false;
      g.add(mesh);
      return mesh;
    };
    v.tethers = [0, 1, 2, 3].map(() => tether(S.coreGeo));
    v.halos = [0, 1, 2, 3].map(() => tether(S.haloGeo));
    // the motes
    const pos = new Float32Array(MOTES * 3), col = new Float32Array(MOTES * 3);
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geo.setAttribute('color', new THREE.BufferAttribute(col, 3));
    const pm = mat(new THREE.PointsMaterial({ size: 0.06, map: S.dotTex, vertexColors: true, blending: THREE.AdditiveBlending, depthWrite: false,
      transparent: true, sizeAttenuation: true, toneMapped: false, fog: false }));
    const points = new THREE.Points(geo, pm);
    points.frustumCulled = false;
    points.renderOrder = 17;
    g.add(points);
    v.motes = { geo, points, pos, col, life: new Float32Array(MOTES), ang: new Float32Array(MOTES), rad: new Float32Array(MOTES), vy: new Float32Array(MOTES) };
    st.cuffKey = null;
  }

  // the cuffs for this body: double energy rings, or a dark metal band with a glowing edge
  _buildCuffs(st, v, cuffs, style) {
    for (const c of v.cuffs) if (c) v.grp.remove(c);
    for (const geo of v.cuffGeos) geo.dispose();
    v.cuffGeos = [];
    v.cuffs = cuffs.map((c) => {
      const grp = new THREE.Group();
      const r = c.r;
      if (style === 'band') {
        const band = new THREE.CylinderGeometry(r + 0.008, r + 0.008, 0.07, 16, 1, true);
        const edge = new THREE.TorusGeometry(r + 0.012, 0.009, 6, 24);
        edge.rotateX(Math.PI / 2);
        v.cuffGeos.push(band, edge);
        grp.add(new THREE.Mesh(band, v.cuffBand));
        const e1 = new THREE.Mesh(edge, v.cuffGlow); e1.position.y = -0.035; grp.add(e1);
        const e2 = new THREE.Mesh(edge, v.cuffGlow); e2.position.y = 0.035; e2.scale.setScalar(0.98); grp.add(e2);
      } else {
        const ring = new THREE.TorusGeometry(r, 0.012, 8, 24);
        ring.rotateX(Math.PI / 2);                                   // the torus's axis along the limb
        v.cuffGeos.push(ring);
        for (const yy of [-0.015, 0.015]) { const t = new THREE.Mesh(ring, v.cuffGlow); t.position.y = yy; grp.add(t); }
      }
      grp.visible = false;
      for (const ch of grp.children) ch.frustumCulled = false;
      v.grp.add(grp);
      return grp;
    });
  }

  _freeVis(st) {
    const v = st.vis;
    if (!v) return;
    st.vis = null;
    st.cuffKey = null;
    this.group.remove(v.grp);
    for (const m of v.own) m.dispose();
    for (const geo of v.cuffGeos || []) geo.dispose();
    if (v.motes) v.motes.geo.dispose();
  }

  // ---------------------------------------------------------------------------------------------- sparks and effects
  _emitSparks(at, n, color, speed = 1.5, life = 0.3, dir = null, spread = 1) {
    const S = this.S.sp, pos = this.S.sparkGeo.attributes.position.array;
    const base = DP.rgb(color), wx = at.x ?? at[0], wy = at.y ?? at[1], wz = at.z ?? at[2];
    for (let k = 0; k < n; k++) {
      const i = S.next;
      S.next = (S.next + 1) % SPARKS;
      pos[i * 3] = wx; pos[i * 3 + 1] = wy; pos[i * 3 + 2] = wz;
      let vx = Math.random() * 2 - 1, vy = Math.random() * 1.6 - 0.3, vz = Math.random() * 2 - 1;
      if (dir) { vx = dir[0] + vx * spread; vy = dir[1] + vy * spread; vz = dir[2] + vz * spread; }
      const l = Math.hypot(vx, vy, vz) || 1, sp = speed * (0.5 + Math.random() * 0.8);
      S.vel[i * 3] = vx / l * sp; S.vel[i * 3 + 1] = vy / l * sp; S.vel[i * 3 + 2] = vz / l * sp;
      S.max[i] = S.life[i] = life * (0.6 + Math.random() * 0.8);
      const wh = 0.25 + Math.random() * 0.5;                            // sparks burn white-hot at their heart
      S.rgb[i * 3] = base[0] + (1 - base[0]) * wh; S.rgb[i * 3 + 1] = base[1] + (1 - base[1]) * wh; S.rgb[i * 3 + 2] = base[2] + (1 - base[2]) * wh;
    }
    S.live = Math.max(S.live, 1);
  }

  _updateSparks(dt) {
    const S = this.S.sp;
    if (!S.live) return;
    const pos = this.S.sparkGeo.attributes.position.array, col = this.S.sparkGeo.attributes.color.array;
    let any = 0;
    for (let i = 0; i < SPARKS; i++) {
      if (S.life[i] <= 0) continue;
      S.life[i] -= dt;
      if (S.life[i] <= 0) { col[i * 3] = col[i * 3 + 1] = col[i * 3 + 2] = 0; pos[i * 3 + 1] = -1e4; continue; }
      any++;
      S.vel[i * 3 + 1] -= 3.0 * dt;
      const drag = Math.exp(-2.5 * dt);
      S.vel[i * 3] *= drag; S.vel[i * 3 + 2] *= drag;
      pos[i * 3] += S.vel[i * 3] * dt; pos[i * 3 + 1] += S.vel[i * 3 + 1] * dt; pos[i * 3 + 2] += S.vel[i * 3 + 2] * dt;
      const k = S.life[i] / S.max[i];
      col[i * 3] = S.rgb[i * 3] * k; col[i * 3 + 1] = S.rgb[i * 3 + 1] * k; col[i * 3 + 2] = S.rgb[i * 3 + 2] * k;
    }
    S.live = any;
    this.S.sparkGeo.attributes.position.needsUpdate = true;
    this.S.sparkGeo.attributes.color.needsUpdate = true;
  }

  _distTo(p) {
    const g = this.game, cam = g.admin && g.admin.camOn ? g.admin.camera : g.camera;
    if (!cam || !p) return 0;
    return Math.hypot(p[0] + 0.5 - cam.position.x, p[1] - cam.position.y, p[2] + 0.5 - cam.position.z);
  }
  _crackle(dist, n) {
    const au = this.game.audio;
    if (!au || !au.ctx || !au._burst) return;
    const k = clamp(1 - dist / 24);
    if (k <= 0) return;
    for (let i = 0; i < n; i++) au._burst(4200, 0.05, 0.12 * k, 6, 'highpass', i * (0.06 + Math.random() * 0.05));
  }

  // fx display_in / display_out / display_break / display_tamper (game.js routes them here)
  onFx(m) {
    if (this.disposed || !m) return;
    try { this._onFx(m); } catch (err) { this._fail('fx ' + m.kind, err); }
  }

  _onFx(m) {
    const at = Array.isArray(m.at) && m.at.length >= 3 ? m.at.map((v) => Math.floor(Number(v))) : null;
    const st = at ? this.stands.get(keyOf(at)) : null;
    const col = typeof m.color === 'string' ? m.color : (st ? st.cfg.color : DP.DEFAULTS.color);
    const au = this.game.audio;
    const dist = at ? this._distTo([at[0], at[1] + 1, at[2]]) : (Array.isArray(m.pos) ? this._distTo([m.pos[0] - 0.5, m.pos[1], m.pos[2] - 0.5]) : 0);
    const loud = clamp(1 - dist / 40, 0.05, 1);
    const top = at ? at[1] + DP.PLATE_H : 0;
    if (m.kind === 'display_in') {
      if (st) { st.inT = 0; st.h = 0; st.fxFlare = 1; }
      if (at) this._addFx({ kind: 'beam', at, col, dur: 0.3 });
      if (au && au.ctx && au._tone) au._tone(220, 0.6, 0.18 * loud, 'sine', 3);
    } else if (m.kind === 'display_out') {
      const death = m.why === 'death';
      const h0 = st && st.h > 0.3 ? st.h : 2.6, r0 = st ? st.r : 0.55;
      if (at) {
        this._addFx({ kind: 'collapse', at, col: st ? st.cfg.field : col, dur: death ? 1.5 : 0.5, death, h0, r0, glow: st ? st.cfg.glow : 0.7 });
        if (!death) {
          this._addFx({ kind: 'shock', at, col, dur: 0.5 });
          for (const c of (st && st.lastCuffs) || []) this._addFx({ kind: 'flash', pos: c, col, dur: 0.25 });
          this._emitSparks([at[0] + 0.5, top + 0.1, at[2] + 0.5], 30, col, 2.2, 0.5, [0, 0.8, 0], 1.2);
        }
      }
      if (st) { st.lastCuffs = null; st.inT = 99; }
      if (au && au.ctx && au._tone && !death) { au._tone(660, 0.5, 0.15 * loud, 'sine', 0.33); au._burst(1200, 0.25, 0.3 * loud); }
      else if (au && au.ctx && au._tone) au._tone(330, 1.4, 0.08 * loud, 'sine', 0.5);
    } else if (m.kind === 'display_break') {
      if (at) {
        this._emitSparks([at[0] + 0.5, top + 0.1, at[2] + 0.5], 60, col, 3.2, 0.8, [0, 2.2, 0], 0.8);
        this._addFx({ kind: 'collapse', at, col, dur: 0.4, broken: true, h0: st && st.h > 0.3 ? st.h : 2.6, r0: st ? st.r : 0.55, glow: st ? st.cfg.glow : 0.7, seed: st ? st.seed : 1 });
      }
      this._crackle(dist, 3);
      if (au && au.ctx && au._burst) au._burst(300, 0.4, 0.5 * loud);
    } else if (m.kind === 'display_tamper') {
      if (!at) return;
      const e = m.by && this.game.entities ? this.game.entities.map.get(m.by) : null;
      let dx = 1, dz = 0;
      if (e && e.pos) { dx = e.pos[0] - (at[0] + 0.5); dz = e.pos[2] - (at[2] + 0.5); const l = Math.hypot(dx, dz) || 1; dx /= l; dz /= l; }
      this._emitSparks([at[0] + 0.5 + dx * 0.5, top + 0.05, at[2] + 0.5 + dz * 0.5], 12, col, 2.0, 0.4, [dx, 0.7, dz], 0.6);
      if (st) st.fxFlare = Math.max(st.fxFlare || 0, 0.7);
      this._crackle(dist, 1);
    }
  }

  _addFx(f) {
    const S = this.S;
    f.t = 0;
    f.objs = [];
    const add = (o) => { o.frustumCulled = false; this.group.add(o); f.objs.push(o); return o; };
    if (f.kind === 'beam') {
      f.mat = new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.9, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false, fog: false });
      const b = add(new THREE.Mesh(S.beamGeo, f.mat));
      b.position.set(f.at[0] + 0.5, f.at[1] + DP.PLATE_H, f.at[2] + 0.5);
      b.scale.set(1, 3, 1);
      f.tint = new THREE.Color(f.col);
    } else if (f.kind === 'shock') {
      f.mat = new THREE.MeshBasicMaterial({ color: f.col, transparent: true, opacity: 0.9, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false, fog: false });
      const r = add(new THREE.Mesh(S.shockGeo, f.mat));
      r.position.set(f.at[0] + 0.5, f.at[1] + DP.PLATE_H + 0.03, f.at[2] + 0.5);
    } else if (f.kind === 'flash') {
      f.mat = new THREE.MeshBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.9, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false, fog: false });
      const s = add(new THREE.Mesh(S.flashGeo, f.mat));
      s.position.set(f.pos[0], f.pos[1], f.pos[2]);
      s.scale.setScalar(0.05);
    } else if (f.kind === 'collapse') {
      f.u = { uTime: { value: this.time }, uIntensity: { value: 0.25 + 0.95 * DP.c01(f.glow) }, uFlare: { value: 0.6 }, uPulsePhase: { value: 0 },
        uScan: { value: 1 }, uHeight: { value: f.h0 }, uFogNear: { value: this._fog ? this._fog[0] : 60 }, uFogFar: { value: this._fog ? this._fog[1] : 110 },
        uHaze: { value: this._fog ? this._fog[2] : 0.002 }, uFlicker: { value: 1 }, uColor: { value: setRaw(new THREE.Color(), f.col) } };
      f.mats = [THREE.BackSide, THREE.FrontSide].map((side, i) => new THREE.ShaderMaterial({ glslVersion: THREE.GLSL3, vertexShader: COL_VERT,
        fragmentShader: COL_FRAG, uniforms: Object.assign({}, f.u, { uSide: { value: i } }), transparent: true, depthWrite: false,
        blending: THREE.AdditiveBlending, side, toneMapped: false, fog: false }));
      f.mesh = new THREE.Group();
      f.mats.forEach((mt, i) => { const ms = new THREE.Mesh(S.colGeo, mt); ms.renderOrder = 14 + i; ms.frustumCulled = false; f.mesh.add(ms); });
      f.mesh.position.set(f.at[0] + 0.5, f.at[1] + DP.PLATE_H, f.at[2] + 0.5);
      f.mesh.scale.set(f.r0, f.h0, f.r0);
      add(f.mesh);
    }
    this.fx.push(f);
  }

  _updateFx(dt) {
    for (const f of [...this.fx]) {
      f.t += dt;
      const k = clamp(f.t / f.dur);
      if (f.kind === 'beam') {
        f.mat.color.copy(f.tint).lerp(new THREE.Color(1, 1, 1), 0.6);
        f.mat.opacity = 0.9 * (1 - k);
        f.objs[0].scale.set(1 + k, 3, 1 + k);
      } else if (f.kind === 'shock') {
        f.objs[0].scale.setScalar(0.4 + k * 1.4);
        f.mat.opacity = 0.9 * (1 - k);
      } else if (f.kind === 'flash') {
        f.objs[0].scale.setScalar(0.05 + 0.12 * Math.sin(k * Math.PI));
        f.mat.opacity = 0.9 * Math.sin(k * Math.PI);
      } else if (f.kind === 'collapse') {
        f.u.uTime.value = this.time;
        if (f.death) { f.u.uFlicker.value = 1 - ease(k); }                             // the light dims out slowly
        else if (f.broken) { f.u.uFlicker.value = DP.flickerAt(this.time, f.seed || 1) * (1 - ease(k)); }   // dims out, no strobe
        else { const hk = 1 - ease(k); f.mesh.scale.set(f.r0 * (1 - 0.3 * k), Math.max(0.01, f.h0 * hk), f.r0 * (1 - 0.3 * k)); f.u.uHeight.value = f.h0 * hk; }
      }
      if (f.t >= f.dur) this._endFx(f);
    }
  }

  _endFx(f) {
    const i = this.fx.indexOf(f);
    if (i >= 0) this.fx.splice(i, 1);
    for (const o of f.objs || []) this.group.remove(o);
    if (f.mat) f.mat.dispose();
    for (const m of f.mats || []) m.dispose();
  }

  // ---------------------------------------------------------------------------------------------- the hum
  // the nearest stand within 18 m drones: two low oscillators through a low-pass filter, swelling with the throb
  _hum(cam) {
    const au = this.game.audio;
    if (!au || !au.ctx || !au.master) { this._stopHum(); return; }
    let best = null, bd = HUM_R;
    for (const st of this.stands.values()) {
      if (!st.vis || !(DP.c01(st.cfg.hum) > 0)) continue;
      const d = Math.hypot(st.pos[0] + 0.5 - cam.position.x, st.pos[1] + 1 - cam.position.y, st.pos[2] + 0.5 - cam.position.z);
      if (d < bd) { bd = d; best = st; }
    }
    if (!best) { this._fadeHum(); return; }
    const ctx = au.ctx;
    if (!this.humN) {
      const o1 = ctx.createOscillator(), o2 = ctx.createOscillator(), lp = ctx.createBiquadFilter(), g = ctx.createGain();
      o1.type = 'sine'; o1.frequency.value = 58;
      o2.type = 'triangle'; o2.frequency.value = 116.5;
      lp.type = 'lowpass'; lp.frequency.value = 420;
      g.gain.value = 0;
      o1.connect(lp); o2.connect(lp); lp.connect(g); g.connect(au.master);
      o1.start(); o2.start();
      this.humN = { o1, o2, lp, g };
    }
    clearTimeout(this._humStop);
    this._humStop = null;
    const held = !!best.occ;
    const vol = (au.vol && Number.isFinite(au.vol.effects)) ? au.vol.effects : 0.8;
    const target = DP.c01(best.cfg.hum) * 0.06 * vol * (1 - bd / HUM_R) * (0.85 + 0.15 * DP.pulseWave(best.ph)) * (held ? 1 : 0.45);
    this.humN.g.gain.setTargetAtTime(target, ctx.currentTime, 0.1);
  }
  _fadeHum() {
    if (!this.humN || this._humStop) return;
    const au = this.game.audio;
    try { this.humN.g.gain.setTargetAtTime(0, au.ctx.currentTime, 0.12); } catch (e) { /* closed */ }
    this._humStop = setTimeout(() => this._stopHum(), 600);
  }
  _stopHum() {
    clearTimeout(this._humStop);
    this._humStop = null;
    const n = this.humN;
    this.humN = null;
    if (!n) return;
    for (const node of [n.o1, n.o2]) { try { node.stop(); } catch (e) { /* stopped */ } }
    for (const node of [n.o1, n.o2, n.lp, n.g]) { try { node.disconnect(); } catch (e) { /* gone */ } }
  }

  // ---------------------------------------------------------------------------------------------- the end
  // a frame of one stand failed: said once per message (not sixty times a second), the rest carry on
  _fail(where, err) {
    const key = where + ' ' + (err && err.message);
    const n = (this._errs.get(key) || 0) + 1;
    this._errs.set(key, n);
    if (n === 1 && this._errs.size <= 40) console.error('display stand: ' + where + ' failed', err);
  }

  dispose() {
    if (this.disposed) return;
    this.disposed = true;
    try { if (this._offChunk) this._offChunk(); } catch (e) { /* gone */ }
    const w = this.game.world;
    if (w && w.listeners) { const i = w.listeners.indexOf(this._onBlock); if (i >= 0) w.listeners.splice(i, 1); }
    for (const st of this.stands.values()) this._freeVis(st);
    this.stands.clear();
    for (const f of [...this.fx]) this._endFx(f);
    const ents = this.game.entities;
    for (const [id, sh] of [...this.sheaths]) this._freeSheath(id, sh);
    for (const id of this.hidden) { const e = ents && ents.map.get(id); if (e && e.model && e.model.group) e.model.group.visible = true; }
    this.hidden.clear();
    for (const id of this.tracked) {
      const e = ents && ents.map.get(id);
      if (e && e.model && e.model.group) { e.model.group.rotation.x = 0; e.model.group.position.set(0, 0, 0); }
    }
    this.tracked.clear();
    this._stopHum();
    if (this.group.parent) this.group.parent.remove(this.group);
    const S = this.S;
    for (const k of ['colGeo', 'decalGeo', 'arcGeo', 'boxGeo', 'coreGeo', 'haloGeo', 'beamGeo', 'shockGeo', 'flashGeo', 'sparkGeo']) if (S[k]) S[k].dispose();
    for (const k of ['decalTex', 'dotTex']) if (S[k]) S[k].dispose();
    if (S.sparkMat) S.sparkMat.dispose();
  }
}
