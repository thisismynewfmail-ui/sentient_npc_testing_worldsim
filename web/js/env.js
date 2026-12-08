// Environment: sky dome, sun, moon, stars, blocky clouds, rain and snow, lightning, fog and
// the uniforms that make the voxel world follow time of day, season and weather.
import { PERSON_LIGHT } from './person.js';
import * as THREE from 'three';
import { clamp, lerp, rng } from './util.js';

const SEASON_GRASS = { spring: [0.92, 1.08, 0.82], summer: [0.98, 1.0, 0.86], autumn: [1.25, 0.95, 0.58], winter: [0.9, 0.88, 0.8] };
const SEASON_LEAF = { spring: [0.95, 1.1, 0.9], summer: [0.92, 1.0, 0.88], autumn: [1.55, 0.92, 0.42], winter: [0.82, 0.8, 0.74] };

export class Environment {
  constructor(game) {
    this.game = game;
    this.clock = null;
    this.weather = null;
    this.daylight = 1;
    this.target = { light: 1, cloud: 0.3, rain: 0, snow: 0, wind: 0.3, windDir: [1, 0], fog: 0, storm: 0, temp: 15 };
    this.cur = { cloud: 0.3, rain: 0, snow: 0, wind: 0.3, fog: 0, storm: 0, snowCover: 0, wet: 0 };
    this.cloudOffset = new THREE.Vector2(0, 0);
    this.flash = 0;
    this.time = 0;
    this.season = 'spring';
    this.seasonP = 0.5;
  }

