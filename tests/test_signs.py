"""Signs show their words.

    python tests/test_signs.py [seed] [--no-browser] [--keep]
        (a few minutes; parts 1 and 3 need Node.js, part 3 Playwright with Chromium - skipped without them)

  1. The browser's lettering code, run in Node: the layout of a sign's text (the name bigger than the lines under it,
     word wrap to the board with whole words whenever any size allows, the largest size that fits, an ellipsis when
     even the smallest cannot hold it all, menus of eight lines, capitals for the styles that letter in capitals);
     each people's style (and neon colours by position, chalk on every menu board, runes for the lost age); the
     geometry of every sign meta (on a wall, standing on a post, hanging - 16 x 10 boards, the faces that carry the
     lettering); and the chunk mesher's lettered faces for every rotation (their layer and style, the lettering upright
     and reading left to right from the front, both sides of standing and hanging signs, nothing on a sign without words).
  2. The server: a generated shop sign's words and its people reach the browser in the chunk payload; the player's
     signs (on a wall, on a post, hanging) get their meta, an owner and the sign editor; their words reach the browser
     at once as a 'blocks' edit and in a fresh payload (never a stale cached one), cleaned up and kept to 8 lines of 40
     letters; using your own sign opens it again while a town's sign is only read (and can't be written on, except in
     creative mode); a shop raised by its crew gets its sign with its name as it is laid, 'Since <year>' when finished
     and its owner's line after that, each sent to the browser; a chunk saved before the crew laid the sign gets it (and
     its words) when it loads; everything survives a save and reload.
  3. The browser (headless Chromium): a generated shop's sign, the crew's sign and the player's signs show their
     lettering on screen (the pixels on the board change when the lettering is taken away), a sign written through the
     sign editor shows its words, a sign's layer is handed back when its chunk unloads; no console errors.
"""
import json
import math
import os
import shutil
import struct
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
        self.msgs = []

    def send_json(self, m):
        self.msgs.append(json.loads(json.dumps(m)))

    def send_text(self, t):
        self.msgs.append(json.loads(t))

    def of(self, t):
        return [m for m in self.msgs if m.get("t") == t]


