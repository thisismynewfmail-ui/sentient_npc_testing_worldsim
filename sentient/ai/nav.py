"""Navigation for NPCs and creatures: exact voxel collision, walking surfaces, A* paths and path following.

The collision rules are the same as the client's first-person controller
(web/js/physics.js): axis-aligned boxes from blocks.collision_boxes, axis by
axis sweeping (Y, then X and Z with automatic step-up to 0.6 blocks).

Path nodes are feet cells (x, y, z) with a walking surface height s in
[y-0.1, y+0.6].  A node needs at least 1.8 blocks of headroom to walk, or 1.5
blocks to pass while ducking.  Moves: 8 directions on flat ground (diagonals
only when both side cells are clear), steps up to 0.6, climbing stairs in their
ascending direction, drops of up to 3 blocks, ladders, doors (opened and
closed as they pass) and swimming.  Costs encode doors, ducking, water,
hazards and other people's private rooms.
"""
import heapq
import math

from ..world import blocks as B
from ..world.chunk import H

W_HALF = 0.3
STAND_H = 1.8
DUCK_H = 1.45
STEP = 0.6
GRAV = 26.0
HOP_V = 8.1        # take-off speed of a hop onto a ledge of up to a block (apex ~1.25 blocks: a little margin)

_BOXCACHE = {}
_FULL = ((0.0, 0.0, 0.0, 1.0, 1.0, 1.0),)
_PASS_SHAPES = {"door"}   # doors handled separately


def block_boxes(world, x, y, z, bid=None, meta=None, doors_open=False):
    if bid is None:
        bid = world.get(x, y, z)
    if bid is None:
        return _FULL
    if bid == 0:
        return ()
    sh = B.SHAPE[bid]
    if meta is None:
        meta = world.get_meta(x, y, z)
    if sh == "door" and doors_open:
        return ()
    if B.IS_FENCE_LIKE[bid] and sh != "gate":
        def nb(dx, dz):
            v = world.get(x + dx, y, z + dz)
            return v or 0
        return B.collision_boxes(bid, meta, nb)
    key = (bid, meta)
    bx = _BOXCACHE.get(key)
    if bx is None:
        bx = B.collision_boxes(bid, meta)
        _BOXCACHE[key] = bx
    return bx


# ---------------------------------------------------------------------------
# AABB collision
def _overlaps(world, x0, y0, z0, x1, y1, z1, doors_open=False):
    """List of world-space boxes intersecting the AABB."""
    out = []
    get = world.get
    for bx in range(int(math.floor(x0)), int(math.floor(x1 - 1e-9)) + 1):
        for by in range(int(math.floor(y0)) - 1, int(math.floor(y1 - 1e-9)) + 1):
            for bz in range(int(math.floor(z0)), int(math.floor(z1 - 1e-9)) + 1):
                bid = get(bx, by, bz)
                if bid == 0:
                    continue                     # air (most of the cells a body takes up): no boxes
                for b in block_boxes(world, bx, by, bz, bid, doors_open=doors_open):
                    ax0, ay0, az0, ax1, ay1, az1 = bx + b[0], by + b[1], bz + b[2], bx + b[3], by + b[4], bz + b[5]
                    if ax1 > x0 and ax0 < x1 and ay1 > y0 and ay0 < y1 and az1 > z0 and az0 < z1:
                        out.append((ax0, ay0, az0, ax1, ay1, az1))
    return out


def collides(world, pos, w=W_HALF, h=STAND_H):
    x, y, z = pos
    return bool(_overlaps(world, x - w, y, z - w, x + w, y + h, z + w))


def move_entity(world, pos, vel, dt, w=W_HALF, h=STAND_H, step=STEP, gravity=True):
    """Sweep an AABB through the voxel world.  Returns (pos, vel, on_ground, hit_wall)."""
    x, y, z = pos
    vx, vy, vz = vel
    if gravity:
        vy -= GRAV * dt
        vy = max(vy, -40.0)
    on_ground = False
    hit_wall = False
    # Y
    dy = vy * dt
    if dy != 0:
        boxes = _overlaps(world, x - w, min(y, y + dy), z - w, x + w, max(y + h, y + h + dy), z + w)
        if dy < 0:
            for b in boxes:
                if b[4] <= y + 1e-6 and b[4] > y + dy:
                    dy = max(dy, b[4] - y)
            if dy > vy * dt:
                on_ground = True
                vy = 0.0
        else:
            for b in boxes:
                if b[1] >= y + h - 1e-6 and b[1] < y + h + dy:
                    dy = min(dy, b[1] - (y + h))
            if dy < vy * dt:
                vy = 0.0
        y += dy
    # X and Z with step-up
    for axis in (0, 2):
        d = (vx if axis == 0 else vz) * dt
        if d == 0:
            continue
        nx, nz = (x + d, z) if axis == 0 else (x, z + d)
        if not _overlaps(world, nx - w, y, nz - w, nx + w, y + h, nz + w):
            x, z = nx, nz
            continue
        # try stepping up exactly as high as the obstacle (stairs, slabs, carpets...), never more
        stepped = False
        if on_ground or vy == 0.0:
            blocking = _overlaps(world, nx - w, y, nz - w, nx + w, y + h, nz + w)
            need = max(b[4] for b in blocking) - y if blocking else 0.0
            if 0.0 < need <= step + 1e-6:
                up = need + 1e-5
                if not _overlaps(world, min(x, nx) - w, y + up, min(z, nz) - w, max(x, nx) + w, y + h + up, max(z, nz) + w):
                    x, z = nx, nz
                    y = y + up
                    stepped = True
        if not stepped:
            hit_wall = True
            # slide: move up to the face of the blocking box
            boxes = _overlaps(world, min(x, nx) - w, y + 0.01, min(z, nz) - w, max(x, nx) + w, y + h, max(z, nz) + w)
            if axis == 0:
                if d > 0:
                    lim = min([b[0] for b in boxes if b[0] >= x + w - 1e-6] or [x + w + d])
                    x = min(nx, lim - w - 1e-4)
                else:
                    lim = max([b[3] for b in boxes if b[3] <= x - w + 1e-6] or [x - w + d])
                    x = max(nx, lim + w + 1e-4)
                vx = 0.0
            else:
                if d > 0:
                    lim = min([b[2] for b in boxes if b[2] >= z + w - 1e-6] or [z + w + d])
                    z = min(nz, lim - w - 1e-4)
                else:
                    lim = max([b[5] for b in boxes if b[5] <= z - w + 1e-6] or [z - w + d])
                    z = max(nz, lim + w + 1e-4)
                vz = 0.0
    if not on_ground and vy == 0.0 and gravity:
        # resting check
        if _overlaps(world, x - w, y - 0.02, z - w, x + w, y, z + w):
            on_ground = True
    return [x, y, z], [vx, vy, vz], on_ground, hit_wall


