"""Megastructures and special structures.

Apartment blocks, office towers (incl. a bank headquarters with an executive
suite), factories, cathedrals, palaces/keeps, longhalls, market halls, mines,
docks, windmills, lighthouses, deep halls, plazas, graveyards, farm fields and
camps.  Every multi-storey structure uses the same switchback stairwell so all
floors are reachable on foot, and every storey keeps the standard 3-block
ceiling height (slab, 3 air, slab).

Stairwell geometry (one flight per storey, floor slab at f):
    access column x = sx  (entry at z = sz, arrival from below at z = sz+1)
    row A (z = sz):   step @ (sx+1, f+1) E, step @ (sx+2, f+2) E, landing @ (sx+3, f+2)
    row B (z = sz+1): landing @ (sx+3, f+2), step @ (sx+2, f+3) W, step @ (sx+1, f+4) W
    the slab above (f+4) is opened at (sx+1..sx+3, sz) and (sx+2..sx+3, sz+1)
    walls enclose the shaft at z = sz-1, z = sz+2 and x = sx+4
"""
import math
import random
from collections import deque

from ..world import blocks as B
from .blueprint import Blueprint, PH_FOUND, PH_FLOOR, PH_WALL, PH_ROOF, PH_OPEN, PH_INTERIOR, PH_FURNISH
from .palettes import palette
from .house_engine import Furnisher, Plan, NEIGH, N_, E_, S_, W_, DOOR_UPPER, STOREY
from .interiors import Interiors
from .ruins import collapse

b = B.bid


# ---------------------------------------------------------------------------
# shared pieces
def stair_flight(bp, sx, sz, f, step, landing, top=False):
    """Place one switchback flight from slab f to slab f+4 (see module docstring)."""
    # clear the shaft volume for this storey first
    for x in range(sx + 1, sx + 4):
        for z in (sz, sz + 1):
            for y in range(f + 1, f + 4):
                bp.clear(x, y, z)
    bp.set(sx + 1, f + 1, sz, step, E_)
    bp.set(sx + 2, f + 2, sz, step, E_)
    bp.set(sx + 3, f + 2, sz, landing)
    bp.set(sx + 3, f + 2, sz + 1, landing)
    bp.set(sx + 2, f + 3, sz + 1, step, W_)
    bp.set(sx + 1, f + 4, sz + 1, step, W_)
    for (x, z) in ((sx + 1, sz), (sx + 2, sz), (sx + 3, sz), (sx + 3, sz + 1), (sx + 2, sz + 1)):
        bp.clear(x, f + 4, z)


def stair_shaft_walls(bp, sx, sz, y0, y1, wall):
    for y in range(y0, y1 + 1):
        for x in range(sx + 1, sx + 5):
            bp.set(x, y, sz - 1, wall)
            bp.set(x, y, sz + 2, wall)
        for z in (sz, sz + 1):
            bp.set(sx + 4, y, z, wall)


def lay_floor(bp, x0, z0, x1, z1, y, mat):
    bp.fill(x0, y, z0, x1, y, z1, mat)


def box_walls(bp, x0, y0, z0, x1, y1, z1, mat):
    for y in range(y0, y1 + 1):
        for x in range(x0, x1 + 1):
            bp.set(x, y, z0, mat)
            bp.set(x, y, z1, mat)
        for z in range(z0, z1 + 1):
            bp.set(x0, y, z, mat)
            bp.set(x1, y, z, mat)


class MegaBase(Furnisher, Interiors):
    """Common state for megastructure builders."""

    def __init__(self, spec):
        self.spec = spec
        self.rng = random.Random(spec.get("seed", 1))
        self.cult = spec.get("culture", "hearth")
        self.tier = max(0, min(4, int(spec.get("tier", 2))))
        self.tech = spec.get("tech", 0.5)
        self.p = palette(self.cult, self.tier, spec.get("variant", 0), self.tech, spec.get("era"))
        for k, v in (spec.get("overrides") or {}).items():
            self.p[k] = v
        self.w = int(spec.get("w", 15))
        self.d = int(spec.get("d", 15))
        self.kind = spec.get("kind", "apartment")
        self.bp = Blueprint(self.w, self.d, self.kind)
        self.beds_placed = 0
        self.door_x = self.w // 2
        self.unplaced = []

    def door(self, x, y, z, face, main=False, door=None):
        bp = self.bp
        door = door or self.p["door"]
        bp.set(x, y, z, door, face)
        bp.set(x, y + 1, z, door, face | DOOR_UPPER)
        dx, dz = B.DIRS[face]
        a = bp.anchor("door" if main else "idoor", x, y, z, face=face, outside=(x + dx, y, z + dz),
                      inside=(x - dx, y, z - dz), main=main)
        if main:
            bp.set(x + dx, y - 1, z + dz, self.p["path"] or b("path"))
            bp.air(x + dx, y, z + dz, x + dx, y + 2, z + dz)
        return a

    def finish(self, **meta):
        bp = self.bp
        bp.meta.update({"kind": self.kind, "tier": self.tier, "culture": self.cult, "beds": self.beds_placed,
                        "unplaced_stations": list(self.unplaced), "name": self.spec.get("name")})
        bp.meta.update(meta)
        if self.spec.get("ruined"):
            ruin_blueprint(bp, self.rng)
        if self.spec.get("gen", 2) >= 2:
            bp.meta["order"] = "storey"
            bp._ordered = None
        return bp

    def sign(self, x, y, z, text, face=N_):
        bp = self.bp
        bp.set(x, y, z, b("sign"), face)
        bp.tile(x, y, z, {"type": "sign", "text": text})
        bp.anchor("sign", x, y, z, text=text)

    def plan_for(self, x0, z0, x1, z1, entries):
        plan = Plan(self.w, self.d)
        for x in range(x0, x1 + 1):
            for z in range(z0, z1 + 1):
                plan.mark(x, z, "free")
        for e in entries:
            plan.mark(e[0], e[1], "res")
        plan.entries = list(entries)
        return plan

    def stations_into(self, plan, x0, z0, x1, z1, y, stations):
        for st in list(stations):
            if not self._place_station(st, x0, z0, x1, z1, y, plan, stations):
                self._place_station(st, x0, z0, x1, z1, y, plan, stations, anywhere=True)


def ruin_blueprint(bp, rng):
    collapse(bp, rng, max(1, bp.top))


