"""Creatures: wildlife, livestock, pets, and the things that come out at night.

Wildlife spawns from chunk generation by biome (deer, wolves, bears, boars,
camels, crocodiles...), pets follow their owners, and at night the dead rise
near graveyards and crypts while creatures of the night prowl the dark;
crawlers lurk in the deep caverns.  Every animal carries a genome (coat,
size, temper, speed, yield) so animals can be bred like plants and people.
"""
import itertools
import math
import random

from ..core.rng import hash64, clamp
from ..world import blocks as B
from ..life.body import Body
from ..life.genome import random_animal, animal_phenotype, Genome
from ..items import items as I
from ..ai import nav
from ..ai import perception as P

_ids = itertools.count(1)

SPECIES = {
    # name: size (half width, height), speed, hp mass, damage, temper (prey/neutral/predator/hostile/undead), model, base colour, drops
    "deer": (0.45, 1.4, 4.2, 70, 3, "prey", "quadruped", (150, 110, 70), [("raw_venison", 2), ("hide", 1)]),
    "rabbit": (0.2, 0.45, 4.8, 3, 0, "prey", "small", (170, 150, 120), [("raw_rabbit", 1)]),
    "horse": (0.55, 1.7, 5.5, 400, 4, "neutral", "quadruped", (110, 80, 50), [("hide", 2)]),
    "boar": (0.45, 0.95, 3.8, 90, 6, "neutral", "quadruped", (90, 70, 60), [("raw_pork", 2), ("hide", 1)]),
    "wolf": (0.35, 0.9, 5.0, 40, 7, "predator", "quadruped", (120, 120, 120), [("fur", 1), ("bone", 1)]),
    "fox": (0.25, 0.6, 5.0, 8, 3, "prey", "quadruped", (200, 110, 50), [("fur", 1)]),
    "bear": (0.6, 1.5, 4.0, 250, 14, "predator", "quadruped", (80, 60, 40), [("fur", 2), ("raw_beef", 2)]),
    "polar_bear": (0.65, 1.6, 4.0, 300, 16, "predator", "quadruped", (235, 235, 230), [("fur", 3)]),
    "goat": (0.35, 0.9, 4.0, 40, 3, "neutral", "quadruped", (210, 200, 180), [("raw_mutton", 1), ("milk", 1)]),
    "camel": (0.55, 2.0, 3.5, 450, 3, "neutral", "quadruped", (200, 170, 110), [("hide", 2)]),
    "scorpion": (0.3, 0.35, 3.0, 2, 5, "predator", "insect", (40, 30, 20), [("snake_venom", 1)]),
    "vulture": (0.3, 0.7, 4.5, 8, 2, "neutral", "bird", (60, 50, 50), [("feather", 2)]),
    "lion": (0.5, 1.2, 5.5, 180, 15, "predator", "quadruped", (200, 160, 90), [("fur", 2)]),
    "parrot": (0.15, 0.4, 4.0, 1, 0, "prey", "bird", (40, 180, 60), [("feather", 2)]),
    "jaguar": (0.45, 0.9, 6.0, 90, 12, "predator", "quadruped", (190, 150, 60), [("fur", 2)]),
    "frog": (0.15, 0.25, 3.0, 1, 0, "prey", "small", (60, 140, 60), []),
    "crocodile": (0.6, 0.6, 3.0, 300, 16, "predator", "reptile", (70, 90, 50), [("leather", 2)]),
    "rad_hound": (0.4, 0.9, 5.5, 45, 9, "hostile", "quadruped", (120, 90, 80), [("bone", 2), ("scrap_metal", 1)]),
    "scavenger_rat": (0.25, 0.4, 4.5, 3, 3, "hostile", "small", (90, 80, 70), []),
    "crab": (0.25, 0.3, 2.5, 2, 2, "neutral", "insect", (200, 90, 50), []),
    "fish": (0.25, 0.3, 3.0, 2, 0, "prey", "fish", (120, 150, 170), [("raw_trout", 1)]),
    "bee": (0.1, 0.15, 3.0, 0.1, 1, "neutral", "insect", (230, 190, 40), []),
    "spider": (0.5, 0.7, 4.5, 25, 6, "predator", "insect", (40, 40, 50), [("thread", 3)]),
    "cow": (0.55, 1.4, 2.5, 500, 3, "neutral", "quadruped", (120, 100, 90), [("raw_beef", 3), ("hide", 1)]),
    "sheep": (0.45, 1.1, 2.8, 70, 1, "prey", "quadruped", (235, 235, 225), [("raw_mutton", 2), ("wool", 2)]),
    "pig": (0.45, 0.9, 2.8, 100, 2, "neutral", "quadruped", (230, 160, 160), [("raw_pork", 2)]),
    "chicken": (0.2, 0.5, 3.0, 2, 0, "prey", "bird", (240, 240, 230), [("raw_chicken", 1), ("feather", 1), ("egg", 1)]),
    "dog": (0.3, 0.75, 5.5, 25, 6, "pet", "quadruped", (150, 110, 70), []),
    "cat": (0.2, 0.45, 5.0, 4, 3, "pet", "quadruped", (120, 120, 120), []),
    # the dead and the things of the night and the depths
    "risen_dead": (0.3, 1.8, 2.4, 60, 7, "undead", "biped", (110, 130, 100), [("bone", 2)]),
    "skeleton": (0.3, 1.8, 3.0, 40, 6, "undead", "biped", (220, 220, 210), [("bone", 3), ("arrow", 2)]),
    "ghoul": (0.35, 1.7, 4.2, 70, 10, "undead", "biped", (90, 100, 110), [("bone", 2)]),
    "night_stalker": (0.4, 2.1, 5.2, 90, 13, "hostile", "biped", (30, 30, 40), [("fur", 1)]),
    "cave_crawler": (0.5, 0.8, 4.6, 60, 9, "hostile", "insect", (70, 60, 80), [("glowcap", 1), ("thread", 2)]),
}
NIGHT_KINDS = ["risen_dead", "skeleton", "ghoul", "night_stalker"]


