"""The builders on small synthetic worlds - fast, offline, no game world: the real Build action, the NPC manager's build
hooks, the town registry's construction code, PathSearch and the Mover (only the session around them is a stand-in).

  * nobody freezes in the way of a block: a builder whose body is in the space of a block that may be laid "any way at
    all" walks on, steps aside to a cell whose middle is clear of it (never "aside" to where they stand) and settles
    there - and the block goes in;
  * climbing down a ladder or scaffolding along a path is no fall, however high (a real fall off a ledge still is);
  * nobody is stranded: from a roof the path search steps onto a column of scaffolding (or a ladder) part-way up it and
    climbs down; a finished site's scaffolding waits for whoever is up on the building or a column to climb down, sets
    them down beside it after a while, and never comes down from under the player; nobody is shut in an attic by its
    last roof block;
  * a site finished in chunks nobody had loaded is cleared when they are loaded; an improvement laid there goes in then;
  * every missing material waits on its own (two short at once are both replaced after the crew's patience);
  * a shop raised by its crew has its sign's words (and "Since <year>" when it is finished);
  * a substitute that runs out has its own substitute, and every lookup agrees on what goes where;
  * a block already as designed is ticked off without being charged for or replaced;
  * claims are released when a builder stops, renewed as they work, and only a crew at work escalates a stalled front;
  * an owner is offered only an upgrade the stock can pay for, and a failed upgrade is a failure;
  * a project saved before the storey order keeps its phase order (and the chunk generator stamps that prefix);
  * the dead hold nobody up (and are not walled in); the depot crate never goes into anybody;
  * the plan's wells are water only in generation-2 towns.

    python tests/test_npc_building_offline.py
"""
import math
import os
import shutil
import sys
import tempfile
import threading
import time
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from sentient.ai import actions as A
from sentient.ai import buildmind as BM
from sentient.ai import nav
from sentient.build import blueprint as BPm
from sentient.build.city_engine import plot_blueprint
from sentient.sim import npcs as NP
from sentient.sim.towns import TownRegistry
from sentient.world import blocks as B

FAILS = []
DT = 0.05
ST, SB, GL, SC = B.bid("stone"), B.bid("stone_bricks"), B.bid("glass"), B.bid("scaffolding")
PL, CO = B.PLANKS["oak"], B.bid("cobblestone")


def check(ok, what):
    print(("ok   " if ok else "FAIL ") + what)
    if not ok:
        FAILS.append(what)


# ====================================================================================================== the stand-ins
class DictWorld:
    """Blocks in a dict over solid ground (y <= 0)."""

    def __init__(self, ground=ST, top=0):
        self.b, self.m, self.t = {}, {}, {}
        self.ground, self.top = ground, top
        self.town_overrides = {}

    def get(self, x, y, z):
        v = self.b.get((x, y, z))
        if v is not None:
            return v
        return self.ground if y <= self.top else 0

    def get_meta(self, x, y, z):
        return self.m.get((x, y, z), 0)

    def set(self, x, y, z, bid, meta=0, cause=None, tile=None):
        self.b[(x, y, z)] = bid
        self.m[(x, y, z)] = meta
        if tile is not None:
            self.t[(x, y, z)] = tile
        return True

    def get_tile(self, x, y, z):
        return self.t.get((x, y, z))

    def set_tile(self, x, y, z, data):
        self.t[(x, y, z)] = data
        return True

    def update_tile(self, x, y, z, data):
        """(as World.update_tile: a tile the browsers show, such as a sign's words - here only stored and counted)"""
        self.t[(x, y, z)] = data
        self.updates = getattr(self, "updates", 0) + 1
        return True


class Mgr(NP.NPCManager):
    """The real NPC manager's methods, with only the state they read."""

    def __init__(self, s):
        self.s = s
        self.active = {}
        self.brains = {}
        self.swarm = types.SimpleNamespace(deposit=lambda *a, **k: None)
        self.path_left = NP.PATH_BUDGET
        self.words = []
        self.by_town, self.index = {}, {}             # (nobody of the town in the background unless a test puts them there)

    def hear_noise(self, *a, **k):
        pass

    def path_cost(self, n):
        return None

    def word_sign(self, *a):
        self.words.append(a)

    def on_building_complete(self, tid, lot):
        pass


class Mind:
    def __init__(self):
        self.needs = {"purpose": 0.5}

    def think(self, *a):
        pass

    def feel(self, *a):
        pass


class Npc:
    def __init__(self, nid, pos, alive=True):
        self.id, self.name = nid, nid.capitalize() + " Mason"
        self.pos, self.vel = list(pos), [0.0, 0.0, 0.0]
        self.on_ground, self.d, self.held, self.anim, self.look = True, {}, None, "idle", None
        self.mind, self.clinging, self.crouch, self.yaw = Mind(), False, False, 0.0
        self.alive, self.state = alive, "active" if alive else "dead"
        self.sitting, self.sleeping, self.fall_start = False, False, None

    def walk_speed(self):
        return 1.9


def make_site(world=None, stock=900.0):
    """A town registry (the real class) in a stand-in session with a stand-in world, and the real NPC manager hooks."""
    s = types.SimpleNamespace()
    s.world = world if world is not None else DictWorld()
    s.clock = types.SimpleNamespace(t=1000.0, scale=1.0, year=1650)
    s.player = types.SimpleNamespace(pos=[500.0, 1.0, 500.0], id="player", name="Player")
    s.town_by_id = {"t1": {"id": "t1", "name": "Testham", "culture": "hearth", "x": 0, "z": 0, "r": 40, "destroyed": False}}
    s.seed = 1
    s.notify = lambda *a, **k: None
    reg = TownRegistry.__new__(TownRegistry)
    reg.s = s
    reg.state = {"t1": {"stock": {k: stock for k in ("wood", "stone", "ore", "cloth", "goods", "luxury", "food", "fuel")},
                        "projects": [], "overrides": {}, "history": [], "built": 0, "happiness": 0.6, "treasury": 5000.0}}
    reg.build_log, reg.by_key, reg.buildings, reg.aest, reg.planner = [], {}, {"t1": []}, None, None
    s.townreg = reg
    s.npcs = Mgr(s)
    return s, reg, s.npcs


