"""Application: settings, profile, save management, HTTP API and WebSocket dispatch."""
import json
import os
import re
import shutil
import threading
import time
import traceback

from . import VERSION, GAME_TITLE
from .persist import writer
from .core import errors

DEFAULT_KEYS = {
    "forward": ["KeyW", "ArrowUp"], "back": ["KeyS", "ArrowDown"], "left": ["KeyA", "ArrowLeft"], "right": ["KeyD", "ArrowRight"],
    "jump": ["Space", ""], "sprint": ["ShiftLeft", ""], "crouch": ["KeyC", "AltLeft"], "interact": ["KeyE", "Mouse2"],
    "attack": ["Mouse0", ""], "use": ["Mouse2", "KeyF"], "waypoint_show": ["KeyO", ""], "waypoint_tp": ["KeyL", ""], "inventory": ["Tab", "KeyI"], "drop": ["KeyQ", ""],
    "map": ["KeyM", ""], "chat": ["KeyT", "Enter"], "inspect_npc": ["F2", ""], "admin": ["F6", ""], "debug": ["F7", ""], "npc_debug": ["F10", ""], "creative": ["F4", ""], "capsule": ["KeyJ", ""],
    "capsule_prev": ["PageUp", ""], "capsule_next": ["PageDown", ""],
    "party": ["KeyP", ""], "journal": ["KeyJ", ""], "market": ["KeyK", ""], "thoughts": ["KeyR", ""], "pause": ["Escape", ""],
    "screenshot": ["F9", ""], "hotbar1": ["Digit1", ""], "hotbar2": ["Digit2", ""], "hotbar3": ["Digit3", ""],
    "hotbar4": ["Digit4", ""], "hotbar5": ["Digit5", ""], "hotbar6": ["Digit6", ""], "hotbar7": ["Digit7", ""],
    "hotbar8": ["Digit8", ""], "hotbar9": ["Digit9", ""], "zoom": ["KeyZ", ""], "walk_toggle": ["CapsLock", ""],
    "lean_left": ["", ""], "lean_right": ["", ""], "holster": ["KeyH", ""], "sit": ["KeyX", ""],
}

DEFAULT_SETTINGS = {
    "controls": {"keys": DEFAULT_KEYS, "sensitivity": 1.0, "invert_y": False, "fov": 90, "toggle_crouch": False,
                 "toggle_sprint": False, "raw_input": True, "head_bob": True},
    "graphics": {"view_distance": 7, "clouds": True, "shadows": True, "ambient_occlusion": True, "weather_particles": True,
                 "npc_detail": "high", "max_fps": 0, "pixel_ratio": 1.0, "fog": True},
    "gameplay": {"aging": True, "bright_night": False, "time_scale": 1.0, "season_lock": None, "season": None,
                 "difficulty": "normal", "autosave_minutes": 5, "show_thoughts": True, "subtitles": True, "gore": True,
                 "romance": True, "show_names": True, "skinny": False, "grave_zombies": False,
                 "strong_language": True,        # (18+, ai/rating.py): rougher words and rawer distress, once the notice is accepted
                 "appearance": {"sex": "m", "skin": "#e6bc98", "hair": "#3a2a1a", "style": "crew", "eye": "#4a6a8a", "facial": "none", "form": None}},
    "audio": {"master": 0.8, "music": 0.5, "effects": 0.8, "voices": 0.8},
    "llm": {"enabled": True, "endpoint": "http://10.0.0.125:5080/v1", "api_key": "", "model": "", "context": 8192,
            "max_tokens": 320, "temperature": None, "top_p": None, "top_k": None, "min_p": None, "repeat_penalty": None,
            "use_endpoint_sampling": True, "think": "off", "timeout": 25, "concurrency": 2},
}
# the look of the world (web/js/env.js, world.js, clouds.js, particles.js, glow.js): each effect can be switched off
DEFAULT_SETTINGS["graphics"].update({"cloud_shadows": True, "ambient_particles": True, "glow": True, "biome_colors": True,
                                     "ground_fx": True, "sun_shadows": False})


