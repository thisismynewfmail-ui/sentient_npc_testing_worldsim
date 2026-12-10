// The map marker in the world: a beacon over the spot you marked on the world map (a right-click there; map.js). A
// pillar of ember light rising from the ground with sparks drifting up it, a brass compass ring turning slowly on the
// ground, and a floating brass compass-star with the distance in metres under it - kept a readable size at any distance
// (it scales with the distance, within limits) and drawn through whatever stands in between, fading as you reach the
// spot - plus a brass diamond on the compass strip at the top of the HUD. It sits on the ground once the land there is
// loaded (before that, at the height the world map gives). Not the waypoint block's blue marker (O): brass and ember,
// the colours of the game's own panels.
import * as THREE from 'three';
import { h, clamp, lerp } from './util.js';
import { T } from './shapes.js';

const FAR = 900;                 // farther than this, it is drawn this far along the line of sight (inside the far plane)
const RING_FADE = [90, 150];     // the ground ring fades out between these distances
const AT = [1.5, 9];             // ... and the whole beacon fades as you come within these distances of the spot

function tex(w, hh, draw, repeat) {
  const c = document.createElement('canvas');
  c.width = w; c.height = hh;
  draw(c.getContext('2d'), w, hh);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  if (repeat) { t.wrapS = THREE.ClampToEdgeWrapping; t.wrapT = THREE.RepeatWrapping; }
  return t;
}

// a soft beam: a bright core with soft edges, brightest at the foot and fading up into the sky
function beamTex() {
  return tex(64, 256, (g, w, hh) => {
    const x = g.createLinearGradient(0, 0, w, 0);
    x.addColorStop(0, 'rgba(255,140,58,0)'); x.addColorStop(0.28, 'rgba(255,150,70,0.35)'); x.addColorStop(0.44, 'rgba(255,200,120,0.85)');
    x.addColorStop(0.5, 'rgba(255,236,196,1)'); x.addColorStop(0.56, 'rgba(255,200,120,0.85)'); x.addColorStop(0.72, 'rgba(255,150,70,0.35)');
    x.addColorStop(1, 'rgba(255,140,58,0)');
    g.fillStyle = x; g.fillRect(0, 0, w, hh);
    g.globalCompositeOperation = 'destination-in';
    const y = g.createLinearGradient(0, 0, 0, hh);
    y.addColorStop(0, 'rgba(0,0,0,0)'); y.addColorStop(0.55, 'rgba(0,0,0,0.3)'); y.addColorStop(0.9, 'rgba(0,0,0,0.85)'); y.addColorStop(1, 'rgba(0,0,0,1)');
    g.fillStyle = y; g.fillRect(0, 0, w, hh);
  });
}

// embers drifting up the beam (tiles vertically; scrolled every frame)
function sparkTex() {
  return tex(32, 128, (g, w, hh) => {
    let s = 7;
    const r = () => ((s = (s * 16807) % 2147483647) / 2147483647);
    for (let i = 0; i < 26; i++) {
      const x = w * (0.3 + r() * 0.4), y = r() * hh, len = 3 + r() * 7, a = 0.35 + r() * 0.6;
      const gr = g.createLinearGradient(0, y, 0, y + len);
      gr.addColorStop(0, `rgba(255,226,168,${a})`); gr.addColorStop(1, 'rgba(255,140,58,0)');
      g.fillStyle = gr; g.fillRect(x, y, 1.6, len);
    }
  }, true);
}

// a brass compass ring for the ground: an outer and an inner band, eight ticks, an ember glow inside
function ringTex() {
  return tex(256, 256, (g, w) => {
    const c = w / 2;
    const glow = g.createRadialGradient(c, c, 10, c, c, 104);
    glow.addColorStop(0, 'rgba(255,140,58,0.34)'); glow.addColorStop(0.7, 'rgba(255,140,58,0.12)'); glow.addColorStop(1, 'rgba(255,140,58,0)');
    g.fillStyle = glow; g.beginPath(); g.arc(c, c, 104, 0, Math.PI * 2); g.fill();
    const band = (r, lw, col) => { g.strokeStyle = 'rgba(20,14,6,0.85)'; g.lineWidth = lw + 4; g.beginPath(); g.arc(c, c, r, 0, Math.PI * 2); g.stroke();
      g.strokeStyle = col; g.lineWidth = lw; g.beginPath(); g.arc(c, c, r, 0, Math.PI * 2); g.stroke(); };
    band(112, 7, '#e0c07a');
    band(86, 3, '#b08d57');
    for (let i = 0; i < 8; i++) {
      const a = i * Math.PI / 4, long = i % 2 === 0, r0 = long ? 70 : 78, r1 = long ? 122 : 116;
      g.strokeStyle = 'rgba(20,14,6,0.85)'; g.lineWidth = long ? 9 : 6;
      g.beginPath(); g.moveTo(c + Math.cos(a) * r0, c + Math.sin(a) * r0); g.lineTo(c + Math.cos(a) * r1, c + Math.sin(a) * r1); g.stroke();
      g.strokeStyle = long ? '#ffb347' : '#e0c07a'; g.lineWidth = long ? 5 : 3;
      g.beginPath(); g.moveTo(c + Math.cos(a) * r0, c + Math.sin(a) * r0); g.lineTo(c + Math.cos(a) * r1, c + Math.sin(a) * r1); g.stroke();
    }
  });
}

