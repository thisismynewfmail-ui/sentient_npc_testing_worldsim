// Sun shadows (Settings > Graphics "Sun shadows", off by default): the opaque and cut-out chunk meshes are drawn into
// a depth map from the sun over a square round the player, a few times a second (and when the player has moved or
// the sun has turned), and the world shader dims the direct sunlight on fragments behind something in that map
// (world.js sunShadow: a 3 x 3 filter, faded out toward the map's edge).  Leaves cast dappled shadows through the
// holes in their texture.  The light camera moves in whole texels so the shadows don't shimmer.
import * as THREE from 'three';

const SIZE = 2048;
const EXTENT = 88;          // half the width of the square in blocks

const VERT = /* glsl */`
in vec2 aUv;
in float aLayer;
out vec3 vUv;
void main() {
  vUv = vec3(aUv / 16.0, aLayer);
  gl_Position = projectionMatrix * viewMatrix * modelMatrix * vec4(position, 1.0);
}`;
const FRAG = /* glsl */`
precision highp float;
precision highp sampler2DArray;
uniform sampler2DArray uAtlas;
in vec3 vUv;
out vec4 fragColor;
void main() {
  if (texture(uAtlas, vUv).a < 0.5) discard;
  fragColor = vec4(1.0);
}`;

export class SunShadows {
  constructor(game) {
    this.game = game;
    const depth = new THREE.DepthTexture(SIZE, SIZE);
    depth.type = THREE.UnsignedIntType;
    depth.minFilter = depth.magFilter = THREE.NearestFilter;
    this.rt = new THREE.WebGLRenderTarget(SIZE, SIZE, { depthBuffer: true, depthTexture: depth, type: THREE.UnsignedByteType });
    this.cam = new THREE.OrthographicCamera(-EXTENT, EXTENT, EXTENT, -EXTENT, 1, 700);
    this.mat = new THREE.ShaderMaterial({ glslVersion: THREE.GLSL3, vertexShader: VERT, fragmentShader: FRAG, side: THREE.DoubleSide,
      uniforms: { uAtlas: game.world.materials.shared.uAtlas } });
    this.scene = new THREE.Scene();
    this.scene.matrixWorldAutoUpdate = false;
    this.proxies = new Map();          // chunk mesh -> its stand-in drawn with the depth material
    this.t = 0;
    this.last = new THREE.Vector3(1e9, 0, 0);
    this.lastSun = new THREE.Vector3();
    this.mtx = new THREE.Matrix4();
    this.bias = new THREE.Matrix4().set(0.5, 0, 0, 0.5, 0, 0.5, 0, 0.5, 0, 0, 0.5, 0.5, 0, 0, 0, 1);
    this._v = new THREE.Vector3();
    this._q = new THREE.Vector3();
    this.on = false;
  }

  _sync() {
    const seen = new Set();
    for (const m of this.game.world.group.children) {
      if (m.material === this.game.world.materials.blend) continue;      // water and glass cast no shadow
      seen.add(m);
      let p = this.proxies.get(m);
      if (!p) {
        p = new THREE.Mesh(m.geometry, this.mat);
        p.matrixAutoUpdate = false;
        p.frustumCulled = false;
        this.proxies.set(m, p);
        this.scene.add(p);
      }
      if (p.geometry !== m.geometry) p.geometry = m.geometry;
      p.matrix.copy(m.matrix);
      p.matrixWorld.copy(m.matrixWorld);
    }
    for (const [m, p] of this.proxies) if (!seen.has(m)) { this.scene.remove(p); this.proxies.delete(m); }
  }

  // sunDir: toward the sun; at: the player's position.  Returns whether shadows are being drawn.
  update(dt, sunDir, at) {
    const sh = this.game.world.materials.shared;
    const gs = (this.game.settings && this.game.settings.graphics) || {};
    const want = gs.sun_shadows === true && sunDir.y > 0.06;
    if (!want) {
      sh.uShadowOn.value = 0;
      if (this.on) { this.on = false; for (const p of this.proxies.values()) this.scene.remove(p); this.proxies.clear(); }
      return false;
    }
    this.on = true;
    this.t -= dt;
    const moved = this._v.copy(at).sub(this.last).lengthSq() > 64 || sunDir.angleTo(this.lastSun) > 0.01;
    if (this.t > 0 && !moved) return true;
    this.t = 0.3;
    this.last.copy(at);
    this.lastSun.copy(sunDir);
    this._sync();
    // the light camera looks along the sun at the player, moved in whole texels so the shadows stay put
    const cam = this.cam;
    cam.position.copy(at).addScaledVector(sunDir, 320);
    cam.up.set(0, 1, 0);
    if (Math.abs(sunDir.y) > 0.99) cam.up.set(0, 0, 1);
    cam.lookAt(at);
    cam.updateMatrixWorld();
    const texel = (EXTENT * 2) / SIZE;
    const q = this._q.copy(at).applyMatrix4(cam.matrixWorldInverse);
    const sx = q.x - Math.round(q.x / texel) * texel, sy = q.y - Math.round(q.y / texel) * texel;
    cam.left = -EXTENT + sx; cam.right = EXTENT + sx; cam.top = EXTENT + sy; cam.bottom = -EXTENT + sy;
    cam.updateProjectionMatrix();
    const r = this.game.renderer;
    const prev = r.getRenderTarget();
    r.setRenderTarget(this.rt);
    // only the depth is read back, so the renderer's clear colour (the main view's) is left as it is
    r.clear(true, true, false);
    r.render(this.scene, cam);
    r.setRenderTarget(prev);
    this.mtx.copy(this.bias).multiply(cam.projectionMatrix).multiply(cam.matrixWorldInverse);
    sh.uShadowMat.value.copy(this.mtx);
    sh.uShadowMap.value = this.rt.depthTexture;
    sh.uShadowOn.value = 1;
    return true;
  }
}
