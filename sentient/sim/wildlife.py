"""How animals behave: senses, herds, hunts, rest, water, and keeping their feet on safe ground.

The creature manager (sentient/sim/creatures.py) calls `WildMind.herd_think` for every live group a few times a
second and `WildMind.update` for every live animal each tick (every fourth tick, with the time summed up, for animals
far from the player).  What a group is doing (`Herd.mode`, see sentient/sim/ecology.py) decides what its animals do:

  forage     the leader walks from one spot of its home range to another and grazes there; the others keep their
             places around it (cohesion to a slot near the leader, separation from each other, alignment with the
             leader's heading), so a herd moves as one
  flee       something dangerous was seen or heard: every animal runs from it, keeping together, until it has not
             been sensed for ALARM_TIME seconds; birds take to the air
  hunt       a hungry hunting group picks a quarry (young, hurt or near ones first), stalks it slowly and quietly,
             then chases it - the pack spreading to its flanks - and bites until it falls; out of breath, it gives up
  eat        the group feeds at the kill (vultures come down to any carcass in their range)
  rest       at the species' inactive hours (and in storms) the group goes to a spot in cover (under leaves, by
             trunks and bushes) and sleeps there; sleepers see nothing and hear less
  drink      thirsty animals walk to a bank where land meets water and drink
  hibernate  a whole season asleep in the den
  leave      migrants fly (or walk) off out of sight at the turn of their season and are folded away until it turns

Senses (`_sense`): sight within the species' `aware` range scaled by light (night-eyed species keep most of it), inside
its field of view and with a clear line of sight (sentient/ai/perception.py raycasts); hearing of footsteps by how
much noise someone makes (the player's `noise`, an NPC's gait, a stalking hunter is nearly silent) and of loud noises
(gunshots, screams, fights, breaking) from the NPC manager's noise list.  Crouching halves both how far a person is
seen and how close they may come.  One animal that bolts alarms its whole group.

Safe ground (`_safe_dir`, `_ground_ok`): before a walking animal takes a step it looks at the ground ahead - no drop
deeper than its `drop`, no lava, fire or cactus, no water deeper than a block (wading is fine; amphibians and fish
are at home in it), never into unloaded land - and turns aside (up to right round) when the way is bad.  Movement
itself goes through the same voxel collision as people (sentient/ai/nav.py move_entity), with a hop up single blocks.
"""
import math
import random

from ..core.rng import hash64, clamp
from ..world import blocks as B
from ..world import fauna as FA
from ..ai import nav
from ..ai import perception as P

WATER = B.bid("water")
LAVA = B.bid("lava")
HAZARD = {LAVA, B.bid("campfire"), B.bid("cactus")}
for _n in ("fire", "magma", "magma_block", "brazier"):
    if _n in B.BY_NAME:
        HAZARD.add(B.bid(_n))
LEAVES = set(B.LEAVES.values())
LOGS = set(B.LOG.values())
GRAZE = {B.bid(n) for n in ("grass", "tall_grass", "fern", "flower", "dry_grass", "moss_block", "podzol") if n in B.BY_NAME}
LOUD = {"gunshot": 1.0, "explosion": 1.0, "scream": 0.8, "fight": 0.7, "shout": 0.6, "alarm": 0.6, "bang": 0.6, "break": 0.5,
        "callout": 0.5}

ALARM_TIME = 9.0          # seconds a group keeps running after it last sensed what it runs from
GOLDEN = 2.39996          # radians between neighbouring slots around a leader (a sunflower spread)
STEP_DT = 0.05            # the game's tick: the longest step physics takes while a hop or a swim is under way