def addition(reg, cells, key="t1:add1", **kw):
    """A project laid at world cells, in the order given (as an improvement is): [(x, y, z, bid, meta)]."""
    proj = {"key": key, "kind": "addition", "addition": "t1:0", "blocks": [list(c) for c in cells], "progress": 0, "started": 1.0,
            "subst": {}, "wait": None, "ahead": [], "claims": {}}
    proj.update(kw)
    reg.state["t1"]["projects"].append(proj)
    return proj


GY = 60                                              # the ground under the house sites (their base: y GY, floor at GY + 1)


def house(reg, culture="hearth", kind="house", store=None, name=None, floors=1, x0=10, z0=10, w=9, d=9, key="t1:7"):
    """A generation-2 blueprint project on a plot (storey order), its base on the ground (y GY) of a DictWorld(top=GY)."""
    spec = {"kind": kind, "culture": culture, "tier": 2, "tech": 0.5, "w": w, "d": d, "seed": 3, "variant": 3, "residents": 2,
            "stations": None, "name": name, "gen": 2, "floors": floors}
    if store:
        spec["store_id"] = store
    plot = {"x0": x0, "z0": z0, "x1": x0 + w - 1, "z1": z0 + d - 1, "rot": 0, "spec": spec}
    proj = {"key": key, "kind": kind, "spec": spec, "plot": plot, "y": GY, "progress": 0, "started": 1.0, "store": store,
            "subst": {}, "wait": None, "ahead": [], "claims": {}, "order": "storey"}
    reg.state["t1"]["projects"].append(proj)
    return proj


def physics(mgr, n, act):
    """The NPC update's rule after the action steps: gravity when standing still (npcs.py), and the fall tracker."""
    if act is None or act.mover is None:
        if n.clinging:
            n.vel = [0.0, 0.0, 0.0]
        else:
            n.vel[0] *= 0.5
            n.vel[2] *= 0.5
            p, v, og, _ = nav.move_entity(mgr.s.world, n.pos, n.vel, DT)
            n.pos, n.vel, n.on_ground = p, v, og


def body_in(pos, c):
    return NP.NPCManager._box_in(pos, c)


# ====================================================================================================== 1. in the way
def t_in_the_way():
    # a builder standing in a wall block of the design that the crew may now lay any way at all
    X = (5, 1, 5)
    wall = [(5, y, z, SB, 0) for y in (1, 2) for z in (4, 5, 6)]
    wall.remove((5, 1, 5, SB, 0))
    s, reg, mgr = make_site()
    proj = addition(reg, [(5, 1, 5, SB, 0)] + wall, hard={"0": BM.HARD_ANY})
    b = Npc("bea", (5.5, 1.0, 5.5))
    mgr.active[b.id] = b
    act = A.Build(project=proj, town="t1", joined="test")
    act.start(b, mgr)
    laid_from = []
    orig = reg.place_index

    def watch(tid, p, i, place=True):
        inside = any(body_in(o.pos, X) for o in mgr.active.values()) if i == 0 else False
        r = orig(tid, p, i, place)
        if r and i == 0:
            laid_from.append(inside)
        return r
    reg.place_index = watch
    for k in range(int(60 / DT)):
        mgr.path_left = NP.PATH_BUDGET
        if act.step(b, mgr, DT) != "run":
            break
        physics(mgr, b, act)
        s.clock.t += DT
        if laid_from:
            break
    reg.place_index = orig
    check(s.world.get(*X) == SB and laid_from == [False],
          "a builder standing in an 'any way at all' block steps aside and it is laid, never into them (%.1fs; at %s)"
          % (k * DT, [round(v, 2) for v in b.pos]))
    check(not body_in(b.pos, X) and abs(b.pos[0] - math.floor(b.pos[0]) - 0.5) < 1e-6,
          "... they settled in the middle of the cell they stepped to, clear of the block")

    # beside the block, their body reaching into it from the next cell: stepping aside is never staying where they are
    s, reg, mgr = make_site()
    proj = addition(reg, [(5, 1, 5, SB, 0), (8, 1, 9, SB, 0), (9, 1, 9, SB, 0)])
    a, b = Npc("ada", (20.5, 1.0, 20.5)), Npc("bea", (6.25, 1.0, 5.5))
    mgr.active.update({a.id: a, b.id: b})
    spot = mgr.build_step_aside(b, "t1", proj, blocked=X)
    check(spot is not None and spot != (6, 1, 5) and not body_in((spot[0] + 0.5, spot[1], spot[2] + 0.5), X),
          "step aside from beside a block their body reaches into: another cell, clear of it from its middle (%s)" % (spot,))
    proj["claims"]["ada"] = {"a": 0, "b": 1, "t": s.clock.t}
    act = A.Build(project=proj, town="t1", joined="test")
    act.start(b, mgr)
    r0 = mgr.build_place(a, "t1", proj, 0)
    check(r0 is False and (b.d.get("bld") or {}).get("nudge") == list(X) and a.d["bld"].get("blocked_by") == "Bea",
          "a crewmate's block held up by their body: they are asked to step aside, told which block")
    for k in range(int(8 / DT)):
        mgr.path_left = NP.PATH_BUDGET
        act.step(b, mgr, DT)
        physics(mgr, b, act)
        s.clock.t += DT
    r1 = mgr.build_place(a, "t1", proj, 0)
    check(bool(r1) and s.world.get(*X) == SB, "... they moved clear and the crewmate laid it (%s)" % ([round(v, 2) for v in b.pos],))


