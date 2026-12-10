"""BuildMind: how NPCs decide what to build, design it, organise themselves and raise it block by block.

Three small neural networks work together for every town's builders - the guild's mind:

  * PlannerNet decides what the town needs next (a home, a store and which, a workshop, a farm field, a civic
    building, or an addition to a building already standing) from the town's state: people without a home,
    stores the town would support but lacks, stock levels, wealth, technology, size and happiness.  It starts
    from what the town planner's demand says and learns online from what each finished building did for the town.
  * StyleNet carries the partial blueprints in the builders' heads: trained on the buildings already standing in
    the town (their palette tier, storeys, roof, windows, materials, by culture and district), it predicts what a
    new building on a given lot should look like, so new work fits its street - a poor quarter gets the plain,
    cheap designs its neighbours have, a rich one the grand ones.
  * the beauty critic (build/aesthetics.py) judges how good a design looks.
A design is chosen by varying the culture's prefab building specs and scoring every candidate by
beauty x fit with the neighbourhood x what the town can afford.

Raising it: blueprints of generation 2 are built storey by storey (sentient/build/blueprint.py, order "storey"),
the stairs going up with their storey so builders can climb to the next.  A builder lays only blocks within arm's
reach from a spot they can actually stand on, puts up scaffolding when nothing else reaches (and takes it down when
the building is done), fetches materials from the site's depot (they come out of the town's stock), and when a
material has been missing too long - longer than the crew's patience - uses an alternative the culture accepts.
Builders cooperate like ants: each claims a slice of the work, leaves a building signal on the swarm field where
they work, and willing neighbours who sense it come and take the next slice.
"""
import math
import random

from ..core.rng import hash64, clamp
from ..world import blocks as B
from .nn import MLP

b = B.bid
RES = ["food", "wood", "stone", "ore", "cloth", "goods", "luxury", "fuel"]
UNIT = 0.3                         # stock units a block costs
REACH = 4.5                        # arm's reach from the eyes to the middle of a block
REACH_POLE = 6.5                   # with a long pole or a ladder, for a block nobody can get near (after several tries)
REACH_ANY = 12.0                   # "any way at all" (a rope and pulley, a long ladder) - but from the site, not from afar
SITE_R = 20.0                      # a builder further than this from the block has not got to the site yet
EYE = 1.62
SLICE = 12                         # blocks a builder claims at a time
HARD_POLE, HARD_ANY = 3, 6         # failed tries before a block may be laid from further off / from wherever they are


# ====================================================================================================== materials
_MAT_CACHE = {}


def material_of(bid):
    """Which of the town's stocks a block is made from (None: costs nothing - air, soil, plants)."""
    if bid <= 0:
        return None
    r = _MAT_CACHE.get(bid)
    if r is not None or bid in _MAT_CACHE:
        return r
    d = B.BLOCKS[bid]
    name, mat, tags = d["name"], d.get("mat"), d.get("tags") or []
    if name in ("dirt", "grass", "sand", "gravel", "path", "farmland", "coarse_dirt", "snow_layer", "water") or mat in ("plant", "leaves"):
        r = None
    elif "luxury" in tags or name.startswith(("gold", "jade", "marble", "ancient_trim", "column_marble", "polished_granite")):
        r = "luxury"
    elif B.IS_STATION[bid] or (B.FURNITURE[bid] is not None and mat != "wood"):
        r = "goods"
    elif mat == "wood" or name.startswith(("planks", "log_", "timber", "thatch", "paper_screen", "tatami", "lacquer", "bamboo")):
        r = "wood"
    elif mat == "metal" or name.startswith(("iron", "steel", "brass", "copper", "metal", "rusted", "gear", "pipe")):
        r = "ore"
    elif mat == "glass" or name.startswith(("glass", "window", "steel_window", "neon", "led_", "lamp")):
        r = "goods"
    elif mat == "cloth" or name.startswith(("wool", "carpet", "bed_")):
        r = "cloth"
    else:
        r = "stone"
    _MAT_CACHE[bid] = r
    return r