// the floating mark: a brass compass-star, an ember heart, a soft halo
export function drawStar(g, cx, cy, R, glow = true) {
  if (glow) {
    const halo = g.createRadialGradient(cx, cy, R * 0.1, cx, cy, R * 1.2);
    halo.addColorStop(0, 'rgba(255,160,70,0.55)'); halo.addColorStop(0.5, 'rgba(255,140,58,0.2)'); halo.addColorStop(1, 'rgba(255,140,58,0)');
    g.fillStyle = halo; g.beginPath(); g.arc(cx, cy, R * 1.2, 0, Math.PI * 2); g.fill();
  }
  const pts = [];
  for (let i = 0; i < 16; i++) {
    const a = -Math.PI / 2 + i * Math.PI / 8;
    const r = i % 4 === 0 ? R : i % 2 === 0 ? R * 0.52 : R * 0.2;
    pts.push([cx + Math.cos(a) * r, cy + Math.sin(a) * r]);
  }
  const fill = g.createLinearGradient(cx, cy - R, cx, cy + R);
  fill.addColorStop(0, '#fbe6b4'); fill.addColorStop(0.5, '#e0c07a'); fill.addColorStop(1, '#9a7442');
  g.beginPath(); pts.forEach((p, i) => (i ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1]))); g.closePath();
  g.lineJoin = 'round'; g.lineWidth = Math.max(2, R * 0.09); g.strokeStyle = '#2a1d0c'; g.stroke();
  g.fillStyle = fill; g.fill();
  const core = g.createRadialGradient(cx, cy, 0, cx, cy, R * 0.24);
  core.addColorStop(0, '#fff2d6'); core.addColorStop(0.45, '#ffb347'); core.addColorStop(1, '#c4561e');
  g.fillStyle = core; g.beginPath(); g.arc(cx, cy, R * 0.22, 0, Math.PI * 2); g.fill();
  g.lineWidth = Math.max(1, R * 0.05); g.strokeStyle = '#2a1d0c'; g.stroke();
}

function starTex() { return tex(128, 128, (g, w) => drawStar(g, w / 2, w / 2, 52)); }

const smoothstep = (a, b, x) => { const t = clamp((x - a) / (b - a)); return t * t * (3 - 2 * t); };

export class MarkerBeacon {
  constructor(game) {
    this.game = game;
    this.t = 0;
    this.baseY = null;
    this.view = null;             // the last frame's numbers (tests and screenshots read them)
  }

  _build() {
    const g = this.game;
    const add = (o) => { this.grp.add(o); return o; };
    this.grp = new THREE.Group();
    this.grp.name = 'map-marker-beacon';
    this.texs = [beamTex(), sparkTex(), ringTex(), starTex()];
    const quad = new THREE.PlaneGeometry(1, 1);
    quad.translate(0, 0.5, 0);                            // (the foot of the beam stands on the ground)
    this.geos = [quad];
    const mat = (map, extra) => new THREE.MeshBasicMaterial(Object.assign({ map, transparent: true, depthWrite: false, fog: false,
      toneMapped: false, blending: THREE.AdditiveBlending, side: THREE.DoubleSide }, extra || {}));
    // the column: an amber haze that reads against a bright sky, a glowing core that shines at night, embers rising
    this.beam = add(new THREE.Mesh(quad, mat(this.texs[0], { color: 0xff9a3c, blending: THREE.NormalBlending })));
    this.core = add(new THREE.Mesh(quad, mat(this.texs[0], { color: 0xffd9a8 })));
    this.sparks = add(new THREE.Mesh(quad, mat(this.texs[1], { color: 0xffd08a })));
    this.beam.renderOrder = 990; this.core.renderOrder = 991; this.sparks.renderOrder = 992;
    const flat = new THREE.PlaneGeometry(1, 1);
    flat.rotateX(-Math.PI / 2);
    this.geos.push(flat);
    this.ring = add(new THREE.Mesh(flat, mat(this.texs[2], { blending: THREE.NormalBlending, polygonOffset: true, polygonOffsetFactor: -2 })));
    this.ring.renderOrder = 989;
    this.star = add(new THREE.Sprite(new THREE.SpriteMaterial({ map: this.texs[3], transparent: true, depthTest: false, depthWrite: false,
      fog: false, toneMapped: false })));
    this.star.renderOrder = 1000;
    g.scene.add(this.grp);
    // (on a small dark plate edged in brass, like the game's own panels: readable over sky, stone or grass)
    this.label = h('div', { class: 'mk-label', style: { position: 'fixed', pointerEvents: 'none', transform: 'translate(-50%, 0)', textAlign: 'center',
      whiteSpace: 'nowrap', zIndex: 5, textShadow: '0 1px 2px #000', display: 'none', padding: '1px 7px 2px',
      background: 'rgba(12,14,15,0.62)', border: '1px solid rgba(176,141,87,0.55)', borderRadius: '2px' } },
    this.labelKind = h('div', { style: { font: '600 9px/1.1 Consolas, monospace', letterSpacing: '3px', color: '#b08d57' } }, 'MARKER'),
    this.labelDist = h('div', { style: { font: '14px/1.2 Georgia, serif', color: '#ffe2a8' } }, ''));
    document.body.appendChild(this.label);
  }

