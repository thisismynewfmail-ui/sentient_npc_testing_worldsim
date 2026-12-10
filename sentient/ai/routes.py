"""Long journeys over the land: a coarse route planner over the world map.

People who set out for somewhere far - explorers after a rumour, a curious soul walking to a peak they can see,
miners off to a seam their guild has found - plan the way as a traveller reads a map: over square cells of the land
(16 blocks: the world map's own height and biome grid where it has one of that size, sampled with WorldMap.column
where it has not), never through chunks.  Everything comes from the world map - its grid, rivers, lakes, roads and
town sites - so a route can be planned to anywhere, whether or not anyone has been there or the chunks exist yet.

Costs: distance times how hard the ground is to walk (roads and town streets are quick; dense forest, swamp, snow
and mountains slow), plus climbing (up costs more than down, steep slopes more than gentle ones).  Refused: cliffs
(a sheer step between two cells, confirmed by a WorldMap.column sample between them), the sea and lakes (walked
round), and rivers - crossed only on a bridge (where a road crosses the river; the bridge's ends become waypoints),
inside a town (its streets and bridges), or at a ford where the stream is narrow and calm.  A trail field (laid by
expeditions, see sim/explorers.py) makes well-trodden ways cheaper to follow or dearer to repeat.

The planner is A* with a slightly greedy heuristic and runs a little at a time (RouteSearch.step(budget)), like
nav.PathSearch; plan_route() runs one to the end and remembers the result.  Active walkers follow the waypoints with
the local voxel planner between them (ai/journey.py) and report cells that turn out to be blocked (LandMap.block),
which cost more when they plan again.
"""
import heapq
import math
from collections import OrderedDict

from ..world.worldmap import BIOMES, BIOME_ID, WATER

SQ2 = math.sqrt(2.0)
CELL = 16                  # route cell (blocks)
CLIFF_SLOPE = 0.62         # rise per block between two cell centres above which the step is looked at more closely
SHEER = 1.05               # ... and refused if half of it climbs more than this per block (a cliff, not a slope)
FORD_W = 2.4               # a river this narrow (half-width) and calm can be waded
BRIDGE_REACH = 22.0        # how far from where a straight line would cross a river a bridge may be, and still be used
N8 = ((1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0), (1, 1, SQ2), (1, -1, SQ2), (-1, 1, SQ2), (-1, -1, SQ2))

LAND, WATERC, SEA = 0, 1, 2
# how much longer a block of each kind of ground takes to cross than open grassland
FACTOR = {"plains": 1.0, "meadow": 1.0, "savanna": 1.05, "beach": 1.1, "tropical_beach": 1.1, "desert": 1.25, "badlands": 1.3,
          "forest": 1.25, "birch_forest": 1.2, "autumn_forest": 1.25, "cherry_grove": 1.15, "highlands": 1.2, "taiga": 1.35,
          "dark_forest": 1.7, "jungle": 1.9, "bamboo_forest": 1.8, "giant_taiga": 1.6, "swamp": 2.0, "snowy_taiga": 1.55,
          "tundra": 1.4, "alpine_meadow": 1.45, "mountains": 1.7, "snowy_peaks": 2.4, "volcanic": 1.7, "wasteland": 1.4,
          "river": 3.0, "ocean": 9.0, "deep_ocean": 9.0}
ROAD_F = 0.55
TOWN_F = 0.75
_B_RIVER = BIOME_ID["river"]
_B_SEA = (BIOME_ID["ocean"], BIOME_ID["deep_ocean"])
_FACT = [FACTOR.get(b, 1.2) for b in BIOMES]


def _seg_cross(ax, az, bx, bz, cx, cz, dx, dz):
    """Where segment a-b crosses segment c-d: (t along a-b, u along c-d) or None."""
    rx, rz = bx - ax, bz - az
    sx, sz = dx - cx, dz - cz
    den = rx * sz - rz * sx
    if abs(den) < 1e-9:
        return None
    qx, qz = cx - ax, cz - az
    t = (qx * sz - qz * sx) / den
    u = (qx * rz - qz * rx) / den
    if 0.0 <= t <= 1.0 and 0.0 <= u <= 1.0:
        return t, u
    return None


