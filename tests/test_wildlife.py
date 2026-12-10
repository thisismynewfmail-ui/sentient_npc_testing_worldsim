"""Wildlife v2, checked on the server (no browser):

  * the catalogue: every species the generation-2 generator places is described, lives where the table puts it, drops
    real items; the old species keep their ids and numbers;
  * a chunk's animals are taken once (a regenerated chunk does not stock the land again);
  * a herd keeps together while it grazes its way around its home range (cohesion, spacing, home range);
  * prey see and hear people coming and run as a group: from the walking player, sooner than from a crouching one, and
    from a walking NPC;
  * a hungry wolf pack picks out a deer, stalks, chases, brings it down and eats;
  * day and night: a day animal forages at noon and sleeps at night, a night animal the other way round;
  * safe ground: animals running from the player along a cliff, past lava and a deep pond never go over or in;
  * thirsty animals walk to a bank and drink;
  * the seasons: a bear hibernates and cranes leave in winter, and come back in spring; snow hares turn white;
  * numbers: a region hunted out is found again by a new group, and groups breed back up to the region's capacity;
  * far groups are folded away (cheap) and unfold again near the player;
  * a save and a reload bring back every animal where it was, its group, the regions, a tamed animal and its owner;
    a world saved before creatures were saved still loads.

    python tests/test_wildlife.py [seed]
"""
import math
import os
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


def set_hour(s, hour):
    s.clock.t = ((s.clock.day + 1 + hour / 24.0) - 0.25) * 1200.0
    for r in s.creatures.eco.regions.values():
        r["t"] = s.clock.t                  # a jump of the clock is not time lived through (no births for it)


def run(s, cr, secs, each=None, every=10):
    """Drive the creatures (and the clock) on their own for secs seconds of play."""
    n = int(secs / 0.05)
    for i in range(n):
        s.clock.advance(0.05)
        cr.step(0.05)
        if each and i % every == 0:
            if each(i * 0.05):
                return True
    return False


def load_around(w, x, z, r=4):
    cx, cz = int(x) >> 4, int(z) >> 4
    for dx in range(-r, r + 1):
        for dz in range(-r, r + 1):
            w.request(cx + dx, cz + dz)
    for dx in range(-r, r + 1):
        for dz in range(-r, r + 1):
            w.wait_chunk(cx + dx, cz + dz, 60)