# ---------------------------------------------------------------------------
# walking surfaces
def surface(world, x, y, z):
    """Walking surface height for feet cell (x,y,z), or None if not standable (ignores headroom)."""
    b0 = world.get(x, y, z)
    if b0 is None:
        return None
    if b0 and B.IS_LIQUID[b0]:
        return None
    bx0 = block_boxes(world, x, y, z, b0, doors_open=True) if b0 else ()
    if bx0:
        top = max(b[4] for b in bx0)
        if top <= STEP + 1e-6 and min(b[1] for b in bx0) < 0.01:
            return y + top
        if B.SHAPE[b0] == "stairs":
            return None  # stand on top of stairs from the cell above
        return None
    b1 = world.get(x, y - 1, z)
    if b1 is None or b1 == 0:
        return None
    bx1 = block_boxes(world, x, y - 1, z, b1)
    if not bx1:
        return None
    top = max(b[4] for b in bx1)
    if top > 1.0 + 1e-6:
        return None              # fences, walls and gates are 1.5 high: nobody stands on top of them
    if top >= 0.85:
        return y - 1 + min(1.0, top)
    return None


def headroom(world, x, y, z, s):
    """Free height above surface s in column (x,z)."""
    ceil = s + 3.0
    for yy in range(int(math.floor(s)), int(math.floor(s)) + 4):
        bid = world.get(x, yy, z)
        if bid is None:
            return 0.0
        if not bid:
            continue
        for b in block_boxes(world, x, yy, z, bid, doors_open=True):
            bottom = yy + b[1]
            if b[4] + yy > s + 1e-3 and bottom < ceil:
                ceil = max(s, bottom)
    return ceil - s


def embedded(world, pos, w=W_HALF, h=STAND_H):
    """True if a standing body at pos overlaps solid blocks (stuck inside a fence, wall or furniture)."""
    return _overlaps(world, pos[0] - w + 0.02, pos[1] + 0.05, pos[2] - w + 0.02, pos[0] + w - 0.02, pos[1] + min(h, DUCK_H) - 0.05,
                     pos[2] + w - 0.02)


def _seg_hits_box(x0, y0, z0, dx, dy, dz, bx):
    """Does the segment p0 + t*d, t in (0.02, 0.98), pass through the box (x0, y0, z0, x1, y1, z1)?"""
    t0, t1 = 0.02, 0.98
    for p, d, lo, hi in ((x0, dx, bx[0], bx[3]), (y0, dy, bx[1], bx[4]), (z0, dz, bx[2], bx[5])):
        if abs(d) < 1e-9:
            if p <= lo or p >= hi:
                return False
            continue
        a, b = (lo - p) / d, (hi - p) / d
        if a > b:
            a, b = b, a
        t0, t1 = max(t0, a), min(t1, b)
        if t0 >= t1:
            return False
    return True


def segment_clear(world, a, b):
    """True if nothing a body would bump into lies on the straight line from a to b - a chain or a rope pulled taut
    between them runs straight, not round a corner, a door jamb, a fence or a tree.  (Unloaded chunks count as in
    the way.)  Walks the voxels the line passes through and tests their collision boxes exactly."""
    x0, y0, z0 = a
    dx, dy, dz = b[0] - x0, b[1] - y0, b[2] - z0
    ix, iy, iz = int(math.floor(x0)), int(math.floor(y0)), int(math.floor(z0))
    ex, ey, ez = int(math.floor(b[0])), int(math.floor(b[1])), int(math.floor(b[2]))
    sx, sy, sz = (1 if dx > 0 else -1), (1 if dy > 0 else -1), (1 if dz > 0 else -1)
    tdx = abs(1.0 / dx) if dx else 1e30
    tdy = abs(1.0 / dy) if dy else 1e30
    tdz = abs(1.0 / dz) if dz else 1e30
    tx = ((ix + (1 if dx > 0 else 0)) - x0) / dx if dx else 1e30
    ty = ((iy + (1 if dy > 0 else 0)) - y0) / dy if dy else 1e30
    tz = ((iz + (1 if dz > 0 else 0)) - z0) / dz if dz else 1e30
    seen = set()
    for _ in range(abs(ex - ix) + abs(ey - iy) + abs(ez - iz) + 1):
        # the voxel itself, and the one below it: fences, walls and gates stand 1.5 high, into the voxel above theirs
        for vy in (iy, iy - 1):
            if (ix, vy, iz) in seen:
                continue
            seen.add((ix, vy, iz))
            bid = world.get(ix, vy, iz)
            if bid is None:
                if vy == iy:
                    return False
                continue
            if bid:
                for bx in block_boxes(world, ix, vy, iz, bid):
                    if _seg_hits_box(x0, y0, z0, dx, dy, dz, (ix + bx[0], vy + bx[1], iz + bx[2], ix + bx[3], vy + bx[4], iz + bx[5])):
                        return False
        if (ix, iy, iz) == (ex, ey, ez):
            break
        if tx < ty and tx < tz:
            ix += sx
            tx += tdx
        elif ty < tz:
            iy += sy
            ty += tdy
        else:
            iz += sz
            tz += tdz
    return True


