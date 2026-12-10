"""World options (the New World screen): terrain types and sliders, eras, settlements and sites, larger worlds.

    python tests/test_world_options.py            (about three minutes)
    python tests/test_world_options.py slow       (also creates, plays, saves and reloads a 16384-block world: a few more)

Without options nothing changes:
  * the default options make exactly the world no options make (map, history, chunks), and a world's saved data carries
    no options unless they differ from the defaults; unknown or broken values fall back to the defaults.
Every terrain type and every era generates, with chunks, and each is what it says:
  * Pangaea is one landmass, the Archipelago many islands, the Highlands high, the Canyonlands red, dry, steep and banded
    (with arches and hoodoos), the Fjords cold with long coasts, the Great Rivers flat with many broad rivers and
    wetlands, the Frozen World under ice sheets and sea ice, the Tropical World green and hot, the Volcanic Isles
    cones with lava in their craters;
  * every era keeps its technology in its range, founds only its own peoples, invents its own inventions, builds only
    its kinds of town and its stores (no café in the ancient world, no scriptorium in the future one), and the future
    builds in tinted glass and neon.
Same seed and options, same world; the options change what they should (sea, mountains, rivers, climate, density, the
lost age, ruins, the hidden people, kinds of settlement); worlds reload with their options and regenerate the same chunks;
the Load list shows a world's type; the preview is quick; you can start in the wilderness or a capital.
Slow: a 16384-block world is created in reasonable time with its far towns dormant; walking up to one wakes and peoples
it; everything survives a save and reload.
"""
import hashlib
import json
import math
import os
import random
import shutil
import sys
import tempfile
import time
from collections import deque

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

FAILS = []
SEED = 4321
SIZE = 2048
GOLD_DEFAULT_2048 = {"map": "bcc800968b18c1bf", "hist": "1c89ec32e536b627"}     # seed 1234, no options (see defaults_checks)


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    if not ok:
        FAILS.append(what)


