"""NPC record: identity, genome, phenotype, persona, body, mind, belongings, home and work.

Every NPC is generated within the world's lore at genesis and written to
saves/<world>/npcs/<id>.json.  Records are persistent until death (and kept
afterwards as part of history).  Children are made from both parents'
genomes (meiosis + mutation) and inherit the family's culture, home, class
and a share of belongings.
"""
import math
import random

from ..core.rng import hash64, clamp
from ..world import names as N
from ..items import clothing as C
from ..items import items as I
from ..items.inventory import Inventory
from .genome import Genome, human_phenotype
from .persona import derive_tags, derive_values, derive_stats, derive_interests, skills_for
from .body import Body
from .mind import Mind

YEAR = 1200.0 * 36  # seconds per in-game year (20 min days, 36 days a year)

HAIR_STYLES = {
    "f": {"short": ["pixie", "bob", "short_waves"],
          "medium": ["shoulder", "layered", "ponytail", "braid", "side_ponytail", "bun_sticks", "messy_bun"],
          "long": ["long_straight", "long_waves", "hime", "twin_braids", "twin_tails", "high_ponytail", "space_buns", "bun", "updo"]},
    "m": {"short": ["buzz", "crew", "side_part", "messy", "slick_back", "undercut"], "medium": ["shaggy", "swept", "curly_top"],
          "long": ["long_tied", "long_loose", "warrior_braid"]},
}
FACIAL_HAIR = ["none", "stubble", "moustache", "goatee", "short_beard", "full_beard", "mutton_chops"]


def choose_hair(rng, sex, tags, culture, age, phen):
    """Hair style follows persona (inherited temperament + culture + class), not genes."""
    if sex == "f":
        length = "long" if rng.random() < 0.45 + tags.get("traditional", 0) * 0.3 + tags.get("romantic", 0) * 0.1 else \
            "medium" if rng.random() < 0.6 else "short"
        if tags.get("sporty", 0) > 0.5 and rng.random() < 0.5:
            style = "high_ponytail"
        elif tags.get("formal", 0) > 0.5 or tags.get("aristocratic", 0) > 0.5:
            style = rng.choice(["updo", "bun", "long_waves"])
        elif tags.get("rebellious", 0) > 0.5:
            style = rng.choice(["pixie", "bob", "short_waves", "bun_sticks"])
        elif age < 13 and rng.random() < 0.45:
            style = rng.choice(["twin_tails", "twin_braids", "ponytail", "space_buns", "bob"])
        else:
            style = rng.choice(HAIR_STYLES["f"][length])
        facial = "none"
    else:
        length = "short" if rng.random() < 0.7 - tags.get("rebellious", 0) * 0.3 - (0.3 if culture in ("frost", "verdant") else 0) else \
            ("medium" if rng.random() < 0.6 else "long")
        if tags.get("formal", 0) > 0.5 or tags.get("professional", 0) > 0.6:
            style = rng.choice(["side_part", "slick_back", "crew"])
        elif tags.get("disciplined", 0) > 0.6 or tags.get("martial", 0) > 0.4:
            style = rng.choice(["buzz", "crew"])
        else:
            style = rng.choice(HAIR_STYLES["m"][length])
        facial = "none"
        if age >= 17:
            p = 0.35 + (0.35 if culture in ("frost", "stone") else 0) - (0.2 if tags.get("formal", 0) > 0.5 else 0)
            if rng.random() < p:
                facial = rng.choice(FACIAL_HAIR[1:]) if culture not in ("frost", "stone") else rng.choice(["full_beard", "short_beard", "full_beard"])
    if phen.get("bald", 0) > 0.6 and sex == "m":
        style = "bald"
    elif phen.get("bald", 0) > 0.35 and sex == "m":
        style = "receding"
    return {"style": style, "length": length, "facial": facial}


def age_of(npc):
    return npc.age


