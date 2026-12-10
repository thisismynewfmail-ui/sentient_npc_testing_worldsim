"""How the browser shows people and things moving (entities.js), run in Node.js on the browser's own code with a
stand-in for the 3D models and a fake clock - so every number here is the same on every run, whatever the machine:

  * the server's game time running slower than real time (many people about, or a slower machine: 86% here), with
    the snapshots delivered in clumps (a long frame now and then): the render clock learns that rate and stays inside
    the snapshots - it used to run ahead into the extrapolation cap, everyone pushed ahead then frozen in turn;
  * a walker is drawn at an even speed (at 60 and at 9 frames a second, a 250-400 ms frame now and then), and the walk
    cycle follows the motion drawn: nobody slides along with still legs, nobody walks on the spot;
  * a late snapshot that disagrees with what was drawn is blended in, not jumped to; a server held up for seconds
    (its lost time never made up) is a step, not a slower server: no slow motion afterwards;
  * a thrown item (the server's own physics) falls smoothly: its drawn height never rises again once it falls, never
    hangs in the air, and it never steps back along its throw - at 86% too, where it used to hold then drop;
  * Q: the item leaves the hand at once (drawn flying as the server will throw it), the server's item takes over with
    no jump back and ends where the server has it (on a slab's top, a block's, after a long fall) - also when the
    browser stalls for 2 s just after the key; a drop that never comes vanishes;
  * people's models are built a few per frame, nearest first (thirty looks in one message used to build thirty models in
    one frame), an old body staying drawn until its new look is built; a person far off is animated by all the time gone
    since they were last animated (their walk cycle kept up with a third of their speed).

    python tests/test_motion_client.py
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILS = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


# a stand-in for the 3D models: building a person costs 4 ms of the (fake) page clock; update() keeps the time it was
# given and the speed the walk cycle was driven with
MODELS_STUB = r"""
import * as THREE from 'three';
export function makeItemMesh() { return new THREE.Group(); }
class Stub { constructor(s) { this.group = new THREE.Group(); this.coatKey = s && s.coat; this.sizeKey = (s && s.size) || 1; this.animT = 0; this.speeds = []; }
  update(dt, s) { this.animT += dt; this.speeds.push(s.speed); } setLight() {} dispose() { if (this.group.parent) this.group.parent.remove(this.group); } }
export class HumanModel extends Stub { constructor(app) { super(); globalThis.__advance(0.004); this.app = app; globalThis.__built.push(app.who); } }
export class CreatureModel extends Stub {}
export function setPersonOptions() {}
export function shadedMaterial() { return new THREE.MeshBasicMaterial(); }
"""

RUN_JS = r"""
let NOW = 0;
Object.defineProperty(globalThis, 'performance', { value: { now: () => NOW * 1000 }, configurable: true, writable: true });
globalThis.__advance = (s) => { NOW += s; };
globalThis.__built = [];
class El { constructor() { this.style = {}; this.childNodes = []; } appendChild(c) { this.childNodes.push(c); return c; } removeChild() {} remove() {}
  replaceChildren() {} set textContent(v) {} get textContent() { return ''; } }
globalThis.document = { createElement: () => new El(), createTextNode: () => new El(), getElementById: () => new El(), querySelectorAll: () => [] };
globalThis.window = { innerWidth: 800, innerHeight: 600 };
const THREE = await import('three');
const { Entities } = await import('./entities.mjs');
const shapes = await import('./shapes.mjs');
shapes.setup([{ name: 'air', shape: 'none' }, { name: 'stone', shape: 'cube', solid: true }]);
const out = {};
let seed = 7;
const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
const D = Math.SQRT1_2;
function mkGame() {
  return { link: { send() {} }, world: { lightAt: () => [15, 0], get: (x, y) => (y < 60 ? 1 : 0), getMeta: () => 0 },
    env: { daylight: 1 }, settings: { gameplay: { show_names: false } }, admin: { active: false },
    player: { pos: [2 - D * 0.6, 60, 2 - D * 0.6], yaw: -3 * Math.PI / 4 } };
}
const cam = new THREE.PerspectiveCamera(70, 800 / 600, 0.05, 300);
cam.position.set(0, 62, -8); cam.lookAt(10, 60, 10); cam.updateMatrixWorld();

