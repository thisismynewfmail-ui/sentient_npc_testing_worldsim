"""A quick low-resolution look at the world a seed and options would make (the New World screen's preview).

The real world map takes seconds to tens of seconds to build (draining the land, rivers, town sites); the preview
samples the same land on a coarse grid - heights and biomes straight from WorldMap2's fields (and the landforms of the
chosen terrain type), the largest rivers from a quick drainage of that grid - and draws it like the world map, in about
a second for any size.  Towns, roads and the lost age's sites are not drawn: they come with the real thing.
"""
import json
import math
import threading
import time
from collections import OrderedDict

from ..core.rng import str_hash, clamp
from .worldmap import SEA, BIOME_ID, map_png_bytes
from . import options as WO

N_PREVIEW = 128
_cache = OrderedDict()
_lock = threading.Lock()


def seed_of(v):
    """A world seed from what was typed (numbers as they are, words hashed) - as App.new_world reads it."""
    try:
        return int(v)
    except (TypeError, ValueError):
        if v:
            return str_hash(str(v)) % (2 ** 31)
        return int(time.time() * 1000) % (2 ** 31)


def preview_grid(seed, size, opts, n=N_PREVIEW):
    """{"G", "h", "b"} on an n x n grid over the world: heights and biomes as the world map would show them (coarsely)."""
    from .worldmap2 import WorldMap2, drainage
    wm = WorldMap2(seed, size, opts=opts)
    step = size / float(n)
    hs = [0.0] * (n * n)
    fs = [None] * (n * n)
    ocean = bytearray(n * n)
    for gz in range(n):
        for gx in range(n):
            x = (gx + 0.5) * step
            z = (gz + 0.5) * step
            f = wm._fields_raw(x, z)
            h = wm.base_height(x, z, f)
            i = gz * n + gx
            hs[i] = h
            fs[i] = (f, x, z)
            if h < SEA - 0.5:
                ocean[i] = 1
    # the largest rivers: drain the coarse grid as the world map drains its own, keep the strongest flows
    filled, down, order = drainage(hs, n, ocean)
    acc = [0.25 + fs[i][0][3] for i in range(n * n)]
    for c in reversed(order):
        d = down[c]
        if d >= 0:
            acc[d] += acc[c]
    land = sorted(acc[i] for i in range(n * n) if not ocean[i])
    pct = 0.972 if wm.P is None else wm.P["river_pct"]
    thr = land[int(len(land) * min(0.995, pct + 0.012))] if land else 1e9
    hb = bytearray(n * n)
    bb = bytearray(n * n)
    river_b = BIOME_ID["river"]
    for i in range(n * n):
        f, x, z = fs[i]
        hi = int(math.floor(hs[i]))
        riv = acc[i] >= thr and not ocean[i]
        b = wm.biome_from(hi, f, riv, x, z)
        if wm.P is not None and not riv:
            from .landforms import post_column
            hi, b, _ = post_column(wm, x, z, hi, b, None, f, None)
        hb[i] = max(0, min(255, hi))
        bb[i] = river_b if riv else b
    # one sample stands for a whole patch of land: soften the relief so the hill shading reads as landforms, not grain
    soft = bytearray(hb)
    for gz in range(1, n - 1):
        for gx in range(1, n - 1):
            i = gz * n + gx
            if ocean[i]:
                continue
            s = 2 * hb[i] + hb[i - 1] + hb[i + 1] + hb[i - n] + hb[i + n]
            soft[i] = s // 6
    return {"G": n, "h": soft, "b": bb}


def preview_png(seed, size, opts):
    seed = seed_of(seed)
    size = WO.snap_size(size)
    if isinstance(opts, str):
        try:
            opts = json.loads(opts) if opts else {}
        except ValueError:
            opts = {}
    opts = WO.normalize(opts)
    key = (seed, size, json.dumps(WO.map_opts(opts), sort_keys=True))
    with _lock:
        png = _cache.get(key)
        if png is not None:
            _cache.move_to_end(key)
            return png
    png = map_png_bytes(preview_grid(seed, size, opts))
    with _lock:
        _cache[key] = png
        while len(_cache) > 24:
            _cache.popitem(last=False)
    return png
