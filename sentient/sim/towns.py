"""Town registry: every building's meaning in world space, ownership, development and construction.

The registry turns town plans into a *directory*: for every building its
door, rooms (with privacy), beds, stations, counters, seats, storage and
other anchors in world coordinates, its owner and residents, its beauty
score (aesthetics network) and price.  Towns keep a stockpile and treasury,
accumulate development from work, trade and player donations, and start
construction projects on empty lots (or new lots at the edge) when they
need housing or a missing store - designs come from NPC architects scored by
the beauty network.  Construction progresses block by block, both in loaded
chunks (NPC builders place blocks) and in the background (progress counters
the chunk generator honours).
"""
import concurrent.futures as cf
import json
import math
import multiprocessing
import os
import random
import threading
import time
from collections import deque

from ..core.rng import hash64, clamp
from ..world import blocks as B
from ..build.city_engine import plan_town, plot_blueprint, STORES, TownPlanner
from ..build.blueprint import rotate_xz, rotate_meta, substitutes, substituted, PH_INTERIOR, PH_FURNISH
from ..build.aesthetics import Aesthetics
from ..world.chunk import CS
from ..ai import nav
from ..ai import buildmind as BM
from ..persist import writer

RES = ["food", "wood", "stone", "ore", "cloth", "goods", "luxury", "fuel"]
# The largest worlds (sentient/world/options.py LAZY_SIZE) keep most towns dormant: planned and on the map from the start,
# but surveyed (their buildings described) and peopled only the first time someone comes near - the player, or the
# trickle that wakes the nearest one every little while - so creating and saving a world of thousands of towns stays quick.
WAKE_RADIUS = 1100.0       # a dormant town this close to the player wakes
WAKE_TRICKLE = 45.0        # ... and every this many seconds the nearest dormant town wakes anyway (the world fills in)
HOME_RADIUS = 1500.0       # at creation, the towns this close to where you start are surveyed and peopled at once

# The anchor a piece of furniture makes when someone puts it inside a building (blocks.py "furniture" kind -> anchor kind)
FURN_ANCHOR = {"bed": "bed", "seat": "seat", "storage": "storage", "wardrobe": "wardrobe", "bath": "bath", "toilet": "toilet",
               "sink": "sink", "stove": "stove", "keg": "keg", "fireplace": "hearth", "table": "table", "bookshelf": "bookshelf",
               "desk": "desk", "counter": "counter_k", "trough": "trough", "training": "training", "lectern": "lectern",
               "terminal": "terminal", "water_source": "water_source"}
# ...and what an anchor of each kind must still find at its spot to be real (None: any block will do).  Anchor kinds not
# listed (doors, stairs, signs, spots on the floor) are not furniture and are never checked.
ANCHOR_FURN = {"bed": ("bed",), "seat": ("seat",), "storage": ("storage",), "pantry": ("storage",), "wardrobe": ("wardrobe",),
               "bath": ("bath",), "toilet": ("toilet",), "sink": ("sink",), "stove": ("stove", "fireplace"), "keg": ("keg",),
               "table": ("table",), "bookshelf": ("bookshelf",), "desk": ("desk",), "counter_k": ("counter",),
               "trough": ("trough",), "training": ("training",), "lectern": ("lectern",), "terminal": ("terminal",),
               "water_source": ("water_source",), "hearth": None, "vault": None, "station": None}


def _anchor_world(a, ox, oy, oz, rot, w, d):
    def tw(p):
        rx, rz = rotate_xz(p[0], p[2], w, d, rot)
        return [ox + rx, oy + p[1], oz + rz]
    out = {"k": a["kind"], "p": tw(a["pos"])}
    if "face" in a:
        out["f"] = (a["face"] + rot) & 3
    for key, short in (("stand", "s"), ("customer", "c"), ("outside", "o"), ("inside", "i"), ("foot", "ft"), ("top", "tp"),
                       ("table", "tb"), ("desk", "dk")):
        if key in a:
            out[short] = tw(a[key])
    for key in ("station", "slot", "room", "text", "unit", "main", "stall", "throne", "worship", "loot", "undead", "open_air",
                "crop", "down", "kind2", "audience", "student", "bar", "terrace", "supplies", "game", "exhibit"):
        if key in a:
            out[key] = a[key]
    return out


def town_directory(town, seed, aest_json=None):
    """Worker-safe: plan a town and describe all its buildings in world coordinates."""
    aest = Aesthetics.from_json(aest_json) if aest_json else None
    plan = plan_town(town, seed)
    y = plan["y"]
    out = []
    for i, pl in enumerate(plan["plots"]):
        key = "%s:%d" % (town["id"], i)
        entry = {"key": key, "kind": pl.get("kind"), "store": pl.get("store"), "label": pl.get("label"), "name": pl.get("name"),
                 "district": pl.get("district"), "tier": pl.get("tier", 1), "rot": pl.get("rot", 0), "x0": pl["x0"], "z0": pl["z0"],
                 "x1": pl["x1"], "z1": pl["z1"], "y": y, "owner_family": pl.get("owner_family"), "status": "built",
                 "owner": None, "residents": [], "anchors": [], "rooms": [], "beauty": 0.0, "value": 0.0}
        if not pl.get("spec"):
            entry["status"] = "lot"
            entry["value"] = 30.0 + 40.0 * pl.get("tier", 1)
            out.append(entry)
            continue
        if pl["spec"].get("ruined"):
            entry["status"] = "ruin"
        bp = plot_blueprint(pl)
        rot = pl["rot"]
        w, d = bp.w, bp.d
        ox, oz = pl["x0"], pl["z0"]
        entry["anchors"] = [_anchor_world(a, ox, y, oz, rot, w, d) for a in bp.anchors]
        rooms = []
        for r in bp.rooms:
            ax, az = rotate_xz(r["x0"], r["z0"], w, d, rot)
            bx, bz = rotate_xz(r["x1"], r["z1"], w, d, rot)
            rooms.append({"n": r["name"], "x0": ox + min(ax, bx), "z0": oz + min(az, bz), "x1": ox + max(ax, bx), "z1": oz + max(az, bz),
                          "y": y + r["y"], "priv": r["privacy"], "unit": r.get("unit")})
        entry["rooms"] = rooms
        entry["floors"] = bp.meta.get("floors", 1)
        entry["beds"] = bp.meta.get("beds", 0)
        entry["units"] = bp.meta.get("units")
        door = [a for a in entry["anchors"] if a["k"] == "door" and a.get("main")]
        if door:
            entry["door"] = door[0]["p"]
            entry["outside"] = door[0].get("o")
        if aest is not None and pl["kind"] not in ("plaza", "field", "graveyard", "garden", "camp"):
            try:
                entry["beauty"] = aest.score(bp) if pl["kind"] in ("house", "shop", "workshop", "tavern", "manor", "farmhouse", "shack",
                                                                     "temple", "townhall", "library", "school", "clinic", "bank",
                                                                     "exchange", "guardhouse", "guildhall", "music_hall") else 0.5
            except Exception:
                entry["beauty"] = 0.4
        area = (pl["x1"] - pl["x0"] + 1) * (pl["z1"] - pl["z0"] + 1) * entry["floors"]
        entry["value"] = round(area * (2.0 + 4.0 * pl.get("tier", 1)) * (0.6 + entry["beauty"]) * (0.5 + town.get("wealth", 0.4)), 1)
        out.append(entry)
    return town["id"], out


