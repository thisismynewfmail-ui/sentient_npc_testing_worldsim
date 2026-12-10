"""Macro world, generation version 2.

Continents with domain-warped coastlines (bays, peninsulas, islands) and stretches of sea cliff; long mountain
ranges along ridged belts and lone massifs; rolling hills whose roughness varies by region; uplifted plateaus
whose edges break into escarpments, and terraced mesas in the hot dry lands.  The land is drained as a real
river network: depressions are filled (priority flood) so every drop of rain has a way to the sea, flow is
accumulated downhill, and the strongest flows become rivers that gather tributaries, widen toward their
mouths and step down through rapids and waterfalls (each river carries its own water level).  Basins that
fill become lakes with natural shores.  28 biomes follow temperature (latitude, altitude), humidity and the
shape of the land.  Town sites are chosen for flat ground, fresh water, coasts and shelter; roads are routed
along valleys (A* over the terrain, crossing rivers on bridges, merging into trunk roads); and the land holds
the sites of a lost age - vaults, overgrown temples, ziggurats, mountain gates and stone circles.

worldmap.WorldMap is generation version 1, frozen for old saves; this class only overrides.  Everything is a
pure function of (seed, features), so the chunk generator processes reproduce the main process exactly.
"""
import heapq
import math
import random
from collections import deque

from ..core.noise import Perlin
from ..core.rng import hash64, smoothstep, clamp, seg_dist
from .worldmap import WorldMap, H, SEA, WATER, LATTICE, BIOMES, BIOME_ID

N8 = ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1))
SQ2 = math.sqrt(2.0)
B = BIOME_ID

# the kinds of ancient site and the biomes each belongs in (structures are built in build/ancient.py)
POI_KINDS = {
    "ancient_vault": ("plains", "meadow", "forest", "highlands", "birch_forest", "autumn_forest", "taiga", "savanna", "cherry_grove",
                      "dark_forest", "giant_taiga", "tundra"),
    "overgrown_temple": ("jungle", "bamboo_forest", "swamp", "dark_forest", "cherry_grove"),
    "ziggurat": ("desert", "badlands", "savanna", "tropical_beach"),
    "mountain_gate": ("mountains", "alpine_meadow", "snowy_peaks", "highlands", "snowy_taiga", "volcanic"),
    "stone_circle": ("plains", "meadow", "highlands", "tundra", "alpine_meadow", "autumn_forest", "snowy_taiga"),
    "dragon_shrine": ("volcanic", "badlands", "wasteland", "bamboo_forest"),
}


def soft_top(h):
    """Peaks approach the build limit smoothly instead of being cut flat."""
    if h > 100.0:
        return 100.0 + 20.0 * math.tanh((h - 100.0) / 20.0)
    return h


def chaikin(pts, ws, lvs, iters=2):
    """Smooth a polyline (corner cutting).  Widths are interpolated; levels never rise: each cut point takes the
    level of the original point on its side, so a level drop happens in the middle of the original segment."""
    for _ in range(iters):
        if len(pts) < 3:
            break
        npts, nws, nlv = [pts[0]], [ws[0]], [lvs[0]]
        for i in range(len(pts) - 1):
            (ax, az), (bx, bz) = pts[i], pts[i + 1]
            npts.append((ax * 0.75 + bx * 0.25, az * 0.75 + bz * 0.25))
            nws.append(ws[i] * 0.75 + ws[i + 1] * 0.25)
            nlv.append(lvs[i])
            npts.append((ax * 0.25 + bx * 0.75, az * 0.25 + bz * 0.75))
            nws.append(ws[i] * 0.25 + ws[i + 1] * 0.75)
            nlv.append(lvs[i + 1])
        npts.append(pts[-1])
        nws.append(ws[-1])
        nlv.append(lvs[-1])
        pts, ws, lvs = npts, nws, nlv
    return pts, ws, lvs


def drainage(base, G, ocean):
    """Priority-flood depression filling (Barnes et al.) with a FIFO for flats, so drainage directions cross
    filled basins toward their outlet.  Returns (filled heights, downstream cell or -1, processing order)."""
    N = G * G
    filled = list(base)
    down = [-1] * N
    seen = bytearray(N)
    pq = []
    pit = deque()
    order = []
    cnt = 0
    for i in range(N):
        gx, gz = i % G, i // G
        if ocean[i] or gx == 0 or gz == 0 or gx == G - 1 or gz == G - 1:
            seen[i] = 1
            pq.append((filled[i], cnt, i))
            cnt += 1
    heapq.heapify(pq)
    while pq or pit:
        c = pit.popleft() if pit else heapq.heappop(pq)[2]
        order.append(c)
        cx, cz = c % G, c // G
        fc = filled[c]
        for dx, dz in N8:
            nx, nz = cx + dx, cz + dz
            if nx < 0 or nz < 0 or nx >= G or nz >= G:
                continue
            n = nz * G + nx
            if seen[n]:
                continue
            seen[n] = 1
            down[n] = c
            if base[n] <= fc:
                filled[n] = fc + 1e-5
                pit.append(n)
            else:
                filled[n] = base[n]
                heapq.heappush(pq, (base[n], cnt, n))
                cnt += 1
    return filled, down, order


def _field_rows(seed, size, opts, gz0, gz1):
    """(worker process) The slow fields and natural height of the grid cells in rows gz0..gz1-1."""
    wm = WorldMap2(seed, size, opts=opts)
    cell = wm.grid_cell
    out = []
    for gz in range(gz0, gz1):
        row = []
        z = gz * cell + cell // 2
        for gx in range(wm.G):
            x = gx * cell + cell // 2
            f = wm._fields_raw(x, z)
            row.append((f, wm.base_height(x, z, f)))
        out.append(row)
    return gz0, out