// the server's thrown item (sentient/sim/entities.py ItemEntity) over flat ground (the top at 60): sideways, then down
// onto the top of the ground in the step it reaches it; its snapshot carries its velocity until it is at rest
function serverItem(p, v) {
  const it = { p: p.slice(), v: v.slice(), rest: false };
  it.step = () => {
    if (it.rest) return;
    const P = it.p, V = it.v, dt = 0.05;
    V[1] -= 22 * dt;
    for (const ax of [0, 2]) { if (P[1] < 60) V[ax] *= -0.25; else P[ax] += V[ax] * dt; }
    const ny = P[1] + V[1] * dt;
    if (V[1] < 0 && ny < 60) { P[1] = 60.001; V[1] = 0; V[0] *= 0.5; V[2] *= 0.5; if (Math.abs(V[0]) + Math.abs(V[2]) < 0.05) { V[0] = V[2] = 0; it.rest = true; } }
    else P[1] = ny;
    V[0] *= 0.9; V[2] *= 0.9;
  };
  it.snap = () => { const d = { id: 'i1', type: 'item', k: 'stick', n: 1, p: it.p.map((c) => Math.round(c * 100) / 100) };
    if (!it.rest) d.v = it.v.map((c) => Math.round(c * 100) / 100); return d; };
  return it;
}

// one run: a server at `rate` of real time; snapshots every 2 ticks, 10-30 ms on the wire; frames at `fps`, with a
// long frame (`hicMs`) every `hic` s or so (packets pile up meanwhile); a walker n1 (1.8 m/s along x), a person n2
// talking on the spot, and an item thrown at 6 s (with `predict`: Q pressed 30 ms before the server throws it)
function run({ rate, fps, hic, hicMs, predict, tEnd = 14 }) {
  NOW = 0; seed = 7;
  const game = mkGame();
  const E = new Entities(game);
  E.labels = new El();
  E.onApps({ n1: { who: 'n1' }, n2: { who: 'n2' } });
  const packets = [];
  let item = null, thrownAt = null;
  for (let k = 0, real = 0; real < tEnd; k++, real += 0.05 / rate) {
    const st = k * 0.05;
    if (st >= 6 && !item) { item = serverItem([2, 61.4, 2], [D * 4.5, 2.5, D * 4.5]); thrownAt = real; }
    if (item) item.step();
    if (k % 2) continue;
    const list = [{ id: 'n1', type: 'npc', p: [1.8 * st, 60, 0], yaw: 0, anim: 'walk' }, { id: 'n2', type: 'npc', p: [5, 60, 5], yaw: 0, anim: 'talk' }];
    if (item) list.push(item.snap());
    packets.push({ at: real + 0.01 + rnd() * 0.02, m: { t: 'ents', tick: k, list } });
  }
  const R = { frames: 0, near: 0, ext: 0, v: [], slide: 0, idleLegs: 0, iy: [], ix: [], ghostAtKey: null, claimed: false, gfr: 0 };
  let pi = 0, last = 0, nextHic = hic, prev = null, keyed = false;
  while (NOW < tEnd) {
    let fd = 1 / fps;
    if (hic && NOW >= nextHic) { fd = hicMs / 1000; nextHic += hic * (0.7 + rnd() * 0.6); }
    NOW += fd;
    if (predict && !keyed && NOW >= thrownAt - 0.03) {
      keyed = true; E.predictDrop({ k: 'stick' }, 1);
      R.ghostAtKey = !!(E.ghosts.length && E.ghosts[0].mesh && E.ghosts[0].mesh.parent === E.group);
    }
    while (pi < packets.length && packets[pi].at <= NOW) E.onSnapshot(packets[pi++].m);
    E.update(Math.min(0.1, NOW - last), cam);
    const rdt = NOW - last; last = NOW;
    const e1 = E.map.get('n1'), e2 = E.map.get('n2');
    if (NOW >= 3 && e2 && e2.speed > 0.25) R.idleLegs++;
    // (the first seconds: the clock is still learning the server's rate; the item is thrown at 6 s of server time)
    if (NOW < 5.5) continue;
    R.frames++;
    const lead = E.rt - E.lastST;
    if (lead > 0.1) R.near++;
    if (lead > 1e-6) R.ext++;
    if (prev !== null) { const v = (e1.pos[0] - prev) / rdt; R.v.push(v); if (v > 0.4 && !(e1.speed > 0.25)) R.slide++; }
    prev = e1.pos[0];
    const ei = E.map.get('i1'), g = E.ghosts && E.ghosts[0];
    if (ei && ei.ghost) R.claimed = true;
    let ip = null;
    if (g && g.mesh) { ip = g.sim.at(); R.gfr++; } else if (ei && ei.pos && ei.model && ei.model.group.visible) ip = ei.pos;
    if (ip) { R.iy.push(ip[1]); R.ix.push(ip[0]); }
  }
  const mu = R.v.reduce((a, b) => a + b, 0) / R.v.length;
  R.cv = Math.sqrt(R.v.reduce((a, b) => a + (b - mu) ** 2, 0) / R.v.length) / mu;
  R.mean = mu;
  R.rateEst = E.rate;
  let apex = 0;
  for (let i = 1; i < R.iy.length; i++) if (R.iy[i] > R.iy[apex]) apex = i;
  R.ups = 0; R.holds = 0; R.back = 0;
  for (let i = apex + 1; i < R.iy.length; i++) { const d = R.iy[i] - R.iy[i - 1]; if (d > 1e-4) R.ups++; if (R.iy[i] > 60.06 && Math.abs(d) < 1e-6) R.holds++; }
  for (let i = 1; i < R.ix.length; i++) if (R.ix[i] < R.ix[i - 1] - 0.002) R.back++;
  R.rest = R.iy[R.iy.length - 1];
  R.restX = R.ix[R.ix.length - 1];
  R.serverRest = item && item.p;
  R.ghostsLeft = (E.ghosts || []).length;
  R.n1AnimT = E.map.get('n1').model.animT;
  delete R.v; delete R.iy; delete R.ix;
  return R;
}