class NPC:
    """In-memory NPC.  Light fields stay hot; body/mind are created lazily for latent NPCs."""

    def __init__(self, d):
        self.d = d
        self.id = d["id"]
        self.age = d.get("age", 30.0)
        self.genome = Genome.from_json(d.get("genome"))
        self.phen = d.get("phen") or human_phenotype(self.genome, self.age)
        self.tags = d.get("tags", {})
        self.values = d.get("values", {})
        self.stats = d.get("stats", {})
        self.skills = d.get("skills", {})
        self.inv = Inventory.from_json(d["inv"]) if d.get("inv") else Inventory(24)
        C.refresh_wardrobe(d)                     # older saves: the generation-2 peoples get clothes of their own
        C.cover_newborn(d)                        # ... and a baby born in an older version something over the legs
        self.outfit = d.get("outfit", {})
        self.body = Body.from_json(d["body"]) if d.get("body") else self._new_body()
        if d.get("god"):                          # God mode for a person: hurt, but never down (older saves had invulnerable)
            self.body.god = False
            self.body.immortal = True
        self.mind = Mind.from_json(d.get("mind"))
        self.mind.set_persona((self.phen or {}).get("temper"), self.tags, self.values)
        self.state = d.get("state", "background")
        self.pos = list(d.get("pos") or [0.0, 0.0, 0.0])
        self.yaw = d.get("yaw", 0.0)
        # transient (active simulation)
        self.vel = [0.0, 0.0, 0.0]
        self.path = None
        self.action = None
        self.plan = []
        self.look = None
        self.head_yaw = 0.0
        self.anim = "idle"
        self.pose = None
        self.held = None
        self.expression = ("neutral", 0.0)
        self.speech = None
        self.speech_t = 0.0
        self.percepts = []
        self.heard = []
        self.watched = 0.0          # how watched they feel right now (0..1), by anyone - see npcs._watched
        self.watched_str = 0.0      # the same, counting only people outside family and partner
        self.watched_by = []        # [(id, weight)] of the eyes on them, strongest first
        self.p_seen = 0.0           # how long the player's view has been on them (smoothed)
        self.next_think = 0.0
        self.next_perceive = 0.0
        self.busy_until = 0.0
        self.on_ground = True
        self.crouch = False
        self.duck = False
        self.sitting = None
        self.sleeping = False
        self.target = None
        self.combat = None
        self.llm_pending = False
        self.llm_result = None
        self.debug = {}
        self.dirty = False
        self.stuck = 0.0
        self.last_pos = list(self.pos)
        self.fall_start = None
        self.hp_events = []

    def _new_body(self):
        p = self.phen
        h = self.d.get("health") or {}
        b = Body(mass=p["weight"], height=p["height"], fitness=self.d.get("fitness", 0.5), sex=p["sex"], age=self.age)
        b.immune = 0.4 + (self.phen.get("health", {}).get("immune", 0.5)) * 0.5
        return b

    # -- identity --------------------------------------------------------
    @property
    def name(self):
        return self.d["name"]

    @property
    def sex(self):
        return self.phen["sex"]

    @property
    def town(self):
        return self.d.get("town")

    @property
    def profession(self):
        return self.d.get("profession")

    @property
    def wallet(self):
        return self.d.get("wallet", 0.0)

    @wallet.setter
    def wallet(self, v):
        self.d["wallet"] = round(max(0.0, v), 2)

    @property
    def alive(self):
        return self.state != "dead" and self.body.alive

    def adult(self):
        return self.age >= 18.0

    def is_god(self):
        return self.d.get("god", False)

    def walk_speed(self):
        """Blocks per second when walking: agility, age, injuries, intoxication and exhaustion all matter."""
        base = 1.55 + self.stats.get("agility", 0.5) * 0.6
        if self.age < 10:
            base *= 0.75
        elif self.age > 70:
            base *= 0.7
        pg = getattr(self, "preg", 0.0)
        if pg > 0.5:
            base *= 1.0 - (pg - 0.5) * 0.5            # heavier steps toward the end
        return max(0.4, base * self.body.mobility())

    def wealth_tier(self):
        w = self.wallet + self.inv.total_value() * 0.3
        return 0 if w < 25 else 1 if w < 120 else 2 if w < 600 else 3 if w < 3000 else 4

    def refresh_phenotype(self):
        p = human_phenotype(self.genome, self.age, self.d.get("diet", 0.6), self.d.get("wealth01", 0.5), self.d.get("activity_level", 0.5))
        self.phen = p
        self.body.height = p["height"]
        self.body.mass = p["weight"]
        self.body.age = self.age
        self.body.blood_max = 70.0 * p["weight"]
        self.body.blood = min(self.body.blood, self.body.blood_max)

    def style_score(self):
        if not self.outfit:
            return 0.0
        qs = [int(i.get("q", 1)) for i in self.outfit.values()]
        return clamp(1.1 - (sum(qs) / len(qs)) * 0.2 + C.outfit_formality(self.outfit) * 0.2)

    def modesty_exposure(self):
        # held in a Display Stand's field: its light covers them (sim/display.py) - nobody sees a held person undressed
        # (code that needs the real exposure calls C.modesty_state(n.outfit) itself)
        return 0.0 if self.d.get("display") else C.modesty_state(self.outfit)

    def attraction_view(self):
        return {"age": self.age, "phen": self.phen, "orientation": self.d.get("orientation", "hetero"),
                "taste_seed": self.d.get("taste_seed", 0.5), "hygiene": self.body.hygiene, "style_score": self.style_score()}

    # -- serialisation -------------------------------------------------------
    def to_json(self, full=True):
        d = self.d
        d["age"] = round(self.age, 4)
        d["phen"] = self.phen
        d["tags"] = self.tags
        d["values"] = self.values
        d["stats"] = self.stats
        d["skills"] = self.skills
        d["inv"] = self.inv.to_json()
        d["outfit"] = self.outfit
        d["state"] = self.state
        d["pos"] = [round(c, 3) for c in self.pos]
        d["yaw"] = round(self.yaw, 3)
        if full:
            d["genome"] = self.genome.to_json()
            d["body"] = self.body.to_json()
            d["mind"] = self.mind.to_json()
        return d

    def appearance(self):
        """Everything the client needs to build and dress the model."""
        p = self.phen
        return {"sex": p["sex"], "age": round(self.age, 1), "h": p["height"], "w": p["weight"], "fat": p["body_fat"],
                "build": p["build"], "skin": p["skin"], "eye": p["eye"], "hair": p["hair"], "hairtex": p["hair_texture"],
                "hairstyle": self.d.get("hair", {}), "face": p["face"], "traits": p["traits"], "outfit": self.outfit,
                "makeup": self.d.get("makeup"), "seed": hash64(self.id) % 100000, "form": p.get("form")}


