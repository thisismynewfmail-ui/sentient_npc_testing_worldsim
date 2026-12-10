"""History, generation version 2: the same living chronicle as version 1 (civilizations rise, trade, invent,
fight, suffer plagues and leave ruins, heroes and villains), set in a deeper world:

* the lost age: two to four precursor civilizations ruled the land long before the chronicle begins; each had
  its era, its seat and its fate, and left the ancient sites (vaults, temples, ziggurats, mountain gates, stone
  circles, dragon shrines) - every site gets a name, a builder, a legend and a relic;
* hidden peoples: the Elder Remnant, heirs of one precursor, still live in remote mountain-ringed valleys; their
  towns have no roads and no other civilization knows of them;
* the Neon Prefectures join the founding peoples, and new biomes have peoples of their own;
* diplomacy and contact: every pair of civilizations has a stance (allied, friendly, neutral, wary, hostile, at
  war) and each civilization knows of the others it has met;
* trade routes link friendly realms and each realm's capital with its towns, carrying the goods of their lands;
* rumors: every town has heard tales of the ancient sites and hidden peoples within reach - with direction and
  distance - which is what sends explorers out;
* the chronicle is reported as it is written (the New World screen shows it live).
"""
import math
import random
import re

from ..core.rng import hash64, clamp
from . import names as N
from . import history as H1
from .history import History, START_YEAR, CIV_COLORS, TOWN_RADIUS, SIM_NPCS

# version-2 peoples join the module tables (version 1 never founds them, so this changes nothing for it)
H1.GOVERNMENTS.setdefault("neo", ["prefectural council", "shogunate of guilds", "parliament of lanterns"])
H1.GOVERNMENTS.setdefault("elder", ["conclave of keepers", "the sleeping throne"])
H1.RULER_TITLES.setdefault("neo", ("Governor", "Governor"))
H1.RULER_TITLES.setdefault("elder", ("Keeper", "Keeper"))
H1.CULTURE_BIOMES.setdefault("neo", ["cherry_grove", "bamboo_forest", "meadow", "forest", "beach", "plains", "river"])
H1.CULTURE_BIOMES.setdefault("elder", ["alpine_meadow", "highlands", "mountains", "giant_taiga"])
for _b, _c in {"autumn_forest": ["hearth", "frost"], "cherry_grove": ["neo"], "snowy_taiga": ["frost"], "giant_taiga": ["frost", "verdant"],
               "alpine_meadow": ["stone", "frost"], "badlands": ["sun", "ashen"], "highlands": ["stone", "hearth"],
               "tropical_beach": ["sun", "meridian"], "volcanic": ["ashen"], "bamboo_forest": ["neo", "verdant"]}.items():
    H1.BIOME_CULTURE.setdefault(_b, _c)
V2_CULTURE_BIOMES = dict(H1.CULTURE_BIOMES)
V2_CULTURE_BIOMES.update({
    "hearth": ["meadow", "plains", "forest", "birch_forest", "river", "autumn_forest"],
    "frost": ["taiga", "tundra", "snowy_taiga", "giant_taiga"],
    "stone": ["mountains", "snowy_peaks", "alpine_meadow", "highlands", "taiga"],
    "sun": ["desert", "savanna", "badlands", "tropical_beach", "beach"],
    "verdant": ["jungle", "swamp", "dark_forest", "savanna", "bamboo_forest"],
    "ashen": ["wasteland", "volcanic"],
})
TECH0 = {"meridian": 0.42, "neo": 0.4, "iron": 0.36, "aurelian": 0.3, "sun": 0.28, "stone": 0.28, "hearth": 0.22, "frost": 0.18,
         "verdant": 0.16, "ashen": 0.22, "elder": 0.45}
FERTILITY = {"plains": 1.1, "meadow": 1.1, "forest": 1.0, "birch_forest": 1.0, "dark_forest": 0.85, "taiga": 0.7, "tundra": 0.5,
             "snowy_peaks": 0.4, "mountains": 0.6, "desert": 0.55, "savanna": 0.85, "jungle": 0.9, "swamp": 0.75, "wasteland": 0.45,
             "beach": 0.95, "river": 1.1, "autumn_forest": 1.0, "cherry_grove": 1.05, "snowy_taiga": 0.55, "giant_taiga": 0.8,
             "alpine_meadow": 0.7, "badlands": 0.5, "highlands": 0.85, "tropical_beach": 0.95, "volcanic": 0.5, "bamboo_forest": 0.95}
GOODS = {"plains": ["grain", "horses"], "meadow": ["wool", "honey"], "forest": ["timber", "furs"], "birch_forest": ["timber", "paper"],
         "dark_forest": ["timber", "mushrooms"], "taiga": ["furs", "timber"], "tundra": ["furs", "ivory"], "snowy_peaks": ["ice", "stone"],
         "mountains": ["iron", "stone", "gems"], "desert": ["glass", "spices"], "savanna": ["cattle", "hides"], "jungle": ["coffee", "spices"],
         "swamp": ["peat", "herbs"], "wasteland": ["scrap", "salvage"], "beach": ["fish", "salt"], "river": ["fish", "grain"],
         "autumn_forest": ["maple syrup", "timber"], "cherry_grove": ["silk", "tea"], "snowy_taiga": ["furs", "amber"],
         "giant_taiga": ["redwood", "resin"], "alpine_meadow": ["cheese", "wool"], "badlands": ["copper", "clay"],
         "highlands": ["wool", "whisky"], "tropical_beach": ["pearls", "coconuts"], "volcanic": ["sulfur", "obsidian"],
         "bamboo_forest": ["bamboo", "tea"]}
CULTURE_GOODS = {"iron": ["machines", "steel"], "meridian": ["electronics", "medicine"], "neo": ["electronics", "noodles"],
                 "aurelian": ["wine", "jewelry"], "sun": ["carpets", "spices"], "stone": ["tools", "gems"], "frost": ["mead", "furs"],
                 "verdant": ["herbs", "dyes"], "hearth": ["bread", "ale"], "ashen": ["salvage", "weapons"], "elder": ["relics"]}
PRECURSOR_FORMS = ["The %s Dominion", "The Kingdom of %s", "The %s Ascendancy", "The Circle of %s", "The %s Concord", "The Throne of %s"]
PRECURSOR_FATES = [
    ("the Sundering", "when the Core they had woken split the sky, and their cities fell silent in a single night"),
    ("the Long Winter", "under a winter that lasted a hundred years and buried their roads in ice"),
    ("the Drowning", "when the seas rose over their low cities and only the high places remained"),
    ("the Sleep", "when a sickness of endless sleep took them one by one, and no one woke to bury them"),
    ("the Machine War", "when the bronze servants they had made turned on their makers"),
    ("the Sealing", "when they went beneath the mountains and sealed the doors behind them"),
]
POI_NAMES = {
    "ancient_vault": ["the Vault of %s", "the Deep Archive of %s", "the Sealed Hall of %s"],
    "overgrown_temple": ["the Jade Serpent Temple of %s", "the Drowned Temple of %s", "the Shrine of %s in the Green"],
    "ziggurat": ["the Ziggurat of %s", "the Sun Stair of %s", "the Stepped Tomb of %s"],
    "mountain_gate": ["the Gate of %s", "the Doors of %s", "the Mountain Hall of %s"],
    "stone_circle": ["the Circle of %s", "the Standing Stones of %s", "the Ring of %s"],
    "dragon_shrine": ["the Ember Wyrm Shrine of %s", "the Dragon Seat of %s", "the Burnt Altar of %s"],
}
POI_LEGEND = {
    "ancient_vault": "Beneath it, they say, a round hall of tiers and falling water keeps an orb of the Core on a pedestal, still burning",
    "overgrown_temple": "The jungle has swallowed its courts, but a great stone serpent still watches the door",
    "ziggurat": "Each step was a generation of kings; the topmost holds the last of them and his gold",
    "mountain_gate": "Its doors open into halls cut deep into the mountain, where the builders kept their forges and their dead",
    "stone_circle": "On the longest night the stones are said to hum, and the dead of the old age gather to listen",
    "dragon_shrine": "A dragon of stone coils about its altar; travellers leave offerings so the old fire stays asleep",
}
PRECURSOR_ARTS = ["star-charts cut in gold", "great water-gardens", "bronze servants that walked and spoke",
                  "halls lit by the blue fire of the Core", "roads of fitted jade", "songs that could split stone",
                  "towers that rang like bells in the wind", "libraries written on plates of copper"]