def ledge_ahead(world, pos, dx, dz):
    """Is there a step up just ahead in direction (dx, dz) - higher than STEP (the body doesn't simply step onto it) but
    no more than a block, with room to stand on top and headroom for the hop - that a body pulled or pushed that way
    should hop onto?  The same ledges the path planner hops ('jump'); never the top of a fence or a wall."""
    x, y, z = pos
    cx0, cz0 = int(math.floor(x)), int(math.floor(z))
    yc = int(math.floor(y + 0.05))
    cells = []
    if abs(dx) > 1e-3:
        cells.append((int(math.floor(x + (W_HALF + 0.2) * (1 if dx > 0 else -1))), cz0))
    if abs(dz) > 1e-3:
        cells.append((cx0, int(math.floor(z + (W_HALF + 0.2) * (1 if dz > 0 else -1)))))
    for cx, cz in cells:
        if (cx, cz) == (cx0, cz0):
            continue
        for yy in (yc + 1, yc):
            ok = node_ok(world, cx, yy, cz)
            if ok:
                rise = ok[0] - y
                sb = world.get(cx, yy - 1, cz)
                # onto plain ground or a plain block only, as PathSearch hops - never onto furniture, a bed, a chest
                plain = bool(sb) and B.SHAPE[sb] in ("cube", "farmland") and not (B.FURNITURE[sb] or B.CONTAINER[sb] or B.IS_STATION[sb])
                if plain and STEP < rise <= 1.0 + 1e-6 and ok[1] >= STAND_H and headroom(world, cx0, yc, cz0, y) >= rise + STAND_H - 0.05:
                    return True
                break
    return False


# set by the NPC manager: door_occupied(x, y, z, who) -> True while someone (else) stands in or right by a doorway
door_occupied = None
# set by the NPC manager: door_key(x, y, z, who) -> True if who holds the key to this locked door (their own home or
# workplace); door_rattled(x, y, z, who) is told when someone without one tries the handle
door_key = None
door_rattled = None
LOCKED = B.DOOR_LOCKED


def door_locked(world, x, y, z):
    """Is the door in this cell locked (either half)?"""
    bid = world.get(x, y, z)
    return bool(bid) and B.SHAPE[bid] == "door" and bool(world.get_meta(x, y, z) & LOCKED)


def _door_at(world, x, y, z):
    bid = world.get(x, y, z)
    return bool(bid) and B.SHAPE[bid] == "door"


def column_clear(world, x, z, lo, hi):
    """True if nothing solid in column (x, z) overlaps the height range lo..hi."""
    for yy in range(int(math.floor(lo)), int(math.floor(hi)) + 1):
        bid = world.get(x, yy, z)
        if bid is None:
            return False
        if not bid:
            continue
        for b in block_boxes(world, x, yy, z, bid, doors_open=True):
            if yy + b[1] < hi - 1e-3 and yy + b[4] > lo + 1e-3:
                return False
    return True


_MISS = object()


def node_ok(world, x, y, z):
    """(surface, clearance) if a body can stand or duck at this cell.  Cached per chunk on the world
    (see World.nav_cache); results for chunks that aren't loaded are never cached."""
    nc = getattr(world, "nav_cache", None)
    ck = (x >> 4, z >> 4)
    if nc is not None:
        d = nc.get(ck)
        if d is not None:
            r = d.get((x, y, z), _MISS)
            if r is not _MISS:
                return r
    r = None
    s = surface(world, x, y, z)
    if s is not None:
        hr = headroom(world, x, y, z, s)
        if hr >= DUCK_H:
            r = (s, hr)
    if nc is not None and world.chunks.get(ck) is not None:
        d = nc.get(ck)
        if d is None:
            d = nc[ck] = {}
        d[(x, y, z)] = r
    return r


def is_ladder(world, x, y, z):
    v = world.get(x, y, z)
    return bool(v) and B.CLIMB[v]


def ladder_back(world, x, y, z, frm):
    """Is the ladder in cell (x, y, z) turned with its back - the panel, against the wall it rests on - towards the
    neighbouring cell in direction frm (dx, dz)?  A body can't get on it from there: the panel is in the way."""
    return tuple(frm) == B.DIRS[(world.get_meta(x, y, z) + 2) & 3]


def enterable(world, x, y, z, frm):
    """Can a body step across into cell (x, y, z) from the neighbouring cell in direction frm (dx, dz)?  Air, anything
    that doesn't block, scaffolding - and a ladder from its open side or along it, never across its back."""
    v = world.get(x, y, z)
    if v is None:
        return False
    if not v:
        return True
    if B.SHAPE[v] == "ladder":
        return not ladder_back(world, x, y, z, frm)
    return not B.SOLID[v]


