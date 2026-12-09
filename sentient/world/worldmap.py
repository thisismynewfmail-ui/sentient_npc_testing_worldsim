"""Macro world: continental terrain, climate, biomes, rivers, lakes, town sites
and the road network.

The height/climate functions are pure functions of (seed, x, z) plus the
feature lists (rivers, roads, towns), so worker processes that receive the same
feature dict reproduce exactly the same terrain as the main process.
"""
import math
import random

from ..core.noise import Perlin
from ..core.rng import hash64, smoothstep, clamp, seg_dist

H = 128              # world height in blocks
SEA = 48             # first land level
WATER = 47           # top y of sea water blocks
LATTICE = 8          # lattice spacing for slowly varying fields

BIOMES = ["ocean", "deep_ocean", "beach", "river", "plains", "meadow", "forest", "birch_forest", "dark_forest",
          "taiga", "tundra", "snowy_peaks", "mountains", "desert", "savanna", "jungle", "swamp", "wasteland",
          # generation 2 (appended: biome ids never move; version-1 worlds never produce these)
          "autumn_forest", "cherry_grove", "snowy_taiga", "giant_taiga", "alpine_meadow", "badlands", "highlands",
          "tropical_beach", "volcanic", "bamboo_forest"]
BIOME_ID = {b: i for i, b in enumerate(BIOMES)}

# base temperature (deg C, annual mean) and colours for map rendering
BIOME_INFO = {
    "ocean": {"temp": 12, "color": (40, 82, 170)},
    "deep_ocean": {"temp": 8, "color": (28, 60, 140)},
    "beach": {"temp": 18, "color": (222, 210, 160)},
    "river": {"temp": 12, "color": (54, 108, 200)},
    "plains": {"temp": 14, "color": (122, 172, 80)},
    "meadow": {"temp": 14, "color": (140, 186, 92)},
    "forest": {"temp": 12, "color": (70, 130, 56)},
    "birch_forest": {"temp": 11, "color": (104, 150, 72)},
    "dark_forest": {"temp": 11, "color": (46, 92, 40)},
    "taiga": {"temp": 2, "color": (70, 110, 90)},
    "tundra": {"temp": -8, "color": (226, 236, 240)},
    "snowy_peaks": {"temp": -12, "color": (244, 248, 250)},
    "mountains": {"temp": 4, "color": (128, 128, 128)},
    "desert": {"temp": 30, "color": (228, 206, 140)},
    "savanna": {"temp": 26, "color": (176, 170, 90)},
    "jungle": {"temp": 27, "color": (40, 130, 40)},
    "swamp": {"temp": 18, "color": (76, 96, 60)},
    "wasteland": {"temp": 20, "color": (110, 96, 86)},
    "autumn_forest": {"temp": 10, "color": (196, 112, 46)},
    "cherry_grove": {"temp": 13, "color": (232, 166, 196)},
    "snowy_taiga": {"temp": -4, "color": (196, 214, 210)},
    "giant_taiga": {"temp": 5, "color": (58, 92, 64)},
    "alpine_meadow": {"temp": 2, "color": (150, 176, 110)},
    "badlands": {"temp": 28, "color": (196, 110, 60)},
    "highlands": {"temp": 9, "color": (132, 150, 96)},
    "tropical_beach": {"temp": 27, "color": (238, 222, 170)},
    "volcanic": {"temp": 24, "color": (62, 52, 52)},
    "bamboo_forest": {"temp": 24, "color": (96, 168, 64)},
}