# ------------------------------------------------------------------------------------------------- 1. Node
NODE_JS = r"""
import fs from 'fs';
const R = [];
const ok = (c, m) => R.push([!!c, m]);
const blocks = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const T = await import('./signtext.mjs');
const S = await import('./shapes.mjs');
S.setup(blocks);
const B = Object.fromEntries(blocks.map((b) => [b.name, b.id]));

// ---- the layout, measured by a stand-in (0.6 em a letter)
const measure = (t, sz) => [...t].length * sz * 0.6;
const lay = (text, style) => T.layoutSign(text, T.STYLE[style], measure);
const fits = (r) => r.lines.every((l) => l.w <= T.SIGN_W - 2 * r.mx + 0.01 && l.y - l.size * 0.57 >= r.my - 0.6 && l.y + l.size * 0.57 <= T.SIGN_H - r.my + 0.6);
let r = lay('Vellona Cathedral', 'aurelian');
ok(r.lines.map((l) => l.t).join('|') === 'VELLONA|CATHEDRAL' && !r.broken && fits(r), 'a two-word name in capitals, wrapped whole: ' + r.lines.map((l) => l.t).join(' / '));
r = lay("Brennstein's Explorers' Lodge\nSince 2031", 'oak');
const words = r.lines.map((l) => l.t).join(' ');
ok(words === "Brennstein's Explorers' Lodge Since 2031" && !r.broken && fits(r) && r.lines[0].size > r.lines[r.lines.length - 1].size,
  'the name over the line under it, bigger, words whole: ' + r.lines.map((l) => l.t + ' ' + l.size).join(' / '));
r = lay('Inn', 'oak');
ok(r.lines.length === 1 && r.lines[0].size >= T.SIGN_H * 0.3 && fits(r), 'one short word fills the board (' + r.lines[0].size + ' px of ' + T.SIGN_H + ')');
r = lay('Supercalifragilisticexpialidocious', 'oak');
ok(r.broken && fits(r) && r.lines.map((l) => l.t).join('') === 'Supercalifragilisticexpialidocious', 'a word too long for any size is broken between letters, nothing lost: ' + r.lines.map((l) => l.t).join(' / '));
r = lay(Array.from({ length: 14 }, (_, i) => 'line number ' + i + ' of a long notice').join('\n'), 'oak');
ok(r.cut && fits(r) && r.lines[r.lines.length - 1].t.endsWith('…'), 'too much for the board: what fits, ending in an ellipsis (' + r.lines.length + ' lines)');
r = lay('Today\nCoffee\nEspresso\nLatte\nHot Cocoa\nTea\nCroissant\nBlueberry Muffin', 'chalk');
ok(r.lines.length === 8 && !r.cut && fits(r), 'a menu board holds its title and seven items (' + r.lines.length + ' lines, ' + r.size.toFixed(1) + ' px)');
ok(lay('', 'oak').lines.length === 0 && lay(' \n \n', 'oak').lines.length === 0, 'no words, no lettering');
ok(T.signLines('  The   Iron\n\n  Bell \n', T.STYLE.oak).join('|') === 'The Iron||Bell', 'lines are tidied (spaces, blank lines at the ends)');

// ---- styles
ok(T.STYLES.length <= 16, 'at most 16 styles (the shader\'s uniform arrays): ' + T.STYLES.length);
const cul = { hearth: 'oak', iron: 'iron', sun: 'sun', frost: 'frost', verdant: 'verdant', aurelian: 'aurelian', meridian: 'meridian', ashen: 'ashen', stone: 'stone', elder: 'elder' };
ok(Object.entries(cul).every(([c, k]) => T.signStyle({ type: 'sign', text: 'x', cu: c }, 'sign', 1, 2, 3) === T.STYLE[k]), 'every people letters its signs in its own style');
const neo = new Set();
for (let i = 0; i < 40; i++) neo.add(T.signStyle({ cu: 'neo' }, 'sign', i * 7, 60, i * 3));
ok([...neo].every((s) => T.STYLES[s].key.startsWith('neon_') && T.STYLES[s].how === 2) && neo.size >= 3
  && T.signStyle({ cu: 'neo' }, 'sign', 5, 60, 9) === T.signStyle({ cu: 'neo' }, 'sign', 5, 60, 9), 'the Neon Prefectures: glowing neon, its colour by the sign\'s place (' + neo.size + ' colours)');
ok(T.signStyle({ cu: 'neo' }, 'menu_board') === T.STYLE.chalk && T.signStyle({}, 'menu_board') === T.STYLE.chalk, 'every menu board is chalk on slate');
ok(T.signStyle({ glyphs: true }, 'sign') === T.STYLE.glyph && T.STYLES[T.STYLE.glyph].stone === 'limestone', 'the lost age\'s legends: runes cut in limestone');
ok(T.signStyle({}, 'sign') === T.STYLE.oak && T.signStyle({ cu: 'nowhere' }, 'sign') === T.STYLE.oak, 'the player\'s own signs and anything else: dark ink on oak');
const rr = T.runeRows('The doors sleep beneath the hill', 10, 2);
ok(rr.length === 2 && rr[0].length === 10 && rr.flat().every((x) => x === null || (Array.isArray(x) && x.every((s) => s.length === 4 && s.every((v) => v >= 0 && v <= 3))))
  && JSON.stringify(T.runeOf('a')) === JSON.stringify(T.runeOf('A')), 'the legend in runes, a rune for every letter, rows of them');

// ---- every meta: the board, the post or cords, the faces with lettering
const N = [[0, 0, -1], [1, 0, 0], [0, 0, 1], [-1, 0, 0]];
const FN = { 2: [0, 0, -1], 3: [0, 0, 1], 4: [-1, 0, 0], 5: [1, 0, 0] };
let geo = true, why = '';
for (let mt = 0; mt < 16; mt++) {
  const sp = S.signParts(mt), f = mt & 3, b = sp.board, d = N[f];
  const across = d[0] ? [b[2], b[5]] : [b[0], b[3]], thick = d[0] ? [b[0], b[3]] : [b[2], b[5]];
  const good = Math.abs(b[4] - b[1] - 10 / 16) < 1e-9 && across[0] === 0 && across[1] === 1
    && JSON.stringify(sp.text.map((fc) => FN[fc])) === JSON.stringify(mt & 12 ? [d, d.map((v) => -v || 0)] : [d])
    && (mt & 12 ? Math.abs(thick[0] - 7 / 16) < 1e-9 && Math.abs(thick[1] - 9 / 16) < 1e-9
      : Math.abs(thick[1] - thick[0] - 1 / 16) < 1e-9 && (d[0] + d[2] > 0 ? thick[0] === 0 : thick[1] === 1))
    && (mt & 4 ? sp.kind === 'standing' && sp.parts.length === 1 && sp.parts[0][1] === 0 && b[4] === 1
      : mt & 8 ? sp.kind === 'hanging' && sp.parts.length === 2 && sp.parts.every((p) => p[4] === 1) && Math.abs(b[1] - 2 / 16) < 1e-9
        : sp.kind === 'wall' && sp.parts.length === 0);
  if (!good) { geo = false; why += ' meta ' + mt + ': ' + JSON.stringify(sp); }
  const vb = S.visualBoxes(B.sign, mt, null);
  if (vb.length !== 1 + sp.parts.length) { geo = false; why += ' visual boxes ' + mt; }
}
ok(geo, 'every meta: a 16 x 10 board against its wall (lettered in front), on a post or hanging (lettered on both sides)' + why);

// ---- the mesher: lettered faces for every rotation
let res = null;
globalThis.self = { postMessage: (m) => { res = m; } };
await import('./mesher.mjs');
const faces = new Uint16Array(blocks.length * 6), front = new Int32Array(blocks.length).fill(-1), colors = blocks.map((b) => b.color);
self.onmessage({ data: { type: 'init', blocks, faces, front, colors } });
const W = 32, H = 128, P = 8;
const ids = new Uint16Array(W * W * H), meta = new Uint8Array(W * W * H), bio = new Uint8Array(W * W).fill(4);
const at = (lx, y, lz) => ((lx + P) * W + (lz + P)) * H + y;
for (let x = 0; x < W; x++) for (let z = 0; z < W; z++) for (let y = 0; y <= 10; y++) ids[(x * W + z) * H + y] = B.stone;
const DIRS = [[0, -1], [1, 0], [0, 1], [-1, 0]];
const signs = {}, want = [];
const put = (lx, lz, mt, lettered) => {
  const y = 12, k = want.length;
  ids[at(lx, y, lz)] = B.sign; meta[at(lx, y, lz)] = mt;
  if (!(mt & 12)) { const [dx, dz] = DIRS[((mt & 3) + 2) & 3]; ids[at(lx + dx, y, lz + dz)] = B.stone; }    // the wall behind it
  if (mt & 8) ids[at(lx, y + 1, lz)] = B.stone;                                                            // what it hangs from
  const layer = 300 + k, style = k % 16;
  if (lettered) signs[String(((lx << 4) | lz) * H + y)] = [layer, style, -1];
  want.push({ lx, lz, y, mt, layer, style, lettered });
};
for (let f = 0; f < 4; f++) put(2 + f * 3, 2, f, true);
for (let f = 0; f < 4; f++) put(2 + f * 3, 7, 4 | f, true);
for (let f = 0; f < 4; f++) put(2 + f * 3, 12, 8 | f, true);
put(14, 14, 2, false);
self.onmessage({ data: { type: 'mesh', key: '0,0', cx: 0, cz: 0, pad: P, ids, meta, bio, tiles: {}, signs, version: 0 } });
if (res.type === 'error') { ok(false, 'the mesher ran: ' + res.error); console.log(JSON.stringify(R)); process.exit(0); }
const o = res.cutout;
const quads = [];
for (let q = 0; q < o.pos.length / 12; q++) {
  const v = [];
  for (let c = 0; c < 4; c++) {
    const i = q * 4 + c;
    v.push({ p: [o.pos[i * 3], o.pos[i * 3 + 1], o.pos[i * 3 + 2]], n: [o.nor[i * 4], o.nor[i * 4 + 1], o.nor[i * 4 + 2]], t: [o.tint[i * 4], o.tint[i * 4 + 1], o.tint[i * 4 + 2], o.tint[i * 4 + 3]] });
  }
  quads.push(v);
}
const inCell = (q, s) => {
  const c = [0, 1, 2].map((a) => q.reduce((acc, v) => acc + v.p[a], 0) / 4 / 16);
  return c[0] >= s.lx && c[0] <= s.lx + 1 && c[1] >= s.y && c[1] <= s.y + 1 && c[2] >= s.lz && c[2] <= s.lz + 1;
};
let mesh = true, mwhy = '';
for (const s of want) {
  const mine = quads.filter((q) => inCell(q, s));
  const lettered = mine.filter((q) => q[0].t[3] === 11), painted = mine.filter((q) => q[0].t[3] === 12);
  const f = s.mt & 3, d = N[f];
  if (!s.lettered) {
    if (lettered.length || painted.length || !mine.length) { mesh = false; mwhy += ' unlettered sign has lettering;'; }
    continue;
  }
  const expect = s.mt & 12 ? [d, d.map((v) => -v || 0)] : [d];
  const normals = lettered.map((q) => q[0].n);
  const sameSet = normals.length === expect.length && expect.every((e) => normals.some((n) => n[0] === e[0] && n[1] === e[1] && n[2] === e[2]));
  let good = sameSet && painted.length >= 1 && painted.every((q) => q.every((v) => v.t[2] >> 2 === s.style));
  for (const q of lettered) {
    const n = q[0].n, right = [n[2], 0, -n[0]];
    const dot = (v) => v.p[0] * right[0] + v.p[2] * right[2];
    const tl = q.find((v) => (v.t[2] & 3) === 0), br = q.find((v) => (v.t[2] & 3) === 3);
    const ys = q.map((v) => v.p[1]), ds = q.map(dot);
    good = good && q.every((v) => v.t[0] + v.t[1] * 256 === s.layer && v.t[2] >> 2 === s.style) && tl && br
      && tl.p[1] === Math.max(...ys) && dot(tl) === Math.min(...ds) && br.p[1] === Math.min(...ys) && dot(br) === Math.max(...ds)
      && Math.max(...ys) - Math.min(...ys) === 10 && Math.max(...ds) - Math.min(...ds) === 16;
    // a wall sign's face is a sixteenth out from its wall; a standing or hanging one's are the two sides of its board
    const axis = n[0] ? 0 : 2, plane = q[0].p[axis], cell = (axis ? s.lz : s.lx) * 16;
    const want_ = s.mt & 12 ? (n[axis] > 0 ? cell + 9 : cell + 7) : (n[axis] > 0 ? cell + 1 : cell + 15);
    good = good && plane === want_;
  }
  if (!good) { mesh = false; mwhy += ` meta ${s.mt}: ${lettered.length} lettered, ${painted.length} painted;`; }
}
ok(mesh, 'the mesher letters each sign on the right faces for every rotation (upright, left to right from the front, its layer and style)' + mwhy);
console.log(JSON.stringify(R));
"""


