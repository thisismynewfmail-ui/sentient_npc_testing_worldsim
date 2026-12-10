"""Blueprints: buildings expressed in local coordinates.

A blueprint stores blocks in a local frame where the building's front (main
door) faces local north (-z).  Stamping rotates it into the world.  Every
block is tagged with a construction phase so NPC builders (or the background
simulation) can raise the structure in a believable order: site clearing,
foundation, floors, walls bottom-up, roof, openings, then furniture.

Anchors describe what the building *means* to NPCs: doors, beds, stations,
storage, counters with vendor/customer stand points, seats, rooms and their
privacy level.
"""
from ..world import blocks as B

PH_CLEAR, PH_FOUND, PH_FLOOR, PH_WALL, PH_UPPER, PH_ROOF, PH_OPEN, PH_INTERIOR, PH_FURNISH = range(9)

# Oriented shapes whose meta low bits hold a facing that must rotate
_FACING_SHAPES = {"stairs", "door", "bed", "chair", "pew", "sofa", "station", "ladder", "torch", "gravestone", "sign",
                  "painting", "banner", "bench", "signal"}
_AXIS_SHAPES = {"pipe"}


def rotate_meta(block_id, meta, rot):
    if rot == 0 or block_id <= 0:
        return meta
    shape = B.SHAPE[block_id]
    if shape in _FACING_SHAPES or B.IS_STATION[block_id] or B.FURNITURE[block_id] is not None:
        return (meta & ~3) | (((meta & 3) + rot) & 3)
    if shape in _AXIS_SHAPES or (block_id in B.LOG.values()):
        ax = meta & 3
        if rot & 1 and ax in (1, 2):
            ax = 3 - ax
        return (meta & ~3) | ax
    if shape == "gate":
        if rot & 1:
            return meta ^ 1
    return meta


def rotate_xz(x, z, w, d, rot):
    if rot == 0:
        return x, z
    if rot == 1:
        return d - 1 - z, x
    if rot == 2:
        return w - 1 - x, d - 1 - z
    return z, w - 1 - x


def rotate_dir(f, rot):
    return (f + rot) & 3


def substitutes(bid, subst):
    """The blocks a crew may have laid where the design wants `bid`: the design block itself, then its substitute, the
    substitute's own substitute when that ran out in its turn, and so on (subst {str(block): block}, a project's or the
    chunk generator's) - followed to the end, never round in a circle."""
    out = [bid]
    if not subst or not bid:
        return out
    cur = bid
    while True:
        nxt = subst.get(str(cur))
        if nxt is None:
            return out
        nxt = int(nxt or 0)
        if nxt in out:
            return out
        out.append(nxt)
        if not nxt:
            return out
        cur = nxt


def substituted(bid, subst):
    """The block the crew lays where the design wants `bid`, after every substitute (see substitutes)."""
    return substitutes(bid, subst)[-1]


