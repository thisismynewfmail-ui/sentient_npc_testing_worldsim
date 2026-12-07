"""Dynamic weather: air masses, fronts, wind, humidity, clouds, rain, storms and blizzards.

A coarse grid (cells of 128 blocks) carries temperature, humidity, pressure,
cloud cover, precipitation and wind.  Air masses (warm-moist maritime, cold-
dry continental/polar, hot-dry tropical continental) drift with the
prevailing winds and imprint their anomalies on the cells they cover.
Fronts form where the temperature gradient between neighbouring cells is
steep; lifting along fronts, mountains (orographic) and afternoon heating
(convection) condense humidity into cloud and precipitation.  Cyclones are
low-pressure vortices that strengthen wind and rain; when it is cold they
become blizzards.  Snow accumulates block by block in loaded chunks near the
player while it snows and melts again when it warms up.
"""
import math
import random

from ..core.rng import hash64, clamp
from ..world import blocks as B
from ..world.worldmap import BIOMES, SEA

CELL = 128
SNOW = B.bid("snow_layer")
ICE = B.bid("ice")
WATER = B.bid("water")
SEASON_TEMP = [(0.0, 3.0), (8.0, 4.0), (-1.0, 3.0), (-12.0, 4.0)]  # (offset, north-south amplitude extra) spring..winter


class AirMass:
    __slots__ = ("x", "z", "r", "dt", "dh", "kind", "age", "life")

    def __init__(self, x, z, r, dt, dh, kind, life):
        self.x, self.z, self.r, self.dt, self.dh, self.kind, self.age, self.life = x, z, r, dt, dh, kind, 0.0, life


class Cyclone:
    __slots__ = ("x", "z", "r", "strength", "vx", "vz", "age", "life")

    def __init__(self, x, z, r, strength, vx, vz, life):
        self.x, self.z, self.r, self.strength, self.vx, self.vz, self.age, self.life = x, z, r, strength, vx, vz, 0.0, life