class WorldMap:
    """Generation version 1 (worlds made before version 2).  Never change what it computes for a seed: old
    saves regenerate their untouched terrain with it.  Version 2 lives in worldmap2.WorldMap2."""
    version = 1

    def __init__(self, seed, size_blocks=4096):
        self.seed = int(seed)
        self.size = int(size_blocks)
        s = self.seed
        self.n_cont = Perlin(hash64(s, "cont"))
        self.n_mount = Perlin(hash64(s, "mount"))
        self.n_ridge = Perlin(hash64(s, "ridge"))
        self.n_hill = Perlin(hash64(s, "hill"))
        self.n_detail = Perlin(hash64(s, "detail"))
        self.n_temp = Perlin(hash64(s, "temp"))
        self.n_hum = Perlin(hash64(s, "hum"))
        self.n_blight = Perlin(hash64(s, "blight"))
        self.n_misc = Perlin(hash64(s, "misc"))
        self._lat_cache = {}
        # features
        self.rivers = []   # list of {"pts": [(x,z),...], "w": [w...]}
        self.lakes = []    # list of {"x","z","r","level"}
        self.roads = []    # list of {"a": town_id, "b": town_id, "pts": [(x,z),...], "w": width, "mat": str}
        self.sites = []    # list of {"x","z","h","r"} town sites (towns proper live in town objects)
        self._seg_index = {}
        self._site_index = {}
        self.grid = None
        self.grid_cell = 16

    # ------------------------------------------------------------------
    # slow fields on a lattice (identical results everywhere)
    def _lattice(self, ix, iz):
        key = (ix, iz)
        v = self._lat_cache.get(key)
        if v is not None:
            return v
        x = ix * LATTICE
        z = iz * LATTICE
        W = self.size
        cont = self.n_cont.fbm2(x / 1400.0, z / 1400.0, 4)
        dx = (x / W - 0.5) * 2.0
        dz = (z / W - 0.5) * 2.0
        e = (dx ** 4 + dz ** 4) ** 0.25
        land = cont * 0.55 + 0.40 - smoothstep(0.62, 1.0, e) * 0.95
        mmask = smoothstep(0.12, 0.55, self.n_mount.fbm2(x / 900.0 + 100.0, z / 900.0, 3) + land * 0.35)
        temp = clamp(z / W * 0.78 + self.n_temp.fbm2(x / 1100.0, z / 1100.0, 3) * 0.28 + 0.08)
        hum = clamp(0.5 + self.n_hum.fbm2(x / 900.0 + 500.0, z / 900.0 - 300.0, 3) * 0.75)
        blight = self.n_blight.fbm2(x / 1300.0 + 900.0, z / 1300.0 + 900.0, 3)
        v = (land, mmask, temp, hum, blight)
        if len(self._lat_cache) > 200000:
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
        for k in range(5):
            top = a[k] + (b[k] - a[k]) * tx
            bot = c[k] + (d[k] - c[k]) * tx
            out.append(top + (bot - top) * tz)
        return out

    def base_height(self, x, z, fields=None):
        """Natural terrain height (float) before rivers/towns/roads."""
        land, mmask, temp, hum, blight = fields if fields is not None else self.slow_fields(x, z)
        if land < 0:
            h = SEA - 1.5 + land * 42.0
            h += self.n_detail.noise2(x / 40.0, z / 40.0) * 1.5
            return max(6.0, h)
        h = SEA + 0.6 + land * 15.0
        hillw = smoothstep(0.02, 0.25, land)
        h += self.n_hill.fbm2(x / 220.0, z / 220.0, 4) * 11.0 * hillw
        if mmask > 0.001:
            r = self.n_ridge.ridged2(x / 260.0, z / 260.0, 4)
            h += mmask * r * 64.0
        h += self.n_detail.fbm2(x / 35.0, z / 35.0, 2) * 2.4
        if blight > 0.36:
            # blighted lands are flatter, cratered
            h = h * 0.8 + (SEA + 4) * 0.2 + self.n_misc.noise2(x / 18.0, z / 18.0) * 2.0
        return min(118.0, max(6.0, h))

    def biome_from(self, h, fields, river=False, x=0.0, z=0.0):
        land, mmask, temp, hum, blight = fields
        if river and h <= SEA:
            return BIOME_ID["river"]
        if h < SEA - 14:
            return BIOME_ID["deep_ocean"]
        if h < SEA - 0.5:
            return BIOME_ID["ocean"]
        t = temp - max(0.0, h - 72.0) / 95.0
        if blight > 0.36 and h < 90:
            return BIOME_ID["wasteland"]
        if h >= 94 or (h >= 86 and t < 0.35):
            return BIOME_ID["snowy_peaks"]
        if h >= 82:
            return BIOME_ID["mountains"]
        if h <= SEA + 2.2 and land < 0.07:
            return BIOME_ID["beach"] if t > 0.2 else BIOME_ID["tundra"]
        if t < 0.2:
            return BIOME_ID["tundra"]
        if t < 0.34:
            return BIOME_ID["taiga"] if hum > 0.3 else BIOME_ID["tundra"]
        if t > 0.7:
            if hum < 0.32:
                return BIOME_ID["desert"]
            if hum < 0.55:
                return BIOME_ID["savanna"]
            if hum > 0.66:
                return BIOME_ID["jungle"]
            return BIOME_ID["savanna"]
        if hum > 0.7 and h < SEA + 7:
            return BIOME_ID["swamp"]
        if hum > 0.64:
            return BIOME_ID["dark_forest"]
        if hum > 0.47:
            return BIOME_ID["forest"] if self.n_misc.noise2(x / 310.0, z / 310.0) > -0.22 else BIOME_ID["birch_forest"]
        if hum > 0.33:
            return BIOME_ID["meadow"] if self.n_misc.noise2(x / 260.0 + 40.0, z / 260.0) > 0.05 else BIOME_ID["plains"]
        return BIOME_ID["plains"]

    # ------------------------------------------------------------------
    # features: spatial index
    def _index_segment(self, kind, idx, ax, az, bx, bz, pad):
        x0 = int(min(ax, bx) - pad) // 64
        x1 = int(max(ax, bx) + pad) // 64
        z0 = int(min(az, bz) - pad) // 64
        z1 = int(max(az, bz) + pad) // 64
        for rx in range(x0, x1 + 1):
            for rz in range(z0, z1 + 1):
                self._seg_index.setdefault((rx, rz), []).append((kind, idx))

    def rebuild_index(self):
        self._seg_index = {}
        self._site_index = {}
        for ri, r in enumerate(self.rivers):
            pts = r["pts"]
            for i in range(len(pts) - 1):
                w = r["w"][i]
                self._index_segment("river", (ri, i), pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], w + 30)
        for ri, rd in enumerate(self.roads):
            pts = rd["pts"]
            for i in range(len(pts) - 1):
                self._index_segment("road", (ri, i), pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], rd["w"] + 6)
        for li, lk in enumerate(self.lakes):
            pad = lk["r"] + 12
            self._index_segment("lake", li, lk["x"], lk["z"], lk["x"], lk["z"], pad)
        for si, st in enumerate(self.sites):
            pad = st["r"] * 1.35 + 4
            self._index_segment("site", si, st["x"], st["z"], st["x"], st["z"], pad)

    def features_near(self, x, z):
        return self._seg_index.get((int(x) // 64, int(z) // 64), ())

    # ------------------------------------------------------------------
    def column(self, x, z, fields=None):
        """Final terrain for a column.

        Returns (height:int, biome_id, info) where info carries flags for the
        chunk generator: river/lake water level, road surface, town site.
        """
        if fields is None:
            fields = self.slow_fields(x, z)
        h = self.base_height(x, z, fields)
        info = None
        feats = self._seg_index.get((int(x) // 64, int(z) // 64))
        river = False
        water_level = None
        if feats:
            # rivers and lakes carve valleys
            for kind, ref in feats:
                if kind == "river":
                    ri, i = ref
                    r = self.rivers[ri]
                    a = r["pts"][i]
                    b = r["pts"][i + 1]
                    d, t = seg_dist(x, z, a[0], a[1], b[0], b[1])
                    w = r["w"][i] + (r["w"][i + 1] - r["w"][i]) * t
                    bank = 6.0 + max(0.0, h - SEA) * 0.9
                    if d < w + bank:
                        bed = WATER - 2.0 - min(3.0, w * 0.35)
                        if d < w:
                            h = min(h, bed + (d / w) * 1.2)
                            river = True
                            water_level = WATER
                        else:
                            k = smoothstep(w, w + bank, d)
                            h = min(h, (WATER + 0.4) + (h - (WATER + 0.4)) * k)
                elif kind == "lake":
                    lk = self.lakes[ref]
                    d = math.hypot(x - lk["x"], z - lk["z"])
                    r = lk["r"]
                    lvl = lk["level"]
                    if d < r:
                        depth = 2.0 + 5.0 * (1.0 - (d / r) ** 2)
                        h = min(h, lvl - depth)
                        water_level = lvl
                        river = True
                    elif d < r + 8:
                        k = smoothstep(r, r + 8, d)
                        h = max(min(h, lvl + 1 + (h - lvl - 1) * k), lvl + 1.0)
            # towns flatten the ground
            for kind, ref in feats:
                if kind == "site":
                    st = self.sites[ref]
                    d = math.hypot(x - st["x"], z - st["z"])
                    R = st["r"]
                    if d < R * 1.35:
                        k = smoothstep(R * 0.9, R * 1.35, d)
                        base = st["h"]
                        nh = base + (h - base) * k
                        if water_level is not None and d < R * 0.95:
                            # towns fill in river channels inside their core (bridged by canals later)
                            if st.get("keep_water"):
                                nh = h
                            else:
                                water_level = None
                                river = False
                        h = nh
                        if info is None:
                            info = {}
                        info["site"] = ref
                        info["site_k"] = k
            # roads
            best = None
            for kind, ref in feats:
                if kind == "road":
                    ri, i = ref
                    rd = self.roads[ri]
                    a = rd["pts"][i]
                    b = rd["pts"][i + 1]
                    d, t = seg_dist(x, z, a[0], a[1], b[0], b[1])
                    w = rd["w"]
                    if d < w + 3.5 and (best is None or d < best[0]):
                        best = (d, ri, i, t, w)
            if best is not None:
                d, ri, i, t, w = best
                rd = self.roads[ri]
                hs = rd["h"]
                rh = hs[i] + (hs[i + 1] - hs[i]) * t
                if info is None:
                    info = {}
                if d < w:
                    if water_level is not None and rh < WATER + 1:
                        info["bridge"] = int(round(WATER + 2))
                        info["road"] = ri
                    else:
                        h = rh
                        info["road"] = ri
                        water_level = None
                        river = False
                else:
                    k = smoothstep(w, w + 3.5, d)
                    if water_level is None:
                        h = rh + (h - rh) * k
        hi = int(math.floor(h))
        if hi < 2:
            hi = 2
        if hi > H - 6:
            hi = H - 6
        biome = self.biome_from(hi, fields, river, x, z)
        if water_level is not None:
            if info is None:
                info = {}
            info["water"] = water_level
        return hi, biome, info

    def height_at(self, x, z):
        return self.column(x, z)[0]

    def surface_y(self, x, z):
        """First air block above the terrain surface (ignoring structures)."""
        h, b, info = self.column(x, z)
        if info and "water" in info:
            return max(h + 1, info["water"] + 1)
        return h + 1

    # ------------------------------------------------------------------
    # world creation
    def build(self, progress=None, town_target=None):
        rng = random.Random(hash64(self.seed, "build"))
        cell = 16 if self.size <= 4096 else 32
        self.grid_cell = cell
        G = self.size // cell
        heights = [[0.0] * G for _ in range(G)]
        fields_g = [[None] * G for _ in range(G)]
        for gz in range(G):
            for gx in range(G):
                x = gx * cell + cell // 2
                z = gz * cell + cell // 2
                f = self.slow_fields(x, z)
                heights[gz][gx] = self.base_height(x, z, f)
                fields_g[gz][gx] = f
            if progress and gz % 16 == 0:
                progress("Raising continents", gz / G)
        self._make_rivers(rng, heights, fields_g, G, cell)
        if progress:
            progress("Carving rivers", 1.0)
        self._place_sites(rng, heights, fields_g, G, cell, town_target)
        if progress:
            progress("Surveying town sites", 1.0)
        self.rebuild_index()
        self._compute_grid(G, cell, progress)

    def _make_rivers(self, rng, heights, fields_g, G, cell):
        n_src = max(6, int(28 * (self.size / 4096.0) ** 2))
        cands = []
        for gz in range(2, G - 2):
            for gx in range(2, G - 2):
                h = heights[gz][gx]
                hum = fields_g[gz][gx][3]
                bl = fields_g[gz][gx][4]
                if 64 <= h <= 92 and hum > 0.38 and bl < 0.3:
                    cands.append((gx, gz))
        rng.shuffle(cands)
        used = set()
        for (sx, sz) in cands:
            if len(self.rivers) >= n_src:
                break
            if any(abs(sx - ux) < 10 and abs(sz - uz) < 10 for (ux, uz) in list(used)[-400:]):
                continue
            path = [(sx, sz)]
            visited = {(sx, sz)}
            cx, cz = sx, sz
            ok = False
            for step in range(400):
                best = None
                bh = heights[cz][cx]
                for dx in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        if dx == 0 and dz == 0:
                            continue
                        nx, nz = cx + dx, cz + dz
                        if nx < 0 or nz < 0 or nx >= G or nz >= G or (nx, nz) in visited:
                            continue
                        nh = heights[nz][nx] + rng.random() * 0.8
                        if best is None or nh < best[0]:
                            best = (nh, nx, nz)
                if best is None:
                    break
                if best[0] > bh + 2.5:
                    # pit: make a lake and stop
                    lvl = int(bh) + 2
                    if lvl > SEA + 2:
                        self.lakes.append({"x": cx * cell + cell // 2, "z": cz * cell + cell // 2,
                                           "r": 14 + rng.randint(0, 16), "level": lvl})
                    ok = len(path) > 6
                    break
                cx, cz = best[1], best[2]
                visited.add((cx, cz))
                path.append((cx, cz))
                if heights[cz][cx] < SEA - 1:
                    ok = True
                    break
                if (cx, cz) in used:
                    ok = True
                    break
            if ok and len(path) > 8:
                for p in path:
                    used.add(p)
                pts = []
                ws = []
                for i, (gx, gz) in enumerate(path):
                    jx = (hash64(self.seed, gx, gz, 1) % 9) - 4
                    jz = (hash64(self.seed, gx, gz, 2) % 9) - 4
                    pts.append((gx * cell + cell // 2 + jx, gz * cell + cell // 2 + jz))
                    ws.append(2.0 + min(7.0, i / 9.0))
                self.rivers.append({"pts": pts, "w": ws})
        # rivers carve before sites; rebuild index now so site heights see valleys
        self.rebuild_index()

    def _place_sites(self, rng, heights, fields_g, G, cell, town_target):
        area_scale = (self.size / 4096.0) ** 2
        target = town_target or int(190 * area_scale)
        spacing = 168.0 if self.size >= 4096 else 140.0
        cands = []
        for gz in range(3, G - 3):
            for gx in range(3, G - 3):
                h = heights[gz][gx]
                if h < SEA + 1 or h > 84:
                    continue
                # flatness
                mx = mn = h
                for dz in (-2, 0, 2):
                    for dx in (-2, 0, 2):
                        hh = heights[gz + dz][gx + dx]
                        mx = max(mx, hh)
                        mn = min(mn, hh)
                if mx - mn > 14:
                    continue
                score = 1.0 - (mx - mn) / 14.0 + rng.random() * 0.8
                cands.append((score, gx, gz))
        cands.sort(reverse=True)
        sites = []
        cell_index = {}
        bucket = spacing
        for score, gx, gz in cands:
            if len(sites) >= target:
                break
            x = gx * cell + cell // 2
            z = gz * cell + cell // 2
            bx, bz = int(x // bucket), int(z // bucket)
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
            # base height: average in neighbourhood, using river-carved columns
            hs = []
            for dz in range(-24, 25, 12):
                for dx in range(-24, 25, 12):
                    hh, bb, inf = self.column(x + dx, z + dz)
                    hs.append(max(hh, SEA))
            hs.sort()
            base = hs[len(hs) // 2]
            sites.append({"x": x, "z": z, "h": int(base), "r": 40})
        self.sites = sites

    def set_site_radius(self, idx, r, keep_water=False):
        self.sites[idx]["r"] = r
        self.sites[idx]["keep_water"] = keep_water

    def make_roads(self, towns, progress=None):
        """Connect towns with roads (minimum spanning tree + nearest neighbours)."""
        n = len(towns)
        if n < 2:
            return
        pos = [(t["x"], t["z"]) for t in towns]
        # Prim's MST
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
        # extra: each town to its 2 nearest within 420 blocks
        for i in range(n):
            ds = sorted(((pos[j][0] - pos[i][0]) ** 2 + (pos[j][1] - pos[i][1]) ** 2, j) for j in range(n) if j != i)
            for d, j in ds[:2]:
                if d < 420 * 420:
                    edges.add((min(i, j), max(i, j)))
        rng = random.Random(hash64(self.seed, "roads"))
        self.roads = []
        for (i, j) in sorted(edges):
            a, b = towns[i], towns[j]
            ax, az = a["x"], a["z"]
            bx, bz = b["x"], b["z"]
            L = math.hypot(bx - ax, bz - az)
            if L > 900:
                continue
            # skip roads that would cross deep water or high mountains
            bad = 0
            pts = [(ax, az)]
            nseg = max(2, int(L / 48))
            nx, nz = -(bz - az) / L, (bx - ax) / L
            for k in range(1, nseg):
                t = k / nseg
                off = math.sin(t * math.pi) * (rng.random() - 0.5) * L * 0.12
                px = ax + (bx - ax) * t + nx * off
                pz = az + (bz - az) * t + nz * off
                hh = self.base_height(px, pz)
                if hh < SEA - 6 or hh > max(a["h"], b["h"]) + 30:
                    bad += 1
                pts.append((px, pz))
            pts.append((bx, bz))
            if bad > nseg * 0.25:
                continue
            tech = max(a.get("tech", 0.3), b.get("tech", 0.3))
            mat = "asphalt" if tech > 0.82 else "cobble_road" if tech > 0.5 else "gravel" if tech > 0.3 else "path"
            w = 2.5 if tech < 0.5 else 3.5
            # road heights sampled on the natural (river carved) terrain, smoothed
            hs = []
            for (px, pz) in pts:
                hh = self.base_height(px, pz)
                hs.append(max(float(SEA), hh))
            hs[0] = float(a["h"])
            hs[-1] = float(b["h"])
            for _ in range(3):
                hs = [hs[0]] + [(hs[k - 1] + hs[k] * 2 + hs[k + 1]) / 4.0 for k in range(1, len(hs) - 1)] + [hs[-1]]
            self.roads.append({"a": a["id"], "b": b["id"], "pts": [(round(p[0], 1), round(p[1], 1)) for p in pts],
                               "h": [round(v, 2) for v in hs], "w": w, "mat": mat})
        self.rebuild_index()

    def _compute_grid(self, G, cell, progress=None):
        """Biome + height grid for the world map UI and macro simulation."""
        hb = bytearray(G * G)
        bb = bytearray(G * G)
        for gz in range(G):
            for gx in range(G):
                x = gx * cell + cell // 2
                z = gz * cell + cell // 2
                h, b, info = self.column(x, z)
                if info and "water" in info and h < info["water"]:
                    b = BIOME_ID["river"] if b not in (BIOME_ID["ocean"], BIOME_ID["deep_ocean"]) else b
                hb[gz * G + gx] = max(0, min(255, h))
                bb[gz * G + gx] = b
            if progress and gz % 16 == 0:
                progress("Mapping biomes", gz / G)
        self.grid = {"G": G, "cell": cell, "h": hb, "b": bb}

    # ------------------------------------------------------------------
    def to_features(self):
        return {"version": self.version, "seed": self.seed, "size": self.size, "rivers": self.rivers, "lakes": self.lakes,
                "roads": self.roads, "sites": self.sites, "grid_cell": self.grid_cell,
                "grid": ({"G": self.grid["G"], "h": list(self.grid["h"]), "b": list(self.grid["b"])} if self.grid else None)}

    @classmethod
    def from_features(cls, f):
        if cls is WorldMap and int(f.get("version", 1) or 1) >= 2:
            from .worldmap2 import WorldMap2           # a world made with generation version 2
            return WorldMap2.from_features(f)
        wm = cls(f["seed"], f["size"])
        wm.rivers = [{"pts": [tuple(p) for p in r["pts"]], "w": list(r["w"])} for r in f["rivers"]]
        wm.lakes = [dict(l) for l in f["lakes"]]
        wm.roads = [dict(r, pts=[tuple(p) for p in r["pts"]]) for r in f["roads"]]
        wm.sites = [dict(s) for s in f["sites"]]
        wm.grid_cell = f.get("grid_cell", 16)
        g = f.get("grid")
        if g:
            wm.grid = {"G": g["G"], "h": g["h"], "b": g["b"]}
        wm.rebuild_index()
        return wm

    def biome_name_at(self, x, z):
        return BIOMES[self.column(x, z)[1]]

    def climate_at(self, x, z):
        land, mmask, temp, hum, blight = self.slow_fields(x, z)
        return temp, hum


def map_png_bytes(grid, towns=None):
    """Render the macro grid into a PNG (no third party libraries)."""
    import struct
    import zlib
    G = grid["G"]
    hb = grid["h"]
    bb = grid["b"]
    rows = []
    for gz in range(G):
        row = bytearray([0])
        for gx in range(G):
            b = BIOMES[bb[gz * G + gx]]
            r, g, bl = BIOME_INFO[b]["color"]
            h = hb[gz * G + gx]
            # hill shading from the west neighbour
            hw = hb[gz * G + max(0, gx - 1)]
            hn = hb[max(0, gz - 1) * G + gx]
            shade = 1.0 + (h - hw) * 0.05 + (h - hn) * 0.05
            if b not in ("ocean", "deep_ocean", "river"):
                shade *= 0.85 + min(0.3, (h - SEA) / 140.0)
            else:
                shade = 0.8 + max(0, h - 20) / 140.0
            row += bytes((int(clamp(r * shade, 0, 255)), int(clamp(g * shade, 0, 255)), int(clamp(bl * shade, 0, 255))))
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", struct.pack(">IIBBBBB", G, G, 8, 2, 0, 0, 0))
    png += chunk(b"IDAT", zlib.compress(raw, 6))
    png += chunk(b"IEND", b"")
    return png