# ====================================================================================================== 2. climbing down
def t_climbing_down():
    s, reg, mgr = make_site()
    for H in (6, 10, 14):
        w = DictWorld()
        mgr.s.world = w
        for y in range(1, H + 1):
            w.b[(0, y, 0)] = SC
        for x in range(-3, 6):                       # walls round it: only the column leads down
            for y in range(1, H + 2):
                w.b[(x, y, 1)] = ST
                w.b[(x, y, -1)] = ST
        for y in range(1, H + 2):
            w.b[(-1, y, 0)] = ST
        for y in range(3, H + 2):
            w.b[(1, y, 0)] = ST
        for stale in (False, True):
            path = nav.find_path(w, (0, H, 0), (3, 1, 0), max_nodes=4000)
            e = Npc("cas", (0.5, float(H), 0.5))
            e.on_ground = stale                       # (the Mover's ladder moves never touch on_ground)
            landed = []

            def lnd(n_, landed=landed):
                landed.append(round(n_.fall_start - n_.pos[1], 2))
                n_.fall_start = None
            mgr._landed = lnd
            m = nav.Mover(path, 1.9)
            for k in range(800):
                r = m.step(e, w, DT)
                mgr._track_fall(e)
                if r != "moving":
                    break
            check(r == "arrived" and all(h < 3.2 for h in landed),
                  "down a %d-high column along a path%s: no fall (landings %s)" % (H, " (on_ground stale)" if stale else "", landed))
    # a real fall is still a fall
    w = DictWorld()
    mgr.s.world = w
    for x in range(0, 3):
        for y in range(1, 7):
            w.b[(x, y, 0)] = ST
    e = Npc("cas", (2.5, 7.0, 0.5))
    landed = []
    mgr._landed = lambda n_: (landed.append(n_.fall_start - n_.pos[1]), setattr(n_, "fall_start", None))
    for k in range(80):
        e.vel[0] = 3.0 if e.pos[0] < 4 else 0.0
        p, v, og, _ = nav.move_entity(w, e.pos, e.vel, DT)
        e.pos, e.vel, e.on_ground = p, v, og
        mgr._track_fall(e)
    check(landed and landed[0] > 5.0, "stepping off a 6-high ledge with nothing to hold is a fall (%.1f)" % (landed[0] if landed else 0))
    del mgr._landed


