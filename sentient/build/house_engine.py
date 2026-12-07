"""HOUSE engine: assembles houses, shops and civic buildings from prefab parts.

Conventions (local blueprint space):
  * the front wall is z = 0 and the main door faces north (-z)
  * a storey is 4 blocks: floor slab at y = f, three air blocks f+1..f+3
    (standard ceiling height of 3 blocks), the next slab at f+4
  * local y = 0 maps onto the town's ground block, so the floor surface is
    level with the street outside the door
"""
import random

from ..world import blocks as B
from .blueprint import (Blueprint, PH_FOUND, PH_FLOOR, PH_WALL, PH_UPPER, PH_ROOF, PH_OPEN, PH_INTERIOR, PH_FURNISH)
from .palettes import palette

b = B.bid
N_, E_, S_, W_ = 0, 1, 2, 3
DOOR_UPPER = 16
STOREY = 4

# --------------------------------------------------------------------------
# Building programs: which rooms/stations a kind of building contains.
PROGRAMS = {
    "house": {"ground": ["living", "kitchen"], "upper": ["bedroom", "bedroom", "bath"], "public": False},
    "shop": {"ground": ["shop", "storage"], "upper": ["bedroom", "living", "bath"], "public": True},
    "workshop": {"ground": ["workshop", "storage"], "upper": ["bedroom", "living"], "public": True},
    "tavern": {"ground": ["taproom", "kitchen"], "upper": ["inn", "inn", "inn", "bedroom"], "public": True},
    "temple": {"ground": ["nave"], "upper": [], "public": True, "tall": True},
    "townhall": {"ground": ["hall", "office"], "upper": ["office", "archive"], "public": True},
    "library": {"ground": ["library"], "upper": ["library", "office"], "public": True},
    "school": {"ground": ["classroom"], "upper": ["classroom"], "public": True},
    "clinic": {"ground": ["ward", "surgery"], "upper": ["bedroom", "storage"], "public": True},
    "bank": {"ground": ["banking", "vault"], "upper": ["office", "office"], "public": True},
    "exchange": {"ground": ["trading"], "upper": ["office"], "public": True},
    "guardhouse": {"ground": ["guardroom", "armory"], "upper": ["barracks"], "public": True},
    "guildhall": {"ground": ["guild", "storage"], "upper": ["office", "bedroom"], "public": True},
    "manor": {"ground": ["hall", "dining", "kitchen", "office"], "upper": ["bedroom", "bedroom", "bath", "bedroom"], "public": False},
    "warehouse": {"ground": ["warehouse"], "upper": [], "public": False},
    "music_hall": {"ground": ["stage_hall"], "upper": [], "public": True, "tall": True},
    "barn": {"ground": ["barn"], "upper": [], "public": False, "tall": True},
}


def _choose_window_cols(length, style, rng):
    """x positions (along a wall of given length, excluding corners) for windows."""
    cols = []
    if length < 3:
        return cols
    if style == "band":
        return list(range(1, length - 1))
    step = {"small": 4, "pairs": 4, "tall": 3}.get(style, 4)
    start = 2 if style != "pairs" else 1
    i = start
    while i < length - 1:
        cols.append(i)
        if style == "pairs" and i + 1 < length - 1:
            cols.append(i + 1)
        i += step if style != "pairs" else 5
    return cols


class Plan:
    """2D occupancy plan of one floor used for furniture placement."""

    def __init__(self, w, d):
        self.w = w
        self.d = d
        self.cells = {}  # (x,z) -> 'wall' | 'free' | 'res' | 'used'

    def mark(self, x, z, v):
        self.cells[(x, z)] = v

    def get(self, x, z):
        return self.cells.get((x, z), "wall")

    def free(self, x, z):
        return self.cells.get((x, z)) == "free"


