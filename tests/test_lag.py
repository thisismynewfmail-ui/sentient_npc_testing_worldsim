"""Lag with many people about, on the server: smooth snapshots and cheap ticks, with nothing the people decide changed.

  * a dropped item comes down on the top of what it hits in the tick it hits it - no hovering above the ground and
    falling again in little hops - on a full block, on a slab, after a long fall; one stuck in a block stays put;
    while it flies or slides its snapshot carries its velocity ("v"), at rest none;
  * a body standing about (idle, looking round) that moves over the ground is shown walking (or running) in the
    snapshot whatever moved it - a push, a step while looking round - but never a teleport, never someone sitting;
    someone doing something (talking, eating, kneeling, fighting) keeps that anim while pushed (the browser's legs
    follow the motion drawn; their arms keep at it), and the person's own anim (what they decide from) is left as
    it was;
  * find_seat picks exactly the seat it picked before (the seats taken gathered once instead of a pass over everyone
    for every seat); a town's spawn point is kept and is the one a fresh plan gives, and a changed town record is
    planned afresh;
  * the weather a body feels (env_at) is exactly what the full weather sample gives;
  * the game loop's garbage collector is settled (collected and frozen) once the world is loaded.

The first part runs on made-up worlds in a second; the second part in a real world (about a minute):

    python tests/test_lag.py [seed] [--quick]
"""
import gc
import math
import os
import random
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace as NS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))

FAILS = []


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


class Ground:
    """Stone up to and including y = top (the block there may be another one, e.g. a slab); air above."""

    def __init__(self, top, blk=None, ceiling=None):
        from sentient.world import blocks as B
        self.stone = B.bid("stone")
        self.top, self.blk, self.ceiling = top, blk or self.stone, ceiling

    def get(self, x, y, z):
        if self.ceiling is not None and y == self.ceiling:
            return self.stone
        return self.blk if y == self.top else (self.stone if y < self.top else 0)

    def get_meta(self, x, y, z):
        return 0


def fly(e, world, n):
    ys = []
    for _ in range(n):
        e.step(world, 0.05)
        ys.append(e.pos[1])
    return ys


