"""Placing blocks and picking things up, checked on the server:

  * a block goes right under your feet the moment they clear its cell (feet at y + 1.0: placed; y + 0.85: refused) -
    jumping and placing below you builds a pillar - using the position the client sends with the request (a wild
    one is ignored), never into your own body (standing or crouched, the real box: 0.3 half-width) nor into a person;
  * bridging works: crouched at the edge of a block, a block goes in beside and below your feet;
  * normal placement still works: against a wall and under a ceiling, slabs (bottom and top half), stairs, a door
    (two blocks), a bed (two blocks), a torch on a wall;
  * a place or a dig the server refuses is answered with what really is in that cell (the browser has drawn the
    block already), and a refused place never costs the block;
  * a dropped item that is picked up is gone from every later snapshot (and a 'pickup' is broadcast at once);
    picking up part of a stack sends the new inventory; with no room at all the item stays and the player is told
    their pack is full (not every tick);
  * a NaN in a message goes out as null - the browser's JSON.parse would drop the whole message (one bad number in an
    entity snapshot would freeze every person, animal and item on screen).

In the browser's own code, run in Node (skipped without Node.js):

  * a jump rises 1.25 blocks or more at any frame rate (the old Euler step reached 1.02 at 10 fps, 1.13 at 30);
  * the real player.js, holding jump and the use button while looking down, builds a pillar of eight and stands on
    top of it - at 60, 20 and 8 frames a second, with the server's answer late;
  * entities.js: a dropped item that leaves the snapshot is gone from the scene even when freeing another model
    fails, a 'pickup' takes it away at once, and things on the ground never catch the crosshair.

    python tests/test_placement.py [seed]
"""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

FAILS = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


class FakeWS:
    def __init__(self):
        self.out = []
        self.texts = []

    def send_json(self, m):
        self.out.append(m)

    def send_text(self, t):
        self.texts.append(t)
        self.out.append(json.loads(t))


def strict(text):
    def bad(c):
        raise ValueError("non-standard JSON constant " + c)
    return json.loads(text, parse_constant=bad)


# the parts of the browser that are not drawing, with a stand-in for the 3D models (they need a canvas)
MODELS_STUB = r"""
import * as THREE from 'three';
export function makeItemMesh(inst, size = 0.4) {
  const g = new THREE.Group();
  const m = new THREE.Mesh(new THREE.BoxGeometry(size, size, size), new THREE.MeshBasicMaterial());
  if (inst.k === 'boom') m.geometry.dispose = () => { throw new Error('this model will not be freed'); };
  g.add(m);
  return g;
}
class Stub { constructor(s) { this.group = new THREE.Group(); this.coatKey = s && s.coat; this.sizeKey = (s && s.size) || 1; }
  update() {} setLight() {} dispose() { if (this.group.parent) this.group.parent.remove(this.group); } }
export class HumanModel extends Stub {}
export class CreatureModel extends Stub {}
export function setPersonOptions() {}
export function shadedMaterial() { return new THREE.MeshBasicMaterial(); }
"""

# the way a log and a slab lie, by the face looked at and the height the crosshair met it (block, face, hit y - cell y):
# drawn at once by the browser (player._predictPlace), laid by the server (session.place_block) - the two must agree
PREDICT = [["log_oak", f, 0.5] for f in range(6)] + [["slab_stone", 2, 0.7], ["slab_stone", 2, 0.3], ["slab_stone", 1, 0.0],
                                                     ["slab_stone", 0, 1.0], ["slab_stone", 4, 0.55], ["slab_stone", 5, 0.45]]

