"""Situational awareness: where am I, can I get out of here, who else is here like me - and what that means to me.

Each person's situation is read again every so often, and at once after anything that might change it: being set
down out of a capsule or by a hand from the sky, a door locked on them, a wall going up around them, a door that
won't open, a way that leads nowhere.

  enclosure   A bounded flood fill over the same walkable cells the path planner uses - stairs, ladders, drops,
              swimming and every door they can open (a locked door is a wall unless they hold its key).  If the fill
              runs dry before CAP cells, they are shut in.  The space is then looked over the way someone would look
              around a room they can't leave: how big it is, whether it has sky above it, its locked doors, its windows,
              and the thin, weak places in its walls (wood, glass, earth) where someone could break through to
              somewhere else - and how long that would take with bare hands or with the tools they carry.  An enclosed
              space is shared by everyone standing in it, and forgotten when a block near it changes.

  cues        Being shut in (the smaller the space, the stronger the cue), a locked door, the time it has gone on,
              having been set down somewhere by someone (a capsule, a hand from the sky), a collar round the neck, an
              unfamiliar place far from home, the dark - and people close by, strangers, dressed exactly as they are,
              or as bare as they are: the look of fellow prisoners.

  belief      Captivity (0..1) rises toward what the cues add up to - faster for the anxious and the suspicious - and
              fades slowly once they are out.  'Trapped' (shut in with nobody to blame: a pit, a cave-in) is told apart
              from 'captive' (someone did this to them), and the one they blame is remembered.

  frantic     How hard it presses on them right now: belief with fear and nerves, failed attempts, a small or dark
              space, against their calm and their courage.  It sharpens their senses (more often, a wider eye, keener
              ears), makes them run and shout, and pushes the rest of their life aside.

  hope        Falls with every attempt that fails and with time; fellow captives and a hopeful nature hold it up.
              When it is gone the frantic searching gives way to despair.

What they do about it - search the walls and try the doors, break through, call for help, plead with their captor,
cower, despair, follow whoever finds the way out, report it once they are free - is chosen by the brain (see
Brain.candidates) from what is kept here, and carried out by the escape actions in actions.py.
"""
import math
import random

from ..core.rng import clamp
from ..world import blocks as B
from . import nav
from . import display_lines as DL         # the realisation of someone held in a Display Stand's field (sim/display.py)

CAP = 420              # a fill this big without running dry: the place is open, not an enclosure
SMALL = 14             # a cell, a cupboard, a pit
ROOM = 60              # a room
RECHECK = 45.0         # routine re-check while going about their life (seconds, with jitter)
RECHECK_HOT = 4.0      # while the question is open: just set down, a door that wouldn't open, belief rising
OPEN = "open"          # lookup(): known to be open

# seconds per point of hardness to get through a material with bare hands - kicking, pounding, clawing - for an
# average adult (None: not without tools).  A wooden door takes half a minute of kicking; glass is smashed at once
HAND = {"glass": 3.0, "leaves": 2.0, "plant": 1.5, "cloth": 3.5, "dirt": 7.0, "sand": 6.0, "gravel": 7.0, "snow": 3.0,
        "grass": 8.0, "wood": 9.5}
TOOL_K = 2.6           # with the right tool (an axe for wood, a pickaxe for stone and metal, a shovel for earth)
BREAK_SHAPES = {"cube", "door", "pane", "fence", "slab", "log"}


# ---------------------------------------------------------------------------------------------- the space itself
class Region:
    """An enclosed space: every walkable cell someone inside can reach, and what bounds it."""
    __slots__ = ("cells", "bbox", "t", "size", "locked", "breaches", "windows", "sky", "seed", "rid", "keyed")

    def __init__(self, cells, t, seed, rid):
        self.cells = cells
        xs = [c[0] for c in cells]
        ys = [c[1] for c in cells]
        zs = [c[2] for c in cells]
        self.bbox = (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))
        self.t = t
        self.size = len(cells)
        self.seed = seed
        self.rid = rid
        self.locked = []       # [(door cell, inside cell next to it)]
        self.breaches = []     # ways to break through, cheapest first (see analyse)
        self.windows = 0
        self.sky = 0.0         # share of the floor open to the sky (a pit, a walled yard) - not a room
        self.keyed = False     # computed for someone holding a key that mattered (not shared with others)

    def near(self, x, y, z, pad=2):
        b = self.bbox
        return b[0] - pad <= x <= b[3] + pad and b[1] - pad - 1 <= y <= b[4] + pad + 2 and b[2] - pad <= z <= b[5] + pad

    def centre(self):
        b = self.bbox
        return ((b[0] + b[3]) / 2.0 + 0.5, b[1], (b[2] + b[5]) / 2.0 + 0.5)

    def summary(self):
        return {"size": self.size, "locked": len(self.locked), "breaches": len(self.breaches), "windows": self.windows,
                "sky": round(self.sky, 2), "rid": self.rid}


