"""NPC actions: small state machines the brain picks from.

Every action knows how to get where it needs to be (path + Mover), what to do
there, how long it takes, which animation/pose/held item to show, which needs
it satisfies and what it changes in the world (blocks, items, money,
relationships).  step() returns 'run', 'done' or 'fail'.
"""
import math
import random

from ..world import blocks as B
from ..items import items as I
from . import nav

b = B.bid
GROUP = {}


def register(cls):
    GROUP[cls.name] = cls
    return cls


def feet_cell(npc):
    return (int(math.floor(npc.pos[0])), int(math.floor(npc.pos[1] + 0.05)), int(math.floor(npc.pos[2])))


def dist_to(npc, p):
    return math.sqrt((npc.pos[0] - p[0] - 0.5) ** 2 + (npc.pos[2] - p[2] - 0.5) ** 2 + (npc.pos[1] - p[1]) ** 2 * 0.5)


class Action:
    name = "base"
    label = "doing something"
    group = "idle"
    anim = "idle"
    interruptible = True
    priority = 0

    def __init__(self, **kw):
        self.kw = kw
        self.mover = None
        self.search = None          # a path search in progress (spread over ticks)
        self.t = 0.0
        self.phase = "go"
        self.goal = None
        self.fail_count = 0
        self.result = None

    # -- helpers -----------------------------------------------------------
    def go(self, npc, ctx, goal, near=0.0, run=False, max_nodes=5000):
        """Start planning a path to goal cell.  Short paths are found at once; longer searches continue over the next
        ticks (move() reports 'moving' while the person stops to think), so no single tick stalls the world.
        Returns False only when it is clear at once that there is no way there."""
        if goal is None:
            return False
        self.goal = tuple(goal)
        self.run, self.near, self.max_nodes = run, near, max_nodes
        start = feet_cell(npc)
        if start == self.goal or (near > 0 and dist_to(npc, goal) <= near):
            self.mover = None
            self.search = None
            return True
        # re-planning toward (nearly) the same place: keep walking the old route until the new one is ready,
        # so people following someone don't stop dead every time they look for a better way
        old = self.mover
        keep = (old is not None and not old.done and getattr(old, "goal", None) is not None
                and math.dist(old.goal, self.goal) < 8.0)
        self.search = nav.PathSearch(ctx.world, start, self.goal, max_nodes=max_nodes, cost_fn=ctx.path_cost(npc), near=near)
        self.mover = old if keep else None
        if self.search.failed:
            self.search = None
            return keep
        self.search.step(ctx.path_budget(npc, 220))
        if self.search.done:
            return self._finish_search(npc, ctx) != "stuck"
        return True

    def _new_mover(self, npc, path):
        """Walk a freshly found path, starting from the waypoint the person has already reached
        (they may have kept walking while it was planned)."""
        m = nav.Mover(path, npc.walk_speed() * (2.3 if self.run else 1.0))
        best, bi = None, 0
        for k in range(min(len(path), 8)):
            c = path[k]
            if abs(c[3] - npc.pos[1]) > 1.2:
                continue
            d = math.hypot(c[0] + 0.5 - npc.pos[0], c[2] + 0.5 - npc.pos[2])
            if best is None or d < best:
                best, bi = d, k
        if best is not None:
            m.i = min(len(path) - 1, bi + 1) if best < 0.8 else bi
        m.goal = self.goal
        return m

    def _finish_search(self, npc, ctx):
        """A search ended: follow its path, else head for a midpoint of a long trip, else get as close as we can."""
        search, self.search = self.search, None
        path = search.result
        old = self.mover if (self.mover is not None and not self.mover.done) else None
        if not path:
            start = search.start if hasattr(search, "start") else feet_cell(npc)
            goal = self.goal
            d = math.hypot(goal[0] - start[0], goal[2] - start[2])
            if d > 40 and not getattr(search, "midpoint", False):
                mx = int(start[0] + (goal[0] - start[0]) / d * 30)
                mz = int(start[2] + (goal[2] - start[2]) / d * 30)
                mid = nav.nearest_standable(ctx.world, mx, start[1], mz, 4)
                if mid:
                    self.search = nav.PathSearch(ctx.world, start, mid, max_nodes=self.max_nodes, cost_fn=ctx.path_cost(npc), near=2.0)
                    self.search.midpoint = True
                    self.search.leg = getattr(search, "leg", False)
                    if not self.search.failed:
                        return "moving"
                    self.search = None
            part = search.partial()
            if part and len(part) > 1 and math.dist(part[-1][:3], start) >= 2.0:
                path = part                      # the closest we can get; replan from there
            elif old is not None:
                return "moving"                  # no better way found: carry on along the route we have
            else:
                return "stuck"
        path = list(path)
        if getattr(search, "leg", False) and old is not None and tuple(old.path[-1][:3]) == tuple(path[0][:3]):
            # the next leg of a long trip: run on into it without cutting the corners of the current one
            m = nav.Mover(list(old.path) + path[1:], old.speed)
            m.i, m.opened, m.progress_t, m.last_d = old.i, old.opened, old.progress_t, old.last_d
        else:
            m = self._new_mover(npc, path)
            if old is not None:
                m.opened = old.opened            # doors opened on the old route still get closed behind us
        m.goal = self.goal
        self.mover = m
        npc.anim = "run" if self.run else "walk"
        return "moving"

    def move(self, npc, ctx, dt):
        """Advance along the path.  Returns 'arrived', 'moving' or 'stuck'."""
        if self.search is not None:
            if not self.search.done:
                self.search.step(ctx.path_budget(npc, 400))
            if not self.search.done:
                if self.mover is not None and not self.mover.done:
                    # still thinking about the way ahead: carry on along the current route meanwhile
                    if self.mover.step(npc, ctx.world, dt, ctx.on_door) != "moving":
                        npc.vel[0] = npc.vel[2] = 0.0
                else:
                    npc.vel[0] = npc.vel[2] = 0.0
                return "moving"
            r = self._finish_search(npc, ctx)
            if r == "stuck":
                return "stuck"
            if self.search is not None and self.mover is None:
                return "moving"
        if self.mover is None:
            return "arrived"
        r = self.mover.step(npc, ctx.world, dt, ctx.on_door)
        if r == "moving" and self.search is None and self.goal and not getattr(self.mover, "leg_ahead", False):
            # a partial route toward a far goal: plan the next leg from its end before we get there
            path = self.mover.path
            if len(path) - self.mover.i <= 4 and path and math.dist(path[-1][:3], self.goal) > 2.5 + self.near:
                self.mover.leg_ahead = True
                end = tuple(path[-1][:3])
                self.search = nav.PathSearch(ctx.world, end, self.goal, max_nodes=self.max_nodes, cost_fn=ctx.path_cost(npc),
                                             near=max(1.0, self.near))
                self.search.leg = True
                if self.search.failed:
                    self.search = None
        if r == "arrived":
            if self.search is not None:
                return "moving"                  # the next leg is being planned
            if self.goal and dist_to(npc, self.goal) > 2.5:
                # partial path toward a far goal: keep going
                if not self.go(npc, ctx, self.goal, near=max(1.0, self.near), run=self.run, max_nodes=self.max_nodes):
                    return "stuck"
                return "moving"
            self.mover = None
        elif r == "stuck":
            self.fail_count += 1
            if self.fail_count > 3:
                return "stuck"
            if self.goal and not self.go(npc, ctx, self.goal, near=max(1.0, self.near), run=self.run, max_nodes=self.max_nodes):
                return "stuck"
            npc.vel[1] = 6.0 if npc.on_ground else npc.vel[1]
            return "moving"
        return r

    def planning(self):
        return self.search is not None

    def start(self, npc, ctx):
        return True

    def step(self, npc, ctx, dt):
        return "done"

    def stop(self, npc, ctx):
        if self.mover:
            self.mover.release_doors(ctx.world, npc)
        npc.anim = "idle"
        npc.pose = None
        npc.held = None
        npc.sitting = None
        npc.sleeping = False
        npc.look = None                # whoever they were looking at for this, they stop (no gaze left following anyone)

    def describe(self):
        return self.label


# ---------------------------------------------------------------------------
@register
class Idle(Action):
    name = "idle"
    label = "taking a moment"

    def start(self, npc, ctx):
        self.dur = self.kw.get("dur", random.uniform(3, 8))
        npc.anim = "idle"
        self.pose = idle_pose(npc)
        return True

    def step(self, npc, ctx, dt):
        self.t += dt
        if random.random() < dt * 0.4:
            npc.look = ("yaw", npc.yaw + random.uniform(-1.2, 1.2))
        if self.t > 1.5 and npc.pose is None:
            npc.pose = self.pose
        return "done" if self.t >= self.dur else "run"


def idle_pose(npc):
    """How someone stands while waiting, from their persona and mood: the proud put their hands on their hips,
    the shy clasp their hands, the disciplined fold them behind their back, the bored cross their arms..."""
    t = npc.tags
    if npc.age < 5:
        return None
    em = npc.mind.emotions if npc.mind else {}
    grown = npc.age >= 14
    w = [(None, 1.0),
         ("hands_on_hips", 0.12 + t.get("proud", 0) * 1.1 + t.get("aggressive", 0) * 0.3),
         ("hand_on_hip", (0.12 + t.get("outgoing", 0) * 0.5 + t.get("flirtatious", 0) * 0.3) if grown else 0.03),
         ("arms_crossed", 0.08 + t.get("serious", 0) * 0.7 + t.get("rude", 0) * 0.5 + em.get("boredom", 0) * 0.6 + em.get("anger", 0) * 0.5),
         ("arms_behind_back", 0.08 + t.get("disciplined", 0) * 0.6 + t.get("refined", 0) * 0.5 + t.get("modest", 0) * 0.3),
         ("hands_clasped", 0.06 + t.get("shy", 0) * 0.7 + t.get("pious", 0) * 0.4 + t.get("gentle", 0) * 0.3),
         ("head_tilt", 0.06 + t.get("curious", 0) * 0.4 + (t.get("funny", 0) + t.get("kind", 0)) * 0.2 + em.get("joy", 0) * 0.3),
         ("thinking", 0.04 + t.get("intellectual", 0) * 0.7)]
    if npc.sex == "f" and grown:
        w.append(("hair_tuck", 0.04 + t.get("shy", 0) * 0.3 + t.get("romantic", 0) * 0.2))
    if t.get("shy", 0) > 0.4:
        w.append(("shy", t.get("shy", 0) * 0.5))
    if npc.body and npc.body.energy < 0.35:
        w.append(("stretch", 0.35))
    tot = sum(x for _, x in w)
    r = random.random() * tot
    for pose, x in w:
        r -= x
        if r <= 0:
            return pose
    return None


@register
class Wander(Action):
    name = "wander"
    label = "taking a stroll"
    group = "leisure"

    def start(self, npc, ctx):
        c = feet_cell(npc)
        for _ in range(6):
            tx, tz = c[0] + random.randint(-14, 14), c[2] + random.randint(-14, 14)
            goal = nav.nearest_standable(ctx.world, tx, c[1], tz, 3)
            if goal and ctx.privacy_ok(npc, goal) and self.go(npc, ctx, goal, near=1.0, max_nodes=1500):
                return True
        return False

    def step(self, npc, ctx, dt):
        r = self.move(npc, ctx, dt)
        if r == "arrived":
            return "done"
        if r == "stuck":
            return "fail"
        npc.mind.needs["fun"] = min(1.0, npc.mind.needs["fun"] + dt * 0.002)
        return "run"


@register
class SeekSolitude(Action):
    """Had enough of people: go somewhere quiet - home, or a spot away from the crowd - until ready for company again."""
    name = "solitude"
    label = "getting some space"
    group = "leisure"

    def start(self, npc, ctx):
        goal = ctx.quiet_spot(npc)
        if not goal:
            return False
        self.stay = random.uniform(40.0, 90.0)
        return self.go(npc, ctx, goal, near=1.2, max_nodes=4000)

    def step(self, npc, ctx, dt):
        if self.phase == "go":
            r = self.move(npc, ctx, dt)
            npc.anim = "walk" if self.mover is not None else "idle"
            if r == "stuck":
                return "fail"
            if r == "arrived":
                self.phase = "be"
                npc.pose = random.choice(["arms_crossed", "hands_behind_back", None])
            return "run"
        self.t += dt
        npc.anim = "idle"
        npc.vel[0] = npc.vel[2] = 0.0
        if npc.mind.company > 0.7 or self.t > self.stay:
            return "done"
        if getattr(npc, "near_people", 0) > 1.5 and self.t > 10:
            return "fail"                     # followed by a crowd: try elsewhere next time
        return "run"


@register
class SeekCompany(Action):
    """Missing people: go where they are - a friend's usual haunt, the tavern, the market - or toward a voice."""
    name = "seek_company"
    label = "looking for company"
    group = "social"

    def start(self, npc, ctx):
        goal = self.kw.get("pos") or ctx.company_spot(npc)
        if not goal:
            return False
        goal = [int(math.floor(goal[0])), int(math.floor(goal[1])), int(math.floor(goal[2]))]
        return self.go(npc, ctx, goal, near=2.5, max_nodes=5000)

    def step(self, npc, ctx, dt):
        r = self.move(npc, ctx, dt)
        npc.anim = "walk" if self.mover is not None else "idle"
        if getattr(npc, "near_people", 0) > 0.5:
            return "done"                     # found people: the brain will strike up a conversation
        if r in ("arrived", "stuck"):
            return "done" if r == "arrived" else "fail"
        return "run"


@register
class CallOut(Action):
    """Alone too long: call out to anyone who might hear - and listen for an answer."""
    name = "call_out"
    label = "calling out"
    group = "social"

    def start(self, npc, ctx):
        npc.vel[0] = npc.vel[2] = 0.0
        ctx.call_out(npc)
        self.phase = "wait"
        return True

    def step(self, npc, ctx, dt):
        self.t += dt
        npc.anim = "idle"
        npc.pose = "wave" if self.t < 2.5 else "head_tilt"
        if self.t > 9.0:
            return "done"
        return "run"


@register
class ReportCrime(Action):
    """Tell a guard what they saw: walk to one (or to the guardhouse), or telephone if they carry one."""
    name = "report"
    label = "going to tell the guard"
    group = "safety"

    def start(self, npc, ctx):
        self.it = self.kw.get("intent")
        if not self.it:
            return False
        if ctx.has_phone(npc):
            g = ctx.any_guard(npc)
            if g is not None:
                self.phone = g
                self.phase = "call"
                npc.vel[0] = npc.vel[2] = 0.0
                ctx.say(npc, "Hello? Guard? I need to report something.")
                return True
        tgt = ctx.nearest_guard(npc)
        if tgt is None:
            npc.mind.intents.bump("report", None, -0.25)          # nobody to tell: the urge fades
            return False
        self.tgt = tgt
        self.repath = 0.0
        if tgt[0] == "place":
            a = tgt[1]
            return self.go(npc, ctx, a.get("s") or a["p"], near=1.5, max_nodes=6000)
        return True

    def step(self, npc, ctx, dt):
        self.t += dt
        if self.phase == "call":
            npc.anim = "phone"
            if self.t > 4.0:
                ctx.deliver_report(npc, self.phone, self.it, by_phone=True)
                return "done"
            return "run"
        if self.t > 120:
            return "fail"
        if self.tgt[0] == "place":
            g = ctx.nearest_guard(npc)
            if g and g[0] == "guard":
                self.tgt = g
                self.mover = self.search = None
                return "run"
            if getattr(self, "waiting", None) is None:
                r = self.move(npc, ctx, dt)
                npc.anim = "walk" if self.mover is not None else "idle"
                if r == "stuck":
                    return "fail"
                if r == "arrived":
                    self.waiting = 0.0                    # at the guardhouse: wait, and call for a guard
                    self.called = -99.0
                return "run"
            self.waiting += dt
            npc.anim = "idle"
            npc.vel[0] = npc.vel[2] = 0.0
            if self.waiting - self.called > 10.0:
                self.called = self.waiting
                ctx.shout(npc, random.choice(["Guard! I need a guard!", "Is there a guard here?", "Hello? Guard!"]), "shout")
            if self.waiting > 45.0:
                npc.mind.intents.bump("report", None, -0.3)
                return "fail"
            return "run"
        gid = self.tgt[1]
        gp = ctx.entity_pos(gid)
        if gp is None:
            return "fail"
        g0 = ctx.npc(gid) if hasattr(ctx, "npc") else None
        if g0 is not None and g0.d.get("display"):
            return "fail"                              # that guard is held in a Display Stand's field: no report to them
        d = math.hypot(gp[0] - npc.pos[0], gp[2] - npc.pos[2])
        if d > 2.3:
            self.repath -= dt
            if (self.mover is None and self.search is None) or self.repath <= 0:
                self.repath = 1.5
                cell = (int(math.floor(gp[0])), int(math.floor(gp[1] + 0.05)), int(math.floor(gp[2])))
                if not self.go(npc, ctx, cell, near=1.8, run=d > 12, max_nodes=4000):
                    return "fail"
            self.move(npc, ctx, dt)
            npc.anim = ("run" if d > 12 else "walk") if self.mover is not None else "idle"
            return "run"
        npc.vel[0] = npc.vel[2] = 0.0
        npc.look = ("ent", gid)
        npc.anim = "talk"
        if not getattr(self, "spoke", False):
            self.spoke = True
            self.talk_t = self.t
            ctx.say(npc, "Guard! %s - I saw %s %s." % (random.choice(["Please, listen", "Excuse me", "You need to hear this"]),
                                                        ctx.name_of(self.it.get("target")), (self.it.get("data") or {}).get("crime", "do something terrible")))
        elif self.t - self.talk_t > 3.0:
            g = ctx.npc(gid)
            if g is not None:
                ctx.deliver_report(npc, g, self.it, by_phone=False)
            return "done"
        return "run"


