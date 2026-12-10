"""Creatures: wildlife, livestock, pets, and the things that come out at night.

Every species is described by data in sentient/world/fauna.py (body, diet, social life, waking hours, habitat, senses,
temper, drops, whether it can be kept); the generators place groups of them by biome.  The wild ones live in groups
with home ranges and regional populations (sentient/sim/ecology.py) and behave by sentient/sim/wildlife.py: herds
graze and move together, packs stalk and chase their prey, prey see and hear what hunts them - people too - and
run as one, everything rests at its own hours in cover, drinks at water and keeps off cliffs, lava and deep water.
Pets follow their owners; at night the dead rise near graveyards and crypts (with the setting on) while creatures
of the night prowl the dark, and crawlers lurk in the deep caverns.  Every animal carries a genome (coat, size,
temper, speed, yield) so animals can be bred like plants and people.

Keeping the tick cheap: animals near the player (NEAR_R) think a few times a second and move every tick; farther
ones move every fourth tick and sense rarely; whole groups beyond FOLD_R are folded into summaries that cost nothing
and unfold again within LIVE_R.  A spatial grid (GRID blocks to a cell) answers "who is near" for animals and NPCs.

Towns are where people are safe: a pack of hostile animals (rad hounds, scavenger rats) never makes its home in a town
or the open land kept round it (TOWN_MARGIN; `_clear_home` moves it out when its land is stocked), nor does a wild
animal that goes for whoever comes near it (bees, a bear, crabs, scorpions, crocodiles: TERRITORY_MARGIN), and no wild
animal hunts or charges a person in a town (see sentient/sim/wildlife.py).  Raids are the exception the world director announces: their
creatures (`raids`) come for one town, for a while, and withdraw before it is lost (`raid_over`).

Saving: creatures.json holds the regions (which chunks' animals were taken, capacities, places), every group (with
the folded ones' animals) and every live wild or kept animal - position, genome, group, needs, injuries.  A world
saved before this keeps working: its pets come back beside the player and its land is stocked as it loads.
"""
import math
import os
import json
import random

from ..core.rng import hash64, clamp
from ..world import blocks as B
from ..world import fauna as FA
from ..world.worldmap import SEA
from ..life.body import Body
from ..life.genome import random_animal, animal_phenotype, Genome
from ..items import items as I
from ..ai import nav
from ..persist import writer
from . import ecology as ECO
from .clock import DAY_SECONDS
from .wildlife import WildMind

# name: size (half width, height), speed, hp mass, damage, temper (prey/neutral/predator/hostile/undead/pet), model,
# base colour, drops - built from the catalogue (sentient/world/fauna.py), where each species is described in full
SPECIES = FA.legacy_table()
NIGHT_KINDS = ["risen_dead", "skeleton", "ghoul", "night_stalker"]

NEAR_R = 64.0          # full behaviour within this distance of the player
LIVE_R = 96.0          # folded groups unfold within this distance
FOLD_R = 128.0         # live groups farther than this are folded away
DROP_R = 140.0         # animals outside the ecology (night things, raiders) are gone beyond this
MAX_LIVE = 220         # live wild animals at most (the nearest groups first)
UNFOLD_PER_PASS = 4    # groups unfolded per pass (twice a second): a burst of new land never stalls a tick
GRID = 32              # spatial grid cell (blocks)
SAVE_FILE = "creatures.json"
TOWN_MARGIN = 24.0     # open land kept between a town's edge (its radius x 1.1) and the dens and wanderings of hostile packs
TERRITORY_MARGIN = 8.0  # ... and the homes and wanderings of wild animals that go for whoever comes near (bees, a bear)
TOWN_EDGE = 6.0        # past a town's edge by this much a hunt for a person is broken off (people are safe in town)
RAID_TIME = 110.0      # seconds of play a raid's creatures keep at a town before they withdraw (about two game hours)
RAID_TOLL = 0.1        # ... or once it has cost the town this share of its people (at least one): a raid never wipes a town out

_next = [1]


def _new_id():
    i = _next[0]
    _next[0] += 1
    return "c%d" % i


def _bump_ids(cid):
    """Restored ids stay theirs: new animals get numbers above every restored one."""
    try:
        n = int(str(cid)[1:])
    except (TypeError, ValueError):
        return
    if n >= _next[0]:
        _next[0] = n + 1


def _coat(base, genome, tint):
    """The coat colour of one animal: the species colour, varied by its genome as much as the species varies."""
    vals = []
    for ch in ("coat_r", "coat_g", "coat_b"):
        al = genome.loci.get(ch) or [0.5, 0.5]
        vals.append(sum(al) / 2.0)
    col = [int(clamp(base[i] / 255.0 * (1.0 - tint) + vals[i] * tint) * 255) for i in range(3)]
    return "#%02x%02x%02x" % tuple(col)


