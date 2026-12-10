"""What a person can see of the land around them: landmarks far off, and what shows in the rocks and water nearby.

Two kinds of seeing:

* far - landmarks in sight: towns (the roofs and lights of a known town, the blue-lit halls of a hidden one), the
  sites of the lost age, high peaks, lakes and rivers.  A cheap line of sight over the world map's heights: from the
  eye to the landmark's top, every few blocks in between checked against the land (the map's height grid,
  interpolated, or WorldMap.column samples), within a range that shrinks at night (lit towns stay visible longer);
* near (loaded chunks only) - cave mouths in a hillside, ores and gems showing in a cliff or a cutting, water,
  each checked with a voxel line of sight from the eye (perception.raycast_visibility).

Percepts become memories, places and intentions (life/memory.py) so people can act on them: a miner who sees ore
in a cliff means to go and dig it out ("gather" intention, acted on in ai/journey.py), a curious person who sees a
ruin or a peak on the skyline wants to go and look ("landmark" intention, which sim/explorers.py turns into an
outing), someone who sees a cave mouth nearby wants a look inside (the existing "visit" intention), and people learn
where the stream is.  Explorers' expeditions use the same eyes from the map alone (survey()) when nobody is near.
"""
import math

from ..world import blocks as B
from ..world.worldmap import WATER, BIOMES
from . import perception as P
from . import routes as R

LM_TOP = {"hamlet": 6, "camp": 4, "village": 9, "monastery": 10, "fortress": 14, "mining": 9, "fishing": 9, "farm": 7, "town": 14,
          "industrial": 18, "city": 26, "metropolis": 44, "ruins": 5}
SITE_TOP = {"ziggurat": 18, "mountain_gate": 12, "overgrown_temple": 12, "ancient_vault": 8, "stone_circle": 4, "dragon_shrine": 10}
ORE_IDS = {B.bid(n): n for n in ("coal_ore", "iron_ore", "copper_ore", "tin_ore", "gold_ore", "silver_ore", "gem_ore", "saltpeter_ore",
                                  "sulfur_ore")}
WATER_ID = B.bid("water")
DIRS8 = ["east", "south-east", "south", "south-west", "west", "north-west", "north", "north-east"]
# resource regions read off the map (biome classes): what a guild would send people out for
RES_BIOMES = {
    "timber": ("forest", "birch_forest", "dark_forest", "autumn_forest", "taiga", "giant_taiga", "jungle", "bamboo_forest", "cherry_grove",
               "snowy_taiga"),
    "ore": ("mountains", "badlands", "volcanic", "highlands", "alpine_meadow"),
    "gems": ("snowy_peaks", "mountains", "badlands", "volcanic"),
    "fertile": ("plains", "meadow", "savanna"),
}
RES_WORDS = {"timber": "good timber", "ore": "ore in the rocks", "gems": "gem-bearing rock", "fertile": "fertile land"}


def compass(dx, dz):
    return DIRS8[int(round(math.atan2(dz, dx) / (math.pi / 4))) % 8]


# ---------------------------------------------------------------------------
# heights for lines of sight
def ground(lm, x, z):
    """Terrain height (the water surface over sea and lakes) at any point, cheaply: the world map's height grid,
    interpolated (whatever its cell size); the cached WorldMap.column samples only for a map without one."""
    if lm.grid_h is not None and lm.g_N:
        c = lm.g_cell
        fx = x / c - 0.5
        fz = z / c - 0.5
        ix = int(math.floor(fx))
        iz = int(math.floor(fz))
        tx, tz = fx - ix, fz - iz
        N = lm.g_N
        gh = lm.grid_h

        def hv(gx, gz):
            gx = 0 if gx < 0 else (N - 1 if gx >= N else gx)
            gz = 0 if gz < 0 else (N - 1 if gz >= N else gz)
            v = gh[gz * N + gx]
            return v if v > WATER else WATER
        a, b, cc, d = hv(ix, iz), hv(ix + 1, iz), hv(ix, iz + 1), hv(ix + 1, iz + 1)
        return (a * (1 - tx) + b * tx) * (1 - tz) + (cc * (1 - tx) + d * tx) * tz
    h, water = lm.column(x, z)[:2]
    return max(h, water or 0)


