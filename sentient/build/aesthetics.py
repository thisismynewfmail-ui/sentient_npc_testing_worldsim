"""The beauty system.

A small neural network learns what 'visually good' looks like from the
preconfigured prefab buildings of every culture (positive examples) and from
corrupted versions of them (clashing materials, broken symmetry, missing
roofs, holes, random rubble: negative examples).  It then scores any
structure, including novel ones designed by NPC architects, who mutate
building parameters (materials, roof, windows, proportions, decoration) and
keep the most beautiful variant that still fits their culture and budget.

Beauty feeds back into the simulation: house prices, district desirability,
NPC happiness and the town's 'fame'.
"""
import math
import random

from ..world import blocks as B
from ..ai.nn import MLP
from .house_engine import build_house, PROGRAMS
from .palettes import palette, TIERS, ROOF_STAIRS_FOR

FEATURES = ["symmetry", "window_ratio", "materials", "hue_spread", "roof", "overhang", "aspect", "decor", "trim", "corner",
            "holes", "floors", "furnish", "lights", "clash", "rubble"]
N_FEAT = len(FEATURES)


def _rgb_hue(c):
    r, g, b = [v / 255.0 for v in c]
    mx, mn = max(r, g, b), min(r, g, b)
    if mx - mn < 1e-6:
        return None, mx
    if mx == r:
        h = ((g - b) / (mx - mn)) % 6
    elif mx == g:
        h = (b - r) / (mx - mn) + 2
    else:
        h = (r - g) / (mx - mn) + 4
    return h * 60.0, mx


