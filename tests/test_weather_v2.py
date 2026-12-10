"""Weather v2: what the weather leaves on the ground, and that it is all saved.

    python tests/test_weather_v2.py [seed]        (about a minute; the browser check needs Node.js)

  * the regional snow depth grows while it snows (faster the colder) and shrinks while it is warm; wet ground
    follows rain and dries out;
  * snow is laid evenly: every column carries exactly the snow its fixed threshold gives for the depth (no random
    speckles), the cover spreads in coherent patches as the depth grows and is complete past a layer, deepens
    later, starts at a visible layer (never a hairline on the ground), stays thin on leaves, never lies in hot lands
    and lies deeper in cold ones and up high;
  * it is laid as the game runs (a few chunks per tick, nearest first) and keeps to the tick budget;
  * never under a roof: a slab of stone over the ground keeps the ground below bare while snow lies on top, and the
    browser's mesher marks the faces under it as out of the sky (no white, wet or rain look there); people under a
    roof of stairs count as sheltered;
  * it melts away completely in warm weather and the grass and flowers it buried come back;
  * still water freezes over in a long frost and thaws again;
  * the whole weather state (fields, air masses, cyclones, snow, wetness, frost, the random generator, an admin
    override) survives a save and reload exactly; a world saved without weather.json still loads;
  * in the browser code (run in Node): biome tints differ, desert ground shows no snow even beside a snowy biome,
    and the ambient particles (steam, smoke, embers, fireflies, falling leaves) all live in the air at once, rise
    and land as they should.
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

    def send_json(self, m):
        self.out.append(m)

    def send_text(self, t):
        pass


def join(app, around=3):
    s = app.session
    s.stop()
    conn = app.connect(FakeWS())
    s._handle(conn, {"t": "join"})
    w = s.world
    p = s.player
    cx, cz = int(p.pos[0]) >> 4, int(p.pos[2]) >> 4
    for dx in range(-around, around + 1):
        for dz in range(-around, around + 1):
            w.request(cx + dx, cz + dz)
    for dx in range(-around, around + 1):
        for dz in range(-around, around + 1):
            w.wait_chunk(cx + dx, cz + dz, 30)
    return s, conn


def columns(s, R=3):
    """Every loaded column near the player: (chunk, col index, x, z)."""
    w = s.world
    p = s.player
    cx, cz = int(p.pos[0]) >> 4, int(p.pos[2]) >> 4
    out = []
    for dx in range(-R, R + 1):
        for dz in range(-R, R + 1):
            c = w.chunks.get((cx + dx, cz + dz))
            if c is None:
                continue
            for col in range(256):
                out.append((c, col, c.cx * 16 + (col >> 4), c.cz * 16 + (col & 15)))
    return out


def sync_all(s):
    wx = s.weather
    n = 0
    for c in list(s.world.chunks.values()):
        n += wx.sync_chunk(c)
    return n


def column_state(c, col, W):
    """(snow meta or -1, support y, support kind) of a column as the weather sees it."""
    from sentient.world.chunk import H
    y = c.heightmap[col]
    if y == 255:
        return -1, None, 0
    base = col * H
    top = c.ids[base + y]
    if top == W.SNOW:
        sup_y = y - 1
        return c.meta[base + y], sup_y, W._SUPPORT[c.ids[base + sup_y]]
    if top in W._COVER:
        sy = y - 1 if (top == W.GRASS_TIP and c.ids[base + y - 1] in W._COVER) else y
        return -1, sy - 1, W._SUPPORT[c.ids[base + sy - 1]]
    return -1, y, W._SUPPORT[top]


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 777
    from sentient.app import App
    from sentient.persist import writer
    from sentient.sim import weather as W
    from sentient.world import blocks as B
    from sentient.world.worldmap import BIOME_ID, BIOMES
    data = tempfile.mkdtemp(prefix="weather_")
    t0 = time.time()
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Snow", "seed": seed, "size": 2048})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn = join(app)
        s.player.body.god = True
        wx = s.weather
        w = s.world
        n = wx.G * wx.G

        # ---- the regional snow depth and wet ground
        wx.snow = [0.0] * n
        wx.wet = [0.0] * n
        wx.override = {"kind": "snow", "until": 1e18}
        depths = []
        for _ in range(6):
            wx.update(50.0)                        # a game hour
            depths.append(sum(wx.snow) / n)
        check(all(b > a for a, b in zip(depths, depths[1:])) and depths[-1] > 3.0,
              "snow depth grows hour by hour while it snows: %s layers" % ", ".join("%.2f" % d for d in depths))
        cold = W.Weather._ground.__code__ is not None
        wx.temp = [-12.0] * n
        wx.precip = [0.8] * n
        wx.snow = [0.0] * n
        wx._ground(50.0)
        d_cold = wx.snow[0]
        wx.temp = [0.0] * n
        wx.snow = [0.0] * n
        wx._ground(50.0)
        d_mild = wx.snow[0]
        check(cold and d_cold > d_mild > 0, "dry cold snow piles up faster (%.2f layers an hour at -12 C, %.2f at 0 C)" % (d_cold, d_mild))
        wx.override = {"kind": "clear", "until": 1e18}
        wx.snow = [4.0] * n
        wx.cloud = [0.0] * n
        wx.precip = [0.0] * n
        melt = []
        for t in (1.0, 5.0, 12.0):
            wx.temp = [t] * n
            before = wx.snow[0]
            wx._ground(50.0)
            melt.append(before - wx.snow[0])
        check(melt[0] < melt[1] < melt[2], "it melts while warm, faster the warmer (%s layers an hour at 1, 5, 12 C)" % ", ".join("%.2f" % m for m in melt))
        wx.temp = [12.0] * n
        wx.precip = [0.7] * n
        wx.wet = [0.0] * n
        wx._ground(25.0)
        wet_rain = wx.wet[0]
        wx.precip = [0.0] * n
        wx.temp = [22.0] * n
        for _ in range(8):
            wx._ground(50.0)
        check(wet_rain > 0.3 and wx.wet[0] < 0.05, "rain wets the ground (%.2f in half an hour) and sun dries it (%.2f later)" % (wet_rain, wx.wet[0]))

        # ---- even accumulation by fixed thresholds
        wx.override = None
        cols = columns(s)
        cover_plants = {}
        for c, col, x, z in cols:
            y = c.heightmap[col]
            if y != 255 and c.ids[col * 128 + y] in W._COVER:
                cover_plants[(x, z)] = (y, c.ids[col * 128 + y], c.meta[col * 128 + y], c.tiles.get(col * 128 + y))
        wx.snow = [0.0] * n
        sync_all(s)
        stages = {}
        bad_exact = 0
        for depth in (0.45, 0.55, 0.65, 0.75, 1.15, 2.6):
            wx.snow = [depth] * n
            sync_all(s)
            covered = total = hair = leaf_deep = 0
            metas = {}
            grid = {}
            for c, col, x, z in cols:
                meta, sup_y, kind = column_state(c, col, W)
                if kind not in (1, 2) or sup_y is None:
                    continue
                biome = c.biomes[col]
                if W.SNOW_F[biome] < 0.99 or W.SNOW_F[biome] > 1.01 or sup_y > 78:
                    continue                    # compare like with like: ordinary lowland columns
                if wx._perm(biome, sup_y) >= 0:
                    continue
                total += 1
                want = wx.target_meta(x, z, sup_y, biome, kind)
                if want != meta:
                    bad_exact += 1
                if meta >= 0:
                    covered += 1
                    metas[meta] = metas.get(meta, 0) + 1
                    if meta == 0 and kind == 1:
                        hair += 1
                    if kind == 2 and meta > 1:
                        leaf_deep += 1
                grid[(x, z)] = meta >= 0
            same = pairs = 0
            for (x, z), v in grid.items():
                if not v:
                    continue
                for dx, dz in ((1, 0), (0, 1), (-1, 0), (0, -1)):
                    o = grid.get((x + dx, z + dz))
                    if o is not None:
                        pairs += 1
                        same += o
            stages[depth] = (covered / max(1, total), same / max(1, pairs), metas, hair, leaf_deep, total)
        check(bad_exact == 0, "every column carries exactly the snow its threshold gives for the depth (%d mismatches)" % bad_exact)
        f = [stages[d][0] for d in (0.45, 0.75, 1.15, 2.6)]
        check(f[0] < f[1] < f[2] and f[0] > 0.05 and f[2] > 0.98,
              "the cover spreads as the depth grows: %s of %d open lowland columns" % (", ".join("%d%%" % round(v * 100) for v in f), stages[0.45][5]))
        coh = min(stages.values(), key=lambda v: abs(v[0] - 0.5))
        check((coh[1] - coh[0]) / max(0.01, 1 - coh[0]) > 0.35,
              "it spreads in patches, not speckles: at %d%% cover a covered column's neighbour is covered %d%% of the time"
              % (round(coh[0] * 100), round(coh[1] * 100)))
        check(all(stages[d][3] == 0 for d in stages), "the first snow on the ground is a visible layer (no hairline layers on the ground)")
        check(all(stages[d][4] == 0 for d in stages), "snow on leaves stays a thin layer")
        deep = stages[2.6][2]
        check(sum(v for k, v in deep.items() if k >= 2) > 0 and max(deep) <= 3, "it deepens later (metas at 2.6 layers: %s)" % sorted(deep.items()))
        # by biome and height
        check(all(wx.target_meta(100, 100, 64, BIOME_ID[b]) == -1 for b in ("desert", "savanna", "jungle", "badlands", "tropical_beach")),
              "snow never lies in hot lands, however deep it is")
        wx.snow = [0.62] * n
        t_cold = sum(wx.target_meta(x, 9, 64, BIOME_ID["taiga"]) >= 0 for x in range(0, 400))
        t_mild = sum(wx.target_meta(x, 9, 64, BIOME_ID["plains"]) >= 0 for x in range(0, 400))
        t_high = sum(wx.target_meta(x, 9, 108, BIOME_ID["plains"]) >= 0 for x in range(0, 400))
        check(t_cold > t_mild and t_high > t_mild, "more snow in cold lands and up high (%d / %d / %d of 400 columns covered: taiga, plains, plains up high)"
              % (t_cold, t_mild, t_high))
        hot = [(c, col) for c, col, x, z in cols if W.SNOW_F[c.biomes[col]] == 0.0]
        if hot:
            wx.snow = [6.0] * n
            sync_all(s)
            check(all(column_state(c, col, W)[0] < 0 for c, col in hot), "no snow on the %d hot-land columns here" % len(hot))

        # ---- laid as the game runs, within the tick budget
        wx.snow = [0.0] * n
        sync_all(s)
        wx._synced = {}
        wx.snow = [1.3] * n
        times = []
        for _ in range(240):
            a = time.perf_counter()
            wx._lay_snow()
            times.append(time.perf_counter() - a)
            s.tick_n += 1
        laid = sum(1 for c, col, x, z in cols if column_state(c, col, W)[0] >= 0)
        times.sort()
        check(laid > 0.5 * len(cols), "the game loop lays it a few chunks per tick (%d columns covered after 12 s)" % laid)
        check(times[len(times) // 2] < 0.004 and times[-1] < 0.05, "laying snow keeps to the tick budget (median %.2f ms, worst %.1f ms)"
              % (times[len(times) // 2] * 1000, times[-1] * 1000))

        # ---- never under a roof
        wx.snow = [0.0] * n
        sync_all(s)
        p = s.player
        spot = None
        for c, col, x, z in cols:
            if abs(x - p.pos[0]) > 30 or abs(z - p.pos[2]) > 30:
                continue
            y = c.heightmap[col]
            if y == 255:
                continue
            ok = True
            for dx in range(-3, 4):
                for dz in range(-3, 4):
                    yy = w.surface_y(x + dx, z + dz)
                    if yy != y or not W._SUPPORT[w.get(x + dx, yy, z + dz)] == 1:
                        ok = False
            if ok:
                spot = (x, y, z)
                break
        check(spot is not None, "found open flat ground to build a roof over (%s)" % (spot,))
        if spot:
            x0, y0, z0 = spot
            stone = B.bid("stone")
            for dx in range(-3, 4):
                for dz in range(-3, 4):
                    w.set(x0 + dx, y0 + 5, z0 + dz, stone, 0, ("player", "test"))
            wx.snow = [2.0] * n
            sync_all(s)
            under = [w.get(x0 + dx, y0 + 1, z0 + dz) for dx in range(-2, 3) for dz in range(-2, 3)]
            on_top = [w.get(x0 + dx, y0 + 6, z0 + dz) for dx in range(-3, 4) for dz in range(-3, 4)]
            check(W.SNOW not in under, "no snow on the ground under the roof")
            check(on_top.count(W.SNOW) >= 40, "snow lies on the roof (%d of 49 columns)" % on_top.count(W.SNOW))
            stairs = B.bid("stairs_oak") if "stairs_oak" in B.BY_NAME else next(b["id"] for b in B.BLOCKS if b["shape"] == "stairs")
            w.set(x0, y0 + 5, z0, stairs, 0, ("player", "test"))
            check(wx.env_at((x0 + 0.5, y0 + 1.0, z0 + 0.5))["sheltered"], "someone under a roof of stairs is sheltered")
            for dx in range(-3, 4):
                for dz in range(-3, 4):
                    w.set(x0 + dx, y0 + 5, z0 + dz, 0, 0, ("player", "test"))

        # ---- it melts away and gives back what it buried
        wx.snow = [2.5] * n
        sync_all(s)
        buried = sum(1 for (x, z), v in cover_plants.items() if w.get(x, v[0], z) == W.SNOW or w.get(x, v[0] - 1, z) == W.SNOW)
        wx.override = {"kind": "clear", "until": 1e18}
        wx.temp = [14.0] * n
        for _ in range(12):
            wx._ground(50.0)
        check(max(wx.snow) == 0.0, "after warm hours the regional snow is gone")
        sync_all(s)
        left = sum(1 for c, col, x, z in cols if column_state(c, col, W)[0] >= 0 and wx._perm(c.biomes[col], column_state(c, col, W)[1] or 0) < 0)
        check(left == 0, "and so is every snow layer it laid (%d left)" % left)
        back = sum(1 for (x, z), v in cover_plants.items() if w.get(x, v[0], z) == v[1] and w.get_meta(x, v[0], z) == v[2])
        flowers = [(x, z, v) for (x, z), v in cover_plants.items() if v[3] and v[3].get("type") == "flower"]
        fl_back = sum(1 for x, z, v in flowers if (w.get_tile(x, v[0], z) or {}).get("genome") == v[3].get("genome"))
        check(buried > 10 and back == len(cover_plants), "the %d plants it buried came back (%d of %d)" % (buried, back, len(cover_plants)))
        if flowers:
            check(fl_back == len(flowers), "flowers came back with their genes (%d of %d)" % (fl_back, len(flowers)))

        # ---- ice on still water
        water = [(c, col, x, z) for c, col, x, z in cols if c.heightmap[col] != 255 and c.ids[col * 128 + c.heightmap[col]] == W.WATER
                 and (c.meta[col * 128 + c.heightmap[col]] & 15) == 0 and W.ICE_F[c.biomes[col]] > 0.5]
        if not water and spot:
            # no pond near: dig one where the roof stood
            x0, y0, z0 = spot
            for dx in range(-1, 2):
                for dz in range(-1, 2):
                    w.set(x0 + dx, y0 + 1, z0 + dz, 0, 0, ("player", "test"))
                    w.set(x0 + dx, y0, z0 + dz, W.WATER, 0, ("player", "test"))
            water = [(c, col, x, z) for c, col, x, z in cols if abs(x - x0) <= 1 and abs(z - z0) <= 1 and W.ICE_F[c.biomes[col]] > 0.5]
        if water:
            wx.frost = [3.0] * n
            sync_all(s)
            frozen = sum(1 for c, col, x, z in water if c.ids[col * 128 + c.heightmap[col]] == W.ICE)
            wx.frost = [0.0] * n
            sync_all(s)
            thawed = sum(1 for c, col, x, z in water if c.ids[col * 128 + c.heightmap[col]] == W.WATER)
            check(frozen == len(water) and thawed == len(water), "still water freezes in a long frost and thaws again (%d of %d, then %d)"
                  % (frozen, len(water), thawed))
        else:
            print("     (no still water near: ice not checked)")

        # ---- the weather API the people use is unchanged
        st = wx.sample(p.pos[0], p.pos[2])
        env = wx.env_at(p.pos)
        state = wx.state(p.pos)
        check(all(k in st for k in ("temp", "hum", "cloud", "precip", "kind", "wind", "speed", "press", "front", "storm", "blizzard", "fog"))
              and all(k in env for k in ("temp_c", "wet", "raining", "sheltered", "storm")) and "label" in state and "snow" in state,
              "sample / env_at / state keep their fields (and state carries the snow and wet ground)")

        # ---- save and restore exactly
        wx.override = {"kind": "rain", "until": s.clock.t + 5000}
        for _ in range(3):
            wx.update(30.0)
        wx.snow = [round(0.37 * (i % 7), 3) for i in range(n)]
        wx.wet = [round(0.11 * (i % 9), 3) for i in range(n)]
        wx.frost = [round(0.2 * (i % 5), 3) for i in range(n)]
        sync_all(s)
        snow_blocks = {(c.cx, c.cz, col): c.meta[col * 128 + c.heightmap[col]] for c, col, x, z in cols
                       if c.heightmap[col] != 255 and c.ids[col * 128 + c.heightmap[col]] == W.SNOW}
        before = json.loads(json.dumps(wx.to_json()))
        rnd_next = wx.rng.random()
        wx.rng.setstate((before["rng"][0], tuple(before["rng"][1]), before["rng"][2]))
        app.unload()
        with open(os.path.join(data, "saves", "Snow", "weather.json"), "r", encoding="utf-8") as fh:
            saved = json.load(fh)
        diff = [k for k in before if before[k] != saved.get(k)]
        check(not diff, "weather.json holds the whole weather state (%s)" % (", ".join(diff) if diff else "all %d fields" % len(before)))
        # reload without letting the game loop run, so the state is seen exactly as it was restored
        from sentient.sim.session import Session
        start = Session.start
        Session.start = lambda self: None
        try:
            app.load_world("Snow")
            while not (app.job.get("done") or app.job.get("error")):
                time.sleep(0.2)
        finally:
            Session.start = start
        s, conn = join(app)
        wx = s.weather
        after = json.loads(json.dumps(wx.to_json()))
        diff = [k for k in before if before[k] != after.get(k)]
        check(not diff, "the weather state comes back exactly (%s)" % (", ".join(diff) if diff else "fields, air masses, cyclones, snow, wet, frost, override, timers"))
        check(wx.rng.random() == rnd_next, "the weather's random generator carries on where it was")
        kept = sum(1 for (cx, cz, col), m in snow_blocks.items()
                   if (lambda c: c is not None and c.ids[col * 128 + c.heightmap[col]] == W.SNOW and c.meta[col * 128 + c.heightmap[col]] == m)(s.world.chunks.get((cx, cz))))
        check(kept == len(snow_blocks), "the snow lying in the world is still there (%d of %d columns)" % (kept, len(snow_blocks)))
        st = s.weather.state(s.player.pos)
        check(st["kind"] == "rain", "an admin override still holds after the reload (%s)" % st["kind"])
        # a world saved before the weather kept its state
        app.unload()
        os.remove(os.path.join(data, "saves", "Snow", "weather.json"))
        app.load_world("Snow")
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        check(app.session is not None and not app.job.get("error"), "a world saved without weather.json loads")
        s, conn = join(app, around=1)
        wx = s.weather
        check(len(wx.snow) == n and all(v >= 0 for v in wx.snow) and wx.override is None, "with a fresh weather (spun up from its climate)")
        for _ in range(40):
            s._tick(0.05)
        check(True, "and runs")
        app.unload()

        # ---- the browser's mesher: faces under a roof are out of the sky, biome tints differ
        node_check()
    finally:
        try:
            writer.flush()
        except Exception:
            pass
        shutil.rmtree(data, ignore_errors=True)
    print("%s in %ds" % ("ALL OK" if not FAILS else "%d FAILED" % len(FAILS), time.time() - t0))
    return 1 if FAILS else 0


NODE_JS = r"""
import fs from 'fs';
const blocks = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const B = Object.fromEntries(blocks.map((b) => [b.name, b.id]));
let out = null;
globalThis.self = { postMessage: (m) => { out = m; } };
await import('./mesher.mjs');
const faces = new Uint16Array(blocks.length * 6), front = new Int32Array(blocks.length).fill(-1), colors = blocks.map((b) => b.color);
self.onmessage({ data: { type: 'init', blocks, faces, front, colors } });
const W = 32, H = 128, P = 8;
const ids = new Uint16Array(W * W * H), meta = new Uint8Array(W * W * H), bio = new Uint8Array(W * W);
// grass ground at y 10 everywhere; a stone roof at y 14 over chunk-local x 4..9, z 4..9; west half desert, east half jungle
for (let x = 0; x < W; x++) for (let z = 0; z < W; z++) {
  for (let y = 0; y <= 10; y++) ids[(x * W + z) * H + y] = y === 10 ? B.grass : B.dirt;
  bio[x * W + z] = x < P + 8 ? 13 : 15;
  const lx = x - P, lz = z - P;
  if (lx >= 4 && lx <= 9 && lz >= 4 && lz <= 9) ids[(x * W + z) * H + 14] = B.stone;
  // a stone post in the open and one under the roof
  if ((lx === 13 && lz === 3) || (lx === 6 && lz === 6)) { ids[(x * W + z) * H + 11] = B.stone; ids[(x * W + z) * H + 12] = B.stone; }
}
self.onmessage({ data: { type: 'mesh', key: '0,0', cx: 0, cz: 0, pad: P, ids, meta, bio, tiles: {}, version: 0 } });
if (out.type === 'error') { console.log(JSON.stringify({ error: out.error })); process.exit(0); }
const o = out.opaque;
const res = { under: [], open: [], tintW: null, tintE: null, wallOpen: [], wallRoofed: [] };
for (let i = 0; i < o.pos.length / 3; i++) {
  if (o.nor[i * 4 + 1] === 0 && o.pos[i * 3 + 1] === 13 * 16) {                     // the posts' sides, top edge
    const x = o.pos[i * 3] / 16, z = o.pos[i * 3 + 2] / 16, e = o.light[i * 4 + 2] >> 2;
    if (x >= 13 && x <= 14 && z >= 3 && z <= 4) res.wallOpen.push(e);
    if (x >= 6 && x <= 7 && z >= 6 && z <= 7) res.wallRoofed.push(e);
  }
  if (o.nor[i * 4 + 1] !== 1 || o.pos[i * 3 + 1] !== 11 * 16) continue;          // grass tops (y 11 * 16)
  const x = o.pos[i * 3] / 16, z = o.pos[i * 3 + 2] / 16;
  const e = (o.light[i * 4 + 2] >> 2) / 63;
  if (x >= 5.5 && x <= 8.5 && z >= 5.5 && z <= 8.5) res.under.push(e);
  else if ((x <= 2 || x >= 13) && (z <= 2 || z >= 13)) res.open.push(e);
  if (x === 1 && z === 8) res.tintW = [o.tint[i * 4], o.tint[i * 4 + 1], o.tint[i * 4 + 2], o.tint[i * 4 + 3]];
  if (x === 15 && z === 8) res.tintE = [o.tint[i * 4], o.tint[i * 4 + 1], o.tint[i * 4 + 2], o.tint[i * 4 + 3]];
}
// a second chunk: desert to the west, tundra to the east - no snow byte at all on desert ground, even right at the
// border where the blended snow factor is above zero; tundra ground carries it, rising away from the border
for (let x = 0; x < W; x++) for (let z = 0; z < W; z++) {
  bio[x * W + z] = x < P + 8 ? 13 : 10;
  ids[(x * W + z) * H + 14] = 0; ids[(x * W + z) * H + 11] = 0; ids[(x * W + z) * H + 12] = 0;
}
self.onmessage({ data: { type: 'mesh', key: '1,0', cx: 1, cz: 0, pad: P, ids, meta, bio, tiles: {}, version: 0 } });
if (out.type === 'error') { console.log(JSON.stringify({ error: out.error })); process.exit(0); }
const o2 = out.opaque;
let desertMax = -1, tundraMin = 99, tundraNear = 0, tundraFar = 0;
for (let i = 0; i < o2.pos.length / 3; i++) {
  if (o2.nor[i * 4 + 1] !== 1 || o2.pos[i * 3 + 1] !== 11 * 16) continue;
  const x = o2.pos[i * 3] / 16, sf = o2.light[i * 4 + 3] & 31;
  if (x <= 7) desertMax = Math.max(desertMax, sf);
  if (x >= 9) tundraMin = Math.min(tundraMin, sf);
  if (x === 9) tundraNear = Math.max(tundraNear, sf);
  if (x === 16) tundraFar = Math.max(tundraFar, sf);
}
console.log(JSON.stringify({ under: Math.max(...res.under), open: Math.min(...res.open), nu: res.under.length, no: res.open.length, tintW: res.tintW, tintE: res.tintE,
  wallOpen: res.wallOpen, wallRoofed: res.wallRoofed, desertMax, tundraMin, tundraNear, tundraFar }));
