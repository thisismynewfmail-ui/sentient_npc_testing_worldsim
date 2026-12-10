"""The sites of the lost age (generation 2): what the precursor civilizations left in the wilderness.

  ancient_vault     a ruined pavilion over a switchback shaft that goes down twenty blocks into a round, domed hall:
                    a walkway rings an abyss where water falls into a dark pool, four bridges climb to the dais where
                    an orb of the Core still burns on its pedestal between four obelisks; rune lamps on every post,
                    gold inlaid in the floor in rings and rays, chains hanging from the dome
  overgrown_temple  a stepped platform swallowed by the jungle, a pillared hall on top with a stone serpent coiled in a
                    pool and a jade serpent's head over the door, vines down every wall
  ziggurat          six banded terraces climbed by a stair to a gilded shrine, and below them a tomb reached by a
                    passage from the foot of the stair
  mountain_gate     a monumental door cut into a cliff: pillared forecourt, an entrance hall of statues, and a great hall
                    of forges and tombs deep in the rock with a throne at its end
  stone_circle      standing stones and trilithons round an altar under which a stair goes down to a hidden crypt
  dragon_shrine     a broken colonnade round a great stone dragon coiled about its rock, braziers still lit before it

Every site can be walked (three blocks of headroom, stairs anyone can climb, railings at every drop), carries its
legend where you come in (a sign of glyph stone with the text the chronicle wrote), and keeps its relic - the one
the chronicle gave it - in a chest at its heart (tile loot "ancient").  Blueprint y = 0 is the site's ground level
(the map's POI "y"); what lies below is dug into the earth, explicitly: the blueprint holds the air it carves.
"""
import math
import random

from ..world import blocks as B
from .blueprint import Blueprint, PH_FOUND, PH_FLOOR, PH_WALL, PH_ROOF, PH_OPEN, PH_INTERIOR, PH_FURNISH
from .mega import stair_flight

b = B.bid
N_, E_, S_, W_ = 0, 1, 2, 3
DIR = {N_: (0, -1), E_: (1, 0), S_: (0, 1), W_: (-1, 0)}

AB, AM, AC = b("ancient_bricks"), b("ancient_bricks_mossy"), b("ancient_bricks_cracked")
AT, AG, AP, TRIM = b("ancient_tiles"), b("ancient_glyphs"), b("ancient_pillar"), b("ancient_trim")
RL, CORE, JADE = b("rune_lamp"), b("ancient_core"), b("jade_block")
STEP = B.STAIRS["stone"]
WALLP = b("stone_wall")
WATER = b("water")
CHAIN = b("chain")
CHEST = b("chest")
SIGN = b("sign")
MOSS, LITTER, VINE, LICHEN = b("moss_carpet"), b("leaf_litter"), b("vine"), b("glow_lichen")


