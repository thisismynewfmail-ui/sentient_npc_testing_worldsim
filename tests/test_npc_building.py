"""NPC building v2 (ai/buildmind.py, actions.Build, sim/towns.py), checked offline and in a live world:

  * the storey order: the site is cleared, the structure goes up layer by layer (the floor slab before the walls on
    it, the stairs before the storey they lead to), roofs next, interiors last - and every block is laid touching
    something already there, so nothing ever hangs in the air;
  * the guild's mind: the planner chooses what the town needs and learns from what a finished building did; the
    style network learns how a street looks; designs are chosen by beauty x fit x cost;
  * reach: a hand gets to a block only within arm's reach and never through a wall; scaffolding goes up outside the
    building as high as the work needs;
  * materials: a block waits for its material, and when it has been missing longer than the crew's patience an
    alternative the culture accepts is used - and the chunk generator builds with it too;
  * the crew: builders claim separate stretches of the work, a builder who wanders off frees theirs;
  * a live build: a crew raises a building block by block - every block from where they stand, within reach, none
    into anybody, the roof too (from scaffolding and the courses already laid, hardly ever with a pole), nobody
    falling off the scaffolding or the roof, the crew's health about full the whole time - until it is finished, the
    scaffolding and the depot crate gone once nobody is up there any more (nobody left up on the building), the
    planner taught;
  * the F7 debug view shows the builder's plan (next blocks, spot, crew, why), and the background advances work;
  * profession blocks are upgraded with refined materials, and fuller shelves follow;
  * the guild's mind and every project's state survive a save and a reload.

    python tests/test_npc_building.py [seed]
"""
import json
import math
import os
import random
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

FAILS = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


# ====================================================================================================== offline
def make_bp(kind, culture, tier, w, d, floors=None, seed=1, store=None, tech=0.5, gen=2):
    from sentient.build.city_engine import plot_blueprint, STORES
    info = STORES.get(store) if store else None
    spec = {"kind": kind, "culture": culture, "tier": tier, "tech": tech, "w": w, "d": d, "seed": seed, "variant": seed % 97,
            "residents": 2, "stations": list(info["stations"]) if info else None, "name": info["label"] if info else None, "gen": gen}
    if floors:
        spec["floors"] = floors
    if store:
        spec["store_id"] = store
    return plot_blueprint({"spec": spec, "rot": 0, "x0": 0, "z0": 0, "x1": w - 1, "z1": d - 1}), spec


N6 = ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))
EDGES = ((1, -1, 0), (-1, -1, 0), (0, -1, 1), (0, -1, -1), (1, 1, 0), (-1, 1, 0), (0, 1, 1), (0, 1, -1), (1, 0, 1), (1, 0, -1),
         (-1, 0, 1), (-1, 0, -1))