def dig(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def chunk_digest(wm, hist, cells):
    from sentient.world import terrain2
    ctx = terrain2.GenContext(wm.seed, wm.to_features(), hist.towns)
    out = []
    for cx, cz in cells:
        ch = terrain2.generate(ctx, cx, cz)
        out.append(hashlib.sha1(bytes(ch.ids) + bytes(ch.meta)).hexdigest())
    return out, ctx


def world(opts=None, seed=SEED, size=SIZE):
    from sentient.world.genesis import create_world
    wm, hist, _ = create_world(seed, size, options=opts)
    return wm, hist


def grid_stats(wm):
    from sentient.world.worldmap import BIOMES, SEA
    g = wm.grid
    G = g["G"]
    hb, bb = g["h"], g["b"]
    land = [i for i in range(G * G) if BIOMES[bb[i]] not in ("ocean", "deep_ocean")]
    landset = set(land)
    names = {}
    for i in land:
        names[BIOMES[bb[i]]] = names.get(BIOMES[bb[i]], 0) + 1
    # connected land masses (4-neighbour)
    seen = set()
    comps = []
    for i in land:
        if i in seen:
            continue
        q = deque([i])
        seen.add(i)
        n = 0
        while q:
            c = q.popleft()
            n += 1
            cx, cz = c % G, c // G
            for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, nz = cx + dx, cz + dz
                if 0 <= nx < G and 0 <= nz < G:
                    j = nz * G + nx
                    if j in landset and j not in seen:
                        seen.add(j)
                        q.append(j)
        comps.append(n)
    comps.sort(reverse=True)
    coast = sum(1 for i in land if any(0 <= (i % G) + dx < G and 0 <= (i // G) + dz < G and (i + dz * G + dx) not in landset
                                       for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1))))
    steep = sum(1 for i in land if (i % G) + 1 < G and abs(hb[i] - hb[i + 1]) >= 6)
    hs = sorted(hb[i] for i in land) or [SEA]
    return {"land": len(land) / float(G * G), "n": len(land), "comps": comps, "names": names, "coast": coast / max(1.0, len(land)),
            "steep": steep / max(1.0, len(land)), "hmed": hs[len(hs) // 2], "hp90": hs[int(len(hs) * 0.9)]}


def share(st, names):
    return sum(st["names"].get(n, 0) for n in names) / max(1.0, st["n"])


# ================================================================================================ no options, defaults
def defaults_checks():
    from sentient.world import options as O
    o = O.normalize({})
    check(O.map_opts(o) == {} and O.hist_opts(o) == {} and O.is_default(o), "the default options are no options")
    bad = O.normalize({"terrain": "moon", "era": 7, "sea": "lots", "mountains": 9, "kinds": ["castle"], "lost": -3, "hidden": "no"})
    check(bad["terrain"] == "continents" and bad["era"] == "mixed" and bad["sea"] == 0.0 and bad["mountains"] == 1.0
          and bad["kinds"] == O.DEFAULTS["kinds"] and bad["lost"] == 0.0 and bad["hidden"] is False,
          "unknown or broken values fall back to defaults (or the nearest valid value)")
    check(O.snap_size(2048) == 2048 and O.snap_size(8192) == 8192 and O.snap_size(16000) == 16384 and O.snap_size(32768) == 32768
          and O.snap_size("x") == 4096, "sizes snap to the offered ones (16384 and 32768 among them)")
    sc = O.schema()
    keys = {o_["key"] for sec in sc["sections"] for o_ in sec["options"]}
    check(set(O.DEFAULTS) <= keys and all(o_.get("desc") for sec in sc["sections"] for o_ in sec["options"]),
          "the New World screen is described option by option, each with a description")
    t0 = time.time()
    wm0, h0 = world(None)
    t1 = time.time()
    wm1, h1 = world(O.normalize({}))
    cells = [(int(t["x"]) // 16, int(t["z"]) // 16) for t in h0.towns[:3]] + [(37, 41), (90, 12), (5, 100)]
    d0, _ = chunk_digest(wm0, h0, cells)
    d1, _ = chunk_digest(wm1, h1, cells)
    f0, f1 = wm0.to_features(), wm1.to_features()
    check("opts" not in f0 and "opts" not in f1 and "opts" not in h1.to_json(), "a default world's saved map and history carry no options")
    check(dig(f0) == dig(f1) and dig(h0.to_json()) == dig(h1.to_json()) and d0 == d1,
          "default options make exactly the world no options make (map, history, %d chunks)" % len(cells))
    print("     (a %d world: %.1fs)" % (SIZE, t1 - t0))
    # ...and that world is the one made before world options existed: digests of the map and history of the default
    # 2048 world of seed 1234, recorded from the generation the options were added to (re-record them only for a deliberate
    # change of default generation-2 worlds - which must not happen: saved worlds regenerate their chunks from these)
    wm_g, h_g = world(None, seed=1234)
    fg = wm_g.to_features()
    fg.pop("opts", None)
    check(dig(fg)[:16] == GOLD_DEFAULT_2048["map"] and dig(h_g.to_json())[:16] == GOLD_DEFAULT_2048["hist"],
          "a default world is exactly the world made before options existed (recorded digests of its map and history)")


# ================================================================================================ terrain types
def terrain_checks():
    from sentient.world import terrain2
    from sentient.world import blocks as B
    from sentient.world.worldmap import SEA, BIOMES
    base_wm, base_h = world({"terrain": "continents"})
    base = grid_stats(base_wm)
    print("     continents: land %.2f, masses %s, median height %d, %d rivers" % (base["land"], base["comps"][:4], base["hmed"], len(base_wm.rivers)))
    results = {}
    for t in ("pangaea", "archipelago", "highlands", "canyonlands", "fjords", "great_rivers", "frozen", "tropical", "volcanic_isles"):
        t0 = time.time()
        wm, hist = world({"terrain": t})
        st = grid_stats(wm)
        results[t] = (wm, hist, st)
        rng = random.Random(3)
        cells = [(int(x["x"]) // 16, int(x["z"]) // 16) for x in hist.towns[:2]] + [(rng.randrange(128), rng.randrange(128)) for _ in range(4)]
        try:
            chunk_digest(wm, hist, cells)
            ok = True
        except Exception as e:
            ok = False
            print("     ", repr(e))
        check(ok and len(hist.towns) > 5 and wm.opts.get("terrain") == t,
              "%s: generates with its towns (%d) and chunks (%.1fs) - land %.2f, masses %s, median height %d, %d rivers" %
              (t, len(hist.towns), time.time() - t0, st["land"], st["comps"][:3], st["hmed"], len(wm.rivers)))
    st = results["pangaea"][2]
    check(st["comps"][0] >= 0.85 * st["n"], "pangaea is one landmass (%.0f%% of the land)" % (100.0 * st["comps"][0] / st["n"]))
    st = results["archipelago"][2]
    check(len([c for c in st["comps"] if c >= 3]) >= 8 and st["land"] < base["land"] * 0.75,
          "the archipelago is many islands (%d) over the sea" % len([c for c in st["comps"] if c >= 3]))
    st = results["highlands"][2]
    check(st["hmed"] >= base["hmed"] + 6 and st["hp90"] > base["hp90"], "the highlands stand higher (median %d vs %d)" % (st["hmed"], base["hmed"]))
    st = results["canyonlands"][2]
    dry = share(st, ("badlands", "desert", "savanna"))
    check(dry > 0.5 and st["steep"] > base["steep"] * 1.5, "the canyonlands are dry (%.0f%% badlands, desert, savanna) and steep (%.3f vs %.3f)"
          % (100 * dry, st["steep"], base["steep"]))
    st = results["fjords"][2]
    cold = share(st, ("snowy_taiga", "tundra", "taiga", "snowy_peaks", "mountains", "giant_taiga", "alpine_meadow"))
    check(cold > 0.4 and st["coast"] > base["coast"], "the fjords are cold (%.0f%%) with long coasts (%.3f vs %.3f)"
          % (100 * cold, st["coast"], base["coast"]))
    wm, hist, st = results["great_rivers"]
    check(len(wm.rivers) > len(base_wm.rivers) * 1.5 and st["hp90"] < base["hp90"] and share(st, ("swamp",)) > 0.05,
          "the great river plains are flat (90th percentile %d vs %d) with many rivers (%d vs %d) and wetlands (%.0f%%)"
          % (st["hp90"], base["hp90"], len(wm.rivers), len(base_wm.rivers), 100 * share(st, ("swamp",))))
    check(max(max(r["w"]) for r in wm.rivers) > max(max(r["w"]) for r in base_wm.rivers), "...and broad ones")
    wm, hist, st = results["frozen"]
    ice = sea_ice = 0
    rng = random.Random(5)
    for _ in range(4000):
        h, b, info = wm.column(rng.randrange(SIZE), rng.randrange(SIZE))
        if info:
            ice += 1 if info.get("ice") else 0
            sea_ice += 1 if info.get("sea_ice") else 0
    snowy = share(st, ("tundra", "snowy_taiga", "snowy_peaks", "taiga"))
    check(snowy > 0.45 and ice > 100 and sea_ice > 50, "the frozen world lies under ice sheets (%d of 4000 columns), sea ice (%d) and tundra (%.0f%%)"
          % (ice, sea_ice, 100 * snowy))
    st = results["tropical"][2]
    green = share(st, ("jungle", "savanna", "bamboo_forest", "tropical_beach", "swamp", "dark_forest"))
    check(green > 0.5 and share(st, ("tundra", "snowy_taiga")) < 0.02, "the tropical world is green and hot (%.0f%% jungle and the like)" % (100 * green))
    wm, hist, st = results["volcanic_isles"]
    from sentient.world import landforms as LF
    lava = 0
    volc = [v for v in wm._volc.values() if v] or []
    for i in range(0, SIZE // LF.VOLC_CELL + 1):
        for j in range(0, SIZE // LF.VOLC_CELL + 1):
            v = LF._volcano(wm, i, j)
            if v and v[6]:
                for k in range(40):
                    a = k * 0.6
                    h, b, info = wm.column(v[0] + math.cos(a) * k * 0.3, v[1] + math.sin(a) * k * 0.3)
                    lava += 1 if info and info.get("lava") else 0
    check(lava > 0 and st["names"].get("volcanic", 0) > 0, "the volcanic isles have cones with lava in their craters (%d crater columns)" % lava)
    # the shapes in the chunks: banded canyon walls, arches or hoodoos, glaciers of packed ice, a lava lake
    wm, hist, st = results["canyonlands"]
    ctx = terrain2.GenContext(wm.seed, wm.to_features(), hist.towns)
    forms = []
    for rx in range(SIZE // terrain2.FORM_REGION):
        for rz in range(SIZE // terrain2.FORM_REGION):
            forms += terrain2._region_forms(ctx, rx, rz)
    kinds = {f["kind"] for f in forms}
    check("arch" in kinds and "hoodoos" in kinds, "the canyonlands have natural arches (%d) and hoodoos (%d)"
          % (sum(1 for f in forms if f["kind"] == "arch"), sum(1 for f in forms if f["kind"] == "hoodoos")))
    arch = next((f for f in forms if f["kind"] == "arch"), None)
    if arch:
        ch = terrain2.generate(ctx, int(arch["x"]) // 16, int(arch["z"]) // 16)
        terra = set(B.TERRA.values()) | {B.bid("terracotta")}
        lx, lz = int(arch["x"]) - (int(arch["x"]) // 16) * 16, int(arch["z"]) - (int(arch["z"]) // 16) * 16
        ys = list(range(arch["y"] - 1, arch["y"] + arch["rise"] + arch["thick"] + 2))
        col = [ch.get(lx, y, lz) for y in ys]
        band = [y for y, c in zip(ys, col) if c in terra and y > arch["y"] + 2]
        gap = 0
        if band:
            y = min(band) - 1
            while y > arch["y"] - 2 and not B.SOLID[ch.get(lx, y, lz)]:
                gap += 1
                y -= 1
        check(bool(band) and gap >= 2, "an arch spans its middle in banded rock with open air beneath it (%d blocks of air)" % gap)
    n_terra = 0
    for (cx, cz) in [(int(t["x"]) // 16 + 6, int(t["z"]) // 16 + 6) for t in hist.towns[:6]]:
        ch = terrain2.generate(ctx, cx, cz)
        n_terra += sum(1 for v in ch.ids if v in set(B.TERRA.values()))
    check(n_terra > 200, "canyon country shows its coloured layers (%d banded blocks in six chunks)" % n_terra)
    wm, hist, st = results["frozen"]
    ctx = terrain2.GenContext(wm.seed, wm.to_features(), hist.towns)
    pk = 0
    for _ in range(40):
        x, z = rng.randrange(64, SIZE - 64), rng.randrange(64, SIZE // 2)
        h, b, info = wm.column(x, z)
        if info and info.get("ice"):
            ch = terrain2.generate(ctx, x // 16, z // 16)
            pk = sum(1 for v in ch.ids if v == B.bid("packed_ice"))
            break
    check(pk > 100, "an ice sheet is packed ice in the chunks (%d blocks)" % pk)


# ================================================================================================ eras
def era_checks():
    from sentient.world import history2 as H2
    from sentient.build.city_engine import plan_town, plot_blueprint, ERA_NO_STORES, ERA_STORES
    from sentient.world import blocks as B
    for era in ("ancient", "medieval", "renaissance", "industrial", "modern", "future"):
        t0 = time.time()
        wm, hist = world({"era": era})
        lo, hi = H2.ERA_TECH[era]
        living = [t for t in hist.towns if not t["destroyed"]]
        techs = [t["tech"] for t in living]
        known = [c["culture"] for c in hist.civs if not c.get("hidden")]
        types = {t["type"] for t in living}
        invs = {e["text"] for e in hist.events if e["type"] == "invention"}
        era_inv = [i[0] for i in H2.ERA_INVENTIONS[era]]
        check(all(lo - 1e-6 <= v <= hi + 1e-6 for v in techs) and all(t.get("era") == era for t in hist.towns),
              "%s: town technology in %.2f..%.2f (%.2f..%.2f) and every town knows its era" % (era, lo, hi, min(techs), max(techs)))
        check(set(known) <= set(H2.ERA_CULTURES[era]), "%s: only its own peoples rise (%s)" % (era, ", ".join(sorted(set(known)))))
        check(invs and all(any(i in txt for i in era_inv) for txt in invs), "%s: its own inventions (%d told)" % (era, len(invs)))
        if era in ("ancient", "medieval", "renaissance"):
            check(not (types & {"metropolis", "industrial"}), "%s: no metropolis, no factory town" % era)
        if era == "future":
            check("metropolis" in types, "future: metropolises")
        if era == "industrial":
            check("industrial" in types, "industrial: factory towns")
        # plans and buildings of a few towns
        bad_store = []
        era_found = set()
        glassy = 0
        n_bp = 0
        for t in sorted(living, key=lambda q: -q["pop"])[:4]:
            plan = plan_town(t, SEED)
            for pl in plan["plots"]:
                if pl.get("store") in ERA_NO_STORES[era]:
                    bad_store.append(pl["store"])
                if pl.get("store") in ERA_STORES[era]:
                    era_found.add(pl["store"])
                if pl.get("spec") and n_bp < 60:
                    bp = plot_blueprint(pl)
                    n_bp += 1
                    if era == "future":
                        glassy += sum(1 for v in bp.blocks.values() if (v[0] if isinstance(v, tuple) else v) in
                                      (B.bid("glass_tinted"), B.bid("facade_panel")) or (v[0] if isinstance(v, tuple) else v) in set(B.NEON.values()))
        check(not bad_store, "%s: no stores of another age (%s) - %d buildings built in %.1fs" % (era, ", ".join(sorted(set(bad_store))) or "none",
                                                                                            n_bp, time.time() - t0))
        check(len(era_found) >= 2, "%s: the stores of the age (%s)" % (era, ", ".join(sorted(era_found)) or "none"))
        if era == "future":
            check(glassy > 500, "future: towns of tinted glass, panels and neon (%d blocks)" % glassy)


# ================================================================================================ determinism and sliders
def slider_checks():
    from sentient.world.worldmap import BIOMES
    o = {"terrain": "highlands", "era": "medieval", "rugged": 0.5, "rivers": 0.5, "lost": 1.5}
    wm1, h1 = world(o)
    wm2, h2 = world(dict(o))
    cells = [(int(t["x"]) // 16, int(t["z"]) // 16) for t in h1.towns[:2]] + [(20, 30), (70, 90)]
    check(dig(wm1.to_features()) == dig(wm2.to_features()) and dig(h1.to_json()) == dig(h2.to_json())
          and chunk_digest(wm1, h1, cells)[0] == chunk_digest(wm2, h2, cells)[0], "same seed and options, same world (map, history, chunks)")
    lo = grid_stats(world({"sea": -1.0})[0])
    hi = grid_stats(world({"sea": 1.0})[0])
    check(lo["land"] > hi["land"] + 0.15, "the sea slider: mostly land %.2f vs mostly sea %.2f" % (lo["land"], hi["land"]))
    m0 = grid_stats(world({"mountains": -1.0})[0])
    m1 = grid_stats(world({"mountains": 1.0})[0])
    check(m1["hp90"] > m0["hp90"] + 5, "the mountain slider: 90th-percentile height %d vs %d" % (m1["hp90"], m0["hp90"]))
    r0 = world({"rivers": -1.0})[0]
    r1 = world({"rivers": 1.0})[0]
    check(len(r1.rivers) > len(r0.rivers), "the river slider: %d vs %d rivers" % (len(r1.rivers), len(r0.rivers)))
    c0 = grid_stats(world({"climate": -1.0})[0])
    c1 = grid_stats(world({"climate": 1.0})[0])
    cold = ("tundra", "snowy_taiga", "snowy_peaks", "taiga")
    check(share(c0, cold) > share(c1, cold) + 0.2, "the climate slider: colder %.0f%% snowy vs warmer %.0f%%" % (100 * share(c0, cold), 100 * share(c1, cold)))
    d0 = world({"density": -1.0})[1]
    d1 = world({"density": 1.0})[1]
    check(len(d1.towns) > len(d0.towns) * 1.5, "the settlement slider: dense %d vs sparse %d towns" % (len(d1.towns), len(d0.towns)))
    l0, _ = world({"lost": 0.0})
    l2, _ = world({"lost": 2.0})
    lk, _ = world({"lost_kinds": ["stone_circle", "ancient_vault"]})
    base, hb = world(None)
    check(not l0.pois and len(l2.pois) > len(base.pois) and lk.pois and {p["kind"] for p in lk.pois} <= {"stone_circle", "ancient_vault"},
          "the lost age: none (0), many (%d vs %d), and only the kinds chosen" % (len(l2.pois), len(base.pois)))
    ruins = []
    for rf in (0.0, 2.0):
        wm, h = world({"ruins": rf})
        ruins.append(sum(1 for t in h.towns if t["destroyed"]))
    check(ruins[1] > ruins[0], "the ruins slider: %d ruined towns with many vs %d with few" % (ruins[1], ruins[0]))
    wm, h = world({"hidden": False})
    check(not any(t.get("hidden") for t in h.towns) and any(t.get("hidden") for t in hb.towns), "the hidden people can be left out")
    wm, h = world({"kinds": ["village", "hamlet", "farm", "fishing", "monastery"]})
    types = {t["type"] for t in h.towns if not t["destroyed"]}
    check(types <= {"village", "hamlet", "farm", "fishing", "monastery"}, "only the kinds of settlement chosen (%s)" % ", ".join(sorted(types)))
    from sentient.world.preview import preview_png
    t0 = time.time()
    png = preview_png(SEED, 16384, {"terrain": "fjords"})
    dt = time.time() - t0
    check(png[:8] == b"\x89PNG\r\n\x1a\n" and dt < 6.0, "the New World preview is quick (%.1fs for a 16384 world)" % dt)


# ================================================================================================ a real world, saved and loaded
class FakeWS:
    def __init__(self):
        self.out = []

    def send_json(self, m):
        self.out.append(m)

    def send_text(self, t):
        pass


def wait_job(app, limit=900):
    t0 = time.time()
    while not (app.job.get("done") or app.job.get("error")) and time.time() - t0 < limit:
        time.sleep(0.2)
    return app.job.get("error")


def session_checks():
    from sentient.app import App
    from sentient.persist import writer
    from sentient.world import gen as G
    data = tempfile.mkdtemp(prefix="wopt_")
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        wopts = {"terrain": "canyonlands", "era": "industrial", "lost": 1.5}
        app.new_world({"name": "Opts", "seed": SEED, "size": SIZE, "party": False, "start": "wilderness", "world": wopts})
        err = wait_job(app)
        check(err is None, "a canyonlands world of the industrial age is created through the App (%s)" % (err or "no error"))
        s = app.session
        s.stop()
        p = s.player.pos
        dmin = min(math.hypot(t["x"] - p[0], t["z"] - p[2]) - t["r"] for t in s.towns)
        check(dmin > 10, "you wake in the wilderness, %d blocks from the nearest town's edge" % dmin)
        check(s.meta.get("world_options", {}).get("terrain") == "canyonlands" and s.meta.get("world_type") == "Canyonlands, Industrial",
              "world.json keeps the options and the world's type")
        ctx = G.make_context(s.seed, s.wm.to_features(), s.towns)
        cells = [(int(t["x"]) // 16, int(t["z"]) // 16) for t in s.towns[:3]] + [(int(p[0]) // 16, int(p[2]) // 16)]
        before = [hashlib.sha1(bytes(G.generate(ctx, cx, cz).ids)).hexdigest() for cx, cz in cells]
        app.unload()
        writer.flush()
        saves = app.list_saves()
        check(saves and saves[0].get("type") == "Canyonlands, Industrial" and saves[0].get("size") == SIZE,
              "the Load list shows the world's type and size")
        app.load_world(saves[0]["dir"])
        err = wait_job(app)
        s = app.session
        s.stop()
        check(err is None and s.wm.opts.get("terrain") == "canyonlands" and getattr(s.hist, "era", None) == "industrial"
              and s.wm.P is not None, "it loads with its options (terrain, era)")
        ctx = G.make_context(s.seed, s.wm.to_features(), s.towns)
        after = [hashlib.sha1(bytes(G.generate(ctx, cx, cz).ids)).hexdigest() for cx, cz in cells]
        check(before == after, "the reloaded world regenerates the same chunks (%d)" % len(cells))
        app.unload()
        # a capital to start in
        app.new_world({"name": "Cap", "seed": SEED + 1, "size": SIZE, "party": False, "start": "capital", "world": {"era": "ancient"}})
        err = wait_job(app)
        s = app.session
        s.stop()
        t = s.townreg.town_at(s.player.pos[0], s.player.pos[2])
        check(err is None and t is not None and t.get("capital"), "you can start in a capital (%s)" % (t["name"] if t else "-"))
        app.unload()
    finally:
        writer.flush()
        shutil.rmtree(data, ignore_errors=True)


def travel_checks(s, conn, far):
    """Fast travel from a town just woken back to where the player started, across a world of dormant towns: they
    sleep through the journey's hours (no development, nothing started), and the player arrives."""
    if getattr(s, "travel", None) is None:
        return
    reg = s.townreg
    w = s.world
    cx, cz = int(s.player.pos[0]) >> 4, int(s.player.pos[2]) >> 4
    for dx in range(-2, 3):
        for dz in range(-2, 3):
            w.request(cx + dx, cz + dz)
    for dx in range(-2, 3):
        for dz in range(-2, 3):
            w.wait_chunk(cx + dx, cz + dz, 60)
    for _ in range(40):
        s._tick(0.05)
    home = next((s.town_by_id[tid] for tid in sorted(s.travel.visited()) if tid != far["id"]), None)
    if home is None or far["id"] not in s.travel.visited():
        check(False, "fast travel: the woken town and the start town are visited (%s)" % sorted(s.travel.visited()))
        return
    for cid, c in list(s.creatures.items.items()):
        if c.alive and c.hostile and math.dist(c.pos, s.player.pos) < 40:
            s.creatures.items.pop(cid, None)
    s.creatures._grid_tick = -1
    plan = s.travel.plan(home["id"])
    dev0 = {tid: reg.state[tid]["dev"] for tid in reg.dormant}
    proj0 = {tid: len(reg.state[tid].get("projects", [])) for tid in reg.dormant}
    c0 = s.clock.t
    s._handle(conn, {"t": "travel", "to": home["id"]})
    n = 0
    while s.travel.busy() and n < 30000:
        s._tick(0.05)
        n += 1
        if n % 4 == 0:
            time.sleep(0.004)
    from sentient.sim.travel import GAME_HOUR
    p = s.player.pos
    there = math.hypot(p[0] - home["x"], p[2] - home["z"]) < home["r"] * 1.5 + 40
    slept = [tid for tid in dev0 if tid in reg.dormant]
    same = all(reg.state[tid]["dev"] == dev0[tid] and len(reg.state[tid].get("projects", [])) == proj0[tid] for tid in slept)
    check(plan.get("ok") and n < 30000 and there and same,
          "fast travel home across a world of dormant towns (%s, %.1f game hours, %d ticks): arrived %s, %d dormant towns "
          "slept through it%s" % (plan.get("label"), (s.clock.t - c0) / GAME_HOUR, n, "yes" if there else "NO", len(slept),
                                  "" if plan.get("ok") else " - refused: %s" % plan.get("reason")))


def slow_checks():
    """A 16384-block world: creation time, dormant towns woken by walking up to them, a save and reload."""
    from sentient.app import App
    from sentient.persist import writer
    data = tempfile.mkdtemp(prefix="wopt16_")
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        t0 = time.time()
        app.new_world({"name": "Huge", "seed": 99, "size": 16384, "party": False, "world": {"terrain": "archipelago"}})
        err = wait_job(app, 1800)
        dt = time.time() - t0
        s = app.session
        check(err is None and s is not None, "a 16384-block archipelago is created in %.0fs" % dt)
        if s is None:
            return
        s.stop()
        reg = s.townreg
        living = [t for t in s.towns if not t["destroyed"]]
        check(len(s.towns) > 300 and len(reg.dormant) > len(s.towns) // 2,
              "%d towns, %d of them dormant until someone comes near" % (len(s.towns), len(reg.dormant)))
        check(dt < 300, "created in reasonable time (%.0fs)" % dt)
        mi = {t["id"]: t for t in s.map_info()["towns"]}
        asleep = [mi[tid] for tid in reg.dormant if tid in mi]
        check(asleep and all(t.get("asleep") is not None and t["pop"] == 0 for t in asleep)
              and not any("asleep" in t for tid, t in mi.items() if tid not in reg.dormant),
              "the map tells the people a dormant town will have (%d dormant on the map)" % len(asleep))
        p = s.player.pos
        far = min((t for t in living if t["id"] in reg.dormant and not t.get("hidden")),
                  key=lambda t: math.hypot(t["x"] - p[0], t["z"] - p[2]), default=None)
        conn = app.connect(FakeWS())
        s._handle(conn, {"t": "join"})
        if far is not None:
            x, y, z = reg.spawn_point(far)
            s.player.pos = [x + 0.5, y + 0.01, z + 0.5]
            woke, people, slow, in_worker, t1 = None, 0, 0.0, False, time.time()
            while time.time() - t1 < 180 and not (woke and people):
                t2 = time.perf_counter()
                s._tick(0.05)
                slow = max(slow, time.perf_counter() - t2)
                in_worker = in_worker or far["id"] in reg.waking
                time.sleep(0.01)
                woke = far["id"] not in reg.dormant and reg.buildings.get(far["id"])
                people = len(s.npcs.by_town.get(far["id"], []))
            check(in_worker, "the town is surveyed in a worker process, not on the game thread (slowest tick %.0f ms)"
                  % (slow * 1000))
            check(bool(woke) and people > 0, "walking up to a dormant town wakes it: %d buildings, %d people"
                  % (len(reg.buildings.get(far["id"], [])), people))
            travel_checks(s, conn, far)
        n_dormant = len(reg.dormant)
        app.unload()
        writer.flush()
        app.load_world(app.list_saves()[0]["dir"])
        err = wait_job(app, 900)
        s = app.session
        s.stop()
        check(err is None and len(s.townreg.dormant) == n_dormant and (far is None or s.npcs.by_town.get(far["id"])),
              "dormant and woken towns survive a save and reload (%d dormant)" % len(s.townreg.dormant))
        app.unload()
    finally:
        writer.flush()
        shutil.rmtree(data, ignore_errors=True)


def main():
    t0 = time.time()
    defaults_checks()
    terrain_checks()
    era_checks()
    slider_checks()
    session_checks()
    if "slow" in sys.argv[1:]:
        slow_checks()
    print("\n%s in %.0fs" % ("ALL OK" if not FAILS else "%d FAILED:\n  " % len(FAILS) + "\n  ".join(FAILS), time.time() - t0))
    os._exit(1 if FAILS else 0)


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    main()