  // the top of the ground at (x, z) where the land is loaded - not the trees' crowns - else null
  _groundY(x, z) {
    const w = this.game.world;
    const xi = Math.floor(x), zi = Math.floor(z);
    if (!w.loadedAt(xi, zi)) return null;
    for (let y = w.rainHeight(xi, zi) - 1; y > 0; y--) {
      const id = w.get(xi, y, zi);
      if (id <= 0) continue;
      if (T.liquid[id]) return y + 1;
      if (T.solid[id] && !T.leaves[id] && !(T.name[id] || '').startsWith('log')) return y + 1;
    }
    return null;
  }

  update(dt) {
    const g = this.game, mk = g.marker;
    const on = !!(mk && g.player && g.player.ready && !g.admin.active);
    if (!this.grp) {
      if (!on) { this._compass(null); return; }
      this._build();
    }
    this.grp.visible = on;
    if (!on) { this.label.style.display = 'none'; this._compass(null); this.view = null; return; }
    this.t += dt;
    const cam = g.camera;
    const gy = this._groundY(mk.x, mk.z);
    const want = gy !== null ? gy : (mk.y !== null && mk.y !== undefined ? mk.y : 64);
    this.baseY = this.baseY === null || Math.abs(this.baseY - want) > 24 || this._mk !== mk ? want : lerp(this.baseY, want, 1 - Math.exp(-dt * 5));
    this._mk = mk;
    const pp = g.player.pos;
    const dMe = Math.hypot(mk.x - pp[0], mk.z - pp[2]);                 // metres to the spot (a block is a metre)
    const at = smoothstep(AT[0], AT[1], dMe);                             // 0 standing on it, 1 a little way off
    const pulse = 0.5 + 0.5 * Math.sin(this.t * 2.2);
    // where it is drawn: at the spot - or, beyond FAR, that far along the line of sight and shrunk to match
    const foot = new THREE.Vector3(mk.x, this.baseY, mk.z);
    const v = foot.clone().sub(cam.position);
    const dist = Math.max(0.01, v.length());
    const k = dist > FAR ? FAR / dist : 1;
    const draw = cam.position.clone().add(v.multiplyScalar(k));
    this.grp.position.copy(draw);
    // the beam: a soft column facing the camera, sparks drifting up it - from afar never thinner than a few pixels on
    // screen nor shorter than a good part of it, and stronger, so the pillar still stands out against a bright sky
    const fov = (cam.fov || 75) * Math.PI / 180;
    const vd = dist * k;
    const pxW = 2 * vd * Math.tan(fov / 2) / Math.max(200, window.innerHeight);     // (a pixel on screen, in blocks, there)
    const far = smoothstep(120, 600, dist);
    const bw = Math.max(clamp(dist * 0.011, 1.1, 16) * k, 9 * pxW);
    const bh = Math.min(760, Math.max((70 + Math.min(260, dist * 0.25)) * k, 300 * pxW));   // (its top inside the far plane)
    const face = Math.atan2(cam.position.x - draw.x, cam.position.z - draw.z);
    for (const m of [this.beam, this.core, this.sparks]) { m.rotation.y = face; }
    this.beam.scale.set(bw, bh, 1);
    this.core.scale.set(bw * 0.3, bh * 0.92, 1);
    this.sparks.scale.set(bw * 0.55, bh * 0.6, 1);
    this.texs[1].offset.y -= dt * 0.35;
    this.texs[1].repeat.set(1, Math.max(1, bh / k / 18));
    this.beam.material.opacity = (0.42 + 0.12 * pulse + 0.22 * far) * (0.22 + 0.78 * at);
    this.core.material.opacity = (0.55 + 0.25 * pulse) * (0.22 + 0.78 * at);
    this.sparks.material.opacity = 0.75 * (0.3 + 0.7 * at);
    // the ring on the ground: turning slowly, breathing with the pulse; only near enough to make out
    const near = 1 - smoothstep(RING_FADE[0], RING_FADE[1], dist);
    this.ring.visible = near > 0.01;
    this.ring.position.set(0, 0.04, 0);
    this.ring.rotation.y += dt * 0.35;
    const rs = 3.2 + pulse * 0.25;
    this.ring.scale.set(rs, 1, rs);
    this.ring.material.opacity = near * (0.72 + 0.2 * pulse);
    // the star: a steady size on screen - larger near, smaller far, within limits - floating above the spot
    const px = clamp(64 - 9.5 * Math.log10(Math.max(1, dist)), 34, 60) * (1 + 0.06 * pulse);
    const size = px * pxW;
    const lift = (2.4 + Math.min(18, dist * 0.03)) * k;
    this.star.position.set(0, lift + size * 0.5, 0);
    this.star.scale.set(size, size, 1);
    this.star.material.opacity = 0.14 + 0.86 * at;
    // the distance under it
    const top = new THREE.Vector3(draw.x, draw.y + lift, draw.z).project(cam);
    const shown = top.z < 1 && Math.abs(top.x) < 1.1 && Math.abs(top.y) < 1.1 && at > 0.05 && !g.ui.isOpen();
    this.label.style.display = shown ? '' : 'none';
    if (shown) {
      this.label.style.left = ((top.x + 1) / 2 * window.innerWidth) + 'px';
      this.label.style.top = ((1 - top.y) / 2 * window.innerHeight + 4) + 'px';
      this.label.style.opacity = String(at);
      const txt = dMe < 1000 ? Math.round(dMe) + ' m' : (dMe / 1000).toFixed(dMe < 10000 ? 2 : 1) + ' km';
      if (this.labelDist.textContent !== txt) this.labelDist.textContent = txt;
    }
    this._compass(mk, at);
    this.view = { dist: Math.round(dist * 10) / 10, dMe: Math.round(dMe * 10) / 10, px: Math.round(px * 10) / 10, size, k, baseY: this.baseY,
      ground: gy !== null, at, label: shown ? this.labelDist.textContent : null,
      screen: [Math.round((top.x + 1) / 2 * window.innerWidth), Math.round((1 - top.y) / 2 * window.innerHeight)] };
  }