CLIENT_JS = r"""
import fs from 'fs';
let NOW = 0;                                  // the page's clock, driven here
Object.defineProperty(globalThis, 'performance', { value: { now: () => NOW * 1000 }, configurable: true, writable: true });
const el = () => ({ style: {}, className: '', children: [], appendChild(c) { this.children.push(c); return c; }, remove() {}, addEventListener() {},
  setAttribute() {}, getContext: () => ({ fillRect() {}, translate() {}, rotate() {}, strokeRect() {} }), width: 16, height: 16 });
globalThis.document = { createElement: el, createTextNode: (t) => ({ t }), getElementById: () => el() };
globalThis.Node = class {};
globalThis.window = { innerWidth: 800, innerHeight: 600 };
const reg = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const THREE = await import('three');
const { setup } = await import('./shapes.mjs');
setup(reg.blocks);
const P = await import('./physics.mjs');
const { World, VOL } = await import('./world.mjs');
const { Player } = await import('./player.mjs');
const { Entities } = await import('./entities.mjs');
const id = Object.fromEntries(reg.blocks.map((b) => [b.name, b.id]));
const out = {};

// ---- the jump at different frame rates, stepped the way player.js steps it
const flat = { get: (x, y, z) => (y < 10 ? id.stone : 0), getMeta: () => 0 };
out.apex = {};
for (const fps of [8, 10, 20, 30, 60, 144]) {
  const dt = Math.min(0.1, 1 / fps);
  let pos = [0.5, 10, 0.5], vel = [0, 8.1, 0], top = 10;
  for (let f = 0; f < 100; f++) {
    const steps = Math.max(1, Math.ceil(Math.hypot(vel[0], vel[1], vel[2]) * dt / 0.3));
    let r;
    for (let i = 0; i < steps; i++) { r = P.moveEntity(flat, pos, vel, dt / steps, P.W_HALF, P.STAND_H, 0.6, true, 1); pos = r.pos; vel = r.vel; }
    top = Math.max(top, pos[1]);
    if (r.onGround && f > 1) break;
  }
  out.apex[fps] = Math.round((top - 10) * 1000) / 1000;
}

// ---- a pillar: the real player, jump and use held, looking straight down; a stand-in server answers each request
function stoneWorld() {
  const w = new World({});
  for (let cx = -1; cx <= 1; cx++) for (let cz = -1; cz <= 1; cz++) {
    const buf = new ArrayBuffer(20 + VOL * 3), dv = new DataView(buf);
    'SWC1'.split('').forEach((ch, i) => dv.setUint8(i, ch.charCodeAt(0)));
    dv.setInt32(4, cx, true); dv.setInt32(8, cz, true); dv.setUint32(12, 1, true); dv.setUint32(16, 0, true);
    const ids = new Uint16Array(buf, 20, VOL);
    for (let i = 0; i < 256; i++) for (let y = 0; y < 60; y++) ids[i * 128 + y] = id.stone;
    w._ingest(cx, cz, buf);
  }
  return w;
}
function pillar(fps, delay) {
  NOW = 100;
  const w = stoneWorld();
  const keys = { jump: ['Space', ''], use: ['Mouse2', 'KeyF'], interact: ['KeyE', 'Mouse2'], attack: ['Mouse0', ''], crouch: ['KeyC', ''] };
  const input = { keys, down: new Set(['Space', 'KeyF']), pressed: new Set(['Space', 'KeyF']), locked: true,
    isDown(a) { const k = keys[a]; return !!k && k.some((c) => c && this.down.has(c)); },
    wasPressed(a) { const k = keys[a]; return !!k && k.some((c) => c && this.pressed.has(c)); },
    consumeMouse: () => [0, 0], consumeWheel: () => 0 };
  const srv = { pos: null, crouch: false, queue: [], placed: 0, refused: 0, cells: new Map() };
  const sget = (x, y, z) => srv.cells.get(x + ',' + y + ',' + z) ?? (y < 60 ? id.stone : 0);
  const game = { world: w, reg, input, scene: new THREE.Scene(), settings: { controls: {}, gameplay: {} }, hud: {}, admin: { active: false },
    ui: { isOpen: () => false, breakProgress() {}, notify() {} }, entities: { pick: () => null, map: new Map() }, audio: null, selectHotbar() {},
    inv: { slots: [{ k: 'b:cobblestone', n: 64 }], hotbar: 0 },
    link: { send(m) { if (m.t === 'input') { srv.pos = m.p; srv.crouch = m.crouch; } else if (m.t === 'place') srv.queue.push({ m, at: NOW + delay }); } } };
  const p = new Player(game);
  p.init(new THREE.PerspectiveCamera(70, 1, 0.05, 100));
  p.ready = true;
  p.setPos([8.5, 60, 8.5]);
  p.pitch = -1.55;                            // looking (as far as you can) straight down
  const dt = 1 / fps;
  let top = 60;
  for (let f = 0; f < fps * 10; f++) {
    if (f === fps * 8) input.down.clear();    // let go after eight seconds and land
    NOW += dt;
    p.update(Math.min(0.1, dt));
    input.pressed.clear();
    top = Math.max(top, p.pos[1]);
    // the stand-in server: what sentient/sim/session.py place_block decides for the player
    while (srv.queue.length && srv.queue[0].at <= NOW) {
      const { m } = srv.queue.shift();
      const q = m.pos && Math.hypot(m.pos[0] - srv.pos[0], m.pos[1] - srv.pos[1], m.pos[2] - srv.pos[2]) <= 1.5 ? m.pos : srv.pos;
      const h = srv.crouch ? 1.5 : 1.8, r = 0.79;
      const inside = Math.abs(m.x + 0.5 - q[0]) < r && Math.abs(m.z + 0.5 - q[2]) < r && q[1] < m.y + 0.99 && q[1] + h > m.y + 0.01;
      if (sget(m.x, m.y, m.z) === 0 && !inside) { srv.cells.set(m.x + ',' + m.y + ',' + m.z, id.cobblestone); w.set(m.x, m.y, m.z, id.cobblestone, 0); srv.placed++; }
      else { w.set(m.x, m.y, m.z, sget(m.x, m.y, m.z), 0); srv.refused++; }
    }
  }
  let column = 0;
  while (sget(8, 60 + column, 8) === id.cobblestone) column++;
  return { fps, delay, rose: Math.round((p.pos[1] - 60) * 100) / 100, column, placed: srv.placed, refused: srv.refused, onTop: p.onGround };
}
try { out.pillars = [pillar(60, 0.03), pillar(20, 0.1), pillar(8, 0.06), pillar(60, 0.2)]; } catch (e) { out.pillarError = String(e.stack || e); }

// ---- the player on stone (feet at y 60), holding what `slots` hold; a stand-in server lays whatever is asked for in air
function standing(slots) {
  NOW = 300;
  const w = stoneWorld();
  const keys = { jump: ['Space', ''], use: ['Mouse2', 'KeyF'], interact: ['KeyE', 'Mouse2'], attack: ['Mouse0', ''], crouch: ['KeyC', ''] };
  const input = { keys, down: new Set(), pressed: new Set(), locked: true,
    isDown(a) { const k = keys[a]; return !!k && k.some((c) => c && this.down.has(c)); },
    wasPressed(a) { const k = keys[a]; return !!k && k.some((c) => c && this.pressed.has(c)); },
    consumeMouse: () => [0, 0], consumeWheel: () => 0 };
  const sent = [];
  const game = { world: w, reg, input, scene: new THREE.Scene(), settings: { controls: {}, gameplay: {} }, hud: {}, admin: { active: false },
    ui: { isOpen: () => false, breakProgress() {}, notify() {} }, entities: { pick: () => null, map: new Map() }, audio: null, selectHotbar() {},
    inv: { slots, hotbar: 0 },
    link: { send(m) {
      sent.push(m);
      const held = slots[game.inv.hotbar], b = held && reg.items[held.k] && reg.items[held.k].block;
      if (m.t === 'place' && b && w.get(m.x, m.y, m.z) === 0) w.set(m.x, m.y, m.z, b, 0);
    } } };
  const p = new Player(game);
  p.init(new THREE.PerspectiveCamera(70, 1, 0.05, 100));
  p.ready = true;
  p.setPos([8.5, 60, 8.5]);
  p.pitch = -1.55;
  return { p, w, game, input, sent };
}
try {
  // a block waiting for your feet to clear its cell, and the hand changes meanwhile (bread now): it is dropped - the
  // bread is not "placed" - and with the block still in hand it goes down
  const down = { x: 8, y: 59, z: 8, face: 1, point: [8.5, 60, 8.5] };
  const a = standing([{ k: 'b:cobblestone', n: 9 }, { k: 'bread', n: 3 }]);
  a.p._requestPlace(down, reg.items['b:cobblestone']);
  const waited = !!a.p.placeQ;
  a.game.inv.hotbar = 1;
  a.p.pos[1] = 61.3;                                // (up in a jump: the cell is clear)
  a.p._flushPlace(0.05);
  const b = standing([{ k: 'b:cobblestone', n: 9 }, { k: 'bread', n: 3 }]);
  b.p._requestPlace(down, reg.items['b:cobblestone']);
  b.p.pos[1] = 61.3;
  b.p._flushPlace(0.05);
  out.handChanged = { waited, sent: a.sent.filter((m) => m.t === 'place').length, left: !!a.p.placeQ,
    control: b.sent.filter((m) => m.t === 'place').length };
  // use held down with a torch, looking at the ground: one torch (it takes no cell to stand in, so it goes in the cell
  // you stand in at once - and must not be followed by more against it); with a block, the pillar above repeats
  const c = standing([{ k: 'b:torch', n: 9 }]);
  for (let f = 0; f < 10; f++) { NOW += 1 / 60; c.p.update(1 / 60); }          // (the crosshair finds the ground first)
  c.input.down.add('KeyF'); c.input.pressed.add('KeyF');
  for (let f = 0; f < 90; f++) { NOW += 1 / 60; c.p.update(1 / 60); c.input.pressed.clear(); }
  out.torchHeld = c.sent.filter((m) => m.t === 'place').length;
  // (and the same with a block in hand, looking at the side of a wall: it does go on placing)
  const e = standing([{ k: 'b:cobblestone', n: 9 }]);
  for (let x = 4; x <= 12; x++) for (let y = 60; y <= 63; y++) for (let z = 12; z <= 13; z++) e.w.set(x, y, z, id.stone, 0);
  e.p.pitch = -0.2; e.p.yaw = Math.PI;                                          // (facing +z, at the wall 3 blocks off)
  for (let f = 0; f < 10; f++) { NOW += 1 / 60; e.p.update(1 / 60); }
  e.input.down.add('KeyF'); e.input.pressed.add('KeyF');
  for (let f = 0; f < 90; f++) { NOW += 1 / 60; e.p.update(1 / 60); e.input.pressed.clear(); }
  out.blockHeld = e.sent.filter((m) => m.t === 'place').length;
  // the way a log and a slab are drawn at once is the way the server lays them (the Python side compares)
  const d = standing([{ k: 'b:cobblestone', n: 9 }]);
  out.predicted = [];
  for (const [i, c_] of PREDICT.entries()) {
    const x = 2 + i, y = 61, z = 2;
    d.p._predictPlace({ x, y, z, face: c_[1], hit: [x + 0.5, y + c_[2], z + 0.5], bid: id[c_[0]] });
    out.predicted.push([d.w.get(x, y, z) === id[c_[0]], d.w.getMeta(x, y, z)]);
  }
} catch (e) { out.playerError = String(e.stack || e); }

// ---- entities: things leaving the snapshot leave the scene, whatever happens while freeing their models
// (snapshots arrive through the link, whose emitter catches and logs a handler's exception - as here)
try {
NOW = 50;
const E = new Entities({ link: { send() {} }, world: { lightAt: () => [15, 0], get: () => 0, getMeta: () => 0 }, env: { daylight: 1 }, settings: { gameplay: {} } });
E.labels = el();
const scene = new THREE.Scene();
scene.add(E.group);
const cam = new THREE.PerspectiveCamera(70, 1, 0.05, 100);
cam.position.set(0, 61.6, 0); cam.updateMatrixWorld();
const item = (iid, k, x, z) => ({ id: iid, type: 'item', k, n: 1, p: [x, 60, z] });
const drawn = () => E.group.children.filter((o) => o.children.length).length;
const errs = []; const ce = console.error; console.error = (...a) => errs.push(a.join(' '));
const snap = (m) => { try { E.onSnapshot(m); } catch (e) { errs.push(String(e)); } };
snap({ tick: 10, list: [item('i1', 'b:dirt', 1, 1), item('i2', 'boom', 2, 2), item('i3', 'b:dirt', 3, 3), item('i4', 'b:dirt', 4, 4)] });
NOW += 0.05; E.update(0.05, cam);
out.drawnBefore = drawn();
snap({ tick: 12, list: [item('i3', 'b:dirt', 3, 3)] });
snap({ tick: 14, list: [item('i3', 'b:dirt', 3, 3)] });       // and the next one
out.leftAfter = [...E.map.keys()];
out.groupAfter = E.group.children.length;
out.disposeErrorLogged = errs.length > 0;
if (E.forget) E.forget('i3');                  // what game.js does on a 'pickup'
out.afterPickup = [...E.map.keys()].filter((k) => k === 'i3').length;
snap({ tick: 16, list: [item('i5', 'b:dirt', 0, -2), { id: 'n1', type: 'npc', p: [0, 60, -4], yaw: 0, v: 0 }] });
NOW += 0.05; E.update(0.05, cam);
const hit = E.pick(new THREE.Vector3(0, 60.2, 0), new THREE.Vector3(0, 0, -1), 8);
out.picked = hit ? hit.e.id : null;
console.error = ce;
} catch (e) { out.entitiesError = String(e.stack || e); }
console.log(JSON.stringify(out));
"""