@register
class Pursue(Action):
    """A guard goes after someone they saw or were told about."""
    name = "pursue"
    label = "pursuing a suspect"
    group = "combat"

    def start(self, npc, ctx):
        self.it = self.kw.get("intent")
        if not self.it or not ctx.entity_pos(self.it.get("target")):
            return False
        self.repath = 0.0
        ctx.draw_weapon(npc)
        return True

    def step(self, npc, ctx, dt):
        self.t += dt
        tid = self.it.get("target")
        tp = ctx.known_pos(npc, tid, 45.0) if hasattr(ctx, "known_pos") else ctx.entity_pos(tid)
        if tp is None or not ctx.entity_alive(tid) or self.t > 150:
            npc.mind.intents.drop(self.it)        # lost them (they never tracked anyone through walls)
            return "done"
        d = math.hypot(tp[0] - npc.pos[0], tp[2] - npc.pos[2])
        npc.look = ("ent", tid)
        if d > 2.2:
            self.repath -= dt
            if (self.mover is None and self.search is None) or self.repath <= 0:
                self.repath = 1.2
                cell = (int(math.floor(tp[0])), int(math.floor(tp[1] + 0.05)), int(math.floor(tp[2])))
                if not self.go(npc, ctx, cell, near=1.6, run=True, max_nodes=4000):
                    return "fail"
            self.move(npc, ctx, dt)
            npc.anim = "run" if self.mover is not None else "idle"
            return "run"
        npc.vel[0] = npc.vel[2] = 0.0
        npc.mind.intents.drop(self.it)
        ctx.confront(npc, tid, self.it)
        return "done"


@register
class Visit(Action):
    """Go and see a place they heard about or noticed - a new shop, the well someone mentioned."""
    name = "visit"
    label = "having a look around"
    group = "curiosity"

    def start(self, npc, ctx):
        self.it = self.kw.get("intent")
        d = (self.it or {}).get("data") or {}
        goal = d.get("s") or d.get("p")
        if not goal:
            return False
        return self.go(npc, ctx, goal, near=1.5, max_nodes=6000)

    def step(self, npc, ctx, dt):
        if self.phase == "go":
            r = self.move(npc, ctx, dt)
            npc.anim = "walk" if self.mover is not None else "idle"
            if r == "stuck":
                npc.mind.intents.drop(self.it)
                return "fail"
            if r == "arrived":
                self.phase = "look"
            return "run"
        self.t += dt
        npc.anim = "idle"
        npc.look = None
        if self.t > 8.0:
            d = self.it.get("data") or {}
            if d.get("kind") and d.get("p"):
                npc.mind.places.learn(d["kind"], d["p"], ctx.now(), stand=d.get("s"), building=self.it.get("target"), town=npc.town, ok=True)
            npc.mind.needs["fun"] = min(1.0, npc.mind.needs["fun"] + 0.05)
            npc.mind.intents.drop(self.it)
            return "done"
        return "run"


@register
class Emote(Action):
    """A feeling too strong to keep inside: jumping for joy, crying into their hands, sinking to their knees -
    and in the worst of it down onto all fours - or stamping in a rage. The body shows what the mind feels."""
    name = "emote"
    label = "overcome"
    group = "leisure"
    interruptible = True

    KINDS = {
        "joy": ("cheer", "jumping for joy", (6.0, 10.0)),
        "despair": ("despair", "in despair", (18.0, 34.0)),
        "cry": ("cry", "crying", (12.0, 22.0)),
        "rage": ("rage", "furious", (6.0, 11.0)),
        "sulk": ("sulk", "sulking", (12.0, 20.0)),
        "giddy": ("giddy", "giddy", (6.0, 10.0)),
    }

    def start(self, npc, ctx):
        k = self.kw.get("kind", "cry")
        if k not in self.KINDS or ctx.now() - getattr(npc, "last_emote_t", -1e9) < (150.0 if k in ("joy", "giddy") else 75.0):
            return False
        npc.last_emote_t = ctx.now()
        self.anim, self.label, d = self.KINDS[k]
        self.d = random.uniform(*d)
        self.phase = "do"
        npc.vel[0] = npc.vel[2] = 0.0
        line = self.kw.get("line")
        if line:
            ctx.say(npc, line)
        return True

    def step(self, npc, ctx, dt):
        self.t += dt
        npc.vel[0] = npc.vel[2] = 0.0
        npc.anim = self.anim
        npc.pose = None
        m = npc.mind
        # crying is a release: sadness and grief ease while it lasts; a rage burns itself out
        if self.anim in ("cry", "despair"):
            for e in ("sadness", "grief", "loneliness"):
                if e in m.emotions:
                    m.emotions[e] = max(0.0, m.emotions[e] - dt * 0.004)
        elif self.anim == "rage" and "anger" in m.emotions:
            m.emotions["anger"] = max(0.0, m.emotions["anger"] - dt * 0.01)
        if self.anim == "despair" and self.t > 6 and npc.mind.emotions.get("grief", 0) + npc.mind.emotions.get("sadness", 0) < 0.4:
            return "done"
        return "done" if self.t >= self.d else "run"


@register
class GoTo(Action):
    """Walk somewhere (home, a meeting place) because they said they would."""
    name = "goto"
    label = "on the way"
    group = "travel"

    def start(self, npc, ctx):
        pos = self.kw.get("pos")
        if not pos:
            return False
        self.label = self.kw.get("label", self.label)
        return self.go(npc, ctx, [int(pos[0]), int(pos[1]), int(pos[2])], near=1.2, max_nodes=8000)

    def step(self, npc, ctx, dt):
        r = self.move(npc, ctx, dt)
        npc.anim = "walk" if self.mover is not None else "idle"
        if r == "arrived":
            return "done"
        return "fail" if r == "stuck" else "run"


@register
class SleepRough(Action):
    """Exhausted and no bed within reach: find shelter close by (or stay put indoors) and sleep where they are."""
    name = "sleep_rough"
    label = "sleeping rough"
    group = "sleep"

    def start(self, npc, ctx):
        wx = ctx.weather_here(npc)
        if wx.get("sheltered"):
            self.phase = "sleep"
            self._lie(npc)
            return True
        spot = ctx.warm_spot(npc)
        if spot and self.go(npc, ctx, spot.get("s") or spot["p"], near=1.5, max_nodes=5000):
            return True
        self.phase = "sleep"
        self._lie(npc)
        return True

    def _lie(self, npc):
        npc.sleeping = True
        npc.anim = "sleep"
        npc.vel = [0.0, 0.0, 0.0]

    def step(self, npc, ctx, dt):
        if self.phase == "go":
            r = self.move(npc, ctx, dt)
            npc.anim = "walk" if self.mover is not None else "idle"
            if r in ("arrived", "stuck"):
                self.phase = "sleep"
                self._lie(npc)
            return "run"
        self.t += dt
        b = npc.body
        b.energy = min(1.0, b.energy + dt * 0.0025 * ctx.time_scale)
        if b.energy > 0.7 or self.t > 400 or b.thirst > 0.85 or b.hunger > 0.9:
            return "done"
        return "run"


@register
class Patrol(Action):
    """A guard on duty walks the streets from door to door, looking about - and sees trouble for themselves."""
    name = "patrol"
    label = "on patrol"
    group = "work"

    def start(self, npc, ctx):
        self.legs = random.randint(3, 6)
        self.pause = 0.0
        return self._next(npc, ctx)

    def _next(self, npc, ctx):
        for _ in range(3):
            goal = ctx.patrol_point(npc)
            if goal and self.go(npc, ctx, goal, near=1.5, max_nodes=4000):
                self.legs -= 1
                return True
        return False

    def step(self, npc, ctx, dt):
        self.t += dt
        if self.pause > 0:
            self.pause -= dt
            npc.anim = "idle"
            npc.vel[0] = npc.vel[2] = 0.0
            if self.pause <= 0 and (self.legs <= 0 or not self._next(npc, ctx)):
                return "done"
            return "run"
        r = self.move(npc, ctx, dt)
        npc.anim = "walk" if self.mover is not None else "idle"
        if r in ("arrived", "stuck"):
            self.pause = random.uniform(3.0, 7.0)         # stop, look around
            npc.look = None
        npc.mind.needs["purpose"] = min(1.0, npc.mind.needs["purpose"] + dt * 0.001)
        return "run"


class AtAnchor(Action):
    """Go to an anchor's stand point, then perform for a while."""
    use_anim = "idle"
    dur = (6.0, 12.0)

    def anchor_target(self, npc, ctx):
        a = self.kw.get("anchor")
        return a

    def relocate(self, npc, ctx):
        """The thing this errand was for is gone from its spot: where is it (or another like it) now?  None: give up."""
        return None

    def _anchor_still_there(self, npc, ctx):
        """Furniture can be moved or broken at any time: check the thing is still where we think, and if not, look
        for where it is now (relocate) - so nobody walks to a bed that is no longer there."""
        ok_fn = getattr(ctx, "anchor_ok", None)
        if ok_fn is None or ok_fn(self.a):
            return True
        gone = getattr(ctx, "anchor_gone", None)
        if gone is not None:
            gone(npc, self.a)
        na = self.relocate(npc, ctx)
        if not na or not ok_fn(na):
            return False
        self.a = na
        self.kw["anchor"] = na
        return True

    def start(self, npc, ctx):
        self.a = self.anchor_target(npc, ctx)
        if not self.a:
            return False
        if not self._anchor_still_there(npc, ctx):
            return False
        stand = self.a.get("s") or self.a.get("p")
        self.d = random.uniform(*self.dur)
        return self.go(npc, ctx, stand, near=0.0, max_nodes=9000)

    def perform(self, npc, ctx, dt):
        return "run" if self.t < self.d else "done"

    def on_arrive(self, npc, ctx):
        p = self.a["p"]
        npc.look = ("pos", (p[0] + 0.5, p[1] + 0.8, p[2] + 0.5))
        npc.anim = self.use_anim
        dx, dz = p[0] + 0.5 - npc.pos[0], p[2] + 0.5 - npc.pos[2]
        if abs(dx) + abs(dz) > 1e-3:
            npc.yaw = math.atan2(-dx, -dz)

    def step(self, npc, ctx, dt):
        self._chk = getattr(self, "_chk", 0.0) + dt
        if self._chk > 1.5:
            self._chk = 0.0
            old = self.a
            if not self._anchor_still_there(npc, ctx):
                return "fail"
            if self.a is not old:
                if self.phase != "go":
                    return "fail"                  # it went from under them: get up and decide afresh
                if not self.go(npc, ctx, self.a.get("s") or self.a.get("p"), near=0.0, max_nodes=9000):
                    return "fail"
                return "run"
        if self.phase == "go":
            r = self.move(npc, ctx, dt)
            if r == "stuck":
                return "fail"
            if r == "arrived":
                if not self._anchor_still_there(npc, ctx):
                    return "fail"
                # use things standing beside them, never from across the room
                p = self.a["p"]
                dx = max(p[0] - npc.pos[0], 0.0, npc.pos[0] - (p[0] + 1))
                dz = max(p[2] - npc.pos[2], 0.0, npc.pos[2] - (p[2] + 1))
                if math.hypot(dx, dz) > 1.6 or abs(npc.pos[1] - p[1]) > 2.6:
                    self.retries = getattr(self, "retries", 0) + 1
                    stand = self.a.get("s") or p
                    if self.retries > 2 or not self.go(npc, ctx, stand, near=0.0):
                        return "fail"
                    return "run"
                self.phase = "do"
                self.on_arrive(npc, ctx)
            return "run"
        self.t += dt
        return self.perform(npc, ctx, dt)


@register
class Sleep(AtAnchor):
    name = "sleep"
    label = "sleeping"
    group = "sleep"
    dur = (60.0, 90.0)

    def relocate(self, npc, ctx):
        fn = getattr(ctx, "my_bed", None)
        return fn(npc) if fn else None             # the bed was moved: the one the house has now

    def on_arrive(self, npc, ctx):
        bed = self.a
        npc.sleeping = True
        npc.anim = "sleep"
        head = bed["p"]
        foot = bed.get("ft") or head
        npc.pos = [(head[0] + foot[0]) / 2.0 + 0.5, head[1] + 0.56, (head[2] + foot[2]) / 2.0 + 0.5]
        npc.yaw = {0: 0.0, 1: -math.pi / 2, 2: math.pi, 3: math.pi / 2}.get(bed.get("f", 0), 0.0)
        npc.vel = [0.0, 0.0, 0.0]
        ctx.say(npc, None)
        night = getattr(ctx, "nightwear_time", None)
        if night is None or night(npc):
            ctx.change_outfit(npc, "sleep")        # into their pyjamas, nightgown or sleeping robe for the night

    def perform(self, npc, ctx, dt):
        b = npc.body
        b.energy = min(1.0, b.energy + dt * 0.0035 * ctx.time_scale)
        npc.mind.needs["comfort"] = min(1.0, npc.mind.needs["comfort"] + dt * 0.002)
        self.night_chk = getattr(self, "night_chk", 0.0) + dt
        if self.night_chk > 5.0:
            self.night_chk = 0.0
            night = getattr(ctx, "nightwear_time", None)
            if night is not None and night(npc):
                ctx.change_outfit(npc, "sleep")    # a nap that has turned into the night's sleep (nothing, if already changed)
        if ctx.is_night() and b.energy < 0.98:
            return "run"
        if b.energy >= 0.95 or (not ctx.is_night() and self.t > 20):
            dress = getattr(ctx, "get_dressed", None)
            if dress is not None:
                dress(npc)                         # up for the day: out of their nightwear (not up in the dead of night)
            return "done"
        return "run"

    def stop(self, npc, ctx):
        if npc.sleeping and self.a:
            st = self.a.get("s")
            if st:
                npc.pos = [st[0] + 0.5, st[1] + 0.01, st[2] + 0.5]
        super().stop(npc, ctx)


@register
class Eat(Action):
    name = "eat"
    label = "having a meal"
    group = "eat"
    interruptible = False          # a few seconds per serving; only emergencies cut a meal short

    def stop(self, npc, ctx):
        # cut short: the uneaten serving goes back in the pocket (food never just vanishes)
        if getattr(self, "food", None) is not None and not getattr(self, "eaten", False):
            left = npc.inv.add(self.food)
            if left:
                ctx.drop_item(left, npc.pos)
            self.food = None
        super().stop(npc, ctx)

    def start(self, npc, ctx):
        self.food = None
        drink = bool(self.kw.get("drink"))
        i = ctx.best_food(npc, drink=drink)
        if i is None and not drink:
            i = None
        if drink:
            self.label = "having a drink"
        if i is not None:
            self.food = npc.inv.take_slot(i, 1)
            npc.held = self.food["k"]
            npc.anim = "drink" if drink else "eat"
            self.phase = "do"
            # sit down at a nearby table if there is one
            return True
        return False

    def step(self, npc, ctx, dt):
        self.t += dt
        if self.t >= 5.0:
            d = I.get(self.food["k"])
            self.eaten = True
            if d:
                ev = npc.body.consume(d.get("food"), d.get("potion"))
                npc.mind.feel("contentment", 0.15, None, "a good meal")
                if "sick" in ev:
                    npc.mind.feel("disgust", 0.3, None, "that food was off")
            # a meal is not one bite: keep going (up to three servings) while still hungry or thirsty
            drink = bool(self.kw.get("drink"))
            self.servings = getattr(self, "servings", 1) + 1
            still = npc.body.thirst > 0.25 if drink else npc.body.hunger > 0.3
            if still and self.servings <= 3:
                i = ctx.best_food(npc, drink=drink)
                if i is not None:
                    self.food = npc.inv.take_slot(i, 1)
                    self.eaten = False
                    npc.held = self.food["k"]
                    self.t = 0.0
                    return "run"
            return "done"
        return "run"


@register
class FetchFood(AtAnchor):
    """Take food from the household pantry or storage at home."""
    name = "fetch_food"
    label = "getting food from the pantry"
    group = "eat"
    dur = (2.0, 3.0)

    def perform(self, npc, ctx, dt):
        if self.t >= self.d:
            if self.kw.get("drink"):
                pred = lambda it: bool((I.get(it["k"]) or {}).get("food", {}).get("hydration", 0) > 3
                                       and (I.get(it["k"]) or {}).get("food", {}).get("alcohol", 0) <= 0.15)
            else:
                pred = lambda it: bool((I.get(it["k"]) or {}).get("food")) and "raw" not in (I.get(it["k"]) or {}).get("tags", []) \
                    and (I.get(it["k"]) or {}).get("food", {}).get("nutrition", 0) >= 1
            got = ctx.take_from_storage(npc, self.a, pred, 2)
            return "done" if got else "fail"
        npc.anim = "reach"
        return "run"