class Weather:
    def __init__(self, session):
        self.s = session
        wm = session.wm
        self.size = wm.size
        self.G = max(8, self.size // CELL)
        self.rng = random.Random(hash64(session.seed, "weather"))
        G = self.G
        self.base_t = [0.0] * (G * G)
        self.base_h = [0.0] * (G * G)
        self.elev = [0.0] * (G * G)
        self.ocean = [False] * (G * G)
        for gz in range(G):
            for gx in range(G):
                x, z = gx * CELL + CELL // 2, gz * CELL + CELL // 2
                t01, h01 = wm.climate_at(x, z)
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
        self.masses = []
        self.cyclones = []
        self.timer = 0.0
        self.lightning = []
        self.snow_timer = 0.0
        self.override = None          # admin forced weather {"kind": "clear"/"rain"/"storm"/"snow"/"blizzard", "until": t}
        self._spawn_initial()
        self.update(0.0)

    # ------------------------------------------------------------------
    def _spawn_initial(self):
        for _ in range(7):
            self._spawn_mass()
        for _ in range(2):
            self._spawn_cyclone()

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
        self.snow_timer += dt
        if self.snow_timer >= 0.5:
            self._accumulate(self.snow_timer)
            self.snow_timer = 0.0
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
                x, z = gx * CELL + CELL // 2, gz * CELL + CELL // 2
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
                elif kind in ("rain", "snow"):
                    self.cloud[i] = max(self.cloud[i], 0.85)
                    self.precip[i] = max(self.precip[i], 0.55)
                    if kind == "snow":
                        self.temp[i] = min(self.temp[i], -3.0)
                elif kind in ("storm", "blizzard"):
                    self.cloud[i] = 1.0
                    self.precip[i] = 1.0
                    wu, wv = self.wind[i]
                    self.wind[i] = (wu * 2.5 + 8, wv * 2.5)
                    if kind == "blizzard":
                        self.temp[i] = min(self.temp[i], -9.0)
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

    # ------------------------------------------------------------------
    def sample(self, x, z):
        G = self.G
        fx = clamp(x / CELL - 0.5, 0, G - 1.001)
        fz = clamp(z / CELL - 0.5, 0, G - 1.001)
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

    def env_at(self, pos):
        st = self.sample(pos[0], pos[2])
        x, y, z = int(math.floor(pos[0])), int(math.floor(pos[1])), int(math.floor(pos[2]))
        sheltered = False
        w = self.s.world
        for yy in range(y + 2, min(127, y + 24)):
            v = w.get(x, yy, z)
            if v and B.OPAQUE[v]:
                sheltered = True
                break
        raining = st["kind"] in ("rain", "sleet") and not sheltered
        return {"temp_c": st["temp"] - (st["speed"] * 0.4 if not sheltered else 0), "wet": 0.6 if raining else 0.0,
                "raining": raining, "sheltered": sheltered, "storm": st["storm"]}

    # ------------------------------------------------------------------
    def _accumulate(self, dt):
        """Snow builds up block by block near the player while it snows, and melts when it is warm."""
        s = self.s
        px, py, pz = s.player.pos
        st = self.sample(px, pz)
        w = s.world
        r = self.rng
        snowing = st["kind"] == "snow"
        melting = st["temp"] > 2.0
        if not snowing and not melting:
            return
        n = int((st["precip"] * 60 if snowing else 25) * dt)
        for _ in range(n):
            x = int(px + r.uniform(-48, 48))
            z = int(pz + r.uniform(-48, 48))
            y = w.surface_y(x, z)
            if y is None or y == 255 or y >= 126:
                continue
            top = w.get(x, y, z)
            if snowing:
                if top == SNOW:
                    m = w.get_meta(x, y, z)
                    if m < 6 and r.random() < 0.35:
                        w.set(x, y, z, SNOW, m + 1, ("weather", None))
                elif top == WATER:
                    if st["temp"] < -4 and r.random() < 0.2:
                        w.set(x, y, z, ICE, 0, ("weather", None))
                elif top and B.OPAQUE[top] and B.SHAPE[top] == "cube" and not B.IS_LEAVES[top] or (top and B.IS_LEAVES[top] and r.random() < 0.3):
                    if w.get(x, y + 1, z) == 0:
                        w.set(x, y + 1, z, SNOW, 0, ("weather", None))
                elif top and B.REPLACEABLE[top] and top != SNOW and B.SHAPE[top] == "cross":
                    w.set(x, y, z, SNOW, 0, ("weather", None))
            else:
                if top == SNOW and r.random() < min(1.0, (st["temp"] - 2.0) * 0.15 + 0.2):
                    m = w.get_meta(x, y, z)
                    if m > 0:
                        w.set(x, y, z, SNOW, m - 1, ("weather", None))
                    else:
                        w.set(x, y, z, 0, 0, ("weather", None))
                elif top == ICE and st["temp"] > 4 and r.random() < 0.1:
                    w.set(x, y, z, WATER, 0, ("weather", None))

    # ------------------------------------------------------------------
    def on_message(self, conn, msg):
        if msg.get("t") == "weather_set":
            kind = msg.get("kind")
            if kind == "auto":
                self.override = None
            else:
                self.override = {"kind": kind, "until": self.s.clock.t + float(msg.get("seconds", 900))}
            self.update(0.0)
            return True
        return False

    def debug(self):
        G = self.G
        return {"G": G, "masses": [{"x": round(m.x), "z": round(m.z), "r": round(m.r), "kind": m.kind, "dt": round(m.dt, 1)}
                                   for m in self.masses],
                "cyclones": [{"x": round(c.x), "z": round(c.z), "r": round(c.r), "s": round(c.strength, 2)} for c in self.cyclones],
                "cloud": [round(v, 2) for v in self.cloud], "precip": [round(v, 2) for v in self.precip],
                "temp": [round(v, 1) for v in self.temp], "front": [round(v, 2) for v in self.front]}

    def http_get(self, path, q):
        if path == "weather":
            return 200, self.debug(), "json"
        return None

    def save(self):
        pass