def deep_merge(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


def safe_name(name):
    s = re.sub(r"[^A-Za-z0-9 _\-]", "", name or "").strip()
    return s[:40] or "World"


class App:
    def __init__(self, root, data_dir):
        self.root = root
        self.data_dir = data_dir
        self.save_root = os.path.join(data_dir, "saves")
        os.makedirs(self.save_root, exist_ok=True)
        errors.set_log_dir(data_dir)      # errors caught in the game loop also go to <data>/errors.log
        self.settings_path = os.path.join(data_dir, "settings.json")
        self.profile_path = os.path.join(data_dir, "profile.json")
        self.settings = deep_merge(DEFAULT_SETTINGS, self._read_json(self.settings_path, {}))
        # keys missing from older settings files
        self.settings["controls"]["keys"] = deep_merge(DEFAULT_KEYS, self.settings["controls"].get("keys", {}))
        self.profile = self._read_json(self.profile_path, {})
        self.session = None
        self.clients = []
        self.lock = threading.RLock()
        self.job = None          # {"kind": "create"/"load", "progress": 0..1, "label": str, "error": None}
        from .ai.llm import LLMClient
        self.llm = LLMClient(self)
        self.menu_npc = None
        self.shutdown_event = threading.Event()
        self.unload_lock = threading.Lock()

    # ------------------------------------------------------------------ files
    def _read_json(self, path, default):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return default

    def _write_json(self, path, data):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, path)

    def save_settings(self):
        self._write_json(self.settings_path, self.settings)

    def save_profile(self):
        self._write_json(self.profile_path, self.profile)

    # ------------------------------------------------------------------ saves
    def list_saves(self):
        writer.flush(timeout=5.0)             # show what was just saved
        out = []
        for name in sorted(os.listdir(self.save_root)):
            meta = self._read_json(os.path.join(self.save_root, name, "world.json"), None)
            if not meta:
                continue
            out.append({"dir": name, "name": meta.get("name", name), "seed": meta.get("seed"), "created": meta.get("created"),
                        "last_played": meta.get("last_played"), "day": meta.get("day", 0), "label": meta.get("time_label", ""),
                        "towns": meta.get("towns", 0), "npcs": meta.get("npcs", 0), "size": meta.get("size"),
                        "player_town": meta.get("player_town"), "version": meta.get("version"),
                        "type": meta.get("world_type") or "Continents"})
        out.sort(key=lambda s: s.get("last_played") or 0, reverse=True)
        return out

    # ------------------------------------------------------------------ progress
    CHRONICLE_TAGS = ("Year ", "Before memory:", "The chronicle begins")

    def progress(self, label, frac):
        with self.lock:
            if self.job:
                self.job["label"] = label
                self.job["progress"] = round(float(frac), 3)
                if label.startswith(self.CHRONICLE_TAGS):
                    # the history as it is being written: the New World screen shows it line by line
                    ch = self.job.setdefault("chronicle", [])
                    if not ch or ch[-1] != label:
                        ch.append(label)
                        self.job["chronicle_n"] = self.job.get("chronicle_n", 0) + 1
                        if len(ch) > 80:
                            del ch[:len(ch) - 80]
        self.broadcast({"t": "progress", "label": label, "p": round(float(frac), 3)})

    def _run_job(self, kind, fn):
        def runner():
            try:
                fn()
                with self.lock:
                    self.job["done"] = True
                    self.job["progress"] = 1.0
                self.broadcast({"t": "job_done", "kind": kind, "world": self.session.meta["name"] if self.session else None})
            except Exception as e:
                traceback.print_exc()
                with self.lock:
                    self.job["error"] = str(e)
                self.broadcast({"t": "job_error", "kind": kind, "error": str(e)})
        with self.lock:
            if self.job and not self.job.get("done") and not self.job.get("error"):
                return False
            self.job = {"kind": kind, "progress": 0.0, "label": "Starting", "error": None, "done": False}
        threading.Thread(target=runner, name="job-" + kind, daemon=True).start()
        return True

    def new_world(self, params):
        from .sim.session import create_session
        name = safe_name(params.get("name") or "New World")
        d = name
        k = 2
        while os.path.exists(os.path.join(self.save_root, d)):
            d = "%s %d" % (name, k)
            k += 1
        seed = params.get("seed")
        try:
            seed = int(seed)
        except (TypeError, ValueError):
            from .core.rng import str_hash
            seed = str_hash(str(seed)) % (2 ** 31) if seed else int(time.time() * 1000) % (2 ** 31)
        from .world import options as WO
        size = WO.snap_size(params.get("size", 4096))
        start = params.get("start", "town")
        options = {"party": bool(params.get("party", True)), "player_name": params.get("player_name") or "Wanderer",
                   "start": start if start in WO.START_KEYS else "town", "world": WO.normalize(params.get("world"))}

        def work():
            self.unload()
            writer.flush()
            sess = create_session(self, os.path.join(self.save_root, d), name, seed, size, options, self.progress)
            self.session = sess
            sess.start()
            self.profile["last_world"] = d
            self.save_profile()
        return self._run_job("create", work), d

    def load_world(self, dirname):
        from .sim.session import load_session

        def work():
            self.unload()
            writer.flush()                    # the last save of this or another world is on disk
            sess = load_session(self, os.path.join(self.save_root, dirname), self.progress)
            self.session = sess
            sess.start()
            self.profile["last_world"] = dirname
            self.save_profile()
        return self._run_job("load", work)

    def unload(self):
        """Stop the world, save it, and make sure the save is on disk before returning.  Tearing down the
        worker pools happens afterwards in the background: it can block on some systems, and it must never
        hold up 'Save & quit' (the save is already safe by then)."""
        with self.unload_lock:                # two quit requests at once (a double click) tear down only once
            s = self.session
            if s is None:
                return
            errors.flush()                    # how often a repeating error happened since its last line
            self.session = None               # nothing new reaches the old world from here on
            t0 = time.time()
            try:
                s.stop()
            except Exception:
                traceback.print_exc()
            try:
                s.save(lock_timeout=15.0)
            except Exception:
                traceback.print_exc()
            writer.flush(timeout=30.0)
            dt = time.time() - t0
            if dt > 3.0:
                print("saving the world took %.1f s" % dt)
            threading.Thread(target=self._teardown, args=(s,), name="teardown", daemon=True).start()

    @staticmethod
    def _teardown(s):
        try:
            s.shutdown()
        except Exception:
            traceback.print_exc()

    def delete_world(self, dirname):
        if self.session and os.path.basename(self.session.dir) == dirname:
            self.unload()
        writer.flush()                        # nothing may be written into it after it is gone
        path = os.path.join(self.save_root, safe_name(dirname) if dirname != safe_name(dirname) else dirname)
        if os.path.isdir(path) and os.path.abspath(path).startswith(os.path.abspath(self.save_root)):
            shutil.rmtree(path, ignore_errors=True)
            return True
        return False

    # ------------------------------------------------------------------ http
    def http_get(self, path, q):
        if path == "state":
            with self.lock:
                job = dict(self.job) if self.job else None
            return 200, {"title": GAME_TITLE, "version": VERSION, "session": self.session is not None,
                         "world": self.session.meta["name"] if self.session else None, "job": job,
                         "last_world": self.profile.get("last_world")}, "json"
        if path == "saves":
            return 200, {"saves": self.list_saves()}, "json"
        if path == "settings":
            return 200, self.settings, "json"
        if path == "profile":
            return 200, self.profile_view(), "json"
        if path == "registry":
            return 200, self.registry(), "json"
        if path == "world_options":
            from .world import options as WO
            return 200, WO.schema(), "json"
        if path == "preview.png":
            # a quick low-resolution look at the world a seed and options would make (the New World screen)
            from .world.preview import preview_png
            try:
                png = preview_png(q.get("seed"), q.get("size", 4096), q.get("opts"))
            except Exception as e:
                traceback.print_exc()
                return 400, {"error": str(e)}, "json"
            return 200, png, "image/png"
        if path == "llm/probe":
            return 200, self.llm.probe(force=q.get("force") == "1"), "json"
        if path == "worldmap.png":
            if not self.session:
                return 404, {"error": "no world"}, "json"
            return 200, self.session.map_png(), "image/png"
        if path == "worldmap.json":
            if not self.session:
                return 404, {"error": "no world"}, "json"
            return 200, self.session.map_info(), "json"
        if path == "npc":
            if not self.session:
                return 404, {"error": "no world"}, "json"
            with self.session.lock:
                return 200, self.session.npc_detail(q.get("id")), "json"
        if self.session:
            with self.session.lock:
                res = self.session.http_get(path, q)
            if res is not None:
                return res
        return 404, {"error": "unknown endpoint " + path}, "json"

    def http_post(self, path, body):
        if path == "new":
            ok, d = self.new_world(body)
            return (200 if ok else 409), {"ok": ok, "dir": d}, "json"
        if path == "load":
            ok = self.load_world(body.get("dir") or self.profile.get("last_world"))
            return (200 if ok else 409), {"ok": ok}, "json"
        if path == "save":
            if not self.session:
                return 404, {"error": "no world"}, "json"
            n = self.session.save()
            return 200, {"ok": True, "chunks": n}, "json"
        if path == "quit":
            self.unload()
            return 200, {"ok": True}, "json"
        if path == "shutdown":
            # leave the game entirely: save, then let main() stop the server once this reply is out
            self.unload()
            threading.Timer(0.4, self.shutdown_event.set).start()
            return 200, {"ok": True}, "json"
        if path == "menu_npc/greet":
            from .ai.menu_npc import greeting
            return 200, greeting(self) or {"say": ""}, "json"
        if path == "delete":
            return 200, {"ok": self.delete_world(body.get("dir", ""))}, "json"
        if path == "settings":
            self.settings = deep_merge(self.settings, body)
            self.save_settings()
            if self.session:
                self.session.apply_settings(self.settings)
            self.llm.configure()
            return 200, self.settings, "json"
        if path == "settings/reset":
            self.settings = json.loads(json.dumps(DEFAULT_SETTINGS))
            self.save_settings()
            return 200, self.settings, "json"
        if path == "menu_npc/talk":
            return 200, self.menu_talk(body.get("text", "")), "json"
        if self.session:
            with self.session.lock:
                res = self.session.http_post(path, body)
            if res is not None:
                return res
        return 404, {"error": "unknown endpoint " + path}, "json"

    def registry(self):
        from .world import blocks as B
        from .items import items as I
        from .items import clothing as C
        from .items import crafting as K
        from .sim.creatures import SPECIES
        from .sim.player import SKILLS, REP_TAGS
        from .sim.clock import MONTHS, SEASONS
        stations = [{"key": k, "label": lab, "prof": prof, "store": store, "color": "#%02x%02x%02x" % tuple(col), "motif": motif}
                    for (k, lab, prof, store, col, motif) in B.STATION_DEFS]
        species = {k: {"w": v[0], "h": v[1], "speed": v[2], "temper": v[5], "model": v[6], "color": "#%02x%02x%02x" % tuple(v[7])}
                   for k, v in SPECIES.items()}
        return {"blocks": B.client_registry(), "items": I.client_registry(), "clothes": C.client_templates(),
                "recipes": K.client_recipes(), "upgrades": [{"station": k[0], "tier": k[1], "need": v} for k, v in K.UPGRADES.items()],
                "stations": stations, "species": species, "skills": SKILLS, "rep_tags": REP_TAGS, "slots": C.SLOTS,
                "months": MONTHS, "seasons": SEASONS, "palettes": C.PALETTES, "version": VERSION}

    # ------------------------------------------------------------------ favourite NPC on the menu
    def profile_view(self):
        fav = self.profile.get("favorite")
        return {"favorite": fav, "last_world": self.profile.get("last_world")}

    def menu_talk(self, text):
        from .ai.menu_npc import menu_reply
        return menu_reply(self, text)

    # ------------------------------------------------------------------ websocket
    def connect(self, ws):
        conn = {"ws": ws, "id": id(ws), "joined": time.time(), "player": None}
        with self.lock:
            self.clients.append(conn)
        ws.send_json({"t": "hello", "title": GAME_TITLE, "version": VERSION, "session": self.session is not None})
        return conn

    def disconnect(self, conn):
        with self.lock:
            if conn in self.clients:
                self.clients.remove(conn)
        if self.session:
            self.session.on_disconnect(conn)

    def broadcast(self, msg):
        from .net.websocket import dumps
        data = dumps(msg)                          # (never a bare NaN the browser can't read)
        with self.lock:
            clients = list(self.clients)
        for c in clients:
            c["ws"].send_text(data)

    def on_message(self, conn, msg):
        t = msg.get("t")
        if t == "ping":
            conn["ws"].send_json({"t": "pong", "c": msg.get("c"), "s": time.time()})
            return
        if self.session:
            self.session.on_message(conn, msg)
