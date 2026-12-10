"""CITYBUILDING engine: districts, streets, plots and building specs for every town.

The plan of a town is a pure function of (world seed, town record) so worker
processes can regenerate it while generating chunks.  Dynamic changes made
during play (new buildings, construction progress, demolition) are kept in the
town's runtime state and merged on top of this base plan.

Layout outline
  * an axis-aligned street grid with jittered block sizes (organic cultures get
    irregular blocks and narrow lanes; modern/meridian towns get regular grids
    with asphalt, sidewalks and lane markings)
  * blocks are classified into districts: plaza, civic, commercial, residential
    tiers (slum / poor / middle / rich / noble), industrial, farm, park
  * perimeter plots face the streets (rotation = direction of the front door)
  * stores are created from the town's demand (size, type, culture, tech,
    wealth) and placed where their clientele lives: pawnshops in poor streets,
    jewellers and boutiques in rich ones
  * megastructures take whole blocks (cathedral, palace, factories, market
    halls, apartment blocks, office towers, the bank headquarters)
"""
import math
import random

from ..core.rng import hash64, clamp
from ..world import blocks as B
from ..world import names as N

b = B.bid
N_, E_, S_, W_ = 0, 1, 2, 3
GEN = 2          # generation version of the plans and specs made here (version 1: sentient/legacy/city_engine_v1)

# --------------------------------------------------------------------------
# Store catalogue: building kind, stations (first = owner profession), tech window, district preference
STORES = {
    "general_store": dict(kind="shop", stations=["general_counter"], label="General Store", pref="commercial"),
    "bakery": dict(kind="shop", stations=["bakery_oven"], label="Bakery", pref="commercial"),
    "butchery": dict(kind="shop", stations=["butcher_block"], label="Butchery", pref="commercial"),
    "greengrocer": dict(kind="shop", stations=["grocer_stall"], label="Greengrocer", pref="commercial"),
    "fish_market": dict(kind="shop", stations=["fishmonger_table"], label="Fish Market", pref="commercial", coast=True),
    "creamery": dict(kind="shop", stations=["cheese_press"], label="Creamery", pref="commercial"),
    "eatery": dict(kind="shop", stations=["cooking_range"], label="Eatery", pref="commercial"),
    "brewery": dict(kind="workshop", stations=["brewing_vat"], label="Brewery", pref="craft"),
    "smithy": dict(kind="workshop", stations=["smithing_anvil"], label="Smithy", pref="craft"),
    "carpentry": dict(kind="workshop", stations=["carpentry_bench"], label="Carpentry", pref="craft"),
    "weavery": dict(kind="workshop", stations=["loom"], label="Weavery", pref="craft"),
    "clothier": dict(kind="shop", stations=["sewing_table"], label="Clothier", pref="commercial"),
    "boutique": dict(kind="shop", stations=["clothing_rack"], label="Boutique", pref="rich"),
    "tannery": dict(kind="workshop", stations=["tanning_rack"], label="Tannery", pref="craft"),
    "pottery": dict(kind="workshop", stations=["pottery_wheel", "kiln"], label="Pottery", pref="craft"),
    "glassworks": dict(kind="workshop", stations=["glass_furnace"], label="Glassworks", pref="craft", tech=0.35),
    "apothecary": dict(kind="shop", stations=["alchemy_table"], label="Apothecary", pref="commercial"),
    "jeweler": dict(kind="shop", stations=["jeweler_bench"], label="Jeweler", pref="rich"),
    "print_shop": dict(kind="workshop", stations=["printing_press"], label="Print Shop", pref="commercial", tech=0.5),
    "scriptorium": dict(kind="shop", stations=["scribe_desk"], label="Scriptorium", pref="civic", max_tech=0.75),
    "chandlery": dict(kind="workshop", stations=["soap_cauldron"], label="Chandlery", pref="craft"),
    "apiary": dict(kind="workshop", stations=["apiary_frame"], label="Apiary", pref="outskirts"),
    "dyeworks": dict(kind="workshop", stations=["dye_vat"], label="Dyeworks", pref="craft"),
    "masonry": dict(kind="workshop", stations=["stonecutter"], label="Masonry", pref="craft"),
    "gunsmith": dict(kind="shop", stations=["gunsmith_bench"], label="Gunsmith", pref="poor", tech=0.55),
    "machine_shop": dict(kind="workshop", stations=["tinker_bench"], label="Machine Shop", pref="industrial", tech=0.6),
    "tavern": dict(kind="tavern", stations=["tavern_bar", "music_stand"], label="Tavern", pref="commercial"),
    "pawnshop": dict(kind="shop", stations=["pawn_counter"], label="Pawnshop", pref="poor"),
    "bank": dict(kind="bank", stations=["teller_counter"], label="Bank", pref="civic", tech=0.4),
    "exchange": dict(kind="exchange", stations=["exchange_terminal"], label="Exchange", pref="civic", tech=0.6),
    "clinic": dict(kind="clinic", stations=["medical_station"], label="Clinic", pref="civic"),
    "temple": dict(kind="temple", stations=["holy_altar"], label="Temple", pref="civic"),
    "library": dict(kind="library", stations=["library_desk", "scribe_desk"], label="Library", pref="civic"),
    "barbershop": dict(kind="shop", stations=["barber_chair"], label="Barbershop", pref="commercial"),
    "armory": dict(kind="workshop", stations=["armor_stand"], label="Armory", pref="craft"),
    "bowyer": dict(kind="workshop", stations=["fletcher_table"], label="Bowyer", pref="craft", max_tech=0.8),
    "seed_store": dict(kind="shop", stations=["farm_station"], label="Seed Store", pref="outskirts"),
    "lumber_yard": dict(kind="workshop", stations=["chopping_block"], label="Lumber Yard", pref="outskirts"),
    "guardhouse": dict(kind="guardhouse", stations=["guard_post"], label="Guardhouse", pref="civic"),
    "town_hall": dict(kind="townhall", stations=["realtor_desk"], label="Town Hall", pref="civic"),
    "music_hall": dict(kind="music_hall", stations=["music_stand"], label="Music Hall", pref="commercial"),
    "school": dict(kind="school", stations=["school_desk"], label="School", pref="residential"),
    "florist": dict(kind="shop", stations=["florist_bench"], label="Florist", pref="rich"),
    "builders_guild": dict(kind="guildhall", stations=["builder_table"], label="Builders' Guild", pref="craft"),
    "hunting_lodge": dict(kind="workshop", stations=["hunter_rack"], label="Hunting Lodge", pref="outskirts"),
    "wool_farm": dict(kind="barn", stations=["shepherd_post"], label="Wool Farm", pref="outskirts"),
    "manor_office": dict(kind="manor", stations=["noble_desk"], label="Manor", pref="noble"),
    "stables": dict(kind="stables", stations=["trainer_post"], label="Stables", pref="outskirts", mega=True),
    # generation 2
    "coffee_shop": dict(kind="cafe", stations=["espresso_machine"], label="Coffee Shop", pref="commercial", tech=0.3),
    "noodle_bar": dict(kind="noodle", stations=["noodle_counter"], label="Noodle Bar", pref="commercial"),
    "convenience_store": dict(kind="konbini", stations=["konbini_counter"], label="Convenience Store", pref="residential", tech=0.7),
    "arcade": dict(kind="arcade", stations=["arcade_cabinet"], label="Arcade", pref="commercial", tech=0.75),
    "museum": dict(kind="museum", stations=["curator_desk"], label="Museum", pref="civic", tech=0.35),
    "explorers_lodge": dict(kind="lodge", stations=["cartographer_table"], label="Explorers' Lodge", pref="outskirts"),
}

SIZE = {
    "shop": ((7, 10), (8, 11)), "workshop": ((8, 12), (8, 11)), "tavern": ((10, 14), (10, 13)),
    "temple": ((9, 13), (13, 17)), "townhall": ((11, 15), (10, 13)), "library": ((9, 13), (9, 12)),
    "school": ((9, 12), (9, 11)), "clinic": ((9, 12), (9, 11)), "bank": ((9, 12), (9, 11)), "exchange": ((11, 14), (10, 12)),
    "guardhouse": ((9, 11), (9, 11)), "guildhall": ((11, 14), (10, 12)), "manor": ((13, 17), (11, 14)),
    "music_hall": ((11, 15), (13, 17)), "barn": ((9, 13), (11, 14)), "warehouse": ((9, 13), (9, 12)),
    "cafe": ((8, 12), (8, 11)), "noodle": ((7, 10), (8, 10)), "arcade": ((9, 13), (9, 12)), "konbini": ((8, 11), (8, 10)),
    "museum": ((11, 15), (11, 14)), "lodge": ((10, 13), (9, 12)),
}
HOUSE_SIZE = [((5, 6), (5, 6)), ((6, 8), (6, 8)), ((7, 10), (7, 9)), ((9, 12), (8, 11)), ((11, 15), (10, 13))]

FIELD_CROPS = {
    "hearth": ["wheat", "potato", "carrot", "cabbage", "barley"], "iron": ["potato", "barley", "hops", "wheat"],
    "sun": ["cotton", "coffee", "grape", "tomato"], "frost": ["barley", "potato", "flax"],
    "verdant": ["tomato", "coffee", "tobacco", "grape"], "aurelian": ["grape", "wheat", "flax", "hops"],
    "meridian": ["wheat", "tomato", "cabbage"], "ashen": ["potato"], "stone": ["potato", "barley", "flax"],
    "neo": ["cabbage", "tomato", "barley", "cotton"], "elder": ["wheat", "flax", "grape", "cabbage"],
}

