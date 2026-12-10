"""HOUSE engine: assembles houses, shops and civic buildings from prefab parts.

Conventions (local blueprint space):
  * the front wall is z = 0 and the main door faces north (-z)
  * a storey is 4 blocks: floor slab at y = f, three air blocks f+1..f+3
    (standard ceiling height of 3 blocks), the next slab at f+4
  * local y = 0 maps onto the plot's ground block, so the floor surface is
    level with the street outside the door
  * oriented decorations (torches, signs, banners, paintings, ladders) store
    the direction they face, i.e. away from the wall that supports them
  * furniture and stations store the direction their front faces; the
    'stand' cell of an anchor is where an NPC stands to use it

Every placement inside a floor plan is checked with a flood fill so that no
piece of furniture can ever cut a room (or a stand point) off from the door
or the stairs.  The engine accepts 'overrides' so NPC architects can mutate a
design (materials, roof, windows, size) and have the result judged by the
aesthetics network.
"""
import random
from collections import deque

from ..world import blocks as B
from .blueprint import Blueprint, PH_FOUND, PH_FLOOR, PH_WALL, PH_ROOF, PH_OPEN, PH_INTERIOR, PH_FURNISH
from .palettes import palette
from .interiors import Interiors
from .ruins import collapse

b = B.bid
N_, E_, S_, W_ = 0, 1, 2, 3
DOOR_UPPER = 16
STOREY = 4
NEIGH = ((0, -1), (1, 0), (0, 1), (-1, 0))

# --------------------------------------------------------------------------
# Building programs: which rooms a kind of building contains.
PROGRAMS = {
    "house": {"ground": ["living", "kitchen"], "upper": ["bedroom", "bedroom", "bath"], "public": False},
    "farmhouse": {"ground": ["kitchen", "living"], "upper": ["bedroom", "bedroom"], "public": False},
    "shop": {"ground": ["shop", "storage"], "upper": ["bedroom", "living", "bath"], "public": True},
    "workshop": {"ground": ["workshop", "storage"], "upper": ["bedroom", "living"], "public": True},
    "tavern": {"ground": ["taproom", "kitchen"], "upper": ["inn", "inn", "bedroom"], "public": True},
    "temple": {"ground": ["nave"], "upper": [], "public": True, "tall": True},
    "townhall": {"ground": ["hall", "office"], "upper": ["office", "archive"], "public": True},
    "library": {"ground": ["library"], "upper": ["library", "office"], "public": True},
    "school": {"ground": ["classroom"], "upper": ["classroom"], "public": True},
    "clinic": {"ground": ["ward", "surgery"], "upper": ["bedroom", "storage"], "public": True},
    "bank": {"ground": ["banking", "vault"], "upper": ["office", "office"], "public": True},
    "exchange": {"ground": ["trading"], "upper": ["office"], "public": True},
    "guardhouse": {"ground": ["guardroom", "armory"], "upper": ["barracks"], "public": True},
    "guildhall": {"ground": ["guild", "storage"], "upper": ["office", "bedroom"], "public": True},
    "manor": {"ground": ["hall", "dining", "kitchen"], "upper": ["bedroom", "bedroom", "bath", "office"], "public": False},
    "warehouse": {"ground": ["warehouse"], "upper": [], "public": False},
    "music_hall": {"ground": ["stage_hall"], "upper": [], "public": True, "tall": True},
    "barn": {"ground": ["barn"], "upper": [], "public": False, "tall": True},
    "shack": {"ground": ["cottage"], "upper": [], "public": False},
    # generation 2
    "cafe": {"ground": ["cafe"], "upper": ["bedroom", "living", "bath"], "public": True},
    "noodle": {"ground": ["noodle"], "upper": ["bedroom", "living"], "public": True},
    "arcade": {"ground": ["arcade"], "upper": ["office", "storage"], "public": True},
    "konbini": {"ground": ["konbini", "storage"], "upper": ["bedroom", "living"], "public": True},
    "museum": {"ground": ["gallery"], "upper": ["gallery", "archive"], "public": True},
    "lodge": {"ground": ["lodge_hall", "storage"], "upper": ["bunks", "bunks"], "public": True},
}

PUBLIC_ROOMS = {"shop", "workshop", "banking", "trading", "guild", "taproom", "ward", "library", "classroom", "nave",
                "guardroom", "hall", "stage_hall", "office", "barn",
                "cafe", "noodle", "arcade", "konbini", "gallery", "lodge_hall"}
BIG_ROOMS = {"shop", "taproom", "nave", "hall", "library", "ward", "banking", "trading", "guild", "classroom",
             "workshop", "living", "stage_hall", "warehouse",
             "cafe", "noodle", "arcade", "konbini", "gallery", "lodge_hall"}
BED_ROOMS = ("bedroom", "cottage", "inn", "barracks", "bunks")
PRIVACY = {"bedroom": "private", "bath": "private", "inn": "private", "cottage": "home", "living": "home",
           "kitchen": "home", "dining": "home", "vault": "staff", "storage": "staff", "office": "staff",
           "archive": "staff", "armory": "staff", "barracks": "staff", "surgery": "staff", "bunks": "staff"}
LOG_IDS = set(B.LOG.values())
WARM_CULTURES = ("hearth", "frost", "stone", "aurelian", "verdant", "sun", "iron")


def _choose_window_cols(length, style, rng):
    """Positions (along a wall of the given length, corners excluded) for windows."""
    cols = []
    if length < 3:
        return cols
    if style == "band":
        return list(range(1, length - 1))
    if style == "pairs":
        i = 1
        while i < length - 1:
            cols.append(i)
            if i + 1 < length - 1:
                cols.append(i + 1)
            i += 5
        return cols
    step = 3 if style == "tall" else 4
    i = 2
    while i < length - 1:
        cols.append(i)
        i += step
    return cols


class Plan:
    """2D occupancy of one storey: 'free' floor, 'res'erved walkway, 'used' by furniture/stairs, or 'wall'."""

    def __init__(self, w, d):
        self.w = w
        self.d = d
        self.cells = {}
        self.entries = []

    def mark(self, x, z, v):
        self.cells[(x, z)] = v

    def get(self, x, z):
        return self.cells.get((x, z), "wall")

    def free(self, x, z):
        return self.cells.get((x, z)) == "free"

    def walk(self, x, z):
        return self.cells.get((x, z)) in ("free", "res")

    def reach(self, blocked=()):
        seen = set()
        dq = deque()
        for e in self.entries:
            if e not in blocked and e not in seen and self.walk(e[0], e[1]):
                seen.add(e)
                dq.append(e)
        cells = self.cells
        while dq:
            x, z = dq.popleft()
            for dx, dz in NEIGH:
                n = (x + dx, z + dz)
                if n in seen or n in blocked:
                    continue
                if cells.get(n) in ("free", "res"):
                    seen.add(n)
                    dq.append(n)
        return seen


