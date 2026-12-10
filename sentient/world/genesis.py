"""World genesis: terrain map, centuries of history, town sites and roads."""
import math
import time

from .worldmap import WorldMap
from .history import History


def fit_radii(towns):
    """Shrink town radii so the flattened cores of neighbouring towns never overlap."""
    living = [t for t in towns]
    for _ in range(3):
        changed = False
        for i, a in enumerate(living):
            for b in living[i + 1:]:
                d = math.hypot(a["x"] - b["x"], a["z"] - b["z"])
                if d > 420:
                    continue
                s = a["r"] + b["r"]
                if 0.9 * s > d * 0.97:
                    k = (d * 0.97) / (0.9 * s)
                    a["r"] = max(22, int(a["r"] * k))
                    b["r"] = max(22, int(b["r"] * k))
                    changed = True
        if not changed:
            break


GEN_VERSION = 2       # generation version of newly created worlds (old saves keep the version they were made with)


def _stage(progress, lo, hi):
    """A progress callback for one stage of genesis, mapped into [lo, hi] of the whole."""
    if not progress:
        return None
    return lambda label, f: progress(label, lo + (hi - lo) * min(1.0, max(0.0, f)))


def create_world(seed, size=4096, progress=None, years=520, version=GEN_VERSION, options=None):
    """The world map and its history.  `options` are the world options of the New World screen (sentient/world/options.py;
    generation 2 only): none, or only defaults, make the world exactly as before options existed."""
    t0 = time.time()
    if version >= 2:
        from .worldmap2 import WorldMap2
        from .history2 import History2
        wm = WorldMap2(seed, size, opts=options)
        wm.build(progress=_stage(progress, 0.0, 0.4))
        hist = History2(seed, wm, years=years, opts=options)
        hist.run(progress=_stage(progress, 0.4, 0.88))
    else:
        wm = WorldMap(seed, size)
        wm.build(progress=progress)
        hist = History(seed, wm, years=years)
        hist.run(progress=progress)
    fit_radii(hist.towns)
    if version >= 2:
        for t in hist.towns:
            t["gen"] = version                # towns are planned and built by that generation's engines
    for t in hist.towns:
        wm.set_site_radius(t["site"], t["r"], keep_water=bool(t.get("keep_water")))
    if progress:
        progress("Laying roads", 0.9 if version >= 2 else 0.5)
    # hidden peoples (version 2) have no roads to the rest of the world: nobody knows the way
    wm.make_roads([t for t in hist.towns if not t["destroyed"] and not t.get("hidden")])
    if version >= 2:
        if progress:
            progress("Finding the sites of a lost age", 0.95)
        wm.place_pois(hist.towns)
        if hasattr(hist, "settle_pois"):
            hist.settle_pois(wm.pois)
    if progress:
        progress("World ready", 1.0)
    return wm, hist, time.time() - t0