TYPE_PARAMS = {
    # block size range, avenue width, street width, lane chance
    "village": ((20, 26), 3, 2, 0.5), "farm": ((22, 28), 3, 2, 0.5), "fishing": ((20, 26), 3, 2, 0.5),
    "mining": ((20, 26), 3, 2, 0.4), "fortress": ((20, 26), 4, 3, 0.3), "monastery": ((20, 24), 3, 2, 0.0),
    "town": ((20, 26), 4, 3, 0.35), "industrial": ((22, 28), 5, 3, 0.2), "city": ((22, 30), 5, 4, 0.2),
    "metropolis": ((26, 34), 7, 5, 0.0), "ruins": ((20, 26), 3, 2, 0.4), "hamlet": ((14, 18), 2, 2, 0.0),
    "camp": ((14, 18), 2, 2, 0.0),
}
GRID_CULTURES = {"meridian", "iron", "aurelian"}
# the era a world is set in (world option, sentient/world/options.py; towns of such a world carry "era"): stores that
# belong to another age are not opened, and towns of a few ages get structures of their own.  Towns without an era (every
# world made before eras, and "mixed" worlds) are planned exactly as before: technology alone decides.
ERA_NO_STORES = {
    "ancient": {"coffee_shop", "print_shop", "bank", "exchange", "gunsmith", "machine_shop", "convenience_store", "arcade", "museum",
                "glassworks", "music_hall", "boutique", "barbershop"},
    "medieval": {"coffee_shop", "exchange", "gunsmith", "machine_shop", "convenience_store", "arcade", "museum", "print_shop"},
    "renaissance": {"machine_shop", "convenience_store", "arcade"},
    "industrial": {"convenience_store", "arcade", "scriptorium"},
    "modern": {"scriptorium", "bowyer", "chandlery", "stables"},
    "future": {"scriptorium", "bowyer", "chandlery", "tannery", "pawnshop", "stables"},
}
# ... and the stores every town of the age has, whatever its people (as the Prefectures have their konbini today)
ERA_STORES = {
    "ancient": ["temple", "masonry", "pottery"],
    "medieval": ["scriptorium", "armory", "bowyer"],
    "renaissance": ["print_shop", "bank", "jeweler", "glassworks"],
    "industrial": ["machine_shop", "print_shop", "bank", "glassworks"],
    "modern": ["coffee_shop", "convenience_store", "arcade", "museum"],
    "future": ["convenience_store", "arcade", "coffee_shop", "museum", "exchange"],
}
STILT_KINDS = ("house", "shack", "farmhouse")


def _street_material(tech, culture, level, ruined=False):
    if ruined:
        return b("gravel") if level < 2 else b("mossy_cobblestone")
    if culture == "ashen":
        return b("gravel") if level < 2 else b("cracked_earth")
    if tech > 0.8:
        return b("asphalt")
    if tech > 0.55 or (level >= 2 and tech > 0.4):
        return b("cobble_road") if culture != "sun" else b("sandstone_bricks")
    if tech > 0.32 or level >= 2:
        return b("gravel") if culture not in ("sun",) else b("sandstone")
    return b("path")