class Furnisher:
    """Furniture placement helpers shared by the house engine and the megastructure builders.

    Subclasses provide self.bp (Blueprint), self.p (palette), self.rng and self.beds_placed.
    """
    def _wall_cells(self, plan, x0, z0, x1, z1):
        """Free cells inside the rect that touch a wall, with the direction of that wall."""
        out = []
        for x in range(x0, x1 + 1):
            for z in range(z0, z1 + 1):
                if not plan.free(x, z):
                    continue
                for f, (dx, dz) in enumerate(NEIGH):
                    if plan.get(x + dx, z + dz) == "wall":
                        out.append((x, z, f))
        self.rng.shuffle(out)
        return out

    def _put(self, plan, x, z, y, block, meta=0):
        self.bp.set(x, y, z, block, meta)
        plan.mark(x, z, "used")

    def _fits(self, plan, before, cells, stand=None):
        """Would blocking `cells` keep every reachable walkable cell reachable (and the stand reachable)?"""
        blocked = set(cells)
        after = plan.reach(blocked)
        if len(after) != len(before - blocked):
            return False
        if stand is not None and (stand[0], stand[1]) not in after:
            return False
        return True

    def _stand_for(self, plan, x, z, prefer=None, reach=None, exclude=()):
        dirs = [0, 1, 2, 3]
        if prefer is not None:
            dirs.remove(prefer)
            dirs.insert(0, prefer)
        for f in dirs:
            dx, dz = NEIGH[f]
            c = (x + dx, z + dz)
            if c in exclude:
                continue
            if plan.walk(c[0], c[1]) and (reach is None or c in reach):
                return (c[0], c[1], f)
        return None

    def _place_bed(self, plan, x0, z0, x1, z1, y, room, owner_slot, bed=None):
        bed = bed or self.p["bed"]
        before = plan.reach()
        for (x, z, f) in self._wall_cells(plan, x0, z0, x1, z1):
            # head against the wall in direction f, foot one cell into the room
            fx, fz = x - NEIGH[f][0], z - NEIGH[f][1]
            if not (x0 <= fx <= x1 and z0 <= fz <= z1) or not plan.free(fx, fz):
                continue
            st = None
            for g in ((f + 2) & 3, (f + 1) & 3, (f + 3) & 3):
                sx, sz = fx + NEIGH[g][0], fz + NEIGH[g][1]
                if (sx, sz) != (x, z) and plan.walk(sx, sz):
                    st = (sx, sz, g)
                    break
            if st is None:
                continue
            if not self._fits(plan, before, [(x, z), (fx, fz)], st):
                continue
            self._put(plan, x, z, y + 1, bed, f | 4)
            self._put(plan, fx, fz, y + 1, bed, f)
            plan.mark(st[0], st[1], "res")
            self.bp.anchor("bed", x, y + 1, z, face=f, foot=(fx, y + 1, fz), stand=(st[0], y + 1, st[1]), room=room,
                           slot=owner_slot)
            if owner_slot < 10:
                self.beds_placed += 1
            return True
        return False

    def _place_item(self, plan, x0, z0, x1, z1, y, block, kind=None, face_in=True, need_stand=True, **data):
        before = plan.reach()
        for (x, z, f) in self._wall_cells(plan, x0, z0, x1, z1):
            face = (f + 2) & 3 if face_in else f
            st = None
            if need_stand:
                st = self._stand_for(plan, x, z, face, reach=before, exclude=((x, z),))
                if st is None:
                    continue
            if not self._fits(plan, before, [(x, z)], st):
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
        before = plan.reach()
        for (x, z) in ((cx, cz), (cx + 1, cz), (cx, cz + 1), (cx - 1, cz), (cx, cz - 1)):
            if not plan.free(x, z) or not (x0 <= x <= x1 and z0 <= z <= z1):
                continue
            if not self._fits(plan, before, [(x, z)]):
                continue
            self._put(plan, x, z, y + 1, block)
            if kind:
                self.bp.anchor(kind, x, y + 1, z, block=block)
            if chairs:
                n = 0
                for f, (dx, dz) in enumerate(NEIGH):
                    if n >= chairs:
                        break
                    sx, sz = x + dx, z + dz
                    if not plan.free(sx, sz) or not (x0 <= sx <= x1 and z0 <= sz <= z1):
                        continue
                    now = plan.reach()
                    if not self._fits(plan, now, [(sx, sz)]):
                        continue
                    # a chair must keep one walkable neighbour to be sat on
                    if self._stand_for(plan, sx, sz, None, reach=now, exclude=((sx, sz),)) is None:
                        continue
                    face = (f + 2) & 3
                    self._put(plan, sx, sz, y + 1, self.p["chair"], face)
                    self.bp.anchor("seat", sx, y + 1, sz, face=face, block=self.p["chair"], table=(x, y + 1, z))
                    n += 1
            return (x, z)
        return None

    def _place_station(self, st_name, x0, z0, x1, z1, y, plan, stations, anywhere=False):
        sid = B.STATIONS.get(st_name)
        if sid is None:
            if st_name in stations:
                stations.remove(st_name)
            return False
        if not anywhere:
            r = self._place_item(plan, x0, z0, x1, z1, y, sid, kind="station", station=st_name)
        else:
            r = None
            before = plan.reach()
            cells = [(x, z) for x in range(x0, x1 + 1) for z in range(z0, z1 + 1) if plan.free(x, z)]
            self.rng.shuffle(cells)
            for (x, z) in cells:
                st = self._stand_for(plan, x, z, None, reach=before, exclude=((x, z),))
                if st is None or not self._fits(plan, before, [(x, z)], st):
                    continue
                face = st[2]
                self._put(plan, x, z, y + 1, sid, face)
                plan.mark(st[0], st[1], "res")
                self.bp.anchor("station", x, y + 1, z, face=face, block=sid, station=st_name, stand=(st[0], y + 1, st[1]))
                r = (x, z, face)
                break
        if r:
            x, z, face = r
            self.bp.tile(x, y + 1, z, {"type": "station", "station": st_name, "tier": 1, "owner": None, "inv": []})
            if st_name in stations:
                stations.remove(st_name)
            return True
        return False