def offline():
    from sentient.ai import buildmind as BM
    from sentient.build import blueprint as BPm
    from sentient.world import blocks as B

    # ---- the storey order
    stats = {"bps": 0, "blocks": 0, "unsupported": 0, "stairs_late": 0, "walls_before_slab": 0, "roof_early": 0, "interior_early": 0}
    first_bad = []
    for culture in ("hearth", "frost", "sun", "verdant", "iron", "ashen", "aurelian", "neo", "elder"):
        for kind, store, w, d, fl in (("house", None, 9, 9, 2), ("house", None, 8, 10, 3), ("house", None, 7, 7, 1), ("shop", "bakery", 10, 9, None),
                                      ("cafe", "coffee_shop", 11, 10, None), ("workshop", "smithy", 10, 10, None), ("manor", None, 12, 11, 2),
                                      ("tavern", "tavern", 12, 11, None)):
            for seed in (3, 11):
                try:
                    bp, spec = make_bp(kind, culture, 2, w, d, fl, seed, store)
                except Exception as e:
                    check(False, "blueprint %s %s %s: %s" % (culture, kind, seed, e))
                    continue
                if bp is None:
                    continue
                stats["bps"] += 1
                if bp.meta.get("order") != "storey":
                    check(False, "%s %s is built storey by storey (order %s)" % (culture, kind, bp.meta.get("order")))
                    continue
                order = bp.ordered()
                pos = {(x, y, z): i for i, (x, y, z, b_, m) in enumerate(order)}
                stats["blocks"] += len(order)
                have = set()
                floors = sorted({y for (x, y, z), v in bp.blocks.items() if v[2] == BPm.PH_FLOOR and v[0] and y > 0})
                # stairs (structural) before any block above the storey they lead to
                stairs = [(i, y) for i, (x, y, z, b_, m) in enumerate(order) if b_ and B.SHAPE[b_] == "stairs"
                          and bp.blocks[(x, y, z)][2] == BPm.PH_WALL]
                last_struct = {}
                for i, (x, y, z, b_, m) in enumerate(order):
                    ph = bp.blocks[(x, y, z)][2]
                    if b_ == 0:
                        have.discard((x, y, z))
                        continue
                    roof = ph == BPm.PH_ROOF
                    ok = y <= 1 or any((x + a, y + b2, z + c) in have for (a, b2, c) in N6) or \
                        (roof and any((x + a, y + b2, z + c) in have for (a, b2, c) in EDGES))
                    if not ok:
                        stats["unsupported"] += 1
                        if len(first_bad) < 5:
                            first_bad.append((culture, kind, seed, (x, y, z), B.BLOCKS[b_]["name"]))
                    have.add((x, y, z))
                    if ph in (BPm.PH_FOUND, BPm.PH_FLOOR, BPm.PH_WALL, BPm.PH_UPPER, BPm.PH_OPEN):
                        last_struct[y] = max(last_struct.get(y, -1), i)
                for (si, sy) in stairs:
                    above = [i for i, (x, y, z, b_, m) in enumerate(order) if y > sy + 1 and b_ and bp.blocks[(x, y, z)][2] in
                             (BPm.PH_WALL, BPm.PH_UPPER, BPm.PH_OPEN)]
                    if above and min(above) < si:
                        stats["stairs_late"] += 1
                for fy in floors:
                    slab = [pos[(x, y, z)] for (x, y, z), v in bp.blocks.items() if y == fy and v[2] == BPm.PH_FLOOR and v[0]]
                    walls_above = [pos[(x, y, z)] for (x, y, z), v in bp.blocks.items() if fy < y <= fy + 2 and v[2] == BPm.PH_WALL and v[0]]
                    if slab and walls_above and min(walls_above) < max(slab):
                        stats["walls_before_slab"] += 1
                first_roof = min([pos[(x, y, z)] for (x, y, z), v in bp.blocks.items() if v[2] == BPm.PH_ROOF] or [10 ** 9])
                last_wall = max([pos[(x, y, z)] for (x, y, z), v in bp.blocks.items() if v[2] in (BPm.PH_WALL, BPm.PH_FLOOR) and v[0]] or [-1])
                if first_roof < last_wall:
                    stats["roof_early"] += 1
                first_int = min([pos[(x, y, z)] for (x, y, z), v in bp.blocks.items() if v[2] in (BPm.PH_INTERIOR, BPm.PH_FURNISH)] or [10 ** 9])
                if first_int < last_wall:
                    stats["interior_early"] += 1
    check(stats["bps"] > 100, "%d v2 blueprints of nine cultures checked (%d blocks)" % (stats["bps"], stats["blocks"]))
    check(stats["unsupported"] == 0, "every block is laid touching something already there (%d hang in the air %s)"
          % (stats["unsupported"], first_bad))
    check(stats["stairs_late"] == 0, "the stairs go up before the storey they lead to (%d late)" % stats["stairs_late"])
    check(stats["walls_before_slab"] == 0, "each floor slab is down before the walls on it (%d not)" % stats["walls_before_slab"])
    check(stats["roof_early"] == 0 and stats["interior_early"] == 0, "roofs after the walls, interiors last (%d, %d early)"
          % (stats["roof_early"], stats["interior_early"]))
    bp1, _ = make_bp("house", "hearth", 2, 9, 9, 2, 3, gen=1)
    check(bp1.meta.get("order") != "storey", "version-1 blueprints keep their phase order")

    # ---- materials
    bp, _ = make_bp("house", "hearth", 2, 9, 9, 2, 3)
    bl = BM.bill(bp)
    check(bl.get("wood", 0) > 10 and bl.get("stone", 0) > 0 and "food" not in bl, "a house's bill of materials: %s" % bl)
    have_none = lambda r: False
    have_wood = lambda r: r in (None, "wood")
    sb = B.bid("stone_bricks")
    check(BM.substitute(sb, "hearth", have_wood) == B.PLANKS["oak"], "out of stone: oak planks for stone bricks (hearth)")
    check(BM.substitute(sb, "frost", have_wood) == B.PLANKS["pine"], "... pine planks in the north (frost)")
    check(BM.substitute(B.DOOR["wood"], "hearth", lambda r: True) is None, "nothing replaces a wooden door: the crew waits for it")
    glass = B.bid("glass")
    check(BM.substitute(glass, "hearth", have_wood) in (B.bid("window_frame"), B.bid("paper_screen")), "a window frame for missing glass")
    check(BM.substitute(sb, "hearth", have_none) is None, "with nothing at all in stock, nothing will do")
    check(BM.material_of(B.bid("grass")) is None and BM.material_of(0) is None, "soil and air cost nothing")

    # ---- the planner
    pl = BM.PlannerNet(seed=5)
    f = [0.9, 0.3, 0.4, 0.4, 0.6, 0.3, 0.3, 0.3, 0.1, 0.2, 0.25, 0.1]           # many homeless
    rng = random.Random(1)
    kind, idx, sc = pl.choose(f, rng, set(BM.KIND_OPTIONS))
    check(kind == "house", "with many homeless the planner builds homes (%s, scores %s)" % (kind, sc))
    kind2, _, _ = pl.choose(f, rng, {"store", "civic"})
    check(kind2 in ("store", "civic"), "it only chooses among what is possible (%s)" % kind2)
    f2 = [0.0, 0.5, 0.7, 0.6, 0.7, 0.3, 0.3, 0.3, 0.8, 0.1, 0.5, 0.4]           # stores missing
    before = pl.scores(f2)
    for _ in range(80):
        pl.learn(f2, 3, 0.9)                     # a field that fed the town well
        pl.learn(f2, 1, 0.1)                     # a store nobody used
    after = pl.scores(f2)
    check(after[3] > before[3] + 0.2 and abs(after[3] - 0.9) < 0.1, "a field that served the town well raises its score toward its reward "
          "(%.2f -> %.2f)" % (before[3], after[3]))
    check(after[1] < before[1] - 0.3 and after[1] < 0.6, "one that served it badly lowers it (%.2f -> %.2f)" % (before[1], after[1]))
    after = after[3]
    pl2 = BM.PlannerNet.from_json(json.loads(json.dumps(pl.to_json())))
    check(abs(pl2.scores(f2)[3] - after) < 1e-9, "the planner survives JSON")

    # ---- the style network
    sn = BM.StyleNet(seed=3)
    samples = []
    for _ in range(40):
        samples.append((BM.style_input("hearth", "poor", 0), BM.style_target({"tier": 0, "floors": 1}, None, {"roof_kind": "shed", "win_style": "small"})))
        samples.append((BM.style_input("hearth", "rich", 3), BM.style_target({"tier": 3, "floors": 2}, None, {"roof_kind": "hip", "win_style": "tall"})))
    sn.train(samples, epochs=60)
    poor = sn.predict("hearth", "poor", 0)
    rich = sn.predict("hearth", "rich", 3)
    tp = BM.style_target({"tier": 0, "floors": 1}, None, {"roof_kind": "shed", "win_style": "small"})
    tr = BM.style_target({"tier": 3, "floors": 2}, None, {"roof_kind": "hip", "win_style": "tall"})
    check(sn.fit(poor, tp) > sn.fit(poor, tr) + 0.1 and sn.fit(rich, tr) > sn.fit(rich, tp) + 0.1,
          "the style network tells a poor street from a rich one (fit %.2f/%.2f, %.2f/%.2f)"
          % (sn.fit(poor, tp), sn.fit(poor, tr), sn.fit(rich, tr), sn.fit(rich, tp)))
    from sentient.build.aesthetics import Aesthetics
    critic = Aesthetics(seed=2)
    spec = {"kind": "house", "culture": "hearth", "tier": 2, "tech": 0.5, "w": 9, "d": 9, "seed": 4, "variant": 7, "residents": 2,
            "stations": None, "name": None, "gen": 2}
    best, rep = BM.design(spec, random.Random(2), critic=critic, style=sn, district="poor", afford=400.0, tries=6)
    check(rep and all(rep[k]["score"] >= rep[k + 1]["score"] for k in range(len(rep) - 1)) and 0 <= best.get("tier", 0) <= 4,
          "designs are scored by beauty, fit and cost, best first (%s)" % (rep[:2],))

    # ---- reach and scaffolding, in a little world
    class W:
        def __init__(self):
            self.b = {}

        def get(self, x, y, z):
            if y <= 0:
                return B.bid("stone")
            return self.b.get((x, y, z), 0)

    w = W()
    solid = lambda b_: bool(B.SOLID[b_])
    for y in range(1, 4):
        for z in range(-3, 4):
            w.b[(2, y, z)] = B.bid("stone_bricks")                           # a wall three high at x = 2
    check(not BM.can_reach(w, (0.5, 1.0, 0.5), (3, 1, 0), solid), "no reaching through a wall")
    check(BM.can_reach(w, (0.5, 1.0, 0.5), (1, 1, 0), solid), "a block on this side of it, within reach, is fine")
    check(BM.can_reach(w, (1.5, 1.0, 0.5), (2, 4, 0), solid), "a block on top of the wall is reached from beside it")
    check(not BM.can_reach(w, (0.5, 1.0, 0.5), (0, 8, 0), solid), "nothing far above the head")
    spots = BM.work_spots(w, (2, 4, 0), lambda ww, x, y, z: (float(y), 1.8) if ww.get(x, y, z) == 0 and ww.get(x, y + 1, z) == 0
                          and ww.get(x, y - 1, z) and B.SOLID[ww.get(x, y - 1, z)] else None, avoid={(1, 1, 0)}, solid=solid)
    check(spots and (1, 1, 0) not in spots and all(BM.can_reach(w, (c[0] + 0.5, c[1], c[2] + 0.5), (2, 4, 0), solid) for c in spots),
          "work spots reach the block and keep off cells the building needs (%s)" % spots[:3])
    col = BM.scaffold_column(w, (0, 7, 0), {(0, 0), (1, 0), (0, 1), (-1, 0), (0, -1)}, 1, solid)
    ok = col and all((c[0], c[2]) not in {(0, 0), (1, 0), (0, 1), (-1, 0), (0, -1)} for c in col) and col[0][1] == 1 \
        and BM.can_reach(w, (col[-1][0] + 0.5, col[-1][1], col[-1][2] + 0.5), (0, 7, 0), solid) and len(col) <= 24
    check(ok, "scaffolding outside the footprint, from the ground up to where the work is in reach (%s)" % ((col and (col[0], col[-1], len(col))),))
    return stats


