"""The ecology of the wild: herds, packs, flocks and loners, the population of every region, and the animals out of sight.

Groups (`Herd`).  Every wild animal belongs to a group - a herd, a pack, a flock, a pair or a loner, as its species
keeps (sentient/world/fauna.py `social`) - with a home range (`home`, the species' `range`), a leader the others keep
close to, and what the group is doing (`mode`: forage, drink, rest, hunt, eat, flee, hibernate, leave).  The
behaviour itself is in sentient/sim/wildlife.py; this module keeps the books.

Regions.  The world is cut into regions of REGION x REGION blocks.  A chunk's spawn records are taken once, the first
time the chunk is generated (`seeded`, a bit per chunk, saved), and each group taken raises its region's carrying
capacity for the species (`cap`) and remembers where it lived (`sites`).

Out of sight.  A group far from the player is folded into a summary (`Herd.dormant`: each animal's id, genome, sex,
size, birth time and last position) that costs nothing per tick, and unfolds again when the player comes near
(sentient/sim/creatures.py does the folding).

Numbers.  Every few seconds `Ecology.update` lets each region's populations grow back towards their capacity - logistic
growth at the species' `rate` in its breeding seasons, a litter at a time, to a group with a grown female - and a
region that lost a species (hunted out) is found again by a group wandering in after RECOVER_DAYS.  Seasons send
migrants away (`away`) and hibernators to sleep (mode "hibernate") and bring them back when they turn.
"""
import math
import random

from ..core.rng import hash64
from ..world import fauna as FA
from .clock import DAY_SECONDS

REGION = 128                 # blocks per side of a region
RCH = REGION // 16           # chunks per side of a region
RECOVER_DAYS = 1.5           # game days before a hunted-out species finds its way back into a region
ADULT_DAYS = 2.0             # game days for a young animal to grow up