def scaffold_at(world, x, y, z, frm=None):
    """Scaffolding or a ladder to take hold of in feet cell (x, y, z), stepping across into it from the neighbouring
    cell in direction frm (dx, dz): a scaffolding section there, or the top of a column just below; a ladder's rung
    there - from its open side or along it, never across its back (its panel faces one way, and a body stepping across
    from a roof or a floor onto its back can't take hold: the panel is in the way).  A ladder topping out just below the
    feet is walked onto as ground (node_ok).  Not a vine: a plant on a wall is no way down."""
    for yy in (y, y - 1):
        v = world.get(x, yy, z)
        if not v:
            continue
        if B.SHAPE[v] == "scaffold":
            return True
        if yy == y and frm is not None and B.SHAPE[v] == "ladder" and not ladder_back(world, x, yy, z, frm):
            return True
    return False


def standing(world, pos, w=W_HALF):
    """Is there something under the feet of a body at pos?"""
    x, y, z = pos
    return bool(_overlaps(world, x - w, y - 0.05, z - w, x + w, y + 0.001, z + w))


def holding_on(world, pos, w=W_HALF):
    """Is a body with its feet at pos holding on to a ladder or scaffolding - in a climbable cell or right above the top
    of one - with nothing under its feet?"""
    x, y, z = pos
    cx, cy, cz = int(math.floor(x)), int(math.floor(y + 0.05)), int(math.floor(z))
    if not (is_ladder(world, cx, cy, cz) or is_ladder(world, cx, cy - 1, cz)):
        return False
    return not standing(world, pos, w)


_WATER = B.bid("water")


def is_water(world, x, y, z):
    return world.get(x, y, z) == _WATER


_DIRS8 = [(1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0), (1, 1, 1.4142), (1, -1, 1.4142), (-1, 1, 1.4142), (-1, -1, 1.4142)]
_FACE = {(0, -1): 0, (1, 0): 1, (0, 1): 2, (-1, 0): 3}
LAVA = B.bid("lava")