def bill(bp, start=0, order=None):
    """Stock needed for a blueprint (from block `start` of its construction order on): {res: units}."""
    out = {}
    for (x, y, z, bid, meta) in (order or bp.ordered())[start:]:
        m = material_of(bid)
        if m:
            out[m] = out.get(m, 0.0) + UNIT
    return {k: round(v, 2) for k, v in out.items()}


WOOD_OF = {"hearth": "oak", "frost": "pine", "stone": "pine", "verdant": "jungle", "sun": "acacia", "aurelian": "oak",
           "iron": "pine", "meridian": "oak", "ashen": "dark", "neo": "dark", "elder": "dark"}


def substitute(bid, culture, have):
    """What a builder uses instead of `bid` when its material is short; have(res) -> bool.  None: nothing will do."""
    mat = material_of(bid)
    if mat is None:
        return bid
    name = B.BLOCKS[bid]["name"]
    sh = B.SHAPE[bid]
    wood = B.PLANKS.get(WOOD_OF.get(culture, "oak"), B.PLANKS["oak"])
    stone = b("cobblestone")
    options = []
    if mat in ("stone", "luxury"):
        if sh == "stairs":
            options = [B.STAIRS["cobble"], B.STAIRS["oak"]]
        elif sh == "slab":
            options = [b("slab_cobble"), b("slab_oak")]
        elif sh == "wall":
            options = [B.FENCE["oak"]]
        elif mat == "luxury":
            options = [b("stone_bricks"), stone, wood]
        else:
            options = [stone, b("bricks"), wood]
    elif mat == "ore":
        if B.IS_DOOR[bid]:
            options = [B.DOOR["wood"]]
        elif sh in ("fence", "pane") or name == "iron_bars":
            options = [B.FENCE["oak"]]
        else:
            options = [wood, stone]
    elif mat == "goods":
        if name.startswith(("glass", "window", "steel_window")):
            options = [b("window_frame"), b("paper_screen")]
        elif name.startswith(("led_", "lamp", "neon")):
            options = [b("lantern"), b("torch")]
        else:
            options = []                                  # furniture and stations wait for the goods
    elif mat == "cloth":
        if sh == "bed":
            options = [B.BED["straw"]]
        elif sh == "carpet":
            options = [0]                                # a bare floor
        else:
            options = [wood]
    elif mat == "wood":
        if B.IS_DOOR[bid]:
            options = []
        elif sh in ("stairs",):
            options = [B.STAIRS["cobble"]]
        elif sh == "slab":
            options = [b("slab_cobble")]
        elif sh == "fence":
            options = [b("stone_wall")]
        elif sh == "cube":
            options = [stone, b("bricks")]
    for o in options:
        if o == 0 or have(material_of(o)):
            return o
    return None


# ====================================================================================================== networks
KIND_OPTIONS = ["house", "store", "workshop", "field", "civic", "addition"]
CIVIC = ("school", "clinic", "library", "temple", "town_hall", "guardhouse", "museum", "explorers_lodge")


def town_features(t, st, n_people, homeless, missing_stores, have_stores):
    stock = st.get("stock", {})
    tot = max(1.0, sum(stock.values()))
    size = {"hamlet": 0, "camp": 0, "village": 1, "farm": 1, "fishing": 1, "mining": 1, "monastery": 1, "fortress": 2, "town": 2,
            "industrial": 3, "city": 3, "metropolis": 4}.get(t.get("type"), 1) / 4.0
    return [clamp(homeless / max(1.0, n_people) * 3.0), clamp(n_people / 80.0), float(t.get("wealth", 0.4)), float(t.get("tech", 0.4)),
            float(st.get("happiness", 0.6)), clamp(stock.get("food", 0) / tot * 3), clamp(stock.get("wood", 0) / tot * 3),
            clamp(stock.get("stone", 0) / tot * 3), clamp(len(missing_stores) / 8.0), clamp(have_stores / 30.0), size,
            clamp(st.get("treasury", 0) / 5000.0)]


