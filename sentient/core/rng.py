"""Deterministic hashing and random helpers.

Python's built-in hash() is salted per process for strings, so everything that
must be reproducible across processes (worker pools) and sessions goes through
these functions instead.
"""
import math
import random

MASK64 = (1 << 64) - 1
MASK32 = (1 << 32) - 1


def splitmix64(x):
    x = (x + 0x9E3779B97F4A7C15) & MASK64
    z = x
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
    return z ^ (z >> 31)


def str_hash(s):
    """FNV-1a 64 bit hash of a string (stable across runs)."""
    h = 0xCBF29CE484222325
    for ch in s.encode("utf-8"):
        h ^= ch
        h = (h * 0x100000001B3) & MASK64
    return h


def hash64(*args):
    h = 0x1234567
    for a in args:
        if isinstance(a, str):
            v = str_hash(a)
        elif isinstance(a, float):
            v = int(a * 1000003) & MASK64
        else:
            v = int(a) & MASK64
        h = splitmix64(h ^ v)
    return h


def hash32(*args):
    return hash64(*args) & MASK32


def hash01(*args):
    """Deterministic float in [0, 1)."""
    return (hash64(*args) >> 11) / float(1 << 53)


def rng_for(*args):
    """A random.Random seeded deterministically from the arguments."""
    return random.Random(hash64(*args))


def weighted_choice(rng, items, weights):
    total = 0.0
    for w in weights:
        total += max(0.0, w)
    if total <= 0:
        return rng.choice(items)
    r = rng.random() * total
    acc = 0.0
    for it, w in zip(items, weights):
        acc += max(0.0, w)
        if r <= acc:
            return it
    return items[-1]


def weighted_dict_choice(rng, d):
    keys = list(d.keys())
    return weighted_choice(rng, keys, [d[k] for k in keys])


def gauss_clamped(rng, mu, sigma, lo, hi):
    return max(lo, min(hi, rng.gauss(mu, sigma)))


def clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


def lerp(a, b, t):
    return a + (b - a) * t


def smoothstep(e0, e1, x):
    if e1 == e0:
        return 0.0 if x < e0 else 1.0
    t = clamp((x - e0) / (e1 - e0))
    return t * t * (3 - 2 * t)


def sigmoid(x):
    if x < -40:
        return 0.0
    if x > 40:
        return 1.0
    return 1.0 / (1.0 + math.exp(-x))


def dist2(ax, az, bx, bz):
    dx = ax - bx
    dz = az - bz
    return dx * dx + dz * dz


def seg_dist(px, pz, ax, az, bx, bz):
    """Distance from point to segment and the segment parameter t."""
    vx = bx - ax
    vz = bz - az
    L2 = vx * vx + vz * vz
    if L2 <= 1e-9:
        return math.hypot(px - ax, pz - az), 0.0
    t = ((px - ax) * vx + (pz - az) * vz) / L2
    t = 0.0 if t < 0 else 1.0 if t > 1 else t
    qx = ax + vx * t
    qz = az + vz * t
    return math.hypot(px - qx, pz - qz), t
