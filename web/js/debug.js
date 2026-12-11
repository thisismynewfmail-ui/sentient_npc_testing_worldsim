// F7 debug overlay: performance, world, weather and population readouts, live neural network
// diagrams, and the "Full NPC Debug" view in the style of an old cyberpunk ship computer -
// vision fans, hearing rings, noise pings, perception lines, paths and awareness above every
// NPC, all drawn from what the server's sense systems actually report.
import * as THREE from 'three';
import { h, clear, clamp, titleCase } from './util.js';
import { apiGet } from './net.js';
import { makeExplorerParts, updateExplorerParts, disposeExplorerParts, explorerLabel } from './explorers_debug.js';   // explorers v2

const GREEN = 0x5aff8a, AMBER = 0xffc04a, RED = 0xff4a3d, CYAN = 0x56d6e8;

// translucent animated fan for the field of view: a spherical sector spanning +-fov/2 in yaw
function fanGeometry(fov, range, rows = 5, cols = 18) {
  const pos = [], uv = [], idx = [];
  const half = fov / 2 * Math.PI / 180;
  const pitchHalf = 0.32;
  for (let r = 0; r <= rows; r++) {
    const pitch = -pitchHalf + (r / rows) * pitchHalf * 2;
    for (let c = 0; c <= cols; c++) {
      const yaw = -half + (c / cols) * half * 2;
      // local forward is -z
      pos.push(-Math.sin(yaw) * Math.cos(pitch) * range, Math.sin(pitch) * range, -Math.cos(yaw) * Math.cos(pitch) * range);
      uv.push(c / cols, r / rows);
    }
  }
  const apex = pos.length / 3;
  pos.push(0, 0, 0); uv.push(0.5, 0.5);
  const id = (r, c) => r * (cols + 1) + c;
  for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) { idx.push(id(r, c), id(r + 1, c), id(r + 1, c + 1), id(r, c), id(r + 1, c + 1), id(r, c + 1)); }
  // side walls from the apex
  for (let c = 0; c < cols; c++) { idx.push(apex, id(0, c + 1), id(0, c)); idx.push(apex, id(rows, c), id(rows, c + 1)); }
  for (let r = 0; r < rows; r++) { idx.push(apex, id(r, 0), id(r + 1, 0)); idx.push(apex, id(r + 1, cols), id(r, cols)); }
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(idx);
  return g;
}

const fanMaterial = () => new THREE.ShaderMaterial({
  transparent: true, depthWrite: false, side: THREE.DoubleSide, blending: THREE.AdditiveBlending,
  uniforms: { uTime: { value: 0 }, uColor: { value: new THREE.Color(GREEN) }, uAlert: { value: 0 } },
  vertexShader: `varying vec2 vUv; varying vec3 vPos; void main(){ vUv = uv; vPos = position; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`,
  fragmentShader: `uniform float uTime; uniform vec3 uColor; uniform float uAlert; varying vec2 vUv; varying vec3 vPos;
    void main(){
      float d = length(vPos);
      float rings = smoothstep(0.82, 1.0, fract(d * 0.6 - uTime * 0.9));
      float sweep = smoothstep(0.93, 1.0, 1.0 - abs(fract(vUv.x - uTime * 0.35) - 0.5) * 2.0);
      float grid = max(step(0.94, fract(vUv.x * 18.0)), step(0.9, fract(vUv.y * 5.0)));
      float a = 0.045 + rings * 0.18 + sweep * 0.25 + grid * 0.12;
      a *= 1.0 - smoothstep(0.55, 1.0, d / 14.0);
      vec3 c = mix(uColor, vec3(1.0, 0.3, 0.2), uAlert);
      gl_FragColor = vec4(c, a);
    }`,
});

export class Debug {
  constructor(game) {
    this.game = game;
    this.enabled = false;
    this.npcDebug = false;
    this.group = new THREE.Group();
    this.group.name = 'debug';
    game.scene.add(this.group);
    this.items = new Map();
    this.t = 0;
    this.perf = null;
    this.nn = null;
    this.panelT = 0;
  }