class PlannerNet:
    """What the town should build next.  Rule priors from the town's demand, plus a learned correction."""
    N_IN = 12

    def __init__(self, seed=0, net=None):
        self.net = net or MLP([self.N_IN, 10, len(KIND_OPTIONS)], out="linear", seed=seed & 0xffff, lr=0.02)
        self.pending = []                 # [tid, kind index, features, t_start, before]

    def priors(self, f):
        homeless, people, wealth, tech, happy, food, wood, stone, missing, have, size, treasury = f
        return [0.25 + homeless * 2.2,                           # house
                0.15 + missing * 1.6 + (0.2 if have < 0.1 else 0),  # store
                0.1 + (wood + stone) * 0.25 + tech * 0.15,      # workshop
                0.12 + (0.6 - food) * 0.8,                       # field
                0.08 + people * 0.4 + size * 0.2 - missing * 0.3,  # civic
                0.12 + wealth * 0.3 + happy * 0.1]               # addition (beautify what stands)

    def scores(self, f):
        learned = self.net.forward(f)
        return [p + 0.5 * l for p, l in zip(self.priors(f), learned)]

    def choose(self, f, rng, allowed):
        sc = self.scores(f)
        best = None
        for i, k in enumerate(KIND_OPTIONS):
            if k not in allowed:
                continue
            v = sc[i] + rng.uniform(0, 0.08)
            if best is None or v > best[0]:
                best = (v, i)
        return (KIND_OPTIONS[best[1]], best[1], [round(s, 3) for s in sc]) if best else (None, None, sc)

    def learn(self, f, idx, reward):
        """A finished building did `reward` for the town: pull the learned score of its kind toward it."""
        y = list(self.net.forward(f))
        pri = self.priors(f)[idx]
        y[idx] = clamp((reward - pri) / 0.5, -2.0, 2.0)
        self.net.learn(f, y)

    def to_json(self):
        return {"net": self.net.to_json(), "pending": self.pending[-20:]}

    @classmethod
    def from_json(cls, d):
        p = cls(net=MLP.from_json(d["net"]))
        p.pending = d.get("pending", [])
        return p


CULTURE_ORDER = ["hearth", "iron", "sun", "frost", "verdant", "aurelian", "meridian", "ashen", "stone", "neo", "elder"]
DISTRICTS = ["residential", "rich", "noble", "poor", "slum", "commercial", "civic", "industrial", "farm"]
ROOFS = ["gable", "steep", "hip", "eave", "flat", "shed", "dome"]
WINS = ["small", "pairs", "tall", "band"]


def style_input(culture, district, tier_hint):
    x = [1.0 if c == culture else 0.0 for c in CULTURE_ORDER]
    x += [1.0 if d == district else 0.0 for d in DISTRICTS]
    x.append(tier_hint / 4.0)
    return x


def style_target(spec, bp=None, palette=None):
    """What a built design looks like, as StyleNet learns it: tier, storeys, roof kind, window style."""
    tier = spec.get("tier", 1) / 4.0
    floors = (bp.meta.get("floors", 1) if bp is not None else spec.get("floors", 1) or 1) / 4.0
    pal = palette or {}
    roof = pal.get("roof_kind") or (spec.get("overrides") or {}).get("roof_kind") or "gable"
    win = pal.get("win_style") or (spec.get("overrides") or {}).get("win_style") or "pairs"
    return [tier, clamp(floors)] + [1.0 if r == roof else 0.0 for r in ROOFS] + [1.0 if w == win else 0.0 for w in WINS]


class StyleNet:
    """The look of a neighbourhood, learned from its standing buildings."""
    N_IN = len(CULTURE_ORDER) + len(DISTRICTS) + 1
    N_OUT = 2 + len(ROOFS) + len(WINS)

    def __init__(self, seed=0, net=None):
        self.net = net or MLP([self.N_IN, 12, self.N_OUT], out="sigmoid", seed=(seed * 7 + 3) & 0xffff, lr=0.03)
        self.trained = 0

    def train(self, samples, epochs=30, seed=1):
        """samples: [(input, target)]"""
        if not samples:
            return
        X = [s[0] for s in samples]
        Y = [s[1] for s in samples]
        self.net.train_batch(X, Y, epochs=epochs, batch=8, rng=random.Random(seed))
        self.trained += len(samples)

    def predict(self, culture, district, tier_hint):
        return self.net.forward(style_input(culture, district, tier_hint))

    def fit(self, pred, target):
        """1 = the design looks just like the street; 0 = nothing like it."""
        d = sum((p - t) ** 2 for p, t in zip(pred, target)) / len(pred)
        return clamp(1.0 - d * 2.5)

    def to_json(self):
        return {"net": self.net.to_json(), "trained": self.trained}

    @classmethod
    def from_json(cls, d):
        s = cls(net=MLP.from_json(d["net"]))
        s.trained = d.get("trained", 0)
        return s