class PathSearch:
    """A* from feet cell start to goal that can run a little at a time (step(budget) expands up to `budget`
    nodes), so path planning is spread over game ticks instead of stalling them.  near > 0 accepts any node within
    that distance of goal.  When done, .result is a list of waypoints [(x, y, z, s, flags)] or None; .partial()
    gives the path to the reachable node closest to the goal.  flags: 'duck', 'door', 'ladder', 'swim', 'drop'."""

    def __init__(self, world, start, goal, max_nodes=3000, cost_fn=None, near=0.0, allow_swim=True, can_open_doors=True):
        self.world, self.goal, self.max_nodes, self.cost_fn = world, tuple(goal), max_nodes, cost_fn
        self.near, self.allow_swim, self.can_open_doors = near, allow_swim, can_open_doors
        # locked doors are walls unless the walker has the key: the cost function may carry who that is (.keys)
        self.keys = getattr(cost_fn, "keys", None)
        self.done = False
        self.result = None
        self.failed = False
        sx, sy, sz = start
        st = node_ok(world, sx, sy, sz)
        clinging = False
        if st is None and is_ladder(world, sx, sy, sz):
            st = (float(sy), STAND_H)    # holding on to a ladder or scaffolding: the way starts where they cling
            clinging = True
        if st is None:
            # start may be mid-air or slightly off: search a few cells around
            for dy in (0, 1, -1, 2, -2):
                st = node_ok(world, sx, sy + dy, sz)
                if st:
                    sy += dy
                    break
        if st is None:
            # standing in a cell shared with a thin post or rail (a fence by a balcony edge): start beside it
            for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
                for dy in (0, 1, -1):
                    st = node_ok(world, sx + dx, sy + dy, sz + dz)
                    if st:
                        sx, sy, sz = sx + dx, sy + dy, sz + dz
                        break
                if st:
                    break
        if st is None:
            self.done = self.failed = True
            return
        self.start = (sx, sy, sz)
        self.openh = [(self.h(*self.start), 0.0, self.start)]
        self.came = {self.start: None}
        self.gcost = {self.start: 0.0}
        self.info = {self.start: (st[0], "ladder" if clinging else ("duck" if st[1] < STAND_H else ""))}
        self.expanded = 0
        self.best = (self.h(*self.start), self.start)

    def h(self, x, y, z):
        # slightly greedy (x1.25): paths stay near-optimal while the search explores far fewer cells
        gx, gy, gz = self.goal
        return math.sqrt((x - gx) ** 2 + (y - gy) ** 2 * 2.0 + (z - gz) ** 2) * 1.25

    def partial(self):
        if self.failed or not hasattr(self, "came"):
            return None
        return _reconstruct(self.came, self.info, self.best[1])

    def run(self):
        while not self.done:
            self.step(1 << 30)
        return self.result

    def step(self, budget):
        """Expand up to `budget` nodes.  Returns True once the search is finished."""
        if self.done:
            return True
        world, openh, came, gcost, info = self.world, self.openh, self.came, self.gcost, self.info
        gx, gy, gz = self.goal
        near, cost_fn, h = self.near, self.cost_fn, self.h
        # node_ok's per-chunk cache, read here directly: the search asks it thousands of times a tick, and the lookup
        # (the same answer node_ok gives; a miss falls through to it) is most of the cost of a step
        nc = getattr(world, "nav_cache", None)
        nc_get = nc.get if nc is not None else None
        MISS = _MISS
        n = 0
        while openh and self.expanded < self.max_nodes and n < budget:
            f, gc, cur = heapq.heappop(openh)
            if gc > gcost.get(cur, 1e18) + 1e-9:
                continue
            self.expanded += 1
            n += 1
            x, y, z = cur
            hd = h(x, y, z)
            if hd < self.best[0]:
                self.best = (hd, cur)
            if cur == self.goal or (near > 0 and math.sqrt((x - gx) ** 2 + (y - gy) ** 2 + (z - gz) ** 2) <= near):
                self.result = _reconstruct(came, info, cur)
                self.done = True
                return True
            s_cur = info[cur][0]
            # on a ladder: never off it across its back - the panel is in the way (at its foot, or a ledge behind it)
            here = world.get(x, y, z)
            back = B.DIRS[(world.get_meta(x, y, z) + 2) & 3] if here and B.SHAPE[here] == "ladder" else None
            for (dx, dz, base) in _DIRS8:
                nx, nz = x + dx, z + dz
                diag = dx != 0 and dz != 0
                if back is not None and ((dx, dz) == back or (diag and ((dx, 0) == back or (0, dz) == back))):
                    continue
                cd = nc_get((nx >> 4, nz >> 4)) if nc_get is not None else None
                for ny in (y, y + 1, y - 1, y - 2, y - 3):
                    ok = cd.get((nx, ny, nz), MISS) if cd is not None else MISS
                    if ok is MISS:
                        ok = node_ok(world, nx, ny, nz)
                    if not ok:
                        continue
                    s_n, hr = ok
                    rise = s_n - s_cur
                    flag = ""
                    if rise > STEP + 1e-6:
                        # up stairs in their ascending direction, or a hop up a one-block ledge (terrain steps,
                        # a raised plaza) - hops cost a little more, so stairs and ramps are preferred
                        if rise <= 1.0 + 1e-6 and not diag:
                            sb = world.get(nx, ny - 1, nz)
                            if "ladder" in info[cur][1]:
                                pass                     # off a ladder or scaffolding they climb over onto the ledge
                            elif not (sb and B.SHAPE[sb] == "stairs" and (world.get_meta(nx, ny - 1, nz) & 3) == _FACE.get((dx, dz))
                                      and not (world.get_meta(nx, ny - 1, nz) & 4)):
                                # a hop is only onto plain ground or a plain block (a terrace, a raised floor) - never
                                # onto furniture, a bed, a chest, or up the side of a staircase
                                if not sb or B.SHAPE[sb] not in ("cube", "farmland") or B.FURNITURE[sb] or B.CONTAINER[sb] \
                                        or B.IS_STATION[sb]:
                                    continue
                                flag = "jump"
                        else:
                            continue
                    if rise < -3.2:
                        continue
                    if rise < -1.2:
                        if "ladder" in info[cur][1]:
                            continue             # off a ladder or scaffolding: they climb down, never let go and drop
                        flag = "drop"
                    # going down: the neighbour column must be open from where we land up to head height at
                    # the top (never step or drop "through" a floor, a table or the upper storey)
                    if rise < -0.1 and not column_clear(world, nx, nz, s_n, s_cur + (DUCK_H if hr < STAND_H else STAND_H) - 0.05):
                        continue
                    # headroom while the body moves up from the current cell
                    if rise > 0 and headroom(world, x, y, z, s_cur) < rise + (DUCK_H if hr < STAND_H else STAND_H) - 0.05:
                        continue
                    if diag:
                        ok1 = node_ok(world, x + dx, ny, z) or node_ok(world, x + dx, y, z)
                        ok2 = node_ok(world, x, ny, z + dz) or node_ok(world, x, y, z + dz)
                        if not ok1 or not ok2 or abs(rise) > 0.1:
                            continue
                    cost = base + (0.3 if rise > 0.1 else 0) + (0.6 if flag == "drop" else 0) + (1.2 if flag == "jump" else 0)
                    if hr < STAND_H:
                        cost += 0.6
                        flag = (flag + " duck").strip()
                    b_feet = world.get(nx, ny, nz)
                    if b_feet and B.SHAPE[b_feet] == "door":
                        if not self.can_open_doors:
                            continue
                        if world.get_meta(nx, ny, nz) & LOCKED and not (self.keys and self.keys(nx, ny, nz)):
                            continue
                        cost += 1.5
                        flag = (flag + " door").strip()
                    below = world.get(nx, ny - 1, nz)
                    if below == LAVA or b_feet == LAVA:
                        continue
                    if cost_fn:
                        extra = cost_fn(nx, ny, nz)
                        if extra is None:
                            continue
                        cost += extra
                    nk = (nx, ny, nz)
                    ng = gc + cost
                    if ng < gcost.get(nk, 1e18):
                        gcost[nk] = ng
                        came[nk] = cur
                        info[nk] = (s_n, flag)
                        heapq.heappush(openh, (ng + h(nx, ny, nz), ng, nk))
                    break  # only one vertical option per column
                else:
                    # nowhere to stand there, but scaffolding or a ladder to take hold of, level with their feet or a
                    # step down - at any height of the column, from a roof or a floor beside it: they step across onto it
                    # and climb down (so a roof reached from a column is never a dead end; a ladder only from its open
                    # side or along it, never across its back)
                    if not diag and node_ok(world, x, y, z):
                        frm = (-dx, -dz)
                        for ny in (y, y - 1):
                            if not scaffold_at(world, nx, ny, nz, frm):
                                continue
                            if not all(enterable(world, nx, yy, nz, frm) for yy in range(ny, y + 2)):
                                continue
                            extra = cost_fn(nx, ny, nz) if cost_fn else 0.0
                            if extra is None:
                                continue
                            nk = (nx, ny, nz)
                            ng = gc + base + 0.6 + extra
                            if ng < gcost.get(nk, 1e18):
                                gcost[nk] = ng
                                came[nk] = cur
                                info[nk] = (float(ny), "ladder")
                                heapq.heappush(openh, (ng + h(nx, ny, nz), ng, nk))
                            break
            # ladders
            for dy in (1, -1):
                ny = y + dy
                if (here and B.CLIMB[here]) or is_ladder(world, x, ny, z) or (dy < 0 and is_ladder(world, x, y - 1, z)):
                    b = world.get(x, ny, z)
                    b2 = world.get(x, ny + 1, z)
                    if b is None or b2 is None:
                        continue
                    if (b and B.SOLID[b] and not B.CLIMB[b]) or (b2 and B.SOLID[b2] and not B.CLIMB[b2]):
                        continue
                    extra = cost_fn(x, ny, z) if cost_fn else 0.0
                    if extra is None:
                        continue
                    nk = (x, ny, z)
                    ng = gc + 1.6 + extra
                    if ng < gcost.get(nk, 1e18):
                        gcost[nk] = ng
                        came[nk] = cur
                        info[nk] = (float(ny), "ladder")
                        heapq.heappush(openh, (ng + h(x, ny, z), ng, nk))
            # swimming
            if self.allow_swim and (here == _WATER or is_water(world, x, y - 1, z)):
                for (dx, dy, dz) in ((1, 0, 0), (-1, 0, 0), (0, 0, 1), (0, 0, -1), (0, 1, 0), (0, -1, 0)):
                    nx, ny, nz = x + dx, y + dy, z + dz
                    if is_water(world, nx, ny, nz) or (dy == 1 and node_ok(world, nx, ny, nz)):
                        nk = (nx, ny, nz)
                        ng = gc + 3.0
                        if ng < gcost.get(nk, 1e18):
                            gcost[nk] = ng
                            came[nk] = cur
                            info[nk] = (float(ny), "swim")
                            heapq.heappush(openh, (ng + h(nx, ny, nz), ng, nk))
        if openh and self.expanded < self.max_nodes:
            return False                     # budget used up for now; continue next time
        self.done = True
        if near < 0:
            self.result = _reconstruct(came, info, self.best[1])
        return True