def line_of_sight(lm, ex, ey, ez, tx, ty, tz, skip_end=10.0):
    """True if nothing of the land rises above the straight line from the eye to the target point."""
    dx, dy, dz = tx - ex, ty - ey, tz - ez
    d = math.hypot(dx, dz)
    if d < 12.0:
        return True
    step = max(8.0, d / 48.0)
    s = 6.0
    end = d - skip_end
    while s < end:
        f = s / d
        if ground(lm, ex + dx * f, ez + dz * f) > ey + dy * f + 0.5:
            return False
        s += step
    return True


# ---------------------------------------------------------------------------
# the landmarks of a world
def landmarks(sess):
    """Every landmark of the world, built once per session: [{"key", "kind", "name", "id", "x", "y", "z", "top",
    "range", "lit"}] plus a coarse spatial index (256-block buckets)."""
    cache = sess.__dict__.get("_landmarks_v2")
    if cache is not None:
        return cache
    wm = sess.wm
    lm = R.landmap(wm)
    out = []
    for t in sess.towns:
        y = int(t.get("h", 64))
        if t.get("destroyed"):
            out.append({"key": "ruin:" + t["id"], "kind": "ruin", "id": t["id"], "name": "the ruins of %s" % t["name"], "x": t["x"],
                        "z": t["z"], "y": y, "top": y + 5, "range": 150.0, "lit": False})
            continue
        top = LM_TOP.get(t.get("type"), 9)
        kind = "hidden_town" if t.get("hidden") else "town"
        out.append({"key": "town:" + t["id"], "kind": kind, "id": t["id"], "name": t["name"], "x": t["x"], "z": t["z"], "y": y,
                    "top": y + top, "range": 200.0 + top * 6.0 + (60.0 if kind == "hidden_town" else 0.0),
                    "lit": kind == "hidden_town" or t.get("tech", 0.3) > 0.45})
    for p in getattr(wm, "pois", None) or []:
        y = int(p.get("y", 64))
        out.append({"key": "site:" + p["id"], "kind": "site", "id": p["id"], "name": p.get("name") or p["kind"].replace("_", " "),
                    "x": p["x"], "z": p["z"], "y": y, "top": y + SITE_TOP.get(p["kind"], 8),
                    "range": 180.0 + 160.0 * float(p.get("fame", 0.3)), "lit": p["kind"] == "ancient_vault", "site": p["kind"]})
    # high peaks: grid heights that top everything within about fifty blocks (and stand well above the sea)
    if lm.grid_h is not None and lm.g_N:
        N, gh, c = lm.g_N, lm.grid_h, lm.g_cell
        reach = max(1, int(round(48.0 / c)))
        for gz in range(2, N - 2, 1):
            for gx in range(2, N - 2, 1):
                h = gh[gz * N + gx]
                if h < 92:
                    continue
                ok = True
                for dz in range(-reach, reach + 1):
                    for dx in range(-reach, reach + 1):
                        if (dx or dz) and 0 <= gx + dx < N and 0 <= gz + dz < N and gh[(gz + dz) * N + gx + dx] >= h:
                            ok = False
                            break
                    if not ok:
                        break
                if ok:
                    x, z = gx * c + c // 2, gz * c + c // 2
                    out.append({"key": "peak:%d,%d" % (x, z), "kind": "peak", "id": None, "name": "a high peak", "x": x, "z": z, "y": int(h),
                                "top": int(h) + 1, "range": 560.0, "lit": False})
    G = getattr(wm, "G", 0) or 0
    gcell = getattr(wm, "grid_cell", 16)
    for lk in getattr(wm, "lakes2", None) or []:
        if not lk.get("cells") or not G:
            continue
        xs = [(c % G) * gcell + gcell // 2 for c in lk["cells"]]
        zs = [(c // G) * gcell + gcell // 2 for c in lk["cells"]]
        out.append({"key": "lake:%d" % lk["id"], "kind": "lake", "id": lk["id"], "name": "a lake", "x": sum(xs) / len(xs),
                    "z": sum(zs) / len(zs), "y": lk["level"], "top": lk["level"] + 1, "range": 320.0, "lit": False,
                    "r": max(16.0, (max(xs) - min(xs) + max(zs) - min(zs)) / 4.0)})
    for ri, r in enumerate(wm.rivers):
        pts = r["pts"]
        lv = r.get("lv") or [WATER] * len(pts)
        for i in range(0, len(pts), 6):
            out.append({"key": "river:%d:%d" % (ri, i // 6), "kind": "river", "id": ri, "name": "a river", "x": pts[i][0], "z": pts[i][1],
                        "y": lv[i], "top": lv[i] + 1, "range": 150.0 + min(60.0, r["w"][i] * 10.0), "lit": False})
    idx = {}
    for k, m in enumerate(out):
        idx.setdefault((int(m["x"]) >> 8, int(m["z"]) >> 8), []).append(k)
    cache = {"list": out, "idx": idx}
    sess.__dict__["_landmarks_v2"] = cache
    return cache


def survey(sess, x, z, eye_y=None, daylight=1.0, kinds=None, max_range=600.0, exclude=()):
    """The landmarks in sight from (x, z): [(landmark, distance, compass word)], nearest first.  Works from the map
    alone (no chunks needed); the eye stands 1.6 above the ground there unless eye_y is given."""
    lm = R.landmap(sess.wm)
    if eye_y is None:
        eye_y = ground(lm, x, z) + 1.6
    lms = landmarks(sess)
    lst, idx = lms["list"], lms["idx"]
    rb = int(max_range) >> 8
    bx, bz = int(x) >> 8, int(z) >> 8
    out = []
    best_river = {}
    night = daylight < 0.35
    for gx in range(bx - rb - 1, bx + rb + 2):
        for gz in range(bz - rb - 1, bz + rb + 2):
            for k in idx.get((gx, gz), ()):
                m = lst[k]
                if kinds and m["kind"] not in kinds:
                    continue
                if m["key"] in exclude:
                    continue
                d = math.hypot(m["x"] - x, m["z"] - z)
                rng = m["range"] * (max(0.25, daylight) if not (night and m["lit"]) else 0.7)
                if d > min(rng, max_range):
                    continue
                if m["kind"] == "river":
                    br = best_river.get(m["id"])
                    if br is not None and br[1] <= d:
                        continue
                if m["kind"] == "lake" and eye_y < m["y"] + 2 and d > m.get("r", 16) + 40:
                    continue                          # a lake is seen from above (or from its shore)
                if not line_of_sight(lm, x, eye_y, z, m["x"], m["top"], m["z"], skip_end=min(24.0, 6.0 + m.get("r", 0) * 0.5)):
                    continue
                if m["kind"] == "river":
                    best_river[m["id"]] = (m, d)
                    continue
                out.append((m, d, compass(m["x"] - x, m["z"] - z)))
    for m, d in best_river.values():
        out.append((m, d, compass(m["x"] - x, m["z"] - z)))
    out.sort(key=lambda e: e[1])
    return out


def resource_regions(sess, x, z, radius=180.0, eye_y=None):
    """Resource regions read off the map around (x, z) and in sight: [{"kind", "x", "z", "y", "biome", "rich"}].  A region is a
    cell whose 5x5 neighbourhood is mostly of one resource class (timber, ore, gems, fertile land by a river)."""
    lm = R.landmap(sess.wm)
    if lm.grid_b is None or not lm.g_N:
        return []
    N, gb, gh = lm.g_N, lm.grid_b, lm.grid_h
    cls = {}
    for k, names in RES_BIOMES.items():
        for nm in names:
            cls.setdefault(BIOMES.index(nm), []).append(k)
    river_b = BIOMES.index("river")
    if eye_y is None:
        eye_y = ground(lm, x, z) + 1.6
    c = lm.g_cell   # the map grid at its own size (16 blocks, or 32 in the biggest worlds)
    cx0, cz0 = int(x) // c, int(z) // c
    r = int(radius // c)
    out = []
    taken = []
    for gz in range(max(2, cz0 - r), min(N - 2, cz0 + r + 1), 2):
        for gx in range(max(2, cx0 - r), min(N - 2, cx0 + r + 1), 2):
            here = cls.get(gb[gz * N + gx])
            if not here:
                continue
            for kind in here:
                score = 0
                wet = 0
                for dz in range(-2, 3):
                    for dx in range(-2, 3):
                        i = (gz + dz) * N + gx + dx
                        b = gb[i]
                        if kind in cls.get(b, ()):
                            if kind == "gems" and gh[i] < 92 and BIOMES[b] != "badlands":
                                continue
                            score += 1
                        if b == river_b:
                            wet += 1
                if kind == "fertile" and wet == 0:
                    continue
                need = 17 if kind != "gems" else 9
                if score < need:
                    continue
                px, pz = gx * c + c // 2, gz * c + c // 2
                if math.hypot(px - x, pz - z) > radius:
                    continue
                if any(t[0] == kind and math.hypot(t[1] - px, t[2] - pz) < 120 for t in taken):
                    continue
                if not line_of_sight(lm, x, eye_y, z, px, gh[gz * N + gx] + 3, pz):
                    continue
                taken.append((kind, px, pz))
                out.append({"kind": kind, "x": px, "z": pz, "y": int(gh[gz * N + gx]), "biome": BIOMES[gb[gz * N + gx]],
                            "rich": round(score / 25.0, 2)})
    return out


# ---------------------------------------------------------------------------
# near: what shows in the rocks and the water (loaded chunks only)
_SWEEPS = {}


def _sweep(radius):
    """Every column offset within the radius, in a fixed shuffled order (each look takes the next slice of it, so a few
    looks cover the whole area)."""
    s = _SWEEPS.get(radius)
    if s is None:
        import random as _r
        s = [(dx, dz) for dx in range(-radius, radius + 1) for dz in range(-radius, radius + 1) if dx * dx + dz * dz <= radius * radius]
        _r.Random(radius).shuffle(s)
        _SWEEPS[radius] = s
    return s


def scan_blocks(world, n, radius=16, columns=72, k=0):
    """Ores and gems showing in a cliff or cutting, cave mouths and water near a person, each in their line of sight:
    {"ore": [(x, y, z, name)], "cave": [(x, y, z)], "water": [(x, y, z, stand)]}.  Look number k takes the k-th slice of
    the columns around them."""
    out = {"ore": [], "cave": [], "water": []}
    px, py, pz = n.pos
    eye = (px, py + (1.25 if n.crouch else 1.62), pz)
    sw = _sweep(radius)
    i0 = (k * columns) % len(sw)
    cols = sw[i0:i0 + columns]
    if len(cols) < columns:
        cols = cols + sw[:columns - len(cols)]
    bx, bz = int(math.floor(px)), int(math.floor(pz))
    for (ox, oz) in cols:
        x = bx + ox
        z = bz + oz
        top = world.surface_y(x, z)
        if top is None or top <= 0 or top >= 250:
            continue
        top_id = world.get(x, top, z)
        if top_id == WATER_ID and len(out["water"]) < 3:
            if abs(top - py) > 4 or ox * ox + oz * oz > 18 * 18:
                continue                              # (water far below or far off: seen, not somewhere to drink)
            from . import nav
            for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                st = world.surface_y(x + dx, z + dz)
                if st is not None and world.get(x + dx, st, z + dz) not in (WATER_ID, None, 0):
                    ok = nav.node_ok(world, x + dx, st + 1, z + dz)
                    if ok and ok[1] >= nav.STAND_H and P.raycast_visibility(world, eye, (x + 0.5, top + 0.9, z + 0.5)) > 0.3:
                        out["water"].append((x, top, z, (x + dx, st + 1, z + dz)))
                    break
            continue
        # ore in the faces of the ground near the surface (a cliff, a cutting, a gully): a block of ore with air beside it
        for y in range(max(2, int(py) - 10), min(top + 1, int(py) + 12)):
            bid = world.get(x, y, z)
            name = ORE_IDS.get(bid)
            if name is None:
                continue
            # (seen if one of its open faces turned toward the eye is in plain sight: at most three faces of a block can be)
            cx, cy, cz = x + 0.5, y + 0.5, z + 0.5
            seen = False
            for dx, dy, dz in ((1, 0, 0), (-1, 0, 0), (0, 0, 1), (0, 0, -1), (0, 1, 0)):
                if (eye[0] - cx) * dx + (eye[1] - cy) * dy + (eye[2] - cz) * dz <= 0.0 or world.get(x + dx, y + dy, z + dz) != 0:
                    continue
                tgt = (cx + dx * 0.55, cy + dy * 0.55, cz + dz * 0.55)
                if math.dist(tgt, eye) <= radius + 2 and P.raycast_visibility(world, eye, tgt) > 0.3:
                    seen = True
                    break
            if seen:
                out["ore"].append((x, y, z, name))
                break
        # a cave mouth: air under the ground, open to the outside on one side, going in a little way
        if len(out["cave"]) < 2:
            for y in range(top - 7, top - 1):
                if world.get(x, y, z) != 0 or world.get(x, y + 1, z) != 0:
                    continue
                roof = any(world.get(x, yy, z) not in (0, None) and B.SOLID[world.get(x, yy, z)] for yy in range(y + 2, min(top + 1, y + 7)))
                if not roof:
                    continue
                for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    so = world.surface_y(x + dx, z + dz)
                    if so is None or so > y:
                        continue                       # this side is under ground too
                    if world.get(x - dx, y, z - dz) == 0 and world.get(x - 2 * dx, y, z - 2 * dz) == 0:
                        if P.raycast_visibility(world, eye, (x + 0.5 + dx * 0.6, y + 1.0, z + 0.5 + dz * 0.6)) > 0.3:
                            out["cave"].append((x, y, z))
                        break
                break
    return out


# ---------------------------------------------------------------------------
# a person looks over the land
LM_CAP = 48


def _first_sight(n, key, now, again=3600.0):
    seen = n.d.setdefault("lm_seen", {})
    t = seen.get(key)
    if t is not None and now - t < again:
        seen[key] = round(now, 1) if now - t > 600 else t
        return False
    seen[key] = round(now, 1)
    if len(seen) > LM_CAP:
        for k, _ in sorted(seen.items(), key=lambda kv: kv[1])[:len(seen) - LM_CAP]:
            seen.pop(k, None)
    return t is None


def observe(mgr, n, now, far=True, near=True):
    """Look over the land (an active person, every ten seconds or so; see sim/explorers.py): landmarks in sight and
    what shows in the rocks nearby become memories, places and intentions.  Returns what was noticed (for tests and
    for explorers, who note it for their guild)."""
    sess = mgr.s
    noticed = []
    if not n.alive or n.sleeping or n.body.unconscious:
        return noticed
    tags = n.tags
    curious = tags.get("curious", 0) + tags.get("adventurous", 0) * 0.7 + (0.6 if tags.get("explorer") else 0.0)
    indoors = sess.townreg.privacy_at(n.pos[0], n.pos[1], n.pos[2]) != "outdoors"
    if far and not indoors:
        daylight = sess.clock.daylight()
        lm = R.landmap(sess.wm)
        eye_y = max(n.pos[1] + 1.62, ground(lm, n.pos[0], n.pos[2]) + 1.6)
        for m, d, word in survey(sess, n.pos[0], n.pos[2], eye_y=eye_y, daylight=daylight, max_range=560.0)[:10]:
            if m["kind"] == "town" and m["id"] == n.town:
                continue
            if not _first_sight(n, m["key"], now):
                continue
            noticed.append(("landmark", m, d, word))
            _remember_landmark(mgr, n, m, d, word, now, curious)
    if near:
        k = getattr(n, "land_k", 0)
        n.land_k = k + 1
        try:
            got = scan_blocks(sess.world, n, k=k)
        except Exception:
            got = {"ore": [], "cave": [], "water": []}
        for (x, y, z, name) in got["ore"][:2]:
            key = "ore:%d,%d,%d" % (x, y, z)
            if not _first_sight(n, key, now, again=7200.0):
                continue
            noticed.append(("ore", (x, y, z), name))
            _remember_ore(mgr, n, (x, y, z), name, now)
        for (x, y, z) in got["cave"][:1]:
            key = "cave:%d,%d" % (x >> 2, z >> 2)
            if not _first_sight(n, key, now, again=7200.0):
                continue
            noticed.append(("cave", (x, y, z)))
            stand = _stand_near(sess.world, x, y, z)
            n.mind.places.learn("cave", (x, y, z), now, stand=stand, town=n.town)
            mem = n.mind.remember(now, "noticed", "there's a cave opening in the hillside nearby", None, [x, y, z], 0.1, 0.35,
                                  tags=["cave", "landscape"])
            if stand and curious > 0.45 and n.age >= 8:
                n.mind.intents.add("visit", 0.2 + curious * 0.3, now, target="cave:%d,%d" % (x, z), about=mem["id"],
                                   data={"kind": "cave", "p": [x, y, z], "s": list(stand)}, ttl=1200.0)
        for (x, y, z, stand) in got["water"][:1]:
            key = "water:%d,%d" % (x >> 3, z >> 3)
            if not _first_sight(n, key, now, again=4800.0):
                continue
            noticed.append(("water", (x, y, z)))
            # seen, not yet used: known (a weak entry, below what society.known_place relies on), preferred over the
            # well they trust only once it has served them
            r = n.mind.places.learn("water", (x, y, z), now, stand=list(stand), town=n.town, src="seen",
                                    info={"k": "water_source", "natural": True})
            if r.get("src") == "seen" and r.get("ok", 0) == 0:
                r["w"] = min(r.get("w", 0.2), 0.15)
    return noticed


def _stand_near(world, x, y, z):
    from . import nav
    return nav.nearest_standable(world, x, y, z, 2)


def _remember_landmark(mgr, n, m, d, word, now, curious):
    k = m["kind"]
    far = "far to the %s" % word if d > 200 else "to the %s" % word
    data = {"key": m["key"], "kind": k, "id": m.get("id"), "name": m["name"], "x": round(m["x"], 1), "y": m["y"], "z": round(m["z"], 1),
            "d": int(d)}
    place = m["key"]
    if k == "town":
        n.mind.remember(now, "landmark", "I could see the roofs of %s %s" % (m["name"], far), None, [int(m["x"]), m["y"], int(m["z"])],
                        0.05, 0.2, tags=["landmark", "town", str(m["id"])], place=place)
    elif k == "hidden_town":
        n.mind.feel("surprise", 0.5, None, "lights in a valley where nobody lives", None, now)
        n.mind.feel("curiosity", 0.4, None, "people nobody knows of", None, now)
        mem = n.mind.remember(now, "landmark", "I saw blue lights in a hidden valley %s - there are people living there nobody knows of"
                              % far, None, [int(m["x"]), m["y"], int(m["z"])], 0.45, 0.85, tags=["landmark", "hidden_town", str(m["id"])],
                              place=place)
        n.mind.intents.add("landmark", 0.35 + curious * 0.4, now, target=m["key"], about=mem["id"], data=data, ttl=1200.0 * 3)
    elif k == "site":
        mem = n.mind.remember(now, "landmark", "I saw %s on the skyline, %s" % (m["name"], far), None, [int(m["x"]), m["y"], int(m["z"])],
                              0.3, 0.55, tags=["landmark", "site", str(m["id"])], place=place)
        n.mind.feel("curiosity", 0.2 + curious * 0.2, None, "ruins of the old age on the skyline", None, now)
        if curious > 0.35:
            n.mind.intents.add("landmark", 0.25 + curious * 0.35, now, target=m["key"], about=mem["id"], data=data, ttl=1200.0 * 2)
    elif k == "ruin":
        n.mind.remember(now, "landmark", "I could see %s %s" % (m["name"], far), None, [int(m["x"]), m["y"], int(m["z"])], -0.05, 0.3,
                        tags=["landmark", "ruin", str(m["id"])], place=place)
    elif k == "peak":
        if curious > 0.4:
            mem = n.mind.remember(now, "landmark", "that peak %s must be the highest for miles" % far, None, [int(m["x"]), m["y"], int(m["z"])],
                                  0.2, 0.3, tags=["landmark", "peak"], place=place)
            if tags_adventurous(n) > 0.5:
                n.mind.intents.add("landmark", 0.2 + curious * 0.25, now, target=m["key"], about=mem["id"], data=data, ttl=1200.0)
    elif k in ("lake", "river"):
        n.mind.remember(now, "landmark", "there's %s %s" % (m["name"], far), None, [int(m["x"]), m["y"], int(m["z"])], 0.1, 0.2,
                        tags=["landmark", k, "water"], place=place)


def tags_adventurous(n):
    return n.tags.get("adventurous", 0) + (0.5 if n.tags.get("explorer") else 0.0)


def _remember_ore(mgr, n, p, name, now):
    x, y, z = p
    word = name.replace("_ore", "").replace("_", " ")
    stand = _stand_near(mgr.s.world, x, y, z)
    n.mind.places.learn("ore", p, now, stand=stand, town=n.town, info={"k": name})
    mem = n.mind.remember(now, "noticed", "I saw %s ore showing in the rock" % word if word != "gem" else "I saw gems glinting in the rock",
                          None, [x, y, z], 0.2, 0.4, tags=["ore", "resource", name], place=None)
    miner = n.profession in ("miner", "mason", "blacksmith", "jeweler") or n.tags.get("profession:miner", 0) > 0
    if miner and stand and n.age >= 16:
        n.mind.intents.add("gather", 0.45 + (0.25 if n.profession == "miner" else 0.0), now, target="ore:%d,%d,%d" % (x, y, z),
                           about=mem["id"], data={"kind": "ore", "p": [x, y, z], "s": list(stand), "block": name}, ttl=1200.0 * 2)
