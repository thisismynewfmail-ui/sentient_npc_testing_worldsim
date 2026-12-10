"""Terrain types and shaping sliders for generation-2 worlds (the New World screen's "Land" options).

WorldMap2 calls into this module only when a world has land options (or is larger than 8192 blocks, whose continents
grow with the map): `profile()` turns the options into numbers, `fields()` and `base_height()` replace WorldMap2's own
slow fields and height for such worlds, and `post_column()` adds what a column of such a world may carry on top of
WorldMap2.column - the lava in a crater ("lava"), the thickness of an ice sheet or glacier ("ice"), sea ice ("sea_ice")
- and moves biomes where the land calls for it (cones are volcanic, glaciers snowy, wet river plains swamps, the
canyon tablelands badlands).  A world without options never comes here: its land is made exactly as before.

The kinds of land:
  continents      WorldMap2's own continents (only the sliders change them)
  pangaea         one supercontinent: a ragged round coast, a dry deep interior, an old mountain spine
  archipelago     island groups over shallow seas
  highlands       tablelands raised in broad steps with escarpments, deep valleys cut into them, higher and more mountains
  canyonlands     a high red tableland and open desert floors meeting at stepped cliffs, buttes and mesas, winding canyons
                  cut down to the floor (banded walls, arches and hoodoos in the chunks: terrain2)
  fjords          long steep-walled sounds cut into a mountainous cold coast, skerries offshore, ice on the heights
  great_rivers    low, flat country with many broad rivers widening into estuaries, lakes and wetlands
  frozen          an ice age: ice sheets over the cold half of the world, glaciers in the mountains, frozen seas
  tropical        warm and wet everywhere
  volcanic_isles  islands of fire: cones with craters (lava where they are awake) rising from the sea

Everything is a pure function of (seed, options, x, z), so the chunk generator processes reproduce it exactly.
"""
import math

from ..core.noise import Perlin
from ..core.rng import hash64, hash01, smoothstep, clamp
from .worldmap import SEA, WATER, BIOME_ID

B = BIOME_ID
VOLC_CELL = 640            # one volcano at most in every 640-block cell of a volcanic world


