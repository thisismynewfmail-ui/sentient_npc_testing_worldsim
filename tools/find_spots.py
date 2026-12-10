"""Pick camera spots in a saved world for tools/shots.mjs: biomes, waterfalls, lakes, ancient sites and towns.

    python3 tools/find_spots.py <save dir> <out shots.json> [biome ...]

Reads the world's map.json (and history.json), finds a representative column for each requested biome (deep
inside a large patch of it), a few waterfalls and ancient sites and the biggest town, and writes a list of shots
that look at them from a little way off.
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sentient.world.worldmap import WorldMap, BIOMES


def main():
    save, out = sys.argv[1], sys.argv[2]
    want = sys.argv[3:] or ["autumn_forest", "cherry_grove", "snowy_taiga", "giant_taiga", "alpine_meadow", "badlands", "jungle",
                            "forest", "mountains", "volcanic", "bamboo_forest", "savanna", "desert", "swamp"]
    with open(os.path.join(save, "map.json")) as f:
        wm = WorldMap.from_features(json.load(f))
    towns = []
    try:
        with open(os.path.join(save, "history.json")) as f:
            towns = json.load(f)["towns"]
    except OSError:
        pass
    G = wm.grid["G"]
    cell = wm.size // G
    bb = wm.grid["b"]
    shots = []
    def near_town(x, z):
        return any((t["x"] - x) ** 2 + (t["z"] - z) ** 2 < (t.get("r", 40) * 1.4 + 40) ** 2 for t in towns)

    for name in want:
        if name not in BIOMES:
            continue
        bid = BIOMES.index(name)
        best = None
        for gz in range(3, G - 3):
            for gx in range(3, G - 3):
                if bb[gz * G + gx] != bid or near_town(gx * cell + cell // 2, gz * cell + cell // 2):
                    continue
                n = sum(1 for dz in range(-3, 4) for dx in range(-3, 4) if bb[(gz + dz) * G + gx + dx] == bid)
                if best is None or n > best[0]:
                    best = (n, gx, gz)
        if best is None:
            continue
        x, z = best[1] * cell + cell // 2, best[2] * cell + cell // 2
        h = max(wm.column(x + dx, z + dz)[0] for dx in (-20, 0, 20) for dz in (-20, 0, 20))
        shots.append({"name": "biome_" + name, "pos": [x, h, z], "dy": 16, "back": 34, "yaw": 0.7, "pitch": -0.32, "hour": 10.5})
    for k, fl in enumerate(sorted(getattr(wm, "falls", []), key=lambda f: -(f["top"] - f["bottom"]))[:3]):
        # stand downstream in the river valley and look back up at the falls
        r = wm.rivers[fl["river"]]
        pts = r["pts"]
        j = min(range(len(pts) - 1), key=lambda i: (pts[i][0] - fl["x"]) ** 2 + (pts[i][1] - fl["z"]) ** 2)
        j2 = min(len(pts) - 1, j + 6)
        dx, dz = pts[j2][0] - fl["x"], pts[j2][1] - fl["z"]
        d = math.hypot(dx, dz) or 1.0
        cxp, czp = fl["x"] + dx / d * 18, fl["z"] + dz / d * 18
        yaw = math.atan2(dx / d, dz / d)            # the camera looks along -(sin yaw, cos yaw): back toward the falls
        shots.append({"name": "waterfall_%d" % k, "pos": [cxp, fl["bottom"] + 3, czp], "dy": 0, "yaw": yaw, "pitch": 0.12, "hour": 14})
    for k, p in enumerate(getattr(wm, "pois", [])[:4]):
        shots.append({"name": "poi_%d_%s" % (k, p["kind"]), "pos": [p["x"], p["y"], p["z"]], "dy": 10, "back": 26, "yaw": 0.9,
                      "pitch": -0.3, "hour": 16})
    living = [t for t in towns if not t.get("destroyed")]
    if living:
        t = max(living, key=lambda t: t.get("r", 0))
        shots.append({"name": "town_" + t["type"], "pos": [t["x"], t["h"], t["z"]], "dy": 28, "back": 60, "yaw": 0.5, "pitch": -0.4,
                      "hour": 11})
    with open(out, "w") as f:
        json.dump(shots, f, indent=1)
    print("%d shots -> %s" % (len(shots), out))


if __name__ == "__main__":
    main()