class CellInfo:
    __slots__ = ("h", "kind", "f", "road", "town", "biome")

    def __init__(self, h, kind, f, road, town, biome):
        self.h, self.kind, self.f, self.road, self.town, self.biome = h, kind, f, road, town, biome


class LandMap:
    """What a traveller can read off the world map, cached: cells (height, water, how hard the ground is, roads,
    towns), the steps between them (climb, cliffs, river crossings), the bridges, and routes already planned."""

    def __init__(self, wm, cell=CELL):
        self.wm = wm
        self.cell = int(cell)
        self.size = int(wm.size)
        self.N = max(1, self.size // self.cell)
        g = getattr(wm, "grid", None) or {}
        gc = int(getattr(wm, "grid_cell", 16) or 16)
        self.grid_h = g.get("h") if g else None
        self.grid_b = g.get("b") if g else None
        self.g_cell = gc                      # the map's own grid (16 blocks, or 32 in the largest worlds)
        self.g_N = int(g.get("G", 0)) if g else 0
        self.grid_mode = bool(g) and gc == self.cell and self.g_N == self.N
        self._info = {}
        self._edges = {}
        self._samples = {}
        self._bridges = None
        self._bridges_by_river = {}
        self.blocked = {}            # cell -> clock time until which walkers found it impassable
        self.version = 0             # bumped when blocked cells change (cached routes go stale)
        self.routes = OrderedDict()  # (start cell, goal cell, mode, version) -> route
        self.stats = {"cells": 0, "edges": 0, "columns": 0, "searches": 0, "expanded": 0}

    # ------------------------------------------------------------------ the map at a point
    def column(self, x, z):
        """WorldMap.column at a 4-block lattice point near (x, z), cached: (height, water level or None, biome, road, bridge)."""
        key = (int(x) >> 2, int(z) >> 2)
        r = self._samples.get(key)
        if r is None:
            px, pz = (key[0] << 2) + 2, (key[1] << 2) + 2
            px = min(max(px, 0), self.size - 1)
            pz = min(max(pz, 0), self.size - 1)
            h, b, info = self.wm.column(px, pz)
            self.stats["columns"] += 1
            water = None
            if info and info.get("water") is not None and h < info["water"]:
                water = info["water"]
            elif b in _B_SEA or h < WATER:
                water = WATER
            if info and info.get("lava") is not None:
                water = info["lava"]                 # (a crater's lava lake: walked round, like water - volcanic worlds only)
            r = (h, water, b, bool(info and info.get("road") is not None), info.get("bridge") if info else None)
            if len(self._samples) > 300000:
                self._samples.clear()
            self._samples[key] = r
        return r

    def height(self, x, z):
        return self.column(x, z)[0]

    def is_water(self, x, z):
        c = self.column(x, z)
        return c[1] is not None and c[4] is None

    def surface(self, x, z):
        """Where a person would stand at (x, z): the top of the ground, a bridge deck, or the water surface."""
        h, water, b, road, bridge = self.column(x, z)
        if bridge is not None:
            return bridge + 1
        if water is not None:
            return water + 1
        return h + 1

    # ------------------------------------------------------------------ cells
    def cell_of(self, x, z):
        cx = min(self.N - 1, max(0, int(x) // self.cell))
        cz = min(self.N - 1, max(0, int(z) // self.cell))
        return cz * self.N + cx

    def center(self, ci):
        h = self.cell // 2
        return (ci % self.N) * self.cell + h, (ci // self.N) * self.cell + h

    def info(self, ci):
        r = self._info.get(ci)
        if r is None:
            r = self._make_info(ci)
            self._info[ci] = r
        return r

    def _make_info(self, ci):
        self.stats["cells"] += 1
        x, z = self.center(ci)
        if self.grid_mode:
            h = int(self.grid_h[ci])
            b = int(self.grid_b[ci])
            if b in _B_SEA:
                kind = SEA
            elif b == _B_RIVER or h < WATER:
                kind = WATERC
            else:
                kind = LAND
        else:
            h, water, b, road, bridge = self.column(x, z)
            kind = LAND if water is None or bridge is not None else (SEA if b in _B_SEA else WATERC)
        road = town = False
        wm = self.wm
        feats = wm._seg_index.get((int(x) // 64, int(z) // 64), ())
        half = self.cell * 0.55
        for kind_, ref in feats:
            if kind_ == "road" and not road:
                ri, i = ref
                rd = wm.roads[ri]
                a, c = rd["pts"][i], rd["pts"][i + 1]
                if _pt_seg(x, z, a[0], a[1], c[0], c[1]) < half + rd.get("w", 2.5):
                    road = True
            elif kind_ == "site" and not town:
                st = wm.sites[ref]
                if math.hypot(x - st["x"], z - st["z"]) < st.get("r", 40) * 1.05:
                    town = True
        f = _FACT[b] if 0 <= b < len(_FACT) else 1.2
        if road:
            f = min(f, ROAD_F)
        elif town:
            f = min(f, TOWN_F)
        if kind == WATERC and town:
            kind = LAND                    # a town fills or bridges the river that runs through it
            f = min(f, TOWN_F * 1.4)
        return CellInfo(h, kind, f, road, town, b)

    def passable(self, ci):
        return self.info(ci).kind == LAND

    def nearest_land(self, ci, reach=4):
        """The nearest land cell (ring by ring), for starts and goals that fall in water."""
        if self.passable(ci):
            return ci
        cx, cz = ci % self.N, ci // self.N
        best = None
        for r in range(1, reach + 1):
            for dx in range(-r, r + 1):
                for dz in (-r, r) if abs(dx) != r else range(-r, r + 1):
                    nx, nz = cx + dx, cz + dz
                    if 0 <= nx < self.N and 0 <= nz < self.N:
                        n = nz * self.N + nx
                        if self.passable(n):
                            d = dx * dx + dz * dz
                            if best is None or d < best[0]:
                                best = (d, n)
            if best is not None:
                return best[1]
        return None

    # ------------------------------------------------------------------ rivers and bridges
    def _river_segs(self, x, z):
        key = (int(x) // 64, int(z) // 64)
        cache = self.__dict__.setdefault("_rseg", {})
        r = cache.get(key)
        if r is None:
            r = cache[key] = tuple(ref for kind, ref in self.wm._seg_index.get(key, ()) if kind == "river")
        return r

    def bridges(self):
        """Every place a road crosses a river: [{"ri", "x", "z", "a": [x, z], "b": [x, z], "deck", "w"}] (built once)."""
        if self._bridges is not None:
            return self._bridges
        out = []
        wm = self.wm
        for rdi, rd in enumerate(wm.roads):
            pts = rd["pts"]
            for i in range(len(pts) - 1):
                (ax, az), (bx, bz) = pts[i], pts[i + 1]
                cand = set()
                for (px, pz) in ((ax, az), (bx, bz), ((ax + bx) / 2.0, (az + bz) / 2.0)):
                    cand.update(self._river_segs(px, pz))
                for (ri, k) in cand:
                    r = wm.rivers[ri]
                    (cx, cz), (dx, dz) = r["pts"][k], r["pts"][k + 1]
                    hit = _seg_cross(ax, az, bx, bz, cx, cz, dx, dz)
                    if hit is None:
                        continue
                    t, u = hit
                    x, z = ax + (bx - ax) * t, az + (bz - az) * t
                    if any(o["ri"] == ri and abs(o["x"] - x) + abs(o["z"] - z) < 6 for o in out):
                        continue
                    L = math.hypot(bx - ax, bz - az) or 1.0
                    ux, uz = (bx - ax) / L, (bz - az) / L
                    w = r["w"][k] + (r["w"][k + 1] - r["w"][k]) * u
                    reach = w + 4.0
                    deck = None
                    for s in (-0.5, 0.0, 0.5):
                        c = self.column(x + ux * s * w, z + uz * s * w)
                        if c[4] is not None:
                            deck = c[4]
                            break
                    if deck is None:
                        lv = r["lv"][k]
                        deck = int(max(lv + 2, self.column(x - ux * reach, z - uz * reach)[0]))
                    out.append({"ri": ri, "road": rdi, "x": round(x, 1), "z": round(z, 1), "w": round(w, 2), "deck": int(deck),
                                "a": [round(x - ux * reach, 1), round(z - uz * reach, 1)],
                                "b": [round(x + ux * reach, 1), round(z + uz * reach, 1)]})
        self._bridges = out
        self._bridges_by_river = {}
        for k, br in enumerate(out):
            self._bridges_by_river.setdefault(br["ri"], []).append(k)
        return out

    def _crossings(self, ax, az, bx, bz):
        """Rivers the straight way from a to b crosses: [(t, ri, x, z, half-width, calm)] in order along the way."""
        segs = set(self._river_segs(ax, az))
        segs.update(self._river_segs(bx, bz))
        if not segs:
            return ()
        wm = self.wm
        out = []
        for (ri, k) in segs:
            r = wm.rivers[ri]
            (cx, cz), (dx, dz) = r["pts"][k], r["pts"][k + 1]
            hit = _seg_cross(ax, az, bx, bz, cx, cz, dx, dz)
            if hit is None:
                continue
            t, u = hit
            if any(o[1] == ri and abs(o[0] - t) < 0.08 for o in out):
                continue
            w = r["w"][k] + (r["w"][k + 1] - r["w"][k]) * u
            lv = r["lv"]
            calm = lv[k] == lv[k + 1] and (k == 0 or lv[k - 1] == lv[k]) and (k + 2 >= len(lv) or lv[k + 1] == lv[k + 2])
            out.append((t, ri, ax + (bx - ax) * t, az + (bz - az) * t, w, calm))
        out.sort()
        return out

    def _bridge_near(self, ri, x, z, reach=BRIDGE_REACH):
        self.bridges()
        best = None
        for k in self._bridges_by_river.get(ri, ()):
            br = self._bridges[k]
            d = math.hypot(br["x"] - x, br["z"] - z)
            if d <= reach and (best is None or d < best[0]):
                best = (d, k)
        return best[1] if best else None

    def _in_town(self, x, z):
        for kind, ref in self.wm._seg_index.get((int(x) // 64, int(z) // 64), ()):
            if kind == "site":
                st = self.wm.sites[ref]
                if math.hypot(x - st["x"], z - st["z"]) < st.get("r", 40) * 0.95:
                    return True
        return False

    # ------------------------------------------------------------------ steps between cells
    def edge(self, a, b, diag):
        """(cost, crossings) of the step from cell a to neighbouring cell b, or None if it can't be walked."""
        key = (a, b)
        r = self._edges.get(key, False)
        if r is not False:
            return r
        r = self._make_edge(a, b, diag)
        if len(self._edges) > 400000:
            self._edges.clear()
        self._edges[key] = r
        return r

    def _make_edge(self, a, b, diag):
        self.stats["edges"] += 1
        ia, ib = self.info(a), self.info(b)
        if ib.kind != LAND or ia.kind != LAND:
            return None
        N = self.N
        if diag:
            # never cut a corner across water: both cells beside the diagonal must be dry
            ax_, az_ = a % N, a // N
            bx_, bz_ = b % N, b // N
            if not self.passable(az_ * N + bx_) and not self.passable(bz_ * N + ax_):
                return None
        ax, az = self.center(a)
        bx, bz = self.center(b)
        dist = self.cell * (SQ2 if diag else 1.0)
        dh = ib.h - ia.h
        graded = ia.road and ib.road
        if abs(dh) / dist > CLIFF_SLOPE and not graded:
            hm = self.height((ax + bx) * 0.5, (az + bz) * 0.5)
            half = dist * 0.5
            if max(abs(hm - ia.h), abs(ib.h - hm)) / half > SHEER:
                return None                          # a cliff: nobody walks up (or down) that
        f = (ia.f + ib.f) * 0.5
        cost = dist * f
        if dh > 0:
            cost += dh * 1.1 + dh * dh / dist * 0.9
        else:
            cost += -dh * 0.3 + dh * dh / dist * 0.4
        cross = []
        for (t, ri, x, z, w, calm) in self._crossings(ax, az, bx, bz):
            if self._in_town(x, z):
                cost += 2.0                          # the town's own streets and bridges
                continue
            k = self._bridge_near(ri, x, z)
            if k is not None:
                br = self._bridges[k]
                pa, pb = br["a"], br["b"]
                if math.hypot(pa[0] - ax, pa[1] - az) > math.hypot(pb[0] - ax, pb[1] - az):
                    pa, pb = pb, pa
                detour = math.hypot(pa[0] - ax, pa[1] - az) + math.hypot(pb[0] - pa[0], pb[1] - pa[1]) + \
                    math.hypot(bx - pb[0], bz - pb[1]) - dist
                cost += max(0.0, detour) * 0.8 + 1.0
                cross.append(("bridge", k, t))
            elif w <= FORD_W and calm:
                cost += 14.0                         # wading a stream
                cross.append(("ford", (round(x, 1), round(z, 1)), t))
            else:
                return None                          # too wide or too wild to cross here, and no bridge near
        return (cost, tuple(cross))

    # ------------------------------------------------------------------ blocked cells (found by walkers)
    def block(self, x, z, until):
        ci = self.cell_of(x, z)
        self.blocked[ci] = until
        self.version += 1

    def blocked_at(self, ci, now):
        u = self.blocked.get(ci)
        if u is None:
            return False
        if u < now:
            self.blocked.pop(ci, None)
            return False
        return True

    # ------------------------------------------------------------------ travel
    def factor_at(self, x, z):
        return self.info(self.cell_of(x, z)).f

    def speed_at(self, x, z):
        """How fast (relative to open grassland) one walks here: 1.8 on a road, 0.5 in a swamp."""
        return 1.0 / max(0.3, self.factor_at(x, z))


def _pt_seg(px, pz, ax, az, bx, bz):
    vx, vz = bx - ax, bz - az
    L2 = vx * vx + vz * vz
    if L2 <= 1e-9:
        return math.hypot(px - ax, pz - az)
    t = max(0.0, min(1.0, ((px - ax) * vx + (pz - az) * vz) / L2))
    return math.hypot(px - ax - vx * t, pz - az - vz * t)


# ---------------------------------------------------------------------------
class RouteSearch:
    """A* over route cells from (x, z) start to (x, z) goal that can run a little at a time.  When done, .result is
    the route (see make_route) or None; .partial() gives the way to the reachable cell closest to the goal.

    trail(x, z) -> strength of the trail field there; trail_mode "follow" makes trodden ways cheaper, "avoid" dearer.
    near: accept any cell within that many blocks of the goal."""

    def __init__(self, lm, start, goal, max_nodes=9000, near=0.0, trail=None, trail_mode=None, now=0.0):
        self.lm = lm
        self.start_xz = (float(start[0]), float(start[1]))
        self.goal_xz = (float(goal[0]), float(goal[1]))
        self.max_nodes = max_nodes
        self.near = near
        self.trail = trail
        self.trail_mode = trail_mode
        self.now = now
        self.done = False
        self.failed = False
        self.result = None
        self.expanded = 0
        s = lm.nearest_land(lm.cell_of(*self.start_xz))
        g = lm.nearest_land(lm.cell_of(*self.goal_xz), reach=6)
        if s is None or g is None:
            self.done = self.failed = True
            return
        self.s, self.g = s, g
        self.gx, self.gz = lm.center(g)
        self.open = [(self._h(s), 0.0, s)]
        self.came = {s: None}
        self.gcost = {s: 0.0}
        self.cross = {}
        self.best = (self._h(s), s)
        lm.stats["searches"] += 1

    def _h(self, ci):
        x, z = self.lm.center(ci)
        return math.hypot(x - self.gx, z - self.gz) * 1.08

    def step(self, budget):
        if self.done:
            return True
        lm = self.lm
        N = lm.N
        openh, came, gcost, cross = self.open, self.came, self.gcost, self.cross
        trail, mode, now = self.trail, self.trail_mode, self.now
        blocked = lm.blocked
        n = 0
        g = self.g
        near2 = self.near * self.near
        while openh and n < budget and self.expanded < self.max_nodes:
            f, gc, cur = heapq.heappop(openh)
            if gc > gcost.get(cur, 1e18) + 1e-9:
                continue
            self.expanded += 1
            lm.stats["expanded"] += 1
            n += 1
            hd = f - gc
            if hd < self.best[0]:
                self.best = (hd, cur)
            arrived = cur == g
            if not arrived and near2 > 0:
                px, pz = lm.center(cur)
                arrived = (px - self.gx) ** 2 + (pz - self.gz) ** 2 <= near2
            if arrived:
                self.result = self._route(cur)
                self.done = True
                return True
            cx, cz = cur % N, cur // N
            for dx, dz, _ in N8:
                nx, nz = cx + dx, cz + dz
                if nx < 0 or nz < 0 or nx >= N or nz >= N:
                    continue
                nb = nz * N + nx
                e = lm.edge(cur, nb, dx != 0 and dz != 0)
                if e is None:
                    continue
                cost = e[0]
                if blocked and nb in blocked and lm.blocked_at(nb, now):
                    cost *= 4.0
                if trail is not None:
                    x, z = lm.center(nb)
                    s = trail(x, z)
                    if s > 0.02:
                        cost *= (1.0 - 0.3 * min(1.0, s)) if mode == "follow" else (1.0 + 0.4 * min(2.0, s))
                ng = gc + cost
                if ng < gcost.get(nb, 1e18):
                    gcost[nb] = ng
                    came[nb] = cur
                    if e[1]:
                        cross[nb] = e[1]
                    else:
                        cross.pop(nb, None)
                    heapq.heappush(openh, (ng + self._h(nb), ng, nb))
        if openh and self.expanded < self.max_nodes:
            return False
        self.done = True
        return True

    def run(self):
        while not self.done:
            self.step(1 << 30)
        return self.result

    def partial(self):
        if self.failed or not hasattr(self, "came"):
            return None
        return self._route(self.best[1], partial=True)

    def _route(self, end, partial=False):
        cells = []
        c = end
        while c is not None:
            cells.append(c)
            c = self.came[c]
        cells.reverse()
        return make_route(self.lm, cells, self.cross, self.start_xz, None if partial else self.goal_xz,
                          cost=self.gcost.get(end, 0.0), partial=partial)


def make_route(lm, cells, cross, start_xz, goal_xz, cost=0.0, partial=False):
    """Waypoints from a chain of cells: {"pts": [[x, y, z, flag], ...], "len", "cost", "partial", "crossings"}.
    flag: "" (open ground), "road", "bridge" (the two ends of a bridge's deck) or "ford"."""
    pts = [[round(start_xz[0], 1), lm.surface(*start_xz), round(start_xz[1], 1), ""]]
    crossings = []
    bridges = lm.bridges()
    for k, ci in enumerate(cells):
        x, z = lm.center(ci)
        for kind, ref, t in cross.get(ci, ()):
            if kind == "bridge":
                br = bridges[ref]
                pa, pb = br["a"], br["b"]
                last = pts[-1]
                if math.hypot(pa[0] - last[0], pa[1] - last[2]) > math.hypot(pb[0] - last[0], pb[1] - last[2]):
                    pa, pb = pb, pa
                pts.append([pa[0], lm.surface(pa[0], pa[1]), pa[1], "bridge"])
                pts.append([pb[0], lm.surface(pb[0], pb[1]), pb[1], "bridge"])
                crossings.append({"kind": "bridge", "x": br["x"], "z": br["z"], "deck": br["deck"], "river": br["ri"]})
            else:
                fx, fz = ref
                pts.append([fx, lm.surface(fx, fz), fz, "ford"])
                crossings.append({"kind": "ford", "x": fx, "z": fz})
        if k == 0 or (k == len(cells) - 1 and goal_xz is not None):
            continue                                    # (the exact start and goal points stand for these cells)
        inf = lm.info(ci)
        pts.append([x, lm.surface(x, z) if not lm.grid_mode else inf.h + 1, z, "road" if inf.road else ""])
    if goal_xz is not None:
        pts.append([round(goal_xz[0], 1), lm.surface(*goal_xz), round(goal_xz[1], 1), ""])
    pts = simplify(pts)
    length = sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][2] - pts[i][2]) for i in range(len(pts) - 1))
    return {"pts": pts, "len": round(length, 1), "cost": round(cost, 1), "partial": partial, "crossings": crossings}


def simplify(pts, max_seg=34.0):
    """Drop waypoints that lie on a straight line between their neighbours (never bridge or ford points), keeping
    legs short enough for the local planner."""
    if len(pts) < 3:
        return pts
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        p, q, r = out[-1], pts[i], pts[i + 1]
        if q[3] in ("bridge", "ford") or r[3] in ("bridge", "ford") or p[3] in ("bridge", "ford"):
            out.append(q)
            continue
        d1x, d1z = q[0] - p[0], q[2] - p[2]
        d2x, d2z = r[0] - q[0], r[2] - q[2]
        straight = abs(d1x * d2z - d1z * d2x) < 1e-6 and d1x * d2x + d1z * d2z > 0
        if straight and math.hypot(r[0] - p[0], r[2] - p[2]) <= max_seg and q[3] == r[3]:
            continue
        out.append(q)
    out.append(pts[-1])
    return out


# ---------------------------------------------------------------------------
_MAPS = {}


def landmap(wm):
    """The shared LandMap of a world map (one per map object)."""
    lm = _MAPS.get(id(wm))
    if lm is None or lm.wm is not wm:
        if len(_MAPS) > 4:
            _MAPS.clear()
        lm = LandMap(wm)
        _MAPS[id(wm)] = lm
    return lm


def plan_route(lm, start, goal, max_nodes=9000, near=0.0, trail=None, trail_mode=None, now=0.0, allow_partial=True):
    """Plan a route from (x, z) start to (x, z) goal at once (cached).  Returns the route dict or None."""
    key = (lm.cell_of(*start), lm.cell_of(*goal), trail_mode, lm.version, int(near))
    hit = lm.routes.get(key)
    if hit is not None and trail is None:
        lm.routes.move_to_end(key)
        return _rebase(lm, hit, start, goal)
    rs = RouteSearch(lm, start, goal, max_nodes=max_nodes, near=near, trail=trail, trail_mode=trail_mode, now=now)
    res = rs.run()
    if res is None and allow_partial:
        res = rs.partial()
    if res is not None and trail is None:
        lm.routes[key] = res
        if len(lm.routes) > 160:
            lm.routes.popitem(last=False)
    return res


def _rebase(lm, route, start, goal):
    """A cached route between the same cells, with this trip's exact start and goal."""
    pts = [list(p) for p in route["pts"]]
    if pts:
        pts[0] = [round(start[0], 1), lm.surface(*start), round(start[1], 1), pts[0][3]]
        if not route.get("partial"):
            pts[-1] = [round(goal[0], 1), lm.surface(*goal), round(goal[1], 1), pts[-1][3]]
    out = dict(route)
    out["pts"] = pts
    return out


def route_length(pts, i0=0):
    return sum(math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][2] - pts[i][2]) for i in range(i0, len(pts) - 1))


def walk_time(lm, pts, speed=1.45, i0=0):
    """Game seconds a walker at `speed` blocks per second on open grassland needs for the route (terrain-weighted)."""
    t = 0.0
    for i in range(i0, len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        d = math.hypot(b[0] - a[0], b[2] - a[2])
        f = lm.factor_at((a[0] + b[0]) * 0.5, (a[2] + b[2]) * 0.5)
        if a[3] == "ford" or b[3] == "ford":
            f = max(f, 2.5)
        t += d * f / speed + max(0.0, b[1] - a[1]) * 0.6
    return t