# ====================================================================================================== 3. never stranded
def t_never_stranded():
    # from a roof, onto a column of scaffolding part-way up it, and down
    w = DictWorld()
    for x in range(2, 6):
        for z in range(-2, 3):
            for y in range(1, 8):
                w.b[(x, y, z)] = ST                 # a building, its roof at 7 (stand at 8)
    for y in range(1, 13):
        w.b[(1, y, 0)] = SC                         # a column beside it, higher than the roof
    path = nav.find_path(w, (3, 8, 0), (-3, 1, 0), max_nodes=6000)
    step = next((p for p in (path or []) if p[:3] == (1, 8, 0)), None)
    check(path is not None and step is not None and "ladder" in step[4] and path[-1][:3] == (-3, 1, 0),
          "off a roof onto a column of scaffolding part-way up it, and down (%s)" % ([p[:3] for p in (path or [])[:4]],))
    w2 = DictWorld()
    for x in range(2, 6):
        for z in range(-2, 3):
            for y in range(1, 8):
                w2.b[(x, y, z)] = ST
    for y in range(1, 9):
        w2.b[(1, y, 0)] = B.bid("ladder")             # a ladder against the side, up to the roof
        w2.m[(1, y, 0)] = 1
    path = nav.find_path(w2, (3, 8, 0), (-3, 1, 0), max_nodes=6000)
    check(path is not None and any(p[:3] == (1, 4, 0) for p in path), "... and off a roof down a ladder beside it")

    # a ladder is got on and off from its open side or along it, never across its back (the panel is in the way): the
    # real Mover takes the path all the way down, whichever way the ladder is turned - with its back to the roof there
    # is no way (top: one rung above the roof, or topping out level with it, which is walked onto as ground)
    went = {}
    for top in (7, 8):
        for meta in range(4):
            w3 = DictWorld()
            for x in range(2, 6):
                for z in range(-2, 3):
                    for y in range(1, 8):
                        w3.b[(x, y, z)] = ST
            for y in range(1, top + 1):
                w3.b[(1, y, 0)] = B.bid("ladder")
                w3.m[(1, y, 0)] = meta
            path = nav.find_path(w3, (3, 8, 0), (-3, 1, 0), max_nodes=6000)
            if path is None:
                went[(top, meta)] = "no way"
                continue
            e = Npc("fen", (3.5, 8.0, 0.5))
            m = nav.Mover(path, 1.9)
            r = "moving"
            for _ in range(1600):
                r = m.step(e, w3, DT)
                if r != "moving":
                    break
            went[(top, meta)] = r
    check(all(went[(7, meta)] == "arrived" for meta in range(4)) and all(went[(8, meta)] == "arrived" for meta in (0, 1, 2))
          and went[(8, 3)] == "no way",
          "... a ladder got on and off only from its open side or along it - never across its back - and the Mover gets "
          "down every one (%s)" % (sorted(went.items()),))

    # a finished site: the scaffolding waits for whoever is up there
    def finished(culture="hearth"):
        s, reg, mgr = make_site(world=DictWorld(top=GY))
        proj = house(reg, culture=culture)
        order, bp = reg.project_order(proj)
        for i, it in enumerate(order):
            c = reg.world_cell("t1", proj, i)
            s.world.set(c[0], c[1], c[2], it[3], BPm.rotate_meta(it[3], it[4], 0) if it[3] else 0)
        proj["progress"] = len(order)
        top = max(c[1] for c in reg.project_cells("t1", proj)[0])
        proj["scaffold"] = [[9, y, 14] for y in range(GY + 1, top + 1)]
        for c in proj["scaffold"]:
            s.world.set(c[0], c[1], c[2], SC)
        s.world.set(13, GY + 1, 7, B.bid("crate"))
        proj["depot"], proj["depot_block"] = [13, GY + 1, 7], True
        reg.state["t1"]["projects"].remove(proj)
        sh = reg._site_shape("t1", proj)
        roof = max((c for c in sh["perch"] if s.world.get(c[0], c[1] + 1, c[2]) == 0), key=lambda c: c[1])
        return s, reg, mgr, proj, roof

    def up_cols(s):
        return sum(1 for y in range(GY, GY + 30) if s.world.get(9, y, 14) == SC)

    s, reg, mgr, proj, roof = finished()
    n = Npc("dag", (roof[0] + 0.5, roof[1] + 1.0, roof[2] + 0.5))
    mgr.active[n.id] = n
    st = reg.state["t1"]
    reg._clear_site("t1", proj)
    for _ in range(3):
        reg._clearings("t1", st)
    stays = up_cols(s) > 0 and s.world.get(13, GY + 1, 7) == B.bid("crate")
    n.pos = [8.5, GY + 1.0, 14.5]                    # they climbed down
    reg._clearings("t1", st)
    check(stays and up_cols(s) == 0 and s.world.get(13, GY + 1, 7) == 0 and not st.get("clearing"),
          "a finished site's scaffolding stays while someone is up on the roof, and comes down once they climbed down")

    s, reg, mgr, proj, roof = finished()
    n = Npc("dag", (roof[0] + 0.5, roof[1] + 1.0, roof[2] + 0.5))
    m2 = Npc("eli", (9.5, GY + 7.0, 14.5))            # holding on part-way up the column
    m2.clinging = True
    mgr.active.update({n.id: n, m2.id: m2})
    st = reg.state["t1"]
    reg._clear_site("t1", proj)
    for _ in range(reg.GRACE - 1):
        reg._clearings("t1", st)
    early = up_cols(s)
    for _ in range(3):
        reg._clearings("t1", st)
    _, foot = reg.project_cells("t1", proj)
    down = all(abs(p.pos[1] - (GY + 1.0)) < 0.05 and (int(p.pos[0]), int(p.pos[2])) not in foot and not p.clinging for p in (n, m2))
    check(early > 0 and down and up_cols(s) == 0, "... after a while whoever is still up there - roof or column - is set down beside "
          "it, then it comes down (%s, %s)" % ([round(v, 1) for v in n.pos], [round(v, 1) for v in m2.pos]))

    # a chunk arriving never takes down scaffolding still waiting for someone to climb down (only a site cleared to
    # come down - nobody up there any more - is taken down in chunks loaded later)
    s, reg, mgr, proj, roof = finished()
    n = Npc("dag", (roof[0] + 0.5, roof[1] + 1.0, roof[2] + 0.5))
    mgr.active[n.id] = n
    st = reg.state["t1"]
    reg._clear_site("t1", proj)
    chunk = types.SimpleNamespace(cx=9 >> 4, cz=14 >> 4)
    reg._apply_later(chunk)
    kept = up_cols(s)
    n.pos = [8.5, GY + 1.0, 14.5]
    reg._clearings("t1", st)
    check(kept > 0 and up_cols(s) == 0 and not st.get("clearing"),
          "a chunk arriving (a reload) leaves the scaffolding of someone still up there; it comes down once they climbed down (%d)"
          % kept)

    # people gone to the background while up there (their town's crew) are set down beside it at once, by their saved
    # spot, and it comes down: nobody comes back into the world in mid air
    s, reg, mgr, proj, roof = finished()
    sm = {"alive": True, "pos_valid": True, "pos": [roof[0] + 0.5, roof[1] + 1.0, roof[2] + 0.5]}
    sm2 = {"alive": True, "pos_valid": True, "pos": [9.5, GY + 5.0, 14.5]}       # part-way up the column
    far = {"alive": True, "pos_valid": True, "pos": [30.5, GY + 1.0, 30.5]}      # at home, nowhere near it
    mgr.index.update({"hal": sm, "ivo": sm2, "jon": far})
    mgr.by_town["t1"] = ["hal", "ivo", "jon"]
    st = reg.state["t1"]
    reg._clear_site("t1", proj)
    _, foot = reg.project_cells("t1", proj)
    set_down = all(abs(m_["pos"][1] - (GY + 1.0)) < 0.05 and (int(m_["pos"][0]), int(m_["pos"][2])) not in foot
                   for m_ in (sm, sm2))
    check(set_down and far["pos"] == [30.5, GY + 1.0, 30.5] and up_cols(s) == 0 and not st.get("clearing"),
          "people in the background up on the roof or the column are set down beside it at once, and it comes down (%s, %s)"
          % (sm["pos"], sm2["pos"]))

    s, reg, mgr, proj, roof = finished()
    s.player.pos = [9.5, GY + 6.0, 14.5]              # the player up the column
    st = reg.state["t1"]
    reg._clear_site("t1", proj)
    for _ in range(reg.GRACE + 5):
        reg._clearings("t1", st)
    kept = up_cols(s)
    s.player.pos = [6.5, GY + 1.0, 14.5]              # stepped off
    reg._clearings("t1", st)
    check(kept > 0 and up_cols(s) == 0, "a column the player is on stays as long as they are on it, and comes down after (%d)" % kept)

    # nobody is shut in an attic by its last roof block
    s, reg, mgr = make_site(world=DictWorld(top=GY))
    proj = house(reg)
    sh = reg._site_shape("t1", proj)
    order, _ = reg.project_order(proj)
    reg._complete = lambda tid, p: None
    last = max(sh["seal"])
    sealed = reg.world_cell("t1", proj, last)
    inside = next(c for c in sorted(sh["attic"]) if not body_in((c[0] + 0.5, c[1], c[2] + 0.5), sealed))
    n = Npc("fen", (inside[0] + 0.5, inside[1], inside[2] + 0.5))
    for i in range(len(order)):
        if i == last:
            mgr.active[n.id] = n                      # someone in the attic as its last block goes in
        reg.place_index("t1", proj, i)
    fc = (int(math.floor(n.pos[0])), int(math.floor(n.pos[1] + 0.05)), int(math.floor(n.pos[2])))
    check(sh["attic"] and fc not in sh["attic"] and abs(n.pos[1] - (GY + 1.0)) < 0.05 and s.world.get(*sealed) == order[last][3],
          "the last block round an attic is laid with nobody shut in: anyone inside is set down outside first (%s)" % (fc,))


