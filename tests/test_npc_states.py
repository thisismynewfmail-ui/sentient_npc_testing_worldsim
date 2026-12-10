"""States of body and mind, checked on the server:

  * death: someone who dies falls, has no brain any more, can't be talked to, greys as the body rots, stays where it
    fell through a save and reload, and is gone after eight days;
  * God mode for an NPC: they take damage like anyone, never faint, never drop below a sliver of health, and heal
    back by themselves;
  * sight: nobody sees through a wall, nor behind their own back - but someone in front of them, in the open, is seen;
  * pregnancy (F6): never for a child; for a woman it is set to the stage asked, slows her down, and ends in a birth;
  * no hunger/thirst (F6): only those two meters are held - everything else goes on;
  * clothing: someone underdressed in public with people about feels it at once and sees to it, and the people
    around react (and take it in).

    python tests/test_npc_states.py [seed]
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
    from sentient.ai import perception as P
    from sentient.ai import actions as A
    from sentient.items import clothing as C
    from sentient.persist import writer
    data = tempfile.mkdtemp(prefix="states_")
    t0 = time.time()
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "States", "seed": seed, "size": 2048})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn, ws = join(app)
        p, w, mgr = s.player, s.world, s.npcs
        p.body.god = True
        s.clock.t = ((s.clock.day + 11 / 24.0) - 0.25) * 1200.0           # late morning: everyone up and about
        ticks(s, 300)
        people = [n for n in mgr.active.values() if n.alive and not n.d.get("party") and not n.sleeping]

        def near_player(o, off=2):
            c = nav.nearest_standable(w, int(o.pos[0]) + off, int(o.pos[1]), int(o.pos[2]), 2)
            p.pos = [c[0] + 0.5, c[1], c[2] + 0.5]

        # ---- death
        dead = people[0]
        near_player(dead)
        dead.pos[1] += 3.0                                    # dying in mid-air: the body has to fall
        s._handle(conn, {"t": "npc_admin", "id": dead.id, "op": "kill"})
        ticks(s, 60)
        check(not dead.alive and dead.id not in mgr.brains and dead.on_ground, "the dead fall and think no more (%s)" % dead.name)
        ws.out.clear()
        s._handle(conn, {"t": "npc_interact", "id": dead.id})
        texts = [m.get("text") for m in ws.out if m.get("t") == "notify"]
        check(any("dead" in (t or "") for t in texts) and not any(m.get("t") == "npc_menu" for m in ws.out),
              "pressing E on them: %s" % texts)
        dead.d["corpse"]["t"] -= 1200.0                       # a game day later
        ticks(s, 5)
        check(0.3 < getattr(dead, "rot", 0) < 0.7, "a day on, the body is greying (rot %.2f)" % getattr(dead, "rot", 0))
        snap = next((x for x in mgr.snapshots(p.pos) if x["id"] == dead.id), {})
        check(snap.get("dead") and snap.get("rot", 0) > 0.3 and not snap.get("held") and not snap.get("pose"), "the client is told (%s)"
              % {k: snap.get(k) for k in ("dead", "rot", "held", "pose")})
        did, dpos = dead.id, list(dead.pos)
        app.unload()
        app.load_world("States")
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn, ws = join(app, around=3)
        p, w, mgr = s.player, s.world, s.npcs
        p.body.god = True
        ticks(s, 60)
        body = mgr.active.get(did)
        check(body is not None and not body.alive and math.dist(body.pos, dpos) < 1.0, "after a reload the body lies where it fell")
        if body is not None:
            body.d["corpse"]["t"] -= 1200.0 * 8
            ticks(s, 5)
        check(did not in mgr.active and not mgr.index[did].get("corpse"), "eight days on, it's gone")
        people = [n for n in mgr.active.values() if n.alive and not n.d.get("party") and not n.sleeping and n.id != did]

        # ---- God mode for an NPC
        g = next(n for n in people if n.age >= 18)
        s._handle(conn, {"t": "npc_admin", "id": g.id, "op": "god", "on": True})
        check(g.body.immortal and not g.body.god, "God mode: immortal, not invulnerable")
        fainted = False
        for k in range(12):
            g.body.hit("head" if k % 3 == 0 else "chest", 60.0, "blunt", None, mgr.rng)
            for _ in range(10):
                s._tick(0.05)
                fainted = fainted or g.body.unconscious or g.anim in ("faint", "unconscious")
        h_low = g.body.health()
        check(g.alive and not fainted, "a dozen hard blows: still alive and never fainted (health %.2f)" % h_low)
        check(min(pt["hp"] for pt in g.body.parts.values()) >= 0.999, "no part ever below 1 point")
        head0 = g.body.parts["head"]["hp"]
        ticks(s, 20 * 10)
        healed = g.body.parts["head"]["hp"] - head0
        check(8.0 <= healed <= 12.5 or g.body.parts["head"]["hp"] >= g.body.parts["head"]["max"],
              "and they heal by themselves, a point a second (head +%.1f in 10 s)" % healed)
        s._handle(conn, {"t": "npc_admin", "id": g.id, "op": "god", "on": False})

        # ---- sight: never through a wall, never behind them
        n = next(x for x in people if x is not g and x.age >= 10)
        mgr.brains[n.id].finish(mgr, interrupted=True)
        eye = (n.pos[0], n.pos[1] + 1.62, n.pos[2])
        found = None
        for ang in range(0, 360, 10):
            for d in (3, 4, 5, 6, 7):
                x, z = n.pos[0] + math.cos(math.radians(ang)) * d, n.pos[2] + math.sin(math.radians(ang)) * d
                c = nav.nearest_standable(w, int(math.floor(x)), int(math.floor(n.pos[1])), int(math.floor(z)), 0)
                if c and P.raycast_visibility(w, eye, (c[0] + 0.5, c[1] + 1.2, c[2] + 0.5)) == 0.0 \
                        and P.raycast_visibility(w, eye, (c[0] + 0.5, c[1] + 1.6, c[2] + 0.5)) == 0.0:
                    found = c
                    break
            if found:
                break

        def awareness(face_player):
            n.d["aware"] = {}
            for _ in range(12):
                yaw = math.atan2(-(p.pos[0] - n.pos[0]), -(p.pos[2] - n.pos[2]))
                n.yaw = yaw if face_player else yaw + math.pi
                n.look = None
                mgr._perceive(n, s.clock.t)
            return n.d["aware"].get(p.id, 0.0)
        if found:
            p.pos = [found[0] + 0.5, found[1], found[2] + 0.5]
            a = awareness(True)
            check(a == 0.0, "the player right behind a wall, %.1f m away, facing them: unseen (%.2f)" % (math.dist(p.pos, n.pos), a))
        clear = None
        for ang in range(0, 360, 15):
            for d in (5, 4, 6, 3):
                x, z = n.pos[0] + math.cos(math.radians(ang)) * d, n.pos[2] + math.sin(math.radians(ang)) * d
                c = nav.nearest_standable(w, int(math.floor(x)), int(math.floor(n.pos[1])), int(math.floor(z)), 0)
                if c and P.raycast_visibility(w, eye, (c[0] + 0.5, c[1] + 1.2, c[2] + 0.5)) > 0.5 \
                        and P.raycast_visibility(w, eye, (c[0] + 0.5, c[1] + 1.6, c[2] + 0.5)) > 0.5:
                    clear = c
                    break
            if clear:
                break
        check(clear is not None, "found a clear line of sight to stand in")
        if clear:
            p.pos = [clear[0] + 0.5, clear[1], clear[2] + 0.5]
            check(awareness(True) > 0.6, "in front of them in the open, %.1f m: seen" % math.dist(p.pos, n.pos))
            check(awareness(False) == 0.0, "behind their back: not seen")

        # ---- pregnancy
        kid = next((x for x in people if x.age < 18), None)
        if kid is not None:
            s._handle(conn, {"t": "npc_admin", "id": kid.id, "op": "pregnancy", "on": True, "stage": 0.5})
            check(kid.body.pregnant is None, "never for a child")
        woman = next(x for x in people if x.sex == "f" and x.age >= 18 and x is not g)
        v0 = woman.walk_speed()
        s._handle(conn, {"t": "npc_admin", "id": woman.id, "op": "pregnancy", "on": True, "stage": 0.85})
        ticks(s, 10)
        check(bool(woman.body.pregnant) and abs(woman.preg - 0.85) < 0.03, "a woman set to 85%% along is (%.2f)" % woman.preg)
        check(woman.walk_speed() < v0, "and slower on her feet (%.2f -> %.2f)" % (v0, woman.walk_speed()))
        snap = next((x for x in mgr.snapshots(p.pos) if x["id"] == woman.id), {})
        check(abs(snap.get("preg", 0) - 0.85) < 0.03, "the client is told how far along (%s)" % snap.get("preg"))
        kids0 = len((woman.d.get("family") or {}).get("children", []))
        woman.body.pregnant["due"] = s.clock.t + 1.0
        ticks(s, 200)
        kids = (woman.d.get("family") or {}).get("children", [])
        check(len(kids) > kids0 and not woman.body.pregnant, "and in time the baby comes (%d children)" % len(kids))

        # ---- no hunger or thirst (and nothing else held)
        f = next(x for x in people if x is not woman and x is not g and x.age >= 18)
        f.body.hunger, f.body.thirst = 0.6, 0.6
        e0 = f.body.energy
        s._handle(conn, {"t": "npc_admin", "id": f.id, "op": "no_food", "on": True})
        ticks(s, 2000)
        check(f.body.hunger == 0.0 and f.body.thirst == 0.0, "no hunger/thirst: both held at nothing")
        check(abs(f.body.energy - e0) > 1e-4 or f.sleeping, "everything else carries on (energy %.3f -> %.3f)" % (e0, f.body.energy))
        s._handle(conn, {"t": "npc_admin", "id": f.id, "op": "no_food", "on": False})
        ticks(s, 2000)
        check(f.body.hunger > 0.0, "switched off again, hunger comes back (%.3f)" % f.body.hunger)

        # ---- underdressed in public
        keep = ("inner_top", "inner_bottom", "feet", "feet_outer", "feet_inner")
        cand = [x for x in people if x.age >= 18 and x not in (woman, g, f) and x.alive and not x.sleeping]
        bare = max(cand, key=lambda x: C.modesty_state({k: v for k, v in x.outfit.items() if k in keep}))   # down to their underwear
        c0 = nav.nearest_standable(w, int(p.pos[0]) + 6, int(p.pos[1]), int(p.pos[2]), 3)
        bare.pos = [c0[0] + 0.5, c0[1], c0[2] + 0.5]
        others = [x for x in cand if x is not bare][:4]
        for i, o in enumerate(others):
            a = i * 1.5
            c = nav.nearest_standable(w, int(bare.pos[0] + math.cos(a) * 4), int(bare.pos[1]), int(bare.pos[2] + math.sin(a) * 4), 2)
            if c:
                o.pos = [c[0] + 0.5, c[1], c[2] + 0.5]
            o.yaw = math.atan2(-(bare.pos[0] - o.pos[0]), -(bare.pos[2] - o.pos[2]))
            mgr.brains[o.id].finish(mgr, interrupted=True)
            mgr.brains[o.id].switch(A.Idle(dur=8.0), mgr)
        for slot in list(bare.outfit):
            if slot not in keep:
                s._handle(conn, {"t": "npc_admin", "id": bare.id, "op": "toggle_slot", "slot": slot})
        for i, it in enumerate(bare.inv.slots):
            if it and it["k"].startswith("cloth:"):
                bare.inv.slots[i] = None
        ex0 = bare.modesty_exposure()
        p.pos = [p.pos[0] + 60, p.pos[1] + 30, p.pos[2]]          # the player well out of it
        seen_by = set()
        acts = set()
        for i in range(800):
            s._tick(0.05)
            for o in others:
                if (o.d.get("exposed_seen") or {}).get(bare.id):
                    seen_by.add(o.id)
            if mgr.brains.get(bare.id) and mgr.brains[bare.id].current:
                acts.add(mgr.brains[bare.id].current.name)
            if i == 100:
                sh = max(bare.mind.emotions.get("shame", 0), bare.mind.emotions.get("embarrassment", 0))
                check(ex0 > 0.25 and sh > 0.3, "underdressed in the street with people about: it hits them at once (%.2f)" % sh)
        check(len(seen_by) >= 1, "the people around take it in (%d of %d)" % (len(seen_by), len(others)))
        check(bare.modesty_exposure() < ex0 or {"put_on", "ask_clothes", "buy", "hide", "pickup"} & acts,
              "and they see to it (%s; exposure %.2f -> %.2f)" % (sorted(acts), ex0, bare.modesty_exposure()))

        # ---- a garment lying on the ground near someone without a top: they see it and go for it (deciding what to
        # do about it used to crash every time: item percepts had no distance)
        import random as _r
        bare2 = next((x for x in cand if x is not bare and x.alive and not x.sleeping), None)
        if bare2 is not None:
            c2 = nav.nearest_standable(w, int(bare2.pos[0]), int(bare2.pos[1]), int(bare2.pos[2]), 2)
            for slot in list(bare2.outfit):
                if slot not in keep:                     # down to their underwear, as above: they need something on
                    s._handle(conn, {"t": "npc_admin", "id": bare2.id, "op": "toggle_slot", "slot": slot})
            for i, it in enumerate(bare2.inv.slots):
                if it and it["k"].startswith("cloth:"):
                    bare2.inv.slots[i] = None
            tmpl = "tshirt" if "tshirt" in C.CLOTHES else next(k for k, t in C.CLOTHES.items() if t["slot"] == "outer_top" and t["g"] == "u")
            shirt = C.garment(tmpl, _r.Random(5), q=3)
            ent = s.entities.drop(shirt, [c2[0] + 2.5, c2[1] + 0.2, c2[2] + 0.5], delay=0.0)
            errs = []
            orig_decide = mgr.brains[bare2.id].decide

            def decide(ctx, force=False, _o=orig_decide):
                try:
                    return _o(ctx, force)
                except Exception as ex:                  # (the NPC manager would only print it, every tick)
                    errs.append(repr(ex))
                    raise
            mgr.brains[bare2.id].decide = decide
            ticks(s, 40)
            src = None
            try:
                src = mgr.clothes_source(bare2)
            except Exception as ex:
                errs.append(repr(ex))
            got = False
            for i in range(900):
                s._tick(0.05)
                if ent.id not in s.entities.items or any(it and it.get("k") == shirt["k"] for it in bare2.inv.slots) \
                        or (bare2.outfit.get("outer_top") or {}).get("k") == shirt["k"]:
                    got = True
                    break
            worn = False
            ex_before = bare2.modesty_exposure()
            if got:
                for i in range(900):
                    s._tick(0.05)
                    if (bare2.outfit.get(shirt.get("slot") or "outer_top") or {}).get("k") == shirt["k"]:
                        worn = True
                        break
            mgr.brains[bare2.id].decide = orig_decide
            check(not errs, "a garment on the ground near them breaks nothing (%s)" % (errs[:2],))
            check(src is not None and src[0] == "ground", "they know it is there to put on (%s)" % (src,))
            check(got, "and they go and pick it up (%s; exposure %.2f)" % (bare2.d.get("activity"), bare2.modesty_exposure()))
            check(worn, "then put it on (%s; exposure %.2f -> %.2f)" % (bare2.d.get("activity"), ex_before, bare2.modesty_exposure()))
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