class Blueprint:
    __slots__ = ("w", "d", "blocks", "tiles", "anchors", "rooms", "phase", "kind", "meta", "top", "_ordered", "floor_y", "was")

    def __init__(self, w, d, kind="building"):
        self.w = w
        self.d = d
        self.blocks = {}
        self.tiles = {}
        self.anchors = []
        self.rooms = []
        self.phase = PH_FOUND
        self.kind = kind
        self.meta = {}
        self.top = 0
        self._ordered = None
        self.floor_y = 0
        # cells whose construction phase generation 2's storey order changed: {cell: the phase they had before}
        # (the stairs go up with their storey now; projects started before keep the old phase order, see ordered)
        self.was = None

    # -- primitives -----------------------------------------------------
    def set(self, x, y, z, b, meta=0):
        self.blocks[(x, y, z)] = (b, meta, self.phase)
        if y > self.top:
            self.top = y
        self._ordered = None

    def setp(self, x, y, z, b, meta, phase):
        self.blocks[(x, y, z)] = (b, meta, phase)
        if y > self.top:
            self.top = y
        self._ordered = None

    def get(self, x, y, z):
        v = self.blocks.get((x, y, z))
        return v[0] if v else None

    def clear(self, x, y, z):
        self.blocks[(x, y, z)] = (0, 0, PH_CLEAR)

    def fill(self, x0, y0, z0, x1, y1, z1, b, meta=0):
        if x0 > x1:
            x0, x1 = x1, x0
        if y0 > y1:
            y0, y1 = y1, y0
        if z0 > z1:
            z0, z1 = z1, z0
        ph = self.phase
        bl = self.blocks
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                for z in range(z0, z1 + 1):
                    bl[(x, y, z)] = (b, meta, ph if b else PH_CLEAR)
        if y1 > self.top:
            self.top = y1
        self._ordered = None

    def fill_if_empty(self, x0, y0, z0, x1, y1, z1, b, meta=0):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                for z in range(z0, z1 + 1):
                    if (x, y, z) not in self.blocks or self.blocks[(x, y, z)][0] == 0:
                        self.set(x, y, z, b, meta)

    def walls(self, x0, y0, z0, x1, y1, z1, b, meta=0):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                self.set(x, y, z0, b, meta)
                self.set(x, y, z1, b, meta)
            for z in range(z0, z1 + 1):
                self.set(x0, y, z, b, meta)
                self.set(x1, y, z, b, meta)

    def air(self, x0, y0, z0, x1, y1, z1):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                for z in range(z0, z1 + 1):
                    self.blocks[(x, y, z)] = (0, 0, PH_CLEAR)
        self._ordered = None

    def tile(self, x, y, z, data):
        self.tiles[(x, y, z)] = data

    def anchor(self, kind, x, y, z, **data):
        a = {"kind": kind, "pos": (x, y, z)}
        a.update(data)
        self.anchors.append(a)
        return a

    def room(self, name, x0, z0, x1, z1, y, privacy, floor=0, **data):
        r = {"name": name, "x0": min(x0, x1), "z0": min(z0, z1), "x1": max(x0, x1), "z1": max(z0, z1), "y": y,
             "privacy": privacy, "floor": floor}
        r.update(data)
        self.rooms.append(r)
        return r

    # -- ordering ---------------------------------------------------------
    def ordered(self, order=None):
        """Blocks in construction order: list of (x, y, z, id, meta).

        Default (generation 1): phase by phase - every foundation, then every floor slab, then the walls...
        meta["order"] == "storey" (generation 2, what NPC builders follow): the site is cleared, then the structure
        goes up layer by layer (slab, walls, the stairs to the next storey, openings), so the floor a builder stands
        on and the stairs they climb exist before the work above them; roofs follow, interiors and furniture last.
        order="phase" asks a storey blueprint for the phase order it had before the storey order existed (the stairs
        among the interiors again): the order of a project started then, whose progress is a prefix of it."""
        mode = "phase" if order == "phase" or self.meta.get("order") != "storey" else "storey"
        cache = self._ordered
        if not isinstance(cache, dict):
            cache = self._ordered = {}
        got = cache.get(mode)
        if got is not None:
            return got
        if mode == "storey":
            def stage(ph, bid):
                if ph == PH_CLEAR:
                    return 0
                if ph in (PH_FOUND, PH_FLOOR, PH_WALL, PH_UPPER, PH_OPEN):
                    return 1
                if ph == PH_ROOF:
                    return 2
                return 3
            # (the site is cleared from the top down - dug, not tunnelled; everything else goes up from the bottom)
            items = []
            for (x, y, z), v in self.blocks.items():
                st = stage(v[2], v[0])
                items.append((st, -y if st == 0 else y, v[2], x, z, v[0], v[1], y))
            items.sort()
            got = self._supported([(x, y, z, b, m) for (st, yk, ph, x, z, b, m, y) in items],
                                  [(st, yk) for (st, yk, ph, x, z, b, m, y) in items])
        else:
            was = self.was or {}
            items = []
            for (x, y, z), v in self.blocks.items():
                ph = v[2]
                if ph == PH_WALL and was:
                    ph = was.get((x, y, z), ph)          # (re-tagged by the storey order: back where it was)
                items.append((ph, y, x, z, v[0], v[1]))
            items.sort()
            got = [(x, y, z, b, m) for (ph, y, x, z, b, m) in items]
        cache[mode] = got
        return got

    def mark_was(self, x, y, z, phase):
        """Block (x, y, z), just set in a phase the storey order gave it, had `phase` before (see ordered)."""
        if self.was is None:
            self.was = {}
        self.was[(x, y, z)] = phase

    @staticmethod
    def _supported(order, layers):
        """Within each layer of the storey order, lay every block only once it touches something already there (the
        ground - blueprint layers 0 and 1 stand on it -, the layer below, a neighbour laid before it): a corner of
        the eaves waits for the eave beside it, so nothing ever hangs in the air while the building goes up.  Roof
        courses of stairs rest on the course below along an edge.  Blocks that only something later will hold go
        last in their layer."""
        have = set()
        out = []
        i = 0
        n = len(order)
        edges = ((1, -1, 0), (-1, -1, 0), (0, -1, 1), (0, -1, -1), (1, 1, 0), (-1, 1, 0), (0, 1, 1), (0, 1, -1),
                 (1, 0, 1), (1, 0, -1), (-1, 0, 1), (-1, 0, -1))
        while i < n:
            j = i
            while j < n and layers[j] == layers[i]:
                j += 1
            pending = order[i:j]
            roof = layers[i][0] == 2                 # roof courses of stairs hold each other along their edges
            while pending:
                rest = []
                for it in pending:
                    x, y, z, bid, meta = it
                    if bid == 0:
                        have.discard((x, y, z))
                        out.append(it)
                    elif y <= 1 or (x, y - 1, z) in have or (x, y + 1, z) in have or (x - 1, y, z) in have or \
                            (x + 1, y, z) in have or (x, y, z - 1) in have or (x, y, z + 1) in have or \
                            (roof and any((x + a, y + b_, z + c) in have for (a, b_, c) in edges)):
                        have.add((x, y, z))
                        out.append(it)
                    else:
                        rest.append(it)
                if len(rest) == len(pending):
                    for it in rest:
                        have.add((it[0], it[1], it[2]))
                    out.extend(rest)
                    break
                pending = rest
            i = j
        return out

    def count_solid(self):
        return sum(1 for v in self.blocks.values() if v[0])

    def footprint(self, rot):
        return (self.d, self.w) if rot & 1 else (self.w, self.d)

    # -- world transform ----------------------------------------------------
    def to_world(self, ox, oy, oz, rot, x, y, z):
        rx, rz = rotate_xz(x, z, self.w, self.d, rot)
        return ox + rx, oy + y, oz + rz

    def world_anchors(self, ox, oy, oz, rot):
        out = []
        for a in self.anchors:
            x, y, z = a["pos"]
            wx, wy, wz = self.to_world(ox, oy, oz, rot, x, y, z)
            na = dict(a)
            na["pos"] = (wx, wy, wz)
            if "face" in a:
                na["face"] = rotate_dir(a["face"], rot)
            for key in ("stand", "front", "inside", "outside", "customer"):
                if key in a:
                    sx, sy, sz = a[key]
                    na[key] = self.to_world(ox, oy, oz, rot, sx, sy, sz)
            out.append(na)
        return out

    def world_rooms(self, ox, oy, oz, rot):
        out = []
        for r in self.rooms:
            ax, ay, az = self.to_world(ox, oy, oz, rot, r["x0"], r["y"], r["z0"])
            bx, by, bz = self.to_world(ox, oy, oz, rot, r["x1"], r["y"], r["z1"])
            nr = dict(r)
            nr["x0"], nr["x1"] = min(ax, bx), max(ax, bx)
            nr["z0"], nr["z1"] = min(az, bz), max(az, bz)
            nr["y"] = ay
            out.append(nr)
        return out
