"""Macro history simulation: civilizations rise, expand, trade, invent, fight,
suffer plagues and leave behind ruins, heroes and villains.

The output (civs, towns, chronicle, notable persons, lineages) seeds NPC
generation so that every villager's backstory is rooted in actual events.
There are no scripted 'ages': technology is a continuous quantity that grows
from each culture's values, wealth and contact with others.
"""
import math
import random

from ..core.rng import hash64, clamp
from . import names as N
from .worldmap import BIOMES, SEA

START_YEAR = 1500

GOVERNMENTS = {
    "hearth": ["council of elders", "shire-moot", "pious lordship"],
    "iron": ["board of magnates", "guild directorate"],
    "sun": ["caravan principality", "sultanate of merchants"],
    "frost": ["clan jarldom", "high-thing of chieftains"],
    "verdant": ["circle of druids", "seed covenant"],
    "aurelian": ["crowned monarchy", "baronial crown"],
    "meridian": ["parliamentary republic", "corporate republic"],
    "ashen": ["warband", "scrap-lord tyranny"],
    "stone": ["guild of delvers", "mountain throne"],
}
RULER_TITLES = {
    "hearth": ("Elder", "Elder"), "iron": ("Chairman", "Chairwoman"), "sun": ("Prince", "Princess"),
    "frost": ("Jarl", "Jarl"), "verdant": ("Archdruid", "Archdruid"), "aurelian": ("King", "Queen"),
    "meridian": ("Chancellor", "Chancellor"), "ashen": ("Warlord", "Warlord"), "stone": ("Deepking", "Deepqueen"),
}
CIV_COLORS = ["#c94f3d", "#3d7cc9", "#d9a62a", "#5aa05a", "#9b59b6", "#e67e22", "#1abc9c", "#7f8c8d", "#c0392b",
              "#2c3e50", "#d35400", "#16a085"]

CULTURE_BIOMES = {
    "meridian": ["plains", "beach", "river", "meadow", "birch_forest", "forest"],
    "hearth": ["meadow", "plains", "forest", "birch_forest", "river"],
    "aurelian": ["meadow", "birch_forest", "plains", "beach"],
    "iron": ["forest", "plains", "taiga", "mountains", "birch_forest"],
    "sun": ["desert", "savanna", "beach"],
    "verdant": ["jungle", "swamp", "dark_forest", "savanna"],
    "frost": ["taiga", "tundra"],
    "stone": ["mountains", "snowy_peaks", "taiga"],
    "ashen": ["wasteland"],
}

BIOME_CULTURE = {
    "plains": ["hearth", "aurelian", "iron", "meridian"], "meadow": ["hearth", "aurelian"], "forest": ["hearth", "iron", "frost"],
    "birch_forest": ["hearth", "aurelian"], "dark_forest": ["verdant", "hearth"], "taiga": ["frost"], "tundra": ["frost"],
    "snowy_peaks": ["stone"], "mountains": ["stone"], "desert": ["sun"], "savanna": ["sun", "verdant"], "jungle": ["verdant"],
    "swamp": ["verdant"], "wasteland": ["ashen"], "beach": ["meridian", "sun", "hearth"], "river": ["hearth", "meridian"],
}

TOWN_RADIUS = {"hamlet": 32, "camp": 30, "village": 52, "monastery": 42, "fortress": 56, "mining": 52, "fishing": 52,
               "farm": 56, "town": 68, "industrial": 74, "city": 92, "metropolis": 118, "ruins": 46}
SIM_NPCS = {"hamlet": (5, 9), "camp": (6, 12), "village": (12, 20), "monastery": (6, 11), "fortress": (12, 18),
            "mining": (10, 18), "fishing": (10, 18), "farm": (10, 18), "town": (22, 34), "industrial": (24, 36),
            "city": (36, 56), "metropolis": (56, 84), "ruins": (0, 0)}