# ====================================================================================================== design
def design(spec, rng, critic=None, style=None, district="residential", afford=1.0, tries=8):
    """Choose a design for `spec`: vary it the way the culture's builders would (roof, windows, storeys, tier within
    reach of the purse) and keep the variant scoring best on beauty x fit with the street x cost.
    Returns (spec, report)."""
    from ..build.city_engine import plot_blueprint
    from ..build.palettes import palette
    best = None
    pred = style.predict(spec.get("culture", "hearth"), district, spec.get("tier", 1)) if style else None
    report = []
    for k in range(max(1, tries)):
        cand = dict(spec)
        ov = dict(spec.get("overrides") or {})
        if k > 0:
            r = rng.random()
            if r < 0.35:
                ov["roof_kind"] = rng.choice(ROOFS[:5])
            elif r < 0.6:
                ov["win_style"] = rng.choice(WINS)
            elif r < 0.8:
                cand["tier"] = int(clamp(spec.get("tier", 1) + rng.choice((-1, 1)), 0, 4))
            else:
                cand["floors"] = rng.randint(1, 3)
            cand["variant"] = rng.randint(0, 999)
        cand["overrides"] = ov or None
        if not cand["overrides"]:
            cand.pop("overrides", None)
        try:
            bp = plot_blueprint({"spec": cand, "rot": 0, "x0": 0, "z0": 0, "x1": cand["w"] - 1, "z1": cand["d"] - 1})
        except Exception:
            continue
        if bp is None or bp.meta.get("unplaced_stations"):
            continue
        beauty = critic.score(bp) if critic else 0.5
        pal = palette(cand.get("culture", "hearth"), cand.get("tier", 1), cand.get("variant", 0), cand.get("tech", 0.5))
        pal.update(cand.get("overrides") or {})
        fit = style.fit(pred, style_target(cand, bp, pal)) if style else 0.5
        cost = sum(bill(bp).values())
        budget = clamp(1.0 - max(0.0, cost - afford) / max(1.0, afford))
        score = 0.45 * beauty + 0.35 * fit + 0.2 * budget
        report.append({"tier": cand.get("tier"), "roof": pal.get("roof_kind"), "win": pal.get("win_style"),
                       "beauty": round(beauty, 2), "fit": round(fit, 2), "budget": round(budget, 2), "score": round(score, 3)})
        if best is None or score > best[0]:
            best = (score, cand)
    report.sort(key=lambda r: -r["score"])
    return (best[1] if best else spec), report[:5]


# ====================================================================================================== reach
def eye_dist(stand, cell):
    """Distance from the eyes of someone standing in feet cell `stand` to the middle of block `cell`."""
    return math.sqrt((stand[0] - cell[0]) ** 2 + (stand[1] + EYE - 0.5 - cell[1]) ** 2 + (stand[2] - cell[2]) ** 2)


# the middle of a block and the middles of its six faces (pulled a little outside): a hand reaches a block when it
# can get to any of them without going through something solid
_TOUCH = ((0.5, 0.5, 0.5), (0.5, 0.5, -0.04), (0.5, 0.5, 1.04), (-0.04, 0.5, 0.5), (1.04, 0.5, 0.5), (0.5, 1.04, 0.5),
          (0.5, -0.04, 0.5))