def region_of(x, z):
    return (int(math.floor(x)) // REGION, int(math.floor(z)) // REGION)


def record_sex(r):
    """The sex of a folded animal's record ("f"/"m"): kept beside the genome, or read from it."""
    if r.get("sex"):
        return r["sex"]
    g = r.get("g") or {}
    return "f" if g.get("sex") == "XX" else "m"


def rkey(rk):
    return "%d,%d" % rk


def parse_rkey(s):
    a, b = s.split(",")
    return (int(a), int(b))


class Herd:
    """A group of animals of one species that lives and moves together."""

    def __init__(self, gid, species, home):
        self.id = gid
        self.species = species
        self.spec = FA.get(species)
        self.home = [float(home[0]), float(home[1]), float(home[2])]
        self.rk = region_of(home[0], home[2])
        self.range = self.spec["range"] if self.spec else 24.0
        self.members = []            # ids of the live animals (in the creature manager)
        self.leader = None
        self.dormant = None          # member records while the group is folded away out of sight
        self.mode = "forage"
        self.goal = None             # where the leader is heading
        self.goal_until = 0.0        # (real seconds) when to choose the next goal
        self.pause_until = 0.0       # (real seconds) the leader grazes on the spot until then
        self.alarm = None            # {"pos", "src", "until"}: what the group is running from
        self.quarry = None           # the animal or person a hunting group is after
        self.phase = None            # "stalk" / "chase" while hunting
        self.hunt_cd = 0.0           # (real seconds) no new hunt before then
        self.carcass = None          # the kill being eaten
        self.den = None              # a spot in cover to rest in
        self.den_day = -1
        self.water = None            # [bank, water] the group drinks at
        self.water_fail = 0.0        # (real seconds) don't look for water again before then
        self.away = None             # the season it migrated away in
        self.returning = False       # back from migrating: it unfolds in its home range
        self.leave_until = 0.0
        self.t = 0.0                 # (clock) when it was folded away / last summarised
        self.think_at = 0.0

    # -- bookkeeping ---------------------------------------------------------------------
    def count(self):
        return len(self.dormant) if self.dormant is not None else len(self.members)

    def live(self):
        return self.dormant is None

    def to_json(self):
        d = {"id": self.id, "sp": self.species, "home": [round(v, 2) for v in self.home], "leader": self.leader,
             "members": list(self.members), "t": round(self.t, 1)}
        if self.dormant is not None:
            d["dormant"] = self.dormant
        if self.den:
            d["den"] = [round(v, 2) for v in self.den]
        if self.water:
            d["water"] = [[round(v, 2) for v in p] for p in self.water]
        if self.away:
            d["away"] = self.away
        if self.returning:
            d["returning"] = True
        if self.mode in ("hibernate",):
            d["mode"] = self.mode
        return d

    @classmethod
    def from_json(cls, d):
        h = cls(d["id"], d["sp"], d.get("home") or [0, 64, 0])
        h.leader = d.get("leader")
        h.members = list(d.get("members") or [])
        h.dormant = d.get("dormant")
        h.den = d.get("den")
        h.water = d.get("water")
        h.away = d.get("away")
        h.returning = bool(d.get("returning"))
        h.mode = d.get("mode", "forage")
        h.t = float(d.get("t", 0.0) or 0.0)
        return h


class Ecology:
    """Groups and regional populations of the wild animals (owned by the creature manager)."""

    SLICE = 160                  # regions looked at per update besides those around the player

    def __init__(self, mgr):
        self.m = mgr
        self.groups = {}             # gid -> Herd (live and folded)
        self.by_region = {}          # (rx, rz) -> set of gids homed there
        self.live = set()            # gids of the groups that are out in the world (not folded)
        self.regions = {}            # (rx, rz) -> {"seeded": int, "cap": {sp: n}, "sites": {sp: [[x, y, z]]}, "gone": {sp: t}, "t": t}
        self.rng = random.Random(hash64(mgr.s.seed, "ecology"))
        self.births = 0
        self.arrivals = 0
        self._turn = 0

    # -- regions ---------------------------------------------------------------------------
    def region(self, rk):
        r = self.regions.get(rk)
        if r is None:
            r = self.regions[rk] = {"seeded": 0, "cap": {}, "sites": {}, "gone": {}, "t": self.m.s.clock.t}
        return r

    @staticmethod
    def _bit(cx, cz):
        return ((cx % RCH) * RCH) + (cz % RCH)

    def is_seeded(self, cx, cz):
        r = self.regions.get((cx // RCH, cz // RCH))
        return bool(r and (r["seeded"] >> self._bit(cx, cz)) & 1)

    def mark_seeded(self, cx, cz):
        r = self.region((cx // RCH, cz // RCH))
        r["seeded"] |= 1 << self._bit(cx, cz)

    def add_capacity(self, herd, n):
        """A group taken from the land: its region can feed a few more of its kind than it holds."""
        r = self.region(herd.rk)
        r["cap"][herd.species] = r["cap"].get(herd.species, 0) + max(n + 1, int(round(n * 1.4)))
        sites = r["sites"].setdefault(herd.species, [])
        if len(sites) < 6:
            sites.append([round(v, 1) for v in herd.home])

    def herds_in(self, rk, sp=None):
        return [self.groups[g] for g in self.by_region.get(rk, ()) if g in self.groups and (sp is None or self.groups[g].species == sp)]

    def population(self, rk, sp):
        return sum(h.count() for h in self.herds_in(rk, sp))

    def add(self, herd):
        self.groups[herd.id] = herd
        self.by_region.setdefault(herd.rk, set()).add(herd.id)
        self.set_live(herd, herd.dormant is None)
        return herd

    def set_live(self, herd, live):
        if live:
            self.live.add(herd.id)
        else:
            self.live.discard(herd.id)

    def rehome(self, herd, home):
        """Move a group's home - and so the region it is counted in."""
        known = self.groups.get(herd.id) is herd
        if known:
            ids = self.by_region.get(herd.rk)
            if ids is not None:
                ids.discard(herd.id)
        herd.home = [float(home[0]), float(home[1]), float(home[2])]
        herd.rk = region_of(home[0], home[2])
        if known:
            self.by_region.setdefault(herd.rk, set()).add(herd.id)

    def new_id(self, base):
        gid = "g" + base
        k = 2
        while gid in self.groups:
            gid = "g%s.%d" % (base, k)
            k += 1
        return gid

    def lost(self, herd):
        """A group died out: forget it, and note when its region lost the species (if it has none left)."""
        self.groups.pop(herd.id, None)
        self.live.discard(herd.id)
        ids = self.by_region.get(herd.rk)
        if ids is not None:
            ids.discard(herd.id)
        if self.population(herd.rk, herd.species) == 0:
            self.region(herd.rk)["gone"][herd.species] = self.m.s.clock.t

    # -- growth, return and the seasons -----------------------------------------------------
    def update(self, game_dt=None):
        """Called every few seconds: the regions around the player every time, the rest a slice at a time (each
        region by the game time since it was last looked at)."""
        s = self.m.s
        now = s.clock.t
        season = s.clock.season
        prk = region_of(s.player.pos[0], s.player.pos[2])
        near = [rk for rk in self.regions if abs(rk[0] - prk[0]) <= 2 and abs(rk[1] - prk[1]) <= 2]
        close = set(near)
        rest = [rk for rk in self.regions if rk not in close]
        if len(rest) > self.SLICE:
            rest.sort()
            k = self._turn % len(rest)
            rest = (rest[k:] + rest[:k])[:self.SLICE]
            self._turn += self.SLICE
        for rk in near + rest:
            self._region_update(rk, self.regions[rk], now, season)

    def _region_update(self, rk, reg, now, season):
        days = max(0.0, now - reg.get("t", now)) / DAY_SECONDS
        reg["t"] = now
        rng = self.rng
        herds = self.herds_in(rk)
        for h in herds:
            mode = FA.season_mode(h.species, season)
            if mode == "away":
                if h.dormant is not None:
                    h.away = season
                elif h.mode != "leave":
                    h.mode = "leave"
                    h.leave_until = self.m.rt + 40.0
            elif h.away and h.away != season:
                h.away = None                             # the season turned: they are back, in their home range
                h.returning = True
            if mode == "hibernate":
                if h.mode not in ("hibernate", "flee"):
                    h.mode = "hibernate"
            elif h.mode == "hibernate":
                h.mode = "forage"
        for sp, cap in list(reg["cap"].items()):
            if FA.season_mode(sp, season) == "away":
                continue
            mine = [h for h in herds if h.species == sp and h.id in self.groups]
            n = sum(h.count() for h in mine)
            low = 2 if FA.group_range(sp)[0] >= 2 else 1
            if n < low:
                # hunted out (or one of a herd left alone): after a while others find the place again
                gone = reg["gone"].get(sp)
                if gone is None:
                    reg["gone"][sp] = now
                elif now - gone > RECOVER_DAYS * DAY_SECONDS and reg["sites"].get(sp):
                    self._arrive(rk, reg, sp, cap - n)
                    reg["gone"].pop(sp, None)
                continue
            reg["gone"].pop(sp, None)
            if n >= cap or n < 2 or not FA.breeds_in(sp, season):
                continue
            spec = FA.get(sp)
            lo, hi = spec["litter"]
            lam = spec["rate"] * n * (1.0 - n / float(cap)) * days / ((lo + hi) / 2.0)
            events = int(lam) + (1 if rng.random() < lam - int(lam) else 0)
            for _ in range(events):
                if n >= cap:
                    break
                mothers = [h for h in mine if self._has_mother(h, now)]
                if not mothers:
                    break
                h = rng.choice(mothers)
                for _ in range(max(1, min(rng.randint(lo, hi), cap - n))):
                    self.m.birth(h)
                    self.births += 1
                    n += 1

    def _has_mother(self, h, now):
        if h.dormant is not None:
            return any(record_sex(r) == "f" and now - (r.get("born") if r.get("born") is not None else -1e9) > ADULT_DAYS * DAY_SECONDS
                       for r in h.dormant)
        for cid in h.members:
            c = self.m.items.get(cid)
            if c and c.alive and c.genome.sex == "f" and not c.young(now):
                return True
        return False

    def _arrive(self, rk, reg, sp, room):
        """A group of the species wanders in to one of the places its kind lived."""
        site = self.rng.choice(reg["sites"][sp])
        lo, hi = FA.group_range(sp)
        n = max(1, min(max(2, lo), room))            # a few founders: the rest of the region's room they breed into
        h = self.m.new_herd(sp, site, n, base="%s.r%d" % (rkey(rk), int(self.m.s.clock.t) % 100000))
        if h is not None:
            self.arrivals += 1
        return h

    # -- persistence ------------------------------------------------------------------------
    def to_json(self):
        regs = {}
        for rk, r in self.regions.items():
            regs[rkey(rk)] = {"seeded": format(r["seeded"], "x"), "cap": r["cap"], "sites": r["sites"],
                              "gone": {k: round(v, 1) for k, v in r["gone"].items()}, "t": round(r.get("t", 0.0), 1)}
        return {"regions": regs, "groups": {gid: h.to_json() for gid, h in self.groups.items()}}

    def from_json(self, d):
        self.regions = {}
        for k, r in (d.get("regions") or {}).items():
            try:
                rk = parse_rkey(k)
                seeded = int(r.get("seeded", "0"), 16) if isinstance(r.get("seeded"), str) else int(r.get("seeded", 0))
            except (ValueError, TypeError):
                continue
            self.regions[rk] = {"seeded": seeded, "cap": dict(r.get("cap") or {}), "sites": dict(r.get("sites") or {}),
                                "gone": dict(r.get("gone") or {}), "t": float(r.get("t", self.m.s.clock.t) or 0.0)}
        self.groups, self.by_region, self.live = {}, {}, set()
        for gid, g in (d.get("groups") or {}).items():
            if FA.get(g.get("sp")) is None:
                continue
            try:
                self.add(Herd.from_json(g))
            except (KeyError, TypeError, ValueError):
                continue
