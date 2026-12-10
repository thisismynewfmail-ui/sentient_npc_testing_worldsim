"""Senses: sight (vision cone + voxel raycasts), hearing (directional, attenuated) and awareness.

Sight
  * field of view ~120 degrees (central 60 degrees sharp, periphery slower to notice)
  * range scales with light: full daylight ~40 blocks, moonlit night ~12, plus light
    from nearby lamps/torches/fires at the target
  * a 3D DDA raycast from the eyes to the target's head and chest: opaque blocks
    block sight, leaves / tall grass / crops reduce visibility (vegetation density),
    glass and fences let sight through
  * crouching, stillness, darkness and the target's stealth skill slow detection;
    awareness builds up over time and decays when the target is out of view
Hearing
  * every noise has a loudness and a kind (footsteps, voice, gunshot, scream, a
    call for help, thunder, door, breaking block); perceived loudness falls with distance and
    with walls in between; anxious or stressed listeners (and anyone at night)
    are more sensitive; the brain learns the direction to the source
"""
import math

from ..world import blocks as B

FOLIAGE = {B.bid(n): d for n, d in (("tall_grass", 0.25), ("fern", 0.25), ("leaves_oak", 0.45), ("leaves_birch", 0.45),
                                      ("leaves_pine", 0.5), ("leaves_jungle", 0.55), ("leaves_acacia", 0.4), ("leaves_dark", 0.55),
                                      ("leaves_blossom", 0.4), ("leaves_autumn", 0.45), ("sugarcane", 0.3), ("reeds", 0.25),
                                      ("crop_wheat", 0.2), ("crop_hops", 0.3), ("crop_grape", 0.25), ("berry_bush", 0.35),
                                      ("vine", 0.2), ("hay_bale", 1.0))}
SEE_THROUGH = set(b["id"] for b in B.BLOCKS if not b["opaque"]) | {0}
LIGHT_BLOCKS = set(b["id"] for b in B.BLOCKS if b["light"] > 0)


def raycast_visibility(world, a, b, max_steps=None):
    """1.0 = clear line of sight, 0 = blocked.  Foliage attenuates multiplicatively.  The whole way is traced:
    (a fixed step budget used to stop short on long rays and report them clear - sight through walls at range)."""
    x0, y0, z0 = a
    x1, y1, z1 = b
    dx, dy, dz = x1 - x0, y1 - y0, z1 - z0
    dist = math.sqrt(dx * dx + dy * dy + dz * dz)
    if dist < 1e-6:
        return 1.0
    dx /= dist
    dy /= dist
    dz /= dist
    ix, iy, iz = int(math.floor(x0)), int(math.floor(y0)), int(math.floor(z0))
    ex, ey, ez = int(math.floor(x1)), int(math.floor(y1)), int(math.floor(z1))
    sx = 1 if dx > 0 else -1
    sy = 1 if dy > 0 else -1
    sz = 1 if dz > 0 else -1
    tdx = abs(1.0 / dx) if dx else 1e30
    tdy = abs(1.0 / dy) if dy else 1e30
    tdz = abs(1.0 / dz) if dz else 1e30
    tx = ((ix + (1 if dx > 0 else 0)) - x0) / dx if dx else 1e30
    ty = ((iy + (1 if dy > 0 else 0)) - y0) / dy if dy else 1e30
    tz = ((iz + (1 if dz > 0 else 0)) - z0) / dz if dz else 1e30
    vis = 1.0
    steps = abs(ex - ix) + abs(ey - iy) + abs(ez - iz) + 2
    if max_steps is not None:
        steps = min(steps, max_steps)
    for _ in range(min(steps, 1200)):
        if (ix, iy, iz) == (ex, ey, ez):
            return vis
        if tx < ty and tx < tz:
            ix += sx
            tx += tdx
        elif ty < tz:
            iy += sy
            ty += tdy
        else:
            iz += sz
            tz += tdz
        if (ix, iy, iz) == (ex, ey, ez):
            return vis
        bid = world.get(ix, iy, iz)
        if bid is None:
            return 0.0
        if bid == 0:
            continue
        f = FOLIAGE.get(bid)
        if f is not None:
            vis *= (1.0 - f)
            if vis < 0.05:
                return 0.0
            continue
        if bid in SEE_THROUGH:
            if B.SHAPE[bid] == "door" and not (world.get_meta(ix, iy, iz) & 4):
                return 0.0
            if B.IS_LIQUID[bid]:
                vis *= 0.75
            continue
        return 0.0
    return 0.0                    # never got there: no line of sight