  init(scene, camera) {
    this.scene = scene;
    this.camera = camera;
    // ---- sky dome
    const skyGeo = new THREE.SphereGeometry(900, 32, 16);
    this.skyMat = new THREE.ShaderMaterial({
      side: THREE.BackSide, depthWrite: false, fog: false,
      uniforms: { uTop: { value: new THREE.Color() }, uHorizon: { value: new THREE.Color() }, uBottom: { value: new THREE.Color() },
        uSunDir: { value: new THREE.Vector3() }, uSunGlow: { value: new THREE.Color() }, uFlash: { value: 0 } },
      vertexShader: `varying vec3 vDir; void main(){ vDir = normalize(position); vec4 p = projectionMatrix * modelViewMatrix * vec4(position,1.0); gl_Position = p.xyww; }`,
      fragmentShader: `uniform vec3 uTop, uHorizon, uBottom, uSunGlow; uniform vec3 uSunDir; uniform float uFlash; varying vec3 vDir;
        void main(){ float h = vDir.y; vec3 c = h > 0.0 ? mix(uHorizon, uTop, pow(clamp(h,0.0,1.0), 0.55)) : mix(uHorizon, uBottom, clamp(-h*3.0,0.0,1.0));
          float s = max(0.0, dot(vDir, uSunDir)); c += uSunGlow * (pow(s, 8.0) * 0.45 + pow(s, 64.0) * 0.6);
          c += vec3(0.6,0.65,0.8) * uFlash; gl_FragColor = vec4(c, 1.0); }`,
    });
    this.sky = new THREE.Mesh(skyGeo, this.skyMat);
    this.sky.renderOrder = -10;
    this.sky.frustumCulled = false;
    scene.add(this.sky);
    // ---- sun and moon (blocky squares, like everything else)
    const sunTex = this._discTex('#fff4c8', '#ffd27a', true), moonTex = this._discTex('#e8eef8', '#9aa6b8', false);
    this.sun = new THREE.Mesh(new THREE.PlaneGeometry(70, 70), new THREE.MeshBasicMaterial({ map: sunTex, transparent: true, depthWrite: false, fog: false, blending: THREE.AdditiveBlending }));
    this.moon = new THREE.Mesh(new THREE.PlaneGeometry(46, 46), new THREE.MeshBasicMaterial({ map: moonTex, transparent: true, depthWrite: false, fog: false }));
    for (const m of [this.sun, this.moon]) { m.renderOrder = -9; m.frustumCulled = false; scene.add(m); }
    // ---- stars
    const r = rng('stars');
    const pts = [];
    for (let i = 0; i < 1600; i++) {
      const u = r() * 2 - 1, th = r() * Math.PI * 2, s = Math.sqrt(1 - u * u);
      if (u < -0.05) continue;
      pts.push(s * Math.cos(th) * 850, u * 850, s * Math.sin(th) * 850);
    }
    const sg = new THREE.BufferGeometry();
    sg.setAttribute('position', new THREE.Float32BufferAttribute(pts, 3));
    this.starMat = new THREE.PointsMaterial({ color: 0xffffff, size: 1.6, sizeAttenuation: false, transparent: true, opacity: 0, depthWrite: false, fog: false });
    this.stars = new THREE.Points(sg, this.starMat);
    this.stars.renderOrder = -9;
    this.stars.frustumCulled = false;
    scene.add(this.stars);
    // ---- clouds: instanced blocks on a grid that drifts with the wind
    this.cloudCell = 12;
    this.cloudN = 56;
    const cg = new THREE.BoxGeometry(this.cloudCell, 4, this.cloudCell);
    this.cloudMat = new THREE.MeshLambertMaterial({ color: 0xffffff, transparent: true, opacity: 0.82, depthWrite: false, emissive: 0x222222 });
    this.clouds = new THREE.InstancedMesh(cg, this.cloudMat, this.cloudN * this.cloudN);
    this.clouds.frustumCulled = false;
    this.clouds.renderOrder = 5;
    scene.add(this.clouds);
    this.cloudHash = rng('clouds');
    this.cloudKey = '';
    // ---- lights used by entities (Lambert materials)
    this.ambient = new THREE.AmbientLight(0xffffff, 0.6);
    this.sunLight = new THREE.DirectionalLight(0xffffff, 0.8);
    this.hemi = new THREE.HemisphereLight(0xdde8ff, 0x6a5a48, 0.35);
    scene.add(this.ambient, this.sunLight, this.sunLight.target, this.hemi);
    // ---- precipitation
    this._initRain();
    // ---- lightning bolt
    this.boltMat = new THREE.LineBasicMaterial({ color: 0xe8f0ff, transparent: true, opacity: 0 });
    this.bolt = new THREE.Line(new THREE.BufferGeometry(), this.boltMat);
    this.bolt.frustumCulled = false;
    scene.add(this.bolt);
  }

  _discTex(c1, c2, glow) {
    const c = document.createElement('canvas');
    c.width = c.height = 64;
    const g = c.getContext('2d');
    if (glow) {
      const gr = g.createRadialGradient(32, 32, 4, 32, 32, 32);
      gr.addColorStop(0, 'rgba(255,250,220,1)'); gr.addColorStop(0.35, 'rgba(255,220,140,0.9)'); gr.addColorStop(1, 'rgba(255,200,100,0)');
      g.fillStyle = gr; g.fillRect(0, 0, 64, 64);
      g.fillStyle = c1; g.fillRect(20, 20, 24, 24);
    } else {
      g.fillStyle = c1; g.fillRect(16, 16, 32, 32);
      g.fillStyle = c2; g.fillRect(22, 22, 6, 6); g.fillRect(34, 30, 8, 8); g.fillRect(24, 38, 5, 5);
    }
    const t = new THREE.CanvasTexture(c);
    t.magFilter = THREE.NearestFilter;
    return t;
  }

