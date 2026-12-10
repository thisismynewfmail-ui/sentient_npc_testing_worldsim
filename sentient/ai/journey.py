"""What people do on long journeys and expeditions (sim/explorers.py runs the expeditions themselves).

Actions (registered with the other actions, so the brain, habits and saves know them):

* Trek - the leader walks the coarse route (ai/routes.py) waypoint by waypoint with the local planner (nav.PathSearch
  through Action.go), asking for the chunks ahead and waiting for them if they are not there yet; blocked, they try a
  little to one side, then the next waypoint, then mark the cell blocked and plan the route again from where they
  stand.  The others follow the leader (and catch up out of sight if they fall far behind).  The leader waits for
  stragglers.
* Muster - meet at the lodge door before setting off.
* PrepareSupplies - the leader takes what the plan calls for from the lodge's supply chests.
* Recruit - the leader asks someone in person (they answer for their own reasons; see Explorers.willing).
* RestBreak, CampOut (by the fire in the evening, on a bedroll at night - or on the ground beside the fire),
  ExploreSite (walking the site, looking about, writing in the field journal), Report (at the lodge's table).
* RelieveOutdoors - out on the trail there is no privy: a few steps away from the others.
* GatherAt - dig out the ore someone saw in a cliff (a "gather" intention, ai/landscape.py), or work the site a work
  party was sent to.

candidates() is called by Brain.candidates: it offers these to people on an expedition (and makes town errands that
are now far out of reach count for little), and offers GatherAt to a miner who noticed ore.
"""
import math
import random

from ..world import blocks as B
from . import actions as A
from . import nav
from . import routes as R

register = A.register
feet_cell = A.feet_cell


def _X(ctx):
    return getattr(ctx.s, "explorers", None)


def _exp(ctx, act):
    X = _X(ctx)
    return X.exps.get(act.kw.get("exp")) if X is not None else None


def _cell(world, p, r=3):
    """A place to stand on the ground at or near a route point, read off the world where the chunk is loaded - never up
    in a tree's crown (the top of the column often is), on a trunk, in the water or under a roof (nav.nearest_ground;
    the point's own height, the land's by the map, chooses between a ledge and the ground under it).  A little farther
    afield if there is none that near; None if there is none at all (on to the next waypoint)."""
    y_ref = p[1] if len(p) > 1 and isinstance(p[1], (int, float)) else None
    c = nav.nearest_ground(world, p[0], p[2], y_ref, radius=r)
    if c is None and r < 6:
        c = nav.nearest_ground(world, p[0], p[2], y_ref, radius=6)
    return c


def _loaded(world, p):
    return world.get_chunk(int(math.floor(p[0])) >> 4, int(math.floor(p[2])) >> 4) is not None


