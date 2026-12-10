"""Camera spots at the ancient sites of a saved world, for tools/shots.mjs.

    python3 tools/poi_spots.py <save dir> <out shots.json> [kind ...] [--hour 17] [--per 1]

For the first site(s) of every kind asked for, one shot overlooks the site from a little way off and, where the
site has rooms, more stand inside them (the vault's walkway facing the Core, the serpent's hall, the gate's
forecourt and great hall, the dragon's court...).  Positions are the player's feet; the camera is 1.6 above.
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sentient.build.ancient import poi_blueprint
from sentient.build.blueprint import rotate_xz

# per kind: (name, feet in local blueprint space, look-at in local space)
VIEWS = {
    "ancient_vault": [("walkway", (14.5, -19.0, 11.6), (14.5, -14.5, 24.5)), ("dais", (17.6, -17.0, 18.0), (14.5, -14.5, 24.5)),
                      ("abyss", (21.5, -19.0, 15.5), (12.5, -27.0, 30.5))],
    "overgrown_temple": [("hall", (13.5, 7.0, 7.6), (13.5, 10.0, 17.0))],
    "ziggurat": [("tomb", (17.5, 1.0, 1.5), (12.0, 2.0, 13.0)), ("shrine", (13.5, 12.0, 11.2), (13.5, 13.5, 15.0))],
    "mountain_gate": [("forecourt", (8.5, 1.0, -7.0), (8.5, 7.0, 3.0)), ("hall", (8.5, 1.0, 17.5), (8.5, 3.0, 31.0))],
    "stone_circle": [("crypt", (17.5, -4.0, 11.5), (20.5, -3.5, 11.5))],
    "dragon_shrine": [("court", (12.5, 1.0, 3.0), (12.5, 9.0, 12.0))],
}


def world(p, bp, lx, ly, lz):
    rot = p["rot"]
    fw, fd = (bp.d, bp.w) if rot & 1 else (bp.w, bp.d)
    ox, oz = p["x"] - fw // 2, p["z"] - fd // 2
    # continuous positions: rotate about the footprint (cell i spans [i, i + 1))
    if rot == 0:
        rx, rz = lx, lz
    elif rot == 1:
        rx, rz = bp.d - lz, lx
    elif rot == 2:
        rx, rz = bp.w - lx, bp.d - lz
    else:
        rx, rz = lz, bp.w - lx
    return [ox + rx, p["y"] + ly, oz + rz]


def yaw_pitch(a, b):
    vx, vy, vz = b[0] - a[0], b[1] - (a[1] + 1.6), b[2] - a[2]
    return math.atan2(-vx, -vz), math.atan2(vy, math.hypot(vx, vz))


def main():
    args = sys.argv[1:]
    opts = {}
    for k in ("--hour", "--per"):
        if k in args:
            i = args.index(k)
            opts[k] = args[i + 1]
            del args[i:i + 2]
    save, out = args[0], args[1]
    kinds = args[2:] or list(VIEWS)
    hour = float(opts.get("--hour", 16.5))
    per = int(opts.get("--per", 1))
    with open(os.path.join(save, "map.json")) as f:
        pois = json.load(f).get("pois", [])
    shots = []
    for kind in kinds:
        for p in [q for q in pois if q["kind"] == kind][:per]:
            bp = poi_blueprint(p)
            c = world(p, bp, bp.w / 2.0, 0, bp.d / 2.0)
            d = max(bp.w, bp.d) * 1.15 + 6
            eye = [c[0] + d * 0.62, p["y"] + max(8, bp.meta.get("top", 8) * 0.9), c[2] + d * 0.62]
            yaw, pitch = yaw_pitch(eye, [c[0], p["y"] + 2, c[2]])
            shots.append({"name": "%s_%s_over" % (kind, p["id"]), "pos": eye, "yaw": yaw, "pitch": pitch, "hour": hour,
                          "weather": "clear", "wait": 4})
            for (nm, feet, look) in VIEWS.get(kind, []):
                a = world(p, bp, *feet)
                t = world(p, bp, *look)
                yaw, pitch = yaw_pitch(a, t)
                shots.append({"name": "%s_%s_%s" % (kind, p["id"], nm), "pos": a, "yaw": yaw, "pitch": pitch, "hour": hour,
                              "weather": "clear", "wait": 3})
            print("%-17s %-4s %-34s biome %-14s at %d,%d,%d rot %d" % (kind, p["id"], p.get("name", ""), p.get("biome"),
                                                                        p["x"], p["y"], p["z"], p["rot"]))
    with open(out, "w") as f:
        json.dump(shots, f, indent=1)
    print("%d shots -> %s" % (len(shots), out))


if __name__ == "__main__":
    main()