# ---------------------------------------------------------------------------
def backstory(rng, d, town, hist):
    """A short biography tied to real events of the town's chronicle."""
    first, last = d["first"], d["last"]
    lines = []
    born_year = int(hist.present_year - d["age"]) if hist else 2000
    lines.append("%s %s was born in %s in %d." % (first, last, town["name"] if town else "the wilds", born_year))
    evs = []
    if hist and town:
        for eid in town.get("events", []):
            if 0 <= eid < len(hist.events):
                e = hist.events[eid]
                if e["y"] >= born_year - 40:
                    evs.append(e)
    if evs:
        e = rng.choice(evs)
        if e["y"] >= born_year:
            lines.append("They remember %s (%d): %s" % ("the year" if rng.random() < 0.5 else "how in", e["y"], e["text"]))
        else:
            lines.append("Their family still tells of %d, when %s" % (e["y"], e["text"][0].lower() + e["text"][1:]))
    prof = d.get("profession")
    if prof:
        lines.append(rng.choice(["They took up the trade of %s young." % prof.replace("_", " "),
                                 "They work as a %s, as their %s did before them." % (prof.replace("_", " "), rng.choice(["mother", "father", "grandmother", "uncle"])),
                                 "Life led them to work as a %s." % prof.replace("_", " ")]))
    tags = d.get("tags", {})
    if tags.get("romantic", 0) > 0.5:
        lines.append("They dream of a great love.")
    if tags.get("greedy", 0) > 0.6:
        lines.append("Coin matters to them more than they admit.")
    if tags.get("pious", 0) > 0.6:
        lines.append("Faith guides their every step.")
    if tags.get("adventurous", 0) > 0.6:
        lines.append("They long to see what lies beyond the hills.")
    return " ".join(lines)


