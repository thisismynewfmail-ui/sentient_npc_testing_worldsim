"""Fast travel between visited towns, and the time the journey takes (generation-2 world, headless):

  * visiting: the start town is visited from the first moment, walking into a town marks it (a hidden town only once it
    is found), the set survives a save and reload, and a save from before fast travel starts with the start town and
    the town the player stands in;
  * refusals with clear words: a town not yet visited, the town you are in, seated, in mid-air, swimming, a dangerous
    animal close by, someone coming after you, bleeding, shut in with no way out, a journey you would not survive, a
    second journey while on the road;
  * arrival in a town's centre - standable, not inside a block, not in water or in a building, the chunks around it
    loaded, the browser moved ('correct') and its clock set at once ('hud') - and beside your bed when your respawn
    point is in that town;
  * the party comes along (beside you on arrival), one told to wait stays and lives through the hours where they stand,
    the person on your collar chain comes along on the chain, the dog follows;
  * TIME: the clock moves on by exactly the journey's length, and everything sees that time pass - the people left behind
    are released and caught up by the background simulation (a gap longer than one background job is caught up piece
    by piece), towns develop and their building projects advance, the markets trade, pay dividends at midnight and
    restock, the weather and the season move on, the wild animals fold away and every region's populations move on,
    an expedition far away walks on, crops and saplings grow, items on the ground age (and go), the player gets hungry,
    thirsty and tired - and eats from the pack - and so do the party;
  * a save on the road finishes the journey first;
  * the explorers' endpoint lists every party away from home - in the world and far away - and they move.

    python tests/test_fast_travel.py [seed]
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
        try:
            self.out.append(json.loads(t))
        except ValueError:
            pass


def load_around(w, x, z, r=3):
    cx, cz = int(x) >> 4, int(z) >> 4
    for dx in range(-r, r + 1):
        for dz in range(-r, r + 1):
            w.request(cx + dx, cz + dz)
    for dx in range(-r, r + 1):
        for dz in range(-r, r + 1):
            w.wait_chunk(cx + dx, cz + dz, 30)


def ticks(s, n, nap=0.0):
    for k in range(n):
        s._tick(0.05)
        if nap and k % 10 == 9:
            time.sleep(nap)


def journey(s, conn, tid, limit=8000):
    """Ask for the journey and run the ticks until it is over; returns the number of ticks it took (-1: refused)."""
    clear_danger(s)
    s._handle(conn, {"t": "travel", "to": tid})
    if not s.travel.busy():
        print("     (refused: %s)" % s.travel.plan(tid).get("reason"))
        return -1
    n = 0
    while s.travel.busy() and n < limit:
        s._tick(0.05)
        n += 1
        if n % 4 == 0:
            time.sleep(0.004)
    return n


def standing_ok(s, pos):
    """Is this a fair place to stand: room to stand, not inside a block, solid ground that is not water, leaves or
    furniture, the chunks around loaded."""
    from sentient.ai import nav
    from sentient.world import blocks as B
    w = s.world
    x, y, z = int(math.floor(pos[0])), int(math.floor(pos[1] + 0.1)), int(math.floor(pos[2]))     # (a path block's top is at 15/16)
    ok = nav.node_ok(w, x, y, z)
    feet, below = w.get(x, y, z), w.get(x, y - 1, z)
    loaded = all(w.get_chunk((x >> 4) + dx, (z >> 4) + dz) is not None for dx in (-1, 0, 1) for dz in (-1, 0, 1))
    good = (ok is not None and ok[1] >= nav.STAND_H and abs(ok[0] - pos[1]) < 0.3 and not nav.embedded(w, pos) and loaded
            and feet is not None and not (feet and B.IS_LIQUID[feet]) and below is not None and below != 0
            and not B.IS_LIQUID[below] and not B.IS_LEAVES[below] and B.FURNITURE[below] is None)
    return good, "node %s, feet %s, below %s, embedded %s, loaded %s" % (ok, B.block_name(feet or 0), B.block_name(below or 0),
                                                                       bool(nav.embedded(w, pos)), loaded)


def after(ws, i0, t, phase=None):
    return [m for m in ws.out[i0:] if m.get("t") == t and (phase is None or m.get("phase") == phase)]


def clear_danger(s, r=40.0):
    """Take away whatever could attack near the player (a night's skeletons, a hunting wolf)."""
    cm = s.creatures
    for cid, c in list(cm.items.items()):
        if c.alive and c.hostile and math.dist(c.pos, s.player.pos) < r:
            cm.items.pop(cid, None)
    cm._grid_tick = -1


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 777
    from sentient.app import App
    from sentient.ai import nav
    from sentient.ai import actions as A
    from sentient.world import blocks as B
    from sentient.persist import writer
    from sentient.life.npc import YEAR
    from sentient.sim import travel as T
    from sentient.sim.clock import DAY_SECONDS
    GAME_H = DAY_SECONDS / 24.0
    data = tempfile.mkdtemp(prefix="fasttravel_")
    t_start = time.time()
    app = None
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Roads", "seed": seed, "size": 2048})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        check(not app.job.get("error"), "a generation-2 world is made (%s)" % app.job.get("error"))
        s = app.session
        s.stop()
        ws = FakeWS()
        conn = app.connect(ws)
        s._handle(conn, {"t": "join"})
        p = s.player
        load_around(s.world, p.pos[0], p.pos[2], 3)
        for g in s.explorers.guilds.values():
            g["next_t"] = 1e18                       # no expedition sets off by itself (they are sent out below)
        # the clock to day 8, 07:00, the last day of spring: the long journey later sets off that evening and crosses midnight
        # and the turn of spring into summer
        s.clock.t = ((8 + 7.0 / 24.0) - 0.25) * DAY_SECONDS
        ticks(s, 60, 0.002)
        home = s.town_by_id[s.meta["start_town"]]
        known = [t for t in s.towns if s.town_known(t) and t is not home and not t["destroyed"]]
        known.sort(key=lambda t: math.hypot(t["x"] - home["x"], t["z"] - home["z"]))
        near, far = known[0], known[-1]
        print("towns: home %s, near %s (%.0f), far %s (%.0f)" % (home["name"], near["name"], math.hypot(near["x"] - home["x"], near["z"] - home["z"]),
                                                                far["name"], math.hypot(far["x"] - home["x"], far["z"] - home["z"])))
        start_pos = list(p.pos)

        # ------------------------------------------------------------------ 1. visiting
        check(s.travel.visited() == {home["id"]}, "the start town is visited from the first moment (%s)" % sorted(s.travel.visited()))
        i0 = len(ws.out)
        p.pos = [near["x"] + 0.5, p.pos[1], near["z"] + 0.5]
        ticks(s, 30)
        check(near["id"] in s.travel.visited(), "walking into %s marks it visited" % near["name"])
        check(any("on your map" in (m.get("text") or "") for m in after(ws, i0, "notify")), "... and says it can be travelled back to")
        hidden = [t for t in s.towns if t.get("hidden") and not s.town_known(t)]
        if hidden:
            ht = hidden[0]
            s.travel.mark_visited(ht)
            check(ht["id"] not in s.travel.visited(), "a hidden town does not count before it is found (%s)" % ht["name"])
            st_h = s.townreg.state[ht["id"]]
            st_h["discovered"] = {"by": "test", "day": 0, "year": 2020}
            check(s.travel.mark_visited(ht, quiet=True) and ht["id"] in s.travel.visited(), "... and does once it is found")
            p.visited.remove(ht["id"])
            st_h.pop("discovered", None)
        p.pos = list(start_pos)
        p.on_ground = True
        ticks(s, 60, 0.002)

        # ------------------------------------------------------------------ 2. refusals
        far_unvisited = known[len(known) // 2]
        pl = s.travel.plan(far_unvisited["id"])
        check(not pl["ok"] and "haven't been" in (pl["reason"] or ""), "a town not yet visited is refused: %r" % pl["reason"])
        pl = s.travel.plan(home["id"])
        check(not pl["ok"] and "already in" in (pl["reason"] or ""), "the town you are in is refused: %r" % pl["reason"])
        code, pl, _ = s.http_get("travel/plan", {"to": near["id"]})
        check(code == 200 and pl["ok"] and pl["dur"] > 0 and pl["arrive"] and pl["label"],
              "GET /api/travel/plan: %s, %s by road, arrive %s, %s (%s)" % (pl["label"], pl["dist"], pl["arrive"], pl["arrival"], pl["reason"]))
        p.sitting = {"pos": list(p.pos)}
        check("Get up" in (s.travel.plan(near["id"])["reason"] or ""), "not while seated")
        p.sitting = None
        p.pos[1] += 12.0
        p.on_ground = False
        check("solid ground" in (s.travel.plan(near["id"])["reason"] or ""), "not in mid-air")
        p.pos = list(start_pos)
        p.on_ground = True
        w = s.world
        fx, fy, fz = int(math.floor(p.pos[0])), int(math.floor(p.pos[1] + 0.05)), int(math.floor(p.pos[2]))
        keep = [(fx, fy, fz, w.get(fx, fy, fz), w.get_meta(fx, fy, fz)), (fx, fy + 1, fz, w.get(fx, fy + 1, fz), w.get_meta(fx, fy + 1, fz))]
        w.set(fx, fy, fz, B.bid("water"), 0, ("test", None))
        w.set(fx, fy + 1, fz, B.bid("water"), 0, ("test", None))
        check("swimming" in (s.travel.plan(near["id"])["reason"] or ""), "not while swimming")
        for x, y, z, b_, m_ in keep:
            w.set(x, y, z, b_ or 0, m_ or 0, ("test", None))
        clear_danger(s)
        check(s.travel.plan(near["id"])["ok"], "(nothing dangerous about to begin with)")
        s.creatures.add("skeleton", [p.pos[0] + 4, p.pos[1], p.pos[2]])
        s.creatures._grid_tick = -1
        r = s.travel.plan(near["id"])["reason"] or ""
        check("so close" in r, "not with a dangerous animal close by: %r" % r)
        clear_danger(s)
        npc = next((n for nid, n in s.npcs.active.items() if nid not in p.party and n.alive and n.age >= 18), None)
        if npc is not None:
            br = s.npcs.brains[npc.id]
            npc.pos = [p.pos[0] + 6, p.pos[1], p.pos[2]]
            br.switch(A.Pursue(intent={"kind": "pursue", "target": p.id, "data": {"crime": "theft"}, "w": 1.0, "exp": 1e18}), s.npcs)
            r = s.travel.plan(near["id"])["reason"] or ""
            check("after you" in r, "not with someone coming after you: %r" % r)
            br.finish(s.npcs, interrupted=True)
        p.body.parts["l_shin"]["bleed"] = 2.0
        check("bleeding" in (s.travel.plan(near["id"])["reason"] or ""), "not while bleeding")
        p.body.parts["l_shin"]["bleed"] = 0.0
        box = []
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                for dy in (0, 1, 2):
                    if (dx, dz) == (0, 0) and dy < 2:
                        continue
                    x, y, z = fx + dx, fy + dy, fz + dz
                    box.append((x, y, z, w.get(x, y, z), w.get_meta(x, y, z)))
                    w.set(x, y, z, B.bid("stone"), 0, ("test", None))
        r = s.travel.plan(near["id"])["reason"] or ""
        check("shut in" in r, "not while shut in (held) with no way out: %r" % r)
        for x, y, z, b_, m_ in reversed(box):
            w.set(x, y, z, b_ or 0, m_ or 0, ("test", None))
        r = s.travel.refusal(near, {}, s.townreg.town_at(p.pos[0], p.pos[2]), {"alive": False, "dehyd": 1.0})
        check("survive" in (r or ""), "not a journey you would not survive: %r" % r)
        # riding: a horse of your own that follows you, and nobody on foot beside you
        walk = s.travel.plan(near["id"])
        for nid in p.party:
            if nid in s.npcs.active:
                s.npcs.active[nid].d["party_wait"] = True
        horse = s.creatures.add("horse", [p.pos[0] + 2, p.pos[1], p.pos[2]], owner=p.id)
        horse.stay = False
        ride = s.travel.plan(near["id"])
        check(walk["pace"] == "walking" and ride["pace"] == "riding" and ride["dur"] < walk["dur"] * 0.8 and ride["mount"],
              "riding a horse of your own: %s instead of %s on foot" % (ride["label"], walk["label"]))
        # on foot the journey goes at your own sustained pace (about seven tenths of the 4.3 blocks a second you walk in
        # the world), never at an expedition's laden, scouting pace: 1400 blocks of open grassland set off at 06:00 are
        # walked by late afternoon the same day (at the expeditions' pace that was 32 hours and a night out)
        from sentient.sim import explorers as X_
        day6 = ((20 + 6.0 / 24.0) - 0.25) * DAY_SECONDS
        own, exp_ = T.schedule(day6, 1400.0 / T.WALK), T.schedule(day6, 1400.0 / X_.WALK)
        check(0.6 * 4.3 <= T.WALK <= 4.3 and T.WALK > X_.WALK * 1.5 and own["nights"] == 0 and own["dur"] < 12 * GAME_H
              and exp_["nights"] >= 1,
              "a journey on foot goes at your own pace (%.1f blocks a second): 1400 blocks from 06:00 take %s, the same day "
              "(an expedition's pace: %s)" % (T.WALK, T.fmt_duration(own["dur"]), T.fmt_duration(exp_["dur"])))
        s.creatures.items.pop(horse.id, None)
        s.creatures._grid_tick = -1
        for nid in p.party:
            if nid in s.npcs.active:
                s.npcs.active[nid].d["party_wait"] = False
        check(s.travel.plan(near["id"])["ok"], "and with all that cleared, the journey can be made")

        # ------------------------------------------------------------------ 3. to the near town: its centre; party, chain, pet
        party = [nid for nid in p.party if nid in s.npcs.active]
        waiter = s.npcs.active[party[-1]] if len(party) >= 3 else None
        if waiter is not None:
            waiter.d["party_wait"] = True
            waiter.body.hunger, waiter.body.thirst = 0.2, 0.2
            wait_pos = list(waiter.pos)
        captive = next((n for nid, n in s.npcs.active.items() if nid not in p.party and n.alive and n.age >= 18 and not n.d.get("collar")), None)
        if captive is not None:
            captive.pos = [p.pos[0] + 1.5, p.pos[1], p.pos[2]]
            s.npcs.collar_on(captive, conn)
        left_behind = [nid for nid in s.npcs.active if nid not in p.party and (captive is None or nid != captive.id)]
        pets = [c_ for c_ in s.creatures.items.values() if c_.owner == p.id]
        for c_ in pets:
            c_.pos = [p.pos[0] + 1.0, p.pos[1], p.pos[2] + 1.0]
        plan = s.travel.plan(near["id"])
        c0 = s.clock.t
        i0 = len(ws.out)
        n = journey(s, conn, near["id"])
        dt = s.clock.t - c0
        check(not s.travel.busy() and 0 < n < 8000 and s.travel.last, "the journey to %s is made (%d ticks)" % (near["name"], n))
        if not s.travel.last:
            raise RuntimeError("no journey was made")
        check(abs(dt - plan["dur"]) < 0.01, "the clock moved on by exactly the journey: %.3f s for %.3f planned (%s)" % (dt, plan["dur"], plan["label"]))
        ok, why = standing_ok(s, p.pos)
        e = s.townreg.building_at(p.pos[0], p.pos[2])
        check(ok and (e is None or e.get("kind") in T.OPEN_KINDS), "arrived in the centre on a fair place to stand (%s; %s)" % (s.travel.last.get("where"), why))
        check(not s.travel.shut_in(), "... out in the open, a place you can walk away from (not a pit, a roof or a closed yard)")
        tg = s.travel.centre(near)
        check(math.hypot(p.pos[0] - tg["x"], p.pos[2] - tg["z"]) < 22, "... close to it (%.1f blocks from %s)" % (
            math.hypot(p.pos[0] - tg["x"], p.pos[2] - tg["z"]), tg["label"]))
        seats = []
        for t_ in s.towns:
            civ = s.hist.civ(t_.get("civ"))
            if (t_.get("capital") or (civ and civ.get("capital") == t_["id"])) and not t_["destroyed"]:
                if any(e_["kind"] in T.SEAT_KINDS and (e_.get("outside") or e_.get("door")) and e_.get("status") == "built"
                       for e_ in s.townreg.buildings.get(t_["id"], [])):
                    seats.append(t_)
        if seats:
            c_ = s.travel.centre(seats[0])
            check(c_["kind"] == "seat", "in a capital the journey ends before the seat of the realm (%s: %s)" % (seats[0]["name"], c_["label"]))
        else:
            print("     (no capital with a palace or longhall in this world to check)")
        cor = after(ws, i0, "correct")
        hud = after(ws, i0, "hud")
        arr = after(ws, i0, "travel", "arrive")
        check(bool(cor) and math.dist(cor[-1]["pos"], p.pos) < 0.01, "the browser is moved to the new place ('correct')")
        check(bool(arr) and bool(hud) and ws.out.index(hud[-1]) > ws.out.index(arr[0]) - 2 and abs(hud[-1]["clock"]["t"] - s.clock.t) < 0.5,
              "its clock, sky and season are set at once on arrival ('hud' at %s)" % (hud[-1]["clock"]["label"] if hud else None))
        check(bool(after(ws, i0, "travel", "depart")) and len(after(ws, i0, "travel", "road")) >= 1, "the browser saw the journey begin and go on")
        come = [nid for nid in party if waiter is None or nid != waiter.id]
        d_party = [round(math.dist(s.npcs.active[nid].pos, p.pos), 1) if nid in s.npcs.active else None for nid in come]
        check(all(d_ is not None and d_ < 4.5 for d_ in d_party), "the party came along, beside you on arrival (%s m)" % d_party)
        if waiter is not None:
            check(waiter.id in s.npcs.active and math.dist(waiter.pos, wait_pos) < 1.0, "the one told to wait stayed where they were")
            check(waiter.body.hunger > 0.2 or waiter.body.thirst > 0.2 or waiter.body.energy < 0.99,
                  "... and lived through the hours there (hunger %.2f thirst %.2f)" % (waiter.body.hunger, waiter.body.thirst))
            waiter.d["party_wait"] = False
        if captive is not None:
            check(p.leash == captive.id and captive.id in s.npcs.active and math.dist(captive.pos, p.pos) < 5.5 and captive.d.get("collar"),
                  "the person on your collar chain came along on the chain (%.1f m)" % math.dist(captive.pos, p.pos))
            check(any("dragged me on the chain" in (m_.get("text") or "") for m_ in captive.mind.mem.items[-8:]), "... and remembers being dragged along")
        check(all(math.dist(c_.pos, p.pos) < 4.5 for c_ in pets), "the dog followed (%s)" % [round(math.dist(c_.pos, p.pos), 1) for c_ in pets])
        check(not any(nid in s.npcs.active for nid in left_behind), "everyone left behind went back to their life in the background (%d)" % len(left_behind))
        i0 = len(ws.out)
        s._handle(conn, {"t": "travel", "to": home["id"]})
        check(s.travel.busy(), "a second journey can be asked for once there")
        s._handle(conn, {"t": "travel", "to": home["id"]})
        check(any("already on the road" in (m_.get("reason") or "") for m_ in after(ws, i0, "travel", "refused")), "... but not while on the road")
        s._handle(conn, {"t": "input", "p": [0.0, 90.0, 0.0], "yaw": 0})
        check(math.dist(p.pos, [0.0, 90.0, 0.0]) > 50, "nothing the browser says moves you while on the road")
        while s.travel.busy():
            s._tick(0.05)
            time.sleep(0.003)

        # ------------------------------------------------------------------ 4. home again, to your bed
        if captive is not None:
            s.npcs.collar_off(captive, conn)
        ticks(s, 40, 0.002)
        bed = None
        for e in s.townreg.buildings.get(home["id"], []):
            for a in e.get("anchors", []):
                if a["k"] == "bed" and e.get("kind") in ("house", "farmhouse", "manor", "shack"):
                    bed = a
                    break
            if bed:
                break
        if bed is not None:
            x, y, z = bed["p"]
            p.spawn = [x + 0.5, y + 0.6, z + 0.5]
            ticks(s, 2)
            # back to the near town first (the journey home is the one to test)
            journey(s, conn, near["id"])
            plan = s.travel.plan(home["id"])
            check(plan["arrival_kind"] == "bed" and "bed" in plan["arrival"], "with your bed in %s, the journey ends there: %r" % (home["name"], plan["arrival"]))
            journey(s, conn, home["id"])
            ok, why = standing_ok(s, p.pos)
            bx, bz = bed["p"][0] + 0.5, bed["p"][2] + 0.5
            ft = bed.get("ft") or bed["p"]
            dmin = min(math.hypot(p.pos[0] - bx, p.pos[2] - bz), math.hypot(p.pos[0] - ft[0] - 0.5, p.pos[2] - ft[2] - 0.5))
            on_bed = B.SHAPE[w.get(int(math.floor(p.pos[0])), int(math.floor(p.pos[1] + 0.1)), int(math.floor(p.pos[2]))) or 0] == "bed"
            check(ok and dmin < 1.6 and not on_bed and s.travel.last["kind"] == "bed",
                  "arrived standing beside your bed (%.2f blocks from it; %s)" % (dmin, why))
        else:
            check(False, "a bed in the start town to sleep in")

        # ------------------------------------------------------------------ 5. the long journey: everything sees the time pass
        # (it sets off on the evening of day 8, the last day of spring: however quick the road - a journey is never slower
        # than your own pace on foot - it crosses midnight, a night's camp and the turn of the season)
        t_eve = ((8 + 20.5 / 24.0) - 0.25) * DAY_SECONDS
        check(s.clock.t <= t_eve, "the long journey can set off on the evening of the last day of spring (it is %s)" % s.clock.label())
        s.clock.t = max(s.clock.t, t_eve)
        ticks(s, 40, 0.002)
        X = s.explorers
        econ = s.economy
        reg = s.townreg
        cm = s.creatures
        p.visited.append(far["id"]) if far["id"] not in p.visited else None
        # someone left behind
        stay = next((n for nid, n in s.npcs.active.items() if nid not in p.party and n.alive), None)
        stay_id = stay.id if stay else None
        stay_age = stay.age if stay else None
        # a town with builders, and a project in hand
        def builders(tid):
            return sum(1 for nid in s.npcs.by_town.get(tid, []) if (s.npcs.index.get(nid) or {}).get("prof") in ("builder", "mason", "carpenter", "laborer")
                       and s.npcs.index[nid].get("alive"))
        bt = max((t for t in s.towns if not t["destroyed"] and t is not far and math.hypot(t["x"] - far["x"], t["z"] - far["z"]) > 300),
                 key=lambda t: builders(t["id"]))
        bst = reg.state[bt["id"]]
        if not bst["projects"]:
            bst["dev"] = 10000.0
            reg._maybe_start_project(bt, bst)
        proj = bst["projects"][0] if bst["projects"] else None
        prog0 = proj["progress"] if proj else None
        dev0 = {t["id"]: reg.state[t["id"]]["dev"] for t in s.towns if t["id"] in reg.state}
        busy0 = {t["id"] for t in s.towns if reg.state.get(t["id"], {}).get("projects")}
        # the markets
        tick0 = econ.companies[0]["t"]
        p.stocks = {tick0: 200}
        wallet0 = p.wallet
        hist0 = len(econ.companies[0]["hist"])
        price_hist0 = list(econ.companies[0]["hist"][-3:])
        shop = next((e for e in reg.buildings.get(home["id"], []) if e.get("store") and e.get("status") == "built"), None)
        st_shop = econ.store(shop["key"]) if shop else None
        if st_shop is not None:
            st_shop["inv"] = []
            st_shop["restock_t"] = 0.0
        # the weather
        ages0 = sum(m_.age for m_ in s.weather.masses)
        snow0, wet0 = list(s.weather.snow), list(s.weather.wet)
        season0 = s.clock.season
        day0 = s.clock.day
        # the wild
        live0 = [gid for gid in cm.eco.live if cm.eco.groups.get(gid) is not None and cm.eco.groups[gid].dormant is None]
        # an expedition far away
        ft_ = max((t for t in s.towns if t["id"] in X.guilds and not t["destroyed"]), key=lambda t: math.hypot(t["x"] - p.pos[0], t["z"] - p.pos[2]))
        ex = X.launch(ft_["id"])
        ex_info = None
        if ex is not None:
            X.plan_supplies(ex)
            X.gather_supplies(ex)
            X.force_state(ex, "travelling")
            ex_info = (list(ex["pos"]), ex.get("walked", 0.0), ex["t_last"])
        # crops and a sapling where you stand, items on the ground
        crop = sap = None

        def open_above(x, y, z, r, hgt):
            return all(w.get(x + dx, y + dy, z + dz) == 0 for dx in range(-r, r + 1) for dz in range(-r, r + 1) for dy in range(0, hgt))

        x0, z0 = int(math.floor(p.pos[0])), int(math.floor(p.pos[2]))
        for rr in range(2, 24):
            for ox in range(-rr, rr + 1):
                for oz in range(-rr, rr + 1):
                    if max(abs(ox), abs(oz)) != rr or (crop and sap):
                        continue
                    x, z = x0 + ox, z0 + oz
                    for y in range(int(p.pos[1]) + 4, int(p.pos[1]) - 5, -1):
                        g_ = w.get(x, y - 1, z)
                        if w.get(x, y, z) == 0 and g_ and B.SOLID[g_] and B.SHAPE[g_] == "cube" and B.FURNITURE[g_] is None:
                            if crop is None and open_above(x, y, z, 0, 2):
                                crop = (x, y, z)
                                w.set(x, y, z, B.bid("crop_wheat"), 0, ("test", None))
                                s.interact.growth["%d,%d,%d" % crop] = {"kind": "crop", "t": s.clock.t, "wet": False}
                            elif sap is None and crop and abs(x - crop[0]) + abs(z - crop[2]) > 3 and open_above(x, y, z, 2, 16):
                                sap = (x, y, z)
                                w.set(x, y, z, B.bid("sapling"), 0, ("test", None))
                                s.interact.growth["%d,%d,%d" % sap] = {"kind": "sapling", "t": s.clock.t, "tree": "oak", "need": 4.0}
                            break
        it_old = s.entities.drop({"k": "stick", "n": 1}, (p.pos[0] + 1, p.pos[1] + 0.5, p.pos[2]))
        it_old.age = 1000.0
        it_new = s.entities.drop({"k": "rock", "n": 1}, (p.pos[0] - 1, p.pos[1] + 0.5, p.pos[2]))
        # the player and a companion
        p.body.hunger, p.body.thirst, p.body.energy = 0.5, 0.3, 0.9
        meals0 = sum(sl["n"] for sl in p.inv.slots if sl and T._meal_ok(sl))
        mate = s.npcs.active.get(come[0]) if come else None
        mate_b0 = (mate.body.hunger, mate.body.thirst, mate.body.energy) if mate else None
        plan = s.travel.plan(far["id"])
        check(plan["ok"], "the long journey to %s can be made: %s, %s blocks, %d night(s) camping (%s)" % (
            far["name"], plan["label"], plan["dist"], plan["nights"], plan["reason"]))
        c0 = s.clock.t
        i0 = len(ws.out)
        n = journey(s, conn, far["id"])
        gdt = s.clock.t - c0
        check(abs(gdt - plan["dur"]) < 0.01 and abs(s.travel.last["t1"] - s.clock.t) < 1e-6,
              "the clock moved on by exactly the journey: %.2f game seconds (%s), arriving %s" % (gdt, T.fmt_duration(gdt), s.clock.label()))
        check(s.clock.day > day0 and s.clock.season != season0 and plan["nights"] >= 1,
              "... past midnight and into %s (from %s): the days and the season turned" % (s.clock.season, season0))
        hud = after(ws, i0, "hud")
        check(bool(hud) and hud[-1]["clock"]["season"] == s.clock.season and abs(hud[-1]["clock"]["t"] - s.clock.t) < 0.5,
              "the browser has the new season and hour at once (%s)" % (hud[-1]["clock"]["label"] if hud else None))
        ok, why = standing_ok(s, p.pos)
        check(ok and not s.travel.shut_in(), "arrived in %s on a fair place to stand, free to walk away (%s; %s)" % (far["name"], s.travel.last["where"], why))
        # the body
        meals1 = sum(sl["n"] for sl in p.inv.slots if sl and T._meal_ok(sl))
        check(s.travel.last["ate"] > 0 and meals1 < meals0, "hungry on the road, you ate from your pack (%d meals, %d left of %d)" % (
            s.travel.last["ate"], meals1, meals0))
        check(p.body.energy != 0.9 and (p.body.thirst != 0.3), "your body lived through the journey: hunger %.2f, thirst %.2f, energy %.2f" % (
            p.body.hunger, p.body.thirst, p.body.energy))
        if mate is not None:
            mb = (mate.body.hunger, mate.body.thirst, mate.body.energy)
            check(mb != mate_b0 and any("travelled with" in (m_.get("text") or "") for m_ in mate.mind.mem.items[-8:]),
                  "so did %s's: %s -> %s, and they remember the journey" % (mate.d.get("first"), [round(v, 2) for v in mate_b0], [round(v, 2) for v in mb]))
        # the weather
        ages1 = sum(m_.age for m_ in s.weather.masses)
        changed = sum(1 for a_, b_ in zip(snow0 + wet0, list(s.weather.snow) + list(s.weather.wet)) if abs(a_ - b_) > 1e-6)
        check(max(m_.age for m_ in s.weather.masses) >= gdt * 0.9 or ages1 > ages0 + gdt, "the weather lived through it: the air masses aged %.0f s" % (ages1 - ages0))
        check(changed > 0, "... and the ground under it changed (snow and wet in %d cells)" % changed)
        # the markets
        hist1 = len(econ.companies[0]["hist"])
        check(hist1 > hist0 or (hist0 >= 240 and econ.companies[0]["hist"][-3:] != price_hist0), "the stock market traded on (%d sessions)" % (
            min(T.MARKET_STEPS, int(gdt / 15))))
        check(p.wallet > wallet0, "dividends were paid for the midnight you passed (%.2f)" % (p.wallet - wallet0))
        if st_shop is not None:
            check(abs(st_shop["restock_t"] - s.clock.t) < 1.0 and len(st_shop["inv"]) > 0, "the shops restocked (%d goods at %s)" % (len(st_shop["inv"]), shop.get("name") or shop["key"]))
        # the towns
        grew = [tid for tid in dev0 if tid not in busy0 and reg.state[tid]["dev"] > dev0[tid] + 0.001 * gdt and not reg.state[tid]["projects"]]
        started = [tid for tid in dev0 if tid not in busy0 and reg.state[tid]["projects"]]
        check(len(grew) + len(started) >= len([t_ for t_ in dev0 if t_ not in busy0 and not s.town_by_id[t_]["destroyed"]]) * 0.8,
              "the towns developed over the journey (%d grew, %d started building)" % (len(grew), len(started)))
        # the wild
        folded = [gid for gid in live0 if gid in cm.eco.groups and cm.eco.groups[gid].dormant is not None and abs(cm.eco.groups[gid].t - c0) < 1.0]
        check(len(folded) == len([gid for gid in live0 if gid in cm.eco.groups]), "the wild animals about folded away as you left (%d of %d, stamped with the hour)" % (
            len(folded), len(live0)))
        check(cm.eco.regions and all(abs(r_.get("t", 0) - s.clock.t) < 1.0 for r_ in cm.eco.regions.values()),
              "every wild region's populations moved on to the hour of arrival (%d regions)" % len(cm.eco.regions))
        # the expedition far away
        if ex_info is not None and ex["id"] in X.exps:
            moved = math.dist(ex["pos"], ex_info[0])
            check(abs(ex["t_last"] - s.clock.t) < 1.0 and (moved > 20 or ex["state"] != "travelling"),
                  "an expedition far away walked on: %.0f blocks, now %s" % (moved, ex["state"]))
        elif ex_info is not None:
            check(True, "an expedition far away finished its trip while you travelled")
        # crops, sapling, items
        if crop:
            check((w.get_meta(*crop) & 7) > 0, "the crop grew while you were away (stage %d)" % (w.get_meta(*crop) & 7))
        if sap:
            check(w.get(*sap) in B.LOG.values(), "the sapling became a tree (%s)" % B.block_name(w.get(*sap) or 0))
        check(it_old.id not in s.entities.items and it_new.id in s.entities.items and abs(it_new.age - gdt) < 5.0,
              "items on the ground aged: an old stick is gone, a rock is %.0f s older" % it_new.age)
        # the people left behind, caught up by the background simulation; the builders kept building
        hometid = home["id"]
        deadline = time.time() + 90
        while time.time() < deadline:
            ticks(s, 40, 0.004)
            okh = reg.state[hometid].get("bg_t", 0) >= s.clock.t - 60 and hometid not in s.npcs.bg_futures
            okb = reg.state[bt["id"]].get("bg_t", 0) >= c0 + gdt - 60 and bt["id"] not in s.npcs.bg_futures
            if okh and okb:
                break
        sm = s.npcs.index.get(stay_id) if stay_id else None
        if sm is not None:
            check(stay_id not in s.npcs.active and sm["age"] > stay_age + gdt / YEAR * 0.5,
                  "someone left behind in %s was caught up by the background simulation (%.4f years older)" % (home["name"], sm["age"] - stay_age))
        if proj is not None:
            prog1 = proj["progress"] if proj in reg.state[bt["id"]]["projects"] else None
            check(prog1 is None or prog1 > prog0, "the builders of %s kept building while you travelled (%s -> %s blocks)" % (bt["name"], prog0, prog1))
        # a gap longer than one background job is caught up piece by piece, nothing lost
        tsp = next(t for t in s.towns if t["id"] in reg.state and s.npcs.by_town.get(t["id"]) and t["id"] not in s.npcs.bg_futures)
        reg.state[tsp["id"]]["bg_t"] = s.clock.t - 3 * s.npcs.BG_SPAN - 100
        b0 = reg.state[tsp["id"]]["bg_t"]
        sent = s.npcs.bg_dispatch(tsp)
        check(sent and abs(reg.state[tsp["id"]]["bg_t"] - (b0 + s.npcs.BG_SPAN)) < 1e-6,
              "a long gap: one background job covers %d s of it and the rest waits its turn (not lost)" % s.npcs.BG_SPAN)

        # ------------------------------------------------------------------ 6. explorers on the map
        c_ = s.clock                                 # (by daylight: at dusk they make camp)
        tgt = ((c_.day + 9.0 / 24.0) - 0.25) * DAY_SECONDS
        while tgt <= c_.t:
            tgt += DAY_SECONDS
        c_.t = tgt
        p.body.energy = max(p.body.energy, 0.9)      # (the night that just went by: slept through, rested for the road)
        ticks(s, 80, 0.003)
        near_ex = X.admin_launch(near_player=True, state="travelling", ahead=24.0)
        ticks(s, 30, 0.002)
        code, r1, _ = s.http_get("explorers/away", {})
        lst = r1["list"]
        check(code == 200 and len(lst) >= 1 and all(e_["leader"] and e_["size"] >= 1 and e_["state"] and e_["to"] and len(e_["pos"]) == 2 for e_ in lst),
              "GET /api/explorers/away lists the parties away from home: %s" % ["%s (%d) %s -> %s" % (e_["leader"], e_["size"], e_["state"], e_["to"]) for e_ in lst])
        ids = {e_["id"] for e_ in lst}
        check((near_ex is None or near_ex["id"] in ids) and (ex is None or ex["id"] not in X.exps or ex["id"] in ids),
              "... both the one in the world near you and the one far away")
        check(any(e_["active"] for e_ in lst) and any(not e_["active"] for e_ in lst) or len(lst) < 2, "... telling which is which")
        pos1 = {e_["id"]: e_["pos"] for e_ in lst}
        ticks(s, 400, 0.003)
        code, r2, _ = s.http_get("explorers/away", {})
        moved = [round(math.dist(pos1[e_["id"]], e_["pos"]), 1) for e_ in r2["list"] if e_["id"] in pos1]
        check(any(m_ > 3.0 for m_ in moved), "... and they move between two looks (%s blocks)" % moved)

        # ------------------------------------------------------------------ 6b. a capital: before the seat of the realm
        if seats:
            cap = seats[0]
            if cap["id"] not in p.visited:
                p.visited.append(cap["id"])
            n = journey(s, conn, cap["id"])
            ok, why = standing_ok(s, p.pos)
            e = s.townreg.building_at(p.pos[0], p.pos[2])
            tg = s.travel.centre(cap)
            check(n > 0 and ok and (e is None or e.get("kind") in T.OPEN_KINDS) and not s.travel.shut_in()
                  and math.hypot(p.pos[0] - tg["x"], p.pos[2] - tg["z"]) < 22,
                  "in %s you arrive %s: standing in the open (%s), %.1f blocks from its door, free to walk away" % (
                      cap["name"], s.travel.last["where"] if s.travel.last else None, why, math.hypot(p.pos[0] - tg["x"], p.pos[2] - tg["z"])))
            clear_danger(s)

        # ------------------------------------------------------------------ 7. a save on the road; reload; an older save
        near_t = near
        plan = s.travel.plan(near_t["id"])
        c0 = s.clock.t
        s._handle(conn, {"t": "travel", "to": near_t["id"]})
        s._tick(0.05)
        check(s.travel.busy(), "setting off for %s..." % near_t["name"])
        s.save()
        check(not s.travel.busy() and abs(s.clock.t - (c0 + plan["dur"])) < 0.01 and s.townreg.town_at(p.pos[0], p.pos[2]) is near_t,
              "... and saving on the road finishes the journey first: in %s, %.1f s later" % (near_t["name"], s.clock.t - c0))
        visited = sorted(s.travel.visited())
        where = list(p.pos)
        app.unload()
        writer.flush()
        app.load_world("Roads")
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s = app.session
        s.stop()
        p = s.player
        check(sorted(s.travel.visited()) == visited, "the visited towns survive a save and reload (%d)" % len(visited))
        check(math.dist(p.pos, where) < 0.01, "and so does where the journey ended")
        app.unload()
        writer.flush()
        path = os.path.join(data, "saves", "Roads", "player.json")
        with open(path, "r", encoding="utf-8") as f:
            pj = json.load(f)
        pj.pop("visited", None)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(pj, f)
        app.load_world("Roads")
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s = app.session
        s.stop()
        v = s.travel.visited()
        check(v == {home["id"], near_t["id"]}, "a save from before fast travel starts with the start town and the town you stand in (%s)" % sorted(v))
    finally:
        try:
            if app is not None:
                app.unload()
        except Exception:
            pass
        writer.flush()
        shutil.rmtree(data, ignore_errors=True)
    print("%s in %.0fs" % ("ALL OK" if not FAILS else "%d FAILED" % len(FAILS), time.time() - t_start))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