try {
  out.slow60 = run({ rate: 0.86, fps: 60, hic: 1.3, hicMs: 250 });
  out.slow9 = run({ rate: 0.86, fps: 9, hic: 0.5, hicMs: 400 });
  out.real60 = run({ rate: 1, fps: 60, hic: 1.3, hicMs: 250 });
  out.predict = run({ rate: 0.86, fps: 60, hic: 1.3, hicMs: 250, predict: true });
  out.predict9 = run({ rate: 1, fps: 9, hic: 0.5, hicMs: 400, predict: true });
} catch (e) { out.motionError = String(e.stack || e); }

// a late snapshot that disagrees with what was drawn: blended in, never jumped to
try {
  NOW = 0;
  const E = new Entities(mkGame());
  E.labels = new El();
  E.onApps({ w: { who: 'w' } });
  let k = 0;
  const snap = (x) => { E.onSnapshot({ t: 'ents', tick: k, list: [{ id: 'w', type: 'npc', p: [x, 60, 0], yaw: 0, anim: 'walk' }] }); k += 2; };
  for (let i = 0; i < 40; i++) { NOW += 0.1; snap(0.18 * i); for (let f = 0; f < 6; f++) { NOW += 1 / 60; E.update(1 / 60, cam); } }
  // the server's snapshots stop for 0.5 s (a stall), then the walker turns out to have stopped where it was
  const xs = [];
  const x0 = 0.18 * 39;
  for (let f = 0; f < 30; f++) { NOW += 1 / 60; E.update(1 / 60, cam); xs.push(E.map.get('w').pos[0]); }
  for (let i = 0; i < 5; i++) { NOW += 0.02; snap(x0); E.update(0.02, cam); xs.push(E.map.get('w').pos[0]); }
  for (let f = 0; f < 40; f++) { NOW += 1 / 60; E.update(1 / 60, cam); xs.push(E.map.get('w').pos[0]); }
  let maxStep = 0;
  for (let i = 1; i < xs.length; i++) maxStep = Math.max(maxStep, Math.abs(xs[i] - xs[i - 1]));
  out.late = { maxStep: +maxStep.toFixed(3), end: xs[xs.length - 1], x0, over: Math.max(...xs) - x0 };
} catch (e) { out.lateError = String(e.stack || e); }

