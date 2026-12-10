"""Fingerprint of version-1 world generation, so old saves keep regenerating exactly the same world.

Old worlds store only the chunks someone touched; everything else (terrain, towns, every building) is
regenerated from the seed on load, and the town registry and the people's homes, beds and workplaces refer
to it.  Generation version 1 must therefore never change.  This script hashes the v1 world map, the town
plans and every building blueprint of a seed, plus a set of generated chunks:

    python tests/golden_v1.py record      (writes tests/golden_v1.json - done once, before the v2 work)
    python tests/golden_v1.py             (checks the current code against it; exit 1 on any difference)
"""
import hashlib
import json
import multiprocessing
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
GOLDEN = os.path.join(HERE, "golden_v1.json")
SEED, SIZE = 4242, 2048


def _h(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def fingerprint():
    from sentient.world.genesis import create_world
    try:
        wm, hist, _ = create_world(SEED, SIZE, version=1)
    except TypeError:                      # before generation versions existed
        wm, hist, _ = create_world(SEED, SIZE)
    from sentient.build.city_engine import plan_town, plot_blueprint
    out = {"map": _h({k: v for k, v in wm.to_features().items() if k != "version"}), "towns": {}, "chunks": {}}
    out["history"] = _h([(t["id"], t["type"], t["culture"], t["name"], t["r"], t["x"], t["z"]) for t in hist.towns])
    for t in hist.towns[:24]:
        plan = plan_town(t, SEED)
        bps = []
        for p in plan["plots"]:
            spec = p.get("spec")
            if not spec:
                bps.append(None)
                continue
            bp = plot_blueprint(p)
            bps.append(_h([sorted((list(k) + list(v)) for k, v in bp.blocks.items()), sorted(bp.anchors, key=str), bp.rooms]))
        out["towns"][t["id"]] = {"plan": _h({"streets": sorted(plan["streets"].items()), "features": plan["features"],
                                             "plots": [{k: v for k, v in p.items() if k != "spec"} for p in plan["plots"]]}),
                                 "bps": _h(bps)}
    # chunks: in towns, at their edges and out in the wild (caves, trees, wild structures)
    from sentient.world import terrain as T
    ctx = T.GenContext(SEED, wm.to_features() if hasattr(wm, "to_features") else wm, hist.towns)
    cells = []
    for t in hist.towns[:6]:
        cx, cz = int(t["x"]) >> 4, int(t["z"]) >> 4
        cells += [(cx, cz), (cx + 2, cz - 1), (cx - 3, cz + 3)]
    cells += [(i * 7 % 128, i * 13 % 128) for i in range(24)]
    for (cx, cz) in cells:
        ch = T.generate(ctx, cx, cz)
        out["chunks"]["%d,%d" % (cx, cz)] = hashlib.sha1(ch.ids.tobytes() + bytes(ch.meta) +
                                                         json.dumps(ch.tiles, sort_keys=True, default=str).encode()).hexdigest()
    return out


def main():
    fp = fingerprint()
    if len(sys.argv) > 1 and sys.argv[1] == "record":
        with open(GOLDEN, "w") as f:
            json.dump(fp, f, indent=1, sort_keys=True)
        print("recorded", GOLDEN, len(fp["towns"]), "towns,", len(fp["chunks"]), "chunks")
        return 0
    with open(GOLDEN) as f:
        gold = json.load(f)
    bad = []
    for k in ("map", "history"):
        if fp[k] != gold[k]:
            bad.append(k)
    for tid, v in gold["towns"].items():
        if fp["towns"].get(tid) != v:
            bad.append("town " + tid)
    for key, v in gold["chunks"].items():
        if fp["chunks"].get(key) != v:
            bad.append("chunk " + key)
    if bad:
        print("FAILED: version-1 generation changed:", ", ".join(bad[:20]), "..." if len(bad) > 20 else "")
        return 1
    print("ok   version-1 world generation is unchanged (%d towns, %d chunks)" % (len(gold["towns"]), len(gold["chunks"])))
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