class TownPlanner:
    def __init__(self, town, seed):
        self.t = town
        self.seed = seed
        self.rng = random.Random(hash64(seed, "townplan", town["id"]))
        self.cx = int(round(town["x"]))
        self.cz = int(round(town["z"]))
        self.y = int(town["h"])
        self.type = town.get("type") or "village"
        self.R = max(14, int(town.get("r", 40) * 0.86))
        self.culture = town.get("culture") or "hearth"
        self.tech = float(town.get("tech", 0.4))
        self.wealth = float(town.get("wealth", 0.4))
        self.era = town.get("era") if town.get("era") not in (None, "mixed") else None
        self.ruined = bool(town.get("destroyed"))
        self.streets = {}      # (x, z) -> block id of the street surface
        self.street_level = {}  # (x, z) -> 0 lane .. 3 avenue
        self.occ = {}          # (x, z) -> 'street' | 'plot' | 'reserved'
        self.plots = []
        self.features = []
        self.blocks = []
        self.districts = []
        self._xl = self._zl = None
        self.name_rng = random.Random(hash64(seed, "townnames", town["id"]))

    # ------------------------------------------------------------------
    def plan(self):
        if self.type == "camp":
            self._plan_camp()
        elif self.type == "hamlet":
            self._plan_lane()
        else:
            self._plan_grid()
        self._lamps()
        self._water()
        self._streetscape()
        return self.result()

    def result(self):
        return {
            "id": self.t["id"], "name": self.t.get("name"), "cx": self.cx, "cz": self.cz, "y": self.y, "R": self.R,
            "type": self.type, "culture": self.culture, "tech": self.tech, "wealth": self.wealth, "ruined": self.ruined,
            "streets": self.streets, "plots": self.plots, "features": self.features, "districts": self.districts,
        }

    # ------------------------------------------------------------------ helpers
    def _base_tier(self):
        return clamp(self.wealth * 4.2 - 0.3, 0, 4)

    def _paint_street(self, x0, z0, x1, z1, level):
        mat = _street_material(self.tech, self.culture, level, self.ruined)
        for x in range(min(x0, x1), max(x0, x1) + 1):
            for z in range(min(z0, z1), max(z0, z1) + 1):
                if (x - self.cx) ** 2 + (z - self.cz) ** 2 > (self.R + 8) ** 2:
                    continue
                old = self.street_level.get((x, z), -1)
                if level >= old:
                    self.streets[(x, z)] = mat
                    self.street_level[(x, z)] = level
                self.occ[(x, z)] = "street"

    def _line_cells(self, pos, width):
        lo = pos - (width - 1) // 2
        return lo, lo + width - 1

    def _axis_lines(self, center, R, bmin, bmax, avenue, street, lane_p, grid):
        """Line positions along one axis: list of (lo, hi, level) cell ranges, sorted."""
        rng = self.rng
        lines = [self._line_cells(center, avenue) + (3,)]
        for sign in (1, -1):
            edge = lines[0][1] if sign > 0 else lines[0][0]
            k = 1
            while True:
                blk = rng.randint(bmin, bmax) if not grid else (bmin + bmax) // 2
                is_avenue = (k % 3 == 0) and self.type in ("city", "metropolis")
                if not grid and rng.random() < lane_p:
                    width, level = 2, 0
                elif is_avenue:
                    width, level = avenue, 2
                else:
                    width, level = street, 1
                if sign > 0:
                    lo = edge + blk + 1
                    hi = lo + width - 1
                    if lo - center > R + 4:
                        break
                    lines.append((lo, hi, level))
                    edge = hi
                else:
                    hi = edge - blk - 1
                    lo = hi - width + 1
                    if center - hi > R + 4:
                        break
                    lines.insert(0, (lo, hi, level))
                    edge = lo
                k += 1
        return lines

    def _plan_grid(self):
        rng = self.rng
        (bmin, bmax), avenue, street, lane_p = TYPE_PARAMS.get(self.type, TYPE_PARAMS["town"])
        grid = self.culture in GRID_CULTURES or self.type == "metropolis"
        if self.type in ("village", "farm", "fishing", "mining") and self.culture not in GRID_CULTURES:
            grid = False
        R = self.R
        xl = self._axis_lines(self.cx, R, bmin, bmax, avenue, street, lane_p, grid)
        zl = self._axis_lines(self.cz, R, bmin, bmax, avenue, street, lane_p, grid)
        self._xl, self._zl = xl, zl
        blocks = []
        for i in range(len(xl) - 1):
            for j in range(len(zl) - 1):
                x0, x1 = xl[i][1] + 1, xl[i + 1][0] - 1
                z0, z1 = zl[j][1] + 1, zl[j + 1][0] - 1
                if x1 - x0 < 8 or z1 - z0 < 8:
                    continue
                mx, mz = (x0 + x1) / 2.0, (z0 + z1) / 2.0
                dist = math.hypot(mx - self.cx, mz - self.cz)
                # keep blocks whose centre lies inside the town and whose far corner is not too far out
                far = max(math.hypot(px - self.cx, pz - self.cz) for px in (x0, x1) for pz in (z0, z1))
                if dist > R * 0.98 or far > R * 1.45:
                    continue
                blocks.append({"i": i, "j": j, "x0": x0, "z0": z0, "x1": x1, "z1": z1, "d": dist / R,
                               "lines": (xl[i], xl[i + 1], zl[j], zl[j + 1])})
        if not blocks:
            self._plan_lane()
            return
        # streets around every kept block
        for bl in blocks:
            L, Rr, T, Bt = bl["lines"]
            self._paint_street(L[0], T[0], L[1], Bt[1], L[2])
            self._paint_street(Rr[0], T[0], Rr[1], Bt[1], Rr[2])
            self._paint_street(L[0], T[0], Rr[1], T[1], T[2])
            self._paint_street(L[0], Bt[0], Rr[1], Bt[1], Bt[2])
        # main avenues run out to the edge to meet the country roads
        cxl = [l for l in xl if l[2] == 3][0]
        czl = [l for l in zl if l[2] == 3][0]
        ext = int(R * 1.08)
        self._paint_street(cxl[0], self.cz - ext, cxl[1], self.cz + ext, 3)
        self._paint_street(self.cx - ext, czl[0], self.cx + ext, czl[1], 3)
        self.blocks = blocks
        self._assign_districts(blocks)
        self._allocate(blocks)

    # ------------------------------------------------------------------
    def _assign_districts(self, blocks):
        rng = self.rng
        typ = self.type
        base = self._base_tier()
        cult = self.culture
        center = min(blocks, key=lambda q: q["d"])
        center["district"] = "plaza"
        ang_ind = rng.random() * math.tau
        ang_rich = ang_ind + math.pi + rng.uniform(-0.6, 0.6)
        noble = (self.t.get("capital") or typ in ("city", "metropolis")) and cult in ("aurelian", "hearth", "stone", "frost", "sun")
        for bl in blocks:
            if bl is center:
                continue
            mx, mz = (bl["x0"] + bl["x1"]) / 2.0 - self.cx, (bl["z0"] + bl["z1"]) / 2.0 - self.cz
            ang = math.atan2(mz, mx)
            d = bl["d"]
            da_ind = abs((ang - ang_ind + math.pi) % math.tau - math.pi)
            da_rich = abs((ang - ang_rich + math.pi) % math.tau - math.pi)
            noise = rng.uniform(-0.6, 0.6)
            if typ in ("industrial", "metropolis", "city") and da_ind < 0.75 and d > 0.35:
                dist_t = "industrial"
            elif d < 0.33:
                dist_t = "commercial" if rng.random() < 0.65 else "civic"
            elif typ == "farm" and d > 0.5:
                dist_t = "farm"
            elif typ == "monastery":
                dist_t = "civic" if d < 0.6 else "farm"
            else:
                dist_t = "residential"
            tier = base + noise
            if dist_t == "residential":
                if da_rich < 0.8:
                    tier += 1.3 - d * 0.6
                tier -= max(0.0, d - 0.55) * 1.6  # the outskirts are poorer
                if noble and da_rich < 0.5 and d < 0.7:
                    dist_t = "noble"
                    tier = max(tier, 3.4)
            if dist_t == "industrial":
                tier = min(tier, base) - 0.4
            if dist_t in ("commercial", "civic"):
                tier = tier + 0.4
            tier = int(round(clamp(tier, 0, 4)))
            if dist_t == "residential" and tier == 0 and typ in ("city", "metropolis", "industrial", "town"):
                dist_t = "slum"
            bl["district"] = dist_t
            bl["tier"] = tier
        center["tier"] = int(round(clamp(base + 0.6, 1, 4)))
        for k, bl in enumerate(blocks):
            bl["variant"] = int(hash64(self.seed, self.t["id"], "variant", bl["i"] // 2, bl["j"] // 2) % 997)
            bl["id"] = k
            self.districts.append({"id": k, "type": bl["district"], "tier": bl["tier"], "x0": bl["x0"], "z0": bl["z0"],
                                   "x1": bl["x1"], "z1": bl["z1"], "variant": bl["variant"]})

    # ------------------------------------------------------------------
    def demand(self):
        """Stores and services this town can sustain, ordered by importance."""
        t = self.type
        tech = self.tech
        cult = self.culture
        coast = bool(self.t.get("coast"))
        size = {"hamlet": 0, "camp": 0, "village": 1, "farm": 1, "fishing": 1, "mining": 1, "monastery": 1, "fortress": 2,
                "ruins": 1, "town": 2, "industrial": 3, "city": 3, "metropolis": 4}.get(t, 1)
        want = []
        core = ["general_store", "tavern", "temple", "smithy", "bakery"]
        if size >= 1:
            want += core + ["carpentry", "clothier", "seed_store", "guardhouse"]
        if size >= 2:
            want += ["butchery", "greengrocer", "clinic", "town_hall", "apothecary", "tannery", "pottery", "weavery",
                     "school", "library", "barbershop", "brewery", "chandlery", "masonry", "pawnshop", "eatery", "dyeworks",
                     "bank", "stables", "creamery", "armory", "builders_guild", "lumber_yard"]
        if size >= 3:
            want += ["jeweler", "boutique", "glassworks", "print_shop", "music_hall", "exchange", "florist", "gunsmith",
                     "machine_shop", "bowyer", "pawnshop", "eatery", "tavern", "general_store", "clothier"]
        if size >= 4:
            want += ["boutique", "jeweler", "bank", "clinic", "school", "bakery", "butchery", "barbershop", "tavern"]
        if t == "farm":
            want += ["apiary", "wool_farm", "creamery", "seed_store"]
        if t == "mining":
            want += ["masonry", "smithy", "jeweler"]
        if t == "fishing" or coast:
            want += ["fish_market"]
        if t == "monastery":
            want = ["temple", "library", "scriptorium", "apiary", "brewery", "clinic"]
        if t == "fortress":
            want += ["armory", "bowyer" if tech < 0.7 else "gunsmith", "guardhouse", "smithy"]
        if t == "industrial":
            want += ["machine_shop", "glassworks", "smithy", "pawnshop", "gunsmith"]
        if cult == "verdant":
            want += ["apiary", "florist", "apothecary", "hunting_lodge"]
        if cult == "frost":
            want += ["hunting_lodge", "tannery"]
        if cult == "sun":
            want += ["dyeworks", "jeweler", "weavery"]
        if cult == "ashen":
            want = ["pawnshop", "gunsmith", "machine_shop", "tavern", "general_store"]
        # generation 2: the explorers who go out to find the world (2-4 in a village, about ten in a city), cafés where
        # people meet, the Prefectures' noodle bars, konbini and arcades, and museums for the relics of the lost age
        if t not in ("hamlet", "camp", "ruins", "monastery"):
            want.insert(min(len(want), 6), "explorers_lodge")
            if size >= 3:
                want.append("explorers_lodge")
        if size >= 2 and cult not in ("ashen",):
            want.insert(min(len(want), 8), "coffee_shop")
        if size >= 3 and cult not in ("ashen",):
            want += ["coffee_shop", "museum"]
        if cult in ("meridian", "neo") and size >= 1:
            want.insert(min(len(want), 4), "coffee_shop")
        if cult == "neo":
            want = [w for w in want if w not in ("bowyer", "armory", "scriptorium", "tannery", "chandlery")]
            want.insert(min(len(want), 3), "noodle_bar")
            if size >= 2:
                want += ["convenience_store", "arcade", "noodle_bar", "florist", "apothecary"]
            if size >= 3:
                want += ["convenience_store", "noodle_bar", "arcade"]
        if cult == "meridian" and size >= 3:
            want += ["convenience_store", "arcade", "noodle_bar"]
        if cult == "elder":
            want = ["temple", "library", "museum", "scriptorium", "jeweler", "apothecary", "general_store", "bakery", "weavery",
                    "masonry", "clinic", "tavern", "florist", "carpentry", "pottery"][:max(6, 5 + size * 3)]
        if self.era and size >= 1 and t not in ("monastery",) and cult not in ("ashen", "elder"):
            # (early in the list: the stores of the age get their plots before the town runs out of room)
            extra = [x for x in ERA_STORES.get(self.era, ()) if x not in want or size >= 3]
            at = min(len(want), 5)
            want = want[:at] + extra + want[at:]
        out = []
        no = ERA_NO_STORES.get(self.era, ()) if self.era else ()
        for s in want:
            info = STORES[s]
            if tech < info.get("tech", 0.0) or tech > info.get("max_tech", 1.0):
                continue
            if s in no:
                continue
            if info.get("coast") and not coast:
                continue
            out.append(s)
        return out

    def _megas(self, blocks):
        """Structures beyond ordinary plots.

        Returns (big, special): big ones take a whole block (priority order), special ones are small enough to
        sit on an ordinary perimeter plot facing the street.  Entries are (kind, district preference, extra spec).
        """
        t = self.type
        cult = self.culture
        tech = self.tech
        big = []
        special = []
        if t in ("city", "metropolis", "town") and cult not in ("ashen",):
            big.append(("market_hall", "commercial", {}))
        if t == "metropolis" and tech > 0.75:
            big.append(("bank_hq", "commercial", {}))
        if self.t.get("capital") and cult not in ("meridian", "ashen", "neo"):
            big.append(("longhall" if cult == "frost" else "palace", "civic", {}))
        if self.t.get("capital") and cult == "neo":
            big.append(("office", "civic", {}))           # the prefectural government tower
        if t in ("city", "metropolis") and cult not in ("ashen", "meridian", "neo", "elder"):
            big.append(("cathedral", "civic", {}))
        if t in ("industrial", "metropolis", "city") and tech > 0.45:
            big.append(("factory", "industrial", {}))
        if t in ("metropolis", "city") and tech > 0.6:
            big.append(("apartment", "residential", {}))
        if t == "metropolis" and tech > 0.75:
            big.append(("office", "commercial", {}))
            big.append(("hospital", "civic", {}))
            big.append(("apartment", "residential", {}))
        if t == "industrial" and tech > 0.45:
            big.append(("factory", "industrial", {}))
        if t in ("industrial", "city", "metropolis"):
            big.append(("warehouse_big", "industrial", {}))
        if t == "fortress" or (self.t.get("capital") and cult in ("aurelian", "frost", "stone")):
            big.append(("barracks", "civic", {}))
        if t == "metropolis" and tech > 0.75:
            big.append(("office", "commercial", {}))
            big.append(("apartment", "residential", {}))
        # small specials on plots
        if t not in ("monastery", "camp") and cult != "ashen":
            special.append(("graveyard", "outskirts", {}))
        if t in ("farm", "village", "town") and cult in ("hearth", "aurelian", "iron", "frost", "meridian") and tech > 0.25:
            special.append(("windmill", "outskirts", {}))
        if t == "mining" or (cult == "stone" and t not in ("hamlet", "ruins")):
            special.append(("mine", "outskirts", {"depth": 4 + self.rng.randint(0, 3)}))
        if cult == "stone" and t in ("town", "city", "fortress", "metropolis"):
            special.append(("deep_hall", "civic", {}))
        if t in ("fishing",) or (self.t.get("coast") and t in ("town", "city")):
            special.append(("lighthouse", "outskirts", {}))
        if t == "monastery":
            special.append(("garden", "civic", {}))
        if t in ("town", "city", "metropolis", "farm", "fortress") and cult not in ("ashen", "meridian", "neo"):
            special.append(("stables", "outskirts", {"stations": ["trainer_post"]}))
        if cult == "neo" and t not in ("hamlet", "camp", "ruins"):
            special.insert(0, ("pagoda", "civic", {}))
        if self.tier_avg() >= 2.5 and t in ("town", "city", "metropolis"):
            special.append(("garden", "rich", {}))
        if self.era:
            self._era_megas(big, special)
        return big, special

    def _era_megas(self, big, special):
        """Structures of the world's age (towns of an era world only)."""
        t, cult, era = self.type, self.culture, self.era
        no = ERA_NO_STORES.get(era, ())
        big[:] = [b_ for b_ in big if b_[0] not in no]                 # (stables are a store too: not in the future)
        special[:] = [s_ for s_ in special if s_[0] not in no]
        if era == "ancient":
            # no factories or towers; the gods' houses and the great halls of the first kings
            big[:] = [b_ for b_ in big if b_[0] not in ("factory", "warehouse_big", "apartment", "office", "bank_hq", "hospital")]
            if t in ("city", "town") and cult not in ("ashen",) and not any(b_[0] == "cathedral" for b_ in big):
                big.append(("cathedral", "civic", {}))        # the great temple
            special[:] = [s_ for s_ in special if s_[0] not in ("windmill", "lighthouse")]
            if self.t.get("coast") and t in ("city", "town"):
                special.append(("lighthouse", "outskirts", {}))
        elif era == "medieval":
            big[:] = [b_ for b_ in big if b_[0] not in ("factory", "apartment", "office", "bank_hq", "hospital")]
            if t in ("town", "city") and not any(b_[0] == "barracks" for b_ in big) and self.t.get("capital"):
                big.append(("barracks", "civic", {}))
        elif era == "renaissance":
            big[:] = [b_ for b_ in big if b_[0] not in ("factory", "office", "bank_hq", "hospital")]
            if self.t.get("coast") and t in ("village", "fishing") and not any(s_[0] == "lighthouse" for s_ in special):
                special.append(("lighthouse", "outskirts", {}))   # the age of sail lights every harbour
        elif era == "industrial":
            if t in ("town", "city", "industrial", "mining") and not any(b_[0] == "factory" for b_ in big) and self.tech > 0.45:
                big.append(("factory", "industrial", {}))
            if t in ("city", "industrial"):
                big.append(("warehouse_big", "industrial", {}))
        elif era in ("modern", "future"):
            if era == "future":
                big[:] = [b_ for b_ in big if b_[0] not in ("stables",)]
                special[:] = [s_ for s_ in special if s_[0] not in ("windmill", "stables")]
            if t in ("city", "town") and self.tech > 0.6 and not any(b_[0] == "apartment" for b_ in big):
                big.append(("apartment", "residential", {}))
            if era == "future" and t in ("city", "metropolis"):
                big.append(("office", "commercial", {}))

    def tier_avg(self):
        return self._base_tier()

    # ------------------------------------------------------------------
    def _allocate(self, blocks):
        rng = self.rng
        demand = self.demand()
        big, special = self._megas(blocks)
        center = [bl for bl in blocks if bl["district"] == "plaza"][0]
        small_town = self.type in ("village", "farm", "fishing", "mining", "fortress", "ruins", "monastery")
        free_blocks = [bl for bl in blocks if bl is not center]
        if small_town:
            # the village square takes a plot of the central block instead of the whole block
            center["district"] = "commercial"
            free_blocks = blocks
            special.insert(0, ("plaza", "center", {"stations": self._plaza_stalls()}))
        else:
            self._mega_block(center, "plaza", {"stations": self._plaza_stalls()})
        # big megastructures: at most 40% of the remaining blocks
        cap = int(len([bl for bl in free_blocks if not bl.get("mega")]) * 0.4)
        used = 0
        need_sz = {"cathedral": (13, 21), "palace": (17, 15), "factory": (17, 13), "market_hall": (13, 11),
                   "apartment": (13, 12), "office": (15, 13), "bank_hq": (17, 14), "hospital": (15, 12),
                   "warehouse_big": (13, 10), "barracks": (13, 12), "longhall": (11, 17)}
        for (kind, pref, extra) in big:
            if used >= cap:
                break
            cands = [bl for bl in free_blocks if not bl.get("mega")]
            need = need_sz.get(kind, (11, 11))
            pool = [bl for bl in cands if ((bl["x1"] - bl["x0"] + 1) >= need[0] + 2 and (bl["z1"] - bl["z0"] + 1) >= need[1] + 4)
                    or ((bl["x1"] - bl["x0"] + 1) >= need[1] + 4 and (bl["z1"] - bl["z0"] + 1) >= need[0] + 2)]
            if not pool:
                continue
            def score(bl):
                sc = 0.0
                if bl["district"] == pref:
                    sc -= 2.0
                if pref in ("civic", "commercial"):
                    sc += bl["d"] * 2
                elif pref == "industrial":
                    sc += 0 if bl["district"] == "industrial" else 1.5
                return sc + rng.random() * 0.4
            bl = min(pool, key=score)
            if self._mega_block(bl, kind, extra):
                used += 1
        plots = []
        for bl in free_blocks:
            if bl.get("mega"):
                continue
            plots += self._subdivide(bl)
        self._assign_specials(plots, special)
        self._assign_stores(plots, demand)
        for pl in plots:
            if pl.get("assigned") or pl.get("merged"):
                continue
            self._assign_home(pl)
        for pl in plots:
            if pl.get("merged"):
                continue
            self._finalize_plot(pl)

    def _merge_for(self, plots, pl, need_w):
        """Merge pl with following plots of the same row until its frontage reaches need_w."""
        row = pl.get("row")
        if row is None:
            return False
        seq = [q for q in plots if q.get("row") == row and not q.get("merged")]
        seq.sort(key=lambda q: q["seq"])
        i = seq.index(pl)
        total = pl["front_w"]
        take = []
        for q in seq[i + 1:]:
            if q.get("assigned"):
                break
            gap = (q["x0"] - pl["x1"] - 1) if pl["rot"] in (N_, S_) else (q["z0"] - pl["z1"] - 1)
            if take:
                last = take[-1]
                gap = (q["x0"] - last["x1"] - 1) if pl["rot"] in (N_, S_) else (q["z0"] - last["z1"] - 1)
            total += gap + q["front_w"]
            take.append(q)
            if total >= need_w:
                break
        if total < need_w or not take:
            return False
        last = take[-1]
        if pl["rot"] in (N_, S_):
            pl["x1"] = last["x1"]
            pl["front_w"] = pl["x1"] - pl["x0"] + 1
        else:
            pl["z1"] = last["z1"]
            pl["front_w"] = pl["z1"] - pl["z0"] + 1
        for q in take:
            q["merged"] = True
        return True

    def _district_key(self, pl):
        dt = pl["district"]
        if dt == "residential":
            if pl["tier"] >= 3:
                return "rich"
            if pl["tier"] <= 1:
                return "poor"
        return dt

    PREF_ORDER = {
        "commercial": ("commercial", "civic", "residential", "poor", "rich"),
        "civic": ("civic", "commercial", "residential", "rich", "poor"),
        "craft": ("industrial", "residential", "poor", "commercial", "slum"),
        "rich": ("noble", "rich", "commercial", "civic", "residential"),
        "poor": ("slum", "poor", "industrial", "residential", "commercial"),
        "industrial": ("industrial", "slum", "poor", "residential", "commercial"),
        "outskirts": ("farm", "residential", "poor", "slum", "industrial", "rich", "commercial"),
        "noble": ("noble", "rich", "civic", "commercial", "residential"),
        "residential": ("residential", "poor", "rich", "commercial", "civic"),
        "center": ("commercial", "civic", "plaza", "residential", "poor", "rich"),
    }

    def _pick_plot(self, plots, pref, min_w, min_d, outskirts=False):
        rng = self.rng
        prefs = self.PREF_ORDER.get(pref, ("commercial",))
        best = None
        for pl in plots:
            if pl.get("assigned") or pl.get("merged"):
                continue
            if pl["front_d"] - 3 < min_d:
                continue
            dk = self._district_key(pl)
            rank = prefs.index(dk) if dk in prefs else len(prefs) + 1
            mx, mz = (pl["x0"] + pl["x1"]) / 2.0, (pl["z0"] + pl["z1"]) / 2.0
            dist = math.hypot(mx - self.cx, mz - self.cz) / self.R
            if pref in ("outskirts",):
                dscore = 1.0 - dist
            elif pref in ("commercial", "civic", "rich", "noble", "center"):
                dscore = dist * (3.0 if pref == "center" else 1.0)
            else:
                dscore = 0.5
            short = max(0, min_w - (pl["front_w"] - 2))
            score = rank * 3 + dscore + short * 0.6 + rng.random() * 0.6
            if best is None or score < best[0]:
                best = (score, pl)
        if best is None:
            return None
        pl = best[1]
        if pl["front_w"] - 2 < min_w and not self._merge_for(plots, pl, min_w + 2):
            # try the next best candidates that are wide enough on their own
            wide = [q for q in plots if not q.get("assigned") and not q.get("merged") and q["front_w"] - 2 >= min_w
                    and q["front_d"] - 3 >= min_d]
            if not wide:
                return None
            pl = min(wide, key=lambda q: (self.PREF_ORDER.get(pref, ()).index(self._district_key(q))
                                          if self._district_key(q) in self.PREF_ORDER.get(pref, ()) else 9, rng.random()))
        return pl

    def _assign_specials(self, plots, special):
        fixed = {"windmill": (11, 7), "mine": (11, 9), "deep_hall": (11, 9), "lighthouse": (9, 7), "pagoda": (11, 11)}
        flex_min = {"graveyard": (9, 9), "garden": (7, 7), "plaza": (9, 9), "stables": (9, 7)}
        for (kind, pref, extra) in special:
            if kind in fixed:
                mw, md = fixed[kind]
            else:
                mw, md = flex_min.get(kind, (9, 9))
            pl = self._pick_plot(plots, pref, mw, md)
            if pl is None:
                continue
            pl["assigned"] = True
            pl["kind"] = kind
            pl["special"] = True
            pl["extra"] = dict(extra)
            if kind in fixed:
                bw = {"windmill": 7, "mine": 9, "deep_hall": 9, "lighthouse": 7, "pagoda": 9}[kind]
                pl["bw"], pl["bd"] = bw, bw
            else:
                pl["bw"] = max(mw, min(pl["front_w"] - 2, 15 if kind != "plaza" else 17))
                pl["bd"] = max(md, min(pl["front_d"] - 3, 15))
            pl["label"] = {"graveyard": "Graveyard", "windmill": "Mill", "mine": "Mine", "deep_hall": "Deep Hall",
                           "lighthouse": "Lighthouse", "garden": "Gardens", "plaza": "Village Square",
                           "stables": "Stables", "pagoda": "Pagoda of %s" % (self.t.get("name") or "the Town")}.get(kind, kind)
            if kind == "stables":
                pl["store"] = "stables"
                pl["stations"] = ["trainer_post"]
            if kind == "windmill":
                pl["stations"] = ["millstone"]
                pl["store"] = "mill"
            if kind == "mine":
                pl["stations"] = ["mine_cart"]
                pl["store"] = "mining_office"

    def _assign_stores(self, plots, demand):
        MIN = {"shop": (7, 6), "workshop": (7, 6), "tavern": (9, 8), "temple": (7, 8), "townhall": (8, 8), "library": (7, 7),
               "school": (7, 7), "clinic": (7, 7), "bank": (7, 7), "exchange": (8, 7), "guardhouse": (7, 7),
               "guildhall": (8, 7), "manor": (11, 9), "music_hall": (9, 9), "barn": (9, 8), "stables": (9, 7),
               "cafe": (8, 7), "noodle": (7, 7), "arcade": (8, 8), "konbini": (7, 7), "museum": (9, 9), "lodge": (8, 8)}
        for store in demand:
            info = STORES[store]
            kind = info["kind"]
            (wl, wh), (dl, dh) = SIZE.get(kind, ((8, 11), (8, 11)))
            mw, md = MIN.get(kind, (7, 7))
            pl = self._pick_plot(plots, info["pref"], mw, md)
            if pl is None:
                continue
            pl["assigned"] = True
            pl["store"] = store
            pl["kind"] = kind if not info.get("mega") else "stables"
            tier = pl["tier"]
            if info["pref"] == "poor":
                tier = min(tier, 1)
            elif info["pref"] in ("rich", "noble"):
                tier = max(tier, 3)
            pl["tier"] = tier
            pl["bw"] = max(mw, min(wh, pl["front_w"] - 2))
            pl["bd"] = max(md, min(dh, pl["front_d"] - 3))
            pl["stations"] = list(info["stations"])
            pl["label"] = info["label"]
            fams = self.t.get("families") or [N.surname(self.name_rng, self.culture)]
            pl["owner_family"] = self.name_rng.choice(fams)
            pl["name"] = self._store_name(store, info, pl["owner_family"])

    def _plaza_stalls(self):
        if self.type in ("city", "metropolis", "town") and self.culture != "ashen":
            return ["grocer_stall", "florist_bench"]
        if self.culture == "ashen":
            return ["pawn_counter", "gunsmith_bench"]
        return ["grocer_stall", "general_counter", "fishmonger_table" if self.t.get("coast") else "butcher_block"]

    def _mega_block(self, bl, kind, extra):
        """Place a megastructure (or open structure) centred in a block, door facing the nearest avenue side."""
        rng = self.rng
        bl["mega"] = kind
        bw = bl["x1"] - bl["x0"] + 1
        bd = bl["z1"] - bl["z0"] + 1
        # front toward the town centre (the plaza faces north by convention)
        mx, mz = (bl["x0"] + bl["x1"]) / 2.0, (bl["z0"] + bl["z1"]) / 2.0
        dx, dz = self.cx - mx, self.cz - mz
        if kind == "plaza" or (abs(dx) < 2 and abs(dz) < 2):
            rot = N_
        elif abs(dx) > abs(dz):
            rot = E_ if dx > 0 else W_
        else:
            rot = S_ if dz > 0 else N_
        sb = 2
        if kind in ("plaza", "graveyard", "garden", "field"):
            sb = 0
        avail_w = (bw if rot in (N_, S_) else bd) - 2
        avail_d = (bd if rot in (N_, S_) else bw) - sb - 1
        tier = bl.get("tier", 2)
        spec = {"kind": kind, "culture": self.culture, "tier": tier, "tech": self.tech, "variant": bl.get("variant", 0),
                "seed": int(hash64(self.seed, self.t["id"], "mega", bl["i"], bl["j"]) % 2147483647), "gen": GEN}
        if self.era:
            spec["era"] = self.era
        spec.update(extra)
        if kind in ("plaza", "graveyard", "garden", "field", "camp"):
            spec["w"], spec["d"] = max(7, avail_w), max(7, avail_d)
            if kind == "plaza":
                spec["w"] = max(7, (bw if rot in (N_, S_) else bd))
                spec["d"] = max(7, (bd if rot in (N_, S_) else bw))
                sb = 0
                spec["statue"] = self._statue_text()
                spec["tier"] = max(1, tier)
        elif kind in ("apartment", "office", "bank_hq", "hotel", "hospital", "barracks"):
            spec["w"] = min(avail_w, 25)
            spec["d"] = min(avail_d, 16)
            spec["floors"] = {"apartment": rng.randint(3, 6) if self.type != "metropolis" else rng.randint(5, 10),
                              "office": rng.randint(8, 14), "bank_hq": rng.randint(14, 20), "hospital": rng.randint(3, 5),
                              "barracks": 2, "hotel": rng.randint(3, 6)}[kind]
            if spec["d"] < 9 or spec["w"] < 11:
                bl["mega"] = None
                return False
        elif kind in ("windmill", "lighthouse"):
            spec["w"], spec["d"] = 7, 7
        elif kind in ("mine", "deep_hall"):
            spec["w"], spec["d"] = 9, 9
        else:
            spec["w"] = min(avail_w, {"cathedral": 17, "palace": 23, "factory": 25, "market_hall": 21, "warehouse_big": 17,
                                      "longhall": 13, "stables": 13}.get(kind, 17))
            spec["d"] = min(avail_d, {"cathedral": 27, "palace": 19, "factory": 17, "market_hall": 15, "warehouse_big": 13,
                                      "longhall": 23, "stables": 11}.get(kind, 15))
        if kind == "market_hall":
            spec["stations"] = ["grocer_stall", "butcher_block", "fishmonger_table" if self.t.get("coast") else "cheese_press",
                                "florist_bench", "bakery_oven", "general_counter"]
        if kind == "graveyard":
            spec["graves"] = self._grave_texts()
        town = self.t.get("name") or "the Town"
        label = {"cathedral": "%s Cathedral" % town, "palace": "Palace of %s" % town,
                 "factory": self._family() + " Works",
                 "bank_hq": self._bank_name(), "office": self._family() + " Tower",
                 "apartment": self._family() + " Court", "hospital": "%s General Hospital" % town,
                 "market_hall": "%s Market Hall" % town, "longhall": "Jarl's Longhall", "deep_hall": "Deep Hall",
                 "mine": self._family() + " Mine", "barracks": "Barracks",
                 "warehouse_big": "Warehouse", "windmill": "Mill", "pagoda": "Pagoda of %s" % town}.get(kind)
        spec["name"] = label
        w_, d_ = spec["w"], spec["d"]
        fw, fd = (w_, d_) if rot in (N_, S_) else (d_, w_)
        # centre the footprint in the block, then compute the rotated origin
        px0 = bl["x0"] + max(0, (bw - fw) // 2)
        pz0 = bl["z0"] + max(0, (bd - fd) // 2)
        if kind not in ("plaza",):
            if rot == N_:
                pz0 = bl["z0"] + sb
            elif rot == S_:
                pz0 = bl["z1"] - sb - fd + 1
            elif rot == E_:
                px0 = bl["x1"] - sb - fw + 1
            else:
                px0 = bl["x0"] + sb
        plot = {"x0": px0, "z0": pz0, "x1": px0 + fw - 1, "z1": pz0 + fd - 1, "rot": rot, "spec": spec, "mega": True,
                "district": bl["district"], "block": bl["id"], "tier": tier, "assigned": True, "kind": kind,
                "store": None}
        if kind == "market_hall":
            plot["store"] = "market_hall"
        if kind == "bank_hq":
            plot["store"] = "bank_hq"
        self.plots.append(plot)
        # path from the front door to the street
        self._front_path(plot, sb)
        return True

    def _subdivide(self, bl):
        """Perimeter plots along all four sides of a block."""
        rng = self.rng
        x0, z0, x1, z1 = bl["x0"], bl["z0"], bl["x1"], bl["z1"]
        bw, bd = x1 - x0 + 1, z1 - z0 + 1
        tier = bl.get("tier", 1)
        dist_t = bl["district"]
        plots = []
        D = min(bd // 2, 14 if tier < 3 else 17)
        Dx = min(bw // 2, 14 if tier < 3 else 17)
        gap = 1 if tier >= 2 or dist_t in ("commercial", "civic") else rng.choice((0, 1))
        if dist_t in ("noble",):
            gap = 2
        def widths(total):
            out = []
            acc = 0
            while True:
                if dist_t in ("commercial", "civic"):
                    w = rng.randint(9, 13)
                elif dist_t == "farm":
                    w = rng.randint(13, 18)
                else:
                    (wl, wh), _ = HOUSE_SIZE[tier]
                    w = rng.randint(wl, wh) + 2
                if acc + w > total:
                    rest = total - acc
                    if rest >= 7 and out:
                        out.append(rest)
                    elif out:
                        out[-1] += rest
                    break
                out.append(w)
                acc += w + gap
                if acc >= total:
                    break
            return out
        # north and south rows (a thin block only gets one row, facing a random side)
        sides = (("n", N_), ("s", S_))
        if bd < 16:
            D = bd
            sides = (sides[0],) if rng.random() < 0.5 else (sides[1],)
        for side, rot in sides:
            acc = x0
            for k, w in enumerate(widths(bw)):
                if side == "n":
                    plots.append({"x0": acc, "z0": z0, "x1": acc + w - 1, "z1": z0 + D - 1, "rot": rot})
                else:
                    plots.append({"x0": acc, "z0": z1 - D + 1, "x1": acc + w - 1, "z1": z1, "rot": rot})
                plots[-1]["row"] = (bl["id"], side)
                plots[-1]["seq"] = k
                acc += w + gap
        # east and west columns between them
        zz0, zz1 = z0 + D + gap, z1 - D - gap
        if bd >= 16 and bw >= 16 and zz1 - zz0 + 1 >= 7:
            for side, rot in (("w", W_), ("e", E_)):
                acc = zz0
                for k, w in enumerate(widths(zz1 - zz0 + 1)):
                    if side == "w":
                        plots.append({"x0": x0, "z0": acc, "x1": x0 + min(Dx, (bw - 1) // 2) - 1, "z1": acc + w - 1, "rot": rot})
                    else:
                        plots.append({"x0": x1 - min(Dx, (bw - 1) // 2) + 1, "z0": acc, "x1": x1, "z1": acc + w - 1, "rot": rot})
                    plots[-1]["row"] = (bl["id"], side)
                    plots[-1]["seq"] = k
                    acc += w + gap
        out = []
        lim = (self.R * 1.04) ** 2
        for p in plots:
            # keep plots whose whole rectangle lies on the flattened town ground
            if any((px - self.cx) ** 2 + (pz - self.cz) ** 2 > lim for px in (p["x0"], p["x1"]) for pz in (p["z0"], p["z1"])):
                continue
            p.update({"district": dist_t, "block": bl["id"], "tier": tier, "variant": bl.get("variant", 0)})
            p["front_d"] = (p["z1"] - p["z0"] + 1) if p["rot"] in (N_, S_) else (p["x1"] - p["x0"] + 1)
            p["front_w"] = (p["x1"] - p["x0"] + 1) if p["rot"] in (N_, S_) else (p["z1"] - p["z0"] + 1)
            out.append(p)
        return out

    def _assign_home(self, pl):
        rng = self.rng
        tier = pl["tier"]
        dist_t = pl["district"]
        fw, fd = pl["front_w"], pl["front_d"]
        if dist_t == "farm" and fw >= 11 and fd >= 11 and rng.random() < 0.55:
            pl["kind"] = "field"
            pl["bw"], pl["bd"] = fw - 2, fd - 2
            pl["crop"] = rng.choice(FIELD_CROPS.get(self.culture, ["wheat"]))
            pl["assigned"] = True
            return
        if rng.random() < (0.08 if self.type not in ("metropolis", "city") else 0.04) and not self.ruined:
            pl["kind"] = "lot"  # empty lot reserved for growth
            pl["assigned"] = True
            return
        if dist_t == "noble" and fw >= 13 and fd >= 14:
            kind = "manor"
        elif dist_t == "farm":
            kind = "farmhouse"
        elif tier == 0:
            kind = "shack"
        else:
            kind = "house"
        (wl, wh), (dl, dh) = HOUSE_SIZE[tier] if kind != "manor" else SIZE["manor"]
        w = max(5, min(wh, fw - 2))
        d = max(5, min(dh, fd - 3))
        if fw - 2 < 5 or fd - 3 < 5:
            pl["kind"] = "lot"
            pl["assigned"] = True
            return
        pl["kind"] = kind
        pl["bw"], pl["bd"] = w, d
        pl["residents"] = rng.randint(1, 2) if kind == "shack" else rng.randint(1, 5) if kind != "manor" else rng.randint(2, 6)
        pl["assigned"] = True

    def _finalize_plot(self, pl):
        """Turn an assigned plot into a building spec with a world origin."""
        kind = pl["kind"]
        if kind == "lot":
            pl["spec"] = None
            self.plots.append(pl)
            return
        rot = pl["rot"]
        bw, bd = pl["bw"], pl["bd"]
        sb = 2 if kind not in ("field", "plaza", "graveyard", "garden") else 1
        if kind == "pagoda":
            sb = 4                  # a forecourt: the torii stands where the path leaves the street
        overrides = None
        if self.culture == "verdant" and kind in STILT_KINDS:
            if pl["front_d"] - 7 >= 5:
                sb = 6  # porch and stairs of a stilt house need a deep front yard
                bd = min(bd, pl["front_d"] - 7)
            else:
                overrides = {"stilts": False}
                bd = min(bd, pl["front_d"] - 3)
            pl["bd"] = bd
        # footprint in world space
        fw, fd = (bw, bd) if rot in (N_, S_) else (bd, bw)
        if rot == N_:
            ox0 = pl["x0"] + (pl["x1"] - pl["x0"] + 1 - fw) // 2
            oz0 = pl["z0"] + sb
        elif rot == S_:
            ox0 = pl["x0"] + (pl["x1"] - pl["x0"] + 1 - fw) // 2
            oz0 = pl["z1"] - sb - fd + 1
        elif rot == E_:
            ox0 = pl["x1"] - sb - fw + 1
            oz0 = pl["z0"] + (pl["z1"] - pl["z0"] + 1 - fd) // 2
        else:
            ox0 = pl["x0"] + sb
            oz0 = pl["z0"] + (pl["z1"] - pl["z0"] + 1 - fd) // 2
        spec = {"kind": kind, "culture": self.culture, "tier": pl["tier"], "tech": self.tech, "variant": pl.get("variant", 0),
                "w": bw, "d": bd, "seed": int(hash64(self.seed, self.t["id"], "plot", pl["x0"], pl["z0"]) % 2147483647), "gen": GEN}
        if self.era:
            spec["era"] = self.era
        if kind == "field":
            spec["crop"] = pl.get("crop", "wheat")
        if pl.get("special"):
            spec.update(pl.get("extra") or {})
            spec["name"] = pl.get("label")
            if kind == "graveyard":
                spec["graves"] = self._grave_texts()
            if kind == "plaza":
                spec["statue"] = self._statue_text()
                spec["tier"] = max(1, pl["tier"])
        if pl.get("stations"):
            spec["stations"] = list(pl["stations"])
            spec["name"] = pl.get("name")
            spec["store"] = pl.get("label")
            if pl.get("store"):
                spec["store_id"] = pl["store"]
        if overrides:
            spec["overrides"] = overrides
        if pl.get("residents") is not None:
            spec["residents"] = pl["residents"]
        elif kind in ("shop", "workshop", "tavern", "clinic", "manor", "cafe", "noodle", "konbini", "arcade", "lodge"):
            spec["residents"] = self.rng.randint(1, 3)
        elif kind == "museum":
            spec["residents"] = 0
        if self.ruined:
            spec["ruined"] = True
        pl.update({"x0": ox0, "z0": oz0, "x1": ox0 + fw - 1, "z1": oz0 + fd - 1, "spec": spec})
        pl["mega"] = bool(pl.get("special")) or kind == "field"
        self.plots.append(pl)
        self._front_path(pl, sb)

    def _front_path(self, pl, sb):
        """A short path from the door to the street, so every door connects to the network."""
        rot = pl["rot"]
        spec = pl.get("spec") or {}
        w = spec.get("w", pl["x1"] - pl["x0"] + 1)
        # local door x is w//2 for every builder except where the builder moved it; it is recomputed from anchors later
        door_local = w // 2
        mat = b("path") if self.tech < 0.5 else (b("cobble_road") if self.tech < 0.82 else b("sidewalk"))
        if self.culture == "sun":
            mat = b("sandstone")
        cells = []
        if rot == N_:
            x = pl["x0"] + door_local
            for z in range(pl["z0"] - 1, pl["z0"] - sb - 6, -1):
                if self.occ.get((x, z)) == "street":
                    break
                cells.append((x, z))
        elif rot == S_:
            x = pl["x1"] - door_local
            for z in range(pl["z1"] + 1, pl["z1"] + sb + 6):
                if self.occ.get((x, z)) == "street":
                    break
                cells.append((x, z))
        elif rot == E_:
            z = pl["z0"] + door_local
            for x in range(pl["x1"] + 1, pl["x1"] + sb + 6):
                if self.occ.get((x, z)) == "street":
                    break
                cells.append((x, z))
        else:
            z = pl["z1"] - door_local
            for x in range(pl["x0"] - 1, pl["x0"] - sb - 6, -1):
                if self.occ.get((x, z)) == "street":
                    break
                cells.append((x, z))
        if cells and len(cells) >= sb + 5:
            cells = []  # never reached a street: no dangling path
        for c in cells:
            if c not in self.streets:
                self.streets[c] = mat
                self.street_level[c] = -1
        pl["path"] = cells

    # ------------------------------------------------------------------
    def _plan_lane(self):
        """Hamlets: one lane with homes either side, a well and fields."""
        rng = self.rng
        R = self.R
        along_x = rng.random() < 0.5
        L = int(R * 0.95)
        if along_x:
            self._paint_street(self.cx - L, self.cz, self.cx + L, self.cz + 1, 1)
        else:
            self._paint_street(self.cx, self.cz - L, self.cx + 1, self.cz + L, 1)
        base = self._base_tier()
        # a small green with the well at the centre of the hamlet
        self._paint_street(self.cx - 3, self.cz - 3, self.cx + 4, self.cz + 4, 1)
        self.features.append({"type": "well", "x": self.cx, "z": self.cz - 2})
        demand = self.demand()
        plots = []
        pos = -L + 2
        side = 0
        while pos < L - 8:
            w = rng.randint(9, 12)
            for s in (0, 1):
                if along_x:
                    if s == 0:
                        pl = {"x0": self.cx + pos, "z0": self.cz - 13, "x1": self.cx + pos + w - 1, "z1": self.cz - 1, "rot": S_}
                    else:
                        pl = {"x0": self.cx + pos, "z0": self.cz + 2, "x1": self.cx + pos + w - 1, "z1": self.cz + 14, "rot": N_}
                else:
                    if s == 0:
                        pl = {"x0": self.cx - 13, "z0": self.cz + pos, "x1": self.cx - 1, "z1": self.cz + pos + w - 1, "rot": E_}
                    else:
                        pl = {"x0": self.cx + 2, "z0": self.cz + pos, "x1": self.cx + 14, "z1": self.cz + pos + w - 1, "rot": W_}
                mx, mz = (pl["x0"] + pl["x1"]) / 2.0, (pl["z0"] + pl["z1"]) / 2.0
                if math.hypot(mx - self.cx, mz - self.cz) > R * 0.97:
                    continue
                if pl["x0"] <= self.cx + 5 and pl["x1"] >= self.cx - 4 and pl["z0"] <= self.cz + 5 and pl["z1"] >= self.cz - 4:
                    continue  # keep the green free
                tier = int(round(clamp(base + rng.uniform(-0.6, 0.6), 0, 3)))
                pl.update({"district": "residential" if abs(pos) < L * 0.5 else "farm", "block": 0, "tier": tier,
                           "variant": rng.randint(0, 99)})
                pl["front_d"] = (pl["z1"] - pl["z0"] + 1) if pl["rot"] in (N_, S_) else (pl["x1"] - pl["x0"] + 1)
                pl["front_w"] = (pl["x1"] - pl["x0"] + 1) if pl["rot"] in (N_, S_) else (pl["z1"] - pl["z0"] + 1)
                if self.culture == "verdant":
                    pl["front_d"] = max(pl["front_d"], 13)
                plots.append(pl)
            pos += w + 2
        self.districts.append({"id": 0, "type": "residential", "tier": int(round(base)), "x0": self.cx - R, "z0": self.cz - R,
                               "x1": self.cx + R, "z1": self.cz + R, "variant": 0})
        self._assign_stores(plots, demand[:2])
        for pl in plots:
            if not pl.get("assigned"):
                self._assign_home(pl)
        for pl in plots:
            self._finalize_plot(pl)

    def _plan_camp(self):
        rng = self.rng
        R = self.R
        self._paint_street(self.cx - R + 2, self.cz, self.cx + R - 2, self.cz + 1, 0)
        w = d = min(19, R * 2 - 6)
        x0, z0 = self.cx - w // 2, self.cz + 3
        spec = {"kind": "camp", "culture": "ashen", "tier": 0, "tech": self.tech, "w": w, "d": d, "seed": rng.randint(0, 10 ** 6),
                "gen": GEN}
        if self.era:
            spec["era"] = self.era                    # (tents of hide, not scrap, before the machine age)
        self.plots.append({"x0": x0, "z0": z0, "x1": x0 + w - 1, "z1": z0 + d - 1, "rot": N_, "spec": spec, "mega": True,
                           "district": "slum", "block": 0, "tier": 0, "kind": "camp", "store": None, "assigned": True})
        # a scrap market stall and a pawn shack across the lane
        pl = {"x0": self.cx - 10, "z0": self.cz - 13, "x1": self.cx - 1, "z1": self.cz - 1, "rot": S_, "district": "slum",
              "block": 0, "tier": 0, "variant": 1}
        pl["front_w"], pl["front_d"] = 10, 13
        pl2 = {"x0": self.cx + 1, "z0": self.cz - 13, "x1": self.cx + 10, "z1": self.cz - 1, "rot": S_, "district": "slum",
               "block": 0, "tier": 0, "variant": 2}
        pl2["front_w"], pl2["front_d"] = 10, 13
        wants = ["pawnshop", "gunsmith"] if self.tech > 0.55 else ["pawnshop", "tavern"]
        if self.era:
            wants = [w for w in wants if w not in ERA_NO_STORES.get(self.era, ())] + ["tavern", "general_store"]
            wants = wants[:2]
        self._assign_stores([pl, pl2], wants)
        for p in (pl, pl2):
            if not p.get("assigned"):
                self._assign_home(p)
            self._finalize_plot(p)
        self.districts.append({"id": 0, "type": "slum", "tier": 0, "x0": self.cx - R, "z0": self.cz - R, "x1": self.cx + R,
                               "z1": self.cz + R, "variant": 0})

    # ------------------------------------------------------------------
    def _lamps(self):
        """Street lights along the edges of streets, spaced by technology level."""
        if self.ruined or (self.tech < 0.3 and self.culture not in ("elder",)):
            return
        kind = "street_lamp" if self.tech > 0.62 else "lantern_post"
        spacing = 10 if self.tech > 0.62 else 14
        if self.culture == "neo" and self.tech < 0.9 and self.type not in ("metropolis",):
            kind, spacing = "paper_post", 9
        elif self.culture == "elder":
            kind, spacing = "rune_post", 11
        taken = {}
        def near(c):
            gx, gz = c[0] // spacing, c[1] // spacing
            for ox in (-1, 0, 1):
                for oz in (-1, 0, 1):
                    for o in taken.get((gx + ox, gz + oz), ()):
                        if abs(o[0] - c[0]) + abs(o[1] - c[1]) < spacing:
                            return True
            return False
        for (x, z) in sorted(self.street_level.keys()):
            lvl = self.street_level[(x, z)]
            if lvl < 1:
                continue
            # an edge cell of a street at least 3 wide
            edge = None
            for (dx, dz) in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                if (x + dx, z + dz) not in self.streets:
                    edge = (dx, dz)
                    break
            if edge is None:
                continue
            # the street must continue for two more cells on the inside, so the lamp never blocks a lane
            if (x - edge[0], z - edge[1]) not in self.streets or (x - 2 * edge[0], z - 2 * edge[1]) not in self.streets:
                continue
            if (x - self.cx) ** 2 + (z - self.cz) ** 2 > (self.R - 2) ** 2:
                continue
            if near((x, z)):
                continue
            # keep paths to doors free
            if self.street_level.get((x + edge[0], z + edge[1]), 0) == -1:
                continue
            self.features.append({"type": kind, "x": x, "z": z})
            taken.setdefault((x // spacing, z // spacing), []).append((x, z))

    def _water(self):
        """Every town draws its water somewhere everyone knows: wells in the street (public fountains in modern towns,
        among the Prefectures and in the halls of the Remnant) near the centre, one for every forty blocks of radius
        - a plaza's fountain counts - on the edge of a street, never in a lane or before a door."""
        if self.ruined or self.type in ("camp",):
            return
        kind = "fountain" if (self.tech > 0.8 or self.culture in ("neo", "elder")) else "well"
        have = [(f["x"], f["z"]) for f in self.features if f.get("type") in ("well", "fountain")]
        have += [((pl["x0"] + pl["x1"]) // 2, (pl["z0"] + pl["z1"]) // 2) for pl in self.plots
                 if (pl.get("spec") or {}).get("kind") == "plaza"]
        want = max(1, int(self.R / 40))
        if len(have) >= want:
            return
        taken = {(f["x"], f["z"]) for f in self.features}
        spacing = max(20.0, self.R * 0.6)
        for (x, z, edge, lvl) in sorted(self._street_edges(), key=lambda e: (e[0] - self.cx) ** 2 + (e[1] - self.cz) ** 2):
            if len(have) >= want:
                break
            if any(abs(x - a) + abs(z - c) < 3 for (a, c) in taken):
                continue
            if any((x - a) ** 2 + (z - c) ** 2 < spacing ** 2 for (a, c) in have):
                continue
            self.features.append({"type": kind, "x": x, "z": z})
            have.append((x, z))
            taken.add((x, z))

    # ------------------------------------------------------------------ street furniture (generation 2)
    def _street_edges(self, min_level=1):
        """Edge cells of streets at least three wide, where something may stand without narrowing a lane: the street goes
        on for two more cells on the inside and no door path meets it there.  (x, z, outward (dx, dz), level)."""
        out = []
        R2 = (self.R - 2) ** 2
        for (x, z) in sorted(self.street_level.keys()):
            lvl = self.street_level[(x, z)]
            if lvl < min_level:
                continue
            edge = None
            for (dx, dz) in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                if (x + dx, z + dz) not in self.streets:
                    edge = (dx, dz)
                    break
            if edge is None:
                continue
            if (x - edge[0], z - edge[1]) not in self.streets or (x - 2 * edge[0], z - 2 * edge[1]) not in self.streets:
                continue
            if (x - self.cx) ** 2 + (z - self.cz) ** 2 > R2:
                continue
            if any(self.street_level.get((x + ex, z + ez), 0) == -1 for ex, ez in ((edge[0], edge[1]), (edge[1], edge[0]), (-edge[1], -edge[0]))):
                continue
            out.append((x, z, edge, lvl))
        return out

    def _streetscape(self):
        """Sidewalks and lane lines on asphalt, zebra crossings and traffic lights where avenues meet, benches and trees in
        planters along the wide streets, vending machines in the Prefectures, a torii before every shrine there, cherry
        trees on empty lots.  Everything stands on the edge of a street at least three wide, never in front of a door."""
        if self.ruined or self.type in ("camp",):
            return
        rng = random.Random(hash64(self.seed, "streetscape", self.t["id"]))
        asphalt = b("asphalt")
        taken = {(f["x"], f["z"]) for f in self.features}

        def clear_of(x, z, d):
            return all(abs(x - a) + abs(z - c) >= d for (a, c) in taken)

        # 1) asphalt: sidewalks along the edges of wide streets, a centre line down the avenues, zebra crossings
        if self._xl is not None and self.tech > 0.8:
            side = b("sidewalk")
            for (x, z), lvl in list(self.street_level.items()):
                if lvl >= 1 and self.streets.get((x, z)) == asphalt:
                    if any((x + dx, z + dz) not in self.streets for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1))):
                        self.streets[(x, z)] = side
            zspans = [(lo, hi) for (lo, hi, lv) in self._zl]
            xspans = [(lo, hi) for (lo, hi, lv) in self._xl]
            line = b("asphalt_line_yellow")
            for (lo, hi, lv) in self._xl:
                if lv >= 3 and hi - lo + 1 >= 5:
                    cxl = (lo + hi) // 2
                    for (x, z) in list(self.streets.keys()):
                        if x == cxl and self.streets[(x, z)] == asphalt and not any(a - 2 <= z <= c + 2 for (a, c) in zspans):
                            self.streets[(x, z)] = line
            for (lo, hi, lv) in self._zl:
                if lv >= 3 and hi - lo + 1 >= 5:
                    czl = (lo + hi) // 2
                    for (x, z) in list(self.streets.keys()):
                        if z == czl and self.streets[(x, z)] == asphalt and not any(a - 2 <= x <= c + 2 for (a, c) in xspans):
                            self.streets[(x, z)] = line
            zebra = b("asphalt_zebra")
            for (xlo, xhi, xlv) in self._xl:
                for (zlo, zhi, zlv) in self._zl:
                    if xlv < 2 or zlv < 2:
                        continue
                    if (((xlo + xhi) / 2 - self.cx) ** 2 + ((zlo + zhi) / 2 - self.cz) ** 2) > (self.R * 0.95) ** 2:
                        continue
                    for zz in (zlo - 2, zhi + 2):
                        for x in range(xlo + 1, xhi):
                            if self.streets.get((x, zz)) in (asphalt, line):
                                self.streets[(x, zz)] = zebra
                    for xx in (xlo - 2, xhi + 2):
                        for z in range(zlo + 1, zhi):
                            if self.streets.get((xx, z)) in (asphalt, line):
                                self.streets[(xx, z)] = zebra
                    # traffic lights on two corners of the crossing
                    for (tx, tz, face) in ((xlo, zlo - 1, 2), (xhi, zhi + 1, 0)):
                        if self.street_level.get((tx, tz), 0) >= 1 and (tx, tz) not in taken and clear_of(tx, tz, 2):
                            self.features.append({"type": "traffic_light", "x": tx, "z": tz, "face": face})
                            taken.add((tx, tz))
        # 2) benches and planted trees along the wider streets of towns and cities
        if self.type in ("town", "city", "metropolis", "industrial", "fortress") or (self.culture == "neo" and self.type != "hamlet"):
            tree = {"neo": "cherry", "elder": "maple_gold", "sun": "palm", "verdant": "jungle", "frost": "spruce",
                    "meridian": "birch", "iron": "oak", "aurelian": "oak", "stone": "spruce", "hearth": "maple_red"}.get(self.culture, "oak")
            k = 0
            for (x, z, edge, lvl) in self._street_edges(min_level=2 if self.type in ("city", "metropolis") else 1):
                face = {(1, 0): 3, (-1, 0): 1, (0, 1): 0, (0, -1): 2}[edge]      # facing into the street
                if not clear_of(x, z, 5):
                    continue
                k += 1
                if k % 3 == 0 and self.tech > 0.35:
                    self.features.append({"type": "planter_tree", "x": x, "z": z, "tree": tree})
                elif k % 3 == 1:
                    self.features.append({"type": "bench", "x": x, "z": z, "face": face})
                elif self.culture in ("neo", "meridian") and self.tech > 0.6 and rng.random() < 0.6:
                    self.features.append({"type": "vending", "x": x, "z": z, "face": face})
                else:
                    continue
                taken.add((x, z))
        # 3) the Prefectures: a torii where the path to each shrine leaves the street
        if self.culture == "neo":
            for pl in self.plots:
                spec = pl.get("spec") or {}
                if spec.get("kind") not in ("temple", "pagoda") or not pl.get("path"):
                    continue
                px, pz = pl["path"][-1]
                self.features.append({"type": "torii", "x": px, "z": pz, "rot": pl["rot"]})
                taken.add((px, pz))
        # 4) trees on empty lots
        if self.culture in ("neo", "elder", "hearth", "verdant"):
            kinds = {"neo": ["cherry", "cherry", "maple_red"], "elder": ["maple_gold", "willow"], "hearth": ["oak", "maple_red"],
                     "verdant": ["jungle"]}[self.culture]
            for pl in self.plots:
                if pl.get("kind") == "lot" and not pl.get("spec") and rng.random() < 0.7:
                    cx, cz = (pl["x0"] + pl["x1"]) // 2, (pl["z0"] + pl["z1"]) // 2
                    if (cx - self.cx) ** 2 + (cz - self.cz) ** 2 < (self.R * 0.98) ** 2:
                        self.features.append({"type": "tree", "x": cx, "z": cz, "tree": rng.choice(kinds),
                                              "seed": int(hash64(self.seed, "lot_tree", cx, cz) % 100000)})

    # ------------------------------------------------------------------ names & texts
    def _store_name(self, store, info, family):
        r = self.name_rng
        cult = self.culture
        if store in ("temple",):
            deity = N.CULTURES.get(cult, {}).get("deity") or "the Ever-Turning"
            return {"neo": "Shrine of %s", "elder": "Hall of %s", "frost": "Hof of %s"}.get(cult, "Temple of %s") % deity
        if store == "town_hall":
            return (self.t.get("name") or "Town") + " Hall"
        if store == "bank":
            return self._bank_name()
        if store == "library":
            return (self.t.get("name") or "Town") + " Library"
        if store == "school":
            return (self.t.get("name") or "Town") + " School"
        if store == "clinic":
            return family + " Clinic" if cult != "meridian" else (self.t.get("name") or "City") + " Medical Center"
        return N.shop_name(r, info["label"], family, cult)

    def _family(self):
        """A family of this town (the chronicle's), for the names of its works, towers and courts."""
        fams = self.t.get("families") or [N.surname(self.name_rng, self.culture)]
        return self.name_rng.choice(fams)

    def _bank_name(self):
        r = random.Random(hash64(self.seed, "bank", self.t.get("civ") or self.t["id"]))
        fam = N.surname(r, self.culture)
        return r.choice([fam + " & Sons Bank", "First " + fam + " Trust", fam + " Mercantile Bank",
                         "Bank of " + (self.t.get("name") or fam), fam + " Savings & Loan"])

    def _statue_text(self):
        notables = self.t.get("notables") or []
        if notables:
            n = notables[0]
            if isinstance(n, dict):
                return n.get("name") or "A Founder"
            return str(n)
        return "Founder of " + (self.t.get("name") or "this town")

    def _grave_texts(self):
        r = random.Random(hash64(self.seed, "graves", self.t["id"]))
        fams = self.t.get("families") or [N.surname(r, self.culture)]
        py = 2020
        out = []
        for i in range(60):
            born = py - r.randint(30, 400)
            died = born + r.randint(1, 95)
            if died > py:
                died = py - r.randint(0, 5)
            out.append("%s %s\n%d - %d" % (N.given_name(r, self.culture, r.choice("FM")), r.choice(fams), born, died))
        return out


def town_gen(town):
    """Generation version a town was made with (worlds from before version 2 carry none)."""
    try:
        return int(town.get("gen", 1) or 1)
    except (TypeError, ValueError):
        return 1


def plan_town(town, seed):
    if town_gen(town) < 2:
        # an old world: its towns must be planned exactly as they were when it was made (see sentient/legacy)
        from ..legacy.city_engine_v1 import plan_town as plan_v1
        return plan_v1(town, seed)
    return TownPlanner(town, seed).plan()


def plot_blueprint(plot):
    """Build the blueprint for a plot spec (house engine or megastructure), by the generation it was made in."""
    spec = plot.get("spec")
    if not spec:
        return None
    if int(spec.get("gen", 1) or 1) < 2:
        from ..legacy.city_engine_v1 import plot_blueprint as bp_v1
        return bp_v1(plot)
    from .house_engine import build_house
    from .mega import build_mega, MEGA_KINDS
    kind = spec["kind"]
    if kind in MEGA_KINDS:
        return build_mega(spec)
    return build_house(spec)


def plot_origin(plot, bp):
    """World origin (ox, oz) of the blueprint so its rotated footprint fills the plot rectangle."""
    return plot["x0"], plot["z0"]