def offline():
    from sentient.sim.entities import ItemEntity, GRAV
    from sentient.sim.npcs import NPCManager
    from sentient.sim.towns import TownRegistry
    from sentient.sim.session import Session
    from sentient.world import blocks as B

    # ---- a dropped item (as Session._throw throws it: from the hand, forwards and a little up)
    w = Ground(55)
    e = ItemEntity({"k": "stick", "n": 1}, (0.5, 58.47, 0.5), (0.0, 2.5, 4.5))
    snaps = []
    ys = []
    for _ in range(40):
        e.step(w, 0.05)
        ys.append(e.pos[1])
        snaps.append(e.snapshot())
    first = next(i for i, y in enumerate(ys) if y < 56.5)
    land = next(i for i, y in enumerate(ys) if abs(y - 56.001) < 1e-9)
    apex = ys.index(max(ys))
    check(all(b <= a + 1e-9 for a, b in zip(ys[apex:], ys[apex + 1:])), "a dropped item never goes back up once it falls (%s)"
          % [round(y, 3) for y in ys[:16]])
    check(land <= first + 1, "it comes down on the ground in the tick it reaches it (tick %d)" % land)
    check(all(abs(y - 56.001) < 1e-9 for y in ys[land:]), "and stays there: no hovering above it, no falling again in hops")
    check(e.rest and min(ys) >= 56.0, "it ends at rest on the top of the block, not in it (%.3f)" % e.pos[1])
    flying = [s for s, y in zip(snaps, ys) if y > 56.01]
    check(flying and all("v" in s for s in flying), "in the air its snapshots carry its velocity")
    check(abs(flying[0]["v"][1] - round(2.5 - GRAV * 0.05, 2)) < 0.011 and abs(flying[0]["v"][2] - round(4.5 * 0.9, 2)) < 0.02,
          "the velocity sent is its own (%s)" % (flying[0]["v"],))
    check("v" not in snaps[-1], "at rest it carries none")
    slab = next(i for i, sh in enumerate(B.SHAPE) if sh == "slab")
    e = ItemEntity({"k": "stick", "n": 1}, (0.5, 58.47, 0.5), (0.0, 2.5, 0.0))
    ys = fly(e, Ground(55, slab), 40)
    check(abs(e.pos[1] - 55.501) < 1e-9 and e.rest, "onto a bottom slab: it lies on the slab (%.3f)" % e.pos[1])
    e = ItemEntity({"k": "stick", "n": 1}, (0.5, 120.0, 0.5), (0.0, 0.0, 0.0))
    ys = fly(e, w, 120)
    check(abs(e.pos[1] - 56.001) < 1e-9, "a long fast fall (cells crossed in one tick) still lands on the top (%.3f)" % e.pos[1])
    e = ItemEntity({"k": "stick", "n": 1}, (0.5, 54.5, 0.5), (0.0, 0.0, 0.0))
    fly(e, w, 5)
    check(54.0 <= e.pos[1] <= 54.5, "an item stuck inside a block stays where it is (%.3f)" % e.pos[1])
    e = ItemEntity({"k": "stick", "n": 1}, (0.5, 57.2, 0.5), (0.0, 9.0, 0.0))
    fly(e, Ground(55, ceiling=58), 40)
    check(56.0 <= e.pos[1] < 58.0, "thrown up under a ceiling it bounces off it and falls back (%.3f)" % e.pos[1])

    # ---- the anim a snapshot shows
    def person(anim="idle", **kw):
        d = dict(anim=anim, pos=[10.0, 56.0, 10.0], sitting=None, sleeping=False, alive=True, body=NS(unconscious=False))
        d.update(kw)
        return NS(**d)
    show = NPCManager._shown_anim
    n = person()
    check(show(None, n, (98, 9.92, 10.0), 100) == "walk", "standing about but pushed 8 cm in a snapshot (0.8 blocks/s): shown walking")
    check(show(None, n, (98, 9.98, 10.0), 100) == "idle", "a 2 cm nudge (0.2 blocks/s): still standing")
    check(show(None, n, (98, 9.4, 10.0), 100) == "run", "moved 0.6 m in a snapshot (6 blocks/s): shown running")
    check(show(None, n, (98, 4.0, 10.0), 100) == "idle", "set down 6 m away (a teleport): not shown walking")
    check(show(None, n, None, 100) == "idle" and show(None, n, (80, 9.0, 10.0), 100) == "idle",
          "not in the last snapshot: nothing to measure, their own anim")
    check(all(show(None, person(a), (98, 9.92, 10.0), 100) == a for a in ("talk", "eat", "reach", "hammer", "sew")),
          "talking, eating, reaching or at work and pushed: shown doing that still (no flicker to a walk and back)")
    check(show(None, person("look_around"), (98, 9.9, 10.0), 100) == "walk", "looking round while stepping along: shown walking")
    check(show(None, person("sit", sitting=(10, 56, 10)), (98, 9.8, 10.0), 100) == "sit", "someone sitting is never shown walking")
    check(show(None, person("kneel"), (98, 9.8, 10.0), 100) == "kneel" and show(None, person("attack"), (98, 9.8, 10.0), 100) == "attack",
          "nor someone kneeling, nor someone fighting")
    check(n.anim == "idle", "and the person's own anim is left as it was")

    # ---- find_seat: the same seat as the old pass over everyone for every seat
    def old_find_seat(mgr, n, kind):
        best = None
        for e_ in mgr.s.townreg.buildings.get(n.town, []):
            if kind == "tavern" and e_.get("store") != "tavern":
                continue
            if kind == "worship" and e_.get("store") != "temple" and e_.get("kind") not in ("cathedral",):
                continue
            for a in e_["anchors"]:
                if a["k"] != "seat":
                    continue
                if kind == "worship" and not a.get("worship"):
                    continue
                if any(o.sitting == tuple(a["p"]) for o in mgr.active.values()):
                    continue
                d = math.dist(a["p"], n.pos)
                if d > 80:
                    continue
                if best is None or d < best[0]:
                    best = (d, e_["key"], a)
        return (best[1], best[2]) if best else None
    rng = random.Random(4)
    same = 0
    for trial in range(200):
        blds = []
        for b in range(rng.randint(1, 6)):
            anchors = [{"k": rng.choice(["seat", "seat", "bed", "station"]), "p": [rng.randint(0, 60), 56, rng.randint(0, 60)],
                        "worship": rng.random() < 0.3} for _ in range(rng.randint(0, 12))]
            blds.append({"key": "b%d" % b, "store": rng.choice([None, "tavern", "temple"]), "kind": rng.choice(["house", "cathedral"]),
                         "anchors": anchors})
        seats = [tuple(a["p"]) for b in blds for a in b["anchors"]]
        active = {}
        for k in range(rng.randint(0, 20)):
            st = rng.choice(seats + [None, None, {"pos": [1, 2, 3]}]) if seats else None
            active["n%d" % k] = NS(sitting=st)
        mgr = NS(s=NS(townreg=NS(buildings={"t1": blds})), active=active)
        who = NS(town="t1", pos=[rng.uniform(0, 60), 56, rng.uniform(0, 60)])
        kind = rng.choice([None, "tavern", "worship"])
        same += NPCManager.find_seat(mgr, who, kind) == old_find_seat(mgr, who, kind)
    check(same == 200, "find_seat picks the very seat it picked before (%d of 200 made-up towns)" % same)

    # ---- spawn_point: planned once per town record
    calls = []
    reg = NS(s=NS(seed=7), _PLAN_KEYS=TownRegistry._PLAN_KEYS, _spawn_point=lambda t: (calls.append(1), (t["x"], 60, t["z"]))[1])
    town = {"id": "t1", "x": 100, "z": 200, "h": 59, "type": "city", "r": 60, "gen": 2}
    a = TownRegistry.spawn_point(reg, town)
    b = TownRegistry.spawn_point(reg, town)
    check(a == b == (100, 60, 200) and len(calls) == 1, "a town's spawn point is planned once and kept (%d plan)" % len(calls))
    town["r"] = 80
    TownRegistry.spawn_point(reg, town)
    check(len(calls) == 2, "a town grown (its record changed) is planned afresh")

    # ---- the garbage collector settled
    Session._gc_settle()
    check(gc.get_freeze_count() > 0, "the game loop's settle collects and freezes what the game holds (%d objects)" % gc.get_freeze_count())
    gc.unfreeze()