class TownRegistry:
    def __init__(self, session):
        self.s = session
        self.dir = os.path.join(session.dir, "towns")
        os.makedirs(self.dir, exist_ok=True)
        self.buildings = {}      # tid -> [entries]
        self.by_key = {}
        self.state = {}          # tid -> dynamic state
        self.aest = None
        self.grid = {}           # (x//32, z//32) -> [building keys]
        self.timer = 0.0
        self.rng = random.Random(hash64(session.seed, "towns"))
        # the builders' guild mind (ai/buildmind.py): what to build next, and how each street looks
        self.planner = BM.PlannerNet(seed=session.seed)
        self.styles = {}         # tid -> StyleNet (trained from the town's standing buildings, on first need)
        self.build_log = []      # recent decisions, for the debug panel
        self.dormant = set()     # the largest worlds: towns not surveyed yet (no buildings known, nobody living there yet)
        self.waking = {}         # tid -> future of the town's survey (a worker process)
        self.wake_pool = None
        self.wake_t = 0.0
        self.wake_fails = {}     # tid -> failed surveys (a town that keeps failing is left unsurveyed)
        self._dormant_saved = set()
        # chunks arriving (from disk, or generated): construction progress made while they were away, scaffolding to
        # take down and improvements to put in there (a new world's first session too, not only a loaded one)
        hooks = getattr(session, "chunk_hooks", None)
        if hooks is not None:
            hooks.append(self.apply_constructions)

    # ------------------------------------------------------------------ genesis
    def genesis(self, progress, only=None):
        """Survey the towns (all of them; in the largest worlds only `only` - the rest stay dormant until woken)."""
        s = self.s
        progress("Teaching the eye for beauty", 0.0)
        self.aest = Aesthetics(seed=s.seed)
        self.aest.train(seed=s.seed, n_per=2, epochs=50)
        aj = self.aest.to_json()
        towns = s.towns
        if only is not None:
            self.dormant = {t["id"] for t in towns if t["id"] not in only}
            towns = [t for t in towns if t["id"] in only]
        results = {}
        done = 0
        try:
            ctx = multiprocessing.get_context("spawn")
            n = max(1, min(4, (os.cpu_count() or 2) - 1))
            with cf.ProcessPoolExecutor(max_workers=n, mp_context=ctx) as ex:
                futs = [ex.submit(town_directory, t, s.seed, aj) for t in towns]
                for f in cf.as_completed(futs):
                    tid, ent = f.result()
                    results[tid] = ent
                    done += 1
                    if done % 8 == 0:
                        progress("Surveying towns (%d/%d)" % (done, len(towns)), done / len(towns))
        except Exception as e:
            print("parallel town survey unavailable (%s); surveying sequentially" % e)
            for t in towns:
                if t["id"] in results:
                    continue
                tid, ent = town_directory(t, s.seed, aj)
                results[tid] = ent
                done += 1
                if done % 8 == 0:
                    progress("Surveying towns (%d/%d)" % (done, len(towns)), done / len(towns))
        for t in s.towns:
            self.buildings[t["id"]] = results.get(t["id"], [])
            self.state[t["id"]] = self._new_state(t)
        self._index()
        self.save()

    def _new_state(self, t):
        r = random.Random(hash64(self.s.seed, "townstate", t["id"]))
        pop = t.get("sim_npcs", 0)
        wealth = t.get("wealth", 0.4)
        return {"id": t["id"], "stock": {k: round(r.uniform(10, 60) * (0.5 + wealth) * (1 + pop / 30.0), 1) for k in RES},
                "treasury": round(200 + 2000 * wealth * (1 + pop / 20.0), 1), "dev": 0.0, "level": 1, "projects": [],
                "overrides": {}, "happiness": 0.6, "unrest": t.get("unrest", 0.0), "fame": t.get("fame", 0.0), "tax": 0.08,
                "demand": {}, "donations": 0.0, "history": [], "built": 0, "next_plot": 0}

    def _index(self):
        self.by_key = {}
        self.grid = {}
        for tid, lst in self.buildings.items():
            for e in lst:
                self.by_key[e["key"]] = e
                for gx in range(e["x0"] // 32, e["x1"] // 32 + 1):
                    for gz in range(e["z0"] // 32, e["z1"] // 32 + 1):
                        self.grid.setdefault((gx, gz), []).append(e["key"])

    # ------------------------------------------------------------------ persistence
    def save(self):
        if self.aest:
            writer.write_json(os.path.join(self.dir, "aesthetics.json"), self.aest.to_json())
        writer.write_json(os.path.join(self.dir, "buildmind.json"), {"planner": self.planner.to_json(),
                                                                    "styles": {tid: st.to_json() for tid, st in self.styles.items()},
                                                                    "log": self.build_log[-40:]})
        for tid, lst in self.buildings.items():
            if tid in self.dormant:
                if tid in self._dormant_saved:
                    continue                      # (asleep: nothing about it changes until it wakes)
                self._dormant_saved.add(tid)
            writer.write_json(os.path.join(self.dir, "%s.json" % tid), {"buildings": lst, "state": self.state.get(tid)})
        if self.dormant or os.path.exists(os.path.join(self.dir, "_dormant.json")):
            writer.write_json(os.path.join(self.dir, "_dormant.json"), {"dormant": sorted(self.dormant)})

    def restore(self):
        writer.flush()                    # read back what was just saved, not an older copy
        try:
            with open(os.path.join(self.dir, "aesthetics.json"), "r", encoding="utf-8") as f:
                self.aest = Aesthetics.from_json(json.load(f))
        except (OSError, ValueError):
            self.aest = Aesthetics(seed=self.s.seed)
        try:
            with open(os.path.join(self.dir, "buildmind.json"), "r", encoding="utf-8") as f:
                bm = json.load(f)
            self.planner = BM.PlannerNet.from_json(bm["planner"])
            self.styles = {tid: BM.StyleNet.from_json(d) for tid, d in (bm.get("styles") or {}).items()}
            self.build_log = bm.get("log") or []
        except (OSError, ValueError, KeyError):
            pass                                  # an older save: the guild starts with fresh minds
        try:
            with open(os.path.join(self.dir, "_dormant.json"), "r", encoding="utf-8") as f:
                self.dormant = set(json.load(f).get("dormant", []))
        except (OSError, ValueError, AttributeError):
            self.dormant = set()                  # (every town awake: all worlds but the largest)
        self._dormant_saved = set(self.dormant)
        for t in self.s.towns:
            path = os.path.join(self.dir, "%s.json" % t["id"])
            if t["id"] in self.dormant and not os.path.exists(path):
                self.buildings[t["id"]] = []
                self.state[t["id"]] = self._new_state(t)
                self._dormant_saved.discard(t["id"])
                continue
            try:
                with open(path, "r", encoding="utf-8") as f:
                    d = json.load(f)
                self.buildings[t["id"]] = d.get("buildings", [])
                self.state[t["id"]] = d.get("state") or self._new_state(t)
            except (OSError, ValueError):
                tid, ent = town_directory(t, self.s.seed, None)
                self.buildings[tid] = ent
                self.state[tid] = self._new_state(t)
        self._index()
        # dynamic overrides go to the chunk generator
        for tid, st in self.state.items():
            for proj in st.get("projects", []):
                if proj.get("kind") != "addition" and not proj.get("order"):
                    # saved before projects recorded their order: their progress is a prefix of the order they began in
                    proj["order"] = self.order_of(proj)
                    self._sync_progress(tid, proj)
            if st.get("overrides"):
                self.s.world.town_overrides[tid] = st["overrides"]

    # ------------------------------------------------------------------ queries
    def town(self, tid):
        return self.s.town_by_id.get(tid)

    def building_at(self, x, z, y=None):
        for key in self.grid.get((int(x) // 32, int(z) // 32), ()):
            e = self.by_key[key]
            if e["x0"] <= x <= e["x1"] and e["z0"] <= z <= e["z1"]:
                return e
        return None

    def room_at(self, x, y, z):
        e = self.building_at(x, z)
        if not e:
            return None, None
        for r in e.get("rooms", []):
            if r["x0"] <= x <= r["x1"] and r["z0"] <= z <= r["z1"] and r["y"] - 1 <= y <= r["y"] + 3:
                return e, r
        return e, None

    def privacy_at(self, x, y, z):
        """'outdoors', 'public', 'home', 'staff' or 'private' (bedrooms, baths)."""
        e, r = self.room_at(x, y, z)
        if e is None:
            return "outdoors"
        if r is None:
            return "public" if e.get("kind") not in ("house", "shack", "farmhouse", "manor") else "home"
        return r["priv"]

    def town_at(self, x, z):
        # the towns in 256-block buckets (a town reaches at most ~130 blocks): the same answer as looking at every town -
        # the nearest whose ground this is, the first in the list on a tie - without doing so (thousands in the largest worlds)
        idx = self.__dict__.get("_town_grid")
        if idx is None or idx[0] != len(self.s.towns):
            g = {}
            for k, t in enumerate(self.s.towns):
                g.setdefault((int(t["x"]) // 256, int(t["z"]) // 256), []).append((k, t))
            idx = self._town_grid = (len(self.s.towns), g)
        bx, bz = int(x) // 256, int(z) // 256
        best = None
        for ox in (-1, 0, 1):
            for oz in (-1, 0, 1):
                for k, t in idx[1].get((bx + ox, bz + oz), ()):
                    d = math.hypot(t["x"] - x, t["z"] - z)
                    if d < t["r"] * 1.1 and (best is None or d < best[0] or (d == best[0] and k < best[1])):
                        best = (d, k, t)
        return best[2] if best else None

    def stores(self, tid, store=None):
        return [e for e in self.buildings.get(tid, []) if e.get("store") and (store is None or e["store"] == store)
                and e["status"] == "built"]

    def anchors(self, e, kind):
        return [a for a in e.get("anchors", []) if a["k"] == kind]

    def start_town(self, rng, mode=None):
        known = [t for t in self.s.towns if not t.get("hidden")] or self.s.towns     # nobody starts among the hidden peoples
        towns = [t for t in known if not t["destroyed"] and t["type"] in ("town", "village", "farm", "fishing")
                 and t["culture"] != "ashen"]
        if mode == "city":
            towns = [t for t in known if t["type"] in ("city", "metropolis")] or towns
        elif mode in ("village", "hamlet", "farm", "fishing", "mining", "fortress", "monastery"):
            # (world option: where you wake) a place of that kind, or the usual choice if the world has none
            towns = [t for t in known if not t["destroyed"] and t["type"] == mode] or towns
        elif mode == "capital":
            towns = [t for t in known if not t["destroyed"] and t.get("capital")] or towns
        elif mode == "random":
            towns = [t for t in known if not t["destroyed"]] or towns
        if not towns:
            towns = [t for t in known if not t["destroyed"]] or known
        towns.sort(key=lambda t: t["id"])
        return rng.choice(towns) if towns else None

    # what of a town record shapes its plan's streets and plazas (see build/city_engine.py TownPlanner): a change in any
    # of these (a town grown, ruined, re-centred) plans it afresh
    _PLAN_KEYS = ("id", "gen", "x", "z", "h", "type", "r", "culture", "tech", "wealth", "era", "destroyed", "capital", "coast")

    def spawn_point(self, town):
        """Where to stand in a town: the street cell nearest its centre.  Planning a whole town takes tens of ms, so
        the answer is kept per town (it is the same every time for the same town record and world seed) - people
        coming into the world without a building to be in, travel and respawns all ask for it."""
        key = (self.s.seed,) + tuple(repr(town.get(k)) for k in self._PLAN_KEYS)
        cache = self.__dict__.setdefault("_spawn_cache", {})
        hit = cache.get(key)
        if hit is None:
            hit = cache[key] = self._spawn_point(town)
        return hit

    def _spawn_point(self, town):
        plan = plan_town(town, self.s.seed)
        y = plan["y"]
        cx, cz = plan["cx"], plan["cz"]
        plaza = [p for p in plan["plots"] if p.get("kind") == "plaza"]
        best = None
        for (x, z) in plan["streets"]:
            d = (x - cx) ** 2 + (z - cz) ** 2
            if best is None or d < best[0]:
                best = (d, x, z)
        if best:
            return best[1], y + 1, best[2]
        if plaza:
            p = plaza[0]
            return (p["x0"] + p["x1"]) // 2, y + 1, p["z0"]
        return cx, y + 1, cz

    # ------------------------------------------------------------------ ownership
    def claim(self, key, npc_id, role="owner"):
        e = self.by_key.get(key)
        if not e:
            return False
        if role == "owner":
            if e.get("owner") and e["owner"] != npc_id:
                return False
            e["owner"] = npc_id
            for a in e["anchors"]:
                if a["k"] == "station" and not a.get("owner"):
                    a["owner"] = npc_id
                    break
        elif role == "resident":
            if npc_id not in e["residents"]:
                e["residents"].append(npc_id)
        return True

    def claim_station(self, e, station, npc_id):
        """Exactly one owner per profession block."""
        for a in e["anchors"]:
            if a["k"] == "station" and a.get("station") == station:
                if a.get("owner") in (None, npc_id):
                    a["owner"] = npc_id
                    return a
        return None

    # ------------------------------------------------------------------ profession blocks make stores
    # A building with a door and a profession block in it IS that kind of store.  Putting a butcher's block into
    # a house (or into a room someone built themselves: walls, a roof and a door) opens a butchery there, run by
    # someone from the town who needs work; taking the last such block out closes the store again.
    def station_store(self, station):
        for key, info in STORES.items():
            if station in info["stations"]:
                return key, info["label"]
        return None, None

    def store_stations(self, e):
        info = STORES.get(e.get("store")) if e.get("store") else None
        return [a for a in e.get("anchors", []) if a["k"] == "station" and (info is None or a.get("station") in info["stations"])]

    # ------------------------------------------------------------------ furniture: anchors follow the world, live
    def anchor_ok(self, a):
        """Is the thing an anchor stands for still there?  Furniture can be broken, moved or replaced at any time, and
        people check before they rely on it (an unloaded spot is given the benefit of the doubt)."""
        k = a.get("k")
        if k not in ANCHOR_FURN or not a.get("p") or a.get("natural"):
            return True                             # not furniture (or a river bank, which nobody can carry off)
        p = a["p"]
        bid = self.s.world.get(int(p[0]), int(p[1]), int(p[2]))
        if bid is None:
            return True
        if bid == 0:
            return False
        if k == "station":
            return bool(B.IS_STATION[bid])
        want = ANCHOR_FURN[k]
        if want is None:
            return True
        return B.FURNITURE[bid] in want or (k in ("storage", "pantry") and bool(B.CONTAINER[bid]))

    def drop_anchor(self, e, a):
        """Forget an anchor whose furniture turned out to be gone (found missing by someone who went to use it)."""
        if e is not None and a in e.get("anchors", []):
            e["anchors"].remove(a)
            self.s.npcs.furniture_changed(e, a, False, None)

    def _furniture_placed(self, x, y, z, bid, meta, actor, kind):
        e = self.building_at(x, z)
        if e is None or e.get("status") not in ("built", None) or not (e.get("y", y) - 4 <= y <= e.get("y", y) + 60):
            return                                  # furniture out in the open belongs to no building
        f = meta & 3
        a = {"k": kind, "p": [x, y, z], "f": f, "placed": True}
        stand = None
        if kind == "bed":
            dx, dz = B.DIRS[f]
            a["p"] = [x + dx, y, z + dz]            # the head; the block placed is the foot
            a["ft"] = [x, y, z]
            stand = self._stand_beside(x, y, z, meta) or self._stand_beside(x + dx, y, z + dz, meta)
            _, room = self.room_at(x, y, z)
            if room:
                a["room"] = room.get("name")
        elif kind not in ("hearth", "seat", "table"):
            stand = self._stand_beside(x, y, z, meta)
        if stand:
            a["s"] = stand
        # a stale anchor at the same spot (the old bed put back where it was) is replaced, not doubled
        e["anchors"] = [b for b in e.get("anchors", []) if not (b["k"] in ANCHOR_FURN and (list(b["p"]) in (a["p"], a.get("ft"))
                                                                                          or (b.get("ft") and list(b["ft"]) in (a["p"], a.get("ft")))))]
        e["anchors"].append(a)
        self.s.npcs.furniture_changed(e, a, True, actor)

    def _furniture_broken(self, x, y, z, cause):
        e = self.building_at(x, z)
        if e is None:
            return
        p = [x, y, z]
        gone = [a for a in e.get("anchors", []) if a["k"] in ANCHOR_FURN and a["k"] != "station"
                and (list(a["p"]) == p or list(a.get("ft") or ()) == p)]
        for a in gone:
            e["anchors"].remove(a)
            self.s.npcs.furniture_changed(e, a, False, cause)

    def on_block_placed(self, x, y, z, bid, meta, actor):
        if not B.IS_STATION[bid]:
            kind = FURN_ANCHOR.get(B.FURNITURE[bid])
            if kind:
                self._furniture_placed(x, y, z, bid, meta, actor, kind)
            return
        station = B.block_name(bid)
        e = self.building_at(x, z)
        if e is not None and not (e.get("status") == "built" and e.get("y", y) - 4 <= y <= e.get("y", y) + 60):
            e = None
        by_player = bool(actor and actor[0] == "player")
        if e is None:
            e = self._room_building(x, y, z)
            if e is None:
                if by_player:
                    self.s.notify("info", "A profession block opens a store only inside a building: walls, a roof and a door.")
                return
        a = {"k": "station", "p": [x, y, z], "f": meta & 3, "station": station, "owner": actor[1] if by_player else None, "placed": True}
        stand = self._stand_beside(x, y, z, meta)
        if stand:
            a["s"] = stand
        had = self.store_stations(e) if e.get("store") else []
        e["anchors"].append(a)
        store, label = self.station_store(station)
        if store and not had and e.get("store") != store:
            e["store"] = store
            e["label"] = label
            e["dynamic_store"] = True
            if not e.get("name") or e.get("kind") in ("house", "shack", "farmhouse", "custom", "lot"):
                e["name"] = label
            self.s.economy.forget_store(e["key"])
            t = self.town(e["key"].split(":")[0])
            self.s.notify("town", "%s in %s is now a %s." % ("The building" if e.get("kind") != "custom" else "Your room",
                                                             t["name"] if t else "the wilds", label.lower()))
        if a["owner"] is None:
            self.s.npcs.staff_station(e, a)

    def on_block_broken(self, x, y, z, bid, meta, tile, cause):
        if not B.IS_STATION[bid]:
            if B.FURNITURE[bid] is not None:
                self._furniture_broken(x, y, z, cause)
            return
        e = self.building_at(x, z)
        if e is None:
            return
        gone = [a for a in e.get("anchors", []) if a["k"] == "station" and list(a["p"]) == [x, y, z]]
        for a in gone:
            e["anchors"].remove(a)
            if a.get("owner"):
                self.s.npcs.lose_station(a["owner"], e["key"], a)
        if gone and e.get("store") and not self.store_stations(e):
            label = e.get("label") or e["store"]
            e["store"] = None
            e["label"] = None
            e.pop("dynamic_store", None)
            self.s.economy.forget_store(e["key"])
            self.s.notify("town", "The %s has closed: its %s is gone." % (label.lower(), B.BLOCKS[bid]["label"].lower()))

    def _stand_beside(self, x, y, z, meta):
        """Where a worker stands to use a block: the cell in front of it if a person fits there, else any side."""
        w = self.s.world
        f = meta & 3
        order = [f, (f + 2) & 3, (f + 1) & 3, (f + 3) & 3]
        for yy in (y, y - 1, y + 1):              # on the same floor first, never up on the furniture if avoidable
            for d in order:
                dx, dz = B.DIRS[d]
                if nav.node_ok(w, x + dx, yy, z + dz):
                    return [x + dx, yy, z + dz]
        return None

    def _room_building(self, x, y, z, limit=14, max_cells=420):
        """A room someone built: the floor around a block enclosed by walls with a roof over it and at least one
        door.  Registered as a small building of the nearest town."""
        w = self.s.world
        starts = []
        for dx, dz in B.DIRS:
            for yy in (y, y - 1, y + 1):
                if nav.node_ok(w, x + dx, yy, z + dz):
                    starts.append((x + dx, yy, z + dz))
                    break
        if not starts:
            return None
        seen = set(starts)
        q = deque(starts)
        doors = set()
        while q:
            cx, cy, cz = q.popleft()
            if len(seen) > max_cells or abs(cx - x) > limit or abs(cz - z) > limit:
                return None                       # not closed in
            roofed = False
            for yy in range(cy + 2, cy + 9):
                b = w.get(cx, yy, cz)
                if b and B.SOLID[b]:
                    roofed = True
                    break
            if not roofed:
                return None
            for dx, dz in B.DIRS:
                nx, nz = cx + dx, cz + dz
                b = w.get(nx, cy, nz)
                if b and B.SHAPE[b] == "door":
                    doors.add((nx, cy, nz))
                    continue
                for ny in (cy, cy + 1, cy - 1):
                    c = (nx, ny, nz)
                    if c in seen:
                        break
                    if nav.node_ok(w, nx, ny, nz):
                        seen.add(c)
                        q.append(c)
                        break
        if not doors:
            return None
        xs = [c[0] for c in seen]
        zs = [c[2] for c in seen]
        fy = min(c[1] for c in seen)
        t = self.town_at(x, z)
        if t is None:
            t = min((tt for tt in self.s.towns if not tt["destroyed"]), key=lambda tt: math.hypot(tt["x"] - x, tt["z"] - z), default=None)
        if t is None:
            return None
        tid = t["id"]
        lst = self.buildings.setdefault(tid, [])
        n = 1 + sum(1 for b in lst if b.get("player_room"))
        key = "%s:r%d" % (tid, n)
        while key in self.by_key:
            n += 1
            key = "%s:r%d" % (tid, n)
        x0, x1, z0, z1 = min(xs) - 1, max(xs) + 1, min(zs) - 1, max(zs) + 1
        e = {"key": key, "kind": "custom", "store": None, "label": None, "name": None, "district": "custom", "tier": 1, "rot": 0,
             "x0": x0, "z0": z0, "x1": x1, "z1": z1, "y": fy - 1, "owner_family": None, "status": "built", "owner": None,
             "residents": [], "anchors": [{"k": "door", "p": list(d), "main": i == 0} for i, d in enumerate(sorted(doors))],
             "rooms": [{"n": "shop", "x0": min(xs), "z0": min(zs), "x1": max(xs), "z1": max(zs), "y": fy, "priv": "public"}],
             "beauty": 0.0, "value": 40.0 + len(seen) * 2.0, "player_room": True}
        lst.append(e)
        self.by_key[key] = e
        for gx in range(x0 // 32, x1 // 32 + 1):
            for gz in range(z0 // 32, z1 // 32 + 1):
                self.grid.setdefault((gx, gz), []).append(key)
        return e

    def free_beds(self, e):
        used = {r for r in e.get("bed_owner", {}).values()}
        return [a for a in e["anchors"] if a["k"] == "bed" and a.get("slot", 0) < 10]

    # ------------------------------------------------------------------ development & construction
    def donate(self, tid, res, amount, by="player"):
        st = self.state.get(tid)
        if not st:
            return 0.0
        st["stock"][res] = st["stock"].get(res, 0.0) + amount
        gain = amount * {"food": 0.6, "wood": 1.0, "stone": 1.0, "ore": 1.4, "cloth": 1.1, "goods": 1.5, "luxury": 2.5, "fuel": 0.7}.get(res, 1.0)
        st["dev"] += gain
        st["donations"] += gain
        return gain

    def step(self, dt):
        if self.dormant or self.waking:
            self._wake_step(dt)
        self.timer += dt
        if self.timer < 5.0:
            return
        gdt = self.timer * self.s.clock.scale
        self.timer = 0.0
        for t in self.s.towns:
            if t["destroyed"] or t["id"] in self.dormant:
                continue
            st = self.state.get(t["id"])
            if not st:
                continue
            pop = max(1, len(self.s.npcs.by_town.get(t["id"], [])) if hasattr(self.s, "npcs") else t.get("sim_npcs", 5))
            # development from everyday work (scaled by population and happiness)
            st["dev"] += pop * 0.002 * gdt * (0.5 + st["happiness"])
            self._maybe_start_project(t, st)
            for proj in st.get("projects", []):
                self._unstick_front(proj)
        for tid, st in self.state.items():
            if st.get("clearing"):
                self._clearings(tid, st)

    # ------------------------------------------------------------------ dormant towns (the largest worlds)
    def is_dormant(self, tid):
        return tid in self.dormant

    def wake(self, tid):
        """Wake a dormant town: its survey runs in a worker process (never on the game thread: a metropolis takes about
        half a second), then its people are raised a household at a time (NPCManager.populate_soon).  Returns True if
        it was dormant."""
        if tid not in self.dormant:
            return False
        t = self.s.town_by_id.get(tid)
        if t is None:
            self.dormant.discard(tid)
            return False
        if tid in self.waking:
            return True
        aj = self.aest.to_json() if self.aest else None
        for attempt in (0, 1):
            if self.wake_pool is None:
                try:
                    ctx = multiprocessing.get_context("spawn")
                    self.wake_pool = cf.ProcessPoolExecutor(max_workers=1, mp_context=ctx) if attempt == 0 \
                        else cf.ThreadPoolExecutor(max_workers=1)
                except Exception:
                    self.wake_pool = cf.ThreadPoolExecutor(max_workers=1)
            try:
                self.waking[tid] = self.wake_pool.submit(town_directory, t, self.s.seed, aj)
                return True
            except Exception as e:                # (a broken pool: a fresh one - a thread, if processes keep failing)
                print("town survey pool unavailable (%s)" % e)
                self._retire_wake_pool()
        return True                               # (still dormant: asked again on the next round)

    def _retire_wake_pool(self):
        pool, self.wake_pool = self.wake_pool, None
        if pool is not None:
            from ..core import pools
            pools.retire(pool)

    def _woken(self, tid, ent):
        self.waking.pop(tid, None)
        if tid not in self.dormant:
            return
        self.dormant.discard(tid)
        self._dormant_saved.discard(tid)
        self.buildings[tid] = ent
        for e in ent:
            self.by_key[e["key"]] = e
            for gx in range(e["x0"] // 32, e["x1"] // 32 + 1):
                for gz in range(e["z0"] // 32, e["z1"] // 32 + 1):
                    self.grid.setdefault((gx, gz), []).append(e["key"])
        npcs = getattr(self.s, "npcs", None)
        if npcs is not None:
            npcs.populate_soon(tid)

    def _wake_step(self, dt):
        """Finished surveys come in; towns near the player wake; now and then the nearest dormant town wakes anyway."""
        for tid, fut in list(self.waking.items()):
            if not fut.done():
                continue
            try:
                _, ent = fut.result()
            except Exception as e:
                self.waking.pop(tid, None)
                fails = self.wake_fails[tid] = self.wake_fails.get(tid, 0) + 1
                print("waking %s failed (%s)%s" % (tid, e, ": left unsurveyed" if fails >= 3 else ""))
                if isinstance(e, cf.BrokenExecutor):
                    self._retire_wake_pool()
                if fails >= 3:
                    self._woken(tid, [])          # (a place on the map that nobody lives in, rather than a retry forever)
                continue                          # (otherwise still dormant: asked again on the next round)
            self._woken(tid, ent)
        self.wake_t += dt
        if self.wake_t < 1.0 or not self.dormant:
            return
        trickle = getattr(self, "trickle_t", 0.0) + self.wake_t
        self.wake_t = 0.0
        p = self.s.player.pos
        near = []
        for tid in self.dormant:
            t = self.s.town_by_id.get(tid)
            if t is None:
                continue
            d = math.hypot(t["x"] - p[0], t["z"] - p[2])
            near.append((d, tid))
        near.sort()
        for d, tid in near:
            t = self.s.town_by_id[tid]
            if d < t.get("r", 40) * 1.2 + 24 or (d < WAKE_RADIUS and len(self.waking) < 3):
                self.wake(tid)                    # (teleported into a sleeping town: surveyed even past the limit)
        if trickle >= WAKE_TRICKLE and near and not self.waking:
            trickle = 0.0
            self.wake(near[0][1])
        self.trickle_t = trickle

    def shutdown(self):
        self._retire_wake_pool()

    def style_net(self, t):
        """The town's StyleNet, trained on its standing buildings the first time it is needed."""
        sn = self.styles.get(t["id"])
        if sn is not None:
            return sn
        sn = BM.StyleNet(seed=hash64(self.s.seed, "style", t["id"]) & 0xffff)
        try:
            from ..build.palettes import palette
            plan = plan_town(t, self.s.seed)
            ents = {e["key"]: e for e in self.buildings.get(t["id"], [])}
            samples = []
            for i, pl in enumerate(plan["plots"]):
                spec = pl.get("spec") or {}
                if spec.get("kind") not in ("house", "shop", "workshop", "tavern", "manor", "shack", "farmhouse", "cafe", "noodle",
                                            "konbini", "lodge", "clinic", "school", "library", "bank", "guildhall"):
                    continue
                pal = palette(spec.get("culture", "hearth"), spec.get("tier", 1), spec.get("variant", 0), spec.get("tech", 0.5))
                e = ents.get("%s:%d" % (t["id"], i)) or {}
                tgt = BM.style_target(dict(spec, floors=e.get("floors", 1)), None, pal)
                dist = pl.get("district") or "residential"
                dist = "commercial" if dist == "plaza" else dist
                samples.append((BM.style_input(spec.get("culture", "hearth"), dist, spec.get("tier", 1)), tgt))
            sn.train(samples, epochs=25, seed=hash64(self.s.seed, "styletrain", t["id"]) & 0xffff)
        except Exception as ex:                                     # a town without a plan keeps an untrained eye
            print("style net for %s: %s" % (t["id"], ex))
        self.styles[t["id"]] = sn
        return sn

    def _town_needs(self, t, st):
        have = {e.get("store") for e in self.buildings.get(t["id"], []) if e.get("store")}
        planner = TownPlanner(t, self.s.seed)
        missing = [store for store in planner.demand() if store not in have and not STORES[store].get("mega")]
        people = self.s.npcs.by_town.get(t["id"], []) if hasattr(self.s, "npcs") else []
        idx = self.s.npcs.index if hasattr(self.s, "npcs") else {}
        homeless = st.get("homeless", 0) + sum(1 for nid in people if idx.get(nid, {}).get("alive") and not idx[nid].get("home")
                                               and idx[nid].get("age", 0) >= 16)
        return missing, have, max(1, len(people)), homeless

    def _maybe_start_project(self, t, st):
        if st["projects"] or st["dev"] < 60 + 25 * st["level"]:
            return
        lots = [e for e in self.buildings.get(t["id"], []) if e["status"] == "lot"]
        missing, have, people, homeless = self._town_needs(t, st)
        built = [e for e in self.buildings.get(t["id"], []) if e["status"] == "built" and e.get("door")]
        allowed = set()
        if lots:
            allowed.add("house")
            if missing:
                allowed.add("store")
                if any(STORES[m]["kind"] == "workshop" for m in missing):
                    allowed.add("workshop")
                if any(m in BM.CIVIC for m in missing):
                    allowed.add("civic")
        if built and self._near_player(t, 160):
            allowed.add("addition")                       # improving what stands is done where someone can see it
        if not allowed:
            return
        f = BM.town_features(t, st, people, homeless, missing, len(have))
        choice, kidx, scores = self.planner.choose(f, self.rng, allowed)
        if choice is None:
            return
        reason = "planner %s (%s)" % (choice, ", ".join("%s %.2f" % (k, v) for k, v in zip(BM.KIND_OPTIONS, scores)))
        if choice == "addition":
            return self._start_addition(t, st, built, f, kidx, reason)
        store = None
        kind = "house"
        if choice in ("store", "workshop", "civic"):
            pool = [m for m in missing if (choice == "workshop" and STORES[m]["kind"] == "workshop") or
                    (choice == "civic" and m in BM.CIVIC) or (choice == "store" and STORES[m]["kind"] != "workshop" and m not in BM.CIVIC)]
            store = (pool or missing)[0]
            kind = STORES[store]["kind"]
        info = STORES.get(store) if store else None
        # the lot: commercial streets for stores, residential ones for homes, nearest the centre first
        pref = ("commercial", "civic") if store else ("residential", "poor", "rich")
        lot = min(lots, key=lambda e: (0 if e.get("district") in pref else 1,
                                       math.hypot((e["x0"] + e["x1"]) / 2 - t["x"], (e["z0"] + e["z1"]) / 2 - t["z"])))
        w = max(7, min(12, lot["x1"] - lot["x0"] - 1 if lot["rot"] in (0, 2) else lot["z1"] - lot["z0"] - 1))
        dd = max(7, min(11, (lot["z1"] - lot["z0"] + 1 if lot["rot"] in (0, 2) else lot["x1"] - lot["x0"] + 1) - 3))
        # what the purse allows: the district's tier, lowered when the town is poor
        tier = int(lot.get("tier", 1))
        if t.get("wealth", 0.4) < 0.3 or st.get("treasury", 0) < 300:
            tier = max(0, tier - 1)
        spec = {"kind": kind, "culture": t["culture"], "tier": tier, "tech": t.get("tech", 0.4), "w": w, "d": dd,
                "seed": self.rng.randint(0, 10 ** 8), "variant": self.rng.randint(0, 99), "residents": 2,
                "stations": list(info["stations"]) if info else None, "name": info["label"] if info else None, "gen": 2}
        if t.get("era") not in (None, "mixed"):
            spec["era"] = t["era"]                        # (a world set in one age builds in its style)
        if store:
            spec["store_id"] = store
        afford = sum(st["stock"].get(r, 0) for r in ("wood", "stone", "goods", "ore", "cloth")) + st.get("treasury", 0) / 20.0
        dist = lot.get("district") or "residential"
        spec, rep = BM.design(spec, self.rng, critic=self.aest, style=self.style_net(t), district=dist, afford=afford, tries=6)
        st["dev"] -= 60 + 25 * st["level"]
        st["level"] += 1
        proj = {"key": lot["key"], "spec": spec, "progress": 0, "started": self.s.clock.t, "builders": [], "store": store,
                "kind": kind, "plan": choice, "kidx": kidx, "f": [round(v, 4) for v in f], "reason": reason, "design": rep[:3],
                "homeless0": homeless, "subst": {}, "wait": None, "ahead": [], "claims": {}, "order": "storey"}
        st["projects"].append(proj)
        lot["status"] = "construction"
        lot["kind"] = kind
        lot["store"] = store
        self._sync_override(t["id"], proj, lot)
        self._log(t, "%s: start %s - %s; design %s" % (t["name"], (info["label"] if info else kind), reason,
                                                       rep[0] if rep else "-"))
        st["history"].append({"t": self.s.clock.t, "text": "Work began on a new %s" % (info["label"].lower() if info else kind)})
        if hasattr(self.s, "npcs"):
            self.s.npcs.broadcast_project(t["id"], proj, lot)

    def _near_player(self, t, d):
        p = self.s.player.pos
        return math.hypot(t["x"] - p[0], t["z"] - p[2]) < d + t.get("r", 40)

    def _log(self, t, text):
        self.build_log.append({"t": round(self.s.clock.t, 1), "town": t["id"], "text": text})
        if len(self.build_log) > 80:
            self.build_log = self.build_log[-80:]

    def _start_addition(self, t, st, built, f, kidx, reason):
        """Improve a standing building: a lamp by the door, a bench, flowers under the windows (its own front yard)."""
        plan = plan_town(t, self.s.seed)
        streets = plan["streets"]
        occupied = set()
        for e in self.buildings.get(t["id"], []):
            for x in range(e["x0"], e["x1"] + 1):
                for z in range(e["z0"], e["z1"] + 1):
                    occupied.add((x, z))
        cands = [e for e in built if not e.get("improved") and e.get("kind") in ("house", "shop", "cafe", "tavern", "manor", "noodle")]
        self.rng.shuffle(cands)
        for e in cands[:6]:
            parts = BM.addition_parts(e, t["culture"], e.get("tier", 1), self.rng, streets, occupied)
            # only into empty air standing on something solid, never on anyone's way to a door
            w = self.s.world
            ok = []
            for (x, y, z, bid, meta) in parts:
                cur = w.get(x, y, z)
                below = w.get(x, y - 1, z)
                if cur == 0 and below and B.SOLID[below] and (x, z) != (e["outside"][0], e["outside"][2]):
                    ok.append((x, y, z, bid, meta))
            if not ok:
                continue
            proj = {"key": e["key"] + ":add%d" % self.rng.randint(0, 9999), "addition": e["key"], "blocks": ok, "progress": 0,
                    "started": self.s.clock.t, "builders": [], "store": None, "kind": "addition", "plan": "addition", "kidx": kidx,
                    "f": [round(v, 4) for v in f], "reason": reason, "subst": {}, "wait": None, "ahead": [], "claims": {}}
            st["dev"] -= 30 + 10 * st["level"]
            st["projects"].append(proj)
            self._log(t, "%s: improve %s - %s" % (t["name"], e.get("name") or e.get("kind"), reason))
            if hasattr(self.s, "npcs"):
                self.s.npcs.broadcast_project(t["id"], proj, e)
            return proj
        return None

    def edge_lots(self, tid, want=3):
        """The town council sells building land: free rectangles inside the town's flattened area, off the streets."""
        t = self.town(tid)
        if not t:
            return []
        lst = self.buildings.setdefault(tid, [])
        have = [e for e in lst if e.get("edge") and e["status"] == "lot"]
        if len(have) >= want:
            return have
        plan = plan_town(t, self.s.seed)
        y, R, cx, cz = plan["y"], plan["R"], plan["cx"], plan["cz"]
        streets = plan["streets"]
        rng = random.Random(hash64(self.s.seed, "edgelots", tid, len(lst)))
        out = list(have)
        W, D = 13, 14
        tries = 0
        for ring in (0.62, 0.72, 0.82, 0.9, 0.97):
            for k in range(40):
                if len(out) >= want:
                    break
                tries += 1
                ang = rng.uniform(0, math.tau)
                mx, mz = int(cx + math.cos(ang) * R * ring), int(cz + math.sin(ang) * R * ring)
                # face the town centre
                dx, dz = cx - mx, cz - mz
                rot = (2 if dz > 0 else 0) if abs(dz) >= abs(dx) else (3 if dx > 0 else 1)
                fw, fd = (W, D) if rot in (0, 2) else (D, W)
                x0, z0 = mx - fw // 2, mz - fd // 2
                x1, z1 = x0 + fw - 1, z0 + fd - 1
                if any(not (e["x1"] + 1 < x0 or e["x0"] - 1 > x1 or e["z1"] + 1 < z0 or e["z0"] - 1 > z1) for e in lst):
                    continue
                if any((x, z) in streets for x in range(x0, x1 + 1, 2) for z in range(z0, z1 + 1, 2)):
                    continue
                hs = [self.s.wm.column(x, z)[0] for x, z in ((x0, z0), (x1, z0), (x0, z1), (x1, z1), (mx, mz))]
                if max(abs(h - y) for h in hs) > 2:
                    continue
                # a path to the nearest street in front of the door must exist
                near_street = min(((sx - mx) ** 2 + (sz - mz) ** 2 for (sx, sz) in list(streets)[::7]), default=10 ** 9)
                if near_street > (R * 0.5) ** 2:
                    continue
                key = "%s:e%d" % (tid, sum(1 for e in lst if e.get("edge")))
                e = {"key": key, "kind": "lot", "store": None, "label": None, "name": None, "district": "residential", "tier": 2,
                     "rot": rot, "x0": x0, "z0": z0, "x1": x1, "z1": z1, "y": y, "owner_family": None, "status": "lot", "owner": None,
                     "residents": [], "anchors": [], "rooms": [], "beauty": 0.0, "value": 60.0 + 4.0 * (1.0 - ring) * 100, "edge": True}
                lst.append(e)
                self.by_key[key] = e
                for gx in range(x0 // 32, x1 // 32 + 1):
                    for gz in range(z0 // 32, z1 // 32 + 1):
                        self.grid.setdefault((gx, gz), []).append(key)
                out.append(e)
        return out

    def commission(self, tid, key, owner, tier=1, style=None):
        """A buyer pays for a lot and a house: the town's builders raise it (NPC architects design it)."""
        t = self.town(tid)
        st = self.state.get(tid)
        lot = self.by_key.get(key)
        if not t or not st or not lot or lot["status"] not in ("lot", "ruin") or lot.get("kind") in ("mega", "plaza", "graveyard"):
            return None
        w = max(7, min(12, lot["x1"] - lot["x0"] - 1 if lot["rot"] in (0, 2) else lot["z1"] - lot["z0"] - 1))
        dd = max(7, min(11, (lot["z1"] - lot["z0"] + 1 if lot["rot"] in (0, 2) else lot["x1"] - lot["x0"] + 1) - 3))
        bkind = "manor" if tier >= 3 and w >= 11 else "house"
        spec = {"kind": bkind, "culture": t["culture"], "tier": max(1, min(4, int(tier) + 1)), "tech": t.get("tech", 0.4), "w": w,
                "d": dd, "seed": self.rng.randint(0, 10 ** 8), "variant": self.rng.randint(0, 99), "residents": 2, "stations": None,
                "name": None, "gen": 2}
        if t.get("era") not in (None, "mixed"):
            spec["era"] = t["era"]
        if style:
            spec["style"] = style
        if self.aest:
            spec, sc = self.aest.design(spec, self.rng, tries=8)
        proj = {"key": lot["key"], "spec": spec, "progress": 0, "started": self.s.clock.t, "builders": [], "store": None,
                "kind": bkind, "owner": owner, "order": "storey"}
        st["projects"].insert(0, proj)
        lot["status"] = "construction"
        lot["kind"] = bkind
        lot["store"] = None
        lot["owner"] = owner
        self._sync_override(tid, proj, lot)
        st["history"].append({"t": self.s.clock.t, "text": "Builders began a house commissioned by %s" % (
            self.s.player.name if owner == self.s.player.id else owner)})
        if hasattr(self.s, "npcs"):
            self.s.npcs.broadcast_project(tid, proj, lot)
        return proj

    def _needs(self, t, st):
        have = {e.get("store") for e in self.buildings.get(t["id"], []) if e.get("store")}
        planner = TownPlanner(t, self.s.seed)
        for store in planner.demand():
            if store not in have and not STORES[store].get("mega"):
                return ("shop", store)
        homeless = st.get("homeless", 0)
        if homeless > 0 or self.rng.random() < 0.5:
            return ("house", None)
        return None

    def _sync_override(self, tid, proj, lot):
        st = self.state[tid]
        plot = {"x0": lot["x0"], "z0": lot["z0"], "x1": lot["x1"], "z1": lot["z1"], "rot": lot["rot"], "spec": proj["spec"]}
        # lots keep their original footprint; the blueprint footprint is placed inside with a front setback
        bw, bd = proj["spec"]["w"], proj["spec"]["d"]
        fw, fd = (bw, bd) if lot["rot"] in (0, 2) else (bd, bw)
        rot = lot["rot"]
        sb = 2
        if rot == 0:
            ox, oz = lot["x0"] + (lot["x1"] - lot["x0"] + 1 - fw) // 2, lot["z0"] + sb
        elif rot == 2:
            ox, oz = lot["x0"] + (lot["x1"] - lot["x0"] + 1 - fw) // 2, lot["z1"] - sb - fd + 1
        elif rot == 1:
            ox, oz = lot["x1"] - sb - fw + 1, lot["z0"] + (lot["z1"] - lot["z0"] + 1 - fd) // 2
        else:
            ox, oz = lot["x0"] + sb, lot["z0"] + (lot["z1"] - lot["z0"] + 1 - fd) // 2
        plot.update({"x0": ox, "z0": oz, "x1": ox + fw - 1, "z1": oz + fd - 1})
        proj["plot"] = plot
        if lot.get("edge"):
            # a lot the town sold at its edge: not part of the original plan
            st["overrides"][proj["key"]] = {"new": True, "plot": {"spec": proj["spec"], "progress": proj["progress"], "x0": plot["x0"],
                                                                  "z0": plot["z0"], "x1": plot["x1"], "z1": plot["z1"], "rot": rot,
                                                                  "kind": proj["kind"]}}
        else:
            st["overrides"][proj["key"]] = {"spec": proj["spec"], "progress": proj["progress"], "x0": plot["x0"], "z0": plot["z0"],
                                            "x1": plot["x1"], "z1": plot["z1"], "rot": rot, "kind": proj["kind"]}
        self._sync_progress(tid, proj)                 # (the order its progress counts in, and its substitutes)
        self.s.world.town_overrides[tid] = st["overrides"]

    def project_blueprint(self, proj):
        # cached beside the project, never inside it: the project is saved with the town, a Blueprint can't be
        # (storing it there made every save of a town with a building under way fail)
        proj.pop("_bp", None)
        cache = self.__dict__.setdefault("_bp_cache", {})
        key = (proj.get("key"), proj.get("kind"), (proj.get("plot") or {}).get("x0"), (proj.get("plot") or {}).get("z0"),
               (proj.get("plot") or {}).get("rot"), proj.get("started"))
        bp = cache.get(key)
        if bp is None:
            bp = plot_blueprint(proj["plot"])
            cache[key] = bp
            if len(cache) > 64:
                cache.pop(next(iter(cache)))
        return bp

    def project_order(self, proj):
        if proj.get("kind") == "addition":
            return [tuple(b_) for b_ in proj["blocks"]], None
        bp = self.project_blueprint(proj)
        return bp.ordered(self.order_of(proj)), bp

    @staticmethod
    def order_of(proj):
        """The construction order a project's progress counts in: the one it began with ("storey" since generation-2
        builders raise buildings storey by storey; "phase" for a project saved before that, whose progress is a prefix
        of the phase order - every version since writes "ahead" whenever a block is laid, so one that has got somewhere
        without it began in the phase order)."""
        o = proj.get("order")
        if o in ("storey", "phase"):
            return o
        return "phase" if int(proj.get("progress") or 0) > 0 and "ahead" not in proj else "storey"

    def patience(self, proj):
        """How long (clock seconds) the crew waits for a missing material before using another: their persona decides."""
        base = 150.0
        mul = []
        if hasattr(self.s, "npcs"):
            for nid in list((proj.get("claims") or {}).keys())[:6]:
                n = self.s.npcs.active.get(nid)
                if n is not None:
                    t = n.tags
                    mul.append(1.0 + t.get("patient", 0) * 0.8 + t.get("stubborn", 0) * 0.5 - t.get("impulsive", 0) * 0.6
                               - t.get("practical", 0) * 0.3)
        return base * (sum(mul) / len(mul) if mul else 1.0)

    def _materials(self, tid, proj, bid, culture):
        """The block to lay for `bid` given the stock: (block, cost res) - after substitutions; (None, res) when the crew
        must wait.  Every missing material has a wait of its own (two short at once don't restart each other's); one
        missing longer than the crew's patience is replaced for the rest of the building - and a substitute that runs out
        in its turn gets a substitute of its own (substitutes are followed to the end, see blueprint.substitutes)."""
        st = self.state[tid]
        bid = substituted(bid, proj.get("subst"))
        res = BM.material_of(bid)
        if res is None or st["stock"].get(res, 0.0) >= BM.UNIT:
            if proj.get("waits"):
                proj["waits"].pop(res, None)
            if (proj.get("wait") or {}).get("res") == res:
                proj["wait"] = None
            return bid, res
        now = self.s.clock.t
        waits = proj.setdefault("waits", {})
        since = waits.get(res)
        if since is None:
            old = proj.get("wait") or {}           # (a project saved with the single wait of older versions goes on from it)
            since = waits[res] = old["since"] if old.get("res") == res and old.get("since") is not None else now
        proj["wait"] = {"res": res, "since": since, "bid": bid}      # (what they wait for: the debug view, the builder's words)
        if now - since < self.patience(proj):
            return None, res
        alt = BM.substitute(bid, culture, lambda r: r is None or st["stock"].get(r, 0.0) >= BM.UNIT * 4)
        if alt is None or alt == bid:
            return None, res
        self._record_subst(proj, bid, alt)
        proj["wait"] = None                         # (the material's own wait goes on while it is short: its other blocks
        t = self.town(tid)                          # are replaced at once)
        self._log(t, "%s: out of %s for %s - using %s instead" % (t["name"], res, B.BLOCKS[bid]["name"],
                                                                B.BLOCKS[alt]["name"] if alt else "nothing"))
        st["history"].append({"t": now, "text": "The builders ran out of %s and made do with %s" % (
            res, B.BLOCKS[alt]["label"].lower() if alt else "a bare floor")})
        return alt, BM.material_of(alt)

    @staticmethod
    def _record_subst(proj, cur, alt):
        """From now on `alt` goes where `cur` would (cur: what the design wants after the substitutes so far).  When the
        crew had earlier replaced `alt` itself by `cur` (that material is back, this one is short), the older choice is
        undone - so the substitutes never run round in a circle - but what was laid under it still counts as built
        (proj['subst_was']: {str(block): [blocks laid in its place under an earlier choice]}, see _accepted)."""
        subst = proj.setdefault("subst", {})
        chain = substitutes(alt, subst)
        if cur in chain:
            k = chain.index(cur)
            if k > 0:
                a = str(chain[k - 1])
                old = subst.pop(a, None)
                if old is not None:
                    was = proj.setdefault("subst_was", {}).setdefault(a, [])
                    for b in chain[k:]:
                        if b not in was and str(b) != a:
                            was.append(b)
        subst[str(cur)] = alt

    @staticmethod
    def _accepted(bid, proj):
        """The blocks that count as built where the design wants `bid`: the block itself, the crew's substitutes for it
        now, and what was laid in their place under an earlier choice since undone (see _record_subst)."""
        out = substitutes(bid, proj.get("subst"))
        was = proj.get("subst_was")
        if was:
            for e in list(out):
                for b in was.get(str(e)) or ():
                    b = int(b)
                    if b not in out:
                        out.append(b)
        return out

    def place_index(self, tid, proj, i, place=True):
        """Lay block i of the project's construction order (materials permitting).  Returns the placed (x, y, z, bid),
        False when it must wait for materials (or for someone to step out of the way), or None when there is nothing
        (left) to do at i.  A cell already as designed is ticked off without a look at the stock."""
        order, bp = self.project_order(proj)
        if i < proj["progress"] or i >= len(order) or i in set(proj.get("ahead") or ()):
            return None
        t = self.town(tid)
        st = self.state[tid]
        x, yy, z, bid, meta = order[i]
        addition = proj.get("kind") == "addition"
        if addition:
            wx, wy, wz = x, yy, z
        else:
            plot = proj["plot"]
            y = proj.get("y")
            if y is None:
                y = proj["y"] = plan_town(t, self.s.seed)["y"]
            rx, rz = rotate_xz(x, z, bp.w, bp.d, plot["rot"])
            wx, wy, wz = plot["x0"] + rx, y + yy, plot["z0"] + rz
        w = self.s.world
        placed = None
        cur = w.get(wx, wy, wz) if place else None
        if cur is not None and self._as_designed(proj, bid, meta, cur, w.get_meta(wx, wy, wz)):
            # already as the design wants it (air to clear, the block itself or the crew's substitute for it): ticked off -
            # nothing is charged, nothing substituted, nothing torn out
            lay = cur
            td = self._bp_tile(proj, bp, x, yy, z, cur, bid) if cur else None
            if td is not None and w.get_tile(wx, wy, wz) is None:
                w.update_tile(wx, wy, wz, td)            # (browsers hear of it: a sign shows its words at once)
        else:
            lay, res = self._materials(tid, proj, bid, t["culture"]) if bid else (0, None)
            if lay is None:
                return False
            rmeta = meta if addition else (rotate_meta(lay, meta, plot["rot"]) if lay else 0)
            if place and cur is not None:
                if lay and B.SOLID[lay]:
                    if self._body_in(wx, wy, wz):
                        return False                     # someone is standing there: wait for them to move
                    if hasattr(self.s, "npcs"):
                        cells, _ = self.project_cells(tid, proj)
                        self.s.npcs.move_dead_from(wx, wy, wz, cells)    # (a body lying there is not walled in)
                    if not addition:
                        self._seal_check(tid, proj, i)
                # the block with what the design keeps in it (a sign's words, a chest...), as the chunk generator writes it
                td = self._bp_tile(proj, bp, x, yy, z, lay, bid) if lay else None
                if td is not None:
                    w.set(wx, wy, wz, lay, rmeta, ("construction", tid), tile=td)
                else:
                    w.set(wx, wy, wz, lay, rmeta, ("construction", tid))
                placed = (wx, wy, wz, lay)
            elif place and cur is None and addition and lay:
                # nobody has its chunk loaded (and an improvement has no plot the chunk generator knows): it goes in
                # when the chunk is next loaded (apply_constructions)
                st.setdefault("later", []).append([wx, wy, wz, lay, rmeta])
            if res:
                st["stock"][res] = max(0.0, st["stock"].get(res, 0.0) - BM.UNIT)
        ahead = set(proj.get("ahead") or ())
        ahead.add(i)
        p = proj["progress"]
        while p in ahead:
            ahead.discard(p)
            p += 1
        proj["progress"] = p
        proj["ahead"] = sorted(ahead)
        self._sync_progress(tid, proj)
        if proj["progress"] >= len(order):
            self._complete(tid, proj)
        return placed or (wx, wy, wz, lay)

    def _as_designed(self, proj, bid, meta, cur, cur_meta):
        """Is block `cur` (with meta) what the design wants for `bid` - the block itself or one of the crew's substitutes
        for it, the right way round?"""
        if not bid:
            return cur == 0
        if cur not in self._accepted(bid, proj):
            return False
        if not cur or proj.get("kind") == "addition":
            return True
        return cur_meta == rotate_meta(cur, meta, proj["plot"]["rot"])

    @staticmethod
    def _bp_tile(proj, bp, x, yy, z, lay=None, bid=None):
        """The tile the design keeps at blueprint cell (x, yy, z) - a sign's words, a chest - for the world (as
        terrain._stamp writes it for a building generated with its chunk): a copy of its own, with the plot - or None
        (nothing kept there, an improvement, or a substitute laid where the design wanted the block that keeps it)."""
        if bp is None or proj.get("kind") == "addition":
            return None
        if lay is not None and bid is not None and lay != bid:
            return None
        td = bp.tiles.get((x, yy, z))
        if not td:
            return None
        td = json.loads(json.dumps(td))
        td["plot"] = proj.get("key")
        return td

    def _body_in(self, x, y, z):
        """Is anyone - a living townsperson or the player - standing in block (x, y, z)?  (The dead are moved aside.)"""
        if hasattr(self.s, "npcs") and self.s.npcs.occupies(x, y, z, living=True):
            return True
        p = self.s.player.pos
        return abs(p[0] - (x + 0.5)) < 0.8 and abs(p[2] - (z + 0.5)) < 0.8 and p[1] - 0.1 < y + 1 and p[1] + 1.8 > y

    def _unstick_front(self, proj):
        """The first block not laid yet holds up the whole building (progress is a prefix of the order): if a crew has
        been at work and it has not moved for a while, the next few blocks may be laid any way at all (a long ladder,
        a rope and pulley) - so no site ever stalls for good."""
        now = self.s.clock.t
        front = proj.get("front")
        if not front or front[0] != proj["progress"]:
            proj["front"] = [proj["progress"], now]
            return
        if not any(now - c.get("t", now) <= self.CLAIM_TTL for c in (proj.get("claims") or {}).values()):
            front[1] = now                         # nobody at work on it now (a stale claim is no crew): nothing is held up
            return
        if now - front[1] < 150.0:
            return
        ahead = set(proj.get("ahead") or ())
        h = proj.setdefault("hard", {})
        i, n = proj["progress"], 0
        order, _ = self.project_order(proj)
        while i < len(order) and n < 4:
            if i not in ahead:
                h[str(i)] = max(int(h.get(str(i), 0)), BM.HARD_ANY)
                n += 1
            i += 1
        front[1] = now

    def _sync_progress(self, tid, proj):
        """Construction progress (and the materials substituted, and the order the progress counts in) go to the chunk
        generator, so chunks generated or loaded later show the building as far as it has got - with what it was really
        built from."""
        st = self.state[tid]
        if proj["key"] in (st.get("overrides") or {}):
            ov = st["overrides"][proj["key"]]
            tgt = ov["plot"] if ov.get("new") else ov
            tgt["progress"] = proj["progress"]
            if proj.get("subst"):
                tgt["subst"] = dict(proj["subst"])
            if proj.get("kind") != "addition":
                tgt["order"] = self.order_of(proj)

    CLAIM_TTL = 120.0                    # clock seconds a claim stays a builder's without their getting on with it

    def claim_slice(self, tid, proj, npc_id):
        """The next stretch of work nobody has claimed (in construction order): a builder's share of the crew's work."""
        order, _ = self.project_order(proj)
        claims = proj.setdefault("claims", {})
        now = self.s.clock.t
        for nid in list(claims.keys()):
            if now - claims[nid].get("t", now) > self.CLAIM_TTL and nid != npc_id:
                del claims[nid]                      # a builder who wandered off: their share is free again
        if npc_id in claims:
            c = claims[npc_id]
            c["t"] = now
            return c
        taken = set()
        for c in claims.values():
            taken.update(range(c["a"], c["b"]))
        ahead = set(proj.get("ahead") or ())
        a = proj["progress"]
        while a < len(order) and (a in taken or a in ahead):
            a += 1
        if a >= len(order):
            return None
        bnd = a
        while bnd < len(order) and bnd - a < BM.SLICE and bnd not in taken:
            bnd += 1
        c = {"a": a, "b": bnd, "t": now}
        claims[npc_id] = c
        return c

    def release_slice(self, proj, npc_id):
        (proj.get("claims") or {}).pop(npc_id, None)

    def renew_claim(self, proj, npc_id):
        """A builder got on with their stretch (laid a block, put up scaffolding, brought materials): their claim is
        fresh again - nobody else is handed it while they work it."""
        c = (proj.get("claims") or {}).get(npc_id)
        if c is not None:
            c["t"] = self.s.clock.t

    # ------------------------------------------------------------------ what builders need to know about a site
    def world_cell(self, tid, proj, i):
        """World cell of block i of the project's order (None past the end)."""
        order, bp = self.project_order(proj)
        if i >= len(order):
            return None
        x, yy, z, bid, meta = order[i]
        if proj.get("kind") == "addition":
            return (x, yy, z)
        plot = proj["plot"]
        y = proj.get("y")
        if y is None:
            y = proj["y"] = plan_town(self.town(tid), self.s.seed)["y"]
        rx, rz = rotate_xz(x, z, bp.w, bp.d, plot["rot"])
        return (plot["x0"] + rx, y + yy, plot["z0"] + rz)

    def satisfied(self, tid, proj, i):
        """Is block i of the order already as the design wants it (a cell to clear that is empty anyway, a block that
        is already there)?  Nothing to do there: it is ticked off without anyone spending time on it."""
        order, bp = self.project_order(proj)
        if i >= len(order):
            return False
        bid, meta = order[i][3], order[i][4]
        c = self.world_cell(tid, proj, i)
        cur = self.s.world.get(*c)
        if cur is None:
            return False
        return self._as_designed(proj, bid, meta, cur, self.s.world.get_meta(*c))

    def open_indices(self, proj, a, b):
        ahead = set(proj.get("ahead") or ())
        return [i for i in range(max(a, proj["progress"]), b) if i not in ahead]

    def needs_material(self, proj, i):
        order, _ = self.project_order(proj)
        return i < len(order) and BM.material_of(order[i][3]) is not None

    def project_cells(self, tid, proj):
        """Feet cells nobody should stand in while the building goes up: every solid block of its design, and the
        footprint (x, z) for the scaffolding to keep outside."""
        cache = self.__dict__.setdefault("_cells_cache", {})
        key = (tid, proj.get("key"), proj.get("kind"), proj.get("started"))
        c = cache.get(key)
        if c is None:
            order, _ = self.project_order(proj)
            cells, foot = set(), set()
            for i, (x, yy, z, bid, meta) in enumerate(order):
                if bid and B.SOLID[bid]:
                    wc = self.world_cell(tid, proj, i)
                    cells.add(wc)
                    foot.add((wc[0], wc[2]))
            c = cache[key] = (cells, foot)
            if len(cache) > 32:
                cache.pop(next(iter(cache)))
        return c

    def project_tops(self, tid, proj):
        """(x, z) -> the height of the highest solid block of the design in that column: whoever stands below it on the
        building (inside the roof, under the next storey) would have the building closed over them."""
        cache = self.__dict__.setdefault("_tops_cache", {})
        key = (tid, proj.get("key"), proj.get("kind"), proj.get("started"))
        t = cache.get(key)
        if t is None:
            cells, _ = self.project_cells(tid, proj)
            t = {}
            for (x, y, z) in cells:
                if y > t.get((x, z), -10 ** 9):
                    t[(x, z)] = y
            cache[key] = t
            if len(cache) > 32:
                cache.pop(next(iter(cache)))
        return t

    def closed_over(self, tid, proj):
        """pred(x, y, z): would someone standing in feet cell (x, y, z) be up inside the building where the rest of it
        will close over them - within its walls, on a block of the design that is no floor (the ceiling under a roof,
        the top of a wall, a cupboard), with more of the design still to come above (inside a roof going up: once it is
        finished there is no way out)?  Outside the walls - under the eaves, on the doorstep - nothing closes in."""
        plot = proj.get("plot") if proj.get("kind") != "addition" else None
        if not plot:
            return lambda x, y, z: False
        cells, _ = self.project_cells(tid, proj)
        floors = self.project_floors(tid, proj)
        tops = self.project_tops(tid, proj)
        x0, z0, x1, z1 = plot["x0"], plot["z0"], plot["x1"], plot["z1"]

        def pred(x, y, z):
            if not (x0 <= x <= x1 and z0 <= z <= z1):
                return False
            below = (x, y - 1, z)
            return below in cells and below not in floors and tops.get((x, z), -10 ** 9) > y
        return pred

    def project_design(self, tid, proj):
        """World cell -> the block the design puts there (substitutes applied when asked for), for every block of it."""
        cache = self.__dict__.setdefault("_design_cache", {})
        key = (tid, proj.get("key"), proj.get("kind"), proj.get("started"))
        d = cache.get(key)
        if d is None:
            order, _ = self.project_order(proj)
            d = cache[key] = {self.world_cell(tid, proj, i): it[3] for i, it in enumerate(order)}
            if len(cache) > 32:
                cache.pop(next(iter(cache)))
        return d

    def project_floors(self, tid, proj):
        """World cells of the design that are floors someone can get to and stand on: the ground floor, the slabs a
        staircase arrives at, and the stairs themselves - not the tops of walls, a roof, nor a ceiling slab under the
        roof that no stairs reach (an attic floor nobody can get up to without scaffolding)."""
        from ..build.blueprint import PH_FOUND, PH_FLOOR, PH_UPPER, PH_ROOF
        cache = self.__dict__.setdefault("_floors_cache", {})
        key = (tid, proj.get("key"), proj.get("kind"), proj.get("started"))
        f = cache.get(key)
        if f is None:
            f = set()
            if proj.get("kind") != "addition":
                order, bp = self.project_order(proj)
                stair_levels = set()
                for (x, yy, z), v in bp.blocks.items():
                    if v[0] and B.SHAPE[v[0]] == "stairs" and v[2] != PH_ROOF:
                        stair_levels.update((yy, yy + 1))
                for i, (x, yy, z, bid, meta) in enumerate(order):
                    v = bp.blocks.get((x, yy, z))
                    if not bid or not v:
                        continue
                    if (v[2] in (PH_FOUND, PH_FLOOR, PH_UPPER) and (yy <= 1 or yy in stair_levels)) or \
                            (B.SHAPE[bid] in ("stairs", "slab") and v[2] != PH_ROOF and (yy <= 1 or yy in stair_levels)):
                        f.add(self.world_cell(tid, proj, i))
            cache[key] = f
            if len(cache) > 32:
                cache.pop(next(iter(cache)))
        return f

    def dig_through(self, tid, proj):
        """passable(cell) for a builder's reach: a cell of the design that still holds something else (the old ground,
        rubble) is dug out anyway - the hand goes through it; their own new blocks, and everything else, do not."""
        design = self.project_design(tid, proj)
        w = self.s.world
        memo = {}

        def accepted(want):
            got = memo.get(want)
            if got is None:
                got = memo[want] = self._accepted(want, proj)
            return got

        def passable(c):
            want = design.get(c)
            if want is None:
                return False
            cur = w.get(c[0], c[1], c[2])
            if cur is None or cur == 0:
                return False
            return cur not in accepted(want)                 # (the design block or a substitute for it: their own work)
        return passable

    def depot(self, tid, proj):
        """The site's materials depot: a crate in the front yard beside the way in (put there when work begins)."""
        if proj.get("depot"):
            return tuple(proj["depot"])
        if proj.get("kind") == "addition":
            e = self.by_key.get(proj.get("addition")) or {}
            o = e.get("outside")
            proj["depot"] = list(o) if o else None
            return tuple(o) if o else None
        plot = proj["plot"]
        _, bp = self.project_order(proj)
        door = bp.meta.get("door") or (bp.w // 2, 1, 0)
        y = proj.get("y") or plan_town(self.town(tid), self.s.seed)["y"]
        rot = plot["rot"]
        # two cells out from the front wall, two to the side of the door
        for (lx, lz) in ((door[0] + 2, -2), (door[0] - 2, -2), (door[0] + 3, -1), (door[0] - 3, -1)):
            rx, rz = rotate_xz(lx, lz, bp.w, bp.d, rot)
            wx, wz = plot["x0"] + rx, plot["z0"] + rz
            w = self.s.world
            below, at = w.get(wx, y, wz), w.get(wx, y + 1, wz)
            if below and B.SOLID[below] and at == 0 and not self._body_in(wx, y + 1, wz):
                # (never into anybody standing there - the player included: the next place along)
                w.set(wx, y + 1, wz, B.bid("crate"), 0, ("construction", tid))
                proj["depot"] = [wx, y + 1, wz]
                proj["depot_block"] = True
                return (wx, y + 1, wz)
        return None

    def put_scaffold(self, tid, proj, cell):
        """A section of scaffolding (into air, or over grass and flowers, a layer of snow or fallen leaves)."""
        w = self.s.world
        x, y, z = cell
        cur = w.get(x, y, z)
        if cur is not None and (cur == 0 or (B.REPLACEABLE[cur] and not B.IS_LIQUID[cur] and B.SHAPE[cur] != "scaffold")):
            w.set(x, y, z, B.bid("scaffolding"), 0, ("construction", tid))
            proj.setdefault("scaffold", []).append([x, y, z])
            self.scaffold_columns().add((x, z))
            return True
        return False

    def scaffold_columns(self):
        """(x, z) of every column of the builders' scaffolding up in the world - on a site, or waiting to come down when
        nobody is up there any more (the path costs keep everyone but the builders off it)."""
        cols = self.__dict__.get("_scaf_cols")
        if cols is None:
            cols = set()
            for st in self.state.values():
                for proj in st.get("projects", []):
                    for c in proj.get("scaffold") or ():
                        cols.add((int(c[0]), int(c[2])))
                for rec in st.get("clearing") or ():
                    for c in rec.get("cells") or ():
                        cols.add((int(c[0]), int(c[2])))
            self._scaf_cols = cols
        return cols

    def _site_shape(self, tid, proj):
        """The building as somebody up on it meets it: "perch" - world cells of its blocks that someone up on the
        building stands on (the roof, wall tops, a ceiling no stairs reach: no floor, no furniture); "attic" - the space
        inside it over a ceiling no stairs reach, under more of the building (closed over once it is finished); "seal" -
        the indices in the order of the solid blocks round that space (the last of them laid shuts it)."""
        cache = self.__dict__.setdefault("_shape_cache", {})
        key = (tid, proj.get("key"), proj.get("kind"), proj.get("started"), self.order_of(proj))
        sh = cache.get(key)
        if sh is not None:
            return sh
        sh = {"perch": set(), "attic": set(), "seal": [], "seal_set": set()}
        if proj.get("kind") != "addition" and proj.get("plot"):
            from ..build.blueprint import PH_FOUND, PH_FLOOR, PH_UPPER
            order, bp = self.project_order(proj)
            cells, _ = self.project_cells(tid, proj)
            floors = self.project_floors(tid, proj)
            tops = self.project_tops(tid, proj)
            plot = proj["plot"]
            y0 = proj.get("y")
            if y0 is None:
                y0 = proj["y"] = plan_town(self.town(tid), self.s.seed)["y"]
            rot, ox, oz = plot["rot"], plot["x0"], plot["z0"]
            wcells = []
            for (x, yy, z, bid, meta) in order:                 # (world_cell for every block, without its lookups)
                rx, rz = rotate_xz(x, z, bp.w, bp.d, rot)
                wcells.append((ox + rx, y0 + yy, oz + rz))
            for i, (x, yy, z, bid, meta) in enumerate(order):
                c = wcells[i]
                if not bid or not B.SOLID[bid] or c in floors:
                    continue
                ph = bp.blocks[(x, yy, z)][2]
                if ph in (PH_INTERIOR, PH_FURNISH):
                    continue
                sh["perch"].add(c)
                if ph in (PH_FOUND, PH_FLOOR, PH_UPPER) and plot["x0"] <= c[0] <= plot["x1"] and plot["z0"] <= c[2] <= plot["z1"]:
                    for y in range(c[1] + 1, tops.get((c[0], c[2]), c[1])):        # over a ceiling no stairs reach
                        if (c[0], y, c[2]) in cells:
                            break
                        sh["attic"].add((c[0], y, c[2]))
            if sh["attic"]:
                round_ = set()
                for (x, y, z) in sh["attic"]:
                    for (dx, dy, dz) in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
                        nb = (x + dx, y + dy, z + dz)
                        if nb in cells:
                            round_.add(nb)
                sh["seal"] = [i for i in range(len(order)) if wcells[i] in round_]
                sh["seal_set"] = set(sh["seal"])
        cache[key] = sh
        if len(cache) > 32:
            cache.pop(next(iter(cache)))
        return sh

    def _up_on(self, tid, proj, pos):
        """Is a body with its feet at `pos` up on the building - on its roof, a wall top, in its attic - where it needs
        the scaffolding (or a hand) to get down?"""
        if proj.get("kind") == "addition" or not proj.get("plot"):
            return False
        sh = self._site_shape(tid, proj)
        fc = (int(math.floor(pos[0])), int(math.floor(pos[1] + 0.05)), int(math.floor(pos[2])))
        if fc in sh["attic"]:
            return True
        # (three blocks or more above the ground floor - a step or two up the porch is no height to be stranded at)
        return fc[1] - ((proj.get("y") or 0) + 1) >= 3 and (fc[0], fc[1] - 1, fc[2]) in sh["perch"]

    def _set_down(self, n, tid, proj, avoid=()):
        """The last resort for someone up on a building who could not climb down: set down on the ground beside it (never
        into the building, never on a scaffolding column about to come down)."""
        at = self._ground_beside(n.pos, tid, proj, avoid)
        if at is None:
            return False
        n.pos = at
        n.vel = [0.0, 0.0, 0.0]
        n.fall_start = None
        n.clinging = False
        br = self.s.npcs.brains.get(n.id) if hasattr(self.s, "npcs") else None
        if br is not None and br.current is not None:
            br.current.mover = None                  # (their way there no longer starts where they stand)
            br.current.search = None
        return True

    def _ground_beside(self, pos, tid, proj, avoid=()):
        """A standable spot on the ground beside the building for someone up on it at `pos` (feet), or None."""
        _, foot = self.project_cells(tid, proj)
        w = self.s.world
        y0 = proj.get("y")
        if y0 is None:
            return None                              # (the site's ground is not known: no guessing where it is)
        fc = (int(math.floor(pos[0])), int(math.floor(pos[1] + 0.05)), int(math.floor(pos[2])))
        best = None
        for r in range(1, 9):
            for dx in range(-r, r + 1):
                for dz in range(-r, r + 1):
                    if max(abs(dx), abs(dz)) != r or (fc[0] + dx, fc[2] + dz) in foot or (fc[0] + dx, fc[2] + dz) in avoid:
                        continue
                    c = nav.nearest_standable(w, fc[0] + dx, y0 + 1, fc[2] + dz, 0)
                    if c is not None and (c[0], c[2]) not in foot and (c[0], c[2]) not in avoid:
                        best = c
                        break
                if best:
                    break
            if best:
                break
        if best is None:
            return None
        ok = nav.node_ok(w, *best)
        return [best[0] + 0.5, (ok[0] if ok else best[1]) + 0.01, best[2] + 0.5]

    def _seal_check(self, tid, proj, i):
        """Block i is about to be laid: when it is the last of the blocks round the building's attic, nobody is shut in
        there by it - anyone still inside is set down on the ground beside the building first."""
        sh = self._site_shape(tid, proj)
        if i not in sh["seal_set"] or not hasattr(self.s, "npcs"):
            return
        ahead = set(proj.get("ahead") or ())
        p = proj["progress"]
        if any(j != i and j >= p and j not in ahead for j in sh["seal"]):
            return
        for n in list(self.s.npcs.active.values()):
            if n.alive and (int(math.floor(n.pos[0])), int(math.floor(n.pos[1] + 0.05)), int(math.floor(n.pos[2]))) in sh["attic"]:
                self._set_down(n, tid, proj)

    GRACE = 12                           # site checks (5 s apart): how long people up on a finished building have to climb
                                         # down before the scaffolding, their way down, comes down all the same

    def _clear_site(self, tid, proj):
        """The building stands: its scaffolding comes down and the depot crate goes - but never from under anybody.  While
        someone is still up on the building or the scaffolding it stays: they climb down first (the scaffolding is their
        way down); anyone still up there after a while is set down on the ground beside the building, and while the
        player is up there - on a column or on the building - it waits for them.  Sections and the crate in chunks
        nobody has loaded come down when the chunk is next loaded (apply_constructions)."""
        cells = [[int(v) for v in c] for c in (proj.get("scaffold") or ())]
        crate = [int(v) for v in proj["depot"]] if proj.get("depot_block") and proj.get("depot") else None
        proj["scaffold"] = []
        keep = {k: proj[k] for k in ("key", "kind", "started", "plot", "spec", "y", "blocks", "addition") if k in proj}
        if proj.get("kind") != "addition":
            keep["order"] = self.order_of(proj)
        rec = {"key": proj.get("key"), "cells": cells, "crate": crate, "n": 0, "proj": keep}
        lst = self.state[tid].setdefault("clearing", [])
        lst.append(rec)
        self.__dict__.pop("_scaf_cols", None)
        if self._clearing_step(tid, rec):
            lst.remove(rec)
            self.__dict__.pop("_scaf_cols", None)

    def _clearing_step(self, tid, rec):
        """One look at a finished site waiting to be cleared (see _clear_site).  True once it is clear."""
        w = self.s.world
        proj = rec["proj"]
        spans = {}
        for c in rec["cells"]:
            lo, hi = spans.get((c[0], c[2]), (c[1], c[1]))
            spans[(c[0], c[2])] = (min(lo, c[1]), max(hi, c[1]))

        def on_column(pos):
            # up a column of it (holding on, or standing on its top) - not beside its foot on the ground
            for (x, z), (lo, hi) in spans.items():
                if abs(pos[0] - (x + 0.5)) < 0.8 and abs(pos[2] - (z + 0.5)) < 0.8 and lo + 0.5 <= pos[1] <= hi + 1.6:
                    return True
            return False

        pp = self.s.player.pos
        if on_column(pp) or self._up_on(tid, proj, pp):
            return False                             # never from under the player, nor their way down (nor anyone's, then)
        up, away = [], []
        if hasattr(self.s, "npcs"):
            mgr = self.s.npcs
            for n in list(mgr.active.values()):
                if n.alive and (on_column(n.pos) or self._up_on(tid, proj, n.pos)):
                    up.append(n)
            # people gone to the background while up there come back exactly where they were: they count too (their
            # town's people - the crew - are the ones who climb it)
            for nid in mgr.by_town.get(tid, ()):
                if nid in mgr.active:
                    continue
                sm = mgr.index.get(nid)
                if sm and sm.get("alive") and sm.get("pos_valid") and sm.get("pos") and \
                        (on_column(sm["pos"]) or self._up_on(tid, proj, sm["pos"])):
                    away.append(sm)
        if up or away:
            if rec["n"] < self.GRACE and up:
                rec["n"] += 1
                return False                         # they climb down first
            for n in up:
                self._set_down(n, tid, proj, avoid=spans)       # the last resort: never left up there
            for sm in away:                          # (in the background nobody climbs: they are set down at once)
                at = self._ground_beside(sm["pos"], tid, proj, avoid=spans)
                if at is not None:
                    sm["pos"] = [round(v, 3) for v in at]
                else:
                    sm["pos_valid"] = False          # (no spot found: they come back at their usual place instead)
        rec["go"] = True                             # nobody is up there any more: down it comes, here and in chunks to come
        sc, cr = B.bid("scaffolding"), B.bid("crate")
        left = []
        for c in rec["cells"]:
            v = w.get(c[0], c[1], c[2])
            if v is None:
                left.append(c)                       # its chunk is not loaded: when it is (apply_constructions)
            elif v == sc:
                w.set(c[0], c[1], c[2], 0, 0, ("construction", None))
        if len(left) != len(rec["cells"]):
            self.__dict__.pop("_scaf_cols", None)
        rec["cells"] = left
        c = rec.get("crate")
        if c:
            v = w.get(c[0], c[1], c[2])
            if v is not None:
                if v == cr:
                    w.set(c[0], c[1], c[2], 0, 0, ("construction", None))
                rec["crate"] = None
        return not rec["cells"] and not rec.get("crate")

    def _clearings(self, tid, st):
        """Every few seconds: finished sites still waiting for their scaffolding to come down (see _clear_site)."""
        lst = st.get("clearing")
        for rec in list(lst or ()):
            if self._clearing_step(tid, rec):
                lst.remove(rec)
                self.__dict__.pop("_scaf_cols", None)

    @staticmethod
    def upgrade_cost(station, tier):
        """What raising a profession block from `tier` to the next costs the town's stock ({res: units}), or None when
        it can't be raised (crafting UPGRADES)."""
        from ..items import crafting as K
        need = K.UPGRADES.get((station, tier + 1))
        if not need or tier >= 3:
            return None
        cost = {}
        for k, n in need.items():
            res = "ore" if any(m in k for m in ("iron", "steel", "brass", "nails", "gear", "spring", "clockwork")) else \
                  "wood" if "planks" in k else "stone" if ("brick" in k or "stone" in k) else "goods"
            cost[res] = cost.get(res, 0.0) + n * 0.5
        return cost

    def upgrade_station(self, a, owner_id):
        """Raise a profession block one tier when the town has the refined materials (crafting UPGRADES)."""
        e, anchor = None, None
        tier = int(a.get("tier", 1) or 1)
        cost = self.upgrade_cost(a.get("station"), tier)
        if cost is None:
            return False
        tid = None
        for t_id, lst in self.buildings.items():
            for ent in lst:
                for an in ent.get("anchors", []):
                    if an.get("k") == "station" and list(an.get("p", [])) == list(a.get("p", [])):
                        e, anchor, tid = ent, an, t_id
                        break
                if e:
                    break
            if e:
                break
        if not e or tid is None:
            return False
        st = self.state.get(tid)
        if any(st["stock"].get(r, 0.0) < c for r, c in cost.items()):
            return False
        for r, c in cost.items():
            st["stock"][r] -= c
        anchor["tier"] = tier + 1
        a["tier"] = tier + 1
        x, y, z = [int(v) for v in anchor["p"]]
        tile = self.s.world.get_tile(x, y, z)
        if tile is not None:
            tile = dict(tile)
            tile["tier"] = tier + 1
            self.s.world.set_tile(x, y, z, tile)
        t = self.town(tid)
        st["history"].append({"t": self.s.clock.t, "text": "The %s at %s was upgraded" % (a.get("station", "").replace("_", " "), e.get("name") or "a workshop")})
        self._log(t, "%s: %s upgraded %s to tier %d" % (t["name"], owner_id, a.get("station"), tier + 1))
        return True

    def advance_project(self, tid, proj, n_blocks, place=True):
        """Builders in the background (or without a body nearby) lay n blocks in construction order, materials
        permitting; returns blocks placed in loaded chunks."""
        placed = []
        order, _ = self.project_order(proj)
        i = proj["progress"]
        done = 0
        while done < n_blocks and i < len(order) and proj in self.state[tid]["projects"]:
            r = self.place_index(tid, proj, i, place=place)
            if r is False:
                break                                   # waiting for materials
            if r:
                if place:
                    placed.append(r)
                done += 1
            i = max(i + 1, proj["progress"])
        return placed

    def _complete(self, tid, proj):
        st = self.state[tid]
        st["projects"] = [p for p in st["projects"] if p is not proj]
        t = self.town(tid)
        if proj.get("kind") == "addition":
            self._clear_site(tid, proj)
            e = self.by_key.get(proj.get("addition"))
            if e is not None:
                e["improved"] = True
                e["beauty"] = round(min(1.0, e.get("beauty", 0.4) + 0.08), 3)
            st["happiness"] = min(1.0, st.get("happiness", 0.6) + 0.01)
            self._planner_learn(proj, 0.35)
            st["history"].append({"t": self.s.clock.t, "text": "Neighbours brightened up %s" % ((e or {}).get("name") or "a house")})
            self._log(t, "%s: improvement finished" % t["name"])
            return
        lot = self.by_key.get(proj["key"])
        bp = self.project_blueprint(proj)
        plot = proj["plot"]
        y = proj.get("y", 64)
        if lot is not None:
            lot["status"] = "built"
            lot["anchors"] = [_anchor_world(a, plot["x0"], y, plot["z0"], plot["rot"], bp.w, bp.d) for a in bp.anchors]
            lot["rooms"] = []
            for r in bp.rooms:
                ax, az = rotate_xz(r["x0"], r["z0"], bp.w, bp.d, plot["rot"])
                bx, bz = rotate_xz(r["x1"], r["z1"], bp.w, bp.d, plot["rot"])
                lot["rooms"].append({"n": r["name"], "x0": plot["x0"] + min(ax, bx), "z0": plot["z0"] + min(az, bz),
                                     "x1": plot["x0"] + max(ax, bx), "z1": plot["z0"] + max(az, bz), "y": y + r["y"],
                                     "priv": r["privacy"], "unit": r.get("unit")})
            door = [a for a in lot["anchors"] if a["k"] == "door" and a.get("main")]
            if door:
                lot["door"] = door[0]["p"]
                lot["outside"] = door[0].get("o")
            lot["beds"] = bp.meta.get("beds", 0)
            lot["floors"] = bp.meta.get("floors", 1)
            lot["beauty"] = self.aest.score(bp) if self.aest else 0.5
            lot["name"] = proj["spec"].get("name") or lot.get("name")
            lot["label"] = STORES[proj["store"]]["label"] if proj.get("store") else lot.get("label")
        self._replay_later(tid, proj)           # (chunks of it saved on disk meanwhile get it when they load)
        self._clear_site(tid, proj)             # (anyone up on it climbs down first; see _clear_site)
        st["built"] += 1
        # what this building did for the town teaches the planner (a home for people who had none, a store the town
        # lacked, ...)
        if proj.get("plan") == "house":
            reward = min(1.0, bp.meta.get("beds", 0) / max(1.0, float(proj.get("homeless0", 0)))) if proj.get("homeless0") else 0.2
        elif proj.get("store"):
            reward = 0.9
        else:
            reward = 0.4
        self._planner_learn(proj, reward)
        self._log(t, "%s: finished %s (reward %.2f)" % (t["name"], (lot or {}).get("label") or proj["kind"], reward))
        if proj.get("owner") and lot is not None:
            lot["owner"] = proj["owner"]
            lot["residents"] = [proj["owner"]]
            if proj["owner"] == self.s.player.id:
                self.s.player.home = lot["key"]
                beds = [a for a in lot.get("anchors", []) if a["k"] == "bed"]
                if beds:
                    bp_ = beds[0]["p"]
                    self.s.player.spawn = [bp_[0] + 0.5, bp_[1] + 0.6, bp_[2] + 0.5]
                self.s.notify("town", "Your new house in %s is finished! Your bed there is now your respawn point." % t["name"])
        st["history"].append({"t": self.s.clock.t, "text": "A new %s was completed" % (lot.get("label") or proj["kind"]).lower()})
        proj.pop("_bp", None)
        self.__dict__.get("_bp_cache", {}).clear()
        if hasattr(self.s, "npcs"):
            self.s.npcs.on_building_complete(tid, lot)
        self._word_signs(tid, proj, lot, bp, plot, y)
        self.s.notify("town", "%s: a new %s stands complete." % (t["name"], (lot.get("label") or proj["kind"]).lower()))

    def _word_signs(self, tid, proj, lot, bp, plot, y):
        """The sign over the door of a building the town has just finished is worded by whoever keeps it: the name
        stays, and its owner adds a line of their own - through the language model when there is one (the year it
        opened until then, and without one)."""
        if lot is None:
            return
        name = (lot.get("name") or lot.get("label") or "").strip()
        if not name:
            return
        w = self.s.world
        year = self.s.clock.year
        for (x, yy, z), data in bp.tiles.items():
            if data.get("type") != "sign" or data.get("glyphs") or (data.get("text") or "").strip() != name:
                continue                                   # menus, notices and old inscriptions are left as they are
            rx, rz = rotate_xz(x, z, bp.w, bp.d, plot["rot"])
            pos = [plot["x0"] + rx, y + yy, plot["z0"] + rz]
            tile = w.get_tile(*pos)
            bid = w.get(*pos)
            if not bid or B.SHAPE[bid] != "sign" or (tile and tile.get("type") != "sign"):
                continue
            tile = dict(tile or {"type": "sign", "plot": proj.get("key")})   # (a sign laid before its words were kept)
            tile["text"] = "%s\nSince %d" % (name, year)
            w.update_tile(pos[0], pos[1], pos[2], tile)                    # the browsers see the new words at once
            if hasattr(self.s, "npcs") and lot.get("owner"):
                self.s.npcs.word_sign(lot["owner"], pos, name, (lot.get("label") or proj.get("kind") or "shop"), self.town(tid))

    def _planner_learn(self, proj, reward):
        f, k = proj.get("f"), proj.get("kidx")
        if f and k is not None:
            try:
                self.planner.learn(f, k, reward)
            except Exception:
                pass

    def apply_constructions(self, chunk):
        """A chunk arriving (from disk, or generated): the site work left for it while nobody had it loaded - scaffolding
        and a depot crate to take down, an improvement's blocks to put in (see _clear_site and place_index) - and for a
        saved chunk the construction progress made since it was saved, replayed (with the crew's substitutes, and what
        the design keeps in its blocks: a sign's words, a chest).  A building finished while this chunk lay saved on disk
        goes in too, once (st['replay'], see _replay_later).  Browsers that fetched the chunk before this ran (a chunk
        is served the moment it is read) are told of every block, and path searches forget what they knew of it."""
        self._apply_later(chunk)
        waiting = (chunk.cx, chunk.cz) in self._replay_index()
        if not chunk.touched and not waiting:
            return
        key = [chunk.cx, chunk.cz]
        here = (getattr(self.s.world, "chunks", None) or {}).get((chunk.cx, chunk.cz)) is chunk
        changed = []
        for tid, st in self.state.items():
            replay = st.get("replay")
            if waiting and replay and here:
                for rec in list(replay):
                    if key not in (rec.get("chunks") or ()):
                        continue
                    # (a chunk generated afresh has it from the town's overrides already; a project begun on the lot
                    # since replays its own progress below)
                    if chunk.touched and not any(p.get("key") == rec.get("key") for p in st.get("projects", ())):
                        changed += self._replay(chunk, rec)
                    rec["chunks"] = [k for k in rec["chunks"] if k != key]
                    if not rec["chunks"]:
                        replay.remove(rec)
                    self.__dict__.pop("_replay_at", None)
            if not chunk.touched:
                continue
            for proj in st.get("projects", []):
                changed += self._replay(chunk, proj)
        if changed:
            self._tell(chunk, changed)

    def _replay_index(self):
        """The chunks finished buildings wait to be written into (see _replay_later), {(cx, cz)} - kept until the
        records change, so a chunk arriving costs a look-up, not a walk through every town."""
        idx = self.__dict__.get("_replay_at")
        if idx is None:
            idx = {(c[0], c[1]) for st in self.state.values() for rec in st.get("replay") or () for c in rec.get("chunks") or ()}
            self.__dict__["_replay_at"] = idx
        return idx

    _SNOW = B.bid("snow_layer")

    def _replay(self, chunk, proj):
        """Lay the part of a project's progress that falls in this chunk straight into it, where it is not as built
        already.  Returns the cells changed [(lx, y, lz)]."""
        x0, z0 = chunk.cx * CS, chunk.cz * CS
        plot = proj.get("plot")
        if not plot or plot["x1"] + 20 < x0 or plot["x0"] - 20 > x0 + 15 or plot["z1"] + 20 < z0 or plot["z0"] - 20 > z0 + 15:
            return []
        y = proj.get("y")
        if y is None:
            return []
        out = []
        order, bp = self.project_order(proj)          # (in the order its progress counts in)
        subst = proj.get("subst") or {}
        for (x, yy, z, bid, meta) in order[:proj["progress"]]:
            rx, rz = rotate_xz(x, z, bp.w, bp.d, plot["rot"])
            wx, wz = plot["x0"] + rx, plot["z0"] + rz
            if x0 <= wx < x0 + CS and z0 <= wz < z0 + CS:
                lx, wy, lz = wx - x0, y + yy, wz - z0
                cur = chunk.get(lx, wy, lz)
                want = bid
                if bid:
                    if cur in self._accepted(bid, proj):
                        continue                      # laid already (as designed, or with a substitute then)
                    bid = substituted(bid, subst)
                if cur == bid:
                    continue
                chunk.set(lx, wy, lz, bid, rotate_meta(bid, meta, plot["rot"]) if bid else 0)
                td = self._bp_tile(proj, bp, x, yy, z, bid, want) if bid else None
                if td is not None:
                    chunk.set_tile(lx, wy, lz, td)
                elif cur == self._SNOW:
                    chunk.set_tile(lx, wy, lz, None)  # (what snow lying there kept of a plant it buried goes with it)
                out.append((lx, wy, lz))
        return out

    def _tell(self, chunk, cells):
        """Blocks laid straight into a chunk as it arrived (no World listeners heard them): browsers hear of them as
        edits - a browser may have fetched the chunk already - and path searches drop what they cached there."""
        w = self.s.world
        inv = getattr(w, "nav_invalidate_chunk", None)
        if inv is not None:
            inv(chunk.cx, chunk.cz)
        on = getattr(self.s, "_on_block", None)
        if on is None:
            return
        x0, z0 = chunk.cx * CS, chunk.cz * CS
        for (lx, y, lz) in cells:
            on(x0 + lx, y, z0 + lz, chunk.get(lx, y, lz), chunk.get_meta(lx, y, lz), ("construction", None))

    def _replay_later(self, tid, proj):
        """The building is finished while chunks it stands in are not loaded.  A chunk nobody saved is generated afresh
        with it (the town's overrides); one saved on disk is read back as it was saved - without the work done since -
        so the building is written into each of those once, when it is next loaded (apply_constructions)."""
        w = self.s.world
        loaded, path_of = getattr(w, "chunks", None), getattr(w, "_chunk_path", None)
        plot = proj.get("plot")
        if loaded is None or path_of is None or not plot or proj.get("y") is None:
            return
        stale = []
        for cx in range((plot["x0"] - 1) >> 4, ((plot["x1"] + 1) >> 4) + 1):
            for cz in range((plot["z0"] - 1) >> 4, ((plot["z1"] + 1) >> 4) + 1):
                if (cx, cz) in loaded:
                    continue
                path = path_of(cx, cz)
                if writer.pending(path) is not None or os.path.exists(path):
                    stale.append([cx, cz])
        if stale:
            rec = {k: proj[k] for k in ("key", "kind", "started", "plot", "spec", "y", "progress", "subst", "subst_was") if k in proj}
            rec["order"] = self.order_of(proj)
            rec = json.loads(json.dumps(rec))
            rec["chunks"] = stale
            self.state[tid].setdefault("replay", []).append(rec)
            self.__dict__.pop("_replay_at", None)

    def _apply_later(self, chunk):
        """Site work for a chunk that nobody had loaded when it was done (see apply_constructions)."""
        x0, z0 = chunk.cx * CS, chunk.cz * CS
        w = self.s.world

        def here(c):
            return x0 <= c[0] < x0 + CS and z0 <= c[2] < z0 + CS

        sc, cr = B.bid("scaffolding"), B.bid("crate")
        for tid, st in self.state.items():
            for rec in st.get("clearing") or ():
                if not rec.get("go"):
                    continue                         # still waiting for someone to climb down: _clearing_step looks first
                left = []
                for c in rec.get("cells") or ():
                    v = w.get(c[0], c[1], c[2]) if here(c) else None
                    if v is None:
                        left.append(c)
                    elif v == sc:
                        w.set(c[0], c[1], c[2], 0, 0, ("construction", None))
                if len(left) != len(rec.get("cells") or ()):
                    rec["cells"] = left
                    self.__dict__.pop("_scaf_cols", None)
                c = rec.get("crate")
                if c and here(c):
                    v = w.get(c[0], c[1], c[2])
                    if v is not None:
                        if v == cr:
                            w.set(c[0], c[1], c[2], 0, 0, ("construction", None))
                        rec["crate"] = None
            later = st.get("later")
            if later:
                left = []
                for e in later:
                    x, y, z, bid, meta = e
                    cur = w.get(x, y, z) if here(e) else None
                    if cur is None:
                        left.append(e)
                    elif cur == 0 or (B.REPLACEABLE[cur] and not B.IS_LIQUID[cur]):
                        w.set(x, y, z, bid, meta, ("construction", tid))     # (into empty air, as it was planned)
                if len(left) != len(later):
                    st["later"] = left

    # ------------------------------------------------------------------ http
    def http_get(self, path, q):
        if path == "towns":
            out = []
            for t in self.s.known_towns():
                st = self.state.get(t["id"], {})
                out.append({"id": t["id"], "name": t["name"], "type": t["type"], "culture": t["culture"], "x": t["x"], "z": t["z"],
                            "level": st.get("level"), "dev": round(st.get("dev", 0), 1), "treasury": round(st.get("treasury", 0)),
                            "projects": len(st.get("projects", [])), "happiness": st.get("happiness"),
                            "buildings": len(self.buildings.get(t["id"], []))})
            return 200, {"towns": out}, "json"
        if path == "town":
            tid = q.get("id")
            t = self.town(tid)
            if not t:
                return 404, {"error": "no town"}, "json"
            st = dict(self.state.get(tid, {}))
            st["projects"] = [{k: v for k, v in p.items() if not k.startswith("_")} for p in st.get("projects", [])]
            return 200, {"town": {k: v for k, v in t.items() if k not in ("events",)}, "state": st,
                         "buildings": [{k: v for k, v in e.items() if k != "anchors"} for e in self.buildings.get(tid, [])],
                         "lore": [self.s.hist.events[i] for i in t.get("events", [])[-12:] if 0 <= i < len(self.s.hist.events)]}, "json"
        return None