  toggle() { this.enabled ? this.disable() : this.enable(); }

  enable() {
    this.enabled = true;
    const ui = document.getElementById('ui');
    this.el = h('div', { id: 'debug' });
    ui.appendChild(this.el);
    this._overlay();
    this._fetch();
    this.fetchT = setInterval(() => this._fetch(), 2500);
    this.render();
  }

  // the NPC overlay (scanlines + floating readouts) lives on its own: F10 shows it with or without the panel
  _overlay() {
    const ui = document.getElementById('ui');
    if (!this.scan) { this.scan = h('div', { id: 'debugscan' }); ui.appendChild(this.scan); }
    if (!this.labels) { this.labels = h('div', { style: { position: 'fixed', inset: '0', pointerEvents: 'none' } }); ui.appendChild(this.labels); }
    this.scan.classList.toggle('hidden', !this.npcDebug);
  }

  disable() {
    if (!this.enabled) return;
    this.enabled = false;
    clearInterval(this.fetchT);
    if (this.el) this.el.remove();
    this.el = null;
    if (!this.npcDebug) this._dropOverlay();
  }

  _dropOverlay() {
    for (const el of [this.scan, this.labels]) if (el) el.remove();
    this.scan = this.labels = null;
  }

  // leaving the game: everything goes, the F10 overlay included (disable() alone kept it when only F10 was on,
  // and the scanlines and floating labels stayed stuck on the menu and on the next game)
  shutdown() {
    this.enabled = false;
    clearInterval(this.fetchT);
    if (this.el) this.el.remove();
    this.el = null;
    this.npcDebug = false;
    for (const it of this.items.values()) this._dispose(it);
    this.items.clear();
    this._dropOverlay();
    for (const el of document.querySelectorAll('#debugscan, .ss2label')) el.remove();
  }

  setNpcDebug(on) {
    this.npcDebug = on;
    this.game.link.send({ t: 'npc_debug_all', on });
    if (!on) { for (const it of this.items.values()) this._dispose(it); this.items.clear(); }
    if (on || this.enabled) this._overlay();
    else this._dropOverlay();
    this.render();
  }

  async _fetch() {
    try { this.perf = await apiGet('perf'); } catch (e) { this.perf = null; }
    try {
      const sel = this.game.player.targetEnt && this.game.player.targetEnt.last.type === 'npc' ? this.game.player.targetEnt.id : (this.game.admin.selected || '');
      this.nn = await apiGet('nn?id=' + encodeURIComponent(sel));
    } catch (e) { this.nn = null; }
    try { this.wx = await apiGet('weather'); } catch (e) { this.wx = null; }
    this.render();
  }

