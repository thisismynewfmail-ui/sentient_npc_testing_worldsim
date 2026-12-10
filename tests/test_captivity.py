"""Situational awareness and captivity, checked on the server:

  * crouch + use locks a door (both halves); a locked door won't open for the player until unlocked, and the path
    planner treats it as a wall - except for the people who hold its key (their own home), who let themselves
    through and lock it again behind them;
  * someone shut in a room with its only door locked works out, within a short while, that they can't get out:
    the enclosure is found (its size, the locked door, the weak places in its walls), the belief that they are
    held rises, fear and nerves with it, their senses sharpen, ordinary life is pushed aside - and they try the
    door, call for help (others hear it) and, sooner or later, kick the wooden door in (with anyone who has come to
    break them out) and get away;
  * someone set down out of a capsule inside a sealed stone box (nothing breakable by hand) believes it quickly
    and strongly, grows frantic, searches the walls and calls for help; hope falls with every failed attempt; when
    a wall is opened they notice at once, get out, are relieved - and mean to report the kidnapping;
  * people set down together in the open, strangers all dressed exactly alike, take that as a sign they are being
    held, and make off;
  * the belief, what they blame on whom and the time it has gone on survive a save and reload;
  * looking things over costs little: routine checks are spread out and shared.

    python tests/test_captivity.py [seed]
"""
import math
import os
import shutil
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


def join(app, around=4):
    s = app.session
    s.stop()
    ws = FakeWS()
    conn = app.connect(ws)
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
    return s, conn, ws


def ticks(s, n):
    for _ in range(n):
        s._tick(0.05)


def flat_spot(w, B, nav, x, z, size, avoid=()):
    """A patch of ground size x size (plus a margin) that is level enough to build on, away from buildings."""
    best = None
    for r in range(0, 60, 3):
        for ang in range(0, 360, 30):
            cx = int(x + math.cos(math.radians(ang)) * r)
            cz = int(z + math.sin(math.radians(ang)) * r)
            hs = []
            ok = True
            for dx in range(-2, size + 2):
                for dz in range(-2, size + 2):
                    h = w.surface_y(cx + dx, cz + dz)
                    if h is None:
                        ok = False
                        break
                    hs.append(h)
                if not ok:
                    break
            if not ok or max(hs) - min(hs) > 2:
                continue
            if any(abs(cx - a) < size + 8 and abs(cz - b) < size + 8 for a, b in avoid):
                continue
            return cx, max(hs) + 1, cz
    return best


def build_room(w, B, pid, x0, y0, z0, inner=4, wall="stone_bricks", door=None, height=3):
    """A walled, roofed room: interior x0..x0+inner-1, z0..z0+inner-1, floor at y0-1.  door: a door kind ('wood') set
    in the middle of the north wall, else no way out at all.  Returns (interior cells, door cell or None)."""
    cause = ("player", pid)
    wb = B.bid(wall)
    stone = B.bid("stone")
    for x in range(x0 - 1, x0 + inner + 1):
        for z in range(z0 - 1, z0 + inner + 1):
            for y in range(y0 - 2, y0 + height + 4):
                edge = x in (x0 - 1, x0 + inner) or z in (z0 - 1, z0 + inner)
                if y < y0:
                    w.set(x, y, z, stone, 0, cause)
                elif y < y0 + height:
                    w.set(x, y, z, wb if edge else 0, 0, cause)
                elif y == y0 + height:
                    w.set(x, y, z, wb, 0, cause)
                else:
                    w.set(x, y, z, 0, 0, cause)
    dcell = None
    if door:
        d = B.DOOR[door]
        dx, dz = x0 + inner // 2, z0 - 1
        w.set(dx, y0, dz, d, 0, cause)
        w.set(dx, y0 + 1, dz, d, 16, cause)
        # a clear step outside the door
        for y in range(y0, y0 + 3):
            w.set(dx, y, dz - 1, 0, 0, cause)
        w.set(dx, y0 - 1, dz - 1, stone, 0, cause)
        dcell = (dx, y0, dz)
    cells = [(x, y0, z) for x in range(x0, x0 + inner) for z in range(z0, z0 + inner)]
    return cells, dcell