def wild_spot(s, half):
    """Open land as far from every town as can be found (no NPC wanders by), off roads and out of the water."""
    wm = s.wm
    best = None
    for x in range(half + 60, wm.size - half - 60, 24):
        for z in range(half + 60, wm.size - half - 60, 24):
            score = min(math.hypot(t["x"] - x, t["z"] - z) - t["r"] for t in s.towns)
            if score < 60 or (best is not None and score <= best[0]):
                continue
            ok = True
            hs = []
            for dx in range(-half - 8, half + 9, 8):
                for dz in range(-half - 8, half + 9, 8):
                    h, biome, info = wm.column(x + dx, z + dz)
                    if (info and (info.get("water") is not None or info.get("road") is not None)) or h < 50:
                        ok = False
                        break
                    hs.append(h)
                if not ok:
                    break
            if ok and max(hs) - min(hs) < 16:
                hs.sort()
                best = (score, (x, hs[len(hs) // 2], z))
    return best[1] if best else None


def arena(s, ax, az, half, y0):
    """Flatten a square of land: grass at y0, earth below, open air above (straight into the chunks)."""
    from sentient.world import blocks as B
    w = s.world
    grass, dirt = B.bid("grass"), B.bid("dirt")
    touched = set()
    for x in range(ax - half, ax + half):
        for z in range(az - half, az + half):
            ch = w.get_chunk(x >> 4, z >> 4)
            lx, lz = x & 15, z & 15
            ch.fill_column(lx, lz, y0 - 5, y0 - 1, dirt)
            ch.fill_column(lx, lz, y0, y0, grass)
            ch.fill_column(lx, lz, y0 + 1, min(127, y0 + 30), 0)
            touched.add((x >> 4, z >> 4))
    for (cx, cz) in touched:
        ch = w.get_chunk(cx, cz)
        ch.recompute_heightmap()
        ch.version += 1
        ch.dirty = ch.touched = True
        w.nav_invalidate_chunk(cx, cz)


def dig(s, x0, z0, x1, z1, y_top, depth, fill=0):
    from sentient.world import blocks as B
    w = s.world
    for x in range(x0, x1):
        for z in range(z0, z1):
            ch = w.get_chunk(x >> 4, z >> 4)
            ch.fill_column(x & 15, z & 15, y_top - depth + 1, y_top, fill)
    for cx in range(x0 >> 4, (x1 >> 4) + 1):
        for cz in range(z0 >> 4, (z1 >> 4) + 1):
            ch = w.get_chunk(cx, cz)
            ch.recompute_heightmap()
            ch.version += 1
            w.nav_invalidate_chunk(cx, cz)


def clear_people(s, x, z, r=60.0):
    """Send anyone in the world near (x, z) back to their life in the background (an expedition passing the arena,
    someone the test brought out): a trial with the test's own animals is not disturbed by people they would flee."""
    for nid, o in list(s.npcs.active.items()):
        if math.hypot(o.pos[0] - x, o.pos[2] - z) < r:
            s.npcs.release(nid)


def clear_wild(cr, x, z, r):
    """Take every wild animal and group near (x, z) away (the test sets down its own)."""
    for h in list(cr.eco.groups.values()):
        pos = h.home
        if h.dormant is None and h.members:
            c = cr.items.get(h.members[0])
            pos = c.pos if c else pos
        if math.hypot(pos[0] - x, pos[2] - z) < r or math.hypot(h.home[0] - x, h.home[2] - z) < r:
            remove(cr, h)
    for cid, c in list(cr.items.items()):
        if c.owner is None and math.hypot(c.pos[0] - x, c.pos[2] - z) < r:
            cr.items.pop(cid, None)
    # and nothing wanders back in to the regions around while the trials run (they stay stocked: no new spawns)
    from sentient.sim import ecology as ECO
    for (rx, rz), reg in cr.eco.regions.items():
        if math.hypot((rx + 0.5) * ECO.REGION - x, (rz + 0.5) * ECO.REGION - z) < r + ECO.REGION:
            reg["cap"], reg["sites"], reg["gone"] = {}, {}, {}
    cr._grid_tick = -1


def herd(cr, species, pos, n, **kw):
    h = cr.new_herd(species, pos, n, base="t%s.%d" % (species, len(cr.eco.groups)))
    cr._unfold(h)
    for cid in h.members:
        c = cr.items[cid]
        for k, v in kw.items():
            setattr(c, k, v)
    return h


def members(cr, h):
    return [cr.items[c] for c in h.members if c in cr.items and cr.items[c].alive]


def centroid(ms):
    return (sum(c.pos[0] for c in ms) / len(ms), sum(c.pos[2] for c in ms) / len(ms))


def remove(cr, h):
    """Take a group out of the world without a trace (not hunted: its region does not miss it)."""
    for cid in list(h.members):
        cr.items.pop(cid, None)
    cr.eco.groups.pop(h.id, None)
    cr.eco.live.discard(h.id)
    cr.eco.by_region.get(h.rk, set()).discard(h.id)
    cr._grid_tick = -1


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 777
    from test_captivity import join, ticks
    from sentient.app import App
    from sentient.world import fauna as FA
    from sentient.world import blocks as B
    from sentient.world.terrain2 import FAUNA
    from sentient.world.worldmap import BIOMES
    from sentient.items import items as I
    from sentient.sim import creatures as C
    from sentient.sim import ecology as ECO
    from sentient.sim.clock import DAY_SECONDS
    from sentient.persist import writer
    t0 = time.time()

    # ---- the catalogue -------------------------------------------------------------------------------------------
    missing = [(b, sp) for b, lst in FAUNA.items() for sp, _ in lst if FA.get(sp) is None or b not in FA.get(sp)["habitat"]]
    check(not missing and all(b in BIOMES for b in FAUNA) and all(b in FAUNA for b in BIOMES),
          "every biome has its animals and every animal placed lives there (%s)" % (missing or "all %d biomes" % len(FAUNA)))
    new = ["red_panda", "crane", "mountain_goat", "elk", "snow_hare", "white_fox", "ember_lizard", "marmot", "pheasant", "yak"]
    check(all(sp in C.SPECIES for sp in new), "new species for the new biomes: %s" % ", ".join(new))
    old = {"deer": (0.45, 1.4, 4.2, 70, 3, "prey", "quadruped", (150, 110, 70)), "wolf": (0.35, 0.9, 5.0, 40, 7, "predator", "quadruped", (120, 120, 120)),
           "cow": (0.55, 1.4, 2.5, 500, 3, "neutral", "quadruped", (120, 100, 90)), "night_stalker": (0.4, 2.1, 5.2, 90, 13, "hostile", "biped", (30, 30, 40))}
    check(all(tuple(C.SPECIES[k][:8]) == v for k, v in old.items()) and len(C.SPECIES) >= 44,
          "the old species keep their ids and numbers (%d species)" % len(C.SPECIES))
    bad_drops = [(sp, k) for sp in FA.SPECIES for k, n in FA.get(sp)["drops"] if not I.get(k)]
    check(not bad_drops, "every drop is a real item (%s)" % (bad_drops or "ok"))
    kinds = {k: sorted({FA.get(sp)[k] for sp in FA.SPECIES}) for k in ("diet", "social", "activity")}
    check(kinds["diet"] == ["browser", "carnivore", "grazer", "omnivore"] and set(kinds["social"]) == {"flock", "herd", "pack", "pair", "solitary"}
          and kinds["activity"] == ["crepuscular", "diurnal", "nocturnal"], "diets, social lives and waking hours: %s" % kinds)

    data = tempfile.mkdtemp(prefix="wildlife_")
    app = None
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Wild", "seed": seed, "size": 2048, "party": False})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn, ws = join(app)
        p, w, cr = s.player, s.world, s.creatures
        p.body.god = True
        ticks(s, 60)
        info = cr.info()
        check(info["groups"] > 0 and info["regions"] > 0, "the land around the start is stocked (%s)" % info)
        npc = None
        for o in sorted(s.npcs.active.values(), key=lambda o: math.dist(o.pos, p.pos)):
            if o.alive and o.age >= 18 and not o.sleeping and not o.body.unconscious:
                npc = o
                break

        # ---- taken once ------------------------------------------------------------------------------------------
        from sentient.world import gen as G
        ctx = G.make_context(s.seed, s.wm, s.towns)
        stocked = None
        for (cx, cz) in sorted(w.chunks):
            ch = G.generate(ctx, cx, cz)
            if any(r.get("type") == "creature" for r in ch.spawns):
                stocked = ch
                break
        if stocked is not None:
            n0 = len(cr.eco.groups)
            cr._on_chunk(stocked)
            check(len(cr.eco.groups) == n0 and cr.eco.is_seeded(stocked.cx, stocked.cz),
                  "a chunk generated again does not stock the land twice (%d groups)" % n0)

        # ---- the arena ---------------------------------------------------------------------------------------------
        half = 44
        spot = wild_spot(s, half)
        check(spot is not None, "open wild land far from towns for the trials (%s)" % (spot,))
        ax, y0, az = spot
        p.pos = [ax + 0.5, y0 + 60.0, az + 0.5]               # high above: out of every animal's sight and hearing
        load_around(w, ax, az, 6)
        ticks(s, 30)
        arena(s, ax, az, half, y0)
        clear_wild(cr, ax, az, 200)
        set_hour(s, 8.0)
        cr.mind.begin_tick()

        # ---- a herd keeps together ---------------------------------------------------------------------------------
        h = herd(cr, "deer", (ax + 0.5, y0 + 1, az + 0.5), 6, thirst=0.0, hunger=0.0)
        ms = members(cr, h)
        check(len(ms) == 6 and all(abs(c.pos[1] - (y0 + 1)) < 0.6 for c in ms), "a herd of six deer set down on the grass")
        track = []
        spreads = []
        gaps = []
        far_home = [0.0]

        def sample(t):
            m_ = members(cr, h)
            cx, cz = centroid(m_)
            track.append((cx, cz))
            spreads.append(max(math.hypot(c.pos[0] - cx, c.pos[2] - cz) for c in m_))
            gaps.append(sum(min(math.hypot(c.pos[0] - o.pos[0], c.pos[2] - o.pos[2]) for o in m_ if o is not c) for c in m_) / len(m_))
            far_home[0] = max(far_home[0], max(math.hypot(c.pos[0] - h.home[0], c.pos[2] - h.home[2]) for c in m_))
        run(s, cr, 120, sample, 20)
        path = sum(math.hypot(track[i + 1][0] - track[i][0], track[i + 1][1] - track[i][1]) for i in range(len(track) - 1))
        mean_spread = sum(spreads) / len(spreads)
        check(path > 12.0, "the herd grazes its way about (%.0f blocks walked in two minutes)" % path)
        check(mean_spread < 7.0 and max(spreads) < 14.0, "and keeps together around its leader (spread %.1f on average, %.1f at most)"
              % (mean_spread, max(spreads)))
        check(sum(gaps) / len(gaps) > 0.7, "without crowding onto one spot (nearest neighbour %.1f blocks)" % (sum(gaps) / len(gaps)))
        check(far_home[0] < h.range + 12, "inside its home range (at most %.0f from home, range %.0f)" % (far_home[0], h.range))
        anims = {}
        run(s, cr, 20, lambda t: [anims.__setitem__(c.anim, anims.get(c.anim, 0) + 1) for c in members(cr, h)] and False, 5)
        check(anims.get("graze", 0) > 0 and anims.get("walk", 0) > 0, "grazing and walking in turn (%s)" % anims)

        # ---- prey run from the player (walking, then crouching) -------------------------------------------------------
        def approach(crouch, noise, start=34.0):
            remove(cr, h_[0]) if h_[0] else None
            p.pos = [ax + 0.5, y0 + 60.0, az + 0.5]
            set_hour(s, 7.5)
            hh = herd(cr, "deer", (ax + 0.5, y0 + 1, az + 0.5), 5, thirst=0.0)
            h_[0] = hh
            run(s, cr, 3)
            m_ = members(cr, hh)
            cx, cz = centroid(m_)
            p.pos = [cx - start, y0 + 1.0, cz + 0.5]
            p.crouch, p.noise = crouch, noise
            p.yaw = math.atan2(-1.0, 0.0)
            at = [None]
            for i in range(int(40 / 0.05)):
                m_ = members(cr, hh)
                cx, cz = centroid(m_)
                d = math.hypot(cx - p.pos[0], cz - p.pos[2])
                if hh.mode == "flee" and at[0] is None:
                    at[0] = d
                    break
                step = (1.6 if not crouch else 0.9) * 0.05
                p.pos[0] += (cx - p.pos[0]) / max(d, 0.1) * step
                p.pos[2] += (cz - p.pos[2]) / max(d, 0.1) * step
                s.clock.advance(0.05)
                cr.step(0.05)
            return hh, at[0]
        h_ = [None]
        remove(cr, h)
        hh, d_walk = approach(False, 0.45)
        check(d_walk is not None and d_walk > 8.0, "deer see and hear the walking player and bolt while still well off (%.1f blocks)"
              % (d_walk or -1))
        m0 = members(cr, hh)
        d_start = math.hypot(centroid(m0)[0] - p.pos[0], centroid(m0)[1] - p.pos[2])
        fled = set()

        def chase(t):
            m_ = members(cr, hh)
            cx, cz = centroid(m_)
            d = math.hypot(cx - p.pos[0], cz - p.pos[2])
            p.pos[0] += (cx - p.pos[0]) / max(d, 0.1) * 1.6 * 0.05 * 10
            p.pos[2] += (cz - p.pos[2]) / max(d, 0.1) * 1.6 * 0.05 * 10
            for c in m_:
                if c.state == "flee":
                    fled.add(c.id)
        run(s, cr, 6, chase, 10)
        m1 = members(cr, hh)
        d_end = math.hypot(centroid(m1)[0] - p.pos[0], centroid(m1)[1] - p.pos[2])
        cx, cz = centroid(m1)
        spread = max(math.hypot(c.pos[0] - cx, c.pos[2] - cz) for c in m1)
        check(len(fled) == len(m1) and d_end > d_start + 4, "the whole herd runs, opening the gap (%d of %d ran; %.0f -> %.0f blocks)"
              % (len(fled), len(m1), d_start, d_end))
        check(spread < 12.0, "and runs as a group (spread %.1f)" % spread)
        hh, d_crouch = approach(True, 0.0, start=24.0)
        check(d_crouch is not None and d_walk is not None and d_crouch < d_walk - 2.0,
              "a crouching hunter gets closer before they notice (%.1f against %.1f blocks)" % (d_crouch or -1, d_walk or -1))
        p.crouch, p.noise = False, 0.0
        p.pos = [ax + 0.5, y0 + 60.0, az + 0.5]
        run(s, cr, 12)

        # ---- prey run from a walking NPC ---------------------------------------------------------------------------------
        if npc is not None:
            remove(cr, h_[0])
            set_hour(s, 7.5)
            hh = herd(cr, "deer", (ax + 0.5, y0 + 1, az + 0.5), 4, thirst=0.0)
            run(s, cr, 3)
            cx, cz = centroid(members(cr, hh))
            brought = npc.id not in s.npcs.active
            if brought:                              # released while the player was away: bring them out here
                npc = s.npcs.activate(npc.id, at=[cx + 30.0, y0 + 1.0, cz]) or npc
                s.npcs.active[npc.id] = npc
            home_pos = list(npc.pos)
            npc.pos = [cx + 30.0, y0 + 1.0, cz]
            npc.anim = "walk"
            npc.sleeping = False
            npc.sitting = None
            npc.crouch = False
            at = None
            for i in range(int(30 / 0.05)):
                cx, cz = centroid(members(cr, hh))
                d = math.hypot(cx - npc.pos[0], cz - npc.pos[2])
                if hh.mode == "flee":
                    at = d
                    break
                npc.pos[0] += (cx - npc.pos[0]) / max(d, 0.1) * 1.4 * 0.05
                npc.pos[2] += (cz - npc.pos[2]) / max(d, 0.1) * 1.4 * 0.05
                npc.anim = "walk"
                s.clock.advance(0.05)
                cr.step(0.05)
            check(at is not None and at > 6.0, "deer bolt from %s walking up to them (%.1f blocks off)" % (npc.name, at or -1))
            src = hh.alarm["src"] if hh.alarm else None
            o = cr.items.get(src)
            check(src == npc.id, "and know whom they run from (%s%s, %s)" % (src, " a " + o.species if o else "", hh.alarm and hh.alarm.get("kind")))
            if brought:
                s.npcs.release(npc.id)               # (back to their own life: nobody is left standing in the arena)
            else:
                npc.pos = home_pos
            remove(cr, hh)
        else:
            check(False, "an NPC to walk up to a herd")

        # ---- a wolf pack hunts ---------------------------------------------------------------------------------------
        caught = None
        saw = set()
        for attempt in range(3):
            set_hour(s, 20.5)
            clear_wild(cr, ax, az, 200)
            deer = herd(cr, "deer", (ax + 10.5, y0 + 1, az + 0.5), 4, thirst=0.0)
            pack = herd(cr, "wolf", (ax - 22.5, y0 + 1, az + 0.5), 3, hunger=0.95, thirst=0.0)
            pack_ids = set(pack.members)
            hunger0 = sum(c.hunger for c in members(cr, pack)) / 3.0
            ate = [None]

            def watch(t):
                saw.add(pack.mode)
                if deer.mode == "flee":
                    saw.add("deer fled")
                for cid, c in cr.items.items():
                    if not c.alive and c.species == "deer" and c.eaten_by in pack_ids:
                        saw.add("kill")
                if pack.mode == "eat":
                    ws_ = members(cr, pack)
                    if ws_ and min(c.hunger for c in ws_) < 0.6:
                        ate[0] = min(c.hunger for c in ws_)
                        return True
            run(s, cr, 120, watch, 10)
            if ate[0] is not None:
                caught = (attempt, hunger0, ate[0])
                break
        check("hunt" in saw and "deer fled" in saw, "a hungry pack goes hunting and the deer run (%s)" % sorted(saw))
        check("kill" in saw, "the wolves catch a deer and bring it down")
        check(caught is not None, "and eat (pack hunger %.2f -> %.2f)" % ((caught[1], caught[2]) if caught else (-1, -1)))

        # ---- day and night ---------------------------------------------------------------------------------------------
        clear_wild(cr, ax, az, 200)
        horses = herd(cr, "horse", (ax - 25.5, y0 + 1, az - 20.5), 4, thirst=0.0)
        wolves = herd(cr, "wolf", (ax + 25.5, y0 + 1, az + 20.5), 3, hunger=0.0, thirst=0.0)

        def tally(h_):
            t = {}
            for c in members(cr, h_):
                t[c.anim] = t.get(c.anim, 0) + 1
            return t
        set_hour(s, 12.5)
        run(s, cr, 40)
        hn, wn = tally(horses), tally(wolves)
        check(horses.mode == "forage" and hn.get("sleep", 0) == 0, "at noon the horses are up and about (%s, %s)" % (horses.mode, hn))
        check(wolves.mode == "rest" and wn.get("sleep", 0) >= 2, "and the wolves (night hunters) asleep (%s, %s)" % (wolves.mode, wn))
        set_hour(s, 1.0)
        run(s, cr, 40)
        hn, wn = tally(horses), tally(wolves)
        check(horses.mode == "rest" and hn.get("sleep", 0) >= 3, "at one in the morning the horses sleep (%s, %s)" % (horses.mode, hn))
        check(wolves.mode != "rest" and wn.get("sleep", 0) == 0, "and the wolves are awake (%s, %s)" % (wolves.mode, wn))
        hc = centroid(members(cr, horses))
        snap = {e["id"]: e for e in cr.snapshots((hc[0], y0 + 2.0, hc[1]))}
        sleepers = [cid for cid in horses.members if cr.items[cid].anim == "sleep"]
        check(sleepers and all(snap.get(cid, {}).get("anim") == "sleep" for cid in sleepers),
              "the browser is told who sleeps (anim 'sleep' in the snapshots: %d)" % len(sleepers))

        # ---- safe ground -------------------------------------------------------------------------------------------------
        set_hour(s, 9.0)
        clear_wild(cr, ax, az, 200)
        lava, water = B.bid("lava"), B.bid("water")
        dig(s, ax + 6, az - 30, ax + 20, az + 30, y0, 9)                 # a pit, nine deep
        dig(s, ax - 30, az + 14, ax + 4, az + 18, y0, 1, lava)          # a lava channel
        dig(s, ax - 30, az - 18, ax + 4, az - 14, y0, 3, water)         # a deep moat
        hh = herd(cr, "deer", (ax - 4.5, y0 + 1, az + 0.5), 6, thirst=0.0)
        bad = []
        lowest = [1e9]

        def danger(t):
            for c in members(cr, hh):
                lowest[0] = min(lowest[0], c.pos[1])
                fx, fz = int(math.floor(c.pos[0])), int(math.floor(c.pos[2]))
                below = w.get(fx, int(math.floor(c.pos[1] - 0.2)), fz)
                feet = w.get(fx, int(math.floor(c.pos[1] + 0.2)), fz)
                if below == lava or feet == lava:
                    bad.append(("lava", c.id))
                if feet == water and w.get(fx, int(math.floor(c.pos[1] - 0.8)), fz) == water:
                    bad.append(("deep water", c.id))
        # drive them from the west towards the pit, then from the north and the south towards lava and water
        for (px_, pz_) in ((ax - 30.0, az + 0.5), (ax - 4.0, az - 34.0), (ax - 4.0, az + 34.0), (ax - 30.0, az + 0.5)):
            p.pos = [px_, y0 + 1.0, pz_]
            p.noise = 1.0
            for k in range(8):
                ms = members(cr, hh)
                cx, cz = centroid(ms)
                d = math.hypot(cx - p.pos[0], cz - p.pos[2])
                if d > 6:
                    p.pos[0] += (cx - p.pos[0]) / d * 1.5
                    p.pos[2] += (cz - p.pos[2]) / d * 1.5
                run(s, cr, 1.5, danger, 2)
        p.noise = 0.0
        check(lowest[0] > y0 - 2.5 and not bad, "deer running from the player keep off the pit, the lava and the deep water "
              "(lowest %.1f, ground at %d; %s)" % (lowest[0], y0 + 1, bad[:3] or "never in"))
        check(all(c.alive for c in members(cr, hh)) and len(members(cr, hh)) >= 6, "and all of them are alive (%d)" % len(members(cr, hh)))
        p.pos = [ax + 0.5, y0 + 60.0, az + 0.5]

        # ---- water ---------------------------------------------------------------------------------------------------------
        remove(cr, hh)
        run(s, cr, 1)
        set_hour(s, 7.0)
        thirsty = herd(cr, "deer", (ax - 12.5, y0 + 1, az + 0.5), 4, thirst=0.9)
        drank = set()

        def drinking(t):
            for c in members(cr, thirsty):
                if c.anim == "drink":
                    drank.add(c.id)
            return all(c.thirst < 0.1 for c in members(cr, thirsty))
        done = run(s, cr, 90, drinking, 10)
        check(done and len(drank) >= 3, "thirsty deer find the water and drink (%d drank; thirst %s)"
              % (len(drank), [round(c.thirst, 2) for c in members(cr, thirsty)]))
        remove(cr, thirsty)

        # ---- far from the player a one-block step is no wall (moved every fourth tick, they still hop it) ---------------
        clear_people(s, ax, az)
        grass, dirt = B.bid("grass"), B.bid("dirt")
        dig(s, ax + 26, az - 8, ax + 44, az + 9, y0 + 1, 1, grass)          # a bank one block high, east of the pit
        set_hour(s, 9.0)
        p.pos = [ax - 90.5, y0 + 60.0, az + 0.5]                             # beyond NEAR_R: the far tier
        ups = {}
        for sp in ("deer", "boar", "goat"):
            hs = herd(cr, sp, (ax + 22.5, y0 + 1, az + 0.5), 1, thirst=0.0, hunger=0.0)
            c = members(cr, hs)[0]
            up = None
            for i in range(int(25 / 0.05)):
                hs.goal, hs.goal_until, hs.pause_until, hs.mode = [ax + 34.5, float(y0 + 2), az + 0.5], cr.rt + 100, 0.0, "forage"
                s.clock.advance(0.05)
                cr.step(0.05)
                if c.pos[1] >= y0 + 1.95 and c.pos[0] > ax + 26:
                    up = round(i * 0.05, 1)
                    break
            ups[sp] = up
            remove(cr, hs)
        check(all(v is not None for v in ups.values()), "far from the player, animals still get up a one-block step (%s s)" % ups)
        dig(s, ax + 26, az - 8, ax + 44, az + 9, y0 + 1, 1, 0)
        p.pos = [ax + 0.5, y0 + 60.0, az + 0.5]

        # ---- birds come down on the land: not on the water, not on a treetop ---------------------------------------------
        leaves, log = list(B.LEAVES.values())[0], list(B.LOG.values())[0]
        dig(s, ax - 40, az + 36, ax - 39, az + 37, y0 + 5, 5, log)            # a tree: a trunk and a crown of leaves
        dig(s, ax - 43, az + 33, ax - 36, az + 40, y0 + 7, 2, leaves)
        cranes_ = herd(cr, "crane", (ax - 13.5, y0 + 1, az - 11.5), 3, thirst=0.0, hunger=0.0)
        pheas = herd(cr, "pheasant", (ax - 39.5, y0 + 1, az + 36.5), 3, thirst=0.0, hunger=0.0)
        for h_, (bx, bz) in ((cranes_, (ax - 13.5, az - 16.5)), (pheas, (ax - 39.5, az + 36.5))):
            for k, c in enumerate(members(cr, h_)):
                c.pos = [bx + k - 1.0, y0 + 12.0, bz + 0.3 * k]                 # over the moat / over the crown
                c.air, c.alt, c.landing = True, y0 + 12.0, False
        run(s, cr, 40)
        wet = [c.id for c in members(cr, cranes_) if c.in_water or w.get(int(math.floor(c.pos[0])), int(math.floor(c.pos[1] + 0.2)),
                                                                          int(math.floor(c.pos[2]))) == water]
        up_ = [c.id for c in members(cr, pheas) if c.pos[1] > y0 + 3.0]
        down = [c.id for c in members(cr, cranes_) + members(cr, pheas) if not c.air]
        check(not wet and not up_ and len(down) == 6, "birds come down on the land - not on the water (%d) nor on a treetop (%d); %d of 6 down"
              % (len(wet), len(up_), len(down)))
        remove(cr, cranes_)
        remove(cr, pheas)
        dig(s, ax - 40, az + 36, ax - 39, az + 37, y0 + 5, 5, 0)
        dig(s, ax - 43, az + 33, ax - 36, az + 40, y0 + 7, 2, 0)

        # ---- a walker in deep water climbs out: a bank level with the water, a bank a block above it -----------------------
        dig(s, ax - 43, az - 43, ax - 35, az - 35, y0, 4, 0)                 # pond B: the water a block below the grass
        dig(s, ax - 43, az - 43, ax - 35, az - 35, y0 - 1, 3, water)
        swim = []
        for k, (px_, py_, pz_) in enumerate(((ax - 13.5, y0 - 1, az - 16.5), (ax - 9.5, y0 - 1, az - 15.5),
                                              (ax - 39.5, y0 - 2, az - 39.5), (ax - 38.5, y0 - 2, az - 37.5))):
            sp = ("deer", "horse")[k % 2]
            hs = herd(cr, sp, (px_, y0 + 1, pz_), 1, thirst=0.0, hunger=0.0)
            c = members(cr, hs)[0]
            c.pos, c.vel = [px_, py_ + 0.3, pz_], [0.0, 0.0, 0.0]
            swim.append((hs, c))
        run(s, cr, 60)
        still = [c.species for hs, c in swim if w.get(int(math.floor(c.pos[0])), int(math.floor(c.pos[1] + 0.35)), int(math.floor(c.pos[2]))) == water]
        check(not still, "walkers that end up in deep water climb out onto the bank (level with the water, and a block above it; "
                         "still in: %s)" % (still or "none"))
        for hs, c in swim:
            remove(cr, hs)
        dig(s, ax - 43, az - 43, ax - 35, az - 35, y0, 4, dirt)
        dig(s, ax - 43, az - 43, ax - 35, az - 35, y0, 1, grass)

        # ---- fish unfold in the water, also those whose record lies on the bank --------------------------------------------
        fish = cr.new_herd("fish", (ax - 13.5, y0, az - 12.5), 5, base="tfish")
        cr._unfold(fish)
        dry = [c.id for c in members(cr, fish) if w.get(int(math.floor(c.pos[0])), int(math.floor(c.pos[1])), int(math.floor(c.pos[2]))) != water]
        check(len(members(cr, fish)) == 5 and not dry, "a shoal whose records lie on the bank unfolds in the water (%d of %d on land)"
              % (len(dry), len(members(cr, fish))))
        remove(cr, fish)

        # ---- bites heal: a deer that got away is not one bite from death for the rest of its life ---------------------------
        hurt_h = herd(cr, "deer", (ax + 30.5, y0 + 1, az + 30.5), 2, thirst=0.0, hunger=0.0)
        hurt, fresh = members(cr, hurt_h)[:2]
        wolf_h = herd(cr, "wolf", (ax + 33.5, y0 + 1, az + 30.5), 1, hunger=0.0, thirst=0.0)
        biter = members(cr, wolf_h)[0]
        remove(cr, wolf_h)
        need = FA.kill_wounds("deer", hurt.size)
        while hurt.alive and hurt.wounds + biter.dmg * biter.size * 1.3 < need:
            cr.bite(biter, hurt)
        w0 = hurt.wounds
        for hour in range(24):
            set_hour(s, (9.0 + hour) % 24)
            run(s, cr, 50.0)
            hurt_h.alarm = None
        healed = hurt.wounds
        nb = [0, 0]
        for k, d_ in enumerate((hurt, fresh)):
            while d_.alive and nb[k] < 30:
                cr.bite(biter, d_)
                nb[k] += 1
        check(w0 > 0 and healed < w0 * 0.1 and nb[0] >= 2, "bites heal as the body does (wounds %.1f -> %.1f in a game day; "
              "then %d bites to bring it down, a fresh one %d)" % (w0, healed, nb[0], nb[1]))
        remove(cr, hurt_h)

        # ---- a hunt given up stays given up for a while (hunt_cd), even with a person still in reach -----------------------
        clear_people(s, ax, az)                                               # (the player is the only person about)
        stone = B.bid("stone")
        dig(s, ax + 29, az - 33, ax + 36, az - 26, y0 + 3, 3, stone)          # the player on a pillar, out of reach
        p.pos = [ax + 32.5, y0 + 4.0, az - 29.5]
        p.noise = 0.45
        set_hour(s, 23.0)
        night_t = cr.night_timer
        cr.night_timer = -1e9                                                 # (no things of the night in the way)
        pack2 = herd(cr, "wolf", (ax + 24.5, y0 + 1, az - 29.5), 3, hunger=0.95, thirst=0.0)
        # (the hunt begins at once: whether a hungry pack starts one is checked above - here, what happens once it gives up;
        # left to itself the pack sometimes first shies away from the player and never starts within the trial)
        pack2.mode, pack2.quarry, pack2.phase, pack2.hunt_start = "hunt", p.id, "chase", cr.rt
        ends, early = [], []
        last = [pack2.mode]

        def hunting(t):
            if last[0] == "hunt" and pack2.mode != "hunt":
                ends.append((cr.rt, pack2.hunt_cd))
            elif last[0] != "hunt" and pack2.mode == "hunt" and ends and cr.rt < ends[-1][1]:
                early.append(round(ends[-1][1] - cr.rt, 1))
            last[0] = pack2.mode
            for c in members(cr, pack2):
                c.hunger = 0.95
        run(s, cr, 150, hunting, 1)
        check(ends and not early, "a hunt given up stays given up for a while, the person still in reach (%d given up; restarted early: %s)"
              % (len(ends), early or "never"))
        remove(cr, pack2)
        cr.night_timer = night_t
        p.noise = 0.0
        dig(s, ax + 29, az - 33, ax + 36, az - 26, y0 + 3, 3, 0)
        p.pos = [ax + 0.5, y0 + 60.0, az + 0.5]
        set_hour(s, 9.0)

        # ---- the seasons ----------------------------------------------------------------------------------------------------
        s.clock.season_override = 3
        bear = herd(cr, "bear", (ax - 20.5, y0 + 1, az + 30.5), 1, hunger=0.0)
        cranes = herd(cr, "crane", (ax - 30.5, y0 + 1, az - 30.5), 4)
        hares = herd(cr, "snow_hare", (ax - 34.5, y0 + 1, az + 4.5), 2)
        cr.eco.update(60.0)
        run(s, cr, 50)
        check(bear.mode == "hibernate" and all(c.anim == "sleep" for c in members(cr, bear)), "in winter the bear hibernates (%s, %s)"
              % (bear.mode, [c.anim for c in members(cr, bear)]))
        check(cranes.dormant is not None and cranes.away == "winter" and not any(cid in cr.items for cid in cranes.members),
              "and the cranes fly off for the winter (%s, away=%s)" % (cranes.mode, cranes.away))
        coats = {e["id"]: e["coat"] for e in cr.snapshots((ax - 34.5, y0 + 2.0, az + 4.5)) if e["sp"] == "snow_hare"}
        check(coats and all(v == "#f4f4f8" for v in coats.values()), "snow hares wear their white winter coat (%s)" % coats)
        s.clock.season_override = 0
        cr.eco.update(60.0)
        run(s, cr, 3)
        check(bear.mode != "hibernate" and cranes.away is None and cranes.dormant is None and len(cranes.members) == 4,
              "spring wakes the bear and brings the cranes back (%s; %d cranes)" % (bear.mode, len(cranes.members)))
        s.clock.season_override = None

        # ---- numbers come back ----------------------------------------------------------------------------------------------
        clear_wild(cr, ax, az, 200)
        t_before = s.clock.t
        site = (ax + 0.5, y0 + 1, az - 6.5)
        rk = ECO.region_of(site[0], site[2])
        reg = cr.eco.region(rk)
        reg["cap"].pop("deer", None)
        reg["sites"].pop("deer", None)
        reg["gone"].pop("deer", None)
        hunted = herd(cr, "deer", site, 4)
        cr.eco.add_capacity(hunted, 4)
        cap = reg["cap"]["deer"]
        for c in members(cr, hunted):
            cr.kill(c, p.id)
        check(cr.eco.population(rk, "deer") == 0 and "deer" in reg["gone"], "hunted out: no deer left in the region (capacity %d)" % cap)
        s.clock.season_override = 0
        for day in range(3):
            s.clock.t += DAY_SECONDS
            cr.eco.update(DAY_SECONDS)
        back = cr.eco.population(rk, "deer")
        check(back >= 2 and cr.eco.arrivals > 0, "a few days on, deer have found the place again (%d)" % back)
        pops = [back]
        for day in range(240):
            s.clock.t += DAY_SECONDS / 2
            cr.eco.update(DAY_SECONDS / 2)
            pops.append(cr.eco.population(rk, "deer"))
            if pops[-1] >= cap and day > 40:
                break
        check(max(pops) > back and max(pops) <= cap and cr.eco.births > 0,
              "and breed back up towards the region's capacity, never past it (%s, capacity %d)" % (pops[::8], cap))
        s.clock.season_override = None
        s.clock.t = t_before

        # ---- far groups fold away, near ones unfold --------------------------------------------------------------------------
        set_hour(s, 10.0)
        near = herd(cr, "elk", (ax + 0.5, y0 + 1, az + 30.5), 4)
        run(s, cr, 2)
        live_far = [c.id for c in cr.items.values() if c.herd and math.hypot(c.pos[0] - p.pos[0], c.pos[2] - p.pos[2]) > C.FOLD_R]
        check(not live_far and near.dormant is None, "no live animal is left past the folding distance (%d)" % len(live_far))
        ids = list(near.members)
        p.pos = [ax + 0.5 + 400.0, y0 + 60.0, az + 0.5]
        run(s, cr, 2)
        check(near.dormant is not None and not any(cid in cr.items for cid in ids), "walk away and the elk are folded into a summary")
        old_pos = {r["id"]: list(r["pos"]) for r in (near.dormant or [])}
        p.pos = [ax + 0.5, y0 + 60.0, az + 0.5]
        for _ in range(40):
            s.clock.advance(0.05)
            cr.step(0.05)
            if near.dormant is None:
                break
        moved = max((math.dist(old_pos[cid], cr.items[cid].pos) for cid in ids if cid in cr.items and cid in old_pos), default=-1)
        check(near.dormant is None and sorted(near.members) == sorted(ids) and 0 <= moved < 0.6,
              "come back and the same elk are there again, where they were (folded %s, %s, moved %.2f)"
              % (near.dormant is not None, sorted(near.members) == sorted(ids), moved))
        perf = []
        for _ in range(100):
            t1 = time.perf_counter()
            cr.step(0.05)
            perf.append((time.perf_counter() - t1) * 1000.0)
        perf.sort()
        med = perf[len(perf) // 2]
        check(med < 6.0, "the creature tick stays cheap (median %.2f ms for %d live animals)" % (med, cr.info()["live"]))
        # a world explored far and wide: thousands of folded groups away from the player cost the tick nothing
        far = []
        regions_before = set(cr.eco.regions)
        for i in range(3000):
            gx, gz = (i % 60) * 30 + 40, (i // 60) * 30 + 40
            if math.hypot(gx - p.pos[0], gz - p.pos[2]) < 400:
                continue
            h_far = cr.new_herd("deer", (gx + 0.5, 70.0, gz + 0.5), 4, base="far%d" % i)
            cr.eco.add_capacity(h_far, 4)
            far.append(h_far)
        perf2 = []
        for _ in range(100):
            t1 = time.perf_counter()
            cr.step(0.05)
            perf2.append((time.perf_counter() - t1) * 1000.0)
        perf2.sort()
        t1 = time.perf_counter()
        cr.eco.update()
        upd = (time.perf_counter() - t1) * 1000.0
        size = len(__import__("json").dumps(cr.eco.to_json()))
        check(perf2[len(perf2) // 2] < med * 1.6 + 1.0 and upd < 80.0,
              "%d folded groups far off: tick median %.2f ms (was %.2f), an ecology update %.1f ms, %d bytes saved for them"
              % (len(far), perf2[len(perf2) // 2], med, upd, size))
        for h_far in far:
            remove(cr, h_far)
        for rk in set(cr.eco.regions) - regions_before:
            cr.eco.regions.pop(rk, None)

        # ---- a tamed animal --------------------------------------------------------------------------------------------------
        goats = herd(cr, "goat", (ax + 0.5, y0 + 1, az - 20.5), 3)
        g0 = members(cr, goats)[0]
        p.pos = [g0.pos[0] + 2.0, y0 + 1.0, g0.pos[2]]
        p.inv.slots[p.hotbar] = I.make("animal_feed", 3)
        ok = cr.use_item(conn, p.held(), {"id": g0.id})
        check(ok and g0.owner == p.id and g0.herd is None and g0.id not in goats.members and any(x["id"] == g0.id for x in p.pets),
              "animal feed tames a goat: it leaves its herd and is the player's")
        g0.name = "Nutmeg"
        deer_ = herd(cr, "deer", (ax + 10.5, y0 + 1, az - 20.5), 3)
        d0 = members(cr, deer_)[0]
        p.inv.slots[p.hotbar] = I.make("animal_feed", 3)
        cr.use_item(conn, p.held(), {"id": d0.id})
        check(d0.owner is None and d0.herd == deer_.id, "a wild deer won't be tamed")
        # a pet keeps up with its owner (and, left far behind, finds its way back to them)
        p.pos = [ax - 20.5, y0 + 1.0, az + 30.5]
        dog = cr.add("dog", [p.pos[0] + 1.5, y0 + 1.0, p.pos[2]], owner=p.id)
        dog.name = "Biscuit"
        p.pets.append({"id": dog.id, "species": "dog", "name": dog.name, "genome": dog.genome.to_json()})
        run(s, cr, 1)
        p.pos[0] += 14.0
        run(s, cr, 8)
        near_d = math.dist(dog.pos, p.pos)
        p.pos = [ax + 30.5, y0 + 1.0, az - 30.5]
        run(s, cr, 1)
        back_d = math.dist(dog.pos, p.pos)
        check(near_d < 4.5 and back_d < 6.0, "the dog follows its owner (%.1f blocks behind) and catches up from afar (%.1f)" % (near_d, back_d))
        # told to wait far away, its land dropped (the player went on), then called: it turns up all the same
        dog.stay = True
        far_x = ax + 360.5
        load_around(w, far_x, az, 1)
        dog.pos = [far_x, float((w.surface_y(int(far_x), int(az)) or y0) + 1), az + 0.5]
        w.unload_far([(int(ax) >> 4, int(az) >> 4)], 8)                     # (the arena's land stays)
        dropped = w.get_chunk(int(math.floor(dog.pos[0])) >> 4, int(math.floor(dog.pos[2])) >> 4) is None
        p.pos = [ax + 0.5, y0 + 1.05, az + 0.5]
        dog.stay = False
        run(s, cr, 3)
        called_d = math.dist(dog.pos, p.pos)
        check(dropped and called_d < 6.0, "a dog left waiting where the land has since been dropped turns up beside its owner when called "
              "(%.1f blocks; its land dropped: %s)" % (called_d, dropped))
        p.pos = [ax + 0.5, y0 + 60.0, az + 0.5]
        run(s, cr, 2)

        # ---- save and reload --------------------------------------------------------------------------------------------------
        keep = {cid: (list(c.pos), c.herd, c.species, c.genome.sex, round(c.size, 3)) for cid, c in cr.items.items()
                if c.alive and not c.transient}
        groups = {gid: (h.species, sorted(h.members), h.count(), [round(v, 1) for v in h.home]) for gid, h in cr.eco.groups.items()}
        regions = {rk_: (r["seeded"], dict(r["cap"])) for rk_, r in cr.eco.regions.items()}
        folded = {gid: sorted(r["id"] for r in h.dormant) for gid, h in cr.eco.groups.items() if h.dormant is not None}
        name = os.path.basename(s.dir)
        seeded_chunks = [k for k in w.chunks if cr.eco.is_seeded(*k)]
        s.save()
        writer.flush()
        check(os.path.exists(os.path.join(s.dir, "creatures.json")), "creatures.json written")
        app.load_world(name)
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s2 = app.session
        s2.stop()
        cr2 = s2.creatures
        back = {cid: c for cid, c in cr2.items.items() if c.alive and not c.transient}
        lost = [cid for cid in keep if cid not in back]
        moved = [cid for cid, k in keep.items() if cid in back and math.dist(k[0], back[cid].pos) > 0.01]
        changed = [cid for cid, k in keep.items() if cid in back and (back[cid].herd, back[cid].species, back[cid].genome.sex,
                                                                       round(back[cid].size, 3)) != k[1:]]
        check(not lost and not moved and not changed, "every animal is back where it was, in its group (%d animals; lost %d, moved %d, changed %d)"
              % (len(keep), len(lost), len(moved), len(changed)))
        g2 = {gid: (h.species, sorted(h.members), h.count(), [round(v, 1) for v in h.home]) for gid, h in cr2.eco.groups.items()}
        diff = [gid for gid in set(groups) | set(g2) if gid not in groups or gid not in g2 or groups[gid][:3] != g2[gid][:3]
                or max(abs(a - b) for a, b in zip(groups[gid][3], g2[gid][3])) > 0.11]
        check(not diff, "every group with its members, size and home (%d groups; differing: %s)"
              % (len(groups), [(gid, groups.get(gid), g2.get(gid)) for gid in diff[:3]]))
        check({gid: sorted(r["id"] for r in h.dormant) for gid, h in cr2.eco.groups.items() if h.dormant is not None} == folded,
              "the folded groups keep their animals (%d)" % len(folded))
        r2 = {rk_: (r["seeded"], dict(r["cap"])) for rk_, r in cr2.eco.regions.items()}
        check(r2 == regions, "regions keep which chunks were stocked and what they can feed (%d regions)" % len(regions))
        g0b = cr2.items.get(g0.id)
        check(g0b is not None and g0b.owner == s2.player.id and g0b.name == "Nutmeg" and g0b.tamed, "the tamed goat is still the player's, by name")
        nid = max(int(cid[1:]) for cid in cr2.items)
        c_new = cr2.add("rabbit", list(s2.player.pos))
        check(int(c_new.id[1:]) > nid, "new animals never take a restored animal's id")
        n_groups = len(cr2.eco.groups)
        regen = 0
        for (cx, cz) in seeded_chunks[:40]:
            ch = G.generate(ctx, cx, cz)
            regen += sum(1 for r in ch.spawns if r.get("type") == "creature")
            cr2._on_chunk(ch)
        check(len(cr2.eco.groups) == n_groups and regen > 0,
              "the reloaded world does not stock its land again (%d groups; %d spawn records ignored)" % (n_groups, regen))

        # ---- a world from before creatures were saved ------------------------------------------------------------------------
        s2.player.pets = [{"id": "c99999", "species": "dog", "name": "Rusty", "genome": None}]
        app.unload()                                         # saved and closed ...
        writer.flush()
        os.remove(os.path.join(s2.dir, "creatures.json"))   # ... then made to look like a world from before
        app.load_world(name)
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s3 = app.session
        s3.stop()
        dogs = [c for c in s3.creatures.items.values() if c.species == "dog" and c.owner == s3.player.id]
        check(app.job.get("error") is None and len(dogs) == 1 and dogs[0].name == "Rusty" and
              math.dist(dogs[0].pos, s3.player.pos) < 3, "an old save loads: its pet comes back beside the player")
        load_around(s3.world, s3.player.pos[0], s3.player.pos[2], 6)
        ticks(s3, 40)
        check(len(s3.creatures.eco.groups) > 0, "and its land is stocked again as it loads (%d groups)" % len(s3.creatures.eco.groups))
    finally:
        try:
            if app:
                app.unload()
        except Exception:
            pass
        writer.flush()
        shutil.rmtree(data, ignore_errors=True)
    print("%s in %.0fs" % ("ALL OK" if not FAILS else "SOME CHECKS FAILED", time.time() - t0))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