class Creature:
    def __init__(self, species, pos, genome=None, owner=None, home=None, rng=None):
        rng = rng or random
        self.id = "c%d" % next(_ids)
        self.species = species
        sp = SPECIES[species]
        self.w, self.h, self.base_speed, mass, self.dmg, self.temper, self.model, self.color, self.drops = sp
        self.genome = genome or random_animal(rng)
        self.phen = animal_phenotype(self.genome, self.color)
        self.size = self.phen["size"] if species not in NIGHT_KINDS else 1.0
        self.body = Body(mass=mass * self.size, height=self.h * self.size, fitness=0.7, sex=self.genome.sex, age=3, species=species)
        self.pos = list(pos)
        self.vel = [0.0, 0.0, 0.0]
        self.yaw = rng.random() * math.tau
        self.on_ground = False
        self.owner = owner
        self.home = home
        self.state = "idle"
        self.target = None
        self.mover = None
        self.timer = rng.uniform(0, 3)
        self.cool = 0.0
        self.anim = "idle"
        self.crouch = False
        self.fed = 0.0
        self.age_t = 0.0
        self.name = None
        self.tamed = owner is not None
        self.repath = 0.0

    @property
    def alive(self):
        return self.body.alive

    @property
    def hostile(self):
        return self.temper in ("hostile", "undead") or (self.temper == "predator" and self.state == "hunt")

    def label(self):
        return self.name or self.species.replace("_", " ")

    def combatant(self):
        sp = SPECIES.get(self.species)
        bite = sp[4] if sp else 6
        out = {"id": self.id, "skills": {"unarmed": 0.5}, "stats": {"agility": 0.5 * self.phen.get("speed", 1.0), "strength": 0.6},
               "body": self.body, "outfit": {}, "held": {"k": "_claws"}, "pos": self.pos, "name": "the " + self.label(),
               "dmg_scale": max(0.1, bite / 6.0) * self.phen.get("size", 1.0)}
        if sp and (sp[6] in ("small", "insect") or sp[1] < 0.5):
            out["parts"] = ["l_shin", "r_shin", "l_foot", "r_foot"] + (["l_thigh", "r_thigh"] if sp[1] >= 0.35 else [])
        return out

    def to_json(self):
        return {"species": self.species, "pos": self.pos, "genome": self.genome.to_json(), "owner": self.owner, "name": self.name,
                "tamed": self.tamed, "home": self.home}