// the game thread held up for 3 s (a long save, a fast-travel arrival): the lost ticks are never made up, so the
// server's time steps back against the clock once - not a slower server. Afterwards the walker is drawn at its own
// speed again within a second, and the clock keeps the rate it had learnt
try {
  NOW = 0; seed = 7;
  const E = new Entities(mkGame());
  E.labels = new El();
  E.onApps({ w: { who: 'w' } });
  const packets = [];
  for (let k = 0, real = 0; real < 24; k++) {
    if (k === 200) real += 3;
    real += 0.05;
    if (k % 2) continue;
    packets.push({ at: real + 0.01 + rnd() * 0.02, m: { t: 'ents', tick: k, list: [{ id: 'w', type: 'npc', p: [1.8 * k * 0.05, 60, 0], yaw: 0, anim: 'walk' }] } });
  }
  let pi = 0, last = 0, prev = null, minRate = 1;
  const v = [];
  while (NOW < 24) {
    NOW += 1 / 60;
    while (pi < packets.length && packets[pi].at <= NOW) E.onSnapshot(packets[pi++].m);
    E.update(Math.min(0.1, NOW - last), cam); const rdt = NOW - last; last = NOW;
    const ew = E.map.get('w');
    if (!ew || !ew.pos) continue;
    const x = ew.pos[0];
    if (prev !== null && NOW > 14) { v.push((x - prev) / rdt); minRate = Math.min(minRate, E.rate); }
    prev = x;
  }
  const mu = v.reduce((a, b) => a + b, 0) / v.length;
  out.stall = { mean: +mu.toFixed(3), cv: +(Math.sqrt(v.reduce((a, b) => a + (b - mu) ** 2, 0) / v.length) / mu).toFixed(3), minRate: +minRate.toFixed(3) };
} catch (e) { out.stallError = String(e.stack || e); }

// a janky browser (a 1-2 s frame every few seconds, messages read only between frames) and a link that holds the
// snapshots back for 2.5 s now and then, then delivers them all at once: the learnt rate stays near the server's (it
// went down to 0.4-0.6 in the browser probe - slow motion, then the clock jumping on)
try {
  const jank = (rate, stall, hold) => {
    NOW = 0; seed = 11;
    const E = new Entities(mkGame());
    E.labels = new El();
    E.onApps({ w: { who: 'w' } });
    const packets = [];
    for (let k = 0, real = 0; real < 60; k++) {
      real += 0.05 / rate * (0.8 + rnd() * 0.4);
      if (k % 2) continue;
      let at = real + 0.01 + rnd() * 0.03;
      if (hold) { const h0 = Math.floor(at / 8) * 8 + 4; if (at > h0 && at < h0 + hold) at = h0 + hold; }
      packets.push({ at, m: { t: 'ents', tick: k, list: [{ id: 'w', type: 'npc', p: [1.8 * k * 0.05, 60, 0], yaw: 0, anim: 'walk' }] } });
    }
    let pi = 0, next = 4, lo = 9, hi = 0;
    while (NOW < 60) {
      let fd = 0.06 * (0.7 + rnd() * 0.6);
      if (stall && NOW > next) { fd = stall * (0.6 + rnd() * 0.8); next += 5 * (0.6 + rnd() * 0.8); }
      NOW += fd;
      while (pi < packets.length && packets[pi].at <= NOW) E.onSnapshot(packets[pi++].m);
      E.update(Math.min(0.1, fd), cam);
      if (NOW > 10) { lo = Math.min(lo, E.rate); hi = Math.max(hi, E.rate); }
    }
    return [+lo.toFixed(3), +hi.toFixed(3)];
  };
  out.jank = { frames90: jank(0.9, 1.5, 0), frames100: jank(1, 2, 0), hold90: jank(0.9, 0, 2.5), hold100: jank(1, 0, 2.5) };
} catch (e) { out.jankError = String(e.stack || e); }