def light_at(world, pos, daylight, cache=None):
    """0..1 light level at a position: sky light (if open sky) or nearby emitters."""
    x, y, z = int(math.floor(pos[0])), int(math.floor(pos[1] + 1)), int(math.floor(pos[2]))
    key = (x >> 1, y >> 1, z >> 1)
    if cache is not None and key in cache:
        return cache[key]
    sky = 1.0
    for yy in range(y + 1, min(127, y + 30)):
        v = world.get(x, yy, z)
        if v and B.OPAQUE[v]:
            sky = 0.25  # indoors / under cover: indirect light only
            break
    lvl = sky * daylight
    best = 0.0
    for dx in range(-6, 7, 2):
        for dz in range(-6, 7, 2):
            for dy in (-1, 0, 1, 2):
                v = world.get(x + dx, y + dy, z + dz)
                if v and v in LIGHT_BLOCKS:
                    d = math.sqrt(dx * dx + dz * dz + dy * dy)
                    best = max(best, B.LIGHT[v] / 15.0 * max(0.0, 1.0 - d / 9.0))
    lvl = max(lvl, best)
    if cache is not None:
        cache[key] = lvl
    return lvl


def view_check(world, eye, yaw, target_head, target_chest, fov_deg=120.0, rng_light=40.0, light=1.0):
    """How well an observer at `eye` facing `yaw` sees a target.  Returns (visibility 0..1, distance, angle_deg)."""
    dx = target_chest[0] - eye[0]
    dz = target_chest[2] - eye[2]
    dy = target_chest[1] - eye[1]
    dist = math.sqrt(dx * dx + dy * dy + dz * dz)
    fwd = (-math.sin(yaw), -math.cos(yaw))
    hd = math.hypot(dx, dz)
    if hd < 1e-6:
        return 1.0, dist, 0.0
    cosang = (dx * fwd[0] + dz * fwd[1]) / hd
    ang = math.degrees(math.acos(max(-1.0, min(1.0, cosang))))
    if ang > fov_deg / 2:
        return 0.0, dist, ang
    max_range = 8.0 + (rng_light - 8.0) * light
    if dist > max_range:
        return 0.0, dist, ang
    v = max(raycast_visibility(world, eye, target_head), raycast_visibility(world, eye, target_chest))
    if v <= 0:
        return 0.0, dist, ang
    falloff = 1.0 - (dist / max_range) ** 2
    periph = 1.0 if ang < 30 else 1.0 - (ang - 30) / (fov_deg / 2 - 30 + 1e-6) * 0.6
    return max(0.0, v * falloff * periph), dist, ang


class Noise:
    __slots__ = ("pos", "loud", "kind", "src", "t", "data")

    def __init__(self, pos, loud, kind, src, t, data=None):
        self.pos, self.loud, self.kind, self.src, self.t, self.data = pos, loud, kind, src, t, data


def hear(world, ear, noise, sensitivity=1.0):
    """Perceived loudness 0..1 and direction (yaw) of a noise."""
    dx = noise.pos[0] - ear[0]
    dy = noise.pos[1] - ear[1]
    dz = noise.pos[2] - ear[2]
    d = math.sqrt(dx * dx + dy * dy + dz * dz)
    # a call for help ("help": someone shut in or held, shouting for anyone to come) is a voice at its loudest - as far
    # as a scream; it used to fall through to the default and carried no further than talking
    base = {"footsteps": 10.0, "voice": 22.0, "shout": 45.0, "scream": 60.0, "help": 60.0, "gunshot": 140.0, "thunder": 220.0,
            "door": 14.0, "break": 18.0, "fight": 30.0, "music": 30.0, "explosion": 160.0, "animal": 26.0, "bell": 120.0,
            "callout": 55.0, "alarm": 60.0}.get(noise.kind, 20.0)      # (alarm: "Rad hounds! Get inside!", a scream's reach)
    rng = base * noise.loud * sensitivity
    if d > rng:
        return 0.0, None, d
    # walls muffle: a cheap occlusion test
    occl = raycast_visibility(world, ear, noise.pos, max_steps=48) if d < 48 else 0.5
    muff = 0.55 + 0.45 * occl
    level = (1.0 - d / rng) * muff
    yaw = math.atan2(-dx, -dz)
    return max(0.0, level), yaw, d