class Site:
    """Shared tools for building a site: a blueprint, its rng, and the pieces every site uses."""

    def __init__(self, poi, w, d):
        self.p = poi
        self.rng = random.Random(int(poi.get("seed", 1)) ^ 0x5eed)
        self.bp = Blueprint(w, d, poi.get("kind", "ancient"))
        self.w, self.d = w, d

    # -- primitives
    def set(self, x, y, z, bid, meta=0):
        self.bp.set(x, y, z, bid, meta)

    def get(self, x, y, z):
        return self.bp.get(x, y, z)

    def fill(self, x0, y0, z0, x1, y1, z1, bid, meta=0):
        self.bp.fill(x0, y0, z0, x1, y1, z1, bid, meta)

    def air(self, x0, y0, z0, x1, y1, z1):
        self.bp.air(x0, y0, z0, x1, y1, z1)

    def aged(self, base=AB):
        """Old stone: mostly whole, some of it mossy, some cracked."""
        r = self.rng.random()
        if base == AB:
            return AM if r < 0.22 else (AC if r < 0.34 else AB)
        return base

    # -- pieces
    def legend(self, x, y, z, face, text=None):
        """The site's legend, cut in a sign of glyph stone on the wall where you come in."""
        text = text or self.p.get("legend") or "The glyphs are worn past reading."
        name = self.p.get("name")
        if name:
            text = "%s\n%s" % (name[:1].upper() + name[1:], text)
        self.set(x, y, z, SIGN, face)
        self.bp.tile(x, y, z, {"type": "sign", "text": text, "glyphs": True})
        self.bp.anchor("sign", x, y, z, text=text, legend=True)

    def chest(self, x, y, z, face, relic=False, stand=None):
        """A chest of the lost age; the relic chest holds the relic the chronicle gave this site."""
        self.set(x, y, z, CHEST, face)
        tile = {"type": "chest", "loot": "ancient", "inv": []}
        if relic and self.p.get("relic"):
            tile["relic"] = self.p["relic"]
        self.bp.tile(x, y, z, tile)
        dx, dz = DIR[face]
        st = stand or (x + dx, y, z + dz)
        a = self.bp.anchor("storage", x, y, z, face=face, block=CHEST, loot="ancient", stand=st)
        if relic:
            self.bp.anchor("relic", x, y, z, face=face, item=self.p.get("relic"), stand=st)
        return a

    def rune_post(self, x, y, z):
        """A rune lamp burning on a stone post (y = the post's foot)."""
        self.set(x, y, z, WALLP)
        self.set(x, y + 1, z, RL)

    def lichen(self, cells, chance=0.08):
        """Glow lichen and moss creep over the stone (cells: (x, y, z) faces of air next to a wall: face away from it)."""
        for (x, y, z, f) in cells:
            if self.rng.random() < chance and self.get(x, y, z) in (None, 0):
                self.set(x, y, z, LICHEN, f)

    def entrance(self, x, y, z, outside):
        self.bp.anchor("entrance", x, y, z, outside=outside, main=True)

    def finish(self, top, clear=10, ground=None, no_level=False):
        bp = self.bp
        p = self.p
        bp.anchor("poi", self.w // 2, 1, self.d // 2, text=p.get("name"), kind2=p.get("kind"))
        bp.meta.update({"kind": p.get("kind"), "name": p.get("name"), "legend": p.get("legend"), "relic": p.get("relic"),
                        "top": top, "clear": clear, "ground": ground or b("grass"), "no_level": no_level, "ancient": True})
        return bp


# ======================================================================================================================
def _vault(p):
    """The round hall under the earth (see the module docstring)."""
    W, D = 29, 39
    s = Site(p, W, D)
    bp = s.bp
    rng = s.rng
    cx, cz, R = 14, 24, 13
    Y0 = -20                     # the walkway's floor
    Y1 = Y0 + 2                  # the dais
    YB = Y0 - 10                 # the abyss floor
    sx, sz = 14, 3               # the shaft's access column (entry at z = sz, arrival from below at z = sz + 1)

    def r_of(x, z):
        return math.hypot(x - cx, z - cz)

    def ang(x, z):
        return math.degrees(math.atan2(z - cz, x - cx)) % 360

    def dome_top(r):
        return Y0 + 9 + int(round(5 * max(0.0, 1 - (r / R) ** 2)))

    # ---- the hall: carve, wall, dome
    bp.phase = PH_FOUND
    for x in range(0, W):
        for z in range(cz - R - 1, cz + R + 2):
            r = r_of(x, z)
            if r > R + 1.4:
                continue
            top = dome_top(min(r, R))
            if r <= R + 0.5:
                for y in range(YB + 1, top):
                    s.set(x, y, z, 0)
                s.set(x, top, z, s.aged())
                s.set(x, top + 1, z, AB)
            else:
                for y in range(YB, top + 2):
                    s.set(x, y, z, s.aged())
            s.set(x, YB, z, AB)
    # gold ribs across the dome, eight of them from the wall to the crown
    for x in range(0, W):
        for z in range(cz - R - 1, cz + R + 2):
            r = r_of(x, z)
            if 2.0 < r <= R + 0.5:
                off = abs((ang(x, z) + 22.5) % 45 - 22.5)          # degrees from the nearest rib line
                if off * math.pi / 180 * r < 0.55:
                    s.set(x, dome_top(min(r, R)), z, TRIM)
    bp.phase = PH_FLOOR
    for x in range(0, W):
        for z in range(cz - R, cz + R + 1):
            r = r_of(x, z)
            if r > R + 0.5:
                continue
            if r < 6.0:
                # the dais: solid down to the abyss floor, tiled, gold in a ring and in eight rays
                s.fill(x, YB + 1, z, x, Y1 - 1, z, AB)
                a = ang(x, z)
                ray = abs((a + 22.5) % 45 - 22.5) < (14 if r > 2 else 30)
                s.set(x, Y1, z, TRIM if (3.0 <= r < 3.9 or (ray and 1.5 < r < 5.2)) else AT)
            elif r < 9.0:
                # the abyss
                s.set(x, YB + 1, z, WATER)
                if r >= 8.4:
                    for y in range(YB + 2, Y0 + 1):
                        s.set(x, y, z, s.aged())            # its outer face, lined with brick
            else:
                s.fill(x, YB + 1, z, x, Y0 - 1, z, AB)
                s.set(x, Y0, z, TRIM if 10.6 <= r < 11.4 else AT)
    # ---- four bridges climbing onto the dais
    for (ux, uz) in ((0, -1), (1, 0), (0, 1), (-1, 0)):
        for t in range(6, 10):                         # over the abyss only (the dais begins at t = 5)
            for o in (-1, 0, 1):
                x, z = cx + ux * t + (o if uz else 0), cz + uz * t + (o if ux else 0)
                for y in range(YB + 2, Y0):
                    if r_of(x, z) < 9.0:
                        s.set(x, y, z, 0)
                s.set(x, Y0 - 1, z, AB)
                s.set(x, Y0, z, AT)
                for y in range(Y0 + 1, Y0 + 5):
                    s.set(x, y, z, 0)
            # railings along the open sides over the abyss
            if 6 <= t <= 9:
                for o in (-2, 2):
                    x, z = cx + ux * t + (o if uz else 0), cz + uz * t + (o if ux else 0)
                    if 6.0 <= r_of(x, z) < 9.4:
                        s.set(x, Y0, z, AB)
                        s.set(x, Y0 + 1, z, WALLP)
        # the last two cells rise onto the dais
        face = {(0, -1): S_, (1, 0): W_, (0, 1): N_, (-1, 0): E_}[(ux, uz)]
        for o in (-1, 0, 1):
            xa, za = cx + ux * 7 + (o if uz else 0), cz + uz * 7 + (o if ux else 0)
            xb, zb = cx + ux * 6 + (o if uz else 0), cz + uz * 6 + (o if ux else 0)
            s.set(xa, Y0 + 1, za, STEP, face)
            s.set(xb, Y0 + 1, zb, AB)
            s.set(xb, Y0 + 2, zb, STEP, face)
            for y in range(Y0 + 2, Y0 + 6):
                s.set(xa, y, za, 0)
            for y in range(Y0 + 3, Y0 + 7):
                s.set(xb, y, zb, 0)
    # ---- railing round the inner edge of the walkway, rune lamps on posts every thirty degrees
    for x in range(0, W):
        for z in range(cz - R, cz + R + 1):
            r = r_of(x, z)
            if 9.0 <= r < 9.95 and not (abs(x - cx) <= 2 or abs(z - cz) <= 2):
                a = ang(x, z)
                if abs((a + 15) % 30 - 15) < 3.0:
                    s.rune_post(x, Y0 + 1, z)
                else:
                    s.set(x, Y0 + 1, z, WALLP)
    # ---- waterfalls: curtains pouring from under the walkway into the dark pool, between the bridges
    for a0 in (45, 135, 225, 315):
        for x in range(0, W):
            for z in range(cz - R, cz + R + 1):
                r = r_of(x, z)
                if 7.6 <= r < 8.4 and abs(((ang(x, z) - a0) + 180) % 360 - 180) < 13:
                    for y in range(YB + 1, Y0 + 1):
                        s.set(x, y, z, WATER)
    # ---- pillars against the wall, each with a rune lamp set into it; glyph stones between them
    for k in range(12):
        a = math.radians(k * 30 + 15)
        x, z = int(round(cx + 12.2 * math.cos(a))), int(round(cz + 12.2 * math.sin(a)))
        if abs(x - cx) <= 2 and z < cz:
            continue                                # keep the way in from the corridor clear
        for y in range(Y0 + 1, dome_top(12.2)):
            s.set(x, y, z, AP)
        s.set(x, Y0 + 4, z, RL)
        a2 = math.radians(k * 30)
        gx, gz = int(round(cx + 13.4 * math.cos(a2))), int(round(cz + 13.4 * math.sin(a2)))
        if s.get(gx, Y0 + 2, gz) not in (None, 0):
            s.set(gx, Y0 + 2, gz, AG)
            s.set(gx, Y0 + 3, gz, AG)
    # ---- chains from the dome over the abyss
    for k in range(8):
        a = math.radians(k * 45 + 22.5)
        x, z = int(round(cx + 7.4 * math.cos(a))), int(round(cz + 7.4 * math.sin(a)))
        top = dome_top(7.4)
        for y in range(top - 1, top - 1 - rng.randint(4, 7), -1):
            s.set(x, y, z, CHAIN)
    # ---- the dais: pedestal, the Core, obelisks, the relic
    bp.phase = PH_FURNISH
    s.set(cx, Y1 + 1, cz, AP)
    s.set(cx, Y1 + 2, cz, TRIM)
    s.set(cx, Y1 + 3, cz, CORE)
    for (dx, dz) in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        s.set(cx + dx, Y1 + 1, cz + dz, STEP, {(1, 0): W_, (-1, 0): E_, (0, 1): N_, (0, -1): S_}[(dx, dz)])
    for (dx, dz) in ((3, 3), (-3, 3), (3, -3), (-3, -3)):
        x, z = cx + dx, cz + dz
        for y in range(Y1 + 1, Y1 + 6):
            s.set(x, y, z, AP if y != Y1 + 3 else TRIM)
        s.set(x, Y1 + 6, z, RL)
    s.chest(cx - 2, Y1 + 1, cz + 4, N_, relic=True)
    s.chest(cx + 4, Y1 + 1, cz - 2, W_)
    s.bp.anchor("core", cx, Y1 + 3, cz, stand=(cx, Y1 + 1, cz - 2))
    # ---- the corridor from the shaft to the hall, its walls carved with glyphs and lit by rune lamps
    bp.phase = PH_INTERIOR
    for z in range(sz + 2, cz - R + 1):
        for x in range(sx - 2, sx + 3):
            for y in range(Y0 - 1, Y0 + 6):
                edge = x in (sx - 2, sx + 2) or y in (Y0 - 1, Y0 + 5)
                s.set(x, y, z, (AG if (y in (Y0 + 2, Y0 + 3) and z % 2 == 0) else s.aged()) if edge else 0)
            s.set(x, Y0, z, AT if abs(x - sx) <= 1 else s.get(x, Y0, z))
        if z % 3 == 1:
            s.set(sx - 2, Y0 + 3, z, RL)
            s.set(sx + 2, Y0 + 3, z, RL)
    for x in range(sx - 1, sx + 2):
        s.set(x, Y0, sz + 2, AT)
    s.legend(sx - 1, Y0 + 2, sz + 4, E_)
    # ---- the shaft: five switchback flights from the pavilion floor down to the corridor
    wall = AB
    for f in range(Y0, 0, 4):
        stair_flight(bp, sx, sz, f, STEP, AB)
        s.set(sx, f, sz, AT)
        s.set(sx, f, sz + 1, AT)
        for y in range(f + 1, f + 4):
            s.set(sx, y, sz, 0)
            s.set(sx, y, sz + 1, 0)
    for y in range(Y0 + 1, 4):
        for x in range(sx - 1, sx + 5):
            for z in (sz - 1, sz + 2):
                if not (z == sz + 2 and x == sx and y <= Y0 + 3) and not (y >= 1 and x == sx and z == sz - 1):
                    s.set(x, y, z, s.aged())
        for z in (sz, sz + 1):
            s.set(sx + 4, y, z, s.aged())
            if y <= 0:
                s.set(sx - 1, y, z, s.aged())
    s.set(sx + 1, 1, sz, WALLP)                          # nobody walks into the open stairwell from the top
    # ---- the pavilion over the shaft, half fallen
    bp.phase = PH_WALL
    px0, px1, pz0, pz1 = sx - 5, sx + 6, sz - 3, sz + 5
    for x in range(px0 - 1, px1 + 2):
        for z in range(pz0 - 1, pz1 + 2):
            for y in range(1, 9):
                if s.get(x, y, z) is None:
                    s.set(x, y, z, 0)
    for x in range(px0, px1 + 1):
        for z in range(pz0, pz1 + 1):
            if s.get(x, 0, z) is None:
                s.set(x, 0, z, AT if (px0 < x < px1 and pz0 < z < pz1) else s.aged())
            for y in range(-4, 0):
                if s.get(x, y, z) is None:
                    s.set(x, y, z, AB)
    for (x, z) in ((px0, pz0), (px1, pz0), (px0, pz1), (px1, pz1), ((px0 + px1) // 2, pz0), ((px0 + px1) // 2, pz1)):
        h = 6 if rng.random() < 0.7 else rng.randint(2, 4)
        for y in range(1, h):
            s.set(x, y, z, AP)
        if h == 6:
            s.set(x, 6, z, TRIM)
    for x in range(px0, px1 + 1):
        for z in (pz0, pz1):
            if rng.random() < 0.65 and s.get(x, 5, z) in (None, 0):
                s.set(x, 6, z, s.aged())
    for z in range(pz0, pz1 + 1):
        for x in (px0, px1):
            if rng.random() < 0.65 and s.get(x, 5, z) in (None, 0):
                s.set(x, 6, z, s.aged())
    s.rune_post(px0 + 1, 1, pz0 - 0)
    s.rune_post(px1 - 1, 1, pz0 - 0)
    s.entrance(sx, 1, sz + 1, (sx, 1, pz0 - 2))
    s.set(sx, 0, pz0 - 2, AT)
    s.air(sx, 1, pz0 - 2, sx, 3, pz0 - 2)
    for z in range(pz0 - 1, sz):
        s.set(sx, 0, z, AT)
        for y in range(1, 4):
            s.set(sx, y, z, 0)
    if s.get(sx + 2, 2, pz0) in (None, 0):
        s.legend(sx + 2, 2, pz0, N_)
    # ---- moss on the walkway, lichen on the walls
    for x in range(0, W):
        for z in range(cz - R, cz + R + 1):
            r = r_of(x, z)
            if 9.95 <= r < R and s.get(x, Y0 + 1, z) in (None, 0) and rng.random() < 0.12:
                s.set(x, Y0 + 1, z, MOSS)
    cells = []
    for x in range(0, W):
        for z in range(cz - R, cz + R + 1):
            if R - 0.5 <= r_of(x, z) < R + 0.5:
                for y in range(Y0 + 1, Y0 + 7):
                    if s.get(x, y, z) in (None, 0):
                        dx, dz = x - cx, z - cz
                        f = (W_ if dx > 0 else E_) if abs(dx) > abs(dz) else (N_ if dz > 0 else S_)
                        cells.append((x, y, z, f))
    s.lichen(cells, 0.07)
    return s.finish(top=8, no_level=True)


# ======================================================================================================================
def _temple(p):
    """The stepped platform in the jungle with the serpent's hall on top."""
    W, D = 27, 31
    s = Site(p, W, D)
    bp = s.bp
    rng = s.rng
    leaves = B.LEAVES.get("jungle") if p.get("biome") in ("jungle", "swamp") else B.LEAVES.get("oak")
    if p.get("biome") == "bamboo_forest":
        leaves = B.LEAVES.get("oak")
    if p.get("biome") == "cherry_grove":
        leaves = B.LEAVES.get("blossom")
    # three terraces
    bp.phase = PH_FOUND
    tiers = [(0, 0, W - 1, D - 1, 0, 1), (3, 3, W - 4, D - 4, 2, 3), (6, 6, W - 7, D - 7, 4, 5)]
    for (x0, z0, x1, z1, y0, y1) in tiers:
        for x in range(x0, x1 + 1):
            for z in range(z0, z1 + 1):
                for y in range(y0, y1 + 1):
                    s.set(x, y, z, s.aged() if (x in (x0, x1) or z in (z0, z1)) else AB)
        for x in range(x0, x1 + 1):
            for z in range(z0, z1 + 1):
                if (x in (x0, x1) or z in (z0, z1)) and rng.random() < 0.15:
                    s.set(x, y1, z, TRIM)
    s.fill(0, -3, 0, W - 1, -1, D - 1, AB)
    # the great stair up the north face
    mx = W // 2
    # (the last step lies in the doorway of the hall, whose floor is one above the top terrace)
    stair_steps = 7
    for i in range(stair_steps):
        z = y = i
        for x in range(mx - 2, mx + 3):
            for yy in range(y + 1, y + 6):
                s.set(x, yy, z, 0)
            s.set(x, y, z, STEP, S_)
            for yy in range(-1, y):
                s.set(x, yy, z, AB)
        s.set(mx - 3, i, z, s.aged())
        s.set(mx + 3, i, z, s.aged())
    # the hall on the top terrace
    hx0, hz0, hx1, hz1 = 6, 6, W - 7, D - 7
    floor = 6
    bp.phase = PH_WALL
    for x in range(hx0, hx1 + 1):
        for z in range(hz0, hz1 + 1):
            s.set(x, floor - 1, z, AB)
            s.set(x, floor, z, AT)
            edge = x in (hx0, hx1) or z in (hz0, hz1)
            for y in range(floor + 1, floor + 8):
                s.set(x, y, z, s.aged() if edge else 0)
            s.set(x, floor + 8, z, s.aged())
    # the doorway and the serpent's head above it; the last step of the stair in it
    for x in range(mx - 1, mx + 2):
        for y in range(floor + 1, floor + 6):
            s.set(x, y, hz0, 0)
        s.set(x, floor, hz0, STEP, S_)
    for x in range(mx - 2, mx + 3):
        s.set(x, floor + 6, hz0, TRIM)
    head = [(-2, 7), (-1, 7), (0, 7), (1, 7), (2, 7), (-1, 8), (0, 8), (1, 8), (-3, 7), (3, 7)]
    for (dx, dy) in head:
        s.set(mx + dx, floor + dy, hz0 - 1, JADE)
    s.set(mx - 1, floor + 8, hz0 - 2, JADE)
    s.set(mx + 1, floor + 8, hz0 - 2, JADE)
    s.set(mx - 2, floor + 7, hz0 - 2, RL)
    s.set(mx + 2, floor + 7, hz0 - 2, RL)
    s.set(mx, floor + 6, hz0 - 1, JADE)
    s.set(mx, floor + 5, hz0 - 1, TRIM)                    # its tongue over the door
    # rows of pillars inside, roof partly fallen
    for x in (hx0 + 3, hx1 - 3):
        for z in range(hz0 + 3, hz1 - 1, 3):
            for y in range(floor + 1, floor + 8):
                s.set(x, y, z, AP)
            s.set(x, floor + 4, z, RL if (z // 3) % 2 == 0 else AP)
    for x in range(hx0 + 1, hx1):
        for z in range(hz0 + 1, hz1):
            if rng.random() < 0.18 and not (hx0 + 4 <= x <= hx1 - 4 and hz0 + 3 <= z <= hz1 - 3):
                s.set(x, floor + 8, z, 0)                       # the sky shows through
    for x in range(hx0 + 4, hx1 - 3):
        for z in range(hz0 + 5, hz0 + 10):
            if rng.random() < 0.55:
                s.set(x, floor + 8, z, 0)
    # the pool and the serpent coiled in it
    px0, px1, pz0, pz1 = mx - 3, mx + 3, hz0 + 7, hz0 + 13
    for x in range(px0, px1 + 1):
        for z in range(pz0, pz1 + 1):
            s.set(x, floor - 1, z, AB)
            s.set(x, floor, z, WATER if (px0 < x < px1 and pz0 < z < pz1) else TRIM)
    scx, scz = mx, (pz0 + pz1) // 2
    for i in range(42):
        t = i * 0.32
        rr = 1.6
        x = int(round(scx + rr * math.cos(t)))
        z = int(round(scz + rr * math.sin(t)))
        y = floor + 1 + int(i / 6)
        s.set(x, y, z, JADE)
        if i % 3 == 0 and y - 1 > floor:
            s.set(x, y - 1, z, JADE)
    hy = floor + 1 + 42 // 6
    for (dx, dz, dy) in ((0, 0, 0), (0, -1, 0), (0, -2, 0), (-1, -1, 0), (1, -1, 0), (0, -1, 1), (0, -2, -1)):
        s.set(scx + dx, hy + dy, scz - 1 + dz, JADE)
    s.set(scx - 1, hy + 1, scz - 2, RL)
    s.set(scx + 1, hy + 1, scz - 2, RL)
    # the altar at the back with the relic
    az = hz1 - 2
    s.set(mx, floor + 1, az, b("altar"), N_)
    s.chest(mx - 2, floor + 1, az, N_, relic=True)
    s.chest(mx + 2, floor + 1, az, N_)
    s.legend(mx - 2, floor + 2, hz0 + 1, S_)
    for x in (mx - 4, mx + 4):
        s.rune_post(x, floor + 1, az)
    s.entrance(mx, 1, 1, (mx, 1, -1))
    # the jungle takes it back: leaves on the roof and terraces, vines down the walls, moss and litter on the floor
    bp.phase = PH_FURNISH
    for x in range(-1, W + 1):
        for z in range(-1, D + 1):
            for y in range(floor + 9, floor + 10):
                if hx0 <= x <= hx1 and hz0 <= z <= hz1 and s.get(x, floor + 8, z) not in (None, 0) and rng.random() < 0.35:
                    s.set(x, y, z, leaves)
    for (x0, z0, x1, z1, y0, y1) in tiers:
        for x in range(x0, x1 + 1):
            for z in range(z0, z1 + 1):
                if s.get(x, y1 + 1, z) is None and rng.random() < 0.08:
                    s.set(x, y1 + 1, z, leaves)
                elif s.get(x, y1 + 1, z) is None and rng.random() < 0.18:
                    s.set(x, y1 + 1, z, MOSS)
    for x in range(hx0, hx1 + 1):
        for z in (hz0 - 1, hz1 + 1):
            if rng.random() < 0.3:
                for y in range(floor + 7, floor + 7 - rng.randint(2, 6), -1):
                    if s.get(x, y, z) is None or s.get(x, y, z) == 0:
                        s.set(x, y, z, VINE, N_ if z < hz0 else S_)
    for z in range(hz0, hz1 + 1):
        for x in (hx0 - 1, hx1 + 1):
            if rng.random() < 0.3:
                for y in range(floor + 7, floor + 7 - rng.randint(2, 6), -1):
                    if s.get(x, y, z) is None or s.get(x, y, z) == 0:
                        s.set(x, y, z, VINE, W_ if x < hx0 else E_)
    for x in range(hx0 + 1, hx1):
        for z in range(hz0 + 1, hz1):
            if s.get(x, floor + 1, z) == 0 and rng.random() < 0.14:
                s.set(x, floor + 1, z, MOSS if rng.random() < 0.6 else LITTER)
    return s.finish(top=floor + 10, clear=floor + 12, ground=b("grass"))


# ======================================================================================================================
def _ziggurat(p):
    """Six banded terraces, a stair up the north face to the gilded shrine on top, and east of the stair a passage
    into the heart of the mound, where the tomb is."""
    W = D = 27
    s = Site(p, W, D)
    bp = s.bp
    SB, SS = b("sandstone_bricks"), b("sandstone")
    bands = [B.TERRA.get("orange"), B.TERRA.get("yellow"), SB, B.TERRA.get("cream"), B.TERRA.get("red"), SB]
    mx = W // 2
    bp.phase = PH_FOUND
    s.fill(0, -3, 0, W - 1, -1, D - 1, SS)
    for k in range(6):
        x0, x1 = 2 * k, W - 1 - 2 * k
        y0 = 2 * k
        for x in range(x0, x1 + 1):
            for z in range(x0, x1 + 1):
                edge = x in (x0, x1) or z in (x0, x1)
                for y in range(y0, y0 + 2):
                    s.set(x, y, z, bands[k] if edge else SS)
                if edge and (x + z) % 4 == 0:
                    s.set(x, y0 + 1, z, b("gold_block") if k == 5 else bands[k])
    # the stair: one step up for every block south, from the ground to the top terrace (y 11) at z = 11
    for i in range(12):
        for x in range(mx - 1, mx + 2):
            s.set(x, i, i, STEP, S_)                    # (the top step too: the shrine's floor is one higher)
            for y in range(i + 1, i + 5):
                s.set(x, y, i, 0)
            for y in range(-1, i):
                s.set(x, y, i, SS)
        for x in (mx - 2, mx + 2):
            s.set(x, i, i, SB)
            s.set(x, i + 1, i, SB if i % 2 == 0 else 0)
    # the shrine, set back one row from the head of the stair
    top = 12
    hx0, hx1, hz0, hz1 = mx - 2, mx + 2, 12, 16
    for x in range(hx0, hx1 + 1):
        for z in range(hz0, hz1 + 1):
            edge = x in (hx0, hx1) or z in (hz0, hz1)
            corner = x in (hx0, hx1) and z in (hz0, hz1)
            for y in range(top, top + 4):
                s.set(x, y, z, (b("gold_block") if corner else SB) if edge else 0)
            s.set(x, top + 4, z, b("gold_block") if (x + z) % 2 == 0 else SB)
    for y in range(top, top + 3):
        s.set(mx, y, hz0, 0)
    s.set(mx, top + 5, (hz0 + hz1) // 2, b("gold_block"))
    s.set(mx, top, hz1 - 1, b("altar"), N_)
    s.chest(mx - 1, top, hz1 - 1, N_)
    s.set(mx + 1, top, hz1 - 1, RL)
    for (x, z) in ((10, 10), (16, 10), (10, 16), (16, 16)):
        s.set(x, top, z, b("brazier"))
    # the passage east of the stair, into the tomb under the terraces
    bp.phase = PH_INTERIOR
    px0, px1 = mx + 3, mx + 5
    for z in range(0, 11):
        for x in range(px0, px1 + 1):
            s.set(x, 0, z, SB)
            for y in range(1, 4):
                s.set(x, y, z, 0)
        if z % 3 == 2:
            s.set(px0 - 1, 2, z, RL)
            s.set(px1 + 1, 2, z, RL)
    tx0, tx1, tz0, tz1 = mx - 4, px1, 11, 15
    for x in range(tx0, tx1 + 1):
        for z in range(tz0, tz1 + 1):
            s.set(x, 0, z, SB if (x + z) % 2 else B.TERRA.get("orange"))
            for y in range(1, 5):
                s.set(x, y, z, 0)
    s.chest(tx0, 1, (tz0 + tz1) // 2, E_, relic=True)
    for (x, z) in ((tx0, tz0), (tx0, tz1), (tx1, tz0), (tx1, tz1)):
        s.set(x, 1, z, RL)
    for x in range(tx0 + 2, tx1 - 1, 2):
        s.set(x, 3, tz1 + 1, AG)
    s.legend(px0, 2, 3, E_)
    s.entrance(px0 + 1, 1, 0, (px0 + 1, 1, -1))
    s.entrance(mx, 1, 0, (mx, 1, -1))
    return s.finish(top=top + 6, clear=top + 8, ground=b("sand"))


# ======================================================================================================================
def _gate(p):
    """A door into the mountain (rot faces down the slope; the halls go into the rock behind the facade)."""
    W, D = 17, 34
    s = Site(p, W, D)
    bp = s.bp
    rng = s.rng
    mx = W // 2
    fz = 3                                # the facade
    bp.phase = PH_FOUND
    # forecourt: level ground in front, a foundation under it, open sky above
    for x in range(0, W):
        for z in range(0, fz):
            s.set(x, 0, z, AT if 2 <= x <= W - 3 else s.aged())
            for y in range(-5, 0):
                s.set(x, y, z, AB)
            for y in range(1, 14):
                s.set(x, y, z, 0)
    for x in (2, W - 3):
        for y in range(1, 4):
            s.set(x, y, 1, AP)
        s.set(x, 4, 1, JADE)
        s.set(x, 5, 1, RL)
    # the facade cut into the cliff: a wall of brick across, pillars, lintel, a glyph frieze and the great door
    for x in range(0, W):
        for y in range(0, 14):
            s.set(x, y, fz, s.aged())
    for x in (mx - 4, mx + 4):
        for y in range(1, 11):
            s.set(x, y, fz - 1, AP)
        s.set(x, 11, fz - 1, TRIM)
    for x in range(mx - 5, mx + 6):
        s.set(x, 12, fz - 1, TRIM)
        s.set(x, 13, fz - 1, AG)
    for x in range(mx - 2, mx + 3):
        for y in range(1, 8):
            s.set(x, y, fz, 0)
        s.set(x, 8, fz, TRIM)
        s.set(x, 7, fz, b("iron_bars"))                 # what is left of the portcullis
    # the entrance hall: seven wide, six high, statues between pillars
    hz0, hz1 = fz + 1, fz + 12
    for z in range(hz0, hz1 + 1):
        for x in range(mx - 4, mx + 5):
            edge = x in (mx - 4, mx + 4)
            for y in range(0, 8):
                if y == 0:
                    s.set(x, y, z, TRIM if x == mx else AT)
                elif y == 7:
                    s.set(x, y, z, s.aged())
                else:
                    s.set(x, y, z, s.aged() if edge else 0)
        if (z - hz0) % 3 == 1:
            for x in (mx - 3, mx + 3):
                for y in range(1, 7):
                    s.set(x, y, z, AP)
                s.set(x, 4, z, RL)
    # the great hall
    gz0, gz1 = hz1 + 1, D - 2
    for z in range(gz0, gz1 + 1):
        for x in range(0, W):
            edge = x in (0, W - 1) or z == gz1
            for y in range(0, 12):
                if y == 0:
                    s.set(x, y, z, AT if 1 <= x <= W - 2 else s.aged())
                elif edge:
                    s.set(x, y, z, s.aged())
                else:
                    # a stepped vault: the ceiling rises towards the middle
                    roof = 8 + min(3, min(x, W - 1 - x) // 2)
                    s.set(x, y, z, 0 if y < roof else s.aged())
    for x in range(mx - 4, mx + 5):
        for y in range(1, 7):
            s.set(x, y, gz0 - 1, 0) if gz0 - 1 >= hz0 else None
    # pillars down the hall, forges in alcoves on one side, tombs on the other
    for z in range(gz0 + 2, gz1 - 2, 4):
        for x in (3, W - 4):
            for y in range(1, 9):
                s.set(x, y, z, AP)
            s.set(x, 5, z, RL)
    for z in range(gz0 + 3, gz1 - 3, 4):
        # a forge: lava behind bars in the west wall
        s.set(0, 1, z, b("lava"))
        s.set(1, 1, z, b("iron_bars"))
        s.set(1, 2, z, b("iron_bars"))
        s.set(2, 1, z, b("brazier"))
        # a tomb in the east wall
        s.chest(W - 2, 1, z, W_)
        s.set(W - 2, 2, z, AG)
    # the throne at the end on its dais, the relic beside it
    tz = gz1 - 2
    for x in range(mx - 2, mx + 3):
        for z in range(tz - 1, tz + 2):
            s.set(x, 1, z, AB)
    for x in range(mx - 2, mx + 3):
        s.set(x, 1, tz - 2, STEP, S_)
    s.set(mx, 2, tz, b("throne"), N_)
    s.chest(mx + 2, 2, tz, W_, relic=True, stand=(mx + 1, 2, tz))
    s.set(mx - 2, 2, tz, RL)
    for x in range(mx - 2, mx + 3):
        for z in range(tz - 1, tz + 2):
            for y in range(2, 5):
                if s.get(x, y, z) is None:
                    s.set(x, y, z, 0)
    s.legend(mx - 3, 2, hz0 + 1, E_)
    s.entrance(mx, 1, 1, (mx, 1, -1))
    s.set(mx, 0, -1, AT)
    s.air(mx, 1, -1, mx, 3, -1)
    return s.finish(top=14, no_level=True)


# ======================================================================================================================
def _circle(p):
    """Standing stones round an altar; under it, a stair down to a hidden crypt."""
    W = D = 23
    s = Site(p, W, D)
    bp = s.bp
    rng = s.rng
    c = W // 2
    stone = [b("stone"), b("cobblestone"), b("mossy_cobblestone"), AB, AM]
    bp.phase = PH_FOUND
    for x in range(W):
        for z in range(D):
            r = math.hypot(x - c, z - c)
            if r <= 10.5:
                s.set(x, 0, z, b("gravel") if 7.6 <= r < 8.6 else (b("path") if r < 2.5 else b("grass")))
    for k in range(12):
        a = math.radians(k * 30)
        x, z = int(round(c + 9 * math.cos(a))), int(round(c + 9 * math.sin(a)))
        if k % 3 == 0:
            # a trilithon: two uprights and a lintel
            ox, oz = int(round(-math.sin(a))), int(round(math.cos(a)))
            for (px, pz) in ((x - ox, z - oz), (x + ox, z + oz)):
                for y in range(1, 5):
                    s.set(px, y, pz, rng.choice(stone))
            for (px, pz) in ((x - ox, z - oz), (x, z), (x + ox, z + oz)):
                s.set(px, 5, pz, AB)
        elif rng.random() < 0.18:
            # fallen: lying on its side
            ux, uz = int(round(math.cos(a + 1.2))), int(round(math.sin(a + 1.2)))
            for i in range(3):
                s.set(x + ux * i, 1, z + uz * i, rng.choice(stone))
        else:
            for y in range(1, rng.randint(3, 5)):
                s.set(x, y, z, rng.choice(stone))
    for k in range(6):
        a = math.radians(k * 60 + 30)
        x, z = int(round(c + 5 * math.cos(a))), int(round(c + 5 * math.sin(a)))
        for y in range(1, 3):
            s.set(x, y, z, AG if y == 1 else rng.choice(stone))
    # the altar, and beside it the way down
    s.set(c, 1, c, AP)
    s.set(c, 2, c, AG)
    s.set(c, 3, c, RL)
    # the hidden crypt: a stair going down east of the altar to a chamber five blocks under the ring
    for i in range(5):
        x = c + 2 + i
        y = -i
        s.set(x, y, c, STEP, W_)
        for yy in range(y + 1, y + 4):
            s.set(x, yy, c, 0)
        s.set(x, y, c - 1, AB)
        s.set(x, y, c + 1, AB)
        for yy in range(y + 1, 2 if i == 0 else y + 4):
            s.set(x, yy, c - 1, AB if yy <= 0 else s.get(x, yy, c - 1) or 0)
            s.set(x, yy, c + 1, AB if yy <= 0 else s.get(x, yy, c + 1) or 0)
    for x in range(c + 1, c + 4):
        s.set(x, 1, c - 1, AB)
        s.set(x, 1, c + 1, AB)
    cy = -5
    for x in range(c + 6, c + 11):
        for z in range(c - 2, c + 3):
            for y in range(cy, cy + 5):
                edge = x in (c + 6, c + 10) and not (x == c + 6 and z == c and y in (cy + 1, cy + 2, cy + 3)) or z in (c - 2, c + 2) \
                    or y in (cy, cy + 4)
                s.set(x, y, z, (AB if y in (cy, cy + 4) else s.aged()) if edge else 0)
    s.set(c + 6, cy + 1, c, 0)
    s.set(c + 6, cy + 2, c, 0)
    s.set(c + 6, cy + 3, c, 0)
    s.chest(c + 9, cy + 1, c, W_, relic=True)
    s.set(c + 9, cy + 1, c - 1, RL)
    s.set(c + 9, cy + 1, c + 1, RL)
    s.legend(c + 7, cy + 2, c - 1, S_)
    s.entrance(c, 1, c - 2, (c, 1, -1))
    return s.finish(top=6, clear=7, ground=b("grass"))


# ======================================================================================================================
def _tube(s, pts, radius_of, block, scale_block=None):
    """Voxelise a thick curve: spheres along a polyline (radius by position along it)."""
    n = len(pts)
    for i in range(n - 1):
        (x0, y0, z0), (x1, y1, z1) = pts[i], pts[i + 1]
        seg = max(1, int(math.dist(pts[i], pts[i + 1]) / 0.35))
        for k in range(seg + 1):
            t = (i + k / seg) / (n - 1)
            x = x0 + (x1 - x0) * k / seg
            y = y0 + (y1 - y0) * k / seg
            z = z0 + (z1 - z0) * k / seg
            r = radius_of(t)
            ir = int(math.ceil(r))
            for dx in range(-ir, ir + 1):
                for dy in range(-ir, ir + 1):
                    for dz in range(-ir, ir + 1):
                        if dx * dx + dy * dy + dz * dz <= r * r + 0.15:
                            cell = (int(round(x + dx)), int(round(y + dy)), int(round(z + dz)))
                            bl = block
                            if scale_block and dy <= -ir + 1:
                                bl = scale_block                # the belly
                            s.set(cell[0], cell[1], cell[2], bl)


def _dragon(p):
    """A broken colonnade round a great stone dragon coiled about its rock, braziers burning before it."""
    W, D = 25, 31
    s = Site(p, W, D)
    bp = s.bp
    rng = s.rng
    mx = W // 2
    body, belly = b("deepslate"), JADE
    horn = TRIM
    floor_b = b("basalt") if p.get("biome") in ("volcanic", "wasteland") else AB
    bp.phase = PH_FOUND
    for x in range(W):
        for z in range(D):
            s.set(x, 0, z, AT if (2 <= x <= W - 3 and 2 <= z <= D - 3) else floor_b)
            for y in range(-3, 0):
                s.set(x, y, z, AB)
    # colonnade down both long sides, many pillars broken, lintels where pairs still stand
    for z in range(3, D - 2, 3):
        for x in (2, W - 3):
            h = rng.choice([9, 9, 9, 6, 4, 2]) if z > 3 else 9
            for y in range(1, h + 1):
                s.set(x, y, z, AP if y not in (1, h) else s.aged())
            if h == 9:
                s.set(x, 10, z, TRIM)
        if z + 3 < D - 2:
            for x in (2, W - 3):
                if s.get(x, 10, z) == TRIM and rng.random() < 0.6:
                    for zz in range(z, z + 4):
                        s.set(x, 11, zz, s.aged())
    # fallen drums of pillars lying in the court
    for _ in range(4):
        x, z = rng.randint(4, W - 5), rng.randint(5, D - 6)
        if abs(x - mx) > 5:
            for i in range(rng.randint(2, 3)):
                s.set(x, 1, z + i, AP)
    # the rock and the dragon coiled about it
    cx, cz = mx, D // 2 + 2
    for y in range(1, 5):
        rr = 3.2 - y * 0.35
        for x in range(cx - 4, cx + 5):
            for z in range(cz - 4, cz + 5):
                if math.hypot(x - cx, z - cz) <= rr:
                    s.set(x, y, z, rng.choice([b("cobblestone"), b("stone"), b("mossy_cobblestone"), floor_b]))
    coil = []
    for i in range(36):
        t = i / 35.0
        a = math.pi * 0.5 + t * math.pi * 2.6
        r = 4.6 - t * 0.9
        coil.append((cx + r * math.cos(a), 1.6 + t * 6.2, cz + r * math.sin(a)))
    # the neck rises from the end of the coil, curving forward over the court
    ex, ey, ez = coil[-1]
    neck = [(ex, ey, ez)]
    for i in range(1, 9):
        t = i / 8.0
        neck.append((ex + (cx - ex) * t, ey + 5.5 * math.sin(t * math.pi / 2), ez + (cz - 7.5 - ez) * t))
    _tube(s, coil, lambda t: 0.7 + 1.5 * min(1.0, t * 3.0), body, belly)
    _tube(s, neck, lambda t: 1.6 - 0.5 * t, body)
    hx, hy, hz = [int(round(v)) for v in neck[-1]]
    # the head: snout toward the entrance, jaw open, horns sweeping back, eyes of rune light
    for dx in range(-1, 2):
        for dz in range(-3, 2):
            s.set(hx + dx, hy + 1, hz + dz, body)              # skull and snout
            if dz >= -1:
                s.set(hx + dx, hy + 2, hz + dz, body)
            s.set(hx + dx, hy - 1, hz + dz - 1, belly if dx == 0 else body)  # the lower jaw, hanging open
    for dz in range(-3, 1):
        s.set(hx, hy, hz + dz, 0)                               # the open mouth
    s.set(hx - 1, hy + 2, hz - 1, RL)
    s.set(hx + 1, hy + 2, hz - 1, RL)
    for side in (-1, 1):
        for i in range(3):
            s.set(hx + side * (1 + i // 2), hy + 3 + i, hz + 1 + i, horn)
    # wings folded up from the shoulders
    sx_, sy_, sz_ = [int(round(v)) for v in neck[1]]
    for side in (-1, 1):
        for i in range(6):
            for j in range(0, 6 - i):
                x = sx_ + side * (2 + i)
                y = sy_ + 1 + j + i // 2
                z = sz_ + 1 + i // 2
                s.set(x, y, z, body if j == 6 - i - 1 else b("terracotta_red") if p.get("biome") != "bamboo_forest" else JADE)
    # offerings, braziers, the relic at its foot
    for (x, z) in ((cx - 5, cz - 7), (cx + 5, cz - 7), (cx - 6, cz + 6), (cx + 6, cz + 6)):
        s.set(x, 1, z, b("campfire") if p.get("biome") != "bamboo_forest" else RL)
    s.chest(cx, 1, cz - 6, N_, relic=True)
    s.chest(cx - 3, 1, cz - 6, N_)
    for x in (cx - 1, cx + 1):
        s.set(x, 1, cz - 6, b("candle"))
    s.set(mx - 2, 1, 1, AG)
    s.legend(mx - 2, 2, 0, N_)
    s.entrance(mx, 1, 1, (mx, 1, -1))
    for _ in range(40):
        x, z = rng.randint(0, W - 1), rng.randint(0, D - 1)
        if s.get(x, 1, z) is None:
            s.set(x, 1, z, MOSS if p.get("biome") == "bamboo_forest" else b("pebbles"))
    return s.finish(top=hy + 8, clear=hy + 9, ground=b("ash") if p.get("biome") == "volcanic" else b("coarse_dirt"))


BUILDERS = {"ancient_vault": _vault, "overgrown_temple": _temple, "ziggurat": _ziggurat, "mountain_gate": _gate,
            "stone_circle": _circle, "dragon_shrine": _dragon}


def poi_blueprint(poi):
    """The blueprint of an ancient site (map POI dict: kind, seed, name, legend, relic, biome), or None."""
    fn = BUILDERS.get(poi.get("kind"))
    if fn is None:
        return None
    bp = fn(poi)
    bp._ordered = None
    return bp