class Creature:
    def __init__(self, species, pos, genome=None, owner=None, home=None, rng=None, cid=None):
        rng = rng or random
        self.id = cid or _new_id()
        self.species = species
        self.spec = FA.get(species)
        sp = SPECIES[species]
        self.w, self.h, self.base_speed, mass, self.dmg, self.temper, self.model, self.color, self.drops = sp
        self.genome = genome or random_animal(rng)
        self.phen = animal_phenotype(self.genome, self.color)
        self.phen["coat"] = _coat(self.color, self.genome, self.spec["tint"])
        if self.spec["spots"] is not None:
            self.phen["spots"] = bool(self.spec["spots"])
        self.adult = self.phen["size"] if species not in NIGHT_KINDS else 1.0
        self.size = self.adult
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
        self.stay = None                 # kept animals: True stay put, False follow, None as their kind does
        # the life of a wild animal (sentient/sim/wildlife.py)
        self.herd = None                 # the group it belongs to (sentient/sim/ecology.py)
        self.born = None                 # clock time of birth (None: grown up when first met)
        self.hunger = rng.uniform(0.0, 0.3)
        self.thirst = rng.uniform(0.0, 0.45)
        self.stamina = self.spec["endurance"]
        self.alert = 0.0
        self.seen = None                 # (id, pos, distance, when) of what it last noticed
        self.wounds = 0.0                # bites taken from other animals (see fauna.kill_wounds)
        self.air = False                 # flying
        self.alt = 0.0                   # the height it flies at
        self.landing = False
        self.boost = 0.0                 # extra height to clear something in the way
        self.in_water = False
        self.shore = None
        self.shore_t = 0.0
        self.goal = None
        self.goal_t = 0.0
        self.safe = None
        self.settle = 0.0
        self.blocked = 0.0
        self.rest_walk = 0.0
        self.rest_best = 1e9
        self.drink_walk = 0.0
        self.drink_best = 1e9
        self.drink_try = 0
        self.drink_stall = 0.0
        self.warn_until = 0.0
        self.charge_until = 0.0
        self.calm_until = 0.0
        self.given_up = {}
        self.hunt_t = 0.0
        self.hunt_best = 1e9
        self.acc = 0.0
        self.body_dt = 0.0
        self.slot = int(hash64(self.id, "slot") % 8)
        self.transient = False           # outside the ecology and not kept: not saved, gone when far
        self.left = False                # (transient) gone off out of the world - a raider that withdrew
        self.eaten_by = None
        self.raid = None                 # the raid (CreatureManager.raids) it came with, if any
        self.grave = False               # risen from a town's graveyard (the grave setting): its haunt is the town

    @property
    def alive(self):
        return self.body.alive

    @property
    def hostile(self):
        """Dangerous to people right now: the hostile and the dead always; others while they hunt or charge a person."""
        if self.temper in ("hostile", "undead"):
            return True
        if self.state in ("hunt", "charge", "warn") and self.target is not None:
            return not str(self.target).startswith("c")
        return False

    def young(self, now):
        return self.born is not None and now - self.born < ECO.ADULT_DAYS * DAY_SECONDS

    def label(self):
        return self.name or self.species.replace("_", " ")

    def combatant(self):
        sp = SPECIES.get(self.species)
        bite = sp[4] if sp else 6
        out = {"id": self.id, "skills": {"unarmed": 0.5}, "stats": {"agility": 0.5 * self.phen.get("speed", 1.0), "strength": 0.6},
               "body": self.body, "outfit": {}, "held": {"k": "_claws"}, "pos": self.pos, "name": "the " + self.label(),
               "dmg_scale": max(0.1, bite / 6.0) * self.size}
        if sp and (sp[6] in ("small", "insect") or sp[1] < 0.5):
            out["parts"] = ["l_shin", "r_shin", "l_foot", "r_foot"] + (["l_thigh", "r_thigh"] if sp[1] >= 0.35 else [])
        return out

    def coat(self, season):
        c = FA.coat_for(self.species, season)
        return "#%02x%02x%02x" % tuple(c) if c else self.phen["coat"]

    # -- saving ------------------------------------------------------------------------
    def to_record(self):
        d = {"id": self.id, "sp": self.species, "pos": [round(v, 3) for v in self.pos], "yaw": round(self.yaw, 3),
             "g": self.genome.to_json(), "size": round(self.size, 3), "adult": round(self.adult, 3),
             "hunger": round(self.hunger, 3), "thirst": round(self.thirst, 3)}
        for k in ("owner", "name", "home", "herd", "born", "stay"):
            v = getattr(self, k)
            if v is not None:
                d[k] = v
        if self.tamed:
            d["tamed"] = True
        if self.body.health() < 0.995 or self.owner is not None:
            d["body"] = self.body.to_json()
        if self.wounds:
            d["wounds"] = round(self.wounds, 2)
        return d

    def to_json(self):
        return self.to_record()

    @classmethod
    def from_record(cls, d, rng=None, pos=None, seed=0):
        sp = d.get("sp") or d.get("species")
        if sp not in SPECIES:
            return None
        if d.get("g") or d.get("genome"):
            g = Genome.from_json(d.get("g") or d.get("genome"))
        else:
            # an animal of the land nobody had met yet: its genome follows from the world and its id
            g = random_animal(random.Random(hash64(seed, "animal", d.get("id"))), sex=ECO.record_sex(d) if d.get("sex") else None)
        c = cls(sp, pos or d.get("pos") or [0.0, 80.0, 0.0], g, d.get("owner"), d.get("home"), rng=rng, cid=d.get("id"))
        c.yaw = float(d.get("yaw", c.yaw) or 0.0)
        c.adult = float(d.get("adult", c.adult) or c.adult)
        c.size = float(d.get("size", c.adult) or c.adult)
        c.name = d.get("name")
        c.herd = d.get("herd")
        c.born = d.get("born")
        c.stay = d.get("stay")
        c.tamed = bool(d.get("tamed", c.owner is not None))
        c.hunger = float(d.get("hunger", c.hunger))
        c.thirst = float(d.get("thirst", c.thirst))
        c.wounds = float(d.get("wounds", 0.0) or 0.0)
        if d.get("body"):
            try:
                c.body = Body.from_json(d["body"])
            except Exception:
                pass
        elif c.size != c.adult:
            c.body = Body(mass=c.spec["mass"] * c.size, height=c.h * c.size, fitness=0.7, sex=c.genome.sex, age=1, species=sp)
        return c