  _initRain() {
    const N = 3200;
    this.rainN = N;
    const g = new THREE.BufferGeometry();
    const pos = new Float32Array(N * 2 * 3);
    g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    this.rainMat = new THREE.LineBasicMaterial({ color: 0xaac4e8, transparent: true, opacity: 0.5, depthWrite: false });
    this.rain = new THREE.LineSegments(g, this.rainMat);
    this.rain.frustumCulled = false;
    this.scene.add(this.rain);
    this.drops = new Float32Array(N * 4); // x, y, z, speed
    const sg = new THREE.BufferGeometry();
    const sp = new Float32Array(N * 3);
    sg.setAttribute('position', new THREE.BufferAttribute(sp, 3));
    const flake = document.createElement('canvas'); flake.width = flake.height = 8;
    const fg = flake.getContext('2d'); fg.fillStyle = '#fff'; fg.fillRect(2, 2, 4, 4); fg.fillStyle = 'rgba(255,255,255,0.5)'; fg.fillRect(1, 3, 6, 2); fg.fillRect(3, 1, 2, 6);
    this.snowMat = new THREE.PointsMaterial({ map: new THREE.CanvasTexture(flake), size: 0.16, transparent: true, depthWrite: false, opacity: 0.9 });
    this.snow = new THREE.Points(sg, this.snowMat);
    this.snow.frustumCulled = false;
    this.scene.add(this.snow);
    this.flakes = new Float32Array(N * 4);
    this.precipReady = false;
  }

  setClock(c) {
    this.clock = c;
    if (c.season) this.season = c.season;
    if (c.season_p !== undefined) this.seasonP = c.season_p;
    this.clockAt = performance.now();
  }

  setWeather(w) {
    this.weather = w;
    if (!w) return;
    const t = this.target;
    t.cloud = clamp(w.cloud ?? 0.3);
    const falling = w.kind && w.kind !== 'none';
    const p = falling ? clamp((w.precip ?? 0) * 1.2) : 0;
    t.rain = w.kind === 'rain' ? p : w.kind === 'sleet' ? p * 0.6 : 0;
    t.snow = w.kind === 'snow' ? p * (w.blizzard ? 1.4 : 1) : w.kind === 'sleet' ? p * 0.4 : 0;
    t.wind = clamp((w.speed ?? 3) / 14, 0, 1.5);
    const wv = Array.isArray(w.wind) ? w.wind : [1, 0];
    const len = Math.hypot(wv[0], wv[1]) || 1;
    t.windDir = [wv[0] / len, wv[1] / len];
    t.fog = clamp(w.fog ?? 0);
    t.storm = clamp(w.storm ?? 0);
    t.temp = w.temp ?? 12;
    t.blizzard = !!w.blizzard;
  }

  lightning(m) {
    this.flash = 1.0;
    const p = this.game.player ? this.game.player.pos : [0, 70, 0];
    const x = m && m.x !== undefined ? m.x : p[0] + (Math.random() - 0.5) * 200;
    const z = m && m.z !== undefined ? m.z : p[2] + (Math.random() - 0.5) * 200;
    const gy = Math.max(1, this.game.world.rainHeight(Math.floor(x), Math.floor(z)) || 60);
    const pts = [];
    let cx = x, cz = z;
    for (let y = 150; y > gy; y -= 6) { pts.push(new THREE.Vector3(cx, y, cz)); cx += (Math.random() - 0.5) * 6; cz += (Math.random() - 0.5) * 6; }
    pts.push(new THREE.Vector3(x, gy, z));
    this.bolt.geometry.dispose();
    this.bolt.geometry = new THREE.BufferGeometry().setFromPoints(pts);
    this.boltMat.opacity = 1;
    const dist = Math.hypot(x - p[0], z - p[2]);
    this.game.audio && this.game.audio.thunder(dist);
  }

