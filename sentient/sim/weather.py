"""Dynamic weather: air masses, fronts, wind, humidity, clouds, rain, storms and blizzards, and what they leave
on the ground (snow, wet surfaces, ice).

A coarse grid (cells of 128 blocks) carries temperature, humidity, pressure,
cloud cover, precipitation and wind.  Air masses (warm-moist maritime, cold-
dry continental/polar, hot-dry tropical continental) drift with the
prevailing winds and imprint their anomalies on the cells they cover.
Fronts form where the temperature gradient between neighbouring cells is
steep; lifting along fronts, mountains (orographic) and afternoon heating
(convection) condense humidity into cloud and precipitation.  Cyclones are
low-pressure vortices that strengthen wind and rain; when it is cold they
become blizzards.

The same grid keeps what the weather leaves behind: a regional snow depth (in snow layers, eighths of a block)
that grows while it snows - faster the colder it is - and shrinks while it is warm (faster in sun and rain), how
wet the ground is, and how long it has been freezing (frost, which turns still water to ice).  Snow is laid in
the loaded chunks from that depth, column by column, by a fixed threshold per column (smooth patches of 8 blocks
with a little jitter): as the depth grows more columns pass their threshold, so the cover spreads evenly over
the land and then deepens; as it shrinks the snow goes the same way.  Snow lies only on the topmost block of a
column (where the sky reaches: never inside a building - snow a roof is built over goes), as a thin layer on
leaves, never in hot lands, and deeper in cold ones and up high.  The browser draws the same cover with the same
thresholds (world.js snowThreshold), so the white on the ground and the snow blocks go together.  Everything is
saved in weather.json and restored exactly.

The snow and ice in the world follow from those fields, so they are not what keeps a chunk on disk: the weather's
edits do not mark a chunk touched (world.UNTRACKED), and a chunk is laid with its snow as it is generated or read
back (prepare_chunk, before anyone sees it) - a chunk saved for other reasons keeps its snow, ice and buried plants
in its file as well.  The weather never wakes the water (interact.py), and still water never freezes round a body.
"""
import math
import os
import random
import time
from array import array
from collections import deque

from ..core.rng import hash64, clamp
from ..persist import writer
from ..world import blocks as B
from ..world.chunk import H
from ..world.worldmap import BIOMES, SEA
from .world import untracked

CELL = 128
SNOW = B.bid("snow_layer")
_SNOW_BYTES = array("H", [SNOW]).tobytes()      # a snow layer's id as it lies in a chunk's ids (Weather._orphans)
ICE = B.bid("ice")
WATER = B.bid("water")
STONE = B.bid("stone")
SEASON_TEMP = [(0.0, 3.0), (8.0, 4.0), (-1.0, 3.0), (-12.0, 4.0)]  # (offset, north-south amplitude extra) spring..winter
SAVE_VERSION = 2
WEATHER_ICE = 1          # meta of ice the weather made (it thaws again); generated and placed ice has meta 0

# -- how snow lies, per biome: (snow factor, deepest snow meta).  The factor scales the regional depth: 0 means it
# never lies there (hot lands), more than 1 means it piles up faster and stays longer (cold lands).  Mirrored in
# the browser (world.js BIOME_LOOK) - keep the two in step.
SNOW_LOOK = {
    "desert": (0.0, 0), "savanna": (0.0, 0), "jungle": (0.0, 0), "badlands": (0.0, 0), "tropical_beach": (0.0, 0),
    "bamboo_forest": (0.0, 0), "volcanic": (0.15, 1), "beach": (0.6, 2), "wasteland": (0.6, 2), "swamp": (0.8, 3),
    "ocean": (0.8, 2), "deep_ocean": (0.8, 2), "river": (1.0, 3), "plains": (1.0, 3), "meadow": (1.0, 3),
    "forest": (1.0, 3), "birch_forest": (1.0, 3), "dark_forest": (0.9, 3), "autumn_forest": (1.0, 3),
    "cherry_grove": (0.95, 3), "highlands": (1.1, 3), "taiga": (1.3, 4), "giant_taiga": (1.2, 4),
    "alpine_meadow": (1.3, 4), "mountains": (1.3, 4), "snowy_taiga": (1.5, 4), "tundra": (1.5, 4), "snowy_peaks": (1.5, 4),
}
SNOW_F = [SNOW_LOOK.get(b, (1.0, 3))[0] for b in BIOMES] + [1.0] * (256 - len(BIOMES))
SNOW_MAX = [SNOW_LOOK.get(b, (1.0, 3))[1] for b in BIOMES] + [3] * (256 - len(BIOMES))
# how readily still water freezes (oceans hardly, hot lands never)
ICE_F = [0.0 if SNOW_F[i] == 0.0 else (0.3 if i < len(BIOMES) and BIOMES[i] in ("ocean", "deep_ocean") else 1.0)
         for i in range(256)]
_BID = {b: i for i, b in enumerate(BIOMES)}
# snow the world generators lay that never melts: the snowy lands, and high ground in some others (version 1 laid a
# hairline on the tundra and up high, version 2 a full layer)
PERM_ALWAYS = {2: {"snowy_taiga": 1, "tundra": 1, "snowy_peaks": 2}, 1: {"tundra": 0, "snowy_peaks": 1}}
PERM_HIGH = {2: (96, ("alpine_meadow", "mountains", "taiga", "giant_taiga"), 1), 1: (86, ("taiga", "mountains"), 0)}

# -- what snow can lie on (the top block of a column).  1: a full flat top (ground, roofs, rock), 2: leaves (a thin
# layer only), 3: still water (freezes), 4: ice the weather made (thaws).  Stairs, slabs, fences, plants on them and
# everything else that is not flat on top hold no snow.
_SUPPORT = [0] * B.NUM_BLOCKS
for _b in B.BLOCKS:
    _i, _sh = _b["id"], _b["shape"]
    if _i in (0, SNOW, ICE) or _b["name"] in ("lava", "cactus", "farmland"):
        continue
    if B.IS_LEAVES[_i]:
        _SUPPORT[_i] = 2
    elif _i == WATER:
        _SUPPORT[_i] = 3
    elif _sh in ("cube", "station", "counter_cube") and _b["solid"]:
        _SUPPORT[_i] = 1
    elif _sh == "farmland" and _b["name"] == "path":
        _SUPPORT[_i] = 1
# wild ground cover the snow buries (and gives back when it melts); grass_tip is the upper half of tall grass
_COVER = set()
for _n in ("tall_grass", "fern", "grass_tip", "dead_bush", "flower", "leaf_litter", "moss_carpet", "pebbles"):
    if _n in B.BY_NAME:
        _COVER.add(B.bid(_n))
GRASS_TIP = B.BY_NAME["grass_tip"]["id"] if "grass_tip" in B.BY_NAME else -1
# a roof keeps the rain off: anything opaque, and solid flat blocks that let light through (glass, slabs, stairs)
ROOF = [bool(b["opaque"] or (b["solid"] and b["shape"] in ("cube", "slab", "stairs", "station"))) and not B.IS_LEAVES[b["id"]]
        for b in B.BLOCKS]