  render() {
    if (!this.enabled || !this.el) return;
    const g = this.game, r = g.renderer.info, w = g.world;
    const p = g.player.pos;
    const ents = [...g.entities.map.values()];
    const count = (t) => ents.filter((e) => e.last && e.last.type === t).length;
    const L = w.lightAt(p[0], p[1] + 0.5, p[2]);
    const bid = w.get(Math.floor(p[0]), Math.floor(p[1] - 0.1), Math.floor(p[2]));
    const b = clear(this.el);
    const btn = h('button', { class: 'btn small' + (this.npcDebug ? ' on' : ''), style: { pointerEvents: 'auto' }, onclick: () => this.setNpcDebug(!this.npcDebug) }, h('i', { class: 'ri ri-brain' }), this.npcDebug ? 'FULL NPC DEBUG: ON' : 'FULL NPC DEBUG: OFF');
    b.appendChild(h('div', { class: 'row' }, h('b', {}, 'SYSTEM DIAGNOSTICS'), h('span', { class: 'right' }, btn)));
    b.appendChild(h('h4', {}, 'render'));
    b.appendChild(h('div', {}, `fps ${g.fps ? g.fps.toFixed(0) : '?'}  calls ${r.render.calls}  tris ${(r.render.triangles / 1000).toFixed(0)}k  geo ${r.memory.geometries}  tex ${r.memory.textures}`));
    b.appendChild(h('div', {}, `chunks ${w.chunks.size} loaded / ${w.meshedCount()} meshed / ${w.loading.size} fetching  mesh ${w.stats.meshMs.toFixed(1)} ms  workers ${w.workers.length}`));
    b.appendChild(h('h4', {}, 'server'));
    if (this.perf) b.appendChild(h('div', {}, `tick ${this.perf.tick_ms} ms  ticks ${this.perf.ticks}  chunks ${this.perf.chunks}  pending ${this.perf.pending}  gen ${this.perf.gen} @ ${this.perf.gen_ms} ms (${this.perf.pool})`));
    b.appendChild(h('div', {}, `ws in ${g.link.stats.in} out ${g.link.stats.out}  ${(g.link.stats.bytesIn / 1048576).toFixed(1)} MB  rtt ${g.link.rtt.toFixed(0)} ms`));
    b.appendChild(h('h4', {}, 'world'));
    b.appendChild(h('div', {}, `pos ${p.map((v) => v.toFixed(1)).join(' ')}  chunk ${Math.floor(p[0]) >> 4},${Math.floor(p[2]) >> 4}  light sky ${L[0]} block ${L[1]}`));
    b.appendChild(h('div', {}, `standing on ${bid > 0 ? g.reg.blocks[bid].name : '-'}  town ${g.townName || '-'}  ${g.env.clock ? g.env.clock.label : ''}`));
    const ec = g.env.cur;
    b.appendChild(h('div', {}, `weather cloud ${ec.cloud.toFixed(2)} rain ${ec.rain.toFixed(2)} snow ${ec.snow.toFixed(2)} wind ${ec.wind.toFixed(2)} storm ${ec.storm.toFixed(2)} fog ${ec.fog.toFixed(2)}  cover ${ec.snowCover.toFixed(2)} wet ${ec.wet.toFixed(2)}`));
    const wx = g.env.weather;
    if (wx) b.appendChild(h('div', {}, `air ${wx.temp}°C  hum ${wx.hum}  press ${wx.press}  front ${wx.front}  wind ${wx.speed} m/s`));
    if (this.wx && this.wx.masses) b.appendChild(h('div', {}, `air masses ${this.wx.masses.length}  cyclones ${(this.wx.cyclones || []).length}`));
    b.appendChild(h('h4', {}, 'population in range'));
    b.appendChild(h('div', {}, `npcs ${count('npc')}  creatures ${count('creature')}  items ${count('item')}  party ${ents.filter((e) => e.last && e.last.party).length}`));
    if (g.mapInfo) b.appendChild(h('div', {}, `towns ${g.mapInfo.towns.length} (${g.mapInfo.towns.filter((t) => t.destroyed).length} ruined)  realms ${(g.mapInfo.civs || []).length}  people ${g.mapInfo.towns.reduce((a, t) => a + (t.pop || 0), 0)} in loaded towns`));
    b.appendChild(h('h4', {}, 'neural networks'));
    if (this.nn) {
      for (const [key, label] of [['habit', 'habit net' + (this.nn.habit_npc ? ' — ' + this.nn.habit_npc : '')], ['aesthetic', 'architecture beauty net'], ['market', 'market analyst net'],
        ['planner', "builders' planner net (what the town builds next)"], ['style', "builders' street-style net" + (this.nn.style_town ? ' — ' + this.nn.style_town : '')]]) {
        const net = this.nn[key];
        if (!net) continue;
        const c = h('canvas', { width: 400, height: key === 'market' ? 90 : 130 });
        drawNet(c, net);
        b.appendChild(h('div', { class: 'muted' }, `${label}: [${net.sizes.join('-')}] steps ${net.steps} loss ${net.loss ?? '-'}`));
        b.appendChild(c);
        if (key === 'planner' && net.out) b.appendChild(h('div', { class: 'muted' }, 'outputs: ' + net.out.join(' · ')));
      }
      for (const line of this.nn.build_log || []) b.appendChild(h('div', { class: 'muted build-line' }, h('i', { class: 'ri ri-chev_right' }), line));
    } else b.appendChild(h('div', { class: 'warn' }, 'networks unavailable'));
    if (this.npcDebug) b.appendChild(h('div', { class: 'warn' }, 'Vision fans, hearing rings, noises, perception lines and paths are drawn for every active NPC.'));
  }

