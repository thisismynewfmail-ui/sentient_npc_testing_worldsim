"""Structures of generation 2: the new shops, the ancient sites, modern towers, ruins and the streets.

    python tests/test_structures_v2.py            (about a minute)

  * coffee shops, noodle bars, arcades, convenience stores, museums and explorers' lodges of every culture, wealth and
    size are walkable: every counter (vendor and customer side), seat, station and bed can be reached from the door,
    and every profession station the store needs is placed;
  * the six ancient sites can be walked from their entrances to their relic, their loot and (in the vault) the Core,
    and each holds its legend and its relic;
  * modern towers of every kind and height stay walkable with their new facades, crowns and roofs;
  * ruins (houses and megastructures) never leave a block floating in the air;
  * the pagoda is walkable, and a town's street furniture never stands on a door's path.
"""
import collections
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

FAILS = collections.Counter()
EXAMPLES = {}


def fail(key, what):
    FAILS[key] += 1
    EXAMPLES.setdefault(key, what)


def main():
    from sentient.world import blocks as B
    from sentient.build.house_engine import build_house
    from sentient.build.mega import build_mega
    from sentient.build.ancient import poi_blueprint
    from sentient.build.ruins import floating_blocks
    from walkcheck import check, reach
    from test_buildings import building_errors
    t0 = time.time()
    cultures = ("neo", "elder", "hearth", "meridian", "iron", "sun", "frost", "verdant", "aurelian", "stone", "ashen")
    kinds = (("cafe", ["espresso_machine"], "coffee_shop"), ("noodle", ["noodle_counter"], "noodle_bar"),
             ("arcade", ["arcade_cabinet"], "arcade"), ("konbini", ["konbini_counter"], "convenience_store"),
             ("museum", ["curator_desk"], "museum"), ("lodge", ["cartographer_table"], "explorers_lodge"))
    n = 0
    for kind, stations, sid in kinds:
        for cult in cultures:
            for tier in range(5):
                for (w, d) in ((8, 8), (10, 9), (12, 11), (13, 10), (7, 9)):
                    spec = {"kind": kind, "culture": cult, "tier": tier, "w": w, "d": d, "seed": w * 131 + tier * 7 + len(cult),
                            "stations": list(stations), "residents": 1 if kind != "museum" else 0, "store_id": sid, "gen": 2}
                    bp = build_house(spec)
                    n += 1
                    for e in building_errors(bp, spec, check):
                        fail("%s: %s" % (kind, e.split(" at ")[0]), "%s %s tier %d %dx%d: %s" % (kind, cult, tier, w, d, e))
                    if kind == "cafe" and not any(a["kind"] == "counter" for a in bp.anchors):
                        fail("cafe without a serving counter", "%s tier %d %dx%d" % (cult, tier, w, d))
                    if kind in ("cafe", "noodle") and not any(a["kind"] == "seat" for a in bp.anchors):
                        fail("%s without seats" % kind, "%s tier %d %dx%d" % (cult, tier, w, d))
    print("ok   %d new shops built and walked" % n)

    # the ancient sites
    m = 0
    for kind in ("ancient_vault", "overgrown_temple", "ziggurat", "mountain_gate", "stone_circle", "dragon_shrine"):
        for biome in ("jungle", "volcanic", "desert", "plains", "bamboo_forest", "snowy_taiga"):
            for seed in range(3):
                p = {"kind": kind, "seed": seed * 977 + 3, "name": "the Hall of Test", "legend": "Old.", "relic": "ancient_relic",
                     "biome": biome, "id": "a%d" % seed}
                bp = poi_blueprint(p)
                m += 1
                ents = [a for a in bp.anchors if a["kind"] == "entrance"]
                if not ents:
                    fail("site without an entrance", kind)
                    continue
                R = set()
                st = None
                for e in ents:
                    r, st = reach(bp, tuple(e["outside"]), B.bid("grass"))
                    R |= r
                for a in bp.anchors:
                    if "stand" in a:
                        sp = tuple(a["stand"])
                        if not st(*sp) or sp not in R:
                            fail("%s: %s cannot be reached" % (kind, a["kind"]), "%s %s seed %d at %s" % (kind, biome, seed, sp))
                relics = [k for k, t in bp.tiles.items() if t.get("relic") == "ancient_relic"]
                if len(relics) != 1:
                    fail("%s: the relic is not in exactly one chest" % kind, "%s seed %d: %d" % (biome, seed, len(relics)))
                if not any(t.get("type") == "sign" and "Old." in t.get("text", "") for t in bp.tiles.values()):
                    fail("%s: no legend at the entrance" % kind, biome)
    print("ok   %d ancient sites built and walked" % m)

    # modern towers
    k = 0
    for kind in ("apartment", "office", "bank_hq", "hotel", "hospital"):
        for cult in ("meridian", "neo", "iron"):
            for tier in (1, 3, 4):
                for (w, d, fl) in ((21, 16, 6), (15, 12, 10), (13, 9, 4), (25, 16, 14)):
                    spec = {"kind": kind, "culture": cult, "tier": tier, "tech": 0.9, "w": w, "d": d, "floors": fl, "seed": w * fl + tier,
                            "gen": 2, "stations": ["teller_counter"] if kind == "bank_hq" else None, "name": "Tower"}
                    bp = build_mega(spec)
                    k += 1
                    for e in building_errors(bp, spec, check):
                        fail("tower %s: %s" % (kind, e.split(" at ")[0]), "%s %s tier %d %dx%d x%d: %s" % (kind, cult, tier, w, d, fl, e))
    print("ok   %d modern towers walked" % k)

    # ruins stand up
    r = 0
    for cult in cultures:
        for seed in range(6):
            for spec in ({"kind": "house", "culture": cult, "tier": 2, "w": 9, "d": 8, "seed": seed, "ruined": True, "residents": 0},
                         {"kind": "tavern", "culture": cult, "tier": 3, "w": 12, "d": 11, "seed": seed, "ruined": True},
                         {"kind": "cathedral", "culture": cult, "tier": 3, "w": 17, "d": 25, "seed": seed, "ruined": True, "gen": 2},
                         {"kind": "apartment", "culture": cult, "tier": 2, "w": 15, "d": 12, "floors": 5, "seed": seed, "ruined": True, "gen": 2}):
                bp = build_house(spec) if spec["kind"] in ("house", "tavern") else build_mega(spec)
                r += 1
                fl = floating_blocks(bp)
                if fl:
                    fail("ruin with floating blocks", "%s %s seed %d: %d floating, e.g. %s" % (spec["kind"], cult, seed, len(fl), fl[0]))
    print("ok   %d ruins checked for floating blocks" % r)

    # the pagoda
    for tier in range(5):
        spec = {"kind": "pagoda", "culture": "neo", "tier": tier, "w": 9, "d": 9, "seed": tier, "name": "Pagoda"}
        bp = build_mega(spec)
        e, _ = check(bp)
        for x in e:
            fail("pagoda: " + x.split(" at ")[0], "tier %d: %s" % (tier, x))

    # street furniture never blocks a door path, in towns of every culture
    from sentient.world.genesis import create_world
    from sentient.build.city_engine import plan_town
    wm, hist, _ = create_world(4242, 2048)
    nf = 0
    for t in hist.towns:
        plan = plan_town(t, 4242)
        paths = set()
        for pl in plan["plots"]:
            for c in pl.get("path") or []:
                paths.add(tuple(c))
        for f in plan["features"]:
            nf += 1
            if (f["x"], f["z"]) in paths and f["type"] not in ("torii",):
                fail("street furniture on a door path", "%s %s at %s" % (t["name"], f["type"], (f["x"], f["z"])))
            if f["type"] in ("bench", "planter_tree", "vending", "street_lamp", "paper_post", "rune_post", "lantern_post") and \
                    (f["x"], f["z"]) not in plan["streets"]:
                fail("street furniture off the street", "%s %s" % (t["name"], f["type"]))
    print("ok   %d pieces of street furniture checked in %d towns" % (nf, len(hist.towns)))

    if FAILS:
        print("\nFAILED")
        for key, c in FAILS.most_common():
            print("  %5d  %s\n           %s" % (c, key, EXAMPLES[key]))
        return 1
    print("all good in %.1fs" % (time.time() - t0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