def node_part():
    node = shutil.which("node")
    if not node:
        print("     (Node.js not installed: the browser code checks are skipped)")
        return
    import re
    from sentient.world import blocks as B
    tmp = tempfile.mkdtemp(prefix="signs_node_")
    try:
        for name, src in (("shapes.mjs", "shapes.js"), ("biomes.mjs", "biomes.js"), ("emitters.mjs", "emitters.js"), ("mesher.mjs", "mesher_worker.js"),
                          ("signtext.mjs", "signtext.js")):
            with open(os.path.join(ROOT, "web", "js", src), "r", encoding="utf-8") as f:
                txt = re.sub(r"from '\./([a-z_]+)\.js'", r"from './\1.mjs'", f.read())
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(txt)
        with open(os.path.join(tmp, "blocks.json"), "w", encoding="utf-8") as f:
            json.dump(B.client_registry(), f)
        with open(os.path.join(tmp, "run.mjs"), "w", encoding="utf-8") as f:
            f.write(NODE_JS)
        r = subprocess.run([node, os.path.join(tmp, "run.mjs"), os.path.join(tmp, "blocks.json")], capture_output=True, text=True, timeout=120, cwd=tmp)
        try:
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            check(False, "the lettering code ran in Node (%s)" % (r.stderr.strip()[-600:] or r.stdout.strip()[-600:]))
            return
        for good, what in res:
            check(good, what)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------------------------------------- 2. the server
def payload_tiles(data):
    magic, cx, cz, ver, tl = struct.unpack_from("<4siiII", data, 0)
    off = struct.calcsize("<4siiII") + 16 * 16 * 128 * 3
    return json.loads(data[off:off + tl].decode("utf-8")), ver


def tile_key(x, y, z):
    return str((((x & 15) << 4) | (z & 15)) * 128 + y)


def edits_at(ws, pos):
    return [b for m in ws.of("blocks") for b in m["list"] if b[:3] == list(pos)]


def face_corners(pos, meta):
    """The four corners in the world of a sign's (front) lettered face - for finding it on screen."""
    x, y, z = pos
    f = meta & 3
    if meta & 12:
        y0 = 6 / 16 if meta & 4 else 2 / 16
        off = 9 / 16 if f in (1, 2) else 7 / 16
    else:
        y0, off = 4 / 16, (1 / 16 if f in (1, 2) else 15 / 16)
    y1 = y0 + 10 / 16
    if f in (0, 2):
        return [[x + a, y + b, z + off] for a in (0, 1) for b in (y0, y1)]
    return [[x + off, y + b, z + a] for a in (0, 1) for b in (y0, y1)]


def pose(pos, meta, dist=2.5):
    from sentient.world import blocks as B
    dx, dz = B.DIRS[meta & 3]
    cy = pos[1] + (0.55 if not meta & 12 else (0.7 if meta & 4 else 0.45))
    return {"pos": [pos[0] + 0.5 + dx * dist, cy - 1.62, pos[2] + 0.5 + dz * dist], "yaw": math.atan2(dx, dz), "pitch": 0.0}