  // ------------------------------------------------------------------ per frame
  update(dt, camPos) {
    this.time += dt;
    const c = this.cur, t = this.target;
    const k = 1 - Math.exp(-dt * 0.5);
    for (const key of ['cloud', 'rain', 'snow', 'wind', 'fog', 'storm']) c[key] = lerp(c[key], t[key], k);
    // snow settles while it falls and melts in warm air; surfaces get wet in rain and dry slowly
    const gameRate = this.clock ? (this.clock.paused ? 0 : Math.min(40, this.clock.scale || 1)) : 1;
    if (c.snow > 0.05) c.snowCover = clamp(c.snowCover + c.snow * 0.012 * dt * gameRate);
    else if (t.temp > 0.5) c.snowCover = clamp(c.snowCover - 0.0015 * dt * gameRate * Math.min(8, t.temp));
    if (this.season === 'winter' && t.temp < -2 && c.snowCover < 0.25) c.snowCover = clamp(c.snowCover + 0.002 * dt * gameRate);
    if (c.rain > 0.05) c.wet = clamp(c.wet + c.rain * 0.08 * dt);
    else c.wet = clamp(c.wet - 0.004 * dt * gameRate * (0.5 + this.daylight));
    // time of day, extrapolated between server updates
    let tod = 0.3, scale = 1, bright = false;
    if (this.clock) {
      scale = this.clock.paused ? 0 : (this.clock.scale || 1);
      tod = (this.clock.tod + (performance.now() - this.clockAt) / 1000 * scale / 1200) % 1;
      bright = this.clock.bright_night;
    }
    this.tod = tod;
    const ang = (tod - 0.25) * Math.PI * 2;
    const sunY = Math.sin(ang), sunX = Math.cos(ang);
    const sunDir = new THREE.Vector3(sunX, sunY, 0.25).normalize();
    let day = clamp((sunY + 0.12) / 0.4);
    if (bright) day = Math.max(day, 0.78);
    const overcast = c.cloud * 0.35 + c.storm * 0.35 + c.rain * 0.15;
    this.daylight = day * (1 - overcast);
    // colours
    const dusk = clamp(1 - Math.abs(sunY) / 0.25) * (sunY > -0.2 ? 1 : 0);
    const nightTop = new THREE.Color(0.02, 0.03, 0.08), dayTop = new THREE.Color(0.24, 0.47, 0.86);
    const nightHor = new THREE.Color(0.05, 0.06, 0.1), dayHor = new THREE.Color(0.64, 0.78, 0.92), duskHor = new THREE.Color(0.95, 0.52, 0.3);
    const grey = new THREE.Color(0.52, 0.55, 0.6);
    const top = nightTop.clone().lerp(dayTop, day).lerp(grey.clone().multiplyScalar(day * 0.8 + 0.05), overcast * 1.2);
    const hor = nightHor.clone().lerp(dayHor, day).lerp(duskHor, dusk * 0.7 * (1 - overcast)).lerp(grey.clone().multiplyScalar(day * 0.9 + 0.06), overcast);
    // fog colour follows the horizon
    const fogCol = hor.clone().lerp(new THREE.Color(0.75, 0.78, 0.82).multiplyScalar(day * 0.9 + 0.1), c.fog * 0.6);
    if (this.game.underwater) { fogCol.setRGB(0.05, 0.16, 0.3); }
    this.skyMat.uniforms.uTop.value.copy(top);
    this.skyMat.uniforms.uHorizon.value.copy(hor);
    this.skyMat.uniforms.uBottom.value.copy(hor.clone().multiplyScalar(0.6));
    this.skyMat.uniforms.uSunDir.value.copy(sunDir);
    this.skyMat.uniforms.uSunGlow.value.setRGB(1.0, 0.8, 0.5).multiplyScalar(clamp(sunY + 0.3) * (1 - overcast));
    this.skyMat.uniforms.uFlash.value = this.flash;
    this.sky.position.copy(camPos);
    this.stars.position.copy(camPos);
    this.stars.rotation.x = ang * 0.5;
    this.starMat.opacity = clamp(1 - day * 1.6) * (1 - c.cloud * 0.8);
    this.sun.position.set(camPos.x + sunDir.x * 800, camPos.y + sunDir.y * 800, camPos.z + sunDir.z * 800);
    this.sun.lookAt(camPos);
    this.sun.material.opacity = clamp(1 - overcast * 1.4);
    this.moon.position.set(camPos.x - sunDir.x * 800, camPos.y - sunDir.y * 800, camPos.z - sunDir.z * 800);
    this.moon.lookAt(camPos);
    this.moon.material.opacity = clamp(1 - c.cloud) * 0.95;
    // world shader uniforms
    const sh = this.game.world.materials.shared;
    sh.uDaylight.value = 0.12 + this.daylight * 0.98;
    sh.uSkyColor.value.setRGB(1, 1, 1).lerp(new THREE.Color(1.0, 0.82, 0.68), dusk * 0.5).lerp(new THREE.Color(0.55, 0.6, 0.85), clamp(1 - day));
    sh.uMinLight.value = bright ? 0.32 : 0.035;
    sh.uFogColor.value.copy(fogCol);
    const vd = this.game.world.viewDist * 16;
    let far = vd * (1 - c.fog * 0.65) * (1 - c.snow * 0.45) * (1 - c.rain * 0.18);
    let near = far * 0.55;
    if (this.game.underwater) { near = 2; far = 22; }
    sh.uFogNear.value = near;
    sh.uFogFar.value = far;
    sh.uSunDir.value.copy(sunDir.y > 0 ? sunDir : sunDir.clone().negate());
    // sun (or moon) and sky light, shared by the world and every person so they are lit as one scene:
    // warm direct sun with cool sky fill by day, golden at dusk, soft and flat under cloud, blue moonlight at night
    {
      const up = sunDir.y > 0;
      const direct = up ? clamp(day * 1.15) * clamp(1 - overcast * 1.5) : clamp(-sunY * 3) * 0.4 * clamp(1 - c.cloud * 1.2);
      const sunTint = up ? new THREE.Color(1.0, 0.95, 0.86).lerp(new THREE.Color(1.0, 0.64, 0.4), dusk * 0.85) : new THREE.Color(0.68, 0.76, 1.0);
      const skyTint = new THREE.Color(0.58, 0.66, 1.0).lerp(new THREE.Color(0.86, 0.91, 1.0), day).lerp(new THREE.Color(0.95, 0.85, 0.88), dusk * 0.4)
        .lerp(new THREE.Color(0.9, 0.92, 0.95), overcast * 0.8);
      const ambI = 0.5 + overcast * 0.28 + (bright ? 0.2 : 0), sunI = 0.6 * direct;
      sh.uAmbColor.value.copy(skyTint).multiplyScalar(ambI);
      sh.uSunColor.value.copy(sunTint).multiplyScalar(sunI);
      PERSON_LIGHT.uSunDir.value.copy(sh.uSunDir.value);
      PERSON_LIGHT.uSunColor.value.copy(sunTint);
      PERSON_LIGHT.uAmbColor.value.copy(skyTint);
      PERSON_LIGHT.uDirect.value = direct;
    }
    sh.uTime.value = this.time;
    sh.uWind.value = c.wind + c.storm * 0.6;
    sh.uWindDir.value.set(t.windDir[0], t.windDir[1]);
    sh.uSnow.value = c.snowCover;
    sh.uWet.value = c.wet;
    sh.uFlash.value = this.flash;
    const sp = this.seasonP;
    const seasons = ['spring', 'summer', 'autumn', 'winter'];
    const si = seasons.indexOf(this.season);
    const nxt = seasons[(si + 1) % 4];
    const blend = clamp((sp - 0.75) / 0.25);   // the last quarter of a season fades into the next
    const gA = SEASON_GRASS[this.season] || SEASON_GRASS.summer, gB = SEASON_GRASS[nxt] || gA;
    const lA = SEASON_LEAF[this.season] || SEASON_LEAF.summer, lB = SEASON_LEAF[nxt] || lA;
    sh.uGrass.value.setRGB(lerp(gA[0], gB[0], blend), lerp(gA[1], gB[1], blend), lerp(gA[2], gB[2], blend));
    sh.uLeaf.value.setRGB(lerp(lA[0], lB[0], blend), lerp(lA[1], lB[1], blend), lerp(lA[2], lB[2], blend));
    // scene lights for entities
    this.ambient.intensity = 0.5 + this.daylight * 0.45 + (bright ? 0.25 : 0);
    this.ambient.color.copy(top).lerp(new THREE.Color(1, 0.98, 0.95), 0.88);
    this.hemi.intensity = 0.15 + this.daylight * 0.35;
    this.sunLight.intensity = Math.max(0, sunY) * (1 - overcast) * 1.1;
    this.sunLight.position.set(camPos.x + sunDir.x * 50, camPos.y + Math.abs(sunDir.y) * 50, camPos.z + sunDir.z * 50);
    this.sunLight.target.position.copy(camPos);
    // lightning fades; storms make their own
    this.flash = Math.max(0, this.flash - dt * 2.5);
    this.boltMat.opacity = Math.max(0, this.boltMat.opacity - dt * 3);
    if (c.storm > 0.5 && Math.random() < dt * 0.04 * c.storm) this.lightning(null);
    this._clouds(dt, camPos, day, overcast);
    this._precip(dt, camPos);
  }