class CreatureManager:
    NIGHT_KINDS = NIGHT_KINDS
    TOWN_MARGIN = TOWN_MARGIN
    TERRITORY_MARGIN = TERRITORY_MARGIN
    TOWN_EDGE = TOWN_EDGE

    def __init__(self, session):
        self.s = session
        self.items = {}
        self.rng = random.Random(hash64(session.seed, "creatures"))
        self.timer = 0.0
        self.night_timer = 0.0
        self.tick = 0
        self.rt = 0.0                    # seconds of play simulated here (behaviour timers run on this)
        self.eco = ECO.Ecology(self)
        self.mind = WildMind(self)
        self.grid = {}
        self._grid_tick = -1
        self._light = {}
        self._light_t = -1
        self._towns_idx = None
        self.raids = {}                  # raid id -> {"town", "start", "until", "t0", "toll", "cap", "over"} (not saved)
        self.perf = {"live": 0, "folded": 0, "ms": 0.0}
        session.chunk_hooks.append(self._on_chunk)
        I.ITEMS.setdefault("_claws", {"key": "_claws", "name": "claws", "cat": "weapon", "stack": 1, "value": 0, "weight": 0, "tags": [],
                                      "sprite": {"t": "lump", "c": ["#000"]},
                                      "weapon": {"dmg": 6, "type": "bite", "skill": "unarmed", "reach": 1.8, "speed": 0.9}})

    # ================================================================== the land's animals
    def _on_chunk(self, ch):
        """A chunk arrived: the first time ever, its spawn records become groups of animals (taken once - the
        records come back every time an untouched chunk is generated again, the animals must not)."""
        recs = [r for r in ch.spawns if r.get("type") == "creature"]
        if recs and not self.eco.is_seeded(ch.cx, ch.cz):
            self.eco.mark_seeded(ch.cx, ch.cz)
            groups = {}
            for r in recs:
                species = r.get("species")
                spec = FA.get(species)
                if species not in SPECIES or spec is None or not spec["wild"]:
                    continue
                key = (str(r.get("group") or "%d,%d" % (ch.cx, ch.cz)), species)
                groups.setdefault(key, []).append(r)
            for (gkey, species), lst in sorted(groups.items()):
                self._seed(species, gkey, lst)
        ch.spawns = []

    def _seed(self, species, gkey, recs):
        n = len(recs)
        x = sum(r["x"] for r in recs) / n
        z = sum(r["z"] for r in recs) / n
        y = max(r["y"] for r in recs)
        h = ECO.Herd(self.eco.new_id("%s.%s" % (gkey, species)), species, (x, y, z))
        moved = self._clear_home(h)
        if moved is None:
            return None                              # a hostile pack born in a town, with no open land for it near: none
        recs_out = []
        for i, r in enumerate(recs):
            sex = "f" if i == 0 else ("m" if i == 1 else self.rng.choice("fm"))
            px, py, pz = r["x"], r["y"], r["z"]
            if moved:
                px, py, pz = px + moved[0], h.home[1], pz + moved[2]          # moved out with their home
            recs_out.append({"id": _new_id(), "sp": species, "sex": sex, "pos": [round(px, 2), py, round(pz, 2)],
                             "yaw": round(self.rng.random() * math.tau, 2)})
        h.dormant = recs_out
        h.t = self.s.clock.t
        self.eco.add(h)
        self.eco.add_capacity(h, n)
        return h                                     # folded: the next pass unfolds it if the player is near

    def new_herd(self, species, site, n, base="x"):
        """A group that wandered in (see Ecology._arrive): folded until the player comes near.  None when it is a
        hostile pack whose place lies in a town with no open land for it near (see _clear_home)."""
        h = ECO.Herd(self.eco.new_id(base), species, site)
        if self._clear_home(h) is None:
            return None
        site = h.home
        recs = []
        for i in range(n):
            sex = "f" if i == 0 else ("m" if i == 1 else self.rng.choice("fm"))
            a = self.rng.random() * math.tau
            r = self.rng.uniform(0.0, 3.0)
            recs.append({"id": _new_id(), "sp": species, "sex": sex,
                         "pos": [round(site[0] + math.cos(a) * r, 2), site[1], round(site[2] + math.sin(a) * r, 2)], "yaw": round(a, 2)})
        h.dormant = recs
        h.t = self.s.clock.t
        self.eco.add(h)
        return h

    def birth(self, h):
        """A young one is born into a group (live: beside its mother; folded: into the summary)."""
        now = self.s.clock.t
        rng = self.rng
        if h.dormant is not None:
            mothers = [r for r in h.dormant if ECO.record_sex(r) == "f"] or h.dormant
            mo = rng.choice(mothers)
            pos = list(mo.get("pos") or h.home)
            h.dormant.append({"id": _new_id(), "sp": h.species, "sex": rng.choice("fm"),
                              "pos": [round(pos[0] + rng.uniform(-1, 1), 2), pos[1], round(pos[2] + rng.uniform(-1, 1), 2)],
                              "born": now, "size": round(0.45 * (1.0 + rng.uniform(-0.05, 0.05)), 3), "yaw": 0.0})
            return None
        members = [self.items.get(cid) for cid in h.members]
        members = [c for c in members if c is not None and c.alive]
        if not members:
            return None
        mothers = [c for c in members if c.genome.sex == "f" and not c.young(now)] or members
        mo = rng.choice(mothers)
        fathers = [c for c in members if c.genome.sex == "m" and not c.young(now)]
        g = mo.genome.cross(rng.choice(fathers).genome, rng) if fathers else random_animal(rng)
        baby = Creature(h.species, (mo.pos[0] + rng.uniform(-0.6, 0.6), mo.pos[1] + 0.1, mo.pos[2] + rng.uniform(-0.6, 0.6)), g, rng=rng)
        baby.born = now
        baby.size = baby.adult * 0.45
        baby.body = Body(mass=baby.spec["mass"] * baby.size, height=baby.h * baby.size, fitness=0.7, sex=g.sex, age=0.2, species=h.species)
        baby.herd = h.id
        self.items[baby.id] = baby
        h.members.append(baby.id)
        self._grid_tick = -1
        return baby

    def live_count(self):
        return sum(1 for c in self.items.values() if c.herd is not None and c.alive)

    # ================================================================== towns: where people are safe
    def town_near(self, x, z, margin=0.0):
        """The living town whose ground - out to its edge at radius x 1.1, as the town registry draws it - or the
        `margin` blocks round it take in (x, z) (the one whose edge is nearest), or None.  Ruins are no town: nobody
        lives there."""
        towns = getattr(self.s, "towns", None) or ()
        idx = self._towns_idx
        if idx is None or idx[0] != len(towns):
            g = {}
            for t in towns:
                g.setdefault((int(t["x"]) // 256, int(t["z"]) // 256), []).append(t)
            idx = self._towns_idx = (len(towns), g)
        bx, bz = int(math.floor(x)) // 256, int(math.floor(z)) // 256
        best = None
        for ox in (-1, 0, 1):
            for oz in (-1, 0, 1):
                for t in idx[1].get((bx + ox, bz + oz), ()):
                    if t.get("destroyed"):
                        continue
                    k = math.hypot(t["x"] - x, t["z"] - z) - t["r"] * 1.1
                    if k < margin and (best is None or k < best[0]):
                        best = (k, t)
        return best[1] if best else None

    def in_town(self, pos):
        """Is pos in a town (or right at its edge)?  No wild animal hunts a person there."""
        return self.town_near(pos[0], pos[2], TOWN_EDGE) is not None

    @staticmethod
    def keep_margin(spec):
        """How far past a town's edge a wild species keeps its home, walks, resting and drinking places - None: it may
        live anywhere.  Hostile packs keep TOWN_MARGIN; animals that go for whoever comes near them (territorial: bees, a
        bear, crabs, scorpions, crocodiles) TERRITORY_MARGIN."""
        if spec is None or not spec.get("wild"):
            return None
        if spec["fight"] == "hostile":
            return TOWN_MARGIN
        if spec["fight"] == "territorial":
            return TERRITORY_MARGIN
        return None

    def _clear_home(self, h):
        """Hostile packs (rad hounds, scavenger rats) and territorial animals (bees, a bear...) keep away from where people
        live: a home in a town, or within the species' margin (keep_margin) and half the group's home range of one, is
        moved out past that - straight away from the town, or a little round it, onto dry land near no other town.
        Returns () when the home was clear already, the (dx, dy, dz) it was moved by, or None when there is nowhere near
        for it."""
        spec = h.spec
        margin = self.keep_margin(spec)
        if margin is None:
            return ()
        clear = margin + h.range * 0.5
        t = self.town_near(h.home[0], h.home[2], clear)
        if t is None:
            return ()
        size = getattr(getattr(self.s, "wm", None), "size", None)
        dx, dz = h.home[0] - t["x"], h.home[2] - t["z"]
        base = math.atan2(dz, dx) if abs(dx) + abs(dz) > 0.5 else (hash64(self.s.seed, "den", h.id) % 6283) / 1000.0
        for k in range(13):
            a = base + ((k + 1) // 2) * (1 if k % 2 else -1) * (math.pi / 12.0)
            for extra in (4.0, 18.0):
                d = t["r"] * 1.1 + clear + extra
                x, z = t["x"] + math.cos(a) * d, t["z"] + math.sin(a) * d
                if size is not None and not (8 <= x < size - 8 and 8 <= z < size - 8):
                    continue
                if self.town_near(x, z, clear) is not None:
                    continue
                y = self._dry_land(x, z)
                if y is None:
                    continue
                old = list(h.home)
                self.eco.rehome(h, [x, y, z])
                h.den = h.water = None
                h.goal = None
                return (x - old[0], y - old[1], z - old[2])
        return None

    def _dry_land(self, x, z):
        """The feet height of dry land at (x, z) by the world map: None over water and the sea."""
        wm = getattr(self.s, "wm", None)
        if wm is None or not hasattr(wm, "column"):
            return None
        try:
            hgt, biome, info = wm.column(x, z)
        except Exception:
            return None
        if hgt < SEA or (info and info.get("water") is not None):
            return None
        return float(int(hgt) + 1)

    # ================================================================== raids (announced by sentient/sim/director.py)
    def start_raid(self, town, kinds, rng, n=None):
        """Raiders come for a town: n creatures of `kinds` out of the wilds some way off its edge, all from one side,
        and go for its people - until RAID_TIME is up, or the raid has cost the town RAID_TOLL of its people, or they
        are hurt; then they withdraw (see raid_over and WildMind._loose).  The town sees them coming: its bell rings
        (NPCManager.town_alarm) - the weak get indoors, the guards turn out.  Returns the raid's id (None if nobody
        came)."""
        s = self.s
        tid = town["id"]
        rid = "r%d.%d" % (int(self.rt * 10), len(self.raids))
        people = [nid for nid in s.npcs.by_town.get(tid, []) if s.npcs.index.get(nid, {}).get("alive")] if hasattr(s, "npcs") else []
        raid = {"id": rid, "town": tid, "start": self.rt, "until": self.rt + RAID_TIME, "t0": s.clock.t,
                "cap": max(1, int(len(people) * RAID_TOLL)), "toll": 0, "check": 0.0, "over": False, "ids": []}
        n = n if n is not None else rng.randint(3, 5)
        ang = rng.random() * math.tau
        for _ in range(n * 3):
            if len(raid["ids"]) >= n:
                break
            a = ang + rng.uniform(-0.35, 0.35)
            d = town["r"] * 1.1 + rng.uniform(26.0, 36.0)
            x, z = int(town["x"] + math.cos(a) * d), int(town["z"] + math.sin(a) * d)
            y = s.world.surface_y(x, z)
            if y is None or y == 255:
                continue
            cell = nav.nearest_standable(s.world, x, y + 1, z, 3)
            if not cell:
                continue
            c = self.add(rng.choice(kinds), (cell[0] + 0.5, cell[1], cell[2] + 0.5))
            c.raid = rid
            raid["ids"].append(c.id)
        if not raid["ids"]:
            return None
        self.raids[rid] = raid
        first = self.items[raid["ids"][0]]
        if hasattr(s, "npcs") and hasattr(s.npcs, "town_alarm"):
            s.npcs.town_alarm(town, first.id, first.pos)
        return rid

    def raid_over(self, c):
        """Has this raider's raid run its course (time, or the toll it took), or is it too hurt to go on?"""
        r = self.raids.get(c.raid)
        if r is None or r["over"]:
            return True
        if self.rt > r["until"] or c.body.health() < 0.5:
            return True
        if self.rt > r["check"]:
            r["check"] = self.rt + 2.0
            s = self.s
            idx = s.npcs.index if hasattr(s, "npcs") else {}
            r["toll"] = sum(1 for nid in (s.npcs.by_town.get(r["town"], []) if hasattr(s, "npcs") else ())
                            if not idx.get(nid, {}).get("alive", True) and (idx[nid].get("corpse") or {}).get("t", -1e9) >= r["t0"] - 1.0)
            if r["toll"] >= r["cap"]:
                r["over"] = True
        return r["over"]

    # ================================================================== folding away / back
    def _fold(self, h):
        recs = []
        for cid in h.members:
            c = self.items.get(cid)
            if c is None or not c.alive:
                continue
            self.items.pop(cid, None)
            r = c.to_record()
            r.pop("herd", None)
            recs.append(r)
        h.dormant = recs
        h.members = []
        h.t = self.s.clock.t
        self.eco.set_live(h, False)
        if h.mode == "leave":
            h.away = self.s.clock.season
        if h.mode != "hibernate":
            h.mode = "forage"
        h.alarm = h.quarry = h.carcass = h.goal = None
        self._grid_tick = -1
        if not recs:
            self.eco.lost(h)

    def _unfold(self, h):
        """Bring a folded group back: where they were - or, after a long while, about their den or home."""
        now = self.s.clock.t
        moved = self._clear_home(h)                  # a hostile pack an older save keeps in a town: out past its margin
        if moved is None:
            h.dormant = []
            h.members = []
            self.eco.lost(h)
            return
        if moved:
            for r in h.dormant or []:
                p0 = r.get("pos") or h.home
                r["pos"] = [round(p0[0] + moved[0], 2), h.home[1], round(p0[2] + moved[2], 2)]
            if self.s.world.get_chunk(int(math.floor(h.home[0])) >> 4, int(math.floor(h.home[2])) >> 4) is None:
                return                               # still folded, out there: it unfolds when the player comes near
        recs, h.dormant = h.dormant or [], None
        h.members = []
        long_gone = (now - h.t > DAY_SECONDS / 24.0 and h.t > 0) or h.returning or bool(moved)
        inactive = not FA.active_at(h.species, self.s.clock.hour) or h.mode == "hibernate"
        anchor = (h.den if (inactive and h.den and not h.returning) else None) or h.home
        h.returning = False
        for i, r in enumerate(recs):
            pos = r.get("pos") or h.home
            if long_gone:
                a = self.rng.random() * math.tau
                rr = self.rng.uniform(0.0, 2.0 + i * 0.7)
                pos = [anchor[0] + math.cos(a) * rr, anchor[1], anchor[2] + math.sin(a) * rr]
            c = Creature.from_record(r, rng=self.rng, pos=self._place(h.spec, pos), seed=self.s.seed)
            if c is None:
                continue
            _bump_ids(c.id)
            if c.born is not None and not c.young(now) and c.size < c.adult:
                c.size = c.adult
            c.herd = h.id
            c.pos[1] += 0.02
            if inactive:
                c.state, c.anim = "sleep", "sleep"
            self.items[c.id] = c
            h.members.append(c.id)
        if h.leader not in h.members:
            h.leader = h.members[0] if h.members else None
        h.t = now
        self.eco.set_live(h, True)
        self._grid_tick = -1
        if not h.members:
            self.eco.lost(h)

    def _place(self, spec, pos):
        """A good spot for an animal near pos: in water for fish, on safe standable ground (never on lava or in
        deep water) for the rest; pos itself when the land there isn't loaded yet."""
        w = self.s.world
        x, y, z = int(math.floor(pos[0])), int(math.floor(pos[1])), int(math.floor(pos[2]))
        if w.get_chunk(x >> 4, z >> 4) is None:
            return list(pos)
        if spec["move"] == "swim":
            water = B.bid("water")
            for dy in (0, -1, 1, -2, 2):
                if w.get(x, y + dy, z) == water:
                    return [pos[0], y + dy + 0.2, pos[2]]
            # on the bank (a shoal is spread round one spot of water): into the nearest water about it
            for r in (1, 2, 3, 4):
                for dx in range(-r, r + 1):
                    for dz in range(-r, r + 1):
                        if max(abs(dx), abs(dz)) != r:
                            continue
                        for dy in (0, -1, 1, -2, 2):
                            if w.get(x + dx, y + dy, z + dz) == water:
                                return [x + dx + 0.5, y + dy + 0.2, z + dz + 0.5]
            return list(pos)
        bad = (B.bid("water"), B.bid("lava"))
        room = min(nav.STAND_H, spec["h"] * 1.05)                 # headroom for its height
        ok = nav.node_ok(w, x, y, z)
        if ok is not None and ok[1] >= room and w.get(x, y - 1, z) not in bad:
            return [pos[0], ok[0], pos[2]]
        # its own column a little up or down first, then the columns around (cheap: a few dozen cells at most)
        for r in (0, 1, 2):
            ring = [(0, 0)] if r == 0 else [(dx, dz) for dx in range(-r, r + 1) for dz in range(-r, r + 1) if max(abs(dx), abs(dz)) == r]
            for dx, dz in ring:
                for dy in (0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5):
                    ok = nav.node_ok(w, x + dx, y + dy, z + dz)
                    if ok is not None and ok[1] >= room and w.get(x + dx, y + dy - 1, z + dz) not in bad:
                        if r == 0:
                            return [pos[0], ok[0], pos[2]]
                        return [x + dx + 0.5, ok[0], z + dz + 0.5]
        return list(pos)

    def _lod(self):
        """Fold the groups that are far away, unfold the folded ones nearby (nearest first)."""
        p = self.s.player
        px, pz = p.pos[0], p.pos[2]
        season = self.s.clock.season
        w = self.s.world
        for gid in list(self.eco.live):
            h = self.eco.groups.get(gid)
            if h is None or h.dormant is not None:
                self.eco.live.discard(gid)
                continue
            members = [c for c in (self.items.get(cid) for cid in h.members) if c is not None and c.alive]
            if not members:
                self.eco.lost(h)
                continue
            dmin = min(math.hypot(c.pos[0] - px, c.pos[2] - pz) for c in members)
            if dmin > FOLD_R or (h.mode == "leave" and (dmin > 60.0 or self.rt > h.leave_until)):
                self._fold(h)
        cand = []
        prx, prz = ECO.region_of(px, pz)
        near = []
        for rx in range(prx - 2, prx + 3):
            for rz in range(prz - 2, prz + 3):
                near += self.eco.herds_in((rx, rz))
        for h in near:
            if h.dormant is None or h.away or FA.season_mode(h.species, season) == "away":
                continue
            # where they will appear: home for migrants coming back, else where they were (the nearest of them)
            spots = [h.home] if (h.returning or not h.dormant) else [r.get("pos") or h.home for r in h.dormant]
            d, pos = min((math.hypot(q[0] - px, q[2] - pz), q) for q in spots)
            if d <= LIVE_R:
                cand.append((d, h.id, h, pos))
        if not cand:
            return
        cand.sort(key=lambda t: (t[0], t[1]))
        live = self.live_count()
        done = 0
        for d, gid, h, pos in cand:
            if live + len(h.dormant) > MAX_LIVE or done >= UNFOLD_PER_PASS:
                break
            if w.get_chunk(int(math.floor(pos[0])) >> 4, int(math.floor(pos[2])) >> 4) is None:
                continue
            live += len(h.dormant)
            done += 1
            self._unfold(h)

    # ================================================================== adding and removing
    def add(self, species, pos, owner=None, genome=None, herd=None):
        c = Creature(species, pos, genome, owner, rng=self.rng)
        self.items[c.id] = c
        self._grid_tick = -1
        if herd is not None:
            c.herd = herd.id
            herd.members.append(c.id)
        elif owner is None and c.spec["wild"] and c.temper not in ("hostile", "undead"):
            # an animal set down by hand (the admin panel): a loner whose home is where it stands
            h = ECO.Herd(self.eco.new_id("a%s" % c.id), species, pos)
            h.members = [c.id]
            h.leader = c.id
            c.herd = h.id
            self.eco.add(h)
        else:
            c.transient = owner is None
        return c

    def spawn_pet(self, player, rng):
        species = rng.choice(["dog", "dog", "cat"])
        c = self.add(species, (player.pos[0] + 1.5, player.pos[1], player.pos[2] + 1.0), owner=player.id)
        c.name = rng.choice(["Biscuit", "Rusty", "Pip", "Shadow", "Maple", "Bolt", "Clover", "Pepper", "Scout", "Juniper"])
        player.pets.append({"id": c.id, "species": species, "name": c.name, "genome": c.genome.to_json()})

    def get(self, cid):
        return self.items.get(cid)

    def _grid_build(self):
        g = {}
        for c in self.items.values():
            if c.alive:
                g.setdefault((int(math.floor(c.pos[0])) // GRID, int(math.floor(c.pos[2])) // GRID), []).append(c)
        self.grid = g
        self._grid_tick = self.tick

    def near(self, pos, r):
        """Living creatures within r of pos (through the spatial grid)."""
        if self._grid_tick != self.tick:
            self._grid_build()
        g = self.grid
        out = []
        x0, x1 = int(math.floor(pos[0] - r)) // GRID, int(math.floor(pos[0] + r)) // GRID
        z0, z1 = int(math.floor(pos[2] - r)) // GRID, int(math.floor(pos[2] + r)) // GRID
        for gx in range(x0, x1 + 1):
            for gz in range(z0, z1 + 1):
                for c in g.get((gx, gz), ()):
                    if c.alive and math.dist(c.pos, pos) <= r:
                        out.append(c)
        return out

    def light_cache(self):
        if self._light_t != self.s.tick_n // 40:
            self._light, self._light_t = {}, self.s.tick_n // 40
        return self._light

    def kill(self, c, killer=None):
        if not c.alive and c.anim == "dead":
            return
        c.body.alive = False
        c.anim = "dead"
        c.state = "dead"
        c.vel = [0.0, 0.0, 0.0]
        c.air = False
        by_animal = killer is not None and killer in self.items
        if by_animal:
            c.eaten_by = killer                       # a kill: the hunters eat it (no drops left behind)
        else:
            for k, n in c.drops:
                if I.get(k):
                    self.s.entities.drop(I.make(k, max(1, int(round(n * c.size)))), (c.pos[0], c.pos[1] + 0.4, c.pos[2]))
        p = self.s.player
        if c.owner == p.id:
            self.s.notify("death", "Your %s %s has died." % (c.species, c.name or ""))
            p.pets = [x for x in p.pets if x.get("id") != c.id]
        self._leave_herd(c)
        self._grid_tick = -1

    def _leave_herd(self, c):
        h = self.eco.groups.get(c.herd) if c.herd else None
        c.herd = None
        if h is None:
            return
        if c.id in h.members:
            h.members.remove(c.id)
        if h.leader == c.id:
            h.leader = None
        if not h.members and h.dormant is None:
            self.eco.lost(h)

    def drag(self, cid, pos):
        c = self.items.get(cid)
        if c and pos:
            c.pos = [float(pos[0]), float(pos[1]), float(pos[2])]
            c.vel = [0.0, 0.0, 0.0]
            c.mover = None
            c.air = False
            c.safe = None
            if c.state in ("sleep", "walk", "rest"):
                c.state = "idle"

    def breed(self, a, b):
        """Feed two animals of the same species: they produce offspring with a crossed genome."""
        if a.species != b.species or a.genome.sex == b.genome.sex:
            return None
        mother = a if a.genome.sex == "f" else b
        g = mother.genome.cross((b if mother is a else a).genome, self.rng)
        baby = self.add(a.species, a.pos, owner=a.owner, genome=g, herd=self.eco.groups.get(a.herd) if a.herd else None)
        baby.size *= 0.5
        baby.born = self.s.clock.t
        if a.owner is not None:
            baby.tamed = True
            baby.home = list(a.home or a.pos)
        return baby

    def attacked(self, cid, by, res=None):
        """Someone struck at a creature (sentient/sim/npcs.py attack): it fights back or runs, with its group."""
        c = self.items.get(cid)
        if c is not None and c.alive and by != cid:
            self.mind.on_attacked(c, by)

    def bite(self, c, q):
        """One animal bites another (hunting, defending): a wound, a squeal everyone near hears, and - bitten
        enough for its size - the end."""
        if not q.alive:
            return
        dmg = max(0.5, c.dmg * c.size * self.rng.uniform(0.8, 1.3))
        part = self.rng.choice(["neck", "chest", "abdomen", "back", "l_thigh", "r_thigh"])
        q.body.hit(part, dmg, "bite", c.id, self.rng)
        q.wounds += dmg
        if hasattr(self.s, "npcs"):
            self.s.npcs.hear_noise((q.pos[0], q.pos[1] + 0.5, q.pos[2]), 0.6, "animal", q.id)
        if q.wounds >= FA.kill_wounds(q.species, q.size) or not q.body.alive or q.body.health() < 0.2:
            self.kill(q, c.id)
        else:
            self.mind.on_attacked(q, c.id)

    def use_item(self, conn, inst, msg):
        if inst["k"] != "animal_feed":
            return False
        p = self.s.player
        near = [c for c in self.near(p.pos, 4.5) if c.alive and c.temper in ("neutral", "prey", "pet")]
        c = self.items.get((msg or {}).get("id")) if msg else None
        if c is None or c not in near:
            if not near:
                return False
            c = min(near, key=lambda c: math.dist(c.pos, p.pos))
        if c.spec["tame"] is None and c.owner != p.id:
            self.s.notify("animal", "The %s won't take food from your hand." % c.label())
            return True
        c.fed = self.s.clock.t
        if c.owner is None:
            self._leave_herd(c)
            c.owner = p.id
            c.home = [round(v, 2) for v in c.pos]
            c.transient = False
            if not any(x.get("id") == c.id for x in p.pets):
                p.pets.append({"id": c.id, "species": c.species, "name": c.name, "genome": c.genome.to_json()})
            self.s.notify("animal", "The %s is yours now." % c.label())
        c.tamed = True
        c.state = "idle"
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

    # ================================================================== the tick
    def step(self, dt):
        s = self.s
        p = s.player
        self.tick += 1
        self.rt += dt
        self.timer += dt
        self.night_timer += dt
        if self.night_timer > 6.0:
            self.night_timer = 0.0
            self._night_spawns()
        now = s.clock.t
        if self.tick % 10 == 0:
            self._lod()
        if self.tick % 100 == 50:
            self.eco.update()
            self._grow(now)
            for rid in [rid for rid, r in self.raids.items() if not any(cid in self.items for cid in r["ids"])]:
                self.raids.pop(rid, None)                  # every raider gone: the raid is over
        mind = self.mind
        mind.begin_tick()
        tick = self.tick
        for gid in list(self.eco.live):
            h = self.eco.groups.get(gid)
            if h is not None and h.dormant is None and h.members and (tick + (hash(gid) & 15)) % 10 == 0:
                mind.herd_think(h)
        dead = []
        w = s.world
        px, pz = p.pos[0], p.pos[2]
        for c in list(self.items.values()):
            if not c.alive:
                c.age_t += dt
                if c.age_t > 120:
                    dead.append(c.id)
                continue
            d = math.hypot(c.pos[0] - px, c.pos[2] - pz)
            if c.transient and (d > DROP_R or c.left):
                dead.append(c.id)
                continue
            if w.get_chunk(int(math.floor(c.pos[0])) >> 4, int(math.floor(c.pos[2])) >> 4) is None:
                # its land is not loaded (left far behind, then the land dropped; a reload): a pet that follows still
                # turns up beside its owner as soon as the owner's land is there - nothing else moves out there
                if c.owner is not None and not c.stay and (c.temper == "pet" or c.stay is False) and (tick + c.slot) % 10 == 0:
                    mind.catch_up(c)
                continue
            if c.temper == "undead" and (tick + c.slot) % 10 == 0 and not s.clock.is_night() \
                    and s.weather.env_at(c.pos).get("sheltered") is False:
                c.body.hit("chest", 4 * dt * 10, "burn")      # the dead burn in daylight
            mind.update(c, dt, 0 if d <= NEAR_R else 1)
            c.body_dt += dt
            if c.body_dt >= (1.0 if d <= NEAR_R else 3.0):
                bdt, c.body_dt = c.body_dt, 0.0
                b = c.body
                if b.tick(bdt, {"temp_c": 15}, bdt / 50.0):
                    if not b.alive:
                        self.kill(c)
                        continue
                # bites heal as the body does (3 % of what would bring it down a game hour, faster for a strong immune
                # system) once the bleeding has stopped: an animal that got away is not a bite from death for ever
                if c.wounds > 0.0 and b.total_bleed() < 0.1:
                    c.wounds = max(0.0, c.wounds - FA.kill_wounds(c.species, c.size) * 0.03 * (bdt / 50.0) * (0.5 + b.immune))
                # an animal's hunger and thirst are its own (see wildlife.py); the body only keeps its wounds
                b.hunger = b.thirst = b.dehyd = b.starve = 0.0
                b.energy = 1.0
                b.collapsed = False
                b.bladder = 0.0
                b.hygiene = 1.0
        for cid in dead:
            c = self.items.pop(cid, None)
            if c is not None and c.herd:
                self._leave_herd(c)
        if dead:
            self._grid_tick = -1

    def _grow(self, now):
        for c in self.items.values():
            if c.born is not None and c.size < c.adult:
                k = clamp((now - c.born) / (ECO.ADULT_DAYS * DAY_SECONDS))
                c.size = c.adult * (0.45 + 0.55 * k)

    def _night_spawns(self):
        s = self.s
        if not s.clock.is_night() or len([c for c in self.items.values() if c.temper in ("undead", "hostile") and c.transient]) > 18:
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
                            c = self.add(rng.choice(["risen_dead", "risen_dead", "skeleton", "ghoul"]), (cell[0] + 0.5, cell[1], cell[2] + 0.5))
                            c.grave = True             # the town's own dead: their haunt is the town (lamplight still keeps them off)
        # creatures of the night roam the dark wilderness
        if rng.random() < 0.35:
            ang = rng.random() * math.tau
            r = rng.uniform(28, 48)
            x, z = int(p.pos[0] + math.cos(ang) * r), int(p.pos[2] + math.sin(ang) * r)
            y = s.world.surface_y(x, z)
            if y is not None and y != 255 and s.townreg.town_at(x, z) is None and self.town_near(x, z, TOWN_EDGE) is None:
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

    # ================================================================== the browser
    def snapshots(self, ppos):
        out = []
        season = self.s.clock.season
        for c in self.items.values():
            if math.dist(c.pos, ppos) > 72:
                continue
            e = {"id": c.id, "type": "creature", "sp": c.species, "model": c.model, "p": [round(v, 3) for v in c.pos],
                 "yaw": round(c.yaw, 3), "anim": c.anim, "dead": not c.alive, "size": round(c.size, 2), "coat": c.coat(season),
                 "spots": c.phen["spots"], "hp": round(c.body.health(), 2), "name": c.name, "hostile": c.hostile,
                 "w": c.w, "h": c.h, "owner": c.owner, "sex": c.genome.sex}
            if c.air:
                e["air"] = 1
            out.append(e)
        return out

    def info(self):
        """Counts for the debug panel and the tests."""
        folded = sum(h.count() for h in self.eco.groups.values() if h.dormant is not None)
        return {"live": sum(1 for c in self.items.values() if c.alive), "folded": folded, "groups": len(self.eco.groups),
                "regions": len(self.eco.regions), "births": self.eco.births, "arrivals": self.eco.arrivals}

    # ================================================================== saving
    def save(self):
        live = [c.to_record() for c in self.items.values() if c.alive and not c.transient and (c.herd or c.owner is not None)]
        data = {"v": 2, "t": round(self.s.clock.t, 2), "next": _next[0], "eco": self.eco.to_json(), "live": live}
        writer.write_json(os.path.join(self.s.dir, SAVE_FILE), data)

    def restore(self):
        writer.flush()
        data = None
        try:
            with open(os.path.join(self.s.dir, SAVE_FILE), "r", encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            data = None
        back = set()
        if data:
            try:
                _bump_ids("c%d" % (int(data.get("next", 1)) - 1))
            except (TypeError, ValueError):
                pass
            self.eco.from_json(data.get("eco") or {})
            for r in data.get("live") or []:
                c = Creature.from_record(r, rng=self.rng)
                if c is None or c.id in self.items:
                    continue
                _bump_ids(c.id)
                self.items[c.id] = c
                back.add(c.id)
                h = self.eco.groups.get(c.herd) if c.herd else None
                if c.herd and (h is None or h.dormant is not None):
                    c.herd = None
                    c.transient = c.owner is None
                elif h is not None and c.id not in h.members:
                    h.members.append(c.id)
            for h in list(self.eco.groups.values()):
                if h.dormant is not None:
                    for r in h.dormant:
                        _bump_ids(r.get("id"))
                    continue
                h.members = [cid for cid in h.members if cid in self.items]
                if not h.members:
                    self.eco.groups.pop(h.id, None)
                    self.eco.live.discard(h.id)
                    self.eco.by_region.get(h.rk, set()).discard(h.id)
                elif h.leader not in h.members:
                    h.leader = h.members[0]
        # pets the save knew only by the player's list (and worlds from before animals were saved): beside the player
        p = self.s.player
        for pet in p.pets:
            if pet.get("id") in back:
                c = self.items[pet["id"]]
                c.owner = c.owner or p.id
                continue
            g = Genome.from_json(pet.get("genome")) if pet.get("genome") else None
            if pet.get("species") not in SPECIES:
                continue
            c = self.add(pet["species"], (p.pos[0] + 1, p.pos[1], p.pos[2] + 1), owner=p.id, genome=g)
            c.name = pet.get("name")
            pet["id"] = c.id
        self._grid_tick = -1

    def on_message(self, conn, msg):
        if msg.get("t") == "attack_creature":
            c = self.items.get(msg.get("id"))
            if c and math.dist(c.pos, self.s.player.pos) < 6:
                self.s.npcs.attack(self.s.player, c.id)
                if c.temper in ("neutral", "predator") and c.alive:
                    c.state, c.target = "hunt", self.s.player.id
            return True
        return False