SURVIVING_FATES = ("the Sealing", "the Long Winter", "the Sleep")
MORE_COLORS = ["#b8860b", "#6a5acd", "#2e8b57", "#cd5c5c", "#4682b4", "#9acd32"]     # peoples past the twelfth (the largest worlds)
DIRS8 = ["east", "south-east", "south", "south-west", "west", "north-west", "north", "north-east"]

# ---- eras (world option "era", sentient/world/options.py).  The calendar is the same in every era (the chronicle runs
# from 1500 to the present, 2020, and the clock goes on from there): each world counts the years of its own reckoning,
# and the era decides what those centuries hold - which peoples rise, what they invent, and how far their technology has
# come (town "tech", which the city and building engines read: streets, lamps, stores, materials, towers).  Mixed is the
# world as it was before eras existed.
ERA_CULTURES = {          # the first four always rise (where the land allows); then some of the rest
    "ancient": ["sun", "aurelian", "verdant", "stone", "hearth", "frost"],
    "medieval": ["aurelian", "hearth", "frost", "stone", "sun", "verdant"],
    "renaissance": ["aurelian", "hearth", "sun", "iron", "frost", "stone", "verdant"],
    "industrial": ["iron", "hearth", "aurelian", "meridian", "frost", "stone", "sun", "verdant", "ashen"],
    "modern": ["meridian", "neo", "iron", "hearth", "aurelian", "sun", "frost", "stone", "verdant"],
    "future": ["meridian", "neo", "iron", "aurelian", "hearth", "sun", "frost", "stone"],
}
# the range town technology is mapped into (0 a bronze-age village .. 1 the far future)
ERA_TECH = {"ancient": (0.04, 0.27), "medieval": (0.14, 0.45), "renaissance": (0.32, 0.6), "industrial": (0.5, 0.8),
            "modern": (0.8, 0.97), "future": (0.93, 1.0)}
ERA_INVENTIONS = {
    "ancient": [("the potter's wheel", "wheel"), ("bronze casting", "bronze"), ("writing on clay", "writing"), ("the plough", "plough"),
                ("the sailing ship", "sail"), ("iron smelting", "iron"), ("the true arch", "arch"), ("coined money", "coins"),
                ("the aqueduct", "aqueduct"), ("the star calendar", "calendar"), ("glassmaking", "glass"), ("the water clock", "clock"),
                ("the crane", "crane"), ("concrete of lime and ash", "concrete"), ("the lighthouse", "lighthouse"),
                ("the screw pump", "pump"), ("the codex", "codex")],
    "medieval": [("the heavy plough", "plough"), ("the horse collar", "collar"), ("the windmill", "windmill"), ("the waterwheel", "waterwheel"),
                 ("crop rotation", "agriculture"), ("the stirrup", "stirrup"), ("the longbow", "longbow"), ("the mechanical clock", "clock"),
                 ("the compass", "compass"), ("eyeglasses", "optics"), ("the blast furnace", "steel"), ("double-entry bookkeeping", "banking"),
                 ("gunpowder", "gunpowder"), ("the printing press", "printing"), ("the spinning wheel", "spinning")],
    "renaissance": [("the printing press", "printing"), ("the astrolabe", "navigation"), ("the galleon", "galleon"), ("the telescope", "optics"),
                    ("the musket", "gunpowder"), ("the joint-stock company", "stocks"), ("paper money", "banknotes"),
                    ("the microscope", "microscope"), ("the pendulum clock", "clock"), ("the bank", "banking"), ("the barometer", "barometer"),
                    ("the chronometer", "chronometer"), ("vaccination", "medicine"), ("the steam pump", "steam"), ("the flying shuttle", "loom")],
    "industrial": [("the steam engine", "steam"), ("the blast furnace", "steel"), ("the railway", "railway"), ("the telegraph", "telegraph"),
                   ("the power loom", "loom"), ("vaccination", "medicine"), ("the photograph", "camera"), ("reinforced concrete", "concrete"),
                   ("the rifled barrel", "rifles"), ("electric light", "electric"), ("the dynamo", "dynamo"), ("the telephone", "telephone"),
                   ("clockwork automatons", "automaton"), ("the analytical engine", "computing"), ("the combustion engine", "engine"),
                   ("the airship", "airship")],
    "modern": [("electric light", "electric"), ("the telephone", "telephone"), ("the motor car", "car"), ("the aeroplane", "aeroplane"),
               ("radio", "radio"), ("antibiotics", "medicine"), ("the computer", "computing"), ("the jet engine", "jet"),
               ("the transistor", "transistor"), ("the satellite", "satellite"), ("the internet", "internet"), ("the mobile phone", "phone"),
               ("solar panels", "solar"), ("the bullet train", "maglev"), ("gene therapy", "genes"), ("thinking machines", "automaton")],
    "future": [("the internet", "internet"), ("thinking machines", "automaton"), ("fusion power", "fusion"), ("quantum computing", "quantum"),
               ("the maglev line", "maglev"), ("nano-fabrication", "nano"), ("the orbital elevator", "elevator"),
               ("longevity therapy", "longevity"), ("holographic light", "holo"), ("weather control", "weather"), ("arcologies", "arcology"),
               ("the neural link", "neural"), ("antimatter cells", "antimatter")],
}
# when a kind of settlement is left out of a world, the nearest kind allowed takes its place
KIND_FALLBACK = {"metropolis": ["city", "town"], "city": ["town", "metropolis", "village"], "town": ["village", "city", "farm"],
                 "industrial": ["town", "city", "mining"], "village": ["town", "hamlet", "farm", "fishing"], "hamlet": ["village", "camp", "farm"],
                 "farm": ["village", "hamlet", "town"], "fishing": ["village", "town", "hamlet"], "mining": ["village", "town", "hamlet"],
                 "fortress": ["town", "village", "city"], "monastery": ["hamlet", "village"], "camp": ["hamlet", "village"]}


def compass(dx, dz):
    a = math.atan2(dz, dx)
    return DIRS8[int(round(a / (math.pi / 4))) % 8]


def walk_words(d):
    days = d / 600.0
    if d < 180:
        return "a short walk"
    if days < 0.75:
        return "half a day's walk"
    if days < 1.4:
        return "a day's walk"
    if days < 2.5:
        return "two days' walk"
    return "many days' walk"