class WildMind:
    def __init__(self, mgr):
        self.m = mgr
        self.s = mgr.s
        self.rng = random.Random(hash64(mgr.s.seed, "wildmind"))
        self._people = None
        self._people_tick = -1
        self.daylight = 1.0
        self.hour = 12.0
        self.season = "spring"
        self.night = False

    # ================================================================== per tick
    def begin_tick(self):
        clock = self.s.clock
        self.daylight = clock.daylight()
        self.hour = clock.hour
        self.season = clock.season
        self.night = clock.is_night()

    def people(self):
        """(id, pos, loudness 0..1, crouching) of everyone about: the player and the active NPCs."""
        if self._people_tick == self.m.tick and self._people is not None:
            return self._people
        out = []
        p = self.s.player
        if p.body.alive and not p.sleeping:
            out.append((p.id, p.pos, getattr(p, "noise", 0.45), bool(p.crouch)))
        npcs = getattr(self.s, "npcs", None)
        if npcs is not None:
            for n in npcs.active.values():
                if not n.alive or n.body.unconscious:
                    continue
                if n.sleeping or n.sitting:
                    loud = 0.03
                elif n.anim == "run":
                    loud = 0.9
                elif n.anim in ("walk", "sneak", "carry", "push"):
                    loud = 0.4 if n.anim != "sneak" else 0.08
                else:
                    loud = 0.12
                if n.crouch:
                    loud *= 0.3
                out.append((n.id, n.pos, loud, bool(n.crouch)))
        self._people = out
        self._people_tick = self.m.tick
        return out

    # ================================================================== groups
    def herd_think(self, h):
        m = self.m
        members = [c for c in (m.items.get(cid) for cid in h.members) if c is not None and c.alive]
        if not members:
            return
        leader = m.items.get(h.leader)
        if leader is None or not leader.alive or leader.herd != h.id:
            leader = self._pick_leader(h, members)
        spec = h.spec
        rt = m.rt
        if h.alarm and rt > h.alarm["until"]:
            h.alarm = None
            if h.mode == "flee":
                h.mode = "forage"
                h.goal = None
        if h.mode == "leave":
            return
        if spec["fight"] == "hostile" and spec["wild"] and self._keep_out_of_towns(h, members, rt):
            return
        if spec["fight"] == "territorial" and spec["wild"] and not getattr(h, "home_checked", False):
            h.home_checked = True
            m._clear_home(h)                                   # an older save's colony or den in a town: a new home out there
        if h.alarm and h.mode not in ("hunt", "eat", "hibernate"):
            h.mode = "flee"
            return
        if h.mode == "flee":
            h.mode = "forage"
        if h.mode == "hibernate":
            if h.den is None:
                h.den = self._find_cover(leader, h) if spec["cover"] else list(leader.pos)
            return
        if h.mode == "eat":
            cc = m.items.get(h.carcass)
            if cc is None or cc.alive or all(c.hunger < 0.08 for c in members):
                h.mode, h.carcass = "forage", None
                if cc is not None and not cc.alive:
                    cc.age_t = max(cc.age_t, 110.0)            # picked clean: gone soon
            return
        active = FA.active_at(h.species, self.hour)
        hunger = sum(c.hunger for c in members) / len(members)
        if spec["hunter"]:
            if h.mode == "hunt":
                if self._hunt_goes_on(h, members):
                    return
                h.mode, h.quarry, h.phase = "forage", None, None
                h.hunt_cd = rt + self.rng.uniform(30.0, 70.0)
                for c in members:
                    if c.state == "hunt":
                        c.state, c.target = "idle", None
            elif rt > h.hunt_cd and hunger > spec["hunt_at"] and (active or hunger > 0.8):
                q = self._pick_quarry(h, members, leader, hunger)
                if q is not None:
                    h.mode, h.quarry, h.phase = "hunt", q, "stalk"
                    h.hunt_start = rt
                    return
        elif h.mode == "hunt":
            # a hostile pack after a person (rad hounds, rats) - kept up while the person is there
            if self._hunt_goes_on(h, members):
                return
            h.mode, h.quarry, h.phase = "forage", None, None
            h.hunt_cd = rt + self.rng.uniform(30.0, 70.0)          # given up: not straight after someone again
            for c in members:
                if c.state == "hunt":
                    c.state, c.target = "idle", None
        if spec["diet"] == "carnivore" and not spec["hunter"] and hunger > 0.5 and spec["move"] == "fly":
            cc = self._carcass_near(leader, spec["range"] + 10)          # scavengers: down to a carcass
            if cc is not None:
                h.mode, h.carcass = "eat", cc.id
                return
        if rt > getattr(h, "storm_t", 0.0):
            h.storm_t = rt + 12.0
            try:
                h.storm = bool(spec["cover"]) and self.s.weather.sample(h.home[0], h.home[2]).get("storm", 0) > 0.55
            except Exception:
                h.storm = False
        if not active or getattr(h, "storm", False):
            if h.mode != "rest":
                h.mode = "rest"
                day = self.s.clock.day
                if not spec["cover"]:
                    h.den = list(leader.pos)                    # creatures of the open lie down where they are
                elif h.den is None or h.den_day != day or math.dist(h.den, h.home) > h.range * 1.5:
                    h.den = self._find_cover(leader, h)
                    h.den_day = day
            return
        if h.mode == "rest":
            h.mode, h.goal = "forage", None
            for c in members:
                if c.state == "sleep":
                    c.state = "idle"
        thirst = sum(c.thirst for c in members) / len(members)
        if h.mode == "drink":
            if all(c.thirst <= 0.05 for c in members) or rt > getattr(h, "drink_until", 0.0):
                h.mode, h.goal = "forage", None
                for c in members:
                    if c.state == "drink":
                        c.state = "idle"
            return
        if thirst > 0.6 and spec["thirst"] > 0 and spec["move"] != "swim" and rt > h.water_fail:
            margin = m.keep_margin(spec)
            if not h.water or math.dist(h.water[0], h.home) > h.range + 40 or \
                    (margin is not None and m.town_near(h.water[0][0], h.water[0][2], margin) is not None):
                h.water = self._find_water(leader, h)
            if h.water:
                h.mode = "drink"
                h.drink_until = rt + 90.0
                for c in members:
                    c.drink_walk = 0.0
                return
            h.water_fail = rt + 120.0
            for c in members:
                c.thirst = min(c.thirst, 0.35)                 # nothing near: dew and wet grass will do
        h.mode = "forage"
        if h.goal is None or rt > h.goal_until:
            h.goal = self._pick_goal(h, leader)
            h.goal_until = rt + self.rng.uniform(18.0, 45.0)

    def _pick_leader(self, h, members):
        now = self.s.clock.t
        best = max(members, key=lambda c: (not c.young(now), c.genome.sex == "f", c.size, c.id))
        h.leader = best.id
        return best

    def _keep_out_of_towns(self, h, members, rt):
        """Hostile packs keep out of towns.  One that finds itself in a town - after a quarry, driven off, homed there
        by an older save - heads back out to its home range, away from the town ("retreat"); only a pack provoked in
        the town (struck by someone there) goes on after that someone for a little while.  True while it is on its way
        out (nothing else to decide)."""
        m = self.m
        if h.mode == "retreat":
            if rt > getattr(h, "retreat_until", 0.0) or \
                    not any(m.town_near(c.pos[0], c.pos[2], m.TOWN_MARGIN * 0.5) for c in members):
                h.mode, h.goal = "forage", None
                return False
            return True
        if rt < getattr(h, "town_t", 0.0):
            return False
        h.town_t = rt + 1.5
        if not getattr(h, "home_checked", False):
            h.home_checked = True
            m._clear_home(h)                                   # an older save's pack homed in a town: a new home out there
        if h.mode == "hunt" and rt < getattr(h, "provoked_until", 0.0):
            return False
        if any(m.in_town(c.pos) for c in members):
            self._retreat_start(h, members, rt)
            return True
        return False

    def _retreat_start(self, h, members, rt):
        """Off out of the town: no hunting, no charging, until the pack is back out in the wild (or a minute is up)."""
        h.mode = "retreat"
        h.quarry = h.phase = h.goal = h.alarm = None
        h.retreat_until = rt + 60.0
        h.hunt_cd = max(h.hunt_cd, rt + self.rng.uniform(30.0, 70.0))
        for c in members:
            if c.state in ("hunt", "charge", "warn"):
                c.state, c.target = "idle", None

    def _hunt_goes_on(self, h, members):
        q = h.quarry
        m = self.m
        qc = m.items.get(q)
        if qc is not None:
            if not qc.alive:
                if getattr(qc, "eaten_by", None) in h.members or qc.id == h.carcass:
                    h.mode, h.carcass, h.quarry = "eat", qc.id, None
                    return True
                return False
            tp = qc.pos
        else:
            tp = m.s.npcs.entity_pos(q) if hasattr(m.s, "npcs") else None
            if tp is None or not m.s.npcs.entity_alive(q):
                return False
            if m.rt > getattr(h, "provoked_until", 0.0) and m.in_town(tp):
                return False                                      # into a town: broken off at its edge (people are safe there)
        dmin = min(math.dist(c.pos, tp) for c in members)
        if dmin > h.spec["aware"] * 2.2 + 10:
            return False                                          # lost it
        if h.phase == "chase" and dmin > 4.0 and all(c.stamina <= 0.3 for c in members):
            return False                                          # out of breath
        if m.rt - getattr(h, "hunt_start", m.rt) > 150.0:
            return False
        return True

    def _pick_quarry(self, h, members, leader, hunger):
        """The prey a hungry group goes after: of its prey species, within scent, the young, hurt and near first;
        people only for man-eaters starving (or hungry night hunters in the dark)."""
        spec = h.spec
        m = self.m
        now = self.s.clock.t
        reach = spec["aware"] * 1.4
        best = None
        ppos = self.s.player.pos
        for o in m.near(leader.pos, reach):
            if not o.alive or (o.herd == h.id and o.herd is not None) or o.species not in spec["prey"]:
                continue
            if o.owner is not None and math.dist(o.pos, ppos) < 16.0:
                continue                                          # kept animals are safe while their keeper is by
            if o.air or (o.spec["move"] == "swim" and spec["move"] != "amphibious"):
                continue
            d = math.dist(o.pos, leader.pos)
            score = d - (8.0 if o.young(now) else 0.0) - (1.0 - o.body.health()) * 12.0
            if best is None or score < best[0]:
                best = (score, o.id)
        if best is not None:
            return best[1]
        eater = spec["man_eater"] is not None and hunger > spec["man_eater"]
        night = spec["night_hunter"] and self.night and hunger > 0.5
        if eater or night:
            for pid, ppos, loud, crouch in self.people():
                if math.dist(ppos, leader.pos) < 14.0 and not self._in_light(ppos) and not m.in_town(ppos):
                    return pid
        return None

    def _carcass_near(self, c, r):
        best = None
        for cid, o in self.m.items.items():
            if o.alive or o.age_t > 100 or o.species in ("risen_dead", "skeleton", "ghoul"):
                continue
            d = math.hypot(o.pos[0] - c.pos[0], o.pos[2] - c.pos[2])
            if d < r and (best is None or d < best[0]):
                best = (d, o)
        return best[1] if best else None

    # ================================================================== one animal, every tick
    def update(self, c, dt, tier):
        m = self.m
        if tier:
            c.acc += dt
            if (m.tick + c.slot) % 4:
                return
            dt, c.acc = c.acc, 0.0
        c.timer -= dt
        c.cool -= dt
        spec = c.spec
        gh = dt * self.s.clock.scale / 50.0                      # game hours
        if spec["thirst"] > 0:
            c.thirst = min(1.0, c.thirst + 0.035 * gh * spec["thirst"])
        if spec["diet"] in ("carnivore", "omnivore") and c.state != "eat":
            c.hunger = min(1.0, c.hunger + spec["appetite"] * gh)
        if c.anim not in ("run", "fly") or c.state not in ("flee", "hunt", "charge", "leave"):
            c.stamina = min(spec["endurance"], c.stamina + dt * 0.4)
        c.alert = max(0.0, c.alert - dt * 0.1)
        if c.owner is not None:
            self._kept(c, dt)
        elif c.herd is None:
            self._loose(c, dt)
        else:
            self._wild(c, dt, tier)
        self._physics(c, dt)

    # ------------------------------------------------------------------ the wild
    def _wild(self, c, dt, tier):
        m = self.m
        h = m.eco.groups.get(c.herd)
        if h is None or h.dormant is not None:
            c.herd = None
            return self._loose(c, dt)
        if (m.tick + c.slot) % (8 if tier == 0 else 32) == 0:
            self._sense(c, h)
        spec = c.spec
        if spec["move"] == "fly" and not c.air and not spec["hover"] and m.rt > getattr(c, "lift_t", 0.0) \
                and (c.in_water or self._on_canopy(c)):
            # a bird down on the water or on a treetop (nothing would ever get it off): up, to come down on land
            c.lift_t = m.rt + 20.0
            self._fly(c, self._ground_top(c.pos[0], c.pos[2]) + 3.0)
        if c.in_water and spec["move"] == "walk" and not c.air:
            return self._to_shore(c, dt)
        if c.shore is not None:
            c.shore = c.shore_best = c.shore_bad = None          # out of the water: the banks it tried are forgotten
        if c.state in ("charge", "warn") and self._charge(c, dt):
            return
        mode = h.mode
        if mode == "retreat":
            return self._retreat(c, h, dt)
        if mode == "flee":
            return self._flee(c, h, dt)
        if mode == "leave":
            return self._leave(c, h, dt)
        if mode == "hunt":
            return self._hunt(c, h, dt)
        if mode == "eat":
            return self._eat(c, h, dt)
        if mode in ("rest", "hibernate"):
            return self._rest(c, h, dt)
        if mode == "drink":
            return self._drink(c, h, dt)
        return self._forage(c, h, dt)

    # ------------------------------------------------------------------ senses
    def _sense(self, c, h):
        m = self.m
        spec = c.spec
        asleep = c.state == "sleep"
        hib = h.mode == "hibernate"
        light = self.daylight + (1.0 - self.daylight) * spec["night_eye"]
        sight = 0.0 if asleep else spec["aware"] * light
        hear = 18.0 * spec["hear"] * (0.45 if asleep else 1.0) * (0.2 if hib else 1.0)
        eye = (c.pos[0], c.pos[1] + max(0.25, c.h * c.size * 0.85), c.pos[2])
        best = None                                   # (urgency, id, pos, dist, flee distance, kind)
        reach = max(sight, hear) + 2.0
        if spec["flee"] > 0 or spec["fight"] in ("territorial", "hostile") or spec["man_eater"] is not None:
            for pid, ppos, loud, crouch in self.people():
                d = math.dist(ppos, c.pos)
                if d > reach:
                    continue
                k = self._notice(c, eye, ppos, d, sight * (0.55 if crouch else 1.0), hear * loud, spec["fov"])
                if k <= 0:
                    continue
                flee_d = spec["flee"] * (0.5 if crouch else 1.0)
                u = k * (1.0 + max(0.0, flee_d - d) / max(1.0, flee_d))
                if best is None or u > best[0]:
                    best = (u, pid, ppos, d, flee_d, "person")
        for o in m.near(c.pos, min(reach, 40.0)):
            if o is c or o.herd == c.herd and o.herd is not None:
                continue
            if not (FA.dangerous_to(o.species, c.species) or (o.temper in ("hostile", "undead") and c.temper != "hostile")):
                continue
            d = math.dist(o.pos, c.pos)
            loud = 0.05 if o.anim == "stalk" else (0.85 if o.anim in ("run", "attack") else (0.02 if o.state == "sleep" else 0.3))
            k = self._notice(c, eye, o.pos, d, sight, hear * loud, spec["fov"])
            if k <= 0:
                continue
            flee_d = max(spec["flee"], 4.0) * 1.5 + 6.0 if spec["flee"] > 0 else 0.0
            u = k * (1.3 + max(0.0, flee_d - d) / max(1.0, flee_d))
            if best is None or u > best[0]:
                best = (u, o.id, o.pos, d, flee_d, "animal")
        # loud noises: a gunshot or a scream sends everything running
        npcs = getattr(self.s, "npcs", None)
        if npcs is not None and npcs.noises and spec["flee"] > 0:
            now = self.s.clock.t
            for nz in npcs.noises[-12:]:
                lv = LOUD.get(nz.kind)
                if lv is None or now - nz.t > 2.0 or nz.src == c.id:
                    continue
                d = math.dist(nz.pos, c.pos)
                rng = {"gunshot": 120.0, "explosion": 140.0}.get(nz.kind, 40.0) * nz.loud * spec["hear"] * (0.6 if asleep else 1.0)
                if d < rng:
                    u = lv * (1.0 - d / rng) * 1.2
                    if best is None or u > best[0]:
                        best = (u, nz.src, list(nz.pos), d, d + 1.0, "noise")
        if best is None:
            return
        u, tid, tpos, d, flee_d, kind = best
        c.alert = min(1.0, c.alert + 0.35 + u * 0.4)
        c.seen = (tid, (tpos[0], tpos[1], tpos[2]), d, m.rt)
        if asleep and c.alert > 0.4:
            c.state = "idle"                                       # woken
        rt = m.rt
        fight = spec["fight"]
        # people: never one in a town (the hunt would be broken off at its edge anyway), never while a hunt given up
        # is still fresh (hunt_cd: a pack out of breath or that lost its quarry gives up for a while)
        stalkable = kind == "person" and h.mode not in ("hunt", "retreat") and rt > h.hunt_cd and not m.in_town(tpos)
        if stalkable and fight == "hostile" and not (self.night and self._in_light(tpos)):
            h.mode, h.quarry, h.phase = "hunt", tid, "chase"           # hostile packs go for people on sight
            h.hunt_start = rt
            return
        if stalkable and spec["man_eater"] is not None and d < 14.0:
            hunger = c.hunger
            if hunger > spec["man_eater"] or (spec["night_hunter"] and self.night and hunger > 0.5):
                if not self._in_light(tpos):
                    h.mode, h.quarry, h.phase = "hunt", tid, "stalk"
                    h.hunt_start = rt
                    return
        if fight == "territorial" and kind in ("person", "animal") and c.state not in ("charge", "warn") \
                and d < spec["territory"] * 1.8 and h.mode not in ("hibernate",) and rt > c.calm_until \
                and not (kind == "person" and m.in_town(tpos)):          # (nobody is gone for in a town: only if they strike)
            c.state, c.target = "warn", tid
            c.warn_until = rt + 1.2
            c.charge_until = rt + 8.0
            return
        if flee_d > 0 and d < flee_d and c.alert >= 0.4 and h.mode not in ("hunt", "eat") or (kind == "noise" and flee_d > 0):
            self._raise_alarm(h, tid, tpos, rt, kind)

    def _notice(self, c, eye, tpos, d, sight_r, hear_r, fov):
        """0 (unnoticed) .. 1 (plain as day): heard within hear_r, or seen within sight_r inside the field of view
        with a clear line of sight."""
        k = 0.0
        if d < hear_r:
            k = 0.45 + 0.55 * (1.0 - d / hear_r)
        if d < 2.0:
            return max(k, 1.0)
        if d < sight_r and k < 0.9:
            dx, dz = tpos[0] - c.pos[0], tpos[2] - c.pos[2]
            hd = math.hypot(dx, dz) or 1e-6
            fx, fz = -math.sin(c.yaw), -math.cos(c.yaw)
            if (dx * fx + dz * fz) / hd >= math.cos(math.radians(fov * 0.5)):
                vis = P.raycast_visibility(self.s.world, eye, (tpos[0], tpos[1] + 1.1, tpos[2]))
                if vis > 0.25:
                    k = max(k, (0.55 + 0.45 * (1.0 - d / sight_r)) * min(1.0, vis + 0.3))
        return k

    def _raise_alarm(self, h, tid, tpos, rt, kind=None):
        h.alarm = {"pos": [tpos[0], tpos[1], tpos[2]], "src": tid, "until": rt + ALARM_TIME, "kind": kind}
        if h.mode not in ("hunt", "eat", "leave"):
            h.mode = "flee"
            h.goal = None

    def _in_light(self, pos):
        if not self.night:
            return False
        m = self.m
        cache = m.light_cache()
        return P.light_at(self.s.world, pos, self.daylight, cache) >= 0.45

    # ------------------------------------------------------------------ forage
    def _forage(self, c, h, dt):
        m = self.m
        rt = m.rt
        spec = c.spec
        if spec["hover"]:
            return self._hover(c, h, dt)
        if spec["soar"] and self.daylight > 0.3:
            return self._soar(c, h, dt)
        if c.air:
            return self._land(c, dt)
        if c.state == "sleep":
            c.state = "idle"
        if c.alert > 0.45 and c.seen and rt - c.seen[3] < 4.0 and spec["flee"] > 0:
            return self._watch(c, c.seen[1])
        leader = m.items.get(h.leader)
        if c.id == h.leader or leader is None:
            if h.goal is None or rt < h.pause_until:
                return self._graze(c, dt)
            d = math.hypot(h.goal[0] - c.pos[0], h.goal[2] - c.pos[2])
            if d < 1.3:
                h.goal = None
                h.pause_until = rt + self.rng.uniform(4.0, 14.0)
                return self._graze(c, dt)
            if not self._go_to(c, h.goal, spec["walk"]):
                c.blocked += dt
                if c.blocked > 2.5:
                    c.blocked = 0.0
                    h.goal = self._pick_goal(h, c)
                    h.goal_until = rt + self.rng.uniform(15.0, 35.0)
                return
            c.blocked = 0.0
            c.state, c.anim = "walk", "walk"
            return
        # a follower: keep a place near the leader
        tx, tz = self._slot(c, h, leader, 1.0)
        dx, dz = tx - c.pos[0], tz - c.pos[2]
        d = math.hypot(dx, dz)
        lmoving = abs(leader.vel[0]) + abs(leader.vel[2]) > 0.2
        if d > 1.6 or (lmoving and d > 1.0):
            sx, sz = self._separation(c, h)
            ax, az = (leader.vel[0], leader.vel[2]) if lmoving else (0.0, 0.0)
            al = math.hypot(ax, az) or 1.0
            vx = dx / (d or 1.0) + sx * 1.4 + ax / al * 0.35
            vz = dz / (d or 1.0) + sz * 1.4 + az / al * 0.35
            speed = spec["walk"] * (1.0 if d < 7.0 else (1.7 if d < 16 else 2.2))
            if self._go(c, vx, vz, min(speed, spec["speed"])):
                c.state, c.anim = "walk", ("walk" if speed <= spec["walk"] * 1.2 else "run")
            return
        self._graze(c, dt)

    def _graze(self, c, dt):
        """Stand and graze (or look about), changing between the two now and then."""
        self._stop(c)
        if c.timer <= 0:
            c.timer = self.rng.uniform(2.5, 8.0)
            eats = c.spec["diet"] in ("grazer", "browser", "omnivore")
            c.state = "graze" if eats and self.rng.random() < 0.7 else "idle"
            if c.state == "idle" and self.rng.random() < 0.5:
                c.yaw += self.rng.uniform(-1.2, 1.2)
        c.anim = "graze" if c.state == "graze" else "idle"
        if c.state not in ("graze", "idle"):
            c.state = "idle"

    def _watch(self, c, tpos):
        """Head up, still, facing whatever it heard."""
        self._stop(c)
        c.yaw = math.atan2(-(tpos[0] - c.pos[0]), -(tpos[2] - c.pos[2]))
        c.state, c.anim = "alert", "alert"

    def _slot(self, c, h, leader, tight):
        try:
            i = h.members.index(c.id)
        except ValueError:
            i = 1
        spacing = (1.1 + c.w * 2.8) * tight
        r = spacing * (0.9 + 0.55 * math.sqrt(max(1, i)))
        a = i * GOLDEN + (hash(h.id) % 628) / 100.0
        return leader.pos[0] + math.cos(a) * r, leader.pos[2] + math.sin(a) * r

    def _separation(self, c, h):
        sx = sz = 0.0
        lim = c.w * 2.0 + 0.9
        for cid in h.members:
            if cid == c.id:
                continue
            o = self.m.items.get(cid)
            if o is None:
                continue
            dx, dz = c.pos[0] - o.pos[0], c.pos[2] - o.pos[2]
            d = math.hypot(dx, dz)
            if 1e-4 < d < lim:
                k = (lim - d) / lim
                sx += dx / d * k
                sz += dz / d * k
        return sx, sz

    # ------------------------------------------------------------------ flee
    def _flee(self, c, h, dt):
        a = h.alarm
        if not a:
            return self._graze(c, dt)
        src = a.get("src")
        tp = a["pos"]
        if src is not None:
            o = self.m.items.get(src)
            live = o.pos if o is not None else (self.s.npcs.entity_pos(src) if hasattr(self.s, "npcs") else None)
            if live is not None and math.dist(live, c.pos) < c.spec["aware"] * 1.3:
                tp = live
        dx, dz = c.pos[0] - tp[0], c.pos[2] - tp[2]
        d = math.hypot(dx, dz) or 0.01
        vx, vz = dx / d, dz / d
        # keep together: a pull towards the group's middle, and room between each other
        cx = cz = 0.0
        n = 0
        for cid in h.members:
            o = self.m.items.get(cid)
            if o is not None and o is not c and math.dist(o.pos, c.pos) < 24:
                cx += o.pos[0]
                cz += o.pos[2]
                n += 1
        if n:
            gx, gz = cx / n - c.pos[0], cz / n - c.pos[2]
            gd = math.hypot(gx, gz)
            if gd > 2.5:
                vx += gx / gd * 0.35
                vz += gz / gd * 0.35
        sx, sz = self._separation(c, h)
        vx += sx
        vz += sz
        spec = c.spec
        far = spec["flee"] + 14.0 if spec["flee"] else spec["aware"]
        if spec["move"] == "fly" and not spec["hover"] and not c.air and d < far:
            self._fly(c, self._ground_top(c.pos[0], c.pos[2]) + self.rng.uniform(5.0, 9.0))   # up and away
        if d > far:
            speed = spec["walk"] * 1.3
            c.anim = "walk" if not c.air else "fly"
        else:
            tired = c.stamina <= 0
            speed = spec["speed"] * (0.55 if tired else 1.0) * (1.35 if c.air else 1.0)
            c.stamina = max(0.0, c.stamina - dt)
            c.anim = "fly" if c.air else "run"
        if c.air:
            c.alt = max(getattr(c, "alt", 0.0), self._ground_top(c.pos[0], c.pos[2]) + 4.0)
        self._go(c, vx, vz, speed)
        c.state = "flee"

    def _leave(self, c, h, dt):
        """Migrants head off out of sight at the turn of the season (folded away by the manager)."""
        p = self.s.player
        a = (hash(h.id) % 628) / 100.0
        dx, dz = c.pos[0] - p.pos[0], c.pos[2] - p.pos[2]
        d = math.hypot(dx, dz) or 1.0
        vx, vz = dx / d + math.cos(a) * 0.6, dz / d + math.sin(a) * 0.6
        if c.spec["move"] == "fly":
            self._fly(c, self._ground_top(c.pos[0], c.pos[2]) + 16.0)
            c.anim = "fly"
            self._go(c, vx, vz, c.spec["speed"] * 1.3)
        else:
            c.anim = "walk"
            self._go(c, vx, vz, c.spec["walk"] * 1.4)
        c.state = "leave"

    def _retreat(self, c, h, dt):
        """Driven off, or too near where people live: back out to the home range at a lope, straight away from the
        town (and towards home), keeping together."""
        if c.air:
            return self._land(c, dt)
        m = self.m
        t = m.town_near(c.pos[0], c.pos[2], m.TOWN_MARGIN)
        hx, hz = h.home[0] - c.pos[0], h.home[2] - c.pos[2]
        hd = math.hypot(hx, hz) or 1.0
        if t is not None:
            dx, dz = c.pos[0] - t["x"], c.pos[2] - t["z"]
            d = math.hypot(dx, dz) or 1.0
            vx, vz = dx / d + hx / hd * 0.4, dz / d + hz / hd * 0.4
        else:
            vx, vz = hx / hd, hz / hd
        sx, sz = self._separation(c, h)
        if self._go(c, vx + sx, vz + sz, c.spec["speed"] * 0.75):
            c.state, c.anim = "retreat", "run"
        else:
            c.state, c.anim = "retreat", "idle"

    # ------------------------------------------------------------------ hunt
    def _hunt(self, c, h, dt):
        m = self.m
        q = h.quarry
        qc = m.items.get(q)
        tp = qc.pos if qc is not None else (self.s.npcs.entity_pos(q) if hasattr(self.s, "npcs") else None)
        if tp is None or (qc is not None and not qc.alive):
            return self._graze(c, dt)
        spec = c.spec
        if c.air:
            self._land(c, dt)
        dx, dz = tp[0] - c.pos[0], tp[2] - c.pos[2]
        d = math.hypot(dx, dz) or 0.01
        qw = (qc.w * qc.size) if qc is not None else 0.35
        reach = c.w * c.size + qw + 0.9
        c.target = q
        c.state = "hunt"
        if d <= reach and abs(tp[1] - c.pos[1]) < 2.2 and \
                (c.cool > 0 or self._reach_clear(c, tp, (qc.h * qc.size) if qc is not None else 1.8)):
            self._stop(c)
            c.yaw = math.atan2(-dx, -dz)
            h.phase = "chase"
            if c.cool <= 0:
                c.cool = self.rng.uniform(1.0, 1.4)
                c.anim = "attack"
                if qc is not None:
                    m.bite(c, qc)
                else:
                    self.s.npcs.attack(c, q)
            elif c.cool < 0.6:
                c.anim = "idle"
            return
        if h.phase == "stalk":
            alerted = False
            if qc is not None:
                qh = m.eco.groups.get(qc.herd) if qc.herd else None
                alerted = qc.state == "flee" or (qh is not None and qh.mode == "flee")
            if d < 9.0 or alerted:
                h.phase = "chase"
            else:
                ox, oz = self._flank(c, h, dx, dz, d, 0.6)
                self._go(c, dx / d + ox, dz / d + oz, spec["walk"] * 0.75)
                c.anim = "stalk"
                return
        lead = 0.0
        if qc is not None:
            lead = min(0.7, d / max(1.0, spec["speed"]))
            tx, tz = tp[0] + qc.vel[0] * lead, tp[2] + qc.vel[2] * lead
            dx, dz = tx - c.pos[0], tz - c.pos[2]
            d = math.hypot(dx, dz) or 0.01
        ox, oz = self._flank(c, h, dx, dz, d, 1.0)
        tired = c.stamina <= 0
        speed = spec["speed"] * (0.5 if tired else 1.0)
        c.stamina = max(0.0, c.stamina - dt)
        self._go(c, dx / d + ox, dz / d + oz, speed)
        c.anim = "run"

    def _flank(self, c, h, dx, dz, d, k):
        """Pack hunters spread to the quarry's sides as they close in (the leader goes straight at it)."""
        if c.id == h.leader or len(h.members) < 2:
            return 0.0, 0.0
        try:
            i = h.members.index(c.id)
        except ValueError:
            i = 1
        side = 1.0 if i % 2 else -1.0
        w = min(0.8, d / 14.0) * k * side
        return -dz / d * w, dx / d * w

    def _eat(self, c, h, dt):
        m = self.m
        cc = m.items.get(h.carcass)
        if cc is None or cc.alive:
            return self._graze(c, dt)
        if c.air:
            c.alt = cc.pos[1] + 2.0
        try:
            i = h.members.index(c.id)
        except ValueError:
            i = 0
        a = i * GOLDEN
        r = cc.w * cc.size + c.w * c.size + 0.5
        tx, tz = cc.pos[0] + math.cos(a) * r, cc.pos[2] + math.sin(a) * r
        d = math.hypot(tx - c.pos[0], tz - c.pos[2])
        if d > 0.9:
            if c.air:
                self._go(c, tx - c.pos[0], tz - c.pos[2], c.spec["walk"] * 1.5)
                c.anim = "fly"
                if d < 3.0:
                    c.alt = cc.pos[1] - 1.0
                    c.landing = True                         # down onto the carcass
                return
            self._go_to(c, (tx, cc.pos[1], tz), c.spec["walk"])
            c.state, c.anim = "walk", "walk"
            return
        self._stop(c)
        c.air = False
        c.yaw = math.atan2(-(cc.pos[0] - c.pos[0]), -(cc.pos[2] - c.pos[2]))
        c.state, c.anim = "eat", "eat"
        c.hunger = max(0.0, c.hunger - dt * 0.035)
        cc.age_t += dt * 0.4

    # ------------------------------------------------------------------ rest, drink
    def _rest(self, c, h, dt):
        spec = c.spec
        if spec["hover"]:
            return self._hover(c, h, dt, lazy=True)
        if c.air:
            return self._land(c, dt)
        if c.state == "sleep":
            self._stop(c)
            c.anim = "sleep"
            return
        if spec["move"] == "swim":
            self._stop(c)                                      # fish rest in the water where they are
            c.state, c.anim = "sleep", "sleep"
            return
        if c.state != "rest":
            c.rest_walk = 0.0
            c.rest_best = 1e9
        den = h.den or h.home
        leader = self.m.items.get(h.leader)
        if c.id == h.leader or leader is None:
            tx, tz = den[0], den[2]
        else:
            # the others lie down close around the leader's spot
            i = h.members.index(c.id) if c.id in h.members else 1
            a = i * GOLDEN
            r = (0.9 + c.w * 2.0) * (0.8 + 0.4 * math.sqrt(i))
            tx, tz = den[0] + math.cos(a) * r, den[2] + math.sin(a) * r
        d = math.hypot(tx - c.pos[0], tz - c.pos[2])
        if d < c.rest_best - 0.3:
            c.rest_best = d
            c.rest_walk = 0.0                                  # getting there
        if d > 1.4 and c.rest_walk < 4.0:
            c.rest_walk += dt                                  # (seconds without getting any closer)
            if self._go_to(c, (tx, den[1], tz), spec["walk"]):
                c.state, c.anim = "rest", "walk"
                return
            c.blocked += dt
            if c.blocked < 2.0:
                c.state = "rest"
                return
        c.blocked = 0.0
        c.rest_walk = 0.0
        self._stop(c)
        c.state, c.anim = "sleep", "sleep"                    # there, or as near as it gets: lie down

    def _drink(self, c, h, dt):
        """Walk to a place on the bank (spread along the shore, or the group's own spot if that one is no good)
        and drink there until the thirst is gone."""
        if not h.water:
            return self._graze(c, dt)
        if c.air:
            return self._land(c, dt)
        bank, water = h.water
        wx, wz = water[0] - bank[0], water[2] - bank[2]
        wd = math.hypot(wx, wz) or 1.0
        if c.thirst <= 0.02:
            if c.state == "drink":
                c.state = "idle"
            return self._graze(c, dt)
        if c.state == "drink":
            self._stop(c)
            c.yaw = math.atan2(-wx, -wz)
            c.anim = "drink"
            c.thirst = max(0.0, c.thirst - dt * 0.18)
            return
        wet = self._water_beside(c)
        if wet is not None:
            # at the water's edge (wherever along it): head down and drink
            c.state = "drink"
            self._stop(c)
            c.yaw = math.atan2(-(wet[0] - c.pos[0]), -(wet[1] - c.pos[2]))
            c.anim = "drink"
            return
        try:
            i = h.members.index(c.id)
        except ValueError:
            i = 0
        if c.drink_walk == 0.0:
            c.drink_best = 1e9
            c.drink_try = 0
        c.drink_walk += dt
        k = ((i + 1) // 2) * (1 if i % 2 else -1) * (0.9 + c.w * 2.0) * (0 if c.drink_try else 1)
        tx, tz = bank[0] - wz / wd * k, bank[2] + wx / wd * k
        if k and not self._ground_ok(c, tx, tz):
            tx, tz = bank[0], bank[2]
        d = math.hypot(tx - c.pos[0], tz - c.pos[2])
        if d < c.drink_best - 0.3:
            c.drink_best, c.drink_stall = d, 0.0
        else:
            c.drink_stall = getattr(c, "drink_stall", 0.0) + dt
        if c.drink_stall > 5.0:
            c.drink_stall, c.drink_best = 0.0, 1e9
            c.drink_try += 1                                     # their own spot is out of reach: share the bank
            if c.drink_try > 2:
                c.thirst = min(c.thirst, 0.3)                    # no way to the water from here: try again later
                c.drink_walk = 0.0
                return self._graze(c, dt)
        if self._go_to(c, (tx, bank[1], tz), c.spec["walk"] * 1.2):
            c.state, c.anim = "walk", "walk"
        else:
            self._stop(c)
            c.anim = "idle"

    def _water_beside(self, c):
        """(x, z) of open water right beside where the animal stands (at its feet or a step down), or None."""
        w = self.s.world
        fx, fz = int(math.floor(c.pos[0])), int(math.floor(c.pos[2]))
        fy = int(math.floor(c.pos[1] + 0.05))
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
            x, z = fx + dx, fz + dz
            if (w.get(x, fy - 1, z) == WATER and not w.get(x, fy, z)) or w.get(x, fy, z) == WATER:
                ex = min(max(c.pos[0], x), x + 1)
                ez = min(max(c.pos[2], z), z + 1)
                if math.hypot(ex - c.pos[0], ez - c.pos[2]) < c.w * c.size + 0.6:
                    return (x + 0.5, z + 0.5)
        return None

    def _to_shore(self, c, dt):
        """A walker that ended up in the water swims for the nearest bank it can climb out on (another one if it gets
        no nearer to that one: a higher bank in the way)."""
        rt = self.m.rt
        if c.shore is not None:
            d = math.hypot(c.shore[0] - c.pos[0], c.shore[2] - c.pos[2])
            best = getattr(c, "shore_best", None)
            if best is None or d < best[0] - 0.3:
                c.shore_best = (d, rt)
            elif rt - best[1] > 6.0:
                c.shore_bad = ((getattr(c, "shore_bad", None) or []) + [(int(math.floor(c.shore[0])), int(math.floor(c.shore[2])))])[-8:]
                c.shore, c.shore_best = None, None
        if c.shore is None or rt > c.shore_t:
            c.shore = self._nearest_land(c, getattr(c, "shore_bad", None))
            c.shore_t = rt + 3.0
        if c.shore is None:
            self._stop(c)
            c.anim = "swim"
            return
        dx, dz = c.shore[0] - c.pos[0], c.shore[2] - c.pos[2]
        d = math.hypot(dx, dz) or 0.01
        c.vel[0], c.vel[2] = dx / d * c.spec["walk"], dz / d * c.spec["walk"]
        c.yaw = math.atan2(-dx, -dz)
        c.state, c.anim = "swim", "swim"

    # ------------------------------------------------------------------ fighting back
    def on_attacked(self, c, src):
        """Hurt by someone: fighters turn on them (while they are fit to), everyone else runs - with its group."""
        if not c.alive:
            return
        m = self.m
        c.alert = 1.0
        apos = None
        o = m.items.get(src)
        if o is not None:
            apos = o.pos
        elif hasattr(self.s, "npcs"):
            apos = self.s.npcs.entity_pos(src)
        apos = apos or c.pos
        c.seen = (src, (apos[0], apos[1], apos[2]), math.dist(apos, c.pos), m.rt)
        if c.state == "sleep":
            c.state = "idle"
        if c.owner is not None:
            if c.temper == "pet" and src != c.owner and c.body.health() > 0.4:
                c.state, c.target = "charge", src
                c.charge_until = m.rt + 5.0
            return
        h = m.eco.groups.get(c.herd) if c.herd else None
        fight = c.spec["fight"]
        if h is None:
            if c.temper in ("neutral", "predator", "hostile", "undead") and c.body.health() > 0.4:
                c.state, c.target = "hunt", src                  # the old way: turn on whoever hit it
                c.provoked = (src, m.rt + 12.0)                  # (in a town too, for a while: see _loose)
            elif c.temper == "prey":
                c.state, c.target = "flee", src
            return
        if h.mode == "hibernate":
            h.mode = "forage"                                    # rudely woken
        if fight == "hostile" and o is None and (m.in_town(c.pos) or m.in_town(apos)):
            # struck where people live: it snaps back at whoever did it while it is fit and they are on their own (and
            # may go after them in the town for a little while: provoked there) - but a hurt beast, or one that two or
            # more people are going for, is driven off: the whole pack makes off out of the town
            struck = {k: t for k, t in (getattr(c, "struck", None) or {}).items() if m.rt - t < 8.0}
            struck[src] = m.rt
            c.struck = struck
            if c.body.health() > 0.6 and len(struck) < 2:
                c.state, c.target = "charge", src
                c.charge_until = m.rt + 4.0
                h.mode, h.quarry, h.phase = "hunt", src, "chase"
                h.hunt_start = m.rt
                h.provoked_until = m.rt + 12.0
            else:
                self._retreat_start(h, [x for x in (m.items.get(cid) for cid in h.members) if x is not None and x.alive], m.rt)
            return
        if fight in ("defend", "territorial", "predator", "hostile") and c.body.health() > 0.45 and \
                (o is None or o.spec["mass"] < c.spec["mass"] * 3.0):
            c.state, c.target = "charge", src
            c.charge_until = m.rt + 6.0
            if fight == "hostile" and o is None:
                h.mode, h.quarry, h.phase = "hunt", src, "chase"
                h.hunt_start = m.rt
            return
        self._raise_alarm(h, src, apos, m.rt, "hurt")
        h.alarm["until"] = m.rt + ALARM_TIME * 1.6

    def _charge(self, c, dt):
        """Warn (rear, hiss, stamp), then charge and strike; back off when the intruder has gone or it has been long
        enough.  Returns False when the charge is over."""
        m = self.m
        rt = m.rt
        tgt = c.target
        o = m.items.get(tgt)
        tp = o.pos if o is not None else (self.s.npcs.entity_pos(tgt) if hasattr(self.s, "npcs") else None)
        alive = (o.alive if o is not None else (self.s.npcs.entity_alive(tgt) if tp is not None else False))
        if tp is None or not alive or rt > c.charge_until:
            c.state, c.target = "idle", None
            c.calm_until = rt + 4.0
            return False
        dx, dz = tp[0] - c.pos[0], tp[2] - c.pos[2]
        d = math.hypot(dx, dz) or 0.01
        spec = c.spec
        if c.state == "warn":
            self._stop(c)
            c.yaw = math.atan2(-dx, -dz)
            c.anim = "warn"
            if rt > c.warn_until:
                if d < max(spec["territory"], 1.5) + 0.5:
                    c.state = "charge"
                elif d > spec["territory"] * 2.2:
                    c.state, c.target = "idle", None
                    c.calm_until = rt + 3.0
                    return False
                else:
                    c.warn_until = rt + 0.8
            return True
        if spec["fight"] == "territorial" and d > spec["territory"] * 3.0 + 4.0:
            c.state, c.target = "idle", None
            c.calm_until = rt + 5.0
            return False
        ow = (o.w * o.size) if o is not None else 0.35
        if d <= c.w * c.size + ow + 0.9 and abs(tp[1] - c.pos[1]) < 2.2 and \
                (c.cool > 0 or self._reach_clear(c, tp, (o.h * o.size) if o is not None else 1.8)):
            self._stop(c)
            c.yaw = math.atan2(-dx, -dz)
            if c.cool <= 0:
                c.cool = self.rng.uniform(1.0, 1.5)
                c.anim = "attack"
                if o is not None:
                    m.bite(c, o)
                else:
                    self.s.npcs.attack(c, tgt)
            return True
        if spec["hover"] or c.air:
            c.alt = tp[1] + 1.0
        self._go(c, dx, dz, spec["speed"])
        c.anim = "run" if not c.air else "fly"
        return True

    # ------------------------------------------------------------------ birds and bees
    def _soar(self, c, h, dt):
        """Circle high over the home range on the warm air."""
        if not c.air or c.landing:
            self._fly(c, c.pos[1] + 2.0)
        c.ang = getattr(c, "ang", self.rng.random() * math.tau) + dt * 0.18
        r = 10.0 + (hash(c.id) % 7)
        tx = h.home[0] + math.cos(c.ang) * r
        tz = h.home[2] + math.sin(c.ang) * r
        c.alt = self._ground_top(h.home[0], h.home[2]) + c.spec["alt"] + (hash(c.id) % 5)
        self._go(c, tx - c.pos[0], tz - c.pos[2], c.spec["walk"] * 1.6, check=False)
        c.state, c.anim = "fly", "fly"

    def _hover(self, c, h, dt, lazy=False):
        """Never landing: drifting from flower to flower a little above the ground."""
        if not c.air or c.landing:
            self._fly(c, c.pos[1] + 1.0)
        rt = self.m.rt
        if c.goal is None or rt > c.goal_t or math.hypot(c.goal[0] - c.pos[0], c.goal[2] - c.pos[2]) < 0.6:
            a = self.rng.random() * math.tau
            r = self.rng.uniform(0.5, 4.0 if not lazy else 1.2)
            c.goal = [h.home[0] + math.cos(a) * r * 2.0, 0.0, h.home[2] + math.sin(a) * r * 2.0]
            c.goal_t = rt + self.rng.uniform(2.0, 6.0)
        c.alt = self._ground_top(c.pos[0], c.pos[2]) + 1.2 + math.sin(rt * 1.7 + c.slot) * 0.3
        self._go(c, c.goal[0] - c.pos[0], c.goal[2] - c.pos[2], c.spec["walk"] * (0.5 if lazy else 1.0), check=False)
        c.state, c.anim = "fly", "fly"

    def _fly(self, c, alt):
        c.air = True
        c.landing = False
        c.alt = alt

    def _land(self, c, dt):
        """Come down - on ground it can stand and walk on: over water or the crown of a tree a bird flies on to land
        (its group's place, one of the group already down, the nearest open ground) and comes down there."""
        if not self._landable(c.pos[0], c.pos[2]):
            spot = self._landing_spot(c)
            if spot is not None and math.hypot(spot[0] - c.pos[0], spot[2] - c.pos[2]) > 0.8:
                c.landing = False
                c.alt = max(self._ground_top(c.pos[0], c.pos[2]), spot[1]) + 2.5
                self._go(c, spot[0] - c.pos[0], spot[2] - c.pos[2], c.spec["walk"] * 1.6, check=False)
                c.anim = "fly"
                return
        g = self._ground_top(c.pos[0], c.pos[2])
        c.alt = g - 0.5
        c.landing = True
        c.vel[0] *= 0.9
        c.vel[2] *= 0.9
        c.anim = "fly"
        if c.on_ground or c.pos[1] - g < 0.15:
            c.air = False
            c.landing = False
            c.vel[1] = 0.0
            c.anim = "idle"

    def _landable(self, x, z):
        """Is the top of this column ground a bird can come down on and walk about (not water, lava, leaves or a
        trunk)?  Land not loaded yet counts as ground (the safe-ground rules take over once it is down)."""
        w = self.s.world
        xi, zi = int(math.floor(x)), int(math.floor(z))
        y = w.surface_y(xi, zi)
        if y is None or y == 255:
            return True
        for yy in range(y, y - 4, -1):
            b = w.get(xi, yy, zi)
            if b is None:
                return True
            if not b:
                continue
            if B.IS_LIQUID[b] or b in LEAVES or b in LOGS or b in HAZARD:
                return False
            if B.SOLID[b]:
                return True
        return False                                       # (plants all the way down: no)

    def _landing_spot(self, c):
        """Where a bird over water or treetops comes down: beside one of its group already down, else the nearest
        open ground about, else its group's place.  Looked for now and then, not every tick."""
        m = self.m
        ls = getattr(c, "land_spot", None)
        if ls is not None and m.rt < ls[1]:
            return ls[0]
        h = m.eco.groups.get(c.herd) if c.herd else None
        best = None
        if h is not None:
            for cid in h.members:
                o = m.items.get(cid)
                if o is not None and o is not c and o.alive and not o.air and not o.in_water and self._landable(o.pos[0], o.pos[2]):
                    d = math.hypot(o.pos[0] - c.pos[0], o.pos[2] - c.pos[2])
                    if d < 40.0 and (best is None or d < best[0]):
                        best = (d, [o.pos[0], o.pos[1], o.pos[2]])
        if best is None:
            for r in (5.0, 10.0, 16.0, 24.0, 34.0, 46.0):
                for k in range(8):
                    a = k * math.tau / 8.0 + r * 0.37
                    x = math.floor(c.pos[0] + math.cos(a) * r) + 0.5
                    z = math.floor(c.pos[2] + math.sin(a) * r) + 0.5
                    if self._landable(x, z):
                        best = (r, [x, self._ground_top(x, z), z])
                        break
                if best is not None:
                    break
        if best is None and h is not None:
            for p in (h.den, h.home):
                if p and self._landable(p[0], p[2]):
                    best = (0.0, list(p))
                    break
        spot = best[1] if best else None
        c.land_spot = (spot, m.rt + 4.0)
        return spot

    def _on_canopy(self, c):
        """Standing on leaves or a trunk (a bird come down on a treetop)."""
        if not c.on_ground:
            return False
        b = self.s.world.get(int(math.floor(c.pos[0])), int(math.floor(c.pos[1] - 0.05)), int(math.floor(c.pos[2])))
        return bool(b) and (b in LEAVES or b in LOGS)

    # ------------------------------------------------------------------ kept animals
    def _kept(self, c, dt):
        s = self.s
        tgt = c.owner
        tp = s.npcs.entity_pos(tgt) if hasattr(s, "npcs") else (s.player.pos if tgt == s.player.id else None)
        if c.state in ("charge",) and self._charge(c, dt):
            return
        if c.air:
            return self._land(c, dt)
        if c.stay:
            c.home = c.home or list(c.pos)
            return self._graze(c, dt)
        follow = c.temper == "pet" or c.stay is False
        if follow and tp is not None:
            d = math.dist(tp, c.pos)
            if d > 40.0 and self.catch_up(c, tp):
                return
            if d > 4.0 or (c.state == "follow" and d > 2.5):
                speed = c.base_speed * c.phen.get("speed", 1.0) * 0.9
                if d < 7.0:
                    speed = min(speed, c.spec["walk"] * 1.4)
                dx, dz = tp[0] - c.pos[0], tp[2] - c.pos[2]
                self._go(c, dx, dz, speed)
                c.state, c.target = "follow", tgt
                c.anim = "run" if d > 7 else "walk"
                return
            if c.state == "follow":
                c.state = "idle"
            return self._graze(c, dt)
        # livestock: grazes about where it was tamed (or last left)
        home = c.home or list(c.pos)
        c.home = home
        if c.goal is None or self.m.rt > c.goal_t:
            a = self.rng.random() * math.tau
            r = self.rng.uniform(0.0, 5.0)
            c.goal = [home[0] + math.cos(a) * r, home[1], home[2] + math.sin(a) * r]
            c.goal_t = self.m.rt + self.rng.uniform(8.0, 20.0)
            c.pause = self.m.rt + self.rng.uniform(2.0, 8.0)
        if self.m.rt < getattr(c, "pause", 0.0) or math.hypot(c.goal[0] - c.pos[0], c.goal[2] - c.pos[2]) < 1.0:
            return self._graze(c, dt)
        if self._go_to(c, c.goal, c.spec["walk"]):
            c.state, c.anim = "walk", "walk"

    def catch_up(self, c, tp=None):
        """A pet left far behind (40 blocks and more: the owner jumped down a cliff, swam a river, went on while it
        waited, its land was dropped, the world was reloaded) finds its own way and turns up beside its owner - once
        the owner's own land is there.  True when it did."""
        s = self.s
        if tp is None:
            tp = s.npcs.entity_pos(c.owner) if hasattr(s, "npcs") else (s.player.pos if c.owner == s.player.id else None)
        if tp is None or math.dist(tp, c.pos) <= 40.0:
            return False
        spot = self.m._place(c.spec, [tp[0] + 1.2, tp[1], tp[2] + 1.2])
        if spot and math.dist(spot, tp) < 6.0 and \
                nav.node_ok(s.world, int(math.floor(spot[0])), int(math.floor(spot[1] + 0.05)), int(math.floor(spot[2]))):
            c.pos = spot
            c.vel = [0.0, 0.0, 0.0]
            c.safe = None
            c.air = c.landing = False
            c.in_water = False
            c.shore = None
            self.m._grid_tick = -1
            return True
        return False

    # ------------------------------------------------------------------ the loose: night things, raiders, strays
    def _loose(self, c, dt):
        """Creatures outside the ecology (the walking dead, things of the night, crawlers, raiders, strays): they
        hunt people near them, keep out of the light at night, give up on quarry that stays out of reach, and slink
        off when badly hurt."""
        s = self.s
        m = self.m
        if c.air:
            self._land(c, dt)
        raid = m.raids.get(c.raid) if c.raid else None
        if c.raid and m.raid_over(c):
            return self._withdraw(c, raid, dt)
        if c.state in ("charge",) and self._charge(c, dt):
            return
        p = s.player
        if c.temper in ("hostile", "undead") or (c.temper == "predator" and (self.night or c.hunger > 0.5)):
            best = None
            given_up = c.given_up
            for tid, pos, loud, crouch in self.people():
                if given_up.get(tid, 0) > s.clock.t:
                    continue
                d = math.dist(pos, c.pos)
                if d < (24 if c.temper != "predator" else 14) and (best is None or d < best[0]):
                    if self.night and c.temper in ("hostile", "undead") and self._in_light(pos):
                        continue                       # lit streets and homes are safe from the things of the night
                    if not self._fair_game(c, raid, tid, pos):
                        continue                       # people in a town are safe from the things of the wild
                    best = (d, tid)
            if best:
                if c.state == "hunt" and c.target == best[1]:
                    c.hunt_t += dt
                    if best[0] < c.hunt_best - 0.75:
                        c.hunt_best, c.hunt_t = best[0], 0.0
                    if c.hunt_t > 25.0:
                        given_up[best[1]] = s.clock.t + 300.0
                        c.state, c.target, c.hunt_t, c.hunt_best = "wander", None, 0.0, 1e9
                        c.timer = self.rng.uniform(8, 16)
                        return
                else:
                    c.hunt_t, c.hunt_best = 0.0, best[0]
                c.state, c.target = "hunt", best[1]
            elif c.state == "hunt":
                c.state, c.target = "wander", None
        if c.temper == "prey" and c.state != "flee":
            for tid, pos, loud, crouch in self.people():
                d = math.dist(pos, c.pos)
                if d < 9 and not (crouch and d > 4):
                    c.state, c.target = "flee", tid
                    break
        if c.body.health() < 0.4 and c.temper == "hostile" and c.species not in m.NIGHT_KINDS:
            c.state = "flee"
            if c.target is None:
                c.target = p.id
        elif c.body.health() < 0.5 and c.temper not in ("undead", "hostile"):
            c.state = "flee"
        if raid is not None and c.state not in ("hunt", "flee"):
            # raiders came for a town: on into it at a steady lope until they find someone (they are not wanderers; the
            # bell has rung - the town has the time it takes them to come in to get indoors and turn out)
            t = s.town_by_id.get(raid["town"]) if hasattr(s, "town_by_id") else None
            if t is not None and math.hypot(t["x"] - c.pos[0], t["z"] - c.pos[2]) > 4.0:
                c.state, c.target = "raid", None
                if not self._go(c, t["x"] - c.pos[0], t["z"] - c.pos[2], c.base_speed * c.phen.get("speed", 1.0) * 0.42):
                    self._go(c, -(t["z"] - c.pos[2]), t["x"] - c.pos[0], c.base_speed * 0.4)   # round whatever is in the way
                c.anim = "walk"
                return
        if c.timer <= 0 and c.state not in ("hunt", "flee"):
            c.timer = self.rng.uniform(3, 9)
            c.state = self.rng.choice(["idle", "wander", "wander", "graze"])
            c.target = None
            c.goal = None
        tp = None
        if c.target:
            o = m.items.get(c.target)
            tp = o.pos if o is not None else (s.npcs.entity_pos(c.target) if hasattr(s, "npcs") else None)
        speed = c.base_speed * c.phen.get("speed", 1.0)
        if c.state == "hunt" and tp:
            d = math.dist(tp, c.pos)
            o = m.items.get(c.target)
            if d < c.w + 1.4 and c.cool <= 0 and self._reach_clear(c, tp, (o.h * o.size) if o is not None else 1.8):
                c.cool = 1.2
                c.anim = "attack"
                if o is not None:
                    m.bite(c, o)
                else:
                    s.npcs.attack(c, c.target)
                self._stop(c)
            else:
                self._go(c, tp[0] - c.pos[0], tp[2] - c.pos[2], speed)
                c.anim = "run"
        elif c.state == "flee" and tp:
            self._go(c, c.pos[0] - tp[0], c.pos[2] - tp[2], speed)
            c.anim = "run"
            if math.dist(tp, c.pos) > 20:
                c.state = "idle"
        elif c.state == "wander":
            if c.goal is None or self.rng.random() < 0.01:
                a = self.rng.random() * math.tau
                c.goal = [c.pos[0] + math.cos(a) * 6, c.pos[1], c.pos[2] + math.sin(a) * 6]
                t = None if (c.raid or c.grave) else m.town_near(c.goal[0], c.goal[2], m.TOWN_EDGE)
                if t is not None:
                    # the things of the wild keep to the wild: a walk that would take it into a town turns away from it
                    dx, dz = c.pos[0] - t["x"], c.pos[2] - t["z"]
                    dd = math.hypot(dx, dz) or 1.0
                    c.goal = [c.pos[0] + dx / dd * 8.0, c.pos[1], c.pos[2] + dz / dd * 8.0]
            if not self._go_to(c, c.goal, speed * 0.45):
                c.goal = None
            c.anim = "walk"
        else:
            self._stop(c)
            c.anim = "graze" if c.state == "graze" else "idle"

    def _fair_game(self, c, raid, tid, pos):
        """May this creature of the night (or raider, or stray) go for this person?  Not one in a town - unless it came
        to raid that very town, rose from the town's own graveyard, or that person struck it a moment ago."""
        m = self.m
        if c.grave:
            return True
        pv = getattr(c, "provoked", None)
        if pv and pv[0] == tid and m.rt < pv[1]:
            return True
        if raid is not None:
            t = m.town_near(pos[0], pos[2], m.TOWN_MARGIN)
            return t is not None and t["id"] == raid["town"]
        return not m.in_town(pos)

    def _withdraw(self, c, raid, dt):
        """A raider whose raid is over (its time is up, it has cost the town what a raid may, or it is hurt): off back
        into the wilds, away from the town, and gone once well out of it."""
        m = self.m
        t = self.s.town_by_id.get(raid["town"]) if raid is not None and hasattr(self.s, "town_by_id") else None
        if t is None:
            t = m.town_near(c.pos[0], c.pos[2], m.TOWN_MARGIN)
        if t is None:
            c.left = True
            return
        dx, dz = c.pos[0] - t["x"], c.pos[2] - t["z"]
        d = math.hypot(dx, dz) or 1.0
        rt = m.rt
        if getattr(c, "leave_t", None) is None:
            c.leave_t, c.leave_best, c.leave_gain, c.leave_side = rt, d, rt, 1.0
        if d > t["r"] * 1.1 + m.TOWN_MARGIN + 16.0 or rt - c.leave_t > 60.0:
            c.left = True                                    # out of sight of the town (or slipped away at last): gone
            return
        c.state, c.target = "leave", None
        speed = c.base_speed * c.phen.get("speed", 1.0)
        if d > c.leave_best + 0.5:
            c.leave_best, c.leave_gain = d, rt
        elif rt - c.leave_gain > 4.0:
            c.leave_side, c.leave_gain = -c.leave_side, rt  # getting no further out (water, walls): round the other way
        veer = 0.8 * c.leave_side if rt - c.leave_gain > 1.5 else 0.0
        if not self._go(c, dx / d - dz / d * veer, dz / d + dx / d * veer, speed * 0.9):
            self._go(c, -dz / d * c.leave_side, dx / d * c.leave_side, speed * 0.6)
        c.anim = "run"

    # ================================================================== moving
    def _stop(self, c):
        c.vel[0] *= 0.5
        c.vel[2] *= 0.5
        if abs(c.vel[0]) < 0.05:
            c.vel[0] = 0.0
        if abs(c.vel[2]) < 0.05:
            c.vel[2] = 0.0

    def _go_to(self, c, goal, speed):
        dx, dz = goal[0] - c.pos[0], goal[2] - c.pos[2]
        d = math.hypot(dx, dz)
        if d < 0.3:
            self._stop(c)
            return True
        return self._go(c, dx, dz, min(speed, d * 3.0 + 0.4))

    def _go(self, c, vx, vz, speed, check=True):
        """Head along (vx, vz) at `speed` - turning aside from bad ground.  False when there is no safe way."""
        n = math.hypot(vx, vz)
        if n < 1e-6:
            self._stop(c)
            return False
        vx, vz = vx / n, vz / n
        if check and not c.air:
            d = self._safe_dir(c, vx, vz)
            if d is None:
                self._stop(c)
                return False
            vx, vz = d
        c.vel[0], c.vel[2] = vx * speed, vz * speed
        want = math.atan2(-vx, -vz)
        turn = (want - c.yaw + math.pi) % math.tau - math.pi
        c.yaw += max(-0.5, min(0.5, turn))
        return True

    def _safe_dir(self, c, vx, vz):
        """The direction nearest (vx, vz) whose next steps are all on good ground (None if there is none).  The way
        is looked at half a block ahead, a body length ahead and a little beyond, so no corner of a ledge, a lava
        pool or a pond is cut on the way."""
        rt = self.m.rt
        look = c.w * c.size + 0.75
        x, z = c.pos[0], c.pos[2]
        key = (int(math.floor(x)), int(math.floor(z)), int(math.floor(x + vx * look)), int(math.floor(z + vz * look)),
               int(math.floor(c.pos[1] + 0.05)), int(round(math.atan2(vx, vz) * 4)))
        sc = c.safe
        if sc is not None and sc[0] == key and rt < sc[2]:
            return sc[1]
        res = None
        for turn in (0.0, 0.6, -0.6, 1.2, -1.2, 1.8, -1.8, 2.5, -2.5, math.pi):
            if turn:
                cs, sn = math.cos(turn), math.sin(turn)
                tx, tz = vx * cs - vz * sn, vx * sn + vz * cs
            else:
                tx, tz = vx, vz
            if all(self._ground_ok(c, cx + 0.5, cz + 0.5) for cx, cz in self._cells(x, z, tx, tz, look)) and \
                    self._ground_ok(c, x + tx * (look + 0.9), z + tz * (look + 0.9), soft=True):
                res = (tx, tz)
                break
        c.safe = (key, res, rt + 0.3)
        return res

    @staticmethod
    def _cells(x, z, dx, dz, dist):
        """The grid columns a straight walk of `dist` from (x, z) along (dx, dz) passes over (not the one it is in)."""
        cx, cz = int(math.floor(x)), int(math.floor(z))
        sx = 1 if dx > 0 else -1
        sz = 1 if dz > 0 else -1
        tdx = abs(1.0 / dx) if abs(dx) > 1e-9 else 1e30
        tdz = abs(1.0 / dz) if abs(dz) > 1e-9 else 1e30
        tx = ((cx + (1 if dx > 0 else 0)) - x) / dx if abs(dx) > 1e-9 else 1e30
        tz = ((cz + (1 if dz > 0 else 0)) - z) / dz if abs(dz) > 1e-9 else 1e30
        out = []
        while min(tx, tz) <= dist and len(out) < 8:
            if tx < tz:
                cx += sx
                tx += tdx
            else:
                cz += sz
                tz += tdz
            out.append((cx, cz))
        return out

    def _ground_ok(self, c, x, z, soft=False):
        """Can this animal step onto column (x, z) from where it stands?  No cliff deeper than its `drop`, no lava,
        fire or cactus, no deep water (unless it swims), no unloaded land, no wall it can't hop."""
        w = self.s.world
        xi, zi = int(math.floor(x)), int(math.floor(z))
        yf = int(math.floor(c.pos[1] + 0.05))
        spec = c.spec
        mv = spec["move"]
        if mv == "swim":
            return w.get(xi, yf, zi) == WATER or w.get(xi, yf + 1, zi) == WATER
        b0 = w.get(xi, yf, zi)
        b1 = w.get(xi, yf + 1, zi)
        if b0 is None or b1 is None:
            return False
        if b0 in HAZARD or b1 in HAZARD:
            return False
        tall = c.h * c.size > 1.05
        if b0 and B.SOLID[b0] and not B.IS_LIQUID[b0]:
            top = self._top(w, xi, yf, zi, b0)
            if top <= nav.STEP + 1e-6:
                return not (tall and b1 and B.SOLID[b1])          # a slab, a carpet, snow: walk on up
            # a whole block in the way: only hoppers get up it, and only with room above (never a fence or a wall)
            if spec["climb"] <= 0 or top > 1.0 + 1e-6:
                return False
            for yy in (yf + 1, yf + 2) if tall else (yf + 1,):
                b = w.get(xi, yy, zi)
                if b is None or (b and B.SOLID[b]):
                    return False
            return True
        if tall and b1 and B.SOLID[b1] and not B.IS_LIQUID[b1]:
            return False                                           # a low branch or overhang: no room to pass
        drop = spec["drop"] + (2 if soft else 0)
        for yy in range(yf, yf - drop - 2, -1):
            b = w.get(xi, yy, zi)
            if b is None:
                return False
            if not b:
                continue
            if b in HAZARD:
                return False
            if b == WATER:
                if mv == "amphibious":
                    return True
                deep = w.get(xi, yy - 1, zi) == WATER
                return not deep and yy >= yf - 1
            if B.IS_LIQUID[b]:
                return False
            if B.SOLID[b]:
                return True
        return False                                           # nothing to land on within reach: a cliff

    def _physics(self, c, dt):
        moving = c.air or not c.on_ground or c.vel[1] != 0.0 or abs(c.vel[0]) + abs(c.vel[2]) > 0.02
        if not moving:
            c.settle += dt
            if c.settle < 1.0:
                return
            c.settle = 0.0                                     # now and then: is the ground still there?
        w = self.s.world
        spec = c.spec
        if c.model == "fish" or spec["move"] == "swim":
            c.vel[1] = 0.0
            p, v, og, hit = nav.move_entity(w, c.pos, c.vel, dt, w=min(c.w, 0.45), h=max(0.3, min(c.h, 1.9)), gravity=False)
            if w.get(int(math.floor(p[0])), int(math.floor(p[1])), int(math.floor(p[2]))) != WATER:
                c.vel[0] = -c.vel[0]
                c.vel[2] = -c.vel[2]
                c.yaw += math.pi
                return
            c.pos, c.vel, c.on_ground = p, v, og
            c.in_water = True
            return
        if c.air:
            ty = c.alt
            if not c.landing:
                # keep clear of the land ahead (a hillside, a stand of trees): rise over it in good time
                ahead = self._ground_top(c.pos[0] + c.vel[0] * 0.9, c.pos[2] + c.vel[2] * 0.9)
                here = self._ground_top(c.pos[0], c.pos[2])
                ty = max(ty, ahead + 1.5, here + 1.0) + c.boost
            c.boost = max(0.0, c.boost - dt * 1.5)
            c.vel[1] = clamp((ty - c.pos[1]) * 1.6, -4.0, 4.0)
            p, v, og, hit = nav.move_entity(w, c.pos, c.vel, dt, w=min(c.w, 0.45), h=max(0.3, min(c.h, 1.9)), gravity=False)
            if hit and not c.landing:
                c.boost = min(20.0, c.boost + 3.0)                 # something in the way: up and over
                v[1] = 3.0
            c.pos, c.vel, c.on_ground = p, v, og
            return
        # on foot (or afloat): one step - but steps of a tick each while a hop or a paddle is under way, so an animal far
        # from the player (moved every fourth tick) hops as high and swims as well as a near one: a single long step
        # let gravity eat the hop before it rose, and far animals bobbed at the foot of every one-block rise
        n = 1
        if dt > STEP_DT * 1.5 and (not c.on_ground or c.vel[1] != 0.0 or c.in_water):
            n = int(math.ceil(dt / STEP_DT - 1e-6))
        sdt = dt / n
        bw, bh = min(c.w, 0.45), max(0.3, min(c.h, 1.9))
        for _ in range(n):
            fx, fz = int(math.floor(c.pos[0])), int(math.floor(c.pos[2]))
            c.in_water = w.get(fx, int(math.floor(c.pos[1] + 0.35)), fz) == WATER
            if c.in_water:
                # afloat: paddle at the surface
                head = w.get(fx, int(math.floor(c.pos[1] + 0.9)), fz) == WATER
                c.vel[1] = max(c.vel[1], 1.6 if head else 0.0)
            p, v, og, hit = nav.move_entity(w, c.pos, c.vel, sdt, w=bw, h=bh)
            if hit and (og or c.in_water) and (spec["climb"] > 0 or c.in_water):
                # hop up the block in the way - or, afloat against a bank, scramble out onto it (even those that never
                # hop): afloat, only the head is above the water, so a bank a block above the water is two above the feet
                v[1] = spec["climb"] if og else max(spec["climb"], nav.HOP_V) * 1.5
            c.pos, c.vel, c.on_ground = p, v, og

    @staticmethod
    def _top(w, x, y, z, bid):
        boxes = nav.block_boxes(w, x, y, z, bid)
        return max((b[4] for b in boxes), default=0.0)

    def _reach_clear(self, c, tp, th=1.8):
        """Can the animal's jaws get at its quarry (low or high on the body), or is something solid between them - a
        wall, a closed door, a window, a fence?  Nothing bites through a wall: not a sleeper in a closed house, not a
        person behind a door."""
        a = (c.pos[0], c.pos[1] + max(0.2, c.h * c.size * 0.6), c.pos[2])
        for k in (0.25, 0.6):
            if self._segment_clear(self.s.world, a, (tp[0], tp[1] + max(0.15, th * k), tp[2])):
                return True
        return False

    @staticmethod
    def _segment_clear(w, a, b):
        """No block's collision box on the straight line between a and b (the ends themselves not counted)."""
        dx, dy, dz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        n = max(2, int(math.sqrt(dx * dx + dy * dy + dz * dz) / 0.12) + 1)
        cell = None
        boxes = ()
        for i in range(1, n):
            t = i / n
            x, y, z = a[0] + dx * t, a[1] + dy * t, a[2] + dz * t
            ci = (int(math.floor(x)), int(math.floor(y)), int(math.floor(z)))
            if ci != cell:
                cell = ci
                boxes = nav.block_boxes(w, ci[0], ci[1], ci[2])
            for bx in boxes:
                if ci[0] + bx[0] < x < ci[0] + bx[3] and ci[1] + bx[1] < y < ci[1] + bx[4] and ci[2] + bx[2] < z < ci[2] + bx[5]:
                    return False
        return True

    # ================================================================== places
    def _ground_top(self, x, z):
        y = self.s.world.surface_y(int(math.floor(x)), int(math.floor(z)))
        return (y + 1.0) if y is not None and y != 255 else 70.0

    def _floor_near(self, x, y, z, up=3, down=5):
        """The feet cell of the ground in column (x, z) nearest height y (or None)."""
        w = self.s.world
        xi, zi = int(math.floor(x)), int(math.floor(z))
        yi = int(math.floor(y))
        for dy in [0] + [k for j in range(1, max(up, down) + 1) for k in (j, -j)]:
            if dy > up or -dy > down:
                continue
            yy = yi + dy
            b0, b1 = w.get(xi, yy, zi), w.get(xi, yy - 1, zi)
            if b0 is None or b1 is None:
                return None
            if b1 and B.SOLID[b1] and not B.IS_LIQUID[b1] and b1 not in HAZARD and (not b0 or not B.SOLID[b0]) \
                    and not (b0 and B.IS_LIQUID[b0]):
                return (xi, yy, zi, b1)
        return None

    def _pick_goal(self, h, leader):
        """Somewhere in the home range to walk to next: open, safe ground (grass for grazers), away from people."""
        rng = self.rng
        best = None
        people = self.people()
        spec = h.spec
        margin = self.m.keep_margin(spec)        # hostile packs and territorial animals: never into a town or its margin
        for _ in range(7):
            a = rng.random() * math.tau
            r = h.range * math.sqrt(rng.random())
            x, z = h.home[0] + math.cos(a) * r, h.home[2] + math.sin(a) * r
            # don't wander off from where the group stands now: a walk of a dozen or two blocks at a time
            lx, lz = leader.pos[0], leader.pos[2]
            dd = math.hypot(x - lx, z - lz)
            if dd > 22.0:
                x, z = lx + (x - lx) / dd * 22.0, lz + (z - lz) / dd * 22.0
            if margin is not None and self.m.town_near(x, z, margin) is not None:
                continue
            if spec["move"] == "swim":
                yy = int(math.floor(leader.pos[1]))
                if self.s.world.get(int(math.floor(x)), yy, int(math.floor(z))) == WATER:
                    return [x, leader.pos[1], z]
                continue
            f = self._floor_near(x, leader.pos[1], z, 4, 6)
            if f is None:
                continue
            score = rng.random() * 2.0
            if f[3] in GRAZE:
                score += 2.0
            if abs(f[1] - leader.pos[1]) > 3:
                score -= 2.0
            for pid, ppos, loud, crouch in people:
                pd = math.hypot(ppos[0] - x, ppos[2] - z)
                if pd < 18:
                    score -= (18 - pd) * 0.25
            if best is None or score > best[0]:
                best = (score, [f[0] + 0.5, float(f[1]), f[2] + 0.5])
        return best[1] if best else None

    def _find_cover(self, c, h):
        """A spot in cover near home for the group to rest in: under leaves, by trunks and bushes; else home."""
        w = self.s.world
        rng = self.rng
        margin = self.m.keep_margin(h.spec)
        base = c.pos if math.dist(c.pos, h.home) < h.range * 1.2 else h.home
        if margin is not None and self.m.town_near(base[0], base[2], margin) is not None:
            base = h.home                                       # a hostile pack lies up out in the wild, never by a town
        best = None
        for i in range(26):
            a = i * GOLDEN
            r = 1.5 + i * 0.55
            x, z = base[0] + math.cos(a) * r, base[2] + math.sin(a) * r
            if margin is not None and self.m.town_near(x, z, margin) is not None:
                continue
            f = self._floor_near(x, base[1], z, 4, 6)
            if f is None:
                continue
            xi, yy, zi = f[0], f[1], f[2]
            score = -r * 0.08 + rng.random() * 0.3 - max(0.0, abs(yy - base[1]) - 1.5) * 1.5
            for k in range(2, 10):
                b = w.get(xi, yy + k, zi)
                if b and (b in LEAVES or b in LOGS or B.OPAQUE[b]):
                    score += 2.0 if k < 8 else 1.0
                    break
            near = 0
            for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                b = w.get(xi + dx, yy, zi + dz)
                if b and (b in LEAVES or b in LOGS or (B.SOLID[b] and not B.IS_LIQUID[b])):
                    near += 1
            score += min(near, 2) * 0.5
            if near >= 3:
                score -= 1.0                                   # a hole too tight to lie down in
            if best is None or score > best[0]:
                best = (score, [xi + 0.5, float(yy), zi + 0.5])
        return best[1] if best else list(h.home)

    def _find_water(self, c, h):
        """The nearest bank within reach of home where the ground meets open water: [bank feet, water]."""
        w = self.s.world
        bx, bz = int(math.floor(c.pos[0])), int(math.floor(c.pos[2]))
        margin = self.m.keep_margin(h.spec)      # hostile packs and territorial animals don't drink at a town's water
        for r in range(2, 44, 2):
            pts = []
            for k in range(-r, r + 1, 2):
                pts += [(bx + k, bz - r), (bx + k, bz + r), (bx - r, bz + k), (bx + r, bz + k)]
            best = None
            for x, z in pts:
                y = w.surface_y(x, z)
                if y is None or y == 255:
                    continue
                if w.get(x, y, z) != WATER:
                    continue
                if margin is not None and self.m.town_near(x, z, margin) is not None:
                    continue
                for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    nx, nz = x + dx, z + dz
                    f = self._floor_near(nx, y + 1, nz, 2, 2)
                    if f is None or f[1] < y or f[1] > y + 2:
                        continue
                    if nav.node_ok(w, f[0], f[1], f[2]) is None:
                        continue
                    d = math.hypot(f[0] + 0.5 - c.pos[0], f[2] + 0.5 - c.pos[2])      # the near shore, not the far one
                    if best is None or d < best[0]:
                        best = (d, [[f[0] + 0.5, float(f[1]), f[2] + 0.5], [x + 0.5, float(y), z + 0.5]])
            if best is not None:
                return best[1]
        return None

    def _nearest_land(self, c, bad=None):
        """The nearest bank a swimming walker can climb out onto: one no higher than a block above the water (it
        scrambles up that far) - a higher one only if there is no such bank about; never one it already failed at."""
        w = self.s.world
        bx, by, bz = int(math.floor(c.pos[0])), int(math.floor(c.pos[1])), int(math.floor(c.pos[2]))
        bad = set(bad or ())
        for up, far in ((1, 8), (1, 14), (2, 8)):
            for r in range(1, far + 1):
                for k in range(-r, r + 1):
                    for x, z in ((bx + k, bz - r), (bx + k, bz + r), (bx - r, bz + k), (bx + r, bz + k)):
                        if (x, z) in bad:
                            continue
                        f = self._floor_near(x, by + 1, z, up, 2)
                        if f is not None and w.get(x, f[1], z) != WATER:
                            return [x + 0.5, float(f[1]), z + 0.5]
        return None