  _dispose(it) {
    for (const o of [it.fan, it.ring, it.path, it.lines, it.noise, it.bld, it.crew]) if (o) { this.group.remove(o); o.geometry.dispose(); }
    if (it.xp) disposeExplorerParts(it.xp, this.group);      // explorers v2
    if (it.label) it.label.remove();
  }

  update(dt) {
    this.t += dt;
    if (this.enabled) {
      this.panelT += dt;
      if (this.panelT > 0.5) { this.panelT = 0; this.render(); }
    }
    if (!this.npcDebug || !this.labels) return;
    const g = this.game;
    const cam = g.admin.camOn ? g.admin.camera : g.camera;
    const seen = new Set();
    const w2 = window.innerWidth / 2, h2 = window.innerHeight / 2;
    const v = new THREE.Vector3();
    for (const e of g.entities.map.values()) {
      const s = e.last;
      if (!s || s.type !== 'npc' || !s.dbg || !e.pos) continue;
      seen.add(e.id);
      let it = this.items.get(e.id);
      const d = s.dbg;
      if (!it) {
        it = { fanRange: Math.min(14, d.vr || 14) };
        it.fan = new THREE.Mesh(fanGeometry(d.fov || 120, it.fanRange), fanMaterial());
        it.fan.renderOrder = 20;
        it.ring = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints(Array.from({ length: 48 }, (_, i) => new THREE.Vector3(Math.cos(i / 48 * Math.PI * 2), 0, Math.sin(i / 48 * Math.PI * 2)))),
          new THREE.LineBasicMaterial({ color: CYAN, transparent: true, opacity: 0.6, depthWrite: false }));
        it.path = new THREE.Line(new THREE.BufferGeometry(), new THREE.LineDashedMaterial({ color: AMBER, dashSize: 0.3, gapSize: 0.2, transparent: true, opacity: 0.9, depthWrite: false }));
        it.lines = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: GREEN, transparent: true, opacity: 0.7, depthWrite: false }));
        it.noise = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: RED, transparent: true, opacity: 0.8, depthWrite: false }));
        // building: ghost outlines of the next blocks they mean to lay, their spot, and lines to the crew and the depot
        it.bld = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineBasicMaterial({ color: 0x66e0ff, transparent: true, opacity: 0.85, depthWrite: false }));
        it.crew = new THREE.LineSegments(new THREE.BufferGeometry(), new THREE.LineDashedMaterial({ color: 0x9dff7a, dashSize: 0.25, gapSize: 0.18, transparent: true, opacity: 0.9, depthWrite: false }));
        for (const o of [it.fan, it.ring, it.path, it.lines, it.noise, it.bld, it.crew]) this.group.add(o);
        it.label = h('div', { class: 'ss2label' });
        this.labels.appendChild(it.label);
        this.items.set(e.id, it);
      }
      const eyeY = e.pos[1] + (d.eye || 1.62);
      // vision fan follows the head direction
      it.fan.position.set(e.pos[0], eyeY, e.pos[2]);
      it.fan.rotation.set(0, d.hy ?? s.yaw, 0);
      it.fan.material.uniforms.uTime.value = this.t + e.id.length;
      it.fan.material.uniforms.uAlert.value = clamp(((d.sp || 0) - 0.4) * 1.6);   // the fan glows when it has spotted you
      // hearing ring breathes with sensitivity
      const rr = 2.5 + (d.sens || 1) * 4 + Math.sin(this.t * 3 + e.id.length) * 0.25;
      it.ring.position.set(e.pos[0], e.pos[1] + 0.06, e.pos[2]);
      it.ring.scale.set(rr, 1, rr);
      it.ring.material.opacity = 0.35 + 0.3 * Math.sin(this.t * 4);
      // path
      if (d.path && d.path.length > 1) {
        it.path.geometry.dispose();
        it.path.geometry = new THREE.BufferGeometry().setFromPoints(d.path.map((c) => new THREE.Vector3(c[0] + 0.5, c[1] + 0.12, c[2] + 0.5)));
        it.path.computeLineDistances();
        it.path.material.dashOffset = -this.t * 2;
        it.path.visible = true;
      } else it.path.visible = false;
      // explorers v2: route, goal, camp, finds and trail cells of someone on an expedition (explorers_debug.js)
      if (d.xs || it.xp) {
        if (!it.xp) it.xp = makeExplorerParts(this.group);
        updateExplorerParts(it.xp, d, this.t, e.pos, g.world);
      }
      // what it currently perceives
      const pts = [];
      for (const [pid, kind] of d.pc || []) {
        let tp = null;
        if (pid === 'player') tp = [g.player.pos[0], g.player.pos[1] + 1.4, g.player.pos[2]];
        else { const o = g.entities.map.get(pid); if (o && o.pos) tp = [o.pos[0], o.pos[1] + 1.2, o.pos[2]]; }
        if (tp) pts.push(new THREE.Vector3(e.pos[0], eyeY, e.pos[2]), new THREE.Vector3(...tp));
      }
      it.lines.geometry.dispose();
      it.lines.geometry = new THREE.BufferGeometry().setFromPoints(pts);
      // noises it heard: a line to the source and a little cross there
      const np = [];
      for (const hd of d.heard || []) {
        const [x, y, z] = hd;
        np.push(new THREE.Vector3(e.pos[0], eyeY, e.pos[2]), new THREE.Vector3(x, y + 0.5, z));
        const k = 0.4 + (hd[3] || 0) * 0.6 + Math.sin(this.t * 8) * 0.1;
        np.push(new THREE.Vector3(x - k, y + 0.5, z), new THREE.Vector3(x + k, y + 0.5, z), new THREE.Vector3(x, y + 0.5, z - k), new THREE.Vector3(x, y + 0.5, z + k));
      }
      it.noise.geometry.dispose();
      it.noise.geometry = new THREE.BufferGeometry().setFromPoints(np);
      // building plan
      const bd = d.bld;
      const bp = [], cp = [];
      if (bd) {
        const box = (x, y, z, k, pts) => {
          const a = 0.5 - k, b2 = 0.5 + k;
          const c = [[x + a, y + a, z + a], [x + b2, y + a, z + a], [x + b2, y + a, z + b2], [x + a, y + a, z + b2],
            [x + a, y + b2, z + a], [x + b2, y + b2, z + a], [x + b2, y + b2, z + b2], [x + a, y + b2, z + b2]];
          for (const [i0, i1] of [[0, 1], [1, 2], [2, 3], [3, 0], [4, 5], [5, 6], [6, 7], [7, 4], [0, 4], [1, 5], [2, 6], [3, 7]]) pts.push(new THREE.Vector3(...c[i0]), new THREE.Vector3(...c[i1]));
        };
        (bd.next || []).forEach((n, i) => box(n[0], n[1], n[2], i === 0 ? 0.52 + Math.sin(this.t * 6) * 0.03 : 0.47, bp));
        if (bd.spot) { const [x, y, z] = bd.spot; bp.push(new THREE.Vector3(x + 0.1, y + 0.05, z + 0.5), new THREE.Vector3(x + 0.9, y + 0.05, z + 0.5), new THREE.Vector3(x + 0.5, y + 0.05, z + 0.1), new THREE.Vector3(x + 0.5, y + 0.05, z + 0.9)); }
        for (const c of bd.crew || []) cp.push(new THREE.Vector3(e.pos[0], e.pos[1] + 1.2, e.pos[2]), new THREE.Vector3(c[2], c[3] + 1.2, c[4]));
        if (bd.depot) { const [x, y, z] = bd.depot; cp.push(new THREE.Vector3(e.pos[0], e.pos[1] + 0.6, e.pos[2]), new THREE.Vector3(x + 0.5, y + 0.6, z + 0.5)); box(x, y, z, 0.55, bp); }
      }
      it.bld.geometry.dispose();
      it.bld.geometry = new THREE.BufferGeometry().setFromPoints(bp);
      it.crew.geometry.dispose();
      it.crew.geometry = new THREE.BufferGeometry().setFromPoints(cp);
      it.crew.computeLineDistances();
      // floating readout
      v.set(e.pos[0], e.pos[1] + 2.35, e.pos[2]).project(cam);
      const vis = v.z < 1 && Math.abs(v.x) < 1.1 && Math.abs(v.y) < 1.1;
      const dist = Math.hypot(e.pos[0] - cam.position.x, e.pos[2] - cam.position.z);
      if (vis && dist < 40) {
        const aw = d.aw || 0;
        const mark = aw > 0.6 ? '!' : aw > 0.2 ? '?' : '';
        const top = (d.sc || [])[0];
        const em = (d.em || []).map((x) => `${x[0]} ${Math.round(x[1] * 100)}`).join(' ');
        const lowNeed = Object.entries(d.needs || {}).sort((a, b) => a[1] - b[1]).slice(0, 2).map(([k, x]) => `${k} ${Math.round(x * 100)}`).join(' ');
        const wb = (d.wb || []).map((x) => x[0]).join(', ');
        const hv = d.held;
        const held = hv ? `HELD ${Math.round(hv.b * 100)}%  FRANTIC ${Math.round(hv.fr * 100)}%  HOPE ${Math.round(hv.hope * 100)}%` +
          (hv.encl ? `  SHUT IN ${hv.encl}${hv.locked ? ' LOCKED' : ''}` : '') + (hv.fel ? `  ALIKE ${hv.fel}` : '') + (hv.cor ? '  CORNERED' : '') : '';
        const bdKey = bd ? [bd.state, (bd.done || []).join('/'), (bd.next || []).length, bd.wait, Object.keys(bd.subst || {}).length, (bd.crew || []).length].join(':') : '';
        const xl = explorerLabel(d);       // explorers v2
        const key = [s.name, s.act, Math.round(aw * 20), wb, Math.round((d.sp || 0) * 10), top && top[1], em, lowNeed, d.light, (d.mood || [])[0], d.paused ? 1 : 0, held, bdKey, xl].join('|');
        if (it.key !== key) {
          it.key = key;
          clear(it.label);
          it.label.appendChild(h('div', {}, h('b', {}, (s.name || '').toUpperCase()), mark ? h('span', { class: 'aw' }, ' ' + mark) : null));
          it.label.appendChild(h('div', {}, '> ' + (s.act || 'idle') + (top ? `  [${top[1]} ${top[0]}]` : '')));
          // AWARE: how watched this person feels - by anyone looking at them, other people as much as you
          it.label.appendChild(h('div', {}, 'AWARE ' + Math.round(aw * 100) + '%' + (wb ? '  seen by ' + wb : '')));
          it.label.appendChild(h('div', { class: 'bar' }, h('div', { style: { width: Math.round(aw * 100) + '%', background: aw > 0.6 ? '#ff5a4a' : '#6f9' } })));
          if ((d.sp || 0) > 0.05) it.label.appendChild(h('div', {}, 'SEES YOU ' + Math.round(d.sp * 100) + '%'));
          if (em) it.label.appendChild(h('div', {}, 'EMO ' + em));
          if (lowNeed) it.label.appendChild(h('div', {}, 'NEED ' + lowNeed));
          it.label.appendChild(h('div', {}, `LUX ${d.light ?? '?'}  STRESS ${d.stress ?? '?'}  MOOD ${d.mood ? d.mood[0] : '?'}`));
          if (d.paused) it.label.appendChild(h('div', {}, 'METERS PAUSED'));
          // what they make of their situation: held captive (and by how sure), shut in, among others dressed alike
          if (held) it.label.appendChild(h('div', { class: hv.b > 0.35 ? 'aw' : '' }, held));
          if (xl) it.label.appendChild(h('div', {}, xl));          // explorers v2: the expedition, its goal, packs and finds
          if (d.touch) it.label.appendChild(h('div', { class: 'aw' }, `TOUCH ${d.touch.part} ${d.touch.kind} -> ${d.touch.reaction || ''}`));
          if (bd) {
            // the builder's plan: progress, what they are doing, the next blocks, why they are here, waits and substitutes
            const dn = bd.done || [0, 1];
            it.label.appendChild(h('div', { class: 'bld' }, `BUILD ${(bd.kind || '').toUpperCase()} ${dn[0]}/${dn[1]} (${Math.round(dn[0] / Math.max(1, dn[1]) * 100)}%)  ${bd.state || ''}`));
            if ((bd.next || []).length) it.label.appendChild(h('div', {}, `NEXT ${bd.next.length}: ${[...new Set(bd.next.map((n) => n[3]))].slice(0, 3).join(', ')}  CARRY ${bd.carry ?? 0}`));
            if ((bd.crew || []).length) it.label.appendChild(h('div', {}, `CREW ${bd.crew.map((c) => c[1]).join(', ')}`));
            if (bd.why) it.label.appendChild(h('div', { class: 'muted' }, `WHY ${bd.why}`));
            if (bd.wait) it.label.appendChild(h('div', { class: 'aw' }, `WAITING FOR ${bd.wait.toUpperCase()}`));
            const sub = Object.entries(bd.subst || {});
            if (sub.length) it.label.appendChild(h('div', {}, 'SUBST ' + sub.slice(0, 2).map(([a, b]) => `${a}>${b}`).join(' ')));
            if (bd.scaffold) it.label.appendChild(h('div', {}, `SCAFFOLD ${bd.scaffold}`));
          }
        }
        it.label.style.left = (v.x * w2 + w2) + 'px';
        it.label.style.top = (-v.y * h2 + h2) + 'px';
        it.label.style.display = '';
        it.label.style.opacity = String(clamp(1.3 - dist / 40));
      } else it.label.style.display = 'none';
    }
    for (const [id, it] of this.items) if (!seen.has(id)) { this._dispose(it); this.items.delete(id); }
  }
}