def make_npc(rng, nid, town, hist, sex=None, age=None, last=None, profession=None, wealth_tier=None, genome=None, culture=None,
             role=None, born_t=None):
    """Generate a complete NPC record dict."""
    culture = culture or (town["culture"] if town else "hearth")
    sex = sex or rng.choice("mf")
    if age is None:
        age = clamp(rng.gauss(34, 16), 0.5, 88)
    g = genome or Genome.random_human(rng, culture, sex)
    sex = g.sex
    wt = wealth_tier if wealth_tier is not None else int(round(clamp((town or {}).get("wealth", 0.4) * 4.2 - 0.3 + rng.uniform(-1.2, 1.2), 0, 4)))
    phen = human_phenotype(g, age, 0.45 + wt * 0.08, wt / 4.0, 0.5)
    first = N.given_name(rng, culture, "F" if sex == "f" else "M")
    last = last or N.surname(rng, culture)
    tags = derive_tags(rng, phen["temper"], culture, wt, profession, age, sex, phen["traits"])
    d = {"id": nid, "first": first, "last": last, "name": "%s %s" % (first, last), "sex": sex, "age": round(age, 3),
         "culture": culture, "civ": (town or {}).get("civ"), "town": (town or {}).get("id"), "family": {"children": [], "siblings": []},
         "genome": g.to_json(), "phen": phen, "tags": tags, "values": derive_values(phen["temper"], culture),
         "stats": derive_stats(phen["temper"], phen["health"], age, sex, phen), "interests": derive_interests(rng, tags, culture, profession),
         "skills": skills_for(rng, profession, age, phen["temper"]), "profession": profession, "job": None, "home": None,
         "wallet": round(max(0.0, rng.uniform(0.5, 1.5) * [8, 45, 180, 900, 5000][wt]), 2), "wealth_tier": wt,
         "state": "background", "pos": [0.0, 0.0, 0.0], "role": role, "god": False,
         "orientation": "hetero" if rng.random() < 0.88 else ("homo" if rng.random() < 0.6 else "bi"),
         "taste_seed": round(rng.random(), 3), "fitness": phen["health"]["fitness"],
         "hair": choose_hair(rng, sex, tags, culture, age, phen), "loc": {"kind": "home", "key": None},
         "born_t": born_t if born_t is not None else -age * YEAR, "created_t": 0.0}
    d["makeup"] = (sex == "f" and age > 15 and (tags.get("flashy", 0) + tags.get("elegant", 0) + tags.get("trendy", 0)) > 0.6 and rng.random() < 0.7)
    # wardrobe and current outfit chosen by persona, profession, culture and class
    wardrobe = C.wardrobe_for(rng, sex, tags, profession, culture, wt, age=age)
    d["wardrobe"] = wardrobe
    d["outfit"] = wardrobe["casual"]
    if culture in C.OWN_DRESS:
        d["dress_v"] = C.DRESS_V
    inv = Inventory(24)
    _starting_items(rng, inv, d, wt)
    d["inv"] = inv.to_json()
    d["backstory"] = backstory(rng, d, town, hist)
    return d


