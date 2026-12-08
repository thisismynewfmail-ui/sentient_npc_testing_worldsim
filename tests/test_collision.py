"""Collision parity: the browser's first-person physics must collide exactly like the server and the NPCs.

    python tests/test_collision.py          (needs Node.js; a few seconds)

For every block, every meta value 0-31 (facing, upper/lower, open/closed, top/bottom half...) and, for
fences, walls, panes and gates, every combination of neighbours on the four sides, the collision boxes from
web/js/shapes.js (client) are compared with sentient/world/blocks.py collision_boxes() (server).  Any
difference is listed and the script exits with status 1.  Without Node.js the test is skipped.
"""
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

JS = r"""
import { setup, collisionBoxes } from '%(shapes)s';
import fs from 'fs';
const blocks = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const cases = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
setup(blocks);
const out = cases.map(([id, meta, nbs]) => {
  const nb = (dx, dz) => nbs[dx === 0 && dz === -1 ? 0 : dx === 1 && dz === 0 ? 1 : dx === 0 && dz === 1 ? 2 : 3];
  return collisionBoxes(id, meta, nb).map((b) => b.map((v) => Math.round(v * 1e6) / 1e6));
});
fs.writeFileSync(process.argv[4], JSON.stringify(out));
"""


def main():
    node = shutil.which("node")
    if not node:
        print("skipped: Node.js is not installed")
        return 0
    from sentient.world import blocks as B
    reg = B.client_registry()
    stone = B.bid("stone")
    cases = []
    for bid in range(B.NUM_BLOCKS):
        if not B.SOLID[bid]:
            continue
        fence_like = B.SHAPE[bid] in ("fence", "wall", "pane", "gate")
        nb_sets = [tuple(c) for c in itertools.product((0, stone, bid), repeat=4)] if fence_like else [(0, 0, 0, 0)]
        for meta in range(32):
            for nbs in nb_sets:
                cases.append((bid, meta, list(nbs)))
    tmp = tempfile.mkdtemp(prefix="collide_")
    try:
        paths = {k: os.path.join(tmp, k) for k in ("blocks.json", "cases.json", "out.json", "run.mjs")}
        with open(paths["blocks.json"], "w") as f:
            json.dump(reg, f)
        with open(paths["cases.json"], "w") as f:
            json.dump(cases, f)
        shapes = "file://" + os.path.join(ROOT, "web", "js", "shapes.js").replace(os.sep, "/")
        with open(paths["run.mjs"], "w") as f:
            f.write(JS % {"shapes": shapes})
        subprocess.run([node, paths["run.mjs"], paths["blocks.json"], paths["cases.json"], paths["out.json"]], check=True)
        with open(paths["out.json"]) as f:
            client = json.load(f)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    bad = []
    for (bid, meta, nbs), cb in zip(cases, client):
        def neighbor(dx, dz, nbs=nbs):
            return nbs[{(0, -1): 0, (1, 0): 1, (0, 1): 2, (-1, 0): 3}[(dx, dz)]]
        sb = [[round(v, 6) for v in b] for b in B.collision_boxes(bid, meta, neighbor)]
        if sorted(sb) != sorted(cb):
            bad.append((B.block_name(bid), meta, nbs, sb, cb))
    blocks = len({c[0] for c in cases})
    print("compared %d cases over %d solid blocks" % (len(cases), blocks))
    if bad:
        print("FAILED: %d differences" % len(bad))
        for name, meta, nbs, sb, cb in bad[:20]:
            print("  %s meta %d neighbours %s\n    server %s\n    client %s" % (name, meta, nbs, sb, cb))
        return 1
    print("client and server collide identically")
    return 0


if __name__ == "__main__":
    sys.exit(main())
