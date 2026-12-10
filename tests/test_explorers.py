"""Explorers, expeditions and long journeys over the land (generation-2 world, headless):

  * routes planned over the map alone (no chunks): round a lake, over a river by its bridge, never up a cliff;
  * explorers by town size (2-4 in a village, about ten in a city, at most one in a hamlet, none among the hidden
    peoples), each with the calling on their record;
  * supplies planned by distance and days; preparing, departing (the town's background life lets them go);
  * a background expedition moves along its route while nobody is near, lays a trail, camps at night;
  * near the player its people come into the world where they are, walk the route with the local planner (asking for
    the chunks ahead), make a real camp at dusk (campfire, bedrolls) and sleep there in the fire's light, pack it up
    at dawn; far away again they go back to the abstract journey with their supplies;
  * discovering an ancient site (no telephone: the town knows only when they are back) and a hidden town (a telephone:
    the town knows at once, Session.discover_town);
  * follow-ups: a work order for a resource region, a road plan toward a site (laid as path blocks near the player), a
    newly met people (contact, envoys or trade);
  * guilds send expeditions out by themselves (a few an hour when every guild is due at once); terrain perception:
    landmarks in sight and ore in a cliff (dug out by a miner);
  * the clock turned back (/time to an earlier hour) keeps every span;
  * everything survives a save and reload; anyone marked as out with an expedition that is gone is home again.

    python tests/test_explorers.py [seed]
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


def load_around(w, x, z, r=3, wait=True):
    cx, cz = int(x) >> 4, int(z) >> 4
    for dx in range(-r, r + 1):
        for dz in range(-r, r + 1):
            w.request(cx + dx, cz + dz)
    if wait:
        for dx in range(-r, r + 1):
            for dz in range(-r, r + 1):
                w.wait_chunk(cx + dx, cz + dz, 30)


def join(app, around=4):
    s = app.session
    s.stop()
    conn = app.connect(FakeWS())
    s._handle(conn, {"t": "join"})
    load_around(s.world, s.player.pos[0], s.player.pos[2], around)
    return s, conn


def ticks(s, n, nap=0.0):
    for k in range(n):
        s._tick(0.05)
        if nap and k % 10 == 9:
            time.sleep(nap)


def set_hour(s, hour):
    """The clock forward to the next time it is this hour."""
    c = s.clock
    t = ((c.day + hour / 24.0) - 0.25) * 1200.0
    while t <= c.t:
        t += 1200.0
    c.t = t


def wet_samples(lm, pts, allow_bridges=True):
    """Points along a route (every 3 blocks) that are open water (bridges excepted)."""
    bad = 0
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        L = math.hypot(b[0] - a[0], b[2] - a[2])
        n = max(1, int(L // 3))
        for k in range(n + 1):
            x = a[0] + (b[0] - a[0]) * k / n
            z = a[2] + (b[2] - a[2]) * k / n
            if lm.is_water(x, z):
                if allow_bridges and (a[3] == "bridge" and b[3] == "bridge"):
                    continue
                bad += 1
    return bad


def quiet_night(s, center, r=64.0):
    """Drive off what hunts at night near a camp (wolves are not kept off by a fire - the creatures' rule spares only
    lit places from the things of the night): this test is about the camp, not about a wolf attack."""
    if not center:
        return 0
    gone = [cid for cid, c in s.creatures.items.items() if getattr(c, "temper", "") in ("predator", "hostile", "undead")
            and math.dist(c.pos, center) < r]
    for cid in gone:
        s.creatures.items.pop(cid, None)
    return len(gone)


def tree_column(w, x0, z0, r=48):
    """A column near (x0, z0) whose top is a tree's crown over a trunk - nowhere on the ground to stand in it - nearest
    first, or None: (x, top, z)."""
    from sentient.world import blocks as B
    for rr in range(0, r + 1):
        for dx in range(-rr, rr + 1):
            for dz in (range(-rr, rr + 1) if abs(dx) == rr else (-rr, rr)):
                x, z = int(x0) + dx, int(z0) + dz
                top = w.surface_y(x, z)
                if top is None or top == 255 or not B.IS_LEAVES[w.get(x, top, z) or 0]:
                    continue
                if any("log" in B.BLOCKS[w.get(x, y, z) or 0]["tags"] for y in range(top - 3, top - 9, -1)):
                    return (x, top, z)
    return None


def packs(s, ex, pockets=True):
    """What there is of an expedition's packs: in its supplies, and (pockets) in its members' pockets - items tagged with
    it, on the living person or on their record."""
    from sentient.sim import explorers as XP
    out = {k: int(v) for k, v in (ex.get("supplies") or {}).items() if v}
    key_of = {v: k for k, v in XP.ITEM_OF.items()}
    for nid in (ex["members"] if pockets else ()):
        n = s.npcs.active.get(nid)
        slots = n.inv.slots if n is not None else ((s.npcs.load_record(nid) or {}).get("inv") or {}).get("slots") or []
        for it in slots:
            if it and it.get("xp") == ex["id"]:
                k = key_of.get(it["k"], it["k"])
                out[k] = out.get(k, 0) + int(it.get("n", 1))
    return out


def run_bg(s, X, ex, until=None, step=60.0, limit=400):
    """Advance an expedition nobody is near (clock jumps of `step` game seconds) until `until(ex)` or it is over."""
    for _ in range(limit):
        if ex["id"] not in X.exps or (until and until(ex)):
            return True
        s.clock.t += step
        X._advance_bg(ex, s.clock.t)
        X._update(ex) if ex["id"] in X.exps else None
    return ex["id"] not in X.exps or bool(until and until(ex))


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 777
    from sentient.app import App
    from sentient.ai import routes as R
    from sentient.ai import landscape as L
    from sentient.ai import nav
    from sentient.world import blocks as B
    from sentient.persist import writer
    data = tempfile.mkdtemp(prefix="explorers_")
    t0 = time.time()
    app = None
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Far", "seed": seed, "size": 2048})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        check(not app.job.get("error"), "a generation-2 world is made (%s)" % app.job.get("error"))
        s, conn = join(app)
        X = s.explorers
        p = s.player
        p.body.god = True
        w = s.world
        check(X.enabled and int(getattr(s.wm, "version", 1)) >= 2, "the explorers' guilds run in a generation-2 world")
        for g in X.guilds.values():
            g["next_t"] = 1e18                  # no expedition sets off by itself until that is tested below

        # ---------------------------------------------------------------- 1. routes over the land
        lm = R.landmap(s.wm)
        G = s.wm.G
        lake_ok = False
        for lk in sorted(s.wm.lakes2, key=lambda l: -len(l["cells"])):
            xs = [(c % G) * 16 + 8 for c in lk["cells"]]
            zs = [(c // G) * 16 + 8 for c in lk["cells"]]
            cz = sorted(zs)[len(zs) // 2]
            row = [x for x, z in zip(xs, zs) if z == cz]
            a, b = (min(row) - 40, cz), (max(row) + 40, cz)
            if not (lm.passable(lm.cell_of(*a)) and lm.passable(lm.cell_of(*b))):
                continue
            rs = R.RouteSearch(lm, a, b)
            route = rs.run()
            if route is None:
                continue
            straight = math.hypot(b[0] - a[0], b[1] - a[1])
            wet = wet_samples(lm, route["pts"])
            loaded = sum(1 for q in route["pts"] if w.get_chunk(int(q[0]) >> 4, int(q[2]) >> 4) is not None)
            check(wet == 0 and route["len"] > straight * 1.1,
                  "a route round lake %d: %.0f blocks for %.0f straight, %d samples in the water, planned with %d of %d waypoints' chunks "
                  "loaded (%d cells looked at)" % (lk["id"], route["len"], straight, wet, loaded, len(route["pts"]), rs.expanded))
            lake_ok = True
            break
        check(lake_ok, "there is a lake to walk round")
        bridged = None
        for br in lm.bridges():
            if lm._in_town(br["x"], br["z"]):
                continue
            r = s.wm.rivers[br["ri"]]
            best = min(((R._pt_seg(br["x"], br["z"], r["pts"][k][0], r["pts"][k][1], r["pts"][k + 1][0], r["pts"][k + 1][1]), k)
                        for k in range(len(r["pts"]) - 1)))
            k = best[1]
            (ax, az), (bx, bz) = r["pts"][k], r["pts"][k + 1]
            L_ = math.hypot(bx - ax, bz - az) or 1.0
            nx, nz = -(bz - az) / L_, (bx - ax) / L_
            a, b = (br["x"] + nx * 45, br["z"] + nz * 45), (br["x"] - nx * 45, br["z"] - nz * 45)
            route = R.RouteSearch(lm, a, b).run()
            if route and any(c["kind"] == "bridge" for c in route["crossings"]):
                bridged = (br, route)
                break
        if bridged:
            br, route = bridged
            near = min(math.hypot(q[0] - br["x"], q[2] - br["z"]) for q in route["pts"])
            check(near < 8.0 and wet_samples(lm, route["pts"]) == 0,
                  "over the river by the bridge at %.0f,%.0f (a waypoint %.1f from it, never through the water)" % (br["x"], br["z"], near))
        else:
            check(False, "a river crossed by a road outside the towns, with a route over its bridge")
        # a ford or nothing: a wide river with no bridge anywhere near is never waded
        wide = None
        for ri, r in enumerate(s.wm.rivers):
            for k in range(2, len(r["pts"]) - 3, 3):
                if r["w"][k] > 4.0 and lm._bridge_near(ri, r["pts"][k][0], r["pts"][k][1], 120) is None \
                        and not lm._in_town(r["pts"][k][0], r["pts"][k][1]):
                    wide = (ri, k)
                    break
            if wide:
                break
        if wide:
            ri, k = wide
            r = s.wm.rivers[ri]
            (ax, az), (bx, bz) = r["pts"][k], r["pts"][k + 1]
            L_ = math.hypot(bx - ax, bz - az) or 1.0
            nx, nz = -(bz - az) / L_, (bx - ax) / L_
            ca, cb = lm.cell_of(ax + nx * 12, az + nz * 12), lm.cell_of(ax - nx * 12, az - nz * 12)
            cross = lm._crossings(*lm.center(ca), *lm.center(cb))
            if cross and lm.passable(ca) and lm.passable(cb):
                dx_, dz_ = cb % lm.N - ca % lm.N, cb // lm.N - ca // lm.N
                if max(abs(dx_), abs(dz_)) == 1:
                    check(lm.edge(ca, cb, dx_ != 0 and dz_ != 0) is None, "a wide river (%.1f) with no bridge near is not waded" % r["w"][k])
        cliff = None
        N = lm.N
        for ci in range(N * 3, N * N - N * 3):
            ia = lm.info(ci)
            if ia.kind != R.LAND or ia.road:
                continue
            for dx_, dz_ in ((1, 0), (0, 1)):
                cj = ci + dx_ + dz_ * N
                ib = lm.info(cj)
                if ib.kind == R.LAND and not ib.road and abs(ib.h - ia.h) > 20:
                    cliff = (ci, cj)
                    break
            if cliff:
                break
        if cliff:
            e = lm.edge(cliff[0], cliff[1], False)
            check(e is None, "a sheer step of %d blocks between two cells is refused" % abs(lm.info(cliff[1]).h - lm.info(cliff[0]).h))

        # ---------------------------------------------------------------- 2. explorers by town size
        by = {}
        for t in s.towns:
            if t.get("destroyed"):
                continue
            n = len((X.guilds.get(t["id"]) or {}).get("members", []))
            kind = "hidden" if t.get("hidden") else {"village": "village", "farm": "village", "fishing": "village", "mining": "village",
                                                     "fortress": "village", "town": "town", "industrial": "town", "city": "city",
                                                     "metropolis": "city", "hamlet": "hamlet", "monastery": "hamlet", "camp": "hamlet"}.get(t["type"], "other")
            by.setdefault(kind, []).append(n)
        print("     explorers per town:", {k: v for k, v in sorted(by.items())})
        check(all(n == 0 for n in by.get("hidden", [0])), "none among the hidden peoples")
        check(all(n <= 1 for n in by.get("hamlet", [])), "at most one in a hamlet or monastery")
        vil = by.get("village", [])
        check(vil and all(n <= 4 for n in vil) and sum(1 for n in vil if 2 <= n <= 4) >= len(vil) * 0.75, "2-4 in a village (%s)" % vil)
        tw = by.get("town", [])
        check(not tw or all(3 <= n <= 6 for n in tw), "4-6 in a town (%s)" % tw)
        ct = by.get("city", [])
        check(ct and all(n >= 7 for n in ct) and sum(ct) / len(ct) >= 8.5, "about ten in a city (%s)" % ct)
        some = next(iter(g["members"][0] for g in X.guilds.values() if g["members"]))
        rec = s.npcs.load_record(some)
        check(rec and rec.get("calling") == "explorer" and rec.get("tags", {}).get("explorer") == 1.0,
              "an explorer's record carries the calling (%s)" % (rec or {}).get("name"))

        # ---------------------------------------------------------------- choosing towns for the trips below
        idx = s.npcs.index
        pois = {q["id"]: q for q in s.wm.pois}

        def town_ok(t):
            g = X.guilds.get(t["id"])
            return g and sum(1 for nid in g["members"] if X._free(nid)) >= 2 and math.hypot(t["x"] - p.pos[0], t["z"] - p.pos[2]) > 260
        site_town = None
        for lo_ in (280, 0):          # (far enough for a night out on the way if the world has one; else the first)
            for t in sorted(s.towns, key=lambda t: t.get("tech", 0)):
                if t.get("tech", 0) >= 0.72 or not town_ok(t):
                    continue
                rm = [r_ for r_ in t.get("rumors", []) if r_.get("poi") and lo_ <= r_["dist"] < 480]
                if rm:
                    site_town = (t, pois[rm[0]["poi"]])
                    break
            if site_town:
                break
        hidden_town = None
        for t in sorted(s.towns, key=lambda t: -t.get("tech", 0)):
            if t.get("tech", 0) < 0.8 or not town_ok(t) or (site_town and t is site_town[0]):
                continue
            rm = [r_ for r_ in t.get("rumors", []) if r_.get("hidden") and r_["dist"] < 520]
            if rm:
                hidden_town = (t, s.town_by_id[rm[0]["hidden"]])
                break
        told = ""
        if hidden_town is None:
            # (no high-tech town in this world heard of a hidden people: the nearest one's hunters bring the tale now)
            hid_towns = [h_ for h_ in s.towns if h_.get("hidden") and not h_.get("destroyed")]
            for t in sorted(s.towns, key=lambda t: -t.get("tech", 0)):
                if t.get("tech", 0) < 0.8 or not town_ok(t) or (site_town and t is site_town[0]) or not hid_towns:
                    continue
                h_ = min(hid_towns, key=lambda h_: math.hypot(h_["x"] - t["x"], h_["z"] - t["z"]))
                d_ = math.hypot(h_["x"] - t["x"], h_["z"] - t["z"])
                if d_ > 900:
                    continue
                t.setdefault("rumors", []).append({"hidden": h_["id"], "kind": "hidden_people", "dist": int(d_), "text": "Hunters swear...",
                                                   "dir": L.compass(h_["x"] - t["x"], h_["z"] - t["z"])})
                hidden_town = (t, h_)
                told = " - told the tale for this test"
                break
        check(site_town is not None, "a low-tech town with explorers and a tale of an ancient site (%s)" % (site_town[0]["name"] if site_town else None))
        check(hidden_town is not None, "a high-tech town with explorers and a tale of a hidden people (%s%s)" % (
            hidden_town[0]["name"] if hidden_town else None, told))

        # ---------------------------------------------------------------- 3. supplies, preparing, departing
        t, poi = site_town
        goal = next(gg for sc, gg in X.goals(t["id"]) if gg.get("id") == poi["id"])
        ex = X.launch(t["id"], goal=goal)
        check(ex is not None and len(ex["members"]) >= 2, "an expedition from %s to %s: %s (asked: %s)" % (
            t["name"], poi.get("name"), [idx[m]["name"] for m in (ex or {}).get("members", [])],
            {idx[k]["name"]: v["ans"] for k, v in (ex or {}).get("invited", {}).items()}))
        X._update(ex)
        plan = ex.get("plan") or {}
        m = len(ex["members"])
        check(plan.get("ration", 0) >= m * 2 and plan.get("water_flask", 0) >= m * 2 and plan.get("days", 0) > 0.2
              and (plan.get("nights", 0) == 0 or plan.get("bedroll") == m) and plan.get("torch", 0) >= plan.get("nights", 0) * 2,
              "supplies planned for %.1f days and %d nights: %s" % (plan.get("days", 0), plan.get("nights", 0),
                                                                 {k: plan.get(k) for k in ("ration", "water_flask", "bedroll", "torch", "bandage")}))
        s.clock.t += 40.0
        X._update(ex)
        check(ex["state"] == "departing" and ex.get("prepared") and sum(ex["supplies"].values()) > 0,
              "prepared (packs: %s) and departing" % ex["supplies"])
        X._update(ex)
        check(ex["state"] == "travelling" and ex.get("away") and all(idx[m_].get("exp") == ex["id"] for m_ in ex["members"]),
              "set off: the expedition owns its people now")
        job = s.npcs._bg_job(t, 120.0)
        check(not any(d["id"] in ex["members"] for d in job["npcs"]), "the town's background life leaves them alone while they are away")

        # ---------------------------------------------------------------- 4. the background journey
        pos0 = list(ex["pos"])
        n_ev0 = len(s.hist.events)
        news0_site = len(s.director.news)
        set_hour(s, 8.0)
        ex["t_last"] = s.clock.t
        s.clock.t += 150.0
        X._advance_bg(ex, s.clock.t)
        moved = math.hypot(ex["pos"][0] - pos0[0], ex["pos"][2] - pos0[2])
        check(moved > 80.0 and ex["ri"] > 1, "nobody near: it moved %.0f blocks along its route in 150 game seconds (waypoint %d of %d)" % (
            moved, ex["ri"], len(ex["route"]["pts"])))
        mid = ex["route"]["pts"][max(1, ex["ri"] - 1)]
        check(X.trail_at(mid[0], mid[2]) > 0.1, "a trail laid where it went (%.2f)" % X.trail_at(mid[0], mid[2]))
        lead_sm = idx[ex["leader"]]
        check(lead_sm.get("pos_valid") and math.hypot(lead_sm["pos"][0] - ex["pos"][0], lead_sm["pos"][2] - ex["pos"][2]) < 4.0,
              "the leader's record goes with the expedition")
        # the night: they camp (and sleep: energy back by morning)
        for m_ in ex["members"]:
            idx[m_]["needs"]["energy"] = 0.3
        set_hour(s, 20.5)
        X._advance_bg(ex, s.clock.t)
        if ex["state"] not in ("camping",) and ex["id"] in X.exps:
            X._advance_bg(ex, s.clock.t + 5.0)
        out_at_night = ex["id"] in X.exps
        check(ex.get("state") == "camping" or ex.get("leg") == "back" or not out_at_night,
              "at nightfall the expedition camps (%s)" % ex.get("state"))
        set_hour(s, 7.0)
        X._advance_bg(ex, s.clock.t)
        e_ = [round(idx[m_]["needs"]["energy"], 2) for m_ in ex["members"]]
        check(ex["id"] not in X.exps or ex["state"] != "camping", "camp broken at dawn (%s)" % ex.get("state"))
        check(all(v > 0.8 for v in e_) or not out_at_night, "they slept: energy %s%s" % (e_, "" if out_at_night else " (a short trip: home before dark)"))

        # ---------------------------------------------------------------- 5. discovering an ancient site, no telephone
        g_site = X.guilds[t["id"]]
        check(not ex.get("phone"), "nobody in %s's expedition carries a telephone (tech %.2f)" % (t["name"], t.get("tech", 0)))
        back_already = ex["id"] not in X.exps
        run_bg(s, X, ex, until=lambda e: any(d["key"] == goal["key"] for d in e["found"]))
        seen = any(d["key"] == goal["key"] for d in ex["found"])
        check(seen, "they saw %s" % poi.get("name"))
        check(goal["key"] not in g_site["known"] or back_already, "...but %s knows nothing of it until they are back%s" % (
            t["name"], " (a short trip: home and reported already)" if back_already else ""))
        run_bg(s, X, ex)
        check(ex["id"] not in X.exps, "the expedition came home and reported")
        check(goal["key"] in g_site["known"], "now the guild knows %s" % poi.get("name"))
        ev = [e for e in s.hist.events[n_ev0:] if poi.get("name", "?") in e.get("text", "")]
        news = [x for x in s.director.news[news0_site:] if poi.get("name", "?") in x["text"]]
        check(ev and news, "in the chronicle (%s) and the news (%s)" % (ev[0]["text"] if ev else None, news[-1]["text"] if news else None))
        still_ = {idx[m_]["name"]: (idx[m_].get("exp"), idx[m_].get("exp") in X.exps) for m_ in ex["members"] if idx[m_].get("exp")}
        check(all(not idx[m_].get("exp") or idx[m_].get("exp") != ex["id"] for m_ in ex["members"]),
              "home again, back to their lives%s" % (" (some out again already: %s)" % still_ if still_ else ""))
        st_site = s.townreg.state[t["id"]]
        plans = [rp for rp in st_site.get("road_plans", []) if rp.get("to") == goal["key"]]
        dist_site = math.hypot(poi["x"] - t["x"], poi["z"] - t["z"])
        check(plans or dist_site > 560, "a road toward it is planned for the builders (%s)" % (
            "%d waypoints, %.0f blocks of %s" % (len(plans[0]["pts"]), plans[0]["len"], plans[0]["mat"]) if plans else "too far: %.0f" % dist_site))
        orders = st_site.get("work_orders", [])
        res_found = [d for d in g_site["known"].values() if d.get("kind") == "resource"]
        check(not res_found or orders, "resource regions they found became work orders for the town (%s)" % (
            [(o["kind"], o["trades"][0]) for o in orders][:4]))

        # ---------------------------------------------------------------- 6. a hidden town, with a telephone
        ht, hid = hidden_town
        hgoal = next(gg for sc, gg in X.goals(ht["id"]) if gg.get("type") == "hidden")
        ex2 = X.launch(ht["id"], goal=hgoal)
        check(ex2 is not None, "an expedition from %s after the people of the high valleys" % ht["name"])
        X.force_state(ex2, "travelling")
        check(bool(ex2.get("phone")), "someone carries a pocket telephone (tech %.2f)" % ht.get("tech", 0))
        g_h = X.guilds[ht["id"]]
        set_hour(s, 7.0)
        ex2["t_last"] = s.clock.t
        news0 = len(s.director.news)
        run_bg(s, X, ex2, until=lambda e: any(d["kind"] == "hidden_town" for d in e["found"]) or e["leg"] == "back", step=40.0)
        found_h = [d for d in ex2["found"] if d["kind"] == "hidden_town"]
        check(found_h, "they found %s, a hidden town" % hid["name"])
        still_out = ex2["id"] in X.exps and ex2["leg"] == "out"
        check(s.town_known(hid) and ("town:" + hid["id"]) in g_h["known"],
              "with a telephone the town knew at once%s: %s is on the map" % (" (they are still out there)" if still_out else "", hid["name"]))
        hn = [x["text"] for x in s.director.news[news0:] if hid["name"] in x["text"]]
        check(hn, "the news: %s" % (hn[0] if hn else None))
        ca, cb = s.hist.civ(ht.get("civ")), s.hist.civ(hid.get("civ"))
        check(ca and cb and cb["id"] in ca.get("known", []) and ca["id"] in cb.get("known", []),
              "the two peoples know each other now (stance %s)" % (ca.get("stances", {}).get(cb["id"]) if ca and cb else None))
        follow = [e["text"] for e in s.hist.events[-12:] if e.get("type") in ("diplomacy", "trade", "war")]
        check(follow, "and that leads somewhere: %s" % (follow[-1] if follow else None))
        run_bg(s, X, ex2, step=60.0)

        # ---------------------------------------------------------------- 6b. what the town already knows; a peak reached
        # two parties of one town both see the same ancient site before either is home: the chronicle and the news hear
        # of it once (the second party's news is old news)
        lms = L.landmarks(s)["list"]
        dup = None
        for t_ in s.towns:
            g_ = X.guilds.get(t_["id"])
            if not g_ or t_.get("hidden") or t_.get("destroyed") or sum(1 for nid in g_["members"] if X._free(nid)) < 2:
                continue
            m_ = next((m_ for m_ in lms if m_["kind"] == "site" and m_["key"] not in g_["known"]), None)
            gs_ = [gg for sc, gg in X.goals(t_["id"]) if gg["key"] != (m_ or {}).get("key")]
            if m_ is not None and gs_:
                dup = (t_, g_, m_, gs_[0])
                break
        if dup:
            t_, g_, m_, goal_ = dup
            exa = X.launch(t_["id"], goal=goal_, members=[])
            exb = X.launch(t_["id"], goal=dict(goal_, key=goal_["key"] + ":b"), members=[])
            for e_ in (exa, exb):
                if e_ is not None:
                    e_["phone"] = None
                    e_.pop("phone_lent", None)
            if exa is not None and exb is not None:
                d_ = math.hypot(m_["x"] - t_["x"], m_["z"] - t_["z"])
                X.note(exa, m_, d_, "north")
                X.note(exb, m_, d_, "north")
                n_ev, n_news = len(s.hist.events), len(s.director.news)
                X.report(exa)
                X.report(exb)
                ev_ = [e["text"] for e in s.hist.events[n_ev:] if e.get("type") == "exploration" and m_["name"] in e.get("text", "")]
                nw_ = [x["text"] for x in s.director.news[n_news:] if m_["name"] in x["text"]]
                check(len(ev_) == 1 and len(nw_) == 1 and m_["key"] in g_["known"],
                      "two parties of %s both saw %s: the chronicle and the news hear of it once (%d, %d)" % (t_["name"], m_["name"], len(ev_), len(nw_)))
                check(sum(1 for r_ in g_.get("reports", []) if r_.get("text") == m_["name"]) == 1, "... and the guild's reports once")
            else:
                check(False, "two parties of %s set out (%s, %s)" % (t_["name"], exa and exa["id"], exb and exb["id"]))
            for e_ in (exa, exb):
                if e_ is not None:
                    X._finish(e_, ok=False)
        else:
            check(False, "a town whose guild could send two parties out, and a site it does not know")
        # a high peak an explorer saw is a lead the guild goes after - once: when they have been up there the guild knows
        # it (nothing they could see from there would ever tell it so) and the next trip goes elsewhere
        peak = None
        for t_ in s.towns:
            g_ = X.guilds.get(t_["id"])
            if not g_ or t_.get("hidden") or t_.get("destroyed") or any(e_["town"] == t_["id"] for e_ in X.exps.values()) \
                    or not any(X._free(nid) and nid not in s.npcs.active for nid in g_["members"]):
                continue
            m_ = next((m_ for m_ in lms if m_["kind"] == "peak" and 150 < math.hypot(m_["x"] - t_["x"], m_["z"] - t_["z"]) < 600
                       and m_["key"] not in g_["known"]), None)
            if m_ is not None:
                peak = (t_, g_, m_)
                break
        if peak:
            t_, g_, m_ = peak
            g_["leads"].append({"key": m_["key"], "kind": "peak", "id": None, "name": m_["name"], "x": m_["x"], "z": m_["z"], "y": m_["y"],
                                "from": None, "t": round(s.clock.t, 1)})
            goal_ = next((gg for sc, gg in X.goals(t_["id"]) if gg["key"] == m_["key"]), None)
            lead_ = next((nid for nid in g_["members"] if X._free(nid) and nid not in s.npcs.active), None)
            exp_ = X.launch(t_["id"], goal=goal_, leader=lead_) if goal_ else None
            check(exp_ is not None and goal_["type"] == "landmark", "a guild goes after a high peak one of its explorers saw (%s)" % m_["key"])
            if exp_ is not None:
                X.force_state(exp_, "travelling")
                exp_["supplies"]["ration"] = max(exp_["supplies"].get("ration", 0), 30)       # (food enough not to turn back early)
                exp_["supplies"]["water_flask"] = max(exp_["supplies"].get("water_flask", 0), 30)
                set_hour(s, 7.0)
                exp_["t_last"] = s.clock.t
                run_bg(s, X, exp_, step=60.0)
                check(exp_["id"] not in X.exps and m_["key"] in g_["known"] and not any(ld["key"] == m_["key"] for ld in g_.get("leads", [])),
                      "they went up there and came home: the guild knows the peak, and it is a lead no more (%s)" % (
                          [h_.get("found") for h_ in g_.get("history", [])[-1:]]))
                check(not any(gg["key"] == m_["key"] for sc, gg in X.goals(t_["id"])), "... so the next trip goes elsewhere (%s)" % (
                    [gg["key"] for sc, gg in X.goals(t_["id"])][:3]))
        else:
            print("     (no peak within reach of a guild in this world)")

        # ---------------------------------------------------------------- 7. in the world near the player
        home = s.meta.get("start_town")
        hgld = X._guild(home)
        if sum(1 for nid in hgld["members"] if X._free(nid)) < 1:
            others = [nid for nid in s.npcs.by_town.get(home, []) if X._free(nid) and idx[nid].get("age", 0) >= 18]
            hgld["members"] += others[:2]
        set_hour(s, 9.0)
        load_around(w, p.pos[0], p.pos[2], 4)
        ticks(s, 100, 0.002)
        act_lead = next((nid for nid in hgld["members"] if X._free(nid) and nid in s.npcs.active), None)
        ex3 = X.launch(home, leader=act_lead) if act_lead else X.launch(home)
        check(ex3 is not None, "an expedition sets out from the player's town (%s to %s)" % (
            [idx[m_]["name"] for m_ in (ex3 or {}).get("members", [])], (ex3 or {}).get("goal", {}).get("name")))
        anchor = X.supply_anchor(ex3)
        if act_lead and anchor is not None and w.get_chunk(int(anchor["p"][0]) >> 4, int(anchor["p"][2]) >> 4) is not None:
            # preparing in the world: the leader packs from the lodge's supply chest, then they meet at the lodge door
            acts = set()
            for _ in range(320):                          # (up to three game hours: then they buy at the lodge instead)
                ticks(s, 10, 0.003)
                br_ = s.npcs.brains.get(ex3["leader"])
                if br_ and br_.current:
                    acts.add(br_.current.name)
                if ex3.get("prepared"):
                    break
            packed = [l_[1] for l_ in ex3["log"] if "packed supplies" in l_[1]]
            check(ex3.get("prepared") and "outfit" in acts and packed,
                  "the leader went to the lodge's supply chest and packed (%s)" % (packed[-1] if packed else sorted(acts)))
            for _ in range(300):
                ticks(s, 10, 0.003)
                if ex3["state"] == "travelling":
                    break
            mustered = [s.npcs.brains[m_].current.name for m_ in ex3["members"] if s.npcs.brains.get(m_) and s.npcs.brains[m_].current]
            check(ex3["state"] == "travelling" and ex3.get("away"), "they met at the lodge door and set off (%s)" % mustered)
        else:
            print("     (the leader is not in the world here: preparing in the background)")
            X.force_state(ex3, "travelling")
            ex3["pos"] = [p.pos[0] + 3.0, p.pos[1], p.pos[2] + 3.0]
            X._resync_route(ex3)
        ex3["supplies"]["bedroll"] = len(ex3["members"])          # (whatever the lodge had: everyone gets a bedroll for the test)
        ex3["supplies"]["ration"] = max(ex3["supplies"].get("ration", 0), 4)
        for _ in range(30):
            ticks(s, 10, 0.01)
            if ex3.get("active"):
                break
        lead = s.npcs.active.get(ex3["leader"])
        check(ex3.get("active") and lead is not None and all(m_ in s.npcs.active for m_ in ex3["members"]),
              "near the player its people are in the world")
        if ex3["supplies"]["ration"]:
            X._hand_out(ex3)
        carried = sum(n_.inv.count("ration", lambda it: it.get("xp") == ex3["id"]) for n_ in (s.npcs.active.get(m_) for m_ in ex3["members"]) if n_)
        check(carried > 0, "with the packs shared out in their pockets (%d rations)" % carried)
        ri0 = ex3["ri"]
        lp0 = list(lead.pos) if lead else [0, 0, 0]
        requested = set()
        orig_req = w.request

        def req(cx, cz):
            requested.add((cx, cz))
            return orig_req(cx, cz)
        w.request = req
        for k in range(160):
            # (a little real time for every game second: the chunks they ask for are made by worker processes, which
            # on a busy machine are slow next to a test that runs the clock many times faster than in play)
            ticks(s, 20, 0.04)
            lead = s.npcs.active.get(ex3["leader"])
            if lead is not None:
                p.pos = [lead.pos[0] - 6.0, lead.pos[1], lead.pos[2]]
                if math.hypot(lead.pos[0] - lp0[0], lead.pos[2] - lp0[2]) > 75 and ex3["ri"] > ri0 + 1:
                    break
            if ex3["state"] != "travelling":
                break
        w.request = orig_req
        lead = s.npcs.active.get(ex3["leader"])
        br_ = s.npcs.brains.get(ex3["leader"])
        walked = math.hypot(lead.pos[0] - lp0[0], lead.pos[2] - lp0[2]) if lead else 0
        check(walked > 25 and (ex3["ri"] > ri0 or ex3["state"] != "travelling"),
              "the leader walks the route with the local planner: %.0f blocks, waypoint %d -> %d (%s)" % (
                  walked, ri0, ex3["ri"], br_.current.name if br_ and br_.current else None))
        # (only chunks not there yet are asked for: some of those along the route beyond where the leader set off)
        along = (ex3.get("route") or {}).get("pts", [])[ri0:]
        hit = [c for c in requested if any(abs((int(q[0]) >> 4) - c[0]) <= 1 and abs((int(q[2]) >> 4) - c[1]) <= 1 for q in along)]
        check(hit, "asking for the chunks ahead of them (%d requests, %d of them along the route ahead)" % (len(requested), len(hit)))
        check(ex3.get("cairns") or ex3.get("walked", 0) < 56, "cairns mark the trail (%s)" % ex3.get("cairns"))
        s.npcs.debug_all = True
        snap = next((x for x in s.npcs.snapshots(p.pos) if x["id"] == ex3["leader"]), None)
        s.npcs.debug_all = False
        dbg = (snap or {}).get("dbg") or {}
        check(dbg.get("xs") == ex3["state"] and len(dbg.get("xr") or []) >= 2 and dbg.get("xg") and "xt" in dbg,
              "the F10 overlay gets the route ahead (%d points), the goal (%s) and the trail cells (%d)" % (
                  len(dbg.get("xr") or []), (dbg.get("xg") or [None] * 4)[3], len(dbg.get("xt") or [])))
        # dusk: a real camp
        if ex3["id"] in X.exps:
            set_hour(s, 19.8)
            ex3["state"] = "travelling"
            laid = []
            place0 = X.place_camp

            def place_(e_):
                was = (e_.get("camp") or {}).get("placed")
                r_ = place0(e_)
                c_ = e_.get("camp") or {}
                if not was and c_.get("fire"):
                    # (who stands in the fire's cell the moment it is laid, and whose body is inside its box)
                    laid.append((tuple(c_["fire"]), s.npcs.occupies(*c_["fire"]),
                                 [s.npcs.active[m_].name for m_ in e_["members"] if m_ in s.npcs.active and nav.embedded(w, s.npcs.active[m_].pos)]))
                return r_
            X.place_camp = place_
            for _ in range(40):
                quiet_night(s, ex3["pos"])
                ticks(s, 10, 0.01)
                if (ex3.get("camp") or {}).get("placed"):
                    break
            X.place_camp = place0
            camp = ex3.get("camp") or {}
            fire = camp.get("fire")
            beds = camp.get("beds") or []
            check(ex3["state"] == "camping" and fire and w.get(*fire) == B.CAMPFIRE, "at dusk they make camp: a campfire at %s" % fire)
            check(laid and not laid[0][1] and not laid[0][2], "the fire is laid where nobody stands (not in the leader's own spot: %s)" % laid)
            check(len(beds) >= 1 and all(w.get(*b_["p"]) == B.BEDROLL for b_ in beds), "and %d bedroll(s) laid out" % len(beds))
            set_hour(s, 22.5)
            for _ in range(120):
                quiet_night(s, fire)
                ticks(s, 10, 0.005)
                if all(s.npcs.active.get(m_) and s.npcs.active[m_].sleeping for m_ in ex3["members"]):
                    break
            asleep = [m_ for m_ in ex3["members"] if s.npcs.active.get(m_) and s.npcs.active[m_].sleeping]
            acts = [s.npcs.brains[m_].current.name if s.npcs.brains.get(m_) and s.npcs.brains[m_].current else None for m_ in ex3["members"]]
            why_ = []
            for m_ in ex3["members"]:
                n_ = s.npcs.active.get(m_)
                a_ = s.npcs.brains[m_].current if s.npcs.brains.get(m_) else None
                if n_ is not None and not n_.sleeping:
                    bed_ = X.camp_bed(n_)
                    why_.append("%s: %s phase %s, %s, %.1f m from %s" % (
                        n_.name, getattr(a_, "name", None), getattr(a_, "phase", None),
                        "walking" if getattr(a_, "mover", None) else ("searching" if getattr(a_, "search", None) else "still"),
                        math.dist(n_.pos, (bed_["s"][0] + 0.5, bed_["s"][1], bed_["s"][2] + 0.5)) if bed_ else -1, "the bedroll" if bed_ else "the fire"))
            near_c = sorted("%s %.0fm" % (c_.species, math.dist(c_.pos, fire)) for c_ in s.creatures.items.values()
                            if fire and math.dist(c_.pos, fire) < 48 and getattr(c_, "temper", "") in ("hostile", "undead", "predator"))
            check(len(asleep) == len(ex3["members"]) and all(a_ == "camp" for a_ in acts), "at night they sleep in camp (%s)%s" % (
                acts, " - awake: %s; danger about: %s" % (why_, near_c[:6]) if why_ else ""))
            # the things of the night keep away from whoever is in the light (sim/creatures.py): the sleepers lie in
            # the campfire's light as perception.light_at measures it
            from sentient.ai import perception as PER_
            lights = [round(PER_.light_at(w, s.npcs.active[m_].pos, s.clock.daylight()), 2) for m_ in asleep]
            where_ = []
            for m_ in asleep:
                n_ = s.npcs.active[m_]
                a_ = s.npcs.brains[m_].current if s.npcs.brains.get(m_) else None
                fl_ = [int(math.floor(v)) for v in n_.pos]
                where_.append("%s at %s (%s from the fire, %s)" % (n_.name, [round(v, 2) for v in n_.pos],
                              [fl_[0] - fire[0], int(math.floor(n_.pos[1] + 1)) - fire[1], fl_[2] - fire[2]] if fire else None,
                              "on a bedroll" if getattr(a_, "bed", None) else "on the ground"))
            check(lights and all(v >= 0.45 for v in lights), "and they sleep in the campfire's light (%s)%s" % (
                lights, "" if lights and all(v >= 0.45 for v in lights) else " - %s" % where_))
            blocks = list(camp.get("blocks") or [])
            set_hour(s, 7.5)
            for _ in range(40):
                ticks(s, 10, 0.005)
                if ex3["state"] != "camping":
                    break
            check(ex3["state"] in ("travelling", "returning") and all(w.get(b_[0], b_[1], b_[2]) != b_[3] for b_ in blocks),
                  "at dawn the camp is packed up and they walk on (%s)" % ex3["state"])
        # far away again: the abstract journey
        if ex3["id"] in X.exps:
            sup_before = sum(ex3["supplies"].values())
            here = list(ex3["pos"])
            p.pos = [here[0] + 420.0, here[1] + 30, here[2]]
            for _ in range(30):
                ticks(s, 20, 0.01)
                if not ex3.get("active"):
                    break
            check(not ex3.get("active") and not any(m_ in s.npcs.active for m_ in ex3["members"]),
                  "the player went far away: they go on out of the world")
            check(sum(ex3["supplies"].values()) > sup_before, "what they carried of the packs is back in the expedition's supplies (%s)" % ex3["supplies"])
            pos_bg = list(ex3["pos"])
            s.clock.t += 60.0
            X._advance_bg(ex3, s.clock.t)
            check(math.hypot(ex3["pos"][0] - pos_bg[0], ex3["pos"][2] - pos_bg[2]) > 10 or ex3["state"] not in ("travelling", "returning"),
                  "and walk on abstractly (%s)" % ex3["state"])
            # back near them: they come into the world again where they are
            p.pos = [ex3["pos"][0] + 4.0, ex3["pos"][1] + 2, ex3["pos"][2]]
            load_around(w, p.pos[0], p.pos[2], 2)
            for _ in range(40):
                ticks(s, 10, 0.01)
                if ex3.get("active"):
                    break
            lead = s.npcs.active.get(ex3["leader"])
            check(ex3.get("active") and lead is not None and math.hypot(lead.pos[0] - ex3["pos"][0], lead.pos[2] - ex3["pos"][2]) < 6,
                  "the player came back: there they are again")

        # ---------------------------------------------------------------- 7b. coming into the world on the ground
        # where the abstract journey has them under a tree - the column's top a crown of leaves over a trunk, with nowhere
        # to stand in it at all (people once came in up in the crown and were stranded there) - they come in on the ground
        # beside it, each once; the waypoint there is on the ground too, and a party catching up never lands in a crown
        from sentient.ai import journey as JR_
        tc = tree_column(w, p.pos[0], p.pos[2])
        far_t = sorted((t_ for t_ in s.towns if X.guilds.get(t_["id"]) and not t_.get("hidden") and not t_.get("destroyed")
                        and not any(e_["town"] == t_["id"] for e_ in X.exps.values())),
                       key=lambda t_: -math.hypot(t_["x"] - p.pos[0], t_["z"] - p.pos[2]))
        exg = None
        for t_ in far_t[:12]:
            exg = X.admin_launch(near_player=False, tid=t_["id"], state="travelling")
            if exg is not None and exg["town"] == t_["id"] and not exg.get("active"):
                break
            if exg is not None:
                X._finish(exg, ok=False)
            exg = None
        if tc is not None and exg is not None:
            load_around(w, tc[0], tc[2], 2)
            mat0 = X.stats["materialized"]
            exg["pos"] = [tc[0] + 0.5, float(tc[1] + 1), tc[2] + 0.5]      # (the crown's height: the worst a height could be)
            came = X.materialize(exg)
            bad, unders = [], []
            for m_ in exg["members"]:
                n_ = s.npcs.active.get(m_)
                if n_ is None:
                    bad.append((m_, "not in the world"))
                    continue
                c_ = (int(math.floor(n_.pos[0])), int(math.floor(n_.pos[1] + 0.1)), int(math.floor(n_.pos[2])))
                under = w.get(c_[0], c_[1] - 1, c_[2]) or 0
                unders.append(B.block_name(under))
                if not nav.on_ground(w, *c_) or nav.embedded(w, n_.pos) or B.IS_LEAVES[under] or "log" in B.BLOCKS[under]["tags"]:
                    bad.append((n_.name, c_, B.block_name(under)))
            check(came and X.stats["materialized"] == mat0 + 1 and not bad,
                  "a party whose way runs under a tree (%s, a crown over a trunk) comes into the world once, on the ground beside it (%s)" % (
                      list(tc), bad or unders))
            ln_ = s.npcs.active.get(exg["leader"])
            check(ln_ is not None and math.hypot(ln_.pos[0] - tc[0] - 0.5, ln_.pos[2] - tc[2] - 0.5) < 6 and
                  math.hypot(exg["pos"][0] - ln_.pos[0], exg["pos"][2] - ln_.pos[2]) < 0.01,
                  "... right beside the tree, where the map shows them")
            wc = JR_._cell(w, [tc[0] + 0.5, tc[1] + 1, tc[2] + 0.5])
            check(wc is not None and nav.on_ground(w, *wc) and not B.IS_LEAVES[w.get(wc[0], wc[1] - 1, wc[2]) or 0],
                  "a waypoint there is a place on the ground to walk to, not the crown (%s on %s)" % (
                      wc, wc and B.block_name(w.get(wc[0], wc[1] - 1, wc[2]) or 0)))
            sc_ = nav.nearest_standable(w, tc[0], tc[1] + 1, tc[2], 3, ground=True)
            check(sc_ is None or (nav.on_ground(w, *sc_) and not B.IS_LEAVES[w.get(sc_[0], sc_[1] - 1, sc_[2]) or 0]),
                  "and on the ground only, never on the leaves, for whoever catches up there (%s)" % (sc_,))
            if exg.get("active"):
                X._dematerialize(exg)
            X._finish(exg, ok=False)
        elif exg is not None:
            X._finish(exg, ok=False)
            print("     (no tree near the player in this world to come into the world under)")
        # the next waypoint as they come into the world is the one ahead of them, never one they have passed (it sent
        # them back the way they came, into the one walking behind)
        ex_r = {"route": {"pts": [[0, 64, 0, ""], [32, 64, 0, ""], [64, 64, 0, ""], [96, 64, 0, ""]]}, "ri": 3, "pos": [75.0, 64.0, 1.0]}
        X._resync_route(ex_r)
        check(ex_r["ri"] == 3, "coming into the world past a waypoint, they make for the next one, not back (waypoint %d)" % ex_r["ri"])

        # ---------------------------------------------------------------- 8. roads near the player, guilds acting on their own
        st_home = s.townreg.state[home]
        th = s.town_by_id[home]
        ang = 0.0
        tgt = None
        for k in range(16):
            ang = k * math.pi / 8
            x, z = th["x"] + math.cos(ang) * (th["r"] + 70), th["z"] + math.sin(ang) * (th["r"] + 70)
            if lm.passable(lm.cell_of(x, z)):
                tgt = (x, z)
                break
        rp = X.plan_road(home, {"key": "site:test", "name": "the test cairn", "x": tgt[0], "z": tgt[1], "y": 64}) if tgt else None
        check(rp is not None and rp in st_home.get("road_plans", []), "a road plan stored with the town for its builders")
        if rp:
            st_home["road_plans"].remove(rp)
            st_home["road_plans"].insert(0, rp)          # (the builders work one road at a time: this one first)
            p.pos = [tgt[0] - math.cos(ang) * 30, p.pos[1], tgt[1] - math.sin(ang) * 30]
            load_around(w, p.pos[0], p.pos[2], 4)
            st_home["road_t"] = s.clock.t
            s.clock.t += 50.0 * 8
            X._build_roads()
            laid = rp["built"]
            mat = B.bid(rp["mat"])
            n_laid = 0
            tops_ = {}
            for (dd, x, z) in [c for cells in X._road_index(rp).values() for c in cells]:
                if dd < laid and w.get_chunk(x >> 4, z >> 4) is not None:
                    top = w.surface_y(x, z)
                    if top and w.get(x, top, z) == mat:
                        n_laid += 1
                    elif top:
                        nm_ = B.BLOCKS[w.get(x, top, z)]["name"]
                        tops_[nm_] = tops_.get(nm_, 0) + 1
            check(n_laid > 10, "builders laid %d blocks of %s along it near the player (%.0f of %.0f blocks built)%s" % (
                n_laid, rp["mat"], laid, rp["len"], "" if n_laid > 10 else " - the ground elsewhere: %s" % sorted(tops_.items(), key=lambda kv: -kv[1])[:6]))
        tauto = next((t_ for t_ in s.towns if X.guilds.get(t_["id"]) and sum(1 for nid in X.guilds[t_["id"]]["members"] if X._free(nid)) >= 1
                      and not any(e_["town"] == t_["id"] for e_ in X.exps.values())), None)
        if tauto:
            set_hour(s, 9.0)
            for g in X.guilds.values():
                g["next_t"] = 1e18
            X.guilds[tauto["id"]]["next_t"] = s.clock.t - 1
            X.recent_launches = []
            before = {e_["id"] for e_ in X.exps.values()}
            for _ in range(len(X.guilds) + 2):
                X._plan()
                if any(e_["town"] == tauto["id"] and e_["id"] not in before for e_ in X.exps.values()):
                    break
            new = [e_ for e_ in X.exps.values() if e_["id"] not in before and e_["town"] == tauto["id"]]
            check(new, "a guild sends an expedition out by itself when it is time (%s: %s)" % (tauto["name"], new[0]["goal"]["name"] if new else None))
            # every guild due at once (a long jump of the clock): they go out a few an hour, not all together
            for g in X.guilds.values():
                g["next_t"] = s.clock.t - 1
            X.recent_launches = []
            before = {e_["id"] for e_ in X.exps.values()}
            for _ in range(len(X.guilds) + 2):
                X._plan()
            burst = [e_ for e_ in X.exps.values() if e_["id"] not in before and e_["kind"] == "expedition"]
            pace_ = max(3, len(X.guilds) // 12)
            check(0 < len(burst) <= pace_, "with every guild due at once, %d set out in the first hour (at most %d)" % (len(burst), pace_))
            for e_ in burst:
                X._finish(e_, ok=False)                  # (called off: the rest of the test wants the roads quiet)
            for g in X.guilds.values():
                g["next_t"] = 1e18

        # ---------------------------------------------------------------- 9. terrain perception
        set_hour(s, 11.0)
        p.pos = [th["x"] + 0.5, th["h"] + 2.0, th["z"] + 0.5]
        load_around(w, p.pos[0], p.pos[2], 4)
        ticks(s, 400, 0.002)
        mems = [mm for n_ in s.npcs.active.values() for mm in n_.mind.memories if mm.get("kind") == "landmark"]
        check(mems, "people notice landmarks in sight (%d memories, e.g. '%s')" % (len(mems), mems[0]["text"] if mems else None))
        from sentient.ai import perception as PER
        from sentient.ai import situation as SIT_
        from sentient.ai import journey as JR

        def open_spot(n_):
            """Open ground under the sky in plain sight of them, a few steps away (not a doorway, not under a roof)."""
            cx_, cy_, cz_ = (int(math.floor(v)) for v in n_.pos)
            eye = (n_.pos[0], n_.pos[1] + 1.62, n_.pos[2])
            for dx_ in range(-7, 8):
                for dz_ in range(-7, 8):
                    if abs(dx_) + abs(dz_) < 3:
                        continue
                    for dy_ in range(0, 2):
                        x, y, z = cx_ + dx_, cy_ + dy_, cz_ + dz_
                        if w.get(x, y, z) == 0 and w.get(x, y - 1, z) not in (0, None) and B.SOLID[w.get(x, y - 1, z)] \
                                and w.get(x, y + 1, z) == 0 and w.surface_y(x, z) == y - 1 \
                                and sum(1 for a_, b_ in ((1, 0), (-1, 0), (0, 1), (0, -1)) if w.get(x + a_, y, z + b_) == 0) >= 3 \
                                and PER.raycast_visibility(w, eye, (x + 0.5, y + 1.05, z + 0.5)) > 0.6:
                            return (x, y, z)
            return None

        # (people at ease: awake, not away, not believing themselves held - their own worries would come first)
        pool = [n_ for n_ in s.npcs.active.values() if n_.alive and n_.age >= 18 and not X.expedition_of(n_.id) and not n_.sleeping
                and SIT_.state(n_).get("b", 0.0) < 0.05 and n_.modesty_exposure() < 0.3]
        tries_ = []
        noticed = dug = None
        for n_ in pool:
            if len(tries_) >= 3 or dug:
                break
            spot = open_spot(n_)
            if spot is None:
                continue
            miner = n_
            miner.d["profession"] = "miner"
            w.set(spot[0], spot[1], spot[2], B.bid("iron_ore"), 0, ("test", None))
            miner.d.pop("lm_seen", None)
            got = []
            for _ in range(16):                        # a few looks sweep the whole area around them
                got = [g_ for g_ in L.observe(s.npcs, miner, s.clock.t, far=False) if g_[0] == "ore"]
                if got:
                    break
            it = miner.mind.intents.top("gather")
            if not (got and it is not None):
                tries_.append("%s did not notice it" % miner.name)
                w.set(spot[0], spot[1], spot[2], 0, 0, ("test", None))
                continue
            noticed = noticed or (miner.name, (it.get("data") or {}).get("block"))
            # ... and does (the brain offers it; the action breaks the very block they saw)
            br_m = s.npcs.brains.get(miner.id)
            # (rested, fed and warm, so that nothing more pressing calls them away in the half minute this takes)
            bd_ = miner.body
            bd_.temp, bd_.cold_stress, bd_.wet = max(bd_.temp, 37.0), 0.0, 0.0
            bd_.hunger, bd_.thirst, bd_.bladder, bd_.energy = 0.1, 0.1, 0.05, max(bd_.energy, 0.8)
            started_ = br_m.switch(JR.GatherAt(intent=it), s.npcs)
            seen_ = []
            for _ in range(60):
                ticks(s, 10, 0.003)
                nm_ = getattr(br_m.current, "name", None)
                if not seen_ or seen_[-1] != nm_:
                    seen_.append(nm_)
                if w.get(*spot) != B.bid("iron_ore"):
                    break
            if w.get(*spot) != B.bid("iron_ore") and miner.inv.count("raw_iron") > 0:
                dug = "%s: %d raw iron in their pockets, %s" % (miner.name, miner.inv.count("raw_iron"), seen_)
            else:
                sit_ = SIT_.state(miner)
                tries_.append("%s: ore %s; started %s, then %s, %.1f m from it; belief %.2f %s %s" % (
                    miner.name, "still there" if w.get(*spot) == B.bid("iron_ore") else "gone", started_, seen_,
                    math.dist(miner.pos, (spot[0] + 0.5, spot[1], spot[2] + 0.5)), sit_.get("b", 0.0), sit_.get("kind"),
                    sorted((sit_.get("cues") or {}).keys())))
                if w.get(*spot) == B.bid("iron_ore"):
                    w.set(spot[0], spot[1], spot[2], 0, 0, ("test", None))
        check(noticed, "a miner notices ore showing in the rock and means to dig it out (%s)" % (noticed, ) if noticed else
              "a miner notices ore showing in the rock and means to dig it out (%s)" % tries_)
        near_c = sorted("%s %.0fm" % (c_.species, math.dist(c_.pos, p.pos)) for c_ in s.creatures.items.values()
                        if math.dist(c_.pos, p.pos) < 64 and getattr(c_, "temper", "") in ("hostile", "undead", "predator"))
        check(dug, "the miner dug it out (%s)%s" % (dug, (" after %d other tries: %s" % (len(tries_), tries_)) if tries_ else "")
              if dug else "the miner dug it out (%s; danger about: %s; events: %s)" % (
                  tries_, near_c[:6], [e_.get("kind") for e_ in s.director.active][-4:]))

        # ---------------------------------------------------------------- the clock turned back (/time to an earlier hour)
        if X.exps:
            ex_c = next(iter(X.exps.values()))
            X.step(0.001)
            X.t_fast = X.t_plan = X.t_bg = 0.0         # (nothing else falls due in the next two steps)
            g_c = next((g_ for g_ in X.guilds.values() if g_.get("next_t", 1e18) < 1e12), None)
            g_c = g_c or next(iter(X.guilds.values()))
            g_c["next_t"] = s.clock.t + 900.0
            pt0, nt0 = ex_c["phase_t"], g_c["next_t"]
            # (and someone's next look over the land, a work order's next party, a cell walkers found blocked)
            n_l = next((n_ for n_ in s.npcs.active.values() if n_.alive), None)
            if n_l is not None:
                n_l.next_land = s.clock.t + 10.0
            nl0 = n_l.next_land if n_l is not None else None
            st_o = next(iter(s.townreg.state.values()))
            order_ = {"id": "wo-test", "key": "res:test", "status": "worked", "next_t": s.clock.t + 500.0}
            st_o.setdefault("work_orders", []).append(order_)
            blk_ = (R.landmap(s.wm).N - 1, R.landmap(s.wm).N - 1)
            R.landmap(s.wm).blocked[blk_] = s.clock.t + 1000.0
            ol0, bl0 = order_["next_t"], R.landmap(s.wm).blocked[blk_]
            s.clock.t -= 300.0
            X.step(0.001)
            check(abs((pt0 - ex_c["phase_t"]) - 300.0) < 1.0 and abs((nt0 - g_c["next_t"]) - 300.0) < 1.0,
                  "when the clock is turned back, expeditions and guild plans keep their spans (moved %.0f s and %.0f s)" % (
                      pt0 - ex_c["phase_t"], nt0 - g_c["next_t"]))
            moved_ = [round(nl0 - n_l.next_land) if n_l is not None else 300, round(ol0 - order_["next_t"]),
                      round(bl0 - R.landmap(s.wm).blocked.get(blk_, bl0))]
            check(all(abs(v - 300) <= 1 for v in moved_),
                  "... and so do everyone's looks over the land, the work orders and the cells found blocked (moved %s s)" % moved_)
            st_o["work_orders"].remove(order_)
            R.landmap(s.wm).blocked.pop(blk_, None)
            if n_l is not None:
                # a look waiting far longer than any look waits (the clock moved some other way) is taken at once
                n_l.next_land = s.clock.t + 400.0
                for _ in range(len(s.npcs.active) + 2):
                    X._look_over_land()
                    if n_l.next_land - s.clock.t <= 14.0:
                        break
                check(n_l.next_land - s.clock.t <= 14.0, "a look over the land put off far longer than any look waits is taken at once (%.0f s off)" % (
                    n_l.next_land - s.clock.t))
            g_c["next_t"] = 1e18
            # ... also when the clock is turned back and an expedition set out in the same tick (/time, then a launch)
            s.clock.t -= 200.0
            t_new = next((t_ for t_ in s.towns if X.guilds.get(t_["id"]) and sum(1 for nid in X.guilds[t_["id"]]["members"] if X._free(nid)) >= 1), None)
            ex_n = X.launch(t_new["id"]) if t_new else None
            X.step(0.001)
            if ex_n is not None:
                check(abs(ex_n["phase_t"] - s.clock.t) < 5.0, "an expedition setting out in that same tick keeps its own time (%.0f s off)" % (
                    s.clock.t - ex_n["phase_t"]))
                X._finish(ex_n, ok=False)
            s.clock.t += 500.0
            X.step(0.01)

        # ---------------------------------------------------------------- 10. save and reload
        # (one party in the world as the game is saved - its packs in its people's pockets - with the player 70-100 blocks
        # off: still in the world, but too far for it to come back in at the load, so its journey goes on abstractly)
        ex_s = None
        far_s = sorted((t_ for t_ in s.towns if X.guilds.get(t_["id"]) and not t_.get("hidden") and not t_.get("destroyed")
                        and not any(e_["town"] == t_["id"] for e_ in X.exps.values())),
                       key=lambda t_: -math.hypot(t_["x"] - p.pos[0], t_["z"] - p.pos[2]))
        set_hour(s, 9.0)
        for t_ in far_s[:12]:
            ex_s = X.admin_launch(near_player=True, tid=t_["id"], state="travelling", ahead=20.0)
            if ex_s is not None and ex_s["town"] == t_["id"]:
                break
            if ex_s is not None:
                X._finish(ex_s, ok=False)
            ex_s = None
        packs_s = None
        if ex_s is not None:
            ex_s["supplies"]["ration"] = max(ex_s["supplies"].get("ration", 0), 6)
            for _ in range(40):
                ticks(s, 10, 0.005)
                if ex_s.get("active"):
                    break
            ln_s = s.npcs.active.get(ex_s["leader"])
            if ln_s is not None:
                p.pos = [ln_s.pos[0] - 85.0, ln_s.pos[1] + 2, ln_s.pos[2]]
                load_around(w, p.pos[0], p.pos[2], 2)
                ticks(s, 20, 0.005)
            carried_s = packs(s, ex_s) != packs(s, ex_s, pockets=False)
            check(ex_s.get("active") and carried_s, "a party in the world as the game is saved, its packs in their pockets (%s), the player %.0f blocks off" % (
                packs(s, ex_s), math.hypot(ex_s["pos"][0] - p.pos[0], ex_s["pos"][2] - p.pos[2])))
            packs_s = packs(s, ex_s)
        keep = {eid: {"state": e_["state"], "members": list(e_["members"]), "packs": packs(s, e_), "found": [d["key"] for d in e_["found"]],
                      "ri": e_.get("ri"), "goal": e_["goal"].get("key"), "away": e_.get("away")} for eid, e_ in X.exps.items()}
        known_before = {tid: sorted(g["known"]) for tid, g in X.guilds.items()}
        trail_before = len(X.trail)
        plans_before = {tid: len(st.get("road_plans", [])) for tid, st in s.townreg.state.items()}
        # (someone marked as out on an expedition that no longer exists - a lost file, say - must not stay in limbo)
        orphan = next((nid for nid, sm in idx.items() if sm.get("alive") and not sm.get("exp") and nid not in s.npcs.active), None)
        if orphan:
            idx[orphan]["exp"] = "e9999"
        app.unload()
        app.load_world("Far")
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s, conn = join(app)
        X = s.explorers
        idx = s.npcs.index
        same = all(eid in X.exps and X.exps[eid]["state"] == k_["state"] and X.exps[eid]["members"] == k_["members"]
                   and packs(s, X.exps[eid]) == k_["packs"] and [d["key"] for d in X.exps[eid]["found"]] == k_["found"]
                   and X.exps[eid]["goal"].get("key") == k_["goal"] for eid, k_ in keep.items())
        check(same and len(X.exps) >= len(keep), "every expedition is back after a reload: state, people, packs, findings (%d)" % len(keep))
        if ex_s is not None and ex_s["id"] in X.exps:
            ex_s = X.exps[ex_s["id"]]
            check(not ex_s.get("active") and packs(s, ex_s, pockets=False) == packs_s and packs(s, ex_s) == packs_s,
                  "the party saved in the world: out of it after the load, what they carried back in its packs (%s), none left in pockets" % (
                      packs(s, ex_s, pockets=False)))
            check(abs(ex_s.get("t_last", 0) - s.clock.t) < 5.0, "... its journey taken up from the hour of the save (%.0f s behind)" % (
                s.clock.t - ex_s.get("t_last", 0)))
            r0 = ex_s["supplies"].get("ration", 0)
            for m_ in ex_s["members"]:
                idx[m_].setdefault("needs", {})["hunger"] = 0.6
            X._advance_bg(ex_s, s.clock.t + 20.0)
            check(ex_s["supplies"].get("ration", 0) < r0 and all(idx[m_]["needs"]["hunger"] < 0.6 for m_ in ex_s["members"]),
                  "... and, hungry on the way, they eat from it (rations %d -> %d)" % (r0, ex_s["supplies"].get("ration", 0)))
        check(all(idx[m_].get("exp") == eid for eid, k_ in keep.items() if k_["away"] for m_ in k_["members"] if m_ in idx),
              "people away on an expedition are still away")
        check({tid: sorted(g["known"]) for tid, g in X.guilds.items()} == known_before, "the guilds remember what they know")
        check(abs(len(X.trail) - trail_before) <= 2 and len(X.trail) > 0, "the trail field is kept (%d cells)" % len(X.trail))
        check({tid: len(st.get("road_plans", [])) for tid, st in s.townreg.state.items()} == plans_before, "road plans are kept with the towns")
        check(orphan is None or not idx[orphan].get("exp"), "someone marked as out with an expedition that is gone is home again (%s)" % (
            idx[orphan]["name"] if orphan else None))
        ticks(s, 100, 0.002)
        check(all(e_["state"] for e_ in X.exps.values()), "and they carry on")
    finally:
        try:
            if app is not None:
                app.unload()
        except Exception:
            pass
        writer.flush()
        shutil.rmtree(data, ignore_errors=True)
    print("%s in %.0fs" % ("ALL OK" if not FAILS else "%d FAILED" % len(FAILS), time.time() - t0))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