"""


PARTICLES_JS = r"""
// web/js/particles.js on a flat meadow (ground top at y 61) with two coffee cups, a chimney, a campfire and maple
// leaves overhead, on an autumn night: steam, smoke, embers and fireflies must all be in the air at once, rise as
// they should, and leaves must fall and land
globalThis.document = { createElement: () => ({ width: 0, height: 0, getContext: () => ({ fillRect() {}, set fillStyle(v) {} }) }) };
const { Particles } = await import('./particles.mjs');
const { EK } = await import('./emitters.mjs');
const { BIOME_ID } = await import('./biomes.mjs');
const em = [2, 61, 2, EK.cup, 1, 3, 61, 2, EK.cup, 1, 8, 64, 8, EK.chimney, 2, 12, 60, 12, EK.campfire, 3];
for (let i = 0; i < 30; i++) em.push(i % 16, 63, (i * 7) % 16, EK.maple, 4);
const chunks = new Map([['0,0', { cx: 0, cz: 0, emit: new Int16Array(em), ids: true, biomes: new Uint8Array(256).fill(BIOME_ID.meadow) }]]);
const world = { emitVersion: 1, chunk: (cx, cz) => chunks.get(cx + ',' + cz) || null, get: (x, y, z) => (y <= 60 ? 1 : 0),
  lightAt: () => [15, 0], rainHeight: () => 61 };
