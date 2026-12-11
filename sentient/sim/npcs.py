"""NPC manager: lifecycle, background simulation, active AI context, interactions.

Lifecycle (every NPC, no exceptions)
  genesis   - generated within the lore at world creation, written to npcs/<id>.json
  active    - fully spawned the first time the player comes near (and every time after):
              perception, emotions, utility AI, pathing, physics, animation
  background- when the player is away the NPC keeps living in a background worker
              process (schedules, work, money, relationships, romance, births,
              ageing, deaths, travel - including travelling toward the player)
  dead      - the record stays as part of history; belongings and home pass on
"""
import concurrent.futures as cf
import json
import math
import multiprocessing
import os
import random
import threading
import time
import traceback

from ..core.rng import hash64, clamp
from ..world import blocks as B
from ..items import items as I
from ..items import clothing as C
from ..life.npc import NPC, make_npc, make_child, YEAR
from ..life.persona import attraction as persona_attraction
from ..life.mind import appraise_touch, appraise_sight
from ..ai import nav
from ..ai import perception as P
from ..ai import social as SOC
from ..ai import combat as CB
from ..ai.brain import Brain
from ..ai import actions as A
from ..ai.swarm import Swarm
from ..ai import society as SOCIETY
from ..ai import situation as SIT
from ..ai import display_mind as DM          # the NPC Display Stand: the held person's mind (sim/display.py is the stand)
from ..ai import display_lines as DL
from ..ai import trauma as TR                # lasting harm from a Display Stand's field: kindness eases it
from . import background as BG
from ..persist import writer
from ..core import pools
from ..core import errors


def is_meal(it):
    """Something a person would actually eat as it is (not raw meat, not a seed, not a drink)."""
    d = I.get(it["k"]) if it else None
    f = d.get("food") if d else None
    return bool(f and "raw" not in d.get("tags", []) and "drink" not in d.get("tags", []) and f.get("nutrition", 0) >= 1
                and not f.get("poison"))


def is_drink(it):
    """A thirst-quenching drink (not spirits)."""
    d = I.get(it["k"]) if it else None
    f = d.get("food") if d else None
    return bool(f and f.get("hydration", 0) > 3 and f.get("alcohol", 0) <= 0.15)

ACTIVE_RADIUS = 72.0
SIGHT_FAR = 90.0          # how far a person can see the player or an animal across open ground in full daylight
SIGHT_NEAR = 48.0         # ... and other people (enough for every face in a square; keeps the town's sight checks cheap)
RELEASE_RADIUS = 104.0
MAX_ACTIVE = 48
b = B.bid

STATION_PROF = {k: prof for k, label, prof, store, col, motif in B.STATION_DEFS}
PATH_BUDGET = 500          # path-search nodes expanded per game tick, shared by everyone planning a route
SITU_BUDGET = 260          # ... and for looking over their surroundings (enclosure fills, see ai/situation.py)
COLLAR_LEN = 4.2           # the NPC Collar's chain, collar ring to the player's hand (metres)
# What the browser is told someone is doing while their body moves along the ground.  A body carried along by
# something other than its own walk - a step taken while looking round, a personal-space push (ai/society.py
# separate), a slide - keeps the anim of what the person is doing.  The browser's walk cycle follows the motion it
# draws (entities.js), so the legs step whatever the anim says; but a standing anim with nothing of its own to show
# (idle, look_around) is sent as walking (or running) while the body moves faster than a shuffle.  Every other anim -
# talk, eat, reach, work, a gesture, a pose - is sent as it is: replaced for the snapshot or two a push lasts, the
# arms flicked over to a walk and back (the browser eases between them), a twitch on everyone nudged in a crowd.
# Only the snapshot changes; the person's own anim, and everything decided from it, stays as it is.
SHOW_MOVING_SPEED = 0.5    # blocks/s over a snapshot interval (a push of a few cm in a tick and up)
SHOW_RUN_SPEED = 3.2       # the browser's own walk/run threshold
SHOW_TELEPORT_SPEED = 20.0  # faster than this between two snapshots is a teleport or a set-down, not a step
SHOW_AS_WALK = frozenset(("idle", "look_around"))    # the standing anims shown as walking while the body moves
GENERIC_JOBS = {"field": "farmer", "guardroom": "guard", "mine": "miner", "pier": "fisher", "barracks": "soldier", "nave": "priest",
                "classroom": "teacher", "library": "librarian", "ward": "doctor", "factory_floor": "laborer", "warehouse": "laborer",
                "office": "clerk", "executive": "executive", "stable": "animal_trainer"}


def _sched_for(rng, prof, tags):
    wake = 6.0 + tags.get("lazy", 0) * 2.0 - tags.get("hardworking", 0) * 0.8 + rng.uniform(-0.4, 0.4)
    bed = 21.5 + tags.get("impulsive", 0) * 1.5 + tags.get("outgoing", 0) * 0.8 + rng.uniform(-0.5, 0.5)
    work = (8.0, 17.0)
    if prof in ("barkeep", "musician", "cook"):
        work = (13.0, 23.0)
        bed = max(bed, 23.5)
        wake = max(wake, 8.5)
    elif prof in ("baker",):
        work = (5.0, 13.0)
        wake = 4.5
        bed = 20.5
    elif prof in ("guard", "soldier"):
        work = (rng.choice([(6.0, 14.0), (14.0, 22.0)]))
    elif prof in ("farmer", "shepherd", "beekeeper"):
        work = (6.0, 16.0)
        wake = min(wake, 5.5)
    elif prof in ("executive", "banker", "stockbroker", "clerk", "curator"):
        work = (9.0, 18.0)
    elif prof == "barista":
        work = (6.0, 14.0)                    # the café opens for the morning crowd
        wake = min(wake, 5.2)
        bed = min(bed, 21.5)
    elif prof in ("noodle_chef", "arcade_keeper"):
        work = (12.0, 22.5)
        bed = max(bed, 23.5)
        wake = max(wake, 8.0)
    elif prof == "cashier":
        work = rng.choice([(7.0, 15.0), (15.0, 23.0)])
    elif prof == "explorer":
        work = (8.0, 16.0)                    # charts and gear at the lodge between expeditions
    return {"wake": round(wake, 2), "bed": round(min(bed, 24.5), 2), "work": work}


