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
from ..build.blueprint import rotate_xz, rotate_meta
from ..build.aesthetics import Aesthetics
from ..world.chunk import CS
from ..ai import nav
from ..persist import writer

RES = ["food", "wood", "stone", "ore", "cloth", "goods", "luxury", "fuel"]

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

    # ------------------------------------------------------------------ genesis
    def genesis(self, progress):
        s = self.s
        progress("Teaching the eye for beauty", 0.0)
        self.aest = Aesthetics(seed=s.seed)
        self.aest.train(seed=s.seed, n_per=2, epochs=50)
        aj = self.aest.to_json()
        towns = s.towns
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
        for t in towns:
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
        for tid, lst in self.buildings.items():
            writer.write_json(os.path.join(self.dir, "%s.json" % tid), {"buildings": lst, "state": self.state.get(tid)})

    def restore(self):
        writer.flush()                    # read back what was just saved, not an older copy
        try:
            with open(os.path.join(self.dir, "aesthetics.json"), "r", encoding="utf-8") as f:
                self.aest = Aesthetics.from_json(json.load(f))
        except (OSError, ValueError):
            self.aest = Aesthetics(seed=self.s.seed)
        for t in self.s.towns:
            path = os.path.join(self.dir, "%s.json" % t["id"])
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
            if st.get("overrides"):
                self.s.world.town_overrides[tid] = st["overrides"]
        self.s.chunk_hooks.append(self.apply_constructions)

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
        best = None
        for t in self.s.towns:
            d = math.hypot(t["x"] - x, t["z"] - z)
            if d < t["r"] * 1.1 and (best is None or d < best[0]):
                best = (d, t)
        return best[1] if best else None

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
        if not towns:
            towns = [t for t in known if not t["destroyed"]] or known
        towns.sort(key=lambda t: t["id"])
        return rng.choice(towns) if towns else None

    def spawn_point(self, town):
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
        self.timer += dt
        if self.timer < 5.0:
            return
        gdt = self.timer * self.s.clock.scale
        self.timer = 0.0
        for t in self.s.towns:
            if t["destroyed"]:
                continue
            st = self.state.get(t["id"])
            if not st:
                continue
            pop = max(1, len(self.s.npcs.by_town.get(t["id"], [])) if hasattr(self.s, "npcs") else t.get("sim_npcs", 5))
            # development from everyday work (scaled by population and happiness)
            st["dev"] += pop * 0.002 * gdt * (0.5 + st["happiness"])
            self._maybe_start_project(t, st)

    def _maybe_start_project(self, t, st):
        if st["projects"] or st["dev"] < 60 + 25 * st["level"]:
            return
        lots = [e for e in self.buildings.get(t["id"], []) if e["status"] == "lot"]
        if not lots:
            return
        need = self._needs(t, st)
        if not need:
            return
        kind, store = need
        lot = min(lots, key=lambda e: math.hypot((e["x0"] + e["x1"]) / 2 - t["x"], (e["z0"] + e["z1"]) / 2 - t["z"]))
        info = STORES.get(store) if store else None
        bkind = info["kind"] if info else kind
        w = max(7, min(12, lot["x1"] - lot["x0"] - 1 if lot["rot"] in (0, 2) else lot["z1"] - lot["z0"] - 1))
        dd = max(7, min(11, (lot["z1"] - lot["z0"] + 1 if lot["rot"] in (0, 2) else lot["x1"] - lot["x0"] + 1) - 3))
        spec = {"kind": bkind, "culture": t["culture"], "tier": lot.get("tier", 1), "tech": t.get("tech", 0.4), "w": w, "d": dd,
                "seed": self.rng.randint(0, 10 ** 8), "variant": self.rng.randint(0, 99), "residents": 2,
                "stations": list(info["stations"]) if info else None, "name": info["label"] if info else None, "gen": 2}
        if self.aest and bkind in ("house", "shop", "workshop"):
            spec, sc = self.aest.design(spec, self.rng, tries=6)
        st["dev"] -= 60 + 25 * st["level"]
        st["level"] += 1
        proj = {"key": lot["key"], "spec": spec, "progress": 0, "started": self.s.clock.t, "builders": [], "store": store,
                "kind": bkind}
        st["projects"].append(proj)
        lot["status"] = "construction"
        lot["kind"] = bkind
        lot["store"] = store
        self._sync_override(t["id"], proj, lot)
        st["history"].append({"t": self.s.clock.t, "text": "Work began on a new %s" % (info["label"].lower() if info else bkind)})
        if hasattr(self.s, "npcs"):
            self.s.npcs.broadcast_project(t["id"], proj, lot)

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
        if style:
            spec["style"] = style
        if self.aest:
            spec, sc = self.aest.design(spec, self.rng, tries=8)
        proj = {"key": lot["key"], "spec": spec, "progress": 0, "started": self.s.clock.t, "builders": [], "store": None,
                "kind": bkind, "owner": owner}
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
        self.s.world.town_overrides[tid] = st["overrides"]

    def project_blueprint(self, proj):
        # cached beside the project, never inside it: the project is saved with the town, a Blueprint can't be
        # (storing it there made every save of a town with a building under way fail)
        proj.pop("_bp", None)
        cache = self.__dict__.setdefault("_bp_cache", {})
        key = (proj.get("key"), proj.get("kind"), (proj.get("plot") or {}).get("x0"), (proj.get("plot") or {}).get("z0"),
               (proj.get("plot") or {}).get("rot"))
        bp = cache.get(key)
        if bp is None:
            bp = plot_blueprint(proj["plot"])
            cache[key] = bp
            if len(cache) > 64:
                cache.pop(next(iter(cache)))
        return bp

    def advance_project(self, tid, proj, n_blocks, place=True):
        """Builders lay n blocks in construction order; returns blocks placed in loaded chunks."""
        bp = self.project_blueprint(proj)
        order = bp.ordered()
        plot = proj["plot"]
        y = plan_town(self.town(tid), self.s.seed)["y"] if "y" not in proj else proj["y"]
        proj["y"] = y
        placed = []
        w = self.s.world
        for i in range(proj["progress"], min(len(order), proj["progress"] + n_blocks)):
            x, yy, z, bid, meta = order[i]
            rx, rz = rotate_xz(x, z, bp.w, bp.d, plot["rot"])
            wx, wy, wz = plot["x0"] + rx, y + yy, plot["z0"] + rz
            if place and w.get(wx, wy, wz) is not None:
                w.set(wx, wy, wz, bid, rotate_meta(bid, meta, plot["rot"]) if bid else 0, ("construction", tid))
                placed.append((wx, wy, wz, bid))
        proj["progress"] = min(len(order), proj["progress"] + n_blocks)
        st = self.state[tid]
        if proj["key"] in st["overrides"]:
            ov = st["overrides"][proj["key"]]
            if ov.get("new"):
                ov["plot"]["progress"] = proj["progress"]
            else:
                ov["progress"] = proj["progress"]
        if proj["progress"] >= len(order):
            self._complete(tid, proj)
        return placed

    def _complete(self, tid, proj):
        st = self.state[tid]
        st["projects"] = [p for p in st["projects"] if p is not proj]
        lot = self.by_key.get(proj["key"])
        t = self.town(tid)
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
        st["built"] += 1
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
        self.s.notify("town", "%s: a new %s stands complete." % (t["name"], (lot.get("label") or proj["kind"]).lower()))

    def apply_constructions(self, chunk):
        """A saved chunk loaded from disk may predate background construction progress: replay it."""
        if not chunk.touched:
            return
        x0, z0 = chunk.cx * CS, chunk.cz * CS
        for tid, st in self.state.items():
            for proj in st.get("projects", []):
                plot = proj.get("plot")
                if not plot or plot["x1"] + 20 < x0 or plot["x0"] - 20 > x0 + 15 or plot["z1"] + 20 < z0 or plot["z0"] - 20 > z0 + 15:
                    continue
                bp = self.project_blueprint(proj)
                y = proj.get("y")
                if y is None:
                    continue
                for (x, yy, z, bid, meta) in bp.ordered()[:proj["progress"]]:
                    rx, rz = rotate_xz(x, z, bp.w, bp.d, plot["rot"])
                    wx, wz = plot["x0"] + rx, plot["z0"] + rz
                    if x0 <= wx < x0 + CS and z0 <= wz < z0 + CS:
                        if chunk.get(wx - x0, y + yy, wz - z0) != bid:
                            chunk.set(wx - x0, y + yy, wz - z0, bid, rotate_meta(bid, meta, plot["rot"]) if bid else 0)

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