def features(bp):
    """16 normalised descriptors of a blueprint's exterior and interior."""
    w, d = bp.w, bp.d
    blocks = bp.blocks
    top = bp.meta.get("top", bp.top)
    # facade = front wall z=0 between y 1 and top
    face = {}
    for x in range(w):
        for y in range(1, max(2, top)):
            v = blocks.get((x, y, 0))
            face[(x, y)] = v[0] if v else 0
    # symmetry around the facade centre
    same = tot = 0
    for (x, y), v in face.items():
        mx = w - 1 - x
        if mx <= x:
            continue
        tot += 1
        o = face.get((mx, y), 0)
        if (v == o) or (v and o and B.SHAPE[v] == B.SHAPE[o] and B.OPAQUE[v] == B.OPAQUE[o]):
            same += 1
    symmetry = same / tot if tot else 0.5
    walls = [v for v in face.values() if v]
    glass = sum(1 for v in walls if not B.OPAQUE[v] and B.SHAPE[v] == "cube" or B.SHAPE[v] == "pane")
    window_ratio = glass / max(1, len(walls))
    mats = {}
    for v in walls:
        if B.OPAQUE[v]:
            mats[v] = mats.get(v, 0) + 1
    materials = min(1.0, len([m for m, c in mats.items() if c >= 2]) / 5.0)
    hues = []
    for m in mats:
        h, val = _rgb_hue(B.COLOR[m])
        if h is not None and val > 0.25:
            hues.append(h)
    spread = 0.0
    for i in range(len(hues)):
        for j in range(i + 1, len(hues)):
            dh = abs(hues[i] - hues[j])
            spread = max(spread, min(dh, 360 - dh))
    hue_spread = spread / 180.0
    above = [k for k in blocks if k[1] > top and blocks[k][0]]
    roof = min(1.0, len(above) / max(1.0, w * d * 0.6))
    overhang = 1.0 if any(k[0] < 0 or k[0] >= w for k in above) else 0.0
    aspect = min(1.0, (top / max(1.0, w)) / 1.5)
    outside = [k for k in blocks if (k[2] < 0 or k[0] < 0 or k[0] >= w or k[2] >= d) and k[1] >= 1 and blocks[k][0]]
    decor = min(1.0, sum(1 for k in outside if B.FURNITURE[blocks[k][0]] is not None or B.LIGHT[blocks[k][0]] > 0
                         or B.SHAPE[blocks[k][0]] in ("sign", "potted", "banner")) / 6.0)
    trim = 1.0 if bp.meta.get("floors", 1) > 1 and len({blocks.get((x, 4, 0), (0,))[0] for x in range(w)}) <= 2 and \
        blocks.get((1, 4, 0), (0,))[0] != blocks.get((1, 2, 0), (0,))[0] else 0.0
    corner = 1.0 if blocks.get((0, 1, 0), (0,))[0] and blocks.get((0, 1, 0), (0,))[0] != blocks.get((1, 1, 0), (0,))[0] else 0.0
    holes = sum(1 for (x, y), v in face.items() if v == 0 and not (abs(x - w // 2) <= 0 and y <= 2)) / max(1.0, len(face))
    floors = min(1.0, bp.meta.get("floors", 1) / 6.0)
    inside = [k for k in blocks if 0 < k[0] < w - 1 and 0 < k[2] < d - 1 and blocks[k][0]
              and (B.FURNITURE[blocks[k][0]] is not None or B.IS_STATION[blocks[k][0]] or B.SHAPE[blocks[k][0]] in ("bed", "chair", "table"))]
    furnish = min(1.0, len(inside) / max(1.0, (w - 2) * (d - 2) * bp.meta.get("floors", 1) * 0.25))
    lights = min(1.0, sum(1 for v in blocks.values() if v[0] and B.LIGHT[v[0]] > 0) / max(1.0, bp.meta.get("floors", 1) * 3.0))
    clash = 0.0
    for (x, y), v in face.items():
        o = face.get((x + 1, y), 0)
        if v and o and B.OPAQUE[v] and B.OPAQUE[o] and v != o:
            c1, c2 = B.COLOR[v], B.COLOR[o]
            if sum(abs(a - b_) for a, b_ in zip(c1, c2)) > 260:
                clash += 1
    clash = min(1.0, clash / max(1.0, len(face) * 0.15))
    rubble = min(1.0, sum(1 for v in blocks.values() if v[0] in (B.bid("crate"), B.bid("mossy_cobblestone"), B.bid("cracked_stone_bricks")))
                 / max(1.0, len(walls) * 0.3))
    return [symmetry, window_ratio, materials, hue_spread, roof, overhang, aspect, decor, trim, corner, holes, floors, furnish,
            lights, clash, rubble]


def _corrupt(bp, rng, mode):
    """Make an ugly variant of a blueprint for negative training examples."""
    keys = [k for k, v in bp.blocks.items() if v[0]]
    if mode == "clash":
        loud = [B.bid(n) for n in ("neon_pink", "wool_yellow", "concrete_blue", "gold_block", "wool_green", "terracotta")]
        for k in rng.sample(keys, max(1, len(keys) // 5)):
            if B.OPAQUE[bp.blocks[k][0]]:
                bp.blocks[k] = (rng.choice(loud), 0, bp.blocks[k][2])
    elif mode == "holes":
        for k in rng.sample(keys, max(1, len(keys) // 4)):
            bp.blocks[k] = (0, 0, bp.blocks[k][2])
    elif mode == "noroof":
        top = bp.meta.get("top", bp.top)
        for k in keys:
            if k[1] > top:
                bp.blocks[k] = (0, 0, bp.blocks[k][2])
    elif mode == "asym":
        w = bp.w
        for k in keys:
            if k[0] < w // 2 and k[2] == 0 and 1 <= k[1] and rng.random() < 0.6:
                bp.blocks[k] = (rng.choice([B.bid("cobblestone"), B.bid("planks_birch"), B.bid("bricks")]), 0, bp.blocks[k][2])
    elif mode == "rubble":
        for k in rng.sample(keys, max(1, len(keys) // 6)):
            bp.blocks[k] = (rng.choice([B.bid("crate"), B.bid("mossy_cobblestone"), B.bid("cracked_stone_bricks"), 0]), 0, bp.blocks[k][2])
    bp._ordered = None
    return bp


class Aesthetics:
    def __init__(self, seed=0, net=None):
        self.net = net or MLP([N_FEAT, 14, 8, 1], "sigmoid", seed=seed, lr=0.01)
        self.samples = 0
        self.trained = net is not None

    def train(self, seed=0, n_per=3, epochs=60, progress=None):
        rng = random.Random(seed)
        X, Y = [], []
        cultures = list(TIERS.keys())
        kinds = ["house", "shop", "tavern", "manor", "workshop", "temple"]
        total = len(cultures) * 5 * n_per
        done = 0
        for cult in cultures:
            for tier in range(5):
                for k in range(n_per):
                    spec = {"kind": rng.choice(kinds), "culture": cult, "tier": tier, "w": rng.randint(7, 13), "d": rng.randint(7, 12),
                            "seed": rng.randint(0, 10 ** 6), "variant": rng.randint(0, 50), "residents": 2}
                    good = build_house(spec)
                    X.append(features(good))
                    Y.append([0.55 + 0.1 * tier])  # prefabs are good; richer prefabs are better crafted
                    for mode in ("clash", "holes", "noroof", "asym", "rubble"):
                        if rng.random() < 0.55:
                            bad = _corrupt(build_house(spec), rng, mode)
                            X.append(features(bad))
                            Y.append([0.08 + rng.random() * 0.12])
                    ruined = dict(spec, ruined=True)
                    X.append(features(build_house(ruined)))
                    Y.append([0.05])
                    done += 1
                    if progress and done % 10 == 0:
                        progress("Teaching the eye for beauty", done / total)
        self.net.train_batch(X, Y, epochs=epochs, batch=16, rng=rng)
        self.samples = len(X)
        self.trained = True
        return self.net.loss_ema

    def score(self, bp):
        return round(self.net.predict(features(bp))[0], 4)

    def design(self, spec, rng, tries=8, novelty=0.5):
        """NPC architect: mutate a building spec, keep the most beautiful variant (novel structures)."""
        best_spec = dict(spec)
        best = self.score(build_house(best_spec))
        p = palette(spec.get("culture", "hearth"), spec.get("tier", 1), spec.get("variant", 0), spec.get("tech", 0.5))
        roof_kinds = ["gable", "hip", "steep", "flat", "shed"]
        win_styles = ["small", "pairs", "tall", "band"]
        wall_pool = [p["wall"], p.get("wall2") or p["wall"], p["found"], p.get("trim") or p["wall"], p["corner"] or p["wall"]]
        for i in range(tries):
            cand = dict(best_spec)
            ov = dict(cand.get("overrides") or {})
            r = rng.random()
            if r < 0.25:
                ov["roof_kind"] = rng.choice(roof_kinds)
            elif r < 0.45:
                ov["win_style"] = rng.choice(win_styles)
            elif r < 0.6:
                ov["wall2"] = rng.choice(wall_pool)
            elif r < 0.72:
                rf = rng.choice(list(ROOF_STAIRS_FOR.keys()))
                ov["roof"] = rf
                ov["roof_st"] = ROOF_STAIRS_FOR[rf]
            elif r < 0.84:
                cand["w"] = max(7, min(15, cand["w"] + rng.choice((-1, 1))))
            else:
                cand["floors"] = max(1, min(3, cand.get("floors", 1) + rng.choice((-1, 1))))
            cand["overrides"] = ov
            cand["seed"] = rng.randint(0, 10 ** 6)
            sc = self.score(build_house(cand))
            # novelty bonus keeps architects from converging on one design
            nov = novelty * 0.03 * len(ov)
            if sc + nov > best:
                best, best_spec = sc + nov, cand
        return best_spec, best

    def to_json(self):
        return {"net": self.net.to_json(), "samples": self.samples}

    @classmethod
    def from_json(cls, d):
        a = cls(net=MLP.from_json(d["net"]))
        a.samples = d.get("samples", 0)
        return a
