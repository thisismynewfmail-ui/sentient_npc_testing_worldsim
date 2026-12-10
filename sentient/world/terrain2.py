"""Chunk generator, generation version 2 (version 1 is sentient.world.terrain, frozen for old saves).

A pure function of (seed, world-map features, town records, dynamic town overrides) so it runs in worker
processes.  For every column of a chunk it lays down bedrock, deepslate and rock (with banded strata where
rock is exposed), soil and the biome's surface; where the land is steep the soil gives way to bare rock faces
(grass stays on the rims); badlands show bands of coloured terracotta; volcanic ground is basalt and ash with
pools of lava.  Rivers and lakes are filled to their own water level, waterfall curtains pour down where a
river drops, cold water freezes over, and roads cross rivers on bridges standing on piers.  Then it carves
caves (wandering tunnels, the great caverns of the depths, cave mouths opening in hillsides, ravines, crystal
geodes), seeds ores and gems, grows trees and plants (see flora.py: crowns and roots reach across chunk
borders seamlessly), scatters boulders and fallen logs, lays snow on everything in the snowy lands (on leaves
too), stamps whole towns, the sites of the lost age and wilderness structures, and spawns wildlife.
Each chunk also records the biome of every column, which the client uses for climate tints and snow.
"""
import math
import random
from collections import OrderedDict

from ..core.rng import hash64, hash01, clamp
from ..core.noise import Perlin
from . import blocks as B
from . import fauna as FA
from . import flora
from . import terrain as T1          # shared pure helpers (town stamping); version 1 itself is never changed
from .chunk import Chunk, CS, H
from .worldmap import BIOMES, SEA, WATER

b = B.bid
AIR = 0
BEDROCK, STONE, DEEPSLATE = b("bedrock"), b("stone"), b("deepslate")
DIRT, GRASS, COARSE, PODZOL = b("dirt"), b("grass"), b("coarse_dirt"), b("podzol")
SAND, RED_SAND, SANDSTONE, GRAVEL, CLAY = b("sand"), b("red_sand"), b("sandstone"), b("gravel"), b("clay")
SNOW_BLOCK, SNOW_LAYER, ICE, PACKED_ICE = b("snow_block"), b("snow_layer"), b("ice"), b("packed_ice")
WATER_B, LAVA = b("water"), b("lava")
MUD, ASH, CRACKED, MOSS, MYCELIUM = b("mud"), b("ash"), b("cracked_earth"), b("moss_block"), b("mycelium")
GRANITE, MARBLE, LIMESTONE, BASALT, OBSIDIAN = b("granite"), b("marble"), b("limestone"), b("basalt"), b("obsidian")
TERRACOTTA, DRY_GRASS, SCRAP = b("terracotta"), b("dry_grass"), b("scrap_heap")
COBBLE, MOSSY_COBBLE = b("cobblestone"), b("mossy_cobblestone")
TALL_GRASS, GRASS_TIP, FERN, DEAD_BUSH, FLOWER = b("tall_grass"), b("grass_tip"), b("fern"), b("dead_bush"), b("flower")
MUSH_R, MUSH_B, GLOW_MUSH = b("mushroom_red"), b("mushroom_brown"), b("glow_mushroom")
SUGARCANE, REEDS, LILY, BERRY, CACTUS, VINE = b("sugarcane"), b("reeds"), b("lily_pad"), b("berry_bush"), b("cactus"), b("vine")
PUMPKIN, MELON, CRYSTAL, BONE, GEM_ORE = b("pumpkin"), b("melon"), b("crystal"), b("bone_block"), b("gem_ore")
LITTER, MOSS_CARPET, PEBBLES, CATTAIL = b("leaf_litter"), b("moss_carpet"), b("pebbles"), b("cattail")
GLOW_LICHEN = b("glow_lichen")
STONE_BRICKS = b("stone_bricks")
TERRA_BANDS = [B.TERRA["orange"], B.TERRA["orange"], B.TERRA["yellow"], B.TERRA["cream"], TERRACOTTA, B.TERRA["brown"],
               B.TERRA["red"], B.TERRA["orange"], B.TERRA["cream"], B.TERRA["yellow"], TERRACOTTA, B.TERRA["red"]]
ORES = {
    "coal": (b("coal_ore"), 18, 100, 9, 10), "iron": (b("iron_ore"), 6, 66, 7, 8), "copper": (b("copper_ore"), 16, 76, 6, 8),
    "tin": (b("tin_ore"), 16, 62, 5, 6), "gold": (b("gold_ore"), 4, 34, 2, 6), "silver": (b("silver_ore"), 4, 42, 2, 6),
    "gem": (GEM_ORE, 2, 26, 1, 4), "saltpeter": (b("saltpeter_ore"), 24, 72, 2, 6), "sulfur": (b("sulfur_ore"), 4, 28, 2, 6),
}
ROCKISH = {STONE, DEEPSLATE, GRANITE, MARBLE, LIMESTONE, BASALT, SANDSTONE, DIRT, GRAVEL, TERRACOTTA} | set(B.TERRA.values())
SOFT = {AIR, TALL_GRASS, GRASS_TIP, FERN, DEAD_BUSH, FLOWER, MUSH_R, MUSH_B, SNOW_LAYER, VINE, LITTER, MOSS_CARPET, PEBBLES}
LEAF_IDS = set(B.LEAVES.values())
LOG_IDS = set(B.LOG.values())
GROUNDS = {GRASS, DIRT, SAND, PODZOL, COARSE, MUD, ASH, CRACKED, SNOW_BLOCK, DRY_GRASS, RED_SAND, MOSS, GRAVEL, MYCELIUM}
BOULDER_SOIL = GROUNDS | {STONE, GRANITE, LIMESTONE, CLAY}