def clear_line(world, eye, cell, solid, passable=None):
    """Can a hand from the eyes at `eye` (x, y, z) get to block `cell` without passing through anything solid?
    (Reaching over a wall top is fine, through the wall is not.)  passable(c): cells a builder digs through anyway
    (the old ground or rubble where their own design goes)."""
    cx, cy, cz = cell
    ex, ey, ez = eye
    start = (math.floor(ex), math.floor(ey), math.floor(ez))
    for (ox, oy, oz) in _TOUCH:
        tx, ty, tz = cx + ox, cy + oy, cz + oz
        dx, dy, dz = tx - ex, ty - ey, tz - ez
        steps = max(2, int(math.sqrt(dx * dx + dy * dy + dz * dz) / 0.2))
        ok = True
        last = None
        for k in range(1, steps):
            f = k / steps
            c = (math.floor(ex + dx * f), math.floor(ey + dy * f), math.floor(ez + dz * f))
            if c == last or c == start or c == (cx, cy, cz):
                continue
            last = c
            bid = world.get(c[0], c[1], c[2])
            if bid is None or (bid and solid(bid) and not (passable is not None and passable(c))):
                ok = False
                break
        if ok:
            return True
    return False


def can_reach(world, stand_pos, cell, solid, reach=REACH, los=True, passable=None):
    """Someone whose feet are at `stand_pos` (x, y, z floats) can lay or break block `cell` from there."""
    eye = (stand_pos[0], stand_pos[1] + EYE, stand_pos[2])
    if math.dist(eye, (cell[0] + 0.5, cell[1] + 0.5, cell[2] + 0.5)) > reach:
        return False
    return not los or clear_line(world, eye, cell, solid, passable)


def work_spots(world, cell, node_ok, avoid=(), radius=4, solid=None, key=None, want=6, reach=REACH, passable=None):
    """Feet cells from which `cell` can be reached, best first (by `key`, else nearest).  Cells in `avoid` - the rest
    of the building's blocks - are left free, feet and head, so nobody stands where a wall is about to go; with
    `solid` the hand must also get to the block without going through anything (line of sight)."""
    x, y, z = cell
    cand = []
    for dy in range(-5, 4):                       # from well below it (reaching up) to above it (reaching down to a footing)
        for dx in range(-radius, radius + 1):
            for dz in range(-radius, radius + 1):
                c = (x + dx, y + dy, z + dz)
                if c == cell or (c[0], c[1] + 1, c[2]) == cell or c in avoid or (c[0], c[1] + 1, c[2]) in avoid:
                    continue
                d = eye_dist(c, cell)
                if d > reach:
                    continue
                if node_ok(world, c[0], c[1], c[2]):
                    cand.append(((key(c) if key else d + abs(dy) * 0.3), c))
    cand.sort()
    out = []
    for _, c in cand:
        if solid is None or clear_line(world, (c[0] + 0.5, c[1] + EYE, c[2] + 0.5), cell, solid, passable):
            out.append(c)
            if len(out) >= want:
                break
    return out


def ground_ok(bid):
    """Can scaffolding stand on this block so that a builder walks into its foot: the ground or a plain block - not a
    crate, a chest, furniture, a workbench, a fence, a slab or a step (nobody gets onto those from the side)?"""
    return B.SHAPE[bid] in ("cube", "farmland") and not (B.FURNITURE[bid] or B.CONTAINER[bid] or B.IS_STATION[bid])


