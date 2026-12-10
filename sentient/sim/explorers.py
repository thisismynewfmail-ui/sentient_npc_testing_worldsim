"""Explorers: the guilds of the explorers' lodges, their expeditions, and what comes of what they find.

Who: a few people of every village (two to four; about ten in a city, fewer in hamlets, none among the hidden peoples)
have the explorer's calling - chosen at genesis by temperament (enlist_town, from NPCManager._populate_town), the
cartographers who keep the lodge's table first.  They are ordinary people with one more thing they do: they eat, sleep,
feel, dress, hide when ashamed and talk like anyone, and between journeys they live their lives.

An expedition (a session subsystem, saved in explorers.json):

* a leader picks a goal from the town's rumours (history2: the sites of the lost age and the hidden peoples, with
  direction and distance), from landmarks members have seen, or an unexplored direction - weighing distance, the
  trail field (well-trodden ways are followed to known places and avoided when looking for new land) and what the
  guild already knows;
* recruits friends or fellow explorers who like and trust them, are curious enough and free (pairs or groups);
* plans supplies by distance and days (rations, water, bedrolls, torches, bandages) and takes them from the lodge's
  supply chests (when that chunk is loaded) or buys them at the lodge and the town's shops;
* sets off along a route planned over the map (ai/routes.py) and goes through: preparing, departing, travelling,
  resting (breaks), camping at night (a campfire and bedrolls really placed when the camp is near the player),
  exploring the site, returning and reporting;
* sees what lies within sight of the way (ai/landscape.py): ancient sites, other towns and peoples (a hidden town
  is found with Session.discover_town), regions of ore, gems, timber and fertile land;
* reports: whoever carries a pocket telephone (the town's technology allows it) calls home at once; the others walk
  back - knowledge reaches the town only then: the guild's knowledge, the chronicle (hist.log) and the news
  (director.post).

What comes of a report: resource regions become work orders that the town's gatherers set out to work (work
parties: the same machinery as an expedition); a road toward a found site or town is planned for the town's builders
(stored in the town state as "road_plans", built over time and laid as path blocks in loaded chunks); a newly met
people leads to trade (a trade route in hist.trade_routes) or envoys by their stance, or to raids (the director
spawns them) and muster against hostile ones.

Expeditions keep going when nobody is near: they move along the route at the speed the land allows, camp at night,
use their supplies and check what they can see from the map.  Near the player their members are activated where they
are (with their camp if camping) and walk the route with the local planner (ai/journey.py), asking for chunks ahead
of themselves; far away again, they go back to the abstract journey.  Travelling expeditions lay a sparse world-level
trail field that evaporates slowly, and active ones build cairns along the way every so often.

Curious townsfolk who saw a landmark from afar may go and look on an outing - a small expedition of their own.
"""
import json
import math
import os
import random
import time
import traceback

from ..core import errors
from ..core.rng import hash64, clamp
from ..persist import writer
from ..world import blocks as B
from ..items import items as I
from ..ai import routes as R
from ..ai import landscape as L
from ..ai import nav

GAME_HOUR = 50.0
GAME_DAY = 1200.0
WALK = 1.45                  # blocks per game second over open grassland (the abstract journey)
REST_EVERY = 2.6 * GAME_HOUR
REST_FOR = 0.35 * GAME_HOUR
DUSK, DAWN = 19.4, 6.2       # hours: camp at dusk, break camp at dawn
NIGHT_END = 5.0              # (a camp is only made before this hour of the morning: at first light they walk on)
EXPLORE_FOR = 1.2 * GAME_HOUR
WORK_FOR = 3.0 * GAME_HOUR
SURVEY_EVERY = 36.0          # blocks walked between looks over the land
CAIRN_EVERY = 56.0           # blocks walked between cairns (only near the player)
TRAIL_CELL = 16
TRAIL_HALF = 6.0 * GAME_DAY
MAT_R = 64.0                 # an expedition this close to the player is activated where it is
MAX_TRIP = 900.0             # farther than this, a goal waits for a better-equipped day
SUPPLY_KEYS = ("ration", "water_flask", "bedroll", "torch", "bandage")
ITEM_OF = {"ration": "ration", "water_flask": "water_flask", "bedroll": "b:bedroll", "torch": "torch", "bandage": "bandage"}
COUNT = {"hamlet": (0, 1), "camp": (0, 1), "monastery": (0, 1), "village": (2, 4), "farm": (2, 3), "fishing": (2, 4), "mining": (2, 4),
         "fortress": (2, 4), "town": (4, 6), "industrial": (4, 6), "city": (9, 11), "metropolis": (10, 12)}
AWAY = ("travelling", "resting", "camping", "exploring", "working", "returning")
PHONE_TECH = 0.72
WORK_TRADES = {"ore": ("miner", "mason", "laborer", "builder"), "gems": ("miner", "jeweler", "laborer"),
               "timber": ("lumberjack", "carpenter", "laborer", "builder"), "fertile": ("farmer", "laborer", "shepherd")}
WORK_YIELD = {"ore": "ore", "gems": "luxury", "timber": "wood", "fertile": "food"}
ROAD_MAT = (("asphalt", 0.86), ("cobble_road", 0.55), ("gravel", 0.32), ("path", 0.0))
NATURAL_GROUND = {B.bid(n) for n in ("grass", "dirt", "coarse_dirt", "podzol", "sand", "red_sand", "mycelium", "snow_block", "moss_block",
                                     "dry_grass", "cracked_earth", "gravel", "clay", "mud", "peat", "ash", "terracotta_orange",
                                     "terracotta_yellow", "terracotta_cream", "terracotta_brown", "terracotta_red")
                  if n in B.BY_NAME}
PLANTS = {b["id"] for b in B.BLOCKS if b["shape"] in ("cross", "layer") or "cover" in b["tags"] or "litter" in b["tags"]}
OPEN_PLOTS = ("plaza", "garden", "graveyard", "field", "camp")   # plots open to the sky one may stand in (as travel.OPEN_KINDS)
MAT_RETRY = 2.0              # real seconds before trying again to bring an expedition in where there was no ground to stand on
LOOK_GAP = (9.0, 14.0)       # game seconds between one person's looks over the land (_look_over_land), at least / at most


def hour_at(t):
    return ((t / GAME_DAY + 0.25) % 1.0) * 24.0


def is_dark(t):
    """Time to make camp (or stay in camp)."""
    h = hour_at(t)
    return h >= DUSK or h < NIGHT_END


def is_day(t):
    """Light enough to break camp and walk on."""
    h = hour_at(t)
    return DAWN <= h < DUSK


def aptitude(tags, stats, age, prof):
    """How much the explorer's calling suits someone: adventurous, curious, brave, at home outdoors, of an age for it."""
    a = tags.get("adventurous", 0) * 0.55 + tags.get("curious", 0) * 0.4 + tags.get("outdoorsy", 0) * 0.25 + stats.get("courage", 0.5) * 0.3
    a -= tags.get("anxious", 0) * 0.3 + tags.get("cautious", 0) * 0.2 + tags.get("lazy", 0) * 0.2
    if prof == "explorer":
        a += 1.5
    elif prof in ("hunter", "fisher", "soldier", "guard"):
        a += 0.15
    if age < 18 or age > 66:
        return -9.0
    a -= max(0.0, age - 48.0) * 0.02
    return a