def find_path(world, start, goal, max_nodes=3000, cost_fn=None, near=0.0, allow_swim=True, can_open_doors=True):
    """A* from feet cell start to goal, all at once (see PathSearch for the incremental version)."""
    return PathSearch(world, start, goal, max_nodes, cost_fn, near, allow_swim, can_open_doors).run()


def _reconstruct(came, info, end):
    out = []
    cur = end
    while cur is not None:
        s, flag = info[cur]
        out.append((cur[0], cur[1], cur[2], s, flag))
        cur = came[cur]
    out.reverse()
    return out


def nearest_standable(world, x, y, z, radius=3, ground=False):
    """The nearest feet cell to (x, y, z) a body can stand in (up to three blocks up or down, which count double), or
    None.  ground: only on the ground (on_ground: never up in a tree, on a cactus, in or on the water)."""
    best = None
    for dy in range(-3, 4):
        for dx in range(-radius, radius + 1):
            for dz in range(-radius, radius + 1):
                ok = node_ok(world, x + dx, y + dy, z + dz)
                if ok and ok[1] >= STAND_H:
                    d = dx * dx + dz * dz + dy * dy * 2
                    if (best is None or d < best[0]) and (not ground or on_ground(world, x + dx, y + dy, z + dz)):
                        best = (d, (x + dx, y + dy, z + dz))
    return best[1] if best else None


# ---------------------------------------------------------------------------
# the ground itself: where people are set down out in the open (an expedition coming into the world) and where they are
# sent walking (its waypoints) - never up in a tree's crown, which the column's top (World.surface_y) often is
NOT_GROUND = frozenset(b["id"] for b in B.BLOCKS if B.IS_LEAVES[b["id"]] or B.IS_LIQUID[b["id"]] or "log" in b["tags"]
                       or b["shape"] in ("cactus", "pole"))
_LAND = [("natural" in b["tags"] or "road" in b["tags"]) and b["id"] not in NOT_GROUND for b in B.BLOCKS]
_BUILT = [bool(B.SOLID[b["id"]]) and "natural" not in b["tags"] for b in B.BLOCKS]


def on_ground(world, x, y, z):
    """What a body standing in feet cell (x, y, z) stands on: 2 the land itself or a road, 1 something built (a floor, a
    deck, a roof, a wall top), 0 not the ground at all - the leaves or the trunk of a tree, a cactus or a pole, water or
    lava (or the column is not loaded).  A slab, a layer of snow or a carpet in the feet cell counts with what is under
    it: snow on a tree's crown is still the tree."""
    f = world.get(x, y, z)
    g = world.get(x, y - 1, z)
    if f is None or g is None or (f and B.IS_LIQUID[f]):
        return 0
    if f and B.SOLID[f]:
        if f in NOT_GROUND or g in NOT_GROUND:
            return 0
        return 2 if _LAND[f] and _LAND[g] else 1
    if not g or g in NOT_GROUND:
        return 0
    return 2 if _LAND[g] else 1


def open_above(world, x, y, z, top=None):
    """Nothing built over the head of a body standing in feet cell (x, y, z), up to the top of the column (top: its
    World.surface_y): the sky, or only the land and trees - an overhang of rock, a tree's crown - never a roof, a floor,
    a bridge or water."""
    if top is None:
        top = world.surface_y(x, z)
        if top is None:
            return False
    if top == 255:
        return True
    for yy in range(y + 2, top + 1):
        b = world.get(x, yy, z)
        if b and (_BUILT[b] or B.IS_LIQUID[b]):
            return False
    return True