def profile(opts, size):
    """The numbers that shape the land, from the (normalized or partial) land options and the size of the world."""
    from .options import normalize
    o = normalize(opts or {})
    t = o["terrain"]
    P = dict(shape="continents", cont_scale=1.0, warp=1.0, land_extra=0.0, land_bias=0.0, edge=(0.70, 1.02, 1.1), land_amp=1.0,
             sea_depth=1.0, sea_cliffs=1.0, mtn_amp=1.0, mtn_more=0.0, hill_amp=1.0, detail_amp=1.0, temp_shift=0.0, hum_shift=0.0,
             clim_scale=1.0, blight_less=0.0, hilly_shift=0.0, mesa_more=0.0, mesa_step=0.0, uplift_more=0.0, uplift_amp=1.0,
             plateau=0.0, canyons=0.0, valleys=0.0, fjords=0.0, coast_mtn=0.0, skerries=0.0, glaciers=0.0, sea_ice=0.0,
             volcanoes=0.0, wetlands=0.0, dry_interior=0.0, river_pct=0.972, river_w=1.0, estuary=0.0, lake_keep=1.0,
             arches=0.0, hoodoos=0.0, stacks=0.0, strata=0.0, terrain=t)
    if t == "pangaea":
        P.update(shape="pangaea", dry_interior=0.34, mtn_more=0.25, stacks=0.3, lake_keep=0.55)
    elif t == "archipelago":
        P.update(shape="islands", hill_amp=0.85, sea_depth=0.5, temp_shift=0.05, hum_shift=0.05, blight_less=0.2, lake_keep=0.5,
                 sea_cliffs=1.3, stacks=1.0)
    elif t == "highlands":
        P.update(land_extra=0.12, uplift_more=0.22, uplift_amp=2.1, plateau=1.0, valleys=1.0, mtn_amp=1.3, mtn_more=0.6,
                 hill_amp=1.25, mesa_more=0.08, mesa_step=8.0, temp_shift=-0.04, glaciers=0.35)
    elif t == "canyonlands":
        P.update(land_extra=0.2, canyons=1.0, strata=1.0, arches=1.0, hoodoos=1.0, temp_shift=0.24, hum_shift=-0.34,
                 blight_less=0.3, mtn_more=-0.5, mtn_amp=0.8, river_pct=0.978, lake_keep=0.4, hill_amp=0.6, sea_cliffs=1.5)
    elif t == "fjords":
        P.update(fjords=1.0, coast_mtn=0.8, skerries=1.0, temp_shift=-0.24, hum_shift=0.08, glaciers=0.7, mtn_amp=1.2,
                 edge=(0.66, 1.0, 1.1), land_extra=-0.02, blight_less=0.3, stacks=0.6)
    elif t == "great_rivers":
        P.update(land_amp=0.55, hill_amp=0.4, detail_amp=0.6, mtn_more=-0.9, mtn_amp=0.75, sea_cliffs=0.0, river_pct=0.935,
                 river_w=1.9, estuary=1.0, lake_keep=2.2, wetlands=1.0, hum_shift=0.12, uplift_amp=0.4, mesa_more=-0.2)
    elif t == "frozen":
        P.update(temp_shift=-0.46, hum_shift=-0.04, glaciers=1.0, sea_ice=1.0, blight_less=0.35)
    elif t == "tropical":
        P.update(temp_shift=0.36, hum_shift=0.14, blight_less=0.25, land_extra=-0.03)
    elif t == "volcanic_isles":
        P.update(shape="volcanic", volcanoes=1.0, temp_shift=0.14, hum_shift=0.04, blight_less=0.4, mtn_amp=0.8, sea_depth=0.7,
                 lake_keep=0.4, stacks=0.8)
    # the largest worlds have larger continents (the shapes of a 4096 world would be crumbs on a 32768 map)
    if size > 8192:
        P["cont_scale"] *= (size / 8192.0) ** 0.5
    # sliders
    P["land_bias"] += -0.26 * o["sea"]
    if o["sea"]:
        lo, hi, k = P["edge"]
        P["edge"] = (lo - 0.1 * o["sea"], hi - 0.05 * o["sea"], k)       # (mostly land: the open sea starts further out)
    P["mtn_amp"] *= 1.0 + 0.55 * o["mountains"]
    P["mtn_more"] += 0.9 * o["mountains"]
    P["hill_amp"] *= 1.0 + 0.75 * o["rugged"]
    P["detail_amp"] *= 1.0 + 0.9 * o["rugged"]
    P["mesa_more"] += 0.1 * o["rugged"]
    P["sea_cliffs"] *= 1.0 + 0.6 * o["rugged"]
    P["river_pct"] = clamp(P["river_pct"] - 0.024 * o["rivers"], 0.9, 0.992)
    P["river_w"] *= 1.0 + 0.35 * o["rivers"]
    P["lake_keep"] *= 1.0 + 0.5 * o["rivers"]
    P["temp_shift"] += 0.26 * o["climate"]
    P["clim_scale"] *= 2.0 ** o["biome_scale"]
    return P


def attach(wm):
    """Noise fields of the landforms, seeded from the world (a world without land options never needs them)."""
    s = wm.seed
    L = lambda tag: Perlin(hash64(s, "lf2" + tag))
    wm.L_fjord, wm.L_canyon, wm.L_mesa, wm.L_valley = L("fjord"), L("canyon"), L("mesa"), L("valley")
    wm.L_sker, wm.L_ice, wm.L_wet = L("sker"), L("ice"), L("wet")
    wm._volc = {}