# ====================================================================================================== 4/11. unloaded
def t_unloaded():
    from sentient.sim.world import World
    from sentient.world.chunk import Chunk
    from sentient.persist import writer
    base = tempfile.mkdtemp(prefix="bld_offline_")
    try:
        w = World.__new__(World)
        w.nav_cache, w.save_dir, w.chunk_dir = {}, base, os.path.join(base, "chunks")
        os.makedirs(w.chunk_dir, exist_ok=True)
        w.chunks, w.pending, w.payload_cache = {}, {}, {}
        w.lock = threading.RLock()
        w.listeners, w.chunk_listeners, w.town_overrides = [], [], {}
        w.pool, w.pool_kind = None, "thread"
        CX, CZ = 2, 3
        c = Chunk(CX, CZ)
        c.biomes = bytes(256)
        c.generated = True
        for lx in range(16):
            for lz in range(16):
                for y in range(0, 11):
                    c.set(lx, y, lz, ST)
        w.chunks[(CX, CZ)] = c
        s, reg, mgr = make_site(world=w)
        x0, z0 = CX * 16, CZ * 16
        site = {"key": "t1:5", "kind": "house"}
        col = [(x0 + 1, y, z0 + 1) for y in range(11, 16)]
        for cell in col:
            reg.put_scaffold("t1", site, cell)
        w.set(x0 + 5, 11, z0 + 5, B.bid("crate"), 0, ("construction", "t1"))
        site["depot"], site["depot_block"] = [x0 + 5, 11, z0 + 5], True
        imp = addition(reg, [(x0 + 3, 11, z0 + 3, SB, 0), (x0 + 3, 12, z0 + 3, SB, 0)])
        w.unload_far([(CX + 100, CZ + 100)], 10)           # the player left: saved and dropped
        reg._clear_site("t1", site)                         # finished meanwhile
        reg.advance_project("t1", imp, 10, place=True)      # the improvement too (background builders)
        st = reg.state["t1"]
        pending = bool(st.get("clearing")) and len(st.get("later") or ()) == 2 and imp not in st["projects"]
        writer.flush()
        c2 = w.request(CX, CZ)                               # back: loaded from disk
        before = [w.get(*p) for p in col] + [w.get(x0 + 5, 11, z0 + 5)]
        reg.apply_constructions(c2)                          # (the chunk hook)
        reg._clearings("t1", st)
        check(pending and before.count(SC) == len(col) and all(w.get(*p) == 0 for p in col) and w.get(x0 + 5, 11, z0 + 5) == 0
              and not st.get("clearing"), "a site finished while its chunk was not loaded is cleared when it is (scaffolding, crate)")
        check(w.get(x0 + 3, 11, z0 + 3) == SB and w.get(x0 + 3, 12, z0 + 3) == SB and not st.get("later"),
              "an improvement laid while its chunk was not loaded goes in when it is")
    finally:
        try:
            writer.flush()
        except Exception:
            pass
        shutil.rmtree(base, ignore_errors=True)