// the predicted item lands where the server's does: on the top of a bottom slab, on a full block, after a long fall
try {
  const { ItemSim } = await import('./entities.mjs');
  shapes.setup([{ name: 'air', shape: 'none' }, { name: 'stone', shape: 'cube', solid: true }, { name: 'slab', shape: 'slab', solid: true }]);
  const world = (top) => ({ get: (x, y) => (y < 59 ? 1 : y === 59 ? top : 0), getMeta: () => 0 });
  const fly = (w, p, vel) => { const it = new ItemSim(p, vel, w); for (let i = 0; i < 200 && !it.rest; i++) it.advance(w, 0.05); return it; };
  out.sim = { slab: fly(world(2), [0.5, 61.4, 0.5], [1, 2.5, 0]).p[1], block: fly(world(1), [0.5, 61.4, 0.5], [1, 2.5, 0]).p[1],
    far: fly(world(1), [0.5, 120, 0.5], [0, 0, 0]).p[1] };
  shapes.setup([{ name: 'air', shape: 'none' }, { name: 'stone', shape: 'cube', solid: true }]);
} catch (e) { out.simError = String(e.stack || e); }

// models: thirty looks in one message are built a few per frame, nearest first; a changed look keeps the old body
// drawn until the new one is built; a person far off is animated by all the time gone by
try {
  NOW = 100;
  globalThis.__built = [];
  const E = new Entities(mkGame());
  E.labels = new El();
  const list = Array.from({ length: 30 }, (_, i) => ({ id: 'p' + i, type: 'npc', p: [2 + (29 - i) * 1.5, 60, 2], yaw: 0, anim: 'idle' }));
  list.push({ id: 'far', type: 'npc', p: [80, 60, 80], yaw: 0, anim: 'walk' });
  let k = 0;
  const snap = () => { E.onSnapshot({ t: 'ents', tick: k, list }); k += 2; };
  snap(); NOW += 0.016; E.update(0.016, cam);              // (distances known)
  const looks = {}; for (const s of list) looks[s.id] = { who: s.id };
  E.onApps(looks);
  const afterMsg = globalThis.__built.length;
  const perFrame = [];
  let frames = 0;
  while (frames < 40 && [...E.map.values()].some((e) => !e.model)) {
    const n0 = globalThis.__built.length;
    NOW += 0.016; E.update(0.016, cam); frames++;
    perFrame.push(globalThis.__built.length - n0);
    if (frames % 6 === 0) snap();
  }
  const order = globalThis.__built.slice(0, 5);
  // p29 (the nearest) gets a new look: its old body stays until the new one is built
  const e29 = E.map.get('p29'), old = e29.model;
  E.onApps({ p29: { who: 'p29b' } });
  const keptOld = e29.model === old;
  NOW += 0.016; E.update(0.016, cam);
  const rebuilt = e29.model !== old && e29.model && e29.model.app.who === 'p29b';
  // three seconds of frames: the far person's walk cycle is given all of that time
  const far = E.map.get('far'), t0 = far.model.animT;
  for (let f = 0; f < 180; f++) { NOW += 1 / 60; E.update(1 / 60, cam); if (f % 6 === 0) snap(); }
  out.models = { afterMsg, maxPerFrame: Math.max(...perFrame), frames, allBuilt: [...E.map.values()].every((e) => e.model), order, keptOld, rebuilt,
    farAnim: +(far.model.animT - t0).toFixed(3) };
} catch (e) { out.modelsError = String(e.stack || e); }

// a drop that never comes (nothing was in the hand after all): the predicted item vanishes
try {
  NOW = 0;
  const E = new Entities(mkGame());
  E.labels = new El();
  E.onSnapshot({ t: 'ents', tick: 0, list: [] });
  E.predictDrop({ k: 'apple' }, 1);
  const shown = E.ghosts.length === 1 && E.ghosts[0].mesh.parent === E.group;
  for (let f = 0; f < 120; f++) { NOW += 1 / 60; if (f % 6 === 5) E.onSnapshot({ t: 'ents', tick: 2 + f / 3, list: [] }); E.update(1 / 60, cam); }
  out.noDrop = { shown, left: E.ghosts.length, inScene: E.group.children.length };
} catch (e) { out.noDropError = String(e.stack || e); }