# ================================================================================================ slow fields
def fields(wm, x, z):
    """(land, mountains, temperature, humidity, blight, hilly, mesa, uplift) for a world with land options."""
    P = wm.P
    W = wm.size
    cs = P["cont_scale"]
    ws = 1100.0 * cs
    wa = 260.0 * P["warp"] * math.sqrt(cs)
    wx = x + wm.v_warp.fbm2(x / ws, z / ws, 3) * wa
    wz = z + wm.v_warp.fbm2(x / ws + 77.0, z / ws - 33.0, 3) * wa
    dx = (wx / W - 0.5) * 2.0
    dz = (wz / W - 0.5) * 2.0
    ragged = wm.v_cliff.fbm2(x / 520.0 + 61.0, z / 520.0 - 23.0, 3)
    shape = P["shape"]
    r = 0.0
    if shape == "pangaea":
        # one landmass filling the middle of the map whatever the seed: the continent noise only breaks its coast into
        # bays and peninsulas and its interior into basins (measured against its value at the centre)
        r = math.sqrt(dx * dx + dz * dz) + ragged * 0.22
        c0 = getattr(wm, "_pangaea_c0", None)
        if c0 is None:
            c0 = wm._pangaea_c0 = wm.v_cont.fbm2(W * 0.5 / (1500.0 * cs), W * 0.5 / (1500.0 * cs), 5)
        cont = wm.v_cont.fbm2(wx / (1500.0 * cs), wz / (1500.0 * cs), 5) - c0
        land = 0.5 + cont * 0.4 - smoothstep(0.5, 1.0, r) * 1.3
    elif shape in ("islands", "volcanic"):
        isl = wm.v_cont.fbm2(wx / (520.0 * cs), wz / (520.0 * cs), 5)
        grp = wm.v_massif.fbm2(x / (2300.0 * cs) + 13.0, z / (2300.0 * cs) - 41.0, 2)
        e = (dx ** 4 + dz ** 4) ** 0.25 + ragged * 0.12
        land = isl * 0.95 + grp * 0.3 - (0.14 if shape == "islands" else 0.2) - smoothstep(0.80, 1.02, e) * 0.9
    else:
        cont = wm.v_cont.fbm2(wx / (1500.0 * cs), wz / (1500.0 * cs), 5)
        e = (dx ** 4 + dz ** 4) ** 0.25 + ragged * 0.16
        lo, hi, k = P["edge"]
        land = cont * 0.62 + 0.34 + P["land_extra"] - smoothstep(lo, hi, e) * k
    land += P["land_bias"]
    # mountain ranges along the zero lines of a slow noise, broken by passes; lone massifs
    mr = 1250.0 * cs
    belt = 1.0 - abs(wm.v_range.fbm2(wx / mr + 31.0, wz / mr - 17.0, 3))
    lo_b = 0.895 - 0.035 * P["mtn_more"]
    mm = smoothstep(lo_b, lo_b + 0.09, belt)
    mm *= 0.35 + 0.65 * smoothstep(-0.18, 0.2, wm.v_massif.fbm2(x / 420.0 - 55.0, z / 420.0 + 91.0, 2))
    ms = 0.30 - 0.06 * P["mtn_more"]
    mm = max(mm, smoothstep(ms, ms + 0.22, wm.v_massif.fbm2(x / 650.0, z / 650.0, 2)) * 0.85)
    if P["coast_mtn"]:
        # mountains straight out of the sea (the fjord coasts)
        cm = smoothstep(0.0, 0.07, land) * (1.0 - smoothstep(0.22, 0.5, land))
        mm = max(mm, cm * P["coast_mtn"] * (0.6 + 0.4 * wm.v_massif.noise2(x / 300.0 + 7.0, z / 300.0 - 3.0)))
    mm *= smoothstep(0.03, 0.2, land)
    cl = P["clim_scale"]
    temp = clamp(z / W * 0.74 + wm.v_temp.fbm2(wx / (1200.0 * cl), wz / (1200.0 * cl), 3) * 0.30 + 0.10 + P["temp_shift"])
    hum = 0.5 + wm.v_hum.fbm2(wx / (950.0 * cl) + 500.0, wz / (950.0 * cl) - 300.0, 3) * 0.78 + P["hum_shift"]
    if P["dry_interior"]:
        hum -= P["dry_interior"] * (1.0 - smoothstep(0.15, 0.7, r))     # far from any sea the air is dry
    hum = clamp(hum)
    blight = wm.v_blight.fbm2(x / (1400.0 * cl) + 900.0, z / (1400.0 * cl) + 900.0, 3) - P["blight_less"]
    hilly = clamp(0.5 + wm.v_hilly.fbm2(x / (820.0 * cl), z / (820.0 * cl), 2) * 1.1 + P["hilly_shift"])
    m0 = 0.18 - P["mesa_more"]
    mesa = smoothstep(m0, m0 + 0.24, wm.v_mesa.fbm2(x / 760.0, z / 760.0, 2)) * (0.35 + 0.65 * smoothstep(0.55, 0.8, temp))
    u0 = 0.15 - P["uplift_more"]
    uplift = smoothstep(u0, u0 + 0.4, wm.v_uplift.fbm2(x / 1700.0 + 300.0, z / 1700.0, 2)) * smoothstep(0.1, 0.3, land)
    return (land, mm, temp, hum, blight, hilly, mesa, uplift)