class History:
    def __init__(self, seed, worldmap, years=520, n_civs=None):
        self.seed = seed
        self.wm = worldmap
        self.years = years
        self.rng = random.Random(hash64(seed, "history"))
        self.civs = []
        self.towns = []
        self.events = []
        self.persons = []
        self.n_civs = n_civs or (9 if worldmap.size >= 4096 else 6)
        self.present_year = START_YEAR + years

    # ------------------------------------------------------------------
    def log(self, year, etype, text, civs=(), towns=(), persons=(), imp=1):
        ev = {"id": len(self.events), "y": year, "type": etype, "text": text, "civs": list(civs), "towns": list(towns),
              "persons": list(persons), "imp": imp}
        self.events.append(ev)
        return ev["id"]

    def person(self, culture, civ_id, town_id, born, role, sex=None, family=None):
        r = self.rng
        sex = sex or r.choice("FM")
        fam = family or N.surname(r, culture)
        p = {"id": "p%d" % len(self.persons), "first": N.given_name(r, culture, sex), "last": fam, "sex": sex,
             "culture": culture, "civ": civ_id, "town": town_id, "born": born, "died": None, "role": role, "deeds": []}
        self.persons.append(p)
        return p

    def pname(self, p):
        return "%s %s" % (p["first"], p["last"])

    # ------------------------------------------------------------------
    def run(self, progress=None):
        r = self.rng
        wm = self.wm
        sites = wm.sites
        # create town shells for every site
        for i, s in enumerate(sites):
            b = wm.biome_name_at(s["x"], s["z"])
            near_water = self._near_water(s["x"], s["z"])
            self.towns.append({"id": "t%d" % i, "site": i, "x": s["x"], "z": s["z"], "h": s["h"], "biome": b,
                               "civ": None, "culture": None, "founded": None, "pop": 0.0, "wealth": 0.3, "tech": 0.15,
                               "destroyed": False, "type": None, "name": None, "families": [], "notables": [],
                               "coast": near_water, "events": [], "faith": 0.5, "unrest": 0.0, "fame": 0.0})
        self._found_civs()
        for y in range(START_YEAR, START_YEAR + self.years):
            self._year(y)
            if progress and (y - START_YEAR) % 20 == 0:
                progress("Writing history (year %d)" % y, (y - START_YEAR) / self.years)
        self._finalize()

    def _near_water(self, x, z):
        for dx, dz in ((60, 0), (-60, 0), (0, 60), (0, -60), (40, 40), (-40, -40), (40, -40), (-40, 40)):
            h, b, info = self.wm.column(x + dx, z + dz)
            if h < SEA - 1 or (info and "water" in info):
                return True
        return False

    def _found_civs(self):
        r = self.rng
        towns = self.towns
        # choose one capital per culture in that culture's preferred biomes, well separated
        order = ["meridian", "hearth", "aurelian", "iron", "sun", "verdant", "frost", "stone", "ashen"]
        musts = order[:4]
        rest = order[4:]
        r.shuffle(rest)
        order = musts + rest
        caps = []
        used_cultures = []
        min_d = self.wm.size * 0.2
        flexible = ("meridian", "hearth", "aurelian", "iron")
        for cult in order:
            if len(caps) >= self.n_civs:
                break
            prefs = CULTURE_BIOMES[cult]
            chosen = None
            for relax in (1.0, 0.7, 0.45):
                cands = []
                for ti, t in enumerate(towns):
                    if ti in caps:
                        continue
                    if t["biome"] not in prefs and not (relax < 0.5 and cult in flexible and t["biome"] not in ("wasteland", "tundra", "snowy_peaks")):
                        continue
                    if any((t["x"] - towns[c]["x"]) ** 2 + (t["z"] - towns[c]["z"]) ** 2 < (min_d * relax) ** 2 for c in caps):
                        continue
                    score = r.random() + (0.5 if t["biome"] == prefs[0] else 0) + (0.4 if t["coast"] and cult in ("meridian", "sun", "aurelian") else 0)
                    cands.append((score, ti))
                if cands:
                    cands.sort(reverse=True)
                    chosen = cands[0][1]
                    break
            if chosen is not None:
                caps.append(chosen)
                used_cultures.append(cult)
        for k, ti in enumerate(caps):
            cult = used_cultures[k]
            info = N.CULTURES[cult]
            vals = {kk: clamp(v + r.uniform(-0.12, 0.12)) for kk, v in info["values"].items()}
            civ = {"id": "c%d" % k, "culture": cult, "color": CIV_COLORS[k % len(CIV_COLORS)], "capital": towns[ti]["id"],
                   "government": r.choice(GOVERNMENTS[cult]), "values": vals,
                   "tech": {"meridian": 0.42, "iron": 0.36, "aurelian": 0.3, "sun": 0.28, "stone": 0.28, "hearth": 0.22,
                            "frost": 0.18, "verdant": 0.16, "ashen": 0.22}[cult] + r.uniform(-0.03, 0.03),
                   "techs": [], "relations": {}, "wars": {}, "founded": START_YEAR - r.randint(20, 300), "fallen": False,
                   "ruler": None, "treasury": 100.0, "dynasty": N.surname(r, cult), "towns": [towns[ti]["id"]]}
            towns[ti]["name"] = N.place_name(r, cult)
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
                    sim = 1.0 - sum(abs(a["values"][k] - b["values"][k]) for k in a["values"]) / len(a["values"])
                    a["relations"][b["id"]] = clamp((sim - 0.6) * 1.5 + r.uniform(-0.2, 0.2), -1, 1)

    def _civ_name(self, civ, capital):
        cult = civ["culture"]
        base = N.CULTURES[cult]["label"]
        nm = capital.get("name") or N.place_name(self.rng, cult)
        forms = {
            "hearth": ["The Shires of %s", "%s Vale"], "iron": ["The %s Consortium", "%s Foundry League"],
            "sun": ["The Dominion of %s", "%s Caravanate"], "frost": ["The %s Clans", "Jarldom of %s"],
            "verdant": ["The %s Covenant", "Circle of %s"], "aurelian": ["The Crown of %s", "Kingdom of %s"],
            "meridian": ["The %s Republic", "United Boroughs of %s"], "ashen": ["The %s Remnant", "%s Warband"],
            "stone": ["The %s Guilds", "Deepholds of %s"],
        }[cult]
        return self.rng.choice(forms) % nm if "%s" in forms[0] else base

    def _new_ruler(self, civ, year, cause=None):
        r = self.rng
        cult = civ["culture"]
        fam = civ["dynasty"] if r.random() < 0.7 else N.surname(r, cult)
        p = self.person(cult, civ["id"], civ["capital"], year - r.randint(22, 50), "ruler", family=fam)
        title = RULER_TITLES[cult][0 if p["sex"] == "M" else 1]
        p["title"] = title
        old = civ.get("ruler")
        civ["ruler"] = p["id"]
        civ["ruler_since"] = year
        if fam != civ["dynasty"]:
            civ["dynasty"] = fam
            if old is not None:
                self.log(year, "dynasty", "The House of %s takes power in %s%s." % (fam, civ["name"], (" after " + cause) if cause else ""),
                         [civ["id"]], [], [p["id"]], imp=2)
        else:
            if old is not None:
                self.log(year, "succession", "%s %s succeeds to rule %s." % (title, self.pname(p), civ["name"]), [civ["id"]], [], [p["id"]])
        return p

    def _civ_towns(self, civ):
        return [t for t in self.towns if t["civ"] == civ["id"] and not t["destroyed"]]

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
            total_pop = sum(t["pop"] for t in ct)
            # technology grows continuously
            gain = 0.00012 + 0.00062 * v["knowledge"] + 0.00068 * v["industry"] + 0.00002 * len(ct) ** 0.5
            gain *= 1.0 + 0.12 * sum(1 for o in self.civs if not o["fallen"] and civ["relations"].get(o["id"], 0) > 0.3)
            civ["tech"] = clamp(civ["tech"] + gain * (1.0 - civ["tech"]) ** 0.5, 0, 1.0)
            idx = int(civ["tech"] * len(N.INVENTIONS) * 1.1)
            while len(civ["techs"]) < min(idx, len(N.INVENTIONS)):
                inv = N.INVENTIONS[len(civ["techs"])]
                civ["techs"].append(inv[1])
                town = r.choice(ct)
                inventor = self.person(civ["culture"], civ["id"], town["id"], y - r.randint(25, 55), "inventor")
                eid = self.log(y, "invention", "%s of %s perfects %s." % (self.pname(inventor), town["name"], inv[0]),
                               [civ["id"]], [town["id"]], [inventor["id"]], imp=2)
                inventor["deeds"].append(eid)
                inventor["died"] = y + r.randint(1, 30)
            for t in ct:
                fert = {"plains": 1.1, "meadow": 1.1, "forest": 1.0, "birch_forest": 1.0, "dark_forest": 0.85, "taiga": 0.7,
                        "tundra": 0.5, "snowy_peaks": 0.4, "mountains": 0.6, "desert": 0.55, "savanna": 0.85, "jungle": 0.9,
                        "swamp": 0.75, "wasteland": 0.45, "beach": 0.95, "river": 1.1}.get(t["biome"], 0.8)
                cap = 260 * fert * (1 + civ["tech"] * 3) * (3.5 if t.get("capital") else 1.0)
                growth = 0.012 * fert * (1 - t["pop"] / max(1.0, cap))
                t["pop"] = max(4.0, t["pop"] * (1 + growth) + r.uniform(-1, 1))
                t["wealth"] = clamp(t["wealth"] + r.uniform(-0.01, 0.012) + (v["wealth"] - 0.5) * 0.004 + (0.004 if t["coast"] else 0))
                t["tech"] = clamp(t["tech"] + (civ["tech"] - t["tech"]) * 0.08)
                t["faith"] = clamp(t["faith"] + (v["faith"] - t["faith"]) * 0.03)
            # expansion: found a town at a free site near an existing town
            if total_pop > 400 * len(ct) ** 0.8 and r.random() < 0.22:
                src = r.choice(ct)
                best = None
                for t in towns:
                    if t["civ"] is None and not t["destroyed"]:
                        d = (t["x"] - src["x"]) ** 2 + (t["z"] - src["z"]) ** 2
                        if d < 560 ** 2 and (best is None or d < best[0]):
                            best = (d, t)
                if best:
                    nt = best[1]
                    nt["civ"] = civ["id"]
                    nt["culture"] = civ["culture"]
                    nt["founded"] = y
                    nt["pop"] = 40 + r.random() * 60
                    src["pop"] *= 0.93
                    nt["wealth"] = src["wealth"] * 0.8
                    nt["tech"] = src["tech"]
                    nt["name"] = N.place_name(r, civ["culture"])
                    founder = self.person(civ["culture"], civ["id"], nt["id"], y - r.randint(20, 40), "founder")
                    founder["died"] = y + r.randint(10, 40)
                    nt["families"].append(founder["last"])
                    nt["notables"].append(founder["id"])
                    civ["towns"].append(nt["id"])
                    eid = self.log(y, "founding", "Settlers led by %s found %s." % (self.pname(founder), nt["name"]),
                                   [civ["id"]], [nt["id"]], [founder["id"]])
                    founder["deeds"].append(eid)
            # rulers die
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
        r = self.rng
        alive = [c for c in self.civs if not c["fallen"]]
        for a in alive:
            for b in alive:
                if a["id"] >= b["id"]:
                    continue
                rel = a["relations"][b["id"]]
                # proximity breeds friction
                da = self._civ_distance(a, b)
                friction = 0.02 if da < 700 else 0.005
                rel += r.uniform(-0.05, 0.045) - friction * (a["values"]["martial"] + b["values"]["martial"]) * 0.5
                rel += 0.01 * (a["values"]["wealth"] + b["values"]["wealth"] - 1.0)
                rel = clamp(rel, -1, 1)
                at_war = b["id"] in a["wars"]
                if not at_war and rel < -0.55 and da < 1100 and r.random() < 0.08:
                    name = "War of the %s" % r.choice(N.WAR_WORDS)
                    a["wars"][b["id"]] = {"name": name, "since": y}
                    b["wars"][a["id"]] = {"name": name, "since": y}
                    self.log(y, "war", "%s declares the %s upon %s." % (a["name"], name, b["name"]), [a["id"], b["id"]], imp=3)
                elif at_war:
                    self._battle(y, a, b)
                    war = a["wars"].get(b["id"])
                    if war and (y - war["since"] > r.randint(3, 25) and r.random() < 0.25):
                        del a["wars"][b["id"]]
                        b["wars"].pop(a["id"], None)
                        rel = clamp(rel + 0.5, -1, 1)
                        self.log(y, "peace", "The %s ends in an uneasy peace between %s and %s." % (war["name"], a["name"], b["name"]),
                                 [a["id"], b["id"]], imp=2)
                elif rel > 0.6 and r.random() < 0.02:
                    self.log(y, "alliance", "%s and %s sign a trade compact." % (a["name"], b["name"]), [a["id"], b["id"]])
                a["relations"][b["id"]] = rel
                b["relations"][a["id"]] = rel

    def _civ_distance(self, a, b):
        ca = self.towns[int(a["capital"][1:])]
        cb = self.towns[int(b["capital"][1:])]
        return math.hypot(ca["x"] - cb["x"], ca["z"] - cb["z"])

    def _battle(self, y, a, b):
        r = self.rng
        if r.random() > 0.5:
            return
        ta = self._civ_towns(a)
        tb = self._civ_towns(b)
        if not ta or not tb:
            return
        # nearest pair of opposing towns
        best = None
        for t1 in ta[:30]:
            for t2 in tb[:30]:
                d = (t1["x"] - t2["x"]) ** 2 + (t1["z"] - t2["z"]) ** 2
                if best is None or d < best[0]:
                    best = (d, t1, t2)
        _, t1, t2 = best
        sa = a["values"]["martial"] * (1 + a["tech"]) * t1["pop"] ** 0.5 * r.uniform(0.6, 1.4)
        sb = b["values"]["martial"] * (1 + b["tech"]) * t2["pop"] ** 0.5 * r.uniform(0.6, 1.4)
        win, lose, wt, lt = (a, b, t1, t2) if sa > sb else (b, a, t2, t1)
        hero = self.person(win["culture"], win["id"], wt["id"], y - r.randint(19, 40), "hero")
        hero["died"] = y + r.randint(0, 50)
        war = win["wars"].get(lose["id"], {"name": "war"})
        lt["pop"] *= r.uniform(0.6, 0.85)
        wt["pop"] *= r.uniform(0.9, 0.98)
        roll = r.random()
        if roll < 0.18 and not lt.get("capital"):
            lt["destroyed"] = True
            lt["destroyed_year"] = y
            eid = self.log(y, "razing", "During the %s, %s is razed by forces of %s led by %s." % (war["name"], lt["name"], win["name"],
                           self.pname(hero)), [win["id"], lose["id"]], [lt["id"]], [hero["id"]], imp=3)
        elif roll < 0.45 and not lt.get("capital"):
            lt["civ"] = win["id"]
            lt["conquered"] = y
            eid = self.log(y, "conquest", "%s captures %s from %s in the %s." % (self.pname(hero), lt["name"], lose["name"], war["name"]),
                           [win["id"], lose["id"]], [lt["id"]], [hero["id"]], imp=2)
        else:
            eid = self.log(y, "battle", "The Battle of %s: %s holds the field for %s." % (lt["name"], self.pname(hero), win["name"]),
                           [win["id"], lose["id"]], [lt["id"]], [hero["id"]], imp=2)
        hero["deeds"].append(eid)
        wt["notables"].append(hero["id"])
        wt["fame"] += 1
        lt["events"].append(eid)
        wt["events"].append(eid)

    def _calamities(self, y):
        r = self.rng
        alive_towns = [t for t in self.towns if t["civ"] and not t["destroyed"]]
        if not alive_towns:
            return
        if r.random() < 0.035:
            t = r.choice(alive_towns)
            dis = r.choice(N.PLAGUES)
            n = 0
            for o in alive_towns:
                if (o["x"] - t["x"]) ** 2 + (o["z"] - t["z"]) ** 2 < 700 ** 2:
                    o["pop"] *= r.uniform(0.55, 0.85)
                    o["events"].append(len(self.events))
                    n += 1
            healer = self.person(t["culture"], t["civ"], t["id"], y - r.randint(25, 50), "healer")
            healer["died"] = y + r.randint(0, 30)
            eid = self.log(y, "plague", "The %s spreads from %s through %d towns. The healer %s is remembered for her mercy." %
                           (dis, t["name"], n, self.pname(healer)) if healer["sex"] == "F" else
                           "The %s spreads from %s through %d towns. The healer %s is remembered for his mercy." %
                           (dis, t["name"], n, self.pname(healer)), [t["civ"]], [t["id"]], [healer["id"]], imp=2)
            healer["deeds"].append(eid)
        if r.random() < 0.03:
            t = r.choice(alive_towns)
            kind = r.choice(["famine", "flood", "great fire", "earthquake", "harsh winter"])
            t["pop"] *= r.uniform(0.7, 0.92)
            t["wealth"] = clamp(t["wealth"] - 0.08)
            eid = self.log(y, "disaster", "A %s strikes %s." % (kind, t["name"]), [t["civ"]], [t["id"]])
            t["events"].append(eid)
        if r.random() < 0.025:
            civ = r.choice([c for c in self.civs if not c["fallen"]] or self.civs)
            ct = self._civ_towns(civ)
            if ct:
                t = max(ct, key=lambda q: q["pop"])
                work = r.choice(["cathedral", "great library", "clock tower", "grand foundry", "palace", "bridge", "colossus",
                                 "observatory", "opera house", "bank tower"])
                builder = self.person(civ["culture"], civ["id"], t["id"], y - r.randint(30, 55), "architect")
                builder["died"] = y + r.randint(1, 25)
                eid = self.log(y, "great_work", "The %s of %s is completed under the architect %s." % (work, t["name"], self.pname(builder)),
                               [civ["id"]], [t["id"]], [builder["id"]], imp=2)
                t.setdefault("great_works", []).append(work)
                builder["deeds"].append(eid)
                t["events"].append(eid)
                t["fame"] += 1
        if r.random() < 0.012:
            civs = [c for c in self.civs if not c["fallen"] and "automaton" in c["techs"]]
            if civs:
                civ = r.choice(civs)
                ct = self._civ_towns(civ)
                if ct:
                    t = r.choice(ct)
                    eid = self.log(y, "uprising", "The Gearborn Uprising: clockwork laborers of %s turn on their masters; the foundries burn for a season."
                                   % t["name"], [civ["id"]], [t["id"]], imp=3)
                    t["pop"] *= 0.8
                    t["events"].append(eid)
        if r.random() < 0.02:
            civ = r.choice([c for c in self.civs if not c["fallen"]] or self.civs)
            ct = self._civ_towns(civ)
            if ct:
                t = r.choice(ct)
                v = self.person(civ["culture"], civ["id"], t["id"], y - r.randint(20, 45), "villain")
                crime = r.choice(["embezzles the town treasury", "burns the granary", "betrays the guard to bandits",
                                  "forges the deeds of half the valley", "sells children's labor to the foundries",
                                  "starts a cult of the Dead Machine"])
                eid = self.log(y, "crime", "%s of %s %s." % (self.pname(v), t["name"], crime), [civ["id"]], [t["id"]], [v["id"]])
                v["deeds"].append(eid)
                if r.random() < 0.6:
                    v["died"] = y + r.randint(0, 40)
                t["events"].append(eid)

    # ------------------------------------------------------------------
    def _finalize(self):
        r = self.rng
        py = self.present_year
        # unclaimed sites become independent settlements, camps, monasteries or ancient ruins
        for t in self.towns:
            if t["civ"] is None:
                b = t["biome"]
                roll = r.random()
                if b == "wasteland" or roll < 0.25:
                    t["culture"] = "ashen"
                    t["type"] = "camp"
                    t["independent"] = True
                elif roll < 0.45:
                    t["culture"] = r.choice(BIOME_CULTURE.get(b, ["hearth"]))
                    t["type"] = "ruins"
                    t["destroyed"] = True
                    t["destroyed_year"] = START_YEAR - r.randint(50, 900)
                    t["precursor"] = True
                elif roll < 0.6:
                    t["culture"] = r.choice(BIOME_CULTURE.get(b, ["hearth"]))
                    t["type"] = "monastery"
                    t["independent"] = True
                else:
                    t["culture"] = r.choice(BIOME_CULTURE.get(b, ["hearth"]))
                    t["type"] = "hamlet"
                    t["independent"] = True
                t["name"] = N.place_name(r, t["culture"])
                t["founded"] = START_YEAR + r.randint(0, self.years - 20)
                t["pop"] = 20 + r.random() * 40
                t["tech"] = 0.2 + r.random() * 0.2
                t["wealth"] = 0.15 + r.random() * 0.25
        # assign town types for civ towns by population rank
        for t in self.towns:
            if t["destroyed"]:
                t["type"] = "ruins"
        living = [t for t in self.towns if not t["destroyed"] and not t["type"]]
        living.sort(key=lambda q: -q["pop"])
        n = len(living)
        for rank, t in enumerate(living):
            civ = self.civ(t["civ"])
            cult = t["culture"]
            q = rank / max(1, n - 1)
            bio = t["biome"]
            if t.get("capital"):
                t["type"] = "metropolis" if (cult == "meridian" or (civ and civ["tech"] > 0.8)) else "city"
            elif q < 0.07:
                t["type"] = "city"
            elif q < 0.32:
                t["type"] = "industrial" if cult == "iron" and r.random() < 0.6 else "town"
            elif q < 0.88:
                if bio in ("mountains", "snowy_peaks") or (cult == "stone" and r.random() < 0.7):
                    t["type"] = "mining"
                elif t["coast"] and r.random() < 0.4:
                    t["type"] = "fishing"
                elif bio in ("plains", "meadow", "savanna", "river", "birch_forest") and r.random() < 0.45:
                    t["type"] = "farm"
                elif cult in ("aurelian", "frost") and r.random() < 0.12:
                    t["type"] = "fortress"
                else:
                    t["type"] = "village"
            else:
                t["type"] = "hamlet"
        # meridian civ towns become modern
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
            # wealth distribution helper: 0 destitute .. 1 rich
            t["wealth"] = clamp(t["wealth"] * 0.7 + (0.25 if t.get("capital") else 0) + (0.1 if t["coast"] else 0) +
                                (-0.15 if t["type"] in ("camp", "hamlet") else 0) + r.uniform(-0.08, 0.08))
        # notable persons still alive in the present become special NPC seeds
        for p in self.persons:
            if p["died"] is None and py - p["born"] > 95:
                p["died"] = p["born"] + r.randint(60, 95)

    def to_json(self):
        return {"seed": self.seed, "years": self.years, "civs": self.civs, "towns": self.towns, "events": self.events,
                "persons": self.persons, "present_year": self.present_year, "n_civs": self.n_civs}

    @classmethod
    def from_json(cls, d, wm):
        h = cls(d["seed"], wm, d.get("years", 520), d.get("n_civs"))
        h.civs = d["civs"]
        h.towns = d["towns"]
        h.events = d["events"]
        h.persons = d["persons"]
        h.present_year = d.get("present_year", h.present_year)
        return h

    def civ(self, cid):
        if cid is None:
            return None
        for c in self.civs:
            if c["id"] == cid:
                return c
        return None

    def living_persons(self):
        return [p for p in self.persons if p["died"] is None or p["died"] > self.present_year]

    def summary(self):
        return {
            "present_year": self.present_year,
            "civs": self.civs,
            "events": self.events,
            "persons": self.persons,
        }

    def town_lore(self, town):
        """A few lines of lore for a town used in NPC backstories and books."""
        out = []
        for eid in town.get("events", [])[-6:]:
            if 0 <= eid < len(self.events):
                out.append(self.events[eid])
        return out