# ====================================================================================================== 5/7/8. materials
def t_materials():
    s, reg, mgr = make_site()
    st = reg.state["t1"]
    st["stock"] = {"stone": 0.0, "goods": 0.0, "wood": 500.0}
    proj = {"subst": {}, "wait": None, "claims": {}}
    got = {}
    for k in range(int(400 / 0.25)):                # two builders retrying stone bricks and glass in turn
        s.clock.t = 1000.0 + k * 0.25
        bid = SB if k % 2 == 0 else GL
        lay, res = reg._materials("t1", proj, bid, "hearth")
        if lay is not None and bid not in got:
            got[bid] = (round(s.clock.t - 1000.0), lay)
    check(set(got) == {SB, GL} and all(140 <= t_ <= 160 for t_, _ in got.values()) and BM.material_of(got[SB][1]) == "wood",
          "two materials short at once each wait on their own and are both replaced after the crew's patience (%s)"
          % {B.block_name(k): (t_, B.block_name(v)) for k, (t_, v) in got.items()})

    # a substitute that runs out in its turn
    st["stock"] = {"stone": 0.0, "wood": 50.0}
    proj = {"subst": {}, "wait": None, "claims": {}}
    s.clock.t = 0.0
    reg._materials("t1", proj, SB, "hearth")
    s.clock.t = 200.0
    first = reg._materials("t1", proj, SB, "hearth")
    st["stock"] = {"stone": 50.0, "wood": 0.0}
    log0 = len(reg.build_log)
    waits = []
    for blk in range(3):
        t0 = s.clock.t
        while True:
            r = reg._materials("t1", proj, SB, "hearth")
            if r[0] is not None:
                break
            s.clock.t += 1.0
        waits.append((round(s.clock.t - t0), r[0]))
        s.clock.t += 1.0
    check(first[0] == PL and [w_[1] for w_ in waits] == [CO] * 3 and waits[0][0] >= 140 and waits[1][0] == 0 and waits[2][0] == 0
          and len(reg.build_log) - log0 == 1, "a substitute that runs out gets its own: waited for once, then at once (%s, %d more "
          "log lines)" % (waits, len(reg.build_log) - log0))
    sub = proj["subst"]
    check(BPm.substituted(SB, sub) == CO and BPm.substituted(PL, sub) == CO, "... and every lookup follows it to the end (%s)" % sub)
    loop = {str(SB): PL, str(PL): CO, str(CO): PL}
    check(BPm.substituted(SB, loop) in (PL, CO) and len(BPm.substitutes(SB, loop)) == 3, "a chain that runs round in a circle "
          "still ends (%s)" % BPm.substitutes(SB, loop))
    p2 = {"subst": {str(PL): CO}}
    TownRegistry._record_subst(p2, CO, PL)
    check(p2["subst"] == {str(CO): PL}, "a new choice that would run round in a circle undoes the older one (%s)" % p2["subst"])
    # ... but what was laid under the older choice still counts as built: stone bricks short, planks laid in their place;
    # then planks short and stone bricks back - the planks already laid stay theirs, not dug through, not swapped back
    s, reg, mgr = make_site()
    proj = addition(reg, [(1, 1, 1, SB, 0), (2, 1, 1, SB, 0)])
    TownRegistry._record_subst(proj, SB, PL)
    s.world.set(1, 1, 1, PL)                          # laid while planks stood in for the stone bricks
    TownRegistry._record_subst(proj, PL, SB)          # (the circle: the older choice is undone)
    passable = reg.dig_through("t1", proj)
    check(str(SB) not in proj["subst"] and PL in TownRegistry._accepted(SB, proj) and reg.satisfied("t1", proj, 0)
          and not passable((1, 1, 1)) and reg._as_designed(proj, SB, 0, PL, 0),
          "... and what was laid under the undone choice still counts as built (subst %s, was %s)"
          % (proj["subst"], proj.get("subst_was")))

    # the lookups agree: a cell holding the design block or any of its substitutes is as designed, theirs, the same block
    s, reg, mgr = make_site()
    proj = addition(reg, [(1, 1, 1, SB, 0), (2, 1, 1, SB, 0), (3, 1, 1, SB, 0), (4, 1, 1, SB, 0)])
    proj["subst"] = {str(SB): PL, str(PL): CO}
    s.world.set(1, 1, 1, CO)
    s.world.set(2, 1, 1, PL)
    s.world.set(3, 1, 1, SB)
    s.world.set(4, 1, 1, ST)
    passable = reg.dig_through("t1", proj)
    check([reg.satisfied("t1", proj, i) for i in range(4)] == [True, True, True, False]
          and [passable(c) for c in ((1, 1, 1), (2, 1, 1), (3, 1, 1), (4, 1, 1))] == [False, False, False, True]
          and mgr.build_block_of("t1", proj, 0) == CO,
          "satisfied, dig_through and build_block_of agree on a chain of substitutes")
    ch = __import__("sentient.world.chunk", fromlist=["Chunk"]).Chunk(0, 0)
    bp = BPm.Blueprint(3, 1)
    bp.meta["order"] = "storey"
    for x in range(3):
        bp.set(x, 1, 0, SB)
    from sentient.world import terrain as T1
    T1._stamp(ch, bp, 2, 60, 2, 0, 0, 0, progress=3, subst=proj["subst"])
    check([ch.get(2 + x, 61, 2) for x in range(3)] == [CO] * 3, "... and so does the chunk generator")

    # a block already as designed is ticked off without a look at the stock
    s, reg, mgr = make_site()
    st = reg.state["t1"]
    st["stock"]["stone"] = 0.0
    proj = addition(reg, [(3, 1, 3, SB, 0), (4, 1, 3, SB, 0)])
    s.world.set(3, 1, 3, SB)
    s.clock.t = 1000.0
    ok1 = mgr.build_settle(None, "t1", proj, 0)
    check(ok1 and proj["progress"] == 1 and st["stock"]["stone"] == 0.0 and not proj.get("subst") and not proj.get("waits")
          and s.world.get(3, 1, 3) == SB, "a block already in place is ticked off with its material out of stock - not charged, "
          "not waited for, not replaced")
    first = reg.place_index("t1", proj, 1)          # (the wait for stone starts only now)
    s.clock.t += reg.patience(proj) + 1.0
    ok2 = reg.place_index("t1", proj, 1)
    check(first is False and ok2 and BM.material_of(s.world.get(4, 1, 3)) == "wood",
          "... (the next one, really missing, is waited for and then made do with: %s)" % B.block_name(s.world.get(4, 1, 3)))


# ====================================================================================================== 6. signs
def t_signs():
    s, reg, mgr = make_site(world=DictWorld(top=GY))
    proj = house(reg, kind="shop", store="bakery", name="Bakery", key="t1:8")
    order, bp = reg.project_order(proj)
    reg._complete = lambda tid, p: None
    for i in range(len(order)):
        reg.place_index("t1", proj, i)
    signs = [(c, d) for c, d in bp.tiles.items() if d.get("type") == "sign" and d.get("text") == "Bakery"]
    ok = bool(signs)
    for (x, yy, z), data in signs:
        pos = (proj["plot"]["x0"] + x, GY + yy, proj["plot"]["z0"] + z)
        tile = s.world.get_tile(*pos)
        ok = ok and tile is not None and tile.get("text") == "Bakery" and tile.get("plot") == proj["key"]
    check(ok, "a shop raised by its crew has its sign's words (%d sign)" % len(signs))
    lot = {"key": proj["key"], "name": "Bakery", "label": "Bakery", "owner": "n9"}
    reg._word_signs("t1", proj, lot, bp, proj["plot"], GY)
    tiles = [s.world.get_tile(proj["plot"]["x0"] + x, GY + yy, proj["plot"]["z0"] + z) for (x, yy, z), _ in signs]
    check(tiles and all(t_.get("text") == "Bakery\nSince 1650" for t_ in tiles) and len(mgr.words) == len(signs),
          "... and when it is done, 'Since <year>' and its owner's own line are asked for")


