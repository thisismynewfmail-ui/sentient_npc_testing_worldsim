"""Name tags and speech bubbles: the line-of-sight test the browser uses to hide them behind walls.

    python tests/test_labels.py          (needs Node.js; a few seconds)

web/js/sight.js (with web/js/shapes.js and the real block registry) is run in Node on a small made-up world: the eye of
someone standing on flat stone looks 8 blocks east at a grown-up's head (the top of the head and the mouth, the two
points the browser tests) through a wall of one kind of block or another. Stone, stations, lava, a paper screen, a
closed door's panel, leaves and a top slab hide the face; nothing at all, glass of every kind, iron bars, water, ice,
an open door, the window of a glass door or of a wooden door, a half slab under the line, a table, a carpet, a torch, a sign and flowers
do not; a fence hides a child's face but not a grown-up's; nothing loaded counts as clear; a camera pushed into a
block still sees out; the admin view's cutaway lets it see through what it does not draw. It also checks the cost:
a 28-block line must take only microseconds. Without Node.js the test is skipped. The browser side (tags only on
people, tags and bubbles hidden behind walls in a live game, nothing stuck after leaving a world) is
tests/labels_browser.mjs.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

FAILS = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


JS = r"""
import fs from 'fs';
const blocks = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const { setup } = await import('./shapes.mjs');
setup(blocks);
const { lineClear, sightKind } = await import('./sight.mjs');
const B = Object.fromEntries(blocks.map((b) => [b.name, b.id]));
// a tiny world: flat stone at y = 0, everything else air, loaded for |x|, |z| < 40 (outside: not loaded, -1)
class World {
  constructor() { this.m = new Map(); }
  key(x, y, z) { return x + ',' + y + ',' + z; }
  set(x, y, z, id, meta = 0) { this.m.set(this.key(x, y, z), [id, meta]); }
  get(x, y, z) { if (Math.abs(x) >= 40 || Math.abs(z) >= 40) return -1; if (y <= 0) return y < -60 ? 1 : B.stone; const c = this.m.get(this.key(x, y, z)); return c ? c[0] : 0; }
  getMeta(x, y, z) { const c = this.m.get(this.key(x, y, z)); return c ? c[1] : 0; }
}
// the eye of a grown-up standing at x 0.5 (feet at y 1); the person looked at stands at x 8.5
const EYE = [0.5, 2.62, 0.5];
const ADULT = [[8.5, 2.72, 0.5], [8.3, 2.42, 0.5]];          // top of the head, mouth
const CHILD = [[8.5, 2.18, 0.5], [8.3, 1.98, 0.5]];
const seen = (w, pts = ADULT, eye = EYE, cutY = Infinity) => pts.some((p) => lineClear(w, eye[0], eye[1], eye[2], p[0], p[1], p[2], cutY));
// a wall of one block kind at x = 4, three wide (z -1..1), filling the given heights
const wall = (name, ys = [1, 2, 3], meta = 0) => { const w = new World(); for (const y of ys) for (let z = -1; z <= 1; z++) w.set(4, y, z, B[name], typeof meta === 'function' ? meta(y) : meta); return w; };
const res = {};
res.open = seen(new World());
for (const n of ['stone', 'bricks', 'planks_oak', 'glass', 'glass_tinted', 'glass_blue', 'stained_glass', 'window_frame', 'steel_window', 'iron_bars', 'leaves_oak',
  'leaves_pine', 'ice', 'water', 'lava', 'paper_screen', 'metal_grate', 'carpentry_bench', 'torch', 'flower', 'tall_grass']) {
  if (B[n] === undefined) { res[n] = 'missing'; continue; }
  res[n] = seen(wall(n));
}
// slabs: a bottom slab at y 2 (2.0-2.5) lies under the line; a top slab at y 2 (2.5-3.0) is in it
res.slab_under = seen(wall('slab_stone', [2], 0));
res.slab_in_line = seen(wall('slab_stone', [2], 1));
// a door across the line (facing east: its panel stands across x); closed, then open (swung aside); a glass door
// has a window in its upper half (where faces are)
const door = (name, open) => { const w = new World(); for (let z = -1; z <= 1; z++) { w.set(4, 1, z, B[name], 1 | (open ? 4 : 0)); w.set(4, 2, z, B[name], 1 | 16 | (open ? 4 : 0)); w.set(4, 3, z, B.stone); } return w; };
res.door_closed = seen(door('door_wood', false));
res.door_open = seen(door('door_wood', true));
res.door_iron_closed = seen(door('door_iron', false));
res.door_glass_closed = seen(door('door_glass', false));
// a wooden door's window (upper block, 0.25-0.75 across, 0.47-0.81 up): a face looked at through it, and one only the
// panel below the window is in front of (the line crosses the upper block at 0.3 up)
res.door_wood_window = lineClear(door('door_wood', false), 0.5, 2.65, 0.5, 8.5, 2.65, 0.5, Infinity);
res.door_wood_panel = lineClear(door('door_wood', false), 0.5, 2.3, 0.5, 8.5, 2.3, 0.5, Infinity);
// a table and a carpet in the way (at head height on a raised floor): the line passes under the table top
const furn = (name) => { const w = new World(); for (let z = -1; z <= 1; z++) { w.set(4, 1, z, B.stone); w.set(4, 2, z, B[name]); } return w; };
res.table = B.table !== undefined ? seen(furn('table')) : 'missing';
res.carpet = seen(furn(Object.keys(B).find((k) => k.startsWith('carpet'))));
// a sign on the line
res.sign = seen(wall(Object.keys(B).find((k) => blocks[B[k]].shape === 'sign'), [2]));
// a fence (1.5 high) on the ground across the line: a grown-up's face shows over it, a child's does not
const fence = () => { const w = new World(); for (let z = -2; z <= 2; z++) w.set(4, 1, z, B.fence_oak); return w; };
res.fence_adult = seen(fence());
res.fence_child = seen(fence(), CHILD);
// a stone wall only up to y 1 and a child: hidden; nothing loaded in between: clear
res.low_wall_child = seen(wall('stone', [1, 2]), CHILD);
const far = new World();
res.unloaded = lineClear(far, 0.5, 2.6, 0.5, 80.5, 2.6, 0.5);
// the camera pushed into a stone block still sees out of it
const inwall = new World(); inwall.set(0, 2, 0, B.stone);
res.eye_in_block = seen(inwall);
// the admin cutaway at y 2: the wall above it is not drawn and hides nothing; at y 4 it does
res.cut_low = seen(wall('stone'), ADULT, EYE, 2);
res.cut_high = seen(wall('stone'), ADULT, EYE, 4);
// lines in every direction (diagonals, up, down) through a hollow stone box with a glass window
const box = new World();
for (let x = 10; x <= 14; x++) for (let y = 1; y <= 5; y++) for (let z = 10; z <= 14; z++) if (x === 10 || x === 14 || y === 1 || y === 5 || z === 10 || z === 14) box.set(x, y, z, B.stone);
box.set(12, 3, 10, B.glass);
res.box_inside_from_outside = lineClear(box, 5.5, 3.5, 5.5, 12.5, 3.5, 12.5);
res.box_through_window = lineClear(box, 12.5, 3.5, 4.5, 12.5, 3.4, 12.5);
res.box_from_above = lineClear(box, 12.5, 20.5, 12.5, 12.5, 3.5, 12.5);
res.box_inside_out_window = lineClear(box, 12.5, 3.4, 12.5, 12.6, 3.6, 2.5);
res.kinds = { stone: sightKind(B.stone), glass: sightKind(B.glass), slab: sightKind(B.slab_stone), water: sightKind(B.water), torch: sightKind(B.torch) };
// cost: a 28-block line through open air with a wall at the end, many times over
const big = new World();
for (let z = -2; z <= 2; z++) for (let y = 1; y <= 4; y++) big.set(27, y, z, B.stone);
const t0 = performance.now();
let hits = 0;
for (let i = 0; i < 20000; i++) if (lineClear(big, 0.5, 2.6, 0.3 + (i % 7) * 0.05, 28.5, 2.7, 0.5)) hits++;
res.us_per_line = (performance.now() - t0) * 1000 / 20000;
res.cost_hits = hits;
console.log(JSON.stringify(res));
"""


def main():
    node = shutil.which("node")
    if not node:
        print("skipped: Node.js is not installed")
        return 0
    from sentient.world import blocks as B
    tmp = tempfile.mkdtemp(prefix="labels_")
    try:
        for name, src in (("shapes.mjs", "shapes.js"), ("sight.mjs", "sight.js")):
            with open(os.path.join(ROOT, "web", "js", src), "r", encoding="utf-8") as f:
                txt = re.sub(r"from '\./([a-z_]+)\.js'", r"from './\1.mjs'", f.read())
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(txt)
        with open(os.path.join(tmp, "blocks.json"), "w", encoding="utf-8") as f:
            json.dump(B.client_registry(), f)
        with open(os.path.join(tmp, "run.mjs"), "w", encoding="utf-8") as f:
            f.write(JS)
        r = subprocess.run([node, os.path.join(tmp, "run.mjs"), os.path.join(tmp, "blocks.json")], capture_output=True, text=True, timeout=120, cwd=tmp)
        try:
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            check(False, "the line-of-sight test ran in Node (%s)" % (r.stderr.strip()[-600:] or r.stdout.strip()[-600:]))
            return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    check(res["open"] is True, "with nothing in between, the face is seen")
    hide = ["stone", "bricks", "planks_oak", "lava", "paper_screen", "carpentry_bench", "leaves_oak", "leaves_pine"]
    see = ["glass", "glass_tinted", "glass_blue", "stained_glass", "window_frame", "steel_window", "iron_bars", "ice",
           "water", "metal_grate", "torch", "flower", "tall_grass"]
    missing = [k for k in hide + see if res.get(k) == "missing"]
    check(not missing, "every block the test names exists (%s)" % (missing or "all there"))
    wrong = [k for k in hide if res.get(k) is not False]
    check(not wrong, "stone, bricks, planks, lava, a paper screen, a work station and leaves (a hedge) hide a face (%s)" % (wrong or "all hide"))
    wrong = [k for k in see if res.get(k) is not True]
    check(not wrong, "glass of every kind, window frames, iron bars, ice, water, grates, torches and plants do not (%s)" % (wrong or "all clear"))
    check(res["slab_under"] is True and res["slab_in_line"] is False, "a half slab under the line does not hide the face, one in the line does (%s / %s)"
          % (res["slab_under"], res["slab_in_line"]))
    check(res["door_iron_closed"] is False and res["door_open"] is True and res["door_closed"] is True,
          "a closed door with no window hides the face, an open one does not, and a closed wooden door shows it through the "
          "window in its upper half, where faces are (iron %s, open %s, wood %s)" % (res["door_iron_closed"], res["door_open"],
                                                                                    res["door_closed"]))
    check(res["door_glass_closed"] is True, "the window of a closed glass door shows the face (%s)" % res["door_glass_closed"])
    check(res["door_wood_window"] is True and res["door_wood_panel"] is False,
          "a wooden door's window shows a face, its panel below the window hides it (%s / %s)" % (res["door_wood_window"], res["door_wood_panel"]))
    check(res["table"] is True and res["carpet"] is True and res["sign"] is True, "a table, a carpet and a sign hide nothing (%s %s %s)"
          % (res["table"], res["carpet"], res["sign"]))
    check(res["fence_adult"] is True and res["fence_child"] is False, "a grown-up's face shows over a fence, a child's does not (%s / %s)"
          % (res["fence_adult"], res["fence_child"]))
    check(res["low_wall_child"] is False, "a wall up to head height hides a child (%s)" % res["low_wall_child"])
    check(res["unloaded"] is True, "nothing loaded in between counts as clear")
    check(res["eye_in_block"] is True, "a camera pushed into a block still sees out of it")
    check(res["cut_low"] is True and res["cut_high"] is False, "the admin view's cutaway sees through what it does not draw (%s / %s)"
          % (res["cut_low"], res["cut_high"]))
    check(res["box_inside_from_outside"] is False and res["box_through_window"] is True and res["box_from_above"] is False
          and res["box_inside_out_window"] is True,
          "lines at any angle: someone in a stone box is hidden from outside and from above, seen through its glass window, and sees out of it (%s %s %s %s)"
          % (res["box_inside_from_outside"], res["box_through_window"], res["box_from_above"], res["box_inside_out_window"]))
    k = res["kinds"]
    check(k["stone"] == 1 and k["glass"] == 0 and k["slab"] == 2 and k["water"] == 0 and k["torch"] == 0,
          "blocks are sorted into clear / whole cell / boxes (%s)" % json.dumps(k, sort_keys=True))
    check(res["cost_hits"] == 0 and res["us_per_line"] < 60, "a 28-block line costs %.1f microseconds (each person is looked at a few times a second)"
          % res["us_per_line"])
    print("ALL OK" if not FAILS else "%d FAILED" % len(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
