"""Chunk generator, generation version 1 (worlds made before version 2; see sentient/legacy).

Never change what this produces for a seed: old saves regenerate their untouched chunks with it.  New
worlds use sentient.world.terrain2; sentient.world.gen picks the generator by the map's version.

Pure function of (seed, world-map features, town records, dynamic town
overrides) so it can run in worker processes.  Produces terrain columns with
strata, caves (worms + deep caverns of 'the depths'), ore veins, trees that
span chunk borders, biome vegetation with breedable wild flowers, snow and
ice, roads and bridges, whole towns (streets, lamps, every building stamped
from its blueprint, construction progress respected) and wilderness
structures (crypts of the dead, bandit camps, ancient ruins, shrines).
"""
import math
import random
from collections import OrderedDict

from ..core.rng import hash64, hash01, hash32, clamp
from ..core.noise import Perlin
from . import blocks as B
from .chunk import Chunk, CS, H
from .worldmap import WorldMap, BIOMES, SEA, WATER
from ..build.blueprint import rotate_xz, rotate_meta, substituted
from ..build.city_engine import plan_town, plot_blueprint

b = B.bid
AIR = 0
BEDROCK, STONE, DEEPSLATE = b("bedrock"), b("stone"), b("deepslate")
DIRT, GRASS, COARSE, PODZOL = b("dirt"), b("grass"), b("coarse_dirt"), b("podzol")
SAND, RED_SAND, SANDSTONE, GRAVEL, CLAY = b("sand"), b("red_sand"), b("sandstone"), b("gravel"), b("clay")
SNOW_BLOCK, SNOW_LAYER, ICE, PACKED_ICE = b("snow_block"), b("snow_layer"), b("ice"), b("packed_ice")
WATER_B, LAVA = b("water"), b("lava")
MUD, PEAT, ASH, CRACKED, MOSS, MYCELIUM = b("mud"), b("peat"), b("ash"), b("cracked_earth"), b("moss_block"), b("mycelium")
GRANITE, MARBLE, LIMESTONE, BASALT, OBSIDIAN = b("granite"), b("marble"), b("limestone"), b("basalt"), b("obsidian")
TERRACOTTA, DRY_GRASS, SCRAP, SLAG = b("terracotta"), b("dry_grass"), b("scrap_heap"), b("slag")
TALL_GRASS, FERN, DEAD_BUSH, FLOWER = b("tall_grass"), b("fern"), b("dead_bush"), b("flower")
MUSH_R, MUSH_B, GLOW_MUSH = b("mushroom_red"), b("mushroom_brown"), b("glow_mushroom")
SUGARCANE, REEDS, LILY, BERRY, CACTUS, VINE = b("sugarcane"), b("reeds"), b("lily_pad"), b("berry_bush"), b("cactus"), b("vine")
PUMPKIN, MELON, CRYSTAL, BONE = b("pumpkin"), b("melon"), b("crystal"), b("bone_block")
STREET_LAMP, LANTERN, WELL, FENCE_OAK = b("street_lamp"), b("lantern"), b("well"), b("fence_oak")
ORES = {
    "coal": (b("coal_ore"), 18, 96, 9, 10), "iron": (b("iron_ore"), 6, 64, 7, 8), "copper": (b("copper_ore"), 16, 72, 6, 8),
    "tin": (b("tin_ore"), 16, 60, 5, 6), "gold": (b("gold_ore"), 4, 32, 2, 6), "silver": (b("silver_ore"), 4, 40, 2, 6),
    "gem": (b("gem_ore"), 2, 20, 1, 4), "saltpeter": (b("saltpeter_ore"), 24, 70, 2, 6), "sulfur": (b("sulfur_ore"), 4, 26, 2, 6),
}
REPLACEABLE_STONE = {STONE, DEEPSLATE, GRANITE, MARBLE, LIMESTONE, BASALT, SANDSTONE, DIRT, GRAVEL}
SOFT = {AIR, TALL_GRASS, FERN, DEAD_BUSH, FLOWER, MUSH_R, MUSH_B, SNOW_LAYER, VINE}

BI = {name: i for i, name in enumerate(BIOMES)}

