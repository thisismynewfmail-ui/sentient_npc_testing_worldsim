// Portraits: one animated person drawn into a 2D canvas (inventory paper doll, conversation
// portrait, the favourite NPC on the main menu). All portraits share ONE small WebGL renderer
// and copy its frame into their own canvas, so opening windows never creates new WebGL
// contexts (browsers drop the oldest context - the game itself - when there are too many).
import * as THREE from 'three';
import { HumanModel } from './models.js';

let shared = null;
function sharedRenderer() {
  if (shared) return shared;
  const canvas = document.createElement('canvas');
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, preserveDrawingBuffer: false });
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.setClearColor(0x000000, 0);
  shared = { canvas, renderer };
  return shared;
}

export class Portrait {
  constructor(canvas, opts = {}) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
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
    if (this.model) this.scene.add(this.model.group);
  }

  setState(s) { Object.assign(this.state, s); }

  _loop(t) {
    if (!this.alive) return;
    requestAnimationFrame(this._loop);
    if (!this.canvas.isConnected) return;
    const dt = Math.min(0.1, (t - this.last) / 1000);
    this.last = t;
    const pr = Math.min(2, window.devicePixelRatio || 1);
    const w = Math.max(1, Math.floor(this.canvas.clientWidth * pr)), hgt = Math.max(1, Math.floor(this.canvas.clientHeight * pr));
    if (!this.canvas.clientWidth || !this.canvas.clientHeight) return;
    if (this.canvas.width !== w || this.canvas.height !== hgt) { this.canvas.width = w; this.canvas.height = hgt; }
    const { renderer, canvas } = sharedRenderer();
    if (canvas.width !== w || canvas.height !== hgt) renderer.setSize(w, hgt, false);
    this.camera.aspect = w / hgt;
    if (this.model) {
      const H = this.model.dims.H;
      const bust = this.mode === 'bust';
      const ty = bust ? H * 0.85 : H * 0.53;
      const dist = bust ? H * 1.6 : H * 2.55;
      if (this.mode === 'top') { this.camera.position.set(0, H * 1.9, H * 0.9); this.camera.lookAt(0, 0.15, 0); }      // looking down at someone lying
      else { this.camera.position.set(0, ty + (bust ? 0.02 : 0.05), dist); this.camera.lookAt(0, ty, 0); }
      this.model.group.rotation.y = Math.PI + this.spin;     // face the camera (+z)
      // the person looks at the mouse (or at the viewer)
      const look = this.mouse ? [this.mouse[0] * 1.2, ty + this.mouse[1] * 0.8, dist] : [0, ty + 0.05, dist];
      this.model.update(dt, Object.assign({ yaw: Math.PI + this.spin, look }, this.state), { worldPos: new THREE.Vector3(0, 0, 0) });
    }
    this.camera.updateProjectionMatrix();
    renderer.render(this.scene, this.camera);
    this.ctx.clearRect(0, 0, w, hgt);
    this.ctx.drawImage(canvas, 0, 0);
  }

  dispose() {
    this.alive = false;
    if (this.model) this.model.dispose();
    this.model = null;
  }
}