@register
class BuyAt(AtAnchor):
    """Go to a vendor (counter/stall/station) and buy something."""
    name = "buy"
    label = "shopping"
    group = "shop"
    dur = (4.0, 7.0)

    def anchor_target(self, npc, ctx):
        a = self.kw.get("anchor")
        if a and a.get("c"):
            a = dict(a)
            a["s"] = a["c"]
        return a

    def perform(self, npc, ctx, dt):
        if self.t >= self.d:
            ok = ctx.npc_buy(npc, self.kw.get("building"), self.kw.get("want"))
            npc.mind.needs["fun"] = min(1.0, npc.mind.needs["fun"] + 0.03)
            return "done" if ok else "fail"
        npc.anim = "talk"
        return "run"


@register
class DrinkAt(AtAnchor):
    """Drink at a well, fountain, tap, the tavern keg (paid for) or kneeling at a river bank."""
    name = "drink"
    label = "getting a drink"
    group = "drink"
    dur = (3.0, 5.0)

    def on_arrive(self, npc, ctx):
        super().on_arrive(npc, ctx)
        if self.a.get("natural"):
            npc.anim = "kneel"
            self.label = "drinking from the water"

    def perform(self, npc, ctx, dt):
        if self.t >= self.d:
            npc.body.thirst = max(0.0, npc.body.thirst - 0.6)
            if self.a.get("k") == "keg":
                price = 1.0
                if npc.wallet >= price:
                    npc.wallet -= price
                    ctx.pay_building(self.a.get("src"), price)
                npc.body.bac = min(0.3, getattr(npc.body, "bac", 0.0) + 0.01)
                npc.mind.needs["fun"] = min(1.0, npc.mind.needs["fun"] + 0.05)
            return "done"
        npc.anim = "kneel" if self.a.get("natural") else "drink"
        return "run"


@register
class TreatWounds(Action):
    """Bleeding: stop, kneel and bind the wound - with a bandage if they carry one, else a strip of cloth."""
    name = "treat_wounds"
    label = "binding a wound"
    group = "safety"
    interruptible = False

    def start(self, npc, ctx):
        self.dur = 6.0
        npc.vel[0] = npc.vel[2] = 0.0
        self.phase = "do"
        return True

    def step(self, npc, ctx, dt):
        self.t += dt
        npc.anim = "kneel"
        npc.pose = "tend_wound"
        npc.vel[0] = npc.vel[2] = 0.0
        if self.t >= self.dur:
            bind_wounds(npc, ctx)
            return "done"
        return "run"


def bind_wounds(npc, ctx):
    """Bind the worst-bleeding wounds: with a bandage if they carry one (two wounds), else a strip of cloth (one)."""
    b = npc.body
    band = None
    for i, it in enumerate(npc.inv.slots):
        if it and it["k"] in ("bandage", "medkit", "cloth_strip"):
            band = i
            break
    if band is not None:
        npc.inv.take_slot(band, 1)
    worst = sorted(b.parts.items(), key=lambda kv: -kv[1]["bleed"])
    for name, part in worst[:2 if band is not None else 1]:
        if part["bleed"] > 0:
            part["dressed"] = True
            part["bleed"] *= 0.5 if band is None else 0.25
    npc.mind.feel("contentment", 0.15, None, "the bleeding has slowed", None, ctx.now())


@register
class WarmUp(AtAnchor):
    """Too cold or caught in the rain: get indoors, by a fire if there is one, until warm and dry."""
    name = "warm_up"
    label = "warming up"
    group = "safety"
    dur = (30.0, 60.0)

    def on_arrive(self, npc, ctx):
        super().on_arrive(npc, ctx)
        k = self.a.get("k")
        npc.near_fire = k in ("hearth", "stove", "brazier", "campfire")
        npc.blanket = k == "bed"                  # wrapped up in the covers
        npc.anim = "sit" if k in ("seat", "bed") else "idle"
        npc.pose = "hug_self"

    def perform(self, npc, ctx, dt):
        b = npc.body
        env = ctx.weather_here(npc)
        cold = getattr(b, "cold_stress", 0.0)
        npc.pose = "hug_self" if cold > 0.5 else ("hands_to_fire" if getattr(npc, "near_fire", False) else None)
        if self.t > 8.0 and cold < 0.3 and b.temp >= 36.6 and getattr(b, "wet", 0) < 0.25 and not env.get("raining"):
            return "done"
        if self.t > self.d * 2:
            return "done"
        return "run"

    def stop(self, npc, ctx):
        npc.near_fire = False
        npc.blanket = False
        super().stop(npc, ctx)


@register
class UseFixture(AtAnchor):
    """Toilet, bath, sink: private hygiene (respecting privacy)."""
    name = "fixture"
    label = "freshening up"
    group = "hygiene"
    dur = (5.0, 9.0)

    def on_arrive(self, npc, ctx):
        super().on_arrive(npc, ctx)
        npc.anim = "sit" if self.a["k"] in ("toilet",) else "wash"

    def perform(self, npc, ctx, dt):
        if self.t >= self.d:
            if self.a["k"] == "toilet":
                npc.body.bladder = 0.0
            else:
                npc.body.hygiene = min(1.0, npc.body.hygiene + 0.6)
                npc.mind.needs["comfort"] = min(1.0, npc.mind.needs["comfort"] + 0.1)
            return "done"
        return "run"


@register
class Work(AtAnchor):
    """Work at the NPC's own profession block (one owner per block)."""
    name = "work"
    label = "working"
    group = "work"
    dur = (25.0, 45.0)
    use_anim = "work"

    def on_arrive(self, npc, ctx):
        super().on_arrive(npc, ctx)
        st = self.a.get("station") or ""
        npc.anim = {"smithing_anvil": "hammer", "carpentry_bench": "saw", "bakery_oven": "knead", "butcher_block": "chop",
                    "loom": "weave", "sewing_table": "sew", "printing_press": "press", "scribe_desk": "write",
                    "library_desk": "write", "school_desk": "lecture", "holy_altar": "preach", "music_stand": "play_music",
                    "tavern_bar": "serve", "medical_station": "examine", "guard_post": "stand_guard",
                    "exchange_terminal": "type", "ceo_desk": "type", "teller_counter": "serve", "espresso_machine": "serve",
                    "noodle_counter": "serve", "konbini_counter": "serve", "arcade_cabinet": "type", "curator_desk": "write",
                    "cartographer_table": "write"}.get(st, "work")
        npc.held = {"smithing_anvil": "iron_hammer", "carpentry_bench": "iron_saw", "butcher_block": "iron_knife",
                    "scribe_desk": "quill", "library_desk": "quill", "music_stand": "lute", "curator_desk": "quill",
                    "cartographer_table": "quill", "espresso_machine": "coffee"}.get(st)
        if ctx.wants_work_outfit(npc):
            ctx.change_outfit(npc, "work")

    def perform(self, npc, ctx, dt):
        npc.mind.needs["purpose"] = min(1.0, npc.mind.needs["purpose"] + dt * 0.004)
        ctx.produce(npc, self.a, dt)
        if self.t >= self.d:
            return "done"
        return "run"


@register
class Vend(AtAnchor):
    """Stand behind a counter or stall and serve customers (the player included)."""
    name = "vend"
    label = "minding the shop"
    group = "work"
    dur = (40.0, 70.0)

    def on_arrive(self, npc, ctx):
        super().on_arrive(npc, ctx)
        npc.anim = "idle"
        npc.pose = "hands_on_counter"
        ctx.set_vendor(npc, self.kw.get("building"), True)

    def perform(self, npc, ctx, dt):
        npc.mind.needs["purpose"] = min(1.0, npc.mind.needs["purpose"] + dt * 0.003)
        ctx.produce(npc, self.a, dt * 0.5)
        if random.random() < dt * 0.05:
            npc.pose = random.choice(["hands_on_counter", "hands_on_counter", "arms_crossed", "hands_on_hips", "arms_behind_back", idle_pose(npc), None])
        return "done" if self.t >= self.d else "run"

    def stop(self, npc, ctx):
        ctx.set_vendor(npc, self.kw.get("building"), False)
        super().stop(npc, ctx)


@register
class Farm(Action):
    """Till, plant and harvest real crop blocks in a field."""
    name = "farm"
    label = "tending the fields"
    group = "work"

    def start(self, npc, ctx):
        self.field = self.kw.get("field")
        if not self.field:
            return False
        self.cells = ctx.field_cells(self.field)
        if not self.cells:
            return False
        self.idx = 0
        self.task = None
        return True

    def step(self, npc, ctx, dt):
        if self.task is None:
            if self.idx >= len(self.cells) or self.t > 120:
                return "done"
            self.task = self.cells[self.idx]
            self.idx += 1
            x, y, z = self.task
            if not self.go(npc, ctx, (x, y, z), near=1.5, max_nodes=1500):
                self.task = None
            return "run"
        r = self.move(npc, ctx, dt)
        if r == "stuck":
            self.task = None
            return "run"
        if r != "arrived":
            return "run"
        self.t += dt
        x, y, z = self.task
        npc.look = ("pos", (x + 0.5, y, z + 0.5))
        npc.anim = "farm"
        npc.held = "iron_hoe"
        ctx.tend_crop(npc, x, y, z)
        self.task = None
        npc.mind.needs["purpose"] = min(1.0, npc.mind.needs["purpose"] + 0.01)
        return "run"


@register
class Gather(Action):
    """Chop a tree or mine a block of ore: real world blocks become items."""
    name = "gather"
    label = "gathering materials"
    group = "work"

    def start(self, npc, ctx):
        self.kind = self.kw.get("kind", "wood")
        self.target = ctx.find_resource(npc, self.kind)
        if not self.target:
            return False
        x, y, z = self.target
        stand = nav.nearest_standable(ctx.world, x, y, z, 2)
        return bool(stand) and self.go(npc, ctx, stand, near=1.2, max_nodes=3000)

    def step(self, npc, ctx, dt):
        if self.phase == "go":
            r = self.move(npc, ctx, dt)
            if r == "stuck":
                return "fail"
            if r == "arrived":
                self.phase = "do"
            return "run"
        self.t += dt
        x, y, z = self.target
        npc.look = ("pos", (x + 0.5, y + 0.5, z + 0.5))
        npc.anim = "chop" if self.kind == "wood" else "mine"
        npc.held = "iron_axe" if self.kind == "wood" else "iron_pickaxe"
        bid = ctx.world.get(x, y, z)
        hard = B.HARDNESS[bid] if bid else 1.0
        if self.t >= 1.2 + hard * 0.8:
            if bid and bid not in (b("bedrock"),):
                drops = ctx.npc_break(npc, x, y, z)
                for it in drops:
                    left = npc.inv.add(it)
                    if left:
                        ctx.drop_item(left, (x + 0.5, y + 0.5, z + 0.5))
            nxt = ctx.find_resource(npc, self.kind, near=(x, y, z), radius=3)
            if nxt and self.kw.get("count", 6) > 1 and npc.inv.slots.count(None) > 2:
                self.kw["count"] = self.kw.get("count", 6) - 1
                self.target = nxt
                self.t = 0.0
                return "run"
            return "done"
        return "run"