class WorldMap2(WorldMap):
    version = 2

    def __init__(self, seed, size_blocks=4096, opts=None):
        super().__init__(seed, size_blocks)
        s = self.seed
        # version-2 noise fields have their own seeds: a v2 world never shares its shape with a v1 world
        P = lambda tag: Perlin(hash64(s, "v2" + tag))
        self.v_cont, self.v_warp, self.v_range, self.v_massif = P("cont"), P("warp"), P("range"), P("massif")
        self.v_ridge, self.v_hill, self.v_hilly, self.v_detail = P("ridge"), P("hill"), P("hilly"), P("detail")
        self.v_mesa, self.v_uplift, self.v_cliff, self.v_temp = P("mesa"), P("uplift"), P("cliff"), P("temp")
        self.v_hum, self.v_blight, self.v_var, self.v_volc = P("hum"), P("blight"), P("var"), P("volc")
        self.grid_cell = 16 if self.size <= 4096 else (32 if self.size <= 16384 else 64)
        self.G = self.size // self.grid_cell
        # world options (sentient/world/options.py): the land options and the rest the map depends on; a world without
        # any is made exactly as before.  Worlds with land options - and worlds over 8192 blocks, whose continents grow
        # with the map - are shaped by sentient/world/landforms.py (self.P, its profile)
        from .options import map_opts
        self.opts = map_opts(opts) if opts else {}
        self.P = None
        if any(k in self.opts for k in ("terrain", "sea", "mountains", "rugged", "rivers", "climate", "biome_scale")) or self.size > 8192:
            from . import landforms
            self.P = landforms.profile(self.opts, self.size)
            landforms.attach(self)
        self.lakes2 = []          # [{"id", "level", "cells": [cell index], "depth": [cells to the shore]}]
        self.lake_cells = {}      # cell index -> lake id
        self.lake_depth = {}      # cell index -> distance to the shore in cells (0 at the edge)
        self.rim = {}             # cell index of dry land next to a lake -> [(level, lake cell index)]
        self.pois = []            # ancient sites: {"id", "kind", "x", "z", "y", "rot", "seed", "biome", ...}
        self.falls = []           # waterfalls: {"x", "z", "top", "bottom"}
        self._grid_data = None    # build-time drainage grid (heights, masks), used by sites and roads

    # ================================================================== slow fields
    def _fields_raw(self, x, z):
        if self.P is not None:
            from .landforms import fields
            return fields(self, x, z)
        W = self.size
        wx = x + self.v_warp.fbm2(x / 1100.0, z / 1100.0, 3) * 260.0
        wz = z + self.v_warp.fbm2(x / 1100.0 + 77.0, z / 1100.0 - 33.0, 3) * 260.0
        cont = self.v_cont.fbm2(wx / 1500.0, wz / 1500.0, 5)
        # the sea closes in toward the map edge along a ragged, warped line (never a visible square)
        dx = (wx / W - 0.5) * 2.0
        dz = (wz / W - 0.5) * 2.0
        e = (dx ** 4 + dz ** 4) ** 0.25 + self.v_cliff.fbm2(x / 520.0 + 61.0, z / 520.0 - 23.0, 3) * 0.16
        land = cont * 0.62 + 0.34 - smoothstep(0.70, 1.02, e) * 1.1
        # mountain ranges along the zero lines of a slow noise (long branching chains), and lone massifs
        belt = 1.0 - abs(self.v_range.fbm2(wx / 1250.0 + 31.0, wz / 1250.0 - 17.0, 3))
        mm = smoothstep(0.895, 0.985, belt)
        # chains are broken by passes and saddles (where roads and travellers cross), never one endless wall
        mm *= 0.35 + 0.65 * smoothstep(-0.18, 0.2, self.v_massif.fbm2(x / 420.0 - 55.0, z / 420.0 + 91.0, 2))
        mm = max(mm, smoothstep(0.30, 0.52, self.v_massif.fbm2(x / 650.0, z / 650.0, 2)) * 0.85)
        mm *= smoothstep(0.03, 0.2, land)
        temp = clamp(z / W * 0.74 + self.v_temp.fbm2(wx / 1200.0, wz / 1200.0, 3) * 0.30 + 0.10)
        hum = clamp(0.5 + self.v_hum.fbm2(wx / 950.0 + 500.0, wz / 950.0 - 300.0, 3) * 0.78)
        blight = self.v_blight.fbm2(x / 1400.0 + 900.0, z / 1400.0 + 900.0, 3)
        hilly = clamp(0.5 + self.v_hilly.fbm2(x / 820.0, z / 820.0, 2) * 1.1)
        mesa = smoothstep(0.18, 0.42, self.v_mesa.fbm2(x / 760.0, z / 760.0, 2)) * (0.35 + 0.65 * smoothstep(0.55, 0.8, temp))
        uplift = smoothstep(0.15, 0.55, self.v_uplift.fbm2(x / 1700.0 + 300.0, z / 1700.0, 2)) * smoothstep(0.1, 0.3, land)
        return (land, mm, temp, hum, blight, hilly, mesa, uplift)

    def _lattice(self, ix, iz):
        key = (ix, iz)
        v = self._lat_cache.get(key)
        if v is not None:
            return v
        v = self._fields_raw(ix * LATTICE, iz * LATTICE)
        if len(self._lat_cache) > 250000:
            self._lat_cache.clear()
        self._lat_cache[key] = v
        return v

    def slow_fields(self, x, z):
        fx = x / LATTICE
        fz = z / LATTICE
        ix = math.floor(fx)
        iz = math.floor(fz)
        tx = fx - ix
        tz = fz - iz
        a = self._lattice(ix, iz)
        b = self._lattice(ix + 1, iz)
        c = self._lattice(ix, iz + 1)
        d = self._lattice(ix + 1, iz + 1)
        out = []
        for k in range(8):
            top = a[k] + (b[k] - a[k]) * tx
            bot = c[k] + (d[k] - c[k]) * tx
            out.append(top + (bot - top) * tz)
        return out

    def climate_at(self, x, z):
        if self.P is not None:
            from .landforms import climate
            return climate(self, x, z)               # (worlds with land options: straight from the noise, no lattice)
        f = self.slow_fields(x, z)
        return f[2], f[3]

    # ================================================================== the shape of the land
    def base_height(self, x, z, fields=None):
        if self.P is not None:
            from .landforms import base_height
            return base_height(self, x, z, fields if fields is not None else self.slow_fields(x, z), soft_top)
        land, mm, temp, hum, blight, hilly, mesa, uplift = fields if fields is not None else self.slow_fields(x, z)
        det = self.v_detail.fbm2(x / 30.0, z / 30.0, 2)
        if land < 0:
            deep = smoothstep(0.0, 0.32, -land)
            return max(8.0, SEA - 1.6 - deep * 36.0 + det * 1.6)
        h = SEA + 0.4 + land * 17.0
        # sea cliffs: where the cliff field is high the land rises steeply right behind the shore
        cl = self.v_cliff.noise2(x / 420.0, z / 420.0) * 0.5 + 0.5
        if cl > 0.58:
            h += smoothstep(0.58, 0.8, cl) * smoothstep(0.004, 0.016, land) * 9.0
        hillw = smoothstep(0.02, 0.22, land)
        h += self.v_hill.fbm2(x / 230.0, z / 230.0, 4) * (4.0 + 15.0 * hilly) * hillw
        h += uplift * 16.0
        if mm > 0.002:
            r = self.v_ridge.ridged2(x / 290.0, z / 290.0, 4)
            h += mm * (10.0 + (r ** 1.7) * 66.0)
        # terraces: flat steps with cliffs between - mesas in the hot lands, escarpments elsewhere
        if mesa > 0.01 and land > 0.02:
            step = 7.0 if temp > 0.55 else 5.0
            hh = h + mesa * 10.0
            t = (hh - SEA) / step
            fl = math.floor(t)
            ht = SEA + (fl + smoothstep(0.72, 1.0, t - fl)) * step
            h = h + (ht - h) * mesa
        h += det * 2.0
        if blight > 0.36:
            h = h * 0.8 + (SEA + 4) * 0.2 + self.n_misc.noise2(x / 18.0, z / 18.0) * 2.0
        return min(120.0, max(8.0, soft_top(h)))

    def biome_from(self, h, fields, river=False, x=0.0, z=0.0):
        land, mm, temp, hum, blight, hilly, mesa, uplift = fields
        if river:
            return B["river"]
        if h < SEA - 14:
            return B["deep_ocean"]
        if h < SEA - 0.5:
            return B["ocean"]
        t = temp - max(0.0, h - 70.0) / 85.0
        if blight > 0.36 and h < 92:
            return B["wasteland"]
        snow_h = 92.0 + temp * 26.0
        if h >= snow_h:
            return B["snowy_peaks"]
        if mm > 0.25 and h > 64 and self.v_volc.noise2(x / 520.0, z / 520.0) > 0.62:
            return B["volcanic"]
        if h >= snow_h - 14.0 and mm > 0.15:
            return B["alpine_meadow"] if (hum > 0.32 and t > 0.1) else B["mountains"]
        if h >= 86 and mm > 0.3:
            return B["mountains"]
        if h <= SEA + 2.4 and land < 0.08:
            if t > 0.66:
                return B["tropical_beach"]
            return B["beach"] if t > 0.2 else B["snowy_taiga"]
        if t < 0.16:
            return B["snowy_taiga"] if hum > 0.5 else B["tundra"]
        if t < 0.30:
            if hum > 0.68:
                return B["giant_taiga"]
            if t < 0.22 and hum > 0.4:
                return B["snowy_taiga"]
            return B["taiga"] if hum > 0.28 else B["tundra"]
        var = self.v_var.noise2(x / 360.0, z / 360.0)
        if t > 0.70:
            if hum < 0.30:
                return B["badlands"] if (mesa > 0.35 or uplift > 0.45) else B["desert"]
            if hum < 0.38 and mesa > 0.3:
                return B["badlands"]
            if hum < 0.56:
                return B["savanna"]
            if hum > 0.66:
                return B["bamboo_forest"] if var > 0.32 else B["jungle"]
            return B["jungle"] if hum > 0.62 else B["savanna"]
        if hum > 0.72 and h < SEA + 6:
            return B["swamp"]
        if hum > 0.64:
            return B["dark_forest"] if var > -0.3 else B["autumn_forest"]
        if hum > 0.46:
            if var < -0.28:
                return B["autumn_forest"]
            if var < -0.06:
                return B["birch_forest"]
            if var > 0.42 and t > 0.42:
                return B["cherry_grove"]
            return B["forest"]
        if h > 72 and hilly > 0.55:
            return B["highlands"]
        if hum > 0.33:
            return B["meadow"] if self.n_misc.noise2(x / 260.0 + 40.0, z / 260.0) > 0.05 else B["plains"]
        return B["plains"]

    # ================================================================== spatial index (rivers, roads, sites)
    def rebuild_index(self):
        self._seg_index = {}
        self._site_index = {}
        for ri, r in enumerate(self.rivers):
            pts = r["pts"]
            for i in range(len(pts) - 1):
                w = r["w"][i]
                self._index_segment("river", (ri, i), pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], w + 40)
        for ri, rd in enumerate(self.roads):
            pts = rd["pts"]
            for i in range(len(pts) - 1):
                self._index_segment("road", (ri, i), pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], rd["w"] + 6)
        for si, st in enumerate(self.sites):
            pad = st["r"] * 1.65 + 4
            self._index_segment("site", si, st["x"], st["z"], st["x"], st["z"], pad)

    def _rebuild_lakes(self):
        self.lake_cells = {}
        self.lake_depth = {}
        self.rim = {}
        G = self.G
        for lk in self.lakes2:
            for c, d in zip(lk["cells"], lk["depth"]):
                self.lake_cells[c] = lk["id"]
                self.lake_depth[c] = d
        for c, lid in self.lake_cells.items():
            L = self.lakes2[lid]["level"]
            cx, cz = c % G, c // G
            for dx, dz in N8:
                nx, nz = cx + dx, cz + dz
                if 0 <= nx < G and 0 <= nz < G:
                    n = nz * G + nx
                    if n not in self.lake_cells:
                        self.rim.setdefault(n, []).append((L, c))

    def _lake_depth_at(self, x, z):
        cell = self.grid_cell
        G = self.G
        fx = x / cell - 0.5
        fz = z / cell - 0.5
        ix = int(math.floor(fx))
        iz = int(math.floor(fz))
        tx = fx - ix
        tz = fz - iz
        ld = self.lake_depth

        def dv(gx, gz):
            if 0 <= gx < G and 0 <= gz < G:
                return ld.get(gz * G + gx, -1.0) + 1.0
            return 0.0
        a, b, c, d = dv(ix, iz), dv(ix + 1, iz), dv(ix, iz + 1), dv(ix + 1, iz + 1)
        return (a * (1 - tx) + b * tx) * (1 - tz) + (c * (1 - tx) + d * tx) * tz

    # ================================================================== a column of the final terrain
    def column(self, x, z, fields=None):
        """Final terrain for a column: (height:int, biome_id, info).  info carries, when present: "water" (the
        water surface of a river or lake), "fall" (top of a waterfall curtain in this column), "site" and
        "site_k" (a town and how far into its flattened ground), "road" and "bridge" (deck height)."""
        if fields is None:
            fields = self.slow_fields(x, z)
        h = self.base_height(x, z, fields)
        info = None
        river = False
        water_level = None
        fall = None
        rdist = None                                    # (worlds with land options: how far from the nearest river's edge)
        track = self.P is not None
        cell = self.grid_cell
        G = self.G
        gx = int(x // cell)
        gz = int(z // cell)
        ci = gz * G + gx if (0 <= gx < G and 0 <= gz < G) else -1
        # lakes fill their basins: water where the land lies below the lake level, deeper toward the middle
        if ci >= 0 and self.lake_cells:
            lid = self.lake_cells.get(ci)
            if lid is not None:
                L = self.lakes2[lid]["level"]
                if h < L:
                    h = min(h, L - 1.0 - self._lake_depth_at(x, z) * 1.6)
                    water_level = L
                    river = True
            else:
                rim = self.rim.get(ci)
                if rim:
                    for L, lc in rim:
                        lx0 = (lc % G) * cell
                        lz0 = (lc // G) * cell
                        ddx = max(lx0 - x, 0.0, x - (lx0 + cell))
                        ddz = max(lz0 - z, 0.0, z - (lz0 + cell))
                        if ddx * ddx + ddz * ddz < 12.25:
                            h = max(h, L + 1.0)          # a lip of shore keeps the lake in
        feats = self._seg_index.get((int(x) // 64, int(z) // 64))
        if feats:
            # rivers carve their valleys; the water surface steps down along the river
            best = None
            min_bank = None
            for kind, ref in feats:
                if kind != "river":
                    continue
                ri, i = ref
                r = self.rivers[ri]
                a = r["pts"][i]
                b_ = r["pts"][i + 1]
                d, t = seg_dist(x, z, a[0], a[1], b_[0], b_[1])
                w = r["w"][i] + (r["w"][i + 1] - r["w"][i]) * t
                if track and (rdist is None or d - w < rdist):
                    rdist = d - w
                lv = r["lv"]
                lvl = lv[i] if t < 0.5 else lv[i + 1]
                bank = 5.0 + min(28.0, max(0.0, h - lvl) * 0.75)
                if d >= w + bank:
                    continue
                if d < w:
                    if best is None or d / w < best[0]:
                        best = (d / w, d, w, lvl, r, i, t, a, b_)
                else:
                    k = smoothstep(w, w + bank, d)
                    h = min(h, (lvl + 0.4) + (h - (lvl + 0.4)) * k)
                    if d < w + 3.0:
                        lb = lvl + 1.0
                        if t >= 0.5 and lv[i] > lv[i + 1]:
                            # just below a waterfall the banks stay at the upper level: cliffs flank the falls
                            seg = math.hypot(b_[0] - a[0], b_[1] - a[1])
                            if (t - 0.5) * seg < 2.5:
                                lb = lv[i] + 1.0
                        if min_bank is None or lb > min_bank:
                            min_bank = lb
            if best is not None:
                _, d, w, lvl, r, i, t, a, b_ = best
                lv = r["lv"]
                bed = lvl - 1.0 - min(3.0, w * 0.4)
                drop = lv[i] - lv[i + 1]
                if drop >= 2 and t >= 0.5:
                    seg = math.hypot(b_[0] - a[0], b_[1] - a[1])
                    past = (t - 0.5) * seg
                    if past < 1.6:
                        fall = lv[i]                 # the waterfall curtain right below the lip
                    if past < 4.0:
                        bed -= 2.0 * (1.0 - past / 4.0)  # a plunge pool under the falls
                h = min(h, bed + (d / w) * 1.2)
                river = True
                water_level = lvl if water_level is None else max(water_level, lvl)
            elif min_bank is not None and water_level is None:
                h = max(h, min_bank)                    # banks hold the river in
            # towns level their ground
            for kind, ref in feats:
                if kind != "site":
                    continue
                st = self.sites[ref]
                d = math.hypot(x - st["x"], z - st["z"])
                R = st["r"]
                if d < R * 1.35 + R * 0.3:
                    # the levelled ground meets the land along an irregular edge, never in neat rings
                    reach = R * (1.35 + 0.3 * (self.n_misc.noise2(x / 37.0 + 11.0, z / 37.0 - 7.0) * 0.5 + 0.5))
                    if d >= reach:
                        continue
                    k = smoothstep(R * 0.9, reach, d)
                    base = st["h"]
                    nh = base + (h - base) * k
                    if water_level is not None and d < R * 0.95:
                        if st.get("keep_water"):
                            nh = h                       # the town keeps its river (canals and bridges)
                        else:
                            water_level = None
                            river = False
                            fall = None
                    h = nh
                    if info is None:
                        info = {}
                    info["site"] = ref
                    info["site_k"] = k
            # roads (towns pave their own streets)
            rbest = None
            for kind, ref in feats:
                if kind != "road":
                    continue
                ri, i = ref
                rd = self.roads[ri]
                a = rd["pts"][i]
                b_ = rd["pts"][i + 1]
                d, t = seg_dist(x, z, a[0], a[1], b_[0], b_[1])
                w = rd["w"]
                if d < w + 3.5 and (rbest is None or d < rbest[0]):
                    rbest = (d, ri, i, t, w)
            if rbest is not None:
                d, ri, i, t, w = rbest
                rd = self.roads[ri]
                hs = rd["h"]
                rh = hs[i] + (hs[i + 1] - hs[i]) * t
                if info is None:
                    info = {}
                if d < w:
                    info["road"] = ri
                    if water_level is not None:
                        info["bridge"] = int(round(max(water_level + 2, rh)))   # over the water, never a dam
                    else:
                        h = rh
                elif water_level is None:
                    k = smoothstep(w, w + 3.5, d)
                    h = rh + (h - rh) * k
        hi = int(math.floor(h))
        if hi < 2:
            hi = 2
        if hi > H - 6:
            hi = H - 6
        if water_level is not None and hi >= water_level:
            water_level = None                          # (a town lifted the ground over it)
            river = False
            fall = None
        biome = self.biome_from(hi, fields, river, x, z)
        if water_level is not None:
            if info is None:
                info = {}
            info["water"] = water_level
            if fall is not None and fall > water_level:
                info["fall"] = fall
        if track:
            from .landforms import post_column
            return post_column(self, x, z, hi, biome, info, fields, rdist)
        return hi, biome, info

    # ================================================================== world creation
    def town_target(self):
        if self.size <= 8192:
            n = int(150 * (self.size / 4096.0) ** 1.3)
        else:
            n = int(369 * (self.size / 8192.0) ** 1.12)       # the largest worlds: more towns, with more wild land between
        d = self.opts.get("density", 0.0)
        if d:
            n = int(n * (1.0 + 0.6 * d if d > 0 else 1.0 + 0.55 * d))
        return max(8, n)

    def build(self, progress=None, town_target=None):
        rng = random.Random(hash64(self.seed, "build2"))
        cell = self.grid_cell
        G = self.G
        N = G * G
        base = [0.0] * N
        hum = [0.0] * N
        mmv = [0.0] * N
        fields = [None] * N
        ocean = bytearray(N)
        rows = self._rows_parallel(progress) if G >= 512 else None
        for gz in range(G):
            row = rows[gz] if rows is not None else None
            for gx in range(G):
                x = gx * cell + cell // 2
                z = gz * cell + cell // 2
                i = gz * G + gx
                if row is not None:
                    f, hgt = row[gx]
                else:
                    f = self._fields_raw(x, z)
                    hgt = self.base_height(x, z, f)
                fields[i] = f
                base[i] = hgt
                hum[i] = f[3]
                mmv[i] = f[1]
                if hgt < SEA - 0.5:
                    ocean[i] = 1
            if progress and gz % 16 == 0 and rows is None:
                progress("Raising continents and mountain ranges", 0.4 * gz / G)
        rows = None
        if progress:
            progress("Draining the land", 0.4)
        filled, down, order = drainage(base, G, ocean)
        self._make_lakes(base, filled, ocean, G)
        river_cells, acc = self._make_rivers2(rng, base, filled, down, order, ocean, hum, G, cell)
        if progress:
            progress("Carving rivers and filling lakes", 0.5)
        self._grid_data = {"base": base, "ocean": ocean, "river": river_cells, "acc": acc, "mm": mmv, "filled": filled}
        self.rebuild_index()
        self._place_sites2(rng, town_target or self.town_target())
        if progress:
            progress("Surveying town sites", 0.6)
        self.rebuild_index()
        self._compute_grid2(G, cell, fields, progress)

    def _rows_parallel(self, progress=None):
        """The slow fields and heights of every grid cell, computed by worker processes a band of rows each (the largest
        worlds: a 512 x 512 grid).  Pure functions of the seed and options, so the result is exactly the sequential one;
        None if worker processes cannot be had (the caller computes them itself)."""
        import concurrent.futures as cf
        import multiprocessing
        import os
        G = self.G
        band = 32
        n = max(1, min(4, (os.cpu_count() or 2)))
        try:
            ctx = multiprocessing.get_context("spawn")
            out = [None] * G
            done = 0
            with cf.ProcessPoolExecutor(max_workers=n, mp_context=ctx) as ex:
                futs = [ex.submit(_field_rows, self.seed, self.size, self.opts, gz0, min(G, gz0 + band)) for gz0 in range(0, G, band)]
                for fu in cf.as_completed(futs):
                    gz0, rows = fu.result()
                    for k, row in enumerate(rows):
                        out[gz0 + k] = row
                    done += len(rows)
                    if progress:
                        progress("Raising continents and mountain ranges", 0.4 * done / G)
            return out
        except Exception as e:
            print("map fields in one process (%s)" % e)
            return None

    def _compute_grid2(self, G, cell, fields, progress=None):
        """Biome + height grid for the world map, from the exact fields already sampled at every cell centre."""
        hb = bytearray(G * G)
        bb = bytearray(G * G)
        river_b = B["river"]
        for gz in range(G):
            for gx in range(G):
                i = gz * G + gx
                h, b, info = self.column(gx * cell + cell // 2, gz * cell + cell // 2, fields[i])
                if info and "water" in info and h < info["water"]:
                    b = river_b if b not in (B["ocean"], B["deep_ocean"]) else b
                hb[i] = max(0, min(255, h))
                bb[i] = b
            if progress and gz % 16 == 0:
                progress("Mapping biomes", 0.6 + 0.4 * gz / G)
        self.grid = {"G": G, "cell": cell, "h": hb, "b": bb}

    # -- lakes ----------------------------------------------------------------
    def _make_lakes(self, base, filled, ocean, G):
        N = G * G
        visited = bytearray(N)
        lakes = []
        for i in range(N):
            if visited[i] or ocean[i] or filled[i] - base[i] < 0.9:
                continue
            lvl0 = filled[i]
            comp = []
            q = deque([i])
            visited[i] = 1
            while q:
                c = q.popleft()
                comp.append(c)
                cx, cz = c % G, c // G
                for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, nz = cx + dx, cz + dz
                    if 0 <= nx < G and 0 <= nz < G:
                        n = nz * G + nx
                        if not visited[n] and not ocean[n] and filled[n] - base[n] >= 0.9 and abs(filled[n] - lvl0) < 0.6:
                            visited[n] = 1
                            q.append(n)
            deepest = max(filled[c] - base[c] for c in comp)
            if len(comp) < 2 and deepest < 2.5:
                continue
            level = int(math.floor(min(filled[c] for c in comp) + 1e-3))
            if level < WATER:
                continue
            if len(comp) > G * G * 0.02:
                continue                                   # an inland sea's worth of basin: the river cuts its way out
            # distance from the shore, in cells (for the depth profile)
            cs = set(comp)
            depth = {}
            dq = deque()
            for c in comp:
                cx, cz = c % G, c // G
                if any((cz + dz) * G + cx + dx not in cs for dx, dz in N8):
                    depth[c] = 0
                    dq.append(c)
            while dq:
                c = dq.popleft()
                cx, cz = c % G, c // G
                for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    n = (cz + dz) * G + cx + dx
                    if n in cs and n not in depth:
                        depth[n] = depth[c] + 1
                        dq.append(n)
            comp.sort()
            lakes.append({"id": len(lakes), "level": level, "cells": comp, "depth": [min(5, depth.get(c, 0)) for c in comp],
                          "_score": deepest * math.sqrt(len(comp))})
        # only the deepest, widest basins hold lakes; rivers cut through the rest (breaching) - so the land
        # drains like real country instead of pooling in every hollow between the ridges
        keep = max(3, int((self.size / 1024.0) ** 2 * 1.2))
        if self.P is not None:
            keep = max(2, int(keep * self.P["lake_keep"]))
        lakes.sort(key=lambda l: -l["_score"])
        lakes = lakes[:keep]
        lakes.sort(key=lambda l: l["cells"][0])
        for k, l in enumerate(lakes):
            l["id"] = k
            l.pop("_score", None)
        self.lakes2 = lakes
        self._rebuild_lakes()

    # -- rivers ---------------------------------------------------------------
    def _make_rivers2(self, rng, base, filled, down, order, ocean, hum, G, cell):
        N = G * G
        acc = [0.25 + h for h in hum]                     # rain falls more where the air is humid
        for c in reversed(order):
            d = down[c]
            if d >= 0:
                acc[d] += acc[c]
        land_acc = sorted(acc[i] for i in range(N) if not ocean[i])
        if not land_acc:
            self.rivers = []
            return set(), acc
        pct = 0.972 if self.P is None else self.P["river_pct"]
        A = max(28.0, land_acc[int(len(land_acc) * pct)])
        is_riv = bytearray(N)
        for i in range(N):
            if acc[i] >= A and not ocean[i]:
                is_riv[i] = 1
        has_up = bytearray(N)
        for c in range(N):
            if is_riv[c] and down[c] >= 0:
                has_up[down[c]] = 1
        # the water surface a river wants at each cell: a lake's level, else the natural ground (never the filled
        # height of a basin that holds no lake: the river carves through its rim instead)
        level = [0] * N
        for i in range(N):
            lid = self.lake_cells.get(i)
            level[i] = self.lakes2[lid]["level"] if lid is not None else max(WATER, int(math.floor(base[i])))
        sources = [c for c in range(N) if is_riv[c] and not has_up[c]]
        sources.sort(key=lambda c: (-filled[c], c))
        claimed = set()
        rivers = []
        falls = []
        for s in sources:
            path = [s]
            c = s
            end_ocean = False
            while True:
                d = down[c]
                if d < 0:
                    break
                path.append(d)
                if ocean[d]:
                    end_ocean = True
                    break
                if d in claimed:
                    break
                c = d
            if len(path) < 4:
                continue
            for c in (path if not end_ocean else path[:-1]):
                claimed.add(c)
            pts, ws, lvs = [], [], []
            last = None
            for k, c in enumerate(path):
                gx, gz = c % G, c // G
                jx = ((hash64(self.seed, "rj", c) % 1000) / 1000.0 - 0.5) * cell * 0.55
                jz = ((hash64(self.seed, "rk", c) % 1000) / 1000.0 - 0.5) * cell * 0.55
                if k == 0 or (k == len(path) - 1):
                    jx = jz = 0.0
                pts.append((gx * cell + cell * 0.5 + jx, gz * cell + cell * 0.5 + jz))
                if self.P is None:
                    ws.append(clamp(1.3 + 1.2 * math.sqrt(acc[c] / A), 1.5, 8.0))
                else:
                    # broad rivers (and estuaries that widen toward the sea in the great river plains)
                    wk = self.P["river_w"]
                    if self.P["estuary"] and end_ocean:
                        wk *= 1.0 + self.P["estuary"] * 1.6 * max(0.0, (k - len(path) * 0.8) / max(1.0, len(path) * 0.2))
                    ws.append(clamp((1.3 + 1.2 * math.sqrt(acc[c] / A)) * wk, 1.5, 8.0 * min(2.4, wk)))
                lv = WATER if ocean[c] else level[c]
                if last is not None and lv > last:
                    lv = last                              # water never runs uphill
                lvs.append(lv)
                last = lv
            pts, ws, lvs = chaikin(pts, ws, lvs, 2)
            ri = len(rivers)
            rivers.append({"pts": [(round(p[0], 1), round(p[1], 1)) for p in pts], "w": [round(v, 2) for v in ws], "lv": lvs})
            for i in range(len(lvs) - 1):
                if lvs[i] - lvs[i + 1] >= 3:
                    mx = (pts[i][0] + pts[i + 1][0]) / 2.0
                    mz = (pts[i][1] + pts[i + 1][1]) / 2.0
                    falls.append({"x": round(mx, 1), "z": round(mz, 1), "top": lvs[i], "bottom": lvs[i + 1], "river": ri})
        self.rivers = rivers
        self.falls = falls
        return {i for i in range(N) if is_riv[i]}, acc

    # -- town sites -----------------------------------------------------------
    def _bfs_dist(self, seeds, G, cap):
        dist = {}
        dq = deque()
        for c in seeds:
            dist[c] = 0
            dq.append(c)
        while dq:
            c = dq.popleft()
            dc = dist[c]
            if dc >= cap:
                continue
            cx, cz = c % G, c // G
            for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                nx, nz = cx + dx, cz + dz
                if 0 <= nx < G and 0 <= nz < G:
                    n = nz * G + nx
                    if n not in dist:
                        dist[n] = dc + 1
                        dq.append(n)
        return dist

    def _place_sites2(self, rng, target):
        gd = self._grid_data
        base, ocean, river_cells, mmv = gd["base"], gd["ocean"], gd["river"], gd["mm"]
        G = self.G
        cell = self.grid_cell
        rd = self._bfs_dist(river_cells, G, 8)
        od = self._bfs_dist([i for i in range(G * G) if ocean[i]], G, 6)
        ld = self._bfs_dist(list(self.lake_cells.keys()), G, 5)
        r2 = max(2, int(round(32 / cell)) + 1)          # flatness window: about 40 blocks around
        # (the largest worlds' grid has 64-block cells: the same distances in blocks are fewer cells)
        near_r, coast_c, lake_c = ((2, 5), 4, 3) if cell <= 32 else ((1, 3), 2, 2)
        if cell > 32:
            r2 = 1
        P = self.P
        if P is not None:
            from . import landforms as LF
        cands = []
        for gz in range(3, G - 3):
            for gx in range(3, G - 3):
                i = gz * G + gx
                hgt = base[i]
                if ocean[i] or i in self.lake_cells or i in river_cells or hgt < SEA + 1 or hgt > 98:
                    continue
                mx = mn = hgt
                wet = 0
                for dz in (-r2, 0, r2):
                    for dx in (-r2, 0, r2):
                        j = (gz + dz) * G + gx + dx
                        hh = base[j]
                        mx = max(mx, hh)
                        mn = min(mn, hh)
                        if ocean[j] or j in self.lake_cells:
                            wet += 1
                allowed = 16.0 if hgt > 80 else 12.0
                if mx - mn > allowed or wet > 3:
                    continue
                score = 1.0 - (mx - mn) / allowed + rng.random() * 0.7
                dr = rd.get(i, 99)
                if near_r[0] <= dr <= near_r[1]:
                    score += 0.6                             # by a river, not on it
                elif dr < near_r[0]:
                    score -= 0.4
                if od.get(i, 99) <= coast_c:
                    score += 0.35                            # the coast: harbours and trade
                if ld.get(i, 99) <= lake_c:
                    score += 0.3
                if P is not None and (P["glaciers"] or P["volcanoes"]):
                    # nobody builds on an ice sheet or on the flanks of a volcano
                    x_, z_ = gx * cell + cell // 2, gz * cell + cell // 2
                    if P["glaciers"] and LF.glacier(self, x_, z_, hgt, self._fields_raw(x_, z_)):
                        continue
                    if P["volcanoes"]:
                        vc = LF.cone(self, x_, z_)
                        if vc is not None and vc[2] > 0.15:
                            continue
                cands.append((score, gx, gz))
        cands.sort(reverse=True)
        spacing = 150.0 if self.size <= 2048 else (168.0 if self.size <= 4096 else (186.0 if self.size <= 8192 else 200.0))
        dens = self.opts.get("density", 0.0)
        if dens:
            spacing *= (1.0 - 0.22 * dens) if dens > 0 else (1.0 - 0.5 * dens)
        sites = []
        cell_index = {}
        for score, gx, gz in cands:
            if len(sites) >= target:
                break
            x = gx * cell + cell // 2
            z = gz * cell + cell // 2
            bx, bz = int(x // spacing), int(z // spacing)
            ok = True
            for ox in (-1, 0, 1):
                for oz in (-1, 0, 1):
                    for (sx, sz) in cell_index.get((bx + ox, bz + oz), ()):
                        if (sx - x) ** 2 + (sz - z) ** 2 < spacing * spacing:
                            ok = False
                            break
                    if not ok:
                        break
                if not ok:
                    break
            if not ok:
                continue
            cell_index.setdefault((bx, bz), []).append((x, z))
            hs = []
            step_s = 12 if self.size <= 8192 else 24          # (the largest worlds: nine samples, not twenty-five)
            for dz in range(-24, 25, step_s):
                for dx in range(-24, 25, step_s):
                    hh, bb, inf = self.column(x + dx, z + dz)
                    if not (inf and inf.get("water") is not None):
                        hs.append(max(hh, SEA))
            hs.sort()
            hbase = hs[len(hs) // 2] if hs else max(SEA, int(base[gz * G + gx]))
            i = gz * G + gx
            # how enclosed by mountains, how far from the rest: hidden valleys for peoples nobody knows of
            enclosure = sum(mmv[(gz + dz) * G + gx + dx] for dz in (-6, 0, 6) for dx in (-6, 0, 6)
                            if 0 <= gz + dz < G and 0 <= gx + dx < G) / 9.0
            sites.append({"x": x, "z": z, "h": int(hbase), "r": 40, "river": near_r[0] <= rd.get(i, 99) <= near_r[1] or rd.get(i, 99) < near_r[0],
                          "coast": od.get(i, 99) <= coast_c, "lake": ld.get(i, 99) <= lake_c, "enclosure": round(enclosure, 3)})
        for s in sites:
            dmin = min((math.hypot(s["x"] - o["x"], s["z"] - o["z"]) for o in sites if o is not s), default=9999.0)
            s["remote"] = round(clamp((dmin - spacing) / (spacing * 1.5)) * 0.5 + s["enclosure"] * 0.8, 3)
        self.sites = sites

    # -- roads ----------------------------------------------------------------
    def _route(self, a, b, road_cells, max_nodes=9000):
        gd = self._grid_data
        G = self.G
        cell = self.grid_cell
        base, ocean, river = gd["base"], gd["ocean"], gd["river"]
        sx, sz = int(a["x"] // cell), int(a["z"] // cell)
        tx, tz = int(b["x"] // cell), int(b["z"] // cell)
        start, goal = sz * G + sx, tz * G + tx
        x0, x1 = max(0, min(sx, tx) - 14), min(G - 1, max(sx, tx) + 14)
        z0, z1 = max(0, min(sz, tz) - 14), min(G - 1, max(sz, tz) + 14)
        hfun = lambda c: math.hypot(c % G - tx, c // G - tz) * 1.15
        g = {start: 0.0}
        came = {}
        pq = [(hfun(start), 0.0, start)]
        n_exp = 0
        while pq:
            f, gc, c = heapq.heappop(pq)
            if c == goal:
                break
            if gc > g.get(c, 1e18) + 1e-9:
                continue
            n_exp += 1
            if n_exp > max_nodes:
                return None
            cx, cz = c % G, c // G
            for dx, dz in N8:
                nx, nz = cx + dx, cz + dz
                if nx < x0 or nx > x1 or nz < z0 or nz > z1:
                    continue
                n = nz * G + nx
                if n != goal and (ocean[n] or n in self.lake_cells):
                    continue
                dh = abs(base[n] - base[c])
                if dh > 9.0 and n != goal:
                    continue                                 # too steep for a road
                step = SQ2 if (dx and dz) else 1.0
                cost = step * (1.0 + dh * 0.45 + dh * dh * 0.03)
                if n in river:
                    cost += 6.0
                if n in road_cells:
                    cost *= 0.55                             # roads merge into trunk roads
                ng = gc + cost
                if ng < g.get(n, 1e18):
                    g[n] = ng
                    came[n] = c
                    heapq.heappush(pq, (ng + hfun(n), ng, n))
        if goal not in came and goal != start:
            return None
        path = [goal]
        while path[-1] != start:
            path.append(came[path[-1]])
        path.reverse()
        return path

    def make_roads(self, towns, progress=None):
        """Connect towns with roads routed over the terrain (MST plus the two nearest neighbours)."""
        n = len(towns)
        self.roads = []
        if n < 2 or self._grid_data is None:
            self.rebuild_index()
            return
        pos = [(t["x"], t["z"]) for t in towns]
        in_tree = [False] * n
        dist = [1e18] * n
        parent = [-1] * n
        dist[0] = 0
        edges = set()
        for _ in range(n):
            u = -1
            best = 1e18
            for i in range(n):
                if not in_tree[i] and dist[i] < best:
                    best = dist[i]
                    u = i
            if u < 0:
                break
            in_tree[u] = True
            if parent[u] >= 0:
                edges.add((min(u, parent[u]), max(u, parent[u])))
            ux, uz = pos[u]
            for v in range(n):
                if not in_tree[v]:
                    d = (pos[v][0] - ux) ** 2 + (pos[v][1] - uz) ** 2
                    if d < dist[v]:
                        dist[v] = d
                        parent[v] = u
        reach = 440.0 if self.size <= 4096 else 520.0
        for i in range(n):
            ds = sorted(((pos[j][0] - pos[i][0]) ** 2 + (pos[j][1] - pos[i][1]) ** 2, j) for j in range(n) if j != i)
            for d, j in ds[:2]:
                if d < reach * reach:
                    edges.add((min(i, j), max(i, j)))
        cell = self.grid_cell
        G = self.G
        base = self._grid_data["base"]
        road_cells = set()
        order = sorted(edges, key=lambda e: (pos[e[0]][0] - pos[e[1]][0]) ** 2 + (pos[e[0]][1] - pos[e[1]][1]) ** 2)
        for k, (i, j) in enumerate(order):
            a, b = towns[i], towns[j]
            if math.hypot(b["x"] - a["x"], b["z"] - a["z"]) > 1000:
                continue
            path = self._route(a, b, road_cells)
            if not path:
                continue
            road_cells.update(path)
            pts = [(a["x"], a["z"])]
            hs = [float(a["h"])]
            for c in path[1:-1]:
                gx, gz = c % G, c // G
                jx = ((hash64(self.seed, "roadj", c) % 1000) / 1000.0 - 0.5) * cell * 0.3
                jz = ((hash64(self.seed, "roadk", c) % 1000) / 1000.0 - 0.5) * cell * 0.3
                pts.append((gx * cell + cell * 0.5 + jx, gz * cell + cell * 0.5 + jz))
                hs.append(max(float(SEA), base[c]))
            pts.append((b["x"], b["z"]))
            hs.append(float(b["h"]))
            ws = [0.0] * len(pts)
            pts, ws, hs2 = chaikin(pts, ws, hs, 2)
            # heights follow the land, eased (no rule against rising here: roads go up and down)
            for _ in range(4):
                hs2 = [hs2[0]] + [(hs2[q - 1] + hs2[q] * 2 + hs2[q + 1]) / 4.0 for q in range(1, len(hs2) - 1)] + [hs2[-1]]
            tech = max(a.get("tech", 0.3), b.get("tech", 0.3))
            mat = "asphalt" if tech > 0.82 else "cobble_road" if tech > 0.5 else "gravel" if tech > 0.3 else "path"
            w = 2.5 if tech < 0.5 else 3.5
            self.roads.append({"a": a["id"], "b": b["id"], "pts": [(round(p[0], 1), round(p[1], 1)) for p in pts],
                               "h": [round(v, 2) for v in hs2], "w": w, "mat": mat})
            if progress and k % 20 == 0:
                progress("Laying roads", k / max(1, len(order)))
        self.rebuild_index()

    # -- the sites of a lost age ------------------------------------------------
    def place_pois(self, towns):
        """Ancient sites in the wilderness, away from towns, roads and water; a mountain gate needs a cliff."""
        rng = random.Random(hash64(self.seed, "pois"))
        region = 320 if self.size <= 2048 else 384
        lost = self.opts.get("lost", 1.0)
        allowed = self.opts.get("lost_kinds")
        if lost <= 0.0 or (allowed is not None and not allowed):
            self.pois = []
            return self.pois                             # a world without the sites of a lost age
        if lost != 1.0:
            region = int(region / math.sqrt(lost))       # many: closer together; few: further apart
        if self.size > 8192:
            region = int(region * 1.25)
        nr = max(1, self.size // region)
        pois = []
        # spatial buckets for the distance checks (exactly the same tests, without looking at every town and site)
        t_idx = {}
        for t in towns:
            t_idx.setdefault((int(t["x"]) // 320, int(t["z"]) // 320), []).append(t)
        p_idx = {}

        def near_town(x, z):
            bx, bz = int(x) // 320, int(z) // 320
            for ox in (-1, 0, 1):
                for oz in (-1, 0, 1):
                    for t in t_idx.get((bx + ox, bz + oz), ()):
                        if (t["x"] - x) ** 2 + (t["z"] - z) ** 2 < (t["r"] * 1.6 + 70) ** 2:
                            return True
            return False

        gfilter = None
        if self.size > 8192 and self.grid:
            gG, gc, gh, gb = self.grid["G"], self.grid_cell, self.grid["h"], self.grid["b"]
            wet = {BIOMES.index(n) for n in ("ocean", "deep_ocean", "river", "beach")}

            def gfilter(x, z):
                i = min(gG - 1, int(z) // gc) * gG + min(gG - 1, int(x) // gc)
                return gb[i] in wet or gh[i] <= WATER + 2

        def near_poi(x, z):
            bx, bz = int(x) // 150, int(z) // 150
            for ox in (-1, 0, 1):
                for oz in (-1, 0, 1):
                    for p in p_idx.get((bx + ox, bz + oz), ()):
                        if (p["x"] - x) ** 2 + (p["z"] - z) ** 2 < 150 ** 2:
                            return True
            return False
        for rz in range(nr):
            for rx in range(nr):
                tries = 14
                placed = 0
                for _ in range(tries):
                    if placed >= (2 if rng.random() < 0.25 else 1):
                        break
                    x = rx * region + rng.randint(40, region - 40)
                    z = rz * region + rng.randint(40, region - 40)
                    if not (64 < x < self.size - 64 and 64 < z < self.size - 64):
                        continue
                    if gfilter is not None and gfilter(x, z):
                        continue
                    h, biome, info = self.column(x, z)
                    bname = BIOMES[biome]
                    if info and (info.get("site") is not None or info.get("road") is not None or info.get("water") is not None
                                or info.get("lava") is not None or info.get("ice")):
                        continue
                    if h <= WATER + 2 or bname in ("ocean", "deep_ocean", "river", "beach"):
                        continue
                    if near_town(x, z):
                        continue
                    if near_poi(x, z):
                        continue
                    kinds = [k for k, bs in POI_KINDS.items() if bname in bs and (allowed is None or k in allowed)]
                    if not kinds:
                        continue
                    kind = rng.choice(kinds)
                    rot = rng.randint(0, 3)
                    hs = {(dx, dz): self.column(x + dx, z + dz)[0] for dx in (-11, 0, 11) for dz in (-11, 0, 11)}
                    spread = max(hs.values()) - min(hs.values())
                    if kind == "mountain_gate":
                        # face the gate out of the steepest slope: the hall goes into the mountain
                        best = None
                        for r_, (dx, dz) in enumerate(((0, -1), (1, 0), (0, 1), (-1, 0))):
                            rise = hs[(-dx * 11, -dz * 11)] - hs[(dx * 11, dz * 11)]
                            if best is None or rise > best[0]:
                                best = (rise, r_)
                        if best[0] < 8:
                            continue
                        rot = best[1]
                        y = hs[(0, 0)]
                        fx_, fz_ = ((0, 1, 0, -1)[rot]) * 11, ((-1, 0, 1, 0)[rot]) * 11
                        front = hs[(fx_, fz_)]
                        # the door opens onto dry land, not the sea or a lake: people must be able to walk up to it
                        fh, fb, finf = self.column(x + fx_, z + fz_)
                        nh, nb_, ninf = self.column(x + fx_ // 2, z + fz_ // 2)
                        if front <= WATER + 1 or nh <= WATER + 1 or (finf and finf.get("water") is not None) or \
                                (ninf and ninf.get("water") is not None):
                            continue
                        y = min(y, front)
                    else:
                        if spread > (9 if kind in ("stone_circle", "ancient_vault") else 7):
                            continue                         # (the footprint is levelled when it is built)
                        y = min(hs.values())
                    pois.append({"id": "a%d" % len(pois), "kind": kind, "x": x, "z": z, "y": int(y), "rot": rot,
                                 "seed": rng.randint(0, 10 ** 9), "biome": bname})
                    p_idx.setdefault((x // 150, z // 150), []).append(pois[-1])
                    placed += 1
        self.pois = pois
        return pois

    # ================================================================== persistence
    def to_features(self):
        f = super().to_features()
        f["version"] = self.version
        f["lakes2"] = self.lakes2
        f["pois"] = self.pois
        f["falls"] = self.falls
        f["G"] = self.G
        if self.opts:
            f["opts"] = dict(self.opts)            # (absent: a world made with the default options, or before options)
        return f

    @classmethod
    def from_features(cls, f):
        wm = cls(f["seed"], f["size"], opts=f.get("opts"))
        wm.rivers = [{"pts": [tuple(p) for p in r["pts"]], "w": list(r["w"]), "lv": list(r["lv"])} for r in f["rivers"]]
        wm.lakes = [dict(l) for l in f.get("lakes", [])]
        wm.roads = [dict(r, pts=[tuple(p) for p in r["pts"]]) for r in f["roads"]]
        wm.sites = [dict(s) for s in f["sites"]]
        wm.grid_cell = f.get("grid_cell", wm.grid_cell)
        wm.G = f.get("G", wm.size // wm.grid_cell)
        wm.lakes2 = [dict(l) for l in f.get("lakes2", [])]
        wm.pois = [dict(p) for p in f.get("pois", [])]
        wm.falls = [dict(p) for p in f.get("falls", [])]
        g = f.get("grid")
        if g:
            wm.grid = {"G": g["G"], "h": g["h"], "b": g["b"]}
        wm._rebuild_lakes()
        wm.rebuild_index()
        return wm
