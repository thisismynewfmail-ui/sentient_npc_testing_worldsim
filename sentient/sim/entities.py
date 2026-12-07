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
        for axis in (0, 2, 1):
            np_ = list(self.pos)
            np_[axis] += self.vel[axis] * dt
            if _solid(world, np_[0], np_[1] + (0.0 if axis != 1 else 0.0), np_[2]):
                if axis == 1 and self.vel[1] < 0:
                    self.pos[1] = math.floor(self.pos[1]) + 0.001 if _solid(world, self.pos[0], self.pos[1] - 0.01, self.pos[2]) else self.pos[1]
                    self.vel[1] = 0.0
                    self.vel[0] *= 0.5
                    self.vel[2] *= 0.5
                    if abs(self.vel[0]) + abs(self.vel[2]) < 0.05:
                        self.rest = True
                else:
                    self.vel[axis] *= -0.25
            else:
                self.pos[axis] = np_[axis]
        self.vel[0] *= (1 - 2.0 * dt)
        self.vel[2] *= (1 - 2.0 * dt)
        if self.pos[1] < -5:
            self.pos[1] = -5
            self.rest = True

    def snapshot(self):
        return {"id": self.id, "type": "item", "k": self.item["k"], "n": self.item["n"], "p": [round(c, 2) for c in self.pos],
                "col": self.item.get("col"), "q": self.item.get("q")}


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