@register
class Build(Action):
    """Raise the town's construction project with the crew (ai/buildmind.py): claim a stretch of the work, fetch
    materials from the site's depot, walk to a spot to stand within arm's reach of the next block - with a clear
    line to it, never through a wall - and lay it: a slab before the walls on it, the stairs before the storey above.
    Where nothing reaches, put up scaffolding a section at a time, climbing it as it rises, and work from the top,
    holding on - or step from its top onto the roof courses already laid and work from there.  A block nobody can get
    near after several tries is laid with a long pole, and in the end any way at all (from the site, never from afar),
    so no site ever stalls.  Every block laid leaves a building signal on the swarm field, so willing neighbours who
    sense it come and take the next stretch."""
    name = "build"
    label = "building"
    group = "work"
    CARRY = 16                                   # blocks' worth of material a builder carries from the depot (a hod, a barrow)
    MOVING = ("go", "fetch_go", "scaffold_go", "climb", "aside")

    def start(self, npc, ctx):
        self.proj = self.kw.get("project")
        self.tid = self.kw.get("town")
        if not self.proj or not self.tid:
            return False
        self.carry = 0
        self.slice = None
        self.queue = []
        self.target = None                       # (index, world cell)
        self.phase = "plan"
        self.waits = 0
        self.laid = 0
        self.fails = 0
        self.scaffold = None                     # sections still to put up, bottom first
        self.scaffold_up = []                    # sections up so far (what they climb)
        self.scaffold_top = None
        self.spot = None                         # where they are going to stand for the target
        self.bad_spots = set()                   # spots they found no way to (not tried again)
        self.bad_cols = set()                    # scaffolding columns whose foot they found no way to
        self.spot_fails = {}                     # target index -> spots that came to nothing
        self.away = 0                            # tries that failed before they ever got near the site
        npc.d["bld"] = {"proj": self.proj.get("key"), "kind": self.proj.get("kind"), "why": self.kw.get("joined"), "state": "planning"}
        return True

    def _dbg(self, npc, **kw):
        d = npc.d.setdefault("bld", {})
        d.update(kw)

    def _cling(self, npc, ctx):
        """Up on scaffolding (or a ladder) a builder holds on while they work, instead of sliding down it."""
        c = ctx.world.get(int(math.floor(npc.pos[0])), int(math.floor(npc.pos[1] + 0.05)), int(math.floor(npc.pos[2])))
        npc.clinging = bool(c) and bool(B.CLIMB[c]) and not npc.on_ground
        if npc.clinging:
            npc.vel[0] = npc.vel[1] = npc.vel[2] = 0.0

    def _hard(self, i):
        """How stubborn block i has been: 0 - lay it from arm's reach; 1 - with a long pole; 2 - from wherever we are."""
        from . import buildmind as BM
        n = int((self.proj.get("hard") or {}).get(str(i), 0))
        return 2 if n >= BM.HARD_ANY else (1 if n >= BM.HARD_POLE else 0)

    def _count(self, npc, what):
        """Tallies of how a builder's time goes (shown in the debug view): spots tried and failed, scaffolds, fetches."""
        c = npc.d.setdefault("bld", {}).setdefault("n", {})
        c[what] = c.get(what, 0) + 1

    def _mark_hard(self, i):
        npc = getattr(self, "_npc", None)
        if npc is not None and not self._at_site(npc):
            # they never got near it (a locked door, a pocket in a hillside on the way): that is about the way to the
            # site, not about the block - it is not counted toward a pole, and a builder who can't get there gives up
            self.away += 1
            return
        h = self.proj.setdefault("hard", {})
        h[str(i)] = int(h.get(str(i), 0)) + 1

    def _at_site(self, npc):
        """Has the builder got to the site - near the block they are after?"""
        from . import buildmind as BM
        if not self.target:
            return True
        c = self.target[1]
        return math.hypot(npc.pos[0] - c[0] - 0.5, npc.pos[2] - c[2] - 0.5) <= BM.SITE_R

    def _requeue(self, i):
        self.queue = [q for q in self.queue if q != i] + [i]
        self.target = None

    def _spot_failed(self, i):
        self.spot_fail_n = getattr(self, "spot_fail_n", 0) + 1
        if getattr(self, "_npc", None) is not None:
            self._count(self._npc, "spot_fail")
        if self.spot is not None:
            self.bad_spots.add(tuple(self.spot))
        self.spot_fails[i] = self.spot_fails.get(i, 0) + 1
        if self.spot_fails[i] % 2 == 0:
            self._mark_hard(i)                   # every way tried counts: a block nobody gets to ends with a pole, then any way
        self.spot = None

    def step(self, npc, ctx, dt):
        if self.proj not in ctx.projects(self.tid):
            return "done"
        self._npc = npc
        if self.phase != getattr(self, "_ph", None):
            self._ph, self.move_t, self.best_d = self.phase, 0.0, 1e9
        if self.phase in self.MOVING:
            npc.clinging = False
        else:
            self._cling(npc, ctx)
            # never stand where the building's next blocks go: step aside first (asked by a crewmate, told which block)
            self.way_t = getattr(self, "way_t", 0.0) + dt
            nudged = (npc.d.get("bld") or {}).pop("nudge", None)
            if (self.way_t > 1.0 or nudged) and not npc.clinging:
                self.way_t = 0.0
                if nudged or ctx.build_in_the_way(npc, self.tid, self.proj):
                    spot = ctx.build_step_aside(npc, self.tid, self.proj, blocked=tuple(nudged) if isinstance(nudged, (list, tuple)) else None)
                    if spot and self.go(npc, ctx, spot, near=0.0, max_nodes=600):
                        self.phase = "aside"
                        self._dbg(npc, state="stepping out of the way", spot=list(spot))
                        return "run"
        if self.phase == "plan":
            return self._plan(npc, ctx)
        if self.phase in self.MOVING and self.target is not None and self.phase != "aside" and self._hard(self.target[0]) >= 2 \
                and ctx.build_in_reach(npc, self.target[1], far=2, tid=self.tid, proj=self.proj):
            # the block holding up the building may now be laid any way at all: stop and do it from here (on the site)
            self.mover, self.search = None, None
            npc.vel[0] = npc.vel[2] = 0.0
            self.carry = max(self.carry, 1)
            self.scaffold = None
            self.phase, self.t = "lay", 0.0
            self._dbg(npc, state="laying it any way we can")
            self._count(npc, "anyway")
            return "run"
        if self.phase in self.MOVING:
            r = self.move(npc, ctx, dt)
            self.move_t += dt
            if self.goal is not None:
                d = math.dist((npc.pos[0] - 0.5, npc.pos[1], npc.pos[2] - 0.5), self.goal)
                if d < getattr(self, "best_d", 1e9) - 1.0:
                    self.best_d, self.move_t = d, 0.0           # getting closer: keep going, however long the way
            if r != "arrived" and self.move_t > 25.0:
                r = "stuck"                      # no closer for a long while: there is no way there
            elif r == "moving" and self.search is None and self.mover is not None and self.goal is not None and self.mover.path \
                    and math.dist(npc.pos, self.goal) < 30.0:
                end = math.dist(self.mover.path[-1][:3], self.goal)
                if end > max(1.5, getattr(self, "near", 0.0) + 1.0) and end >= math.dist(self.mover.path[0][:3], self.goal) - 1.0:
                    r = "stuck"                  # the best way found gets no nearer the spot: there is no way there
            if r == "stuck":
                self.mover, self.search = None, None
                npc.vel[0] = npc.vel[2] = 0.0
            if r == "stuck" and self.phase == "aside":
                self.phase = "plan"
                return "run"
            if r == "stuck" and self.phase in ("scaffold_go", "climb") and getattr(self, "scaffold_col", None) is not None:
                self.bad_cols.add(self.scaffold_col)    # no way to that column's foot (or up it): another one, or a pole
                self.scaffold, self.scaffold_col = None, None
                self._count(npc, "scaffold_fail")
                if self.target:
                    self._mark_hard(self.target[0])
                    self._spot_failed(self.target[0])
                self.phase = "plan"
                return "run"
            if r == "stuck" and self.phase == "fetch_go":
                self.carry = self.CARRY          # no way down to the depot: the crew passes materials up by hand
                self.phase = "plan"
                self._dbg(npc, state="materials passed up by hand")
                return "run"
            if r == "stuck":
                if self.phase == "go" and self.spot is not None and self.target:
                    self._spot_failed(self.target[0])          # no way to that spot: another, or scaffolding
                    self.phase = "plan"
                    return "run"
                if self.target:
                    self._mark_hard(self.target[0])
                ctx.build_release(npc, self.tid, self.proj)
                self.queue = []
                self.phase = "plan"
                self.fails += 1
                return "fail" if self.fails > 4 else "run"
            if r == "arrived":
                if self.phase == "fetch_go":
                    self.phase, self.t = "fetch", 0.0
                elif self.phase == "aside":
                    self.phase, self.t = "plan", 0.0
                    # settle in the middle of the cell they stepped to: the Mover stops up to 0.35 short of it, and from
                    # there their body can still be in the way of the block they made room for
                    cxp, czp = math.floor(npc.pos[0]) + 0.5, math.floor(npc.pos[2]) + 0.5
                    if not nav.embedded(ctx.world, [cxp, npc.pos[1], czp]):
                        npc.pos[0], npc.pos[2] = cxp, czp
                elif self.phase in ("scaffold_go", "climb"):
                    self.phase, self.t = "scaffold", 0.0
                else:
                    self.phase, self.t = "lay", 0.0
                    # settle in the middle of the spot (so their body stays clear of the blocks beside it)
                    cxp, czp = math.floor(npc.pos[0]) + 0.5, math.floor(npc.pos[2]) + 0.5
                    if math.hypot(cxp - npc.pos[0], czp - npc.pos[2]) < 0.45 and not nav.embedded(ctx.world, [cxp, npc.pos[1], czp]):
                        npc.pos[0], npc.pos[2] = cxp, czp
                    if self.target and self.spot is not None and not ctx.build_in_reach(npc, self.target[1], far=self._hard(self.target[0]), tid=self.tid, proj=self.proj):
                        self._spot_failed(self.target[0])      # got only part of the way: that spot is out
                        self.phase = "plan"
                npc.vel[0] = npc.vel[2] = 0.0
                self._cling(npc, ctx)
            return "run"
        self.t += dt
        if self.phase == "fetch":
            npc.anim = "work"
            if self.t > 2.0:
                # a full load for the climb when the work is a storey or more above the depot
                dep = ctx.build_depot(self.tid, self.proj)
                up = self.target is not None and dep is not None and self.target[1][1] - dep[1] >= 3
                self.carry = self.CARRY * (2 if up else 1)
                self._dbg(npc, state="carrying materials")
                ctx.build_renew(npc, self.tid, self.proj)        # (getting on with their stretch: it stays theirs)
                self.phase = "plan"
                # they walk back with what the next block is made of in their arms
                bid = ctx.build_block_of(self.tid, self.proj, self.target[0]) if self.target else 0
                npc.held = I.block_item(bid) if bid else None
            return "run"
        if self.phase == "scaffold":
            return self._scaffold(npc, ctx)
        if self.phase == "lay":
            return self._lay(npc, ctx)
        return "run"

    def _scaffold(self, npc, ctx):
        """Put the scaffolding up a section at a time; climb what is up to reach the next; then climb to the top."""
        npc.anim = "build"
        npc.held = "iron_hammer"
        if self.t < 0.6:
            return "run"
        self.t = 0.0
        sc = B.bid("scaffolding")
        while self.scaffold and ctx.world.get(*self.scaffold[0]) == sc:
            self.scaffold_up.append(self.scaffold.pop(0))          # already up (another builder's column): climb on
        if self.scaffold:
            cell = self.scaffold[0]
            if not ctx.build_in_reach(npc, cell, inside_ok=True, tid=self.tid, proj=self.proj):
                # out of reach from here: climb the sections already up, then carry on
                if self.scaffold_up and self.go(npc, ctx, self.scaffold_up[-1], near=0.0, max_nodes=800):
                    self.phase = "climb"
                    self._dbg(npc, state="climbing the scaffolding")
                    return "run"
                if self.target:
                    self._mark_hard(self.target[0])
                self.scaffold = None
                self.phase = "plan"
                return "run"
            self.scaffold.pop(0)
            if ctx.build_scaffold_block(npc, self.tid, self.proj, cell) or ctx.world.get(*cell) == sc:
                self.scaffold_up.append(cell)
            npc.look = ("pos", (cell[0] + 0.5, cell[1] + 0.5, cell[2] + 0.5))
            self._dbg(npc, state="putting up scaffolding (%d to go)" % len(self.scaffold))
            return "run"
        # the column is up: climb to the top of it, beside the work
        self.phase = "go"
        self._dbg(npc, state="climbing to the work", spot=list(self.scaffold_top))
        if not self.go(npc, ctx, self.scaffold_top, near=0.0, max_nodes=1200):
            if self.target:
                self._mark_hard(self.target[0])
            self.phase = "plan"
        return "run"

    def _lay(self, npc, ctx):
        npc.anim = "build"
        npc.held = "iron_hammer"
        if self.t < 0.55:
            return "run"
        self.t = 0.0
        if not self.target:
            self.phase = "plan"
            return "run"
        i, cell = self.target
        if not ctx.build_in_reach(npc, cell, far=self._hard(i), tid=self.tid, proj=self.proj):
            self.phase = "plan"                  # moved off, or the spot was taken: find another
            return "run"
        r = ctx.build_place(npc, self.tid, self.proj, i)
        if self._hard(i) >= 2:
            self._count(npc, "anyway_false" if r is False else ("anyway_none" if r is None else "anyway_ok"))
        if r is False:
            self.waits += 1
            w = (self.proj.get("wait") or {}).get("res")
            who = (npc.d.get("bld") or {}).get("blocked_by")
            self._dbg(npc, state=("waiting for %s" % w) if w else ("waiting for %s to step aside" % (who or "someone")), wait=w)
            if self.waits == 1 and w:
                npc.mind.think(ctx.now(), "We're out of %s. Someone needs to bring more." % w)
                ctx.build_signal(npc, self.tid, "help")
            if self.waits > 8:
                ctx.build_release(npc, self.tid, self.proj)
                return "done"                    # (the crew's patience decides when something else will do)
            return "run"
        self.waits = 0
        if r:
            x, y, z, bid = r
            npc.look = ("pos", (x + 0.5, y + 0.5, z + 0.5))
            if bid:
                self.carry = max(0, self.carry - 1)
            self.laid += 1
            self.away = 0                        # (they are at the site and at work)
            npc.mind.needs["purpose"] = min(1.0, npc.mind.needs["purpose"] + 0.003)
        self.queue = [q for q in self.queue if q != i]
        self.target = None
        nxt = self._next_target(ctx)
        if nxt and ctx.build_in_reach(npc, nxt[1], far=self._hard(nxt[0]), tid=self.tid, proj=self.proj) and \
                (self.carry > 0 or not ctx.build_needs_material(self.proj, nxt[0])):
            self.target = nxt                    # the next block is within reach from here too
        else:
            self.phase = "plan"
        if self.laid > 160 or random.random() < 0.004:
            ctx.build_release(npc, self.tid, self.proj)
            return "done"                        # a break: others carry on, they may come back
        return "run"

    def _next_target(self, ctx):
        settled = 0
        while self.queue:
            i = self.queue[0]
            cell = ctx.build_cell(self.tid, self.proj, i)
            if cell is None or i < self.proj.get("progress", 0) or i in set(self.proj.get("ahead") or ()):
                self.queue.pop(0)                # past the end, or someone else laid it meanwhile
                continue
            if settled < 64 and ctx.build_settle(None, self.tid, self.proj, i):
                self.queue.pop(0)                # already as designed (empty air to clear, say): nothing to do
                settled += 1
                if self.proj not in ctx.projects(self.tid):
                    return None
                continue
            return (i, cell)
        return None

    def _plan(self, npc, ctx):
        if self.away > 4:
            ctx.build_release(npc, self.tid, self.proj)
            return "fail"                        # no way to the site from here: someone else will take the work
        if self.queue and self.slice is not None and getattr(npc, "id", None) not in (self.proj.get("claims") or {}):
            self.queue = []                      # their stretch went to someone else while they were away from it: a new one
        if not self.queue:
            c = ctx.build_claim(npc, self.tid, self.proj)
            if not c:
                return "done"
            self.slice = c
            self.queue = ctx.build_open_indices(self.tid, self.proj, c["a"], c["b"])
            if not self.queue:
                ctx.build_release(npc, self.tid, self.proj)
                return "run"
        nxt = self._next_target(ctx)
        if not nxt:
            return "run"
        i, cell = nxt
        self.target = nxt
        if self.carry <= 0 and ctx.build_needs_material(self.proj, i) and self._hard(i) < 2:
            depot = ctx.build_depot(self.tid, self.proj)
            if depot:
                self._count(npc, "fetch")
                self._dbg(npc, state="fetching materials", depot=list(depot))
                self.phase = "fetch_go"
                if not self.go(npc, ctx, depot, near=1.5, max_nodes=6000):
                    self.carry = self.CARRY          # no way to the depot: work from what is to hand
                    self.phase = "plan"
                return "run"
            self.carry = self.CARRY
        hard = self._hard(i)
        if ctx.build_in_reach(npc, cell, far=hard, tid=self.tid, proj=self.proj):
            self.phase, self.t = "lay", 0.0
            self._dbg(npc, state="laying" if not hard else ("laying with a long pole" if hard == 1 else "laying it any way we can"),
                      spot=[int(math.floor(npc.pos[0])), int(math.floor(npc.pos[1] + 0.05)), int(math.floor(npc.pos[2]))])
            return "run"
        nexts = [ctx.build_cell(self.tid, self.proj, j) for j in self.queue[1:7]]
        spot = ctx.build_spot(npc, self.tid, self.proj, cell, far=hard, avoid=self.bad_spots, also=nexts, no_perch=hard > 0) \
            if self.spot_fails.get(i, 0) < 5 else None
        if spot and hard == 0 and ctx.build_is_perch(self.tid, self.proj, spot):
            # the only spots are up on the walls or the roof: scaffolding gets them there (and serves the next blocks)
            col = ctx.build_scaffold_plan(npc, self.tid, self.proj, cell, avoid_cols=self.bad_cols)
            if col:
                spot = None
        if spot:
            self.spot = tuple(spot)
            self._count(npc, "spot")
            self._dbg(npc, state="moving to work", spot=list(spot))
            self.phase = "go"
            if not self.go(npc, ctx, spot, near=0.0, max_nodes=6000):
                self.phase = "plan"
                self._spot_failed(i)
            return "run"
        self.spot = None
        col = ctx.build_scaffold_plan(npc, self.tid, self.proj, cell, avoid_cols=self.bad_cols)
        if col:
            self._count(npc, "scaffold")
            self.scaffold_col = (col[0][0], col[0][2])
            self.scaffold = list(col)
            self.scaffold_up = []
            self.scaffold_top = col[-1]
            # the column's foot is on the ground outside the building: walk to it (not to the nearest standing place,
            # which can be on the far side of a wall)
            base = col[0] if ctx.build_standable(col[0]) else (ctx.build_spot_near(npc, col[0]) or col[0])
            self._dbg(npc, state="going to put up scaffolding", spot=list(col[-1]))
            self.phase = "scaffold_go"
            if not self.go(npc, ctx, base, near=1.5, max_nodes=3000):
                self.phase = "plan"
                self._mark_hard(i)
                self._requeue(i)
            return "run"
        # out of reach from anywhere we can stand: leave it for later (it gets a pole, in the end any way at all)
        self._count(npc, "nowhere")
        self._mark_hard(i)
        self._requeue(i)
        self.fails += 1
        if self.fails > 12:
            ctx.build_release(npc, self.tid, self.proj)
            return "fail"
        return "run"

    def stop(self, npc, ctx):
        super().stop(npc, ctx)
        npc.held = None
        npc.clinging = False                     # (off a scaffold they climb down; see the NPC manager)
        npc.d.pop("bld", None)
        if getattr(self, "proj", None) and getattr(self, "tid", None):
            ctx.build_release(npc, self.tid, self.proj)    # their stretch is free for the rest of the crew (off to eat, to bed)


@register
class UpgradeStation(AtAnchor):
    """A store owner improves their profession block with refined materials from the town's stock (better tools,
    fuller shelves): iron and dark planks for the second tier, steel, brass and gears for the third."""
    name = "upgrade_station"
    label = "upgrading the workbench"
    group = "work"
    use_anim = "build"
    dur = (14.0, 22.0)

    def perform(self, npc, ctx, dt):
        npc.held = "iron_hammer"
        if self.t < self.d:
            return "run"
        ok = ctx.upgrade_station(npc, self.a)
        npc.held = None
        if not ok:
            return "fail"                        # (the stock fell short meanwhile: not again for a while)
        npc.mind.feel("pride", 0.4, None, "upgraded my %s" % (self.a.get("station") or "station").replace("_", " "), None, ctx.now())
        npc.mind.think(ctx.now(), "That's better. The new %s will serve us well." % (self.a.get("station") or "station").replace("_", " "))
        return "done"


@register
class Socialize(Action):
    """Walk up to someone and have a conversation."""
    name = "socialize"
    label = "chatting"
    group = "social"

    def start(self, npc, ctx):
        self.other = self.kw.get("other")
        kp = getattr(ctx, "known_pos", None)
        p = (kp(npc, self.other, 10.0) if kp else ctx.entity_pos(self.other)) if self.other else None
        if not p:
            return False
        self.lines = 0
        return self.go(npc, ctx, (int(math.floor(p[0])), int(math.floor(p[1] + 0.05)), int(math.floor(p[2]))), near=1.8, max_nodes=2000)

    def step(self, npc, ctx, dt):
        p = ctx.entity_pos(self.other)
        if p is None:
            return "fail"
        if self.phase == "go":
            r = self.move(npc, ctx, dt)
            if r == "stuck":
                return "fail"
            d = math.hypot(p[0] - npc.pos[0], p[2] - npc.pos[2])
            if d < 2.2:
                self.phase = "talk"
                if self.mover:
                    self.mover.release_doors(ctx.world, npc)
                    self.mover = None
                npc.vel[0] = npc.vel[2] = 0.0
                ok = ctx.begin_conversation(npc, self.other)
                if not ok:
                    return "fail"
            elif r == "arrived":
                return "fail"
            return "run"
        npc.look = ("ent", self.other)
        dx, dz = p[0] - npc.pos[0], p[2] - npc.pos[2]
        npc.yaw = math.atan2(-dx, -dz)
        npc.anim = "talk"
        self.t += dt
        if self.t > 3.5:
            self.t = 0.0
            self.lines += 1
            cont = ctx.conversation_turn(npc, self.other)
            if not cont or self.lines > 6:
                ctx.end_conversation(npc, self.other)
                return "done"
        return "run"