# ====================================================================================================== 9. claims
def t_claims():
    s, reg, mgr = make_site()
    cells = [(x, 1, 3, PL, 0) for x in range(2, 30)]
    proj = addition(reg, cells)
    b = Npc("gus", (2.5, 1.0, 6.5))
    mgr.active[b.id] = b
    act = A.Build(project=proj, town="t1", joined="test")
    act.start(b, mgr)
    for k in range(40):
        act.step(b, mgr, DT)
        s.clock.t += DT
    held = "gus" in proj["claims"]
    act.stop(b, mgr)
    check(held and "gus" not in proj["claims"], "a builder who stops (to eat, to sleep) releases their stretch")
    c = reg.claim_slice("t1", proj, "gus")
    c["t"] = s.clock.t - 100.0
    mgr.build_place(b, "t1", proj, c["a"])
    check(proj["claims"]["gus"]["t"] == s.clock.t, "laying a block renews their claim")
    # a stale claim is no crew at work: the front is never escalated for it; a fresh one is
    proj["claims"] = {"gus": {"a": 5, "b": 17, "t": s.clock.t - 500.0}}
    proj["hard"] = {}
    reg._unstick_front(proj)
    for _ in range(50):
        s.clock.t += 5.0
        reg._unstick_front(proj)
    stale = dict(proj.get("hard") or {})
    proj["claims"]["gus"]["t"] = s.clock.t
    for _ in range(40):
        s.clock.t += 5.0
        proj["claims"]["gus"]["t"] = s.clock.t
        reg._unstick_front(proj)
    check(not stale and int((proj.get("hard") or {}).get(str(proj["progress"]), 0)) >= BM.HARD_ANY,
          "a stalled front is escalated only while a crew is at work on it (stale claims: %s)" % stale)
    # a stretch handed on to someone else while they were away from it: they take a new one
    proj["claims"] = {}
    act = A.Build(project=proj, town="t1", joined="test")
    act.start(b, mgr)
    act.step(b, mgr, DT)
    q0 = list(act.queue)
    proj["claims"] = {"hal": {"a": q0[0], "b": q0[-1] + 1, "t": s.clock.t}}
    act.phase = "plan"
    act.step(b, mgr, DT)
    check(q0 and "gus" in proj["claims"] and not (set(act.queue) & set(q0)), "a builder whose stretch went to someone else takes "
          "a new one, not the same blocks")


# ====================================================================================================== 10. upgrades
def t_upgrades():
    from sentient.items import crafting as K
    s, reg, mgr = make_site()
    st = reg.state["t1"]
    station = next(k[0] for k in sorted(K.UPGRADES) if k[1] == 2 and reg.upgrade_cost(k[0], 1).get("ore", 0) > 6)
    a = {"k": "station", "p": [10, 1, 10], "station": station, "tier": 1}
    e = {"key": "t1:3", "owner": "n1", "anchors": [a], "name": "Shop"}
    reg.buildings["t1"], reg.by_key["t1:3"] = [e], e
    s.world.get_tile = lambda *p: None
    n = Npc("n1", (10.5, 1.0, 11.5))
    n.town, n.d["job"] = "t1", {"key": "t1:3", "anchor": [10, 1, 10]}
    cost = reg.upgrade_cost(station, 1)
    st["stock"] = {k: v + 50.0 for k, v in cost.items()}
    st["stock"]["ore"] = cost["ore"] - 0.5
    offered_short = mgr.station_to_upgrade(n)
    st["stock"]["ore"] = cost["ore"]
    offered = mgr.station_to_upgrade(n)
    check(offered_short is None and offered is a, "an upgrade is offered only when the stock covers its real cost (%s: %s)" % (station, cost))
    up = A.UpgradeStation(anchor=a)
    up.a, up.t, up.d = a, 30.0, 14.0
    ctx = types.SimpleNamespace(upgrade_station=lambda n_, a_: False, now=lambda: 0.0)
    check(up.perform(n, ctx, DT) == "fail", "an upgrade that fails all the same is a failure (a cooldown), not 'done'")