# biome -> (surface, subsurface, soil depth)
SURF = {
    "ocean": (SAND, SAND, 3), "deep_ocean": (GRAVEL, GRAVEL, 3), "beach": (SAND, SAND, 4), "river": (SAND, GRAVEL, 3),
    "plains": (GRASS, DIRT, 3), "meadow": (GRASS, DIRT, 3), "forest": (GRASS, DIRT, 3), "birch_forest": (GRASS, DIRT, 3),
    "dark_forest": (GRASS, DIRT, 4), "taiga": (PODZOL, DIRT, 3), "tundra": (GRASS, DIRT, 2), "snowy_peaks": (SNOW_BLOCK, STONE, 2),
    "mountains": (STONE, STONE, 1), "desert": (SAND, SAND, 5), "savanna": (GRASS, DIRT, 3), "jungle": (GRASS, DIRT, 4),
    "swamp": (GRASS, MUD, 3), "wasteland": (ASH, CRACKED, 3), "autumn_forest": (GRASS, DIRT, 3), "cherry_grove": (GRASS, DIRT, 3),
    "snowy_taiga": (GRASS, DIRT, 3), "giant_taiga": (PODZOL, DIRT, 4), "alpine_meadow": (GRASS, DIRT, 2),
    "badlands": (RED_SAND, TERRACOTTA, 1), "highlands": (GRASS, DIRT, 2), "tropical_beach": (SAND, SAND, 4),
    "volcanic": (BASALT, BASALT, 2), "bamboo_forest": (GRASS, DIRT, 3),
}
# biome -> (chance per column, [(tree kind, weight)])
TREES = {
    "plains": (0.0045, [("oak", 6), ("oak_big", 2), ("birch", 1)]), "meadow": (0.003, [("oak", 3), ("cherry", 1), ("birch", 1)]),
    "forest": (0.05, [("oak", 6), ("oak_big", 3), ("birch", 2), ("maple_red", 1)]),
    "birch_forest": (0.05, [("birch", 9), ("oak", 1)]), "dark_forest": (0.065, [("dark", 6), ("oak_big", 2), ("oak", 1)]),
    "taiga": (0.05, [("spruce", 8), ("pine", 3), ("spruce_tall", 1)]), "snowy_taiga": (0.035, [("spruce", 9), ("spruce_tall", 1)]),
    "giant_taiga": (0.055, [("redwood", 3), ("spruce_tall", 3), ("spruce", 4)]), "tundra": (0.002, [("spruce", 1)]),
    "mountains": (0.008, [("spruce", 5), ("oak", 1)]), "alpine_meadow": (0.006, [("spruce", 4), ("birch", 1)]),
    "highlands": (0.006, [("oak", 3), ("spruce", 2), ("birch", 1)]),
    "autumn_forest": (0.055, [("maple_red", 4), ("maple_gold", 4), ("oak_big", 1), ("birch", 2)]),
    "cherry_grove": (0.03, [("cherry", 8), ("birch", 1)]), "savanna": (0.007, [("acacia", 6), ("oak", 1)]),
    "jungle": (0.08, [("jungle", 6), ("jungle_big", 2), ("palm", 1)]), "bamboo_forest": (0.02, [("jungle", 3), ("cherry", 1)]),
    "swamp": (0.025, [("willow", 5), ("swamp", 2)]), "wasteland": (0.004, [("dead", 1)]), "badlands": (0.002, [("dead", 1)]),
    "volcanic": (0.002, [("dead", 1)]), "tropical_beach": (0.012, [("palm", 1)]), "desert": (0.0, []), "beach": (0.0, []),
    "ocean": (0.0, []), "deep_ocean": (0.0, []), "river": (0.0, []), "snowy_peaks": (0.0, []),
}
# biome -> [(feature, chance per column)]: things bigger than one block, grown like trees across borders
FEATS = {
    "plains": [("bush", 0.004), ("boulder", 0.0008)], "meadow": [("bush", 0.003), ("boulder", 0.0006)],
    "forest": [("bush", 0.012), ("fallen_log", 0.0015), ("boulder", 0.0008)], "birch_forest": [("bush", 0.006), ("fallen_log", 0.001)],
    "dark_forest": [("bush", 0.01), ("fallen_log", 0.002)], "taiga": [("bush", 0.006), ("fallen_log", 0.0015), ("boulder", 0.002)],
    "snowy_taiga": [("bush", 0.004), ("boulder", 0.002)], "giant_taiga": [("bush", 0.01), ("fallen_log", 0.003), ("boulder", 0.003)],
    "tundra": [("boulder", 0.002)], "mountains": [("boulder", 0.004)], "alpine_meadow": [("boulder", 0.006)],
    "highlands": [("boulder", 0.006), ("bush", 0.004)], "autumn_forest": [("bush", 0.01), ("fallen_log", 0.002)],
    "cherry_grove": [("bush", 0.003)], "savanna": [("bush", 0.002), ("boulder", 0.0008)], "jungle": [("bush", 0.03)],
    "bamboo_forest": [("bamboo", 0.05), ("bush", 0.01)], "swamp": [("fallen_log", 0.002)], "volcanic": [("boulder", 0.004)],
}
# biome -> [(plant, chance per column)] (single-cell ground cover)
COVER = {
    "plains": [("grass", 0.22), ("grass2", 0.07), ("flower", 0.03), ("berry", 0.002), ("pumpkin", 0.0005)],
    "meadow": [("grass", 0.25), ("grass2", 0.1), ("flower", 0.14)],
    "forest": [("grass", 0.12), ("fern", 0.05), ("flower", 0.01), ("mush_b", 0.004), ("berry", 0.008), ("litter", 0.05)],
    "birch_forest": [("grass", 0.18), ("grass2", 0.04), ("flower", 0.03)],
    "dark_forest": [("fern", 0.1), ("mush_r", 0.015), ("mush_b", 0.015), ("moss", 0.12)],
    "taiga": [("fern", 0.1), ("berry", 0.01), ("grass", 0.04), ("moss", 0.03)], "snowy_taiga": [("fern", 0.03)],
    "giant_taiga": [("fern", 0.14), ("moss", 0.2), ("mush_b", 0.01)], "tundra": [("dead_bush", 0.006), ("pebbles", 0.01)],
    "mountains": [("grass", 0.03), ("pebbles", 0.02)], "alpine_meadow": [("grass", 0.3), ("grass2", 0.06), ("flower", 0.1), ("pebbles", 0.01)],
    "highlands": [("grass", 0.25), ("grass2", 0.05), ("flower", 0.02)],
    "autumn_forest": [("litter", 0.35), ("grass", 0.08), ("fern", 0.03), ("mush_r", 0.006), ("mush_b", 0.008), ("pumpkin", 0.002)],
    "cherry_grove": [("grass", 0.2), ("petals", 0.18), ("flower", 0.03)],
    "desert": [("dead_bush", 0.008), ("cactus", 0.005), ("pebbles", 0.004)], "badlands": [("dead_bush", 0.01), ("cactus", 0.002)],
    "savanna": [("grass", 0.32), ("grass2", 0.06), ("dead_bush", 0.004)],
    "jungle": [("grass", 0.2), ("fern", 0.18), ("melon", 0.002), ("flower", 0.01)],
    "bamboo_forest": [("grass", 0.15), ("fern", 0.1)], "swamp": [("grass", 0.12), ("mush_b", 0.01), ("reeds", 0.03), ("moss", 0.1)],
    "wasteland": [("dead_bush", 0.02), ("scrap", 0.002)], "volcanic": [("pebbles", 0.01)],
    "tropical_beach": [("pebbles", 0.004)], "beach": [("pebbles", 0.006)],
}
SNOWY = {"snowy_taiga", "tundra", "snowy_peaks"}
FREEZING = SNOWY | {"alpine_meadow"}
WOOD_OF = {"taiga": B.LOG["pine"], "snowy_taiga": B.LOG["pine"], "giant_taiga": B.LOG["redwood"], "dark_forest": B.LOG["dark"],
           "birch_forest": B.LOG["birch"], "autumn_forest": B.LOG["maple"], "jungle": B.LOG["jungle"], "swamp": B.LOG["dark"],
           "cherry_grove": B.LOG["cherry"]}
BUSH_OF = {"taiga": B.LEAVES["spruce"], "snowy_taiga": B.LEAVES["spruce"], "giant_taiga": B.LEAVES["spruce"],
           "dark_forest": B.LEAVES["dark"], "jungle": B.LEAVES["jungle"], "bamboo_forest": B.LEAVES["jungle"],
           "autumn_forest": B.LEAVES["golden"], "cherry_grove": B.LEAVES["blossom"], "savanna": B.LEAVES["acacia"]}
ROCKS_OF = {"mountains": [STONE, STONE, GRANITE, COBBLE], "alpine_meadow": [STONE, MOSSY_COBBLE, GRANITE],
            "volcanic": [BASALT, BASALT, OBSIDIAN], "tundra": [STONE, COBBLE], "snowy_taiga": [STONE, MOSSY_COBBLE],
            "taiga": [MOSSY_COBBLE, STONE], "giant_taiga": [MOSSY_COBBLE, MOSSY_COBBLE, STONE], "highlands": [STONE, GRANITE, MOSSY_COBBLE]}
# biome -> [(species, weight)]: who lives where (species and their ways are described in fauna.py)
FAUNA = {
    "plains": [("deer", 3), ("rabbit", 3), ("horse", 2), ("boar", 1)],
    "meadow": [("rabbit", 3), ("deer", 2), ("bee", 2), ("pheasant", 1)],
    "forest": [("deer", 3), ("boar", 2), ("fox", 2), ("wolf", 1)],
    "birch_forest": [("deer", 3), ("rabbit", 2), ("fox", 1)],
    "dark_forest": [("wolf", 2), ("bear", 1), ("spider", 1), ("boar", 1)],
    "taiga": [("elk", 2), ("deer", 2), ("fox", 2), ("wolf", 1), ("bear", 1)],
    "tundra": [("snow_hare", 3), ("white_fox", 1), ("wolf", 1), ("polar_bear", 1)],
    "mountains": [("mountain_goat", 2), ("goat", 2), ("marmot", 1), ("wolf", 1)],
    "desert": [("camel", 2), ("scorpion", 2), ("vulture", 1)],
    "savanna": [("horse", 2), ("boar", 1), ("lion", 1), ("vulture", 1)],
    "jungle": [("parrot", 3), ("frog", 2), ("jaguar", 1)],
    "swamp": [("frog", 3), ("crane", 2), ("crocodile", 1)],
    "wasteland": [("scavenger_rat", 2), ("rad_hound", 1)],
    "beach": [("crab", 1)], "river": [("fish", 1)], "ocean": [("fish", 1)], "deep_ocean": [("fish", 1)],
    "snowy_peaks": [("mountain_goat", 2), ("goat", 1)],
    "autumn_forest": [("boar", 3), ("deer", 2), ("pheasant", 2), ("fox", 1), ("rabbit", 1)],
    "cherry_grove": [("crane", 3), ("rabbit", 2), ("deer", 1), ("bee", 1), ("pheasant", 1)],
    "snowy_taiga": [("snow_hare", 3), ("white_fox", 2), ("elk", 1), ("wolf", 1)],
    "giant_taiga": [("elk", 3), ("deer", 1), ("bear", 1), ("wolf", 1)],
    "alpine_meadow": [("mountain_goat", 3), ("marmot", 3), ("yak", 1)],
    "badlands": [("camel", 2), ("scorpion", 2), ("vulture", 1)],
    "highlands": [("yak", 2), ("mountain_goat", 2), ("horse", 1), ("deer", 1), ("marmot", 1)],
    "tropical_beach": [("crab", 3), ("parrot", 1)],
    "volcanic": [("ember_lizard", 3), ("scorpion", 1)],
    "bamboo_forest": [("red_panda", 3), ("pheasant", 2), ("frog", 1), ("boar", 1)],
}
BI = {name: i for i, name in enumerate(BIOMES)}


def _noise_quantiles():
    """Where a patch threshold must lie for a patch noise to cover a given share of the ground."""
    p = Perlin(12345)
    r = random.Random(7)
    v = sorted(p.noise2(r.random() * 300.0, r.random() * 300.0) for _ in range(6000))
    return v


_Q = _noise_quantiles()


def patch_thr(frac):
    """Threshold t such that noise2 > t on about `frac` of the land."""
    frac = clamp(frac, 0.0, 1.0)
    return _Q[min(len(_Q) - 1, max(0, int((1.0 - frac) * len(_Q))))]


class GenContext(T1.GenContext):
    """Per-process generator state for version-2 worlds."""
    version = 2

    def __init__(self, seed, wm_features, towns):
        super().__init__(seed, wm_features, towns)
        self.caves = OrderedDict()
        self.wild2 = OrderedDict()
        self.n_dens = Perlin(hash64(seed, "v2density"))
        self.n_strata = Perlin(hash64(seed, "v2strata"))
        self.n_lava = Perlin(hash64(seed, "v2lava"))
        self.n_patch = Perlin(hash64(seed, "v2patch"))
        self.n_patch2 = Perlin(hash64(seed, "v2patch2"))
        self.poi_by_region = None
        # worlds with land options (sentient/world/landforms.py): glaciers, craters, sea ice, banded canyon walls and the
        # rock formations (arches, hoodoos, sea stacks) - None for every other world, which is generated as before
        self.P = getattr(self.wm, "P", None)
        self._town_idx = None
        self.forms = OrderedDict()
        self.ruins = float((getattr(self.wm, "opts", None) or {}).get("ruins", 1.0))