@register
class SitAt(AtAnchor):
    """Sit on a seat (tavern stool, pew, bench, sofa) for leisure, worship or to rest."""
    name = "sit"
    label = "sitting down"
    group = "leisure"
    dur = (20.0, 50.0)

    def anchor_target(self, npc, ctx):
        a = self.kw.get("anchor")
        if a and not a.get("s"):
            st = ctx.stand_near(a["p"])
            if st:
                a = dict(a)
                a["s"] = st
        return a

    def on_arrive(self, npc, ctx):
        p = self.a["p"]
        npc.pos = [p[0] + 0.5, p[1] + 0.5, p[2] + 0.5]
        npc.vel = [0.0, 0.0, 0.0]
        npc.yaw = {0: 0.0, 1: -math.pi / 2, 2: math.pi, 3: math.pi / 2}.get(self.a.get("f", 0), 0.0)
        npc.sitting = tuple(p)
        npc.anim = "sit"
        what = self.kw.get("what")
        if what == "pray":
            npc.anim = "pray"
        elif what == "drink" and npc.wallet > 2:
            npc.held = "ale"
            npc.wallet = npc.wallet - 2
            ctx.pay_building(self.kw.get("building"), 2)

    def perform(self, npc, ctx, dt):
        n = npc.mind.needs
        n["comfort"] = min(1.0, n["comfort"] + dt * 0.003)
        what = self.kw.get("what")
        if what == "pray":
            n["spirituality"] = min(1.0, n["spirituality"] + dt * 0.006)
            npc.mind.feel("hope", dt * 0.002, None, "prayer")
        elif what == "drink":
            n["fun"] = min(1.0, n["fun"] + dt * 0.004)
            n["social"] = min(1.0, n["social"] + dt * 0.002)
            if npc.held and random.random() < dt * 0.02:
                npc.body.consume((I.get("ale") or {}).get("food"))
        else:
            n["fun"] = min(1.0, n["fun"] + dt * 0.002)
        return "done" if self.t >= self.d else "run"

    def stop(self, npc, ctx):
        if npc.sitting and self.a and self.a.get("s"):
            st = self.a["s"]
            npc.pos = [st[0] + 0.5, st[1] + 0.01, st[2] + 0.5]
        super().stop(npc, ctx)


@register
class ChangeClothes(AtAnchor):
    """Go to the wardrobe at home and change into a fitting outfit.  (spot=cell instead of an anchor: a home with no
    wardrobe - by the bed, where the clothes came off for the night.)"""
    name = "change"
    label = "changing clothes"
    group = "dress"
    dur = (6.0, 9.0)

    def start(self, npc, ctx):
        if self.kw.get("anchor") or not self.kw.get("spot"):
            return super().start(npc, ctx)
        self.a = None
        self.d = random.uniform(*self.dur)
        return self.go(npc, ctx, tuple(self.kw["spot"]), near=0.8, max_nodes=9000)

    def step(self, npc, ctx, dt):
        if self.a is not None:
            return super().step(npc, ctx, dt)
        if self.phase == "go":
            r = self.move(npc, ctx, dt)
            if r == "stuck":
                return "fail"
            if r == "arrived":
                self.phase = "do"
                npc.vel[0] = npc.vel[2] = 0.0
            return "run"
        self.t += dt
        return self.perform(npc, ctx, dt)

    def perform(self, npc, ctx, dt):
        npc.anim = "dress"
        if self.t >= self.d:
            ctx.change_outfit(npc, self.kw.get("outfit", "casual"))
            npc.mind.feel("contentment", 0.05, None, "dressed properly")
            return "done"
        return "run"


@register
class Disoriented(Action):
    """Just set down out of a capsule: unsteady, a hand to the head, a few wobbling steps and a long look around
    before they gather themselves (and then get on with their life - wherever it is they find themselves)."""
    name = "disoriented"
    label = "dazed"
    group = "safety"
    interruptible = False

    def start(self, npc, ctx):
        self.d = float(self.kw.get("dur", random.uniform(8.0, 14.0)))
        self.leg = 0.0
        self.walking = False
        self.dir = npc.yaw
        npc.anim = "dizzy"
        return True

    def step(self, npc, ctx, dt):
        self.t += dt
        if self.t >= self.d:
            npc.vel[0] = npc.vel[2] = 0.0
            npc.anim = "idle"
            return "done"
        if self.t < self.d * 0.65:
            self.leg -= dt
            if self.leg <= 0:
                self.leg = random.uniform(0.7, 1.6)
                self.walking = random.random() < 0.55
                self.dir = npc.yaw + random.uniform(-1.2, 1.2)
            npc.anim = "dizzy"
            if self.walking:
                fx, fz = -math.sin(self.dir), -math.cos(self.dir)
                nx, nz = int(math.floor(npc.pos[0] + fx * 0.7)), int(math.floor(npc.pos[2] + fz * 0.7))
                if nav.node_ok(ctx.world, nx, int(math.floor(npc.pos[1] + 0.05)), nz):    # never stagger off a ledge
                    npc.yaw = self.dir + math.sin(self.t * 3.0) * 0.25
                    npc.vel[0], npc.vel[2] = fx * 0.9, fz * 0.9
                    return "run"
                self.walking = False
            npc.vel[0] = npc.vel[2] = 0.0
        else:
            npc.vel[0] = npc.vel[2] = 0.0
            npc.anim = "look_around"
            npc.look = ("yaw", npc.yaw + math.sin(self.t * 0.8) * 1.25)     # really looking about: the eyes sweep
        return "run"


@register
class AskClothes(Action):
    """Underdressed: go to someone close (family, a friend, a partner) and ask to borrow something to wear."""
    name = "ask_clothes"
    label = "asking for something to wear"
    group = "safety"

    def start(self, npc, ctx):
        self.other = self.kw.get("other")
        p = ctx.known_pos(npc, self.other, 10.0) if self.other else None
        if not p:
            return False
        self.asked = False
        npc.pose = "cover_body"
        return self.go(npc, ctx, (int(math.floor(p[0])), int(math.floor(p[1] + 0.05)), int(math.floor(p[2]))), near=1.8, run=True, max_nodes=2500)

    def step(self, npc, ctx, dt):
        p = ctx.known_pos(npc, self.other, 10.0)
        if p is None or npc.modesty_exposure() < 0.2:
            return "done" if npc.modesty_exposure() < 0.2 else "fail"
        npc.pose = "cover_body"
        d = math.hypot(p[0] - npc.pos[0], p[2] - npc.pos[2])
        if d > 2.4:
            self.repath = getattr(self, "repath", 0.0) - dt
            if self.mover is None and self.search is None or self.repath <= 0:
                self.repath = 1.5
                if not self.go(npc, ctx, (int(math.floor(p[0])), int(math.floor(p[1] + 0.05)), int(math.floor(p[2]))), near=1.8, run=True, max_nodes=2500):
                    return "fail"
            r = self.move(npc, ctx, dt)
            return "fail" if r == "stuck" else "run"
        npc.vel[0] = npc.vel[2] = 0.0
        npc.look = ("ent", self.other)
        self.t += dt
        if not self.asked:
            self.asked = True
            ctx.say(npc, random.choice(["Please - could you lend me something to wear?", "I've nothing on... have you anything I could borrow?",
                                        "Help me, please - I need something to put on!"]))
            return "run"
        if self.t > 1.6:
            giver = ctx.npc(self.other)
            g = ctx.give_clothes(giver, npc.id) if giver is not None and giver.alive else None
            if giver is not None:
                if g is not None:
                    ctx.say(giver, random.choice(["Here, take this.", "Of course - here.", "Put this on, quickly."]))
                else:
                    ctx.say(giver, random.choice(["Sorry, I've nothing to spare.", "I haven't anything for you, I'm afraid."]))
            if g is not None:
                ctx.cover_up(npc)                  # on with it at once
                return "done"
            npc.mind.feel("sadness", 0.15, self.other, "they had nothing to lend me", None, ctx.now())
            return "fail"
        return "run"


@register
class OfferClothes(Action):
    """Seeing someone with nothing on (a friend, family, or just a kind soul): bring them something to wear."""
    name = "offer_clothes"
    label = "offering something to wear"
    group = "social"

    def start(self, npc, ctx):
        self.target = self.kw.get("target")
        p = ctx.known_pos(npc, self.target, 10.0) if self.target else None
        if not p:
            return False
        self.spoke = False
        return self.go(npc, ctx, (int(math.floor(p[0])), int(math.floor(p[1] + 0.05)), int(math.floor(p[2]))), near=1.8, max_nodes=2500)

    def step(self, npc, ctx, dt):
        p = ctx.known_pos(npc, self.target, 10.0)
        if p is None:
            return "fail"
        d = math.hypot(p[0] - npc.pos[0], p[2] - npc.pos[2])
        if d > 2.4:
            self.repath = getattr(self, "repath", 0.0) - dt
            if self.mover is None and self.search is None or self.repath <= 0:
                self.repath = 1.5
                if not self.go(npc, ctx, (int(math.floor(p[0])), int(math.floor(p[1] + 0.05)), int(math.floor(p[2]))), near=1.8, max_nodes=2500):
                    return "fail"
            r = self.move(npc, ctx, dt)
            return "fail" if r == "stuck" else "run"
        npc.vel[0] = npc.vel[2] = 0.0
        npc.look = ("ent", self.target)
        self.t += dt
        if not self.spoke:
            self.spoke = True
            ctx.say(npc, random.choice(["Here - put this on.", "Take this, you'll catch your death.", "Here, cover yourself with this."]))
            return "run"
        if self.t > 1.2:
            g = ctx.give_clothes(npc, self.target)
            return "done" if g is not None else "fail"
        return "run"


@register
class ReactTo(Action):
    """A moment's reaction to someone half-dressed: a look (or a quick look away), a remark."""
    name = "react"
    label = "reacting"
    group = "social"

    def start(self, npc, ctx):
        self.target = self.kw.get("target")
        self.away = bool(self.kw.get("away"))
        self.d = random.uniform(2.0, 3.5)
        npc.d.setdefault("exposed_react", {})[self.target] = ctx.now()
        line = self.kw.get("line")
        if line:
            ctx.say(npc, line)
        npc.vel[0] = npc.vel[2] = 0.0
        return bool(self.target)

    def step(self, npc, ctx, dt):
        self.t += dt
        npc.vel[0] = npc.vel[2] = 0.0
        p = ctx.known_pos(npc, self.target, 6.0)
        if p is not None:
            dx, dz = p[0] - npc.pos[0], p[2] - npc.pos[2]
            face = math.atan2(-dx, -dz)
            if self.away:                          # turn away and look down
                npc.yaw = face + math.pi * 0.8
                npc.look = None
                npc.anim = "look_down"
            else:
                npc.look = ("ent", self.target)
                npc.anim = "idle"
        return "done" if self.t >= self.d else "run"


@register
class PutOn(Action):
    """Underdressed with clothes in their pockets: put them on, right where they stand (a moment's work, and the
    first thing anyone would do - before hiding or looking for a fire)."""
    name = "put_on"
    label = "getting dressed"
    group = "safety"
    interruptible = False

    def start(self, npc, ctx):
        self.d = 1.4
        npc.vel[0] = npc.vel[2] = 0.0
        npc.anim = "idle"
        npc.pose = "cover_body"
        return True

    def step(self, npc, ctx, dt):
        self.t += dt
        npc.vel[0] = npc.vel[2] = 0.0
        if self.t < self.d:
            return "run"
        npc.pose = None
        ctx.cover_up(npc)
        return "done"


@register
class Hide(Action):
    """Shame or fear: get out of sight.  For shame: home to get dressed if there are clothes there, else a
    private corner nobody can see; found again, they move on to somewhere new - never back to a spot they were
    found in - and with nowhere left to hide they keep running from the eyes on them.  It ends once they are
    dressed, the feeling has passed, or a body need (thirst, hunger, cold, exhaustion) outweighs it."""
    name = "hide"
    label = "hiding away"
    group = "safety"
    interruptible = False
    MAX_MOVES = 6

    def start(self, npc, ctx):
        self.reason = self.kw.get("reason", "shame")
        self.spots = []          # every place hidden in so far: being found there sends them somewhere else
        self.seen_t = 0.0
        self.moves = 0
        self.cover_t = 0.0
        npc.pose = "cover_body" if self.reason == "shame" else "cower"
        if self.reason == "shame" and ctx.cover_up(npc) and npc.modesty_exposure() < 0.2:
            return False         # something to put on right there in their pockets: nothing to hide from
        goal = ctx.safe_spot(npc, dress=self.reason == "shame")
        if goal is None and self.reason == "shame":
            goal = ctx.flee_spot(npc)
        if goal and self.go(npc, ctx, goal, near=0.8, run=True):
            self.spots.append(tuple(goal))
            return True
        return False

    @staticmethod
    def pressing(npc, reason="shame", entering=False):
        """A body need that outweighs hiding now.  The brain doesn't even start hiding a little before the point
        where hiding gives up (entering=True), so the two can never take turns every second."""
        b = npc.body
        m = 0.92 if entering else 1.0
        if reason == "shame":
            return (b.thirst > 0.85 * m or b.hunger > 0.92 * m or b.bladder > 0.97 * m or b.energy < 0.06 / m
                    or b.temp < (35.9 if entering else 35.6) or getattr(b, "cold_stress", 0.0) > (0.8 if entering else 0.9))
        return b.thirst > 0.7 * m or b.hunger > 0.85 * m or b.temp < (36.0 if entering else 35.8)   # fear gives way too

    def _pressing(self, npc):
        return self.pressing(npc, self.reason)

    def _move_on(self, npc, ctx):
        """Found: somewhere new to hide, else away from the eyes on them."""
        goal = ctx.safe_spot(npc, avoid=self.spots, dress=self.reason == "shame")
        if goal is None:
            goal = ctx.flee_spot(npc)
        if goal is None or not self.go(npc, ctx, goal, near=0.8, run=True):
            return False
        self.moves += 1
        self.spots.append(tuple(goal))
        self.phase = "go"
        self.t = 0.0
        self.seen_t = 0.0
        return True

    def step(self, npc, ctx, dt):
        shame = self.reason == "shame"
        if self._pressing(npc):
            return "done"                          # other needs outweigh it now
        if shame and npc.modesty_exposure() < 0.2:
            return "done"                          # dressed: nothing left to hide (the feeling fades by itself)
        if shame:
            self.pocket_t = getattr(self, "pocket_t", 0.0) + dt
            if self.pocket_t > 1.0:                # something to wear turned up (given, found): on with it, even mid-run
                self.pocket_t = 0.0
                if ctx.pocket_clothes(npc) and ctx.cover_up(npc) and npc.modesty_exposure() < 0.2:
                    return "done"
        if self.phase == "go":
            r = self.move(npc, ctx, dt)
            npc.pose = "cover_body" if shame else "cower"
            if r in ("arrived", "stuck"):
                self.phase = "wait"
                self.t = 0.0
                npc.anim = "crouch" if not shame else "idle"
                npc.vel[0] = npc.vel[2] = 0.0
                if shame and ctx.cover_up(npc) and npc.modesty_exposure() < 0.2:
                    return "done"
            return "run"
        self.t += dt
        npc.anim = "crouch" if not shame else "idle"
        npc.pose = "cover_body" if shame else "cower"
        if shame:
            self.cover_t += dt
            if self.cover_t > 3.0:                 # now and then: anything to put on after all?
                self.cover_t = 0.0
                if ctx.cover_up(npc) and npc.modesty_exposure() < 0.2:
                    return "done"
            # being looked at here again (by anyone - a neighbour as much as the player): move on
            if getattr(npc, "watched", 0.0) > 0.45:
                self.seen_t += dt
            else:
                self.seen_t = max(0.0, self.seen_t - dt * 0.5)
            if self.seen_t > 1.0:
                if self.moves < self.MAX_MOVES and self._move_on(npc, ctx):
                    return "run"
                self.seen_t = 0.0
            emo = npc.mind.emotions
            if emo.get("shame", 0) < 0.15 and emo.get("embarrassment", 0) < 0.15 and getattr(npc, "watched", 0.0) < 0.1 and self.t > 15:
                return "done"                      # it has passed (a bold soul doesn't hide for long)
        else:
            if npc.mind.emotions.get("fear", 0) < 0.15:
                return "done"
        return "done" if self.t > 120 else "run"


@register
class Flee(Action):
    name = "flee"
    label = "running away"
    group = "safety"
    interruptible = False

    def start(self, npc, ctx):
        self.threat = self.kw.get("threat")
        kp = getattr(ctx, "known_pos", None)
        tp = ((kp(npc, self.threat, 30.0) if kp else None) or ctx.entity_pos(self.threat)) if self.threat else self.kw.get("pos")
        if tp is None:
            return False
        c = feet_cell(npc)
        dx, dz = npc.pos[0] - tp[0], npc.pos[2] - tp[2]
        d = math.hypot(dx, dz) or 1.0
        home = ctx.home_stand(npc)
        goal = None
        if home and math.hypot(home[0] - tp[0], home[2] - tp[2]) > d + 4:
            goal = home
        if goal is None:
            goal = nav.nearest_standable(ctx.world, int(c[0] + dx / d * 18), c[1], int(c[2] + dz / d * 18), 4)
        ctx.shout(npc, random.choice(["Help!", "Stay away from me!", "Guards!", "Somebody help!"]), "scream")
        ok = bool(goal) and self.go(npc, ctx, goal, near=1.5, run=True, max_nodes=2500)
        if not ok:
            npc.d["flee_fail"] = ctx.now()          # nowhere to run: cornered (see ai/situation.py)
        return ok

    def step(self, npc, ctx, dt):
        r = self.move(npc, ctx, dt)
        npc.anim = "run"
        npc.expression = ("scared", 0.9)
        if r in ("arrived", "stuck"):
            if r == "stuck":
                npc.d["flee_fail"] = ctx.now()
            return "done"
        return "run"


