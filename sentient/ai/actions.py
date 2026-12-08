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
from ..items import clothing as C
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
        tp = ctx.entity_pos(tid)
        if tp is None or not ctx.entity_alive(tid) or self.t > 150:
            npc.mind.intents.drop(self.it)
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
        if C.outfit_formality(npc.outfit) > 0.6 or "jacket" in npc.outfit:
            ctx.change_outfit(npc, "sleep")

    def perform(self, npc, ctx, dt):
        b = npc.body
        b.energy = min(1.0, b.energy + dt * 0.0035 * ctx.time_scale)
        npc.mind.needs["comfort"] = min(1.0, npc.mind.needs["comfort"] + dt * 0.002)
        if ctx.is_night() and b.energy < 0.98:
            return "run"
        if b.energy >= 0.95 or (not ctx.is_night() and self.t > 20):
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
            return "done"
        return "run"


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
                    "exchange_terminal": "type", "ceo_desk": "type", "teller_counter": "serve"}.get(st, "work")
        npc.held = {"smithing_anvil": "iron_hammer", "carpentry_bench": "iron_saw", "butcher_block": "iron_knife",
                    "scribe_desk": "quill", "library_desk": "quill", "music_stand": "lute"}.get(st)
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
    """Lay blocks of the town's construction project (swarm builders cooperate on the same site)."""
    name = "build"
    label = "building"
    group = "work"

    def start(self, npc, ctx):
        self.proj = self.kw.get("project")
        self.tid = self.kw.get("town")
        if not self.proj or "plot" not in self.proj:
            return False
        p = self.proj["plot"]
        cx, cz = (p["x0"] + p["x1"]) // 2, (p["z0"] + p["z1"]) // 2
        site = nav.nearest_standable(ctx.world, p["x0"] - 1, int(npc.pos[1]), cz, 4) or nav.nearest_standable(ctx.world, cx, int(npc.pos[1]), p["z0"] - 2, 5)
        if not site:
            return False
        return self.go(npc, ctx, site, near=2.0, max_nodes=4000)

    def step(self, npc, ctx, dt):
        if self.phase == "go":
            r = self.move(npc, ctx, dt)
            if r == "stuck":
                return "fail"
            if r == "arrived":
                self.phase = "do"
                npc.anim = "build"
                npc.held = "iron_hammer"
            return "run"
        self.t += dt
        if self.t >= 0.7:
            self.t = 0.0
            placed = ctx.build_step(npc, self.tid, self.proj, 2)
            if placed:
                x, y, z, bid = placed[-1]
                npc.look = ("pos", (x + 0.5, y + 0.5, z + 0.5))
            npc.mind.needs["purpose"] = min(1.0, npc.mind.needs["purpose"] + 0.004)
            if self.proj.get("progress", 0) >= self.proj.get("total", 1e9) or self.proj not in ctx.projects(self.tid):
                return "done"
            if random.random() < 0.01:
                return "done"
        return "run"


@register
class Socialize(Action):
    """Walk up to someone and have a conversation."""
    name = "socialize"
    label = "chatting"
    group = "social"

    def start(self, npc, ctx):
        self.other = self.kw.get("other")
        if not self.other or not ctx.entity_pos(self.other):
            return False
        p = ctx.entity_pos(self.other)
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
    """Go to the wardrobe at home and change into a fitting outfit."""
    name = "change"
    label = "changing clothes"
    group = "dress"
    dur = (6.0, 9.0)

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
        return "run"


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
        tp = ctx.entity_pos(self.threat) if self.threat else self.kw.get("pos")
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
        return bool(goal) and self.go(npc, ctx, goal, near=1.5, run=True, max_nodes=2500)

    def step(self, npc, ctx, dt):
        r = self.move(npc, ctx, dt)
        npc.anim = "run"
        npc.expression = ("scared", 0.9)
        if r in ("arrived", "stuck"):
            return "done"
        return "run"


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
        tp = ctx.entity_pos(self.target)
        if tp is None or not ctx.entity_alive(self.target):
            return "done"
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