def climate(wm, x, z):
    """(temperature, humidity) of a world with land options, straight from the noise (the weather samples it widely)."""
    P = wm.P
    W = wm.size
    cs = P["cont_scale"]
    ws = 1100.0 * cs
    wa = 260.0 * P["warp"] * math.sqrt(cs)
    wx = x + wm.v_warp.fbm2(x / ws, z / ws, 3) * wa
    wz = z + wm.v_warp.fbm2(x / ws + 77.0, z / ws - 33.0, 3) * wa
    cl = P["clim_scale"]
    temp = clamp(z / W * 0.74 + wm.v_temp.fbm2(wx / (1200.0 * cl), wz / (1200.0 * cl), 3) * 0.30 + 0.10 + P["temp_shift"])
    hum = 0.5 + wm.v_hum.fbm2(wx / (950.0 * cl) + 500.0, wz / (950.0 * cl) - 300.0, 3) * 0.78 + P["hum_shift"]
    if P["dry_interior"]:
        dx = (wx / W - 0.5) * 2.0
        dz = (wz / W - 0.5) * 2.0
        r = math.sqrt(dx * dx + dz * dz) + wm.v_cliff.fbm2(x / 520.0 + 61.0, z / 520.0 - 23.0, 3) * 0.22
        hum -= P["dry_interior"] * (1.0 - smoothstep(0.15, 0.7, r))
    return temp, clamp(hum)


# ================================================================================================ volcanoes
def _volcano(wm, i, j):
    key = (i, j)
    v = wm._volc.get(key)
    if v is not None or key in wm._volc:
        return v
    s = wm.seed
    v = None
    if hash01(s, "volc", i, j) < 0.62 * wm.P["volcanoes"]:
        cx = i * VOLC_CELL + 110 + hash01(s, "volcx", i, j) * (VOLC_CELL - 220)
        cz = j * VOLC_CELL + 110 + hash01(s, "volcz", i, j) * (VOLC_CELL - 220)
        if 140 < cx < wm.size - 140 and 140 < cz < wm.size - 140:
            R = 95.0 + 120.0 * hash01(s, "volcr", i, j)
            peak = 30.0 + 38.0 * hash01(s, "volch", i, j)
            cr = 0.12 * R + 5.0
            depth = 7.0 + 6.0 * hash01(s, "volcd", i, j)
            awake = hash01(s, "volca", i, j) < 0.65
            v = (cx, cz, R, peak, cr, depth, awake)
    if len(wm._volc) > 4096:
        wm._volc.clear()
    wm._volc[key] = v
    return v