# per biome: (surface, subsurface, soil depth, tree chance, tree kinds, ground cover table)
BIOME_SURF = {
    "ocean": (SAND, SAND, 3), "deep_ocean": (GRAVEL, GRAVEL, 3), "beach": (SAND, SAND, 4), "river": (SAND, GRAVEL, 3),
    "plains": (GRASS, DIRT, 3), "meadow": (GRASS, DIRT, 3), "forest": (GRASS, DIRT, 3), "birch_forest": (GRASS, DIRT, 3),
    "dark_forest": (GRASS, DIRT, 4), "taiga": (PODZOL, DIRT, 3), "tundra": (GRASS, DIRT, 2), "snowy_peaks": (SNOW_BLOCK, STONE, 2),
    "mountains": (STONE, STONE, 1), "desert": (SAND, SAND, 5), "savanna": (GRASS, DIRT, 3), "jungle": (GRASS, DIRT, 4),
    "swamp": (GRASS, MUD, 3), "wasteland": (ASH, CRACKED, 3),
}
TREES = {
    "plains": (0.004, [("oak", 8), ("birch", 1)]), "meadow": (0.003, [("blossom", 3), ("oak", 2)]),
    "forest": (0.055, [("oak", 7), ("birch", 2), ("autumn", 2)]), "birch_forest": (0.05, [("birch", 9), ("oak", 1)]),
    "dark_forest": (0.085, [("dark", 8), ("oak", 1)]), "taiga": (0.05, [("pine", 10)]), "tundra": (0.003, [("pine", 1)]),
    "mountains": (0.01, [("pine", 5), ("oak", 1)]), "savanna": (0.007, [("acacia", 6), ("oak", 1)]),
    "jungle": (0.09, [("jungle", 7), ("oak", 1)]), "swamp": (0.025, [("swamp", 5)]), "wasteland": (0.005, [("dead", 1)]),
    "desert": (0.0, []), "beach": (0.0, []), "ocean": (0.0, []), "deep_ocean": (0.0, []), "river": (0.0, []),
    "snowy_peaks": (0.0, []),
}
COVER = {
    "plains": [(TALL_GRASS, 0.22), (FLOWER, 0.03), (BERRY, 0.002)], "meadow": [(TALL_GRASS, 0.28), (FLOWER, 0.12)],
    "forest": [(TALL_GRASS, 0.12), (FERN, 0.04), (FLOWER, 0.01), (MUSH_B, 0.004), (BERRY, 0.008)],
    "birch_forest": [(TALL_GRASS, 0.18), (FLOWER, 0.03)], "dark_forest": [(FERN, 0.1), (MUSH_R, 0.015), (MUSH_B, 0.015)],
    "taiga": [(FERN, 0.1), (BERRY, 0.01), (TALL_GRASS, 0.04)], "tundra": [(DEAD_BUSH, 0.006)],
    "mountains": [(TALL_GRASS, 0.04)], "desert": [(DEAD_BUSH, 0.008), (CACTUS, 0.005)],
    "savanna": [(TALL_GRASS, 0.32), (DEAD_BUSH, 0.004)], "jungle": [(TALL_GRASS, 0.2), (FERN, 0.18), (MELON, 0.002), (FLOWER, 0.01)],
    "swamp": [(TALL_GRASS, 0.12), (MUSH_B, 0.01), (REEDS, 0.03)], "wasteland": [(DEAD_BUSH, 0.02), (SCRAP, 0.002)],
    "beach": [], "ocean": [], "deep_ocean": [], "river": [], "snowy_peaks": [],
}
COLD = {"tundra", "snowy_peaks"}
FAUNA = {
    "plains": ["deer", "rabbit", "horse", "boar"], "meadow": ["rabbit", "deer", "bee"], "forest": ["deer", "boar", "wolf", "fox"],
    "birch_forest": ["deer", "rabbit", "fox"], "dark_forest": ["wolf", "bear", "spider"], "taiga": ["wolf", "fox", "bear", "deer"],
    "tundra": ["wolf", "polar_bear"], "mountains": ["goat", "wolf"], "desert": ["scorpion", "camel", "vulture"],
    "savanna": ["boar", "horse", "lion"], "jungle": ["parrot", "jaguar", "frog"], "swamp": ["frog", "crocodile"],
    "wasteland": ["rad_hound", "scavenger_rat"], "beach": ["crab"], "river": ["fish"], "ocean": ["fish"], "deep_ocean": ["fish"],
    "snowy_peaks": ["goat"],
}


class GenContext:
    """Per-process generator state (world map, towns, caches)."""

    def __init__(self, seed, wm_features, towns):
        self.seed = int(seed)
        self.wm = WorldMap.from_features(wm_features) if isinstance(wm_features, dict) else wm_features
        self.towns = towns
        self.town_by_id = {t["id"]: t for t in towns}
        self.plans = OrderedDict()
        self.bps = OrderedDict()
        self.worms = OrderedDict()
        self.overrides = {}
        self.geo = Perlin(hash64(seed, "geology"))
        self.n_snow = Perlin(hash64(seed, "snowdrift"))
        self.wild = OrderedDict()

    # -- towns -----------------------------------------------------------
    def plan(self, tid):
        p = self.plans.get(tid)
        if p is None:
            p = plan_town(self.town_by_id[tid], self.seed)
            self._index_plan(p)
            self.plans[tid] = p
            if len(self.plans) > 24:
                self.plans.popitem(last=False)
        else:
            self.plans.move_to_end(tid)
        return p

    def _index_plan(self, p):
        for i, pl in enumerate(p["plots"]):
            pl["key"] = "%s:%d" % (p["id"], i)

    def blueprint(self, key, plot):
        spec = plot.get("spec") or {}
        key = (key, spec.get("seed"), spec.get("kind"), spec.get("variant"), bool(spec.get("ruined")), plot.get("x0"), plot.get("z0"),
               plot.get("rot"), spec.get("gen", 1))
        bp = self.bps.get(key)
        if bp is None:
            bp = plot_blueprint(plot)
            if bp is not None:
                xs = [k[0] for k in bp.blocks] or [0]
                zs = [k[2] for k in bp.blocks] or [0]
                ys = [k[1] for k in bp.blocks] or [0]
                pts = [rotate_xz(x, z, bp.w, bp.d, plot["rot"]) for x in (min(xs), max(xs)) for z in (min(zs), max(zs))]
                bp.meta["wbox"] = (plot["x0"] + min(p[0] for p in pts), min(ys), plot["z0"] + min(p[1] for p in pts),
                                   plot["x0"] + max(p[0] for p in pts), max(ys), plot["z0"] + max(p[1] for p in pts))
            self.bps[key] = bp
            if len(self.bps) > 600:
                self.bps.popitem(last=False)
        else:
            self.bps.move_to_end(key)
        return bp


def town_plot_list(ctx, tid):
    """Base plan plots merged with dynamic overrides (new buildings, progress, demolition)."""
    p = ctx.plan(tid)
    plots = list(p["plots"])
    ov = ctx.overrides.get(tid)
    if ov:
        byk = {pl["key"]: pl for pl in plots}
        for key, change in ov.items():
            if change.get("new"):
                np_ = dict(change["plot"])
                np_["key"] = key
                plots.append(np_)
            elif key in byk:
                np_ = dict(byk[key])
                np_.update({k: v for k, v in change.items() if k != "plot"})
                plots[plots.index(byk[key])] = np_
    return p, plots