def walks_off(world, x, y, z, far=4, cap=64):
    """Can a body standing in feet cell (x, y, z) walk away from it - `far` blocks or more, stepping up a block or down
    up to three as people walk (a small fill over the cells they could stand in) - rather than being in a pit, on a
    pillar or on a ledge it cannot leave?"""
    seen = {(x, y, z)}
    todo = [(x, y, z)]
    k = 0
    while k < len(todo):
        cx, cy, cz = todo[k]
        k += 1
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            for dy in (0, 1, -1, -2, -3):
                c = (cx + dx, cy + dy, cz + dz)
                if node_ok(world, c[0], c[1], c[2]) is None:
                    continue
                if c not in seen:
                    if max(abs(c[0] - x), abs(c[2] - z)) >= far or len(seen) >= cap:
                        return True
                    seen.add(c)
                    todo.append(c)
                break                           # (a step on, up or down: the first cell there a body could be in)
    return False


def nearest_ground(world, x, z, y_ref=None, radius=6, free=None, depth=40):
    """The nearest place to stand on the ground itself about column (x, z), as a feet cell, or None: room to stand; the
    land or a road underfoot (a floor, a deck or a wall top only when nothing better is near - never the leaves or the
    trunk of a tree, a cactus, water or lava: on_ground); nothing built overhead (never inside a building or a vault,
    under a bridge: open_above); a way to walk off (walks_off: not a pit, not a pillar top).  y_ref, the feet height the
    land has there by a route or the map, chooses between a ledge and the ground under it and leaves a cell up a cliff
    or down a gully from it after the ones level with it; free(x, y, z) -> False passes a cell over (someone stands
    there).  Searched ring by ring, the nearest first and no farther than needed; columns not loaded are skipped."""
    cx, cz = int(math.floor(x)), int(math.floor(z))
    best, cell = None, None
    for r in range(0, int(radius) + 1):
        for dx in range(-r, r + 1):
            for dz in (range(-r, r + 1) if abs(dx) == r else (-r, r)):
                d0 = math.hypot(dx, dz)
                if best is not None and d0 >= best:
                    continue
                qx, qz = cx + dx, cz + dz
                top = world.surface_y(qx, qz)
                if top is None or top == 255:
                    continue
                floor = False
                for y in range(min(H - 3, top + 1), max(0, top - depth), -1):
                    if floor and (y_ref is None or y < y_ref - 4):
                        break                           # (below the ground there: a cave is no place to come out in)
                    f = world.get(qx, y, qz)
                    if f and B.IS_LIQUID[f]:
                        break                           # (a lake, a river: nothing under it is out in the open)
                    ok = node_ok(world, qx, y, qz)
                    if ok is None or ok[1] < STAND_H:
                        continue
                    g = on_ground(world, qx, y, qz)
                    if not g:
                        continue                        # (a tree's crown, the water: on down to the ground under it)
                    floor = True
                    sc = d0 + (0.0 if g == 2 else 3.0)
                    if y_ref is not None:
                        dy = abs(ok[0] - y_ref)
                        if dy > 2.0:
                            sc += (dy - 2.0) * 0.6
                    else:
                        sc += (top + 1 - y) * 0.02      # (nothing to go by: the highest ground there)
                    if (best is not None and sc >= best) or not open_above(world, qx, y, qz, top):
                        continue
                    if (free is not None and not free(qx, y, qz)) or not walks_off(world, qx, y, qz):
                        continue
                    best, cell = sc, (qx, y, qz)
        if best is not None and best <= r + 1:
            break                                       # (nothing in a farther ring can do better)
    return cell