def _starting_items(rng, inv, d, wt):
    prof = d.get("profession")
    if prof in ("guard", "soldier"):
        inv.add(I.make("short_sword") if d["culture"] not in ("meridian",) else I.make("revolver"))
        if d["culture"] == "meridian":
            inv.add(I.make("cartridge", 12))
    if prof in ("hunter",):
        inv.add(I.make("bow"))
        inv.add(I.make("arrow", 16))
    if prof in ("farmer",):
        inv.add(I.make("iron_hoe"))
        inv.add(I.make("seed_wheat", 8))
    if prof in ("lumberjack", "carpenter"):
        inv.add(I.make("iron_axe"))
    if prof in ("miner",):
        inv.add(I.make("iron_pickaxe"))
    if prof == "doctor":
        inv.add(I.make("bandage", 4))
        inv.add(I.make("healing_salve", 2))
    if prof == "musician":
        inv.add(I.make(rng.choice(["lute", "fiddle", "flute", "drum"])))
    inv.add(I.make(rng.choice(["bread", "apple", "cheddar", "rye_bread", "berries"]), rng.randint(1, 3)))
    if rng.random() < 0.3:
        inv.add(I.make(rng.choice(["ale", "wine", "water_flask", "tea", "coffee"])))
    if d.get("tags", {}).get("aggressive", 0) > 0.6 and rng.random() < 0.4:
        inv.add(I.make(rng.choice(["dagger", "club", "brass_knuckles", "switchblade" if d["culture"] in ("meridian", "ashen") else "dagger"])))
    # a few have a treasured keepsake: a favourite stick, a special rock, a locket...
    if rng.random() < 0.18:
        fav = rng.choice([("stick", "favourite stick"), ("pebble", "lucky stone"), ("pendant", "mother's locket"),
                          ("feather", "pretty feather"), ("ring_silver", "grandmother's ring"), ("toy_doll", "old doll")])
        inv.add(I.make(fav[0], 1, fav=True, name=fav[1].capitalize()))
        d.setdefault("favorites", {})["keepsake"] = fav[1]
    if wt >= 3 and rng.random() < 0.5:
        inv.add(I.make(rng.choice(["pocket_watch", "ring_gold", "necklace", "perfume"])))
    if (d["culture"] == "meridian" and wt >= 2 and rng.random() < 0.6) or (d["culture"] == "neo" and wt >= 1 and rng.random() < 0.75):
        inv.add(I.make("smartphone"))


def make_child(rng, nid, mother, father, town, hist, born_t):
    """A newborn: genome from both parents, family culture and surname, slight mutation."""
    mg = Genome.from_json(mother["genome"])
    fg = Genome.from_json(father["genome"])
    g = mg.cross(fg, rng, mutation=0.03)
    culture = mother.get("culture") if rng.random() < 0.5 else father.get("culture")
    last = father["last"] if culture in ("aurelian", "iron", "hearth", "meridian", "stone") or rng.random() < 0.6 else mother["last"]
    wt = max(mother.get("wealth_tier", 1), father.get("wealth_tier", 1))
    d = make_npc(rng, nid, town, hist, sex=g.sex, age=0.0, last=last, profession=None, wealth_tier=wt, genome=g, culture=culture,
                 born_t=born_t)
    d["family"] = {"mother": mother["id"], "father": father["id"], "children": [], "siblings": list(set(mother.get("family", {}).get("children", [])))}
    d["home"] = mother.get("home")
    d["wallet"] = 0.0
    d["backstory"] = "%s was born to %s and %s in %s." % (d["first"], mother["name"], father["name"], town["name"] if town else "the wilds")
    d["inv"] = Inventory(24).to_json()
    # a newborn's first clothes, of their people and decent; they grow into a small child's at C.BABY_AGE
    baby = C.newborn_outfit(rng, g.sex, culture)
    d["outfit"] = dict(baby)
    d["wardrobe"] = {"work": dict(baby), "casual": dict(baby), "extra": []}
    return d