  _clouds(dt, camPos, day, overcast) {
    const c = this.cur, t = this.target;
    this.cloudOffset.x += t.windDir[0] * (1.5 + c.wind * 6) * dt;
    this.cloudOffset.y += t.windDir[1] * (1.5 + c.wind * 6) * dt;
    const cell = this.cloudCell, N = this.cloudN;
    const ox = Math.floor((camPos.x - this.cloudOffset.x) / cell) - (N >> 1);
    const oz = Math.floor((camPos.z - this.cloudOffset.y) / cell) - (N >> 1);
    const cover = Math.round((0.15 + c.cloud * 0.75 + c.storm * 0.15) * 40);
    const key = ox + ',' + oz + ',' + cover;
    if (key !== this.cloudKey) {
      this.cloudKey = key;
      const m = new THREE.Matrix4();
      let n = 0;
      const thr = cover / 40;
      for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) {
        const gx = ox + i, gz = oz + j;
        const v = this._cloudNoise(gx, gz);
        if (v < thr) {
          const thick = v < thr - 0.25 ? 2 : 1;
          m.makeScale(1, thick, 1);
          m.setPosition(gx * cell + cell / 2, 0, gz * cell + cell / 2);
          this.clouds.setMatrixAt(n++, m);
        }
      }
      this.clouds.count = n;
      this.clouds.instanceMatrix.needsUpdate = true;
    }
    this.clouds.position.set(this.cloudOffset.x, 142, this.cloudOffset.y);
    const g = 0.35 + day * 0.65;
    const dark = 1 - c.storm * 0.55 - c.rain * 0.2;
    this.cloudMat.color.setRGB(g * dark, g * dark, g * dark * 1.03);
    this.cloudMat.emissive.setRGB(0.08 * g + this.flash * 0.6, 0.08 * g + this.flash * 0.6, 0.1 * g + this.flash * 0.7);
    this.cloudMat.opacity = 0.7 + overcast * 0.25;
  }

  _cloudNoise(x, z) {
    // value noise of two octaves on the cloud grid
    const v = (a, b) => {
      let h = Math.imul(a, 374761393) + Math.imul(b, 668265263) | 0;
      h = Math.imul(h ^ (h >>> 13), 1274126177);
      return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
    };
    const smoothN = (x, z, s) => {
      const fx = x / s, fz = z / s, ix = Math.floor(fx), iz = Math.floor(fz), tx = fx - ix, tz = fz - iz;
      const u = tx * tx * (3 - 2 * tx), w = tz * tz * (3 - 2 * tz);
      return lerp(lerp(v(ix, iz), v(ix + 1, iz), u), lerp(v(ix, iz + 1), v(ix + 1, iz + 1), u), w);
    };
    return smoothN(x, z, 6) * 0.65 + smoothN(x + 100, z - 50, 2.5) * 0.35;
  }

  _precip(dt, camPos) {
    const c = this.cur, t = this.target;
    const world = this.game.world;
    const R = 22;
    const wx = t.windDir[0] * (c.wind * 6 + c.storm * 6), wz = t.windDir[1] * (c.wind * 6 + c.storm * 6);
    const rainN = Math.floor(this.rainN * clamp(c.rain * 1.3));
    const snowN = Math.floor(this.rainN * clamp(c.snow * 1.3));
    const enabled = this.game.settings ? this.game.settings.graphics.weather_particles !== false : true;
    // rain
    const rp = this.rain.geometry.attributes.position.array;
    const d = this.drops;
    for (let i = 0; i < this.rainN; i++) {
      let x = d[i * 4], y = d[i * 4 + 1], z = d[i * 4 + 2];
      if (i >= rainN || !enabled) { rp.fill(0, i * 6, i * 6 + 6); continue; }
      const speed = d[i * 4 + 3] || 18;
      y -= speed * dt; x += wx * dt; z += wz * dt;
      const ground = world.rainHeight(Math.floor(x), Math.floor(z));
      if (y < ground || y < camPos.y - 14 || Math.abs(x - camPos.x) > R || Math.abs(z - camPos.z) > R || !this.precipReady) {
        x = camPos.x + (Math.random() * 2 - 1) * R; z = camPos.z + (Math.random() * 2 - 1) * R;
        y = camPos.y + 10 + Math.random() * 14;
        d[i * 4 + 3] = 16 + Math.random() * 6;
        if (world.rainHeight(Math.floor(x), Math.floor(z)) > y) y = -999;
      }
      d[i * 4] = x; d[i * 4 + 1] = y; d[i * 4 + 2] = z;
      const len = 0.45;
      rp[i * 6] = x; rp[i * 6 + 1] = y; rp[i * 6 + 2] = z;
      rp[i * 6 + 3] = x - wx * 0.02; rp[i * 6 + 4] = y + len; rp[i * 6 + 5] = z - wz * 0.02;
    }
    this.rain.geometry.attributes.position.needsUpdate = true;
    this.rainMat.opacity = 0.25 + this.daylight * 0.3;
    // snow
    const sp = this.snow.geometry.attributes.position.array;
    const f = this.flakes;
    for (let i = 0; i < this.rainN; i++) {
      let x = f[i * 4], y = f[i * 4 + 1], z = f[i * 4 + 2];
      if (i >= snowN || !enabled) { sp[i * 3 + 1] = -9999; continue; }
      y -= (1.2 + (i % 7) * 0.12) * dt * (1 + c.storm);
      x += (wx * 0.8 + Math.sin(this.time * 1.3 + i) * 0.6) * dt;
      z += (wz * 0.8 + Math.cos(this.time * 1.1 + i * 0.7) * 0.6) * dt;
      const ground = world.rainHeight(Math.floor(x), Math.floor(z));
      if (y < ground || y < camPos.y - 12 || Math.abs(x - camPos.x) > R || Math.abs(z - camPos.z) > R || !this.precipReady) {
        x = camPos.x + (Math.random() * 2 - 1) * R; z = camPos.z + (Math.random() * 2 - 1) * R;
        y = camPos.y + 6 + Math.random() * 14;
        if (world.rainHeight(Math.floor(x), Math.floor(z)) > y) y = -9999;
      }
      f[i * 4] = x; f[i * 4 + 1] = y; f[i * 4 + 2] = z;
      sp[i * 3] = x; sp[i * 3 + 1] = y; sp[i * 3 + 2] = z;
    }
    this.snow.geometry.attributes.position.needsUpdate = true;
    this.snowMat.opacity = 0.55 + this.daylight * 0.4;
    this.precipReady = true;
  }

  describe() {
    const w = this.weather;
    return w ? (w.label || w.kind || '') : '';
  }
}
