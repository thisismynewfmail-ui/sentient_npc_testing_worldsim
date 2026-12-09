"""Trees, bushes, fallen logs, bamboo and boulders of generation 2.

Every generator returns a list of (dx, dy, dz, block, meta) relative to its base: (0, 0, 0) is the first cell
above the ground (dy < 0 reaches into the ground: roots, half-buried boulders).  Shapes are built from logs
(meta 0 upright, 1 along x, 2 along z) and leaf clusters with ragged edges, so no two trees are alike:

  oak, oak_big     round crowns; big oaks spread three to five branches, each ending in its own cluster
  birch            tall and slender with a narrow crown
  spruce, pine     layered cones, alternating wide and narrow tiers, a spire on top
  redwood          giant: a 2x2 trunk 22-30 high with buttress roots and a crown only near the top
  maple_red/gold   dense round autumn crowns
  cherry           a trunk that forks into leaning boughs under wide flat blossom canopies
  willow           a soft crown with curtains of leaves hanging to the ground
  palm             a curved trunk with drooping fronds
  jungle(_big)     tall trunks hung with vines; big ones on 2x2 trunks
  acacia, dark, swamp, dead
  bush, fallen_log, bamboo, boulder
"""
import math

from . import blocks as B

LOG = B.LOG
LEAF = B.LEAVES
VINE = B.bid("vine")
BAMBOO = B.bid("bamboo")
N4 = ((1, 0), (-1, 0), (0, 1), (0, -1))


def _blob(out, cx, cy, cz, r, leaf, rng, squash=1.0, fuzz=0.45):
    """A ragged ball of leaves (squash < 1 flattens it, > 1 stretches it upward)."""
    ri = int(math.ceil(r))
    ry = int(math.ceil(r * squash))
    r2 = r * r
    inner = (r - fuzz) ** 2
    for dy in range(-ry, ry + 1):
        yy = dy / squash
        for dx in range(-ri, ri + 1):
            for dz in range(-ri, ri + 1):
                d2 = dx * dx + dz * dz + yy * yy
                if d2 <= inner or (d2 <= r2 and rng.random() < 0.45):
                    out.append((cx + dx, cy + dy, cz + dz, leaf, 0))


def _disc(out, cx, y, cz, r, leaf, rng, ragged=0.35, skip_center=False):
    ri = int(math.ceil(r))
    for dx in range(-ri, ri + 1):
        for dz in range(-ri, ri + 1):
            d2 = dx * dx + dz * dz
            if skip_center and dx == 0 and dz == 0:
                continue
            if d2 <= (r - ragged) ** 2 or (d2 <= r * r and rng.random() < 0.5):
                out.append((cx + dx, y, cz + dz, leaf, 0))


def _branch(out, x, y, z, ang, length, log, rise=0.5):
    """A sloping branch of horizontal logs; returns its tip."""
    dx, dz = math.cos(ang), math.sin(ang)
    axis = 1 if abs(dx) >= abs(dz) else 2
    fx, fy, fz = float(x), float(y), float(z)
    tip = (x, y, z)
    for s in range(length):
        fx += dx
        fz += dz
        fy += rise
        tip = (int(round(fx)), int(round(fy)), int(round(fz)))
        out.append((tip[0], tip[1], tip[2], log, axis))
    return tip