# ---------------------------------------------------------------------------
# Corridor towers: apartments, offices, bank HQ, hotels, hospitals, barracks
class TowerBuilder(MegaBase):
    """A double-loaded corridor building with a switchback stairwell at the east end."""

    def build(self):
        bp = self.bp
        p = self.p
        rng = self.rng
        w, d = self.w, self.d
        kind = self.kind
        floors = int(self.spec.get("floors", 4))
        self.floors = floors
        modern = self.cult in ("meridian",) or self.tech > 0.8
        glass_curtain = kind in ("office", "bank_hq") and modern
        wall = p["wall"]
        if kind in ("apartment",) and self.tier <= 1:
            wall = b("dirty_bricks") if self.cult in ("iron", "meridian", "hearth", "aurelian") else p["wall"]
        slab = p["ceil"] if p["ceil"] not in (b("dirt"), b("sand"), b("gravel")) else b("stone_bricks")
        if modern:
            slab = B.CONCRETE["gray"] if self.tier < 3 else B.CONCRETE["white"]
        floor_mat = p["floor"] if p["floor"] not in (b("dirt"), b("sand"), b("gravel"), b("ash"), b("cracked_earth")) else B.PLANKS["oak"]
        step = B.STAIRS["concrete"] if modern else (B.STAIRS["stone"] if self.tier >= 2 else B.STAIRS["oak"])
        landing = B.CONCRETE["gray"] if modern else b("stone_bricks")
        corner = b("steel_beam") if modern else (p["corner"] or wall)
        top = floors * STOREY
        bp.phase = PH_FOUND
        bp.air(0, 1, 0, w - 1, top + 8, d - 1)
        bp.fill(0, -1, 0, w - 1, -1, d - 1, p["found"])
        # corridor rows (2 wide) and stairwell
        double = d >= 12
        if double:
            zc = d // 2 - 1
        else:
            zc = d - 3  # single-loaded: units in front, corridor at the back
        sx = w - 5
        self.zc = zc
        self.sx = sx
        bp.phase = PH_FLOOR
        for k in range(floors + 1):
            y = k * STOREY
            bp.fill(0, y, 0, w - 1, y, d - 1, slab)
            if k < floors:
                bp.fill(1, y, 1, w - 2, y, d - 2, floor_mat)
        bp.phase = PH_WALL
        for k in range(floors):
            y0 = k * STOREY
            for y in range(y0 + 1, y0 + STOREY):
                for x in range(w):
                    for z in (0, d - 1):
                        bp.set(x, y, z, wall)
                for z in range(d):
                    for x in (0, w - 1):
                        bp.set(x, y, z, wall)
        for (x, z) in ((0, 0), (w - 1, 0), (0, d - 1), (w - 1, d - 1)):
            bp.fill(x, 1, z, x, top, z, corner)
        # windows / curtain wall
        bp.phase = PH_OPEN
        win = p["window"] or b("glass")
        for k in range(floors):
            y0 = k * STOREY
            ys = (y0 + 1, y0 + 2, y0 + 3) if glass_curtain else (y0 + 2, y0 + 3) if modern else (y0 + 2,)
            for x in range(1, w - 1):
                if glass_curtain or x % 3 != 0:
                    if k == 0 and abs(x - self.door_x) <= 1:
                        continue
                    for y in ys:
                        if glass_curtain and y == y0 + 1 and k > 0:
                            pass
                        bp.set(x, y, 0, b("glass_tinted") if glass_curtain else win)
                        bp.set(x, y, d - 1, b("glass_tinted") if glass_curtain else win)
            for z in range(1, d - 1):
                if (glass_curtain or z % 3 != 0) and not (sx + 1 <= w - 1 and zc - 1 <= z <= zc + 2):
                    for y in ys:
                        bp.set(0, y, z, b("glass_tinted") if glass_curtain else win)
                        bp.set(w - 1, y, z, b("glass_tinted") if glass_curtain else win)
        # main entrance
        self.door(self.door_x, 1, 0, N_, main=True, door=B.DOOR["glass"] if modern else p["door"])
        bp.phase = PH_WALL                      # the stairwell rises with the storeys (builders climb it)
        # stairwell
        stair_shaft_walls(bp, sx, zc, 1, top - 1, B.CONCRETE["gray"] if modern else b("stone_bricks"))
        for k in range(floors - 1):
            stair_flight(bp, sx, zc, k * STOREY, step, landing)
        bp.phase = PH_INTERIOR
        # top floor: rail across the open shaft cells so nobody walks into them
        yt = (floors - 1) * STOREY + 1
        if floors > 1:
            bp.set(sx + 1, yt, zc, B.FENCE["oak"] if not modern else b("iron_bars"))
        bp.anchor("stairs", sx + 1, 1, zc, face=E_, stand=(sx, 1, zc), floor=0, kind2="stairwell", floors=floors)
        units = []
        for k in range(floors):
            y = k * STOREY
            units += self._storey(k, y, double)
        # roof
        bp.phase = PH_ROOF
        for x in range(w):
            bp.set(x, top + 1, 0, wall)
            bp.set(x, top + 1, d - 1, wall)
        for z in range(d):
            bp.set(0, top + 1, z, wall)
            bp.set(w - 1, top + 1, z, wall)
        if modern and self.spec.get("gen", 2) >= 2 and floors >= 3:
            self._facade_v2(floors, top)
        elif kind in ("office", "bank_hq") and modern:
            for yy in range(top + 2, top + 8):
                bp.set(w // 2, yy, d // 2, b("steel_beam"))
            bp.set(w // 2, top + 8, d // 2, b("lamp_block"))
        elif kind == "apartment":
            bp.set(2, top + 1, 2, b("barrel"))
            bp.set(3, top + 1, 2, b("barrel"))
        bp.phase = PH_FURNISH
        name = self.spec.get("name")
        if name:
            self.sign(self.door_x + 1, 3, -1, name)
        return self.finish(floors=floors, top=top, units=units, door=(self.door_x, 1, 0), storey_h=STOREY)

    def _facade_v2(self, floors, top):
        """The face of a modern tower: a podium of stone and shop glass with a canopy over the door, then one of three
        curtain walls (glass with steel fins, banded spandrels, a concrete grid), a crown of light, and on the roof a
        helipad and spire for an office tower or a garden and water tank for an apartment block.  Only the outer
        wall changes: every room, door and stair stays as it was."""
        bp = self.bp
        rng = random.Random(self.spec.get("seed", 1) * 31 + 7)
        w, d = self.w, self.d
        kind = self.kind
        glass = rng.choice([b("glass_teal"), b("glass_tinted"), b("glass_blue"), b("glass_teal")])
        frame = rng.choice([b("facade_panel"), B.CONCRETE["white"], B.CONCRETE["dark"], b("facade_panel")])
        fin = rng.choice([b("steel_beam"), frame])
        style = rng.choice(["curtain", "banded", "grid"]) if kind != "apartment" else rng.choice(["banded", "grid", "grid"])
        podium = b("polished_granite") if rng.random() < 0.6 else B.CONCRETE["dark"]
        sx, zc = self.sx, self.zc

        def wall_cells():
            for x in range(1, w - 1):
                yield (x, 0)
                yield (x, d - 1)
            for z in range(1, d - 1):
                yield (0, z)
                yield (w - 1, z)

        def along(x, z):
            return x if z in (0, d - 1) else z
        for k in range(floors):
            y0 = k * STOREY
            for (x, z) in wall_cells():
                for yy in range(y0, y0 + STOREY):
                    cur = bp.get(x, yy, z)
                    if cur is None or cur == 0 or B.IS_DOOR[cur] or B.SHAPE[cur] in ("sign",):
                        continue
                    if k == 0 and z == 0 and abs(x - self.door_x) <= 1:
                        continue                                  # the entrance and its frame
                    a = along(x, z)
                    if k < 2 and kind != "apartment":
                        # the podium: stone piers between tall shop windows
                        v = podium if (a % 3 == 0 or yy == y0) else glass
                    elif yy == y0:
                        v = frame                                 # spandrel at every floor
                    elif style == "curtain":
                        v = fin if a % 4 == 0 else glass
                    elif style == "banded":
                        v = frame if (a % 6 == 0 or yy == y0 + 3) else glass
                    else:
                        v = frame if a % 3 == 0 else glass
                    bp.set(x, yy, z, v)
        for (x, z) in ((0, 0), (w - 1, 0), (0, d - 1), (w - 1, d - 1)):
            bp.fill(x, 1, z, x, top, z, fin if style == "curtain" else frame)
        # a canopy over the way in (at the second floor's slab: three blocks of headroom under it)
        for x in range(max(0, self.door_x - 2), min(w, self.door_x + 3)):
            for z in (-1, -2):
                bp.set(x, STOREY, z, b("slab_concrete"))
        # the crown: the top floor all glass, a band of light round the parapet
        y0 = (floors - 1) * STOREY
        if kind in ("office", "bank_hq", "hotel"):
            for (x, z) in wall_cells():
                for yy in range(y0 + 1, y0 + STOREY):
                    if bp.get(x, yy, z) not in (None, 0) and not B.IS_DOOR[bp.get(x, yy, z)]:
                        bp.set(x, yy, z, glass)
        for (x, z) in wall_cells():
            bp.set(x, top + 1, z, b("led_panel") if along(x, z) % 2 == 0 else frame)
        for (x, z) in ((0, 0), (w - 1, 0), (0, d - 1), (w - 1, d - 1)):
            bp.set(x, top + 1, z, frame)
        # the roof
        if kind in ("office", "bank_hq") and w >= 13 and d >= 11:
            # a helipad: a pale square with a yellow ring and an H
            cx, cz = 2 + 3, d // 2
            for x in range(cx - 3, cx + 4):
                for z in range(cz - 3, cz + 4):
                    if 1 <= x < w - 1 and 1 <= z < d - 1:
                        ring = max(abs(x - cx), abs(z - cz)) == 3
                        h = (abs(x - cx) == 1 and abs(z - cz) <= 2) or (x == cx and z == cz)
                        bp.set(x, top, z, b("asphalt_line_yellow") if (ring or h) else B.CONCRETE["gray"])
            mx, mz = w - 4, d // 2
        else:
            mx, mz = w // 2, d // 2
        if kind in ("office", "bank_hq"):
            tall = 10 if kind == "bank_hq" else 6
            for yy in range(top + 1, top + tall):
                bp.set(mx, yy, mz, b("steel_beam"))
            bp.set(mx, top + tall, mz, b("lamp_block"))
            for yy in range(top + 2, top + tall, 3):
                for (dx, dz) in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    bp.set(mx + dx, yy, mz + dz, b("iron_bars"))
        elif kind == "apartment":
            # a roof garden: lawn, two trees in planters, a bench; and the water tank on its legs
            for x in range(2, w - 2):
                for z in range(2, d - 2):
                    if bp.get(x, top + 1, z) in (None, 0):
                        bp.set(x, top, z, b("grass"))
            for (tx, tz) in ((3, 3), (w - 7, d - 4)):
                if 2 <= tx < w - 2 and 2 <= tz < d - 2:
                    bp.set(tx, top + 1, tz, b("planter"))
                    bp.set(tx, top + 2, tz, B.LOG["oak"])
                    for dx in (-1, 0, 1):
                        for dz in (-1, 0, 1):
                            if bp.get(tx + dx, top + 3, tz + dz) in (None, 0):
                                bp.set(tx + dx, top + 3, tz + dz, B.LEAVES["oak"])
                    bp.set(tx, top + 4, tz, B.LEAVES["oak"])
            bx, bz = w // 2, 2
            if bp.get(bx, top + 1, bz) in (None, 0):
                bp.set(bx, top + 1, bz, b("bench"), S_)
            tx, tz = w - 4, 2
            for (lx, lz) in ((tx, tz), (tx + 1, tz), (tx, tz + 1), (tx + 1, tz + 1)):
                bp.set(lx, top + 1, lz, b("iron_bars"))
                bp.set(lx, top + 2, lz, b("iron_block"))
                bp.set(lx, top + 3, lz, b("iron_block"))
                bp.set(lx, top + 4, lz, b("metal_plate"))

    def _storey(self, k, y, double):
        """Rooms for one storey; returns unit descriptors."""
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        zc, sx = self.zc, self.sx
        kind = self.kind
        modern = self.cult == "meridian" or self.tech > 0.8
        partition = B.CONCRETE["white"] if modern else (b("plaster_white") if self.tier >= 2 else p["wall"])
        units = []
        # corridor cells x=1..sx, z=zc..zc+1 stay open; walls separate units from the corridor
        north = (1, 1, w - 2, zc - 2) if double else (1, 1, w - 2, zc - 2)
        south = (1, zc + 3, w - 2, d - 2) if double else None
        ground = k == 0
        # corridor walls (leave the lobby open on the ground floor)
        for x in range(1, w - 1):
            if not (ground and x <= sx and abs(x - self.door_x) <= 2):
                for yy in range(y + 1, y + 4):
                    if bp.get(x, yy, zc - 1) in (None, 0):
                        bp.set(x, yy, zc - 1, partition)
            if double:
                for yy in range(y + 1, y + 4):
                    if bp.get(x, yy, zc + 2) in (None, 0):
                        bp.set(x, yy, zc + 2, partition)
        if ground:
            # lobby: open the front part around the entrance
            lx0, lx1 = max(1, self.door_x - 2), min(sx, self.door_x + 2)
            for x in range(lx0, lx1 + 1):
                for z in range(1, zc):
                    for yy in range(y + 1, y + 4):
                        bp.clear(x, yy, z)
            entries = [(self.door_x, 1)]
            plan = self.plan_for(lx0, 1, lx1, zc + 1, entries)
            for x in range(lx0, lx1 + 1):
                plan.mark(x, zc - 1, "free")
            plan.mark(self.door_x, 2, "res")
            if kind in ("office", "bank_hq", "hotel", "hospital"):
                cz = 2 if zc - 1 > 3 else 1
                rx = lx0
                if plan.free(rx, cz + 1) and plan.free(rx + 1, cz + 1):
                    pass
                # reception counter on the west side of the lobby
                self._place_item(plan, lx0, 1, lx1, zc - 2, y, b("counter"), kind="reception")
            if kind == "bank_hq":
                stations = ["teller_counter"]
                self.stations_into(plan, lx0, 1, lx1, zc - 2, y, stations)
                self.unplaced += stations
            if kind == "apartment":
                for i in range(2):
                    self._place_item(plan, lx0, 1, lx1, zc - 2, y, b("chest"), kind="mailbox")
            self._place_item(plan, lx0, 1, lx1, zc - 2, y, b("potted_plant"), kind="decor", need_stand=False)
            # west part of the ground floor north side: a shop or office unit with its own door
            if lx0 - 1 >= 4:
                units += self._units_row(k, y, 1, 1, lx0 - 2, zc - 2, side="north", shop=(kind == "apartment"))
            if sx - (lx1 + 2) >= 3:
                units += self._units_row(k, y, lx1 + 2, 1, w - 2, zc - 2, side="north", shop=False)
            if double and south:
                units += self._units_row(k, y, south[0], south[1], south[2], south[3], side="south", shop=False)
        else:
            top_floor = k == self.floors - 1
            if kind == "bank_hq" and top_floor:
                units += self._exec_suite(k, y, 1, 1, w - 2, zc - 2)
            else:
                units += self._units_row(k, y, north[0], north[1], north[2], north[3], side="north", shop=False)
            if double and south:
                units += self._units_row(k, y, south[0], south[1], south[2], south[3], side="south", shop=False)
        # corridor lights
        light = b("lamp_block") if (modern or self.tech > 0.6) else None
        for x in range(2, sx, 4):
            if light:
                if bp.get(x, y + 4, zc) not in (None, 0):
                    bp.set(x, y + 4, zc, light)
            else:
                bp.set(x, y + 3, zc, b("lantern"))
        bp.room("corridor", 1, zc, sx, zc + 1, y + 1, "public", floor=k)
        return units

    def _units_row(self, k, y, x0, z0, x1, z1, side, shop=False):
        """Split a strip into units along x, each with a door onto the corridor."""
        bp = self.bp
        p = self.p
        rng = self.rng
        kind = self.kind
        units = []
        if z1 - z0 + 1 < 3 or x1 - x0 + 1 < 3:
            return units
        modern = self.cult == "meridian" or self.tech > 0.8
        partition = B.CONCRETE["white"] if modern else (b("plaster_white") if self.tier >= 2 else p["wall"])
        unit_w = {"apartment": rng.randint(5, 7), "office": rng.randint(5, 8), "bank_hq": rng.randint(6, 8),
                  "hotel": 4, "hospital": rng.randint(6, 8), "barracks": rng.randint(7, 10)}.get(kind, 6)
        xs = []
        a = x0
        while a <= x1:
            bnd = min(x1, a + unit_w - 1)
            # merge the remainder when it is too small or when the next unit could not reach the corridor
            if x1 - bnd < 3 or bnd + 2 > self.sx - 1:
                bnd = x1
            xs.append((a, bnd))
            a = bnd + 2
        door_z = self.zc - 1 if side == "north" else self.zc + 2
        face = S_ if side == "north" else N_
        for ui, (ux0, ux1) in enumerate(xs):
            if ux1 - ux0 + 1 < 3:
                continue
            # partition on the east side of this unit
            if ux1 + 1 <= x1:
                for z in range(z0, z1 + 1):
                    for yy in range(y + 1, y + 4):
                        bp.set(ux1 + 1, yy, z, partition)
            # door onto the corridor (corridor runs x=1..sx)
            dx = min(ux0 + 1, self.sx)
            if dx < ux0 or dx > ux1:
                continue  # no corridor access (cannot happen with the split rule above)
            self.door(dx, y + 1, door_z, face)
            inside = (dx, z1) if side == "north" else (dx, z0)
            plan = self.plan_for(ux0, z0, ux1, z1, [inside])
            uid = f"{k}-{side[0]}{ui}"
            if shop:
                stations = list(self.spec.get("stations") or ["general_counter"])[:1]
                self.stations_into(plan, ux0, z0, ux1, z1, y, stations)
                self._place_item(plan, ux0, z0, ux1, z1, y, b("crate"), kind="display")
                bp.room("shop", ux0, z0, ux1, z1, y + 1, "public", floor=k, unit=uid)
                units.append({"id": uid, "type": "shop", "floor": k})
                continue
            if kind in ("apartment", "hotel"):
                beds_before = self.beds_placed
                nb = 2 if (ux1 - ux0 + 1) * (z1 - z0 + 1) >= 24 and kind == "apartment" else 1
                for i in range(nb):
                    self._place_bed(plan, ux0, z0, ux1, z1, y, "bedroom", owner_slot=min(9, i))
                self._place_item(plan, ux0, z0, ux1, z1, y, p["wardrobe"], kind="wardrobe", unit=uid)
                if kind == "apartment":
                    self._place_item(plan, ux0, z0, ux1, z1, y, p["stove"] if p["stove"] != b("fireplace") else b("stove"),
                                     kind="stove", unit=uid)
                    self._place_item(plan, ux0, z0, ux1, z1, y, p["storage"], kind="storage", unit=uid)
                    self._place_center(plan, ux0, z0, ux1, z1, y, p["table"], kind="table", chairs=2)
                    if self.tier >= 1 or self.cult == "meridian":
                        self._place_item(plan, ux0, z0, ux1, z1, y, b("toilet"), kind="toilet", unit=uid)
                bp.room("unit", ux0, z0, ux1, z1, y + 1, "private", floor=k, unit=uid)
                units.append({"id": uid, "type": "home", "floor": k, "beds": self.beds_placed - beds_before})
            elif kind in ("office", "bank_hq"):
                self._place_item(plan, ux0, z0, ux1, z1, y, b("desk"), kind="desk", unit=uid)
                if self.tech > 0.7:
                    self._place_item(plan, ux0, z0, ux1, z1, y, b("terminal"), kind="terminal", unit=uid)
                self._place_item(plan, ux0, z0, ux1, z1, y, b("bookshelf"), kind="bookshelf", unit=uid)
                self._place_center(plan, ux0, z0, ux1, z1, y, p["table"], kind="table", chairs=2)
                self._place_item(plan, ux0, z0, ux1, z1, y, b("potted_plant"), kind="decor", need_stand=False)
                bp.room("office", ux0, z0, ux1, z1, y + 1, "staff", floor=k, unit=uid)
                units.append({"id": uid, "type": "office", "floor": k})
            elif kind == "hospital":
                st = ["medical_station"]
                self.stations_into(plan, ux0, z0, ux1, z1, y, st)
                for i in range(2):
                    self._place_bed(plan, ux0, z0, ux1, z1, y, "ward", owner_slot=20 + i, bed=B.BED["white"])
                bp.room("ward", ux0, z0, ux1, z1, y + 1, "public", floor=k, unit=uid)
                units.append({"id": uid, "type": "ward", "floor": k})
            elif kind == "barracks":
                for i in range(3):
                    self._place_bed(plan, ux0, z0, ux1, z1, y, "barracks", owner_slot=min(9, i))
                self._place_item(plan, ux0, z0, ux1, z1, y, b("chest"), kind="storage", unit=uid)
                bp.room("barracks", ux0, z0, ux1, z1, y + 1, "staff", floor=k, unit=uid)
                units.append({"id": uid, "type": "barracks", "floor": k})
            light = b("lamp_block") if (modern or self.tech > 0.6) else None
            cx, cz = (ux0 + ux1) // 2, (z0 + z1) // 2
            if light and bp.get(cx, y + 4, cz) not in (None, 0):
                bp.set(cx, y + 4, cz, light)
            elif not light and bp.get(cx, y + 3, cz) in (None, 0):
                bp.set(cx, y + 3, cz, b("lantern"))
        return units

    def _exec_suite(self, k, y, x0, z0, x1, z1):
        """Top floor of the bank headquarters: the CEO's office."""
        bp = self.bp
        door_z = self.zc - 1
        dx = min(x0 + 2, self.sx)
        self.door(dx, y + 1, door_z, S_, door=B.DOOR["dark"])
        plan = self.plan_for(x0, z0, x1, z1, [(dx, z1)])
        stations = ["ceo_desk"]
        self.stations_into(plan, x0, z0, x1, z1, y, stations)
        self.unplaced += stations
        self._place_item(plan, x0, z0, x1, z1, y, b("sofa"), kind="seat")
        self._place_item(plan, x0, z0, x1, z1, y, b("bookshelf"), kind="bookshelf")
        self._place_item(plan, x0, z0, x1, z1, y, b("painting"), kind="decor", need_stand=False)
        self._place_item(plan, x0, z0, x1, z1, y, b("clock"), kind="decor", need_stand=False)
        self._place_item(plan, x0, z0, x1, z1, y, b("terminal"), kind="terminal")
        self._place_item(plan, x0, z0, x1, z1, y, b("potted_plant"), kind="decor", need_stand=False)
        self._place_center(plan, x0, z0, x1, z1, y, b("table_fancy"), kind="table", chairs=3)
        for x in range(x0 + 1, x1, 2):
            for z in range(z0 + 1, z1, 2):
                if plan.free(x, z) and bp.get(x, y + 1, z) in (None, 0):
                    bp.set(x, y + 1, z, B.CARPET["red"])
        bp.room("executive", x0, z0, x1, z1, y + 1, "staff", floor=k, unit="exec")
        return [{"id": "exec", "type": "executive", "floor": k}]


# ---------------------------------------------------------------------------
class HallBuilder(MegaBase):
    """Single tall hall structures: factory, cathedral, palace hall, longhall, market hall, warehouse."""

    def build(self):
        kind = self.kind
        fn = {"factory": self._factory, "cathedral": self._cathedral, "palace": self._palace,
              "longhall": self._longhall, "market_hall": self._market_hall, "warehouse_big": self._warehouse,
              "stables": self._stables}.get(kind, self._factory)
        return fn()

    def _shell(self, h, wall, roof="gable", floor=None, win=None, win_rows=(2, 3), corner=None, buttress=False):
        """Rectangular shell with height h (interior air 1..h-1), returns top y (roof base slab)."""
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        top = h
        bp.phase = PH_FOUND
        bp.air(0, 1, 0, w - 1, top + 14, d - 1)
        bp.fill(0, -1, 0, w - 1, -1, d - 1, p["found"])
        bp.phase = PH_FLOOR
        bp.fill(0, 0, 0, w - 1, 0, d - 1, p["found"])
        bp.fill(1, 0, 1, w - 2, 0, d - 2, floor or p["floor"])
        bp.fill(0, top, 0, w - 1, top, d - 1, p["ceil"] if p["ceil"] not in (b("dirt"),) else B.PLANKS["oak"])
        bp.phase = PH_WALL
        box_walls(bp, 0, 1, 0, w - 1, top - 1, d - 1, wall)
        if corner:
            for (x, z) in ((0, 0), (w - 1, 0), (0, d - 1), (w - 1, d - 1)):
                bp.fill(x, 1, z, x, top, z, corner)
        if buttress:
            for x in range(3, w - 3, 4):
                for z in (-1, d):
                    bp.fill(x, 0, z, x, max(2, top - 3), z, corner or wall)
        bp.phase = PH_OPEN
        win = win if win is not None else (p["window"] or b("glass"))
        for x in range(2, w - 2):
            if x % 3 == 1:
                continue
            for y in win_rows:
                if y < top:
                    if abs(x - self.door_x) > 1:
                        bp.set(x, y, 0, win)
                    bp.set(x, y, d - 1, win)
        for z in range(2, d - 2):
            if z % 3 == 1:
                continue
            for y in win_rows:
                if y < top:
                    bp.set(0, y, z, win)
                    bp.set(w - 1, y, z, win)
        bp.phase = PH_ROOF
        if roof == "gable":
            self._gable(top)
        elif roof == "flat":
            for x in range(w):
                bp.set(x, top + 1, 0, wall)
                bp.set(x, top + 1, d - 1, wall)
            for z in range(d):
                bp.set(0, top + 1, z, wall)
                bp.set(w - 1, top + 1, z, wall)
        return top

    def _gable(self, top, steep=False):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        st = p["roof_st"]
        rb = p["roof"]
        gw = p.get("wall2") or p["wall"]
        along_x = w >= d
        span = d if along_x else w
        rise = 2 if steep else 1
        for i in range((span + 3) // 2):
            lo, hi = -1 + i, span + i * -1
            if lo > hi:
                break
            for r in range(rise):
                y = top + 1 + i * rise + r
                if along_x:
                    for x in range(-1, w + 1):
                        if lo == hi:
                            bp.set(x, y, lo, rb)
                        elif r == rise - 1:
                            bp.set(x, y, lo, st, S_)
                            bp.set(x, y, hi, st, N_)
                        else:
                            bp.set(x, y, lo, rb)
                            bp.set(x, y, hi, rb)
                    for z in range(max(0, lo + 1), min(d - 1, hi - 1) + 1):
                        bp.set(0, y, z, gw)
                        bp.set(w - 1, y, z, gw)
                else:
                    for z in range(-1, d + 1):
                        if lo == hi:
                            bp.set(lo, y, z, rb)
                        elif r == rise - 1:
                            bp.set(lo, y, z, st, E_)
                            bp.set(hi, y, z, st, W_)
                        else:
                            bp.set(lo, y, z, rb)
                            bp.set(hi, y, z, rb)
                    for x in range(max(0, lo + 1), min(w - 1, hi - 1) + 1):
                        bp.set(x, y, 0, gw)
                        bp.set(x, y, d - 1, gw)
            if lo >= hi:
                break

    def _factory(self):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        wall = b("bricks") if self.cult != "ashen" else b("rusted_iron")
        if self.cult == "meridian":
            wall = B.CONCRETE["gray"]
        top = self._shell(8, wall, roof="gable" if self.cult != "meridian" else "flat", floor=B.CONCRETE["gray"],
                          win=b("glass") if self.tech > 0.5 else b("metal_grate"), win_rows=(4, 5, 6),
                          corner=b("steel_beam") if self.tech > 0.55 else b("stone_bricks"))
        self.door(self.door_x, 1, 0, N_, main=True, door=B.DOOR["iron"])
        # a wide loading door on the east side
        for z in range(d // 2 - 1, d // 2 + 1):
            for y in (1, 2, 3):
                bp.clear(w - 1, y, z)
        bp.anchor("loading", w - 1, 1, d // 2 - 1, face=E_, outside=(w, 1, d // 2 - 1), inside=(w - 2, 1, d // 2 - 1))
        bp.phase = PH_INTERIOR
        plan = self.plan_for(1, 1, w - 2, d - 2, [(self.door_x, 1), (w - 2, d // 2 - 1)])
        plan.mark(self.door_x, 2, "res")
        for z in range(d // 2 - 1, d // 2 + 1):
            plan.mark(w - 2, z, "res")
        stations = list(self.spec.get("stations") or ["tinker_bench", "smithing_anvil", "glass_furnace"])
        self.stations_into(plan, 1, 1, w - 2, d - 2, 0, stations)
        self.unplaced += stations
        # machinery islands down the middle (each checked for connectivity)
        for x in range(3, w - 3, 4):
            for z in (d // 2 - 2, d // 2 + 1):
                for blk in (b("boiler"), b("gear_block")):
                    if plan.free(x, z):
                        before = plan.reach()
                        if self._fits(plan, before, [(x, z)]):
                            self._put(plan, x, z, 1, blk)
                            bp.set(x, 2, z, b("pipe"), 0)
                            bp.anchor("machine", x, 1, z, block=blk)
                            break
        for i in range(4):
            self._place_item(plan, 1, 1, w - 2, d - 2, 0, b("crate"), kind="storage")
        for i in range(2):
            self._place_item(plan, 1, 1, w - 2, d - 2, 0, b("barrel"), kind="storage")
        # lamps on the ceiling
        for x in range(2, w - 2, 4):
            for z in range(2, d - 2, 4):
                bp.set(x, top, z, b("lamp_block") if self.tech > 0.5 else b("lantern"))
        # smokestacks
        bp.phase = PH_FURNISH
        for sxx in (2, w - 3):
            for yy in range(top + 1, top + 12):
                bp.set(sxx, yy, d - 3, b("smokestack"))
        name = self.spec.get("name") or "Works"
        self.sign(self.door_x + 1, 3, -1, name)
        bp.room("factory_floor", 1, 1, w - 2, d - 2, 1, "staff", floor=0)
        return self.finish(floors=1, top=top, door=(self.door_x, 1, 0), storey_h=8)

    def _cathedral(self):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        wall = b("stone_bricks") if self.cult not in ("sun", "aurelian") else (b("sandstone_bricks") if self.cult == "sun" else b("marble"))
        if self.cult == "meridian":
            wall = B.CONCRETE["white"]
        top = self._shell(12, wall, roof=None, floor=b("marble_tiles") if self.tier >= 2 else b("stone_bricks"),
                          win=b("stained_glass"), win_rows=(3, 4, 5, 6, 7, 8), corner=b("column_marble") if self.tier >= 3 else wall,
                          buttress=True)
        self._gable(top, steep=True)
        self.door(self.door_x, 1, 0, N_, main=True, door=B.DOOR["dark"])
        # double doors
        if self.door_x + 1 < w - 1:
            bp.set(self.door_x + 1, 1, 0, B.DOOR["dark"], N_ | 8)
            bp.set(self.door_x + 1, 2, 0, B.DOOR["dark"], N_ | 8 | DOOR_UPPER)
        # rose window
        for (dx, dy) in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)):
            bp.set(self.door_x + dx, 8 + dy, 0, b("stained_glass"))
        bp.phase = PH_INTERIOR
        plan = self.plan_for(1, 1, w - 2, d - 2, [(self.door_x, 1)])
        aisle = self.door_x
        for z in range(1, d - 1):
            plan.mark(aisle, z, "res")
        # columns lining the nave
        for z in range(3, d - 4, 3):
            for x in (2, w - 3):
                if plan.free(x, z):
                    before = plan.reach()
                    if self._fits(plan, before, [(x, z)]):
                        self._put(plan, x, z, 1, b("column_marble") if self.tier >= 2 else wall)
                        bp.fill(x, 2, z, x, top - 1, z, b("column_marble") if self.tier >= 2 else wall)
        # altar at the back
        az = d - 3
        sid = B.STATIONS["holy_altar"]
        plan.mark(aisle, az, "free")
        self._put(plan, aisle, az, 1, sid, N_)
        plan.mark(aisle, az + 1, "res")
        bp.tile(aisle, 1, az, {"type": "station", "station": "holy_altar", "tier": 2, "owner": None, "inv": []})
        bp.anchor("station", aisle, 1, az, face=N_, block=sid, station="holy_altar", stand=(aisle, 1, az + 1))
        for ox in (-2, 2):
            if plan.free(aisle + ox, az):
                self._put(plan, aisle + ox, az, 1, b("candle"))
        for ox in (-1, 1):
            if plan.free(aisle + ox, az + 1):
                plan.mark(aisle + ox, az + 1, "res")
        # pews
        for z in range(3, az - 1, 2):
            for x in range(3, w - 3):
                if x == aisle or not plan.free(x, z):
                    continue
                before = plan.reach()
                if self._fits(plan, before, [(x, z)]):
                    self._put(plan, x, z, 1, b("pew"), S_)
                    bp.anchor("seat", x, 1, z, face=S_, block=b("pew"), worship=True)
        for z in range(2, d - 2, 4):
            if bp.get(aisle, top - 1, z) in (None, 0):
                bp.set(aisle, top - 1, z, b("lantern"))
        # bell tower over the entrance
        bp.phase = PH_FURNISH
        tx = 1
        for yy in range(top + 1, top + 10):
            for (x, z) in ((tx, 1), (tx + 2, 1), (tx, 3), (tx + 2, 3)):
                bp.set(x, yy, z, wall)
        bp.fill(tx, top + 10, 1, tx + 2, top + 10, 3, p["roof"])
        bp.set(tx + 1, top + 11, 2, b("gold_block") if self.tier >= 3 else p["roof"])
        bp.set(tx + 1, top + 8, 2, b("gold_block") if self.tier >= 2 else b("iron_block"))  # the bell
        self.sign(self.door_x - 2 if self.door_x - 2 > 0 else self.door_x + 2, 3, -1, self.spec.get("name") or "Cathedral")
        bp.room("nave", 1, 1, w - 2, d - 2, 1, "public", floor=0)
        return self.finish(floors=1, top=top, door=(self.door_x, 1, 0), storey_h=12)

    def _palace(self):
        """Throne hall with a gallery of noble chambers behind a corridor."""
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        wall = p["wall"] if self.tier >= 3 else b("stone_bricks")
        top = self._shell(8, wall, roof="gable" if self.cult not in ("sun", "meridian") else "flat",
                          floor=b("marble_tiles") if self.tier >= 3 else p["floor"], win_rows=(2, 3, 4, 5),
                          corner=b("column_marble") if self.cult in ("aurelian", "sun") else (p["corner"] or wall))
        self.door(self.door_x, 1, 0, N_, main=True, door=B.DOOR["dark"])
        bp.phase = PH_INTERIOR
        # private chambers in the back third
        zb = d - 1 - max(5, d // 3)
        for x in range(1, w - 1):
            for yy in range(1, top):
                bp.set(x, yy, zb, wall)
        plan = self.plan_for(1, 1, w - 2, zb - 1, [(self.door_x, 1)])
        aisle = self.door_x
        for z in range(1, zb):
            plan.mark(aisle, z, "res")
        # carpet runner
        for z in range(1, zb - 1):
            bp.set(aisle, 1, z, B.CARPET["red"])
        # the chamber doors are decided first and the hall floor in front of each is kept clear (a desk or a
        # guard post set against the back wall must never stand in front of a bedroom door)
        n = 2 if w >= 15 else 1
        cw = (w - 2 - (n - 1)) // n
        chambers = []
        x0 = 1
        for i in range(n):
            cx0, cx1 = x0, x0 + cw - 1 if i < n - 1 else w - 2
            dx = (cx0 + cx1) // 2
            if dx == aisle:
                dx += 1 if dx + 1 <= cx1 else -1
            chambers.append((cx0, cx1, dx))
            plan.mark(dx, zb - 1, "res")
            x0 = cx1 + 2
        # throne on a dais at the back of the hall
        tz = zb - 2
        plan.mark(aisle, tz, "free")
        self._put(plan, aisle, tz, 1, b("throne"), N_)
        bp.anchor("seat", aisle, 1, tz, face=N_, block=b("throne"), throne=True)
        plan.mark(aisle, tz - 1, "res")
        for ox in (-1, 1):
            if plan.free(aisle + ox, tz):
                plan.mark(aisle + ox, tz, "res")
        stations = ["noble_desk"]
        self.stations_into(plan, 1, 1, w - 2, zb - 1, 0, stations)
        self.unplaced += stations
        for z in range(2, zb - 2, 3):
            for x in (1, w - 2):
                if plan.free(x, z):
                    before = plan.reach()
                    if self._fits(plan, before, [(x, z)]):
                        self._put(plan, x, z, 1, b("column_marble") if self.cult in ("aurelian", "sun") else b("stone_bricks"))
                        bp.fill(x, 2, z, x, top - 1, z, b("column_marble") if self.cult in ("aurelian", "sun") else b("stone_bricks"))
                        bp.set(x + (1 if x == 1 else -1), 4, z, b("banner"), E_ if x == 1 else W_)
        guard = ["guard_post"]
        self.stations_into(plan, 1, 1, w - 2, zb - 1, 0, guard)
        for x in range(2, w - 2, 4):
            bp.set(x, top, (zb) // 2, b("lamp_block") if self.tech > 0.7 else b("lantern"))
        # chambers: doors from the hall into bedrooms
        for i, (cx0, cx1, dx) in enumerate(chambers):
            if i < n - 1:
                for z in range(zb + 1, d - 1):
                    for yy in range(1, top):
                        bp.set(cx1 + 1, yy, z, wall)
            self.door(dx, 1, zb, N_, door=B.DOOR["dark"])
            cplan = self.plan_for(cx0, zb + 1, cx1, d - 2, [(dx, zb + 1)])
            self._place_bed(cplan, cx0, zb + 1, cx1, d - 2, 0, "bedroom", owner_slot=i, bed=B.BED["purple"])
            self._place_item(cplan, cx0, zb + 1, cx1, d - 2, 0, b("wardrobe"), kind="wardrobe")
            self._place_item(cplan, cx0, zb + 1, cx1, d - 2, 0, b("chest"), kind="storage")
            self._place_item(cplan, cx0, zb + 1, cx1, d - 2, 0, b("painting"), kind="decor", need_stand=False)
            bp.room("bedroom", cx0, zb + 1, cx1, d - 2, 1, "private", floor=0)
            bp.set((cx0 + cx1) // 2, 3, (zb + 1 + d - 2) // 2, b("lantern"))
        bp.room("hall", 1, 1, w - 2, zb - 1, 1, "public", floor=0)
        self.sign(self.door_x + 2 if self.door_x + 2 < w - 1 else self.door_x - 2, 3, -1, self.spec.get("name") or "Palace")
        return self.finish(floors=1, top=top, door=(self.door_x, 1, 0), storey_h=8)

    def _longhall(self):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        top = self._shell(6, B.LOG["pine"] if self.tier < 3 else B.LOG["dark"], roof=None, floor=B.PLANKS["pine"],
                          win=0, win_rows=(), corner=B.LOG["dark"])
        self._gable(top, steep=True)
        self.door(self.door_x, 1, 0, N_, main=True, door=B.DOOR["dark"])
        bp.phase = PH_INTERIOR
        plan = self.plan_for(1, 1, w - 2, d - 2, [(self.door_x, 1)])
        aisle = self.door_x
        for z in range(1, d - 1):
            plan.mark(aisle, z, "res")
        # central hearth line (braziers) with walkways either side
        for z in range(3, d - 4, 3):
            if aisle - 1 >= 1 and plan.free(aisle - 1, z):
                pass
        for z in range(3, d - 4, 4):
            plan.mark(aisle, z, "free")
            before = plan.reach()
            if self._fits(plan, before, [(aisle, z)]):
                self._put(plan, aisle, z, 1, b("brazier"))
                bp.anchor("hearth", aisle, 1, z, block=b("brazier"))
            else:
                plan.mark(aisle, z, "res")
        # benches along the walls
        for z in range(2, d - 3):
            for x in (1, w - 2):
                if plan.free(x, z):
                    before = plan.reach()
                    if self._fits(plan, before, [(x, z)]):
                        self._put(plan, x, z, 1, b("bench"), E_ if x == 1 else W_)
                        bp.anchor("seat", x, 1, z, face=E_ if x == 1 else W_, block=b("bench"))
        tz = d - 2
        plan.mark(aisle, tz, "free")
        self._put(plan, aisle, tz, 1, b("throne"), N_)
        bp.anchor("seat", aisle, 1, tz, face=N_, block=b("throne"), throne=True)
        plan.mark(aisle, tz - 1, "res")
        for i in range(2):
            self._place_item(plan, 1, 1, w - 2, d - 2, 0, b("keg"), kind="keg")
        self._place_item(plan, 1, 1, w - 2, d - 2, 0, b("banner"), kind="decor", need_stand=False)
        stations = list(self.spec.get("stations") or ["tavern_bar"])
        self.stations_into(plan, 1, 1, w - 2, d - 2, 0, stations)
        self.unplaced += stations
        for z in range(2, d - 2, 4):
            bp.set(aisle, top - 1, z, b("lantern"))
        bp.room("hall", 1, 1, w - 2, d - 2, 1, "public", floor=0)
        self.sign(self.door_x + 1, 3, -1, self.spec.get("name") or "Longhall")
        return self.finish(floors=1, top=top, door=(self.door_x, 1, 0), storey_h=6)

    def _market_hall(self):
        """Roofed market with a ring of stalls; each stall is a profession station with its own owner."""
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        if self.door_x % 4 == 0:
            self.door_x += 2 if self.door_x + 2 < w - 1 else -2
        top = 6
        bp.phase = PH_FOUND
        bp.air(0, 1, 0, w - 1, top + 10, d - 1)
        bp.fill(0, -1, 0, w - 1, -1, d - 1, p["found"])
        bp.fill(0, 0, 0, w - 1, 0, d - 1, b("cobble_road") if self.tech > 0.4 else b("stone_bricks"))
        pillar = p["corner"] or b("stone_bricks")
        bp.phase = PH_WALL
        for x in range(0, w, 4):
            for z in (0, d - 1):
                bp.fill(x, 1, z, x, top - 1, z, pillar)
        for z in range(0, d, 4):
            for x in (0, w - 1):
                bp.fill(x, 1, z, x, top - 1, z, pillar)
        for (x, z) in ((w - 1, 0), (0, d - 1), (w - 1, d - 1)):
            bp.fill(x, 1, z, x, top - 1, z, pillar)
        bp.phase = PH_ROOF
        bp.fill(0, top, 0, w - 1, top, d - 1, p["ceil"] if p["ceil"] != b("dirt") else B.PLANKS["oak"])
        self._gable(top)
        bp.phase = PH_INTERIOR
        plan = self.plan_for(0, 0, w - 1, d - 1, [(self.door_x, 1)])
        # pillar cells are walls
        for x in range(0, w):
            for z in range(0, d):
                v = bp.get(x, 1, z)
                if v not in (None, 0):
                    plan.mark(x, z, "wall")
        stalls = list(self.spec.get("stations") or ["grocer_stall", "butcher_block", "fishmonger_table", "florist_bench",
                                                    "cheese_press", "bakery_oven"])
        # stalls in two rows facing the central aisle
        rows = [d // 2 - 2, d // 2 + 1] if d >= 9 else [d // 2]
        placed = 0
        for zi, z in enumerate(rows):
            face = S_ if zi == 0 else N_
            for x in range(2, w - 2, 3):
                if not stalls:
                    break
                st = stalls[0]
                sid = B.STATIONS.get(st)
                vz = z - 1 if face == S_ else z + 1  # vendor stands behind the stall
                cz_ = z + 1 if face == S_ else z - 1  # customer in front
                if not (plan.free(x, z) and plan.walk(x, vz) and plan.walk(x, cz_)):
                    continue
                before = plan.reach()
                if not self._fits(plan, before, [(x, z)], (x, vz)):
                    continue
                self._put(plan, x, z, 1, sid, face)
                plan.mark(x, vz, "res")
                plan.mark(x, cz_, "res")
                bp.tile(x, 1, z, {"type": "station", "station": st, "tier": 1, "owner": None, "inv": []})
                bp.anchor("station", x, 1, z, face=face, block=sid, station=st, stand=(x, 1, vz), customer=(x, 1, cz_),
                          stall=True)
                bp.set(x, top - 1, z, b("lantern"))
                stalls.pop(0)
                placed += 1
        self.unplaced += stalls
        for i in range(2):
            self._place_item(plan, 0, 0, w - 1, d - 1, 0, b("barrel"), kind="storage")
        bp.anchor("door", self.door_x, 1, 0, face=N_, outside=(self.door_x, 1, -1), inside=(self.door_x, 1, 1), main=True,
                  open_air=True)
        bp.room("market", 0, 0, w - 1, d - 1, 1, "public", floor=0)
        self.sign(1, 3, -1, self.spec.get("name") or "Market Hall")
        return self.finish(floors=1, top=top, door=(self.door_x, 1, 0), storey_h=6, stalls=placed)

    def _warehouse(self):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        wall = b("bricks") if self.tier >= 2 else B.PLANKS["pine"]
        if self.cult in ("meridian", "iron", "ashen"):
            wall = b("metal_plate") if self.cult != "iron" else b("bricks")
        top = self._shell(6, wall, roof="gable" if self.cult not in ("meridian",) else "flat", win_rows=(4,))
        self.door(self.door_x, 1, 0, N_, main=True)
        bp.phase = PH_INTERIOR
        plan = self.plan_for(1, 1, w - 2, d - 2, [(self.door_x, 1)])
        plan.mark(self.door_x, 2, "res")
        for i in range(10):
            self._place_item(plan, 1, 1, w - 2, d - 2, 0, b("crate") if i % 3 else b("barrel"), kind="storage")
        for x in range(3, w - 3, 3):
            for z in range(3, d - 3, 3):
                if plan.free(x, z):
                    before = plan.reach()
                    if self._fits(plan, before, [(x, z)]):
                        self._put(plan, x, z, 1, b("crate"))
                        bp.set(x, 2, z, b("crate"))
        for x in range(2, w - 2, 4):
            bp.set(x, top - 1, d // 2, b("lantern"))
        bp.room("warehouse", 1, 1, w - 2, d - 2, 1, "staff", floor=0)
        return self.finish(floors=1, top=top, door=(self.door_x, 1, 0), storey_h=6)

    def _stables(self):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        top = self._shell(5, B.PLANKS["oak"] if self.tier < 3 else b("timber_frame"), roof="gable", floor=b("dirt"),
                          win=B.FENCE["oak"], win_rows=(2,))
        self.door(self.door_x, 1, 0, N_, main=True)
        bp.phase = PH_INTERIOR
        plan = self.plan_for(1, 1, w - 2, d - 2, [(self.door_x, 1)])
        plan.mark(self.door_x, 2, "res")
        stations = list(self.spec.get("stations") or ["trainer_post"])
        self.stations_into(plan, 1, 1, w - 2, d - 2, 0, stations)
        self.unplaced += stations
        for i in range(3):
            self._place_item(plan, 1, 1, w - 2, d - 2, 0, b("hay_bale"), need_stand=False)
        for i in range(2):
            self._place_item(plan, 1, 1, w - 2, d - 2, 0, b("trough"), kind="trough")
        bp.anchor("pen", w // 2, 1, d // 2)
        bp.room("stable", 1, 1, w - 2, d - 2, 1, "staff", floor=0)
        self.sign(self.door_x + 1, 3, -1, self.spec.get("name") or "Stables")
        return self.finish(floors=1, top=top, door=(self.door_x, 1, 0), storey_h=5)


# ---------------------------------------------------------------------------
class SpecialBuilder(MegaBase):
    """Mines, docks, windmills, lighthouses, deep halls."""

    def build(self):
        fn = {"mine": self._mine, "docks": self._docks, "windmill": self._windmill, "lighthouse": self._lighthouse,
              "deep_hall": self._deep_hall, "watermill": self._watermill, "crypt": self._crypt, "shrine": self._shrine,
              "watchtower": self._watchtower, "pagoda": self._pagoda}[self.kind]
        return fn()

    def _pagoda(self):
        """The Prefectures' landmark: a stone plinth, a shrine room on the ground floor and three to five storeys of
        lacquered posts, paper screens and kawara eaves that reach out and turn up at the corners, narrowing to a spire."""
        bp = self.bp
        w = d = self.w = self.d = 9
        bp.w = bp.d = 9
        self.door_x = 4
        red, dark, screen = b("lacquer_red"), B.PLANKS["dark"], b("paper_screen")
        tile, step = B.ROOF["kawara"], B.STAIRS["kawara"]
        storeys = 5 if self.tier >= 3 else (4 if self.tier >= 2 else 3)
        bp.phase = PH_FOUND
        bp.air(0, 1, 0, w - 1, 6 * storeys + 12, d - 1)
        bp.fill(0, -1, 0, w - 1, -1, d - 1, b("stone_bricks"))
        bp.fill(0, 0, 0, w - 1, 0, d - 1, b("polished_granite"))
        bp.fill(1, 0, 1, w - 2, 0, d - 2, b("tatami") if self.tier < 3 else b("parquet"))
        # the ground storey: walls of timber and screen between red posts, a door in front, 3 blocks of headroom
        bp.phase = PH_WALL
        for y in range(1, 4):
            for x in range(1, 8):
                for z in (1, 7):
                    bp.set(x, y, z, screen if (y in (2, 3) and x not in (1, 7) and x % 2 == 0) else (red if x % 2 else dark))
            for z in range(1, 8):
                for x in (1, 7):
                    bp.set(x, y, z, screen if (y in (2, 3) and z not in (1, 7) and z % 2 == 0) else (red if z % 2 else dark))
        for (x, z) in ((1, 1), (7, 1), (1, 7), (7, 7)):
            bp.fill(x, 1, z, x, 3, z, red)
        bp.fill(1, 4, 1, 7, 4, 7, dark)
        bp.phase = PH_OPEN
        self.door(4, 1, 1, N_, main=True)
        bp.phase = PH_ROOF
        lo, hi = 0, 8                  # the first eave reaches the edge of the plinth
        y = 4

        def eave(lo, hi, yy):
            for x in range(lo, hi + 1):
                bp.set(x, yy, lo, step, S_)
                bp.set(x, yy, hi, step, N_)
            for z in range(lo + 1, hi):
                bp.set(lo, yy, z, step, E_)
                bp.set(hi, yy, z, step, W_)
            for (cx, cz, f) in ((lo, lo, S_), (hi, lo, S_), (lo, hi, N_), (hi, hi, N_)):
                bp.set(cx, yy, cz, tile)
                bp.set(cx, yy + 1, cz, step, f)
            for x in range(lo + 1, hi):
                for z in range(lo + 1, hi):
                    if bp.get(x, yy, z) in (None, 0):
                        bp.set(x, yy, z, tile)
        eave(lo, hi, y)
        # the upper storeys narrow: 5x5 walls with 7x7 eaves, then 3x3 with 5x5 eaves
        for k in range(1, storeys):
            inset = 2 if k < storeys - 1 else 3
            a, c = inset, 8 - inset
            y0 = y + 1
            for yy in range(y0, y0 + 3):
                for x in range(a, c + 1):
                    for z in (a, c):
                        bp.set(x, yy, z, screen if (yy > y0 and a < x < c) else red)
                for z in range(a, c + 1):
                    for x in (a, c):
                        bp.set(x, yy, z, screen if (yy > y0 and a < z < c) else red)
            # a railing round the balcony this storey stands on
            for x in range(a - 1, c + 2):
                for z in (a - 1, c + 1):
                    if bp.get(x, y0, z) in (None, 0):
                        bp.set(x, y0, z, B.FENCE["dark"])
            for z in range(a, c + 1):
                for x in (a - 1, c + 1):
                    if bp.get(x, y0, z) in (None, 0):
                        bp.set(x, y0, z, B.FENCE["dark"])
            y = y0 + 3
            eave(a - 1, c + 1, y)
        # the spire: a gilded finial on a mast of rings
        for yy in range(y + 1, y + 5):
            bp.set(4, yy, 4, b("iron_bars") if yy < y + 4 else b("gold_block"))
        bp.set(4, y + 1, 4, b("gold_block") if self.tier >= 2 else tile)
        # inside: an altar under paper lanterns, candles, a place to kneel
        bp.phase = PH_FURNISH
        bp.set(4, 1, 6, b("altar"), N_)
        bp.anchor("altar", 4, 1, 6, face=N_, stand=(4, 1, 5))
        for x in (2, 6):
            bp.set(x, 1, 6, b("candle"))
        bp.set(4, 3, 4, b("paper_lantern"))
        for (x, z) in ((2, 3), (6, 3)):
            bp.set(x, 1, z, b("potted_plant"))
        bp.anchor("kneel", 4, 1, 4, face=S_, worship=True)
        bp.room("shrine", 2, 2, 6, 6, 1, "public")
        name = self.spec.get("name")
        if name:
            self.sign(3, 3, 0, name)
        return self.finish(top=y + 5, door=(4, 1, 1), storey_h=4)

    def _crypt(self):
        """Mausoleum over a two-level descent into a burial hall where the dead rest (and sometimes rise)."""
        bp = self.bp
        p = self.p
        w, d = 7, 7
        self.w, self.d = w, d
        bp.w, bp.d = w, d
        wall = b("stone_bricks") if self.rng.random() < 0.6 else b("mossy_stone_bricks")
        self._small_shell(w, d, 5, wall, b("stone_bricks"))
        bp.phase = PH_ROOF
        bp.fill(1, 6, 1, w - 2, 6, d - 2, wall)
        bp.set(3, 7, 3, b("statue"), N_)
        self.door(3, 1, 0, N_, main=True, door=B.DOOR["iron"])
        sx, sz = 1, 3
        levels = 2
        bottom = -levels * STOREY
        bp.phase = PH_INTERIOR
        for k in range(levels):
            f = bottom + k * STOREY
            for x in range(sx - 1, sx + 5):
                for z in range(sz - 1, sz + 3):
                    for y in range(f, f + 4):
                        bp.set(x, y, z, b("stone_bricks"))
        for k in range(levels):
            f = bottom + k * STOREY
            for z in (sz, sz + 1):
                for y in range(f + 1, f + 4):
                    bp.clear(sx, y, z)
        for k in range(levels):
            stair_flight(bp, sx, sz, bottom + k * STOREY, B.STAIRS["stone"], b("stone_bricks"))
        for (x, z) in ((sx + 1, sz - 1), (sx + 2, sz - 1), (sx + 3, sz - 1), (sx + 1, sz + 2), (sx + 2, sz + 2),
                       (sx + 3, sz + 2), (sx + 1, sz), (sx + 4, sz), (sx + 4, sz + 1)):
            if 1 <= x <= w - 2:
                bp.set(x, 1, z, b("iron_bars"))
        f = bottom
        hx0, hx1, hz0, hz1 = -9, sx - 1, -2, 9
        for x in range(hx0, hx1 + 1):
            for z in range(hz0, hz1 + 1):
                bp.set(x, f, z, b("stone_bricks") if (x + z) % 3 else b("cracked_stone_bricks"))
                for y in range(f + 1, f + 4):
                    bp.clear(x, y, z)
                bp.set(x, f + 4, z, b("stone_bricks"))
        for z in (sz, sz + 1):
            for y in range(f + 1, f + 4):
                bp.clear(sx, y, z)
        plan = Plan(w, d)
        for x in range(hx0, hx1 + 1):
            for z in range(hz0, hz1 + 1):
                plan.mark(x, z, "free")
        plan.mark(hx1, sz + 1, "res")
        plan.entries = [(hx1, sz + 1)]
        names = list(self.spec.get("graves") or [])
        rng = self.rng
        n = 0
        for z in range(hz0, hz1 + 1, 2):
            for x in (hx0, hx0 + 1):
                if plan.free(x, z):
                    before = plan.reach()
                    chest = (x + z) % 4 == 0
                    if self._fits(plan, before, [(x, z)], (x + 1, z) if chest else None):
                        self._put(plan, x, z, f + 1, b("chest") if chest else b("gravestone"), E_)
                        if chest:
                            plan.mark(x + 1, z, "res")      # the spot in front of the chest stays clear
                            bp.anchor("storage", x, f + 1, z, block=b("chest"), loot="crypt", stand=(x + 1, f + 1, z))
                            bp.tile(x, f + 1, z, {"type": "chest", "loot": "crypt", "inv": []})
                        else:
                            text = names.pop(0) if names else rng.choice(["Unnamed", "Here lies a stranger", "Rest uneasy"])
                            bp.tile(x, f + 1, z, {"type": "grave", "text": text})
                        n += 1
        for x in range(hx0 + 2, hx1, 3):
            bp.set(x, f + 3, (hz0 + hz1) // 2, b("lantern"))
        for i in range(6):
            x, z = rng.randint(hx0 + 2, hx1 - 1), rng.randint(hz0, hz1)
            if plan.free(x, z) and bp.get(x, f + 1, z) in (None, 0) and self._fits(plan, plan.reach(), [(x, z)]):
                bp.set(x, f + 1, z, b("bone_block") if rng.random() < 0.3 else b("candle"))
                plan.mark(x, z, "used")
        bp.anchor("haunt", (hx0 + hx1) // 2, f + 1, (hz0 + hz1) // 2, undead=True)
        bp.anchor("stairs", sx, 1, sz + 1, face=E_, stand=(sx, 1, sz + 1), floor=0, kind2="descent", down=True)
        bp.room("crypt", hx0, hz0, hx1, hz1, f + 1, "public", floor=-levels)
        return self.finish(floors=1, top=7, door=(3, 1, 0), storey_h=STOREY, depth=levels)

    def _shrine(self):
        """A ring of standing stones around an altar."""
        bp = self.bp
        w, d = self.w, self.d
        rng = self.rng
        bp.phase = PH_FLOOR
        bp.air(0, 1, 0, w - 1, 6, d - 1)
        cx, cz = w // 2, d // 2
        r = min(w, d) // 2 - 1
        for x in range(w):
            for z in range(d):
                if (x - cx) ** 2 + (z - cz) ** 2 <= r * r:
                    bp.set(x, 0, z, b("gravel") if (x + z) % 3 else b("mossy_cobblestone"))
        for a in range(0, 360, 45):
            x = cx + int(round(r * math.cos(math.radians(a))))
            z = cz + int(round(r * math.sin(math.radians(a))))
            hgt = rng.randint(2, 3)
            for y in range(1, hgt + 1):
                bp.set(x, y, z, b("mossy_stone_bricks") if rng.random() < 0.4 else b("stone_bricks"))
        bp.set(cx, 1, cz, b("altar"))
        bp.set(cx, 2, cz, b("candle"))
        bp.anchor("altar", cx, 1, cz, stand=(cx, 1, cz - 1), block=b("altar"), shrine=True)
        bp.anchor("door", cx, 1, 0, face=N_, outside=(cx, 1, -1), inside=(cx, 1, 1), main=True, open_air=True)
        bp.room("shrine", 0, 0, w - 1, d - 1, 1, "public", floor=0)
        return self.finish(floors=1, top=4, door=(cx, 1, 0), storey_h=4)

    def _watchtower(self):
        """Three-storey lookout with a crenellated top, reachable by the shared switchback stairwell."""
        bp = self.bp
        p = self.p
        w, d = 7, 7
        self.w, self.d = w, d
        bp.w, bp.d = w, d
        floors = 3
        wall = b("cobblestone") if self.cult not in ("hearth", "verdant") else B.PLANKS["oak"]
        top = floors * STOREY
        bp.phase = PH_FOUND
        bp.air(0, 1, 0, w - 1, top + 4, d - 1)
        bp.fill(0, -1, 0, w - 1, -1, d - 1, b("cobblestone"))
        for k in range(floors + 1):
            bp.fill(0, k * STOREY, 0, w - 1, k * STOREY, d - 1, B.PLANKS["oak"] if k else b("cobblestone"))
        bp.phase = PH_WALL
        for k in range(floors):
            box_walls(bp, 0, k * STOREY + 1, 0, w - 1, k * STOREY + 3, d - 1, wall)
            bp.set(0, k * STOREY + 2, 1, B.FENCE["oak"])
            bp.set(w - 1, k * STOREY + 2, 1, B.FENCE["oak"])
        for x in range(w):
            for z in (0, d - 1):
                if x % 2 == 0:
                    bp.set(x, top + 1, z, wall)
        for z in range(d):
            for x in (0, w - 1):
                if z % 2 == 0:
                    bp.set(x, top + 1, z, wall)
        self.door(3, 1, 0, N_, main=True)
        bp.phase = PH_INTERIOR
        sx, sz = 1, 3
        for k in range(floors):
            stair_flight(bp, sx, sz, k * STOREY, B.STAIRS["oak"], B.PLANKS["oak"])
            for x in range(sx + 1, sx + 5):
                if x <= w - 2:
                    for yy in range(k * STOREY + 1, k * STOREY + 4):
                        bp.set(x, yy, sz - 1, wall)
                        bp.set(x, yy, sz + 2, wall)
            for z in (sz, sz + 1):
                for yy in range(k * STOREY + 1, k * STOREY + 4):
                    bp.set(sx + 4, yy, z, wall)
        # the last flight reaches the roof deck; rail the opening there
        for (x, z) in ((sx + 1, sz), (sx + 1, sz - 1), (sx + 2, sz - 1), (sx + 3, sz - 1), (sx + 4, sz), (sx + 4, sz + 1),
                       (sx + 2, sz + 2), (sx + 3, sz + 2)):
            if 1 <= x <= w - 2 and 1 <= z <= d - 2:
                bp.set(x, top + 1, z, B.FENCE["oak"])
        plan = self.plan_for(1, 1, w - 2, d - 2, [(3, 1)])
        for x in range(sx + 1, sx + 5):
            for z in (sz - 1, sz, sz + 1, sz + 2):
                if 1 <= x <= w - 2 and 1 <= z <= d - 2:
                    plan.mark(x, z, "wall")
        plan.mark(sx, sz, "res")
        plan.mark(sx, sz + 1, "res")
        self._place_item(plan, 1, 1, w - 2, d - 2, 0, b("chest"), kind="storage")
        bp.set(5, 3, 1, b("lantern"))
        bp.anchor("lookout", 3, top + 1, 1, stand=(3, top + 1, 1))
        bp.anchor("stairs", sx + 1, 1, sz, face=E_, stand=(sx, 1, sz), floor=0, kind2="stairwell", floors=floors + 1)
        bp.room("tower", 1, 1, w - 2, d - 2, 1, "public", floor=0)
        return self.finish(floors=floors, top=top + 1, door=(3, 1, 0), storey_h=STOREY)

    def _small_shell(self, w, d, h, wall, floor, roof=True):
        bp = self.bp
        p = self.p
        bp.phase = PH_FOUND
        bp.air(0, 1, 0, w - 1, h + 6, d - 1)
        bp.fill(0, -1, 0, w - 1, -1, d - 1, p["found"])
        bp.fill(0, 0, 0, w - 1, 0, d - 1, floor)
        bp.phase = PH_WALL
        box_walls(bp, 0, 1, 0, w - 1, h - 1, d - 1, wall)
        if roof:
            bp.phase = PH_ROOF
            bp.fill(0, h, 0, w - 1, h, d - 1, p["roof"])

    def _mine(self):
        """Headframe house over a switchback shaft down to ore tunnels (blueprint y < 0 is underground)."""
        bp = self.bp
        p = self.p
        w, d = 9, 9
        self.w, self.d = w, d
        bp.w, bp.d = w, d
        depth_floors = int(self.spec.get("depth", 5))
        wall = B.PLANKS["pine"] if self.tier < 3 else b("stone_bricks")
        self._small_shell(w, d, 5, wall, b("stone_bricks"))
        self.door_x = 4
        self.door(4, 1, 0, N_, main=True)
        bp.phase = PH_ROOF
        for yy in range(6, 12):
            for (x, z) in ((2, 2), (6, 2), (2, 6), (6, 6)):
                bp.set(x, yy, z, B.LOG["dark"])
        bp.fill(2, 12, 2, 6, 12, 6, B.PLANKS["dark"])
        bp.set(4, 13, 4, b("gear_block"))
        # shaft going down: stairwell sx=1, sz=4 (rows 4,5) from the bottom level up to the surface floor
        sx, sz = 2, 4
        bottom = -depth_floors * STOREY
        bp.phase = PH_INTERIOR
        # carve the shaft column region and its walls underground
        # solid lining for every level first, then open the access columns, then the flights
        for k in range(depth_floors):
            f = bottom + k * STOREY
            for x in range(sx - 1, sx + 5):
                for z in range(sz - 1, sz + 3):
                    for y in range(f, f + 4):
                        bp.set(x, y, z, b("stone_bricks"))
        for k in range(depth_floors):
            f = bottom + k * STOREY
            for z in (sz, sz + 1):
                for y in range(f + 1, f + 4):
                    bp.clear(sx, y, z)
        for k in range(depth_floors):
            f = bottom + k * STOREY
            stair_flight(bp, sx, sz, f, B.STAIRS["cobble"], b("cobblestone"))
            bp.set(sx, f + 3, sz + 1, b("lantern"))
        # surface floor openings above the last flight are produced by the flight itself (slab at 0)
        # rail around the shaft opening on the surface floor
        bp.set(sx + 1, 1, sz - 1, B.FENCE["oak"])
        bp.set(sx + 2, 1, sz - 1, B.FENCE["oak"])
        bp.set(sx + 3, 1, sz - 1, B.FENCE["oak"])
        bp.set(sx + 4, 1, sz, B.FENCE["oak"])
        bp.set(sx + 4, 1, sz + 1, B.FENCE["oak"])
        bp.set(sx + 1, 1, sz + 2, B.FENCE["oak"])
        bp.set(sx + 2, 1, sz + 2, B.FENCE["oak"])
        bp.set(sx + 3, 1, sz + 2, B.FENCE["oak"])
        bp.set(sx + 1, 1, sz, B.FENCE["oak"])
        bp.anchor("stairs", sx, 1, sz + 1, face=E_, stand=(sx, 1, sz + 1), floor=0, kind2="mine_shaft", down=True)
        # tunnels at the bottom level radiating out, with exposed ore
        f = bottom
        rng = self.rng
        ores = [b("coal_ore"), b("iron_ore"), b("copper_ore"), b("tin_ore"), b("gold_ore"), b("silver_ore"), b("gem_ore"),
                b("saltpeter_ore"), b("sulfur_ore")]
        # landing room at the bottom (west of the shaft access)
        for x in range(-6, sx + 1):
            for z in range(sz - 2, sz + 4):
                bp.set(x, f, z, b("cobblestone"))
                for y in range(f + 1, f + 4):
                    bp.clear(x, y, z)
        tunnels = []
        for (dx, dz, length) in ((-1, 0, 18), (0, -1, 14), (0, 1, 14)):
            ox, oz = (-6, sz) if dx else (-3, sz - 2 if dz < 0 else sz + 3)
            for i in range(length):
                tx, tz = ox + dx * i, oz + dz * i
                for (wx, wz) in ((tx, tz), (tx + (0 if dx else 1), tz + (1 if dx else 0))):
                    bp.set(wx, f, wz, b("cobblestone"))
                    for y in range(f + 1, f + 4):
                        bp.clear(wx, y, wz)
                if i % 4 == 2:
                    bp.set(tx, f + 3, tz, b("lantern"))
                # ore veins in the tunnel walls
                if rng.random() < 0.45:
                    ore = rng.choice(ores[:6] if self.tech < 0.6 else ores)
                    if dx:
                        bp.set(tx, f + 1 + rng.randint(0, 2), tz - 1, ore)
                        bp.set(tx, f + 1 + rng.randint(0, 2), tz + 2, ore)
                    else:
                        bp.set(tx - 1, f + 1 + rng.randint(0, 2), tz, ore)
                        bp.set(tx + 2, f + 1 + rng.randint(0, 2), tz, ore)
            tunnels.append((ox, oz, dx, dz, length))
        plan = self.plan_for(-6, sz - 2, sx - 1, sz + 3, [(sx - 1, sz + 1)])
        stations = list(self.spec.get("stations") or ["mine_cart"])
        self.stations_into(plan, -6, sz - 2, sx - 1, sz + 3, f, stations)
        self.unplaced += stations
        self._place_item(plan, -6, sz - 2, sx - 1, sz + 3, f, b("chest"), kind="storage")
        bp.set(-3, f + 3, sz, b("lantern"))
        bp.anchor("mine_face", -6 - 17, f + 1, sz, tunnels=len(tunnels))
        bp.room("mine", -6, sz - 2, sx - 1, sz + 3, f + 1, "staff", floor=-depth_floors)
        # surface room
        splan = self.plan_for(1, 1, w - 2, d - 2, [(4, 1)])
        for x in range(sx, sx + 5):
            for z in range(sz - 1, sz + 3):
                splan.mark(x, z, "wall")
        splan.mark(sx, sz + 1, "res")
        splan.mark(sx, sz, "res")
        self._place_item(splan, 1, 1, w - 2, d - 2, 0, b("chest"), kind="storage")
        bp.set(6, 3, 2, b("lantern"))
        self.sign(5, 3, -1, self.spec.get("name") or "Mine")
        bp.room("minehead", 1, 1, w - 2, d - 2, 1, "staff", floor=0)
        return self.finish(floors=1, top=13, door=(4, 1, 0), storey_h=STOREY, depth=depth_floors)

    def _docks(self):
        """A pier running north from the plot (the front faces the water)."""
        bp = self.bp
        p = self.p
        w = 5
        length = int(self.spec.get("length", 16))
        self.w, self.d = w, 4
        bp.w, bp.d = w, 4
        deck = B.PLANKS["oak"] if self.cult != "meridian" else B.CONCRETE["gray"]
        bp.phase = PH_FOUND
        # boathouse on land (local z 0..3)
        bp.fill(0, 0, 0, w - 1, 0, 3, deck)
        bp.air(0, 1, -length, w - 1, 4, 3)
        # pier extends to negative z (in front of the building)
        for z in range(-length, 0):
            for x in range(1, w - 1):
                bp.set(x, 0, z, deck)
            if z % 4 == 0:
                for x in (1, w - 2):
                    bp.fill(x, -8, z, x, -1, z, B.LOG["oak"])
                    bp.set(x, 1, z, B.FENCE["oak"])
                    if z % 8 == 0:
                        bp.set(x, 2, z, b("lantern"))
        plan = Plan(w, 4)
        for x in range(1, w - 1):
            for z in range(-length, 4):
                plan.mark(x, z, "free")
        plan.entries = [(w // 2, 3)]
        stations = list(self.spec.get("stations") or ["fishing_dock"])
        # station at the end of the pier, vendor/fisher stands just behind it
        ez = -length
        st = stations.pop(0)
        sid = B.STATIONS[st]
        self._put(plan, w // 2, ez, 1, sid, N_)
        bp.tile(w // 2, 1, ez, {"type": "station", "station": st, "tier": 1, "owner": None, "inv": []})
        bp.anchor("station", w // 2, 1, ez, face=N_, block=sid, station=st, stand=(w // 2, 1, ez + 1))
        plan.mark(w // 2, ez + 1, "res")
        for st in stations:
            self.unplaced.append(st)
        for i in range(2):
            x = 1 if i == 0 else w - 2
            if plan.free(x, ez + 3):
                self._put(plan, x, ez + 3, 1, b("barrel"))
                bp.anchor("storage", x, 1, ez + 3, block=b("barrel"), stand=(w // 2, 1, ez + 3))
        bp.anchor("door", w // 2, 1, 3, face=S_, outside=(w // 2, 1, 4), inside=(w // 2, 1, 2), main=True, open_air=True)
        bp.anchor("fishing_spot", w // 2, 1, ez, water=True)
        bp.room("pier", 1, -length, w - 2, 3, 1, "public", floor=0)
        return self.finish(floors=1, top=4, door=(w // 2, 1, 3), storey_h=4, pier_length=length)

    def _windmill(self):
        bp = self.bp
        p = self.p
        w, d = 7, 7
        self.w, self.d = w, d
        bp.w, bp.d = w, d
        wall = b("stone_bricks") if self.tier >= 2 else b("cobblestone")
        if self.cult in ("hearth", "aurelian"):
            wall = b("plaster_white") if self.tier >= 2 else b("timber_frame")
        h = 12
        bp.phase = PH_FOUND
        bp.air(0, 1, 0, w - 1, h + 8, d - 1)
        bp.fill(0, -1, 0, w - 1, -1, d - 1, p["found"])
        bp.fill(0, 0, 0, w - 1, 0, d - 1, B.PLANKS["oak"])
        bp.phase = PH_WALL
        box_walls(bp, 0, 1, 0, w - 1, h - 1, d - 1, wall)
        bp.fill(0, 4, 0, w - 1, 4, d - 1, B.PLANKS["oak"])
        bp.fill(1, 4, 1, w - 2, 4, d - 2, B.PLANKS["oak"])
        bp.fill(0, 8, 0, w - 1, 8, d - 1, B.PLANKS["oak"])
        bp.phase = PH_ROOF
        for i in range(4):
            bp.fill(i, h + i, i, w - 1 - i, h + i, d - 1 - i, b("thatch") if self.cult == "hearth" else p["roof"])
            if w - 1 - 2 * i <= 1:
                break
        bp.phase = PH_OPEN
        self.door(3, 1, 0, N_, main=True)
        for y in (2, 6):
            bp.set(0, y, 3, p["window"] or b("glass"))
            bp.set(w - 1, y, 3, p["window"] or b("glass"))
        # sails on the front: a cross centred above the door
        cy = 8
        for i in range(-5, 6):
            if i == 0:
                continue
            bp.set(3 + i, cy, -1, b("windmill_sail"))
            bp.set(3, cy + i, -1, b("windmill_sail"))
        bp.set(3, cy, -1, b("gear_block"))
        bp.anchor("windmill_hub", 3, cy, -1, axis="z")
        bp.phase = PH_INTERIOR
        # one switchback flight from the ground floor to the loft; the shaft is walled on both sides
        sx, sz = 1, 3
        stair_flight(bp, sx, sz, 0, B.STAIRS["oak"], B.PLANKS["oak"])
        for x in range(sx + 1, sx + 5):
            for y in (1, 2, 3):
                bp.set(x, y, sz - 1, B.PLANKS["oak"])
                bp.set(x, y, sz + 2, B.PLANKS["oak"])
        for z in (sz, sz + 1):
            for y in (1, 2, 3):
                bp.set(sx + 4, y, z, B.PLANKS["oak"])
        # loft rails around the opening
        for x in (sx + 1, sx + 2, sx + 3):
            bp.set(x, 5, sz - 1, B.FENCE["oak"])
        bp.set(sx + 1, 5, sz, B.FENCE["oak"])
        bp.set(sx + 4, 5, sz, B.FENCE["oak"])
        bp.set(sx + 4, 5, sz + 1, B.FENCE["oak"])
        # ground floor: millstone
        plan = self.plan_for(1, 1, w - 2, d - 2, [(3, 1)])
        for x in range(sx + 1, sx + 5):
            for z in (sz - 1, sz, sz + 1, sz + 2):
                if 1 <= x <= w - 2 and 1 <= z <= d - 2:
                    plan.mark(x, z, "wall")
        plan.mark(sx, sz, "res")
        plan.mark(sx, sz + 1, "res")
        stations = list(self.spec.get("stations") or ["millstone"])
        self.stations_into(plan, 1, 1, w - 2, d - 2, 0, stations)
        self.unplaced += stations
        self._place_item(plan, 1, 1, w - 2, d - 2, 0, b("barrel"), kind="storage")
        bp.anchor("stairs", sx + 1, 1, sz, face=E_, stand=(sx, 1, sz), floor=0)
        # loft: grain storage
        uplan = self.plan_for(1, 1, w - 2, d - 2, [(sx, sz + 1)])
        for x in range(sx + 1, sx + 5):
            for z in (sz - 1, sz, sz + 1):
                if 1 <= x <= w - 2:
                    uplan.mark(x, z, "used")
        self._place_item(uplan, 1, 1, w - 2, d - 2, 4, b("chest"), kind="storage")
        for i in range(2):
            self._place_item(uplan, 1, 1, w - 2, d - 2, 4, b("hay_bale"), need_stand=False)
        bp.set(3, 3, 1, b("lantern"))
        bp.room("mill", 1, 1, w - 2, d - 2, 1, "staff", floor=0)
        bp.room("loft", 1, 1, w - 2, d - 2, 5, "staff", floor=1)
        return self.finish(floors=2, top=h, door=(3, 1, 0), storey_h=4)

    def _watermill(self):
        """A mill house with a waterwheel on its east side (placed next to running water)."""
        bp = self.bp
        p = self.p
        w, d = 9, 7
        self.w, self.d = w, d
        bp.w, bp.d = w, d
        self._small_shell(w, d, 5, p["wall"], B.PLANKS["oak"])
        bp.phase = PH_ROOF
        for i in range(4):
            bp.fill(-1, 5 + i, i - 1 + 0, w, 5 + i, d - i, p["roof"])
            if d - 2 * i <= 2:
                break
        self.door(4, 1, 0, N_, main=True)
        bp.set(0, 2, 3, p["window"] or b("glass"))
        # wheel: ring of paddles in the x = w plane
        cx, cy, r = 3, 2, 3
        for a in range(0, 360, 20):
            zz = int(round(cx + r * math.cos(math.radians(a))))
            yy = int(round(cy + r * math.sin(math.radians(a))))
            bp.set(w, yy, zz, b("waterwheel"))
        bp.set(w, cy, cx, b("gear_block"))
        bp.anchor("waterwheel_hub", w, cy, cx, axis="x")
        plan = self.plan_for(1, 1, w - 2, d - 2, [(4, 1)])
        stations = list(self.spec.get("stations") or ["millstone"])
        self.stations_into(plan, 1, 1, w - 2, d - 2, 0, stations)
        self.unplaced += stations
        self._place_item(plan, 1, 1, w - 2, d - 2, 0, b("barrel"), kind="storage")
        bp.set(4, 3, 3, b("lantern"))
        bp.room("mill", 1, 1, w - 2, d - 2, 1, "staff", floor=0)
        return self.finish(floors=1, top=9, door=(4, 1, 0), storey_h=5)

    def _lighthouse(self):
        bp = self.bp
        p = self.p
        w, d = 7, 7
        self.w, self.d = w, d
        bp.w, bp.d = w, d
        floors = 4
        wall_a = b("plaster_white")
        wall_b = B.WOOL["red"] if self.tier < 3 else b("concrete_red")
        top = floors * STOREY
        bp.phase = PH_FOUND
        bp.air(0, 1, 0, w - 1, top + 8, d - 1)
        bp.fill(0, -1, 0, w - 1, -1, d - 1, b("stone_bricks"))
        for k in range(floors + 1):
            bp.fill(0, k * STOREY, 0, w - 1, k * STOREY, d - 1, b("stone_bricks"))
        bp.phase = PH_WALL
        for k in range(floors):
            box_walls(bp, 0, k * STOREY + 1, 0, w - 1, k * STOREY + 3, d - 1, wall_a if k % 2 == 0 else wall_b)
            bp.set(0, k * STOREY + 2, 4, b("glass"))
            bp.set(w - 1, k * STOREY + 2, 4, b("glass"))
        self.door(3, 1, 0, N_, main=True)
        bp.phase = PH_INTERIOR
        sx, sz = 1, 3
        for k in range(floors - 1):
            stair_flight(bp, sx, sz, k * STOREY, B.STAIRS["stone"], b("stone_bricks"))
        for k in range(floors):
            for x in range(sx + 1, sx + 5):
                if x <= w - 2:
                    for yy in range(k * STOREY + 1, k * STOREY + 4):
                        bp.set(x, yy, sz - 1, b("stone_bricks"))
                        bp.set(x, yy, sz + 2, b("stone_bricks"))
            for z in (sz, sz + 1):
                for yy in range(k * STOREY + 1, k * STOREY + 4):
                    bp.set(sx + 4, yy, z, b("stone_bricks"))
        # top: lantern room
        yt = top
        bp.fill(1, yt + 1, 1, w - 2, yt + 3, d - 2, b("glass"))
        bp.air(2, yt + 1, 2, w - 3, yt + 3, d - 3)
        bp.fill(1, yt + 4, 1, w - 2, yt + 4, d - 2, p["roof"])
        bp.set(3, yt + 2, 3, b("lamp_block"))
        bp.set(sx + 1, (floors - 1) * STOREY + 1, sz, b("iron_bars"))
        bp.anchor("stairs", sx + 1, 1, sz, face=E_, stand=(sx, 1, sz), floor=0, kind2="stairwell", floors=floors)
        plan = self.plan_for(1, 1, w - 2, d - 2, [(3, 1)])
        for x in range(sx + 1, sx + 5):
            for z in (sz - 1, sz, sz + 1, sz + 2):
                if 1 <= x <= w - 2 and 1 <= z <= d - 2:
                    plan.mark(x, z, "wall")
        plan.mark(sx, sz, "res")
        plan.mark(sx, sz + 1, "res")
        self._place_item(plan, 1, 1, w - 2, d - 2, 0, b("chest"), kind="storage")
        self._place_bed(plan, 1, 1, w - 2, d - 2, 0, "bedroom", owner_slot=0)
        for k in range(floors):
            bp.set(3, k * STOREY + 3, 1, b("lantern"))
        bp.room("keeper", 1, 1, w - 2, d - 2, 1, "home", floor=0)
        return self.finish(floors=floors, top=yt + 4, door=(3, 1, 0), storey_h=STOREY)

    def _deep_hall(self):
        """Stone-culture hall carved under the mountain: a gatehouse with a stair down to a pillared hall."""
        bp = self.bp
        p = self.p
        w, d = 9, 9
        self.w, self.d = w, d
        bp.w, bp.d = w, d
        self._small_shell(w, d, 5, b("stone_bricks"), b("stone_bricks"))
        self.door(4, 1, 0, N_, main=True, door=B.DOOR["iron"])
        sx, sz = 2, 4
        levels = 2
        bottom = -levels * STOREY
        bp.phase = PH_INTERIOR
        for k in range(levels):
            f = bottom + k * STOREY
            for x in range(sx - 1, sx + 5):
                for z in range(sz - 1, sz + 3):
                    for y in range(f, f + 4):
                        bp.set(x, y, z, b("deepslate"))
        for k in range(levels):
            f = bottom + k * STOREY
            for z in (sz, sz + 1):
                for y in range(f + 1, f + 4):
                    bp.clear(sx, y, z)
        for k in range(levels):
            stair_flight(bp, sx, sz, bottom + k * STOREY, B.STAIRS["stone"], b("stone_bricks"))
        for (x, z) in ((sx + 1, sz - 1), (sx + 2, sz - 1), (sx + 3, sz - 1), (sx + 4, sz), (sx + 4, sz + 1),
                       (sx + 1, sz + 2), (sx + 2, sz + 2), (sx + 3, sz + 2), (sx + 1, sz)):
            bp.set(x, 1, z, b("iron_bars"))
        # the great hall below
        f = bottom
        hx0, hx1, hz0, hz1 = -14, sx - 1, -6, 14
        for x in range(hx0, hx1 + 1):
            for z in range(hz0, hz1 + 1):
                bp.set(x, f, z, b("polished_granite"))
                for y in range(f + 1, f + 6):
                    bp.clear(x, y, z)
                bp.set(x, f + 6, z, b("deepslate"))
        # keep the access column connected to the hall
        for z in (sz, sz + 1):
            for y in range(f + 1, f + 4):
                bp.clear(sx, y, z)
        for x in range(hx0 + 2, hx1, 4):
            for z in range(hz0 + 2, hz1, 4):
                bp.fill(x, f + 1, z, x, f + 5, z, b("polished_granite"))
                bp.set(x, f + 4, z + 1 if z + 1 <= hz1 else z - 1, b("lantern"))
        plan = Plan(w, d)
        for x in range(hx0, hx1 + 1):
            for z in range(hz0, hz1 + 1):
                plan.mark(x, z, "free")
        for x in range(hx0 + 2, hx1, 4):
            for z in range(hz0 + 2, hz1, 4):
                plan.mark(x, z, "wall")
        plan.mark(sx, sz, "res")
        plan.mark(sx, sz + 1, "res")
        plan.mark(hx1, sz + 1, "res")
        plan.entries = [(hx1, sz + 1)]
        stations = list(self.spec.get("stations") or ["smithing_anvil", "stonecutter", "jeweler_bench", "mine_cart"])
        self.stations_into(plan, hx0, hz0, hx1, hz1, f, stations)
        self.unplaced += stations
        tz = hz1 - 1
        tx = (hx0 + hx1) // 2
        if plan.free(tx, tz):
            self._put(plan, tx, tz, f + 1, b("throne"), N_)
            bp.anchor("seat", tx, f + 1, tz, face=N_, block=b("throne"), throne=True)
        for i in range(4):
            self._place_bed(plan, hx0, hz0, hx1, hz1, f, "barracks", owner_slot=i)
        for i in range(3):
            self._place_item(plan, hx0, hz0, hx1, hz1, f, b("chest"), kind="storage")
        self._place_center(plan, hx0, hz0, hx1, hz1, f, b("table"), kind="table", chairs=4)
        bp.room("deep_hall", hx0, hz0, hx1, hz1, f + 1, "public", floor=-levels)
        bp.anchor("stairs", sx, 1, sz + 1, face=E_, stand=(sx, 1, sz + 1), floor=0, kind2="descent", down=True)
        self.sign(5, 3, -1, self.spec.get("name") or "Deep Hall")
        return self.finish(floors=1, top=5, door=(4, 1, 0), storey_h=STOREY, depth=levels)


# ---------------------------------------------------------------------------
class OpenBuilder(MegaBase):
    """Open-air structures: plaza, graveyard, farm field, camp."""

    def build(self):
        return {"plaza": self._plaza, "graveyard": self._graveyard, "field": self._field, "camp": self._camp,
                "garden": self._garden}[self.kind]()

    def _plaza(self):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        pave = b("stone_bricks") if self.tier >= 2 else (b("cobblestone") if self.tier >= 1 else b("gravel"))
        if self.cult == "meridian":
            pave = b("sidewalk")
        if self.cult == "sun":
            pave = b("sandstone_bricks")
        bp.phase = PH_FLOOR
        bp.air(0, 1, 0, w - 1, 6, d - 1)
        for x in range(w):
            for z in range(d):
                bp.set(x, 0, z, pave if (x + z) % 7 else (b("polished_granite") if self.tier >= 2 else pave))
        cx, cz = w // 2, d // 2
        bp.phase = PH_FURNISH
        # cells people must still be able to walk to from the entrance: the way in and every stand
        keep = [(cx, 1)]
        # a fountain needs room; a small square keeps a well so its market stalls fit around it
        if self.tier >= 2 and min(w, d) >= 9:
            for x in range(cx - 1, cx + 2):
                for z in range(cz - 1, cz + 2):
                    bp.set(x, 1, z, b("fountain"))
            bp.anchor("water_source", cx, 1, cz - 1, stand=(cx, 1, cz - 2), block=b("fountain"))
            keep.append((cx, cz - 2))
        else:
            bp.set(cx, 1, cz, b("well"))
            bp.anchor("water_source", cx, 1, cz, stand=(cx, 1, cz - 1), block=b("well"))
            keep.append((cx, cz - 1))
        statue = self.spec.get("statue")
        if statue and w >= 9 and cz + 3 <= d - 2:
            bp.set(cx, 1, cz + 3, b("statue"), N_)
            bp.tile(cx, 1, cz + 3, {"type": "statue", "text": statue})
            bp.anchor("statue", cx, 1, cz + 3, text=statue, stand=(cx, 1, cz + 2))
            keep.append((cx, cz + 2))
        light = p["light_out"]
        for (x, z) in ((1, 1), (w - 2, 1), (1, d - 2), (w - 2, d - 2)):
            if light == b("street_lamp"):
                bp.set(x, 1, z, b("street_lamp"))
                bp.set(x, 2, z, b("street_lamp"))
                bp.set(x, 3, z, b("lantern"))
            else:
                bp.set(x, 1, z, B.FENCE["oak"])
                bp.set(x, 2, z, b("lantern") if self.tier >= 1 else b("torch"))
        stalls = list(self.spec.get("stations") or [])
        self._market_stalls(stalls, cx, keep)
        self.unplaced += stalls
        # benches facing into the square, where they close nobody's way
        start = (cx, 0)
        for (x, z, f) in ((1, cz, E_), (w - 2, cz, W_), (cx, d - 2, N_)):
            if (x, z) in keep or bp.get(x, 1, z) not in (None, 0):
                continue
            dx, dz = NEIGH[f]
            front = (x + dx, z + dz)
            seen = self._square_reach(start, ((x, z),))
            if front in seen and all(k in seen for k in keep):
                bp.set(x, 1, z, b("bench"), f)
                bp.anchor("seat", x, 1, z, face=f, block=b("bench"))
                keep.append(front)
        seen = self._square_reach(start)
        gather = next((c for c in ((cx, cz + 2), (cx, cz + 1), (cx, cz - 2), (cx, cz - 1), (cx, 1)) if c in seen), (cx, 1))
        bp.anchor("door", cx, 1, 0, face=N_, outside=(cx, 1, -1), inside=(cx, 1, 1), main=True, open_air=True)
        bp.anchor("gather", gather[0], 1, gather[1])
        bp.room("plaza", 0, 0, w - 1, d - 1, 1, "public", floor=0)
        return self.finish(floors=1, top=4, door=(cx, 1, 0), storey_h=4)

    def _square_reach(self, start, blocked=()):
        """Cells of an open square that can be walked to from `start` (nothing standing at y = 1)."""
        bp = self.bp
        w, d = self.w, self.d
        blocked = set(blocked)
        if start in blocked or bp.get(start[0], 1, start[1]) not in (None, 0):
            return set()
        seen = {start}
        dq = deque([start])
        while dq:
            x, z = dq.popleft()
            for dx, dz in NEIGH:
                n = (x + dx, z + dz)
                if n in seen or n in blocked or not (0 <= n[0] < w and 0 <= n[1] < d):
                    continue
                if bp.get(n[0], 1, n[1]) in (None, 0):
                    seen.add(n)
                    dq.append(n)
        return seen

    def _market_stalls(self, stalls, cx, keep):
        """Market stalls on an open square: a counter, the vendor behind it, customers in front and, where
        there is room, two posts carrying an awning.  Spots run in rows two cells in from the north and
        south edges, mirrored about the entrance aisle, then in columns along the sides, then in rows one
        cell in from the edge.  A stall is built only where the entrance, the well, the statue and every
        earlier stall can still be walked to; where its posts would close a way it stands without them.
        Placed stalls are removed from `stalls`; their stand and customer cells join `keep`."""
        if not stalls:
            return
        bp = self.bp
        w, d = self.w, self.d
        start = (cx, 0)
        cands = []

        def rows(lines):
            # outermost mirrored pairs first, north row before south row
            for x in range(2, cx, 4):
                for (z, f) in lines:
                    for sx in (x, w - 1 - x):
                        if sx != cx and (sx, z, f) not in cands:
                            cands.append((sx, z, f))
        rows(((2, S_), (d - 3, N_)))
        for z in range(5, d - 5, 4):
            for (x, f) in ((2, E_), (w - 3, W_)):
                cands.append((x, z, f))
        rows(((1, S_), (d - 2, N_)))

        def open_cell(c):
            return 0 <= c[0] < w and 0 <= c[1] < d and bp.get(c[0], 1, c[1]) in (None, 0) and c not in keep

        for (x, z, f) in cands:
            if not stalls:
                break
            dx, dz = NEIGH[f]
            cell, front, back = (x, z), (x + dx, z + dz), (x - dx, z - dz)
            # nothing is built on the square's axis: the way from the entrance to the well and the statue
            if x == cx or start in (front, back) or not all(open_cell(c) for c in (cell, front, back)):
                continue
            sides = [(x - 1, z), (x + 1, z)] if dx == 0 else [(x, z - 1), (x, z + 1)]
            options = ([sides] if all(open_cell(c) and c[0] != cx for c in sides) else []) + [[]]
            for posts in options:
                seen = self._square_reach(start, [cell] + posts)
                if front in seen and back in seen and all(k in seen for k in keep):
                    break
            else:
                continue
            st = stalls.pop(0)
            sid = B.STATIONS[st]
            bp.set(x, 1, z, sid, f)
            bp.tile(x, 1, z, {"type": "station", "station": st, "tier": 1, "owner": None, "inv": []})
            bp.anchor("station", x, 1, z, face=f, block=sid, station=st, stand=(back[0], 1, back[1]),
                      customer=(front[0], 1, front[1]), stall=True)
            for (px, pz) in posts:
                bp.set(px, 1, pz, B.FENCE["oak"])
                bp.set(px, 2, pz, B.FENCE["oak"])
            if posts:
                for (ax, az) in [cell] + posts:
                    bp.set(ax, 3, az, self.p["awning"])
            keep += [front, back]

    def _graveyard(self):
        bp = self.bp
        p = self.p
        w, d = self.w, self.d
        bp.phase = PH_FLOOR
        bp.air(0, 1, 0, w - 1, 5, d - 1)
        for x in range(w):
            for z in range(d):
                bp.set(x, 0, z, b("podzol") if (x * 7 + z * 3) % 5 else b("coarse_dirt"))
        fence = B.FENCE["dark"] if self.cult != "meridian" else b("iron_bars")
        for x in range(w):
            bp.set(x, 1, 0, fence)
            bp.set(x, 1, d - 1, fence)
        for z in range(d):
            bp.set(0, 1, z, fence)
            bp.set(w - 1, 1, z, fence)
        gx = w // 2
        bp.set(gx, 1, 0, b("fence_gate"), 0)
        for x in range(1, w - 1):
            bp.set(x, 0, 1, b("gravel"))
        for z in range(1, d - 1):
            bp.set(gx, 0, z, b("gravel"))
        names = list(self.spec.get("graves") or [])
        rng = self.rng
        bp.phase = PH_FURNISH
        for z in range(3, d - 1, 2):
            for x in range(1, w - 1):
                if x == gx:
                    continue
                if rng.random() < 0.8:
                    bp.set(x, 1, z, b("gravestone"), N_)
                    text = names.pop(0) if names else "Here lies one forgotten"
                    bp.tile(x, 1, z, {"type": "grave", "text": text})
                    bp.anchor("grave", x, 1, z, text=text, stand=(x, 1, z - 1))
        if w >= 9 and d >= 9:
            bp.set(1, 1, d - 2, B.LOG["dead"])
            bp.set(1, 2, d - 2, B.LOG["dead"])
            bp.set(1, 3, d - 2, B.LOG["dead"])
        bp.set(gx + 1, 1, 1, b("lantern") if self.tier >= 1 else b("torch"))
        bp.anchor("door", gx, 1, 0, face=N_, outside=(gx, 1, -1), inside=(gx, 1, 1), main=True, open_air=True)
        bp.anchor("haunt", w // 2, 1, d // 2)
        bp.room("graveyard", 1, 1, w - 2, d - 2, 1, "public", floor=0)
        return self.finish(floors=1, top=3, door=(gx, 1, 0), storey_h=4, graves=len([a for a in bp.anchors if a["kind"] == "grave"]))

    def _field(self):
        """Farm field: farmland rows with crops and irrigation channels every fifth row, fenced."""
        bp = self.bp
        w, d = self.w, self.d
        crop = self.spec.get("crop", "wheat")
        cid = B.CROPS.get(crop, B.CROPS["wheat"])
        rng = self.rng
        bp.phase = PH_FLOOR
        bp.air(0, 1, 0, w - 1, 3, d - 1)
        for x in range(w):
            for z in range(d):
                if x in (0, w - 1) or z in (0, d - 1):
                    bp.set(x, 0, z, b("path") if z == 0 else b("grass"))
                    continue
                if (z - 1) % 5 == 2:
                    bp.set(x, 0, z, b("water"))
                    bp.anchor("irrigation", x, 0, z) if x == 1 else None
                else:
                    bp.set(x, 0, z, b("farmland"))
                    stage = min(7, max(0, int(rng.random() * 8)))
                    bp.set(x, 1, z, cid, stage)
        fence = B.FENCE["oak"]
        for x in range(w):
            bp.set(x, 1, d - 1, fence)
        for z in range(1, d):
            bp.set(0, 1, z, fence)
            bp.set(w - 1, 1, z, fence)
        # scarecrow
        bp.set(w - 2, 1, d - 2, fence) if bp.get(w - 2, 0, d - 2) != b("water") else None
        if bp.get(w - 2, 0, d - 2) != b("water"):
            bp.set(w - 2, 2, d - 2, b("pumpkin"))
        bp.anchor("field", 1, 1, 1, x1=w - 2, z1=d - 2, crop=crop)
        bp.anchor("door", w // 2, 1, 0, face=N_, outside=(w // 2, 1, -1), inside=(w // 2, 1, 1), main=True, open_air=True)
        bp.room("field", 1, 1, w - 2, d - 2, 1, "public", floor=0)
        return self.finish(floors=1, top=2, door=(w // 2, 1, 0), storey_h=4, crop=crop)

    def _garden(self):
        """Flower garden with breedable flowers (tile entities carry genomes)."""
        bp = self.bp
        w, d = self.w, self.d
        rng = self.rng
        bp.phase = PH_FLOOR
        bp.air(0, 1, 0, w - 1, 3, d - 1)
        for x in range(w):
            for z in range(d):
                bp.set(x, 0, z, b("grass") if (x % 3 and z % 3) else b("path"))
        palette_genes = self.spec.get("flowers") or []
        n = 0
        for x in range(w):
            for z in range(d):
                if x % 3 and z % 3 and rng.random() < 0.8:
                    bp.set(x, 1, z, b("flower"))
                    g = palette_genes[n % len(palette_genes)] if palette_genes else None
                    bp.tile(x, 1, z, {"type": "flower", "genome": g})
                    n += 1
        bp.anchor("garden", 0, 1, 0, x1=w - 1, z1=d - 1)
        bp.anchor("door", w // 2, 1, 0, face=N_, outside=(w // 2, 1, -1), inside=(w // 2, 1, 0), main=True, open_air=True)
        bp.room("garden", 0, 0, w - 1, d - 1, 1, "public", floor=0)
        return self.finish(floors=1, top=2, door=(w // 2, 1, 0), storey_h=4)

    def _camp(self):
        """Ashen camp: tents of hide and scrap around a fire pit."""
        bp = self.bp
        w, d = self.w, self.d
        rng = self.rng
        bp.phase = PH_FLOOR
        bp.air(0, 1, 0, w - 1, 5, d - 1)
        for x in range(w):
            for z in range(d):
                bp.set(x, 0, z, b("coarse_dirt") if rng.random() < 0.7 else b("gravel"))
        cx, cz = w // 2, d // 2
        bp.set(cx, 1, cz, b("brazier"))
        bp.anchor("hearth", cx, 1, cz, block=b("brazier"))
        tents = []
        for (tx, tz, f) in ((1, 1, S_), (w - 6, 1, S_), (1, d - 6, N_), (w - 6, d - 6, N_)):
            if tx < 0 or tz < 0:
                continue
            old_age = self.spec.get("era") in ("ancient", "medieval", "renaissance")
            mat = rng.choice([B.WOOL["brown"], B.WOOL["gray"], B.WOOL["black"], b("rusted_iron")] if not old_age else
                             [B.WOOL["brown"], B.WOOL["white"], B.WOOL["brown"], B.WOOL["gray"]])
            # 5x5 tent: A-frame along x
            for i in range(3):
                for x in range(tx, tx + 5):
                    bp.set(x, 1 + i, tz + i, mat)
                    bp.set(x, 1 + i, tz + 4 - i, mat)
            for z in range(tz + 1, tz + 4):
                bp.set(tx, 1, z, mat)
                bp.set(tx, 2, z, mat) if z == tz + 2 else None
            # opening on the east end
            ex = tx + 4
            for z in range(tz + 1, tz + 4):
                bp.clear(ex, 1, z)
                bp.clear(ex, 2, z) if z == tz + 2 else None
            for x in range(tx + 1, tx + 4):
                for z in range(tz + 1, tz + 4):
                    bp.clear(x, 1, z)
                    if z == tz + 2:
                        bp.clear(x, 2, z)
            bx, bz = tx + 1, tz + 2
            bp.set(bx, 1, bz, B.BED["straw"], W_ | 4)
            bp.set(bx + 1, 1, bz, B.BED["straw"], W_)
            bp.anchor("bed", bx, 1, bz, face=W_, foot=(bx + 1, 1, bz), stand=(bx + 2, 1, bz), room="tent", slot=len(tents))
            self.beds_placed += 1
            tents.append((tx, tz))
            bp.anchor("door", ex, 1, tz + 2, face=E_, outside=(ex + 1, 1, tz + 2), inside=(ex - 1, 1, tz + 2),
                      main=len(tents) == 1, open_air=True)
        for (ox, oz) in ((2, 0), (-2, 0), (0, 2)):
            x, z = cx + ox, cz + oz
            if bp.get(x, 1, z) in (None, 0):
                bp.set(x, 1, z, b("crate"))
                bp.anchor("storage", x, 1, z, block=b("crate"), stand=(x, 1, z - 1 if oz == 0 else z + 1))
        old_age = self.spec.get("era") in ("ancient", "medieval", "renaissance")
        for x in range(w):
            for z in (0, d - 1):
                if rng.random() < 0.6:
                    if old_age:
                        bp.set(x, 1, z, B.FENCE["oak"] if rng.random() < 0.7 else b("barrel"))
                    else:
                        bp.set(x, 1, z, b("scrap_heap") if rng.random() < 0.5 else b("iron_bars"))
        bp.room("camp", 0, 0, w - 1, d - 1, 1, "public", floor=0)
        return self.finish(floors=1, top=4, door=(tents[0][0] + 4, 1, tents[0][1] + 2) if tents else (cx, 1, 0), storey_h=4)


TOWER_KINDS = {"apartment", "office", "bank_hq", "hotel", "hospital", "barracks"}
HALL_KINDS = {"factory", "cathedral", "palace", "longhall", "market_hall", "warehouse_big", "stables"}
SPECIAL_KINDS = {"mine", "docks", "windmill", "lighthouse", "deep_hall", "watermill", "crypt", "shrine", "watchtower", "pagoda"}
OPEN_KINDS = {"plaza", "graveyard", "field", "camp", "garden"}
MEGA_KINDS = TOWER_KINDS | HALL_KINDS | SPECIAL_KINDS | OPEN_KINDS


def build_mega(spec):
    kind = spec.get("kind")
    if kind in TOWER_KINDS:
        return TowerBuilder(spec).build()
    if kind in HALL_KINDS:
        return HallBuilder(spec).build()
    if kind in SPECIAL_KINDS:
        return SpecialBuilder(spec).build()
    if kind in OPEN_KINDS:
        return OpenBuilder(spec).build()
    raise ValueError("unknown megastructure kind %r" % kind)