@register
class Shelter(Action):
    """A dangerous animal about - a rad hound in the street, raiders at the edge of town: indoors (home if it is near,
    else work, else the nearest shop, hall or temple), the door shut behind them, and they stay in until it has gone
    (nobody has seen or cried out about it for a while)."""
    name = "shelter"
    label = "taking shelter"
    group = "safety"
    interruptible = False

    def start(self, npc, ctx):
        self.threat = self.kw.get("threat")
        self.calm = 0.0
        self.shut_t = 0.0
        if self.kw.get("stay"):
            self.phase = "wait"                        # in already: stay in, the door shut
            npc.vel[0] = npc.vel[2] = 0.0
            ctx.shut_doors(npc)
            return True
        spot = ctx.shelter_spot(npc, self.threat)
        if spot is None:
            return False
        return self.go(npc, ctx, spot, near=0.6, run=True, max_nodes=4000)

    def step(self, npc, ctx, dt):
        self.t += dt
        if self.phase == "go":
            r = self.move(npc, ctx, dt)
            npc.anim = "run"
            npc.expression = ("scared", 0.7)
            if r == "arrived" or (r == "stuck" and ctx.indoors(npc)):
                self.phase = "wait"
                if self.mover is not None:
                    self.mover.release_doors(ctx.world, npc)
                    self.mover = None
                ctx.shut_doors(npc)                    # and the door shut behind them
                npc.vel[0] = npc.vel[2] = 0.0
                return "run"
            if r == "stuck" or self.t > 60.0:
                return "fail"
            return "run"
        npc.vel[0] = npc.vel[2] = 0.0
        npc.anim = "idle"
        if npc.body.bleeding() > 0.2:
            # bitten on the way: in here, out of reach, they kneel and bind it
            self.bind_t = getattr(self, "bind_t", 0.0) + dt
            npc.anim, npc.pose = "kneel", "tend_wound"
            if self.bind_t >= 6.0:
                self.bind_t = 0.0
                bind_wounds(npc, ctx)
                npc.pose = None
        self.shut_t += dt
        if self.shut_t > 3.0:
            self.shut_t = 0.0
            ctx.shut_doors(npc)                        # someone came in after them and left it open
        if ctx.beast_near(npc, 40.0) is None:
            self.calm += dt
            if self.calm > 10.0:
                return "done"                          # it has gone (nobody has seen it or cried out for a while)
        else:
            self.calm = 0.0
        return "done" if self.t > 300.0 else "run"


@register
class Fight(Action):
    name = "fight"
    label = "fighting"
    group = "combat"
    interruptible = False

    def start(self, npc, ctx):
        self.target = self.kw.get("target")
        self.cool = 0.0
        self.repath = 0.0
        ctx.draw_weapon(npc)
        ctx.shout(npc, random.choice(["You'll regret this!", "That's it!", "Come here!", "Enough!"]), "shout")
        return bool(self.target)

    def step(self, npc, ctx, dt):
        tp = ctx.known_pos(npc, self.target, 12.0) if hasattr(ctx, "known_pos") else ctx.entity_pos(self.target)
        if tp is None or not ctx.entity_alive(self.target):
            return "done"                          # out of sight long enough: lost them
        d = math.hypot(tp[0] - npc.pos[0], tp[2] - npc.pos[2])
        reach = ctx.weapon_reach(npc)
        npc.look = ("ent", self.target)
        self.cool -= dt
        if d > reach * 0.9:
            self.repath -= dt
            if (self.mover is None and self.search is None) or self.repath <= 0:
                self.repath = 1.0
                cell = (int(math.floor(tp[0])), int(math.floor(tp[1] + 0.05)), int(math.floor(tp[2])))
                if not self.go(npc, ctx, cell, near=min(reach * 0.8, 1.5), run=True, max_nodes=1500):
                    return "fail"
            self.move(npc, ctx, dt)
            npc.anim = "run"
        else:
            self.mover = None
            npc.vel[0] = npc.vel[2] = 0.0
            dx, dz = tp[0] - npc.pos[0], tp[2] - npc.pos[2]
            npc.yaw = math.atan2(-dx, -dz)
            npc.anim = "fight_stance"
            if self.cool <= 0:
                self.cool = ctx.attack(npc, self.target)
        # morale: break off when hurt or terrified
        if npc.body.health() < 0.35 or npc.mind.emotions.get("fear", 0) > npc.stats.get("courage", 0.5) + 0.3:
            return "fail"
        if self.t > 60:
            return "done"
        self.t += dt
        return "run"


@register
class Investigate(Action):
    name = "investigate"
    label = "checking a noise"
    group = "safety"

    def start(self, npc, ctx):
        p = self.kw.get("pos")
        if not p:
            return False
        npc.crouch = ctx.is_night()
        goal = nav.nearest_standable(ctx.world, int(p[0]), int(p[1]), int(p[2]), 3)
        return bool(goal) and self.go(npc, ctx, goal, near=3.0, max_nodes=2000)

    def step(self, npc, ctx, dt):
        r = self.move(npc, ctx, dt)
        npc.anim = "sneak" if npc.crouch else "walk"
        if r == "arrived":
            self.t += dt
            npc.anim = "look_around"
            if random.random() < dt * 0.6:
                npc.look = ("yaw", npc.yaw + random.uniform(-1.5, 1.5))
            return "done" if self.t > 4 else "run"
        return "fail" if r == "stuck" else "run"


@register
class Dance(Action):
    """Dance at a festival in the square or to the music in a tavern: go to the spot, then dance a while
    (the body cycles through steps, sways, twirls and claps); fun, company and joy rise."""
    name = "dance"
    label = "dancing"
    group = "leisure"

    def start(self, npc, ctx):
        self.dur = self.kw.get("dur", random.uniform(20, 45))
        spot = self.kw.get("spot")
        self.phase = "dance"
        if spot:
            goal = nav.nearest_standable(ctx.world, int(spot[0]) + random.randint(-3, 3), int(spot[1]), int(spot[2]) + random.randint(-3, 3), 4)
            if goal and math.dist((goal[0] + 0.5, goal[1], goal[2] + 0.5), npc.pos) > 2.0:
                if not self.go(npc, ctx, goal, near=1.5, max_nodes=4000):
                    return False
                self.phase = "go"
        return True

    def step(self, npc, ctx, dt):
        if self.phase == "go":
            r = self.move(npc, ctx, dt)
            if r == "stuck":
                return "fail"
            if r == "arrived":
                self.phase = "dance"
                if self.mover:
                    self.mover.release_doors(ctx.world, npc)
                    self.mover = None
            return "run"
        npc.anim = "dance"
        npc.pose = None
        npc.vel[0] = npc.vel[2] = 0.0
        self.t += dt
        m = npc.mind.needs
        m["fun"] = min(1.0, m["fun"] + dt * 0.012)
        m["social"] = min(1.0, m["social"] + dt * 0.004)
        if random.random() < dt * 0.08:
            npc.mind.feel("joy", 0.15, None, "dancing")
        return "done" if self.t >= self.dur else "run"


@register
class PickUp(Action):
    """Walk to an item lying in the world and grab it (sticks from broken trees, rocks, dropped things)."""
    name = "pickup"
    label = "picking something up"
    group = "curiosity"

    def start(self, npc, ctx):
        self.eid = self.kw.get("item")
        p = ctx.item_pos(self.eid)
        if not p:
            return False
        return self.go(npc, ctx, (int(math.floor(p[0])), int(math.floor(p[1] + 0.05)), int(math.floor(p[2]))), near=1.2, max_nodes=1500)

    def step(self, npc, ctx, dt):
        r = self.move(npc, ctx, dt)
        if r == "stuck":
            return "fail"
        if r == "arrived" or (ctx.item_pos(self.eid) and math.dist(ctx.item_pos(self.eid), npc.pos) < 1.6):
            self.t += dt
            p = ctx.item_pos(self.eid)
            npc.anim = "pickup" if p and p[1] < npc.pos[1] + 0.8 else "reach"     # squat for things on the ground
            if p:
                npc.look = ("pos", p)
            if self.t > 1.0:
                ok = ctx.npc_pickup(npc, self.eid)
                return "done" if ok else "fail"
        return "run"


@register
class StoreItems(AtAnchor):
    """Put belongings away in the home chest (NPCs know where things go)."""
    name = "store"
    label = "tidying up"
    group = "chores"
    dur = (2.0, 4.0)

    def perform(self, npc, ctx, dt):
        npc.anim = "reach"
        if self.t >= self.d:
            ctx.put_in_storage(npc, self.a)
            return "done"
        return "run"


@register
class Follow(Action):
    """Party member or someone who wants to talk: keep near a target."""
    name = "follow"
    label = "following"
    group = "social"

    def start(self, npc, ctx):
        self.target = self.kw.get("target")
        self.dist = self.kw.get("dist", 2.6)
        self.repath = 0.0
        return bool(self.target)

    def step(self, npc, ctx, dt):
        tp = ctx.entity_pos(self.target)
        if tp is None:
            return "fail"
        d = math.hypot(tp[0] - npc.pos[0], tp[2] - npc.pos[2])
        npc.look = ("ent", self.target)
        if d > self.dist + 0.8 or abs(tp[1] - npc.pos[1]) > 2.5:
            self.repath -= dt
            if (self.mover is None and self.search is None) or self.repath <= 0:
                self.repath = 1.5
                cell = (int(math.floor(tp[0])), int(math.floor(tp[1] + 0.05)), int(math.floor(tp[2])))
                if not self.go(npc, ctx, cell, near=self.dist, run=d > 9, max_nodes=3000):
                    self.mover = None
            r = self.move(npc, ctx, dt)
            # walk or run only while actually going somewhere (never on the spot)
            npc.anim = ("run" if d > 9 else "walk") if self.mover is not None else "idle"
            # keep track of progress: someone who can't get closer catches up out of sight
            best = getattr(self, "best_d", None)
            if best is None or d < best - 0.5:
                self.best_d, self.no_progress = d, 0.0
            else:
                self.no_progress = getattr(self, "no_progress", 0.0) + dt
            if (r == "stuck" and d > 24) or (self.no_progress > 8.0 and d > 14) or d > 48:
                ctx.teleport_near(npc, tp)
                self.best_d, self.no_progress = None, 0.0
                self.mover = self.search = None
        else:
            if self.mover:
                self.mover.release_doors(ctx.world, npc)
            self.mover = None
            self.search = None
            self.best_d, self.no_progress = None, 0.0
            npc.vel[0] = npc.vel[2] = 0.0
            npc.anim = "idle"
        self.t += dt
        return "done" if self.kw.get("until") and self.t > self.kw["until"] else "run"


@register
class GetDown(Action):
    """Stuck somewhere high: wait while the risk of jumping outweighs hunger/boredom, then jump or climb down."""
    name = "get_down"
    label = "trying to get down"
    group = "safety"

    def start(self, npc, ctx):
        self.drop = self.kw.get("drop", 4.0)
        return True

    def step(self, npc, ctx, dt):
        self.t += dt
        npc.anim = "look_down"
        # risk: expected injury from the fall, weighed against needs that keep growing
        risk = max(0.0, self.drop - 3.0) * 0.12 * (1.4 - npc.stats.get("courage", 0.5))
        urge = npc.body.hunger * 0.8 + npc.body.thirst * 0.9 + (1 - npc.mind.needs["fun"]) * 0.3 + self.t / 600.0
        npc.debug["get_down"] = {"risk": round(risk, 3), "urge": round(urge, 3)}
        if self.t % 6 < dt:
            ctx.say(npc, random.choice(["How do I get down from here?", "That's a long way down...", "Hello? Anyone?"]))
        if urge > risk:
            # jump toward the lowest nearby standable cell
            c = feet_cell(npc)
            best = None
            for dx in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    for dy in range(1, 20):
                        ok = nav.node_ok(ctx.world, c[0] + dx * 2, c[1] - dy, c[2] + dz * 2)
                        if ok:
                            if best is None or dy < best[0]:
                                best = (dy, dx, dz)
                            break
            if best:
                npc.vel = [best[1] * 2.5, 4.5, best[2] * 2.5]
                npc.anim = "jump"
                return "done"
        return "run" if self.t < 900 else "done"


@register
class Travel(Action):
    """Leave town toward a destination (the NPC continues the journey in the background)."""
    name = "travel"
    label = "setting off on a journey"
    group = "travel"

    def start(self, npc, ctx):
        dest = self.kw.get("dest")
        if not dest:
            return False
        c = feet_cell(npc)
        d = math.hypot(dest[0] - c[0], dest[2] - c[2]) or 1.0
        goal = nav.nearest_standable(ctx.world, int(c[0] + (dest[0] - c[0]) / d * 35), c[1], int(c[2] + (dest[2] - c[2]) / d * 35), 5)
        return bool(goal) and self.go(npc, ctx, goal, near=2.0, max_nodes=4000)

    def step(self, npc, ctx, dt):
        r = self.move(npc, ctx, dt)
        if r in ("arrived", "stuck"):
            ctx.begin_journey(npc, self.kw.get("dest_town"))
            return "done"
        return "run"


# ---------------------------------------------------------------------------
# Held against their will, or shut in: getting out.  (How they come to believe it - the enclosure, the cues, the
# belief, how frantic they are - is ai/situation.py; which of these they pick, and when, is Brain._captive.)
def _face(npc, c):
    npc.yaw = math.atan2(-(c[0] + 0.5 - npc.pos[0]), -(c[2] + 0.5 - npc.pos[2]))


@register
class Escape(Action):
    """'search': shut in - go round the space: try every locked door (rattling it, pounding on it, shouting through
    it), look out of the windows, feel along the far walls; and the moment a way opens (a door unlocked, a wall
    broken), take it.  'away': out in the open - or just out - get well away: home if it's near and their captor
    isn't there, else anywhere far from whoever brought them."""
    name = "escape"
    label = "looking for a way out"
    group = "safety"

    def start(self, npc, ctx):
        st = ctx.situation(npc)
        self.mode = self.kw.get("mode") or ("search" if st.get("encl") is not None else "away")
        self.run = st.get("frantic", 0.0) > 0.45
        self.dur = random.uniform(24.0, 42.0)
        self.cur = None
        self.said = False
        if self.mode == "search":
            if st.get("encl") is None:
                return self._away(npc, ctx)
            self.spots = ctx.escape_spots(npc)
            return self._next(npc, ctx)
        return self._away(npc, ctx)

    def _away(self, npc, ctx):
        goal = ctx.escape_goal(npc)
        if not goal:
            return False
        self.mode = "away"
        self.label = "getting away"
        self.run = True
        self.phase = "go"
        self.cur = None
        self.mover = self.search = None
        return self.go(npc, ctx, goal, near=2.0, run=True, max_nodes=6000)

    def _next(self, npc, ctx):
        while self.spots:
            cell, kind, extra = self.spots.pop(0)
            if self.go(npc, ctx, cell, near=0.9, run=self.run, max_nodes=1800):
                self.cur = (cell, kind, extra)
                self.phase = "go"
                self.ct = 0.0
                self.said = False
                return True
        if self.cur is not None and self.mode == "search":
            ctx.captive_try(npc, "search")          # all the way round, and no way out
            ctx.say(npc, random.choice(["There's no way out...", "Nothing. Nothing!", "It's no use..."]))
        return False

    def step(self, npc, ctx, dt):
        self.t += dt
        st = ctx.situation(npc)
        if self.mode == "search" and st.get("encl") is None:
            # a way has opened: out, now
            if not self._away(npc, ctx):
                return "done"
            ctx.say(npc, random.choice(["It's open!", "Now - go, go!", "Out - quick!", "A way out!"]))
            return "run"
        if self.phase == "go":
            r = self.move(npc, ctx, dt)
            npc.anim = ("run" if self.run else "walk") if self.mover is not None else "idle"
            if r == "arrived":
                if self.mode == "away":
                    return "done"
                self.phase = "check"
                self.ct = 0.0
                npc.vel[0] = npc.vel[2] = 0.0
            elif r == "stuck":
                if self.mode == "away":
                    if (npc.d.get("collar") or {}).get("hook"):
                        ctx.captive_try(npc, "chain")             # the chain holds
                        ctx.say(npc, random.choice(["It won't reach...", "Let me GO!", "Come on, come on...", "It's no use..."]))
                    return "fail"
                return "run" if self._next(npc, ctx) else "done"
            return "run" if self.t < 240.0 else "done"
        # looking a spot over
        self.ct += dt
        npc.vel[0] = npc.vel[2] = 0.0
        cell, kind, extra = self.cur
        fr = st.get("frantic", 0.0)
        if kind == "door":
            _face(npc, extra)
            npc.look = ("pos", (extra[0] + 0.5, extra[1] + 1.4, extra[2] + 0.5))
            npc.anim = "hammer"
            if int(self.ct / 0.8) != int((self.ct - dt) / 0.8):
                ctx.pound(npc, extra[0], extra[1], extra[2], 1.0 + fr * 0.6)
            if not self.said and self.ct > 0.4:
                self.said = True
                ctx.shout(npc, random.choice(["Open the door!", "Let me out! Please!", "Hey! HEY! Open up!", "Somebody open this door!"]),
                          "help")
            if self.ct > 3.0 + fr * 2.0:
                ctx.captive_try(npc, "door")
                return "run" if self._next(npc, ctx) else "done"
        elif kind == "window":
            _face(npc, extra)
            npc.look = ("pos", (extra[0] + 0.5 + (extra[0] - cell[0]) * 6, extra[1] + 1.4, extra[2] + 0.5 + (extra[2] - cell[2]) * 6))
            npc.anim = "idle"
            npc.pose = "hands_on_counter"
            if not self.said and self.ct > 1.0:
                self.said = True
                ctx.say(npc, random.choice(["I can see outside...", "Is anyone out there?", "So close..."]))
            if self.ct > 3.0:
                npc.pose = None
                return "run" if self._next(npc, ctx) else "done"
        else:
            npc.anim = "look_around"
            if self.ct > 1.6 + random.random():
                return "run" if self._next(npc, ctx) else "done"
        return "run" if self.t < self.dur + 30.0 else "done"