  // the marker on the compass strip: a brass diamond where it lies - at the strip's end, pointing, when behind you
  _compass(mk, at = 1) {
    const ui = this.game.ui;
    if (!ui || !ui.compass) return;
    if (!mk) { if (this.cEl) this.cEl.style.display = 'none'; return; }
    if (!this.cEl) {
      this.cEl = h('span', { class: 'mk-compass', style: { position: 'absolute', top: '0px', transform: 'translateX(-50%)', font: '13px/18px Georgia, serif',
        color: '#ffb347', textShadow: '0 0 5px #ff8c3a, 0 1px 1px #000', pointerEvents: 'none', zIndex: 2 } }, '◆');
      ui.compass.appendChild(this.cEl);
    }
    const p = this.game.player;
    const bearing = Math.atan2(mk.x - p.pos[0], -(mk.z - p.pos[2])) * 180 / Math.PI;     // clockwise from north
    let hd = (-p.yaw * 180 / Math.PI) % 360;
    if (hd < 0) hd += 360;
    const off = ((bearing - hd) % 360 + 540) % 360 - 180;
    const w = ui.compass.clientWidth || 260;
    let x = w / 2 + off * 2, glyph = '◆';
    if (x < 8) { x = 8; glyph = '◂'; } else if (x > w - 8) { x = w - 8; glyph = '▸'; }
    this.cEl.style.display = '';
    this.cEl.style.left = x + 'px';
    this.cEl.style.opacity = String(0.35 + 0.65 * at);
    if (this.cEl.textContent !== glyph) this.cEl.textContent = glyph;
    this.compassAt = { x, glyph, off: Math.round(off) };
  }

  dispose() {
    if (this.grp) {
      this.game.scene.remove(this.grp);
      for (const o of [this.beam, this.core, this.sparks, this.ring, this.star]) if (o && o.material) o.material.dispose();
      for (const gm of this.geos || []) gm.dispose();
      for (const t of this.texs || []) t.dispose();
      this.grp = null;
    }
    if (this.label) { this.label.remove(); this.label = null; }
    if (this.cEl) { this.cEl.remove(); this.cEl = null; }
  }
}
