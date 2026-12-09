"""Everything about the people (and the towns) survives a save and reload, exactly:

  * every person near the player comes back where they stood, facing the same way, doing the same thing
    (asleep in their bed stays asleep there), with the same money, needs, feelings, memories, clothes and
    things in their pockets;
  * someone moved with the capsule tool stays where they were set down - not back at home;
  * people who went off into the background and came back keep their records in step during play;
  * a town with a building under way saves without error (the construction progress is kept).

    python tests/test_persistence.py [seed]
"""
import json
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


def ticks(s, n):
    for _ in range(n):
        s._tick(0.05)


def snapshot(mgr, n):
    br = mgr.brains.get(n.id)
    return {"pos": list(n.pos), "yaw": n.yaw, "act": br.current.name if br and br.current else None, "sleeping": bool(n.sleeping),
            "wallet": n.wallet, "hunger": n.body.hunger, "thirst": n.body.thirst, "joy": n.mind.emotions.get("joy", 0.0),
            "mem": len(n.mind.memories), "outfit": sorted((k, v.get("name")) for k, v in n.outfit.items()),
            "inv": sorted(str(x["k"]) for x in n.inv.slots if x)}


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 777
    from sentient.app import App
    from sentient.ai import nav
    from sentient.ai import actions as A
    from sentient.items import items as I
    from sentient.persist import writer
    data = tempfile.mkdtemp(prefix="persist_")
    t0 = time.time()
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Keep", "seed": seed, "size": 2048})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn = join(app)
        p = s.player
        p.body.god = True
        w = s.world
        ticks(s, 800)
        mgr = s.npcs
        people = [n for n in mgr.active.values() if n.alive and not n.d.get("party")]
        check(len(people) >= 6, "%d people about" % len(people))

        # someone asleep in their own bed
        sleeper = None
        for n in people:
            bed = mgr.my_bed(n)
            if bed and w.get(*bed["p"]) not in (None, 0):
                br = mgr.brains[n.id]
                if br.current is not None:
                    br.finish(mgr, interrupted=True)
                act = A.Sleep(anchor=bed)
                if act.start(n, mgr):
                    act.phase = "do"
                    act.on_arrive(n, mgr)
                    br.current = act
                    sleeper = n
                    break
        check(sleeper is not None and sleeper.sleeping, "%s is asleep in bed" % (sleeper.name if sleeper else "nobody"))

        # someone moved with the capsule tool, far from where they were
        s._handle(conn, {"t": "creative", "on": True})
        moved = next(n for n in people if n is not sleeper)
        home_before = [round(v, 1) for v in moved.pos]
        c = nav.nearest_standable(w, int(moved.pos[0]) + 2, int(moved.pos[1]), int(moved.pos[2]), 2)
        p.pos = [c[0] + 0.5, c[1], c[2] + 0.5]
        s._handle(conn, {"t": "capsule", "op": "capture", "id": moved.id})
        p.pos = [p.pos[0] + 14, p.pos[1], p.pos[2] + 9]
        cell = nav.nearest_standable(w, int(p.pos[0]) + 3, int(p.pos[1]), int(p.pos[2]), 3)
        s._handle(conn, {"t": "capsule", "op": "release", "x": cell[0], "y": cell[1], "z": cell[2]})
        moved = mgr.active.get(moved.id)
        check(moved is not None and math.dist(moved.pos, home_before) > 8, "%s was set down %0.f m from where they were"
              % (moved.name if moved else "?", math.dist(moved.pos, home_before) if moved else 0))
        s._handle(conn, {"t": "creative", "on": False})
        ticks(s, 300)                                # they come to and go on with their day

        # someone with changed money, mood, clothes and pockets
        rich = next(n for n in people if n not in (sleeper, moved))
        rich.wallet += 77.0
        rich.mind.feel("joy", 0.6, None, "a lucky find", None, mgr.now())
        rich.inv.add(I.make("bread", 3))
        if rich.outfit and rich.age >= 18:
            slot = sorted(rich.outfit)[0]
            s._handle(conn, {"t": "npc_admin", "id": rich.id, "op": "toggle_slot", "slot": slot})

        # a building under way in some town
        reg = s.townreg
        proj = None
        for tid, st in reg.state.items():
            if st.get("projects"):
                proj = (tid, st["projects"][0])
                break
        if proj is None:
            # commission a house on a free lot (as the player can): the town's builders start on it
            for tid in [people[0].town] + [t["id"] for t in s.towns]:
                lots = [e for e in reg.buildings.get(tid, []) if e.get("status") in ("lot", "ruin") and e.get("kind") not in ("mega", "plaza", "graveyard")]
                if lots and reg.commission(tid, lots[0]["key"], "nobody") is not None:
                    st = reg.state.get(tid, {})
                    proj = (tid, st["projects"][0]) if st.get("projects") else None
                    break
        check(proj is not None, "a building is under way")
        if proj:
            reg.project_blueprint(proj[1])
            reg.advance_project(proj[0], proj[1], 5, place=False)

        keep = {n.id: snapshot(mgr, n) for n in mgr.active.values() if n.alive}
        before_progress = proj[1]["progress"] if proj else None
        q0 = time.time()
        app.unload()
        check(not writer.busy(), "saved and flushed in %.1f s" % (time.time() - q0))
        tfile = os.path.join(data, "saves", "Keep", "towns", "%s.json" % proj[0]) if proj else None
        if tfile and os.path.exists(tfile):
            with open(tfile, "r", encoding="utf-8") as f:
                td = json.load(f)
            saved = [x for x in td.get("state", {}).get("projects", []) if x.get("key") == proj[1].get("key")]
            check(bool(saved) and saved[0].get("progress") == before_progress and "_bp" not in saved[0],
                  "a town with a building under way saved (progress %s)" % (saved[0].get("progress") if saved else None))
        elif proj:
            check(False, "the town file was written (%s)" % tfile)

        # ---- reload
        app.load_world("Keep")
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn = join(app)
        mgr = s.npcs
        spawned = {}
        spawned_snap = {}
        orig_activate = mgr.activate

        def activate(nid, at=None):
            n = orig_activate(nid, at)
            if n is not None:
                spawned[nid] = list(n.pos)            # where they appear, before they take a step
                spawned_snap[nid] = snapshot(mgr, n)
            return n
        mgr.activate = activate
        for _ in range(6):
            ticks(s, 20)
            if all(nid in mgr.active for nid in keep):
                break
        from sentient.sim.npcs import ACTIVE_RADIUS
        pp = s.player.pos
        near = {nid for nid, k in keep.items() if math.hypot(k["pos"][0] - pp[0], k["pos"][2] - pp[2]) < ACTIVE_RADIUS - 4}
        back = {nid: mgr.active.get(nid) for nid in keep}
        missing = [nid for nid in near if back.get(nid) is None]
        check(not missing, "everyone within reach of the player is back (%d of %d%s)" % (len(near) - len(missing), len(near),
                                                                                     ("; missing: %s" % [mgr.index[x]["name"] for x in missing]) if missing else ""))
        far = [nid for nid in keep if nid not in near and back.get(nid) is None]
        kept_far = [nid for nid in far if mgr.index[nid].get("pos_valid") and math.dist(mgr.index[nid]["pos"], keep[nid]["pos"]) < 0.75]
        check(len(kept_far) == len(far), "people further off wait in the background with their exact place on record (%d of %d)"
              % (len(kept_far), len(far)))
        off = []
        for nid, k in keep.items():
            n = back.get(nid)
            if n is None:
                continue
            d = math.dist(spawned.get(nid, n.pos), k["pos"])
            if d > 0.75:
                off.append((n.name, round(d, 1)))
        check(not off, "everyone is where they stood when the game was saved%s" % ((" (off: %s)" % off[:5]) if off else ""))
        sl = back.get(sleeper.id) if sleeper else None
        check(sl is not None and sl.sleeping and mgr.brains[sl.id].current is not None and mgr.brains[sl.id].current.name == "sleep",
              "the sleeper is still asleep in bed")
        mv = back.get(moved.id) if moved else None
        check(mv is not None and math.dist(spawned.get(mv.id, mv.pos), keep[mv.id]["pos"]) < 0.75,
              "the person moved with the capsule tool stayed where they were set down")
        rc = back.get(rich.id)
        k = keep[rich.id]
        rs = spawned_snap.get(rich.id, {})
        check(rc is not None and abs(rc.wallet - k["wallet"]) < 0.01, "money kept (%.2f)" % (rc.wallet if rc else -1))
        check(rc is not None and abs(rs.get("joy", -1) - k["joy"]) < 0.05 and rs.get("mem") == k["mem"],
              "feelings and memories kept (joy %.2f/%.2f, memories %s/%s)" % (rs.get("joy", -1), k["joy"], rs.get("mem"), k["mem"]))
        check(rc is not None and sorted((a, b.get("name")) for a, b in rc.outfit.items()) == k["outfit"] and
              sorted(str(x["k"]) for x in rc.inv.slots if x) == k["inv"], "clothes and pockets kept")
        needs_off = [n.name for nid, n in back.items() if n is not None and nid in spawned_snap and
                     (abs(spawned_snap[nid]["hunger"] - keep[nid]["hunger"]) > 0.02 or abs(spawned_snap[nid]["thirst"] - keep[nid]["thirst"]) > 0.02)]
        check(not needs_off, "hunger and thirst kept for everyone%s" % ((" (off: %s)" % needs_off[:4]) if needs_off else ""))

        # ---- in play: someone sent to the background and woken again keeps their record
        x = next((n for n in mgr.active.values() if n.alive and not n.d.get("party") and not n.sleeping), None)
        if x is not None:
            x.wallet += 11.0
            w0 = x.wallet
            pos0 = list(x.pos)
            mgr.release(x.id)
            y = mgr.activate(x.id)
            check(y is not None and abs(y.wallet - w0) < 0.01 and math.dist(y.pos, pos0) < 0.75,
                  "sent to the background and woken again: same place, same money")

        # ---- people away from their own town (set down out in the wilds) come back too, exactly where they were
        s._handle(conn, {"t": "creative", "on": True})
        p = s.player
        w = s.world
        t = s.townreg.town_at(p.pos[0], p.pos[2]) or min(s.towns, key=lambda t: math.hypot(t["x"] - p.pos[0], t["z"] - p.pos[2]))
        caught = []
        for o in sorted(mgr.active.values(), key=lambda o: math.dist(o.pos, p.pos)):
            if o.alive and not o.d.get("party") and o.age >= 18 and len(caught) < 3:
                c = nav.nearest_standable(w, int(o.pos[0]) + 1, int(o.pos[1]), int(o.pos[2]), 2)
                p.pos = [c[0] + 0.5, c[1], c[2] + 0.5]
                s._handle(conn, {"t": "capsule", "op": "capture", "id": o.id})
                if o.id not in mgr.active:
                    caught.append(o.id)
        spot = None
        for ang in range(0, 360, 20):
            x = t["x"] + math.cos(math.radians(ang)) * (t["r"] * 1.3 + 100)
            z = t["z"] + math.sin(math.radians(ang)) * (t["r"] * 1.3 + 100)
            cx, cz = int(x) >> 4, int(z) >> 4
            for dx in range(-2, 3):
                for dz in range(-2, 3):
                    w.request(cx + dx, cz + dz)
            for dx in range(-2, 3):
                for dz in range(-2, 3):
                    w.wait_chunk(cx + dx, cz + dz, 30)
            sy = w.surface_y(int(x), int(z))
            c = nav.nearest_standable(w, int(x), sy + 1, int(z), 3) if sy and sy > 48 else None
            if c and not s.townreg.town_at(c[0], c[2]):
                spot = c
                break
        check(spot is not None, "somewhere out in the wilds, %.0f m from %s" % (math.hypot(spot[0] - t["x"], spot[2] - t["z"]) if spot else -1, t["name"]))
        p.pos = [spot[0] + 0.5, spot[1], spot[2] - 5.5]
        for k, nid in enumerate(caught):
            s._handle(conn, {"t": "capsule", "op": "release", "x": spot[0] + k * 2, "y": spot[1], "z": spot[2], "id": nid})
        ticks(s, 300)                          # dazed, then about their business - away from home, out here
        for _ in range(20):                    # time for the background simulation of their town to come and go
            time.sleep(0.15)
            ticks(s, 15)
        wild = {nid: list(mgr.active[nid].pos) for nid in caught if nid in mgr.active}
        check(len(wild) == len(caught), "%d people set down out here (%s)" % (len(wild), [mgr.index[x]["name"] for x in caught]))
        app.unload()
        app.load_world("Keep")
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn = join(app)
        mgr = s.npcs
        spawned = {}
        orig_activate = mgr.activate

        def activate2(nid, at=None):
            n = orig_activate(nid, at)
            if n is not None:
                spawned[nid] = list(n.pos)
            return n
        mgr.activate = activate2
        for _ in range(40):
            ticks(s, 20)
            time.sleep(0.05)                   # (background jobs get their chance to interfere)
            if all(nid in spawned for nid in wild):
                break
        lost = [mgr.index[nid]["name"] for nid in wild if nid not in spawned]
        check(not lost, "after a reload everyone out here is back, though their town is far away%s" % ((" (missing: %s)" % lost) if lost else ""))
        off = [(mgr.index[nid]["name"], round(math.dist(spawned[nid], wild[nid]), 1)) for nid in wild if nid in spawned
               and math.dist(spawned[nid], wild[nid]) > 0.75]
        check(not off, "exactly where they were%s" % ((" (off: %s)" % off) if off else ""))

        # ---- someone held (on the collar) stays put while the player is away, whatever the background does
        mgr.activate = orig_activate
        p = s.player
        held_id = next((nid for nid in wild if nid in mgr.active), None)
        if held_id:
            h = mgr.active[held_id]
            p.hotbar = 7
            c = nav.nearest_standable(s.world, int(h.pos[0]) + 1, int(h.pos[1]), int(h.pos[2]), 2)
            p.pos = [c[0] + 0.5, c[1], c[2] + 0.5]
            s._handle(conn, {"t": "collar", "id": held_id})
            check(bool(h.d.get("collar")), "%s is collared" % h.name)
            ticks(s, 20)
            hpos = list(h.pos)
            p.pos = [p.pos[0] + 400, p.pos[1] + 40, p.pos[2]]       # far away: the chain drops, they go to the background
            for _ in range(60):
                ticks(s, 20)
                time.sleep(0.05)
            check(held_id not in mgr.active and mgr.index[held_id].get("pinned"), "out of reach they wait in the background, held")
            p.pos = [hpos[0] + 2.0, hpos[1], hpos[2]]
            for _ in range(20):
                ticks(s, 20)
                if held_id in mgr.active:
                    break
            h2 = mgr.active.get(held_id)
            check(h2 is not None and math.dist(h2.pos, hpos) < 1.5 and h2.d.get("collar"),
                  "back again, they are still there, still collared (%s)" % ([round(v, 1) for v in h2.pos] if h2 else None))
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