class HouseEngine(Furnisher, Interiors):
    def __init__(self, spec):
        self.spec = spec
        self.rng = random.Random(spec.get("seed", 1))
        self.cult = spec.get("culture", "hearth")
        self.tier = max(0, min(4, int(spec.get("tier", 1))))
        self.p = palette(self.cult, self.tier, spec.get("variant", 0), spec.get("tech", 0.5), spec.get("era"))
        self.kind = spec.get("kind", "house")
        if spec.get("gen", 2) >= 2:
            self._finish(spec.get("tech", 0.5))
        for k, v in (spec.get("overrides") or {}).items():
            self.p[k] = v
        self.w = max(5, int(spec["w"]))
        self.d = max(5, int(spec["d"]))
        self.kind = spec.get("kind", "house")
        if self.kind not in PROGRAMS:
            self.kind = "shop" if spec.get("stations") else "house"
        self.prog = PROGRAMS[self.kind]
        lo, hi = self.p["floors"]
        self.floors = int(spec.get("floors") or self.rng.randint(lo, hi))
        if self.prog.get("tall"):
            self.floors = 1
        if self.w < 7 or self.d < 7:
            self.floors = 1
        self.floors = max(1, min(self.floors, 6))
        self.base = 3 if (self.p.get("stilts") and self.kind in ("house", "shack", "farmhouse")) else 0
        self.bp = Blueprint(self.w, self.d, self.kind)
        self.plans = []
        self.door_x = self.w // 2
        self.stairs = []
        self.stair_cells = set()
        residents = int(spec.get("residents", 2 if self.kind in ("house", "farmhouse", "manor", "shack") else 1))
        self.residents = residents
        self.beds_needed = spec.get("beds")
        if self.beds_needed is None:
            if self.kind in ("tavern",):
                self.beds_needed = 4
            elif residents <= 0:
                self.beds_needed = 0
            else:
                self.beds_needed = max(1, residents - (1 if residents >= 2 else 0))
        self.beds_placed = 0

    def _finish(self, tech):
        """Some places have an interior finish of their own whatever the street looks like: a café is dark wood and brick
        with big steel-framed windows, a beamed plank ceiling and lanterns hanging low; a noodle bar is timber and paper
        lanterns; an explorers' lodge a timber hall; arcades and convenience stores are bright and hard-floored.  Upper
        storeys keep the street's own walls."""
        p = self.p
        kind = self.kind
        cult = self.cult

        def glassy(v):
            return bool(v) and B.BLOCKS[v]["name"].startswith(("glass", "facade", "concrete", "steel"))
        if kind == "cafe":
            warm = {"neo": B.PLANKS["dark"], "meridian": b("bricks"), "iron": b("bricks"), "elder": b("ancient_bricks"),
                    "sun": b("sandstone_bricks"), "aurelian": b("bricks"), "ashen": b("dirty_bricks")}.get(cult)
            if warm and (glassy(p["wall"]) or cult in ("neo", "meridian", "iron")):
                p["wall2"] = p.get("wall2") or p["wall"]
                p["wall"] = warm
            p["floor"] = B.PLANKS["dark"] if self.tier < 3 else b("parquet")
            p["ceil"] = B.PLANKS["dark"]
            p["beam"] = B.LOG["dark"]
            p["window"] = b("steel_window") if tech > 0.45 else b("window_frame")
            p["win_style"] = "band"
            p["light_in"] = b("hanging_lantern")
            p["chair"] = b("chair")
            p["table"] = b("cafe_table")
        elif kind == "noodle":
            p["wall2"] = p.get("wall2") or p["wall"]
            p["wall"] = B.PLANKS["dark"]
            p["floor"] = B.PLANKS["dark"]
            p["ceil"] = B.PLANKS["dark"]
            p["beam"] = B.LOG["dark"]
            p["window"] = b("paper_screen") if (cult == "neo" and self.tier <= 2) else b("steel_window")
            p["light_in"] = b("paper_lantern") if cult == "neo" else b("hanging_lantern")
        elif kind == "lodge":
            if glassy(p["wall"]):
                p["wall2"] = p.get("wall2") or p["wall"]
                p["wall"] = B.PLANKS["dark"]
            p["floor"] = B.PLANKS["oak"]
            p["ceil"] = B.PLANKS["dark"]
            p["beam"] = B.LOG["dark"]
            p["light_in"] = b("hanging_lantern")
        elif kind in ("arcade", "konbini"):
            p["light_in"] = b("led_panel")
            p["floor"] = b("checker_tiles") if kind == "arcade" else b("terrazzo")
        elif kind == "museum":
            p["floor"] = b("marble_tiles") if self.tier >= 2 else p["floor"]
            if B.SHAPE[p["light_in"]] != "cube":
                p["light_in"] = b("hanging_lantern")

    # ------------------------------------------------------------------
    def build(self):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        tall = self.prog.get("tall")
        self.storey_h = storey_h = STOREY * (2 if tall else 1)
        top = self.base + self.floors * storey_h  # roof base slab
        self.top = top
        bp.phase = PH_FOUND
        bp.air(0, self.base + 1, 0, w - 1, top + 12, d - 1)
        if self.base > 0:
            for x in sorted(set(list(range(0, w, 3)) + [w - 1])):
                for z in sorted(set(list(range(0, d, 3)) + [d - 1])):
                    bp.fill(x, -2, z, x, self.base - 1, z, p["found"], 0)
        else:
            bp.fill(0, -1, 0, w - 1, -1, d - 1, p["found"])
        # floor slabs
        bp.phase = PH_FLOOR
        for k in range(self.floors + 1):
            y = self.base + k * storey_h
            if k == 0:
                bp.fill(0, y, 0, w - 1, y, d - 1, p["found"] if self.base == 0 else p["floor"])
                bp.fill(1, y, 1, w - 2, y, d - 2, p["floor"])
            else:
                bp.fill(0, y, 0, w - 1, y, d - 1, p["ceil"])
                if k < self.floors:
                    bp.fill(1, y, 1, w - 2, y, d - 2, p["floor"])
        # exterior walls
        bp.phase = PH_WALL
        for k in range(self.floors):
            y0 = self.base + k * storey_h
            wall = p["wall"] if (k == 0 or not p.get("wall2")) else p["wall2"]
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
        if p.get("corner"):
            for (x, z) in ((0, 0), (w - 1, 0), (0, d - 1), (w - 1, d - 1)):
                bp.fill(x, self.base + 1, z, x, top, z, p["corner"], 0)
        self._beams(storey_h)
        bp.phase = PH_OPEN
        self._windows(storey_h)
        self._door(self.door_x, self.base + 1, 0, N_, main=True)
        if self.base > 0:
            self._entry_stairs()
        bp.phase = PH_ROOF
        self._roof(top)
        bp.phase = PH_INTERIOR
        self._interior(storey_h)
        bp.phase = PH_FURNISH
        self._exterior_details(top)
        if self.spec.get("ruined"):
            self._ruin()
        bp.meta.update({"floors": self.floors, "top": top, "door": (self.door_x, self.base + 1, 0), "kind": self.kind,
                        "tier": self.tier, "culture": self.cult, "base": self.base, "beds": self.beds_placed,
                        "storey_h": storey_h, "name": self.spec.get("name")})
        if self.spec.get("gen", 2) >= 2:
            bp.meta["order"] = "storey"          # how NPC builders raise it (blueprint.ordered)
            bp._ordered = None
        return bp

    # ------------------------------------------------------------------
    def _windows(self, storey_h):
        p = self.p
        w, d = self.w, self.d
        win = p["window"]
        style = p["win_style"]
        tall = self.prog.get("tall")
        for k in range(self.floors):
            y0 = self.base + k * storey_h
            if tall:
                ys = [y0 + 2, y0 + 3, y0 + 4, y0 + 5]
            elif style in ("tall", "band"):
                ys = [y0 + 2, y0 + 3]
            else:
                ys = [y0 + 2]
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
            # destitute homes: an unglazed opening with bars or slats
            self.bp.set(x, y, z, b("iron_bars") if self.cult in ("iron", "ashen", "meridian") else B.FENCE["oak"])

    def _door(self, x, y, z, face, main=False):
        bp = self.bp
        door = self.p["door"]
        if main and self.kind in ("shop", "tavern", "bank", "exchange") and self.cult == "meridian":
            door = B.DOOR["glass"]
        bp.set(x, y, z, door, face)
        bp.set(x, y + 1, z, door, face | DOOR_UPPER)
        dx, dz = B.DIRS[face]
        a = bp.anchor("door" if main else "idoor", x, y, z, face=face, outside=(x + dx, y, z + dz),
                      inside=(x - dx, y, z - dz), main=main)
        if main and self.base == 0:
            bp.set(x + dx, y - 1, z + dz, self.p["path"] or b("path"))
            bp.air(x + dx, y, z + dz, x + dx, y + 2, z + dz)
        return a

    def _entry_stairs(self):
        """Stilted houses: a porch in front of the door and a stair down to the ground (ground surface y = 1)."""
        bp = self.bp
        p = self.p
        y = self.base
        x = self.door_x
        bp.fill(x - 1, y, -1, x + 1, y, -1, p["floor"])
        bp.air(x - 1, y + 1, -1, x + 1, y + 3, -1)
        bp.set(x - 1, y + 1, -1, p["rail"])
        bp.set(x + 1, y + 1, -1, p["rail"])
        for i in range(self.base):
            sy = y - i
            sz = -2 - i
            bp.set(x, sy, sz, B.STAIRS["oak"], S_)
            bp.air(x, sy + 1, sz, x, sy + 3, sz)
            for yy in range(-1, sy):
                bp.set(x, yy, sz, B.PLANKS["jungle"] if self.cult == "verdant" else B.PLANKS["oak"])
        # landing at the foot of the stairs
        lz = -2 - self.base
        bp.set(x, 0, lz, self.p["path"] or b("path"))
        bp.air(x, 1, lz, x, 3, lz)
        bp.meta["entry"] = (x, 1, lz)

    # ------------------------------------------------------------------
    def _roof(self, top):
        kind = self.p["roof_kind"]
        if self.prog.get("tall") and kind == "flat" and self.cult not in ("meridian", "sun", "ashen"):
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
        elif kind == "eave":
            self._roof_eave(top)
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
        along_x = w >= d
        span = d if along_x else w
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
        if span >= 7 and p["window"]:
            y = top + 2 * rise
            if along_x:
                bp.set(0, y, d // 2, p["window"])
                bp.set(w - 1, y, d // 2, p["window"])
            else:
                bp.set(w // 2, y, 0, p["window"])
                bp.set(w // 2, y, d - 1, p["window"])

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
            if x1 - x0 <= 1 or z1 - z0 <= 1:
                bp.fill(x0, y, z0, x1, y, z1, rb)
                break
            for x in range(x0, x1 + 1):
                bp.set(x, y, z0, st, S_)
                bp.set(x, y, z1, st, N_)
            for z in range(z0 + 1, z1):
                bp.set(x0, y, z, st, E_)
                bp.set(x1, y, z, st, W_)
            i += 1

    def _roof_eave(self, top):
        """A hip roof whose eaves reach out and turn up at the corners (temples, machiya, the halls of the old age):
        the bottom course overhangs by one more block and each corner lifts a tile; a ridge cap crowns the top."""
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        st = p["roof_st"]
        rb = p["roof"]
        ov = max(1, p["overhang"])
        i = 0
        last = None
        while True:
            x0, z0 = -ov + i, -ov + i
            x1, z1 = w - 1 + ov - i, d - 1 + ov - i
            yy = top + 1 + i
            if x0 > x1 or z0 > z1:
                break
            if x1 - x0 <= 1 or z1 - z0 <= 1:
                bp.fill(x0, yy, z0, x1, yy, z1, rb)
                last = (x0, z0, x1, z1, yy)
                break
            for x in range(x0, x1 + 1):
                bp.set(x, yy, z0, st, S_)
                bp.set(x, yy, z1, st, N_)
            for z in range(z0 + 1, z1):
                bp.set(x0, yy, z, st, E_)
                bp.set(x1, yy, z, st, W_)
            if i == 0:
                # turned-up corners: a full tile at the corner with a step rising outward on top of it
                for (cx, cz, f) in ((x0, z0, S_), (x1, z0, S_), (x0, z1, N_), (x1, z1, N_)):
                    bp.set(cx, yy, cz, rb)
                    bp.set(cx, yy + 1, cz, st, f)
            i += 1
        if last is not None:
            x0, z0, x1, z1, yy = last
            wx, wz = x1 - x0 + 1, z1 - z0 + 1
            long_x = wx >= wz
            if min(wx, wz) == 2:
                # a peaked ridge cap over the last two courses
                for x in range(x0, x1 + 1):
                    for z in range(z0, z1 + 1):
                        f = (S_ if z == z0 else N_) if long_x else (E_ if x == x0 else W_)
                        if bp.get(x, yy + 1, z) in (None, 0):
                            bp.set(x, yy + 1, z, st, f)
            # ridge-end ornaments standing up at both ends of the ridge
            ends = ((x0, z0), (x1, z0)) if long_x else ((x0, z0), (x0, z1))
            for (cx, cz) in ends:
                bp.set(cx, yy + 1, cz, rb)

    def _roof_shed(self, top):
        """Single slope rising toward the front."""
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        n = (d + 1) // 2
        for i in range(n):
            y = top + 1 + i
            z = d - 1 - i * 2
            for x in range(-1, w + 1):
                if 0 <= z < d:
                    bp.set(x, y, z, p["roof_st"], N_)
                if 0 <= z - 1 < d:
                    bp.set(x, y, z - 1, p["roof"])
            for zz in range(max(0, z - 1), d):
                for yy in range(top + 1, y):
                    bp.set(0, yy, zz, p["wall"])
                    bp.set(w - 1, yy, zz, p["wall"])
        for x in range(w):
            for yy in range(top + 1, top + n):
                if bp.get(x, yy, 0) in (None, 0):
                    bp.set(x, yy, 0, p["wall"])

    def _roof_flat(self, top):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        if p.get("parapet"):
            par = p["trim"] or p["wall"]
            for x in range(w):
                bp.set(x, top + 1, 0, par)
                bp.set(x, top + 1, d - 1, par)
            for z in range(d):
                bp.set(0, top + 1, z, par)
                bp.set(w - 1, top + 1, z, par)
        if self.cult == "meridian" and w >= 7 and d >= 7 and self.rng.random() < 0.5:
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
        w, d = self.w, self.d
        ground = list(self.prog["ground"])
        upper = list(self.prog["upper"])
        stations = list(self.spec.get("stations") or [])
        floors_rooms = []
        for k in range(self.floors):
            if k == 0:
                rooms = ground
            else:
                rooms = upper[(k - 1) * 2:(k - 1) * 2 + 3] or ["bedroom"]
            floors_rooms.append(list(rooms))
        if self.floors == 1 and self.residents > 0 and not any(r in BED_ROOMS for r in floors_rooms[0]):
            if self.kind in ("house", "farmhouse"):
                floors_rooms[0] = ["living", "bedroom"] if w * d >= 42 else ["cottage"]
            elif self.kind == "manor":
                floors_rooms[0] = ["hall", "bedroom", "kitchen"]
            elif self.kind in ("shop", "workshop", "guildhall", "clinic"):
                floors_rooms[0] = floors_rooms[0][:1] + ["bedroom"]
            elif self.kind in ("cafe", "noodle", "konbini", "arcade", "lodge", "museum"):
                # a one-storey café is all café: whoever runs it lives elsewhere (nobody walks through a bedroom for coffee)
                self.beds_needed = 0
        if self.kind == "tavern" and self.floors == 1:
            floors_rooms[0] = ["taproom", "inn"]
        if self.floors > 1:
            self._plan_stairs(storey_h)
        layout = []
        for k in range(self.floors):
            y = self.base + k * storey_h
            plan = Plan(w, d)
            for x in range(1, w - 1):
                for z in range(1, d - 1):
                    plan.mark(x, z, "free")
            for s in self.stairs:
                if s["k"] == k:
                    for c in s["cells_lower"]:
                        plan.mark(c[0], c[1], "used")
                    plan.mark(s["approach_lower"][0], s["approach_lower"][1], "res")
                if s["k"] == k - 1:
                    for c in s["cells_upper"]:
                        plan.mark(c[0], c[1], "used")
                    land = None
                    for c in s["approach_upper"]:
                        if plan.get(c[0], c[1]) in ("free", "res"):
                            plan.mark(c[0], c[1], "res")
                            land = land or c
                    plan.entries.append(land or s["approach_upper"][-1])
            if k == 0:
                plan.mark(self.door_x, 1, "res")
                if plan.get(self.door_x, 2) == "free":
                    plan.mark(self.door_x, 2, "res")
                plan.entries.insert(0, (self.door_x, 1))
            rects = self._split_rooms(plan, floors_rooms[k], y, k)
            layout.append((k, y, plan, rects))
            self.plans.append(plan)
        # 1) beds for the household come first, in bedrooms (upper floors first), then in home rooms
        bed_rects = [(k, y, plan, r) for (k, y, plan, rects) in reversed(layout) for r in rects if r[0] in BED_ROOMS]
        for (k, y, plan, (name, x0, z0, x1, z1)) in bed_rects:
            if name == "inn":
                self._place_bed(plan, x0, z0, x1, z1, y, name, owner_slot=10 + k * 3 + x0 % 3)
                continue
            if name == "bunks":
                # the lodge's shared beds for explorers between journeys (nobody's home)
                area = (x1 - x0 + 1) * (z1 - z0 + 1)
                for i in range(1 if area < 14 else (2 if area < 26 else 3)):
                    self._place_bed(plan, x0, z0, x1, z1, y, name, owner_slot=10 + k * 4 + i)
                continue
            area = (x1 - x0 + 1) * (z1 - z0 + 1)
            cap = 1 if area < 14 else (2 if area < 30 else 3)
            if name == "barracks":
                for i in range(cap):
                    self._place_bed(plan, x0, z0, x1, z1, y, name, owner_slot=self.beds_placed)
                continue
            for i in range(cap):
                if self.beds_placed >= self.beds_needed:
                    break
                self._place_bed(plan, x0, z0, x1, z1, y, name, owner_slot=self.beds_placed)
        if self.beds_placed < self.beds_needed:
            for (k, y, plan, rects) in reversed(layout):
                for (name, x0, z0, x1, z1) in rects:
                    if PRIVACY.get(name, "public") == "public" and self.prog.get("public"):
                        continue
                    while self.beds_placed < self.beds_needed:
                        if not self._place_bed(plan, x0, z0, x1, z1, y, name, owner_slot=self.beds_placed):
                            break
        # 2) everything else
        for (k, y, plan, rects) in layout:
            for (name, x0, z0, x1, z1) in rects:
                self._furnish(name, x0, z0, x1, z1, y, k, plan, stations)
            self._lights(rects, y, storey_h, plan)
        # 3) leftover stations: anywhere on the ground floor, then any floor
        for (k, y, plan, rects) in layout:
            if not stations:
                break
            for st in list(stations):
                if not self._place_station(st, 1, 1, w - 2, d - 2, y, plan, stations):
                    self._place_station(st, 1, 1, w - 2, d - 2, y, plan, stations, anywhere=True)
        # 4) beds still owed to residents
        for (k, y, plan, rects) in reversed(layout):
            while self.beds_placed < self.beds_needed:
                if not self._place_bed(plan, 1, 1, w - 2, d - 2, y, "bedroom" if k else "living", self.beds_placed):
                    break
        self.bp.meta["unplaced_stations"] = list(stations)

    def _plan_stairs(self, storey_h):
        """Straight runs of 4 steps.  Even transitions climb east along the back row, odd ones climb west
        along the front row, so consecutive runs never share cells.  The slab is opened above steps 0-2
        (full headroom while climbing) and the opening is railed on the floor above."""
        w, d = self.w, self.d
        bp = self.bp
        p = self.p
        st = p["stairs_in"]
        support = p["floor"] if p["floor"] not in (b("dirt"), b("sand"), b("gravel"), b("ash"), b("cracked_earth")) \
            else B.PLANKS["oak"]
        for k in range(self.floors - 1):
            f = self.base + k * storey_h
            if k % 2 == 0:
                zr, side, dirx = d - 2, -1, 1
                xs = [2, 3, 4, 5]
                face = E_
            else:
                zr, side, dirx = 1, 1, -1
                xs = [w - 3, w - 4, w - 5, w - 6]
                face = W_
            if min(xs) < 1 or max(xs) > w - 2:
                # building too narrow: stop adding storeys here
                self.floors = k + 1
                break
            bp.phase = PH_WALL              # the stairs go up with their storey: builders climb them to the next one
            # (they were interiors before the storey order: bp.mark_was keeps that for projects started back then)
            for i, x in enumerate(xs):
                bp.set(x, f + 1 + i, zr, st, face)
                bp.mark_was(x, f + 1 + i, zr, PH_INTERIOR)
                for yy in range(f + 1, f + 1 + i):
                    bp.set(x, yy, zr, support)
                    bp.mark_was(x, yy, zr, PH_INTERIOR)
                for yy in range(f + 2 + i, f + 4 + i):
                    if yy != f + storey_h or i < 3:
                        bp.clear(x, yy, zr)
            for i in (0, 1, 2):
                bp.clear(xs[i], f + storey_h, zr)
            uy = f + storey_h + 1
            rails = [(xs[i], zr + side) for i in (0, 1, 2)] + [(xs[0] - dirx, zr)]
            for (rx, rz) in rails:
                if 1 <= rx <= w - 2 and 1 <= rz <= d - 2:
                    bp.set(rx, uy, rz, p["rail"])
                    bp.mark_was(rx, uy, rz, PH_INTERIOR)
            cells_upper = [(xs[0], zr), (xs[1], zr), (xs[2], zr), (xs[3], zr)] + \
                          [(rx, rz) for (rx, rz) in rails if 1 <= rx <= w - 2 and 1 <= rz <= d - 2]
            s = {
                "k": k, "zr": zr, "xs": xs, "face": face,
                "cells_lower": [(x, zr) for x in xs],
                "cells_upper": cells_upper,
                "approach_lower": (xs[0] - dirx, zr),
                "approach_upper": [(xs[3] + dirx, zr), (xs[3], zr + side)],
                "bottom": (xs[0], f + 1, zr), "top": (xs[3], f + storey_h + 1, zr),
            }
            self.stairs.append(s)
            for c in s["cells_lower"]:
                self.stair_cells.add((c[0], k, c[1]))
            for c in cells_upper:
                self.stair_cells.add((c[0], k + 1, c[1]))
            ax, az = s["approach_lower"]
            bp.anchor("stairs", xs[0], f + 1, zr, face=face, stand=(ax, f + 1, az), top=(xs[3], f + storey_h + 1, zr),
                      floor=k)
        bp.phase = PH_INTERIOR

    # ------------------------------------------------------------------
    def _choose_cut(self, plan, ideal, lo, hi, horizontal, x0, z0, x1, z1):
        best = None
        for off in (0, -1, 1, -2, 2, -3, 3, -4, 4):
            c = ideal + off
            if c < lo or c > hi:
                continue
            line = [(c, z) for z in range(z0, z1 + 1)] if horizontal else [(x, c) for x in range(x0, x1 + 1)]
            cost = abs(off)
            ok = True
            for cell in line:
                s = plan.get(cell[0], cell[1])
                if s == "res":
                    ok = False
                    break
                if s == "used":
                    cost += 4
            if not ok:
                continue
            # need a doorway cell with walkable cells on both sides
            if self._doorway_on(plan, c, horizontal, x0, z0, x1, z1) is None:
                continue
            if best is None or cost < best[0]:
                best = (cost, c)
        return None if best is None else best[1]

    def _doorway_on(self, plan, c, horizontal, x0, z0, x1, z1):
        cands = []
        if horizontal:
            for z in range(z0, z1 + 1):
                if plan.free(c, z) and plan.walk(c - 1, z) and plan.walk(c + 1, z):
                    cands.append((abs(z - (z0 + z1) / 2.0), z))
        else:
            for x in range(x0, x1 + 1):
                if plan.free(x, c) and plan.walk(x, c - 1) and plan.walk(x, c + 1):
                    cands.append((abs(x - self.door_x), x))
        if not cands:
            return None
        cands.sort()
        return cands[0][1]

    def _split_rooms(self, plan, rooms, y, k):
        """Split a storey into up to three rooms with partition walls and doorways."""
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        x0, z0, x1, z1 = 1, 1, w - 2, d - 2
        rooms = rooms or ["living"]
        n = min(len(rooms), 3)
        horizontal = (x1 - x0) >= (z1 - z0)
        start, end = (x0, x1) if horizontal else (z0, z1)
        weights = [2.0 if r in BIG_ROOMS else 1.0 for r in rooms[:n]]
        cuts = []
        a = start
        for i in range(n - 1):
            remaining = sum(weights[i:])
            length = end - a + 1
            ideal = a + int(round(length * weights[i] / remaining))
            lo = a + 3
            need = 3 * (n - 1 - i) + (n - 2 - i)
            hi = end - need
            if lo > hi:
                break
            c = self._choose_cut(plan, ideal, lo, hi, horizontal, x0, z0, x1, z1)
            if c is None:
                break
            cuts.append(c)
            a = c + 1
        names = list(rooms[:len(cuts) + 1])
        starts = [start] + [c + 1 for c in cuts]
        ends = [c - 1 for c in cuts] + [end]
        rects = []
        for i, nm in enumerate(names):
            if horizontal:
                rects.append((nm, starts[i], z0, ends[i], z1))
            else:
                rects.append((nm, x0, starts[i], x1, ends[i]))
        part = p["wall"] if self.tier >= 2 else (p.get("wall2") or p["wall"])
        for ci, c in enumerate(cuts):
            dpos = self._doorway_on(plan, c, horizontal, x0, z0, x1, z1)
            line = [(c, z) for z in range(z0, z1 + 1)] if horizontal else [(x, c) for x in range(x0, x1 + 1)]
            for (cx, cz) in line:
                if plan.get(cx, cz) == "used":
                    continue
                for yy in range(y + 1, y + 4):
                    bp.set(cx, yy, cz, part)
                plan.mark(cx, cz, "wall")
            if horizontal:
                dx_, dz_ = c, dpos
            else:
                dx_, dz_ = dpos, c
            bp.clear(dx_, y + 1, dz_)
            bp.clear(dx_, y + 2, dz_)
            plan.mark(dx_, dz_, "res")
            for (ox, oz) in ((1, 0), (-1, 0)) if horizontal else ((0, 1), (0, -1)):
                if plan.free(dx_ + ox, dz_ + oz):
                    plan.mark(dx_ + ox, dz_ + oz, "res")
            inner = names[ci + 1]
            if self.tier >= 1 and (inner in PRIVACY and PRIVACY[inner] in ("private", "staff")):
                self._door(dx_, y + 1, dz_, E_ if horizontal else S_)
        for (name, rx0, rz0, rx1, rz1) in rects:
            privacy = PRIVACY.get(name, "public")
            if not self.prog.get("public") and privacy == "public":
                privacy = "home"
            bp.room(name, rx0, rz0, rx1, rz1, y + 1, privacy, floor=k)
        return rects

    def _furnish(self, name, x0, z0, x1, z1, y, k, plan, stations):
        p = self.p
        bp = self.bp
        rng = self.rng
        if p.get("carpet") and name in ("living", "bedroom", "office", "dining", "hall", "inn") and (x1 - x0) >= 2 and (z1 - z0) >= 2:
            cx = (x0 + x1) // 2
            cz = (z0 + z1) // 2
            for x in range(cx - 1, cx + 2):
                for z in range(cz - 1, cz + 1):
                    if plan.free(x, z) and bp.get(x, y + 1, z) in (None, 0):
                        bp.set(x, y + 1, z, p["carpet"])
        if name in BED_ROOMS:
            self._place_item(plan, x0, z0, x1, z1, y, p["wardrobe"], kind="wardrobe")
            self._place_item(plan, x0, z0, x1, z1, y, p["storage"], kind="storage")
            if p.get("art") and rng.random() < 0.6:
                self._place_item(plan, x0, z0, x1, z1, y, p["plant"], kind="decor", need_stand=False)
        if name == "cottage":
            self._place_item(plan, x0, z0, x1, z1, y, p["stove"], kind="stove")
            self._place_center(plan, x0, z0, x1, z1, y, p["table"], kind="table", chairs=2)
            if self.tier >= 2:
                self._place_item(plan, x0, z0, x1, z1, y, p["toilet"], kind="toilet")
        if name in ("living", "dining", "hall"):
            self._place_center(plan, x0, z0, x1, z1, y, p["table"], kind="table", chairs=4 if name != "living" else 3)
            if p.get("sofa"):
                self._place_item(plan, x0, z0, x1, z1, y, p["sofa"], kind="seat", block_kind="sofa")
            if p["stove"] == b("fireplace"):
                self._place_item(plan, x0, z0, x1, z1, y, b("fireplace"), kind="hearth", need_stand=False)
            for dec in p.get("decor", [])[:3]:
                is_shelf = dec == b("bookshelf")
                self._place_item(plan, x0, z0, x1, z1, y, dec, kind="bookshelf" if is_shelf else "decor", need_stand=is_shelf)
            if p.get("art"):
                self._place_item(plan, x0, z0, x1, z1, y, p["plant"], kind="decor", need_stand=False)
        if name in ("kitchen", "dining"):
            stove = p["stove"] if p["stove"] != b("fireplace") else b("stove")
            self._place_item(plan, x0, z0, x1, z1, y, stove, kind="stove")
            self._place_item(plan, x0, z0, x1, z1, y, p["counter"], kind="counter_k")
            self._place_item(plan, x0, z0, x1, z1, y, b("barrel") if self.tier < 3 else p["storage"], kind="pantry")
            if p.get("sink"):
                self._place_item(plan, x0, z0, x1, z1, y, p["sink"], kind="sink")
        if name == "bath":
            self._place_item(plan, x0, z0, x1, z1, y, p["toilet"], kind="toilet")
            self._place_item(plan, x0, z0, x1, z1, y, p["bath"], kind="bath")
            if p.get("sink"):
                self._place_item(plan, x0, z0, x1, z1, y, p["sink"], kind="sink")
        if name in PUBLIC_ROOMS:
            self._public_room(name, x0, z0, x1, z1, y, plan, stations)
        if name in ("storage", "warehouse", "vault", "armory", "archive"):
            n = 4 if name == "warehouse" else 2
            for i in range(n):
                blk = b("chest") if name in ("armory", "vault") else p["storage"]
                self._place_item(plan, x0, z0, x1, z1, y, blk, kind="vault" if name == "vault" else "storage")
            if name == "armory":
                self._place_item(plan, x0, z0, x1, z1, y, b("target_dummy"), kind="training")
            if name == "archive":
                self._place_item(plan, x0, z0, x1, z1, y, b("bookshelf"), kind="bookshelf")
        if name == "surgery":
            self._place_item(plan, x0, z0, x1, z1, y, b("sink"), kind="sink")
            self._place_item(plan, x0, z0, x1, z1, y, b("chest"), kind="storage")
            self._place_bed(plan, x0, z0, x1, z1, y, name, owner_slot=29, bed=B.BED["white"])

    def _public_room(self, name, x0, z0, x1, z1, y, plan, stations):
        p = self.p
        bp = self.bp
        if name in ("shop", "banking", "trading"):
            self._shop_counter(x0, z0, x1, z1, y, plan, stations)
        elif name == "workshop":
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
            self._place_item(plan, x0, z0, x1, z1, y, p["storage"], kind="storage")
            self._place_center(plan, x0, z0, x1, z1, y, b("table"), kind="workbench")
        elif name == "taproom":
            if "tavern_bar" not in stations:
                stations.insert(0, "tavern_bar")
            self._place_station("tavern_bar", x0, z0, x1, z1, y, plan, stations)
            for i in range(2):
                self._place_item(plan, x0, z0, x1, z1, y, b("keg"), kind="keg")
            if "music_stand" in stations:
                self._place_station("music_stand", x0, z0, x1, z1, y, plan, stations)
            chair = b("stool") if self.tier < 2 else p["chair"]
            for x in range(x0 + 1, x1, 3):
                for z in range(z0 + 1, z1, 3):
                    if not plan.free(x, z):
                        continue
                    before = plan.reach()
                    if not self._fits(plan, before, [(x, z)]):
                        continue
                    self._put(plan, x, z, y + 1, p["table"])
                    bp.anchor("table", x, y + 1, z, block=p["table"])
                    for f in (1, 3):
                        sx, sz = x + NEIGH[f][0], z + NEIGH[f][1]
                        if not plan.free(sx, sz):
                            continue
                        now = plan.reach()
                        if not self._fits(plan, now, [(sx, sz)]):
                            continue
                        face = (f + 2) & 3
                        self._put(plan, sx, sz, y + 1, chair, face)
                        bp.anchor("seat", sx, y + 1, sz, face=face, block=chair, table=(x, y + 1, z))
            self._place_item(plan, x0, z0, x1, z1, y, b("fireplace"), kind="hearth", need_stand=False)
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
        elif name == "nave":
            aisle = self.door_x if x0 <= self.door_x <= x1 else (x0 + x1) // 2
            if "holy_altar" in stations:
                az = z1 - 1
                sid = B.STATIONS["holy_altar"]
                if plan.free(aisle, az):
                    self._put(plan, aisle, az, y + 1, sid, N_)
                    bp.tile(aisle, y + 1, az, {"type": "station", "station": "holy_altar", "tier": 1, "owner": None, "inv": []})
                    stand = (aisle, y + 1, az + 1)
                    plan.mark(aisle, az + 1, "res")
                    for ox in (-1, 1):
                        if plan.free(aisle + ox, az + 1):
                            plan.mark(aisle + ox, az + 1, "res")
                    plan.mark(aisle, az - 1, "res")
                    bp.anchor("station", aisle, y + 1, az, face=N_, block=sid, station="holy_altar", stand=stand)
                    stations.remove("holy_altar")
                    for ox in (-2, 2):
                        if plan.free(aisle + ox, az):
                            self._put(plan, aisle + ox, az, y + 1, b("candle") if self.tier < 2 else b("lantern"))
            for z in range(z0 + 2, z1 - 2, 2):
                for x in range(x0 + 1, x1):
                    if x == aisle or not plan.free(x, z):
                        continue
                    before = plan.reach()
                    if not self._fits(plan, before, [(x, z)]):
                        continue
                    self._put(plan, x, z, y + 1, b("pew"), S_)
                    bp.anchor("seat", x, y + 1, z, face=S_, block=b("pew"), worship=True)
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
        elif name == "library":
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
            for i in range(6):
                self._place_item(plan, x0, z0, x1, z1, y, b("bookshelf"), kind="bookshelf")
            self._place_center(plan, x0, z0, x1, z1, y, b("table"), kind="table", chairs=3)
            self._place_item(plan, x0, z0, x1, z1, y, b("lectern"), kind="lectern")
        elif name == "classroom":
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
            for z in range(z0 + 2, z1, 2):
                for x in range(x0 + 1, x1, 2):
                    if not (plan.free(x, z) and plan.free(x, z - 1)):
                        continue
                    before = plan.reach()
                    if not self._fits(plan, before, [(x, z), (x, z - 1)]):
                        continue
                    self._put(plan, x, z, y + 1, b("desk"), N_)
                    self._put(plan, x, z - 1, y + 1, b("stool"), S_)
                    bp.anchor("seat", x, y + 1, z - 1, face=S_, block=b("stool"), student=True, desk=(x, y + 1, z))
        elif name == "ward":
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
            for i in range(3):
                self._place_bed(plan, x0, z0, x1, z1, y, "ward", owner_slot=20 + i, bed=B.BED["white"])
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
                if self.cult == "meridian" or self.p.get("tech", 0) > 0.8:
                    self._place_item(plan, x0, z0, x1, z1, y, b("terminal"), kind="terminal")
        elif name == "stage_hall":
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
            aisle = self.door_x if x0 <= self.door_x <= x1 else (x0 + x1) // 2
            for z in range(z0 + 2, z1 - 2, 2):
                for x in range(x0 + 1, x1):
                    if x == aisle or not plan.free(x, z):
                        continue
                    before = plan.reach()
                    if not self._fits(plan, before, [(x, z)]):
                        continue
                    self._put(plan, x, z, y + 1, b("bench"), S_)
                    bp.anchor("seat", x, y + 1, z, face=S_, block=b("bench"), audience=True)
        elif name == "cafe":
            self._cafe_room(x0, z0, x1, z1, y, plan, stations)
        elif name == "noodle":
            self._noodle_room(x0, z0, x1, z1, y, plan, stations)
        elif name == "arcade":
            self._arcade_room(x0, z0, x1, z1, y, plan, stations)
        elif name == "konbini":
            self._konbini_room(x0, z0, x1, z1, y, plan, stations)
        elif name == "gallery":
            self._gallery_room(x0, z0, x1, z1, y, plan, stations)
        elif name == "lodge_hall":
            self._lodge_room(x0, z0, x1, z1, y, plan, stations)
        elif name == "barn":
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
            for i in range(4):
                self._place_item(plan, x0, z0, x1, z1, y, b("hay_bale"), need_stand=False)
            self._place_item(plan, x0, z0, x1, z1, y, b("trough"), kind="trough")
            self._place_item(plan, x0, z0, x1, z1, y, p["storage"], kind="storage")

    def _shop_counter(self, x0, z0, x1, z1, y, plan, stations):
        """A counter across the room: customers in front, the vendor and stations behind it."""
        bp = self.bp
        depth = z1 - z0 + 1
        placed = False
        if depth >= 5 and (x1 - x0 + 1) >= 4:
            cz = min(z1 - 2, z0 + max(2, (z1 - z0) // 2))
            # longest contiguous run of free cells on the counter row, leaving both ends open
            runs = []
            cur = []
            for x in range(x0 + 1, x1):
                if plan.free(x, cz):
                    cur.append(x)
                else:
                    if cur:
                        runs.append(cur)
                    cur = []
            if cur:
                runs.append(cur)
            runs.sort(key=len, reverse=True)
            if runs and len(runs[0]) >= 2:
                run = runs[0]
                before = plan.reach()
                cells = [(x, cz) for x in run]
                mid = run[len(run) // 2]
                if self._fits(plan, before, cells) and plan.walk(mid, cz + 1) and plan.walk(mid, cz - 1):
                    for x in run:
                        self._put(plan, x, cz, y + 1, b("shop_counter"), N_)
                    bp.set(run[0], y + 1, cz, b("cash_register"), N_)
                    plan.mark(mid, cz + 1, "res")
                    plan.mark(mid, cz - 1, "res")
                    bp.anchor("counter", mid, y + 1, cz, face=N_, stand=(mid, y + 1, cz + 1), customer=(mid, y + 1, cz - 1),
                              block=b("shop_counter"))
                    for st in list(stations):
                        if not self._place_station(st, x0, cz + 1, x1, z1, y, plan, stations):
                            break
                    for i in range(2):
                        self._place_item(plan, x0, z0, x1, cz - 1, y,
                                         b("barrel") if i else (b("bookshelf") if self.tier >= 2 else b("crate")),
                                         kind="display")
                    placed = True
        if not placed:
            for st in list(stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations)
            self._place_item(plan, x0, z0, x1, z1, y, b("crate"), kind="display")

    def _lights(self, rects, y, storey_h, plan):
        """Lamps that are blocks of light (lamp, LED panel, rune lamp) are set into the ceiling; lanterns hang from it -
        on a chain in a tall hall.  Big rooms get a grid of them, warm and low like a tavern's."""
        p = self.p
        bp = self.bp
        light = p["light_in"]
        k = (y - self.base) // storey_h
        ceil_y = y + storey_h
        embedded = B.SHAPE[light] == "cube" and B.LIGHT[light] > 0
        if B.SHAPE[light] == "hanging":
            lamp = light
        elif light in (b("lantern"), b("torch"), b("brazier"), b("lamp_block")):
            lamp = b("hanging_lantern") if (self.cult in WARM_CULTURES and self.tier >= 1) else b("lantern")
        else:
            lamp = light                                  # candles: only on a surface (below)
        for (name, x0, z0, x1, z1) in rects:
            pts = self._light_points(name, x0, z0, x1, z1)
            for (cx, cz) in pts:
                if any((cx, kk, cz) in self.stair_cells for kk in (k, k + 1)):
                    continue
                if embedded:
                    v = bp.get(cx, ceil_y, cz)
                    if v not in (None, 0) and B.SHAPE[v] == "cube":
                        bp.set(cx, ceil_y, cz, light)
                elif lamp == b("candle"):
                    continue                              # a candle needs a table to stand on: none hangs in the air
                else:
                    self._hang_light(cx, y, cz, lamp, ceil_y)

    def _beams(self, storey_h):
        """Exposed timber beams set into the ceilings of wooden houses (the same logs as the corner posts), across the
        short span every third row - the ceiling height is untouched."""
        p = self.p
        log = p.get("beam") or p.get("corner")
        if log not in LOG_IDS or (self.tier < 1 and not p.get("beam")) or self.prog.get("tall") or self.spec.get("gen", 2) < 2:
            return
        bp = self.bp
        w, d = self.w, self.d
        along_x = w <= d
        for k in range(1, self.floors + 1):
            yy = self.base + k * storey_h
            if along_x:
                for z in range(2, d - 2, 3):
                    for x in range(1, w - 1):
                        bp.set(x, yy, z, log, 1)
            else:
                for x in range(2, w - 2, 3):
                    for z in range(1, d - 1):
                        bp.set(x, yy, z, log, 2)

    def _exterior_details(self, top):
        p = self.p
        bp = self.bp
        w, d = self.w, self.d
        y = self.base + 1
        lo = p["light_out"]
        if lo in (b("torch"), b("lantern")):
            for dx in (-1, 1):
                x = self.door_x + dx
                v = bp.get(x, y + 1, 0)
                if 0 < x < w - 1 and v not in (None, 0) and B.SHAPE[v] == "cube" and bp.get(x, y + 1, -1) in (None, 0):
                    bp.set(x, y + 1, -1, lo, N_)
        if self.kind in ("shop", "workshop", "tavern", "bank", "exchange", "clinic", "library", "guildhall", "townhall",
                         "school", "temple", "guardhouse", "music_hall", "cafe", "noodle", "arcade", "konbini", "museum", "lodge"):
            sx = self.door_x + (1 if self.door_x + 1 < w - 1 else -1)
            if bp.get(sx, y + 2, -1) in (None, 0):
                bp.set(sx, y + 2, -1, b("sign"), N_)
                text = self.spec.get("name") or self.spec.get("store") or self.kind.capitalize()
                bp.tile(sx, y + 2, -1, {"type": "sign", "text": text})
                bp.anchor("sign", sx, y + 2, -1, text=text)
            if self.kind in ("shop", "workshop", "tavern") and self.cult != "meridian" and self.floors > 1:
                for x in range(max(0, self.door_x - 2), min(w, self.door_x + 3)):
                    if bp.get(x, y + 3, -1) in (None, 0):
                        bp.set(x, y + 3, -1, p["awning"])
        if p.get("chimney") and p["stove"] in (b("fireplace"), b("stove")) and w >= 6 and not self.prog.get("tall"):
            cx, cz = w - 2, 1
            ch = b("bricks") if self.tier >= 2 else b("cobblestone")
            h = top + 4 + (self.d // 2)
            for yy in range(top + 1, h):
                bp.set(cx, yy, cz, ch)
            bp.set(cx, h, cz, b("chimney_top"))
        if self.tier >= 2 and self.kind in ("house", "manor", "farmhouse"):
            for x in range(1, w - 1):
                if abs(x - self.door_x) > 1 and bp.get(x, y + 1, 0) == p["window"] and bp.get(x, y, -1) in (None, 0):
                    bp.set(x, y, -1, b("potted_plant"))
        if self.spec.get("gen", 2) >= 2 and self.base == 0:
            self._facade_v2(top, y)

    # ------------------------------------------------------------------ generation-2 shopfronts and street faces
    def _front_free(self, x, yy):
        return self.bp.get(x, yy, -1) in (None, 0)

    def _facade_v2(self, top, y):
        """The street face of a building, by culture: the Neon Prefectures' canopies, paper lanterns, noren and neon blade
        signs; the Elder Remnant's rune lamps and gilded lintels; café awnings and a terrace table out front."""
        p = self.p
        bp = self.bp
        w = self.w
        dx0 = self.door_x
        shop = self.kind in ("shop", "workshop", "tavern", "cafe", "noodle", "arcade", "konbini")
        if self.cult == "neo" and self.tier <= 2:
            # a kawara canopy over the ground floor of a two-storey machiya, lanterns hanging under it by the door
            if self.floors > 1:
                for x in range(0, w):
                    if self._front_free(x, y + 3):
                        bp.set(x, y + 3, -1, p["roof_st"], S_)
            lantern_y = y + 2 if self.floors > 1 else y + 3
            for ddx in (-1, 1):
                x = dx0 + ddx
                if 0 <= x < w and self._front_free(x, lantern_y) and bp.get(x, lantern_y + 1, -1) not in (None, 0):
                    bp.set(x, lantern_y, -1, b("paper_lantern"))
            if shop:
                # the noren: a short cloth curtain over the door
                ny = y + 2 if self.floors > 1 else y + 3
                if ny == y + 2:
                    ny = None                             # (the canopy is right above the door: no room for a curtain)
                if ny is not None and self._front_free(dx0, ny):
                    bp.set(dx0, ny, -1, p["awning"])
        if self.cult in ("neo", "meridian") and shop and (self.tier >= 2 or self.p.get("tech", 0) > 0.7) and self.floors > 1:
            # a neon blade sign on the corner of the facade, two or three storeys of light
            neon = [B.NEON[c] for c in ("pink", "cyan", "amber", "red", "blue", "purple", "green") if c in B.NEON]
            col = self.rng.choice(neon)
            sx = w - 1 if self.rng.random() < 0.5 else 0
            if abs(sx - dx0) > 1:
                for yy in range(y + 2, min(top, y + 2 + 2 * self.floors)):
                    if self._front_free(sx, yy):
                        bp.set(sx, yy, -1, col)
        if self.cult == "elder":
            for ddx in (-1, 1):
                x = dx0 + ddx
                v = bp.get(x, y + 1, 0)
                if 0 < x < w - 1 and v is not None and B.SHAPE[v] == "cube" and v != p["window"]:
                    bp.set(x, y + 1, 0, b("rune_lamp"))
            for x in range(max(0, dx0 - 1), min(w, dx0 + 2)):
                v = bp.get(x, y + 2, 0)
                if v is not None and B.SHAPE[v] == "cube" and v != p["window"]:
                    bp.set(x, y + 2, 0, b("ancient_trim"))
        if self.kind == "cafe":
            # a striped awning over the windows (not over the sign) and, in a good street, a table out front
            for x in range(0, w):
                if abs(x - dx0) <= 1:
                    continue
                if self._front_free(x, y + 3) and bp.get(x, y + 2, 0) not in (None, 0):
                    bp.set(x, y + 3, -1, p["awning"])
            if self.tier >= 2:
                cand = [x for x in range(1, w - 1) if abs(x - dx0) >= 3]
                if cand:
                    tx = self.rng.choice(cand)
                    if all(self._front_free(xx, y) and self._front_free(xx, y + 1) for xx in (tx - 1, tx, tx + 1)):
                        bp.set(tx, y, -2, b("cafe_table"))
                        bp.set(tx, y + 1, -2, b("coffee_cup"))
                        for ddx, f in ((-1, E_), (1, W_)):
                            bp.set(tx + ddx, y, -2, p["chair"], f)
                            bp.anchor("seat", tx + ddx, y, -2, face=f, block=p["chair"], table=(tx, y, -2), terrace=True)
        if self.kind == "museum":
            for ddx in (-2, 2):
                x = dx0 + ddx
                if 0 < x < w - 1 and bp.get(x, y + 2, -1) in (None, 0):
                    bp.set(x, y + 2, -1, b("banner"), N_)

    def _ruin(self):
        collapse(self.bp, self.rng, self.top)


def build_house(spec):
    """Entry point used by the city engine, NPC builders and the chunk generator."""
    return HouseEngine(spec).build()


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
                      "stool": "h", "fence": "+", "pane": "+", "torch": "*", "lantern": "*", "carpet": "_",
                      "pew": "p", "bench": "p", "sofa": "h"}.get(sh)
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