// Q, and then the browser stalls for 2 s (a busy machine): the snapshots that came meanwhile - the server's item among
// them - are read after the stall, and the server's item takes over the prediction (it is not thrown a second time)
try {
  NOW = 0;
  const E = new Entities(mkGame());
  E.labels = new El();
  for (let k = 0; k < 40; k += 2) { NOW += 0.1; E.onSnapshot({ t: 'ents', tick: k, list: [] }); NOW += 0.016; E.update(0.016, cam); }
  E.predictDrop({ k: 'stick' }, 1);
  NOW += 0.016; E.update(0.016, cam);
  const g = E.ghosts[0];
  NOW += 2.0;                                              // the stall; then the queued snapshots, then a frame
  const sim = serverItem(g.sim.p0, [0, 2.5, 0]);
  for (let k = 40; k < 60; k += 2) { sim.step(); sim.step(); E.onSnapshot({ t: 'ents', tick: k, list: [sim.snap()] }); }
  E.update(0.1, cam);
  const ei = E.map.get('i1');
  out.stallDrop = { claimed: !!(ei && ei.ghost === g), y: ei && ei.pos ? +ei.pos[1].toFixed(3) : null, ghostY: +g.sim.at()[1].toFixed(3) };
} catch (e) { out.stallDropError = String(e.stack || e); }
console.log(JSON.stringify(out));
"""


def main():
    t0 = time.time()
    node = shutil.which("node")
    if not node:
        print("     (Node.js not installed: nothing to run)")
        return 0
    tmp = tempfile.mkdtemp(prefix="motion_client_")
    try:
        three = os.path.join(ROOT, "web", "lib", "three.module.min.js").replace("\\", "/")
        for name in sorted(f[:-3] for f in os.listdir(os.path.join(ROOT, "web", "js")) if f.endswith(".js")):
            with open(os.path.join(ROOT, "web", "js", name + ".js"), "r", encoding="utf-8") as f:
                txt = re.sub(r"from '\./([a-z_]+)\.js'", r"from './\1.mjs'", f.read())
            with open(os.path.join(tmp, name + ".mjs"), "w", encoding="utf-8") as f:
                f.write(txt.replace("from 'three'", "from 'file://%s'" % three))
        with open(os.path.join(tmp, "models.mjs"), "w", encoding="utf-8") as f:
            f.write(MODELS_STUB.replace("from 'three'", "from 'file://%s'" % three))
        with open(os.path.join(tmp, "run.mjs"), "w", encoding="utf-8") as f:
            f.write(RUN_JS.replace("import('three')", "import('file://%s')" % three))
        r = subprocess.run([node, os.path.join(tmp, "run.mjs")], capture_output=True, text=True, timeout=180, cwd=tmp)
        try:
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            check(False, "the browser code ran in Node (%s)" % (r.stderr.strip()[-800:] or r.stdout.strip()[-800:]))
            return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    if res.get("motionError"):
        check(False, "entities.js ran (%s)" % res["motionError"][:800])
    else:
        s60, s9, r60 = res["slow60"], res["slow9"], res["real60"]
        check(abs(s60["rateEst"] - 0.86) < 0.03 and abs(r60["rateEst"] - 1) < 0.03,
              "the render clock learns how fast the server's game time runs (%.3f at 86%%, %.3f at real time)" % (s60["rateEst"], r60["rateEst"]))
        for name, R, cv in (("86%, 60 fps", s60, 0.1), ("86%, 9 fps with 400 ms frames", s9, 0.15), ("real time, 60 fps", r60, 0.1)):
            check(R["near"] / R["frames"] < 0.02 and R["ext"] / R["frames"] < 0.1,
                  "%s: drawn inside the snapshots - past the newest one in %d of %d frames, near the cap in %d"
                  % (name, R["ext"], R["frames"], R["near"]))
            check(R["cv"] < cv, "%s: the walker is drawn at an even speed (spread %.3f, mean %.2f m/s)" % (name, R["cv"], R["mean"]))
            check(R["slide"] == 0 and R["idleLegs"] == 0,
                  "%s: legs move when the body does - no slide with still legs (%d), nobody walks on the spot (%d)"
                  % (name, R["slide"], R["idleLegs"]))
            check(R["ups"] == 0 and R["holds"] == 0 and R["back"] == 0 and abs(R["rest"] - R["serverRest"][1]) < 0.02,
                  "%s: a thrown item falls smoothly - never up again (%d), never hangs (%d), never back (%d), lands where the "
                  "server has it (%.3f / %.3f)" % (name, R["ups"], R["holds"], R["back"], R["rest"], R["serverRest"][1]))
        for name, P in (("86%, 60 fps", res["predict"]), ("real time, 9 fps", res["predict9"])):
            check(P["ghostAtKey"] and P["claimed"],
                  "Q (%s): the item leaves the hand at once and the server's item takes it over (%d frames before)" % (name, P["gfr"]))
            check(P["ups"] == 0 and P["back"] == 0 and abs(P["rest"] - P["serverRest"][1]) < 0.02 and abs(P["restX"] - P["serverRest"][0]) < 0.05
                  and P["ghostsLeft"] == 0,
                  "Q (%s): no jump up or back at the handover, and it ends where the server has it (%.3f,%.3f / %.3f,%.3f)"
                  % (name, P["restX"], P["rest"], P["serverRest"][0], P["serverRest"][1]))
    if res.get("lateError"):
        check(False, "late snapshot run (%s)" % res["lateError"][:800])
    else:
        la = res["late"]
        check(la["maxStep"] < 0.1 and la["maxStep"] < la["over"] / 3 and abs(la["end"] - la["x0"]) < 0.01,
              "a stalled server whose walker turns out to have stopped: blended back, no jump (largest step %.3f m, carried on "
              "%.2f m, ends %.3f from the truth)" % (la["maxStep"], la["over"], la["end"] - la["x0"]))
    if res.get("stallError"):
        check(False, "stall run (%s)" % res["stallError"][:800])
    else:
        st = res["stall"]
        check(abs(st["mean"] - 1.8) < 0.05 and st["cv"] < 0.1 and st["minRate"] > 0.95,
              "a 3 s stall of the server: from a second after it the walker is drawn at its own speed again (%.2f m/s, "
              "spread %.3f) and the clock keeps the server's rate (lowest %.3f)" % (st["mean"], st["cv"], st["minRate"]))
    if res.get("jankError"):
        check(False, "janky browser run (%s)" % res["jankError"][:800])
    else:
        jk = res["jank"]
        ok = all(abs(v - r) < 0.06 for key, r in (("frames90", 0.9), ("frames100", 1), ("hold90", 0.9), ("hold100", 1)) for v in jk[key])
        check(ok, "a janky browser (1-2 s frames) or snapshots held back 2.5 s then all at once: the learnt rate stays near "
              "the server's (lowest, highest: %s)" % jk)
    if res.get("simError"):
        check(False, "item landing run (%s)" % res["simError"][:800])
    else:
        sm = res["sim"]
        check(abs(sm["slab"] - 59.501) < 1e-6 and abs(sm["block"] - 60.001) < 1e-6 and abs(sm["far"] - 60.001) < 1e-6,
              "a predicted drop lands where the server's does: on a slab's top %.3f, a block's %.3f, after a long fall %.3f"
              % (sm["slab"], sm["block"], sm["far"]))
    if res.get("modelsError"):
        check(False, "models run (%s)" % res["modelsError"][:800])
    else:
        m = res["models"]
        check(m["afterMsg"] == 0 and m["maxPerFrame"] <= 3 and m["allBuilt"] and m["frames"] <= 16,
              "thirty looks in one message: no model built there and then, at most %d a frame, all of them in %d frames"
              % (m["maxPerFrame"], m["frames"]))
        check(m["order"][:3] == ["p29", "p28", "p27"], "... the nearest first (%s)" % m["order"])
        check(m["keptOld"] and m["rebuilt"], "a changed look keeps the old body drawn until the new one is built")
        check(abs(m["farAnim"] - 3.0) < 0.1, "a person far off is animated by all the time gone by (%.2f s of 3)" % m["farAnim"])
    if res.get("stallDropError"):
        check(False, "stalled-browser drop run (%s)" % res["stallDropError"][:800])
    else:
        sd = res["stallDrop"]
        check(sd["claimed"] and sd["y"] == sd["ghostY"],
              "Q, then the browser stalls 2 s: the server's item read after the stall takes over the prediction, no second "
              "throw from the hand (%s)" % sd)
    if res.get("noDropError"):
        check(False, "no-drop run (%s)" % res["noDropError"][:800])
    else:
        nd = res["noDrop"]
        check(nd["shown"] and nd["left"] == 0 and nd["inScene"] == 0, "a drop that never comes: the predicted item vanishes (%s)" % nd)
    print(("\n%d FAILED" % len(FAILS) if FAILS else "\nALL OK") + " in %.0fs" % (time.time() - t0))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