SYNC_BUDGET = 0.003      # seconds of game-thread time per tick for laying and melting snow
SYNC_EDITS = 260         # block changes per tick (soft: a chunk is always finished)
SYNC_EVERY = (60, 140, 300)    # a chunk is brought up to date at most every this many ticks: within 2 chunks of the
                               # player, within 5, farther (each update re-meshes the chunk in the browser)
UNDER_ICE = 12           # someone who breathes air this far under a surface of still water keeps it open over them


# -- the per-column snow threshold: the same integer hash and value noise run in the browser (world.js), so the
# white on the ground and the snow blocks agree column for column
def _h32(x, z, s):
    h = (x * 374761393 + z * 668265263 + s * 2246822519) & 0xffffffff
    h = ((h ^ (h >> 13)) * 1274126177) & 0xffffffff
    return h ^ (h >> 16)


def _u01(h):
    return (h & 0xffffff) / 16777216.0


def _vnoise8(x, z, s):
    """Value noise on a lattice of 8 blocks, at integer column (x, z): smooth patches."""
    gx, gz = x >> 3, z >> 3
    fx, fz = (x & 7) / 8.0, (z & 7) / 8.0
    u = fx * fx * (3.0 - 2.0 * fx)
    v = fz * fz * (3.0 - 2.0 * fz)
    a, b = _u01(_h32(gx, gz, s)), _u01(_h32(gx + 1, gz, s))
    c, d = _u01(_h32(gx, gz + 1, s)), _u01(_h32(gx + 1, gz + 1, s))
    ab = a + (b - a) * u
    cd = c + (d - c) * u
    return ab + (cd - ab) * v


def snow_threshold(x, z):
    """Snow depth (layers) at which column (x, z) gets its first layer: 0.15 .. 1.0."""
    return 0.15 + 0.7 * _vnoise8(x, z, 1) + 0.15 * _u01(_h32(x, z, 2))


def ice_threshold(x, z):
    """Frost at which still water in column (x, z) freezes: 0.5 .. 1.9."""
    return 0.5 + 1.2 * _vnoise8(x, z, 3) + 0.2 * _u01(_h32(x, z, 4))


def altitude_factor(y):
    """Snow lies deeper and longer up high."""
    return 1.0 + clamp((y - 80) / 30.0) * 0.5


class AirMass:
    __slots__ = ("x", "z", "r", "dt", "dh", "kind", "age", "life")

    def __init__(self, x, z, r, dt, dh, kind, life):
        self.x, self.z, self.r, self.dt, self.dh, self.kind, self.age, self.life = x, z, r, dt, dh, kind, 0.0, life

    def to_json(self):
        return [self.x, self.z, self.r, self.dt, self.dh, self.kind, self.age, self.life]

    @classmethod
    def from_json(cls, d):
        m = cls(d[0], d[1], d[2], d[3], d[4], d[5], d[7])
        m.age = d[6]
        return m


class Cyclone:
    __slots__ = ("x", "z", "r", "strength", "vx", "vz", "age", "life")

    def __init__(self, x, z, r, strength, vx, vz, life):
        self.x, self.z, self.r, self.strength, self.vx, self.vz, self.age, self.life = x, z, r, strength, vx, vz, 0.0, life

    def to_json(self):
        return [self.x, self.z, self.r, self.strength, self.vx, self.vz, self.age, self.life]

    @classmethod
    def from_json(cls, d):
        c = cls(d[0], d[1], d[2], d[3], d[4], d[5], d[7])
        c.age = d[6]
        return c


