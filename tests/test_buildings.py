"""Build every plot of a generated world's towns and check that people can actually use the buildings.

    python tests/test_buildings.py              (a minute or two; world seed 1234, 4096-block map)
    python tests/test_buildings.py 777 2048     (another seed and map size)
    python tests/test_buildings.py 777 2048 '{"era": "future", "terrain": "canyonlands"}'   (world options)

A world is generated with its history, the city engine plans every town (districts, streets, plots) and
every plot is built by the house engine or the megastructure engine.  Each intact building is then walked
with the movement rules NPC navigation uses (tests/walkcheck.py):

  * the main door can be stood at from outside, porch stairs lead down to the ground entry;
  * every bed, seat, counter, storage and profession station can be stood at and reached from the door;
  * every profession station a store needs was placed (a town hall has its realtor desk ...);
  * the building fills exactly its plot, plots do not overlap and do not sit on streets,
    and the main door opens onto a street or next to one.

Ruined towns are only built (ruins are broken on purpose).  Wilderness structures (crypts, shrines,
watchtowers, bandit camps, ruined houses) are built and checked the same way for every culture.
Exits with status 1 if anything fails.
"""
import collections
import multiprocessing
import os
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

# open-air layouts may have no entrance; their entrance, if any, need not face a street (nor a market hall's)
NO_DOOR = {"plaza", "field", "camp", "garden", "graveyard"}
DOOR_ANYWHERE = NO_DOOR | {"market_hall"}
CULTURES = ("hearth", "meridian", "iron", "sun", "frost", "stone", "aurelian", "verdant", "ashen")


def building_errors(bp, spec, check):
    """Walkability and furnishing problems of one intact building."""
    errs = []
    kind = spec["kind"]
    # open-air layouts without an entrance (fields, gardens ...) have nowhere to walk from
    if kind not in NO_DOOR or any(a["kind"] == "door" for a in bp.anchors):
        e, reach = check(bp)
        errs += e
        entry = bp.meta.get("entry")
        if entry is not None and reach is not None and tuple(entry) not in reach:
            errs.append("porch stairs do not reach the ground entry %s" % (tuple(entry),))
    placed = {a.get("station") for a in bp.anchors if a["kind"] == "station"}
    for st in spec.get("stations") or []:
        if st not in placed:
            errs.append("station %s missing" % st)
    if bp.meta.get("unplaced_stations"):
        errs.append("unplaced stations " + ", ".join(bp.meta["unplaced_stations"]))
    return errs