@register
class BreakOut(Action):
    """Break through: kick a locked door in, smash a window, pound and claw through a thin wall of wood or earth -
    from the inside to get out, or from the outside to get somebody else out.  Several people at the same spot work
    on it together.  Every blow is heard; it tires them; glass cuts bare hands; and a wall that won't give, given
    long enough, takes their hope with it."""
    name = "break_out"
    label = "trying to break out"
    group = "safety"

    def start(self, npc, ctx):
        br = self.kw.get("breach")
        if not br:
            return False
        self.kind = br.get("kind", "wall")
        blocks = [tuple(c) for c in br["blocks"]]
        self.blocks = blocks[:1] if self.kind == "door" else sorted(blocks, key=lambda c: -c[1])   # a door goes as a whole
        self.stand = tuple(self.kw.get("stand") or br["from"])
        self.rescue = self.kw.get("rescue")
        self.label = "breaking someone out" if self.rescue else {"door": "kicking at the door", "window": "smashing the window"}.get(
            self.kind, "breaking through the wall")
        st = ctx.situation(npc)
        self.run = st.get("frantic", 0.0) > 0.4 or bool(self.rescue)
        self.blow = 0.0
        self.worked = 0.0
        self.said = False
        if self.rescue:
            ctx.shout(npc, random.choice(["Hold on! I'm coming!", "Stand back - I'll get you out!", "I hear you! Hang on!"]), "shout")
        return self.go(npc, ctx, self.stand, near=0.75, run=self.run, max_nodes=2500)

    def _target(self, ctx):
        for c in self.blocks:
            if ctx.world.get(*c):
                return c
        return None

    def step(self, npc, ctx, dt):
        self.t += dt
        if self.phase == "go":
            r = self.move(npc, ctx, dt)
            npc.anim = ("run" if self.run else "walk") if self.mover is not None else "idle"
            if r == "arrived":
                self.phase = "break"
            elif r == "stuck":
                return "fail"
            return "run" if self.t < 120.0 else "fail"
        c = self._target(ctx)
        if c is None:
            ctx.shout(npc, random.choice(["Come on - out!", "It's open! Go!", "I'm through!"]) if not self.rescue
                      else random.choice(["You're free - go!", "Out you come!"]), "shout")
            return "done"
        need = ctx.break_time(npc, ctx.world.get(*c))
        if need is None:
            ctx.captive_try(npc, "wall")
            return "fail"
        npc.vel[0] = npc.vel[2] = 0.0
        _face(npc, c)
        npc.look = ("pos", (c[0] + 0.5, c[1] + 0.5, c[2] + 0.5))
        npc.anim = "hammer"
        self.blow -= dt
        if self.blow <= 0:
            self.blow = random.uniform(0.55, 0.9)
            ctx.pound(npc, c[0], c[1], c[2], 1.2)
            if not self.said or random.random() < 0.08:
                self.said = True
                ctx.say(npc, random.choice(["Come on...!", "Break, damn you!", "Nngh!", "Almost...", "Give, give!"]))
        done = ctx.block_damage(c, dt)
        npc.body.energy = max(0.0, npc.body.energy - dt * 0.0015)
        self.worked += dt
        if done >= need:
            ctx.npc_break(npc, *c)
            return "run"
        if self.worked > max(90.0, need * 2.5) or npc.body.energy < 0.05:
            ctx.captive_try(npc, "wall")
            ctx.say(npc, random.choice(["It won't give...", "I can't... it's no use.", "My hands..."]))
            return "fail"
        return "run"


@register
class CallForHelp(Action):
    """Shut in or held: shout for help - through the door or out of a window if there is one near, else up out of
    the pit, or wherever they are - over and over, and listen.  It carries a long way: guards come running, and the
    kind and the brave may come and break them out."""
    name = "call_help"
    label = "calling for help"
    group = "safety"

    def start(self, npc, ctx):
        st = ctx.situation(npc)
        reg = st.get("encl")
        self.spot = None
        if reg is not None:
            opts = [(inside, door, "door") for door, inside in reg.locked] + \
                   [(b_["from"], b_["pos"], "window") for b_ in reg.breaches if b_["kind"] == "window"]
            opts = [o for o in opts if math.dist(o[0], npc.pos) < 9.0]
            if opts:
                self.spot = min(opts, key=lambda o: math.dist(o[0], npc.pos))
        self.sky = bool(reg is not None and reg.sky > 0.5)
        self.d = random.uniform(9.0, 15.0)
        self.calls = 0
        self.next_call = 0.3
        if self.spot and math.dist(self.spot[0], npc.pos) > 1.2:
            if not self.go(npc, ctx, self.spot[0], near=0.9, max_nodes=1200):
                self.spot = None
        return True

    def _line(self, npc, ctx):
        st = ctx.situation(npc)
        fr = st.get("frantic", 0.0)
        if npc.age < 13:
            return random.choice(["Mum! Dad! Help!", "Help! I want to go home!", "Somebody help me!"])
        if fr > 0.65:
            return random.choice(["HELP! PLEASE!", "Please, anyone! HELP ME!", "Get me out of here! HELP!"])
        if npc.tags.get("calm", 0) + npc.tags.get("proud", 0) > 0.6:
            return random.choice(["Hello! I need help in here!", "Is someone there? I'm shut in!", "Can anyone hear me?"])
        return random.choice(["Help! Somebody help me!", "Is anyone out there?!", "Help! I'm trapped in here!", "Can anyone hear me?!",
                              "Let me out!"])

    def step(self, npc, ctx, dt):
        self.t += dt
        if self.mover is not None or self.search is not None:
            r = self.move(npc, ctx, dt)
            if r == "moving":
                npc.anim = "walk" if self.mover is not None else "idle"
                return "run"
            self.mover = self.search = None
        npc.vel[0] = npc.vel[2] = 0.0
        if self.spot:
            _face(npc, self.spot[1])
            npc.look = ("pos", (self.spot[1][0] + 0.5, self.spot[1][1] + 1.4, self.spot[1][2] + 0.5))
            npc.anim = "hammer" if self.spot[2] == "door" else "idle"
            npc.pose = None if self.spot[2] == "door" else "wave"
        else:
            npc.anim = "idle"
            npc.pose = "wave"
            if self.sky:
                npc.look = ("pos", (npc.pos[0], npc.pos[1] + 8.0, npc.pos[2]))     # shouting up out of the pit
        self.next_call -= dt
        if self.next_call <= 0:
            self.next_call = random.uniform(2.4, 4.0)
            ctx.shout(npc, self._line(npc, ctx), "help")
            self.calls += 1
            if self.spot and self.spot[2] == "door":
                ctx.pound(npc, self.spot[1][0], self.spot[1][1], self.spot[1][2], 1.0)
        if self.t > self.d:
            if self.calls >= 2 and getattr(npc, "near_people", 0) < 0.3:
                ctx.captive_try(npc, "call", 0.5)        # nobody came
            return "done"
        return "run"


PLEAD = {
    "beg": ["Please... please let me go.", "I won't tell anyone, I swear!", "Why are you doing this to me?", "I just want to go home. Please.",
            "Please - I'll do anything."],
    "demand": ["Let me out of here! Now!", "You'll pay for this!", "Open this door, you coward!", "When I get out of here, you'll regret it!",
               "Who do you think you are?!"],
    "bargain": ["I can pay you. Name your price!", "Let me go and I'll forget all of this.", "What do you want from me? Just tell me!",
                "We can make a deal - whatever you want."],
    "reason": ["This isn't right. You know it isn't.", "Whatever you want, we can talk about it.", "People will come looking for me.",
               "Let's be sensible about this. Let me go."],
    "kid": ["I want my mum!", "Please let me go home!", "I'll be good, I promise! Please!"],
}


def plead_style(npc):
    """How someone pleads with whoever holds them, by who they are: they beg, demand, bargain or reason."""
    if npc.age < 13:
        return "kid"
    t = npc.tags
    courage = npc.stats.get("courage", 0.5)
    sc = {"beg": 0.3 + t.get("shy", 0) * 0.5 + t.get("anxious", 0) * 0.5 + t.get("kind", 0) * 0.3 + (1.0 - courage) * 0.6,
          "demand": t.get("proud", 0) * 0.8 + t.get("aggressive", 0) * 0.8 + t.get("rebellious", 0) * 0.6 + courage * 0.4,
          "bargain": t.get("greedy", 0) * 0.8 + t.get("cunning", 0) * 0.8 + t.get("ambitious", 0) * 0.4 + t.get("clever", 0) * 0.3,
          "reason": t.get("intellectual", 0) * 0.8 + t.get("calm", 0) * 0.6 + t.get("disciplined", 0) * 0.3}
    return max(sc, key=sc.get)


@register
class Plead(Action):
    """Face whoever holds them and plead - begging, demanding, bargaining or reasoning, as they are."""
    name = "plead"
    label = "pleading"
    group = "safety"

    def start(self, npc, ctx):
        self.who = self.kw.get("captor")
        p = ctx.known_pos(npc, self.who, 8.0) if self.who else None
        if p is None or math.dist(p, npc.pos) > 13.0:
            return False
        self.style = plead_style(npc)
        self.d = random.uniform(10.0, 16.0)
        self.next_line = 0.2
        self.label = {"beg": "begging to be let go", "demand": "demanding to be let go", "bargain": "trying to bargain",
                      "reason": "trying to reason with them", "kid": "pleading"}[self.style]
        npc.vel[0] = npc.vel[2] = 0.0
        return True

    def step(self, npc, ctx, dt):
        self.t += dt
        p = ctx.known_pos(npc, self.who, 8.0)
        if p is None or math.dist(p, npc.pos) > 15.0:
            return "done"
        npc.vel[0] = npc.vel[2] = 0.0
        npc.look = ("ent", self.who)
        npc.yaw = math.atan2(-(p[0] - npc.pos[0]), -(p[2] - npc.pos[2]))
        st = self.style
        npc.anim = "pray" if st in ("beg", "kid") else "idle"
        npc.pose = {"demand": "hands_on_hips", "bargain": "hands_clasped", "reason": "head_tilt"}.get(st)
        self.next_line -= dt
        if self.next_line <= 0:
            self.next_line = random.uniform(3.8, 5.5)
            lines = list(PLEAD[st])
            if st == "beg" and any(r.get("kin") for r in npc.mind.rel.values()):
                lines.append("I have a family... please.")
            ctx.say(npc, random.choice(lines))
        return "done" if self.t > self.d else "run"


@register
class Cower(Action):
    """Danger close and nowhere to run - or their captor coming near: back into the farthest corner, make themselves
    small, arms up over the head, and beg it to stay away.  With no one there, it is huddling in a corner, hugging
    themselves, waiting."""
    name = "cower"
    label = "cowering"
    group = "safety"

    def start(self, npc, ctx):
        self.threat = self.kw.get("threat")
        tp = ctx.known_pos(npc, self.threat, 10.0) if self.threat else None
        st = ctx.situation(npc)
        frm = tp or (st["encl"].centre() if st.get("encl") is not None else None)
        spot = ctx.corner_away(npc, frm) if frm else None
        self.d = random.uniform(14.0, 24.0)
        self.label = "cowering" if self.threat else "huddled in a corner"
        if spot and math.dist(spot, npc.pos) > 1.2:
            self.go(npc, ctx, spot, near=0.6, run=bool(self.threat), max_nodes=900)
        if self.threat and random.random() < 0.7:
            ctx.say(npc, random.choice(["Stay away from me!", "Don't come near me!", "No - please, no!"]))
        return True

    def step(self, npc, ctx, dt):
        self.t += dt
        if self.mover is not None or self.search is not None:
            r = self.move(npc, ctx, dt)
            if r == "moving" and self.t < 8.0:
                npc.anim = ("run" if self.threat else "walk") if self.mover is not None else "idle"
                return "run"
            self.mover = self.search = None
        npc.vel[0] = npc.vel[2] = 0.0
        npc.anim = "idle"
        if self.threat:
            npc.pose = "cower"
            tp = ctx.known_pos(npc, self.threat, 10.0)
            if tp is not None:
                npc.look = ("ent", self.threat)
                npc.yaw = math.atan2(-(tp[0] - npc.pos[0]), -(tp[2] - npc.pos[2]))
            if (tp is None or math.dist(tp, npc.pos) > 12.0) and self.t > 5.0:
                return "done"
            if random.random() < dt * 0.12:
                ctx.say(npc, random.choice(["Please don't hurt me...", "No, no, no...", "Stay back!", "Leave me alone..."]))
        else:
            npc.pose = "hug_self"
        return "done" if self.t > self.d else "run"