def scaffold_column(world, cell, footprint, ground_y, solid, reach=REACH, passable=None, avoid_cols=()):
    """Scaffolding to reach `cell`: a column outside the building's footprint, standing on the ground (its first section
    no higher than ground_y + 2 - ground_y being the building's base - on something a builder can walk into its foot
    across, `ground_ok`; never in water), as high as a builder clinging to its top section needs to be to reach the cell
    with a clear line - the shortest such column near the cell.
    [(x, y, z)] cells to fill, bottom up (existing scaffolding is reused), or None."""
    x, y, z = cell
    sc = B.bid("scaffolding")
    best = None
    for r in (1, 2, 3):
        for dx in range(-r, r + 1):
            for dz in range(-r, r + 1):
                if max(abs(dx), abs(dz)) != r:
                    continue
                cx, cz = x + dx, z + dz
                if (cx, cz) in footprint or (cx, cz) in avoid_cols:
                    continue                                      # (avoid_cols: columns nobody could get to)
                for ty in (y, y - 1, y + 1, y - 2):
                    top = (cx, ty, cz)
                    if eye_dist(top, cell) > reach - 0.25:
                        continue
                    head = world.get(cx, ty + 1, cz)
                    if head is None or (head and solid(head)):
                        continue
                    col = []
                    yy = ty
                    ok = True
                    while True:
                        bid = world.get(cx, yy, cz)
                        if bid is None or yy < ground_y - 6 or (bid and B.IS_LIQUID[bid]):
                            ok = False                            # (never into water or lava)
                            break
                        if bid and bid != sc and solid(bid) and not B.REPLACEABLE[bid]:
                            if not ground_ok(bid):
                                ok = False                        # not on a crate, a fence, a bench or a step: nobody
                            break                                 # could walk into its foot - it stands on this
                        if bid and bid != sc and not B.REPLACEABLE[bid]:
                            ok = False                            # a lamp, a sign, a fence post in the way
                            break
                        # (air, plants, a layer of snow or fallen leaves: the section goes in their place)
                        col.append((cx, yy, cz))
                        yy -= 1
                        if len(col) > 24:
                            ok = False
                            break
                    if not ok or not col or col[-1][1] > ground_y + 2:
                        continue                                  # (it must stand on the ground, where a builder can get to it)
                    eye = (cx + 0.5, ty + EYE, cz + 0.5)
                    if not clear_line(world, eye, cell, solid, passable):
                        continue
                    new = sum(1 for c in col if world.get(*c) != sc)
                    score = new + r * 0.7 + abs(ty - y) * 0.3
                    if best is None or score < best[0]:
                        best = (score, col)
        if best is not None and best[0] <= r + 2:
            break                                                 # near enough: don't look further out
    if best is None:
        return None
    col = best[1]
    col.reverse()
    return col


# ====================================================================================================== additions
def addition_parts(e, culture, tier, rng, streets, occupied):
    """Small improvements for a standing building, in its own front yard: a picket fence with a gate where the path
    goes, a lamp by the door, a bench, flowers in boxes under the windows.  Returns [(x, y, z, bid, meta)] or []."""
    if not e.get("door") or not e.get("outside"):
        return []
    dx, dy, dz = e["door"]
    ox, oy, oz = e["outside"]
    fx, fz = ox - dx, oz - dz                          # the direction the door faces
    y = oy
    out = []
    lamp = b("lantern") if tier < 3 else b("street_lamp")
    side = (fz, -fx) if rng.random() < 0.5 else (-fz, fx)
    for k, (ax, az) in enumerate((side, (-side[0], -side[1]))):
        px, pz = ox + ax * 2, oz + az * 2
        if (px, pz) in streets or (px, pz) in occupied:
            continue
        if k == 0:
            out.append((px, y, pz, B.FENCE["oak"], 0))
            out.append((px, y + 1, pz, lamp, 0))
        elif rng.random() < 0.6:
            face = {(0, -1): 0, (1, 0): 1, (0, 1): 2, (-1, 0): 3}.get((fx, fz), 0)
            out.append((px, y, pz, b("bench"), face))
    for k in (-3, 3):
        px, pz = dx + side[0] * k, dz + side[1] * k
        wx, wz = px + fx, pz + fz
        if (wx, wz) in streets or (wx, wz) in occupied:
            continue
        out.append((wx, y, wz, b("potted_plant") if culture not in ("neo",) else b("planter"), 0))
    return out


# ====================================================================================================== debugging
def why_joined(npc, willing, signal):
    """A builder's reason for being on a crew, in words (shown in the NPC debug overlay)."""
    parts = []
    if npc.profession in ("builder", "mason", "carpenter", "laborer"):
        parts.append("it's my trade")
    if signal > 0.05:
        parts.append("the crew's signal is strong here (%.2f)" % signal)
    t = npc.tags
    for tag in ("community", "hardworking", "rustic"):
        if t.get(tag, 0) > 0.4:
            parts.append("%s %.1f" % (tag, t[tag]))
    parts.append("willing %.2f" % willing)
    return ", ".join(parts)