def main():
    from sentient.world.genesis import create_world
    from sentient.build.city_engine import plan_town, plot_blueprint
    from sentient.build.blueprint import rotate_xz
    from sentient.build.mega import build_mega
    from sentient.build.house_engine import build_house
    from walkcheck import check

    seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1234
    size = int(sys.argv[2]) if len(sys.argv) > 2 else 4096
    opts = None
    if len(sys.argv) > 3:
        import json
        opts = json.loads(sys.argv[3])
    t0 = time.time()
    wm, hist, _ = create_world(seed, size, options=opts)
    towns = hist.towns
    print("world %d (%d blocks): %d towns, %d ruined, generated in %.1fs" % (
        seed, size, len(towns), sum(1 for t in towns if t["destroyed"]), time.time() - t0))

    fails = collections.Counter()
    examples = collections.defaultdict(list)
    built = collections.Counter()

    def fail(key, what):
        fails[key] += 1
        if len(examples[key]) < 3:
            examples[key].append(what)

    t1 = time.time()
    n_plots = 0
    for t in towns:
        try:
            plan = plan_town(t, seed)
        except Exception:
            fail("town plan raised", "%s %s\n%s" % (t["id"], t["type"], traceback.format_exc()))
            continue
        streets = plan["streets"]
        occupied = {}
        for i, p in enumerate(plan["plots"]):
            spec = p.get("spec")
            if not spec:
                continue
            n_plots += 1
            where = "%s (%s, %s) plot %d %s" % (t["name"], t["type"], t["culture"], i, spec["kind"])
            try:
                bp = plot_blueprint(p)
            except Exception:
                fail("build raised", where + "\n" + traceback.format_exc())
                continue
            built[spec["kind"]] += 1
            rot = p["rot"]
            ox, oz = p["x0"], p["z0"]
            fw, fd = p["x1"] - p["x0"] + 1, p["z1"] - p["z0"] + 1
            if (fw, fd) != ((bp.w, bp.d) if rot in (0, 2) else (bp.d, bp.w)):
                fail("building does not fill its plot", "%s: plot %dx%d, building %dx%d rot %d" % (where, fw, fd, bp.w, bp.d, rot))
            cells = set()
            for (x, y, z) in bp.blocks:
                if y >= 0:
                    rx, rz = rotate_xz(x, z, bp.w, bp.d, rot)
                    cells.add((ox + rx, oz + rz))
            for c in cells:
                j = occupied.get(c)
                if j is not None and j != i:
                    fail("plots overlap", "%s overlaps plot %d at %s" % (where, j, c))
                    break
            for c in cells:
                occupied[c] = i
            if spec["kind"] != "plaza":
                on_street = [(x, z) for x in range(p["x0"], p["x1"] + 1) for z in range(p["z0"], p["z1"] + 1) if (x, z) in streets]
                if on_street:
                    fail("plot on a street", "%s at %s" % (where, on_street[0]))
            if spec.get("ruined"):
                continue
            for e in building_errors(bp, spec, check):
                fail(e.split(" at ")[0].split(" (")[0], "%s: %s" % (where, e))
            doors = [a for a in bp.anchors if a["kind"] == "door" and a.get("main")]
            if doors and spec["kind"] not in DOOR_ANYWHERE:
                x, _, z = bp.meta["entry"] if "entry" in bp.meta else doors[0]["outside"]
                rx, rz = rotate_xz(x, z, bp.w, bp.d, rot)
                wx, wz = ox + rx, oz + rz
                if not any((wx + dx, wz + dz) in streets for dx, dz in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))):
                    fail("main door away from the street", "%s door at %s" % (where, (wx, wz)))
    print("built %d plots of %d towns in %.1fs: %s" % (n_plots, len(towns), time.time() - t1,
                                                       ", ".join("%s %d" % kv for kv in built.most_common())))

    # wilderness structures, exactly as the terrain generator builds them
    t2 = time.time()
    n_wild = 0
    for cult in CULTURES:
        for s in range(6):
            sd = seed * 31 + s * 7919
            for spec in ({"kind": "crypt", "culture": cult, "tier": 1, "w": 7, "d": 7, "seed": sd},
                         {"kind": "shrine", "culture": cult, "tier": 1, "w": 9, "d": 9, "seed": sd},
                         {"kind": "watchtower", "culture": cult, "tier": 1, "w": 7, "d": 7, "seed": sd},
                         {"kind": "camp", "culture": "ashen", "tier": 0, "w": 17, "d": 17, "seed": sd},
                         {"kind": "house", "culture": cult, "tier": 2, "w": 9, "d": 8, "seed": sd, "ruined": True, "residents": 0}):
                where = "wilderness %s %s seed %d" % (spec["kind"], cult, sd)
                try:
                    bp = build_house(spec) if spec["kind"] == "house" else build_mega(spec)
                except Exception:
                    fail("build raised", where + "\n" + traceback.format_exc())
                    continue
                n_wild += 1
                if spec.get("ruined"):
                    continue
                for e in building_errors(bp, spec, check):
                    fail(e.split(" at ")[0].split(" (")[0], "%s: %s" % (where, e))
    print("built %d wilderness structures in %.1fs" % (n_wild, time.time() - t2))

    if fails:
        print("\nFAILED")
        for key, n in fails.most_common():
            print("  %5d  %s" % (n, key))
            for ex in examples[key]:
                print("           " + ex.replace("\n", "\n           "))
        return 1
    print("all buildings usable (%.1fs)" % (time.time() - t0))
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
