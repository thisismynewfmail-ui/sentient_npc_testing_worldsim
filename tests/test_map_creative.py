"""Creative mode's fast travel anywhere on the map, the map's view and marker, and creative flight (headless,
generation-2 world):

  * your map (survival): the towns you have been to; one you come within sight of goes on it (announced, not visited -
    once), a site of the lost age you come upon too; what you have found is saved with you;
  * the address book: a town, a found site, the marker (as a spot) bookmarked - names and places from the world, the
    spot's name cleaned, a place not on your map refused, a spot once - taken out again, at most BOOKMARKS_MAX, kept
    through a save and reload and sent on joining;
  * destinations: an unvisited town, a hidden town, a site of the lost age, a party of explorers far away and the map
    marker are refused in survival and open in creative mode, where the map lists every site and the hidden town; the
    physical refusals stay in creative (seated, already there, a marker out on open water - and a marker on the water
    near a shore takes you to the shore);
  * every arrival is clean: standable open ground (room to stand, not inside a block, not in water or lava, not on leaves
    or a log, not in a building's footprint, nothing built overhead), a place one can walk away from, the chunks around
    loaded, the browser moved ('correct') and its clock set ('hud'); the people where you arrive wake up (each once,
    nobody inside a wall);
  * a party of explorers far away walks on while you travel and is found where it has got to: its members are brought
    into the world exactly once, on the ground beside their leader, in step with the explorers' endpoint (the live icon),
    you a few steps from them; one camping at night is found at its camp (the fire and bedrolls placed); one travelling
    by day walks on afterwards;
  * time: an ordinary creative journey moves the clock on by exactly the journey; "arrive at once" passes none;
  * the map's view and the marker: set, validated, kept through a save and reload (and sent back on joining), the marker
    cleared again; an older save has neither; a view sent just before the world stops is kept;
  * flight: the input's fly flag counts only in creative mode; no fall damage in creative mode, as before in survival.

    python tests/test_map_creative.py [seed]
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


def load_around(w, x, z, r=2):
    cx, cz = int(x) >> 4, int(z) >> 4
    for dx in range(-r, r + 1):
        for dz in range(-r, r + 1):
            w.request(cx + dx, cz + dz)
    for dx in range(-r, r + 1):
        for dz in range(-r, r + 1):
            w.wait_chunk(cx + dx, cz + dz, 60)


def ticks(s, n, nap=0.002):
    for k in range(n):
        s._tick(0.05)
        if nap and k % 10 == 9:
            time.sleep(nap)


def after(ws, i0, t, phase=None):
    return [m for m in ws.out[i0:] if m.get("t") == t and (phase is None or m.get("phase") == phase)]


def journey(s, conn, to, instant=False, limit=12000):
    """Ask for the journey and run the ticks until it is over: the number of ticks (-1: refused)."""
    s._handle(conn, {"t": "travel", "to": to, "instant": instant or None})
    if not s.travel.busy():
        print("     (refused: %s)" % s.travel.plan(to, instant).get("reason"))
        return -1
    n = 0
    while s.travel.busy() and n < limit:
        s._tick(0.05)
        n += 1
        if n % 4 == 0:
            time.sleep(0.004)
    return n


def ground_ok(s, pos):
    """A clean place to stand: room, not in a block, solid natural ground or a road below (not water, lava, leaves, a log
    or furniture), nothing built overhead, outside every building, the chunks around loaded."""
    from sentient.ai import nav
    from sentient.world import blocks as B
    from sentient.sim import travel as T
    w = s.world
    x, y, z = int(math.floor(pos[0])), int(math.floor(pos[1] + 0.1)), int(math.floor(pos[2]))
    ok = nav.node_ok(w, x, y, z)
    feet, below = w.get(x, y, z), w.get(x, y - 1, z)
    gb = feet if (feet and B.SOLID[feet] and B.SHAPE[feet] in T.GROUND_SHAPES) else below
    loaded = all(w.get_chunk((x >> 4) + dx, (z >> 4) + dz) is not None for dx in (-1, 0, 1) for dz in (-1, 0, 1))
    top = w.surface_y(x, z)
    roofed = any(w.get(x, yy, z) and B.SOLID[w.get(x, yy, z)] and "natural" not in B.BLOCKS[w.get(x, yy, z)]["tags"]
                 for yy in range(y + 2, (top or y) + 1))
    e = s.townreg.building_at(x, z)
    good = (ok is not None and ok[1] >= nav.STAND_H and abs(ok[0] - pos[1]) < 0.3 and not nav.embedded(w, pos) and loaded
            and feet is not None and not (feet and B.IS_LIQUID[feet]) and bool(gb) and not B.IS_LIQUID[gb] and not B.IS_LEAVES[gb]
            and "log" not in B.BLOCKS[gb]["tags"] and B.FURNITURE[gb] is None and not roofed
            and (e is None or e.get("kind") in T.OPEN_KINDS))
    return good, "node %s, feet %s, ground %s, embedded %s, loaded %s, roofed %s, building %s" % (
        ok, B.block_name(feet or 0), B.block_name(gb or 0), bool(nav.embedded(w, pos)), loaded, roofed, e and e.get("kind"))


def arrived_clean(s, ws, i0, what, near=None, within=None):
    """The checks every arrival must pass."""
    p = s.player
    ok, why = ground_ok(s, p.pos)
    check(ok, "%s: a clean place to stand (%s; %s)" % (what, (s.travel.last or {}).get("where"), why))
    check(not s.travel.shut_in(), "%s: ... one can walk away from (no pit, no roof, no closed yard)" % what)
    if near is not None:
        d = math.hypot(p.pos[0] - near[0], p.pos[2] - near[1])
        check(d < within, "%s: ... near the place (%.1f blocks)" % (what, d))
    cor, hud, arr = after(ws, i0, "correct"), after(ws, i0, "hud"), after(ws, i0, "travel", "arrive")
    check(bool(cor) and math.dist(cor[-1]["pos"], p.pos) < 0.01 and bool(arr) and bool(hud) and abs(hud[-1]["clock"]["t"] - s.clock.t) < 0.5,
          "%s: the browser is moved and its clock set ('correct', 'arrive', 'hud')" % what)


def people_awake(s, what):
    """After a few seconds there: the people about have woken, each once, nobody inside a wall."""
    from sentient.ai import nav
    ticks(s, 120, 0.01)
    p = s.player
    near = [n for n in s.npcs.active.values() if n.alive and math.dist(n.pos, p.pos) < 72]
    stuck = [n.name for n in near if not (n.sleeping or n.sitting) and nav.embedded(s.world, n.pos)]
    s._send_entities()
    snap = [m for m in s.app.clients[0]["ws"].out if m.get("t") == "ents"][-1]["list"]
    ids = [e["id"] for e in snap if e.get("type") == "npc"]
    check(bool(near), "%s: the people there woke up (%d about)" % (what, len(near)))
    check(not stuck and len(ids) == len(set(ids)), "%s: ... each of them once, nobody inside a wall (%s)" % (what, stuck[:3]))


def wild_unfolded(s, what):
    """After a few seconds out in the open: the wild animals folded away about the place are back in the world."""
    from sentient.world import fauna as FA
    ticks(s, 100, 0.01)
    cm = s.creatures
    p = s.player
    season = s.clock.season
    folded = []
    for h in cm.eco.groups.values():
        if h.dormant is None or h.away or FA.season_mode(h.species, season) == "away":
            continue
        spots = [r.get("pos") or h.home for r in h.dormant] or [h.home]
        if min(math.hypot(q[0] - p.pos[0], q[2] - p.pos[2]) for q in spots) < 40 and \
                s.world.get_chunk(int(spots[0][0]) >> 4, int(spots[0][2]) >> 4) is not None:
            folded.append(h.species)
    live = sum(1 for c in cm.items.values() if c.alive and c.herd is not None and math.dist(c.pos, p.pos) < 96)
    check(not folded, "%s: the wild animals about are back in the world (%d live within 96 m; still folded: %s)" % (what, live, folded))


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1234
    from sentient.app import App
    from sentient.ai import nav
    from sentient.world import blocks as B
    from sentient.persist import writer
    from sentient.sim import travel as T
    from sentient.sim import explorers as XP
    from sentient.sim.player import Player
    from sentient.sim.clock import DAY_SECONDS
    data = tempfile.mkdtemp(prefix="mapcreative_")
    t_start = time.time()
    app = None
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Creative", "seed": seed, "size": 2048, "party": False})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        check(not app.job.get("error"), "a generation-2 world is made (%s)" % app.job.get("error"))
        s = app.session
        s.stop()
        ws = FakeWS()
        conn = app.connect(ws)
        s._handle(conn, {"t": "join"})
        p = s.player
        X = s.explorers
        load_around(s.world, p.pos[0], p.pos[2], 2)
        for g in X.guilds.values():
            g["next_t"] = 1e18                         # nobody sets off by themselves (they are sent below)
        s.clock.t = ((3 + 9.0 / 24.0) - 0.25) * DAY_SECONDS      # day 3, 09:00
        ticks(s, 40)
        home = s.town_by_id[s.meta["start_town"]]
        known = [t for t in s.towns if s.town_known(t) and t is not home and not t["destroyed"]]
        known.sort(key=lambda t: math.hypot(t["x"] - home["x"], t["z"] - home["z"]))
        unvisited = known[min(len(known) - 1, 3)]
        hidden = next((t for t in s.towns if t.get("hidden") and not s.town_known(t)), None)
        pois = list(getattr(s.wm, "pois", None) or [])
        site = max(pois, key=lambda q: math.hypot(q["x"] - p.pos[0], q["z"] - p.pos[2])) if pois else None
        print("home %s; unvisited %s; hidden %s; site %s; %d sites" % (home["name"], unvisited["name"], hidden and hidden["name"],
                                                                        site and site.get("name"), len(pois)))
        # two parties far away from here, out on the land: one will walk on by day, one will camp at night
        far_towns = sorted((t for t in s.towns if t["id"] in X.guilds and not t["destroyed"] and not t.get("hidden")),
                           key=lambda t: -math.hypot(t["x"] - p.pos[0], t["z"] - p.pos[2]))
        exps = []
        for t in far_towns:
            ex = X.admin_launch(near_player=False, tid=t["id"], state="travelling")
            if ex is not None and ex["town"] == t["id"]:
                ex["t_last"] = s.clock.t - 160.0         # (three game hours on the road already)
                X._advance_bg(ex, s.clock.t)
                if ex.get("away") and ex["state"] in XP.AWAY and math.hypot(ex["pos"][0] - p.pos[0], ex["pos"][2] - p.pos[2]) > 300:
                    exps.append(ex)
            if len(exps) >= 2:
                break
        check(len(exps) >= 2, "two parties of explorers are out on the land far away (%s)" % [(e["id"], e["state"], [round(v) for v in e["pos"]])
                                                                                          for e in exps])

        # ------------------------------------------------------------------ 1. survival: only visited towns
        i0 = len(ws.out)
        s._handle(conn, {"t": "map_marker", "x": p.pos[0] + 140.0, "z": p.pos[2] + 25.0})
        mk = p.marker
        check(mk is not None and abs(mk["x"] - (p.pos[0] + 140.0)) < 0.2 and mk.get("y") is not None and after(ws, i0, "marker"),
              "a right-click on the map sets the marker (with the ground's height by the map: %s) and every client hears of it" % mk)
        r = s.travel.plan(unvisited["id"])
        check(not r["ok"] and "haven't been" in (r["reason"] or ""), "survival: an unvisited town is refused (%r)" % r["reason"])
        check(not s.travel.plan(unvisited["id"], instant=True)["instant"], "survival: there is no arriving at once")
        if site:
            r = s.travel.plan("site:" + site["id"])
            check(not r["ok"] and "creative" in (r["reason"] or ""), "survival: a site of the lost age is refused (%r)" % r["reason"])
        if exps:
            r = s.travel.plan("exp:" + exps[0]["id"])
            check(not r["ok"] and "creative" in (r["reason"] or ""), "survival: a party of explorers is refused (%r)" % r["reason"])
        r = s.travel.plan("marker")
        check(not r["ok"] and "creative" in (r["reason"] or ""), "survival: the marker is refused (%r)" % r["reason"])
        if hidden:
            r = s.travel.plan(hidden["id"])
            check(not r["ok"] and "no such place" in (r["reason"] or ""), "survival: a hidden town nobody has found is unknown (%r)" % r["reason"])
        code, tr, _ = s.http_get("travel", {})
        check(code == 200 and tr["creative"] is False and not any(q.get("hidden") for q in tr["places"])
              and not any(q["kind"] == "site" for q in tr["places"]), "survival: the map lists no unfound site and no hidden town")
        # a site found by explorers is shown in survival too
        if site:
            g0 = next(iter(X.guilds.values()))
            g0.setdefault("known", {})["site:" + site["id"]] = {"kind": "site", "name": site.get("name"), "x": site["x"], "z": site["z"]}
            code, tr, _ = s.http_get("travel", {})
            check(any(q["id"] == "site:" + site["id"] for q in tr["places"]), "survival: a site explorers have found is on the map")
            g0["known"].pop("site:" + site["id"], None)

        # ------------------------------------------------------------------ 1b. your map: what you have found yourself
        s.travel.look_about()
        code, tr, _ = s.http_get("travel", {})
        disc = set(tr.get("discovered") or [])
        far = next((t for t in known if t["id"] not in disc), None)
        check(home["id"] in disc and set(tr["visited"]) <= disc and far is not None,
              "survival: your map has the towns you have been to (%s) - not every town (%d of %d known)" % (home["name"], len(disc), len(known) + 1))
        pos0 = list(p.pos)
        if far is not None:
            # within sight of a town you have never been near - outside it: on your map, announced; not visited
            ang = math.atan2(pos0[2] - far["z"], pos0[0] - far["x"])
            dd = far["r"] + T.SIGHT_TOWN * 0.5
            p.pos = [far["x"] + math.cos(ang) * dd, pos0[1], far["z"] + math.sin(ang) * dd]
            i0 = len(ws.out)
            new = s.travel.look_about()
            code, tr, _ = s.http_get("travel", {})
            said = [m.get("text") for m in after(ws, i0, "notify") if m.get("kind") == "discovery" and far["name"] in (m.get("text") or "")]
            check(far in new and far["id"] in tr["discovered"] and far["id"] not in tr["visited"] and said and after(ws, i0, "map_found"),
                  "survival: come within sight of %s (%d blocks from its edge) and it is on your map, announced (%r) - not visited"
                  % (far["name"], dd - far["r"], said[:1]))
            i0 = len(ws.out)
            check(far not in s.travel.look_about() and not after(ws, i0, "notify"), "... once")
        if site:
            # a site of the lost age you come upon yourself (nobody has found it): on your map, announced
            key = "site:" + site["id"]
            p.pos = [site["x"] + T.SIGHT_SITE * 0.5, pos0[1], site["z"]]
            i0 = len(ws.out)
            s.travel.look_about()
            code, tr, _ = s.http_get("travel", {})
            check(key in (p.found_sites or []) and any(q["id"] == key for q in tr["places"])
                  and any(m.get("kind") == "discovery" for m in after(ws, i0, "notify")),
                  "survival: a site of the lost age you come upon yourself is on your map (%s), announced" % T.site_name(site))
        p.pos = pos0
        back = Player.from_json(p.to_json())
        check(set(back.discovered or []) == set(p.discovered or []) and set(back.found_sites or []) == set(p.found_sites or []) and back.discovered,
              "... what you have found is saved with you (%d towns, %d sites)" % (len(p.discovered or []), len(p.found_sites or [])))
        old = Player.from_json({"id": "player", "name": "Old", "pos": [1, 70, 1], "visited": [home["id"]]})
        check(old.discovered is None and old.found_sites is None and old.visited == [home["id"]],
              "... a save from before has only its visited towns (the first look about fills the rest in, quietly)")

        # ------------------------------------------------------------------ 1c. the address book
        from sentient.sim.player import clean_bookmarks, BOOKMARKS_MAX
        for b in list(p.bookmarks or []):
            s._handle(conn, {"t": "map_bookmark", "remove": b["id"]})
        i0 = len(ws.out)
        s._handle(conn, {"t": "map_bookmark", "add": home["id"], "name": "not this name"})
        heard = after(ws, i0, "bookmarks")
        b0 = (p.bookmarks or [{}])[0]
        check(b0.get("id") == home["id"] and b0.get("kind") == "town" and b0.get("name") == home["name"] and b0.get("sub") == home["type"]
              and abs(b0.get("x", 0) - home["x"]) < 0.1 and heard and heard[-1]["list"][0]["id"] == home["id"],
              "the address book: your town bookmarked - its name and place from the world, not the message - and every client hears of it (%s)" % b0)
        n0 = len(p.bookmarks)
        unseen = next((t for t in known if t["id"] not in s.travel.discovered()), None)
        unfound = next((q for q in pois if "site:" + str(q.get("id")) not in s.travel.found_sites()), None)
        for bad in ["no-such-place", "site:nothing", unseen and unseen["id"], unfound and "site:" + str(unfound["id"])]:
            if bad:
                s._handle(conn, {"t": "map_bookmark", "add": bad})
        check(len(p.bookmarks) == n0, "... in survival a town you have not seen, a site not found, or no place at all is not bookmarked (%d)" % len(p.bookmarks))
        mk0 = dict(p.marker) if p.marker else None
        s._handle(conn, {"t": "map_marker", "x": p.pos[0] + 60.0, "z": p.pos[2] + 40.0})
        s._handle(conn, {"t": "map_bookmark", "add": "marker", "name": "  Old\x00 well \n by the ford  "})
        sp = p.bookmarks[0]
        check(sp["kind"] == "spot" and sp["name"] == "Old well by the ford" and abs(sp["x"] - p.marker["x"]) < 0.01 and abs(sp["z"] - p.marker["z"]) < 0.01,
              "... the marker kept as a spot of its own, its name cleaned (%r)" % sp["name"])
        s._handle(conn, {"t": "map_bookmark", "add": "marker", "name": "The old well"})
        spots = [b for b in p.bookmarks if b["kind"] == "spot"]
        check(len(spots) == 1 and spots[0]["name"] == "The old well" and p.bookmarks[0]["kind"] == "spot",
              "... the same spot again is still one bookmark (renamed, newest first)")
        if site:
            s._handle(conn, {"t": "map_bookmark", "add": "site:" + site["id"]})
            check(p.bookmarks[0]["id"] == "site:" + site["id"] and p.bookmarks[0]["kind"] == "site" and p.bookmarks[0]["sub"] == site.get("kind"),
                  "... a site you have found, bookmarked (%s)" % p.bookmarks[0]["name"])
        s._handle(conn, {"t": "map_bookmark", "remove": home["id"]})
        check(not any(b["id"] == home["id"] for b in p.bookmarks), "... and taken out again")
        s._handle(conn, {"t": "map_bookmark", "add": home["id"]})
        if mk0:
            s._handle(conn, {"t": "map_marker", "x": mk0["x"], "z": mk0["z"]})
        junk = [{"id": "t%d" % i, "kind": "town", "name": "T%d" % i, "x": i, "z": i} for i in range(60)]
        junk += [{"id": "x", "kind": "castle", "x": 1, "z": 1}, {"id": "y", "kind": "town", "x": "far", "z": 2}, "junk", {"id": "t3", "kind": "town", "x": 3, "z": 3}]
        cb = clean_bookmarks(junk)
        check(len(cb) == BOOKMARKS_MAX and len({b["id"] for b in cb}) == BOOKMARKS_MAX and clean_bookmarks("junk") == [],
              "... at most %d kept, damaged entries and repeats dropped from a save" % BOOKMARKS_MAX)
        code, tr, _ = s.http_get("travel", {})
        book_keep = [dict(b) for b in p.bookmarks]
        check(tr.get("bookmarks") == p.bookmarks and len(book_keep) >= 2, "... GET /api/travel lists the book (%d)" % len(book_keep))

        # ------------------------------------------------------------------ 2. creative: everything is open
        s._handle(conn, {"t": "creative", "on": True})
        check(p.gamemode == "creative", "F4: creative mode")
        code, tr, _ = s.http_get("travel", {})
        n_sites = sum(1 for q in tr["places"] if q["kind"] == "site")
        check(tr["creative"] and n_sites == len(pois) and (hidden is None or any(q["id"] == hidden["id"] for q in tr["places"])),
              "creative: the map lists every site of the lost age (%d) and the hidden town" % n_sites)
        plans = {"town": s.travel.plan(unvisited["id"]), "marker": s.travel.plan("marker")}
        if hidden:
            plans["hidden"] = s.travel.plan(hidden["id"])
        if site:
            plans["site"] = s.travel.plan("site:" + site["id"])
        for ex in exps:
            plans[ex["id"]] = s.travel.plan("exp:" + ex["id"])
        check(all(pl["ok"] for pl in plans.values()), "creative: an unvisited town, the hidden town, a site, both parties and the marker are open (%s)" %
              {k: pl.get("reason") for k, pl in plans.items() if not pl["ok"]})
        check(all(pl["dur"] > 0 and pl["creative"] for pl in plans.values()), "creative: ... and each journey takes its time (%s)" %
              {k: pl.get("label") for k, pl in plans.items()})
        pi = s.travel.plan(unvisited["id"], instant=True)
        check(pi["ok"] and pi["instant"] and pi["dur"] == 0 and pi["label"] == "at once", "creative: 'arrive at once' takes no time (%s)" % pi["label"])
        p.sitting = {"pos": list(p.pos)}
        check("Get up" in (s.travel.plan(unvisited["id"])["reason"] or ""), "creative keeps the physical refusals: seated")
        p.sitting = None
        p.body.parts["l_shin"]["bleed"] = 2.0
        s.creatures.add("skeleton", [p.pos[0] + 4, p.pos[1], p.pos[2]])
        s.creatures._grid_tick = -1
        r = s.travel.plan(unvisited["id"])
        check(r["ok"], "creative skips the survival ones: bleeding, danger close by (%r)" % r["reason"])
        p.body.parts["l_shin"]["bleed"] = 0.0
        for cid, c in list(s.creatures.items.items()):
            if c.hostile:
                s.creatures.items.pop(cid, None)
        s.creatures._grid_tick = -1
        r = s.travel.plan(home["id"])
        check(not r["ok"] and "already in" in (r["reason"] or ""), "creative: already there (%r)" % r["reason"])
        # the marker out on open water, and on the water near a shore
        lm = T.R.landmap(s.wm)
        sea = shore = None
        for gz in range(48, s.wm.size - 48, 64):
            for gx in range(48, s.wm.size - 48, 64):
                if lm.is_water(gx, gz):
                    land = s.travel._shore(gx, gz)
                    if land is None and sea is None:
                        sea = (gx, gz)
                    elif land is not None and shore is None and math.hypot(land[0] - gx, land[1] - gz) >= 16:
                        shore = (gx, gz)
        if sea:
            s._handle(conn, {"t": "map_marker", "x": sea[0], "z": sea[1]})
            r = s.travel.plan("marker")
            check(not r["ok"] and "nowhere to stand" in (r["reason"] or ""), "creative: a marker on open water: nowhere to stand (%r)" % r["reason"])
        else:
            print("     (no open water far from any shore in this world)")
        if shore:
            s._handle(conn, {"t": "map_marker", "x": shore[0], "z": shore[1]})
            r = s.travel.plan("marker")
            check(r["ok"] and "shore" in (r["arrival"] or ""), "creative: a marker on the water near a shore takes you to the shore (%s)" % r["arrival"])

        # ------------------------------------------------------------------ 3. to an unvisited town (time passes)
        pl = s.travel.plan(unvisited["id"])
        c0, i0 = s.clock.t, len(ws.out)
        n = journey(s, conn, unvisited["id"])
        check(n > 0 and s.travel.last and s.travel.last["to"] == unvisited["id"], "creative: the journey to %s, never visited, is made (%d ticks)" % (
            unvisited["name"], n))
        check(abs((s.clock.t - c0) - pl["dur"]) < 0.01, "... the clock moved on by exactly the journey (%.1f of %.1f s, %s)" % (
            s.clock.t - c0, pl["dur"], pl["label"]))
        arrived_clean(s, ws, i0, unvisited["name"], (s.travel.centre(unvisited)["x"], s.travel.centre(unvisited)["z"]), 26)
        check(unvisited["id"] in s.travel.visited(), "... and it is visited now")
        people_awake(s, unvisited["name"])

        # ------------------------------------------------------------------ 4. to the hidden town, at once
        if hidden:
            c0, i0 = s.clock.t, len(ws.out)
            n = journey(s, conn, hidden["id"], instant=True)
            check(n > 0 and s.travel.last and s.travel.last["to"] == hidden["id"] and s.travel.last["instant"],
                  "creative: to the hidden town %s, arriving at once (%d ticks)" % (hidden["name"], n))
            check(abs(s.clock.t - c0) < 0.01, "... no time passed (%.2f s)" % (s.clock.t - c0))
            arrived_clean(s, ws, i0, hidden["name"], (s.travel.centre(hidden)["x"], s.travel.centre(hidden)["z"]), 26)
            people_awake(s, hidden["name"])
            ticks(s, 220, 0.004)
            check(s.town_known(hidden) and hidden["id"] in s.travel.visited(), "... being there finds it (and marks it visited)")

        # ------------------------------------------------------------------ 5. to a site of the lost age
        if site:
            pl = s.travel.plan("site:" + site["id"])
            c0, i0 = s.clock.t, len(ws.out)
            n = journey(s, conn, "site:" + site["id"])
            check(n > 0 and s.travel.last and s.travel.last["dest"] == "site", "creative: to %s, a site of the lost age (%d ticks, %s)" % (
                site.get("name"), n, pl["label"]))
            check(abs((s.clock.t - c0) - pl["dur"]) < 0.01, "... the clock moved on by the journey (%s)" % pl["label"])
            arrived_clean(s, ws, i0, "the site", (site["x"], site["z"]), 40)
            r = s.travel.plan("site:" + site["id"])
            check(not r["ok"] and "already at" in (r["reason"] or ""), "... and once there, already there (%r)" % r["reason"])
            wild_unfolded(s, "the site")

        # ------------------------------------------------------------------ 6. to a party of explorers walking by day
        def party_checks(ex, what, mat0):
            members = list(ex["members"])
            act = [s.npcs.active.get(nid) for nid in members]
            check(ex.get("active") and all(a is not None for a in act), "%s: its members are in the world (%d)" % (what, len(members)))
            check(X.stats["materialized"] == mat0 + 1, "%s: ... brought in exactly once (materialized %d -> %d)" % (what, mat0, X.stats["materialized"]))
            s._send_entities()
            snap = [m for m in ws.out if m.get("t") == "ents"][-1]["list"]
            ids = [e["id"] for e in snap]
            check(all(ids.count(nid) == 1 for nid in members), "%s: ... each of them once in what the browser is sent" % what)
            ln = s.npcs.active.get(ex["leader"])
            bad = []
            for a in act:
                if a is None:
                    continue
                x_, y_, z_ = int(math.floor(a.pos[0])), int(math.floor(a.pos[1] + 0.1)), int(math.floor(a.pos[2]))
                gb = s.world.get(x_, y_ - 1, z_)
                if nav.embedded(s.world, a.pos) or not gb or B.IS_LEAVES[gb] or B.IS_LIQUID[gb] or "log" in B.BLOCKS[gb]["tags"] or \
                        (ln is not None and math.dist(a.pos, ln.pos) > 9.0):
                    bad.append((a.name, B.block_name(gb or 0), round(math.dist(a.pos, ln.pos), 1) if ln else None))
            check(not bad, "%s: ... on the ground beside their leader - not in a wall, a tree or the water (%s)" % (what, bad))
            away = {e["id"]: e for e in s.travel.explorers_away()["list"]}
            e = away.get(ex["id"])
            check(e is not None and ln is not None and math.hypot(e["pos"][0] - ln.pos[0], e["pos"][1] - ln.pos[2]) < 0.5,
                  "%s: ... in step with the live icon on the map (%s)" % (what, e and e["pos"]))
            d = math.dist(p.pos, ln.pos) if ln else 99
            check(2.5 <= d < 24, "%s: you stand a few steps from them (%.1f m)" % (what, d))

        if exps:
            ex = exps[0]
            s.clock.t = T.next_hour(s.clock.t, 8.0)              # (the next morning: a whole day's walking ahead of them)
            for e_ in exps:
                X._advance_bg(e_, s.clock.t)
            if not (ex.get("away") and ex["state"] in XP.AWAY):
                print("     (the first party went home overnight: %s)" % ex["state"])
                exps = [e_ for e_ in exps if e_.get("away") and e_["state"] in XP.AWAY]
        if exps:
            ex = exps[0]
            if ex["state"] == "camping":
                X.break_camp(ex)
                X.force_state(ex, "travelling")
            pos0 = list(ex["pos"])
            mat0 = X.stats["materialized"]
            pl = s.travel.plan("exp:" + ex["id"])
            c0, i0 = s.clock.t, len(ws.out)
            n = journey(s, conn, "exp:" + ex["id"])
            check(n > 0 and s.travel.last and s.travel.last["dest"] == "exp", "creative: to %s (%d ticks, %s)" % (pl["to"]["name"], n, pl["label"]))
            check(abs((s.clock.t - c0) - pl["dur"]) < 0.01, "... the clock moved on by the journey")
            moved = math.hypot(ex["pos"][0] - pos0[0], ex["pos"][2] - pos0[2])
            check(ex["state"] not in ("travelling", "returning") or moved > 5, "... they walked on while you travelled and you found them there (%.0f blocks on)" % moved)
            arrived_clean(s, ws, i0, "the party")
            party_checks(ex, "the party walking by day", mat0)
            ln = s.npcs.active.get(ex["leader"])
            lp, ri0 = (list(ln.pos) if ln else None), ex.get("ri", 1)
            wild_unfolded(s, "the party")
            ticks(s, 400, 0.01)
            ln = s.npcs.active.get(ex["leader"])
            if ex["state"] in ("travelling", "returning") and lp and ln:
                check(math.dist(ln.pos, lp) > 1.0 or ex.get("ri", 1) > ri0, "... and they go on with their journey (%.1f m in 25 s)" % math.dist(ln.pos, lp))
            else:
                print("     (the party is %s now: not walking to check)" % ex["state"])

        # ------------------------------------------------------------------ 7. to a party camping at night, at once
        # (sent out now from a town far from here, and on the road since the afternoon: at nightfall they make camp)
        s.clock.t = T.next_hour(s.clock.t, 21.5)
        ex = None
        for t in far_towns:
            if math.hypot(t["x"] - p.pos[0], t["z"] - p.pos[2]) < 400:
                continue
            ex = X.admin_launch(near_player=False, tid=t["id"], state="travelling")
            if ex is not None and ex["town"] == t["id"]:
                ex["t_last"] = s.clock.t - 160.0
                X._advance_bg(ex, s.clock.t)
                if ex.get("away") and ex["state"] in XP.AWAY:
                    break
            ex = None
        check(ex is not None, "a party far away is on the road at nightfall (%s)" % ("%s, %s" % (ex["id"], ex["state"]) if ex else None))
        if ex is not None:
            if ex["state"] != "camping":
                X.force_state(ex, "camping")
            mat0 = X.stats["materialized"]
            i0 = len(ws.out)
            n = journey(s, conn, "exp:" + ex["id"], instant=True)
            check(n > 0 and s.travel.last and s.travel.last["dest"] == "exp", "creative: at once to a party camping for the night (%d ticks)" % n)
            arrived_clean(s, ws, i0, "the camp")
            party_checks(ex, "the camping party", mat0)
            camp = ex.get("camp") or {}
            fire = camp.get("fire")
            check(camp.get("placed") and fire and s.world.get(*fire) == B.CAMPFIRE,
                  "... with their camp: the fire laid (%s) and %d bedrolls" % (fire, len(camp.get("beds") or [])))
            if fire:
                check(math.dist(p.pos, [fire[0] + 0.5, fire[1], fire[2] + 0.5]) >= 2.5, "... you are not set down in their fire")
                inside = [n_.name for n_ in (s.npcs.active.get(nid) for nid in ex["members"]) if n_ is not None and
                          (int(math.floor(n_.pos[0])), int(math.floor(n_.pos[2]))) == (fire[0], fire[2]) and abs(n_.pos[1] - fire[1]) < 2]
                check(not inside, "... and none of them stands in it (it once went into the leader's own spot: %s)" % inside)

        # ------------------------------------------------------------------ 8. to the marker
        mx, mz = None, None
        if site:
            for k in range(16):
                a = k * math.pi / 8
                qx, qz = site["x"] + math.cos(a) * 70, site["z"] + math.sin(a) * 70
                if not lm.is_water(qx, qz) and s.townreg.town_at(qx, qz) is None:
                    mx, mz = qx, qz
                    break
        if mx is not None:
            s._handle(conn, {"t": "map_marker", "x": mx, "z": mz})
            i0 = len(ws.out)
            n = journey(s, conn, "marker", instant=True)
            check(n > 0 and s.travel.last and s.travel.last["dest"] == "marker", "creative: to the marker (%d ticks)" % n)
            arrived_clean(s, ws, i0, "the marker", (mx, mz), 16)
            r = s.travel.plan("marker")
            check(not r["ok"] and "already at your marker" in (r["reason"] or ""), "... already there now (%r)" % r["reason"])

        # ------------------------------------------------------------------ 9. the map's view and marker kept
        s._handle(conn, {"t": "map_view", "cx": 1000.55, "cz": 900.25, "scale": 1.7})
        check(p.map_view == {"cx": 1000.6, "cz": 900.2, "scale": 1.7} or p.map_view == {"cx": 1000.5, "cz": 900.2, "scale": 1.7},
              "the map's view is kept with the player (%s)" % p.map_view)
        s._handle(conn, {"t": "map_view", "cx": "far", "cz": None, "scale": 2})
        check(p.map_view and p.map_view["scale"] == 1.7, "... and nonsense is not (%s)" % p.map_view)
        s._handle(conn, {"t": "map_view", "cx": 10, "cz": 10, "scale": 500})
        check(p.map_view["scale"] == 8.0, "... a zoom out of bounds is kept within them (%s)" % p.map_view["scale"])
        s._handle(conn, {"t": "map_view", "cx": 1000.5, "cz": 900.25, "scale": 1.7})
        s._handle(conn, {"t": "map_marker", "x": 777.7, "z": 888.8})
        view, mark = dict(p.map_view), dict(p.marker)
        s.save()
        writer.flush()
        with open(os.path.join(s.dir, "player.json"), encoding="utf-8") as f:
            pj = json.load(f)
        check(pj.get("map_view") == view and pj.get("marker") == mark, "the view and the marker are saved in player.json (%s, %s)" % (
            pj.get("map_view"), pj.get("marker")))
        # a view sent as the map closed, just before the world stops ("Save & quit")
        s.on_message(conn, {"t": "map_view", "cx": 1234.5, "cz": 432.1, "scale": 0.9})
        s.on_message(conn, {"t": "chat", "text": "(a message that waits)"})
        s.stop()
        check(p.map_view == {"cx": 1234.5, "cz": 432.1, "scale": 0.9}, "a view sent just before the world stops is kept (%s)" % p.map_view)
        check(s.inbox.qsize() == 1, "... and the other messages still wait in the inbox (%d)" % s.inbox.qsize())
        view = dict(p.map_view)
        dirname = os.path.basename(s.dir)
        app.disconnect(conn)
        app.load_world(dirname)
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s = app.session
        s.stop()
        p = s.player
        check(p.map_view == view and p.marker == mark, "after Save & quit and loading the world again: the same view and marker (%s, %s)" % (
            p.map_view, p.marker))
        check(p.gamemode == "creative" and not p.flying, "... creative mode kept, flight not (a reload starts on your feet)")
        check(p.bookmarks == book_keep, "... and the address book as it was (%d places)" % len(p.bookmarks))
        ws = FakeWS()
        conn = app.connect(ws)
        s._handle(conn, {"t": "join"})
        ms = [m for m in ws.out if m.get("t") == "map_state"]
        check(bool(ms) and ms[-1]["view"] == view and ms[-1]["marker"] == mark and ms[-1].get("bookmarks") == book_keep,
              "... and they are sent to the browser on joining ('map_state'), the address book with them")
        code, tr, _ = s.http_get("travel", {})
        check(tr.get("view") == view and tr.get("marker") == mark, "... and with GET /api/travel")
        i0 = len(ws.out)
        s._handle(conn, {"t": "map_marker", "clear": True})
        check(p.marker is None and any(m.get("marker") is None for m in after(ws, i0, "marker")), "a right-click again takes the marker away")
        old = Player.from_json({"id": "player", "name": "Old", "pos": [1, 70, 1]})
        check(old.map_view is None and old.marker is None, "an older save (no view, no marker) loads: the map opens on you, no marker")
        bad = Player.from_json({"id": "player", "name": "Odd", "map_view": {"cx": "x"}, "marker": [1, 2]})
        check(bad.map_view is None and bad.marker is None, "... and damaged values are dropped")

        # ------------------------------------------------------------------ 10. flight and falls
        load_around(s.world, p.pos[0], p.pos[2], 1)
        pos = list(p.pos)
        s._handle(conn, {"t": "input", "p": pos, "yaw": 0, "fly": True, "ground": False})
        check(p.flying, "creative: the browser's double-press of Space flies (the input's fly flag counts)")
        h0 = p.body.health()
        i0 = len(ws.out)
        s._handle(conn, {"t": "input", "p": pos, "yaw": 0, "fall": 22.0, "ground": True})
        check(p.body.health() >= h0 - 1e-6 and not any("land hard" in (m.get("text") or "") for m in after(ws, i0, "notify")),
              "creative: a flight ended in mid-air and a long fall never hurt")
        s._handle(conn, {"t": "input", "p": pos, "yaw": 0, "fly": True, "ground": False})
        s._handle(conn, {"t": "creative", "on": False})
        check(p.gamemode == "survival" and not p.flying, "leaving creative mode lands you")
        s._handle(conn, {"t": "input", "p": pos, "yaw": 0, "fly": True, "ground": False})
        check(not p.flying, "survival: the fly flag counts for nothing")
        h0 = p.body.health()
        i0 = len(ws.out)
        s._handle(conn, {"t": "input", "p": pos, "yaw": 0, "fall": 12.0, "ground": True})
        check(p.body.health() < h0 and any("land hard" in (m.get("text") or "") for m in after(ws, i0, "notify")),
              "survival: a long fall still hurts (%.2f -> %.2f)" % (h0, p.body.health()))
    finally:
        try:
            if app is not None:
                app.unload()
        except Exception as e:
            print("unload:", e)
        shutil.rmtree(data, ignore_errors=True)
    print("\n%d failure(s) in %.0f s" % (len(FAILS), time.time() - t_start))
    for f in FAILS:
        print("  FAIL", f)
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