@register
class Trek(A.Action):
    """Walk the expedition's route (the leader), or keep up with the leader (everyone else)."""
    name = "trek"
    label = "on an expedition"
    group = "travel"

    def start(self, npc, ctx):
        ex = _exp(ctx, self)
        if ex is None or ex["state"] not in ("travelling", "returning"):
            return False
        self.cur_i = None
        self.fails = 0
        self.skips = 0
        self.wait = 0.0
        self.repath = 0.0
        self.label = "on the way back from %s" % ex["goal"].get("name", "an expedition") if ex["leg"] == "back" else \
            ("on an expedition to %s" % ex["goal"].get("name", "the wilds") if ex["kind"] == "expedition" else
             "on the way to %s" % ex["goal"].get("name", "somewhere"))
        return True

    def step(self, npc, ctx, dt):
        ex = _exp(ctx, self)
        if ex is None or ex["state"] not in ("travelling", "returning") or npc.id not in ex["members"]:
            return "done"
        self.t += dt
        if ex["leader"] == npc.id:
            return self._lead(npc, ctx, dt, ex)
        return self._follow(npc, ctx, dt, ex)

    # -- the leader: waypoint to waypoint ------------------------------------------------------------------------
    def _lead(self, npc, ctx, dt, ex):
        X = _X(ctx)
        w = ctx.world
        pts = (ex.get("route") or {}).get("pts") or []
        i = ex.get("ri", 1)
        if i >= len(pts):
            ex["arrived"] = True
            npc.vel[0] = npc.vel[2] = 0.0
            return "done"
        # wait for anyone who has fallen behind
        lag = 0.0
        for nid in ex["members"]:
            o = ctx.active.get(nid)
            if o is not None and o is not npc:
                lag = max(lag, math.hypot(o.pos[0] - npc.pos[0], o.pos[2] - npc.pos[2]))
        if lag > 14.0 and self.wait < 25.0:
            self.wait += dt
            npc.vel[0] = npc.vel[2] = 0.0
            npc.anim = "idle"
            npc.pose = "look_around" if int(self.t) % 6 < 3 else None
            return "run"
        if lag < 8.0:
            self.wait = 0.0
        p = pts[i]
        if not _loaded(w, p):
            X.request_ahead(ex, npc)
            npc.vel[0] = npc.vel[2] = 0.0
            npc.anim = "idle"
            npc.pose = "thinking"                    # (the way ahead isn't there yet: a look at the map)
            return "run"
        d2 = math.hypot(p[0] - npc.pos[0], p[2] - npc.pos[2])
        if d2 < (2.6 if p[3] not in ("bridge", "ford") else 1.6):
            self._reached(ex, i, walked=True)
            return "run"
        if self.cur_i != i or (self.mover is None and self.search is None):
            cell = _cell(w, p)
            if cell is None:
                if i < len(pts) - 1:
                    self._reached(ex, i, walked=False)   # nowhere to stand there (a tree, a boulder): on to the next
                    return "run"
                ex["arrived"] = True
                return "done"
            self.cur_i = i
            if not self.go(npc, ctx, cell, near=1.8, max_nodes=2600):
                return self._blocked(npc, ctx, ex, i)
        r = self.move(npc, ctx, dt)
        npc.anim = "walk" if self.mover is not None else "idle"
        npc.pose = None
        if r == "arrived":
            if math.hypot(p[0] - npc.pos[0], p[2] - npc.pos[2]) < 6.0 or self.goal is None:
                self._reached(ex, i, walked=True)
            else:
                self.mover = self.search = None
        elif r == "stuck":
            return self._blocked(npc, ctx, ex, i)
        return "run"

    def _reached(self, ex, i, walked=True):
        ex["ri"] = i + 1
        self.cur_i = None
        self.mover = self.search = None
        self.fails = 0
        if walked:
            self.skips = 0                         # (only a waypoint really walked to clears the skipped ones)
        if ex["ri"] >= len((ex.get("route") or {}).get("pts") or []):
            ex["arrived"] = True

    def _blocked(self, npc, ctx, ex, i):
        """The local way to the next waypoint is blocked: a little to one side, then the next waypoint, then plan the
        route again from here with this cell marked as blocked."""
        X = _X(ctx)
        self.fails += 1
        self.mover = self.search = None
        pts = ex["route"]["pts"]
        p = pts[i]
        w = ctx.world
        if self.fails == 1:
            dx, dz = p[0] - npc.pos[0], p[2] - npc.pos[2]
            L = math.hypot(dx, dz) or 1.0
            for side in (1, -1):
                q = [p[0] - dz / L * 6.0 * side, p[1], p[2] + dx / L * 6.0 * side]
                c = _cell(w, q, 3)
                if c and self.go(npc, ctx, c, near=1.8, max_nodes=2600):
                    self.cur_i = i
                    return "run"
        if self.fails <= 2 and i < len(pts) - 1 and self.skips < 2:
            self.skips += 1
            self._reached(ex, i, walked=False)
            return "run"
        if self.fails <= 4:
            self.fails = max(self.fails, 3)
            lm = R.landmap(ctx.s.wm)
            lm.block(p[0], p[2], ctx.now() + 3600.0)
            g = ex["goal"] if ex["leg"] == "out" else {"x": ex["home"][0], "z": ex["home"][2]}
            route = R.plan_route(lm, (npc.pos[0], npc.pos[2]), (g["x"], g["z"]), max_nodes=9000, trail=X.trail_at,
                                 trail_mode="follow", now=ctx.now())
            if route and len(route["pts"]) >= 2:
                ex["route"] = route
                ex["ri"] = 1
                self.cur_i = None
                ex.setdefault("replans", 0)
                ex["replans"] += 1
                return "run"
        # nothing works from here: the leader gets as close as the land allows, and that will have to do
        ex["arrived"] = True
        return "done"

    # -- everyone else: keep up -------------------------------------------------------------------------------------
    def _follow(self, npc, ctx, dt, ex):
        lead = ctx.active.get(ex["leader"])
        if lead is None:
            npc.vel[0] = npc.vel[2] = 0.0
            npc.anim = "idle"
            return "run"
        d = math.hypot(lead.pos[0] - npc.pos[0], lead.pos[2] - npc.pos[2])
        k = ex["members"].index(npc.id) if npc.id in ex["members"] else 1
        want = 2.4 + (k % 3) * 0.9
        if d > want + 0.8 or abs(lead.pos[1] - npc.pos[1]) > 2.5:
            self.repath -= dt
            if (self.mover is None and self.search is None) or self.repath <= 0:
                self.repath = 1.4
                cell = (int(math.floor(lead.pos[0])), int(math.floor(lead.pos[1] + 0.05)), int(math.floor(lead.pos[2])))
                if not self.go(npc, ctx, cell, near=want, run=d > 12, max_nodes=2400):
                    self.mover = None
            r = self.move(npc, ctx, dt)
            npc.anim = ("run" if d > 12 else "walk") if self.mover is not None else "idle"
            best = getattr(self, "best_d", None)
            if best is None or d < best - 0.5:
                self.best_d, self.no_progress = d, 0.0
            else:
                self.no_progress = getattr(self, "no_progress", 0.0) + dt
            if (r == "stuck" and d > 20) or (self.no_progress > 9.0 and d > 14) or d > 40:
                ctx.teleport_near(npc, lead.pos, ground=True)     # caught up out of sight (on the ground, never up a tree)
                self.best_d, self.no_progress = None, 0.0
                self.mover = self.search = None
        else:
            if self.mover:
                self.mover.release_doors(ctx.world, npc)
            self.mover = self.search = None
            npc.vel[0] = npc.vel[2] = 0.0
            npc.anim = "idle"
            self.best_d = None
        return "run"