function drawNet(c, net) {
  const g = c.getContext('2d');
  const W = c.width, H = c.height;
  g.clearRect(0, 0, W, H);
  const sizes = net.sizes;
  const xs = sizes.map((_, i) => 14 + i * (W - 28) / Math.max(1, sizes.length - 1));
  const ys = sizes.map((n) => Array.from({ length: n }, (_, j) => (n === 1 ? H / 2 : 8 + j * (H - 16) / (n - 1))));
  let mx = 1e-6;
  for (const Wm of net.W) for (const row of Wm) for (const w of row) mx = Math.max(mx, Math.abs(w));
  net.W.forEach((Wm, l) => {
    Wm.forEach((row, j) => row.forEach((w, i) => {
      const a = Math.abs(w) / mx;
      if (a < 0.08) return;
      g.strokeStyle = w > 0 ? `rgba(90,255,138,${a * 0.6})` : `rgba(255,80,60,${a * 0.6})`;
      g.lineWidth = 0.5 + a * 1.3;
      g.beginPath(); g.moveTo(xs[l], ys[l][i]); g.lineTo(xs[l + 1], ys[l + 1][j]); g.stroke();
    }));
  });
  sizes.forEach((n, l) => ys[l].forEach((y) => { g.fillStyle = '#b8ffcf'; g.beginPath(); g.arc(xs[l], y, 2.2, 0, 7); g.fill(); }));
  if (net.out) { g.fillStyle = '#8dffb0'; g.font = '8px Consolas'; g.textAlign = 'right'; net.out.forEach((lab, j) => { if (ys[sizes.length - 1][j] !== undefined) g.fillText(lab, xs[sizes.length - 1] - 4, ys[sizes.length - 1][j] + 3); }); }
}