@register
class Leashed(Action):
    """Collared, on a chain someone is holding.  How they take it depends on who they are and how they feel, and it
    changes as it goes on: some come along quietly (afraid, or biding their time), some plead, some dig their heels
    in and have to be dragged, some struggle and tug at the collar in a panic, and the fierce go for whoever holds
    the chain.  Past its length the chain pulls them along it - leaning back and stumbling if they fight it."""
    name = "leashed"
    label = "on a chain"
    group = "safety"
    interruptible = False

    MODES = {"comply": ("coming along on the chain", 0.12), "plead": ("pleading on the chain", 0.3),
             "resist": ("digging their heels in", 0.85), "panic": ("struggling against the chain", 0.6),
             "fight": ("fighting the chain", 0.9)}

    def start(self, npc, ctx):
        self.holder = self.kw.get("holder")
        if not self.holder:
            return False
        self.mode = None
        self.re = 0.0
        self.next_line = random.uniform(5.0, 8.0)
        self.cool = 2.5
        self.jerk = 0.0
        self.route = None              # pulled round a corner: the way the chain drags them
        self.stuck = 0.0
        npc.sitting = None
        npc.sleeping = False
        self._mood(npc, ctx, first=bool(self.kw.get("first")))
        return True

    def _mood(self, npc, ctx, first=False):
        m = ctx.leash_mood(npc)
        if m != self.mode:
            changed = self.mode is not None
            self.mode = m
            self.label, npc.leash_res = self.MODES[m]
            if first or changed:
                ctx.say(npc, ctx.leash_line(npc, m, first))
        self.re = random.uniform(5.0, 9.0)

    @staticmethod
    def _straight(npc, hp, world):
        """Does the chain run straight from the collar to the hand holding it - or at most bend over an edge (the lip
        of a terrace or a drop between them: clear when run level at the higher end's height)?  If not, it is caught
        round something beside them: a door jamb, a corner, a fence, a tree."""
        a = (npc.pos[0], npc.pos[1] + 1.4, npc.pos[2])
        b = (hp[0], hp[1] + 1.1, hp[2])
        if nav.segment_clear(world, a, b):
            return True
        top = max(a[1], b[1])
        return nav.segment_clear(world, (a[0], top, a[2]), (b[0], top, b[2]))

    def _reroute(self, npc, ctx, hp, L):
        """The way the chain runs round what it is caught on (or back through a doorway): a path to whoever holds it -
        though not some long way round the chain could never reach along."""
        self.route_cd = 1.5
        hc = (int(math.floor(hp[0])), int(math.floor(hp[1] + 0.05)), int(math.floor(hp[2])))
        path = nav.find_path(ctx.world, feet_cell(npc), hc, max_nodes=500, near=1.5)
        if path and len(path) > 1:
            pts = [(npc.pos[0], npc.pos[2])] + [(c[0] + 0.5, c[2] + 0.5) for c in path[1:]] + [(hp[0], hp[2])]
            run = sum(math.hypot(b_[0] - a_[0], b_[1] - a_[1]) for a_, b_ in zip(pts, pts[1:]))
            if run <= L * 4.0:
                self.route = [tuple(c[:3]) for c in path[1:]]
                return True
        return False

    def _chain_dir(self, npc, ctx, hp):
        """Which way a yank pulls them when the chain is caught round something: toward the first bend of its way."""
        hc = (int(math.floor(hp[0])), int(math.floor(hp[1] + 0.05)), int(math.floor(hp[2])))
        path = nav.find_path(ctx.world, feet_cell(npc), hc, max_nodes=300, near=1.0)
        for c in (path or [])[1:]:
            vx, vz = c[0] + 0.5 - npc.pos[0], c[2] + 0.5 - npc.pos[2]
            vd = math.hypot(vx, vz)
            if vd > 0.45:
                return [vx / vd, vz / vd]
        return None

    def step(self, npc, ctx, dt):
        self.t += dt
        if ctx.leash_holder(npc) != self.holder:
            return "done"
        hp = ctx.entity_pos(self.holder)
        if hp is None:
            return "done"
        self.re -= dt
        if self.re <= 0:
            self._mood(npc, ctx)
        dx, dz = hp[0] - npc.pos[0], hp[2] - npc.pos[2]
        d = math.hypot(dx, dz)
        L = ctx.COLLAR_LEN
        world = ctx.world
        # the chain runs straight between them unless something stands in the way - a door jamb, a corner, a fence, a
        # tree: then it runs round it, and once it tightens it pulls them the way it runs (a path), not into the wall
        # (pulled straight at the holder they slid along the inside of a wall, away from the doorway the chain ran
        # through, and only came back to it once wedged in a corner)
        self.route_cd = getattr(self, "route_cd", 0.0) - dt
        if self.route is None and self.route_cd <= 0 and d > L - 0.3 and not self._straight(npc, hp, world):
            self._reroute(npc, ctx, hp, L)
        tx, tz = hp[0], hp[2]
        if self.route:
            wp = self.route[0]
            if math.hypot(wp[0] + 0.5 - npc.pos[0], wp[2] + 0.5 - npc.pos[2]) < 0.55:
                self.route.pop(0)
            if not self.route or d < L - 0.6:
                self.route = None
            else:
                tx, tz = self.route[0][0] + 0.5, self.route[0][2] + 0.5
        mx, mz = tx - npc.pos[0], tz - npc.pos[2]
        md = math.hypot(mx, mz)
        ux, uz = (mx / md, mz / md) if md > 1e-3 else (0.0, 0.0)
        mode = self.mode
        npc.look = ("ent", self.holder)
        want = 0.0                     # their own pace toward (+) or away from (-) whoever holds the chain
        if mode in ("comply", "plead"):
            keep = 2.2 if mode == "comply" else 2.9
            if d > keep + 0.5:
                want = min(npc.walk_speed() * (1.7 if d > L - 0.4 else 1.0), (d - keep) * 2.2)
        elif mode == "resist":
            if d < L - 0.7:
                want = -0.7            # back off to the end of the chain, and stand there
        elif mode == "panic":
            self.jerk -= dt
            if self.jerk <= 0:
                self.jerk = random.uniform(0.5, 1.3)
                self.side = random.uniform(-1.0, 1.0)
            if d < L - 0.3:
                want = -1.4
        elif mode == "fight":
            self.cool -= dt
            if d > 1.5:
                want = npc.walk_speed() * 1.9
            elif self.cool <= 0:
                self.cool = ctx.attack(npc, self.holder) + random.uniform(1.2, 2.6)
        # the chain: past its length it drags them along it, whatever they're doing (less hard on those who come)
        over = d - L
        drag = min(6.5, over * 6.0) * (1.0 - getattr(npc, "leash_res", 0.3) * 0.35) if over > 0 else 0.0
        sx = sz = 0.0
        if mode == "panic" and drag < 0.5:
            sx, sz = -uz * self.side * 1.1, ux * self.side * 1.1          # jerking sideways against it
        # a yank on the chain: jerked toward whoever holds it for a moment, off balance - the way the chain runs (round
        # the corner it is caught on, if it is)
        tug = getattr(npc, "tug", None)
        tk = 0.0
        if tug is not None:
            age = ctx.now() - tug["t"]
            if age < 0.45 and d > 1.3:
                if not tug.get("aimed"):
                    tug["aimed"] = True
                    if not self._straight(npc, hp, world):
                        tug["dir"] = self._chain_dir(npc, ctx, hp) or tug["dir"]
                tk = tug["pull"] * 3.6 * (1.0 - age / 0.45)      # a step or two, off balance
                sx += tug["dir"][0] * tk
                sz += tug["dir"][1] * tk
            else:
                npc.tug = None
        npc.vel[0] = ux * (want + drag) + sx
        npc.vel[2] = uz * (want + drag) + sz
        np_, nv, og, hit = nav.move_entity(world, npc.pos, npc.vel, dt)
        if hit and og and (drag > 0.5 or want > 0.5 or tk > 0.5) and nav.ledge_ahead(world, np_, npc.vel[0], npc.vel[2]):
            # up and over a step - a ledge of up to a block, the same hop a walker makes - when pulled into it (a weaker
            # hop fell short of a full block: on uneven ground the chain could not get them up a single terrace)
            nv[1] = nav.HOP_V
        moved = math.hypot(np_[0] - npc.pos[0], np_[2] - npc.pos[2])
        npc.pos, npc.vel, npc.on_ground = np_, nv, og
        if (drag > 0.3 or want > 0.3) and moved < (drag + max(0.0, want)) * dt * 0.3:
            self.stuck += dt
        else:
            self.stuck = max(0.0, self.stuck - dt)
        if self.stuck > 0.4 and self.route_cd <= 0 and (self.route is None or self.stuck > 1.2):
            # caught on something (or the way they were being pulled no longer leads anywhere): find the way again
            self.stuck = 0.0
            self._reroute(npc, ctx, hp, L)
        if d > 0.3:
            npc.yaw = math.atan2(-dx, -dz)      # always facing whoever holds the chain
        sp = math.hypot(npc.vel[0], npc.vel[2])
        if tk > 0.5:
            npc.anim, npc.pose = "dizzy", "dragged"       # stumbling forward from the yank
        elif drag > 0.4 and mode in ("resist", "panic", "fight"):
            npc.anim, npc.pose = "walk", "dragged"        # leaning back against the pull, hands on the chain
        elif mode == "panic":
            npc.anim, npc.pose = ("walk" if sp > 0.4 else "idle"), "collar_tug"
        elif mode == "plead" and sp < 0.3:
            npc.anim, npc.pose = "pray", None
        elif mode == "resist" and sp < 0.3:
            npc.anim, npc.pose = "idle", "arms_crossed"
        elif mode == "fight" and d < 2.2:
            npc.anim, npc.pose = "fight_stance", None
        else:
            npc.anim = ("run" if sp > 3.2 else "walk") if sp > 0.3 else "idle"
            npc.pose = None if sp > 0.3 else ("collar_tug" if mode == "comply" and int(self.t / 7) % 3 == 1 else None)
        # being led about in public: humiliating
        watched = getattr(npc, "watched", 0.0)
        if watched > 0.2:
            npc.mind.approach("embarrassment", 0.25 + watched * 0.5, 0.05, None, "being led about on a chain where people can see",
                              None, ctx.now())
        self.next_line -= dt
        if self.next_line <= 0:
            self.next_line = random.uniform(6.0, 11.0) * (0.6 if mode in ("panic", "plead") else 1.0)
            ctx.say(npc, ctx.leash_line(npc, mode, False))
        return "run"


# ---------------------------------------------------------------------------
# held in an NPC Display Stand's field (sim/display.py, ai/display_mind.py)
@register
class Displayed(Action):
    """Held in a Display Stand's field (sim/display.py): the body is the field's - this is what the person does inside
    it, mode by mode (ai/display_mind.py).  It never moves the body, and it ends only when they are let go."""
    name = "displayed"
    label = "held in the field"
    group = "safety"
    interruptible = False
    display_ok = True

    def start(self, npc, ctx):
        if not npc.d.get("display"):
            return False
        npc.vel = [0.0, 0.0, 0.0]
        npc.sitting = None
        npc.sleeping = False
        npc.pose = "display"
        npc.anim = "idle"
        self.first = bool(self.kw.get("first"))
        return True

    def step(self, npc, ctx, dt):
        if not npc.d.get("display"):
            return "done"
        self.t += dt
        if hasattr(ctx, "display_step"):
            ctx.display_step(npc, self, dt)          # -> display_mind.step
        return "run"


def _cell_of(p):
    return (int(math.floor(p[0])), int(math.floor(p[1] + 0.05)), int(math.floor(p[2])))


@register
class FreeFromField(Action):
    """Someone is held in a Display Stand's field and the captor isn't standing over it: go to the plate and pry at it
    - sparks, a bang every second, the person inside crying out in hope - until the field fails (it recovers after a
    minute).  The stronger and braver get it done sooner; the captor coming close makes all but a guard give up."""
    name = "free_field"
    label = "freeing someone from the light"
    group = "safety"

    def start(self, npc, ctx):
        self.cell = self.kw.get("stand")
        self.cid = self.kw.get("rescue")
        spot = self.kw.get("spot")
        if not self.cell or not self.cid or not spot:
            return False
        self.cell = [int(v) for v in self.cell]
        o = ctx.npc(self.cid) if hasattr(ctx, "npc") else None
        if o is None or not o.d.get("display") or list(o.d["display"].get("at") or []) != self.cell:
            return False
        self.label = "freeing %s from the light" % ctx.name_of(self.cid)
        self.work = 0.0
        self.tick = 0.0
        self.need = 6.0 + 6.0 * (1.0 - npc.stats.get("strength", 0.5))
        self.guard = npc.profession in ("guard", "soldier")
        self.run = True
        from . import display_lines as DL
        ctx.shout(npc, DL.pick(ctx, "free_start", npc), "shout")
        return self.go(npc, ctx, tuple(int(v) for v in spot), near=0.8, run=True, max_nodes=2500)

    def step(self, npc, ctx, dt):
        self.t += dt
        o = ctx.npc(self.cid)
        if o is None or not o.alive or not o.d.get("display") or list(o.d["display"].get("at") or []) != self.cell:
            return "done"                              # let go some other way (or the stand is gone)
        if self.phase == "go":
            r = self.move(npc, ctx, dt)
            npc.anim = "run" if self.mover is not None else "idle"
            if r == "arrived":
                self.phase = "pry"
            elif r == "stuck":
                return "fail"
            return "run" if self.t < 90.0 else "fail"
        c = self.cell
        if math.hypot(npc.pos[0] - (c[0] + 0.5), npc.pos[2] - (c[2] + 0.5)) > 2.6:
            self.phase = "go"                          # pushed off, or never quite there: back to it
            if not self.go(npc, ctx, tuple(self.kw["spot"]), near=0.8, run=True, max_nodes=1500):
                return "fail"
            return "run"
        npc.vel[0] = npc.vel[2] = 0.0
        _face(npc, c)
        npc.look = ("pos", (c[0] + 0.5, c[1] + 0.2, c[2] + 0.5))
        npc.look_t = ctx.now()
        npc.anim = "hammer"
        self.work += dt * (0.55 + npc.stats.get("strength", 0.5) * 0.9) * (1.0 + npc.stats.get("courage", 0.5) * 0.3)
        self.tick -= dt
        if self.tick <= 0.0:
            self.tick = 1.0
            ctx.field_tamper(npc, c)                   # sparks, a bang - and hope for the one inside
            p = ctx.s.player
            if not self.guard and p.body.alive and math.dist(p.pos, npc.pos) < 4.0 and random.random() < 0.3:
                from . import display_lines as DL
                ctx.say(npc, DL.pick(ctx, "free_giveup", npc))
                npc.d["free_gaveup"] = round(ctx.now(), 1)   # (and won't try again for a while)
                return "done"                          # the captor is right here: they lose their nerve
            if random.random() < 0.12:
                from . import display_lines as DL
                ctx.say(npc, DL.pick(ctx, "free_work", npc))
        if self.work >= self.need:
            ctx.field_free(npc, c)
            return "done"
        return "run" if self.t < 120.0 else "fail"


@register
class Intercede(Action):
    """Someone close to a person held in a field - family, a friend, or just a kind soul - goes up to the one who put
    them there and pleads for them to be let go."""
    name = "intercede"
    label = "pleading for someone"
    group = "social"

    def start(self, npc, ctx):
        self.held = self.kw.get("held")
        o = ctx.npc(self.held) if self.held and hasattr(ctx, "npc") else None
        p = ctx.s.player
        if o is None or not o.d.get("display") or not p.body.alive or math.dist(p.pos, npc.pos) > 20.0:
            return False
        npc.d.setdefault("interceded", {})[self.held] = round(ctx.now(), 1)
        if len(npc.d["interceded"]) > 8:
            for k in sorted(npc.d["interceded"], key=npc.d["interceded"].get)[:3]:
                npc.d["interceded"].pop(k, None)
        self.name_ = ctx.name_of(self.held)
        self.label = "pleading for %s" % self.name_
        self.d = random.uniform(14.0, 22.0)
        self.next_line = 0.4
        self.repath = 0.0
        self.pled = False
        t = npc.tags
        self.pray = npc.mind.emotions.get("fear", 0.0) > 0.35 or t.get("kind", 0) > 0.5
        return self.go(npc, ctx, _cell_of(p.pos), near=2.5, max_nodes=2500)

    def step(self, npc, ctx, dt):
        self.t += dt
        o = ctx.npc(self.held)
        p = ctx.s.player
        if o is None or not o.alive or not o.d.get("display") or not p.body.alive:
            return "done"                              # let go: there is nothing left to plead for
        d = math.hypot(p.pos[0] - npc.pos[0], p.pos[2] - npc.pos[2])
        if d > 20.0:
            return "done"
        if d > 4.0:                                    # (they stop about three paces off, and plead from there)
            self.repath -= dt
            if (self.mover is None and self.search is None) or self.repath <= 0.0:
                self.repath = 1.5
                if not self.go(npc, ctx, _cell_of(p.pos), near=2.5, max_nodes=1500):
                    return "fail"
            r = self.move(npc, ctx, dt)
            npc.anim = "walk" if self.mover is not None else "idle"
            return "fail" if r == "stuck" else ("run" if self.t < self.d + 20.0 else "done")
        self.mover = self.search = None
        npc.vel[0] = npc.vel[2] = 0.0
        npc.look = ("ent", p.id)
        npc.yaw = math.atan2(-(p.pos[0] - npc.pos[0]), -(p.pos[2] - npc.pos[2]))
        npc.anim = "pray" if self.pray else "talk"
        self.next_line -= dt
        if self.next_line <= 0.0:
            self.next_line = random.uniform(4.5, 6.5)
            from . import display_lines as DL
            ctx.say(npc, DL.pick(ctx, "intercede", npc, name=self.name_))
            if not self.pled and math.dist(o.pos, npc.pos) < 16.0:
                self.pled = True                       # where the one held can hear it
                from . import display_mind as DM
                DM.interceded(ctx, o, npc, ctx.now())
        return "done" if self.t > self.d else "run"


@register
class Examine(Action):
    """The curious come across a strange glowing plate - a Display Stand, empty or not - and go and look it over."""
    name = "examine"
    label = "looking at a strange device"
    group = "curiosity"

    def start(self, npc, ctx):
        pos = self.kw.get("pos")
        if not pos:
            return False
        self.cell = [int(v) for v in pos[:3]]
        npc.d.pop("device_nudge", None)                # looked into: no more nudges for this one
        spot = ctx.field_spot(npc, self.cell) if hasattr(ctx, "field_spot") else None
        if not spot:
            return False
        self.d = random.uniform(4.0, 8.0)
        self.said = False
        return self.go(npc, ctx, tuple(spot), near=1.2, max_nodes=2000)

    def step(self, npc, ctx, dt):
        c = self.cell
        if ctx.world.get(c[0], c[1], c[2]) not in (None, B.DISPLAY_STAND):
            return "done"                              # gone
        if self.phase == "go":
            r = self.move(npc, ctx, dt)
            npc.anim = "walk" if self.mover is not None else "idle"
            near = math.hypot(npc.pos[0] - (c[0] + 0.5), npc.pos[2] - (c[2] + 0.5)) < 2.5
            if r == "arrived" or near:
                self.phase = "look"
                self.mover = self.search = None
            elif r == "stuck":
                return "fail"
            return "run"
        self.t += dt
        npc.vel[0] = npc.vel[2] = 0.0
        _face(npc, c)
        npc.look = ("pos", (c[0] + 0.5, c[1] + 0.25, c[2] + 0.5))
        npc.look_t = ctx.now()
        npc.anim = "examine"
        if not self.said:
            self.said = True
            from . import display_lines as DL
            ctx.say(npc, DL.pick(ctx, "device_curious", npc))
            npc.mind.feel("curiosity", 0.2 + npc.tags.get("curious", 0) * 0.2, None, "a strange glowing plate", None, ctx.now())
        return "done" if self.t > self.d else "run"