const reg = { blocks: [{ solid: false, shape: 'none', tags: [] }, { solid: true, shape: 'cube', tags: [], tint: 'grass' }] };
const P = new Particles({ world, reg, settings: { graphics: { weather_particles: true, ambient_particles: true } } }, { add() {} });
const cam = { x: 6, y: 63, z: 6 };
const env = { wind: [1, 0], windSpeed: 1, wind01: 0.3, daylight: 0.2, night: 0.9, season: 'autumn', temp: 15, raining: 0, density: 1 };
const kinds = ['leaf', 'petal', 'steam', 'smoke', 'ember', 'firefly'];
const top = { steam: 0, smoke: 0 }, most = {};
let landed = 0;
for (let f = 0; f < 630; f++) {
  P.update(1 / 30, cam, env);
  const c = {};
  for (const pool of [P.soft, P.glow]) for (let i = 0; i < pool.n; i++) {
    const o = i * 24, k = kinds[pool.p[o + 17]];
    c[k] = (c[k] || 0) + 1;
    if (k in top) top[k] = Math.max(top[k], pool.p[o + 1]);
    if (k === 'leaf' && pool.p[o + 4] === 0 && pool.p[o + 1] < 61.1) landed++;
  }
  for (const k in c) most[k] = Math.max(most[k] || 0, c[k]);
}
console.log(JSON.stringify({ most, top, landed, drawn: P.soft.geo.instanceCount === P.soft.n && P.glow.geo.instanceCount === P.glow.n }));
"""


WORLD_JS = r"""
// web/js/world.js: a chunk's data comes over HTTP and block edits over the socket, so snow laid (or melting) while
// a chunk is on its way must not be lost: the edit is kept and replayed when the chunk arrives
import fs from 'fs';
const blocks = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const { setup } = await import('./shapes.mjs');
setup(blocks);
const { World, VOL } = await import('./world.mjs');
const id = Object.fromEntries(blocks.map((b) => [b.name, b.id]));
const w = new World({});
const at = (c, x, y, z) => c.ids[((((x & 15) << 4) | (z & 15)) * 128) + y];
w.loading.set('0,0', {});
w.set(3, 70, 5, id.snow_layer, 1, null);          // arrives first: the chunk is still loading
w.set(4, 70, 5, id.snow_layer, 1, null);
w.set(4, 70, 5, 0, 0, null);                      // and melts again before the chunk is in
w.set(40, 70, 5, id.snow_layer, 1, null);         // a chunk nobody asked for: nothing kept
const kept = (w.pendingEdits.get("0,0") || []).length, keys = w.pendingEdits.size;
const buf = new ArrayBuffer(20 + VOL * 3);
const dv = new DataView(buf);
'SWC1'.split('').forEach((ch, i) => dv.setUint8(i, ch.charCodeAt(0)));
dv.setInt32(4, 0, true); dv.setInt32(8, 0, true); dv.setUint32(12, 1, true); dv.setUint32(16, 0, true);
w._ingest(0, 0, buf);
w.loading.delete('0,0');
const c = w.chunk(0, 0);
console.log(JSON.stringify({ kept, keys, a: at(c, 3, 70, 5), b: at(c, 4, 70, 5), snow: id.snow_layer, left: w.pendingEdits.size }));
"""


def node_check():
    node = shutil.which("node")
    if not node:
        print("     (Node.js not installed: the mesher check is skipped)")
        return
    from sentient.world import blocks as B
    tmp = tempfile.mkdtemp(prefix="mesh_")
    try:
        import re
        three = os.path.join(ROOT, "web", "lib", "three.module.min.js").replace("\\", "/")
        for name, src in (("shapes.mjs", "shapes.js"), ("biomes.mjs", "biomes.js"), ("emitters.mjs", "emitters.js"), ("mesher.mjs", "mesher_worker.js"),
                          ("particles.mjs", "particles.js"), ("util.mjs", "util.js"), ("world.mjs", "world.js"), ("net.mjs", "net.js"),
                          ("cloudfield.mjs", "cloudfield.js")):
            with open(os.path.join(ROOT, "web", "js", src), "r", encoding="utf-8") as f:
                txt = re.sub(r"from '\./([a-z_]+)\.js'", r"from './\1.mjs'", f.read())
            txt = txt.replace("from 'three'", "from 'file://%s'" % three)
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(txt)
        with open(os.path.join(tmp, "particles_run.mjs"), "w", encoding="utf-8") as f:
            f.write(PARTICLES_JS)
        r = subprocess.run([node, os.path.join(tmp, "particles_run.mjs")], capture_output=True, text=True, timeout=60, cwd=tmp)
        try:
            pr = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            pr = None
        if pr is None:
            check(False, "the ambient particles ran in Node (%s)" % (r.stderr.strip()[-400:] or r.stdout.strip()[-400:]))
        else:
            m, top = pr["most"], pr["top"]
            check(m.get("steam", 0) >= 4 and m.get("smoke", 0) >= 8 and m.get("ember", 0) >= 2 and m.get("firefly", 0) >= 10 and pr["drawn"],
                  "ambient particles fill the air together: steam, smoke, embers and fireflies (%s)" % json.dumps(m, sort_keys=True))
            check(top["steam"] > 61.5 and top["smoke"] > 70 and pr["landed"] > 0,
                  "steam curls up from the cups, smoke climbs from the chimney, and falling leaves land (steam to %.1f, smoke to %.1f)"
                  % (top["steam"], top["smoke"]))
        with open(os.path.join(tmp, "blocks.json"), "w", encoding="utf-8") as f:
            json.dump(B.client_registry(), f)
        with open(os.path.join(tmp, "world_run.mjs"), "w", encoding="utf-8") as f:
            f.write(WORLD_JS)
        r = subprocess.run([node, os.path.join(tmp, "world_run.mjs"), os.path.join(tmp, "blocks.json")], capture_output=True, text=True, timeout=60, cwd=tmp)
        try:
            wr = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            wr = None
        if wr is None:
            check(False, "the browser's world ran in Node (%s)" % (r.stderr.strip()[-400:] or r.stdout.strip()[-400:]))
        else:
            check(wr["kept"] == 3 and wr["keys"] == 1 and wr["a"] == wr["snow"] and wr["b"] == 0 and wr["left"] == 0,
                  "snow laid or melted while a chunk streams in is kept and replayed when it arrives (%s)" % json.dumps(wr, sort_keys=True))
        with open(os.path.join(tmp, "run.mjs"), "w", encoding="utf-8") as f:
            f.write(NODE_JS)
        with open(os.path.join(tmp, "blocks.json"), "w", encoding="utf-8") as f:
            json.dump(B.client_registry(), f)
        r = subprocess.run([node, os.path.join(tmp, "run.mjs"), os.path.join(tmp, "blocks.json")], capture_output=True, text=True, timeout=60, cwd=tmp)
        try:
            res = json.loads(r.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            check(False, "the mesher ran in Node (%s)" % (r.stderr.strip()[-400:] or r.stdout.strip()[-400:]))
            return
        if res.get("error"):
            check(False, "the mesher ran in Node (%s)" % res["error"][:400])
            return
        check(res["nu"] > 0 and res["under"] == 0.0, "the browser marks ground under a roof as out of the sky (%d faces, exposure %.2f)" % (res["nu"], res["under"]))
        check(res["no"] > 0 and res["open"] == 1.0, "and open ground as under the sky (%d faces, exposure %.2f)" % (res["no"], res["open"]))
        wo, wr = res.get("wallOpen") or [], res.get("wallRoofed") or []
        check(wo and all(e == 3 for e in wo) and wr and all(e == 0 for e in wr),
              "walls in the open get wet (and carry the snow on top), walls under a roof do not (%s / %s)" % (sorted(set(wo)), sorted(set(wr))))
        tw, te = res["tintW"], res["tintE"]
        check(tw and te and tw[3] == 1 and te[3] == 1 and tw[0] > te[0] and te[1] > tw[2],
              "grass takes its biome's colour (desert %s, jungle %s)" % (tw and tw[:3], te and te[:3]))
        check(res.get("desertMax") == 0 and res.get("tundraMin", 0) > 0 and res.get("tundraFar", 0) > res.get("tundraNear", 99),
              "the browser shows no snow on desert ground even beside a snowy biome, and snow beyond the border fades in "
              "(desert %s, tundra %s at the border .. %s further in)" % (res.get("desertMax"), res.get("tundraNear"), res.get("tundraFar")))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