def cone(wm, x, z):
    """(height of the cone above the sea, lava level in its crater or None, how far up the cone 0..1) - or None."""
    gx, gz = int(x // VOLC_CELL), int(z // VOLC_CELL)
    best = None
    for i in (gx - 1, gx, gx + 1):
        for j in (gz - 1, gz, gz + 1):
            v = _volcano(wm, i, j)
            if v is None:
                continue
            cx, cz, R, peak, cr, depth, awake = v
            d = math.hypot(x - cx, z - cz)
            if d >= R * 1.3:
                continue
            # no perfect circles: the flanks reach further out along old lava flows, less far elsewhere
            ang = math.atan2(z - cz, x - cx)
            lobe = wm.L_sker.noise2(math.cos(ang) * 1.6 + i * 7.3, math.sin(ang) * 1.6 + j * 3.1)
            de = d / (1.0 + 0.28 * lobe * smoothstep(cr, cr * 3.0, d)) + wm.L_sker.noise2(x / 23.0, z / 23.0) * 4.0
            if de >= R:
                continue
            t = 1.0 - max(0.0, de) / R
            hc = peak * t ** 1.55
            hc *= 1.0 + 0.08 * math.sin(ang * 9.0 + d / 7.0) * (1.0 - t)        # gullies down the flanks
            lava = None
            if d < cr:
                rim = peak * (1.0 - cr / R) ** 1.55
                fl = rim - depth
                hc = fl + (rim - fl) * (d / cr) ** 3                          # a bowl with steep inner walls
                if awake:
                    lava = int(math.floor(SEA - 2.0 + fl + 1.6))             # a pool over the crater floor
            if best is None or hc > best[0]:
                best = (hc, lava, t)
    return best


# ================================================================================================ heights
def _canyon(wm, x, z, land):
    """The canyonlands: a high tableland and the open desert floor meeting at stepped cliffs, canyons cut down to the floor."""
    m = wm.L_mesa.fbm2(x / 560.0, z / 560.0, 3) + wm.L_mesa.noise2(x / 120.0 + 9.1, z / 120.0 - 3.3) * 0.12
    hi_k = smoothstep(-0.06, 0.04, m)
    floor = SEA + 5.0 + min(land, 0.6) * 6.0
    top = SEA + 24.0 + min(land, 0.8) * 14.0 + max(0.0, m) * 18.0
    hh = floor + (top - floor) * hi_k
    # the cliffs are cut in layers: benches and stepped walls
    t = (hh - floor) / 5.0
    fl = math.floor(t)
    hh = floor + (fl + smoothstep(0.78, 1.0, t - fl)) * 5.0
    q = wm.L_canyon
    wx = x + q.fbm2(x / 260.0 + 5.5, z / 260.0, 2) * 70.0
    wz = z + q.fbm2(x / 260.0, z / 260.0 - 4.4, 2) * 70.0
    c = 1.0 - abs(q.fbm2(wx / 420.0, wz / 420.0, 3))
    ck = smoothstep(0.945, 0.985, c)
    if ck > 0.0 and hh > SEA + 4.0:
        cf = SEA + 3.0
        d = (hh - cf) * (1.0 - ck)
        hh = cf + math.floor(d / 4.0) * 4.0 + (d % 4.0) * smoothstep(0.6, 1.0, (d % 4.0) / 4.0)
    return hh


def _fjord(wm, x, z, h, land):
    if land > 0.24:
        return h
    q = wm.L_fjord
    wx = x + q.fbm2(x / 300.0 + 3.3, z / 300.0, 2) * 90.0
    wz = z + q.fbm2(x / 300.0, z / 300.0 - 7.7, 2) * 90.0
    f = 1.0 - abs(q.fbm2(wx / 340.0, wz / 340.0, 3))
    k = smoothstep(0.935, 0.975, f) * (1.0 - smoothstep(0.05, 0.24, land))     # the sounds reach inland from the coast
    if k <= 0.0:
        return h
    floor = SEA - 4.0 - 14.0 * k
    if h <= floor:
        return h
    return h + (floor - h) * min(1.0, k * 1.6)


def base_height(wm, x, z, f, soft_top):
    """Natural height (before rivers, towns and roads) of a world with land options."""
    land, mm, temp, hum, blight, hilly, mesa, uplift = f
    P = wm.P
    det = wm.v_detail.fbm2(x / 30.0, z / 30.0, 2) * P["detail_amp"]
    vc = cone(wm, x, z) if P["volcanoes"] else None
    if land < 0:
        deep = smoothstep(0.0, 0.32, -land)
        h = max(8.0, SEA - 1.6 - deep * 36.0 * P["sea_depth"] + det * 1.6)
        if P["skerries"] and land > -0.08:
            sk = wm.L_sker.noise2(x / 38.0, z / 38.0)
            if sk > 0.42:
                h = max(h, SEA - 0.5 + (sk - 0.42) * 16.0 * smoothstep(-0.08, -0.01, land))
        if vc is not None:
            h = max(h, SEA - 3.0 + vc[0])
        return min(120.0, max(8.0, soft_top(h)))
    h = SEA + 0.4 + land * 17.0 * P["land_amp"]
    if P["canyons"]:
        # the tableland replaces hills and mesas; near the coast it comes down to the sea
        lw = smoothstep(0.0, 0.12, land)
        h = h * (1.0 - lw) + _canyon(wm, x, z, land) * lw
        h += wm.v_hill.fbm2(x / 230.0, z / 230.0, 4) * 2.0 * P["hill_amp"]
        if mm > 0.002:
            r = wm.v_ridge.ridged2(x / 290.0, z / 290.0, 4)
            h += mm * (10.0 + (r ** 1.7) * 66.0) * P["mtn_amp"]
    else:
        cl = wm.v_cliff.noise2(x / 420.0, z / 420.0) * 0.5 + 0.5
        if cl > 0.58 and P["sea_cliffs"]:
            h += smoothstep(0.58, 0.8, cl) * smoothstep(0.004, 0.016, land) * 9.0 * P["sea_cliffs"]
        hillw = smoothstep(0.02, 0.22, land)
        h += wm.v_hill.fbm2(x / 230.0, z / 230.0, 4) * (4.0 + 15.0 * hilly) * hillw * P["hill_amp"]
        h += uplift * 16.0 * P["uplift_amp"]
        if P["plateau"] and uplift > 0.05:
            # tablelands raised in broad steps, with escarpments between the steps
            hh = h + uplift * 12.0 * P["plateau"]
            t = (hh - SEA) / 9.0
            fl = math.floor(t)
            ht = SEA + (fl + smoothstep(0.7, 1.0, t - fl)) * 9.0
            k = smoothstep(0.05, 0.4, uplift)
            h = hh + (ht - hh) * k
        if mm > 0.002:
            r = wm.v_ridge.ridged2(x / 290.0, z / 290.0, 4)
            h += mm * (10.0 + (r ** 1.7) * 66.0) * P["mtn_amp"]
        if mesa > 0.01 and land > 0.02:
            step = P["mesa_step"] or (7.0 if temp > 0.55 else 5.0)
            hh = h + mesa * 10.0
            t = (hh - SEA) / step
            fl = math.floor(t)
            ht = SEA + (fl + smoothstep(0.72, 1.0, t - fl)) * step
            h = h + (ht - h) * mesa
        if P["valleys"]:
            v = 1.0 - abs(wm.L_valley.fbm2(x / 700.0, z / 700.0, 3))
            vk = smoothstep(0.86, 0.975, v) * smoothstep(0.02, 0.15, land)
            if vk > 0.0:
                vf = SEA + 5.0 + 6.0 * hilly
                if h > vf:
                    h -= (h - vf) * vk * 0.9
    if P["fjords"]:
        h = _fjord(wm, x, z, h, land)
    if vc is not None:
        h = max(h, SEA - 2.0 + vc[0])
    h += det * 2.0
    if blight > 0.36:
        h = h * 0.8 + (SEA + 4) * 0.2 + wm.n_misc.noise2(x / 18.0, z / 18.0) * 2.0
    return min(120.0, max(8.0, soft_top(h)))


# ================================================================================================ what a column carries
def glacier(wm, x, z, h, f):
    """Thickness of the ice over a column (0: none) - ice sheets in the coldest land, glaciers up high."""
    g = wm.P["glaciers"]
    if not g or h <= WATER + 1:
        return 0
    t = f[2] - max(0.0, h - 70.0) / 85.0
    thr = -0.02 + 0.09 * g + 0.04 * wm.L_ice.noise2(x / 90.0, z / 90.0)
    if t >= thr:
        return 0
    return int(2 + min(6.0, (thr - t) * 60.0))


def post_column(wm, x, z, h, biome, info, f, rdist):
    """A column of a world with land options, after WorldMap2.column: lava, ice, sea ice and the biomes that follow."""
    P = wm.P
    site = info is not None and info.get("site") is not None
    road = info is not None and info.get("road") is not None
    water = info is not None and info.get("water") is not None
    if P["volcanoes"] and not site:
        vc = cone(wm, x, z)
        if vc is not None:
            hc, lava, t = vc
            if lava is not None:
                # an awake crater holds lava, never the lake the land's drainage would have filled its bowl with (a
                # sleeping one keeps its crater lake)
                if info is not None and info.get("water") is not None:
                    info.pop("water", None)
                    info.pop("fall", None)
                water = False
                biome = B["volcanic"]
                if h < lava:
                    info = info if info is not None else {}
                    info["lava"] = lava
            elif not water and h > SEA + 2 and t > 0.42 + 0.18 * wm.L_wet.noise2(x / 34.0 + 3.0, z / 34.0):
                biome = B["volcanic"]                    # black rock and ash on the upper slopes, green below
    if P["glaciers"] and not site and not road and not water and h > WATER + 1:
        ice = glacier(wm, x, z, h, f)
        if ice:
            info = info if info is not None else {}
            info["ice"] = ice
            if biome not in (B["snowy_peaks"],):
                biome = B["snowy_peaks"] if h > 78 else B["tundra"]
    if P["sea_ice"] and biome in (B["ocean"], B["deep_ocean"]) and not site:
        if f[2] + 0.05 * wm.L_ice.noise2(x / 60.0 + 4.0, z / 60.0) < 0.1:
            info = info if info is not None else {}
            info["sea_ice"] = 1
    if P["wetlands"] and not site and not road and rdist is not None and rdist < 46.0 and h <= SEA + 5:
        if biome in (B["plains"], B["meadow"], B["forest"], B["birch_forest"], B["savanna"], B["dark_forest"], B["autumn_forest"]):
            if wm.L_wet.noise2(x / 70.0, z / 70.0) > -0.25 - 0.5 * f[3]:
                biome = B["swamp"]
    if P["canyons"]:
        # the canyon country is dry: red badlands on the tableland, dry grass and scrub on the floors
        if biome in (B["desert"], B["savanna"], B["plains"], B["meadow"], B["forest"], B["birch_forest"]) and h > SEA + 14:
            biome = B["badlands"]
        elif biome in (B["plains"], B["meadow"], B["forest"], B["birch_forest"], B["dark_forest"], B["autumn_forest"]):
            biome = B["savanna"] if f[2] > 0.42 else B["highlands"]
    return h, biome, info