# ---------------------------------------------------------------------------
class Mover:
    """Follows a path with physics; opens and closes doors; ducks under low ceilings; climbs ladders."""

    def __init__(self, path, speed=1.9):
        self.path = path
        self.i = 1 if path and len(path) > 1 else 0
        self.speed = speed
        self.opened = []
        self.relock = set()          # locked doors they let themselves through with their key: locked again behind them
        self.locked = None           # a locked door that stopped them (they have no key)
        self.progress_t = 0.0
        self.last_d = None
        self.done = not path

    def target(self):
        if self.done or not self.path or self.i >= len(self.path):
            return None
        return self.path[self.i]

    def step(self, ent, world, dt, on_door=None):
        """Move ent (needs .pos, .vel, .on_ground, .yaw, .crouch).  Returns 'moving', 'arrived' or 'stuck'."""
        tgt = self.target()
        if tgt is None:
            self.done = True
            ent.vel[0] = ent.vel[2] = 0.0
            return "arrived"
        tx, ty, tz, ts, flag = tgt
        cx, cz = tx + 0.5, tz + 0.5
        dx, dz = cx - ent.pos[0], cz - ent.pos[2]
        dist = math.hypot(dx, dz)
        # doors on the way: open the next door cell before walking into it - and the one we stand in, if
        # somebody shut it on us
        for k in range(max(0, self.i - 1), min(len(self.path), self.i + 2)):
            px, py, pz, ps, pf = self.path[k]
            if "door" in pf or (k == max(0, self.i - 1) and _door_at(world, px, py, pz)):
                if door_locked(world, px, py, pz) and not (world.get_meta(px, py, pz) & 4):
                    # locked since the way was planned: through only with the key - else they try the handle and stop
                    if not (door_key and door_key(px, py, pz, ent)):
                        if self.locked != (px, py, pz) and door_rattled:
                            door_rattled(px, py, pz, ent)
                        self.locked = (px, py, pz)
                        ent.vel[0] = ent.vel[2] = 0.0
                        return "stuck"
                for yy in (py, py + 1):
                    bid = world.get(px, yy, pz)
                    if bid and B.SHAPE[bid] == "door":
                        m = world.get_meta(px, yy, pz)
                        if not (m & 4):
                            if m & LOCKED:
                                m &= ~LOCKED
                                self.relock.add((px, yy, pz))
                            world.set(px, yy, pz, bid, m | 4, ("npc", getattr(ent, "id", None)))
                            if (px, yy, pz) not in self.opened:
                                self.opened.append((px, yy, pz))
                            if on_door:
                                on_door(px, yy, pz, True)
        # close doors we have passed (polite NPCs close them) - but never on someone standing in the doorway
        for d in list(self.opened):
            if math.hypot(d[0] + 0.5 - ent.pos[0], d[2] + 0.5 - ent.pos[2]) > 1.6 and getattr(ent, "closes_doors", True) \
                    and not (door_occupied and door_occupied(d[0], d[1], d[2], ent)):
                bid = world.get(*d)
                if bid and B.SHAPE[bid] == "door":
                    m = world.get_meta(*d)
                    if m & 4:
                        world.set(d[0], d[1], d[2], bid, (m & ~4) | (LOCKED if d in self.relock else 0), ("npc", getattr(ent, "id", None)))
                        if on_door:
                            on_door(d[0], d[1], d[2], False)
                self.relock.discard(d)
                self.opened.remove(d)
        if "door" in flag:
            # an open door's panel stands along one side of its doorway: walk through the free part, not into it
            bid = world.get(tx, ty, tz)
            if bid and B.SHAPE[bid] == "door":
                m = world.get_meta(tx, ty, tz) | 4
                ox, oz = B.DIRS[((m & 3) + (1 if (m & 8) else 3)) % 4]
                cx, cz = tx + 0.5 - ox * 0.11, tz + 0.5 - oz * 0.11
                dx, dz = cx - ent.pos[0], cz - ent.pos[2]
                dist = math.hypot(dx, dz)
        ent.crouch = "duck" in flag or (self.i > 0 and "duck" in self.path[self.i - 1][4])
        sp = self.speed * (0.55 if ent.crouch else 1.0)
        if "ladder" in flag:
            ent.vel[0] = dx * 4
            ent.vel[2] = dz * 4
            ent.vel[1] = 2.2 if ty + 0.05 > ent.pos[1] else -2.2
            np_, nv, og, hit = move_entity(world, ent.pos, ent.vel, dt, gravity=False)
            ent.pos, ent.vel = np_, nv
            if abs(ent.pos[1] - ty) < 0.15 and dist < 0.4:
                self.i += 1
            return "moving"
        if dist > 1e-3:
            ent.vel[0] = dx / dist * min(sp, dist / dt if dt > 0 else sp)
            ent.vel[2] = dz / dist * min(sp, dist / dt if dt > 0 else sp)
            ent.yaw = math.atan2(-dx, -dz)
        swim = "swim" in flag or is_water(world, int(math.floor(ent.pos[0])), int(math.floor(ent.pos[1] + 0.5)), int(math.floor(ent.pos[2])))
        if swim:
            ent.vel[1] = 1.6 if ts + 0.2 > ent.pos[1] else -0.4
            np_, nv, og, hit = move_entity(world, ent.pos, ent.vel, dt, gravity=False)
        elif (not ent.on_ground and holding_on(world, ent.pos)) or \
                (self.i > 0 and "ladder" in self.path[self.i - 1][4] and not standing(world, ent.pos)):
            # stepping off a ladder or scaffolding - onto a ledge or a roof: they hold on until their feet are on it
            # (climbing up to it first), instead of sliding down the rungs as they step across
            ent.vel[1] = max(-2.2, min(2.2, (ts - ent.pos[1]) * 6.0)) if abs(ts - ent.pos[1]) > 0.02 else 0.0
            np_, nv, og, hit = move_entity(world, ent.pos, ent.vel, dt, h=DUCK_H if ent.crouch else STAND_H, gravity=False)
        else:
            np_, nv, og, hit = move_entity(world, ent.pos, ent.vel, dt, h=DUCK_H if ent.crouch else STAND_H)
        ent.pos, ent.vel, ent.on_ground = np_, nv, og
        if hit and og and (ts - ent.pos[1]) > 0.6:
            ent.vel[1] = HOP_V  # hop onto a ledge: apex ~1.25 blocks, a little margin over one block
        # waypoint reached?
        if dist < 0.35 and abs(ent.pos[1] - ts) < 0.7:
            self.i += 1
            self.progress_t = 0.0
            if self.i >= len(self.path):
                self.done = True
                ent.vel[0] = ent.vel[2] = 0.0
                return "arrived"
        # stuck detection (relative to their pace: someone hobbling on a hurt leg at 0.4 m/s is slow, not stuck)
        if self.last_d is not None and self.last_d - dist < min(0.02, sp * dt * 0.4):
            self.progress_t += dt
        else:
            self.progress_t = 0.0
        self.last_d = dist
        if self.progress_t > 2.0:
            return "stuck"
        return "moving"

    def release_doors(self, world, ent=None):
        for d in self.opened:
            bid = world.get(*d)
            if bid and B.SHAPE[bid] == "door":
                m = world.get_meta(*d)
                if m & 4:
                    world.set(d[0], d[1], d[2], bid, (m & ~4) | (LOCKED if d in self.relock else 0), ("npc", getattr(ent, "id", None)))
        self.opened = []
        self.relock = set()