# ---------------------------------------------------------------------------
class Explorers:
    def __init__(self, session):
        self.s = session
        self.path = os.path.join(session.dir, "explorers.json")
        self.rng = random.Random(hash64(session.seed, "explorers"))
        self.guilds = {}             # town id -> guild
        self.exps = {}               # expedition id -> expedition
        self.by_member = {}          # npc id -> expedition id
        self.trail = {}              # (cx, cz) of 16-block cells -> [strength, clock time]
        self.pending_clear = []      # camp blocks to take away when their chunk is next loaded: [x, y, z, block id]
        self.raids = []              # raids a hostile people means to make: {"town", "civ", "enemy", "due"}
        self.next_id = 1
        self.ready = False
        self.t_seen = None           # the clock at the last step (to notice it being turned back)
        self.recent_launches = []    # clock times of the guilds' own launches in the last game hour (a world-wide pace)
        self.enabled = int(getattr(session.wm, "version", 1) or 1) >= 2
        self.t_fast = 0.0
        self.t_bg = 0.0
        self.t_plan = 0.0
        self.t_land = 0.0
        self.land_cursor = 0
        self.stats = {"expeditions": 0, "outings": 0, "work": 0, "discoveries": 0, "reports": 0, "phone": 0, "camps": 0, "cairns": 0,
                      "materialized": 0, "roads": 0, "road_blocks": 0, "trade": 0, "raids": 0}
        self._road_cells = {}        # plan id -> {chunk: [(index, x, z)]} (built lazily from the plan's points)
        self._mat_wait = {}          # expedition id -> real time before which it is not tried again (materialize found no ground)
        self._hooked = False

    # ================================================================== genesis: the calling
    def enlist_town(self, t, created):
        """At genesis: a few of a town's new people take up the explorer's calling (the lodge's cartographers first).
        Changes only the given record dicts (their own random stream: the town's people are not changed otherwise)."""
        if not self.enabled or t.get("hidden") or t.get("destroyed"):
            return []
        lo, hi = COUNT.get(t.get("type"), (0, 1))
        rng = random.Random(hash64(self.s.seed, "explorers", t["id"]))
        want = rng.randint(lo, hi)
        adults = [d for d in created if 18 <= d.get("age", 0) <= 66]
        if not adults:
            return []
        want = min(want, max(1 if hi else 0, int(round(len(adults) * 0.45))))
        ranked = sorted(adults, key=lambda d: -(aptitude(d.get("tags", {}), d.get("stats", {}), d.get("age", 30), d.get("profession"))
                                                + rng.random() * 0.25))
        chosen = [d for d in ranked if d.get("profession") == "explorer"]
        for d in ranked:
            if len(chosen) >= want:
                break
            if d not in chosen:
                chosen.append(d)                    # the best suited of the town, whoever they are
        g = self._guild(t["id"])
        for d in chosen:
            self._take_calling(d, rng)
            if d["id"] not in g["members"]:
                g["members"].append(d["id"])
        g["next_t"] = self.s.clock.t + rng.uniform(0.25, 1.2) * GAME_DAY
        self.ready = True
        return [d["id"] for d in chosen]

    def _take_calling(self, d, rng):
        d["calling"] = "explorer"
        tags = d.setdefault("tags", {})
        tags["explorer"] = 1.0
        tags["adventurous"] = round(min(1.0, tags.get("adventurous", 0) + 0.15), 3)
        tags["outdoorsy"] = round(min(1.0, tags.get("outdoorsy", 0) + 0.2), 3)
        sk = d.setdefault("skills", {})
        sk["survival"] = round(max(sk.get("survival", 0.1), 0.35 + rng.random() * 0.3), 3)
        inv = d.get("inv")
        if isinstance(inv, dict):
            from ..items.inventory import Inventory
            iv = Inventory.from_json(inv)
            if rng.random() < 0.6:
                iv.add(I.make("compass"))
            if rng.random() < 0.5:
                iv.add(I.make("field_journal"))
            d["inv"] = iv.to_json()

    def _guild(self, tid):
        g = self.guilds.get(tid)
        if g is None:
            g = {"tid": tid, "lodge": None, "members": [], "known": {}, "leads": [], "explored": [0.0] * 8, "trips": 0,
                 "next_t": self.s.clock.t + GAME_DAY * 0.5, "reports": [], "phone": False}
            self.guilds[tid] = g
        if g.get("lodge") is None:
            lodge = self._lodge(tid)
            if lodge is not None:
                g["lodge"] = lodge["key"]
        return g

    def _lodge(self, tid):
        for e in self.s.townreg.buildings.get(tid, []):
            if e.get("store") == "explorers_lodge" and e.get("status") == "built":
                return e
        return None

    def _late_genesis(self):
        """A world from before the explorers (or one whose guild file is missing): the calling is taken up now,
        from the people as they are on record (patched into a person's record when they are next in the world)."""
        self._heal_orphans()
        idx = self.s.npcs.index
        for t in self.s.towns:
            if t.get("destroyed") or t.get("hidden"):
                continue
            lo, hi = COUNT.get(t.get("type"), (0, 1))
            rng = random.Random(hash64(self.s.seed, "explorers-late", t["id"]))
            want = rng.randint(lo, hi)
            people = [idx[nid] for nid in self.s.npcs.by_town.get(t["id"], []) if nid in idx and idx[nid].get("alive")
                      and 18 <= idx[nid].get("age", 0) <= 66 and not idx[nid].get("party")]
            if not people:
                continue
            want = min(want, max(1 if hi else 0, int(round(len(people) * 0.45))))
            ranked = sorted(people, key=lambda sm: -(aptitude(sm.get("tags", {}), {"courage": sm.get("courage", 0.5)}, sm.get("age", 30),
                                                              sm.get("prof")) + rng.random() * 0.25))
            g = self._guild(t["id"])
            # (people already called - a guild file lost from a newer world - keep their calling and count first)
            for sm in [sm for sm in people if sm.get("calling") == "explorer"] + ranked:
                if len(g["members"]) >= want and sm.get("calling") != "explorer":
                    break
                sm["calling"] = "explorer"
                if sm["id"] not in g["members"]:
                    g["members"].append(sm["id"])
            g["next_t"] = self.s.clock.t + rng.uniform(0.25, 1.2) * GAME_DAY
        self.ready = True

    def is_explorer(self, nid):
        sm = self.s.npcs.index.get(nid) or {}
        if sm.get("calling") == "explorer":
            return True
        g = self.guilds.get(sm.get("town"))
        return bool(g and nid in g["members"])

    # ================================================================== persistence
    def save(self):
        if not self.enabled:
            return
        if not self.ready:
            self._late_genesis()
        now = self.s.clock.t
        trail = []
        for (cx, cz), (s, t) in self.trail.items():
            v = s * 0.5 ** (max(0.0, now - t) / TRAIL_HALF)
            if v >= 0.02:
                trail.append([cx, cz, round(v, 3), round(now, 1)])
        d = {"version": 1, "ready": self.ready, "next_id": self.next_id, "guilds": self.guilds, "exps": self.exps,
             "trail": trail, "pending_clear": self.pending_clear, "raids": self.raids, "stats": self.stats}
        writer.write_json(self.path, d)

    def restore(self):
        writer.flush()
        self._install_hooks()
        if not self.enabled:
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = None
        if not isinstance(d, dict) or not d:
            self.ready = False            # an older world: the calling is taken up at the first step
            return
        try:
            ready = bool(d.get("ready", True))
            next_id = int(d.get("next_id", 1))
            guilds = dict(d.get("guilds", {}) or {})
            exps = {k: v for k, v in (d.get("exps", {}) or {}).items() if isinstance(v, dict) and v.get("goal") and "state" in v}
            trail = {(int(c[0]), int(c[1])): [float(c[2]), float(c[3])] for c in d.get("trail", []) if len(c) >= 4}
            pending = list(d.get("pending_clear", []) or [])
            raids = list(d.get("raids", []) or [])
            stats = dict(d.get("stats", {}) or {})
        except (TypeError, ValueError, AttributeError):
            traceback.print_exc()             # a damaged file: start the guilds afresh rather than fail the load
            self.ready = False
            return
        if not guilds:
            ready = False                     # (no guild at all: rebuilt from the people's records at the first step)
        self.ready, self.next_id, self.guilds, self.exps, self.trail = ready, next_id, guilds, exps, trail
        self.pending_clear, self.raids = pending, raids
        self.stats.update(stats)
        self.by_member = {}
        for eid, ex in self.exps.items():
            if ex.get("active") or ex.get("carried"):
                self._packs_back(ex)
            ex["active"] = False                  # nobody is in the world yet: activated again where they are
            for nid in ex.get("members", []):
                self.by_member[nid] = eid
        self._heal_orphans()

    def _packs_back(self, ex):
        """An expedition saved while its people were in the world: what they carried of the packs (in their pockets, on
        their records) goes back into the expedition's supplies - the journey goes on in the abstract from the hour of the
        save, eating from the packs, until they come into the world again and the packs are shared out once more."""
        npcs = self.s.npcs
        if not isinstance(ex.get("supplies"), dict):
            ex["supplies"] = {k: 0 for k in SUPPLY_KEYS}
        for nid in ex.get("members", []):
            if nid in npcs.active:
                continue                          # (in the world: they carry it - only after a load is nobody yet)
            rec = npcs.load_record(nid)
            try:
                if rec and self._collect(ex, nid, rec):
                    npcs._write(rec)
            except (TypeError, ValueError, KeyError, AttributeError):
                errors.report("an expedition's packs after a load", who=nid)
        ex["carried"] = False
        ex["t_last"] = self.s.clock.t             # (the hour of the save: walked for themselves up to then)

    def _heal_orphans(self):
        """Anyone marked as out on an expedition that no longer exists (a file lost or damaged) is home again: an
        `exp` mark keeps the activation pass and the town's background life away from a person."""
        healed = 0
        for nid, sm in self.s.npcs.index.items():
            eid = sm.get("exp")
            if eid and (eid not in self.exps or nid not in self.exps[eid].get("members", ())):
                sm.pop("exp", None)
                if (sm.get("travel") or {}).get("exp"):
                    sm.pop("travel", None)
                if (sm.get("loc") or {}).get("kind") == "travel":
                    sm["loc"] = {"kind": "home", "key": sm.get("home")}
                    sm["pos_valid"] = False
                healed += 1
        if healed:
            self.stats["healed"] = self.stats.get("healed", 0) + healed
        return healed

    def _sync_clock(self):
        """Notice the clock having been turned back since the last look (called before any new time stamp is written:
        each step, and a launch or a forced state between steps - the /time command and an admin launch can come in
        the same tick, and the new expedition's stamps are already in the new time)."""
        now = self.s.clock.t
        if self.t_seen is not None and now < self.t_seen - 1.0:
            self._clock_set_back(self.t_seen - now)
        self.t_seen = now

    def _clock_set_back(self, back):
        """The clock was turned back (the /time command sets an earlier hour of the same day): every time stamp moves
        back with it, so camps, rests, preparations and guild plans keep their spans instead of waiting for the
        clock to catch up."""
        for ex in self.exps.values():
            for k in ("phase_t", "t_last", "t_depart"):
                if isinstance(ex.get(k), (int, float)):
                    ex[k] -= back
            for inv in (ex.get("invited") or {}).values():
                if isinstance(inv.get("t"), (int, float)):
                    inv["t"] -= back
        for g in self.guilds.values():
            if isinstance(g.get("next_t"), (int, float)):
                g["next_t"] -= back
        for c in self.trail.values():
            c[1] -= back
        for r in self.raids:
            if isinstance(r.get("due"), (int, float)):
                r["due"] -= back
        self.recent_launches = [t_ - back for t_ in self.recent_launches]
        # everyone's next look over the land, the work orders' next parties, the cells walkers found blocked
        for n in self.s.npcs.active.values():
            if isinstance(getattr(n, "next_land", None), (int, float)):
                n.next_land -= back
        for st in self.s.townreg.state.values():
            for o in st.get("work_orders") or ():
                if isinstance(o.get("next_t"), (int, float)):
                    o["next_t"] -= back
        lm = R.landmap(self.s.wm)
        for c in list(lm.blocked):
            lm.blocked[c] -= back

    def _install_hooks(self):
        if not self._hooked:
            self._hooked = True
            self.s.chunk_hooks.append(self._on_chunk)

    def shutdown(self):
        pass

    # ================================================================== the tick
    def step(self, dt):
        if not self.enabled:
            return
        if not self._hooked:
            self._install_hooks()
        if not self.ready:
            try:
                self._late_genesis()
            except Exception:
                errors.report("founding the explorers' guilds")
                self.ready = True
        self._sync_clock()
        self.t_fast += dt
        self.t_bg += dt
        self.t_plan += dt
        self.t_land += dt
        if self.t_land >= 0.25:
            self.t_land = 0.0
            self._look_over_land()
        if self.t_fast >= 0.5:
            self.t_fast = 0.0
            for ex in list(self.exps.values()):
                try:
                    self._update(ex)
                except Exception:
                    errors.report("an expedition", who=ex.get("id"))
        if self.t_bg >= 2.0:
            self.t_bg = 0.0
            now = self.s.clock.t
            for ex in list(self.exps.values()):
                if ex.get("away") and not ex.get("active"):
                    try:
                        self._advance_bg(ex, now)
                    except Exception:
                        errors.report("an expedition far away", who=ex.get("id"))
        if self.t_plan >= 6.0:
            self.t_plan = 0.0
            try:
                self._plan()
            except Exception:
                errors.report("planning expeditions")

    # ================================================================== who is doing what
    def expedition_of(self, nid):
        eid = self.by_member.get(nid)
        ex = self.exps.get(eid) if eid else None
        if ex is None and eid:
            self.by_member.pop(nid, None)
        return ex

    def role(self, nid):
        ex = self.expedition_of(nid)
        if ex is None:
            return None, None
        return ex, ("leader" if ex["leader"] == nid else "member")

    def _sm(self, nid):
        return self.s.npcs.index.get(nid)

    def _npc(self, nid):
        return self.s.npcs.active.get(nid)

    def _free(self, nid):
        """Alive, grown, not held, not in the player's party, not already off somewhere."""
        sm = self._sm(nid)
        if not sm or not sm.get("alive") or sm.get("party") or sm.get("pinned") or sm.get("state") == "capsule" or sm.get("corpse"):
            return False
        if nid in self.by_member or sm.get("exp"):
            return False
        if not 16 <= sm.get("age", 0) <= 68:
            return False
        n = self._npc(nid)
        if n is not None:
            if not n.alive or n.d.get("collar") or (n.d.get("captive") or {}).get("b", 0) > 0.3 or n.d.get("party"):
                return False
            if n.body.health() < 0.55:
                return False
        return True

    def _pos_of(self, nid):
        n = self._npc(nid)
        if n is not None:
            return list(n.pos)
        sm = self._sm(nid) or {}
        if sm.get("pos_valid") and sm.get("pos"):
            return list(sm["pos"])
        t = self.s.town_by_id.get(sm.get("town"))
        if t:
            return [t["x"], self._surface(t["x"], t["z"]), t["z"]]
        return None

    def _surface(self, x, z):
        """The feet height of the ground at (x, z): the land itself where the chunk is loaded (under the trees - never a
        tree's crown or a roof, the top of the column), else the map's."""
        c = nav.nearest_ground(self.s.world, x, z, None, radius=0)
        if c is not None:
            return c[1]
        return R.landmap(self.s.wm).surface(x, z)

    def _stand_spot(self, x, z, y_ref=None, radius=8, others=True):
        """Where someone of an expedition stands about (x, z), as a feet cell: the nearest place on the ground itself
        (nav.nearest_ground: never up in a tree's crown or on a trunk, in the water, under a roof or in a pit), outside
        every building, nobody standing there (others) - level with y_ref (the height the route or the map gives) rather
        than up a bank or down a gully.  None if there is none within radius (or the chunks there are not loaded yet)."""
        npcs = self.s.npcs
        reg = self.s.townreg

        def free(qx, qy, qz):
            e = reg.building_at(qx, qz)
            if e is not None and e.get("kind") not in OPEN_PLOTS:
                return False                          # (never in a building, on its roof or in its yard)
            return not (others and npcs.occupies(qx, qy, qz))
        return nav.nearest_ground(self.s.world, x, z, y_ref, radius=radius, free=free)

    def name_of(self, nid):
        return self.s.npcs.name_of(nid)

    def _log(self, ex, text):
        ex.setdefault("log", []).append([round(self.s.clock.t, 1), text])
        if len(ex["log"]) > 40:
            del ex["log"][:-40]

    # ================================================================== planning: when guilds send people out
    def _plan(self):
        now = self.s.clock.t
        hour = self.s.clock.hour
        busy = {}
        for ex in self.exps.values():
            busy[ex["town"]] = busy.get(ex["town"], 0) + 1
        tids = sorted(self.guilds)
        # (a world-wide pace: after a long jump of the clock every guild is due at once - they go out over a few hours)
        self.recent_launches = [t_ for t_ in self.recent_launches if 0.0 <= now - t_ < GAME_HOUR]
        pace = max(3, len(tids) // 12)
        if tids and len(self.recent_launches) < pace:
            for k in range(min(4, len(tids))):
                self.plan_cursor = (getattr(self, "plan_cursor", -1) + 1) % len(tids)
                tid = tids[self.plan_cursor]
                g = self.guilds[tid]
                t = self.s.town_by_id.get(tid)
                if not t or t.get("destroyed") or now < g.get("next_t", 0) or not 6.0 <= hour <= 14.5:
                    continue
                cap = 1 if t.get("type") in ("hamlet", "village", "farm", "fishing", "mining", "fortress", "monastery", "camp") else \
                    (2 if t.get("type") in ("town", "industrial") else 3)
                if busy.get(tid, 0) >= cap:
                    continue
                ex = self.launch(tid)
                g["next_t"] = now + self.rng.uniform(2.0, 4.5) * GAME_DAY if ex else now + 0.3 * GAME_DAY   # (home half the time)
                if ex:
                    self.recent_launches.append(now)
                    if len(self.recent_launches) >= pace:
                        break
        self._outings()
        self._work_parties()
        self._build_roads()
        self._raids_due()

    # -- goals ---------------------------------------------------------------------------------------------------
    def goals(self, tid):
        """What the guild of this town might go after, best first: [(score, goal)]."""
        t = self.s.town_by_id.get(tid)
        g = self._guild(tid)
        if not t:
            return []
        known = g["known"]
        taken = {(ex.get("goal") or {}).get("key") for ex in self.exps.values()}
        out = []
        wm = self.s.wm
        pois = {p["id"]: p for p in (getattr(wm, "pois", None) or [])}
        for rm in t.get("rumors", []) or []:
            if rm.get("poi"):
                p = pois.get(rm["poi"])
                key = "site:" + rm["poi"]
                if p is None or key in known or key in taken:
                    continue
                d = math.hypot(p["x"] - t["x"], p["z"] - t["z"])
                if d > MAX_TRIP:
                    continue
                out.append((1.0 + float(p.get("fame", 0.3)) * 0.5 - d / 1500.0,
                            {"type": "site", "key": key, "id": p["id"], "name": p.get("name") or "an old ruin", "x": p["x"], "z": p["z"],
                             "y": p.get("y", 64), "dir": rm.get("dir"), "dist": int(d), "src": "rumor", "text": rm.get("text")}))
            elif rm.get("hidden"):
                h = self.s.town_by_id.get(rm["hidden"])
                key = "town:" + rm["hidden"]
                if h is None or key in known or key in taken:
                    continue
                d = math.hypot(h["x"] - t["x"], h["z"] - t["z"])
                if d > MAX_TRIP:
                    continue
                out.append((1.15 - d / 1500.0, {"type": "hidden", "key": key, "id": h["id"], "name": "the people of the high valleys",
                                                "x": h["x"], "z": h["z"], "y": h.get("h", 64), "dir": rm.get("dir"), "dist": int(d),
                                                "src": "rumor", "text": rm.get("text")}))
        for ld in g.get("leads", []):
            if ld["key"] in known or ld["key"] in taken:
                continue
            d = math.hypot(ld["x"] - t["x"], ld["z"] - t["z"])
            if d > MAX_TRIP:
                continue
            kind = "hidden" if ld.get("kind") == "hidden_town" else ("site" if ld.get("kind") == "site" else "landmark")
            out.append((1.2 - d / 1500.0, {"type": kind, "key": ld["key"], "id": ld.get("id"), "name": ld.get("name", "a landmark"),
                                           "x": ld["x"], "z": ld["z"], "y": ld.get("y", 64), "dir": L.compass(ld["x"] - t["x"], ld["z"] - t["z"]),
                                           "dist": int(d), "src": "lead"}))
        # an unexplored direction: the sector the guild knows least, the trail field the faintest
        best = None
        size = self.s.wm.size
        for sec in range(8):
            ang = sec * math.pi / 4
            reach = g["explored"][sec] if sec < len(g["explored"]) else 0.0
            dist = min(560.0, max(220.0, reach + 240.0))
            x, z = t["x"] + math.cos(ang) * dist, t["z"] + math.sin(ang) * dist
            if not (40 < x < size - 40 and 40 < z < size - 40):
                continue
            lm = R.landmap(self.s.wm)
            ci = lm.nearest_land(lm.cell_of(x, z), reach=3)
            if ci is None:
                continue
            x, z = lm.center(ci)
            tr = sum(self.trail_at(t["x"] + math.cos(ang) * r, t["z"] + math.sin(ang) * r) for r in (60, 120, 180, 240))
            sc = 0.55 + (1.0 - min(1.0, reach / 600.0)) * 0.35 - min(0.4, tr * 0.15)
            key = "survey:%s:%d" % (tid, sec)
            if key in taken:
                continue
            if best is None or sc > best[0]:
                best = (sc, {"type": "survey", "key": key, "id": sec, "name": "the land to the %s" % L.DIRS8[sec], "x": x, "z": z,
                             "y": lm.info(ci).h, "dir": L.DIRS8[sec], "dist": int(math.hypot(x - t["x"], z - t["z"])), "src": "survey"})
        if best:
            out.append(best)
        out.sort(key=lambda e: -e[0])
        return out

    # -- forming an expedition -----------------------------------------------------------------------------------
    def launch(self, tid, goal=None, leader=None, members=None, kind="expedition", state=None):
        """Form an expedition of this town's guild (or an outing / work party): a leader, a goal, recruits.  Returns
        the expedition (preparing) or None."""
        self._sync_clock()
        t = self.s.town_by_id.get(tid)
        if not t or t.get("hidden"):
            return None
        g = self._guild(tid)
        if goal is None:
            gs = self.goals(tid)
            if not gs:
                return None
            goal = gs[0][1]
        if leader is None:
            cand = [nid for nid in g["members"] if self._free(nid)]
            if not cand:
                return None
            idx = self.s.npcs.index
            cand.sort(key=lambda nid: -(aptitude(idx[nid].get("tags", {}), {"courage": idx[nid].get("courage", 0.5)}, idx[nid].get("age", 30),
                                                 idx[nid].get("prof")) + (0.6 if idx[nid].get("prof") == "explorer" else 0.0)))
            leader = cand[0]
        elif not self._free(leader):
            return None
        eid = "e%d" % self.next_id
        self.next_id += 1
        lodge = self._lodge(tid)
        home = (lodge.get("outside") or lodge.get("door")) if lodge else None
        if not home:
            home = [t["x"], self._surface(t["x"], t["z"]), t["z"]]
        ex = {"id": eid, "kind": kind, "town": tid, "leader": leader, "members": [leader], "invited": {}, "goal": goal,
              "state": "preparing", "phase_t": self.s.clock.t, "t0": self.s.clock.t, "route": None, "ri": 1, "pos": self._pos_of(leader),
              "leg": "out", "plan": None, "supplies": {k: 0 for k in SUPPLY_KEYS}, "phone": None, "camp": None, "found": [],
              "reported": [], "walked": 0.0, "since_survey": 0.0, "since_cairn": 0.0, "since_res": 0.0, "travel_t": 0.0,
              "home": [round(home[0], 1), home[1], round(home[2], 1)], "lodge": lodge["key"] if lodge else None, "active": False,
              "away": False, "seed": hash64(self.s.seed, eid), "t_last": self.s.clock.t, "log": [], "prepared": False}
        self.exps[eid] = ex
        self.by_member[leader] = eid
        self.stats[{"expedition": "expeditions", "outing": "outings", "work": "work"}.get(kind, "expeditions")] += 1
        want = self._party_size(ex)
        for nid in (members or []):
            if nid != leader and self._free(nid):
                ex["members"].append(nid)
                self.by_member[nid] = eid
        if members is None and want > 1:
            self._recruit(ex, want - 1)
        if kind != "expedition":
            # an outing or a work party: no lodge to fetch packs from, they meet where the leader is and buy what they need
            ex["muster"] = [round(v, 1) for v in (ex["pos"] or ex["home"])]
            self._ensure_route(ex)
            self.plan_supplies(ex)
            self.gather_supplies(ex)
        self._log(ex, "%s plans to go to %s" % (self.name_of(leader), goal.get("name")))
        ln = self._npc(leader)
        if ln is not None:
            ln.mind.think(self.s.clock.t, "I'm going to lead an expedition to %s." % goal.get("name"))
            ln.mind.feel("hope", 0.3, None, "an expedition to %s" % goal.get("name"), None, self.s.clock.t)
        if state:
            self.force_state(ex, state)
        return ex

    def _party_size(self, ex):
        if ex["kind"] == "outing":
            return 1 + (1 if self.rng.random() < 0.4 else 0)
        if ex["kind"] == "work":
            return 2
        d = (ex.get("goal") or {}).get("dist", 300)
        sm = self._sm(ex["leader"]) or {}
        social = sm.get("tags", {}).get("outgoing", 0)
        base = 2 if d < 320 else (3 if d < 620 else 4)
        if social > 0.5:
            base += 1
        r = random.Random(ex["seed"])
        return max(2, min(5, base + (1 if r.random() < 0.3 else 0)))

    # -- recruiting -------------------------------------------------------------------------------------------------
    def willing(self, nid, leader, ex):
        """How much someone wants to come along: liking and trust for whoever asks, curiosity and a taste for adventure,
        and time to spare (no work that day, no small children at home)."""
        sm = self._sm(nid) or {}
        n = self._npc(nid)
        tags = n.tags if n is not None else sm.get("tags", {})
        if n is not None:
            r = n.mind.rel.get(leader) or {}
            like, trust = r.get("like", 0.0), r.get("trust", 0.3)
        else:
            rel = (sm.get("rel") or {}).get(leader)
            like = rel[0] if rel else 0.0
            trust = 0.3 + max(0.0, like) * 0.4
        w = like * 0.55 + trust * 0.3 + tags.get("curious", 0) * 0.3 + tags.get("adventurous", 0) * 0.35 - tags.get("anxious", 0) * 0.3 \
            - tags.get("lazy", 0) * 0.15 + sm.get("courage", 0.5) * 0.15
        if self.is_explorer(nid):
            w += 0.55
        if sm.get("job") and not self.is_explorer(nid):
            w -= 0.25                                   # work to go to: it would have to wait
        kids = [k for k in sm.get("kin", []) if (self._sm(k) or {}).get("age", 30) < 10]
        if kids:
            w -= 0.35
        if sm.get("partner") == leader:
            w += 0.3
        return w

    def _recruit(self, ex, k):
        """Ask fellow explorers first, then the leader's friends; each says yes or no for their own reasons."""
        leader = ex["leader"]
        tid = ex["town"]
        g = self._guild(tid)
        cand = []
        for nid in g["members"]:
            if nid != leader and self._free(nid):
                cand.append(nid)
        ln = self._npc(leader)
        sm = self._sm(leader) or {}
        friends = []
        if ln is not None:
            for oid, r in ln.mind.rel.items():
                if r.get("like", 0) > 0.25 and oid in self.s.npcs.index:
                    friends.append(oid)
        else:
            for oid, v in (sm.get("rel") or {}).items():
                if v and v[0] > 0.25:
                    friends.append(oid)
        for oid in friends:
            o = self._sm(oid) or {}
            if o.get("town") == tid and oid not in cand and self._free(oid) and o.get("age", 0) >= 18:
                cand.append(oid)
        r = random.Random(hash64(ex["seed"], "recruit"))
        scored = sorted(((self.willing(nid, leader, ex), nid) for nid in cand), reverse=True)
        for w, nid in scored:
            if len(ex["members"]) - 1 >= k:
                break
            roll = r.random()
            yes = w > 0.25 and roll < clamp(0.25 + w * 0.6)
            ex["invited"][nid] = {"t": round(self.s.clock.t, 1), "ans": "yes" if yes else "no", "w": round(w, 2)}
            if yes:
                ex["members"].append(nid)
                self.by_member[nid] = ex["id"]
                self._log(ex, "%s agreed to come" % self.name_of(nid))
                o = self._npc(nid)
                if o is not None:
                    o.mind.adjust(leader, like=0.04, trust=0.03)
                    o.mind.feel("curiosity", 0.25, leader, "an expedition to %s" % ex["goal"].get("name"), None, self.s.clock.t)
            else:
                self._log(ex, "%s said no" % self.name_of(nid))
        return ex["members"]

    # -- supplies -----------------------------------------------------------------------------------------------------
    def plan_supplies(self, ex):
        """How much to take, from the route out and back and the days and nights it will take."""
        lm = R.landmap(self.s.wm)
        route = ex.get("route")
        if route and route.get("pts"):
            out_t = R.walk_time(lm, route["pts"], WALK)
        else:
            g = ex["goal"]
            out_t = math.hypot(g["x"] - ex["home"][0], g["z"] - ex["home"][2]) * 1.3 / WALK
        stay = EXPLORE_FOR if ex["kind"] != "work" else WORK_FOR
        total = out_t * 2.0 + stay
        rests = total / REST_EVERY * REST_FOR
        day_len = (DUSK - DAWN) * GAME_HOUR
        days = (total + rests) / day_len
        nights = int(math.ceil(days - 0.35)) if days > 0.35 else 0
        m = len(ex["members"])
        plan = {"days": round(days, 2), "nights": nights, "ration": int(math.ceil(days * 2.3 * m)) + m,
                "water_flask": int(math.ceil(days * 2.0 * m)) + m, "bedroll": m if nights > 0 else 0, "torch": nights * 2 + (1 if nights else 0),
                "bandage": max(1, m // 2)}
        if ex["kind"] == "outing":
            plan.update({"ration": m, "water_flask": m, "bedroll": 0, "torch": 0, "bandage": 0})
        ex["plan"] = plan
        return plan

    def gather_supplies(self, ex, chest_items=None):
        """Fill the expedition's packs: what the leader took from the lodge's supply chests (chest_items), then the lodge
        store (paid for by the members), then the town's shops for food and water (also paid).  Missing bedrolls mean
        sleeping by the fire on the ground; missing food means a shorter trip."""
        plan = ex.get("plan") or self.plan_supplies(ex)
        sup = ex["supplies"]
        for k, n in (chest_items or {}).items():
            sup[k] = sup.get(k, 0) + n
        econ = self.s.economy
        lodge = ex.get("lodge")
        st = econ.store(lodge) if lodge and ex["kind"] == "expedition" else None
        payers = list(ex["members"])
        share = 0.0 if ex["kind"] == "outing" else 0.75          # (the town pays for its explorers and its work parties)
        for k in SUPPLY_KEYS:
            need = plan.get(k, 0) - sup.get(k, 0)
            if need <= 0:
                continue
            key = ITEM_OF[k]
            if st is not None:
                for inst in list(st["inv"]):
                    if need <= 0:
                        break
                    if inst["k"] != key:
                        continue
                    take = min(need, inst["n"])
                    price = econ.price(st["tid"], dict(inst, n=1)) * take
                    if not self._pay(payers, price, st, ex["town"], share):
                        break
                    inst["n"] -= take
                    if inst["n"] <= 0:
                        st["inv"].remove(inst)
                    sup[k] = sup.get(k, 0) + take
                    need -= take
            if need > 0 and k in ("ration", "water_flask"):
                # bought at the town's shops (bread, cheese, flasks of water): from the town's stock of food
                ts = self.s.townreg.state.get(ex["town"])
                cost = need * (0.8 if k == "water_flask" else 2.5)
                if ts and ts["stock"].get("food", 0) > need * 0.2 and self._pay(payers, cost, None, ex["town"], share):
                    ts["stock"]["food"] = max(0.0, ts["stock"]["food"] - need * 0.2)
                    ts["treasury"] = ts.get("treasury", 0) + cost * 0.08
                    sup[k] = sup.get(k, 0) + need
        tech = (self.s.town_by_id.get(ex["town"]) or {}).get("tech", 0.3)
        if tech >= PHONE_TECH:
            for nid in ex["members"]:
                if self._carries(nid, "smartphone"):
                    ex["phone"] = nid
                    break
            if ex["phone"] is None and tech >= 0.8 and ex["kind"] == "expedition":
                ex["phone"] = ex["leader"]              # the lodge lends its pocket telephone
                ex["phone_lent"] = True
        ex["prepared"] = True
        return sup

    def _pay(self, payers, amount, store, tid=None, share=0.0):
        """Pay for supplies: the town's treasury carries `share` of it (a town funds its lodge's expeditions and its
        work parties), the members the rest - none of them more than a third of what they have.  False if it can't
        be afforded."""
        idx = self.s.npcs.index
        ts = self.s.townreg.state.get(tid) if tid else None
        town_part = 0.0
        if ts is not None and share > 0:
            town_part = max(0.0, min(amount * share, ts.get("treasury", 0.0) - 50.0))
        rest = amount - town_part
        caps = {}
        for nid in payers:
            n = self._npc(nid)
            caps[nid] = (n.wallet if n is not None else idx.get(nid, {}).get("wallet", 0.0)) / 3.0
        if sum(caps.values()) + 1e-6 < rest:
            return False
        if town_part > 0:
            ts["treasury"] = round(ts["treasury"] - town_part, 2)
        left = rest
        for nid in payers:
            if left <= 1e-6:
                break
            take = min(caps[nid], left)
            if take > 0:
                self.s.npcs.add_money(nid, -take)
                left -= take
        if store is not None:
            store["cash"] += amount
            store["sold"] = store.get("sold", 0) + 1
        return True

    def _carries(self, nid, key):
        n = self._npc(nid)
        if n is not None:
            return n.inv.count(key) > 0
        d = self.s.npcs.load_record(nid) or {}
        inv = d.get("inv") or {}
        return any(it and it.get("k") == key for it in (inv.get("slots") or []))

    def take_from_chest(self, ex, anchor, n):
        """The leader at a supply chest of the lodge: takes what the plan calls for into their own pack (real items
        from the chest; the chest is stocked the first time anyone opens it).  Returns {supply: count}."""
        plan = ex.get("plan") or self.plan_supplies(ex)
        p = anchor["p"]
        tile = self.s.interact._container(int(p[0]), int(p[1]), int(p[2]))
        got = {}
        if tile is None:
            return got
        inv = tile.get("inv") or []
        for k in SUPPLY_KEYS:
            need = plan.get(k, 0) - ex["supplies"].get(k, 0) - got.get(k, 0)
            key = ITEM_OF[k]
            for i, it in enumerate(inv):
                if need <= 0:
                    break
                if it and it.get("k") == key:
                    take = min(need, it["n"])
                    it["n"] -= take
                    if it["n"] <= 0:
                        inv[i] = None
                    got[k] = got.get(k, 0) + take
                    need -= take
        if got:
            self.s.world.set_tile(int(p[0]), int(p[1]), int(p[2]), tile)
            self.s.npcs.hear_noise((p[0] + 0.5, p[1] + 0.5, p[2] + 0.5), 0.15, "rummage", n.id)
        return got

    def supply_anchor(self, ex):
        lodge = self.s.townreg.by_key.get(ex.get("lodge")) if ex.get("lodge") else None
        if lodge is None:
            return None
        for a in lodge.get("anchors", []):
            if a.get("supplies") and a.get("s"):
                return a
        return None

    # ================================================================== the state machine
    def force_state(self, ex, state):
        """Move an expedition straight to a state (tests, the admin): what that state needs is set up as it would be."""
        self._sync_clock()
        if ex["state"] == "preparing" and state != "preparing":
            if not ex.get("prepared"):
                self._ensure_route(ex)
                self.plan_supplies(ex)
                self.gather_supplies(ex)
        if state in AWAY and not ex.get("away"):
            self._set_off(ex)
        if state == "camping" and not ex.get("camp"):
            ex["camp"] = {"pos": list(ex["pos"]), "placed": False, "t": self.s.clock.t}
        if state == "returning":
            ex["leg"] = "back"
            self._route_home(ex)
        self._set_state(ex, state)

    def _set_state(self, ex, state):
        if ex["state"] == state:
            return
        old = ex["state"]
        ex["state"] = state
        ex["phase_t"] = self.s.clock.t
        self._log(ex, "%s -> %s" % (old, state))
        for nid in ex["members"]:
            n = self._npc(nid)
            if n is not None:
                br = self.s.npcs.brains.get(nid)
                if br is not None:
                    br.interrupt = br.interrupt or "expedition"
                n.next_think = min(getattr(n, "next_think", 0.0), self.s.clock.t + 0.2)
        if state == "camping":
            self.stats["camps"] += 1

    def _ensure_route(self, ex):
        if ex.get("route") and ex["route"].get("pts"):
            return ex["route"]
        lm = R.landmap(self.s.wm)
        g = ex["goal"]
        start = ex["pos"] or ex["home"]
        mode = "avoid" if g.get("type") == "survey" else "follow"
        near = 10.0 if g.get("type") in ("site", "landmark", "resource") else (40.0 if g.get("type") == "hidden" else 0.0)
        route = R.plan_route(lm, (start[0], start[2]), (g["x"], g["z"]), max_nodes=12000, near=near, trail=self.trail_at, trail_mode=mode,
                             now=self.s.clock.t)
        if route is None:
            route = {"pts": [[start[0], start[1], start[2], ""], [g["x"], lm.surface(g["x"], g["z"]), g["z"], ""]], "len":
                     math.hypot(g["x"] - start[0], g["z"] - start[2]), "partial": True, "crossings": []}
        ex["route"] = route
        ex["ri"] = 1
        return route

    def _route_home(self, ex):
        lm = R.landmap(self.s.wm)
        start = ex["pos"]
        home = ex["home"]
        route = R.plan_route(lm, (start[0], start[2]), (home[0], home[2]), max_nodes=12000, trail=self.trail_at, trail_mode="follow",
                             now=self.s.clock.t)
        if route is None:
            route = {"pts": [[start[0], start[1], start[2], ""], [home[0], home[1], home[2], ""]], "len": math.hypot(home[0] - start[0],
                     home[2] - start[2]), "partial": True, "crossings": []}
        ex["route"] = route
        ex["ri"] = 1
        return route

    def _set_off(self, ex):
        """They leave town: from now on the expedition owns them (the town's background life leaves them alone)."""
        if not ex.get("route"):
            self._ensure_route(ex)
        if ex.get("plan") is None:
            self.plan_supplies(ex)
        if not ex.get("prepared"):
            self.gather_supplies(ex)
        ex["away"] = True
        ex["t_depart"] = self.s.clock.t
        ex["t_last"] = self.s.clock.t
        if not ex.get("pos"):
            ex["pos"] = list(ex["home"])
        for nid in ex["members"]:
            sm = self._sm(nid)
            if sm is None:
                continue
            sm["exp"] = ex["id"]
            sm["loc"] = {"kind": "travel", "key": None}
            sm["travel"] = {"exp": ex["id"]}
            n = self._npc(nid)
            if n is not None:
                n.d["exp"] = ex["id"]
        ex["active"] = any(nid in self.s.npcs.active for nid in ex["members"])
        if ex["active"]:
            self._hand_out(ex)
        self._log(ex, "set off for %s" % ex["goal"].get("name"))

    def _update(self, ex):
        """Every half second: the active side of an expedition, and state changes that need no walking."""
        now = self.s.clock.t
        npcs = self.s.npcs
        st = ex["state"]
        # members who died, vanished, were taken (a capsule, a chain, shut in) or went off with the player leave the
        # expedition; a new leader steps up
        party = self.s.player.party
        for nid in list(ex["members"]):
            sm = self._sm(nid)
            if sm is None or not sm.get("alive"):
                self._drop_member(ex, nid, "died" if sm else "gone")
            elif sm.get("state") == "capsule" or sm.get("pinned") or sm.get("party") or nid in party:
                self._drop_member(ex, nid, "taken" if not (sm.get("party") or nid in party) else "joined the player")
            else:
                n = self._npc(nid)
                if n is not None and (n.d.get("collar") or n.d.get("party")):
                    self._drop_member(ex, nid, "taken" if n.d.get("collar") else "joined the player")
        if not ex["members"]:
            self._finish(ex, ok=False)
            return
        if st == "preparing":
            self._update_preparing(ex, now)
            return
        if st == "departing":
            self._update_departing(ex, now)
            return
        if st == "reporting":
            self._update_reporting(ex, now)
            return
        if st == "done":
            self._finish(ex, ok=True)
            return
        if not ex.get("away"):
            return
        leader = self._npc(ex["leader"])
        if ex.get("active"):
            if leader is None:
                self._dematerialize(ex)
                return
            ex["pos"] = [round(leader.pos[0], 2), round(leader.pos[1], 2), round(leader.pos[2], 2)]
            ex["t_last"] = now                    # (they walk for themselves: a save and reload takes the journey up from here)
            for nid in ex["members"]:
                if nid != ex["leader"] and nid not in npcs.active:
                    self._activate_member(ex, nid, near=leader.pos)
            self._active_tick(ex, now, leader)
        else:
            self._maybe_materialize(ex)

    # -- preparing and departing -------------------------------------------------------------------------------------
    def _update_preparing(self, ex, now):
        ln = self._npc(ex["leader"])
        if ex.get("route") is None:
            self._ensure_route(ex)
            self.plan_supplies(ex)
        if ln is None:
            # nobody near: the preparations take their time, then they go
            if now - ex["phase_t"] > 0.5 * GAME_HOUR:
                if not ex.get("prepared"):
                    self.gather_supplies(ex)
                self._set_state(ex, "departing")
            return
        # the leader is in the world: they fetch the supplies themselves (ai/journey.py PrepareSupplies) and ask
        # people in person - or, if that can't be done, buy at the lodge after a while
        if ex.get("prepared") or now - ex["phase_t"] > 3.0 * GAME_HOUR:
            if not ex.get("prepared"):
                self.gather_supplies(ex)
            self._set_state(ex, "departing")

    def muster_point(self, ex):
        h = ex.get("muster") or ex["home"]
        return [int(math.floor(h[0])), int(math.floor(h[1])), int(math.floor(h[2]))]

    def _update_departing(self, ex, now):
        mp = self.muster_point(ex)
        present = 0
        active = 0
        for nid in ex["members"]:
            n = self._npc(nid)
            if n is None:
                present += 1                          # (not in the world: they meet up on their own)
                continue
            active += 1
            if math.hypot(n.pos[0] - mp[0] - 0.5, n.pos[2] - mp[2] - 0.5) < 7.0:
                present += 1
        if present >= len(ex["members"]) or now - ex["phase_t"] > 1.2 * GAME_HOUR or active == 0:
            if active == 0:
                ex["pos"] = [mp[0] + 0.5, mp[1], mp[2] + 0.5]
            else:
                ln = self._npc(ex["leader"])
                if ln is not None:
                    ex["pos"] = list(ln.pos)
            self._set_off(ex)
            self._set_state(ex, "travelling")
            ln = self._npc(ex["leader"])
            if ln is not None:
                self.s.npcs.say(ln, random.Random(ex["seed"]).choice(["Right - let's be off.", "Everyone ready? Then we go.",
                                                                      "%s, here we come." % ex["goal"].get("name", "Onward").capitalize()]))

    def _update_reporting(self, ex, now):
        ln = self._npc(ex["leader"])
        if ln is None or now - ex["phase_t"] > 1.5 * GAME_HOUR:
            self.report(ex, by_phone=False)
            self._set_state(ex, "done")

    # -- the active journey -------------------------------------------------------------------------------------------
    def _active_tick(self, ex, now, leader):
        st = ex["state"]
        dark = is_dark(now)
        # chunks ahead of the leader (as the player's client asks for them): the next waypoints and around them
        self.request_ahead(ex, leader)
        if st in ("travelling", "returning"):
            if ex.get("arrived"):
                ex.pop("arrived", None)
                self._arrive(ex)
                return
            if dark:
                self._make_camp(ex)
                return
            if ex.get("travel_t", 0.0) > REST_EVERY:
                ex["travel_t"] = 0.0
                self._set_state(ex, "resting")
                return
            self._watch(ex)
        elif st == "resting":
            if now - ex["phase_t"] > REST_FOR:
                self._set_state(ex, "returning" if ex["leg"] == "back" else "travelling")
        elif st == "camping":
            camp = ex.get("camp")
            if camp is not None and not camp.get("placed"):
                self.place_camp(ex)
            if is_day(now) and now - ex["phase_t"] > 2.0 * GAME_HOUR:
                self.break_camp(ex)
                self._set_state(ex, "returning" if ex["leg"] == "back" else "travelling")
        elif st == "exploring":
            if now - ex["phase_t"] > EXPLORE_FOR or (dark and now - ex["phase_t"] > 0.3 * GAME_HOUR):
                self._goal_done(ex)
        elif st == "working":
            if now - ex["phase_t"] > WORK_FOR or (dark and now - ex["phase_t"] > 0.5 * GAME_HOUR):
                self._goal_done(ex)
        # the trail: laid as they walk (sparse cells), and a cairn every so often
        self._trail_from(ex, leader.pos)

    def _trail_from(self, ex, pos):
        last = ex.get("last_pos")
        if last is not None:
            d = math.hypot(pos[0] - last[0], pos[2] - last[2])
            if d > 0.5:
                ex["walked"] = ex.get("walked", 0.0) + d
                ex["since_survey"] = ex.get("since_survey", 0.0) + d
                ex["since_cairn"] = ex.get("since_cairn", 0.0) + d
                ex["since_res"] = ex.get("since_res", 0.0) + d
                ex["travel_t"] = ex.get("travel_t", 0.0) + d / WALK
                if int(last[0]) // TRAIL_CELL != int(pos[0]) // TRAIL_CELL or int(last[2]) // TRAIL_CELL != int(pos[2]) // TRAIL_CELL:
                    self.deposit(pos[0], pos[2], 0.35)
                if ex["since_cairn"] >= CAIRN_EVERY and ex["state"] in ("travelling", "returning"):
                    if self.build_cairn(ex, pos):
                        ex["since_cairn"] = 0.0
        ex["last_pos"] = [pos[0], pos[1], pos[2]]

    def _watch(self, ex):
        """Looking over the land from the map as they go (the active members also use their own eyes: _look_over_land)."""
        if ex.get("since_survey", 0.0) >= SURVEY_EVERY:
            ex["since_survey"] = 0.0
            self.survey_from(ex)

    def request_ahead(self, ex, leader):
        route = ex.get("route") or {}
        pts = route.get("pts") or []
        w = self.s.world
        want = set()
        cx, cz = int(leader.pos[0]) >> 4, int(leader.pos[2]) >> 4
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                want.add((cx + dx, cz + dz))
        i = ex.get("ri", 1)
        for p in pts[i:i + 3]:
            px, pz = int(p[0]) >> 4, int(p[2]) >> 4
            for dx in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    want.add((px + dx, pz + dz))
        n = 0
        for key in want:
            if w.get_chunk(*key) is None:
                w.request(*key)
                n += 1
        return n

    def _arrive(self, ex):
        """The end of the route: the goal (explore it, or work there) or home (report)."""
        if ex["leg"] == "back":
            self._set_state(ex, "reporting")
            return
        g = ex["goal"]
        self.survey_from(ex, close=True)
        if ex["kind"] == "work":
            self._set_state(ex, "working")
        elif g.get("type") in ("site", "landmark", "hidden", "resource", "survey"):
            self._set_state(ex, "exploring")
        else:
            self._goal_done(ex)

    def _goal_done(self, ex):
        g = ex["goal"]
        if ex["kind"] == "work":
            self._work_yield(ex)
        elif g.get("type") == "hidden":
            for d in ex["found"]:
                if d["key"] == g.get("key"):
                    d["met"] = True
        elif g.get("type") == "landmark" and str(g.get("key") or "").startswith("peak:"):
            # a high peak someone saw from afar: they have been up there now - the guild hears of it with the rest (and
            # stops going after it), as nothing they could see from there would ever tell it so
            self.add_discovery(ex, {"key": g["key"], "kind": "landmark", "id": g.get("id"), "name": g.get("name") or "a high peak",
                                    "x": g["x"], "z": g["z"], "y": g.get("y")})
        ex["leg"] = "back"
        self._route_home(ex)
        self._set_state(ex, "returning")
        for nid in ex["members"]:
            n = self._npc(nid)
            if n is not None:
                n.mind.feel("pride", 0.25, None, "we made it to %s" % g.get("name"), None, self.s.clock.t)

    def _make_camp(self, ex):
        if ex.get("camp") is None:
            ex["camp"] = {"pos": list(ex["pos"]), "placed": False, "t": self.s.clock.t}
        self._set_state(ex, "camping")
        if ex.get("active"):
            self.place_camp(ex)

    # -- camps --------------------------------------------------------------------------------------------------------
    def place_camp(self, ex):
        """A campfire and a bedroll for everyone who carries one, really placed (the chunks there are loaded): on flat,
        dry, open ground near the leader, never inside a town's buildings."""
        camp = ex.get("camp")
        if camp is None or camp.get("placed"):
            return camp
        w = self.s.world
        ln = self._npc(ex["leader"])
        # (made where the leader stands, on the ground: the camp's place by the abstract journey is the map's height there,
        # which can be a bank or a roof away from it)
        base = list(ln.pos) if ln is not None else (camp.get("pos") or ex["pos"])
        bx, by, bz = int(math.floor(base[0])), int(math.floor(base[1] + 0.1)), int(math.floor(base[2]))
        if w.get_chunk(bx >> 4, bz >> 4) is None:
            w.request(bx >> 4, bz >> 4)
            return camp
        fire = None
        for r in range(0, 7):
            for dx in range(-r, r + 1):
                for dz in (-r, r) if abs(dx) != r else range(-r, r + 1):
                    c = self._camp_cell(bx + dx, by, bz + dz)
                    if c and self._ring_free(c) and not self._stood_on(c):
                        fire = c                            # (never where someone stands - the leader's own spot)
                        break
                if fire:
                    break
            if fire:
                break
        placed = []
        beds = []
        if fire:
            fid = B.CAMPFIRE
            w.set(fire[0], fire[1], fire[2], fid, 0, ("npc", ex["leader"]))
            placed.append([fire[0], fire[1], fire[2], fid])
            n_beds = min(len(ex["members"]), int(ex["supplies"].get("bedroll", 0)) + self._carried_count(ex, "bedroll"))
            # bedrolls lie around the fire, heads out, a step away from it
            spots = ((2, 0, 1), (-2, 0, 3), (0, 2, 2), (0, -2, 0), (2, 2, 1), (-2, -2, 3), (-2, 2, 3), (2, -2, 1))
            for (dx, dz, f) in spots:
                if len(beds) >= n_beds:
                    break
                fx, fz = fire[0] + dx, fire[2] + dz
                ddx, ddz = B.DIRS[f]
                hx, hz = fx + ddx, fz + ddz
                c1 = self._camp_cell(fx, fire[1], fz)
                c2 = self._camp_cell(hx, fire[1], hz)
                # (level with the fire or a step below it: in its light - never up on a bank above it)
                if not c1 or not c2 or c1[1] != c2[1] or not fire[1] - 1 <= c1[1] <= fire[1] \
                        or self.s.npcs.occupies(*c1) or self.s.npcs.occupies(*c2):
                    continue
                bid = B.BEDROLL
                w.set(c1[0], c1[1], c1[2], bid, f, ("npc", ex["leader"]))
                w.set(c2[0], c2[1], c2[2], bid, f | 4, ("npc", ex["leader"]))
                placed.append([c1[0], c1[1], c1[2], bid])
                placed.append([c2[0], c2[1], c2[2], bid])
                stand = nav.nearest_standable(w, c1[0] - ddx, c1[1], c1[2] - ddz, 1)
                beds.append({"k": "bed", "p": [c2[0], c2[1], c2[2]], "ft": [c1[0], c1[1], c1[2]], "f": f,
                             "s": list(stand) if stand else [c1[0], c1[1], c1[2]], "camp": ex["id"]})
        camp.update({"placed": bool(fire), "fire": list(fire) if fire else None, "beds": beds, "blocks": placed,
                     "pos": list(fire) if fire else camp.get("pos")})
        if fire:
            self._log(ex, "made camp")
        return camp

    def _camp_cell(self, x, y, z):
        w = self.s.world
        for yy in (y, y + 1, y - 1, y + 2, y - 2):
            ok = nav.node_ok(w, x, yy, z)
            if not ok or ok[1] < nav.STAND_H:
                continue
            below = w.get(x, yy - 1, z)
            here = w.get(x, yy, z)
            if below is None or not below or not B.SOLID[below] or B.IS_LIQUID[below] or B.SHAPE[below] != "cube" \
                    or B.IS_LEAVES[below] or "log" in B.BLOCKS[below]["tags"]:
                continue                                    # (never up in a tree's crown or on a stump)
            if here not in (0,) and not (here and B.REPLACEABLE[here]):
                continue
            if self.s.townreg.building_at(x, z) is not None:
                continue
            return (x, yy, z)
        return None

    def _stood_on(self, c):
        """Someone - a person in the world or the player - stands in cell c (no campfire there)."""
        p = self.s.player.pos
        if abs(p[0] - (c[0] + 0.5)) < 0.8 and abs(p[2] - (c[2] + 0.5)) < 0.8 and p[1] - 0.1 < c[1] + 1 and p[1] + 1.8 > c[1]:
            return True
        return self.s.npcs.occupies(*c)

    def _ring_free(self, c):
        w = self.s.world
        ok = 0
        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            if self._camp_cell(c[0] + dx, c[1], c[2] + dz):
                ok += 1
        return ok >= 3

    def _carried_count(self, ex, k):
        key = ITEM_OF[k]
        tot = 0
        for nid in ex["members"]:
            n = self._npc(nid)
            if n is not None:
                tot += n.inv.count(key, lambda it: it.get("xp") == ex["id"])
        return tot

    def camp_bed(self, n):
        """The bedroll laid out for this person at their expedition's camp (an anchor like a bed's), or None."""
        ex = self.expedition_of(n.id)
        camp = (ex or {}).get("camp") or {}
        beds = camp.get("beds") or []
        if not beds:
            return None
        k = ex["members"].index(n.id) if n.id in ex["members"] else 0
        return beds[k] if k < len(beds) else None

    def break_camp(self, ex):
        """Pack up: bedrolls rolled up, the fire put out (taken away if loaded, else when its chunk is next loaded)."""
        camp = ex.get("camp")
        if not camp:
            return
        w = self.s.world
        for (x, y, z, bid) in camp.get("blocks") or []:
            cur = w.get(x, y, z)
            if cur is None:
                self.pending_clear.append([x, y, z, bid])
            elif cur == bid:
                w.set(x, y, z, 0, 0, ("npc", ex["leader"]))
        for nid in ex["members"]:
            n = self._npc(nid)
            if n is not None and n.sleeping:
                br = self.s.npcs.brains.get(nid)
                if br is not None and br.current is not None:
                    br.finish(self.s.npcs, interrupted=True)
        ex["camp"] = None
        ex["travel_t"] = 0.0

    # -- cairns ---------------------------------------------------------------------------------------------------------
    def build_cairn(self, ex, pos):
        w = self.s.world
        x, z = int(math.floor(pos[0])), int(math.floor(pos[2]))
        y = int(math.floor(pos[1]))
        for dx, dz in ((2, 0), (-2, 0), (0, 2), (0, -2), (2, 2), (-2, -2)):
            c = self._camp_cell(x + dx, y, z + dz)
            if c and not self.s.npcs.occupies(*c):
                w.set(c[0], c[1], c[2], B.CAIRN, 0, ("npc", ex["leader"]))
                ex.setdefault("cairns", []).append(list(c))
                self.stats["cairns"] += 1
                return c
        return None

    # -- what they see ------------------------------------------------------------------------------------------------
    def survey_from(self, ex, close=False):
        """Look over the land from where the expedition is (the map alone): landmarks not yet known to the guild, and
        resource regions in sight."""
        pos = ex.get("pos")
        if not pos:
            return []
        g = self._guild(ex["town"])
        lm = R.landmap(self.s.wm)
        eye = max(pos[1] + 1.6, L.ground(lm, pos[0], pos[2]) + 1.6)
        out = []
        for m, d, word in L.survey(self.s, pos[0], pos[2], eye_y=eye, daylight=1.0, kinds=("site", "town", "hidden_town"),
                                   max_range=520.0 if not close else 600.0):
            out.append(self.note(ex, m, d, word))
        if ex.get("since_res", 0.0) >= 110.0 or close:
            ex["since_res"] = 0.0
            if sum(1 for f in ex["found"] if f["kind"] == "resource") < 3:
                for reg in L.resource_regions(self.s, pos[0], pos[2], radius=170.0, eye_y=eye):
                    key = "res:%s:%d,%d" % (reg["kind"], int(reg["x"]) // 64, int(reg["z"]) // 64)
                    near_known = any(k.startswith("res:%s:" % reg["kind"]) and math.hypot(v.get("x", 0) - reg["x"], v.get("z", 0) - reg["z"]) < 180
                                     for k, v in g["known"].items())
                    near_found = any(f["kind"] == "resource" and f.get("res") == reg["kind"] and math.hypot(f["x"] - reg["x"], f["z"] - reg["z"]) < 180
                                     for f in ex["found"])
                    if near_known or near_found:
                        continue
                    t = self.s.town_by_id.get(ex["town"])
                    if t and math.hypot(reg["x"] - t["x"], reg["z"] - t["z"]) < t.get("r", 40) + 60:
                        continue                      # (the town knows its own fields and woods)
                    out.append(self.add_discovery(ex, {"key": key, "kind": "resource", "res": reg["kind"], "name": L.RES_WORDS[reg["kind"]],
                                                       "x": reg["x"], "z": reg["z"], "y": reg["y"], "biome": reg["biome"], "rich": reg["rich"]}))
                    if sum(1 for f in ex["found"] if f["kind"] == "resource") >= 3:
                        break
        return [o for o in out if o]

    def note(self, ex, m, d, word):
        """A landmark in sight: a discovery if the guild doesn't know it."""
        g = self._guild(ex["town"])
        k = m["kind"]
        if k == "town":
            if m["id"] == ex["town"]:
                return None
            t = self.s.town_by_id.get(m["id"])
            own = self.s.town_by_id.get(ex["town"]) or {}
            if t is None or (t.get("civ") and t.get("civ") == own.get("civ")):
                return None                            # their own people's towns are no news
            kind = "town"
        elif k == "hidden_town":
            kind = "hidden_town"
        elif k == "site":
            kind = "site"
        else:
            return None
        if m["key"] in g["known"]:
            return None
        return self.add_discovery(ex, {"key": m["key"], "kind": kind, "id": m.get("id"), "name": m["name"], "x": m["x"], "z": m["z"],
                                       "y": m["y"], "d": int(d), "dir": word})

    def add_discovery(self, ex, disc):
        if any(f["key"] == disc["key"] for f in ex["found"]):
            return None
        disc = dict(disc)
        disc["t"] = round(self.s.clock.t, 1)
        disc["by"] = ex["id"]
        disc["at"] = [round(v, 1) for v in (ex.get("pos") or ex["home"])]
        ex["found"].append(disc)
        self.stats["discoveries"] += 1
        self._log(ex, "saw %s" % disc["name"])
        now = self.s.clock.t
        for nid in ex["members"]:
            n = self._npc(nid)
            if n is not None:
                n.mind.feel("joy", 0.2, None, "we found %s" % disc["name"], None, now)
                n.mind.feel("curiosity", 0.2, None, disc["name"], None, now)
                n.mind.remember(now, "discovered", "on our expedition we found %s" % disc["name"], None,
                                [int(disc["x"]), int(disc.get("y", 64)), int(disc["z"])], 0.55, 0.7,
                                tags=["expedition", "discovery", disc["kind"], str(disc.get("id") or disc.get("res") or "")])
        if ex.get("phone") and self._phone_works(ex):
            self.call_home(ex, disc)
        return disc

    def _phone_works(self, ex):
        nid = ex.get("phone")
        if not nid or nid not in ex["members"]:
            return False
        if ex.get("phone_lent"):
            return True
        n = self._npc(nid)
        if n is not None:
            return n.inv.count("smartphone") > 0
        return True

    def call_home(self, ex, disc):
        """Whoever carries the pocket telephone calls the lodge: the town knows at once."""
        nid = ex["phone"]
        n = self._npc(nid)
        if n is not None:
            n.anim = "phone"
            self.s.npcs.say(n, "Hello? It's %s - tell the lodge: we've found %s!" % (n.d["first"], disc["name"]))
        self.stats["phone"] += 1
        self.deliver(ex, disc, how="phone")

    # ================================================================== reporting and what comes of it
    def report(self, ex, by_phone=False):
        """Back home: everything the guild doesn't know yet is told - only now does the town know.  (What another party of
        the town brought home first is old news: not told twice.)  Returns what was new to the guild."""
        g = self._guild(ex["town"])
        left = [d for d in ex["found"] if d["key"] not in ex["reported"]]
        new = [d for d in left if d["key"] not in g["known"]]
        for d in left:
            self.deliver(ex, d, how="phone" if by_phone else "report")
        g["trips"] = g.get("trips", 0) + 1
        self.stats["reports"] += 1
        ln = self._npc(ex["leader"])
        if ln is not None:
            if new:
                self.s.npcs.say(ln, "We're back - and we found %s." % (new[0]["name"] if len(new) == 1 else "%d things worth the trip" % len(new)))
            else:
                self.s.npcs.say(ln, "We're back. Nothing new out there this time, but the land's mapped.")
        return new

    def deliver(self, ex, disc, how="report"):
        """A discovery reaches the town: the guild's knowledge, the chronicle, the news - and what follows from it.  Once:
        what the guild already knows (another party of the town brought it home first, or telephoned it in) is not told
        again - not in the chronicle, the news or the guild's reports."""
        if disc["key"] in ex["reported"]:
            return
        ex["reported"].append(disc["key"])
        tid = ex["town"]
        t = self.s.town_by_id.get(tid) or {}
        g = self._guild(tid)
        if disc["key"] in g["known"]:
            g["leads"] = [ld for ld in g.get("leads", []) if ld["key"] != disc["key"]]
            return
        g["known"][disc["key"]] = {"kind": disc["kind"], "name": disc["name"], "x": disc["x"], "z": disc["z"], "y": disc.get("y"),
                                   "t": round(self.s.clock.t, 1), "by": ex["leader"], "how": how, "id": disc.get("id"), "res": disc.get("res")}
        g["leads"] = [ld for ld in g.get("leads", []) if ld["key"] != disc["key"]]
        leader = self.name_of(ex["leader"])
        what = disc["name"]
        word = L.compass(disc["x"] - t.get("x", 0), disc["z"] - t.get("z", 0))
        dist = int(math.hypot(disc["x"] - t.get("x", 0), disc["z"] - t.get("z", 0)))
        hist = self.s.hist
        year = self.s.clock.year
        g.setdefault("reports", []).append({"t": round(self.s.clock.t, 1), "by": ex["leader"], "text": what, "how": how})
        if len(g["reports"]) > 60:
            del g["reports"][:-60]
        kind = disc["kind"]
        if kind == "hidden_town":
            ht = self.s.town_by_id.get(disc.get("id"))
            if ht is not None:
                self.s.discover_town(ht, leader + " of " + t.get("name", "a town"),
                                     "explorers of %s%s" % (t.get("name", "a town"), " - by telephone from the trail" if how == "phone" else ""))
                self._contact(ex, ht)
            return
        if kind == "site":
            hist.log(year, "exploration", "Explorers of %s led by %s found %s, %d paces to the %s." % (t.get("name", "a town"), leader, what,
                                                                                                    dist, word), towns=[tid], imp=2)
            self.s.director.post("Explorers from %s report %s %s - %s, to the %s." % (
                t.get("name", "a town"), "by telephone:" if how == "phone" else "on their return:", "they found" if how != "phone" else "they have found",
                what, word), "discovery", tid)
            self.plan_road(tid, disc)
        elif kind == "town":
            ot = self.s.town_by_id.get(disc.get("id"))
            hist.log(year, "exploration", "Explorers of %s led by %s reached %s." % (t.get("name", "a town"), leader, what), towns=[tid], imp=1)
            if ot is not None:
                self._contact(ex, ot)
                if not self._connected(tid, ot["id"]):
                    self.plan_road(tid, disc)          # (towns the road network already joins need no new road)
        elif kind == "resource":
            hist.log(year, "exploration", "Explorers of %s found %s %d paces to the %s." % (t.get("name", "a town"), what, dist, word),
                     towns=[tid], imp=1)
            self.s.director.post("%s's explorers found %s to the %s." % (t.get("name", "A town"), what, word), "discovery", tid)
            self.work_order(tid, disc)

    def _contact(self, ex, other):
        """Meeting another people: they know each other now; trade, envoys or a muster against them follow their stance."""
        hist = self.s.hist
        tid = ex["town"]
        t = self.s.town_by_id.get(tid) or {}
        ca, cb = hist.civ(t.get("civ")), hist.civ(other.get("civ"))
        if not ca or not cb or ca is cb:
            return None
        new = cb["id"] not in ca.get("known", [])
        if new:
            ca.setdefault("known", []).append(cb["id"])
            if ca["id"] not in cb.get("known", []):
                cb.setdefault("known", []).append(ca["id"])
        stance = hist.stance(ca["id"], cb["id"]) if hasattr(hist, "stance") else "neutral"
        ca.setdefault("stances", {})[cb["id"]] = stance
        cb.setdefault("stances", {})[ca["id"]] = hist.stance(cb["id"], ca["id"]) if hasattr(hist, "stance") else stance
        year = self.s.clock.year
        if not new:
            return stance
        if stance in ("allied", "friendly", "neutral"):
            rel = ca["relations"].get(cb["id"], 0.0)
            if stance == "neutral" and rel < 0.05:
                # envoys first: a neutral people is courted before goods change hands
                ca["relations"][cb["id"]] = clamp(rel + 0.18, -1, 1)
                cb["relations"][ca["id"]] = clamp(cb["relations"].get(ca["id"], 0.0) + 0.18, -1, 1)
                hist.log(year, "diplomacy", "Envoys of %s reach %s for the first time." % (ca["name"], cb["name"]), [ca["id"], cb["id"]],
                         [tid, other["id"]], imp=2)
                self.s.director.post("Envoys from %s set out for %s, a people its explorers met." % (t.get("name", "a town"), other["name"]),
                                     "diplomacy", tid)
            self._trade_route(t, other, ca, cb)
        elif stance == "wary":
            ca["relations"][cb["id"]] = clamp(ca["relations"].get(cb["id"], 0.0) + 0.08, -1, 1)
            hist.log(year, "diplomacy", "%s sends cautious envoys to %s." % (ca["name"], cb["name"]), [ca["id"], cb["id"]], [tid], imp=1)
            self.s.director.post("%s's council sends cautious envoys to %s." % (t.get("name", "A town"), other["name"]), "diplomacy", tid)
        else:
            enemy = "a warband from %s" % cb["name"]
            due = self.s.clock.t + random.Random(hash64(ex["seed"], "raid")).uniform(0.4, 1.4) * GAME_DAY
            self.raids.append({"town": tid, "civ": cb["id"], "enemy": enemy, "due": round(due, 1)})
            ca.setdefault("intents", []).append({"kind": "invasion", "target": other["id"], "year": year})
            hist.log(year, "war", "%s learns of %s from its explorers and musters against them." % (ca["name"], cb["name"]),
                     [ca["id"], cb["id"]], [tid, other["id"]], imp=2)
            self.s.director.post("%s's explorers met %s - a hostile people. The guard is doubled." % (t.get("name", "A town"), cb["name"]),
                                 "raid", tid)
        return stance

    def _trade_route(self, t, other, ca, cb):
        hist = self.s.hist
        routes = getattr(hist, "trade_routes", None)
        if routes is None:
            return None
        for rt in routes:
            if {rt["a"], rt["b"]} == {t["id"], other["id"]}:
                return rt
        try:
            from ..world.history2 import GOODS, CULTURE_GOODS
        except Exception:
            GOODS, CULTURE_GOODS = {}, {}

        def goods(tt):
            return list(GOODS.get(tt.get("biome"), ["goods"])) + CULTURE_GOODS.get(tt.get("culture"), [])[:1]
        rt = {"a": t["id"], "b": other["id"], "civs": [ca["id"], cb["id"]], "kind": "explored", "goods_ab": goods(t), "goods_ba": goods(other),
              "dist": int(math.hypot(t["x"] - other["x"], t["z"] - other["z"])), "opened": self.s.clock.year}
        routes.append(rt)
        t.setdefault("trade", []).append(other["id"])
        other.setdefault("trade", []).append(t["id"])
        hist.log(self.s.clock.year, "trade", "A trade route opens between %s and %s, found by explorers." % (t["name"], other["name"]),
                 [ca["id"], cb["id"]], [t["id"], other["id"]], imp=2)
        self.s.director.post("Merchants of %s will carry %s to %s, a people met by its explorers." % (t["name"], rt["goods_ab"][0], other["name"]),
                             "trade", t["id"])
        self.stats["trade"] += 1
        return rt

    # -- follow-ups: work orders and roads -----------------------------------------------------------------------------
    def _connected(self, a, b, hops=3):
        """Are two towns joined by the road network (within a few roads)?"""
        adj = self.__dict__.get("_road_adj")
        if adj is None:
            adj = {}
            for rd in self.s.wm.roads:
                adj.setdefault(rd.get("a"), set()).add(rd.get("b"))
                adj.setdefault(rd.get("b"), set()).add(rd.get("a"))
            self._road_adj = adj
        frontier, seen = {a}, {a}
        for _ in range(hops):
            nxt = set()
            for x in frontier:
                for y in adj.get(x, ()):
                    if y == b:
                        return True
                    if y not in seen:
                        seen.add(y)
                        nxt.add(y)
            frontier = nxt
        return False

    def work_order(self, tid, disc):
        st = self.s.townreg.state.get(tid)
        if st is None:
            return None
        orders = st.setdefault("work_orders", [])
        for o in orders:
            if o.get("key") == disc["key"]:
                return o
        o = {"id": "wo%d" % (len(orders) + 1), "key": disc["key"], "kind": disc.get("res"), "x": disc["x"], "z": disc["z"],
             "y": disc.get("y", 64), "name": disc["name"], "trades": list(WORK_TRADES.get(disc.get("res"), ("laborer",))), "trips": 0,
             "max_trips": 3, "status": "open", "t": round(self.s.clock.t, 1), "yield": 0.0, "biome": disc.get("biome")}
        orders.append(o)
        return o

    def plan_road(self, tid, disc):
        """A road toward something found, planned over the land (ai/routes.py) for the town's builders.  Stored with the
        town ("road_plans") so construction can pick it up; built little by little and laid as path blocks where the
        chunks are loaded (and wherever they load later)."""
        t = self.s.town_by_id.get(tid)
        st = self.s.townreg.state.get(tid)
        if t is None or st is None:
            return None
        d = math.hypot(disc["x"] - t["x"], disc["z"] - t["z"])
        if d > 560.0 or d < t.get("r", 40) + 30:
            return None
        plans = st.setdefault("road_plans", [])
        for p in plans:
            if p.get("to") == disc["key"]:
                return p
        lm = R.landmap(self.s.wm)
        route = R.plan_route(lm, (t["x"], t["z"]), (disc["x"], disc["z"]), max_nodes=12000, near=12.0)
        if route is None or len(route["pts"]) < 2:
            return None
        tech = t.get("tech", 0.3)
        mat = next(m for m, lim in ROAD_MAT if tech >= lim)
        mat = "path" if mat == "asphalt" and tech < 0.9 else mat
        pts = [[p[0], p[2]] for p in route["pts"]]
        plan = {"id": "rp%s-%d" % (tid, len(plans) + 1), "to": disc["key"], "name": disc["name"], "pts": pts, "mat": mat, "w": 1,
                "len": route["len"], "built": 0.0, "status": "planned", "t": round(self.s.clock.t, 1), "skip": int(t.get("r", 40) * 0.9)}
        plans.append(plan)
        self.stats["roads"] += 1
        self.s.hist.log(self.s.clock.year, "construction", "%s plans a road to %s." % (t["name"], disc["name"]), towns=[tid], imp=1)
        return plan

    def _build_roads(self):
        """Builders at work on the planned roads: progress over time, path blocks laid where the chunks are loaded."""
        now = self.s.clock.t
        for tid, st in self.s.townreg.state.items():
            plans = st.get("road_plans")
            if not plans:
                continue
            last = st.get("road_t", now)
            gdt = max(0.0, now - last)
            st["road_t"] = now
            if gdt <= 0:
                continue
            builders = sum(1 for nid in self.s.npcs.by_town.get(tid, []) if (self.s.npcs.index.get(nid) or {}).get("prof") in
                           ("builder", "mason", "laborer", "carpenter") and (self.s.npcs.index.get(nid) or {}).get("alive"))
            rate = (12.0 + 6.0 * min(4, builders)) / GAME_HOUR          # blocks of road per game second
            for p in plans:
                if p.get("status") == "done":
                    continue
                before = p["built"]
                p["built"] = min(p["len"], p["built"] + rate * gdt)
                p["status"] = "building" if p["built"] < p["len"] else "done"
                self.lay_road(p, before, p["built"])
                if p["status"] == "done":
                    t = self.s.town_by_id.get(tid) or {}
                    self.s.director.post("The road from %s to %s is finished." % (t.get("name", "a town"), p["name"]), "construction", tid)
                break                               # one road at a time per town

    def _road_index(self, p):
        cells = self._road_cells.get(p["id"])
        if cells is not None:
            return cells
        cells = {}
        pts = p["pts"]
        dist = 0.0
        k = 0
        for i in range(len(pts) - 1):
            (ax, az), (bx, bz) = pts[i], pts[i + 1]
            L_ = math.hypot(bx - ax, bz - az)
            n = max(1, int(L_))
            for s in range(n):
                f = s / n
                x, z = int(math.floor(ax + (bx - ax) * f)), int(math.floor(az + (bz - az) * f))
                cells.setdefault((x >> 4, z >> 4), []).append((dist + L_ * f, x, z))
                k += 1
            dist += L_
        self._road_cells[p["id"]] = cells
        return cells

    def lay_road(self, p, d0, d1, chunk=None):
        """Lay path blocks along a planned road between distances d0 and d1 from the town (in loaded chunks only, or only in
        one chunk).  Natural ground becomes the road's material; plants on it are cleared; never inside a building, never
        over water.  Returns blocks laid."""
        w = self.s.world
        mat = B.bid(p.get("mat", "path")) if p.get("mat", "path") in B.BY_NAME else B.bid("path")
        cells = self._road_index(p)
        laid = 0
        skip = p.get("skip", 0)
        keys = [chunk] if chunk is not None else list(cells.keys())
        for key in keys:
            if w.get_chunk(*key) is None:
                continue
            for (dd, x, z) in cells.get(key, ()):
                if dd < d0 or dd >= d1 or dd < skip:
                    continue
                top = w.surface_y(x, z)
                if top is None or top <= 1 or top >= 250:
                    continue
                y = top
                bid = w.get(x, y, z)
                if bid in PLANTS and bid:
                    w.set(x, y, z, 0, 0, ("construction", p["id"]))
                    y -= 1
                    bid = w.get(x, y, z)
                if bid not in NATURAL_GROUND or self.s.townreg.building_at(x, z) is not None:
                    continue
                above = w.get(x, y + 1, z)
                if above and B.SOLID[above]:
                    continue
                w.set(x, y, z, mat, 0, ("construction", p["id"]))
                laid += 1
        self.stats["road_blocks"] += laid
        return laid

    def _on_chunk(self, ch):
        """A chunk arrived: roads built while it was away are laid, and camps packed up meanwhile are cleared."""
        if not self.enabled:
            return
        key = (ch.cx, ch.cz)
        if self.pending_clear:
            w = self.s.world
            keep = []
            for (x, y, z, bid) in self.pending_clear:
                if (x >> 4, z >> 4) == key:
                    if w.get(x, y, z) == bid:
                        w.set(x, y, z, 0, 0, ("camp", None))
                else:
                    keep.append([x, y, z, bid])
            self.pending_clear = keep
        for tid, st in self.s.townreg.state.items():
            for p in st.get("road_plans") or ():
                if p.get("built", 0) > 0 and key in self._road_index(p):
                    self.lay_road(p, 0.0, p["built"], chunk=key)

    # -- work parties: the town's gatherers go to a site its explorers found -------------------------------------------
    def _work_parties(self):
        now = self.s.clock.t
        if not 6.5 <= self.s.clock.hour <= 12.0:
            return
        for tid, st in self.s.townreg.state.items():
            for o in st.get("work_orders") or ():
                if o.get("status") != "open" or now < o.get("next_t", 0):
                    continue
                if any(ex.get("order") == o["id"] and ex["town"] == tid for ex in self.exps.values()):
                    continue
                idx = self.s.npcs.index
                workers = [nid for nid in self.s.npcs.by_town.get(tid, []) if self._free(nid) and idx[nid].get("age", 0) >= 18
                           and idx[nid].get("prof") in o.get("trades", ())]
                if not workers:
                    workers = [nid for nid in self.s.npcs.by_town.get(tid, []) if self._free(nid) and idx[nid].get("age", 0) >= 18
                               and not idx[nid].get("job")]
                if not workers:
                    o["next_t"] = now + 0.5 * GAME_DAY
                    continue
                goal = {"type": "resource", "key": o["key"], "id": o["id"], "name": o.get("name", "the site"), "x": o["x"], "z": o["z"],
                        "y": o.get("y", 64), "dist": int(math.hypot(o["x"] - self.s.town_by_id[tid]["x"], o["z"] - self.s.town_by_id[tid]["z"])),
                        "src": "order", "res": o.get("kind")}
                ex = self.launch(tid, goal=goal, leader=workers[0], members=workers[1:2], kind="work")
                if ex:
                    ex["order"] = o["id"]
                    o["next_t"] = now + 0.8 * GAME_DAY
                return

    def _work_yield(self, ex):
        tid = ex["town"]
        st = self.s.townreg.state.get(tid)
        if st is None:
            return
        res = (ex.get("goal") or {}).get("res") or "ore"
        amt = 6.0 * len(ex["members"]) * (WORK_FOR / GAME_HOUR) / 3.0
        ex["haul"] = {WORK_YIELD.get(res, "goods"): round(amt, 1)}
        for o in st.get("work_orders") or ():
            if o["id"] == ex.get("order"):
                o["trips"] = o.get("trips", 0) + 1
                o["yield"] = round(o.get("yield", 0.0) + amt, 1)
                if o["trips"] >= o.get("max_trips", 3):
                    o["status"] = "worked"

    # -- outings: the curious go to look at a landmark they saw ------------------------------------------------------
    def _outings(self):
        now = self.s.clock.t
        if not 8.0 <= self.s.clock.hour <= 15.0:
            return
        for n in list(self.s.npcs.active.values()):
            if not n.alive or n.id in self.by_member or n.age < 14 or n.d.get("party"):
                continue
            it = n.mind.intents.top("landmark")
            if not it or it["w"] < 0.35:
                continue
            data = it.get("data") or {}
            t = self.s.town_by_id.get(n.town)
            if t is None:
                continue
            d = math.hypot(data.get("x", 0) - n.pos[0], data.get("z", 0) - n.pos[2])
            g = self._guild(n.town)
            if self.is_explorer(n.id):
                # an explorer brings it to the guild: something to go after properly, with supplies and company
                if data.get("key") and data["key"] not in g["known"] and not any(ld["key"] == data["key"] for ld in g["leads"]):
                    g["leads"].append({"key": data["key"], "kind": data.get("kind"), "id": data.get("id"), "name": data.get("name"),
                                       "x": data.get("x"), "z": data.get("z"), "y": data.get("y"), "from": n.id, "t": round(now, 1)})
                    if len(g["leads"]) > 12:
                        del g["leads"][:-12]
                n.mind.intents.drop(it)
                continue
            if d > 360.0 or d < 40.0 or not self._free(n.id):
                if d > 360.0:
                    it["w"] *= 0.5
                continue
            br = self.s.npcs.brains.get(n.id)
            sch = br.schedule(self.s.npcs) if br else {"working": False}
            if sch.get("working") or n.body.hunger > 0.6 or n.body.thirst > 0.6 or n.body.energy < 0.4 or n.modesty_exposure() > 0.25:
                continue
            goal = {"type": "landmark", "key": data.get("key"), "id": data.get("id"), "name": data.get("name", "a landmark"),
                    "x": data.get("x"), "z": data.get("z"), "y": data.get("y", 64), "dist": int(d), "src": "sighting",
                    "dir": L.compass(data.get("x", 0) - n.pos[0], data.get("z", 0) - n.pos[2])}
            ex = self.launch(n.town, goal=goal, leader=n.id, kind="outing")
            n.mind.intents.drop(it)
            if ex:
                self.s.npcs.say(n, "I'm going to have a look at %s." % goal["name"])
                return

    # -- raids -----------------------------------------------------------------------------------------------------------
    def _raids_due(self):
        now = self.s.clock.t
        keep = []
        for r in self.raids:
            if now >= r.get("due", 0):
                t = self.s.town_by_id.get(r["town"])
                d = self.s.director
                if t is not None and hasattr(d, "spawn_raid"):
                    d.spawn_raid(t, r.get("enemy"))
                    self.stats["raids"] += 1
            else:
                keep.append(r)
        self.raids = keep

    # ================================================================== the abstract journey (nobody near)
    def _advance_bg(self, ex, now):
        if self.exps.get(ex["id"]) is not ex:
            return                                # (over already: nothing of it may touch its people again)
        last = ex.get("t_last", now)
        if now <= last or ex.get("active"):
            ex["t_last"] = now                    # (in the world, they walk for themselves)
            return
        t = last
        lm = R.landmap(self.s.wm)
        steps = 0
        while t < now and steps < 2000 and ex["state"] in AWAY:
            steps += 1
            dt = min(10.0, now - t)
            st = ex["state"]
            if st in ("travelling", "returning"):
                if is_dark(t):
                    if ex.get("camp") is None:
                        ex["camp"] = {"pos": list(ex["pos"]), "placed": False, "t": t}
                    self._set_state(ex, "camping")
                    ex["phase_t"] = t
                elif ex.get("travel_t", 0.0) > REST_EVERY:
                    ex["travel_t"] = 0.0
                    self._set_state(ex, "resting")
                    ex["phase_t"] = t
                else:
                    arrived = self._walk(ex, dt, lm)
                    if arrived:
                        self._arrive(ex)
                        ex["phase_t"] = t
            elif st == "resting":
                if t - ex["phase_t"] >= REST_FOR:
                    self._set_state(ex, "returning" if ex["leg"] == "back" else "travelling")
            elif st == "camping":
                if is_day(t) and t - ex["phase_t"] >= 2.0 * GAME_HOUR:
                    self.break_camp(ex)
                    self._set_state(ex, "returning" if ex["leg"] == "back" else "travelling")
                    ex["phase_t"] = t
            elif st == "exploring":
                if t - ex["phase_t"] >= EXPLORE_FOR or (is_dark(t) and t - ex["phase_t"] >= 0.3 * GAME_HOUR):
                    self._goal_done(ex)
                    ex["phase_t"] = t
            elif st == "working":
                if t - ex["phase_t"] >= WORK_FOR or (is_dark(t) and t - ex["phase_t"] >= 0.5 * GAME_HOUR):
                    self._goal_done(ex)
                    ex["phase_t"] = t
            self._bg_needs(ex, dt, t)
            t += dt
        # (a very long gap is caught up over the next calls, from where this one got to)
        ex["t_last"] = t if (steps >= 2000 and ex["state"] in AWAY) else now
        self._sync_members(ex)
        if ex["state"] == "reporting":
            self.report(ex, by_phone=False)
            self._set_state(ex, "done")
            self._finish(ex, ok=True)

    def _walk(self, ex, dt, lm):
        """Move along the route at the speed the land allows (the slowest member sets the pace).  True on arrival."""
        route = ex.get("route") or {}
        pts = route.get("pts") or []
        i = ex.get("ri", 1)
        if i >= len(pts):
            return True
        pace = WALK * self._pace(ex)
        pos = ex["pos"]
        left = dt
        while left > 0 and i < len(pts):
            p = pts[i]
            dx, dz = p[0] - pos[0], p[2] - pos[2]
            d = math.hypot(dx, dz)
            f = lm.factor_at(pos[0], pos[2])
            if p[3] == "ford":
                f = max(f, 2.5)
            v = pace / max(0.3, f)
            if d <= v * left:
                left -= d / v if v > 0 else left
                pos = [p[0], p[1], p[2]]
                i += 1
                self._moved(ex, d, pos)
            else:
                k = v * left / d
                pos = [pos[0] + dx * k, pos[1] + (p[1] - pos[1]) * k, pos[2] + dz * k]
                self._moved(ex, v * left, pos)
                left = 0
        ex["pos"] = [round(pos[0], 2), round(pos[1], 2), round(pos[2], 2)]
        ex["ri"] = i
        ex["travel_t"] = ex.get("travel_t", 0.0) + dt
        return i >= len(pts)

    def _moved(self, ex, d, pos):
        old = ex.get("bg_cell")
        cell = (int(pos[0]) // TRAIL_CELL, int(pos[2]) // TRAIL_CELL)
        if cell != old:
            ex["bg_cell"] = cell
            self.deposit(pos[0], pos[2], 0.35)
        ex["walked"] = ex.get("walked", 0.0) + d
        ex["since_survey"] = ex.get("since_survey", 0.0) + d
        ex["since_res"] = ex.get("since_res", 0.0) + d
        ex["pos"] = pos
        if ex["since_survey"] >= SURVEY_EVERY:
            ex["since_survey"] = 0.0
            self.survey_from(ex)
        g = self._guild(ex["town"])
        t = self.s.town_by_id.get(ex["town"])
        if t:
            dist = math.hypot(pos[0] - t["x"], pos[2] - t["z"])
            sec = int(round(math.atan2(pos[2] - t["z"], pos[0] - t["x"]) / (math.pi / 4))) % 8
            if dist > g["explored"][sec]:
                g["explored"][sec] = round(dist, 1)

    def _pace(self, ex):
        idx = self.s.npcs.index
        p = 1.0
        for nid in ex["members"]:
            sm = idx.get(nid) or {}
            a = sm.get("age", 30)
            f = 0.75 if a > 62 else (0.85 if a < 16 else 1.0)
            if (sm.get("needs") or {}).get("energy", 0.8) < 0.15:
                f *= 0.7
            p = min(p, f)
        return p

    def _bg_needs(self, ex, dt, t):
        """Members' needs on the trail (their index record): hunger and thirst grow and are met from the packs; sleep at
        camp restores them.  With food or water gone the expedition turns for home."""
        gh = dt / GAME_HOUR
        idx = self.s.npcs.index
        sup = ex["supplies"]
        walking = ex["state"] in ("travelling", "returning")
        for nid in ex["members"]:
            sm = idx.get(nid)
            if not sm:
                continue
            nd = sm.setdefault("needs", {"hunger": 0.2, "thirst": 0.2, "energy": 0.8, "social": 0.6, "fun": 0.6, "affection": 0.6, "purpose": 0.6})
            ex_ = 1.25 if walking else 1.0
            nd["hunger"] = min(1.0, nd.get("hunger", 0.2) + 0.028 * gh * ex_)
            nd["thirst"] = min(1.0, nd.get("thirst", 0.2) + 0.04 * gh * ex_)
            if ex["state"] == "camping" and is_dark(t):
                nd["energy"] = min(1.0, nd.get("energy", 0.8) + 0.11 * gh)
            else:
                nd["energy"] = max(0.0, nd.get("energy", 0.8) - 0.045 * gh * (1.3 if walking else 1.0))
            nd["social"] = min(1.0, nd.get("social", 0.6) + 0.02 * gh * (len(ex["members"]) - 1))
            nd["purpose"] = min(1.0, nd.get("purpose", 0.6) + 0.03 * gh)
            nd["fun"] = min(1.0, nd.get("fun", 0.6) + 0.01 * gh)
            if nd["hunger"] > 0.45 and sup.get("ration", 0) > 0:
                sup["ration"] -= 1
                nd["hunger"] = max(0.0, nd["hunger"] - 0.35)
                nd["thirst"] = max(0.0, nd["thirst"] - 0.1)
            if nd["thirst"] > 0.4:
                if sup.get("water_flask", 0) > 0:
                    sup["water_flask"] -= 1
                    nd["thirst"] = max(0.0, nd["thirst"] - 0.5)
                elif self._water_near(ex):
                    nd["thirst"] = max(0.0, nd["thirst"] - 0.5)   # filled their flasks at a stream
        if ex["leg"] == "out" and (sup.get("ration", 0) <= 0 or (sup.get("water_flask", 0) <= 0 and not self._water_near(ex))):
            if any((idx.get(nid) or {}).get("needs", {}).get("hunger", 0) > 0.75 or (idx.get(nid) or {}).get("needs", {}).get("thirst", 0) > 0.75
                   for nid in ex["members"]):
                self._log(ex, "supplies ran out: turning back")
                ex["leg"] = "back"
                self._route_home(ex)
                if ex["state"] in ("travelling", "exploring", "working"):
                    self._set_state(ex, "returning")

    def _water_near(self, ex):
        pos = ex.get("pos")
        if not pos:
            return False
        lm = R.landmap(self.s.wm)
        for dx, dz in ((0, 0), (12, 0), (-12, 0), (0, 12), (0, -12)):
            if lm.is_water(pos[0] + dx, pos[2] + dz):
                return True
        return False

    def _sync_members(self, ex):
        """Keep members' records where the expedition is (so a reload, the map and anything else that asks find them there)."""
        idx = self.s.npcs.index
        pos = ex.get("pos")
        if not pos or self.exps.get(ex["id"]) is not ex:
            return
        r = random.Random(ex["seed"])
        for k, nid in enumerate(ex["members"]):
            sm = idx.get(nid)
            if sm is None or nid in self.s.npcs.active:
                continue
            ang = k * 2.1 + r.random()
            off = 0.0 if k == 0 else 1.8
            sm["pos"] = [round(pos[0] + math.cos(ang) * off, 2), round(pos[1], 2), round(pos[2] + math.sin(ang) * off, 2)]
            sm["pos_valid"] = True
            sm["loc"] = {"kind": "travel", "key": None}
            sm["exp"] = ex["id"]
            sm["state"] = "background" if sm.get("state") != "dead" else sm["state"]

    # ================================================================== near the player: in the world
    def _maybe_materialize(self, ex):
        p = self.s.player
        pos = ex.get("pos")
        if not pos or math.hypot(pos[0] - p.pos[0], pos[2] - p.pos[2]) > MAT_R:
            return False
        if time.monotonic() < self._mat_wait.get(ex["id"], 0.0):
            return False                              # (no ground to stand on there a moment ago: they walk on meanwhile)
        return self.materialize(ex)

    def materialize(self, ex):
        """The expedition comes into the world where it is: its people activated on the ground around the leader's spot
        (_stand_spot: never up in the trees, in the water or in a building), the camp set up if they are camping, each
        with their share of the packs.  False - they come in a little later - while the chunk there is not loaded, or
        when there is no ground to stand on near them (out in a ford: they walk on to the bank)."""
        w = self.s.world
        pos = ex["pos"]
        cx, cz = int(pos[0]) >> 4, int(pos[2]) >> 4
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                if w.get_chunk(cx + dx, cz + dz) is None:
                    w.request(cx + dx, cz + dz)
        if w.get_chunk(cx, cz) is None:
            return False
        npcs = self.s.npcs
        y_ref = pos[1] if len(pos) > 2 and isinstance(pos[1], (int, float)) else None     # (the route's height: the land's)
        cell = self._stand_spot(pos[0], pos[2], y_ref) or self._stand_spot(pos[0], pos[2], y_ref, radius=16)
        lead = self._activate_member(ex, ex["leader"], cell=cell) if cell is not None else None
        if lead is None:
            self._mat_wait[ex["id"]] = time.monotonic() + MAT_RETRY
            return False
        self._mat_wait.pop(ex["id"], None)
        for nid in ex["members"]:
            if nid != ex["leader"]:
                self._activate_member(ex, nid, near=lead.pos)
        ex["active"] = True
        self.stats["materialized"] += 1
        self._hand_out(ex)
        ex["last_pos"] = list(lead.pos)
        ex["pos"] = list(lead.pos)
        ex["t_last"] = self.s.clock.t
        # back on the route: the next waypoint ahead of where they stand
        self._resync_route(ex)
        if ex["state"] == "camping":
            if ex.get("camp") is None:
                ex["camp"] = {"pos": list(ex["pos"]), "placed": False, "t": self.s.clock.t}
            if not ex["camp"].get("placed"):
                ex["camp"]["pos"] = list(lead.pos)      # (made where the leader stands: on the ground, not where the map says)
            self.place_camp(ex)
        for nid in ex["members"]:
            n = npcs.active.get(nid)
            if n is not None:
                n.next_think = self.s.clock.t
        self._log(ex, "came into the world near the player")
        return True

    def _activate_member(self, ex, nid, cell=None, near=None):
        """Bring one of the expedition's people into the world: in `cell` (the leader's place on the ground), else on the
        ground beside `near` (the leader) - never up a tree beside them, inside someone or in a building.  None if they
        cannot come (held, in the player's party or canister) or there is nowhere to stand yet."""
        npcs = self.s.npcs
        n = npcs.active.get(nid)
        if n is not None:
            return n
        sm = self._sm(nid)
        if sm is None or not sm.get("alive") or sm.get("state") == "capsule" or sm.get("pinned") or sm.get("party"):
            return None                                 # (never out of the player's canister, off a chain, or from the party)
        if cell is None:
            k = ex["members"].index(nid) if nid in ex["members"] else 1
            ang = k * 2.2
            base = near or ex["pos"]
            y_ref = base[1] if len(base) > 2 and isinstance(base[1], (int, float)) else None
            cell = self._stand_spot(base[0] + math.cos(ang) * 1.6, base[2] + math.sin(ang) * 1.6, y_ref, radius=4) or \
                self._stand_spot(base[0], base[2], y_ref, radius=6)
            if cell is None:
                return None
        sm["pos_valid"] = False
        n = npcs.activate(nid, at=[cell[0] + 0.5, cell[1], cell[2] + 0.5], ground=True)
        if n is None:
            return None
        n.d["exp"] = ex["id"]
        n.d.setdefault("calling", "explorer" if self.is_explorer(nid) else None)
        if self.is_explorer(nid):
            n.tags.setdefault("explorer", 1.0)
        return n

    def _hand_out(self, ex):
        """Supplies from the packs into the members' pockets (real items they eat and drink from), shared out."""
        sup = ex["supplies"]
        members = [self._npc(nid) for nid in ex["members"]]
        members = [n for n in members if n is not None]
        if not members:
            return
        for k in SUPPLY_KEYS:
            cnt = int(sup.get(k, 0))
            if cnt <= 0:
                continue
            per = int(math.ceil(cnt / float(len(members))))
            for n in members:
                give = min(per, cnt)
                if give <= 0:
                    break
                left = n.inv.add(I.make(ITEM_OF[k], give, xp=ex["id"]))
                given = give - (left["n"] if left else 0)
                cnt -= given
            sup[k] = cnt
        ex["carried"] = True

    def _collect(self, ex, nid, rec):
        """A member goes out of the world: what they carry of the packs goes back into the expedition's supplies."""
        inv = rec.get("inv") if rec else None
        slots = inv.get("slots") if isinstance(inv, dict) else inv
        if not slots:
            return False
        changed = False
        for i, it in enumerate(slots):
            if it and it.get("xp") == ex["id"]:
                for k, key in ITEM_OF.items():
                    if it["k"] == key:
                        ex["supplies"][k] = ex["supplies"].get(k, 0) + int(it.get("n", 1))
                        break
                slots[i] = None
                changed = True
        return changed

    def _dematerialize(self, ex):
        """The leader went out of the world (the player went far away): everyone goes back to the abstract journey."""
        npcs = self.s.npcs
        for nid in ex["members"]:
            if nid in npcs.active:
                npcs.release(nid)
        for nid in ex["members"]:
            rec = npcs.load_record(nid)
            if rec and self._collect(ex, nid, rec):
                npcs._write(rec)                      # (their share of the packs is back in the expedition's supplies)
        sm = self._sm(ex["leader"])
        if sm and sm.get("pos"):
            ex["pos"] = list(sm["pos"])
        ex["active"] = False
        ex["carried"] = False
        ex["t_last"] = self.s.clock.t
        self._resync_route(ex)
        self._sync_members(ex)
        self._log(ex, "went on out of sight")

    def _resync_route(self, ex):
        """The next waypoint is the first one ahead of where they actually are: the end of the leg of the route they are
        nearest to - never the waypoint nearest to them when that is one they have passed, which sent them back the way
        they came as they came into the world (into the one walking behind them) - or the one after it if they are all
        but there."""
        pts = (ex.get("route") or {}).get("pts") or []
        if len(pts) < 2:
            return
        pos = ex["pos"]
        best = None
        for i in range(max(1, ex.get("ri", 1) - 2), len(pts)):
            ax, az = pts[i - 1][0], pts[i - 1][2]
            vx, vz = pts[i][0] - ax, pts[i][2] - az
            l2 = vx * vx + vz * vz
            f = 0.0 if l2 < 1e-9 else max(0.0, min(1.0, ((pos[0] - ax) * vx + (pos[2] - az) * vz) / l2))
            d = math.hypot(ax + vx * f - pos[0], az + vz * f - pos[2])
            if best is None or d < best[0] - 1e-6:
                best = (d, i)
        if best is None:
            return
        i = best[1]
        if i + 1 < len(pts) and math.hypot(pts[i][0] - pos[0], pts[i][2] - pos[2]) < 6.0:
            i += 1
        ex["ri"] = max(1, i)

    def _drop_member(self, ex, nid, why):
        if nid in ex["members"]:
            ex["members"].remove(nid)
        self.by_member.pop(nid, None)
        sm = self._sm(nid)
        if sm is not None:
            sm.pop("exp", None)
            if sm.get("travel") and sm["travel"].get("exp"):
                sm.pop("travel", None)
        n = self._npc(nid)
        if n is not None:
            n.d.pop("exp", None)
        self._log(ex, "%s left the expedition (%s)" % (self.name_of(nid), why))
        if ex["leader"] == nid and ex["members"]:
            ex["leader"] = ex["members"][0]
            self._log(ex, "%s leads now" % self.name_of(ex["leader"]))
            if ex.get("phone") == nid and not ex.get("phone_lent"):
                ex["phone"] = None

    def _finish(self, ex, ok=True):
        """The expedition is over: everyone goes back to their life at home; the guild remembers the trip."""
        if ex["id"] not in self.exps:
            return
        tid = ex["town"]
        g = self._guild(tid)
        now = self.s.clock.t
        if ex.get("camp"):
            self.break_camp(ex)
        haul = ex.get("haul") or {}
        st = self.s.townreg.state.get(tid)
        if st and haul:
            for res, amt in haul.items():
                st["stock"][res] = st["stock"].get(res, 0.0) + amt
        for nid in list(ex["members"]):
            sm = self._sm(nid)
            self.by_member.pop(nid, None)
            n = self._npc(nid)
            if sm is not None:
                sm.pop("exp", None)
                if (sm.get("travel") or {}).get("exp"):
                    sm.pop("travel", None)
                if n is None:
                    sm["loc"] = {"kind": "home", "key": sm.get("home")}
                    sm["pos_valid"] = False
            if n is not None:
                n.d.pop("exp", None)
                n.mind.remember(now, "expedition", "I came back from %s to %s" % ("an expedition" if ex["kind"] == "expedition" else
                                                                                  ("an outing" if ex["kind"] == "outing" else "work out at the site"),
                                                                                  ex["goal"].get("name")), ex["leader"] if nid != ex["leader"] else None,
                                [int(v) for v in n.pos], 0.3, 0.45, tags=["expedition", ex["kind"]])
                n.mind.needs["purpose"] = min(1.0, n.mind.needs.get("purpose", 0.6) + 0.2)
                n.mind.needs["fun"] = min(1.0, n.mind.needs.get("fun", 0.6) + 0.15)
                for oid in ex["members"]:
                    if oid != nid:
                        n.mind.adjust(oid, like=0.06, trust=0.05, familiarity=0.1)
                for i, it in enumerate(n.inv.slots):
                    if it and it.get("xp") == ex["id"]:
                        it.pop("xp", None)              # what is left of the packs is theirs now
            else:
                rec = self.s.npcs.load_record(nid)
                if rec:
                    self._collect(ex, nid, rec)
                    rec.pop("exp", None)
                    self.s.npcs._write(rec)
        g.setdefault("history", []).append({"id": ex["id"], "kind": ex["kind"], "goal": ex["goal"].get("name"), "t0": ex.get("t0"),
                                            "t1": round(now, 1), "found": [d["key"] for d in ex["found"]], "ok": ok,
                                            "members": list(ex["members"])})
        if len(g["history"]) > 30:
            del g["history"][:-30]
        g["last_trip_t"] = now
        self.exps.pop(ex["id"], None)
        self._mat_wait.pop(ex["id"], None)

    # ================================================================== everyone's eyes on the land (active people)
    def _look_over_land(self):
        """A few active people per call look over the land (each about every ten seconds): see ai/landscape.py."""
        act = list(self.s.npcs.active.values())
        if not act:
            return
        now = self.s.clock.t
        k = 0
        for _ in range(min(len(act), 6)):
            self.land_cursor = (self.land_cursor + 1) % len(act)
            n = act[self.land_cursor]
            nxt = getattr(n, "next_land", 0.0)
            if (now < nxt and nxt - now <= LOOK_GAP[1]) or not n.alive:
                continue                          # (a gate farther off than a look ever waits: the clock went back - look now)
            n.next_land = now + LOOK_GAP[0] + (hash64(n.id) % 50) / 10.0
            k += 1
            if n.d.get("calling") != "explorer" and self.is_explorer(n.id):
                n.d["calling"] = "explorer"         # (taken up after genesis, in an older world: on their record now)
                n.tags["explorer"] = 1.0
            try:
                got = L.observe(self.s.npcs, n, now)
            except Exception:
                errors.report("an explorer looking at the land", who=n.id)
                continue
            ex = self.expedition_of(n.id)
            if ex is not None and ex.get("away") and got:
                for g in got:
                    if g[0] == "landmark":
                        self.note(ex, g[1], g[2], g[3])
                    elif g[0] == "ore" and ex["kind"] == "expedition":
                        x, y, z = g[1]
                        name = g[2]
                        kind = "gems" if name == "gem_ore" else "ore"
                        self.add_discovery(ex, {"key": "res:%s:%d,%d" % (kind, x // 64, z // 64), "kind": "resource", "res": kind,
                                                "name": "%s showing in the rock" % ("gems" if kind == "gems" else name.replace("_ore", "") + " ore"),
                                                "x": x, "z": z, "y": y, "block": name, "rich": 0.6})
            if k >= 2:
                break

    # ================================================================== the trail field
    def trail_at(self, x, z):
        c = self.trail.get((int(x) // TRAIL_CELL, int(z) // TRAIL_CELL))
        if not c:
            return 0.0
        return c[0] * 0.5 ** (max(0.0, self.s.clock.t - c[1]) / TRAIL_HALF)

    def deposit(self, x, z, amount):
        key = (int(x) // TRAIL_CELL, int(z) // TRAIL_CELL)
        now = self.s.clock.t
        c = self.trail.get(key)
        if c is None:
            self.trail[key] = [min(4.0, amount), now]
        else:
            c[0] = min(4.0, c[0] * 0.5 ** (max(0.0, now - c[1]) / TRAIL_HALF) + amount)
            c[1] = now
        if len(self.trail) > 60000:
            weak = sorted(self.trail.items(), key=lambda kv: kv[1][0])[:10000]
            for k, _ in weak:
                self.trail.pop(k, None)

    def trail_near(self, x, z, r=64.0):
        out = []
        c0x, c0z = int(x) // TRAIL_CELL, int(z) // TRAIL_CELL
        rr = int(r // TRAIL_CELL) + 1
        for dx in range(-rr, rr + 1):
            for dz in range(-rr, rr + 1):
                c = self.trail.get((c0x + dx, c0z + dz))
                if c:
                    v = c[0] * 0.5 ** (max(0.0, self.s.clock.t - c[1]) / TRAIL_HALF)
                    if v >= 0.05:
                        out.append([(c0x + dx) * TRAIL_CELL + TRAIL_CELL // 2, (c0z + dz) * TRAIL_CELL + TRAIL_CELL // 2, round(v, 2)])
        return out

    # ================================================================== debug, http, admin
    def debug_view(self, n):
        """What the F10 overlay draws for someone on an expedition: the planned route ahead, the goal, the camp, what they
        found lately and the trail cells around them."""
        ex = self.expedition_of(n.id)
        if ex is None:
            if self.is_explorer(n.id):
                return {"xs": "home", "xl": "explorer", "xt": self.trail_near(n.pos[0], n.pos[2], 48.0)[:40]}
            return None
        pts = (ex.get("route") or {}).get("pts") or []
        i = max(0, ex.get("ri", 1) - 1)
        g = ex.get("goal") or {}
        out = {"xs": ex["state"], "xk": ex["kind"], "xl": "leader" if ex["leader"] == n.id else "member",
               "xr": [[round(p[0], 1), round(p[1], 1), round(p[2], 1)] for p in pts[i:i + 48]],
               "xg": [round(g.get("x", 0), 1), g.get("y", 64), round(g.get("z", 0), 1), g.get("name", "")],
               "xt": self.trail_near(n.pos[0], n.pos[2], 64.0)[:60],
               "xd": [[round(d["x"], 1), d.get("y", 64), round(d["z"], 1), d["name"], d["kind"], d["key"] in ex["reported"]] for d in ex["found"][-6:]],
               "xn": len(ex["members"]), "xp": bool(ex.get("phone"))}
        camp = ex.get("camp")
        if camp and camp.get("pos"):
            out["xc"] = [round(v, 1) for v in camp["pos"]]
        sup = ex.get("supplies") or {}
        out["xu"] = {k: int(sup.get(k, 0)) + self._carried_count(ex, k) for k in ("ration", "water_flask", "bedroll", "torch")}
        return out

    def summary(self):
        out = {"guilds": {}, "expeditions": [], "trail": len(self.trail), "stats": dict(self.stats), "raids": list(self.raids)}
        for tid, g in self.guilds.items():
            t = self.s.town_by_id.get(tid) or {}
            out["guilds"][tid] = {"town": t.get("name"), "members": len(g["members"]), "known": len(g["known"]), "leads": len(g.get("leads", [])),
                                  "trips": g.get("trips", 0), "lodge": g.get("lodge")}
        for ex in self.exps.values():
            out["expeditions"].append({"id": ex["id"], "kind": ex["kind"], "town": ex["town"], "state": ex["state"], "goal": ex["goal"].get("name"),
                                       "pos": ex.get("pos"), "members": [self.name_of(nid) for nid in ex["members"]], "active": ex.get("active"),
                                       "found": [d["name"] for d in ex["found"]], "supplies": ex.get("supplies")})
        roads = []
        for tid, st in self.s.townreg.state.items():
            for p in st.get("road_plans") or ():
                roads.append({"town": tid, "to": p.get("name"), "built": round(p.get("built", 0), 1), "len": p.get("len"), "status": p.get("status")})
        out["roads"] = roads
        return out

    def http_get(self, path, q):
        if path == "explorers":
            return 200, self.summary(), "json"
        if path == "explorers/exp":
            ex = self.exps.get(q.get("id"))
            if ex is None:
                return 404, {"error": "no expedition"}, "json"
            return 200, ex, "json"
        return None

    def on_message(self, conn, msg):
        if msg.get("t") != "explorers_admin":
            return False
        op = msg.get("op")
        if op == "launch":
            try:
                ahead = float(msg.get("ahead", 0.0) or 0.0)
            except (TypeError, ValueError):
                ahead = 0.0
            ex = self.admin_launch(near_player=bool(msg.get("near", True)), state=msg.get("state"), tid=msg.get("town"), ahead=ahead)
            self.s.send(conn, {"t": "notify", "kind": "system", "text": ("Expedition %s: %s to %s (%s)." % (
                ex["id"], ", ".join(self.name_of(nid) for nid in ex["members"]), ex["goal"].get("name"), ex["state"])) if ex else
                "No explorers free to send out."})
        return True

    def admin_launch(self, near_player=True, state=None, tid=None, ahead=0.0):
        """For testing and screenshots: send the nearest guild's explorers out now (optionally from where the player
        stands - or `ahead` blocks in front of them - and in a given state such as 'camping'; they borrow bedrolls)."""
        p = self.s.player
        towns = [t for t in self.s.towns if t["id"] in self.guilds and not t.get("destroyed")]
        if tid:
            towns = [t for t in towns if t["id"] == tid] or towns
        towns.sort(key=lambda t: math.hypot(t["x"] - p.pos[0], t["z"] - p.pos[2]))
        for t in towns:
            ex = self.launch(t["id"])
            if ex is None:
                continue
            if near_player:
                fx, fz = -math.sin(p.yaw), -math.cos(p.yaw)
                d = ahead if ahead > 0 else 6.0
                x, z = p.pos[0] + (fx * d if ahead > 0 else 6.0), p.pos[2] + (fz * d if ahead > 0 else 6.0)
                ex["pos"] = [x, self._surface(x, z), z]
                ex["route"] = None
                self._ensure_route(ex)
            if not ex.get("prepared"):
                self.plan_supplies(ex)
                self.gather_supplies(ex)
            ex["supplies"]["bedroll"] = max(int(ex["supplies"].get("bedroll", 0)), len(ex["members"]))
            self.force_state(ex, state or "travelling")
            return ex
        return None