class HouseEngine:
    def __init__(self, spec):
        self.spec = spec
        self.rng = random.Random(spec.get("seed", 1))
        self.cult = spec.get("culture", "hearth")
        self.tier = spec.get("tier", 1)
        self.p = palette(self.cult, self.tier, spec.get("variant", 0), spec.get("tech", 0.5))
        self.w = max(5, spec["w"])
        self.d = max(5, spec["d"])
        self.kind = spec.get("kind", "house")
        self.prog = PROGRAMS.get(self.kind, PROGRAMS["shop"] if spec.get("stations") else PROGRAMS["house"])
        lo, hi = self.p["floors"]
        self.floors = spec.get("floors") or self.rng.randint(lo, hi)
        if self.prog.get("tall") or self.w < 7 or self.d < 7:
            self.floors = 1 if self.prog.get("tall") else min(self.floors, 1 if (self.w < 7 or self.d < 7) else self.floors)
        self.base = 3 if (self.p.get("stilts") and self.kind in ("house", "shop", "workshop")) else 0
        self.bp = Blueprint(self.w, self.d, self.kind)
        self.plans = []
        self.door_x = self.w // 2
        self.stairs = []

    # ------------------------------------------------------------------
    def storey_y(self, k):
        return self.base + k * STOREY

    def build(self):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        tall = self.prog.get("tall")
        storey_h = STOREY * (2 if tall else 1)
        top = self.base + self.floors * storey_h  # slab of the roof base
        self.top = top
        # site clearing: interior volume
        bp.air(0, self.base + 1, 0, w - 1, top + 12, d - 1)
        bp.phase = PH_FOUND
        # stilts / foundation
        if self.base > 0:
            for x in range(0, w, 3):
                for z in range(0, d, 3):
                    bp.fill(x, 0, z, x, self.base - 1, z, p["found"], 0)
            for x in (0, w - 1):
                for z in (0, d - 1):
                    bp.fill(x, 0, z, x, self.base - 1, z, p["found"], 0)
        else:
            bp.fill(0, -1, 0, w - 1, -1, d - 1, p["found"])
        # floor slabs
        bp.phase = PH_FLOOR
        for k in range(self.floors + 1):
            y = self.base + k * storey_h
            mat = p["floor"] if k < self.floors else p["ceil"]
            if k == 0 and self.base == 0:
                bp.fill(0, y, 0, w - 1, y, d - 1, p["found"])
                bp.fill(1, y, 1, w - 2, y, d - 2, p["floor"])
            else:
                bp.fill(0, y, 0, w - 1, y, d - 1, p["ceil"] if k > 0 else p["floor"])
                if k < self.floors:
                    bp.fill(1, y, 1, w - 2, y, d - 2, p["floor"])
        # exterior walls
        bp.phase = PH_WALL
        for k in range(self.floors):
            y0 = self.base + k * storey_h
            wall = p["wall"] if (k == 0 or not p.get("wall2")) else p["wall2"]
            if k == 0 and p.get("wall2") and self.floors == 1 and self.rng.random() < 0.5:
                wall = p["wall"]
            for y in range(y0 + 1, y0 + storey_h):
                for x in range(w):
                    bp.set(x, y, 0, wall)
                    bp.set(x, y, d - 1, wall)
                for z in range(d):
                    bp.set(0, y, z, wall)
                    bp.set(w - 1, y, z, wall)
            if p.get("trim") and k > 0:
                for x in range(w):
                    bp.set(x, y0, 0, p["trim"])
                    bp.set(x, y0, d - 1, p["trim"])
                for z in range(d):
                    bp.set(0, y0, z, p["trim"])
                    bp.set(w - 1, y0, z, p["trim"])
        # corner posts
        if p.get("corner"):
            for (x, z) in ((0, 0), (w - 1, 0), (0, d - 1), (w - 1, d - 1)):
                bp.fill(x, self.base + 1, z, x, top, z, p["corner"], 0)
        # windows
        bp.phase = PH_OPEN
        self._windows(top, storey_h)
        # main door
        self._door(self.door_x, self.base + 1, 0, N_, main=True)
        if self.base > 0:
            self._entry_stairs()
        # roof
        bp.phase = PH_ROOF
        self._roof(top)
        # interior: rooms, stairs, furniture
        bp.phase = PH_INTERIOR
        self._interior(storey_h)
        # exterior details
        bp.phase = PH_FURNISH
        self._exterior_details(top)
        if self.spec.get("ruined"):
            self._ruin()
        bp.meta.update({"floors": self.floors, "top": top, "door": (self.door_x, self.base + 1, 0), "kind": self.kind,
                        "tier": self.tier, "culture": self.cult, "base": self.base})
        return bp

    # ------------------------------------------------------------------
    def _windows(self, top, storey_h):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        win = p["window"]
        style = p["win_style"]
        for k in range(self.floors):
            y0 = self.base + k * storey_h
            ys = [y0 + 2]
            if style in ("tall",) or self.prog.get("tall"):
                ys = [y0 + 2, y0 + 3] if not self.prog.get("tall") else [y0 + 2, y0 + 3, y0 + 4, y0 + 5]
            if style == "band":
                ys = [y0 + 2, y0 + 3]
            for x in _choose_window_cols(w, style, self.rng):
                if k == 0 and abs(x - self.door_x) <= 1:
                    continue
                for y in ys:
                    self._win(x, y, 0, win)
                    self._win(x, y, d - 1, win)
            for z in _choose_window_cols(d, style, self.rng):
                for y in ys:
                    self._win(0, y, z, win)
                    self._win(w - 1, y, z, win)

    def _win(self, x, y, z, win):
        if win:
            self.bp.set(x, y, z, win)
        else:
            # destitute homes: small shuttered opening
            self.bp.set(x, y, z, b("iron_bars") if self.cult in ("iron", "ashen", "meridian") else B.FENCE["oak"])

    def _door(self, x, y, z, face, main=False):
        bp = self.bp
        door = self.p["door"]
        if self.kind in ("shop", "tavern", "bank", "exchange") and self.cult == "meridian":
            door = B.DOOR["glass"]
        bp.set(x, y, z, door, face)
        bp.set(x, y + 1, z, door, face | DOOR_UPPER)
        dx, dz = B.DIRS[face]
        a = bp.anchor("door" if main else "idoor", x, y, z, face=face, outside=(x + dx, y, z + dz), inside=(x - dx, y, z - dz),
                      main=main)
        if main and self.base == 0:
            # threshold path outside the door
            bp.set(x + dx, y - 1, z + dz, self.p["path"] if self.p["path"] else b("path"))
            bp.air(x + dx, y, z + dz, x + dx, y + 2, z + dz)
        return a

    def _entry_stairs(self):
        """Stilted houses: porch platform and a stair down to the ground."""
        bp = self.bp
        p = self.p
        y = self.base
        x = self.door_x
        bp.fill(x - 1, y, -1, x + 1, y, -1, p["floor"])
        for i in range(self.base):
            bp.set(x, y - 1 - i, -2 - i, B.STAIRS["oak"], S_)
            bp.air(x, y - i, -2 - i, x, y + 2 - i, -2 - i)
        bp.set(x - 1, y + 1, -1, p["rail"])
        bp.set(x + 1, y + 1, -1, p["rail"])

    # ------------------------------------------------------------------
    def _roof(self, top):
        kind = self.p["roof_kind"]
        if self.prog.get("tall") and kind == "flat" and self.cult not in ("meridian", "sun"):
            kind = "gable"
        if kind == "gable":
            self._roof_gable(top, steep=False)
        elif kind == "steep":
            self._roof_gable(top, steep=True)
        elif kind == "hip":
            self._roof_hip(top)
        elif kind == "shed":
            self._roof_shed(top)
        elif kind == "dome":
            self._roof_flat(top)
            self._dome(top)
        else:
            self._roof_flat(top)

    def _roof_gable(self, top, steep=False):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        ov = p["overhang"]
        st = p["roof_st"]
        rb = p["roof"]
        gable_wall = p.get("wall2") or p["wall"]
        # ridge runs along the longer side for a nicer silhouette
        along_x = w >= d
        if along_x:
            span = d
        else:
            span = w
        layers = (span + 2 * ov + 1) // 2
        rise = 2 if steep else 1
        for i in range(layers):
            lo = -ov + i
            hi = span - 1 + ov - i
            for r in range(rise):
                y = top + 1 + i * rise + r
                if along_x:
                    for x in range(-ov, w + ov):
                        if lo == hi:
                            bp.set(x, y, lo, rb)
                        elif lo < hi:
                            if r == rise - 1:
                                bp.set(x, y, lo, st, S_)
                                bp.set(x, y, hi, st, N_)
                            else:
                                bp.set(x, y, lo, rb)
                                bp.set(x, y, hi, rb)
                    # gable end triangles
                    for z in range(max(0, lo + 1), min(d - 1, hi - 1) + 1):
                        bp.set(0, y, z, gable_wall)
                        bp.set(w - 1, y, z, gable_wall)
                else:
                    for z in range(-ov, d + ov):
                        if lo == hi:
                            bp.set(lo, y, z, rb)
                        elif lo < hi:
                            if r == rise - 1:
                                bp.set(lo, y, z, st, E_)
                                bp.set(hi, y, z, st, W_)
                            else:
                                bp.set(lo, y, z, rb)
                                bp.set(hi, y, z, rb)
                    for x in range(max(0, lo + 1), min(w - 1, hi - 1) + 1):
                        bp.set(x, y, 0, gable_wall)
                        bp.set(x, y, d - 1, gable_wall)
            if lo >= hi:
                break
        # gable window
        if span >= 7 and self.p["window"]:
            y = top + 2 * rise
            if along_x:
                bp.set(0, y, d // 2, self.p["window"])
                bp.set(w - 1, y, d // 2, self.p["window"])
            else:
                bp.set(w // 2, y, 0, self.p["window"])
                bp.set(w // 2, y, d - 1, self.p["window"])

    def _roof_hip(self, top):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        ov = p["overhang"]
        st = p["roof_st"]
        rb = p["roof"]
        i = 0
        while True:
            x0, z0 = -ov + i, -ov + i
            x1, z1 = w - 1 + ov - i, d - 1 + ov - i
            y = top + 1 + i
            if x0 > x1 or z0 > z1:
                break
            if x0 == x1 or z0 == z1:
                bp.fill(x0, y, z0, x1, y, z1, rb)
                break
            for x in range(x0, x1 + 1):
                bp.set(x, y, z0, st, S_)
                bp.set(x, y, z1, st, N_)
            for z in range(z0 + 1, z1):
                bp.set(x0, y, z, st, E_)
                bp.set(x1, y, z, st, W_)
            if x1 - x0 <= 1 or z1 - z0 <= 1:
                bp.fill(x0, y, z0, x1, y, z1, rb)
                break
            i += 1

    def _roof_shed(self, top):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        n = (d + 1) // 2
        for i in range(n):
            y = top + 1 + i
            z = d - 1 - i * 2
            for x in range(-1, w + 1):
                for zz in (z, z - 1):
                    if 0 <= zz < d:
                        bp.set(x, y, zz, p["roof"] if zz == z - 1 else p["roof_st"], N_ if zz == z else 0)
            # fill side walls under the slope
            for zz in range(max(0, z - 1), d):
                for yy in range(top + 1, y):
                    bp.set(0, yy, zz, p["wall"])
                    bp.set(w - 1, yy, zz, p["wall"])
        for x in range(w):
            for yy in range(top + 1, top + 1 + n - 1):
                if bp.get(x, yy, 0) is None:
                    bp.set(x, yy, 0, p["wall"])

    def _roof_flat(self, top):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        if p.get("parapet"):
            for x in range(w):
                bp.set(x, top + 1, 0, p["trim"] or p["wall"])
                bp.set(x, top + 1, d - 1, p["trim"] or p["wall"])
            for z in range(d):
                bp.set(0, top + 1, z, p["trim"] or p["wall"])
                bp.set(w - 1, top + 1, z, p["trim"] or p["wall"])
        if self.cult == "meridian" and w >= 7 and d >= 7 and self.rng.random() < 0.5:
            # rooftop units
            bp.set(2, top + 1, 2, b("gear_block"))
            bp.set(3, top + 1, 2, b("metal_grate"))

    def _dome(self, top):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        r = min(w, d) // 2 - 1
        if r < 2:
            return
        cx = (w - 1) / 2.0
        cz = (d - 1) / 2.0
        for y in range(0, r + 1):
            for x in range(w):
                for z in range(d):
                    dd = ((x - cx) ** 2 + (y * 1.15) ** 2 + (z - cz) ** 2) ** 0.5
                    if r - 0.6 <= dd <= r + 0.4:
                        bp.set(x, top + 1 + y, z, p["roof"])
        bp.set(int(cx), top + 2 + r, int(cz), b("gold_block") if self.tier >= 3 else p["roof"])

    # ------------------------------------------------------------------
    def _interior(self, storey_h):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        ground = list(self.prog["ground"])
        upper = list(self.prog["upper"])
        stations = list(self.spec.get("stations") or [])
        residents = self.spec.get("residents", 0)
        # assign rooms to floors
        floors_rooms = []
        for k in range(self.floors):
            if k == 0:
                rooms = ground
            else:
                rooms = upper[(k - 1) * 2:(k - 1) * 2 + 3] or ["bedroom"]
            floors_rooms.append(list(rooms))
        if self.floors == 1 and self.kind in ("house", "shop", "workshop") and "bedroom" not in floors_rooms[0]:
            # single storey: sleep where you live
            if self.kind == "house":
                floors_rooms[0] = ["living", "bedroom"] if w * d >= 42 else ["cottage"]
            else:
                floors_rooms[0] = floors_rooms[0][:1] + ["bedroom"] if residents else floors_rooms[0][:2]
        # plan stairs first
        if self.floors > 1:
            self._plan_stairs(storey_h)
        for k in range(self.floors):
            y = self.base + k * storey_h
            plan = Plan(w, d)
            for x in range(1, w - 1):
                for z in range(1, d - 1):
                    plan.mark(x, z, "free")
            # stairs footprint
            for s in self.stairs:
                if s["k"] == k:
                    for (sx, sz) in s["cells_lower"]:
                        plan.mark(sx, sz, "used")
                    for (sx, sz) in s["approach_lower"]:
                        if plan.free(sx, sz):
                            plan.mark(sx, sz, "res")
                if s["k"] == k - 1:
                    for (sx, sz) in s["cells_upper"]:
                        plan.mark(sx, sz, "used")
                    for (sx, sz) in s["approach_upper"]:
                        if plan.free(sx, sz):
                            plan.mark(sx, sz, "res")
            if k == 0:
                plan.mark(self.door_x, 1, "res")
                if plan.get(self.door_x, 2) == "free":
                    plan.mark(self.door_x, 2, "res")
            rooms = floors_rooms[k]
            rects = self._split_rooms(plan, rooms, y, k)
            for (name, x0, z0, x1, z1) in rects:
                self._furnish(name, x0, z0, x1, z1, y, k, plan, stations)
            self._lights(rects, y, storey_h)
            self.plans.append(plan)
        # leftover stations get placed in ground floor
        if stations:
            plan = self.plans[0]
            for st in list(stations):
                self._place_station(st, 1, 1, w - 2, d - 2, self.base, plan, stations)

    def _plan_stairs(self, storey_h):
        """Straight stair runs along the back wall, one per storey transition."""
        w, d = self.w, self.d
        bp = self.bp
        p = self.p
        st = p["stairs_in"]
        for k in range(self.floors - 1):
            f = self.base + k * storey_h
            # alternate direction each storey to make a switchback in tall buildings
            z = d - 2
            if (k % 2) == 0:
                sx = 1
                xs = [sx, sx + 1, sx + 2, sx + 3]
                face = E_
            else:
                sx = w - 2
                xs = [sx, sx - 1, sx - 2, sx - 3]
                face = W_
            if max(xs) > w - 2 or min(xs) < 1:
                continue
            bp.phase = PH_INTERIOR
            for i, x in enumerate(xs):
                bp.set(x, f + 1 + i, z, st, face)
                # headroom: clear blocks above each step
                for yy in range(f + 2 + i, f + 4 + i):
                    if yy == f + storey_h and i in (1, 2):
                        bp.clear(x, yy, z)
                    elif yy < f + storey_h:
                        bp.clear(x, yy, z)
                # support under steps
                for yy in range(f + 1, f + 1 + i):
                    bp.set(x, yy, z, p["floor"] if p["floor"] not in (b("dirt"), b("sand"), b("gravel")) else B.PLANKS["oak"])
            # opening in the upper slab above steps 1 and 2 (headroom)
            for i in (1, 2):
                bp.clear(xs[i], f + storey_h, z)
            # rails on the upper floor around the opening
            uy = f + storey_h + 1
            for i in (1, 2):
                bp.set(xs[i], uy, z - 1, p["rail"])
            bp.set(xs[0], uy, z, p["rail"])
            self.stairs.append({
                "k": k,
                "cells_lower": [(x, z) for x in xs] + [(xs[1], z - 1), (xs[2], z - 1)],
                "cells_upper": [(xs[1], z), (xs[2], z), (xs[0], z), (xs[1], z - 1), (xs[2], z - 1), (xs[3], z)],
                "approach_lower": [(xs[0] - (1 if face == E_ else -1), z), (xs[0], z - 1)],
                "approach_upper": [(xs[3] + (1 if face == E_ else -1), z), (xs[3], z - 1)],
                "bottom": (xs[0], f + 1, z), "top": (xs[3], f + storey_h + 1, z), "face": face,
            })
            bp.anchor("stairs", xs[0], f + 1, z, face=face, top=(xs[3], f + storey_h + 1, z), floor=k)

    def _split_rooms(self, plan, rooms, y, k):
        """Split the interior into rooms with partition walls and doorways."""
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        x0, z0, x1, z1 = 1, 1, w - 2, d - 2
        n = len(rooms)
        rects = []
        if n <= 1 or (x1 - x0 < 5 and z1 - z0 < 5):
            rects.append((rooms[0] if rooms else "living", x0, z0, x1, z1))
        else:
            # split along the longer axis into n bands (max 3)
            n = min(n, 3)
            horizontal = (x1 - x0) >= (z1 - z0)
            length = (x1 - x0 + 1) if horizontal else (z1 - z0 + 1)
            if length < n * 4:
                n = max(1, length // 4)
            weights = [2.0 if r in ("shop", "taproom", "nave", "hall", "library", "ward", "banking", "trading", "guild",
                                    "classroom", "workshop", "living", "stage_hall", "warehouse") else 1.0 for r in rooms[:n]]
            tot = sum(weights)
            cuts = []
            acc = 0.0
            for i in range(n - 1):
                acc += weights[i] / tot
                cuts.append(int(round((x0 if horizontal else z0) + acc * length)))
            starts = [(x0 if horizontal else z0)] + [c + 1 for c in cuts]
            ends = [c - 1 for c in cuts] + [(x1 if horizontal else z1)]
            for i in range(n):
                if horizontal:
                    rects.append((rooms[i], starts[i], z0, ends[i], z1))
                else:
                    rects.append((rooms[i], x0, starts[i], x1, ends[i]))
            # partition walls with doorways
            for c in cuts:
                if horizontal:
                    # wall at x = c from z0..z1, doorway near the front
                    dz = None
                    for cand in range(z0 + 1, z1 + 1):
                        if plan.get(c, cand) == "free" and plan.get(c - 1, cand) in ("free", "res") and plan.get(c + 1, cand) in ("free", "res"):
                            dz = cand
                            break
                    for z in range(z0, z1 + 1):
                        if plan.get(c, z) == "used":
                            continue
                        for yy in range(y + 1, y + 4):
                            bp.set(c, yy, z, p["wall"] if self.tier >= 2 else (p.get("wall2") or p["wall"]))
                        plan.mark(c, z, "wall")
                    if dz is not None:
                        bp.clear(c, y + 1, dz)
                        bp.clear(c, y + 2, dz)
                        if self.tier >= 1 and rooms[cuts.index(c) + 1] in ("bedroom", "bath", "vault", "office", "inn"):
                            self._door(c, y + 1, dz, E_)
                        plan.mark(c, dz, "res")
                        plan.mark(c - 1, dz, "res") if plan.free(c - 1, dz) else None
                        plan.mark(c + 1, dz, "res") if plan.free(c + 1, dz) else None
                else:
                    dx = None
                    for cand in range(x0 + 1, x1 + 1):
                        if plan.get(cand, c) == "free" and plan.get(cand, c - 1) in ("free", "res") and plan.get(cand, c + 1) in ("free", "res"):
                            dx = cand
                            break
                    for x in range(x0, x1 + 1):
                        if plan.get(x, c) == "used":
                            continue
                        for yy in range(y + 1, y + 4):
                            bp.set(x, yy, c, p["wall"] if self.tier >= 2 else (p.get("wall2") or p["wall"]))
                        plan.mark(x, c, "wall")
                    if dx is not None:
                        bp.clear(dx, y + 1, c)
                        bp.clear(dx, y + 2, c)
                        if self.tier >= 1 and rooms[cuts.index(c) + 1] in ("bedroom", "bath", "vault", "office", "inn"):
                            self._door(dx, y + 1, c, S_)
                        plan.mark(dx, c, "res")
                        plan.mark(dx, c - 1, "res") if plan.free(dx, c - 1) else None
                        plan.mark(dx, c + 1, "res") if plan.free(dx, c + 1) else None
        for (name, rx0, rz0, rx1, rz1) in rects:
            privacy = {"bedroom": "private", "bath": "private", "inn": "private", "cottage": "home", "living": "home",
                       "kitchen": "home", "dining": "home", "vault": "staff", "storage": "staff", "office": "staff",
                       "archive": "staff", "armory": "staff", "barracks": "staff", "surgery": "staff"}.get(name, "public")
            if not self.prog.get("public") and privacy == "public":
                privacy = "home"
            bp.room(name, rx0, rz0, rx1, rz1, y + 1, privacy, floor=k)
        return rects

    # ------------------------------------------------------------------
    def _wall_cells(self, plan, x0, z0, x1, z1):
        """Free cells adjacent to a wall inside the rect, with the wall direction."""
        out = []
        for x in range(x0, x1 + 1):
            for z in range(z0, z1 + 1):
                if not plan.free(x, z):
                    continue
                for f, (dx, dz) in enumerate(B.DIRS):
                    if plan.get(x + dx, z + dz) == "wall":
                        out.append((x, z, f))
        self.rng.shuffle(out)
        return out

    def _put(self, plan, x, z, y, block, meta=0):
        self.bp.set(x, y, z, block, meta)
        plan.mark(x, z, "used")

    def _stand_for(self, plan, x, z, prefer=None):
        """A free (or reserved) floor cell orthogonally adjacent to (x,z)."""
        dirs = list(range(4))
        if prefer is not None:
            dirs.remove(prefer)
            dirs.insert(0, prefer)
        for f in dirs:
            dx, dz = B.DIRS[f]
            if plan.get(x + dx, z + dz) in ("free", "res"):
                return (x + dx, z + dz, f)
        return None

    def _place_bed(self, plan, x0, z0, x1, z1, y, room, owner_slot):
        bed = self.p["bed"]
        for (x, z, f) in self._wall_cells(plan, x0, z0, x1, z1):
            # head at (x,z) against wall in direction f; foot extends opposite
            fx, fz = x - B.DIRS[f][0], z - B.DIRS[f][1]
            if not (x0 <= fx <= x1 and z0 <= fz <= z1) or not plan.free(fx, fz):
                continue
            st = self._stand_for(plan, fx, fz, None)
            if st is None:
                # side access
                for g in ((f + 1) & 3, (f + 3) & 3):
                    sx, sz = fx + B.DIRS[g][0], fz + B.DIRS[g][1]
                    if plan.get(sx, sz) in ("free", "res"):
                        st = (sx, sz, g)
                        break
            if st is None:
                continue
            self._put(plan, x, z, y + 1, bed, f | 4)
            self._put(plan, fx, fz, y + 1, bed, f)
            plan.mark(st[0], st[1], "res")
            self.bp.anchor("bed", x, y + 1, z, face=f, foot=(fx, y + 1, fz), stand=(st[0], y + 1, st[1]), room=room,
                           slot=owner_slot)
            return True
        return False

    def _place_item(self, plan, x0, z0, x1, z1, y, block, kind=None, face_in=True, need_stand=True, **data):
        for (x, z, f) in self._wall_cells(plan, x0, z0, x1, z1):
            face = (f + 2) & 3 if face_in else f
            st = self._stand_for(plan, x, z, face) if need_stand else None
            if need_stand and st is None:
                continue
            self._put(plan, x, z, y + 1, block, face)
            if st:
                plan.mark(st[0], st[1], "res")
            if kind:
                a = self.bp.anchor(kind, x, y + 1, z, face=face, block=block, **data)
                if st:
                    a["stand"] = (st[0], y + 1, st[1])
            return (x, z, face)
        return None

    def _place_center(self, plan, x0, z0, x1, z1, y, block, kind=None, chairs=None):
        cx = (x0 + x1) // 2
        cz = (z0 + z1) // 2
        for (x, z) in ((cx, cz), (cx + 1, cz), (cx, cz + 1), (cx - 1, cz), (cx, cz - 1)):
            if plan.free(x, z):
                self._put(plan, x, z, y + 1, block)
                if kind:
                    self.bp.anchor(kind, x, y + 1, z, block=block)
                if chairs:
                    n = 0
                    for f, (dx, dz) in enumerate(B.DIRS):
                        if n >= chairs:
                            break
                        sx, sz = x + dx, z + dz
                        if plan.free(sx, sz):
                            face = (f + 2) & 3  # facing the table
                            self._put(plan, sx, sz, y + 1, self.p["chair"], face)
                            self.bp.anchor("seat", sx, y + 1, sz, face=face, block=self.p["chair"], table=(x, y + 1, z))
                            n += 1
                return (x, z)
        return None

    def _place_station(self, st_name, x0, z0, x1, z1, y, plan, stations):
        sid = B.STATIONS.get(st_name)
        if sid is None:
            stations.remove(st_name)
            return False
        r = self._place_item(plan, x0, z0, x1, z1, y, sid, kind="station", station=st_name)
        if r:
            x, z, face = r
            self.bp.tile(x, y + 1, z, {"type": "station", "station": st_name, "tier": 1, "owner": None, "inv": []})
            if st_name in stations:
                stations.remove(st_name)
            return True
        return False

    def _furnish(self, name, x0, z0, x1, z1, y, k, plan, stations):
        p = self.p
        bp = self.bp
        rng = self.rng
        room = name
        if p.get("carpet") and name in ("living", "bedroom", "office", "dining", "hall", "inn") and (x1 - x0) >= 2 and (z1 - z0) >= 2:
            cx = (x0 + x1) // 2
            cz = (z0 + z1) // 2
            for x in range(cx - 1, cx + 2):
                for z in range(cz - 1, cz + 1):
                    if plan.free(x, z):
                        bp.set(x, y + 1, z, p["carpet"])
        if name in ("bedroom", "cottage", "inn", "barracks"):
            nb = 2 if name in ("barracks",) else 1
            if name == "bedroom" and self.spec.get("residents", 2) >= 3 and (x1 - x0) * (z1 - z0) >= 16:
                nb = 2
            for i in range(nb):
                self._place_bed(plan, x0, z0, x1, z1, y, room, owner_slot=i)
            self._place_item(plan, x0, z0, x1, z1, y, p["wardrobe"], kind="wardrobe")
            self._place_item(plan, x0, z0, x1, z1, y, p["storage"], kind="storage", need_stand=True)
            if p.get("art") and rng.random() < 0.6:
                self._place_item(plan, x0, z0, x1, z1, y, p["plant"], kind="decor", need_stand=False)
        if name == "cottage":
            self._place_item(plan, x0, z0, x1, z1, y, p["stove"], kind="stove")
            self._place_center(plan, x0, z0, x1, z1, y, p["table"], kind="table", chairs=2)
            self._place_item(plan, x0, z0, x1, z1, y, p["toilet"], kind="toilet") if self.tier >= 2 else None
        if name in ("living", "dining", "hall"):
            self._place_center(plan, x0, z0, x1, z1, y, p["table"], kind="table", chairs=4 if name != "living" else 3)
            if p.get("sofa"):
                self._place_item(plan, x0, z0, x1, z1, y, p["sofa"], kind="seat", need_stand=False)
            if p["stove"] == b("fireplace"):
                self._place_item(plan, x0, z0, x1, z1, y, b("fireplace"), kind="hearth", need_stand=False)
            for dec in p.get("decor", [])[:3]:
                self._place_item(plan, x0, z0, x1, z1, y, dec, kind="decor" if dec != b("bookshelf") else "bookshelf",
                                 need_stand=dec == b("bookshelf"))
        if name == "kitchen" or name == "dining":
            self._place_item(plan, x0, z0, x1, z1, y, p["stove"] if p["stove"] != b("fireplace") else b("stove"), kind="stove")
            self._place_item(plan, x0, z0, x1, z1, y, p["counter"], kind="counter_k")
            self._place_item(plan, x0, z0, x1, z1, y, b("barrel") if self.tier < 3 else p["storage"], kind="pantry")
            if p.get("sink"):
                self._place_item(plan, x0, z0, x1, z1, y, p["sink"], kind="sink")
        if name == "bath":
            self._place_item(plan, x0, z0, x1, z1, y, p["toilet"], kind="toilet")
            self._place_item(plan, x0, z0, x1, z1, y, p["bath"], kind="bath")
            if p.get("sink"):
                self._place_item(plan, x0, z0, x1, z1, y, p["sink"], kind="sink")
        if name in ("shop", "workshop", "banking", "trading", "guild", "taproom", "ward", "library", "classroom", "nave",
                    "guardroom", "hall", "stage_hall", "office", "barn"):
            self._public_room(name, x0, z0, x1, z1, y, plan, stations)
        if name in ("storage", "warehouse", "vault", "armory", "archive"):
            n = 4 if name in ("warehouse",) else 2
            blk = b("iron_block") if name == "vault" else None
            for i in range(n):
                self._place_item(plan, x0, z0, x1, z1, y, p["storage"] if name != "armory" else b("chest"),
                                 kind="storage" if name != "vault" else "vault", need_stand=True)
            if name == "armory":
                self._place_item(plan, x0, z0, x1, z1, y, B.STATIONS["armor_stand"], kind="decor", need_stand=False)
            if name == "archive":
                self._place_item(plan, x0, z0, x1, z1, y, b("bookshelf"), kind="bookshelf")
        if name == "surgery":
            self._place_item(plan, x0, z0, x1, z1, y, b("sink"), kind="sink")
            self._place_item(plan, x0, z0, x1, z1, y, b("chest"), kind="storage")
            self._place_bed(plan, x0, z0, x1, z1, y, room, owner_slot=9)

    def _public_room(self, name, x0, z0, x1, z1, y, plan, stations):
        p = self.p
        bp = self.bp
        rng = self.rng
        if name in ("shop", "banking", "trading"):
            # counter row parallel to the front wall, vendor behind it, customers in front
            cz = min(z1 - 1, z0 + max(2, (z1 - z0) // 2))
            counter = b("shop_counter")
            xs = [x for x in range(x0 + 1, x1) if plan.free(x, cz)]
            if len(xs) >= 3:
                gap = xs[-1]
                for x in xs[:-1]:
                    self._put(plan, x, cz, y + 1, counter, S_)
                # the gap at the end lets the vendor through; a hinged gate would be nicer
                mid = xs[len(xs) // 2 - 1] if len(xs) > 2 else xs[0]
                bp.anchor("counter", mid, y + 1, cz, face=N_, stand=(mid, y + 1, cz + 1), customer=(mid, y + 1, cz - 1))
                if plan.free(mid, cz + 1):
                    plan.mark(mid, cz + 1, "res")
                if plan.free(mid, cz - 1):
                    plan.mark(mid, cz - 1, "res")
                # register on the counter row
                reg_x = xs[0]
                bp.set(reg_x, y + 1, cz, b("cash_register"), S_)
                # stations behind the counter
                for st in list(stations):
                    if not self._place_station(st, x0, cz + 1, x1, z1, y, plan, stations):
                        break
                # display storage in the customer area
                for i in range(2):
                    self._place_item(plan, x0, z0, x1, cz - 1, y, b("barrel") if i else (b("bookshelf") if self.tier >= 2 else b("crate")),
                                     kind="display", need_stand=True)
            else:
                for st in list(stations):
                    self._place_station(st, x0, z0, x1, z1, y, plan, stations)
        elif name == "workshop":
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
            self._place_item(plan, x0, z0, x1, z1, y, p["storage"], kind="storage")
            self._place_center(plan, x0, z0, x1, z1, y, b("table"), kind="workbench")
        elif name == "taproom":
            # bar along the back wall
            st = "tavern_bar"
            if st in stations:
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
            else:
                self._place_item(plan, x0, z0, x1, z1, y, B.STATIONS["tavern_bar"], kind="station", station="tavern_bar")
            for i in range(2):
                self._place_item(plan, x0, z0, x1, z1, y, b("keg"), kind="keg", need_stand=False)
            if "music_stand" in stations:
                self._place_station("music_stand", x0, z0, x1, z1, y, plan, stations)
            # tables
            cols = list(range(x0 + 1, x1, 3))
            for x in cols:
                for z in range(z0 + 1, z1, 3):
                    if plan.free(x, z):
                        self._put(plan, x, z, y + 1, p["table"])
                        bp.anchor("table", x, y + 1, z)
                        for f, (dx, dz) in enumerate(B.DIRS[:2]):
                            sx, sz = x + dx, z + dz
                            if plan.free(sx, sz):
                                face = (f + 2) & 3
                                chair = b("stool") if self.tier < 2 else p["chair"]
                                self._put(plan, sx, sz, y + 1, chair, face)
                                bp.anchor("seat", sx, y + 1, sz, face=face, block=chair, table=(x, y + 1, z))
            self._place_item(plan, x0, z0, x1, z1, y, b("fireplace"), kind="hearth", need_stand=False)
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
        elif name == "nave":
            # pews in rows facing the altar at the back
            if "holy_altar" in stations:
                ax = (x0 + x1) // 2
                az = z1 - 1
                sid = B.STATIONS["holy_altar"]
                self._put(plan, ax, az, y + 1, sid, N_)
                bp.tile(ax, y + 1, az, {"type": "station", "station": "holy_altar", "tier": 1, "owner": None, "inv": []})
                bp.anchor("station", ax, y + 1, az, face=N_, station="holy_altar", stand=(ax, y + 1, az + 1) if plan.free(ax, az + 1) else (ax, y + 1, az - 1))
                stations.remove("holy_altar")
                plan.mark(ax, az - 1, "res")
                for dx in (-2, 2):
                    if plan.free(ax + dx, az):
                        self._put(plan, ax + dx, az, y + 1, b("candle") if self.tier < 2 else b("lantern"))
            for z in range(z0 + 2, z1 - 2, 2):
                for x in range(x0 + 1, x1):
                    if x == (x0 + x1) // 2:
                        continue  # aisle
                    if plan.free(x, z):
                        self._put(plan, x, z, y + 1, b("pew"), S_)
                        bp.anchor("seat", x, y + 1, z, face=S_, block=b("pew"), worship=True)
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
        elif name == "library":
            for i in range(6):
                self._place_item(plan, x0, z0, x1, z1, y, b("bookshelf"), kind="bookshelf")
            self._place_center(plan, x0, z0, x1, z1, y, b("table"), kind="table", chairs=3)
            self._place_item(plan, x0, z0, x1, z1, y, b("lectern"), kind="lectern")
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
        elif name == "classroom":
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
            for z in range(z0 + 2, z1, 2):
                for x in range(x0 + 1, x1, 2):
                    if plan.free(x, z):
                        self._put(plan, x, z, y + 1, b("desk"), S_)
                        if plan.free(x, z - 1):
                            self._put(plan, x, z - 1, y + 1, b("stool"), S_)
                            bp.anchor("seat", x, y + 1, z - 1, face=S_, block=b("stool"), student=True)
        elif name == "ward":
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
            for i in range(3):
                bed = B.BED["white"]
                old = self.p["bed"]
                self.p["bed"] = bed
                self._place_bed(plan, x0, z0, x1, z1, y, "ward", owner_slot=20 + i)
                self.p["bed"] = old
        elif name in ("guild", "guardroom", "hall", "office"):
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
            self._place_center(plan, x0, z0, x1, z1, y, p["table"], kind="table", chairs=4 if name != "office" else 1)
            self._place_item(plan, x0, z0, x1, z1, y, p["storage"], kind="storage")
            if name == "guardroom":
                self._place_item(plan, x0, z0, x1, z1, y, b("target_dummy"), kind="training")
            if name in ("hall", "guild"):
                self._place_item(plan, x0, z0, x1, z1, y, b("banner"), kind="decor", need_stand=False)
            if name == "office":
                self._place_item(plan, x0, z0, x1, z1, y, b("desk"), kind="desk")
                if self.cult == "meridian":
                    self._place_item(plan, x0, z0, x1, z1, y, b("terminal"), kind="terminal")
        elif name == "stage_hall":
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
            for z in range(z0 + 1, z1 - 2, 2):
                for x in range(x0 + 1, x1):
                    if plan.free(x, z) and x != (x0 + x1) // 2:
                        self._put(plan, x, z, y + 1, b("bench"), S_)
                        bp.anchor("seat", x, y + 1, z, face=S_, block=b("bench"), audience=True)
        elif name == "barn":
            for i in range(4):
                self._place_item(plan, x0, z0, x1, z1, y, b("hay_bale"), need_stand=False)
            self._place_item(plan, x0, z0, x1, z1, y, b("trough"), kind="trough")
            self._place_item(plan, x0, z0, x1, z1, y, p["storage"], kind="storage")
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)

    def _lights(self, rects, y, storey_h):
        p = self.p
        bp = self.bp
        light = p["light_in"]
        for (name, x0, z0, x1, z1) in rects:
            cx = (x0 + x1) // 2
            cz = (z0 + z1) // 2
            ceil_y = y + storey_h
            if light == b("lamp_block"):
                if bp.get(cx, ceil_y, cz) not in (None, 0) or True:
                    bp.set(cx, ceil_y, cz, light)
            else:
                # hanging lantern / candle on the highest free air block of the room
                if bp.get(cx, y + 3, cz) in (None, 0):
                    bp.set(cx, y + 3, cz, b("lantern") if light in (b("lantern"), b("lamp_block")) else light,
                           0)

    def _exterior_details(self, top):
        p = self.p
        bp = self.bp
        w, d = self.w, self.d
        y = self.base + 1
        # lights beside the door
        lo = p["light_out"]
        if lo in (b("torch"), b("lantern")):
            for dx in (-1, 1):
                x = self.door_x + dx
                if 0 < x < w - 1 and bp.get(x, y + 1, 0) not in (None, 0) and B.SHAPE[bp.get(x, y + 1, 0)] == "cube":
                    bp.set(x, y + 1, -1, lo, S_)
        # shop sign and awning
        if self.kind in ("shop", "workshop", "tavern", "bank", "exchange", "clinic", "library", "guildhall", "townhall",
                         "school", "temple", "guardhouse", "music_hall"):
            sx = self.door_x + (1 if self.door_x + 1 < w - 1 else -1)
            bp.set(sx, y + 2, -1, b("sign"), N_)
            text = self.spec.get("name") or self.spec.get("store") or self.kind.capitalize()
            bp.tile(sx, y + 2, -1, {"type": "sign", "text": text})
            bp.anchor("sign", sx, y + 2, -1, text=text)
            if self.kind in ("shop", "workshop", "tavern") and self.cult not in ("meridian",) and y + 3 < top:
                for x in range(max(0, self.door_x - 2), min(w, self.door_x + 3)):
                    if bp.get(x, y + 3, -1) is None:
                        bp.set(x, y + 3, -1, p["awning"])
        # chimney
        if p.get("chimney") and self.p["stove"] in (b("fireplace"), b("stove")) and w >= 6 and not self.prog.get("tall"):
            cx, cz = w - 2, 1
            ch = b("bricks") if self.tier >= 2 else b("cobblestone")
            for yy in range(top + 1, top + 4 + (self.d // 2)):
                bp.set(cx, yy, cz, ch)
            bp.set(cx, top + 4 + (self.d // 2), cz, b("chimney_top"))
        # flower boxes for richer homes
        if self.tier >= 2 and self.kind == "house":
            for x in range(1, w - 1, 3):
                if abs(x - self.door_x) > 1 and bp.get(x, y + 1, 0) == p["window"]:
                    bp.set(x, y, -1, b("potted_plant"))

    def _ruin(self):
        bp = self.bp
        rng = self.rng
        keys = list(bp.blocks.keys())
        for key in keys:
            bid_, meta, ph = bp.blocks[key]
            if bid_ == 0:
                continue
            x, y, z = key
            r = rng.random()
            height_factor = y / max(1, self.top)
            if r < 0.18 + height_factor * 0.5:
                bp.blocks[key] = (0, 0, ph)
            elif B.BLOCKS[bid_]["name"] in ("stone_bricks", "cobblestone") and r < 0.6:
                bp.blocks[key] = (b("mossy_stone_bricks") if bid_ == b("stone_bricks") else b("mossy_cobblestone"), 0, ph)
            elif B.FURNITURE[bid_] is not None or B.IS_STATION[bid_] or B.IS_DOOR[bid_]:
                bp.blocks[key] = (0, 0, ph) if r < 0.8 else (b("crate"), 0, ph)
        bp.tiles = {}
        bp.anchors = [a for a in bp.anchors if a["kind"] in ("door",)]
        bp._ordered = None


def build_house(spec):
    """Entry point used by the city engine and chunk generator."""
    eng = HouseEngine(spec)
    return eng.build()


def ascii_plan(bp, y):
    """Debug helper: top-down character map of one layer."""
    xs = [k[0] for k in bp.blocks]
    zs = [k[2] for k in bp.blocks]
    out = []
    for z in range(min(zs), max(zs) + 1):
        row = ""
        for x in range(min(xs), max(xs) + 1):
            v = bp.blocks.get((x, y, z))
            if not v:
                row += " "
            elif v[0] == 0:
                row += "."
            else:
                nm = B.BLOCKS[v[0]]["name"]
                sh = B.SHAPE[v[0]]
                ch = {"door": "D", "stairs": "/", "bed": "B", "station": "S", "chest": "c", "table": "T", "chair": "h",
                      "stool": "h", "fence": "+", "pane": "+", "torch": "*", "lantern": "*"}.get(sh)
                if ch is None:
                    if B.FURNITURE[v[0]]:
                        ch = "f"
                    elif "glass" in nm or "window" in nm:
                        ch = "o"
                    else:
                        ch = "#"
                row += ch
        out.append(row)
    return "\n".join(out)