def node_check(laid=None):
    """laid: the server's metas for the PREDICT cases (None: not compared)."""
    node = shutil.which("node")
    if not node:
        print("     (Node.js not installed: the browser checks are skipped)")
        return
    import re
    from sentient.world import blocks as B
    from sentient.items import items as I
    tmp = tempfile.mkdtemp(prefix="placement_js_")
    try:
        three = os.path.join(ROOT, "web", "lib", "three.module.min.js").replace("\\", "/")
        # every client module (only those the run imports are loaded; models.js is the stub below)
        for name in sorted(f[:-3] for f in os.listdir(os.path.join(ROOT, "web", "js")) if f.endswith(".js")):
            with open(os.path.join(ROOT, "web", "js", name + ".js"), "r", encoding="utf-8") as f:
                txt = re.sub(r"from '\./([a-z_]+)\.js'", r"from './\1.mjs'", f.read())
            with open(os.path.join(tmp, name + ".mjs"), "w", encoding="utf-8") as f:
                f.write(txt.replace("from 'three'", "from 'file://%s'" % three))
        with open(os.path.join(tmp, "models.mjs"), "w", encoding="utf-8") as f:
            f.write(MODELS_STUB.replace("from 'three'", "from 'file://%s'" % three))
        with open(os.path.join(tmp, "run.mjs"), "w", encoding="utf-8") as f:
            f.write(CLIENT_JS.replace("import('three')", "import('file://%s')" % three)
                    .replace("const out = {};", "const out = {};\nconst PREDICT = %s;" % json.dumps(PREDICT)))
        items = {k: {"block": I.get(k).get("block"), "name": I.get(k)["name"], "sprite": {"t": "block"}}
                 for k in ("b:cobblestone", "b:dirt", "b:torch", "bread")}
        with open(os.path.join(tmp, "reg.json"), "w", encoding="utf-8") as f:
            json.dump({"blocks": B.client_registry(), "items": items}, f)
        r = subprocess.run([node, os.path.join(tmp, "run.mjs"), os.path.join(tmp, "reg.json")], capture_output=True, text=True, timeout=180, cwd=tmp)
        try:
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            check(False, "the browser code ran in Node (%s)" % (r.stderr.strip()[-600:] or r.stdout.strip()[-600:]))
            return
        apex = res["apex"]
        check(all(v >= 1.25 for v in apex.values()), "a jump rises at least 1.25 blocks at any frame rate (fps: apex %s)" % apex)
        if res.get("pillarError") or res.get("entitiesError"):
            check(False, "the browser code ran in Node (%s)" % (res.get("pillarError") or res.get("entitiesError"))[:600])
        for pl in res.get("pillars", []):
            check(pl["column"] >= 8 and abs(pl["rose"] - pl["column"]) < 0.01 and pl["onTop"],
                  "holding jump and use while looking down builds a pillar and stands on it (%d fps, server %d ms late): "
                  "%d blocks high, risen %.2f, %d placed, %d refused" % (pl["fps"], pl["delay"] * 1000, pl["column"], pl["rose"], pl["placed"], pl["refused"]))
        if res.get("playerError"):
            check(False, "the player's placing ran in Node (%s)" % res["playerError"][:600])
        else:
            hc = res["handChanged"]
            check(hc["waited"] and hc["sent"] == 0 and not hc["left"] and hc["control"] == 1,
                  "a block waiting for your feet to clear its cell is dropped if the hand changed meanwhile (%d sent; with the "
                  "block still in hand: %d)" % (hc["sent"], hc["control"]))
            check(res["torchHeld"] == 1 and res["blockHeld"] >= 2,
                  "use held down with a torch puts one torch, not more against it (%d); with a block it goes on placing (%d)"
                  % (res["torchHeld"], res["blockHeld"]))
            pred = res["predicted"]
            check(all(ok for ok, _ in pred) and (laid is None or [m for _, m in pred] == laid),
                  "a log and a slab are drawn at once the way the server lays them (browser %s, server %s)"
                  % ([m for _, m in pred], laid))
        if "drawnBefore" not in res:
            return
        check(res["drawnBefore"] == 4, "four dropped items are drawn (%d)" % res["drawnBefore"])
        check(res["leftAfter"] == ["i3"] and res["groupAfter"] == 1,
              "three leave the snapshot - one of them failing to free its model - and all three leave the scene (%s, %d drawn)"
              % (res["leftAfter"], res["groupAfter"]))
        check(res["disposeErrorLogged"], "the failure is logged, not swallowed")
        check(res["afterPickup"] == 0, "a 'pickup' takes the item away at once")
        check(res["picked"] == "n1", "an item on the ground between the crosshair and a person doesn't catch the crosshair (picked %s)" % res["picked"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 777
    from sentient.app import App
    from sentient.items import items as I
    from sentient.world import blocks as B
    from sentient.net.websocket import dumps
    data = tempfile.mkdtemp(prefix="placement_")
    t0 = time.time()
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Placement", "seed": seed, "size": 2048})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s = app.session
        s.stop()
        ws = FakeWS()
        conn = app.connect(ws)
        s._handle(conn, {"t": "join"})
        w, p = s.world, s.player
        cx, cz = int(p.pos[0]) >> 4, int(p.pos[2]) >> 4
        for dx in range(-2, 3):
            for dz in range(-2, 3):
                w.request(cx + dx, cz + dz)
        for dx in range(-2, 3):
            for dz in range(-2, 3):
                w.wait_chunk(cx + dx, cz + dz, 30)
        for _ in range(40):
            s._tick(0.05)
        stone, air = B.bid("stone"), 0

        # a pad in the air above the town: a 9 x 9 stone floor with room above, nobody else up there
        X0, Z0 = int(math.floor(p.pos[0])) - 4, int(math.floor(p.pos[2])) - 4
        Y = min(int(p.pos[1]) + 30, 108)
        for x in range(X0 - 1, X0 + 10):
            for z in range(Z0 - 1, Z0 + 10):
                w.set(x, Y - 1, z, stone, 0, None)
                for y in range(Y, Y + 6):
                    w.set(x, y, z, air, 0, None)
        cxp, czp = X0 + 4, Z0 + 4              # the middle of the pad

        def stand(x, y, z, crouch=False):
            p.pos = [x, y, z]
            p.crouch = crouch

        def hold(key, n=10):
            p.inv.slots[p.hotbar] = I.make(key, n)
            return p.inv.slots[p.hotbar]

        def place(x, y, z, face=1, pos=None, hit=None):
            ws.out.clear()
            m = {"t": "place", "x": x, "y": y, "z": z, "face": face}
            if pos is not None:
                m["pos"] = pos
            if hit is not None:
                m["hit"] = hit
            s._handle(conn, m)
            return w.get(x, y, z)

        def resynced(x, y, z):
            return any(m.get("t") == "blocks" and any(r[:3] == [x, y, z] for r in m["list"]) for m in ws.out)

        # ---- under your own feet, the moment they clear the cell
        held = hold("b:cobblestone", 10)
        cell = (cxp, Y, czp)
        stand(cxp + 0.5, Y + 0.85, czp + 0.5)
        got = place(*cell, pos=list(p.pos))
        check(got == air and held["n"] == 10, "a block is refused while your feet are still in its cell (feet at y + 0.85)")
        check(resynced(*cell), "and the client is told the cell is still empty (it drew the block already)")
        stand(cxp + 0.5, Y + 1.0, czp + 0.5)
        got = place(*cell, pos=list(p.pos))
        check(got == B.bid("cobblestone") and held["n"] == 9, "feet at y + 1.0: the block goes under them")
        # a pillar: jump, place under you, land on it, eight times
        ok = True
        for k in range(1, 9):
            stand(cxp + 0.5, Y + k + 1.02, czp + 0.5)          # top of a jump from the block below
            if place(cxp, Y + k, czp, pos=list(p.pos)) != B.bid("cobblestone"):
                ok = False
        check(ok and held["n"] == 1, "a pillar of eight more, a block under you at the top of every jump (%d left)" % held["n"])
        for k in range(0, 9):
            w.set(cxp, Y + k, czp, air, 0, None)
        # the request's own position is used - unless it is far from the last one known
        held = hold("b:cobblestone", 10)
        stand(cxp + 0.5, Y + 0.3, czp + 0.5)                    # last known: in the cell
        got = place(*cell, pos=[cxp + 0.5, Y + 1.0, czp + 0.5])
        check(got == B.bid("cobblestone"), "the position sent with the request counts (the last 'input' was a moment earlier)")
        w.set(*cell, air, 0, None)
        got = place(*cell, pos=[cxp + 0.5, Y + 6.0, czp + 0.5])
        check(got == air, "a position far from the last one known is ignored (you are still in the cell)")
        # the real box, sideways: 0.3 half-width
        stand(cxp + 1.31, Y, czp + 0.5)                         # 0.01 clear of the cell's side
        check(place(*cell, pos=list(p.pos)) == B.bid("cobblestone"), "a block right beside you goes in (0.3 half-width, not 0.8)")
        w.set(*cell, air, 0, None)
        stand(cxp + 1.2, Y, czp + 0.5)                          # 0.1 into the cell
        check(place(*cell, pos=list(p.pos)) == air, "but not one your body reaches into")
        # head room: standing, the second cell up is your head; crouched on a slab, the block above your head fits
        stand(cxp + 0.5, Y, czp + 0.5)
        check(place(cxp, Y + 1, czp, pos=list(p.pos)) == air, "not into your head")
        w.set(cxp, Y, czp, B.bid("slab_stone"), 0, None)       # standing on a slab: feet at Y + 0.5
        stand(cxp + 0.5, Y + 0.5, czp + 0.5)
        check(place(cxp, Y + 2, czp, pos=list(p.pos)) == air, "standing on a slab, the block above is in your head")
        stand(cxp + 0.5, Y + 0.5, czp + 0.5, crouch=True)
        check(place(cxp, Y + 2, czp, pos=list(p.pos)) == B.bid("cobblestone"), "crouched on it, it fits above you")
        for y in (Y, Y + 2):
            w.set(cxp, y, czp, air, 0, None)
        p.crouch = False
        # bridging: crouched at the edge of the pad, a block beside and below your feet
        edge_x = X0 - 1                                         # the pad's last column; out beyond it is air
        w.set(edge_x - 1, Y - 1, czp, air, 0, None)
        stand(edge_x + 0.2, Y, czp + 0.5, crouch=True)          # over the edge by 0.1
        check(place(edge_x - 1, Y - 1, czp, face=4, pos=list(p.pos)) == B.bid("cobblestone"),
              "bridging: crouched at the edge, a block goes in beside and below your feet")
        p.crouch = False
        # never into a person
        mgr = s.npcs
        n = next((x for x in mgr.active.values() if x.alive), None)
        if n is not None:
            keep = list(n.pos)
            n.pos = [cxp + 2.5, Y, czp + 0.5]
            stand(cxp + 0.5, Y, czp + 3.5)
            got = place(cxp + 2, Y, czp, pos=list(p.pos))
            check(got == air and resynced(cxp + 2, Y, czp), "never into someone standing there (and the client is told)")
            n.pos = keep
        else:
            check(False, "an NPC to stand in the way")
        # reach: refused and answered
        stand(cxp + 0.5, Y, czp + 0.5)
        got = place(cxp + 9, Y, czp, pos=list(p.pos))
        check(got == air and resynced(cxp + 9, Y, czp), "out of reach: refused, and the client is told")
        # an empty hand: nothing to place, the cell is resent
        p.inv.slots[p.hotbar] = None
        place(cxp + 2, Y, czp + 2, pos=list(p.pos))
        check(resynced(cxp + 2, Y, czp + 2), "nothing in hand: the client hears the cell is as it was")

        # ---- normal placement still works
        stand(cxp + 0.5, Y, czp + 0.5)
        held = hold("b:planks_oak", 20)
        check(place(cxp + 2, Y, czp, face=1) == B.bid("planks_oak"), "a block on the floor")
        check(place(cxp + 2, Y + 1, czp, face=1) == B.bid("planks_oak"), "and one on top of it")
        check(place(cxp + 2, Y + 1, czp + 1, face=3) == B.bid("planks_oak"), "against the side of a wall")
        w.set(cxp - 2, Y + 3, czp, stone, 0, None)              # a ceiling block
        check(place(cxp - 2, Y + 2, czp, face=0) == B.bid("planks_oak"), "under a ceiling")
        hold("b:slab_stone", 10)
        got = place(cxp + 3, Y, czp + 3, face=1, hit=[cxp + 3.5, Y, czp + 3.5])
        check(got == B.bid("slab_stone") and w.get_meta(cxp + 3, Y, czp + 3) & 1 == 0, "a slab on the floor is a bottom half")
        got = place(cxp + 3, Y + 1, czp - 3, face=3, hit=[cxp + 3.5, Y + 1.8, czp - 2.0])
        check(got == B.bid("slab_stone") and w.get_meta(cxp + 3, Y + 1, czp - 3) & 1 == 1, "against the top of a wall it is a top half")
        hold("b:stairs_stone", 10)
        check(place(cxp - 3, Y, czp - 3, face=1) == B.bid("stairs_stone"), "stairs")
        hold("b:door_wood", 2)
        got = place(cxp - 3, Y, czp + 2, face=1)
        check(got == B.bid("door_wood") and w.get(cxp - 3, Y + 1, czp + 2) == B.bid("door_wood"), "a door (both halves)")
        hold("b:bed_red", 1)
        p.yaw = 0.0                                             # facing -z: the bed runs north from the foot
        got = place(cxp + 1, Y, czp + 3, face=1)
        nb = sum(1 for dx in (-1, 0, 1) for dz in (-1, 0, 1) if w.get(cxp + 1 + dx, Y, czp + 3 + dz) == B.bid("bed_red"))
        check(got == B.bid("bed_red") and nb == 2, "a bed (both halves)")
        hold("torch", 4)
        w.set(cxp - 4, Y, czp - 4, stone, 0, None)
        got = place(cxp - 4, Y, czp - 3, face=3)
        check(got == B.bid("torch"), "a torch on a wall")
        # creative mode places just the same
        s._handle(conn, {"t": "creative", "on": True})
        hold("b:glass", 3)
        check(place(cxp + 1, Y, czp - 2, face=1) == B.bid("glass"), "in creative mode too")
        s._handle(conn, {"t": "creative", "on": False})

        # ---- a dig the server refuses is answered (the browser stopped drawing that block already)
        far = (cxp + 12, Y - 1, czp)
        w.set(*far, stone, 0, None)
        ws.out.clear()
        s._handle(conn, {"t": "dig", "x": far[0], "y": far[1], "z": far[2]})
        check(w.get(*far) == stone and resynced(*far), "a dig out of reach: the block stays and the client is told")

        # ---- things picked up are gone from every later snapshot
        for x in range(36):
            p.inv.slots[x] = None
        hold("wood_pickaxe", 1)
        stand(cxp + 0.5, Y, czp + 0.5)
        target = (cxp + 3, Y, czp)                               # a stone block on the floor, three away
        w.set(*target, stone, 0, None)
        s._handle(conn, {"t": "dig", "x": target[0], "y": target[1], "z": target[2]})
        drops = [e for e in s.entities.items.values() if math.dist(e.pos, (target[0] + 0.5, target[1] + 0.5, target[2] + 0.5)) < 2]
        check(w.get(*target) == air and drops, "a broken block drops an item (%s)" % [e.item["k"] for e in drops])
        for _ in range(30):
            s._tick(0.05)
        ids = {e.id for e in drops}
        ws.out.clear()
        e0 = drops[0] if drops else None
        if e0 is not None:
            stand(e0.pos[0], Y, e0.pos[2])
        for _ in range(6):
            s._tick(0.05)
        picked = [m for m in ws.out if m.get("t") == "pickup" and m.get("id") in ids]
        later = [m for m in ws.out if m.get("t") == "ents"]
        still = [m["tick"] for m in later if any(x.get("id") in ids for x in m["list"])]
        check(bool(picked) and not (ids & set(s.entities.items)), "walking over it picks it up (broadcast at once)")
        check(later and not still, "and it is in no snapshot after that (%d snapshots)" % len(later))
        # dropped with Q and the whole stack, and picked up again
        p.inv.slots[0] = I.make("apple", 5)
        p.hotbar = 0
        s._handle(conn, {"t": "inv", "op": "drop", "a": 0, "n": 1})
        s._handle(conn, {"t": "inv", "op": "drop", "a": 0})
        thrown = [e for e in s.entities.items.values() if e.item["k"] == "apple"]
        check(len(thrown) == 2 and not p.inv.slots[0], "Q drops one, the whole stack goes too")
        for _ in range(40):
            s._tick(0.05)
        for e in thrown:
            stand(e.pos[0], e.pos[1], e.pos[2])
            for _ in range(3):
                s._tick(0.05)
        tid = {e.id for e in thrown}
        check(p.inv.count("apple") == 5 and not (tid & set(s.entities.items)), "both picked up again (5 apples)")
        ws.out.clear()
        for _ in range(6):
            s._tick(0.05)
        later = [m for m in ws.out if m.get("t") == "ents"]
        check(later and not any(any(x.get("id") in tid for x in m["list"]) for m in later), "and gone from the snapshots")

        # ---- part of a stack: the inventory is sent; no room at all: told, now and then
        for x in range(36):
            p.inv.slots[x] = I.make("b:dirt", 64)
        p.inv.slots[5] = I.make("apple", 62)
        stand(cxp + 0.5, Y, czp + 0.5)
        lump = s.entities.drop(I.make("apple", 5), (cxp + 0.5, Y + 0.2, czp + 0.5), (0, 0, 0), delay=0)
        ws.out.clear()
        s._tick(0.05)
        check(p.inv.count("apple") == 64 and lump.id in s.entities.items and lump.item["n"] == 3,
              "part of a stack is picked up, the rest stays (3 apples)")
        check(any(m.get("t") == "inv" for m in ws.out), "and the new inventory is sent")
        ws.out.clear()
        for _ in range(40):
            s._tick(0.05)
        notes = [m for m in ws.out if m.get("t") == "notify" and "full" in m.get("text", "")]
        check(len(notes) == 1 and lump.id in s.entities.items, "no room: it stays, and the pack is said to be full once (%d)" % len(notes))
        s.entities.remove(lump.id)

        # ---- a NaN never reaches the browser as a bare NaN
        ws.texts.clear()
        app.broadcast({"t": "test", "p": [1.0, float("nan"), float("inf")], "ok": 2})
        try:
            m = strict(ws.texts[-1])
            ok = m["p"] == [1.0, None, None] and m["ok"] == 2
        except Exception:
            ok = False
        check(ok, "a NaN or an infinity in a message goes out as null (readable by JSON.parse)")
        check(strict(dumps({"t": "x", "a": [1, 2.5]})) == {"t": "x", "a": [1, 2.5]}, "and ordinary messages are unchanged")
        ws.out.clear()
        s._handle(conn, {"t": "chat", "text": "/tp 1 nan 3"})
        check(all(math.isfinite(v) for v in p.pos), "/tp with nan is ignored")
        # ---- how the server lays a log and a slab (compared with what the browser draws at once, in node_check)
        laid = []
        cell = (cxp + 2, Y, czp + 2)
        stand(cxp + 0.5, Y, czp + 0.5)
        for name, face, dy in PREDICT:
            w.set(*cell, air, 0, None)
            hold("b:" + name, 10)
            place(*cell, face=face, hit=[cell[0] + 0.5, cell[1] + dy, cell[2] + 0.5], pos=list(p.pos))
            laid.append(w.get_meta(*cell) if w.get(*cell) == B.bid(name) else None)
        w.set(*cell, air, 0, None)
        # ---- a place request that arrives with something else in hand (it waited for your feet; meanwhile bread):
        # nothing is placed, the bread is not eaten, the browser is told what is there
        bread = hold("bread", 3)
        p.body.hunger = 0.7                       # (hungry: bread in hand would be eaten if it were used)
        got = place(*cell, pos=list(p.pos))
        check(got == air and bread["n"] == 3 and p.inv.slots[p.hotbar] is bread and resynced(*cell),
              "a place request with bread in hand places nothing, the bread is not eaten, and the browser hears what is there")
        app.unload()
        node_check(laid)
    finally:
        shutil.rmtree(data, ignore_errors=True)
    print("\n%d failure(s)  (%.0f s)" % (len(FAILS), time.time() - t0))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