def hand_time(bid):
    """Seconds for an average adult to get through this block bare-handed, or None."""
    if not bid:
        return 0.0
    b = B.BLOCKS[bid]
    h = b.get("hardness")
    if h is None or h < 0 or B.SHAPE[bid] not in BREAK_SHAPES or B.CONTAINER[bid] or B.IS_STATION[bid]:
        return None
    k = HAND.get(b.get("mat"))
    return None if k is None else max(2.0, h * k)


def tool_time(bid, tool):
    """Seconds with a tool of this kind ('axe', 'pickaxe', 'shovel'), or None if it doesn't help."""
    if not bid:
        return 0.0
    b = B.BLOCKS[bid]
    h = b.get("hardness")
    if h is None or h < 0 or B.SHAPE[bid] not in BREAK_SHAPES or B.CONTAINER[bid] or B.IS_STATION[bid]:
        return None
    if b.get("tool") and b.get("tool") == tool:
        return max(1.2, h * TOOL_K)
    return None


def _blocks_body(world, x, y, z, bid):
    return bool(bid) and bool(nav.block_boxes(world, x, y, z, bid))


def analyse(world, reg):
    """Look the space over: locked doors, windows, open sky and the places where breaking a block or two would lead
    somewhere new (a thin wall with standing room beyond it)."""
    cells = reg.cells
    breaches = {}
    windows = 0
    locked = {}
    for (x, y, z) in cells:
        for dx, dz in B.DIRS:
            nx, nz = x + dx, z + dz
            if (nx, y, nz) in cells or (nx, y + 1, nz) in cells or (nx, y - 1, nz) in cells:
                continue
            fb = world.get(nx, y, nz)
            hb = world.get(nx, y + 1, nz)
            if fb is None or hb is None:
                continue
            door = fb and B.SHAPE[fb] == "door"
            if door and world.get_meta(nx, y, nz) & B.DOOR_LOCKED:
                locked.setdefault((nx, y, nz), (x, y, z))
            blocking = [(nx, yy, nz, bb) for yy, bb in ((y, fb), (y + 1, hb)) if _blocks_body(world, nx, yy, nz, bb)]
            if not blocking:
                continue                          # a ledge or a hole, not a wall
            if any(B.BLOCKS[bb].get("mat") == "glass" for _, _, _, bb in blocking):
                windows += 1
            # does breaking through lead anywhere?  standing room beyond the wall, somewhere not already inside
            beyond = None
            bx, bz = nx + dx, nz + dz
            for yy in (y, y - 1, y + 1, y - 2):
                if (bx, yy, bz) in cells:
                    beyond = None
                    break
                if nav.node_ok(world, bx, yy, bz):
                    beyond = (bx, yy, bz)
                    break
            if beyond is None:
                continue
            under = world.get(nx, y - 1, nz)
            if not under or not B.SOLID[under]:
                continue                          # nothing to stand on in the gap
            if door:
                # a door goes as one: both halves
                parts = [(nx, y, nz)] + ([(nx, y + 1, nz)] if hb and B.SHAPE[hb] == "door" else [])
                ids = [fb] + ([hb] if len(parts) > 1 else [])
                t = hand_time(fb)
                kind = "door"
            else:
                parts = [(px, py, pz) for px, py, pz, _ in blocking]
                ids = [bb for _, _, _, bb in blocking]
                times = [hand_time(bb) for bb in ids]
                t = None if any(v is None for v in times) else sum(times)
                kind = "window" if any(B.BLOCKS[bb].get("mat") == "glass" for bb in ids) else "wall"
            key = (nx, y, nz)
            old = breaches.get(key)
            cand = {"pos": key, "from": (x, y, z), "dir": (dx, dz), "blocks": parts, "ids": ids, "hand": t, "kind": kind,
                    "beyond": beyond}
            if old is None or (old["hand"] is None and t is not None):
                breaches[key] = cand
    reg.locked = list(locked.items())
    br = list(breaches.values())
    br.sort(key=lambda b: (b["hand"] is None, b["hand"] if b["hand"] is not None else 1e9))
    reg.breaches = br[:24]
    reg.windows = windows
    # sky: a pit or a walled yard is open above; a room isn't
    sample = list(cells)[:: max(1, len(cells) // 10)][:10]
    open_ = 0
    for (x, y, z) in sample:
        sky = True
        for yy in range(y + 2, min(127, y + 26)):
            v = world.get(x, yy, z)
            if v and B.OPAQUE[v]:
                sky = False
                break
        open_ += sky
    reg.sky = open_ / float(len(sample) or 1)


class Situations:
    """The shared store of enclosed spaces found recently (one per space, used by everyone in it) and of places
    found open, kept until a block nearby changes."""

    def __init__(self, world):
        self.world = world
        self.regions = []
        self.opens = []
        self.rid = 0
        self.fills = 0           # statistics
        self.nodes = 0

    def lookup(self, cell, now, keys=None):
        """Region (shut in), OPEN, or None (not known: a fill is needed)."""
        for reg in self.regions:
            if cell in reg.cells and now - reg.t < 120.0:
                if reg.keyed:
                    continue
                if reg.locked and keys is not None and any(keys(*d) for d, _ in reg.locked):
                    continue                      # they hold the key to one of its locked doors: not shut in for them
                return reg
        for c, t in self.opens:
            if now - t < 40.0 and abs(c[0] - cell[0]) <= 3 and abs(c[2] - cell[2]) <= 3 and abs(c[1] - cell[1]) <= 2:
                return OPEN
        return None

    def start(self, cell, keys=None):
        """Begin a fill from a feet cell; continue it with .step(budget), then hand it to finish()."""
        def cost(x, y, z):
            return 0.0
        cost.keys = keys
        far = (cell[0] + 100000, cell[1], cell[2] + 100000)
        ps = nav.PathSearch(self.world, cell, far, max_nodes=CAP, cost_fn=cost)
        if ps.failed:
            return None
        ps.keyed_by = keys
        self.fills += 1
        return ps

    def finish(self, ps, now):
        self.nodes += getattr(ps, "expanded", 0)
        if ps.failed or not hasattr(ps, "came"):
            return None
        if ps.openh or ps.expanded >= ps.max_nodes:
            self.opens.append((ps.start, now))
            if len(self.opens) > 64:
                del self.opens[:16]
            return OPEN
        self.rid += 1
        reg = Region(set(ps.came), now, ps.start, self.rid)
        analyse(self.world, reg)
        # found by someone who let themselves through a locked door with their key: the space is theirs, not everyone's
        reg.keyed = any(nav.door_locked(self.world, *c) for c in reg.cells)
        self.regions = [r for r in self.regions if not (r.cells & reg.cells)] + [reg]
        if len(self.regions) > 16:
            self.regions = self.regions[-16:]
        return reg

    def on_block(self, x, y, z):
        """A block changed: forget what it might have changed."""
        if self.regions:
            self.regions = [r for r in self.regions if not r.near(x, y, z)]
        if self.opens:
            self.opens = [o for o in self.opens if abs(o[0][0] - x) > 14 or abs(o[0][2] - z) > 14 or abs(o[0][1] - y) > 8]


# ---------------------------------------------------------------------------------------------- fellow prisoners
def outfit_sig(n):
    """What they're wearing, garment by garment - the same cut in the same colours and pattern counts as the same."""
    return {(slot, it.get("k") or it.get("name"), it.get("col"), it.get("pat")) for slot, it in (n.outfit or {}).items() if it}


def fellows(mgr, n, now):
    """People right by them whom they have seen in the last little while, dressed exactly as they are - or as bare -
    and who aren't family, nor their household at home or their workmates at work (in the same uniform, say):
    [(id, weight, 'same' | 'bare')]."""
    me = outfit_sig(n)
    bare = n.modesty_exposure()
    e = mgr.s.townreg.building_at(n.pos[0], n.pos[2])
    here = e["key"] if e else None
    home = (n.d.get("home") or {}).get("key")
    job = (n.d.get("job") or {}).get("key")
    home = home if (home and here == home) else None
    job = job if (job and here == job) else None
    out = []
    for oid, t in (getattr(n, "seen_last", None) or {}).items():
        if now - t > 20.0:
            continue                              # seen with their own eyes, lately (not just heard)
        o = mgr.active.get(oid)
        if o is None or o is n or not o.alive or math.dist(o.pos, n.pos) > 8.0:
            continue
        if n.d.get("display") and o.d.get("display"):
            out.append((o.id, 0.8, "held"))            # someone else held in a field beside them: in the same boat
            continue
        r = n.mind.rel.get(o.id) or {}
        if r.get("kin") or r.get("romance", 0) > 0.4:
            continue
        if home and (o.d.get("home") or {}).get("key") == home:
            continue
        if job and (o.d.get("job") or {}).get("key") == job:
            continue
        them = outfit_sig(o)
        both_bare = bare > 0.55 and o.modesty_exposure() > 0.55
        sim = len(me & them) / float(len(me | them)) if (me and them) else 0.0
        if both_bare or (sim >= 0.75 and len(me | them) >= 2):
            out.append((o.id, 1.0 if r.get("familiarity", 0) < 0.25 else 0.6, "bare" if both_bare else "same"))
    return out


# ---------------------------------------------------------------------------------------------- per person
def state(n):
    st = getattr(n, "situ", None)
    if st is None:
        st = n.situ = {"next": None, "encl": None, "fill": None, "t": None, "dirty": False, "next_dirty": 0.0,
                       "b": 0.0, "frantic": 0.0, "hope": 1.0, "kind": None, "by": None, "fellows": [], "fel_t": -1e9,
                       "cues": {}, "cornered": None, "captor": None}
    return st


def record(n):
    """The belief they carry with them (saved): {b, kind, by, since, in_since, tries, hope, realised, ...}."""
    cap = n.d.get("captive")
    if cap is None:
        cap = n.d["captive"] = {"b": 0.0, "kind": None, "by": None, "since": None, "in_since": None, "tries": 0, "hope": 1.0,
                                "realised": False, "frantic": 0.0}
    return cap


def mark(n, hot=True):
    """Ask for a fresh look at their surroundings soon (something changed around them)."""
    st = state(n)
    st["dirty"] = True


def busy(n):
    """Is there anything to think about at all? (Most people, most of the time: no - and it costs nothing.)"""
    st = getattr(n, "situ", None)
    cap = n.d.get("captive")
    return bool((st and (st.get("encl") is not None or st.get("fill") is not None)) or n.d.get("placed") or n.d.get("collar")
                or n.d.get("display") or (cap and (cap.get("b", 0) > 0.01 or cap.get("realised"))))


def update(mgr, n, now):
    """Called with each look around (perception tick)."""
    st = state(n)
    last = st["t"]
    st["t"] = now
    dt = 0.35 if last is None else max(0.0, min(2.0, now - last))
    _enclosure(mgr, n, st, now)
    _appraise(mgr, n, st, now, dt)


def _keys(mgr, n):
    def keys(x, y, z):
        return mgr.has_key(n, x, y, z)
    return keys


def _enclosure(mgr, n, st, now):
    sm = mgr.situ
    if n.d.get("display"):
        # held up in a Display Stand's field (sim/display.py): the field is the prison, not a room - and a room they
        # were caught in is behind them (no 'got out': the field's hope runs from when it took them)
        st["fill"] = None
        st["encl"] = None
        cap = n.d.get("captive")
        if cap is not None and cap.get("in_since") is not None:
            cap["in_since"] = None
        return
    if st["next"] is None:
        # first look after they come into the world: at once if something is going on, else some time soon
        st["next"] = now + (0.3 if busy(n) else random.uniform(3.0, RECHECK))
    fill = st.get("fill")
    if fill is not None:
        if not fill.done:
            fill.step(mgr.situ_budget(n, 140))
        if fill.done:
            st["fill"] = None
            _set_encl(n, st, sm.finish(fill, now), now)
        return
    if not n.on_ground and not (n.sitting or n.sleeping):
        return                                  # mid-air or mid-stride over a gap: look again once they land
    due = now >= st["next"] or (st["dirty"] and now >= st["next_dirty"])
    if not due:
        return
    cap = n.d.get("captive") or {}
    hot = cap.get("b", 0) > 0.12 or st.get("encl") not in (None, OPEN) or bool(n.d.get("placed")) or bool(n.d.get("collar"))
    st["dirty"] = False
    st["next_dirty"] = now + 2.5
    st["next"] = now + (RECHECK_HOT if hot else RECHECK) * (0.75 + 0.5 * random.random())
    cell = (int(math.floor(n.pos[0])), int(math.floor(n.pos[1] + 0.05)), int(math.floor(n.pos[2])))
    keys = _keys(mgr, n)
    reg = sm.lookup(cell, now, keys)
    if reg is not None:
        _set_encl(n, st, reg, now)
        return
    fill = sm.start(cell, keys)
    if fill is None:
        return
    st["fill"] = fill
    fill.step(mgr.situ_budget(n, 140))
    if fill.done:
        st["fill"] = None
        _set_encl(n, st, sm.finish(fill, now), now)


def _set_encl(n, st, reg, now):
    if reg is None:
        return                                  # couldn't tell (mid-air, swimming): keep what we had
    prev = st.get("encl")
    st["encl"] = None if reg is OPEN else reg
    st["open_t"] = now if reg is OPEN else st.get("open_t")
    cap = n.d.get("captive")
    if reg is not OPEN:
        if cap is None:
            cap = record(n)
        if cap.get("in_since") is None:
            cap["in_since"] = now
    elif cap is not None and cap.get("in_since") is not None:
        cap["in_since"] = None
        if prev is not None:
            st["got_out"] = now                 # was shut in, isn't now


def _appraise(mgr, n, st, now, dt):
    reg = st.get("encl")
    placed = n.d.get("placed")
    if placed and now - placed.get("t", now) > 3600.0:
        n.d.pop("placed", None)
        placed = None
    collar = n.d.get("collar")
    disp = n.d.get("display")                     # held in a Display Stand's field (sim/display.py)
    if now - st["fel_t"] > 2.0:
        st["fel_t"] = now
        st["fellows"] = fellows(mgr, n, now)
    fel = st["fellows"]
    cap = n.d.get("captive")
    if reg is None and not placed and not collar and not disp and not fel and not (cap and (cap.get("b", 0) > 0.005 or cap.get("realised"))):
        mgr.captives.discard(n.id)
        st["b"] = st["frantic"] = 0.0
        st["kind"] = st["by"] = None
        st["cues"] = {}
        if cap is not None:
            n.d.pop("captive", None)
        n.debug.pop("situ", None)
        return
    cap = record(n)
    tags = n.tags
    courage = n.stats.get("courage", 0.5)
    calm = tags.get("calm", 0)
    anxious = tags.get("anxious", 0)
    cues = {}
    by = None
    # shut in
    if reg is not None:
        cues["shut"] = 0.4 + (0.2 if reg.size <= SMALL else 0.1 if reg.size <= ROOM else 0.0) + (0.12 if reg.locked else 0.0)
        if cap.get("in_since") is not None:
            cues["time"] = 0.22 * min(1.0, (now - cap["in_since"]) / 420.0)
        if reg.locked:
            by = mgr.s.player.id                  # only the stranger with the keys locks people in
        light = n.debug.get("light", 0.5)
        if light < 0.12:
            cues["dark"] = 0.06
    if placed:
        cues["placed"] = 0.3 * max(0.0, 1.0 - (now - placed.get("t", now)) / 1200.0)
        by = by or placed.get("by")
    if collar:
        cues["collar"] = 0.55
        by = collar.get("by") or by
    if disp:
        # constant while held (a collar is 0.55; being set down somewhere fades): stronger the more it hurts
        cues["display"] = 0.6 + 0.1 * min(1.0, (getattr(n, "disp_rt", None) or {}).get("felt", 0.0))
        by = disp.get("by") or by
    nf = sum(w for _, w, _ in fel)
    if nf >= 1.2:
        # more than one stranger right here, dressed exactly as they are (or as bare): a sign, not a coincidence -
        # all the more so for someone who has just found themselves somewhere they didn't go
        cues["fellows"] = 0.24 if nf < 2.5 else 0.32
        if placed or collar or reg is not None:
            cues["together"] = 0.1
    home = (n.d.get("home") or {}).get("stand") or (n.d.get("home") or {}).get("bed")
    if home and math.dist(home, n.pos) > 160 and (cues.get("shut") or cues.get("placed") or cues.get("fellows")):
        cues["far"] = 0.08
    al = st.get("alarm")
    if al and now - al[0] < 150.0 and (cues or fel):
        cues["alarm"] = 0.14                      # someone here in the same boat said it out loud
    target = clamp(sum(cues.values()))
    own = False
    if reg is not None and not reg.locked and not placed and not collar:
        # shut in at home or at work (a room whose only way out is blocked by furniture, say): odd, not frightening
        e = mgr.s.townreg.building_at(reg.seed[0], reg.seed[2])
        if e is not None and e["key"] in ((n.d.get("home") or {}).get("key"), (n.d.get("job") or {}).get("key")):
            own = True
            target *= 0.25
    kind = "captive" if (by or cues.get("fellows", 0) >= 0.24) else ("trapped" if reg is not None else ("uneasy" if target > 0.05 else None))
    if kind == "trapped":
        target *= 0.85
    # belief: rises toward the cues (faster for the anxious and suspicious, slower for the calm), fades slowly
    b = cap.get("b", 0.0)
    if target > b:
        rate = 0.1 * (0.7 + anxious * 0.5 + tags.get("suspicious", 0) * 0.4 + n.stats.get("intelligence", 0.5) * 0.3 - calm * 0.25)
    else:
        rate = 0.012 if reg is None else 0.004
    b = clamp(b + (target - b) * min(1.0, max(0.0, rate) * dt))
    cap["b"] = round(b, 4)
    if by and b > 0.2:
        cap["by"] = by
    cap["kind"] = kind if b > 0.15 else cap.get("kind")
    # hope and how frantic they are
    tries = cap.get("tries", 0)
    inside = (now - cap["in_since"]) if cap.get("in_since") is not None else \
        ((now - (disp.get("t") or now)) if disp else 0.0)      # held in a field: time held
    hope = clamp(1.0 - tries * 0.1 - inside / 2400.0 + (0.15 if fel else 0.0) + tags.get("optimistic", 0) * 0.2
                 + tags.get("cheerful", 0) * 0.1, 0.05, 1.0)
    cap["hope"] = round(hope, 3)
    emo = n.mind.emotions
    fear = emo.get("fear", 0.0)
    anx = emo.get("anxiety", 0.0)
    claustro = 0.0
    if reg is not None:
        claustro = (0.25 if reg.size <= SMALL else 0.1 if reg.size <= ROOM else 0.0) * (0.5 + anxious) + cues.get("dark", 0.0) * 1.5
    if disp:
        claustro += getattr(n, "disp_press", 0.0)  # the strain, the spin, the height, the veil (ai/display_mind.py)
    ft = b * (0.3 + fear * 0.45 + anx * 0.35) + min(0.3, tries * 0.05) + claustro
    ft *= clamp(1.2 - calm * 0.35 - courage * 0.25 + anxious * 0.25 - (1.0 - hope) * 0.3, 0.35, 1.5)
    if own:
        ft *= 0.3
    fr = cap.get("frantic", 0.0)
    fr = clamp(fr + (ft - fr) * min(1.0, (0.25 if ft > fr else 0.04) * dt))
    cap["frantic"] = round(fr, 4)
    st["b"], st["frantic"], st["hope"], st["kind"], st["by"], st["cues"] = b, fr, hope, kind, cap.get("by"), cues
    if b >= 0.35 and reg is not None:
        mgr.captives.add(n.id)
    else:
        mgr.captives.discard(n.id)
    # their captor: are they here, can they see them?
    st["captor"] = None
    cb = cap.get("by")
    if cb and b > 0.3:
        a = (n.d.get("aware") or {}).get(cb, 0.0)
        p = mgr.known_pos(n, cb, 8.0)
        if p is not None and a > 0.3:
            st["captor"] = (cb, math.dist(p, n.pos))
    # cornered: danger close and nowhere to run
    thr = mgr.threat_of(n)
    st["cornered"] = None
    if thr:
        tp = mgr.known_pos(n, thr, 6.0)
        if tp is not None and math.dist(tp, n.pos) < 5.5 and (reg is not None or now - n.d.get("flee_fail", -1e9) < 20.0):
            st["cornered"] = thr
    _feelings(mgr, n, st, cap, reg, now)
    _moments(mgr, n, st, cap, reg, now)
    n.debug["situ"] = {"b": round(b, 2), "fr": round(fr, 2), "hope": round(hope, 2), "kind": kind, "by": cap.get("by"),
                       "encl": reg.summary() if reg is not None else None, "cues": {k: round(v, 2) for k, v in cues.items()},
                       "fellows": len(fel), "tries": tries, "cornered": st["cornered"]}


def _feelings(mgr, n, st, cap, reg, now):
    b, fr, hope = st["b"], st["frantic"], st["hope"]
    if b < 0.2:
        return
    tags = n.tags
    courage = n.stats.get("courage", 0.5)
    by = cap.get("by")
    m = n.mind
    where = mgr.privacy_of(n)
    why = "I'm held up in this light and I can't move" if n.d.get("display") else \
        ("I can't get out of here" if reg is not None else ("someone brought me here" if st["kind"] == "captive" else "something is wrong here"))
    m.approach("fear", b * (0.22 + (1.0 - courage) * 0.45) + fr * 0.25, 0.1, by, why, where, now)
    m.approach("anxiety", b * 0.55 + fr * 0.3, 0.12, None, why, where, now)
    if by and st["kind"] == "captive":
        m.approach("anger", b * (0.12 + tags.get("aggressive", 0) * 0.5 + tags.get("proud", 0) * 0.3 + tags.get("rebellious", 0) * 0.3),
                   0.06, by, "how dare they keep me here", where, now)
    if hope < 0.5:
        m.approach("sadness", b * (0.5 - hope) * 1.3, 0.04, None, "nobody is coming for me", where, now)
    if reg is not None and reg.size <= SMALL and tags.get("anxious", 0) > 0.3:
        m.approach("fear", 0.35 + fr * 0.3, 0.08, None, "the walls are closing in", where, now)


LINES = {
    "locked": ["It's locked! Hey! Let me out!", "Why won't it open?! Hello?!", "The door's locked... who locked the door?!"],
    "nodoor": ["There's no door... there's no way out of here!", "Where's the door? There has to be a way out!",
               "Walls... nothing but walls."],
    "small": ["I can barely move in here!", "Let me out of here! I can't breathe!"],
    "same": ["Why are we all dressed the same...?", "Wait... we're all wearing the same thing.", "Who put us in these clothes?"],
    "bare": ["Why are we all... like this?", "Where are our clothes? Where are we?", "What is this place? Why are we all undressed?"],
    "placed": ["Where am I? Who brought me here?", "How did I get here...? This isn't right.", "Somebody brought me here. But who?"],
    "collar": ["Get this thing off me!", "What is this on my neck?!"],
    "display": ["What- I can't move! What is this?!", "Let me down from this thing!", "I'm a prisoner... on display like some kind of trophy!"],
    "free": ["I'm out... I'm out!", "Free - I'm free!", "I made it out!"],
    "free_bitter": ["I'm out. And somebody is going to answer for this.", "Out. Never again."],
}


def _moments(mgr, n, st, cap, reg, now):
    """The moment it dawns on them, and the moment they are out."""
    b = st["b"]
    by = cap.get("by")
    cues = st["cues"]
    if not cap.get("realised") and b >= 0.35:
        cap["realised"] = True
        cap["since"] = now
        if reg is not None and reg.locked:
            key = "locked"
        elif reg is not None:
            key = "small" if reg.size <= SMALL and random.random() < 0.5 else "nodoor"
        elif n.d.get("display"):
            key = "display"
        elif n.d.get("collar"):
            key = "collar"
        elif cues.get("fellows"):
            key = "bare" if any(k == "bare" for _, _, k in st["fellows"]) else "same"
        else:
            key = "placed"
        line = random.choice(LINES[key])
        if key == "display":
            line = DL.pick(mgr, "realise", n)       # (plain or mature: ai/display_lines.py)
        if st["frantic"] > 0.45:
            mgr.shout(n, line, "help")
        else:
            mgr.say(n, line)
        # said out loud, it spreads: whoever hears it and is in the same boat (set down here too, dressed the same, shut
        # in the same place) takes it in - one voices it, and the others catch on
        for o in mgr.active.values():
            if o is not n and o.alive and not o.sleeping and math.dist(o.pos, n.pos) < 10.0:
                state(o)["alarm"] = (now, n.id, key)
        m = n.mind
        m.feel("surprise", 0.5, by, line, None, now)
        m.feel("fear", 0.3 * (1.2 - n.stats.get("courage", 0.5)), by, line, None, now)
        what = {"locked": "I was locked in", "nodoor": "I was shut in somewhere with no way out", "small": "I was shut in a tiny space",
                "same": "I found myself among strangers all dressed the same as me", "bare": "I found myself among strangers, all of us undressed",
                "placed": "I was taken somewhere against my will", "collar": "someone put a collar on me",
                "display": "I was imprisoned in a column of light and put on show"}[key]
        m.remember(now, "captive", what + (" by %s" % mgr.name_of(by) if by else ""), by, [round(v) for v in n.pos], -0.75, 0.9,
                   tags=["captive", key])
        if by:
            m.adjust(by, like=-0.35, trust=-0.5, fear=0.4)
        m.think(now, line)
    # out of the space they were shut in
    got = st.pop("got_out", None)
    if got is not None and cap.get("realised") and b >= 0.25:
        _freed(mgr, n, st, cap, now)
    # it's over: the belief has faded with nothing left to keep it up
    if cap.get("realised") and b < 0.1 and reg is None and not n.d.get("collar") and not n.d.get("display"):
        cap["realised"] = False
        cap["tries"] = 0
        cap["since"] = None


def _freed(mgr, n, st, cap, now):
    by = cap.get("by")
    m = n.mind
    bitter = n.tags.get("proud", 0) + n.tags.get("aggressive", 0) + n.tags.get("rebellious", 0) > 0.6
    line = random.choice(LINES["free_bitter" if bitter and by else "free"])
    mgr.shout(n, line, "shout")
    m.feel("joy", 0.55, None, "I got out", None, now)
    for e in ("fear", "anxiety"):
        if e in m.emotions:
            m.emotions[e] *= 0.6
    cap["b"] = min(cap.get("b", 0.0), 0.45)
    cap["frantic"] = 0.0
    m.remember(now, "escape", "I got out%s" % (" - away from %s" % mgr.name_of(by) if by else ""), by, [round(v) for v in n.pos],
               0.5, 0.8, tags=["captive", "escape"])
    if by and by == mgr.s.player.id and n.age >= 10:
        # it's a crime, and it gets reported (the brave and the lawful more surely; the frightened too, to be safe)
        w = 0.7 + n.tags.get("lawful", 0) * 0.3 + n.stats.get("courage", 0.5) * 0.2
        m.intents.add("report", min(1.3, w), now, target=by, data={"crime": "kidnapping", "pos": [round(v) for v in n.pos], "victim": n.id},
                      ttl=1200.0 * 2)


def perceive_mod(n):
    """(extra field of view in degrees, extra hearing sensitivity, seconds between looks) while it presses on them."""
    st = getattr(n, "situ", None)
    if not st:
        return 0.0, 0.0, 0.35
    fr = st.get("frantic", 0.0)
    b = st.get("b", 0.0)
    if b < 0.15 and fr < 0.1:
        return 0.0, 0.0, 0.35
    return 40.0 * max(fr, b * 0.5), 0.6 * fr + 0.2 * b, 0.35 - 0.15 * fr


def life_on_hold(n):
    """How much of ordinary life (work, leisure, errands, visits) is pushed aside: 0 (none) .. 0.85."""
    st = getattr(n, "situ", None)
    if not st:
        return 0.0
    b = st.get("b", 0.0)
    return 0.0 if b < 0.3 else min(0.85, (b - 0.2) * 1.1 + st.get("frantic", 0.0) * 0.2)


def tools_of(n):
    """The kinds of tool they carry ('axe', 'pickaxe', ...)."""
    from ..items import items as I
    out = set()
    for it in (n.inv.slots if n.inv else []):
        if it:
            d = I.get(it.get("k")) or {}
            t = d.get("tool")
            if isinstance(t, dict) and t.get("kind"):
                out.add(t["kind"])
    held = getattr(n, "held", None)
    if isinstance(held, str):
        d = I.get(held) or {}
        if isinstance(d.get("tool"), dict):
            out.add(d["tool"].get("kind"))
    return out


def break_time(n, bid):
    """How long this person needs to get through a block: by hand, or with the best tool they carry; strength and
    desperation speed it up.  None if they can't."""
    best = hand_time(bid)
    for tool in tools_of(n):
        if tool:
            t = tool_time(bid, tool)
            if t is not None and (best is None or t < best):
                best = t
    if best is None:
        return None
    st = getattr(n, "situ", None) or {}
    power = (0.55 + n.stats.get("strength", 0.5) * 0.9) * (1.0 + st.get("frantic", 0.0) * 0.3)
    if n.age < 14:
        power *= 0.5
    return best / max(0.25, power)


def best_breach(n, reg):
    """The way through the walls this person would try first: cheapest for them, nearest as a tie-break."""
    best = None
    for br in reg.breaches:
        ts = [break_time(n, bid) for bid in (br["ids"][:1] if br["kind"] == "door" else br["ids"])]
        if any(t is None for t in ts):
            continue
        t = sum(ts) + math.dist(br["from"], n.pos) * 0.6
        if best is None or t < best[0]:
            best = (t, br)
    return best[1] if best else None
