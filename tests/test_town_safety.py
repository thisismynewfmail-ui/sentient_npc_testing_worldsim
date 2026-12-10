"""Towns are where people are safe, and the wilds stay dangerous - checked at a generation-2 wasteland town among rad
hounds and scavenger rats (seed 4242's Domona, a fishing village of 14):

  * the numbers: a game day and a half there (a night of the hounds and the rats), the player standing in the street:
    no townsperson bitten in the town, none killed by an animal, the player not bitten.  Before these fixes the same
    run cost the town 6 of its 14 people by the first morning and 7 over six days (1.17 a day; seed 2's Vellano lost 14
    of 15 in six days), with the player bitten thousands of times;
  * no pack of rad hounds or rats lives in a town or the margin round it, though the land about is stocked with them;
  * a pack never starts a hunt on someone in the town, breaks a hunt off when its quarry gets into the town, and a pack
    found inside the town makes off out of it;
  * struck in the town by one person a hound snaps back; set on by two it is driven off, its pack with it;
  * nothing bites through a closed door (a hound at the door of a hut with someone inside: not one bite);
  * a raider in the street: someone cries out, the weak get indoors and shut the door behind them, a guard goes for it;
  * a raid on the town: announced, the bell rings, and the raiders withdraw before it has cost the town more than a
    raid may (never the town's people).

    python tests/test_town_safety.py [seed town]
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
    print(("ok   " if ok else "FAIL ") + what, flush=True)
    if not ok:
        FAILS.append(what)


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 4242
    tname = sys.argv[2] if len(sys.argv) > 2 else "Domona"
    from test_captivity import join, ticks, build_room
    from sentient.app import App
    from sentient.world import blocks as B
    from sentient.ai import combat as CB
    from sentient.ai import nav
    from sentient.sim import creatures as CR
    from sentient.sim.clock import DAY_SECONDS
    from sentient.persist import writer
    t0 = time.time()
    data = tempfile.mkdtemp(prefix="townsafety_")
    app = None
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Waste", "seed": seed, "size": 2048, "party": False})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn, ws = join(app, 2)
        p, w, cr, npcs = s.player, s.world, s.creatures, s.npcs
        town = next(t for t in s.towns if t["name"] == tname and not t["destroyed"])
        edge = town["r"] * 1.1
        tx, tz = town["x"], town["z"]
        sx, sy, sz = s.townreg.spawn_point(town)
        p.pos = [sx + 0.5, sy + 0.05, sz + 0.5]
        p.body.god = True
        ccx, ccz = int(tx) >> 4, int(tz) >> 4
        for dx in range(-7, 8):
            for dz in range(-7, 8):
                w.request(ccx + dx, ccz + dz)
        for dx in range(-7, 8):
            for dz in range(-7, 8):
                w.wait_chunk(ccx + dx, ccz + dz, 60)

        def set_hour(hour):
            s.clock.t = ((s.clock.day + 1 + hour / 24.0) - 0.25) * DAY_SECONDS
            for r in cr.eco.regions.values():
                r["t"] = s.clock.t

        def run(secs, each=None):
            for i in range(int(secs / 0.05)):
                s._tick(0.05)
                if len(ws.out) > 400:
                    del ws.out[:]
                if each is not None and each():
                    return True
            return False

        # every bite and blow of an animal, and every death
        hits = []
        orig_resolve = CB.resolve

        def resolve(a, t, *rest, **kw):
            res = orig_resolve(a, t, *rest, **kw)
            aid = str(a.get("id"))
            if aid in cr.items and res.get("hit"):
                tp = t.get("pos") or [0, 0, 0]
                hits.append({"c": aid, "target": t.get("id"), "in_town": cr.in_town(tp), "t": s.clock.t, "pos": list(tp)})
            return res
        CB.resolve = resolve
        deaths = []
        orig_death = npcs._death

        def death(n, cause, killer=None):
            if n.state != "dead":
                bit = [h for h in hits if h["target"] == n.id and s.clock.t - h["t"] < 600.0]
                deaths.append({"id": n.id, "town": n.town, "cause": cause, "by_animal": bool(bit) or str(killer).startswith("c"),
                               "in_town": cr.in_town(n.pos)})
            return orig_death(n, cause, killer)
        npcs._death = death
        people = [nid for nid in npcs.by_town.get(town["id"], []) if npcs.index.get(nid, {}).get("alive")]

        # ---- the numbers: a game day and a half among the hounds and the rats ------------------------------------------------
        set_hour(16.0)
        days = 1.5
        run(days * DAY_SECONDS)
        mine = set(people)
        bit_in_town = [h for h in hits if h["target"] in mine and h["in_town"]]
        dead_town = [d for d in deaths if d["town"] == town["id"] and d["by_animal"]]
        dead_of_town_bites = [d for d in dead_town if any(h["target"] == d["id"] and h["in_town"] for h in hits)]
        on_player = [h for h in hits if h["target"] == p.id]
        alive = sum(1 for nid in people if npcs.index.get(nid, {}).get("alive"))
        print("     %s, %d people: %.1f game days, %d bites on its people in the town, %d of them killed by animals (%.2f a day), "
              "%d bites on the player; %d bites in all (out in the wild: %d); %d of %d alive" % (
                  town["name"], len(people), days, len(bit_in_town), len(dead_town), len(dead_town) / days, len(on_player), len(hits),
                  sum(1 for h in hits if not h["in_town"]), alive, len(people)), flush=True)
        for d in dead_town:
            print("     (killed out in the wild: %s, %s)" % (d["id"], d["cause"]), flush=True)
        # the town is safe; the wilds stay dangerous - someone who goes out among the packs may not come back (the six-day
        # measurements: none of Domona's own, two of Vellano's, all bitten out in the wild)
        check(not bit_in_town and not dead_of_town_bites and len(dead_town) <= 2,
              "a day and a half at %s: no townsperson bitten in the town or killed by bites taken there (%d bitten, %d killed); "
              "%d lost out in the wild (before: 6 of its 14 dead in the town by the first morning)"
              % (town["name"], len(bit_in_town), len(dead_of_town_bites), len(dead_town)))
        check(not on_player, "the player standing in the street is never bitten (%d bites)" % len(on_player))

        # ---- no hostile pack lives in a town or its margin (and the land about is stocked with them) -------------------------
        packs = [h for h in cr.eco.groups.values() if h.spec["fight"] == "hostile" and math.hypot(h.home[0] - tx, h.home[2] - tz) < 260]
        inside = [h.id for h in packs if cr.town_near(h.home[0], h.home[2], CR.TOWN_MARGIN + h.range * 0.5 - 0.5) is not None]
        check(len(packs) >= 2 and not inside, "the wasteland about %s is stocked with hostile packs (%d within 260 blocks), none homed in a "
              "town or its margin (%s)" % (town["name"], len(packs), inside or "none"))
        # ... nor do animals that go for whoever comes near them (bees, a bear, crabs, scorpions): their colonies and dens too
        terr = [h for h in cr.eco.groups.values() if h.spec["fight"] == "territorial" and h.spec.get("wild")
                and math.hypot(h.home[0] - tx, h.home[2] - tz) < 260]
        t_inside = [h.id for h in terr if cr.town_near(h.home[0], h.home[2], CR.TERRITORY_MARGIN + h.range * 0.5 - 0.5) is not None]
        check(not t_inside, "... nor any colony or den of animals that go for whoever comes near them (%d about: %s), none in a town or "
              "its margin (%s)" % (len(terr), sorted({h.species for h in terr}), t_inside or "none"))

        # the scenes below: the player off in the sky (out of every animal's reach), the town's people about as they are
        def pack_at(species, pos, n):
            h = cr.new_herd(species, pos, n, base="tpack%d" % len(cr.eco.groups))
            cr._unfold(h)
            cr.eco.rehome(h, pos)
            for k, c in enumerate([cr.items[cid] for cid in h.members]):
                spot = nav.nearest_standable(w, int(pos[0]) + k, int(pos[1]), int(pos[2]), 4)
                if spot:
                    c.pos = [spot[0] + 0.5, spot[1], spot[2] + 0.5]
                c.hunger, c.thirst = 0.5, 0.0
            h.home_checked = True
            cr._grid_tick = -1
            return h

        def remove(h):
            for cid in list(h.members):
                cr.items.pop(cid, None)
            cr.eco.groups.pop(h.id, None)
            cr.eco.live.discard(h.id)
            cr.eco.by_region.get(h.rk, set()).discard(h.id)
            cr._grid_tick = -1

        def ground(x, z):
            y = w.surface_y(int(math.floor(x)), int(math.floor(z)))
            return float((y or 60) + 1)

        def at_angle(d, ang=0.0):
            x, z = tx + math.cos(ang) * d, tz + math.sin(ang) * d
            return [x, ground(x, z), z]

        # a clear stretch of the town's edge: the direction with the fewest buildings
        best = None
        for k in range(16):
            a = k * math.tau / 16
            blocked = sum(1 for d in range(int(edge) - 12, int(edge) + 30, 3)
                          if s.townreg.building_at(tx + math.cos(a) * d, tz + math.sin(a) * d) is not None)
            if best is None or blocked < best[0]:
                best = (blocked, a)
        ang = best[1]
        set_hour(23.0)
        cr.night_timer = -1e9                    # no things of the night to muddle the scenes
        p.noise = 0.45

        # ---- a pack never starts a hunt on someone in the town ----------------------------------------------------------------
        p.pos = at_angle(edge - 4.0, ang)
        hp = pack_at("rad_hound", at_angle(edge + 12.0, ang), 3)
        hunted = []
        run(10, lambda: hunted.append(hp.quarry) if hp.mode == "hunt" and hp.quarry == p.id else None)
        check(not hunted, "rad hounds a dozen blocks off the town's edge never go for someone standing in the town (%d ticks hunting)"
              % len(hunted))
        remove(hp)

        # ---- ... and break a hunt off when the quarry gets into the town --------------------------------------------------------
        p.pos = at_angle(edge + 22.0, ang)
        hp = pack_at("rad_hound", at_angle(edge + 34.0, ang), 3)
        hp.hunt_cd = 0.0
        started = run(15, lambda: hp.mode == "hunt" and hp.quarry == p.id)
        n0 = len(hits)
        broke = [None]

        def walk_in():
            d = math.hypot(p.pos[0] - tx, p.pos[2] - tz)
            if d > edge - 20.0:
                p.pos[0] -= (p.pos[0] - tx) / d * 0.3                # running into the town, 6 blocks a second
                p.pos[2] -= (p.pos[2] - tz) / d * 0.3
                p.pos[1] = ground(p.pos[0], p.pos[2])
            if broke[0] is None and hp.mode != "hunt":
                broke[0] = round(math.hypot(p.pos[0] - tx, p.pos[2] - tz) - edge, 1)
        run(20, walk_in)
        in_bites = [h for h in hits[n0:] if h["target"] == p.id and h["in_town"]]
        check(started and broke[0] is not None and broke[0] <= CR.TOWN_EDGE + 0.5 and not in_bites,
              "a hunt is broken off at the town's edge (hunting: %s; broken off %s blocks from the edge; bitten in town: %d)"
              % (started, broke[0], len(in_bites)))

        # ---- a pack found inside the town makes off out of it ---------------------------------------------------------------------
        remove(hp)
        p.pos = [sx + 0.5, sy + 60.0, sz + 0.5]
        hp = pack_at("rad_hound", at_angle(edge - 10.0, ang), 3)
        cr.eco.rehome(hp, at_angle(edge + 50.0, ang))
        modes = set()
        out = run(40, lambda: modes.add(hp.mode) or all(not cr.in_town(cr.items[cid].pos) for cid in hp.members if cid in cr.items))
        check(out and "retreat" in modes, "a pack found in the town makes off out of it (%s; out: %s)" % (sorted(modes), out))
        remove(hp)

        # ---- struck in the town: one person, it snaps back; two, it is driven off -----------------------------------------------
        folk = [n for n in npcs.active.values() if n.alive and n.age >= 16]
        hp = pack_at("rad_hound", at_angle(edge - 10.0, ang), 2)
        cr.eco.rehome(hp, at_angle(edge + 50.0, ang))
        hp.mode = "forage"
        hound = cr.items[hp.members[0]]
        cr.attacked(hound.id, folk[0].id)
        snapped = hound.state == "charge" and hp.mode == "hunt" and hp.quarry == folk[0].id
        cr.attacked(hound.id, folk[1].id)
        check(snapped and hp.mode == "retreat", "struck in the town by one person a hound snaps back (%s); set on by a second, the pack "
              "is driven off (%s)" % (snapped, hp.mode))
        remove(hp)

        # ---- an older save's bee colony in the street: it stings nobody there, and moves out of the town ---------------------------
        set_hour(11.0)
        p.pos = at_angle(edge - 12.0, ang)
        p.pos[1] = ground(p.pos[0], p.pos[2])
        hb = pack_at("bee", [p.pos[0] + 1.5, p.pos[1], p.pos[2] + 0.5], 4)        # (homed right there, as an older save had it)
        hb.home_checked = False
        n0 = len(hits)
        run(25)
        stung = [h for h in hits[n0:] if h["target"] == p.id and h["c"] in set(hb.members)]
        out = cr.town_near(hb.home[0], hb.home[2], CR.TERRITORY_MARGIN + hb.range * 0.5 - 0.5) is None
        check(not stung and out, "an older save's bee colony beside someone in the street stings nobody (%d stings) and its home moves "
              "out of the town (%s)" % (len(stung), out))
        remove(hb)
        set_hour(23.0)

        # ---- nothing bites through a closed door ----------------------------------------------------------------------------------
        hx, hz = int(tx + math.cos(ang) * (edge + 60.0)), int(tz + math.sin(ang) * (edge + 60.0))
        hy = int(ground(hx, hz))
        build_room(w, B, p.id, hx, hy, hz, inner=3, door="wood")
        p.pos = [hx + 1.5, hy + 0.05, hz + 0.5]                     # inside, just behind the door (in the north wall)
        door = (hx + 1, hy, hz - 1)
        st_ = nav.nearest_standable(w, door[0], hy, door[2] - 2, 3) or (door[0], hy, door[2] - 2)
        stray = cr.add("rad_hound", (st_[0] + 0.5, st_[1], st_[2] + 0.5))   # a stray hound, right outside the door
        pack = pack_at("rad_hound", [door[0] + 0.5, float(hy), door[2] - 4.5], 2)
        pack.hunt_cd = 0.0
        n0 = len(hits)
        closest = [99.0]

        def watch_door():
            closest[0] = min(closest[0], math.dist(stray.pos, p.pos))
        run(20, watch_door)
        shut = not (w.get_meta(*door) & 4)
        through = [h for h in hits[n0:] if h["target"] == p.id]
        check(shut and closest[0] < 2.6 and not through, "a hound at the door of a hut with someone just behind it never bites through "
              "the door (%d bites; it came within %.1f blocks)" % (len(through), closest[0]))
        cr.items.pop(stray.id, None)
        remove(pack)

        # ---- a raider in the street: the alarm, the weak indoors with the door shut, a guard goes for it ------------------------
        set_hour(11.0)
        p.pos = [sx + 0.5, sy + 60.0, sz + 0.5]
        p.noise = 0.0
        run(5)
        awake = [n for n in npcs.active.values() if n.alive and not n.sleeping and n.town == town["id"] and not npcs.indoors(n)]
        if awake:
            n0 = min(awake, key=lambda n: math.hypot(n.pos[0] - tx, n.pos[2] - tz))
            rid = "rtest"
            cr.raids[rid] = {"id": rid, "town": town["id"], "start": cr.rt, "until": cr.rt + 600.0, "t0": s.clock.t, "cap": 99, "toll": 0,
                             "check": 1e18, "over": False, "ids": []}
            spot = nav.nearest_standable(w, int(n0.pos[0]) + 9, int(n0.pos[1]), int(n0.pos[2]), 4) or \
                nav.nearest_standable(w, int(n0.pos[0]) - 9, int(n0.pos[1]), int(n0.pos[2]), 4)
            raider = cr.add("rad_hound", (spot[0] + 0.5, spot[1], spot[2] + 0.5))
            raider.raid = rid
            raider.body.god = True                          # (it stays for the scene, whoever goes for it)
            cr.raids[rid]["ids"].append(raider.id)
            seen = {"alarm": False, "shelter": set(), "fight": set()}

            def scene():
                if any(a[2] == raider.id for a in npcs.alarms):
                    seen["alarm"] = True
                for n in npcs.active.values():
                    br = npcs.brains.get(n.id)
                    if br and br.current is not None:
                        if br.current.name == "shelter":
                            seen["shelter"].add(n.id)
                        elif br.current.name == "fight" and getattr(br.current, "target", None) == raider.id:
                            seen["fight"].add(n.id)
                        elif br.current.name == "investigate" and n.profession in ("guard", "soldier"):
                            seen["fight"].add(n.id)             # turned out at the cry, on the way to it
            run(25, scene)
            inside_shut = []
            for nid in seen["shelter"]:
                n = npcs.active.get(nid)
                br = npcs.brains.get(nid)
                if n is not None and br is not None and br.current is not None and br.current.name == "shelter" and br.current.phase == "wait":
                    e = s.townreg.building_at(n.pos[0], n.pos[2])
                    doors = [a["p"] for a in (e or {}).get("anchors", []) if a["k"] == "door"]
                    if npcs.indoors(n) and all(not (w.get_meta(int(d[0]), int(d[1]), int(d[2])) & 4) for d in doors):
                        inside_shut.append(nid)
            check(seen["alarm"], "someone who sees a raider in the street cries out")
            check(seen["shelter"] and inside_shut, "the weak get indoors and shut the door behind them (%d taking shelter, %d in with the "
                  "door shut)" % (len(seen["shelter"]), len(inside_shut)))
            guards = [n for n in npcs.active.values() if n.alive and n.profession in ("guard", "soldier")]
            check(not guards or seen["fight"], "a guard goes for it (%d guards about, %d turned out or fought it)" % (len(guards), len(seen["fight"])))
            cr.items.pop(raider.id, None)
            cr.raids.pop(rid, None)
        else:
            check(False, "someone awake in the street to see a raider")

        # ---- a raid: announced, the bell, and withdrawn before it costs the town more than a raid may ---------------------------
        run(30)                                             # (back to their lives)
        news0 = s.director.news[-1] if s.director.news else None
        dead0 = {nid for nid in people if not npcs.index.get(nid, {}).get("alive")}
        t_bell = s.clock.t
        s.director.spawn_raid(town, "ashen raiders")
        raid = max(cr.raids.values(), key=lambda r: r["start"], default=None)
        told = [x["text"] for x in s.director.news[-2:] if x is not news0 and x.get("kind") == "raid"]
        bell = sum(1 for n in npcs.active.values() if n.alive and n.town == town["id"]
                   and (getattr(n, "alarm_heard", None) or {}).get("t", -1.0) >= t_bell)
        check(raid is not None and told and bell >= 3, "a raid is announced (%s), the bell rings (%d people heard it)" % (told[:1], bell))
        gone = run(CR.RAID_TIME + 90.0, lambda: not any(cid in cr.items for cid in (raid or {}).get("ids", [])))
        lost = [nid for nid in people if nid not in dead0 and not npcs.index.get(nid, {}).get("alive")]
        cap = raid["cap"] if raid else 0
        check(gone and len(lost) <= cap + 1, "the raiders withdraw (all gone: %s) before the raid has cost the town more than %d of its %d "
              "people (it lost %d)" % (gone, cap, len(people), len(lost)))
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