class CreatureManager:
    def __init__(self, session):
        self.s = session
        self.items = {}
        self.rng = random.Random(hash64(session.seed, "creatures"))
        self.timer = 0.0
        self.night_timer = 0.0
        session.chunk_hooks.append(self._on_chunk)
        I.ITEMS.setdefault("_claws", {"key": "_claws", "name": "claws", "cat": "weapon", "stack": 1, "value": 0, "weight": 0, "tags": [],
                                      "sprite": {"t": "lump", "c": ["#000"]},
                                      "weapon": {"dmg": 6, "type": "bite", "skill": "unarmed", "reach": 1.8, "speed": 0.9}})

    def _on_chunk(self, ch):
        for sp in ch.spawns:
            if sp.get("type") == "creature" and len(self.items) < 140:
                species = sp["species"]
                if species not in SPECIES:
                    continue
                self.add(species, (sp["x"], sp["y"], sp["z"]))
            elif sp.get("type") == "structure" and sp.get("kind") == "crypt":
                pass
        ch.spawns = []

    def add(self, species, pos, owner=None, genome=None):
        c = Creature(species, pos, genome, owner, rng=self.rng)
        self.items[c.id] = c
        return c

    def spawn_pet(self, player, rng):
        species = rng.choice(["dog", "dog", "cat"])
        c = self.add(species, (player.pos[0] + 1.5, player.pos[1], player.pos[2] + 1.0), owner=player.id)
        c.name = rng.choice(["Biscuit", "Rusty", "Pip", "Shadow", "Maple", "Bolt", "Clover", "Pepper", "Scout", "Juniper"])
        player.pets.append({"id": c.id, "species": species, "name": c.name, "genome": c.genome.to_json()})

    def get(self, cid):
        return self.items.get(cid)

    def near(self, pos, r):
        out = []
        for c in self.items.values():
            if c.alive and math.dist(c.pos, pos) <= r:
                out.append(c)
        return out

    def kill(self, c, killer=None):
        c.body.alive = False
        c.anim = "dead"
        for k, n in c.drops:
            if I.get(k):
                self.s.entities.drop(I.make(k, max(1, int(round(n * c.size)))), (c.pos[0], c.pos[1] + 0.4, c.pos[2]))
        if c.owner == self.s.player.id:
            self.s.notify("death", "Your %s %s has died." % (c.species, c.name or ""))

    def drag(self, cid, pos):
        c = self.items.get(cid)
        if c and pos:
            c.pos = [float(pos[0]), float(pos[1]), float(pos[2])]
            c.vel = [0.0, 0.0, 0.0]
            c.mover = None

    def breed(self, a, b):
        """Feed two animals of the same species: they produce offspring with a crossed genome."""
        if a.species != b.species or a.genome.sex == b.genome.sex:
            return None
        mother = a if a.genome.sex == "f" else b
        g = mother.genome.cross(b if mother is a else a, self.rng)
        baby = self.add(a.species, a.pos, owner=a.owner, genome=g)
        baby.size *= 0.5
        return baby

    def use_item(self, conn, inst, msg):
        if inst["k"] != "animal_feed":
            return False
        p = self.s.player
        near = [c for c in self.near(p.pos, 4) if c.temper in ("neutral", "prey", "pet") and c.alive]
        if not near:
            return False
        c = min(near, key=lambda c: math.dist(c.pos, p.pos))
        c.fed = self.s.clock.t
        c.tamed = True
        c.owner = c.owner or p.id
        inst["n"] -= 1
        if inst["n"] <= 0:
            p.inv.slots[p.hotbar] = None
        mates = [o for o in near if o is not c and o.species == c.species and self.s.clock.t - o.fed < 60]
        if mates:
            baby = self.breed(c, mates[0])
            if baby:
                self.s.notify("animal", "A baby %s is born!" % c.species)
        self.s.push_inventory(conn)
        return True

    # ------------------------------------------------------------------
    def step(self, dt):
        s = self.s
        p = s.player
        self.timer += dt
        self.night_timer += dt
        if self.night_timer > 6.0:
            self.night_timer = 0.0
            self._night_spawns()
        dead = []
        for c in self.items.values():
            if not c.alive:
                c.age_t += dt
                if c.age_t > 120:
                    dead.append(c.id)
                continue
            d = math.dist(c.pos, p.pos)
            if d > 140 and c.owner != p.id:
                dead.append(c.id)
                continue
            if s.world.get_chunk(int(c.pos[0]) >> 4, int(c.pos[2]) >> 4) is None:
                continue
            if c.temper == "undead" and not s.clock.is_night() and s.weather.env_at(c.pos).get("sheltered") is False:
                c.body.hit("chest", 4 * dt, "burn")  # the dead burn in daylight
            self._think(c, dt, d)
            self._move(c, dt)
            if c.body.tick(dt, {"temp_c": 15}, dt / 50.0):
                if not c.body.alive:
                    self.kill(c)
        for cid in dead:
            self.items.pop(cid, None)

    def _night_spawns(self):
        s = self.s
        if not s.clock.is_night() or len([c for c in self.items.values() if c.temper in ("undead", "hostile")]) > 18:
            return
        p = s.player
        rng = self.rng
        # graveyards and crypts near the player call up the dead (only with the setting on: off by default)
        for t in (s.towns if getattr(s, "grave_zombies", False) else ()):
            if math.hypot(t["x"] - p.pos[0], t["z"] - p.pos[2]) > 140:
                continue
            for e in s.townreg.buildings.get(t["id"], []):
                for a in e.get("anchors", []):
                    if a["k"] == "haunt" and rng.random() < 0.12 and math.dist(a["p"], p.pos) < 100:
                        cell = nav.nearest_standable(s.world, a["p"][0] + rng.randint(-3, 3), a["p"][1], a["p"][2] + rng.randint(-3, 3), 3)
                        if cell:
                            self.add(rng.choice(["risen_dead", "risen_dead", "skeleton", "ghoul"]), (cell[0] + 0.5, cell[1], cell[2] + 0.5))
        # creatures of the night roam the dark wilderness
        if rng.random() < 0.35:
            ang = rng.random() * math.tau
            r = rng.uniform(28, 48)
            x, z = int(p.pos[0] + math.cos(ang) * r), int(p.pos[2] + math.sin(ang) * r)
            y = s.world.surface_y(x, z)
            if y is not None and y != 255 and s.townreg.town_at(x, z) is None:
                cell = nav.nearest_standable(s.world, x, y + 1, z, 2)
                if cell:
                    self.add(rng.choice(NIGHT_KINDS + ["night_stalker"]), (cell[0] + 0.5, cell[1], cell[2] + 0.5))
        # the depths: crawlers in dark caves below the player
        if p.pos[1] < 40 and rng.random() < 0.3:
            for _ in range(6):
                x, y, z = int(p.pos[0] + rng.randint(-20, 20)), int(p.pos[1] + rng.randint(-6, 6)), int(p.pos[2] + rng.randint(-20, 20))
                ok = nav.node_ok(s.world, x, y, z)
                if ok:
                    self.add("cave_crawler", (x + 0.5, y, z + 0.5))
                    break

    def _targets(self, c):
        s = self.s
        out = [(s.player.id, s.player.pos, s.player.body.alive)]
        for n in s.npcs.active.values():
            out.append((n.id, n.pos, n.alive))
        return out

    def _think(self, c, dt, dplayer):
        s = self.s
        c.timer -= dt
        c.cool -= dt
        p = s.player
        if c.owner == p.id and getattr(c, "stay", False):
            c.state = "idle"
            return
        if c.temper == "pet" and c.owner == p.id:
            if dplayer > 4:
                c.state, c.target = "follow", p.id
            elif c.state == "follow":
                c.state = "idle"
            return
        if c.temper in ("hostile", "undead") or (c.temper == "predator" and (s.clock.is_night() or c.body.hunger > 0.5)):
            best = None
            night = s.clock.is_night()
            given_up = getattr(c, "given_up", {})
            for tid, pos, alive in self._targets(c):
                if not alive or given_up.get(tid, 0) > s.clock.t:
                    continue
                d = math.dist(pos, c.pos)
                if d < (24 if c.temper != "predator" else 14) and (best is None or d < best[0]):
                    # the things of the night keep out of the light: whoever stands by a lamp, a torch or a lit
                    # window at night is left alone (lit town streets and homes are safe)
                    if night and c.temper in ("hostile", "undead"):
                        if not hasattr(self, "_light_cache") or self._light_t != s.tick_n // 40:
                            self._light_cache, self._light_t = {}, s.tick_n // 40
                        if P.light_at(s.world, pos, s.clock.daylight(), self._light_cache) >= 0.45:
                            continue
                    best = (d, tid)
            if best:
                # prey that stays out of reach (behind a door, up a wall) is given up on for a while
                if c.state == "hunt" and c.target == best[1]:
                    c.hunt_t = getattr(c, "hunt_t", 0.0) + dt
                    if best[0] < getattr(c, "hunt_best", 1e9) - 0.75:
                        c.hunt_best, c.hunt_t = best[0], 0.0
                    if c.hunt_t > 25.0:
                        c.__dict__.setdefault("given_up", {})[best[1]] = s.clock.t + 300.0
                        c.state, c.target, c.hunt_t, c.hunt_best = "wander", None, 0.0, 1e9
                        c.timer = self.rng.uniform(8, 16)
                        return
                else:
                    c.hunt_t, c.hunt_best = 0.0, best[0]
                c.state, c.target = "hunt", best[1]
                return
            if c.state == "hunt":
                c.state, c.target = "wander", None          # the quarry got away (or into the light)
        if c.temper == "prey":
            for tid, pos, alive in self._targets(c):
                d = math.dist(pos, c.pos)
                if d < 9 and alive and not (tid == p.id and p.crouch and d > 4):
                    c.state, c.target = "flee", tid
                    return
        if c.body.health() < 0.5 and c.temper not in ("undead", "hostile"):
            c.state = "flee"
            return
        if c.temper == "hostile" and c.species not in NIGHT_KINDS and c.body.health() < 0.4:
            c.state = "flee"                        # a wounded beast slinks off (guards can drive them away)
            if c.target is None:
                c.target = s.player.id
            return
        if c.timer <= 0:
            c.timer = self.rng.uniform(3, 9)
            c.state = self.rng.choice(["idle", "wander", "wander", "graze"])
            c.target = None
            c.mover = None

    def _move(self, c, dt):
        s = self.s
        speed = c.base_speed * c.phen.get("speed", 1.0) * (0.45 if c.state in ("wander", "graze") else 1.0)
        tgt = None
        if c.target:
            tp = s.npcs.entity_pos(c.target)
            if tp:
                tgt = tp
        if c.state == "hunt" and tgt:
            d = math.dist(tgt, c.pos)
            if d < c.w + 1.4 and c.cool <= 0:
                c.cool = 1.2
                c.anim = "attack"
                s.npcs.attack(c, c.target)
                c.vel[0] = c.vel[2] = 0.0
            else:
                self._steer(c, tgt, speed, dt)
                c.anim = "run"
        elif c.state == "follow" and tgt:
            if math.dist(tgt, c.pos) > 2.5:
                self._steer(c, tgt, speed * 0.9, dt)
                c.anim = "run" if math.dist(tgt, c.pos) > 7 else "walk"
            else:
                c.vel[0] = c.vel[2] = 0.0
                c.anim = "idle"
        elif c.state == "flee" and tgt:
            away = [c.pos[0] * 2 - tgt[0], c.pos[1], c.pos[2] * 2 - tgt[2]]
            self._steer(c, away, speed, dt)
            c.anim = "run"
            if math.dist(tgt, c.pos) > 20:
                c.state = "idle"
        elif c.state == "wander":
            if c.mover is None or self.rng.random() < 0.01:
                ang = self.rng.random() * math.tau
                c.goal = [c.pos[0] + math.cos(ang) * 6, c.pos[1], c.pos[2] + math.sin(ang) * 6]
                c.mover = True
            self._steer(c, c.goal, speed, dt)
            c.anim = "walk"
        else:
            c.vel[0] *= 0.6
            c.vel[2] *= 0.6
            c.anim = "graze" if c.state == "graze" else "idle"
        if c.model == "fish":
            c.vel[1] = 0.0
            p, v, og, hit = nav.move_entity(s.world, c.pos, c.vel, dt, w=c.w, h=c.h, gravity=False)
            if s.world.get(int(math.floor(p[0])), int(math.floor(p[1])), int(math.floor(p[2]))) != B.bid("water"):
                c.vel[0] = -c.vel[0]
                c.vel[2] = -c.vel[2]
                return
        else:
            p, v, og, hit = nav.move_entity(s.world, c.pos, c.vel, dt, w=min(c.w, 0.45), h=max(0.3, min(c.h, 1.9)))
            if hit and og:
                v[1] = 6.5  # hop over a block
        c.pos, c.vel, c.on_ground = p, v, og

    def _steer(self, c, tgt, speed, dt):
        dx, dz = tgt[0] - c.pos[0], tgt[2] - c.pos[2]
        d = math.hypot(dx, dz)
        if d < 1e-3:
            return
        c.vel[0] = dx / d * speed
        c.vel[2] = dz / d * speed
        c.yaw = math.atan2(-dx, -dz)

    def snapshots(self, ppos):
        out = []
        for c in self.items.values():
            if math.dist(c.pos, ppos) > 72:
                continue
            out.append({"id": c.id, "type": "creature", "sp": c.species, "model": c.model, "p": [round(v, 3) for v in c.pos],
                        "yaw": round(c.yaw, 3), "anim": c.anim, "dead": not c.alive, "size": round(c.size, 2), "coat": c.phen["coat"],
                        "spots": c.phen["spots"], "hp": round(c.body.health(), 2), "name": c.name, "hostile": c.hostile,
                        "w": c.w, "h": c.h, "owner": c.owner})
        return out

    def save(self):
        pass

    def restore(self):
        p = self.s.player
        for pet in p.pets:
            g = Genome.from_json(pet.get("genome"))
            c = self.add(pet["species"], (p.pos[0] + 1, p.pos[1], p.pos[2] + 1), owner=p.id, genome=g)
            c.name = pet.get("name")
            pet["id"] = c.id

    def on_message(self, conn, msg):
        if msg.get("t") == "attack_creature":
            c = self.items.get(msg.get("id"))
            if c and math.dist(c.pos, self.s.player.pos) < 6:
                self.s.npcs.attack(self.s.player, c.id)
                if c.temper in ("neutral", "predator"):
                    c.state, c.target = "hunt", self.s.player.id
            return True
        return False