# ====================================================================================================== live
def live(seed):
    from test_captivity import join, ticks
    from sentient.app import App
    from sentient.ai import nav
    from sentient.ai import actions as A
    from sentient.ai import buildmind as BM
    from sentient.world import blocks as B
    from sentient.build.blueprint import rotate_xz
    from sentient.persist import writer
    data = tempfile.mkdtemp(prefix="building_")
    t0 = time.time()
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Builders", "seed": seed, "size": 2048})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        check(not app.job.get("error"), "a world to build in (%s)" % (app.job.get("error") or "%.0fs" % (time.time() - t0)))
        s, conn, ws = join(app)
        p, w, mgr, reg = s.player, s.world, s.npcs, s.townreg
        p.body.god = True
        s.clock.t = ((s.clock.day + 9 / 24.0) - 0.25) * 1200.0          # morning: the working day ahead
        t = min((t for t in s.towns if not t["destroyed"] and s.town_known(t)), key=lambda t_: math.hypot(t_["x"] - p.pos[0], t_["z"] - p.pos[2]))
        tid = t["id"]
        st = reg.state[tid]
        for k in st["stock"]:
            st["stock"][k] = 900.0
        st["treasury"] = 5000.0
        lots = [e for e in reg.buildings[tid] if e["status"] == "lot"]
        if not lots:
            lots = reg.edge_lots(tid, 2)
        check(bool(lots), "%s has building land (%d lots)" % (t["name"], len(lots)))

        # ---- the planner starts a project
        st["dev"] = 10 ** 4
        st["projects"] = []
        reg._maybe_start_project(t, st)
        proj = st["projects"][0] if st["projects"] else None
        check(proj is not None and proj.get("plan") in BM.KIND_OPTIONS and proj.get("reason") and proj.get("f"),
              "the planner chose what to build: %s" % ((proj or {}).get("reason")))
        if proj is None:
            return
        if proj.get("kind") == "addition":
            st["projects"] = []
            proj = None
            for _ in range(6):
                reg._maybe_start_project(t, st)
                if st["projects"] and st["projects"][0].get("kind") != "addition":
                    proj = st["projects"][0]
                    break
                st["projects"] = []
        check(proj is not None and proj.get("design"), "with a design chosen by beauty, fit and cost: %s" % ((proj or {}).get("design") or [None])[0])
        if proj is None:
            return
        check(any(tid == e["town"] and "start" in e["text"] for e in reg.build_log), "the decision is in the guild's log")
        lot = reg.by_key[proj["key"]]
        check(lot["status"] == "construction" and tid in w.town_overrides and proj["key"] in w.town_overrides[tid],
              "the lot is under construction and the chunk generator knows")
        order, bp = reg.project_order(proj)
        check(bp.meta.get("order") == "storey", "the project is built storey by storey (%d blocks, %s)" % (len(order), bp.meta.get("kind")))

        # ---- the crew's stretches of work
        c1 = reg.claim_slice(tid, proj, "npcA")
        c2 = reg.claim_slice(tid, proj, "npcB")
        check(c1 and c2 and (c1["b"] <= c2["a"] or c2["b"] <= c1["a"]), "two builders claim separate stretches (%s, %s)" % (c1, c2))
        check(reg.claim_slice(tid, proj, "npcA") is c1, "asking again gives the same stretch")
        s.clock.t += 130.0
        c3 = reg.claim_slice(tid, proj, "npcC")
        check(c3 and c3["a"] == c1["a"], "a builder who wandered off frees their stretch for the next (%s)" % c3)
        proj["claims"] = {}
        s.clock.t -= 130.0

        # ---- go there: the site and the people around it are loaded
        plot = proj["plot"]
        cx, cz = (plot["x0"] + plot["x1"]) // 2, (plot["z0"] + plot["z1"]) // 2
        sp = nav.nearest_standable(w, cx, int(proj.get("y") or lot["y"]) + 1, plot["z0"] - 4, 4) or (cx, lot["y"] + 1, plot["z0"] - 4)
        p.pos = [sp[0] + 0.5, sp[1], sp[2] + 0.5]
        for dx in range(-4, 5):
            for dz in range(-4, 5):
                w.request((cx >> 4) + dx, (cz >> 4) + dz)
        for dx in range(-4, 5):
            for dz in range(-4, 5):
                w.wait_chunk((cx >> 4) + dx, (cz >> 4) + dz, 30)
        ticks(s, 120)
        p.pos = [cx + 0.5, (proj.get("y") or lot["y"]) + 18.0, plot["z0"] - 12.5]  # watch from above, out of the way
        p.body.god = True

        # ---- a crew of four takes the work (and keeps at it: the test lets nothing else call them away)
        people = sorted([n for n in mgr.active.values() if n.alive and n.town == tid and 18 <= n.age <= 60 and not n.sleeping
                         and not n.d.get("party") and n.body.health() > 0.6],
                        key=lambda n: math.hypot(n.pos[0] - cx, n.pos[2] - cz))[:4]
        check(len(people) >= 2, "builders on hand: %s" % [n.name for n in people])
        placements = []
        lost = set()
        poles = []
        bad_reach = []
        into_body = []
        orig_place = mgr.build_place

        def watched(n, tid_, proj_, i):
            cell = reg.world_cell(tid_, proj_, i)
            hard = int((proj_.get("hard") or {}).get(str(i), 0))
            body = reg._body_in(*cell) if cell else False
            eye = (n.pos[0], n.pos[1] + BM.EYE, n.pos[2])
            d = math.dist(eye, (cell[0] + 0.5, cell[1] + 0.5, cell[2] + 0.5)) if cell else 0
            los = BM.clear_line(w, eye, cell, lambda b_: bool(B.SOLID[b_]), reg.dig_through(tid_, proj_)) if cell else True
            r = orig_place(n, tid_, proj_, i)
            if r:
                placements.append((n.id, i, cell, round(d, 2), hard, los))
                if hard >= BM.HARD_POLE:
                    o = reg.project_order(proj_)[0][i]
                    poles.append((B.BLOCKS[o[3]]["name"], o[1], bp.blocks[(o[0], o[1], o[2])][2], round(d, 1), hard))
                if hard < BM.HARD_POLE and (d > BM.REACH + 1e-6 or not los):
                    bad_reach.append((n.name, cell, round(d, 2), los, hard))
                if body and r[3] and B.SOLID[r[3]]:
                    into_body.append((n.name, cell))
            return r
        mgr.build_place = watched
        falls = []
        orig_landed = mgr._landed

        def landed(n_):
            # a fall that hurts (more than 3.5 m) of anyone at work on the site: off the scaffolding or the roof
            h_ = (n_.fall_start - n_.pos[1]) if n_.fall_start is not None else 0.0
            if h_ > 3.5 and n_.d.get("bld"):
                falls.append((n_.name, round(h_, 1), [round(v, 1) for v in n_.pos]))
            return orig_landed(n_)
        mgr._landed = landed
        set_down = []
        orig_set_down = reg._set_down

        def watched_set_down(n_, tid_, proj_, avoid=()):
            set_down.append((n_.name, [round(v, 1) for v in n_.pos]))
            return orig_set_down(n_, tid_, proj_, avoid)
        reg._set_down = watched_set_down
        min_health = {}
        A.Build.interruptible = False
        for n in people:
            n.d["profession"] = "builder"
            br = mgr.brains.get(n.id)
            if br is not None:
                br.switch(A.Build(project=proj, town=tid, joined="assigned to the site (test)"), mgr)
        mgr.debug_all = True
        dbg_seen = None
        scaffold_seen = 0
        t_build = time.time()
        total = len(order)
        last_progress, stalled = proj["progress"], 0
        for k in range(70000):
            s._tick(0.05)
            if proj not in st["projects"]:
                break
            scaffold_seen = max(scaffold_seen, len(proj.get("scaffold") or []))
            if k % 200 == 0:
                for n in people:
                    if n.alive and n.d.get("bld"):
                        min_health[n.name] = min(min_health.get(n.name, 1.0), n.body.health())
                for kk in st["stock"]:                     # (materials and making do are checked on their own below)
                    st["stock"][kk] = max(st["stock"][kk], 300.0)
                if s.clock.hour > 17.0:
                    # the crew knocks off at five and is back at seven: skip the night - and give them the night's
                    # sleep, supper and water (forced to work round the clock they would collapse)
                    s.clock.t += (31.0 - s.clock.hour) * 50.0
                    proj["front"] = [proj["progress"], s.clock.t]
                    for n in people:
                        n.body.energy = 1.0
                        n.body.hunger = min(n.body.hunger, 0.2)
                        n.body.thirst = min(n.body.thirst, 0.2)
                # keep the crew on it: anyone who finished their turn goes back to the site; someone who wandered off
                # out of range (home after a break) is replaced by another adult nearby
                for j, n in enumerate(people):
                    cur = mgr.active.get(n.id)
                    if (cur is None or not cur.alive) and n.id not in lost:
                        lost.add(n.id)
                        print("     ... %5.0fs  %s left the crew (alive %s, at %s, %.0f from the player, activity %s)" % (
                            k * 0.05, n.name, n.alive, [round(v) for v in n.pos], math.hypot(n.pos[0] - p.pos[0], n.pos[2] - p.pos[2]),
                            n.d.get("activity")), flush=True)
                    if cur is None or not cur.alive:
                        sub = [o for o in mgr.active.values() if o.alive and o.town == tid and 18 <= o.age <= 60 and not o.sleeping
                               and o.id not in {q.id for q in people} and o.id in mgr.brains and not o.d.get("party")]
                        if not sub:
                            continue
                        cur = min(sub, key=lambda o: math.hypot(o.pos[0] - cx, o.pos[2] - cz))
                        cur.d["profession"] = "builder"
                    people[j] = cur
                    br = mgr.brains.get(cur.id)
                    if br is not None and (br.current is None or br.current.name != "build"):
                        br.switch(A.Build(project=proj, town=tid, joined="assigned to the site (test)"), mgr)
                if dbg_seen is None:
                    for snap in mgr.snapshots(p.pos):
                        bd = (snap.get("dbg") or {}).get("bld")
                        if bd and bd.get("next") and bd.get("state"):
                            dbg_seen = bd
                            break
                if proj["progress"] == last_progress:
                    stalled += 1
                else:
                    stalled = 0
                    last_progress = proj["progress"]
                if stalled > 45:
                    break
            if k % 2000 == 0:
                tally = {}
                for n in people:
                    for kk, vv in ((n.d.get("bld") or {}).get("n") or {}).items():
                        tally[kk] = tally.get(kk, 0) + vv
                print("     ... %5.0fs  progress %d/%d  laid %d  poles %d  scaffold %d  tally %s  states %s" % (
                    k * 0.05, proj["progress"], total, len(placements), len(poles), len(proj.get("scaffold") or []), tally,
                    [(((mgr.brains.get(n.id) and mgr.brains[n.id].current) and mgr.brains[n.id].current.name) or "-",
                      (n.d.get("bld") or {}).get("state")) for n in people]),
                    flush=True)
        mgr.build_place = orig_place
        mgr._landed = orig_landed
        A.Build.interruptible = True
        done = proj not in st["projects"]
        if poles:
            hist = {}
            for (nm, yy, ph, d, hard) in poles:
                hist[(nm, ph)] = hist.get((nm, ph), 0) + 1
            print("     blocks laid with a pole or worse (name, phase): %s" % sorted(hist.items(), key=lambda kv: -kv[1])[:10])
        if not done:
            ahead = set(proj.get("ahead") or ())
            left = [i for i in range(proj["progress"], total) if i not in ahead]
            print("     left %d: %s" % (len(left), [(i, B.BLOCKS[order[i][3]]["name"], order[i][1], bp.blocks[(order[i][0], order[i][1], order[i][2])][2],
                                                    reg.world_cell(tid, proj, i), (proj.get("hard") or {}).get(str(i))) for i in left[:10]]))
            print("     claims %s  wait %s  stock %s" % (proj.get("claims"), proj.get("wait"), {k_: round(v, 1) for k_, v in st["stock"].items()}))
            i0 = proj["progress"]
            print("     the front block now: %s" % (reg.place_index(tid, proj, i0, place=False) if False else
                                                    {"cell": reg.world_cell(tid, proj, i0), "body": reg._body_in(*reg.world_cell(tid, proj, i0)),
                                                     "mat": BM.material_of(order[i0][3])}))
            for n in people:
                act = mgr.brains[n.id].current if n.id in mgr.brains else None
                if act is None and n.id not in mgr.brains:
                    sm = mgr.index.get(n.id) or {}
                    rec = mgr.load_record(n.id) or {}
                    print("     %s: no longer active (alive %s, cause %s, active %s, at %s, %.0f from the player)" % (
                        n.name, sm.get("alive"), (rec.get("body") or {}).get("cause_of_death"), n.id in mgr.active,
                        [round(v) for v in n.pos], math.hypot(n.pos[0] - p.pos[0], n.pos[2] - p.pos[2])))
                    continue
                print("     %s body: energy %.2f unconscious %s health %.2f" % (n.name, n.body.energy, n.body.unconscious, n.body.health()))
                print("     %s at %s: %s phase %s target %s queue %s fails %s state %s" % (
                    n.name, [round(v, 1) for v in n.pos], act and act.name, getattr(act, "phase", None), getattr(act, "target", None),
                    (getattr(act, "queue", None) or [])[:5], getattr(act, "fails", None), (n.d.get("bld") or {}).get("state")))
        by = {}
        for (nid, i, cell, d, hard, los) in placements:
            by[nid] = by.get(nid, 0) + 1
        check(done, "the crew finished the %s: %d blocks in %.0fs of game time (%.0fs real), laid by %s; progress %d/%d" % (
            bp.meta.get("kind"), len(placements), k * 0.05, time.time() - t_build, sorted(by.values(), reverse=True), proj["progress"], total))
        check(len(by) >= 2, "more than one builder laid blocks (%d)" % len(by))
        far = sum(1 for x in placements if x[4] >= BM.HARD_POLE)
        check(not bad_reach, "every block laid from within arm's reach with a clear line to it (%d of %d were not: %s)"
              % (len(bad_reach), len(placements), bad_reach[:4]))
        # (the roof too: its eaves and outer courses from scaffolding, its inner courses from the courses already laid)
        check(far <= max(3, len(placements) * 2 // 100), "all but a few blocks laid from within arm's reach, the roof too (%d of %d "
              "needed a pole or worse; at most 2%% may)" % (far, len(placements)))
        check(not into_body, "no block was laid into anyone (%s)" % into_body[:3])
        check(not falls, "no builder fell from the scaffolding or the roof (%d falls: %s)" % (len(falls), falls[:4]))
        check(dbg_seen is not None and dbg_seen.get("done") and "spot" in dbg_seen and "crew" in dbg_seen and dbg_seen.get("why"),
              "F7 shows a builder's plan: %s" % ({k_: dbg_seen.get(k_) for k_ in ("state", "done", "next", "why", "crew")} if dbg_seen else None))
        check(min_health and min(min_health.values()) > 0.95, "the crew stayed well through the whole build - no falls, no knocks "
              "(lowest health %s)" % {k_: round(v, 2) for k_, v in min_health.items()})
        if done:
            # the building stands as designed, the site cleared
            from sentient.build.blueprint import substitutes
            miss = 0
            subst = proj.get("subst") or {}
            y0 = proj.get("y")
            for (x, yy, z), v in bp.blocks.items():
                rx, rz = rotate_xz(x, z, bp.w, bp.d, plot["rot"])
                got = w.get(plot["x0"] + rx, y0 + yy, plot["z0"] + rz)
                if got is not None and got not in substitutes(v[0], subst):
                    miss += 1
            check(miss == 0, "the finished building matches its design block for block (%d differ)" % miss)
            # the scaffolding is their way down: it waits for whoever is still up on the building or a column
            rec = next((r_ for r_ in st.get("clearing") or () if r_.get("key") == proj["key"]), None)
            up0 = [n.name for n in people if n.alive and rec is not None and reg._up_on(tid, rec["proj"], n.pos)]
            waited = 0
            while any(r_.get("key") == proj["key"] for r_ in st.get("clearing") or ()) and waited < 4000:
                s._tick(0.05)
                waited += 1
            check(not any(r_.get("key") == proj["key"] for r_ in st.get("clearing") or ()),
                  "the site is cleared once nobody is up there (%.0fs after the last block; up on it then: %s)" % (waited * 0.05, up0))
            left_up = [n.name for n in people if n.alive and rec is not None and reg._up_on(tid, rec["proj"], n.pos)]
            check(not left_up, "nobody is left up on the building: those up there climbed down (%d) or, as the last resort, were set "
                  "down beside it (%d: %s)" % (len(up0) - len(set_down), len(set_down), [x_[0] for x_ in set_down][:3]))
            sc = B.bid("scaffolding")
            left = sum(1 for x in range(plot["x0"] - 5, plot["x1"] + 6) for z in range(plot["z0"] - 5, plot["z1"] + 6)
                       for y in range(y0, y0 + 30) if w.get(x, y, z) == sc)
            check(left == 0, "the scaffolding is down (%d sections were up at most, %d left)" % (scaffold_seen, left))
            dep = proj.get("depot")
            check(not dep or w.get(*dep) != B.bid("crate"), "the depot crate is gone (%s)" % dep)
            check(lot["status"] == "built" and lot.get("door"), "the lot is a building now, with a door")
            check(any(tid == e["town"] and "finished" in e["text"] for e in reg.build_log), "the planner was taught (%s)"
                  % next((e["text"] for e in reg.build_log[::-1] if e["town"] == tid), None))
            stuck = [n.name for n in people if n.alive and nav.embedded(w, n.pos)]
            check(not stuck, "no builder is stuck inside the building (%s)" % stuck)
            ticks(s, 100)
            check(all(n.body.health() > 0.95 for n in people if n.alive), "nobody got hurt (health %s)" % [round(n.body.health(), 2) for n in people])
        reg._set_down = orig_set_down

        # ---- waiting for a material, then making do
        st["projects"] = []
        lots = [e for e in reg.buildings[tid] if e["status"] == "lot"] or reg.edge_lots(tid, 2)
        st["dev"] = 10 ** 4
        proj2 = None
        here = list(p.pos)
        p.pos = [here[0] + 5000.0, here[1], here[2]]          # out of sight: no "brighten up the street" additions now
        for _ in range(8):
            reg._maybe_start_project(t, st)
            if st["projects"] and st["projects"][0].get("kind") != "addition":
                proj2 = st["projects"][0]
                break
            st["projects"] = []
        p.pos = here
        check(proj2 is not None, "a second project (%s)" % ((proj2 or {}).get("reason")))
        if proj2 is not None:
            order2, bp2 = reg.project_order(proj2)
            i_stone = next((i for i, it in enumerate(order2) if it[3] and BM.material_of(it[3]) == "stone" and B.SHAPE[it[3]] == "cube"), None)
            reg.advance_project(tid, proj2, i_stone, place=False)              # the background crew got this far
            check(proj2["progress"] == i_stone, "the background crew advanced the work to block %d" % proj2["progress"])
            stock_wood = st["stock"]["wood"]
            st["stock"]["stone"] = 0.0
            r = reg.place_index(tid, proj2, i_stone, place=False)
            check(r is False and (proj2.get("wait") or {}).get("res") == "stone", "out of stone: the crew waits (%s)" % proj2.get("wait"))
            s.clock.t += 40.0
            check(reg.place_index(tid, proj2, i_stone, place=False) is False, "... a while")
            s.clock.t += reg.patience(proj2) + 5.0
            r = reg.place_index(tid, proj2, i_stone, place=False)
            sub = (proj2.get("subst") or {}).get(str(order2[i_stone][3]))
            check(r and sub and BM.material_of(sub) == "wood" and st["stock"]["wood"] < stock_wood,
                  "after their patience runs out they make do with %s for %s" % (B.BLOCKS[sub]["name"] if sub else None,
                                                                              B.BLOCKS[order2[i_stone][3]]["name"]))
            ov = w.town_overrides[tid][proj2["key"]]
            ovs = (ov.get("plot") or {}).get("subst") if ov.get("new") else ov.get("subst")
            check(ovs and ovs.get(str(order2[i_stone][3])) == sub, "the chunk generator builds with the substitute too")
            check(any("making do" in h_.get("text", "") or "made do" in h_.get("text", "") for h_ in st["history"][-5:]),
                  "the town's history remembers it")
            st["stock"]["stone"] = 900.0
            proj2["hard"] = {"7": 2}
            before = proj2["progress"]
            placed = reg.advance_project(tid, proj2, 25, place=True)
            check(proj2["progress"] == before + 25, "the background builders lay 25 more (%d placed in loaded chunks)" % len(placed))

        # ---- upgrading a profession block
        e_st, a_st = None, None
        for e in reg.buildings[tid]:
            if e["status"] != "built":
                continue
            for a in e.get("anchors", []):
                if a.get("k") == "station" and int(a.get("tier", 1) or 1) < 3 and a.get("station"):
                    from sentient.items import crafting as K
                    if K.UPGRADES.get((a["station"], int(a.get("tier", 1) or 1) + 1)):
                        e_st, a_st = e, a
                        break
            if e_st:
                break
        check(a_st is not None, "a workshop with a profession block to improve (%s)" % ((e_st or {}).get("name")))
        if a_st is not None:
            tier0 = int(a_st.get("tier", 1) or 1)
            ore0 = st["stock"]["ore"]
            ok = reg.upgrade_station(a_st, "someone")
            check(ok and int(a_st.get("tier")) == tier0 + 1 and st["stock"]["ore"] < ore0,
                  "the owner upgrades their %s to tier %d with refined materials" % (a_st["station"], a_st.get("tier")))
            store = s.economy.store(e_st["key"])
            if store is not None:
                check(s.economy._station_tier(store) == tier0 + 1, "the store's shelves follow the better block")

        # ---- the sign over a new shop's door: the owner's own words under its name
        sx, sy, sz = int(math.floor(p.pos[0])), int(math.floor(p.pos[1])) + 3, int(math.floor(p.pos[2]))
        if w.get(sx, sy, sz) == 0:
            w.set(sx, sy, sz, B.bid("sign"), 0, ("test", None))
            w.set_tile(sx, sy, sz, {"type": "sign", "text": "Domona Bakery\nSince 2020"})
            mgr.on_message(None, {"t": "_sign_text", "pos": [sx, sy, sz], "name": "Domona Bakery", "line": '"Fresh loaves before sunrise!"'})
            check(w.get_tile(sx, sy, sz).get("text") == "Domona Bakery\nFresh loaves before sunrise!",
                  "the owner's words go under the name: %r" % w.get_tile(sx, sy, sz).get("text"))
            w.set_tile(sx, sy, sz, {"type": "sign", "text": "Closed for repairs"})
            mgr.on_message(None, {"t": "_sign_text", "pos": [sx, sy, sz], "name": "Domona Bakery", "line": "Open!"})
            check(w.get_tile(sx, sy, sz).get("text") == "Closed for repairs", "a sign someone has since rewritten is left alone")
            w.set(sx, sy, sz, 0, 0, ("test", None))

        # ---- the guild's mind and the projects survive a save and a reload
        reg.planner.learn([0.5] * 12, 2, 0.9)
        sc_saved = reg.planner.scores([0.5] * 12)
        styles_saved = sorted(reg.styles)
        keep = None
        if st["projects"]:
            pr = st["projects"][0]
            keep = (pr["key"], pr["progress"], dict(pr.get("subst") or {}), dict(pr.get("hard") or {}), pr.get("plan"))
        dname = os.path.basename(s.dir)
        s.save()
        writer.flush()
        app.load_world(dname)
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s2 = app.session
        reg2 = s2.townreg
        check(max(abs(a - b) for a, b in zip(reg2.planner.scores([0.5] * 12), sc_saved)) < 1e-9, "the planner's lessons survive a reload")
        check(sorted(reg2.styles) == styles_saved and reg2.build_log, "the street styles and the guild's log too (%d styles)" % len(styles_saved))
        if keep:
            pr2 = next((x for x in reg2.state[tid]["projects"] if x["key"] == keep[0]), None)
            check(pr2 is not None and (pr2["key"], pr2["progress"], pr2.get("subst") or {}, pr2.get("hard") or {}, pr2.get("plan")) == keep,
                  "the project under way comes back as it was (progress %s, substitutes %s)" % (keep[1], keep[2]))
        app.unload()
    finally:
        try:
            writer.flush()
        except Exception:
            pass
        shutil.rmtree(data, ignore_errors=True)


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 4242
    t0 = time.time()
    offline()
    print("---- offline checks done in %.1fs" % (time.time() - t0))
    live(seed)
    print("%s in %.0fs" % ("ALL OK" if not FAILS else "%d FAILED" % len(FAILS), time.time() - t0))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
