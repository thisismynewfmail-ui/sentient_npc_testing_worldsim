"""Camera spots inside and in front of buildings of a saved world, for tools/shots.mjs.

    python3 tools/inside_spots.py <save dir> <out shots.json> [kind ...] [--culture neo] [--per 1] [--hour 17]

For every building kind asked for (cafe, noodle, arcade, konbini, museum, lodge, pagoda, tavern, library, ...) the
first towns that have one are planned exactly as the game plans them; for each building found, one shot stands just
inside the front door looking towards the back of the room (the counter), and one looks at its front from the street.
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from sentient.build.city_engine import plan_town, plot_blueprint
from sentient.build.blueprint import rotate_xz


def world_of(pl, bp, y, lx, ly, lz):
    rx, rz = rotate_xz(lx, lz, bp.w, bp.d, pl["rot"])
    return [pl["x0"] + rx + 0.5, y + ly, pl["z0"] + rz + 0.5]


def yaw_to(a, b):
    vx, vz = b[0] - a[0], b[2] - a[2]
    return math.atan2(-vx, -vz)


def main():
    args = [a for a in sys.argv[1:]]
    opts = {}
    for k in ("--culture", "--per", "--hour"):
        if k in args:
            i = args.index(k)
            opts[k] = args[i + 1]
            del args[i:i + 2]
    save, out = args[0], args[1]
    kinds = args[2:] or ["cafe", "noodle", "arcade", "konbini", "museum", "lodge", "pagoda"]
    per = int(opts.get("--per", 1))
    hour = float(opts.get("--hour", 17.5))
    with open(os.path.join(save, "world.json")) as f:
        seed = json.load(f)["seed"]
    with open(os.path.join(save, "history.json")) as f:
        towns = json.load(f)["towns"]
    shots = []
    found = {k: 0 for k in kinds}
    for t in towns:
        if t.get("destroyed") or t.get("hidden"):
            continue
        if opts.get("--culture") and t.get("culture") != opts["--culture"]:
            continue
        if all(found[k] >= per for k in kinds):
            break
        plan = plan_town(t, seed)
        y = plan["y"]
        for pl in plan["plots"]:
            spec = pl.get("spec") or {}
            k = spec.get("kind")
            if k not in found or found[k] >= per:
                continue
            bp = plot_blueprint(pl)
            if bp is None:
                continue
            doors = [a for a in bp.anchors if a["kind"] == "door" and a.get("main")]
            if not doors:
                continue
            dx, dy, dz = doors[0]["pos"]
            found[k] += 1
            tag = "%s_%s_%d" % (k, t.get("culture"), found[k])
            # stand in the doorway column (never inside a partition: the entry cell is always kept free)
            # positions are the player's feet (the camera is 1.6 above): stand on the floor just inside the door
            eye_in = world_of(pl, bp, y, dx, dy + 0.02, 1.15)
            look = world_of(pl, bp, y, dx + (1.5 if dx < bp.w / 2 else -1.5), dy + 0.9, bp.d - 2)
            shots.append({"name": tag + "_in", "pos": eye_in, "yaw": yaw_to(eye_in, look), "pitch": -0.12, "hour": hour,
                          "weather": "clear", "wait": 4})
            eye_out = world_of(pl, bp, y, dx + 3, dy + 1.6, -9)
            front = world_of(pl, bp, y, dx, dy + 2, 0)
            shots.append({"name": tag + "_out", "pos": eye_out, "yaw": yaw_to(eye_out, front), "pitch": -0.12, "hour": hour,
                          "weather": "clear", "wait": 3})
            print("%-26s %-18s %s at %s" % (tag, t.get("name"), spec.get("name") or "", [round(v) for v in eye_in]))
    with open(out, "w") as f:
        json.dump(shots, f, indent=1)
    print("%d shots -> %s" % (len(shots), out))


if __name__ == "__main__":
    main()