class Weather:
    def __init__(self, session):
        self.s = session
        wm = session.wm
        self.size = wm.size
        self.gen = int(getattr(wm, "version", 1) or 1)
        # (the largest worlds: coarser weather cells, so the whole grid stays 64 x 64 and an update stays cheap)
        self.cell = CELL if self.size <= 8192 else CELL * (self.size // 8192)
        self.G = max(8, self.size // self.cell)
        self.rng = random.Random(hash64(session.seed, "weather"))
        G = self.G
        self.base_t = [0.0] * (G * G)
        self.base_h = [0.0] * (G * G)
        self.elev = [0.0] * (G * G)
        self.ocean = [False] * (G * G)
        big_grid = wm.grid if (self.size >= 16384 and getattr(wm, "grid", None)) else None
        for gz in range(G):
            for gx in range(G):
                x, z = gx * self.cell + self.cell // 2, gz * self.cell + self.cell // 2
                t01, h01 = wm.climate_at(x, z)
                if big_grid is not None:
                    gG, gc = big_grid["G"], int(getattr(wm, "grid_cell", 64))
                    gi = min(gG - 1, z // gc) * gG + min(gG - 1, x // gc)
                    h, biome = big_grid["h"][gi], big_grid["b"][gi]     # (the largest worlds: the map's own grid)
                else:
                    h, biome, info = wm.column(x, z)
                i = gz * G + gx
                bname = BIOMES[biome]
                self.base_t[i] = -14.0 + t01 * 44.0
                self.base_h[i] = clamp(h01 * 0.9 + (0.2 if bname in ("ocean", "deep_ocean", "swamp", "jungle") else 0.0)
                                       - (0.25 if bname in ("desert", "wasteland") else 0.0))
                self.elev[i] = max(0.0, h - SEA)
                self.ocean[i] = bname in ("ocean", "deep_ocean")
        self.temp = [0.0] * (G * G)
        self.hum = list(self.base_h)
        self.cloud = [0.2] * (G * G)
        self.precip = [0.0] * (G * G)
        self.press = [1013.0] * (G * G)
        self.wind = [(0.0, 0.0)] * (G * G)
        self.front = [0.0] * (G * G)
        # what the weather leaves on the ground
        self.snow = [0.0] * (G * G)       # snow depth, layers (eighths of a block)
        self.wet = [0.0] * (G * G)        # how wet the ground is, 0..1
        self.frost = [0.0] * (G * G)      # how long and hard it has been freezing (ice on still water)
        self.masses = []
        self.cyclones = []
        self.timer = 0.0
        self.lightning = []
        self.snow_timer = 0.0
        self.override = None          # admin forced weather {"kind": "clear"/"rain"/"storm"/"snow"/"blizzard"/"fog"/"overcast", "until": t}
        # laying snow in the loaded chunks
        self._queue = deque()
        self._queue_t = -1e9
        self._pcc = (0, 0)
        self._synced = {}             # chunk key -> (signature, when)
        self._thr = {}                # chunk key -> (snow thresholds, ice thresholds) per column
        self._prepared = {}           # chunk key -> signature it was laid at as it arrived (None: water left to freeze)
        self._covered = set()         # columns (x, z) something that keeps the sky off went up in: snow under it goes
        self.stats = {"edits": 0, "chunks": 0, "ms": 0.0}
        self._spawn_initial()
        self.update(0.0)
        self._spin_up()
        # snow laid on chunks as they arrive (before anyone sees them), a fresh look at those that arrive, and at the
        # columns a roof goes up over
        w = session.world
        if hasattr(w, "prepare"):
            w.prepare.append(self.prepare_chunk)
        w.listeners.append(self._on_block)
        hooks = getattr(session, "chunk_hooks", None)
        if hooks is not None:
            hooks.append(self._on_chunk)

    # ------------------------------------------------------------------
    def _spawn_initial(self):
        for _ in range(7):
            self._spawn_mass()
        for _ in range(2):
            self._spawn_cyclone()

    def _spin_up(self):
        """A new world (or one saved before the weather kept its ground state) starts with the snow and ice its
        climate has been building: cold lands are already white."""
        for i in range(self.G * self.G):
            t = self.temp[i]
            if t < -1.0:
                self.snow[i] = min(3.0, (-1.0 - t) * 0.4)
                self.frost[i] = min(3.0, (-1.0 - t) * 0.3)

    def _spawn_mass(self):
        r = self.rng
        kinds = [("maritime", 2.0, 0.25), ("continental", -4.0, -0.2), ("polar", -10.0, -0.1), ("tropical", 7.0, -0.15),
                 ("monsoon", 4.0, 0.35)]
        kind, dt, dh = r.choice(kinds)
        x = r.uniform(0, self.size)
        z = r.uniform(0, self.size)
        if kind == "polar":
            z = r.uniform(0, self.size * 0.3)
        if kind == "tropical":
            z = r.uniform(self.size * 0.6, self.size)
        self.masses.append(AirMass(x, z, r.uniform(500, 1100), dt * r.uniform(0.7, 1.3), dh * r.uniform(0.6, 1.4), kind,
                                   r.uniform(1500, 5000)))

    def _spawn_cyclone(self):
        r = self.rng
        self.cyclones.append(Cyclone(r.uniform(-200, self.size * 0.3), r.uniform(self.size * 0.15, self.size * 0.85),
                                     r.uniform(260, 520), r.uniform(0.4, 1.0), r.uniform(3, 7), r.uniform(-1.5, 1.5),
                                     r.uniform(900, 2600)))

    def prevailing(self, z):
        """Westerlies in the temperate middle, easterly trade winds in the hot south, polar easterlies in the north (blocks/s)."""
        lat = z / self.size
        if lat < 0.22:
            return (-2.5, 0.4)
        if lat > 0.78:
            return (-3.0, -0.3)
        return (4.0, 0.0)

    # ------------------------------------------------------------------
    def step(self, dt):
        self.timer += dt
        if self.timer >= 2.0:
            gdt = self.timer * self.s.clock.scale
            self.timer = 0.0
            self.update(gdt)
        self._lay_snow()
        if self.lightning:
            self.lightning = [l for l in self.lightning if self.s.clock.t - l[3] < 2.0]

    def update(self, gdt):
        G = self.G
        r = self.rng
        clock = self.s.clock
        season = clock.season_index
        sp = clock.season_progress
        # blend into the next season so the seasons change gradually
        nxt = (season + 1) % 4
        k = max(0.0, sp - 0.7) / 0.3 if clock.season_lock is None else 0.0
        soff = SEASON_TEMP[season][0] * (1 - k) + SEASON_TEMP[nxt][0] * k
        diurnal = math.sin((clock.time_of_day - 0.3) * math.tau) * 5.0
        # air masses drift
        for m in self.masses:
            u, v = self.prevailing(m.z)
            m.x += u * gdt * 0.6
            m.z += v * gdt * 0.6
            m.age += gdt
        self.masses = [m for m in self.masses if m.age < m.life and -1200 < m.x < self.size + 1200]
        while len(self.masses) < 7:
            self._spawn_mass()
            m = self.masses[-1]
            u, _ = self.prevailing(m.z)
            m.x = -m.r if u > 0 else self.size + m.r
        for c in self.cyclones:
            c.x += c.vx * gdt * 0.5
            c.z += c.vz * gdt * 0.5
            c.age += gdt
        self.cyclones = [c for c in self.cyclones if c.age < c.life and -800 < c.x < self.size + 800]
        if len(self.cyclones) < 3 and r.random() < 0.002 * gdt:
            self._spawn_cyclone()
        ov = self.override if (self.override and self.override.get("until", 1e18) > clock.t) else None
        # cell fields
        for gz in range(G):
            for gx in range(G):
                i = gz * G + gx
                x, z = gx * self.cell + self.cell // 2, gz * self.cell + self.cell // 2
                lat = z / self.size
                t = self.base_t[i] + soff * (1.25 - lat * 0.5) + diurnal - self.elev[i] * 0.09
                h = self.base_h[i]
                for m in self.masses:
                    d = math.hypot(x - m.x, z - m.z)
                    if d < m.r:
                        w = 1.0 - d / m.r
                        w = w * w * (3 - 2 * w)
                        t += m.dt * w
                        h += m.dh * w
                p = 1013.0
                wu, wv = self.prevailing(z)
                for c in self.cyclones:
                    d = math.hypot(x - c.x, z - c.z)
                    if d < c.r:
                        w = 1.0 - d / c.r
                        p -= 30.0 * c.strength * w
                        h += 0.3 * c.strength * w
                        # counter-clockwise rotation around the low
                        ang = math.atan2(z - c.z, x - c.x) + math.pi / 2
                        sp_ = 9.0 * c.strength * w * (d / c.r) * 2
                        wu += math.cos(ang) * sp_
                        wv += math.sin(ang) * sp_
                if self.ocean[i]:
                    h += 0.15
                self.temp[i] = t
                self.hum[i] = self.hum[i] * 0.7 + clamp(h) * 0.3
                self.press[i] = p
                self.wind[i] = (wu, wv)
        # fronts (temperature gradients), lift and precipitation
        for gz in range(G):
            for gx in range(G):
                i = gz * G + gx
                grad = 0.0
                for (ox, oz) in ((1, 0), (0, 1), (-1, 0), (0, -1)):
                    jx, jz = gx + ox, gz + oz
                    if 0 <= jx < G and 0 <= jz < G:
                        grad = max(grad, abs(self.temp[i] - self.temp[jz * G + jx]))
                self.front[i] = clamp((grad - 2.5) / 6.0)
                lift = self.front[i] * 0.6 + max(0.0, (1013.0 - self.press[i]) / 30.0) * 0.7
                # orographic: wind blowing toward higher ground
                wu, wv = self.wind[i]
                ux, uz = (1 if wu > 0 else -1), (1 if wv > 0 else -1)
                jx, jz = clamp(gx + ux, 0, G - 1), clamp(gz + uz, 0, G - 1)
                rise = self.elev[int(jz) * G + int(jx)] - self.elev[i]
                lift += clamp(rise / 30.0) * 0.4
                # convection on warm humid afternoons
                if self.temp[i] > 22:
                    lift += (self.temp[i] - 22) / 20.0 * self.hum[i] * 0.6
                need = 0.55 - lift * 0.35
                cloud = clamp((self.hum[i] - need + 0.15) * 2.2 + lift * 0.25)
                self.cloud[i] = self.cloud[i] * 0.6 + cloud * 0.4
                pr = clamp((self.hum[i] - need) * 2.5 * (0.5 + lift))
                if self.cloud[i] < 0.55:
                    pr *= 0.2
                self.precip[i] = self.precip[i] * 0.5 + pr * 0.5
                # rain dries the air
                self.hum[i] = clamp(self.hum[i] - self.precip[i] * 0.02 * max(1.0, gdt / 10.0))
        if ov:
            kind = ov["kind"]
            for i in range(G * G):
                if kind == "clear":
                    self.cloud[i] *= 0.2
                    self.precip[i] = 0.0
                elif kind == "overcast":
                    self.cloud[i] = max(self.cloud[i], 0.92)
                    self.precip[i] = min(self.precip[i], 0.1)
                elif kind == "fog":
                    self.cloud[i] = min(max(self.cloud[i], 0.5), 0.7)
                    self.precip[i] = 0.0
                    self.hum[i] = max(self.hum[i], 0.97)
                elif kind in ("rain", "snow"):
                    self.cloud[i] = max(self.cloud[i], 0.85)
                    self.precip[i] = max(self.precip[i], 0.55)
                    if kind == "snow":
                        self.temp[i] = min(self.temp[i], -3.0)
                    else:
                        self.temp[i] = max(self.temp[i], 4.0)
                elif kind in ("storm", "blizzard"):
                    self.cloud[i] = 1.0
                    self.precip[i] = 1.0
                    wu, wv = self.wind[i]
                    self.wind[i] = (wu * 2.5 + 8, wv * 2.5)
                    if kind == "blizzard":
                        self.temp[i] = min(self.temp[i], -9.0)
                    else:
                        self.temp[i] = max(self.temp[i], 8.0)
        if gdt > 0:
            self._ground(gdt)
        # lightning in strong warm storms near the player
        px, py, pz = self.s.player.pos
        st = self.sample(px, pz)
        if st["precip"] > 0.7 and st["temp"] > 6 and r.random() < 0.08 * gdt:
            lx = px + r.uniform(-90, 90)
            lz = pz + r.uniform(-90, 90)
            self.lightning.append((lx, 0, lz, self.s.clock.t))
            self.s.app.broadcast({"t": "lightning", "x": lx, "z": lz, "d": math.hypot(lx - px, lz - pz)})
            if hasattr(self.s, "npcs"):
                self.s.npcs.hear_noise((lx, py + 30, lz), 1.0, "thunder", None)

    def _ground(self, gdt):
        """Snow depth, wetness and frost of every cell over gdt game seconds (one game hour is 50 s)."""
        gh = gdt / 50.0
        clock = self.s.clock
        sun = max(0.0, clock.sun()[0])
        for i in range(self.G * self.G):
            t, p = self.temp[i], self.precip[i]
            falling = p > 0.18
            snowing = falling and t < 0.5
            sleet = falling and 0.5 <= t < 2.0
            raining = falling and t >= 2.0
            sunny = sun * (1.0 - self.cloud[i])
            d = self.snow[i]
            acc = 0.0
            if snowing:
                acc = p * 1.8 * clamp((1.0 - t) / 2.0, 0.3, 1.0)       # dry cold snow piles up fastest
            elif sleet:
                acc = p * 0.3
            melt = 0.0
            if t > 0.3 and d > 0.0:
                melt = (0.18 + 0.11 * (t - 0.3)) * (1.0 + 0.8 * sunny) * (1.0 + (1.5 * p if (raining or sleet) else 0.0))
            nd = clamp(d + (acc - melt) * gh, 0.0, 8.0)
            melted = max(0.0, d - nd) if melt > 0 else 0.0
            self.snow[i] = nd
            # wet ground: rain and melting snow wet it; sun, warmth and wind dry it (slowly when freezing)
            w = self.wet[i]
            if raining:
                w += p * 1.5 * gh
            elif sleet:
                w += p * 0.8 * gh
            w += melted * 0.25
            if not (raining or sleet):
                speed = math.hypot(*self.wind[i])
                dry = (0.05 + 0.02 * max(0.0, t) + 0.25 * sunny + 0.01 * speed) * gh
                w -= dry * (0.3 if t < 0 else 1.0)
            self.wet[i] = clamp(w)
            # frost: degree-hours below freezing, thawing above
            f = self.frost[i]
            if t < -1.0:
                f += (-1.0 - t) * 0.08 * gh
            elif t > 0.5:
                f -= ((t - 0.5) * 0.15 + 0.02) * gh
            self.frost[i] = clamp(f, 0.0, 3.0)

    # ------------------------------------------------------------------
    def _field(self, arr, x, z):
        """Bilinear value of a cell field at (x, z), sampled exactly as sample() does."""
        G = self.G
        fx = clamp(x / self.cell - 0.5, 0, G - 1.001)
        fz = clamp(z / self.cell - 0.5, 0, G - 1.001)
        ix, iz = int(fx), int(fz)
        tx, tz = fx - ix, fz - iz
        a = arr[iz * G + ix]
        b_ = arr[iz * G + min(G - 1, ix + 1)]
        c = arr[min(G - 1, iz + 1) * G + ix]
        d = arr[min(G - 1, iz + 1) * G + min(G - 1, ix + 1)]
        return (a * (1 - tx) + b_ * tx) * (1 - tz) + (c * (1 - tx) + d * tx) * tz

    def sample(self, x, z):
        G = self.G
        fx = clamp(x / self.cell - 0.5, 0, G - 1.001)
        fz = clamp(z / self.cell - 0.5, 0, G - 1.001)
        ix, iz = int(fx), int(fz)
        tx, tz = fx - ix, fz - iz
        def bil(arr):
            a = arr[iz * G + ix]
            b_ = arr[iz * G + min(G - 1, ix + 1)]
            c = arr[min(G - 1, iz + 1) * G + ix]
            d = arr[min(G - 1, iz + 1) * G + min(G - 1, ix + 1)]
            return (a * (1 - tx) + b_ * tx) * (1 - tz) + (c * (1 - tx) + d * tx) * tz
        i = iz * G + ix
        wu, wv = self.wind[i]
        temp = bil(self.temp)
        precip = bil(self.precip)
        cloud = bil(self.cloud)
        speed = math.hypot(wu, wv)
        kind = "none"
        if precip > 0.18:
            kind = "snow" if temp < 0.5 else ("sleet" if temp < 2.0 else "rain")
        storm = clamp((precip - 0.6) * 2.5 + (speed - 8) / 10.0) if precip > 0.5 else 0.0
        return {"temp": round(temp, 1), "hum": round(bil(self.hum), 3), "cloud": round(cloud, 3), "precip": round(precip, 3),
                "kind": kind, "wind": [round(wu, 2), round(wv, 2)], "speed": round(speed, 2), "press": round(bil(self.press), 1),
                "front": round(self.front[i], 2), "storm": round(storm, 2),
                "blizzard": bool(kind == "snow" and speed > 9 and precip > 0.55), "fog": round(clamp(bil(self.hum) * 1.2 - 0.85 + (0.2 if self.s.clock.time_of_day < 0.3 else 0)), 2)}

    def state(self, pos):
        st = self.sample(pos[0], pos[2])
        st["label"] = self.describe(st)
        # the ground: snow depth (layers) and wetness here, and the snow depth of the 4 x 4 cells around (for the
        # browser's snow cover, which uses the same per-column thresholds as the snow blocks)
        st["snow"] = round(self._field(self.snow, pos[0], pos[2]), 3)
        st["wet"] = round(self._field(self.wet, pos[0], pos[2]), 3)
        G = self.G
        ix = int(clamp(pos[0] / self.cell - 0.5, 0, G - 1.001))
        iz = int(clamp(pos[2] / self.cell - 0.5, 0, G - 1.001))
        gx0, gz0 = max(0, min(G - 4, ix - 1)), max(0, min(G - 4, iz - 1))
        st["snowf"] = {"x0": gx0, "z0": gz0, "G": G, "cell": self.cell, "gen": self.gen,
                       "v": [round(self.snow[(gz0 + j) * G + gx0 + i], 3) for j in range(4) for i in range(4)]}
        return st

    def describe(self, st):
        if st["blizzard"]:
            return "Blizzard"
        if st["kind"] == "snow":
            return "Heavy snow" if st["precip"] > 0.6 else "Snowfall"
        if st["kind"] == "sleet":
            return "Sleet"
        if st["kind"] == "rain":
            if st["storm"] > 0.4:
                return "Thunderstorm"
            return "Heavy rain" if st["precip"] > 0.6 else "Rain"
        if st["fog"] > 0.4:
            return "Fog"
        if st["cloud"] > 0.75:
            return "Overcast"
        if st["cloud"] > 0.4:
            return "Cloudy"
        return "Clear"

    def _env_sample(self, x, z):
        """The few values of sample(x, z) that env_at uses (temp, speed, kind, storm), computed exactly as sample()
        computes them - env_at is asked for every person every tick, and the rest of sample() is wasted there."""
        G = self.G
        fx = clamp(x / self.cell - 0.5, 0, G - 1.001)
        fz = clamp(z / self.cell - 0.5, 0, G - 1.001)
        ix, iz = int(fx), int(fz)
        tx, tz = fx - ix, fz - iz
        i00 = iz * G + ix
        i01 = iz * G + min(G - 1, ix + 1)
        i10 = min(G - 1, iz + 1) * G + ix
        i11 = min(G - 1, iz + 1) * G + min(G - 1, ix + 1)
        arr = self.temp
        temp = (arr[i00] * (1 - tx) + arr[i01] * tx) * (1 - tz) + (arr[i10] * (1 - tx) + arr[i11] * tx) * tz
        arr = self.precip
        precip = (arr[i00] * (1 - tx) + arr[i01] * tx) * (1 - tz) + (arr[i10] * (1 - tx) + arr[i11] * tx) * tz
        wu, wv = self.wind[i00]
        speed = math.hypot(wu, wv)
        kind = "none"
        if precip > 0.18:
            kind = "snow" if temp < 0.5 else ("sleet" if temp < 2.0 else "rain")
        storm = clamp((precip - 0.6) * 2.5 + (speed - 8) / 10.0) if precip > 0.5 else 0.0
        return {"temp": round(temp, 1), "kind": kind, "speed": round(speed, 2), "storm": round(storm, 2)}

    def env_at(self, pos):
        st = self._env_sample(pos[0], pos[2])
        x, y, z = int(math.floor(pos[0])), int(math.floor(pos[1])), int(math.floor(pos[2]))
        sheltered = False
        w = self.s.world
        for yy in range(y + 2, min(127, y + 24)):
            v = w.get(x, yy, z)
            if v and ROOF[v]:
                sheltered = True
                break
        raining = st["kind"] in ("rain", "sleet") and not sheltered
        return {"temp_c": st["temp"] - (st["speed"] * 0.4 if not sheltered else 0), "wet": 0.6 if raining else 0.0,
                "raining": raining, "sheltered": sheltered, "storm": st["storm"]}

    # ------------------------------------------------------------------ snow and ice in the loaded chunks
    def _thresholds(self, cx, cz):
        """Snow and ice thresholds of every column of a chunk (index (lx << 4) | lz), as snow_threshold() and
        ice_threshold() give them - computed from the 3 x 3 lattice points the chunk spans, then kept."""
        key = (cx, cz)
        t = self._thr.get(key)
        if t is not None:
            return t
        x0, z0 = cx * 16, cz * 16
        gx0, gz0 = x0 >> 3, z0 >> 3
        out = []
        for (sn, sj, lo, span, jit) in ((1, 2, 0.15, 0.7, 0.15), (3, 4, 0.5, 1.2, 0.2)):
            lat = [[_u01(_h32(gx0 + i, gz0 + j, sn)) for j in range(3)] for i in range(3)]
            arr = [0.0] * 256
            for lx in range(16):
                x = x0 + lx
                i, fx = (x >> 3) - gx0, (x & 7) / 8.0
                u = fx * fx * (3.0 - 2.0 * fx)
                la, lb = lat[i], lat[i + 1]
                for lz in range(16):
                    z = z0 + lz
                    j, fz = (z >> 3) - gz0, (z & 7) / 8.0
                    v = fz * fz * (3.0 - 2.0 * fz)
                    a, b, c, d = la[j], lb[j], la[j + 1], lb[j + 1]
                    ab = a + (b - a) * u
                    cd = c + (d - c) * u
                    arr[(lx << 4) | lz] = lo + span * (ab + (cd - ab) * v) + jit * _u01(_h32(x, z, sj))
            out.append(arr)
        t = self._thr[key] = (out[0], out[1])
        return t

    def _signature(self, cx, cz, snow_f=None, frost_f=None):
        x, z = cx * 16 + 8, cz * 16 + 8
        return (int(self._field(self.snow if snow_f is None else snow_f, x, z) * 25),
                int(self._field(self.frost if frost_f is None else frost_f, x, z) * 12))

    def _lay_snow(self):
        """Bring the snow and ice of the loaded chunks in line with the regional depth, nearest chunks first, a few
        milliseconds per tick (a chunk whose depth has not changed since it was last brought up to date is skipped).
        Columns a roof went up over since the last tick are seen to first: the snow under it goes."""
        s = self.s
        w = s.world
        t0 = time.perf_counter()
        tick = s.tick_n
        edits = 0
        if self._covered:
            cols, self._covered = self._covered, set()
            by_chunk = {}
            for (x, z) in cols:
                by_chunk.setdefault((x >> 4, z >> 4), set()).add(((x & 15) << 4) | (z & 15))
            for key, only in by_chunk.items():
                c = w.chunks.get(key)
                if c is not None:
                    edits += self._sync(c, True, only=only)[0]
        if tick - self._queue_t >= 20:
            px, pz = s.player.pos[0], s.player.pos[2]
            pcx, pcz = int(math.floor(px)) >> 4, int(math.floor(pz)) >> 4
            with w.lock:
                keys = [k for k, c in w.chunks.items() if c.generated]
            keys.sort(key=lambda k: (k[0] - pcx) ** 2 + (k[1] - pcz) ** 2)
            self._queue = deque(keys)
            self._queue_t = tick
            self._pcc = (pcx, pcz)
            if len(self._thr) > 3000 or len(self._synced) > 3000:
                loaded = set(keys)
                thr = self._thr
                # (prepare_chunk may be adding to it from another thread meanwhile: walk a list of our own)
                self._thr = {k: thr[k] for k in keys if k in thr}
                self._synced = {k: v for k, v in self._synced.items() if k in loaded}
            if len(self._prepared) > 4096:
                self._prepared = {}               # (chunks prepared and never handed to the game: dropped, not lost)
        if not self._queue:
            if edits:
                self.stats["edits"] += edits
            return
        done = 0
        pcx, pcz = self._pcc
        while self._queue and edits < SYNC_EDITS and time.perf_counter() - t0 < SYNC_BUDGET:
            key = self._queue.popleft()
            c = w.chunks.get(key)
            if c is None:
                continue
            sig = self._signature(*key)
            prev = self._synced.get(key)
            if prev is not None:
                if prev[0] == sig:
                    continue
                far = max(abs(key[0] - pcx), abs(key[1] - pcz))
                if tick - prev[1] < SYNC_EVERY[0 if far <= 2 else (1 if far <= 5 else 2)]:
                    continue
            n, deferred = self._sync(c, True)
            edits += n
            # water left open round a swimmer: looked at again after the usual pause (a signature never matches None)
            self._synced[key] = (None if deferred else sig, tick)
            done += 1
        if done or edits:
            self.stats["edits"] += edits
            self.stats["chunks"] += done
        self.stats["ms"] = round(self.stats["ms"] * 0.95 + (time.perf_counter() - t0) * 1000 * 0.05, 3)

    def _on_chunk(self, c):
        """A chunk arrived (game thread, chunk_hooks).  One laid with its snow as it came (prepare_chunk) and that nothing
        can have changed since is up to date at the signature it was laid at; any other - one read from disk, which
        may still get a town's building work replayed into it, or one whose water is still to freeze - is brought up
        to date as soon as the sync reaches it."""
        key = (c.cx, c.cz)
        sig = self._prepared.pop(key, None)
        if sig is not None and not c.touched:
            self._synced[key] = (sig, self.s.tick_n)
        else:
            self._synced.pop(key, None)

    def _on_block(self, x, y, z, bid, meta, cause):
        """A block changed (World listener).  Something that keeps the sky off went up - a roof, the floor of a storey, a
        player's block on the snow: the snow under it goes at the next tick (_lay_snow)."""
        if bid and ROOF[bid] and not untracked(cause):
            self._covered.add((x, z))

    def prepare_chunk(self, c):
        """A chunk just generated or read from disk, before anyone can see it (World.prepare - on whatever thread
        delivers it): its snow is laid as the saved fields say, straight into the chunk.  The weather's edits do not
        keep a chunk on disk, so one that was only snowed on is generated afresh when it comes back - and comes back
        with exactly the snow (and the plants under it) and ice it had, without a flurry of edits.  Water someone is
        swimming in is left to freeze on the game thread once they have gone."""
        snow_f, frost_f = self.snow, self.frost
        sig = self._signature(c.cx, c.cz, snow_f, frost_f)
        deferred = self._sync(c, False, snow_f, frost_f)[1]
        self._prepared[(c.cx, c.cz)] = None if deferred else sig

    def target_meta(self, x, z, y, biome, kind=1):
        """The snow meta column (x, z) should carry on top of its supporting block at height y (kind 1: flat ground or
        roof, 2: leaves), or -1 for none - exactly what sync_chunk lays there."""
        f = SNOW_F[biome]
        m = -1
        if f > 0.0:
            d = self._field(self.snow, x + 0.5, z + 0.5) * f * altitude_factor(y)
            t = snow_threshold(x, z)
            if d >= t:
                m = min(SNOW_MAX[biome], 1 + int(d - t))
        m = max(m, self._perm(biome, y))
        if kind == 2 and m > 1:
            m = 1                       # a thin layer on leaves
        return m

    def _perm(self, biome, y):
        """Snow the world generator laid here that never melts (-1: none)."""
        if biome >= len(BIOMES):
            return -1
        name = BIOMES[biome]
        pa = PERM_ALWAYS.get(self.gen, PERM_ALWAYS[2])
        if name in pa:
            return pa[name]
        hy, names, m = PERM_HIGH.get(self.gen, PERM_HIGH[2])
        if name in names and y > hy:
            return m
        return -1

    def sync_chunk(self, c):
        """Lay, deepen, thin or melt the snow (and freeze or thaw still water) in one loaded chunk to match the regional
        depth, through World.set (the browsers hear of every change; it does not make the chunk touched).  Returns the
        number of blocks changed."""
        return self._sync(c, True)[0]

    def _sync(self, c, live, snow_f=None, frost_f=None, only=None):
        """sync_chunk's work.  live: a loaded chunk, through World.set; else (prepare_chunk) straight into a chunk nobody
        can see yet - the same blocks and tiles.  only: just these columns (index (lx << 4) | lz), and only the snow lying
        below their tops (a roof went up over them).  Returns (blocks changed, whether still water was left unfrozen
        for now because someone is swimming in it)."""
        w = self.s.world
        cx, cz = c.cx, c.cz
        x0, z0 = cx * 16, cz * 16
        if snow_f is None:
            snow_f = self.snow
        if frost_f is None:
            frost_f = self.frost
        d00, d10 = self._field(snow_f, x0 + 0.5, z0 + 0.5), self._field(snow_f, x0 + 15.5, z0 + 0.5)
        d01, d11 = self._field(snow_f, x0 + 0.5, z0 + 15.5), self._field(snow_f, x0 + 15.5, z0 + 15.5)
        f00, f10 = self._field(frost_f, x0 + 0.5, z0 + 0.5), self._field(frost_f, x0 + 15.5, z0 + 0.5)
        f01, f11 = self._field(frost_f, x0 + 0.5, z0 + 15.5), self._field(frost_f, x0 + 15.5, z0 + 15.5)
        thr_s, thr_i = self._thresholds(cx, cz)
        bio = c.biomes if c.biomes is not None and len(c.biomes) == 256 else None
        hm, ids, meta, tiles = c.heightmap, c.ids, c.meta, c.tiles
        gen = self.gen
        pa = PERM_ALWAYS.get(gen, PERM_ALWAYS[2])
        hy, hnames, hm_meta = PERM_HIGH.get(gen, PERM_HIGH[2])
        cause = ("weather", None)

        # one block changed, the same way in both modes: tile None keeps what is there, except that the snow's 'buried'
        # tile goes when the snow does (World.set does that for a loaded chunk)
        if live:
            def put(lx, y, lz, bid, m, tile=None):
                w.set(x0 + lx, y, z0 + lz, bid, m, cause, tile=tile)
        else:
            def put(lx, y, lz, bid, m, tile=None):
                i = ((lx << 4) | lz) * H + y
                old = ids[i]
                c.set(lx, y, lz, bid, m)
                if tile is not None:
                    c.set_tile(lx, y, lz, tile)
                elif old == SNOW and bid != SNOW:
                    tiles.pop(i, None)

        def want(col, lx, lz, sup_y):
            """The snow meta column col should carry on a support at height sup_y (-1: none) - before the thin layer on
            leaves.  (The main loop below has the same sum inline.)"""
            biome = bio[col] if bio is not None else 4
            ax, az = lx / 15.0, lz / 15.0
            m = -1
            f = SNOW_F[biome]
            if f > 0.0:
                depth = (d00 * (1 - ax) + d10 * ax) * (1 - az) + (d01 * (1 - ax) + d11 * ax) * az
                d = depth * f * altitude_factor(sup_y)
                t = thr_s[col]
                if d >= t:
                    m = min(SNOW_MAX[biome], 1 + int(d - t))
            if biome < len(BIOMES):
                name = BIOMES[biome]
                pm = pa.get(name, -1)
                if pm < 0 and name in hnames and sup_y > hy:
                    pm = hm_meta
                if pm > m:
                    m = pm
            return m

        edits = self._orphans(c, put, want, only)
        if only is not None:
            return edits, False
        deferred = False
        bodies = None
        for lx in range(16):
            ax = lx / 15.0
            for lz in range(16):
                col = (lx << 4) | lz
                y = hm[col]
                if y == 255 or y < 2 or y > H - 3:
                    continue
                base = col * H
                top = ids[base + y]
                biome = bio[col] if bio is not None else 4
                az = lz / 15.0
                x, z = x0 + lx, z0 + lz
                # where snow lies and what holds it up
                cur = -1
                buried = None
                if top == SNOW:
                    sy, sup_y = y, y - 1
                    cur = meta[base + y]
                    tl = tiles.get(base + y)
                    if tl and tl.get("type") == "buried":
                        buried = tl
                        sup_y = y - 1
                elif top in _COVER:
                    sy = y - 1 if (top == GRASS_TIP and ids[base + y - 1] in _COVER) else y
                    sup_y = sy - 1
                else:
                    sy, sup_y = y + 1, y
                sup = ids[base + sup_y]
                kind = _SUPPORT[sup] if sup < len(_SUPPORT) else 0
                if top == ICE and meta[base + y] == WEATHER_ICE:
                    kind = 4
                    sy, sup_y = y, y
                # still water freezes over, the weather's ice thaws
                if kind in (3, 4) and sup_y == y:
                    fr = ((f00 * (1 - ax) + f10 * ax) * (1 - az) + (f01 * (1 - ax) + f11 * ax) * az) * ICE_F[biome]
                    ti = thr_i[col]
                    # (a chunk coming back has no memory of which water froze: between thawing and freezing - frost
                    # within 0.1 under the threshold - it comes back frozen, rather than open under someone's feet)
                    if kind == 3 and top == WATER and (meta[base + y] & 15) == 0 and fr >= (ti if live else ti - 0.1):
                        # never round a body: not into the water someone (or a fish) is in, nor over the head of
                        # anyone who breathes air swimming under it - it freezes once they have gone
                        if bodies is None:
                            bodies = self._bodies(x0, z0)
                        if bodies and self._in_the_way(bodies, x, y, z):
                            deferred = True
                            continue
                        put(lx, y, lz, ICE, WEATHER_ICE)
                        edits += 1
                    elif kind == 4 and fr < ti - 0.1:
                        put(lx, y, lz, WATER, 0)
                        edits += 1
                    elif kind == 3 and fr < ti - 0.1:
                        # the weather's ice that water has since run over (in worlds from before the weather stopped
                        # waking the water, or poured from a bucket): it thaws all the same
                        yy = y - 1
                        while yy > 1 and ids[base + yy] == WATER and (meta[base + yy] & 15):
                            yy -= 1
                        if ids[base + yy] == ICE and meta[base + yy] == WEATHER_ICE:
                            put(lx, yy, lz, WATER, 0)
                            edits += 1
                    continue
                if kind not in (1, 2):
                    if cur < 0:
                        continue
                    kind = 1                    # snow already lying on something odd melts and deepens like ground snow
                # the snow this column should carry
                m = -1
                f = SNOW_F[biome]
                if f > 0.0:
                    depth = (d00 * (1 - ax) + d10 * ax) * (1 - az) + (d01 * (1 - ax) + d11 * ax) * az
                    d = depth * f * altitude_factor(sup_y)
                    t = thr_s[col]
                    if d >= t:
                        m = min(SNOW_MAX[biome], 1 + int(d - t))
                if biome < len(BIOMES):
                    name = BIOMES[biome]
                    pm = pa.get(name, -1)
                    if pm < 0 and name in hnames and sup_y > hy:
                        pm = hm_meta
                    if pm > m:
                        m = pm
                if kind == 2 and m > 1:
                    m = 1
                if m == cur:
                    continue
                if m >= 0:
                    if cur >= 0:
                        put(lx, sy, lz, SNOW, m)                            # deeper or thinner
                        edits += 1
                    elif sy == y + 1:
                        if sy < H - 1 and ids[base + sy] == 0:
                            put(lx, sy, lz, SNOW, m)                        # first snow on bare ground, a roof, leaves
                            edits += 1
                    else:
                        # wild plants and litter go under the snow; they come back when it melts
                        stack = [[ids[base + yy], meta[base + yy]] for yy in range(sy, y + 1)]
                        under = tiles.get(base + sy)
                        tile = {"type": "buried", "b": stack}
                        if under:
                            tile["t"] = under
                        for yy in range(y, sy, -1):
                            put(lx, yy, lz, 0, 0)
                            edits += 1
                        put(lx, sy, lz, SNOW, m, tile)
                        edits += 1
                elif cur >= 0:
                    # melted away: give back what lay under it
                    edits += self._melt(c, put, lx, sy, lz, buried)
        return edits, deferred

    @staticmethod
    def _melt(c, put, lx, y, lz, buried):
        """Snow at (lx, y, lz) melts: what it had buried comes back, the flower with its own tile (and genes).  Returns
        the blocks changed."""
        if buried and buried.get("b"):
            stack = buried["b"]
            put(lx, y, lz, stack[0][0], stack[0][1], buried.get("t"))
            n = 1
            base = ((lx << 4) | lz) * H
            for k, (bid, bm) in enumerate(stack[1:], 1):
                if y + k < H and c.ids[base + y + k] == 0:
                    put(lx, y + k, lz, bid, bm)
                    n += 1
            return n
        put(lx, y, lz, 0, 0)
        return 1

    def _orphans(self, c, put, want, only=None):
        """Snow lying below the top of its column - a roof, a storey or a block set over it, a building's work replayed
        into the chunk, a tree grown over it: under anything that keeps the sky off it melts at once (snow never lies
        inside a building), under anything else (leaves, a fence) once the snow here has gone.  only: the columns to look
        at (else every column with such snow - a quick count first: usually there is none).  Returns blocks changed."""
        ids, hm, tiles = c.ids, c.heightmap, c.tiles
        found = []
        if only is None:
            # (searched for as bytes - much quicker than the array's own count; no block id is near 0x1200, so the
            # pattern can't match across two ids)
            raw = ids.tobytes()
            n = raw.count(_SNOW_BYTES)
            if not n:
                return 0
            tops = 0
            for col in range(256):
                y = hm[col]
                if y != 255 and ids[col * H + y] == SNOW:
                    tops += 1
            if n <= tops:
                return 0                                   # every snow layer is the top of its column
            j = raw.find(_SNOW_BYTES)
            while j >= 0:
                col, y = divmod(j >> 1, H)
                if hm[col] != 255 and y < hm[col]:
                    found.append((col, y))
                j = raw.find(_SNOW_BYTES, j + 2)
        else:
            for col in only:
                top = hm[col]
                if top == 255:
                    continue
                base = col * H
                if SNOW not in ids[base + 1:base + top]:
                    continue
                for y in range(top - 1, 0, -1):
                    if ids[base + y] == SNOW:
                        found.append((col, y))
        edits = 0
        for col, y in found:
            base = col * H
            lx, lz = col >> 4, col & 15
            roofed = any(ROOF[b] for b in ids[base + y + 1:base + hm[col] + 1])
            if not roofed and want(col, lx, lz, y - 1) >= 0:
                continue                                   # under leaves or a fence, and still snowy here: it stays
            tl = tiles.get(base + y)
            edits += self._melt(c, put, lx, y, lz, tl if tl and tl.get("type") == "buried" else None)
        return edits

    def _bodies(self, x0, z0):
        """Everyone in or next to the chunk at (x0, z0) whom ice could shut in: (x, y, z, half width with a margin,
        height, breathes air) for the player, the people about and the animals (fish only mind their own cell).  (Also
        called by prepare_chunk off the game thread: the lists are copied in one go, the positions only read.)"""
        out = []
        lo_x, hi_x, lo_z, hi_z = x0 - 2, x0 + 18, z0 - 2, z0 + 18
        s = self.s
        p = getattr(s, "player", None)
        if p is not None:
            q = p.pos
            if lo_x <= q[0] <= hi_x and lo_z <= q[2] <= hi_z:
                out.append((q[0], q[1], q[2], 0.8, 1.8, True))       # (moved by the browser: a wider margin)
        npcs = getattr(s, "npcs", None)
        if npcs is not None:
            for n in list(npcs.active.values()):
                q = n.pos
                if getattr(n, "state", None) != "capsule" and lo_x <= q[0] <= hi_x and lo_z <= q[2] <= hi_z:
                    out.append((q[0], q[1], q[2], 0.5, 1.8, True))
        cr = getattr(s, "creatures", None)
        if cr is not None:
            for a in list(cr.items.values()):
                q = a.pos
                if lo_x <= q[0] <= hi_x and lo_z <= q[2] <= hi_z:
                    fish = a.model == "fish" or a.spec.get("move") == "swim"
                    out.append((q[0], q[1], q[2], min(a.w, 0.45) + 0.2, max(0.3, min(a.h, 1.9)), not fish))
        return out

    @staticmethod
    def _in_the_way(bodies, x, y, z):
        """Would ice in block (x, y, z) shut anyone in: a body in it, or one who breathes air in the water under it?"""
        for (bx, by, bz, half, h, air) in bodies:
            r = 0.5 + half
            if abs(bx - (x + 0.5)) < r and abs(bz - (z + 0.5)) < r and by < y + 0.95 and by + h > (y - UNDER_ICE if air else y):
                return True
        return False

    # ------------------------------------------------------------------
    def on_message(self, conn, msg):
        if msg.get("t") == "weather_set":
            kind = msg.get("kind")
            if kind == "auto":
                self.override = None
            elif kind:
                self.override = {"kind": kind, "until": self.s.clock.t + float(msg.get("seconds", 900))}
            # admin: lay snow (depth in layers) or wet the ground everywhere at once
            try:
                if msg.get("depth") is not None:
                    d = clamp(float(msg["depth"]), 0.0, 8.0)
                    self.snow = [d] * (self.G * self.G)
                    self._synced = {}
                if msg.get("wet") is not None:
                    self.wet = [clamp(float(msg["wet"]))] * (self.G * self.G)
            except (TypeError, ValueError):
                pass
            self.update(0.0)
            return True
        return False

    def debug(self):
        G = self.G
        return {"G": G, "masses": [{"x": round(m.x), "z": round(m.z), "r": round(m.r), "kind": m.kind, "dt": round(m.dt, 1)}
                                   for m in self.masses],
                "cyclones": [{"x": round(c.x), "z": round(c.z), "r": round(c.r), "s": round(c.strength, 2)} for c in self.cyclones],
                "cloud": [round(v, 2) for v in self.cloud], "precip": [round(v, 2) for v in self.precip],
                "temp": [round(v, 1) for v in self.temp], "front": [round(v, 2) for v in self.front],
                "snow": [round(v, 2) for v in self.snow], "wet": [round(v, 2) for v in self.wet],
                "frost": [round(v, 2) for v in self.frost], "lay": dict(self.stats)}

    def http_get(self, path, q):
        if path == "weather":
            return 200, self.debug(), "json"
        return None

    # ------------------------------------------------------------------ persistence
    def to_json(self):
        st = self.rng.getstate()
        return {"v": SAVE_VERSION, "G": self.G, "size": self.size,
                "temp": self.temp, "hum": self.hum, "cloud": self.cloud, "precip": self.precip, "press": self.press,
                "wind": [list(w) for w in self.wind], "front": self.front,
                "snow": self.snow, "wet": self.wet, "frost": self.frost,
                "masses": [m.to_json() for m in self.masses], "cyclones": [c.to_json() for c in self.cyclones],
                "timer": self.timer, "snow_timer": self.snow_timer, "override": self.override,
                "rng": [st[0], list(st[1]), st[2]]}

    def from_json(self, d):
        """Restore a saved state; anything missing or of the wrong shape keeps its fresh value."""
        G = self.G
        if not isinstance(d, dict) or int(d.get("G", -1)) != G:
            return False
        n = G * G

        def arr(key, cur):
            v = d.get(key)
            if isinstance(v, list) and len(v) == n:
                try:
                    return [float(x) for x in v]
                except (TypeError, ValueError):
                    return cur
            return cur
        self.temp = arr("temp", self.temp)
        self.hum = arr("hum", self.hum)
        self.cloud = arr("cloud", self.cloud)
        self.precip = arr("precip", self.precip)
        self.press = arr("press", self.press)
        self.front = arr("front", self.front)
        self.snow = arr("snow", self.snow)
        self.wet = arr("wet", self.wet)
        self.frost = arr("frost", self.frost)
        wv = d.get("wind")
        if isinstance(wv, list) and len(wv) == n:
            try:
                self.wind = [(float(a), float(b)) for a, b in wv]
            except (TypeError, ValueError):
                pass
        try:
            if isinstance(d.get("masses"), list):
                self.masses = [AirMass.from_json(m) for m in d["masses"]]
            if isinstance(d.get("cyclones"), list):
                self.cyclones = [Cyclone.from_json(c) for c in d["cyclones"]]
        except (TypeError, ValueError, IndexError):
            pass
        self.timer = float(d.get("timer", 0.0) or 0.0)
        self.snow_timer = float(d.get("snow_timer", 0.0) or 0.0)
        ov = d.get("override")
        self.override = ov if isinstance(ov, dict) and ov.get("kind") else None
        r = d.get("rng")
        if isinstance(r, list) and len(r) == 3 and isinstance(r[1], list):
            try:
                self.rng.setstate((r[0], tuple(r[1]), r[2]))
            except (TypeError, ValueError):
                pass
        self._synced = {}
        self._prepared = {}
        self._queue = deque()
        return True

    def save(self):
        writer.write_json(os.path.join(self.s.dir, "weather.json"), self.to_json())

    def restore(self):
        writer.flush()
        path = os.path.join(self.s.dir, "weather.json")
        try:
            import json
            with open(path, "r", encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            return             # a world saved before the weather kept its state: the fresh weather (spun up) stays
        self.from_json(d)