# ---------------------------------------------------------------------------
def _tree_blocks(kind, rng, h):
    """Yield (dx, dy, dz, block, meta) relative to the trunk base (dy = 0 is the first log above ground)."""
    out = []
    if kind in ("oak", "blossom", "autumn", "swamp"):
        log = B.LOG["oak"] if kind != "swamp" else B.LOG["dark"]
        leaf = {"oak": B.LEAVES["oak"], "blossom": B.LEAVES["blossom"], "autumn": B.LEAVES["autumn"], "swamp": B.LEAVES["oak"]}[kind]
        t = rng.randint(4, 6)
        for y in range(t):
            out.append((0, y, 0, log, 0))
        for y in range(t - 3, t + 1):
            r = 2 if y < t - 1 else 1
            for dx in range(-r, r + 1):
                for dz in range(-r, r + 1):
                    if dx == 0 and dz == 0 and y < t:
                        continue
                    if abs(dx) == r and abs(dz) == r and (rng.random() < 0.6 or y >= t - 1):
                        continue
                    out.append((dx, y, dz, leaf, 0))
        if kind == "swamp":
            for dx, dz in ((2, 0), (-2, 0), (0, 2), (0, -2)):
                for k in range(rng.randint(1, 3)):
                    out.append((dx, t - 3 - k - 1, dz, VINE, 0))
    elif kind == "birch":
        t = rng.randint(5, 7)
        for y in range(t):
            out.append((0, y, 0, B.LOG["birch"], 0))
        for y in range(t - 3, t + 1):
            r = 1 if y >= t - 1 else 2
            for dx in range(-r, r + 1):
                for dz in range(-r, r + 1):
                    if (dx, dz) == (0, 0) and y < t:
                        continue
                    if abs(dx) + abs(dz) > r + (1 if y < t - 1 else 0):
                        continue
                    out.append((dx, y, dz, B.LEAVES["birch"], 0))
    elif kind == "pine":
        t = rng.randint(7, 11)
        for y in range(t):
            out.append((0, y, 0, B.LOG["pine"], 0))
        r = 2
        for y in range(2, t + 2):
            rr = max(0, 2 - ((y - 2) * 3) // max(1, t - 1))
            if (t - y) % 2 == 1 and rr > 0:
                rr -= 1
            for dx in range(-rr, rr + 1):
                for dz in range(-rr, rr + 1):
                    if (dx, dz) == (0, 0) and y < t:
                        continue
                    if abs(dx) + abs(dz) > rr + 1:
                        continue
                    out.append((dx, y, dz, B.LEAVES["pine"], 0))
        out.append((0, t + 1, 0, B.LEAVES["pine"], 0))
    elif kind == "jungle":
        t = rng.randint(9, 15)
        for y in range(t):
            out.append((0, y, 0, B.LOG["jungle"], 0))
        for y in range(t - 2, t + 2):
            r = 3 if y < t else 2
            for dx in range(-r, r + 1):
                for dz in range(-r, r + 1):
                    if dx * dx + dz * dz > r * r + 1:
                        continue
                    if (dx, dz) == (0, 0) and y < t:
                        continue
                    out.append((dx, y, dz, B.LEAVES["jungle"], 0))
        for (dx, dz) in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            for k in range(rng.randint(2, 6)):
                out.append((dx, t - 3 - k, dz, VINE, 0))
    elif kind == "acacia":
        t = rng.randint(4, 6)
        bx, bz = rng.choice(((1, 0), (-1, 0), (0, 1), (0, -1)))
        for y in range(t):
            sx = bx if y >= t - 2 else 0
            sz = bz if y >= t - 2 else 0
            out.append((sx, y, sz, B.LOG["acacia"], 0))
        cx, cz = bx, bz
        for dx in range(-3, 4):
            for dz in range(-3, 4):
                if abs(dx) + abs(dz) <= 4:
                    out.append((cx + dx, t, cz + dz, B.LEAVES["acacia"], 0))
        for dx in range(-1, 2):
            for dz in range(-1, 2):
                out.append((cx + dx, t + 1, cz + dz, B.LEAVES["acacia"], 0))
    elif kind == "dark":
        t = rng.randint(5, 8)
        for y in range(t):
            out.append((0, y, 0, B.LOG["dark"], 0))
        for y in range(t - 3, t + 2):
            r = 3 if y < t else 2
            for dx in range(-r, r + 1):
                for dz in range(-r, r + 1):
                    if dx * dx + dz * dz > r * r:
                        continue
                    if (dx, dz) == (0, 0) and y < t:
                        continue
                    out.append((dx, y, dz, B.LEAVES["dark"], 0))
    elif kind == "dead":
        t = rng.randint(3, 6)
        for y in range(t):
            out.append((0, y, 0, B.LOG["dead"], 0))
        dx, dz = rng.choice(((1, 0), (-1, 0), (0, 1), (0, -1)))
        out.append((dx, t - 2, dz, B.LOG["dead"], 1 if dx else 2))
    return out


TREE_REACH = 3


def _choose(rng, table):
    tot = sum(w for _, w in table)
    r = rng.random() * tot
    for k, w in table:
        r -= w
        if r <= 0:
            return k
    return table[-1][0]


# ---------------------------------------------------------------------------
def _region_worms(ctx, rx, rz):
    key = (rx, rz)
    w = ctx.worms.get(key)
    if w is not None:
        ctx.worms.move_to_end(key)
        return w
    rng = random.Random(hash64(ctx.seed, "worms", rx, rz))
    worms = []
    for k in range(rng.randint(1, 3)):
        x = rx * 96 + rng.random() * 96
        z = rz * 96 + rng.random() * 96
        y = rng.uniform(10, 58)
        yaw = rng.random() * math.tau
        pitch = rng.uniform(-0.3, 0.3)
        n = rng.randint(40, 110)
        rad = rng.uniform(1.4, 2.6)
        pts = []
        for i in range(n):
            pts.append((x, y, z, rad))
            yaw += rng.uniform(-0.35, 0.35)
            pitch = clamp(pitch + rng.uniform(-0.12, 0.12), -0.55, 0.55) * 0.97
            x += math.cos(yaw) * math.cos(pitch) * 1.3
            z += math.sin(yaw) * math.cos(pitch) * 1.3
            y += math.sin(pitch) * 1.3
            if y < 6:
                y, pitch = 6, abs(pitch)
            rad = clamp(rad + rng.uniform(-0.15, 0.15), 1.1, 3.4)
        worms.append(("worm", pts))
    # a great cavern of the depths in some regions
    if rng.random() < 0.18:
        cx = rx * 96 + rng.uniform(24, 72)
        cz = rz * 96 + rng.uniform(24, 72)
        cy = rng.uniform(16, 26)
        worms.append(("cavern", (cx, cy, cz, rng.uniform(12, 20), rng.uniform(6, 9), rng.uniform(12, 20))))
    ctx.worms[key] = worms
    if len(ctx.worms) > 400:
        ctx.worms.popitem(last=False)
    return worms


def _wild_structures(ctx, rx, rz):
    """Wilderness structures in a 256-block region: crypts, bandit camps, ancient ruins, shrines, watchtowers."""
    key = (rx, rz)
    s = ctx.wild.get(key)
    if s is not None:
        return s
    rng = random.Random(hash64(ctx.seed, "wild", rx, rz))
    wm = ctx.wm
    out = []
    for k in range(4):
        x = rx * 256 + rng.randint(24, 232)
        z = rz * 256 + rng.randint(24, 232)
        if not (32 < x < wm.size - 32 and 32 < z < wm.size - 32):
            continue
        h, biome, info = wm.column(x, z)
        bname = BIOMES[biome]
        if h <= WATER + 1 or bname in ("ocean", "deep_ocean", "river", "beach"):
            continue
        if info and (info.get("site") is not None or info.get("road") is not None or info.get("water") is not None):
            continue
        near_town = False
        for t in ctx.towns:
            if (t["x"] - x) ** 2 + (t["z"] - z) ** 2 < (t["r"] * 1.6 + 30) ** 2:
                near_town = True
                break
        if near_town:
            continue
        # flat enough: corners within 3 blocks
        hs = [wm.column(x + dx, z + dz)[0] for dx in (-6, 6) for dz in (-6, 6)]
        if max(hs) - min(hs) > 3:
            continue
        roll = rng.random()
        if bname == "wasteland" or (roll < 0.25 and bname in ("savanna", "desert", "plains", "mountains")):
            kind = "camp"
        elif roll < 0.5:
            kind = "crypt"
        elif roll < 0.75:
            kind = "ruin"
        elif roll < 0.9:
            kind = "shrine"
        else:
            kind = "tower"
        y = min(hs + [h])
        out.append({"kind": kind, "x": x, "y": y, "z": z, "rot": rng.randint(0, 3), "seed": rng.randint(0, 10 ** 9),
                    "biome": bname, "id": "w%d_%d_%d" % (rx, rz, k)})
    ctx.wild[key] = out
    if len(ctx.wild) > 200:
        ctx.wild.popitem(last=False)
    return out


def _wild_blueprint(ctx, st):
    key = ("wild", st["id"])
    bp = ctx.bps.get(key)
    if bp is not None:
        return bp
    # wilderness structures are part of the version-1 world itself: always the frozen version-1 builders
    from ..legacy.mega_v1 import build_mega
    from ..legacy.house_engine_v1 import build_house
    kind = st["kind"]
    cult = {"desert": "sun", "savanna": "sun", "jungle": "verdant", "swamp": "verdant", "taiga": "frost", "tundra": "frost",
            "mountains": "stone", "snowy_peaks": "stone", "wasteland": "ashen"}.get(st["biome"], "hearth")
    if kind == "camp":
        bp = build_mega({"kind": "camp", "culture": "ashen", "tier": 0, "w": 17, "d": 17, "seed": st["seed"]})
    elif kind == "crypt":
        bp = build_mega({"kind": "crypt", "culture": cult, "tier": 1, "w": 7, "d": 7, "seed": st["seed"]})
    elif kind == "ruin":
        bp = build_house({"kind": "house", "culture": cult, "tier": 2, "w": 9, "d": 8, "seed": st["seed"], "ruined": True,
                          "residents": 0})
    elif kind == "shrine":
        bp = build_mega({"kind": "shrine", "culture": cult, "tier": 1, "w": 9, "d": 9, "seed": st["seed"]})
    else:
        bp = build_mega({"kind": "watchtower", "culture": cult, "tier": 1, "w": 7, "d": 7, "seed": st["seed"]})
    ctx.bps[key] = bp
    return bp


# ---------------------------------------------------------------------------
def generate(ctx, cx, cz):
    wm = ctx.wm
    seed = ctx.seed
    ch = Chunk(cx, cz)
    x0, z0 = cx * CS, cz * CS
    # 1) columns (with a border for trees)
    cols = {}
    R = TREE_REACH
    for lx in range(-R, CS + R):
        for lz in range(-R, CS + R):
            x, z = x0 + lx, z0 + lz
            cols[(lx, lz)] = wm.column(x, z)
    surf_y = [[0] * CS for _ in range(CS)]
    biome_n = [[None] * CS for _ in range(CS)]
    water_lv = [[None] * CS for _ in range(CS)]
    town_col = [[None] * CS for _ in range(CS)]
    for lx in range(CS):
        for lz in range(CS):
            h, biome, info = cols[(lx, lz)]
            x, z = x0 + lx, z0 + lz
            bname = BIOMES[biome]
            biome_n[lx][lz] = bname
            surf, sub, depth = BIOME_SURF.get(bname, (GRASS, DIRT, 3))
            wl = None
            if info and info.get("water") is not None:
                wl = int(info["water"])
            elif h < WATER:
                wl = WATER
            if info and info.get("site") is not None and info.get("site_k", 1) < 0.02:
                town_col[lx][lz] = info["site"]
            # geology: granite / marble / limestone / basalt patches
            g = ctx.geo.noise2(x / 96.0, z / 96.0)
            if g > 0.45:
                rock = GRANITE
            elif g < -0.5:
                rock = LIMESTONE if bname not in ("wasteland",) else BASALT
            elif bname == "wasteland" and g > 0.2:
                rock = BASALT
            else:
                rock = STONE
            if bname == "mountains" and h > 92:
                surf, sub, depth = (GRAVEL if hash01(seed, x, z, "mg") < 0.3 else STONE), STONE, 1
            elif bname == "mountains" and h < 78:
                surf, sub, depth = GRASS, DIRT, 2
            if bname in ("taiga", "dark_forest") and hash01(seed, x, z, "pod") < 0.45:
                surf = GRASS if bname == "taiga" else PODZOL
            if bname == "savanna" and hash01(seed, x, z, "cd") < 0.15:
                surf = COARSE
            if bname == "swamp" and hash01(seed, x, z, "mud") < 0.25:
                surf = MUD
            if bname == "wasteland" and hash01(seed, x, z, "ash") < 0.4:
                surf = CRACKED
            if wl is not None and h < wl:
                # underwater floor
                if bname in ("river",) or (info and info.get("water") is not None):
                    surf = SAND if hash01(seed, x, z, "rb") < 0.6 else (GRAVEL if hash01(seed, x, z, "rb2") < 0.7 else CLAY)
                    sub = GRAVEL
                elif bname == "deep_ocean":
                    surf, sub = GRAVEL, GRAVEL
                else:
                    surf, sub = SAND, SAND
            dsl = 14 + int(hash01(seed, x, z, "dsl") * 4)
            ch.fill_column(lx, lz, 0, 0, BEDROCK)
            if hash01(seed, x, z, "bd") < 0.5:
                ch.fill_column(lx, lz, 1, 1, BEDROCK)
            else:
                ch.fill_column(lx, lz, 1, 1, DEEPSLATE)
            top_rock = h - depth
            ch.fill_column(lx, lz, 2, min(dsl, top_rock), DEEPSLATE)
            if top_rock > dsl:
                ch.fill_column(lx, lz, dsl + 1, top_rock, rock)
            if bname in ("desert",) and wl is None:
                ch.fill_column(lx, lz, max(2, top_rock - 3), top_rock, SANDSTONE)
            if bname == "beach":
                ch.fill_column(lx, lz, max(2, top_rock - 2), top_rock, SANDSTONE)
            ch.fill_column(lx, lz, top_rock + 1, h - 1, sub)
            ch.fill_column(lx, lz, h, h, surf)
            if wl is not None and wl > h:
                ch.fill_column(lx, lz, h + 1, wl, WATER_B)
                if bname in COLD or (bname == "taiga" and wl > 60):
                    ch.fill_column(lx, lz, wl, wl, ICE)
            elif bname in COLD and surf != STONE and h > SEA:
                ch.set(lx, h + 1, lz, SNOW_LAYER, 0 if bname == "tundra" else 1)
            elif bname in ("taiga", "mountains") and h > 86 and surf in (GRASS, PODZOL, STONE, GRAVEL):
                ch.set(lx, h + 1, lz, SNOW_LAYER, 0)
            # roads and bridges (towns paint their own streets)
            if info and info.get("road") is not None and town_col[lx][lz] is None:
                rd = wm.roads[info["road"]]
                mat = {"asphalt": b("asphalt"), "cobble_road": b("cobble_road"), "gravel": GRAVEL, "path": b("path")}.get(rd.get("mat"), b("path"))
                if info.get("bridge") is not None:
                    by = info["bridge"]
                    ch.set(lx, by, lz, B.PLANKS["oak"] if mat != b("asphalt") else B.CONCRETE["gray"])
                    for yy in range(by + 1, by + 4):
                        ch.set(lx, yy, lz, AIR)
                else:
                    ch.set(lx, h, lz, mat)
                    for yy in range(h + 1, h + 4):
                        if ch.get(lx, yy, lz) in (SNOW_LAYER,):
                            ch.set(lx, yy, lz, AIR)
            surf_y[lx][lz] = h
            water_lv[lx][lz] = wl
    # 2) caves
    _carve_caves(ctx, ch, x0, z0, surf_y, water_lv, town_col)
    # 3) ores
    _ores(ctx, ch, cx, cz, biome_n)
    # 4) vegetation and trees
    _vegetation(ctx, ch, x0, z0, cols, surf_y, water_lv, biome_n, town_col)
    # 5) towns
    _towns(ctx, ch, x0, z0)
    # 6) wild structures
    _wild(ctx, ch, x0, z0)
    # 7) creatures
    _spawns(ctx, ch, x0, z0, surf_y, water_lv, biome_n, town_col)
    ch.recompute_heightmap()
    ch.generated = True
    ch.dirty = False
    return ch


def _carve_caves(ctx, ch, x0, z0, surf_y, water_lv, town_col):
    rx0, rz0 = (x0 - 140) // 96, (z0 - 140) // 96
    rx1, rz1 = (x0 + CS + 140) // 96, (z0 + CS + 140) // 96
    x1, z1 = x0 + CS - 1, z0 + CS - 1
    ids = ch.ids
    for rx in range(rx0, rx1 + 1):
        for rz in range(rz0, rz1 + 1):
            for kind, data in _region_worms(ctx, rx, rz):
                if kind == "worm":
                    for (px, py, pz, rad) in data:
                        r = rad + 0.5
                        if px + r < x0 or px - r > x1 or pz + r < z0 or pz - r > z1:
                            continue
                        _carve_sphere(ch, x0, z0, px, py, pz, rad, rad, rad, surf_y, water_lv, town_col)
                else:
                    cx_, cy_, cz_, rxx, ryy, rzz = data
                    if cx_ + rxx < x0 or cx_ - rxx > x1 or cz_ + rzz < z0 or cz_ - rzz > z1:
                        continue
                    _carve_sphere(ch, x0, z0, cx_, cy_, cz_, rxx, ryy, rzz, surf_y, water_lv, town_col, cavern=True,
                                  seed=ctx.seed)


def _carve_sphere(ch, x0, z0, px, py, pz, rx, ry, rz, surf_y, water_lv, town_col, cavern=False, seed=0):
    lx0 = max(0, int(math.floor(px - rx)) - x0)
    lx1 = min(CS - 1, int(math.ceil(px + rx)) - x0)
    lz0 = max(0, int(math.floor(pz - rz)) - z0)
    lz1 = min(CS - 1, int(math.ceil(pz + rz)) - z0)
    y0 = max(2, int(math.floor(py - ry)))
    y1 = min(H - 2, int(math.ceil(py + ry)))
    ids = ch.ids
    meta = ch.meta
    for lx in range(lx0, lx1 + 1):
        dx = (lx + x0 + 0.5 - px) / rx
        for lz in range(lz0, lz1 + 1):
            dz = (lz + z0 + 0.5 - pz) / rz
            dd = dx * dx + dz * dz
            if dd > 1.0:
                continue
            sy = surf_y[lx][lz]
            wl = water_lv[lx][lz]
            top = sy - 1
            if wl is not None:
                top = sy - 4  # never breach the sea or a river bed
            if town_col[lx][lz] is not None:
                top = min(top, sy - 8)  # keep town foundations solid
            base = ((lx << 4) | lz) * H
            for y in range(y0, min(y1, top) + 1):
                dy = (y + 0.5 - py) / ry
                if dd + dy * dy > 1.0:
                    continue
                i = base + y
                cur = ids[i]
                if cur == BEDROCK or cur == WATER_B:
                    continue
                if y <= 9:
                    ids[i] = LAVA
                    meta[i] = 0
                else:
                    ids[i] = AIR
                    meta[i] = 0
            if cavern:
                # decorate the cavern floor of the depths
                fy = None
                for y in range(y0, min(y1, top) + 1):
                    if ids[base + y] == AIR and ids[base + y - 1] not in (AIR, LAVA):
                        fy = y
                        break
                if fy is not None:
                    hv = hash01(seed, lx + x0, lz + z0, "cav")
                    if hv < 0.06:
                        ids[base + fy] = GLOW_MUSH
                    elif hv < 0.08:
                        ids[base + fy] = CRYSTAL
                    elif hv < 0.085:
                        ids[base + fy - 1] = BONE


def _ores(ctx, ch, cx, cz, biome_n):
    rng = random.Random(hash64(ctx.seed, "ores", cx, cz))
    ids = ch.ids
    bname = biome_n[8][8]
    mult = 1.6 if bname in ("mountains", "snowy_peaks") else 1.0
    for name, (oid, ylo, yhi, count, size) in ORES.items():
        n = count * mult
        if name == "saltpeter" and bname not in ("desert", "wasteland", "savanna"):
            n *= 0.25
        if name == "gem" and bname not in ("mountains", "snowy_peaks", "jungle"):
            n *= 0.4
        k = int(n) + (1 if rng.random() < (n - int(n)) else 0)
        for _ in range(k):
            x = rng.randint(1, CS - 2)
            z = rng.randint(1, CS - 2)
            y = rng.randint(ylo, yhi)
            for _ in range(rng.randint(max(1, size // 2), size)):
                if 0 <= x < CS and 0 <= z < CS and 2 <= y < H:
                    i = ((x << 4) | z) * H + y
                    if ids[i] in REPLACEABLE_STONE and ids[i] not in (DIRT, GRAVEL):
                        ids[i] = oid
                x += rng.randint(-1, 1)
                y += rng.randint(-1, 1)
                z += rng.randint(-1, 1)


def _vegetation(ctx, ch, x0, z0, cols, surf_y, water_lv, biome_n, town_col):
    seed = ctx.seed
    # trees from origins in the chunk and its border
    for lx in range(-TREE_REACH, CS + TREE_REACH):
        for lz in range(-TREE_REACH, CS + TREE_REACH):
            h, biome, info = cols[(lx, lz)]
            bname = BIOMES[biome]
            chance, table = TREES.get(bname, (0, []))
            if chance <= 0:
                continue
            x, z = x0 + lx, z0 + lz
            if hash01(seed, x, z, "tree") >= chance:
                continue
            if info and (info.get("site") is not None or info.get("road") is not None or info.get("water") is not None):
                continue
            if h < WATER + 1:
                continue
            rng = random.Random(hash64(seed, "treeshape", x, z))
            kind = _choose(rng, table)
            if bname == "forest" and kind == "autumn" and hash01(seed, x // 64, z // 64, "autumn") < 0.5:
                kind = "oak"
            for (dx, dy, dz, blk, meta) in _tree_blocks(kind, rng, h):
                tx, tz = lx + dx, lz + dz
                if 0 <= tx < CS and 0 <= tz < CS:
                    ty = h + 1 + dy
                    if ty >= H:
                        continue
                    cur = ch.get(tx, ty, tz)
                    if B.SHAPE[blk] == "cube" and blk in B.LOG.values():
                        if cur in SOFT or cur in B.LEAVES.values():
                            ch.set(tx, ty, tz, blk, meta)
                    elif cur in SOFT and cur != VINE:
                        ch.set(tx, ty, tz, blk, meta)
                    elif blk == VINE and cur == AIR:
                        ch.set(tx, ty, tz, blk, meta)
            # the ground under a trunk becomes dirt
            if 0 <= lx < CS and 0 <= lz < CS and ch.get(lx, h, lz) == GRASS:
                ch.set(lx, h, lz, DIRT)
    # ground cover
    for lx in range(CS):
        for lz in range(CS):
            h = surf_y[lx][lz]
            bname = biome_n[lx][lz]
            x, z = x0 + lx, z0 + lz
            if town_col[lx][lz] is not None:
                continue
            wl = water_lv[lx][lz]
            ground = ch.get(lx, h, lz)
            above = ch.get(lx, h + 1, lz)
            if wl is not None:
                if wl > h and bname == "swamp" and wl - h <= 1 and hash01(seed, x, z, "lily") < 0.08:
                    ch.set(lx, wl + 1, lz, LILY)
                continue
            if above not in (AIR, SNOW_LAYER):
                continue
            if ground not in (GRASS, DIRT, SAND, PODZOL, COARSE, MUD, ASH, CRACKED, SNOW_BLOCK):
                continue
            # by the water: sugarcane and reeds
            near_water = False
            for (dx, dz) in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                c = cols.get((lx + dx, lz + dz))
                if c and c[2] and c[2].get("water") is not None or (c and c[0] < WATER and BIOMES[c[1]] in ("ocean", "beach")):
                    near_water = True
                    break
            if near_water and ground in (GRASS, SAND, DIRT) and hash01(seed, x, z, "cane") < 0.18:
                hgt = 1 + int(hash01(seed, x, z, "caneh") * 3)
                for k in range(hgt):
                    ch.set(lx, h + 1 + k, lz, SUGARCANE if ground != SAND or k else SUGARCANE)
                continue
            r = hash01(seed, x, z, "cover")
            acc = 0.0
            for blk, p in COVER.get(bname, []):
                acc += p
                if r < acc:
                    if blk == CACTUS:
                        if ground == SAND:
                            for k in range(1 + int(hash01(seed, x, z, "cact") * 3)):
                                ch.set(lx, h + 1 + k, lz, CACTUS)
                    elif blk in (MELON, SCRAP):
                        ch.set(lx, h + 1, lz, blk)
                    elif blk == FLOWER:
                        if ground in (GRASS, DIRT, PODZOL):
                            # wild flower variety: colour index from local genetics (patches share hues)
                            hue = int(hash01(seed, x // 7, z // 7, "fhue") * 48)
                            var = int(hash01(seed, x, z, "fvar") * 4)
                            ch.set(lx, h + 1, lz, FLOWER, (hue + var * 3) % 64)
                    elif blk in (TALL_GRASS, FERN, DEAD_BUSH, MUSH_R, MUSH_B, BERRY, REEDS):
                        if ground in (GRASS, DIRT, PODZOL, COARSE, MUD, SAND, ASH, CRACKED) and \
                                (blk != DEAD_BUSH or ground in (SAND, COARSE, ASH, CRACKED, GRASS, DIRT)):
                            if above == SNOW_LAYER:
                                break
                            ch.set(lx, h + 1, lz, blk)
                    break


def _towns(ctx, ch, x0, z0):
    x1, z1 = x0 + CS - 1, z0 + CS - 1
    for t in ctx.towns:
        R = t["r"] * 1.12 + 40
        if t["x"] + R < x0 or t["x"] - R > x1 or t["z"] + R < z0 or t["z"] - R > z1:
            continue
        plan, plots = town_plot_list(ctx, t["id"])
        y = plan["y"]
        streets = plan["streets"]
        # streets
        for lx in range(CS):
            for lz in range(CS):
                mat = streets.get((x0 + lx, z0 + lz))
                if mat is None:
                    continue
                ch.set(lx, y, lz, mat)
                for yy in range(y + 1, y + 5):
                    cur = ch.get(lx, yy, lz)
                    if cur != AIR and (B.REPLACEABLE[cur] or cur in B.LEAVES.values() or cur in B.LOG.values()):
                        ch.set(lx, yy, lz, AIR)
                # fill a cave or hollow below the street
                for yy in range(y - 1, y - 4, -1):
                    if ch.get(lx, yy, lz) in (AIR, WATER_B, LAVA):
                        ch.set(lx, yy, lz, DIRT)
        # buildings
        for pl in plots:
            if not pl.get("spec") or pl.get("demolished"):
                continue
            if pl["x0"] - 30 > x1 or pl["x1"] + 30 < x0 or pl["z0"] - 30 > z1 or pl["z1"] + 30 < z0:
                continue
            bp = ctx.blueprint(pl["key"], pl)
            if bp is None:
                continue
            wb = bp.meta["wbox"]
            if wb[0] > x1 or wb[3] < x0 or wb[2] > z1 or wb[5] < z0:
                continue
            progress = pl.get("progress")
            _stamp(ch, bp, pl["x0"], y, pl["z0"], pl["rot"], x0, z0, progress, owner_key=pl["key"], subst=pl.get("subst"),
                   order=pl.get("order"))
        # features
        for f in plan["features"]:
            fx, fz = f["x"] - x0, f["z"] - z0
            if not (0 <= fx < CS and 0 <= fz < CS):
                continue
            k = f["type"]
            if k == "street_lamp":
                ch.set(fx, y + 1, fz, STREET_LAMP)
                ch.set(fx, y + 2, fz, STREET_LAMP)
            elif k == "lantern_post":
                ch.set(fx, y + 1, fz, FENCE_OAK)
                ch.set(fx, y + 2, fz, FENCE_OAK)
                ch.set(fx, y + 3, fz, LANTERN)
            elif k == "well":
                ch.set(fx, y + 1, fz, WELL)


def _stamp(ch, bp, ox, oy, oz, rot, x0, z0, progress=None, owner_key=None, subst=None, order=None):
    """Write the part of a rotated blueprint that falls inside this chunk (a building under construction: as far as
    it has got - progress counting in its construction `order` - with the materials its builders substituted - subst
    {str(block): block}, a substitute's own substitute followed to the end)."""
    items = bp.ordered(order) if progress is not None else None
    if items is not None:
        items = items[:max(0, int(progress))]
        if subst:
            it = ((x, y, z, substituted(bid, subst), meta) for (x, y, z, bid, meta) in items)
        else:
            it = ((x, y, z, bid, meta) for (x, y, z, bid, meta) in items)
    else:
        it = ((x, y, z, v[0], v[1]) for (x, y, z), v in bp.blocks.items())
    w, d = bp.w, bp.d
    for (x, y, z, bid, meta) in it:
        rx, rz = rotate_xz(x, z, w, d, rot)
        lx = ox + rx - x0
        lz = oz + rz - z0
        if not (0 <= lx < CS and 0 <= lz < CS):
            continue
        wy = oy + y
        if not (1 <= wy < H):
            continue
        ch.set(lx, wy, lz, bid, rotate_meta(bid, meta, rot) if bid else 0)
    for (x, y, z), data in bp.tiles.items():
        rx, rz = rotate_xz(x, z, w, d, rot)
        lx = ox + rx - x0
        lz = oz + rz - z0
        if 0 <= lx < CS and 0 <= lz < CS and 1 <= oy + y < H:
            if ch.get(lx, oy + y, lz) != 0:
                td = dict(data)
                td["plot"] = owner_key
                ch.set_tile(lx, oy + y, lz, td)


def _wild(ctx, ch, x0, z0):
    x1, z1 = x0 + CS - 1, z0 + CS - 1
    for rx in range((x0 - 40) // 256, (x1 + 40) // 256 + 1):
        for rz in range((z0 - 40) // 256, (z1 + 40) // 256 + 1):
            for st in _wild_structures(ctx, rx, rz):
                if st["x"] + 40 < x0 or st["x"] - 40 > x1 or st["z"] + 40 < z0 or st["z"] - 40 > z1:
                    continue
                bp = _wild_blueprint(ctx, st)
                ox, oz = st["x"] - bp.w // 2, st["z"] - bp.d // 2
                # level the ground under the footprint so the structure sits cleanly in the landscape
                for x in range(ox - 1, ox + bp.w + 1):
                    for z in range(oz - 1, oz + bp.d + 1):
                        lx, lz = x - x0, z - z0
                        if 0 <= lx < CS and 0 <= lz < CS:
                            top = ch.heightmap[(lx << 4) | lz]
                            yy = st["y"]
                            for y in range(yy + 1, yy + 9):
                                cur = ch.get(lx, y, lz)
                                if cur != AIR and cur not in (WATER_B,):
                                    ch.set(lx, y, lz, AIR)
                            for y in range(yy - 4, yy + 1):
                                if ch.get(lx, y, lz) in (AIR, WATER_B, SNOW_LAYER) or B.REPLACEABLE[ch.get(lx, y, lz)]:
                                    ch.set(lx, y, lz, DIRT if y < yy else GRASS)
                _stamp(ch, bp, ox, st["y"], oz, st["rot"], x0, z0, owner_key=st["id"])
                if x0 <= st["x"] <= x1 and z0 <= st["z"] <= z1:
                    ch.structures.append(st["id"])
                    ch.spawns.append({"type": "structure", "kind": st["kind"], "x": st["x"], "y": st["y"] + 1, "z": st["z"],
                                      "id": st["id"]})


def _spawns(ctx, ch, x0, z0, surf_y, water_lv, biome_n, town_col):
    rng = random.Random(hash64(ctx.seed, "fauna", ch.cx, ch.cz))
    if rng.random() > 0.22:
        return
    lx, lz = rng.randint(2, 13), rng.randint(2, 13)
    if town_col[lx][lz] is not None:
        return
    bname = biome_n[lx][lz]
    fauna = FAUNA.get(bname) or []
    if not fauna:
        return
    sp = rng.choice(fauna)
    wl = water_lv[lx][lz]
    if sp == "fish":
        if wl is None:
            return
        y = wl - 1
    else:
        if wl is not None:
            return
        y = surf_y[lx][lz] + 1
    n = 1 if sp in ("bear", "polar_bear", "lion", "jaguar", "crocodile", "vulture") else rng.randint(2, 4)
    for i in range(n):
        ch.spawns.append({"type": "creature", "species": sp, "x": x0 + lx + rng.uniform(-1.5, 1.5) + 0.5, "y": y,
                          "z": z0 + lz + rng.uniform(-1.5, 1.5) + 0.5})


# ---------------------------------------------------------------------------
# worker-process entry points
_CTX = None


def worker_init(seed, wm_features, towns):
    global _CTX
    _CTX = GenContext(seed, wm_features, towns)


def worker_generate(cx, cz, overrides=None):
    ctx = _CTX
    ctx.overrides = overrides or {}
    ch = generate(ctx, cx, cz)
    return ch.to_worker()
