"""The player's tools, checked on the server:

  * a Waypoint in the starter kit (and given once to a world from before it); set down, it is the respawn point and
    the client is told where it is; L brings the player back to it from anywhere; broken, it's gone;
  * creative mode's palette gives a stack of anything (and nothing outside creative mode);
  * the dead only rise from graveyards and crypts with the setting on (off by default);
  * the NPC Collar's chain fixed to a hook on a wall: the collar item stays with it, the person on it is held within
    the chain's reach of the hook (and can still go about what they can), it all survives a save and reload,
    taking it back puts the item in the first free slot and the chain in hand again, and a hook whose block is
    broken lets go (the collar item falls where it was).

    python tests/test_tools.py [seed]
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


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 777
    from test_captivity import join, ticks
    from sentient.app import App
    from sentient.ai import nav
    from sentient.world import blocks as B
    from sentient.sim.player import Player
    from sentient.persist import writer
    data = tempfile.mkdtemp(prefix="tools_")
    t0 = time.time()
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Tools", "seed": seed, "size": 2048})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn, ws = join(app)
        p, w, mgr = s.player, s.world, s.npcs
        p.body.god = True
        ticks(s, 200)

        # ---- the waypoint
        wslot = next((i for i, it in enumerate(p.inv.slots) if it and it.get("k") == "b:waypoint"), None)
        check(wslot is not None, "a Waypoint in the starter kit (slot %s)" % wslot)
        old = Player.from_json({"kit": 2, "inv": {"size": 36, "slots": [None] * 36}})
        check(any(it and it.get("k") == "b:waypoint" for it in old.inv.slots), "and one turns up in a world from before waypoints")
        c = nav.nearest_standable(w, int(p.pos[0]) + 3, int(p.pos[1]), int(p.pos[2]), 3)
        here = list(p.pos)
        p.inv.slots[8], p.inv.slots[wslot] = p.inv.slots[wslot], p.inv.slots[8]
        p.hotbar = 8
        sent = []
        bc = s.app.broadcast
        s.app.broadcast = lambda m, *a, **k: (sent.append(m), bc(m, *a, **k))[1]
        s._handle(conn, {"t": "place", "x": c[0], "y": c[1], "z": c[2], "face": 1, "hit": [c[0] + 0.5, c[1], c[2] + 0.5]})
        s.app.broadcast = bc
        check(w.get(*c) == B.WAYPOINT and p.waypoint == [c[0], c[1], c[2]], "set down, it is the waypoint (%s)" % (p.waypoint,))
        check(any(m.get("t") == "waypoint" and m.get("pos") == [c[0], c[1], c[2]] for m in sent + ws.out), "and the client is told where it is")
        p.pos = [here[0] + 40, here[1] + 20, here[2] + 40]
        ws.out.clear()
        s._handle(conn, {"t": "waypoint", "op": "tp"})
        check(math.hypot(p.pos[0] - (c[0] + 0.5), p.pos[2] - (c[2] + 0.5)) < 1.6 and p.pos[1] >= c[1] + 0.9,
              "L brings the player back onto it (%s)" % [round(v, 1) for v in p.pos])
        p.pos = [here[0] + 30, here[1], here[2] - 30]
        s._handle(conn, {"t": "respawn"})
        check(math.hypot(p.pos[0] - (c[0] + 0.5), p.pos[2] - (c[2] + 0.5)) < 1.6, "respawning puts them there too")
        s.break_block(c[0], c[1], c[2], cause=("player", p.id), drop=False)
        check(p.waypoint is None, "broken, the waypoint is gone")

        # ---- creative palette
        p.pos = list(here)
        ws.out.clear()
        n0 = sum(it["n"] for it in p.inv.slots if it and it["k"] == "b:glass")
        s._handle(conn, {"t": "creative_give", "k": "b:glass", "n": 64})
        check(sum(it["n"] for it in p.inv.slots if it and it["k"] == "b:glass") == n0, "the palette gives nothing outside creative mode")
        s._handle(conn, {"t": "creative", "on": True})
        s._handle(conn, {"t": "creative_give", "k": "b:glass", "n": 64})
        s._handle(conn, {"t": "creative_give", "k": "torch", "n": 1})
        check(sum(it["n"] for it in p.inv.slots if it and it["k"] == "b:glass") == n0 + 64, "in creative mode: a stack of glass")
        check(any(it and it["k"] == "torch" for it in p.inv.slots), "and a torch")
        s._handle(conn, {"t": "creative", "on": False})

        # ---- the dead rise from graves only with the setting on
        haunts = [(t, a) for t in s.towns for e in s.townreg.buildings.get(t["id"], []) for a in e.get("anchors", []) if a["k"] == "haunt"]
        if haunts:
            t, a = min(haunts, key=lambda ta: math.dist(ta[1]["p"], p.pos))
            hx, hy, hz = a["p"]
            for dx in range(-3, 4):
                for dz in range(-3, 4):
                    w.request((hx >> 4) + dx, (hz >> 4) + dz)
            for dx in range(-3, 4):
                for dz in range(-3, 4):
                    w.wait_chunk((hx >> 4) + dx, (hz >> 4) + dz, 30)
            p.pos = [hx + 0.5, hy, hz + 8.5]
            s.clock.t = ((s.clock.day + 23 / 24.0) - 0.25) * 1200.0
            cr = s.creatures

            def undead_near():
                return sum(1 for c_ in cr.items.values() if c_.temper == "undead" and math.dist(c_.pos, a["p"]) < 12)
            u0 = undead_near()
            check(not s.grave_zombies, "the dead rising from graves is off by default")
            for _ in range(60):
                cr._night_spawns()
            check(undead_near() == u0, "and off, nothing climbs out of the graveyard (%d)" % (undead_near() - u0))
            s.grave_zombies = True
            for _ in range(60):
                cr._night_spawns()
            check(undead_near() > u0, "on, the dead rise (%d)" % (undead_near() - u0))
            s.grave_zombies = False
            for cid in [cid for cid, c_ in cr.items.items() if c_.temper == "undead"]:
                cr.items.pop(cid, None)
            s.clock.t = ((s.clock.day + 1 + 11 / 24.0) - 0.25) * 1200.0
            p.pos = list(here)
            ticks(s, 100)

        # ---- the chain on a hook
        n = None
        for o in sorted(mgr.active.values(), key=lambda o: math.dist(o.pos, p.pos)):
            if o.alive and o.age >= 20 and not o.d.get("party") and not o.sleeping:
                n = o
                break
        c = nav.nearest_standable(w, int(math.floor(n.pos[0] + 1.2)), int(math.floor(n.pos[1])), int(math.floor(n.pos[2])), 2)
        p.pos = [c[0] + 0.5, c[1], c[2] + 0.5]
        p.hotbar = 7
        s._handle(conn, {"t": "collar", "id": n.id})
        check(p.leash == n.id, "%s collared, chain in hand" % n.name)
        # a post to fix it to: a stone block beside the player, at head height, with its east face free
        post = None
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1), (2, 0), (0, 2)):
            x, y, z = c[0] + dx, c[1] + 1, c[2] + dz
            if w.get(x, y, z) == 0 and w.get(x + 1, y, z) == 0:
                w.set(x, y, z, B.bid("stone"), 0, ("player", p.id))
                post = (x, y, z)
                break
        check(post is not None, "a stone post to fix the chain to")
        ws.out.clear()
        s._handle(conn, {"t": "collar_hook", "x": post[0], "y": post[1], "z": post[2], "face": 5})
        hk = (n.d.get("collar") or {}).get("hook")
        check(hk is not None and p.leash is None, "the chain is fixed to a hook on the post, not in hand any more")
        check(not any(it and it.get("k") == "npc_collar" for it in p.inv.slots), "and the collar item went with it")
        snap = next((x for x in mgr.snapshots(p.pos) if x["id"] == n.id), {})
        check(snap.get("hook") and snap["hook"][4:] == list(post), "the client is told where the hook is (%s)" % snap.get("hook"))
        p.pos = [p.pos[0] + 18, p.pos[1], p.pos[2] + 6]
        far = 0.0
        for _ in range(600):
            s._tick(0.05)
            far = max(far, math.hypot(n.pos[0] - hk["at"][0], n.pos[2] - hk["at"][2]))
        check(far < mgr.COLLAR_LEN + 0.6, "for half a minute they stay within the chain's reach of the hook (at most %.1f m)" % far)
        # through a save and reload
        nid = n.id
        app.unload()
        app.load_world("Tools")
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn, ws = join(app, around=3)
        p, w, mgr = s.player, s.world, s.npcs
        p.body.god = True
        for _ in range(10):
            ticks(s, 20)
            if nid in mgr.active:
                break
        n = mgr.active.get(nid)
        hk2 = ((n.d.get("collar") or {}).get("hook")) if n else None
        check(n is not None and hk2 is not None and hk2["block"] == list(post), "after a reload they're still chained to the same hook")
        ticks(s, 200)
        check(n is not None and math.hypot(n.pos[0] - hk2["at"][0], n.pos[2] - hk2["at"][2]) < mgr.COLLAR_LEN + 0.6, "and within its reach")
        # taking it back
        p.pos = [post[0] + 1.5, post[1] - 1, post[2] + 0.5]
        ws.out.clear()
        s._handle(conn, {"t": "collar_unhook", "id": nid})
        slot = next((i for i, it in enumerate(p.inv.slots) if it and it.get("k") == "npc_collar"), None)
        first_free_before = slot
        check(slot is not None and p.inv.slots[slot].get("on") == nid and p.leash == nid,
              "right-click on the hook: the collar item back (slot %s) and the chain in hand again" % slot)
        check(not (n.d.get("collar") or {}).get("hook"), "and the hook is empty")
        # it works as before: hook it again, then break the post
        p.hotbar = first_free_before if first_free_before is not None and first_free_before < 9 else p.hotbar
        if first_free_before is not None and first_free_before >= 9:
            p.inv.slots[7], p.inv.slots[first_free_before] = p.inv.slots[first_free_before], p.inv.slots[7]
            p.hotbar = 7
        s._handle(conn, {"t": "collar_hook", "x": post[0], "y": post[1], "z": post[2], "face": 5})
        check(bool((n.d.get("collar") or {}).get("hook")), "hooked again")
        s.break_block(post[0], post[1], post[2], cause=("player", p.id), drop=False)
        ticks(s, 5)
        dropped = [e for e in s.entities.items.values() if (e.item or {}).get("k") == "npc_collar"]
        check(not (n.d.get("collar") or {}).get("hook") and dropped, "the post broken, the hook lets go and the collar item falls there")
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
