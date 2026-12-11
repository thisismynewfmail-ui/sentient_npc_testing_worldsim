"""A running world: creation, loading, the simulation loop and the client protocol."""
import gc
import json
import math
import os
import pickle
import queue
import random
import threading
import time
import traceback
from ..persist import writer
from ..core import errors
import zlib

from .. import VERSION
from ..core.rng import hash64, clamp
from ..world import blocks as B
from ..world.genesis import create_world
from ..world.worldmap import WorldMap, map_png_bytes, BIOMES, BIOME_INFO
from ..world.history import History
from ..world.chunk import CS, H
from ..items import items as I
from ..items import clothing as C
from .world import World
from .clock import Clock
from .player import Player
from .entities import EntityManager

TICK = 0.05
b = B.bid


def _dump(path, obj):
    writer.write_json(path, obj)          # encoded now, written by the background writer


def _load(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def facing_from_yaw(yaw):
    dx, dz = -math.sin(yaw), -math.cos(yaw)
    if abs(dx) > abs(dz):
        return 1 if dx > 0 else 3
    return 0 if dz < 0 else 2


# ---------------------------------------------------------------------------
def create_session(app, save_dir, name, seed, size, options, progress):
    os.makedirs(save_dir, exist_ok=True)
    progress("Shaping the land", 0.02)
    # world options (terrain, era, settlements... sentient/world/options.py) travel in options["world"]
    from ..world import options as WO
    wopts = WO.normalize(options.get("world"))
    wm, hist, dt = create_world(seed, size, progress=lambda l, f: progress(l, 0.02 + 0.45 * f), options=wopts)
    options = {k: v for k, v in options.items() if k != "world"}
    meta = {"name": name, "seed": seed, "size": size, "created": time.time(), "last_played": time.time(), "version": VERSION,
            "towns": len(hist.towns), "options": options, "world_options": wopts, "world_type": WO.summary(wopts)}
    sess = Session(app, save_dir, meta, wm, hist, fresh=True)
    sess.genesis(options, progress)
    sess.save()
    return sess


def load_session(app, save_dir, progress):
    progress("Reading the chronicle", 0.05)
    meta = _load(os.path.join(save_dir, "world.json"))
    if not meta:
        raise RuntimeError("missing world.json in " + save_dir)
    with open(os.path.join(save_dir, "map.json"), "r", encoding="utf-8") as f:
        wm = WorldMap.from_features(json.load(f))
    progress("Recalling history", 0.25)
    hd = _load(os.path.join(save_dir, "history.json"))
    if hd is None:
        raise RuntimeError("missing history.json in " + save_dir)
    if int(hd.get("version", 1) or 1) >= 2:
        from ..world.history2 import History2
        hist = History2.from_json(hd, wm)
    else:
        hist = History.from_json(hd, wm)
    sess = Session(app, save_dir, meta, wm, hist, fresh=False)
    progress("Waking the world", 0.6)
    sess.restore(progress)
    progress("Ready", 1.0)
    return sess


# ---------------------------------------------------------------------------
class Session:
    def __init__(self, app, save_dir, meta, wm, hist, fresh):
        self.app = app
        self.dir = save_dir
        self.meta = meta
        self.seed = meta["seed"]
        self.wm = wm
        self.hist = hist
        self.towns = hist.towns
        self.town_by_id = {t["id"]: t for t in self.towns}
        self.clock = Clock(meta.get("clock", {}).get("t", 0.0)) if not fresh else Clock(0.0)
        if not fresh and meta.get("clock"):
            self.clock = Clock.from_json(meta["clock"])
        self.world = World(save_dir, self.seed, wm, self.towns)
        self.world.listeners.append(self._on_block)
        self.world.tile_listeners.append(self._on_tile)
        self.world.chunk_listeners.append(self._on_chunk)
        self.player = Player()
        self.entities = EntityManager(self)
        self.inbox = queue.Queue()
        self.running = False
        self.thread = None
        self.tick_n = 0
        self.rng = random.Random(hash64(self.seed, "session"))
        self.outbox_blocks = []
        self.lock = threading.RLock()
        self.perf = {"tick_ms": 0.0, "ticks": 0}
        self.last_save = time.time()
        self.subsystems = []          # objects with step(dt) / to_json / etc. registered by later modules
        self.chunk_hooks = []         # callables(chunk) run in the game thread when chunks arrive
        self._chunk_q = queue.Queue()
        self.chat_log = []
        self.mature_ack = False       # the joining browser acknowledged the 18+ notice (join message; never saved: ai/rating.py)
        self.apply_settings(app.settings)
        self._init_subsystems(fresh)

    # ------------------------------------------------------------------ subsystems
    def _init_subsystems(self, fresh):
        from .weather import Weather
        from .towns import TownRegistry
        from .npcs import NPCManager
        from ..econ.market import Economy
        from .director import Director
        from .creatures import CreatureManager
        from .interact import Interact
        self.weather = Weather(self)
        self.townreg = TownRegistry(self)
        self.economy = Economy(self)
        self.npcs = NPCManager(self)
        self.creatures = CreatureManager(self)
        self.director = Director(self)
        self.interact = Interact(self)
        self.subsystems = [self.weather, self.townreg, self.economy, self.npcs, self.creatures, self.director, self.interact]
        # explorers v2: guilds and expeditions, terrain perception, long-journey routes (see sim/explorers.py)
        from .explorers import Explorers
        self.explorers = Explorers(self)
        self.subsystems.append(self.explorers)
        # fast travel between visited towns, and the time the journey takes (see sim/travel.py)
        from .travel import Travel
        self.travel = Travel(self)
        self.subsystems.append(self.travel)
        # the NPC Display Stand: its field, the people held in it (see sim/display.py)
        from .display import DisplayStands
        self.displays = DisplayStands(self)
        self.subsystems.append(self.displays)

    def apply_settings(self, s):
        g = s.get("gameplay", {})
        self.clock.bright_night = bool(g.get("bright_night", False))
        self.clock.scale = float(g.get("time_scale", 1.0) or 1.0)
        sl = g.get("season_lock")
        self.clock.season_lock = int(sl) if sl not in (None, "", "none") else None
        so = g.get("season")
        self.clock.season_override = int(so) if so not in (None, "", "none") else None
        self.aging = bool(g.get("aging", True))
        self.grave_zombies = bool(g.get("grave_zombies", False))      # the dead rising from graveyards and crypts at night
        self.view_distance = int(s.get("graphics", {}).get("view_distance", 7))

    # ------------------------------------------------------------------ genesis / persistence
    def genesis(self, options, progress):
        rng = random.Random(hash64(self.seed, "genesis"))
        town = self.townreg.start_town(rng, options.get("start"))
        # the largest worlds (world options LAZY_SIZE): only the towns around where you start - and the capitals - are
        # surveyed and peopled now; the rest sleep until someone comes near (TownRegistry.wake)
        only = None
        from ..world.options import LAZY_SIZE
        if self.wm.size >= LAZY_SIZE and town is not None:
            from .towns import HOME_RADIUS
            only = {t["id"] for t in self.towns if t.get("capital") or
                    math.hypot(t["x"] - town["x"], t["z"] - town["z"]) < HOME_RADIUS}
            only.add(town["id"])
        progress("Planning towns", 0.5)
        self.townreg.genesis(lambda l, f: progress(l, 0.5 + 0.2 * f), only=only)
        progress("Economy", 0.72)
        self.economy.genesis()
        progress("Raising the people", 0.74)
        self.npcs.genesis(lambda l, f: progress(l, 0.74 + 0.2 * f), only=only)
        progress("Choosing where you wake", 0.95)
        self.player = Player(name=options.get("player_name", "Wanderer"))
        self.player.starter_kit(town["culture"] if town else "hearth", rng)
        wild = self._wild_spawn(town, rng) if (town and options.get("start") == "wilderness") else None
        if wild is not None:
            x, y, z = wild                         # (world option: you wake in the wilderness, a walk from the nearest town)
        elif town:
            x, y, z = self.townreg.spawn_point(town)
        else:
            x, z = self.wm.size // 2, self.wm.size // 2
            y = self.wm.column(x, z)[0] + 1
        self.player.pos = [x + 0.5, y + 0.05, z + 0.5]
        self.player.spawn = list(self.player.pos)
        self.meta["player_town"] = town["name"] if town else None
        self.meta["start_town"] = town["id"] if town else None
        if options.get("party", True) and town:
            self.npcs.create_party(town, self.player, rng)
        self.director.genesis()
        _dump(os.path.join(self.dir, "map.json"), self.wm.to_features())
        _dump(os.path.join(self.dir, "history.json"), self.hist.to_json())
        progress("World ready", 1.0)

    def _wild_spawn(self, town, rng):
        """A spot in the open country 120-260 blocks from a town, on dry, level ground away from every town - by a road
        when there is one."""
        wm = self.wm
        best = None
        for k in range(160):
            a = rng.random() * math.tau
            d = rng.uniform(120, 260)
            x, z = int(town["x"] + math.cos(a) * d), int(town["z"] + math.sin(a) * d)
            if not (40 < x < wm.size - 40 and 40 < z < wm.size - 40):
                continue
            h, b, info = wm.column(x, z)
            if info and (info.get("water") is not None or info.get("site") is not None or info.get("lava") is not None
                         or info.get("ice")):
                continue
            if h <= 48 or any(math.hypot(t["x"] - x, t["z"] - z) < t["r"] * 1.4 + 20 for t in self.towns):
                continue
            hs = [wm.column(x + dx, z + dz)[0] for dx, dz in ((3, 0), (-3, 0), (0, 3), (0, -3))]
            if max(hs) - min(hs) > 2:
                continue
            score = (2.0 if info and info.get("road") is not None else 0.0) + rng.random()
            if best is None or score > best[0]:
                best = (score, x, h + 1, z)
            if score >= 2.0:
                break
        return best[1:] if best else None

    def restore(self, progress):
        pdata = _load(os.path.join(self.dir, "player.json"))
        if pdata:
            self.player = Player.from_json(pdata)
        self.entities.load(_load(os.path.join(self.dir, "entities.json"), []))
        for sub in self.subsystems:
            if hasattr(sub, "restore"):
                sub.restore()

    def save(self, lock_timeout=None):
        # quitting must not hang if the game thread is wedged: after lock_timeout, save without the lock
        got = self.lock.acquire(timeout=lock_timeout) if lock_timeout else self.lock.acquire()
        if not got:
            print("save: the game loop did not let go - saving anyway")
        try:
            return self._save_locked()
        finally:
            if got:
                self.lock.release()

    def _save_locked(self):
        tr = getattr(self, "travel", None)
        if tr is not None and tr.job is not None:
            tr.finish_now()                    # a save on the road: arrive first, so nothing is saved half-way there
        self.meta["last_played"] = time.time()
        self.meta["clock"] = self.clock.to_json()
        self.meta["day"] = self.clock.day
        self.meta["time_label"] = self.clock.label()
        self.meta["npcs"] = self.npcs.count() if hasattr(self, "npcs") else 0
        self.meta["version"] = VERSION
        _dump(os.path.join(self.dir, "world.json"), self.meta)
        _dump(os.path.join(self.dir, "player.json"), self.player.to_json())
        _dump(os.path.join(self.dir, "entities.json"), self.entities.to_json())
        for sub in self.subsystems:
            if hasattr(sub, "save"):
                try:
                    sub.save()
                except Exception:
                    errors.report("saving " + type(sub).__name__)
        n = self.world.save()
        self.last_save = time.time()
        return n

    # ------------------------------------------------------------------ loop
    def start(self):
        if self.running:
            return
        self.running = True
        self.thread = threading.Thread(target=self._loop, name="game", daemon=True)
        self.thread.start()

    def stop(self):
        self.running = False
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(timeout=5)
        gc.unfreeze()                  # what this world kept out of the collector's way can be collected again (see _gc_settle)
        # the map's last view and marker, sent as the map closed just before "Save & quit", go into the save too (the
        # other messages wait in the inbox as they were; never wait long for a wedged game thread's lock)
        if self.lock.acquire(timeout=2.0):
            try:
                keep = []
                while True:
                    try:
                        item = self.inbox.get_nowait()
                    except queue.Empty:
                        break
                    msg = item[1]
                    if isinstance(msg, dict) and msg.get("t") in ("map_view", "map_marker", "map_bookmark"):
                        try:
                            self._handle(item[0], msg)
                        except Exception:
                            errors.report("handling a %r message" % msg.get("t"))
                    else:
                        keep.append(item)
                for item in keep:
                    self.inbox.put(item)
            finally:
                self.lock.release()

    def shutdown(self):
        for sub in self.subsystems:
            if hasattr(sub, "shutdown"):
                try:
                    sub.shutdown()
                except Exception:
                    errors.report("shutting down " + type(sub).__name__)
        self.world.shutdown()

    @staticmethod
    def _gc_settle():
        """Python's full garbage collection walks every object the game holds (the world, its towns, the people:
        about 170,000 in a big town) and stops the game thread for 50-80 ms - more on a slower machine - at a moment
        of its own choosing, every 20 s or so: a missed snapshot or two, and everyone on screen freezes and then jumps.
        Instead, the full collection is run at moments where a pause goes unnoticed (the world just loaded, an
        autosave), and what is left is frozen out of the collector's way (gc.freeze); the collections in between only
        walk what was made since, a few ms.  Everything is still freed when nothing refers to it any more."""
        gc.unfreeze()
        gc.collect()
        gc.freeze()

    def _loop(self):
        try:
            self._gc_settle()
        except Exception:
            errors.report("settling the garbage collector")
        nxt = time.perf_counter()
        while self.running:
            now = time.perf_counter()
            if now < nxt:
                time.sleep(min(0.01, nxt - now))
                continue
            nxt += TICK
            if now - nxt > 0.5:
                nxt = now + TICK  # we fell far behind: drop ticks instead of spiralling
            t0 = time.perf_counter()
            try:
                with self.lock:
                    self._tick(TICK)
            except Exception:
                errors.report("the game tick")
            ms = (time.perf_counter() - t0) * 1000
            self.perf["tick_ms"] = self.perf["tick_ms"] * 0.95 + ms * 0.05
            self.perf["ticks"] += 1

    def _tick(self, dt):
        self.tick_n += 1
        # inbound messages
        while True:
            try:
                conn, msg = self.inbox.get_nowait()
            except queue.Empty:
                break
            try:
                self._handle(conn, msg)
            except Exception:
                errors.report("handling a %r message" % (msg.get("t") if isinstance(msg, dict) else type(msg).__name__))
        # chunks that arrived from the generators
        while True:
            try:
                ch = self._chunk_q.get_nowait()
            except queue.Empty:
                break
            for fn in self.chunk_hooks:
                try:
                    fn(ch)
                except Exception:
                    errors.report("a chunk hook")
        tr = getattr(self, "travel", None)
        if tr is not None and tr.job is not None:
            # on the road: the world waits while the journey's hours are worked through (sim/travel.py)
            tr.transit_step(dt)
            if self.tick_n % 10 == 0:
                p = self.player
                self.app.broadcast({"t": "hud", "hud": p.hud(), "clock": self.clock.state(), "weather": self.weather.state(p.pos)})
            return
        self.clock.advance(dt)
        p = self.player
        # player physiology
        env = self.weather.env_at(p.pos) if hasattr(self, "weather") else {}
        env["warmth"] = C.outfit_warmth(p.outfit)
        env["exertion"] = 0.8 if p.sprint else 0.15
        if p.gamemode == "creative":
            p.hold_full()
        elif p.body.god:
            p.body.hunger = p.body.thirst = 0.0
        ev = p.body.tick(dt * self.clock.scale, env, game_hours=dt * self.clock.scale / 50.0)
        if p.gamemode == "creative":
            p.hold_full()
        for e in ev:
            self.notify("body", e)
        self.entities.step(dt)
        self._pickups()
        for sub in self.subsystems:
            try:
                sub.step(dt)
            except Exception:
                errors.report("the %s step" % type(sub).__name__)
        # outbound
        if self.outbox_blocks:
            blocks, self.outbox_blocks = self.outbox_blocks, []
            self.app.broadcast({"t": "blocks", "list": blocks})
        if self.tick_n % 2 == 0:
            self._send_entities()
        if self.tick_n % 10 == 0:
            self.app.broadcast({"t": "hud", "hud": p.hud(), "clock": self.clock.state(), "weather": self.weather.state(p.pos)})
        if self.tick_n % 200 == 0:
            self._maintain_chunks()
        autosave = self.app.settings.get("gameplay", {}).get("autosave_minutes", 5)
        if autosave and time.time() - self.last_save > autosave * 60:
            try:
                self.save()
                self.notify("system", "World saved")
            except Exception:
                errors.report("the autosave")
            try:
                self._gc_settle()              # the save has stopped the game a moment already: collect in the same pause
            except Exception:
                errors.report("settling the garbage collector")

    def _on_chunk(self, ch):
        self._chunk_q.put(ch)

    def _maintain_chunks(self):
        centers = [(int(self.player.pos[0]) >> 4, int(self.player.pos[2]) >> 4)]
        centers += self.npcs.active_chunk_centers()
        self.world.unload_far(centers, max(10, self.view_distance + 4))

    # ------------------------------------------------------------------ protocol
    def on_message(self, conn, msg):
        self.inbox.put((conn, msg))

    def on_disconnect(self, conn):
        pass

    def send(self, conn, msg):
        if conn and conn.get("ws"):
            conn["ws"].send_json(msg)

    def notify(self, kind, text, extra=None):
        m = {"t": "notify", "kind": kind, "text": text}
        if extra:
            m.update(extra)
        self.app.broadcast(m)

    def _handle(self, conn, msg):
        t = msg.get("t")
        tr = getattr(self, "travel", None)
        if tr is not None and tr.job is not None and not tr.allowed(t):
            return None                        # on the road: nothing happens where you were (sim/travel.py)
        h = getattr(self, "_m_" + str(t), None)
        if h is not None:
            return h(conn, msg)
        for sub in self.subsystems:
            fn = getattr(sub, "on_message", None)
            if fn and fn(conn, msg):
                return
        return None

    def _m_join(self, conn, msg):
        self.mature_ack = bool(msg.get("mature"))        # the 18+ notice acknowledged in this browser (ai/rating.py)
        conn["player"] = self.player.id
        self.send(conn, {"t": "welcome", "world": self.meta["name"], "seed": self.seed, "size": self.wm.size,
                         "player": self.player_state(), "clock": self.clock.state(), "weather": self.weather.state(self.player.pos),
                         "sea": 47, "height": H, "view": self.view_distance, "favorite": self.player.favorite_npc})
        self.send(conn, {"t": "inv", "inv": self.player.inv.to_json(), "outfit": self.player.outfit, "hotbar": self.player.hotbar,
                         "wallet": self.player.wallet, "grid": self.player.grid})
        for sub in self.subsystems:
            fn = getattr(sub, "on_join", None)
            if fn:
                fn(conn)
        self.npcs.check_capsules()
        self.send_capsules(conn)
        if self.player.leash:
            self.send(conn, {"t": "leash", "id": self.player.leash, "len": self.npcs.COLLAR_LEN})
        self.send_waypoint(conn)

    # ------------------------------------------------------------------ the NPC Collar
    def _m_collar(self, conn, msg):
        """The NPC Collar used on someone (right-click while holding it): on, off, or pick the chain up again."""
        if not self.player.body.alive:
            return
        self.npcs.collar_toggle(conn, msg.get("id"))

    def _m_collar_hook(self, conn, msg):
        """The chain in hand, right-click a block: fix it to a hook there."""
        if self.player.body.alive:
            try:
                self.npcs.collar_hook(conn, int(msg["x"]), int(msg["y"]), int(msg["z"]), msg.get("face", 2))
            except (KeyError, TypeError, ValueError):
                pass

    def _m_collar_unhook(self, conn, msg):
        """Right-click the hook (or the chain on the wall): take the chain back."""
        if self.player.body.alive:
            self.npcs.collar_unhook(conn, msg.get("id"))

    def _m_collar_tug(self, conn, msg):
        """A sharp yank on the collar chain (the attack button with it in hand)."""
        if self.player.body.alive:
            self.npcs.collar_tug()

    # ------------------------------------------------------------------ creative mode (F4) and capsules (J)
    def _m_creative(self, conn, msg):
        p = self.player
        on = bool(msg.get("on", p.gamemode != "creative"))
        if on and p.gamemode != "creative":
            p.god_before = p.body.god
            p.gamemode = "creative"
            p.hold_full()
            self.send(conn, {"t": "notify", "kind": "system", "text": "Creative mode: your needs and health stay full. "
                                                                         "Look at someone and press J to catch them in a capsule; J again sets them down."})
        elif not on and p.gamemode == "creative":
            p.gamemode = "survival"
            p.flying = False
            p.body.god = bool(getattr(p, "god_before", False))
            self.send(conn, {"t": "notify", "kind": "system", "text": "Survival mode."})
        self.send(conn, {"t": "hud", "hud": p.hud(), "clock": self.clock.state(), "weather": self.weather.state(p.pos)})
        self.send_capsules(conn)

    def send_capsules(self, conn=None):
        lst = [{"id": c["id"], "name": c.get("name"), "app": c.get("app")} for c in self.player.capsules]
        m = {"t": "capsules", "list": lst, "creative": self.player.gamemode == "creative"}
        if conn is not None:
            self.send(conn, m)
        else:
            self.app.broadcast(m)

    def _m_capsule(self, conn, msg):
        p = self.player
        if p.gamemode != "creative":
            return self.send(conn, {"t": "notify", "kind": "info", "text": "Capsules work in creative mode (F4)."})
        op = msg.get("op")
        if op == "capture":
            n = self.npcs.active.get(msg.get("id"))
            if n is None or not n.alive or math.dist(n.pos, p.pos) > 12:
                return self.send(conn, {"t": "notify", "kind": "info", "text": "Nobody within reach to catch."})
            res = self.npcs.capture(n.id)
            if res == "full":
                return self.send(conn, {"t": "notify", "kind": "info", "text": "The canister is full (%d capsules)." % self.npcs.CAPSULE_MAX})
            if res:
                self.send(conn, {"t": "notify", "kind": "system", "text": "%s is in a capsule." % res["name"]})
        elif op == "release":
            try:
                cell = (int(msg["x"]), int(msg["y"]), int(msg["z"]))
            except (KeyError, TypeError, ValueError):
                return
            if not p.capsules:
                return
            if math.dist((cell[0] + 0.5, cell[1], cell[2] + 0.5), p.pos) > 16:
                return self.send(conn, {"t": "notify", "kind": "info", "text": "Too far away to set them down."})
            n = self.npcs.release_capsule(cell, msg.get("id"))
            if n is None:
                return self.send(conn, {"t": "notify", "kind": "info", "text": "There's no room to set anyone down there."})
        elif op == "display":
            # J at an NPC Display Stand: the chosen capsule's person into its field (sim/display.py)
            try:
                cell = (int(msg["x"]), int(msg["y"]), int(msg["z"]))
            except (KeyError, TypeError, ValueError, OverflowError):
                return
            self.displays.place_from_capsule(conn, cell, msg.get("id"))
        self.send_capsules()

    def player_state(self):
        p = self.player
        return {"id": p.id, "name": p.name, "pos": p.pos, "yaw": p.yaw, "pitch": p.pitch, "hud": p.hud(), "party": p.party,
                "tags": p.tags, "home": p.home, "gamemode": p.gamemode}

    def _m_input(self, conn, msg):
        p = self.player
        pos = msg.get("p")
        if not pos or len(pos) != 3:
            return
        if p.sleeping or p.sitting:
            p.yaw = float(msg.get("yaw", p.yaw))
            p.pitch = float(msg.get("pitch", p.pitch))
            return
        x, y, z = float(pos[0]), float(pos[1]), float(pos[2])
        if not all(math.isfinite(v) for v in (x, y, z)):
            return
        # basic validation: no teleporting (except admin noclip), not inside solid blocks
        dx, dy, dz = x - p.pos[0], y - p.pos[1], z - p.pos[2]
        dist = math.sqrt(dx * dx + dy * dy + dz * dz)
        admin = bool(msg.get("noclip"))
        if dist > 12 and not admin and not msg.get("respawn"):
            self.send(conn, {"t": "correct", "pos": p.pos})
            return
        p.pos = [x, max(-10.0, min(H + 40.0, y)), z]
        p.yaw = float(msg.get("yaw", p.yaw))
        p.pitch = float(msg.get("pitch", p.pitch))
        p.crouch = bool(msg.get("crouch"))
        p.sprint = bool(msg.get("sprint"))
        p.on_ground = bool(msg.get("ground"))
        p.flying = bool(msg.get("fly")) and p.gamemode == "creative"      # (creative flight: a double-press of Space)
        p.noise = 0.0 if p.crouch else (1.0 if p.sprint else 0.45) * (1.0 if msg.get("moving") else 0.05)
        if msg.get("fall", 0) > 3.5 and not admin and p.gamemode != "creative":
            self._fall_damage(float(msg["fall"]))
        if msg.get("submerged") is not None:
            p.body.wet = max(p.body.wet, 1.0 if msg.get("submerged") else p.body.wet)

    def _fall_damage(self, h):
        p = self.player
        dmg = (h - 3.2) * 5.0
        if dmg <= 0:
            return
        part = random.choice(["l_shin", "r_shin", "l_foot", "r_foot", "l_thigh", "r_thigh"])
        ev = p.body.hit(part, dmg, "fall")
        self.notify("damage", "You land hard%s." % (" and hear a crack" if any(e.startswith("fracture") for e in ev) else ""))

    def _m_hotbar(self, conn, msg):
        i = int(msg.get("i", 0))
        if 0 <= i < 9:
            self.player.hotbar = i

    def _m_chat(self, conn, msg):
        text = str(msg.get("text", ""))[:400]
        if not text:
            return
        if text.startswith("/"):
            return self._command(conn, text)
        self.chat_log.append(("player", text, self.clock.t))
        self.app.broadcast({"t": "chat", "from": self.player.name, "text": text})
        self.npcs.hear_speech(self.player.id, self.player.pos, text)

    def _command(self, conn, text):
        parts = text[1:].split()
        cmd = parts[0].lower() if parts else ""
        if cmd == "time" and len(parts) > 1:
            try:
                hour = float(parts[1])
                day = self.clock.day
                self.clock.t = ((day + hour / 24.0) - 0.25) * 1200.0
            except ValueError:
                pass
        elif cmd == "give" and len(parts) > 1:
            n = int(parts[2]) if len(parts) > 2 else 1
            if I.get(parts[1]):
                self.player.inv.add(I.make(parts[1], n))
                self.push_inventory(conn)
        elif cmd == "heal":
            self.player.body.full_heal()
        elif cmd == "tp" and len(parts) > 3:
            try:
                to = [float(parts[1]), float(parts[2]), float(parts[3])]
            except ValueError:
                to = None
            # (a NaN or an infinity here would go into every message about the player)
            if to and all(math.isfinite(v) for v in to):
                self.player.pos = to
                self.send(conn, {"t": "correct", "pos": self.player.pos})
        elif cmd == "save":
            self.save()
        self.notify("system", "Command: " + text)

    # -- block interaction ---------------------------------------------------
    def _reach_ok(self, x, y, z, reach=6.5, at=None):
        p = at or self.player.pos
        ex, ey, ez = p[0], p[1] + 1.62, p[2]
        return (x + 0.5 - ex) ** 2 + (y + 0.5 - ey) ** 2 + (z + 0.5 - ez) ** 2 <= reach * reach

    def resync_cells(self, conn, cells):
        """Tell one client what really is in these cells.  The browser draws a block it breaks or places at once
        (player.js predicts it); when the server does not do the same - out of reach, someone standing there, the
        item gone from the hand - the client must hear so, or it keeps drawing what isn't there (a hole that is a
        wall, a block nobody can stand on)."""
        out = []
        for (x, y, z) in cells:
            bid = self.world.get(x, y, z)
            if bid is None:
                continue                                  # not loaded here: the client's next fetch of it is fresh
            rec = [x, y, z, bid, self.world.get_meta(x, y, z)]
            tile = self.world.get_tile(x, y, z)
            if tile and tile.get("type") in ("sign", "flower", "station"):
                rec.append({"type": tile["type"], "text": tile.get("text"), "color": tile.get("color"), "station": tile.get("station")})
            elif tile and tile.get("type") == "display" and bid == B.DISPLAY_STAND:
                rec.append(self.world.client_tile(tile))      # an NPC Display Stand: its settings and occupant
            out.append(rec)
        if out:
            self.send(conn, {"t": "blocks", "list": out})

    def _m_dig(self, conn, msg):
        x, y, z = int(msg["x"]), int(msg["y"]), int(msg["z"])
        if not self._reach_ok(x, y, z):
            return self.resync_cells(conn, [(x, y, z)])
        bid = self.world.get(x, y, z)
        if not bid or bid == b("bedrock") or B.IS_LIQUID[bid]:
            return self.resync_cells(conn, [(x, y, z)])
        meta = self.world.get_meta(x, y, z)
        held = self.player.held()
        tool = I.get(held["k"]).get("tool") if held and I.get(held["k"]) else None
        self.break_block(x, y, z, cause=("player", self.player.id), tool=tool, actor_pos=self.player.pos)
        if held and tool:
            held["d"] = held.get("d", tool.get("dur", 100)) - 1
            if held["d"] <= 0:
                self.player.inv.slots[self.player.hotbar] = None
                self.notify("item", "Your %s breaks." % I.get(held["k"])["name"])
            self.push_inventory(conn)

    def break_block(self, x, y, z, cause=None, tool=None, actor_pos=None, drop=True):
        bid = self.world.get(x, y, z)
        if not bid:
            return []
        meta = self.world.get_meta(x, y, z)
        tile = self.world.get_tile(x, y, z)
        drops = block_drops(bid, meta, tile, tool, self.rng) + buried_drops(bid, tile, self.rng)
        shape = B.SHAPE[bid]
        # paired blocks
        if shape == "door":
            oy = y - 1 if meta & 16 else y + 1
            if self.world.get(x, oy, z) == bid:
                self.world.set(x, oy, z, 0, 0, cause)
        if shape == "bed":
            f = meta & 3
            dx, dz = B.DIRS[f]
            ox, oz = (x - dx, z - dz) if meta & 4 else (x + dx, z + dz)
            if self.world.get(ox, y, oz) == bid:
                self.world.set(ox, y, oz, 0, 0, cause)
        # containers spill their contents
        if tile and tile.get("inv"):
            for it in tile["inv"]:
                if it:
                    drops.append(it)
        self.world.set(x, y, z, 0, 0, cause)
        # things standing on top fall off (flowers, torches, crops, snow)
        above = self.world.get(x, y + 1, z)
        if above and (B.SHAPE[above] in ("cross", "crop", "torch", "candle", "layer", "carpet", "lantern") or above == b("sugarcane")):
            self.break_block(x, y + 1, z, cause, None, actor_pos)
        owner = tile.get("owner") if tile else None
        if drop:
            for it in drops:
                self.entities.drop(it, (x + 0.5, y + 0.4, z + 0.5), owner=owner)
        for sub in self.subsystems:
            fn = getattr(sub, "on_block_broken", None)
            if fn:
                fn(x, y, z, bid, meta, tile, cause)
        return drops

    # the player's collision box, as the browser moves it (web/js/physics.js W_HALF and STAND_H; crouched, player.js
    # CROUCH_H): a block may go anywhere this box isn't - right under your feet the moment they clear the cell
    PLAYER_HALF, PLAYER_H, PLAYER_CROUCH_H = 0.3, 1.8, 1.5
    PLACE_SLACK = 0.01               # positions come rounded to the millimetre: touching is not overlapping

    def _place_pos(self, msg):
        """Where the player stood when they placed: the position sent with the request (the client sends it the
        moment its feet clear the cell, together with an 'input' just before), if it is close to the last one
        known (an 'input' is at most 50 ms old) - otherwise the last one known."""
        p = self.player
        q = msg.get("pos")
        try:
            q = [float(q[0]), float(q[1]), float(q[2])] if q and len(q) == 3 else None
        except (TypeError, ValueError):
            q = None
        if q and all(math.isfinite(v) for v in q) and math.dist(q, p.pos) <= 1.5:
            return q
        return list(p.pos)

    def _m_place(self, conn, msg):
        p = self.player
        slot = p.hotbar
        held = p.inv.slots[slot]
        try:
            cell = (int(msg["x"]), int(msg["y"]), int(msg["z"]))
        except (KeyError, TypeError, ValueError):
            cell = None
        d = I.get(held["k"]) if held else None
        if held and (not d or not d.get("block")):
            # a place request that waited for the body to clear its cell arrived after the hand changed to something
            # that isn't a block: nothing is placed and nothing else is used (the bread is not eaten) - and the
            # browser, which may have drawn the block already, hears what really is there
            if cell is not None:
                self.resync_cells(conn, [cell])
            return
        ok = False
        if held and cell is not None:
            x, y, z = cell
            at = self._place_pos(msg)
            if self._reach_ok(x, y, z, at=at):
                box = (self.PLAYER_HALF, self.PLAYER_CROUCH_H if p.crouch else self.PLAYER_H, self.PLACE_SLACK)
                ok = self.place_block(x, y, z, d["block"], held, p.yaw, msg.get("face", 1), actor=("player", p.id), actor_pos=at,
                                      hit=msg.get("hit"), actor_box=box)
        if ok:
            held["n"] -= 1
            if held["n"] <= 0:
                p.inv.slots[slot] = None
            self.push_inventory(conn)
        elif cell is not None:
            self.resync_cells(conn, [cell])               # the client may have drawn it already: show what is there

    @staticmethod
    def body_in_cell(x, y, z, pos, half=0.3, height=1.8, slack=0.0):
        """Does an upright box (feet at pos, half-width half, height height) overlap the block cell (x, y, z)?
        slack > 0 lets it touch the cell by that much."""
        px, py, pz = pos
        r = 0.5 + half - slack
        return abs(x + 0.5 - px) < r and abs(z + 0.5 - pz) < r and py < y + 1 - slack and py + height > y + slack

    def place_block(self, x, y, z, bid, inst, yaw, face, actor=None, actor_pos=None, hit=None, actor_box=None):
        cur = self.world.get(x, y, z)
        if cur is None or (cur != 0 and not B.REPLACEABLE[cur]):
            return False
        shape = B.SHAPE[bid]
        # never place a solid block inside a person: the player's own box exactly (actor_box: half-width, height,
        # slack), anyone else with a margin round the feet
        if B.SOLID[bid] and shape not in ("carpet", "layer", "torch", "sign", "painting", "banner", "door") and actor_pos is not None:
            if actor_box is not None:
                inside = self.body_in_cell(x, y, z, actor_pos, actor_box[0], actor_box[1], actor_box[2])
            else:
                inside = self.body_in_cell(x, y, z, (actor_pos[0], actor_pos[1] - 0.1, actor_pos[2]), 0.3, 1.9)
            if inside:
                return False
        if hasattr(self, "npcs") and B.SOLID[bid] and self.npcs.occupies(x, y, z):
            return False
        f = facing_from_yaw(yaw)
        meta = 0
        if shape == "stairs":
            meta = f
            if hit and hit[1] - y > 0.5 and face not in (1,):
                meta |= 4
        elif shape == "slab":
            meta = 1 if (hit and hit[1] - y > 0.5 and face != 1) or face == 0 else 0
        elif shape != "bed" and (shape in ("chair", "pew", "sofa", "station", "bench", "signal") or B.IS_STATION[bid] or B.FURNITURE[bid] is not None):
            meta = (f + 2) & 3                      # (beds are furniture too, but two blocks long: handled below)
        elif shape in ("torch", "ladder", "sign", "painting", "banner"):
            # face: 0 bottom,1 top,2 north,3 south,4 west,5 east (three.js-free convention used by the client)
            meta = {2: 0, 3: 2, 4: 3, 5: 1}.get(face, 0)
            if shape == "torch" and face == 1:
                meta = 4
            if shape == "sign" and face in (0, 1):
                meta = (4 if face == 1 else 8) | ((f + 2) & 3)     # on a post or hanging from above, turned to whoever put it up
            if shape == "ladder" and face in (0, 1):
                return False
        elif shape == "door":
            if self.world.get(x, y + 1, z) not in (0,) and not (self.world.get(x, y + 1, z) and B.REPLACEABLE[self.world.get(x, y + 1, z)]):
                return False
            meta = f
            self._knock_out(x, y, z, cur, bid)
            self.world.set(x, y, z, bid, meta, actor)
            self.world.set(x, y + 1, z, bid, meta | 16, actor)
            self._after_place(x, y, z, bid, meta, actor)
            return True
        elif shape == "bed":
            dx, dz = B.DIRS[f]
            hx, hz = x + dx, z + dz
            hcur = self.world.get(hx, y, hz)
            if hcur is None or (hcur != 0 and not B.REPLACEABLE[hcur]):
                return False
            self._knock_out(x, y, z, cur, bid)
            self._knock_out(hx, y, hz, hcur, bid)
            self.world.set(x, y, z, bid, f, actor)
            self.world.set(hx, y, hz, bid, f | 4, actor)
            self._after_place(x, y, z, bid, f, actor)
            return True
        elif shape == "gate":
            meta = 1 if f in (1, 3) else 0
        elif bid in B.LOG.values():
            meta = 0 if face in (0, 1) else (1 if face in (4, 5) else 2)
        elif shape == "pipe":
            meta = 0 if face in (0, 1) else (1 if face in (4, 5) else 2)
        tile = None
        if B.CONTAINER[bid] and not B.IS_STATION[bid]:
            tile = {"type": "chest", "inv": [None] * B.CONTAINER[bid], "owner": actor[1] if actor else None}
        if B.IS_STATION[bid]:
            tile = {"type": "station", "station": B.BLOCKS[bid]["name"], "tier": 1, "owner": actor[1] if actor else None, "inv": []}
        if bid == b("flower") and inst and inst.get("g"):
            tile = {"type": "flower", "genome": inst["g"], "color": inst.get("col")}
        if shape == "sign":
            tile = {"type": "sign", "text": (inst or {}).get("text", "")}
            if actor and actor[0] == "player":
                tile["by"] = actor[1]                     # theirs to write on (interact.py sign_write)
        if bid == B.DISPLAY_STAND and getattr(self, "displays", None) is not None:
            tile = self.displays.new_tile(actor, x, y, z)    # its settings, facing whoever put it there (sim/display.py)
        if B.SHAPE[bid] == "crop":
            meta = 0
        self._knock_out(x, y, z, cur, bid)
        self.world.set(x, y, z, bid, meta, actor, tile=tile)
        self._after_place(x, y, z, bid, meta, actor)
        return True

    def _knock_out(self, x, y, z, cur, bid):
        """Block bid is going into (x, y, z), where cur is: a flower with genes of its own standing there (planted, or
        bred) - or lying buried under the snow there - is knocked out, not lost: it drops as if dug, on top of what goes
        in.  (A wild flower without a genome is simply covered over, as before.)"""
        if cur != _FLOWER and cur != _SNOW:
            return
        old = self.world.get_tile(x, y, z)
        if cur == _FLOWER:
            lost = block_drops(cur, self.world.get_meta(x, y, z), old, None, self.rng) if (old or {}).get("genome") else []
        else:
            lost = buried_drops(cur, old, self.rng, only=_FLOWER) if ((old or {}).get("t") or {}).get("genome") else []
        for it in lost:
            self.entities.drop(it, (x + 0.5, y + (1.05 if B.SOLID[bid] else 0.4), z + 0.5))

    def _after_place(self, x, y, z, bid, meta, actor):
        if bid == B.WAYPOINT and actor and actor[0] == "player":
            # the waypoint set down last is the one: respawn here, its marker in the world, L to come back
            p = self.player
            p.waypoint = [x, y, z]
            self.send_waypoint()
            keys = (self.app.settings.get("controls", {}).get("keys", {}) or {})
            kn = lambda a, d: (((keys.get(a) or [d])[0]) or d).replace("Key", "")
            self.app.broadcast({"t": "notify", "kind": "system", "text": "Waypoint set: you'll respawn here. %s shows or hides its marker, %s takes you back."
                                % (kn("waypoint_show", "KeyO"), kn("waypoint_tp", "KeyL"))})
        for sub in self.subsystems:
            fn = getattr(sub, "on_block_placed", None)
            if fn:
                fn(x, y, z, bid, meta, actor)

    def _on_block(self, x, y, z, bid, meta, cause):
        self.outbox_blocks.append([x, y, z, bid, meta])
        wp = self.player.waypoint
        if wp and wp[0] == x and wp[1] == y and wp[2] == z and bid != B.WAYPOINT:
            self.player.waypoint = None                 # the waypoint is gone (broken, burnt, built over)
            self.send_waypoint()
            self.app.broadcast({"t": "notify", "kind": "system", "text": "Your waypoint is gone."})
        tile = self.world.get_tile(x, y, z)
        if tile and tile.get("type") == "sign":
            self.outbox_blocks[-1].append(self.world.client_tile(tile))
        elif tile and tile.get("type") in ("flower", "station"):
            self.outbox_blocks[-1].append({"type": tile["type"], "text": tile.get("text"), "color": tile.get("color"),
                                           "station": tile.get("station")})
        elif tile and tile.get("type") == "display" and bid == B.DISPLAY_STAND:
            # an NPC Display Stand (only on the stand itself: a block set over one keeps its old tile until cleared)
            self.outbox_blocks[-1].append(self.world.client_tile(tile))

    def _on_tile(self, x, y, z, tile):
        """A tile browsers show changed without its block (a sign's words): sent with its block, like an edit."""
        bid = self.world.get(x, y, z)
        if bid:
            self.outbox_blocks.append([x, y, z, bid, self.world.get_meta(x, y, z), self.world.client_tile(tile)])

    # -- items -----------------------------------------------------------------
    def push_inventory(self, conn=None):
        p = self.player
        msg = {"t": "inv", "inv": p.inv.to_json(), "outfit": p.outfit, "hotbar": p.hotbar, "wallet": round(p.wallet, 2), "grid": p.grid,
               "ammo": p.ammo_loaded}
        if conn:
            self.send(conn, msg)
        else:
            self.app.broadcast(msg)

    def _pickups(self):
        p = self.player
        if not p.body.alive:
            return
        for e in self.entities.near((p.pos[0], p.pos[1] + 0.5, p.pos[2]), 1.6):
            if e.pickup_delay > 0:
                continue
            had = e.item["n"]
            left = p.inv.add(e.item)
            if left is None:
                self.entities.remove(e.id)
                if e.owner and e.owner != p.id:
                    self.npcs.witness_theft(p.id, e.owner, e.item, p.pos)
                self.app.broadcast({"t": "pickup", "id": e.id, "by": p.id, "k": e.item["k"], "n": e.item["n"]})
                self.push_inventory()
            elif left["n"] < had:
                e.item = left                         # some of it fitted: the rest stays on the ground
                self.push_inventory()
            elif time.time() - getattr(self, "_full_note", 0.0) > 30.0:
                # nothing fits: it stays where it is (you walk through it) - say why, now and then
                self._full_note = time.time()
                self.notify("info", "Your pack is full.")

    def use_item(self, conn, inst, msg=None):
        d = I.get(inst["k"])
        if not d:
            return
        p = self.player
        if d.get("food") or d.get("potion"):
            ev = p.body.consume(d.get("food"), d.get("potion"))
            inst["n"] -= 1
            if inst["n"] <= 0:
                p.inv.slots[p.hotbar] = None
            self.push_inventory(conn)
            self.notify("eat", "You %s the %s." % ("drink" if "drink" in d["tags"] or d["cat"] == "potion" else "eat", d["name"]))
            return
        for sub in self.subsystems:
            fn = getattr(sub, "use_item", None)
            if fn and fn(conn, inst, msg):
                return

    def _m_use(self, conn, msg):
        held = self.player.held()
        if held:
            self.use_item(conn, held, msg)

    def _m_creative_give(self, conn, msg):
        """Creative mode: take anything from the palette (a stack, or one) into the hotbar or the pack."""
        p = self.player
        if p.gamemode != "creative":
            return self.send(conn, {"t": "notify", "kind": "info", "text": "That palette is for creative mode (F4)."})
        k = str(msg.get("k") or "")
        d = I.get(k)
        if not d or k.startswith("cloth:"):
            return
        try:
            n = max(1, min(int(msg.get("n", 1)), int(d.get("stack", 64) or 64)))
        except (TypeError, ValueError):
            n = 1
        left = p.inv.add(I.make(k, n))
        if left:
            self.send(conn, {"t": "notify", "kind": "info", "text": "Your pack is full."})
        self.push_inventory(conn)

    def _m_inv(self, conn, msg):
        """Inventory operations: move a->b, drop slot, equip/unequip clothing."""
        p = self.player
        op = msg.get("op")
        if op in ("xfer", "quick", "grid_return", "drop_ref"):
            return self.interact.inv_op(conn, msg)
        if op == "move":
            p.inv.move(int(msg["a"]), int(msg["b"]), msg.get("n"))
        elif op == "drop":
            i = int(msg["a"])
            it = p.inv.take_slot(i, msg.get("n"))
            if it:
                self._throw(it)
        elif op == "equip":
            i = int(msg["a"])
            it = p.inv.slots[i]
            if it and it["k"].startswith("cloth:"):
                slot = it.get("slot")
                old = p.outfit.get(slot)
                p.outfit[slot] = it
                p.inv.slots[i] = old
        elif op == "unequip":
            slot = msg.get("slot")
            it = p.outfit.pop(slot, None)
            if it:
                left = p.inv.add(it)
                if left:
                    self._throw(left)
        elif op == "drop_outfit":
            it = p.outfit.pop(msg.get("slot"), None)
            if it:
                self._throw(it)
        elif op == "sort":
            items = sorted(p.inv.items()[0:0] + [s for s in p.inv.slots[9:] if s], key=lambda s: (I.get(s["k"]) or {}).get("cat", "z") + s["k"])
            p.inv.slots[9:] = (items + [None] * 27)[:27]
        self.push_inventory(conn)

    def _throw(self, it):
        p = self.player
        dx, dz = -math.sin(p.yaw), -math.cos(p.yaw)
        self.entities.drop(it, (p.pos[0] + dx * 0.6, p.pos[1] + 1.4, p.pos[2] + dz * 0.6), (dx * 4.5, 2.5, dz * 4.5), owner=None,
                           delay=1.2, thrown_by=p.id)

    def send_waypoint(self, conn=None):
        msg = {"t": "waypoint", "pos": self.player.waypoint}
        if conn:
            self.send(conn, msg)
        else:
            self.app.broadcast(msg)

    def _waypoint_stand(self):
        """Where to stand at the waypoint: on top of it (or beside it if something is built over it)."""
        wp = self.player.waypoint
        if not wp or self.world.get(*wp) != B.WAYPOINT:
            return None
        from ..ai import nav
        for c in [(wp[0], wp[1] + 1, wp[2])] + [(wp[0] + dx, wp[1] + dy, wp[2] + dz) for dy in (0, 1, -1) for dx, dz in B.DIRS]:
            ok = nav.node_ok(self.world, *c)
            if ok:
                return [c[0] + 0.5, ok[0] + 0.01, c[2] + 0.5]
        return None

    def _m_waypoint(self, conn, msg):
        """L: back to the waypoint."""
        p = self.player
        if msg.get("op") != "tp" or not p.body.alive:
            return
        if not p.waypoint:
            return self.send(conn, {"t": "notify", "kind": "info", "text": "No waypoint yet: set one down first."})
        if p.sleeping or p.sitting:
            return self.send(conn, {"t": "notify", "kind": "info", "text": "Get up first."})
        cx, cz = p.waypoint[0] >> 4, p.waypoint[2] >> 4
        if self.world.get_chunk(cx, cz) is None:
            self.world.request(cx, cz)
            if self.world.wait_chunk(cx, cz, 5) is None:
                return self.send(conn, {"t": "notify", "kind": "info", "text": "The way back isn't ready yet - try again in a moment."})
        at = self._waypoint_stand()
        if at is None:
            if self.world.get(*p.waypoint) != B.WAYPOINT:
                p.waypoint = None
                self.send_waypoint(conn)
                return self.send(conn, {"t": "notify", "kind": "info", "text": "Your waypoint is gone."})
            return self.send(conn, {"t": "notify", "kind": "info", "text": "There's no room to stand at your waypoint."})
        p.pos = at
        p.vel = [0.0, 0.0, 0.0]
        self.send(conn, {"t": "correct", "pos": p.pos, "respawn": True})
        self.send(conn, {"t": "fx", "kind": "waypoint_tp", "pos": p.pos})

    def _m_respawn(self, conn, msg):
        p = self.player
        p.body.full_heal()
        p.body.hunger = p.body.thirst = 0.2
        at = self._waypoint_stand() if p.waypoint else None
        if at:
            p.pos = at                                  # back at the waypoint
        elif p.spawn:
            p.pos = list(p.spawn)
        self.send(conn, {"t": "correct", "pos": p.pos, "respawn": True})

    # ------------------------------------------------------------------ snapshots
    def _send_entities(self):
        p = self.player
        lst = [e.snapshot() for e in self.entities.near(p.pos, 64)][:200]
        lst += self.npcs.snapshots(p.pos)
        lst += self.creatures.snapshots(p.pos)
        self.app.broadcast({"t": "ents", "list": lst, "tick": self.tick_n})

    # ------------------------------------------------------------------ http extras
    def http_get(self, path, q):
        for sub in self.subsystems:
            fn = getattr(sub, "http_get", None)
            if fn:
                r = fn(path, q)
                if r is not None:
                    return r
        if path == "perf":
            return 200, self.perf_info(), "json"
        if path == "debug/column":
            # terrain at a column, from the world map (no chunk needed): height, biome and what is there
            try:
                x, z = int(float(q.get("x", 0))), int(float(q.get("z", 0)))
            except (TypeError, ValueError):
                return 400, {"error": "x and z"}, "json"
            h, biome, info = self.wm.column(x, z)
            info = info or {}                     # (plain land carries no flags)
            return 200, {"x": x, "z": z, "h": h, "biome": BIOMES[biome] if 0 <= biome < len(BIOMES) else biome,
                         "water": info.get("water"), "site": info.get("site"), "road": info.get("road")}, "json"
        if path == "debug/probe":
            # for tests driving the browser: what the server holds - the player, the things lying within 64 blocks,
            # and the blocks in the cells asked for (?cells=x,y,z;x,y,z...)
            cells = []
            for part in str(q.get("cells", "") or "").split(";")[:256]:
                try:
                    x, y, z = (int(v) for v in part.split(","))
                except ValueError:
                    continue
                cells.append([x, y, z, self.world.get(x, y, z)])
            p = self.player
            return 200, {"player": p.pos, "crouch": p.crouch, "blocks": cells,
                         "items": [{"id": e.id, "k": e.item["k"], "n": e.item["n"], "p": [round(c, 2) for c in e.pos]}
                                   for e in self.entities.near(p.pos, 64)]}, "json"
        if path == "nn":
            return 200, self.nn_info(q.get("id")), "json"
        if path == "lore":
            return 200, self.lore_info(), "json"
        return None

    STANCE_ORDER = {"war": 0, "hostile": 1, "wary": 2, "neutral": 3, "friendly": 4, "allied": 5}

    def lore_info(self):
        """The world's story as its people tell it (the Journal's Chronicle): the peoples and how they stand with one
        another, their trade, the legends of the lost age, the tales told in the towns near you, the old sites found,
        and the great events of the chronicle - never a word about peoples or places nobody has found yet."""
        h = self.hist
        towns = h.towns
        known_t = {t["id"] for t in self.known_towns()}
        visible = {c["id"] for c in h.civs if not c.get("hidden") or c.get("discovered")}
        pers = {pp["id"]: pp for pp in h.persons}

        def ruler(c):
            pp = pers.get(c.get("ruler"))
            if not pp:
                return None
            return ("%s %s %s" % (pp.get("title") or "", pp.get("first", ""), pp.get("last", ""))).strip()

        peoples = []
        for c in h.civs:
            if c["id"] not in visible:
                continue
            cap = towns[int(c["capital"][1:])] if c.get("capital") else None
            vals = sorted((c.get("values") or {}).items(), key=lambda kv: -kv[1])[:2]
            st = [(b, v) for b, v in (c.get("stances") or {}).items() if b in visible and v not in ("unknown", "self")]
            st.sort(key=lambda bv: self.STANCE_ORDER.get(bv[1], 3))
            peoples.append({"id": c["id"], "name": c["name"], "culture": c["culture"], "color": c["color"], "fallen": bool(c.get("fallen")),
                            "founded": c.get("founded"), "government": c.get("government"), "dynasty": c.get("dynasty"),
                            "ruler": ruler(c) if not c.get("fallen") else None,
                            "capital": cap["name"] if cap is not None and cap["id"] in known_t else None,
                            "towns": sum(1 for tid in c.get("towns", []) if tid in known_t), "values": [k for k, v in vals],
                            "heirs_of": next((pc["name"] for pc in getattr(h, "precursors", []) if pc["id"] == c.get("heirs_of")), None),
                            "stances": [[b, v] for b, v in st]})
        names = {c["id"]: c["name"] for c in h.civs if c["id"] in visible}
        routes = []
        for rt in getattr(h, "trade_routes", []) or []:
            if rt["a"] in known_t and rt["b"] in known_t:
                ta, tb = towns[int(rt["a"][1:])], towns[int(rt["b"][1:])]
                routes.append({"a": ta["name"], "b": tb["name"], "kind": rt["kind"], "ab": rt.get("goods_ab", [])[:3],
                               "ba": rt.get("goods_ba", [])[:3], "dist": rt.get("dist")})
        legends = [{"name": pc["name"], "start": pc["start"], "end": pc["end"], "fate": pc["fate"], "how": pc.get("how"),
                    "known_for": pc.get("known_for")} for pc in getattr(h, "precursors", []) or []]
        # tales told in the nearest known towns (rumours of ancient sites and of hidden peoples)
        p = self.player.pos
        near = sorted((t for t in self.known_towns() if not t["destroyed"]), key=lambda t: math.hypot(t["x"] - p[0], t["z"] - p[2]))[:3]
        tales = []
        for t in near:
            for r in t.get("rumors", []) or []:
                tales.append({"town": t["name"], "text": r["text"]})
        found = []
        for poi in getattr(self.wm, "pois", []) or []:
            if poi.get("found") or poi.get("discovered"):
                found.append({"name": poi.get("name"), "kind": poi.get("kind"), "legend": poi.get("legend"), "x": poi["x"], "z": poi["z"],
                              "by": (poi.get("found") or poi.get("discovered") or {}).get("by") if isinstance(poi.get("found") or poi.get("discovered"), dict) else None})
        events = [{"y": e["y"], "text": e["text"], "type": e.get("type")} for e in h.events
                  if e.get("imp", 1) >= 3 and not e.get("secret") and all(cid in visible for cid in e.get("civs", []))][-160:]
        return {"world": self.meta.get("name"), "year": self.clock.year, "peoples": peoples, "names": names, "routes": routes[:60],
                "legends": legends, "tales": tales[:14], "sites": found, "events": events}

    def nn_info(self, nid=None):
        """Weights of the learning networks for the debug overlay."""
        def view(net, labels_in=None, labels_out=None):
            if net is None:
                return None
            return {"sizes": net.sizes, "W": [[[round(w, 3) for w in row] for row in W] for W in net.W], "steps": net.steps,
                    "loss": None if net.loss_ema is None else round(net.loss_ema, 5), "in": labels_in, "out": labels_out}
        from ..ai import buildmind as BM
        reg = self.townreg
        out = {"aesthetic": view(getattr(reg.aest, "net", None) if reg.aest else None),
               "market": view(self.economy.predictor), "habit": None,
               "planner": view(reg.planner.net, ["homeless", "people", "wealth", "tech", "happy", "food", "wood", "stone", "missing",
                                                 "stores", "size", "treasury"], list(BM.KIND_OPTIONS)),
               "build_log": [e["text"] for e in reg.build_log[-4:]]}
        here = reg.town_at(self.player.pos[0], self.player.pos[2])
        sn = reg.styles.get(here["id"]) if here else (next(iter(reg.styles.values())) if reg.styles else None)
        if sn is not None:
            out["style"] = view(sn.net)
            out["style_town"] = here["name"] if here else None
        br = self.npcs.brains.get(nid) if nid else None
        if br is None and self.npcs.brains:
            nid, br = next(iter(self.npcs.brains.items()))
        if br is not None:
            from ..ai.brain import GROUPS
            out["habit"] = view(br.habits, None, list(GROUPS))
            out["habit_npc"] = self.npcs.active[nid].name if nid in self.npcs.active else nid
        return out

    def http_post(self, path, body):
        for sub in self.subsystems:
            fn = getattr(sub, "http_post", None)
            if fn:
                r = fn(path, body)
                if r is not None:
                    return r
        return None

    def perf_info(self):
        return {"tick_ms": round(self.perf["tick_ms"], 2), "ticks": self.perf["ticks"], "chunks": len(self.world.chunks),
                "pending": len(self.world.pending), "gen": self.world.generated_count,
                "gen_ms": round(1000 * self.world.gen_time / max(1, self.world.generated_count), 1),
                "pool": self.world.pool_kind, "entities": len(self.entities.items)}

    # -- hidden peoples (generation 2): their towns are off every map until someone finds them --------------------
    def town_known(self, t):
        if not t.get("hidden"):
            return True
        reg = getattr(self, "townreg", None)
        st = reg.state.get(t["id"]) if reg else None
        return bool(st and st.get("discovered"))

    def known_towns(self):
        return [t for t in self.towns if self.town_known(t)]

    def discover_town(self, t, by="you", how=None):
        """Mark a hidden town as found (by the player or an explorer); it joins the map and the news."""
        if self.town_known(t):
            return False
        st = self.townreg.state.get(t["id"])
        if st is None:
            return False
        st["discovered"] = {"by": by, "day": self.clock.day, "year": self.clock.year}
        self.__dict__.pop("_map_png", None)
        civ = self.hist.civ(t.get("civ"))
        if civ is not None:
            civ["discovered"] = True
        people = civ["name"] if civ else "a people no one knew"
        self.director.post("%s found %s, a hidden town of %s%s!" % ("You have" if by == "you" else by + " has", t["name"], people,
                                                                       (" - " + how) if how else ""), "discovery", t["id"])
        self.app.broadcast({"t": "map_dirty"})
        return True

    def map_png(self):
        if not hasattr(self, "_map_png"):
            grid = self.wm.grid
            towns = [{"x": t["x"], "z": t["z"], "type": t["type"], "destroyed": t["destroyed"]} for t in self.known_towns()]
            self._map_png = map_png_bytes(grid, towns) if grid else b""
        return self._map_png

    def _map_town(self, t):
        d = {"id": t["id"], "name": t["name"], "x": t["x"], "z": t["z"], "type": t["type"], "culture": t["culture"],
             "civ": t["civ"], "destroyed": t["destroyed"], "r": t["r"],
             "pop": len(self.npcs.by_town.get(t["id"], [])) if hasattr(self, "npcs") else 0}
        if t["id"] in self.townreg.dormant:
            d["asleep"] = int(t.get("sim_npcs", 0))    # (a dormant town of the largest worlds: the people it will have)
        return d

    def map_info(self):
        return {"size": self.wm.size, "towns": [self._map_town(t) for t in self.known_towns()],
                "roads": [{"pts": r["pts"], "mat": r["mat"]} for r in self.wm.roads],
                "rivers": [{"pts": r["pts"], "w": r["w"]} for r in self.wm.rivers],
                "civs": [{"id": c["id"], "name": c["name"], "color": c["color"], "culture": c["culture"], "fallen": c.get("fallen")}
                         for c in self.hist.civs if not c.get("hidden") or c.get("discovered")],
                "player": self.player.pos, "spawn": self.player.spawn}

    def npc_detail(self, nid):
        return self.npcs.detail(nid) if hasattr(self, "npcs") else {"error": "no npcs"}


# ---------------------------------------------------------------------------
ORE_DROPS = {"coal_ore": ("coal", 1, 1), "iron_ore": ("raw_iron", 1, 1), "copper_ore": ("raw_copper", 1, 1), "tin_ore": ("raw_tin", 1, 1),
             "gold_ore": ("raw_gold", 3, 1), "silver_ore": ("raw_silver", 3, 1), "saltpeter_ore": ("saltpeter", 1, 2),
             "sulfur_ore": ("sulfur", 1, 2), "gem_ore": (None, 3, 1)}
CROP_PRODUCE = {"crop_wheat": ("wheat", "seed_wheat"), "crop_carrot": ("carrot", "seed_carrot"), "crop_potato": ("potato", "seed_potato"),
                "crop_flax": ("flax_fiber", "seed_flax"), "crop_cabbage": ("cabbage", "seed_cabbage"), "crop_grape": ("grapes", "seed_grape"),
                "crop_hops": ("hops", "seed_hops"), "crop_cotton": ("cotton_boll", "seed_cotton"), "crop_barley": ("barley", "seed_barley"),
                "crop_tomato": ("tomato", "seed_tomato"), "crop_coffee": ("coffee_beans", "seed_coffee"),
                "crop_tobacco": ("tobacco_leaf", "seed_tobacco")}


def buried_drops(bid, tile, rng, only=None):
    """What a snow layer had buried (weather.py keeps it in the snow's 'buried' tile: the plant, and a flower's own tile
    with its genes) comes out when the snow is dug away or knocked off: the plant's drops, as if it were dug itself.
    only: just a plant of this block (else nothing)."""
    if bid != _SNOW or not tile or tile.get("type") != "buried" or not tile.get("b"):
        return []
    try:
        b0, m0 = int(tile["b"][0][0]), int(tile["b"][0][1])
    except (TypeError, ValueError, IndexError, KeyError):
        return []
    if not 0 < b0 < B.NUM_BLOCKS or b0 == _SNOW or (only is not None and b0 != only):
        return []
    return block_drops(b0, m0, tile.get("t"), None, rng)


_SNOW = B.bid("snow_layer")
_FLOWER = B.bid("flower")


def block_drops(bid, meta, tile, tool, rng):
    name = B.block_name(bid)
    tkind = tool.get("kind") if tool else None
    tier = tool.get("tier", 0) if tool else -1
    out = []
    if name in ORE_DROPS:
        key, need, n = ORE_DROPS[name]
        if tkind == "pickaxe" and tier >= need - 1:
            if key is None:
                key = rng.choice(["gem_ruby", "gem_sapphire", "gem_emerald", "gem_amethyst", "gem_topaz", "gem_quartz", "gem_quartz",
                                  "gem_diamond" if rng.random() < 0.15 else "gem_quartz"])
            out.append(I.make(key, n + (1 if rng.random() < 0.25 else 0)))
        return out
    if name in ("stone", "deepslate"):
        if tkind == "pickaxe":
            out.append(I.make("b:cobblestone"))
        elif rng.random() < 0.5:
            out.append(I.make("rock"))
        return out
    if name == "grass" or name == "podzol" or name == "mycelium":
        return [I.make("b:dirt")]
    if name == "tall_grass" or name == "fern":
        if rng.random() < 0.12:
            return [I.make(rng.choice(["seed_wheat", "seed_barley", "seed_flax"]))]
        return []
    if name.startswith("leaves_"):
        r = rng.random()
        if r < 0.08:
            kind = name.split("_", 1)[1]
            kind = {"golden": "maple", "blossom": "cherry", "autumn": "oak"}.get(kind, kind)
            sap = "sapling_" + (kind if kind in ("oak", "birch", "pine", "jungle", "acacia", "dark", "maple", "cherry", "spruce", "palm",
                                                 "willow", "redwood") else "oak")
            out.append(I.make(sap, 1, g=None))
        elif r < 0.25:
            out.append(I.make("stick", 1))
        if name == "leaves_oak" and rng.random() < 0.04:
            out.append(I.make("apple"))
        return out
    if name in CROP_PRODUCE:
        prod, seed = CROP_PRODUCE[name]
        stage = meta & 7
        if stage >= 7:
            out.append(I.make(prod, 1 + rng.randint(0, 2)))
            out.append(I.make(seed, 1 + rng.randint(0, 1)))
        else:
            out.append(I.make(seed, 1))
        return out
    if name == "flower":
        g = tile.get("genome") if tile else None
        return [I.make("flower_item", 1, g=g, col=(tile or {}).get("color"), hue=meta)]
    if name in ("glass", "glass_tinted", "glass_blue", "stained_glass", "ice", "window_frame") and tkind != "shears":
        return []
    if name in ("snow_layer",):
        return []
    if name == "gravel":
        return [I.make("flint" if rng.random() < 0.1 else "b:gravel")]
    if name == "clay":
        return [I.make("clay_ball", 4)]
    if name in ("berry_bush",):
        return [I.make("berries", 2 + rng.randint(0, 2))]
    if name in ("mushroom_red",):
        return [I.make("mushroom_red_item")]
    if name in ("mushroom_brown",):
        return [I.make("mushroom_brown_item")]
    if name in ("glow_mushroom",):
        return [I.make("glowcap")]
    if name in ("dead_bush",):
        return [I.make("stick", rng.randint(1, 2))]
    if name == "hay_bale":
        return [I.make("wheat", 9)]
    if name == "melon":
        return [I.make("melon_slice", 3 + rng.randint(0, 4))]
    if name == "beehive":
        return [I.make("honeycomb", 1 + rng.randint(0, 2))]
    if name == "scrap_heap":
        return [I.make("scrap_metal", 2 + rng.randint(0, 3))] + ([I.make("gear")] if rng.random() < 0.2 else [])
    key = "b:" + name
    if I.get(key):
        return [I.make(key)]
    return []