# ====================================================================================================== 13. the order
def t_order():
    s, reg, mgr = make_site()
    proj = house(reg, floors=2)
    _, bp = reg.project_order(proj)
    storey, phase = bp.ordered(), bp.ordered("phase")
    stairs = [k for k, it in enumerate(phase) if it[3] and B.SHAPE[it[3]] == "stairs" and bp.blocks[(it[0], it[1], it[2])][2] != BPm.PH_ROOF]
    roof = [k for k, it in enumerate(phase) if bp.blocks[(it[0], it[1], it[2])][2] == BPm.PH_ROOF]
    s_stairs = [k for k, it in enumerate(storey) if it[3] and B.SHAPE[it[3]] == "stairs" and bp.blocks[(it[0], it[1], it[2])][2] != BPm.PH_ROOF]
    s_roof = [k for k, it in enumerate(storey) if bp.blocks[(it[0], it[1], it[2])][2] == BPm.PH_ROOF]
    check(stairs and roof and min(stairs) > max(roof) and max(s_stairs) < min(s_roof) and sorted(storey) == sorted(phase),
          "a storey blueprint gives the phase order of before on request: the stairs among the interiors again")
    old = {"key": "t1:7", "kind": "house", "progress": 120}
    check(TownRegistry.order_of(old) == "phase" and TownRegistry.order_of(dict(old, ahead=[])) == "storey"
          and TownRegistry.order_of(dict(old, progress=0)) == "storey" and TownRegistry.order_of(dict(old, order="storey")) == "storey",
          "a project saved before the storey order (progress, no 'ahead') counts in the phase order; any other in its own")
    leg = dict(proj)
    leg.pop("order")
    leg.pop("ahead")
    leg["progress"] = 300
    check(reg.project_order(leg)[0] is phase, "... and its blocks are indexed in that order")
    # an old save loaded: the order is filled in, and the chunk generator stamps that prefix
    base = tempfile.mkdtemp(prefix="bld_order_")
    try:
        import json
        reg2 = TownRegistry.__new__(TownRegistry)
        reg2.s = types.SimpleNamespace(towns=[{"id": "t1", "name": "T", "culture": "hearth", "x": 0, "z": 0, "r": 40}], seed=1,
                                       world=DictWorld(), town_by_id={"t1": {"id": "t1", "name": "T", "culture": "hearth"}},
                                       chunk_hooks=[])
        reg2.dir, reg2.buildings, reg2.state, reg2.by_key, reg2.grid = base, {}, {}, {}, {}
        legacy = {"key": "t1:7", "spec": proj["spec"], "progress": 300, "started": 1.0, "builders": [], "store": None,
                  "kind": "house", "plot": proj["plot"], "y": 0}
        ov = {"t1:7": {"spec": proj["spec"], "progress": 300, "x0": 10, "z0": 10, "x1": 18, "z1": 18, "rot": 0, "kind": "house"}}
        with open(os.path.join(base, "t1.json"), "w") as f:
            json.dump({"buildings": [], "state": {"stock": {}, "projects": [legacy], "overrides": ov, "history": []}}, f)
        reg2.restore()
        p2 = reg2.state["t1"]["projects"][0]
        o2 = reg2.state["t1"]["overrides"]["t1:7"]
        check(p2.get("order") == "phase" and o2.get("order") == "phase", "loading an old save fills the order in (project and chunk "
              "generator)")
    finally:
        shutil.rmtree(base, ignore_errors=True)
    from sentient.world import terrain as T1
    from sentient.world.chunk import Chunk
    ch = Chunk(0, 0)
    plot = {"x0": 2, "z0": 2, "x1": 10, "z1": 10, "rot": 0, "spec": proj["spec"]}
    bpx = plot_blueprint(plot)
    N = 1300                                          # (into the walls: where the two orders part)
    T1._stamp(ch, bpx, 2, 60, 2, 0, 0, 0, progress=N, order="phase")
    ph, sto = bpx.ordered("phase")[:N], bpx.ordered()[:N]
    got_ok = all(ch.get(2 + x, 60 + y, 2 + z) == b_ for (x, y, z, b_, m) in ph)
    only_storey = {(x, y, z) for (x, y, z, b_, m) in sto if b_} - {(x, y, z) for (x, y, z, b_, m) in ph}
    check(got_ok and only_storey and all(ch.get(2 + x, 60 + y, 2 + z) == 0 for (x, y, z) in only_storey),
          "the chunk generator stamps the prefix of the order the project counts in (%d blocks; %d blocks of the storey prefix "
          "rightly left out)" % (N, len(only_storey)))


# ====================================================================================================== 14/15. bodies
def t_bodies():
    s, reg, mgr = make_site()
    proj = addition(reg, [(6, 1, 6, PL, 0), (6, 2, 6, PL, 0)])
    dead = Npc("ivo", (6.5, 1.0, 6.5), alive=False)
    mgr.active[dead.id] = dead
    r1 = reg.place_index("t1", proj, 0)
    check(bool(r1) and s.world.get(6, 1, 6) == PL, "a body lying where a block goes holds nobody up")
    check(not body_in(dead.pos, (6, 1, 6)) and not body_in(dead.pos, (6, 2, 6)), "... it is moved aside, not walled in (%s)"
          % [round(v, 1) for v in dead.pos])
    live = Npc("jo", (6.5, 2.0, 6.5))
    mgr.active[live.id] = live
    check(reg.place_index("t1", proj, 1) is False, "... the living still are never built into")
    # the depot crate
    s, reg, mgr = make_site(world=DictWorld(top=GY))
    proj = house(reg)
    _, bp = reg.project_order(proj)
    door = bp.meta.get("door") or (bp.w // 2, 1, 0)
    first = (proj["plot"]["x0"] + door[0] + 2, GY + 1, proj["plot"]["z0"] - 2)
    s.player.pos = [first[0] + 0.5, GY + 1.0, first[2] + 0.5]
    dep = reg.depot("t1", proj)
    check(dep is not None and tuple(dep) != first and s.world.get(*first) == 0, "the depot crate never goes into anybody (the player "
          "stood at %s, it went to %s)" % (first, dep))


# ====================================================================================================== 16. wells
def t_wells():
    from sentient.ai import society as SOC
    from sentient.build import city_engine as CE
    orig = CE.plan_town
    CE.plan_town = lambda t, seed: {"y": 64, "streets": {(5, 6): 1}, "features": [{"type": "well", "x": 5, "z": 5}], "plots": []}
    try:
        got = {}
        for gen in (None, 2):
            t = {"id": "t%s" % gen, "name": "T", "culture": "hearth", "destroyed": False}
            if gen:
                t["gen"] = gen
            mgr = types.SimpleNamespace(s=types.SimpleNamespace(townreg=types.SimpleNamespace(buildings={t["id"]: []}),
                                                                town_by_id={t["id"]: t}, seed=1))
            got[gen] = sum(1 for k, a, key in SOC.landmarks(mgr, t["id"]) if k == "water")
    finally:
        CE.plan_town = orig
    check(got == {None: 0, 2: 1}, "the plan's wells are water in generation-2 towns only (version 1 stays as it was: %s)" % got)


def main():
    t0 = time.time()
    for fn in (t_in_the_way, t_climbing_down, t_never_stranded, t_unloaded, t_materials, t_signs, t_claims, t_upgrades, t_order,
               t_bodies, t_wells):
        try:
            fn()
        except Exception as e:
            import traceback
            traceback.print_exc()
            check(False, "%s raised %r" % (fn.__name__, e))
    print("%s in %.0fs" % ("ALL OK" if not FAILS else "%d FAILED" % len(FAILS), time.time() - t0))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