def server_part(seed, data):
    from sentient.app import App
    from sentient.world import blocks as B
    from sentient.world.chunk import Chunk
    from sentient.ai import buildmind as BM
    from sentient.build.blueprint import rotate_xz
    from sentient.build.city_engine import plan_town
    from sentient.persist import writer
    from sentient.sim.session import facing_from_yaw
    SIGN = B.bid("sign")
    STONE = B.bid("stone")
    t0 = time.time()
    app = App(ROOT, data)
    app.settings["llm"]["enabled"] = False
    app.new_world({"name": "Signs", "seed": seed, "size": 2048})
    while not (app.job.get("done") or app.job.get("error")):
        time.sleep(0.2)
    check(not app.job.get("error"), "a world to read the signs of (%s)" % (app.job.get("error") or "%.0fs" % (time.time() - t0)))
    s = app.session
    s.stop()
    ws = FakeWS()
    conn = app.connect(ws)
    s._handle(conn, {"t": "join"})
    p, w, reg = s.player, s.world, s.townreg
    cx, cz = int(p.pos[0]) >> 4, int(p.pos[2]) >> 4
    for dx in range(-3, 4):
        for dz in range(-3, 4):
            w.request(cx + dx, cz + dz)
    for dx in range(-3, 4):
        for dz in range(-3, 4):
            w.wait_chunk(cx + dx, cz + dz, 120)
    for _ in range(3):
        s._tick(0.05)
    out = {"data": data}

    # ---- a generated shop's sign: its words and its people in the chunk payload
    found = []
    for dx in range(-3, 4):
        for dz in range(-3, 4):
            c = w.get_chunk(cx + dx, cz + dz)
            for i, t in (c.tiles.items() if c else ()):
                if t.get("type") == "sign" and (t.get("text") or "").strip() and ":" in str(t.get("plot") or "") and B.SHAPE[c.ids[i]] == "sign":
                    x, y, z = c.cx * 16 + ((i // 128) >> 4), i % 128, c.cz * 16 + ((i // 128) & 15)
                    if B.BLOCKS[c.ids[i]]["name"] == "sign":
                        fx, fz = B.DIRS[c.meta[i] & 3]
                        clear = all(w.get(x + fx * k, y, z + fz * k) == 0 for k in (1, 2, 3))
                        found.append((0 if clear else 1, math.hypot(x - p.pos[0], z - p.pos[2]), (x, y, z), c.meta[i], dict(t)))
    found.sort(key=lambda f: (f[0], f[1]))
    check(bool(found), "the start town has shop signs with their names (%d)" % len(found))
    if not found:
        return None, app
    _, _, shop, shop_meta, shop_tile = found[0]
    town = s.town_by_id.get(shop_tile["plot"].split(":")[0])
    tiles, ver0 = payload_tiles(w.client_payload(shop[0] >> 4, shop[2] >> 4))
    pt = tiles.get(tile_key(*shop)) or {}
    check(pt.get("type") == "sign" and pt.get("text") == shop_tile["text"][:240] and pt.get("cu") == (town or {}).get("culture"),
          "its words and its people (%s) reach the browser with the chunk: %r" % ((town or {}).get("culture"), pt))
    out["shop"] = {"sign": list(shop), "meta": shop_meta, "text": shop_tile["text"], "cu": pt.get("cu"), "corners": face_corners(shop, shop_meta),
                   "cam": pose(shop, shop_meta)}

    # ---- the player puts up signs: on a wall, on a post, hanging
    def free_spot(avoid=()):
        best = None
        px, pz = int(p.pos[0]), int(p.pos[2])
        for r in range(2, 24):
            for ddx in range(-r, r + 1):
                for ddz in range(-r, r + 1):
                    if max(abs(ddx), abs(ddz)) != r:
                        continue
                    x, z = px + ddx, pz + ddz
                    if any(abs(x - a[0]) < 9 and abs(z - a[2]) < 9 for a in avoid):
                        continue
                    for y in range(int(p.pos[1]) + 4, int(p.pos[1]) - 6, -1):
                        if not B.SOLID[w.get(x, y - 1, z) or 0]:
                            continue
                        if all(w.get(x + ax, y + ay, z + az) == 0 for ax in range(-3, 4) for az in range(-2, 5) for ay in range(0, 4)) and \
                                all(B.SOLID[w.get(x + ax, y - 1, z + az) or 0] for ax in range(-3, 4) for az in range(-2, 5)):
                            best = (x, y, z)
                        break
                    if best:
                        return best
        return best
    g = free_spot()
    check(g is not None, "a free patch of ground for the player's signs at %s" % (g,))
    if g is None:
        return out, app
    gx, gy, gz = g
    p.pos = [gx + 0.5, gy, gz + 3.5]
    p.yaw = 0.0                                          # looking north (-z): the signs turn to face south, toward us
    f_look = facing_from_yaw(p.yaw)
    w.set(gx + 2, gy + 2, gz, STONE, 0, None)             # to hang a sign from
    w.set(gx - 2, gy, gz - 1, STONE, 0, None)             # a wall
    ws.msgs.clear()
    item = {"k": "b:sign", "n": 1}
    placed = {
        "standing": ((gx, gy, gz), 1, 4 | ((f_look + 2) & 3)),
        "hanging": ((gx + 2, gy + 1, gz), 0, 8 | ((f_look + 2) & 3)),
        "wall": ((gx - 2, gy, gz), 3, 2),
    }
    for kind, (pos, face, want_meta) in placed.items():
        ok = s.place_block(pos[0], pos[1], pos[2], SIGN, dict(item), p.yaw, face, actor=("player", p.id), actor_pos=p.pos)
        tile = w.get_tile(*pos) or {}
        check(ok and w.get(*pos) == SIGN and w.get_meta(*pos) == want_meta and tile.get("type") == "sign" and tile.get("by") == p.id,
              "a sign put up %s: meta %d (%s), the player's to write on" % (kind, w.get_meta(*pos), "on a post" if want_meta & 4 else
                                                                         "hanging" if want_meta & 8 else "on the wall"))
    s._tick(0.05)
    eds = ws.of("sign_edit")
    check(len(eds) == 3 and all(m.get("block") == "sign" and m.get("text") == "" for m in eds), "each blank sign opens the sign editor (%d)" % len(eds))
    check(all(edits_at(ws, pos) and edits_at(ws, pos)[-1][5] == {"type": "sign", "text": ""} for pos, _, _ in placed.values()),
          "and reaches the browser as a block edit with its (blank) tile")

    # ---- writing on them: at once in a block edit and in a fresh payload, tidied
    texts = {"standing": "Ada's Rest\nWelcome, traveller", "hanging": "The Lantern\nOpen late", "wall": "Keep off\nthe grass"}
    pos = placed["standing"][0]
    _, ver_before = payload_tiles(w.client_payload(pos[0] >> 4, pos[2] >> 4))
    ws.msgs.clear()
    for kind, (pos, _, _) in placed.items():
        s._handle(conn, {"t": "sign_write", "x": pos[0], "y": pos[1], "z": pos[2], "text": texts[kind]})
    s._tick(0.05)
    good = all((w.get_tile(*pos) or {}).get("text") == texts[k] and edits_at(ws, pos) and edits_at(ws, pos)[-1][5].get("text") == texts[k]
               for k, (pos, _, _) in placed.items())
    check(good, "written words are kept and sent to the browser at once as a block edit")
    pos = placed["standing"][0]
    tiles, ver_after = payload_tiles(w.client_payload(pos[0] >> 4, pos[2] >> 4))
    check((tiles.get(tile_key(*pos)) or {}).get("text") == texts["standing"] and ver_after != ver_before,
          "a browser loading the chunk afterwards gets them too (not a cached payload: version %d -> %d)" % (ver_before, ver_after))
    s._handle(conn, {"t": "sign_write", "x": pos[0], "y": pos[1], "z": pos[2], "text": "\x07Bell\x00 Inn\n" + "x" * 60 + "\n" + "\n".join("l%d" % i for i in range(12)) + "\n\n\n"})
    t_ = (w.get_tile(*pos) or {}).get("text") or ""
    lines = t_.split("\n")
    check(lines[0] == "Bell Inn" and lines[1] == "x" * 40 and len(lines) == 8, "words are tidied: no control characters, 8 lines of 40 letters at most (%r)" % t_[:60])
    s._handle(conn, {"t": "sign_write", "x": pos[0], "y": pos[1], "z": pos[2], "text": texts["standing"]})

    # ---- your own sign opens again; a town's sign is read, and isn't yours to write on (unless in creative mode)
    p.pos = [shop[0] + 0.5 + B.DIRS[shop_meta & 3][0] * 2, shop[1] - 1, shop[2] + 0.5 + B.DIRS[shop_meta & 3][1] * 2]
    ws.msgs.clear()
    s._handle(conn, {"t": "use_block", "x": shop[0], "y": shop[1], "z": shop[2]})
    reads = ws.of("read")
    check(reads and reads[-1].get("text") == shop_tile["text"] and not ws.of("sign_edit"), "a town's sign is read: %r" % ((reads or [{}])[-1].get("text"),))
    s._handle(conn, {"t": "sign_write", "x": shop[0], "y": shop[1], "z": shop[2], "text": "Vandals were here"})
    check((w.get_tile(*shop) or {}).get("text") == shop_tile["text"] and any("isn't yours" in (m.get("text") or "") for m in ws.of("notify")),
          "and can't be written on")
    p.gamemode = "creative"
    s._handle(conn, {"t": "sign_write", "x": shop[0], "y": shop[1], "z": shop[2], "text": "Under new management"})
    check((w.get_tile(*shop) or {}).get("text") == "Under new management", "except in creative mode")
    s._handle(conn, {"t": "sign_write", "x": shop[0], "y": shop[1], "z": shop[2], "text": shop_tile["text"]})
    p.gamemode = "survival"
    check((w.get_tile(*shop) or {}).get("text") == shop_tile["text"] and (w.get_tile(*shop) or {}).get("plot") == shop_tile["plot"]
          and not (w.get_tile(*shop) or {}).get("by"), "(and its words put back, still the town's)")
    pos = placed["wall"][0]
    p.pos = [gx + 0.5, gy, gz + 3.5]
    ws.msgs.clear()
    s._handle(conn, {"t": "use_block", "x": pos[0], "y": pos[1], "z": pos[2]})
    eds = ws.of("sign_edit")
    check(eds and eds[-1].get("text") == texts["wall"] and not ws.of("read"), "using your own sign opens it in the editor with its words")
    out["player"] = [{"kind": k, "sign": list(pos_), "meta": w.get_meta(*pos_), "text": texts[k], "corners": face_corners(pos_, w.get_meta(*pos_)),
                      "cam": pose(pos_, w.get_meta(*pos_), 3.0)} for k, (pos_, _, _) in placed.items()]
    g2 = free_spot(avoid=[g])
    out["free"] = list(g2) if g2 else None

    # ---- a shop raised by its crew: its name when the sign is laid, 'Since <year>' when finished, the owner's line later
    t = reg.town_at(p.pos[0], p.pos[2]) or town
    tid = t["id"]
    st = reg.state[tid]
    for k in st["stock"]:
        st["stock"][k] = 900.0
    st["treasury"], st["dev"], st["projects"] = 5000.0, 10 ** 4, []
    if not [e for e in reg.buildings[tid] if e["status"] == "lot"]:
        reg.edge_lots(tid, 2)
    needs = reg._town_needs
    reg._town_needs = lambda t_, st_: (lambda r: (r[0] or ["bakery"], r[1], r[2], r[3]))(needs(t_, st_))
    reg.planner.choose = lambda f, rng, allowed: ("store", BM.KIND_OPTIONS.index("store"), [0.0] * len(BM.KIND_OPTIONS))
    reg._body_in = lambda x, y, z: False                 # (nobody in the way: this is about the sign)

    def start_shop():
        st["projects"], st["dev"] = [], 10 ** 4
        if not [e for e in reg.buildings[tid] if e["status"] == "lot"]:
            reg.edge_lots(tid, 2)
        reg._maybe_start_project(t, st)
        pr = st["projects"][0] if st["projects"] else None
        if pr is None:
            return None, None, None, None
        order, bp = reg.project_order(pr)
        if pr.get("y") is None:
            pr["y"] = plan_town(t, s.seed)["y"]
        sg = [(k_, v) for k_, v in bp.tiles.items() if v.get("type") == "sign"]
        if not sg:
            return pr, None, None, None
        (sx, sy, sz), data_ = sg[0]
        plot = pr["plot"]
        rx, rz = rotate_xz(sx, sz, bp.w, bp.d, plot["rot"])
        spos = (plot["x0"] + rx, pr["y"] + sy, plot["z0"] + rz)
        k_sign = next(i for i, it in enumerate(order) if (it[0], it[1], it[2]) == (sx, sy, sz))
        for ccx in range((plot["x0"] - 3) >> 4, ((plot["x1"] + 3) >> 4) + 1):
            for ccz in range((plot["z0"] - 3) >> 4, ((plot["z1"] + 3) >> 4) + 1):
                w.wait_chunk(ccx, ccz, 120)
        return pr, spos, k_sign, data_
    proj, spos, k_sign, sdata = start_shop()
    check(proj is not None and spos is not None, "the town's builders start a shop with a sign over its door (%s, %s)"
          % ((proj or {}).get("store"), (sdata or {}).get("text")))
    if proj is None or spos is None:
        return out, app
    name = proj["spec"].get("name")
    ws.msgs.clear()
    i = proj["progress"]
    while i <= k_sign:
        reg.place_index(tid, proj, i)
        i = max(i + 1, proj["progress"])
    s._tick(0.05)
    tile = w.get_tile(*spos) or {}
    eds = edits_at(ws, spos)
    check(w.get(*spos) == SIGN and tile.get("text") == name and tile.get("plot") == proj["key"]
          and eds and eds[-1][5] == {"type": "sign", "text": name, "cu": t["culture"]},
          "the crew lays the sign with its name on it, and the browser is told (%r)" % (eds[-1][5] if eds else None,))
    ws.msgs.clear()
    n = 0
    while proj in st["projects"] and n < 100000:
        reg.place_index(tid, proj, proj["progress"])
        n += 1
    s._tick(0.05)
    since = "%s\nSince %d" % (name, s.clock.year)
    eds = edits_at(ws, spos)
    tiles, _ = payload_tiles(w.client_payload(spos[0] >> 4, spos[2] >> 4))
    check(proj not in st["projects"] and (w.get_tile(*spos) or {}).get("text") == since and eds and eds[-1][5].get("text") == since
          and (tiles.get(tile_key(*spos)) or {}).get("text") == since, "finished: the sign says %r, at once in the browser and in the payload" % since)
    ws.msgs.clear()
    s.inbox.put((None, {"t": "_sign_text", "pos": list(spos), "name": name, "line": '"Fresh from the oven every morning"'}))
    s._tick(0.05)
    line = "%s\nFresh from the oven every morning" % name
    eds = edits_at(ws, spos)
    tiles, _ = payload_tiles(w.client_payload(spos[0] >> 4, spos[2] >> 4))
    check((w.get_tile(*spos) or {}).get("text") == line and eds and eds[-1][5].get("text") == line and (tiles.get(tile_key(*spos)) or {}).get("text") == line,
          "its owner's line comes later and reaches the browser the same way")
    crew_meta = w.get_meta(*spos)
    out["crew"] = {"sign": list(spos), "meta": crew_meta, "text": line, "corners": face_corners(spos, crew_meta), "cam": pose(spos, crew_meta)}

    # ---- a chunk saved before the crew laid a sign gets it, with its words, when it loads (apply_constructions)
    proj2, spos2, k2, sdata2 = start_shop()
    if proj2 is not None and spos2 is not None:
        reg.advance_project(tid, proj2, k2 + 1 - proj2["progress"], place=False)        # the crew got past the sign while away
        c = w.get_chunk(spos2[0] >> 4, spos2[2] >> 4)
        old = Chunk.from_save(c.to_save())
        old.touched = True
        old.set(spos2[0] & 15, spos2[1], spos2[2] & 15, 0)
        reg.apply_constructions(old)
        lt = old.tile(spos2[0] & 15, spos2[1], spos2[2] & 15) or {}
        check(proj2["progress"] > k2 and old.get(spos2[0] & 15, spos2[1], spos2[2] & 15) == SIGN and lt.get("text") == proj2["spec"].get("name")
              and lt.get("plot") == proj2["key"], "a chunk saved before the sign went up gets it with its words when it loads (%r)" % (lt,))
        st["projects"] = [pr for pr in st["projects"] if pr is not proj2]
    else:
        check(False, "a second shop for the saved-chunk check")

    # ---- a save and a reload keep every word
    p.pos = [gx + 0.5, gy, gz + 3.5]
    app.unload()
    writer.flush()
    dirname = app.list_saves()[0]["dir"]
    app.load_world(dirname)
    while not (app.job.get("done") or app.job.get("error")):
        time.sleep(0.2)
    s = app.session
    s.stop()
    w = s.world
    for q in [pl["sign"] for pl in out["player"]] + [list(spos)]:
        w.wait_chunk(q[0] >> 4, q[2] >> 4, 120)
    keep = all((w.get_tile(*pl["sign"]) or {}).get("text") == pl["text"] and (w.get_tile(*pl["sign"]) or {}).get("by") == s.player.id
               for pl in out["player"]) and (w.get_tile(*spos) or {}).get("text") == line
    check(keep, "a save and a reload keep the player's words (and that they are theirs) and the shop's line")
    out["world"] = dirname
    return out, app


# ------------------------------------------------------------------------------------------------- 3. the browser
BROWSER_JS = r"""
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import { createRequire } from 'node:module';
const [ROOT, cfgPath, outDir, portArg] = process.argv.slice(2);
const cfg = JSON.parse(fs.readFileSync(cfgPath, 'utf8'));
const R = [];
const ok = (c, m) => { R.push([!!c, m]); };
let chromium;
try { ({ chromium } = createRequire(ROOT + '/tools/shots.mjs')('playwright')); } catch (e) { console.log(JSON.stringify({ skip: 'Playwright is not installed' })); process.exit(0); }
const port = +portArg, base = `http://127.0.0.1:${port}`;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const api = async (p, body) => (await fetch(base + '/api/' + p, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {})).json();
const srv = spawn('python3', ['main.py', '--no-browser', '--port', String(port), '--data', cfg.data], { cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'] });
let log = '';
srv.stdout.on('data', (d) => { log += d; });
srv.stderr.on('data', (d) => { log += d; });
const done = async (code) => { try { await api('quit', {}); } catch (e) { /* gone */ } await sleep(400); try { srv.kill('SIGTERM'); } catch (e) { /* gone */ } console.log(JSON.stringify(R)); process.exit(code); };
for (let i = 0; i < 150; i++) { try { await api('state'); break; } catch (e) { await sleep(200); } }
await api('load', { dir: cfg.world });
for (let i = 0; ; i++) { const st = await api('state'); if (st.job && st.job.done && st.session) break; if ((st.job && st.job.error) || i > 1200) { ok(false, 'the world loads: ' + JSON.stringify(st.job)); await done(0); } await sleep(300); }
await api('settings', { graphics: { max_fps: 8, view_distance: 3 } });
const browser = await chromium.launch({ args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
const page = await browser.newPage({ viewport: { width: 960, height: 600 } });
const errors = [];
page.on('console', (m) => { if (m.type() === 'error') errors.push(m.text()); });
page.on('pageerror', (e) => errors.push(String(e && e.stack || e)));
try {
  await page.addInitScript(() => { try { localStorage.setItem('sentient_mature_ok', '1'); } catch (e) { /* private mode */ } });   // (the 18+ notice: accepted)
  await page.goto(base + '/');
  await page.waitForFunction(() => window.__boot && window.__boot.menu, null, { timeout: 180000 });
  await page.evaluate(() => window.__boot.startGame());
  await page.waitForFunction(() => window.__boot.game && window.__boot.game.player && window.__boot.game.player.ready, null, { timeout: 180000 });
  await page.evaluate(() => { const g = window.__boot.game; g.link.send({ t: 'creative', on: true }); g.player.noclip = true; g.player.fly = true; g.player.renderViewmodel = () => {}; });
  // fly to a spot, wait for the chunks round it and the sign's lettering, take the picture and count the lettering's pixels
  const look = async (name, t) => {
    await page.evaluate((t) => {
      const g = window.__boot.game;
      g.player.setPos(t.pos); g.player.vel = [0, 0, 0]; g.player.yaw = t.yaw; g.player.pitch = t.pitch;
      g.link.send({ t: 'chat', text: '/time 12' });
      document.getElementById('ui').style.visibility = 'hidden';
    }, t);
    const ready = await page.waitForFunction((t) => {
      const g = window.__boot.game, w = g.world, [x, y, z] = t.sign;
      const c = w.chunk(x >> 4, z >> 4);
      if (!c || !c.ids || !c.meshes.length || c.dirty || c.meshing || w.signs.queue.length) return false;
      for (let dx = -1; dx <= 1; dx++) for (let dz = -1; dz <= 1; dz++) { const n = w.chunk((x >> 4) + dx, (z >> 4) + dz); if (!n || !n.meshes.length || n.dirty || n.meshing) return false; }
      const m = w.signs.byChunk.get((x >> 4) + ',' + (z >> 4));
      const e = m && m.get(((((x & 15) << 4) | (z & 15)) * 128) + y);
      return !!(e && e.layer >= 0 && !e.queued && e.text === t.text.trim());
    }, t, { timeout: 420000, polling: 500 }).then(() => true, () => false);
    await sleep(1200);
    const px = await page.evaluate((t) => {
      const g = window.__boot.game, cam = g.camera, r = g.renderer, gl = r.getContext();
      g.player.setPos(t.pos); g.player.yaw = t.yaw; g.player.pitch = t.pitch;
      if (g.player.outline) g.player.outline.visible = false;
      g.player._camera && g.player._camera(0);
      cam.updateMatrixWorld();
      const V = cam.position.constructor, W = gl.drawingBufferWidth, H = gl.drawingBufferHeight;
      const pts = t.corners.map((c) => new V(c[0], c[1], c[2]).project(cam)).map((v) => [(v.x + 1) / 2 * W, (1 - v.y) / 2 * H]);
      let x0 = Math.min(...pts.map((q) => q[0])), x1 = Math.max(...pts.map((q) => q[0])), y0 = Math.min(...pts.map((q) => q[1])), y1 = Math.max(...pts.map((q) => q[1]));
      const ix = (x1 - x0) * 0.08, iy = (y1 - y0) * 0.08;
      x0 = Math.max(0, Math.floor(x0 + ix)); x1 = Math.min(W, Math.ceil(x1 - ix)); y0 = Math.max(0, Math.floor(y0 + iy)); y1 = Math.min(H, Math.ceil(y1 - iy));
      const w = x1 - x0, h = y1 - y0;
      if (w < 8 || h < 8) return { n: 0, area: 0, box: [x0, y0, w, h] };
      const grab = () => { r.render(g.scene, cam); const b = new Uint8Array(w * h * 4); gl.readPixels(x0, H - y1, w, h, gl.RGBA, gl.UNSIGNED_BYTE, b); return b; };
      const u = g.world.materials.shared.uSignTex, keep = u.value;
      const blank = new keep.constructor(new Uint8Array(4), 1, 1, 1);
      blank.format = keep.format; blank.unpackAlignment = 1; blank.needsUpdate = true;
      const a = grab(); u.value = blank; const b = grab(); u.value = keep; blank.dispose();
      let n = 0;
      for (let i = 0; i < a.length; i += 4) if (Math.max(Math.abs(a[i] - b[i]), Math.abs(a[i + 1] - b[i + 1]), Math.abs(a[i + 2] - b[i + 2])) > 40) n++;
      return { n, area: w * h, box: [x0, y0, w, h] };
    }, t);
    await page.screenshot({ path: outDir + '/' + name + '.png', timeout: 240000 }).catch(() => null);
    return { ready, ...px };
  };
  const shown = (r) => r.ready && r.area > 400 && r.n >= Math.max(80, r.area * 0.015);
  const targets = [['shop', cfg.shop, 'a generated shop\'s sign shows its name (' + JSON.stringify(cfg.shop.text) + ', ' + (cfg.shop.cu || 'oak') + ')'],
    ['crew', cfg.crew, 'the sign of the shop the crew built shows its name and its owner\'s line']];
  for (const p of cfg.player || []) targets.push(['player_' + p.kind, p, 'the player\'s sign ' + (p.kind === 'wall' ? 'on a wall' : p.kind === 'standing' ? 'on a post' : 'hanging') + ' shows its words']);
  for (const [name, t, what] of targets) {
    if (!t) { ok(false, what + ' (nothing to look at)'); continue; }
    const tgt = { sign: t.sign, pos: t.cam.pos, yaw: t.cam.yaw, pitch: t.cam.pitch, text: t.text, corners: t.corners };
    let best = null;
    for (let k = 0; k < 3 && !(best && shown(best)); k++) {
      const r = await look(name, tgt);
      if (!best || r.n > best.n) best = r;
    }
    ok(shown(best), what + ': ' + best.n + ' of ' + best.area + ' pixels on the board are lettering' + (best.ready ? '' : ' (its lettering never got ready)'));
  }
  // the sign editor: put a sign up, write on it there, see the words on it
  if (cfg.free) {
    const [gx, gy, gz] = cfg.free;
    await page.evaluate(({ gx, gy, gz }) => {
      const g = window.__boot.game;
      g.player.setPos([gx + 0.5, gy, gz + 3.5]); g.player.yaw = 0; g.player.pitch = 0;
      document.getElementById('ui').style.visibility = 'visible';
      g.link.send({ t: 'creative_give', k: 'b:sign', n: 2 });
    }, { gx, gy, gz });
    await page.waitForFunction(() => (window.__boot.game.inv.slots || []).some((s) => s && s.k === 'b:sign'), null, { timeout: 60000 });
    await page.evaluate(() => {
      const g = window.__boot.game, i = g.inv.slots.findIndex((s) => s && s.k === 'b:sign');
      if (i !== 0) g.link.send({ t: 'inv', op: 'move', a: i, b: 0 });
      g.selectHotbar(0);
    });
    await page.waitForFunction(() => { const s = window.__boot.game.inv.slots[0]; return s && s.k === 'b:sign'; }, null, { timeout: 60000 });
    await sleep(1500);
    await page.evaluate(({ gx, gy, gz }) => window.__boot.game.link.send({ t: 'place', x: gx, y: gy, z: gz, face: 1, hit: [gx + 0.5, gy, gz + 0.5] }), { gx, gy, gz });
    const opened = await page.waitForSelector('.panel textarea', { timeout: 60000 }).then(() => true, () => false);
    ok(opened, 'putting a sign up opens the sign editor');
    if (opened) {
      await page.fill('.panel textarea', "The Wanderer's Rest\nRooms and supper");
      await sleep(400);
      const preview = await page.evaluate(() => {
        const c = document.querySelector('.panel canvas.sign-preview');
        const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
        const bg = [d[0], d[1], d[2]];
        let n = 0;
        for (let i = 0; i < d.length; i += 4) if (Math.abs(d[i] - bg[0]) + Math.abs(d[i + 1] - bg[1]) + Math.abs(d[i + 2] - bg[2]) > 120) n++;
        return n;
      });
      await page.screenshot({ path: outDir + '/editor.png', timeout: 240000 }).catch(() => null);
      ok(preview > 400, 'the editor draws the sign as it is written (' + preview + ' pixels of lettering in its preview)');
      await page.click('.panel button.btn.primary');
      const text = "The Wanderer's Rest\nRooms and supper";
      const corners = [[gx, gy + 6 / 16, gz + 9 / 16], [gx + 1, gy + 6 / 16, gz + 9 / 16], [gx, gy + 1, gz + 9 / 16], [gx + 1, gy + 1, gz + 9 / 16]];
      let best = null;
      for (let k = 0; k < 3 && !(best && shown(best)); k++) {
        const r = await look('editor_sign', { sign: [gx, gy, gz], pos: [gx + 0.5, gy + 0.7 - 1.62, gz + 0.5 + 2.6], yaw: 0, pitch: 0, text, corners });
        if (!best || r.n > best.n) best = r;
      }
      ok(shown(best), 'a sign written in the editor shows its words in the world: ' + best.n + ' of ' + best.area + ' pixels');
    }
  }
  // far away: the chunks unload and their layers are handed back
  const before = await page.evaluate(() => window.__boot.game.world.signs.info());
  await page.evaluate(() => { const g = window.__boot.game; const p = g.player.pos; g.player.setPos([p[0] + 600, 90, p[2] + 600]); });
  const gone = await page.waitForFunction((n) => { const i = window.__boot.game.world.signs.info(); return i.lettered < n && i.free >= i.layers - i.lettered; }, before.lettered,
    { timeout: 180000, polling: 500 }).then(() => true, () => false);
  const after = await page.evaluate(() => window.__boot.game.world.signs.info());
  ok(before.lettered > 0 && gone, 'far away their chunks unload and the layers are handed back (' + before.lettered + ' lettered, then ' + after.lettered + '; ' + after.free + ' of ' + after.layers + ' free)');
} catch (e) {
  ok(false, 'the browser checks ran: ' + String(e && e.stack || e).slice(0, 600));
}
ok(!errors.length, 'no console errors' + (errors.length ? ': ' + [...new Set(errors)].slice(0, 5).join(' | ').slice(0, 800) : ''));
await browser.close();
await done(0);
"""


def browser_part(cfg, keep):
    node = shutil.which("node")
    if not node:
        print("     (Node.js not installed: the browser check is skipped)")
        return
    tmp = tempfile.mkdtemp(prefix="signs_browser_")
    out_dir = os.path.join(cfg["data"], "shots")
    os.makedirs(out_dir, exist_ok=True)
    try:
        with open(os.path.join(tmp, "cfg.json"), "w") as f:
            json.dump(cfg, f)
        with open(os.path.join(tmp, "run.mjs"), "w") as f:
            f.write(BROWSER_JS)
        port = 18000 + os.getpid() % 2000
        r = subprocess.run([node, os.path.join(tmp, "run.mjs"), ROOT, os.path.join(tmp, "cfg.json"), out_dir, str(port)], capture_output=True, text=True,
                           timeout=3600, cwd=ROOT)
        try:
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            check(False, "the browser check ran (%s)" % (r.stderr.strip()[-800:] or r.stdout.strip()[-800:]))
            return
        if isinstance(res, dict) and res.get("skip"):
            print("     (%s: the browser check is skipped)" % res["skip"])
            return
        for good, what in res:
            check(good, what)
        print("     screenshots in %s" % out_dir if keep else "     (screenshots: run with --keep to keep them)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    seed = int(args[0]) if args else 1234
    t0 = time.time()
    print("-- the lettering code (Node)")
    node_part()
    print("-- the server")
    data = tempfile.mkdtemp(prefix="signs_")
    app = None
    try:
        cfg, app = server_part(seed, data)
        if app is not None:
            app.unload()
            app = None
        if cfg and "--no-browser" not in sys.argv:
            print("-- the browser")
            browser_part(cfg, "--keep" in sys.argv)
    finally:
        if app is not None:
            try:
                app.unload()
            except Exception:
                pass
        try:
            from sentient.persist import writer
            writer.flush()
        except Exception:
            pass
        if "--keep" not in sys.argv:
            shutil.rmtree(data, ignore_errors=True)
        else:
            print("     the world is kept in %s" % data)
    print("%s in %ds" % ("ALL OK" if not FAILS else "%d FAILED" % len(FAILS), time.time() - t0))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