@register
class Muster(A.Action):
    """Meet the others at the lodge door before setting off."""
    name = "muster"
    label = "getting ready to set off"
    group = "travel"

    def start(self, npc, ctx):
        ex = _exp(ctx, self)
        X = _X(ctx)
        if ex is None or ex["state"] != "departing":
            return False
        mp = X.muster_point(ex)
        c = nav.nearest_standable(ctx.world, mp[0], mp[1], mp[2], 3) or mp
        k = ex["members"].index(npc.id) if npc.id in ex["members"] else 0
        if k:
            c2 = nav.nearest_standable(ctx.world, c[0] + (k % 3) - 1, c[1], c[2] + (k // 3) - 1, 2)
            c = c2 or c
        self.spot = c
        return self.go(npc, ctx, c, near=1.5, max_nodes=6000) or True

    def step(self, npc, ctx, dt):
        ex = _exp(ctx, self)
        if ex is None or ex["state"] != "departing":
            return "done"
        self.t += dt
        if self.mover is not None or self.search is not None:
            r = self.move(npc, ctx, dt)
            npc.anim = "walk" if self.mover is not None else "idle"
            if r == "stuck":
                self.mover = self.search = None
            return "run"
        npc.vel[0] = npc.vel[2] = 0.0
        npc.anim = "idle"
        npc.pose = "arms_crossed" if int(self.t) % 9 < 4 else "look_around"
        if math.hypot(self.spot[0] + 0.5 - npc.pos[0], self.spot[2] + 0.5 - npc.pos[2]) > 4.0 and self.t > 2.0:
            self.go(npc, ctx, self.spot, near=1.5, max_nodes=4000)
        return "run"


@register
class PrepareSupplies(A.AtAnchor):
    """The leader fills the packs from the lodge's supply chests."""
    name = "outfit"
    label = "packing supplies"
    group = "chores"
    dur = (4.0, 6.0)

    def on_arrive(self, npc, ctx):
        super().on_arrive(npc, ctx)
        npc.anim = "reach"

    def perform(self, npc, ctx, dt):
        npc.anim = "reach"
        if self.t >= self.d:
            ex = _exp(ctx, self)
            X = _X(ctx)
            if ex is None:
                return "fail"
            got = X.take_from_chest(ex, self.a, npc)
            X.gather_supplies(ex, chest_items=got)
            X._log(ex, "%s packed supplies from the lodge (%s)" % (npc.d["first"], ", ".join("%d %s" % (v, k) for k, v in got.items()) or "the chests were bare"))
            ctx.say(npc, random.choice(["Rations, water, bedrolls... that should do.", "Right, the packs are ready.",
                                        "Torches, bandages - all set."]))
            return "done"
        return "run"


@register
class Recruit(A.Action):
    """Ask someone in person to come along (they have their own reasons to say yes or no)."""
    name = "recruit"
    label = "asking someone along"
    group = "social"

    def start(self, npc, ctx):
        ex = _exp(ctx, self)
        self.other = self.kw.get("other")
        if ex is None or ex["state"] != "preparing" or not self.other:
            return False
        o = ctx.active.get(self.other)
        if o is None:
            return False
        self.repath = 0.0
        self.spoke = None
        return True

    def step(self, npc, ctx, dt):
        ex = _exp(ctx, self)
        o = ctx.active.get(self.other)
        if ex is None or o is None:
            return "fail"
        self.t += dt
        inv = ex["invited"].get(self.other) or {}
        d = math.hypot(o.pos[0] - npc.pos[0], o.pos[2] - npc.pos[2])
        if self.spoke is None:
            if d > 2.4:
                self.repath -= dt
                if (self.mover is None and self.search is None) or self.repath <= 0:
                    self.repath = 1.5
                    cell = (int(math.floor(o.pos[0])), int(math.floor(o.pos[1] + 0.05)), int(math.floor(o.pos[2])))
                    if not self.go(npc, ctx, cell, near=2.0, max_nodes=3000):
                        return "fail"
                self.move(npc, ctx, dt)
                npc.anim = "walk" if self.mover is not None else "idle"
                return "fail" if self.t > 60 else "run"
            npc.vel[0] = npc.vel[2] = 0.0
            npc.look = ("ent", o.id)
            npc.anim = "talk"
            ctx.say(npc, random.choice(["%s! I'm off to %s - will you come with me?", "Fancy an expedition, %s? We're going to %s.",
                                        "%s, I could use company on the way to %s. Are you in?"]) % (o.d["first"], ex["goal"].get("name", "the wilds")))
            self.spoke = self.t
            return "run"
        npc.anim = "idle"
        if self.t - self.spoke > 2.5:
            yes = inv.get("ans") == "yes"
            o.look = ("ent", npc.id)
            ctx.say(o, random.choice(["Count me in!", "Why not - I've always wanted to see it.", "Yes! When do we leave?"]) if yes else
                    random.choice(["Sorry, I can't get away just now.", "Not this time, I'm afraid.", "Out there? No, thank you."]))
            inv["asked"] = True
            return "done"
        return "run"


@register
class RestBreak(A.Action):
    """A break on the trail: sit or stand about, eat and drink (the brain's own candidates), then on."""
    name = "rest_break"
    label = "taking a break on the trail"
    group = "leisure"

    def start(self, npc, ctx):
        ex = _exp(ctx, self)
        if ex is None or ex["state"] != "resting":
            return False
        npc.vel[0] = npc.vel[2] = 0.0
        self.pose = random.choice(["squat", "idle", "squat"])
        return True

    def step(self, npc, ctx, dt):
        ex = _exp(ctx, self)
        if ex is None or ex["state"] != "resting":
            return "done"
        self.t += dt
        npc.vel[0] = npc.vel[2] = 0.0
        npc.anim = self.pose if self.pose != "idle" else "idle"
        npc.pose = "stretch" if self.t < 3 else (None if self.pose == "squat" else "look_around")
        npc.body.energy = min(1.0, npc.body.energy + dt * 0.0008 * ctx.time_scale)
        return "run"


@register
class CampOut(A.Action):
    """Camp: by the fire in the evening, asleep on a bedroll at night (or on the ground beside the fire)."""
    name = "camp"
    label = "camping"
    group = "sleep"

    def start(self, npc, ctx):
        ex = _exp(ctx, self)
        if ex is None or ex["state"] != "camping":
            return False
        self.phase = "fire"
        self.bed = None
        self.spot = None
        self.asleep = False
        return True

    def _fire(self, ex):
        camp = ex.get("camp") or {}
        return camp.get("fire")

    def step(self, npc, ctx, dt):
        X = _X(ctx)
        ex = _exp(ctx, self)
        if ex is None or ex["state"] != "camping":
            return "done"
        self.t += dt
        h = ctx.hour()
        tired = npc.body.energy < 0.35
        bedtime = h >= 21.0 or h < 6.5 or tired
        fire = self._fire(ex)
        npc.near_fire = bool(fire and math.dist((fire[0] + 0.5, fire[1], fire[2] + 0.5), npc.pos) < 3.6)
        if self.asleep:
            npc.sleeping = True
            npc.anim = "sleep"
            npc.vel = [0.0, 0.0, 0.0]
            npc.body.energy = min(1.0, npc.body.energy + dt * 0.0035 * ctx.time_scale)
            npc.mind.needs["comfort"] = min(1.0, npc.mind.needs["comfort"] + dt * 0.0015)
            if not bedtime and npc.body.energy > 0.9:
                self._wake(npc)
            return "run"
        if bedtime:
            bed = X.camp_bed(npc)
            if bed is not None and ctx.world.get(*bed["p"]) == B.BEDROLL:
                if self.bed is not bed:
                    self.bed = bed
                    self.mover = self.search = None
                    if not self.go(npc, ctx, bed["s"], near=0.8, max_nodes=900):
                        self._lie_down(npc, None, fire, ctx.world)
                        return "run"
                r = self.move(npc, ctx, dt)
                npc.anim = "walk" if self.mover is not None else "idle"
                if r in ("arrived", "stuck"):
                    self._lie_down(npc, bed, fire, ctx.world)
                return "run"
            # no bedroll: on the ground by the fire
            if self.spot is None:
                self.spot = self._ground_spot(npc, ctx, fire)
                if self.spot is not None:
                    self.go(npc, ctx, self.spot, near=0.8, max_nodes=900)
            r = self.move(npc, ctx, dt) if (self.mover or self.search) else "arrived"
            npc.anim = "walk" if self.mover is not None else "idle"
            if r in ("arrived", "stuck"):
                self._lie_down(npc, None, fire, ctx.world)
            return "run"
        # the evening: by the fire
        if fire is not None:
            if self.spot is None:
                self.spot = self._ground_spot(npc, ctx, fire)
                if self.spot is not None:
                    self.go(npc, ctx, self.spot, near=0.9, max_nodes=900)
            if self.mover is not None or self.search is not None:
                r = self.move(npc, ctx, dt)
                npc.anim = "walk" if self.mover is not None else "idle"
                if r == "stuck":
                    self.mover = self.search = None
                return "run"
            npc.vel[0] = npc.vel[2] = 0.0
            if self.spot is not None and math.hypot(self.spot[0] + 0.5 - npc.pos[0], self.spot[2] + 0.5 - npc.pos[2]) < 1.2:
                npc.pos[0], npc.pos[2] = self.spot[0] + 0.5, self.spot[2] + 0.5     # (settled on the spot by the fire)
            npc.anim = "kneel"
            npc.pose = "hands_to_fire"
            dx, dz = fire[0] + 0.5 - npc.pos[0], fire[2] + 0.5 - npc.pos[2]
            if abs(dx) + abs(dz) > 1e-3:
                npc.yaw = math.atan2(-dx, -dz)
        else:
            npc.vel[0] = npc.vel[2] = 0.0
            npc.anim = "squat"
        return "run"

    RING = ((2, 0), (2, 2), (0, 2), (-2, 2), (-2, 0), (-2, -2), (0, -2), (2, -2))

    def _ground_spot(self, npc, ctx, fire):
        """A place by the fire: two steps out from it, straight or diagonal (well within its light - the things of
        the night keep away from whoever is in the light; see sim/creatures.py and perception.light_at, which looks
        for lights an even number of steps away), else anywhere near."""
        w = ctx.world
        reg = ctx.s.townreg
        base = fire or [int(npc.pos[0]), int(npc.pos[1]), int(npc.pos[2])]
        k = hash(npc.id) % 8
        taken = {tuple(getattr(o, "camp_spot", None) or ()) for o in ctx.active.values() if o is not npc}
        for radius in (0, 1):
            for j in range(8):
                ox, oz = self.RING[(k + j) % 8]
                c = nav.nearest_standable(w, base[0] + ox, base[1], base[2] + oz, radius, ground=True)
                if c and fire is not None and not fire[1] - 2 <= c[1] <= fire[1]:
                    continue                          # (not up on a bank above the fire, nor down a hollow)
                if c and reg.building_at(c[0], c[2]) is not None:
                    continue                          # (by the fire - not in the house beside a camp at a town's edge)
                if c and (fire is None or (c[0], c[2]) != (fire[0], fire[2])) and w.get(*c) != B.BEDROLL and tuple(c) not in taken:
                    npc.camp_spot = tuple(c)          # (others look for a spot of their own)
                    return c
        return None

    def _lie_down(self, npc, bed, fire=None, world=None):
        self.asleep = True
        npc.sleeping = True
        npc.anim = "sleep"
        npc.vel = [0.0, 0.0, 0.0]
        if bed is not None:
            head, foot = bed["p"], bed.get("ft") or bed["p"]
            x, z = (head[0] + foot[0]) / 2.0 + 0.5, (head[2] + foot[2]) / 2.0 + 0.5
            if fire is not None:
                # (on the half of the bedroll an even number of steps from the fire: within its light as the
                # creatures judge it - see _ground_spot)
                x, z = _even_from(x, fire[0]), _even_from(z, fire[2])
            npc.pos = [x, head[1] + 0.36, z]
            npc.yaw = {0: 0.0, 1: -math.pi / 2, 2: math.pi, 3: math.pi / 2}.get(bed.get("f", 0), 0.0)
            npc.blanket = True
        elif fire is not None and world is not None:
            x, z = _even_from(npc.pos[0], fire[0]), _even_from(npc.pos[2], fire[2])
            c = (int(math.floor(x)), int(math.floor(npc.pos[1] + 0.05)), int(math.floor(z)))
            ok = nav.node_ok(world, *c)
            if ok and ok[1] >= nav.STAND_H and (c[0], c[2]) != (fire[0], fire[2]):
                npc.pos = [x, npc.pos[1], z]

    def _wake(self, npc):
        self.asleep = False
        npc.sleeping = False
        npc.blanket = False
        if self.bed is not None and self.bed.get("s"):
            st = self.bed["s"]
            npc.pos = [st[0] + 0.5, st[1] + 0.01, st[2] + 0.5]
        npc.anim = "idle"

    def stop(self, npc, ctx):
        if self.asleep:
            self._wake(npc)
        npc.near_fire = False
        npc.blanket = False
        npc.camp_spot = None
        super().stop(npc, ctx)


@register
class ExploreSite(A.Action):
    """At the site: walk about it, look at everything, write it down in the field journal."""
    name = "explore_site"
    label = "exploring"
    group = "curiosity"

    def start(self, npc, ctx):
        ex = _exp(ctx, self)
        if ex is None or ex["state"] not in ("exploring", "working"):
            return False
        g = ex["goal"]
        self.center = (g["x"], g.get("y", 64), g["z"])
        self.label = "exploring %s" % g.get("name", "the site")
        self.look_t = 0.0
        self.writing = 0.0
        return True

    def step(self, npc, ctx, dt):
        ex = _exp(ctx, self)
        if ex is None or ex["state"] not in ("exploring",):
            return "done"
        self.t += dt
        if self.writing > 0:
            self.writing -= dt
            npc.vel[0] = npc.vel[2] = 0.0
            npc.anim = "write"
            npc.held = "field_journal" if npc.inv.count("field_journal") else "quill"
            return "run"
        if self.mover is None and self.search is None:
            self.look_t -= dt
            if self.look_t > 0:
                npc.vel[0] = npc.vel[2] = 0.0
                npc.anim = "idle"
                npc.pose = "look_around"
                return "run"
            if random.random() < 0.3:
                self.writing = random.uniform(4.0, 7.0)
                npc.mind.needs["purpose"] = min(1.0, npc.mind.needs["purpose"] + 0.04)
                return "run"
            for _ in range(4):
                ang = random.uniform(0, math.tau)
                r = random.uniform(4.0, 13.0)
                c = _cell(ctx.world, [self.center[0] + math.cos(ang) * r, self.center[1], self.center[2] + math.sin(ang) * r], 3)
                if c and self.go(npc, ctx, c, near=1.5, max_nodes=1800):
                    break
            self.look_t = random.uniform(3.0, 6.0)
            npc.held = None
            return "run"
        r = self.move(npc, ctx, dt)
        npc.anim = "walk" if self.mover is not None else "idle"
        if r in ("arrived", "stuck"):
            self.mover = self.search = None
            npc.mind.feel("curiosity", 0.05, None, "the old stones", None, ctx.now())
        return "run"


@register
class Report(A.Action):
    """Back at the lodge: the leader goes to the cartographer's table and tells what they found."""
    name = "report_lodge"
    label = "reporting to the lodge"
    group = "work"

    def start(self, npc, ctx):
        ex = _exp(ctx, self)
        if ex is None or ex["state"] != "reporting":
            return False
        lodge = ctx.s.townreg.by_key.get(ex.get("lodge")) if ex.get("lodge") else None
        target = None
        if lodge is not None:
            for a in lodge.get("anchors", []):
                if a["k"] == "station" and a.get("station") == "cartographer_table" and a.get("s"):
                    target = a["s"]
                    self.table = a["p"]
                    break
        if target is None:
            h = ex["home"]
            target = [int(h[0]), int(h[1]), int(h[2])]
            self.table = None
        self.spoke = None
        return self.go(npc, ctx, target, near=1.4, max_nodes=7000) or True

    def step(self, npc, ctx, dt):
        X = _X(ctx)
        ex = _exp(ctx, self)
        if ex is None or ex["state"] != "reporting":
            return "done"
        self.t += dt
        if self.mover is not None or self.search is not None:
            r = self.move(npc, ctx, dt)
            npc.anim = "walk" if self.mover is not None else "idle"
            if r == "stuck" or self.t > 90:
                self.mover = self.search = None
            return "run"
        npc.vel[0] = npc.vel[2] = 0.0
        if self.table is not None:
            p = self.table
            npc.look = ("pos", (p[0] + 0.5, p[1] + 0.8, p[2] + 0.5))
        npc.anim = "write"
        npc.held = "quill"
        if self.spoke is None:
            self.spoke = self.t
        if self.t - self.spoke > 5.0:
            X.report(ex, by_phone=False)
            X._set_state(ex, "done")
            return "done"
        return "run"


@register
class RelieveOutdoors(A.Action):
    """Out on the trail there is no privy: a few steps away from the others, out of their way."""
    name = "relieve"
    label = "stepping aside"
    group = "hygiene"
    interruptible = False

    def start(self, npc, ctx):
        others = [o.pos for o in ctx.active.values() if o is not npc and math.dist(o.pos, npc.pos) < 20]
        base = feet_cell(npc)
        best = None
        for k in range(10):
            ang = k * math.pi / 5 + random.uniform(-0.2, 0.2)
            c = nav.nearest_standable(ctx.world, int(base[0] + math.cos(ang) * 8), base[1], int(base[2] + math.sin(ang) * 8), 2, ground=True)
            if not c:
                continue
            gap = min([math.dist(c, o) for o in others] or [99.0])
            if best is None or gap > best[0]:
                best = (gap, c)
        if best is None:
            self.phase = "do"
            return True
        return self.go(npc, ctx, best[1], near=1.2, max_nodes=900) or True

    def step(self, npc, ctx, dt):
        if self.phase == "go":
            self.walk_t = getattr(self, "walk_t", 0.0) + dt
            r = self.move(npc, ctx, dt)
            npc.anim = "walk" if self.mover is not None else "idle"
            if r in ("arrived", "stuck") or self.walk_t > 20.0:
                self.phase = "do"
                self.t = 0.0
                npc.vel[0] = npc.vel[2] = 0.0
            return "run"
        self.t += dt
        npc.vel[0] = npc.vel[2] = 0.0
        npc.anim = "squat"
        if self.t > 6.0:
            npc.body.bladder = 0.0
            return "done"
        return "run"


@register
class GatherAt(A.Action):
    """Dig out ore seen in a cliff (a miner's "gather" intention), or work the site a work party was sent to."""
    name = "gather_at"
    label = "digging"
    group = "work"

    def start(self, npc, ctx):
        self.it = self.kw.get("intent")
        self.count = 0
        ex = _exp(ctx, self)
        if ex is not None:
            g = ex["goal"]
            self.kind = "wood" if g.get("res") == "timber" else ("crop" if g.get("res") == "fertile" else "ore")
            self.site = (int(g["x"]), int(g.get("y", 64)), int(g["z"]))
            self.label = {"wood": "felling timber", "crop": "clearing land", "ore": "mining"}.get(self.kind, "working")
            return self._next(npc, ctx)
        if not self.it:
            return False
        d = self.it.get("data") or {}
        self.kind = "ore" if d.get("kind") in ("ore", "gem") else "wood"
        self.site = tuple(d.get("p") or ())
        if len(self.site) != 3:
            return False
        bid = ctx.world.get(*self.site)
        if bid is None:
            return False
        if bid not in (B.bid(n) for n in ("coal_ore", "iron_ore", "copper_ore", "tin_ore", "gold_ore", "silver_ore", "gem_ore",
                                          "saltpeter_ore", "sulfur_ore")):
            npc.mind.intents.drop(self.it)
            return False
        self.target = self.site
        st = d.get("s")
        stand = tuple(st) if st else nav.nearest_standable(ctx.world, self.site[0], self.site[1], self.site[2], 2)
        if not stand:
            return False
        self.phase = "go"
        return self.go(npc, ctx, stand, near=1.4, max_nodes=4000)

    def _next(self, npc, ctx):
        if self.kind == "crop":
            self.target = None
            self.phase = "do"
            return True
        t = ctx.find_resource(npc, self.kind, near=self.site, radius=14) if _loaded(ctx.world, self.site) else None
        if not t:
            self.target = None
            self.phase = "do"
            return True
        self.target = t
        stand = nav.nearest_standable(ctx.world, t[0], t[1], t[2], 2)
        if not stand:
            self.target = None
            self.phase = "do"
            return True
        self.phase = "go"
        return self.go(npc, ctx, stand, near=1.4, max_nodes=3000) or True

    def step(self, npc, ctx, dt):
        ex = _exp(ctx, self)
        if self.kw.get("exp") and (ex is None or ex["state"] != "working"):
            return "done"
        if self.phase == "go":
            r = self.move(npc, ctx, dt)
            npc.anim = "walk" if self.mover is not None else "idle"
            if r == "stuck":
                if ex is not None:
                    self.target = None
                    self.phase = "do"
                    return "run"
                return "fail"
            if r == "arrived":
                self.phase = "do"
                self.t = 0.0
            return "run"
        self.t += dt
        npc.vel[0] = npc.vel[2] = 0.0
        if self.target is None:
            # the site: work it as the land allows (clearing, digging about)
            npc.anim = "farm" if self.kind == "crop" else ("chop" if self.kind == "wood" else "mine")
            npc.held = "iron_hoe" if self.kind == "crop" else ("iron_axe" if self.kind == "wood" else "iron_pickaxe")
            npc.mind.needs["purpose"] = min(1.0, npc.mind.needs["purpose"] + dt * 0.002)
            if self.t > 12.0 and ex is not None:
                self.t = 0.0
                self._next(npc, ctx)
            return "run" if ex is not None else ("done" if self.t > 8 else "run")
        x, y, z = self.target
        npc.look = ("pos", (x + 0.5, y + 0.5, z + 0.5))
        npc.anim = "chop" if self.kind == "wood" else "mine"
        npc.held = "iron_axe" if self.kind == "wood" else "iron_pickaxe"
        bid = ctx.world.get(x, y, z)
        hard = B.HARDNESS[bid] if bid else 1.0
        if self.t >= 1.4 + hard * 0.8:
            if bid and bid != B.bid("bedrock"):
                # (broken with the tool in hand: a pickaxe for rock and ore, an axe for wood)
                tool = {"kind": "axe" if self.kind == "wood" else "pickaxe", "tier": 3}
                drops = ctx.s.break_block(x, y, z, cause=("npc", npc.id), tool=tool, actor_pos=npc.pos, drop=False)
                ctx.hear_noise((x + 0.5, y + 0.5, z + 0.5), 0.6, "break", npc.id)
                for it in drops:
                    left = npc.inv.add(it)
                    if left:
                        ctx.drop_item(left, (x + 0.5, y + 0.5, z + 0.5))
            self.count += 1
            npc.mind.needs["purpose"] = min(1.0, npc.mind.needs["purpose"] + 0.02)
            if self.it is not None:
                npc.mind.intents.drop(self.it)
                npc.mind.feel("pride", 0.1, None, "dug out the ore I spotted", None, ctx.now())
                nxt = ctx.find_resource(npc, self.kind, near=(x, y, z), radius=3)
                if nxt and self.count < 6 and npc.inv.slots.count(None) > 2:
                    self.target = nxt
                    self.t = 0.0
                    return "run"
                return "done"
            self.t = 0.0
            self._next(npc, ctx)
        return "run"


def _even_from(v, f):
    """Nudge a coordinate so that its block is an even number of steps from f: a hair across the boundary it sits
    on (the middle of a bedroll), else into the next block."""
    c = math.floor(v)
    if (c - f) % 2 == 0:
        return v
    return c - 0.05 if v - c < 0.5 else c + 1.05


# ---------------------------------------------------------------------------
# brain candidates
TOWN_BOUND = None


def _town_bound():
    global TOWN_BOUND
    if TOWN_BOUND is None:
        TOWN_BOUND = tuple(c for c in (A.Work, A.Vend, A.BuyAt, A.FetchFood, A.Farm, A.Patrol, A.Build, A.Gather, A.Travel, A.Visit,
                                       A.ChangeClothes, A.StoreItems, A.SitAt, A.UseFixture, A.WarmUp, A.Sleep, A.DrinkAt, A.SeekCompany,
                                       A.SeekSolitude) if c is not None)
    return TOWN_BOUND


def _target_of(kw):
    a = kw.get("anchor")
    if isinstance(a, dict) and a.get("p"):
        return a.get("s") or a["p"]
    for k in ("pos", "dest"):
        if kw.get(k):
            return kw[k]
    it = kw.get("intent")
    if isinstance(it, dict):
        d = it.get("data") or {}
        return d.get("s") or d.get("p")
    return None


def candidates(brain, ctx, n, out, add, sch, exposed):
    """Brain.candidates hook: expedition members get what their expedition needs of them (and town errands far out of
    reach count for little); a miner who saw ore in the rock may go and dig it out."""
    X = _X(ctx)
    ex, role = (X.role(n.id) if X is not None and X.enabled else (None, None))
    if ex is None:
        _gather(ctx, n, add, sch, exposed)
        return
    st = ex["state"]
    eid = ex["id"]
    if st == "preparing":
        if role == "leader":
            a = X.supply_anchor(ex)
            packing = not ex.get("prepared") and a is not None and a.get("s") and not sch["night"]
            if packing:
                add(1.0, PrepareSupplies, "I need to pack the supplies", anchor=a, exp=eid)
            for oid, inv in ex["invited"].items():
                if not inv.get("asked") and oid in ctx.active and not sch["night"]:
                    # (the packs first, then the asking round - unless there is nothing to pack here)
                    add(0.8 if packing else 0.95, Recruit, "I'll ask %s to come along" % ctx.name_of(oid), exp=eid, other=oid)
                    break
        return
    if st == "departing":
        add(1.3, Muster, "Time to set off for %s" % ex["goal"].get("name", "the wilds"), exp=eid)
        return
    if st == "reporting":
        if role == "leader":
            add(1.25, Report, "The lodge needs to hear what we found", exp=eid)
        return
    if not ex.get("away"):
        return
    # out in the wilds: home, work and the shops are far away
    bound = _town_bound()
    for c in out:
        if c[1] in bound:
            tgt = _target_of(c[3])
            if tgt is None or math.hypot(tgt[0] - n.pos[0], tgt[2] - n.pos[2]) > 40.0 or c[1] in (A.Work, A.Vend, A.Patrol, A.Farm, A.Build):
                c[0] *= 0.06
        elif c[1] is A.Wander:
            c[0] *= 0.3
    if st in ("travelling", "returning"):
        add(1.25, Trek, "On to %s" % (ex["goal"].get("name", "the goal") if ex["leg"] == "out" else "home"), exp=eid)
    elif st == "resting":
        add(1.1, RestBreak, "A break would do us good", exp=eid)
    elif st == "camping":
        add(1.5 if (sch["night"] or ctx.hour() >= 20.0) else 1.2, CampOut, "We camp here tonight", exp=eid)
    elif st == "exploring":
        add(1.15, ExploreSite, "So this is %s" % ex["goal"].get("name", "it"), exp=eid)
    elif st == "working":
        add(1.15, GatherAt, "Work to do out here", exp=eid)
    if n.body.bladder > 0.6:
        add(n.body.bladder ** 2 * 1.5, RelieveOutdoors, "I need a moment")


def _gather(ctx, n, add, sch, exposed):
    it = n.mind.intents.top("gather")
    if not it or exposed or sch["night"] or n.age < 16:
        return
    d = it.get("data") or {}
    p = d.get("p")
    if not p or math.dist(p, n.pos) > 60.0:
        return
    w = 0.3 + it["w"] * 0.55 + (0.25 if sch["working"] and n.profession == "miner" else 0.0)
    add(w, GatherAt, "There's %s showing in the rock over there" % str(d.get("block", "ore")).replace("_", " "), intent=it)
