"""Player interaction with the world.

* Using blocks: doors (double doors swing together), gates, floodgates,
  containers (stocked lazily with loot that fits the building, its kind and
  wealth), beds (sleep through the night, set the respawn point), seats,
  profession stations (owners, usage fees, tiers and upgrades), signs, graves,
  statues, bookshelves, lecterns, wells/fountains/sinks, toilets, baths, crops
  (harvest and replant), the realtor's desk (buy a house), the guard post (pay
  fines), the stock exchange terminal and the bank counter.
* Inventory transfers between inventory, the 2x2 crafting grid, the outfit and
  an open container; crafting from the grid, from the recipe book and at
  stations.
* Held items used on the world: buckets, hoes, seeds, saplings, flowers,
  instruments, purses, writing notes and books.
* Player-initiated combat: melee and ranged weapons, magazines and ammunition,
  gunshot noise that every NPC can hear.
* Fluids: water spreads up to 7 blocks from a source, falls, passes through
  opened floodgates and recedes once they close.
* Growth: crops, saplings and flowers planted in the world grow over game
  time and flowers cross-pollinate their neighbours (colour genetics).
* Party management and the admin console.
"""
import json
import math
import os
import random

from ..core.rng import hash64, clamp
from ..world import blocks as B
from ..items import items as I
from ..items import clothing as C
from ..items import crafting as K
from ..items.inventory import same_kind
from ..persist import writer
from ..life.genome import Genome, random_flower, flower_phenotype

WATER = B.bid("water")
FARMLAND = B.bid("farmland")
SAPLING = B.bid("sapling")
FLOWER = B.bid("flower")
SNOW = B.bid("snow_layer")
GRASS = B.bid("grass")
DIRT = B.bid("dirt")
SHAPE = B.SHAPE
SEAT_H = {"chair": 0.5, "pew": 0.5, "sofa": 0.45, "stool": 0.62, "bench": 0.5, "toilet": 0.72, "throne": 1.0}
DIRS = B.DIRS
WORLD_H = 128


def _maxs(item):
    return 1 if item["k"].startswith("cloth:") else I.stack_size(item["k"])


def _iname(it):
    return C.template_of(it)["name"] if it["k"].startswith("cloth:") and C.template_of(it) else I.name_of(it)