class NPCManager:
    def __init__(self, session):
        self.s = session
        self.dir = os.path.join(session.dir, "npcs")
        os.makedirs(self.dir, exist_ok=True)
        self.index = {}          # id -> summary
        self.by_town = {}        # tid -> [ids]
        self.active = {}         # id -> NPC
        self.brains = {}         # id -> Brain
        self.next_id = 1
        self.rng = random.Random(hash64(session.seed, "npcs"))
        self.swarm = Swarm()
        self.noises = []
        self.alarms = []                 # (clock t, who cried out, the beast, where it was): see raise_alarm
        self.convos = {}
        self.timer = 0.0
        self.bg_timer = 0.0
        self.bg_cursor = 0
        self.bg_pool = None
        self.bg_futures = {}
        self.bg_lock = threading.Lock()
        self.vendors = {}        # building key -> npc id currently serving
        self.engaged = {}        # npc id -> until time (stopped to talk to the player)
        self.player_chat = {}
        self.events = []
        self.light_cache = {}
        self.light_t = 0.0
        self.birth_q = []
        self._failing = {}          # npc id -> updates that raised in a row (a bug must not freeze someone for good)
        self.debug_all = False
        self.situ = SIT.Situations(session.world)      # enclosed spaces found recently, shared by everyone inside
        self.captives = set()                           # who is shut in and believes they are held (for rescuers)
        # who is held in an NPC Display Stand's field (active): the very same set object as DisplayStands.held_ids -
        # only ever changed in place (clear/update/add/discard), never reassigned
        self.displayed = set()
        self.resume_ids = set()     # in the world when the game was saved: back first, wherever they are, untouched till then
        self.loose = set()          # people (or bodies) somewhere away from their own town - woken wherever they are
        session.world.listeners.append(self._situ_block)
        self.stats = {"activated": 0, "released": 0, "births": 0, "deaths": 0, "bg_jobs": 0, "bg_ms": 0.0, "llm": 0}

    # ================================================================== genesis
    def new_id(self):
        i = "n%d" % self.next_id
        self.next_id += 1
        return i

    def genesis(self, progress, only=None):
        """Raise the people of every town (in the largest worlds only of `only`: the dormant towns are peopled when they
        wake, see populate_soon)."""
        s = self.s
        hist = s.hist
        towns = [t for t in s.towns if not t["destroyed"] and (only is None or t["id"] in only)]
        for k, t in enumerate(towns):
            try:
                self._populate_town(t, hist)
            except Exception:
                errors.report("populating a town", who=t.get("id") if isinstance(t, dict) else None)
            if k % 6 == 0:
                progress("Raising the people of %s" % t["name"], k / max(1, len(towns)))
        self._scenario_npcs(hist)
        self.save(full=True)

    def _populate_town(self, t, hist):
        for _ in self._populate_iter(t, hist):
            pass

    # -- the dormant towns of the largest worlds: peopled a household at a time once they wake (never stalling the tick)
    def populate_soon(self, tid):
        q = self.__dict__.setdefault("pop_q", [])
        if tid not in q and not self.by_town.get(tid):
            q.append(tid)

    def _populate_step(self):
        q = getattr(self, "pop_q", None)
        if not q:
            return
        t0 = time.perf_counter()
        while q and time.perf_counter() - t0 < 0.006:
            gen = getattr(self, "_pop_gen", None)
            if gen is None:
                t = self.s.town_by_id.get(q[0])
                if t is None or t.get("destroyed") or self.by_town.get(q[0]):
                    q.pop(0)
                    continue
                gen = self._pop_gen = self._populate_iter(t, self.s.hist)
            try:
                next(gen)
            except StopIteration:
                self._pop_gen = None
                q.pop(0)
            except Exception:
                errors.report("raising the people of a woken town", who=q[0])
                self._pop_gen = None
                q.pop(0)

    def _populate_iter(self, t, hist):
        rng = random.Random(hash64(self.s.seed, "pop", t["id"]))
        reg = self.s.townreg
        blds = reg.buildings.get(t["id"], [])
        target = max(3, int(t.get("sim_npcs", 8)))
        fams = list(t.get("families") or ["Smith"])
        # --- homes: every bed anchor intended for residents
        homes = []
        for e in blds:
            if e["status"] != "built":
                continue
            beds = [a for a in e["anchors"] if a["k"] == "bed" and a.get("slot", 0) < 10]
            if beds:
                homes.append((e, beds))
        rng.shuffle(homes)
        # --- jobs: stations and generic workplaces
        jobs = []
        for e in blds:
            if e["status"] != "built":
                continue
            for a in e["anchors"]:
                if a["k"] == "station":
                    jobs.append({"key": e["key"], "station": a.get("station"), "prof": STATION_PROF.get(a.get("station"), "merchant"),
                                 "anchor": a["p"], "owner_family": e.get("owner_family"), "store": e.get("store")})
            for r in e.get("rooms", []):
                prof = GENERIC_JOBS.get(r["n"])
                if prof and not any(j["key"] == e["key"] and j["prof"] == prof for j in jobs):
                    jobs.append({"key": e["key"], "station": None, "prof": prof, "anchor": [(r["x0"] + r["x1"]) // 2, r["y"], (r["z0"] + r["z1"]) // 2],
                                 "owner_family": None, "store": e.get("store")})
            if e.get("kind") == "field":
                jobs.append({"key": e["key"], "station": None, "prof": "farmer", "anchor": e.get("door") or [e["x0"], e["y"] + 1, e["z0"]],
                             "owner_family": None, "store": None})
        # owners first (families named on the shop sign get their shop)
        rng.shuffle(jobs)
        jobs.sort(key=lambda j: 0 if j["owner_family"] else 1)
        created = []
        job_i = 0
        hi = 0
        while len(created) < target and hi < len(homes) + 4:
            if hi < len(homes):
                e, beds = homes[hi]
            else:
                e, beds = (homes[hi % len(homes)] if homes else (None, []))
            hi += 1
            fam = rng.choice(fams)
            # the household: couple + children, a single adult, or elders
            roll = rng.random()
            members = []
            if roll < 0.55:
                a1 = clamp(rng.gauss(36, 10), 19, 70)
                a2 = clamp(a1 + rng.gauss(0, 4), 18, 75)
                members = [("f", a1, "parent"), ("m", a2, "parent")]
                for k in range(rng.choice([0, 1, 1, 2, 2, 3])):
                    ca = rng.uniform(0.5, max(1.0, min(a1, a2) - 18))
                    members.append((rng.choice("mf"), ca, "child"))
            elif roll < 0.8:
                members = [(rng.choice("mf"), clamp(rng.gauss(30, 11), 18, 80), "single")]
            else:
                a1 = rng.uniform(58, 84)
                members = [("f", a1, "parent"), ("m", a1 + rng.uniform(-3, 5), "parent")]
            ids = []
            for sex, age, role in members:
                if len(created) >= target:
                    break
                job = None
                if age >= 16 and role != "child":
                    if job_i < len(jobs):
                        job = jobs[job_i]
                        job_i += 1
                    elif rng.random() < 0.5:
                        job = {"key": None, "station": None, "prof": rng.choice(["laborer", "builder", "farmer", "lumberjack", "fisher", "hunter"]),
                               "anchor": None, "owner_family": None, "store": None}
                last = (job or {}).get("owner_family") or fam
                nid = self.new_id()
                prof = job["prof"] if job else None
                d = make_npc(rng, nid, t, hist, sex=sex, age=age, last=last, profession=prof)
                d["sched"] = _sched_for(rng, prof, d["tags"])
                if e is not None:
                    bed = beds[len(ids) % len(beds)] if beds else None
                    d["home"] = {"key": e["key"], "bed": bed["p"] if bed else None, "stand": bed.get("s") if bed else None}
                if job:
                    d["job"] = {"key": job["key"], "station": job["station"], "anchor": job["anchor"], "store": job["store"]}
                    if job["key"] and job["station"]:
                        be = reg.by_key.get(job["key"])
                        if be is not None:
                            a = reg.claim_station(be, job["station"], nid)
                            if a is not None and not be.get("owner"):
                                be["owner"] = nid
                if e is not None:
                    reg.claim(e["key"], nid, "resident")
                    if not e.get("owner") and role in ("parent", "single"):
                        e["owner"] = nid
                d["loc"] = {"kind": "home", "key": e["key"] if e else None}
                ids.append((nid, role, d))
                created.append(d)
            # family ties
            parents = [x for x in ids if x[1] == "parent"]
            kids = [x for x in ids if x[1] == "child"]
            if len(parents) == 2:
                p1, p2 = parents[0][2], parents[1][2]
                p1["family"]["spouse"] = p2["id"]
                p2["family"]["spouse"] = p1["id"]
                for a_, b_ in ((p1, p2), (p2, p1)):
                    a_.setdefault("mind", {}).setdefault("rel", {})[b_["id"]] = {"like": round(rng.uniform(0.3, 0.9), 3), "trust": 0.7,
                                                                                  "attraction": round(rng.uniform(0.3, 0.8), 3),
                                                                                  "romance": round(rng.uniform(0.45, 0.95), 3), "familiarity": 1.0,
                                                                                  "fear": 0.0, "respect": 0.6, "kin": "spouse",
                                                                                  "tags": ["love", "spouse"], "last": 0.0, "n": 50}
                    a_["orientation"] = "hetero" if a_["sex"] != b_["sex"] else a_.get("orientation", "homo")
            for k_id, _, kd in kids:
                kd["last"] = parents[0][2]["last"] if parents else kd["last"]
                kd["name"] = "%s %s" % (kd["first"], kd["last"])
                for p_id, _, pd in parents:
                    pd["family"]["children"].append(k_id)
                    kd["family"]["mother" if pd["sex"] == "f" else "father"] = p_id
                    for a_, b_, kin in ((pd, kd, "child"), (kd, pd, "mother" if pd["sex"] == "f" else "father")):
                        a_.setdefault("mind", {}).setdefault("rel", {})[b_["id"]] = {"like": 0.7, "trust": 0.8, "attraction": 0.0, "romance": 0.0,
                                                                                      "familiarity": 1.0, "fear": 0.0, "respect": 0.5, "kin": kin,
                                                                                      "tags": ["family"], "last": 0.0, "n": 40}
                kd["family"]["siblings"] = [x[0] for x in kids if x[0] != k_id]
            yield                                       # (a household at a time: see _populate_step)
        # explorers v2: a few of the town's people take up the explorer's calling (see sim/explorers.py)
        if getattr(self.s, "explorers", None) is not None:
            self.s.explorers.enlist_town(t, created)
        for d in created:
            self._register(d)
            self._write(d)

    def _scenario_npcs(self, hist):
        """Pre-generated characters with backstories: nobles of the barony, a scheming villain and a traitor, a bank CEO."""
        rng = random.Random(hash64(self.s.seed, "scenarios"))
        s = self.s
        reg = s.townreg
        living = [t for t in s.towns if not t["destroyed"]]
        caps = [t for t in living if t.get("capital") and t["culture"] in ("aurelian", "hearth", "stone", "frost", "sun")]
        if caps:
            cap = rng.choice(caps)
            baron = self._special(rng, cap, hist, "noble", "baron", sex=rng.choice("mf"), age=rng.uniform(38, 62), tier=4)
            baron["title"] = "Baron" if baron["sex"] == "m" else "Baroness"
            baron["name"] = "%s %s %s" % (baron["title"], baron["first"], baron["last"])
            baron["backstory"] += " Holder of the barony around %s, they demand tribute, labour and loyalty from the common folk." % cap["name"]
            villain = self._special(rng, cap, hist, "noble", "villain", age=rng.uniform(30, 55), tier=3)
            villain["backstory"] += " Behind a courteous smile, %s schemes to seize the barony from %s." % (villain["first"], baron["first"])
            villain["tags"]["greedy"] = 0.9
            villain["tags"]["secretive"] = 0.9
            villain["stats"]["self_control"] = 0.8
            villain.setdefault("mind", {}).setdefault("rel", {})[baron["id"]] = {"like": -0.7, "trust": 0.1, "attraction": 0.0, "romance": 0.0,
                                                                                 "familiarity": 0.8, "fear": 0.1, "respect": 0.3, "kin": None,
                                                                                 "tags": ["rival"], "last": 0.0, "n": 30}
            traitor = self._special(rng, cap, hist, "guard", "traitor", age=rng.uniform(25, 45), tier=2)
            traitor["backstory"] += " Sworn to protect %s, %s secretly takes coin from %s." % (baron["first"], traitor["first"], villain["first"])
            for d in (baron, villain, traitor):
                self._register(d)
                self._write(d)
            s.meta["scenario"] = {"barony": cap["id"], "baron": baron["id"], "villain": villain["id"], "traitor": traitor["id"]}
        hq = None
        for t in living:
            for e in reg.buildings.get(t["id"], []):
                if e.get("kind") == "bank_hq":
                    hq = (t, e)
                    break
            if hq:
                break
        if hq is None:
            banks = [(t, e) for t in living for e in reg.buildings.get(t["id"], []) if e.get("store") == "bank"]
            hq = rng.choice(banks) if banks else None
        if hq:
            t, e = hq
            ceo = self._special(rng, t, hist, "executive", "ceo", sex=rng.choice("mf"), age=rng.uniform(31, 48), tier=4)
            ceo["backstory"] = ("%s %s became chief executive of %s in 2020, the youngest in the bank's history. Brilliant, guarded and "
                                "lonelier than anyone suspects, %s works late in the executive suite at the top of the tower."
                                % (ceo["first"], ceo["last"], e.get("name") or "the bank", ceo["first"]))
            ceo["tags"]["romantic"] = max(0.5, ceo["tags"].get("romantic", 0))
            for a in e["anchors"]:
                if a["k"] == "station" and a.get("station") == "ceo_desk":
                    ceo["job"] = {"key": e["key"], "station": "ceo_desk", "anchor": a["p"], "store": e.get("store")}
                    a["owner"] = ceo["id"]
            e["owner"] = ceo["id"]
            ceo["sched"] = {"wake": 5.5, "bed": 23.5, "work": (7.0, 21.0)}
            self._register(ceo)
            self._write(ceo)
            s.meta.setdefault("scenario", {})["ceo"] = ceo["id"]

    def _special(self, rng, t, hist, prof, role, sex=None, age=None, tier=3):
        nid = self.new_id()
        d = make_npc(rng, nid, t, hist, sex=sex, age=age, profession=prof, wealth_tier=tier, role=role)
        d["sched"] = _sched_for(rng, prof, d["tags"])
        reg = self.s.townreg
        homes = [e for e in reg.buildings.get(t["id"], []) if e.get("kind") in ("manor", "palace", "house", "apartment") and e["status"] == "built"]
        homes.sort(key=lambda e: -(e.get("tier", 1) * 10 + e.get("beauty", 0)))
        if homes:
            e = homes[0]
            beds = [a for a in e["anchors"] if a["k"] == "bed"]
            d["home"] = {"key": e["key"], "bed": beds[0]["p"] if beds else None, "stand": beds[0].get("s") if beds else None}
            reg.claim(e["key"], nid, "resident")
        d["loc"] = {"kind": "home", "key": (d.get("home") or {}).get("key")}
        return d

    def create_party(self, town, player, rng):
        """The player starts with a small party of adventurers (and a pet, handled by the creature manager)."""
        hist = self.s.hist
        party = []
        roles = [("guard", {"courage": 0.8}), ("doctor", {}), ("hunter", {})]
        for prof, boost in roles[:2 + (1 if rng.random() < 0.5 else 0)]:
            nid = self.new_id()
            d = make_npc(rng, nid, town, hist, age=rng.uniform(20, 40), profession=prof, wealth_tier=2, role="party")
            d["stats"].update(boost)
            d["sched"] = _sched_for(rng, prof, d["tags"])
            d["party"] = True
            d.setdefault("mind", {}).setdefault("rel", {})[player.id] = {"like": 0.55, "trust": 0.6, "attraction": 0.0, "romance": 0.0,
                                                                         "familiarity": 0.6, "fear": 0.0, "respect": 0.5, "kin": None,
                                                                         "tags": ["friend", "party"], "last": 0.0, "n": 10}
            d["pos"] = [player.pos[0] + rng.uniform(-2, 2), player.pos[1], player.pos[2] + rng.uniform(-2, 2)]
            d["loc"] = {"kind": "party", "key": None}
            d["backstory"] += " They joined you on the road, swearing to see the journey through."
            self._register(d)
            self._write(d)
            party.append(nid)
        player.party = party
        self.s.creatures.spawn_pet(player, rng)

    # ================================================================== registry & files
    def _summary(self, d):
        tags = d.get("tags", {})
        mind = d.get("mind") or {}
        rel = mind.get("rel", {})
        top = sorted(rel.items(), key=lambda kv: -(abs(kv[1].get("like", 0)) + kv[1].get("romance", 0)))[:12]
        return {"id": d["id"], "name": d["name"], "first": d["first"], "town": d.get("town"), "sex": d["sex"], "age": d.get("age", 30),
                "prof": d.get("profession"), "home": (d.get("home") or {}).get("key"), "job": (d.get("job") or {}).get("key"),
                "alive": d.get("state") != "dead", "state": d.get("state", "background"), "loc": d.get("loc") or {"kind": "home", "key": None},
                "wallet": d.get("wallet", 0.0), "tags": {k: tags.get(k, 0.0) for k in ("hardworking", "lazy", "outgoing", "greedy", "pious",
                                                                                       "impulsive", "aggressive", "romantic", "adventurous",
                                                                                       "community", "flirtatious", "kind", "shy")},
                "sc": d.get("stats", {}).get("self_control", 0.5), "courage": d.get("stats", {}).get("courage", 0.5),
                "loyal": d.get("values", {}).get("loyalty", 0.5), "orient": d.get("orientation", "hetero"),
                "needs": {"hunger": 0.2, "thirst": 0.2, "energy": 0.8, "social": 0.6, "fun": 0.6, "affection": 0.6, "purpose": 0.6},
                "rel": {k: [round(v.get("like", 0), 3), round(v.get("romance", 0), 3), round(v.get("attraction", 0), 3)] for k, v in top},
                "partner": (d.get("family") or {}).get("spouse"), "preg": (d.get("body") or {}).get("pregnant"),
                "kin": [x for x in [(d.get("family") or {}).get("mother"), (d.get("family") or {}).get("father")] if x] +
                       list((d.get("family") or {}).get("children", [])) + list((d.get("family") or {}).get("siblings", [])),
                "sched": d.get("sched"), "role": d.get("role"), "party": d.get("party", False), "fav": d.get("favorite", False),
                "fert": d.get("phen", {}).get("health", {}).get("fertility", 0.5), "travel": None, "pos": d.get("pos"),
                "culture": d.get("culture"), "wants_player": 0.0}

    def _register(self, d):
        sm = self._summary(d)
        self.index[d["id"]] = sm
        if sm["town"]:
            self.by_town.setdefault(sm["town"], []).append(d["id"])

    def _path(self, nid):
        return os.path.join(self.dir, nid + ".json")

    def _write(self, d):
        dd = dict(d)
        dd.pop("phen", None)  # recomputed from genome and age on load
        writer.write_json(self._path(d["id"]), dd)

    def load_record(self, nid):
        if nid in self.active:
            return self.active[nid].to_json()
        try:
            queued = writer.pending(self._path(nid))
            if queued is not None:
                return json.loads(queued)
            with open(self._path(nid), "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def count(self):
        return sum(1 for s in self.index.values() if s["alive"])

    def save(self, full=False):
        for n in list(self.active.values()):
            n.d["habits"] = self.brains[n.id].to_json() if n.id in self.brains else n.d.get("habits")
            if n.alive:
                self.sync_record(n)               # exact place, what they're doing, needs, wallet... in the index too
            elif n.d.get("corpse") and self.index.get(n.id) is not None:
                self.index[n.id]["corpse"] = dict(n.d["corpse"])
                self._note_loose(n.id, n.d["corpse"].get("pos"))
            self._write(n.to_json())
        gen = getattr(self, "_pop_gen", None)
        if gen is not None:
            # a town being peopled is finished first: its records and the building claims are saved together
            try:
                for _ in gen:
                    pass
            except Exception:
                errors.report("raising the people of a woken town")
            self._pop_gen = None
            if getattr(self, "pop_q", None):
                self.pop_q.pop(0)
        idx = {"next_id": self.next_id, "index": self.index, "stats": self.stats}
        if getattr(self, "pop_q", None):
            idx["pop_q"] = list(self.pop_q)              # towns woken but not yet peopled (raised again after a reload)
        writer.write_json(os.path.join(self.dir, "_index.json"), idx)

    # ------------------------------------------------------------------ keeping records true to the living person
    def _loc_of(self, n):
        sm = self.index.get(n.id) or {}
        e = self.s.townreg.building_at(n.pos[0], n.pos[2])
        kind = "street"
        if e is not None:
            if e["key"] in (sm.get("home"), (n.d.get("home") or {}).get("key")):
                kind = "home"
            elif e["key"] in (sm.get("job"), (n.d.get("job") or {}).get("key")):
                kind = "work"
            else:
                kind = "visit"
        return {"kind": kind if not n.d.get("party") else "party", "key": e["key"] if e else None}

    def _context(self, n):
        """What they are doing at this moment - so a loaded game picks up exactly where it left off."""
        ctx = {"t": round(self.now(), 1), "sleeping": bool(n.sleeping), "sitting": list(n.sitting) if n.sitting else None,
               "anim": n.anim, "pose": n.pose, "held": n.held, "crouch": bool(n.crouch), "yaw": round(n.yaw, 3)}
        br = self.brains.get(n.id)
        cur = br.current if br else None
        if cur is not None:
            ok = (str, int, float, bool, type(None), list, tuple, dict)
            ctx["act"] = cur.name
            ctx["kw"] = {k: v for k, v in (cur.kw or {}).items() if isinstance(v, ok)}
            ctx["phase"] = getattr(cur, "phase", None)
            a = getattr(cur, "a", None)
            if isinstance(a, dict):
                ctx["anchor"] = a
        return ctx

    def sync_record(self, n):
        """Bring a living person's record and index entry in step with them: exact position, where they are, what
        they're doing, needs, wallet and relationships.  Done on every save, when they go to the background, and
        now and then during play - so nothing about them is ever older on disk than in the world."""
        n.d["loc"] = self._loc_of(n)
        n.d["ctx"] = self._context(n)
        n.to_json(full=False)
        sm = self.index.get(n.id)
        if sm is None:
            return
        sm.update(self._summary(n.d))
        sm["needs"] = {"hunger": n.body.hunger, "thirst": n.body.thirst, "energy": n.body.energy,
                       "social": n.mind.needs["social"], "fun": n.mind.needs["fun"], "affection": n.mind.needs["affection"],
                       "purpose": n.mind.needs["purpose"]}
        sm["pos"] = [round(v, 3) for v in n.pos]
        sm["pos_valid"] = True
        # held (on a chain, or shut in and knowing it): nobody walks them home while the player is away
        st = getattr(n, "situ", None) or {}
        held = bool(n.d.get("collar")) or bool(n.d.get("display")) or \
            ((n.d.get("captive") or {}).get("b", 0) >= 0.3 and st.get("encl") is not None)
        if held:
            sm["pinned"] = True
        else:
            sm.pop("pinned", None)
        if n.d.get("display"):
            sm["display"] = list(n.d["display"]["at"])      # held in a Display Stand's field: where (sim/display.py)
        else:
            sm.pop("display", None)
        self._note_loose(n.id, sm["pos"])

    def _note_loose(self, nid, pos):
        """Keep track of who is somewhere away from their own town: the activation pass only looks through the towns
        near the player, so these are looked for by where they actually are."""
        sm = self.index.get(nid) or {}
        t = self.s.town_by_id.get(sm.get("town"))
        if pos and (t is None or math.hypot(pos[0] - t["x"], pos[2] - t["z"]) > t["r"] * 1.3):
            self.loose.add(nid)
        else:
            self.loose.discard(nid)

    def _resume(self, n, ctx):
        """Pick up what they were doing when the game was saved (asleep in bed, sitting, at work...)."""
        br = self.brains.get(n.id)
        cls = A.GROUP.get(ctx.get("act") or "")
        if br is None or cls is None:
            return
        try:
            act = cls(**(ctx.get("kw") or {}))
        except TypeError:
            return
        anchor = ctx.get("anchor")
        if ctx.get("phase") == "do" and isinstance(act, A.AtAnchor) and isinstance(anchor, dict):
            if not self.anchor_ok(anchor):
                return
            act.a = anchor
            act.d = random.uniform(*act.dur)
            act.phase = "do"
            br.current = act
            br.current_group = act.group
            br.cur_score0 = 1.0
            br.started_t = self.now()
            br.start_state = br.snapshot_state()
            n.d["activity"] = act.label
            act.on_arrive(n, self)
            if ctx.get("yaw") is not None and not n.sleeping:
                n.yaw = ctx["yaw"]
            return
        if ctx.get("act") in ("follow", "work", "vend", "patrol", "hide", "warm_up", "socialize", "travel", "disoriented", "leashed",
                              "displayed"):
            br.switch(act, self)


    def restore(self):
        writer.flush()                    # read back what was just saved, not an older copy
        try:
            with open(os.path.join(self.dir, "_index.json"), "r", encoding="utf-8") as f:
                idx = json.load(f)
        except (OSError, ValueError):
            idx = {"index": {}}
        self.index = idx.get("index", {})
        self.next_id = idx.get("next_id", len(self.index) + 1)
        self.pop_q = [tid for tid in idx.get("pop_q", []) or [] if tid in self.s.town_by_id]
        self._pop_gen = None
        self.stats.update(idx.get("stats", {}))
        self.by_town = {}
        self.resume_ids = set()
        self.loose = set()
        for nid, sm in self.index.items():
            if sm.get("town"):
                self.by_town.setdefault(sm["town"], []).append(nid)
            if sm.get("state") == "active":
                # in the world when it was saved: they come back first, exactly where they were, and the background
                # simulation leaves them alone until then
                sm["state"] = "background"
                if sm.get("alive") and sm.get("pos_valid") and sm.get("pos"):
                    sm["resume"] = True
            if sm.get("resume"):
                self.resume_ids.add(nid)
            if sm.get("alive") and sm.get("pos_valid") and sm.get("pos"):
                self._note_loose(nid, sm["pos"])
            elif not sm.get("alive") and (sm.get("corpse") or {}).get("pos"):
                self._note_loose(nid, sm["corpse"]["pos"])

    def shutdown(self):
        self.closed = True
        pool, self.bg_pool = self.bg_pool, None
        pools.retire(pool)                          # in the background; never blocks quitting

    # ================================================================== activation
    def active_chunk_centers(self):
        return [(int(n.pos[0]) >> 4, int(n.pos[2]) >> 4) for n in self.active.values() if n.d.get("party")]

    def _spawn_pos(self, sm):
        """Turn an abstract background location into a world position."""
        reg = self.s.townreg
        loc = sm.get("loc") or {}
        kind = loc.get("kind")
        if kind == "party" and sm.get("pos"):
            return sm["pos"]
        if kind in ("travel",) and sm.get("pos"):
            return sm["pos"]
        key = loc.get("key")
        e = reg.by_key.get(key) if key else None
        rec_home = sm.get("home")
        if kind == "home" and rec_home:
            e = reg.by_key.get(rec_home)
        if kind == "work" and sm.get("job"):
            e = reg.by_key.get(sm["job"])
        if e is not None:
            stands = [a.get("s") for a in e.get("anchors", []) if a.get("s")]
            if kind == "home":
                stands = [a.get("s") for a in e["anchors"] if a["k"] == "bed" and a.get("s")] or stands
            if kind == "work":
                stands = [a.get("s") for a in e["anchors"] if a["k"] in ("station", "counter") and a.get("s")] or stands
            if stands:
                st = self.rng.choice(stands)
                return [st[0] + 0.5, st[1] + 0.02, st[2] + 0.5]
            if e.get("outside"):
                o = e["outside"]
                return [o[0] + 0.5, o[1] + 0.02, o[2] + 0.5]
        t = self.s.town_by_id.get(sm.get("town"))
        if t:
            x, y, z = reg.spawn_point(t)
            return [x + self.rng.uniform(-3, 3) + 0.5, y + 0.02, z + self.rng.uniform(-3, 3) + 0.5]
        return None

    def _activation_pass(self):
        p = self.s.player
        px, pz = p.pos[0], p.pos[2]
        cand = []
        for t in self.s.towns:
            if math.hypot(t["x"] - px, t["z"] - pz) > t["r"] * 1.3 + ACTIVE_RADIUS:
                continue
            for nid in self.by_town.get(t["id"], []):
                sm = self.index.get(nid)
                if sm and not sm["alive"] and sm.get("corpse") and nid not in self.active:
                    cp = sm["corpse"].get("pos")
                    if cp and math.hypot(cp[0] - px, cp[2] - pz) < ACTIVE_RADIUS:
                        self.wake_corpse(nid)      # a body lies where it fell
                    continue
                if not sm or not sm["alive"] or nid in self.active or sm.get("state") == "capsule":
                    continue
                if sm.get("exp"):
                    continue                        # explorers v2: out on an expedition (sim/explorers.py brings them in)
                if sm.get("loc", {}).get("kind") == "travel" and sm.get("travel"):
                    continue
                pos = sm.get("pos") if sm.get("state") == "background" and sm.get("pos_valid") else None
                if pos is None:
                    e = self.s.townreg.by_key.get(sm.get("home") if sm["loc"].get("kind") == "home" else (sm["loc"].get("key") or sm.get("home") or ""))
                    if e:
                        pos = [(e["x0"] + e["x1"]) / 2.0, e["y"], (e["z0"] + e["z1"]) / 2.0]
                    else:
                        pos = [t["x"], 64, t["z"]]
                d = math.hypot(pos[0] - px, pos[2] - pz)
                if d < ACTIVE_RADIUS:
                    cand.append((d, nid))
        # people who were in the world when the game was saved, and people away from their own town: wherever they are
        for nid in list(self.resume_ids | self.loose):
            sm = self.index.get(nid)
            if sm is None or nid in self.active or sm.get("state") == "capsule":
                self.resume_ids.discard(nid)
                self.loose.discard(nid)
                continue
            if sm.get("exp") and sm.get("alive"):
                continue                            # explorers v2: out on an expedition (sim/explorers.py brings them in)
            if not sm.get("alive"):
                cp = (sm.get("corpse") or {}).get("pos")
                if not cp:
                    self.loose.discard(nid)
                elif math.hypot(cp[0] - px, cp[2] - pz) < ACTIVE_RADIUS:
                    self.wake_corpse(nid)
                continue
            pos = sm.get("pos") if sm.get("pos_valid") else None
            if pos is None:
                self.resume_ids.discard(nid)
                sm.pop("resume", None)
                self.loose.discard(nid)
                continue
            d = math.hypot(pos[0] - px, pos[2] - pz)
            if d < ACTIVE_RADIUS:
                cand.append((d - (1000.0 if nid in self.resume_ids else 0.0), nid))
            elif nid in self.resume_ids and d > RELEASE_RADIUS:
                self.resume_ids.discard(nid)            # the player went elsewhere: back to their life in the background
                sm.pop("resume", None)
        # party members and travellers arriving near the player
        for nid in p.party:
            if nid not in self.active and nid in self.index and self.index[nid]["alive"] and self.index[nid].get("state") != "capsule":
                cand.append((0.0, nid))
        for nid, sm in self.index.items():
            if sm.get("travel") and sm["travel"].get("to_player") and sm["alive"] and nid not in self.active and sm.get("state") != "capsule":
                tp = sm.get("pos")
                if tp and math.hypot(tp[0] - px, tp[2] - pz) < ACTIVE_RADIUS:
                    cand.append((1.0, nid))
        cand.sort()
        seen = set()
        for d, nid in cand:
            if len(self.active) >= MAX_ACTIVE:
                break
            if nid in seen:
                continue
            seen.add(nid)
            self.activate(nid)

    def activate(self, nid, at=None, ground=False):
        """Bring someone into the world: where they were when last seen (exactly), at `at`, or where their background
        life puts them - on the nearest safe place to stand (ground: only on the ground itself, never up a tree or in
        the water - an expedition's people out in the wild, see sim/explorers.py)."""
        sm = self.index.get(nid)
        if sm is None or nid in self.active or (sm.get("state") == "capsule" and at is None):
            return None
        d = self.load_record(nid)
        if d is None:
            return None
        exact = at is None and bool(sm.get("pos_valid")) and bool(sm.get("pos"))
        pos = list(at) if at is not None else (list(sm["pos"]) if exact else self._spawn_pos(sm))
        if pos is None:
            return None
        cx, cz = int(pos[0]) >> 4, int(pos[2]) >> 4
        if self.s.world.get_chunk(cx, cz) is None:
            self.s.world.request(cx, cz)
            return None
        # apply background changes recorded in the summary
        d["age"] = sm.get("age", d.get("age"))
        d["wallet"] = sm.get("wallet", d.get("wallet", 0))
        d["loc"] = sm.get("loc")
        npc = NPC(d)
        npc.refresh_phenotype()
        for k in ("hunger", "thirst", "energy"):
            if k in sm.get("needs", {}):
                setattr(npc.body, k, sm["needs"][k])
        for k in ("social", "fun", "affection", "purpose"):
            if k in sm.get("needs", {}):
                npc.mind.needs[k] = sm["needs"][k]
        for oid, (lk, rm, at) in (sm.get("rel") or {}).items():
            r = npc.mind.rel_of(oid)
            r["like"], r["romance"], r["attraction"] = lk, rm, max(r.get("attraction", 0), at)
        if sm.get("preg") and not npc.body.pregnant:
            npc.body.pregnant = sm["preg"]
        ctx = d.get("ctx") if exact else None
        resting = bool(ctx and (ctx.get("sleeping") or ctx.get("sitting")))
        # land on a safe standable cell - unless this is exactly where they stood (or lay) when last seen
        if not exact or (not resting and nav.embedded(self.s.world, pos)):
            cell = nav.nearest_standable(self.s.world, int(math.floor(pos[0])), int(math.floor(pos[1])), int(math.floor(pos[2])), 3,
                                         ground=ground)
            if cell:
                pos = [cell[0] + 0.5, (nav.surface(self.s.world, *cell) or cell[1]) + 0.01, cell[2] + 0.5]
        npc.pos = pos
        if exact and d.get("yaw") is not None:
            npc.yaw = d["yaw"]
        npc.state = "active"
        self.outgrow(npc)                          # grew up in the background: into clothes for their age before anyone sees them
        first = not d.get("spawned")
        if first:
            d["spawned"] = self.s.clock.t
        self.active[nid] = npc
        self.brains[nid] = Brain(npc)
        sm["state"] = "active"
        sm.pop("resume", None)
        self.resume_ids.discard(nid)
        self.stats["activated"] += 1
        npc.closes_doors = npc.tags.get("neat", 0) > 0.2 or npc.tags.get("disciplined", 0) > 0.3
        npc.next_think = self.s.clock.t + self.rng.uniform(0.1, 1.5)
        if ctx and npc.alive:
            try:
                self._resume(npc, ctx)
            except Exception:
                errors.report("resuming what someone was doing", who=npc.id)
        return npc

    # ================================================================== capsules (creative mode)
    CAPSULE_MAX = 6

    def capture(self, nid):
        """Creative mode: draw a person into a capsule.  They leave the world - and time stands still for them -
        until they are set down again.  Returns the canister entry, "full", or None."""
        n = self.active.get(nid)
        p = self.s.player
        if n is None or not n.alive:
            return None
        if len(p.capsules) >= self.CAPSULE_MAX:
            return "full"
        if n.d.get("display") and getattr(self.s, "displays", None) is not None:
            self.s.displays.release_for_capture(n)      # J on someone held in a Display Stand: out of the field, into the capsule
        now = self.now()
        br = self.brains.pop(nid, None)
        if br:
            br.finish(self, interrupted=True)
            n.d["habits"] = br.to_json()
        self.engaged.pop(nid, None)
        self.convos.pop(nid, None)
        for k, c in list(self.convos.items()):
            if c.get("with") == nid:
                self.convos.pop(k, None)
        if nid in p.party:
            p.party.remove(nid)
            n.d["party"] = False
        n.sleeping = False
        n.sitting = None
        pos = [round(v, 2) for v in n.pos]
        n.d["capsule"] = {"t": round(now, 1), "from": pos, "town": n.town}
        self.active.pop(nid, None)
        n.state = "capsule"
        self._write(n.to_json())
        sm = self.index.get(nid)
        if sm is not None:
            sm.update(self._summary(n.d))
            sm["needs"] = {"hunger": n.body.hunger, "thirst": n.body.thirst, "energy": n.body.energy,
                           "social": n.mind.needs["social"], "fun": n.mind.needs["fun"],
                           "affection": n.mind.needs["affection"], "purpose": n.mind.needs["purpose"]}  # time stands still for them
            sm["state"] = "capsule"
            sm["party"] = False
        entry = {"id": nid, "name": n.name, "app": n.appearance(), "t": round(now, 1)}
        p.capsules.append(entry)
        self.s.app.broadcast({"t": "fx", "kind": "capsule_in", "id": nid, "pos": pos})
        return entry

    def release_capsule(self, cell, nid=None):
        """Set a person from the canister down at a cell (like placing a block): the one chosen with Page Up / Page
        Down (nid), else the last one caught.  They come out dazed: they don't know how they got here.  Returns the
        NPC, or None if there's no room there."""
        p = self.s.player
        if not p.capsules:
            return None
        w = self.s.world
        st = nav.nearest_standable(w, int(cell[0]), int(cell[1]), int(cell[2]), 2)
        if st is None:
            return None
        if self.occupies(st[0], st[1], st[2]):
            # never inside someone else: the nearest free spot around it
            free = None
            for r in (1, 2):
                for dx in range(-r, r + 1):
                    for dz in range(-r, r + 1):
                        c = nav.nearest_standable(w, st[0] + dx, st[1], st[2] + dz, 1)
                        if c and not self.occupies(c[0], c[1], c[2]) and (free is None or math.dist(c, st) < math.dist(free, st)):
                            free = c
                if free:
                    break
            if free is None:
                return None
            st = free
        entry = next((c for c in p.capsules if c["id"] == nid), None) or p.capsules[-1]
        nid = entry["id"]
        sm = self.index.get(nid)
        if sm is None or not sm.get("alive"):
            p.capsules.pop()
            return None
        sm["state"] = "background"
        n = self.activate(nid, at=[st[0] + 0.5, st[1], st[2] + 0.5])
        if n is None:
            sm["state"] = "capsule"
            return None
        p.capsules.remove(entry)
        now = self.now()
        # they come out awake - dazed and unsteady, but on their feet (not lying there as they were caught)
        n.body.unconscious = False
        n.body.consciousness = max(n.body.consciousness, 0.7)
        n.sleeping = False
        n.sitting = None
        caught = n.d.pop("capsule", None) or {}
        n.d["placed"] = {"t": now, "by": p.id, "how": "capsule", "from": caught.get("from")}   # someone put them here
        SIT.mark(n)
        n.d["loc"] = {"kind": "street", "key": None}
        n.yaw = self.rng.uniform(-math.pi, math.pi)
        n.vel = [0.0, 0.0, 0.0]
        far = caught.get("from") and math.dist(caught["from"], n.pos) > 30
        courage = n.stats.get("courage", 0.5)
        n.mind.feel("surprise", 0.9, None, "everything went dark, and now I'm somewhere else", None, now)
        n.mind.feel("fear", 0.25 + 0.35 * (1.0 - courage), None, "I don't know how I got here", None, now)
        n.mind.feel("anxiety", 0.3, None, "my head is spinning", None, now)
        n.mind.remember(now, "uncanny", "I was pulled into the dark and set down %s" % ("somewhere else entirely" if far else "a little way off"),
                        p.id, [round(v) for v in n.pos], -0.4, 0.9, tags=["uncanny", "capsule"])
        self.say(n, self.rng.choice(["Wh-where am I?", "What... what just happened?", "My head... everything's spinning.",
                                     "How did I get here?"]))
        br = self.brains.get(nid)
        if br:
            br.switch(A.Disoriented(dur=self.rng.uniform(8.0, 14.0)), self)
        n.d["app_v"] = n.d.get("app_v", 0) + 1
        self.s.app.broadcast({"t": "fx", "kind": "capsule_out", "id": nid, "pos": [round(v, 2) for v in n.pos]})
        return n

    def check_capsules(self):
        """Keep the canister and the people in it in step (a save from before capsules, or one edited by hand)."""
        p = self.s.player
        held = {c["id"] for c in p.capsules}
        for c in list(p.capsules):
            sm = self.index.get(c["id"])
            if sm is None or not sm.get("alive"):
                p.capsules.remove(c)
            elif sm.get("state") != "capsule" and c["id"] not in self.active:
                sm["state"] = "capsule"
        for nid, sm in self.index.items():
            if sm.get("state") == "capsule" and nid not in held:
                sm["state"] = "background"            # nobody holds their capsule any more: back to their life

    def release(self, nid):
        npc = self.active.pop(nid, None)
        if npc is None:
            return
        if not npc.alive:
            sm = self.index.get(nid)
            if sm is not None:
                sm["state"] = "dead"
                sm["corpse"] = dict(npc.d["corpse"]) if npc.d.get("corpse") else None
                self._note_loose(nid, (sm["corpse"] or {}).get("pos"))
            self.brains.pop(nid, None)
            self._write(npc.to_json())
            return
        npc.state = "background"
        sm = self.index.get(nid)
        self.sync_record(npc)                      # first, while the brain still knows what they're doing
        br = self.brains.pop(nid, None)
        if br:
            br.finish(self, interrupted=True)
            npc.d["habits"] = br.to_json()
        self._write(npc.to_json())
        if sm is not None:
            sm["state"] = "background"
        self.stats["released"] += 1

    # ================================================================== main loop
    def step(self, dt):
        s = self.s
        now = s.clock.t
        self.timer += dt
        self.swarm.step(dt)
        if self.timer >= 1.0:
            self.timer = 0.0
            self._activation_pass()
            p = s.player
            for nid in list(self.active):
                n = self.active[nid]
                if n.d.get("party") and nid in p.party:
                    # followers who fell far behind (fast travel, teleport, falling) catch up out of sight
                    if not n.d.get("party_wait") and n.alive and math.dist(n.pos, p.pos) > 48:
                        ang = self.rng.uniform(0, math.tau)
                        self.teleport_near(n, (p.pos[0] - math.sin(p.yaw) * -4 + math.cos(ang) * 2, p.pos[1],
                                               p.pos[2] - math.cos(p.yaw) * -4 + math.sin(ang) * 2))
                        n.vel = [0.0, 0.0, 0.0]
                        br = self.brains.get(nid)
                        if br and br.current:
                            br.finish(self, interrupted=True)
                    continue
                if math.hypot(n.pos[0] - p.pos[0], n.pos[2] - p.pos[2]) > RELEASE_RADIUS:
                    self.release(nid)
            self.noises = [x for x in self.noises if now - x.t < 6.0]
            self.sync_t = getattr(self, "sync_t", 0) + 1
            if self.sync_t >= 30:                 # every half minute the index follows the living (cheap)
                self.sync_t = 0
                for n in list(self.active.values()):
                    if n.alive:
                        self.sync_record(n)
            if now - self.light_t > 5:
                self.light_cache = {}
                self.light_t = now
        gh = dt * s.clock.scale / 50.0
        # path planning shares a node budget per tick (searches continue over the next ticks), and the update
        # order rotates so nobody waits behind the same people every tick
        self.path_left = PATH_BUDGET
        self.situ_left = SITU_BUDGET
        items = list(self.active.items())
        if items:
            k = self.s.tick_n % len(items)
            items = items[k:] + items[:k]
        for nid, n in items:
            try:
                self._update_npc(n, dt, gh, now)
                if nid in self._failing:
                    del self._failing[nid]
            except Exception:
                errors.report("npc update", who=nid)
                self._npc_failed(n)
        try:
            self._leash_step(dt)
        except Exception:
            errors.report("the collar chain")
        if nav.door_occupied is None or getattr(nav.door_occupied, "__self__", None) is not self:
            self._install_hooks()
        try:
            SOCIETY.separate(self, dt)          # personal space: bodies never stand inside one another
        except Exception:
            errors.report("personal space")
        self._background(dt)
        if getattr(self, "pop_q", None):
            self._populate_step()
        while self.birth_q:
            ev = self.birth_q.pop(0)
            self._birth(ev)

    def _install_hooks(self):
        nav.door_occupied = self.door_occupied
        nav.door_key = self._door_key
        nav.door_rattled = self._door_rattled

    # "Pause meters" (admin toggle beside God mode): the passage of time stops wearing this person's meters down.
    # Their needs can still get better (eating, drinking, sleep, a good talk) but never worse; nothing else
    # changes - no protection, no healing, and no feelings about it (they don't know).
    PAUSE_LOW = ("hunger", "thirst", "bladder", "dehyd", "starve")     # body meters where more is worse
    PAUSE_HIGH = ("energy", "hygiene")                                 # body meters where more is better

    def pause_meters(self, n, on):
        if on:
            b = n.body
            hold = {k: round(getattr(b, k, 0.0), 4) for k in self.PAUSE_LOW + self.PAUSE_HIGH}
            hold["needs"] = {k: round(v, 4) for k, v in n.mind.needs.items()}
            hold["company"] = round(n.mind.company, 4)
            hold["alone_t"] = round(n.mind.alone_t, 1)
            n.d["paused"] = hold
        else:
            n.d.pop("paused", None)

    def _hold_meters(self, n):
        hold = n.d.get("paused")
        if not hold:
            return
        b = n.body
        for k in self.PAUSE_LOW:
            if k in hold:
                v = min(hold[k], getattr(b, k, hold[k]))
                hold[k] = v
                setattr(b, k, v)
        for k in self.PAUSE_HIGH:
            if k in hold:
                v = max(hold[k], getattr(b, k, hold[k]))
                hold[k] = v
                setattr(b, k, v)
        needs = hold.setdefault("needs", {})
        for k, v in n.mind.needs.items():
            hv = max(needs.get(k, v), v)
            needs[k] = hv
            n.mind.needs[k] = hv
        if "company" in hold:
            n.mind.company = hold["company"]
        if "alone_t" in hold:
            hold["alone_t"] = min(hold["alone_t"], n.mind.alone_t)
            n.mind.alone_t = hold["alone_t"]

    def _npc_failed(self, n):
        """Someone's update raised. After a few in a row, let go of what they were doing (a broken action or
        path must not hold them frozen); the next decision starts afresh. The error itself is reported once."""
        k = self._failing.get(n.id, 0) + 1
        self._failing[n.id] = k
        if k == 3 or k % 200 == 0:
            br = self.brains.get(n.id)
            try:
                if br is not None and br.current is not None:
                    n.debug["recovered"] = "dropped %s after repeated errors" % br.current.name
                    br.finish(self, interrupted=True)
            except Exception:
                if br is not None:
                    br.current = None
            if br is not None:
                br.interrupt = None

    def _update_npc(self, n, dt, gh, now):
        self._update_npc_inner(n, dt, gh, now)
        if n.alive and n.d.get("collar") and n.d["collar"].get("hook"):
            self._tether(n, dt)
        if n.alive and n.d.get("paused"):
            self._hold_meters(n)

    def _update_npc_inner(self, n, dt, gh, now):
        if not n.alive:
            if n.state != "dead":
                self._death(n, n.body.cause_of_death or "unknown")
            self._corpse(n, dt, now)
            return
        if n.d.get("display") and getattr(self.s, "displays", None) is not None:
            return self.s.displays.update_held(n, dt, gh, now)     # held in a Display Stand's field (sim/display.py)
        env = self.s.weather.env_at(n.pos)
        env["warmth"] = C.outfit_warmth(n.outfit)
        if getattr(n, "near_fire", False):
            env["near_fire"] = True
        if getattr(n, "blanket", False) or n.sleeping:
            env["blanket"] = True
        env["exertion"] = 0.75 if n.anim == "run" else (0.3 if n.anim in ("work", "hammer", "chop", "mine", "build", "farm") else 0.08)
        if n.is_god():
            n.body.hunger = n.body.thirst = 0.0
            n.body.energy = max(n.body.energy, 0.5)
        bp = n.body.pregnant
        if bp and bp.get("due") and bp.get("t0") is not None and bp["due"] > bp["t0"]:
            n.preg = max(0.0, min(1.0, (now - bp["t0"]) / (bp["due"] - bp["t0"])))
        else:
            n.preg = 0.0
        if n.d.get("no_food"):
            # admin: food and water switched off for them - never hungry or thirsty, nothing else touched
            n.body.hunger = n.body.thirst = 0.0
            n.body.dehyd = n.body.starve = 0.0
        evs = n.body.tick(dt * self.s.clock.scale, env, gh)
        if n.d.get("no_food"):
            n.body.hunger = n.body.thirst = 0.0         # held at nothing after the body's tick too
        for e in evs:
            if e == "death":
                self._death(n, n.body.cause_of_death)
                return
            if e == "faint":
                self.say(n, None)
                n.anim = "faint"
            if e == "vomit":
                n.anim = "vomit"
                self.s.app.broadcast({"t": "fx", "kind": "vomit", "id": n.id})
        n.mind.decay(dt)
        # ageing (toggle: with ageing off people still grow up to 25, then stop)
        if self.s.aging or n.age < 25.0:
            n.age += dt * self.s.clock.scale / YEAR
            if n.age >= 25.0 and not self.s.aging:
                n.age = 25.0
        if int(now) % 5 == 0 and int(now - dt) % 5 != 0:
            self.outgrow(n)                       # grown out of their clothes (a newborn's at two)?  A few lookups, mostly
            ctx_flags = self._need_ctx(n)
            n.mind.tick_needs(5 * self.s.clock.scale / 50.0, ctx_flags)
            n.mind.intents.tick(now, 5 * self.s.clock.scale / 50.0)
            if n.body.pregnant and now >= n.body.pregnant.get("due", 1e18):
                self.birth_q.append({"mother": n.id, "father": n.body.pregnant.get("father"), "t": now})
                n.body.pregnant = None
        if n.body.unconscious:
            n.anim = "unconscious"
            n.vel[0] = n.vel[2] = 0.0
            p, v, og, _ = nav.move_entity(self.s.world, n.pos, n.vel, dt)
            n.pos, n.vel, n.on_ground = p, v, og
            return
        # senses
        if now >= n.next_perceive:
            n.next_perceive = now + SIT.perceive_mod(n)[2]          # quicker looks while frantic
            self._perceive(n, now)
            try:
                SIT.update(self, n, now)          # where am I - can I get out - who else is here like me?
            except Exception:
                errors.report("situation awareness", who=n.id)
            self._unstick(n)
            last = getattr(n, "soc_last", now)
            n.soc_last = now
            SOCIETY.update_company(self, n, max(0.0, min(5.0, now - last)))
            if now >= getattr(n, "next_observe", 0.0):
                n.next_observe = now + 2.5
                SOCIETY.observe(self, n, now)
        # touch sensations from the nervous system
        if n.body.sensations:
            sens, n.body.sensations = n.body.sensations, []
            for ev in sens:
                self._feel(n, ev, now)
        br = self.brains.get(n.id)
        if br is None:
            return
        if self.engaged.get(n.id, 0) > now and self.wont_stop_for_player(n):
            self.engaged[n.id] = 0                 # something more pressing than the player: back to it
        if self.engaged.get(n.id, 0) > now:
            # stopped to talk to the player: face them
            n.look = ("ent", self.s.player.id)
            dx, dz = self.s.player.pos[0] - n.pos[0], self.s.player.pos[2] - n.pos[2]
            n.yaw = math.atan2(-dx, -dz)
            n.vel[0] = n.vel[2] = 0.0
            if n.anim in ("walk", "run"):
                n.anim = "idle"
        else:
            if now >= n.next_think or br.interrupt:
                n.next_think = now + self.rng.uniform(1.2, 2.5)
                br.decide(self, force=bool(br.interrupt))
                br.interrupt = None
            br.step(self, dt)
        if br.current is None or (br.current and br.current.mover is None and br.current.name not in ("sleep", "sit")):
            # gravity when standing still
            if not n.sitting and not n.sleeping and getattr(n, "clinging", False):
                n.vel = [0.0, 0.0, 0.0]          # holding on up a scaffold or a ladder (a builder at work up there)
                n.fall_start = None
            elif not n.sitting and not n.sleeping:
                n.vel[0] *= 0.5
                n.vel[2] *= 0.5
                p, v, og, _ = nav.move_entity(self.s.world, n.pos, n.vel, dt, h=nav.DUCK_H if n.crouch else nav.STAND_H)
                if og and n.fall_start is not None:
                    self._landed(n)
                if not og and nav.is_ladder(self.s.world, int(math.floor(p[0])), int(math.floor(p[1] + 0.05)), int(math.floor(p[2]))):
                    v[1] = max(v[1], -0.9)        # on a ladder or scaffolding people climb down; they don't fall
                    n.fall_start = None
                n.pos, n.vel, n.on_ground = p, v, og
        self._track_fall(n)
        n.expression = n.mind.expression()
        face = {"cry": ("crying", 1.0), "despair": ("crying", 1.0), "cheer": ("happy", 1.0), "giddy": ("happy", 0.8),
                "rage": ("angry", 1.0), "sulk": ("bored", 0.8)}.get(n.anim)
        if face:
            n.expression = face
        elif getattr(n.body, "cold_stress", 0) > 0.7 and n.expression[1] < 0.4:
            n.expression = ("uneasy", 0.6)
        # ducking when the ceiling is low
        c = (int(math.floor(n.pos[0])), int(math.floor(n.pos[1] + 0.05)), int(math.floor(n.pos[2])))
        s_ = n.pos[1]
        hr = nav.headroom(self.s.world, c[0], c[1], c[2], s_)
        n.duck = hr < nav.STAND_H
        if n.duck:
            n.crouch = True
        if n.speech and now - n.speech_t > 6:
            n.speech = None

    def _track_fall(self, n):
        """Where a fall starts and where it ends.  Anyone in a ladder or scaffolding cell - climbing down it along a
        path, holding on, whatever they are doing and whatever the last step said about the ground under them - is not
        falling: a fall starts where they let go (a short drop off the foot of a column is no fall that hurts)."""
        if getattr(n, "clinging", False) or nav.is_ladder(self.s.world, int(math.floor(n.pos[0])), int(math.floor(n.pos[1] + 0.05)),
                                                          int(math.floor(n.pos[2]))):
            n.fall_start = None
        elif not n.on_ground and n.fall_start is None and n.vel[1] < -1:
            n.fall_start = n.pos[1]
        if n.on_ground and n.fall_start is not None:
            self._landed(n)

    def _landed(self, n):
        h = n.fall_start - n.pos[1] if n.fall_start is not None else 0
        n.fall_start = None
        if h > 3.5:
            part = self.rng.choice(["l_shin", "r_shin", "l_foot", "r_foot", "l_thigh", "r_thigh"])
            ev = n.body.hit(part, (h - 3.2) * 5.0, "fall", None, self.rng)
            n.mind.feel("fear", 0.3, None, "I fell", None, self.s.clock.t)
            self.shout(n, "Argh!", "scream")

    def _unstick(self, n):
        """Safety net: a body found inside solid blocks (pushed into a fence, spawned in furniture) steps out
        to the nearest free place to stand.  Sitting and lying people are placed on purpose and left alone."""
        if n.sitting or n.sleeping or n.body.unconscious or not n.alive:
            n.stuck_in = 0
            return
        if nav.embedded(self.s.world, n.pos):
            n.stuck_in = getattr(n, "stuck_in", 0) + 1
            if n.stuck_in >= 3:                      # about a second inside geometry
                c = self._free_place(n)
                if c:
                    ok = nav.node_ok(self.s.world, *c)
                    n.pos = [c[0] + 0.5, ok[0] if ok else c[1], c[2] + 0.5]
                    n.vel = [0.0, 0.0, 0.0]
                    br = self.brains.get(n.id)
                    if br and br.current is not None:
                        br.current.mover = None
                        br.current.search = None
                n.stuck_in = 0
        else:
            n.stuck_in = 0

    def _free_place(self, n):
        """The nearest free place to stand (within 3) for someone found inside blocks - for a builder never one inside
        their building that the rest of it will close over (out of the eaves into the attic of a roof going up)."""
        w = self.s.world
        x, y, z = int(math.floor(n.pos[0])), int(math.floor(n.pos[1])), int(math.floor(n.pos[2]))
        br = self.brains.get(n.id)
        act = br.current if br is not None else None
        if act is None or act.name != "build" or not getattr(act, "proj", None) or getattr(act, "tid", None) is None:
            return nav.nearest_standable(w, x, y, z, 3)
        shut = self.s.townreg.closed_over(act.tid, act.proj)
        best = None
        for dy in range(-3, 4):
            for dx in range(-3, 4):
                for dz in range(-3, 4):
                    ok = nav.node_ok(w, x + dx, y + dy, z + dz)
                    if ok and ok[1] >= nav.STAND_H and not shut(x + dx, y + dy, z + dz):
                        d = dx * dx + dz * dz + dy * dy * 2
                        if best is None or d < best[0]:
                            best = (d, (x + dx, y + dy, z + dz))
        return best[1] if best else None

    def _need_ctx(self, n):
        priv = self.privacy_of(n)
        br = self.brains.get(n.id)
        g = br.current.group if br and br.current else "idle"
        others = [x for x in self.active.values() if x is not n and math.dist(x.pos, n.pos) < 4]
        loved = any(n.mind.rel.get(o.id, {}).get("romance", 0) > 0.5 or n.mind.rel.get(o.id, {}).get("kin") for o in others)
        env = self.s.weather.env_at(n.pos)
        e = self.s.townreg.building_at(n.pos[0], n.pos[2])
        return {"extravert": n.tags.get("outgoing", 0) > 0.4, "socialising": g == "social", "leisure": g == "leisure", "working": g == "work",
                "sitting": bool(n.sitting), "sleeping": n.sleeping, "cold": env.get("temp_c", 15) < 5, "wet": n.body.wet > 0.3,
                "threat": bool(self.threat_of(n)), "with_loved": loved, "piety": n.tags.get("pious", 0), "praying": n.anim == "pray",
                "beauty": e.get("beauty", 0.4) if e else 0.45, "private": priv in ("private", "home"),
                "money_ok": clamp(n.wallet / 200.0)}

    # ================================================================== perception
    def _perceive(self, n, now):
        w = self.s.world
        eye = (n.pos[0], n.pos[1] + (1.25 if n.crouch else 1.62), n.pos[2])
        daylight = self.s.clock.daylight()
        light = P.light_at(w, n.pos, daylight, self.light_cache)
        wide, keen, _ = SIT.perceive_mod(n)           # held captive, on edge: a wider eye and sharper ears
        fov = 120.0 + wide
        seen = []
        p = self.s.player
        # the player
        targets = [(p.id, p.pos, "player")] + [(o.id, o.pos, "npc") for o in self.active.values() if o is not n]
        for c in self.s.creatures.near(n.pos, 64):
            targets.append((c.id, c.pos, "creature"))
        old_aware = n.d.get("aware") or {}
        aware = {}                     # rebuilt each look: who I'm aware of right now (people out of range fade out)
        lkp = n.d.setdefault("lkp", {})             # where I last saw (or heard) each one, and when (saved with them)
        n.lkp = lkp
        sl = getattr(n, "seen_last", None)
        if sl is None or len(sl) > 64:
            sl = n.seen_last = {k: t for k, t in (sl or {}).items() if now - t < 60.0}
        if len(lkp) > 24 and int(now) % 10 == 0:
            for k in [k for k, e in lkp.items() if now - e[1] > 900.0]:
                lkp.pop(k, None)
        view_yaw = self._view_yaw(n)
        for tid, tpos, kind in targets:
            dd = math.dist(tpos, n.pos)
            if dd < 2.2 and kind != "creature":
                sl[tid] = now                     # right beside them: felt and glimpsed, whichever way they face
            # long, clear sightlines across open ground (the player and animals up to ~90 m in full daylight, other
            # people to 48 m) - always with an unbroken line of sight: never through a wall
            far = SIGHT_FAR if kind != "npc" else SIGHT_NEAR
            if dd > far + 6:
                continue
            tl = P.light_at(w, tpos, daylight, self.light_cache)
            k_field = 1.0
            if self.displayed:                    # a Display Stand's field between them (sim/display.py transmit)
                k_field, lf = self.s.displays.transmit(n.id, tid)
                tl = max(tl, lf)
            v, dist, ang = P.view_check(w, eye, view_yaw, (tpos[0], tpos[1] + 1.6, tpos[2]), (tpos[0], tpos[1] + 1.1, tpos[2]),
                                        fov, far, max(tl, light * 0.4))
            v *= k_field
            if kind == "player":
                stealth = (0.55 if p.crouch else 1.0) * (1.0 - p.skills.get("stealth", 0.15) * 0.4)
                v *= stealth
            prev = old_aware.get(tid, 0.0)
            cur = clamp(prev + v * 1.4 - 0.15) if v > 0 else max(0.0, prev - 0.08)
            if cur > 0.0:
                aware[tid] = round(cur, 3)
            if cur >= 0.6 and v > 0:
                seen.append(self._percept(n, tid, tpos, kind, dist))
                lkp[tid] = ([round(tpos[0], 2), round(tpos[1], 2), round(tpos[2], 2)], now, True)
                sl[tid] = now                         # when they last laid eyes on them (kept apart from what they heard)
        n.d["aware"] = aware
        # a gaze only follows what they can actually see: someone gone from view is looked for where they were last
        # seen, and after a few seconds not at all; a glance at a noise lasts a moment
        if n.look is not None:
            kind, val = n.look
            if kind == "ent":
                e = lkp.get(val)
                tp = self.entity_pos(val)
                if not (tp is not None and math.dist(tp, n.pos) < 2.0) and not (e and e[2] and now - e[1] < 1.2):
                    n.look = ("pos", (e[0][0], e[0][1] + 1.5, e[0][2])) if e and now - e[1] < 6.0 else None
                    n.look_t = now
            elif kind == "pos" and now - getattr(n, "look_t", now) > 4.0:
                n.look = None
        self._watched(n, aware, daylight)
        # bodies and items
        for e in self.s.entities.near(n.pos, 14):
            seen.append({"kind": "item", "id": e.id, "pos": e.pos, "item": e.item, "owner": e.owner, "dist": round(math.dist(e.pos, n.pos), 2)})
        verm = [pc for pc in seen if pc.get("vermin") and pc["dist"] < 12.0]
        if len(verm) >= 3:
            for pc in verm:                         # rats running as a pack are no pest to kick at: a danger like any other
                pc.pop("vermin", None)
                pc["pack"] = True
        n.percepts = seen
        appraise_sight(n, [x for x in seen if x["kind"] in ("person", "weapon_aimed", "corpse", "fire", "beauty", "creature")], now)
        for pc in seen:
            holder = pc.get("collared") if pc.get("kind") == "person" else None
            if holder and holder != n.id and pc["id"] != n.id:
                self._saw_collared(n, pc, holder, now)
            held = pc.get("displayed") if pc.get("kind") == "person" else None
            if held and pc["id"] != n.id and not n.d.get("display"):
                try:
                    DM.saw_displayed(self, n, pc, held, now)     # someone held in a Display Stand's field (ai/display_mind.py)
                except Exception:
                    errors.report("seeing someone in a Display Stand", who=n.id)
        # hearing: directional, louder for the anxious and at night
        sens = 1.0 + n.tags.get("anxious", 0) * 0.4 + n.mind.stress * 0.5 + (0.35 if self.s.clock.is_night() else 0.0) + keen
        heard = []
        for nz in self.noises:
            if nz.src == n.id or now - nz.t > 3.0:
                continue
            lvl, yaw, d = P.hear(w, eye, nz, sens)
            if lvl > 0.08:
                heard.append((nz.pos, lvl, nz.kind, nz.src, yaw))
                if nz.src and lvl > 0.2 and not (lkp.get(nz.src) and lkp[nz.src][2] and now - lkp[nz.src][1] < 2.0):
                    lkp[nz.src] = ([round(nz.pos[0], 2), round(nz.pos[1], 2), round(nz.pos[2], 2)], now, False)
                if nz.kind in ("gunshot", "explosion"):
                    n.mind.feel("fear", 0.35 * lvl * (1.2 - n.stats.get("courage", 0.5)), nz.src, "I heard a %s" % nz.kind, None, now)
                    br = self.brains.get(n.id)
                    if br:
                        br.interrupt = "noise"
                elif nz.kind in ("scream", "help"):
                    # someone screaming (or calling for help) is in trouble, not the trouble: the fear has no face, only a
                    # place.  A call for help is one call: it frightens - and turns heads - once, not on every look round
                    # for the seconds it hangs in the air; calls come again every few seconds for as long as someone is
                    # shut in, and heard eight times over each they left a whole neighbourhood too frightened to move
                    fresh = nz.kind != "help" or self._fresh_call(n, nz)
                    if fresh:
                        n.mind.feel("fear", 0.18 * lvl * (1.2 - n.stats.get("courage", 0.5)), None,
                                    "someone screamed" if nz.kind == "scream" else "someone was calling for help", nz.pos, now)
                    if nz.kind == "help" and nz.src:
                        n.d.setdefault("help_heard", {})[nz.src] = [round(nz.pos[0], 1), round(nz.pos[1], 1), round(nz.pos[2], 1), now]
                    br = self.brains.get(n.id)
                    if fresh and br and lvl > 0.25:
                        br.interrupt = "noise"
                elif nz.kind == "alarm" and lvl > 0.08:
                    self._heard_alarm(n, nz, lvl, now)   # "Rad hounds! Get inside!": where the danger is, and a fright
                elif nz.kind in ("lock", "rattle") and nz.src != n.id and lvl > 0.1:
                    SIT.mark(n)                    # a key turning, a handle tried: can I still get out?
                elif nz.kind == "callout" and nz.src in self.active and not n.sleeping:
                    w = 0.2 + n.tags.get("kind", 0) * 0.35 + n.tags.get("outgoing", 0) * 0.25 + max(0.0, n.mind.rel_of(nz.src).get("like", 0)) * 0.4 \
                        - (1.0 - n.mind.company) * 0.3
                    if w > 0.25:
                        n.mind.intents.add("answer", w, now, target=nz.src, data={"pos": [round(v, 1) for v in nz.pos]}, ttl=SOCIETY.GAME_HOUR * 2)
                elif nz.kind == "footsteps" and self.s.clock.is_night() and n.mind.stress > 0.3:
                    n.mind.feel("anxiety", 0.1 * lvl, nz.src, "footsteps in the dark", None, now)
                if lvl > 0.3 and n.look is None:
                    n.look = ("pos", (nz.pos[0], nz.pos[1] + 1.5, nz.pos[2]))
                    n.look_t = now
        n.heard = heard[-6:]
        # self-awareness: what am I wearing, where am I, and whose eyes are on me?  Shame comes from being
        # seen - by anyone, other people as much as the player - not merely from being out of doors
        expo = n.modesty_exposure()
        if expo > 0.25:
            priv = self.privacy_of(n)
            public = priv in ("outdoors", "public", "staff")
            eyes = n.watched if public else n.watched_str * 0.8       # at home only outsiders' eyes count
            mod = n.values.get("modesty", 0.5)
            state = "practically naked" if expo > 0.6 else "not properly dressed"
            # the feelings rise toward what this situation calls for (how bare, how many eyes - and the person's own
            # modesty and temperament through their reactivity), not without end; cover up or get away and they fade
            if eyes > 0.08:
                who = self._watcher_words(n)
                src = n.watched_by[0][0] if n.watched_by else None
                n.mind.approach("shame", expo * (0.6 + eyes * 1.4) * (0.75 + mod * 0.7), 0.22, src,
                                "I'm %s and %s can see me" % (state, who), priv, now)
                n.mind.approach("embarrassment", expo * (0.45 + eyes * 1.5) * (0.75 + mod * 0.7), 0.25, src,
                                "%s %s looking at me like this" % (who, "is" if len(n.watched_by) == 1 else "are"), priv, now)
                n.mind.approach("anxiety", expo * 0.6 * (0.6 + mod * 0.8), 0.15, None, "I have to find something to wear", priv, now)
            elif public:
                n.mind.approach("anxiety", expo * 0.9 * (0.6 + mod * 0.8), 0.12, None, "someone might see me like this", priv, now)
                n.mind.approach("embarrassment", expo * 0.35 * (0.5 + mod), 0.08, None, "anyone could come by", priv, now)
        n.debug["light"] = round(light, 2)

    @staticmethod
    def _fresh_call(n, nz):
        """Is this the first time this listener hears this particular call?  (A noise lasts a few seconds and is heard
        on every look round while it does.)"""
        last = getattr(n, "calls_heard", None)
        if last is None:
            last = n.calls_heard = {}
        if last.get(nz.src, -1e9) >= nz.t:
            return False
        last[nz.src] = nz.t
        if len(last) > 32:
            for k in sorted(last, key=last.get)[:16]:
                last.pop(k, None)
        return True

    def _saw_collared(self, n, pc, holder, now):
        """Someone in view is wearing a collar on a chain: shock, fear or anger, and - once - it is a crime they saw
        (a guard acts on it; others may report it)."""
        seen = n.d.setdefault("seen_collared", {})
        vid = pc["id"]
        if now - seen.get(vid, -1e9) < SOCIETY.GAME_HOUR * 4:
            return
        seen[vid] = now
        if len(seen) > 24:
            for k in sorted(seen, key=seen.get)[:8]:
                seen.pop(k, None)
        r = n.mind.rel.get(vid) or {}
        close = bool(r.get("kin")) or r.get("like", 0) > 0.35
        n.mind.feel("surprise", 0.5, holder, "%s is on a chain" % pc.get("name", "someone"), None, now)
        n.mind.feel("anger" if (close or n.stats.get("courage", 0.5) > 0.6) else "fear", 0.3 + (0.3 if close else 0.0), holder,
                    "someone has %s on a chain" % pc.get("name", "someone"), None, now)
        n.mind.adjust(holder, like=-0.25 - (0.3 if close else 0.0), trust=-0.3)
        SOCIETY.witnessed(self, n, "kidnapping", holder, vid, pc["pos"], now)
        if n.profession in ("guard", "soldier") and n.id in self.brains and holder == self.s.player.id:
            self.brains[n.id].switch(A.Fight(target=holder), self)
        elif n.age >= 13 and self.rng.random() < 0.6:
            self.say(n, self.rng.choice(["What on earth...?", "Let them go!", "What are you doing to them?!", "Someone get the guard!"]
                                        if close or n.stats.get("courage", 0.5) > 0.55 else ["Oh my...", "Is that a chain?", "Dear me..."]))

    def _watched(self, n, aware, daylight):
        """How watched n feels (0..1): everyone whose eyes are on them - other people's awareness of n, built up by
        their own sight checks, and the player's view - weighted by distance and by whether n has noticed them
        (seen them, or they are close enough to feel).  Sets n.watched, n.watched_str (outsiders only: not family
        or a partner) and n.watched_by [(id, weight)]."""
        rest = rest_str = 1.0
        by = []
        for o in self.active.values():
            if o is n or not o.alive or o.sleeping or o.body.unconscious:
                continue
            a = (o.d.get("aware") or {}).get(n.id, 0.0)
            if a < 0.15:
                continue
            d = math.dist(o.pos, n.pos)
            if d > 32:
                continue
            notice = 1.0 if d < 3.0 else 0.3 + 0.7 * min(1.0, aware.get(o.id, 0.0) / 0.6)
            wt = min(0.95, a * notice * clamp(1.25 - d / 26.0))
            if wt > 0.02:
                rest *= 1.0 - wt
                r = n.mind.rel.get(o.id) or {}
                if not (r.get("kin") or r.get("romance", 0) > 0.5 or "love" in r.get("tags", ())):
                    rest_str *= 1.0 - wt
                by.append((o.id, wt))
        # the player: are they looking this way (view cone, line of sight, light)?
        pl = self.s.player
        prev = getattr(n, "p_seen", 0.0)
        d = math.dist(pl.pos, n.pos)
        v = 0.0
        if d < 40:
            peye = (pl.pos[0], pl.pos[1] + (1.25 if pl.crouch else 1.62), pl.pos[2])
            tl = P.light_at(self.s.world, n.pos, daylight, self.light_cache)
            v, _, _ = P.view_check(self.s.world, peye, pl.yaw, (n.pos[0], n.pos[1] + 1.6, n.pos[2]), (n.pos[0], n.pos[1] + 1.1, n.pos[2]),
                                   100.0, 40.0, max(tl, 0.35))
            if v > 0 and self.displayed:
                v *= self.s.displays.transmit(pl.id, n.id)[0]       # the field's veil and glare (sim/display.py)
            if v > 0:
                hd = math.hypot(n.pos[0] - pl.pos[0], n.pos[2] - pl.pos[2])
                elev = math.atan2(n.pos[1] + 1.2 - peye[1], max(0.1, hd))
                if abs(elev - pl.pitch) > 0.85:                   # looking at the sky or their feet
                    v = 0.0
        n.p_seen = clamp(prev + v * 1.4 - 0.15) if v > 0 else max(0.0, prev - 0.08)
        if n.p_seen > 0.15:
            notice = 1.0 if d < 3.0 else 0.3 + 0.7 * min(1.0, aware.get(pl.id, 0.0) / 0.6)
            wt = min(0.95, n.p_seen * notice * clamp(1.25 - d / 26.0))
            if wt > 0.02:
                rest *= 1.0 - wt
                r = n.mind.rel.get(pl.id) or {}
                if not (r.get("romance", 0) > 0.5 or "love" in r.get("tags", ())):
                    rest_str *= 1.0 - wt
                by.append((pl.id, wt))
        n.watched = round(1.0 - rest, 3)
        n.watched_str = round(1.0 - rest_str, 3)
        by.sort(key=lambda x: -x[1])
        n.watched_by = by[:4]

    def _watcher_words(self, n):
        names = []
        for oid, _ in n.watched_by[:2]:
            names.append("the stranger" if oid == self.s.player.id and not (n.mind.rel.get(oid) or {}).get("familiarity", 0) > 0.2
                         else self.name_of(oid).split(" ")[0] if oid != self.s.player.id else self.s.player.name)
        if not names:
            return "people"
        if len(n.watched_by) > 2:
            return ", ".join(names) + " and others"
        return " and ".join(names)

    def _view_yaw(self, n):
        """Which way their eyes point: where the head is turned (at someone, at something, or just looking about) -
        never further round than a head turns on the shoulders."""
        lk = n.look
        if lk is None:
            return n.yaw
        if lk[0] == "ent":
            y = self._look_yaw(n)
        elif lk[0] == "yaw":
            y = lk[1]
        elif lk[0] == "pos":
            y = math.atan2(-(lk[1][0] - n.pos[0]), -(lk[1][2] - n.pos[2]))
        else:
            return n.yaw
        d = (y - n.yaw + math.pi) % math.tau - math.pi
        return n.yaw + max(-1.4, min(1.4, d))

    def _look_yaw(self, n):
        """Where their eyes point: at what they're looking at - as far as they know where it is."""
        tgt = n.look[1] if n.look else None
        p = self.known_pos(n, tgt, 6.0) if tgt else None
        if not p:
            return n.yaw
        return math.atan2(-(p[0] - n.pos[0]), -(p[2] - n.pos[2]))

    def _percept(self, n, tid, tpos, kind, dist):
        if kind == "creature":
            c = self.s.creatures.get(tid)
            pc = {"kind": "creature", "id": tid, "pos": tpos, "dist": dist, "hostile": bool(c and c.hostile),
                  "species": c.species if c else None}
            if pc["hostile"] and self.is_vermin(tid):
                pc["vermin"] = True                       # a rat, a scorpion: shooed off, not hidden from
            return pc
        if tid == self.s.player.id:
            p = self.s.player
            aimed = False
            if p.armed() > 0 and p.weapon_drawn:
                fx, fz = -math.sin(p.yaw), -math.cos(p.yaw)
                dx, dz = n.pos[0] - p.pos[0], n.pos[2] - p.pos[2]
                d = math.hypot(dx, dz) or 1
                aimed = (dx * fx + dz * fz) / d > 0.97 and d < 30
            if aimed:
                return {"kind": "weapon_aimed", "id": p.id, "name": p.name, "pos": tpos, "dist": dist}
            tid_town = self.s.townreg.town_at(n.pos[0], n.pos[2])
            st = p.standing(tid_town["id"]) if tid_town else "stranger"
            return {"kind": "person", "id": p.id, "name": p.name, "pos": tpos, "dist": dist, "immodest": p.modesty(),
                    "public": self.privacy_of(n) in ("outdoors", "public"), "armed": p.armed() > 0 and p.weapon_drawn,
                    "hostile_rep": st in ("hated", "hunted"), "player": True, "age": 30}
        o = self.active.get(tid)
        if o is None:
            return {"kind": "person", "id": tid, "pos": tpos, "dist": dist}
        if not o.alive:
            r = n.mind.rel.get(tid, {})
            return {"kind": "corpse", "id": tid, "name": o.name, "pos": tpos, "dist": dist, "kin": bool(r.get("kin")),
                    "loved": r.get("romance", 0) > 0.4 or r.get("like", 0) > 0.6}
        return {"kind": "person", "id": tid, "name": o.d["first"], "pos": tpos, "dist": dist, "immodest": o.modesty_exposure(),
                "public": self.privacy_of(o) in ("outdoors", "public"), "armed": bool(o.combat), "hostile_rep": False, "age": o.age,
                "collared": (o.d.get("collar") or {}).get("by"), "displayed": (o.d.get("display") or {}).get("by")}

    def _feel(self, n, ev, now):
        src = ev.get("source")
        toucher = None
        if src == self.s.player.id:
            toucher = {"id": src, "name": self.s.player.name}
        elif src in self.active:
            toucher = {"id": src, "name": self.active[src].d["first"]}
        priv = self.privacy_of(n)
        reaction, inten = appraise_touch(n, ev, toucher, priv, now)
        n.debug["last_touch"] = {"part": ev["part"], "kind": ev["kind"], "reaction": reaction, "src": src, "where": priv}
        br = self.brains.get(n.id)
        if reaction == "violated":
            line = self.rng.choice(["Don't touch me!", "Get your hands off me!", "How dare you!", "What do you think you're doing?!"])
            self.say(n, line)
            if src == self.s.player.id:
                town = self.s.townreg.town_at(n.pos[0], n.pos[2])
                self.s.player.add_rep([town["id"] if town else None], -6.0, "thug", 0.15)
                self.witness(n.pos, "assault", src, n.id)
            if br:
                anger = n.mind.emotions.get("anger", 0)
                if anger > n.stats.get("self_control", 0.5) + 0.1 and n.stats.get("courage", 0.5) > 0.45 and src:
                    br.switch(A.Fight(target=src), self)
                else:
                    br.switch(A.Flee(threat=src) if src else A.Hide(reason="fear"), self)
        elif reaction == "pain" and br and src:
            beast = self.is_creature(src)
            cur = br.current.name if br.current is not None else None
            if beast and (cur == "shelter" or (cur == "fight" and self.fighting_fit(n))):
                pass                                   # bitten on the way in (or a guard in the fight): keep at it
            elif beast and not n.sleeping and not self.indoors(n) and self.shelter_spot(n, src) is not None:
                br.switch(A.Shelter(threat=src), self)   # bitten in town: indoors, the door shut behind them
            elif n.mind.emotions.get("anger", 0) > n.stats.get("self_control", 0.5) and n.stats.get("courage", 0.5) > 0.4:
                br.switch(A.Fight(target=src), self)
            else:
                br.switch(A.Flee(threat=src), self)
        elif reaction == "welcome":
            n.expression = ("smitten", 0.6)

    # ================================================================== noises & witnesses
    def hear_noise(self, pos, loud, kind, src):
        self.noises.append(P.Noise(pos, loud, kind, src, self.s.clock.t))
        if len(self.noises) > 120:
            self.noises = self.noises[-120:]

    def hear_speech(self, src, pos, text):
        self.hear_noise(pos, 1.0, "voice", src)
        best = None
        for n in self.active.values():
            d = math.dist(n.pos, pos)
            if d < 8 and n.alive and not n.body.unconscious:
                if best is None or d < best[0]:
                    best = (d, n)
        if best:
            self.player_talk(best[1], text, None)

    def witness(self, pos, crime, culprit, victim):
        """Everyone who can see the place reacts: fear, anger, a memory, perhaps a wish to report it; a guard who
        sees it acts.  Nobody else learns of it except by being told."""
        now = self.s.clock.t
        seen_by = []
        for n in self.active.values():
            if n.id in (culprit, victim) or not n.alive or n.sleeping or n.body.unconscious:
                continue
            if math.dist(n.pos, pos) > 24:
                continue
            eye = (n.pos[0], n.pos[1] + (1.25 if n.crouch else 1.62), n.pos[2])
            daylight = self.s.clock.daylight()
            tl = P.light_at(self.s.world, pos, daylight, self.light_cache)
            v, _, _ = P.view_check(self.s.world, eye, self._view_yaw(n),
                                   (pos[0], pos[1] + 1.6, pos[2]), (pos[0], pos[1] + 1.1, pos[2]), 150.0, 40.0, max(tl, 0.2))
            if v < 0.2 and not (math.dist(n.pos, pos) < 3.5 and P.raycast_visibility(self.s.world, eye, (pos[0], pos[1] + 1.2, pos[2])) > 0.2):
                continue                           # behind them, round a corner or in the dark - unless it was right beside them                           # behind them, round a corner or in the dark: they didn't see it
            n.mind.feel("fear" if n.stats.get("courage", 0.5) < 0.5 else "anger", 0.3, culprit, "I saw a %s" % crime, None, now)
            n.mind.adjust(culprit, like=-0.2, trust=-0.3)
            SOCIETY.witnessed(self, n, crime, culprit, victim, pos, now)
            seen_by.append(n)
            if n.profession in ("guard", "soldier") and n.id in self.brains:
                # a guard who saw it with their own eyes acts at once
                self.brains[n.id].switch(A.Fight(target=culprit), self)
                if culprit == self.s.player.id:
                    fine = {"theft": 25.0, "assault": 60.0, "murder": 400.0, "kidnapping": 150.0}.get(crime, 30.0)
                    self.s.player.bounty = round(getattr(self.s.player, "bounty", 0.0) + fine, 1)
        if culprit == self.s.player.id and seen_by:
            # a reputation only suffers as far as people actually saw it (and later, as far as the story travels)
            town = self.s.townreg.town_at(pos[0], pos[2])
            tag = {"theft": "thief", "assault": "thug", "murder": "murderer", "kidnapping": "kidnapper"}.get(crime, "enemy")
            k = min(1.0, 0.35 + 0.15 * len(seen_by))
            self.s.player.add_rep([town["id"] if town else None, (town or {}).get("civ")],
                                  {"theft": -4, "assault": -8, "murder": -30, "kidnapping": -14}.get(crime, -5) * k, tag, 0.2 * k)

    def witness_theft(self, thief, owner, item, pos):
        self.witness(pos, "theft", thief, owner)

    # ================================================================== context API used by actions / brain / social
    @property
    def world(self):
        return self.s.world

    @property
    def time_scale(self):
        return self.s.clock.scale

    def now(self):
        return self.s.clock.t

    def hour(self):
        return self.s.clock.hour

    def day(self):
        return self.s.clock.day

    def time_of_day(self):
        return self.s.clock.time_of_day

    def is_night(self):
        return self.s.clock.is_night()

    def tod_word(self):
        h = self.s.clock.hour
        return "morning" if 5 <= h < 12 else "afternoon" if h < 18 else "evening"

    def weather_here(self, n):
        return self.s.weather.env_at(n.pos)

    def weather_word(self, n):
        return self.s.weather.describe(self.s.weather.sample(n.pos[0], n.pos[2])).lower()

    def llm_ok(self):
        return self.s.app.settings.get("llm", {}).get("enabled", True) and self.s.app.llm.available is not False

    def name_of(self, eid):
        if eid is None:
            return "someone"
        if eid == self.s.player.id:
            return self.s.player.name
        n = self.active.get(eid)
        if n:
            return n.d["first"]
        sm = self.index.get(eid)
        if sm:
            return sm["first"]
        c = self.s.creatures.get(eid)
        return c.label() if c else "someone"

    def known_pos(self, n, tid, max_age=20.0):
        """Where this person believes `tid` is: where they can see them now, else where they last saw or heard them
        (if that's recent enough), else nowhere.  Nobody keeps track of anyone through walls."""
        if tid is None:
            return None
        now = self.now()
        e = (n.d.get("lkp") or {}).get(tid)
        if e is not None:
            pos, t, saw = e
            if saw and now - t < 0.8:
                return self.entity_pos(tid) or pos          # in view right now: the real place
            if now - t <= max_age:
                return pos
        tp = self.entity_pos(tid)
        if tp is not None and math.dist(tp, n.pos) < 1.8:
            return tp                                        # close enough to touch: you know they're there
        return None

    def entity_pos(self, eid):
        if eid is None:
            return None
        if eid == self.s.player.id:
            return self.s.player.pos
        n = self.active.get(eid)
        if n:
            return n.pos
        c = self.s.creatures.get(eid)
        return c.pos if c else None

    def entity_alive(self, eid):
        if eid == self.s.player.id:
            return self.s.player.body.alive
        n = self.active.get(eid)
        if n:
            return n.alive
        c = self.s.creatures.get(eid)
        return bool(c and c.alive)

    def item_pos(self, eid):
        e = self.s.entities.items.get(eid)
        return e.pos if e else None

    def location_kind(self, n):
        e = self.s.townreg.building_at(n.pos[0], n.pos[2])
        if e is None:
            return "outdoors"
        sm = self.index.get(n.id, {})
        if e["key"] == sm.get("home"):
            return "home"
        if e["key"] == sm.get("job"):
            return "work"
        return e.get("store") or e.get("kind") or "building"

    def privacy_of(self, n):
        return self.s.townreg.privacy_at(n.pos[0], n.pos[1], n.pos[2])

    def place_desc(self, n):
        e = self.s.townreg.building_at(n.pos[0], n.pos[2])
        if e is None:
            t = self.s.townreg.town_at(n.pos[0], n.pos[2])
            return "the streets of %s" % t["name"] if t else "the wilderness"
        return e.get("name") or e.get("label") or e.get("kind", "a building")

    def town_name(self, n):
        t = self.s.town_by_id.get(n.town)
        return t["name"] if t else "these lands"

    def town_blurb(self, n):
        t = self.s.town_by_id.get(n.town)
        if not t:
            return "Just a place like any other."
        lore = [self.s.hist.events[i]["text"] for i in t.get("events", [])[-3:] if 0 <= i < len(self.s.hist.events)]
        civ = self.s.hist.civ(t.get("civ"))
        line = "%s was founded in %s%s." % (t["name"], t.get("founded") or "the old days", (" and belongs to " + civ["name"]) if civ else "")
        if lore:
            line += " " + self.rng.choice(lore)
        return line

    def job_place(self, n):
        j = n.d.get("job") or {}
        e = self.s.townreg.by_key.get(j.get("key")) if j else None
        return (e.get("label") or e.get("kind") or "shop").lower() if e else "workshop"

    def project_word(self, n):
        st = self.s.townreg.state.get(n.town, {})
        if st.get("projects"):
            return st["projects"][0].get("kind", "building")
        return "house"

    def news_word(self, n):
        evs = self.s.director.recent_news() if hasattr(self.s, "director") else []
        return evs[-1] if evs else "the harvest will be good this year"

    def company_word(self):
        comps = self.s.economy.companies
        return comps[self.rng.randrange(len(comps))]["name"] if comps else "bank"

    def gossip_about(self, a, b):
        third = None
        for m in reversed(a.mind.memories):
            if m.get("who") and m["who"] not in (a.id, b.id if b else None):
                third = self.name_of(m["who"])
                return third, m["text"] + "."
        sm_ids = self.by_town.get(a.town, [])
        if sm_ids:
            oid = self.rng.choice(sm_ids)
            if oid not in (a.id, b.id if b else None):
                sm = self.index[oid]
                return sm["first"], self.rng.choice(["They've been spending a lot at the tavern.", "I hear they're sweet on someone.",
                                                     "Business isn't going well for them.", "They came into some money recently.",
                                                     "They've been seen sneaking out at night."])
        return None, None

    def attraction(self, a, b):
        return persona_attraction(a.attraction_view(), b.attraction_view())

    def attraction_to_player(self, n):
        p = self.s.player
        r = n.mind.rel.get(p.id, {})
        return max(r.get("attraction", 0), 0.35 + (p.skills.get("speech", 0.15) * 0.2) - C.modesty_state(p.outfit) * 0.3)

    def taken(self, n):
        sp = (n.d.get("family") or {}).get("spouse")
        return bool(sp and self.index.get(sp, {}).get("alive"))

    def related(self, a, b):
        fa, fb = a.d.get("family") or {}, b.d.get("family") or {}
        kin_a = {fa.get("mother"), fa.get("father")} | set(fa.get("children", [])) | set(fa.get("siblings", []))
        kin_b = {fb.get("mother"), fb.get("father")}
        return b.id in kin_a or a.id in (set(fb.get("children", [])) | set(fb.get("siblings", []))) or bool(kin_a & kin_b - {None})

    def observers(self, n, exclude=()):
        cnt = 0
        for o in self.active.values():
            if o is n or o.id in exclude or not o.alive or o.sleeping:
                continue
            if math.dist(o.pos, n.pos) < 18:
                v = P.raycast_visibility(self.s.world, (o.pos[0], o.pos[1] + 1.6, o.pos[2]), (n.pos[0], n.pos[1] + 1.2, n.pos[2]))
                if v > 0.3:
                    cnt += 1
        p = self.s.player
        if p.id not in exclude and math.dist(p.pos, n.pos) < 18:
            v = P.raycast_visibility(self.s.world, (p.pos[0], p.pos[1] + 1.6, p.pos[2]), (n.pos[0], n.pos[1] + 1.2, n.pos[2]))
            if v > 0.3:
                cnt += 1
        return cnt

    def guards_near(self, n):
        return any(o.profession in ("guard", "soldier") and math.dist(o.pos, n.pos) < 20 for o in self.active.values()
                   if o is not n and not o.d.get("display"))     # (a guard held in a Display Stand's field deters nobody)

    def threat_of(self, n):
        best = None
        for pc in n.percepts:
            if pc["kind"] == "weapon_aimed":
                return pc["id"]
            if pc["kind"] == "creature" and pc.get("hostile") and pc["dist"] < 16:
                best = pc["id"]
            if pc["kind"] == "person" and pc.get("armed") and n.mind.rel.get(pc["id"], {}).get("like", 0) < -0.3:
                best = best or pc["id"]
        if n.combat:
            return n.combat
        fear_src = n.mind.sources.get("fear") or []
        for s in reversed(fear_src):
            src = s.get("src")
            kp = self.known_pos(n, src, 30.0) if src else None
            if src and kp and math.dist(kp, n.pos) < 20 and self.s.clock.t - s["t"] < 30 and self._dangerous(n, src):
                return src
        return best

    def patrol_point(self, n):
        """Somewhere on the town's streets for a guard to walk to: a random built building's door, or the square."""
        lst = [e for e in self.s.townreg.buildings.get(n.town, []) if e.get("status") == "built"]
        self.rng.shuffle(lst)
        for e in lst[:6]:
            for a in e.get("anchors", []):
                if a["k"] == "door" and a.get("o"):
                    o, i = a["o"], a.get("i") or a["p"]
                    st = self.stand_near([o[0] + (o[0] - i[0]), o[1], o[2] + (o[2] - i[2])])   # a step out into the street
                    if st:
                        return st
        t = self.s.town_by_id.get(n.town)
        if t:
            return self.stand_near([int(t["x"]), int(n.pos[1]), int(t["z"])])
        return None

    def armed(self, n):
        for it in n.inv.slots:
            d = I.get(it["k"]) if it else None
            if d and d.get("weapon"):
                return True
        return False

    def hostile_in_view(self, n, rng=24.0):
        """The nearest hostile animal or night creature this person can see."""
        best = None
        for pc in n.percepts:
            if pc["kind"] == "creature" and pc.get("hostile") and pc["dist"] < rng:
                if best is None or pc["dist"] < best[0]:
                    best = (pc["dist"], pc["id"])
        return best[1] if best else None

    # -- a dangerous animal in town: the alarm, shelter, the fight (see ai/brain.py, ai/actions.py Shelter) ----------
    ALARM_NAMES = {"rad_hound": "Rad hounds", "wolf": "Wolves", "night_stalker": "Night stalkers", "cave_crawler": "Crawlers",
                   "risen_dead": "The dead", "skeleton": "The dead", "ghoul": "Ghouls"}

    def raise_alarm(self, n, pc, now):
        """Someone who sees a dangerous animal near (a rad hound in the street, raiders at the edge of town) cries out:
        everyone who hears it learns where it is and takes fright - the weak get indoors, guards come running.  Once
        in a while per person, not every look."""
        if not n.alive or n.sleeping or n.body.unconscious or n.age < 6 or pc.get("vermin") or pc["dist"] > 30.0:
            return False
        if now - getattr(n, "alarm_t", -1e9) < 20.0:
            return False
        c = self.s.creatures.get(pc["id"])
        if c is None or not c.alive or not c.hostile:
            return False
        if pc["dist"] > 20.0 and not c.raid and not (c.state in ("hunt", "charge") and not str(c.target).startswith("c")):
            return False                             # one keeping its distance out there is watched, not cried out about
        n.alarm_t = now
        what = "Raiders" if c.raid else self.ALARM_NAMES.get(c.species, c.species.replace("_", " ").capitalize() + "s")
        line = self.rng.choice(["%s! Get inside!", "%s! Everyone indoors!", "Watch out - %s!", "%s! Bar the doors!"]) % what
        if line.startswith("Watch out - "):
            line = "Watch out - %s!" % what.lower()
        self.alarms.append((now, n.id, c.id, [round(v, 1) for v in c.pos]))
        if len(self.alarms) > 24:
            self.alarms = self.alarms[-24:]
        n.alarm_heard = {"beast": c.id, "pos": [round(v, 1) for v in c.pos], "t": now, "r": 34.0, "until": now + 45.0}
        self.shout(n, line, "alarm")
        if n.town:
            self.swarm.deposit(n.town, c.pos, "danger", 2.0)
        return True

    def town_alarm(self, town, beast, pos, secs=110.0):
        """The town's bell: raiders sighted coming in (sim/creatures.py start_raid).  It is heard all over the town:
        everyone awake there knows danger is coming - the weak get indoors (and stay in while the raid lasts), the
        guards turn out to meet it.  Sleepers in their beds sleep on behind their doors."""
        now = self.now()
        p = [round(v, 1) for v in pos]
        src = "bell:%s" % town["id"]
        self.alarms.append((now, src, beast, p))
        self.hear_noise((town["x"], pos[1], town["z"]), 1.0, "alarm", src)
        reach = town["r"] * 1.1 + 40.0
        for n in list(self.active.values()):
            if not n.alive or (n.town != town["id"] and math.hypot(n.pos[0] - town["x"], n.pos[2] - town["z"]) > town["r"] * 1.1 + 20):
                continue
            n.alarm_heard = {"beast": beast, "pos": p, "t": now, "r": reach, "until": now + secs}
            n.d.setdefault("lkp", {})[beast] = (list(p), now, False)
            if n.sleeping or n.body.unconscious:
                continue
            n.mind.feel("fear", 0.2 * (1.2 - n.stats.get("courage", 0.5)), beast, "the bell - raiders coming", p, now)
            br = self.brains.get(n.id)
            if br:
                br.interrupt = "alarm"

    def _heard_alarm(self, n, nz, lvl, now):
        """A cry of danger heard: where the beast is (as the one who cried out saw it), a fright, and a reason to act
        now (get indoors - or, for a guard, go and see)."""
        hit = None
        for a in reversed(self.alarms):
            if a[1] == nz.src and abs(a[0] - nz.t) < 0.5:
                hit = a
                break
        if hit is None:
            return
        t, src, beast, pos = hit
        prev = getattr(n, "alarm_heard", None)
        if prev is not None and prev["t"] >= t:
            return                                   # this cry, heard already
        if prev is None or prev["until"] < t + 45.0:
            n.alarm_heard = {"beast": beast, "pos": pos, "t": t, "r": 34.0, "until": t + 45.0}
        lkp = n.d.setdefault("lkp", {})
        e = lkp.get(beast)
        if e is None or not e[2] or now - e[1] > 1.0:
            lkp[beast] = (list(pos), now, False)
        if not n.sleeping:
            n.mind.feel("fear", 0.25 * min(1.0, lvl * 1.5) * (1.2 - n.stats.get("courage", 0.5)), beast,
                        "%s cried out: %s about" % (self.name_of(src), self.name_of(beast)), pos, now)
            br = self.brains.get(n.id)
            if br:
                br.interrupt = "alarm"

    def beast_near(self, n, rng=24.0):
        """(id, distance) of the nearest dangerous animal this person knows is about - one in view within rng, or one
        somebody cried out about a moment ago within rng + 10 of where it was seen - or None.  Vermin (a rat, a
        scorpion) are shooed off, not hidden from."""
        best = None
        for pc in n.percepts:
            if pc["kind"] == "creature" and pc.get("hostile") and not pc.get("vermin") and pc["dist"] < rng:
                if best is None or pc["dist"] < best[1]:
                    best = (pc["id"], pc["dist"])
        al = getattr(n, "alarm_heard", None)
        if al is not None and self.now() < al["until"] and (best is None or best[0] != al["beast"]):
            c = self.s.creatures.get(al["beast"])
            if c is not None and c.alive and c.hostile:
                d = math.dist(al["pos"], n.pos)
                if d < max(rng + 10.0, al["r"]) and (best is None or d < best[1]):
                    best = (al["beast"], d)
        return best

    def is_creature(self, eid):
        return eid is not None and hasattr(self.s, "creatures") and self.s.creatures.get(eid) is not None

    def protector(self, n):
        """Who goes for a dangerous animal rather than getting out of its way: guards, soldiers and hunters, and the
        brave (courage above 0.7, with a weapon if they have one - above 0.85 even without), grown and fit."""
        b = n.body
        courage = n.stats.get("courage", 0.5)
        if n.age < 16 or b.health() <= 0.4:
            return False
        if n.profession in ("guard", "soldier", "hunter"):
            return True
        return courage > 0.7 and n.age <= 65 and b.health() > 0.6 and (courage > 0.85 or self.armed(n))

    def fighting_fit(self, n):
        """A protector who has not lost heart: not more afraid than brave, not badly hurt."""
        fear = n.mind.emotions.get("fear", 0.0)
        courage = n.stats.get("courage", 0.5)
        scared = fear > courage * 0.9 or n.body.health() < 0.4
        return self.protector(n) and fear < courage + 0.25 and n.body.health() > 0.45 and not scared

    def indoors(self, n):
        """In a room of a building (not out in the street or a yard)."""
        e, r = self.s.townreg.room_at(n.pos[0], n.pos[1], n.pos[2])
        return r is not None

    SHELTER_NOT = ("house", "shack", "farmhouse", "manor", "plaza", "field", "graveyard", "garden", "camp")

    def shelter_spot(self, n, threat=None):
        """Somewhere indoors to wait out a dangerous animal: well inside their own home if it is near, else their
        workplace, else the nearest public building of the town (a shop, the tavern, the temple, the hall) - a
        standing spot a few steps in from the door, so the door shuts behind them.  Never past the beast to get there.
        None when there is no such place near (then they run instead)."""
        reg = self.s.townreg
        tp = self.known_pos(n, threat, 45.0) if threat else None
        home = self._home(n)
        job = reg.by_key.get((n.d.get("job") or {}).get("key") or "")
        cands = [(e, lim, bonus) for e, lim, bonus in ((home, 60.0, 0.0), (job, 40.0, 6.0)) if e is not None]
        for e in reg.buildings.get(n.town, []) if n.town else []:
            if e.get("store") or e.get("kind") not in self.SHELTER_NOT:
                cands.append((e, 40.0, 12.0))
        best = None
        for e, lim, bonus in cands:
            door = e.get("door")
            if not door or e.get("status") != "built":
                continue
            dd = math.hypot(door[0] + 0.5 - n.pos[0], door[2] + 0.5 - n.pos[2])
            if dd > lim or (best is not None and dd + bonus >= best[0]):
                continue
            if tp is not None and math.hypot(door[0] + 0.5 - tp[0], door[2] + 0.5 - tp[2]) < 6.0 and dd > 3.0:
                continue                                   # the beast is at that door
            spot = self._inner_spot(e)
            if spot is not None:
                best = (dd + bonus, spot)
        return best[1] if best else None

    def _inner_spot(self, e):
        """A standing spot inside a building a few steps from its main door (by the furniture, on the ground floor if
        it can be), or None."""
        door = e.get("door")
        best = None
        for a in e.get("anchors", []):
            if a.get("k") == "door" or a.get("open_air") or a.get("terrace"):
                continue
            s = a.get("s") or a.get("c")
            if not s or not (e["x0"] <= s[0] <= e["x1"] and e["z0"] <= s[2] <= e["z1"]):
                continue
            d = math.hypot(s[0] - door[0], s[2] - door[2])
            if d < 3.0:
                continue
            score = d + abs(s[1] - door[1]) * 4.0
            if best is None or score < best[0]:
                best = (score, s)
        return (int(best[1][0]), int(best[1][1]), int(best[1][2])) if best else None

    def shut_doors(self, n):
        """Shut the open doors of the building this person is in (none with anyone standing in the doorway)."""
        e = self.s.townreg.building_at(n.pos[0], n.pos[2])
        if e is None:
            return 0
        w = self.s.world
        k = 0
        for a in e.get("anchors", []):
            if a.get("k") != "door" or not a.get("p"):
                continue
            px, py, pz = int(a["p"][0]), int(a["p"][1]), int(a["p"][2])
            if self.door_occupied(px, py, pz, n):
                continue
            for yy in (py, py + 1):
                bid = w.get(px, yy, pz)
                if bid and B.SHAPE[bid] == "door":
                    m = w.get_meta(px, yy, pz)
                    if m & 4:
                        w.set(px, yy, pz, bid, m & ~4, ("npc", n.id))
                        k += 1
        if k:
            self.on_door(px, py, pz, False)
        return k

    # -- society helpers used by actions (see ai/society.py) ---------------------------------
    def npc(self, nid):
        return self.active.get(nid)

    def has_phone(self, n):
        return SOCIETY.has_phone(n)

    def any_guard(self, n):
        return SOCIETY.any_guard(self, n)

    def nearest_guard(self, n):
        return SOCIETY.nearest_guard(self, n)

    def deliver_report(self, reporter, guard, it, by_phone=False):
        SOCIETY.deliver_report(self, reporter, guard, it, self.now(), by_phone)

    def call_out(self, n):
        line = self.rng.choice(["Hello? Is anyone there?", "Hey! Anybody around?", "Hellooo?", "Is anyone out there?"])
        if n.tags.get("anxious", 0) > 0.4 or SOCIETY.lonely(n) > 0.9:
            line = self.rng.choice(["Please, someone... anyone?", "Why is nobody ever here?!", "HELLO?!"])
        self.say(n, line)
        self.hear_noise(n.pos, 1.0, "callout", n.id)
        n.mind.feel("loneliness", 0.03, None, "I called and called", None, self.now())

    def quiet_spot(self, n):
        """Somewhere with nobody about: their own room if the house is quiet, else a spot away from the crowd."""
        home = self._home(n)
        if home:
            for a in self._anchors(home, ("bed", "seat")):
                aa = self._with_stand(a)
                if aa and not any(o is not n and math.dist(o.pos, aa["s"]) < 5 for o in self.active.values()):
                    return aa["s"]
        others = [o.pos for o in self.active.values() if o is not n and math.dist(o.pos, n.pos) < 12]
        cx = sum(p[0] for p in others) / len(others) if others else n.pos[0]
        cz = sum(p[2] for p in others) / len(others) if others else n.pos[2]
        best = None
        for _ in range(8):
            ang = self.rng.uniform(0, math.tau)
            away = math.atan2(n.pos[2] - cz, n.pos[0] - cx) if others else ang
            a = away + self.rng.uniform(-1.2, 1.2)
            r = self.rng.uniform(10, 22)
            c = nav.nearest_standable(self.s.world, int(n.pos[0] + math.cos(a) * r), int(n.pos[1]), int(n.pos[2] + math.sin(a) * r), 3)
            if not c or not self.privacy_ok(n, c):
                continue
            crowd = sum(1 for o in self.active.values() if o is not n and math.dist(o.pos, c) < 7)
            if best is None or crowd < best[0]:
                best = (crowd, c)
        return list(best[1]) if best else None

    def company_spot(self, n):
        """Where people are likely to be: a friend's usual haunt, the tavern, the market, the town square."""
        now = self.now()
        best = None
        for oid, r in n.mind.rel.items():
            o = self.active.get(oid)
            if o is None or not o.alive or not r.get("seen") or r.get("like", 0) < 0.15 or now - r["seen"][3] > SOCIETY.GAME_DAY / 2:
                continue
            sc = r.get("like", 0) + r.get("familiarity", 0) * 0.5 - math.dist(r["seen"][:3], n.pos) / 80.0
            if best is None or sc > best[0]:
                best = (sc, o.pos)
        if best:
            return best[1]
        for kind in ("company", "food", "drink"):
            k = SOCIETY.known_place(self, n, kind, min_w=0.1)
            if k:
                return k.get("s") or k["p"]
        t = self.s.town_by_id.get(n.town)
        if t:
            return self.stand_near([int(t["x"]), int(n.pos[1]), int(t["z"])])
        return None

    def confront(self, guard, tid, it):
        """A guard catches up with a suspect."""
        crime = (it.get("data") or {}).get("crime") or "a crime"
        if tid == self.s.player.id:
            p = self.s.player
            owed = round(getattr(p, "bounty", 0.0), 1)
            self.say(guard, "You there! You're wanted for %s.%s" % (crime, (" That's a fine of %.0f coins - pay it at the guardhouse, or else." % owed) if owed else ""))
            self.engaged[guard.id] = self.now() + 6
            guard.mind.remember(self.now(), "confront", "I confronted %s about %s" % (p.name, crime), tid, list(guard.pos), -0.2, 0.5,
                                tags=["law", crime])
            return
        o = self.active.get(tid)
        if o is None:
            return
        if o.d.get("display"):
            # held in a Display Stand's field: a captive, not a suspect - nobody arrests or fights someone hanging in the
            # cuffs; what the guard sees is a kidnapping (sim/display.py)
            for x in list(guard.mind.intents.of("pursue")):
                if x.get("target") == tid:
                    guard.mind.intents.drop(x)
            guard.mind.intents.drop(it)
            self.say(guard, "What in the...? Who did this to you?")
            try:
                DM.saw_displayed(self, guard, self._percept(guard, tid, o.pos, "npc", math.dist(o.pos, guard.pos)),
                                 o.d["display"].get("by"), self.now())
            except Exception:
                errors.report("a guard finding someone in a Display Stand", who=guard.id)
            return
        self.say(guard, "%s! You're under arrest for %s!" % (o.d["first"], crime))
        o.mind.feel("fear", 0.4, guard.id, "a guard came for me", None, self.now())
        br = self.brains.get(guard.id)
        if br:
            br.switch(A.Fight(target=tid), self)
        ob = self.brains.get(tid)
        if ob and o.stats.get("courage", 0.5) < 0.5:
            ob.switch(A.Flee(threat=guard.id), self)

    def on_action_end(self, n, act, ok):
        try:
            SOCIETY.on_action_end(self, n, act, ok)
        except Exception:
            errors.report("the end of an action", who=n.id)

    def is_vermin(self, eid, n=None):
        """A small hostile animal (rat, scorpion, crab...) that people shoo away rather than flee - unless (n given)
        that person sees a pack of them running together: that is a danger like any other."""
        c = self.s.creatures.get(eid) if hasattr(self.s, "creatures") else None
        if c is None:
            return False
        from .creatures import SPECIES
        sp = SPECIES.get(c.species)
        if n is not None and any(pc.get("pack") for pc in n.percepts):
            return False
        return bool(sp and (sp[6] in ("small", "insect") and sp[3] <= 10))

    def _dangerous(self, n, src):
        """Is this someone (or something) to run from - rather than a frightened neighbour?"""
        c = self.s.creatures.get(src) if hasattr(self.s, "creatures") else None
        if c is not None:
            return bool(getattr(c, "hostile", False))
        r = n.mind.rel.get(src) or {}
        if r.get("fear", 0) > 0.3 or r.get("like", 0) < -0.4:
            return True
        o = self.active.get(src)
        if o is not None:
            br = self.brains.get(src)
            return bool(o.combat) or bool(br and br.current and br.current.group == "combat")
        if src == self.s.player.id:
            held = self.s.player.held()
            d = I.get(held["k"]) if held else None
            return bool(d and ("weapon" in d.get("tags", []) or d.get("cat") == "weapon"))
        return False

    def grudge_target(self, n):
        for pc in n.percepts:
            if pc["kind"] == "person" and pc["dist"] < 10:
                o = self.active.get(pc["id"])
                if o is not None and o.d.get("display"):
                    continue                      # held in a Display Stand's field: nobody picks a fight with them
                r = n.mind.rel.get(pc["id"])
                if r and r["like"] < -0.45:
                    return pc["id"]
        return None

    def shame_pressure(self, n):
        """How badly n wants to get out of sight: being underdressed, and above all being looked at like that -
        by other people as much as by the player.  At home only outsiders' eyes count."""
        expo = n.modesty_exposure()
        if expo < 0.2:
            return 0.0
        priv = self.privacy_of(n)
        home = priv in ("private", "home")
        eyes = getattr(n, "watched_str", 0.0) * 0.8 if home else getattr(n, "watched", 0.0)
        if home and eyes < 0.2:
            return 0.0
        mod = n.values.get("modesty", 0.5)
        return clamp(n.mind.emotions.get("shame", 0) * 0.8 + expo * (0.25 + mod * 0.6) * (0.7 + eyes * 1.0) + eyes * expo * 0.45)

    def stuck_high(self, n):
        if not n.on_ground or n.d.get("party"):
            return None
        c = (int(math.floor(n.pos[0])), int(math.floor(n.pos[1] + 0.05)), int(math.floor(n.pos[2])))
        # if no path of at most 1-block steps leads down within a small area, we are stuck up here
        down = None
        for dy in range(1, 24):
            v = self.s.world.get(c[0], c[1] - dy, c[2])
            if v and B.SOLID[v]:
                down = dy - 1
                break
        if down is None or down < 4:
            return None
        if n.d.get("stuck_check_t", 0) > self.now():
            return None
        n.d["stuck_check_t"] = self.now() + 20
        goal = (c[0], c[1] - down, c[2])
        path = nav.find_path(self.s.world, c, goal, max_nodes=800, near=1.5)
        return None if path else float(down)

    def recent_noise(self, n):
        if not n.heard:
            return None
        pos, lvl, kind, src, yaw = max(n.heard, key=lambda h: h[1])
        if kind in ("voice", "music", "thunder"):
            return None
        return (pos, lvl, kind)

    # -- homes, food, fixtures ----------------------------------------------------------
    def _home(self, n):
        h = n.d.get("home") or {}
        return self.s.townreg.by_key.get(h.get("key")) if h.get("key") else None

    def _anchors(self, e, kinds):
        return [a for a in (e or {}).get("anchors", []) if a["k"] in kinds]

    def my_bed(self, n):
        """This person's bed at home, as the house is now: a bed that was taken away or moved is noticed, and they
        settle on one of the beds the house has now - their own first, then one nobody else sleeps in, then one to
        share (as families do) - or none at all."""
        h = n.d.get("home")
        e = self._home(n)
        if not h or e is None:
            return None
        reg = self.s.townreg
        beds = [a for a in self._anchors(e, ("bed",)) if reg.anchor_ok(a)]
        want = h.get("bed")
        if want:
            for a in beds:
                if list(a["p"]) == list(want):
                    return a
        if not beds:
            if want:
                h["bed"] = h["stand"] = None
                self._bed_news(n, None)
            return None
        unit = h.get("unit")
        if unit is not None:
            beds = [a for a in beds if a.get("unit") == unit] or beds
        elif want and any(a.get("unit") is not None for a in beds):
            beds = [a for a in beds if math.dist(a["p"], want) < 10] or []      # a flat's bed, not the neighbours'
            if not beds:
                h["bed"] = h["stand"] = None
                return None
        used = {}
        for rid in e.get("residents", []):
            o = self.active.get(rid)
            ob = (o.d.get("home") or {}).get("bed") if o is not None and rid != n.id else None
            if ob:
                used[tuple(ob)] = used.get(tuple(ob), 0) + 1
        ref = want or n.pos
        beds.sort(key=lambda a: (used.get(tuple(a["p"]), 0), math.dist(a["p"], ref)))
        a = beds[0]
        h["bed"] = list(a["p"])
        h["stand"] = a.get("s")
        if a.get("unit") is not None:
            h["unit"] = a["unit"]
        if want:
            self._bed_news(n, a)
        return a

    def _bed_news(self, n, a):
        now = self.now()
        if a is None:
            n.mind.feel("surprise", 0.3, None, "my bed is gone", None, now)
            n.mind.feel("anxiety", 0.15, None, "I've nowhere to sleep at home", None, now)
            n.mind.think(now, "My bed's gone. Where am I supposed to sleep?")
        else:
            n.mind.feel("surprise", 0.15, None, "my bed has been moved", None, now)
            n.mind.think(now, "My bed isn't where it was - I'll sleep in the one over there now.")

    def anchor_ok(self, a):
        return self.s.townreg.anchor_ok(a)

    def anchor_gone(self, n, a):
        """n went to use something that isn't there any more: they forget it, and the building's record is put right."""
        p = a.get("p")
        if not p:
            return
        e = self.s.townreg.building_at(p[0], p[2])
        if e is not None:
            for b in list(e.get("anchors", [])):
                if b["k"] == a.get("k") and list(b["p"]) == list(p) and not self.s.townreg.anchor_ok(b):
                    self.s.townreg.drop_anchor(e, b)
                    return
        for k in [k for k, r in n.mind.places.places.items() if r.get("p") and list(r["p"]) == list(p)]:
            n.mind.places.places.pop(k, None)

    def furniture_changed(self, e, a, added, actor=None):
        """A piece of furniture was put into building e or taken out of it (anchor a).  People who were using it stop
        (a sleeper wakes up), what they remembered about that spot is corrected, and whoever lives there re-checks
        their bed straight away rather than walking to where it used to be."""
        now = self.now()
        p = list(a["p"])
        cells = [p] + ([list(a["ft"])] if a.get("ft") else [])
        who = actor[1] if actor and len(actor) > 1 and actor[0] in ("player", "npc") else None
        residents = set(e.get("residents", []))
        for n in list(self.active.values()):
            if not n.alive:
                continue
            br = self.brains.get(n.id)
            cur = br.current if br else None
            ca = getattr(cur, "a", None) if cur is not None else None
            using = ca is not None and (list(ca.get("p") or ()) in cells or list(ca.get("ft") or ()) in cells)
            if not added and using:
                was_asleep = n.sleeping
                br.finish(self, interrupted=True)
                if was_asleep:
                    n.anim = "idle"
                    n.mind.feel("surprise", 0.5, who, "my bed was pulled out from under me", None, now)
                    if who:
                        n.mind.feel("anger", 0.3, who, "%s took my bed while I slept" % self.name_of(who), None, now)
                        n.mind.rel_of(who)["like"] = max(-1.0, n.mind.rel_of(who).get("like", 0) - 0.1)
                    self.say(n, "Hey! My bed!")
            # what they know: a place that's gone is forgotten; people who see it happen (or live there) know at once
            near = math.dist(n.pos, p) < 16 or n.id in residents
            if not added:
                for k in [k for k, r in n.mind.places.places.items() if r.get("p") and list(r["p"]) in cells]:
                    n.mind.places.places.pop(k, None)
            if a["k"] == "bed" and n.id in residents and near:
                self.my_bed(n)

    def home_stand(self, n):
        e = self._home(n)
        if e and e.get("outside"):
            return tuple(e["door"]) if e.get("door") else tuple(e["outside"])
        return None

    def home_pantry(self, n, drink=False):
        e = self._home(n)
        for a in self._anchors(e, ("pantry", "storage", "counter_k")):
            tile = self.s.world.get_tile(*a["p"])
            if tile is None or any(it and is_drink(it) if drink else it and is_meal(it)
                                   for it in tile.get("inv") or []):
                return a
        return None

    def warm_spot(self, n):
        """Somewhere warm and dry: the hearth or stove at home, else the nearest built tavern, temple or
        home-like room with a fire or seats (any roof beats standing in the rain)."""
        home = self._home(n)
        for kinds in (("hearth", "stove"), ("bed", "seat", "table")):
            for a in self._anchors(home, kinds):
                a = self._with_stand(a)
                if a:
                    return a
        best = None
        for e in self.s.townreg.buildings.get(n.town, []):
            if e.get("status") != "built" or not (e.get("store") in ("tavern", "eatery", "inn") or e.get("kind") in ("tavern", "temple", "inn", "guardhouse", "market_hall")):
                continue
            for a in e.get("anchors", []):
                if a["k"] in ("hearth", "stove", "seat"):
                    d = math.dist(a["p"], n.pos) - (6 if a["k"] in ("hearth", "stove") else 0)
                    if best is None or d < best[0]:
                        best = (d, a)
        return self._with_stand(best[1]) if best else None

    def _with_stand(self, a):
        """An anchor with a place to stand beside it (fires and beds are not stood in)."""
        st = a.get("s")
        if st and list(st) != list(a["p"]) and nav.node_ok(self.s.world, *st):
            return a
        p = a["p"]
        cell = self.s.townreg._stand_beside(p[0], p[1], p[2], self.s.world.get_meta(*p) or 0)
        return dict(a, s=cell) if cell else None

    def home_storage(self, n):
        st = self._anchors(self._home(n), ("storage",))
        return st[0] if st else None

    def my_wardrobe(self, n):
        w = self._anchors(self._home(n), ("wardrobe",))
        return w[0] if w else None

    def find_fixture(self, n, kind):
        f = self._anchors(self._home(n), (kind,))
        if f:
            return f[0]
        e = self.s.townreg.building_at(n.pos[0], n.pos[2])
        f = self._anchors(e, (kind,)) if e and e.get("store") in ("tavern", "eatery", "clinic") else []
        return f[0] if f else None

    def find_water(self, n):
        """Somewhere to drink: a well or fountain, the tap at home (sink or bath), the tavern's keg for a
        grown-up who can pay, else the nearest river, lake or pond bank they can stand beside."""
        known = SOCIETY.known_place(self, n, "water")
        if known and (known.get("k") != "keg" or (n.age >= 18 and n.wallet >= 2)):
            return known                                  # the well they always use
        best = None
        home = (n.d.get("home") or {}).get("key")
        for e in self.s.townreg.buildings.get(n.town, []):
            for a in e.get("anchors", []):
                k = a["k"]
                if k in ("sink", "bath"):
                    if e["key"] != home:
                        continue
                    w = 1.0
                elif k == "water_source":
                    w = 1.0
                elif k == "keg":
                    if n.age < 18 or n.wallet < 2 or e["status"] != "built":
                        continue
                    w = 1.5                       # rather water, but a cup of ale beats walking twice as far
                else:
                    continue
                d = math.dist(a["p"], n.pos) * w
                if best is None or d < best[0]:
                    best = (d, dict(a, src=e["key"]))
        if best is not None and best[0] < 60:
            return best[1]
        nat = self.natural_water(n)
        if nat is not None and (best is None or math.dist(nat["p"], n.pos) < best[0]):
            n.mind.places.learn("water", nat["p"], self.now(), stand=nat.get("s"), town=n.town, info={"k": "water_source", "natural": True})
            return nat
        return best[1] if best else None

    def natural_water(self, n, radius=44):
        """The nearest bank of a river, lake or pond within reach (cached per area for a while)."""
        cache = self.__dict__.setdefault("_water_cache", {})
        key = (int(n.pos[0]) >> 3, int(n.pos[2]) >> 3)
        hit = cache.get(key)
        now = time.monotonic()
        if hit is not None and now - hit[0] < 90.0:
            return hit[1]
        w = self.s.world
        water = B.bid("water")
        px, pz = int(math.floor(n.pos[0])), int(math.floor(n.pos[2]))
        found = None
        for r in range(1, radius + 1, 2):
            ring = []
            for i in range(-r, r + 1, 2):
                ring += [(px + i, pz - r), (px + i, pz + r), (px - r, pz + i), (px + r, pz + i)]
            for (x, z) in ring:
                h = w.surface_y(x, z)
                if h is None:
                    continue
                for y in (h, h - 1, h + 1):
                    if w.get(x, y, z) != water:
                        continue
                    for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                        st = nav.nearest_standable(w, x + dx, y + 1, z + dz, 0)
                        if st and w.get(st[0], st[1], st[2]) != water and w.get(st[0], st[1] - 1, st[2]) != water \
                                and abs(st[1] - (y + 1)) <= 1:
                            found = {"k": "water_source", "p": [x, y, z], "s": list(st), "natural": True}
                            break
                    if found:
                        break
                if found:
                    break
            if found:
                break
        cache[key] = (now, found)
        if len(cache) > 400:
            cache.clear()
        return found

    def best_food(self, n, drink=False):
        best = None
        for i, s in enumerate(n.inv.slots):
            if not s or s.get("fav"):
                continue
            d = I.get(s["k"])
            f = d.get("food") if d else None
            if not f:
                continue
            if drink:
                if f.get("hydration", 0) <= 3 or f.get("alcohol", 0) > 0.1 and n.tags.get("impulsive", 0) < 0.5:
                    continue
                score = f["hydration"]
            else:
                if not is_meal(s):
                    continue
                score = f["nutrition"]
            if best is None or score > best[0]:
                best = (score, i)
        return best[1] if best else None

    def take_from_storage(self, n, anchor, pred, k):
        tile = self.s.world.get_tile(*anchor["p"])
        if tile is None:
            # an uninitialised household pantry: the household's own supply
            if anchor["k"] in ("pantry", "storage", "counter_k"):
                probe = I.make("water_flask", 1)
                if pred(probe):
                    n.inv.add(I.make(self.rng.choice(["water_flask", "water_flask", "milk_bottle", "juice", "tea"]), 1))
                else:
                    n.inv.add(I.make(self.rng.choice(["bread", "cheddar", "apple", "porridge", "baked_potato"]), 1))
                return True
            return False
        inv = tile.setdefault("inv", [])
        got = 0
        for i, it in enumerate(inv):
            if it and pred(it) and got < k:
                take = dict(it)
                take["n"] = 1
                if n.inv.add(take) is None:
                    it["n"] -= 1
                    got += 1
                    if it["n"] <= 0:
                        inv[i] = None
        if got:
            self.s.world.set_tile(*anchor["p"], tile)
        return got > 0

    def put_in_storage(self, n, anchor):
        tile = self.s.world.get_tile(*anchor["p"])
        if tile is None:
            tile = {"type": "chest", "inv": [None] * 27, "owner": n.id}
        inv = tile.setdefault("inv", [None] * 27)
        own = self._own_seeds(n)
        for i, s in enumerate(n.inv.slots):
            if s and str(s.get("k", "")).startswith("cloth:") and s.get("seed") in own:
                n.inv.slots[i] = None             # one of their own clothes (taken off them): back in the wardrobe it came from
                continue
            if s and not s.get("fav") and not (I.get(s["k"]) or {}).get("food") and (I.get(s["k"]) or {}).get("cat") not in ("weapon", "tool"):
                for j in range(len(inv)):
                    if inv[j] is None:
                        inv[j] = s
                        n.inv.slots[i] = None
                        break
        self.s.world.set_tile(*anchor["p"], tile)

    def find_vendor(self, n, want):
        """A shop selling what we want: the one they know and trust, else the nearest open one in town:
        (building key, counter/stall anchor)."""
        t = n.town
        known = SOCIETY.known_place(self, n, want) if want in SOCIETY.VENDOR_KINDS else None
        if known and known.get("src"):
            e = next((x for x in self.s.townreg.buildings.get(t, []) if x["key"] == known["src"]), None)
            if e and e.get("status") == "built":
                a = next((x for x in e["anchors"] if x["k"] in ("counter", "station") and list(x["p"]) == list(known["p"])), None)
                if a:
                    return (e["key"], a)
        best = None
        types = {"food": ("bakery", "greengrocer", "butchery", "eatery", "general_store", "market_hall", "fish_market", "creamery", "tavern"),
                 "drink": ("tavern", "brewery", "eatery"), "clothes": ("clothier", "boutique", "pawnshop")}.get(want, ())
        for e in self.s.townreg.buildings.get(t, []):
            st = e.get("store") or ("market_hall" if e.get("kind") in ("market_hall", "plaza") else None)
            if st not in types or e["status"] != "built":
                continue
            anchors = [a for a in e["anchors"] if a["k"] in ("counter", "station") and (a.get("c") or a.get("s"))]
            if not anchors:
                continue
            d = math.dist([(e["x0"] + e["x1"]) / 2.0, e["y"], (e["z0"] + e["z1"]) / 2.0], n.pos)
            if best is None or d < best[0]:
                best = (d, e["key"], anchors[0])
        return (best[1], best[2]) if best else None

    def npc_buy(self, n, key, want):
        return self.s.economy.npc_buy(n, key, want)

    def pay_building(self, key, amount):
        if key:
            st = self.s.economy.store(key)
            if st:
                st["cash"] += amount

    def produce(self, n, anchor, dt):
        inst = self.s.economy.produce(n, anchor, dt)
        if inst and self.rng.random() < 0.3:
            n.mind.feel("pride", 0.05, None, "made a fine %s" % I.name_of(inst).lower(), None, self.now())

    def set_vendor(self, n, key, on):
        if not key:
            return
        if on:
            self.vendors[key] = n.id
            st = self.s.economy.store(key)
            if st:
                st["vendor"] = n.id
        elif self.vendors.get(key) == n.id:
            self.vendors.pop(key, None)
            st = self.s.economy.store(key)
            if st:
                st["vendor"] = None

    def _counter_spell(self, n):
        """Shopkeepers take turns at the counter and at their bench in spells of a few game-minutes (and keep at
        whichever they are doing) - never a coin toss every time they think, which had them shuttling between the two."""
        br = self.brains.get(n.id)
        cur = br.current.name if br and br.current else None
        if cur in ("vend", "work"):
            return cur == "vend"
        return (int(self.now() / 400.0) + hash64(n.id)) % 2 == 0

    def job_target(self, n):
        j = n.d.get("job") or {}
        prof = n.profession
        if not j and not prof:
            return None
        e = self.s.townreg.by_key.get(j.get("key")) if j.get("key") else None
        if prof == "farmer":
            field = None
            for be in self.s.townreg.buildings.get(n.town, []):
                if be.get("kind") == "field":
                    fa = [a for a in be["anchors"] if a["k"] == "field"]
                    if fa:
                        if field is None or math.dist(fa[0]["p"], n.pos) < math.dist(field["p"], n.pos):
                            field = fa[0]
            if field:
                return (A.Farm, {"field": field})
        if prof in ("lumberjack",):
            return (A.Gather, {"kind": "wood"})
        if prof in ("miner",):
            return (A.Gather, {"kind": "ore"})
        if e is None:
            return None
        if j.get("station"):
            for a in e["anchors"]:
                if a["k"] == "station" and a.get("station") == j["station"] and a.get("owner") in (None, n.id):
                    a["owner"] = n.id
                    if e.get("store") and any(x["k"] == "counter" for x in e["anchors"]) and self._counter_spell(n):
                        counter = [x for x in e["anchors"] if x["k"] == "counter"][0]
                        return (A.Vend, {"anchor": counter, "building": e["key"]})
                    if a.get("stall"):
                        return (A.Vend, {"anchor": a, "building": e["key"]})
                    return (A.Work, {"anchor": a})
        if prof in ("guard", "soldier"):
            return (A.Patrol, {"town": n.town})
        counters = [x for x in e["anchors"] if x["k"] in ("counter", "desk", "reception")]
        if counters:
            return (A.Vend, {"anchor": counters[0], "building": e["key"]})
        return None

    def wants_work_outfit(self, n):
        wd = (n.d.get("wardrobe") or {}).get("work")
        if not wd:
            return False
        return any(n.outfit.get(k, {}).get("name") != v.get("name") for k, v in wd.items())

    def outfit_mismatch(self, n, sch):
        wd = n.d.get("wardrobe") or {}
        cur = n.outfit
        if not wd:
            return None
        def same(o):
            return o and all(cur.get(k, {}).get("name") == v.get("name") for k, v in o.items())
        care = 0.35 + n.tags.get("neat", 0) * 0.3 + n.tags.get("professional", 0) * 0.3 - n.tags.get("lazy", 0) * 0.2
        # up and about in their nightwear by day (woken in the night, back from a reload...): getting dressed comes first
        # - nobody goes about in pyjamas by day (Sleep itself ends with get_dressed; see dress_time)
        pyjamas = not n.sleeping and C.in_nightwear(cur) and self.dress_time(n, sch)
        if sch["working"] and wd.get("work") and not same(wd["work"]) and n.profession:
            return (0.95 + care * 0.3 if pyjamas else care * 0.8, "work", "I should put on my work clothes")
        if not sch["working"] and not sch["night"] and wd.get("work") and same(wd["work"]) and wd.get("casual") and not same(wd["casual"]):
            return (care * 0.45, "casual", "Work's done - time to change")
        if pyjamas and (wd.get("casual") or wd.get("work") or wd.get("_day")):
            return (0.95 + care * 0.3, self._day_kind(n, sch), "Time to get dressed")
        env = self.s.weather.env_at(n.pos)
        # the winter layer only where it goes with what they have on (never a puffer or a cap over a kimono)
        if (env.get("temp_c", 15) < 4 or getattr(n.body, "cold_stress", 0) > 0.55) and C.outfit_warmth(cur) < 1.6 and wd.get("extra") \
                and any(cur.get(g["slot"], {}).get("name") != g.get("name") and C.layer_fits(cur, g) for g in wd["extra"]):
            return (0.5 + getattr(n.body, "cold_stress", 0) * 0.3, "warm", "It's freezing; I need something warmer")
        if n.modesty_exposure() > 0.2 and self._wardrobe_clothes(n):
            return (0.9, "casual", "I need to get dressed")
        return None

    @staticmethod
    def _day_kind(n, sch):
        """What to get dressed in for the day: work clothes in working hours, else everyday clothes (and into work clothes
        when work begins, as ever)."""
        return "work" if sch.get("working") and n.profession and (n.d.get("wardrobe") or {}).get("work") else "casual"

    def _sched_now(self, n, sch=None):
        if sch is None:
            br = self.brains.get(n.id)
            sch = br.schedule(self) if br is not None else None
        return sch

    def nightwear_time(self, n, sch=None):
        """Whether going to bed now is going to bed for the night (into nightwear, Sleep.on_arrive): in the dark, or once
        their own bedtime has come.  A nap by day - in the morning after sunrise too - is taken in day clothes."""
        if self.is_night():
            return True
        sch = self._sched_now(n, sch)
        return bool(sch and sch.get("night") and sch.get("h", 0.0) >= (n.d.get("sched") or {}).get("bed", 22.0))

    def dress_time(self, n, sch=None):
        """Whether someone up and about should be in day clothes (get_dressed, outfit_mismatch): in their own day, or in
        the morning before their hour with the sun already up - not in the dark of their night, nor once their bedtime
        has come.  Never both this and nightwear_time unless the night is dark and their own day has begun, when sleep
        lasts until they are rested - so nightwear never goes on and off again while they doze in and out of bed."""
        sch = self._sched_now(n, sch)
        if not sch:
            return not self.is_night()
        if not sch.get("night"):
            return True
        return sch.get("h", 0.0) < (n.d.get("sched") or {}).get("bed", 22.0) and not self.is_night()

    def get_dressed(self, n, sch=None):
        """Up for the day and still in their nightwear (Sleep ends with this): into the day's clothes, right there by the
        bed where they took them off - if it is a time to be dressed (dress_time; up in the night, they go back to bed
        as they are).  True if they changed."""
        if not n.alive or not C.in_nightwear(n.outfit):
            return False
        sch = self._sched_now(n, sch)
        if sch is None or not self.dress_time(n, sch):
            return False
        before = self._outfit_key(n.outfit)
        self.change_outfit(n, self._day_kind(n, sch))
        return self._outfit_key(n.outfit) != before

    def change_outfit(self, n, kind):
        """Change into the wardrobe's clothes of a kind: 'work' or 'casual' (the whole outfit), 'sleep' (their nightwear
        over what they have on underneath, the day clothes put away) or 'warm' (the winter jacket and hat over what they
        have on, where those go with it).  Nothing is lost or doubled on the way (see _put_on), and the clients are told
        whenever the look really changed - for every kind."""
        wd = n.d.setdefault("wardrobe", {})
        before = self._outfit_key(n.outfit)
        if kind == "sleep":
            # into their pyjamas or nightgown (wardrobes from older saves get some the first night) - unless they have
            # them on already (back to sleep, or picked up asleep after a reload: the day clothes stay put away)
            if "sleep" not in wd:
                wd["sleep"] = C.nightwear_set(self.rng, n.sex, n.age, 2, n.d.get("culture"))
            if wd.get("sleep") and not C.in_nightwear(n.outfit):
                own = self._own_seeds(n)
                worn = {g.get("seed") for g in n.outfit.values() if g}
                # what they put away last time and that isn't theirs to keep at home stays with them (older saves)
                for g in list((wd.get("_day") or {}).values()):
                    if isinstance(g, dict) and g.get("seed") not in own and g.get("seed") not in worn:
                        self._stow(n, g)
                keep = {k: v for k, v in n.outfit.items() if k in ("inner_top", "inner_bottom")}
                # the day clothes are put away: their own in the wardrobe; given, bought or found ones in their pockets
                # (with nothing else to dress from in the morning, everything goes in the wardrobe, as it always did)
                sets = bool(wd.get("work") or wd.get("casual"))
                wd["_day"] = {k: v for k, v in n.outfit.items() if k not in keep and (not sets or v.get("seed") in own)}
                night = dict(keep)
                night.update(wd["sleep"])
                self._put_on(n, night, own | {g.get("seed") for g in wd["_day"].values()})
        elif kind == "warm":
            out = dict(n.outfit)
            for g in wd.get("extra") or []:
                cur = out.get(g["slot"])
                if (cur is None or cur.get("seed") != g.get("seed")) and C.layer_fits(out, g):
                    out[g["slot"]] = g
            self._put_on(n, out)
        else:
            src = wd.get(kind) or wd.get("_day") or wd.get("casual")
            if src:
                own = None
                new = dict(src)
                if src is wd.get("_day"):         # the day clothes put away for the night, over what they have on underneath
                    new = dict({k: v for k, v in n.outfit.items() if k in ("inner_top", "inner_bottom")}, **src)
                    own = self._own_seeds(n) | {g.get("seed") for g in src.values() if isinstance(g, dict)}
                self._put_on(n, new, own)
                if kind == "work":
                    n.d["dressed_for"] = "work"
                else:
                    n.d["dressed_for"] = "casual"
        if self._outfit_key(n.outfit) != before:
            n.d["app_v"] = n.d.get("app_v", 0) + 1
            self.s.app.broadcast({"t": "npc_look", "id": n.id, "app": n.appearance()})

    @staticmethod
    def _outfit_key(outfit):
        return tuple(sorted((k, (v or {}).get("name"), (v or {}).get("q"), (v or {}).get("seed")) for k, v in (outfit or {}).items()))

    # ------------------------------------------------------------------ clothes: whose they are, and where they go
    @staticmethod
    def _own_seeds(n):
        """The garments their wardrobe keeps for them (its outfits, nightwear and winter layer), by seed.  Anything else
        they have (given, bought, found) is carried: worn, or in their pockets."""
        wd = n.d.get("wardrobe") or {}
        out = set()
        for key in ("work", "casual", "sleep", "extra"):
            o = wd.get(key)
            for g in (o.values() if isinstance(o, dict) else o if isinstance(o, list) else ()):
                if isinstance(g, dict) and g.get("seed") is not None:
                    out.add(g["seed"])
        return out

    def _stow(self, n, g):
        """A garment they have taken off that is not one of their own stays with them: in their pockets, or at their feet
        if those are full.  (Never twice: if it is in their pockets already, it stays there.)"""
        sd = g.get("seed")
        if sd is not None and any(x and x.get("seed") == sd and str(x.get("k", "")).startswith("cloth:") for x in n.inv.slots):
            return
        left = n.inv.add(g)
        if left is not None:
            self.s.entities.drop(left, (n.pos[0], n.pos[1] + 0.5, n.pos[2]), owner=n.id)

    def _put_on(self, n, new, own=None):
        """Dress n in `new` (slot -> garment) without losing or doubling anything: what they had on that is neither part
        of `new` nor one of their own clothes (own: seeds - the wardrobe keeps those) goes into their pockets, and a
        garment of `new` they were carrying is taken out of their pockets as it goes on."""
        own = self._own_seeds(n) if own is None else own
        on = {g.get("seed") for g in new.values() if isinstance(g, dict)} - {None}
        for g in list(n.outfit.values()):
            if g and g.get("seed") not in on and g.get("seed") not in own:
                self._stow(n, g)
        for i, g in enumerate(n.inv.slots):
            if g and str(g.get("k", "")).startswith("cloth:") and g.get("seed") in on:
                n.inv.slots[i] = None
        n.outfit = new

    @staticmethod
    def _drop_from_wardrobe(n, g):
        """g has left n for good (handed to someone): their wardrobe no longer keeps it - so they never put it on again,
        and never hand it over twice."""
        sd = (g or {}).get("seed")
        if sd is None:
            return
        for o in (n.d.get("wardrobe") or {}).values():
            if isinstance(o, dict):
                for slot in [s for s, x in o.items() if isinstance(x, dict) and x.get("seed") == sd]:
                    o.pop(slot)
            elif isinstance(o, list):
                o[:] = [x for x in o if not (isinstance(x, dict) and x.get("seed") == sd)]

    @staticmethod
    def _fits_on(n, g, outfit):
        """A garment n carries that they could put on now: it covers a slot that is bare, and is right for them."""
        return bool(g) and str(g.get("k", "")).startswith("cloth:") and bool(g.get("slot")) and g["slot"] not in outfit \
            and C.wearable(g, n.sex, n.age)

    def outgrow(self, n):
        """Clothes they have grown out of (a newborn's first clothes at C.BABY_AGE, school clothes on a grown-up): a
        wardrobe for their age (clothing.grown_wardrobe), and on with it - their nightwear if they are in theirs.  What
        they had on of their old clothes is left behind with the old wardrobe; anything else they had on stays on if it
        still goes, else into their pockets.  True if their wardrobe changed."""
        if not n.alive:
            return False
        new = C.grown_wardrobe(n.d, n.age)
        if new is None:
            return False
        old_own = self._own_seeds(n)
        asleep = C.in_nightwear(n.outfit)
        n.d["wardrobe"] = new
        if asleep and new.get("sleep"):
            target = dict({k: v for k, v in new["casual"].items() if k in ("inner_top", "inner_bottom")}, **new["sleep"])
        else:
            target = dict(new["work"] if n.d.get("dressed_for") == "work" and new.get("work") else new["casual"])
        for slot, g in n.outfit.items():
            if g and g.get("seed") not in old_own and slot not in target and C.wearable(g, n.sex, n.age) and C.layer_fits(target, g):
                target[slot] = g
        before = self._outfit_key(n.outfit)
        self._put_on(n, target, old_own | self._own_seeds(n))
        if self._outfit_key(n.outfit) != before:
            n.d["app_v"] = n.d.get("app_v", 0) + 1
            self.s.app.broadcast({"t": "npc_look", "id": n.id, "app": n.appearance()})
        return True

    def cover_up(self, n):
        """Put on whatever there is to put on: at home, what's in their wardrobe; then, if that isn't enough or they
        are away from home, clothes in their pockets that are right for them (their sex, their age).  Nothing they had
        on is lost (see _put_on).  The clients are told only when the outfit really changed (every message rebuilds the
        model).  Returns True if they put something on."""
        if n.modesty_exposure() <= 0.2:
            return False
        before = self._outfit_key(n.outfit)
        src = self._wardrobe_clothes(n)
        if src and self.privacy_of(n) in ("private", "home") and self._in_own_home(n):
            wd = n.d.get("wardrobe") or {}
            if src is wd.get("_day"):             # the day clothes put away for the night, over what they have on underneath
                self._put_on(n, dict({k: v for k, v in n.outfit.items() if k in ("inner_top", "inner_bottom")}, **src),
                             self._own_seeds(n) | {g.get("seed") for g in src.values() if isinstance(g, dict)})
            else:
                self._put_on(n, dict(src))
        if n.modesty_exposure() > 0.2:
            out = None
            for i, g in enumerate(n.inv.slots):
                if self._fits_on(n, g, out if out is not None else n.outfit):
                    out = dict(n.outfit) if out is None else out
                    out[g["slot"]] = g
                    n.inv.slots[i] = None
            if out is not None:
                n.outfit = out
        if self._outfit_key(n.outfit) == before:
            return False
        n.d["app_v"] = n.d.get("app_v", 0) + 1
        self.s.app.broadcast({"t": "npc_look", "id": n.id, "app": n.appearance()})
        return True

    # ------------------------------------------------------------------ clothes: finding some, lending some
    def clothes_source(self, n):
        """The best way this person knows to get something on right now: (kind, data) with kind one of
        'ground' (a garment lying near them that is right for them), 'friend' (someone close they trust who's right
        here), 'shop' (a clothier they can afford), 'home' (their wardrobe) - nearest first, or None."""
        options = []
        for pc in n.percepts:
            if pc["kind"] == "item" and str((pc.get("item") or {}).get("k", "")).startswith("cloth:"):
                d = pc.get("dist")
                if d is None:
                    d = math.dist(pc["pos"], n.pos)
                if d >= 20:
                    continue
                g = pc["item"]
                if self._fits_on(n, g, n.outfit) and (not pc.get("owner") or pc.get("owner") == n.id):
                    options.append((d * 0.6, "ground", {"item": pc["id"]}))
        for pc in n.percepts:
            if pc["kind"] != "person" or pc["dist"] > 25 or pc.get("player"):
                continue
            o = self.active.get(pc["id"])
            r = n.mind.rel.get(pc["id"]) or {}
            if o is None or not o.alive or o.sleeping or o.modesty_exposure() > 0.25:
                continue
            if (r.get("kin") or r.get("like", 0) > 0.3 or r.get("romance", 0) > 0.4) and self.spare_garment(o, n, take=False):
                options.append((pc["dist"] + 4.0, "friend", {"other": pc["id"]}))
        if n.wallet >= 4:
            v = self.find_vendor(n, "clothes")
            if v:
                e = self.s.townreg.by_key.get(v[0])
                if e is not None:
                    d = math.dist([(e["x0"] + e["x1"]) / 2.0, e["y"], (e["z0"] + e["z1"]) / 2.0], n.pos)
                    options.append((d + 10.0, "shop", {"building": v[0], "anchor": v[1]}))
        ds = self.dress_spot(n)
        if ds is not None:
            options.append((math.dist(ds, n.pos) + 6.0, "home", {"spot": ds}))
        if not options:
            return None
        options.sort(key=lambda o: o[0])
        return options[0][1], options[0][2]

    def spare_garment(self, giver, for_n, take=True):
        """Something the giver can hand over without being left underdressed themselves: spare clothes they carry,
        or a coat or jacket worn over other clothes - and only what is right for the one it is for (their sex, their
        age: never grown-up or flirtatious clothes for a child).  take=True removes it from them, for good: their
        wardrobe no longer keeps it."""
        def fits(g):
            return self._fits_on(for_n, g, for_n.outfit)
        for i, g in enumerate(giver.inv.slots):
            if g and str(g.get("k", "")).startswith("cloth:") and fits(g):
                if take:
                    giver.inv.slots[i] = None
                    self._drop_from_wardrobe(giver, g)
                return g
        for slot in ("coat", "jacket"):
            g = giver.outfit.get(slot)
            if fits(g) and any(k in giver.outfit for k in ("outer_top", "dress")):
                if take:
                    giver.outfit = {k: v for k, v in giver.outfit.items() if k != slot}
                    self._drop_from_wardrobe(giver, g)
                    giver.d["app_v"] = giver.d.get("app_v", 0) + 1
                    self.s.app.broadcast({"t": "npc_look", "id": giver.id, "app": giver.appearance()})
                return g
        return None

    def give_clothes(self, giver, tid):
        """giver hands something to wear to tid (a person, or the player).  Returns the garment, or None."""
        p = self.s.player
        now = self.now()
        if tid == p.id:
            g = None
            for i, x in enumerate(giver.inv.slots):
                if x and str(x.get("k", "")).startswith("cloth:"):
                    g = x
                    giver.inv.slots[i] = None
                    break
            if g is None:
                for slot in ("coat", "jacket"):
                    x = giver.outfit.get(slot)
                    if x and any(k in giver.outfit for k in ("outer_top", "dress")):
                        g = x
                        giver.outfit = {k: v for k, v in giver.outfit.items() if k != slot}
                        giver.d["app_v"] = giver.d.get("app_v", 0) + 1
                        self.s.app.broadcast({"t": "npc_look", "id": giver.id, "app": giver.appearance()})
                        break
            if g is None:
                return None
            self._drop_from_wardrobe(giver, g)            # handed over for good: never put on (or given) again
            left = p.inv.add(g)
            if left:
                self.s.entities.drop(left, (p.pos[0], p.pos[1] + 0.5, p.pos[2]), owner=p.id)
            self.s.notify("npc", "%s gives you %s to wear." % (giver.d["first"], g.get("name", "something").lower()))
            if hasattr(self.s, "push_inventory"):
                for c in list(self.s.app.clients):
                    try:
                        self.s.push_inventory(c)
                    except Exception:
                        pass
            return g
        o = self.active.get(tid)
        if o is None or not o.alive or o.d.get("display"):
            return None                           # (held in a Display Stand's field: the light covers them, hands cuffed)
        g = self.spare_garment(giver, o, take=True)
        if g is None:
            return None
        if o.inv.add(g) is not None:
            # their pockets are full: it goes straight on (it covers something they have bare, and is right for them)
            o.outfit = dict(o.outfit)
            o.outfit[g["slot"]] = g
            o.d["app_v"] = o.d.get("app_v", 0) + 1
            self.s.app.broadcast({"t": "npc_look", "id": o.id, "app": o.appearance()})
        o.mind.feel("gratitude", 0.6, giver.id, "%s gave me something to wear" % giver.d["first"], None, now)
        o.mind.adjust(giver.id, like=0.15, trust=0.1)
        o.mind.remember(now, "help", "%s gave me %s to wear when I had nothing on" % (giver.d["first"], g.get("name", "something").lower()),
                        giver.id, [round(v) for v in o.pos], 0.7, 0.7, tags=["help", "clothes"])
        giver.mind.feel("pride", 0.2, None, "I helped %s" % o.d["first"], None, now)
        giver.mind.remember(now, "help", "I gave %s my %s - they had nothing on" % (o.d["first"], g.get("name", "clothes").lower()),
                            o.id, [round(v) for v in giver.pos], 0.4, 0.5, tags=["help", "clothes"])
        return g

    def can_spare(self, giver, tid):
        """Has giver anything to hand tid to wear (without being left underdressed themselves)?"""
        if tid == self.s.player.id:
            if any(x and str(x.get("k", "")).startswith("cloth:") for x in giver.inv.slots):
                return True
            return any(giver.outfit.get(sl) for sl in ("coat", "jacket")) and any(k in giver.outfit for k in ("outer_top", "dress"))
        o = self.active.get(tid)
        return o is not None and o.alive and self.spare_garment(giver, o, take=False) is not None

    def report_indecency(self, n, tid):
        """A stickler for decency saw someone practically naked in public: it becomes something to report."""
        o = self.active.get(tid)
        if o is not None and o.d.get("display"):
            return                                # held in a Display Stand's field: a captive, covered by its light
        pos = self.entity_pos(tid) or n.pos
        SOCIETY.witnessed(self, n, "public indecency", tid, None, pos, self.now())

    def exposed_lines(self, n, tid, ex):
        """What someone says on seeing another person underdressed, by who they are."""
        tg, vl = n.tags, n.values
        r = n.mind.rel.get(tid) or {}
        if n.age < 13:
            return self.rng.choice(["Eww!", "Why aren't you dressed?", "Muuum!"])
        if tg.get("kind", 0) > 0.4 or r.get("kin") or r.get("like", 0) > 0.4:
            return self.rng.choice(["Are you all right? Do you need something to wear?", "Oh no - here, let me help.", "What happened to your clothes?"])
        if vl.get("modesty", 0.5) > 0.65 or tg.get("shy", 0) > 0.5:
            return self.rng.choice(["Oh! I- I'm sorry!", "Goodness...", "I didn't see anything!"])
        if tg.get("pious", 0) > 0.4 or tg.get("lawful", 0) > 0.5:
            return self.rng.choice(["Cover yourself! Have you no shame?", "Shameless!", "This is a decent town!"])
        if max(tg.get("impulsive", 0), tg.get("rebellious", 0)) > 0.4:
            return self.rng.choice(["Ha! Lost your clothes?", "Nice day for it!", "Well, that's one way to cool off."])
        return self.rng.choice(["Oh!", "Er... hello.", "Are you... all right?"])

    @staticmethod
    def pocket_clothes(n):
        """Garments they carry that would cover an empty slot and are right for them (the very ones cover_up puts on,
        so PutOn never starts with nothing it may put on)."""
        return [g for g in n.inv.slots if NPCManager._fits_on(n, g, n.outfit)]

    @staticmethod
    def _wardrobe_clothes(n):
        wd = n.d.get("wardrobe") or {}
        return wd.get("casual") or wd.get("work") or wd.get("_day") or None

    def _in_own_home(self, n):
        e = self.s.townreg.building_at(n.pos[0], n.pos[2])
        return e is not None and e["key"] == (n.d.get("home") or {}).get("key")

    def dress_spot(self, n):
        """Where this person knows they can get dressed: their wardrobe at home (or, with clothes stored at home but
        no wardrobe piece, a bedroom or bath there).  None if they know of nowhere."""
        if not self._wardrobe_clothes(n):
            return None
        e = self._home(n)
        if e is None:
            return None
        reg = self.s.townreg
        for kinds in (("wardrobe",), ("bed", "bath")):
            for a in self._anchors(e, kinds):
                if a.get("s") and reg.anchor_ok(a):
                    return tuple(a["s"])
        return None

    def safe_spot(self, n, avoid=(), dress=True):
        """Somewhere to get out of sight.  With clothes at home: home to get dressed.  Otherwise a bath or bedroom at
        home that no outsider can see, else the nearest place out of everybody's sight.  Never where they stand now
        or a spot in `avoid` (where they were found already)."""
        bad = {tuple(int(v) for v in c) for c in avoid}
        here = (int(math.floor(n.pos[0])), int(math.floor(n.pos[1] + 0.05)), int(math.floor(n.pos[2])))
        bad.add(here)
        ds = self.dress_spot(n) if dress else None
        if ds is not None and ds not in bad:
            return ds
        e = self._home(n)
        if e:
            reg = self.s.townreg
            for kind in ("bath", "bed", "wardrobe"):
                for a in self._anchors(e, (kind,)):
                    st = tuple(a["s"]) if a.get("s") else None
                    if st and st not in bad and reg.anchor_ok(a) and self.observers_at(st, n, outsiders=True) == 0:
                        return st
        # otherwise: the nearest standable cell out of everybody's sight
        for r in (6, 10, 14, 20):
            for _ in range(10):
                cell = nav.nearest_standable(self.s.world, here[0] + self.rng.randint(-r, r), here[1], here[2] + self.rng.randint(-r, r), 2)
                if cell and tuple(cell) not in bad and math.dist(cell, here) > 2.5 and self.observers_at(cell, n) == 0:
                    return tuple(cell)
        return None

    def flee_spot(self, n, dist=11.0):
        """Nowhere left to hide: away from the eyes on them (opposite the watchers), out of their sight if possible."""
        ws = [self.entity_pos(oid) for oid, _ in getattr(n, "watched_by", [])]
        ws = [q for q in ws if q]
        if ws:
            cx, cz = sum(q[0] for q in ws) / len(ws), sum(q[2] for q in ws) / len(ws)
            ang = math.atan2(n.pos[2] - cz, n.pos[0] - cx)
        else:
            ang = self.rng.uniform(0.0, math.tau)
        best = None
        for _ in range(10):
            a = ang + self.rng.uniform(-0.9, 0.9)
            d = dist + self.rng.uniform(-2.0, 6.0)
            cell = nav.nearest_standable(self.s.world, int(math.floor(n.pos[0] + math.cos(a) * d)), int(math.floor(n.pos[1] + 0.05)),
                                         int(math.floor(n.pos[2] + math.sin(a) * d)), 3)
            if not cell:
                continue
            obs = self.observers_at(cell, n)
            if best is None or obs < best[0]:
                best = (obs, tuple(cell))
                if obs == 0:
                    break
        return best[1] if best else None

    def observers_at(self, cell, n, outsiders=False):
        """How many people (and the player) awake within 18 m have a line of sight to that spot.  outsiders: only
        count people who aren't family or their partner."""
        cnt = 0
        for o in list(self.active.values()) + [self.s.player]:
            if o is n or getattr(o, "sleeping", False) or getattr(getattr(o, "body", None), "unconscious", False) \
                    or not getattr(getattr(o, "body", None), "alive", True):
                continue
            if outsiders:
                r = n.mind.rel.get(o.id) or {}
                if r.get("kin") or r.get("romance", 0) > 0.5 or "love" in r.get("tags", ()):
                    continue
            pos = o.pos
            if math.dist(pos, cell) < 18 and P.raycast_visibility(self.s.world, (pos[0], pos[1] + 1.6, pos[2]), (cell[0] + 0.5, cell[1] + 1.0, cell[2] + 0.5)) > 0.3:
                cnt += 1
        return cnt

    def wont_stop_for_player(self, n):
        """Why this person won't stop to talk to the player right now, or None.  Running, hiding, fighting, a threat,
        fear, pain or shame always come first: the player can be ignored."""
        if n.d.get("display"):
            return None                           # held in a Display Stand's field: they can't go anywhere, they answer
        br = self.brains.get(n.id)
        cur = br.current if br else None
        if cur is not None and cur.group in ("safety", "combat"):
            return {"hide": "hide", "flee": "flee"}.get(cur.name, "busy")
        if self.threat_of(n):
            return "flee"
        if self.shame_pressure(n) > 0.3:
            return "hide"
        emo = n.mind.emotions
        if emo.get("fear", 0.0) > 0.6:
            return "flee"
        b = n.body
        if b.bleeding() > 1.0 or b.thirst > 0.92 or b.hunger > 0.95 or b.temp < 35.5:
            return "need"
        return None

    def brush_off(self, n, why):
        lines = {"hide": ["Don't look at me!", "Please - look away!", "Not now, not like this!", "Go away!"],
                 "flee": ["Not now!", "Get away from me!", "Out of my way!"],
                 "busy": ["Not now!", "Can't talk!"],
                 "need": ["Later - I need to see to something.", "Not now, please."]}
        return self.rng.choice(lines.get(why, lines["busy"]))

    def privacy_ok(self, n, cell):
        priv = self.s.townreg.privacy_at(cell[0], cell[1], cell[2])
        if priv in ("private", "home", "staff"):
            e = self.s.townreg.building_at(cell[0], cell[2])
            return e is not None and (e["key"] == (n.d.get("home") or {}).get("key") or e["key"] == (n.d.get("job") or {}).get("key"))
        return True

    def path_budget(self, n, want):
        """How many path-search nodes this person may expand now (shared per tick)."""
        k = min(want, max(0, getattr(self, "path_left", PATH_BUDGET)))
        self.path_left = getattr(self, "path_left", PATH_BUDGET) - k
        return k

    def situ_budget(self, n, want):
        """How many nodes of an enclosure fill this person may expand now (shared per tick, apart from routes)."""
        k = min(want, max(0, getattr(self, "situ_left", SITU_BUDGET)))
        self.situ_left = getattr(self, "situ_left", SITU_BUDGET) - k
        return k

    # -- keys and locks -------------------------------------------------------------------------------------
    def has_key(self, n, x, y, z):
        """Does this person hold the key to the door at (x, y, z)?  Their own home's and workplace's doors."""
        reg = self.s.townreg
        e = reg.building_at(x, z)
        if e is None:
            for dx, dz in B.DIRS:
                e = reg.building_at(x + dx, z + dz)
                if e is not None:
                    break
        return e is not None and e["key"] in ((n.d.get("home") or {}).get("key"), (n.d.get("job") or {}).get("key"))

    def _door_key(self, x, y, z, who):
        return getattr(who, "d", None) is not None and self.has_key(who, x, y, z)

    def _door_rattled(self, x, y, z, who):
        """Someone without the key tried a locked door: the handle rattles, and they take in that it's locked."""
        self.hear_noise((x + 0.5, y + 1.0, z + 0.5), 0.35, "rattle", getattr(who, "id", None))
        if getattr(who, "d", None) is not None:
            SIT.mark(who)
            st = SIT.state(who)
            st["door_t"] = self.now()
            if (who.d.get("captive") or {}).get("b", 0) < 0.3 and self.rng.random() < 0.5:
                self.say(who, self.rng.choice(["Locked?", "Huh - it's locked.", "That's odd, it won't open."]))

    def on_lock(self, x, y, z, locked, by):
        """A door was locked or unlocked: everyone nearby looks again at whether they can get out."""
        self.situ.on_block(x, y, z)
        for n in self.active.values():
            if n.alive and abs(n.pos[0] - x) < 40 and abs(n.pos[2] - z) < 40 and abs(n.pos[1] - y) < 16:
                SIT.mark(n)

    # -- the NPC Collar ----------------------------------------------------------------------------------------
    COLLAR_LEN = COLLAR_LEN

    def collar_toggle(self, conn, nid):
        """Use the NPC Collar on someone: put it on (a grown-up only) and take hold of the chain; on someone wearing
        it, take it off again - or, if the chain was let go of, pick it up."""
        p = self.s.player
        held = p.held()
        if not held or held.get("k") != "npc_collar":
            return
        n = self.active.get(nid)
        if n is None:
            return self.s.send(conn, {"t": "notify", "kind": "info", "text": "There's nobody there."})
        if n.d.get("display"):
            return self.s.send(conn, {"t": "notify", "kind": "info", "text": "The field won't let the collar through."})
        if math.dist(n.pos, p.pos) > 3.6:
            return self.s.send(conn, {"t": "notify", "kind": "info", "text": "Get closer."})
        col = n.d.get("collar")
        if col:
            if col.get("hook"):
                return self.collar_unhook(conn, n.id)         # chained to a wall: the chain comes back to the hand first
            if n.alive and col.get("by") == p.id and p.leash != n.id:
                self._take_chain(n, conn)
                return
            return self.collar_off(n, conn)
        if not n.alive:
            return
        if n.age < 18:
            return self.s.send(conn, {"t": "notify", "kind": "warn", "text": "You can't do that."})
        on = held.get("on")
        if on and on != n.id:
            o = self.active.get(on)
            rec = o.d if o is not None else (self.load_record(on) or {})
            if rec.get("collar"):
                return self.s.send(conn, {"t": "notify", "kind": "info", "text": "Your collar is on %s." % self.name_of(on)})
            held.pop("on", None)
        self.collar_on(n, conn)

    def _take_chain(self, n, conn):
        p = self.s.player
        p.leash = n.id
        br = self.brains.get(n.id)
        if br:
            br.switch(A.Leashed(holder=p.id), self)
        self.s.send(conn, {"t": "leash", "id": n.id, "len": COLLAR_LEN})
        self.s.send(conn, {"t": "notify", "kind": "info", "text": "You take hold of the chain again."})

    def collar_on(self, n, conn=None):
        p = self.s.player
        now = self.now()
        n.d["collar"] = {"by": p.id, "t": now, "prev": self._context(n)}
        held = p.held()
        if held and held.get("k") == "npc_collar":
            held["on"] = n.id
        p.leash = n.id
        if n.sleeping or n.sitting:
            br0 = self.brains.get(n.id)
            if br0:
                br0.finish(self, interrupted=True)
            n.sleeping = False
            n.sitting = None
        courage = n.stats.get("courage", 0.5)
        m = n.mind
        m.feel("surprise", 0.85, p.id, "a collar snapped shut round my neck", None, now)
        m.feel("fear", 0.45 * (1.25 - courage), p.id, "someone put a collar on me", None, now)
        m.feel("anger", 0.25 + n.tags.get("aggressive", 0) * 0.3 + n.tags.get("proud", 0) * 0.3, p.id, "how dare they", None, now)
        m.adjust(p.id, like=-0.4, trust=-0.6, fear=0.4)
        m.remember(now, "captive", "%s put a collar on me and took hold of the chain" % p.name, p.id, [round(v) for v in n.pos], -0.8, 0.9,
                   tags=["captive", "collar"])
        SIT.mark(n)
        self.witness(n.pos, "kidnapping", p.id, n.id)            # in plain sight, it's a crime
        br = self.brains.get(n.id)
        if br:
            br.switch(A.Leashed(holder=p.id, first=True), self)
        self.s.app.broadcast({"t": "fx", "kind": "collar", "id": n.id, "on": True, "pos": [round(v, 2) for v in n.pos]})
        if conn is not None:
            self.s.send(conn, {"t": "leash", "id": n.id, "len": COLLAR_LEN})
            self.s.send(conn, {"t": "notify", "kind": "info", "text": "You put the collar on %s." % n.d["first"]})
            self.s.push_inventory(conn)

    def collar_off(self, n, conn=None, why="player"):
        """Take the collar off: they're themselves again - how they take it depends on who they are - and then they
        go back to whatever they were doing before."""
        p = self.s.player
        now = self.now()
        col = n.d.pop("collar", None) or {}
        if col.get("hook"):
            hk = col.pop("hook")
            item = hk.get("item")
            if item:
                item.pop("on", None)
                left = p.inv.add(item)                     # the collar comes back to the player off the hook
                if left:
                    self.s.entities.drop(left, (p.pos[0], p.pos[1] + 1.0, p.pos[2]))
            self.s.app.broadcast({"t": "fx", "kind": "collar_unhook", "id": n.id, "pos": hk["at"]})
        if p.leash == n.id:
            p.leash = None
        for it in p.inv.slots:
            if it and it.get("k") == "npc_collar" and it.get("on") == n.id:
                it.pop("on", None)
        br = self.brains.get(n.id)
        if br and isinstance(br.current, A.Leashed):
            br.finish(self, interrupted=True)
        self.s.app.broadcast({"t": "fx", "kind": "collar", "id": n.id, "on": False, "pos": [round(v, 2) for v in n.pos]})
        if conn is not None:
            self.s.send(conn, {"t": "leash", "id": None})
            self.s.send(conn, {"t": "notify", "kind": "info", "text": "You take the collar off %s." % n.d["first"]})
            self.s.push_inventory(conn)
        if not n.alive:
            return
        dur = now - col.get("t", now)
        m = n.mind
        t = n.tags
        courage = n.stats.get("courage", 0.5)
        fear = m.emotions.get("fear", 0.0)
        anger = m.emotions.get("anger", 0.0)
        m.remember(now, "captive", "%s kept me on a chain%s, then took the collar off" % (
            p.name, " for a long while" if dur > 600 else ""), p.id, [round(v) for v in n.pos], -0.7, 0.85, tags=["captive", "collar"])
        m.feel("joy", 0.35, None, "the collar is off", None, now)
        for e in ("fear", "anxiety"):
            if e in m.emotions:
                m.emotions[e] *= 0.75
        cap = n.d.get("captive")
        if cap:
            cap["b"] = min(cap.get("b", 0.0), 0.4)
            cap["frantic"] = 0.0
        # how they take it
        sc = {"flee": fear * 1.2 + t.get("anxious", 0) * 0.5 + t.get("shy", 0) * 0.3 + (1.0 - courage) * 0.4,
              "rage": anger * 1.1 + t.get("aggressive", 0) * 0.7 + t.get("proud", 0) * 0.4 + courage * 0.3 - 0.35,
              "relief": 0.35 + t.get("kind", 0) * 0.5 + t.get("agreeable", 0) * 0.4 + t.get("forgiving", 0) * 0.5,
              "cold": 0.25 + t.get("proud", 0) * 0.4 + t.get("cunning", 0) * 0.5 + t.get("disciplined", 0) * 0.3}
        for k in sc:
            sc[k] += self.rng.uniform(0.0, 0.2)
        how = max(sc, key=sc.get)
        n.d["collar_off"] = {"t": now, "how": how}
        lines = {"flee": ["Stay away from me!", "Don't- don't come near me!", "I'm going. I'm going!"],
                 "rage": ["Don't you EVER touch me again!", "You'll pay for that.", "Get away from me before I do something!"],
                 "relief": ["Thank you... I- I just want to go home.", "Oh, thank goodness...", "Is it over? It's over..."],
                 "cold": ["...We're done here.", "Don't think I'll forget this.", "Hm. Finally."]}[how]
        self.say(n, self.rng.choice(lines))
        if n.age >= 10:
            w = 0.6 + t.get("lawful", 0) * 0.3 + courage * 0.2 + (0.3 if how == "rage" else 0.0)
            m.intents.add("report", min(1.3, w), now, target=p.id, data={"crime": "kidnapping", "pos": [round(v) for v in n.pos],
                                                                         "victim": n.id}, ttl=SOCIETY.GAME_DAY)
        if br is None:
            return
        if how == "flee":
            br.switch(A.Flee(threat=p.id), self)
        elif how == "rage" and courage > 0.6 and anger > 0.5 and n.body.health() > 0.5:
            br.switch(A.Fight(target=p.id), self)
        elif how == "rage":
            br.switch(A.Emote(kind="rage", line=None), self)
        else:
            self._restore_activity(n, col.get("prev"))        # back to what they were doing

    def _restore_activity(self, n, prev):
        """Start again what they were doing before (walking back to it from wherever they are now)."""
        br = self.brains.get(n.id)
        cls = A.GROUP.get((prev or {}).get("act") or "")
        if br is None or cls is None or cls in (A.Leashed, A.Disoriented, A.Flee, A.Fight, A.Escape, A.BreakOut, A.Cower, A.Plead,
                                                A.CallForHelp, A.Displayed):
            return False
        try:
            return br.switch(cls(**(prev.get("kw") or {})), self)
        except TypeError:
            return False

    def collar_tug(self):
        """The player yanks the chain: whoever is on it is jerked toward them and stumbles - and takes it as they
        are (fear in the timid, fury in the proud, the fierce yank back)."""
        p = self.s.player
        n = self.active.get(p.leash) if p.leash else None
        if n is None or not n.alive or not n.d.get("collar"):
            return
        now = self.now()
        if now - getattr(n, "tug_t", -1e9) < 0.8:
            return
        n.tug_t = now
        d = math.hypot(p.pos[0] - n.pos[0], p.pos[2] - n.pos[2])
        if d < 1.2:
            return
        n.tug = {"t": now, "dir": [(p.pos[0] - n.pos[0]) / d, (p.pos[2] - n.pos[2]) / d], "pull": min(2.2, 0.6 + max(0.0, d - 1.5) * 0.6)}
        self.hear_noise(n.pos, 0.3, "chain", p.id)
        self.s.app.broadcast({"t": "fx", "kind": "collar_tug", "id": n.id})
        m = n.mind
        t = n.tags
        hot = t.get("proud", 0) + t.get("aggressive", 0) + t.get("rebellious", 0) > 0.7
        m.feel("anger" if hot else "fear", 0.15 + (0.1 if hot else 0.0), p.id, "they yanked the chain", None, now)
        m.adjust(p.id, like=-0.06, trust=-0.04)
        if getattr(n, "watched", 0.0) > 0.25:
            m.approach("embarrassment", 0.5, 0.2, None, "yanked about on a chain in front of people", None, now)
        if self.rng.random() < 0.7:
            self.say(n, self.rng.choice(["Ow!", "Stop pulling!", "Don't yank me about!", "Ngh-!", "Alright, alright!"]
                                        if not hot else ["Don't you dare!", "Try that again!", "Let GO!"]))

    # -- the chain hooked to a wall ------------------------------------------------------------------------------
    HOOK_FACES = [(0, -1, 0), (0, 1, 0), (0, 0, -1), (0, 0, 1), (-1, 0, 0), (1, 0, 0)]     # bottom, top, north, south, west, east

    def collar_hook(self, conn, x, y, z, face):
        """The collar's chain in hand, used on a block: the chain is fixed to a metal hook on that face, and the collar
        (the item: collar and chain) stays there with it.  The person on it is held within the chain's reach of the
        hook - otherwise they get on with what they can."""
        p = self.s.player
        n = self.active.get(p.leash) if p.leash else None
        if n is None or not n.d.get("collar"):
            return self.s.send(conn, {"t": "notify", "kind": "info", "text": "You aren't holding anyone's chain."})
        w = self.s.world
        bid = w.get(x, y, z)
        try:
            face = int(face)
        except (TypeError, ValueError):
            return
        if not bid or not B.SOLID[bid] or not (0 <= face < 6) or not self.s._reach_ok(x, y, z, 5.5):
            return self.s.send(conn, {"t": "notify", "kind": "info", "text": "Fix the chain to something solid within reach."})
        nx, ny, nz = self.HOOK_FACES[face]
        if w.get(x + nx, y + ny, z + nz) not in (0,) and not B.REPLACEABLE[w.get(x + nx, y + ny, z + nz) or 0]:
            return self.s.send(conn, {"t": "notify", "kind": "info", "text": "There's no room for a hook there."})
        at = [round(x + 0.5 + nx * 0.56, 3), round(y + 0.5 + ny * 0.56, 3), round(z + 0.5 + nz * 0.56, 3)]
        if math.hypot(at[0] - n.pos[0], at[2] - n.pos[2]) > COLLAR_LEN + 0.8:
            return self.s.send(conn, {"t": "notify", "kind": "info", "text": "The chain won't reach that far."})
        # the collar item goes with the chain onto the hook
        item = None
        for i, it in enumerate(p.inv.slots):
            if it and it.get("k") == "npc_collar" and it.get("on") == n.id:
                item = it
                p.inv.slots[i] = None
                break
        n.d["collar"]["hook"] = {"block": [x, y, z], "face": face, "at": at, "item": item or I.make("npc_collar", on=n.id)}
        p.leash = None
        br = self.brains.get(n.id)
        if br and isinstance(br.current, A.Leashed):
            br.finish(self, interrupted=True)
        n.mind.feel("fear", 0.15, p.id, "chained to the wall", None, self.now())
        self.say(n, self.rng.choice(["You can't leave me here like this!", "No - don't chain me up!", "Come back!", "Please, not like this..."]))
        self.s.app.broadcast({"t": "fx", "kind": "collar_hook", "id": n.id, "pos": at})
        self.s.send(conn, {"t": "leash", "id": None})
        self.s.send(conn, {"t": "notify", "kind": "info", "text": "You fix the chain to the hook."})
        self.s.push_inventory(conn)
        SIT.mark(n)

    def collar_unhook(self, conn, nid, drop=False):
        """Take the chain back off its hook: the collar item back into the hotbar or pack and the chain in hand again
        (drop=True: the hook's block is gone - the chain falls free and the item drops where the hook was)."""
        p = self.s.player
        n = self.active.get(nid)
        col = (n.d.get("collar") if n is not None else None) or {}
        hk = col.pop("hook", None)
        if not hk:
            return
        item = hk.get("item") or I.make("npc_collar", on=nid)
        item["on"] = nid
        if drop:
            self.s.entities.drop(item, (hk["at"][0], hk["at"][1], hk["at"][2]))
            self.s.app.broadcast({"t": "fx", "kind": "collar_unhook", "id": nid, "pos": hk["at"]})
            return
        if conn is not None and math.dist(hk["at"], (p.pos[0], p.pos[1] + 1.4, p.pos[2])) > 6.0:
            col["hook"] = hk
            return self.s.send(conn, {"t": "notify", "kind": "info", "text": "Get closer to the hook."})
        left = p.inv.add(item)
        if left:
            self.s.entities.drop(left, (p.pos[0], p.pos[1] + 1.0, p.pos[2]))
        if p.leash is None and n is not None and n.alive:
            p.leash = nid
            if conn is not None:
                self.s.send(conn, {"t": "leash", "id": nid, "len": COLLAR_LEN})
        self.s.app.broadcast({"t": "fx", "kind": "collar_unhook", "id": nid, "pos": hk["at"]})
        if conn is not None:
            self.s.send(conn, {"t": "notify", "kind": "info", "text": "You take the chain off the hook."})
            self.s.push_inventory(conn)

    def _tether(self, n, dt):
        """Someone chained to a hook goes about whatever they can - within the chain's reach of it.  Past it, the
        chain holds them (and a hook whose block is gone lets go)."""
        hk = (n.d.get("collar") or {}).get("hook")
        if not hk:
            return
        b = hk["block"]
        if self.s.world.get(b[0], b[1], b[2]) in (0, None) and self.s.world.get_chunk(b[0] >> 4, b[2] >> 4) is not None:
            self.collar_unhook(None, n.id, drop=True)
            self.say(n, self.rng.choice(["It came loose!", "The hook's gone!"]))
            return
        at = hk["at"]
        dx, dz = n.pos[0] - at[0], n.pos[2] - at[2]
        d = math.hypot(dx, dz)
        L = COLLAR_LEN
        if d > L and d > 1e-6:
            # back along the chain to its full length (with collisions, so never into a wall)
            k = (d - L) / d
            vel = [-dx * k / max(dt, 1e-3), 0.0, -dz * k / max(dt, 1e-3)]
            np_, nv, og, hit = nav.move_entity(self.s.world, n.pos, vel, dt, gravity=False)
            n.pos = np_
            n.vel[0] = n.vel[2] = 0.0
            n.tether_t = self.now()
            if hit:
                n.pos = [at[0] + dx / d * L, n.pos[1], at[2] + dz / d * L] if not nav.embedded(self.s.world, [at[0] + dx / d * L, n.pos[1], at[2] + dz / d * L]) else n.pos
        n.tugging = d > L - 0.25

    def leash_holder(self, n):
        p = self.s.player
        return p.id if (p.leash == n.id and n.d.get("collar")) else None

    def leash_mood(self, n):
        """How they take being led on a chain right now: comply, plead, resist, panic or fight - by who they are, how
        they feel, how tired they are and how long it has gone on."""
        t = n.tags
        m = n.mind.emotions
        courage = n.stats.get("courage", 0.5)
        fear, anger = m.get("fear", 0.0), m.get("anger", 0.0)
        col = n.d.get("collar") or {}
        dur = self.now() - col.get("t", self.now())
        tired = 1.0 - n.body.energy
        sc = {"comply": 0.3 + fear * 0.6 * (1.0 - courage) + t.get("shy", 0) * 0.3 + t.get("agreeable", 0) * 0.3 + tired * 0.4 + min(0.5, dur / 600.0),
              "plead": 0.25 + t.get("kind", 0) * 0.3 + t.get("anxious", 0) * 0.3 + (1.0 - courage) * 0.3,
              "resist": 0.2 + courage * 0.5 + t.get("proud", 0) * 0.5 + t.get("rebellious", 0) * 0.5 + anger * 0.4 - min(0.4, dur / 900.0),
              "panic": fear * 0.8 + t.get("anxious", 0) * 0.4 - courage * 0.3,
              "fight": (anger * 0.8 + t.get("aggressive", 0) * 0.7 + courage * 0.4 - 0.55) if n.age >= 16 and n.body.health() > 0.4 else -1.0}
        for k in sc:
            sc[k] += self.rng.uniform(0.0, 0.15)
        return max(sc, key=sc.get)

    LEASH_LINES = {
        ("comply", True): ["What- what are you doing?", "Okay... okay. Don't hurt me.", "Wh- why?"],
        ("plead", True): ["No - please, take it off!", "Please, I haven't done anything!", "Please don't do this..."],
        ("resist", True): ["Get this thing off me!", "Are you out of your mind?!", "Take it off. NOW."],
        ("panic", True): ["No! No, no, no! Get it off!", "Help! Somebody help me!", "Get it off me!"],
        ("fight", True): ["You'll regret this!", "Big mistake.", "Get your hands off me!"],
        ("comply", False): ["Where are you taking me?", "Fine. I'm coming.", "Please... where are we going?", "..."],
        ("plead", False): ["Please, let me go...", "I'll do whatever you want, just take it off.", "Please... I want to go home."],
        ("resist", False): ["I'm not going anywhere with you!", "Let go!", "You can't do this to me!", "I won't!"],
        ("panic", False): ["Let me go! LET ME GO!", "Somebody help!", "Get it off, get it off!"],
        ("fight", False): ["I'll make you pay for this!", "Come closer, I dare you.", "Let go of the chain!"],
    }

    def leash_line(self, n, mode, first=False):
        lines = list(self.LEASH_LINES.get((mode, bool(first))) or ["..."])
        if not first and getattr(n, "watched", 0.0) > 0.35 and mode in ("comply", "plead"):
            lines += ["People are staring...", "Everyone can see..."]
        return self.rng.choice(lines)

    def _leash_step(self, dt):
        """The chain in the player's hand: let go of if they get far apart (a long fall, fast travel, dying); and a
        safety net that keeps the person on it within reach of its end whatever they are doing."""
        p = self.s.player
        nid = p.leash
        if not nid:
            return
        n = self.active.get(nid)
        if n is None:
            # not in the world yet (just loaded): bring them in where they are, if that's within the chain's reach
            sm = self.index.get(nid)
            if sm is not None and sm.get("alive") and sm.get("state") not in ("capsule", "dead") and sm.get("pos") \
                    and math.dist(sm["pos"], p.pos) < 14.0 and p.body.alive:
                n = self.activate(nid)
                if n is None:
                    return                                # their chunk is still loading: next tick
        if n is None or not n.d.get("collar") or not n.alive or not p.body.alive or math.dist(n.pos, p.pos) > 14.0:
            p.leash = None
            self.s.app.broadcast({"t": "leash", "id": None})
            if n is not None and n.alive:
                br = self.brains.get(nid)
                if br and isinstance(br.current, A.Leashed):
                    br.finish(self, interrupted=True)
                SIT.mark(n)
            return
        br = self.brains.get(nid)
        if br is not None and not isinstance(br.current, A.Leashed) and not n.body.unconscious:
            br.switch(A.Leashed(holder=p.id), self)
        if br is not None and isinstance(br.current, A.Leashed):
            return                                   # the chain's pull is theirs to feel (and to be dragged round corners by)
        d = math.hypot(p.pos[0] - n.pos[0], p.pos[2] - n.pos[2])
        if d > COLLAR_LEN + 1.6:
            # however they got this far (stuck behind something, an action that moved them): along the chain they come
            k = (d - COLLAR_LEN - 1.2) / d
            n.vel[0] = (p.pos[0] - n.pos[0]) * k / max(dt, 1e-3)
            n.vel[2] = (p.pos[2] - n.pos[2]) * k / max(dt, 1e-3)
            np_, nv, og, hit = nav.move_entity(self.s.world, n.pos, n.vel, dt)
            if hit and og and nav.ledge_ahead(self.s.world, np_, n.vel[0], n.vel[2]):
                nv[1] = nav.HOP_V                     # up a step of up to a block (as the Leashed action does)
            n.pos, n.vel, n.on_ground = np_, [0.0, nv[1], 0.0], og

    # -- the NPC Display Stand: what the field's action and rescuers ask of the world (sim/display.py) ----------
    def display_step(self, n, act, dt):
        DM.step(self, n, act, dt)                  # the held person's mode, dynamics, gaze and lines (ai/display_mind.py)

    def field_rescue_target(self, n):
        return self.s.displays.rescue_target(n)    # (captive id, stand cell, spot beside it) or None

    def field_spot(self, n, cell):
        return self.s.displays.field_spot(n, cell)

    def field_tamper(self, n, cell):
        return self.s.displays.tamper(n, cell)

    def field_free(self, n, cell):
        return self.s.displays.free(n, cell)

    # -- captivity: what the escape actions ask of the world -------------------------------------------------
    def situation(self, n):
        return SIT.state(n)

    def captive_try(self, n, what, k=1.0):
        """An attempt to get out came to nothing (a locked door, a wall too hard to break, a search that found no way
        out, a call nobody answered): hope ebbs a little."""
        cap = SIT.record(n)
        cap["tries"] = round(cap.get("tries", 0) + k, 2)
        hot = n.tags.get("aggressive", 0) + n.tags.get("proud", 0) + n.tags.get("rebellious", 0) > 0.6
        n.mind.feel("anger" if hot else "fear", 0.12, cap.get("by"), "it won't give" if what == "wall" else "the door won't open",
                    None, self.now())

    def escape_spots(self, n):
        """Where to look for a way out of the space they're shut in, in the order they'd try them: its locked doors,
        its windows, then its far corners."""
        reg = SIT.state(n).get("encl")
        if reg is None:
            return []
        out = []
        for door, inside in reg.locked[:3]:
            out.append((inside, "door", door))
        for br in [b_ for b_ in reg.breaches if b_["kind"] == "window"][:2]:
            out.append((br["from"], "window", br["pos"]))
        cells = list(reg.cells)
        self.rng.shuffle(cells)
        picks = []
        for c in sorted(cells[:240], key=lambda c: -math.dist(c, n.pos))[:40]:
            if all(math.dist(c, q) > 3.0 for q in picks) and math.dist(c, n.pos) > 1.5:
                picks.append(c)
            if len(picks) >= 3:
                break
        out.extend((c, "wall", None) for c in picks)
        return out

    def escape_goal(self, n):
        """Where to make for once out (or while held out in the open): home, if it isn't far and their captor isn't
        there - else well away from whoever brought them here."""
        st = SIT.state(n)
        by = (n.d.get("captive") or {}).get("by")
        bp = self.known_pos(n, by, 60.0) if by else None
        h = n.d.get("home") or {}
        home = h.get("stand") or h.get("bed")
        if home and math.dist(home, n.pos) < 260 and not (bp and math.dist(bp, home) < 8):
            return [int(math.floor(home[0])), int(math.floor(home[1])), int(math.floor(home[2]))]
        src = bp or (st["encl"].centre() if st.get("encl") is not None else None) or n.pos
        dx, dz = n.pos[0] - src[0], n.pos[2] - src[2]
        if math.hypot(dx, dz) < 0.5:
            a = self.rng.uniform(0, math.tau)
            dx, dz = math.cos(a), math.sin(a)
        w = self.s.world
        for _ in range(8):
            ang = math.atan2(dz, dx) + self.rng.uniform(-0.7, 0.7)
            r = self.rng.uniform(26, 42)
            gx, gz = int(n.pos[0] + math.cos(ang) * r), int(n.pos[2] + math.sin(ang) * r)
            sy = w.surface_y(gx, gz)
            if sy is None:
                continue
            c = nav.nearest_standable(w, gx, int(sy) + 1, gz, 3) or nav.nearest_standable(w, gx, int(n.pos[1]), gz, 3)
            if c:
                return list(c)
        return None

    def corner_away(self, n, frm):
        """A spot in their space as far as they can get from frm: a corner to back into."""
        reg = SIT.state(n).get("encl")
        if reg is not None:
            cells = list(reg.cells)[:500]
        else:
            c0 = A.feet_cell(n)
            cells = []
            for dx in range(-6, 7):
                for dz in range(-6, 7):
                    for dy in (0, 1, -1):
                        c = (c0[0] + dx, c0[1] + dy, c0[2] + dz)
                        if nav.node_ok(self.s.world, *c):
                            cells.append(c)
                            break
        if not cells:
            return None
        return max(cells, key=lambda c: math.dist((c[0] + 0.5, c[1], c[2] + 0.5), frm) - 0.12 * math.dist(c, n.pos))

    def pound(self, n, x, y, z, hard=1.0):
        """A fist or a boot against a door or a wall: a bang everyone near can hear."""
        self.hear_noise((x + 0.5, y + 0.5, z + 0.5), 0.55 * hard, "bang", n.id)
        bid = self.s.world.get(x, y, z)
        mat = B.BLOCKS[bid].get("mat") if bid else "wood"
        self.s.app.broadcast({"t": "fx", "kind": "block_hit", "pos": [x + 0.5, y + 0.5, z + 0.5], "mat": mat})

    def block_damage(self, cell, add):
        """Damage done to a block so far - by everyone working at it together (a door kicked by two goes twice as fast)."""
        d = self.__dict__.setdefault("_bdmg", {})
        now = self.now()
        e = d.get(cell)
        if e is None or now - e[1] > 90.0:
            e = [0.0, now]
        e[0] += add
        e[1] = now
        d[cell] = e
        if len(d) > 200:
            for k in sorted(d, key=lambda k: d[k][1])[:100]:
                d.pop(k, None)
        return e[0]

    def npc_break(self, n, x, y, z):
        """They broke through a block (a door goes as a whole).  Glass smashed by hand cuts."""
        w = self.s.world
        bid = w.get(x, y, z)
        if not bid:
            return True
        mat = B.BLOCKS[bid].get("mat")
        self.s.break_block(x, y, z, cause=("npc", n.id), tool=None, actor_pos=n.pos)
        self.__dict__.setdefault("_bdmg", {}).pop((x, y, z), None)
        self.s.app.broadcast({"t": "fx", "kind": "block_break", "pos": [x + 0.5, y + 0.5, z + 0.5], "mat": mat})
        self.hear_noise((x + 0.5, y + 0.5, z + 0.5), 0.85, "bang", n.id)
        if mat == "glass" and not ({"pickaxe", "axe", "hammer"} & SIT.tools_of(n)):
            n.body.hit(self.rng.choice(["l_hand", "r_hand", "l_forearm", "r_forearm"]), self.rng.uniform(3.0, 7.0), "cut", None, self.rng)
        return True

    def break_time(self, n, bid):
        return SIT.break_time(n, bid)

    def escape_leader(self, n):
        """A fellow captive taking the lead: (id, breach) if they're breaking through somewhere (lend a hand), or
        (id, None) if they're making their escape (keep with them).  Shut in, someone outside who can be heard breaking
        in to get them out counts too - they push from their side of the same door or wall.  None if nobody is."""
        st = SIT.state(n)
        reg = st.get("encl")
        ids = None if reg is not None else {f[0] for f in st.get("fellows") or ()}
        best = None
        outside = None
        for o in self.active.values():
            if o is n or not o.alive:
                continue
            br = self.brains.get(o.id)
            cur = br.current if br else None
            if reg is not None:
                if A.feet_cell(o) not in reg.cells:
                    # breaking in from outside to get someone in here out - and heard at it (the shout, the blows)
                    if outside is None and isinstance(cur, A.BreakOut) and cur.rescue and cur.phase == "break" \
                            and any(h[3] == o.id for h in (getattr(n, "heard", None) or ())):
                        b_ = cur.kw.get("breach") or {}
                        if b_.get("from") is not None and tuple(b_["from"]) in reg.cells:
                            outside = (o.id, b_)
                    continue
            elif o.id not in ids:
                continue
            if isinstance(cur, A.BreakOut) and cur.phase == "break" and not cur.rescue:
                return (o.id, cur.kw.get("breach"))
            if isinstance(cur, A.Escape) and best is None:
                best = (o.id, None)
        return outside or best

    def rescue_target(self, n):
        """Someone shut in whom this person has heard calling for help, or can see, with a way through to them from
        the outside: (captive id, breach, where to stand).  None if there's nothing they could do."""
        if n.age < 16 or not n.alive or SIT.state(n).get("encl") is not None:
            return None
        now = self.now()
        heard = n.d.get("help_heard") or {}
        cands = set()
        for cid, h in list(heard.items()):
            if now - h[3] > 120.0:
                heard.pop(cid, None)
            else:
                cands.add(cid)
        for pc in n.percepts:
            if pc.get("kind") == "person" and pc.get("dist", 99) < 20 and pc.get("id") in self.active:
                cands.add(pc["id"])
        best = None
        for cid in cands:
            c = self.active.get(cid)
            if c is None or not c.alive or c is n:
                continue
            cst = getattr(c, "situ", None)
            reg = cst.get("encl") if cst else None
            if reg is None or cst.get("b", 0) < 0.35:
                continue
            for br in reg.breaches[:12]:
                ts = [SIT.break_time(n, b_) for b_ in (br["ids"][:1] if br["kind"] == "door" else br["ids"])]
                if any(t is None for t in ts):
                    continue
                stand = br["beyond"]
                d = math.dist(stand, n.pos)
                if d > 48:
                    continue
                score = d * 0.5 + sum(ts)
                if best is None or score < best[0]:
                    best = (score, (cid, br, stand))
        return best[1] if best else None

    def _situ_block(self, x, y, z, bid, meta, cause):
        """A block changed somewhere: an enclosure near it may be one no longer (or a new one may have closed).
        Doors opening and closing change nothing here (a lock does: see on_lock)."""
        if bid and B.SHAPE[bid] == "door":
            return
        if cause is None or not isinstance(cause, (tuple, list)) or cause[0] not in ("player", "npc", "construction"):
            return
        self.situ.on_block(x, y, z)
        for n in self.active.values():
            if n.alive and abs(n.pos[0] - x) < 12 and abs(n.pos[2] - z) < 12 and abs(n.pos[1] - y) < 8:
                SIT.mark(n)

    def path_cost(self, n):
        reg = self.s.townreg
        home = (n.d.get("home") or {}).get("key")
        job = (n.d.get("job") or {}).get("key")
        cache = {}
        w = self.s.world
        # the builders' scaffolding is for those at work on the site: anyone else only climbs down it (from the roof of
        # the building, from the scaffolding itself) - never up from where they are
        scaf = reg.scaffold_columns()
        climbs = bool(n.d.get("bld"))
        here_y = int(math.floor(n.pos[1] + 0.05))
        # a builder never steps where their building will close over them (down into a roof going up: no way out)
        br = self.brains.get(n.id)
        act = br.current if br is not None else None
        shut = reg.closed_over(act.tid, act.proj) if climbs and act is not None and act.name == "build" and getattr(act, "proj", None) \
            and getattr(act, "tid", None) is not None and act.proj.get("kind") != "addition" else None
        if shut is not None and shut(int(math.floor(n.pos[0])), here_y, int(math.floor(n.pos[2]))):
            shut = None                            # in there already (pushed, set down): any way out is a good way
        disp_cols = getattr(getattr(self.s, "displays", None), "_cols", None) or {}     # occupied Display Stand fields

        def keys(x, y, z):
            return self.has_key(n, x, y, z)

        def cost(x, y, z):
            if disp_cols:
                dc = disp_cols.get((x, z))
                if dc is not None and dc[0] <= y <= dc[1]:
                    return None                    # nobody walks through someone held in a field (sim/display.py)
            if shut is not None and shut(x, y, z):
                return None
            if not climbs and y > here_y and (x, z) in scaf:
                v = w.get(x, y - 1, z)
                if v and B.SHAPE[v] == "scaffold":
                    return None
            key = (x >> 1, z >> 1)
            c = cache.get(key)
            if c is None:
                e = reg.building_at(x, z)
                if e is None or e["key"] in (home, job):
                    c = 0.0
                else:
                    priv = reg.privacy_at(x, y, z)
                    # other people's rooms are avoided, not walled off (big penalties make the search explode)
                    c = {"private": 6.0, "home": 2.5, "staff": 1.5}.get(priv, 0.0)
                cache[key] = c
            return c
        cost.keys = keys                       # locked doors: only their own home's and workplace's
        return cost

    def door_occupied(self, x, y, z, who=None):
        """Is anyone (other than who) standing in or right by this doorway?"""
        cx, cz = x + 0.5, z + 0.5
        p = self.s.player
        if p is not who and abs(p.pos[1] - y) < 2.0 and math.hypot(p.pos[0] - cx, p.pos[2] - cz) < 1.1:
            return True
        for o in self.active.values():
            if o is not who and o.alive and abs(o.pos[1] - y) < 2.0 and math.hypot(o.pos[0] - cx, o.pos[2] - cz) < 1.1:
                return True
        return False

    def on_door(self, x, y, z, opened):
        self.hear_noise((x + 0.5, y, z + 0.5), 0.6, "door", None)

    def stand_near(self, p):
        c = nav.nearest_standable(self.s.world, p[0], p[1], p[2], 2)
        return list(c) if c else None

    # -- leisure ---------------------------------------------------------------
    def leisure_options(self, n):
        out = []
        interests = n.d.get("interests", {})
        tav = self.find_seat(n, "tavern")
        if tav and n.age >= 16:
            mul = 0.8 + interests.get("drinking", 0) * 0.6 + n.tags.get("outgoing", 0) * 0.3
            out.append((mul, (A.SitAt, "A drink at the tavern", {"anchor": tav[1], "building": tav[0], "what": "drink"})))
        seat = self.find_seat(n, "any")
        if seat:
            out.append((0.4, (A.SitAt, "Somewhere to sit", {"anchor": seat[1], "building": seat[0], "what": "rest"})))
        out.append((0.5 + interests.get("nature", 0) * 0.4, (A.Wander, "A walk will do me good", {})))
        # dancing: at a festival in the town square, or to the music in the tavern of an evening
        lively = n.tags.get("outgoing", 0) * 0.6 + interests.get("music", 0) * 0.4 + n.tags.get("musical", 0) * 0.3 - n.tags.get("shy", 0) * 0.4
        fest = self.festival_spot(n)
        if fest is not None and n.age >= 4:
            out.append((1.0 + lively, (A.Dance, "The festival! Music in the square", {"spot": fest})))
        if tav and n.age >= 16 and lively > 0.15:
            out.append((0.25 + lively * 0.6, (A.Dance, "I feel like dancing", {"spot": tav[1]["p"]})))
        return out

    def festival_spot(self, n):
        """Where the town is celebrating, if there is a festival on in this person's town: the square's
        gathering point, or the town centre."""
        if not any(ev.get("kind") == "festival" and ev.get("town") == n.town for ev in self.s.director.active):
            return None
        for e in self.s.townreg.buildings.get(n.town, []):
            for a in e.get("anchors", []):
                if a.get("k") == "gather":
                    return tuple(a["p"])
        t = self.s.townreg.town(n.town)
        if t:
            y = self.s.world.surface_y(int(t["x"]), int(t["z"]))
            return (t["x"], (y if y not in (None, 255) else 64) + 1, t["z"])
        return None

    def find_seat(self, n, kind):
        best = None
        # the seats taken, gathered once (not a pass over everyone for every seat in town)
        taken = {o.sitting for o in self.active.values() if isinstance(o.sitting, tuple)}
        for e in self.s.townreg.buildings.get(n.town, []):
            if kind == "tavern" and e.get("store") != "tavern":
                continue
            if kind == "worship" and e.get("store") != "temple" and e.get("kind") not in ("cathedral",):
                continue
            for a in e["anchors"]:
                if a["k"] != "seat":
                    continue
                if kind == "worship" and not a.get("worship"):
                    continue
                if tuple(a["p"]) in taken:
                    continue
                d = math.dist(a["p"], n.pos)
                if d > 80:
                    continue
                if best is None or d < best[0]:
                    best = (d, e["key"], a)
        return (best[1], best[2]) if best else None

    def pick_social_target(self, n):
        if self.shame_pressure(n) > 0.2 or n.mind.emotions.get("fear", 0.0) > 0.5:
            return None                          # too ashamed or scared to start a conversation with anyone
        if n.modesty_exposure() > 0.25 and n.values.get("modesty", 0.5) > 0.25:
            return None                          # not dressed for company, even when nobody happens to be looking
        best = None
        for pc in n.percepts:
            if pc["kind"] != "person" or pc["dist"] > 20:
                continue
            oid = pc["id"]
            o = self.active.get(oid)
            if oid == self.s.player.id:
                r = n.mind.rel.get(oid)
                if not r or r["like"] < 0.2:
                    continue
                score = r["like"] + 0.2
            else:
                if o is None or not o.alive or o.sleeping or (self.brains.get(oid) and self.brains[oid].current and
                                                                  self.brains[oid].current.group in ("work", "safety", "combat", "sleep")):
                    continue
                if self.wont_stop_for_player(o):
                    continue                      # they're in no state to chat
                r = n.mind.rel.get(oid)
                score = 0.2 + (r["like"] * 0.6 + r["familiarity"] * 0.3 + r["romance"] * 0.5 if r else n.tags.get("outgoing", 0) * 0.3)
                if r and r["like"] < -0.2:
                    continue
            score -= pc["dist"] * 0.02
            if best is None or score > best[0]:
                best = (score, oid)
        return best[1] if best else None

    def interesting_item(self, n):
        for pc in n.percepts:
            if pc["kind"] != "item":
                continue
            inst = pc["item"]
            d = I.get(inst["k"])
            if not d:
                continue
            k = inst["k"]
            if k in ("stick", "rock", "pebble", "feather", "flower_item") or d["cat"] in ("valuable", "gem", "food", "weapon", "tool") or k.startswith("cloth:"):
                if math.dist(pc["pos"], n.pos) < 12:
                    return pc["id"], inst, pc.get("owner")
        return None

    def npc_pickup(self, n, eid):
        e = self.s.entities.items.get(eid)
        if not e:
            return False
        left = n.inv.add(e.item)
        if left is not None:
            return False
        self.s.entities.remove(eid)
        n.held = e.item["k"]
        k = e.item["k"]
        if k in ("stick", "rock", "pebble", "feather") and (n.age < 14 or n.tags.get("curious", 0) > 0.5) and self.rng.random() < 0.35:
            # it becomes a favourite: a special rock, the best stick
            for s in n.inv.slots:
                if s and s["k"] == k and not s.get("fav"):
                    s["fav"] = True
                    s["name"] = {"stick": "Favourite stick", "rock": "Special rock", "pebble": "Lucky pebble", "feather": "Pretty feather"}[k]
                    n.mind.favorites["keepsake"] = s["name"]
                    n.mind.feel("joy", 0.25, None, "found a %s" % s["name"].lower(), None, self.now())
                    self.say(n, self.rng.choice(["This is the best %s ever." % k, "I'm keeping this one.", "Look what I found!"]))
                    break
        if e.owner and e.owner != n.id:
            self.witness(n.pos, "theft", n.id, e.owner)
            n.mind.feel("guilt", 0.2 * n.values.get("honesty", 0.5), e.owner, "I took something that wasn't mine", None, self.now())
        self.s.app.broadcast({"t": "pickup", "id": eid, "by": n.id, "k": k, "n": e.item["n"]})
        return True

    def drop_item(self, inst, pos):
        self.s.entities.drop(inst, pos)

    # -- world work --------------------------------------------------------------
    def field_cells(self, field):
        p = field["p"]
        x1, z1 = field.get("x1"), field.get("z1")
        cells = []
        w = self.s.world
        for dx in range(-1, 14):
            for dz in range(-1, 14):
                x, z = p[0] + dx, p[2] + dz
                for y in (p[1], p[1] - 1, p[1] + 1):
                    bid = w.get(x, y, z)
                    if bid and B.SHAPE[bid] == "crop" or (bid == 0 and w.get(x, y - 1, z) == b("farmland")):
                        cells.append((x, y, z))
                        break
        self.rng.shuffle(cells)
        return cells[:10]

    def tend_crop(self, n, x, y, z):
        w = self.s.world
        bid = w.get(x, y, z)
        if bid and B.SHAPE[bid] == "crop":
            stage = w.get_meta(x, y, z) & 7
            if stage >= 7:
                drops = self.s.break_block(x, y, z, cause=("npc", n.id), tool={"kind": "hoe", "tier": 2}, actor_pos=n.pos, drop=True)
                # replant immediately with the seed we just harvested
                w.set(x, y, z, bid, 0, ("npc", n.id))
                for it in self.s.entities.near((x + 0.5, y + 0.5, z + 0.5), 1.5):
                    if it.item["k"].startswith("seed_") and it.item["n"] > 0:
                        it.item["n"] -= 1
                        if it.item["n"] <= 0:
                            self.s.entities.remove(it.id)
                        break
                for it in self.s.entities.near((x + 0.5, y + 0.5, z + 0.5), 1.8):
                    if n.inv.add(it.item) is None:
                        self.s.entities.remove(it.id)
                self.swarm.deposit(n.town, (x, y, z), "harvest", 0.3)
            elif self.rng.random() < 0.35:
                w.set(x, y, z, bid, min(7, stage + 1), ("npc", n.id))
        elif bid == 0 and w.get(x, y - 1, z) == b("farmland"):
            w.set(x, y, z, b("crop_wheat"), 0, ("npc", n.id))

    def find_resource(self, n, kind, near=None, radius=18):
        w = self.s.world
        c = near or (int(n.pos[0]), int(n.pos[1]), int(n.pos[2]))
        wanted = set(B.LOG.values()) - {B.LOG["dead"]} if kind == "wood" else {b(x) for x in ("coal_ore", "iron_ore", "copper_ore", "tin_ore",
                                                                                           "gold_ore", "silver_ore", "gem_ore")}
        best = None
        for _ in range(140 if not near else 40):
            x = c[0] + self.rng.randint(-radius, radius)
            z = c[2] + self.rng.randint(-radius, radius)
            for y in range(c[1] - (12 if kind == "ore" else 2), c[1] + (6 if kind == "ore" else 10)):
                v = w.get(x, y, z)
                if v in wanted:
                    e = self.s.townreg.building_at(x, z)
                    if e is not None and kind == "wood":
                        break  # never fell someone's timber-frame house
                    d = math.dist((x, y, z), c)
                    if best is None or d < best[0]:
                        best = (d, (x, y, z))
                    break
        return best[1] if best else None

    def npc_break(self, n, x, y, z):
        tool = {"kind": "axe" if n.held and "axe" in n.held else "pickaxe", "tier": 3}
        drops = self.s.break_block(x, y, z, cause=("npc", n.id), tool=tool, actor_pos=n.pos, drop=False)
        self.hear_noise((x + 0.5, y + 0.5, z + 0.5), 0.6, "break", n.id)
        return drops

    def build_step(self, n, tid, proj, k):
        placed = self.s.townreg.advance_project(tid, proj, k, place=True)
        self.swarm.deposit(tid, n.pos, "build", 0.4)
        if placed:
            self.hear_noise(n.pos, 0.5, "break", n.id)
        return placed

    # -- building v2 (ai/buildmind.py, actions.Build): the questions a builder asks about the site ---------------
    def build_claim(self, n, tid, proj):
        c = self.s.townreg.claim_slice(tid, proj, n.id)
        if c:
            d = n.d.setdefault("bld", {})
            d["slice"] = [c["a"], c["b"]]
            crew = [nid for nid in (proj.get("claims") or {}) if nid != n.id]
            d["crew"] = crew[:6]
        return c

    def build_open_indices(self, tid, proj, a, b):
        return self.s.townreg.open_indices(proj, a, b)

    def build_cell(self, tid, proj, i):
        return self.s.townreg.world_cell(tid, proj, i)

    def build_block_of(self, tid, proj, i):
        """The block that goes at index i (after the crew's substitutes, followed to the end), or 0."""
        from ..build.blueprint import substituted
        order, _ = self.s.townreg.project_order(proj)
        if i >= len(order):
            return 0
        return substituted(order[i][3], proj.get("subst"))

    def build_needs_material(self, proj, i):
        return self.s.townreg.needs_material(proj, i)

    def build_depot(self, tid, proj):
        return self.s.townreg.depot(tid, proj)

    def build_in_reach(self, n, cell, far=0, inside_ok=False, tid=None, proj=None):
        """Can they lay block `cell` from where they are?  Arm's reach from the eyes, with a clear line to the block
        (never through a wall - only through the old ground their own design replaces); far=1: a long pole (further,
        over obstacles); far=2: any way at all (a rope and pulley, a long ladder), from the site - not from afar.
        Nobody lays a block into the space they stand in, except scaffolding (inside_ok)."""
        from ..ai import buildmind as BM
        if cell is None:
            return False
        # their body (0.6 wide, 1.8 tall) must not reach into the block's space: nobody walls themselves in
        inside = abs(n.pos[0] - (cell[0] + 0.5)) < 0.8 and abs(n.pos[2] - (cell[2] + 0.5)) < 0.8 and n.pos[1] - 0.1 < cell[1] + 1 \
            and n.pos[1] + 1.8 > cell[1]
        if inside and not inside_ok:
            return False
        if far >= 2:
            return math.dist((n.pos[0], n.pos[1] + BM.EYE, n.pos[2]), (cell[0] + 0.5, cell[1] + 0.5, cell[2] + 0.5)) <= BM.REACH_ANY
        if far == 1:
            return BM.can_reach(self.s.world, n.pos, cell, None, reach=BM.REACH_POLE, los=False)
        dig = self.s.townreg.dig_through(tid, proj) if proj is not None else None
        return BM.can_reach(self.s.world, n.pos, cell, lambda b_: bool(B.SOLID[b_]), passable=dig)

    @staticmethod
    def _work_node(world, x, y, z):
        """A cell to work from: somewhere to stand, or a section of scaffolding to cling to."""
        ok = nav.node_ok(world, x, y, z)
        if ok:
            return ok
        v = world.get(x, y, z)
        if v and B.SHAPE[v] == "scaffold":
            above = world.get(x, y + 1, z)
            if above is not None and not (above and B.SOLID[above]):
                return (float(y), nav.STAND_H)
        return None

    def build_spot(self, n, tid, proj, cell, far=0, avoid=(), also=(), no_perch=False):
        """Where to stand to reach `cell`: standable (or on scaffolding already up), within reach with a clear line
        to it, never where the building's own blocks will go (feet or head) nor up on the building where the rest of
        it will close over them, and the nearest such spot to the builder, weighing the walk against how comfortably
        the block is reached."""
        from ..ai import buildmind as BM
        cells, _ = self.s.townreg.project_cells(tid, proj)
        taken = {(int(math.floor(o.pos[0])), int(math.floor(o.pos[1] + 0.05)), int(math.floor(o.pos[2])))
                 for o in self.active.values() if o is not n}
        p = self.s.player.pos
        taken.add((int(math.floor(p[0])), int(math.floor(p[1] + 0.05)), int(math.floor(p[2]))))
        taken.update(avoid)                                  # spots this builder found no way to
        solid = (lambda b_: bool(B.SOLID[b_])) if far == 0 else None
        also = [oc for oc in also if oc]
        floors = self.s.townreg.project_floors(tid, proj)
        shut = self.s.townreg.closed_over(tid, proj)

        def node(world, x, y, z):
            # up on the building, never where the rest of it will close over them (inside a roof going up): from the
            # attic of a finished roof there is no way down
            if shut(x, y, z):
                return None
            return self._work_node(world, x, y, z)

        def key(c):
            # the walk, how comfortably the block is reached, how many of the next blocks are reached from there too - and
            # whether it is a floor to stand on (the ground, a slab, the stairs) or the top of a wall or roof going up,
            # which nobody can get to without scaffolding
            below = (c[0], c[1] - 1, c[2])
            perch = (60.0 if no_perch else 6.0) if (below in cells and below not in floors) else 0.0
            return math.dist(c, n.pos) * 0.6 + BM.eye_dist(c, cell) + perch - 1.2 * sum(1 for oc in also if BM.eye_dist(c, oc) <= BM.REACH - 0.3)
        spots = BM.work_spots(self.s.world, cell, node, avoid=cells | taken, radius=4 if far == 0 else 6, solid=solid,
                              key=key, want=1, reach=BM.REACH if far == 0 else BM.REACH_POLE, passable=self.s.townreg.dig_through(tid, proj))
        return spots[0] if spots else None

    def build_is_perch(self, tid, proj, spot):
        """Is this spot up on the building itself - the top of a wall or roof going up, not a floor, the ground or
        scaffolding - which nobody can get to without scaffolding?"""
        if spot is None:
            return False
        cells, _ = self.s.townreg.project_cells(tid, proj)
        below = (spot[0], spot[1] - 1, spot[2])
        at = self.s.world.get(*spot)
        if at and B.SHAPE[at] == "scaffold":
            return False
        return below in cells and below not in self.s.townreg.project_floors(tid, proj)

    def build_standable(self, cell):
        return nav.node_ok(self.s.world, int(cell[0]), int(cell[1]), int(cell[2])) is not None

    def build_spot_near(self, n, cell):
        return nav.nearest_standable(self.s.world, int(cell[0]), int(cell[1]), int(cell[2]), 3)

    def build_in_the_way(self, n, tid, proj):
        """Is this builder standing where a block of the building is still to go (their feet or head) - or up inside it
        where the rest of it will close over them (pushed there, set down there): either way they step aside?"""
        cells, _ = self.s.townreg.project_cells(tid, proj)
        x, y, z = int(math.floor(n.pos[0])), int(math.floor(n.pos[1] + 0.05)), int(math.floor(n.pos[2]))
        w = self.s.world
        for c in ((x, y, z), (x, y + 1, z)):
            if c in cells:
                cur = w.get(*c)
                if not (cur and B.SOLID[cur]):
                    return True
        return proj.get("kind") != "addition" and self.s.townreg.closed_over(tid, proj)(x, y, z)

    @staticmethod
    def _box_in(pos, c):
        """Does a standing body with its feet at pos reach into block c (the box place_index keeps blocks out of)?"""
        return abs(pos[0] - (c[0] + 0.5)) < 0.8 and abs(pos[2] - (c[2] + 0.5)) < 0.8 and pos[1] - 0.1 < c[1] + 1 and pos[1] + 1.8 > c[1]

    def build_step_aside(self, n, tid, proj, blocked=None):
        """The nearest place to stand that no block of the building will take (same level first), and not one the
        building will close over - where, standing in its middle, their body is clear of the blocks still to go that it
        is in the way of now (`blocked`: the one they were asked to make room for).  Never the cell they stand in while
        their body is in the way from there: stepping aside to where they are is not stepping aside."""
        cells, _ = self.s.townreg.project_cells(tid, proj)
        shut = self.s.townreg.closed_over(tid, proj)
        x, y, z = int(math.floor(n.pos[0])), int(math.floor(n.pos[1] + 0.05)), int(math.floor(n.pos[2]))
        w = self.s.world
        taken = {(int(math.floor(o.pos[0])), int(math.floor(o.pos[1] + 0.05)), int(math.floor(o.pos[2])))
                 for o in self.active.values() if o is not n}
        # the blocks still to go that their body reaches into from where they stand (feet, head, a wall cell beside them
        # they stand across), and the one they were asked to make room for
        block = set()
        for cx in range(x - 1, x + 2):
            for cz in range(z - 1, z + 2):
                for cy in (y - 1, y, y + 1):
                    c = (cx, cy, cz)
                    if c in cells and self._box_in(n.pos, c):
                        cur = w.get(*c)
                        if not (cur and B.SOLID[cur]):
                            block.add(c)
        if blocked and self._box_in(n.pos, blocked):
            block.add(tuple(blocked))
        best = None
        for dy in (0, 1, -1, 2, -2, 3, -3, 4, -4):
            for dx in range(-3, 4):
                for dz in range(-3, 4):
                    c = (x + dx, y + dy, z + dz)
                    if c in cells or (c[0], c[1] + 1, c[2]) in cells or c in taken:
                        continue
                    if block and (c == (x, y, z) or any(b[0] == c[0] and b[2] == c[2] and c[1] - 1 <= b[1] <= c[1] + 1 for b in block)):
                        continue                     # (from the middle of c their body would still be in the way)
                    if shut(*c):
                        continue
                    ok = nav.node_ok(w, *c)
                    if ok and ok[1] >= nav.STAND_H:
                        d = dx * dx + dz * dz + dy * dy * 3
                        if best is None or d < best[0]:
                            best = (d, c)
        return best[1] if best else None

    def build_scaffold_plan(self, n, tid, proj, cell, avoid_cols=()):
        """Scaffolding that would let them reach `cell`: a column outside the building, bottom up (or None)."""
        from ..ai import buildmind as BM
        _, foot = self.s.townreg.project_cells(tid, proj)
        y = proj.get("y") or int(n.pos[1])
        return BM.scaffold_column(self.s.world, cell, foot, y, lambda b_: bool(B.SOLID[b_]), passable=self.s.townreg.dig_through(tid, proj),
                                  avoid_cols=avoid_cols)

    def build_scaffold_block(self, n, tid, proj, cell):
        ok = self.s.townreg.put_scaffold(tid, proj, cell)
        if ok:
            self.hear_noise(n.pos, 0.4, "break", n.id)
            self.s.townreg.renew_claim(proj, n.id)          # (getting on with their stretch)
        return ok

    def build_place(self, n, tid, proj, i):
        r = self.s.townreg.place_index(tid, proj, i, place=True)
        if r is False:
            # someone in the way: a crewmate standing there is asked to step aside - told which block, so they step where
            # their body is clear of it - and the debug view says who (the dead are no one in the way: they are moved)
            c = self.s.townreg.world_cell(tid, proj, i)
            d = n.d.setdefault("bld", {})
            d["blocked_by"] = None
            for o in self.active.values():
                if o is not n and o.alive and c and self._box_in(o.pos, c):
                    d["blocked_by"] = o.name.split(" ")[0]
                    if o.d.get("bld"):
                        o.d["bld"]["nudge"] = list(c)
            pp = self.s.player.pos
            if c and d["blocked_by"] is None and self._box_in(pp, c):
                d["blocked_by"] = "you"
        if r:
            self.swarm.deposit(tid, n.pos, "build", 0.35)
            self.hear_noise(n.pos, 0.5, "break", n.id)
            self.s.townreg.renew_claim(proj, n.id)          # (getting on with their stretch: nobody else is handed it)
            d = n.d.setdefault("bld", {})
            d["last"] = list(r[:3])
            d["state"] = "laying"
        return r

    def build_settle(self, n, tid, proj, i):
        """Tick off block i if it is already as designed (nothing to lay there); True if it was - never charged for, never
        torn out for a substitute (place_index looks before it asks the stock)."""
        reg = self.s.townreg
        if reg.satisfied(tid, proj, i):
            return bool(reg.place_index(tid, proj, i, place=True))
        return False

    def build_release(self, n, tid, proj):
        self.s.townreg.release_slice(proj, n.id)

    def build_renew(self, n, tid, proj):
        """They got on with their stretch (brought materials up, say): their claim stays theirs."""
        self.s.townreg.renew_claim(proj, n.id)

    def build_signal(self, n, tid, kind):
        self.swarm.deposit(tid, n.pos, kind, 1.5)

    def upgrade_station(self, n, a):
        return self.s.townreg.upgrade_station(a, n.id)

    def station_to_upgrade(self, n):
        """A store owner's profession block that the town's stock could now raise a tier (or None): the stock covers the
        upgrade's real cost (what upgrade_station charges), so nobody hammers away at one that can only fail."""
        job = n.d.get("job") or {}
        if not job.get("key") or not job.get("anchor"):
            return None
        e = self.s.townreg.by_key.get(job["key"])
        if not e or e.get("owner") != n.id:
            return None
        st = self.s.townreg.state.get(n.town) or {}
        for a in e.get("anchors", []):
            if a.get("k") == "station" and list(a.get("p", [])) == list(job["anchor"]):
                tier = int(a.get("tier", 1) or 1)
                cost = self.s.townreg.upgrade_cost(a.get("station"), tier)
                if cost is None:
                    return None
                stock = st.get("stock", {})
                if any(stock.get(r, 0.0) < c for r, c in cost.items()) or st.get("treasury", 0) < 150 + 200 * tier:
                    return None
                return a
        return None

    def projects(self, tid):
        return self.s.townreg.state.get(tid, {}).get("projects", [])

    def swarm_project(self, n):
        """A project this person would answer the call of: their trade, or a strong enough building signal nearby
        (the swarm field; ai/swarm.py).  Children, the very old and anyone in a bad way don't answer."""
        projs = self.projects(n.town)
        if not projs or n.age < 16 or n.age > 72 or n.body.health() < 0.5:
            return None
        s, where = self.swarm.sense(n.town, n.pos, "build", 40)
        n.d["build_signal"] = round(s, 3)
        if n.profession in ("builder", "mason", "carpenter", "laborer") or s > 0.2:
            # the project with the fewest hands first, so crews spread over the sites
            proj = min(projs, key=lambda p_: len(p_.get("claims") or {}))
            return (n.town, proj)
        return None

    def willing(self, n, kind):
        return self.swarm.willing(n, kind)

    def broadcast_project(self, tid, proj, lot):
        pos = (lot["x0"], lot["y"], lot["z0"])
        self.swarm.deposit(tid, pos, "build", 3.0)
        for nid in self.by_town.get(tid, []):
            n = self.active.get(nid)
            if n:
                n.mind.think(self.now(), "They're starting work on a new %s." % proj.get("kind", "building"))

    def on_building_complete(self, tid, lot):
        # homeless people of the town move into new homes; new shops get an owner from the town
        if not lot:
            return
        beds = [a for a in lot.get("anchors", []) if a["k"] == "bed" and a.get("slot", 0) < 10]
        homeless = [nid for nid in self.by_town.get(tid, []) if self.index.get(nid, {}).get("alive") and not self.index[nid].get("home")]
        for a, nid in zip(beds, homeless):
            rec = self.active[nid].d if nid in self.active else self.load_record(nid)
            if rec:
                rec["home"] = {"key": lot["key"], "bed": a["p"], "stand": a.get("s")}
                self.index[nid]["home"] = lot["key"]
                if nid not in self.active:
                    self._write(rec)
        if lot.get("store"):
            st = [a for a in lot["anchors"] if a["k"] == "station"]
            for a in st:
                if a.get("owner"):
                    continue
                prof = STATION_PROF.get(a.get("station"))
                cand = [nid for nid in self.by_town.get(tid, []) if self.index.get(nid, {}).get("alive") and not self.index[nid].get("job")
                        and self.index[nid].get("age", 0) >= 18]
                if cand:
                    nid = self.rng.choice(cand)
                    a["owner"] = nid
                    lot["owner"] = lot.get("owner") or nid
                    rec = self.active[nid].d if nid in self.active else self.load_record(nid)
                    if rec:
                        rec["profession"] = prof
                        rec["job"] = {"key": lot["key"], "station": a.get("station"), "anchor": a["p"], "store": lot.get("store")}
                        self.index[nid]["job"] = lot["key"]
                        self.index[nid]["prof"] = prof
                        if nid not in self.active:
                            self._write(rec)

    def staff_station(self, e, a):
        """Someone in town who needs work takes on a new profession block (those of that trade first)."""
        tid = e["key"].split(":")[0]
        prof = STATION_PROF.get(a.get("station"))
        cand = [nid for nid in self.by_town.get(tid, []) if self.index.get(nid, {}).get("alive") and not self.index[nid].get("job")
                and self.index[nid].get("age", 0) >= 18]
        if not cand:
            return None
        same = [nid for nid in cand if self.index[nid].get("prof") == prof]
        nid = self.rng.choice(same or cand)
        a["owner"] = nid
        e["owner"] = e.get("owner") or nid
        rec = self.active[nid].d if nid in self.active else self.load_record(nid)
        if rec:
            rec["profession"] = prof
            rec["job"] = {"key": e["key"], "station": a.get("station"), "anchor": a["p"], "store": e.get("store")}
            self.index[nid]["job"] = e["key"]
            self.index[nid]["prof"] = prof
            if nid in self.active:
                self.active[nid].mind.feel("hope", 0.4, None, "I've found work as a %s" % (prof or "worker").replace("_", " "), None, self.now())
            else:
                self._write(rec)
        return nid

    def lose_station(self, nid, key, a):
        """A profession block was taken away: whoever worked it is out of a job."""
        rec = self.active[nid].d if nid in self.active else self.load_record(nid)
        if not rec or not rec.get("job") or rec["job"].get("key") != key or rec["job"].get("station") != a.get("station"):
            return
        rec["job"] = None
        if nid in self.index:
            self.index[nid]["job"] = None
        if nid in self.active:
            self.active[nid].mind.feel("anxiety", 0.5, None, "my %s is gone - I've lost my work" % a.get("station", "station").replace("_", " "), None, self.now())
        else:
            self._write(rec)

    def on_station_upgrade(self, n, anchor, tier):
        n.mind.feel("pride", 0.4, None, "upgraded my %s" % anchor.get("station", "station").replace("_", " "), None, self.now())
        n.mind.remember(self.now(), "achievement", "I upgraded my workshop to tier %d" % tier, None, None, 0.7, 0.8)
        self.s.notify("town", "%s upgraded their %s (tier %d)." % (n.name, anchor.get("station", "").replace("_", " "), tier))
        tile = self.s.world.get_tile(*anchor["p"])
        if tile:
            tile["tier"] = tier
            self.s.world.set_tile(*anchor["p"], tile)

    def compose_text(self, n, out):
        """Books, notes, signs written by NPCs: LLM when available, otherwise a generated title and blurb."""
        from ..world import names as NM
        topic = self.rng.choice(list(n.d.get("interests", {"history": 1}).keys()) or ["history"])
        try:
            title = NM.book_title(self.rng, topic if topic in NM.BOOK_TOPICS else "history", n.d.get("culture", "hearth"))
        except Exception:
            title = "Notes on %s" % topic.title()
        body = "%s\nby %s\n\n%s" % (title, n.name, self.rng.choice([
            "Being an honest account of %s as the author has known it." % topic,
            "Written in %s in the year %d." % (self.town_name(n), self.s.clock.year),
            "For my children, so they remember."]))
        if self.llm_ok():
            book = {"text": body}

            def cb(res, book=book):
                if res and res.get("text"):
                    book["text"] = title + "\nby " + n.name + "\n\n" + res["text"][:1800]
            self.s.app.llm.request([{"role": "system", "content": SOC.persona_prompt(n, self, "no one")},
                                    {"role": "user", "content": "Write the first page of your %s titled '%s' (about %s). Plain prose, 120 words."
                                     % ("book" if out == "book" else "note", title, topic)}], cb, max_tokens=260)
            return body
        return body

    def word_sign(self, owner_id, pos, name, label, town):
        """The owner of a new building writes the line under its name on the sign over the door (language model;
        nothing happens without one, or when the owner is not about)."""
        n = self.active.get(owner_id)
        if n is None or not self.llm_ok():
            return False
        self.stats["llm"] = self.stats.get("llm", 0) + 1

        def cb(res, pos=list(pos), name=name):
            line = (res or {}).get("text") or ""
            self.s.inbox.put((None, {"t": "_sign_text", "pos": pos, "name": name, "line": line}))
        self.s.app.llm.request([{"role": "system", "content": SOC.persona_prompt(n, self, "no one")},
                                {"role": "user", "content": "You have just opened your new %s, %s, in %s. Write the one short line "
                                 "that goes on the sign over the door, under its name - an invitation or a promise in your own "
                                 "words, at most eight words. Reply with that line only." % (label.lower(), name, (town or {}).get("name", "town"))}],
                               cb, max_tokens=40)
        return True

    @staticmethod
    def sign_line(text):
        """A model's reply made fit for a sign: the first real line, no quotes or labels, at most 60 characters."""
        for ln in str(text or "").replace("\r", "").split("\n"):
            ln = ln.strip().strip('"\'*`').strip()
            if ln.lower().startswith(("sign:", "line:")):
                ln = ln.split(":", 1)[1].strip().strip('"\'')
            if ln:
                return ln[:60]
        return ""

    # -- speech, conversation ---------------------------------------------------------
    def say(self, n, text):
        n.speech = text
        n.speech_t = self.now()
        if text:
            self.hear_noise(n.pos, 0.8, "voice", n.id)
            self.s.app.broadcast({"t": "say", "id": n.id, "text": text, "name": n.d["first"]})

    def shout(self, n, text, kind="shout"):
        if kind == "scream":
            # nobody screams non-stop: once, then they save their breath for running
            if self.now() - getattr(n, "last_scream", -1e9) < 25.0:
                return
            n.last_scream = self.now()
        self.say(n, text)
        self.hear_noise(n.pos, 1.0, kind, n.id)
        if kind == "scream":
            self.swarm.deposit(n.town, n.pos, "danger", 2.0)

    def begin_conversation(self, a, bid_):
        if bid_ == self.s.player.id:
            self.say(a, self.rng.choice(["Hello there!", "Hi! Got a minute?", "Oh, it's you!"]))
            return True
        bb = self.active.get(bid_)
        if bb is None or not bb.alive or bb.sleeping:
            return False
        if bb.d.get("display") or a.d.get("display"):
            return False                          # held in a Display Stand's field: no small talk (sim/display.py)
        br = self.brains.get(bid_)
        if br and br.current and br.current.group in ("work", "safety", "combat"):
            return False
        if self.wont_stop_for_player(bb):
            return False                          # hiding, scared, freezing...: in no state for small talk
        self.convos[a.id] = {"with": bid_, "turn": 0}
        bb.look = ("ent", a.id)
        return True

    def conversation_turn(self, a, bid_):
        if bid_ == self.s.player.id:
            return False
        bb = self.active.get(bid_)
        if bb is None or not bb.alive:
            return False
        if bb.d.get("display") or a.d.get("display"):
            return False                          # held in a Display Stand's field: the conversation ends (sim/display.py)
        speaker, listener = (a, bb) if self.convos.get(a.id, {}).get("turn", 0) % 2 == 0 else (bb, a)
        now = self.now()
        # topics from memory and intentions (news, a crime to report, something to buy) compete with small talk
        extra = SOCIETY.topic_weights(self, speaker, listener)
        topic = None
        if extra:
            tot = sum(extra.values())
            if self.rng.random() < tot / (tot + 3.0):
                x = self.rng.random() * tot
                for k, w in extra.items():
                    x -= w
                    if x <= 0:
                        topic = k
                        break
        if topic == "share":
            mem, line = SOCIETY.share_line(self, speaker, listener)
            self.say(speaker, line)
            react = SOCIETY.apply_share(self, speaker, listener, mem, now)
            if mem is not None:
                speaker.mind.intents.bump("tell", None, -0.3)
        elif topic == "report":
            it = speaker.mind.intents.top("report")
            self.say(speaker, "Guard, I saw %s %s." % (self.name_of(it.get("target")), (it.get("data") or {}).get("crime", "do something terrible")))
            SOCIETY.deliver_report(self, speaker, listener, it, now)
            react = None
        elif topic == "trade":
            want = SOCIETY.trade_want(speaker)
            self.say(speaker, self.rng.choice(["Could I buy some %s from you?", "Have you any %s to spare? I'll pay.",
                                               "I'm parched - any %s?" if want == "drink" else "I'm starving - any %s?"]) % ("food" if want == "food" else "drink"))
            react = SOCIETY.do_trade(self, speaker, listener, now)
        else:
            topic = SOC.choose_topic(self.rng, speaker, listener, self)
            news = SOCIETY.third_party_news(self, speaker, listener) if topic == "gossip" else None
            if topic == "gossip" and news is not None:
                # gossip is something they actually remember about someone, and it travels on as a memory
                who = news.get("who") or news.get("about")
                core = SOCIETY.core_of(news, speaker.d["first"])
                self.say(speaker, "Did you hear about %s? %s." % (self.name_of(who), core[:1].upper() + core[1:]))
                react = SOCIETY.apply_share(self, speaker, listener, news, now)
            elif topic == "gossip":
                self.say(speaker, self.rng.choice(["Not much news about anyone lately.", "It's been quiet around here.",
                                                   "Nobody's done anything worth talking about, for once."]))
                react = None
            else:
                line = SOC.render_line(self.rng, topic, speaker, listener, self)
                self.say(speaker, line)
                react = SOC.apply_topic(self.rng, topic, speaker, listener, self)
        speaker.mind.remember(self.now(), "talk", "talked with %s about %s" % (listener.d["first"], topic), listener.id, None, 0.1, 0.15)
        listener.mind.remember(self.now(), "talk", "%s talked to me about %s" % (speaker.d["first"], topic), speaker.id, None, 0.1, 0.15)
        if react:
            listener.speech = react
            listener.speech_t = self.now() + 1.5
        c = self.convos.setdefault(a.id, {"with": bid_, "turn": 0})
        c["turn"] += 1
        # romance: two willing adults alone in a private room
        if speaker.adult() and listener.adult() and SOC.can_be_intimate(speaker, listener, self):
            self._intimacy(speaker, listener)
            return False
        if topic == "insult" and listener.mind.emotions.get("anger", 0) > listener.stats.get("self_control", 0.5) + 0.2:
            br = self.brains.get(listener.id)
            if br:
                br.switch(A.Fight(target=speaker.id), self)
            return False
        return c["turn"] < 8

    def end_conversation(self, a, bid_):
        self.convos.pop(a.id, None)

    def _intimacy(self, a, b_):
        """Two consenting adults in private: a fade-out, deepened feelings, and possibly a child in nine months."""
        now = self.now()
        for x, y in ((a, b_), (b_, a)):
            x.mind.adjust(y.id, romance=0.12, attraction=0.05, like=0.08, trust=0.05)
            x.mind.feel("affection", 0.5, y.id, "a tender night with %s" % y.d["first"], "private", now)
            x.mind.needs["affection"] = 1.0
            x.mind.remember(now, "intimacy", "spent the night with %s" % y.d["first"], y.id, "private", 0.8, 0.8)
            br = self.brains.get(x.id)
            if br:
                br.switch(A.Idle(dur=40.0), self)
                x.anim = "embrace"
        self.s.app.broadcast({"t": "fx", "kind": "privacy", "ids": [a.id, b_.id], "pos": a.pos})
        p = SOC.conception_chance(a, b_)
        if p > 0 and self.rng.random() < p:
            mother, father = (a, b_) if a.sex == "f" else (b_, a)
            mother.body.pregnant = {"father": father.id, "t0": now, "due": now + self.s.clock.months_to_seconds(9)}
            mother.mind.remember(now, "pregnancy", "I'm expecting a child with %s" % father.d["first"], father.id, None, 0.9, 1.0)
            self.index[mother.id]["preg"] = mother.body.pregnant
            self.events.append({"t": now, "kind": "pregnancy", "ids": [mother.id, father.id]})

    def player_talk(self, n, text, conn):
        """The player says something to an NPC: LLM brain if available, otherwise the template engine."""
        p = self.s.player
        if not n.alive:
            return
        why = self.wont_stop_for_player(n)
        if why in ("hide", "flee", "busy"):
            # running or hiding: a word over the shoulder, no conversation, no stopping
            line = self.brush_off(n, why)
            self._chat_log(n, "you", text)
            self._chat_log(n, "npc", line)
            self.say(n, line)
            self.s.app.broadcast({"t": "npc_reply", "id": n.id, "text": line, "action": "none", "emotion": None, "rel": self.rel_view(n)})
            return
        if not why:
            self.engaged[n.id] = self.now() + 12
        hist = n.d.setdefault("chat_player", [])
        hist.append(("user", text))
        self._chat_log(n, "you", text)
        n._chat_query = text
        n.mind.adjust(p.id, familiarity=0.03)
        n.mind.rel_of(p.id)["last"] = self.now()

        def apply(res):
            if not res or not res.get("say"):
                res = SOC.template_reply(self.rng, n, text, self, p.id)
            # stage directions are acted out, never spoken: '*waves* Hi!' becomes a wave and "Hi!"
            spoken, acts = SOC.stage_directions(res["say"])
            res["say"] = spoken or "..."
            if (not res.get("action") or res.get("action") == "none") and acts:
                res["action"] = next((a for a in acts if a not in ("sigh", "blush")), "none")
            if "sigh" in acts and not res.get("emotion"):
                res["emotion"] = "sadness"
            if "blush" in acts and not res.get("emotion"):
                res["emotion"] = "embarrassment"
            self.say(n, res["say"])
            hist.append(("assistant", res["say"]))
            if len(hist) > 12:
                del hist[:len(hist) - 12]
            self._chat_log(n, "npc", res["say"])
            if res.get("emotion"):
                n.mind.feel(res["emotion"], res.get("intensity", 0.3), p.id, "talking with %s" % p.name, None, self.now())
            if res.get("like"):
                n.mind.adjust(p.id, like=res["like"])
            act = res.get("action")
            act = self._chat_act(n, act, conn)
            # the conversation is remembered: what was asked, what they said, and what they did about it
            intent = SOC.classify(text)
            weight = 0.45 if (act and act != "none") or abs(res.get("like") or 0) > 0.05 or intent in ("flirt", "insult", "follow") else 0.2
            n.mind.remember(self.now(), "chat", "%s said \"%s\" and I said \"%s\"%s" % (
                p.name, text[:80], res["say"][:80], (" - then I %s" % act.replace("_", " ")) if act and act != "none" else ""),
                p.id, [round(v) for v in n.pos], (res.get("like") or 0) * 4, weight, tags=["player", intent] + ([act] if act and act != "none" else []))
            if act == "follow":
                if n.id not in p.party:
                    p.party.append(n.id)
                n.d["party"] = True
                self.index[n.id]["party"] = True
            elif act == "stop_following":
                if n.id in p.party:
                    p.party.remove(n.id)
                n.d["party"] = False
                self.index[n.id]["party"] = False
            elif act == "attack":
                br = self.brains.get(n.id)
                if br:
                    br.switch(A.Fight(target=p.id), self)
            elif act == "flee":
                br = self.brains.get(n.id)
                if br:
                    br.switch(A.Flee(threat=p.id), self)
            self.s.app.broadcast({"t": "npc_reply", "id": n.id, "text": res["say"], "action": act, "emotion": res.get("emotion"),
                                  "rel": self.rel_view(n)})
        if self.llm_ok():
            self.stats["llm"] += 1
            msgs = SOC.llm_reply_payload(n, text, self, p.name, p.id)
            self.s.app.llm.request(msgs, lambda r: self.s.inbox.put((None, {"t": "_llm_reply", "id": n.id, "res": SOC.parse_llm_reply(r),
                                                                             "text": text})), max_tokens=200, tools=SOC.TOOLS)
            n._pending_apply = apply
        else:
            apply(None)

    def _chat_log(self, n, role, text):
        """The chat window's history with the player (kept with the person, shown whenever the window opens)."""
        log = n.d.setdefault("chat_log", [])
        log.append([role, str(text)[:400], round(self.now(), 1)])
        if len(log) > 80:
            del log[:len(log) - 80]

    def _chat_act(self, n, act, conn):
        """What was agreed in conversation is really done: following, waiting, leaving, gifts, hugs, dances..."""
        if n.d.get("display") and getattr(self.s, "displays", None) is not None:
            return self.s.displays.chat_act(n, act)       # held in a Display Stand's field: they can only try
        p = self.s.player
        br = self.brains.get(n.id)
        done = act
        if act in ("follow", "stop_following", "wait_here", "leave", "go_home", "attack", "flee", "dance", "sit_down", "cry"):
            self.engaged[n.id] = 0                 # stop facing the player: go and do it
        if act == "follow":
            if n.id not in p.party:
                p.party.append(n.id)
            n.d["party"] = True
            n.d["party_wait"] = False
            n.d["follow_commit"] = self.now() + 150.0
            self.index[n.id]["party"] = True
            if br:
                br.switch(A.Follow(target=p.id), self)
        elif act in ("stop_following", "wait_here"):
            if act == "stop_following" and n.id in p.party:
                p.party.remove(n.id)
                n.d["party"] = False
                self.index[n.id]["party"] = False
            elif act == "wait_here":
                n.d["party_wait"] = True
            if br:
                br.switch(A.Idle(dur=60.0), self)
        elif act in ("leave", "go_home"):
            self.engaged[n.id] = 0
            if br:
                home = self.home_stand(n) if act == "go_home" else None
                br.switch(A.GoTo(pos=home, label="going home") if home else A.Wander(), self)
        elif act == "attack":
            if br:
                br.switch(A.Fight(target=p.id), self)
        elif act == "flee":
            if br:
                br.switch(A.Flee(threat=p.id), self)
        elif act == "give_gift":
            done = self._gift_to_player(n, conn) or "none"
        elif act == "trade":
            key = (n.d.get("job") or {}).get("key") if (n.d.get("job") or {}).get("store") else None
            if key and conn is not None:
                self.s.economy.on_message(conn, {"t": "shop_open", "key": key})     # their wares, right there
        elif act == "dance":
            if br:
                br.switch(A.Dance(here=True), self)
        elif act == "sit_down":
            seat = self.find_seat(n, "any")
            if seat and br:
                br.switch(A.SitAt(anchor=seat[1], building=seat[0], what="rest"), self)
        elif act == "cry":
            if br:
                n.last_emote_t = -1e9
                br.switch(A.Emote(kind="cry"), self)
        elif act in ("hug", "shake_hands", "wave", "nod", "laugh"):
            # a gesture: hold the animation for a few seconds while still facing the player
            n.anim = {"hug": "embrace", "shake_hands": "reach", "laugh": "clap"}.get(act, act)
            n.pose = "wave" if act == "wave" else None
            if act == "laugh":
                n.mind.feel("joy", 0.15, p.id, "a laugh with %s" % p.name, None, self.now())
            if act == "hug":
                n.mind.adjust(p.id, like=0.02, familiarity=0.02)
        return done

    def _gift_to_player(self, n, conn):
        """Hand the player something they can spare (never the last food, never a weapon)."""
        p = self.s.player
        best = None
        for i, it in enumerate(n.inv.slots):
            d = I.get(it["k"]) if it else None
            if not d or it.get("fav") or d.get("weapon"):
                continue
            v = d.get("value", 1)
            if best is None or v < best[0]:
                best = (v, i)
        if best is None:
            return None
        part = n.inv.take_slot(best[1], 1)
        left = p.inv.add(part)
        if left:
            n.inv.add(left)
            return None
        self.s.push_inventory(conn) if conn is not None else self.s.push_inventory()
        self.s.notify("gift", "%s gave you a %s." % (n.d["first"], I.name_of(part).lower()))
        n.mind.remember(self.now(), "gift", "I gave %s a %s" % (p.name, I.name_of(part).lower()), p.id, None, 0.3, 0.4, tags=["gift", "player"])
        n.anim = "reach"
        return "give_gift"

    def ask_moral(self, n, kind, other, drive, brake, cb):
        desc = {"attack": "attack %s, whom you dislike" % self.name_of(other), "steal": "take something that belongs to %s" % self.name_of(other)}.get(kind, kind)
        msgs = [{"role": "system", "content": SOC.persona_prompt(n, self, self.name_of(other), other)},
                {"role": "user", "content": "Moral internal comparison. You are tempted to %s. Your desire is %.2f and your restraint %.2f. "
                                            "Weigh your values honestly and reply with JSON {\"weight\": number from -1 (never) to 1 (do it now), "
                                            "\"reason\": short first-person thought}." % (desc, drive, brake)}]

        def done(res):
            from ..ai.llm import extract_json
            j = extract_json((res or {}).get("text", "")) if res else None
            if j and "weight" in j:
                try:
                    w = max(-1.0, min(1.0, float(j["weight"])))
                except (TypeError, ValueError):
                    return
                self.s.inbox.put((None, {"t": "_moral", "id": n.id, "cb": cb, "w": w, "reason": str(j.get("reason", ""))[:160]}))
        self.s.app.llm.request(msgs, done, max_tokens=120, json_mode=True)

    # -- combat ------------------------------------------------------------------------
    def draw_weapon(self, n):
        best = None
        for i, s in enumerate(n.inv.slots):
            d = I.get(s["k"]) if s else None
            if d and d.get("weapon") and d["cat"] in ("weapon", "tool"):
                v = d["weapon"]["dmg"]
                if best is None or v > best[0]:
                    best = (v, s)
        n.held = best[1]["k"] if best else None
        n.combat = True

    def weapon_reach(self, n):
        w, d = CB.weapon_of({"k": n.held} if n.held else None)
        return w.get("reach", 2.0) if w["type"] != "firearm" and w["skill"] != "bow" else min(25.0, w.get("reach", 20))

    def combatant(self, eid):
        p = self.s.player
        if eid == p.id:
            return {"id": p.id, "skills": p.skills, "stats": {"agility": 0.55, "strength": 0.55}, "body": p.body, "outfit": p.outfit,
                    "held": p.held(), "pos": p.pos, "name": p.name}
        n = self.active.get(eid)
        if n:
            return {"id": n.id, "skills": n.skills, "stats": n.stats, "body": n.body, "outfit": n.outfit, "held": {"k": n.held} if n.held else None,
                    "pos": n.pos, "name": n.d["first"], "unconscious": n.body.unconscious, "asleep": n.sleeping}
        c = self.s.creatures.get(eid)
        if c:
            return c.combatant()
        return None

    def attack(self, attacker, target_id):
        a = self.combatant(attacker.id) if hasattr(attacker, "id") else attacker
        t = self.combatant(target_id)
        if not a or not t:
            return 1.0
        dist = math.dist(a["pos"], t["pos"])
        eye = (a["pos"][0], a["pos"][1] + 1.6, a["pos"][2])
        dark = 1.0 - P.light_at(self.s.world, t["pos"], self.s.clock.daylight(), self.light_cache)
        res = CB.resolve(a, t, self.rng, None, dist, self.s.world, eye, t["pos"], dark * 0.6)
        if target_id not in self.active and target_id != self.s.player.id:
            self.s.creatures.attacked(target_id, a["id"], res)      # an animal struck at fights back or runs
        if res.get("noise"):
            self.hear_noise(a["pos"], res["noise"], "gunshot", a["id"])
            self.s.app.broadcast({"t": "fx", "kind": "shot", "from": a["pos"], "to": t["pos"], "hit": res.get("hit")})
        else:
            self.hear_noise(a["pos"], 0.7, "fight", a["id"])
        self.s.app.broadcast({"t": "combat", "a": a["id"], "t2": target_id, "res": {k: v for k, v in res.items() if k != "events"},
                              "text": CB.describe(res, a["name"], t["name"])})
        if res.get("hit"):
            ev = res.get("events", [])
            tn = self.active.get(target_id)
            if tn:
                tn.mind.feel("fear", 0.3, a["id"], "%s attacked me" % a["name"], None, self.now())
                tn.mind.adjust(a["id"], like=-0.3, trust=-0.4, fear=0.2)
                tn.combat = a["id"]
                br = self.brains.get(target_id)
                if br and (br.current is None or br.current.name not in ("fight", "flee", "shelter")):
                    br.interrupt = "attacked"           # (one already running for a door keeps running)
            if "death" in ev:
                if tn:
                    self._death(tn, "killed by %s" % a["name"], killer=a["id"])
                else:
                    c = self.s.creatures.get(target_id)
                    if c:
                        self.s.creatures.kill(c, a["id"])
                if a["id"] == self.s.player.id and tn:
                    self.witness(tn.pos, "murder", a["id"], target_id)
            elif a["id"] == self.s.player.id and tn:
                self.witness(tn.pos, "assault", a["id"], target_id)
        return res.get("cooldown", 1.0)

    # -- party, travel, misc ------------------------------------------------------------
    def follow_target(self, n):
        p = self.s.player
        if n.d.get("party") and n.id in p.party and not n.d.get("party_wait"):
            return p.id
        return None

    def travel_wish(self, n):
        sm = self.index.get(n.id, {})
        if sm.get("wants_player", 0) > 0.6 and not n.d.get("party"):
            p = self.s.player
            if math.dist(p.pos, n.pos) > 60:
                t = self.s.townreg.town_at(p.pos[0], p.pos[2])
                return (0.7, "I want to see %s again" % p.name, p.pos, t["id"] if t else None)
        return None

    def begin_journey(self, n, dest_town):
        sm = self.index.get(n.id)
        if sm is not None:
            sm["travel"] = {"to": dest_town, "to_player": dest_town is None or True, "speed": 1.6}
        self.release(n.id)
        if sm is not None:
            sm["loc"] = {"kind": "travel", "key": None}

    def teleport_near(self, n, pos, ground=False):
        """Put someone at the nearest place to stand by pos (out of sight: catching up).  ground: only on the ground
        itself, never up a tree or in the water (nav.on_ground) - out in the wild, after an expedition's leader."""
        cell = nav.nearest_standable(self.s.world, int(pos[0]), int(pos[1]), int(pos[2]), 3, ground=ground)
        if cell:
            n.pos = [cell[0] + 0.5, cell[1] + 0.02, cell[2] + 0.5]

    def add_money(self, nid, amount):
        n = self.active.get(nid)
        if n:
            n.wallet = n.wallet + amount
        sm = self.index.get(nid)
        if sm:
            sm["wallet"] = round(sm.get("wallet", 0) + amount, 2)

    def occupies(self, x, y, z, living=False):
        """Is anybody's body in block (x, y, z)?  living: only the living who are really in the world count (a body
        lying there does not hold up a builder: place_index moves it aside, see move_dead_from)."""
        for n in self.active.values():
            if living and (not n.alive or getattr(n, "state", None) == "capsule"):
                continue
            if abs(n.pos[0] - (x + 0.5)) < 0.8 and abs(n.pos[2] - (z + 0.5)) < 0.8 and n.pos[1] - 0.1 < y + 1 and n.pos[1] + 1.8 > y:
                return True
        return False

    def move_dead_from(self, x, y, z, avoid=()):
        """A block is about to be laid in (x, y, z): the dead lying there are moved to the nearest free place beside it
        (outside the building's blocks, feet and head) instead of being walled in."""
        w = self.s.world
        for n in self.active.values():
            if n.alive or not self._box_in(n.pos, (x, y, z)):
                continue
            fx, fy, fz = int(math.floor(n.pos[0])), int(math.floor(n.pos[1] + 0.05)), int(math.floor(n.pos[2]))
            best = None
            for dy in (0, 1, -1, 2, -2):
                for dx in range(-3, 4):
                    for dz in range(-3, 4):
                        c = (fx + dx, fy + dy, fz + dz)
                        if c in avoid or (c[0], c[1] + 1, c[2]) in avoid or self._box_in((c[0] + 0.5, c[1], c[2] + 0.5), (x, y, z)):
                            continue
                        ok = nav.node_ok(w, *c)
                        if ok and ok[1] >= nav.STAND_H:
                            d = dx * dx + dz * dz + dy * dy * 3
                            if best is None or d < best[0]:
                                best = (d, c, ok[0])
            if best is not None:
                n.pos = [best[1][0] + 0.5, best[2], best[1][2] + 0.5]
                n.vel = [0.0, 0.0, 0.0]

    def trader_pool(self):
        out = []
        for nid, sm in self.index.items():
            if not sm["alive"] or sm.get("wallet", 0) < 300 or sm.get("age", 0) < 20:
                continue
            tg = sm.get("tags", {})
            if sm.get("prof") in ("banker", "stockbroker", "executive"):
                strat = "analyst" if tg.get("greedy", 0) < 0.6 else "insider"
            elif tg.get("impulsive", 0) > 0.5:
                strat = "momentum"
            elif tg.get("greedy", 0) > 0.5:
                strat = "momentum" if tg.get("impulsive", 0) > 0.3 else "value"
            elif sm.get("wallet", 0) > 2000:
                strat = "value"
            else:
                continue
            out.append({"id": nid, "strategy": strat, "wealth": sm.get("wallet", 0), "town": sm.get("town")})
            if len(out) >= 120:
                break
        return out

    # ================================================================== deaths & births
    CORPSE_GREY = 2.0        # game days until a body has gone fully grey
    CORPSE_GONE = 8.0        # game days until nothing is left to see

    def _death(self, n, cause, killer=None):
        if n.state == "dead":
            return
        if n.d.get("display") and getattr(self.s, "displays", None) is not None:
            self.s.displays.release_dead(n)        # died in a Display Stand's field: the body falls onto the plate
        lying = list(n.pos) if n.sleeping else None
        br = self.brains.pop(n.id, None)          # nothing more to decide, ever
        if br is not None:
            try:
                br.finish(self, interrupted=True)
            except Exception:
                pass
        if lying:
            n.pos = lying                          # died in bed: the body stays in the bed
        n.state = "dead"
        n.body.alive = False
        n.body.cause_of_death = cause
        n.anim = "dead"
        n.pose = None
        n.held = None
        n.look = None
        n.crouch = False
        n.sitting = None
        n.sleeping = False
        n.speech = None
        n.vel = [0.0, 0.0, 0.0]
        self.engaged.pop(n.id, None)
        self.convos.pop(n.id, None)
        for k, c in list(self.convos.items()):
            if c.get("with") == n.id:
                self.convos.pop(k, None)
        p = self.s.player
        if n.id in p.party:
            p.party.remove(n.id)
        n.d["party"] = False
        now = self.now()
        n.d["corpse"] = {"t": round(now, 1), "pos": [round(v, 3) for v in n.pos], "yaw": round(n.yaw, 3)}
        sm = self.index.get(n.id)
        if sm:
            sm["alive"] = False
            sm["state"] = "dead"
            sm["party"] = False
            sm["corpse"] = dict(n.d["corpse"])
        self.stats["deaths"] += 1
        self.s.notify("death", "%s has died (%s)." % (n.name, cause))
        self.s.hist.log(self.s.clock.year, "death", "%s of %s died: %s." % (n.name, self.town_name(n), cause), towns=[n.town], imp=1)
        # the corpse remains: drop belongings where they fell (owned by the heirs)
        heirs = [x for x in [(n.d.get("family") or {}).get("spouse")] + list((n.d.get("family") or {}).get("children", [])) if x and self.index.get(x, {}).get("alive")]
        heir = heirs[0] if heirs else None
        for s in n.inv.slots:
            if s:
                self.s.entities.drop(s, (n.pos[0], n.pos[1] + 0.5, n.pos[2]), owner=heir)
        n.inv.slots = [None] * n.inv.size
        if heirs:
            share = n.wallet / len(heirs)
            for h in heirs:
                self.add_money(h, share)
        n.wallet = 0.0
        e = self._home(n)
        if e and e.get("owner") == n.id:
            e["owner"] = heir
        for o in self.active.values():
            r = o.mind.rel.get(n.id)
            if r and (r.get("kin") or r.get("romance", 0) > 0.4 or r.get("like", 0) > 0.5):
                o.mind.feel("grief", 0.8, n.id, "%s is gone" % n.d["first"], None, now)
                o.mind.remember(now, "death", "%s died" % n.name, n.id, None, -1.0, 1.0)
        self._write(n.to_json())

    def _corpse(self, n, dt, now):
        """A body: falls to the ground and lies there, greying as the days pass, until nothing is left."""
        n.anim = "dead"
        n.pose = None
        c = n.d.setdefault("corpse", {"t": round(now, 1), "pos": list(n.pos), "yaw": n.yaw})
        on_bed = False
        b = self.s.world.get(int(math.floor(n.pos[0])), int(math.floor(n.pos[1] - 0.3)), int(math.floor(n.pos[2])))
        if b and B.FURNITURE[b] == "bed":
            on_bed = True
        if not on_bed:
            n.vel[0] = n.vel[2] = 0.0
            n.vel[1] = max(-20.0, n.vel[1] - 20.0 * dt)
            pos, v, og, _ = nav.move_entity(self.s.world, n.pos, n.vel, dt, h=0.4)
            n.pos, n.vel, n.on_ground = pos, v, og
            if og:
                n.vel[1] = 0.0
        c["pos"] = [round(v, 3) for v in n.pos]
        days = (now - c.get("t", now)) / SOCIETY.GAME_DAY
        n.rot = max(0.0, min(1.0, days / self.CORPSE_GREY))
        if days >= self.CORPSE_GONE:
            self._remove_corpse(n)

    def _remove_corpse(self, n):
        n.d.pop("corpse", None)
        sm = self.index.get(n.id)
        if sm is not None:
            sm["corpse"] = None
            sm["state"] = "dead"
        self.active.pop(n.id, None)
        self.brains.pop(n.id, None)
        self._write(n.to_json())

    def wake_corpse(self, nid):
        """Bring a body back into the world near the player (it was saved, or the player had wandered off)."""
        sm = self.index.get(nid)
        if sm is None or nid in self.active or not sm.get("corpse"):
            return None
        d = self.load_record(nid)
        if d is None or not d.get("corpse"):
            return None
        pos = d["corpse"].get("pos") or d.get("pos")
        if not pos or self.s.world.get_chunk(int(pos[0]) >> 4, int(pos[2]) >> 4) is None:
            if pos:
                self.s.world.request(int(pos[0]) >> 4, int(pos[2]) >> 4)
            return None
        n = NPC(d)
        n.pos = list(pos)
        n.yaw = d["corpse"].get("yaw", n.yaw)
        n.state = "dead"
        n.body.alive = False
        n.anim = "dead"
        self.active[nid] = n
        return n

    def _birth(self, ev):
        mrec = self.active[ev["mother"]].to_json() if ev["mother"] in self.active else self.load_record(ev["mother"])
        frec = self.load_record(ev.get("father")) if ev.get("father") else None
        if not mrec:
            return
        town = self.s.town_by_id.get(mrec.get("town"))
        rng = random.Random(hash64(self.s.seed, "birth", ev["mother"], int(ev["t"])))
        unknown = frec is None
        if unknown:
            # no father on record (set by the admin, or he is long gone): the child's other half comes from a stranger
            frec = make_npc(rng, "unknown", town, self.s.hist, sex="m", age=max(20.0, mrec.get("age", 30.0)), last=mrec["last"],
                            culture=mrec.get("culture"))
            frec["first"] = "a stranger"
        nid = self.new_id()
        d = make_child(rng, nid, mrec, frec, town, self.s.hist, ev["t"])
        if unknown:
            d["family"]["father"] = None
            d["last"] = mrec["last"]
            d["name"] = "%s %s" % (d["first"], d["last"])
        d["sched"] = {"wake": 7.0, "bed": 20.0, "work": (9.0, 15.0)}
        d["loc"] = {"kind": "home", "key": (mrec.get("home") or {}).get("key")}
        for parent in ((mrec,) if unknown else (mrec, frec)):
            parent.setdefault("family", {}).setdefault("children", []).append(nid)
            if parent["id"] in self.active:
                self.active[parent["id"]].d["family"] = parent["family"]
                self.active[parent["id"]].mind.feel("joy", 0.9, nid, "my child %s was born" % d["first"], None, ev["t"])
                self.active[parent["id"]].mind.remember(ev["t"], "birth", "my child %s was born" % d["first"], nid, None, 1.0, 1.0)
            else:
                self._write(parent)
        self._register(d)
        self._write(d)
        self.stats["births"] += 1
        if unknown:
            self.s.notify("birth", "%s welcomed a baby: %s." % (mrec["first"], d["name"]))
            self.s.hist.log(self.s.clock.year, "birth", "%s was born to %s in %s." % (d["name"], mrec["name"], town["name"] if town else "the wilds"),
                            towns=[mrec.get("town")], imp=0)
        else:
            self.s.notify("birth", "%s and %s welcomed a baby: %s." % (mrec["first"], frec["first"], d["name"]))
            self.s.hist.log(self.s.clock.year, "birth", "%s was born to %s and %s in %s." % (d["name"], mrec["name"], frec["name"],
                                                                                             town["name"] if town else "the wilds"),
                            towns=[mrec.get("town")], imp=0)
        if mrec["id"] in self.active:
            m = self.active[mrec["id"]]
            self.activate(nid)
            c = self.active.get(nid)
            if c:
                c.pos = list(m.pos)

    # ================================================================== background simulation
    BG_SPAN = 2400.0          # game seconds one background job covers at most (background.simulate_town's limit)

    def _background(self, dt):
        self.bg_timer += dt
        self.bg_collect()
        if self.bg_timer < 2.0:
            return
        self.bg_timer = 0.0
        towns = [t for t in self.s.towns if not t["destroyed"] and self.by_town.get(t["id"])]
        if not towns:
            return
        if getattr(self, "closed", False):
            return
        # dispatch a few towns per round (each town gets simulated every ~20-60 s of real time)
        for _ in range(4):
            t = towns[self.bg_cursor % len(towns)]
            self.bg_cursor += 1
            self.bg_dispatch(t)

    def bg_collect(self):
        """Merge the background jobs that have come back."""
        with self.bg_lock:
            done = [k for k, f in self.bg_futures.items() if f.done()]
        for tid in done:
            f = self.bg_futures.pop(tid)
            try:
                res = f.result()
            except Exception as e:
                print("background job failed", tid, e)
                continue
            self._merge_bg(res)

    def bg_dispatch(self, t, min_gap=30.0):
        """Send one town's background life since it was last simulated to a worker - at most BG_SPAN game seconds of
        it: a longer gap (a long sleep, the clock set forward, a journey - see sim/travel.py) is caught up piece by piece
        by the next jobs instead of being lost.  Returns True if a job went out."""
        tid = t["id"]
        st = self.s.townreg.state.get(tid)
        if st is None or tid in self.bg_futures or getattr(self, "closed", False):
            return False
        now = self.s.clock.t
        last = st.get("bg_t", now - 60)
        gdt = max(0.0, now - last)
        if gdt < min_gap:
            return False
        t_end = now if gdt <= self.BG_SPAN else last + self.BG_SPAN
        gdt = t_end - last
        st["bg_t"] = t_end
        job = self._bg_job(t, gdt, t_end)
        if not job["npcs"]:
            return False
        if self.bg_pool is None:
            try:
                ctx = multiprocessing.get_context("spawn")
                self.bg_pool = cf.ProcessPoolExecutor(max_workers=max(1, min(3, (os.cpu_count() or 2) - 1)), mp_context=ctx)
                self.bg_kind = "process"
            except Exception:
                self.bg_pool = cf.ThreadPoolExecutor(max_workers=1)
                self.bg_kind = "thread"
        try:
            fut = self.bg_pool.submit(BG.simulate_town, job)
        except Exception as e:
            print("background submit failed", e)
            return False
        with self.bg_lock:
            self.bg_futures[tid] = fut
        self.stats["bg_jobs"] += 1
        return True

    def _bg_job(self, t, gdt, t_end=None):
        """The job for one town's background life over the gdt game seconds that end at t_end (now by default)."""
        t_end = self.s.clock.t if t_end is None else t_end
        tid = t["id"]
        npcs = [dict(self.index[nid]) for nid in self.by_town.get(tid, []) if nid in self.index and self.index[nid]["alive"]
                and nid not in self.active and self.index[nid].get("state") != "capsule"
                and not self.index[nid].get("resume") and not self.index[nid].get("pinned")
                and not self.index[nid].get("exp")]          # explorers v2: away on an expedition, not at home
        st = self.s.townreg.state.get(tid, {})
        stores = [{"key": e["key"], "store": e.get("store"), "owner": e.get("owner"), "kind": e.get("kind")}
                  for e in self.s.townreg.buildings.get(tid, []) if e.get("store")]
        p = self.s.player
        ptown = self.s.townreg.town_at(p.pos[0], p.pos[2])
        day_f = t_end / 1200.0 + 0.25                 # (the clock's calendar at the end of the span)
        return {"tid": tid, "t": t_end, "dt": gdt, "hour": (day_f % 1.0) * 24.0, "day": int(day_f), "npcs": npcs,
                "seed": hash64(self.s.seed, tid, int(t_end)), "aging": self.s.aging, "stock": st.get("stock", {}),
                "treasury": st.get("treasury", 0), "projects": len(st.get("projects", [])), "stores": stores,
                "player_town": ptown["id"] if ptown else None, "player_pos": p.pos, "player_id": p.id,
                "town_pos": [t["x"], t["z"]], "year_s": YEAR, "month_s": self.s.clock.months_to_seconds(1)}

    def _merge_bg(self, res):
        tid = res["tid"]
        for nid, upd in res["npcs"].items():
            if nid in self.active:
                continue  # the active simulation owns this NPC now
            sm = self.index.get(nid)
            if sm is None or sm.get("resume") or sm.get("pinned") or sm.get("state") == "capsule" or sm.get("exp"):
                continue  # waiting to come back exactly as they were (or held where they are, in a capsule, on an expedition)
            old_loc = dict(sm.get("loc") or {})
            sm.update(upd)
            new_loc = sm.get("loc") or {}
            if new_loc != old_loc and new_loc.get("kind") != "travel":
                sm["pos_valid"] = False            # they've gone somewhere else meanwhile: not where they last stood
        st = self.s.townreg.state.get(tid)
        if st is not None:
            for k, v in res.get("stock", {}).items():
                st["stock"][k] = max(0.0, st["stock"].get(k, 0.0) + v)
            st["treasury"] = max(0.0, st.get("treasury", 0) + res.get("treasury", 0.0))
            st["dev"] = st.get("dev", 0.0) + res.get("dev", 0.0)
            st["happiness"] = res.get("happiness", st.get("happiness", 0.6))
            st["homeless"] = res.get("homeless", 0)
            # background builders advance the town's construction
            for proj in list(st.get("projects", [])):
                if res.get("build", 0) > 0:
                    self.s.townreg.advance_project(tid, proj, int(res["build"]), place=True)
        for ev in res.get("events", []):
            k = ev["kind"]
            if k == "birth":
                self.birth_q.append({"mother": ev["mother"], "father": ev["father"], "t": ev["t"]})
            elif k == "death":
                nid = ev["id"]
                rec = self.load_record(nid)
                if rec and rec.get("state") != "dead":
                    rec["state"] = "dead"
                    rec.setdefault("body", {})["alive"] = False
                    rec["body"]["cause_of_death"] = ev.get("cause", "old age")
                    self._write(rec)
                    self.stats["deaths"] += 1
                    self.s.hist.log(self.s.clock.year, "death", "%s died of %s." % (rec["name"], ev.get("cause", "old age")), towns=[tid])
            elif k in ("romance", "marriage", "fight", "theft", "pregnancy"):
                self.events.append(ev)
                if k == "marriage":
                    a, b_ = ev["ids"]
                    for x, y in ((a, b_), (b_, a)):
                        rec = self.load_record(x)
                        if rec:
                            rec.setdefault("family", {})["spouse"] = y
                            self._write(rec)
                        if x in self.index:
                            self.index[x]["partner"] = y
                    self.s.hist.log(self.s.clock.year, "marriage", "%s and %s were married." % (self.name_of(a), self.name_of(b_)), towns=[tid])
            elif k == "arrived_player":
                nid = ev["id"]
                if nid in self.index:
                    self.index[nid]["pos"] = ev["pos"]
                    self.index[nid]["pos_valid"] = True
        self.stats["bg_ms"] = res.get("ms", 0.0)

    # ================================================================== snapshots & protocol
    def _shown_anim(self, n, last, tick):
        """The anim a snapshot shows for n (see SHOW_MOVING_SPEED): walking or running in place of a plain standing anim
        while the body is moving over the ground faster than a shuffle, whatever moved it; otherwise their own anim."""
        anim = n.anim
        if not last or anim not in SHOW_AS_WALK or n.sitting or n.sleeping or not n.alive or n.body.unconscious:
            return anim
        dt = (tick - last[0]) * 0.05
        if dt <= 0 or dt > 0.25:
            return anim                          # not in the last snapshot (or the same tick): nothing to measure
        spd = math.hypot(n.pos[0] - last[1], n.pos[2] - last[2]) / dt
        if SHOW_MOVING_SPEED < spd < SHOW_TELEPORT_SPEED:
            return "run" if spd > SHOW_RUN_SPEED else "walk"
        return anim

    def snapshots(self, ppos):
        out = []
        now = self.now()
        tick = self.s.tick_n
        prev = getattr(self, "_snap_last", None) or {}
        seen = {}
        for n in self.active.values():
            d = math.dist(n.pos, ppos)
            if d > 72:
                continue
            shown = self._shown_anim(n, prev.get(n.id), tick)
            seen[n.id] = (tick, n.pos[0], n.pos[2])
            look = None
            if n.look:
                kind, val = n.look
                if kind == "ent":
                    tp = self.known_pos(n, val, 6.0)
                    if tp:
                        look = [round(tp[0], 2), round(tp[1] + 1.55, 2), round(tp[2], 2)]
                elif kind == "pos":
                    look = [round(val[0], 2), round(val[1], 2), round(val[2], 2)]
                elif kind == "yaw":
                    look = ["yaw", round(val, 3)]
            br = self.brains.get(n.id)
            out.append({"id": n.id, "type": "npc", "p": [round(n.pos[0], 3), round(n.pos[1], 3), round(n.pos[2], 3)], "yaw": round(n.yaw, 3),
                        "anim": shown, "pose": n.pose, "expr": [n.expression[0], round(n.expression[1], 2)], "look": look,
                        "held": n.held, "crouch": n.crouch, "duck": n.duck, "sit": bool(n.sitting), "sleep": n.sleeping,
                        "dead": not n.alive, "speech": n.speech, "name": n.name, "hp": round(n.body.health(), 2),
                        "v": n.d.get("app_v", 0), "act": br.current.label if br and br.current and n.alive else None,
                        "uncon": n.body.unconscious, "party": bool(n.d.get("party")), "fav": bool(n.d.get("favorite")),
                        "god": n.is_god(), "age": round(n.age, 1), "sex": n.sex})
            if n.d.get("collar"):
                out[-1]["collar"] = 1
                if self.s.player.leash == n.id:
                    out[-1]["leash"] = round(getattr(n, "leash_res", 0.3), 2)     # how hard they pull against it
                hk = n.d["collar"].get("hook")
                if hk:
                    out[-1]["hook"] = list(hk["at"]) + [hk["face"]] + list(hk["block"])   # the chain runs from here, not a hand
                    if getattr(n, "tugging", False) and not out[-1]["pose"] and n.anim in ("walk", "idle"):
                        out[-1]["pose"] = "dragged"                              # straining at the end of the chain
            if getattr(n, "preg", 0.0) > 0.0 and n.alive:
                out[-1]["preg"] = round(n.preg, 3)
                if n.preg > 0.55 and not out[-1]["pose"] and out[-1]["anim"] in ("idle", "talk") and not n.sitting:
                    out[-1]["pose"] = "hand_on_belly"            # late on: a hand resting on the belly
            if not n.alive:
                out[-1]["rot"] = round(getattr(n, "rot", 0.0), 3)
                out[-1]["held"] = out[-1]["pose"] = out[-1]["look"] = None
            # body language: the strongest feeling (raw, not mapped to a face), and cold / pain the body shows
            em = n.mind.dominant(1)
            if em and em[0][1] > 0.12:
                out[-1]["em"] = [em[0][0], round(em[0][1], 2)]
            if getattr(n.body, "cold_stress", 0) > 0.45 or getattr(n.body, "shiver", 0) > 0.15:
                out[-1]["cold"] = round(max(n.body.cold_stress, n.body.shiver), 2)
            if n.body.pain > 0.3:
                out[-1]["pain"] = round(n.body.pain, 2)
            # held in a Display Stand's field (sim/display.py): where, how they are in it, how fast it turns them
            if n.alive and n.d.get("display"):
                dsp = self.s.displays.snap(n)
                out[-1]["disp"] = dsp
                out[-1]["pose"] = "display"
                if dsp["st"] > 0.3:
                    out[-1]["pain"] = max(out[-1].get("pain", 0.0), dsp["st"])
            if self.debug_all and d < 48:
                out[-1]["dbg"] = self._debug_view(n, br)
        self._snap_last = seen
        return out

    def _debug_view(self, n, br):
        """Everything the F7 'Full NPC Debug' overlay draws: vision cone, hearing, awareness, path, drives."""
        p = self.s.player
        mv = getattr(br.current, "mover", None) if br and br.current else None
        path = []
        if mv is not None and mv.path:
            path = [[c[0], c[1], c[2]] for c in mv.path[mv.i:mv.i + 32]]
        look_yaw = self._view_yaw(n)
        sens = 1.0 + n.tags.get("anxious", 0) * 0.4 + n.mind.stress * 0.5 + (0.35 if self.s.clock.is_night() else 0.0)
        out = {"fov": 120, "vr": SIGHT_FAR, "hy": round(look_yaw, 3), "eye": round(1.25 if n.crouch else 1.62, 2),
                "aw": round(getattr(n, "watched", 0.0), 2), "sp": round(n.d.get("aware", {}).get(p.id, 0.0), 2),
                "wb": [("you" if oid == p.id else self.name_of(oid).split(" ")[0], round(wt, 2)) for oid, wt in getattr(n, "watched_by", [])[:3]],
                "sens": round(sens, 2), "path": path,
                "sc": [[round(x[0], 2), x[1], x[2]] for x in (br.last_scores[:4] if br else [])],
                "em": [[k, round(v, 2)] for k, v in n.mind.dominant(3)], "mood": [round(v, 2) for v in n.mind.mood()],
                "needs": {k: round(v, 2) for k, v in n.mind.needs.items()},
                "heard": [[round(h[0][0], 1), round(h[0][1], 1), round(h[0][2], 1), round(h[1], 2), h[2]] for h in n.heard[-4:]],
                "light": n.debug.get("light"), "touch": n.debug.get("last_touch"),
                "pc": [[pc.get("id"), pc.get("kind")] for pc in n.percepts if pc.get("kind") in ("person", "creature", "weapon_aimed", "corpse")][:8],
                "stress": round(n.mind.stress, 2), "drive": n.d.get("moral_last"), "paused": bool(n.d.get("paused")),
                "held": self._held_view(n), "bld": self._build_view(n, br)}
        # explorers v2: an explorer's route, goal, camp, discoveries and nearby trail cells (sim/explorers.py debug_view)
        X = getattr(self.s, "explorers", None)
        xv = X.debug_view(n) if X is not None else None
        if xv:
            out.update(xv)
        return out

    def _build_view(self, n, br):
        """F10: a builder's plan - the next blocks they mean to lay, where they stand, their crew and why they joined,
        what they wait for and what the crew is substituting."""
        d = n.d.get("bld")
        act = br.current if br else None
        if not d or not act or getattr(act, "name", None) != "build":
            return None
        tid, proj = getattr(act, "tid", None), getattr(act, "proj", None)
        if not proj or not tid:
            return None
        reg = self.s.townreg
        nxt = []
        for i in (getattr(act, "queue", None) or [])[:8]:
            c = reg.world_cell(tid, proj, i)
            if c:
                bid = self.build_block_of(tid, proj, i)
                nxt.append([c[0], c[1], c[2], B.BLOCKS[bid]["name"] if bid else "air"])
        crew = []
        for nid in (proj.get("claims") or {}):
            if nid == n.id:
                continue
            o = self.active.get(nid)
            if o is not None:
                crew.append([nid, o.name.split(" ")[0], round(o.pos[0], 1), round(o.pos[1], 1), round(o.pos[2], 1)])
        order_len = len(reg.project_order(proj)[0])
        return {"proj": proj.get("key"), "kind": (proj.get("spec") or {}).get("kind") or proj.get("kind"), "state": d.get("state"),
                "next": nxt, "spot": d.get("spot"), "depot": proj.get("depot"), "crew": crew[:6], "why": d.get("why"),
                "wait": (proj.get("wait") or {}).get("res"), "subst": {B.BLOCKS[int(k)]["name"]: B.BLOCKS[v]["name"] if v else "nothing"
                                                                       for k, v in (proj.get("subst") or {}).items()},
                "done": [proj.get("progress", 0), order_len], "plan": proj.get("reason"), "carry": getattr(act, "carry", 0),
                "scaffold": len(proj.get("scaffold") or [])}

    def _held_view(self, n):
        """F10: what they make of their situation - held? how frantic? shut in how small a space?"""
        st = getattr(n, "situ", None)
        disp = n.d.get("display")
        if not disp and (not st or (st.get("b", 0) < 0.05 and st.get("encl") is None and not st.get("cornered"))):
            return None
        st = st or {}
        reg = st.get("encl")
        out = {"b": round(st.get("b", 0), 2), "fr": round(st.get("frantic", 0), 2), "hope": round(st.get("hope", 1), 2),
               "kind": st.get("kind"), "encl": reg.size if reg is not None else None, "locked": len(reg.locked) if reg is not None else 0,
               "fel": len(st.get("fellows") or ()), "cor": bool(st.get("cornered"))}
        if disp and getattr(self.s, "displays", None) is not None:
            out["disp"] = self.s.displays.debug(n)          # held in a Display Stand's field (sim/display.py)
        return out

    def rel_view(self, n):
        p = self.s.player
        r = n.mind.rel.get(p.id) or {"like": 0, "trust": 0.3, "romance": 0, "attraction": 0, "familiarity": 0, "fear": 0, "tags": []}
        return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in r.items() if k in ("like", "trust", "romance", "attraction",
                                                                                              "familiarity", "fear", "tags")}

    def detail(self, nid):
        n = self.active.get(nid)
        if n is None:
            d = self.load_record(nid)
            if d is None:
                return {"error": "unknown npc"}
            n = NPC(d)
        br = self.brains.get(nid)
        return {"id": n.id, "name": n.name, "age": round(n.age, 2), "sex": n.sex, "profession": n.profession, "town": self.town_name(n),
                "state": n.state, "tags": n.tags, "values": n.values, "stats": n.stats, "skills": n.skills,
                "interests": n.d.get("interests"), "backstory": n.d.get("backstory"), "appearance": n.appearance(),
                "phen": {k: v for k, v in n.phen.items() if k not in ("face",)}, "face": n.phen.get("face"),
                "inv": n.inv.to_json(), "outfit": n.outfit, "wardrobe": n.d.get("wardrobe"), "wallet": n.wallet,
                "vitals": n.body.vitals(), "needs": n.mind.needs, "emotions": n.mind.emotions, "emotion_sources": n.mind.sources,
                "mood": n.mind.mood(), "thoughts": n.mind.thoughts[-12:], "memories": n.mind.memories[-20:],
                "relationships": dict(sorted(n.mind.rel.items(), key=lambda kv: -abs(kv[1].get("like", 0)))[:20]),
                "rel_player": self.rel_view(n), "family": n.d.get("family"), "home": n.d.get("home"), "job": n.d.get("job"),
                "activity": n.d.get("activity"), "scores": br.last_scores if br else [], "habits": br.habits.summary() if br else None,
                "debug": n.debug, "percepts": [{k: v for k, v in pc.items() if k not in ("item",)} for pc in n.percepts][:12],
                "heard": [(h[2], round(h[1], 2)) for h in n.heard], "aware": n.d.get("aware", {}), "god": n.is_god(),
                "alive": n.alive, "paused": bool(n.d.get("paused")), "no_food": bool(n.d.get("no_food")), "watched": round(getattr(n, "watched", 0.0), 2),
                "preg": round(getattr(n, "preg", 0.0), 3) if n.body.pregnant else None,
                "collar": bool(n.d.get("collar")), "captive": n.d.get("captive"),
                "display": self.s.displays.debug(n) if n.d.get("display") and getattr(self.s, "displays", None) is not None else None,
                "watched_by": [self.name_of(oid) for oid, _ in getattr(n, "watched_by", [])[:4]],
                "role": n.d.get("role"), "favorite": bool(n.d.get("favorite")), "genome_summary": {"sex": n.genome.sex_chr}}

    def on_message(self, conn, msg):
        t = msg.get("t")
        if t == "_llm_reply":
            n = self.active.get(msg["id"])
            if n and hasattr(n, "_pending_apply"):
                n._pending_apply(msg.get("res"))
            return True
        if t == "_sign_text":
            line = self.sign_line(msg.get("line"))
            pos = msg.get("pos") or []
            tile = self.s.world.get_tile(*pos) if len(pos) == 3 else None
            if line and tile and tile.get("type") == "sign" and (tile.get("text") or "").startswith(msg.get("name") or "\0"):
                tile = dict(tile)
                tile["text"] = "%s\n%s" % (msg["name"], line)
                tile["by"] = "owner"
                self.s.world.update_tile(pos[0], pos[1], pos[2], tile)      # the browsers letter it at once
            return True
        if t == "_moral":
            try:
                msg["cb"](msg["w"], msg["reason"])
            except Exception:
                pass
            return True
        if t == "npc_interact":
            n = self.active.get(msg.get("id"))
            if not n:
                return True
            p = self.s.player
            if math.dist(n.pos, p.pos) > 6:
                return True
            if not n.alive:
                self.s.send(conn, {"t": "notify", "kind": "info", "text": "%s is dead." % n.name})
                return True
            why = self.wont_stop_for_player(n)
            if why:
                # hiding, running, fighting, scared or ashamed: the player comes second
                if self.now() - getattr(n, "brushed_t", -99.0) > 4.0:
                    n.brushed_t = self.now()
                    self.say(n, self.brush_off(n, why))
                self.s.send(conn, {"t": "notify", "kind": "info", "text": "%s won't stop to talk right now." % n.d["first"]})
                return True
            self.engaged[n.id] = self.now() + 15
            n.mind.adjust(p.id, familiarity=0.02)
            first = n.mind.rel_of(p.id)["n"] <= 1
            if n.d.get("display"):
                # held in a Display Stand's field: they answer from it, and only what reaches them through it is offered
                if not n.body.unconscious:
                    self.say(n, DL.pick(self, "greet", n))
                menu = ["talk", "compliment", "insult", "thoughts", "inventory", "favorite", "release", "field", "attack"]
            else:
                self.say(n, self.rng.choice(["Yes?", "Hello there.", "Can I help you?", "Hm?"]) if first else
                         self.rng.choice(["Oh, hello again!", "What can I do for you?", "Good to see you."]))
                menu = ["talk", "trade" if (n.d.get("job") or {}).get("store") else None, "give", "compliment", "insult",
                        "flirt" if n.adult() else None, "ask_follow" if n.id not in p.party else "dismiss", "hug", "touch_arm",
                        "push", "attack", "thoughts", "inventory", "favorite"]
            self.s.send(conn, {"t": "npc_menu", "id": n.id, "name": n.name, "menu": [m for m in menu if m], "rel": self.rel_view(n),
                               "emotions": n.mind.dominant(4), "mood": n.mind.mood(), "activity": n.d.get("activity"),
                               "store": (n.d.get("job") or {}).get("key") if (n.d.get("job") or {}).get("store") else None,
                               "thought": n.mind.thoughts[-1][1] if n.mind.thoughts else None,
                               "log": n.d.get("chat_log", [])[-40:]})
            return True
        if t == "npc_action":
            self._player_action(conn, msg)
            return True
        if t == "npc_talk":
            n = self.active.get(msg.get("id"))
            if n:
                self.player_talk(n, str(msg.get("text", ""))[:400], conn)
            return True
        if t == "npc_inspect":   # F2: inventory and full state
            self.s.send(conn, {"t": "npc_inspect", "data": self.detail(msg.get("id"))})
            return True
        if t == "npc_app":
            out = {}
            for nid in msg.get("ids", [])[:40]:
                n = self.active.get(nid) if isinstance(nid, str) else None
                # someone no longer in the world is answered too (null), so the browser stops waiting for them
                out[nid] = n.appearance() if n else None
            self.s.send(conn, {"t": "npc_app", "apps": out})
            return True
        if t == "npc_admin":
            self._admin(conn, msg)
            return True
        if t == "npc_drag":     # admin inspect tool: click-and-drag NPCs and creatures
            eid = msg.get("id")
            pos = msg.get("pos")
            n = self.active.get(eid)
            if n and pos and n.d.get("display"):
                self.s.displays.release(n, "admin")       # dragged out of a Display Stand's field: let go first
            if n and pos:
                n.pos = [float(pos[0]), float(pos[1]), float(pos[2])]
                n.vel = [0.0, 0.0, 0.0]
                br = self.brains.get(eid)
                if br and br.current:
                    br.finish(self, interrupted=True)
                if msg.get("release"):
                    n.mind.feel("surprise", 0.6, None, "something lifted me up and moved me", None, self.now())
                    n.mind.feel("fear", 0.3 * (1.1 - n.stats.get("courage", 0.5)), None, "an unseen force grabbed me", None, self.now())
                    self.say(n, self.rng.choice(["What in the world?!", "Who did that?!", "I... I was over there a moment ago."]))
            else:
                self.s.creatures.drag(eid, pos)
            return True
        if t == "npc_debug_all":
            self.debug_all = bool(msg.get("on"))
            return True
        return False

    def _player_action(self, conn, msg):
        n = self.active.get(msg.get("id"))
        p = self.s.player
        if not n or not n.alive or math.dist(n.pos, p.pos) > 6:
            return
        a = msg.get("a")
        now = self.now()
        if n.d.get("display") and getattr(self.s, "displays", None) is not None:
            # held in a Display Stand's field (sim/display.py): nothing gets through the field to them but words and
            # blows - and a crafted message can't get round the held menu
            if a in ("release", "field") and not p.body.alive:
                return
            if a == "release":
                self.s.displays.release(n, "menu", by=p.id, conn=conn)
                return
            if a == "field":
                return self.s.displays.open_menu(conn, *n.d["display"]["at"])
            if a in ("give", "hug", "touch_arm", "touch", "flirt", "ask_follow", "dismiss"):
                self.s.send(conn, {"t": "notify", "kind": "info", "text": "Their hands are held fast by the cuffs." if a == "give"
                                   else "The field holds them - that can't reach them."})
                return
        elif a in ("release", "field"):
            return
        if not self.wont_stop_for_player(n):
            self.engaged[n.id] = now + 12
        if a == "compliment":
            self.player_talk(n, "You look wonderful today.", conn)
        elif a == "insult":
            self.player_talk(n, "You're an idiot.", conn)
        elif a == "flirt":
            self.player_talk(n, "Would you like to have a drink with me sometime?", conn)
        elif a == "ask_follow":
            self.player_talk(n, "Would you join me on my journey? Follow me.", conn)
        elif a == "dismiss":
            self.player_talk(n, "You can stay here for now, stop following me.", conn)
        elif a == "hug":
            n.body.sense("chest", "hug", 0.5, p.id)
            n.body.sense("back", "hug", 0.5, p.id)
        elif a == "touch_arm":
            n.body.sense("r_upper_arm", "touch", 0.4, p.id)
        elif a == "touch":
            n.body.sense(msg.get("part", "r_upper_arm"), msg.get("kind", "touch"), float(msg.get("intensity", 0.5)), p.id)
        elif a == "push":
            n.body.sense("chest", "impact", 0.5, p.id)
            if not n.d.get("display"):            # (the field holds them where they hang; the shove is felt all the same)
                n.vel = [(n.pos[0] - p.pos[0]) * 2.5, 3.0, (n.pos[2] - p.pos[2]) * 2.5]
            n.mind.feel("anger", 0.25, p.id, "%s shoved me" % p.name, None, now)
            n.mind.adjust(p.id, like=-0.15)
        elif a == "attack":
            self.attack(p, n.id)
        elif a == "give":
            slot = int(msg.get("slot", p.hotbar))
            it = p.inv.take_slot(slot, 1)
            given = (C.degrade_on_trade(dict(it)) if it["k"].startswith("cloth:") else it) if it else None
            if given and n.inv.add(given) is not None:
                # their hands and pockets are full: it stays with the player (nothing given is ever lost)
                if p.inv.add(it, prefer=[slot]) is not None:
                    self.s.entities.drop(it, (p.pos[0], p.pos[1] + 0.5, p.pos[2]), owner=p.id)
                self.say(n, self.rng.choice(["I can't carry any more, I'm afraid.", "My hands are full - keep it."]))
                self.s.push_inventory(conn)
                given = None
            if given:
                it = given
                d = I.get(it["k"])
                val = I.value_of(it) if d else 3.0
                liked = it["k"] in ("flower_item", "bouquet", "wreath") or (d and ("gift" in d["tags"] or "luxury" in d["tags"]))
                n.mind.adjust(p.id, like=min(0.25, 0.03 + val / 200.0 + (0.06 if liked else 0)), trust=0.03)
                if liked and n.adult():
                    n.mind.adjust(p.id, romance=0.03)
                n.mind.feel("gratitude", 0.3, p.id, "%s gave me %s" % (p.name, I.name_of(it)), None, now)
                if n.d.get("trauma"):
                    TR.kindness(n, p.id, 1.0)      # someone once held in a field: kindness eases it (not from the one who did it)
                self.say(n, self.rng.choice(["For me? Thank you!", "That's so thoughtful.", "Oh! You shouldn't have."]))
                self.s.push_inventory(conn)
        elif a == "favorite":
            for nid in [x for x, sm in self.index.items() if sm.get("fav")]:
                self.index[nid]["fav"] = False
                if nid in self.active:
                    self.active[nid].d["favorite"] = False
            n.d["favorite"] = True
            self.index[n.id]["fav"] = True
            p.favorite_npc = n.id
            self.s.app.profile["favorite"] = {"world": os.path.basename(self.s.dir), "id": n.id, "name": n.name, "app": n.appearance(),
                                              "persona": dict(sorted(n.tags.items(), key=lambda kv: -kv[1])[:12]),
                                              "backstory": n.d.get("backstory"), "values": n.values, "age": n.age,
                                              "rel": self.rel_view(n), "profession": n.profession, "first": n.d["first"]}
            self.s.app.save_profile()
            self.s.notify("system", "%s is now your favourite. They will greet you on the main menu." % n.name)
        elif a == "thoughts":
            self.s.send(conn, {"t": "npc_thoughts", "id": n.id, "name": n.name, "thoughts": n.mind.thoughts[-10:],
                               "emotions": [(k, v, n.mind.explain(k)) for k, v in n.mind.dominant(5)]})
        elif a == "inventory":
            self.s.send(conn, {"t": "npc_inspect", "data": self.detail(n.id)})
        self.s.send(conn, {"t": "npc_rel", "id": n.id, "rel": self.rel_view(n), "emotions": n.mind.dominant(4)})

    def _admin(self, conn, msg):
        """Admin panel: full control over an NPC, and the NPC notices what happens to it."""
        n = self.active.get(msg.get("id"))
        if not n:
            return
        op = msg.get("op")
        now = self.now()
        if op == "set_age":
            try:
                age = max(0.0, min(120.0, float(msg.get("age"))))
            except (TypeError, ValueError):
                return
            old = n.age
            n.age = age
            n.refresh_phenotype()
            n.d["app_v"] = n.d.get("app_v", 0) + 1
            n.mind.feel("surprise", 0.9, None, "my body suddenly changed - I'm %d now" % int(age), None, now)
            n.mind.feel("fear" if age < old else "anxiety", 0.4, None, "I don't understand what happened to me", None, now)
            n.mind.remember(now, "uncanny", "I aged from %d to %d in an instant" % (old, age), None, None, -0.5, 1.0)
            self.say(n, "What... what happened to me?!" if abs(age - old) > 5 else "Did I just... change?")
            self.index[n.id]["age"] = age
            self.outgrow(n)                       # a baby aged into a child grows out of their newborn's clothes at once
            if n.d.get("display") and age < 18.0:
                self.s.displays.release(n, "child")   # the field won't hold a child (sim/display.py)
        elif op == "god":
            n.d["god"] = bool(msg.get("on"))
            n.body.god = False                     # NPCs are hurt like anyone - they just never go down (see Body.immortal)
            n.body.immortal = n.d["god"]
            if n.d["god"]:
                n.body.full_heal()
                n.mind.feel("pride", 0.5, None, "I feel invincible", None, now)
                self.say(n, "I feel... unstoppable.")
            else:
                n.mind.feel("anxiety", 0.2, None, "the strange strength has left me", None, now)
        elif op == "pregnancy":
            if n.sex != "f" or n.age < 18 or not n.alive:
                self.s.send(conn, {"t": "notify", "kind": "warn", "text": "Only adult women can be pregnant."})
                self.s.send(conn, {"t": "npc_inspect", "data": self.detail(n.id)})
                return
            if msg.get("on"):
                stage = max(0.0, min(0.99, float(msg.get("stage", 0.0) or 0.0)))
                span = self.s.clock.months_to_seconds(9)
                spouse = (n.d.get("family") or {}).get("spouse")
                father = spouse if spouse and self.index.get(spouse) else (n.body.pregnant or {}).get("father")
                t0 = now - stage * span
                n.body.pregnant = {"father": father, "t0": round(t0, 1), "due": round(t0 + span, 1)}
                if not n.d.get("preg_known"):
                    n.d["preg_known"] = True
                    n.mind.remember(now, "pregnancy", "I'm expecting a child", father, None, 0.7, 0.9, tags=["family", "pregnancy"])
            else:
                n.body.pregnant = None
                n.d.pop("preg_known", None)
            if n.id in self.index:
                self.index[n.id]["preg"] = n.body.pregnant
        elif op == "no_food":
            # silently, like Pause meters: only the food and water meters are switched off
            if msg.get("on"):
                n.d["no_food"] = True
                n.body.hunger = n.body.thirst = 0.0
                n.body.dehyd = n.body.starve = 0.0
            else:
                n.d.pop("no_food", None)
        elif op == "pause_meters":
            # silently: this is the world standing still around their meters, not something they feel
            self.pause_meters(n, bool(msg.get("on")))
        elif op == "toggle_slot":
            slot = msg.get("slot")
            if n.d.get("display"):
                # held in a Display Stand's field: nobody's clothes are changed while they are held (sim/display.py)
                self.s.send(conn, {"t": "notify", "text": "The field holds them as they are.", "kind": "warn"})
                self.s.send(conn, {"t": "npc_inspect", "data": self.detail(n.id)})
                return
            if n.age < 18:
                self.s.send(conn, {"t": "notify", "text": "Children's clothing can't be changed.", "kind": "warn"})
                self.s.send(conn, {"t": "npc_inspect", "data": self.detail(n.id)})
                return
            if slot in n.outfit:
                it = n.outfit[slot]
                n.outfit = {k: v for k, v in n.outfit.items() if k != slot}
                self._stow(n, it)                  # into their pockets (at their feet if those are full)
                n.mind.feel("surprise", 0.5, None, "my %s vanished off my body" % it["name"].lower(), None, now)
            else:
                for i, s in enumerate(n.inv.slots):
                    if s and s.get("slot") == slot:
                        n.outfit = dict(n.outfit, **{slot: s})
                        n.inv.slots[i] = None
                        n.mind.feel("surprise", 0.4, None, "I'm suddenly wearing %s" % s["name"].lower(), None, now)
                        break
            n.d["app_v"] = n.d.get("app_v", 0) + 1
            self.s.app.broadcast({"t": "npc_look", "id": n.id, "app": n.appearance()})
            self._perceive(n, now)
        elif op == "give_item":
            k = msg.get("item")
            if I.get(k):
                n.inv.add(I.make(k, int(msg.get("n", 1))))
        elif op == "remove_item":
            i = int(msg.get("slot", -1))
            if 0 <= i < n.inv.size:
                n.inv.slots[i] = None
        elif op == "heal":
            n.body.full_heal()
            n.mind.feel("surprise", 0.4, None, "my wounds closed by themselves", None, now)
        elif op == "kill":
            self._death(n, "struck down by an unseen hand")
        elif op == "set_need":
            k, v = msg.get("need"), float(msg.get("value", 0.5))
            if k in n.mind.needs:
                n.mind.needs[k] = clamp(v)
            elif k in ("hunger", "thirst", "energy", "bladder", "hygiene"):
                setattr(n.body, k, clamp(v))
        elif op == "set_emotion":
            n.mind.feel(msg.get("emotion", "joy"), float(msg.get("value", 0.5)), None, "a feeling came over me from nowhere", None, now)
        elif op == "set_money":
            n.wallet = float(msg.get("value", n.wallet))
        elif op == "teleport_player":
            p = self.s.player
            if n.d.get("display"):
                self.s.displays.release(n, "admin")       # out of a Display Stand's field first
            n.pos = [p.pos[0] + 1.5, p.pos[1], p.pos[2]]
            n.mind.feel("surprise", 0.8, None, "I was somewhere else a moment ago", None, now)
            n.d["placed"] = {"t": now, "by": p.id, "how": "hand"}
            SIT.mark(n)
        elif op == "command":
            text = str(msg.get("text", ""))[:300]
            n.mind.feel("surprise", 0.2, None, "a voice in my head said: %s" % text, None, now)
            self.player_talk(n, text, conn)
        self.s.send(conn, {"t": "npc_inspect", "data": self.detail(n.id)})
