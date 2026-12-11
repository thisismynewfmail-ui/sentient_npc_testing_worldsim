"""The player: body, inventory, outfit, skills, reputation, tags and party."""
import math
import random

from ..life.body import Body
from ..items.inventory import Inventory
from ..items import items as I
from ..items import clothing as C

REP_TAGS = ["hero", "friend", "soldier", "enemy", "thug", "musician", "merchant", "thief", "murderer", "healer", "lover",
            "benefactor", "outsider", "noble_ally", "traitor", "builder", "farmer", "scholar"]
SKILLS = ["melee", "knife", "firearm", "bow", "unarmed", "stealth", "speech", "trade", "crafting", "smithing", "cooking", "farming",
          "medicine", "music", "building", "mining", "woodcutting", "fishing", "alchemy", "animal_handling", "survival"]
MAP_SCALE = (0.01, 8.0)       # the world map's zoom, pixels per block (the largest worlds zoom out furthest)


def _num(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def clean_map_view(v):
    """The world map's saved view {"cx", "cz", "scale"} - or None for anything else (an older save, a damaged value)."""
    if not isinstance(v, dict):
        return None
    cx, cz, sc = _num(v.get("cx")), _num(v.get("cz")), _num(v.get("scale"))
    if cx is None or cz is None or sc is None:
        return None
    return {"cx": round(cx, 1), "cz": round(cz, 1), "scale": round(max(MAP_SCALE[0], min(MAP_SCALE[1], sc)), 4)}


def clean_marker(v):
    """The map marker {"x", "z", "y"} - or None."""
    if not isinstance(v, dict):
        return None
    x, z, y = _num(v.get("x")), _num(v.get("z")), _num(v.get("y"))
    if x is None or z is None:
        return None
    return {"x": round(x, 1), "z": round(z, 1), "y": int(y) if y is not None else None}


BOOKMARKS_MAX = 40            # the address book's places, at most
BOOKMARK_KINDS = ("town", "site", "spot")


def bookmark_name(v, default=""):
    """A bookmark's name: printable, one line, at most 48 characters (else the default)."""
    s = " ".join("".join(ch for ch in str(v or "") if ch.isprintable()).split())[:48].strip()
    return s or default


def clean_bookmarks(v):
    """The map's address book from player.json: [{"id", "kind" (town, site, spot), "name", "x", "z", "sub" (a town's
    type, a site's kind), "at" (the game time it was added)}], at most BOOKMARKS_MAX, each id once - anything damaged
    dropped."""
    out, seen = [], set()
    for b in v if isinstance(v, list) else []:
        if not isinstance(b, dict):
            continue
        bid, kind = str(b.get("id") or "")[:64], b.get("kind")
        x, z = _num(b.get("x")), _num(b.get("z"))
        if not bid or bid in seen or kind not in BOOKMARK_KINDS or x is None or z is None:
            continue
        seen.add(bid)
        out.append({"id": bid, "kind": kind, "name": bookmark_name(b.get("name"), "A place"), "x": round(x, 1), "z": round(z, 1),
                    "sub": str(b.get("sub") or "")[:32] or None, "at": _num(b.get("at")) or 0.0})
        if len(out) >= BOOKMARKS_MAX:
            break
    return out


def clean_presets(v):
    """The player's Display Stand presets from player.json: {name: cfg} with names of 1-24 printable characters (never
    a built-in one), at most 12, each cfg cleaned (a range that changed since is simply clamped)."""
    from .display_cfg import clean_cfg, preset_name, BUILTIN_PRESETS, PRESET_MAX
    out = {}
    if not isinstance(v, dict):
        return out
    for k, cfg in v.items():
        name = preset_name(k)
        if name is None or name != k or name in BUILTIN_PRESETS or not isinstance(cfg, dict):
            continue
        out[name] = clean_cfg(cfg)[0]
        if len(out) >= PRESET_MAX:
            break
    return out


class Player:
    def __init__(self, pid="player", name="Wanderer"):
        self.id = pid
        self.name = name
        self.pos = [0.0, 80.0, 0.0]
        self.vel = [0.0, 0.0, 0.0]
        self.yaw = 0.0
        self.pitch = 0.0
        self.crouch = False
        self.sprint = False
        self.on_ground = False
        self.body = Body(mass=72.0, height=1.78, fitness=0.6, sex="u", age=28)
        self.inv = Inventory(36)
        self.hotbar = 0
        self.outfit = {}
        self.wallet = 120.0
        self.skills = {s: 0.15 for s in SKILLS}
        self.rep = {}            # civ/town id -> {"score": -100..100, "tags": {tag: weight}}
        self.tags = {"outsider": 1.0}
        self.intimacy = {}       # town id -> 0..100 (raised by selling/donating resources)
        self.party = []          # npc ids following the player
        self.pets = []
        self.home = None         # plot key of an owned house
        self.favorite_npc = None
        self.stocks = {}         # ticker -> shares
        self.spawn = None
        self.gamemode = "survival"     # "creative" (F4): needs and health held full; NPC capsules (J)
        self.capsules = []             # people caught in capsules: [{"id", "name", "app", "t"}], last one out first
        self.last_input = 0.0
        self.noise = 0.0         # how much noise the player makes (for NPC hearing)
        self.visible = 1.0       # visibility factor (stealth)
        self.aim_target = None
        self.weapon_drawn = False
        self.dead = False
        self.known_npcs = {}
        self.grid = [None] * 4    # the 2x2 hand-crafting grid of the inventory screen
        self.sleeping = None      # {"pos": bed, "until": clock t} while asleep
        self.sitting = None       # seat position while seated
        self.open = None          # {"kind": "container"/"station", "pos": [x, y, z]} UI the player has open
        self.next_attack = 0.0
        self.bounty = 0.0         # unpaid fines for crimes witnessed by guards
        self.ammo_loaded = {}     # weapon key -> rounds in the magazine
        self.leash = None         # id of the person whose collar chain the player is holding
        self.waypoint = None      # [x, y, z] of the waypoint block set down last: respawn there, L to go back
        self.kit = 1              # starter-kit version (2: the NPC Collar, 3: a Waypoint, 4: an NPC Display Stand)
        self.visited = None       # ids of the towns the player has been inside (fast travel, sim/travel.py); None until known
        self.discovered = None    # ids of the towns the player has come within sight of (on their map; sim/travel.py); None until known
        self.found_sites = None   # "site:<id>" of the sites of the lost age the player has come upon themselves (on their map)
        self.map_view = None      # the world map's view when last closed: {"cx", "cz", "scale"} (sim/travel.py)
        self.marker = None        # the map marker set with a right-click: {"x", "z", "y"} (y from the world map) or None
        self.bookmarks = []       # the map's address book: the places bookmarked, newest first (clean_bookmarks; sim/travel.py)
        self.flying = False       # flying in creative mode (a double-press of Space in the browser); never saved
        self.display_presets = {}  # the player's own NPC Display Stand presets: {name: cfg} (sim/display.py; at most 12)
        self.granted_stand = False  # an older save was just given its Display Stand: the session says so on join; never saved

    def starter_kit(self, culture, rng):
        add = self.inv.add
        add(I.make("bread", 4))
        add(I.make("water_flask", 2))
        add(I.make("apple", 3))
        add(I.make("torch", 8))
        add(I.make("wood_axe"))
        add(I.make("wood_pickaxe"))
        add(I.make("dagger"))
        add(I.make("bandage", 3))
        add(I.make("seed_flower", 6, g=None))
        add(I.make("b:planks_oak", 32))
        add(I.make("b:cobblestone", 16))
        add(I.make("b:chest", 1))
        add(I.make("b:door_wood", 2))
        add(I.make("map_scroll", 1))
        self.give_collar()
        self.give_waypoint()
        self.give_display_stand()
        tags = {"practical": 0.8, "outdoorsy": 0.7, "casual": 0.4}
        self.outfit = C.make_outfit(rng, rng.choice("mf"), tags, None, culture, 2, "spring", False, quality_bias=-0.8)

    def give_collar(self):
        """The NPC Collar lives in hotbar slot 8: whatever was there moves to the first free slot."""
        if any(it and it.get("k") == "npc_collar" for it in self.inv.slots):
            return
        cur = self.inv.slots[7]
        self.inv.slots[7] = I.make("npc_collar")
        if cur:
            for i in list(range(9, self.inv.size)) + list(range(0, 9)):
                if self.inv.slots[i] is None:
                    self.inv.slots[i] = cur
                    break
        self.kit = max(getattr(self, "kit", 1), 2)

    def give_waypoint(self):
        """A Waypoint to set down wherever home is (in the hotbar if there's room, else the pack)."""
        if not any(it and it.get("k") == "b:waypoint" for it in self.inv.slots):
            self.inv.add(I.make("b:waypoint", 1))
        self.kit = max(getattr(self, "kit", 1), 3)

    def give_display_stand(self):
        """The NPC Display Stand: into the first free slot (the hotbar left as it is - a fresh kit's hotbar is full).
        kit 4 only once it is really there: with a full pack nothing is given, and it is tried again at the next load.
        Returns True when one was given now."""
        if any(it and it.get("k") == "b:display_stand" for it in self.inv.slots):
            self.kit = max(getattr(self, "kit", 1), 4)
            return False
        if self.inv.add(I.make("b:display_stand", 1)) is None:
            self.kit = max(getattr(self, "kit", 1), 4)
            return True
        return False

    # -- reputation --------------------------------------------------------
    def rep_entry(self, key):
        r = self.rep.get(key)
        if r is None:
            r = {"score": 0.0, "tags": {}}
            self.rep[key] = r
        return r

    def add_rep(self, keys, delta, tag=None, weight=0.1):
        for key in keys:
            if not key:
                continue
            r = self.rep_entry(key)
            r["score"] = max(-100.0, min(100.0, r["score"] + delta))
            if tag:
                r["tags"][tag] = min(1.0, r["tags"].get(tag, 0.0) + weight)
        if tag:
            self.tags[tag] = min(1.0, self.tags.get(tag, 0.0) + weight * 0.5)

    def standing(self, key):
        r = self.rep.get(key)
        if not r:
            return "stranger"
        s = r["score"]
        if s <= -60:
            return "hunted"
        if s <= -25:
            return "hated"
        if s < 15:
            return "neutral"
        if s < 50:
            return "accepted"
        return "beloved"

    # -- equipment ---------------------------------------------------------
    def held(self):
        return self.inv.slots[self.hotbar]

    def modesty(self):
        return C.modesty_state(self.outfit)

    def armed(self):
        h = self.held()
        if not h:
            return 0.0
        d = I.get(h["k"])
        if d and d.get("weapon") and d["cat"] == "weapon":
            return 1.0 if "firearm" in d["tags"] else 0.6
        return 0.0

    # -- serialisation -------------------------------------------------------
    def to_json(self):
        return {"id": self.id, "name": self.name, "pos": self.pos, "yaw": self.yaw, "pitch": self.pitch, "body": self.body.to_json(),
                "inv": self.inv.to_json(), "hotbar": self.hotbar, "outfit": self.outfit, "wallet": self.wallet, "skills": self.skills,
                "rep": self.rep, "tags": self.tags, "intimacy": self.intimacy, "party": self.party, "pets": self.pets,
                "home": self.home, "favorite_npc": self.favorite_npc, "stocks": self.stocks, "spawn": self.spawn,
                "gamemode": self.gamemode, "known_npcs": self.known_npcs, "grid": self.grid, "bounty": self.bounty,
                "ammo_loaded": self.ammo_loaded, "capsules": self.capsules, "leash": self.leash, "kit": self.kit,
                "waypoint": self.waypoint, "visited": sorted(self.visited) if self.visited is not None else None,
                "discovered": sorted(self.discovered) if self.discovered is not None else None,
                "found_sites": sorted(self.found_sites) if self.found_sites is not None else None,
                "map_view": self.map_view, "marker": self.marker, "bookmarks": self.bookmarks, "display_presets": self.display_presets}

    @classmethod
    def from_json(cls, d):
        p = cls(d.get("id", "player"), d.get("name", "Wanderer"))
        p.pos = list(d.get("pos", p.pos))
        p.yaw = d.get("yaw", 0.0)
        p.pitch = d.get("pitch", 0.0)
        if "body" in d:
            p.body = Body.from_json(d["body"])
        if "inv" in d:
            p.inv = Inventory.from_json(d["inv"])
        for k in ("hotbar", "outfit", "wallet", "skills", "rep", "tags", "intimacy", "party", "pets", "home", "favorite_npc",
                  "stocks", "spawn", "gamemode", "known_npcs", "grid", "bounty", "ammo_loaded", "capsules", "leash", "kit", "waypoint"):
            if k in d:
                setattr(p, k, d[k])
        if isinstance(d.get("visited"), list):
            p.visited = [str(v) for v in d["visited"]]   # (a save from before fast travel has none: sim/travel.py fills it in)
        # (a save from before the map showed only what you have found has neither: sim/travel.py starts them from the visited)
        if isinstance(d.get("discovered"), list):
            p.discovered = [str(v) for v in d["discovered"]]
        if isinstance(d.get("found_sites"), list):
            p.found_sites = [str(v) for v in d["found_sites"] if str(v).startswith("site:")]
        p.map_view = clean_map_view(d.get("map_view"))   # (older saves have neither: the map opens on you, no marker)
        p.marker = clean_marker(d.get("marker"))
        p.bookmarks = clean_bookmarks(d.get("bookmarks"))      # (an older save has none: an empty address book)
        p.display_presets = clean_presets(d.get("display_presets"))
        for s in SKILLS:
            p.skills.setdefault(s, 0.15)     # skills added since the save was made
        if getattr(p, "kit", 1) < 2:
            p.give_collar()                  # a world from before the collar: it turns up in slot 8 (or the first free one)
        if getattr(p, "kit", 1) < 3 and p.waypoint is None:
            p.give_waypoint()                # ... and from before waypoints: one of those too
        if getattr(p, "kit", 1) < 4 and p.give_display_stand():
            p.granted_stand = True           # ... and from before the Display Stand: one, once (the session says so on join)
        return p

    def hud(self):
        b = self.body
        return {"health": round(b.health(), 3), "hunger": round(1 - b.hunger, 3), "thirst": round(1 - b.thirst, 3),
                "energy": round(b.energy, 3), "stamina": round(b.stamina, 3), "temp": round(b.temp, 1), "bleed": round(b.total_bleed(), 2),
                "pain": round(b.pain, 2), "bac": round(b.bac, 3), "nausea": round(b.nausea, 2), "wallet": round(self.wallet, 2),
                "conscious": round(b.consciousness, 2), "breath": round(b.breath, 2), "alive": b.alive, "hr": round(b.hr),
                "spo2": round(b.spo2), "modesty": self.modesty(), "god": b.god, "blood": round(b.blood / max(1.0, b.blood_max), 3),
                "bladder": round(b.bladder, 3), "hygiene": round(b.hygiene, 3), "wet": round(b.wet, 2), "bounty": round(self.bounty, 1),
                "sleeping": bool(self.sleeping), "sitting": self.sitting is not None, "drawn": self.weapon_drawn,
                "shock": b.shock_class(), "effects": [e[0] for e in b.effects][:6], "creative": self.gamemode == "creative",
                "capsules": len(self.capsules)}

    def hold_full(self):
        """Creative mode: every meter stays full - no hunger, thirst, tiredness, lost stamina, injury or chill."""
        b = self.body
        b.god = True
        if b.health() < 0.999 or b.blood < b.blood_max or b.temp != 37.0 or b.pain > 0:
            b.full_heal()
        b.hunger = b.thirst = 0.0
        b.dehyd = b.starve = 0.0
        b.energy = b.stamina = 1.0
        b.bladder = 0.0
        b.hygiene = 1.0
        b.pain = 0.0
        b.breath = 1.0