class Interact:
    def __init__(self, session):
        self.s = session
        self.rng = random.Random(hash64(session.seed, "interact"))
        self.fluid_q = []
        self.fluid_set = set()
        self.growth = {}             # "x,y,z" -> {"kind": crop/sapling/flower, "t": planted, "g": genome json, ...}
        self.grow_timer = 0.0
        self.fluid_timer = 0.0
        self.sleep_restore_scale = None
        session.world.listeners.append(self._on_block_change)

    # ================================================================== persistence
    def _growth_path(self):
        return os.path.join(self.s.dir, "growth.json")

    def save(self):
        writer.write_json(self._growth_path(), self.growth)

    def restore(self):
        writer.flush()                    # read back what was just saved, not an older copy
        try:
            with open(self._growth_path(), "r", encoding="utf-8") as f:
                self.growth = json.load(f)
        except (OSError, ValueError):
            self.growth = {}

    # ================================================================== helpers
    def _send(self, conn, msg):
        self.s.send(conn, msg)

    def _notify(self, conn, kind, text):
        self._send(conn, {"t": "notify", "kind": kind, "text": text})

    def _reach(self, x, y, z, r=6.5):
        return self.s._reach_ok(x, y, z, r)

    def _beside(self, x, y, z):
        """Standing right next to a block (beside it or diagonally, at about its level): needed to open a chest,
        work a profession block, lie in a bed or sit, drink from a well..."""
        p = self.s.player.pos
        dx = max(x - p[0], 0.0, p[0] - (x + 1))
        dz = max(z - p[2], 0.0, p[2] - (z + 1))
        return math.hypot(dx, dz) <= 1.45 and p[1] - 2.2 <= y <= p[1] + 2.6

    def _owner_name(self, owner):
        if owner in (None, ""):
            return None
        if owner == self.s.player.id:
            return "You"
        try:
            return self.s.npcs.name_of(owner)
        except Exception:
            return str(owner)

    def _rel(self, owner):
        """How the owner of something feels about the player (None when not an NPC we know)."""
        npcs = self.s.npcs
        n = npcs.active.get(owner)
        if n is not None:
            return n.mind.rel.get(self.s.player.id) or {}
        return None

    def _allowed(self, owner):
        """Friends, partners and party members let the player use their things."""
        p = self.s.player
        if owner in (None, "", p.id):
            return True
        if owner in p.party:
            return True
        r = self._rel(owner)
        if r and (r.get("like", 0) >= 0.55 or r.get("romance", 0) >= 0.4 or "partner" in r.get("tags", [])):
            return True
        return False

    def _anchor_at(self, x, y, z, kind=None):
        e = self.s.townreg.building_at(x, z)
        if not e:
            return None, None
        for a in e.get("anchors", []):
            if a["p"] == [x, y, z] and (kind is None or a["k"] == kind):
                return e, a
        return e, None

    def _building_owner(self, e):
        if not e:
            return None
        if e.get("owner"):
            return e["owner"]
        res = e.get("residents") or []
        return res[0] if res else None

    # ================================================================== world block listener (fluids)
    def _on_block_change(self, x, y, z, bid, meta, cause):
        # queue this cell and its neighbours if water may need to move - never for the weather: still water freezing
        # over and thawing, snow lying and melting move no water (and woken, the generated falls and river steps, which
        # are not at rest under these rules, would pour out over the land and the ice)
        if cause and cause[0] == "weather":
            return
        world = self.s.world
        cells = [(x, y, z), (x + 1, y, z), (x - 1, y, z), (x, y, z + 1), (x, y, z - 1), (x, y + 1, z), (x, y - 1, z)]
        if bid == WATER or SHAPE[bid] == "floodgate" or any(world.get(*c) == WATER for c in cells[1:]):
            for c in cells:
                self._queue_fluid(c)
                if SHAPE[bid] == "floodgate":
                    # the far side of a gate
                    for dx, dz in DIRS:
                        self._queue_fluid((x + dx * 2, y, z + dz * 2))

    def _queue_fluid(self, c):
        if c not in self.fluid_set and 0 < c[1] < WORLD_H:
            self.fluid_set.add(c)
            self.fluid_q.append(c)

    def _water_level(self, x, y, z):
        w = self.s.world
        if w.get(x, y, z) == WATER:
            return w.get_meta(x, y, z) & 7
        return None

    def _gate_open(self, bid, meta):
        return SHAPE[bid] == "floodgate" and bool(meta & 4)

    def _free_for_water(self, bid):
        return bid == 0 or (bid is not None and bid != WATER and B.REPLACEABLE[bid] and not B.SOLID[bid] and not B.IS_LIQUID[bid])

    def _fluid_step(self, budget=96):
        w = self.s.world
        n = 0
        while self.fluid_q and n < budget:
            x, y, z = self.fluid_q.pop(0)
            self.fluid_set.discard((x, y, z))
            n += 1
            bid = w.get(x, y, z)
            if bid is None:
                continue
            if bid != WATER:
                continue
            lvl = w.get_meta(x, y, z) & 7
            if lvl > 0 and not self._supported(x, y, z, lvl):
                w.set(x, y, z, 0, 0, ("fluid", None))
                for dx, dy, dz in ((1, 0, 0), (-1, 0, 0), (0, 0, 1), (0, 0, -1), (0, -1, 0)):
                    self._queue_fluid((x + dx, y + dy, z + dz))
                for dx, dz in DIRS:  # cells fed through a gate
                    self._queue_fluid((x + dx * 2, y, z + dz * 2))
                continue
            below = w.get(x, y - 1, z)
            if below is not None and self._free_for_water(below):
                w.set(x, y - 1, z, WATER, 1, ("fluid", None))
                self._queue_fluid((x, y - 1, z))
                continue
            if below == WATER and lvl > 0:
                continue  # falling water does not spread sideways on top of water
            if lvl >= 7:
                continue
            for dx, dz in DIRS:
                nx, nz = x + dx, z + dz
                nb = w.get(nx, y, nz)
                if nb is None:
                    continue
                if self._free_for_water(nb):
                    cur = self._water_level(nx, y, nz)
                    if cur is None:
                        w.set(nx, y, nz, WATER, lvl + 1, ("fluid", None))
                        self._queue_fluid((nx, y, nz))
                elif nb == WATER:
                    cur = w.get_meta(nx, y, nz) & 7
                    if cur > lvl + 1:
                        w.set(nx, y, nz, WATER, lvl + 1, ("fluid", None))
                        self._queue_fluid((nx, y, nz))
                elif self._gate_open(nb, w.get_meta(nx, y, nz)) and lvl + 2 <= 7:
                    fx, fz = nx + dx, nz + dz
                    fb = w.get(fx, y, fz)
                    if fb is not None and self._free_for_water(fb):
                        w.set(fx, y, fz, WATER, lvl + 2, ("fluid", None))
                        self._queue_fluid((fx, y, fz))
                    elif fb == WATER and (w.get_meta(fx, y, fz) & 7) > lvl + 2:
                        w.set(fx, y, fz, WATER, lvl + 2, ("fluid", None))
                        self._queue_fluid((fx, y, fz))

    def _supported(self, x, y, z, lvl):
        w = self.s.world
        if w.get(x, y + 1, z) == WATER:
            return True
        for dx, dz in DIRS:
            nl = self._water_level(x + dx, y, z + dz)
            if nl is not None and nl < lvl:
                return True
            nb = w.get(x + dx, y, z + dz)
            if nb is not None and self._gate_open(nb, w.get_meta(x + dx, y, z + dz)):
                fl = self._water_level(x + dx * 2, y, z + dz * 2)
                if fl is not None and fl < lvl - 1:
                    return True
        return False

    # ================================================================== step
    def step(self, dt):
        self.fluid_timer += dt
        if self.fluid_timer >= 0.25:
            self.fluid_timer = 0.0
            self._fluid_step()
        self._sleep_step(dt)
        self.grow_timer += dt
        if self.grow_timer >= 2.0:
            self.grow_timer = 0.0
            self._grow_step()

    # ================================================================== using blocks
    def use_block(self, conn, msg):
        p = self.s.player
        try:
            x, y, z = int(msg["x"]), int(msg["y"]), int(msg["z"])
        except (KeyError, TypeError, ValueError):
            return
        if not self._reach(x, y, z) or not p.body.alive:
            return
        w = self.s.world
        bid = w.get(x, y, z)
        if not bid:
            return
        meta = w.get_meta(x, y, z)
        sh = SHAPE[bid]
        name = B.BLOCKS[bid]["name"]
        furn = B.FURNITURE[bid]
        close_use = B.IS_STATION[bid] or B.CONTAINER[bid] or sh == "bed" or furn in ("seat", "water_source", "sink", "toilet", "bath", "keg",
                                                                                      "terminal", "vendor", "register", "bookshelf", "lectern") \
            or sh in SEAT_H or name in ("well", "fountain", "exchange_terminal", "book_pile")
        if close_use and not self._beside(x, y, z):
            self._notify(conn, "info", "Step up to the %s to use it." % B.BLOCKS[bid]["label"].lower())
            return
        # a block-placing item in hand with sneak held places instead of using (handled by the client); here: use
        if sh == "door":
            if msg.get("lock"):
                return self._lock_door(conn, x, y, z, bid, meta)        # crouch + use: lock or unlock it
            if meta & B.DOOR_LOCKED:
                self._notify(conn, "info", "It's locked. (Crouch and use it to unlock.)")
                self.s.npcs.hear_noise((x + 0.5, y + 0.5, z + 0.5), 0.2, "rattle", p.id)
                return
            return self._toggle_door(x, y, z, bid, meta)
        if sh in ("gate", "floodgate"):
            w.set(x, y, z, bid, meta ^ 4, ("player", p.id))
            self.s.npcs.hear_noise((x + 0.5, y + 0.5, z + 0.5), 0.35, "door", p.id)
            if sh == "floodgate":
                self._notify(conn, "world", "The floodgate %s." % ("opens and water rushes through" if not (meta & 4) else "grinds shut"))
            return
        if name == "display_stand":
            return self.s.displays.open_menu(conn, x, y, z)        # the NPC Display Stand's settings panel (sim/display.py)
        if B.IS_STATION[bid]:
            return self.open_station(conn, x, y, z, bid)
        if B.CONTAINER[bid]:
            return self.open_container(conn, x, y, z, bid)
        if sh == "bed":
            return self.use_bed(conn, x, y, z, bid, meta)
        if furn == "seat" or sh in SEAT_H:
            return self.sit(conn, x, y, z, bid, meta)
        if sh == "crop":
            return self.harvest(conn, x, y, z, bid, meta)
        if sh == "sign" and self._sign_writable(w.get_tile(x, y, z)):
            # your own sign, or a blank one: write on it (the browser's sign editor, then sign_write)
            return self._send(conn, {"t": "sign_edit", "x": x, "y": y, "z": z, "block": name, "text": (w.get_tile(x, y, z) or {}).get("text") or ""})
        if sh in ("sign", "gravestone") or furn in ("grave", "art") or name in ("statue",):
            tile = w.get_tile(x, y, z) or {}
            text = tile.get("text") or ("Here lies someone forgotten." if sh == "gravestone" or furn == "grave" else "")
            if furn == "art" and not text:
                text = "A %s. Your eye lingers on it." % B.BLOCKS[bid]["label"].lower()
            if text:
                self._send(conn, {"t": "read", "title": B.BLOCKS[bid]["label"], "text": text})
            return
        if furn in ("bookshelf", "lectern") or name == "book_pile":
            return self._browse_books(conn, x, y, z)
        if furn in ("water_source", "sink") or name in ("well", "fountain"):
            p.body.thirst = max(0.0, p.body.thirst - 0.35)
            if furn == "sink":
                p.body.hygiene = min(1.0, p.body.hygiene + 0.25)
            self._notify(conn, "eat", "You drink the cool water.")
            return
        if furn == "toilet":
            p.body.bladder = 0.0
            self._notify(conn, "body", "Relief.")
            return
        if furn == "bath":
            p.body.hygiene = 1.0
            p.body.wet = 1.0
            self._notify(conn, "body", "You wash yourself clean.")
            return
        if furn == "keg":
            p.inv.add(I.make("ale", 1))
            self.s.push_inventory(conn)
            e, _ = self._anchor_at(x, y, z)
            owner = self._building_owner(e)
            if owner and not self._allowed(owner):
                self.s.npcs.witness((x + 0.5, y, z + 0.5), "theft", p.id, owner)
            self._notify(conn, "eat", "You draw a mug of ale from the keg.")
            return
        if furn in ("terminal",) or name == "exchange_terminal":
            self.s.economy.on_message(conn, {"t": "market_open"})
            return
        if furn == "vendor" or furn == "register":
            e = self.s.townreg.building_at(x, z)
            if e and e.get("store"):
                self.s.economy.on_message(conn, {"t": "shop_open", "key": e["key"]})
            return
        if furn == "training":
            p.skills["melee"] = min(1.0, p.skills.get("melee", 0.15) + 0.002)
            p.body.stamina = max(0.0, p.body.stamina - 0.05)
            self._notify(conn, "skill", "You practise on the dummy (melee %d%%)." % int(p.skills["melee"] * 100))
            return
        if furn == "trough":
            self._notify(conn, "world", "A trough for animals.")
            return

    def _toggle_door(self, x, y, z, bid, meta):
        w = self.s.world
        p = self.s.player
        base_y = y - 1 if meta & 16 else y
        bm = w.get_meta(x, base_y, z)
        opened = not (bm & 4)
        nm = bm ^ 4
        w.set(x, base_y, z, bid, nm, ("player", p.id))
        if w.get(x, base_y + 1, z) == bid:
            w.set(x, base_y + 1, z, bid, (w.get_meta(x, base_y + 1, z) ^ 4) | 16, ("player", p.id))
        # double doors: a neighbour across the doorway with the same facing and the old open state
        f = bm & 3
        for side in ((f + 1) & 3, (f + 3) & 3):
            dx, dz = DIRS[side]
            ox, oz = x + dx, z + dz
            ob = w.get(ox, base_y, oz)
            if ob and SHAPE[ob] == "door":
                om = w.get_meta(ox, base_y, oz)
                if (om & 3) == f and bool(om & 4) != opened and not (om & 16) and not (om & B.DOOR_LOCKED):
                    w.set(ox, base_y, oz, ob, om ^ 4, ("player", p.id))
                    if w.get(ox, base_y + 1, oz) == ob:
                        w.set(ox, base_y + 1, oz, ob, (w.get_meta(ox, base_y + 1, oz) ^ 4) | 16, ("player", p.id))
        self.s.npcs.hear_noise((x + 0.5, base_y + 1, z + 0.5), 0.3, "door", p.id)
        try:
            self.s.npcs.on_door(x, base_y, z, opened)
        except Exception:
            pass

    def _lock_door(self, conn, x, y, z, bid, meta):
        """Lock or unlock a door (both halves, and its partner in a double door).  Locking shuts it first.  A locked
        door is a wall to anyone without the key: people inside notice, sooner or later, that they can't get out."""
        w = self.s.world
        p = self.s.player
        base_y = y - 1 if meta & 16 else y
        bm = w.get_meta(x, base_y, z)
        lock = not (bm & B.DOOR_LOCKED)
        if lock and (bm & 4):
            if self.s.npcs.door_occupied(x, base_y, z, p):
                self._notify(conn, "info", "Someone is standing in the doorway.")
                return
            self._toggle_door(x, base_y, z, bid, bm)          # shut it first
            bm = w.get_meta(x, base_y, z)
        f = bm & 3
        cells = [(x, z)]
        for side in ((f + 1) & 3, (f + 3) & 3):
            dx, dz = DIRS[side]
            ob = w.get(x + dx, base_y, z + dz)
            if ob and SHAPE[ob] == "door" and (w.get_meta(x + dx, base_y, z + dz) & 3) == f:
                cells.append((x + dx, z + dz))
        for cx, cz in cells:
            for yy in (base_y, base_y + 1):
                ob = w.get(cx, yy, cz)
                if ob and SHAPE[ob] == "door":
                    om = w.get_meta(cx, yy, cz)
                    w.set(cx, yy, cz, ob, (om | B.DOOR_LOCKED) if lock else (om & ~B.DOOR_LOCKED), ("player", p.id))
        self._notify(conn, "info", "You lock the door." if lock else "You unlock the door.")
        self.s.npcs.hear_noise((x + 0.5, base_y + 1, z + 0.5), 0.18, "lock", p.id)
        try:
            self.s.npcs.on_lock(x, base_y, z, lock, p.id)
        except Exception as e:
            print("on_lock error", e)

    # ------------------------------------------------------------------ containers
    def _loot(self, e, bid, tile, rng):
        """What a container holds the first time anyone opens it."""
        furn = B.FURNITURE[bid]
        kind = (e or {}).get("kind")
        store = (e or {}).get("store")
        tier = int((e or {}).get("tier", 1) or 1)
        loot = (tile or {}).get("loot")
        out = []

        def add(k, n=1, **kw):
            if k.startswith("cloth:") or I.get(k):
                out.append(I.make(k, n, **kw))
        if loot == "crypt":
            for _ in range(rng.randint(1, 4)):
                add(rng.choice(["bone", "bone", "gold_nugget", "ring_silver", "ring_gold", "necklace", "candle", "rusty_sword", "skull"]))
            return out
        if loot == "ancient":
            # a chest of the lost age: the relic the chronicle gave this site (once), and what its builders left
            if (tile or {}).get("relic"):
                add(tile["relic"])
            for _ in range(rng.randint(2, 5)):
                add(rng.choice(["gold_nugget", "gold_nugget", "gem_sapphire", "gem_emerald", "gem_ruby", "gem_amethyst",
                                "glyph_tablet", "ring_gold", "necklace", "map_scroll", "ancient_relic", "book"]))
            return out
        if furn == "wardrobe":
            wealth = min(4, tier)
            sex = rng.choice("mf")
            # the clothes of the people whose town it stands in (building entries carry no culture of their own: their
            # key is "<town id>:...")
            culture = (self.s.world.plot_culture(e["key"]) if e and e.get("key") else None) or "hearth"
            for _ in range(rng.randint(2, 5)):
                tags = {"casual": 0.6, "practical": 0.5, "formal": 0.3 * wealth}
                try:
                    outfit = C.make_outfit(rng, sex, tags, None, culture, wealth, "spring", False)
                    pick = rng.choice(list(outfit.values())) if outfit else None
                    if pick:
                        out.append(pick)
                except Exception:
                    break
            return out
        if store:
            from ..econ.market import STORE_GOODS
            goods = [g for g in STORE_GOODS.get(store, []) if not g.startswith("@")]
            for _ in range(rng.randint(2, 6)):
                if goods:
                    k = rng.choice(goods)
                    add(k, rng.randint(1, max(1, min(8, I.stack_size(k)))))
            return out
        if kind in ("house", "shack", "farmhouse", "manor", "barn", "warehouse") or e is None:
            pool = ["bread", "apple", "cheddar", "candle", "thread", "cloth_linen", "rope", "potato", "carrot", "salt", "soap", "stick",
                    "seed_wheat", "seed_potato", "torch", "bandage", "letter", "cards", "dice"]
            if tier >= 3 or kind == "manor":
                pool += ["ring_silver", "pocket_watch", "wine", "book", "perfume", "necklace"]
            if kind in ("barn", "farmhouse"):
                pool += ["wheat", "hay", "animal_feed", "egg", "wool", "seed_barley"]
            if kind == "warehouse":
                pool += ["iron_ingot", "nails", "b:planks_oak", "cloth_wool", "coal", "glass_bottle"]
            if e is None:  # a lonely chest in the wilds or in ruins
                pool += ["rusty_sword", "scrap_metal", "gold_nugget", "map_scroll", "arrow", "lockpick"]
            for _ in range(rng.randint(1, 5)):
                k = rng.choice(pool)
                if I.get(k):
                    add(k, rng.randint(1, min(4, I.stack_size(k))))
            if rng.random() < 0.3:
                add("coin_purse", 1, coins=round(rng.uniform(3, 12) * tier, 2))
            return out
        for _ in range(rng.randint(0, 3)):
            add(rng.choice(["paper", "ink", "candle", "rope", "nails", "bread"]))
        return out

    def _container(self, x, y, z, bid=None):
        w = self.s.world
        bid = bid if bid is not None else w.get(x, y, z)
        if not bid or not B.CONTAINER[bid] or B.IS_STATION[bid]:
            return None
        tile = w.get_tile(x, y, z)
        if tile is None or "inv" not in tile or tile.get("loot"):
            e = self.s.townreg.building_at(x, z)
            rng = random.Random(hash64(self.s.seed, x, y, z, "loot"))
            size = B.CONTAINER[bid]
            inv = [None] * size
            for i, it in enumerate(self._loot(e, bid, tile, rng)[:size]):
                inv[i] = it
            nt = dict(tile or {})
            nt.pop("loot", None)
            nt.update({"type": "chest", "inv": inv})
            if "owner" not in nt or nt["owner"] is None:
                nt["owner"] = self._building_owner(e)
            if e is not None:
                nt["plot"] = e["key"]
            w.set_tile(x, y, z, nt)
            tile = nt
        inv = tile["inv"]
        if len(inv) < B.CONTAINER[bid]:
            inv.extend([None] * (B.CONTAINER[bid] - len(inv)))
        return tile

    def open_container(self, conn, x, y, z, bid):
        p = self.s.player
        tile = self._container(x, y, z, bid)
        if tile is None:
            return
        p.open = {"kind": "container", "pos": [x, y, z]}
        self._send_container(conn)
        self.s.npcs.hear_noise((x + 0.5, y + 0.5, z + 0.5), 0.15, "rummage", p.id)

    def _open_tile(self):
        p = self.s.player
        if not p.open or p.open.get("kind") != "container":
            return None
        x, y, z = p.open["pos"]
        if not self._reach(x, y, z, 7.5):
            p.open = None
            return None
        return self._container(x, y, z)

    def _send_container(self, conn):
        p = self.s.player
        tile = self._open_tile()
        if tile is None:
            self._send(conn, {"t": "container_close"})
            return
        x, y, z = p.open["pos"]
        bid = self.s.world.get(x, y, z)
        owner = tile.get("owner")
        own = owner in (None, p.id) or (tile.get("plot") and tile.get("plot") == p.home)
        self._send(conn, {"t": "container", "pos": [x, y, z], "title": B.BLOCKS[bid]["label"], "inv": tile["inv"],
                          "owner": self._owner_name(owner), "own": bool(own), "allowed": bool(own or self._allowed(owner))})

    # ------------------------------------------------------------------ inventory transfers
    def _ref(self, addr):
        p = self.s.player
        kind, _, k = str(addr).partition(":")
        try:
            if kind == "i":
                i = int(k)
                return ("i", p.inv.slots, i) if 0 <= i < p.inv.size else None
            if kind == "g":
                i = int(k)
                return ("g", p.grid, i) if 0 <= i < 4 else None
            if kind == "c":
                tile = self._open_tile()
                i = int(k)
                return ("c", tile["inv"], i) if tile is not None and 0 <= i < len(tile["inv"]) else None
            if kind == "o":
                return ("o", p.outfit, k) if k in C.SLOTS else None
        except (TypeError, ValueError):
            return None
        return None

    @staticmethod
    def _get(ref):
        kind, cont, k = ref
        return cont.get(k) if kind == "o" else cont[k]

    @staticmethod
    def _set(ref, v):
        kind, cont, k = ref
        if kind == "o":
            if v is None:
                cont.pop(k, None)
            else:
                cont[k] = v
        else:
            cont[k] = v

    @staticmethod
    def _accepts(ref, item):
        if item is None:
            return True
        if ref[0] == "o":
            return item["k"].startswith("cloth:") and item.get("slot") == ref[2]
        return True

    def _same_ref(self, a, b):
        return a[0] == b[0] and a[1] is b[1] and a[2] == b[2]

    def xfer(self, a, b, n=None):
        ra, rb = self._ref(a), self._ref(b)
        if not ra or not rb or self._same_ref(ra, rb):
            return False
        src = self._get(ra)
        if not src:
            return False
        take = src["n"] if n is None else max(1, min(int(n), src["n"]))
        dst = self._get(rb)
        part = dict(src)
        part["n"] = take
        if not self._accepts(rb, part):
            return False
        if dst is None:
            take = min(take, _maxs(part))
            part["n"] = take
            self._set(rb, part)
        elif same_kind(dst, part):
            take = min(take, _maxs(dst) - dst["n"])
            if take <= 0:
                return False
            dst["n"] += take
            part["n"] = take
        else:
            if take != src["n"] or not self._accepts(ra, dst):
                return False
            self._set(rb, src)
            self._set(ra, dst)
            self._after_xfer(ra, rb, src)
            self._after_xfer(rb, ra, dst)
            return True
        src["n"] -= take
        if src["n"] <= 0:
            self._set(ra, None)
        self._after_xfer(ra, rb, part)
        return True

    def _after_xfer(self, ra, rb, item):
        """Taking things out of other people's containers is theft - if anyone sees it."""
        if ra[0] == "c" and rb[0] != "c":
            tile = self._open_tile()
            p = self.s.player
            owner = tile.get("owner") if tile else None
            if owner and owner != p.id and not (tile.get("plot") and tile.get("plot") == p.home) and not self._allowed(owner):
                pos = p.open["pos"]
                self.s.npcs.witness_theft(p.id, owner, item, (pos[0] + 0.5, pos[1], pos[2] + 0.5))
        if "o" in (ra[0], rb[0]):
            self.s.app.broadcast({"t": "player_look", "outfit": self.s.player.outfit})

    def _insert(self, lst, idxs, item):
        item = dict(item)
        for i in idxs:
            s = lst[i]
            if s and same_kind(s, item):
                t = min(_maxs(s) - s["n"], item["n"])
                if t > 0:
                    s["n"] += t
                    item["n"] -= t
                    if item["n"] <= 0:
                        return None
        for i in idxs:
            if lst[i] is None:
                t = min(_maxs(item), item["n"])
                put = dict(item)
                put["n"] = t
                lst[i] = put
                item["n"] -= t
                if item["n"] <= 0:
                    return None
        return item

    def quick(self, a):
        ra = self._ref(a)
        if not ra:
            return
        src = self._get(ra)
        if not src:
            return
        p = self.s.player
        tile = self._open_tile()
        if ra[0] == "i" and tile is not None:
            left = self._insert(tile["inv"], range(len(tile["inv"])), src)
        elif ra[0] == "i":
            i = ra[2]
            left = self._insert(p.inv.slots, range(9, 36) if i < 9 else range(0, 9), src)
        else:
            if ra[0] == "o":
                left = self._insert(p.inv.slots, list(range(9, 36)) + list(range(9)), src)
            else:
                left = self._insert(p.inv.slots, list(range(36)), src)
        moved = dict(src)
        moved["n"] = src["n"] - (left["n"] if left else 0)
        self._set(ra, left)
        if moved["n"] > 0:
            self._after_xfer(ra, ("i", p.inv.slots, 0) if ra[0] != "i" else ("c", None, 0), moved)

    def grid_return(self):
        p = self.s.player
        for i, it in enumerate(p.grid):
            if it:
                left = p.inv.add(it)
                if left:
                    self.s._throw(left)
                p.grid[i] = None

    def inv_op(self, conn, msg):
        op = msg.get("op")
        if op == "xfer":
            self.xfer(msg.get("a"), msg.get("b"), msg.get("n"))
        elif op == "quick":
            self.quick(msg.get("a"))
        elif op == "grid_return":
            self.grid_return()
        elif op == "drop_ref":
            ra = self._ref(msg.get("a"))
            if ra:
                it = self._get(ra)
                if it:
                    n = msg.get("n")
                    if n is None or int(n) >= it["n"]:
                        self._set(ra, None)
                        part = it
                    else:
                        part = dict(it)
                        part["n"] = int(n)
                        it["n"] -= int(n)
                    self._after_xfer(ra, ("i", None, 0), part)
                    self.s._throw(part)
        self.s.push_inventory(conn)
        if self.s.player.open and self.s.player.open.get("kind") == "container":
            self._send_container(conn)

    # ------------------------------------------------------------------ stations & crafting
    def _station_info(self, x, y, z, bid):
        w = self.s.world
        tile = w.get_tile(x, y, z)
        st = B.BLOCKS[bid]["name"]
        if tile is None or tile.get("type") != "station":
            tile = {"type": "station", "station": st, "tier": 1, "owner": None, "inv": []}
            w.set_tile(x, y, z, tile)
        e, a = self._anchor_at(x, y, z, "station")
        tier = max(int(tile.get("tier", 1) or 1), int((a or {}).get("tier", 1) or 1))
        owner = (a or {}).get("owner") or tile.get("owner")
        if owner is None and e is not None and e.get("owner") and e.get("store"):
            owner = e.get("owner")
        return {"tile": tile, "station": tile.get("station", st), "tier": tier, "owner": owner, "building": e, "anchor": a}

    def open_station(self, conn, x, y, z, bid):
        p = self.s.player
        info = self._station_info(x, y, z, bid)
        p.open = {"kind": "station", "pos": [x, y, z]}
        owner = info["owner"]
        own = owner in (None, p.id) or (info["building"] and info["building"]["key"] == p.home)
        fee = 0.0 if own or self._allowed(owner) else round(2.0 + info["tier"] * 2.5, 2)
        nxt = info["tier"] + 1
        need = K.UPGRADES.get((info["station"], nxt)) if nxt <= 3 else None
        e = info["building"]
        store = e["key"] if e and e.get("store") and self.s.economy.store(e["key"]) else None
        label = next((d[1] for d in B.STATION_DEFS if d[0] == info["station"]), B.BLOCKS[bid]["label"])
        self._send(conn, {"t": "station", "pos": [x, y, z], "station": info["station"], "label": label, "tier": info["tier"],
                          "owner": self._owner_name(owner), "own": bool(own), "fee": fee,
                          "upgrade": {"tier": nxt, "need": need} if need else None, "store": store,
                          "recipes": [r["id"] for r in K.for_station(info["station"], 3)]})

    def _counts(self, slots):
        c = {}
        for s in slots:
            if s:
                c[s["k"]] = c.get(s["k"], 0) + s["n"]
        return c

    def _consume(self, slots, key, n):
        for i in range(len(slots) - 1, -1, -1):
            s = slots[i]
            if s and s["k"] == key and n > 0:
                t = min(n, s["n"])
                s["n"] -= t
                n -= t
                if s["n"] <= 0:
                    slots[i] = None
        return n == 0

    def _make_output(self, r, skill_v, author=None, text=None, title=None):
        rng = self.rng
        if r["out"].startswith("cloth:"):
            q = int(round(clamp(3.6 - skill_v * 3.2 + rng.uniform(-0.5, 0.5), 1, 5)))
            return C.garment(r["out"].split(":", 1)[1], rng, q)
        inst = I.make(r["out"], r["n"])
        if "writes" in r["tags"] or r["out"] in ("book", "note", "letter", "newspaper"):
            if text:
                inst["text"] = (title + "\n\n" if title else "") + text[:4000]
                inst["name"] = (title or text.split("\n")[0])[:48]
                inst["author"] = author
        if (I.get(r["out"]) or {}).get("cat") in ("tool", "weapon"):
            inst["q"] = int(round(clamp(3.4 - skill_v * 3 + rng.uniform(-0.4, 0.4), 1, 5)))
            if "d" in inst:
                inst["d"] = int(inst["d"] * (1.25 - (inst["q"] - 1) * 0.12))
        return inst

    def craft(self, conn, msg):
        p = self.s.player
        r = K.BY_ID.get(msg.get("rid"))
        if not r:
            return
        times = max(1, min(64, int(msg.get("n", 1) or 1)))
        src = msg.get("src", "inv")
        made = 0
        fee_paid = 0.0
        fee = 0.0
        owner = None
        if r["station"] is None:
            if src == "grid":
                slots = p.grid
                kinds = {s["k"] for s in slots if s}
                if kinds != {k for k, v in r["in"].items() if v > 0} | ({k for k, v in r["in"].items() if v == 0} & kinds):
                    return self._notify(conn, "craft", "Those ingredients don't make that.")
            else:
                slots = p.inv.slots
        else:
            pos = msg.get("pos") or (p.open or {}).get("pos")
            if not pos:
                return
            x, y, z = (int(v) for v in pos)
            bid = self.s.world.get(x, y, z)
            if not bid or not B.IS_STATION[bid] or not self._reach(x, y, z, 7.0):
                return self._notify(conn, "craft", "You need to stand at the %s." % r["station"].replace("_", " "))
            info = self._station_info(x, y, z, bid)
            if info["station"] != r["station"]:
                return
            if info["tier"] < r["tier"]:
                return self._notify(conn, "craft", "This station must be upgraded to tier %d first." % r["tier"])
            owner = info["owner"]
            own = owner in (None, p.id) or (info["building"] and info["building"]["key"] == p.home)
            fee = 0.0 if own or self._allowed(owner) else round(2.0 + info["tier"] * 2.5, 2)
            slots = p.inv.slots
        skill = r["skill"]
        for _ in range(times):
            counts = self._counts(slots)
            if not K.can_make(r, counts):
                break
            tools = [k for k, v in r["in"].items() if v == 0]
            if any(self._counts(p.inv.slots + p.grid).get(t, 0) < 1 for t in tools):
                self._notify(conn, "craft", "You need a %s." % I.name_of({"k": tools[0], "n": 1}))
                break
            if fee > 0:
                if p.wallet < fee:
                    self._notify(conn, "craft", "You can't afford the owner's fee.")
                    break
                p.wallet -= fee
                fee_paid += fee
                if owner:
                    self.s.npcs.add_money(owner, fee)
            for k, v in r["in"].items():
                if v > 0:
                    self._consume(slots, k, v)
            out = self._make_output(r, p.skills.get(skill, 0.15), p.name, msg.get("text"), msg.get("title"))
            left = p.inv.add(out)
            if left:
                self.s._throw(left)
            p.skills[skill] = min(1.0, p.skills.get(skill, 0.15) + 0.004 * max(1.0, r["time"] / 3.0))
            made += 1
        if made:
            outname = _iname({"k": r["out"], "n": 1, "slot": None}) if not r["out"].startswith("cloth:") else \
                C.CLOTHES[r["out"].split(":", 1)[1]]["name"]
            self._send(conn, {"t": "crafted", "rid": r["id"], "n": made, "out": r["out"]})
            self._notify(conn, "craft", "Crafted %s%s%s." % ("%d x " % (made * r["n"]) if made * r["n"] > 1 else "", outname,
                                                         " (paid %.2f fee)" % fee_paid if fee_paid else ""))
            if r["skill"] in ("smithing", "crafting", "building"):
                p.add_rep([], 0, "builder", 0.01)
        self.s.push_inventory(conn)

    def upgrade_station(self, conn, msg):
        p = self.s.player
        pos = msg.get("pos")
        if not pos:
            return
        x, y, z = (int(v) for v in pos)
        bid = self.s.world.get(x, y, z)
        if not bid or not B.IS_STATION[bid] or not self._reach(x, y, z, 7.0):
            return
        info = self._station_info(x, y, z, bid)
        owner = info["owner"]
        if owner not in (None, p.id) and not (info["building"] and info["building"]["key"] == p.home):
            return self._notify(conn, "craft", "Only the owner can upgrade this station.")
        nxt = info["tier"] + 1
        need = K.UPGRADES.get((info["station"], nxt))
        if not need:
            return self._notify(conn, "craft", "This station is fully upgraded.")
        counts = self._counts(p.inv.slots)
        miss = {k: n - counts.get(k, 0) for k, n in need.items() if counts.get(k, 0) < n}
        if miss:
            return self._notify(conn, "craft", "Missing: " + ", ".join("%d %s" % (n, I.name_of({"k": k, "n": n})) for k, n in miss.items()))
        for k, n in need.items():
            self._consume(p.inv.slots, k, n)
        info["tile"]["tier"] = nxt
        self.s.world.set_tile(x, y, z, info["tile"])
        if info["anchor"] is not None:
            info["anchor"]["tier"] = nxt
        self._notify(conn, "craft", "The station is now tier %d." % nxt)
        self.s.push_inventory(conn)
        self.open_station(conn, x, y, z, bid)

    # ------------------------------------------------------------------ beds & sleep
    def use_bed(self, conn, x, y, z, bid, meta):
        p = self.s.player
        clock = self.s.clock
        e = self.s.townreg.building_at(x, z)
        owner = self._building_owner(e) if e and e.get("kind") in ("house", "shack", "farmhouse", "manor") else None
        if owner and e["key"] != p.home and not self._allowed(owner):
            return self._notify(conn, "world", "This is someone else's bed.")
        hour = clock.hour
        night = hour >= 19.5 or hour < 5.5
        if not night and p.body.energy > 0.35:
            p.spawn = [x + 0.5, y + 0.6, z + 0.5]
            return self._notify(conn, "world", "You can only sleep at night or when exhausted. (Respawn point set.)")
        threats = [c for c in self.s.creatures.near(p.pos, 14) if c.hostile and c.alive]
        if threats:
            return self._notify(conn, "world", "You can't sleep with monsters nearby.")
        day = clock.day
        if night:
            wake_day = day + 1 if hour >= 5.5 else day
            until = (wake_day + 6.0 / 24.0 - 0.25) * 1200.0
        else:
            until = clock.t + 2 * 50.0  # a two-hour nap
        p.sleeping = {"pos": [x, y, z], "until": until, "start": clock.t, "energy": p.body.energy}
        p.spawn = [x + 0.5, y + 0.6, z + 0.5]
        if self.sleep_restore_scale is None:
            self.sleep_restore_scale = clock.scale
        clock.scale = 40.0
        hx, hz = x, z
        if not (meta & 4):
            dx, dz = DIRS[meta & 3]
            hx, hz = x + dx, z + dz
        self._send(conn, {"t": "sleep", "on": True, "pos": [x, y, z], "head": [hx, y, hz], "facing": meta & 3})
        self._notify(conn, "world", "You lie down and close your eyes...")

    def _sleep_step(self, dt):
        p = self.s.player
        if not p.sleeping:
            return
        clock = self.s.clock
        p.body.energy = min(1.0, p.body.energy + dt * clock.scale / 50.0 * 0.11)
        p.body.stamina = 1.0
        if clock.t >= p.sleeping["until"] or p.body.pain > 0.35 or not p.body.alive:
            self.wake(None, "You wake up." if clock.t >= p.sleeping["until"] else "You are jolted awake!")
            return
        if any(c.hostile and c.alive for c in self.s.creatures.near(p.pos, 10)):
            self.wake(None, "Something is near... you wake with a start!")

    def wake(self, conn, text="You get up."):
        p = self.s.player
        if not p.sleeping:
            return
        p.sleeping = None
        clock = self.s.clock
        clock.scale = self.sleep_restore_scale if self.sleep_restore_scale is not None else \
            float(self.s.app.settings.get("gameplay", {}).get("time_scale", 1.0) or 1.0)
        self.sleep_restore_scale = None
        self.s.app.broadcast({"t": "sleep", "on": False})
        self.s.notify("world", text)

    # ------------------------------------------------------------------ seats
    def sit(self, conn, x, y, z, bid, meta):
        p = self.s.player
        sh = SHAPE[bid]
        name = B.BLOCKS[bid]["name"]
        h = SEAT_H.get(sh, SEAT_H.get(name, 0.5))
        if self.s.npcs.occupies(x, y, z):
            return self._notify(conn, "world", "Someone is sitting there.")
        if self.s.world.get(x, y + 1, z) not in (0, None) and B.SOLID[self.s.world.get(x, y + 1, z)]:
            return
        f = meta & 3
        dx, dz = DIRS[f]
        yaw = math.atan2(-dx, -dz)
        p.sitting = {"pos": [x + 0.5, y + h, z + 0.5], "block": [x, y, z], "front": [x + dx, y, z + dz]}
        p.pos = [x + 0.5, y + h, z + 0.5]
        self._send(conn, {"t": "sit", "pos": p.sitting["pos"], "yaw": yaw, "block": [x, y, z]})

    def stand(self, conn):
        p = self.s.player
        if not p.sitting:
            return
        w = self.s.world
        fx, fy, fz = p.sitting["front"]
        bx, by, bz = p.sitting["block"]
        p.sitting = None
        free = lambda X, Y, Z: (w.get(X, Y, Z) in (0,) or (w.get(X, Y, Z) and not B.SOLID[w.get(X, Y, Z)]))
        if free(fx, fy, fz) and free(fx, fy + 1, fz) and w.get(fx, fy - 1, fz) and B.SOLID[w.get(fx, fy - 1, fz)]:
            pos = [fx + 0.5, float(fy), fz + 0.5]
        else:
            top = B.top_height(w.get(bx, by, bz), w.get_meta(bx, by, bz)) or 0.5
            pos = [bx + 0.5, by + top + 0.01, bz + 0.5]
        p.pos = pos
        self._send(conn, {"t": "stand", "pos": pos})

    # ------------------------------------------------------------------ crops, books
    def harvest(self, conn, x, y, z, bid, meta):
        if (meta & 7) < 7:
            stage = meta & 7
            return self._notify(conn, "farm", "Not ripe yet (%d%%)." % int(stage / 7.0 * 100))
        p = self.s.player
        e = self.s.townreg.building_at(x, z)
        owner = self._building_owner(e) if e else None
        drops = self.s.break_block(x, y, z, cause=("player", p.id), tool={"kind": "hoe", "tier": 1}, actor_pos=p.pos, drop=False)
        seed_key = None
        for it in drops:
            if it["k"].startswith("seed_") and seed_key is None:
                seed_key = it["k"]
                it["n"] -= 1
            if it["n"] > 0:
                left = p.inv.add(it)
                if left:
                    self.s._throw(left)
        if self.s.world.get(x, y - 1, z) == FARMLAND and seed_key:
            self.s.world.set(x, y, z, bid, 0, ("player", p.id))
            self.growth["%d,%d,%d" % (x, y, z)] = {"kind": "crop", "t": self.s.clock.t}
        p.skills["farming"] = min(1.0, p.skills.get("farming", 0.15) + 0.004)
        if owner and not self._allowed(owner) and e and e.get("kind") in ("field", "garden", "farmhouse", "barn"):
            self.s.npcs.witness((x + 0.5, y, z + 0.5), "theft", p.id, owner)
        p.add_rep([], 0, "farmer", 0.01)
        self.s.push_inventory(conn)

    def _browse_books(self, conn, x, y, z):
        from ..world import names as NM
        rng = random.Random(hash64(self.s.seed, x, y, z, "shelf"))
        t = self.s.townreg.town_at(x, z)
        culture = (t or {}).get("culture", "hearth")
        titles = []
        for _ in range(5):
            topic = rng.choice(NM.BOOK_TOPICS) if hasattr(NM, "BOOK_TOPICS") else "history"
            try:
                titles.append(NM.book_title(rng, topic, culture))
            except Exception:
                titles.append("An untitled volume")
        lore = []
        if t:
            for eid in (t.get("events") or [])[-6:]:
                if 0 <= eid < len(self.s.hist.events):
                    ev = self.s.hist.events[eid]
                    lore.append("%d: %s" % (ev["y"], ev["text"]))
        text = "On the shelf:\n" + "\n".join("  - " + s for s in titles)
        if lore:
            text += "\n\nA local chronicle lies open:\n" + "\n".join(lore)
        self._send(conn, {"t": "read", "title": "Books", "text": text})

    # ================================================================== held items used on the world
    def use_item(self, conn, inst, msg):
        msg = msg or {}
        k = inst["k"]
        d = I.get(k) or {}
        p = self.s.player
        w = self.s.world
        tgt = None
        if msg.get("x") is not None:
            try:
                tgt = (int(msg["x"]), int(msg["y"]), int(msg["z"]))
            except (TypeError, ValueError):
                tgt = None
        if tgt and not self._reach(*tgt):
            tgt = None
        face = int(msg.get("face", 1) or 1)
        fx, fy, fz = {0: (0, -1, 0), 1: (0, 1, 0), 2: (0, 0, -1), 3: (0, 0, 1), 4: (-1, 0, 0), 5: (1, 0, 0)}.get(face, (0, 1, 0))
        if "money" in d.get("tags", []):
            coins = float(inst.get("coins", 10.0))
            p.wallet += coins
            self._take_held(inst)
            self._notify(conn, "money", "You empty the purse: +%.2f" % coins)
            self.s.push_inventory(conn)
            return True
        if d.get("cat") == "instrument":
            self.s.npcs.hear_noise(p.pos, 0.6, "music", p.id)
            skill = p.skills.get("music", 0.15)
            p.skills["music"] = min(1.0, skill + 0.003)
            p.add_rep([], 0, "musician", 0.02)
            for n in list(self.s.npcs.active.values()):
                if math.dist(n.pos, p.pos) < 16 and n.alive:
                    likes = 0.2 + skill * 0.6 + (n.d.get("interests") or {}).get("music", 0) * 0.4 if isinstance(n.d.get("interests"), dict) else 0.3 + skill * 0.5
                    n.mind.feel("joy" if skill > 0.3 else "amusement", 0.06 * likes, p.id, "%s is playing music" % p.name, None,
                                self.s.clock.t)
                    n.mind.adjust(p.id, like=0.004 * likes)
            self.s.app.broadcast({"t": "fx", "kind": "music", "pos": p.pos, "inst": k, "skill": round(skill, 2)})
            return True
        if not tgt:
            return False
        tb = w.get(*tgt)
        if tb is None:
            return False
        ax, ay, az = tgt[0] + fx, tgt[1] + fy, tgt[2] + fz
        # buckets
        if k == "bucket":
            if tb == WATER and (w.get_meta(*tgt) & 7) == 0:
                w.set(*tgt, 0, 0, ("player", p.id))
                self._replace_held(inst, I.make("bucket_water"))
                self.s.push_inventory(conn)
                return True
            ab = w.get(ax, ay, az)
            if ab == WATER and (w.get_meta(ax, ay, az) & 7) == 0:
                w.set(ax, ay, az, 0, 0, ("player", p.id))
                self._replace_held(inst, I.make("bucket_water"))
                self.s.push_inventory(conn)
                return True
            near = [c for c in self.s.creatures.near(p.pos, 3.5) if c.species in ("cow", "goat") and c.alive]
            if near:
                self._replace_held(inst, I.make("bucket_milk"))
                self.s.push_inventory(conn)
                self._notify(conn, "farm", "You milk the %s." % near[0].species)
                return True
            return False
        if k == "bucket_water":
            ab = w.get(ax, ay, az)
            if ab is not None and self._free_for_water(ab):
                w.set(ax, ay, az, WATER, 0, ("player", p.id))
                self._replace_held(inst, I.make("bucket"))
                self.s.push_inventory(conn)
                return True
            if tb == FARMLAND or SHAPE[tb] == "crop":
                return True
            return False
        tool = d.get("tool") or {}
        if tool.get("kind") == "hoe":
            if tb in (GRASS, DIRT, B.bid("coarse_dirt") if "coarse_dirt" in B.BY_NAME else DIRT) and w.get(tgt[0], tgt[1] + 1, tgt[2]) in (0,):
                w.set(*tgt, FARMLAND, 0, ("player", p.id))
                inst["d"] = inst.get("d", 40) - 1
                if inst["d"] <= 0:
                    self._take_held(inst)
                p.skills["farming"] = min(1.0, p.skills.get("farming", 0.15) + 0.002)
                self.s.push_inventory(conn)
                return True
            return False
        seed = d.get("seed")
        if seed:
            plant = seed.get("plant")
            if plant == "crop":
                if tb != FARMLAND or face != 1 or w.get(ax, ay, az) not in (0,):
                    return self._notify(conn, "farm", "Seeds need tilled farmland.") or True
                w.set(ax, ay, az, seed["block"], 0, ("player", p.id))
                self.growth["%d,%d,%d" % (ax, ay, az)] = {"kind": "crop", "t": self.s.clock.t}
            elif plant == "flower":
                if tb not in (GRASS, DIRT, FARMLAND) or face != 1 or w.get(ax, ay, az) not in (0,):
                    return self._notify(conn, "farm", "Flowers need soil.") or True
                g = Genome.from_json(inst["g"]) if inst.get("g") else random_flower(self.rng)
                ph = flower_phenotype(g)
                w.set(ax, ay, az, FLOWER, self._hue_of(ph["color"]), ("player", p.id),
                      tile={"type": "flower", "genome": g.to_json(), "color": ph["color"], "pattern": ph["pattern"]})
                self.growth["%d,%d,%d" % (ax, ay, az)] = {"kind": "flower", "t": self.s.clock.t}
            elif plant == "tree":
                if tb not in (GRASS, DIRT, B.bid("podzol")) or face != 1 or w.get(ax, ay, az) not in (0,):
                    return self._notify(conn, "farm", "Saplings need soil.") or True
                w.set(ax, ay, az, SAPLING, 0, ("player", p.id))
                self.growth["%d,%d,%d" % (ax, ay, az)] = {"kind": "sapling", "t": self.s.clock.t, "tree": seed.get("tree", "oak")}
            else:
                return False
            self._take_one(inst)
            p.skills["farming"] = min(1.0, p.skills.get("farming", 0.15) + 0.002)
            self.s.push_inventory(conn)
            return True
        if k == "flower_item":
            if tb in (GRASS, DIRT, FARMLAND) and face == 1 and w.get(ax, ay, az) == 0:
                if inst.get("g"):
                    g = Genome.from_json(inst["g"])
                else:
                    g = random_flower(self.rng, hue_hint=inst.get("hue", self.rng.randint(0, 63)))
                ph = flower_phenotype(g)
                w.set(ax, ay, az, FLOWER, self._hue_of(ph["color"]), ("player", p.id),
                      tile={"type": "flower", "genome": g.to_json(), "color": ph["color"], "pattern": ph["pattern"]})
                self.growth["%d,%d,%d" % (ax, ay, az)] = {"kind": "flower", "t": self.s.clock.t}
                self._take_one(inst)
                self.s.push_inventory(conn)
                return True
        return False

    def _hue_of(self, hexcol):
        import colorsys
        r, g, b_ = int(hexcol[1:3], 16) / 255.0, int(hexcol[3:5], 16) / 255.0, int(hexcol[5:7], 16) / 255.0
        h, s, v = colorsys.rgb_to_hsv(r, g, b_)
        return int(h * 64) % 64

    def _take_held(self, inst):
        p = self.s.player
        for i, s in enumerate(p.inv.slots):
            if s is inst:
                p.inv.slots[i] = None
                return

    def _take_one(self, inst):
        inst["n"] -= 1
        if inst["n"] <= 0:
            self._take_held(inst)

    def _replace_held(self, inst, new):
        p = self.s.player
        if inst["n"] > 1:
            inst["n"] -= 1
            left = p.inv.add(new)
            if left:
                self.s._throw(left)
            return
        for i, s in enumerate(p.inv.slots):
            if s is inst:
                p.inv.slots[i] = new
                return

    def write(self, conn, msg):
        """Write on a note, letter or blank book in the inventory."""
        p = self.s.player
        try:
            i = int(msg.get("slot", -1))
        except (TypeError, ValueError):
            return
        if not (0 <= i < p.inv.size) or not p.inv.slots[i]:
            return
        it = p.inv.slots[i]
        text = str(msg.get("text", ""))[:4000]
        title = str(msg.get("title", ""))[:48]
        if it["k"] == "book_blank":
            one = p.inv.take_slot(i, 1)
            book = I.make("book", 1, text=(title + "\n\n" if title else "") + text, name=title or "Untitled", author=p.name)
            left = p.inv.add(book)
            if left:
                self.s._throw(left)
            p.skills["speech"] = min(1.0, p.skills.get("speech", 0.15) + 0.003)
        elif it["k"] in ("note", "letter", "paper", "parchment"):
            if it["k"] in ("paper", "parchment"):
                p.inv.take_slot(i, 1)
                it = I.make("note", 1)
                left = p.inv.add(it)
                if left:
                    self.s._throw(left)
                    return
            it["text"] = text
            it["name"] = title or (text.split("\n")[0][:40] if text else None)
            it["author"] = p.name
        else:
            return
        self.s.push_inventory(conn)
        self._notify(conn, "item", "You write it down.")

    # ------------------------------------------------------------------ signs
    SIGN_LINES, SIGN_CHARS = 8, 40

    def _sign_writable(self, tile):
        """The player may write on a sign they put up, a blank one, or - in creative mode - any."""
        tile = tile or {}
        return not (tile.get("text") or "").strip() or tile.get("by") == self.s.player.id or self.s.player.gamemode == "creative"

    def on_block_placed(self, x, y, z, bid, meta, actor):
        """A blank sign the player has just put up: the sign editor opens for it."""
        if SHAPE[bid] == "sign" and actor and actor[0] == "player":
            tile = self.s.world.get_tile(x, y, z) or {}
            if not (tile.get("text") or "").strip():
                self.s.app.broadcast({"t": "sign_edit", "x": x, "y": y, "z": z, "block": B.BLOCKS[bid]["name"], "text": ""})

    def sign_write(self, conn, msg):
        """Words on a sign (the sign editor): at most SIGN_LINES lines of SIGN_CHARS letters; the browsers get them at once."""
        p = self.s.player
        try:
            x, y, z = int(msg["x"]), int(msg["y"]), int(msg["z"])
        except (KeyError, TypeError, ValueError):
            return
        w = self.s.world
        bid = w.get(x, y, z)
        if not bid or SHAPE[bid] != "sign" or not p.body.alive or not self._reach(x, y, z, 8.0):
            return
        tile = w.get_tile(x, y, z) or {}
        if not self._sign_writable(tile):
            return self._notify(conn, "info", "That sign isn't yours to write on.")
        lines = ["".join(ch for ch in ln if ch.isprintable()).strip()[:self.SIGN_CHARS]
                 for ln in str(msg.get("text") or "").replace("\r", "").split("\n")][:self.SIGN_LINES]
        while lines and not lines[-1]:
            lines.pop()
        nt = dict(tile)
        nt.update({"type": "sign", "text": "\n".join(lines)})
        if not (tile.get("text") or "").strip() and not tile.get("plot"):
            nt["by"] = p.id                                # a blank sign of no one's: yours now
        w.update_tile(x, y, z, nt)
        if lines:
            self._notify(conn, "item", "You write on the sign.")

    # ================================================================== growth
    def _grow_step(self):
        if not self.growth:
            return
        w = self.s.world
        now = self.s.clock.t
        rate = 1.0
        season = self.s.clock.season
        rate *= {"spring": 1.2, "summer": 1.0, "autumn": 0.7, "winter": 0.25}.get(season, 1.0)
        dead = []
        new = {}
        for key, g in list(self.growth.items()):
            x, y, z = (int(v) for v in key.split(","))
            bid = w.get(x, y, z)
            if bid is None:
                continue  # unloaded: catches up when loaded again
            kind = g["kind"]
            age_h = (now - g["t"]) / 50.0 * rate
            if kind == "crop":
                if not bid or SHAPE[bid] != "crop":
                    dead.append(key)
                    continue
                if "wet" not in g:
                    g["wet"] = any(w.get(x + dx, y - 1, z + dz) == WATER for dx in range(-4, 5) for dz in range(-4, 5))
                stage = min(7, int(age_h / (2.5 if g["wet"] else 4.0)))
                if stage > (w.get_meta(x, y, z) & 7):
                    w.set(x, y, z, bid, stage, ("growth", None))
                if stage >= 7:
                    dead.append(key)
            elif kind == "sapling":
                if bid != SAPLING:
                    dead.append(key)
                    continue
                if age_h >= g.get("need", 30.0):
                    if self._grow_tree(x, y, z, g.get("tree", "oak")):
                        dead.append(key)
                    else:
                        g["t"] = now  # no room yet: try again later
            elif kind == "flower":
                if bid != FLOWER:
                    tl = w.get_tile(x, y, z) if bid == SNOW else None
                    if tl and tl.get("type") == "buried" and (tl.get("b") or [[None]])[0][0] == FLOWER:
                        continue  # under the snow: it comes back where it was when the snow melts (weather.py)
                    dead.append(key)
                    continue
                if age_h > 18 and self.rng.random() < 0.02 * rate:
                    child = self._pollinate(x, y, z)
                    if child:
                        new[child] = {"kind": "flower", "t": now}
                        g["t"] = now  # rest before the next seed
        for k in dead:
            self.growth.pop(k, None)
        self.growth.update(new)

    def _pollinate(self, x, y, z):
        """Bees carry pollen: the flower crosses with a neighbour and a seedling sprouts nearby."""
        w = self.s.world
        me = w.get_tile(x, y, z) or {}
        g1 = Genome.from_json(me["genome"]) if me.get("genome") else random_flower(self.rng, w.get_meta(x, y, z))
        mates = []
        for dx in range(-4, 5):
            for dz in range(-4, 5):
                for dy in (-1, 0, 1):
                    if (dx, dy, dz) == (0, 0, 0):
                        continue
                    if w.get(x + dx, y + dy, z + dz) == FLOWER:
                        mates.append((x + dx, y + dy, z + dz))
        if mates:
            mx, my, mz = self.rng.choice(mates)
            mt = w.get_tile(mx, my, mz) or {}
            g2 = Genome.from_json(mt["genome"]) if mt.get("genome") else random_flower(self.rng, w.get_meta(mx, my, mz))
        else:
            g2 = g1
        child = g1.cross(g2, self.rng, mutation=0.04)
        for _ in range(10):
            cx, cz = x + self.rng.randint(-2, 2), z + self.rng.randint(-2, 2)
            for cy in (y, y - 1, y + 1):
                if w.get(cx, cy, cz) == 0 and w.get(cx, cy - 1, cz) in (GRASS, DIRT, FARMLAND):
                    ph = flower_phenotype(child)
                    w.set(cx, cy, cz, FLOWER, self._hue_of(ph["color"]), ("growth", None),
                          tile={"type": "flower", "genome": child.to_json(), "color": ph["color"], "pattern": ph["pattern"]})
                    return "%d,%d,%d" % (cx, cy, cz)
        return None

    def _grow_tree(self, x, y, z, kind):
        w = self.s.world
        rng = random.Random(hash64(self.s.seed, x, y, z, "sapling"))
        if getattr(self.s.wm, "version", 1) >= 2:
            # a world of generation 2 grows the trees of its own forests
            from ..world import flora
            fk = {"oak": "oak_big" if rng.random() < 0.25 else "oak", "birch": "birch", "pine": "spruce", "jungle": "jungle",
                  "acacia": "acacia", "dark": "dark", "maple": "maple_red", "cherry": "cherry", "palm": "palm", "spruce": "spruce",
                  "willow": "willow", "redwood": "redwood"}.get(kind, "oak")
            blocks = flora.tree(fk, rng, max_t=max(8, min(flora.TALLEST.get(fk, 20), 120 - y)))
        else:
            from ..world.terrain import _tree_blocks
            blocks = _tree_blocks(kind if kind in ("oak", "birch", "pine", "jungle", "acacia", "dark") else "oak", rng, 0)
        for dx, dy, dz, blk, meta in blocks:
            cur = w.get(x + dx, y + dy, z + dz)
            if cur is None:
                return False
            if (dx, dy, dz) != (0, 0, 0) and cur != 0 and not B.REPLACEABLE[cur] and not B.IS_LEAVES[cur]:
                if blk in B.LOG.values() and abs(dx) <= 1 and abs(dz) <= 1:
                    return False  # trunk blocked
        for dx, dy, dz, blk, meta in blocks:
            cur = w.get(x + dx, y + dy, z + dz)
            if cur == 0 or cur == SAPLING or (cur is not None and B.REPLACEABLE[cur]):
                w.set(x + dx, y + dy, z + dz, blk, meta, ("growth", None))
        return True

    # ================================================================== combat started by the player
    def attack(self, conn, msg):
        p = self.s.player
        now = self.s.tick_n / 20.0   # real seconds of game loop time
        if now < p.next_attack or not p.body.alive or p.sleeping:
            return
        held = p.held()
        d = I.get(held["k"]) if held else None
        wpn = (d or {}).get("weapon") or {}
        ranged = wpn.get("skill") in ("firearm", "bow") or "firearm" in (d or {}).get("tags", [])
        if ranged:
            ammo = wpn.get("ammo")
            mag = int(wpn.get("mag", 1))
            loaded = p.ammo_loaded.get(held["k"], 0)
            if loaded <= 0:
                have = p.inv.count(ammo) if ammo else 0
                if have <= 0:
                    self._notify(conn, "combat", "Out of ammunition (%s)." % I.name_of({"k": ammo, "n": 1}) if ammo else "Nothing to shoot.")
                    p.next_attack = now + 0.5
                    return
                take = min(mag, have)
                p.inv.remove(ammo, take)
                p.ammo_loaded[held["k"]] = take
                p.next_attack = now + 1.2 + mag * 0.25
                self._notify(conn, "combat", "Reloading...")
                self._send(conn, {"t": "reload", "k": held["k"], "n": take, "time": 1.2 + mag * 0.25})
                self.s.push_inventory(conn)
                return
            p.ammo_loaded[held["k"]] = loaded - 1
        p.weapon_drawn = True if d and d.get("weapon") else p.weapon_drawn
        tid = msg.get("id")
        cd = 0.6
        if tid:
            target = self.s.npcs.combatant(tid)
            if target and math.dist(target["pos"], p.pos) <= (wpn.get("reach", 2.6) + 0.8 if not ranged else wpn.get("reach", 30) + 5):
                cd = self.s.npcs.attack(p, tid)
                skill = wpn.get("skill", "unarmed")
                p.skills[skill] = min(1.0, p.skills.get(skill, 0.15) + 0.004)
            elif ranged:
                self._shot_fx(msg, wpn)
        elif ranged:
            self._shot_fx(msg, wpn)
        else:
            cd = 1.0 / max(0.2, wpn.get("speed", 1.4))
        p.next_attack = now + max(0.2, float(cd or 0.6))
        if held and d and d.get("cat") in ("weapon", "tool") and "d" in held:
            held["d"] -= 1
            if held["d"] <= 0:
                self._take_held(held)
                self._notify(conn, "item", "Your %s breaks." % d["name"])
        self.s.push_inventory(conn)

    def _shot_fx(self, msg, wpn):
        p = self.s.player
        eye = [p.pos[0], p.pos[1] + 1.55, p.pos[2]]
        to = msg.get("aim") or [eye[0] - math.sin(p.yaw) * 30, eye[1] + math.sin(p.pitch) * 30, eye[2] - math.cos(p.yaw) * 30]
        noise = wpn.get("noise", 0.2 if wpn.get("skill") == "bow" else 1.0)
        self.s.npcs.hear_noise(p.pos, noise, "gunshot" if noise > 0.5 else "twang", p.id)
        self.s.app.broadcast({"t": "fx", "kind": "shot", "from": eye, "to": to, "hit": False})

    # ================================================================== realty, fines, party
    def realty(self, conn, msg):
        p = self.s.player
        t = self.s.townreg.town_at(p.pos[0], p.pos[2])
        if not t:
            return self._notify(conn, "world", "There is no town here.")
        houses = []
        for e in self.s.townreg.buildings.get(t["id"], []):
            if e.get("kind") not in ("house", "shack", "farmhouse", "manor") or e["status"] != "built":
                continue
            occupied = bool(e.get("residents")) or bool(e.get("owner"))
            mine = e["key"] == p.home
            if occupied and not mine:
                continue
            beds = len([a for a in e.get("anchors", []) if a["k"] == "bed"])
            price = round(max(120.0, e.get("value", 0) or 0) * (1.0 - min(0.2, p.intimacy.get(t["id"], 0) / 300.0)), 2)
            houses.append({"key": e["key"], "name": e.get("name") or e.get("label") or e["kind"].title(), "kind": e["kind"],
                           "price": price, "beds": beds, "rooms": len(e.get("rooms", [])), "beauty": round(e.get("beauty", 0), 2),
                           "x": (e["x0"] + e["x1"]) // 2, "z": (e["z0"] + e["z1"]) // 2, "mine": mine, "district": e.get("district")})
        houses.sort(key=lambda h: (not h["mine"], h["price"]))
        lots = []
        building = []
        st = self.s.townreg.state.get(t["id"]) or {}
        if not houses and not any(e["status"] in ("lot", "ruin") for e in self.s.townreg.buildings.get(t["id"], [])):
            self.s.townreg.edge_lots(t["id"], 3)
        for proj in st.get("projects", []):
            if proj.get("owner") == p.id:
                bp = self.s.townreg.project_blueprint(proj)
                building.append({"key": proj["key"], "progress": proj["progress"], "total": len(bp.ordered()), "kind": proj["kind"]})
        for e in self.s.townreg.buildings.get(t["id"], []):
            if e["status"] not in ("lot", "ruin") or e.get("kind") in ("mega", "plaza", "graveyard"):
                continue
            w_, d_ = e["x1"] - e["x0"] + 1, e["z1"] - e["z0"] + 1
            if min(w_, d_) < 9:
                continue
            size = w_ * d_
            base = round(max(30.0, e.get("value", 30.0) * (0.6 if e["status"] == "ruin" else 1.0)) *
                         (1.0 - min(0.2, p.intimacy.get(t["id"], 0) / 300.0)), 2)
            lots.append({"key": e["key"], "price": base, "size": size, "w": e["x1"] - e["x0"] + 1, "d": e["z1"] - e["z0"] + 1,
                         "district": e.get("district"), "x": (e["x0"] + e["x1"]) // 2, "z": (e["z0"] + e["z1"]) // 2,
                         "ruin": e["status"] == "ruin", "build": [round(140.0 + 110.0 * k * k, 2) for k in (1, 2, 3)]})
        lots.sort(key=lambda l: math.hypot(l["x"] - p.pos[0], l["z"] - p.pos[2]))
        self._send(conn, {"t": "realty", "town": t["name"], "tid": t["id"], "houses": houses[:40], "lots": lots[:24], "building": building,
                          "home": p.home, "wallet": p.wallet})

    def commission(self, conn, msg):
        p = self.s.player
        e = self.s.townreg.by_key.get(msg.get("key"))
        if not e or e["status"] not in ("lot", "ruin"):
            return self._notify(conn, "world", "That lot is no longer available.")
        tid = e["key"].split(":")[0]
        t = self.s.town_by_id.get(tid)
        tier = max(1, min(3, int(msg.get("tier", 1))))
        base = round(max(30.0, e.get("value", 30.0) * (0.6 if e["status"] == "ruin" else 1.0)) *
                     (1.0 - min(0.2, p.intimacy.get(tid, 0) / 300.0)), 2)
        total = base + round(140.0 + 110.0 * tier * tier, 2)
        if p.wallet < total:
            return self._notify(conn, "money", "You need %.2f for the lot and the builders." % total)
        proj = self.s.townreg.commission(tid, e["key"], p.id, tier, msg.get("style"))
        if not proj:
            return self._notify(conn, "world", "The builders can't start here.")
        p.wallet -= total
        st = self.s.townreg.state.get(tid)
        if st is not None:
            st["treasury"] = st.get("treasury", 0.0) + total * 0.6
            st["stock"]["wood"] = st["stock"].get("wood", 0.0) + total * 0.1
        p.inv.add(I.make("deed", 1, name="Deed: lot in %s" % (t["name"] if t else "town"), plot=e["key"]))
        p.add_rep([tid], 4, "builder", 0.05)
        self._notify(conn, "money", "You paid %.2f. The builders of %s will raise your house." % (total, t["name"] if t else "the town"))
        self.s.push_inventory(conn)
        self.realty(conn, msg)

    def realty_buy(self, conn, msg):
        p = self.s.player
        e = self.s.townreg.by_key.get(msg.get("key"))
        if not e or e.get("residents") or e.get("owner"):
            return self._notify(conn, "world", "That house is not for sale.")
        t = self.s.town_by_id.get(e["key"].split(":")[0])
        price = round(max(120.0, e.get("value", 0) or 0) * (1.0 - min(0.2, p.intimacy.get(t["id"], 0) / 300.0)), 2) if t else 999
        if p.wallet < price:
            return self._notify(conn, "money", "You need %.2f to buy this house." % price)
        if p.home:
            old = self.s.townreg.by_key.get(p.home)
            if old:
                old["owner"] = None
                old["residents"] = [r for r in old.get("residents", []) if r != p.id]
        p.wallet -= price
        e["owner"] = p.id
        e["residents"] = [p.id]
        p.home = e["key"]
        st = self.s.townreg.state.get(t["id"]) if t else None
        if st is not None:
            st["treasury"] = st.get("treasury", 0.0) + price
        p.inv.add(I.make("deed", 1, name="Deed: %s" % (e.get("name") or "House"), plot=e["key"]))
        p.inv.add(I.make("house_key", 1, plot=e["key"]))
        beds = [a for a in e.get("anchors", []) if a["k"] == "bed"]
        if beds:
            bp = beds[0]["p"]
            p.spawn = [bp[0] + 0.5, bp[1] + 0.6, bp[2] + 0.5]
        p.add_rep([t["id"] if t else None], 3, "merchant", 0.02)
        self._notify(conn, "money", "You bought the house for %.2f. Welcome home!" % price)
        self.s.push_inventory(conn)
        self.realty(conn, msg)

    def pay_fine(self, conn, msg):
        p = self.s.player
        t = self.s.townreg.town_at(p.pos[0], p.pos[2])
        if not t:
            return
        r = p.rep_entry(t["id"])
        owed = max(p.bounty, max(0.0, -r["score"]) * 2.0)
        if owed <= 0:
            return self._notify(conn, "world", "The guards have nothing against you.")
        if p.wallet < owed:
            return self._notify(conn, "money", "Your fine is %.2f - you can't pay it." % owed)
        p.wallet -= owed
        p.bounty = 0.0
        r["score"] = max(r["score"], 0.0)
        for tag in ("thief", "thug", "enemy"):
            r["tags"].pop(tag, None)
        st = self.s.townreg.state.get(t["id"])
        if st is not None:
            st["treasury"] = st.get("treasury", 0.0) + owed
        self._notify(conn, "world", "You pay %.2f. The guards consider the matter settled." % owed)

    def party_view(self, conn):
        p = self.s.player
        npcs = self.s.npcs
        members = []
        for nid in p.party:
            n = npcs.active.get(nid)
            sm = npcs.index.get(nid, {})
            if n:
                members.append({"id": nid, "name": n.name, "hp": round(n.body.health(), 2), "prof": n.profession,
                                "act": n.d.get("activity"), "dist": round(math.dist(n.pos, p.pos), 1), "wait": bool(n.d.get("party_wait")),
                                "rel": npcs.rel_view(n), "mood": n.mind.mood(), "age": round(n.age, 1)})
            else:
                members.append({"id": nid, "name": sm.get("name", nid), "hp": None, "prof": sm.get("prof"), "act": "away",
                                "dist": None, "wait": True, "rel": None})
        pets = []
        for c in self.s.creatures.items.values():
            if c.owner == p.id:
                pets.append({"id": c.id, "name": c.name or c.species, "species": c.species, "hp": round(c.body.health(), 2),
                             "dist": round(math.dist(c.pos, p.pos), 1), "stay": bool(getattr(c, "stay", False))})
        self._send(conn, {"t": "party", "members": members, "pets": pets, "tags": p.tags, "rep": self._rep_view()})

    def _rep_view(self):
        p = self.s.player
        out = []
        for key, r in p.rep.items():
            t = self.s.town_by_id.get(key)
            civ = None if t else next((c for c in self.s.hist.civs if c["id"] == key), None)
            out.append({"key": key, "name": t["name"] if t else (civ["name"] if civ else str(key)), "score": round(r["score"], 1),
                        "standing": p.standing(key), "tags": {k: round(v, 2) for k, v in r["tags"].items()}})
        out.sort(key=lambda r: -abs(r["score"]))
        return out[:30]

    def party_cmd(self, conn, msg):
        p = self.s.player
        cmd = msg.get("cmd")
        eid = msg.get("id")
        n = self.s.npcs.active.get(eid)
        if n and eid in p.party:
            if cmd == "wait":
                n.d["party_wait"] = True
                self.s.npcs.say(n, "I'll wait here.")
            elif cmd == "follow":
                n.d["party_wait"] = False
                self.s.npcs.say(n, "Right behind you.")
            elif cmd == "dismiss":
                self.s.npcs.player_talk(n, "You can stay here for now, stop following me.", conn)
        else:
            c = self.s.creatures.get(eid)
            if c and c.owner == p.id:
                if cmd == "wait":
                    c.stay = True
                elif cmd == "follow":
                    c.stay = False
                elif cmd == "release":
                    c.owner = None
                    p.pets = [x for x in p.pets if x.get("id") != c.id]
        self.party_view(conn)

    # ================================================================== admin console
    def admin(self, conn, msg):
        s = self.s
        p = s.player
        op = msg.get("op")
        clock = s.clock
        g = s.app.settings.setdefault("gameplay", {})
        if op == "time":
            hour = float(msg.get("hour", 12)) % 24.0
            day = clock.day
            if hour < clock.hour - 0.01 and msg.get("forward", True):
                day += 1
            clock.t = ((day + hour / 24.0) - 0.25) * 1200.0
        elif op == "scale":
            v = max(0.0, min(200.0, float(msg.get("v", 1.0))))
            clock.scale = v
            g["time_scale"] = v
        elif op == "pause":
            clock.paused = bool(msg.get("on"))
        elif op == "season":
            i = msg.get("i")
            clock.season_override = int(i) if i not in (None, "", "none") else None
            g["season"] = clock.season_override
        elif op == "season_lock":
            i = msg.get("i")
            clock.season_lock = int(i) if i not in (None, "", "none") else None
            g["season_lock"] = clock.season_lock
        elif op == "bright_night":
            clock.bright_night = bool(msg.get("on"))
            g["bright_night"] = clock.bright_night
        elif op == "aging":
            s.aging = bool(msg.get("on"))
            g["aging"] = s.aging
        elif op == "god":
            p.body.god = bool(msg.get("on"))
            if p.body.god:
                p.body.full_heal()
        elif op == "heal":
            p.body.full_heal()
            p.body.hunger = p.body.thirst = 0.0
            p.body.energy = 1.0
        elif op == "give":
            k = msg.get("k")
            n = max(1, min(999, int(msg.get("n", 1))))
            if k and k.startswith("cloth:") and k.split(":", 1)[1] in C.CLOTHES:
                p.inv.add(C.garment(k.split(":", 1)[1], self.rng, 1))
            elif I.get(k):
                left = p.inv.add(I.make(k, n))
                if left:
                    s._throw(left)
            s.push_inventory(conn)
        elif op == "money":
            p.wallet = max(0.0, p.wallet + float(msg.get("v", 100)))
        elif op == "tp":
            pos = msg.get("pos")
            if pos and len(pos) == 3:
                p.pos = [float(pos[0]), float(pos[1]), float(pos[2])]
                s.send(conn, {"t": "correct", "pos": p.pos, "respawn": True})
        elif op == "tp_town":
            t = s.town_by_id.get(msg.get("id"))
            if t:
                x, y, z = s.townreg.spawn_point(t)
                p.pos = [x + 0.5, y + 0.05, z + 0.5]
                s.send(conn, {"t": "correct", "pos": p.pos, "respawn": True})
        elif op == "spawn":
            sp = msg.get("sp")
            from .creatures import SPECIES
            if sp in SPECIES:
                fx, fz = -math.sin(p.yaw), -math.cos(p.yaw)
                c = s.creatures.add(sp, [p.pos[0] + fx * 3, p.pos[1] + 0.5, p.pos[2] + fz * 3])
                if msg.get("tame"):
                    c.owner = p.id
                    c.tamed = True
        elif op == "event":
            s.director._spawn_event(msg.get("kind"))
        elif op == "kill_hostiles":
            for c in list(s.creatures.items.values()):
                if c.hostile and c.alive and math.dist(c.pos, p.pos) < 64:
                    s.creatures.kill(c, p.id)
        elif op == "clear_bounty":
            p.bounty = 0.0
            for r in p.rep.values():
                r["score"] = max(0.0, r["score"])
        elif op == "skills":
            v = clamp(float(msg.get("v", 1.0)))
            for k in p.skills:
                p.skills[k] = v
        elif op == "weather":
            s.weather.on_message(conn, dict(msg.get("w") or {}, t="weather_set"))
        s.app.save_settings()
        s.app.broadcast({"t": "hud", "hud": p.hud(), "clock": clock.state(), "weather": s.weather.state(p.pos)})
        s.push_inventory(conn)

    # ================================================================== protocol
    def on_message(self, conn, msg):
        t = msg.get("t")
        p = self.s.player
        if t == "use_block":
            if p.sleeping:
                return True
            self.use_block(conn, msg)
            return True
        if t == "close":
            if p.open and p.open.get("kind") == "container":
                pass
            p.open = None
            return True
        if t == "craft":
            self.craft(conn, msg)
            return True
        if t == "station_upgrade":
            self.upgrade_station(conn, msg)
            return True
        if t == "station_open":
            pos = msg.get("pos")
            if pos:
                x, y, z = (int(v) for v in pos)
                bid = self.s.world.get(x, y, z)
                if bid and B.IS_STATION[bid] and self._reach(x, y, z, 7.0):
                    self.open_station(conn, x, y, z, bid)
            return True
        if t == "wake":
            self.wake(conn)
            return True
        if t == "stand":
            self.stand(conn)
            return True
        if t == "weapon":
            p.weapon_drawn = bool(msg.get("drawn"))
            return True
        if t == "attack":
            self.attack(conn, msg)
            return True
        if t == "realty":
            self.realty(conn, msg)
            return True
        if t == "realty_buy":
            self.realty_buy(conn, msg)
            return True
        if t == "commission":
            self.commission(conn, msg)
            return True
        if t == "pay_fine":
            self.pay_fine(conn, msg)
            return True
        if t == "party_view":
            self.party_view(conn)
            return True
        if t == "party_cmd":
            self.party_cmd(conn, msg)
            return True
        if t == "write":
            self.write(conn, msg)
            return True
        if t == "sign_write":
            self.sign_write(conn, msg)
            return True
        if t == "admin":
            self.admin(conn, msg)
            return True
        if t == "news_all":
            return False
        return False

    def on_join(self, conn):
        p = self.s.player
        if p.sleeping:
            self.wake(conn)
        p.sitting = None
        p.open = None
