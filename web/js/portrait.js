// Portraits: one animated person drawn into a 2D canvas (inventory paper doll, conversation portrait, the favourite NPC
// on the main menu, the faces in the creative canister, your own live portrait in the HUD: selfview.js). All portraits
// share ONE small WebGL renderer and copy its frame into their own canvas, so opening windows never creates new WebGL
// contexts (browsers drop the oldest context - the game itself - when there are too many). The shared canvas only ever
// grows to the largest portrait asked for: each portrait renders into its corner of it (a viewport) and copies that
// corner out, so portraits of different sizes on the screen at once never make it reallocate every frame.
//
// A portrait is lit as in a studio - the same at noon and at midnight, in a cave and in the sun - whatever the world's
// light is just then (PERSON_LIGHT is the world's, shared by every person's material: it is set for the portrait while
// it renders and put back at once).
//
// Options: fov, mode ('full' | 'bust' | 'top'), and for a live portrait (selfview.js): fps (at most this many frames a
// second), active() (false: nothing is drawn - hidden, folded away), screen (the canvas's pixels follow its size on the
// screen, the HUD's scale included), track (bust: the camera follows the head - sitting, a child, someone tall all
// framed alike, the posture followed gently so the idle sway still shows), turn (the body turned this far from facing
// the viewer - a three-quarter view - the head still turning to look out), before(dt) (called every frame drawn, before
// the figure moves: a live portrait sets its state there). state.glance [x, y] (-1..1) turns the eyes and head that
// way from the viewer (unless the mouse is over the portrait: then they follow the mouse).
import * as THREE from 'three';
import { HumanModel } from './models.js';
import { PERSON_LIGHT } from './person.js';
import { lerp } from './util.js';

const STUDIO = { dir: new THREE.Vector3(-0.42, 0.78, 0.46).normalize(), sun: new THREE.Color(1.0, 0.95, 0.88), amb: new THREE.Color(0.82, 0.86, 0.96), direct: 0.72 };
const SAVED = { dir: new THREE.Vector3(), sun: new THREE.Color(), amb: new THREE.Color(), direct: 0 };

let shared = null;
function sharedRenderer(w, h) {
  if (!shared) {
    const canvas = document.createElement('canvas');
    const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, preserveDrawingBuffer: false });
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.setClearColor(0x000000, 0);
    renderer.setPixelRatio(1);
    shared = { canvas, renderer, W: 0, H: 0 };
  }
  if (w > shared.W || h > shared.H) {
    shared.W = Math.max(shared.W, w);
    shared.H = Math.max(shared.H, h);
    shared.renderer.setSize(shared.W, shared.H, false);
  }
  return shared;
}

// the world's light swapped for the studio's while a portrait renders (and back)
function studioOn() {
  const L = PERSON_LIGHT;
  SAVED.dir.copy(L.uSunDir.value); SAVED.sun.copy(L.uSunColor.value); SAVED.amb.copy(L.uAmbColor.value); SAVED.direct = L.uDirect.value;
  L.uSunDir.value.copy(STUDIO.dir); L.uSunColor.value.copy(STUDIO.sun); L.uAmbColor.value.copy(STUDIO.amb); L.uDirect.value = STUDIO.direct;
}
function studioOff() {
  const L = PERSON_LIGHT;
  L.uSunDir.value.copy(SAVED.dir); L.uSunColor.value.copy(SAVED.sun); L.uAmbColor.value.copy(SAVED.amb); L.uDirect.value = SAVED.direct;
}

export class Portrait {
  constructor(canvas, opts = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.opts = opts;
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(opts.fov || 28, 1, 0.05, 50);
    this.scene.add(new THREE.AmbientLight(0xffffff, 0.75));
    const key = new THREE.DirectionalLight(0xfff0dd, 1.0); key.position.set(-1.5, 2.5, -2.5);
    const rim = new THREE.DirectionalLight(0x88aaff, 0.5); rim.position.set(2, 1.5, 2);
    const front = new THREE.DirectionalLight(0xffffff, 0.45); front.position.set(0.5, 1.2, 3);
    this.scene.add(key, rim, front);
    this.model = null;
    this.state = { anim: 'idle', expr: ['content', 0.4], look: null, speed: 0, yaw: Math.PI };
    this.mode = opts.mode || 'full';
    this.spin = 0;
    this.mouse = null;
    this.alive = true;
    this.last = performance.now();
    this.drawn = 0;                        // frames drawn (a live portrait's tests count them)
    this._origin = new THREE.Vector3();
    this._v = new THREE.Vector3();
    this._frame = null;                    // the camera's smoothed aim: [x, y] (track)
    canvas.addEventListener('mousemove', (e) => {
      const r = canvas.getBoundingClientRect();
      this.mouse = [(e.clientX - r.left) / r.width * 2 - 1, -((e.clientY - r.top) / r.height * 2 - 1)];
    });
    canvas.addEventListener('mouseleave', () => { this.mouse = null; });
    this._loop = this._loop.bind(this);
    requestAnimationFrame(this._loop);
  }