def mgr_idle(mgr, dur):
    from sentient.ai import actions as A
    return A.Idle(dur=dur)


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 777
    from sentient.app import App
    from sentient.ai import nav
    from sentient.ai import situation as SIT
    from sentient.world import blocks as B
    from sentient.persist import writer
    data = tempfile.mkdtemp(prefix="captive_")
    t0 = time.time()
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Captive", "seed": seed, "size": 2048})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn, ws = join(app)
        p, w, mgr = s.player, s.world, s.npcs
        ticks(s, 200)

        # ---- the cost of looking around: routine checks for a town going about its day
        f0, n0 = mgr.situ.fills, mgr.situ.nodes
        tt = time.time()
        ticks(s, 600)
        dt_ms = (time.time() - tt) / 600 * 1000
        print("     %d active, %d enclosure fills (%d nodes) in 30 s of town life, %.1f ms/tick"
              % (len(mgr.active), mgr.situ.fills - f0, mgr.situ.nodes - n0, dt_ms))
        check(mgr.situ.fills - f0 <= len(mgr.active) * 2 + 10, "routine checks are spread out (%d fills for %d people in 30 s)"
              % (mgr.situ.fills - f0, len(mgr.active)))
        free = [n for n in mgr.active.values() if n.alive and (n.d.get("captive") or {}).get("b", 0) > 0.2]
        check(not free, "nobody in town thinks they're held (%s)" % [(n.name, n.debug.get("situ")) for n in free[:3]])

        # ---- a room with one wooden door, locked from outside
        houses = [((e["x0"] + e["x1"]) // 2, (e["z0"] + e["z1"]) // 2) for e in s.townreg.by_key.values() if "x0" in e]
        spot = flat_spot(w, B, nav, p.pos[0] + 14, p.pos[2], 8, houses)
        check(spot is not None, "found open ground to build on (%s)" % (spot,))
        x0, y0, z0 = spot
        cells, door = build_room(w, B, p.id, x0, y0, z0, inner=4, door="wood")
        outside = (door[0], door[1], door[2] - 1)
        p.pos = [outside[0] + 0.5, outside[1], outside[2] - 1.5]
        # lock it: crouch + use
        s._handle(conn, {"t": "use_block", "x": door[0], "y": door[1] + 1, "z": door[2], "lock": True})
        check(w.get_meta(*door) & B.DOOR_LOCKED and w.get_meta(door[0], door[1] + 1, door[2]) & B.DOOR_LOCKED,
              "crouch + use locks the door (both halves)")
        ws.out.clear()
        s._handle(conn, {"t": "use_block", "x": door[0], "y": door[1], "z": door[2]})
        check(not (w.get_meta(*door) & 4) and any("locked" in (m.get("text") or "") for m in ws.out),
              "a locked door won't open: \"%s\"" % next((m.get("text") for m in ws.out if m.get("t") == "notify"), None))
        inside = (x0 + 1, y0, z0 + 1)
        check(nav.find_path(w, inside, outside, max_nodes=2000) is None, "the path planner can't get through a locked door")
        s._handle(conn, {"t": "use_block", "x": door[0], "y": door[1], "z": door[2], "lock": True})
        check(not (w.get_meta(*door) & B.DOOR_LOCKED) and nav.find_path(w, inside, outside, max_nodes=2000) is not None,
              "unlocked again, the way is open")
        s._handle(conn, {"t": "use_block", "x": door[0], "y": door[1], "z": door[2], "lock": True})

        # someone inside it (an adult, strong enough to kick a door in) of ordinary nerve: a fearless, very calm person
        # meets being locked in with more anger than fear (temperament scales feelings, see docs/npc-mind.md), and the
        # town nearest the start of a generation-2 world often has one closest to hand - the nearest such adult if
        # there is no one else
        n = n_any = None
        for o in sorted(mgr.active.values(), key=lambda o: math.dist(o.pos, p.pos)):
            if o.alive and o.age >= 20 and not o.d.get("party") and o.stats.get("strength", 0.5) > 0.45:
                n_any = n_any or o
                if o.stats.get("courage", 0.5) < 0.65 and o.tags.get("calm", 0) < 0.35:
                    n = o
                    break
        n = n or n_any
        check(n is not None, "an adult to lock in")
        br = mgr.brains[n.id]
        br.finish(mgr, interrupted=True)
        n.pos = [inside[0] + 0.5, inside[1], inside[2] + 0.5]
        n.vel = [0.0, 0.0, 0.0]
        SIT.mark(n)
        # someone out walking past (they'll hear the calls)
        ear = next((o for o in sorted(mgr.active.values(), key=lambda o: math.dist(o.pos, p.pos))
                    if o.alive and o is not n and o.age >= 16 and not o.d.get("party")), None)
        if ear is not None:
            c1 = nav.nearest_standable(w, outside[0] + 3, outside[1], outside[2] - 4, 3) or (outside[0] + 3, outside[1], outside[2] - 4)
            ear.pos = [c1[0] + 0.5, c1[1], c1[2] + 0.5]             # on the ground nearby (the land is not flat everywhere)
            mgr.brains[ear.id].finish(mgr, interrupted=True)
            mgr.brains[ear.id].switch(mgr_idle(mgr, 40.0), mgr)
        acts = set()
        heard_help = set()
        b_max = fr_max = 0.0
        got_out = None
        reg_first = None
        by_seen = None
        wide_max = keen_max = 0.0
        every_min = 1.0
        fear_max = anx_max = 0.0
        b_20s = None
        for k in range(6000):                              # up to five minutes
            s._tick(0.05)
            if br.current is not None:
                acts.add(br.current.name)
            st = getattr(n, "situ", {}) or {}
            b_max = max(b_max, st.get("b", 0.0))
            fr_max = max(fr_max, st.get("frantic", 0.0))
            if ear is not None:
                for h in ear.heard:
                    if h[3] == n.id and h[2] in ("bang", "help"):
                        heard_help.add(h[2])
            if got_out is None:
                # the space they find themselves shut in: this room (not one they were in before being put here - in a
                # generation-2 town that can be a building whose door the path planner can't get out of)
                if reg_first is None and st.get("encl") is not None and inside in st["encl"].cells:
                    reg_first = st["encl"]
                by_seen = by_seen or (n.d.get("captive") or {}).get("by")
                wide, keen, every = SIT.perceive_mod(n)
                wide_max, keen_max, every_min = max(wide_max, wide), max(keen_max, keen), min(every_min, every)
                fear_max = max(fear_max, n.mind.emotions.get("fear", 0))
                anx_max = max(anx_max, n.mind.emotions.get("anxiety", 0))
                if k == 400:
                    b_20s = st.get("b", 0)
            if not w.get(*door) and got_out is None:
                got_out = k
            if got_out is not None and k - got_out > 400:
                break
        print("     actions: %s; belief max %.2f, frantic max %.2f" % (sorted(acts), b_max, fr_max))
        check(reg_first is not None and reg_first.size <= 20 and reg_first.locked, "they find they're shut in (%s)"
              % (reg_first.summary() if reg_first is not None else None))
        check(reg_first is not None and any(b_["kind"] == "door" for b_ in reg_first.breaches),
              "and see the wooden door could be broken (%s)" % ([b_["kind"] for b_ in reg_first.breaches[:4]] if reg_first is not None else None))
        check(b_max > 0.45 and (b_20s is None or b_20s > 0.3), "they come to believe they're held (%.2f; %.2f after 20 s)" % (b_max, b_20s or -1))
        check(by_seen == p.id, "and they know who to blame")
        check(wide_max > 5 and keen_max > 0.05 and every_min < 0.35, "their senses sharpen (fov +%.0f, hearing +%.2f, look every %.2fs)"
              % (wide_max, keen_max, every_min))
        check(fear_max > 0.2 and anx_max > 0.2, "fear and nerves (fear %.2f, anxiety %.2f)" % (fear_max, anx_max))
        check(any(m.get("kind") == "captive" for m in n.mind.memories), "and it's a memory: %s"
              % next((m["text"] for m in n.mind.memories[::-1] if m.get("kind") == "captive"), None))
        check("escape" in acts, "they try the door, shouting through it")
        check(heard_help, "someone outside hears them (%s)" % sorted(heard_help))
        check("break_out" in acts and got_out is not None, "in the end they kick the wooden door in (after %.0f s)"
              % ((got_out or 0) * 0.05))
        st = n.situ
        check(st.get("encl") is None and math.dist(n.pos, (inside[0] + 0.5, inside[1], inside[2] + 0.5)) > 3.0,
              "and get out (%.1f m from where they were held)" % math.dist(n.pos, (inside[0] + 0.5, inside[1], inside[2] + 0.5)))
        check(any(m.get("kind") == "escape" for m in n.mind.memories[-8:]), "they remember getting out")
        rep = n.mind.intents.top("report")
        check(rep is not None and (rep.get("data") or {}).get("crime") == "kidnapping", "and mean to report the kidnapping (%s)"
              % ((rep or {}).get("data")))

        # ---- a sealed stone box: set down out of a capsule, nothing to break
        s._handle(conn, {"t": "creative", "on": True})
        spot2 = flat_spot(w, B, nav, p.pos[0] - 16, p.pos[2] + 10, 5, houses + [(x0, z0)])
        x1, y1, z1 = spot2
        cells2, _ = build_room(w, B, p.id, x1, y1, z1, inner=3, wall="stone", door=None)
        m2 = None
        for o in sorted(mgr.active.values(), key=lambda o: math.dist(o.pos, p.pos)):
            if o.alive and o.age >= 18 and o is not n and not o.d.get("party"):
                m2 = o
                break
        c = nav.nearest_standable(w, int(m2.pos[0]) + 1, int(m2.pos[1]), int(m2.pos[2]), 2)
        p.pos = [c[0] + 0.5, c[1], c[2] + 0.5]
        s._handle(conn, {"t": "capsule", "op": "capture", "id": m2.id})
        check(m2.id not in mgr.active, "%s caught in a capsule" % m2.name)
        p.pos = [x1 + 1.5, y1 + 4.5, z1 - 3.5]
        s._handle(conn, {"t": "capsule", "op": "release", "x": x1 + 1, "y": y1, "z": z1 + 1, "id": m2.id})
        m2 = mgr.active.get(m2.id)
        ear2 = next((o for o in sorted(mgr.active.values(), key=lambda o: math.dist(o.pos, p.pos))
                     if o.alive and o is not m2 and o is not n and o.age >= 16 and not o.d.get("party")), None)
        if ear2 is not None:
            c2 = nav.nearest_standable(w, x1 + 1, y1, z1 - 5, 3)
            ear2.pos = [c2[0] + 0.5, c2[1], c2[2] + 0.5]
            mgr.brains[ear2.id].finish(mgr, interrupted=True)
            mgr.brains[ear2.id].switch(mgr_idle(mgr, 90.0), mgr)
        check(m2 is not None and math.dist(m2.pos, (x1 + 1.5, y1, z1 + 1.5)) < 1.5, "set down inside the sealed box")
        br2 = mgr.brains[m2.id]
        acts2 = set()
        for k in range(1600):
            s._tick(0.05)
            if br2.current is not None:
                acts2.add(br2.current.name)
        st2 = m2.situ
        reg2 = st2.get("encl")
        check(reg2 is not None and reg2.size <= 9 and not reg2.locked and not any(b_["hand"] is not None for b_ in reg2.breaches),
              "a tiny space, no door, nothing breakable by hand (%s)" % (reg2.summary() if reg2 is not None else None))
        check(st2.get("b", 0) > 0.65 and st2.get("kind") == "captive", "they believe it strongly (%.2f, %s)" % (st2.get("b", 0), st2.get("kind")))
        check(st2.get("frantic", 0) > 0.3, "and grow frantic (%.2f)" % st2.get("frantic", 0))
        check({"escape", "call_help"} <= acts2 or ("call_help" in acts2 and "cower" in acts2), "they search the walls and call for help (%s)" % sorted(acts2))
        check(ear2 is not None and (ear2.d.get("help_heard") or {}).get(m2.id), "someone outside hears their calls for help (%s)"
              % (ear2.name if ear2 else None))
        cap2 = m2.d.get("captive") or {}
        check(cap2.get("tries", 0) >= 1 and cap2.get("hope", 1) < 0.95, "every failed try costs a little hope (tries %d, hope %.2f)"
              % (cap2.get("tries", 0), cap2.get("hope", 1)))

        # ---- the belief survives a save and reload
        b_before = cap2.get("b")
        mid = m2.id
        app.unload()
        app.load_world("Captive")
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn, ws = join(app, around=3)
        p, w, mgr = s.player, s.world, s.npcs
        ticks(s, 40)
        m2 = mgr.active.get(mid)
        check(m2 is not None and math.dist(m2.pos, (x1 + 1.5, y1, z1 + 1.5)) < 2.2, "after a reload they're still in the box")
        cap3 = (m2.d.get("captive") or {}) if m2 else {}
        check(abs(cap3.get("b", 0) - b_before) < 0.15 and cap3.get("by") == p.id and cap3.get("in_since") is not None,
              "still sure they're held, by whom, and since when (%.2f vs %.2f)" % (cap3.get("b", 0), b_before))
        ticks(s, 200)
        check(m2.situ.get("encl") is not None, "and still shut in")

        # ---- a wall opens: they notice and get out
        br2 = mgr.brains[mid]
        wx, wz = x1 + 3, z1 + 1                        # the east wall, at body height
        for y in (y1, y1 + 1):
            s.break_block(wx, y, wz, cause=("player", p.id), drop=False)
        acts3 = set()
        out_t = None
        for k in range(1200):
            s._tick(0.05)
            if br2.current is not None:
                acts3.add(br2.current.name)
            if out_t is None and m2.pos[0] > x1 + 3.2:
                out_t = k
        check(out_t is not None, "when a wall is opened they get out (after %.1f s; %s)" % ((out_t or 0) * 0.05, sorted(acts3)))
        check(any(m.get("kind") == "escape" for m in m2.mind.memories[-8:]), "relieved, and they remember it")
        rep = m2.mind.intents.top("report")
        check((rep is not None and (rep.get("data") or {}).get("crime") == "kidnapping") or "report" in acts3,
              "they mean to report it (or already have)")

        # ---- strangers dressed alike, set down together in the open
        group = []
        for o in sorted(mgr.active.values(), key=lambda o: math.dist(o.pos, p.pos)):
            if o.alive and o.age >= 18 and o.id != mid and not o.d.get("party") and len(group) < 3:
                if all(not (o.mind.rel.get(g.id) or {}).get("kin") and (o.d.get("home") or {}).get("key") != (g.d.get("home") or {}).get("key")
                       for g in group):
                    group.append(o)
        spot3 = flat_spot(w, B, nav, p.pos[0] + 30, p.pos[2] - 20, 6, houses)
        uni = dict(group[0].outfit)
        caught = []
        for o in group:
            c = nav.nearest_standable(w, int(o.pos[0]) + 1, int(o.pos[1]), int(o.pos[2]), 2)
            p.pos = [c[0] + 0.5, c[1], c[2] + 0.5]
            s._handle(conn, {"t": "capsule", "op": "capture", "id": o.id})
            caught.append(o.id)
        for k, oid in enumerate(caught):
            p.pos = [spot3[0] + 0.5, spot3[1], spot3[2] - 6.5]
            s._handle(conn, {"t": "capsule", "op": "release", "x": spot3[0] + k * 2, "y": spot3[1], "z": spot3[2], "id": oid})
            o = mgr.active[oid]
            o.outfit = {k_: dict(v) for k_, v in uni.items()}
            o.d["outfit"] = o.outfit
        p.pos = [spot3[0] + 0.5, spot3[1], spot3[2] - 30.5]
        start = {oid: list(mgr.active[oid].pos) for oid in caught}
        acts4 = set()
        fel = {oid: 0 for oid in caught}
        bel = {oid: 0.0 for oid in caught}
        for k in range(1400):
            s._tick(0.05)
            for oid in caught:
                b2 = mgr.brains.get(oid)
                if b2 and b2.current:
                    acts4.add(b2.current.name)
                o = mgr.active.get(oid)
                if o is not None and getattr(o, "situ", None):
                    fel[oid] = max(fel[oid], len(o.situ.get("fellows") or []))
                    bel[oid] = max(bel[oid], round(o.situ.get("b", 0), 2))
        fel = list(fel.values())
        bel = list(bel.values())
        check(fel and max(fel) >= 1, "they notice the others are dressed exactly as they are (%s)" % fel)
        check(bel and min(bel) > 0.3 and max(bel) > 0.4, "and take it as a sign they're being held (%s)" % bel)
        moved = [math.dist(start[oid], mgr.active[oid].pos) for oid in caught if oid in mgr.active]
        check("escape" in acts4 and moved and max(moved) > 8, "and make off (%s; moved %s)" % (sorted(acts4), [round(m) for m in moved]))
    finally:
        try:
            app.unload()
        except Exception:
            pass
        writer.flush()
        shutil.rmtree(data, ignore_errors=True)
    print("%s in %.0fs" % ("ALL OK" if not FAILS else "%d FAILED" % len(FAILS), time.time() - t0))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