def _town_near(ctx, x, z):
    if ctx._town_idx is None:
        idx = {}
        for t in ctx.towns:
            idx.setdefault((int(t["x"]) // 256, int(t["z"]) // 256), []).append(t)
        ctx._town_idx = idx
    bx, bz = int(x) // 256, int(z) // 256
    out = []
    for ox in (-1, 0, 1):
        for oz in (-1, 0, 1):
            out.extend(ctx._town_idx.get((bx + ox, bz + oz), ()))
    return out


GenContext.town_near = _town_near


def _choose(rng, table):
    tot = sum(w for _, w in table)
    r = rng.random() * tot
    for k, w in table:
        r -= w
        if r <= 0:
            return k
    return table[-1][0]


# ================================================================================================ caves
def _region_caves(ctx, rx, rz):
    key = (rx, rz)
    c = ctx.caves.get(key)
    if c is not None:
        ctx.caves.move_to_end(key)
        return c
    rng = random.Random(hash64(ctx.seed, "caves2", rx, rz))
    wm = ctx.wm
    out = []
    for k in range(rng.randint(1, 3)):
        x, z = rx * 96 + rng.random() * 96, rz * 96 + rng.random() * 96
        y = rng.uniform(10, 58)
        yaw, pitch = rng.random() * math.tau, rng.uniform(-0.3, 0.3)
        rad = rng.uniform(1.4, 2.6)
        pts = []
        for i in range(rng.randint(40, 110)):
            pts.append((x, y, z, rad))
            yaw += rng.uniform(-0.35, 0.35)
            pitch = clamp(pitch + rng.uniform(-0.12, 0.12), -0.55, 0.55) * 0.97
            x += math.cos(yaw) * math.cos(pitch) * 1.3
            z += math.sin(yaw) * math.cos(pitch) * 1.3
            y += math.sin(pitch) * 1.3
            if y < 6:
                y, pitch = 6, abs(pitch)
            rad = clamp(rad + rng.uniform(-0.15, 0.15), 1.1, 3.4)
        out.append(("worm", pts, 0))
    if rng.random() < 0.16:
        out.append(("cavern", (rx * 96 + rng.uniform(24, 72), rng.uniform(16, 26), rz * 96 + rng.uniform(24, 72),
                               rng.uniform(12, 20), rng.uniform(6, 9), rng.uniform(12, 20)), 0))
    # a cave mouth opening into a hillside, running down into the dark
    if rng.random() < 0.42:
        for _ in range(4):
            x, z = rx * 96 + rng.uniform(8, 88), rz * 96 + rng.uniform(8, 88)
            h0, b0, inf = wm.column(x, z)
            if inf and (inf.get("water") is not None or inf.get("site") is not None or inf.get("road") is not None):
                continue
            if h0 < SEA + 5:
                continue
            gx = wm.column(x + 5, z)[0] - wm.column(x - 5, z)[0]
            gz = wm.column(x, z + 5)[0] - wm.column(x, z - 5)[0]
            if abs(gx) + abs(gz) < 5:
                continue
            yaw = math.atan2(gz, gx)                     # into the hill
            y, pitch, rad = h0 - 1.2, -0.12, rng.uniform(2.3, 3.0)
            pts = []
            for i in range(rng.randint(30, 70)):
                pts.append((x, y, z, rad))
                yaw += rng.uniform(-0.25, 0.25)
                pitch = clamp(pitch + rng.uniform(-0.1, 0.08), -0.5, 0.1)
                x += math.cos(yaw) * math.cos(pitch) * 1.3
                z += math.sin(yaw) * math.cos(pitch) * 1.3
                y += math.sin(pitch) * 1.3
                if y < 8:
                    y, pitch = 8, abs(pitch)
                rad = clamp(rad + rng.uniform(-0.15, 0.12), 1.5, 3.2)
            out.append(("worm", pts, 12))                # the first points may open the surface
            break
    # a ravine: a long narrow cleft, deepest in the middle
    if rng.random() < 0.05:
        x, z = rx * 96 + rng.uniform(10, 86), rz * 96 + rng.uniform(10, 86)
        yaw = rng.random() * math.tau
        n = rng.randint(28, 70)
        pts = []
        for i in range(n):
            h_, b_, inf_ = wm.column(x, z)
            if inf_ and (inf_.get("water") is not None or inf_.get("site") is not None or inf_.get("road") is not None):
                pts.append(None)
            else:
                s = math.sin(math.pi * i / (n - 1))
                pts.append((x, z, h_ - (8 + 16 * s), 1.0 + 2.2 * s))
            x += math.cos(yaw) * 1.5
            z += math.sin(yaw) * 1.5
            yaw += rng.uniform(-0.12, 0.12)
        out.append(("ravine", pts, 0))
    # a geode: a hollow of crystal and gems sealed in the rock
    if rng.random() < 0.07:
        out.append(("geode", (rx * 96 + rng.uniform(10, 86), rng.uniform(12, 40), rz * 96 + rng.uniform(10, 86), rng.uniform(3.0, 4.6)), 0))
    ctx.caves[key] = out
    if len(ctx.caves) > 500:
        ctx.caves.popitem(last=False)
    return out


def _carve(ch, x0, z0, px, py, pz, rx, ry, rz, surf_y, water_lv, town_col, open_top=False, cavern=False, seed=0):
    lx0 = max(0, int(math.floor(px - rx)) - x0)
    lx1 = min(CS - 1, int(math.ceil(px + rx)) - x0)
    lz0 = max(0, int(math.floor(pz - rz)) - z0)
    lz1 = min(CS - 1, int(math.ceil(pz + rz)) - z0)
    if lx0 > lx1 or lz0 > lz1:
        return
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
            if open_top and wl is None and town_col[lx][lz] is None:
                top = sy + 3                          # a mouth in the hillside
            if wl is not None:
                top = sy - 4                          # never breach the sea or a river bed
            if town_col[lx][lz] is not None:
                top = min(top, sy - 8)                # keep town foundations solid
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
                else:
                    ids[i] = AIR
                meta[i] = 0
            if cavern:
                fy = None
                for y in range(y0, min(y1, top) + 1):
                    if ids[base + y] == AIR and ids[base + y - 1] not in (AIR, LAVA):
                        fy = y
                        break
                if fy is not None:
                    hv = hash01(seed, lx + x0, lz + z0, "cav")
                    if hv < 0.06:
                        ids[base + fy] = GLOW_MUSH
                    elif hv < 0.085:
                        ids[base + fy] = CRYSTAL
                    elif hv < 0.09:
                        ids[base + fy - 1] = BONE


def _caves(ctx, ch, x0, z0, surf_y, water_lv, town_col):
    x1, z1 = x0 + CS - 1, z0 + CS - 1
    for rx in range((x0 - 150) // 96, (x1 + 150) // 96 + 1):
        for rz in range((z0 - 150) // 96, (z1 + 150) // 96 + 1):
            for kind, data, open_n in _region_caves(ctx, rx, rz):
                if kind == "worm":
                    for k, (px, py, pz, rad) in enumerate(data):
                        r = rad + 0.5
                        if px + r < x0 or px - r > x1 or pz + r < z0 or pz - r > z1:
                            continue
                        _carve(ch, x0, z0, px, py, pz, rad, rad, rad, surf_y, water_lv, town_col, open_top=k < open_n)
                elif kind == "cavern":
                    cx_, cy_, cz_, rxx, ryy, rzz = data
                    if cx_ + rxx < x0 or cx_ - rxx > x1 or cz_ + rzz < z0 or cz_ - rzz > z1:
                        continue
                    _carve(ch, x0, z0, cx_, cy_, cz_, rxx, ryy, rzz, surf_y, water_lv, town_col, cavern=True, seed=ctx.seed)
                elif kind == "ravine":
                    for p in data:
                        if p is None:
                            continue
                        px, pz, floor_y, hw = p
                        if px + hw + 1 < x0 or px - hw - 1 > x1 or pz + hw + 1 < z0 or pz - hw - 1 > z1:
                            continue
                        span = 70.0
                        _carve(ch, x0, z0, px, floor_y + span, pz, hw, span, hw, surf_y, water_lv, town_col, open_top=True)
                elif kind == "geode":
                    gx, gy, gz, r = data
                    if gx + r + 1 < x0 or gx - r - 1 > x1 or gz + r + 1 < z0 or gz - r - 1 > z1:
                        continue
                    _geode(ctx, ch, x0, z0, gx, gy, gz, r)


def _geode(ctx, ch, x0, z0, gx, gy, gz, r):
    for lx in range(max(0, int(gx - r - 1) - x0), min(CS - 1, int(gx + r + 1) - x0) + 1):
        for lz in range(max(0, int(gz - r - 1) - z0), min(CS - 1, int(gz + r + 1) - z0) + 1):
            for y in range(max(3, int(gy - r - 1)), min(H - 3, int(gy + r + 1)) + 1):
                d = math.sqrt((lx + x0 + 0.5 - gx) ** 2 + (y + 0.5 - gy) ** 2 + (lz + z0 + 0.5 - gz) ** 2)
                cur = ch.get(lx, y, lz)
                if cur not in ROCKISH and cur not in (AIR, LAVA):
                    continue
                if d < r - 1.6:
                    ch.set(lx, y, lz, AIR)
                elif d < r - 0.6:
                    v = hash01(ctx.seed, lx + x0, y, lz + z0, "geo")
                    ch.set(lx, y, lz, GEM_ORE if v < 0.12 else CRYSTAL)
                elif d < r + 0.4:
                    ch.set(lx, y, lz, MARBLE)


def _ores(ctx, ch, cx, cz, biome_n):
    rng = random.Random(hash64(ctx.seed, "ores2", cx, cz))
    ids = ch.ids
    bname = biome_n[8][8]
    mult = 1.6 if bname in ("mountains", "snowy_peaks", "alpine_meadow", "volcanic", "highlands") else 1.0
    for name, (oid, ylo, yhi, count, size) in ORES.items():
        n = count * mult
        if name == "saltpeter" and bname not in ("desert", "wasteland", "savanna", "badlands"):
            n *= 0.25
        if name == "gem" and bname not in ("mountains", "snowy_peaks", "jungle", "alpine_meadow", "volcanic", "badlands"):
            n *= 0.4
        if name == "sulfur" and bname == "volcanic":
            n *= 3
        k = int(n) + (1 if rng.random() < (n - int(n)) else 0)
        for _ in range(k):
            x, z, y = rng.randint(1, CS - 2), rng.randint(1, CS - 2), rng.randint(ylo, yhi)
            for _ in range(rng.randint(max(1, size // 2), size)):
                if 0 <= x < CS and 0 <= z < CS and 2 <= y < H:
                    i = ((x << 4) | z) * H + y
                    if ids[i] in ROCKISH and ids[i] not in (DIRT, GRAVEL):
                        ids[i] = oid
                x += rng.randint(-1, 1)
                y += rng.randint(-1, 1)
                z += rng.randint(-1, 1)


# ================================================================================================ generate
def generate(ctx, cx, cz):
    wm = ctx.wm
    seed = ctx.seed
    P = ctx.P
    ch = Chunk(cx, cz)
    x0, z0 = cx * CS, cz * CS
    cols = {}

    def col(lx, lz):
        c = cols.get((lx, lz))
        if c is None:
            c = cols[(lx, lz)] = wm.column(x0 + lx, z0 + lz)
        return c
    for lx in range(-1, CS + 1):
        for lz in range(-1, CS + 1):
            col(lx, lz)
    surf_y = [[0] * CS for _ in range(CS)]
    biome_n = [[None] * CS for _ in range(CS)]
    water_lv = [[None] * CS for _ in range(CS)]
    town_col = [[None] * CS for _ in range(CS)]
    biomes = bytearray(CS * CS)
    for lx in range(CS):
        for lz in range(CS):
            h, biome, info = cols[(lx, lz)]
            x, z = x0 + lx, z0 + lz
            bname = BIOMES[biome]
            biome_n[lx][lz] = bname
            biomes[(lx << 4) | lz] = biome
            surf, sub, depth = SURF.get(bname, (GRASS, DIRT, 3))
            wl = None
            if info and info.get("water") is not None:
                wl = int(info["water"])
            elif h < WATER:
                wl = WATER
            if info and info.get("site") is not None and info.get("site_k", 1) < 0.02:
                town_col[lx][lz] = info["site"]
            # how far this column stands above its lowest neighbour: the height of its exposed side
            low = min(cols[(lx + 1, lz)][0], cols[(lx - 1, lz)][0], cols[(lx, lz + 1)][0], cols[(lx, lz - 1)][0])
            drop = h - low
            g = ctx.geo.noise2(x / 96.0, z / 96.0)
            rock = GRANITE if g > 0.45 else (LIMESTONE if g < -0.5 else STONE)
            if bname in ("volcanic", "wasteland") and g > 0.15:
                rock = BASALT
            banded = False
            # surface variety, in patches (two noise fields with a little grain at the edges): never salt-and-pepper
            pa = ctx.n_patch.noise2(x / 11.0, z / 11.0) + (hash01(seed, x, z, "srf") - 0.5) * 0.12
            pb = ctx.n_patch2.noise2(x / 7.0 + 40.0, z / 7.0 - 70.0) + (hash01(seed, x, z, "srf2") - 0.5) * 0.12
            if bname in ("dark_forest", "autumn_forest", "bamboo_forest") and pa > patch_thr(0.3):
                surf = PODZOL
            elif bname == "taiga" and pa > patch_thr(0.45):
                surf = GRASS
            elif bname == "giant_taiga":
                surf = COARSE if pa > patch_thr(0.2) else (MOSS if pb > patch_thr(0.15) else PODZOL)
            elif bname == "savanna":
                surf = DRY_GRASS if pa > patch_thr(0.45) else (COARSE if pb > patch_thr(0.12) else GRASS)
            elif bname == "highlands" and pa > patch_thr(0.15):
                surf = COARSE
            elif bname == "alpine_meadow" and pb > patch_thr(0.08):
                surf = STONE
            elif bname == "swamp" and pa > patch_thr(0.25):
                surf = MUD
            elif bname == "wasteland" and pa > patch_thr(0.4):
                surf = CRACKED
            elif bname == "volcanic":
                surf = ASH if pa > patch_thr(0.35) else (OBSIDIAN if pb > patch_thr(0.06) else BASALT)
            elif bname == "badlands":
                surf = COARSE if pa > patch_thr(0.15) else (DRY_GRASS if pb > patch_thr(0.15) else RED_SAND)
                banded = True
            elif bname == "mountains":
                if h > 92:
                    surf = GRAVEL if pb > patch_thr(0.3) else STONE
                elif h < 78:
                    surf, sub, depth = GRASS, DIRT, 2
            if P is not None and P["strata"] and wl is None and bname in ("desert", "savanna", "highlands") and h > SEA + 3:
                banded = True                        # the canyon country: every wall shows its coloured layers
            # steep ground: the soil slips off and rock shows (grass stays on the rim of gentler drops)
            if drop >= 3 and wl is None and not banded:
                if bname in ("beach", "tropical_beach", "desert"):
                    sub, depth = SANDSTONE, 1
                else:
                    sub, depth = rock, 1
                    if drop >= 6 or bname in ("mountains", "snowy_peaks", "alpine_meadow"):
                        surf = rock if bname != "snowy_peaks" or drop >= 4 else SNOW_BLOCK
            if wl is not None and h < wl:
                if bname == "deep_ocean":
                    surf, sub = GRAVEL, GRAVEL
                elif info and info.get("water") is not None:
                    surf = SAND if hash01(seed, x, z, "rb") < 0.55 else (GRAVEL if hash01(seed, x, z, "rb2") < 0.7 else CLAY)
                    sub = GRAVEL
                else:
                    surf, sub = SAND, SAND
            dsl = 14 + int(hash01(seed, x, z, "dsl") * 4)
            ch.fill_column(lx, lz, 0, 0, BEDROCK)
            ch.fill_column(lx, lz, 1, 1, BEDROCK if hash01(seed, x, z, "bd") < 0.5 else DEEPSLATE)
            top_rock = h - depth
            ch.fill_column(lx, lz, 2, min(dsl, top_rock), DEEPSLATE)
            if top_rock > dsl:
                if drop >= 3 or bname in ("mountains", "snowy_peaks", "alpine_meadow", "highlands", "volcanic"):
                    # strata: bands of rock that show on cliffs and in quarries
                    y = dsl + 1
                    while y <= top_rock:
                        band = int(ctx.n_strata.noise2(x / 140.0, (y + 3) / 9.0) * 3.0 + 3.0) % 6
                        r_ = (rock, rock, STONE, GRANITE if rock != GRANITE else STONE, rock, LIMESTONE if rock == STONE else STONE)[band]
                        y2 = min(top_rock, y + 2 + (band % 3))
                        ch.fill_column(lx, lz, y, y2, r_)
                        y = y2 + 1
                else:
                    ch.fill_column(lx, lz, dsl + 1, top_rock, rock)
            if bname in ("desert",) and wl is None:
                ch.fill_column(lx, lz, max(2, top_rock - 3), top_rock, SANDSTONE)
            if bname in ("beach", "tropical_beach"):
                ch.fill_column(lx, lz, max(2, top_rock - 2), top_rock, SANDSTONE)
            if banded:
                off = int(ctx.n_strata.noise2(x / 60.0, z / 60.0) * 3)
                for y in range(max(dsl + 1, SEA - 6), h):
                    ch.set(lx, y, lz, TERRA_BANDS[((y + off) // 2) % len(TERRA_BANDS)])
            else:
                ch.fill_column(lx, lz, top_rock + 1, h - 1, sub)
            ch.fill_column(lx, lz, h, h, surf)
            if P is not None and info:
                ice = info.get("ice")
                if ice:
                    # an ice sheet or a glacier: packed ice over the rock, snow lying on it in drifts
                    ch.fill_column(lx, lz, max(2, h - ice + 1), h, PACKED_ICE)
                    if pa > patch_thr(0.55):
                        ch.set(lx, h, lz, SNOW_BLOCK)
                    elif pb > patch_thr(0.12):
                        ch.set(lx, h, lz, ICE)
                lava = info.get("lava")
                if lava is not None and lava > h:
                    # a crater's lava lake, on a floor of obsidian and basalt
                    ch.fill_column(lx, lz, max(2, h - 2), h, OBSIDIAN if hash01(seed, x, z, "obs") < 0.6 else BASALT)
                    ch.fill_column(lx, lz, h + 1, min(H - 3, lava), LAVA)
            # water: rivers and lakes at their own level; a waterfall curtain pours down from the lip above
            fall = info.get("fall") if info else None
            if wl is not None and wl > h:
                ch.fill_column(lx, lz, h + 1, wl, WATER_B)
                if fall is not None and fall > wl:
                    ch.fill_column(lx, lz, wl + 1, min(H - 2, fall), WATER_B)
                elif bname in FREEZING or (bname in ("taiga", "mountains") and wl > 62):
                    ch.fill_column(lx, lz, wl, wl, ICE)
                elif P is not None and info and info.get("sea_ice"):
                    # a frozen sea: pack ice with floes of packed ice and snow on them
                    ch.set(lx, wl, lz, PACKED_ICE if pb > patch_thr(0.2) else ICE)
                    if pa > patch_thr(0.25) and wl + 1 < H - 2:
                        ch.set(lx, wl + 1, lz, SNOW_LAYER, 1)
            elif bname == "volcanic" and drop <= 1 and ctx.n_lava.noise2(x / 22.0, z / 22.0) > 0.42:
                # a pool of lava in a hollow of the ash fields, rimmed with obsidian
                ch.fill_column(lx, lz, h - 1, h, LAVA)
                ch.set(lx, h - 2, lz, OBSIDIAN)
            # roads and bridges (towns pave their own streets)
            if info and info.get("road") is not None and town_col[lx][lz] is None:
                rd = wm.roads[info["road"]]
                mat = {"asphalt": b("asphalt"), "cobble_road": b("cobble_road"), "gravel": GRAVEL, "path": b("path")}.get(rd.get("mat"), b("path"))
                if info.get("bridge") is not None:
                    by = min(H - 4, info["bridge"])
                    deck = B.PLANKS["oak"] if mat not in (b("asphalt"), b("cobble_road")) else (B.CONCRETE["gray"] if mat == b("asphalt") else STONE_BRICKS)
                    ch.set(lx, by, lz, deck)
                    for yy in range(by + 1, by + 4):
                        ch.set(lx, yy, lz, AIR)
                    if hash01(seed, x // 4, z // 4, "pier") < 0.35 and (x % 4 == 0 and z % 4 == 0):
                        pier = B.LOG["oak"] if deck == B.PLANKS["oak"] else STONE_BRICKS
                        for yy in range(h + 1, by):
                            ch.set(lx, yy, lz, pier)
                else:
                    ch.set(lx, h, lz, mat)
                    for yy in range(h + 1, h + 4):
                        if ch.get(lx, yy, lz) in (SNOW_LAYER,):
                            ch.set(lx, yy, lz, AIR)
            surf_y[lx][lz] = h
            water_lv[lx][lz] = wl
    ch.biomes = bytes(biomes)
    _caves(ctx, ch, x0, z0, surf_y, water_lv, town_col)
    _ores(ctx, ch, cx, cz, biome_n)
    _vegetation(ctx, ch, x0, z0, col, cols, surf_y, water_lv, biome_n, town_col)
    _towns(ctx, ch, x0, z0)
    _pois(ctx, ch, x0, z0)
    _wild(ctx, ch, x0, z0)
    if ctx.P is not None and (ctx.P["arches"] or ctx.P["hoodoos"] or ctx.P["stacks"]):
        _formations(ctx, ch, x0, z0)
    _snow(ctx, ch, x0, z0, biome_n, water_lv)
    _spawns(ctx, ch, x0, z0, surf_y, water_lv, biome_n, town_col)
    ch.recompute_heightmap()
    ch.generated = True
    ch.dirty = False
    return ch


# ================================================================================================ plants
def _put(ch, x0, z0, ox, oy, oz, blocks, rocky=False):
    for (dx, dy, dz, blk, meta) in blocks:
        tx, tz = ox + dx, oz + dz
        if not (0 <= tx < CS and 0 <= tz < CS):
            continue
        ty = oy + dy
        if not (1 <= ty < H - 1):
            continue
        cur = ch.get(tx, ty, tz)
        if blk in LOG_IDS:
            if cur in SOFT or cur in LEAF_IDS or (rocky and cur in BOULDER_SOIL):
                ch.set(tx, ty, tz, blk, meta)
        elif blk in LEAF_IDS:
            if cur in SOFT:
                ch.set(tx, ty, tz, blk, meta)
        elif blk == VINE:
            if cur == AIR:
                ch.set(tx, ty, tz, blk, meta)
        elif rocky:
            if cur in SOFT or cur in BOULDER_SOIL or cur in LEAF_IDS:
                ch.set(tx, ty, tz, blk, meta)
        elif cur in SOFT:
            ch.set(tx, ty, tz, blk, meta)


def _vegetation(ctx, ch, x0, z0, col, cols, surf_y, water_lv, biome_n, town_col):
    seed = ctx.seed
    R = flora.REACH
    for lx in range(-R, CS + R):
        for lz in range(-R, CS + R):
            x, z = x0 + lx, z0 + lz
            # decide from cheap hashes first: the column itself is looked up only for likely spots
            ht = hash01(seed, x, z, "tree2")
            hf = hash01(seed, x, z, "feat2")
            if ht >= 0.09 and hf >= 0.05:
                continue
            h, biome, info = col(lx, lz)
            bname = BIOMES[biome]
            if info and (info.get("site") is not None or info.get("road") is not None or info.get("water") is not None
                        or info.get("lava") is not None or info.get("ice")):
                continue
            if h < WATER + 1:
                continue
            dens = 0.35 + 1.3 * min(1.0, max(0.0, (ctx.n_dens.noise2(x / 90.0, z / 90.0) + 0.25) / 0.6))
            chance, table = TREES.get(bname, (0.0, []))
            kind = None
            near_water = False
            if bname in ("forest", "plains", "meadow", "swamp", "birch_forest", "cherry_grove") and ht < 0.012:
                for dx, dz in ((3, 0), (-3, 0), (0, 3), (0, -3)):
                    c = col(lx + dx, lz + dz)
                    if c[2] and c[2].get("water") is not None:
                        near_water = True
                        break
                if near_water:
                    kind = "willow"                      # willows lean over rivers and lakes
            if kind is None and table and ht < chance * dens:
                kind = _choose(random.Random(hash64(seed, "treekind", x, z)), table)
            if kind is not None:
                # no trees on cliffs
                if max(abs(col(lx + 1, lz)[0] - h), abs(col(lx - 1, lz)[0] - h), abs(col(lx, lz + 1)[0] - h), abs(col(lx, lz - 1)[0] - h)) > 2:
                    continue
                rng = random.Random(hash64(seed, "treeshape2", x, z))
                blocks = flora.tree(kind, rng, max_t=max(8, min(flora.TALLEST.get(kind, 20), H - 8 - h)))
                _put(ch, x0, z0, lx, h + 1, lz, blocks)
                for (dx, dz) in ((0, 0), (1, 0), (0, 1), (1, 1)) if kind in ("redwood", "jungle_big", "dark") else ((0, 0),):
                    tx, tz = lx + dx, lz + dz
                    if 0 <= tx < CS and 0 <= tz < CS and ch.get(tx, h, tz) == GRASS:
                        ch.set(tx, h, tz, DIRT)
                continue
            feats = FEATS.get(bname)
            if not feats or hf >= 0.05:
                continue
            acc = 0.0
            pick = None
            for f, p in feats:
                acc += p
                if hf < acc:
                    pick = f
                    break
            if pick is None:
                continue
            ground = ch.get(lx, h, lz) if (0 <= lx < CS and 0 <= lz < CS) else GRASS
            if ground not in BOULDER_SOIL and (0 <= lx < CS and 0 <= lz < CS):
                continue
            rng = random.Random(hash64(seed, "feat2shape", x, z))
            if pick == "bush":
                _put(ch, x0, z0, lx, h + 1, lz, flora.bush(rng, BUSH_OF.get(bname, B.LEAVES["oak"]), WOOD_OF.get(bname, B.LOG["oak"])))
            elif pick == "fallen_log":
                _put(ch, x0, z0, lx, h + 1, lz, flora.fallen_log(rng, WOOD_OF.get(bname, B.LOG["oak"]), MOSS_CARPET))
            elif pick == "bamboo":
                _put(ch, x0, z0, lx, h + 1, lz, flora.bamboo(rng))
            elif pick == "boulder":
                _put(ch, x0, z0, lx, h + 1, lz, flora.boulder(rng, ROCKS_OF.get(bname, [STONE, MOSSY_COBBLE, COBBLE])), rocky=True)
    # ground cover: one block (or two) per column
    for lx in range(CS):
        for lz in range(CS):
            if town_col[lx][lz] is not None:
                continue
            h = surf_y[lx][lz]
            bname = biome_n[lx][lz]
            x, z = x0 + lx, z0 + lz
            wl = water_lv[lx][lz]
            ground = ch.get(lx, h, lz)
            above = ch.get(lx, h + 1, lz)
            if wl is not None:
                if wl > h and wl - h <= 1 and bname in ("swamp", "river", "jungle", "forest", "plains", "meadow") \
                        and hash01(seed, x, z, "lily") < (0.08 if bname == "swamp" else 0.025) and ch.get(lx, wl + 1, lz) == AIR \
                        and ch.get(lx, wl, lz) == WATER_B:
                    ch.set(lx, wl + 1, lz, LILY)
                continue
            if above != AIR or ground not in GROUNDS:
                continue
            near_water = False
            for (dx, dz) in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                c = cols.get((lx + dx, lz + dz))
                if c and ((c[2] and c[2].get("water") is not None) or c[0] < WATER):
                    near_water = True
                    break
            if near_water and ground in (GRASS, SAND, DIRT, MUD) and bname not in SNOWY:
                r = hash01(seed, x, z, "shore")
                if bname in ("desert", "savanna", "jungle", "tropical_beach", "beach", "bamboo_forest") and r < 0.18:
                    for k in range(1 + int(hash01(seed, x, z, "caneh") * 3)):
                        ch.set(lx, h + 1 + k, lz, SUGARCANE)
                    continue
                if r < 0.16 and ground != SAND:
                    ch.set(lx, h + 1, lz, CATTAIL if r < 0.09 else REEDS)
                    continue
                if r < 0.24:
                    ch.set(lx, h + 1, lz, PEBBLES)
                    continue
            r = hash01(seed, x, z, "cover2")
            acc = 0.0
            for kind, p in COVER.get(bname, ()):
                acc += p
                if r >= acc:
                    continue
                if kind == "grass" and ground in (GRASS, DIRT, PODZOL, COARSE, DRY_GRASS, MUD):
                    ch.set(lx, h + 1, lz, TALL_GRASS)
                elif kind == "grass2" and ground in (GRASS, DRY_GRASS, PODZOL) and ch.get(lx, h + 2, lz) == AIR:
                    ch.set(lx, h + 1, lz, TALL_GRASS)
                    ch.set(lx, h + 2, lz, GRASS_TIP)
                elif kind in ("flower", "petals") and ground in (GRASS, DIRT, PODZOL):
                    if kind == "petals":
                        hue = 57 + int(hash01(seed, x, z, "pet") * 5)          # cherry pinks
                    else:
                        hue = (int(hash01(seed, x // 7, z // 7, "fhue") * 48) + int(hash01(seed, x, z, "fvar") * 4) * 3) % 64
                    ch.set(lx, h + 1, lz, FLOWER, hue)
                elif kind == "fern" and ground in (GRASS, DIRT, PODZOL, MOSS, COARSE):
                    ch.set(lx, h + 1, lz, FERN)
                elif kind == "mush_r" and ground in (GRASS, DIRT, PODZOL, MOSS):
                    ch.set(lx, h + 1, lz, MUSH_R)
                elif kind == "mush_b" and ground in (GRASS, DIRT, PODZOL, MOSS, MUD):
                    ch.set(lx, h + 1, lz, MUSH_B)
                elif kind == "berry" and ground in (GRASS, PODZOL, DIRT):
                    ch.set(lx, h + 1, lz, BERRY)
                elif kind == "pumpkin" and ground in (GRASS, PODZOL):
                    ch.set(lx, h + 1, lz, PUMPKIN)
                elif kind == "melon" and ground == GRASS:
                    ch.set(lx, h + 1, lz, MELON)
                elif kind == "litter" and ground in (GRASS, PODZOL, DIRT, COARSE):
                    ch.set(lx, h + 1, lz, LITTER)
                elif kind == "moss" and ground in (GRASS, PODZOL, DIRT, COARSE, MUD, MOSS):
                    ch.set(lx, h + 1, lz, MOSS_CARPET)
                elif kind == "pebbles" and ground in GROUNDS:
                    ch.set(lx, h + 1, lz, PEBBLES)
                elif kind == "dead_bush" and ground in (SAND, RED_SAND, COARSE, ASH, CRACKED, DRY_GRASS, GRASS, DIRT):
                    ch.set(lx, h + 1, lz, DEAD_BUSH)
                elif kind == "cactus" and ground in (SAND, RED_SAND):
                    ok = all(ch.get(lx + dx, h + 1, lz + dz) in (AIR, None) for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1))
                             if 0 <= lx + dx < CS and 0 <= lz + dz < CS)
                    if ok:
                        for k in range(1 + int(hash01(seed, x, z, "cact") * 3)):
                            ch.set(lx, h + 1 + k, lz, CACTUS)
                elif kind == "reeds" and ground in (GRASS, MUD, DIRT):
                    ch.set(lx, h + 1, lz, REEDS)
                elif kind == "scrap":
                    ch.set(lx, h + 1, lz, SCRAP)
                break


def _snow(ctx, ch, x0, z0, biome_n, water_lv):
    """In the snowy lands snow lies on everything: the ground, rocks, roofs and the tops of the trees."""
    ids = ch.ids
    for lx in range(CS):
        for lz in range(CS):
            bname = biome_n[lx][lz]
            if bname not in SNOWY and not (bname in ("alpine_meadow", "mountains", "taiga", "giant_taiga")
                                            and ch.heightmap[(lx << 4) | lz] != 255 and ch.heightmap[(lx << 4) | lz] > 96):
                continue
            base = ((lx << 4) | lz) * H
            for y in range(H - 2, 1, -1):
                cur = ids[base + y]
                if cur == AIR:
                    continue
                if cur in (TALL_GRASS, GRASS_TIP, FERN, FLOWER, DEAD_BUSH, LITTER, PEBBLES, MOSS_CARPET):
                    ch.set(lx, y, lz, SNOW_LAYER, 1)     # small plants vanish under the snow
                    if cur == GRASS_TIP:
                        ch.set(lx, y - 1, lz, SNOW_LAYER, 1)
                        ch.set(lx, y, lz, AIR)
                    break
                if cur == SNOW_LAYER or cur == WATER_B or cur == ICE or cur == LAVA:
                    break
                if B.OPAQUE[cur] and B.SHAPE[cur] == "cube" or cur in LEAF_IDS:
                    ch.set(lx, y + 1, lz, SNOW_LAYER, 2 if bname == "snowy_peaks" and cur not in LEAF_IDS else 1)
                break


# ================================================================================================ ancient sites, wild structures
# ================================================================================================ towns
STREET_TREE = {"cherry": ("cherry", "blossom"), "maple_red": ("maple", "maple"), "maple_gold": ("maple", "golden"),
               "palm": ("palm", "palm"), "birch": ("birch", "birch"), "spruce": ("pine", "spruce"), "oak": ("oak", "oak"),
               "jungle": ("jungle", "jungle"), "willow": ("oak", "willow")}


def _towns(ctx, ch, x0, z0):
    """Towns of generation 2: streets and buildings exactly as generation 1 stamps them, and the street furniture of the
    new planner - lamps by culture (paper-lantern posts, rune posts), benches, trees in planters, vending machines,
    traffic lights, torii gates and trees on empty lots.  Pieces wider than one block are clipped at chunk borders, so
    a torii or a street tree that straddles two chunks is whole once both exist."""
    x1, z1 = x0 + CS - 1, z0 + CS - 1
    for t in ctx.towns:
        R = t["r"] * 1.12 + 40
        if t["x"] + R < x0 or t["x"] - R > x1 or t["z"] + R < z0 or t["z"] - R > z1:
            continue
        plan, plots = T1.town_plot_list(ctx, t["id"])
        y = plan["y"]
        streets = plan["streets"]
        for lx in range(CS):
            for lz in range(CS):
                mat = streets.get((x0 + lx, z0 + lz))
                if mat is None:
                    continue
                ch.set(lx, y, lz, mat)
                for yy in range(y + 1, y + 5):
                    cur = ch.get(lx, yy, lz)
                    if cur != AIR and (B.REPLACEABLE[cur] or cur in LEAF_IDS or cur in B.LOG.values()):
                        ch.set(lx, yy, lz, AIR)
                for yy in range(y - 1, y - 4, -1):
                    if ch.get(lx, yy, lz) in (AIR, WATER_B, LAVA):
                        ch.set(lx, yy, lz, DIRT)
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
            T1._stamp(ch, bp, pl["x0"], y, pl["z0"], pl["rot"], x0, z0, pl.get("progress"), owner_key=pl["key"], subst=pl.get("subst"),
                      order=pl.get("order"))
        for f in plan["features"]:
            if f["x"] < x0 - 8 or f["x"] > x1 + 8 or f["z"] < z0 - 8 or f["z"] > z1 + 8:
                continue
            _town_feature(ch, x0, z0, y, f)


def _town_feature(ch, x0, z0, y, f):
    def put(wx, wy, wz, bid, meta=0, soft=False):
        lx, lz = wx - x0, wz - z0
        if 0 <= lx < CS and 0 <= lz < CS and 1 <= wy < H:
            if soft and ch.get(lx, wy, lz) not in (AIR,) and not B.REPLACEABLE[ch.get(lx, wy, lz)]:
                return
            ch.set(lx, wy, lz, bid, meta)
    k = f["type"]
    fx, fz = f["x"], f["z"]
    if k == "street_lamp":
        put(fx, y + 1, fz, B.bid("street_lamp"))
        put(fx, y + 2, fz, B.bid("street_lamp"))
    elif k == "lantern_post":
        put(fx, y + 1, fz, B.FENCE["oak"])
        put(fx, y + 2, fz, B.FENCE["oak"])
        put(fx, y + 3, fz, B.bid("lantern"))
    elif k == "paper_post":
        put(fx, y + 1, fz, B.FENCE["dark"])
        put(fx, y + 2, fz, B.FENCE["dark"])
        put(fx, y + 3, fz, B.bid("paper_lantern"), 4)          # meta 4: standing on its post, not hanging
    elif k == "rune_post":
        put(fx, y + 1, fz, B.bid("ancient_pillar"))
        put(fx, y + 2, fz, B.bid("ancient_pillar"))
        put(fx, y + 3, fz, B.bid("rune_lamp"))
    elif k == "well":
        put(fx, y + 1, fz, B.bid("well"))
    elif k == "fountain":
        put(fx, y + 1, fz, B.bid("fountain"))
    elif k == "bench":
        put(fx, y + 1, fz, B.bid("bench"), f.get("face", 0))
    elif k == "vending":
        put(fx, y + 1, fz, B.bid("vending_machine"), f.get("face", 0))
    elif k == "traffic_light":
        for yy in range(y + 1, y + 4):
            put(fx, yy, fz, B.bid("traffic_light"), f.get("face", 2))
    elif k == "planter_tree":
        wood, leaf = STREET_TREE.get(f.get("tree"), ("oak", "oak"))
        log, lv = B.LOG[wood], B.LEAVES[leaf]
        put(fx, y + 1, fz, B.bid("planter"))
        put(fx, y + 2, fz, log)
        put(fx, y + 3, fz, log)
        # the crown starts at y + 4: three blocks of headroom under it on the pavement
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                put(fx + dx, y + 4, fz + dz, lv, soft=True)
        for dx, dz in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
            put(fx + dx, y + 5, fz + dz, lv, soft=True)
    elif k == "torii":
        # two lacquered posts astride the path, a tie beam and the black-capped lintel reaching past them
        along_x = f.get("rot", 0) in (0, 2)
        red, cap = B.bid("lacquer_red"), B.PLANKS["dark"]

        def at(o, yy, bid):
            put(fx + (o if along_x else 0), yy, fz + (0 if along_x else o), bid)
        # posts five high; the tie beam (nuki) through them at y + 4 leaves three blocks of headroom; a plaque between it
        # and the lintel (kasagi) at y + 6, capped in black, whose ends lift
        for o in (-2, 2):
            for yy in range(y + 1, y + 6):
                at(o, yy, red)
        for o in range(-3, 4):
            at(o, y + 4, red)
            at(o, y + 6, red)
            at(o, y + 7, cap)
        at(0, y + 5, cap)
        at(-4, y + 7, cap)
        at(4, y + 7, cap)
    elif k == "tree":
        rng = random.Random(f.get("seed", 0))
        for (dx, dy, dz, blk, meta) in flora.tree(f.get("tree", "oak"), rng, 12):
            put(fx + dx, y + 1 + dy, fz + dz, blk, meta, soft=blk in LEAF_IDS)


def _pois(ctx, ch, x0, z0):
    pois = getattr(ctx.wm, "pois", None)
    if not pois:
        return
    try:
        from ..build.ancient import poi_blueprint
    except ImportError:
        return
    if ctx.poi_by_region is None:
        idx = {}
        for p in pois:
            idx.setdefault((p["x"] // 128, p["z"] // 128), []).append(p)
        ctx.poi_by_region = idx
    x1, z1 = x0 + CS - 1, z0 + CS - 1
    seen = set()
    for rx in range((x0 - 80) // 128, (x1 + 80) // 128 + 1):
        for rz in range((z0 - 80) // 128, (z1 + 80) // 128 + 1):
            for p in ctx.poi_by_region.get((rx, rz), ()):
                if p["id"] in seen:
                    continue
                seen.add(p["id"])
                key = ("poi", p["id"])
                bp = ctx.bps.get(key)
                if bp is None:
                    bp = poi_blueprint(p)
                    ctx.bps[key] = bp
                if bp is None:
                    continue
                # the footprint as rotated into the world (a site need not be square)
                fw, fd = (bp.d, bp.w) if p["rot"] & 1 else (bp.w, bp.d)
                ox, oz = p["x"] - fw // 2, p["z"] - fd // 2
                if ox - 4 > x1 or ox + fw + 4 < x0 or oz - 4 > z1 or oz + fd + 4 < z0:
                    continue
                _level(ch, x0, z0, ox, oz, fw, fd, p["y"], bp.meta.get("clear", 10), bp.meta.get("ground", GRASS),
                       bp.meta.get("no_level"))
                T1._stamp(ch, bp, ox, p["y"], oz, p["rot"], x0, z0, owner_key=p["id"])
                if x0 <= p["x"] <= x1 and z0 <= p["z"] <= z1:
                    ch.structures.append(p["id"])
                    ch.spawns.append({"type": "structure", "kind": p["kind"], "x": p["x"], "y": p["y"] + 1, "z": p["z"], "id": p["id"],
                                      "ancient": True})


def _level(ch, x0, z0, ox, oz, w, d, y, clear, ground, no_level=False):
    """Make room for a structure: clear what grows above its ground and fill hollows below it."""
    if no_level:
        return
    for x in range(ox - 1, ox + w + 1):
        for z in range(oz - 1, oz + d + 1):
            lx, lz = x - x0, z - z0
            if 0 <= lx < CS and 0 <= lz < CS:
                for yy in range(y + 1, min(H - 1, y + clear)):
                    cur = ch.get(lx, yy, lz)
                    if cur != AIR and cur != WATER_B:
                        ch.set(lx, yy, lz, AIR)
                for yy in range(y - 5, y + 1):
                    cur = ch.get(lx, yy, lz)
                    if cur in (AIR, WATER_B, SNOW_LAYER) or B.REPLACEABLE[cur] or cur in LEAF_IDS:
                        ch.set(lx, yy, lz, DIRT if yy < y else ground)


def _wild_structures(ctx, rx, rz):
    key = (rx, rz)
    s = ctx.wild2.get(key)
    if s is not None:
        return s
    rng = random.Random(hash64(ctx.seed, "wild2", rx, rz))
    wm = ctx.wm
    out = []
    pois = getattr(wm, "pois", ()) or ()
    rf = ctx.ruins                                   # world option: fewer or more ruins (1: as before)
    for k in range(4 if rf == 1.0 else max(1, int(round(4 * (0.4 + 0.6 * rf))))):
        x = rx * 256 + rng.randint(24, 232)
        z = rz * 256 + rng.randint(24, 232)
        if not (32 < x < wm.size - 32 and 32 < z < wm.size - 32):
            continue
        h, biome, info = wm.column(x, z)
        bname = BIOMES[biome]
        if h <= WATER + 1 or bname in ("ocean", "deep_ocean", "river", "beach", "tropical_beach"):
            continue
        if info and (info.get("site") is not None or info.get("road") is not None or info.get("water") is not None
                    or info.get("lava") is not None or info.get("ice")):
            continue
        if any((t["x"] - x) ** 2 + (t["z"] - z) ** 2 < (t["r"] * 1.6 + 30) ** 2 for t in ctx.towns):
            continue
        if any((p["x"] - x) ** 2 + (p["z"] - z) ** 2 < 70 ** 2 for p in pois):
            continue
        hs = [wm.column(x + dx, z + dz)[0] for dx in (-6, 6) for dz in (-6, 6)]
        if max(hs) - min(hs) > 3:
            continue
        roll = rng.random()
        if rf != 1.0 and rf < 1.0 and roll >= 0.25 and rng.random() > rf:
            continue                                 # (few ruins: most crumbling places are gone)
        if bname == "wasteland" or (roll < 0.25 and bname in ("savanna", "desert", "plains", "mountains", "badlands", "highlands")):
            kind = "camp"
        elif roll < 0.5:
            kind = "crypt"
        elif roll < 0.75:
            kind = "ruin"
        elif roll < 0.9:
            kind = "shrine"
        else:
            kind = "tower"
        out.append({"kind": kind, "x": x, "y": min(hs + [h]), "z": z, "rot": rng.randint(0, 3), "seed": rng.randint(0, 10 ** 9),
                    "biome": bname, "id": "w%d_%d_%d" % (rx, rz, k)})
    ctx.wild2[key] = out
    if len(ctx.wild2) > 200:
        ctx.wild2.popitem(last=False)
    return out


WILD_CULTURE = {"desert": "sun", "savanna": "sun", "badlands": "sun", "jungle": "verdant", "swamp": "verdant", "bamboo_forest": "neo",
                "cherry_grove": "neo", "taiga": "frost", "tundra": "frost", "snowy_taiga": "frost", "giant_taiga": "frost",
                "mountains": "stone", "snowy_peaks": "stone", "alpine_meadow": "stone", "highlands": "stone", "wasteland": "ashen",
                "volcanic": "ashen"}


def _wild_blueprint(ctx, st):
    key = ("wild2", st["id"])
    bp = ctx.bps.get(key)
    if bp is not None:
        return bp
    from ..build.mega import build_mega
    from ..build.house_engine import build_house
    from ..world.names import CULTURES
    kind = st["kind"]
    cult = WILD_CULTURE.get(st["biome"], "hearth")
    if cult not in CULTURES:
        cult = "hearth"
    if kind == "camp":
        bp = build_mega({"kind": "camp", "culture": "ashen", "tier": 0, "w": 17, "d": 17, "seed": st["seed"], "gen": 2})
    elif kind == "crypt":
        bp = build_mega({"kind": "crypt", "culture": cult, "tier": 1, "w": 7, "d": 7, "seed": st["seed"], "gen": 2})
    elif kind == "ruin":
        bp = build_house({"kind": "house", "culture": cult, "tier": 2, "w": 9, "d": 8, "seed": st["seed"], "ruined": True,
                          "residents": 0, "gen": 2})
    elif kind == "shrine":
        bp = build_mega({"kind": "shrine", "culture": cult, "tier": 1, "w": 9, "d": 9, "seed": st["seed"], "gen": 2})
    else:
        bp = build_mega({"kind": "watchtower", "culture": cult, "tier": 1, "w": 7, "d": 7, "seed": st["seed"], "gen": 2})
    ctx.bps[key] = bp
    return bp


def _wild(ctx, ch, x0, z0):
    x1, z1 = x0 + CS - 1, z0 + CS - 1
    for rx in range((x0 - 40) // 256, (x1 + 40) // 256 + 1):
        for rz in range((z0 - 40) // 256, (z1 + 40) // 256 + 1):
            for st in _wild_structures(ctx, rx, rz):
                if st["x"] + 40 < x0 or st["x"] - 40 > x1 or st["z"] + 40 < z0 or st["z"] - 40 > z1:
                    continue
                bp = _wild_blueprint(ctx, st)
                ox, oz = st["x"] - bp.w // 2, st["z"] - bp.d // 2
                _level(ch, x0, z0, ox, oz, bp.w, bp.d, st["y"], 9, GRASS)
                T1._stamp(ch, bp, ox, st["y"], oz, st["rot"], x0, z0, owner_key=st["id"])
                if x0 <= st["x"] <= x1 and z0 <= st["z"] <= z1:
                    ch.structures.append(st["id"])
                    ch.spawns.append({"type": "structure", "kind": st["kind"], "x": st["x"], "y": st["y"] + 1, "z": st["z"], "id": st["id"]})


# ================================================================================================ rock formations
FORM_REGION = 128


def _region_forms(ctx, rx, rz):
    """Natural arches, clusters of hoodoos and sea stacks in one 128-block region (worlds with land options only)."""
    key = (rx, rz)
    out = ctx.forms.get(key)
    if out is not None:
        ctx.forms.move_to_end(key)
        return out
    P = ctx.P
    wm = ctx.wm
    rng = random.Random(hash64(ctx.seed, "forms2", rx, rz))
    out = []
    pois = getattr(wm, "pois", ()) or ()
    for k in range(3):
        roll = rng.random()
        x = rx * FORM_REGION + rng.randint(14, FORM_REGION - 14)
        z = rz * FORM_REGION + rng.randint(14, FORM_REGION - 14)
        if not (40 < x < wm.size - 40 and 40 < z < wm.size - 40):
            continue
        h, biome, info = wm.column(x, z)
        if info and any(info.get(q) is not None for q in ("site", "road", "lava", "ice")):
            continue
        if any((t["x"] - x) ** 2 + (t["z"] - z) ** 2 < (t["r"] * 1.5 + 24) ** 2 for t in ctx.town_near(x, z)):
            continue
        if any((p["x"] - x) ** 2 + (p["z"] - z) ** 2 < 48 ** 2 for p in pois if abs(p["x"] - x) < 60 and abs(p["z"] - z) < 60):
            continue
        bname = BIOMES[biome]
        water = info.get("water") if info else None
        f = None
        if P["arches"] and water is None and h > WATER + 2 and bname in ("badlands", "desert", "savanna", "highlands") and roll < 0.3 * P["arches"]:
            a = rng.random() * math.pi
            span = rng.randint(10, 18)
            dx, dz = math.cos(a), math.sin(a)
            ha = wm.column(x - dx * span * 0.5, z - dz * span * 0.5)
            hb = wm.column(x + dx * span * 0.5, z + dz * span * 0.5)
            if any(c[2] and (c[2].get("water") is not None or c[2].get("site") is not None or c[2].get("road") is not None) for c in (ha, hb)):
                continue
            y0 = min(ha[0], hb[0], h)
            if max(ha[0], hb[0], h) - y0 > 6:
                continue
            f = {"kind": "arch", "x": x, "z": z, "y": y0, "a": a, "span": span, "rise": rng.randint(7, 12), "thick": rng.randint(2, 3),
                 "w": rng.randint(2, 4), "off": rng.randint(0, 11)}
        elif P["hoodoos"] and water is None and h > WATER + 2 and bname in ("badlands", "desert") and roll < 0.75:
            pillars = []
            for _ in range(rng.randint(3, 7)):
                px, pz = x + rng.randint(-7, 7), z + rng.randint(-7, 7)
                c = wm.column(px, pz)
                if c[2] and (c[2].get("water") is not None or c[2].get("site") is not None or c[2].get("road") is not None):
                    continue
                pillars.append((px, pz, c[0], rng.uniform(0.7, 1.5), rng.randint(4, 10)))
            if pillars:
                f = {"kind": "hoodoos", "x": x, "z": z, "pillars": pillars, "off": rng.randint(0, 11)}
        elif P["stacks"] and water is None and WATER - 9 < h < WATER - 1 and roll < 0.6 * P["stacks"]:
            f = {"kind": "stack", "x": x, "z": z, "y": h, "r": rng.uniform(1.6, 3.6), "top": WATER + rng.randint(5, 15),
                 "seed": rng.randint(0, 10 ** 6), "biome": bname}
        if f is not None:
            out.append(f)
    ctx.forms[key] = out
    if len(ctx.forms) > 400:
        ctx.forms.popitem(last=False)
    return out


def _band(y, off):
    return TERRA_BANDS[((y + off) // 2) % len(TERRA_BANDS)]


def _formations(ctx, ch, x0, z0):
    x1, z1 = x0 + CS - 1, z0 + CS - 1
    for rx in range((x0 - 30) // FORM_REGION, (x1 + 30) // FORM_REGION + 1):
        for rz in range((z0 - 30) // FORM_REGION, (z1 + 30) // FORM_REGION + 1):
            for f in _region_forms(ctx, rx, rz):
                if f["x"] + 26 < x0 or f["x"] - 26 > x1 or f["z"] + 26 < z0 or f["z"] - 26 > z1:
                    continue
                k = f["kind"]
                if k == "arch":
                    _arch(ch, x0, z0, f)
                elif k == "hoodoos":
                    for (px, pz, gy, r, ht) in f["pillars"]:
                        _pillar(ch, x0, z0, px, pz, gy, r, ht, f["off"])
                elif k == "stack":
                    _stack(ctx, ch, x0, z0, f)


def _arch(ch, x0, z0, f):
    """A natural stone arch: two legs on the ground and a band of banded rock curving between them, open beneath."""
    dx, dz = math.cos(f["a"]), math.sin(f["a"])
    half = f["span"] * 0.5
    rise, thick, hw, y0, off = f["rise"], f["thick"], f["w"] * 0.5, f["y"], f["off"]
    leg = 2.2
    for lx in range(CS):
        wx = x0 + lx
        for lz in range(CS):
            wz = z0 + lz
            ox, oz = wx + 0.5 - f["x"], wz + 0.5 - f["z"]
            u = ox * dx + oz * dz
            w = -ox * dz + oz * dx
            if abs(w) > hw + 0.25 * (1.0 - min(1.0, abs(u) / (half + leg))) or abs(u) > half + leg:
                continue
            t = min(1.0, abs(u) / half)
            yc = y0 + rise * math.sqrt(max(0.0, 1.0 - t * t))
            top = int(round(yc)) + thick - 1
            bottom = int(round(yc)) if abs(u) < half - leg else y0 - 2      # the legs stand on the ground
            for y in range(max(2, bottom), min(H - 3, top) + 1):
                ch.set(lx, y, lz, _band(y, off))


def _pillar(ch, x0, z0, px, pz, gy, r, ht, off):
    """A hoodoo: a slender column of soft banded rock under a cap of harder stone."""
    for lx in range(max(0, int(px - r - 2) - x0), min(CS - 1, int(px + r + 2) - x0) + 1):
        for lz in range(max(0, int(pz - r - 2) - z0), min(CS - 1, int(pz + r + 2) - z0) + 1):
            d = math.hypot(lx + x0 + 0.5 - px - 0.5, lz + z0 + 0.5 - pz - 0.5)
            if d <= r:
                for y in range(max(2, gy - 2), min(H - 3, gy + ht) + 1):
                    ch.set(lx, y, lz, _band(y, off))
            if d <= r + 1.1 and gy + ht + 1 < H - 3:
                ch.set(lx, gy + ht + 1, lz, SANDSTONE)


def _stack(ctx, ch, x0, z0, f):
    """A sea stack: a pillar of rock standing in the shallows, green on top."""
    rk = random.Random(f["seed"])
    rock = BASALT if f["biome"] in ("volcanic",) or ctx.P["volcanoes"] else (SANDSTONE if f["biome"] in ("tropical_beach", "beach") and rk.random() < 0.5 else STONE)
    for lx in range(max(0, int(f["x"] - f["r"] - 3) - x0), min(CS - 1, int(f["x"] + f["r"] + 3) - x0) + 1):
        for lz in range(max(0, int(f["z"] - f["r"] - 3) - z0), min(CS - 1, int(f["z"] + f["r"] + 3) - z0) + 1):
            wx, wz = lx + x0, lz + z0
            d = math.hypot(wx + 0.5 - f["x"], wz + 0.5 - f["z"]) + (hash01(f["seed"], wx, wz, "stk") - 0.5) * 1.2
            if d > f["r"]:
                continue
            top = f["top"] - int(max(0.0, d - f["r"] * 0.6) * 1.5)
            for y in range(max(2, f["y"] - 1), min(H - 3, top) + 1):
                ch.set(lx, y, lz, rock)
            if top < H - 3 and rock != BASALT:
                ch.set(lx, top, lz, GRASS if hash01(f["seed"], wx, wz, "stg") < 0.7 else MOSS)


def _spawns(ctx, ch, x0, z0, surf_y, water_lv, biome_n, town_col):
    """Now and then a chunk is home to one group of its biome's animals - a herd, a pack, a flock, a pair or a loner,
    as many as the species keeps together (fauna.py).  The records carry the group's key; the creature simulation
    takes them once and keeps the animals from then on (sentient/sim/creatures.py)."""
    rng = random.Random(hash64(ctx.seed, "fauna2", ch.cx, ch.cz))
    if rng.random() > 0.24:
        return
    lx, lz = rng.randint(2, 13), rng.randint(2, 13)
    if town_col[lx][lz] is not None:
        return
    fauna = FAUNA.get(biome_n[lx][lz]) or []
    if not fauna:
        return
    sp = _choose(rng, fauna)
    wl = water_lv[lx][lz]
    if FA.lives_in_water(sp):
        if wl is None:
            return
        y = wl - 1
    else:
        if wl is not None:
            return
        y = surf_y[lx][lz] + 1
    lo, hi = FA.group_range(sp)
    n = rng.randint(lo, hi)
    spread = 1.5 + n * 0.3
    for i in range(n):
        ch.spawns.append({"type": "creature", "species": sp, "x": x0 + lx + rng.uniform(-spread, spread) + 0.5, "y": y,
                          "z": z0 + lz + rng.uniform(-spread, spread) + 0.5, "group": "%d,%d" % (ch.cx, ch.cz)})
