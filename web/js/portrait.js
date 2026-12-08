// Portraits: a second small renderer that draws one animated person (inventory paper doll,
// conversation portrait, the favourite NPC on the main menu).
import * as THREE from 'three';
import { HumanModel } from './models.js';

export class Portrait {
  constructor(canvas, opts = {}) {
    this.canvas = canvas;
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, preserveDrawingBuffer: false });
    this.renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(opts.fov || 28, 1, 0.05, 50);
    this.scene.add(new THREE.AmbientLight(0xffffff, 0.75));
    const key = new THREE.DirectionalLight(0xfff0dd, 1.0); key.position.set(-1.5, 2.5, -2.5);
    const rim = new THREE.DirectionalLight(0x88aaff, 0.5); rim.position.set(2, 1.5, 2);
    this.scene.add(key, rim);
    this.model = null;
    this.state = { anim: 'idle', expr: ['content', 0.4], look: null, speed: 0, yaw: Math.PI };
    this.mode = opts.mode || 'full';     // 'full' body or 'bust'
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
    if (this.model) {
      this.model.group.rotation.y = Math.PI;      // face the camera (+z)
      this.scene.add(this.model.group);
    }
  }

  setState(s) { Object.assign(this.state, s); }

  _loop(t) {
    if (!this.alive) return;
    requestAnimationFrame(this._loop);
    if (!this.canvas.isConnected) return;
    const dt = Math.min(0.1, (t - this.last) / 1000);
    this.last = t;
    const w = this.canvas.clientWidth, hgt = this.canvas.clientHeight;
    if (!w || !hgt) return;
    if (this.canvas.width !== Math.floor(w * this.renderer.getPixelRatio())) { this.renderer.setSize(w, hgt, false); }
    this.camera.aspect = w / hgt;
    if (this.model) {
      const H = this.model.dims.H;
      const bust = this.mode === 'bust';
      const ty = bust ? H * 0.86 : H * 0.52;
      const dist = bust ? H * 0.95 : H * 2.55;
      this.camera.position.set(0, ty + (bust ? 0.02 : 0.05), dist);
      this.camera.lookAt(0, ty, 0);
      this.model.group.rotation.y = Math.PI + this.spin;
      // the person looks at the mouse (or the viewer)
      const look = this.mouse ? [this.mouse[0] * 1.2, ty + this.mouse[1] * 0.8, dist] : [0, ty + 0.05, dist];
      this.model.update(dt, Object.assign({ yaw: Math.PI + this.spin, look }, this.state), { worldPos: new THREE.Vector3(0, 0, 0) });
    }
    this.camera.updateProjectionMatrix();
    this.renderer.render(this.scene, this.camera);
  }

  dispose() {
    this.alive = false;
    if (this.model) this.model.dispose();
    this.renderer.dispose();
  }
}