def _lower_first(s):
    return s[:1].lower() + s[1:]


_CAPS_JOIN = re.compile(r"(?<=[a-z])(?=[A-Z])")


def _tidy(name):
    """'Smog Hollow', not 'SmogHollow'; 'Gallows Heap', not 'Gallows heap' (every word of a place name is capitalised)."""
    if not name:
        return name
    return " ".join(w[:1].upper() + w[1:] for w in _CAPS_JOIN.sub(" ", name).split(" "))


class History2(History):
    def __init__(self, seed, worldmap, years=520, n_civs=None, opts=None):
        if n_civs is None:
            n_civs = 6 if worldmap.size < 4096 else (9 if worldmap.size <= 4096 else (11 if worldmap.size <= 8192 else
                                                                                      (13 if worldmap.size <= 16384 else 15)))
        super().__init__(seed, worldmap, years, n_civs)
        from .options import hist_opts
        self.opts = hist_opts(opts) if opts else {}       # world options the history depends on (none: as before options)
        self.era = self.opts.get("era", "mixed")
        self.inventions = ERA_INVENTIONS.get(self.era, N.INVENTIONS)
        self.precursors = []
        self.trade_routes = []
        self.version = 2
        self._progress = None
        self._last_told = 0
        self._hidden_civs = set()
        self._hidden_towns = set()
        self._used_names = set()

    # ------------------------------------------------------------------ names
    def _take(self, nm):
        if nm and nm not in self._used_names:
            self._used_names.add(nm)
            return True
        return False

    def _name(self, r, culture, founder=None, mother=None):
        """Every place of a version-2 world is named here, by the chronicle, never by hand: drawn from its people's
        lexicon (names.py), or taken from the place's own story - the founder's family, the town its settlers came
        from.  No two places share a name."""
        roll = r.random()
        if founder is not None and roll < 0.3:
            nm = _tidy(N.founder_place(r, culture, founder))
            if self._take(nm):
                return nm
        if mother is not None and mother.get("culture") == culture and roll < 0.55:
            nm = _tidy(N.sister_place(r, culture, mother.get("name")))
            if self._take(nm):
                return nm
        for _ in range(48):
            nm = _tidy(N.place_name(r, culture))
            if self._take(nm):
                return nm
        # the lexicon is spent: the story names the place, or two old names are joined as towns that grew together are
        nm = None
        for _ in range(96):
            if founder is not None:
                nm = _tidy(N.founder_place(r, culture, founder))
                if self._take(nm):
                    return nm
            if mother is not None and mother.get("culture") == culture:
                nm = _tidy(N.sister_place(r, culture, mother.get("name")))
                if self._take(nm):
                    return nm
            nm = "%s-%s" % (_tidy(N.place_name(r, culture)), _tidy(N.place_name(r, culture)))
            if self._take(nm):
                return nm
        return nm

    # ------------------------------------------------------------------ the chronicle, told as it is written
    def log(self, year, etype, text, civs=(), towns=(), persons=(), imp=1):
        eid = super().log(year, etype, text, civs, towns, persons, imp)
        if any(c in self._hidden_civs for c in civs) or any(t in self._hidden_towns for t in towns):
            self.events[eid]["secret"] = True
        elif getattr(self, "_held", None) is not None and imp >= 2:
            self._held.append((year, text))           # the first peoples rising: told after the chronicle's opening line
        elif self._progress is not None and imp >= 2 and year >= START_YEAR and year - self._last_told >= 6:
            self._last_told = year
            try:
                self._progress("Year %d: %s" % (year, text), clamp((year - START_YEAR) / float(self.years)))
            except Exception:
                pass
        return eid

    def run(self, progress=None):
        self._progress = progress
        r = self.rng
        wm = self.wm
        for i, s in enumerate(wm.sites):
            b = wm.biome_name_at(s["x"], s["z"])
            near_water = bool(s.get("coast") or s.get("lake") or s.get("river")) or self._near_water(s["x"], s["z"])
            self.towns.append({"id": "t%d" % i, "site": i, "x": s["x"], "z": s["z"], "h": s["h"], "biome": b,
                               "civ": None, "culture": None, "founded": None, "pop": 0.0, "wealth": 0.3, "tech": 0.15,
                               "destroyed": False, "type": None, "name": None, "families": [], "notables": [],
                               "coast": near_water, "events": [], "faith": 0.5, "unrest": 0.0, "fame": 0.0,
                               "river": bool(s.get("river")), "seaside": bool(s.get("coast"))})
        self._lost_age()
        if progress:
            for pc in self.precursors:
                progress("Before memory: %s, %d to %d, ended by %s" % (pc["name"], pc["start"], pc["end"], pc["fate"]), 0.0)
        self._found_hidden()
        self._held = [] if progress else None
        self._found_civs()
        held, self._held = self._held or [], None
        if progress:
            progress("The chronicle begins: %d peoples in the year %d" % (len([c for c in self.civs if not c.get("hidden")]), START_YEAR), 0.0)
            for (year, text) in held[:12]:
                progress("Year %d: %s" % (year, text), 0.0)
        for y in range(START_YEAR, START_YEAR + self.years):
            self._year(y)
            if progress and (y - START_YEAR) % 25 == 0 and y - self._last_told >= 25:
                self._last_told = y
                progress("Writing history (year %d)" % y, (y - START_YEAR) / float(self.years))
        if self.opts:
            self._finalize_opts()
        else:
            self._finalize()
        self._finalize2()
        if self.era != "mixed":
            self._era_tech()
        self._contacts()
        self._trade()
        self._progress = None

    # ------------------------------------------------------------------ the lost age
    def _lost_age(self):
        """Two to four precursor civilizations, one after another, in the centuries before the chronicle begins."""
        r = random.Random(hash64(self.seed, "lostage"))
        n = 2 if self.wm.size <= 2048 else (3 if self.wm.size <= 4096 else 4)
        W = self.wm.size
        seats = [(0.28, 0.3), (0.72, 0.68), (0.7, 0.28), (0.3, 0.72)]
        r.shuffle(seats)
        last_end = START_YEAR - r.randint(120, 260)
        first_start = r.randint(80, 220)
        gaps = [r.randint(25, 110) for _ in range(n - 1)]
        span = last_end - first_start - sum(gaps)
        w = [r.uniform(0.7, 1.3) for _ in range(n)]
        lens = [max(120, int(span * x / sum(w))) for x in w]
        # the last of them did not quite die: their fate must leave someone to hide (the Elder Remnant)
        fates = [f for f in PRECURSOR_FATES if f[0] not in SURVIVING_FATES]
        r.shuffle(fates)
        last_fate = r.choice([f for f in PRECURSOR_FATES if f[0] in SURVIVING_FATES])
        arts = list(PRECURSOR_ARTS)
        r.shuffle(arts)
        y = first_start
        for k in range(n):
            nm = self._name(r, "elder")
            start, end = y, y + lens[k]
            fate, how = last_fate if k == n - 1 else fates[k % len(fates)]
            pc = {"id": "x%d" % k, "name": r.choice(PRECURSOR_FORMS) % nm, "seat_name": nm, "start": start, "end": end, "fate": fate,
                  "how": how, "known_for": arts[k % len(arts)], "x": int(W * seats[k][0]), "z": int(W * seats[k][1]), "heirs": None,
                  "culture": "elder"}
            self.precursors.append(pc)
            self.log(start, "precursor", "%s rises in the lost age, its seat at %s; it is remembered for %s." % (pc["name"], nm, pc["known_for"]),
                     imp=2)
            self.log(end, "precursor_fall", "%s falls in %s, %s." % (pc["name"], fate, how), imp=3)
            y = end + (gaps[k] if k < n - 1 else 0)

    def _found_hidden(self):
        """The Elder Remnant: heirs of one precursor, hidden in the most remote valleys of the world."""
        if not self.opts.get("hidden", True):
            return                                       # (world option: no hidden people)
        r = random.Random(hash64(self.seed, "hidden"))
        n = 1 if self.wm.size <= 2048 else (2 if self.wm.size <= 4096 else (4 if self.wm.size <= 8192 else 6))
        sites = self.wm.sites
        cands = [t for t in self.towns if sites[t["site"]].get("remote", 0) > 0.2 and t["biome"] not in ("beach", "tropical_beach", "wasteland")]
        cands.sort(key=lambda t: -(sites[t["site"]].get("remote", 0) + r.random() * 0.15))
        chosen = []
        for t in cands:
            if len(chosen) >= n:
                break
            if any(math.hypot(t["x"] - o["x"], t["z"] - o["z"]) < 600 for o in chosen):
                continue
            chosen.append(t)
        if not chosen:
            return
        heirs = self.precursors[-1] if self.precursors else None
        civ = {"id": "c%d" % len(self.civs), "culture": "elder", "color": "#8fd8e8", "capital": chosen[0]["id"],
               "government": r.choice(H1.GOVERNMENTS["elder"]),
               "values": {k: clamp(v + r.uniform(-0.08, 0.08)) for k, v in N.CULTURES["elder"]["values"].items()},
               "tech": TECH0["elder"], "techs": [], "relations": {}, "wars": {}, "founded": (heirs["end"] if heirs else START_YEAR - 400),
               "fallen": False, "ruler": None, "treasury": 400.0, "dynasty": N.surname(r, "elder"), "towns": [], "hidden": True,
               "heirs_of": heirs["id"] if heirs else None}
        civ["name"] = "The Hidden Halls of %s" % self._name(r, "elder")
        self.civs.append(civ)
        self._hidden_civs.add(civ["id"])
        self._hidden_towns.update(t["id"] for t in chosen)
        if heirs:
            heirs["heirs"] = civ["id"]
        for k, t in enumerate(chosen):
            t["civ"] = civ["id"]
            t["culture"] = "elder"
            # the first valley's town is the seat; the others were settled from it and share its root
            t["name"] = self._name(r, "elder", mother=chosen[0] if k else None)
            t["founded"] = civ["founded"] + r.randint(0, 60)
            t["pop"] = 220.0 + r.random() * 260
            t["wealth"] = 0.55
            t["tech"] = civ["tech"]
            t["hidden"] = True
            t["type"] = "town" if k == 0 else "village"
            if k == 0:
                t["capital"] = True
            civ["towns"].append(t["id"])
        self._new_ruler(civ, START_YEAR)
        if heirs:
            self.log(heirs["end"] + 3, "hidden", "The last of %s withdraw into the high valleys and vanish from the world." % heirs["name"],
                     [civ["id"]], [t["id"] for t in chosen], imp=2)

    def _found_civs(self):
        r = self.rng
        towns = self.towns
        order = ["meridian", "neo", "hearth", "aurelian", "iron"]
        rest = ["sun", "verdant", "frost", "stone", "ashen"]
        r.shuffle(rest)
        order = order + rest
        if self.era != "mixed":
            era_c = list(ERA_CULTURES.get(self.era, order))
            head, tail = era_c[:4], era_c[4:]
            r.shuffle(tail)
            order = head + tail
        terrain = (getattr(self.wm, "opts", None) or {}).get("terrain")
        if terrain and terrain != "continents":
            # a world of one kind of land (ice, canyons, islands...): the peoples at home in it rise first
            fit = {c: sum(1 for t in towns if t["biome"] in V2_CULTURE_BIOMES.get(c, ())) / float(max(1, len(towns))) for c in order}
            keep = order[:2] if self.era == "mixed" else order[:3]
            rest_c = sorted(order[len(keep):], key=lambda c: -(fit[c] + r.random() * 0.12))
            order = keep + rest_c
            if self.era == "mixed":
                order = sorted(order, key=lambda c: -(fit[c] + (0.25 if c in keep else 0.0) + r.random() * 0.1))
        if self.n_civs > len(order) and self.wm.size > 8192:
            order = order + [c for c in order if c not in ("neo",)]   # (the largest worlds: kindred peoples rise apart)
        caps = []
        used = []
        min_d = self.wm.size * 0.2
        flexible = ("meridian", "hearth", "aurelian", "iron", "neo")
        if self.era != "mixed" or (terrain and terrain != "continents"):
            flexible = tuple(order)          # (a world of one age or one land: its peoples settle where they must)
        for cult in order:
            if len(caps) >= self.n_civs:
                break
            prefs = V2_CULTURE_BIOMES.get(cult, H1.CULTURE_BIOMES.get(cult, ["plains"]))
            chosen = None
            for relax in (1.0, 0.7, 0.45):
                cands = []
                for ti, t in enumerate(towns):
                    if ti in caps or t["civ"] is not None:
                        continue
                    if t["biome"] not in prefs and not (relax < 0.5 and cult in flexible and t["biome"] not in ("wasteland", "tundra", "snowy_peaks", "volcanic")):
                        continue
                    if any((t["x"] - towns[c]["x"]) ** 2 + (t["z"] - towns[c]["z"]) ** 2 < (min_d * relax) ** 2 for c in caps):
                        continue
                    score = r.random() + (0.5 if t["biome"] == prefs[0] else 0) + (0.4 if t["coast"] and cult in ("meridian", "sun", "aurelian", "neo") else 0)
                    cands.append((score, ti))
                if cands:
                    cands.sort(reverse=True)
                    chosen = cands[0][1]
                    break
            if chosen is not None:
                caps.append(chosen)
                used.append(cult)
        base = len(self.civs)
        for k, ti in enumerate(caps):
            cult = used[k]
            info = N.CULTURES[cult]
            vals = {kk: clamp(v + r.uniform(-0.12, 0.12)) for kk, v in info["values"].items()}
            civ = {"id": "c%d" % (base + k), "culture": cult, "capital": towns[ti]["id"],
                   "color": CIV_COLORS[k] if k < len(CIV_COLORS) else MORE_COLORS[(k - len(CIV_COLORS)) % len(MORE_COLORS)],
                   "government": r.choice(H1.GOVERNMENTS[cult]), "values": vals,
                   # (an era world: every people starts near the middle - growth and expansion as in a mixed world - and the
                   # whole range is mapped into the era's at the end, _era_tech)
                   "tech": (TECH0[cult] if self.era == "mixed" else 0.34 + (TECH0[cult] - 0.3) * 0.4) + r.uniform(-0.03, 0.03),
                   "techs": [], "relations": {}, "wars": {}, "founded": START_YEAR - r.randint(20, 300), "fallen": False,
                   "ruler": None, "treasury": 100.0, "dynasty": N.surname(r, cult), "towns": [towns[ti]["id"]]}
            towns[ti]["name"] = self._name(r, cult)
            civ["name"] = self._civ_name(civ, towns[ti])
            self.civs.append(civ)
            t = towns[ti]
            t["civ"] = civ["id"]
            t["culture"] = cult
            t["founded"] = civ["founded"]
            t["pop"] = 900.0 + r.random() * 600
            t["wealth"] = 0.5
            t["tech"] = civ["tech"]
            t["capital"] = True
            self._new_ruler(civ, START_YEAR)
            self.log(START_YEAR, "founding", "%s rises with its seat at %s." % (civ["name"], t["name"]), [civ["id"]], [t["id"]], imp=3)
        for a in self.civs:
            for b in self.civs:
                if a is not b:
                    if a.get("hidden") or b.get("hidden"):
                        a["relations"][b["id"]] = 0.0          # they have never met
                        continue
                    sim = 1.0 - sum(abs(a["values"][k] - b["values"][k]) for k in a["values"]) / len(a["values"])
                    a["relations"][b["id"]] = clamp((sim - 0.6) * 1.5 + r.uniform(-0.2, 0.2), -1, 1)

    def _civ_name(self, civ, capital):
        cult = civ["culture"]
        if cult == "neo":
            nm = capital.get("name") or N.place_name(self.rng, cult)
            return self.rng.choice(["The %s Prefecture", "The Lantern Coast of %s", "United Prefectures of %s"]) % nm
        return super()._civ_name(civ, capital)

    def _civ_by_id(self, cid):
        for c in self.civs:
            if c["id"] == cid:
                return c
        return None

    def _new_ruler(self, civ, year, cause=None):
        # the ruler list is indexed by id: civs are looked up by id, never by position
        return super()._new_ruler(civ, year, cause)

    # ------------------------------------------------------------------ a year of the chronicle
    def _year(self, y):
        r = self.rng
        towns = self.towns
        for civ in self.civs:
            if civ["fallen"]:
                continue
            ct = self._civ_towns(civ)
            if not ct:
                civ["fallen"] = True
                self.log(y, "fall", "%s is no more; its last towns lie empty." % civ["name"], [civ["id"]], imp=3)
                continue
            v = civ["values"]
            hidden = civ.get("hidden")
            total_pop = sum(t["pop"] for t in ct)
            if not hidden:
                gain = 0.00012 + 0.00062 * v["knowledge"] + 0.00068 * v["industry"] + 0.00002 * len(ct) ** 0.5
                gain *= 1.0 + 0.12 * sum(1 for o in self.civs if not o["fallen"] and not o.get("hidden")
                                         and civ["relations"].get(o["id"], 0) > 0.3)
                civ["tech"] = clamp(civ["tech"] + gain * (1.0 - civ["tech"]) ** 0.5, 0, 1.0)
                invs = self.inventions
                idx = int(civ["tech"] * len(invs) * 1.1)
                while len(civ["techs"]) < min(idx, len(invs)):
                    inv = invs[len(civ["techs"])]
                    civ["techs"].append(inv[1])
                    town = r.choice(ct)
                    inventor = self.person(civ["culture"], civ["id"], town["id"], y - r.randint(25, 55), "inventor")
                    eid = self.log(y, "invention", "%s of %s perfects %s." % (self.pname(inventor), town["name"], inv[0]),
                                   [civ["id"]], [town["id"]], [inventor["id"]], imp=2)
                    inventor["deeds"].append(eid)
                    inventor["died"] = y + r.randint(1, 30)
            for t in ct:
                fert = FERTILITY.get(t["biome"], 0.8)
                cap = 260 * fert * (1 + civ["tech"] * 3) * (3.5 if t.get("capital") else 1.0)
                growth = 0.012 * fert * (1 - t["pop"] / max(1.0, cap))
                t["pop"] = max(4.0, t["pop"] * (1 + growth) + r.uniform(-1, 1))
                t["wealth"] = clamp(t["wealth"] + r.uniform(-0.01, 0.012) + (v["wealth"] - 0.5) * 0.004 + (0.004 if t["coast"] else 0))
                t["tech"] = clamp(t["tech"] + (civ["tech"] - t["tech"]) * 0.08)
                t["faith"] = clamp(t["faith"] + (v["faith"] - t["faith"]) * 0.03)
            # expansion (never for a hidden people: they keep to their valleys)
            if not hidden and total_pop > 400 * len(ct) ** 0.8 and r.random() < 0.22:
                src = r.choice(ct)
                best = None
                for t in towns:
                    # a free site, or the ruins of a town razed at least a generation ago
                    free = t["civ"] is None and not t["destroyed"]
                    ruin = (t["destroyed"] and not t.get("hidden") and t.get("destroyed_year") is not None
                            and t["destroyed_year"] <= y - 40)
                    if free or ruin:
                        d = (t["x"] - src["x"]) ** 2 + (t["z"] - src["z"]) ** 2
                        if ruin:
                            d *= 1.6                 # people would rather build fresh than on the bones of the dead
                        if d < 560 ** 2 and (best is None or d < best[0]):
                            best = (d, t)
                if best and best[1]["destroyed"]:
                    nt = best[1]
                    old_name = nt["name"]
                    old_culture = nt["culture"]
                    founder = self.person(civ["culture"], civ["id"], nt["id"], y - r.randint(20, 40), "founder")
                    founder["died"] = y + r.randint(10, 40)
                    nt["destroyed"] = False
                    nt.pop("destroyed_year", None)
                    nt["rebuilt"] = y
                    nt["capital"] = False
                    nt["civ"] = civ["id"]
                    nt["culture"] = civ["culture"]
                    nt["founded"] = y
                    nt["pop"] = 40 + r.random() * 60
                    src["pop"] *= 0.93
                    nt["wealth"] = src["wealth"] * 0.7
                    nt["tech"] = src["tech"]
                    if old_culture == civ["culture"] and r.random() < 0.6:
                        pass                                  # people of the same tongue raise the old name again
                    else:
                        nt.setdefault("old_names", []).append(old_name)
                        nt["name"] = self._name(r, civ["culture"], founder=founder, mother=src)
                    nt["families"].append(founder["last"])
                    nt["notables"].append(founder["id"])
                    civ["towns"].append(nt["id"])
                    if nt["name"] == old_name:
                        text = "Settlers led by %s raise %s again from its ruins." % (self.pname(founder), old_name)
                    else:
                        text = "Settlers led by %s raise %s on the ruins of %s." % (self.pname(founder), nt["name"], old_name)
                    eid = self.log(y, "rebuilding", text, [civ["id"]], [nt["id"]], [founder["id"]], imp=2)
                    founder["deeds"].append(eid)
                    nt["events"].append(eid)
                    best = None
                if best:
                    nt = best[1]
                    nt["civ"] = civ["id"]
                    nt["culture"] = civ["culture"]
                    nt["founded"] = y
                    nt["pop"] = 40 + r.random() * 60
                    src["pop"] *= 0.93
                    nt["wealth"] = src["wealth"] * 0.8
                    nt["tech"] = src["tech"]
                    founder = self.person(civ["culture"], civ["id"], nt["id"], y - r.randint(20, 40), "founder")
                    founder["died"] = y + r.randint(10, 40)
                    nt["name"] = self._name(r, civ["culture"], founder=founder, mother=src)
                    nt["mother"] = src["id"]
                    nt["families"].append(founder["last"])
                    nt["notables"].append(founder["id"])
                    civ["towns"].append(nt["id"])
                    eid = self.log(y, "founding", "Settlers led by %s found %s." % (self.pname(founder), nt["name"]),
                                   [civ["id"]], [nt["id"]], [founder["id"]])
                    founder["deeds"].append(eid)
            ruler = self.persons[int(civ["ruler"][1:])]
            age = y - ruler["born"]
            if r.random() < 0.004 + max(0, age - 50) * 0.006:
                ruler["died"] = y
                cause = r.choice(["old age", "a fever", "a hunting accident", "poison", "a fall from a horse", "heartbreak"])
                if cause == "poison":
                    villain = self.person(civ["culture"], civ["id"], civ["capital"], y - r.randint(25, 50), "villain")
                    eid = self.log(y, "assassination", "%s %s is poisoned; whispers name %s." % (ruler.get("title", ""), self.pname(ruler),
                                   self.pname(villain)), [civ["id"]], [civ["capital"]], [ruler["id"], villain["id"]], imp=2)
                    villain["deeds"].append(eid)
                    if r.random() < 0.5:
                        villain["died"] = y + r.randint(0, 5)
                    self._new_ruler(civ, y, "the poisoning")
                else:
                    self.log(y, "death", "%s %s of %s dies of %s." % (ruler.get("title", ""), self.pname(ruler), civ["name"], cause),
                             [civ["id"]], [], [ruler["id"]])
                    self._new_ruler(civ, y)
        self._diplomacy(y)
        self._calamities(y)

    def _diplomacy(self, y):
        # the hidden take no part: nobody knows they are there
        hidden = [c for c in self.civs if c.get("hidden")]
        if not hidden:
            return super()._diplomacy(y)
        saved = self.civs
        self.civs = [c for c in saved if not c.get("hidden")]
        try:
            super()._diplomacy(y)
        finally:
            self.civs = saved

    def _calamities(self, y):
        # plagues, disasters, great works and crimes of the known world (the hidden valleys keep their own counsel)
        towns, civs = self.towns, self.civs
        self.towns = [t for t in towns if not t.get("hidden")]
        self.civs = [c for c in civs if not c.get("hidden")]
        try:
            super()._calamities(y)
        finally:
            self.towns, self.civs = towns, civs

    # ------------------------------------------------------------------ the world as it stands now
    def _finalize_opts(self):
        """History's last word for a world with options (history.History._finalize, extended): unclaimed sites become
        camps, ruins, monasteries or hamlets (more or fewer ruins as the world asks), towns take their kind by size and
        people - as the era allows (no metropolis in the ancient world, factory towns in the industrial age, towers in the
        modern and future ones) and only of the kinds the world has (the nearest kind allowed stands in for one left out)."""
        r = self.rng
        py = self.present_year
        o = self.opts
        era = self.era
        rf = float(o.get("ruins", 1.0))
        kinds = set(o.get("kinds") or KIND_FALLBACK.keys())
        BC = H1.BIOME_CULTURE

        def allowed(k):
            if k in kinds or k == "ruins":
                return k
            for alt in KIND_FALLBACK.get(k, ()):
                if alt in kinds:
                    return alt
            for alt in ("village", "town", "hamlet", "city", "farm", "fishing", "mining", "fortress", "monastery", "camp",
                        "industrial", "metropolis"):
                if alt in kinds:
                    return alt
            return k
        cult_ok = set(ERA_CULTURES.get(era, [])) or None
        # unclaimed sites: camps, ruins of the lost age, monasteries, hamlets (before the machine age fewer camps, more hamlets)
        c0 = 0.25 if era not in ("ancient", "medieval", "renaissance") else 0.12
        p_camp, p_ruin, p_mon = c0, c0 + 0.2 * rf, c0 + 0.15 + 0.2 * rf + (0.08 if c0 < 0.25 else 0.0)
        for t in self.towns:
            if t["civ"] is None:
                b = t["biome"]
                roll = r.random()
                choices = [c for c in BC.get(b, ["hearth"]) if cult_ok is None or c in cult_ok]
                if not choices:
                    choices = [c for c in ("hearth", "aurelian", "sun") if cult_ok is None or c in cult_ok] or ["hearth"]
                if b == "wasteland" or roll < p_camp:
                    t["culture"] = "ashen" if (cult_ok is None or "ashen" in cult_ok) else r.choice(choices)
                    t["type"] = "camp"
                    t["independent"] = True
                elif roll < p_ruin:
                    t["culture"] = r.choice(choices)
                    t["type"] = "ruins"
                    t["destroyed"] = True
                    t["destroyed_year"] = START_YEAR - r.randint(50, 900)
                    t["precursor"] = True
                elif roll < p_mon:
                    t["culture"] = r.choice(choices)
                    t["type"] = "monastery"
                    t["independent"] = True
                else:
                    t["culture"] = r.choice(choices)
                    t["type"] = "hamlet"
                    t["independent"] = True
                t["name"] = N.place_name(r, t["culture"])
                t["founded"] = START_YEAR + r.randint(0, self.years - 20)
                t["pop"] = 20 + r.random() * 40
                t["tech"] = 0.2 + r.random() * 0.2
                t["wealth"] = 0.15 + r.random() * 0.25
        # fewer ruins: some towns razed in the wars were raised again; many: more of the small places were abandoned
        for t in self.towns:
            if t.get("hidden"):
                continue
            if t["destroyed"] and not t.get("precursor") and rf < 1.0 and t.get("civ") and r.random() < (1.0 - rf) * 0.8:
                t["destroyed"] = False
                t.pop("destroyed_year", None)
                t["type"] = None
                t["pop"] = max(t.get("pop", 0.0), 30.0 + r.random() * 50)
            elif not t["destroyed"] and rf > 1.0 and not t.get("capital") and not t.get("independent") and t.get("civ") \
                    and t.get("pop", 0) < 160 and r.random() < (rf - 1.0) * 0.18:
                t["destroyed"] = True
                t["destroyed_year"] = py - r.randint(15, 200)
        # warlike ages can leave half the world in ruins: past the share the world asked for, the people came back to the
        # places razed in the wars (the ruins of the lost age stay as they are)
        most = int(len(self.towns) * (0.12 * rf + 0.04))
        ruined = [t for t in self.towns if t["destroyed"]]
        if len(ruined) > most:
            living_civs = [c for c in self.civs if not c["fallen"] and not c.get("hidden")]
            back = [t for t in ruined if not t.get("precursor") and not t.get("hidden") and t.get("civ")]
            r.shuffle(back)
            for t in back[:len(ruined) - most]:
                civ = self.civ(t["civ"])
                if (civ is None or civ["fallen"]) and living_civs:
                    civ = min(living_civs, key=lambda c: math.hypot(self.towns[int(c["capital"][1:])]["x"] - t["x"],
                                                                     self.towns[int(c["capital"][1:])]["z"] - t["z"]))
                    t["civ"], t["culture"] = civ["id"], civ["culture"]
                t["destroyed"] = False
                t.pop("destroyed_year", None)
                t["type"] = None
                t["rebuilt"] = py - r.randint(5, 60)
                t["pop"] = max(t.get("pop", 0.0), 40.0 + r.random() * 80)
                if civ is not None and t["id"] not in civ["towns"]:
                    civ["towns"].append(t["id"])
        for t in self.towns:
            if t["destroyed"]:
                t["type"] = "ruins"
        # (as history.History._finalize: the towns still without a kind - the hidden people's keep theirs - by size)
        civ_towns = [t for t in self.towns if not t["destroyed"] and not t["type"]]
        civ_towns.sort(key=lambda q: -q["pop"])
        n = len(civ_towns)
        for rank, t in enumerate(civ_towns):
            civ = self.civ(t["civ"])
            cult = t["culture"]
            q = rank / max(1, n - 1)
            bio = t["biome"]
            ctech = civ["tech"] if civ else 0.3
            if t.get("capital"):
                if era in ("modern", "future"):
                    k = "metropolis"
                elif era in ("ancient", "medieval", "renaissance"):
                    k = "city"
                else:
                    k = "metropolis" if (cult == "meridian" or ctech > 0.8) else "city"
            elif q < 0.07:
                k = "metropolis" if (era == "future" or (era == "modern" and r.random() < 0.5)) else "city"
            elif q < 0.32:
                if era == "industrial":
                    k = "industrial" if (cult == "iron" or r.random() < 0.35) else "town"
                elif era in ("ancient", "medieval", "renaissance"):
                    k = "town"
                else:
                    k = "industrial" if cult == "iron" and r.random() < 0.6 else "town"
            elif q < 0.88:
                if bio in ("mountains", "snowy_peaks") or (cult == "stone" and r.random() < 0.7):
                    k = "mining"
                elif t["coast"] and r.random() < 0.4:
                    k = "fishing"
                elif bio in ("plains", "meadow", "savanna", "river", "birch_forest") and r.random() < 0.45:
                    k = "farm"
                elif (cult in ("aurelian", "frost") and r.random() < 0.12) or (era in ("ancient", "medieval") and r.random() < 0.08):
                    k = "fortress"
                else:
                    k = "village"
            else:
                k = "hamlet"
            t["type"] = allowed(k)
        for t in self.towns:
            if not t["destroyed"] and (t.get("independent") or t.get("hidden")):
                t["type"] = allowed(t["type"] or "hamlet")
        for t in self.towns:
            civ = self.civ(t["civ"]) if t["civ"] else None
            if civ:
                t["tech"] = clamp(civ["tech"] * 0.85 + t["tech"] * 0.15 + (0.08 if t.get("capital") else 0))
            if t["culture"] == "meridian" and not t["destroyed"]:
                t["tech"] = max(t["tech"], 0.82)
            t["r"] = TOWN_RADIUS[t["type"]]
            lo, hi = SIM_NPCS[t["type"]]
            t["sim_npcs"] = 0 if t["destroyed"] else r.randint(lo, hi)
            if not t["families"]:
                t["families"] = [N.surname(r, t["culture"]) for _ in range(3 + r.randint(0, 5))]
            else:
                t["families"] += [N.surname(r, t["culture"]) for _ in range(2 + r.randint(0, 4))]
            t["age"] = py - (t["founded"] or START_YEAR)
            t["wealth"] = clamp(t["wealth"] * 0.7 + (0.25 if t.get("capital") else 0) + (0.1 if t["coast"] else 0) +
                                (-0.15 if t["type"] in ("camp", "hamlet") else 0) + r.uniform(-0.08, 0.08))
        for p in self.persons:
            if p["died"] is None and py - p["born"] > 95:
                p["died"] = p["born"] + r.randint(60, 95)

    def _era_tech(self):
        """Every people's technology mapped into the range of the world's era (the city and building engines read the
        towns' "tech"); every town remembers its era (the planners and builders read it too)."""
        lo, hi = ERA_TECH[self.era]

        def remap(v, bonus=0.0):
            f = clamp((float(v) - 0.12) / 0.88)
            return round(clamp(lo + (hi - lo) * f + bonus * (hi - lo)), 4)
        for c in self.civs:
            c["tech"] = remap(c["tech"], 0.25 if c.get("hidden") else 0.0)
        for t in self.towns:
            t["tech"] = remap(t["tech"], 0.25 if t.get("hidden") else 0.0)
            t["era"] = self.era
            if self.era in ("ancient", "medieval", "renaissance") and t.get("type") in ("metropolis", "industrial"):
                t["type"] = "city" if t["type"] == "metropolis" else "town"
                t["r"] = TOWN_RADIUS[t["type"]]
                lo_n, hi_n = SIM_NPCS[t["type"]]
                t["sim_npcs"] = min(t.get("sim_npcs", lo_n), hi_n) if not t["destroyed"] else 0

    def _finalize2(self):
        r = random.Random(hash64(self.seed, "finalize2"))
        for t in self.towns:
            if t.get("independent") or (t.get("precursor") and not self.precursors):
                t["name"] = _tidy(t["name"])
                if not self._take(t["name"]):
                    t["name"] = self._name(r, t["culture"])
        for t in self.towns:
            if t.get("hidden"):
                t["r"] = TOWN_RADIUS[t["type"]]
                t["tech"] = max(t["tech"], 0.45)
            civ = self.civ(t["civ"]) if t["civ"] else None
            if civ and civ["culture"] == "neo" and t.get("capital") and not t["destroyed"] and \
                    "metropolis" in (self.opts.get("kinds") or ("metropolis",)):
                t["type"] = "metropolis"                 # the prefecture's capital is a city of towers and lanterns
                t["r"] = TOWN_RADIUS["metropolis"]
                lo, hi = SIM_NPCS["metropolis"]
                t["sim_npcs"] = r.randint(lo, hi)
            if t["culture"] == "neo" and not t["destroyed"]:
                t["tech"] = max(t["tech"], 0.72)
            if t.get("precursor") and self.precursors:
                # the ruins of unclaimed sites are the lost age's: name them in its tongue and date them to its era
                pc = min(self.precursors, key=lambda q: math.hypot(q["x"] - t["x"], q["z"] - t["z"]))
                t["culture"] = "elder"
                t["precursor_of"] = pc["id"]
                t["name"] = self._name(r, "elder", mother={"name": pc["seat_name"], "culture": "elder"})
                t["founded"] = r.randint(pc["start"], pc["start"] + max(1, (pc["end"] - pc["start"]) // 2))
                t["destroyed_year"] = pc["end"] - r.randint(0, 30)
                t["age"] = self.present_year - t["founded"]
                t["families"] = [N.surname(r, "elder") for _ in range(3)]
        for c in self.civs:
            c["towns"] = [t["id"] for t in self.towns if t["civ"] == c["id"] and not t["destroyed"]]

    def stance(self, a, b):
        """How civilization a stands toward b: allied, friendly, neutral, wary, hostile or war (unknown if never met)."""
        ca, cb = self.civ(a), self.civ(b)
        if not ca or not cb or a == b:
            return "self" if a == b else "unknown"
        if cb["id"] not in ca.get("known", []):
            return "unknown"
        if cb["id"] in ca["wars"]:
            return "war"
        rel = ca["relations"].get(cb["id"], 0.0)
        if rel > 0.6:
            return "allied"
        if rel > 0.25:
            return "friendly"
        if rel > -0.25:
            return "neutral"
        if rel > -0.55:
            return "wary"
        return "hostile"

    def _contacts(self):
        reach = 2200.0 if self.wm.size <= 4096 else 3000.0
        for a in self.civs:
            known = []
            for b in self.civs:
                if a is b or a.get("hidden") or b.get("hidden"):
                    continue
                if self._civ_distance(a, b) < reach or b["id"] in a["wars"] or abs(a["relations"].get(b["id"], 0)) > 0.5:
                    known.append(b["id"])
            a["known"] = known
        for a in self.civs:
            a["stances"] = {b["id"]: self.stance(a["id"], b["id"]) for b in self.civs if b is not a}

    def _trade(self):
        """Trade routes: between friendly realms (their nearest towns) and from every capital to its larger towns."""
        routes = []
        living = [c for c in self.civs if not c["fallen"] and not c.get("hidden")]

        def goods_of(t):
            g = list(GOODS.get(t["biome"], ["goods"]))
            g += CULTURE_GOODS.get(t["culture"], [])[:1]
            return g
        for i, a in enumerate(living):
            for b in living[i + 1:]:
                st = self.stance(a["id"], b["id"])
                if st not in ("allied", "friendly"):
                    continue
                ta = [t for t in self.towns if t["civ"] == a["id"] and not t["destroyed"]]
                tb = [t for t in self.towns if t["civ"] == b["id"] and not t["destroyed"]]
                if not ta or not tb:
                    continue
                d, x, y = min(((math.hypot(p["x"] - q["x"], p["z"] - q["z"]), p, q) for p in ta[:40] for q in tb[:40]),
                              key=lambda e: e[0])
                if d > 1600:
                    continue
                routes.append({"a": x["id"], "b": y["id"], "civs": [a["id"], b["id"]], "kind": "foreign", "goods_ab": goods_of(x),
                               "goods_ba": goods_of(y), "dist": int(d)})
        for c in living:
            cap = self.towns[int(c["capital"][1:])]
            ct = sorted([t for t in self.towns if t["civ"] == c["id"] and not t["destroyed"] and t is not cap], key=lambda t: -t["pop"])
            for t in ct[:4]:
                routes.append({"a": cap["id"], "b": t["id"], "civs": [c["id"]], "kind": "home", "goods_ab": goods_of(cap),
                               "goods_ba": goods_of(t), "dist": int(math.hypot(cap["x"] - t["x"], cap["z"] - t["z"]))})
        self.trade_routes = routes
        for rt in routes:
            for k in ("a", "b"):
                t = self.towns[int(rt[k][1:])]
                t.setdefault("trade", []).append(rt["b"] if k == "a" else rt["a"])

    # ------------------------------------------------------------------ ancient sites and the tales told of them
    def settle_pois(self, pois):
        """Give every ancient site a builder, a name, a legend and a relic; then let each town hear of those near it."""
        r = random.Random(hash64(self.seed, "settle_pois"))
        pcs = self.precursors
        for p in pois:
            pc = min(pcs, key=lambda q: math.hypot(q["x"] - p["x"], q["z"] - p["z"])) if pcs else None
            nm = self._name(r, "elder", mother={"name": pc["seat_name"], "culture": "elder"} if pc else None)
            form = r.choice(POI_NAMES.get(p["kind"], ["the Ruin of %s"]))
            p["name"] = form % nm if "%s" in form else form
            p["civ"] = pc["id"] if pc else None
            p["builder"] = pc["name"] if pc else "a people no one remembers"
            p["built"] = r.randint(pc["start"], max(pc["start"], pc["end"] - 30)) if pc else START_YEAR - 900
            p["legend"] = "%s. Built by %s, a people remembered for %s, before %s." % (
                POI_LEGEND.get(p["kind"], "Nobody knows who built it"), p["builder"], pc["known_for"] if pc else "nothing at all",
                pc["fate"] if pc else "the world forgot")
            p["relic"] = r.choice(["ancient_relic", "glyph_tablet", "gem_sapphire", "gem_emerald", "ancient_relic"])
            p["fame"] = round(r.random() * 0.6 + (0.4 if p["kind"] in ("ancient_vault", "mountain_gate", "ziggurat") else 0.1), 2)
        hidden = [t for t in self.towns if t.get("hidden")]
        reach = 650.0 if self.wm.size <= 4096 else 900.0
        # a site is told of only if it is among the four with the lowest (distance - fame x 200) and within reach; every
        # site that could rank above one within reach lies within reach + 200 - so looking only there changes nothing
        big = self.wm.size > 8192
        bucket = int(reach + 200) + 1
        p_idx = {}
        if big:
            for p in pois:
                p_idx.setdefault((p["x"] // bucket, p["z"] // bucket), []).append(p)

        def pois_near(x, z):
            bx, bz = int(x) // bucket, int(z) // bucket
            out = []
            for ox in (-1, 0, 1):
                for oz in (-1, 0, 1):
                    out.extend(p_idx.get((bx + ox, bz + oz), ()))
            out.sort(key=lambda p: int(p["id"][1:]))           # (in the sites' own order, as the full list)
            return out
        for t in self.towns:
            if t["destroyed"] or t.get("hidden"):
                continue
            tales = []
            if big:
                # (the largest worlds: only the sites that could be among the nearest - exactly the same choice, see below)
                cand = [p for p in pois_near(t["x"], t["z"])]
            else:
                cand = pois
            near = sorted(((math.hypot(p["x"] - t["x"], p["z"] - t["z"]), p) for p in cand), key=lambda q: q[0] - q[1]["fame"] * 200)
            for d, p in near[:4]:
                if d > reach:
                    continue
                dx, dz = p["x"] - t["x"], p["z"] - t["z"]
                tales.append({"poi": p["id"], "kind": p["kind"], "dir": compass(dx, dz), "dist": int(d),
                              "text": "Old folk speak of %s, %s to the %s: %s" % (p["name"], walk_words(d), compass(dx, dz),
                                                                                 _lower_first(p["legend"].split(". Built")[0])) + "."})
            for h in hidden:
                d = math.hypot(h["x"] - t["x"], h["z"] - t["z"])
                if d < reach * 1.4:
                    tales.append({"hidden": h["id"], "kind": "hidden_people", "dir": compass(h["x"] - t["x"], h["z"] - t["z"]), "dist": int(d),
                                  "text": "Hunters swear there are people in the high valleys to the %s, %s off, who light their halls "
                                          "with blue fire and speak an older tongue." % (compass(h["x"] - t["x"], h["z"] - t["z"]), walk_words(d))})
            t["rumors"] = tales

    # ------------------------------------------------------------------ persistence
    def to_json(self):
        d = super().to_json()
        d["version"] = 2
        d["precursors"] = self.precursors
        d["trade_routes"] = self.trade_routes
        if self.opts:
            d["opts"] = dict(self.opts)
        return d

    @classmethod
    def from_json(cls, d, wm):
        h = cls(d["seed"], wm, d.get("years", 520), d.get("n_civs"), opts=d.get("opts"))
        h.civs = d["civs"]
        h.towns = d["towns"]
        h.events = d["events"]
        h.persons = d["persons"]
        h.present_year = d.get("present_year", h.present_year)
        h.precursors = d.get("precursors", [])
        h.trade_routes = d.get("trade_routes", [])
        h._hidden_civs = {c["id"] for c in h.civs if c.get("hidden")}
        h._hidden_towns = {t["id"] for t in h.towns if t.get("hidden")}
        h._used_names = {t["name"] for t in h.towns if t.get("name")}
        return h
