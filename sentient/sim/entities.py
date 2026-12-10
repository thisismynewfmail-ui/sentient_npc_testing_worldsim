"""Light-weight world entities: dropped items, projectiles, falling blocks.

Creatures and NPCs live in their own managers; this module handles the
simple physical objects that NPCs and the player can see, pick up and throw
(sticks from broken trees, rocks, dropped loot...).
"""
import itertools
import math
import random

from ..world import blocks as B

_ids = itertools.count(1)
GRAV = 22.0


def _solid(world, x, y, z):
    v = world.get(int(math.floor(x)), int(math.floor(y)), int(math.floor(z)))
    if v is None:
        return True  # unloaded: treat as solid so things do not fall through
    return v > 0 and B.SOLID[v] and B.SHAPE[v] not in ("carpet", "layer", "door", "fence", "pane", "gate", "torch", "sign")


_TOPS = {}


def _top(world, x, y, z):
    """Height of the top of what a falling item lands on in this (solid) cell: 1.0 for a full block, 0.5 for a
    bottom slab, and so on."""
    xi, yi, zi = int(math.floor(x)), int(math.floor(y)), int(math.floor(z))
    v = world.get(xi, yi, zi)
    if not v:
        return 1.0
    key = (v, world.get_meta(xi, yi, zi))
    t = _TOPS.get(key)
    if t is None:
        try:
            boxes = B.collision_boxes(v, key[1])
        except Exception:
            boxes = ()
        t = _TOPS[key] = max([b[4] for b in boxes] or [1.0])
    return t


class ItemEntity:
    __slots__ = ("id", "item", "pos", "vel", "age", "owner", "pickup_delay", "thrown_by", "rest")

    def __init__(self, item, pos, vel=None, owner=None, pickup_delay=0.6, thrown_by=None):
        self.id = "i%d" % next(_ids)
        self.item = item
        self.pos = list(pos)
        self.vel = list(vel or (random.uniform(-1.5, 1.5), 3.0, random.uniform(-1.5, 1.5)))
        self.age = 0.0
        self.owner = owner           # who owns the item (theft if someone else takes it)
        self.pickup_delay = pickup_delay
        self.thrown_by = thrown_by
        self.rest = False

    def step(self, world, dt):
        self.age += dt
        self.pickup_delay = max(0.0, self.pickup_delay - dt)
        if self.rest and not _solid(world, self.pos[0], self.pos[1] - 0.05, self.pos[2]):
            self.rest = False
        if self.rest:
            return
        self.vel[1] -= GRAV * dt
        for axis in (0, 2):
            np_ = list(self.pos)
            np_[axis] += self.vel[axis] * dt
            if _solid(world, np_[0], np_[1], np_[2]):
                self.vel[axis] *= -0.25
            else:
                self.pos[axis] = np_[axis]
        ny = self.pos[1] + self.vel[1] * dt
        if self.vel[1] < 0:
            land = self._landing(world, ny)
            if land is not None:
                # down onto the ground: set it on the surface it hit, in that same tick (no hovering above it and
                # dropping again in little hops)
                self.pos[1] = land
                self.vel[1] = 0.0
                self.vel[0] *= 0.5
                self.vel[2] *= 0.5
                if abs(self.vel[0]) + abs(self.vel[2]) < 0.05:
                    self.vel[0] = self.vel[2] = 0.0
                    self.rest = True
            else:
                self.pos[1] = ny
        elif _solid(world, self.pos[0], ny, self.pos[2]):
            self.vel[1] *= -0.25                     # up against a ceiling
        else:
            self.pos[1] = ny
        self.vel[0] *= (1 - 2.0 * dt)
        self.vel[2] *= (1 - 2.0 * dt)
        if self.pos[1] < -5:
            self.pos[1] = -5
            self.rest = True

    def _landing(self, world, ny):
        """Where an item falling from its height to ny this tick comes down: the top of the first solid thing in the
        cells it passes through (a fast fall can cross more than one cell in a tick), or None if nothing is in the way.
        An item already stuck inside a block stays where it is (as it always did)."""
        x, z, y = self.pos[0], self.pos[2], self.pos[1]
        for cy in range(int(math.floor(y)), int(math.floor(ny)) - 1, -1):
            if not _solid(world, x, cy, z):
                continue
            surf = cy + _top(world, x, cy, z)
            if surf > y + 1e-6:
                return math.floor(y) + 0.001 if _solid(world, x, y - 0.01, z) else y     # inside it: stays put
            if ny < surf:
                return surf + 0.001
            return None                              # above a slab or a step in its cell: still falling onto it
        return None

    def snapshot(self):
        d = {"id": self.id, "type": "item", "k": self.item["k"], "n": self.item["n"], "p": [round(c, 2) for c in self.pos],
             "col": self.item.get("col"), "q": self.item.get("q")}
        if not self.rest:
            # in flight or sliding: its velocity (blocks/s; gravity GRAV pulls vy down) so the browser can carry it
            # smoothly between snapshots instead of drawing straight chords and holding it in the air
            d["v"] = [round(c, 2) for c in self.vel]
        return d


class EntityManager:
    def __init__(self, session):
        self.s = session
        self.items = {}

    def drop(self, item, pos, vel=None, owner=None, delay=0.6, thrown_by=None):
        e = ItemEntity(item, pos, vel, owner, delay, thrown_by)
        self.items[e.id] = e
        return e

    def step(self, dt):
        world = self.s.world
        dead = []
        for e in self.items.values():
            e.step(world, dt)
            if e.age > 1800 and not e.item.get("fav"):
                dead.append(e.id)
        for i in dead:
            self.items.pop(i, None)

    def near(self, pos, radius):
        r2 = radius * radius
        out = []
        for e in self.items.values():
            d = (e.pos[0] - pos[0]) ** 2 + (e.pos[1] - pos[1]) ** 2 + (e.pos[2] - pos[2]) ** 2
            if d <= r2:
                out.append((d, e))
        out.sort(key=lambda t: t[0])
        return [e for _, e in out]

    def remove(self, eid):
        return self.items.pop(eid, None)

    def to_json(self):
        return [{"item": e.item, "pos": e.pos, "owner": e.owner} for e in self.items.values() if e.age < 1700]

    def load(self, data):
        for d in data or []:
            e = self.drop(d["item"], d["pos"], (0, 0, 0), d.get("owner"), 0)
            e.rest = True
