"""Generation-2 worlds: their history, their hidden peoples and the sites of the lost age.

    python tests/test_world_v2.py [seed] [size]          (default 1234 2048; under a minute)

History (no server needed):
  * two to four precursor civilizations ruled one after another before the chronicle, every year positive and the
    chronicle in order; the last of them left heirs - the hidden Elder Remnant;
  * the hidden towns sit in remote valleys, belong to a civilization no one has met, have no roads, and everything
    the chronicle says about them is marked secret;
  * every civilization has a stance toward every other; trade routes join friendly realms and capitals to their towns;
  * every ancient site has a name, a builder, a legend and a relic; towns have heard rumors of the sites near them;
  * the history survives a save and reload (version 2 is restored as version 2).

Session (a real world is created and played headless):
  * the hidden towns are not on the map, in the town list or in the news, and nobody starts there;
  * walking into one discovers it: it appears on the map, the news says so, and the discovery survives a reload.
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


def history_checks(seed, size):
    from sentient.world.genesis import create_world
    from sentient.world.history import START_YEAR
    from sentient.world.history2 import History2
    t0 = time.time()
    told = []
    wm, hist, _ = create_world(seed, size, progress=lambda l, f: told.append((f, l)))
    print("world %d (%d blocks) in %.1fs: %d towns, %d sites of the lost age" % (seed, size, time.time() - t0, len(hist.towns), len(wm.pois)))
    check(isinstance(hist, History2), "a version-2 world writes a version-2 history")
    fr = [f for f, _ in told]
    check(all(fr[i] <= fr[i + 1] + 1e-9 for i in range(len(fr) - 1)) and fr[-1] == 1.0, "genesis progress only ever moves forward")
    check(sum(1 for _, l in told if l.startswith("Year ")) >= 5, "the chronicle is told as it is written (%d lines)"
          % sum(1 for _, l in told if l.startswith("Year ")))

    pcs = hist.precursors
    check(2 <= len(pcs) <= 4, "%d precursor civilizations" % len(pcs))
    check(all(p["start"] > 0 and p["start"] < p["end"] < START_YEAR for p in pcs), "their eras are dated before the chronicle")
    check(all(pcs[i]["end"] <= pcs[i + 1]["start"] for i in range(len(pcs) - 1)), "one rose after another fell")
    ys = [e["y"] for e in hist.events]
    check(all(ys[i] <= ys[i + 1] for i in range(len(ys) - 1)), "the chronicle is in order of years")

    hidden_civs = [c for c in hist.civs if c.get("hidden")]
    hidden = [t for t in hist.towns if t.get("hidden")]
    check(len(hidden_civs) == 1 and hidden_civs[0]["culture"] == "elder", "one hidden people, the Elder Remnant")
    check(len(hidden) >= 1 and all(t["culture"] == "elder" and t["civ"] == hidden_civs[0]["id"] for t in hidden),
          "%d hidden town(s) of theirs" % len(hidden))
    check(pcs[-1]["heirs"] == hidden_civs[0]["id"], "they are heirs of the last precursor")
    others = [c for c in hist.civs if not c.get("hidden")]
    check(all(hist.stance(c["id"], hidden_civs[0]["id"]) == "unknown" for c in others), "no other people knows of them")
    hid_ids = {t["id"] for t in hidden}
    leak = [e for e in hist.events if (set(e["towns"]) & hid_ids or hidden_civs[0]["id"] in e["civs"]) and not e.get("secret")]
    check(not leak, "everything the chronicle says of them is secret (%d leaks)" % len(leak))
    sites = wm.sites
    check(all(sites[t["site"]]["remote"] >= max(0.2, sorted(s["remote"] for s in sites)[len(sites) // 2]) for t in hidden),
          "their towns are among the most remote sites")
    near_road = 0
    for t in hidden:
        for r in wm.roads:
            if any(math.hypot(px - t["x"], pz - t["z"]) < t["r"] for px, pz in r["pts"][::2]):
                near_road += 1
    check(near_road == 0, "no road leads to a hidden town")

    for c in others:
        st = c.get("stances", {})
        if set(st) != {o["id"] for o in hist.civs if o is not c}:
            check(False, "%s has a stance toward every other people" % c["name"])
            break
    else:
        check(True, "every people has a stance toward every other")
    routes = hist.trade_routes
    ok = True
    for rt in routes:
        a, b = hist.towns[int(rt["a"][1:])], hist.towns[int(rt["b"][1:])]
        if a["destroyed"] or b["destroyed"] or a.get("hidden") or b.get("hidden") or not rt["goods_ab"] or not rt["goods_ba"]:
            ok = False
        if rt["kind"] == "foreign" and hist.stance(rt["civs"][0], rt["civs"][1]) not in ("allied", "friendly"):
            ok = False
    check(routes and ok, "%d trade routes between living towns of friendly peoples, carrying goods" % len(routes))

    pois = wm.pois
    check(all(p.get("name") and p.get("builder") and p.get("legend") and p.get("relic") for p in pois),
          "every ancient site has a name, a builder, a legend and a relic")
    from sentient.items import items as I
    check(all(p["relic"] in I.ITEMS for p in pois), "every relic is a real item")
    told_of = [r for t in hist.towns for r in t.get("rumors", [])]
    check(len(told_of) >= len([t for t in hist.towns if not t["destroyed"]]), "%d rumors told in the towns" % len(told_of))
    good = all(r["dir"] in ("east", "south-east", "south", "south-west", "west", "north-west", "north", "north-east") and r["dist"] > 0
               and r["text"].endswith(".") for r in told_of)
    check(good, "every rumor has a direction, a distance and a tale")
    poi_by = {p["id"]: p for p in pois}
    right = True
    for t in hist.towns:
        for r in t.get("rumors", []):
            if r.get("poi"):
                p = poi_by[r["poi"]]
                ang = math.degrees(math.atan2(p["z"] - t["z"], p["x"] - t["x"])) % 360
                want = ["east", "south-east", "south", "south-west", "west", "north-west", "north", "north-east"][int(round(ang / 45.0)) % 8]
                if want != r["dir"] or abs(math.hypot(p["x"] - t["x"], p["z"] - t["z"]) - r["dist"]) > 1.5:
                    right = False
    check(right, "rumors point the right way (south is +z) at the right distance")

    d = json.loads(json.dumps(hist.to_json()))
    h2 = History2.from_json(d, wm)
    check(d.get("version") == 2 and h2.precursors == hist.precursors and h2.trade_routes == hist.trade_routes
          and h2._hidden_towns == hid_ids, "the history survives a save and reload")


def session_checks(seed, size):
    from sentient.app import App
    data = tempfile.mkdtemp(prefix="worldv2_")
    try:
        app = App(ROOT, data)
        app.settings["llm"]["enabled"] = False
        app.new_world({"name": "Hidden", "seed": seed, "size": size})
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        check(not app.job.get("error"), "a version-2 world is created (%s)" % (app.job.get("error") or "no error"))
        s = app.session
        s.stop()
        hidden = [t for t in s.towns if t.get("hidden")]
        check(bool(hidden), "the world has hidden towns")
        info = s.map_info()
        ids = {t["id"] for t in info["towns"]}
        check(not (ids & {t["id"] for t in hidden}), "hidden towns are not on the map")
        check(all(not c.get("hidden") for c in s.hist.civs if c["id"] in {x["id"] for x in info["civs"]}),
              "the hidden people are not in the map's legend")
        _, body, _ = s.townreg.http_get("towns", {})
        check(not ({t["id"] for t in body["towns"]} & {t["id"] for t in hidden}), "hidden towns are not in the town list")
        start = s.meta.get("start_town")
        check(start not in {t["id"] for t in hidden}, "nobody starts among the hidden peoples")
        for _ in range(40):
            s.director._spawn_event()
        check(all(n.get("town") not in {t["id"] for t in hidden} for n in s.director.news), "the news never names a hidden town")
        t = hidden[0]
        s.player.pos = [t["x"] + 0.5, 90.0, t["z"] + 0.5]
        s.director.timer = 99.0
        s.director.step(0.05)
        check(s.town_known(t), "walking into %s discovers it" % t["name"])
        check(t["id"] in {x["id"] for x in s.map_info()["towns"]}, "now it is on the map")
        check(any(n["kind"] == "discovery" and n.get("town") == t["id"] for n in s.director.news), "the news tells of the discovery")
        app.load_world(os.path.basename(s.dir))           # saves and unloads this world, then loads it again
        while not (app.job.get("done") or app.job.get("error")):
            time.sleep(0.2)
        s2 = app.session
        check(s2 is not None and s2 is not s and not app.job.get("error"), "the world reloads")
        if s2 is not None and s2 is not s:
            s2.stop()
            t2 = s2.town_by_id[t["id"]]
            check(s2.town_known(t2), "the discovery survives a reload")
            check(t["id"] in {x["id"] for x in s2.map_info()["towns"]}, "and it is still on the map")
            others = [x for x in s2.towns if x.get("hidden") and x["id"] != t["id"]]
            check(all(not s2.town_known(x) for x in others), "the other hidden towns are still hidden")
            check(type(s2.hist).__name__ == "History2" and bool(s2.hist.precursors), "the reloaded world remembers its lost age")
    finally:
        try:
            app.unload()
        except Exception:
            pass
        shutil.rmtree(data, ignore_errors=True)


def main():
    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1234
    size = int(sys.argv[2]) if len(sys.argv) > 2 else 2048
    t0 = time.time()
    history_checks(seed, size)
    session_checks(seed, size)
    if FAILS:
        print("%d check(s) failed" % len(FAILS))
        raise SystemExit(1)
    print("all good in %.1fs" % (time.time() - t0))


if __name__ == "__main__":
    main()