def oak(rng, big=False, leaf=None, log=None):
    leaf = leaf or LEAF["oak"]
    log = log or LOG["oak"]
    out = []
    if not big:
        t = rng.randint(4, 6)
        for y in range(t):
            out.append((0, y, 0, log, 0))
        _blob(out, 0, t - 1, 0, rng.uniform(2.2, 2.7), leaf, rng, squash=0.75)
        _blob(out, 0, t + 1, 0, 1.4, leaf, rng)
        return out
    t = rng.randint(7, 10)
    for y in range(t):
        out.append((0, y, 0, log, 0))
    for k in range(rng.randint(3, 5)):
        ang = k * (math.tau / 4.5) + rng.uniform(-0.5, 0.5)
        by = rng.randint(max(3, t // 2), t - 2)
        tip = _branch(out, 0, by, 0, ang, rng.randint(2, 4), log, rise=0.45)
        _blob(out, tip[0], tip[1] + 1, tip[2], rng.uniform(2.1, 2.8), leaf, rng, squash=0.8)
    _blob(out, 0, t, 0, rng.uniform(2.6, 3.2), leaf, rng, squash=0.8)
    for dx, dz in N4:                                    # roots spread at the foot
        if rng.random() < 0.55:
            out.append((dx, 0, dz, log, 1 if dx else 2))
    return out


def birch(rng):
    out = []
    t = rng.randint(6, 9)
    for y in range(t):
        out.append((0, y, 0, LOG["birch"], 0))
    _blob(out, 0, t - 1, 0, rng.uniform(1.7, 2.1), LEAF["birch"], rng, squash=1.5)
    out.append((0, t + 1, 0, LEAF["birch"], 0))
    return out


def spruce(rng, tall=False, leaf=None, log=None):
    leaf = leaf or LEAF["spruce"]
    log = log or LOG["pine"]
    out = []
    t = rng.randint(15, 21) if tall else rng.randint(9, 14)
    for y in range(t):
        out.append((0, y, 0, log, 0))
    base = 2 if not tall else 4
    for y in range(base, t + 1):
        rel = (y - base) / float(max(1, t - base))
        r = (1.0 - rel) * (3.4 if not tall else 4.2) + 0.5
        if (t - y) % 2 == 1:
            r *= 0.6                                       # tiers: wide, narrow, wide ...
        _disc(out, 0, y, 0, r, leaf, rng, ragged=0.3, skip_center=y < t)
    out.append((0, t + 1, 0, leaf, 0))
    out.append((0, t + 2, 0, leaf, 0))
    return out


def redwood(rng, max_t=30):
    out = []
    t = min(max_t, rng.randint(22, 30))
    log = LOG["redwood"]
    leaf = LEAF["redwood"]
    for y in range(t):
        for dx in (0, 1):
            for dz in (0, 1):
                out.append((dx, y, dz, log, 0))
    # buttress roots flaring out at the foot
    for dx, dz in ((-1, 0), (-1, 1), (2, 0), (2, 1), (0, -1), (1, -1), (0, 2), (1, 2)):
        h = rng.randint(1, 3)
        for y in range(h):
            out.append((dx, y, dz, log, 0))
    y0 = int(t * 0.55)
    for y in range(y0, t + 3):
        rel = (y - y0) / float(t + 3 - y0)
        r = (1.0 - rel) * 4.2 + 1.2
        if (t - y) % 3 == 0:
            r *= 0.7
        ri = int(math.ceil(r))
        for dx in range(-ri, ri + 2):
            for dz in range(-ri, ri + 2):
                ex, ez = dx - 0.5, dz - 0.5
                d2 = ex * ex + ez * ez
                if d2 <= (r - 0.3) ** 2 or (d2 <= r * r and rng.random() < 0.5):
                    out.append((dx, y, dz, leaf, 0))
    for k in range(rng.randint(2, 4)):                    # a few bare branch stubs below the crown
        ang = rng.random() * math.tau
        by = rng.randint(int(t * 0.3), y0)
        tip = _branch(out, 0, by, 0, ang, 2, log, rise=0.0)
        _blob(out, tip[0], tip[1], tip[2], 1.2, leaf, rng)
    return out


def maple(rng, gold=False):
    out = []
    leaf = LEAF["golden"] if gold else LEAF["maple"]
    log = LOG["maple"]
    t = rng.randint(5, 7)
    for y in range(t):
        out.append((0, y, 0, log, 0))
    for k in range(rng.randint(1, 3)):
        tip = _branch(out, 0, t - 2, 0, rng.random() * math.tau, 2, log, rise=0.5)
        _blob(out, tip[0], tip[1] + 1, tip[2], 1.8, leaf, rng)
    _blob(out, 0, t, 0, rng.uniform(2.7, 3.2), leaf, rng, squash=0.85)
    return out


def cherry(rng):
    out = []
    log = LOG["cherry"]
    leaf = LEAF["blossom"]
    t = rng.randint(3, 4)
    for y in range(t):
        out.append((0, y, 0, log, 0))
    n = rng.randint(2, 3)
    a0 = rng.random() * math.tau
    for k in range(n):
        ang = a0 + k * math.tau / n + rng.uniform(-0.4, 0.4)
        tip = _branch(out, 0, t - 1, 0, ang, rng.randint(2, 4), log, rise=0.7)
        _blob(out, tip[0], tip[1] + 1, tip[2], rng.uniform(2.9, 3.6), leaf, rng, squash=0.5)
    return out


def willow(rng):
    out = []
    log = LOG["oak"]
    leaf = LEAF["willow"]
    t = rng.randint(5, 7)
    for y in range(t):
        out.append((0, y, 0, log, 0))
    crown = []
    _blob(crown, 0, t, 0, rng.uniform(3.0, 3.6), leaf, rng, squash=0.6)
    out += crown
    # curtains of leaves hang from the rim of the crown
    rim = {}
    for (x, y, z, b, m) in crown:
        if x * x + z * z >= 5:
            if (x, z) not in rim or y < rim[(x, z)]:
                rim[(x, z)] = y
    for (x, z), y in rim.items():
        if rng.random() < 0.7:
            for k in range(1, rng.randint(2, 5)):
                if y - k >= 1:
                    out.append((x, y - k, z, leaf, 0))
    return out


def palm(rng):
    out = []
    log = LOG["palm"]
    leaf = LEAF["palm"]
    t = rng.randint(6, 9)
    ldx, ldz = rng.choice(N4)
    x = z = 0
    for y in range(t):
        out.append((x, y, z, log, 0))
        if y in (t // 3, (2 * t) // 3) and rng.random() < 0.85:
            x += ldx
            z += ldz
    top = t
    out.append((x, top, z, leaf, 0))
    for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
        L = rng.randint(3, 4) if (dx == 0 or dz == 0) else rng.randint(2, 3)
        for s in range(1, L + 1):
            dy = 0 if s < L - 1 else -1
            out.append((x + dx * s, top + dy, z + dz * s, leaf, 0))
    for dx, dz in N4:
        out.append((x + dx, top, z + dz, leaf, 0))
    return out


def jungle(rng, big=False, max_t=28):
    out = []
    log = LOG["jungle"]
    leaf = LEAF["jungle"]
    if not big:
        t = rng.randint(9, 15)
        for y in range(t):
            out.append((0, y, 0, log, 0))
        _blob(out, 0, t, 0, 3.0, leaf, rng, squash=0.6)
        for (dx, dz) in N4:
            for k in range(rng.randint(2, 6)):
                out.append((dx * 2, t - 2 - k, dz * 2, VINE, 0))
        return out
    t = min(max_t, rng.randint(16, 24))
    for y in range(t):
        for dx in (0, 1):
            for dz in (0, 1):
                out.append((dx, y, dz, log, 0))
    for k in range(rng.randint(2, 4)):
        tip = _branch(out, 0, rng.randint(t // 2, t - 4), 0, rng.random() * math.tau, 3, log, rise=0.4)
        _blob(out, tip[0], tip[1] + 1, tip[2], 2.4, leaf, rng, squash=0.7)
    _blob(out, 0, t, 0, 4.2, leaf, rng, squash=0.55)
    for (dx, dz) in ((-1, 0), (2, 0), (0, -1), (0, 2), (-1, 1), (2, 1)):
        for k in range(rng.randint(3, 9)):
            out.append((dx, t - 3 - k, dz, VINE, 0))
    return out


def acacia(rng):
    out = []
    t = rng.randint(4, 6)
    bx, bz = rng.choice(N4)
    for y in range(t):
        sx = bx if y >= t - 2 else 0
        sz = bz if y >= t - 2 else 0
        out.append((sx, y, sz, LOG["acacia"], 0))
    _disc(out, bx, t, bz, 3.4, LEAF["acacia"], rng, ragged=0.5)
    _disc(out, bx, t + 1, bz, 1.6, LEAF["acacia"], rng)
    return out


def dark(rng):
    out = []
    t = rng.randint(6, 8)
    for y in range(t):
        for dx in (0, 1):
            for dz in (0, 1):
                out.append((dx, y, dz, LOG["dark"], 0))
    _blob(out, 0, t, 0, rng.uniform(3.4, 4.0), LEAF["dark"], rng, squash=0.6)
    _blob(out, 1, t, 1, 2.6, LEAF["dark"], rng, squash=0.6)
    return out


def swamp_oak(rng):
    out = oak(rng, leaf=LEAF["oak"], log=LOG["dark"])
    for dx, dz in ((2, 0), (-2, 0), (0, 2), (0, -2)):
        for k in range(rng.randint(1, 3)):
            out.append((dx, 2 - k, dz, VINE, 0))
    return out


def dead(rng):
    out = []
    t = rng.randint(3, 6)
    for y in range(t):
        out.append((0, y, 0, LOG["dead"], 0))
    dx, dz = rng.choice(N4)
    out.append((dx, t - 2, dz, LOG["dead"], 1 if dx else 2))
    if rng.random() < 0.5:
        ex, ez = rng.choice(N4)
        out.append((ex, t - 3, ez, LOG["dead"], 1 if ex else 2))
    return out


def bush(rng, leaf, log=None):
    out = []
    if log is not None and rng.random() < 0.5:
        out.append((0, 0, 0, log, 0))
    _blob(out, 0, 0, 0, rng.uniform(1.1, 1.7), leaf, rng, squash=0.7)
    return out


def fallen_log(rng, log, moss=None):
    out = []
    L = rng.randint(3, 6)
    along_x = rng.random() < 0.5
    for s in range(L):
        x, z = (s, 0) if along_x else (0, s)
        out.append((x, 0, z, log, 1 if along_x else 2))
        if moss is not None and rng.random() < 0.45:
            out.append((x, 1, z, moss, 0))
    return out


def bamboo(rng, n=None):
    out = []
    for k in range(n or rng.randint(3, 7)):
        x, z = rng.randint(-1, 1), rng.randint(-1, 1)
        for y in range(rng.randint(5, 13)):
            out.append((x, y, z, BAMBOO, 0))
    return out


def boulder(rng, rocks):
    """One to three lumps of rock, half sunk into the ground."""
    out = []
    for k in range(rng.randint(1, 3)):
        r = rng.uniform(1.2, 2.3)
        cx, cz = rng.randint(-1, 1) * k, rng.randint(-1, 1) * k
        cy = rng.uniform(-0.6, 0.3)
        ri = int(math.ceil(r))
        rock = rocks[rng.randrange(len(rocks))]
        for dy in range(-ri, ri + 1):
            for dx in range(-ri, ri + 1):
                for dz in range(-ri, ri + 1):
                    yy = (dy - cy) * 1.25
                    d2 = dx * dx + dz * dz + yy * yy
                    if d2 <= r * r - (0.6 if rng.random() < 0.3 else 0):
                        out.append((cx + dx, dy, cz + dz, rock, 0))
    return out


def tree(kind, rng, max_t=30):
    """A tree by kind name (unknown names give a small oak)."""
    if kind == "oak":
        return oak(rng)
    if kind == "oak_big":
        return oak(rng, big=True)
    if kind == "birch":
        return birch(rng)
    if kind == "spruce":
        return spruce(rng)
    if kind == "spruce_tall":
        return spruce(rng, tall=True)
    if kind == "pine":
        return spruce(rng, leaf=LEAF["pine"])
    if kind == "redwood":
        return redwood(rng, max_t)
    if kind == "maple_red":
        return maple(rng)
    if kind == "maple_gold":
        return maple(rng, gold=True)
    if kind == "cherry":
        return cherry(rng)
    if kind == "willow":
        return willow(rng)
    if kind == "palm":
        return palm(rng)
    if kind == "jungle":
        return jungle(rng)
    if kind == "jungle_big":
        return jungle(rng, big=True, max_t=max_t)
    if kind == "acacia":
        return acacia(rng)
    if kind == "dark":
        return dark(rng)
    if kind == "swamp":
        return swamp_oak(rng)
    if kind == "dead":
        return dead(rng)
    return oak(rng)


# the reach of the widest crowns and roots from the trunk: chunks generate trees rooted this far outside them
REACH = 6
TALLEST = {"redwood": 34, "jungle_big": 30, "spruce_tall": 25}