def live(seed):
    from test_captivity import join, ticks
    from sentient.app import App
    from sentient.items import items as I
    from sentient.sim.npcs import NPCManager
    data = tempfile.mkdtemp(prefix="lag_")
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Lag", "seed": seed, "size": 2048})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn, ws = join(app)
        p, w, mgr = s.player, s.world, s.npcs
        p.body.god = True
        ticks(s, 300)

        # ---- Q: an item thrown from the hand through the real message
        p.inv.slots[0] = I.make("stick", 3)
        before = set(s.entities.items)
        s._handle(conn, {"t": "inv", "op": "drop", "a": 0, "n": 1})
        new = [e for k, e in s.entities.items.items() if k not in before]
        check(len(new) == 1, "Q throws one item out of the hand")
        if new:
            e = new[0]
            ys, snaps = [e.pos[1]], []
            for _ in range(60):
                s._tick(0.05)
                ys.append(e.pos[1])
                snaps.append(e.snapshot())
            apex = ys.index(max(ys))
            land = next((i for i, y in enumerate(ys) if i > apex and y == ys[-1]), None)
            check(all(b <= a + 1e-9 for a, b in zip(ys[apex:], ys[apex + 1:])), "it never goes back up once it falls")
            check(land is not None and all(y == ys[-1] for y in ys[land:]), "it comes down once and stays (y per tick %s)"
                  % [round(y, 3) for y in ys[:18]])
            frac = e.pos[1] - math.floor(e.pos[1])
            check(e.rest and (abs(frac - 0.001) < 1e-6 or abs(frac - 0.501) < 1e-6),
                  "and lies on the top of what it hit (y %.3f)" % e.pos[1])
            check(any("v" in sn for sn in snaps[:3]) and "v" not in snaps[-1], "its snapshots carry its velocity in flight and none at rest")

        # ---- the anim the snapshots show
        idle = [n for n in mgr.active.values() if n.alive and n.anim in ("idle", "look_around") and not n.sitting
                and not n.sleeping and math.dist(n.pos, p.pos) < 60]
        if not idle:
            # (nobody happens to be standing about just now: the nearest person on their feet stands for one - only what
            # the snapshot shows of them is checked here)
            up = sorted((n for n in mgr.active.values() if n.alive and not n.sitting and not n.sleeping
                         and not n.body.unconscious), key=lambda n: math.dist(n.pos, p.pos))
            if up:
                up[0].anim = "idle"
                idle = up[:1]
        check(bool(idle), "someone standing about to push (%d)" % len(idle))
        if idle:
            n = idle[0]
            own = n.anim
            mgr.snapshots(p.pos)
            n.pos[0] += 0.09                      # a personal-space push between two snapshots
            s.tick_n += 2
            rec = next(r for r in mgr.snapshots(p.pos) if r["id"] == n.id)
            check(rec["anim"] == "walk" and n.anim == own, "pushed 9 cm between snapshots, %s is shown walking (own anim %s kept)"
                  % (n.id, own))
            s.tick_n += 2
            rec = next(r for r in mgr.snapshots(p.pos) if r["id"] == n.id)
            check(rec["anim"] == own, "standing still again, shown %s" % own)

        # ---- find_seat, spawn points, the weather a body feels: same answers as before
        reg = s.townreg
        towns = list(s.towns) if isinstance(s.towns, list) else list(s.towns.values())
        ok = all(reg.spawn_point(t) == reg._spawn_point(t) for t in towns[:12])
        check(ok, "every town's kept spawn point is the one a fresh plan gives (%d towns)" % min(12, len(towns)))
        t0 = time.perf_counter()
        for t in towns[:12]:
            reg.spawn_point(t)
        check((time.perf_counter() - t0) * 1000 < 5, "and asking again costs nothing (%.2f ms for 12)" % ((time.perf_counter() - t0) * 1000))
        same = total = 0
        for n in list(mgr.active.values())[:20]:
            for kind in (None, "tavern", "worship"):
                total += 1
                taken = None
                best = None
                for e_ in reg.buildings.get(n.town, []):
                    if kind == "tavern" and e_.get("store") != "tavern":
                        continue
                    if kind == "worship" and e_.get("store") != "temple" and e_.get("kind") not in ("cathedral",):
                        continue
                    for a in e_["anchors"]:
                        if a["k"] != "seat" or (kind == "worship" and not a.get("worship")):
                            continue
                        if any(o.sitting == tuple(a["p"]) for o in mgr.active.values()):
                            continue
                        d = math.dist(a["p"], n.pos)
                        if d <= 80 and (best is None or d < best[0]):
                            best = (d, e_["key"], a)
                same += NPCManager.find_seat(mgr, n, kind) == ((best[1], best[2]) if best else taken)
        check(same == total, "find_seat in a real town: the same seat as the old way (%d of %d)" % (same, total))
        bad = 0
        for n in mgr.active.values():
            st = s.weather.sample(n.pos[0], n.pos[2])
            got = s.weather._env_sample(n.pos[0], n.pos[2])
            bad += any(st[k] != got[k] for k in got)
        check(bad == 0, "the weather a body feels is exactly the full sample's (%d people)" % len(mgr.active))
    finally:
        try:
            app.session.stop()
        except Exception:
            pass
        shutil.rmtree(data, ignore_errors=True)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    seed = int(args[0]) if args else 777
    t0 = time.time()
    offline()
    if "--quick" not in sys.argv:
        live(seed)
    print("%d failure(s), %.0f s" % (len(FAILS), time.time() - t0))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