  setApp(app) {
    if (this.model) this.model.dispose();
    this.model = app ? new HumanModel(app) : null;
    if (this.model) { this.model.setLight(1, 0); this.scene.add(this.model.group); }
    this._frame = null;
  }

  setState(s) { Object.assign(this.state, s); }

  // where the camera stands and what it aims at (the model's own size and posture: track)
  _aim(dt) {
    const H = this.model.dims.H;
    const bust = this.mode === 'bust';
    if (this.mode === 'top') { this.camera.position.set(0, H * 1.9, H * 0.9); this.camera.lookAt(0, 0.15, 0); return { ty: 0.15, dist: H * 0.9, x: 0 }; }
    if (bust && this.opts.track) {
      // the middle of the head now (the body may sit, hunch, sway): the frame follows the posture slowly, so the
      // breathing and the small movements of the head still show in it
      this.model.group.updateMatrixWorld(true);
      const hv = this.model.j.head.localToWorld(this._v.set(0, 4, 0));
      const hs = this.model.dims.s * 8;                      // the head's height (metres): a child's is larger for its size
      const want = [hv.x * 0.6, hv.y - hs * 0.42];
      const f = this._frame || (this._frame = want.slice());
      const k = 1 - Math.exp(-dt * 2.2);
      f[0] = lerp(f[0], want[0], k); f[1] = lerp(f[1], want[1], k);
      const view = hs * 2.55;                                // head, neck and the shoulders in the frame
      const dist = view / 2 / Math.tan((this.camera.fov * Math.PI) / 360);
      this.camera.position.set(f[0], f[1] + hs * 0.12, dist);
      this.camera.lookAt(f[0], f[1], 0);
      // (the figure aims its eyes from a standing height: seated or stooped, where they look is moved to match)
      return { ty: f[1], dist, x: f[0], eyeFix: H * 0.9 - hv.y };
    }
    const ty = bust ? H * 0.85 : H * 0.53;
    const dist = bust ? H * 1.6 : H * 2.55;
    this.camera.position.set(0, ty + (bust ? 0.02 : 0.05), dist);
    this.camera.lookAt(0, ty, 0);
    return { ty, dist, x: 0 };
  }

  _loop(t) {
    if (!this.alive) return;
    requestAnimationFrame(this._loop);
    if (!this.canvas.isConnected) { this.last = t; return; }
    if (this.opts.active && !this.opts.active()) { this.last = t; return; }       // (hidden: nothing drawn, no time spent)
    if (this.opts.fps && t - this.last < 1000 / this.opts.fps - 4) return;
    const dt = Math.min(0.1, (t - this.last) / 1000);
    this.last = t;
    const pr = Math.min(2, window.devicePixelRatio || 1);
    let cw = this.canvas.clientWidth, ch = this.canvas.clientHeight;
    if (!cw || !ch) return;
    if (this.opts.screen) {                                  // (its size on the screen: a scaled HUD stays sharp)
      const r = this.canvas.getBoundingClientRect();
      cw = r.width; ch = r.height;
      if (cw < 1 || ch < 1) return;
    }
    const w = Math.max(1, Math.round(cw * pr)), hgt = Math.max(1, Math.round(ch * pr));
    if (this.canvas.width !== w || this.canvas.height !== hgt) { this.canvas.width = w; this.canvas.height = hgt; }
    const { renderer, canvas, H: SH } = sharedRenderer(w, hgt);
    this.camera.aspect = w / hgt;
    if (this.opts.before) this.opts.before(dt);
    if (this.model) {
      const a = this._aim(dt);
      const turn = this.opts.turn || 0;
      this.model.group.rotation.y = Math.PI + this.spin + turn;     // facing the camera (+z), turned a little
      // the person looks at: a point the state names, else the mouse over the portrait, else the state's glance away
      // from you, else you
      let look;
      const sl = this.state.look, m = this.mouse || this.state.glance;
      if (Array.isArray(sl) && sl[0] !== 'yaw') look = sl;
      else if (m) look = [a.x + m[0] * a.dist * 0.45, a.ty + 0.05 + (a.eyeFix || 0) + m[1] * a.dist * 0.32, a.dist];
      else look = [a.x, a.ty + 0.05 + (a.eyeFix || 0), a.dist];
      this.model.update(dt, Object.assign({}, this.state, { yaw: Math.PI + this.spin + turn, look }), { worldPos: this._origin });
    }
    this.camera.updateProjectionMatrix();
    // its own corner of the shared canvas (the bottom left, as WebGL counts), copied out at once
    renderer.setViewport(0, 0, w, hgt);
    renderer.setScissor(0, 0, w, hgt);
    renderer.setScissorTest(true);
    studioOn();
    try { renderer.render(this.scene, this.camera); } finally { studioOff(); }
    renderer.setScissorTest(false);
    this.ctx.clearRect(0, 0, w, hgt);
    this.ctx.drawImage(canvas, 0, SH - hgt, w, hgt, 0, 0, w, hgt);
    this.drawn++;
  }

  dispose() {
    this.alive = false;
    if (this.model) this.model.dispose();
    this.model = null;
  }
}

